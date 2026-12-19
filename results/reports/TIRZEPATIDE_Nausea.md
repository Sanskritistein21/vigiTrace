# vigiTrace investigation: TIRZEPATIDE – Nausea

**Signal as computed:** ROR 7.15. **After vigiTrace's repairs:** ROR 5.02. **Reference (clean benchmark):** ROR 4.27.

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | ELI LILLY AND CO sent 951 reports on 20260816 (usual 187.5/day); BATCH-SENDER sent 790 reports on 20260815 (usual 95.25/day) | 1741 of 4755 | inflates the ROR by 26% | Review the burst with the sender; count it as one source event (stimulated reporting) |
| hidden duplicates | reporting+pipeline | 261 report(s) match another report except for a missing age | 261 of 4755 | inflates the ROR by 6% | Allow duplicate matching when age is missing (relaxed rule), or recover age from earlier case versions |
| ai unsupported | ai | 152 AI-extracted 'Nausea' claims are not found in the source report | 152 of 4755 | inflates the ROR by 6% | Drop unsupported AI claims; review the AI step's prompt and model |
| name variants | reporting+pipeline | 2007 reports name the drug as TIRZEPATDIE and were not mapped | 0 of 4755 | no visible effect | Add a fuzzy-matching rule (or these spellings) to the drug dictionary |

**Contributing condition:** age missing in 83% of the pair's reports vs 48% of the drug's other reports (z=39.6). Missing ages stop the strict duplicate rule from matching copies, which is why some duplicates survived cleaning.

## Interactions between causes

- name variants × sender burst: -0.019 on the log-ROR scale (together they partly cancel)
- hidden duplicates × sender burst: +0.018 on the log-ROR scale (together they push the ROR further than separately)
- sender burst × ai unsupported: +0.011 on the log-ROR scale (together they push the ROR further than separately)

## Trace examples (from the provenance store)

- **hidden duplicates**: reports 271978331, 271035991, 270271443, 267446492, 269247622
- **name variants**: reports 248471073, 249661393, 256367132, 259156243, 259382072
- **sender burst**: reports 256485263, 262158132, 263480712, 264027652, 266075102
- **ai unsupported**: reports 269145642, 269534501, 269592311, 269643731, 269688131

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._