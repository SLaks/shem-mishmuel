# 77 — Shared Entity Snippet Popup, Global Dynasty Master Popup, `/topics/node` Constellation Graph, and `/topics/expounders` Links & Snippets

## Summary

Unifies source and *maamar* chip popups across the entire React UI onto a single shared `EntitySnippetPopup` component (reused by `CompassNodePopup`, `/topics/node`, `/topics/*`, `/sources`, `GraphExplorerPanel`, `BacklinksFooter`, `CitationDrawerContent`, `BiureiMusagimSection`, and `DynastyMasterPopup`), promotes the dynasty biography card into a global `DynastyMasterPopup` reachable from `/topics/dynasty` and every matching master/author name (`MasterNameButton`), adds inline canonical source snippets to Primary Graph Source and `/topics/expounders` (with direct angle links to `/topics/node`), and replaces the lopsided two-column `/topics/node` layout with a balanced bento header, full-width radial sector constellation graph (`computeConstellationLayout()`), and responsive grids.

## Details

### Shared Entity Snippet Popup & Source Snippet Lookup

- **Pure Lookup Helper**: Added `web/src/lib/sourceSnippetLookup.ts` with `WeakMap`-memoized `buildSourcesLocusMap()`, `lookupSourceLocus()` (exact ref + up to two parent `:N` strip fallbacks), and `lookupSourceSnippet()`. Wired `sourcesIndexQueryOptions()` in `web/src/data/queries.ts` using raw `loadData<SourcesDocument>("data/indexes/sources.json")` sharing `queryKeys.sources` (zero TanStack Query self-deadlocks, loaded lazily on demand).
- **Shared Component & Store**: Created `web/src/state/entityPopupStore.ts` (`useSyncExternalStore`, zero re-renders in `SeferReader` / `SegmentCard`), `web/src/components/common/EntitySnippetPopup.tsx`, `web/src/components/common/chipPopupHandlers.ts` (plain left-click interception preserving Ctrl/Cmd/middle-click native link behavior), and `web/src/components/common/GlobalEntityPopupHost.tsx` mounted once in `App.tsx`.
- **Compass Reuse**: Refactored `web/src/components/reader/CompassNodePopup.tsx` into a thin wrapper delegating to `<EntitySnippetPopup containerEl={containerEl} popupId="compass-node-popup" ... />` so Compass keeps inline absolute positioning while all other callers portal cleanly to `document.body` (`position: fixed`).
- **Expounder Excerpt Fallback**: When an external expounder ref on `/topics/expounders` is not indexed in `sources.json`, `EntitySnippetPopup` lazily loads the linked *maamar* shard via `maamarQueryOptions()` to extract `citations[].expounding_sources[].excerpt_he`.
- **LIFO Escape Stack**: Extended `web/src/reader/popoverStore.ts` with `pushTransientPopupPopHandler`, `unregisterTransientPopupPopHandler`, and `popTransientPopupIfAny()`, wired in `App.tsx` ahead of modals, `CitationSlip`, and Compass. Opening an `EntitySnippetPopup` from `DynastyMasterPopup` (or `DynastyMasterPopup` from `CitationSlip`) stacks cleanly via dynamic `z-index` ordering and pops one level per `Escape`, while `applyRoute` clears stale popups on real navigations.

### Shared Dynasty Master Popup & Strict Alias Resolution

- **Pure Alias Matcher**: Added `web/src/lib/masterLookup.ts` resolving Hebrew/English author, master, and work labels (normalized for nikud, quotes, and observed spelling variants like `ליב`/`לייב` and `מאיזביצא`/`מאיזביצה`) strictly to the 13 canonical `master_id` entries in `data/indexes/era_and_lineage.json`, while explicitly excluding unrelated scholars (`המגיד מדובנא`, `המגיד מקוזניץ`, `רבי צדוק הכהן מלובלין`, `רבי יעקב ליינר`, `מהרש"א`, `רש"י`) and compound multi-master strings.
- **Global Popup & Inline Button**: Created `web/src/components/common/DynastyMasterPopup.tsx` (portaled centered dialog preserving `.dynasty-inspector` styling, clickable key works, sample *maamar* chips opening `EntitySnippetPopup`, pre-1932 oral traditions, and lazy Sefaria Topic bio) and `web/src/components/common/MasterNameButton.tsx` (renders `<button class="master-name-link">` only on matched masters, inert text otherwise).
- **Wired Everywhere**: Refactored `web/src/components/views/DynasticLineageMap.tsx` to open `DynastyMasterPopup` instead of a bottom-pinned panel, and wired `MasterNameButton` into `TopicsView.tsx` (lineage triads), `SeferReader.tsx` (Iyun cards & reader triad), `CitationSlip.tsx` (parallel header, expounders, quoted-in witnesses), `ParallelDrawerContent.tsx`, and `EntitySnippetPopup.tsx`.

### `/topics/node` Bento Layout & Zero-Hairball Constellation Graph

- **Pure Layout Engine**: Added `web/src/lib/constellationLayout.ts` (`computeConstellationLayout()`), grouping up to 12 top-scoring related concepts into typed angular sectors on two concentric rings with proportional Bezier spokes (`strokeWidth` scaled by `log2(sharedCount)`), subtle sector arcs/labels, overflow chip grid, and hover-only dashed peer arcs linking nodes sharing the same `viaLabelHe` bridge discourse (no all-to-all hairballs).
- **Component & Balanced Grid**: Created `web/src/components/views/RelatedConceptsGraph.tsx` (kind-filter pills, Graph/List toggle, live hover bridge readout, responsive mobile fallback grid) and refactored `web/src/components/views/GraphNodeView.tsx` into a full-width balanced bento layout: paired Summary + Primary Graph Source (now displaying inline canonical snippet + clickable chip popup!), full-width Constellation Graph, full-width responsive Classical Sources chip grid, and full-width responsive Connected Discourses card grid — eliminating the large asymmetric blank space.

### `/topics/expounders` Graph Links & Source Snippets

- Updated `TopicsGraphSubtab` (`expounders`) in `web/src/components/views/TopicsView.tsx` to lazily load `sources.json`, show the `base_ref` canonical Hebrew snippet inline on each card, show inline snippets on external expounder pills when present in `sources.json`, link both card headers and individual angles directly to `/topics/node?id=angle:<base_ref>#<angle_id>`, and open `EntitySnippetPopup` on click for base refs, external expounders (with `expounderContext`), and *maamar* occurrence chips.

### Skills & Verification

- Updated `.agents/skills/shem-mishmuel-web-dev/SKILL.md` and `.agents/skills/shem-mishmuel-web-review/SKILL.md` with the shared popup, `MasterNameButton`, LIFO Escape stack, and zero-hairball constellation conventions.
- Added hermetic `node --test` unit tests in `tests/js/entity-popups-and-constellation.test.ts` and updated Playwright E2E specs (`tests/ui/modals-and-views.spec.js`, `tests/ui/phase3-enhancements.spec.js`, `tests/ui/learning-experience-upgrades.spec.js`).
