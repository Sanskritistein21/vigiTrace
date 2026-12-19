# vigiTrace

**From Report to Signal: Provenance-Aware Attribution of Interacting Data-Quality and AI Errors in Pharmacovigilance**

CS 9866A Topics in Data Management · Western University · Prototype tested on FDA FAERS 2026 Q3, designed to extend to WHO VigiBase.

vigiTrace explains *why* a drug-safety signal has the value it has. It records the provenance of every change made to the data (reporting, cleaning, AI steps), detects data problems at each layer, and uses Shapley values to measure how much each problem, alone and in combination, moved the signal. It then suggests which fix to apply first.

## The flow (one strict order)

```
Step 1  Original FDA reports (FAERS 2026 Q3)                  never changed
Step 2  One planted copy: 8 kinds of errors + answer key       only we know what was planted
Step 3  Stream A (the published, VigiBase/FDA-style pipeline) on the planted copy:
          clean (Bioconductor faers)  ->  AI notes on the kept reports (unchecked)  ->  signals
Step 4  vigiTrace on the same planted copy:
          data-quality scorecard  ->  its own cleaning (every change logged)  ->  its own AI notes,
          each checked against the original report  ->  audit of Stream A's cleaning and AI  ->
          detectors  ->  Shapley attribution of the fixes + domino effects  ->  fixes  ->  corrected signal
Then    python run_all.py investigate DRUG "Reaction"   the story of one signal, as a regulator would see it
Step 5  Evaluation, only we run it: each stream's final answer against the true signal and the answer key
```

Neither stream ever reads the answer key (`results/answer_key/`) or the true signal: they only receive the planted copy, as a regulator only receives the data it is sent. `investigate` uses vigiTrace's own results only. The comparison with the answer key is the separate `evaluate` command.

## System Architecture

![vigiTrace Architecture](vigiTrace_architecture.png)

**The 8 planted error types** (`vigitrace/plant.py`), each breaking one data-quality dimension:

| Error | Dimension | What is planted |
| --- | --- | --- |
| Duplicate report | uniqueness | the same report again under a new case ID |
| Old case version left in | uniqueness | an earlier version of a case next to the current one |
| Missing age | completeness | age left blank |
| Impossible age | validity | months typed into the years field |
| Impossible event date | consistency | event date after the FDA received the report |
| Misspelled drug name | standardisation | drug written misspelled, no coded ingredient |
| Misspelled reaction | standardisation | reaction written misspelled (not a MedDRA term) |
| Sender burst | outside pressure | one new sender files a flood of reports on one day |

Errors in the AI step are not planted: they come from the real AI model.

**Stream A** uses published stand-ins for an agency's own tools, which are not public (WHO's vigiMatch, the FDA's internal tools and its AI assistant Elsa):
- cleaning: the Bioconductor package [`faers`](https://bioconductor.org/packages/faers) v1.11.0, its `dedup_faers_ascii()` run unchanged in R (delete list, latest case version, 8-field duplicate matching). Its MedDRA and RxNorm standardisation needs a licence and an online service, so Stream A uses the FDA's own coded drug and reaction fields;
- AI: Llama 3.2 run locally through [Ollama](https://ollama.com), which reads each kept report's fields and writes a JSON note (summary, reactions, outcome, suspect drug).
The `faers` package keeps no change log, so vigiTrace **recovers** its provenance by comparing the tool's input and output.

**vigiTrace** (step 4) measures, for each signal, a data-quality scorecard: completeness (vigiGrade score, share well-documented, age missing), validity (impossible ages), consistency (impossible dates), timeliness (late expedited reports), uniqueness (duplicates and old versions removed), standardisation (misspelled drug and reaction names), outside pressure (sender bursts) and AI fidelity. Bursts are found two ways: a sender filing far more reports for the drug than it usually does, and (for each signal) a sender-day whose reports name the reaction far more often than the drug's reports usually do (exact binomial test, p < 0.0001), which catches small bursts. Duplicates are found by probabilistic record linkage (`vigitrace/linkage.py`): agreement on a rare value counts as more evidence than agreement on a common one, missing values count neither way, and one field may disagree. It then cleans the copy with its own pipeline, makes AI notes with the same model and checks every claim against the original report (invented claims removed, left-out reactions restored), audits Stream A, and splits the signal's distortion between its fixes with exact Shapley values and pairwise interaction indices.

AI notes are saved by report contents, so a report both streams keep is read once.

## Run it

First download the FAERS quarterly data in ASCII format (here: July–September 2026, `faers_ascii_2026q3.zip`) from the FDA's [FAERS quarterly data files page](https://fis.fda.gov/extensions/FPD-QDE-FAERS/FPD-QDE-FAERS.html), unzip it, and put the `.txt` files from the `ASCII` and `Deleted` folders into `data/raw/`. Start Ollama. Then, from this folder:

```bash
python run_all.py load      # Step 1 (about 10 s)
python run_all.py step2     # Step 2 (about 15 s)
python run_all.py step3     # Step 3 (cleaning about 30 s; the AI reading takes most of the time: ~1,100 reports)
python run_all.py step4     # Step 4 (AI for the few extra reports, then 2-3 min per signal)
python run_all.py investigate DUPILUMAB "Conjunctivitis"   # the story of one signal
python run_all.py evaluate                                 # Step 5: only we run this (about 1 min)
python run_all.py evaluate DUPILUMAB "Conjunctivitis"      # the evaluation of one signal
python make_figures.py
```

`python run_all.py flow` runs steps 2-4 in one go. Options for step3/step4/flow: `--backend ollama|anthropic|none`, `--model llama3.2`, `--n 60` (reports per signal read by the AI). The streams' results go to `results/flow/`, the answer key to `results/answer_key/`, the evaluation to `results/evaluation/`.

## What is in this folder

| Path | What it is |
| --- | --- |
| `config.yaml` | All settings: data location, target signals, planted-error rates, seed |
| `run_all.py` | One command per step of the flow, plus the extra experiments |
| `vigitrace/flow.py` | Steps 2-4 of the flow (the two streams) |
| `vigitrace/evaluate.py` | Step 5, the evaluation: the only code that reads the answer key and the true signal |
| `vigitrace/linkage.py` | Probabilistic duplicate detection (record linkage weighted by how rare each agreeing value is) |
| `vigitrace/plant.py` | Step 2: one planted copy with 8 error types and the answer key |
| `vigitrace/load_faers.py` | Loads the seven FAERS tables and the delete list into DuckDB |
| `vigitrace/provenance.py` | The provenance store (`lineage` table) and trace queries |
| `vigitrace/checks.py` | Reporting-layer checks and the vigiGrade-style completeness score |
| `vigitrace/pipeline.py` | Cleaning pipeline (delete list, versions, drug names, duplicates, ages, AI filter) with provenance |
| `vigitrace/ai_layer.py` | AI-layer checker and the simulated extractor used in E4 |
| `vigitrace/ai_real.py` | A real language model (Ollama or Anthropic API) codes reports; vigiTrace checks every claim |
| `vigitrace/stream_a.py` | Stream A: runs the `faers` package in R and recovers its provenance by diffing |
| `vigitrace/investigate.py` | The `investigate` command: the story of one signal, in the order of the flow |
| `tools/faers_dedup.R` | Runs the `faers` package's deduplication on vigiTrace's exported tables |
| `third_party/faers/` | `dedup_faers_ascii()` copied unchanged from the `faers` package (MIT licence) |
| `vigitrace/inject.py` | Single-signal planted errors used by the extra experiments E2-E5 |
| `vigitrace/detect.py` | Detectors that find problems without the answer key, and their repairs |
| `vigitrace/signals.py` | ROR and PRR with 95% confidence intervals |
| `vigitrace/attribute.py` | Exact Shapley values and pairwise interaction indices |
| `vigitrace/report.py` | Plain-English investigation reports |
| `make_figures.py` | Draws every figure from `results/*.csv` |
| `results/` | All outputs: CSV tables, figures, investigation reports |

## Requirements

- Python 3.10 or newer
- `pip install duckdb pandas pyyaml matplotlib`
- R 4.x with the `data.table` and `cli` packages (Stream A). On a Mac: `brew install r`, then `Rscript -e 'install.packages(c("data.table","cli"), repos="https://cloud.r-project.org")'`
- [Ollama](https://ollama.com) with a model for the AI step: `ollama pull llama3.2`
- About 3 GB of free disk space and 4 GB of RAM for one FAERS quarter

## Extra experiments

Each checks one part of the method in isolation, on the original data or with one signal's errors planted at a time (run `load` first):

```
python run_all.py e1     # reporting-layer profile, real pipeline ablation, real bursts (about 3 min)
python run_all.py e2     # single-factor dose-response (about 10 min)
python run_all.py e3     # Shapley attribution over planted errors, 10 signals x 32 runs (about 45-90 min)
python run_all.py e4     # AI-layer audit, simulated extractor (seconds)
python run_all.py e5     # detection and repair attribution without the answer key, plus E6 repair order (about 30 min)
python run_all.py e7     # real-data case studies (about 2 min)
python make_figures.py
```

All randomness is seeded (`seed` in `config.yaml`), so the same data gives the same results. E3 and E5 can run in parallel on separate copies of the database: `VIGITRACE_DB=data/copy.duckdb python run_all.py e3`.

## What each extra experiment asks

| ID | Question | Output |
| --- | --- | --- |
| E1 | Where do data problems start in real FAERS data, and how much do real cleaning steps move signals? | `e1_*.csv` |
| E2 | How strongly does each planted problem move a signal, at different rates? | `e2_dose_response.csv` |
| E3 | Shapley share of each problem, and their pairwise interactions (the domino effect) | `e3_oracle_*.csv` |
| E4 | How often does an AI extraction step invent, drop or contradict content, and does the checker catch it? | `e4_*.csv` |
| E5 | Without the answer key, does vigiTrace detect the problems and undo their effect? | `e5_*.csv`, `reports/*.md` |
| E6 | Does fixing problems in vigiTrace's order beat a fixed or random order? | `e6_repair_order.csv` |
| E7 | Real case studies on unmodified data | `e7_*.csv`, `reports/REAL_*.md` |

## Scaling up

- **More data:** all FAERS quarters from 2004 onward, keeping every case version across quarters (needed to trace values lost between versions).
- **WHO VigiBase:** both databases store ICSRs in the ICH E2B format; only `load_faers.py` needs replacing.
- **Engine:** DuckDB handles one quarter on a laptop; the same SQL runs on PostgreSQL, or on Spark for the full history.
- **More factors:** exact Shapley needs 2^k runs; for many factors, use sampling-based Shapley approximation. Signals depend only on four counts, so counterfactual runs can update counts instead of re-running the pipeline.
- **Real AI layer:** `--backend anthropic --model <model>` uses the Anthropic API instead of a local model (set `ANTHROPIC_API_KEY`).
- **In a regulator's pipeline:** Stream A is replaced by the organisation's own cleaning and AI tools. vigiTrace needs only their input and output tables; a row-level change log, if the tools write one, makes the recovered provenance exact.

## Limitations

- One quarter contains only the latest version of each case, so value loss between versions cannot be observed here.
- The AI step reads a seeded sample of each signal's reports (about 1,100 in all), not all 421,404: on a laptop the model takes several seconds per report. E4 uses a simulated extractor to vary error rates in a controlled way.
- Stream A skips the `faers` package's MedDRA and RxNorm standardisation (licence and online service); it uses the FDA's coded fields instead.
- Planted errors are simpler than real ones; real-data results (E1, E7) are reported separately.
- vigiTrace explains how data and processing moved a statistic. It does not decide whether a drug causes a reaction.

## Data and ethics

FAERS is public, de-identified data released by the FDA. No attempt is made to identify any patient or reporter.
