# vigiTrace investigation: PEMBROLIZUMAB – Hypothyroidism

**Signal as computed:** ROR 45.06. **After vigiTrace's repairs:** ROR 25.84. **Reference (clean benchmark):** ROR 23.54.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | BATCH-SENDER sent 27 reports on 20260815 (usual 1/day) | 27 of 154 | inflates the ROR by 24% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| ai unsupported | ai | 25 AI-extracted 'Hypothyroidism' claims are not found in the source report | 25 of 154 | inflates the ROR by 24% | Drop unsupported AI claims; review the AI step's prompt and model |
| hidden duplicates | reporting+pipeline | 12 report(s) match another report except for a missing age | 12 of 154 | inflates the ROR by 12% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 271 reports name the drug as PEMBROLIZUAMB and were not mapped | 0 of 154 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 52% of the pair's reports vs 13% of the drug's other reports (z=12.8). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- sender burst × ai unsupported: +0.044 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × sender burst: +0.022 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × ai unsupported: +0.021 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 270571911, 269719371, 270994321, 269949511, 272421121
- **name variants**: reports 170298973, 178782024, 220936954, 228298162, 249768462
- **sender burst**: reports 8000000001, 8000000021, 8000000031, 8000000051, 8000000061
- **ai unsupported**: reports 269880401, 270007821, 271239411, 271428151, 271430231

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._