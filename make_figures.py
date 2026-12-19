"""Draw every figure from results/*.csv into results/figures/."""
import math
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

R = "results"
F = f"{R}/figures"
os.makedirs(F, exist_ok=True)
BLUE, ORANGE, AQUA, VIOLET = "#257de0", "#f47230", "#00b894", "#6a4ce2"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                     "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
                     "figure.dpi": 150, "savefig.bbox": "tight"})
DIVERGE = LinearSegmentedColormap.from_list("div", [BLUE, "#f2f2f2", ORANGE])
LABEL = {"DUP": "Duplicates", "MISS_AGE": "Missing age", "NAME_VAR": "Drug-name variants",
         "BATCH": "Sender burst", "AI_HALLUC": "AI-invented reaction"}


def short(drug, pt):
    return f"{drug.title()} – {pt}"


def have(name):
    return os.path.exists(f"{R}/{name}")


# 1. completeness: FAERS 2026 vs the vigiGrade paper -----------------------------
if have("e1_completeness_by_occp_cod.csv"):
    d = pd.read_csv(f"{R}/e1_completeness_by_occp_cod.csv")
    names = {"MD": "Physician", "PH": "Pharmacist", "HP": "Other health professional", "CN": "Consumer",
             "LW": "Lawyer", "(missing)": "Not stated"}
    d["who"] = d.occp_cod.map(names)
    d = d.sort_values("share_well_documented")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), gridspec_kw={"width_ratios": [1.1, 1]})
    ax = axes[0]
    ax.barh(d.who, d.share_well_documented * 100, color=BLUE, height=0.55)
    paper = {"Physician": 24, "Consumer": 4}
    for i, w in enumerate(d.who):
        if w in paper:
            ax.plot(paper[w], i, "D", color=ORANGE, ms=7, zorder=3)
    for i, (w, v) in enumerate(zip(d.who, d.share_well_documented * 100)):
        ax.text(max(v, paper.get(w, 0)) + 1.0, i, f"{v:.0f}%", va="center", color=INK, fontsize=9)
    ax.set_xlim(0, 29)
    ax.set_xlabel("Well-documented reports (%)")
    ax.set_title("By reporter type", loc="left", color=INK)
    ax.plot([], [], "s", color=BLUE, label="FAERS 2026 Q3 (this study)")
    ax.plot([], [], "D", color=ORANGE, label="VigiBase 2007–2012 (Bergvall et al.)")
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    c = pd.read_csv(f"{R}/e1_completeness_by_occr_country.csv")
    c = c[c.occr_country != "(missing)"].head(8).sort_values("share_well_documented")
    ax = axes[1]
    ax.barh(c.occr_country, c.share_well_documented * 100, color=BLUE, height=0.55)
    for i, v in enumerate(c.share_well_documented * 100):
        ax.text(v + 0.6, i, f"{v:.0f}%", va="center", color=INK, fontsize=9)
    ax.set_xlabel("Well-documented reports (%)")
    ax.set_title("By country where the event occurred (8 largest)", loc="left", color=INK)
    fig.suptitle("Physicians document reports best; US-origin reports are least often well-documented",
                 x=0.01, ha="left", fontsize=11.5, color=INK, fontweight="bold")
    fig.tight_layout()
    fig.savefig(f"{F}/fig1_completeness.png")
    plt.close(fig)

# 2. dose-response ------------------------------------------------------------------
if have("e2_dose_response.csv"):
    d = pd.read_csv(f"{R}/e2_dose_response.csv")
    d["pct"] = (np.exp(d.dlogROR) - 1) * 100
    facs = list(LABEL)
    fig, axes = plt.subplots(1, 5, figsize=(13, 3.2), sharey=True)
    cols = [BLUE, ORANGE, AQUA]
    for ax, f in zip(axes, facs):
        x = d[d.factor == f]
        for (key, g), col in zip(x.groupby(["drug", "pt"], sort=False), cols):
            ax.plot(np.minimum(g.rate, 1.0) * 100, g.pct, "-o", color=col, lw=2, ms=5, label=short(*key))
        ax.axhline(0, color=MUTED, lw=0.8)
        ax.set_title(LABEL[f], loc="left", fontsize=10, color=INK)
        ax.set_xlabel("Planted rate (%)")
    axes[0].set_ylabel("Change in ROR (%)")
    axes[0].legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.suptitle("Each planted problem moves the signal in its own direction, and more as the rate grows",
                 x=0.01, ha="left", fontsize=11.5, color=INK, fontweight="bold")
    fig.tight_layout()
    fig.savefig(f"{F}/fig2_dose_response.png")
    plt.close(fig)

# 3. Shapley shares + interactions ----------------------------------------------------
if have("e3_oracle_shapley.csv"):
    s = pd.read_csv(f"{R}/e3_oracle_shapley.csv")
    facs = list(LABEL)
    m = s[[f"phi_{f}" for f in facs]].values
    m_pct = (np.exp(m) - 1) * 100
    lim = np.nanmax(np.abs(m_pct))
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 0.45 * len(s) + 1.8), gridspec_kw={"width_ratios": [1.5, 1]})
    ax = axes[0]
    ax.imshow(m_pct, cmap=DIVERGE, vmin=-lim, vmax=lim, aspect="auto")
    ax.set_xticks(range(len(facs)), [LABEL[f] for f in facs], rotation=20, ha="right")
    ax.set_yticks(range(len(s)), [short(r.drug, r.pt) for r in s.itertuples()])
    for i in range(m_pct.shape[0]):
        for j in range(m_pct.shape[1]):
            ax.text(j, i, f"{m_pct[i, j]:+.0f}%", ha="center", va="center", fontsize=8, color=INK)
    ax.grid(False)
    ax.set_title("Shapley share of each problem (effect on ROR)", loc="left", color=INK)
    pairs = [c for c in s.columns if c.startswith("int_")]
    im = np.zeros((len(facs), len(facs)))
    for c in pairs:
        i, j = c[4:].split("__")
        v = s[c].mean()
        im[facs.index(i), facs.index(j)] = im[facs.index(j), facs.index(i)] = v
    np.fill_diagonal(im, np.nan)
    ax = axes[1]
    lim2 = np.nanmax(np.abs(im))
    ax.imshow(im, cmap=DIVERGE, vmin=-lim2, vmax=lim2)
    ax.set_xticks(range(len(facs)), [LABEL[f] for f in facs], rotation=30, ha="right")
    ax.set_yticks(range(len(facs)), [LABEL[f] for f in facs])
    for i in range(len(facs)):
        for j in range(len(facs)):
            if i != j:
                ax.text(j, i, f"{im[i, j]:+.3f}", ha="center", va="center", fontsize=8, color=INK)
    ax.grid(False)
    ax.set_title("Average pairwise interaction (log-ROR)", loc="left", color=INK)
    fig.suptitle("Orange: the problem inflates the signal. Blue: it masks it. Off-diagonal: the domino effect",
                 x=0.01, ha="left", fontsize=11.5, color=INK, fontweight="bold")
    fig.tight_layout()
    fig.savefig(f"{F}/fig3_shapley.png")
    plt.close(fig)

# 4. repair: error before vs after, per scenario --------------------------------------
if have("e5_repair_attribution.csv"):
    a = pd.read_csv(f"{R}/e5_repair_attribution.csv")
    a["label"] = [f"{short(r.drug, r.pt)}  [{'all five' if r.n_planted == 5 else ', '.join(LABEL[x].lower().replace('ai-', 'AI-') for x in r.scenario.split('+'))}]"
                  for r in a.itertuples()]
    a = a.sort_values("err_before")
    fig, ax = plt.subplots(figsize=(10, 0.32 * len(a) + 1.2))
    y = np.arange(len(a))
    to_pct = lambda e: (np.exp(e) - 1) * 100
    ax.hlines(y, to_pct(a.err_after), to_pct(a.err_before), color=GRID, lw=3)
    ax.plot(to_pct(a.err_before), y, "o", color=ORANGE, ms=7, label="Before repair")
    ax.plot(to_pct(a.err_after), y, "o", color=BLUE, ms=7, label="After vigiTrace's repairs")
    ax.set_yticks(y, a.label, fontsize=7.5)
    ax.set_xlim(left=0)
    ax.set_xlabel("Distance of the ROR from its clean value (%)")
    ax.legend(frameon=False, loc="lower right")
    ax.set_title("Without the answer key, vigiTrace's repairs bring most signals back toward their clean value",
                 loc="left", color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig4_repair_effect.png")
    plt.close(fig)

# 5. repair order ----------------------------------------------------------------------
if have("e6_repair_order.csv"):
    o = pd.read_csv(f"{R}/e6_repair_order.csv")
    o = o[o.scenario.str.count(r"\+") == 4]  # full scenario: all five problems planted
    g = o.groupby(["order", "step"]).error.mean().reset_index()
    fig, ax = plt.subplots(figsize=(7, 3.6))
    for (name, col) in [("vigiTrace (largest share first)", BLUE), ("random (average)", MUTED),
                        ("fixed (pipeline order)", ORANGE)]:
        x = g[g.order == name]
        ax.plot(x.step, (np.exp(x.error) - 1) * 100, "-o", color=col, lw=2, ms=5, label=name)
    ax.set_xlabel("Repairs applied")
    ax.set_ylabel("Mean distance from clean ROR (%)")
    ax.set_xticks(sorted(g.step.unique()))
    ax.legend(frameon=False)
    ax.set_title("Fixing the largest cause first closes most of the gap in one step", loc="left",
                 color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig5_repair_order.png")
    plt.close(fig)

# 6. real case studies -------------------------------------------------------------------
if have("e7_real_case_studies.csv"):
    e = pd.read_csv(f"{R}/e7_real_case_studies.csv")
    e["share"] = e.pair_reports_in_bursts / e.a * 100
    e = e.sort_values("share")
    fig, ax = plt.subplots(figsize=(8, 2.6))
    ax.barh([short(r.drug, r.pt) for r in e.itertuples()], e.share, color=BLUE, height=0.5)
    for i, r in enumerate(e.itertuples()):
        ax.text(r.share + 1, i, f"{r.pair_reports_in_bursts} of {r.a} reports", va="center", fontsize=9, color=INK)
    ax.set_xlim(0, 115)
    ax.set_xlabel("Reports behind the signal that came from a single sender's burst (%)")
    ax.set_title("Real FAERS 2026 Q3: some signals rest almost entirely on one sender's bulk submission",
                 loc="left", color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig6_real_bursts.png")
    plt.close(fig)

# 7-10. the strict-order flow (results/flow) -------------------------------------------------
FL = f"{R}/flow"
EV = f"{R}/evaluation"
if os.path.exists(f"{EV}/comparison.csv"):
    e = pd.read_csv(f"{EV}/comparison.csv")
    e["err_A"] = (np.log(e.ROR_A) - np.log(e.ROR_true)).abs()
    e = e.sort_values("err_A")
    fig, ax = plt.subplots(figsize=(8, 4.2))
    y = np.arange(len(e))
    for i, r in enumerate(e.itertuples()):
        ax.plot([min(r.ROR_true, r.ROR_A, r.ROR_fixed), max(r.ROR_true, r.ROR_A, r.ROR_fixed)], [i, i],
                color=GRID, lw=2, zorder=1)
    ax.scatter(e.ROR_A, y, s=55, color=ORANGE, label="Stream A (published pipeline)", zorder=3)
    ax.scatter(e.ROR_fixed, y, s=55, color=BLUE, label="vigiTrace after its fixes", zorder=3)
    ax.scatter(e.ROR_true, y, s=90, facecolors="none", edgecolors=INK, linewidths=1.5, label="True value (original reports)", zorder=4)
    ax.set_yticks(y, [short(r.drug, r.pt) for r in e.itertuples()])
    ax.set_xscale("log")
    ticks = [1, 2, 5, 10, 20, 50]
    ax.set_xticks(ticks, [str(t) for t in ticks])
    ax.minorticks_off()
    ax.set_xlabel("Reporting odds ratio (log scale)")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8)
    ax.set_title("Each signal from the planted copy: Stream A, vigiTrace and the truth",
                 loc="left", color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig7_two_streams.png")
    plt.close(fig)

if os.path.exists(f"{EV}/caught_summary.csv"):
    c = pd.read_csv(f"{EV}/caught_summary.csv").set_index("error")
    order = [k for k in ["DUP", "OLD_VERSION", "NAME_VAR", "REAC_VARIANT", "BURST", "BAD_AGE", "DATE_ERR", "MISS_AGE"] if k in c.index]
    c = c.loc[order]
    fig, ax = plt.subplots(figsize=(8, 4.0))
    yy = np.arange(len(c))
    pa, pv = c.streamA_pct, c.vigiTrace_pct
    ax.barh(yy - 0.19, pv, height=0.36, color=BLUE, label="vigiTrace")
    ax.barh(yy + 0.19, pa, height=0.36, color=ORANGE, label="Stream A")
    for i in range(len(c)):
        ax.text(pa.iloc[i] + 1, yy[i] + 0.19, f"{pa.iloc[i]:.0f}%", va="center", fontsize=8, color=INK)
        ax.text(pv.iloc[i] + 1, yy[i] - 0.19, f"{pv.iloc[i]:.0f}%", va="center", fontsize=8, color=INK)
    ax.set_yticks(yy, list(c.label))
    ax.invert_yaxis()
    ax.set_xlim(0, 112)
    ax.set_xlabel("Planted errors caught, all 10 signals (%)")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8)
    ax.set_title("Which of the 8 planted error types each stream caught", loc="left", color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig8_caught.png")
    plt.close(fig)

if os.path.exists(f"{FL}/step4_shapley.csv"):
    s = pd.read_csv(f"{FL}/step4_shapley.csv")
    fixes = ["sender_burst", "ai_issues", "hidden_duplicates", "term_variants", "name_variants"]
    names = {"sender_burst": "Sender burst", "ai_issues": "AI notes", "hidden_duplicates": "Hidden duplicates",
             "term_variants": "Misspelled reaction", "name_variants": "Misspelled drug"}
    m = s.pivot_table(index=["drug", "pt"], columns="fix", values="effect_pct").reindex(columns=[f for f in fixes if f in s.fix.unique()])
    fig, ax = plt.subplots(figsize=(8, 4.4))
    lim = np.nanmax(np.abs(m.values)) if m.size else 1
    ax.imshow(m.values, cmap=DIVERGE, vmin=-lim, vmax=lim, aspect="auto")
    ax.grid(False)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            v = m.values[i, j]
            ax.text(j, i, "–" if v != v else f"{v:+.0f}%", ha="center", va="center", fontsize=8, color=INK)
    ax.set_xticks(range(m.shape[1]), [names[f] for f in m.columns], fontsize=8)
    ax.set_yticks(range(m.shape[0]), [short(d, p) for d, p in m.index], fontsize=8)
    ax.set_title("How much each problem moved each signal (Shapley effect on the ROR)", loc="left",
                 color=INK, fontweight="bold", fontsize=11)
    fig.tight_layout()
    fig.savefig(f"{F}/fig9_shapley_flow.png")
    plt.close(fig)

print("figures:", sorted(os.listdir(F)))
