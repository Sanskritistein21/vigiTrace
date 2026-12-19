"""Attribution engine: how much did each problem move a signal?

Shapley values split the change in a signal fairly among the problems: every
combination of problems is switched on or off, the signal is recomputed, and
each problem gets its average marginal effect. The Shapley interaction index
measures the domino effect: how much two problems together move the signal
beyond what each does alone.

Two modes:
  oracle  - players are planted errors (benchmark only; uses the answer key)
  repair  - players are the repairs vigiTrace suggests from its own detectors
            (what an analyst would actually run; no answer key needed)
The signal value is measured on the log scale: v(S) = log ROR(S) - log ROR(none).
"""
import itertools
import math

import pandas as pd

from . import ai_layer, inject, pipeline, signals


def shapley(players, v):
    """Exact Shapley values and pairwise interaction indices from a dict v[frozenset]."""
    n = len(players)
    phi = {}
    for i in players:
        others = [p for p in players if p != i]
        s = 0.0
        for k in range(len(others) + 1):
            w = math.factorial(k) * math.factorial(n - k - 1) / math.factorial(n)
            for S in itertools.combinations(others, k):
                S = frozenset(S)
                s += w * (v[S | {i}] - v[S])
        phi[i] = s
    inter = {}
    for i, j in itertools.combinations(players, 2):
        others = [p for p in players if p not in (i, j)]
        s = 0.0
        for k in range(len(others) + 1):
            w = math.factorial(k) * math.factorial(n - k - 2) / math.factorial(n - 1)
            for S in itertools.combinations(others, k):
                S = frozenset(S)
                s += w * (v[S | {i, j}] - v[S | {i}] - v[S | {j}] + v[S])
        inter[(i, j)] = s
    return phi, inter


def _logror(df):
    r = df.iloc[0]
    return math.log(r.ROR) if r.ROR and r.ROR > 0 and not math.isnan(r.ROR) else float("nan")


def oracle(con, drug, pt, rates, factors=inject.FACTORS, seed=2026, min_a=3):
    """Plant every subset of factors and measure the signal (2^k pipeline runs)."""
    rows, v = [], {}
    for k in range(len(factors) + 1):
        for S in itertools.combinations(factors, k):
            S = frozenset(S)
            inject.plant(con, drug, pt, S, rates, seed)
            ai_layer.check_claims(con, "inj")
            pipeline.run_pipeline(con, "inj", "sc", log=False)
            st = signals.ror(con, "sc", [(drug, pt)], min_a).iloc[0]
            v[S] = math.log(st.ROR)
            rows.append(dict(drug=drug, pt=pt, factors="+".join(sorted(S)) or "none", k=len(S),
                             a=st.a, ROR=st.ROR, ROR_lo=st.ROR_lo, signal=st.signal))
    base = v[frozenset()]
    v = {S: x - base for S, x in v.items()}
    phi, inter = shapley(list(factors), v)
    return pd.DataFrame(rows), phi, inter


def by_repairs(con, drug, pt, repairs, run_src="inj", min_a=3, base=None):
    """Shapley over vigiTrace's own repairs, applied to the corrupted data.
    v(R) = log ROR(corrupted) - log ROR(corrupted with repairs R): the part of
    the distortion each repair removes."""
    names = list(repairs)
    vals, rows = {}, []
    for k in range(len(names) + 1):
        for R in itertools.combinations(names, k):
            opts = dict(base or {})
            for r in R:
                opts.update(repairs[r])
            pipeline.run_pipeline(con, run_src, "rp", log=False, **opts)
            st = signals.ror(con, "rp", [(drug, pt)], min_a).iloc[0]
            vals[frozenset(R)] = math.log(st.ROR)
            rows.append(dict(repairs="+".join(R) or "none", a=st.a, ROR=st.ROR, signal=st.signal))
    corrupted = vals[frozenset()]
    v = {R: corrupted - x for R, x in vals.items()}
    phi, inter = shapley(names, v) if names else ({}, {})
    return pd.DataFrame(rows), phi, inter
