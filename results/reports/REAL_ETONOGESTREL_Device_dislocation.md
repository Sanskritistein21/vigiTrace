# vigiTrace investigation: ETONOGESTREL – Device dislocation

**Signal as computed:** ROR 15.62. **After vigiTrace's repairs:** ROR 35.87. _(Real data: no planted errors, so there is no reference value.)_

## What moved the signal

| Cause | Layer | Evidence | Reports behind the signal | Effect (Shapley) | Suggested fix |
| --- | --- | --- | --- | --- | --- |
| sender burst | reporting | ORGANON sent 2272 reports on 20260912 (usual 4/day); ORGANON sent 2001 reports on 20260913 (usual 4/day); ORGANON sent 1699 reports on 20260911 (usual 4/day) | 199 of 215 | masks the signal: ROR 56% lower | Review the burst with the sender; count it as one source event (stimulated reporting) |

## Trace examples (from the provenance store)

- **sender burst**: reports 272461211, 272461221, 272461251, 272461281, 272461291

_vigiTrace explains how data and processing moved this statistic. It does not decide whether the drug causes the reaction._