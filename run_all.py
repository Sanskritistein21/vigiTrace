"""vigiTrace. The prototype runs in one strict order:

    python run_all.py load      # Step 1: load the original FDA reports (never changed afterwards)
    python run_all.py step2     # Step 2: one copy with 8 kinds of planted errors + answer key
    python run_all.py step3     # Step 3: Stream A - clean (faers) -> AI notes (Ollama) -> signals
    python run_all.py step4     # Step 4: vigiTrace - quality scorecard, own cleaning, own AI notes + check,
                                #         audit of Stream A, Shapley, fixes, corrected signals
    python run_all.py flow      # steps 2-4 in one go
    python run_all.py investigate DUPILUMAB "Conjunctivitis"   # the story of one signal, as a regulator sees it

Evaluation (only we run this; neither stream ever sees the answer key or the truth):
    python run_all.py evaluate                                 # both streams vs the truth and the answer key
    python run_all.py evaluate DUPILUMAB "Conjunctivitis"      # the same for one signal
    options for step3/step4/flow: --backend ollama|anthropic|none  --model llama3.2  --n 60

Extra experiments (each checks one part of the method in isolation):
    python run_all.py e1        # reporting-layer profile + real pipeline ablation + real bursts
    python run_all.py e1        # reporting-layer profile + real pipeline ablation + real bursts
    python run_all.py e2        # single-factor dose-response
    python run_all.py e3        # Shapley attribution and interactions over planted errors (oracle)
    python run_all.py e4        # AI-layer audit (simulated extractor)
    python run_all.py e5        # detectors + repair attribution without the answer key; also E6
    python run_all.py e7        # real-data case studies (no planted errors)

Results go to results/ as CSV and Markdown. Every step is deterministic given config.yaml.
"""
import itertools
import json
import math
import os
import random
import sys
import time

import duckdb
import pandas as pd
import yaml

from vigitrace import (ai_layer, attribute, checks, detect, inject, load_faers, stream_a,
                       pipeline, provenance, report, signals)

CFG = yaml.safe_load(open("config.yaml"))
CFG["db_path"] = os.environ.get("VIGITRACE_DB", CFG["db_path"])
OUT = CFG["results_dir"]
os.makedirs(OUT, exist_ok=True)
os.makedirs(f"{OUT}/reports", exist_ok=True)
TARGETS = [tuple(t) for t in CFG["targets"]]
RATES = CFG["inject"]
SEED = CFG["seed"]


def con():
    c = duckdb.connect(CFG["db_path"])
    c.execute("SET enable_progress_bar = false")
    return c


def save(df, name):
    df.to_csv(f"{OUT}/{name}.csv", index=False)
    print(f"  wrote {OUT}/{name}.csv ({len(df)} rows)")


# ----------------------------------------------------------------------- load
def run_load():
    print(load_faers.load(CFG["db_path"], CFG["data_dir"], CFG["quarter"]))


# ------------------------------------------------------------------------ E1
def run_e1():
    c = con()
    print("E1a reporting-layer profile")
    checks.build_report_features(c)
    save(checks.rule_summary(c), "e1_rules")
    for col in ["occp_cod", "rept_cod", "e_sub", "mfr_sndr", "occr_country"]:
        save(checks.completeness_by(c, col), f"e1_completeness_by_{col}")
    save(c.execute("""SELECT round(completeness, 2) score, count(*) reports FROM rep_features GROUP BY 1 ORDER BY 1""").df(),
         "e1_completeness_hist")
    save(checks.rule_by(c, "mfr_sndr", "event before drug start"), "e1_event_before_start_by_sender")
    save(checks.rule_by(c, "mfr_sndr", "expedited report late (>15 days)"), "e1_late_by_sender")

    print("E1b base pipeline with provenance")
    pipeline.run_pipeline(c, "raw", "base")
    save(provenance.summary(c, "base"), "e1_provenance_summary")
    base = signals.ror(c, "base", TARGETS, CFG["signal_min_a"])
    save(base, "e1_base_signals")

    print("E1c real pipeline ablation: Shapley over cleaning steps on real data")
    steps = {"P1_deleted": "use_delete", "P2_version": "use_version", "P4_dedup": "dedup",
             "P3_drug_std": "name_match", "P5_age": "use_age"}
    off = {"use_delete": False, "use_version": False, "dedup": "off", "name_match": "coded_only", "use_age": False}
    vals, rows = {}, []
    for k in range(len(steps) + 1):
        for S in itertools.combinations(steps, k):
            opts = {v: off[v] for s, v in steps.items() if s not in S}
            pipeline.run_pipeline(c, "raw", "abl", log=False, **opts)
            st = signals.ror(c, "abl", TARGETS, CFG["signal_min_a"])
            vals[frozenset(S)] = st
            for r in st.itertuples():
                rows.append(dict(steps="+".join(S) or "none", drug=r.drug, pt=r.pt, a=r.a, N=r.N, ROR=r.ROR, signal=r.signal))
    save(pd.DataFrame(rows), "e1_ablation_runs")
    out = []
    for i, (drug, pt) in enumerate(TARGETS):
        v = {S: math.log(df.iloc[i].ROR) for S, df in vals.items()}
        none = v[frozenset()]
        v = {S: x - none for S, x in v.items()}
        phi, _ = attribute.shapley(list(steps), v)
        out.append(dict(drug=drug, pt=pt, ROR_raw=vals[frozenset()].iloc[i].ROR,
                        ROR_clean=vals[frozenset(steps)].iloc[i].ROR, **{f"phi_{k}": x for k, x in phi.items()}))
    save(pd.DataFrame(out), "e1_ablation_shapley")

    print("E1d real sender bursts (top 40 drugs)")
    drugs = [r[0] for r in c.execute("""SELECT upper(prod_ai) FROM raw_drug WHERE role_cod='PS' GROUP BY 1
                                        ORDER BY count(DISTINCT primaryid) DESC, 1 LIMIT 40""").fetchall()]
    rows = []
    for d in drugs:
        b = detect.sender_burst(c, "raw", d)
        for s, dt, n, usual, days in b["bursts"]:
            rows.append(dict(drug=d, sender=s, fda_dt=dt, reports=n, usual_per_day=usual, sender_days=days))
    save(pd.DataFrame(rows), "e1_real_bursts")
    c.close()


# ------------------------------------------------------------------------ E2
def run_e2(targets=None, mults=(0.5, 1.0, 2.0)):
    c = con()
    targets = targets or [TARGETS[0], TARGETS[4], TARGETS[9]]
    rows = []
    for drug, pt in targets:
        inject.plant(c, drug, pt, [], RATES, SEED)
        pipeline.run_pipeline(c, "inj", "sc", log=False)
        st0 = signals.ror(c, "sc", [(drug, pt)], CFG["signal_min_a"]).iloc[0]
        for f in inject.FACTORS:
            for m in mults:
                r = {k: v * m for k, v in RATES.items()}
                inject.plant(c, drug, pt, [f], r, SEED)
                ai_layer.check_claims(c, "inj")
                pipeline.run_pipeline(c, "inj", "sc", log=False)
                st = signals.ror(c, "sc", [(drug, pt)], CFG["signal_min_a"]).iloc[0]
                rows.append(dict(drug=drug, pt=pt, factor=f, rate=RATES[f] * m, a=st.a, ROR=st.ROR, ROR_lo=st.ROR_lo,
                                 signal=st.signal, ROR_clean=st0.ROR, signal_clean=st0.signal,
                                 dlogROR=math.log(st.ROR) - math.log(st0.ROR)))
                print(f"  {drug} {pt} {f} x{m}: ROR {st0.ROR:.2f} -> {st.ROR:.2f}")
    save(pd.DataFrame(rows), "e2_dose_response")
    c.close()


# ------------------------------------------------------------------------ E3
def run_e3():
    c = con()
    path_runs, path_phi = f"{OUT}/e3_oracle_runs.csv", f"{OUT}/e3_oracle_shapley.csv"
    done = set()
    if os.path.exists(path_phi):
        done = {(r.drug, r.pt) for r in pd.read_csv(path_phi).itertuples()}
    for drug, pt in TARGETS:
        if (drug, pt) in done:
            continue
        t = time.time()
        runs, phi, inter = attribute.oracle(c, drug, pt, RATES, inject.FACTORS, SEED, CFG["signal_min_a"])
        runs.to_csv(path_runs, mode="a", header=not os.path.exists(path_runs), index=False)
        row = dict(drug=drug, pt=pt, **{f"phi_{k}": v for k, v in phi.items()},
                   **{f"int_{i}__{j}": v for (i, j), v in inter.items()})
        pd.DataFrame([row]).to_csv(path_phi, mode="a", header=not os.path.exists(path_phi), index=False)
        print(f"  {drug} {pt}: {time.time() - t:.0f}s  phi={ {k: round(v, 3) for k, v in phi.items()} }")
    c.close()


# ------------------------------------------------------------------------ E4
def run_e4():
    c = con()
    vocab = [r[0] for r in c.execute("SELECT pt FROM raw_reac GROUP BY 1 ORDER BY count(*) DESC LIMIT 50").fetchall()]
    rows = []
    for prof in [dict(name="careful", p_drop=0.02, p_invent=0.01, p_misread=0.01),
                 dict(name="typical", p_drop=0.05, p_invent=0.03, p_misread=0.02),
                 dict(name="sloppy", p_drop=0.15, p_invent=0.10, p_misread=0.05)]:
        name = prof.pop("name")
        a = ai_layer.SimulatedExtractor(vocab=vocab, seed=1, **prof)
        b = ai_layer.SimulatedExtractor(vocab=vocab, seed=2, **prof)
        df = ai_layer.run_audit(c, a, b, n=2000, seed=SEED)
        df["profile"] = name
        rows.append(df)
        inv, flg, flg_true = df.invented.sum(), df.flagged.sum(), df.flagged_true.sum()
        print(f"  {name}: claims={df.n_claims.sum()} invented={inv} dropped={df.dropped.sum()} "
              f"flagged={flg} (precision {flg_true / max(flg, 1):.2f}, recall {flg_true / max(inv, 1):.2f}) "
              f"inconsistent reports={(df.inconsistent > 0).mean():.1%}")
    all_ = pd.concat(rows)
    save(all_, "e4_ai_audit_reports")
    summ = all_.groupby("profile").agg(reports=("primaryid", "count"), claims=("n_claims", "sum"),
                                       source_reactions=("n_source", "sum"), invented=("invented", "sum"),
                                       dropped=("dropped", "sum"), flagged=("flagged", "sum"),
                                       flagged_true=("flagged_true", "sum"),
                                       reports_inconsistent=("inconsistent", lambda s: (s > 0).sum())).reset_index()
    summ["checker_precision"] = summ.flagged_true / summ.flagged.clip(lower=1)
    summ["checker_recall"] = summ.flagged_true / summ.invented.clip(lower=1)
    summ["omission_rate"] = summ.dropped / summ.source_reactions
    save(summ, "e4_ai_audit_summary")
    c.close()


# ------------------------------------------------------------------- E5 + E6
def run_e5(n_random=1):
    c = con()
    rng = random.Random(SEED)
    det_rows, att_rows, order_rows = [], [], []
    for drug, pt in TARGETS:
        scenarios = [list(inject.FACTORS)]
        for _ in range(n_random):
            k = rng.randint(1, 4)
            scenarios.append(sorted(rng.sample(inject.FACTORS, k)))
        inject.plant(c, drug, pt, [], RATES, SEED)
        pipeline.run_pipeline(c, "inj", "sc", log=False)
        clean = signals.ror(c, "sc", [(drug, pt)], CFG["signal_min_a"]).iloc[0]
        for si, S in enumerate(scenarios):
            info = inject.plant(c, drug, pt, S, RATES, SEED)
            ai_layer.check_claims(c, "inj")
            run = f"e5_{si}"
            pipeline.run_pipeline(c, "inj", run, log=True)
            corrupted = signals.ror(c, run, [(drug, pt)], CFG["signal_min_a"]).iloc[0]
            f = detect.run_all(c, "inj", run, drug, pt)
            reps = detect.repair_options(f)
            # detection quality per planted factor
            for fac in inject.FACTORS:
                covered = any(fac in detect.COVERS[r] for r in reps)
                if fac == "MISS_AGE":
                    covered = bool(f["missing_age"]["flag"])
                det_rows.append(dict(drug=drug, pt=pt, scenario="+".join(S), factor=fac,
                                     planted=fac in S, detected=covered))
            runs, phi, inter = attribute.by_repairs(c, drug, pt, reps)
            full = runs.iloc[-1]
            # oracle comparison: which planted factor moved the signal most?
            att_rows.append(dict(drug=drug, pt=pt, scenario="+".join(S), n_planted=len(S),
                                 ROR_clean=clean.ROR, ROR_corrupted=corrupted.ROR, ROR_repaired=full.ROR,
                                 signal_clean=clean.signal, signal_corrupted=corrupted.signal, signal_repaired=full.signal,
                                 err_before=abs(math.log(corrupted.ROR) - math.log(clean.ROR)),
                                 err_after=abs(math.log(full.ROR) - math.log(clean.ROR)),
                                 repairs="+".join(reps), **{f"phi_{k}": v for k, v in phi.items()}))
            # E6: repair order, from the subset values already computed
            val = {frozenset(r.repairs.split("+")) if r.repairs != "none" else frozenset(): r.ROR for r in runs.itertuples()}
            err = lambda R: abs(math.log(val[frozenset(R)]) - math.log(clean.ROR))
            names = list(reps)
            orders = {"vigiTrace (largest share first)": sorted(names, key=lambda n: -abs(phi.get(n, 0))),
                      "fixed (pipeline order)": names}
            for oname, o in orders.items():
                for step in range(len(o) + 1):
                    order_rows.append(dict(drug=drug, pt=pt, scenario="+".join(S), order=oname, step=step, error=err(o[:step])))
            perms = list(itertools.permutations(names)) or [()]
            for step in range(len(names) + 1):
                order_rows.append(dict(drug=drug, pt=pt, scenario="+".join(S), order="random (average)", step=step,
                                       error=sum(err(p[:step]) for p in perms) / len(perms)))
            # investigation report for the full scenario
            if si == 0:
                tr = {}
                for name in reps:
                    tr[name] = [str(x) for x in f[name]["ids"][:5]]
                pair_ids = [r[0] for r in c.execute(f"SELECT primaryid FROM {run}_de WHERE drug=? AND pt=?", [drug, pt]).fetchall()]
                pair_ids += [x for x in f["sender_burst"]["ids"] if x not in pair_ids]
                md = report.investigation(drug, pt, clean.ROR, corrupted.ROR, full.ROR, f, phi, inter, tr, sorted(set(pair_ids)))
                fn = f"{OUT}/reports/{drug}_{pt}.md".replace(" ", "_")
                open(fn, "w").write(md)
            print(f"  {drug} {pt} [{'+'.join(S)}]: clean {clean.ROR:.2f} corrupted {corrupted.ROR:.2f} repaired {full.ROR:.2f}")
    save(pd.DataFrame(det_rows), "e5_detection")
    save(pd.DataFrame(att_rows), "e5_repair_attribution")
    save(pd.DataFrame(order_rows), "e6_repair_order")
    c.close()


# ------------------------------------------------------------------------ E7
E7_CASES = (("ETONOGESTREL", "Device dislocation"), ("ABALOPARATIDE", "Dizziness"),
            ("LENALIDOMIDE", "Neutropenia"))


def run_e7(cases=E7_CASES):
    """Real-data case studies: vigiTrace on unmodified FAERS (no planted errors)."""
    c = con()
    rows = []
    for drug, pt in cases:
        pipeline.run_pipeline(c, "raw", "cs", log=True)
        st = signals.ror(c, "cs", [(drug, pt)], CFG["signal_min_a"]).iloc[0]
        f = detect.run_all(c, "raw", "cs", drug, pt)
        reps = detect.repair_options(f)
        runs, phi, inter = attribute.by_repairs(c, drug, pt, reps, run_src="raw")
        full = runs.iloc[-1]
        # how many of the pair's reports came from flagged bursts?
        burst_ids = set(f["sender_burst"]["ids"])
        pair_ids = {r[0] for r in c.execute("SELECT primaryid FROM cs_de WHERE drug=? AND pt=?", [drug, pt]).fetchall()}
        rows.append(dict(drug=drug, pt=pt, a=st.a, ROR=st.ROR, ROR_lo=st.ROR_lo, signal=st.signal,
                         pair_reports_in_bursts=len(pair_ids & burst_ids), ROR_after_repairs=full.ROR,
                         a_after=full.a, signal_after=full.signal, repairs="+".join(reps),
                         **{f"phi_{k}": v for k, v in phi.items()},
                         **{f"finding_{k}": v["evidence"] for k, v in f.items()}))
        runs.assign(drug=drug, pt=pt).to_csv(f"{OUT}/e7_runs_{drug}.csv", index=False)
        tr = {n: [str(x) for x in f[n]["ids"][:5]] for n in reps}
        md = report.investigation(drug, pt, float("nan"), st.ROR, full.ROR, f, phi, inter, tr, sorted(pair_ids))
        open(f"{OUT}/reports/REAL_{drug}_{pt}.md".replace(" ", "_"), "w").write(md)
        print(f"  {drug} {pt}: ROR {st.ROR:.2f} (a={st.a}, {len(pair_ids & burst_ids)} in bursts) -> {full.ROR:.2f} after {list(reps)}")
    save(pd.DataFrame(rows), "e7_real_case_studies")
    c.close()


# ------------------------------------------------------------------- real AI model (Stream A3)
def _opts(args):
    a = list(args)
    get = lambda k, d: a[a.index(k) + 1] if k in a else d
    F = CFG.get("flow", {})
    return dict(backend=get("--backend", F.get("ai_backend", "ollama")), model=get("--model", F.get("ai_model", "llama3.2")),
                n=int(get("--n", F.get("ai_sample_per_signal", 60))))


def _bring_old_notes(o):
    """Notes from an earlier AI run (results/ai_real/) are reused: notes are saved by report contents."""
    import shutil
    old = f"{OUT}/ai_real/{o['backend']}_{o['model'].replace('/', '_').replace(':', '_')}.jsonl"
    new = f"{OUT}/flow/ai_notes/{os.path.basename(old)}"
    if os.path.exists(old) and not os.path.exists(new):
        os.makedirs(os.path.dirname(new), exist_ok=True)
        shutil.copy(old, new)
        print(f"  reusing {sum(1 for _ in open(new))} saved AI notes from {old}")


def run_flow(what, args):
    from vigitrace import flow
    o = _opts(args)
    c = con()
    t = time.time()
    rates = CFG.get("flow", {}).get("plant_rates")
    if what in ("step2", "flow"):
        flow.step2_plant(c, TARGETS, rates, SEED)
    if what in ("step3", "flow"):
        _bring_old_notes(o)
        flow.step3_stream_a(c, TARGETS, o["backend"], o["model"], o["n"], SEED, CFG["signal_min_a"])
    if what in ("step4", "flow"):
        flow.step4_vigitrace(c, TARGETS, None, o["backend"], o["model"], CFG["signal_min_a"])
    print(f"== {what} done in {time.time() - t:.0f}s")
    c.close()


def run_evaluate(args):
    """python run_all.py evaluate [DRUG "Reaction"]"""
    from vigitrace import evaluate
    c = con()
    t = time.time()
    if len(args) >= 2:
        md = evaluate.evaluate_one(c, args[0].upper(), args[1])
        print(md)
        fn = f"{OUT}/evaluation/EVALUATE_{args[0].upper()}_{args[1]}.md".replace(" ", "_")
        os.makedirs(os.path.dirname(fn), exist_ok=True)
        open(fn, "w").write(md)
        print(f"\n(saved to {fn})")
    else:
        evaluate.evaluate_all(c, TARGETS, CFG["signal_min_a"])
    print(f"== evaluate done in {time.time() - t:.0f}s")
    c.close()


def run_investigate(args):
    """python run_all.py investigate DRUG "Reaction"  (after steps 2-5)"""
    from vigitrace import investigate
    if len(args) < 2:
        print('usage: python run_all.py investigate DRUG "Reaction"')
        return
    drug, pt = args[0].upper(), args[1]
    c = con()
    t = time.time()
    md = investigate.story(c, drug, pt, CFG["signal_min_a"])
    print(md)
    fn = f"{OUT}/reports/INVESTIGATE_{drug}_{pt}.md".replace(" ", "_")
    open(fn, "w").write(md)
    print(f"\n(saved to {fn}, {time.time() - t:.0f}s)")
    c.close()


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("step2", "step3", "step4", "flow"):
        run_flow(what, sys.argv[2:])
        sys.exit(0)
    if what in ("evaluate", "step5"):
        run_evaluate(sys.argv[2:])
        sys.exit(0)
    if what == "investigate":
        run_investigate(sys.argv[2:])
        sys.exit(0)
    steps = {"load": run_load, "e1": run_e1, "e2": run_e2, "e3": run_e3, "e4": run_e4, "e5": run_e5, "e7": run_e7}
    for k, fn in steps.items():
        if what in (k, "all"):
            t = time.time()
            print(f"== {k}")
            fn()
            print(f"== {k} done in {time.time() - t:.0f}s")
