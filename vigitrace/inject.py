"""Planted-error benchmark: copy the raw tables and plant known errors for one
target pair, keeping an answer key of exactly which reports were touched.

Factors (layer):
  DUP        reporting  a fraction of the pair's reports is submitted twice (new case ID, same content)
  MISS_AGE   reporting  age is left blank on a fraction of the pair's original reports
  NAME_VAR   reporting  the drug is reported under a misspelled name with no coded ingredient
  BATCH      reporting  one sender files a burst of new reports for the pair on one day
  AI_HALLUC  ai         an AI extraction step adds the reaction to reports that never mentioned it

Errors are planted in a fixed order (the order above), so a combination is
reproducible from the factor set, the rates and the seed.
"""
FACTORS = ["DUP", "MISS_AGE", "NAME_VAR", "BATCH", "AI_HALLUC"]
LAYER = {"DUP": "reporting", "MISS_AGE": "reporting", "NAME_VAR": "reporting",
         "BATCH": "reporting", "AI_HALLUC": "ai"}


def _pick(con, table, n, salt):
    """Deterministic sample of n primaryids from a temp table."""
    return [r[0] for r in con.execute(
        f"SELECT primaryid FROM {table} ORDER BY hash(primaryid || ?) LIMIT ?", [salt, int(n)]).fetchall()]


def misspell(name):
    """Swap two letters near the end: DUPILUMAB -> DUPILUAMB (a realistic typing error)."""
    if len(name) < 5:
        return name + "E"
    i = len(name) - 3
    return name[:i] + name[i + 1] + name[i] + name[i + 2:]


def plant(con, drug, pt, factors, rates, seed=2026, src="raw", out="inj"):
    factors = [f for f in FACTORS if f in set(factors)]
    con.execute(f"CREATE OR REPLACE TABLE {out}_demo AS SELECT * FROM {src}_demo")
    con.execute(f"CREATE OR REPLACE TABLE {out}_drug AS SELECT * FROM {src}_drug")
    con.execute(f"CREATE OR REPLACE TABLE {out}_reac AS SELECT *, 'report' AS origin, TRUE AS ai_supported FROM {src}_reac")
    con.execute(f"CREATE OR REPLACE TABLE {out}_key (factor VARCHAR, primaryid VARCHAR, note VARCHAR)")
    # indications and therapy dates (used by the Stream A 'faers' cleaning tool) travel with the reports
    for t in ("indi", "ther"):
        if con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name='{out}_{t}' AND table_type='VIEW'").fetchone()[0]:
            con.execute(f"DROP VIEW {out}_{t}")
        con.execute(f"CREATE OR REPLACE TABLE {out}_{t} AS SELECT * FROM {src}_{t}")

    # target reports: drug is the primary suspect; TE = those that also report the reaction
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _T AS
        SELECT DISTINCT primaryid FROM {src}_drug WHERE role_cod='PS' AND upper(prod_ai) = ?""", [drug])
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _TE AS
        SELECT DISTINCT r.primaryid FROM {src}_reac r SEMI JOIN _T t ON r.primaryid=t.primaryid WHERE r.pt = ?""", [pt])
    n_te = con.execute("SELECT count(*) FROM _TE").fetchone()[0]
    n_t = con.execute("SELECT count(*) FROM _T").fetchone()[0]
    s = str(seed)

    if "DUP" in factors:
        ids = _pick(con, "_TE", round(rates["DUP"] * n_te), s + "DUP")
        con.execute("CREATE OR REPLACE TEMP TABLE _dup AS SELECT unnest(?) AS primaryid", [ids])
        con.execute(f"""INSERT INTO {out}_demo SELECT * REPLACE ('9' || primaryid AS primaryid, '9' || caseid AS caseid, '1' AS caseversion)
                        FROM {out}_demo SEMI JOIN _dup USING (primaryid)""")
        con.execute(f"""INSERT INTO {out}_drug SELECT * REPLACE ('9' || primaryid AS primaryid, '9' || caseid AS caseid)
                        FROM {out}_drug SEMI JOIN _dup USING (primaryid)""")
        con.execute(f"""INSERT INTO {out}_reac SELECT * REPLACE ('9' || primaryid AS primaryid, '9' || caseid AS caseid)
                        FROM {out}_reac SEMI JOIN _dup USING (primaryid)""")
        for t in ("indi", "ther"):
            con.execute(f"""INSERT INTO {out}_{t} SELECT * REPLACE ('9' || primaryid AS primaryid, '9' || caseid AS caseid)
                            FROM {out}_{t} SEMI JOIN _dup USING (primaryid)""")
        con.execute(f"INSERT INTO {out}_key SELECT 'DUP', '9' || primaryid, 'copy of ' || primaryid FROM _dup")

    if "MISS_AGE" in factors:
        ids = _pick(con, "_TE", round(rates["MISS_AGE"] * n_te), s + "AGE")
        con.execute("CREATE OR REPLACE TEMP TABLE _age AS SELECT unnest(?) AS primaryid", [ids])
        con.execute(f"""INSERT INTO {out}_key SELECT 'MISS_AGE', primaryid, age || ' ' || coalesce(age_cod,'')
                        FROM {out}_demo SEMI JOIN _age USING (primaryid) WHERE coalesce(age,'') <> ''""")
        con.execute(f"UPDATE {out}_demo SET age = '', age_cod = '' WHERE primaryid IN (SELECT primaryid FROM _age)")

    if "NAME_VAR" in factors:
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _Tall AS SELECT DISTINCT primaryid FROM {out}_drug
                        WHERE role_cod='PS' AND upper(prod_ai) = ?""", [drug])
        n_all = con.execute("SELECT count(*) FROM _Tall").fetchone()[0]
        ids = _pick(con, "_Tall", round(rates["NAME_VAR"] * n_all), s + "NAME")
        con.execute("CREATE OR REPLACE TEMP TABLE _nv AS SELECT unnest(?) AS primaryid", [ids])
        con.execute(f"""UPDATE {out}_drug SET prod_ai = '', drugname = ?
                        WHERE role_cod='PS' AND upper(prod_ai) = ? AND primaryid IN (SELECT primaryid FROM _nv)""",
                    [misspell(drug), drug])
        con.execute(f"INSERT INTO {out}_key SELECT 'NAME_VAR', primaryid, ? FROM _nv", [misspell(drug)])

    if "BATCH" in factors:
        k = round(rates["BATCH"] * n_te)
        con.execute(f"""INSERT INTO {out}_demo (primaryid, caseid, caseversion, i_f_code, fda_dt, init_fda_dt, rept_cod,
                                               mfr_sndr, sex, e_sub, occp_cod, reporter_country, occr_country)
            SELECT '8' || lpad(CAST(i AS VARCHAR), 8, '0') || '1', '8' || lpad(CAST(i AS VARCHAR), 8, '0'), '1', 'I',
                   '20260815', '20260815', 'EXP', 'BATCH-SENDER', CASE WHEN i % 3 = 0 THEN 'M' ELSE 'F' END, 'Y', 'CN', 'US', 'US'
            FROM range(?) t(i)""", [k])
        con.execute(f"""INSERT INTO {out}_drug (primaryid, caseid, drug_seq, role_cod, drugname, prod_ai)
            SELECT '8' || lpad(CAST(i AS VARCHAR), 8, '0') || '1', '8' || lpad(CAST(i AS VARCHAR), 8, '0'), '1', 'PS', ?, ?
            FROM range(?) t(i)""", [drug, drug, k])
        con.execute(f"""INSERT INTO {out}_reac (primaryid, caseid, pt, origin, ai_supported)
            SELECT '8' || lpad(CAST(i AS VARCHAR), 8, '0') || '1', '8' || lpad(CAST(i AS VARCHAR), 8, '0'), ?, 'report', TRUE
            FROM range(?) t(i)""", [pt, k])
        con.execute(f"""INSERT INTO {out}_key SELECT 'BATCH', '8' || lpad(CAST(i AS VARCHAR), 8, '0') || '1', 'BATCH-SENDER 20260815'
                        FROM range(?) t(i)""", [k])

    if "AI_HALLUC" in factors:
        con.execute("CREATE OR REPLACE TEMP TABLE _Tnot AS SELECT primaryid FROM _T EXCEPT SELECT primaryid FROM _TE")
        ids = _pick(con, "_Tnot", round(rates["AI_HALLUC"] * (n_t - n_te)), s + "AI")
        con.execute("CREATE OR REPLACE TEMP TABLE _ai AS SELECT unnest(?) AS primaryid", [ids])
        # support is left blank here: the AI checker (ai_layer.check_claims) decides it from the source record
        con.execute(f"""INSERT INTO {out}_reac (primaryid, caseid, pt, origin, ai_supported)
                        SELECT d.primaryid, d.caseid, ?, 'ai', NULL FROM {out}_demo d SEMI JOIN _ai USING (primaryid)""", [pt])
        con.execute(f"INSERT INTO {out}_key SELECT 'AI_HALLUC', primaryid, 'added ' || ? FROM _ai", [pt])

    return dict(n_target=n_t, n_pair=n_te, factors=factors,
                key=con.execute(f"SELECT factor, count(*) n FROM {out}_key GROUP BY 1").fetchall())
