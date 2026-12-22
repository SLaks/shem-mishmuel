# 83 — Adaptive Pattern Registry, Canary Gate Hardening, RT Plausibility & Pipeline SSOT

## Summary

Following a multi-subagent audit of `SLaks/shem-mishmuel` (`dev`) and cross-checks against prior review threads, this update consolidates duplicated paths and Hebrew token lists onto a single adaptive-learning-backed source of truth, closes Canary decoy and missing-verdict bypasses, purges offset-shifted *Rashei Tevos* and mirror-duplicated learning-store poisoning, and preserves Phase 2 / external / allusion fields across incremental re-compiles.

Key measured outcomes:

- **CI parity restored (`0f163c3`)**: fixed `ruff format` in `scripts/smlib/obligation_ledger.py` and removed the hard `uv` requirement from `tests/js/corpus-smoke.contract.ts`.
- **Adaptive pattern SSOT**: added `scripts/smlib/paths.py`, `scripts/smlib/adaptive_patterns_seed.json` (11 seed groups, including `classical_rt_idioms`), and `scripts/smlib/adaptive_patterns.py` backed by `AdaptiveLearningStore` pipeline `pattern_registry` (with Pydantic contracts in `scripts/smlib/schemas.py`).
- **Anti-poisoning cleanup (`local_db/` data commit)**:
  - `local_db/rashei_tevos_contextual_overrides.json`: `1,114 -> 923` (`191` offset-shifted entries removed: `104` in `vayechi`, `87` in `vaeschanan`, `0` false removals across the four clean sections).
  - `local_db/pipeline_learning.json`: `4,471,322 B -> 2,686,162 B` (`-39.9%` via compact JSON and targeted pruning while preserving two-sided counter-evidence): `1` excess-tav/unclosed-paren `external_sources` entry removed (`5` valid single-source entries demoted to `observing`), `314` implausible RT priors removed, `2` malformed nikud unigram canonicals (`דרכנו=>דְּרְכֵּנוּ`, `וכחות=>וְכֹּחוֹת`), and `41` legacy dual-mirror duplicates (`compact_store()`: `0` extra pruned, `5` demoted, `1` trimmed example).
- **Canary & missing-verdict hardening**: opaque SHA-256 Phase 2 Canary IDs, giveaway-ID and zero-decoy rejection in `verify_stage_outputs.py` (printing diagnostic reasons when returning exit code `3`), immutable `shard_map` staging in `enrich_phase2_apparatus.py`, and missing-verdict `GateError` enforcement in `citation_expounder_pipeline.py:merge_s1`.
- **Regression coverage**: added `tests/python/test_review_hardening_and_adaptive_patterns.py` (`14` tests, `26` subtests) and registered `expand_parallel_corpus.py`, `build_external_cocitations.py`, `semantic_embeddings.py`, and `verify_and_resolve_extractions.py` in `scripts/smlib/pipeline_manifest.py`.

## Details

### 1. Adaptive Pattern Registry & Path SSOT

Ten Class-B word/cue lists that previously lived as hardcoded literals across `scripts/repair_rashei_tevos.py`, `scripts/validate_data.py`, `scripts/citation_highlighter.py`, `scripts/authority_cue_scanner.py`, `scripts/detect_typos.py`, and `scripts/temporal_selfref_resolver.py` now load through `smlib.adaptive_patterns`:

- `corrupt_rt_prefixes`
- `citation_highlight_stop_words`
- `citation_highlight_drop_abbr`
- `citation_highlight_trailing_dangling`
- `citation_highlight_leading_meta`
- `diyuk_single_skip`
- `diyuk_trailing_meta`
- `authority_framing_cues_he`
- `typo_citation_cue_stopwords`
- `beit_abba_stop_stems`
- `classical_rt_idioms`

Seed entries live in `scripts/smlib/adaptive_patterns_seed.json`, validated by frozen Pydantic models `AdaptivePatternSeedEntry` and `AdaptivePatternSeedRegistry` in `scripts/smlib/schemas.py`. Runtime additions and suppressions flow strictly through `AdaptiveLearningStore` pipeline `pattern_registry` (`learned_pattern_additions`, `suppressed_pattern_tokens`), preserving hysteresis thresholds before altering effective regexes. Empty effective token lists compile to non-matching patterns rather than empty alternations.

`scripts/smlib/paths.py` centralizes canonical repo, `data/`, `local_db/`, SQLite, registry, and seed paths. Both `paths` and `adaptive_patterns` are exported from `scripts/smlib/__init__.py` and documented in `.agents/skills/shem-mishmuel-python-dev/references/smlib-api.md`.

In `scripts/smlib/collective_motifs.py`, `compile_vague_cue_pattern()` now filters all four seed groups (`_ATTRIBUTION_VERBS_PREFIX_FREE`, `_COLLECTIVE_NOUNS_PREFIX_FREE`, `_STANDALONE_COLLECTIVE_PREFIX_FREE`, `_EXTERNAL_BMAK_WORKS_PREFIX_FREE`) against `suppressed_collective_cues` and guards empty branch lists.

### 2. Adaptive Learning Anti-Poisoning & Compact Storage

In `scripts/smlib/adaptive_learning.py`:

- **Gematria-verified RT plausibility (`is_plausible_rt_expansion`)**: folds final letters against numeral values (reusing `smlib.hebrew_norm.parse_hebrew_gematria` and `is_valid_proclitic_prefix`), requires exact numeric agreement on pure numeral expansions (accepting `כ"ה -> עשרים וחמשה`, `נ"ב -> חמשים ושנים`, `ופ"ו -> ושמונים ושישה`, `שמ"ב -> שארבעים ושנים`, while rejecting `כמ"ש -> אחת עשרה`), strips leading `"שם "` honorifics, accepts explicit print-typo annotations (`(abbr)` or `דפוס: abbr`), strips parenthetical notes when matching acronym consonants, permits single leading proclitic stripping only for 3+ letter acronyms (never collapsing 2-letter acronyms to 1 letter), and restricts consecutive-letter deduplication to 5+ letter honorifics (`זלללה"ה`). Fixed `a_raw.lstrip(a_raw[0])` to `a_raw[1:]` so `ששס"ה` strips only one leading `ש`.
- **Single-polarity writes**: `record_zone_feedback()`, `record_span_alignment_feedback()`, and `scripts/merge_vague_citations.py` no longer mirror fresh observations into the opposite bucket; counter-evidence is recorded in the opposite bucket only when the key already exists there.
- **External resolution hygiene**: tightened `external_sources.learned_external_resolutions` to `min_count=2, min_distinct_sources=2, min_rate=0.95`, and rejected unbalanced delimiters (`(`, `[`) and excess-tav gematria strings (`_EXCESS_TAV_GEMATRIA_RE`).
- **Compaction protection fix**: `compact_store()` now checks `k not in prot_keys` on both zero-signal pruning and singleton observing pruning, preventing protected keys from being discarded.
- **Performance & determinism**: `load()` uses `fast_loads`, `save()` / `locked_update()` emit compact JSON (`indent=None`), and `repair_rashei_tevos.py`, `external_source_resolver.py`, and `apply_external_source_fixes.py` replace `:{len(...)}` `run_id` suffixes with deterministic SHA-1 content hashes. `pipeline_learning_cli.py` adds `--compact`, `--check-red-flags`, and `--sync-rt-overrides`.

Live corpus scan noted that `vaeschanan` and `vayechi` shards still retain shifted RT expansions from their original batch run (and `הדבקים` carries two valid distinct Hebrew vocalizations: `הַדְּבָקִים` vs `הַדְּבֵקִים`); those two sections should be re-disambiguated via `repair_rashei_tevos.py --prepare-batches` / `--apply`.

### 3. Canary Gates, Data Preservation & Reliability

- `scripts/enrich_phase2_apparatus.py`: generates opaque SHA-256 `blind_id` values (no `"canary"` or `"decoy"` substrings) after computing `cand_ref` and `real_base_ref`, and stages mutations in `work_map` without mutating the caller's read-only `Mapping` `shard_map`.
- `.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py`: `_check_generic_blind_stage()` preserves dict keys as `bid`, rejects giveaway IDs, fails non-empty stages with zero decoys, checks `is_canary_false_accept` properties added to the four Phase 2 verdict schemas, passes `total_items=len(entry_pairs)`, and prints diagnostic errors when returning exit code `3` without a red-flag pause file.
- `scripts/citation_expounder_pipeline.py`: `merge_s1()` now calls `gate(not missing_s1, ...)` instead of skipping missing verdicts.
- `.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py`: preserves `cit-allusion-*`, `*-extNN`, `*-ftsNN` and 13 Phase 2 / chain / license / attribution fields on re-compile, merges preserved Step 6A parallels by `(seg_index, sefaria_ref)`, computes genuine pathway `coherence_score`, and runs nikud/typo overlays before `citation_highlighter.annotate_shard_citations()`.
- `scripts/smlib/corpus_commit.py`, `scripts/refresh_corpus_audit_fixes.py`, `scripts/repair_citation_labels.py`, `scripts/repair_editorial_punct.py`: fallback dedup key when `ref_id` is empty, automatic `annotate_mashal_nimshal_facets`, second post-stage0 index rebuild in `refresh_corpus_audit_fixes.py`, unified commit path in `repair_citation_labels.py`, repaired post-merge ordering and loud `.degraded` learning-store failure in `repair_editorial_punct.py`.
- `scripts/build_external_cocitations.py`: removed dead `_GEM_*` / `_WORK_CLEAN_RE` and raised `max_val` from `400` to `1500`.
- `scripts/ocr_scan_witness.py`: clear `ImportError` guards for `defusedxml`/`beautifulsoup4` and `html.parser` fallback when `lxml` is unavailable.
- Unsorted glob fixes in `scripts/ingest_user_report.py`, `scripts/select_and_prepare_vague_blind.py`, and `scripts/fetch_tanach_and_refs.py`; debug log on ignored `max_retries` in `scripts/smlib/net.py`; dropped redundant `unittest discover` in `scripts/run_affected_checks.py` and added seed-registry/motif-registry triggers.
- `scripts/smlib/pipeline_manifest.py`: registered `expand_parallel_corpus`, `build_external_cocitations`, `semantic_embeddings`, and `verify_and_resolve_extractions` (all already documented in `.agents/skills/shem-mishmuel-pipeline/SKILL.md`).

### 4. Verification

Verified locally with:

- `uv run ruff format --check`
- `uv run ruff check`
- `uv run ty check --python-platform linux` and `win32`
- `uv run python scripts/verify_docs.py`
- `uv run pytest -q tests/python/test_watchdog_and_codebase_guards.py`
- `uv run pytest -v tests/python/test_review_hardening_and_adaptive_patterns.py`
