# Opportunities to Improve Sefaria's Code, Data, and NLP Processes

**Prepared from:** Engineering, corpus-assembly, citation-grounding, vocalization, and retrieval work on *Shem MiShmuel* (`Parshas Vayeshev` and `Chanukah`: `96` Sefaria chapters expanded to `159` standalone discourses, `635` segments, `76,231` Hebrew words, `2,526+` verified citations, `434` Two-Tier cross-sefer parallels, and `715,953` clean local Sefaria segments).  
**Target Sefaria Repositories & Hub Assets:** [`Sefaria/Sefaria-Project`](https://github.com/Sefaria/Sefaria-Project), [`Sefaria/Sefaria-Data`](https://github.com/Sefaria/Sefaria-Data), [`Sefaria/Sefaria-Export`](https://github.com/Sefaria/Sefaria-Export), [`Sefaria/Patot`](https://github.com/Sefaria/Patot), and [`huggingface.co/Sefaria`](https://huggingface.co/Sefaria) (`BeRTevot`, `BEREL_3.0-hebrew-error-detector`, `berel-linker-ner`, `BERURIA`, `Rabbinic-Embedding-Bench`).

---

## Executive Summary

Building a scholarly digital edition and citation-verified knowledge graph on top of Sefaria's API, bulk exports, and HuggingFace models uncovered concrete, reproducible gaps across Sefaria's data model, REST APIs, Linker v3, NLP models, chunking/embedding benchmarks, and Unicode text handling. Every finding below pairs an observed failure mode from production corpus runs with a tested engineering solution already proven in our codebase:

1. **Corpus Data & Schema (`Sefaria-Data` / `Sefaria-Export`)**: Multi-discourse chapter bundling, 1-indexed numeric Bavli *amud* refs (`Pesachim 111:7`), silent print/OCR mutations vs. non-destructive diplomatic layering, and `> 2,500`-word container mega-blobs that starve FTS5/BM25 ranking.
2. **REST API Silent Fallback Bugs (`Sefaria-Project` `/api/texts/` & `/api/v3/texts/`)**: Silent cross-work fallbacks (e.g., `Zohar 2:85a` resolving to *Tikkunei Zohar* or *Zohar Chadash* instead of Vilna `Zohar, Yitro 22:2`), dropped commentator prefixes (`Chiddushei Agadot on Shabbat 23b` falling back to bare `Shabbat`), liturgy-to-tractate leaks, and `> 120 KB` whole-book dumps.
3. **Linker v3 & Citation Graph (`Sefaria/links`, `berel-linker-ner`, `/api/find-refs`)**: Missing collective-attribution grounding (`בספרים`, `חכמי האמת`, `האריז"ל`, `הזוה"ק במק"א`), intermediate *cited-via* chains, adjacent-clause hijack inside commentator quotes, rare-word IDF witness blindness (`טפסר`), and lack of negative-canary verification gates.
4. **HuggingFace NLP Models (`BeRTevot`, `BEREL_3.0-hebrew-error-detector`, `BERURIA`)**: Proclitic/construct-`ה` attachment traps (`האר"י != האמר רבי יוחנן`), missing Chassidic/Kabbalistic polysemy and *geresh* elision exemptions (`הי'`, `בחי'`), `BEREL` false-positive spikes on acronyms and *maqaf* compounds, and single-subtoken scoring gaps in masked-LM error scoring.
5. **Embeddings & Semantic Chunking (`Rabbinic-Embedding-Bench` & `Patot`)**: Stream/register centroid bias ("anti-Chasidus lexical lock"), missing negative/decoy metrics (`HardNeg@12`), and Rabbinic rhetorical-boundary blindness in `Patot`.
6. **Vocalization (`Nikud`) & Unicode Orthography**: The `[\u0591-\u05C7]` *maqaf* (`U+05BE`) deletion bug across `23,204` Tanach verses, and the lack of a consonant-locked *ktiv malei* + morphological homograph guardrail layer for Rabbinic Hebrew.

---

## 1. Corpus Data & Schema (`Sefaria-Data` & `Sefaria-Export`)

### 1.1 Multi-Maamar Bundling in Chassidic & Drush Works
- **Observed Gap**: In Sefaria's *Shem MiShmuel* schema, independent discourses delivered on the same Shabbat, Yom Tov, or year are frequently concatenated under a single numbered chapter node (`96` raw chapters across *Vayeshev* and *Chanukah* actually contain `159` standalone discourses, a `1.66x` expansion). Several chapters mix distinct years, occasions (*Shabbat Chanukah*, *Zot Chanukah*, *Brit Milah*, *Seuda Shlishit*), or unrelated opening verses.
- **Impact on Sefaria**: Linker targets, topic tags, and RAG chunks attach at the coarse chapter level, mixing distinct conceptual arguments and diluting search relevance.
- **Recommended Improvement**: Introduce an optional discourse-boundary annotation layer (or structural `maamar` sub-node) driven by Hebrew grammatical openers:
  - **Fresh-topic openers**: `להבין`, `ענין`, `במדרש`, `כתיב`, `שנאמר`, `איתא ב...`, or bold year/occasion headers (`<b>שנת תרע"ב</b>`).
  - **Continuation markers** (must stay attached to preceding segment): `ונראה`, `והנה`, `ובזה`, `עפ"י`, `אמנם`, `ולפ"ז`, `ומעתה`, `וע"כ`.
  - See our deterministic + gated implementation in [`scripts/maamar_splitter.py`](../../scripts/maamar_splitter.py).

### 1.2 1-Indexed Numeric Bavli *Amud* References in `Sefaria-Export` / `links`
- **Observed Gap**: Downstream exports and certain link records emit 1-indexed numeric *amud* offsets for Babylonian Talmud (e.g., `Pesachim 111:7` instead of canonical `Pesachim 56a:7`, where `amud 111` corresponds to `daf = (111 + 1) // 2 = 56`, side `a` for odd and `b` for even).
- **Impact**: Naive ref parsers fail with 404 or index mismatches when resolving `Pesachim 111:7` against `Pesachim 56a:7`.
- **Recommended Improvement**: Normalize all Bavli link/export refs to standard `[daf][a|b]:[seg]` at export time, and add a canonical normalization helper in `Sefaria-Project` ref parsing so numeric *amud* refs resolve cleanly (`daf = (n + 1) // 2`, `a` if `n % 2 == 1` else `b`; implemented in [`scripts/hebrew_ref_resolver.py`](../../scripts/hebrew_ref_resolver.py)).

### 1.5 Category Taxonomy Pollution, Missing Whole-Work Pillars, Unsplit Mega-Blobs & Homonymous Titles
- **Observed Gaps (`Sefaria-Export` / `Sefaria-Data`)**:
  1. **Stale `mishnah_tosefta` Fallbacks**: Ingestion fallback paths labeled `1,271` non-Tannaitic books (`36,703` rows, including *Pele Yoetz*, *Mashmia Yeshuah*, *Tur*, *Siddur Ashkenaz*, *Midrash Lekach Tov*, and even modern commentators like *Cassuto*) under `category='mishnah_tosefta'`, causing downstream ranking/authority scorers to misclassify later works as Tier 2 Tannaitic texts.
  2. **Missing Classical Pillars & `>115K`-Word Unsplit Mega-Blobs**: Bulk exports omitted complete canonical texts frequently cited in Ashkenazi/Chassidic *drush* (*Tur* *Orach Chayim*/*Yoreh Deah*, *Siddur Ashkenaz/Sefard*, *Midrash Tanchuma*, *Teshuvot haRashba* parts I–VII), and bundled entire subsections (e.g. `Teshuvot haRashba part IV`) into single `115,791`-word rows excluded by standard `<= 2,500`-word FTS length guards.
  3. **Homonymous Title Collisions**: Queries for works sharing a classical and later Chassidic title (notably the Arizal's *Likkutei Torah* vs. Chabad's 1812 *Likkutei Torah*, despite the Arizal's work missing from Sefaria) silently resolved 18th–19th c. *acharonim* to earlier Kabbalistic attributions (`13` corpus instances).
- **Recommended Improvement**: Enforce canonical category allowlists (`is_canonical_mishnah_tosefta_ref()`), chunk `> 2,500`-word Sefaria nodes at section boundaries on export (`split_mega_blobs`, [`scripts/repair_sqlite_taxonomy.py`](../../scripts/repair_sqlite_taxonomy.py)), ingest complete classical pillars, and maintain automated duplicate-title author/era disambiguation ([`scripts/smlib/works_registry.py`](../../scripts/smlib/works_registry.py)) with honest `"Quoted via..."` (`quoted_in_witnesses[]`) provenance when a primary work is undigitized.

### 1.3 Diplomatic Preservation vs. Unmarked OCR/Print Mutations
- **Observed Gap**: Across *Vayeshev* and *Chanukah* alone, live Sefaria *Shem MiShmuel* text differs from the 1927–1934 Piotrków first printing in dozens of places—some fixing genuine printer errors, others silently altering valid Rabbinic forms or introducing new typos without provenance. Conversely, many OCR typos remain unmarked in Sefaria's live text.
- **Recommended Improvement**: Adopt a non-destructive layered schema alongside raw diplomatic text (`source_raw`):
  1. Keep `source_raw` immutable so scholarly citations and character offsets remain stable.
  2. Represent verified print/OCR corrections as offset-indexed diplomatic annotations (`editorial.typos[]` with `corrected_he`, `confidence`, `evidence_channels`, and UI `[צ״ל ...]` toggle) rather than silent string replacement.
  3. Represent modern punctuation/quote insertion as reversible offset edits (`editorial.punct_edits[]`) so readers can toggle between diplomatic and punctuated views without breaking citation anchors.

### 1.4 Container Mega-Blobs (`> 2,500` Words) & Modern Commentary Pollution
- **Observed Gap**: In `Sefaria-Export` (`715,953` segments ingested locally), certain structural nodes store entire essays or multi-chapter dumps (`> 2,500` to `> 20,000` characters) inside a single segment, and FTS/BM25 retrieval mixes pre-1926 classical works with modern annotated editions (e.g., Steinsaltz translations/explanations, contemporary summaries) when ranking short queries.
- **Recommended Improvement**: Add `word_count` and `compDate` / `era_tier` metadata directly to `Sefaria-Export` segment rows and Elasticsearch index mappings so citation/parallel queries can exclude `word_count > 2500` container nodes and optionally filter by composition date (`<= 1926` or `chronology_tier`).

---

## 2. REST API Wrong-Work Fallbacks (`Sefaria-Project`)

### 2.1 Silent Cross-Work Fallbacks on `/api/texts/` and `/api/v3/texts/`
During large-scale programmatic citation verification, Sefaria's text endpoints returned HTTP `200` payloads from completely different works than requested without warning:
- **Zohar Volume:Daf Fallbacks**: Requesting Vilna-pagination refs such as `Zohar 2:85a` or `Zohar 1:174a` silently resolved to `Tikkunei Zohar`, `Zohar Chadash`, `Zohar, Introduction` (*Hakdamah*), or dumped the umbrella book root `Zohar`. In reality, `Zohar 2:85a` maps deterministically via Vilna folio ranges (`ZOHAR_DAF_RANGES`) to `Zohar, Yitro 22:2`.
- **Dropped Commentator Prefixes**: Requesting `Chiddushei Agadot on Shabbat 23b` or `Rashi on ...` when a section is missing silently returned the bare base tractate (`Shabbat 23b`) or another commentator, dropping the `X on ` prefix.
- **Liturgy-to-Tractate Leaks**: Requests for liturgical sub-pieces (`Maoz Tzur`, `Al HaNissim`, `Modim`) silently resolved to Talmud tractates (`Shabbat`, `Berakhot`, `Pesachim`) instead of *Siddur*/*Machzor*.
- **Comma-Subsection Topic Drift & Whole-Book Dumps**: Requests with missing subsections after a comma (e.g., `Midrash, Chanukah`) silently resolved to an unrelated section (`Tzitzit`), or returned `> 120 KB` whole-book payloads.

### 2.2 Recommended API Improvements
1. **Add `?strict_ref=1` query parameter** on `/api/texts/{tref}` and `/api/v3/texts/{tref}` that returns HTTP `404` (or `422`) whenever exact work, commentator, or section resolution fails, instead of falling back to an umbrella/sibling work.
2. **Add `resolution_warning` / `fallback_from` fields** in the JSON response whenever fuzzy fallback occurs so API consumers never trust mismatched text silently.
3. **Integrate Vilna `Vol:Daf[a|b]` -> Parsha mapping** directly into Sefaria's `Zohar` `Ref` parser (matching our deterministic `ZOHAR_DAF_RANGES` lookup in [`scripts/smlib/work_matcher.py`](../../scripts/smlib/work_matcher.py)).

---

## 3. Linker v3 & Citation Graph (`Sefaria/links`, `berel-linker-ner`, `/api/find-refs`)

### 3.1 Collective & Unattributed Citations Missing from `Sefaria/links`
- **Observed Gap**: Chassidic, Kabbalistic, and Drush works routinely introduce canonical sources via collective phrases rather than exact book+chapter strings—for example `כמ"ש בספרים` ("as written in the sefarim"), `כמו שאמרו חכמי האמת`, `בכתבי האר"י`, `בזוה"ק במק"א` ("in the Holy Zohar elsewhere"), or `כ"ק אאמו"ר` (oral family traditions). Linker v3 and `Sefaria/links` omit almost all of these.
- **Our Proven Solution**: Our Step 6B pipeline clusters recurring unattributed phrases across years (`collective_motifs`), triangulates candidates via `external_cocitations` + local FTS5 + dense embeddings, folds multiple editions of the same classic onto `also_in_refs[]`, and distinguishes genuine unprinted oral traditions (`confirmed_oral_tradition`) from grounded print loci (documented in [Engineering Fix Note 07](../engineering-fixes/07-vague-attribution-grounding-pipeline.md) and [Note 38](../engineering-fixes/38-collective-motif-clustering-multi-witness-and-adaptive-cues.md)).

### 3.2 Adjacent-Clause Hijacks & Multi-Hop `cited_via` Chains
- **Observed Gap**: When an author quotes a secondary commentary (*Rashi*, *Maharal*, *Avnei Nezer*) that itself quotes an earlier verse or Midrash, naive linkers attach the inner verse directly or allow an earlier source (`Bereishit Rabbah`) to hijack the Rashi zone. Conversely, valid multi-hop citations lose their intermediary (`cited_via`).
- **Recommended Improvement**:
  - Partition paragraphs at explicit commentator cues (`ברש"י`, `וברמב"ם`, `ובמדרש`, `בש"ס`) and discourse boundaries (`ויש להבין`, `ונראה לפרש`) before candidate matching ([`scripts/citation_zone_matcher.py`](../../scripts/citation_zone_matcher.py)).
  - Represent intermediate quotes with explicit `cited_via` / `chain_children` edges in `Sefaria/links`.

### 3.3 Rare-Word IDF Witness Escalation & Multi-Dimensional Scoring
- **Observed Gap**: Overlap thresholds like `overlap >= 0.35` frequently short-circuit to a false generic witness when a passage shares common Hebrew function words while missing a single rare, diagnostic content word (e.g., `טפסר` appearing in `Rashi on Shabbat 23a:2:1` vs. a false `Ketubot 3b:4` match across `18` corpus instances).
- **Recommended Improvement**: Add an **IDF-weighted rare-word coverage check** and weakest-link **multi-dimensional scoring** (`lexical_fidelity`, `work_authority_match`, `span_boundary_integrity`, `chronological_plausibility`) like our [`scripts/smlib/citation_scorer.py`](../../scripts/smlib/citation_scorer.py) to Linker v3 post-ranking, preventing late/chronologically impossible or rare-word-dropping candidates from auto-linking.

### 3.4 Reference Obligation Auditing & Negative-Canary Evaluation
- **Observed Gap**: Precision/recall evaluations on `Sefaria/links` rarely distinguish *missed explicit authority cues* from *unmarked allusions*, and lack automated adversarial decoy checks in verification pipelines.
- **Recommended Improvement**: Adopt a deterministic **Reference Obligation Ledger** ([`scripts/smlib/obligation_ledger.py`](../../scripts/smlib/obligation_ledger.py)) that flags every explicit authority cue (`המהר"ל`, `בגמ'`, `תקה"ז`) lacking a covering link within `[cs - 55, ce + 95]`, and pair automated/LLM link verification with `6%–12%` shuffled **Negative Canary Decoys** enforced by a strict `< 3%` false-accept gate.

### 3.5 Quote-Worthiness Filtering, Secondary-Work Hijacks, Laminar Spans & Online Citation Graph
- **Observed Gaps**:
  1. **Unattributed Late-Work & Liturgy Hijacks**: Flat FTS `LIMIT 16` queries allow late *acharonim* (*Pele Yoetz*, *Tiferet Shlomo*, *Rosh David*, *Mashmia Yeshuah*, *Peri Tzadik*) that quote classical verses, *Siddur* prayers (`מי כעמך ישראל`), or *Midrash* verbatim to hijack primary sources and insert false `cited_via` edges—alongside non-citational Rabbinic prose glue (`ולפי האמור יובן`) mining false 3-word templates.
  2. **Partial Crossing Overlaps & Concept Clutter**: Independent n-gram matchers emit overlapping crossing spans (`cs1 < cs2 < ce1 < ce2`) instead of unified multi-source spans or strictly nested sub-spans, and repeat identical links on recurring conceptual terms in the same paragraph.
- **Recommended Improvements**:
  1. **Tier-Stratified FTS & Inverse Quotation Genealogy**: Query classical Tier 1–3 strata ahead of Tier `>= 4` works and trace embedded parenthetical refs or Tier 1–3 FTS ancestors whenever a late work matches ([`scripts/citation_zone_matcher.py`](../../scripts/citation_zone_matcher.py)).
  2. **Contrastive Prose Log-Odds & Concept-vs-Glue Gating**: Compare phrase document frequency in a broad target corpus vs. classical canon ([`scripts/smlib/quote_worthiness.py`](../../scripts/smlib/quote_worthiness.py)), archive non-primary expounders off inline footnotes into an external graph rather than dropping or mis-citing them, and deduplicate conceptual allusions to first occurrence per paragraph without curly quote marks.
  3. **Local Vector+Graph Store (`citation_graph.sqlite`) with Gram-Schmidt Delta Vectors & Interpretive Angles**: Encode orthogonalized `delta_vec` (`expounder - proj_base(expounder)`), quote-masked `residual_vec`, and online positive/negative prototype feedback vectors directly on local SQLite graph edges ([`scripts/smlib/citation_graph.py`](../../scripts/smlib/citation_graph.py)), clustering both external expounders (`expounding_sources[]`) and corpus discourses by interpretive angle ([`scripts/citation_expounder_pipeline.py`](../../scripts/citation_expounder_pipeline.py)).
  4. **Laminar Span Tree & Multi-Segment Anaphora Stack**: Enforce strictly nested or disjoint citation spans (zero partial crossing overlaps) and resolve anaphoric `"שם"` (`ברש"י שם`) across prior paragraphs via a typed work-locus stack ([`scripts/citation_chain_builder.py`](../../scripts/citation_chain_builder.py)).

---

## 4. HuggingFace NLP Models (`BeRTevot`, `BEREL_3.0`, `BERURIA`)

### 4.1 `Sefaria/BeRTevot`: Morphology & Domain Gaps
- **Proclitic & Definite-Article Attachment Traps**: Naive prefix stripping/reattachment over acronym expansions produces corrupt Hebrew such as `האר"י` -> `האמר רבי יוחנן`, `לעוה"ז` -> `לבעולם הזה`, `הרמב"ם` -> `הרבי משה בן מימון`, or double-article `ה` collisions (`בה` + `העולם`). Our `rashei_tevos_resolver.py` + `BeRTevotRanker.suggest_unknown_acronym()` eliminates this by enforcing a validated proclitic whitelist (`PROCLITIC_WORD_MAP`) and blocking `pf.endswith("ה") and exp.startswith("ה")`.
- **Missing Exemptions**: Hebrew calendar years (`תר"ע–תרפ"ו`), parenthesized Talmud/Zohar folio refs `(כ"ג:)`, `(מ"ד.)`, verse numerals, and Eastern European Piotrków *geresh* elisions (`הי'`, `בחי'`, `שהי'`) must be exempted before running `BeRTevot` so they are never misclassified as acronyms.
- **Chassidic & Kabbalistic Polysemy**: Standard training data under-represents Chassidic/Kabbalistic senses such as `זו"נ` (`זכר ונקבה` vs. `זעיר אנפין ונוקבא`), `ב"ד` (`בית דין` vs. `בית דוד` vs. `בן דוד`), `ר"ב` (`רבי שמחה בונם מפרשיסחא`), and `תקה"ז` (`תיקוני הזוהר`). Publishing a Chassidic/Kabbalistic split of `BeRTevot` training examples would raise accuracy across all 18th–20th century Drush literature.

### 4.2 `Sefaria/BEREL_3.0-hebrew-error-detector`: Calibration & Benchmark Gaps
- **False-Positive Spikes**: Running `BEREL_3.0-hebrew-error-detector` across `635` Piotrków Rabbinic segments revealed high false-positive probabilities (`0.85–0.93`) on valid Rabbinic acronyms with `"`/`'`, *maqaf*-joined words, and valid 2–3 letter Rabbinic proclitic stacks (`וכשנראה`, `דמהא`).
- **Recommended Improvements**:
  1. Split *maqaf* (`U+05BE`) compounds into sub-words before BEREL tokenization while tracking original token offsets (avoiding `UNK` / WordPiece boundary artifacts).
  2. Calibrate per-register operating thresholds in the model card (e.g., `0.872` standalone vs. `0.35` when corroborated by edit-1/collocation/MLM evidence, vs. `0.94` for corpus-attested tokens).
  3. Expand `Sefaria/he_berel_gold` with historical first-printing Ashkenazi/Chassidic texts containing *rashei tevos* and *geresh* elisions so detectors are benchmarked on real print OCR noise rather than synthetic perturbations alone.

### 4.3 `Sefaria/BERURIA`: Subword-Aware Error Scoring
- **Observed Gap**: Many Rabbinic inflectional typos (e.g., `בהשתלשלית` vs. `בהשתלשלות`) split into multiple BPE/WordPiece subtokens in ModernBERT (`BERURIA`), meaning single-`[MASK]` scoring skips them completely.
- **Recommended Improvement**: Document and provide a reference helper for **equal-length `K`-mask pseudo-log-likelihood (`1 <= K <= 4`)** comparing `sum(log P(alt_k | ctx)) - sum(log P(orig_k | ctx))` across OCR-confusion neighbors (`detect_typos.score_mlm_logodds_for_segment()`).

---

## 5. Embeddings & Semantic Chunking (`Rabbinic-Embedding-Bench` & `Patot`)

### 5.1 Stream Centroid Bias & Missing Negative Benchmarks in `Rabbinic-Embedding-Bench`
- **Observed Gap**: Dense retrieval across classical Jewish texts exhibits severe **register/stream lexical lock**—querying a Chassidic or Kabbalistic discourse overwhelmingly retrieves works sharing surface Chassidic vocabulary (`עולמות`, `צמצום`, `התלבשות`) while missing foundational *Maharal*, *Rishonim*, or *Bavli* conceptual parallels. Conversely, generic queries retrieve Chassidic paraphrases ahead of primary sources.
- **Our Proven Solution**:
  1. **Per-Stream Centroid Debiasing**: Subtract `alpha * stream_centroid` (`alpha = 0.5`) from candidate embeddings when scoring cross-register parallels ([`scripts/semantic_embeddings.py`](../../scripts/semantic_embeddings.py)).
  2. **Hard Negative Decoy Evaluation (`HardNeg@12`)**: Alongside `MRR` and `Recall@K`, `Sefaria/Rabbinic-Embedding-Bench` should include verified **hard negatives** (lexically similar passages rejected by scholars) and report `HardNeg@12`. Measuring `HardNeg@12` on our 4-split benchmark ([`scripts/eval_parallel_recall.py`](../../scripts/eval_parallel_recall.py)) was essential to cut false positives by `20%` when upgrading from `e5-small` to `ein-mishpat-ai-1.7b`.
  3. **Multilingual / Cross-Era Evaluation**: Add `dicta-il/neodictabert-bilingual-embed` (`768d`, `4,096`-token context) and long-discourse Chassidic/Lomdus pairs to `Sefaria/Rabbinic-Embedding-Leaderboard`.

### 5.2 Improving `Sefaria/Patot` for Rabbinic Discourse Chunking
- **Observed Gap**: `Patot` Pass 1 relies on external embedding API calls (e.g., Gemini embeddings) to detect topic shifts between segments, and Pass 2 splits oversized segments at generic sentence punctuation.
- **Recommended Improvements**:
  1. **Zero-API Local CPU Mode**: Support local Rabbinic encoders (`ein-mishpat-ai`, `neodictabert-bilingual-embed`, or `BERURIA` CLS pooling) so `Patot` runs offline without cloud API costs or rate limits.
  2. **Rabbinic Rhetorical Break Snapping**: In Pass 2, snap chunk boundaries to Hebrew discourse transition cues (`והנה`, `ויש להבין`, `ונראה לפרש`, `ובזה יובן`, `עוד יש לדקדק`, `אמנם`, `מעתה`, `נמצא`) and `<b>...</b>` header guards.
  3. **Parenthesis & Quote Integrity**: Track parenthesis depth so Pass 2 never slices inside parenthetical folio locators like `(שבת כ"ג:)` or short inline quotes (implemented in our `split_sliding_word_chunks()`).

---

## 6. Vocalization (`Nikud`) & Unicode Orthography

### 6.1 The Masoretic *Maqaf* (`U+05BE`) Deletion Bug
- **Observed Gap**: Regexes of the form `[\u0591-\u05C7]` are widespread across Hebrew NLP scripts—and delete Masoretic *maqaf* (`U+05BE`), *paseq* (`U+05C0`), *sof pasuq* (`U+05C3`), and *nun hafukha* (`U+05C6`) alongside vowel points because those punctuation codepoints sit inside the `\u0591–\u05C7` Unicode block! Deleting `U+05BE` glues hyphenated Biblical words together (`יָשֶׁת־חֹשֶׁךְ` -> `ישתחשך`), corrupting `23,204` Tanach verses for word-level search, FTS5 indexing, and token alignment.
- **Recommended Improvement**: Replace `[\u0591-\u05C7]` globally across `Sefaria-Project`, `Sefaria-Data`, and HuggingFace tokenizers/preprocessors with an explicit separator-first diacritic class (`\u0591-\u05BD\u05BF\u05C1-\u05C2\u05C4-\u05C5\u05C7`, converting `U+05BE`/`U+05C0`/`U+05C3` to spaces before stripping marks), as enforced in [`scripts/smlib/hebrew_text.py`](../../scripts/smlib/hebrew_text.py).

### 6.2 Consonant-Locked Vocalization & Homograph Guardrails for Rabbinic Hebrew
- **Observed Gap**: Unsupervised Nakdan vocalizers frequently corrupt Chassidic/Rabbinic homographs (`חַיּוֹת` "animals" instead of `חִיּוּת` "vitality"; `שַׁלְוָה` instead of `שֶׁלָּוָה`; `מְכַוֵּן` instead of `מָכוֹן`; `הִשְׁפַּעְתָּ` instead of `הַשְׁפָּעַת`) and mutate `ktiv chaser` / `ktiv malei` spellings of the original print edition.
- **Recommended Improvement**: Pair neural vocalizers with:
  1. **Consonant-invariant `difflib` vowel projection** (`source_raw` consonants locked byte-for-byte while importing modern `ktiv malei` hints).
  2. **Sefaria Tanach/Chazal `skeleton_vav_yod` shingle overlay** transferring Masoretic/Dicta vocalization onto quoted verses without altering source consonants.
  3. **Declarative consonant-locked collocation rules** (`local_db/rabbinic_nikud_rules.json`) + morphological clash sieves (`scripts/nikud_aligner.py`).

### 6.3 Syntactic Direct-Object Transitivity, Cohortatives & 2-Word Canonical Idiom Overlays
- **Observed Gap**: Neural vocalizers misread transitive verbs before direct-object pronouns/markers (`יִחְיֶ' אוֹתוֹ` vs. `יְחַיֶּ' אוֹתוֹ`, `הֲדָחָה אֶת` vs. `הִדְחָה אֶת`), plural/cohortative invitations (`בּוֹאוּ נֵרְדְּ` vs. `בּוֹאוּ נֵרֵד`), and uncited 2-word Biblical idioms (`סוּר מְרַע` / `עָשָׂה טוֹב` from *Psalms* 34:15) below 3-word shingle thresholds.
- **Recommended Improvement**: Pair syntactic prefix-free transitivity/cohortative rules with a consensus 2-word pointed Tanach/Siddur idiom overlay (`build_shadow_idiom_index()` / `overlay_shadow_idioms()` in [`scripts/repair_nikud_and_homographs.py`](../../scripts/repair_nikud_and_homographs.py), stripping Masoretic *maqaf* `U+05BE` and leading canonical proclitics while enforcing consonant locking).

---

## 7. Summary Matrix of Upstreamable Components

| Opportunity Area | Evidence / Scale in *Shem MiShmuel* | Concrete Upstream Target | Reference Implementation in This Repo |
| --- | --- | --- | --- |
| Masoretic *maqaf* (`U+05BE`) safe normalization | Fixed `23,204` Tanach verses (`Psalms 18:12` overlap `0.233 -> 0.95`) | `Sefaria-Project`, `Sefaria-Data`, HF preprocessing | [`scripts/smlib/hebrew_text.py`](../../scripts/smlib/hebrew_text.py) |
| Wrong-work API fallback & Vilna Zohar daf resolver | Guarded `225,059` Sefaria rows; resolved `Zohar Vol:Daf` | `Sefaria-Project` (`/api/texts/`, `/api/v3/texts/`) | [`scripts/smlib/sefaria_client.py`](../../scripts/smlib/sefaria_client.py), [`scripts/smlib/work_matcher.py`](../../scripts/smlib/work_matcher.py) |
| 1-indexed Bavli *amud* ref normalization | Normalized `Pesachim 111:7 -> 56a:7` cleanly | `Sefaria-Project`, `Sefaria-Export` | [`scripts/hebrew_ref_resolver.py`](../../scripts/hebrew_ref_resolver.py) |
| Multi-maamar chapter splitting & occasion tagging | `96` chapters -> `159` standalone discourses (`0` consonant edits) | `Sefaria-Data` Chassidic/Drush schemas | [`scripts/maamar_splitter.py`](../../scripts/maamar_splitter.py) |
| Proclitic-safe *rashei tevos* & Chassidic polysemy | `5,737` spans, `504` contextual overrides, `0` corrupt prefixes | `Sefaria/BeRTevot` & lexicon | [`scripts/rashei_tevos_resolver.py`](../../scripts/rashei_tevos_resolver.py), [`scripts/sefaria_nlp.py`](../../scripts/sefaria_nlp.py) |
| Collective-attribution grounding & motif clustering | Grounded `בספרים` / `חכמי האמת` / `הזוה"ק במק"א` | `Sefaria/links`, Linker v3 | [`scripts/smlib/collective_motifs.py`](../../scripts/smlib/collective_motifs.py) |
| Reference Obligation Ledger & 8D citation scorer | `0/141` (`0.00%`) decoy false-accepts; rare-word IDF escalation | `Sefaria-Project` Linker evaluation | [`scripts/smlib/obligation_ledger.py`](../../scripts/smlib/obligation_ledger.py), [`scripts/smlib/citation_scorer.py`](../../scripts/smlib/citation_scorer.py) |
| `BEREL_3.0` *maqaf* calibration + `BERURIA` multi-subtoken PLL | `138` verified diplomatic `צ״ל` typos across `91` shards | `Sefaria/he_berel_gold`, `BEREL_3.0`, `BERURIA` | [`scripts/detect_typos.py`](../../scripts/detect_typos.py) |
| Stream-debiased embeddings & `HardNeg@12` eval | `-20%` `HardNeg@12` across 10-stream 4-split benchmark | `Sefaria/Rabbinic-Embedding-Bench` | [`scripts/eval_parallel_recall.py`](../../scripts/eval_parallel_recall.py), [`scripts/semantic_embeddings.py`](../../scripts/semantic_embeddings.py) |
| Rabbinic discourse-aware local `Patot` chunking | Parenthesis/quote-safe Pass-2 snapping at zero API cost | `Sefaria/Patot` | [`scripts/semantic_embeddings.py`](../../scripts/semantic_embeddings.py) |
| Consonant-locked Rabbinic nikud & homograph rules | `100.00%` vocalizable coverage (`76,231/76,231` tokens) | Dicta/Sefaria vocalization pipelines | [`scripts/nikud_aligner.py`](../../scripts/nikud_aligner.py), [`scripts/repair_nikud_and_homographs.py`](../../scripts/repair_nikud_and_homographs.py) |
| Taxonomy repair, whole-work pillars & mega-blob splitting | Reclassified `36,703` `mishnah_tosefta` rows; split `115K`-word Rashba blob | `Sefaria-Export` ingestion & categories | [`scripts/repair_sqlite_taxonomy.py`](../../scripts/repair_sqlite_taxonomy.py), [`scripts/smlib/works_registry.py`](../../scripts/smlib/works_registry.py) |
| Local vector+graph expounder store, Laminar spans & worthiness gate | Eliminated crossing overlaps, Tier 5+ hijacks, & homonym collisions | `Sefaria/links`, Linker v3 & RAG graph | [`scripts/smlib/citation_graph.py`](../../scripts/smlib/citation_graph.py), [`scripts/smlib/quote_worthiness.py`](../../scripts/smlib/quote_worthiness.py), [`scripts/citation_expounder_pipeline.py`](../../scripts/citation_expounder_pipeline.py) |
| Missing core Bavli/Rashi daf coverage & Zohar anaphoric snippet context | *Ketubot 111a* + *Rashi on Ketubot 111a* absent from mirror; `Zohar, Tetzaveh 15:2` opens mid-pronoun without `15:1` referent | `Sefaria-Export`, Sefaria snippet windowing | [`scripts/citation_chain_builder.py`](../../scripts/citation_chain_builder.py), [`local_db/authority_cues_registry.json`](../../local_db/authority_cues_registry.json) |
| Tier A Classical Pillar coverage (`1,164,280` segs), 0-based `Daf` flattening & external-content FTS5 | Compacted SQLite `-56.7%` (`13,541.1 MB -> 5,857.8 MB -> 6,670.7 MB`) while indexing `630` Tier A works (`Bavli`, `Rishonim`, `Midrash Rabbah/Halacha`, `Yerushalmi`, `Mishnah/Tosefta`) with trigger-managed FTS5 | `Sefaria-Export`, SQLite FTS5 reference schemas | [`scripts/sefaria_export_ingester.py`](../../scripts/sefaria_export_ingester.py), [`scripts/optimize_sqlite.py`](../../scripts/optimize_sqlite.py) |
| Cross-corpus `[ד"ה ...]` stitching, Hebrew numeral gershayim & *geresh*-contraction stems | Prevents `קי"א` splitting into `110:1` (`parse_hebrew_classical_ref`), matches `הי'`/`היה` + `דאוריית'`/`דאורייתא`, and stitches `N-1` `[ד"ה ...]` / referent clauses across Bavli, Midrash, Rashi, and Zohar | `Sefaria-Project` ref parser, `Sefaria/links`, Linker v3 | [`scripts/hebrew_ref_resolver.py`](../../scripts/hebrew_ref_resolver.py), [`scripts/citation_chain_builder.py`](../../scripts/citation_chain_builder.py) |
| Piotrkow print/OCR typos & space-delimited Bavli leaf refs in Sefaria exports | Piotrkow/Sefaria `Shem MiShmuel, Vayigash` contains `חכמת אדם תואר פניו` (for `תאיר`, Ecclesiastes 8:1) and `מלו לעצמו` (for `ממנו`); local Sefaria Bavli export includes space-delimited refs (`Bava Batra 58a 7`) alongside canonical colon-delimited refs (`Bava Metzia 84a:8`), and Otzaria Midrash Rabbah chunks duplicate canonical Sefaria `Bereshit Rabbah` entries with raw chunk numbers (`#2115`) | `Sefaria-Export` text normalization, Shem MiShmuel OCR errata | [`local_db/typo_overrides.json`](../../local_db/typo_overrides.json), [`scripts/parallel_retriever.py`](../../scripts/parallel_retriever.py) |
| Multi-segment Bavli quote fragmentation & Chazal-vs-Rishon witness hijacking | Single-segment Bavli leaf refs (e.g. `Pesachim 50a:19`) split continuous Gemara quotations across adjacent segments (`Pesachim 50a:18-20`), causing `LEXICAL_COLLAPSE` unless expanded across neighbor segments; Chazal-attributed quotes (`כאמרם ז"ל בפסוק וזכרתי להם ברית ראשונים` -> `Sifra, Bechukotai, Chapter 8:10`) can be hijacked by Rishonim (`Rabbeinu Bahya, Vayikra 26:45:1`) or Midrashim quoting the same Tanach verse (`Shemot Rabbah 13:3` vs `Exodus 10:1`) | `Sefaria/links`, Linker v3 multi-segment ranges | [`scripts/citation_chain_builder.py`](../../scripts/citation_chain_builder.py), [`scripts/smlib/editorial_sync.py`](../../scripts/smlib/editorial_sync.py) |
| Late Midrash anthology & supercommentary taxonomy bleed, sparse Targum exports, duplicate Midrash spelling & undigitized oral Chassidic masters | *Midrash Lekach Tov* (~1108 CE Rishon, `8,179` rows) plus 19th-century *Beur HaRe'em on Midrash Lekach Tov* (`2,378` rows) and *Notes and Corrections on Midrash Lekach Tov* are categorized under classical `Midrash/Aggadah` (allowing them to outrank Rashi and *Targum Jonathan on I Samuel 2:4* across `7` corpus hijacks); local export contains only `14` Targum rows and mixes `Bereshit Rabbah` / `Bereishit Rabbah` and `Avot` / `Pirkei Avot`; oral Torah of *Chidushei HaRim*, *Kotzk*, and *Peshischa* lacks standalone Sefaria editions and requires cross-referencing disciple witnesses (*Sefat Emet* `מאא"ז מו"ר זצלה"ה`, e.g., `Sefat Emet, Exodus, Vaera 1:4`) | `Sefaria-Data` categories & Targum exports, `Sefaria/links` disciple-witness attribution | [`local_db/works_registry.json`](../../local_db/works_registry.json), [`local_db/authority_cues_registry.json`](../../local_db/authority_cues_registry.json), [`scripts/smlib/disciple_witnesses.py`](../../scripts/smlib/disciple_witnesses.py), [`scripts/smlib/corpus_quote_memory.py`](../../scripts/smlib/corpus_quote_memory.py) |

## December 2026 Addendum: Vayechi 5676 Corpus Audit Findings

During the systemic root-cause audit of `vayechi-5676-01` (*Sod Chiyus Yaakov BeMitzrayim*) and its sibling maamarim across all 331 shards, five upstream Sefaria catalog, Linker, and vocalization gaps were identified and mitigated locally:

1. **Missing Primary Lurianic Editions (*Likkutei HaTorah* / *Sefer HaLikkutim*) & Chabad Title Collision**:
   - Sefaria's Kabbalah catalog (`70` works in `gs://sefaria-export/json/Kabbalah/`) includes `Sha'ar HaPesukim`, `Sha'ar HaKavanot`, `Sha'ar HaMitzvot`, `Sha'ar HaGilgulim`, `Pri Etz Chaim`, and `Etz Chaim`, but lacks both the Zolkiew 1775 *Likkutei HaTorah mehaAri* (the popular Ashkenazic/Chassidic print redaction parallel to *Sha'ar HaPesukim*, e.g. Yaakov's `130` years prior to descending to Egypt rectifying Adam HaRishon's `130`-year *pegam brit*, parallel to `Sha'ar HaPesukim, Parashat Vayigash 7`) and Chaim Vital's *Sefer HaLikkutim*.
   - Simultaneously, Sefaria hosts Schneur Zalman of Liadi's *Likkutei Torah* (1848) under the bare canonical title `Likkutei Torah`, creating an automatic title-collision trap whenever pre-Chabad or Polish-Chassidic texts cite `בלקוטי התורה מהאר"י ז"ל`. Ingesting *Sefer HaLikkutim* and registering `ליקוטי התורה להאר"י` as a cross-edition alias/alt-title mapping onto `Sha'ar HaPesukim` + *Sefer HaLikkutim* would resolve hundreds of Lurianic citations across Chassidic literature.
2. **Postpositive Clause-Closing Attribution Blindness (`<quoted_clause> כמ"ש הרמב"ן,`)**:
   - Rabbinic prose frequently places attribution markers at the *end* of the quoted clause immediately before a comma (`ואברהם ויצחק הי' כמלכים כמ"ש הרמב"ן, ויעקב...` -> `Ramban on Genesis 25:34:1`; `לפרוע השט"ח של כי גר יהי' זרעך וכמ"ש הרמב"ן,` -> `Ramban on Genesis 15:13:1`). Forward-only Linker windowing attaches the citation to the unattributed clause *after* the comma. Bidirectional clause segmentation conditioned on immediate post-authority punctuation fixes this class across the corpus.
3. **Defective Rabbinic Verse Orthography after Explicit Scripture Cues (`פירוש הכתוב תגלנה עצמות דכית`)**:
   - In `Shem MiShmuel` (`vayechi-5676-01`, `miketz-5673-01`, `vaeschanan-5675-05`, and `Shem MiShmuel, Sukkot 11:2`), `Psalms 51:10` (`תָּגֵלְנָה עֲצָמוֹת דִּכִּיתָ`) is quoted three times with explicit Scripture cues (`פירוש הכתוב`, `מקרא שנאמר`, `הכתוב`) to expound the *Avnei Nezer*'s Aramaic/Targumic gloss `דִּכִּיתָ = טִהַרְתָּ` (`דְּכִי`), yet Sefaria's online *Shem MiShmuel* edition leaves these explicit verse quotes unlinked.
4. **Inline Ellipsis Split (`וכו'` / `וגו'`) & Left-Edge Polarity/Quantifier Clipping (`ולא`, `דכל`, `דהא כל`)**:
   - Classical quotations abridged mid-sentence with `וכו'` (`דהא כל יומי לא אקרי ויחי וכו' בתר דנחת למצרים אקרי ויחי`, `Zohar, Vayechi 16:112`) or opening with proclitic-attached negations/quantifiers (`ולא ראה טפת קרי מימיו`, `Bereshit Rabbah 79:1`; `דכל יומוי לא אקרי ויחי`) are routinely split into disconnected spans or clipped past the leading negation by stopword-filtered matchers.
5. **Dicta *Ktiv-Malei* Morphological Segmentation Traps on Rabbinic Prose**:
   - Unsupervised *ktiv-malei* vocalization exhibits four systematic morphological failure modes on Rabbinic Hebrew: (a) mis-segmenting plene abstract nouns like `שלימותו` / `משלימותו` / `לשלימותו` as `שֶׁ-` + `לְ-` + 3pl finite verb (`שֶׁלֵּימוּתוּ` / `מִשֶּׁלְּיָמוּתוּ` instead of `שְׁלֵימוּתוֹ` / `מִשְּׁלֵימוּתוֹ`), (b) pointing `על שכמו` as `*עַל שֶׁכְּמוֹ` instead of `עַל שִׁכְמוֹ`, (c) reading relative-clause 2ms *Piel* past verbs (`אשר טהרת`, `שטהרת`) as bare construct nouns (`טָהֳרַת`, `שֶׁטַּהֲרַת`) even before clause breaks where no nomen rectum can follow, and (d) reading periphrastic `הָיָה ... מטרדו ומסלק` as `מִ-` + noun (`מִטְרָדוֹ`) instead of *Piel* participle `מְטָרְדוֹ`.

## December 2026 Addendum II: Vayechi 5674 & 5677-02 Audit Findings (47-Item Systemic Sweep)

During the 47-item root-cause audit across `vayechi-5674-01` and `vayechi-5677-02` (and `--audit-process` across all 331 shards), six additional Sefaria data, URL-routing, Linker, and vocalization gaps were identified and addressed upstream-compatibly:

1. **Missing Primary Witnesses in Subset/Tiered Mirrors & Haggadah Commentary Hijacks**:
   - Six heavily cited primary loci were absent from local Sefaria subset mirrors or outranked by secondary Haggadah/Yalkut compilations quoting them verbatim: `Pesachim 118a:10` (`קשין מזונותיו של אדם כקריעת ים סוף`, hijacked by *Midrash BeChiddush on Pesach Haggadah* `7:1`), `Bereshit Rabbah 97:3` (`הקיש פרנסה לגאולה מה גאולה כפלים אף פרנסה כפלים`, hijacked by `Yalkut Shimoni on Torah 157:1`), `Bereshit Rabbah 96:1` (`כיון שנפטר יעקב אבינו נסתמו עיניהם ולבם של ישראל מצרת השעבוד`, hijacked by Rashi's abridged quote on `Genesis 47:28:1`), `Rashi on Zevachim 62a:8:2` (`והוא הכבש, שהוא פניו של מזבח... מחמת שהפתח שם`, mis-matched to `Rashi on Yoma 59a:16:3`), `Shabbat 118a:8` (`כל המענג את השבת... נחלת יעקב אביך`, mis-matched to the homonymous book title `נחלת יעקב`), `Niddah 43a:4` (`כל שכבת זרע שאין כל גופו מרגיש בה`, paraphrased in Chassidic literature via `רמ"ח איבריו`), and coordinated dual-authority Kabbalistic pairs (`ובזוה"ק ובאר"י ז"ל` -> `Zohar, Beshalach 13:160` + `Sha'ar HaKavanot, Sermons on Passover 12:4`).
   - Upstream recommendation: Tag Haggadah and *Yalkut* compilations with explicit quotation-carrier provenance links (`quotes_primary_ref`) in `Sefaria/links` so Linker v3 promotes the underlying *Bavli* or *Midrash Rabbah* source whenever no Haggadah/Yalkut title cue is present.
2. **Sefaria Web URL Encoding for Commentator-on-Bavli Refs (`Rashi_on_Yoma_59a.16.3` vs. `Rashi_on_Yoma.59a:16:3`)**:
   - Sefaria's canonical web router uses underscores between title words and a dot separator only for sub-segment indices (`https://www.sefaria.org/Rashi_on_Yoma_59a.16.3`, `https://www.sefaria.org/Rashi_on_Zevachim_62a.8.2`), whereas raw API `tref` strings use spaces and colons (`Rashi on Yoma 59a:16:3`) and `source_version_url` points to `/texts` edition roots rather than segment deep links. Emitting canonical `sefaria_web_url()` links and prioritizing `sefaria_url` ahead of `source_version_url` prevents broken or edition-root links in downstream readers.
3. **Symmetric Right-Edge Quote Boundary Drift & Inline Gloss/Midrash Clipping**:
   - Just as stopword-filtered matchers clip 1-2 witness-attested polarity/quantifier tokens on the left edge, they exhibit two symmetric right-edge defects: (a) dropping witness-attested trailing clitics/particles (`אותו`, `בה`, `לו`, `בכפלים`) or leaving trailing authorial conjunctions (`כי`, `שפירושו`), and (b) swallowing immediate post-verse Aramaic/Midrashic gloss transitions (`כל אשר תמצא ידך לעשות בכחך, מאי בכוחך...` on `Ecclesiastes 9:10`, or `במדרש תולדות ויצא הראשון אדמוני כלו כאדרת שער, לשון אדרת...` where `תולדות` is a Parsha locator before `Genesis 25:25` inside `Bereshit Rabbah 63:8`). Symmetric Three-Plane right-edge alignment (`recover_trailing_witness_tokens` + `trim_trailing_dangling_anchor_tail` + `verse_quote_gloss_stop_cues_he`) eliminates both failure modes.
4. **Fused Postpositive Authority Cues (`כבזוה"ק`, `כבמדרש`) Across Bracketed Editorial Interpolations**:
   - Beyond space-separated `<clause> כמ"ש <Authority>,`, Rabbinic authors frequently fuse `כ + ב + <Work>` (`שעיר של ר"ח [ובזה"ז ע"י הזכרת הקרבן] נסתלק הסט"א כבזוה"ק,` and `התורה הזיין לפני' ולאחרי' כבמדרש`). Linker clause segmenters should treat fused `כב<Authority>` before clause-closing punctuation (skipping balanced `[...]` interpolations) identically to postpositive `כמ"ש <Authority>`.
5. **Chassidic `BeRTevot` Polysemy (`ג"ע`: *Gan Eden* vs. *Gilui Arayot*) & Piotrkow `אפו'`/`לפני'` Orthography**:
   - Across 64 corpus occurrences of `ג"ע` (and proclitic forms `הג"ע`, `בג"ע`, `לג"ע`, `מג"ע`), 22 denote *Gan Eden* (`גן עדן`, e.g., `הלב הוא הג"ע שבאדם והעינים הם שערי ג"ע`, `פירות ג"ע`, `בג"ע דארעא`) rather than the cardinal transgression *Gilui Arayot* (`גילוי עריות`). Similarly, `דה"ט` in Chassidic *drush* expands to `דהיינו טעמא` (not `דהאי טעמא`), `שבתות ויו"ט` expands plural `ויו"ט` to `וימים טובים`, Piotrkow `אפו'` / `שאפו'` is a vav-for-yod print swap for `אפי'` (`אפילו`, never Modern Hebrew `אֵפוֹא`), and trailing-geresh `לפני'` (`8` corpus hits) is always the 3fs suffix elision `לְפָנֶיהָ` (`לְפָנֶי'`), never construct `לִפְנֵי`.
6. **Intra-Discourse Proclitic Stem Vocalization Propagation (`בְּכִפְלַיִם` -> `הַכִּפְלַיִם`, `זָכוֹר וְשָׁמוֹר` -> `דְּשָׁמוֹר` / `וְזָכוֹר`)**:
   - When a discourse quotes a pointed source word (`בְּכִפְלַיִם` from `Bereshit Rabbah 97:3`, or paired Shabbat *dibrot* `זָכוֹר וְשָׁמוֹר`) and immediately analyzes that word with a different proclitic (`מַהוּ הַכִּפְלַיִם`, `דְּשָׁמוֹר גּוֹרֵם ... וְזָכוֹר הוּא`), standalone sentence vocalizers lose the cross-sentence lemma lock (`*הַכְּפָלִים`, `*דְּשִׁמּוּר`, `*וְזָכוּר`). Propagating proclitic-stripped pointed stems across the discourse (`propagate_canonical_vocalization_in_maamar`) restores contextual reading accuracy automatically.
