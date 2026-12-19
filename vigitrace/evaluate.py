"""Evaluation - run only by us, after both streams have finished. Neither stream sees any of this.

    python run_all.py evaluate                         # all 10 signals
    python run_all.py evaluate DUPILUMAB "Conjunctivitis"   # one signal

Compares the final answers of Stream A (the published, UMC/FDA-style pipeline) and of vigiTrace with
  - the TRUE signal: the original FDA reports (no planted errors), cleaned the same way, and
  - the ANSWER KEY of step 2: for every planted error, did the stream catch it?
Writes results/evaluation/*.csv.
"""
import os

import pandas as pd

from . import checks, pipeline, plant, signals, stream_a
from .flow import GENERAL_FIXES, VT_BASE, _set_drugs

OUT = "results/evaluation"
KEY = "results/answer_key/answer_key.csv"


def _save(df, name):
    os.makedirs(OUT, exist_ok=True)
    df.to_csv(f"{OUT}/{name}.csv", index=False)
    print(f"  wrote {OUT}/{name}.csv ({len(df)} rows)")
    return df


def _ids(con, sql, params=()):
    return {r[0] for r in con.execute(sql, list(params)).fetchall()}


def truth(con, targets, min_a=3):
    """The true signal: the ORIGINAL reports, cleaned with the same general cleaning (no planted errors)."""
    _set_drugs(targets)
    pipeline.run_pipeline(con, "raw", "truth", **{**VT_BASE, **GENERAL_FIXES, "ai_mode": None, "log": False})
    tr = signals.ror(con, "truth", targets, min_a)[["drug", "pt", "a", "ROR", "ROR_lo", "signal"]]
    tr.columns = ["drug", "pt", "a_true", "ROR_true", "lo_true", "signal_true"]
    # Stream A's own tool on the original reports: how far the tool alone is from the truth
    kept, _ = stream_a.faers_dedup(con, "raw")
    con.execute("CREATE OR REPLACE TEMP TABLE _k0 AS SELECT unnest(?::VARCHAR[]) primaryid", [kept])
    for t in ("demo", "drug", "reac", "indi", "ther", "outc"):
        con.execute(f"CREATE OR REPLACE TABLE A0in_{t} AS SELECT * FROM raw_{t} SEMI JOIN _k0 USING (primaryid)")
    pipeline.run_pipeline(con, "A0in", "A0", use_delete=False, use_version=False, dedup="off", use_age=False,
                          name_match="coded_only", log=False)
    a0 = signals.ror(con, "A0", targets, min_a)[["drug", "pt", "ROR"]].rename(columns={"ROR": "ROR_A_on_original"})
    return tr.merge(a0, on=["drug", "pt"])


def caught(con, drug, pt):
    """Per planted error type, for one signal: how many each stream caught (from the answer key)."""
    key = pd.read_csv(KEY, dtype=str)
    kk = key[(key.drug == drug) & (key.pt == pt)]
    in_A = _ids(con, "SELECT primaryid FROM A_cases")
    de_A = _ids(con, "SELECT primaryid FROM A_de WHERE drug=?", [drug])
    pair_A = _ids(con, "SELECT primaryid FROM A_de WHERE drug=? AND pt=?", [drug, pt])
    fin = lambda kind: _ids(con, "SELECT primaryid FROM vt_final WHERE drug=? AND pt=? AND kind=?", [drug, pt, kind])
    removed_v, de_v, pair_v, aged_v = fin("removed"), fin("counted_for_drug"), fin("counted_for_signal"), fin("age_blanked")
    late = _ids(con, f"SELECT primaryid FROM pl_features WHERE {checks.RULES['event after FDA receipt'][2]}")
    noage = _ids(con, f"SELECT primaryid FROM pl_features WHERE {checks.RULES['age missing'][2]}")
    rows = []
    for err, g in kk.groupby("error"):
        ids = set(g.primaryid)
        if err == "DUP":       # caught when the copy and its original no longer both count
            pairs_ = list(zip(g.primaryid, g.note.str.split(" of ").str[-1]))
            ca = sum((p not in in_A) or (o not in in_A) for p, o in pairs_)
            cv = sum((p in removed_v) or (o in removed_v) for p, o in pairs_)
            how = "removed as a duplicate"
        elif err in ("OLD_VERSION", "BURST"):
            ca, cv, how = len(ids - in_A), len(ids & removed_v), "removed"
        elif err == "NAME_VAR":
            ca, cv, how = len(ids & de_A), len(ids & de_v), "counted under the right drug"
        elif err == "REAC_VARIANT":
            ca, cv, how = len(ids & pair_A), len(ids & pair_v), "counted under the right reaction"
        elif err == "BAD_AGE":
            ca, cv, how = 0, len(ids & aged_v), "impossible age found and blanked"
        elif err == "DATE_ERR":
            ca, cv, how = 0, len(ids & late), "flagged (a date cannot be corrected)"
        else:  # MISS_AGE
            ca, cv, how = 0, len(ids & noage), "flagged (an age cannot be restored)"
        rows.append(dict(drug=drug, pt=pt, error=err, label=plant.LABEL[err], planted=len(ids),
                         caught_streamA=int(ca), caught_vigiTrace=int(cv), caught_means=how))
    return rows


def evaluate_all(con, targets, min_a=3):
    print("Evaluation (only we run this): both streams against the truth and the answer key")
    tr = truth(con, targets, min_a)
    A = pd.read_csv("results/flow/step3_streamA_signals.csv")[["drug", "pt", "a", "ROR", "ROR_lo", "signal"]]
    A.columns = ["drug", "pt", "a_A", "ROR_A", "lo_A", "signal_A"]
    V = pd.read_csv("results/flow/step4_vigitrace_signals.csv")
    c = tr.merge(A, on=["drug", "pt"]).merge(V, on=["drug", "pt"])
    for k in ("A", "before", "fixed"):
        c[f"off_{k}_pct"] = (c[f"ROR_{k}"] / c.ROR_true - 1) * 100
    _save(c, "comparison")
    per = _save(pd.DataFrame([r for d, p in targets for r in caught(con, d, p)]), "caught_by_signal")
    k = per.groupby(["error", "label", "caught_means"], as_index=False)[["planted", "caught_streamA", "caught_vigiTrace"]].sum()
    k["streamA_pct"] = 100 * k.caught_streamA / k.planted
    k["vigiTrace_pct"] = 100 * k.caught_vigiTrace / k.planted
    _save(k, "caught_summary")
    print("\n  Average distance from the true ROR: Stream A {:.0f}%, vigiTrace before fixes {:.0f}%, after fixes {:.0f}%".format(
        c.off_A_pct.abs().mean(), c.off_before_pct.abs().mean(), c.off_fixed_pct.abs().mean()))
    for r in c.itertuples():
        if r.signal_A != r.signal_true or r.signal_fixed != r.signal_true:
            print(f"  {r.drug} - {r.pt}: truth {'SIGNAL' if r.signal_true else 'no signal'}, "
                  f"Stream A {'SIGNAL' if r.signal_A else 'no signal'}, vigiTrace {'SIGNAL' if r.signal_fixed else 'no signal'}")
    print(k[["label", "planted", "caught_streamA", "caught_vigiTrace"]].to_string(index=False))
    return c, k


def evaluate_one(con, drug, pt):
    """One signal: what was planted, and how each stream's final answer compares with the truth."""
    p = f"{OUT}/comparison.csv"
    if not os.path.exists(p):
        return "Run `python run_all.py evaluate` first."
    c = pd.read_csv(p)
    c = c[(c.drug == drug) & (c.pt == pt)]
    out = [f"# Evaluation: {drug.title()} – {pt}", "",
           "_Only we see this. Neither Stream A nor vigiTrace had the answer key or the true signal._", ""]
    say = out.append
    say("## What was planted")
    say("")
    say("| Planted error | Data-quality dimension | Reports | Caught by Stream A | Caught by vigiTrace | Caught means |")
    say("| --- | --- | --- | --- | --- | --- |")
    for r in sorted(caught(con, drug, pt), key=lambda r: plant.TYPES.index(r["error"])):
        say(f"| {r['label']} | {plant.DIMENSION[r['error']]} | {r['planted']} | {r['caught_streamA']} | "
            f"{r['caught_vigiTrace']} | {r['caught_means']} |")
    if len(c):
        r = c.iloc[0]
        say("")
        say("## Each stream's final signal against the truth")
        say("")
        say("| Version of the signal | ROR | Distance from the truth | Signal? |")
        say("| --- | --- | --- | --- |")
        say(f"| True value (original reports, no planted errors) | {r.ROR_true:.2f} | - | {'yes' if r.signal_true else 'no'} |")
        say(f"| Stream A (published pipeline) | {r.ROR_A:.2f} | {r.off_A_pct:+.0f}% | {'yes' if r.signal_A else 'no'} |")
        say(f"| vigiTrace, before its fixes | {r.ROR_before:.2f} | {r.off_before_pct:+.0f}% | {'yes' if r.signal_before else 'no'} |")
        say(f"| vigiTrace, after its fixes | {r.ROR_fixed:.2f} | {r.off_fixed_pct:+.0f}% | {'yes' if r.signal_fixed else 'no'} |")
    return "\n".join(out)
