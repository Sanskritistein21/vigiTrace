# vigiTrace investigation: LENALIDOMIDE – Neutropenia

**Signal as computed:** ROR 8.49. **After vigiTrace's repairs:** ROR 5.18. **Reference (clean benchmark):** ROR 4.44.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 52 AI-extracted 'Neutropenia' claims are not found in the source report | 51 of 730 | inflates the ROR by 25% | Drop unsupported AI claims; review the AI step's prompt and model |
| sender burst | reporting | CIPLA sent 146 reports on 20260812 (usual 6/day); BATCH-SENDER sent 52 reports on 20260815 (usual 2/day); CIPLA sent 47 reports on 20260810 (usual 6/day) | 502 of 730 | inflates the ROR by 18% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| hidden duplicates | reporting+pipeline | 19 report(s) match another report except for a missing age | 19 of 730 | inflates the ROR by 10% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 600 reports name the drug as LENALIDOMDIE and were not mapped | 0 of 730 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 55% of the pair's reports vs 10% of the drug's other reports (z=22.5). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- hidden duplicates × sender burst: +0.022 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × ai unsupported: +0.019 on the log-ROR scale (together they push the ROR further than separately)
- sender burst × ai unsupported: +0.019 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 271484911, 270000291, 271123221, 269757922, 269974891
- **name variants**: reports 2064236353, 207331989, 2280713311, 247039992, 248724016
- **sender burst**: reports 271118051, 271118061, 271118091, 271118101, 271118111
- **ai unsupported**: reports 267679842, 267985894, 268317162, 268416082, 268633643

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._