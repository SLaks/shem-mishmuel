---
name: shem-mishmuel-citation-review
description: Unified frontier-model audit of imported Shem MiShmuel shards for nikud (`source_nikud`) vocalization and grammatical fidelity, citation relevance, primary-source authority precedence, highlighted-span alignment, cross-compartment link non-duplication, parallels/expounders insightfulness, self-refs, rashei tevos, typos, kushyos, and Yom Tov generalizability using a standardized 0-4 scoring scale and 32-point checklist. Activate whenever reviewing imported works for text, nikud, citation, span, link, or parallel quality.
---

# Shem MiShmuel Unified Text, Nikud, Citation, Link & Parallel Review

## Purpose & When to Use

Use this skill to run reproducible, exhaustive quality audits on imported *Shem MiShmuel* JSON shards (`data/maamarim/**/*.json`) covering **every layer** of the text and critical apparatus:
- **Nikud (`source_nikud`) & textual fidelity**: consonant-lock integrity, homograph disambiguation, binyan/voice/valency, construct (*smichut*) vs. absolute state, pronominal/possessive/plural suffixes (`-וֹ` vs. `-וּ`, `-ָיו` singular vs. plural, `-ָם` vs. `-ִים`, `אִתָּם` vs. `אַתֶּם`), `שׁ` vs. `שׂ`, Tanach/liturgical/Targum pointing, Aramaic/*Zohar* morphology, geresh-truncated stems (`יְחַיֶּ'`, `לְפָנֶי'`, `הָיָ'`), Torah & Yom Tov proper nouns, unvocalized tokens, and phonological laws.
- **Citations & canonical primary-source selection**: relevance, worthiness/helpfulness, primary-source precedence (Tanach/Chazal/*Zohar*/Rishonim over supercommentary, anthology, or Acharon shadows), homonym/author disambiguation, chronological chain validity (`cited_via` / `chain_children`), year-based *Sefat Emet* / *Shem MiShmuel* refs, URL/provider parity, and excerpt centering.
- **Highlighted spans & editorial apparatus**: `source_anchor` (`⟦C1:...⟧`), `extra_anchors` (`⟦C1.1:...⟧`), `self_refs` (`⟦S1:...⟧`), diplomatic print `typos` (`⟦T1:...⟧` `צ״ל`), inside-excerpt `quote_spans` (`«...»`), `diyuk_span` (`⟪...⟫`), laminar nesting, `rashei_tevos`, `glosses_he`, `biur_notes`, `step_he`, `mavo.kushyos` <-> `resolves_kushya_ids`, and `editorial` (`punct_edits` curly quotes and `¶[n]` `sub_segments` splits).
- **Cross-compartment link integrity & non-duplication**: verifying that `citations[]`, `extra_anchors[]`, `self_refs[]`, `parallels[]`, `expounding_sources[]`, `quoted_in_witnesses[]`, `collective_witnesses[]`, `mavo.opening_anchor`, `correspondences`, and `composite_threads` are accurate, relevant, non-duplicative within and across compartments, and free of self-loops or orphan locators.
- **Parallels & expounders**: whether each parallel/expounder is genuinely insightful, adds a new conceptual mechanism or contrast beyond already-cited base sources, uses the appropriate canonical source and relationship label, and frames its contribution accurately.
- **Cross-corpus & Yom Tov generalizability**: ensuring every fix generalizes across all 68 sections, including Torah *parshiyos* and all *Yomim Tovim* (*Pesach*, *Shavuos*, *Rosh Hashanah*, *Yom Kippur*, *Sukkos*, *Purim*, *Arba Parshiyos*, *Chanukah*).

Activate this workflow:
- After importing a new *Parsha* / *Moed* range (`--run-dir`).
- During agentic review-and-fix loops across stratified samples of *maamarim*.
- After systemic changes to vocalization/nikud, citation retrieval, chain building, highlighting, editorial sync, expounders, or parallel selection.

---

## Step 0 — Run Zero-LLM Global Pre-Check Telemetry First

Before sampling for LLM reading, run all zero-LLM deterministic corpus scanners:

```powershell
uv run python scripts/ingest_user_report.py --audit-process
uv run python scripts/prepare_citation_review_packets.py --audit-all
uv run python scripts/validate_data.py
```

These report exact corpus-wide counts across **all** deterministic text, nikud, link, and apparatus defect classes:
- **Nikud & textual apparatus (`smlib.nikud_audit` + RT/typo checks)**: `nikud_consonant_drift`, `unvocalized_hebrew_token`, `phonologically_impossible_nikud`, `nikud_homograph_or_syntactic_trap`, `rashei_tevos_offset_mismatch`, `rashei_tevos_implausible_expansion`, `typo_offset_mismatch`, `gloss_rt_overlap`, `kushya_resolution_mismatch`.
- **Citations, chains, URLs & spans**: `mid_word_anchor_slice`, `unbalanced_bracket_span`, `non_laminar_crossing`, `right_edge_swallowed_dangling_anchor`, `raw_otzaria_chunk_ref`, `chapter_index_year_work_ref`, `post_1926_anachronism`, `unattributed_tier5plus`, `supercommentary_or_secondary_shadow`, `liturgy_cited_via`, `tier5plus_cited_via`, `inverted_citation_chain`, `stale_or_mismatched_source_url`, `paraphrase_verified_girsa`, `editorial_parity_issue`, `garbled_angle_label`, `missing_long_quote_spans`, `overwide_quote_spans`, `quote_span_drops_leading_negation`, `crossing_quote_diyuk_spans`, `anaphoric_zohar_no_referent`, `scorer_escalate_or_flags`.
- **Within- & cross-compartment link duplication and integrity**: `duplicate_same_seg_ref`, `duplicate_paragraph_concept`, `intra_maamar_work_split`, `duplicate_parallel_ref`, `parallel_duplicates_citation`, `parallel_duplicates_self_ref`, `expounder_duplicates_link`, `self_ref_integrity_issue`, `quote_only_parallel`.

---

## Step 1 — Stratified Random Sampling & Pre-Rendered Vocalized Packet Generation

Generate compact, pre-rendered, byte-capped Markdown packets (`<= 40,000` bytes by default, hard-capped `<= 44,000` bytes so `read_file` never paginates). Pre-rendering projects raw character offsets onto consonant-locked **`source_nikud`** via `build_raw_to_pointed_map()` (mirroring `web/hebrew-text.ts`) without ever splitting base consonants from trailing combining marks, inserting `¶[n]` sub-segment breaks, editorial punctuation (`”`/`“`), `⟦C1:...⟧` (`citations`), `⟦C1.1:...⟧` (`extra_anchors`), `⟦S1:...⟧` (`self_refs`), and `⟦T1:...⟧` (`typos`) in a single sorted offset sweep alongside `«...»` (`quote_spans`), `⟪...⟫` (`diyuk_span`), and full apparatus metadata.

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
| **A1. Relevance & Helpfulness** | Every citation/self-ref is pertinent, worthy, and illuminates the text; zero glue/clutter | Almost all helpful; 1 minor borderline or trivial citation | Several off-topic, glue, or unhelpful citations diluting readability | Frequent irrelevant/unworthy citations or major missing core quotes | Systemic off-topic hallucinations or core authorities missing |
| **A2. Sourcing & Primary Authority Fidelity** | Canonical primary sources honored (Tanach/Chazal/Zohar/Rishonim over shadows), clean Hebrew refs, valid chains & URLs | 1 minor secondary-witness or ref-formatting imperfection | Multiple secondary/supercommentary hijacks, inverted chains, or unattributed Tier 5+ refs | Wrong authors/homonyms, chapter-index year-work refs, URL/provider mismatch, or Otzaria chunk leaks | Fabricated, anachronistic (post-1926), or contradictory attributions |
| **A3. Anchor, Highlight & Wording Alignment** | Exact `⟦C...⟧`/`⟦S...⟧` bounds, clean `«quote_spans»` and `⟪diyuk_span⟫`, balanced curly quotes and `¶` breaks | 1–2 tiny boundary trims or missing minor `quote_spans` | Recurring introducer/tail swallowing, missing `«...»` on long excerpts, or quote-mark slip | Broken/holey spans, mis-centered excerpts, unbalanced brackets, or mid-word slices | Severe crossing overlaps, self-loops, or garbled wording/markup |
| **A4. Completeness & Cross-Link Non-Redundancy** | All explicit/inner/vague/self-refs linked cleanly; zero duplicates within or across compartments | 1 minor omission or redundant item | Noticeable missing inner verses/`self_refs`, duplicate refs, or cross-compartment echo | Multiple missed explicit sources, concept over-linking, or intra-maamar work splits | Major unlinked authorities alongside pervasive cross-compartment duplication |

### Scale B — Parallels & Expounders Quality (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **B1. Insightfulness & New Angle** | Every parallel/expounder adds a genuinely fresh mechanism, contrast, or lineage insight beyond cited sources; zero duplicate links | Mostly insightful; 1 mild overlap or predictable echo | Mix of insightful items and shallow keyword echoes or repetitive angles | Mostly quote-only repetitions, duplicates of citations/self-refs, or loose topical links | Purely quote-only, circular, or unrelated matches |
| **B2. Annotation, Source & Framing Fidelity** | Crisp `footnote_he`, `guiding_question_he`, and `explanation_he`; states new angle clearly; right canonical work, `tier`, `relationship`, `stance`, and year-based SE/SM refs | Minor wording softness or 1 slight `tier` drift | Generic notes that summarize without stating the new angle, or 1 inaccurate `relationship`/`stance` | Misrepresents target excerpt, chapter-index year-work ref, wrong author, or wrong `iyun` promotion | Contradicts target text, leaks raw chunk IDs, or fabricates claims |

*(If a maamar has `0` parallels and `0` expounders, mark B1/B2 as `N/A` and average A1–A4 + D1–D2.)*

### Scale D — Nikud & Textual Apparatus Fidelity (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **D1. Nikud Vocalization & Grammar Fidelity** | 100% consonant-locked; accurate homographs, binyan/voice, smichut, suffixes, `שׁ`/`שׂ`, Tanach/Liturgy/Aramaic/Zohar forms, and proper nouns | 1–2 minor vocalization slips that do not distort core meaning | 3–5 vocalization errors (homograph, smichut, suffix, or binyan flips) or 1 unvocalized word | Frequent wrong homographs/binyanim, broken Aramaic/biblical pointing, or phonological impossibilities | Consonant drift against `source_raw`, pervasive unvocalized stretches, or unreadable nikud |
| **D2. Rashei Tevos, Typos & Apparatus Fidelity** | Accurate `rashei_tevos` offsets & contextual expansions, clean diplomatic `typos` (`צ״ל`), non-obvious `glosses_he`/`biur_notes`, synced `kushyos` & `step_he` | 1 minor RT expansion nuance, slightly obvious gloss, or minor `step_he` softness | 2–3 inaccurate RT expansions, gloss-RT mirrors, missed obvious print typo, or kushya mismatch | Offset-shifted RTs/typos, wrong contextual RT meaning distorting reading, or broken editorial quotes | Corrupted offsets, consonant-mutated text instead of diplomatic `צ״ל`, or broken structure |

### Scale C — Defect Severity & Maamar Health Bands

**Defect Severity Levels**:
- **`P0` (Critical)**: `source_nikud` consonant drift vs. `source_raw`, offset-mismatched `rashei_tevos`/`typos`, wrong/irrelevant/anachronistic source, wrong author/homonym, quote-only parallel, chapter-index *Sefat Emet*/*Shem MiShmuel* ref, raw Otzaria chunk ID, crossing span overlap, unbalanced bracket/paren span, mid-word slice, garbled `angle_label_he`, `verified_girsa_variant` on paraphrase/allusion, or severe editorial quote corruption.
- **`P1` (Major)**: Meaning-changing `source_nikud` error (wrong homograph, binyan/voice flip, wrong `-וֹ`/`-וּ` or `-ָיו` suffix, wrong `שׁ`/`שׂ`, wrong construct/absolute state, corrupted Tanach/Aramaic/liturgical vocalization), unvocalized Hebrew word, phonologically impossible nikud, wrong contextual `rashei_tevos` expansion, secondary/supercommentary/anthology hijack over canonical primary source, inverted `cited_via` chain, URL/provider mismatch, cross-compartment duplicate link (`parallel` duplicating `citation`/`self_ref`, `expounder` duplicating `citation`/`parallel`, self-ref self-loop), missing explicit authority / inner verse / core `self_ref`, concept over-linking, missing `quote_spans` on long (`>= 12`-word) excerpt, anaphoric *Zohar* missing `[...]` referent, `kushya` resolution mismatch, or clearly non-insightful / inaccurate parallel framing.
- **`P2` (Moderate)**: Minor non-meaning-altering vocalization imperfection, minor anchor boundary overshoot/undershoot (1–2 words), overwide `quote_spans` (`> 82%`), generic parallel note not stating new angle, minor `tier` drift (`iyun` vs `ayen_od`), gloss overlapping `rashei_tevos`, or borderline clutter citation.
- **`P3` (Polish)**: Stylistic refinement, nicer `dibur_hamatchil_he` / `guiding_question_he` / `step_he` phrasing, optional extra angle or wording polish.

**Maamar Health Bands (Mean of Scored Dimensions `A1..A4`, `B1..B2` when applicable, `D1..D2`)**:
- **`3.6–4.0` — Publication-Grade**: Ready for readers as-is.
- **`3.0–3.5` — Solid**: Minor targeted polish only.
- **`2.3–2.9` — Targeted Remediation**: Queue systemic classes for generalized pipeline fix and shard refresh.
- **`< 2.3` — Systemic Defect (Stop-the-Line)**: Pause imports, isolate pipeline root cause, fix + add regression test, rerun affected stage.

---

## Step 3 — Complete 32-Point Unified Audit Checklist (`A1–D32`)

### A. Citation Relevance, Primary-Source Authority & Excerpts (`A1–A9`)
- **`A1` Irrelevant / Off-Topic Citation**: Source does not actually discuss the claimed topic or argument.
- **`A2` Unworthy Prose / Glue / Bare-Introducer Citation**: Citing boilerplate transitions (`והנה ידוע מה שאמרו ז״ל`) or ordinary Rabbinic idioms (`יותר מהראוי לו`) rather than substantive Torah quotes or concepts.
- **`A3` Secondary, Supercommentary, or Anthology Hijack Over Primary Source**: Late commentary, supercommentary (*Gur Aryeh*, *Siftei Chakhamim*, *Matok MiDvash*, *Ohr HaChammah*, *Yefe Toar*, *Maharzu*, *Etz Yosef*), anthology (*Yalkut Shimoni*, *Ein Yaakov*, *Haggadah* compilation), or Chassidic Acharon (*Maor VaShemesh*, *Tiferet Shlomo*, *Sefat Emet*, *Lekach Tov*) shadowing a primary Tanach verse, Mishnah/Bavli/Yerushalmi sugya, classical Midrash (*Midrash Rabbah*, *Mechilta*, *Sifra*, *Sifrei*, *Tanchuma*), *Zohar*/*Tikkunei Zohar*, or explicit Rishon (*Rashi*, *Rambam*, *Ramban*) when the author did not specifically cite the later work's unique *chiddush*.
- **`A4` Homonymous Title / Wrong-Author Collision**: Arizal *Likkutei HaTorah* mapped to Chabad *Likkutei Torah* (1812), *Siftei Kohen on Torah* confused with Shach (*Yoreh Deah*/*Choshen Mishpat*), *Rabbeinu Yonah* vs. *Tosafot*, *Maharal* vs. *Maharsha*, or wrong *Sefer HaChinuch* / *Zohar* stratum.
- **`A5` Wrong Witness / Rare-Word Mismatch**: Citation matches common words while missing the distinctive rare word or *diyuk* target (`טפסר`, specific *halachic* qualifier, or holiday locus).
- **`A6` Missing Explicit Authority, Inner Verse, Vague Attribution, or Self-Ref**: Unlinked named authorities (`רמב״ם`, `כוזרי`, `תקה״ז`, `מהר״ל`), embedded Tanach verses inside Midrash/Rashi, sources named in `glosses_he`/`biur_notes`, ungrounded vague cues (`בספרים`, `חכמי האמת`, `האריז״ל`), or missing inline `self_refs` (`כבר ביארנו`, `במק״א`, `אשתקד`, `בשם כ״ק אבי אדומו״ר`).
- **`A7` Post-1926 Anachronism or Non-Classical Leak**: Citation to a work composed after 1926 or modern/English secondary commentary.
- **`A8` Imprecise / Broken Hebrew Reference Label**: Missing *Hilchot* section on Rambam, 1-indexed Bavli *amud* (`Pesachim 111:7` instead of `56a:7`), raw Otzaria `#N` or `(קטע ...)` chunk label, sequential Sefaria chapter index instead of Hebrew year on *Sefat Emet* or *Shem MiShmuel*, English book names, or synthetic placeholder text.
- **`A9` Anaphoric / Context-Starved or Mis-Centered Excerpt**: Pronoun-opening *Zohar* (`ביה`, `איהו`, `אמאי`) missing stitched `[...]` referent, cut-off *diyuk* target, single-letter dangling stub, or `extra_anchors` lacking centered `excerpt_he`.

### B. Highlighted Spans, Alignment, Chains, Redundancies & Editorial Punctuation (`B10–B16`)
- **`B10` Anchor Span Too Long/Short or Wrong on Either End**: Swallowing introducers (`אמר`, `פירש״י`, `שכתוב`, `כבמדרש`, parsha/holiday locus framing), trailing meta/contrast/conjunction tails (`, ולא נאמר`, `אך כ״ז`, `ובזוה״ק`, `עכ״ל`, dangling `וכו'`), dropping a leading witness particle (`כל`, `לא`, `אין`), mid-word slicing, or unbalanced `[`/`]`/`(`/`)`.
- **`B11` Span Holes, Broken Multi-Source Spans & Non-Laminar Crossings**: Internal unlinked hole, split adjacent phrase, partial crossing overlap, tail-swallowing into the next verse, or swallowed inner verse.
- **`B12` Within- & Cross-Compartment Duplicate Links & Concept Over-Linking** (note: `unified_with_self_ref=...` on a parallel indicates intentional UI unification with an inline `self_ref`, and `ext_db_key=...` on an Otzaria/Wikisource parallel is the internal SQLite `ext_ref` key while `display_ref_he` is the user-facing citation label): Identical or overlapping `sefaria_ref` twice in one segment, `implicit_allusion` concept linked multiple times in one paragraph or given `extra_anchors`, `parallels[]` duplicating a `citations[]` or `self_refs[]` target, `expounding_sources[]` duplicating a `citations[]` or `parallels[]` target, duplicate `quoted_in_witnesses`/`collective_witnesses`, or intra-maamar resolved-vs-unavailable split for the same work.
- **`B13` Inside-Excerpt `quote_spans` & `diyuk_span` Highlight Bugs**: Wrong clause highlighted in `«...»`, dropped leading negation before `«...»`, missing `quote_spans` on a long (`>= 12`-word) excerpt, over-highlighting (`> 82%`), crossing/misaligned `diyuk_span` (`⟪...⟫`), or false `verified_girsa_variant` boilerplate on paraphrase/allusion.
- **`B14` Editorial Punctuation & Curly-Quote Misalignment**: Orphan/unbalanced `”`/`“`, curly quotes wrapping introducers/meta-tokens/paraphrases/`implicit_allusion`, mid-word quote, `¶` sub-segment split severing a quote introducer (`שאמרו` / `”יפה שעה`), unsplit oversized (`> 1,600`-char) multi-pivot segment, or stray indirect-question `?`.
- **`B15` Inverted or Anachronistic Citation Chains & Garbled Angle Labels**: `cited_via` pointing to a chronologically *earlier* stratum than the primary citation (e.g., Midrash `T2` or *Zohar* `T3` `cited_via` Tanach `T1`, or Rishon `T4` `cited_via` Bavli `T2`), `cited_via` pointing to Tier 5+ Acharonim without explicit disciple/carrier cue, liturgy `cited_via` commentary, cross-block chain stealing, or folded/truncated `angle_label_he`.
- **`B16` Term Gloss (`glosses_he`) & `biur_notes` Quality**: Glosses mirroring or overlapping `rashei_tevos`, explaining plain/obvious Hebrew, repeating within the same maamar, naming an unlinked source, or `biur_notes` stating inaccurate *lomdic*/*Kabbalistic* definitions.

### C. Parallels & Expounders Insightfulness, Sourcing & Framing (`C17–C22`)
- **`C17` Quote-Only / Non-Additive Parallel**: Merely re-quotes an already-cited Midrash, Gemara, or verse without adding original reasoning, mechanism, or application.
- **`C18` Superficial Keyword Echo / Off-Topic Parallel**: Shares a surface word or generic holiday/parsha motif without illuminating the maamar's actual *kushya* or *yesod*.
- **`C19` Redundant / Repetitive Parallel or Expounder**: Multiple parallels or expounders repeat the same angle, or an expounder merely echoes a citation/parallel already shown on the segment.
- **`C20` Weak, Generic, or Inaccurate Annotation Framing**: `footnote_he`, `guiding_question_he`, or `explanation_he` fails to state *what new angle* is added, misrepresents `target_excerpt_he`, assigns a wrong `relationship_type` or `stance` (e.g., `lineage_root` on a later/contemporary work, `disputes` when agreeing), or cites *Sefat Emet*/*Shem MiShmuel* by chapter index instead of Hebrew year.
- **`C21` Miscalibrated Tier (`iyun` vs `ayen_od`)**: Marginal supplementary note promoted to Tier 1 `iyun`, or deep structural parallel buried in Tier 2 `ayen_od`.
- **`C22` Citation & Apparatus Clutter vs. Helpfulness Balance**: Excessive low-value linking around trivial phrases versus clean, high-signal scholarly apparatus.

### D. Nikud (`source_nikud`), Textual Apparatus & Cross-Link Integrity (`D23–D32`)
- **`D23` Homograph & Part-of-Speech Nikud Error**: Vocalizing a consonantal string as the wrong word or POS in context (e.g., `בִּיוֵן` "mire" vs. `בְּיָוָן` "in Greece"; `מִתְאַוֶּה זוֹ` vs. `מִתַּאֲוָה זוֹ`; `שְׁמָהּ` "her name" vs. `שָׁמָּה` "there"; `עֲבֵרָה` "sin" vs. `עֶבְרָה` "wrath"; `פֵּירוֹת` "fruits" vs. `פָּרוֹת` "cows"; `פְּרִי הֶחָג` vs. `פָּרֵי הֶחָג`; `הַמָּן` "the manna" vs. `הָמָן` "Haman"; `שֶׁעָשׂוּ` "that they did" vs. `שֶׁעֵשָׂו` "that Esau"; `הָעֵדֶר` "the flock" vs. `הֶעְדֵּר` "lack/absence"; `לְגַלּוֹת` "to reveal" vs. `לְגָלוּת` "to exile").
- **`D24` Binyan, Voice, Valency & Tense/Agreement Nikud Error**: Passive/reflexive vs. active transitive flip (e.g., *nifal* `לְהִדָּחוֹת` or noun `הֲדָחָה` before `אֶת`/definite direct object instead of *hifil* `לְהַדְחוֹת`/`הִדְחָה`; `יִחְיֶ' אוֹתוֹ` instead of *piel* `יְחַיֶּ' אוֹתוֹ`), illegal *keepktivmale* *tsere-yod* (`מְקַבֵּיל`, `הֶכְנֵיעָם`) instead of *hifil* *chirik-yod* (`מַקְבִּיל`, `הִכְנִיעָם`), reverse `-וּת`/`-וֹת` abstract-singular vs. feminine-plural agreement (`כֹּחוֹת חִיצוֹנִיּוּת` -> `חִיצוֹנִיּוֹת`), or coordinated verb tense/person clash (`שֶׁיָּדַע וְיַשְׂכִּיל` -> `שֶׁיֵּדַע`).
- **`D25` Construct (*Smichut*), Suffix & `שׁ`/`שׂ` Nikud Error**: Absolute state instead of construct before a genitive complement (`וּכְעִנְיָן הַזֶּה`/`כְּעִנְיָן יציאת מצרים` -> `כְּעִנְיַן`; `קִדּוּשֵׁי עֶלְיוֹן` -> `קְדוֹשֵׁי עֶלְיוֹן`; `זְמַן הִשְׁפַּעְתָּ` -> `הַשְׁפָּעַת`; `בְּרָגֶשׁ אַהֲבָה` -> `בְּרֶגֶשׁ`), or construct pointing before a clause/punctuation boundary; `-וֹ` 3ms possessive vs. `-וּ` 3pl verb (`סִפְּרוֹ`/`סִפְּרוּ`, `פָּשְׁעוּ`/`פִּשְׁעוֹ`); singular `אָחִיו` vs. plural `אֶחָיו`; `אַתֶּם` ("you") vs. `אִתָּם` ("with them"); `דְּבָרֵינוּ` vs. `דְּבָרֵנוּ`; or wrong `שׁ` vs. `שׂ` dot (`שֶׁכְּלִי` "that a vessel" vs. `שִׂכְלִי` "intellectual"; `שְׁמֵנִי` vs. `שָׂמַנִי`; `וְיִשְׂכְּרוּ` vs. `וַיִּשְׁכְּרוּ`).
- **`D26` Tanach, Liturgy, Targum, Aramaic/*Zohar* & Yom Tov Vocalization Error**:Quoted Tanach words vocalized differently from the Masoretic verse (`סוּר מְרַע` -> `סוּר מֵרָע`, `הַמָּשָׁל וָפַחַד` -> `הַמְשֵׁל וָפַחַד`, `מָה עוֹל` -> `מֶה עָוֶל`), *Siddur*/*Machzor*/*Haggadah*/*Piyyut* phrases mispointed across *Yamim Noraim*, *Shalosh Regalim*, *Purim*, or *Chanukah*, or Aramaic/*Zohar* forms corrupted by Hebrew Nakdan priors (`דֻּומְיָא` -> `דּוּמְיָא`, `וּמֵאֻנִּין` -> `וּמָאנִין`, `יַמִּינָא` -> `יְמִינָא`, `הָוֵי עֹז` -> `הֱוֵי עַז`, `יִדּוּעִין` -> `יְדוּעִין`, Aramaic `-ָא`/`-ִין`/`דְּ-`/`בֵּיהּ`).
- **`D27` Unvocalized Words, Phonological Impossibilities & Geresh-Truncated Forms**: Multi-letter non-acronym Hebrew words left unpointed (`הגשמיי` -> `הַגַּשְׁמִיִּי`, `לגהינם` -> `לְגֵהִינֹּם`, `המעשיי` -> `הַמַּעֲשִׂיִּי`, `סגוליי` -> `סְגֻלִּיִּי`; note parenthetical folio locators like `(יח:)` are legitimately unpointed), phonologically illegal combinations (doubled vowels on one letter, dagesh in gutturals `אהחע` or word-initial mobile shva issues, Rabbinic `מֶה` before non-guttural outside Tanach quotes, kamatz+shva+dagesh mismatches), or broken geresh-apocopated Piotrków endings (`הי'`, `תהי'`, `יחי'`, `לפני'`, `ארי'`, `בחי'`).
- **`D28` Consonant-Lock Integrity vs. Print-Variant `צ״ל` Routing**: `strip_diacritics(source_nikud)` must equal `strip_diacritics(source_raw)` 100% of the time; genuine Piotrków consonantal print slips (`המפורשים` for `המפרשים`, `אפו'` for `אפי'`) must retain exact original consonants in `source_nikud` and be annotated diplomatically in `segments[].typos[]` (`⟦T1:...⟧` `צ״ל`), while false-positive `typos[]` flagging valid Rabbinic/Aramaic/Piotrków orthography must be rejected.
- **`D29` `self_refs` Target Accuracy & Chronological Plausibility**: `self_refs` pointing back to their own segment (self-loop), targeting a non-existent segment/maamar, resolving `אשתקד`/`לעיל`/`במק״א` to a chronologically impossible *later* year or unrelated topic, or duplicating a `citations[]`/`parallels[]` entry.
- **`D30` `rashei_tevos` Offset & Contextual Expansion Accuracy**: Offset-shifted `rashei_tevos`, implausible initials/gematria (`is_plausible_rt_expansion`), or wrong contextual expansion among ambiguous acronyms (`ב״ד` *Beit Din* vs. *Beit David* vs. *bar da'at*; `יו״ט` *Yom Tov* vs. *Yom Tov Lipmann*; `ר״ה` *Rosh Hashanah* vs. *Rav Huna* vs. *reshut harabbim*; `ג״ע` *gilui arayos* vs. *Gan Eden*; `מ״מ` *mikol makom* vs. *Melech HaMashiach*).
- **`D31` `mavo` Structure, `kushyos` Sync, `occasion` & Yom Tov Metadata**: `mavo.opening_anchor` wrong or mis-vocalized, `mavo.kushyos[].resolved_in_segs` out of sync with `segments[].resolves_kushya_ids`, inaccurate `occasion` tags (especially *Rosh Chodesh*, *Shabbos Chanukah*, *Zos Chanukah*, *Chol HaMoed*, *Shvii Shel Pesach*, *Isru Chag*, *Arba Parshiyos*, *Shabbos Shuvah*), or misleading `correspondences` / `composite_threads`.
- **`D32` Source URL, Provider & Availability Parity**: `source_provider` contradicting `source_url` domain (e.g., `source_provider="sefaria"` paired with a `he.wikisource.org` URL or `Otzaria:` URI), malformed Sefaria URLs with unencoded colons or `External:`/`Curated:` prefixes, or `source_text_available=true` with empty/placeholder `canonical_excerpt_he`.

---

## Step 4 — Parallel Frontier-Model Fan-Out (`Model: "inherit"`)

Dispatch read-only subagents (one subagent per packet in a **single turn**) so every *maamar* receives deep Rabbinic Hebrew, grammatical nikud, and primary-source judgment.

### Reusable Reviewer Prompt Template

```text
You are a senior Rabbinic Hebrew, Masoretic/Rabbinic Nikud, and Chassidic scholarship reviewer auditing a pre-rendered Shem MiShmuel review packet for:
1. Proper נקודות (`source_nikud` vocalization, homographs, binyan/voice, construct/smichut, suffixes, shin/sin, Tanach/liturgical/Targum quotes, Aramaic/Zohar morphology, Yom Tov & Torah proper nouns, unvocalized words, phonological rules, consonant-lock vs diplomatic `צ"ל` typos, and contextual `rashei_tevos`).
2. Citations, parallels, expounders, self-refs, and all other links (accuracy, relevance, worthiness, non-duplication within AND across compartments, canonical primary-source precedence over supercommentary/anthology/Acharon shadows, homonym/author disambiguation, chronological `cited_via` chain validity, year-based Sefat Emet / Shem MiShmuel refs, URL/provider parity, and highlighted-span / editorial-quote alignment).

Assigned packet (read ONLY this single file; do NOT read scripts/, schema/, data/, or local_db/; never spawn nested subagents):
- `<ABS_PACKET_PATH>`

Packet markup legend (projected onto consonant-locked `source_nikud`):
- `¶[n]` = editorial sub-segment break
- `⟦C1: ... :C1⟧` = exact `source_anchor` bounds relative to editorial `”`/`“` quotes (`⟦C1.1:...⟧` = `extra_anchors`, `⟦S1:...⟧` = `self_refs`, `⟦T1:...⟧` = diplomatic print `typos`)
- `«...»` = `quote_spans` highlighted inside `canonical_excerpt_he`
- `⟪...⟫` = `diyuk_span` highlighted inside `canonical_excerpt_he`

Score EVERY maamar in your packet on a 0-4 scale across all 8 dimensions:
- A1 Relevance & Helpfulness (0-4)
- A2 Sourcing & Primary Authority Fidelity (0-4)
- A3 Anchor, Highlight & Wording Alignment (0-4)
- A4 Completeness & Cross-Link Non-Redundancy (0-4)
- B1 Parallel/Expounder Insightfulness & New Angle (0-4, or N/A if none)
- B2 Parallel/Expounder Annotation, Source & Framing Fidelity (0-4, or N/A if none)
- D1 Nikud Vocalization & Grammar Fidelity (0-4) — read EVERY pointed Hebrew word in every rendered segment carefully!
- D2 Rashei Tevos, Typos & Editorial Apparatus Fidelity (0-4)
Health Bands (avg of scored dims): 3.6-4.0 Publication-Grade | 3.0-3.5 Solid | 2.3-2.9 Targeted Remediation | <2.3 Systemic Defect.
Severity: P0 Critical | P1 Major | P2 Moderate | P3 Polish.

Apply the complete 32-point checklist (`A1-D32`):
- Citations & Authority (`A1-A9`): A1 irrelevant/off-topic | A2 unworthy prose/glue | A3 secondary/supercommentary/anthology/Acharon hijack over primary Tanach/Chazal/Zohar/Rishon | A4 homonym/wrong-author collision | A5 wrong witness/rare word missing | A6 missing explicit/inner/vague/self-ref | A7 post-1926 anachronism | A8 broken/imprecise Hebrew ref (missing Hilchot, 1-indexed Bavli, Otzaria chunk ID, Sefat Emet/Shem MiShmuel chapter index instead of Hebrew year) | A9 anaphoric Zohar missing [...] referent or mis-centered/stub excerpt.
- Spans, Chains, Duplicates & Editorial (`B10-B16`): B10 anchor too long/short/introducer/tail/dropped leading particle/mid-word/unbalanced bracket | B11 span hole/split/crossing/tail-swallow | B12 within- or cross-compartment duplicate (citation vs citation, parallel vs citation/self-ref, expounder vs citation/parallel, concept over-link, intra-maamar split) | B13 wrong/missing/overwide quote_spans or dropped leading negation or crossing diyuk_span or false girsa boilerplate | B14 orphan/misplaced curly quote or split-after-introducer or unsplit mega-segment | B15 Tier5+ or liturgy cited_via / chronologically inverted cited_via chain / garbled angle_label_he | B16 gloss mirroring/overlapping RT or obvious/duplicate or inaccurate biur_note.
- Parallels & Expounders (`C17-C22`): C17 quote-only non-additive parallel | C18 superficial keyword echo | C19 redundant parallel/expounder angle | C20 weak/generic/inaccurate footnote/guiding_question/wrong relationship or stance/non-year SE or SM ref | C21 miscalibrated iyun/ayen_od tier | C22 clutter vs helpfulness imbalance.
- Nikud & Apparatus (`D23-D32`): D23 wrong homograph/POS nikud | D24 wrong binyan/voice/valency/tense/number agreement nikud | D25 wrong construct (smichut) vs absolute state, wrong `-וֹ`/`-וּ`/`-ָיו`/`אִתָּם` suffix, or wrong `שׁ`/`שׂ` | D26 mispointed Tanach/liturgical/Targum quote, Aramaic/Zohar morphology, or Torah/Yom Tov proper noun | D27 unvocalized Hebrew word (ignoring parenthetical folio locators like `(יח:)` and acronyms), phonologically impossible nikud, or broken geresh-truncated stem | D28 consonant drift or missing/false diplomatic `צ"ל` typo | D29 self-ref self-loop, missing target, or chronological error | D30 offset-shifted or contextually wrong `rashei_tevos` expansion | D31 `mavo.opening_anchor`, `kushyos` sync, `occasion`, or `correspondences`/`composite_threads` error | D32 `source_provider` vs `source_url` mismatch or broken URL.

Ignore non-defects: consonant-locked Piotrkow plene/defective spellings (never ask `source_nikud` to add/remove letters), standard acronyms (`ע"י`, `בחי'`, `הי'`), and purely stylistic kamatz-katan (`חָכְמָה`/`חׇכְמָה`) or optional ktiv-malei dagesh variants.

Return strictly these 5 concise Markdown sections:
1. **Per-Maamar Scorecard**: `maamar_id | A1 | A2 | A3 | A4 | B1 | B2 | D1 | D2 | Avg | Band | P0/P1/P2/P3`
2. **Verified Nikud Defects (`D23-D28`)**: `maamar_id | seg | sev | checklist | current_pointed_with_context | corrected_pointed | defect_and_generalizable_rule`
3. **Verified Citation, Span, Link & Apparatus Defects (`A1-B16`, `D29-D32`)**: `maamar_id | seg | target_id | sev | checklist | exact_text_or_span | defect | suggested_fix`
4. **Parallels & Expounders Audit (`C17-C22`)**: `maamar_id | id | kind (parallel/expounder) | tier | B1 | B2 | verdict (Keep/Demote/Rewrite/Replace/Remove) | new_angle_or_flaw`
5. **Top Systemic & Generalizable Pipeline Patterns**: 3-5 crisp bullets explaining how to fix the root causes generically across all 68 sections (including all Yomim Tovim) without one-off shard hacks.
```

---

## Step 5 — Programmatic Verification, Generalization Across All 68 Sections & Agentic Loop

1. **Verify before acting**: Programmatically verify every reported `P0`/`P1`/`P2` finding against the underlying `data/maamarim/**/*.json` shards, `local_db/sefaria.sqlite`, and `local_db/nakdan_ktivmale_cache/<maamar_id>.json` so zero hallucinated findings enter the pipeline.
2. **Quantify corpus-wide & generalize across all Yomim Tovim**: Sweep all shards in `data/maamarim/**/*.json` to measure true corpus prevalence of every confirmed bug class, and design **generalized SSOT fixes** in `scripts/smlib/` and pipeline stages that work uniformly across all 54 Torah *parshiyos* and all *Moed* / *Yom Tov* sections (*Pesach*, *Shavuos*, *Rosh Hashanah*, *Yom Kippur*, *Sukkos*, *Purim*, *Arba Parshiyos*, *Chanukah*) — never hardcoded maamar IDs or pilot-parsha verse literals.
3. **Implement, test & refresh**: Add unit/regression tests in `tests/python/`, run pipeline refresh/repair stages so compiled shards and indexes reflect the pipeline fixes, and re-verify with Step 0 scanners (`P0 == 0`).
4. **Iterate on a fresh disjoint sample**: Sample a **new** disjoint batch (`--exclude-ids <all_previously_sampled_ids>`), re-run the text reviewer subagents, and repeat until a fresh representative sample yields zero genuine actionable defects.
5. **Cross-reference related tools**:
   - Dedicated fast Flash nikud-only sweep skill: [shem-mishmuel-nikud-review](../shem-mishmuel-nikud-review/SKILL.md)
   - Shared deterministic nikud auditor: [nikud_audit.py](../../../scripts/smlib/nikud_audit.py)
   - User-report ingestion & never-forget canaries: [ingest_user_report.py](../../../scripts/ingest_user_report.py)
   - Engineering Fixes Knowledge Base: [INDEX.md](../../../docs/engineering-fixes/INDEX.md)
