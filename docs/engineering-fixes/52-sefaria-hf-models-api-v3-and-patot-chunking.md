# 52 — Sefaria HuggingFace Models (`BeRTevot`, `berel-linker-ner`, `BERURIA`), API v3/Linker v3 Client, and `Patot` Chunking Integration

## Summary

Integrates Sefaria's open-source HuggingFace NLP models and GitHub tooling patterns directly into the *Shem MiShmuel* pipeline while preserving strict offline testability, lazy ML imports, and `-O`-safe verification gates: adds [`scripts/sefaria_nlp.py`](../../scripts/sefaria_nlp.py) (`BeRTevotRanker` + `SefariaLinkerNER` with *maqaf*-safe offsets and `he_subref_ner` parsing), wires `Sefaria/BeRTevot` ranking and proclitic-safe unknown-acronym suggestions into [`rashei_tevos_resolver.py`](../../scripts/rashei_tevos_resolver.py) and [`repair_rashei_tevos.py`](../../scripts/repair_rashei_tevos.py), adds Layer D `berel-linker-ner` citation/person obligations in [`obligation_ledger.py`](../../scripts/smlib/obligation_ledger.py), [`authority_cue_scanner.py`](../../scripts/authority_cue_scanner.py), and [`citation_zone_matcher.py`](../../scripts/citation_zone_matcher.py), upgrades [`detect_typos.py`](../../scripts/detect_typos.py) Strategy G from Modern Hebrew `dictabert` to `Sefaria/BERURIA` with equal-length multi-subtoken PLL scoring, extends [`smlib.sefaria_client`](../../scripts/smlib/sefaria_client.py) with `/api/v3/texts/`, `/api/name/`, and async `/api/find-refs` support, adopts `Patot`-inspired Rabbinic discourse-boundary chunking and `dicta-il/neodictabert-bilingual-embed` in [`semantic_embeddings.py`](../../scripts/semantic_embeddings.py), and records upstream improvement proposals in [`docs/reports/sefaria-improvement-opportunities.md`](../reports/sefaria-improvement-opportunities.md).

## Details

### 1. Unified Lazy Local CPU Wrapper (`scripts/sefaria_nlp.py`)
- **`BeRTevotRanker` (`Sefaria/BeRTevot`)**: Encodes contextualized abbreviation spans and candidate expansions via lazy-loaded `AutoTokenizer`/`AutoModel` (`local_files_only=True`), ranks polysemous `allowed_options`, and provides `suggest_unknown_acronym()` with proclitic stripping against `index/lexicon.json` while blocking corrupt double-`ה` attachments (`pf.endswith("ה") and exp.startswith("ה")`).
- **`SefariaLinkerNER` (`Sefaria/berel-linker-ner` + `Sefaria/he_subref_ner`)**: Splits whitespace and *maqaf* (`U+05BE`) tokens with exact `source_raw` character offsets, normalizes both English (`B-Cit`, `I-Cit`, `B-Per`) and Hebrew (`B-מקור`, `I-מקור`, `B-בן-אדם`) BIO `id2label` schemas, trims unbalanced outer punctuation while keeping balanced folio parentheses `(כ"ג:)`, and extracts `(work_he, locator_he, subref_parts)` via `he_subref_ner` (with `strip_trailing_locator()` fallback).
- **Wiring**:
  - `rashei_tevos_resolver.extract_rashei_tevos(..., poly_ranker=...)` supports neural disambiguation without altering default deterministic behavior; `repair_rashei_tevos.py` adds `--use-bertevot`, `--download-bertevot`, and `--eval-bertevot` (benchmarking against `local_db/rashei_tevos_contextual_overrides.json`).
  - `smlib.obligation_ledger.extract_segment_obligations(..., ner_spans=...)` adds Layer D (`linker_ner_cit`, `linker_ner_per`) deduplicated against Layer A/B spans and year tokens; `authority_cue_scanner.py` adds `--use-linker-ner` / `--download-linker-ner` caching `<run_dir>/linker_ner_spans.json`; `citation_zone_matcher.partition_citation_zones(..., ner_spans=...)` anchors undetected citation zones.

### 2. `Sefaria/BERURIA` Masked-LM Upgrade (`scripts/detect_typos.py`)
- Updates `TypoDetectionConfig.mlm_model_id` default to `"Sefaria/BERURIA"` (`mlm_max_length = 1024`, `mlm_max_subtokens = 4`) and adds `--download-mlm`.
- Adds `_encode_word_subtokens()` (checking `_resolve_vocab_id()` first for mock/single-token compatibility, then `tokenizer.encode(..., add_special_tokens=False)`) and upgrades `score_mlm_logodds_for_segment()` to score equal-length `K`-mask (`1 <= K <= 4`) spans across 1-edit OCR neighbors.

### 3. `SefariaClient` API v3, `/api/name/`, and Linker v3 `/api/find-refs` (`scripts/smlib/sefaria_client.py`)
- Adds `TextPayload.from_v3()`, opt-in `api_version="v3"` (`/api/v3/texts/{ref}?version=hebrew&return_format=text_only` cached under `v3_` stems, preserving `v1` as default), `NameCompletion` / `resolve_name()`, and `LinkedRefSpan` / `find_refs()` (`POST /api/find-refs` + `202 Accepted` `/api/async/{task_id}` polling).
- All endpoints enforce `verify_title_match()` where applicable and never negative-cache transient failures or polling timeouts.

### 4. `Patot`-Inspired Rabbinic Chunking & `neodictabert-bilingual-embed` (`scripts/semantic_embeddings.py`)
- Upgrades `split_sliding_word_chunks()` with `Patot` Pass-2 boundary snapping: tracks parenthesis depth so chunks never split inside `(שבת כ"ג:)`, snaps to sentence punctuation or Rabbinic rhetorical transitions (`והנה`, `ויש להבין`, `ונראה לפרש`, `ובזה יובן`, `אמנם`), updates `ein-mishpat-ai-1.7b` `chunk_stride` from `320` to `240` (`80`-word overlap), guards `_group_section_bounded_passages()` against crossing `<b>...</b>` fresh-discourse headers, and adds `neodictabert-bilingual-embed` (`768d`, `max_seq_length=1024`) to `MODEL_PROFILES`.

### 5. Verification
- Offline tests added in [`tests/python/test_sefaria_integrations.py`](../../tests/python/test_sefaria_integrations.py) and `--self-test` added to [`tests/python/test_selftests_bridge.py`](../../tests/python/test_selftests_bridge.py).
- Upstream recommendations report published in [`docs/reports/sefaria-improvement-opportunities.md`](../reports/sefaria-improvement-opportunities.md).
