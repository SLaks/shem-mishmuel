# 70 — Phase 3: Curated Biurei Musagim, Sochatchov–WWI Era & Dynastic Lineage, Quiet Chazarah & Study Table

## Summary

Phase 3 delivers the curated scholarship and active-study studio layer atop the zero-backend static Vite + React 19 architecture with zero new runtime npm dependencies:

1. **Curated *Biurei Musagim* (Concept Primers)**: Strict Pydantic v2 schema ([biurei-musagim.schema.json](../../schema/biurei-musagim.schema.json)) and deterministic builder ([phase3_indexes.py](../../scripts/smlib/phase3_indexes.py)) generating [data/indexes/biurei_musagim.json](../../data/indexes/biurei_musagim.json) (`39` primers across Kabbalah, Chassidus, Lomdus, Avodah, and Machshavah, matching `1,833` real corpus occurrences via `smlib.hebrew_norm.matches_with_proclitics` and verifying root sources against `local_db/sefaria.sqlite`). Integrated directly into [WordLookupPopover.tsx](../../web/src/components/reader/WordLookupPopover.tsx) (auto-selecting the **ביאור מושג / Concept Primer** tab on match before Corpus Concordance and live Sefaria `api/words/` fallback) and into [BiureiMusagimSection.tsx](../../web/src/components/views/BiureiMusagimSection.tsx) on `/topics/concepts`.
2. **Sochatchov–WWI Era Context Cards (`5670–5686`), Who-is-Who Dynastic Lineage Map & Strictly Pre-1932 Oral Traditions**: Strict schema ([era-and-lineage.schema.json](../../schema/era-and-lineage.schema.json)) enforcing `copyright_cutoff_year = 1932` and `reliability = "oral_tradition"` (with `printed_year_ce <= 1932` validated by Pydantic v2). Upgrades the passive era chip in [SeferReader.tsx](../../web/src/components/reader/SeferReader.tsx) into an interactive [EraContextPopover.tsx](../../web/src/components/reader/EraContextPopover.tsx) showing exact yearly milestones, historical setting, intellectual shifts, and sourced Kotzk/Sochatchov oral-tradition slips, and adds the zero-dependency RTL CSS-Grid [DynasticLineageMap.tsx](../../web/src/components/views/DynasticLineageMap.tsx) on `/topics/lineage` with live frontend Sefaria Topics API bio fallback (`defaultSefariaLookupClient.lookupTopic`).
3. **Quiet Pre-Shabbos Spaced *Chazarah* & Study Table (`שולחן לימוד`)**: Pure TS Leitner engine (`1d -> 7d -> 30d -> 354d`, zero XP/streaks) and RTL Study Table linearizer + Markdown / Sefaria Source Sheet JSON exporters ([chazarahAndTable.ts](../../web/src/lib/chazarahAndTable.ts)), persisted locally in [study-store.js](../../web/study-store.js), auto-seeded whenever a learner marks a maamar Learned in [App.tsx](../../web/src/App.tsx), and surfaced inside [StudyHubModal.tsx](../../web/src/components/modals/StudyHubModal.tsx).

## Details

### Python Contracts, Deterministic Index Builders & 1932 Cutoff Enforcement

- **Frozen Pydantic v2 Schemas (`scripts/smlib/schemas.py`)**: Added `BiurMusagEntry`, `MusagRootSource`, `MusagCorpusOccurrence`, `BiureiMusagimDocument`, `EraContextCard`, `YearMilestone`, `DynastyMasterNode`, `OralTraditionNote` (`printed_year_ce: StrictInt = Field(le=1932)`, `reliability: Literal["oral_tradition"] = "oral_tradition"`), and `EraAndLineageDocument` (`copyright_cutoff_year: Literal[1932] = 1932`), all inheriting `_StrictSchemaModel` (`extra="forbid"`).
- **Atomic Corpus Commit & Validation**: Wired `build_biurei_musagim_index()` and `build_era_and_lineage_index()` directly into `rebuild_and_commit_corpus_indexes()` ([corpus_commit.py](../../scripts/smlib/corpus_commit.py)) and added full JSON Schema + Pydantic + cross-file referential integrity checks in [validate_data.py](../../scripts/validate_data.py) (`18` schemas validated).
- **Curated Seeds**: Stored prefix-free canonical primer stems in [local_db/biurei_musagim_curated.json](../../local_db/biurei_musagim_curated.json) and pre-1932 biographical/historical data in [local_db/era_and_lineage_curated.json](../../local_db/era_and_lineage_curated.json) (avoiding raw Wikipedia prose scraping and CC BY-SA copyleft issues).

### Frontend Engines, Components & BiDi/RTL Hygiene

- **TanStack Query Lazy Loading**: Added `biureiMusagimQueryOptions` and `eraAndLineageQueryOptions` in [queries.ts](../../web/src/data/queries.ts) calling raw `loadData<T>(path)` directly (zero self-deadlocks), loaded only when `WordLookupPopover`, `EraContextPopover`, `BiureiMusagimSection`, or `DynasticLineageMap` is active.
- **Logical CSS & Accessibility**: All new Phase 3 styles in [web/styles.css](../../web/styles.css) use flow-relative logical properties (`border-inline-start`, `margin-inline-start`, `padding-inline-start`, `text-align: start`) with zero descendant `[dir="rtl"]` selectors, `Escape` dismissal on `#era-context-card`, and responsive `< 900px` single-column fallback for `.study-table-board`.

### Automated Verification

- **Python**: [tests/python/test_phase3_indexes.py](../../tests/python/test_phase3_indexes.py) (proclitic matching, SQLite root-source verification, live era/master counts, strict 1932 cutoff rejection, JSON Schema conformance), `ruff`, `ty`, `pytest`, `python -O -m unittest`, `validate_data.py`, and `verify_docs.py`.
- **Frontend**: [tests/js/phase3-engines.test.ts](../../tests/js/phase3-engines.test.ts) (`node --test` hermetic tests) and [tests/ui/phase3-enhancements.spec.js](../../tests/ui/phase3-enhancements.spec.js) (live-UI Playwright E2E).
