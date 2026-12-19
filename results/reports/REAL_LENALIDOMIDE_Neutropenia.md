# vigiTrace investigation: LENALIDOMIDE – Neutropenia

**Signal as computed:** ROR 4.44. **After vigiTrace's repairs:** ROR 4.76. _(Real data: no planted errors, so there is no reference value.)_

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | CIPLA sent 167 reports on 20260812 (usual 6/day); CIPLA sent 54 reports on 20260814 (usual 6/day); CIPLA sent 51 reports on 20260817 (usual 6/day) | 4 of 169 | masks the signal: ROR 7% lower | Review the burst with the sender; count it as one source event (stimulated reporting) |

## Trace examples (from the provenance store)

- **sender burst**: reports 259891922, 260072822, 261356583, 261850513, 262018283

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._