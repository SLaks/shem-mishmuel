# Compact Wire Format Specification (v2.0 Option C)

Every batch file sent to `shem-author` or `blind-mashgiach` MUST stay strictly below `read_file`'s `46,080`-byte single-read limit:
- Split batches: `<= 35,000` bytes (tail-merged `<= 44,000` bytes).
- Option C & parallel author batches: `<= 38,000` bytes (tail-merged `<= 44,000` bytes).
- Blind batches: grouped `24–30` pairs at `<= 42,000` bytes (tail-merged `<= 44,800` bytes so 1-item tail orphans are eliminated).
No nikud, no `rashei_tevos`, and no URLs are transmitted in author batches. Every worker validates its output via `uv run python scripts/validate_batch.py --kind <kind> --in <batch> --out <authored>`.

---

## 1. Multi-Maamar Chapter Split Wire (`split_batches/sbatch_XX.json` -> `split_authored/sauthored_XX.json`)

**Input Item (`sbatch_XX.json` array element):**
```json
{
  "k": "vayeshev:3",
  "ref": "Shem MiShmuel, Vayeshev 3",
  "occ": "שנת תרע\"ב",
  "body_start": 2,
  "last_seg": 7,
  "proposed": [[2, 4], [5, 7]],
  "segs": [
    [2, "וישב יעקב", "וישב יעקב בארץ מגורי אביו..."],
    [3, "ולהבין ענין", "ולהבין ענין זה..."]
  ]
}
```
- `segs` lists `[seg_index, bold_prefix, compact_preview]` for body segments `body_start..last_seg`.

**Required Output (`sauthored_XX.json` array element):**
```json
{
  "k": "vayeshev:3",
  "groups": [[2, 4], [5, 7]]
}
```
- Groups MUST strictly partition `body_start..last_seg` with zero gaps and zero overlaps (`groups[0][0] == body_start`, `groups[i][0] == groups[i-1][1] + 1`, `groups[-1][1] == last_seg`).

---

## 2. Option C Single-Pass Authoring Wire (`author_batches/` -> `authored/authored_XX.json`)

### Mode A: `"mode": "full"` (Future Pipeline Runs & Newly Split Child Maamarim)

**Input Item:**
- `id`: maamar ID
- `mode`: `"full"`
- `sec`, `yr`, `occ`: Hebrew section, year, occasion labels
- `segs`: array of:
  - Header-only short seg: `{"s": 1, "hdr_only": true, "txt": "..."}`
  - Existing pre-split paragraphs (migration): `{"s": 2, "subs": [[1, "..."], [2, "..."]]}`
  - Unified future run segment: `{"s": 2, "toks": "0:וישב 1:יעקב ...", "split_hints": [145, 290]}`
- `c_cits` or `cits_hint`: pre-grounded candidate citations `[seg, display_ref_he, sefaria_ref, exact_text]`
- `c_pars`: pre-grounded multi-stratum candidate parallels `[{"cid", "sref", "seg", "sefer", "stream", "ref_he", "txt"}]`

**Required Output (`authored/authored_XX.json` array element):**
```json
{
  "id": "vayeshev-5672-02",
  "hdr": "כותרת תמציתית בעברית ללא ניקוד",
  "sub": "כותרת משנה קצרה (אופציונלי)",
  "mavo": {
    "oa": {"label_he": "בראשית ל״ז:א׳", "sref": "Genesis 37:1"},
    "sum": "מבוא תמציתי המתאר את מהלך המאמר בעברית רבנית ללא ניקוד (לפחות 30 תווים).",
    "k": [
      {"lbl": "תווית", "q": "הקושיא העיקרית במאמר", "in": 2, "out": [3, 4]}
    ],
    "yesod": {
      "st": "משפט היסוד המרכזי שמיישב את הקושיות",
      "roots": ["תורת סוכטשוב", "תורת מהר\"ל"],
      "bridge": {"topic": "סוגיא הלכתית (אם רלוונטי)", "src": "שולחן ערוך...", "trans": "היסוד הרוחני המקביל"}
    },
    "avodah": "יישום מעשי לעבודת ה'"
  },
  "segs": [
    {"s": 1, "r": "year_header", "rk": []},
    {
      "s": 2,
      "r": "kushya",
      "rk": [],
      "step": "משפט צד קצר (4-12 מילים, ללא ניקוד) המסכם את הקטע",
      "sub_steps": ["כותרת צד לפסקה א׳", "כותרת צד לפסקה ב׳"],
      "splits": [145],
      "gl": [["קולמסא דליבא", "עט הלב — הדיבור המוציא אל הפועל את ציורי הלב"]],
      "kp": "שאלת התבוננות למצב קנין (אופציונלי)"
    }
  ],
  "tops": [
    {"term": "שם הנושא", "facet": "yosf_and_shvatim", "segs": [2, 3], "ang": "זווית המאמר בנושא זה"}
  ],
  "pars": [
    {
      "cid": "cand-001-01",
      "sref": "Or HaChaim on Genesis 37:1:1",
      "tier": "iyun",
      "rel": "complementary_angle",
      "dh": "וישב יעקב",
      "gq": "מהי נקודת ההבדל בין ישיבת יעקב לשלווה?",
      "fn": "השוואה עניינית מעמיקה המראה כיצד דברי המקור מאירים את מהלך השם משמואל..."
    },
    {
      "cid": "cand-001-04",
      "sref": "Otzaria:אבני נזר אורח חיים#412",
      "tier": "ayen_od",
      "rel": "halachic_bridge",
      "dh": "דין איסור הנאה",
      "note": "הגדר ההלכתי באבני נזר המאיר את הבחנת השם משמואל בקדושת הזמן",
      "fn": "השוואה הלכתית-למדנית מתוך אבני נזר המבארת את ההבחנה בסוגיית המאמר..."
    }
  ]
}
```
- **Strictly Forbidden**: `b`, `w`, `biur_he`, `elucidation_woven_he` MUST NOT appear anywhere.
- **Unpointed Constraints**: `hdr`, `step`, `sub_steps[]`, and `gl[][1]` must contain plain Hebrew text with NO nikud, NO ASCII English letters, and NO verbatim copying of `source_raw`.
- **Anti-RT-Mirror & Non-Obvious-Only Gloss Rules**: `gl` must explain ONLY genuinely non-obvious Aramaic, Kabbalistic, rare loanword, or cryptic lomdic terms (`0` glosses is default on clear segments), NEVER mirror/overlap `rashei_tevos` abbreviations or explain plain/self-defined Hebrew, and NEVER repeat the same phrase within a maamar (enforced deterministically by `scripts/gloss_filter.py` and `scripts/validate_batch.py`).

### Mode B: `"mode": "delta_gloss"` (Unsplit Existing Corpus Shards -> `batch_delta_XX.json` on `flash`)

When running `maamar_splitter.py --apply-existing`, unsplit single-maamar chapters are emitted separately into `existing_option_c_batches/batch_delta_XX.json` (executed on `Model: "flash"`) while newly split discourses go into `batch_full_XX.json` (`Model: "inherit"`).

**Input Item:** `{"id": "...", "mode": "delta_gloss", "hdr": "...", "segs": [...]}`
**Required Output:** `{"id": "...", "segs": [{"s": 2, "step": "...", "sub_steps": ["..."], "gl": [...]}]}`

- Validate both Mode A and Mode B with: `uv run python scripts/validate_batch.py --kind option_c --in <batch> --out <authored>`

---

## 3. Standalone Parallel Authoring (`parallel_author_batches/pabatch_XX.json` -> `parallel_authored/pauthored_XX.json`)

**Output Schema:**
```json
[
  {
    "id": "chanukah-5671-01",
    "pars": [
      {
        "cid": "cand-000-01",
        "tier": "iyun",
        "rel": "parshanut_bridge_or_valid_enum",
        "seg": 2,
        "dh": "ז' קני המנורה",
        "gq": "כיצד פותר האור החיים את הקושיא הראשונה?",
        "fn": "ביאור השוואתי מלא בין מהלך המקור למהלך השם משמואל..."
      }
    ]
  }
]
```
- Valid `rel` values: `lineage_root`, `parallel_synthesis`, `complementary_angle`, `dialectical_contrast`, `shared_mashal`, `halachic_bridge`, `self_cross_reference`.
- Select `1-4` Tier 1 `iyun` cards (`gq` required) and `1-6` Tier 2 `ayen_od` pills (`note` required) per maamar, prioritizing multi-stream variety (Parshanut, Maharsha, Beit Abba/Lomdus, Chassidus, Maharal, Kabbalah/Machshavah, Intra-Shem MiShmuel). Never invent `cid` or `sref`.
- Validate with: `uv run python scripts/validate_batch.py --kind parallel --in <pabatch> --out <pauthored>`

---

## 4. Two-Tier Two-Stage Blind Verification (`parallel_blind_batches/` -> `parallel_blind_verdicts/`)

### Directory Layout & Stage Flow
1. **Stage 1 Triage (`Model: "flash"`, `24–30` pairs/batch, `<= 42 KB` / tail-merged `<= 44.8 KB`)**:
   - Input: `parallel_blind_batches/pbbatch_XX.json` -> Output: `parallel_blind_verdicts_s1/pbverdict_s1_XX.json` (`--stage parallel-blind-s1`).
   - Clear mismatches (`conceptual_depth <= 1` or `total <= 3`) plus Stage 1 Canaries settle into `parallel_blind_verdicts/pbverdict_s1_autoreject.json` via `parallel_retriever.py --prepare-blind-stage2`.
2. **Stage 2 Deep Judge (`Model: "inherit"`, surviving candidates `total >= 4` & `conceptual_depth >= 2` + fresh `>= 12%` Stage 2 Canaries)**:
   - Input: `parallel_blind_batches_s2/pbbatch_s2_XX.json` -> Output: `parallel_blind_verdicts/pbverdict_s2_XX.json` (`--stage parallel-blind`).
   - Legacy flat single-stage `pbbatch_XX.json` -> `pbverdict_XX.json` remains supported for backward compatibility.

### Grouped Input Envelope (`pbbatch_XX.json` & `pbbatch_s2_XX.json`)
```json
[
  {
    "sm_ref": "Shem MiShmuel, Vayeshev 2:9 (קטע 1)",
    "sm_txt": "וישראל אהב את יוסף...",
    "items": [
      {"id": "pb-0001", "tgt_ref": "Or HaChaim on Genesis 37:1:1", "tgt_txt": "וישב יעקב..."}
    ]
  }
]
```
Each passage envelope gives strictly nikud-stripped `sm_ref`, `sm_txt` (`<= 650` chars), and `items[]` (`tgt_ref`, `tgt_txt <= 460` chars) with `>= 12%` shuffled Canary Decoys injected into existing passage groups and NO generator rationale or tier hint.

**Required Output (`pbverdict_s1_XX.json` / `pbverdict_s2_XX.json` flat array element, one per `id`):**
```json
{
  "id": "pb-0001",
  "src_claim_he": "תיאור תמציתי של טענת השם משמואל בקטע (8-18 מילים ללא ניקוד)",
  "tgt_claim_he": "תיאור תמציתי של טענת המקור המוצע (8-18 מילים ללא ניקוד)",
  "scores": {
    "shared_anchor": 2,
    "conceptual_depth": 4,
    "pedagogical_value": 2,
    "total": 8
  },
  "notes": "נימוק תמציתי להקבלה או לפסילה (עד 10 מילים בדחייה)"
}
```
- **Conciseness Caps**: `src_claim_he` and `tgt_claim_he` MUST stay `8-18` unpointed Hebrew words; rejected-item `notes` MUST stay `<= 10` words.
- **Scoring Rubric**:
  - `shared_anchor` (`0-2`): `2` = shares specific textual/conceptual anchor or halachic distinction; `1` = general topic overlap; `0` = unrelated.
  - `conceptual_depth` (`0-5`): `3-5` = illuminates underlying mechanism/kushya (required for Tier 1 `iyun` with `total >= 7`); `2` = helpful supplementary nuance or self-reference (accepted for Tier 2 `ayen_od` with `total >= 6`); `0-1` = superficial keyword match only -> REJECT.
  - `pedagogical_value` (`0-3`): value to a learner studying this passage.
  - `total` = sum (`0-10`).
- **Validation & Hard Gate**: Validate with `uv run python scripts/validate_batch.py --kind parallel_blind --in <pbbatch> --out <pbverdict>`. Canary false-accept rate `>= 3%` on either Stage 1 or Stage 2 aborts merge automatically.
