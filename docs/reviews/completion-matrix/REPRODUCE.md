# Reproduce the admitted matrix and historical comparison

The completion retirement SHA-256 is `19bc2033e185cd10bf85b9aac2e902c53cd4f96e94bb52b727020f3f7bfb00ad`. Admissions before and after retirement both have SHA-256 `5eacfbdc83671218e176f5d5ce4e2e89e915259b352231b6f475df8712ded9af`. The source candidate commit is `76acc1f3493643f8b6acbcb302d9c04e384007d8`. The public comparison provenance records both candidate identities, both admissions and retirements, both export manifests, and the number of targets, lineages and repeats. [Comparison provenance](comparison/comparison-provenance.json)

From the report repository root, set the following environment variables to the preserved private inputs and qualified interpreters:

- `NEW_RETIREMENT` and `ORIGINAL_RETIREMENT` point to the respective closed `M2_RETIREMENT.json` files.
- `ORIGINAL_CONTROL_EXPORT` points to the already verified original-only export with manifest SHA-256 `953f065b3332db4005fe205e1fb5d6a5f397f8f0d5f1fe0df734cdfec003894a`.
- `TASK_PYTHON` is the task interpreter with pinned project dependencies. `PLOT_PYTHON` is the retained plotting interpreter with Matplotlib 3.11.2.

The reproduction writes to a fresh private temporary directory. Preserve the private matched-cell join there. Only the condition aggregates and their provenance belong in the public comparison.

```bash
set -eu
umask 077
: "${NEW_RETIREMENT:?}" "${ORIGINAL_RETIREMENT:?}" "${ORIGINAL_CONTROL_EXPORT:?}" "${TASK_PYTHON:?}" "${PLOT_PYTHON:?}"
export PYTHONPATH="$PWD/src"
report=docs/reviews/completion-matrix
tmp_export=$(mktemp -d)
new_hash=19bc2033e185cd10bf85b9aac2e902c53cd4f96e94bb52b727020f3f7bfb00ad
admission_hash=5eacfbdc83671218e176f5d5ce4e2e89e915259b352231b6f475df8712ded9af
control_manifest=953f065b3332db4005fe205e1fb5d6a5f397f8f0d5f1fe0df734cdfec003894a
documented_manifest=25ec85f6679c062c7e6639f2c1e381feac6349ac29bd358c1771798be8f5d5b4
sha256sum -c "$report/SHA256SUMS"
for admission in M2_ADMISSION_BEFORE_RETIREMENT.json M2_ADMISSION.json
do
  printf '%s  %s\n' "$admission_hash" "$(dirname "$NEW_RETIREMENT")/$admission" | sha256sum -c -
done
"$TASK_PYTHON" -B scripts/m2/export_matrix.py \
  --retirement "$NEW_RETIREMENT" --retirement-sha256 "$new_hash" --output "$tmp_export/documented"
"$TASK_PYTHON" -B scripts/m2/export_completion_delivery.py \
  "$NEW_RETIREMENT" "$new_hash" "$tmp_export/delivery.csv"
"$PLOT_PYTHON" -B scripts/m2/plot_matrix.py "$tmp_export/documented" "$tmp_export/figures"
"$TASK_PYTHON" -B scripts/m2/paired_matrix.py \
  --original "$ORIGINAL_CONTROL_EXPORT" --original-manifest-sha256 "$control_manifest" \
  --original-retirement "$ORIGINAL_RETIREMENT" --documented "$tmp_export/documented" \
  --documented-manifest-sha256 "$documented_manifest" --documented-retirement "$NEW_RETIREMENT" \
  --output "$tmp_export/comparison"
for f in actions.csv episodes.csv export-hashes.json phase-intervals.csv responses.csv summary.json treatment.csv visible-finals.csv
do
  cmp "$report/data/$f" "$tmp_export/documented/$f"
done
cmp "$report/data/delivery.csv" "$tmp_export/delivery.csv"
for f in figure-input.json matrix.png matrix.pdf
do
  cmp "$report/figures/$f" "$tmp_export/figures/$f"
done
diff -r "$report/comparison" "$tmp_export/comparison/public"
```

The parser verifies each original incident member against its case inventory and replays treatment, support and recovery against the independently admitted result. Each native request is joined to its wire response and settled usage. Per-request delivery checks compare the exact documentation and full native request history against the replay and the ordered acknowledgements for every earlier gateway result. A value of zero in the first request's prior-results column means no earlier result existed. All later appearances of a result in history remain distinct from its original delivery.

The original comparison uses its admitted, independently verified historical export. When reconstructing that input from the archived original-evidence view, run `scripts/m2/export_matrix.py` with `--original-control`, its original retirement SHA-256 and original outer inventory SHA-256 `7e0c36804be533dfbda19a3fdf8044f7a45f53624855cb045fafa00733d714fd`. The comparison rejects changed export manifests or unequal corresponding memory bytes. The original control has 102 evaluated requests and the documented cohort has 91. Their numerical ceilings and usage estimates retain separate denominators.

[Source and artifact digests](SHA256SUMS) · [Documented native evidence and export hashes](data/summary.json) · [Plot inputs and library version](figures/figure-input.json)
