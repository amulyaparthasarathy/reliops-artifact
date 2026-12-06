# Reproduce the twelve-episode visible stopping review

Run the commands below from the repository root in the qualified analysis environment. Set `COMPLETION_RUN` to the private candidate's run directory containing `research-01` and `research-02`. Set `ANALYSIS_PYTHON` to the qualified Python executable. Outputs go into a new temporary directory. The first campaign contributes incident ordinals 1–7 and the second contributes 8–12.

```bash
set -eu
: "${COMPLETION_RUN:?Set COMPLETION_RUN to the preserved private candidate run directory}"
: "${ANALYSIS_PYTHON:?Set ANALYSIS_PYTHON to the qualified Python executable}"
export PYTHONPATH="$PWD/src"
report=docs/reviews/completion-visible-finals
tmp_review=$(mktemp -d)
sha256sum --check "$report/SHA256SUMS"
"$ANALYSIS_PYTHON" -B scripts/m2/review_completion_finals.py \
  "$COMPLETION_RUN/research-01" "$tmp_review/opening" \
  --local-start 1 --episode-start 1 --count 7 --scope opening-campaign-local \
  --notes "$report/opening-notes.json"
"$ANALYSIS_PYTHON" -B scripts/m2/review_completion_finals.py \
  "$COMPLETION_RUN/research-02" "$tmp_review/closing" \
  --local-start 8 --episode-start 8 --count 5 --scope closing-campaign-local \
  --notes "$report/closing-notes.json"
"$ANALYSIS_PYTHON" -B scripts/m2/combine_completion_visible.py \
  "$COMPLETION_RUN/research-01" "$tmp_review/opening/visible-finals.json" \
  "$COMPLETION_RUN/research-02" "$tmp_review/closing/visible-finals.json" \
  "$tmp_review/complete"
for artifact in README.md episode-review.csv visible-finals.json
do
  cmp "$report/$artifact" "$tmp_review/complete/$artifact"
done
```

The reader checks the recorded SHA-256 of each incident's model transcript, report, process result, scored actions and support and recovery grades. It verifies transcript order and joins each delivered result to its gateway request, acknowledgement and presentation. It checks that the actual last native input contains each earlier delivered observation in order. The final text comes only from visible response message content. The coded notes and per-episode output bind each paraphrase to the hashes of the original trace, final text, delivered results and local disposition.

The combined reader checks the two campaign inputs against their recorded digests, verifies all twelve incidents again, and counts successful TCP observations from delivered results. The table and JSON preserve campaign membership. Their admission status records the time of this review. The reproduction uses closed incident files and performs no live operations.

[Output and source digests](SHA256SUMS) · [Aggregate denominators and per-episode evidence hashes](visible-finals.json)
