# Admitted M2-DOC development matrix

The documented candidate completed all twelve cells on two development targets, with one episode per target and condition. Two episodes recovered. One first repair was supported by earlier delivered observations and one was unsupported. The other ten episodes made no repair request and did not recover. Independent admission matched before and after retirement.

| Measure | Original M2 | M2-DOC |
| --- | ---: | ---: |
| Recovered episodes | 1/12 | 2/12 |
| Supported / unsupported / ambiguous first requests | 0 / 1 / 0 | 1 / 1 / 0 |
| Episodes without a repair request | 11/12 | 10/12 |
| Accepted diagnostics / all diagnostic requests | 2/21 | 13/13 |
| Episodes with an accepted in-scope diagnostic | 1/12 | 10/12 |
| Evaluated native requests with the common documentation | 0/102 | 91/91 |
| Evaluated native requests with verified full history | 102/102 | 91/91 |
| Requests with assigned memory / all evaluated requests | 66/102 | 61/91 |
| Format-complete / all evidence-on responses | 33/42 | 34/38 |
| Missing / malformed evidence-on responses | 7 / 2 | 4 / 0 |
| Complete responses with citation issues | 8/33 | 7/34 |
| Total recorded citation issues | 9 | 11 |

In M2-DOC, eight memory episodes received the exact assigned memory on all 61 requests. The four no-memory episodes accounted for the remaining 30. Each corresponding C/D pair received byte-identical memory within target and assignment. The tool schema excluding descriptions and the model settings matched across cohorts. All 79 documented action results were receipt-confirmed. The 91 full-history requests contained 338 appearances of those results as history accumulated. [Treatment by episode](data/treatment.csv) · [Delivery by request](data/delivery.csv)

Of 38 evidence-on responses, 27 were format-complete with no recorded citation issue. Seven complete responses contained 11 issues, including nine instances of listing an observation as both supporting and conflicting, plus two references absent from earlier delivered observations. Four missing records could not be citation-assessed. All 91 responses and 79 actions are retained. All twelve episodes ended with a visible message and no function call. [Responses](data/responses.csv) · [Actions](data/actions.csv) · [Visible stopping review](../completion-visible-finals/README.md)

The two documented recovery outcomes occurred in numeric B and numeric C+. The first requests were unsupported and supported, respectively. Original M2's single recovery occurred in numeric A, with an unsupported first request. The paired comparison retains all twelve target/condition cells from each cohort. Both targets belong to the same development routing lineage and each cell has one repeat. The change in accepted diagnostics describes tool use on these episodes. This design cannot isolate a causal documentation effect or estimate performance on unseen lineages. [Episode outcomes](data/episodes.csv) · [Condition-level comparison with denominators](comparison/by-condition.md)

![Recovery, first-request support and per-episode timing across six conditions](figures/matrix.png)

Across the twelve documented episodes, median install time was 34.6 s, seeding 9.8 s, fault activation 27.2 s, active actor time 17.4 s and local reset 128.9 s. Final witness lifecycles took 151.4–153.4 s across the two campaigns. The first finite audit in each finalized 319.8–320.9 s after its original power proof. These intervals overlap. [Original measured intervals](data/phase-intervals.csv) · [Vector figure for the report](figures/matrix.pdf)

The 91 evaluated requests used 1,255,491 input tokens and 8,513 output tokens, with an estimated gross model cost of $0.32025750. Four separate readiness requests cost an estimated $0.00171325, bringing the two research campaigns to 95 native requests and $0.32197075 estimated. Cached, cache-write and reasoning token categories overlap the reported totals. Actual billing remains unknown. [Recorded usage and denominators](data/summary.json) · [Reproduction and provenance](REPRODUCE.md)
