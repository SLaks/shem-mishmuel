# 04 — Range-Safe SQLite Tanach Indexing & FTS5 Chassidic Hijack Guards

- **Category**: Local Sefaria Retrieval, Indexing & Reference Resolution
- **Key Files**: [fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py), [verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py)
- **Primary Commit**: `92fcd94`

---

## Summary

Two compounding database bugs corrupted opening verse lookups such as `Genesis 37:1` (`וישב יעקב בארץ מגורי אביו בארץ כנען` in `vayeshev-5672-01`): first, indexing Sefaria range fetches (`Genesis 37:4-11`) flattened their array starting at verse `1` instead of `4` and overwrote canonical single verses in `local_db/sefaria.sqlite`; second, when `Genesis 37:1` then mismatched, `LIMIT 20` FTS5 rescue scanned only the lowest 20 SQLite rowids (all Chassidic works) and "rescued" biblical/Chazal quotes into *Mei HaShiloach* or *Peri Tzadik*. We fixed `flatten_jagged_text` to respect range offsets and Talmud `a`/`b` colons, prohibited `cited_refs/` ranges from overwriting single Tanach verses, raised FTS5 `LIMIT` from `20` to `250`, and barred Chassidic candidates from hijacking non-Chassidic references.

---

## Details

### The Problem & Real-World Failure Example

During final spot-checks of `vayeshev-5672-01` seg 2, the opening quote `[0:35]` (`וישב יעקב בארץ מגורי אביו בארץ כנען`) resolved to `'Mei HaShiloach, Volume II, Genesis, Vayeshev 1'` instead of `'Genesis 37:1'`! Checking `local_db/sefaria.sqlite` revealed that `Genesis 37:1` actually stored the text of `Genesis 37:4` (`ויראו אחיו כי אתו אהב אביהם...`), `Genesis 1:1` stored `Genesis 1:3`, `Exodus 20:1` stored `Exodus 20:2`, `Deuteronomy 6:1` stored `Deuteronomy 6:6`, and `9` non-Tanach range files (including `Shabbat 21b`, `Yoma 29a`, `Chullin 91a`, `Zohar, Miketz 1`, `Sha'ar HaPesukim, Parashat Vayeshev`) had overwritten or injected shifted `:1..2` rows.

### Root Cause

1. **Range Array Flattening Always Started at Index `1`**:
   - When Sefaria's `/api/texts/Genesis_37.4-11?context=0&pad=0` API responds for a verse slice, `data["he"]` is an 8-element list starting at verse `4`, while `data["sectionRef"]` is `"Genesis 37"`.
   - `index_cached_cited_refs()` in `scripts/fetch_tanach_and_refs.py` ran *after* `index_cached_tanach()` and called `flatten_jagged_text(he_val, sec_ref)` which ran `enumerate(he_data, 1)`—writing `Genesis 37:1..8` with the contents of `Genesis 37:4..11` (`34` cached range files affected)!
   - In addition, `flatten_jagged_text` checked `re.search(r"\d+$", base_ref)` to choose between `:` and space, which failed to recognize Talmud folio names ending in `a`/`b` (`Shabbat 21b`, `Yoma 29a`), inserting `"Shabbat 21b 1"`/`"2"` over real `corpus/Shabbat_21b.json` entries.
2. **FTS5 Rowid Bias + Unbounded Chassidic Rescue**:
   - `build_local_db.py` loads Chassidic and Maharal works first (`rowid` `1..5,000`), whereas full 39-book Tanach sits at `rowid > 46,000`.
   - Running `SELECT s.sefaria_ref FROM segments_fts ... LIMIT 20` without an explicit rank/category preference returned the 20 lowest `rowid`s—20 Chassidic segments quoting *VaYeshev* `37:1`—and immediately picked `Mei HaShiloach` before SQLite ever reached `Genesis 37:1`!

### The Clever Fix

1. **Range-Safe Indexing & Canonical Tanach Precedence ([fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py))**:
   - In `flatten_jagged_text(he_data, base_ref, start_idx=1)`: enumerate with `start_idx` (resetting to `1` only for deeper dimensions) and update separator detection to `re.search(r"(?:\d+|\d+[ab])$", base_ref)` so Talmud refs emit `Shabbat 21b:5` rather than `Shabbat 21b 5`.
   - In `index_cached_cited_refs()`: when `cat_code == "tanach"`, store ONLY the joined range segment (`Genesis 37:4-11`), NEVER flattening single verses from `cited_refs/` (all `39` Tanach books are indexed canonically from `local_db/sefaria_raw/tanach/`). For non-Tanach range lists (`-` in `canon_ref`), parse `^(.+?)([: ])(\d+)-(\d+)$` and only flatten if `len(he_val) == v2 - v1 + 1`, passing `start_idx = v1`.
   - Reorder `main()` so `args.refs_file` runs **before** `args.tanach`, ensuring canonical single Tanach verses always win.
2. **FTS5 Rescue Category Guard & Tanach Priority ([verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py))**:
   - Increase FTS5 rescue `LIMIT 20` -> `LIMIT 250` so Tanach/Bavli/Midrash rows (`rowid > 46,000`) always enter the candidate pool.
   - Skip any FTS5 candidate with category `acharonim_chassidus` / `chassidus_acharonim` whenever `hrr.citation_category_for_ref(req_sref)` is non-Chassidic, and award a `same_cat_bonus` when `req_cat == "tanach"` and `cand_cat == "tanach"`.

### Key Scripts, Functions & Data Artifacts

- [scripts/fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py) — `flatten_jagged_text()`, `index_cached_cited_refs()`, `index_cached_tanach()`, and `main()`.
- [scripts/verify_and_resolve_extractions.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/verify_and_resolve_extractions.py) — `resolve_to_sqlite_row()` (`LIMIT 250`, Chassidic exclusion guard, and multi-verse SQLite range synthesis).

### Verification & Regression Gates

- Offline SQLite repair & FTS rebuild deleted all `19` range-shifted bogus rows, restored `Shabbat 21b 1..2` & `Yoma 29a 1..2`, and asserted true opening verses for `Genesis 1:1` (`בראשית ברא...`), `Genesis 37:1` (`וישב יעקב בארץ מגורי אביו...`), `Exodus 20:1` (`וידבר אלהים...`), and `Deuteronomy 6:1` (`וזאת המצוה...`) with `FTS dups = 0`.
- Spot-checks on [vayeshev-5672-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/vayeshev/vayeshev-5672-01.json) seg 2 confirmed `Genesis 37:1` (`0.99`, `verified_exact`), `Mishneh Torah, Kings and Wars 12:4`, and `Bereshit Rabbah 84:3`.
