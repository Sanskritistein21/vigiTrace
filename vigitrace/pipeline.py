"""Cleaning pipeline (Layer 2) with provenance capture.

Input : {src}_demo, {src}_drug, {src}_reac  (raw text tables, possibly with planted errors)
Output: {run}_cases  one row per report kept for analysis, with typed fields
        {run}_drug   drug rows with the standardized ingredient (drug_std)
        {run}_de     one row per (report, primary-suspect drug, reaction) for signal counting

Steps (each can be switched off for ablation, and each writes to `lineage`):
  P1_deleted    drop cases on FDA's delete list
  P2_version    keep the latest version of each case
  P3_drug_std   map verbatim drug names to an ingredient (coded prod_ai first,
                then a dictionary learned from the data, optionally fuzzy matching)
  P4_dedup      merge reports that describe the same case
  P5_age        convert ages to years; blank impossible values
  P6_ai_filter  drop AI-extracted reactions that the AI checker could not trace to the source
  P7_burst      drop reports flagged as a sender burst (only when asked to, as a repair)
  P8_term       map reaction names that are not MedDRA terms to the closest term (repair)
  P6_ai_check   for reports an AI model coded: use its notes as they are ('raw'), or keep only
                what the original report says ('checked': drop invented claims, restore dropped ones)
"""
from . import linkage
from . import provenance as prov

NORM = r"""trim(regexp_replace(regexp_replace(regexp_replace(upper(coalesce({x}, '')),
             '[^A-Z0-9 \-]', ' ', 'g'),
             '\b[0-9]+(\.[0-9]+)?\s*(MG|MCG|UG|G|ML|IU|UNITS?|%)\b', ' ', 'g'),
             '\s+', ' ', 'g'))"""

DEFAULTS = dict(
    use_delete=True,
    use_version=True,
    name_match="exact",      # exact | fuzzy | coded_only
    dedup="strict",          # strict | relaxed | linkage | off
    linkage_drugs=None,      # drugs whose reports the record-linkage step compares (None = all)
    use_age=True,
    ai_filter=False,         # drop AI-extracted reactions flagged as unsupported
    drop_reports=None,       # list of primaryids to remove (burst repair)
    term_fix=False,          # map non-MedDRA reaction names to the closest MedDRA term
    ai_mode=None,            # None (legacy) | 'raw' | 'checked'  - used when {src}_ai_coded exists
    dedup_on_source=False,   # duplicates are matched on the reported reactions, before any AI step
    log=True,
)


def norm(x):
    return NORM.format(x=x)


def run_pipeline(con, src="raw", run="base", **opts):
    o = {**DEFAULTS, **opts}
    log = o["log"]
    if log:
        prov.init(con)
        prov.clear_run(con, run)

    has_origin = "origin" in [r[0] for r in con.execute(f"DESCRIBE {src}_reac").fetchall()]

    # ---- P1 / P2: which report versions enter the analysis ----------------
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _demo AS
        SELECT *, try_cast(caseversion AS INT) AS ver FROM {src}_demo""")
    if o["use_delete"]:
        if log:
            prov.log_sql(con, run, "pipeline", "P1_deleted", "FDA delete list",
                         "SELECT primaryid, 'case' field, 'present' old_value, 'removed' new_value "
                         "FROM _demo WHERE caseid IN (SELECT caseid FROM raw_deleted)")
        con.execute("DELETE FROM _demo WHERE caseid IN (SELECT caseid FROM raw_deleted)")
    if o["use_version"]:
        con.execute("""CREATE OR REPLACE TEMP TABLE _old AS
            SELECT primaryid FROM (SELECT primaryid, row_number() OVER
                (PARTITION BY caseid ORDER BY ver DESC NULLS LAST, primaryid DESC) rn FROM _demo) WHERE rn > 1""")
        if log:
            prov.log_sql(con, run, "pipeline", "P2_version", "keep latest caseversion",
                         "SELECT primaryid, 'version' field, 'older' old_value, 'removed' new_value FROM _old")
        con.execute("DELETE FROM _demo WHERE primaryid IN (SELECT primaryid FROM _old)")
    if o["drop_reports"]:
        con.execute("CREATE OR REPLACE TEMP TABLE _drop AS SELECT unnest(?) AS primaryid", [list(o["drop_reports"])])
        if log:
            prov.log_sql(con, run, "pipeline", "P7_burst", "drop flagged burst reports",
                         "SELECT primaryid, 'report' field, 'present' old_value, 'removed' new_value "
                         "FROM _demo WHERE primaryid IN (SELECT primaryid FROM _drop)")
        con.execute("DELETE FROM _demo WHERE primaryid IN (SELECT primaryid FROM _drop)")

    # ---- P5: age to years ---------------------------------------------------
    con.execute("""CREATE OR REPLACE TEMP TABLE _cases AS SELECT
        primaryid, caseid, ver, nullif(sex, '') AS sex, nullif(event_dt, '') AS event_dt,
        nullif(fda_dt, '') AS fda_dt, nullif(occr_country, '') AS country, nullif(occp_cod, '') AS occp_cod,
        nullif(rept_cod, '') AS rept_cod, nullif(e_sub, '') AS e_sub, nullif(mfr_sndr, '') AS mfr_sndr,
        try_cast(age AS DOUBLE) AS age_raw, nullif(age_cod, '') AS age_cod,
        try_cast(age AS DOUBLE) * CASE age_cod WHEN 'YR' THEN 1 WHEN 'DEC' THEN 10 WHEN 'MON' THEN 1/12.0
              WHEN 'WK' THEN 1/52.0 WHEN 'DY' THEN 1/365.0 WHEN 'HR' THEN 1/8760.0 END AS age_yr
        FROM _demo""")
    if o["use_age"]:
        if log:
            prov.log_sql(con, run, "pipeline", "P5_age", "age > 120 years set to missing",
                         "SELECT primaryid, 'age' field, CAST(age_raw AS VARCHAR) || ' ' || coalesce(age_cod,'') old_value, "
                         "NULL new_value FROM _cases WHERE age_yr > 120")
        con.execute("UPDATE _cases SET age_yr = NULL WHERE age_yr > 120")
    else:
        con.execute("UPDATE _cases SET age_yr = age_raw")  # naive: ignore units
    con.execute("UPDATE _cases SET age_yr = round(age_yr, 0)")

    # ---- P3: drug-name standardization -------------------------------------
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _drug AS
        SELECT d.primaryid, try_cast(d.drug_seq AS INT) drug_seq, d.role_cod,
               d.drugname, nullif(upper(trim(d.prod_ai)), '') AS prod_ai, {norm('d.drugname')} AS name_norm
        FROM {src}_drug d SEMI JOIN _cases c ON d.primaryid = c.primaryid""")
    # dictionary learned from rows that carry both a verbatim name and a coded ingredient
    con.execute("""CREATE OR REPLACE TEMP TABLE _dict AS
        SELECT name_norm, arg_max(prod_ai, n) AS ingredient FROM
          (SELECT name_norm, prod_ai, count(*) n FROM _drug WHERE prod_ai IS NOT NULL AND name_norm <> '' GROUP BY ALL)
        GROUP BY name_norm""")
    con.execute("""CREATE OR REPLACE TEMP TABLE _known AS SELECT DISTINCT prod_ai AS ingredient FROM _drug WHERE prod_ai IS NOT NULL""")
    mode = o["name_match"]
    con.execute("""ALTER TABLE _drug ADD COLUMN drug_std VARCHAR; ALTER TABLE _drug ADD COLUMN std_rule VARCHAR""")
    con.execute("UPDATE _drug SET drug_std = prod_ai, std_rule = 'coded ingredient' WHERE prod_ai IS NOT NULL")
    if mode != "coded_only":
        con.execute("""UPDATE _drug SET drug_std = k.ingredient, std_rule = 'dictionary'
                       FROM _dict k WHERE _drug.drug_std IS NULL AND _drug.name_norm = k.name_norm""")
        con.execute("""UPDATE _drug SET drug_std = name_norm, std_rule = 'is ingredient name'
                       WHERE drug_std IS NULL AND name_norm IN (SELECT ingredient FROM _known)""")
    if mode == "fuzzy":
        # repair: map unmapped names to the closest known ingredient (Jaro-Winkler >= 0.93)
        con.execute("""CREATE OR REPLACE TEMP TABLE _fz AS
            SELECT u.name_norm, arg_max(k.ingredient, jaro_winkler_similarity(u.name_norm, k.ingredient)) ingredient,
                   max(jaro_winkler_similarity(u.name_norm, k.ingredient)) sim
            FROM (SELECT DISTINCT name_norm FROM _drug WHERE drug_std IS NULL AND length(name_norm) >= 5) u
            CROSS JOIN (SELECT ingredient FROM _known WHERE length(ingredient) >= 5) k
            WHERE abs(length(u.name_norm) - length(k.ingredient)) <= 3
            GROUP BY u.name_norm HAVING max(jaro_winkler_similarity(u.name_norm, k.ingredient)) >= 0.93""")
        con.execute("""UPDATE _drug SET drug_std = f.ingredient, std_rule = 'fuzzy match'
                       FROM _fz f WHERE _drug.drug_std IS NULL AND _drug.name_norm = f.name_norm""")
    con.execute("UPDATE _drug SET drug_std = nullif(name_norm, ''), std_rule = 'unmapped' WHERE drug_std IS NULL")
    if log:
        for rule, n in con.execute("SELECT std_rule, count(*) FROM _drug GROUP BY 1").fetchall():
            prov.log_rule(con, run, "pipeline", "P3_drug_std", rule, n)
        prov.log_sql(con, run, "pipeline", "P3_drug_std", "fuzzy match / unmapped names",
                     "SELECT primaryid, 'drug' field, drugname old_value, coalesce(drug_std,'') || ' [' || std_rule || ']' new_value "
                     "FROM _drug WHERE std_rule IN ('fuzzy match') OR (std_rule = 'unmapped' AND role_cod = 'PS')")

    # ---- reactions (and the AI filter, Layer 3) -----------------------------
    origin = "origin" if has_origin else "'report'"
    supported = "ai_supported" if has_origin else "TRUE"
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _reac AS
        SELECT r.primaryid, r.pt, {origin} AS origin, {supported} AS ai_supported
        FROM {src}_reac r SEMI JOIN _cases c ON r.primaryid = c.primaryid""")
    if o["term_fix"]:
        # reference list of MedDRA preferred terms = the terms the FDA coded in the original release
        con.execute("CREATE TEMP TABLE IF NOT EXISTS _meddra AS SELECT DISTINCT pt FROM raw_reac WHERE pt IS NOT NULL")
        con.execute("""CREATE OR REPLACE TEMP TABLE _tf AS
            SELECT u.pt, arg_max(m.pt, jaro_winkler_similarity(lower(u.pt), lower(m.pt))) AS term,
                   max(jaro_winkler_similarity(lower(u.pt), lower(m.pt))) AS sim
            FROM (SELECT DISTINCT pt FROM _reac WHERE length(pt) >= 5 AND pt NOT IN (SELECT pt FROM _meddra)) u
            CROSS JOIN _meddra m
            WHERE abs(length(u.pt) - length(m.pt)) <= 2
            GROUP BY u.pt HAVING max(jaro_winkler_similarity(lower(u.pt), lower(m.pt))) >= 0.93""")
        if log:
            prov.log_sql(con, run, "pipeline", "P8_term", "reaction name mapped to closest MedDRA term",
                         "SELECT r.primaryid, 'reaction' field, r.pt old_value, t.term new_value FROM _reac r JOIN _tf t USING (pt)")
        con.execute("UPDATE _reac SET pt = t.term FROM _tf t WHERE _reac.pt = t.pt")
    coded = con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{src}_ai_coded'").fetchone()[0]
    if o["ai_mode"] and coded and has_origin:
        con.execute(f"CREATE OR REPLACE TEMP TABLE _coded AS SELECT DISTINCT primaryid FROM {src}_ai_coded")
        if o["ai_mode"] == "checked" and log:
            prov.log_sql(con, run, "ai", "P6_ai_check", "AI claim not in the original report removed",
                         "SELECT primaryid, 'reaction' field, pt old_value, 'removed' new_value FROM _reac "
                         "WHERE origin = 'ai' AND primaryid IN (SELECT primaryid FROM _coded) "
                         "AND pt NOT IN (SELECT r2.pt FROM _reac r2 WHERE r2.primaryid = _reac.primaryid AND r2.origin = 'report')")
            prov.log_sql(con, run, "ai", "P6_ai_check", "reaction the AI left out restored from the original report",
                         "SELECT primaryid, 'reaction' field, NULL old_value, pt new_value FROM _reac "
                         "WHERE origin = 'report' AND primaryid IN (SELECT primaryid FROM _coded) "
                         "AND pt NOT IN (SELECT r2.pt FROM _reac r2 WHERE r2.primaryid = _reac.primaryid AND r2.origin = 'ai')")
        keep_ai = "origin = 'ai'" if o["ai_mode"] == "raw" else "origin = 'report'"
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _reac_src AS SELECT * FROM _reac WHERE origin = 'report'""")
        con.execute(f"""DELETE FROM _reac WHERE CASE WHEN primaryid IN (SELECT primaryid FROM _coded)
                        THEN NOT ({keep_ai}) ELSE origin <> 'report' END""")
    else:
        con.execute("CREATE OR REPLACE TEMP TABLE _reac_src AS SELECT * FROM _reac WHERE origin = 'report'")
    if o["ai_filter"] and has_origin:
        if log:
            prov.log_sql(con, run, "ai", "P6_ai_filter", "drop AI claims not traceable to source",
                         "SELECT primaryid, 'reaction' field, pt old_value, 'removed' new_value FROM _reac "
                         "WHERE origin = 'ai' AND NOT coalesce(ai_supported, FALSE)")
        con.execute("DELETE FROM _reac WHERE origin = 'ai' AND NOT coalesce(ai_supported, FALSE)")

    # ---- P4: deduplication ---------------------------------------------------
    con.execute("""CREATE OR REPLACE TEMP TABLE _sig AS
        SELECT c.primaryid, c.age_yr, c.sex, c.event_dt, c.country,
               d.drugs, r.pts
        FROM _cases c
        JOIN (SELECT primaryid, array_to_string(list_sort(list_distinct(list(drug_std))), '|') drugs
              FROM _drug WHERE role_cod IN ('PS','SS') GROUP BY 1) d USING (primaryid)
        JOIN (SELECT primaryid, array_to_string(list_sort(list_distinct(list(pt))), '|') pts
              FROM {reac_for_dedup} GROUP BY 1) r USING (primaryid)""".format(
        reac_for_dedup="_reac_src" if o["dedup_on_source"] else "_reac"))
    if o["dedup"] != "off":
        if o["dedup"] in ("strict", "linkage"):
            # classic rule: all key fields must be present and equal
            key = "age_yr, sex, event_dt, country, drugs, pts"
            cond = "age_yr IS NOT NULL AND sex IS NOT NULL AND event_dt IS NOT NULL"
        else:
            # repair: tolerate a missing age (match on the remaining fields)
            key = "sex, event_dt, country, drugs, pts"
            cond = "sex IS NOT NULL AND event_dt IS NOT NULL"
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _dups AS
            SELECT primaryid, keep FROM (
              SELECT primaryid, first_value(primaryid) OVER w AS keep, row_number() OVER w AS rn
              FROM _sig WHERE {cond}
              WINDOW w AS (PARTITION BY {key} ORDER BY primaryid DESC)) WHERE rn > 1""")
        if log:
            prov.log_sql(con, run, "pipeline", "P4_dedup", f"{'strict' if o['dedup'] == 'linkage' else o['dedup']} duplicate rule",
                         "SELECT primaryid, 'report' field, 'present' old_value, 'merged into ' || keep new_value FROM _dups")
        con.execute("DELETE FROM _cases WHERE primaryid IN (SELECT primaryid FROM _dups)")
    if o["dedup"] == "linkage":
        # after the exact rule: probabilistic record linkage (survives missing ages and dates)
        reac_t = "_reac_src" if o["dedup_on_source"] else "_reac"
        linkage.pairs(con, "_cases", "_drug", reac_t, src, o["linkage_drugs"])
        if log:
            prov.log_sql(con, run, "pipeline", "P4_dedup", "record linkage (agreement on rare values)",
                         "SELECT dup AS primaryid, 'report' field, 'present' old_value, "
                         "'linked to ' || max(keep) || ' (' || CAST(round(max(bits)) AS INT) || ' bits)' new_value FROM _links GROUP BY dup")
        con.execute("DELETE FROM _cases WHERE primaryid IN (SELECT dup FROM _links)")

    # ---- outputs -------------------------------------------------------------
    con.execute(f"CREATE OR REPLACE TABLE {run}_cases AS SELECT * FROM _cases")
    con.execute(f"CREATE OR REPLACE TABLE {run}_drug AS SELECT d.* FROM _drug d SEMI JOIN _cases c ON d.primaryid=c.primaryid")
    con.execute(f"""CREATE OR REPLACE TABLE {run}_de AS
        SELECT DISTINCT d.primaryid, d.drug_std AS drug, r.pt
        FROM {run}_drug d JOIN _reac r ON d.primaryid = r.primaryid
        WHERE d.role_cod = 'PS' AND d.drug_std IS NOT NULL""")
    con.execute(f"""CREATE OR REPLACE TABLE {run}_reac AS
        SELECT r.* FROM _reac r SEMI JOIN _cases c ON r.primaryid=c.primaryid""")
    if o["dedup_on_source"]:
        con.execute(f"""CREATE OR REPLACE TABLE {run}_reac_src AS
            SELECT r.* FROM _reac_src r SEMI JOIN _cases c ON r.primaryid=c.primaryid""")
    return con.execute(f"SELECT count(*) FROM {run}_cases").fetchone()[0]
