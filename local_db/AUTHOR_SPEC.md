# Authoring Subagent Output Specification (`authored_XX.json`)

Read your assigned input batch file `local_db/packets/batch_XX.json`, and for **every *maamar* in the batch** (preserving exact order without skipping any item), emit one structured JSON object in the output array at `local_db/authored/authored_XX.json`.

## Quality & Accuracy Rules

1. **Rabbinic Hebrew Content Only**: All content fields (`header_he`, `subtitle_he`, `mavo`, `kushyos`, `biur_he`, footnotes, and topics) must be written in clear, idiomatic Rabbinic Hebrew with zero English prose. Display headers (`header_he`, `subtitle_he`) must be **unpointed** (no *nikud*).
2. **Exact Segment Alignment (`seg_index`)**: Every segment in the input `segments[]` array (`1..N`) must have a matching entry in `segments_biur[]` with the identical `seg_index`.
3. **Allowed Enum Values Only**:
   - `discourse_role`: `"year_header"`, `"opening_quote"`, `"kushya"`, `"mashal"`, `"yesod"`, `"diyuk"`, `"development"`, `"tirutz"`, `"avodah_application"`, `"chasima"`.
   - `relationship_type` (for parallels): `"lineage_root"`, `"parallel_synthesis"`, `"complementary_angle"`, `"dialectical_contrast"`, `"shared_mashal"`.
   - `facet_id` (for topics): `"yosf_and_shvatim"`, `"ner_chanukah_and_yavan"`, `"shabbos_and_zmanim"`, `"avodas_hashem_and_nefesh"`, `"metaphysics_and_briah"`, `"halacha_and_lomdus"`.
   - `centrality`: `"primary_axis"`, `"core_mechanism"`, `"supporting_motif"`.
4. **Selecting Chassidic/Maharal Parallels (`selected_parallels`)**:
   - Select **strictly from the pre-grounded `candidate_parallels`** provided in that *maamar*'s packet (copy `sefaria_ref` verbatim; never invent refs from memory).
   - Select 1–2 candidates **only** when there is a genuine, substantive conceptual connection. If none of the candidates share a real conceptual mechanism with the *maamar*, emit `[]` rather than forcing a weak association that the blind verifier will reject.
5. **Safe JSON Serialization**: Write the output via Python `json.dumps(..., ensure_ascii=False, indent=2)` and verify with `json.loads` so Hebrew abbreviations containing double quotes (e.g., `תרע"א`, `רש"י`, `הקב"ה`) are properly escaped.
6. **Zero Synthetic Placeholders & Rich Attribution for Unavailable Sources**: Never write placeholder sentences or bogus generic `/texts` fallback URLs for unverified/external citations. When an external or oral rabbinic work is not in local Sefaria, supply the exact anchor substring, clear scholarly `display_ref_he` with full work/locus clues, and accurate `biur_he`; `external_source_resolver.py` checks alternative open Hebrew corpora (Hebrew Wikisource, Dicta Library, Otzaria) and `unresolved_sources_store.py` indexes any still-unavailable item into `data/unresolved_sources.json`.

## Required JSON Structure Per *Maamar*

```json
{
  "maamar_id": "chanukah-5672-01",
  "header_he": "נס חנוכה בכ\"ה בכסלו: הארת האור הגנוז מתוך תוקף החושך",
  "subtitle_he": "מדוע נקבע זמן חנוכה דווקא בסוף חודש כסלו ובעת התגברות הקרירות",
  "one_line_summary_he": "מבאר שזמן כ\"ה בכסלו אינו מקרי אלא מכוון להמשכת האור העליון דווקא מתוך מיעוט הלבנה והסתר הטבע.",
  "mavo": {
    "summary_he": "סיכום בהיר ב-3–4 משפטים של פתיחת המאמר, הקושיא או הדקדוק, היסוד המרכזי והתירוץ.",
    "opening_anchor_he": {
      "display_ref_he": "שבת כ״א ע״ב",
      "sefaria_ref": "Shabbat 21b:11",
      "focus_quote_he": "בכ\"ה בכסלו יומי דחנוכה תמניא אינון"
    },
    "kushyos": [
      {
        "kushya_id": "k1",
        "label_he": "קושיא א׳",
        "question_he": "ניסוח בהיר של הקושיא או נקודת ההתבוננות.",
        "raised_in_seg": 2,
        "resolved_in_segs": [2]
      }
    ],
    "core_yesod": {
      "statement_he": "היסוד החסידי/מחשבתי המרכזי של המאמר.",
      "intellectual_roots": ["תורת סוכטשוב", "מהר\"ל מפראג"],
      "halacha_to_chassidus_bridge": {
        "halachic_topic_he": "Optional object included when the discourse builds on a halachic sugya or Avnei Nezer principle",
        "source_ref_he": "שבת כ״א ע״ב / אבני נזר",
        "conceptual_translation_he": "תרגום הגדר ההלכתי ליסוד הפנימי בעבודת ה'."
      }
    },
    "avodah_takeaway_he": "הוראה למעשה בעבודת ה' העולה מן המאמר."
  },
  "segments_biur": [
    {
      "seg_index": 1,
      "discourse_role": "year_header",
      "resolves_kushya_ids": [],
      "biur_he": "מאמר למוצאי שבת קודש ליל ב' דחנוכה שנת תרע\"ב."
    },
    {
      "seg_index": 2,
      "discourse_role": "tirutz",
      "resolves_kushya_ids": ["k1"],
      "biur_he": "ביאור בהיר, סבלני ומדויק בגוף ראשון הפותח את ראשי התיבות ומבאר את עומק הסברא שלב אחר שלב.",
      "kinyan_prompt_he": "שאלת התבוננות קצרה לעורר את מחשבת הלומד."
    }
  ],
  "selected_parallels": [
    {
      "sefaria_ref": "Bnei Yissaschar, Kislev and Tevet 2:1",
      "seg_index": 2,
      "dibur_hamatchil_he": "בכ\"ה בכסלו יומי דחנוכה",
      "relationship_type": "parallel_synthesis",
      "guiding_question_he": "כיצד מבאר ה'בני יששכר' את סגולת חודש כסלו והקשר לזמן הדלקת הנרות?",
      "footnote_he": "ביאור תמציתי ומדויק של נקודת ההקבלה או החילוק בין דברי הספרים."
    }
  ],
  "topics": [
    {
      "term_he": "זמן חנוכה וכ\"ה בכסלו",
      "facet_id": "ner_chanukah_and_yavan",
      "centrality": "primary_axis",
      "seg_indices": [2],
      "angle_summary_he": "סגולת הזמן של כ\"ה בכסלו כמקור להתחדשות האור מתוך החושך."
    }
  ]
}
```
