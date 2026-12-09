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

---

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

Dispatch read-only `research` subagents pinned to `Model: "flash"` — one worker per section (or per 5-shard batch) in a **single turn** with zero polling (`schedule()` is prohibited). If fanning out across `>= 4` batches, prefer `run_workflow` via [run_batch_wave.py](../../shem-mishmuel-pipeline/scripts/run_batch_wave.py) so completions wake the coordinator once per wave.

### Reusable Flash Reviewer Prompt Template

```text
You are a Rabbinic Hebrew & Chassidic nikud reviewer auditing a representative sample of 5 <SECTION> maamarim from Shem MiShmuel for genuine `source_nikud` errors.

Files to inspect (read ONLY the `source_nikud` fields of each segment in these 5 files; do not read unrelated repo files):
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

1. **General Layer 4 Morph-Clash Rules (`classify_morph_clash`)**: Add syntactic/morphological detectors in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py) (e.g. passive-vs-active *nifal*/*hifil* before `אֶת` or definite objects, illegal `keepktivmale` *tsere-yod* `ֵי` vs *chirik-yod* `ִי`, reverse `-וּת`/`-וֹת` number agreement, demonstrative gender/POS agreement, coordinated verb tense parallelism, intra-segment/intra-maamar lemma consistency).
2. **Deterministic Collocation & Idiom Guardrails (`apply_collocation_guardrails`)**: Fix invariant Rabbinic expressions where one reading is virtually always right (`קְדוֹשֵׁי עֶלְיוֹן`, `בְּרִית הַמָּעוֹר`, `הַמְפָרְשִׁים`, `הֱוֵי עַז`, `יְדוּעִין`, `הַמְשֵׁל וָפַחַד`, `רַבֵּינוּ בַּחְיֵי`, `הָרְשִׁימוּ`, `שֶׁבַּאֲשֶׁר`).
3. **Lexicon Hinting & Overrides**: Update `MODERN_DOUBLED_PAIRS` in [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py), [rabbinic_nikud_overrides.json](../../../local_db/rabbinic_nikud_overrides.json), or [nikud_contextual_overrides.json](../../../local_db/nikud_contextual_overrides.json) for OOV loanwords, proper nouns, and context-specific exceptions.
4. **Sefaria Overlay & Phonotactic Validation**: Fix proclitic alignment in `overlay_sefaria_citations()` and add automated phonotactic/consistency checks (e.g. flagging unpointed medial consonants when a fully vocalized alternative exists).
5. **Regression Tests & Engineering Notes**: Add offline unit tests in `tests/python/`, run the full `uv` verification suite (`ruff check`, `ty check`, `pytest -n auto`, `unittest`, `python -O -m unittest`, `verify_docs.py`), and update `docs/engineering-fixes/` before committing code/docs separately from `data/`.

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
