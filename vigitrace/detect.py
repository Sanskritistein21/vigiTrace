"""Detectors: find data problems behind a signal WITHOUT the answer key.

Each detector returns a finding with the layer, the evidence, the reports
involved and the repair vigiTrace would suggest. Repairs are pipeline options,
so the attribution engine can switch them on and off.
"""
import math

REPAIRS = {
    "hidden_duplicates": dict(dedup="relaxed"),
    "name_variants": dict(name_match="fuzzy"),
    "sender_burst": None,          # filled with the flagged report IDs
    "ai_unsupported": dict(ai_filter=True),
}
# which planted factors each repair addresses (used only to score detectors)
COVERS = {
    "hidden_duplicates": {"DUP", "MISS_AGE"},
    "name_variants": {"NAME_VAR"},
    "sender_burst": {"BATCH"},
    "ai_unsupported": {"AI_HALLUC"},
}


def hidden_duplicates(con, run, drug, pt):
    """Reports for the pair that match another report on every key field except a
    missing age, so the strict duplicate rule could not merge them."""
    has_src = con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{run}_reac_src'").fetchone()[0]
    rt = f"{run}_reac_src" if has_src else f"{run}_reac"
    rows = con.execute(f"""
        WITH s AS (
          SELECT c.primaryid, c.age_yr, c.sex, c.event_dt, c.country,
                 array_to_string(list_sort(list_distinct(list(d.drug_std))), '|') drugs,
                 (SELECT array_to_string(list_sort(list_distinct(list(r.pt))), '|') FROM {rt} r WHERE r.primaryid=c.primaryid) pts
          FROM {run}_cases c JOIN {run}_drug d USING (primaryid)
          WHERE d.role_cod IN ('PS','SS') AND c.sex IS NOT NULL AND c.event_dt IS NOT NULL
            AND c.primaryid IN (SELECT primaryid FROM {run}_de WHERE drug=? AND pt=?)
          GROUP BY ALL),
        g AS (SELECT *, count(*) OVER w n, bool_or(age_yr IS NULL) OVER w any_missing,
                     row_number() OVER (PARTITION BY sex, event_dt, country, drugs, pts ORDER BY primaryid DESC) rn
              FROM s WINDOW w AS (PARTITION BY sex, event_dt, country, drugs, pts))
        SELECT primaryid FROM g WHERE n > 1 AND any_missing AND rn > 1""", [drug, pt]).fetchall()
    ids = [r[0] for r in rows]
    return dict(name="hidden_duplicates", layer="reporting+pipeline", n=len(ids), ids=ids,
                evidence=f"{len(ids)} report(s) match another report except for a missing age",
                fix="Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions")


def missing_age(con, run, drug, pt):
    """Is age missing more often in the pair's reports than in the drug's other reports?"""
    a, n1, b, n2 = con.execute(f"""
        SELECT count(*) FILTER (WHERE p AND age_yr IS NULL), count(*) FILTER (WHERE p),
               count(*) FILTER (WHERE NOT p AND age_yr IS NULL), count(*) FILTER (WHERE NOT p)
        FROM (SELECT c.age_yr, c.primaryid IN (SELECT primaryid FROM {run}_de WHERE drug=? AND pt=?) p
              FROM {run}_cases c WHERE c.primaryid IN (SELECT primaryid FROM {run}_de WHERE drug=?))""",
                              [drug, pt, drug]).fetchone()
    p1, p2 = a / max(n1, 1), b / max(n2, 1)
    pp = (a + b) / max(n1 + n2, 1)
    z = (p1 - p2) / math.sqrt(max(pp * (1 - pp) * (1 / max(n1, 1) + 1 / max(n2, 1)), 1e-12))
    return dict(name="missing_age", layer="reporting", n=a, z=z, rate_pair=p1, rate_rest=p2,
                flag=z > 3, evidence=f"age missing in {p1:.0%} of the pair's reports vs {p2:.0%} of the drug's other reports (z={z:.1f})",
                fix="Request age at follow-up; check whether a sender omits it systematically")


def name_variants(con, run, drug):
    """Primary-suspect names the pipeline could not map but that are spelled almost like the drug."""
    rows = con.execute(f"""
        SELECT primaryid, drugname, jaro_winkler_similarity(name_norm, ?) sim
        FROM {run}_drug WHERE role_cod='PS' AND std_rule='unmapped' AND length(name_norm) >= 5
          AND jaro_winkler_similarity(name_norm, ?) >= 0.93""", [drug, drug]).fetchall()
    ids = sorted({r[0] for r in rows})
    names = sorted({r[1] for r in rows})
    return dict(name="name_variants", layer="reporting+pipeline", n=len(ids), ids=ids, names=names,
                evidence=f"{len(ids)} reports name the drug as {', '.join(names[:3]) or '-'} and were not mapped",
                fix="Add a fuzzy-matching rule (or these spellings) to the drug dictionary")


def sender_burst(con, src, drug, min_n=10, ratio=5.0, new_ratio=None):
    """A sender filing far more reports for the drug on one day than it usually does."""
    rows = con.execute(f"""
        WITH x AS (SELECT d.mfr_sndr, d.fda_dt, count(DISTINCT d.primaryid) n
                   FROM {src}_demo d JOIN {src}_drug g USING (primaryid)
                   WHERE g.role_cod='PS' AND upper(g.prod_ai) = ? GROUP BY 1, 2),
             m AS (SELECT mfr_sndr, median(n) med, count(*) ndays FROM x GROUP BY 1),
             g AS (SELECT median(med) gmed FROM m)
        -- a sender's usual daily rate; senders seen on fewer than 3 days use the typical sender's rate
        SELECT x.mfr_sndr, x.fda_dt, x.n, CASE WHEN m.ndays >= 3 THEN m.med ELSE g.gmed END AS usual, m.ndays
        FROM x JOIN m USING (mfr_sndr) CROSS JOIN g
        WHERE x.n >= ? AND x.n >= CASE WHEN m.ndays >= 3 THEN ? ELSE ? END
                                  * greatest(CASE WHEN m.ndays >= 3 THEN m.med ELSE g.gmed END, 1)
        ORDER BY x.n DESC""", [drug, min_n, ratio, new_ratio or ratio]).fetchall()
    ids = []
    for sndr, dt, n, med, days in rows:
        ids += [r[0] for r in con.execute(f"""
            SELECT DISTINCT d.primaryid FROM {src}_demo d JOIN {src}_drug g USING (primaryid)
            WHERE g.role_cod='PS' AND upper(g.prod_ai)=? AND d.mfr_sndr IS NOT DISTINCT FROM ? AND d.fda_dt=?""",
                                         [drug, sndr, dt]).fetchall()]
    return dict(name="sender_burst", layer="reporting", n=len(ids), ids=ids, bursts=rows,
                evidence="; ".join(f"{s} sent {n} reports on {d} (usual {m:g}/day)" for s, d, n, m, _ in rows[:3]) or "none",
                fix="Review the burst with the sender; count it as one source event (stimulated reporting)")


def ai_unsupported(con, src, drug, pt):
    has = "origin" in [r[0] for r in con.execute(f"DESCRIBE {src}_reac").fetchall()]
    if not has:
        return dict(name="ai_unsupported", layer="ai", n=0, ids=[], evidence="no AI-produced data", fix="-")
    ids = [r[0] for r in con.execute(f"""
        SELECT DISTINCT r.primaryid FROM {src}_reac r JOIN {src}_drug g USING (primaryid)
        WHERE r.origin='ai' AND NOT coalesce(r.ai_supported, FALSE) AND r.pt=? AND g.role_cod='PS' AND upper(g.prod_ai)=?""",
                                      [pt, drug]).fetchall()]
    return dict(name="ai_unsupported", layer="ai", n=len(ids), ids=ids,
                evidence=f"{len(ids)} AI-extracted '{pt}' claims are not found in the source report",
                fix="Drop unsupported AI claims; review the AI step's prompt and model")


def ai_dropped(con, src, drug, pt):
    """Reports where the source has the reaction but the AI model's coding left it out (Stream A loses them)."""
    if not con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{src}_ai_coded'").fetchone()[0]:
        return dict(name="ai_dropped", layer="ai", n=0, ids=[], evidence="no AI-coded reports", fix="-")
    ids = [r[0] for r in con.execute(f"""
        SELECT DISTINCT r.primaryid FROM {src}_reac r JOIN {src}_drug g USING (primaryid)
        WHERE r.origin = 'report' AND r.pt = ? AND g.role_cod = 'PS' AND upper(g.prod_ai) = ?
          AND r.primaryid IN (SELECT primaryid FROM {src}_ai_coded)
          AND NOT EXISTS (SELECT 1 FROM {src}_reac a WHERE a.primaryid = r.primaryid AND a.origin = 'ai' AND a.pt = r.pt)""",
                                      [pt, drug]).fetchall()]
    return dict(name="ai_dropped", layer="ai", n=len(ids), ids=ids,
                evidence=f"{len(ids)} report(s) have '{pt}' in the source but the AI coding left it out",
                fix="Keep the source coding; send these reports for review")


def term_variants(con, run, drug, pt):
    """Reports for the drug whose reaction is written almost like the signal's reaction but is not a
    MedDRA term (so it is not counted under the reaction)."""
    ids = [r[0] for r in con.execute(f"""
        SELECT DISTINCT primaryid FROM {run}_de
        WHERE drug = ? AND pt <> ? AND length(pt) >= 5 AND abs(length(pt) - length(?)) <= 2
          AND jaro_winkler_similarity(lower(pt), lower(?)) >= 0.93
          AND pt NOT IN (SELECT DISTINCT pt FROM raw_reac WHERE pt IS NOT NULL)""", [drug, pt, pt, pt]).fetchall()]
    names = [r[0] for r in con.execute(f"""SELECT DISTINCT pt FROM {run}_de WHERE primaryid IN (SELECT unnest(?::VARCHAR[]))
                                            AND drug = ? AND pt <> ? AND jaro_winkler_similarity(lower(pt), lower(?)) >= 0.93
                                            AND pt NOT IN (SELECT DISTINCT pt FROM raw_reac WHERE pt IS NOT NULL)""",
                                         [ids, drug, pt, pt]).fetchall()] if ids else []
    return dict(name="term_variants", layer="reporting+pipeline", n=len(ids), ids=ids, names=names,
                evidence=f"{len(ids)} report(s) give the reaction as {', '.join(names[:3]) or '-'}, which is not a MedDRA term",
                fix="Map reaction names to the closest MedDRA term before counting")


def ai_issues(con, src, drug, pt):
    """The AI notes for this signal: claims of the reaction not in the original report, and reports
    where the original has the reaction but the AI note left it out."""
    inv, drop = ai_unsupported(con, src, drug, pt), ai_dropped(con, src, drug, pt)
    ids = sorted(set(inv["ids"]) | set(drop["ids"]))
    return dict(name="ai_issues", layer="ai", n=len(ids), ids=ids, invented=inv["ids"], dropped=drop["ids"],
                evidence=f"AI notes added '{pt}' to {len(inv['ids'])} report(s) that do not report it, "
                         f"and left it out of {len(drop['ids'])} report(s) that do",
                fix="Check every AI claim against the original report: drop what is not there, restore what was left out")


def _binom_tail(k, n, p):
    """P(X >= k) for X ~ Binomial(n, p), computed exactly in log space."""
    if k <= 0:
        return 1.0
    lp, lq = math.log(p), math.log1p(-p)
    terms = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq for i in range(k, n + 1)]
    m = max(terms)
    return math.exp(m) * sum(math.exp(t - m) for t in terms)


def signal_burst(con, run, drug, pt, min_k=5, alpha=1e-4):
    """Stimulated reporting for ONE signal: a sender-day whose reports for the drug name this reaction far
    more often than the drug's reports usually do (exact binomial test). Runs on vigiTrace's cleaned data
    ({run}_*), so duplicates do not make a day look concentrated. Catches small bursts that do not stand
    out in the sender's total volume."""
    has_src = con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{run}_reac_src'").fetchone()[0]
    rt = f"{run}_reac_src" if has_src else f"{run}_reac"
    base = f"""SELECT d.primaryid, c.mfr_sndr, c.fda_dt, bool_or(r.pt = ?) has
               FROM {run}_drug d JOIN {run}_cases c USING (primaryid) JOIN {rt} r USING (primaryid)
               WHERE d.role_cod='PS' AND d.drug_std = ? GROUP BY 1, 2, 3"""
    p = con.execute(f"SELECT avg(has::INT) FROM ({base})", [pt, drug]).fetchone()[0] or 0
    if not 0 < p < 1:
        return dict(name="signal_burst", n=0, ids=[], bursts=[], evidence="none")
    rows = con.execute(f"""SELECT mfr_sndr, fda_dt, count(*) n, count(*) FILTER (WHERE has) k FROM ({base})
                           GROUP BY 1, 2 HAVING count(*) FILTER (WHERE has) >= ?""", [pt, drug, min_k]).fetchall()
    hits, ids = [], []
    for sndr, dt, n, k in rows:
        pv = _binom_tail(k, n, p)
        if pv < alpha:
            hits.append((sndr, dt, n, k, pv))
            ids += [r[0] for r in con.execute(f"""SELECT DISTINCT d.primaryid FROM {run}_drug d JOIN {run}_cases c USING (primaryid)
                WHERE d.role_cod='PS' AND d.drug_std = ? AND c.mfr_sndr IS NOT DISTINCT FROM ? AND c.fda_dt = ?""",
                                             [drug, sndr, dt]).fetchall()]
    return dict(name="signal_burst", n=len(ids), ids=ids, bursts=hits,
                evidence="; ".join(f"{s} sent {k} of {n} reports naming the reaction on {d} (usual rate {p:.1%}, p={v:.0e})"
                                   for s, d, n, k, v in hits[:3]) or "none")


def likely_duplicates(con, run, src, drug, pt):
    """Reports for the signal that record linkage ties to another report although the exact
    duplicate rule kept both (e.g. because an age or a date is missing or mistyped)."""
    has_src = con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{run}_reac_src'").fetchone()[0]
    from . import linkage
    linkage.pairs(con, f"{run}_cases", f"{run}_drug", f"{run}_reac_src" if has_src else f"{run}_reac", src, [drug])
    ids = [r[0] for r in con.execute(f"""SELECT DISTINCT dup FROM _links
        WHERE dup IN (SELECT primaryid FROM {run}_de WHERE drug=? AND pt=?)""", [drug, pt]).fetchall()]
    return dict(name="hidden_duplicates", layer="reporting+pipeline", n=len(ids), ids=ids,
                evidence=f"{len(ids)} report(s) are linked to another report by record linkage (agreement on rare "
                         f"values) although the exact duplicate rule kept both",
                fix="Use record linkage, which tolerates missing or mistyped fields, before counting")


FLOW_REPAIRS = {
    "hidden_duplicates": dict(dedup="linkage"),
    "name_variants": dict(name_match="fuzzy"),
    "term_variants": dict(term_fix=True),
    "sender_burst": None,                      # the flagged report IDs
    "ai_issues": dict(ai_mode="checked"),
}


def flow_findings(con, src, run, drug, pt):
    """All of vigiTrace's detectors for one signal, on its own cleaned run."""
    f = [likely_duplicates(con, run, src, drug, pt), missing_age(con, run, drug, pt), name_variants(con, run, drug),
         term_variants(con, run, drug, pt), sender_burst(con, src, drug, new_ratio=3.0), ai_issues(con, src, drug, pt)]
    f = {x["name"]: x for x in f}
    # bursts: a sender's unusual daily volume for the drug, OR a sender-day concentrated on this reaction
    sb = signal_burst(con, run, drug, pt)
    if sb["n"]:
        b = f["sender_burst"]
        b["ids"] = sorted(set(b["ids"]) | set(sb["ids"]))
        b["n"] = len(b["ids"])
        b["evidence"] = "; ".join(e for e in (b["evidence"], sb["evidence"]) if e and e != "none")
    return f


def flow_repairs(findings, min_n=1):
    reps = {}
    for name, opt in FLOW_REPAIRS.items():
        fx = findings.get(name)
        if fx and fx["n"] >= min_n:
            reps[name] = dict(drop_reports=fx["ids"]) if name == "sender_burst" else dict(opt)
    return reps


def run_all(con, src, run, drug, pt):
    f = [hidden_duplicates(con, run, drug, pt), missing_age(con, run, drug, pt),
         name_variants(con, run, drug), sender_burst(con, src, drug), ai_unsupported(con, src, drug, pt)]
    return {x["name"]: x for x in f}


def repair_options(findings, min_n=1):
    """Turn findings into named repairs (pipeline options)."""
    reps = {}
    for name in ["hidden_duplicates", "name_variants", "sender_burst", "ai_unsupported"]:
        fx = findings.get(name)
        if fx and fx["n"] >= min_n:
            reps[name] = dict(drop_reports=fx["ids"]) if name == "sender_burst" else dict(REPAIRS[name])
    return reps
