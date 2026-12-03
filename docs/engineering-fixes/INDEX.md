# Shem MiShmuel Engineering Fixes & Architecture Techniques Index

This directory maintains concise, structured engineering notes documenting the non-obvious bugs discovered, root causes isolated, algorithms designed, and regression gates added while building the *Shem MiShmuel* digital corpus and study platform.

Every topic document follows a uniform two-tier structure:
1. **`## Summary`** at the top — a crisp executive overview of the challenge, the core engineering idea, and measured outcomes.
2. **`## Details`** below — concrete real-world failures from *Parshas Vayeshev* and *Chanukah*, root-cause diagnostics, implementation specifics, links to scripts/data artifacts, and automated verification checks.

---

## Categorized Index

### 1. Rabbinic Orthography, Vocalization & Abbreviations

- **[01 — Consonant-Locked Rabbinic Nikud & 4-Layer Homograph Defense](./01-consonant-locked-nikud-and-homograph-defense.md)**  
  Protects the 1927–1934 Piotrków first-printing consonantal text while achieving `100.00%` vocalizable Hebrew coverage (`76,231/76,231` words across `635` segments). Combines modern *biur*-assisted `ktiv malei` hinting (`MODERN_DOUBLED_PAIRS`, solving homographs like `שַׁלְוָה` vs. `שֶׁלָּוָה`), temporary Piotrkow *geresh* expansion (`הי'`, `בחי'`), Sefaria vocalized quote transfer, `difflib` consonant-locked vowel projection, and persistent manual overrides (`scripts/nikud_aligner.py`, `scripts/repair_nikud_and_homographs.py`, `local_db/rabbinic_nikud_overrides.json`).

- **[02 — Shared Rashei Tevos Proclitic & Contextual Disambiguation](./02-rashei-tevos-proclitic-and-contextual-disambiguation.md)**  
  Replaces duplicated regex dictionaries with a single morphology-aware resolver (`scripts/rashei_tevos_resolver.py`) plus `504` contextual overrides (`local_db/rashei_tevos_contextual_overrides.json`) across `5,737` accordion/tooltip spans. Eliminates proclitic mangling (`האר"י` != `האמר רבי יוחנן`; `לעוה"ז` != `לבעולם הזה`), ungrammatical `"A / B"` slash guesses, and false expansions on Hebrew years or folio numerals (`scripts/repair_rashei_tevos.py`).

### 2. Local Sefaria Retrieval, Indexing & Reference Resolution

- **[03 — Masoretic Maqaf Unicode Normalization & Vav/Yod Skeleton Matching](./03-masoretic-maqaf-and-plene-skeleton-matching.md)**  
  Fixes a subtle Unicode range bug where `[\u0591-\u05C7]` deleted Masoretic *maqaf* (`U+05BE`), *paseq* (`U+05C0`), and *sof pasuq* (`U+05C3`) before word-separator normalization—gluing hyphenated Tanach words together (`יָשֶׁת־חֹשֶׁךְ` -> `ישתחשך`) across `23,204` verses. Rebuilt `95,311` FTS5 rows with separator-first spacing and added internal *vav*/*yod* skeleton scoring (`skeleton_vav_yod`), raising `Psalms 18:12` overlap from `0.233` to `0.95` and increasing zero-token exact verifications by `+184` (`395` -> `579`).

- **[04 — Range-Safe SQLite Tanach Indexing & FTS5 Chassidic Hijack Guards](./04-range-safe-tanach-indexing-and-fts-category-guards.md)**  
  Stops Sefaria range fetches (`Genesis 37:4-11`, `Genesis 1:3-11`, `Shabbat 21b:5-6`) from enumerating from `:1` and overwriting canonical `:1` rows (`Genesis 37:1` clobbered by `37:4`) or dropping `a`/`b` colons on Talmud *dapim*. Raises FTS5 rescue `LIMIT` from `20` to `250` (eliminating low-rowid bias toward Chassidic works) and blocks Chassidic works (*Mei HaShiloach*, *Peri Tzadik*) from hijacking Tanach and Chazal citations (`scripts/fetch_tanach_and_refs.py`, `scripts/verify_and_resolve_extractions.py`).

- **[05 — Zero-Token Hebrew Reference Resolver, Non-Classical Blacklist & Canonical Hierarchy](./05-zero-token-hebrew-ref-resolver-and-source-hierarchy.md)**  
  Deterministically formats any English Sefaria locator into complete Rabbinic Hebrew (`Volume II` -> `חלק ב׳`, gematria chapters/verses/*dapim*, en-dash spans) at zero LLM tokens via `scripts/hebrew_ref_resolver.py`, blocks modern/English commentary leaks (`is_non_classical_ref`), enforces `mavo.opening_anchor` book agreement across `96/96` discourses (`sync_opening_anchor`), and maintains canonical reverse-source sorting across `2,605` entries in `data/indexes/sources.json`.

- **[16 — Seven-Strata Parallel Retrieval, Local CPU Dense E5 Embeddings & Two-Tier UI](./16-seven-strata-parallel-retrieval-dense-embeddings-and-two-tier-ui.md)**  
  Expands `local_db/sefaria.sqlite` across `7` Classical/Chassidic/Lomdus strata and all `68` *Shem MiShmuel* volumes (`204,546` Sefaria segments, `117,940` co-citations, `115,555` external passages, `2,722` intra-sefer units, and `28,932` balanced float16 `intfloat/multilingual-e5-small` embeddings at `32.4 pass/s`), runs 6-channel hybrid retrieval with B-tree range seeks and MMR diversity (`scripts/parallel_retriever.py`), passes stateless `blind-mashgiach` verification (`710/710` verdicts, `0/88 = 0.00%` Canary false-accepts), and merges `434` verified Two-Tier parallels (`264` Tier 1 `iyun` + `170` Tier 2 `ayen_od`) across all `9` streams with stream filters, `?parallel=<pid>` drawers, and in-app cross-sefer navigation.

- **[18 — Citation Chains, Verbal Diyuk, Upgraded 7-Strata Matching & Beit Midrash Graph](./18-citation-chains-7-strata-matching-and-beit-midrash-graph.md)**  
  Protects Zohar fetches against *Tikkunei Zohar* fallbacks, adds Aramaic/abbreviation normalization (`citation_zone_matcher.py`), enforces strict `sefaria > otzaria > wikisource_he > dicta_library` precedence, builds multi-hop citation chains preserving unavailable intermediaries (`citation_chain_builder.py`, `extra_anchors`, `cited_via`, `chain_children`) and verbal *diyuk* badges, adds chronogram/occasion support and temporal self-references across all `68` sections (`temporal_selfref_resolver.py`), introduces `external_cocitations` and debiased chunked E5 dense search, and builds the 5-layer Beit Midrash Knowledge Graph (`data/indexes/graph.json`, `schema/graph.schema.json`) with `/topics/meshalim` and `/topics/lineage` UI views.

### 3. Citation Extraction, Vague Attribution & Stateless Blind Verification

- **[06 — Cue-Partitioned Citation Zones & Bigram-Centered Excerpt Retrieval](./06-cue-partitioned-zones-and-bigram-excerpt-centering.md)**  
  Segments paragraphs at explicit commentator cues (`ברש"י`, `וברמב"ם`, `ובמדרש`, `בש"ס`) and handles Piotrkow typos (`ה' מלאכים` -> *Kings and Wars*) so *Bereishit Rabbah* never hijacks an embedded quote inside *Rashi* (`scripts/citation_zone_matcher.py`). Replaces raw LLM character offsets with word-token indexes (`snap_word_span`) and fixes `center_excerpt()`'s exact-slice bigram window scoring so long Rashi and Midrash excerpts (`up to 950 chars`) retain their exact target wording (`scripts/verify_and_resolve_extractions.py`).

- **[07 — Vague-Attribution Grounding Pipeline (`בספרים`, `חכמי האמת`, `האריז"ל`)](./07-vague-attribution-grounding-pipeline.md)**  
  Locates and verifies unspecific collective attributions (`חכמי האמת`, `בכתבי האר"י`, `בספרים`, `המקובלים`, `המפרשים`) missing from Sefaria's link graph—for example grounding `ששלט אדם בליעל על אדם דקדושה` to `Sha'ar HaPesukim, Book of Ecclesiastes 8-9`—via dynamic `/api/search-wrapper` motif queries, dynamic leaf matching across an expanded catalog of Kabbalah, Rishonim/Mefarshim, Machshavah, Maharal, and Chassidus works (`scripts/extract_vague_refs.py --run-dir`, `scripts/fetch_vague_sefaria_candidates.py --run-dir` with 11-column SQLite & duplicate-free `segments_fts`), gated `vague-author`/`vague-blind` `blind-mashgiach` verification, non-destructive `cit-vag-*` merging, `○` badges for print-only books, and shared `vague_sources/texts` ingestion in `build_compact_packets.py`.

- **[08 — Stateless `blind-mashgiach`, Negative Canary Decoys & Verdict Delta Reuse](./08-stateless-blind-mashgiach-canary-and-delta-reuse.md)**  
  Eliminates verification confirmation bias by stripping `shem-author` rationales and *girsa* notes before sending pairs to an isolated read-only `blind-mashgiach` agent audited with `5.7%`–`12%` shuffled negative Canary Decoys (`0/141` = `0.00%` false accepts on citations; `8/8` = `100%` rejected on parallels; `< 3%` hard abort gate). Adds payload-quad/triple verdict snapshotting (`1,680` reused at `0` tokens), wave-throttled `10`-worker execution, and non-greedy multi-message transcript collection.

### 4. Non-Destructive Editorial Layer & Bidirectional Sefer UI

- **[09 — Reversible Punctuation Overlay, Sub-Segment Splits & 4-Mode DOM Projection](./09-diplomatic-reversible-punctuation-and-four-mode-dom.md)**  
  Layers `7,327` modern punctuation/quote edits (`segments[].editorial.punct_edits`) and `955` `sub_segments` splits (`228` long segments) over immutable `source_raw`/`source_nikud` text with a live `פיסוק` / `Punctuation` toggle. Renders `renderAnnotatedMakorHtml()` across `4` `Nikud x Punctuation` modes via a 6-layer atomic boundary sweep (eliminating crossed tags across nested citations, *rashei tevos*, and inline emerald-dotted `.term-gloss` underlines—trimmed from `658` to `477` non-obvious glosses in Note `19`), unified viewport-clamped hover/tap/keyboard `#rt-popover` tooltips (combining overlapping abbreviation + gloss rows and suppressing colliding outer-citation native tooltips), bidirectional `.seg-gloss-chip` highlight sync, `193` `UI_STRINGS` keys, and `124` `EXTERNAL_REF_LABELS_EN` translations (`web/app.js`, verified across `2,540` renders).

- **[11 — Static GitHub Pages Deployment, Vector Sefer Icons & Mobile PWA UI](./11-static-github-pages-deployment-and-mobile-pwa-ui.md)**  
  Isolates and deploys only `web/` plus runtime `data/` files to `shem-mishmuel.slaks.net` via GitHub Actions (`.github/workflows/deploy-pages.yml`) using relative `./` fetches and `12`-way bounded shard loading. Adds embedded-contour `FrankRuehl` `ש״מ` SVG/ICO/PWA icons (`web/favicon.svg`, `web/favicon.ico`, `web/site.webmanifest`, `web/icons/`), dynamic Chrome `theme-color` syncing, `localStorage` preference persistence, a full-height mobile ToC drawer overlay, and viewport-clamped touch popovers for *rashei tevos*.

- **[12 — Navigation API Path Routing, Full Refresh State Persistence & Hyperlink Navigation](./12-navigation-api-path-routing-and-state-urls.md)**  
  Replaces `#maamar_id` fragments with a path-and-query router (`web/router.js`) using the modern Navigation API (`window.navigation`) and `URLPattern` (with History API + RegExp fallback) and converts all navigation buttons/cards into semantic `<a href="...">` hyperlinks with live `syncStaticLinkHrefs()`, acronym `preventDefault()` isolation inside citation links, and class-based LTR CSS rules. Encodes view, discourse, paragraph/sub-paragraph scroll position, open footnote/audit drawer, provenance modal, highlighted *kushya*, study mode, revealed *Kinyan* state, ToC axis, search query, Topics subtab, Sources corpus filter, and focused Theme so page refresh and Back/Forward restore full state, backed by root-absolute assets and `404.html` SPA fallback.

- **[13 — Mobile-Accessible Table of Contents, Expandable Display Sheet & Responsive Sefer UI](./13-mobile-responsive-toc-and-controls-accessibility.md)**  
  Resolves RTL flexbox scroll clipping that hid `#btn-mobile-toc` on phones (`<= 640px`), promotes `#toc-sidebar` to a workspace sibling accessible across all 4 routes (`/` reader, `/topics`, `/sources`, `/themes`) even on cold deep-link loads, keeps the mobile ToC open across axis/search changes, replaces the clipped phone toolbar with `#btn-mobile-controls` + `#toolbar-actions.mobile-open` and a 4-column short-labeled `.main-tabs` grid, converts `#source-drawer` into a phone bottom sheet, enforces `16px` mobile search inputs against iOS zoom, and coordinates `inert` focus trapping, `aria-pressed`, `ResizeObserver` `--topbar-h` sync, and `body.overlay-open` scroll locking.

- **[14 — Multi-Provider External Source Resolution, License Attribution & Unavailable-Source UX](./14-multi-provider-external-sources-and-unavailable-source-ux.md)**  
  Removes synthetic placeholder excerpts and generic Sefaria fallback URLs (`0` remaining), adds multi-provider resolution across enhanced Sefaria rescue, Hebrew Wikisource, unzipped Dicta Library `.zip` archives (`displayName` catalog), and Otzaria (`114,190` Sefaria SQLite segments + `115,555` external passages, promoting `14` citations deterministically under localized sliding-window matching), indexes `226` still-unavailable citations (`115` unique sources) in `data/unresolved_sources.json` with `local_db/external_source_overrides.json` + `scripts/apply_external_source_fixes.py`, resolves per-item & manifest source licenses (`scripts/source_license_resolver.py`, `2,619` sourced items), and renders a dedicated "Source Text Unavailable" drawer and license attribution UI.
- **[15 — Multi-Maamar Chapter Splitting & Option C Single-Pass Marginal Glosses](./15-multi-maamar-splitting-and-option-c-single-pass.md)**  
  Splits bundled Sefaria year/date chapters into standalone individual discourses via `scripts/maamar_splitter.py` (expanding *Vayeshev* and *Chanukah* from `96` raw chapters to `159` standalone shards with `0` consonant mutations across `76,231/76,231` vocalizable tokens, `0` orphans, and chapter sibling links in `data/toc.json`), removes redundant `biur_he` / `elucidation_woven_he` / `b_sents` prose (`0` remaining), and introduces concise unpointed Hebrew marginal glosses (`step_he` on `539/539` body segments + `955/955` split sub-paragraphs) and optional surgical phrase glosses (`glosses_he`, tightened from `658` to `477` non-obvious glosses in Note `19`) rendered in the responsive RTL margin/eyebrow UI with Pure and *Kinyan* mode gating.

- **[19 — Non-Obvious Term Gloss Guardrail & Anti-`rashei_tevos` Mirroring](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md)**  
  Prevents `segments[].glosses_he` from mirroring or bisecting `rashei_tevos` annotations via shared deterministic checks (`scripts/gloss_filter.py`: `partial_rt_overlap`, `pure_rt_mirror`, `explicit_rt_label`, `rt_expansion_echo`, `gershayim_rt_on_edge`, and intra-maamar `duplicate_in_maamar`), fixes `4` contextual *rashei tevos* inaccuracies (`מלכות ב"ד`, `אין ב"ד בא`, `המד"א`, `ר"ב`, `בנפש זו"נ` across `10` spans in `scripts/rashei_tevos_resolver.py`), wires the guardrail into `validate_batch.py`, `verify_stage_outputs.py`, `assemble_and_merge.py`, and `validate_data.py`, tightens authoring prompts/specs (`0` glosses default; replaced `"דאיתא בזוה\"ק"` golden example), and cleans `86/159` shards via `scripts/clean_corpus_glosses.py` (`658` -> `477` non-obvious glosses across `332` segments; `1` legitimate overlapping gematria gloss remaining).

- **[20 — Reading Experience Ergonomics, Active Study Tools, Full-Text Search & Swipeable Bottom Sheets](./20-reading-experience-ergonomics-study-tools-and-bottom-sheets.md)**  
  Adds Focus Mode (`F`), Sepia theme, Makor typeface & density presets, inline *rashei tevos* expansion, Quiet Markup, sticky reading progress & mini-outline, dockable side-by-side "Ayen Bifnim" drawer (`>= 1280px`), hover previews, return-trail breadcrumb, `localStorage` learned/bookmark/note/highlight tracking (`web/study-store.js`) with JSON backup, nikud-insensitive full-text search (`Ctrl/Cmd+K`), keyboard shortcuts (`?`), customizable print sheet, offline PWA Service Worker (`web/sw.js`), and `TinyGesture` swipe-down-to-dismiss mobile bottom sheets (`web/bottom-sheet.js`).

### 5. Token Economics, Pipeline Safeguards & Engineering Workflow

- **[10 — Token Economics, Completeness Gates & Pipeline Hygiene](./10-token-efficiency-completeness-gates-and-pipeline-hygiene.md)**  
  Cuts authoring packet size by `71.0%` (`3.40 MB` -> `0.99 MB`, `~78%` fewer BPE tokens), caps subagent inputs below `read_file`'s `46,080`-byte single-read boundary, filters co-citations with Inverse Anchor Frequency (`log(1 + N / df_anchor)`) * TF-IDF gating, compiles clause weaves at `0` offset tokens, and enforces 6-stage `--run-dir` completeness/retry gates (`verify_stage_outputs.py` incl. `--stage vague-author`, `--stage vague-blind`, and `--require-vague-pass`, plus `validate_data.py`), strict `additionalProperties: false` schema hygiene, separated logic-vs-data Git commits, and Windows PowerShell 5.1 safety.

- **[17 — Orchestration Token Efficiency, Model Tiering, Grouped Two-Stage Blind Verification & Pre-Filtering](./17-orchestration-token-efficiency-tiered-models-and-two-stage-blind.md)**  
  Addresses the 6 telemetry-measured multipliers from [token-efficiency.md](../proposals/token-efficiency.md) (`~16.9M+` uncached input / `~128.9M+` cache reads / `~5.74M` output across `116` agents): adds single-command `scripts/validate_batch.py` + 3-turn golden prompt templates (`references/subagent-prompts.md`) banning repo exploration, eliminates read-only blind triple-output via scoped-write `blind-mashgiach` + `scripts/collect_blind_verdicts.py`, tiers models (`flash` for chapter splits / `delta_gloss` / Stage 1 blind triage vs. `inherit` for full synthesis / parallel authoring / Stage 2 deep blind verification), groups blind batches to `24–30` pairs with tiny-tail merging (`<= 44.8 KB`), adds empirically calibrated stem-IDF + cosine pre-filtering in `scripts/parallel_retriever.py`, and codifies session splitting + zero-polling `10–15` worker waves in `AGENTS.md` Rule 5 and `SKILL.md`.

---

## How to Maintain This Directory

Per Rule 4 of [AGENTS.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/AGENTS.md), this knowledge base must stay current as new fixes, range assemblies, scripts, or UI improvements are developed:

1. **Extend an Existing Topic vs. Create a New Note**:
   - If you refine or extend an existing mechanism (e.g., adding new homograph rules in `nikud_aligner.py`, new reference mappings in `hebrew_ref_resolver.py`, or UI rendering improvements in `web/app.js`), update the relevant numbered file `01`–`18` **and** refresh its summary line in `INDEX.md`.
   - If you introduce a genuinely new subsystem bug fix, algorithm, schema capability, or pipeline safeguard, add the next sequential file `NN-<kebab-case-slug>.md` using the required top layout (`## Summary` first, `## Details` below) and add its summary and link under the matching category in `INDEX.md`.
2. **Enforce Documentation Standards Automatically**:
   - Write clear **English** plain text/Markdown with zero `$...$` or `$$...$$` LaTeX math delimiters (use Hebrew only inside backticks/blockquotes for illustrative corpus examples).
   - Run `python scripts/verify_docs.py` before every commit to confirm all numbered files have `## Summary` before `## Details`, appear in `INDEX.md`, have valid local links, and contain zero LaTeX math delimiters.
3. **Commit Discipline (`AGENTS.md` Rule 2)**:
   - Include `docs/engineering-fixes/` updates in dedicated **code/docs** commits alongside script/UI changes—never mixed with `data/` diffs.
