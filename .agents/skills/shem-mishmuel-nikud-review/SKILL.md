---
name: shem-mishmuel-nikud-review
description: Stratified low-cost Flash subagent audit of imported Shem MiShmuel shards for genuine `source_nikud` errors, corpus-wide regex quantification, Dicta Nakdan cache inspection, and feeding systemic rules into `scripts/repair_nikud_and_homographs.py` and `local_db/` overrides. Activate whenever auditing vocalized corpus samples for nikud bugs or discovering new Rabbinic homograph traps after importing new sections.
---

# Shem MiShmuel Nikud Review & Pattern Discovery

## Purpose & When to Use

Use this skill to run fast, token-efficient quality audits on `source_nikud` across representative samples of *Shem MiShmuel* JSON shards (`data/maamarim/**/*.json`), quantify how widespread each discovered error pattern is across the entire corpus, diagnose why the 4-layer vocalization pipeline missed it, and route systemic fixes into deterministic rules or unit-tested overrides.

Activate this workflow:
- Immediately after importing and merging a new *Parsha* / *Moed* range (`--run-dir`).
- Before designing or expanding Layer 4 morphological rules in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py).
- Periodically across existing sections (`vayeshev`, `chanukah`, `miketz`, etc.) to uncover remaining homograph, binyan, suffix, or Aramaic vocalization traps.
- Note: Full-apparatus scholarly audits via [shem-mishmuel-citation-review](../shem-mishmuel-citation-review/SKILL.md) and [prepare_citation_review_packets.py](../../../scripts/prepare_citation_review_packets.py) now also project all span markers onto consonant-locked `source_nikud` and run [nikud_audit.py](../../../scripts/smlib/nikud_audit.py) (`scan_segment_nikud_defects`) deterministically; use `shem-mishmuel-nikud-review` when running dedicated fast Flash sweeps focused strictly on `source_nikud`.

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

Example selection snippet (Windows PowerShell + `uv`):

```powershell
@'
import json
from pathlib import Path

skip = set()
for sec in ["chanukah", "miketz", "vayeshev"]:
    files = [f for f in sorted(Path(f"data/maamarim/{sec}").glob("*.json")) if f.stem not in skip]
    idxs = [int(round(i * (len(files) - 1) / 4)) for i in range(5)] if len(files) >= 5 else list(range(len(files)))
    print(f"=== {sec} ===")
    for idx in idxs:
        f = files[idx]
        d = json.loads(f.read_text(encoding="utf-8"))
        wc = sum(len(s.get("source_nikud", "").split()) for s in d.get("segments", []))
        print(f"  {f.as_posix()} | {f.stat().st_size // 1024}KB | {len(d['segments'])} segs | {wc} words")
'@ | uv run python -
```

---

## Step 2 — Low-Cost Parallel Flash Fan-Out

Dispatch read-only `research` subagents pinned to `Model: "flash"` — one worker per section (or per 5-shard batch) in a **single turn** paired with a one-shot conditional `schedule(DurationSeconds=180, TimerCondition="any", Prompt="Watchdog: check nikud-review workers")` watchdog timer (no recurring polling loops; kill and respawn if a worker stalls). If fanning out across `>= 4` batches, prefer `run_workflow` via [run_batch_wave.py](../../shem-mishmuel-pipeline/scripts/run_batch_wave.py) (which enforces `worker_timeout_s=420`) so completions wake the coordinator once per wave.

### Reusable Flash Reviewer Prompt Template

```text
You are a Rabbinic Hebrew & Chassidic nikud reviewer auditing a representative sample of 5 <SECTION> maamarim from Shem MiShmuel for genuine `source_nikud` errors.

Files to inspect (read ONLY the `source_nikud` fields of each segment in these 5 files; do not read unrelated repo files; never spawn nested subagents or background commands, and never invoke interactive pagers):
1. `<ABS_PATH_1>`
2. `<ABS_PATH_2>`
3. `<ABS_PATH_3>`
4. `<ABS_PATH_4>`
5. `<ABS_PATH_5>`

What counts as a REAL nikud error (report these):
- Wrong homograph / meaning (e.g., `בִּיוֵן` "mire" instead of `בְּיָוָן` "in Greece"; `מְקַבֵּיל` instead of `מַקְבִּיל`; `מִתְאַוֶּה זוֹ` instead of `מִתַּאֲוָה זוֹ`; `חֲכָמָה` instead of `חָכְמָה`).
- Wrong binyan / voice (e.g., *nifal* `לְהִדָּחוֹת` instead of active *hifil* `לְהַדְחוֹת`; passive/active flip).
- Wrong POS / noun-vs-verb / suffix clash (e.g., `הֶכְנֵיעָם` instead of `הִכְנִיעָם`; `-וֹ` possessive vs `-וּ` 3pl verb like `סִפְּרוֹ` vs `סִפְּרוּ`; `-ָם` vs `-ִים`).
- Wrong tense / person / gender / number agreement (e.g., `שֶׁיָּדַע וְיַשְׂכִּיל` -> `שֶׁיֵּדַע`).
- Wrong `שׁ` vs `שׂ`, wrong proper noun / Aramaic vocalization, or broken syllable/unpointed medial consonant (`שֶׁכְּפַאן` -> `שֶׁכְּפָאָן`).

What to IGNORE (do NOT report):
- Consonantal Piotrków spellings (nikud is consonant-locked; never suggest adding/removing letters).
- Abbreviations (`ע"י`, `ומ"מ`, `בחי'`, `הי'`, `ז"ל`).
- Minor stylistic variants (kamatz vs kamatz-katan `חָכְמָה`/`חׇכְמָה`, optional dagesh chazak on *ktiv malei* letters, cholem-malei vs cholem-chaser).

Reviewer Span-Verification Discipline:
- When auditing character offsets (`quote_spans`, `diyuk_span`, `source_anchor`) in pointed Hebrew, never estimate or count Unicode nikud codepoints mentally; always verify slices programmatically in Python before reporting an out-of-bounds or mid-word offset bug.

Return a concise Markdown table with columns:
`maamar_id | seg_index | current_nikud (with 2-4 word context) | suggested_nikud | error_class | brief_reason`
followed by a 3-bullet summary of the most recurring error patterns you saw.
```

---

## Step 3 — Quantify Corpus-Wide & Inspect Dicta Cache

Once the Flash auditors return their findings:

1. **Measure Corpus-Wide Prevalence**: Run a read-only regex scan over `data/maamarim/**/*.json` (`source_nikud`) to count how many times each newly discovered pattern occurs across all shards (and sample 3 locations per pattern).
2. **Inspect the Dicta Nakdan Cache**: For every high-frequency or systemic error, inspect `local_db/nakdan_ktivmale_cache/<maamar_id>.json` (`raw_toks`, `opts`, `morph`) to determine which pipeline tier failed:
   - **Correct option already exists in `opts[1:]`**: Solvable deterministically or via a Layer 4 `classify_morph_clash()` rule + `flash` disambiguation in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py).
   - **Single-option / OOV Piotrków spelling (e.g. `הַפַּלְסוֹפִים`)**: Solvable via `MODERN_DOUBLED_PAIRS` hinting + `--fetch-dicta` refresh or [rabbinic_nikud_overrides.json](../../../local_db/rabbinic_nikud_overrides.json).
   - **Quoted text already in Sefaria/SQLite**: Check whether `overlay_sefaria_citations()` skipped the token due to proclitics (`ש-`/`ד-`/`ו-`/`מ-`/`ב-`/`כ-`/`ל-`) or citation misalignment.

---

## Step 4 — Classify Fixes & Prevent Regressions

Route each confirmed pattern to the lowest-maintenance, highest-leverage fix layer (preferring general morphological/syntactic rules over one-off overrides):

1. **General Layer 4 Morph-Clash Rules (`classify_morph_clash`)**: Add syntactic/morphological detectors in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py) (e.g. passive-vs-active *nifal*/*hifil* before `אֶת` or definite objects, illegal `keepktivmale` *tsere-yod* `ֵי` vs *chirik-yod* `ִי`, reverse `-וּת`/`-וֹת` number agreement, demonstrative gender/POS agreement, coordinated verb tense parallelism, intra-segment/intra-maamar lemma consistency). Track rule precision via `AdaptiveLearningStore` (`nikud.suppressed_morph_rules` automatically suppresses noisy rules).
2. **Prefix-Free Declarative Guardrails ([rabbinic_nikud_rules.json](../../../local_db/rabbinic_nikud_rules.json))**: Add invariant Rabbinic expressions **only as prefix-free canonical stems** in `local_db/rabbinic_nikud_rules.json` (never imperative `if`-chains or manually prefixed copies in Python). `smlib.hebrew_norm` handles proclitic expansion and consonant-locked vocalization (`point_proclitic_prefix`) automatically, and load-time validation guarantees `strip_diacritics(target_pointed) == strip_diacritics(stem)`.
3. **Adaptive Contextual Override Sync & Lexicon Hinting**: Persist context-specific homograph resolutions in [nikud_contextual_overrides.json](../../../local_db/nikud_contextual_overrides.json), then run `uv run python scripts/smlib/adaptive_learning.py --sync-nikud-overrides` so recurring consonant-locked patterns (`>= 2` distinct maamarim, `>= 95%` corpus agreement) auto-promote into transferable `nikud.learned_bigram_overrides` rules for future parshiyos. Use `MODERN_DOUBLED_PAIRS` (canonical base stems) and [rabbinic_nikud_overrides.json](../../../local_db/rabbinic_nikud_overrides.json) only for OOV/loanword stems. Keep `min_count=1` on phonology-guarded `nikud.learned_malformed_repairs` (paired with the `0.04` demotion hysteresis band on multi-observation rules), and whenever `nikud_contextual_overrides.json`, `rabbinic_nikud_overrides.json`, or `rabbinic_nikud_rules.json` is cleaned or updated, always replay `repair_nikud_and_homographs.py --apply` onto affected `data/maamarim/` shards in a separate **data** commit so compiled shards never drift from `local_db/`.
4. **Auto-Route Consonant-Locked Print Variants into Step 6D (`detect_typos.py`)**: Never silently drop 1-edit `ו`/`י` or adjacent-letter consonant variants (`הַמְפוֹרָשִׁים` -> `הַמְפָרְשִׁים`) found during nikud audits. Route them via `audit_corpus_health.route_nikud_consonant_mismatches_to_typo_queue()` into `local_db/nikud_routed_typo_candidates.json` so Strategy J in `detect_typos.py --scan` annotates them diplomatically (`צ״ל`).
5. **Stop-the-Line Red-Flag Pause & Regression Tests**: Whenever a sample audit or import reveals multiple similar vocalization errors (`>= 3` occurrences of the same homograph/binyan/proclitic failure), pause downstream corpus merges, trace the root cause in Dicta cache / `nikud_aligner.py` / `repair_nikud_and_homographs.py`, fix the systemic rule + add offline unit tests in `tests/python/`, rerun the vocalization/repair task cleanly, run the full `uv` verification suite (`ruff check`, `ty check --python-platform linux/win32`, `pytest -n auto`, `uv run python -O -m pytest -n auto`, `python -O -m unittest discover -s tests/python -t tests`, `verify_docs.py`), update `docs/engineering-fixes/`, and record any newly discovered Sefaria vocalization/orthography traps in [docs/reports/sefaria-improvement-opportunities.md](../../../docs/reports/sefaria-improvement-opportunities.md) before committing code/docs separately from `data/`/`local_db/`.
6. **Consensus 2-Word Canonical Idiom Overlay (`build_shadow_idiom_index`, `overlay_shadow_idioms`)**: Short 2-word Biblical/Siddur idioms below 3-gram shingle thresholds (`סוּר מֵרָע`, `עֲשֵׂה טוֹב` from *Psalms* 34:15) are vocalized deterministically via unanimous/`>= 85%` Tier 1–2 bigrams in `repair_nikud_and_homographs.py` after maqaf (`U+05BE`) and leading-proclitic normalization.

---

## Known High-Yield Rabbinic Trap Catalog

Findings verified across the initial 15-shard stratified audit (`69` errors across `chanukah`, `vayeshev`, `miketz`) and quantified corpus-wide (`210` shards):

| Pattern / Current Bug | Correct Vocalization | Error Class | Observed Corpus Count | Recommended Fix Layer |
| --- | --- | --- | :---: | --- |
| `שֶׁעָשׂוּ` (Esau) | `שֶׁעֵשָׂו` | Proper noun vs. 3pl verb | `29` | Layer 4 intra-maamar proper-noun consistency + contextual triage |
| `מְקַבֵּיל` / `מִקְּבִילִין` | `מַקְבִּיל` / `מַקְבִּילִין` | Illegal `keepktivmale` *tsere-yod* / garbled *hifil* | `25` + `5` | Layer 4 Rule 10 (*tsere-yod* vs *chirik-yod*) + collocation (`לְ-`/`לְעוּמַּת`/`נֶגֶד`) |
| `הָעֵדֶר` (lack/absence) | `הֶעְדֵּר` | Construct/abs noun homograph | `17` | Collocation / Layer 4 before un-prefixed noun (`הֶעְדֵּר הֲכָנָה`) |
| `קִדּוּשֵׁי עֶלְיוֹן` | `קְדוֹשֵׁי עֶלְיוֹן` | Noun vs. construct adjective idiom | `14` | Deterministic Rabbinic idiom guardrail |
| `לְהִדָּחוֹת` (`הַחִיצוֹנִים` / `אֶת`) | `לְהַדְחוֹת` | Passive *nifal* vs. active *hifil* | `11` | Layer 4 Rule 1b (active/passive transitivity before `אֶת` or definite obj) |
| `שֶׁבְּאָשֵׁר` (since/inasmuch) | `שֶׁבַּאֲשֶׁר` | Proper noun vs. conjunction | `8` | Deterministic Rabbinic idiom / clause-initial conjunction check |
| `הַמְפוֹרָשִׁים` | `צ״ל הַמְפָרְשִׁים` (typo) | Piotrków `ו`-insertion print variant vs. *piel* participle | `7` | Consonant-locked in `source_nikud`; route to Step 6D typo marking (`צ״ל`), never drop `ו` in nikud |
| `בְּרִית הַמְעֻוָּר` | `בְּרִית הַמָּעוֹר` | *Sefer Yetzirah* idiom homograph | `7` | Deterministic idiom guardrail (`בְּרִית הַמָּעוֹר`) |
| `כֹּחוֹת חִיצוֹנִיּוּת` / `בַפְּנִימִיּוֹת` | `חִיצוֹנִיּוֹת` / `פְּנִימִיּוּת` | Reverse `-וּת`/`-וֹת` number/POS | `7` + `1` | Layer 4 Rule 8b (plural noun/adj agreement vs. singular abstract) |
| `הָוֵי עֹז` | `הֱוֵי עַז` | *Avot* 5:20 Aramaic/adjective homograph | `4` | Deterministic citation/idiom guardrail + Sefaria overlay |
| `יִדּוּעִין` | `יְדוּעִין` | Broken *qal* passive participle | `4` | Deterministic Rabbinic morphology override |
| `פַּלְסוֹפ` (`הַפַּלְסוֹפִים`) | `פִּלְסוֹפִים` / `פִלְסוֹפִים` | OOV defective loanword | `4` | `MODERN_DOUBLED_PAIRS` + `rabbinic_nikud_overrides.json` |
| `הַמָּן` (Haman) | `הָמָן` | Proper noun vs. manna | `4` | Layer 4 proper-noun / Purim-collocation guardrail (`גְּזֵירַת`/`יְמֵי`) |
| `לְאָחִיו` / `וְאָחִיו` (plural) | `לְאֶחָיו` / `וְאֶחָיו` | Singular vs. plural `-ָיו` suffix | `4` | Layer 4 context / `אֶחָיו` plural agreement |
| `-וֹ` vs. `-וּ` (`מַה פָּשְׁעוּ`, `הֶפְכּוֹ`, `קָצוּ`, `סִפְּרוֹ`) | `פִּשְׁעוֹ`, `הָפְכוּ`, `קִצּוֹ`, `סִפְּרוּ` | Noun possessive vs. 3pl verb | `4` | Layer 4 Rule 14 (`-וֹ`/`-וּ` verb vs. possessive clash) |
| `הֶ...ֵי...ם` (`הֶכְנֵיעָם`, `הֶשֵּׂיאָם`) | `הִכְנִיעָם`, `הִשִּׂיאָם` | Illegal *hifil* *segol*-*tsere-yod* | `3` | Layer 4 Rule 10 (illegal *tsere-yod* noun vs. *hifil* verb) |
| `הִרְשִׁימוּ` | `הָרְשִׁימוּ` | *Hifil* 3pl verb vs. Kabbalistic noun `רְשִׁימוּ` | `2` | Layer 4 / Kabbalistic lexicon (`הָרְשִׁימוּ`) |
| `שֶׁכְּלִי` (`עִנְיָן` / `פְּגָם`) | `שִׂכְלִי` | `שׁ`/`שׂ` flip ("vessel" vs. "intellectual") | `2` | Layer 4 Rule 9b refinement (allow `שֶׁ-` prefix flip when `שׂ` stem exists) |
| `הַמָּשָׁל וָפַחַד` | `הַמְשֵׁל וָפַחַד` | Job 25:2 noun vs. *hifil* inf. abs. | `2` | Sefaria overlay / idiom guardrail |
| `רַבֵּינוּ בְּחַיֵּי` | `רַבֵּינוּ בַּחְיֵי` | Proper noun (Rabbeinu Bachya) | `2` | Proper noun collocation guardrail |
| `בִּיוֵן` (`הָיָ' בִּיוֵן`) | `בְּיָוָן` | Mire vs. Greece | `1` | Layer 4 Rule 13 (intra-segment lemma consistency) + `MODERN_DOUBLED_PAIRS` |
| `אַתֶּם` ("with them") | `אִתָּם` | 2pl pronoun vs. prep + 3pl suffix | Sampled (`2` in 1 seg) | Layer 4 Rule 14 (pronoun vs. prep+suffix against 3pl verbs) |
| `וּכְעִנְיָן` (before complement) | `וּכְעִנְיַן` | Construct vs. absolute state | `72` | `colloc_keinyan_construct` in `rabbinic_nikud_rules.json` |
| `לְגַלּוֹת` (noun "exile") | `לְגָלוּת` | Infinitive vs. prep + noun | `29` | Contextual homograph review / collocation |
| `שְׁמָהּ` ("there", e.g., `הרמב"ן שמה`) | `שָׁמָּה` | Feminine suffix vs. locative adverb | `24` | `colloc_shammah_there` in `rabbinic_nikud_rules.json` (preserving valid `לִשְׁמָהּ`) |
| `דֻּומְיָא` / `וּמֵאֻנִּין` / `יַמִּינָא` | `דּוּמְיָא` / `וּמָאנִין` / `יְמִינָא` | Aramaic vocalization & Zohar terms | `20` | `colloc_dumya_aramaic`, `colloc_manin_aramaic`, `colloc_yemina_aramaic` |
| `עֲבֵרָה` (`נתמלא עברה`) | `עֶבְרָה` | Sin vs. wrath/anger | `15` | `colloc_evrah_wrath` in `rabbinic_nikud_rules.json` |
| `פֵּירוֹת` (`שבע פרות`) | `פָּרוֹת` | Fruits vs. cows | `14` | `colloc_parot_cows` in `rabbinic_nikud_rules.json` |
| `הִשְׁפַּעְתָּ` (`זמן השפעת...`) | `הַשְׁפָּעַת` | 2ms past verb vs. construct noun | `6` | `colloc_hashpaat_construct` in `rabbinic_nikud_rules.json` |
| `שֶׁלְּיַמַּת` / `בְּשֶׁלְּיַמַּת` | `שְׁלֵימַת` / `בִּשְׁלֵימַת` | Garbled defective `שלימת` | `6` | `colloc_sheleimas` (`allow_proclitics: true`) |
| `פְּרִי הֶחָג` | `פָּרֵי הֶחָג` | Fruit vs. bulls of Sukkot | `5` | `colloc_parei_hachag` in `rabbinic_nikud_rules.json` |
| `שֶׁפֹּעַל` (`מה שפעל`) | `שֶׁפָּעַל` | Noun vs. 3ms past verb | `5` | `colloc_shepaal_verb` in `rabbinic_nikud_rules.json` |
| `בְּרָגֶשׁ אַהֲבָה` | `בְּרֶגֶשׁ אַהֲבָה` | Construct noun state | `8` | `colloc_beregesh_construct` in `rabbinic_nikud_rules.json` |
| `שָׂמַנִי` (`שְׁמֵנִי`), `וַיִּשְׁכְּרוּ` (`וְיִשְׂכְּרוּ`), `מִלִּבָּן` (`מִלָּבָן`) | `שָׂמַנִי`, `וַיִּשְׁכְּרוּ`, `מִלִּבָּן` | Biblical/Chazal homographs | `12` | `colloc_samani_placed`, `colloc_vayishkeru`, `colloc_millibban` |
| `יִחְיֶ' אוֹתוֹ`, `הֲדָחָה אֶת` / `שֶׁהֲדָחָה אֶת` | `יְחַיֶּ' אוֹתוֹ`, `הִדְחָה אֶת` / `שֶׁהִדְחָה אֶת` | Direct-object transitive Piel/Hifil before `את`/`אותו` | `4` | `colloc_yechayeh_abbr_trans`, `colloc_hidchah_trans` (prefix-free + geresh preservation) |
| `בּוֹאוּ נֵרְדְּ` | `בּוֹאוּ נֵרֵד` | Cohortative 1pl following `בואו` | `2` | `colloc_nered_cohortative` (`match_proclitics: true`) |
| `סוּר מְרַע`, `עָשָׂה טוֹב` | `סוּר מֵרָע`, `עֲשֵׂה טוֹב` | Short uncited 2-word *Psalms* 34:15 idiom below 3-gram shingle threshold | `23` | `build_shadow_idiom_index` + `overlay_shadow_idioms` |
