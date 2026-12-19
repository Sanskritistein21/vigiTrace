# vigiTrace investigation: DUPILUMAB – Conjunctivitis

**Signal as computed:** ROR 19.50. **After vigiTrace's repairs:** ROR 9.12. **Reference (clean benchmark):** ROR 7.36.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 401 AI-extracted 'Conjunctivitis' claims are not found in the source report | 400 of 772 | inflates the ROR by 115% | Drop unsupported AI claims; review the AI step's prompt and model |
| sender burst | reporting | BATCH-SENDER sent 78 reports on 20260815 (usual 2/day) | 78 of 772 | inflates the ROR by 19% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| name variants | reporting+pipeline | 4505 reports name the drug as DUPILUAMB and were not mapped | 0 of 772 | masks the signal: ROR 15% lower | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |
| hidden duplicates | reporting+pipeline | 29 report(s) match another report except for a missing age | 29 of 772 | masks the signal: ROR 2% lower | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |

**Contributing condition:** age missing in 47% of the pair's reports vs 26% of the drug's other reports (z=13.3). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- name variants × ai unsupported: +0.146 on the log-ROR scale (together they push the ROR further than separately)
- sender burst × ai unsupported: +0.132 on the log-ROR scale (together they push the ROR further than separately)
- hidden duplicates × ai unsupported: +0.045 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 270563481, 269887681, 262293446, 269607382, 249455144
- **name variants**: reports 178356042, 209706803, 223925205, 226872936, 227967952
- **sender burst**: reports 8000000001, 8000000021, 8000000031, 8000000051, 8000000061
- **ai unsupported**: reports 241680372, 269520101, 269523991, 269558341, 269595941

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._