# 01 — Consonant-Locked Rabbinic Nikud & 4-Layer Homograph Defense

- **Category**: Rabbinic Orthography, Vocalization & Abbreviations
- **Key Files**: [nikud_aligner.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/nikud_aligner.py), [repair_nikud_and_homographs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_nikud_and_homographs.py), [ingest_range.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py), [rabbinic_nikud_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rabbinic_nikud_overrides.json), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py)
- **Primary Commits**: `12d8157`, `d9b0310`, `fb5f918`

---

## Summary

Vocalizing 1920s Piotrków Rabbinic Hebrew (*Shem MiShmuel*) directly via LLMs or raw automatic *nakdan* models fails in two ways: LLMs silently drop or insert *matres lectionis* (`ו`/`י`), while statistical vocalizers mispoint classical un-doubled spellings into wrong homographs (such as pointing `שלוה` "tranquility" as `שֶׁלָּוָה` "who borrowed") and leave Piotrków *geresh* stems (`הי'`, `בחי'`, `עלי'`) completely unpointed. We solved both problems with a **4-layer consonant-locked vocalization pipeline**: modern *biur*-assisted *ktiv malei* hinting (`MODERN_DOUBLED_PAIRS`), pre-Nakdan *geresh* hint expansion, canonical Sefaria vocalized quote transfer, and token-level `difflib` consonant projection (`enforce_exact_consonants`). Across all `635` segments (`76,231` vocalizable words), the corpus now has `100.00%` vocalizable coverage with `0` consonant mutations against the Piotrków first printing.

---

## Details

### The Problem & Real-World Failure Example

1. **Silent Consonant Mutation by LLMs**: When frontier models are asked to add *nikud* to historical Rabbinic Hebrew, they routinely rewrite `לשוא` / `שלוה` / `עוה"ב` into modern Israeli spellings, breaking character offsets and altering the Piotrków print text.
2. **Statistical Homograph Mis-pointing**: In *Vayeshev 5672* (`vayeshev-5672-01` seg 2), *Bereshit Rabbah* 84:3 reads `בְּשָׁעָה שֶׁהַצַּדִּיקִים יוֹשְׁבִים שַׁלְוָה וּמְבַקְּשִׁים לישב בְּשַׁלְוָה בעוה"ז`. Because traditional Rabbinic orthography writes `שלוה` with a single `ו` (whereas modern Hebrew doubles it to `שלווה`), statistical Dicta Nakdan read the standalone token `שלוה` as `שֶׁ־` ("that/who") + `לָוָה` ("borrowed"), producing `שֶׁלָּוָה`! Similar traps affected `הורד` -> `הַוֶּרֶד` ("the rose"), `מה עול` -> `מָה עוֹל`, `פנוים`, `ראוים`, and `מתאוים`.
3. **Unpointed Piotrków *Geresh* Elisions**: Early twentieth-century Polish Hebrew prints abbreviate feminine/past `ה`-endings (`הי'` for `היה`/`היתה`, `עלי'` for `עליה`, `בחי'` for `בחינת`, `ראוי'` for `ראויה`). Dicta treats any trailing `'` token as an acronym and skips vocalizing it altogether.
4. **Silent Unpointed Fallbacks**: Network hiccups or API timeouts previously fell back to unpointed `seg_raw` silently without flagging the missing *nikud*.

### Root Cause

- Modern Hebrew statistical taggers assume contemporary Israeli *ktiv malei* (`שלווה`, `פנויים`, `ראויים`) and non-truncated grammatical endings; single-*vav*/*yod* Piotrków tokens fall outside their modern frequency priors.
- Meanwhile, Sefaria's *Shem MiShmuel* raw text must never have its consonants modified, because every downstream index (`citations[].source_anchor`, `rashei_tevos[]`, `editorial.punct_edits[]`) slices exact character indices in `source_raw`.

### The Clever Fix

1. **Layer 1 & 2 — Temporary Pre-Nakdan Expansion + Modern *Biur* Cross-Checking** ([repair_nikud_and_homographs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_nikud_and_homographs.py), [ingest_range.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py)):
   - Before calling Dicta's public Rabbinic Nakdan API on a temporary copy of `source_raw`, `EXPLICIT_GERESH_EXPANSIONS` / `GERESH_HINTS` expand truncated words (`הי'` -> `היה`, `בחי'` -> `בחינת`, `אפי'` -> `אפילו`, `ראוי'` -> `ראויה`).
   - Simultaneously, `MODERN_DOUBLED_PAIRS` checks whether the segment's modern-spelled Hebrew elucidation (`biur_he`) contains the doubled spelling (`שלווה`, `פנויים`, `ראויים`, `מתאווים`, `מצויים`, `חורבנו`). When found, the temporary hint token uses the modern doubled form so Dicta disambiguates the root unambiguously.
2. **Layer 3 — Canonical Quoted-Phrase Transfer & Manual Homograph Overrides** ([nikud_aligner.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/nikud_aligner.py), [rabbinic_nikud_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rabbinic_nikud_overrides.json)):
   - Where a verified citation overlaps a pointed Tanach or Midrash source in `local_db/sefaria.sqlite`, known vocalizations (e.g., `שַׁלְוָה`) can be cross-checked deterministically.
   - Contextual homograph fixes reviewed during quality audits are stored in `rabbinic_nikud_overrides.json` (keyed by discourse/segment context) so subsequent rebuilds never regress.
3. **Layer 4 — Consonant-Locked Vowel Projection & Bibliographic Exemptions** (`enforce_exact_consonants` in [nikud_aligner.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/nikud_aligner.py) and [ingest_range.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py)):
   - Once Dicta returns pointed text for the hinted copy, the vowels are projected back onto the original consonants of `source_raw` (for instance mapping vowels from hinted `שַׁלְוָה`/`שַׁלְוָוה` back onto 4-letter `שלוה` -> `שַׁלְוָה`, and dropping the trailing vowels of `הָיָה` back onto `הי'`).
   - `SKIP_GERESH_EXACT` explicitly keeps Divine Names (`ה'`, `לה'`, `וה'`, `ד'`, `אד'`) and bibliographic abbreviations (`פ'`, `סי'`, `תוס'`, `פי'`) unpointed.
   - `difflib.SequenceMatcher` alignment (`enforce_exact_consonants`) guarantees the hard invariant `strip_nikud(source_nikud) == strip_nikud(source_raw)` across every segment.
   - **Combined Dicta Separator Splitting (`apply_dicta_response_to_raw`)**: Dicta's API emits punctuation+space tokens such as `", "`, `". "`, or `", ("` as a single `sep: True` item whose `.strip()` is non-empty. Previously, splitting token groups only on `w.strip() == ""` glued adjacent words (`נבנית, ויש`) into one unaligned group, leaving ~10–15% of clause-boundary words unpointed during *Parshat Miketz* ingestion (`154` retry items). Splitting any token containing whitespace on `(\s+)` aligns every punctuation-adjacent word cleanly (`tests/python/test_nikud_and_rt.py`).

### Key Scripts, Functions & Data Artifacts

- [scripts/nikud_aligner.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/nikud_aligner.py) — Shared `SKIP_GERESH_EXACT`, `EXPLICIT_GERESH_EXPANSIONS`, consonant-invariant vowel projection, and override loader.
- [scripts/repair_nikud_and_homographs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/repair_nikud_and_homographs.py) — `MODERN_DOUBLED_PAIRS`, `build_segment_hint()`, Dicta retry pool, and batch homograph audit tooling.
- [.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py) — `GERESH_HINTS`, `vocalize_segment()`, and `enforce_exact_consonants()` with 3x exponential backoff.
- [local_db/rabbinic_nikud_overrides.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/rabbinic_nikud_overrides.json) — Persistent homograph disambiguation overrides.

### Verification & Regression Gates

- `verify_stage_outputs.py --stage ingest` in [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py) checks `nikud_word_ratio` (`>= 90%`) for every ingested chapter and writes `retry_ingest.json` (`exit 2`) if Dicta fell back silently.
- [scripts/validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py) asserts:
  - `strip_nikud(source_nikud) == strip_nikud(source_raw)` on `635/635` segments (`0` consonant mutations).
  - `HOMOGRAPH_TRAP_PATTERNS` (`שֶׁלָּוָה`, `בְּשֶׁלָּוָה`, `הַוֶּרֶד`, `מָה עוֹל מָצְאוּ`) never appear anywhere in `data/maamarim/`.
  - Vocalizable word coverage meets `>= 97%` (currently `76,231/76,231` = `100.00%`).
