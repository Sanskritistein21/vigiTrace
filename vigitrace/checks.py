"""Layer 1 (reporting) checks on the raw data, before any cleaning.

1. vigiGrade-style completeness score adapted to FAERS fields.
   Penalty factors follow UMC's technical description of vigiGrade:
     time-to-onset missing 0.5, imprecise (>1 month) 0.7, imprecise (<=1 month) 0.9;
     indication, outcome, sex, age missing 0.7 (age group only 0.9);
     dose not calculable, country, primary reporter, report type 0.9.
   The 'comments' (free text) dimension is left out: the public FAERS ASCII
   extract contains no narrative, so it would penalize every report equally.
   Well-documented = score > 0.8, as in Bergvall et al. (2014).
2. Accuracy / plausibility rules (values that are present but wrong).
3. Consistency and timeliness rules.
4. Outside pressure: sender bursts and lawyer-submitted reports.
"""


def build_report_features(con, src="raw", name="rep_features"):
    con.execute(f"""
    CREATE OR REPLACE TABLE {name} AS
    WITH ps AS (
        SELECT primaryid, min(try_cast(drug_seq AS INT)) seq FROM {src}_drug WHERE role_cod='PS' GROUP BY 1),
    ther AS (
        SELECT t.primaryid, max(length(coalesce(t.start_dt,''))) start_len, max(t.start_dt) start_dt
        FROM {src}_ther t JOIN ps ON t.primaryid=ps.primaryid AND try_cast(t.dsg_drug_seq AS INT)=ps.seq GROUP BY 1),
    dose AS (
        SELECT d.primaryid, bool_or(coalesce(d.dose_amt,'') <> '' AND coalesce(d.dose_unit,'') <> '' AND coalesce(d.dose_freq,'') <> '') has_dose
        FROM {src}_drug d JOIN ps ON d.primaryid=ps.primaryid AND try_cast(d.drug_seq AS INT)=ps.seq GROUP BY 1),
    indi AS (
        SELECT i.primaryid, bool_or(i.indi_pt NOT IN ('Product used for unknown indication', '')) has_indi
        FROM {src}_indi i JOIN ps ON i.primaryid=ps.primaryid AND try_cast(i.indi_drug_seq AS INT)=ps.seq GROUP BY 1),
    outc AS (SELECT primaryid, list(DISTINCT outc_cod) outcomes FROM {src}_outc GROUP BY 1)
    SELECT d.primaryid, d.caseid, d.mfr_sndr, d.occp_cod, d.rept_cod, d.e_sub, d.occr_country,
           d.age, d.age_cod, d.age_grp, d.sex, d.event_dt, d.fda_dt, d.mfr_dt, d.init_fda_dt, d.wt, d.wt_cod,
           th.start_dt, th.start_len, coalesce(ds.has_dose, FALSE) has_dose, coalesce(ix.has_indi, FALSE) has_indi,
           oc.outcomes,
           -- time-to-onset precision from the event date and the suspect drug's start date
           CASE WHEN coalesce(d.event_dt,'') = '' OR coalesce(th.start_dt,'') = '' THEN 0.5
                WHEN least(length(d.event_dt), th.start_len) >= 8 THEN 1.0
                WHEN least(length(d.event_dt), th.start_len) = 6 THEN 0.9
                ELSE 0.7 END AS p_tto,
           CASE WHEN coalesce(ix.has_indi, FALSE) THEN 1 ELSE 0.7 END AS p_indi,
           CASE WHEN oc.outcomes IS NULL THEN 0.7 ELSE 1 END AS p_outc,
           CASE WHEN d.sex IN ('F','M') THEN 1 ELSE 0.7 END AS p_sex,
           CASE WHEN coalesce(d.age,'') <> '' AND coalesce(d.age_cod,'') <> '' THEN 1
                WHEN coalesce(d.age_grp,'') <> '' THEN 0.9 ELSE 0.7 END AS p_age,
           CASE WHEN coalesce(ds.has_dose, FALSE) THEN 1 ELSE 0.9 END AS p_dose,
           CASE WHEN coalesce(d.occr_country,'') <> '' THEN 1 ELSE 0.9 END AS p_country,
           CASE WHEN coalesce(d.occp_cod,'') <> '' THEN 1 ELSE 0.9 END AS p_reporter,
           CASE WHEN coalesce(d.rept_cod,'') <> '' THEN 1 ELSE 0.9 END AS p_type
    FROM {src}_demo d
    LEFT JOIN ther th USING (primaryid) LEFT JOIN dose ds USING (primaryid)
    LEFT JOIN indi ix USING (primaryid) LEFT JOIN outc oc USING (primaryid)""")
    con.execute(f"""ALTER TABLE {name} ADD COLUMN completeness DOUBLE;
                   UPDATE {name} SET completeness = p_tto*p_indi*p_outc*p_sex*p_age*p_dose*p_country*p_reporter*p_type""")


# rule name -> (layer, dimension, SQL condition that marks a problem)
RULES = {
    "age missing":                 ("reporting", "completeness", "coalesce(age,'') = ''"),
    "sex missing":                 ("reporting", "completeness", "sex IS NULL OR sex NOT IN ('F','M')"),
    "event date missing":          ("reporting", "completeness", "coalesce(event_dt,'') = ''"),
    "outcome missing":             ("reporting", "completeness", "outcomes IS NULL"),
    "indication missing":          ("reporting", "completeness", "NOT has_indi"),
    "dose not calculable":         ("reporting", "completeness", "NOT has_dose"),
    "age > 120 years":             ("reporting", "accuracy",
                                    "try_cast(age AS DOUBLE) * CASE age_cod WHEN 'YR' THEN 1 WHEN 'DEC' THEN 10 WHEN 'MON' THEN 1/12.0 "
                                    "WHEN 'WK' THEN 1/52.0 WHEN 'DY' THEN 1/365.0 WHEN 'HR' THEN 1/8760.0 END > 120"),
    "adult age sent in days/hours": ("reporting", "validity",
                                    "age_cod IN ('DY','HR') AND try_cast(age AS DOUBLE) / CASE age_cod WHEN 'DY' THEN 365 ELSE 8760 END >= 18"),
    "event after FDA receipt":     ("reporting", "accuracy",
                                    "length(event_dt) = 8 AND length(fda_dt) = 8 AND event_dt > fda_dt"),
    "event before drug start":     ("reporting", "consistency",
                                    "length(event_dt) = 8 AND length(start_dt) = 8 AND event_dt < start_dt"),
    "partial event date":          ("reporting", "validity", "length(event_dt) IN (4, 6)"),
    "weight implausible":          ("reporting", "accuracy",
                                    "(wt_cod = 'KG' AND (try_cast(wt AS DOUBLE) > 350 OR try_cast(wt AS DOUBLE) < 0.3)) "
                                    "OR (wt_cod = 'LBS' AND try_cast(wt AS DOUBLE) > 770)"),
    "expedited report late (>15 days)": ("reporting", "timeliness",
                                    "rept_cod = 'EXP' AND length(mfr_dt)=8 AND length(fda_dt)=8 AND "
                                    "date_diff('day', strptime(mfr_dt,'%Y%m%d'), strptime(fda_dt,'%Y%m%d')) > 15"),
    "submitted by a lawyer":       ("reporting", "outside pressure", "occp_cod = 'LW'"),
}


def rule_summary(con):
    rows = []
    n = con.execute("SELECT count(*) FROM rep_features").fetchone()[0]
    for name, (layer, dim, cond) in RULES.items():
        k = con.execute(f"SELECT count(*) FROM rep_features WHERE {cond}").fetchone()[0]
        rows.append(dict(rule=name, layer=layer, dimension=dim, reports=k, share=k / n))
    import pandas as pd
    return pd.DataFrame(rows)


def completeness_by(con, col):
    return con.execute(f"""
        SELECT coalesce({col}, '(missing)') AS {col}, count(*) reports,
               round(avg(completeness), 3) AS avg_completeness,
               round(avg((completeness > 0.8)::INT), 3) AS share_well_documented,
               round(avg((coalesce(age,'') = '')::INT), 3) AS share_age_missing
        FROM rep_features GROUP BY 1 HAVING count(*) >= 100 ORDER BY reports DESC""").df()


def rule_by(con, col, rule):
    cond = RULES[rule][2]
    return con.execute(f"""
        SELECT coalesce({col}, '(missing)') AS {col}, count(*) reports,
               round(avg(({cond})::INT), 4) AS share
        FROM rep_features GROUP BY 1 HAVING count(*) >= 1000 ORDER BY share DESC""").df()
