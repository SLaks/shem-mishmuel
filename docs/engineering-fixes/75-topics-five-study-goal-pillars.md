# 75 — Topics & Questions Five Study-Goal Pillars & Strict Lazy Collapsible Sections

## Summary

Consolidates the `/topics` navigation from 9 flat subtabs into 5 study-goal pillars while keeping all 9 deep-link URLs backwards-compatible, wraps every section (including loading and empty states) in `CollapsibleTopicSection` with zero duplicate inner headings, and eliminates eager shard fetches from collapsed sections:

- **Five study-goal pillars**:
  1. **Ideas & Concepts (`מושגים ויסודות`)** -> `/topics` (`concepts`, `meshalim`): `biurei-musagim`, `concepts`, `meshalim`
  2. **Questions & Inquiries (`קושיות וחקירות`)** -> `/topics/questions` (`questions`, `motifs`): `kushya-matrix`, `kushya-single`, `motifs`
  3. **Halacha & Bridges (`הלכה וקשרים`)** -> `/topics/bridges` (`bridges`): `halacha-bridges`, `rare-pairs`
  4. **Lineage & Expounders (`שלשלת ומפרשים`)** -> `/topics/lineage` (`lineage`, `expounders`): `dynasty-map`, `lineage`, `expounders`
  5. **Explore & Graph (`התפתחות וגרף`)** -> `/topics/river` (`river`, `graph`): `river`, `graph-explorer`
- **Backwards-compatible deep links**: `SUBTAB_TO_PILLAR` maps all 9 `TopicSubtab` values to their parent pillar (highlighting it with `aria-current="page"`), and `defaultCollapsedForSubtab()` expands only the targeted section(s) on arrival (reset via state-during-render on `prevSubtab !== topicSubtab`).
- **True lazy mounting & gated queries**: `CollapsibleTopicSection` renders children only when `!collapsed`, preventing mounted child components (`BiureiMusagimSection`, `DynasticLineageMap`) from fetching `biurei_musagim.json` or `era_and_lineage.json` while collapsed. `TopicsQuestionsTab` gates `kushya_index.json` via `enabled: hasKushyaShard && isKushyaOpen`, and `TopicsView` gates `graph_topology.json`, `cross_year_matrix.json`, `ensureGraphForTopics`, and `ensureCollectiveMotifsForTopics` on section open states.
- **No bare loading/empty leaks or duplicate headings**: Removes duplicate inner `<h3 className="dynasty-title">` elements from `BiureiMusagimSection.tsx` and `DynasticLineageMap.tsx`, and wraps every loading and empty state inside `CollapsibleTopicSection` so `Collapse All` covers every section and collapsed sections never leak duplicate empty-state messages during search.

## Details

### Files Updated

- **UI & Strings**: `web/src/components/views/TopicsView.tsx`, `web/src/components/views/BiureiMusagimSection.tsx`, `web/src/components/views/DynasticLineageMap.tsx`, `web/src/i18n/strings.ts`
- **E2E Tests**: `tests/ui/modals-and-views.spec.js`, `tests/ui/navigation-routing.spec.js`, `tests/ui/phase2-enhancements.spec.js`, `tests/ui/learning-experience-upgrades.spec.js`

### Key Design Decisions

1. **Zero-router-churn grouping**: `web/router.js`, `web/router.d.ts`, `web/src/types/corpus.ts`, and `tests/js/router.test.ts` retain all 9 `TopicSubtab` IDs untouched so bookmarks, shared URLs, and internal cross-links continue to route directly to the intended section.
2. **Unmounting collapsed bodies (`{collapsed ? null : children}`)**: Because TanStack Query caches fetched JSON shards across unmount/remount, unmounting collapsed section bodies guarantees zero wasted network fetches on deep links (`/topics/meshalim`, `/topics/expounders`, `/topics/motifs`) while making subsequent re-expansion instantaneous.
3. **Strict single-visible empty states**: On multi-section pillars (`concepts`/`meshalim`, `questions`/`motifs`, `halacha-bridges`/`rare-pairs`), wrapping loading and empty states inside `CollapsibleTopicSection` prevents collapsed sections from leaking bare `"לא נמצאו..."` text outside their toggle header and keeps `Collapse All` / `Expand All` interactive even while shards load or return zero matches.
4. **Prop-based vertical rhythm**: Replaced `<div style={{ marginTop: "1.4rem" }}>` wrappers around secondary `TopicsGraphSubtab` and `TopicsMotifsTab` mounts with an optional `marginTop` prop forwarded directly to `CollapsibleTopicSection`.
