This PR is superseded by a split set of PRs:

- #109 — structured PDF parsing package + `inspect` CLI (core feature)
- #110 — opt-in `ExtractionConfig.structured_pdf` routing change
- #111 — benchmark, report, and research-note material

The unused compatibility wrappers (`extraction/`, `ingestion/`, `ocr/`, `text/`) are dropped; nothing imports them.
