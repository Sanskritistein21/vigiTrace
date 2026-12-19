# vigiTrace investigation: UPADACITINIB – Herpes zoster

**Signal as computed:** ROR 13.29. **After vigiTrace's repairs:** ROR 7.98. **Reference (clean benchmark):** ROR 5.74.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 40 AI-extracted 'Herpes zoster' claims are not found in the source report | 40 of 115 | inflates the ROR by 55% | Drop unsupported AI claims; review the AI step's prompt and model |
| hidden duplicates | reporting+pipeline | 5 report(s) match another report except for a missing age | 5 of 115 | inflates the ROR by 8% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 438 reports name the drug as UPADACITIINB and were not mapped | 0 of 115 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 62% of the pair's reports vs 29% of the drug's other reports (z=7.6). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- hidden duplicates × name variants: +0.030 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × ai unsupported: +0.025 on the log-ROR scale (together they push the ROR further than separately)
- name variants × ai unsupported: -0.024 on the log-ROR scale (together they partly cancel)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 262199004, 270493681, 270146251, 270089121, 269722392
- **name variants**: reports 217056672, 233180115, 237804122, 239739684, 243278058
- **ai unsupported**: reports 249933576, 257132103, 262686558, 269218682, 271345421

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._