# Development evidence tables

## Deterministic diagnostic playbook at target admission

| Target | Supported first repair / admitted cycles | Independent recovery / admitted cycles |
| --- | ---: | ---: |
| Selector | 3/3 | 3/3 |
| Numeric | 3/3 | 3/3 |

Model requests in the entire M1 batch: 0. Three repeated cycles per target on one candidate. See the [baseline methods](README.md#playbook-methods).

## Intervention delivery and observed actions

| Measure and denominator | Original M2 | M2-DOC |
| --- | ---: | ---: |
| Evaluated native responses (total) | 102 | 91 |
| Exact common guide / all evaluated requests | 0/102 | 91/91 |
| Full permitted history / all evaluated requests | 102/102 | 91/91 |
| Memory-bearing / all evaluated requests | 66/102 | 61/91 |
| Verified matched C/D bytes / assigned episodes | 8/8 | 8/8 |
| Executed / attempted diagnostic requests | 2/21 | 13/13 |
| Format-complete / all evidence-on responses | 33/42 | 34/38 |
| Missing / all evidence-on responses | 7/42 | 4/38 |
| Malformed / all evidence-on responses | 2/42 | 0/38 |
| With citation issues / format-complete responses | 8/33 | 7/34 |
| Citation issues (total occurrences) | 9 | 11 |
| Complete without recorded citation issues / all evidence-on responses | 25/42 | 27/38 |
| Complete pre-repair check / evidence-on repair responses | 0/0 (undefined) | 1/1 |

M2-DOC assigned-request delivery: **61/61** verified memory-bearing requests among requests from the eight C/D episodes. The all-request row includes A/B.
Diagnostic execution records a tool result. Citation validation covers complete records only. Support uses the earlier delivered evidence. Recovery uses independent application checks.

## Exploratory post hoc inspection

| Episodes with a successful direct inspection of the nominated downstream Service / eligible episodes | Original M2 | M2-DOC |
| --- | ---: | ---: |
| Selector | 0/6 | 0/6 |
| Numeric | 3/6 | 2/6 |
| Applicable memory (C+, D+ across both targets) | 0/4 | 1/4 |

Three distinct Services directly inspected: 1/12 original and 2/12 DOC episodes. Subsets overlap. See [all episode rows](inspection.csv) and the [observable definition and limits](README.md#inspection-methods).
