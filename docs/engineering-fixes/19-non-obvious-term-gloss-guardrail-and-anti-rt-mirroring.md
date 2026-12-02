# 19 — Non-Obvious Term Gloss Guardrail & Anti-`rashei_tevos` Mirroring

- **Category**: Non-Destructive Editorial Layer & Bidirectional Sefer UI
- **Key Files**: [gloss_filter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/gloss_filter.py), [rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py), [clean_corpus_glosses.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/clean_corpus_glosses.py), [validate_batch.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_batch.py), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py), [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py), [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py)

---

## Summary

User-facing surgical phrase glosses (`segments[].glosses_he`, rendered in the UI as inline `.term-gloss` underlines/popovers and bottom `.seg-glosses-strip` chips) originally contained `658` entries across `404/539` (`75.0%`) body segments—including `49` entries that overlapped `rashei_tevos` annotations (most of them pure acronym expansions like `עכתדה"ק`, `מאה"כ`, `א"ש`, `ודפח"ח`, `ע"ז ג"ע שפ"ד`, or mid-word slices like `סט"א` from `הסט"א`), `2` intra-maamar duplicates, and `137` obvious plain-Hebrew, universally known verse/Chazal, or contextually self-explained phrases. We added a shared deterministic guardrail ([gloss_filter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/gloss_filter.py)), fixed `4` contextual *rashei tevos* bugs in [rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py) (`10` spans updated across `159` shards), tightened authoring prompts/specs (`0` glosses as default; bad `"דאיתא בזוה\"ק"` golden example replaced), wired deterministic enforcement into every batch/stage/merge/data validator, and cleaned the corpus (`658` -> `477` genuinely non-obvious glosses across `332` segments, `1` legitimate overlapping gematria gloss remaining).

---

## Details

### The Problem & Root Causes

1. **Mirroring `rashei_tevos` Tooltips**: Every abbreviation (`"`/`״`/Rabbinic `'`) already carries an automatic `rashei_tevos[]` hover/tap expansion. However, `49` of `658` `glosses_he` entries overlapped `rashei_tevos` spans:
   - Pure abbreviation duplicates (`עכתדה"ק` -> `"ראשי תיבות עד כאן תורף דבריו הקדושים"`, `מאה"כ`, `א"ש`, `המד"א`, `ודפח"ח`, `פא"פ`, `השט"ח`, `ע"ז ג"ע שפ"ד`, `בחב"ד`, `אמה"ח`, `כבז"ח`, `כ"ק אבי אדומו"ר זצללה"ה`).
   - Mid-word abbreviation bisections (`סט"א` sliced inside `הסט"א`, `רוה"ק` inside `ברוה"ק`, `בכ"ה` inside `דבכ"ה`, `י"ב` inside `בי"ב`).
   - Aramaic/Kabbalistic idioms needlessly padded with an adjacent abbreviation (`כ"ש אנן דישראל בהדן`, `ש"מ לדידי קיימא שעתא`, `נולד ביה"ש לימהלי' ממ"נ`, `י"ב גבולי אלכסון`).
   - Misled subagent prompts: both [subagent-prompts.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md) and [compact-wire-spec.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md) previously featured `"דאיתא בזוה\"ק"` as the golden `gl` example.
2. **Saturation on Obvious Hebrew & Self-Explained Terms**: `75.0%` (`404/539`) of body segments emitted glosses, including plain Hebrew phrases (`הוא רשות`, `להסיר המסכים`, `לבושי האדם`), famous *Mishnah*/*Tefillah* lines (`הוי עז כנמר`, `מעלין בקודש`, `שלך לעולם קיימת`, `להעבירם מחקי רצונך`), and phrases *Shem MiShmuel* immediately defines in the next clause (`ונטמתם בם, היינו שחשבו לטמטם...`, `ערלות שלא בזמנה היינו קטן תוך ז'`).
3. **Underlying `rashei_tevos` Bugs Exposed by Gloss Comparison**:
   - `מלכות ב"ד` (`vayeshev-5677-01`) and `אין ב"ד בא` (`vayeshev-5674-01`) expanded `ב"ד` as `בית דין` instead of `בית דוד` and `בן דוד`.
   - `המד"א` expanded as `המדרש אומר (מה דכתיב)` instead of `הדא מה דאת אמר (זהו שנאמר בפסוק)`.
   - `ר"ב` (`vayeshev-5677-01`) expanded as `רבי בונם מפרשיסחא` instead of `רבי שמחה בונם מפרשיסחא`.
   - `בנפש זו"נ` (`chanukah-5672-07`, quoting *Sefer Yetzirah*) expanded `זו"נ` as `זעיר אנפין ונוקבא` instead of `זכר ונקבה`.

### The Fix

1. **Shared Guardrail Module ([gloss_filter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/gloss_filter.py))**:
   - `check_gloss_quality()` enforces five deterministic checks while preserving legitimate non-acronym *notarikon* (`חמור שור כלב` => `ראשי תיבות של המילה חושך...`) and valid Hebrew proclitic offsets on non-RT phrases (`דמהיכי תיתי` -> `מהיכי תיתי`):
     - `partial_rt_overlap`: rejects any gloss bisecting a `rashei_tevos` span.
     - `pure_rt_mirror`: masks overlapping `rashei_tevos` spans and rejects if zero meaningful Hebrew residual words remain.
     - `explicit_rt_label`: rejects `"ראשי תיבות"` / `ר"ת` explanations when overlapping an RT span or quoting an abbreviation.
     - `rt_expansion_echo(<abbr>)`: rejects glosses whose proclitic-stripped Hebrew words repeat all content words of an overlapping RT expansion (with short-phrase fallback so `כל שכן` and `על צד` are caught without 1-word false positives).
     - `gershayim_rt_on_edge(<abbr>)`: rejects glosses that begin or end directly on a gershayim acronym.
   - `normalize_gloss_phrase_key()` and `check_maamar_glosses()` reject duplicate glossed phrases within the same maamar (`duplicate_in_maamar`).
2. **Contextual `rashei_tevos` Fixes ([rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py))**:
   - Updated `המד"א` and `ר"ב`, and added deterministic local-context rules in `resolve_gershayim_token()` for `מלכות ב"ד`, `אין ב"ד בא`, and `בנפש זו"נ` without perturbing `POLYSEMOUS_OPTIONS` (`0` new polysemous prompts required).
3. **End-to-End Pipeline & Validator Enforcement**:
   - Wired `gloss_filter.py` into `scripts/validate_batch.py` (pre-commit worker validation), `verify_stage_outputs.py` (`--stage author` and blocking `--stage post-merge` gate), `assemble_and_merge.py` (`_resolve_glosses` in both `compile_run_shards` and `--merge-option-c`), and `scripts/validate_data.py`.
   - Tightened [AUTHOR_SPEC.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/AUTHOR_SPEC.md), [subagent-prompts.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md), [compact-wire-spec.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md), [SKILL.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/SKILL.md), and [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json) (`0` glosses default; non-obvious terms only; replaced `"דאיתא בזוה\"ק"` golden example with `"לנוקבא דתהומא רבה"` and `"קולמסא דליבא"`).
4. **Corpus Cleanup ([clean_corpus_glosses.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/clean_corpus_glosses.py))**:
   - Refreshes `10` fixed `rashei_tevos` spans, trims `4` RT-padded Aramaic/Kabbalistic phrases (`אנן דישראל בהדן`, `לדידי קיימא שעתא`, `לימהלי'`, `גבולי אלכסון`), drops `43` RT-mirroring glosses, drops `137` curated obvious/self-explained glosses, and drops `1` intra-maamar duplicate—modifying `86/159` shards (`658` -> `477` glosses across `332` segments; only `1` legitimate overlapping gematria gloss remains: `vayeshev-5674-03 s1` `"שני שמות הוי' אדנ'"`).

### Verification & Regression Gates

- `python scripts/gloss_filter.py`: self-test assertions covering pure mirrors, partial overlaps, RT expansion echoes, gershayim edges, intra-maamar duplicates, and preserved *notarikon* / proclitic glosses.
- `python scripts/rashei_tevos_resolver.py` and `python scripts/repair_rashei_tevos.py --audit`: `0` unaccounted gershayim tokens, `0` corrupt expansions.
- `python scripts/validate_data.py`, `python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage post-merge --no-log`, and `python scripts/verify_docs.py`.
