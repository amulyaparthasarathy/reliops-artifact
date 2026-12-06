# M2-DOC first candidate: observation-profile integration failure

The first M2-DOC candidate passed its production qualification but delivered a
broader input change than authorized. It is a failed engineering allocation,
not a documentation-effect cohort. The original M2 results remain unchanged.

## Reproduced implementation defect

The profile registry reached the new request builder, but five gateway/native
transport switches still recognized only the historical M2 experiment:
common workload/service projections, workload raw-read capacity in the engine
and transport, and EndpointSlice validation in the engine and transport.
Actual saved observations omitted the common Pod inventory and extension fields.
The defect is established from source, installed-runtime reproduction and saved
native observations, independently of recovery or repair scores.

The correction registers the new experiment in those existing switches. It does
not change historical branches, observation formats, permissions, schemas,
scorers or diagnostic policy. Seven added observation regressions fail against
the first installed candidate (six failures, one error); the corrected source
passes them. The expanded focused suite has 15 passing tests, including exact
owner/UID cleanup rejection and replay of bounded cleanup receipts.
