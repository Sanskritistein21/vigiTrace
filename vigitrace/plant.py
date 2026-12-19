"""Step 2 of the flow: ONE planted copy of the FDA data, with an answer key only we see.

The original FAERS tables (raw_*) are never changed. All 10 target signals get their
errors planted into the same copy (pl_*), so both streams later receive exactly one
dataset and nobody downstream is told what was planted.

Eight kinds of error (the data-quality dimension each one breaks):
  DUP           uniqueness       a report is sent again under a new case ID (same content)
  OLD_VERSION   uniqueness       an older version of a case is left in next to the current one
  MISS_AGE      completeness     age is left blank
  BAD_AGE       validity         age typed in months but coded as years (e.g. 45 -> 540 years)
  DATE_ERR      consistency      event date after the FDA received the report (a typing error in the year)
  NAME_VAR      standardisation  the drug is written misspelled, with no coded ingredient
  REAC_VARIANT  standardisation  the reaction is written misspelled (not a MedDRA term)
  BURST         outside pressure one new sender files a flood of reports for the signal on one day
Errors in the AI step are not planted: they come from the real AI model itself (step 3).

Errors are planted in this fixed order with seeded choices, so the copy is reproducible.
Copies (DUP, OLD_VERSION) are made first, from the untouched reports, so later errors on
the original make copy and original disagree - the "domino effect" a cleaning rule must survive.
"""
import os

TYPES = ["DUP", "OLD_VERSION", "MISS_AGE", "BAD_AGE", "DATE_ERR", "NAME_VAR", "REAC_VARIANT", "BURST"]
DIMENSION = {"DUP": "uniqueness", "OLD_VERSION": "uniqueness", "MISS_AGE": "completeness",
             "BAD_AGE": "validity", "DATE_ERR": "consistency", "NAME_VAR": "standardisation (drug)",
             "REAC_VARIANT": "standardisation (reaction)", "BURST": "outside pressure"}
LABEL = {"DUP": "Duplicate report", "OLD_VERSION": "Old case version left in", "MISS_AGE": "Missing age",
         "BAD_AGE": "Impossible age", "DATE_ERR": "Impossible event date", "NAME_VAR": "Misspelled drug name",
         "REAC_VARIANT": "Misspelled reaction", "BURST": "Sender burst"}
DEFAULT_RATES = {"DUP": 0.30, "OLD_VERSION": 0.20, "MISS_AGE": 0.60, "BAD_AGE": 0.10,
                 "DATE_ERR": 0.10, "NAME_VAR": 0.10, "REAC_VARIANT": 0.20, "BURST": 0.30}
TABLES = ("demo", "drug", "reac", "indi", "ther", "outc")


def misspell(name):
    """Swap two letters near the end: DUPILUMAB -> DUPILUAMB, Conjunctivitis -> Conjunctiviits."""
    if len(name) < 5:
        return name + "e"
    i = len(name) - 3
    return name[:i] + name[i + 1] + name[i] + name[i + 2:]


def _pick(con, table, n, salt):
    return [r[0] for r in con.execute(
        f"SELECT primaryid FROM {table} ORDER BY hash(primaryid || ?) LIMIT ?", [salt, int(n)]).fetchall()]


def _ids(con, name, ids):
    con.execute(f"CREATE OR REPLACE TEMP TABLE {name} AS SELECT unnest(?::VARCHAR[]) AS primaryid", [list(ids)])


def _copy_reports(con, out, sel, prefix, caseid_expr, extra_demo=""):
    """Copy every row of the selected reports under new primaryids (prefix || primaryid)."""
    con.execute(f"""INSERT INTO {out}_demo SELECT * REPLACE ('{prefix}' || primaryid AS primaryid,
                    {caseid_expr} AS caseid {extra_demo}) FROM {out}_demo SEMI JOIN {sel} USING (primaryid)""")
    for t in ("drug", "reac", "indi", "ther", "outc"):
        con.execute(f"""INSERT INTO {out}_{t} SELECT * REPLACE ('{prefix}' || primaryid AS primaryid, {caseid_expr} AS caseid)
                        FROM {out}_{t} SEMI JOIN {sel} USING (primaryid)""")


def plant_all(con, targets, rates=None, seed=2026, src="raw", out="pl"):
    """Build the planted copy {out}_* and the answer key {out}_key for all target signals."""
    r = {**DEFAULT_RATES, **(rates or {})}
    for t in TABLES:
        kind = con.execute(f"SELECT table_type FROM information_schema.tables WHERE table_name = '{out}_{t}'").fetchone()
        if kind and kind[0] == "VIEW":
            con.execute(f"DROP VIEW {out}_{t}")
        extra = ", 'report' AS origin, TRUE AS ai_supported" if t == "reac" else ""
        con.execute(f"CREATE OR REPLACE TABLE {out}_{t} AS SELECT *{extra} FROM {src}_{t}")
    con.execute(f"CREATE OR REPLACE TABLE {out}_key (error VARCHAR, drug VARCHAR, pt VARCHAR, primaryid VARCHAR, note VARCHAR)")
    key = lambda e, d, p, sql, params=(): con.execute(
        f"INSERT INTO {out}_key SELECT '{e}', ?, ?, primaryid, note FROM ({sql})", [d, p, *params])
    s, done_drugs = str(seed), set()
    for i, (drug, pt) in enumerate(targets):
        tag = f"{i}"
        # the signal's reports in the ORIGINAL data (errors are planted on real reports only)
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _T AS SELECT DISTINCT primaryid FROM {src}_drug
                        WHERE role_cod='PS' AND upper(prod_ai) = ?""", [drug])
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _TE AS SELECT DISTINCT r.primaryid FROM {src}_reac r
                        SEMI JOIN _T USING (primaryid) WHERE r.pt = ?""", [pt])
        n_te = con.execute("SELECT count(*) FROM _TE").fetchone()[0]
        n = lambda e: round(r[e] * n_te)

        # DUP: the same report again under a new case ID (prefix 9<i>)
        _ids(con, "_sel", _pick(con, "_TE", n("DUP"), s + tag + "DUP"))
        _copy_reports(con, out, "_sel", f"9{tag}", f"'9{tag}' || caseid", ", '1' AS caseversion")
        key("DUP", drug, pt, f"SELECT '9{tag}' || primaryid AS primaryid, 'copy of ' || primaryid AS note FROM _sel")

        # OLD_VERSION: an earlier version of the same case (same case ID, version 0, sent 30 days earlier)
        _ids(con, "_sel", _pick(con, "_TE", n("OLD_VERSION"), s + tag + "VER"))
        _copy_reports(con, out, "_sel", f"7{tag}", "caseid",
                      ", '0' AS caseversion, 'I' AS i_f_code, "
                      "strftime(strptime(fda_dt, '%Y%m%d') - INTERVAL 30 DAY, '%Y%m%d') AS fda_dt")
        key("OLD_VERSION", drug, pt, f"SELECT '7{tag}' || primaryid AS primaryid, 'older version of ' || primaryid AS note FROM _sel")

        # MISS_AGE: age left blank on the original report
        _ids(con, "_sel", _pick(con, "_TE", n("MISS_AGE"), s + tag + "AGE"))
        key("MISS_AGE", drug, pt, f"""SELECT primaryid, 'age was ' || age || ' ' || coalesce(age_cod,'') AS note
                                      FROM {out}_demo SEMI JOIN _sel USING (primaryid) WHERE coalesce(age,'') <> ''""")
        con.execute(f"UPDATE {out}_demo SET age = '', age_cod = '' WHERE primaryid IN (SELECT primaryid FROM _sel)")

        # BAD_AGE: months typed into the years field (only where that makes the age impossible, > 120)
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _ok AS SELECT primaryid FROM {out}_demo SEMI JOIN _TE USING (primaryid)
                        WHERE age_cod = 'YR' AND try_cast(age AS DOUBLE) > 10""")
        _ids(con, "_sel", _pick(con, "_ok", n("BAD_AGE"), s + tag + "BAD"))
        key("BAD_AGE", drug, pt, f"""SELECT primaryid, 'age ' || age || ' YR changed to ' || CAST(round(try_cast(age AS DOUBLE) * 12) AS INT) || ' YR' AS note
                                     FROM {out}_demo SEMI JOIN _sel USING (primaryid)""")
        con.execute(f"""UPDATE {out}_demo SET age = CAST(CAST(round(try_cast(age AS DOUBLE) * 12) AS INT) AS VARCHAR)
                        WHERE primaryid IN (SELECT primaryid FROM _sel)""")

        # DATE_ERR: event date typed with the wrong year (after the FDA received the report)
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _ok AS SELECT primaryid FROM {out}_demo SEMI JOIN _TE USING (primaryid)
                        WHERE length(event_dt) = 8""")
        _ids(con, "_sel", _pick(con, "_ok", n("DATE_ERR"), s + tag + "DATE"))
        key("DATE_ERR", drug, pt, f"""SELECT primaryid, 'event date ' || event_dt || ' changed to 2027' || substr(event_dt, 5) AS note
                                      FROM {out}_demo SEMI JOIN _sel USING (primaryid)""")
        con.execute(f"""UPDATE {out}_demo SET event_dt = '2027' || substr(event_dt, 5)
                        WHERE primaryid IN (SELECT primaryid FROM _sel)""")

        # NAME_VAR: once per drug, 10% of all its reports carry a misspelled name and no coded ingredient
        if drug not in done_drugs:
            done_drugs.add(drug)
            _ids(con, "_sel", _pick(con, "_T", round(r["NAME_VAR"] * con.execute("SELECT count(*) FROM _T").fetchone()[0]),
                                    s + tag + "NAME"))
            key("NAME_VAR", drug, pt, "SELECT primaryid, ? AS note FROM _sel", [f"drug written as {misspell(drug)}"])
            con.execute(f"""UPDATE {out}_drug SET prod_ai = '', drugname = ?
                            WHERE role_cod='PS' AND upper(prod_ai) = ? AND primaryid IN (SELECT primaryid FROM _sel)""",
                        [misspell(drug), drug])

        # REAC_VARIANT: the reaction written misspelled on the original report
        _ids(con, "_sel", _pick(con, "_TE", n("REAC_VARIANT"), s + tag + "REAC"))
        key("REAC_VARIANT", drug, pt, "SELECT primaryid, ? AS note FROM _sel", [f"reaction written as {misspell(pt)}"])
        con.execute(f"UPDATE {out}_reac SET pt = ? WHERE pt = ? AND primaryid IN (SELECT primaryid FROM _sel)", [misspell(pt), pt])

        # BURST: a new sender files reports for the signal on one day (prefix 8<i>)
        k = n("BURST")
        pid = f"'8{tag}' || lpad(CAST(i AS VARCHAR), 7, '0')"
        con.execute(f"""INSERT INTO {out}_demo (primaryid, caseid, caseversion, i_f_code, fda_dt, init_fda_dt, rept_cod,
                                               mfr_sndr, sex, e_sub, occp_cod, reporter_country, occr_country)
            SELECT {pid} || '1', {pid}, '1', 'I', '20260815', '20260815', 'EXP', 'BURST-SENDER-{tag}',
                   CASE WHEN i % 3 = 0 THEN 'M' ELSE 'F' END, 'Y', 'CN', 'US', 'US' FROM range(?) t(i)""", [k])
        # each report in the burst is a different patient: its own age and event date
        con.execute(f"""UPDATE {out}_demo SET age = CAST(20 + abs(hash(primaryid || 'age')) % 60 AS VARCHAR), age_cod = 'YR',
                            event_dt = strftime(DATE '2026-06-01' + CAST(abs(hash(primaryid || 'dt')) % 70 AS INT), '%Y%m%d')
                        WHERE mfr_sndr = 'BURST-SENDER-{tag}'""")
        con.execute(f"""INSERT INTO {out}_drug (primaryid, caseid, drug_seq, role_cod, drugname, prod_ai)
            SELECT {pid} || '1', {pid}, '1', 'PS', ?, ? FROM range(?) t(i)""", [drug, drug, k])
        con.execute(f"""INSERT INTO {out}_reac (primaryid, caseid, pt, origin, ai_supported)
            SELECT {pid} || '1', {pid}, ?, 'report', TRUE FROM range(?) t(i)""", [pt, k])
        key("BURST", drug, pt, f"SELECT {pid} || '1' AS primaryid, 'BURST-SENDER-{tag}, 20260815' AS note FROM range(?) t(i)", [k])
    return con.execute(f"SELECT error, count(*) n FROM {out}_key GROUP BY 1 ORDER BY 1").df()


def save_key(con, path, out="pl"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df = con.execute(f"SELECT * FROM {out}_key ORDER BY drug, pt, error, primaryid").df()
    df.to_csv(path, index=False)
    return df
