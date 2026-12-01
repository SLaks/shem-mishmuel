# Compact Subagent Wire Formats & Definitions

To minimize input and output token consumption without losing any fidelity in the final schema-validated `data/` JSON shards, `shem-author` and `blind-mashgiach` exchange **compact wire JSON** with deterministic Python expansion in `assemble_and_merge.py`.

---

## 1. Subagent Definitions (If Not Yet Defined in Session)

If `shem-author` or `blind-mashgiach` are not yet defined in the current conversation, call `define_subagent`:

- **`shem-author`** (`EnableWriteTools: true`): Rabbinic Hebrew scholar & editor that reads `author_batches/batch_XX.json` (unpointed `Shem MiShmuel` segments + pre-grounded local Sefaria citations & candidate parallels) and writes `authored/authored_XX.json` using the compact authoring wire schema below.
- **`blind-mashgiach`** (`EnableWriteTools: false`): Stateless, isolated Context-Free Verification Agent that reads **only** `blind_batches/blind_XX.json` and returns a JSON array of verdicts using the compact verdict wire schema below.

---

## 2. Compact Authoring Output Schema (`authored/authored_XX.json`)

For every item in `author_batches/batch_XX.json` (preserving exact order and `id`), output an object in a JSON array serialized via Python `json.dumps(..., ensure_ascii=False, separators=(",", ":"))` (or `indent=2` when debugging):

```json
[
  {
    "id": "miketz-5671-01",
    "hdr": "חלומות פרעה ופתרון יוסף: חיבור שני העולמות על ידי הצדיק",
    "sub": "מדוע נכפל חלום פרעה בשני ציורים של פרות ושיבולים ומה חידש יוסף בפתרונו",
    "sum1": "מבאר ששני חלומות פרעה רומזים לעולם הפירוד ולעולם החיבור ורק יוסף הצדיק בכוח השבת מאחדם.",
    "mavo": {
      "sum": "סיכום בהיר ב-3–4 משפטים של פתיחת המאמר, הקושיות, היסוד המרכזי והתירוץ.",
      "oa": {
        "ref_he": "בראשית מ״א:א׳",
        "sref": "Genesis 41:1",
        "q": "ויהי מקץ שנתים ימים ופרעה חלם"
      },
      "k": [
        {
          "id": "k1",
          "lbl": "קושיא א׳",
          "q": "מדוע הוצרך פרעה לשני חלומות נפרדים של פרות ושיבולים אם שניהם חלום אחד הם?",
          "in": 2,
          "out": [2, 3]
        }
      ],
      "yesod": {
        "st": "היסוד החסידי/מחשבתי המרכזי של המאמר.",
        "roots": ["תורת סוכטשוב", "מהר\"ל מפראג"],
        "bridge": {
          "topic": "אופציונלי: הגדר ההלכתי או דברי האבני נזר שעליהם בנוי המאמר",
          "src": "שבת כ״א ע״ב / אבני נזר",
          "trans": "תרגום הגדר ההלכתי ליסוד הפנימי בעבודת ה'."
        }
      },
      "avodah": "הוראה למעשה בעבודת ה' העולה מן המאמר."
    },
    "segs": [
      {
        "s": 1,
        "r": "year_header",
        "rk": [],
        "b": "מאמר לפרשת מקץ שנת תרע\"א."
      },
      {
        "s": 2,
        "r": "yesod",
        "rk": ["k1"],
        "b": "ביאור בהיר ומדויק בגוף ראשון המבאר כל שלב בסברא ופותח ראשי תיבות.",
        "w": [
          ["ויהי מקץ שנתים ימים", "כאשר חלפו שנתיים תמימות למאסרו של יוסף..."],
          ["ופרעה חלם והנה עומד על היאור", "ראה פרעה בחלומו שהוא ניצב על מקור השפע הטבעי של מצרים..."]
        ],
        "kp": "אופציונלי (רק בקטע הקושיא המרכזי): שאלת התבוננות קצרה ללומד."
      }
    ],
    "pars": [
      {
        "sref": "Sefat Emet, Genesis, Miketz 5631:1",
        "s": 2,
        "dh": "ויהי מקץ שנתים ימים",
        "rel": "parallel_synthesis",
        "gq": "כיצד מבאר ה'שפת אמת' את יציאת יוסף מן הבור לאחר שנתיים דווקא?",
        "fn": "ביאור תמציתי ומדויק של נקודת ההקבלה או המחלוקת מול לשון המקור שבחבילה."
      }
    ],
    "tops": [
      {
        "term": "חלומות פרעה ופתרון יוסף",
        "facet": "yosf_and_shvatim",
        "cent": "primary_axis",
        "segs": [2, 3],
        "ang": "איחוד כוחות הטבע תחת הנהגת הצדיק."
      }
    ]
  }
]
```

### Field & Enum Rules for `shem-author`:
- **Hebrew Only, Unpointed Headers**: `hdr` (`>= 8` chars) and `sub` must contain **zero *nikud*** and zero English words.
- **Zero Blank / Copy-Paste Fields**: `mavo.sum` (`>= 30` chars), `yesod.st` (`>= 20` chars), `avodah` (`>= 15` chars), `k` (`>= 1` item on multi-segment discourses), `tops` (`>= 1` concise 2–4 word canonical concept term), and every segment's `b` (`biur_he`, strictly distinct from `source_raw` on non-`year_header` segments) are mandatory and enforced by `verify_stage_outputs.py --stage author`.
- **Clause-Anchored Weave (`w`)**: On substantive segments (`> 180` chars), provide `w: [["anchor_prefix", "biur_clause"], ...]` where each `anchor_prefix` quotes the exact opening 3–6 words of that clause in `source_raw` in strictly ascending order. Do **not** calculate integer character offsets—`assemble_and_merge.py` locates each `anchor_prefix` monotonically in `source_raw` and computes exact `[char_start, char_end]` slices at 0 tokens!
- **`r` (`discourse_role`)**: `"year_header"`, `"opening_quote"`, `"kushya"`, `"mashal"`, `"yesod"`, `"diyuk"`, `"development"`, `"tirutz"`, `"avodah_application"`, `"chasima"`.
- **`rel` (`relationship_type`)**: `"lineage_root"`, `"parallel_synthesis"`, `"complementary_angle"`, `"dialectical_contrast"`, `"shared_mashal"`.
- **`facet` (`facet_id`)**: `"yosf_and_shvatim"`, `"ner_chanukah_and_yavan"`, `"shabbos_and_zmanim"`, `"avodas_hashem_and_nefesh"`, `"metaphysics_and_briah"`, `"halacha_and_lomdus"`.
- **`pars` Selection Rule**: Pick 0–2 candidates **strictly** from the packet's `c_pars` list (`sref` copied verbatim). Emit `[]` whenever no candidate shares a genuine conceptual mechanism (`conceptual_depth >= 3`).
- **Zero-Placeholder & Attribution Fidelity Rule (Author + Vague Agents)**: Never invent missing primary texts, never emit synthetic placeholder explanations in place of an excerpt, and never emit generic fallback URLs such as `/texts`. When citing a source outside Sefaria or omitted from local SQLite, record the exact quoted/paraphrased Hebrew anchor from *Shem MiShmuel*, preserve full rabbinic attribution and locus cues in the reference label (work title, section, tractate/parsha/chapter/daf/siman/se'if), and leave resolution/unavailable cataloging to the deterministic pipeline (`external_source_resolver.py` + `unresolved_sources_store.py`).

---

## 3. Compact Blind Verifier Schema (`blind_verdicts/verdicts_XX.json`)

Input `blind_batches/blind_XX.json` groups items by shared *Shem MiShmuel* passage (`sm_he`) so repeated context is never transmitted twice:

```json
[
  {
    "sm_he": "לשון השם משמואל ללא ניקוד...",
    "items": [
      { "bid": "bp-0001", "cls": "cit", "sref": "Genesis 41:1", "tgt_he": "ויהי מקץ שנתים ימים..." },
      { "bid": "bp-0002", "cls": "par", "sref": "Sefat Emet...", "tgt_he": "לשון השפת אמת..." }
    ]
  }
]
```

`blind-mashgiach` returns a flat JSON array with one object per `bid`:

- **For `cls == "cit"`**:
  ```json
  {
    "bid": "bp-0001",
    "src_claim": "מה מייחס השם משמואל למקור",
    "tgt_claim": "מה כתוב בפועל במקור בספריא",
    "diyuk_ok": true,
    "girsa": "",
    "v": "accepted"
  }
  ```
  (`"v"` in `["accepted", "accepted_with_girsa_note", "marked_unconfirmed", "rejected"]`).

- **For `cls == "par"`**:
  ```json
  {
    "bid": "bp-0002",
    "src_claim": "עצם הסברא והמנגנון בשם משמואל",
    "tgt_claim": "עצם הסברא והמנגנון במקור היעד",
    "sc": [2, 4, 2],
    "note": "נימוק תמציתי בשורה אחת",
    "v": "accepted"
  }
  ```
  where `"sc"` is `[shared_anchor (0..2), conceptual_depth (0..5), pedagogical_value (0..3)]`.
  **Hard Gate**: `"v": "accepted"` is permitted **only** when `sc[1] >= 3` AND `sum(sc) >= 7`; otherwise `"v": "rejected"`.
