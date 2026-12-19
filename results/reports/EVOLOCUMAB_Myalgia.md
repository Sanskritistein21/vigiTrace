# vigiTrace investigation: EVOLOCUMAB – Myalgia

**Signal as computed:** ROR 5.18. **After vigiTrace's repairs:** ROR 3.43. **Reference (clean benchmark):** ROR 2.32.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 29 AI-extracted 'Myalgia' claims are not found in the source report | 29 of 112 | inflates the ROR by 39% | Drop unsupported AI claims; review the AI step's prompt and model |
| hidden duplicates | reporting+pipeline | 5 report(s) match another report except for a missing age | 5 of 112 | inflates the ROR by 7% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 348 reports name the drug as EVOLOCUAMB and were not mapped | 0 of 112 | inflates the ROR by 2% | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 71% of the pair's reports vs 43% of the drug's other reports (z=5.8). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- name variants × ai unsupported: +0.026 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × ai unsupported: +0.016 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × name variants: -0.006 on the log-ROR scale (together they partly cancel)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 271287271, 271434571, 271571581, 270064491, 270720661
- **name variants**: reports 238768523, 265387792, 266145764, 267001852, 267036012
- **ai unsupported**: reports 269919301, 270124051, 270226241, 270305041, 271406711

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._