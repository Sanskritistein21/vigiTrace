# vigiTrace investigation: ADALIMUMAB – Injection site pain

**Signal as computed:** ROR 1.95. **After vigiTrace's repairs:** ROR 1.07. **Reference (clean benchmark):** ROR 0.98.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| ai unsupported | ai | 29 AI-extracted 'Injection site pain' claims are not found in the source report | 29 of 145 | inflates the ROR by 40% | Drop unsupported AI claims; review the AI step's prompt and model |
| sender burst | reporting | BATCH-SENDER sent 19 reports on 20260815 (usual 1/day); SANDOZ sent 13 reports on 20260908 (usual 2/day); SANDOZ sent 10 reports on 20260909 (usual 2/day) | 52 of 145 | inflates the ROR by 25% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| hidden duplicates | reporting+pipeline | 5 report(s) match another report except for a missing age | 5 of 145 | inflates the ROR by 6% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| name variants | reporting+pipeline | 311 reports name the drug as ADALIMUAMB and were not mapped | 0 of 145 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 61% of the pair's reports vs 40% of the drug's other reports (z=4.6). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- sender burst × ai unsupported: +0.063 on the log-ROR scale (together they push the ROR further than separately)
- name variants × ai unsupported: -0.026 on the log-ROR scale (together they partly cancel)
- hidden duplicates × name variants: +0.025 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 269847424, 270598961, 271408281, 269842742, 273065481
- **name variants**: reports 116215754, 161917712, 170383584, 215897452, 216655914
- **sender burst**: reports 8000000001, 8000000021, 8000000031, 8000000051, 8000000061
- **ai unsupported**: reports 270078581, 270079511, 270554021, 270562522, 271776771

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._