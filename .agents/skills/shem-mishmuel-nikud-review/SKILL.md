---
name: shem-mishmuel-nikud-review
description: Stratified low-cost Flash subagent audit of imported Shem MiShmuel shards for genuine `source_nikud` errors, corpus-wide regex quantification, Dicta Nakdan cache inspection, and feeding systemic rules into `scripts/smlib/nikud_audit.py`, `scripts/repair_nikud_and_homographs.py`, and `local_db/` overrides. Activate whenever auditing vocalized corpus samples for nikud bugs or discovering new Rabbinic homograph traps after importing new sections.
---

# Shem MiShmuel Nikud Review & Pattern Discovery

## Purpose & When to Use

Use this skill to run fast, token-efficient quality audits on `source_nikud` across representative samples of *Shem MiShmuel* JSON shards (`data/maamarim/**/*.json`), quantify how widespread each discovered error pattern is across the entire corpus, diagnose why the 4-layer vocalization pipeline missed it, and route systemic fixes into deterministic SSOT morphological rules (`smlib.nikud_audit`), adaptive pattern sets (`adaptive_patterns_seed.json`), or unit-tested prefix-free declarative guardrails.

Activate this workflow:
- Immediately after importing and merging a new *Parsha* / *Moed* range (`--run-dir`).
- Before designing or expanding Layer 4 morphological rules in [nikud_audit.py](../../../scripts/smlib/nikud_audit.py) and [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py).
- Periodically across existing sections (`vayeshev`, `chanukah`, `miketz`, `vayigash`, `vayechi`, `shemos`, `vaeschanan`, etc.) to uncover remaining homograph, binyan, valency, *nisba*, suffix, or Aramaic vocalization traps.
- Note: Full-apparatus scholarly audits via [shem-mishmuel-citation-review](../shem-mishmuel-citation-review/SKILL.md) and [prepare_citation_review_packets.py](../../../scripts/prepare_citation_review_packets.py) project all span markers onto consonant-locked `source_nikud` and run [nikud_audit.py](../../../scripts/smlib/nikud_audit.py) (`scan_segment_nikud_defects`) deterministically; use `shem-mishmuel-nikud-review` when running dedicated fast Flash sweeps focused strictly on `source_nikud`.

---

## Step 0 — Run Zero-LLM Global Nikud & Cache Telemetry First

Before selecting manual sample shards, run [audit_corpus_health.py](../../../scripts/audit_corpus_health.py) (also invoked by `validate_data.py --report`) to surface **all** global corpus bigram vocalization outliers (`minority_bigram_outliers`) and identify any sections missing `local_db/nakdan_ktivmale_cache/<maamar_id>.json`:

```powershell
uv run python scripts/audit_corpus_health.py --report
```

Include high-signal outlier shards alongside your stratified sample below, and backfill missing Dicta Nakdan caches (`uv run python scripts/repair_nikud_and_homographs.py --fetch-dicta`) so Layer 4 `classify_morph_clash()` runs uniformly across 100% of sections.

## Step 1 — Stratified Corpus Sampling

Select a compact, representative sample of shards spanning sections and historical eras (`5670`–`5686`: pre-WWI Sochatchov, WWI Lodz, post-WWI Otwock), avoiding shards already manually audited in the current session.

1. Pick **5 evenly spaced shards per section** (or per `--run-dir` slice), targeting roughly `1,500–2,500` words per worker.
2. For oversized shards (`> 100 KB` or `> 1,000` words), instruct the reviewer to inspect only a bounded slice (for example, `segments[1..4]`) so each worker completes cleanly within low-cost Flash context limits.

---

## Step 2 — Low-Cost Parallel Flash Fan-Out

Dispatch read-only `research` subagents — one worker per section (or per 5-shard batch) in a **single turn**.

### Reusable Flash Reviewer Prompt Template

```text
You are a Rabbinic Hebrew & Chassidic nikud reviewer auditing a representative sample of 5 <SECTION> maamarim from Shem MiShmuel for genuine `source_nikud` errors and missed diplomatic `צ"ל` print typos.

Files to inspect (read ONLY the `source_nikud` and `typos` fields of each segment in these 5 files; do not read unrelated repo files; never spawn nested subagents or background commands, and never invoke interactive pagers):
1. `<ABS_PATH_1>`
2. `<ABS_PATH_2>`
3. `<ABS_PATH_3>`
4. `<ABS_PATH_4>`
5. `<ABS_PATH_5>`

What counts as a REAL nikud or print-typo error (report these):
- Wrong homograph / meaning (e.g., `בַּחֲזָקָה` legal presumption instead of adverbial `בְּחָזְקָה` "forcefully"; `כִּי בְּרֹעָה הוּא` instead of `בְּרָעָה הוּא`; `וְהָרַע לַעֲשׂוֹת` "and the evil" instead of *hifil* `וְהֵרַע לַעֲשׂוֹת`; `אַחֵר שֶׁ-`/`אַחֵר הַ-` instead of `אַחַר`; `בּוֹ קְדוֹשָׁה` instead of noun `קְדוּשָּׁה`; `בִּיוֵן` instead of `בְּיָוָן`; `מִתְאַוֶּה זוֹ` instead of `מִתַּאֲוָה זוֹ`; `חֲכָמָה` instead of `חָכְמָה`).
- Wrong binyan / voice / valency / participle vowel (e.g., passive *nifal* governing transitive `אֶת` like `יִסָּתְמוּ אֶת פִּיהֶם` -> `יִסְתְּמוּ אֶת` or `יִגָּמֵר אֶת` -> `יִגְמֹר אֶת`; *nifal* `לְהִדָּחוֹת` -> *hifil* `לְהַדְחוֹת`; spurious cholem on *hufal* participle `וּמוֹבְנֶה` -> `וּמוּבְנֶה`; impossible *hifil* patach on 4-radical *piel* participle `מַקְטְרִיגִים` -> `מְקַטְרִיגִים`; `מְקַבֵּיל` -> `מַקְבִּיל`).
- Wrong construct (*smichut*), singular *nisba* `-ִי`/`-ֵי`, infinitive `-וֹ`/`-וּ`, or `-וּת`/`-וֹת`/`-ֻיּוֹת` morphology (e.g., singular *nisba* adjective pointed `-ֵי` like `בִּלְבוּשׁ חוּמְרֵי מְאֹד` -> `חוּמְרִי מְאֹד`; infinitive construct + 3ms `-וֹ` after preposition pointed `-וּ` like `עַל הִתְרַחֲקוּ` -> `עַל הִתְרַחֲקוֹ`; parable introducer `וְכִמְשַׁל מֶלֶךְ שֶׁ-` -> `וּכְמָשָׁל מֶלֶךְ שֶׁ-`; construct plural `וַאֲחֵי` vs singular `וַאֲחִי`; abstract `-וּת` noun pointed `-וֹת` like `בְּגַס אוֹ בְּדַקּוֹת` -> `בְּדַקּוּת`; `-וּת` plural `כָּל הַגְלָיוֹת` -> `הַגָּלֻיּוֹת`).
- Wrong tense / person / gender / number agreement (`שֶׁיָּדַע וְיַשְׂכִּיל` / `ח"ו שֶׁיָּדַע` -> `שֶׁיֵּדַע`).
- Wrong `שׁ` vs `שׂ`, wrong proper noun / Aramaic vocalization, unvocalized word, phonological impossibility, or unmarked consonantal print slip (`וּבְסִים` -> diplomatic `צ"ל וּבָסִיס`, keeping original consonants in `source_nikud`).

What to IGNORE (do NOT report):
- Valid consonantal Piotrków plene/defective spellings (nikud is consonant-locked; never suggest adding/removing letters in `source_nikud`).
- Abbreviations (`ע"י`, `ומ"מ`, `בחי'`, `הי'`, `ז"ל`) and parenthetical daf locators (`(יח:)`).
- Minor stylistic variants (kamatz vs kamatz-katan `חָכְמָה`/`חׇכְמָה`, optional dagesh chazak on *ktiv malei* letters, cholem-malei vs cholem-chaser).

Return a concise Markdown table with columns:
`maamar_id | seg_index | current_nikud (with 2-4 word context) | suggested_nikud_or_tzal | error_class | brief_reason`
followed by a 3-bullet summary of the most recurring error patterns you saw.
```

---

## Step 3 — Quantify Corpus-Wide & Inspect Dicta Cache

Once the auditors return their findings:

1. **Measure Corpus-Wide Prevalence**: Run a read-only regex scan over `data/maamarim/**/*.json` (`source_nikud`) to count how many times each newly discovered pattern occurs across all shards (and sample 3 locations per pattern).
2. **Inspect the Dicta Nakdan Cache**: For every high-frequency or systemic error, inspect `local_db/nakdan_ktivmale_cache/<maamar_id>.json` (`raw_toks`, `opts`, `morph`) to determine which pipeline tier failed:
   - **Contextual valency / infinitive / *nisba* / binyan clash**: Solvable deterministically in the shared SSOT `smlib.nikud_audit.repair_contextual_morph_nikud_token()` backed by `adaptive_patterns_seed.json` and `AdaptiveLearningStore` (`nikud.suppressed_morph_rules`).
   - **Correct option already exists in `opts[1:]`**: Solvable via Layer 4 `classify_morph_clash()` in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py) or prefix-free declarative collocations in [rabbinic_nikud_rules.json](../../../local_db/rabbinic_nikud_rules.json).
   - **Single-option / OOV Piotrków spelling (`הַגְלָיוֹת`, `וּמוֹבְנֶה`, `מַקְטְרִיגִים`)**: Solvable via `repair_contextual_morph_nikud_token()`, `MODERN_DOUBLED_PAIRS`, or prefix-free [rabbinic_nikud_overrides.json](../../../local_db/rabbinic_nikud_overrides.json).

---

## Step 4 — Classify Fixes & Prevent Regressions

Route each confirmed pattern to the lowest-maintenance, highest-leverage fix layer (preferring general morphological/syntactic SSOT rules over one-off overrides):

1. **Shared SSOT Contextual Morphology Engine (`smlib.nikud_audit.repair_contextual_morph_nikud_token`)**: Add morphological/syntactic laws shared identically between `scan_segment_nikud_defects()` and `repair_nikud_and_homographs.apply_collocation_guardrails()`, backed by declarative adaptive pattern sets (`infinitive_governing_prepositions_he`, `deponent_niphal_roots_he`, `nisba_singular_adjective_stems_he`, `nisba_degree_or_break_followers_he`, `nisba_singular_noun_heads_he`) and `AdaptiveLearningStore` `nikud.suppressed_morph_rules`.
2. **Prefix-Free Declarative Guardrails ([rabbinic_nikud_rules.json](../../../local_db/rabbinic_nikud_rules.json))**: Add invariant Rabbinic expressions **only as prefix-free canonical stems** with `forbidden_pointed` regression traps so `nikud_audit.py` locks them permanently across future imports.
3. **Adaptive Contextual Override Sync & Print-Typo Routing (`detect_typos.py`)**: Route genuine 1-edit Piotrków consonantal slips (`וּבְסִים -> וּבָסִיס`, `הַמְפוֹרָשִׁים -> הַמְפָרְשִׁים`) into diplomatic `segments[].typos[]` (`צ״ל`) while keeping `source_nikud` 100% consonant-locked.

---

## Known High-Yield Rabbinic Trap Catalog

| Pattern / Current Bug | Correct Vocalization | Error Class | Recommended Fix Layer |
| --- | --- | --- | --- |
| `עַל הִתְרַחֲקוּ` / `בְּהִתְעוֹרְרוּ` | `עַל הִתְרַחֲקוֹ` / `בְּהִתְעוֹרְרוֹ` | *Hitpael* infinitive construct + 3ms `-וֹ` vs. 3pl `-וּ` | `nikud_audit.py` Law N1 (`infinitive_governing_prepositions_he`) |
| `יִסָּתְמוּ אֶת` / `יִגָּמֵר אֶת` | `יִסְתְּמוּ אֶת` / `יִגְמֹר אֶת` | Passive *nifal* future governing transitive `אֶת` | `nikud_audit.py` Law N2/N2b (`deponent_niphal_roots_he`) |
| `חוּמְרֵי מְאֹד` / `אוֹר אֱלֹקֵי מַמָּשׁ` | `חוּמְרִי מְאֹד` / `אוֹר אֱלֹקִי מַמָּשׁ` | Singular *nisba* `-ִי` adjective pointed as construct `-ֵי` | `nikud_audit.py` Law N3 (`nisba_singular_adjective_stems_he`) |
| `מַקְטְרִיגִים` | `מְקַטְרִיגִים` | 4-radical *piel* participle pointed with *hifil* `מַ-` | `nikud_audit.py` Law N4 + `rabbinic_nikud_overrides.json` |
| `וּמוֹבְנֶה` | `וּמוּבְנֶה` | Strong-root *hufal* participle pointed with cholem `מוֹ-` | `nikud_audit.py` Law N5 + `rabbinic_nikud_overrides.json` |
| `וּבְסִים חָזָק` | `צ״ל וּבָסִיס` (`typos[]`) | Final-mem vs. samech Piotrków print typo | Consonant-locked in `source_nikud`; diplomatic `typos[]` (`צ״ל`) |
| `כָּל הַגְלָיוֹת` | `כָּל הַגָּלֻיּוֹת` | `-וּת -> -ֻיּוֹת` plural noun morphology + article dagesh | `rabbinic_nikud_overrides.json` + `forbidden_pointed` trap |
| `וְהָרַע לַעֲשׂוֹת` | `וְהֵרַע לַעֲשׂוֹת` | *Hifil* 3ms past verb vs. definite noun `וְהָרַע` | `colloc_vehera_laasot` in `rabbinic_nikud_rules.json` |
| `וְכִמְשַׁל מֶלֶךְ שֶׁ-` | `וּכְמָשָׁל מֶלֶךְ שֶׁ-` | Parable clause introducer (`וּ` before `כְ` + absolute `מָשָׁל`) | `colloc_ukemashal_clause` in `rabbinic_nikud_rules.json` |
| `וַאֲחִי וּמִשְׁפַּחַת` | `וַאֲחֵי וּמִשְׁפַּחַת` | Construct plural `אֲחֵי` vs. construct singular `אֲחִי` | `colloc_vaachei_construct_pl` in `rabbinic_nikud_rules.json` |
| `נוֹשֶׁה בְּעַצְמוֹ בַּחֲזָקָה` | `בְּחָזְקָה` | Adverbial `בְּחָזְקָה` ("forcefully") vs. halachic `בַּחֲזָקָה` | `colloc_bechozkah_adverbial` in `rabbinic_nikud_rules.json` |
| `כִּי בְּרֹעָה הוּא` | `כִּי בְּרָעָה הוּא` | Uncited Exod. 32:22 allusion `בְּרָעָה הוּא` vs. `בְּרֹעָה` | `colloc_beraah_hu` in `rabbinic_nikud_rules.json` |
| `בְּגַס אוֹ בְּדַקּוֹת` | `בְּדַקּוּת` | Abstract `-וּת` noun (`דַּקּוּת`) vs. fem. plural `-וֹת` | `colloc_bedakut_abstract` in `rabbinic_nikud_rules.json` |
| `שֶׁעָשׂוּ` (Esau) | `שֶׁעֵשָׂו` | Proper noun vs. 3pl verb | Layer 4 intra-maamar proper-noun consistency |
| `מְקַבֵּיל` / `מִקְּבִילִין` | `מַקְבִּיל` / `מַקְבִּילִין` | Illegal `keepktivmale` *tsere-yod* / garbled *hifil* | Layer 4 Rule 10 (*tsere-yod* vs *chirik-yod*) |
| `הָעֵדֶר` (lack/absence) | `הֶעְדֵּר` | Construct/abs noun homograph | Collocation / Layer 4 before un-prefixed noun |
| `קִדּוּשֵׁי עֶלְיוֹן` | `קְדוֹשֵׁי עֶלְיוֹן` | Noun vs. construct adjective idiom | Deterministic Rabbinic idiom guardrail |
| `לְהִדָּחוֹת` (`הַחִיצוֹנִים` / `אֶת`) | `לְהַדְחוֹת` | Passive *nifal* vs. active *hifil* | Layer 4 Rule 1b (active/passive transitivity) |
| `כֹּחוֹת חִיצוֹנִיּוּת` / `בַפְּנִימִיּוֹת` | `חִיצוֹנִיּוֹת` / `פְּנִימִיּוּת` | Reverse `-וּת`/`-וֹת` number/POS | Layer 4 Rule 8b (plural noun/adj agreement) |
| `שֶׁכְּלִי` (`עִנְיָן` / `פְּגָם`) | `שִׂכְלִי` | `שׁ`/`שׂ` flip ("vessel" vs. "intellectual") | `colloc_sichli` in `rabbinic_nikud_rules.json` |
| `וּכְעִנְיָן` (before complement) | `וּכְעִנְיַן` | Construct vs. absolute state | `colloc_keinyan_construct` in `rabbinic_nikud_rules.json` |
| `שְׁמָהּ` ("there", e.g., `הרמב"ן שמה`) | `שָׁמָּה` | Feminine suffix vs. locative adverb | `colloc_shammah_there` in `rabbinic_nikud_rules.json` |
| `סוּר מְרַע`, `עָשָׂה טוֹב` | `סוּר מֵרָע`, `עֲשֵׂה טוֹב` | Short uncited 2-word *Psalms* 34:15 idiom | `build_shadow_idiom_index` + `overlay_shadow_idioms` |
| `בְּהִתְחַזְּקוּ בִּקְדוּשָּׁה` | `בְּהִתְחַזְּקוֹ` | Hitpael infinitive construct + 3ms `-וֹ` vs. 3pl `-וּ` | `nikud_audit` Law N1 (`_HITPAEL_INF_U_RE`) |
| `שֶׁהַנֶּפֶשׁ נִתְפַּעַלְתְּ וּמְהַלֶּלֶת` | `נִתְפַּעֶלֶת` | 3fs participle coordinated in feminine clause vs. 2fs past `-ְתְּ` | `nikud_audit` Law N10 |
| `דִּכְשֶׁהֻאֲדַם מְקַבֵּל` | `דִּכְשֶׁהָאָדָם` | 3-letter proclitic (`דכש-`/`שכש-`) + definite `הָאָדָם` | `_TRIPLE_PROCLITICS` + Structural 3 |
| `חָשְׁבוּ שְׁמָהּ' הָיְתָה זֹאת` | `שֶׁמֵּה'` | Proclitic `שֶׁמֵּ-` + Tetragrammaton `ה'` vs. `*שְׁמָהּ'` | Structural 3b Divine-Name geresh |
| `יָבוֹא אֵלֶי' הַנָּבִיא` | `אֵלִיָּ' הַנָּבִיא` | Geresh-truncated `אֵלִיָּהוּ` before `הנביא`/`ומשיח` vs. `אֵלֶיהָ` | Structural 3b Elijah geresh |
