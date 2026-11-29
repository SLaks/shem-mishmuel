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

Validates all 7 Draft 2020-12 JSON Schemas, strict *nikud* consonant invariance across all 635 segments (`strip_nikud(source_nikud) == strip_nikud(source_raw)`), exact character offsets for *rashei tevos* and citation anchors, canonical ordering of `sources.json`, and cross-file referential integrity across all 713 verification audit records.

---

## Current Corpus Metrics (*Vayeshev* & *Chanukah*)

| Metric | Count | Notes |
| :--- | ---: | :--- |
| **Sections Assembled** | `2` | *Parshas Vayeshev* (`15`) + *Chanukah* (`81`) |
| **Total Discourses (*Maamarim*)** | `96` | Years `תרע"א`–`תרפ"ה` (`5671–5685`) |
| **Vocalized & Elucidated Segments** | `635` | `82,314` words; 0 consonant mutations |
| **Local Sefaria SQLite Index** | `6,022` | FTS5 + `4,050` co-citation edges + `2,592` Chassidic/Maharal vectors |
| **Verified Canonical Citations** | `237` | `158` deterministic exact + `79` blind-agent verified |
| **Verified Chassidic & Maharal Parallels** | `49` | Accepted at `conceptual_depth >= 3` and `total >= 7/10` |
| **Weak Parallels & Decoys Rejected** | `146` | Including **8/8 (100%)** negative Canary Decoys |
| **Indexed Hebrew Topics & Concepts** | `270` | Across 6 conceptual facets + Questions & Halacha Bridges |
| **Intra-Sefer Thematic Pathways** | `8` | Curated multi-year constellations across *Vayeshev* & *Chanukah* |

---

## Key Features

- **Multi-Axis Table of Contents (`data/toc.json`)**: Browse and filter by **Parsha / Moed**, **Hebrew Year (`תרע"א`–`תרפ"ה`)** with historical context, **Special Occasions & Arba Parshiyos** (*Shabbos Chanukah*, *Rosh Chodesh Tevet*, *Zot Chanukah*, *Erev/Motzaei Shabbos*, *Brit Milah*, *Nights 1–8*, and *Arba Parshiyos*), or **Synthesized Maamar Headers**.
- **Lockstep 5-Part Sefer Anatomy (`data/maamarim/{section}/{maamar_id}.json`)**:
  1. Synthesized unpointed Hebrew title & occasion metadata.
  2. *Mavo* route-map with interactive *Kushya → Tirutz* jump cards, *Core Yesod*, *Halacha-to-Chassidus* bridge (e.g., *Avnei Nezer* lomdus), and *Avodah* takeaway.
  3. Vocalized Piotrków source text (`source_nikud`) with hover *rashei tevos* expansion paired paragraph-by-paragraph with clear first-person Hebrew elucidation (`biur_he`).
  4. Two-column *He'arot u'Marei Mekomos* with deep Sefaria links and textual *girsa* notes.
  5. Boxed *Iyunim veHashva'ot* connecting each *yesod* to *Sefat Emet*, *Kedushat Levi*, *Chiddushei HaRim*, *Noam Elimelech*, *Pri Tzaddik*, *Mei HaShiloach*, *Bnei Yissaschar*, and *Maharal*.
- **Active *Kinyan* Study Mode**: Toggle between full elucidation (`מבואר`), pure vocalized source (`לשון הקודש בלבד`), and *Kinyan* mode (`מצב קנין`), which veils the *Mavo* and *Biur* behind reflection prompts to preserve independent *ameilus*.
- **Bilingual UI Labels (`עב | EN`)**: Switch all UI chrome, navigation tabs, study controls, ToC groupings, role/stream badges, filter pills, drawers, and modals between Hebrew and English (persisted in `localStorage`, shortcut `L`) while keeping the *sefer* text in authentic Rabbinic Hebrew.
- **Dual Indexes & Thematic Constellations**:
  - **Topics, Questions & Halacha Bridges** (`data/indexes/topics.json`)
  - **Canonical Reverse Source Index** (`data/indexes/sources.json`)
  - **Intra-Sefer Thematic Pathways** (`data/themes.json`)

---

## Documentation

- Architecture, schemas, token-efficiency design, and blind verification protocol: [docs/DESIGN.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/DESIGN.md)
- Subagent authoring packet specification: [local_db/AUTHOR_SPEC.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/AUTHOR_SPEC.md)
