"""Stream A: the "real-world" pipeline that vigiTrace audits.

  A1  cleaning   : Bioconductor package `faers` (v1.11.0), function dedup_faers_ascii(), run unchanged in R
                   (delete list -> latest case version -> 8-field multi-source duplicate matching)
  A2  drug names : the FDA's own active-ingredient field (prod_ai), as delivered
  A3  AI step    : for reports an AI model coded, its reaction list is used as is (no checker)

The `faers` package does not write row-level logs, so vigiTrace RECOVERS the provenance by
comparing the tool's input with its output and classifying every removed report.
"""
import os
import subprocess
import tempfile

import pandas as pd

from . import pipeline
from . import provenance as prov

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cols(con, t):
    return [r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()]


def faers_dedup(con, src="raw"):
    """Export {src} for the faers package, run its dedup in R, return (kept primaryids, R's message)."""
    d = tempfile.mkdtemp(prefix="faersA_")
    q = lambda sql, f: con.execute(f"COPY ({sql}) TO '{d}/{f}' (HEADER, DELIMITER ',')")
    q(f"""SELECT primaryid, caseid, caseversion, i_f_code, event_dt, fda_dt, age, age_cod, sex, reporter_country
          FROM {src}_demo""", "demo.csv")
    q(f"SELECT primaryid, drug_seq, drugname FROM {src}_drug", "drug.csv")
    q(f"SELECT primaryid, indi_drug_seq, indi_pt FROM {src}_indi", "indi.csv")
    q(f"SELECT primaryid, dsg_drug_seq, start_dt FROM {src}_ther", "ther.csv")
    where = "WHERE origin = 'report'" if "origin" in _cols(con, f"{src}_reac") else ""
    q(f"SELECT primaryid, pt FROM {src}_reac {where}", "reac.csv")
    q("SELECT DISTINCT caseid FROM raw_deleted", "deleted.csv")
    out = os.path.join(d, "kept.csv")
    r = subprocess.run(["Rscript", os.path.join("tools", "faers_dedup.R"), d, out],
                       capture_output=True, text=True, cwd=HERE)
    if r.returncode != 0:
        raise RuntimeError("faers dedup failed:\n" + r.stderr[-2000:])
    return pd.read_csv(out, dtype=str).primaryid.tolist(), r.stdout.strip().splitlines()[-1]


def recover_provenance(con, src, kept, run="A"):
    """Rebuild a lineage record for the external tool by diffing its input and output."""
    con.execute("CREATE OR REPLACE TABLE _keptA AS SELECT unnest(?) AS primaryid", [kept])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _goneA AS
        SELECT d.primaryid, d.caseid FROM {src}_demo d ANTI JOIN _keptA k USING (primaryid)""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _keptcase AS
        SELECT DISTINCT d.caseid FROM {src}_demo d SEMI JOIN _keptA k USING (primaryid)""")
    prov.init(con)
    prov.clear_run(con, run)
    base = "SELECT g.primaryid, 'report' field, 'present' old_value, 'removed' new_value FROM _goneA g "
    prov.log_sql(con, run, "pipeline", "A_faers_dedup", "FDA delete list (recovered by diff)",
                 base + "WHERE g.caseid IN (SELECT caseid FROM raw_deleted)")
    prov.log_sql(con, run, "pipeline", "A_faers_dedup", "older case version (recovered by diff)",
                 base + "WHERE g.caseid NOT IN (SELECT caseid FROM raw_deleted) AND g.caseid IN (SELECT caseid FROM _keptcase)")
    prov.log_sql(con, run, "pipeline", "A_faers_dedup", "multi-source duplicate, 8-field match (recovered by diff)",
                 base + "WHERE g.caseid NOT IN (SELECT caseid FROM raw_deleted) AND g.caseid NOT IN (SELECT caseid FROM _keptcase)")
    return con.execute(f"SELECT rule, count(*) n FROM lineage WHERE run = '{run}' GROUP BY 1 ORDER BY 2 DESC").df()


def run(con, src="raw", run="A"):
    """Run the whole of Stream A on {src}; outputs {run}_cases/_drug/_de/_reac like the vigiTrace pipeline."""
    kept, msg = faers_dedup(con, src)
    lineage = recover_provenance(con, src, kept, run)
    tin = f"{run}in"
    for t in ("demo", "drug", "indi", "ther"):
        con.execute(f"CREATE OR REPLACE TABLE {tin}_{t} AS SELECT * FROM {src}_{t} SEMI JOIN _keptA USING (primaryid)")
    rc = _cols(con, f"{src}_reac")
    if "origin" not in rc:
        reac = f"SELECT *, 'report' AS origin, TRUE AS ai_supported FROM {src}_reac"
    elif con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{src}_ai_coded'").fetchone()[0]:
        # A3: reports the model coded carry only the model's reactions (dropped ones are lost, invented ones kept)
        reac = f"""SELECT * FROM {src}_reac WHERE (primaryid IN (SELECT primaryid FROM {src}_ai_coded)) = (origin = 'ai')"""
    else:
        reac = f"SELECT * FROM {src}_reac"
    con.execute(f"CREATE OR REPLACE TABLE {tin}_reac AS SELECT * FROM ({reac}) SEMI JOIN _keptA USING (primaryid)")
    # A2: FDA ingredient field only; no AI filter; no further cleaning (the external tool already ran)
    pipeline.run_pipeline(con, tin, run, use_delete=False, use_version=False, dedup="off",
                          name_match="coded_only", ai_filter=False, log=False)
    return dict(message=msg, lineage=lineage, kept=len(kept))
