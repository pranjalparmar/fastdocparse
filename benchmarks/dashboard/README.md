# Benchmark dashboard generator

The public dashboard lives in [`docs/benchmarks/`](../../docs/benchmarks/README.md).
It is plain Markdown and static SVG, generated from the committed JSON reports
under `reports/` so the numbers cannot drift from the raw artifacts. A compact
preview block in the root [`README.md`](../../README.md) links from a small
dashboard graphic to the full dashboard. Only the block between the preview
markers in `README.md` is generated; the rest of the root README is hand-written.

## Regenerate and check

From the repository root:

```bash
python benchmarks/dashboard/build.py
python benchmarks/dashboard/build.py --check
python benchmarks/dashboard/build.py --validate-submission benchmarks/dashboard/submission.example.json
python benchmarks/dashboard/build.py --hash-artifact reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json
```

`--check` compares every generated Markdown, SVG, and root-README preview file
with what is committed and exits non-zero if any file is stale. Run it after
changing a report, status item, schema, or generator.

## Sources

| Source | Used for |
|---|---|
| [`reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json`](../../reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json) | Eval-set leaderboard, charts, and per-document drilldown |
| [`reports/funsd-ocr-baseline.json`](../../reports/funsd-ocr-baseline.json) | FUNSD baseline, charts, and per-page drilldown |
| [`reports/cord-v2-test-baseline.json`](../../reports/cord-v2-test-baseline.json) | CORD v2 test baseline and drilldown |
| [`reports/cord-v2-validation-baseline.json`](../../reports/cord-v2-validation-baseline.json) | CORD v2 validation baseline and drilldown |
| [`reports/cord-v2-validation-grouping-sweep.json`](../../reports/cord-v2-validation-grouping-sweep.json) | Validation-only grouping sweep chart and table |
| [`reports/cord-v2-failure-diagnostics.json`](../../reports/cord-v2-failure-diagnostics.json) | CORD failure-category sample counts |
| [`reports/ctdar-trackb1-baseline.json`](../../reports/ctdar-trackb1-baseline.json) | cTDaR baseline, chart, and per-page drilldown |
| [`benchmarks/dashboard/status.json`](status.json) | Curated status and next-steps panel |
| [`benchmarks/dashboard/submission.schema.json`](submission.schema.json) | Submission-ready JSON manifest format |

## Leaderboard policy

- V1 leaderboards include only verified in-repo runs rendered directly from
  committed report JSON. Single-baseline benchmarks say so explicitly.
- External model or variant runs use
  [`submission.schema.json`](submission.schema.json) and start as `pending`.
  They are not added to a leaderboard until reviewed and marked
  `verified_external`.
- Status items link to the tracking issues instead of duplicating live issue
  state. Update [`status.json`](status.json) when project status changes.
- The generator validates the manifest example against the schema, including
  that a `verified_in_repo` manifest points at an existing artifact whose
  SHA-256 matches. Artifact hashing normalizes CRLF/CR line endings to LF so
  hashes are identical across platforms; use `--hash-artifact` to compute one.

## Generated files

The generator owns:

- `docs/benchmarks/README.md`
- `docs/benchmarks/eval-set.md`
- `docs/benchmarks/funsd.md`
- `docs/benchmarks/cord-v2.md`
- `docs/benchmarks/ctdar.md`
- `docs/benchmarks/submissions.md`
- `docs/benchmarks/assets/*.svg`
- the generated benchmark preview block in the root `README.md` (between
  `<!-- BEGIN GENERATED BENCHMARK PREVIEW ... -->` and
  `<!-- END GENERATED BENCHMARK PREVIEW -->`)

Do not edit those generated sections or files by hand; edit the generator or
source data and rerun it.
