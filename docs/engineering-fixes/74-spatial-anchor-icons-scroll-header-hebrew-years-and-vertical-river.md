# 74 — Spatial-Anchor Icons, Scroll-Aware Header, Hebrew Parsha/Years, Verification Cleanup & Vertical Cross-Year River

## Summary

Addresses a set of reader, navigation, localization, and Cross-Year River usability fixes and codifies three additional frontend guardrails in `shem-mishmuel-web-dev` and `shem-mishmuel-web-review`:

- **Spatial-anchor icons vs. reading-flow icons**: Because `<html dir="rtl">` persists in English UI mode, fixed-side layout panels stay on the same physical side in both languages (Study Desk on the left, Table of Contents on the right). Redraws `CollapsePanelIcon`, `StudyDeskIcon`, and `TocIcon` natively to match their physical viewport side without `.icon-directional`, preventing English `dir="ltr"` containers from mirroring them backwards, and adds the missing LTR rotation (`rotate(-90deg)`) on collapsed `.toc-collapse-chevron` indicators.
- **Scroll-aware header with year & piece title**: Adds pure hysteresis state machine `computeNextScrollHeaderHidden()` in `web/src/utils/scrollHeader.ts` and hook `useScrollHeader()` in `web/src/hooks/useScrollHeader.ts` to hide `.top-bar` via `transform: translateY(-100%)` on downward scroll and reveal it on upward scroll (or keyboard focus, route/maamar change, or open header popovers). Displays the active discourse's canonical Hebrew year and title in `.topbar-current-piece` (clickable to return to top, hidden below `900px`).
- **Hebrew Parsha / יום טוב names & canonical Hebrew year forms**: Adds `SECTION_LABELS_HE`, updates `sectionTitleUi()` and `formatOccasionLabel()` (plus `OCCASION_BUCKET_LABELS_EN`, `UI_STRINGS.en`, `FACET_LABELS_EN`, and `HISTORICAL_NOTES_EN[5683]`) so Parsha and יום טוב names always display in Hebrew even in English UI mode. Extends `formatHebrewYearDisplay()` and fixes static year literals (`strings.ts`, `crossYearMatrix.ts`, `CrossYearMatrixView.tsx`) so canonical euphemistic forms are enforced: `עת"ר` (5670), `תער"ב` (5672), `עזר"ת` (5677), `עטר"ת` (5679), and `תרח"ץ` (5698).
- **Verification tab cleanup**: Removes redundant `Cited via:` (`cited_via`) chips from `CitationSlip`'s Verification tab while preserving `chain_children` and the header `chainCrumb` / `overlapBar` links.
- **Vertical Cross-Year River beside sources, zero scroll-on-hover & no duplicate headings**: Reorients `CrossYearMatrixView`'s SVG timeline vertically (`5670` top to `5686` bottom) side-by-side next to the vertical stack of source cards (`.river-cards-rail`), forces `direction: ltr` / `dir="ltr"` on the SVG wrapper so `text-anchor` never flips under RTL, separates dedicated era-label header rows (painted after curves with halo strokes), spine/node lane, left year-label lane, and right boundary-tick lane, tightens same-year hit-circle radius so sibling nodes never block hover actionability, removes `scrollIntoView` from `onMouseEnter`, and removes duplicate `<h3>` headings below `CollapsibleTopicSection` toggles in both `CrossYearMatrixView.tsx` and `GraphExplorerPanel.tsx`.

## Details

### Files Updated

- **Icons & Styles**: `web/src/components/common/Icons.tsx`, `web/styles.css`
- **Scroll-Aware Header**: `web/src/utils/scrollHeader.ts` (zero-DOM pure helper), `web/src/hooks/useScrollHeader.ts`, `web/src/components/layout/TopBar.tsx`, `web/src/App.tsx`
- **Hebrew Years & Parsha/Yom Tov Labels**: `web/ui-helpers.js`, `web/src/i18n/strings.ts`, `web/src/lib/crossYearMatrix.ts`
- **Citation Slip & Topics/River Views**: `web/src/components/reader/CitationSlip.tsx`, `web/src/components/views/CrossYearMatrixView.tsx`, `web/src/components/views/GraphExplorerPanel.tsx`
- **Skills & Tests**: `.agents/skills/shem-mishmuel-web-dev/SKILL.md`, `.agents/skills/shem-mishmuel-web-review/SKILL.md`, `tests/js/scroll-header.test.ts`, `tests/js/ui-helpers.test.ts`, `tests/ui/localization-bidi.spec.js`, `tests/ui/phase2-enhancements.spec.js`, `tests/ui/citations-parallels-drawer.spec.js`, `tests/ui/learning-experience-upgrades.spec.js`

### Key Design Decisions

1. **Zero-DOM split for `scrollHeader.ts`**: Placing `computeNextScrollHeaderHidden()` in `web/src/utils/scrollHeader.ts` keeps `tsconfig.json` (zero-DOM Node config) green and lets `tests/js/scroll-header.test.ts` test hysteresis, micro-scroll accumulation, `NaN`/negative clamping, and `suppressHide` directly via `node --test`.
2. **GPU-only header & reading progress bar hide/reveal**: Animating `transform: translateY(-100%)` on `.top-bar` instead of collapsing `height` keeps `getBoundingClientRect().height` stable so `--topbar-h` and sticky sidebars never reflow or jitter during scroll. Pairing `.top-bar.is-scroll-hidden ~ .workspace .reading-progress-bar` with `transform: translateY(calc(-1 * var(--topbar-h, 48px)))` slides `#reading-progress-bar` up to the top viewport edge in lockstep with the header (and back down on reveal) instead of leaving it floating at `var(--topbar-h)`. `prefers-reduced-motion: reduce` disables both slide transitions.
3. **Invariant LTR SVG coordinate lanes**: Setting `dir="ltr"` on `.river-svg-scroll` and `direction: ltr` on `.river-timeline-svg` prevents SVG 1.1/2 RTL `text-anchor` inversion in Hebrew mode. Dedicated vertical band header strips, halo-stroked labels rendered after curves, and separated left/center/right horizontal lanes eliminate clipping and overlap across all years (`5670`–`5686`).
4. **Same-year node spacing & hit radius**: Expanding same-year node spread (`94..156`) with `r=7` transparent hit circles keeps 5-node years individually hoverable and clickable without overlapping actionability targets.
5. **Skill Guardrails**: Both frontend skills now document spatial-anchor vs. text-direction icons, forbid programmatic scrolling on hover, and forbid identical headings directly beneath expansion toggles.
