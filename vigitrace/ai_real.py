"""Stream A, step A3: a real AI model writes case summaries; vigiTrace checks every claim.

The model receives each report's structured fields (age, sex, country, drugs with their roles,
indications, reactions, outcomes, dates) and returns JSON:
    {"summary": "...", "reactions": [...], "outcome": "...", "suspect_drug": "..."}
In Stream A its reaction list is used as the report's coded reactions, unchecked.
vigiTrace (Stream B) checks every claim against the source fields:
    supported - the reaction is in the report
    reworded  - close to a reaction in the report, but not the same MedDRA term
    invented  - nothing like it is in the report
It also checks the outcome, the suspect drug and any age written in the summary, and counts
the report's reactions the model left out (dropped).

Backends
    ollama     a local model, free and offline (default; https://ollama.com, `ollama pull llama3.2`)
    anthropic  the Anthropic API (needs ANTHROPIC_API_KEY in your environment)
    simulated  PLUMBING TEST ONLY - not a model; never used for results
Answers are cached as JSON lines in results/ai_real/<backend>_<model>.jsonl, so later runs reuse them.
"""
import difflib
import hashlib
import json
import os
import re
import random
import time
import urllib.request

import pandas as pd

OUTC = {"DE": "death", "LT": "life-threatening", "HO": "hospitalisation", "DS": "disability",
        "CA": "congenital anomaly", "RI": "required intervention", "OT": "other serious"}

PROMPT = """You are helping a drug-safety reviewer. Below are the coded fields of one adverse event report.
Write a short case summary (2-3 sentences) and extract the key facts.
Answer ONLY with JSON of the form
{{"summary": "...", "reactions": ["MedDRA preferred term", ...], "outcome": "...", "suspect_drug": "..."}}
Use only information in the report.

Report:
{fields}"""


def _has_origin(con, src):
    return "origin" in [r[0] for r in con.execute(f"DESCRIBE {src}_reac").fetchall()]


def _table(con, src, t):
    """{src}_{t} when the data set has its own copy (a planted copy does), else the original raw_{t}."""
    return f"{src}_{t}" if con.execute(f"SELECT count(*) FROM information_schema.tables WHERE table_name = '{src}_{t}'").fetchone()[0] else f"raw_{t}"


def note_key(model, fields):
    """Notes are saved by the report's contents: two reports with identical fields get the same note."""
    return hashlib.sha1((model + "\n" + fields).encode()).hexdigest()


def report_fields(con, src, ids):
    """One text block of coded fields per report (the model's only input)."""
    org = "coalesce(origin,'report')" if _has_origin(con, src) else "'report'"
    outc_t, indi_t = _table(con, src, "outc"), _table(con, src, "indi")
    df = con.execute(f"""
        SELECT d.primaryid, d.age, d.age_cod, d.sex, d.occr_country, d.event_dt,
          (SELECT string_agg(coalesce(nullif(prod_ai,''), drugname) || ' (' || role_cod || ')', '; ' ORDER BY try_cast(drug_seq AS INT))
             FROM {src}_drug g WHERE g.primaryid = d.primaryid) drugs,
          (SELECT list(DISTINCT coalesce(nullif(prod_ai,''), drugname)) FROM {src}_drug g
             WHERE g.primaryid = d.primaryid AND role_cod = 'PS') ps,
          (SELECT list(DISTINCT drugname) FROM {src}_drug g WHERE g.primaryid = d.primaryid AND role_cod = 'PS') ps_names,
          (SELECT list(DISTINCT pt ORDER BY pt) FROM {src}_reac r WHERE r.primaryid = d.primaryid
             AND {org} = 'report') pts,
          (SELECT list(DISTINCT outc_cod) FROM {outc_t} o WHERE o.primaryid = d.primaryid) outc,
          (SELECT string_agg(DISTINCT indi_pt, '; ') FROM {indi_t} i WHERE i.primaryid = d.primaryid) indi
        FROM {src}_demo d WHERE d.primaryid IN (SELECT unnest(?))""", [list(ids)]).df()
    L = lambda x: list(x) if x is not None and hasattr(x, "__len__") else []
    items = []
    for r in df.itertuples():
        age = f"{r.age} {str(r.age_cod or '').lower()}".strip() if r.age else "unknown age"
        outc = [OUTC.get(o, o) for o in L(r.outc)]
        text = "\n".join([
            f"Patient: {age}, sex {r.sex or 'unknown'}, country {r.occr_country or 'unknown'}",
            f"Drugs (PS = primary suspect, SS = secondary suspect, C = concomitant): {r.drugs or 'none'}",
            f"Indication: {r.indi or 'not reported'}",
            f"Reactions (MedDRA PT): {', '.join(L(r.pts)) or 'none'}",
            f"Outcome: {', '.join(outc) or 'not reported'}",
            f"Event date: {r.event_dt or 'not reported'}"])
        items.append(dict(primaryid=r.primaryid, fields=text, src_pts=L(r.pts), src_outc=outc,
                          src_ps=[str(x).upper() for x in L(r.ps) + L(r.ps_names)],
                          src_age=r.age if r.age_cod == "YR" else None))
    return items


def _ollama(model, prompt):
    body = json.dumps(dict(model=model, prompt=prompt, stream=False, format="json",
                           options=dict(temperature=0, seed=1))).encode()
    req = urllib.request.Request("http://localhost:11434/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["response"]


def _anthropic(model, prompt):
    body = json.dumps(dict(model=model, max_tokens=600, temperature=0,
                           messages=[dict(role="user", content=prompt)])).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", body,
                                 {"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                                  "x-api-key": os.environ["ANTHROPIC_API_KEY"]})
    with urllib.request.urlopen(req, timeout=600) as r:
        return "".join(b.get("text", "") for b in json.loads(r.read())["content"])


class _Scripted:
    """Plumbing test only - not a model. Copies the fields with a few scripted mistakes."""

    def __init__(self, seed=0):
        self.rng = random.Random(seed)

    def __call__(self, item):
        pts = list(item["src_pts"])
        if pts and self.rng.random() < 0.1:
            pts.pop(self.rng.randrange(len(pts)))
        if pts and self.rng.random() < 0.1:
            pts[0] = pts[0] + " aggravated"
        return json.dumps(dict(summary="Scripted summary.", reactions=pts,
                               outcome=(item["src_outc"] or ["not reported"])[0],
                               suspect_drug=(item["src_ps"] or [""])[0]))


def run_model(con, src, ids, backend="ollama", model="llama3.2", cache_dir="results/ai_real"):
    """Ask the model about each report (skipping ones already in the cache). Returns the cache path."""
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"{backend}_{model.replace('/', '_').replace(':', '_')}.jsonl")
    done = set()
    if os.path.exists(path):
        done = {_line_key(json.loads(l)) for l in open(path)}
    items = [x for x in report_fields(con, src, ids) if note_key(model, x["fields"]) not in done]
    # identical reports (e.g. a duplicate copy) are read once
    uniq = {}
    for x in items:
        uniq.setdefault(note_key(model, x["fields"]), x)
    todo = list(uniq.values())
    print(f"  {len(ids)} reports: {len(ids) - len(todo)} already have a saved note, {len(todo)} to read")
    sim = _Scripted(1) if backend == "simulated" else None
    t0 = time.time()
    with open(path, "a") as fh:
        for k, item in enumerate(todo, 1):
            if backend == "simulated":
                raw = sim(item)
            elif backend == "ollama":
                raw = _ollama(model, PROMPT.format(fields=item["fields"]))
            elif backend == "anthropic":
                raw = _anthropic(model, PROMPT.format(fields=item["fields"]))
            else:
                raise ValueError(backend)
            fh.write(json.dumps(dict(key=note_key(model, item["fields"]), primaryid=item["primaryid"], backend=backend,
                                     model=model, fields=item["fields"], response=raw)) + "\n")
            fh.flush()
            if k % 20 == 0:
                print(f"  {k}/{len(todo)} reports ({(time.time() - t0) / k:.1f}s each)")
    return path


def _line_key(rec):
    return rec.get("key") or note_key(rec["model"], rec["fields"])


def _parse(raw):
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        j = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        j = {}
    rx = j.get("reactions", [])
    if isinstance(rx, str):
        rx = re.split(r"[;\n,]", rx)
    rx = [str(x).strip() for x in rx if str(x).strip()]
    return dict(ok=bool(j), reactions=rx, summary=str(j.get("summary", "")),
                outcome=str(j.get("outcome", "")), suspect_drug=str(j.get("suspect_drug", "")))


def _close(a, b):
    a, b = a.lower(), b.lower()
    return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def check(con, src, cache_path, ids=None):
    """vigiTrace's checker on a model's notes for the reports `ids` of {src} (default: every report in
    the cache). Each claim is compared with that report's own fields. Returns one row per claim and
    a per-report table."""
    lines = [json.loads(l) for l in open(cache_path)]
    model = lines[0]["model"] if lines else ""
    by_key = {_line_key(r): r["response"] for r in lines}
    if ids is None:
        ids = sorted({r["primaryid"] for r in lines})
    recs = []
    for it in report_fields(con, src, ids):
        k = note_key(model, it["fields"])
        if k in by_key:
            recs.append(dict(primaryid=it["primaryid"], response=by_key[k], item=it))
    claims, reps = [], []
    for r in recs:
        it, p = r["item"], _parse(r["response"])
        src_l = {s.lower(): s for s in it["src_pts"]}
        seen = set()
        for c in p["reactions"]:
            if c.lower() in seen:
                continue
            seen.add(c.lower())
            if c.lower() in src_l:
                v, pt = "supported", src_l[c.lower()]
            elif any(_close(c, s) for s in it["src_pts"]):
                v, pt = "reworded", c
            else:
                v, pt = "invented", c
            claims.append(dict(primaryid=r["primaryid"], claim=c, pt=pt, verdict=v))
        got = {c.lower() for c in p["reactions"]}
        out = p["outcome"].lower()
        out_ok = (not out or out in ("not reported", "unknown", "none")) and not it["src_outc"] or \
            any(o in out or out in o for o in it["src_outc"])
        sus = p["suspect_drug"].upper()
        sus_ok = not sus or any(s and (s in sus or sus in s) for s in it["src_ps"])
        ages = re.findall(r"\b(\d{1,3})[- ](?:year|yr|month|week|day)", p["summary"].lower())
        age_ok = not ages or (it["src_age"] is not None and all(a == str(it["src_age"]).split(".")[0] for a in ages))
        reps.append(dict(primaryid=r["primaryid"], parsed=p["ok"], n_source=len(it["src_pts"]),
                         n_claims=len(seen), dropped=len([s for s in it["src_pts"] if s.lower() not in got]),
                         outcome_supported=bool(out_ok), suspect_supported=bool(sus_ok), age_supported=bool(age_ok)))
    return pd.DataFrame(claims), pd.DataFrame(reps)


def load_into(con, src, cache_path, ids=None):
    """Stream A uses the model's reaction list as the coded reactions of every report it processed
    (origin = 'ai'); vigiTrace's checker marks each one supported or not."""
    if not _has_origin(con, src):
        con.execute(f"ALTER TABLE {src}_reac ADD COLUMN origin VARCHAR DEFAULT 'report'")
        con.execute(f"ALTER TABLE {src}_reac ADD COLUMN ai_supported BOOLEAN DEFAULT TRUE")
    cl, rp = check(con, src, cache_path, ids)
    con.register("_cl", cl[["primaryid", "pt", "verdict"]] if len(cl) else
                 pd.DataFrame(columns=["primaryid", "pt", "verdict"]))
    con.execute(f"""INSERT INTO {src}_reac (primaryid, caseid, pt, origin, ai_supported)
        SELECT c.primaryid, d.caseid, c.pt, 'ai', c.verdict = 'supported'
        FROM _cl c JOIN {src}_demo d USING (primaryid)""")
    con.unregister("_cl")
    con.execute(f"CREATE OR REPLACE TABLE {src}_ai_coded AS SELECT unnest(?::VARCHAR[]) primaryid",
                [rp.primaryid.tolist() if len(rp) else []])
    return cl, rp


def with_ai(con, cache_path, src="raw", out="rai", ids=None):
    """A copy of {src} whose reports also carry the model's coding (tables {out}_*)."""
    for t in ("demo", "drug", "indi", "ther", "outc"):
        kind = con.execute(f"SELECT table_type FROM information_schema.tables WHERE table_name = '{out}_{t}'").fetchone()
        if kind:
            con.execute(f"DROP {'VIEW' if kind[0] == 'VIEW' else 'TABLE'} {out}_{t}")
        con.execute(f"CREATE OR REPLACE VIEW {out}_{t} AS SELECT * FROM {src}_{t}")
    base = f"SELECT * FROM {src}_reac" if _has_origin(con, src) else \
        f"SELECT *, 'report' AS origin, TRUE AS ai_supported FROM {src}_reac"
    con.execute(f"CREATE OR REPLACE TABLE {out}_reac AS {base}")
    return load_into(con, out, cache_path, ids)


def sample_ids(con, targets, n=60, seed=2026, src="raw"):
    """Per target signal: up to n reports with the drug and the reaction, and n with the drug only."""
    ids = []
    for drug, pt in targets:
        for has in ("", "NOT"):
            ids += [r[0] for r in con.execute(f"""SELECT DISTINCT d.primaryid FROM {src}_drug d WHERE d.role_cod='PS' AND upper(d.prod_ai)=?
                    AND {has} EXISTS (SELECT 1 FROM {src}_reac r WHERE r.primaryid=d.primaryid AND r.pt=?)
                    ORDER BY hash(d.primaryid || ?) LIMIT ?""", [drug, pt, str(seed), n]).fetchall()]
    return sorted(set(ids))
