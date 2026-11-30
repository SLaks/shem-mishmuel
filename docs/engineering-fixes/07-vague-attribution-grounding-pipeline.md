# 07 — Vague-Attribution Grounding Pipeline (`בספרים`, `חכמי האמת`, `האריז"ל`)

- **Category**: Citation Extraction, Vague Attribution & Stateless Blind Verification
- **Key Files**: [extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py), [fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py), [select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py), [merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py)
- **Primary Commits**: `237302e`, `c52ce6a`, `92fcd94`

---

## Summary

Rabbinic discourses routinely cite Kabbalistic, Chassidic, or Rishonim sources using unspecific formulas like `בדברי חכמי האמת`, `כידוע בכתבי האר"י`, `איתא בספרים`, `בספה"ק`, `המקובלים`, or `קושית הראשונים`—almost none of which appear in Sefaria's pre-computed link graph. We built a dedicated 4-stage pipeline that inventories every vague attribution (`extract_vague_refs.py`), indexes and searches target Sefaria works (`Sha'ar HaPesukim`, `Pri Etz Chaim`, `Sha'ar HaKavanot`, `Zohar`, `Or HaChaim`, `Beit Yosef`, `Tanya`, `Torah Or`, etc.), selects candidates for stateless `blind-mashgiach` verification against `>= 12%` negative Canaries, and merges verified matches with explanatory `attribution_note_he` notes—while marking print-only works (`Avnei Nezer`, `Chiddushei HaRim`, `Panim Yafot`) with an honest `○` (`External:`) indicator.

---

## Details

### The Problem & Real-World Failure Example

In `vayeshev-5672-01` seg 3 and `chanukah-5671-01` seg 4, the *Shem MiShmuel* writes:
> `ובא הפי' בדברי חכמי האמת ששלט אדם בליעל על אדם דקדושה לרע לו לאדם בליעל שבזה הוא מוציא ממנו כל החיות`

Because the text says only `חכמי האמת` ("Sages of Truth" / Lurianic Kabbalah) rather than naming a book and chapter, neither Sefaria's link table nor exact verse lookup can locate it automatically—even though the exact source is Rabbi Chaim Vital's *Sha'ar HaPesukim, Book of Ecclesiastes 8-9* (on `עת אשר שלט האדם באדם לרע לו`). Similarly, references to `האריז"ל`, `בספרים`, `המקובלים`, and `המפרשים` remained completely invisible or unlinked across the corpus.

### Root Cause

- Sefaria's cross-reference parser only links explicit citation syntax; collective attributions require doctrinal/thesaurus search across the Arizal (*Kitvei HaAri*), Zohar, early Halachic *poskim*, *Mefarshim*, and Chassidic masters, followed by strict negative-controlled verification to avoid false Lurianic attributions.

### The Clever Fix

1. **Clause-Bounded Vague Cue Extractor** ([extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py)):
   - `VAGUE_CUE_RE` detects five attribution families (`arizal_lurianic`, `kabbalah_chachmei_haemet`, `seforim_general`, `rishonim_acharonim`, `mefarshim`) via `classify_cue_family()`.
   - `compute_clause_anchor()` handles both forward introducers (`איתא בספרים ד...`) and trailing attributions (`...כידוע בכתבי האריז"ל:`), stopping cleanly at discourse breaks (`STOP_BREAK_RE`) and trimming dangling articles (`DANGLING_ENDS`).
2. **Corpus-Family Sefaria Harvest & Ranking** ([fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py)):
   - Fetches Sefaria index trees (`/api/v2/raw/index/<book>`) for `35` high-yield Kabbalistic, Halachic, *Mefarshim*, and Chassidic books (`BOOKS_TO_INDEX`), queries `/api/search-wrapper` with 3–6 word Hebrew motif queries, ingests hits into `local_db/sefaria.sqlite`, and ranks top 1–3 candidates per item using *vav*/*yod*-skeleton overlap (`norm_tokens`).
3. **Candidate Selection & Hard Canary Blind Verification** ([select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py)):
   - Supports deterministic `PINNED_REFS` (`Sha'ar HaPesukim, Book of Ecclesiastes 8-9`) and compact nikud-free authoring packets (`<= 32 KB`).
   - Wraps every selected candidate into `blind-mashgiach` batches (`<= 35 KB`) alongside `>= 12%` topical negative Canary Decoys drawn from the same SQLite index.
4. **Idempotent Merge + Preservation Across Corpus Rebuilds** ([merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py)):
   - Stores verified vague citations under `cit-vag-*` with `attribution_note_he` explaining why the vague cue points to that locus.
   - `merge_extracted_citations.py` preserves all existing blind-verified `cit-vag-*` entries (`aud-cit-vag-*`) and merges them seamlessly by byte offset without duplication, while print-only attributions (such as `אבני נזר` or `ספרי חסידות`) become clickable `○` unconfirmed badges with localized English labels in `EXTERNAL_REF_LABELS_EN`.

### Key Scripts, Functions & Data Artifacts

- [scripts/extract_vague_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/extract_vague_refs.py) — `VAGUE_CUE_RE`, `classify_cue_family()`, and `compute_clause_anchor()`.
- [scripts/fetch_vague_sefaria_candidates.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_vague_sefaria_candidates.py) — `BOOKS_TO_INDEX`, Sefaria index/search harvesters, and candidate ranker.
- [scripts/select_and_prepare_vague_blind.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/select_and_prepare_vague_blind.py) — `PINNED_REFS`, `center_excerpt()`, and `>= 12%` Canary blind batch builder.
- [scripts/merge_vague_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_vague_citations.py) — Idempotent merger & reverse-source index rebuilder.
- [data/maamarim/chanukah/chanukah-5671-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/chanukah/chanukah-5671-01.json) — Seg 4 `cit-vag-chanukah-5671-01-04-001` (`Sha'ar HaPesukim, Book of Ecclesiastes 8-9`) and `cit-vag-chanukah-5671-01-04-003` (`Sefat Emet, Genesis, For Chanuka 6:6`).

### Verification & Regression Gates

- Vague attributions flow through the exact same Draft 2020-12 schema (`attribution_note_he`), `blind-mashgiach` audit trail (`audits.json`), and `validate_data.py` checks (`0` unverified AI guesses; unverified external claims strictly carry `unconfirmed_marked_circle` `○`).
