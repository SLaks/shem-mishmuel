# Shem MiShmuel (*שם משמואל*) — Interactive Elucidated Sefer & Verified Dataset

An interactive Hebrew web edition and blind-verified structured JSON dataset of **Shem MiShmuel** (R' Shmuel Bornsztain of Sochatchov, 1910–1926 / תר״ע–תרפ״ו), currently covering **331 discourses** across **6 sections** (*Vayeshev*, *Chanukah*, *Miketz*, *Vayigash*, *Vayechi*, and *Va'etchanan*) split into individual discourses across years `עת״ר`–`תרפ״ו` (`5670–5686`).

Inspired by the [Gallop Systems study (*Can an AI Reverse-Engineer a Sefer?*)](https://gallopsystems.com/articles/can-ai-reverse-engineer-a-sefer), this project pairs an authentic elucidated *sefer* presentation (featuring non-destructive modern punctuation and concise per-paragraph marginal glosses) with a 7-strata local Sefaria + Open-Library search engine (`SQLite FTS5 + Co-Citation Graph + Local CPU Dense E5 Embeddings`) and a stateless **Context-Free Verification Agent** (`blind-mashgiach`).

---

## Quick Start

### 1. Launch & Test the Web Application

Install frontend dependencies once and start the Vite development server:

```powershell
npm install
npm run dev
```

Then open **http://localhost:5173** in your browser. To build and preview the production static bundle locally, run `npm run build` followed by `npm run preview`.

To run the framework-agnostic Playwright live-UI test suite (`68` strict TypeScript tests in `tests/ui/*.spec.ts` driving the live Vite app via accessible roles, labels, visible text, URLs, and touch swipes):

```powershell
npx playwright install chromium   # one-time browser install
npm test                          # headless Chromium suite (or npm run test:ui / npm run test:headed)
```

All browser modules (`web/`), the offline Service Worker (`web/sw/sw.ts`), design prototypes (`web/demos/`), unit/contract tests (`tests/js/`), Playwright E2E specs (`tests/ui/`), and root tool configs (`vite.config.ts`, `eslint.config.ts`, `playwright.config.ts`) are 100% strict TypeScript with **zero JavaScript files** anywhere in the repository, executed directly under Node's native type stripping (Node `>= 22.18`; `.node-version` pins `24`). Enforce the Zero-JS policy, type-check all 4 `tsconfig*.json` projects, lint (ESLint + `typescript-eslint` `strictTypeChecked`), and run the unit tests with:

```powershell
npm run check                     # = npm run check:no-js && npm run typecheck && npm run lint && npm run test:unit
```

### 2. Validate Schemas & Domain Invariants

```powershell
python scripts/validate_data.py
```

Validates all 18 Draft 2020-12 JSON Schemas (including `schema/unresolved-sources.schema.json`), strict *nikud* consonant invariance across all 1,443 segments (`strip_nikud(source_nikud) == strip_nikud(source_raw)`), exact character offsets for all 5,737 *rashei tevos* and 2,796 citation anchors, non-empty per-item source licenses (`source_license`, `source_license_url`, `source_version_title`), canonical ordering of `sources.json` (2,619 reverse entries), 1:1 consistency with `data/unresolved_sources.json` (226 unavailable citations across 115 unique sources, zero placeholder strings), and cross-file referential integrity across all 3,820 verification audit records. Also run `python scripts/verify_docs.py` whenever editing documentation or engineering fix notes.

### 3. Static Deployment (GitHub Pages)

The interactive web edition is a pure static Vite application with **no runtime backend**. On every push to `dev` (and manual dispatch, with all CI checks also running on pull requests), [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs unified Python quality/tests, Zero-JS + strict TypeScript checks, sharded Playwright E2E tests, and `npm run build` (`vite build`), bundling `web/` modules/styles and all `data/` JSON shards (via lazy `import()`) into content-hashed chunks alongside `public/` static assets (`CNAME` for `shem-mishmuel.slaks.net`, `.nojekyll`, icons, fonts, manifest), compiled `/sw.js` (`web/sw/sw.ts`), and the `404.html` SPA fallback, then deploys `dist/` via a separate `deploy` job on GitHub Pages.

The static web app uses root-absolute `/` asset paths, pairs a `web/router.ts` client router powered by the native Navigation API (`window.navigation`) and `URLPattern` (with History API fallback) with a GitHub Pages `404.html` SPA fallback so path-based deep links (`/maamar/...`, `/topics/...`, `/sources/...`, `/themes/...`) and full reading/drawer/filter state survive page refreshes, includes vector SVG/ICO favicons and PWA icons (`public/favicon.svg`, `public/favicon.ico`, `public/site.webmanifest`, `public/icons/`), adapts the browser `theme-color` dynamically between warm parchment (`#f6f1e7`) and dark mode (`#1b1916`), persists display preferences in `localStorage`, and provides mobile-friendly navigation and tap popovers for *rashei tevos*.

---

## Current Corpus Metrics (6 Sections Assembled)

| Metric | Count | Notes |
| :--- | ---: | :--- |
| **Sections Assembled** | `6` | *Vayeshev*, *Chanukah*, *Miketz*, *Vayigash*, *Vayechi*, and *Va'etchanan* |
| **Total Discourses (*Maamarim*)** | `331` | Years `עת״ר`–`תרפ״ו` (`5670–5686`), split per individual discourse |
| **Vocalized & Glossed Segments** | `1,443` | Strict consonant-locked `source_nikud`, per-paragraph `step_he`, surgical `glosses_he` (`0` `biur_he`) |
| **Local Multi-Provider & E5 Index** | `1,160,673+` | Sefaria SQLite + Wikisource / Dicta / Otzaria / JewishBooks passages + 68-volume SM units + E5 embeddings |
| **Grounded & Audited Citations** | `5,257` | `2,334` deterministic exact + `2,474` blind-verified + `449` unavailable (`data/unresolved_sources.json`) |
| **Verified Chassidic & Maharal Parallels** | `952` | Two-Tier across 10 streams (`558` Tier 1 *Iyunim* + `394` Tier 2 *Ayen Od*) |
| **Reversible Punctuation & Splits** | `7,327` / `955` | `7,327` modern `punct_edits` across `539` body segments; `955` lockstep `sub_segments` (`955` `step_he`) across `228` segments |
| **Indexed Hebrew Topics & Concepts** | `727` | Canonical concept clusters across 6 facets + Questions & Halacha Bridges |
| **Intra-Sefer Thematic Pathways** | `24` | Multi-year thematic constellations spanning all 6 assembled sections |

---

## Key Features

- **Multi-Axis Table of Contents (`data/toc.json`)**: Browse and filter by **Parsha / Moed**, **Hebrew Year (`תרע"א`–`תרפ"ה`)** with historical context, **Special Occasions & Arba Parshiyos** (*Shabbos Chanukah*, *Rosh Chodesh Tevet*, *Zot Chanukah*, *Erev/Motzaei Shabbos*, *Brit Milah*, *Nights 1–8*, and *Arba Parshiyos*), or **Synthesized Maamar Headers** across individually split discourses with sibling navigation.
- **Lockstep 5-Part Sefer Anatomy (`data/maamarim/{section}/{maamar_id}.json`)**:
  1. Synthesized unpointed Hebrew title, discourse metadata, and split-sibling switcher.
  2. *Mavo* route-map with interactive *Kushya → Tirutz* jump cards, *Core Yesod*, *Halacha-to-Chassidus* bridge (*Avnei Nezer* / *Sefat Emet* / *Maharal* lomdus), and *Avodah* takeaway.
  3. Vocalized Piotrków source text (`source_nikud`) with hover *rashei tevos* expansion (`5,737` acronyms), full-phrase citation underlines with bidirectional footnote sync, non-destructive `פיסוק` / `Punctuation` toggle activating modern punctuation and lockstep `sub_segments`, concise unpointed marginal paragraph glosses (`step_he`: `539` body + `955` split sub-paragraphs), and surgical inline phrase gloss strips (`glosses_he`: `658` entries, zero `biur_he` paraphrase prose).
  4. Two-column *He'arot u'Marei Mekomos* with deep Sefaria / external provider links, textual *girsa* notes, source license & edition attribution bars, Tier 2 inline *Ayen Od* pills (`?parallel=<pid>`), and a dedicated "Source Text Unavailable" drawer displaying highlighted discourse context, captured attribution/catalog details, checked repositories, unverified partial leads, and direct search links (`data/unresolved_sources.json`, manually fixable via `local_db/external_source_overrides.json` + `scripts/apply_external_source_fixes.py`).
  5. Boxed Two-Tier *Iyunim veHashva'ot* (`264` Tier 1 cards + `170` Tier 2 pills = `434` verified parallels) with conceptual stream filters spanning *Kotzk / Gur / Peshischa*, *Izhbitz / Radzin / Lublin*, *Sochatchov / Avnei Nezer*, *Maharal*, *Classic Chassidus*, *Lomdus & Halacha*, *Kabbalah & Rishonim*, *Parshanut & Aggadah*, and *Intra-Sefer Shem MiShmuel* cross-links with source edition and license attribution (`4,538` total audit records).
- **Active *Kinyan* Study Mode**: Toggle between glossed reading (`מבואר`), pure vocalized source (`לשון הקודש בלבד`, hiding marginal/phrase glosses), and *Kinyan* mode (`מצב קנין`), which veils the *Mavo*, marginal/phrase glosses, and *Iyunim* synthesis behind reflection prompts to preserve independent *ameilus*.
- **Bilingual UI Labels (`עב | EN`)**: Switch all UI chrome, navigation tabs, study controls, ToC groupings, role/stream badges, external source labels, filter pills, drawers, and modals between Hebrew and English (persisted in `localStorage`, shortcut `L`) while keeping the *sefer* text in authentic Rabbinic Hebrew.
- **Multi-Index & Beit Midrash Knowledge Graph**:
  - **Topics, Questions Matrix, Halacha Bridges, Meshalim & Lineage Triads** (`data/indexes/topics.json`, `data/indexes/graph.json`) with `/topics/questions`, `/topics/bridges`, `/topics/meshalim`, and `/topics/lineage`
  - **Canonical Reverse Source Index** (`data/indexes/sources.json`)
  - **Intra-Sefer Thematic Pathways** (`data/themes.json`)
  - **Multi-Hop Citation Chains & Verbal Diyuk Badges**: Preserves parent-child citation links (including unavailable `○` intermediaries via `cited_via` and `chain_children`), consolidates repeated segment anchors cleanly, and highlights verbal wording distinctions (`diyuk_check`).

---

## Documentation

- Categorized engineering fixes, root causes & safeguards knowledge base: [docs/engineering-fixes/INDEX.md](docs/engineering-fixes/INDEX.md)
- Architecture, schemas, token-efficiency design, and blind verification protocol: [docs/DESIGN.md](docs/DESIGN.md)
- Initial compliance audit, token optimization benchmarks & completeness gates: [docs/PIPELINE_REVIEW.md](docs/PIPELINE_REVIEW.md)
- Workspace engineering & documentation rules: [AGENTS.md](AGENTS.md)
- Subagent authoring packet specification: [local_db/AUTHOR_SPEC.md](local_db/AUTHOR_SPEC.md)
