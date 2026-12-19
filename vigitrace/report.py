"""Investigation report: plain-English findings for one signal, where every
claim points to report IDs or lineage records, so nothing is made up."""
import math


def _effect(v):
    """Shapley value on the log-ROR scale -> plain words."""
    pct = (math.exp(v) - 1) * 100
    if abs(pct) < 1:
        return "no visible effect"
    return f"inflates the ROR by {pct:.0f}%" if pct > 0 else f"masks the signal: ROR {abs(pct):.0f}% lower"


def investigation(drug, pt, clean, corrupted, repaired, findings, phi, inter, trace_examples, pair_ids=None):
    lines = [f"# vigiTrace investigation: {drug} – {pt}", ""]
    ref = (f" **Reference (clean benchmark):** ROR {clean:.2f}." if clean == clean
           else " _(Real data: no planted errors, so there is no reference value.)_")
    lines.append(f"**Signal as computed:** ROR {corrupted:.2f}. "
                 f"**After vigiTrace's repairs:** ROR {repaired:.2f}.{ref}")
    lines += ["", "## What moved the signal", "",
              "| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |",
              "| --- | --- | --- | --- | --- | --- |"]
    for name, v in sorted(phi.items(), key=lambda kv: -abs(kv[1])):
        f = findings[name]
        n_pair = len(set(f.get("ids", [])) & set(pair_ids)) if pair_ids else "-"
        if pair_ids:
            n_pair = f"{n_pair} of {len(pair_ids)}"
        lines.append(f"| {name.replace('_', ' ')} | {f['layer']} | {f['evidence']} | {n_pair} | {_effect(v)} | {f['fix']} |")
    ma = findings.get("missing_age")
    if ma and ma.get("flag"):
        lines += ["", f"**Contributing condition:** {ma['evidence']}. Missing ages stop the strict duplicate "
                      "rule from matching copies, which is why some duplicates survived cleaning."]
    if inter:
        top = sorted(inter.items(), key=lambda kv: -abs(kv[1]))[:3]
        lines += ["", "## Interactions between causes", ""]
        for (i, j), v in top:
            lines.append(f"- {i.replace('_',' ')} × {j.replace('_',' ')}: {v:+.3f} on the log-ROR scale "
                         f"({'together they push the ROR further than separately' if v > 0 else 'together they partly cancel'})")
    lines += ["", "## Trace examples (from the provenance store)", ""]
    for name, rows in trace_examples.items():
        lines.append(f"- **{name.replace('_',' ')}**: reports " + ", ".join(rows[:5]))
    lines += ["", "_vigiTrace explains how data and processing moved this statistic. "
                  "It does not decide whether the drug causes the reaction._"]
    return "\n".join(lines)
