# 02 — Shared Rashei Tevos Proclitic & Contextual Disambiguation

- **Category**: Rabbinic Orthography, Vocalization & Abbreviations
- **Key Files**: [rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py), [repair_rashei_tevos.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_rashei_tevos.py), [rashei_tevos_contextual_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rashei_tevos_contextual_overrides.json), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py)
- **Primary Commits**: `fbd7382`, `c5e9921`

---

## Summary

Early abbreviation expansion duplicated brittle regex dictionaries across four scripts, mangled Hebrew proclitics onto wrong base expansions (`לעוה"ז` -> `לבעולם הזה`, `הרמב"ם` -> `הרבי משה בן מימון`, `האר"י` -> `האמר רבי יוחנן`), leaked ungrammatical `"A / B"` slash guesses into UI tooltips, and mistakenly expanded calendar years and Talmudic folios. We unified everything into a single source of truth ([rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py)) backed by `504` contextual LLM-resolved overrides (`local_db/rashei_tevos_contextual_overrides.json`), structural exemptions, and hard validator bans. All `5,737` `rashei_tevos` tooltip spans across `96` discourses now expand cleanly with zero proclitic corruption and zero slash strings.

---

## Details

### The Problem & Real-World Failure Example

1. **Proclitic Collision Mangling**: A naive suffix-stripping rule that stripped a leading prefix letter (`ה`, `ב`, `כ`, `ל`, `מ`, `ש`, `ו`), looked up the stem, and glued the prefix back produced grammatical disasters:
   - `לעוה"ז` stripped `ל` -> matched `עוה"ז` (`בעולם הזה`?) or `עוה"ז` = `העולם הזה` -> emitted `לבעולם הזה` or `להעולם הזה` instead of `לעולם הזה`.
   - `האר"י` stripped `ה` -> matched `אר"י` (`אמר רבי יוחנן`) -> emitted `האמר רבי יוחנן` instead of `האלוקי רבי יצחק` (the Arizal).
   - `הרמב"ם` / `ברש"י` / `המהר"ל` emitted `הרבי משה בן מימון`, `ברבי שלמה יצחקי`, and `המורנו הרב ליווא מפראג`.
2. **Lazy Ambiguity Leaks**: Ambiguous acronyms like `ר"י` (`רבי יהודה` vs. `רבי יוחנן` vs. `רבי ישמעאל`), `ר"א`, `א"א`, `ב"ה`, `ש"ך`, `מ"מ`, and `נ"ח` (`נר חנוכה` vs. `נח` / `נשמת חיים`) emitted slash strings like `"רבי יהושע / רבי יוחנן"` in user tooltips or guessed blindly.
3. **False Positives on Non-Acronyms**: Hebrew year markers (`תר"ע`–`תרפ"ו`), Zohar volume/folio numbers (`ח"א דף קכ"ב.`, `קצ"ג ע"א`), chapter/verse numerals, Piotrkow `י-ה` elisions (`הי'`, `שהי'`), Divine Names (`ה'`, `לה'`), and single-letter names (`אות ע'`) were falsely tagged as acronyms.
4. **Search-Time Blindness**: Local SQLite citation search failed whenever *Shem MiShmuel* abbreviated a quote using acronyms (`ע"פ` for `על פני`, `עוה"ב` for `עולם הבא`, `קב"ה` for `קדוש ברוך הוא`, `מ"ת` for `מתן תורה`).

### Root Cause

- Abbreviation logic had drifted across separate scripts (`build_local_db.py`, `assemble_corpus.py`, `build_compact_packets.py`, `assemble_and_merge.py`) without a shared morphology-aware resolver or contextual disambiguation table.

### The Clever Fix

1. **Single Shared Resolver ([rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py))**:
   - Explicitly separates **proclitic-aware stem rules** so definite articles (`ה`) and prepositions (`ב`, `ל`, `כ`, `מ`, `ש`) combine cleanly with nouns/names (`לעוה"ז` -> `לעולם הזה`, `בעוה"ב` -> `בעולם הבא`) and NEVER prepend articles onto honorific titles (`האר"י`, `הרמב"ם`, `ברש"י`, `המהר"ל`).
   - Enforces **structural exemptions**: `YEAR_SET` (`תר"ע`–`תרפ"ו`), Talmud/Zohar folio citations inside parentheses or following `ח"א`/`ח"ב`/`ח"ג` + period/colon, biblical/midrashic verse gematria numerals, Piotrkow `י-ה` elisions (`הי'`, `שהי'`), Divine Names (`ה'`, `לה'`), and single-letter numerals/names (`אות ע'`, `ג' חדשים`).
2. **504 Contextual Disambiguations ([repair_rashei_tevos.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_rashei_tevos.py), [rashei_tevos_contextual_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rashei_tevos_contextual_overrides.json))**:
   - Identified every genuinely context-dependent acronym (`ר"י`, `ר"א`, `ב"ה`, `א"א`, `נ"ח`, `מ"מ`, `מהר"י`, etc.) across all `96` discourses, packed their local paragraph context into token-light audit batches, resolved `504` exact `(maamar_id, seg_index, char_start, abbr)` overrides, and baked them into `rashei_tevos_contextual_overrides.json`.
3. **Separate Search-Only Expansion Helper (`expand_unambiguous_acronyms_for_search`)**:
   - Safely expands unambiguous acronyms on transient query strings inside `citation_zone_matcher.py` and `verify_and_resolve_extractions.py` to boost local Sefaria matching without touching display text or ambiguous tokens.

### Key Scripts, Functions & Data Artifacts

- [scripts/rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py) — Canonical `YEAR_SET`, proclitic expansion tables, contextual override lookup, and `expand_unambiguous_acronyms_for_search()`.
- [scripts/repair_rashei_tevos.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_rashei_tevos.py) — `--audit`, `--prepare-batches`, and `--apply` pipeline to rebuild `rashei_tevos` across existing shards.
- [local_db/rashei_tevos_contextual_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rashei_tevos_contextual_overrides.json) — Persistent `504`-entry contextual disambiguation table.

### Verification & Regression Gates

- [scripts/validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py) enforces `CORRUPT_RT_PREFIXES` (`האמר רבי`, `לבעולם`, `הרבי משה`, `ברבי שלמה`, `המורנו הרב`, `במורנו הרב`), bans lazy `"A / B"` slash strings in `expanded_he`, verifies exact character slicing (`source_raw[char_start:char_end] == abbr`) on all `5,737` entries, and checks `100%` coverage of mandatory acronyms and *geresh* stems.
- Deterministic local-context refinements (detailed in [19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md)) also distinguish `מלכות ב"ד` (`בית דוד`), `אין ב"ד בא` (`בן דוד`), `המד"א` (`הדא מה דאת אמר`), `ר"ב` (`רבי שמחה בונם מפרשיסחא`), and `בנפש זו"נ` (`זכר ונקבה`) across `10` corpus spans without adding unresolved polysemous prompts.
