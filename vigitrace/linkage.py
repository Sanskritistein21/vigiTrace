"""Probabilistic duplicate detection (record linkage with Fellegi-Sunter-style weights).

The idea is the one behind WHO-UMC's vigiMatch: two reports are compared field by field, and
agreeing on a RARE value is strong evidence that they describe the same case, while agreeing on a
common value is weak evidence:

    weight of an agreement on value x in field f  =  log2( N / count_f(x) )     (bits of evidence)

A missing value is neither evidence for nor against. Two reports are linked when
  - they name the same suspect drugs and the same reactions (the blocking key),
  - their agreements add up to at least THRESHOLD bits, and
  - at most one field disagrees (so one typing error, e.g. a wrong year, does not hide a duplicate).
Of a linked group, the report with the highest ID is kept.

Unlike the exact rules (every key field present and equal), this survives missing ages and dates,
which are missing in most FAERS reports.
"""
THRESHOLD = 24.0       # bits; two unrelated reports rarely share 24 bits of rare values
MAX_DISAGREE = 1

FIELDS = ["age_yr", "sex", "event_dt", "country", "occp_cod", "mfr_sndr", "fda_dt", "rept_cod", "start_dt", "indi"]


def pairs(con, cases, drug_tab, reac_tab, src, drugs=None, threshold=THRESHOLD, max_disagree=MAX_DISAGREE):
    """Linked report pairs among reports whose primary suspect drug is in `drugs` (all reports if None).
    Returns a temp table _links(dup, keep, bits, disagree)."""
    restrict = ""
    params = []
    if drugs:
        restrict = f"AND c.primaryid IN (SELECT primaryid FROM {drug_tab} WHERE role_cod='PS' AND drug_std IN (SELECT unnest(?::VARCHAR[])))"
        params = [list(drugs)]
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _lkall AS
        SELECT c.primaryid, CAST(c.age_yr AS VARCHAR) age_yr, c.sex, c.event_dt, c.country, c.occp_cod, c.mfr_sndr,
               c.fda_dt, c.rept_cod,
               (SELECT max(t.start_dt) FROM {src}_ther t WHERE t.primaryid = c.primaryid AND length(t.start_dt) = 8) start_dt,
               (SELECT string_agg(DISTINCT i.indi_pt, '|' ORDER BY i.indi_pt) FROM {src}_indi i WHERE i.primaryid = c.primaryid
                  AND i.indi_pt <> 'Product used for unknown indication') indi
        FROM {cases} c""")
    n = con.execute("SELECT count(*) FROM _lkall").fetchone()[0]
    # evidence weight of each value, from its frequency among all reports
    for f in FIELDS:
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _w_{f} AS
            SELECT {f} AS v, log2({n} / count(*)) AS w FROM _lkall WHERE {f} IS NOT NULL GROUP BY 1""")
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _lkblk AS
        SELECT c.*, d.drugs, r.pts FROM _lkall c
        JOIN (SELECT primaryid, array_to_string(list_sort(list_distinct(list(drug_std))), '|') drugs
              FROM {drug_tab} WHERE role_cod IN ('PS','SS') GROUP BY 1) d USING (primaryid)
        JOIN (SELECT primaryid, array_to_string(list_sort(list_distinct(list(pt))), '|') pts
              FROM {reac_tab} GROUP BY 1) r USING (primaryid)
        WHERE TRUE {restrict.replace('c.primaryid', 'primaryid')}""", params)
    # attach each value's weight to the report once (no per-pair lookups)
    wcols = ", ".join(f"_w_{f}.w AS w_{f}" for f in FIELDS)
    wjoin = " ".join(f"LEFT JOIN _w_{f} ON _w_{f}.v = k.{f}" for f in FIELDS)
    con.execute(f"CREATE OR REPLACE TEMP TABLE _lkw AS SELECT k.*, {wcols} FROM _lkblk k {wjoin}")
    agree = " + ".join(f"CASE WHEN a.{f} = b.{f} THEN a.w_{f} ELSE 0 END" for f in FIELDS)
    dis = " + ".join(f"CASE WHEN a.{f} <> b.{f} THEN 1 ELSE 0 END" for f in FIELDS)
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _links AS
        SELECT * FROM (
          SELECT a.primaryid AS dup, b.primaryid AS keep, ({agree}) AS bits, ({dis}) AS disagree
          FROM _lkw a JOIN _lkw b ON a.drugs = b.drugs AND a.pts = b.pts AND a.primaryid < b.primaryid)
        WHERE bits >= {threshold} AND disagree <= {max_disagree}""")
    return con.execute("SELECT count(DISTINCT dup) FROM _links").fetchone()[0]
