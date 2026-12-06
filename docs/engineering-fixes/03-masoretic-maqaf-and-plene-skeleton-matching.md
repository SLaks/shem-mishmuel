# 03 — Masoretic Maqaf Unicode Normalization & Vav/Yod Skeleton Matching

- **Category**: Local Sefaria Retrieval, Indexing & Reference Resolution
- **Key Files**: [citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py), [fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py), [build_local_db.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/legacy/build_local_db.py)
- **Primary Commit**: `92fcd94`

---

## Summary

A subtle Unicode codepoint range bug in `[\u0591-\u05C7]` deleted Masoretic *maqaf* (`U+05BE` `־`), *paseq* (`U+05C0`), and *sof pasuq* (`U+05C3`) into empty strings **before** `.replace("\u05be", " ")` could run—gluing hyphenated Tanach words together (`יָ֤שֶׁת־חֹ֨שֶׁךְ` -> `ישתחשך`) across all `23,204` indexed Tanach verses. Combined with plene *vav* in Rabbinic quotes (`ישת חושך סתרו` vs. Masoretic `חֹשֶׁךְ`), genuine Biblical verses dropped below matching thresholds (`0.233`) and fell through to Chassidic FTS5 hijacks (`Peri Tzadik`). Ordering separator replacement before a narrowed diacritic regex (`[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]`), rebuilding all `95,311` FTS5 rows, and adding `skeleton_vav_yod()` scoring lifted `Psalms 18:12` overlap to `0.95` and increased deterministic zero-token exact verifications from `395` to `579` (`+184`).

---

## Details

### The Problem & Real-World Failure Example

In `chanukah-5671-01` seg 4 `[1214:1227]`, the *Shem MiShmuel* quotes an *Avnei Nezer* teaching on the three-word verse `ישת חושך סתרו` (`Psalms 18:12`). Even when `shem-author` extracted the exact right reference (`sref = "Psalms 18:12"`) and `Psalms 18:12` existed verbatim in `local_db/sefaria.sqlite` (`יָ֤שֶׁת־חֹ֨שֶׁךְ ׀ סִתְר֗וֹ סְבִֽיבוֹתָ֥יו סֻכָּת֑וֹ...`), `asymmetric_word_overlap()` returned only `0.233` (`< 0.35`). As a result, `verify_and_resolve_extractions.py` rejected `Psalms 18:12` and routed it to FTS5 rescue, where it matched `Peri Tzadik, Vayeshev 4:1` (`0.99` overlap) instead of *Tehillim*!

### Root Cause

1. **Unicode Block `U+0591..U+05C7` Swallowed Word Separators**: In Unicode Hebrew, punctuation characters live interleaved inside the diacritic block:
   - `U+05BE`: Hebrew Punctuation Maqaf (`־`)
   - `U+05C0`: Hebrew Punctuation Paseq (`׀`)
   - `U+05C3`: Hebrew Punctuation Sof Pasuq (`׃`)
   - `U+05C6`: Hebrew Punctuation Nun Hafukha (`׆`)
   Because `norm_cons()` and `norm_consonants()` ran `NIKUD_RE.sub("", text)` (using `[\u0591-\u05C7]`) **before** `.replace("\u05be", " ")`, the maqaf had already been deleted to `""`! Thus `יָ֤שֶׁת־חֹ֨שֶׁךְ` normalized to a single fused pseudo-word `'ישתחשך'`, and `'את־השמים'` normalized to `'אתהשמים'`, corrupting both Python word overlap and SQLite FTS5 `segments_fts` indexing.
2. **Strict Word Equality on Plene vs. Masoretic Defective Spelling**: Even after fixing the maqaf, `ישת חושך סתרו` uses plene `חושך` whereas Masoretic `Psalms 18:12` uses defective `חשך` (`חֹשֶׁךְ`). With only 3 words total (`ישת`, `חושך`, `סתרו`), a 1-word plene spelling difference broke the 3-word shingle match and dropped overlap below `0.50`.

### The Clever Fix

1. **Separator-First Normalization & Narrowed Diacritic Regex** ([citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py), [fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py), [build_local_db.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/legacy/build_local_db.py)):
   - Replace `"\u05be"`, `"־"`, `"\u05c0"`, `"\u05c3"`, and `"\u05c6"` with `" "` **before** stripping diacritics.
   - Narrow `NIKUD_RE` / `NIKUD_CANT_RE` to `re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")` so maqaf, paseq, sof pasuq, and nun hafukha are never stripped inside any helper (`strip_nikud`, `norm_cons`, `norm_consonants`).
   - Rebuilt `segments.he_consonants` (`5,655` rows updated) and all `95,311` rows of `segments_fts` cleanly.
2. **Internal *Vav*/*Yod* Consonant-Skeleton Scoring** (`skeleton_vav_yod` & `_word_overlap_core` in [citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py)):
   - For Hebrew words of length `>= 3`, `skeleton_vav_yod()` strips internal matres lectionis (`re.sub(r"(?<=[\u05D0-\u05EA])[וי](?=[\u05D0-\u05EA])", "", w)`) while keeping word-initial and word-final `ו`/`י` suffixes/prefixes intact (so `חושך` and `חשך` both become `חשך`, `ביקש` and `בקש` become `בקש`, and `סתרו` remains `סתרו`).
   - `asymmetric_word_overlap()` evaluates `_word_overlap_core` on both exact consonants and skeletons (using `_STOPWORDS_SKEL`) and returns `round(max(exact_sc, 0.96 * skel_sc), 3)`—slightly preferring exact orthography (`0.99`) when tied, while lifting true plene/defective biblical matches (`Psalms 18:12`) to `0.95` (`>= 0.80` deterministic auto-verify).

### Key Scripts, Functions & Data Artifacts

- [scripts/citation_zone_matcher.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/citation_zone_matcher.py) — `NIKUD_RE`, `norm_cons()`, `_INTERNAL_VAV_YOD_RE`, `skeleton_vav_yod()`, `_word_overlap_core()`, and `asymmetric_word_overlap()`.
- [scripts/fetch_tanach_and_refs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_tanach_and_refs.py) — `NIKUD_CANT_RE` and `norm_consonants()`.
- [scripts/build_local_db.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/legacy/build_local_db.py) — `NIKUD_CANT_RE` and `norm_consonants()`.

### Verification & Regression Gates

- Direct check against SQLite `Psalms 18:12` jumped from `0.233` to `0.95`.
- Re-running `prepare_citation_blind_batches.py` after the fix increased deterministic exact auto-verifications from `395` to `579` (`+184` citations verified at `0` LLM tokens) while preserving `0/141` (`0.00%`) Canary false accepts.
