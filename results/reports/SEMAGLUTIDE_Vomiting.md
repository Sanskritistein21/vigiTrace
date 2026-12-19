# vigiTrace investigation: SEMAGLUTIDE – Vomiting

**Signal as computed:** ROR 6.50. **After vigiTrace's repairs:** ROR 4.20. **Reference (clean benchmark):** ROR 3.89.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | BATCH-SENDER sent 250 reports on 20260815 (usual 2/day); BPI LABS, LLC sent 55 reports on 20260701 (usual 2/day) | 305 of 1300 | inflates the ROR by 26% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| hidden duplicates | reporting+pipeline | 81 report(s) match another report except for a missing age | 81 of 1300 | inflates the ROR by 11% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| ai unsupported | ai | 87 AI-extracted 'Vomiting' claims are not found in the source report | 87 of 1300 | inflates the ROR by 10% | Drop unsupported AI claims; review the AI step's prompt and model |
| name variants | reporting+pipeline | 1045 reports name the drug as SEMAGLUTDIE and were not mapped | 0 of 1300 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 70% of the pair's reports vs 44% of the drug's other reports (z=17.5). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- name variants × sender burst: -0.020 on the log-ROR scale (together they partly cancel)
- sender burst × ai unsupported: +0.020 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × sender burst: +0.019 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 265013032, 270648231, 272353311, 270586541, 270140711
- **name variants**: reports 187429214, 227330255, 234122464, 234123142, 235895292
- **sender burst**: reports 8000000001, 8000000021, 8000000031, 8000000051, 8000000061
- **ai unsupported**: reports 270059511, 270392291, 270540671, 270586631, 270622081

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._