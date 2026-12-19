"""The vigiTrace prototype, in one strict order.

  Step 1  load      the original FDA reports (raw_*), never changed afterwards
  Step 2  plant     ONE copy with 8 kinds of planted errors (pl_*) + an answer key only we see
  Step 3  Stream A  the real-world pipeline on the planted copy:
                    clean (Bioconductor 'faers') -> AI notes on the kept reports (unchecked) -> signals
  Step 4  vigiTrace on the same planted copy:
                    data-quality scorecard -> its own cleaning (every change logged) -> its own AI notes,
                    each checked against the original report -> audit of what Stream A's cleaning and AI
                    did -> detectors -> Shapley attribution of the fixes (and their interactions) ->
                    fixes applied -> corrected signal
Neither stream ever reads the answer key or the original reports' true signals.
`python run_all.py investigate DRUG "Reaction"` tells the story of one signal from vigiTrace's own
results, as a regulator would see it. Comparing the two streams with the answer key and the truth is
a separate step that only we run: `python run_all.py evaluate` (see vigitrace/evaluate.py).
"""
import math
import os
import time

import pandas as pd

from . import ai_real, attribute, checks, detect, pipeline, plant, signals, stream_a

OUT = "results/flow"
# vigiTrace's own cleaning before any fix: delete list, latest version, impossible ages, strict
# duplicates on the reported reactions; AI notes used as they come (the check is one of the fixes)
VT_BASE = dict(dedup="strict", name_match="exact", term_fix=False, ai_mode="raw", dedup_on_source=True)


def _save(df, name):
    os.makedirs(OUT, exist_ok=True)
    df.to_csv(f"{OUT}/{name}.csv", index=False)
    print(f"  wrote {OUT}/{name}.csv ({len(df)} rows)")
    return df


def _ids(con, sql, params=()):
    return {r[0] for r in con.execute(sql, list(params)).fetchall()}


# ---------------------------------------------------------------------------------------------
def step2_plant(con, targets, rates=None, seed=2026):
    print("Step 2: planting errors into one copy of the FDA data (the original stays untouched)")
    summary = plant.plant_all(con, targets, rates, seed)
    key = plant.save_key(con, "results/answer_key/answer_key.csv")
    print(f"  wrote results/answer_key/answer_key.csv ({len(key)} planted errors) - used only by `evaluate`")
    summary["dimension"] = summary.error.map(plant.DIMENSION)
    return _save(summary, "step2_planted_summary")


# ---------------------------------------------------------------------------------------------
def step3_stream_a(con, targets, backend="ollama", model="llama3.2", n_sample=60, seed=2026, min_a=3):
    print("Step 3: Stream A - clean, then AI notes on the kept reports, then signals")
    # 3a. cleaning with the published tool; it keeps no log, so the history is recovered by diff
    kept, msg = stream_a.faers_dedup(con, "pl")
    print("  " + msg)
    lin = stream_a.recover_provenance(con, "pl", kept, "A")
    _save(lin, "step3_streamA_cleaning")
    for t in ("demo", "drug", "indi", "ther", "outc"):
        con.execute(f"CREATE OR REPLACE TABLE Ain_{t} AS SELECT * FROM pl_{t} SEMI JOIN _keptA USING (primaryid)")
    con.execute("CREATE OR REPLACE TABLE Ain_reac AS SELECT * FROM pl_reac SEMI JOIN _keptA USING (primaryid)")

    # 3b. the AI reads the kept reports of the signals we study (a seeded sample per signal)
    sample = ai_real.sample_ids(con, targets, n=n_sample, seed=seed, src="pl")
    con.execute("CREATE OR REPLACE TABLE pl_ai_sample AS SELECT unnest(?::VARCHAR[]) primaryid", [sample])
    ai_ids = sorted(set(sample) & set(kept))
    cache = None
    if backend != "none":
        print(f"  AI step ({backend}/{model}) on {len(ai_ids)} kept reports")
        cache = ai_real.run_model(con, "Ain", ai_ids, backend=backend, model=model, cache_dir=f"{OUT}/ai_notes")
        cl, rp = ai_real.load_into(con, "Ain", cache, ai_ids)
        cl = cl.merge(con.execute("SELECT primaryid, upper(prod_ai) drug FROM Ain_drug WHERE role_cod='PS'").df(),
                      on="primaryid", how="left") if len(cl) else cl
        _save(cl, "step3_streamA_ai_claims")
        _save(rp, "step3_streamA_ai_reports")
    else:
        con.execute("CREATE OR REPLACE TABLE Ain_ai_coded (primaryid VARCHAR)")
        print("  AI step skipped (--backend none)")

    # 3c. signals: FDA ingredient field only, AI notes used as they are, no further cleaning
    pipeline.run_pipeline(con, "Ain", "A", use_delete=False, use_version=False, dedup="off", use_age=False,
                          name_match="coded_only", ai_mode="raw", dedup_on_source=True, log=False)
    sig = signals.ror(con, "A", targets, min_a)
    _save(sig, "step3_streamA_signals")
    return dict(cache=cache, kept=len(kept))


# ---------------------------------------------------------------------------------------------
def _quality_inputs(con, drug, pt):
    """Data-quality scorecard, part 1: the signal's reports in the planted copy, before any cleaning."""
    con.execute("""CREATE OR REPLACE TEMP TABLE _P AS SELECT DISTINCT d.primaryid FROM pl_drug d JOIN pl_reac r USING (primaryid)
                   WHERE d.role_cod='PS' AND upper(d.prod_ai)=? AND r.pt=? AND r.origin='report'""", [drug, pt])
    q = lambda cond: con.execute(f"SELECT avg(({cond})::INT) FROM pl_features WHERE primaryid IN (SELECT primaryid FROM _P)").fetchone()[0] or 0
    R = checks.RULES
    return {
        "completeness: average vigiGrade score": con.execute(
            "SELECT avg(completeness) FROM pl_features WHERE primaryid IN (SELECT primaryid FROM _P)").fetchone()[0],
        "completeness: well-documented (score > 0.8)": q("completeness > 0.8"),
        "completeness: age missing": q(R["age missing"][2]),
        "validity: impossible age (> 120 years)": q(R["age > 120 years"][2]),
        "consistency: event date after FDA receipt or before drug start":
            q(f"({R['event after FDA receipt'][2]}) OR ({R['event before drug start'][2]})"),
        "timeliness: expedited report sent late": q(R["expedited report late (>15 days)"][2]),
    }


def _set_drugs(targets):
    """Record linkage compares the reports of the drugs under study (blocking keeps it fast)."""
    VT_BASE["linkage_drugs"] = sorted({d for d, _ in targets})


# the general cleaning fixes (no burst drop, no AI): used to clean the ORIGINAL reports into the true signal
GENERAL_FIXES = dict(dedup="linkage", name_match="fuzzy", term_fix=True)


def step4_vigitrace(con, targets, cache=None, backend="ollama", model="llama3.2", min_a=3):
    _set_drugs(targets)
    print("Step 4: vigiTrace - quality scorecard, own cleaning, own AI notes + check, audit of Stream A, Shapley, fixes")
    t0 = time.time()
    # 4a. reporting layer: vigiGrade-style completeness and rule checks on the planted copy
    checks.build_report_features(con, "pl", name="pl_features")

    # 4b. its own cleaning (no AI yet), every change logged
    pipeline.run_pipeline(con, "pl", "vt0", **{**VT_BASE, "ai_mode": None})
    kept = _ids(con, "SELECT primaryid FROM vt0_cases")

    # 4c. its own AI notes on the reports IT kept (same model; a report already read is not read again)
    sample = _ids(con, "SELECT primaryid FROM pl_ai_sample")
    ai_ids = sorted(sample & kept)
    if backend != "none":
        cache = ai_real.run_model(con, "pl", ai_ids, backend=backend, model=model, cache_dir=f"{OUT}/ai_notes")
        cl, rp = ai_real.with_ai(con, cache, src="pl", out="plv", ids=ai_ids)
        _save(cl, "step4_vigitrace_ai_claims")
    else:
        for t in ("demo", "drug", "indi", "ther", "outc"):
            con.execute(f"CREATE OR REPLACE VIEW plv_{t} AS SELECT * FROM pl_{t}")
        con.execute("CREATE OR REPLACE TABLE plv_reac AS SELECT * FROM pl_reac")
        con.execute("CREATE OR REPLACE TABLE plv_ai_coded (primaryid VARCHAR)")
    pipeline.run_pipeline(con, "plv", "vt", **VT_BASE)
    _save(con.execute("""SELECT layer, step, rule, count(*) changes FROM lineage WHERE run='vt'
                         GROUP BY ALL ORDER BY step""").df(), "step4_vigitrace_cleaning")

    rows_q, rows_sig, rows_phi, rows_int, rows_audit = [], [], [], [], []
    con.execute("CREATE TABLE IF NOT EXISTS vt_final (drug VARCHAR, pt VARCHAR, kind VARCHAR, primaryid VARCHAR)")
    for drug, pt in targets:
        print(f"  {drug} - {pt}")
        # findings on vigiTrace's own cleaned data
        f = detect.flow_findings(con, "plv", "vt", drug, pt)
        # audit of Stream A: the same detectors on Stream A's output (its AI notes live in Ain)
        fa = {"hidden_duplicates": detect.likely_duplicates(con, "A", "Ain", drug, pt),
              "name_variants": detect.name_variants(con, "A", drug),
              "term_variants": detect.term_variants(con, "A", drug, pt),
              "sender_burst": f["sender_burst"],
              "ai_issues": detect.ai_issues(con, "Ain", drug, pt)}
        a_lin = con.execute("""SELECT rule, count(*) n FROM lineage WHERE run='A' AND primaryid IN
              (SELECT d.primaryid FROM pl_drug d JOIN pl_reac r USING (primaryid)
               WHERE d.role_cod='PS' AND upper(d.prod_ai)=? AND r.pt=?) GROUP BY 1""", [drug, pt]).fetchall()
        rows_audit.append(dict(drug=drug, pt=pt,
                               streamA_cleaning="; ".join(f"{n} removed as {r.replace(' (recovered by diff)', '')}" for r, n in a_lin) or "nothing",
                               **{f"missed_{k}": v["n"] for k, v in fa.items()},
                               **{f"evidence_{k}": v["evidence"] for k, v in fa.items()}))

        # Shapley over the fixes vigiTrace's detectors call for (every on/off combination)
        reps = detect.flow_repairs(f)
        runs, phi, inter = attribute.by_repairs(con, drug, pt, reps, run_src="plv", min_a=min_a, base=VT_BASE)
        base_row, full = runs.iloc[0], runs.iloc[-1]
        order = sorted(phi, key=lambda k: -abs(phi[k]))
        for k in order:
            rows_phi.append(dict(drug=drug, pt=pt, fix=k, phi=phi[k], effect_pct=(math.exp(phi[k]) - 1) * 100,
                                 evidence=f[k]["evidence"], suggested_fix=f[k]["fix"]))
        for (i, j), v in inter.items():
            rows_int.append(dict(drug=drug, pt=pt, fix_1=i, fix_2=j, interaction=v))
        rows_sig.append(dict(drug=drug, pt=pt, a_before=int(base_row.a), ROR_before=base_row.ROR,
                             signal_before=bool(base_row.signal), a_fixed=int(full.a), ROR_fixed=full.ROR,
                             signal_fixed=bool(full.signal), fix_order=" > ".join(order) or "none"))

        # the corrected run: vigiTrace's final decisions for this signal are kept (its own output only;
        # the answer key is never read here - comparing with it is the separate `evaluate` command)
        opts = dict(VT_BASE)
        for r in reps.values():
            opts.update(r)
        pipeline.run_pipeline(con, "plv", "vtfix", **{**opts, "log": True})
        con.execute("DELETE FROM vt_final WHERE drug = ? AND pt = ?", [drug, pt])
        con.execute("""INSERT INTO vt_final
            SELECT ?, ?, 'removed', primaryid FROM lineage WHERE run='vtfix' AND step IN ('P1_deleted','P2_version','P4_dedup','P7_burst')
            UNION ALL SELECT ?, ?, 'counted_for_drug', primaryid FROM vtfix_de WHERE drug = ?
            UNION ALL SELECT ?, ?, 'counted_for_signal', primaryid FROM vtfix_de WHERE drug = ? AND pt = ?
            UNION ALL SELECT ?, ?, 'age_blanked', primaryid FROM lineage WHERE run='vtfix' AND step='P5_age'""",
                    [drug, pt, drug, pt, drug, drug, pt, drug, pt, drug, pt])

        # data-quality scorecard (about 10 measures)
        q = _quality_inputs(con, drug, pt)
        n_pair = max(len(_ids(con, "SELECT primaryid FROM _P")), 1)
        n_drug = max(len(_ids(con, "SELECT DISTINCT primaryid FROM pl_drug WHERE role_cod='PS' AND upper(prod_ai)=?", [drug])), 1)
        q["uniqueness: duplicates or old versions removed"] = len(
            _ids(con, "SELECT primaryid FROM lineage WHERE run='vtfix' AND step IN ('P2_version','P4_dedup') AND primaryid IN (SELECT primaryid FROM _P)")) / n_pair
        q["standardisation: misspelled drug names (share of the drug's reports)"] = f["name_variants"]["n"] / n_drug
        q["standardisation: reaction names that are not MedDRA terms"] = f["term_variants"]["n"] / n_pair
        q["outside pressure: reports from a sender burst"] = f["sender_burst"]["n"] / n_pair
        q["AI fidelity: AI notes that changed this signal"] = f["ai_issues"]["n"] / n_pair
        for k, v in q.items():
            rows_q.append(dict(drug=drug, pt=pt, measure=k, value=v))

    _save(pd.DataFrame(rows_q), "step4_quality_scorecard")
    _save(pd.DataFrame(rows_audit), "step4_audit_of_streamA")
    _save(pd.DataFrame(rows_sig), "step4_vigitrace_signals")
    _save(pd.DataFrame(rows_phi), "step4_shapley")
    _save(pd.DataFrame(rows_int), "step4_interactions")
    print(f"  step 4 done in {time.time() - t0:.0f}s")


