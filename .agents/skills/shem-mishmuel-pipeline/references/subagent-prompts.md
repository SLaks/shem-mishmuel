# Token-Efficient Subagent Prompt Templates (3-Turn Budget)

Every worker subagent follows a strict **3-turn execution contract**:
1. **Turn 1**: Single `read_file` call on the assigned `<IN_FILE>` (all inputs are packed `< 44,800` bytes).
2. **Turn 2**: Single `write_file` call producing the complete `<OUT_FILE>` JSON array.
3. **Turn 3**: Run `uv run python scripts/validate_batch.py --kind <KIND> --in <IN_FILE> --out <OUT_FILE>` in one command, send a **1-line** `send_message` confirmation (`"Wrote <OUT_FILE> (<N> items)"`), and end with `"Done."`.

> **Mandatory Anti-Exploration, Anti-Hang & Red-Flag Rules (Include in Every Worker Prompt):**  
> *"Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than your assigned `<IN_FILE>`. Do NOT write inline Python checks; run ONLY `uv run python scripts/validate_batch.py`. Never invoke interactive pagers (always `git --no-pager`); pass `WaitMsBeforeAsync: 10000` and `NotificationTimeoutSeconds: 60` on any shell command; never spawn nested subagents or leave background commands running. If `<IN_FILE>` contains systematic/repeated structural errors or corrupted items across multiple entries, STOP instead of inventing placeholder outputs and report the pattern (`status: "red_flag"` in `run_batch_wave` or via `send_message`)."*

---

## 1. Chapter Splitter (`Model: "flash"`, `--kind split`)

```text
Split multi-segment Sefaria chapters in `<IN_FILE>` into coherent standalone maamarim and write the JSON array to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Read `<IN_FILE>` once. Each element has `k`, `body_start`, `last_seg`, `proposed`, and `segs` (`[seg_index, bold_prefix, preview]`).
- Partition `body_start..last_seg` with zero gaps and zero overlaps (`groups[0][0] == body_start`, `groups[i][0] == groups[i-1][1]+1`, `groups[-1][1] == last_seg`).
- Keep `proposed` groups unless continuity markers (`ונראה`, `והנה`, `ובזה`, `מעתה`, `לכן`) prove two segments belong to the same discourse, or a clear fresh topic/verse/citation opens a new maamar.

Golden 1-item output format:
[
  {"k": "vayeshev:3", "groups": [[2, 4], [5, 7]]}
]

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind split --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 2. Option C Full Author (`Model: "inherit"`, `--kind option_c`)

```text
Author v2.0 Option C metadata, per-paragraph `step` summaries, and surgical `gl` glosses for `<IN_FILE>` and write the JSON array to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Pure Rabbinic Hebrew ONLY (zero ASCII letters, zero markdown).
- `hdr`, `sub`, `mavo`, `tops`, `step`, `sub_steps[]`, and `gl[][1]` MUST be completely UNPOINTED (zero nikud U+0591-U+05C7).
- NEVER emit `b`, `w`, `biur_he`, or `elucidation_woven_he`.
- Header-only seg (`hdr_only: true`): emit `{"s": 1, "r": "year_header", "rk": []}`.
- Body seg: emit `step` (4-12 unpointed words, distinct from source), `r` (`opening_quote|kushya|mashal|yesod|diyuk|development|tirutz|avodah_application|chasima`), `rk` (kushya labels resolved), and 0-2 surgical `gl` (`[verbatim_phrase_from_raw, 3-15_word_unpointed_gloss]`) ONLY for genuinely non-obvious Aramaic, Kabbalistic, rare loanword, or cryptic lomdic terms (`0` glosses is expected on straightforward segments). NEVER gloss `rashei_tevos` abbreviations (already expanded automatically!), NEVER start/end `gl` with a gershayim acronym, NEVER gloss plain Hebrew, famous verses/Avot, text-self-explained phrases, or duplicate phrases in the same maamar.
- If input seg has `subs` (`N >= 2`), emit `sub_steps` with exact length `N`. If input seg has `toks` and you emit `splits` (strictly ascending int word indexes), `sub_steps` MUST have length `len(splits) + 1`.
- By default `c_pars` is omitted (parallels run later via Step 6A `parallel_retriever.py`); ONLY if non-empty `c_pars` is present, select 1-4 `iyun` (`gq` required) and 1-6 `ayen_od` (`note` required) using ONLY `cid`/`sref` from `c_pars`.

Golden 1-item output format:
[
  {
    "id": "vayeshev-5672-02",
    "hdr": "הבדל שתי הישיבות של יעקב אבינו ושורש מכירת יוסף",
    "sub": "מן השלווה הפרטית אל השפעת הכלל",
    "mavo": {
      "oa": {"label_he": "בראשית ל״ז:א׳", "sref": "Genesis 37:1"},
      "sum": "המאמר פותח בקושיית רש״י מדוע ביקש יעקב לישב בשלווה ומבאר שני אופני שלמות בעבודת הצדיקים.",
      "k": [{"lbl": "קושיא א׳", "q": "מדוע נמנעה מיעקב השלווה שביקש לעבוד עבודתו במנוחה?", "in": 2, "out": [3]}],
      "yesod": {"st": "שלימות האדם בעולם הזה אינה מנוחה לעצמו אלא העלאת ניצוצות הקדושה מתוך הבירורים.", "roots": ["תורת סוכטשוב", "תורת מהר\"ל"]},
      "avodah": "לקבל את טרדות היום יום כחלק מן העבודה הפנימית לברר ולהעלות את חלקי הטוב."
    },
    "segs": [
      {"s": 1, "r": "year_header", "rk": []},
      {"s": 2, "r": "kushya", "rk": [], "step": "פתיחת הקושיא בישיבת יעקב בשלווה וטעם קפיצת רוגזו של יוסף", "sub_steps": ["הצגת שאלת רש״י על בקשת השלווה", "הקשר בין רצון השלווה לצער יוסף"], "gl": [["לנוקבא דתהומא רבה", "כינוי בזוהר לעומק התהום שבו נדחים כוחות הטומאה"]]}
    ],
    "tops": [{"term": "ביקש יעקב לישב בשלוה", "facet": "yosf_and_shvatim", "segs": [2], "ang": "הבירור מתוך המניעות"}]
  }
]

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind option_c --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 3. Option C `delta_gloss` Author (`Model: "flash"`, `--kind option_c`)

```text
Author concise unpointed marginal `step` / `sub_steps` summaries and 0-2 surgical `gl` glosses ONLY for genuinely non-obvious terms in `delta_gloss` segments in `<IN_FILE>`, writing the JSON array to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Read `<IN_FILE>` once. Output ONLY `id` and `segs` for every body segment in `<IN_FILE>`.
- NEVER emit `b`, `w`, `biur_he`, `elucidation_woven_he`, `mavo`, `hdr`, or `tops`.
- Every `step`, `sub_steps[]`, and `gl[][1]` MUST be 4-12 words (3-15 for gloss), completely UNPOINTED Hebrew (zero nikud, zero ASCII), and distinct from source text.
- If input seg has `subs` (`N >= 2`), `sub_steps` MUST have exact length `N`, each summarizing its specific sub-paragraph.
- `gl` phrase `gl[i][0]` MUST be an exact verbatim substring of that segment's text (`0` glosses is default when nothing is genuinely non-obvious). NEVER mirror `rashei_tevos` abbreviations, NEVER start/end `gl` with a gershayim acronym, and NEVER gloss plain Hebrew, famous verses/Avot, text-self-explained phrases, or duplicate phrases in the same maamar.

Golden 1-item output format:
[
  {
    "id": "chanukah-5672-01",
    "segs": [
      {
        "s": 2,
        "step": "סוד שלושת החודשים מבריאת העולם לחנוכה כזיכוך הנפש והרוח",
        "sub_steps": ["רמז שלושת החודשים מכ\"ה באלול לכ\"ה בכסלו", "מדרש שלושת חודשי ההבחנה במתן תורה"],
        "gl": [["קולמסא דליבא", "הלשון המוציאה אל הפועל את ציורי הלב"]]
      }
    ]
  }
]

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind option_c --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 4. Parallel Author (`Model: "inherit"`, `--kind parallel`)

```text
Select Two-Tier Chassidic/Maharal/Lomdus parallels from `<IN_FILE>` and write the JSON array to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Ground strictly to candidate `cid` values present in each maamar's `cands[]`. NEVER invent refs or `cid`s.
- Select 1-4 Tier 1 `iyun` cards (`gq` required) and 1-6 Tier 2 `ayen_od` pills (`note` required) per maamar when candidates justify them, prioritizing multi-stream diversity (`parshanut_aggadah`, `sochatchov_avnei_nezer`, `lomdus_halacha`, `maharal`, `kotzk_gur_peshischa`, `izhbitz_radzin_lublin`, `kabbalah_rishonim`, `classic_chassidus`, `intra_shem_mishmuel`) and non-duplication against `existing`.
- Valid `rel` enum: `lineage_root`, `parallel_synthesis`, `complementary_angle`, `dialectical_contrast`, `shared_mashal`, `halachic_bridge`, `self_cross_reference`.
- All text (`dh`, `gq`, `note`, `fn`) MUST be unpointed Rabbinic Hebrew with zero ASCII letters. `fn` >= 20 chars.
- **Year-Only Citations for שפת אמת & שם משמואל**: Whenever referring to a piece by **שפת אמת** or **שם משמואל** in `fn`, `gq`, or `note`, ALWAYS cite it by its Hebrew year from `ref_he` (e.g., `שפת אמת לחנוכה תרנ"ה`, `שם משמואל חנוכה תרע"ג`), NEVER by Sefaria chapter/segment index (never `חנוכה טו`, `חנוכה יב`, `קרח ב כא`, `לחנוכה כ"ה`).

Golden 1-item output format:
[
  {
    "id": "chanukah-5671-01",
    "pars": [
      {
        "cid": "cand-000-01",
        "seg": 2,
        "tier": "iyun",
        "rel": "lineage_root",
        "dh": "ז' קני המנורה",
        "gq": "כיצד מקשר האבני נזר את חכמת התורה לזיכוך המדות?",
        "fn": "המקור מבאר כי רק אור החכמה העליונה מסוגל להפוך את תכונות הנפש ולא רק לאזן אותן חיצונית."
      },
      {
        "cid": "cand-000-03",
        "seg": 3,
        "tier": "ayen_od",
        "rel": "complementary_angle",
        "dh": "טומאת חוץ",
        "note": "הגדר במהר״ל להבדל שבין יוון למלכויות הקודמות במגע עם פנימיות ההיכל",
        "fn": "בנר מצוה מוסיף המהר״ל הסבר מקביל על התפשטות חכמת יוון נגד עצם הקדושה."
      }
    ]
  }
]

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind parallel --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 5. Blind Mashgiach — Two-Stage Parallel Verification (`--kind parallel_blind`)

### Option A (Default — Scoped-Write Subagent, Zero Coordinator JSON Re-Typing)

Use `Model: "flash"` for Stage 1 Triage (`pbbatch_XX.json` -> `pbverdict_s1_XX.json`) and `Model: "inherit"` for Stage 2 Deep Judge (`pbbatch_s2_XX.json` -> `pbverdict_s2_XX.json`). Note `blind-mashgiach` maintains strict epistemic blindness by fresh context + Canary Decoys + reading ONLY `<IN_FILE>`.

```text
Perform blind, context-free verification on every pair in `<IN_FILE>` and write the JSON array directly to `<OUT_FILE>`.
ISOLATION & ANTI-EXPLORATION RULE: Read ONLY `<IN_FILE>`. Do NOT read `candidates.json`, `proposed_parallels.json`, `blind_internal_key*.json`, `parallel_authored/`, `scripts/`, `schema/`, or `data/`.

Input format (`<IN_FILE>`): grouped envelopes `[{"sm_ref", "sm_txt", "items": [{"id", "tgt_ref", "tgt_txt"}]}]` (or flat objects). Emit ONE verdict object per `id` across ALL items.

Conciseness & Scoring Rubric:
- `src_claim_he`: 8-18 unpointed Hebrew words summarizing ONLY `sm_txt`.
- `tgt_claim_he`: 8-18 unpointed Hebrew words summarizing ONLY `tgt_txt`.
- `scores`: integers where `total == shared_anchor + conceptual_depth + pedagogical_value`:
  - `shared_anchor` (0-2): 2 = specific shared verse/halacha/concept anchor; 1 = broad topic overlap; 0 = unrelated.
  - `conceptual_depth` (0-5): 3-5 = illuminates underlying mechanism/kushya (iyun); 2 = helpful supplementary nuance/cross-ref (ayen_od); 0-1 = superficial keyword echo, quote-only repetition of an already-cited Midrash/Gemara without original insight, or unrelated -> REJECT. Every accepted parallel MUST add an original explanation, angle, or derivation beyond quoting the Midrash/Gemara, and its footnote MUST explicitly state what the parallel adds.
  - `pedagogical_value` (0-3): learner value (0-3).
- `notes`: concise unpointed Hebrew rationale. Keep rejected-item `notes` <= 10 words!

Golden 1-item output format:
[
  {
    "id": "pb-0001",
    "src_claim_he": "ביקש יעקב לישב בשלווה כדי לברר את המציאות מתוך מנוחה וקפץ עליו רוגזו של יוסף.",
    "tgt_claim_he": "האור החיים מבאר כי שלוות הצדיקים בעולם הזה נדחית כדי להשלים את תיקון העולם.",
    "scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 2, "total": 8},
    "notes": "יסוד זהה על עיכוב השלווה לצורך תיקון הבריאה."
  }
]

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind parallel_blind --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` ONLY `"Wrote <OUT_FILE> (<N> items)"` (NO JSON in `send_message` or final reply) and end with `"Done."`.
```

### Option B (Strictly Read-Only Fallback — `collect_blind_verdicts.py`)

If running `blind-mashgiach` with `EnableWriteTools: false`, omit `write_file` and `validate_batch.py`, instruct the worker to emit the JSON array **once** inside `send_message` and reply strictly `"Done."` (eliminating the verbatim final-text echo), then extract all verdicts cleanly on the coordinator using:
```powershell
uv run python scripts/collect_blind_verdicts.py --transcript <transcript.jsonl> --out-dir <verdicts_dir> --kind parallel_blind --key <key.json> --batches-dir <batches_dir> --prefix pbverdict
```

---

## 6. Citation & Vague-Attribution Workers (`--kind blind`, `--kind vague_author`, `--kind vague_blind`)

- **Citation Blind Verifier (`--kind blind`)**: Pass `blind_XX.json` (`<= 42 KB`, grouped `{"sm_he", "items": [{"bid", "cls", "anchor", "sref", "tgt_he"}]}`). Prompt reads ONLY `<IN_FILE>`, writes `verdicts_XX.json` directly (Option A default) with `8–18` word `src_claim`/`tgt_claim` and `v` (`accepted|accepted_with_girsa_note|marked_unconfirmed|rejected`), validates via `uv run python scripts/validate_batch.py --kind blind --in <IN_FILE> --out <OUT_FILE>`, sends 1-line `send_message`, and replies `"Done."`.
- **Vague Author (`Model: "inherit"`, `--kind vague_author`)**: Pass `vbatch_XX.json` (grouped by `motif_id` when present, carrying `member_vague_ids`, `cue_multiplicity`, and up to `10` work-diverse `candidates`). Prompt reads ONLY `<IN_FILE>`, picks strictly from `candidates[].sefaria_ref` (or `external_print`/`unresolved`), writes `vauthored_XX.json` (preserving `member_vague_ids` when present; for `collective_plural` cues, optionally attach up to `5` verified distinct witnesses in `additional_witnesses: [{"sefaria_ref", "relation_to_primary": "originator|independent|echoes_earlier|same_lineage", "note_he"}]` strictly from `candidates[].sefaria_ref`), validates via `uv run python scripts/validate_batch.py --kind vague_author --in <IN_FILE> --out <OUT_FILE>`, sends 1-line confirmation, and replies `"Done."`.
- **Vague Blind Verifier (`Model: "flash"` triage / `"inherit"`, `--kind vague_blind`)**: Pass `vague_blind_batches/blind_XX.json`. Prompt reads ONLY `<IN_FILE>`, writes `vague_blind_verdicts/verdicts_XX.json`, validates via `uv run python scripts/validate_batch.py --kind vague_blind --in <IN_FILE> --out <OUT_FILE>`, sends 1-line confirmation, and replies `"Done."`.

---

## 7. Diplomatic Print-Typo Triage (`Model: "flash"`, `--kind typo_triage`)

```text
Classify every print/OCR typo candidate in `<IN_FILE>` and write `{"verdicts": [...]}` to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Read `<IN_FILE>` once. Each entry has `tid`, `original_he`, `current_nikud`, `context_raw`, `context_nikud`, `channels`, `signals` (including `suggested_neighbors` and optional `ocr_evidence`, `collocation_hint`, `mlm_log_odds`, `nikud_homograph_hint`, `witness_diff`), and optional `overlapping_citation_ref` / `overlapping_citation_excerpt`.
- Emit ONE JSON object per `tid` choosing strictly one of three `decision` values:
  1. `"confirmed_typo"`: Clear print/OCR consonantal corruption (`suggested_he` strictly unpointed and consonantally different from `original_he`, optional pointed `suggested_nikud`, `kind` in `ocr_letter_swap|missing_or_extra_letter|joined_or_split_word|wrong_word_print|citation_ref_typo|stray_char|dittography`, and unpointed Hebrew `note_he`, >= 4 chars, zero ASCII).
  2. `"nikud_only"`: Consonants in `original_he` are valid, ONLY nikud pointing in `current_nikud` is a homograph error (`fixed_nikud` pointed and consonant-locked to `original_he`, unpointed `note_he`).
  3. `"false_positive"`: Original Hebrew/Aramaic word, ktiv chaser, Rabbinic geresh abbreviation (`הי'`, `בחי'`), or proper name is valid (`reason_he` unpointed Hebrew).

Golden 3-item output format:
{
  "verdicts": [
    {
      "tid": "typo-0001",
      "decision": "confirmed_typo",
      "suggested_he": "חיצונים",
      "suggested_nikud": "חִיצוֹנִים",
      "kind": "ocr_letter_swap",
      "note_he": "טעות דפוס בהחלפת יו״ד בווי״ו בתיבת חיצונים"
    },
    {
      "tid": "typo-0002",
      "decision": "nikud_only",
      "fixed_nikud": "מָכוֹן",
      "note_he": "תיקון ניקוד הומוגרף במקום מְכַוֵּן"
    },
    {
      "tid": "typo-0003",
      "decision": "false_positive",
      "reason_he": "קיצור דפוס תקין של תיבת היה"
    }
  ]
}

After `write_file` to `<OUT_FILE>`, run:
  uv run python scripts/validate_batch.py --kind typo_triage --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 8. Blind Typo Mashgiach (`Model: "inherit"`, `--kind typo_blind`)

```text
Perform blind, context-free verification on every item in `<IN_FILE>` and write `{"verdicts": [...]}` directly to `<OUT_FILE>`.
ISOLATION & ANTI-EXPLORATION RULE: Read ONLY `<IN_FILE>`. Do NOT read `typo_candidates.json`, `typo_blind_key.json`, `typo_triage_authored/`, `scripts/`, `schema/`, or `data/`.

Rules:
- Read `<IN_FILE>` once. Each entry has `bid`, `maamar_id`, `seg_index`, `original_he`, `proposed_he`, `context_raw`, and optional `citation_ref_he` / `citation_excerpt_he`.
- Evaluate strictly from context whether `original_he` inside `context_raw` is genuinely corrupt OR valid Rabbinic/Aramaic/Piotrków ktiv chaser. Reject valid words even when `proposed_he` looks plausible.
- `context_reading_he`: 6-20 unpointed Hebrew words (zero nikud, zero ASCII) summarizing the local clause around the marked word.
- If `v == "accepted"`: provide unpointed `suggested_he` (consonantally different from `original_he`), valid `kind` (`ocr_letter_swap|missing_or_extra_letter|joined_or_split_word|wrong_word_print|citation_ref_typo|stray_char|dittography`), and unpointed `note_he` (>= 4 chars).
- If `v == "rejected"`: provide concise unpointed `notes` (<= 10 words).

Golden 2-item output format (strictly UNPOINTED Hebrew, zero ASCII letters):
{
  "verdicts": [
    {
      "bid": "tb-0001",
      "context_reading_he": "המאמר מבאר שאותו מקום משמש אחיזה לכוחות החיצוניים המתנגדים לקדושה",
      "v": "accepted",
      "suggested_he": "חיצונים",
      "kind": "ocr_letter_swap",
      "note_he": "טעות דפוס בהחלפת יו״ד בווי״ו בתיבת חיצונים"
    },
    {
      "bid": "tb-0002",
      "context_reading_he": "המאמר מביא דברי גמרא בלשון ארמית רגילה וברורה",
      "v": "rejected",
      "notes": "תיבת המקור נכונה ותקינה בלשון חכמים"
    }
  ]
}

After `write_file` to `<OUT_FILE>`, run ONLY:
  uv run python scripts/validate_batch.py --kind typo_blind --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` ONLY `"Wrote <OUT_FILE> (<N> items)"` (NO JSON in `send_message` or final reply) and end with `"Done."`.
```

---

## 9. Self-Ref Author Selector (`Model: "flash"`, `--kind selfref_author`)

```text
Select the best earlier Shem MiShmuel locus for each author self-reference cue in `<IN_FILE>` and write `{"selections": [...]}` directly to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Read `<IN_FILE>` once. Each element has `sref_id`, `cue_he`, `cue_kind`, `sm_passage_he`, and `candidates` (`[{"idx", "target_unit_ref", "display_ref_he", "excerpt_he", "score", "is_prior"}]`).
- Pick the `idx` (`0..len(candidates)-1`) whose excerpt genuinely expresses the teaching referred to by `cue_he` inside `sm_passage_he`, or `-1` if none of the candidates genuinely match.
- Write `reason_he` in concise unpointed Hebrew (zero ASCII letters, >= 6 chars).

Golden 2-item output format (strictly UNPOINTED Hebrew, zero ASCII letters):
{
  "selections": [
    {
      "sref_id": "sref-chanukah-5674-07-s02-001",
      "pick": 0,
      "reason_he": "המאמר הקודם מבאר ממש את עניין שמות קין והבל שהוזכר בהפניה"
    },
    {
      "sref_id": "sref-chanukah-5674-07-s03-002",
      "pick": -1,
      "reason_he": "אף אחת מן ההצעות אינה עוסקת בסברה המובאת כאן"
    }
  ]
}

After `write_file` to `<OUT_FILE>`, run ONLY:
  uv run python scripts/validate_batch.py --kind selfref_author --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```

---

## 10. Blind Self-Ref Mashgiach (`Model: "inherit"`, `--kind selfref_blind`)

```text
Perform blind, context-free verification on every candidate self-reference pair in `<IN_FILE>` and write `{"verdicts": [...]}` directly to `<OUT_FILE>`.
ISOLATION & ANTI-EXPLORATION RULE: Read ONLY `<IN_FILE>`. Do NOT read `selfref_candidates.json`, `selfref_blind_key.json`, `selfref_authored/`, `scripts/`, `schema/`, or `data/`.

Rules:
- Read `<IN_FILE>` once. Each entry has `blind_id`, `sm_passage_he`, `candidate_ref_he`, and `candidate_text_he`.
- Independently summarize the claim near the back-reference cue in `sm_passage_he` (`src_claim_he`: 8-18 unpointed Hebrew words, zero ASCII) and the core point of `candidate_text_he` (`tgt_claim_he`: 8-18 unpointed Hebrew words, zero ASCII).
- Set `verdict`: `"accepted"` ONLY if `candidate_text_he` genuinely contains the specific prior idea, interpretation, or teaching referenced in `sm_passage_he`; otherwise `"rejected"`.

Golden 2-item output format (strictly UNPOINTED Hebrew, zero ASCII letters):
{
  "verdicts": [
    {
      "blind_id": "srb-0001",
      "src_claim_he": "מהות שמות קין והבל מורה על עניינם כפי שכבר התבאר במקום אחר",
      "tgt_claim_he": "דברי האריזל על ניצוצות הבל וקרח מבארים את שורש שמותיהם",
      "verdict": "accepted"
    },
    {
      "blind_id": "srb-0002",
      "src_claim_he": "כבר הארכנו במקום אחר בביאור טעם מצות נר חנוכה",
      "tgt_claim_he": "המאמר עוסק בעניין פרשת פרה ובטהרת מי חטאת בלבד",
      "verdict": "rejected"
    }
  ]
}

After `write_file` to `<OUT_FILE>`, run ONLY:
  uv run python scripts/validate_batch.py --kind selfref_blind --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` ONLY `"Wrote <OUT_FILE> (<N> items)"` (NO JSON in `send_message` or final reply) and end with `"Done."`.
```

---

## 11. Citation Expounder Triage & Blind Judge (`--kind expounder_s1` / `--kind expounder_s2`)

- **Stage 1 Triage (`Model: "flash"`, `es1batch_*.json` -> `exp_s1_verdicts/es1verdict_*.json`, `--kind expounder_s1`)**: Emit ONE JSON object per `bid` using ONLY keys `bid`, `pass_to_s2` (bool), `reason_short` (4–12 unpointed Hebrew words, zero ASCII). Validate via `uv run python scripts/validate_batch.py --kind expounder_s1 --in <IN_FILE> --out <OUT_FILE>`.
- **Stage 2 Blind Judge (`Model: "inherit"`, `es2batch_*.json` -> `exp_s2_verdicts/es2verdict_*.json`, `--kind expounder_s2`)**: Read ONLY `<IN_FILE>`. Emit ONE JSON object per `bid` using ONLY keys `bid`, `v` (`"accepted"|"rejected"`), `relationship_tier` (`"primary_expounder"|"parallel_drasha"`), `angle_label_he` (2–6 unpointed Hebrew words, `""` if rejected), `one_line_note_he` (6–18 unpointed Hebrew words, `""` if rejected), `notes` (<= 10 words if rejected). Validate via `uv run python scripts/validate_batch.py --kind expounder_s2 --in <IN_FILE> --out <OUT_FILE>`.

---

## 12. Authority Cue Author & Blind Judge (`--kind cue_author` / `--kind cue_blind`)

- **Cue Author (`Model: "inherit"`, `cabatch_*.json` -> `cue_authored/caauthored_*.json`, `--kind cue_author`)**: Emit ONE JSON object per `cue_id` (`resolution`: `"sefaria_match"|"external_print"|"non_citational"`, `w_start`/`w_end`, `selected_sefaria_ref` strictly from `candidates[]`, `external_title_he`, `citation_mode`, `reason_he`). Validate via `uv run python scripts/validate_batch.py --kind cue_author --in <IN_FILE> --out <OUT_FILE>`.
- **Cue Blind Judge (`Model: "inherit"`, `cbbatch_*.json` -> `cue_blind_verdicts/cbverdict_*.json`, `--kind cue_blind`)**: Read ONLY `<IN_FILE>`. Emit ONE JSON object per `blind_id` (`src_claim_he`, `tgt_claim_he`, `verdict`: `"accepted"|"accepted_with_girsa_note"|"marked_unconfirmed"|"rejected"`, optional `notes`). Validate via `uv run python scripts/validate_batch.py --kind cue_blind --in <IN_FILE> --out <OUT_FILE>`.

---

## 13. Contextual Rashei Tevos Disambiguator (`Model: "flash"`, `--kind rtbatch`)

```text
Disambiguate each polysemous Hebrew abbreviation (`rashei_tevos`) item in `<IN_FILE>` from its surrounding discourse sentence and write the JSON array directly to `<OUT_FILE>`.
Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than `<IN_FILE>`.

Rules:
- Read `<IN_FILE>` once (supports `{"items": [...]}` envelope or flat array). Each item has `item_id`, `abbr`, `allowed_options`, `raw_context`, and optional `context_hint`.
- Emit ONE JSON object per `item_id` matching the EXACT `item_id` of that input entry (NEVER shift `expanded_he` across adjacent `item_id`s!).
- `expanded_he` MUST be chosen verbatim from that specific item's `allowed_options` list and MUST match `abbr`'s acronym initials, classical idiom, or 1-/2-letter proclitic + gematria value in context (enforced by `is_plausible_rt_expansion` and `corrupt_rt_prefixes` in `validate_batch.py`, `repair_rashei_tevos.py`, and `validate_data.py`). Never concatenate slash alternatives (`"A / B"`) or double-prefix proclitics (`האמר רבי יוחנן` for `האר"י`).

Golden 2-item output format:
[
  {"item_id": "rt_0001", "expanded_he": "כמו שכתוב"},
  {"item_id": "rt_0002", "expanded_he": "דרב הונא"}
]

After `write_file` to `<OUT_FILE>`, run ONLY:
  uv run python scripts/validate_batch.py --kind rtbatch --in <IN_FILE> --out <OUT_FILE>
If exit != 0, fix `<OUT_FILE>` and re-run once. Then `send_message` `"Wrote <OUT_FILE> (<N> items)"` and reply `"Done."`.
```
