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
