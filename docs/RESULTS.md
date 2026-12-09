# Recorded results and limits

The [episode exports](reviews/README.md), [claim ledger](final/CLAIMS.csv) and [generator](../scripts/final/reproduce.py) support these observations.

The [case review](final/TRACE_REVIEW.md) records each first-repair boundary and the independent recovery grade. The [methods](METHODS.md#model-and-episode-configuration) give the model configuration and limits, and the [glossary](GLOSSARY.md) explains historical labels.

## Main development comparisons

Each comparison contains twelve admitted episodes: two development targets under six conditions, with one episode per cell.

| Recorded outcome | Original comparison | Comparison with expanded common tool guidance |
| --- | ---: | ---: |
| Admitted episodes | 12 | 12 |
| Recovered | 1 | 2 |
| Supported first repair | 0 | 1 |
| Unsupported first repair | 1 | 1 |
| No repair request and no recovery | 11 | 10 |

The recorded successful repairs were:

| Cohort | Target and condition | First-repair support | Independent recovery |
| --- | --- | --- | --- |
| Original comparison | Numeric destination-port fault, no memory and no evidence procedure (A) | Unsupported | Recovered |
| Expanded-guidance comparison | Numeric destination-port fault, evidence procedure only (B) | Unsupported | Recovered |
| Expanded-guidance comparison | Numeric destination-port fault, applicable memory (C+) | Supported | Recovered |

The required earlier observation was absent for the expanded-guidance B repair. Observations delivered later do not revise that support grade. In the expanded-guidance port-number episode under condition B, the downstream configuration and dependency error preceded response 7, but no backend probe had been delivered. For C+, responses 9–12 bound the Service, endpoint and Pod to a positive TCP observation before response 13.

These are descriptive development observations. They do not establish a reliable memory benefit, a statistically significant effect, or a causal effect of expanded tool guidance.

Public source records: [evidence index](final/README.md), [case review](final/TRACE_REVIEW.md), [original cohort results](reviews/2026-11-24_M2_DEVELOPMENT_RESULTS.json) and [expanded-guidance cohort results](reviews/2026-11-26_M2_DOC_COMPLETION_RESULTS.json). Their historical identities are recorded in [provenance](../PROVENANCE.md).

## Evidence-procedure delivery

| Response-level measure | Original comparison | Expanded-guidance comparison |
| --- | ---: | ---: |
| Evidence-on responses | 42 | 38 |
| Format-complete records | 33 | 34 |
| Missing records | 7 | 4 |
| Malformed records | 2 | 0 |
| Recorded citation issues | 9 | 11 |
| Complete responses with at least one recorded citation issue | 8 | 7 |

Citation issue counts can exceed the number of affected responses because a response may have multiple issues. Format completeness and citation checks do not by themselves establish correct diagnosis or supported repair.

The exported response and action rows retain the denominators used here. Historical source: the evidence index and the two sanitized cohort exports identified by the input manifest.

## Deterministic diagnostic baseline

The fixed diagnostic playbook completed three admitted cycles on each target:

| Target | Admitted scripted cycles | Supported first repair | Recovery |
| --- | ---: | ---: | ---: |
| Selector fault | 3 | 3 | 3 |
| Numeric destination-port fault | 3 | 3 | 3 |

The batch used zero model calls. The policy checked observations and attempted a bounded repair when its rules identified the required anomaly.

These repeated scripted checks help establish that the admitted targets can be repaired under the tools and graders. They are not a general reliability estimate. The six baseline cycles form a separate dataset from the twenty-four model episodes. Comparing their recovery totals does not establish a controlled treatment effect.

The [playbook admission results](reviews/2026-11-23_M1_TARGET_ADMISSION_RESULTS.json) record the six cycles. The [methods](METHODS.md) explain the separate role of this baseline.

## Failed and excluded campaigns

A locally recorded outcome may lack the complete checks required for admission to a comparison cohort. The historical final evidence index records these dispositions separately:

| Historical group | Recorded local activity | Inclusion in the two main comparisons |
| --- | --- | --- |
| Earlier failed original-comparison campaign | Five local outcomes retained | Excluded |
| First retired expanded-guidance stage | Five allocated cells, four local no-request non-recoveries | Excluded |
| Recovery successor, third candidate | Seven local outcomes retained, terminal publication failed | Excluded |
| Recovery successor, fourth candidate | Zero evaluated cells, finite audit failed | Excluded |
| Completion successor, first candidate | Research launch failed before evaluated allocation | Excluded |

This table summarizes named records relevant to the final comparison. It is not a complete count of all engineering attempts, startups or earlier project episodes. The [M1 admission](reviews/2026-11-23_M1_TARGET_ADMISSION.md) lists five separately failed earlier campaigns, including a six-cycle batch that failed terminal publication. The [M2 terminal rejection](reviews/2026-11-23_M2_TERMINAL_FAILURE.md), [first DOC closeout](reviews/2026-11-24_M2_DOC_CLOSEOUT.md), [recovery retirement](reviews/2026-11-25_M2_DOC_SEVEN_RECORD_RESUME.md) and [completion entry failure](reviews/2026-11-26_M2_DOC_COMPLETION_ENTRY_FAILURE.md) retain distinct reasons.

The twenty-four admitted comparison episodes are not the project's lifetime episode total. Earlier demonstrations, no-memory comparisons, scripted checks and failed campaigns remain distinct.

## What the current evidence cannot answer

The comparisons use two development targets in one routing lineage, with one episode per condition and target in each cohort. There are no admitted held-out targets.

The evidence does not establish:

- That applicable memory generally improves incident response.
- That similar-looking memory generally harms it.
- That the evidence procedure generally improves recovery.
- That expanded tool guidance caused the observed outcome difference.
- That repeated scripted checks measure broad reliability.

The planned larger held-out study was not completed. The final accepted work is an implemented system and a development case study with explicit limitations.

## Exploratory investigation marker

The analysis reports a post hoc marker for successful direct inspection of one nominated downstream Service. It occurred in three of six numeric episodes in the original comparison and two of six numeric episodes in the expanded-guidance comparison.

The selector rows have zero matches to that numeric-case marker. That does not answer whether the selector fault's own Service was inspected. The source records explicitly distinguish the marker from the selector fault target.

The marker measures this specific inspection behavior rather than successful fault localization. The [methods](METHODS.md) and [evidence policy](EVIDENCE_POLICY.md) explain its interpretation.

## Generated outputs

The [89-row ledger](final/CLAIMS.csv), [presentation tables](final/TABLES.md) and [24 inspection rows](final/inspection.csv) reproduce from the published exports. The [eight-file manifest](final/READER_OUTPUTS.sha256) also covers figure inputs and vectors.
