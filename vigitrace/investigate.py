"""`python run_all.py investigate DRUG "Reaction"` - the whole story of one signal, in the order of the flow.

Reads what steps 2-5 saved (results/flow/*.csv and the tables in the database) and writes one report:
  1. Stream A: what its cleaning did (recovered by vigiTrace), what its AI notes said, its signal
  2. vigiTrace: the data-quality scorecard of the reports behind the signal
  3. vigiTrace: what its own cleaning did (provenance record)
  4. vigiTrace: its AI notes, checked against the original reports
  5. where Stream A went wrong
  6. what moved the signal (Shapley), the domino effects, the fix order and the corrected signal
It never reads the answer key or the true signal: like a regulator, it only knows the data it was given.
Comparing with the answer key is `python run_all.py evaluate DRUG "Reaction"`.
"""
import math
import os

import pandas as pd


OUT = "results/flow"


def _csv(name, drug, pt):
    p = f"{OUT}/{name}.csv"
    if not os.path.exists(p):
        return pd.DataFrame()
    d = pd.read_csv(p)
    return d[(d.drug == drug) & (d.pt == pt)] if "pt" in d.columns else d


def _pct(v):
    return f"{v * 100:.0f}%" if v == v else "-"


def _effect(phi):
    p = (math.exp(phi) - 1) * 100
    return "no visible effect" if abs(p) < 1 else (f"pushed the ROR up {p:.0f}%" if p > 0 else f"pulled the ROR down {abs(p):.0f}%")


NAMES = {"hidden_duplicates": "Duplicates the strict rule missed", "name_variants": "Misspelled drug names",
         "term_variants": "Misspelled reaction names", "sender_burst": "Sender burst",
         "ai_issues": "AI notes that changed the signal"}


def story(con, drug, pt, min_a=3):
    if not os.path.exists(f"{OUT}/step4_vigitrace_signals.csv"):
        return "Run steps 2-4 first: python run_all.py flow"
    say, out = None, []
    say = out.append
    con.execute("""CREATE OR REPLACE TEMP TABLE _P AS SELECT DISTINCT d.primaryid FROM pl_drug d JOIN pl_reac r USING (primaryid)
                   WHERE d.role_cod='PS' AND upper(d.prod_ai)=? AND r.pt=? AND r.origin='report'""", [drug, pt])
    n0 = con.execute("SELECT count(*) FROM _P").fetchone()[0]
    say(f"# vigiTrace investigation: {drug.title()} – {pt}")
    say("")
    say(f"FAERS 2026 Q3, the data set both streams received. {n0} reports name {drug.title()} as the main suspect drug together with {pt}.")

    # 1. Stream A -------------------------------------------------------------------------------
    A = _csv("step3_streamA_signals", drug, pt)
    lin_a = con.execute("""SELECT rule, count(*) n FROM lineage WHERE run='A' AND primaryid IN (SELECT primaryid FROM _P)
                           GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    cl = pd.read_csv(f"{OUT}/step3_streamA_ai_claims.csv") if os.path.exists(f"{OUT}/step3_streamA_ai_claims.csv") else pd.DataFrame()
    say("")
    say("## 1. Stream A: the published pipeline")
    say("")
    say("Clean with the Bioconductor `faers` package → AI notes on the kept reports → signal. "
        "The package keeps no log of what it changed; vigiTrace recovered it by comparing its input and output.")
    say("")
    say("- **Cleaning (recovered):** " + ("; ".join(f"{n} report(s) removed as {r.replace(' (recovered by diff)', '')}"
                                                     for r, n in lin_a) or "nothing removed from these reports") + ".")
    if len(cl):
        c = cl[cl.drug == drug]
        vc = c.verdict.value_counts()
        say(f"- **AI notes on this drug's reports:** {len(c)} claims - {vc.get('supported', 0)} match the report, "
            f"{vc.get('reworded', 0)} reworded, {vc.get('invented', 0)} invented. Stream A uses them unchecked.")
    else:
        say("- **AI notes:** the AI step was not run.")
    if len(A):
        a = A.iloc[0]
        say(f"- **Signal:** ROR {a.ROR:.2f} (95% CI {a.ROR_lo:.2f}–{a.ROR_hi:.2f}), {int(a.a)} reports, "
            f"{'a signal' if a.signal else 'not a signal'}.")

    # 2. quality scorecard --------------------------------------------------------------------------
    Q = _csv("step4_quality_scorecard", drug, pt)
    say("")
    say("## 2. vigiTrace: data-quality scorecard of the reports behind the signal")
    say("")
    say("| Measure | Value |")
    say("| --- | --- |")
    for r in Q.itertuples():
        v = f"{r.value:.2f}" if r.measure.startswith("completeness: average") else _pct(r.value)
        say(f"| {r.measure} | {v} |")

    # 3. vigiTrace cleaning ----------------------------------------------------------------------------
    names = {"P1_deleted": "removed (FDA delete list)", "P2_version": "removed (older case version)",
             "P4_dedup": "merged as duplicates", "P5_age": "impossible age blanked",
             "P3_drug_std": "drug name mapped / left unmapped", "P8_term": "reaction name mapped to MedDRA"}
    lin = con.execute("""SELECT step, count(*) n FROM lineage WHERE run='vt' AND primaryid IN (SELECT primaryid FROM _P)
                         AND step <> 'P6_ai_check' GROUP BY 1 ORDER BY 1""").fetchall()
    say("")
    say("## 3. vigiTrace: its own cleaning (provenance record)")
    say("")
    for s, n in lin:
        say(f"- {n} report(s) {names.get(s, s)}")
    if not lin:
        say("- no change to these reports")

    # 4. vigiTrace AI check ------------------------------------------------------------------------------
    say("")
    say("## 4. vigiTrace: its own AI notes, checked against the original reports")
    say("")
    vc_ = pd.read_csv(f"{OUT}/step4_vigitrace_ai_claims.csv") if os.path.exists(f"{OUT}/step4_vigitrace_ai_claims.csv") else pd.DataFrame()
    if len(vc_):
        ids = {r[0] for r in con.execute("SELECT DISTINCT primaryid FROM pl_drug WHERE role_cod='PS' AND upper(prod_ai)=?", [drug]).fetchall()}
        v = vc_[vc_.primaryid.astype(str).isin(ids)]
        vc = v.verdict.value_counts()
        say(f"- {len(v)} claims on this drug's reports: {vc.get('supported', 0)} kept, "
            f"{vc.get('reworded', 0) + vc.get('invented', 0)} not in the original report (removed by the check).")
        say(f"- `{pt}` claimed by the AI but not in the report: "
            f"{int((v[(v.pt == pt)].verdict != 'supported').sum())}; reactions the AI left out are restored from the original.")
    else:
        say("- the AI step was not run")

    # 5. audit of Stream A -------------------------------------------------------------------------------
    AU = _csv("step4_audit_of_streamA", drug, pt)
    say("")
    say("## 5. Where Stream A went wrong")
    say("")
    if len(AU):
        r = AU.iloc[0]
        for k, label in NAMES.items():
            n = int(r.get(f"missed_{k}", 0) or 0)
            if n:
                say(f"- **{label}:** {r[f'evidence_{k}']}.")
        if not any(int(r.get(f"missed_{k}", 0) or 0) for k in NAMES):
            say("- nothing found")

    # 6. Shapley, fixes, corrected signal ----------------------------------------------------------------
    S = _csv("step4_shapley", drug, pt)
    I = _csv("step4_interactions", drug, pt)
    V = _csv("step4_vigitrace_signals", drug, pt)
    say("")
    say("## 6. What moved the signal, what to fix first, and the corrected signal")
    say("")
    if len(V):
        v = V.iloc[0]
        say(f"- **vigiTrace's cleaning, before fixes:** ROR {v.ROR_before:.2f}, {int(v.a_before)} reports.")
    if len(S):
        say("")
        say("| Fix order | Problem found | Effect on the signal (Shapley) | Suggested fix |")
        say("| --- | --- | --- | --- |")
        for i, r in enumerate(S.itertuples(), 1):
            say(f"| {i} | {NAMES.get(r.fix, r.fix)} | {_effect(r.phi)} | {r.suggested_fix} |")
    if len(I):
        top = I.reindex(I.interaction.abs().sort_values(ascending=False).index).iloc[0]
        say("")
        say(f"Strongest domino effect: {NAMES.get(top.fix_1)} × {NAMES.get(top.fix_2)} ({top.interaction:+.3f} on the log scale: "
            f"{'they make each other worse' if top.interaction > 0 else 'they partly cancel'}).")
    if len(V):
        say("")
        say(f"- **Corrected signal after vigiTrace's fixes:** ROR {v.ROR_fixed:.2f}, {int(v.a_fixed)} reports, "
            f"{'a signal' if v.signal_fixed else 'not a signal'}.")

    say("")
    say("_vigiTrace explains how the data and its processing moved this number. "
        "Whether the drug causes the reaction is a clinical judgement._")
    return "\n".join(out)
