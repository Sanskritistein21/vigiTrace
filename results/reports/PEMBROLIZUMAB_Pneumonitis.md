# vigiTrace investigation: PEMBROLIZUMAB – Pneumonitis

**Signal as computed:** ROR 18.37. **After vigiTrace's repairs:** ROR 9.97. **Reference (clean benchmark):** ROR 7.00.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 25 AI-extracted 'Pneumonitis' claims are not found in the source report | 25 of 68 | inflates the ROR by 62% | Drop unsupported AI claims; review the AI step's prompt and model |
| hidden duplicates | reporting+pipeline | 3 report(s) match another report except for a missing age | 3 of 68 | inflates the ROR by 8% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 269 reports name the drug as PEMBROLIZUAMB and were not mapped | 0 of 68 | inflates the ROR by 6% | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 44% of the pair's reports vs 13% of the drug's other reports (z=7.2). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- hidden duplicates × ai unsupported: +0.027 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × name variants: -0.003 on the log-ROR scale (together they partly cancel)
- name variants × ai unsupported: -0.002 on the log-ROR scale (together they partly cancel)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 270350381, 271927381, 270578771
- **name variants**: reports 170298973, 178782024, 220936954, 228298162, 249768462
- **ai unsupported**: reports 250766108, 255398093, 265362125, 270559741, 270621192

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._