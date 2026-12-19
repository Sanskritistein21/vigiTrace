# vigiTrace investigation: ABALOPARATIDE – Dizziness

**Signal as computed:** ROR 8.55. **After vigiTrace's repairs:** ROR 6.85. _(Real data: no planted errors, so there is no reference value.)_

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | RADIUS PHARM sent 1104 reports on 20260701 (usual 7/day); RADIUS PHARM sent 240 reports on 20260703 (usual 7/day); RADIUS PHARM sent 139 reports on 20260702 (usual 7/day) | 268 of 356 | inflates the ROR by 25% | Review the burst with the sender; count it as one source event (stimulated reporting) |

## Trace examples (from the provenance store)

- **sender burst**: reports 269482901, 269482931, 269482941, 269482951, 269482961

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._