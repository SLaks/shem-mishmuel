/**
 * Hermetic typed fixtures shared by offline `tests/js/*.test.ts` unit tests.
 *
 * Keeps TS unit tests independent of mutable `data/maamarim/**` and
 * `data/indexes/**` files so routine corpus fixes never break unit tests.
 * Live cross-language contract checks live in `tests/js/corpus-smoke.contract.ts`.
 *
 * All character offsets are derived via `spanOf()` so anchors and highlight
 * spans can never drift out of alignment.
 */
import type {
  BlueprintMatchesDocument,
  GraphDocument,
  Maamar,
  SugyaDossiersDocument,
} from "../../../web/src/types/corpus.ts";

function spanOf(haystack: string, needle: string): readonly [number, number] {
  const start = haystack.indexOf(needle);
  if (start < 0) {
    throw new Error(`Fixture substring not found: ${needle}`);
  }
  return [start, start + needle.length] as const;
}

const SEG2_RAW =
  'להבין ענין יוסף ואחיו, הנה כתיב ויכלו השמים וגו\' וכבר פרשנו דהוא מלשון התכללות, וכשבא יום השבת נעשה בחי\' נפש בבריאה כמ"ש וינפש.';
const SEG2_NIKUD =
  'לְהָבִין עִנְיָן יוֹסֵף וְאֶחָיו, הִנֵּה כְּתִיב וַיְכֻלּוּ הַשָּׁמַיִם וְגו\' וּכְבָר פֵּרַשְׁנוּ דְּהוּא מִלְּשׁוֹן הִתְכַּלְּלוּת, וּכְשֶׁבָּא יוֹם הַשַּׁבָּת נַעֲשָׂה בְּחִי\' נֶפֶשׁ בַּבְּרִיאָה כמ"ש וַיִּנָּפַשׁ.';
const SEG3_RAW =
  'ובזה יובן המ"ר דשכם מקום מוכן לפורענות, כי דרגת כל שבט ושבט היתה צורה שלימה בפני עצמה, ואם היו נכנעים תחת יוסף שהי\' בחי\' שבת הי\' מאחד אותם.';
const SEG3_NIKUD =
  'וּבָזֶה יוּבָן המ"ר דִּשְׁכֶם מָקוֹם מוּכָן לְפֻרְעָנוּת, כִּי דַּרְגַּת כָּל שֵׁבֶט וָשֵׁבֶט הָיְתָה צוּרָה שְׁלֵימָה בִּפְנֵי עַצְמָהּ, וְאִם הָיוּ נִכְנָעִים תַּחַת יוֹסֵף שֶׁהָי\' בְּחִי\' שַׁבָּת הָי\' מְאַחֵד אוֹתָם.';

const CIT1_ANCHOR = "ויכלו השמים וגו'";
const [CIT1_START, CIT1_END] = spanOf(SEG2_RAW, CIT1_ANCHOR);
const CIT1_EXCERPT = "וַיְכֻלּוּ הַשָּׁמַיִם וְהָאָרֶץ וְכָל־צְבָאָם׃";

const CIT2_ANCHOR = "וינפש";
const [CIT2_START, CIT2_END] = spanOf(SEG2_RAW, CIT2_ANCHOR);
const CIT2_EXCERPT = "וּבַיּוֹם הַשְּׁבִיעִי שָׁבַת וַיִּנָּפַשׁ׃";

const CIT3_ANCHOR = "דשכם מקום מוכן לפורענות";
const [CIT3_START, CIT3_END] = spanOf(SEG3_RAW, CIT3_ANCHOR);
const CIT3_EXCERPT = "שְׁכֶם מָקוֹם מוּכָן לְפֻרְעָנוּת שָׁם עִנּוּ אֶת דִּינָה";

const CIT3_EXTRA_ANCHOR = "צורה שלימה בפני עצמה";
const [CIT3_EXTRA_START, CIT3_EXTRA_END] = spanOf(SEG3_RAW, CIT3_EXTRA_ANCHOR);
const CIT3_EXTRA_EXCERPT = "אָמַר רַב יְהוּדָה: כָּל אֶחָד צוּרָה שְׁלֵימָה בִּפְנֵי עַצְמָהּ";

const [RT_START, RT_END] = spanOf(SEG2_RAW, 'כמ"ש');
const [GLOSS_START, GLOSS_END] = spanOf(SEG2_RAW, "התכללות");

export const SAMPLE_MAAMAR: Maamar = {
  maamar_id: "vayeshev-5671-01",
  volume_id: "bereishis",
  section_id: "vayeshev",
  sequence_in_year: 1,
  year: {
    hebrew: 'תרע"א',
    numeric: 5671,
    historical_era: "sochatchov_yeshiva",
    era_label_he: "סוכוטשוב — הישיבה",
  },
  occasion: {
    label_he: 'שנת תרע"א',
    tags: ["parsha"],
  },
  title: {
    header_he: "אחדות השבטים ושבת",
    dibur_hamatchil_he: "להבין ענין יוסף ואחיו",
  },
  mavo: {
    summary_he: "ביאור עניין שבת כהתכללות והקשר למכירת יוסף.",
    kushyos: [
      {
        kushya_id: "k1",
        label_he: "מדוע לא התאחדו השבטים?",
        question_he: "הלא השבטים היו צדיקים גמורים ומדוע נפרדו?",
        raised_in_seg: 2,
        resolved_in_segs: [3],
      },
      {
        kushya_id: "k2",
        label_he: "מדוע שכם מוכן לפורענות?",
        question_he: "הלא שכם אחד משלשה מקומות שאין לאוה״ע קטרוג עליהם?",
        raised_in_seg: 3,
        resolved_in_segs: [4],
      },
    ],
  },
  segments: [
    {
      seg_index: 1,
      discourse_role: "year_header",
      source_raw: 'שנת תרע"א.',
      source_nikud: 'שְׁנַת תרע"א.',
      step_he: "כותרת השנה",
    },
    {
      seg_index: 2,
      discourse_role: "kushya",
      source_raw: SEG2_RAW,
      source_nikud: SEG2_NIKUD,
      step_he: "הקושיא והקדמת עניין שבת",
      rashei_tevos: [{ char_start: RT_START, char_end: RT_END, abbr: 'כמ"ש', expanded_he: "כמו שכתוב" }],
      glosses_he: [
        {
          char_start: GLOSS_START,
          char_end: GLOSS_END,
          phrase_he: "התכללות",
          gloss_he: "חיבור הפרטים לכלל אחד",
        },
      ],
      biur_notes: [
        {
          note_id: "bn-sample-2-1",
          kind: "sefirotic_symbol",
          anchor_he: "יוסף",
          explanation_he: "מדריגת צדיק יסוד עולם המאחד ומקשר את כל השבטים למלכות.",
          root_ref: "Shaarei Orah, Sixth Gate",
          root_display_he: "שערי אורה שער ו׳",
        },
      ],
      editorial: {
        punct_edits: [
          { raw_pos: CIT1_START, replace_len: 0, text: "”" },
          { raw_pos: CIT1_END, replace_len: 0, text: "“" },
        ],
      },
    },
    {
      seg_index: 3,
      discourse_role: "yesod",
      source_raw: SEG3_RAW,
      source_nikud: SEG3_NIKUD,
      step_he: "יסוד חילוק השבטים",
      resolves_kushya_ids: ["k1"],
    },
    {
      seg_index: 4,
      discourse_role: "tirutz",
      source_raw: 'ואכן שכם לשון חלק כמ"ש אחלקה שכם, ובעבודת האדם צריך האדם לבטל עצמו אל הכלל ולזכות לאחדות גמורה.',
      source_nikud:
        'וְאָכֵן שְׁכֶם לְשׁוֹן חֵלֶק כמ"ש אֲחַלְּקָה שְׁכֶם, וּבַעֲבוֹדַת הָאָדָם צָרִיךְ הָאָדָם לְבַטֵּל עַצְמוֹ אֶל הַכְּלָל וְלִזְכּוֹת לְאַחְדוּת גְּמוּרָה.',
      step_he: "יישוב עניין שכם ועבודת האדם",
      resolves_kushya_ids: ["k2"],
    },
  ],
  citations: [
    {
      citation_id: "cit-sample-1",
      seg_index: 2,
      category: "tanach",
      citation_mode: "direct_quote",
      display_ref_he: "בראשית ב׳:א׳",
      sefaria_ref: "Genesis 2:1",
      source_anchor: {
        char_start: CIT1_START,
        char_end: CIT1_END,
        exact_text: CIT1_ANCHOR,
      },
      canonical_excerpt_he: CIT1_EXCERPT,
      ellipsis_tail_he: "וְהָאָרֶץ וְכָל־צְבָאָם",
      quote_spans: [spanOf(CIT1_EXCERPT, "וַיְכֻלּוּ הַשָּׁמַיִם")],
      diyuk_check: {
        has_verbal_diyuk: true,
        diyuk_span: spanOf(CIT1_EXCERPT, "וַיְכֻלּוּ"),
      },
      verification: {
        status: "verified_exact",
        method: "blind_llm_consensus",
        confidence: 0.99,
        audit_id: "aud-sample-1",
        accuracy_scores: {
          scorer_version: "acc-1.1",
          composite_score: 0.98,
          weakest_dimension: "surrounding_context",
          triage_tier: "high_confidence",
          dimensions: {
            lexical_fidelity: 0.99,
            relevance: 0.98,
            topic_alignment: 0.97,
            surrounding_context: 0.96,
            work_authority_match: 1.0,
            span_boundary_integrity: 0.99,
            chain_coherence: 1.0,
            chronological_plausibility: 1.0,
          },
          action_flags: [],
          recommended_action: "keep",
        },
      },
      source_text_available: true,
      source_provider: "sefaria",
    },
    {
      citation_id: "cit-sample-2",
      seg_index: 2,
      category: "tanach",
      citation_mode: "direct_quote",
      display_ref_he: "שמות ל״א:י״ז",
      sefaria_ref: "Exodus 31:17",
      source_anchor: {
        char_start: CIT2_START,
        char_end: CIT2_END,
        exact_text: CIT2_ANCHOR,
      },
      canonical_excerpt_he: CIT2_EXCERPT,
      quote_spans: [spanOf(CIT2_EXCERPT, "וַיִּנָּפַשׁ")],
      source_text_available: true,
      source_provider: "sefaria",
    },
    {
      citation_id: "cit-sample-3",
      seg_index: 3,
      category: "midrash_aggadah",
      citation_mode: "paraphrase",
      display_ref_he: "בראשית רבה פ״ד:ה׳",
      sefaria_ref: "Bereshit Rabbah 84:5",
      source_anchor: {
        char_start: CIT3_START,
        char_end: CIT3_END,
        exact_text: CIT3_ANCHOR,
      },
      canonical_excerpt_he: CIT3_EXCERPT,
      quote_spans: [spanOf(CIT3_EXCERPT, "שְׁכֶם מָקוֹם מוּכָן לְפֻרְעָנוּת")],
      extra_anchors: [
        {
          char_start: CIT3_EXTRA_START,
          char_end: CIT3_EXTRA_END,
          exact_text: CIT3_EXTRA_ANCHOR,
          excerpt_he: CIT3_EXTRA_EXCERPT,
          quote_spans: [spanOf(CIT3_EXTRA_EXCERPT, "צוּרָה שְׁלֵימָה בִּפְנֵי עַצְמָהּ")],
        },
      ],
      source_text_available: true,
      source_provider: "sefaria",
    },
  ],
  parallels: [
    {
      parallel_id: "par-sample-1",
      seg_index: 2,
      scope: "segment",
      rhetorical_stance: "yesod_lineage",
      stratum: "polish_pshischa_kotzk_sochatchov",
      target_work: {
        sefer_he: "שפת אמת",
        author_he: "רבי יהודה אריה לייב אלתר מגור",
        intellectual_stream: "kotzk_gur_peshischa",
      },
      sefaria_ref: "Sefat Emet, Genesis, For Chanuka 4:12",
      display_ref_he: 'שפת אמת, בראשית, לחנוכה תרל"ד',
      relationship_type: "parallel_synthesis",
      tier: "iyun",
      one_line_note_he: "השפת אמת מקשר בין אחדות ישראל לאור השבת וחנוכה.",
      also_in_anthology: ["ליקוטי יהודה וישב"],
    },
  ],
  self_refs: [
    {
      self_ref_id: "sr-sample-1",
      seg_index: 2,
      target_maamar_id: "bereishis-5670-01",
      display_ref_he: "בראשית תער״א",
    },
  ],
  composite_threads: [
    {
      thread_id: "ct-sample-1",
      seg_index: 3,
      dibur_hamatchil_he: "דשכם מקום מוכן לפורענות",
      title_he: "סוגיית שכם ואחדות השבטים תחת בחינת יוסף ושבת",
      synthesis_he: "שכם לשון חלוקה לעומת התכללות השבטים בבחינת יוסף ושבת.",
      sugya_dossier_id: "dos-bereshit-rabbah-84-5",
      steps: [
        {
          stratum: "chazal_piyyut_midrash",
          rhetorical_stance: "yesod_lineage",
          display_ref_he: "בראשית רבה פ״ד:ה׳",
          sefaria_ref: "Bereshit Rabbah 84:5",
          note_he: "שכם מקום מוכן לפורענות.",
        },
        {
          stratum: "polish_pshischa_kotzk_sochatchov",
          rhetorical_stance: "complementary_elaboration",
          display_ref_he: 'שפת אמת, בראשית, לחנוכה תרל"ד',
          sefaria_ref: "Sefat Emet, Genesis, For Chanuka 4:12",
          note_he: "אחדות השבטים בבחינת שבת.",
        },
      ],
    },
  ],
};

export const SAMPLE_SUGYA_DOSSIERS: SugyaDossiersDocument = {
  schema_version: "1.0.0",
  generated_at: "2026-12-26T00:00:00Z",
  stats: {
    dossier_count: 1,
    total_occurrences: 2,
    deduplicated_occurrence_count: 1,
    multi_stratum_count: 1,
  },
  dossiers: [
    {
      dossier_id: "dos-bereshit-rabbah-84-5",
      title_he: "שכם מקום מוכן לפורענות ואחדות השבטים",
      anchor_ref: "Bereshit Rabbah 84:5",
      anchor_display_he: "בראשית רבה פ״ד:ה׳",
      primary_maamar_id: "vayeshev-5671-01",
      primary_seg_index: 3,
      synthesis_he: "שכם לשון חלוקה מול התכללות השבת ויוסף.",
      witnesses: [
        {
          stratum: "chazal_piyyut_midrash",
          rhetorical_stance: "yesod_lineage",
          display_ref_he: "בראשית רבה פ״ד:ה׳",
          sefaria_ref: "Bereshit Rabbah 84:5",
          role_note_he: "שכם מקום מוכן לפורענות.",
        },
      ],
      occurrences: [
        {
          maamar_id: "vayeshev-5671-01",
          section_id: "vayeshev",
          year_he: 'תרע"א',
          seg_index: 3,
          is_primary_note: true,
        },
        {
          maamar_id: "vayeshev-5674-01",
          section_id: "vayeshev",
          year_he: 'תרע"ד',
          seg_index: 2,
          is_primary_note: false,
        },
      ],
    },
  ],
};

export const SAMPLE_BLUEPRINT_MATCHES: BlueprintMatchesDocument = {
  schema_version: "1.0.0",
  generated_at: "2026-12-26T00:00:00Z",
  stats: {
    total_maamarim_indexed: 2,
    pair_count: 1,
    cross_parsha_pair_count: 1,
    external_piece_pair_count: 0,
  },
  matches: [
    {
      match_id: "bpm-vayeshev-5671-01-chanukah-5671-01",
      source_maamar_id: "vayeshev-5671-01",
      target_kind: "shem_mishmuel_maamar",
      target_id: "chanukah-5671-01",
      target_maamar_id: "chanukah-5671-01",
      target_display_he: "חנוכה תרע״א מאמר א׳",
      is_cross_parsha: true,
      arc_signature: "kushya->yesod->tirutz",
      arc_similarity: 0.9,
      concept_similarity: 0.85,
      combined_score: 0.88,
      rhetorical_stance: "complementary_elaboration",
      shared_operators: [],
      shared_musag_ids: [],
      stage_alignments: [],
      summary_he: "מבנה טיעון מקביל המקשר בין התכללות השבת לאחדות השבטים.",
    },
  ],
};

export const SAMPLE_GRAPH: GraphDocument = {
  lineage_triads: [
    {
      triad_id: "trd-sample-sefat-emet",
      maamar_id: "chanukah-5671-01",
      title_he: "חכמת התורה ואור חנוכה",
      parsha_id: "chanukah",
      year_he: 'תרע"א',
      root_nodes: [
        {
          parallel_id: "par-chanukah-5671-01-03",
          source_text_available: true,
          target_sefer_he: "שפת אמת",
          author_he: "רבי יהודה אריה לייב אלתר מגור",
          intellectual_stream: "kotzk_gur_peshischa",
          sefaria_ref: "Sefat Emet, Genesis, For Chanuka 4:12",
          display_ref_he: 'שפת אמת, בראשית, לחנוכה תרל"ד',
          relationship_type: "parallel_synthesis",
          seg_index: 4,
          one_line_note_he: "קשר בין אור התורה והדלקת נר חנוכה.",
        },
      ],
      avnei_nezer_nodes: [
        {
          parallel_id: "par-sample-an",
          source_text_available: false,
          target_sefer_he: "אבני נזר",
          author_he: "רבי אברהם בורנשטיין מסוכטשוב",
          intellectual_stream: "sochatchov_avnei_nezer",
          sefaria_ref: "External:אבני נזר",
          display_ref_he: "אבני נזר",
          relationship_type: "lineage_root",
          seg_index: 4,
        },
      ],
    },
    {
      triad_id: "trd-sample-maharal",
      maamar_id: "vayeshev-5671-01",
      title_he: "תפארת ישראל",
      parsha_id: "vayeshev",
      year_he: 'תרע"א',
      root_nodes: [
        {
          source_text_available: true,
          target_sefer_he: "מהר״ל",
          author_he: "מהר״ל מפראג",
          intellectual_stream: "maharal",
          sefaria_ref: "Gur Aryeh on Genesis 37:1",
          display_ref_he: "גור אריה בראשית ל״ז:א׳",
          relationship_type: "parallel_synthesis",
          seg_index: 2,
        },
      ],
    },
  ],
};
