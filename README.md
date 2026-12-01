# Shem MiShmuel (*שם משמואל*) — Interactive Elucidated Sefer & Verified Dataset

An interactive Hebrew web edition and blind-verified structured JSON dataset of **Shem MiShmuel** (R' Shmuel Bornsztain of Sochatchov, 1910–1926 / תר״ע–תרפ״ו), currently covering all **96 discourses** of **Parshas Vayeshev** (15 discourses) and **Chanukah** (81 discourses).

Inspired by the [Gallop Systems study (*Can an AI Reverse-Engineer a Sefer?*)](https://gallopsystems.com/articles/can-ai-reverse-engineer-a-sefer), this project pairs an authentic five-part elucidated *sefer* presentation with a local hybrid Sefaria search engine (`SQLite FTS5 + Co-Citation Graph + TF-IDF`) and a stateless **Context-Free Verification Agent** (`blind-mashgiach`).

---

## Quick Start

### 1. Launch the Web Application

Requires **Python 3.10+** (no Node.js or external Python packages needed):

```powershell
python scripts/serve.py 8765
```

Then open **http://localhost:8765** in your browser.

### 2. Validate Schemas & Domain Invariants

```powershell
python scripts/validate_data.py
```

Validates all 8 Draft 2020-12 JSON Schemas (including `schema/unresolved-sources.schema.json`), strict *nikud* consonant invariance across all 635 segments (`strip_nikud(source_nikud) == strip_nikud(source_raw)`), exact character offsets for all 5,737 *rashei tevos* and 2,796 citation anchors, non-empty per-item source licenses (`source_license`, `source_license_url`, `source_version_title`), canonical ordering of `sources.json` (2,619 reverse entries), 1:1 consistency with `data/unresolved_sources.json` (226 unavailable citations across 115 unique sources, zero placeholder strings), and cross-file referential integrity across all 3,820 verification audit records. Also run `python scripts/verify_docs.py` whenever editing documentation or engineering fix notes.

### 3. Static Deployment (GitHub Pages)

The interactive web edition requires **no runtime Python backend**: `scripts/serve.py` only serves static files locally. On every push to `main` (and manual dispatch), [`.github/workflows/deploy-pages.yml`](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.github/workflows/deploy-pages.yml) runs `python3 scripts/validate_data.py`, stages only `web/` and runtime `data/` JSON files (`manifest.json`, `toc.json`, `themes.json`, `unresolved_sources.json`, `indexes/`, `audits/`, and `maamarim/`) alongside `CNAME` (`shem-mishmuel.slaks.net`) and `.nojekyll`, and publishes the clean bundle via GitHub Pages.

The static web app uses root-absolute `/` asset paths, pairs a `web/router.js` client router powered by the native Navigation API (`window.navigation`) and `URLPattern` (with History API fallback) with a GitHub Pages `404.html` SPA fallback so path-based deep links (`/maamar/...`, `/topics/...`, `/sources/...`, `/themes/...`) and full reading/drawer/filter state survive page refreshes, includes vector SVG/ICO favicons and PWA icons (`web/favicon.svg`, `web/favicon.ico`, `web/site.webmanifest`, `web/icons/`), adapts the browser `theme-color` dynamically between warm parchment (`#f6f1e7`) and dark mode (`#1b1916`), persists display preferences in `localStorage`, and provides mobile-friendly navigation and tap popovers for *rashei tevos*.

---

## Current Corpus Metrics (*Vayeshev* & *Chanukah*)

| Metric | Count | Notes |
| :--- | ---: | :--- |
| **Sections Assembled** | `2` | *Parshas Vayeshev* (`15`) + *Chanukah* (`81`) |
| **Total Discourses (*Maamarim*)** | `96` | Years `תרע"א`–`תרפ"ה` (`5671–5685`) |
| **Vocalized & Elucidated Segments** | `635` | `82,314` words; `76,231/76,231` (`100.00%`) vocalizable coverage; `0` consonant mutations |
| **Local Multi-Provider Index** | `114,190` | Sefaria SQLite (`114,190` segments: complete 39-book Tanach + cited/rescued works) + `115,555` Wikisource / Dicta / Otzaria passages |
| **Grounded & Audited Citations** | `2,796` | `593` deterministic exact + `1,977` blind-verified (`503` *girsa*-noted) + `226` unavailable (`data/unresolved_sources.json`) |
| **Verified Chassidic & Maharal Parallels** | `49` | Accepted at `conceptual_depth >= 3` and `total >= 7/10` (`146` rejected incl. `8/8` Canaries) |
| **Reversible Punctuation & Splits** | `7,327` / `955` | `7,327` modern `punct_edits` across `539` body segments; `955` lockstep `sub_segments` across `228` segments |
| **Indexed Hebrew Topics & Concepts** | `221` | Canonical concept clusters across 6 facets + Questions & Halacha Bridges |
| **Intra-Sefer Thematic Pathways** | `15` | Multi-year thematic constellations across *Vayeshev* & *Chanukah* |

---

## Key Features

- **Multi-Axis Table of Contents (`data/toc.json`)**: Browse and filter by **Parsha / Moed**, **Hebrew Year (`תרע"א`–`תרפ"ה`)** with historical context, **Special Occasions & Arba Parshiyos** (*Shabbos Chanukah*, *Rosh Chodesh Tevet*, *Zot Chanukah*, *Erev/Motzaei Shabbos*, *Brit Milah*, *Nights 1–8*, and *Arba Parshiyos*), or **Synthesized Maamar Headers**.
- **Lockstep 5-Part Sefer Anatomy (`data/maamarim/{section}/{maamar_id}.json`)**:
  1. Synthesized unpointed Hebrew title & occasion metadata.
  2. *Mavo* route-map with interactive *Kushya → Tirutz* jump cards, *Core Yesod*, *Halacha-to-Chassidus* bridge (e.g., *Avnei Nezer* lomdus), and *Avodah* takeaway.
  3. Vocalized Piotrków source text (`source_nikud`) with hover *rashei tevos* expansion (`5,737` acronyms), full-phrase citation underlines with bidirectional footnote sync, and a non-destructive `פיסוק` / `Punctuation` toggle activating modern punctuation and lockstep sub-segment paragraphs paired with clear first-person Hebrew elucidation (`biur_he`).
  4. Two-column *He'arot u'Marei Mekomos* with deep Sefaria / external provider links, textual *girsa* notes, source license & edition attribution bars, and a dedicated "Source Text Unavailable" drawer displaying highlighted discourse context, captured attribution/catalog details, checked repositories, unverified partial leads, and direct search links (`data/unresolved_sources.json`, manually fixable via `local_db/external_source_overrides.json` + `scripts/apply_external_source_fixes.py`).
  5. Boxed *Iyunim veHashva'ot* connecting each *yesod* to *Sefat Emet*, *Kedushat Levi*, *Chiddushei HaRim*, *Noam Elimelech*, *Pri Tzaddik*, *Mei HaShiloach*, *Bnei Yissaschar*, and *Maharal* with source edition and license attribution.
- **Active *Kinyan* Study Mode**: Toggle between full elucidation (`מבואר`), pure vocalized source (`לשון הקודש בלבד`), and *Kinyan* mode (`מצב קנין`), which veils the *Mavo* and *Biur* behind reflection prompts to preserve independent *ameilus*.
- **Bilingual UI Labels (`עב | EN`)**: Switch all UI chrome, navigation tabs, study controls, ToC groupings, role/stream badges, external source labels, filter pills, drawers, and modals between Hebrew and English (persisted in `localStorage`, shortcut `L`) while keeping the *sefer* text in authentic Rabbinic Hebrew.
- **Dual Indexes & Thematic Constellations**:
  - **Topics, Questions & Halacha Bridges** (`data/indexes/topics.json`)
  - **Canonical Reverse Source Index** (`data/indexes/sources.json`)
  - **Intra-Sefer Thematic Pathways** (`data/themes.json`)

---

## Documentation

- Categorized engineering fixes, root causes & safeguards knowledge base: [docs/engineering-fixes/INDEX.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/engineering-fixes/INDEX.md)
- Architecture, schemas, token-efficiency design, and blind verification protocol: [docs/DESIGN.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/DESIGN.md)
- Initial compliance audit, token optimization benchmarks & completeness gates: [docs/PIPELINE_REVIEW.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/PIPELINE_REVIEW.md)
- Workspace engineering & documentation rules: [AGENTS.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/AGENTS.md)
- Subagent authoring packet specification: [local_db/AUTHOR_SPEC.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/AUTHOR_SPEC.md)
