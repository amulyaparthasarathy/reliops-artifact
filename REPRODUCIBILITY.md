# Reproduce the offline results

Run the [README quick start](README.md#run-the-example-and-regenerate-the-report-figures) from a fresh export. The reader lock includes the base runtime and build dependencies. The optional provider lock belongs to the historical live environment. The local wheel installs `reliops-example`, `reliops-gateway` and `reliops-launch`. Use the first entry point for this example.

After installation the [verification script](scripts/verify-reader.sh) changes out of the checkout for the example and runs each process with external networking disabled. It uses a new output directory on every invocation. These commands run the two activities individually from the same installation:

```bash
root=$PWD
(cd "$reader" && unshare -Urn "$reader/venv/bin/reliops-example" "$reader/separate-example")
unshare -Urn "$py" -IB scripts/final/reproduce.py "$reader/separate-analysis"
(cd "$reader/separate-analysis" && sha256sum -c "$root/docs/final/READER_OUTPUTS.sha256")
```

| Scripted case | First-request support | Fixture recovered |
| --- | --- | --- |
| Probe before repair | Supported | Yes |
| Probe after repair | Unsupported | Yes |
| Finish without repair | No request | No |

Inspect each `result.json` for the delivered prefix, classification and independent functional grade. The research system uses additional graders and delayed-write accounting. Original traces, resource bindings, source memories, private assignment rationale, resets and authority ledgers stay with the private archive. Regenerating tables does not regrade those traces.

## Output identities

The analysis reads [24 fixed inputs](docs/final/inputs.sha256) and the exact [accepted decision](docs/DECISIONS.md). It checks target/condition order, response/action joins, receipt identities and delivery denominators. The original matrix plotter checks its own nested export. The ordinary contract covers three text tables, figure-input JSON and four SVGs. Open the report panels and matrix PDF at reading size and inspect both grades, labels and timings.

To compare all thirteen files with the original ARM64 rendering contract, run from the checkout root:

```bash
manifest="$PWD/docs/final/FD3_OUTPUTS.sha256"
(cd "$reader/output/analysis" && sha256sum -c "$manifest")
cmp docs/reviews/completion-matrix/figures/matrix.pdf "$reader/output/analysis/figures/matrix.pdf"
cmp docs/reviews/completion-matrix/figures/matrix.png "$reader/output/analysis/figures/matrix.png"
```

PDF/PNG encodings depend on the rendering environment. The destination result and its platform are in the [validation record](docs/VALIDATION.md). If `unshare -Urn true` fails, use a Linux installation allowing unprivileged user and network namespaces. A namespace failure leaves the isolation check incomplete.
