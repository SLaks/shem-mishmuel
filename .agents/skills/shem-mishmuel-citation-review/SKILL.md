---
name: shem-mishmuel-citation-review
description: Unified frontier-model audit of imported Shem MiShmuel shards for nikud (`source_nikud`) vocalization and grammatical fidelity, citation relevance, primary-source authority precedence, highlighted-span alignment, cross-compartment link non-duplication, parallels/expounders insightfulness, self-refs, rashei tevos, typos, kushyos, bundled-maamar splits, theme memberships, and Yom Tov generalizability using a standardized 0-4 scoring scale and 35-point checklist (`A1–D35`). Activate whenever reviewing imported works for text, nikud, citation, span, link, theme, or parallel quality.
---

# Shem MiShmuel Unified Text, Nikud, Citation, Link & Parallel Review

## Purpose & When to Use

Use this skill to run reproducible, exhaustive quality audits on imported *Shem MiShmuel* JSON shards (`data/maamarim/**/*.json`) covering **every layer** of the text and critical apparatus:
- **Nikud (`source_nikud`) & textual fidelity**: consonant-lock integrity, homograph disambiguation, binyan/voice/valency (including *nifal* vs. active *qal*/*piel*/*hifil* before `אֶת`, *hufal* `מוּ-` vs. spurious cholem `*מוֹ-`, and quadriliteral *piel* `מְ-` vs. impossible `*מַ-`), construct (*smichut*) vs. absolute state (`וּכְמָשָׁל מֶלֶךְ שֶׁ-`), singular *nisba* `-ִי` vs. construct plural `-ֵי` (`חוּמְרִי מְאֹד`), abstract `-וּת` vs. plural `-וֹת`/`-ֻיּוֹת` (`בְּדַקּוּת`, `הַגָּלֻיּוֹת`), infinitive construct + 3ms `-וֹ` vs. 3pl `-וּ` (`עַל הִתְרַחֲקוֹ`), pronominal/possessive/plural suffixes (`-וֹ` vs. `-וּ`, `-ָיו` singular vs. plural, `וַאֲחֵי` vs. `וַאֲחִי`, `-ָם` vs. `-ִים`, `אִתָּם` vs. `אַתֶּם`), `שׁ` vs. `שׂ`, Tanach/liturgical/Targum pointing, Aramaic/*Zohar* morphology, geresh-truncated stems (`יְחַיֶּ'`, `לְפָנֶי'`, `הָיָ'`), Torah & Yom Tov proper nouns, unvocalized tokens, and phonological laws.
- **Citations & canonical primary-source selection**: relevance, predicative worthiness/helpfulness (rejecting entity-only/proper-noun-only/quantifier-only `cit-mem-*` & `implicit_allusion` matches), primary-source precedence (Tanach over Midrash/anthology wrappers when quoting a plain verse or biblical narrative paraphrase; Tanach/Chazal/*Zohar*/Rishonim over supercommentary, secondary anthology like *Midrash Lekach Tov* / *Midrash Aggadah* / *Yalkut Shimoni* / *Otzar Midrashim*, or Acharon shadows), resolving locus-less `External:` stubs for digitized commentators (*Rashi*, *Sforno*, *Ramban*, *Ibn Ezra*, *Or HaChaim*, *Alshich*, *Tosafot*), homonym/author disambiguation, chronological chain validity (`cited_via` / `chain_children`), year-based *Sefat Emet* / *Shem MiShmuel* refs, URL/provider parity, and excerpt centering.
- **Highlighted spans & editorial apparatus**: `source_anchor` (`⟦C1:...⟧`), `extra_anchors` (`⟦C1.1:...⟧`), `self_refs` (`⟦S1:...⟧`), diplomatic print `typos` (`⟦T1:...⟧` `צ״ל`), inside-excerpt `quote_spans` (`«...»` without trailing/leading repeated-word overshoot), `diyuk_span` (`⟪...⟫`), laminar nesting, `rashei_tevos`, `glosses_he`, `biur_notes`, `step_he`, `mavo.kushyos` <-> `resolves_kushya_ids`, **bundled/unsplit separate *maamar* boundaries** (`עוד יש לומר בענין...` / intra-shard `"במאמר הקדום"`), **`theme_memberships` coverage & accuracy**, and `editorial` (`punct_edits` curly quotes and `¶[n]` `sub_segments` splits).
- **Cross-compartment link integrity & non-duplication**: verifying that `citations[]`, `extra_anchors[]`, `self_refs[]`, `parallels[]`, `expounding_sources[]`, `quoted_in_witnesses[]`, `collective_witnesses[]`, `mavo.opening_anchor`, `correspondences`, `composite_threads`, and `theme_memberships[]` are accurate, relevant, non-duplicative within and across compartments, and free of self-loops or orphan locators.
- **Parallels & expounders**: whether each parallel/expounder is genuinely insightful, adds a new conceptual mechanism or contrast beyond already-cited base sources, uses the appropriate canonical source and relationship label, and frames its contribution accurately.
- **Cross-corpus & Yom Tov generalizability**: ensuring every fix generalizes across all 68 sections, including Torah *parshiyos* and all *Yomim Tovim* (*Pesach*, *Shavuos*, *Rosh Hashanah*, *Yom Kippur*, *Sukkos*, *Purim*, *Arba Parshiyos*, *Chanukah*).

Activate this workflow:
- After importing a new *Parsha* / *Moed* range (`--run-dir`).
- During agentic review-and-fix loops across stratified samples of *maamarim*.
- After systemic changes to vocalization/nikud, citation retrieval, chain building, highlighting, editorial sync, splitter boundaries, theme discovery, expounders, or parallel selection.

---

## Step 0 — Run Zero-LLM Global Pre-Check Telemetry First

Before sampling for LLM reading, run all zero-LLM deterministic corpus scanners:

```powershell
uv run python scripts/ingest_user_report.py --audit-process
uv run python scripts/prepare_citation_review_packets.py --audit-all
uv run python scripts/validate_data.py
```

These report exact corpus-wide counts across **all** deterministic text, nikud, structure, theme, link, and apparatus defect classes:
- **Nikud, structure & textual apparatus (`smlib.nikud_audit` + splitter/theme/RT/typo checks)**: `unsplit_separate_maamar`, `invalid_theme_membership`, `nikud_consonant_drift`, `unvocalized_hebrew_token`, `phonologically_impossible_nikud`, `nikud_homograph_or_syntactic_trap` (including Hitpael infinitive `-וּ`/`-וֹ`, singular/plural Niphal before `אֶת`, singular *nisba* `-ֵי`/`-ִי`, quadriliteral *piel* `*מַ-`, and *hufal* `*מוֹ-`), `rashei_tevos_offset_mismatch`, `rashei_tevos_implausible_expansion`, `typo_offset_mismatch`, `gloss_rt_overlap`, `kushya_resolution_mismatch`.
- **Citations, worthiness, chains, URLs & spans**: `mid_word_anchor_slice`, `unbalanced_bracket_span`, `non_laminar_crossing`, `anchor_span_boundary_drift`, `right_edge_swallowed_dangling_anchor`, `unworthy_non_predicative_quote_memory`, `undischarged_explicit_verse_cue`, `unresolved_digitized_commentator`, `raw_otzaria_chunk_ref`, `chapter_index_year_work_ref`, `post_1926_anachronism`, `unattributed_tier5plus`, `supercommentary_or_secondary_shadow` (all registered secondary anthologies and supercommentaries), `non_quote_external_stub`, `liturgy_cited_via`, `tier5plus_cited_via`, `inverted_citation_chain`, `stale_or_mismatched_source_url`, `paraphrase_verified_girsa`, `editorial_parity_issue`, `garbled_angle_label`, `ungrounded_angle_label`, `missing_long_quote_spans`, `overwide_quote_spans`, `quote_span_highlight_overshoot`, `quote_span_drops_leading_negation`, `crossing_quote_diyuk_spans`, `anaphoric_zohar_no_referent`, `scorer_escalate_or_flags`.
- **Within- & cross-compartment link duplication and integrity**: `duplicate_same_seg_ref`, `duplicate_paragraph_concept`, `intra_maamar_work_split`, `duplicate_parallel_ref`, `parallel_duplicates_citation`, `parallel_duplicates_self_ref`, `expounder_duplicates_link`, `self_ref_integrity_issue`, `quote_only_parallel`.

---

## Step 1 — Stratified Random Sampling & Pre-Rendered Vocalized Packet Generation

Generate compact, pre-rendered, byte-capped Markdown packets (`<= 40,000` bytes by default, hard-capped `<= 44,000` bytes so `read_file` never paginates). Pre-rendering projects raw character offsets onto consonant-locked **`source_nikud`** via `build_raw_to_pointed_map()` (mirroring `web/hebrew-text.ts`) without ever splitting base consonants from trailing combining marks, inserting `¶[n]` sub-segment breaks, editorial punctuation (`”`/`“`), `⟦C1:...⟧` (`citations`), `⟦C1.1:...⟧` (`extra_anchors`), `⟦S1:...⟧` (`self_refs`), and `⟦T1:...⟧` (`typos`) in a single sorted offset sweep alongside `«...»` (`quote_spans`), `⟪...⟫` (`diyuk_span`), `theme_memberships`, and full apparatus metadata.

Write packets to a scratch directory outside tracked repo paths (keeping `git status` clean):

```powershell
uv run python scripts/prepare_citation_review_packets.py `
  --seed 20261229 `
  --per-section 2 `
  --exclude-ids miketz-5671-01 `
  --out-dir <SCRATCH_DIR>/citation_review_packets
```

Read `<SCRATCH_DIR>/citation_review_packets/manifest.json` to inspect sampled IDs (verifying stratification across both Torah *parshiyos* and *Yomim Tovim*), byte sizes, counts, and deterministic pre-check alerts before dispatching reviewers. Pass `--exclude-ids` on subsequent loop iterations to guarantee a strictly disjoint fresh sample.

---

## Step 2 — Standardized Reusable Scoring Scale & Rubric

Every reviewer scores each maamar on **Scale A (Citations & Spans)**, **Scale B (Parallels & Expounders)**, and **Scale D (Nikud & Textual Apparatus)** from `0` to `4`, classifies every defect using **Scale C (Severity)**, and assigns an overall **Health Band**.

### Scale A — Citation, Link & Span Quality (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **A1. Relevance & Helpfulness** | Every citation/self-ref is pertinent, worthy, and illuminates the text; zero entity-only/glue clutter | Almost all helpful; 1 minor borderline or trivial citation | Several off-topic, non-predicative entity-list, glue, or unhelpful citations diluting readability | Frequent irrelevant/unworthy citations or major missing core quotes | Systemic off-topic hallucinations or core authorities missing |
| **A2. Sourcing & Primary Authority Fidelity** | Canonical primary sources honored (Tanach over Midrash wrappers on plain verses; Chazal/Zohar/Rishonim over anthologies/shadows), digitized commentators resolved to exact verse, clean Hebrew refs, valid chains & URLs | 1 minor secondary-witness or ref-formatting imperfection | Multiple secondary/anthology/supercommentary hijacks, bare `External:` digitized commentators, inverted chains, or unattributed Tier 5+ refs | Wrong authors/homonyms, chapter-index year-work refs, URL/provider mismatch, or Otzaria chunk leaks | Fabricated, anachronistic (post-1926), or contradictory attributions |
| **A3. Anchor, Highlight & Wording Alignment** | Exact `⟦C...⟧`/`⟦S...⟧` bounds (no duplicate-word/speech-subject prefix or post-period gloss tail), clean `«quote_spans»` (no repeated-word overshoot) and `⟪diyuk_span⟫`, balanced curly quotes and `¶` breaks | 1–2 tiny boundary trims or missing minor `quote_spans` | Recurring introducer/speech-subject/post-period swallowing, `«...»` 1-word overshoot, or quote-mark slip | Broken/holey spans, mis-centered excerpts, unbalanced brackets, or mid-word slices | Severe crossing overlaps, self-loops, or garbled wording/markup |
| **A4. Completeness & Cross-Link Non-Redundancy** | All explicit/inner/vague/self-refs (incl. `המד״א`/`כמ״ש` + 1-letter variants) linked cleanly; zero duplicates within or across compartments | 1 minor omission or redundant item | Noticeable missing inner verses/`self_refs`, duplicate refs, or cross-compartment echo | Multiple missed explicit sources, concept over-linking, or intra-maamar work splits | Major unlinked authorities alongside pervasive cross-compartment duplication |

### Scale B — Parallels & Expounders Quality (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **B1. Insightfulness & New Angle** | Every parallel/expounder adds a genuinely fresh mechanism, contrast, or lineage insight beyond cited sources; zero duplicate links | Mostly insightful; 1 mild overlap or predictable echo | Mix of insightful items and shallow keyword echoes or repetitive angles | Mostly quote-only repetitions, duplicates of citations/self-refs, or loose topical links | Purely quote-only, circular, or unrelated matches |
| **B2. Annotation, Source & Framing Fidelity** | Crisp `footnote_he`, `guiding_question_he`, and `explanation_he`; states new angle clearly; right canonical work, `tier`, `relationship`, `stance`, and year-based SE/SM refs | Minor wording softness or 1 slight `tier` drift | Generic notes that summarize without stating the new angle, or 1 inaccurate `relationship`/`stance` | Misrepresents target excerpt, chapter-index year-work ref, wrong author, or wrong `iyun` promotion | Contradicts target text, leaks raw chunk IDs, or fabricates claims |

*(If a maamar has `0` parallels and `0` expounders, mark B1/B2 as `N/A` and average A1–A4 + D1–D2.)*

### Scale D — Nikud & Textual Apparatus Fidelity (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **D1. Nikud Vocalization & Grammar Fidelity** | 100% consonant-locked; accurate homographs, binyan/voice/valency, smichut, nisba `-ִי`/`-ֵי`, infinitive `-וֹ`/`-וּ`, `-וּת`/`-וֹת`/`-ֻיּוֹת`, `שׁ`/`שׂ`, Tanach/Liturgy/Aramaic/Zohar forms, and proper nouns | 1–2 minor vocalization slips that do not distort core meaning | 3–5 vocalization errors (homograph, smichut, suffix, nisba, or binyan flips) or 1 unvocalized word | Frequent wrong homographs/binyanim, broken Aramaic/biblical pointing, or phonological impossibilities | Consonant drift against `source_raw`, pervasive unvocalized stretches, or unreadable nikud |
| **D2. Structure, Themes, Rashei Tevos, Typos & Apparatus** | Properly split single discourse (no bundled 2nd maamar), accurate `theme_memberships`, exact `rashei_tevos`, clean diplomatic `typos` (`צ״ל`), non-obvious `glosses_he`/`biur_notes`, synced `kushyos` & `step_he` | 1 minor RT nuance, missing secondary theme suggestion, or minor `step_he` softness | Bundled-split ambiguity, mismatched/missing obvious `theme_memberships`, 2–3 RT errors, missed obvious print typo (`ם`/`ס`, `ד`/`ר`), or kushya mismatch | Unsplit bundled separate maamar, offset-shifted RTs/typos, wrong contextual RT meaning, or broken editorial quotes | Corrupted offsets, consonant-mutated text instead of diplomatic `צ״ל`, or broken structure |

### Scale C — Defect Severity & Maamar Health Bands

**Defect Severity Levels**:
- **`P0` (Critical)**: Unsplit bundled separate *maamar* inside one shard (`עוד יש לומר בענין...` opening a fresh discourse), `source_nikud` consonant drift vs. `source_raw`, offset-mismatched `rashei_tevos`/`typos`, wrong/irrelevant/anachronistic source, non-predicative entity-list hallucination (`והאבות ומשה רבינו -> Hasagot HaRamban`), wrong author/homonym, quote-only parallel, chapter-index *Sefat Emet*/*Shem MiShmuel* ref, raw Otzaria chunk ID, non-quote TOC/encyclopedia external stub, crossing span overlap, unbalanced bracket/paren span, mid-word slice, garbled `angle_label_he`, `verified_girsa_variant` on paraphrase/allusion, or severe editorial quote corruption.
- **`P1` (Major)**: Meaning-changing `source_nikud` error (wrong homograph, passive *nifal* before transitive `אֶת` like `יִסָּתְמוּ אֶת`/`יִגָּמֵר אֶת`, *hufal* `*מוֹבְנֶה` for `מוּבְנֶה`, quadriliteral *piel* `*מַקְטְרִיגִים` for `מְקַטְרִיגִים`, infinitive construct `-וּ` for `-וֹ` like `עַל הִתְרַחֲקוּ`, singular *nisba* `-ֵי` for `-ִי` like `חוּמְרֵי מְאֹד`, abstract `-וֹת` for `-וּת` like `בְּדַקּוֹת` or `הַגְלָיוֹת` for `הַגָּלֻיּוֹת`, `וְהָרַע לַעֲשׂוֹת` for `וְהֵרַע`, `וְכִמְשַׁל` for `וּכְמָשָׁל`, `וַאֲחִי` for `וַאֲחֵי`, wrong `שׁ`/`שׂ`, corrupted Tanach/Aramaic/liturgical vocalization), unvocalized Hebrew word, phonologically impossible nikud, missed diplomatic `צ״ל` print typo (`וּבְסִים` for `וּבָסִיס`), wrong contextual `rashei_tevos` expansion, secondary anthology (*Midrash Lekach Tov*, *Midrash Aggadah*, *Yalkut Shimoni*, *Otzar Midrashim*) or Midrash wrapper (*Pesikta DeRav Kahana*) shadowing a primary Tanach verse or earlier Chazal witness, bare locus-less `External:` stub for a digitized Sefaria commentator (*Rashi*, *Sforno*, *Ramban*, *Ibn Ezra*, *Or HaChaim*, *Alshich*, *Tosafot*), verbatim-primary anchor boundary leak (speech-subject prefix, duplicate-stem framing prefix, or post-period gloss tail), inside-excerpt `«quote_spans»` extra repeated-word overshoot, inverted `cited_via` chain, URL/provider mismatch, cross-compartment duplicate link, missing explicit authority / `המד״א` / `כמ״ש` verse (incl. 1-letter memory variant like `תבוז`/`תבוס`) / core `self_ref`, invalid/mismatched `theme_memberships`, missing `quote_spans` on long (`>= 18`-word) excerpt, anaphoric *Zohar* missing `[...]` referent, `kushya` resolution mismatch, or clearly non-insightful / inaccurate parallel framing.
- **`P2` (Moderate)**: Missing candidate recurring cross-parsha `theme_memberships` constellation, minor non-meaning-altering vocalization imperfection, minor anchor boundary overshoot/undershoot (1–2 words), overwide `quote_spans` (`> 82%`), generic parallel note not stating new angle, minor `tier` drift (`iyun` vs `ayen_od`), gloss overlapping `rashei_tevos`, or borderline clutter citation.
- **`P3` (Polish)**: Stylistic refinement, nicer `dibur_hamatchil_he` / `guiding_question_he` / `step_he` phrasing, optional extra angle or wording polish.

**Maamar Health Bands (Mean of Scored Dimensions `A1..A4`, `B1..B2` when applicable, `D1..D2`)**:
- **`3.6–4.0` — Publication-Grade**: Ready for readers as-is.
- **`3.0–3.5` — Solid**: Minor targeted polish only.
- **`2.3–2.9` — Targeted Remediation**: Queue systemic classes for generalized pipeline fix and shard refresh.
- **`< 2.3` — Systemic Defect (Stop-the-Line)**: Pause imports, isolate pipeline root cause, fix + add regression test, rerun affected stage.

---

## Step 3 — Complete 35-Point Unified Audit Checklist (`A1–D35`)

### A. Citation Relevance, Primary-Source Authority & Excerpts (`A1–A9`)
- **`A1` Irrelevant / Off-Topic Citation**: Source does not actually discuss the claimed topic or argument.
- **`A2` Unworthy Prose / Entity-Only / Quantifier-Only / Glue Citation**: Citing boilerplate transitions (`והנה ידוע מה שאמרו ז״ל`), ordinary Rabbinic idioms (`יותר מהראוי לו`), generic conceptual phrases (`חילול שם שמים בדבר`), or **non-predicative entity/proper-noun/quantifier lists** (`והאבות ומשה רבינו`, `אברהם יצחק ויעקב`, `כל אחד ואחד`) in `cit-mem-*` / `implicit_allusion` when no distinctive predicative clause or unique *chiddush* is quoted.
- **`A3` Secondary, Supercommentary, Anthology, or Midrash-Wrapper Hijack Over Primary Source**:
  - **Midrash/Talmud wrapper or secondary anthology shadowing a plain Tanach verse or biblical event paraphrase**: e.g., citing *Pesikta DeRav Kahana* on verbatim `מי ה' אשר אשמע בקולו וגם את ישראל לא אשלח` instead of `Exodus 5:2`, or citing *Midrash Aggadah* on `הקדים אפרים למנשה` instead of `Genesis 48:20` when no distinctive Midrashic *derashah* is quoted.
  - **Secondary anthology or supercommentary shadowing primary Chazal/Rishon**: *Midrash Lekach Tov*, *Midrash Aggadah*, *Yalkut Shimoni*, *Otzar Midrashim*, *Ein Yaakov*, *Gur Aryeh*, *Siftei Chakhamim*, *Matok MiDvash*, *Ohr HaChammah*, *Yefe Toar*, *Maharzu*, *Chiddushei HaRadal*, *Etz Yosef*, or Chassidic Acharon shadowing Tanach, Mishnah/Bavli/Yerushalmi, classical Midrash (*Midrash Rabbah*, *Mechilta*, *Sifra*, *Sifrei*, *Tanchuma*), *Zohar*, or explicit Rishon.
- **`A4` Homonymous Title / Wrong-Author Collision**: Arizal *Likkutei HaTorah* mapped to Chabad *Likkutei Torah* (1812), Talmudic `אר״י` (`אמר רבי יונתן/יוחנן`) mapped to *Arizal*, *Siftei Kohen on Torah* confused with Shach, *Maharsha* `Chidushei Agadot on <Tractate>` confused with *Maharal*, *Rabbeinu Yonah* vs. *Tosafot*, or wrong *Sefer HaChinuch* / *Zohar* stratum.
- **`A5` Wrong Witness / Rare-Word Mismatch**: Citation matches common words while missing the distinctive rare word or *diyuk* target (`טפסר`, specific *halachic* qualifier, or holiday locus).
- **`A6` Missing Explicit Authority, Midrashic Verse Cue (`המד״א`/`הד״א`), Memory-Variant Verse, or Self-Ref**: Unlinked named authorities (`רמב״ם`, `ספורנו`, `רש״י`, `אלשיך`, `כוזרי`, `תקה״ז`, `מהר״ל`), **Midrashic/Rabbinic verse-proof acronyms** (`המד״א`, `הד״א`, `כמד״א`, `הה״ד`, `דכתי'`) including Piotrków *geresh*-truncated verse endings (`המד״א באחרית הימים תהי'` -> `Ezekiel 38:16`), **explicit `כמ״ש`/`דכתיב` verse quotes with a 1-letter memory/sibilant variant** (`וכמ״ש נפש שבעה תבוז נפת` -> `Proverbs 27:7` `תָּבוּס`), embedded Tanach verses inside Midrash/Rashi, sources named in `glosses_he`/`biur_notes`, ungrounded vague cues, or missing inline `self_refs` (`כבר ביארנו`, `במק״א`, `אשתקד`, `בשם כ״ק אבי אדומו״ר`).
- **`A7` Post-1926 Anachronism or Non-Classical Leak**: Citation to a work composed after 1926 or modern/English secondary commentary, or non-quote TOC breadcrumb / Wikisource encyclopedia blurb.
- **`A8` Unresolved Digitized Commentator Stub or Imprecise Hebrew Reference Label**: **Bare locus-less `External:` / `avail=False` stub for a digitized Sefaria commentator or classical work** (`External:ספורנו על שמות` instead of `Sforno on Exodus 5:2:2`; `External:רש״י על שמות` instead of `Rashi on Exodus 14:19:1`), missing *Hilchot* section on Rambam, 1-indexed Bavli *amud*, raw Otzaria `#N` or `(קטע ...)` chunk label, sequential Sefaria chapter index instead of Hebrew year on *Sefat Emet* or *Shem MiShmuel*, or English book names.
- **`A9` Anaphoric / Context-Starved or Mis-Centered Excerpt**: Pronoun-opening *Zohar* (`ביה`, `איהו`, `אמאי`) missing stitched `[...]` referent, cut-off *diyuk* target, single-letter dangling stub, or `extra_anchors` lacking centered `excerpt_he`.

### B. Highlighted Spans, Alignment, Chains, Redundancies & Editorial Punctuation (`B10–B16`)
- **`B10` Anchor Span Too Long/Short or Verbatim-Primary Boundary Leak**:
  - **Speech-subject or introducer head leak**: Swallowing narrative speaker subjects before the quote (`שאמרו [הגוים] עם ה' אלה ומארצו יצאו` -> trim `הגוים`) or introducers (`אמר`, `פירש״י`, `שכתוב`, `כבמדרש`).
  - **Duplicate-stem framing prefix leak**: Swallowing the preceding prose word when it shares its stem with the quote's opening word (`בבריאת [העולם] עולם חסד יבנה` -> trim `העולם`).
  - **Post-period gloss tail leak**: Crossing a sentence period (`. `) from a verbatim verse/Mishnah lemma into the subsequent Midrashic/Rabbinic comment (`ואלה שמות[. שקולים הן ישראל]` -> trim `. שקולים הן ישראל`, exempting locator abbreviations like `סי.`).
  - Trailing meta/contrast/conjunction tails (`, ולא נאמר`, `אך כ״ז`, `ובזוה״ק`, `עכ״ל`, dangling `וכו'`), dropping a leading witness particle (`כל`, `לא`, `אין`), mid-word slicing, or unbalanced `[`/`]`/`(`/`)`.
- **`B11` Span Holes, Broken Multi-Source Spans & Non-Laminar Crossings**: Internal unlinked hole, split adjacent phrase, partial crossing overlap, tail-swallowing into the next verse, or swallowed inner verse.
- **`B12` Within- & Cross-Compartment Duplicate Links & Concept Over-Linking** (note: `unified_with_self_ref=...` on a parallel indicates intentional UI unification with an inline `self_ref`, and `ext_db_key=...` on an Otzaria/Wikisource parallel is the internal SQLite `ext_ref` key while `display_ref_he` is the user-facing citation label): Identical or overlapping `sefaria_ref` twice in one segment, `implicit_allusion` concept linked multiple times in one paragraph or given `extra_anchors`, `parallels[]` duplicating a `citations[]` or `self_refs[]` target, `expounding_sources[]` duplicating a `citations[]` or `parallels[]` target, duplicate `quoted_in_witnesses`/`collective_witnesses`, or intra-maamar resolved-vs-unavailable split for the same work.
- **`B13` Inside-Excerpt `quote_spans` Overshoot & `diyuk_span` Highlight Bugs**:
  - **Extra repeated-word overshoot in `«quote_spans»`**: Highlighting one extra trailing (or leading) word because the next clause in the witness repeats the quote's opening word (e.g., `Ezekiel 46:1` anchor `וביום השבת יפתח` highlighting `«וּבְיוֹם הַשַּׁבָּת יִפָּתֵחַ וּבְיוֹם»` from `וּבְיוֹם הַחֹדֶשׁ`).
  - Wrong clause highlighted in `«...»`, dropped leading negation before `«...»`, missing `quote_spans` on a long (`>= 18`-word) excerpt, over-highlighting (`> 82%`), crossing/misaligned `diyuk_span` (`⟪...⟫`), or false `verified_girsa_variant` boilerplate on paraphrase/allusion.
- **`B14` Editorial Punctuation & Curly-Quote Misalignment**: Orphan/unbalanced `”`/`“`, curly quotes wrapping introducers/meta-tokens/paraphrases/`implicit_allusion`, mid-word quote, `¶` sub-segment split severing a quote introducer (`שאמרו` / `”יפה שעה`), unsplit oversized (`> 1,600`-char) multi-pivot segment, or stray indirect-question `?`.
- **`B15` Inverted or Anachronistic Citation Chains & Garbled/Ungrounded Angle Labels**: `cited_via` pointing to a chronologically *earlier* stratum than the primary citation, `cited_via` pointing to Tier 5+ Acharonim without explicit disciple/carrier cue, liturgy `cited_via` commentary, cross-block chain stealing, or folded/truncated/ungrounded `angle_label_he`.
- **`B16` Term Gloss (`glosses_he`) & `biur_notes` Quality**: Glosses mirroring or overlapping `rashei_tevos`, explaining plain/obvious Hebrew, repeating within the same maamar, naming an unlinked source, or `biur_notes` stating inaccurate *lomdic*/*Kabbalistic* definitions.

### C. Parallels & Expounders Insightfulness, Sourcing & Framing (`C17–C22`)
- **`C17` Quote-Only / Non-Additive Parallel**: Merely re-quotes an already-cited Midrash, Gemara, or verse without adding original reasoning, mechanism, or application.
- **`C18` Superficial Keyword Echo / Off-Topic Parallel**: Shares a surface word or generic holiday/parsha motif without illuminating the maamar's actual *kushya* or *yesod*.
- **`C19` Redundant / Repetitive Parallel or Expounder**: Multiple parallels or expounders repeat the same angle, or an expounder merely echoes a citation/parallel already shown on the segment.
- **`C20` Weak, Generic, or Inaccurate Annotation Framing**: `footnote_he`, `guiding_question_he`, or `explanation_he` fails to state *what new angle* is added, misrepresents `target_excerpt_he`, assigns a wrong `relationship_type` or `stance` (e.g., `lineage_root` on a later/contemporary work, `disagrees` without genuine dispute), or cites *Sefat Emet*/*Shem MiShmuel* by chapter index instead of Hebrew year.
- **`C21` Miscalibrated Tier (`iyun` vs `ayen_od`)**: Marginal supplementary note promoted to Tier 1 `iyun`, or deep structural parallel buried in Tier 2 `ayen_od`.
- **`C22` Citation & Apparatus Clutter vs. Helpfulness Balance**: Excessive low-value linking around trivial phrases versus clean, high-signal scholarly apparatus.

### D. Nikud (`source_nikud`), Bundled Splits, Themes, Textual Apparatus & Cross-Link Integrity (`D23–D35`)
- **`D23` Homograph & Part-of-Speech Nikud Error**: Vocalizing a consonantal string as the wrong word or POS in context (`בַּחֲזָקָה` legal presumption vs. adverbial `בְּחָזְקָה` "forcefully"; `כִּי בְּרֹעָה הוּא` vs. `בְּרָעָה הוּא`; `וְהָרַע לַעֲשׂוֹת` "and the evil" vs. *hifil* verb `וְהֵרַע לַעֲשׂוֹת`; `אַחֵר שֶׁ-`/`אַחֵר הַ-` "another" vs. preposition `אַחַר`; `בּוֹ קְדוֹשָׁה` fem. adj. vs. noun `קְדוּשָּׁה`; `בִּיוֵן` vs. `בְּיָוָן`; `מִתְאַוֶּה זוֹ` vs. `מִתַּאֲוָה זוֹ`; `שְׁמָהּ` vs. `שָׁמָּה`; `עֲבֵרָה` vs. `עֶבְרָה`; `פֵּירוֹת` vs. `פָּרוֹת`; `פְּרִי הֶחָג` vs. `פָּרֵי הֶחָג`; `הַמָּן` vs. `הָמָן`; `שֶׁעָשׂוּ` vs. `שֶׁעֵשָׂו`; `הָעֵדֶר` vs. `הֶעְדֵּר`; `לְגַלּוֹת` vs. `לְגָלוּת`).
- **`D24` Binyan, Voice, Valency, Quadriliteral/*Hufal* & Abstract `-וּת`/`-וֹת`/`-ֻיּוֹת` Nikud Error**:
  - Passive *nifal* governing transitive `אֶת` + direct object instead of active *qal*/*piel*/*hifil* (`בע"כ יִסָּתְמוּ אֶת פִּיהֶם` -> `יִסְתְּמוּ אֶת`; `בָּזֶה יִגָּמֵר אֶת תְּעוּדָתוֹ` -> `יִגְמֹר אֶת`; `לְהִדָּחוֹת` -> `לְהַדְחוֹת`; `יִחְיֶ' אוֹתוֹ` -> `יְחַיֶּ' אוֹתוֹ`).
  - Spurious cholem on *hufal* participles (`וּמוֹבְנֶה` -> `וּמוּבְנֶה`) or *hifil* patach on 4-radical *piel* participles (`מַקְטְרִיגִים` -> `מְקַטְרִיגִים`).
  - Illegal *keepktivmale* *tsere-yod* (`מְקַבֵּיל`, `הֶכְנֵיעָם` -> `מַקְבִּיל`, `הִכְנִיעָם`).
  - Abstract `-וּת` singular vs. `-וֹת` plural (`בְּגַס אוֹ בְּדַקּוֹת` -> `בְּדַקּוּת`; `כֹּחוֹת חִיצוֹנִיּוּת` -> `חִיצוֹנִיּוֹת`), or `-וּת` plural `-ֻיּוֹת` mispointed as `-ְCָיוֹת` (`כָּל הַגְלָיוֹת` -> `הַגָּלֻיּוֹת`).
  - Coordinated verb tense/person/gender clash (`שֶׁיָּדַע וְיַשְׂכִּיל` / `ח"ו שֶׁיָּדַע` -> `שֶׁיֵּדַע`; 3fs participle coordinated with fs predicate `שֶׁהַנֶּפֶשׁ נִתְפַּעַלְתְּ וּמְהַלֶּלֶת` -> `נִתְפַּעֶלֶת וּמְהַלֶּלֶת`).
- **`D25` Construct (*Smichut*), Singular *Nisba* `-ִי`/`-ֵי`, Infinitive `-וֹ`/`-וּ` & `שׁ`/`שׂ` Nikud Error**:
  - **Singular masculine *nisba* `-ִי` adjective mispointed as construct plural `-ֵי`** after a singular head noun or before a degree modifier / clause break (`בִּלְבוּשׁ חוּמְרֵי מְאֹד` -> `חוּמְרִי מְאֹד`; `אוֹר אֱלֹקֵי מַמָּשׁ` -> `אֱלֹקִי`).
  - **Infinitive construct + 3ms suffix `-וֹ` after a governing preposition (`עַל`, `בְּ-`, `לְ-`, `מֵ-`, `אַחַר`) mispointed as 3pl verb `-וּ`** (`עַל הִתְרַחֲקוּ מֵאֵת ה'` -> `עַל הִתְרַחֲקוֹ`; `בְּהִתְחַזְּקוּ בִּקְדוּשָּׁה` -> `בְּהִתְחַזְּקוֹ`).
  - **Illustrative parable introducer `וּכְמָשָׁל` vs. construct `וְכִמְשַׁל`** (`וְכִמְשַׁל מֶלֶךְ שֶׁנּוֹתֵן...` -> `וּכְמָשָׁל מֶלֶךְ שֶׁנּוֹתֵן...`, including `וּ-` shuruk before mobile shva `כְ-`), or construct vs. absolute state (`וּכְעִנְיָן הַזֶּה` -> `וּכְעִנְיַן`; `קִדּוּשֵׁי עֶלְיוֹן` -> `קְדוֹשֵׁי עֶלְיוֹן`; `בְּרָגֶשׁ אַהֲבָה` -> `בְּרֶגֶשׁ`).
  - **Construct plural `וַאֲחֵי` vs. singular `וַאֲחִי`** (`וַאֲחִי וּמִשְׁפַּחַת הַשַּׁלִּיט` -> `וַאֲחֵי`), singular `אָחִיו` vs. plural `אֶחָיו`, `-וֹ` vs. `-וּ`, `אַתֶּם` vs. `אִתָּם`, `דְּבָרֵינוּ` vs. `דְּבָרֵנוּ`, or wrong `שׁ` vs. `שׂ` dot (`שֶׁכְּלִי` vs. `שִׂכְלִי`).
- **`D26` Tanach, Liturgy, Targum, Aramaic/*Zohar* & Yom Tov Vocalization Error**: Quoted/alluded Tanach words vocalized differently from the Masoretic verse (`סוּר מְרַע` -> `סוּר מֵרָע`, `הַמָּשָׁל וָפַחַד` -> `הַמְשֵׁל וָפַחַד`, `מָה עוֹל` -> `מֶה עָוֶל`, `כִּי בְּרֹעָה הוּא` -> `בְּרָעָה הוּא`), *Siddur*/*Machzor*/*Haggadah*/*Piyyut* phrases mispointed across *Yamim Noraim*, *Shalosh Regalim*, *Purim*, or *Chanukah*, or Aramaic/*Zohar* forms corrupted by Hebrew Nakdan priors (`דֻּומְיָא` -> `דּוּמְיָא`, `וּמֵאֻנִּין` -> `וּמָאנִין`, `יַמִּינָא` -> `יְמִינָא`, `הָוֵי עֹז` -> `הֱוֵי עַז`, `יִדּוּעִין` -> `יְדוּעִין`).
- **`D27` Unvocalized Words, Phonological Impossibilities & Geresh-Truncated Forms**: Multi-letter non-acronym Hebrew words left unpointed (`הגשמיי` -> `הַגַּשְׁמִיִּי`, `לגהינם` -> `לְגֵהִינֹּם`; parenthetical folio locators like `(יח:)` are legitimately unpointed), phonologically illegal combinations (doubled vowels, dagesh in gutturals `אהחע`, `לְפַּרְעֹה` initial shva+BGDKFT dagesh, missing definite-article dagesh `הַגְלָיוֹת`), 3-letter proclitic Definite-Human corruptions (`דִּכְשֶׁהֻאֲדַם` -> `דִּכְשֶׁהָאָדָם`), or broken geresh-apocopated / Divine-Name Piotrków endings (`הי'`, `תהי'`, `יחי'`, `לפני'`, `בחי'`, `שְׁמָהּ' הָיְתָה זֹאת` -> `שֶׁמֵּה'`, `יָבוֹא אֵלֶי' הַנָּבִיא` -> `אֵלִיָּ' הַנָּבִיא` vs. `וְקִרְאוּ אֵלֶי'`).
- **`D28` Consonant-Lock Integrity vs. Print-Variant `צ״ל` Routing (`ם`/`ס`, `ד`/`ר`, `ו`/`י`, `ב`/`כ`, `ה`/`ח`)**: `strip_diacritics(source_nikud)` must equal `strip_diacritics(source_raw)` 100% of the time; genuine Piotrków consonantal print slips (such as final-mem vs. samech `וּבְסִים` -> `צ״ל וּבָסִיס`, `להכנים` -> `צ״ל להכניס`, `המפורשים` -> `צ״ל המפרשים`, `אפו'` -> `צ״ל אפי'`) must keep original consonants in `source_nikud` and be annotated diplomatically in `segments[].typos[]` (`⟦T1:...⟧` `צ״ל`), while false-positive `typos[]` flagging valid Rabbinic/Aramaic/Piotrków orthography must be rejected.
- **`D29` `self_refs` Target Accuracy & Chronological Plausibility**: `self_refs` pointing back to their own segment (self-loop), targeting a non-existent segment/maamar, resolving `אשתקד`/`לעיל`/`במק״א` to a chronologically impossible *later* year or unrelated topic, or duplicating a `citations[]`/`parallels[]` entry.
- **`D30` `rashei_tevos` Offset & Contextual Expansion Accuracy**: Offset-shifted `rashei_tevos`, implausible initials/gematria (`is_plausible_rt_expansion`), or wrong contextual expansion among ambiguous acronyms (`ב״ד`, `יו״ט`, `ר״ה`, `ג״ע`, `מ״מ`, `שמ״ע`, `רמ״א`, `ע״ז`, `אר״י`, `ת״ת` as `תרומה תצוה` after `שובבים`, `[הבכמ]ס'` as `ששים` before `רבוא`/`אלף`/`שנה`/`אותיות`).
- **`D31` `mavo`, `kushyos`, `occasion` & Apparatus Thread Alignment**: `mavo.opening_anchor` wrong or mis-vocalized, `mavo.kushyos[].resolved_in_segs` out of sync with `segments[].resolves_kushya_ids`, inaccurate `occasion` tags, or misleading `correspondences` / `composite_threads`.
- **`D32` Source URL, Provider, Availability & Citation-ID Parity**: `source_provider` contradicting `source_url` domain, malformed Sefaria URLs, `source_text_available=true` with empty/placeholder `canonical_excerpt_he`, stale cross-maamar `citation_id` prefixes (`cit-<sibling_maamar_id>-*`), or bare `External:אבני נזר` where `אאמו״ר`/`אבי אדמו״ר` marks an oral father-tradition (`External:אבני נזר (מסורת בית אבא)`).
- **`D33` Bundled / Unsplit Separate Maamar (`P0`)**: A mid-shard segment (`seg_index >= 2`, not a short concluding `chasima`) that begins an independent new *maamar* (opening with `עוד יש לומר בענין...`, `עוד י״ל בענין...`, `מאמר ב'`, a fresh independent pasuk/Midrash *kushya* after a completed *chasima*, or later segments referring back to earlier segments of the same shard as `"כנ״ל במאמר הקדום"`).
- **`D34` `theme_memberships` Accuracy & Recurring Theme Discovery (`P1`/`P2`)**: Verify that every listed entry in `- **Themes**:` genuinely matches the maamar's *yesod* (`P1` if off-topic/mismatched), and flag (`P2`) when a maamar develops a major recurring *Shem MiShmuel* theme constellation missing from `theme_memberships`.
- **`D35` Undischarged Explicit Verse/Source Cues & Parallel Author-Prose Parity (`P1`)**: Explicit verse/source cues (`המד״א`, `הד״א`, `כמ״ש`, `בש״ע`, `ברמב״ן`, including 1-letter memory variants or *geresh*-truncated quotes) left unlinked, or parallel `footnote_he` / `guiding_question_he` prose misattributing a homonymous work's author (e.g., crediting Maharal on a Maharsha *Chidushei Agadot* parallel).

---

## Step 4 — Parallel Frontier-Model Fan-Out (`Model: "inherit"`)

Dispatch read-only subagents (batching packets across `2–3` parallel workers in a **single turn**) so every *maamar* receives deep Rabbinic Hebrew, grammatical nikud, structural/thematic, and primary-source judgment.

### Reusable Reviewer Prompt Template

```text
You are a senior Rabbinic Hebrew, Masoretic/Rabbinic Nikud, and Chassidic scholarship reviewer auditing pre-rendered Shem MiShmuel review packet(s) for:
1. Proper נקודות (`source_nikud` vocalization, homographs, binyan/voice/valency incl. Niphal-before-`את`, Hufal `מוּ-` vs `*מוֹ-`, 4-radical Piel `מְ-` vs `*מַ-`, construct/smichut incl. `וּכְמָשָׁל מֶלֶךְ שֶׁ-` & `וַאֲחֵי` vs `וַאֲחִי`, singular nisba `-ִי` vs `-ֵי` like `חוּמְרִי מְאֹד`, infinitive+3ms `-וֹ` vs `-וּ` like `עַל הִתְרַחֲקוֹ`, abstract `-וּת` vs `-וֹת`/`-ֻיּוֹת` like `בְּדַקּוּת` & `הַגָּלֻיּוֹת`, shin/sin, Tanach/liturgical/Targum quotes, Aramaic/Zohar morphology, Yom Tov & Torah proper nouns, unvocalized words, phonological rules, consonant-lock vs diplomatic `צ"ל` print typos like `ם`/`ס` `וּבְסִים -> וּבָסִיס`, and contextual `rashei_tevos`).
2. Discourse boundaries, Themes (`theme_memberships`), Citations, spans, parallels, expounders, self-refs, and all links:
   - Bundled separate maamarim (`עוד יש לומר בענין...` mid-shard or `"במאמר הקדום"` referring to earlier segments of the same shard).
   - `theme_memberships` accuracy & missing major recurring Shem MiShmuel themes.
   - Citation relevance & predicative worthiness (rejecting entity/proper-noun/quantifier-only `cit-mem-*` & `implicit_allusion` matches like `והאבות ומשה רבינו` or `אברהם יצחק ויעקב`).
   - Canonical primary-source precedence (preferring the primary Tanach verse over Midrash/anthology wrappers like *Pesikta DeRav Kahana* or *Midrash Aggadah* when quoting a plain verse or biblical narrative paraphrase like `הקדים אפרים למנשה`; preferring primary Tanach/Chazal/Zohar/Rishonim over secondary anthologies like *Midrash Lekach Tov*, *Midrash Aggadah*, *Yalkut Shimoni*, *Otzar Midrashim*, or supercommentaries).
   - Resolving bare locus-less `External:` stubs for digitized commentators (*Rashi*, *Sforno*, *Ramban*, *Ibn Ezra*, *Or HaChaim*, *Alshich*, *Tosafot*) and catching unlinked explicit cues (`המד"א`/`הד"א` + geresh truncations like `תהי'`, `כמ"ש` with 1-letter memory variants like `תבוז`/`תבוס`).
   - Exact `⟦C...⟧` anchor bounds (no speech-subject head `[הגוים]`, no duplicate-stem framing head `[העולם] עולם חסד יבנה`, no sentence-period crossing `ואלה שמות[. שקולים הן ישראל]`) and exact `«quote_spans»` (no 1-word repeated-token overshoot like `«וּבְיוֹם הַשַּׁבָּת יִפָּתֵחַ [וּבְיוֹם]»`).

Assigned packet file(s) (read ONLY your assigned packet file(s); do NOT read scripts/, schema/, data/, or local_db/; never spawn nested subagents):
- `<ABS_PACKET_PATHS>`

Packet markup legend (projected onto consonant-locked `source_nikud`):
- `¶[n]` = editorial sub-segment break
- `⟦C1: ... :C1⟧` = exact `source_anchor` bounds relative to editorial `”`/`“` quotes (`⟦C1.1:...⟧` = `extra_anchors`, `⟦S1:...⟧` = `self_refs`, `⟦T1:...⟧` = diplomatic print `typos`)
- `«...»` = `quote_spans` highlighted inside `canonical_excerpt_he`
- `⟪...⟫` = `diyuk_span` highlighted inside `canonical_excerpt_he`

Score EVERY maamar in your packet(s) on a 0-4 scale across all 8 dimensions (`A1..A4`, `B1..B2` or `N/A`, `D1..D2`), assign Health Band (`3.6-4.0` Publication-Grade | `3.0-3.5` Solid | `2.3-2.9` Targeted Remediation | `<2.3` Systemic Defect) and Severity (`P0` | `P1` | `P2` | `P3`), applying the complete 35-point checklist (`A1-D35`).

Ignore non-defects: consonant-locked Piotrkow plene/defective spellings (never ask `source_nikud` to add/remove letters; route genuine print typos like `ובסים` to `D28` `typos[]` `צ"ל`), standard acronyms (`ע"י`, `בחי'`, `הי'`), parenthetical daf locators (`(יח:)`), and purely stylistic kamatz-katan (`חָכְמָה`/`חׇכְמָה`) or optional ktiv-malei dagesh variants.

Return strictly these 5 concise Markdown sections:
1. **Per-Maamar Scorecard**: `maamar_id | A1 | A2 | A3 | A4 | B1 | B2 | D1 | D2 | Avg | Band | P0/P1/P2/P3`
2. **Verified Nikud & Print-Typo Defects (`D23-D28`)**: `maamar_id | seg | sev | checklist | current_pointed_with_context | corrected_pointed_or_tzal | defect_and_generalizable_rule`
3. **Verified Structure, Theme, Citation, Span, Link & Apparatus Defects (`A1-B16`, `D29-D35`)**: `maamar_id | seg | target_id | sev | checklist | exact_text_or_span | defect | suggested_fix`
4. **Parallels & Expounders Audit (`C17-C22`)**: `maamar_id | id | kind (parallel/expounder) | tier | B1 | B2 | verdict (Keep/Demote/Rewrite/Replace/Remove) | new_angle_or_flaw`
5. **Top Systemic & Generalizable Pipeline Patterns**: 3-5 crisp bullets explaining how to fix the root causes generically across all 68 sections (including all Yomim Tovim) using SSOT rules and `AdaptiveLearningStore` without one-off shard hacks.
```

---

## Step 5 — Programmatic Verification, Generalization Across All 68 Sections & Agentic Loop

1. **Verify before acting**: Programmatically verify every reported `P0`/`P1`/`P2` finding against the underlying `data/maamarim/**/*.json` shards, `local_db/sefaria.sqlite`, and `local_db/nakdan_ktivmale_cache/<maamar_id>.json` so zero hallucinated findings enter the pipeline.
2. **Quantify corpus-wide & generalize across all Yomim Tovim**: Sweep all shards in `data/maamarim/**/*.json` to measure true corpus prevalence of every confirmed bug class, and design **generalized SSOT + closed-loop `AdaptiveLearningStore` / `adaptive_patterns` fixes** in `scripts/smlib/` and pipeline stages that work uniformly across all 54 Torah *parshiyos* and all *Moed* / *Yom Tov* sections (*Pesach*, *Shavuos*, *Rosh Hashanah*, *Yom Kippur*, *Sukkos*, *Purim*, *Arba Parshiyos*, *Chanukah*) — never hardcoded maamar IDs or pilot-parsha verse literals.
3. **Implement, test & refresh**: Add unit/regression tests in `tests/python/`, run pipeline refresh/repair stages so compiled shards, themes, and indexes reflect the pipeline fixes, and re-verify with Step 0 scanners (`P0 == 0` and monotonic `P1` ratchet).
4. **Iterate on a fresh disjoint sample + periodic code reviews**: Sample a **new** disjoint batch (`--exclude-ids <all_previously_sampled_ids>`), pair periodic iterations with fresh code/sanity reviews (`shem-mishmuel-python-review` / `shem-mishmuel-deep-code-review`) and running documentation updates, and repeat until a fresh representative sample yields zero genuine actionable defects.
5. **Cross-reference related tools**:
   - Dedicated fast Flash nikud-only sweep skill: [shem-mishmuel-nikud-review](../shem-mishmuel-nikud-review/SKILL.md)
   - Shared deterministic nikud auditor & contextual morph repairer: [nikud_audit.py](../../../scripts/smlib/nikud_audit.py)
   - User-report ingestion & never-forget canaries: [ingest_user_report.py](../../../scripts/ingest_user_report.py)
   - Engineering Fixes Knowledge Base: [INDEX.md](../../../docs/engineering-fixes/INDEX.md)
