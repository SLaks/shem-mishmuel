# Compact Wire Format Specification (v2.0 Option C)

Every batch file sent to `shem-author` or `blind-mashgiach` MUST stay `<= 38,000` bytes (`<= 35,000` bytes for split batches; `<= 36,000` bytes for blind batches) so each worker reads its entire file in a single `read_file` call. No nikud, no `rashei_tevos`, and no URLs are transmitted in author batches.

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
      "gl": [["דאיתא בזוה\"ק", "ביאור קצר בסגנון רש\"י למונח סתום (0-2 לקטע)"]],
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

### Mode B: `"mode": "delta_gloss"` (Unsplit Existing Corpus Shards)

**Input Item:** `{"id": "...", "mode": "delta_gloss", "hdr": "...", "segs": [...]}`
**Required Output:** `{"id": "...", "segs": [{"s": 2, "step": "...", "sub_steps": ["..."], "gl": [...]}]}`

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

---

## 4. Two-Tier Blind Verification (`parallel_blind_batches/pbbatch_XX.json` -> `parallel_blind_verdicts/pbverdict_XX.json`)

Each input envelope gives strictly nikud-stripped `sm_ref`, `sm_txt`, `tgt_ref`, `tgt_txt` (with `>= 12%` shuffled Canary Decoys) and NO generator rationale or tier hint.

**Required Output (`pbverdict_XX.json` array element):**
```json
{
  "id": "pb-0001",
  "src_claim_he": "תיאור עצמאי של עיקר טענת השם משמואל בקטע",
  "tgt_claim_he": "תיאור עצמאי של עיקר טענת המקור המוצע",
  "scores": {
    "shared_anchor": 2,
    "conceptual_depth": 4,
    "pedagogical_value": 2,
    "total": 8
  },
  "notes": "נימוק תמציתי להקבלה או לפסילה"
}
```
- **Scoring Rubric**:
  - `shared_anchor` (`0-2`): `2` = shares specific textual/conceptual anchor or halachic distinction; `1` = general topic overlap; `0` = unrelated.
  - `conceptual_depth` (`0-5`): `3-5` = illuminates underlying mechanism/kushya (required for Tier 1 `iyun` with `total >= 7`); `2` = helpful supplementary nuance or self-reference (accepted for Tier 2 `ayen_od` with `total >= 6`); `0-1` = superficial keyword match only -> REJECT.
  - `pedagogical_value` (`0-3`): value to a learner studying this passage.
  - `total` = sum (`0-10`).
- **Hard Gate**: Canary false-accept rate `>= 3%` aborts merge automatically.
