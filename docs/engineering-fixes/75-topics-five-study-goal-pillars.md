# 75 — Topics & Questions Five Study-Goal Pillars & Tier-2 Child Sub-Tabs

## Summary

Consolidates `/topics` navigation from 9 flat subtabs into 5 study-goal pillars with clean **Tier-2 underline sub-tabs** for disparate children (instead of stacking unrelated views behind collapsible headers), keeps all existing and new deep-link URLs bookmarkable and Back/Forward-safe, and reserves collapsible headers + `Collapse All` strictly for tightly related same-family section pairs (`questions` and `bridges`):

- **Five study-goal pillars (Tier 1 — `.index-subtabs .subtab-btn`)**:
  1. **Ideas & Concepts (`מושגים ויסודות`)** -> `/topics` — Tier-2 sub-tabs: `concepts` (`מושגים ונושאים`), `primers` (`ביאורי מושגים`), `meshalim` (`מפתח המשלים`)
  2. **Questions & Inquiries (`קושיות וחקירות`)** -> `/topics/questions` — Tier-2 sub-tabs: `questions` (`מפתח הקושיות והעיונים` — collapsible pair `kushya-matrix` + `kushya-single`), `motifs` (`קושיות ומקורות שבספרים`)
  3. **Halacha & Bridges (`הלכה וקשרים`)** -> `/topics/bridges` — single cohesive pillar (no Tier-2 bar; collapsible pair `halacha-bridges` + `rare-pairs`)
  4. **Lineage & Expounders (`שלשלת ומפרשים`)** -> `/topics/lineage` — Tier-2 sub-tabs: `lineage` (`שלשלת המסירה`), `dynasty` (`מי ומי בשושלת`), `expounders` (`מפת מפרשים וכיוונים`)
  5. **Explore & Graph (`התפתחות וגרף`)** -> `/topics/river` — Tier-2 sub-tabs: `river` (`נהר השנים`), `graph` (`סייר הגרף והשרשראות`)
- **Full URL routing & strict lazy loading**: Adds `"primers"` and `"dynasty"` to `VALID_TOPIC_SUBTABS` (`web/router.js`, `web/router.d.ts`, `web/src/types/corpus.ts`) so every Tier-2 child tab is an `<a href=...>` link with `aria-current="page"`. Only the active child view mounts, so `biurei_musagim.json`, `era_and_lineage.json`, `kushya_index.json`, `graph_topology.json`, `cross_year_matrix.json`, `ensureGraphForTopics`, and `ensureCollectiveMotifsForTopics` never fetch eagerly from inactive tabs.
- **No useless `Collapse All` or duplicate headings**: `Collapse All` renders solely when `SUBTAB_SECTION_IDS[topicSubtab]` has 2+ same-family sections (`questions` and `bridges`). Single-view sub-tabs (`concepts`, `primers`, `meshalim`, `motifs`, `lineage`, `dynasty`, `expounders`, `river`, `graph`) render directly without collapsible wrappers or duplicate inner `<h3>` titles.

## Details

### Files Updated

- **Routing & Types**: `web/router.js`, `web/router.d.ts`, `web/src/types/corpus.ts`
- **UI & Styles**: `web/src/components/views/TopicsView.tsx`, `web/src/components/views/BiureiMusagimSection.tsx`, `web/src/components/views/DynasticLineageMap.tsx`, `web/src/i18n/strings.ts`, `web/styles.css`
- **E2E Tests**: `tests/ui/modals-and-views.spec.js`, `tests/ui/navigation-routing.spec.js`, `tests/ui/phase2-enhancements.spec.js`, `tests/ui/phase3-enhancements.spec.js`, `tests/ui/learning-experience-upgrades.spec.js`

### Key Design Decisions

1. **Tier-2 sub-tabs for disparate children, collapsibles only for same-family pairs**: Mixing interactive primer browsers, dynastic SVG maps, parable indexes, cross-year rivers, and graph explorers in a single scrollable accordion forced users to hunt through collapsed headers and triggered unnecessary vertical clutter. Giving disparate children clean underline sub-tabs (`.topics-child-tabs .topics-child-tab`) while keeping `kushya-matrix`/`kushya-single` and `halacha-bridges`/`rare-pairs` as collapsible pairs gives every view focused screen real estate and crisp visual hierarchy.
2. **Router parity**: Adding `"primers"` and `"dynasty"` (and syncing missing `"river"` in `web/router.d.ts`) keeps `web/router.js`, `web/router.d.ts`, and `web/src/types/corpus.ts` strictly aligned and gives every child tab native Back/Forward, reload persistence, and shareable URLs.
3. **Zero-overhead lazy mounting**: Switching directly on `topicSubtab` ensures inactive children never mount (and `CollapsibleTopicSection` continues unmounting collapsed bodies `{collapsed ? null : children}` on `questions` and `bridges`), while TanStack Query caches already-fetched JSON shards for instant tab switching.
4. **BiDi/RTL & accessibility**: Both `<nav>` bars carry distinct `aria-label` attributes (`topicsPillarsNavAria` and `topicsChildTabsNavAria`), and `.topics-child-tabs` uses pure centered flexbox + `border-bottom` active underlines that render identically in Hebrew RTL and English LTR.

### Update: Shared Category Filter Bar & Collapsible Sections Across All 11 `/topics` Views

Extends every Tier-2 `/topics` page with a unified top `TopicsCategoryFilterBar` (live item counts, active state, clear trigger, and contextual `Collapse All` / `Expand All`) and collapsible category sections (`CollapsibleTopicSection`) backed by existing deterministic index fields:

- **Shared primitives**: `web/src/components/views/topicsGroupingHelpers.ts` (pure helpers: `useCollapsibleCategories`, `resolveSourceTierBucket` reusing `isLiturgyCitation` + `inferChronologyTier`, `formatSourceTierLabel`, `classifyMashalFamily`) and `web/src/components/views/topicsSectionPrimitives.tsx` (`CollapsibleTopicSection` with optional `count` and `headingTag`, `TopicsCategoryFilterBar`, `ProgressiveBatchList`).
- **Grouping per view**: `concepts` by `facet_id` (6 facets), `primers` by `domain` (5 domains), `meshalim` by 4 imagery families mapped from `motif_key`, `questions` by kind (`recurring` / `discourse_kushya` / `parallel_iyun`) + parsha chips (hiding excluded sections when filtered), `motifs` by `cue_family` (4 families), `bridges` by `halacha_stream` + `rare_pairs` (hiding excluded sections when filtered), `lineage` by primary root `intellectual_stream`, `dynasty` by `court_id` (also honoring top search query), `expounders` by chronology tier (`T1..T7`), `river` by `basis` (`calendar_bridge` / `kushya_target` / `opening_anchor` forwarded in `web/src/lib/crossYearMatrix.ts`), and `graph` (`scite` by intent + liturgy + source tier, `genealogy` by root tier with valid per-tier `role="tree"` landmarks inside an outer `role="region"`, `bridge` by route with deduplicated localized headers).
- **Web review fixes**: Uses defined Two-Ink tokens (`--paper-1`, `--r3`) for `.topics-filter-bar`, eliminates duplicate route headings and hardcoded `"IDF Cost"` in `bridge` mode, fixes WAI-ARIA `role="tree"` nesting in `genealogy` mode, hoists static section ID constants in `TopicsView.tsx`, drops duplicate outer `aria-label` on `TopicsCategoryFilterBar`, aligns card heading levels (`<h4>` inside `h4` sections), and strengthens Playwright E2E assertions in `tests/ui/phase2-enhancements.spec.js` and `tests/ui/learning-experience-upgrades.spec.js`.

### Update: Data Enrichments, Multi-Axis URL-Synced Grouping, Orthogonal Tags & Single-Category Hidden Headers

Upgrades all 11 `/topics` views from single-axis category filters into URL-synced, multi-axis study browsers backed by new deterministic index enrichments:

- **JSON Schema & Pydantic v2 / Index Enrichments**:
  - `schema/topic-index.schema.json` + `scripts/smlib/schemas.py` (`TopicIndexDocument`) + `scripts/smlib/topic_matcher.py` (`classify_avodah_sub_facet`): adds optional `sub_facet_id` on `avodas_hashem_and_nefesh` topics (435 of 651) using precompiled root-preserving tokens (`stem=False`, proclitic stripping, no substring matching, one concept vote per ktiv male/chaser group): `avodah_middot_nefesh` (109), `avodah_general` (97), `avodah_galus_geulah` (93), `avodah_torah_mitzvot` (67), `avodah_emunah_bitachon` (38), `avodah_teshuvah_tikkun` (31).
  - `schema/kushya-index.schema.json` + `scripts/smlib/corpus_commit.py` (`build_kushya_index`): emits optional `court_id` and `intellectual_stream` on `parallel_iyun` entries (504 of 962 questions).
  - `schema/biurei-musagim.schema.json` + `scripts/smlib/schemas.py` (`MusagDifficulty`) + `scripts/smlib/phase3_indexes.py` (`build_biurei_musagim_index`): emits optional `difficulty` (`intro`, `intermediate`, `deep`) across 39 primers (`intro`: 20, `deep`: 17, `intermediate`: 2) with explicit curated override support.
  - `schema/graph.schema.json` + `scripts/build_beit_midrash_graph.py` (`_classify_halacha_work_family`, pure typed `annotate_mashal_nimshal_facets`) + `scripts/rebuild_matching_indexes.py`: emits `halacha_work_family` across 90 Halacha-bridge items (`talmud_mishnah`: 22, `other_halacha`: 19, `tanach_midrash`: 14, `rishonim_commentary`: 11, `rambam`: 11, `halacha_codes`: 8, `avnei_nezer`: 5; Bavli tractates checked via `BAVLI_TRACTATES_HE` before Rishonim prefixes so `Rosh Hashanah` never matches `rosh`, excluding `איטור`/`עיטור` from `halacha_codes`) and `nimshal_facet_id` across 9 mashal clusters (`avodas_hashem_and_nefesh`: 8, `metaphysics_and_briah`: 1) from typed `TopicIndexDocument`.
- **Frontend Usability & URL State**:
  - `web/src/components/views/topicsUrlState.ts` (`useTopicsViewParams` with `useSyncExternalStore`, `history.replaceState`, and atomic `setGroupAndCat`): persists `group`, `cat`, `sort`, and `density` across navigation and reload.
  - `web/src/components/views/topicsGroupingHelpers.ts` (DOM-free shared helpers incl. `shouldHideSingleMatchedHeader`, `inferEraBandId`, `extractBookPrefix`, `extractHebrewInitial`, frequency/rarity bucketing, `sortItemsByMode`) and `web/src/components/views/topicsSectionPrimitives.tsx` (sticky `Group by` segmented toggle, `Sort` select, `Detailed`/`Compact` density toggle, `CSS.escape`-safe `Jump to Category` chip rail, and `hideHeader` support on `CollapsibleTopicSection`).
  - `web/src/i18n/strings.ts`: adds bilingual HE/EN labels for all grouping axes, buckets, sub-facets, difficulties, Halacha work families, `ERA_LABELS_HE`, and `FACET_LABELS_HE` so Hebrew mode never leaks raw snake_case slugs.
- **Zero Duplicate Header/Tag Pairs & Single-Category Hidden Header**:
  - Across all 11 `/topics` views, card tags omit any attribute that matches the active section header axis (showing an orthogonal secondary axis instead, e.g., `sub_facet_id` or `nimshal_facet_id` when grouped by another axis).
  - `shouldHideSingleMatchedHeader` hides the collapsible section header (`hideHeader` + `.is-header-hidden`) whenever a view is filtered to a single category whose header matches the active filter and only one section is rendered.
- **Regression Coverage**:
  - `tests/python/test_topics_grouping_enrichments.py` (offline unit tests for `classify_avodah_sub_facet`, `_classify_halacha_work_family`, `annotate_mashal_nimshal_facets`, `difficulty` inference, and `kushya_index` court/stream fields).
  - `tests/js/topics-grouping.test.ts` (hermetic `node --test` coverage for pure grouping helpers).
  - `tests/ui/phase2-enhancements.spec.js` (asserts `?cat=`, hidden single-category header toggle, zero duplicate facet tag, `?group=frequency` & `?density=compact` reload persistence, `.index-card.is-compact`, and zero raw snake_case slugs in Hebrew mode on `group=nimshal` and `group=era`).
