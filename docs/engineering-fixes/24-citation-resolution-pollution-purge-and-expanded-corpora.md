# 24 — Citation Resolution: SQLite Pollution Purge, Title-Guard Migration, Hebrew Reverse Mapping & Expanded Open Corpora

## Summary

A full audit of `268` unresolved citations in [unresolved_sources.json](../../data/unresolved_sources.json) and cached entries under `local_db/sefaria_raw/cited_refs/` showed why authentic sources were failing to resolve even when their primary texts already existed locally or in public-domain libraries:

1. **Unmigrated Title Guard & Whole-Book/Cross-Work Pollution**: [fetch_tanach_and_refs.py](../../scripts/fetch_tanach_and_refs.py) had not yet been migrated to `smlib.sefaria_client.verify_title_match()` (`04` legacy local guard missed commentary-to-base fallbacks, Siddur-to-tractate fallbacks, comma-subsection topic mismatches, non-Intro `Zohar [1-3]:*` falling back to `Zohar, Introduction`, and oversized unsplit volume dumps over `120,000` chars). Moreover, `purge_polluted_zohar_rows()` was only called during network fetches—not inside `index_cached_cited_refs()`—and forgot `segments_fts` and `seg_he_refs`.
2. **Unmapped Hebrew `requested_refs` & Title Blindness**: Post-rescan `cit-cue-*` entries carried bare Hebrew `requested_refs` (e.g. `ויקרא רבה ל״ד:ח׳`, `תלמוד בבלי, עבודה זרה כ"ח ע"ב`) that Sefaria's English index could not look up without reverse gematria/tractate/commentator translation, and `LocalMultiProviderMatcher` passed `sref.split(",")[0]` instead of SQLite's `book_he` to `is_work_consistent()`.
3. **Wikisource Poetry Stripping, Otzaria Filtering & Missing Open Libraries**: `clean_wikitext()` stripped MediaWiki `{{שיר}}`/`{{פיוט}}` templates (emitted empty stubs for piyyutim), Otzaria skips blocked legitimate public-domain liturgical works in `Ben-YehudaToOtzaria/` and quote-heavy titles (`חידושי הר"ן`), and additional open Jewish digital libraries (`chabadlibrary`, `daat`, `benyehuda`, `opensiddur`, `tashma`) were not yet registered in schemas, license attribution, or fetchers.

This note hardens `verify_title_match()`, migrates [fetch_tanach_and_refs.py](../../scripts/fetch_tanach_and_refs.py) onto shared `smlib` title guards and `-O`-safe gates, generalizes SQLite/cache purging across all polluted rows and FTS/embedding tables, adds Hebrew-to-Sefaria reverse ref translation, fixes Wikisource poetry and subpage fetching, improves Otzaria/SQLite matching, registers five open-corpus providers across schemas and UI, and aligns unavailability taxonomy.

---

## Details

### 1. Hardened `verify_title_match()` & Generalized Pollution Purge

- **`smlib.sefaria_client.verify_title_match()`** ([sefaria_client.py](../../scripts/smlib/sefaria_client.py)):
  - Expanded `_FAMILY_REPLACEMENTS` with transliteration pairs encountered in Sefaria index titles (`derekh`/`derech`, `chayyim`/`chaim`, `eikhah`/`eichah`, `passover`/`pesach`, `derishah`/`drisha`, `milchamot`/`milchemet`, `penei`/`pnei`, `chokhmah`/`chochmah`, `chanukah`/`chanuka`, `lecha`/`lekha`).
  - Added Zohar non-Intro/bare-volume guards rejecting `Zohar, Introduction` or bare `"Zohar"` when a specific volume+daf or non-Intro Parsha ref is requested.
  - Added liturgy containment rules so Siddur/Machzor/piyyut subpieces (`Ma'oz Tzur`, `Al HaNissim`, `Tachanun`, `Lekha Dodi`, `Modim`/`Thanksgiving`) match across Siddur editions while strictly rejecting fallbacks to Talmud/Mishnah tractates (`Shabbat`, `Berakhot`, `Pesachim`).
  - Added Tanach (`_canon_tanach_family`) and bare Shulchan Aruch section matching (`_SA_SECTIONS`), plus a comma-subsection topic check preventing distinct Parsha/holiday fallbacks (`Sha'ar HaKavanot, Sermons on Chanukah` vs. `Sermons on Tzitzit`).
- **Pollution Purge & Whole-Book Blob Guard** ([fetch_tanach_and_refs.py](../../scripts/fetch_tanach_and_refs.py)):
  - Delegated `verify_fetched_ref_matches_requested()` directly to `smlib.sefaria_client.verify_title_match()` and added a whole-book fallback check rejecting unsplit blobs over `120,000` characters when a numbered locator was requested and `returned_ref` carries no digits.
  - Generalized `purge_polluted_zohar_rows()` -> `purge_polluted_sefaria_rows()` (retaining alias `purge_polluted_zohar_rows`), cleaning `segments`, `segments_fts`, `seg_he_refs`, `cocitations`, `external_cocitations`, `passage_embeddings`, `passage_embeddings_chunks`, and invalid `CITED_REFS_DIR/*.json` files—and wired it into both `fetch_refs_list()` and `index_cached_cited_refs()`.
  - Added `ZOHAR_DAF_RANGES` + `zohar_daf_to_parsha_refs()` (mapping Vilna/Mantua folio pagination directly to Sefaria `Zohar, <Parsha>` sections in `ref_aliases()`) and replaced raw `fts_dups == 0` assertions with `-O`-safe `smlib.blind.gate()`.

### 2. Hebrew Reverse Ref Translation, Wikisource Poetry & Matcher Accuracy

- **Deterministic Hebrew-to-Sefaria Translation** ([external_source_resolver.py](../../scripts/external_source_resolver.py)):
  - Added `parse_hebrew_gematria()` and `hebrew_display_to_sefaria_refs()` inverting `hebrew_ref_data.BAVLI_TRACTATES_HE` / `TANACH_BOOKS_HE` / `SHARED_TITLES_HE` alongside Midrash Rabbah, Rambam Hilchot, Maharal treatises, Zohar volume+daf, and verified cross-title Sefaria mappings (`פירוש הרמ"ז על הזוהר` -> `Mikdash Melekh, RaMaZ Commentary on Zohar`, pseudo-Ramban Song of Songs -> `Ezra ben Solomon on Song of Songs`, `מאמר קדמונים` -> `Mivchar HaPeninim`, `תפארת שלמה` -> `Tiferet Shlomo`, `חידושי הרי"ם` -> `Chiddushei HaRim on Torah`, `חובות הלבבות` Gate 2 ch. 5, and `Hasagot HaRamban ... Shorashim`).
  - Wired translated ASCII candidates into both `run_fetch_only()` (preventing raw Hebrew strings from hitting Sefaria `/api/texts/`) and `LocalMultiProviderMatcher.resolve()`.
- **Wikisource, Otzaria & Matcher Improvements**:
  - Upgraded `clean_wikitext()` to preserve `<poem>`, `<br>`, and poetic/quote templates (`{{שיר}}`, `{{פיוט}}`, `{{שורה}}`, `{{בית}}`, etc.), tagged re-fetched caches with `"clean_v": 2` to refresh legacy short stubs automatically, and added `_fetch_wikisource_subpages()` / `_fetch_wikisource_pages_batch()` for multi-page works (`יוסיפון`, `ספר לקוטי תורה (האר"י)`).
  - Updated `_title_matches_work()` to strip Hebrew gershayim/parentheses, replaced the blanket `Ben-YehudaToOtzaria/` exclusion with an explicit liturgical/historical allowlist (`BEN_YEHUDA_OTZARIA_ALLOWLIST`), expanded `OTZARIA_EXPLICIT_TARGETS`, and raised the download cap from `50` to `120`.
  - Stored `book_he` in `self.sef_by_ref` and `self.sef_by_book`, tightened `is_work_consistent()` against bare `"ran"` substring collisions and Chabad *Likkutei Torah* false matches when Arizal *Likkutei Torah* is cited, added trailing-abbreviation stripping (`וכו'`, `וגו'`, `עכ"ל`), added scoped `surrounding_context_he` verification strictly gated to explicit-locus short anchors in Step 2, and forwarded `run_dir` to `recover_legacy_citation_context(run_dir)` inside `run_apply()`.

### 3. Expanded Open Corpora, License Attribution & Unavailability Taxonomy

- Registered five additional open-corpus providers (`chabadlibrary`, `daat`, `benyehuda`, `opensiddur`, `tashma`) across [maamar.schema.json](../../schema/maamar.schema.json), [source-index.schema.json](../../schema/source-index.schema.json), [hebrew_ref_data.py](../../scripts/hebrew_ref_data.py), [apply_external_source_fixes.py](../../scripts/apply_external_source_fixes.py), [build_external_cocitations.py](../../scripts/build_external_cocitations.py), [parallel_retriever.py](../../scripts/parallel_retriever.py), [source_license_resolver.py](../../scripts/source_license_resolver.py), and [web/app.js](../../web/app.js).
- Corrected Otzaria upstream attribution in [source_license_resolver.py](../../scripts/source_license_resolver.py) so `wikiJewishBooksToOtzaria/` attributes to JewishBooks while handling `wikisourceToOtzaria/`, `Ben-YehudaToOtzaria/`, and `ToratEmetToOtzaria/`.
- Added targeted, CAPTCHA-respecting fetchers and SQLite indexers in [external_source_resolver.py](../../scripts/external_source_resolver.py) for Project Ben-Yehuda (`public_domain_dump`), Open Siddur, Daat, and ChabadLibrary, plus cache-refresh replacement in `index_external_caches_into_sqlite()`.
- Updated [unresolved_sources_store.py](../../scripts/unresolved_sources_store.py) so halachic *Avnei Nezer* volumes and other corpus-present works with unaligned loci classify as `locus_not_matched_in_available_text` rather than `not_in_sefaria_or_open_corpora`, generic locus-less labels classify as `general_unspecified_reference`, and `display_ref_en` never emits raw Hebrew strings.
- Added offline regression suite [test_external_source_fixes.py](../../tests/python/test_external_source_fixes.py) and ran `python -m unittest discover -s tests/python`, `python -O -m unittest discover -s tests/python`, `python scripts/verify_docs.py`, `validate_data.py`, and `verify_stage_outputs.py --stage post-merge`.
