"""Layer 3: AI steps and the AI checker.

Every AI output is treated as a claim that must point back to its source.
The checker marks a claim as *supported* only if the claimed reaction occurs in
the source record (here: the report's narrative, built from its reported
reactions). Unsupported claims are flagged as possibly invented; source
reactions missing from the output are flagged as dropped; running the same
step twice catches inconsistent answers.

This prototype has no access to an LLM API, so `SimulatedExtractor` stands in
for the model with a configurable error profile. `LLMExtractor` shows the
interface a real model plugs into; it is not run in the experiments.
"""
import random

import pandas as pd


# ---------------------------------------------------------------- narratives
def narratives(con, src="raw", ids=None):
    """Plain-text narrative per report, built only from reported (non-AI) data."""
    where = "" if ids is None else "WHERE d.primaryid IN (SELECT unnest(?))"
    params = [] if ids is None else [list(ids)]
    return con.execute(f"""
        SELECT d.primaryid,
               'A ' || coalesce(nullif(d.age,'') || ' ' || lower(coalesce(d.age_cod,'')) || ' old ', '') ||
               CASE d.sex WHEN 'F' THEN 'female' WHEN 'M' THEN 'male' ELSE '' END || ' patient' ||
               coalesce(' in ' || nullif(d.occr_country,''), '') || ' received ' || coalesce(g.drugs, 'an unknown product') ||
               '. Reported reactions: ' || coalesce(r.pts, 'none') || '.' AS narrative,
               r.pt_list
        FROM {src}_demo d
        LEFT JOIN (SELECT primaryid, string_agg(DISTINCT drugname, ', ' ORDER BY drugname) drugs FROM {src}_drug
                   WHERE role_cod IN ('PS','SS') GROUP BY 1) g USING (primaryid)
        LEFT JOIN (SELECT primaryid, string_agg(DISTINCT pt, ', ' ORDER BY pt) pts, list(DISTINCT pt ORDER BY pt) pt_list
                   FROM {src}_reac WHERE coalesce(origin,'report') = 'report' GROUP BY 1) r USING (primaryid)
        {where} ORDER BY d.primaryid""".replace("coalesce(origin,'report')", "coalesce(origin,'report')" if _has_origin(con, src) else "'report'"),
        params).df()


def _has_origin(con, src):
    return "origin" in [r[0] for r in con.execute(f"DESCRIBE {src}_reac").fetchall()]


# ------------------------------------------------------------------ checker
def check_claims(con, src="inj"):
    """Set ai_supported for every AI-produced reaction in {src}_reac.
    Supported = the reaction text occurs in the report's source narrative."""
    con.execute(f"""
        UPDATE {src}_reac AS t SET ai_supported = coalesce(s.found, FALSE)
        FROM (SELECT a.primaryid, a.pt,
                     bool_or(position(lower(a.pt) IN lower(coalesce(r.pt, ''))) > 0) AS found
              FROM {src}_reac a LEFT JOIN {src}_reac r
                ON r.primaryid = a.primaryid AND r.origin = 'report'
              WHERE a.origin = 'ai' GROUP BY ALL) s
        WHERE t.primaryid = s.primaryid AND t.pt = s.pt AND t.origin = 'ai'""")
    return con.execute(f"""SELECT count(*) FILTER (WHERE origin='ai') ai_claims,
                                  count(*) FILTER (WHERE origin='ai' AND NOT ai_supported) unsupported
                           FROM {src}_reac""").fetchone()


def audit(source_pts, run1, run2):
    """Compare one report's source reactions with two AI runs.
    Returns invented, dropped and inconsistent claim sets."""
    s, a, b = set(source_pts), set(run1), set(run2)
    return dict(invented=a - s, dropped=s - a, inconsistent=a ^ b)


# --------------------------------------------------------------- extractors
class SimulatedExtractor:
    """Stand-in for an LLM that reads a narrative and lists the reactions.
    Error profile: each reaction is dropped with p_drop; with p_invent per report
    a plausible reaction is added (drawn from `vocab`); with p_misread a reaction
    is replaced by a similar term."""

    def __init__(self, p_drop=0.05, p_invent=0.03, p_misread=0.02, vocab=None, seed=0):
        self.p_drop, self.p_invent, self.p_misread = p_drop, p_invent, p_misread
        self.vocab = vocab or ["Nausea", "Headache", "Fatigue", "Dizziness", "Rash", "Pyrexia"]
        self.rng = random.Random(seed)

    def extract(self, narrative, true_pts):
        out = []
        for p in true_pts:
            u = self.rng.random()
            if u < self.p_drop:
                continue
            if u < self.p_drop + self.p_misread:
                out.append(p + " aggravated")      # near-miss term, not in source
                continue
            out.append(p)
        if self.rng.random() < self.p_invent:
            out.append(self.rng.choice(self.vocab))
        return out


class LLMExtractor:
    """Interface for a real model (Claude, Gemini, GPT, or an open model).
    Not executed in this prototype: needs an API key and network access."""

    PROMPT = ("Read this adverse event report and list every adverse reaction it mentions, "
              "one per line, using the wording in the report. Do not add reactions that are "
              "not stated.\n\nReport:\n{narrative}")

    def __init__(self, client, model):
        self.client, self.model = client, model

    def extract(self, narrative, true_pts=None):
        msg = self.client.messages.create(
            model=self.model, max_tokens=300,
            messages=[{"role": "user", "content": self.PROMPT.format(narrative=narrative)}])
        return [l.strip("-• ").strip() for l in msg.content[0].text.splitlines() if l.strip()]


def run_audit(con, extractor_a, extractor_b, n=2000, seed=7, src="raw"):
    """E4: run an extractor twice over n reports and audit every output."""
    ids = [r[0] for r in con.execute(
        f"SELECT primaryid FROM {src}_demo ORDER BY hash(primaryid || ?) LIMIT ?", [str(seed), n]).fetchall()]
    nar = narratives(con, src, ids)
    rows = []
    for r in nar.itertuples():
        src_pts = list(r.pt_list) if r.pt_list is not None else []
        o1 = extractor_a.extract(r.narrative, src_pts)
        o2 = extractor_b.extract(r.narrative, src_pts)
        au = audit(src_pts, o1, o2)
        # checker view: claims not found in the narrative text
        flagged = {c for c in o1 if c.lower() not in r.narrative.lower()}
        rows.append(dict(primaryid=r.primaryid, n_source=len(src_pts), n_claims=len(o1),
                         invented=len(au["invented"]), dropped=len(au["dropped"]),
                         inconsistent=len(au["inconsistent"]), flagged=len(flagged),
                         flagged_true=len(flagged & au["invented"])))
    return pd.DataFrame(rows)
