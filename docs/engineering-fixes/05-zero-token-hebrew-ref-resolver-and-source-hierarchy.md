# 05 — Zero-Token Hebrew Reference Resolver, Non-Classical Blacklist & Canonical Hierarchy

- **Category**: Local Sefaria Retrieval, Indexing & Reference Resolution
- **Key Files**: [hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py), [repair_citation_labels.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_citation_labels.py), [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py)
- **Primary Commits**: `92bac55`, `bf19294`, `92fcd94`

---

## Summary

Converting Sefaria English references (like `Ner Mitzvah, Volume II`, `Mishneh Torah, Kings and Wars 12:4`, `Sha'ar HaPesukim, Book of Ecclesiastes 8-9`, or `Jerusalem Talmud Berakhot 1:1:21`) into authentic Rabbinic Hebrew using LLMs wastes tokens and causes subtle bugs (`Volume II` -> `חלק א׳`, missing chapter/halacha numbers, ASCII leaks, or mismatched `opening_anchor` titles across `46/96` discourses). We engineered a zero-token deterministic formatter ([hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py)) paired with a modern/English commentary blacklist (`is_non_classical_ref`) and `sort_key` canonical hierarchy ordering across all `2,605` entries in [sources.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/indexes/sources.json).

---

## Details

### The Problem & Real-World Failure Example

1. **Incomplete or Wrong Display Labels**: Upstream Sefaria metadata frequently returned partial Hebrew strings, dropped `Volume II` markers (`Ner Mitzvah, Volume II` labeled `חלק א׳`), leaked raw English tractate or section names (`display_ref_he` containing ASCII letters), or truncated `Mishneh Torah` references without chapter and halacha numerals.
2. **Modern Commentary Leaks in Sefaria Co-Citations**: Sefaria's link graph mixes classical texts alongside twentieth-century/English translations, Steinsaltz notes, and academic essays (`Modern`, `English`, `Steinsaltz`, `Jastrow`), which previously leaked into candidate citations or parallels.
3. **Mismatched `mavo.opening_anchor` (`46/96` Discourses)**: When an authoring subagent summarized an opening *Rashi* or *Bereshit* verse while the assembler took `citations[0].sefaria_ref`, `display_ref_he` (`בראשית ל״ז:א׳`) pointed to a `sefaria_url` on a different work (`Rashi on Genesis 37:14:2`).
4. **Unsorted Reverse Source Indexes**: String sorting put `"Genesis 10"` before `"Genesis 2"` and mixed Tanach, Talmud, Zohar, and Chassidus haphazardly.

### Root Cause

- Reference localization, filtering, and sorting were handled ad-hoc at authoring time rather than deterministically in Python from canonical Sefaria ref paths and SQLite `heRef` hints.

### The Clever Fix

1. **Deterministic Hebrew Reference Formatter ([hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py))**:
   - Translates book titles, treatise sections (*Mishneh Torah*, *Tur*, *Shulchan Arukh*, *Sha'ar HaPesukim*, *Zohar*, *Zohar Chadash*, *Tikkunei Zohar*, *Sefer Yetzirah*, *Midrash Rabbah*, *Tanchuma*, *Pesikta*), chapters, verses, *dapim* (`כ״א ע״א` / `ע״ב`), halachot, and *simanim* into Hebrew gematria (`int_to_hebrew_gematria()`) with geresh/gershayim formatting at `0` LLM tokens.
   - Maps `Volume I` / `Volume II` cleanly to `חלק א׳` / `חלק ב׳` (`נר מצוה, חלק ב׳`, `מי השילוח, חלק ב׳`) and formats spans like `8-9` with an en-dash (`ח׳–ט׳`).
   - Provides `validate_display_ref_completeness()` to reject any `display_ref_he` that contains ASCII `[A-Za-z]` letters or loses chapter/verse depth relative to `sefaria_ref`.
2. **Non-Classical Sefaria Blacklist (`is_non_classical_ref()`)**:
   - Deterministically drops modern works, English commentary series, academic encyclopedias, and non-classical titles from FTS5 indexing, rescue queries, and co-citation joins (`0` leaks across all `96` shards).
3. **`sync_opening_anchor()` & Canonical Reverse-Index Sorting ([assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py))**:
   - Guarantees book-level agreement between `mavo.opening_anchor.display_ref_he`, `sefaria_ref`, and `sefaria_url` across `96/96` discourses.
   - Assigns each source in `data/indexes/sources.json` a zero-padded hierarchical `sort_key` (`Tanach -> Bavli -> Yerushalmi -> Mishnah/Tosefta -> Midrash Aggadah -> Midrash Halacha -> Zohar/Kabbalah -> Rishonim/Poskim -> Maharal -> Chassidus`) so `Psalms 2:1` precedes `Psalms 18:12` and `Shabbat 21a` precedes `Shabbat 21b` (`2,605` entries).

### Key Scripts, Functions & Data Artifacts

- [scripts/hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py) — `resolve_hebrew_ref()`, `validate_display_ref_completeness()`, `citation_category_for_ref()`, `is_non_classical_ref()`, `int_to_hebrew_gematria()`, and self-test suite.
- [scripts/repair_citation_labels.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_citation_labels.py) — Zero-token batch repair of existing `display_ref_he` fields across shards, SQLite, and `sources.json`.
- [data/indexes/sources.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/indexes/sources.json) — Canonically ordered reverse source index (`2,605` occurrences).

### Verification & Regression Gates

- `python scripts/hebrew_ref_resolver.py` runs `31` canonical reference resolution unit tests plus category and blacklist assertions on every change (`PASSED`, exit `0`).
- [scripts/validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py) enforces `0` English ASCII letters in `display_ref_he`, `validate_display_ref_completeness()` on all citations/parallels/anchors, `opening_anchor` URL/ref consistency, and strict `sort_key` monotonicity across `sources.json`.
