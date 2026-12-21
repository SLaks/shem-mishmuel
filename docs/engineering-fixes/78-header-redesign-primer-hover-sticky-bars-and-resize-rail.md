# 78 — Editorial Crest Header, Consistent Nav Layout, Full-Card Primer Hover, Scroll-Away Sticky Bars & Citation Slip Resize Rail

## Summary

Addresses four UI layout and polish issues plus a GitHub repository link, a readable emerald-tinted verification pill, and updated sticky-header guardrails across both frontend skills:

- **Consistent editorial crest header & GitHub link**: Refactors `.top-bar-inner` onto a 3-column grid (`auto minmax(0, 1fr) auto`) and moves the Reader-only `.topbar-current-piece` pill into a slim `.topbar-piece-bar` sub-band beneath Row 1 so `.main-tabs` stay at identical coordinates across Reader, Topics, Sources, and Themes in both Hebrew and English. Replaces the plain text emblem with the calligraphic `BrandLogo` SVG crest (reusing `public/favicon.svg` artwork with React `useId()`), restores the `.brand-sub` subtitle (`brandSubShort`) for clear typographical hierarchy, adds a subtle navy-to-gold-to-rubric top binding stripe (`.top-bar::before` mirrored with `:dir(rtl)`), enforces uniform `36px` non-wrapping toolbar controls (removing the conflicting `btn-label-inline` class from `#btn-open-mistakes`), adds a `safeHttpUrl()`-validated GitHub link (`#btn-github-link`), and renders a readable thousands-separated verification pill (`4,931 verified` / `4,931 מאומתים` on standard desktops; full count and discourse summary at `>= 1620px` and in the mobile sheet).
- **Full-card hover fill on `/topics/primers`**: Makes `.musag-card` a flex column and applies `flex: 1 1 auto` to `.musag-card-toggle[aria-expanded="false"]` so collapsed cards stretched by taller grid siblings highlight edge-to-edge on hover.
- **Sticky headers scrolling away with `.top-bar`**: Removes sticky positioning from `.topics-filter-bar` (normal document flow so tall/mid-page filter bars never jump over hero headings or consume scroll-up height) and pairs `.graph-trail-bar` with `.top-bar.is-scroll-hidden ~ .workspace .graph-trail-bar` (`translateY(calc(-1 * (var(--topbar-h, 68px) + 4px + 100%)))`, `pointer-events: none`, `0.22s var(--ease-out)` transition, and `prefers-reduced-motion: reduce`). Codifies this rule in `shem-mishmuel-web-dev` and adds a blocking check in `shem-mishmuel-web-review`.
- **Non-overlapping Citation Slip resize rail**: Moves `.resizeEdgeBottom` and `.resizeHandle` into a dedicated `14px` flex `.resizeRail` inside `.slipInner` strictly beneath `.scrollArea`, `.tabBar`, and `.navFooter` so the resize handle never overlaps citation card buttons, and updates `tickTone` to match `var(--paper-2)` when flipped above the anchor.

## Details

### Files Updated

- **Header, Logo & Strings**: `web/src/components/common/Icons.tsx` (`BrandLogo`, `GitHubIcon`), `web/src/components/layout/TopBar.tsx`, `web/src/i18n/strings.ts` (`brandSubShort`, `githubLinkTitle`, `trustCompact`, thousands-separated `trustSummary`), `web/styles.css`
- **Primers & Sticky Headers**: `web/src/components/views/topicsSectionPrimitives.tsx`, `web/styles.css`
- **Citation Slip Resize Rail**: `web/src/components/reader/CitationSlip.tsx`, `web/src/components/reader/CitationSlip.module.css`
- **Skills**: `.agents/skills/shem-mishmuel-web-dev/SKILL.md`, `.agents/skills/shem-mishmuel-web-review/SKILL.md`
- **Playwright E2E Tests**: `tests/ui/localization-bidi.spec.js`, `tests/ui/phase2-enhancements.spec.js`, `tests/ui/phase3-enhancements.spec.js`, `tests/ui/citations-parallels-drawer.spec.js`

### Key Design Decisions

1. **Zero-overlap responsive grid**: Using `grid-template-columns: auto minmax(0, 1fr) auto` with `flex-shrink: 1; min-width: 0;` on `.brand-group`, short tab labels below `1180px`, and uniform `36px` `white-space: nowrap` toolbar controls prevents `.toolbar-actions` or `.brand-group` from crowding `.main-tabs` at `1024px`–`1280px` while keeping Row 1 structurally identical across all four routes.
2. **Readable verification pill**: Replacing bare numbers (`286 · 4931`) with thousands-separated `4,931 verified` / `4,931 מאומתים` inside a soft `--seal` tinted pill (`color: var(--ink-1)`) communicates meaning at a glance while fitting comfortably alongside all action icons on desktop.
3. **Normal flow vs. lockstep slide-away**: Mid-page bars like `.topics-filter-bar` sit below hero/subtab chrome, so hiding them via `transform` triggered at `scrollY > 80` would jump them over the hero; switching them to normal document flow eliminates both jumping and scroll-up bloat. Top-of-workspace `.graph-trail-bar` is already stuck before `scrollY = 80`, so pairing it with `.top-bar.is-scroll-hidden` glides both off-screen together.
4. **Dedicated resize rail**: Placing resize controls in a flex sibling below all buttons guarantees `0px` bounding-box overlap regardless of card variant, button count, wrapping, or RTL/LTR direction.
