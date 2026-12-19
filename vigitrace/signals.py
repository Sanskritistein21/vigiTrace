"""Disproportionality statistics for drug-reaction pairs.

For a pair (drug D, reaction E), over the N reports kept by the pipeline:
    a = reports with D (primary suspect) and E
    b = reports with D, without E
    c = reports with E, without D
    d = reports with neither
ROR = (a/b) / (c/d), with a 95% CI on the log scale; PRR = (a/(a+b)) / (c/(c+d)).
"""
import math

import pandas as pd


def counts(con, run, pairs):
    N = con.execute(f"SELECT count(*) FROM {run}_cases").fetchone()[0]
    rows = []
    for drug, pt in pairs:
        a, nd = con.execute(
            f"""SELECT count(DISTINCT primaryid) FILTER (WHERE pt = ?),
                       count(DISTINCT primaryid)
                FROM {run}_de WHERE drug = ?""", [pt, drug]).fetchone()
        ne = con.execute(
            f"SELECT count(DISTINCT primaryid) FROM {run}_reac WHERE pt = ?", [pt]).fetchone()[0]
        rows.append(dict(drug=drug, pt=pt, a=a, b=nd - a, c=ne - a, d=N - nd - ne + a, N=N))
    return pd.DataFrame(rows)


def stats(df, min_a=3):
    out = df.copy()
    rors, los, his, prrs = [], [], [], []
    for r in out.itertuples():
        a, b, c, d = r.a, r.b, r.c, r.d
        if min(a, b, c, d) <= 0:
            rors.append(math.nan); los.append(math.nan); his.append(math.nan); prrs.append(math.nan)
            continue
        ror = (a / b) / (c / d)
        se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        rors.append(ror)
        los.append(math.exp(math.log(ror) - 1.96 * se))
        his.append(math.exp(math.log(ror) + 1.96 * se))
        prrs.append((a / (a + b)) / (c / (c + d)))
    out["ROR"], out["ROR_lo"], out["ROR_hi"], out["PRR"] = rors, los, his, prrs
    out["signal"] = (out["a"] >= min_a) & (out["ROR_lo"] > 1)
    return out


def ror(con, run, pairs, min_a=3):
    return stats(counts(con, run, pairs), min_a)
