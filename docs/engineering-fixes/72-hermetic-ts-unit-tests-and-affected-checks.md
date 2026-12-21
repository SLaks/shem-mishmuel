# 72 — Hermetic TS Unit Tests, Structural Contract Checks & Change-Aware Verification

## Summary

Decouples all `tests/js/**/*.test.ts` unit tests from mutable live `data/maamarim/**` and `data/indexes/**` files using a shared strictly typed fixture (`tests/js/fixtures/sampleMaamar.ts`), enforces hermeticity in `eslint.config.js` (`no-restricted-imports` banning `node:fs`/`fs` in `*.test.ts`), isolates structural-only live-corpus compatibility checks into `tests/js/corpus-smoke.contract.ts` (`npm run test:contract`), adds a change-aware check runner (`scripts/run_affected_checks.py`), and updates the web-dev, web-review, and pipeline skills so routine data fixes validate via `scripts/validate_data.py` without running the TS unit suite. Also fixes an existing ESLint `@typescript-eslint/no-unnecessary-condition` error in `web/src/components/reader/BacklinksFooter.tsx`.

## Details

### 1. Root Cause & Coupling Audit

Previously, 6 of 16 TS unit test files under `tests/js/` imported `node:fs` to read live corpus files:

- `tests/js/citation-highlight.test.ts` scanned every shard in `data/maamarim/**/*.json` (~566 ms out of ~806 ms total runtime) and asserted hardcoded coverage floors (`totalCitations > 2000`, `primaryQuoted >= 1700`, `extraQuoted >= 200`, `diyukHighlighted >= 90`), duplicating checks already enforced by `scripts/validate_data.py`.
- `tests/js/graph-query.test.ts` read live `data/maamarim/vayeshev/vayeshev-5671-01.json` and asserted an exact count (`bpReal.kushyaTethers.length === 2`).
- `tests/js/apparatus-v2.test.ts` read live `data/indexes/graph.json` and asserted `sfasEmesRoots.length > 0` plus Tier-6 classification.
- `tests/js/cross-year-matrix.test.ts`, `tests/js/makor-segments.test.ts`, and `tests/js/reading-lens.test.ts` read live `data/maamarim/vayeshev/vayeshev-5671-01.json` (with `makor-segments.test.ts` only exercising `segments[0]`, a `year_header` with no inline layers).

Any legitimate data fix (pruning a duplicate citation, editing a *kushya*, updating `quote_spans`, or restructuring a shard) risked breaking pure TS unit tests or encouraging unnecessary full-suite runs on data-only edits.

### 2. Implemented Safeguards

1. **Shared Hermetic Fixtures (`tests/js/fixtures/sampleMaamar.ts`)**: Provides strictly typed `SAMPLE_MAAMAR` and `SAMPLE_GRAPH` fixtures matching `web/src/types/corpus.ts` (including `year_header`, `rashei_tevos`, `glosses_he`, `punct_edits`, `citations` with `quote_spans` and `diyuk_span`, `extra_anchors`, `kushyos`/`resolves_kushya_ids`, `parallels`, `self_refs`, and `Sefat Emet` / `Maharal` lineage triads).
2. **Hermetic Unit Suite (`tests/js/*.test.ts`)**: Refactored all 6 test files off `node:fs` onto `SAMPLE_MAAMAR` / `SAMPLE_GRAPH` and synthetic edge-case excerpts. `makor-segments.test.ts` now tests an annotated body segment (`segments[1]`) rather than `segments[0]`.
3. **ESLint Enforcement (`eslint.config.js`)**: Added `shem-mishmuel/hermetic-ts-unit-tests` scoped to `tests/js/**/*.test.ts`, banning `node:fs`, `fs`, `node:fs/promises`, and `fs/promises` imports so future unit tests cannot silently re-couple to live `data/`.
4. **Opt-In Structural Contract Suite (`tests/js/corpus-smoke.contract.ts`, `npm run test:contract`)**: Separated live cross-language compatibility checks from `npm run test:unit` (`*.contract.ts` vs `*.test.ts`). Asserts strictly structural invariants (lossless highlight run partitioning across every shard, zero empty runs, Sfas Emes lineage triad roots resolve to Tier 6, bounded `[0, 1]` heats, valid blueprint edge endpoints, clean parse/render over the first shard) with zero hardcoded counts or coverage floors.
5. **Change-Aware Check Selector (`scripts/run_affected_checks.py`)**: Inspects changed paths (via `git --no-pager diff` or `--files`) and selects only the relevant checks:
   - `data/` or `local_db/*.json(l)` only -> `uv run python scripts/validate_data.py` (skips `npm run test:unit` and `npm run test:contract`).
   - `schema/` -> `validate_data.py`, `npm run typecheck`, and `npm run test:contract`.
   - `web/src/lib/`, `web/src/reader/makorSegments.ts`, `web/src/types/corpus.ts`, or `web/citation-highlight.js` -> `npm run check`, `npm run build`, and `npm run test:contract`.
   - `scripts/` / `tests/python/` -> Ruff format/lint, `ty check`, `pytest -n auto`, and `unittest` (standard & `-O`).
   - `docs/` / `.agents/` -> `uv run python scripts/verify_docs.py`.
6. **CI Integration, Skills & Lint Fix**: Added `npm run test:contract` to the `web-checks` job in [.github/workflows/ci.yml](../../.github/workflows/ci.yml) right after `npm run test:unit`. Updated [shem-mishmuel-web-dev](../../.agents/skills/shem-mishmuel-web-dev/SKILL.md), [shem-mishmuel-web-review](../../.agents/skills/shem-mishmuel-web-review/SKILL.md), [shem-mishmuel-python-dev](../../.agents/skills/shem-mishmuel-python-dev/SKILL.md), [shem-mishmuel-python-review](../../.agents/skills/shem-mishmuel-python-review/SKILL.md), and [shem-mishmuel-pipeline](../../.agents/skills/shem-mishmuel-pipeline/SKILL.md) to keep `tests/js/fixtures/sampleMaamar.ts` (using `spanOf()`) and `tests/js/corpus-smoke.contract.ts` updated whenever `schema/`, `web/src/types/corpus.ts`, or corpus features evolve. Fixed `te.header_he ?? it.maamarId` -> `te.header_he || it.maamarId` in [BacklinksFooter.tsx](../../web/src/components/reader/BacklinksFooter.tsx#L47) (`TocEntry.header_he` is non-nullish `string`).

### 3. Verification

- Offline tests in [tests/python/test_run_affected_checks.py](../../tests/python/test_run_affected_checks.py) verify change classification and zero-side-effect `--dry-run` behavior.
- Verified with `npm run check`, `npm run test:contract`, `npm run build`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check`, `uv run pytest -n auto`, `uv run python -m unittest discover -s tests/python` (standard and `-O`), `uv run python scripts/validate_data.py`, and `uv run python scripts/verify_docs.py`.
