# vigiTrace investigation: Adalimumab – Injection site pain

FAERS 2026 Q3, the data set both streams received. 95 reports name Adalimumab as the main suspect drug together with Injection site pain.

## 1. Stream A: the published pipeline

Clean with the Bioconductor `faers` package → AI notes on the kept reports → signal. The package keeps no log of what it changed; vigiTrace recovered it by comparing its input and output.

- **Cleaning (recovered):** 12 report(s) removed as older case version; 5 report(s) removed as multi-source duplicate, 8-field match.
- **AI notes:** the AI step was not run.
- **Signal:** ROR 1.32 (95% CI 1.05–1.66), 78 reports, a signal.

## 2. vigiTrace: data-quality scorecard of the reports behind the signal

| Measure | Value |
| --- | --- |
| completeness: average vigiGrade score | 0.31 |
| completeness: well-documented (score > 0.8) | 3% |
| completeness: age missing | 40% |
| validity: impossible age (> 120 years) | 9% |
| consistency: event date after FDA receipt or before drug start | 48% |
| timeliness: expedited report sent late | 0% |
| uniqueness: duplicates or old versions removed | 24% |
| standardisation: misspelled drug names (share of the drug's reports) | 11% |
| standardisation: reaction names that are not MedDRA terms | 13% |
| outside pressure: reports from a sender burst | 54% |
| AI fidelity: AI notes that changed this signal | 0% |

## 3. vigiTrace: its own cleaning (provenance record)

- 13 report(s) removed (older case version)
- 3 report(s) merged as duplicates
- 5 report(s) impossible age blanked

## 4. vigiTrace: its own AI notes, checked against the original reports

- the AI step was not run

## 5. Where Stream A went wrong

- **Duplicates the strict rule missed:** 10 report(s) are linked to another report by record linkage (agreement on rare values) although the exact duplicate rule kept both.
- **Misspelled drug names:** 310 reports name the drug as ADALIMUAMB and were not mapped.
- **Misspelled reaction names:** 12 report(s) give the reaction as Injection site pian, which is not a MedDRA term.
- **Sender burst:** BURST-SENDER-9 sent 19 reports on 20260815 (usual 1/day); SANDOZ sent 12 reports on 20260908 (usual 2/day); SANDOZ sent 10 reports on 20260909 (usual 2/day); BURST-SENDER-9 sent 19 of 19 reports naming the reaction on 20260815 (usual rate 2.9%, p=5e-30).

## 6. What moved the signal, what to fix first, and the corrected signal

- **vigiTrace's cleaning, before fixes:** ROR 1.34, 79 reports.

| Fix order | Problem found | Effect on the signal (Shapley) | Suggested fix |
| --- | --- | --- | --- |
| 1 | Sender burst | pushed the ROR up 29% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| 2 | Misspelled reaction names | pulled the ROR down 14% | Map reaction names to the closest MedDRA term before counting |
| 3 | Duplicates the strict rule missed | pushed the ROR up 14% | Use record linkage, which tolerates missing or mistyped fields, before counting |
| 4 | Misspelled drug names | pushed the ROR up 1% | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

Strongest domino effect: Misspelled reaction names × Sender burst (-0.039 on the log scale: they partly cancel).

- **Corrected signal after vigiTrace's fixes:** ROR 1.04, 67 reports, not a signal.

_vigiTrace explains how the data and its processing moved this number. Whether the drug causes the reaction is a clinical judgement._

(saved to results/reports/INVESTIGATE_ADALIMUMAB_Injection_site_pain.md, 2s)
