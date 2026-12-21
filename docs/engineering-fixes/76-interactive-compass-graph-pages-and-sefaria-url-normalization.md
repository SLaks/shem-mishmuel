# 76 — Interactive Compass Ego-Graph, Graph-Backed Topic Pages, Directional Transitions & Sefaria URL Normalization

## Summary

Upgrades the in-reader 4-quadrant **Compass Ego-Graph** (`CompassEgoGraph.tsx`) so **every node is clickable** with quadrant-appropriate destinations, replaces stub hub lines with **full-grid cubic Bezier SVG connectors** and hover/focus highlighting, keeps the compass in view with **directional transition animations** when stepping between discourses, introduces a dedicated graph-backed **`/topics/node`** detail page for bottom-quadrant topics/*kushyos*/*meshalim*/*halacha* bridges/*motifs*/interpretive angles, and fixes broken Sefaria links caused by `%3A` encoding, `External:` pseudo-prefixes, and raw colon paths in shards/indexes.

## Details

### 1. Sefaria URL Normalization (`web/src/utils/format.ts`, `scripts/enrich_phase2_apparatus.py`, data shards)
- **Root causes found**:
  - `web/src/reader/engineAdapters.ts` previously built Compass links via `encodeURIComponent(nb.sefariaRef.replace(/ /g, "_"))`, encoding `:` as `%3A`, `,` as `%2C`, and generating bogus `https://www.sefaria.org/External%3A...` links for `192` non-Sefaria print refs (`External:`, `Dicta:`, `Otzaria:`, `Wikisource:`).
  - `scripts/enrich_phase2_apparatus.py` constructed `sefaria_url` without `.replace(':', '.')`, producing `13` colon-bearing URLs across `12` `data/maamarim/` shards plus `data/indexes/sources.json` and `3` category source shards.
- **Fix**:
  - Added `normalizeExternalUrl()` and `toSefariaUrl()` in `web/src/utils/format.ts`, dynamically checking `EXTERNAL_REF_PREFIXES` (case-insensitive), rejecting generic `/texts` fallback URLs, replacing spaces/`%20` with `_` and `:`/`%3A` with `.`, and preserving canonical Sefaria punctuation (`,`, `;`, `'`, `-`, `(`, `)`).
  - Updated `SegmentCard.tsx`, `CitationSlip.tsx`, `SeferReader.tsx`, and `engineAdapters.ts` to use the shared helpers.
  - Updated `scripts/enrich_phase2_apparatus.py` to call `smlib.sefaria_client.sefaria_web_url()`, and normalized the `13` existing colon-bearing URLs across `data/` (committed in a separate **data** commit).

### 2. Dedicated Graph-Backed Topic / Node Detail Page (`/topics/node`)
- Added `"node"` to `VALID_TOPIC_SUBTABS` in `web/router.js` (`router.d.ts`, `corpus.ts`), routing `/topics/node?id=<encoded>&from=<maamarId>` cleanly without `%2F` or `#` path-decoding pitfalls.
- Added pure, zero-DOM `web/src/lib/graphNodeDetail.ts` (`buildGraphNodeDetail`, `findSharedGraphBridgesBetweenMaamarim`, `getPopupGraphContext`, `isTopicPageNodeId`) resolving `Topic`, `Kushya`, `Mashal`, `HalachaBridge` (including `halacha:<maamarId>` synthesis from `mavo.core_yesod.halacha_to_chassidus_bridge`), `Motif`, and `InterpretiveAngle` metadata alongside 1–2 hop graph-connected discourses, related concepts, and classical sources.
- Added `web/src/components/views/GraphNodeView.tsx` wired into `TopicsView.tsx`, with back-to-originating-discourse navigation, explicit not-found handling, `sectionTitleUi` formatting (no raw slugs), and `collectiveMotifsQueryOptions` in `web/src/data/queries.ts`.

### 3. Clickable Compass, Citation-Like Popup, Bezier Curves & Animated Navigation
- **Zero inert nodes**: Bottom-quadrant concept/kushya/mashal/halacha/motif/angle chips render as `<a role="treeitem">` linking to `/topics/node`; top, right, and left chips render as `<button type="button" role="treeitem">` opening `CompassNodePopup.tsx`; the center card is a clickable button jumping to `.maamar-title-banner`.
- **Per-quadrant deduplication**: `buildCompassQuadrants()` deduplicates chips per quadrant by normalized Hebrew label (or target `maamar_id`), preferring verified/URL-backed/fragment-backed entries.
- **`CompassNodePopup.tsx`**: Anchored citation-like dialog (two-ink tokens, `ResizeObserver` + window `resize` repositioning, `Escape` closing popup before the compass with focus restoration, outside-click dismissal). Displays matched citation/parallel/self-ref fragments, lazy-loaded target `Maamar` fragments via `maamarQueryOptions`, shared graph bridges between discourses, interpretive angles, verified Sefaria/external actions (falling back to Sources index search for unavailable/non-Sefaria print works), full footnote links, and **"Center in Compass"**.
- **Keep compass in view & animate**: `App.tsx` tracks `compassTransitionSeq`, `compassTransitionDir`, and `compassHistory` via `navigateViaCompass` / `stepCompassBack`. Route transitions with `info.source === "compass"` keep `isCompassOpen = true`, scroll `#compass-ego-graph` cleanly below the sticky topbar (`scroll-margin-top`), replay directional slide/settle `@keyframes` (disabled under `prefers-reduced-motion: reduce`), restore focus to the center card, and render a **Back** button inside the compass header.
- **Improved connection lines**: Replaced the tiny center-hub stubs with a full-grid overlay `<svg class="compass-edges-svg">` driven by `ResizeObserver`, drawing quadrant-tinted cubic Bezier curves with arrowheads and anchor dots—routing top/bottom stacked chips around the outer left/right edges so curves stay visible—and dimming sibling edges on hover/focus.

### 4. Verification & Review
- Added `tests/js/graph-node-detail.test.ts`, expanded `tests/js/router.test.ts`, and strengthened `tests/ui/learning-experience-upgrades.spec.js` (checking zero inert treeitems, SVG path count === node count, valid Sefaria hrefs, Escape ordering, resolved Maamar popup fragment, viewport-retained compass centering + Back button, and `/topics/node` page resolution).
- Passed a fresh read-only `shem-mishmuel-web-review` audit with all 3 HIGH, 5 MEDIUM, and 3 LOW findings addressed (callback-ref container state, `sectionTitleUi` fallback fix, popup `ResizeObserver`, missing `compassPopupEdgeLabel` entries, dynamic `EXTERNAL_REF_PREFIXES`, unavailable fallback CTA, `/topics/node` empty/not-found state, `matchMedia`, and keyboard focus restoration).
- Verified: `npm run check` (`tsc`, `eslint --max-warnings=0`, `246/246` unit tests), `npm run build`, and Playwright `4-Quadrant Compass Ego-Graph` spec (`ok`, `9.5s`).
