# vigiTrace investigation: RITUXIMAB – Infusion related reaction

**Signal as computed:** ROR 21.73. **After vigiTrace's repairs:** ROR 14.91. **Reference (clean benchmark):** ROR 12.18.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | BATCH-SENDER sent 28 reports on 20260815 (usual 3/day); PFIZER sent 22 reports on 20260729 (usual 4/day); PFIZER sent 20 reports on 20260728 (usual 4/day) | 70 of 191 | inflates the ROR by 23% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| ai unsupported | ai | 21 AI-extracted 'Infusion related reaction' claims are not found in the source report | 21 of 191 | inflates the ROR by 18% | Drop unsupported AI claims; review the AI step's prompt and model |
| name variants | reporting+pipeline | 232 reports name the drug as RITUXIAMB and were not mapped | 0 of 191 | masks the signal: ROR 4% lower | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |
| hidden duplicates | reporting+pipeline | 2 report(s) match another report except for a missing age | 2 of 191 | inflates the ROR by 4% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |

**Contributing condition:** age missing in 63% of the pair's reports vs 25% of the drug's other reports (z=10.2). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- sender burst × ai unsupported: +0.029 on the log-ROR scale (together they push the ROR further than separately)
- name variants × sender burst: -0.029 on the log-ROR scale (together they partly cancel)
- name variants × ai unsupported: -0.014 on the log-ROR scale (together they partly cancel)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 270281481, 272523062
- **name variants**: reports 105425224, 173114482, 1850919214, 1854826020, 194388532
- **sender burst**: reports 8000000001, 8000000021, 8000000031, 8000000051, 8000000061
- **ai unsupported**: reports 269535891, 271322372, 271351953, 271614261, 271720731

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._