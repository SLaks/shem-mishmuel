# *Shem MiShmuel* Interactive Sefer — Architecture & Data Pipeline Design

This document describes the system architecture, JSON schemas, token-efficient local Sefaria retrieval engine, stateless Context-Free Verification protocol (`blind-mashgiach`), and interactive *sefer* web application built for **Shem MiShmuel** (*שם משמואל*, discourses of R' Shmuel Bornsztain of Sochatchov, delivered 1910–1926 / תר״ע–תרפ״ו).

---

## 1. Design Principles Derived from *Can an AI Reverse-Engineer a Sefer?*

The [Gallop Systems study](https://gallopsystems.com/articles/can-ai-reverse-engineer-a-sefer) analyzed an AI-elucidated Chassidic classic (*Noam Elimelech*) and benchmarked frontier assistants on reproducing its five-part scholarly anatomy. Every architectural choice in this repository addresses a specific finding or failure mode from that study:

| Traditional / Elucidated Anatomy | Failure Mode in One-Shot LLM Generations | Solution in This Architecture |
| :--- | :--- | :--- |
| **Individual Maamar Headers** | Classic printings of *Shem MiShmuel* label pieces only by Parsha and Hebrew year (`שנת תרע"א`), making navigation opaque. LLMs also erroneously place *nikud* on display headers. | Every discourse receives a distinct, **unpointed** Rabbinic Hebrew header (`header_he`), optional `subtitle_he`, and `one_line_summary_he` alongside its classic *dibur hamatchil* in [toc.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/toc.json). |
| **1. Route-Map Introduction (*Mavo*)** | Flat prose summaries obscure Sochatchov's multi-question dialectical structure and Halacha-to-Chassidus bridges. | Structured `mavo` object in [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json) explicitly graphs `opening_anchor` → `kushyos[]` (`raised_in_seg` / `resolved_in_segs[]`) → `core_yesod` (with optional `halacha_to_chassidus_bridge`) → `avodah_takeaway_he`. |
| **2 & 3. Vocalized *Makor* + First-Person *Biur*** | **Page Drift:** Source text and elucidation drifted out of sync across **262 of 676 pages** in one tested PDF. **Consonant Drift:** LLM vocalizers silently drop *matres lectionis* (`ו`/`י`). | Atomic `segments[]` pair `source_raw` (Piotrków 1927–1934 first printing) with Dicta-vocalized `source_nikud` and paragraph-locked `biur_he`. [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py) enforces strict consonant invariance (`strip_nikud(source_nikud) == strip_nikud(source_raw)`). |
| **4. Precise *Marei Mekomos* (*He'arot*)** | Unverified LLM recall invents *dapim*/verses, misses Midrashic *girsa* nuances, or relies on noisy auto-links. | Exact character-offset anchors (`char_start..char_end`) matched deterministically against local Sefaria texts first, then audited by a blind verifier checking `diyuk_phrase_in_sefaria` and recording `girsa_variant_note_he` or `unconfirmed_marked_circle` (`○`). |
| **5. Chassidic & Maharal Footnotes (*Iyunim*)** | Scholarly reviewers scored generic LLM-recalled parallels poorly (4/10) due to superficial keyword associations. | Candidate retrieval runs locally over classical Hebrew Chassidus & Maharal texts in SQLite via **Co-Citation Graph + FTS5 BM25 + TF-IDF Concept Vectors**, then passes through a strict **Context-Free Verifier** (`conceptual_depth >= 3`, `total >= 7/10`). |
| ***Yediah* vs. *Kinyan*** | Pre-digested elucidation risks eliminating personal struggle (*ameilus*) in Torah study. | Interactive **Kinyan Mode** in the Web UI veils the *Mavo* and *Biur* behind reflection prompts (`kinyan_prompt_he`) while keeping the vocalized *Makor* and primary Sefaria sources accessible. |

---

## 2. Static-First JSON Schema & File Topology

All content inside the JSON dataset and Web UI is strictly in **Rabbinic Hebrew** (`additionalProperties: false` across all 7 JSON Schema Draft 2020-12 specifications). Rather than bundling the entire *sefer* into a monolithic payload, global navigation and indexes live in compact top-level JSON files while individual discourses load on demand as static per-*maamar* shards.

```mermaid
flowchart LR
    M["data/manifest.json<br/>(Provenance & Verification Counters)"] --> TOC["data/toc.json<br/>(Multi-Axis ToC + Years + Occasions / Arba Parshiyos)"]
    M --> TOP["data/indexes/topics.json<br/>(Faceted Chassidic Concepts)"]
    M --> SRC["data/indexes/sources.json<br/>(Canonical Reverse Source Index)"]
    M --> THM["data/themes.json<br/>(Intra-Sefer Thematic Pathways)"]
    TOC --> SHARD["data/maamarim/{section}/{maamar_id}.json<br/>(Mavo + Lockstep Segments + Citations + Parallels)"]
    TOP -.->|"maamar_id + seg_indices"| SHARD
    SRC -.->|"maamar_id + ref_id"| SHARD
    THM -.->|"ordered study_pathway[]"| SHARD
    SHARD --> AUD["data/audits/audits.json<br/>(Immutable Context-Free Verifier Receipts)"]
```

### Schema Suite (`schema/`) & Production Data (`data/`)

1. **Dataset Manifest** — [manifest.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/manifest.schema.json) | [manifest.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/manifest.json)
   - Records dataset lifecycle stage, Piotrków 1927–1934 Public Domain provenance, Dicta Nakdan consonant-preservation pipeline, AI editorial disclosure, and aggregate verification statistics.
2. **Multi-Axis Table of Contents** — [toc.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/toc.schema.json) | [toc.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/toc.json)
   - **Axis 1 (`volumes[].sections[].years[].maamarim[]`)**: Hierarchical *Parsha / Moed → Year (`תרע"א`–`תרפ"ה`) → Individual Maamar Header*.
   - **Axis 2 (`chronological_years[]`)**: Cross-corpus chronological index grouped by Hebrew year (`5671–5685`) with historical era tags (`pre_wwi_sochatchov`, `wwi_lodz_warsaw`, `post_wwi_poland`) and historical notes.
   - **Axis 3 (`special_occasions_index[]`)**: Dedicated calendar & liturgical groupings covering *Arba Parshiyos* (`ארבע פרשיות: שקלים · זכור · פרה · החודש`), *Shabbos Chanukah*, *Rosh Chodesh Tevet*, *Zot Chanukah*, *Erev & Motzaei Shabbos*, *Brit Milah*, and *Chanukah Nights 1–8*.
   - **Axis 4**: Flat searchable list of synthesized *maamar* headers and opening *dibur hamatchil* lines.
3. **Elucidated *Maamar* Shard** — [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json) | `data/maamarim/vayeshev/*.json` (15 shards, e.g. [vayeshev-5671-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/vayeshev/vayeshev-5671-01.json)) & `data/maamarim/chanukah/*.json` (81 shards, e.g. [chanukah-5671-01.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/maamarim/chanukah/chanukah-5671-01.json))
   - Contains provenance, unpointed `title`, structured `mavo`, lockstep `segments[]` (with character-indexed `rashei_tevos[]`, `source_raw`, `source_nikud`, `biur_he`, and optional `kinyan_prompt_he`), verified `citations[]`, blind-verified `parallels[]`, and `theme_memberships[]`.
4. **Faceted Topic Index** — [topic-index.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/topic-index.schema.json) | [topics.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/indexes/topics.json)
   - Maps **270** Hebrew concepts across six facets (`yosf_and_shvatim`, `ner_chanukah_and_yavan`, `shabbos_and_zmanim`, `halacha_and_lomdus`, `avodas_hashem_and_nefesh`, `metaphysics_and_briah`) to exact `maamar_id` + `seg_indices`.
5. **Canonical Reverse Source Index** — [source-index.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/source-index.schema.json) | [sources.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/indexes/sources.json)
   - Organizes **286** verified source appearances in strict canonical order (*Tanach → Bavli → Mishnah → Midrash Aggadah → Zohar → Rishonim/Poskim → Maharal → Chassidus*) using zero-padded `sort_key`s (`daf.amud.seg` / `chapter.verse`).
6. **Intra-Sefer Thematic Constellations** — [themes.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/themes.schema.json) | [themes.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/themes.json)
   - Curates **8** multi-year thematic pathways uniting discourses across *Vayeshev* and *Chanukah* (e.g., Yosef's inner point vs. Greece, *Bikesh Yaakov Leshev BeShalvah*, Beis Shammai vs. Beis Hillel, *Hallel veHoda'ah*, *Ner Shabbos / Ner Chanukah / Mezuzah*, *Tumah Dechuyah & Pach HaShemen*, *Rosh Chodesh Tevet* in the *Avnei Nezer* tradition, and *Zot Chanukah*).
7. **Context-Free Verification Audit Log** — [verification-audit.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/verification-audit.schema.json) | [audits.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/audits/audits.json)
   - Stores **713** immutable audit receipts with SHA-256 input hashes, context-isolation flags, deterministic overlap metrics, and blind-agent scorecards.

---

## 3. Token-Efficient Local Assembly Pipeline (Zero Paid Cloud APIs)

To assemble rich, accurate connections without paid external LLM/cloud APIs or token-heavy context stuffing, all text harvesting, vocalization, citation indexing, and candidate parallel retrieval run locally in Python + SQLite before any subagent sees a packet.

```mermaid
flowchart TD
    SEF["Public Sefaria REST + Dicta Rabbinic Nakdan<br/>(scripts/fetch_sefaria.py — 0 LLM Tokens)"] --> DB["local_db/sefaria.sqlite<br/>6,022 Sefaria Segments in FTS5<br/>+ 4,050 Co-Citation Edges<br/>+ 2,592 Classical Chassidus/Maharal TF-IDF Vectors"]
    DB --> PKT["Pre-Grounded Maamar Packets<br/>(scripts/build_local_db.py + enrich_and_repack.py)"]
    PKT --> AUTH["Parallel Authoring Subagents (shem-author)<br/>Single-Pass Hebrew Mavo + Lockstep Biur + Candidate Selection"]
    AUTH --> STRIP["Context-Stripping & Canary Decoy Injector<br/>(scripts/prepare_blind_packets.py)"]
    STRIP -->|"Exact n-gram >= 0.85"| DET["Deterministic Auto-Verify (158 Citations, 0 Tokens)"]
    STRIP -->|"Paraphrases + All Parallels + 8 Canary Decoys"| MASH["Stateless Read-Only Verifier (blind-mashgiach)<br/>Sees ONLY Raw Shem MiShmuel + Verbatim Sefaria Text"]
    DET --> ASM["Master Corpus Assembler & Validator<br/>(scripts/assemble_corpus.py -> scripts/validate_data.py)"]
    MASH --> ASM
    ASM --> WEB["Static JSON Shards (data/) + Vite Web UI (index.html, public/, web/)"]
```

### Key Efficiency & Parsing Techniques

1. **Stateful Year & Occasion Propagation ([build_local_db.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/build_local_db.py))**:
   - In Sefaria's *Shem MiShmuel* export, `שנת תרע"...` often appears only on the first piece of a year while subsequent chapters (`ליל ב'`, `ר"ח טבת`, `זאת חנוכה`, or consecutive *Parsha* discourses) omit the year. Our stateful parser propagates active Hebrew years forward across all 96 chapters and tags liturgical occasions deterministically at zero LLM cost.
2. **Zero-LLM-Token Rabbinic Vocalization with Consonant Lock ([fetch_sefaria.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_sefaria.py), [assemble_corpus.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/assemble_corpus.py))**:
   - All 635 segments (82,314 words) were vocalized through Dicta's public Rabbinic Nakdan API and projected onto `source_raw` via token-level sequence alignment (`enforce_exact_consonants`), guaranteeing zero dropped *ktiv malei* letters (`strip_nikud(source_nikud) == strip_nikud(source_raw)` across 635/635 segments).
3. **Hybrid Co-Citation + FTS5 + TF-IDF Parallel Retrieval ([enrich_and_repack.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/enrich_and_repack.py))**:
   - Co-citation graph joins identify every classical Hebrew Chassidic and Maharal passage in Sefaria that expounds the exact same *pasuk*, *aggadah*, or *sugya* cited by *Shem MiShmuel*, ranked alongside sublinear TF-IDF cosine similarity over **2,592** whitelisted classical segments (*Sefat Emet*, *Kedushat Levi*, *Noam Elimelech*, *Chiddushei HaRim*, *Mei HaShiloach*, *Pri Tzaddik*, *Bnei Yissaschar*, *Ohev Yisrael*, *Maharal*). Modern English works in Sefaria's link graph are deterministically excluded.
4. **Single-Pass Word-Balanced Authoring Batches**:
   - Instead of invoking an LLM five separate times per *maamar*, pre-grounded packets (`batch_01.json`..`batch_10.json`) bundle segments, pre-matched citations, and top-4 local parallel excerpts so `shem-author` produces headers, *Mavo*, *Kushya* links, *Biur*, topics, and parallel selections in a single pass.

---

## 4. Context-Free Verification Architecture (`blind-mashgiach`)

To eliminate confirmation bias and LLM sycophancy, verification is strictly isolated from generation:

1. **Deterministic Gate 0 ([prepare_blind_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_blind_packets.py))**:
   - Verifies that every `sefaria_ref` exists in `local_db/sefaria.sqlite` and fetches its verbatim Hebrew text directly from SQLite.
   - Auto-verifies **158** high-overlap exact citations (`ngram_overlap >= 0.85`) at zero LLM tokens.
   - Strips **all** generator titles, *Mavo* summaries, proposed footnotes, and rationale fields before writing `local_db/blind_packets/blind_chunk_*.json`.
2. **Read-Only Stateless Blind Verifier (`blind-mashgiach`)**:
   - Sees **only** `shem_mishmuel_passage_he` and `target_verbatim_he`.
   - Must independently state the claim of both texts (`independent_source_claim_he`, `independent_target_claim_he`).
   - **For Citations**: Checks whether the attributed teaching and verbal *diyuk* actually appear in Sefaria (`accepted`, `accepted_with_girsa_note`, or `rejected`). This caught real Sefaria auto-linker errors (e.g., linking `"מגילה יוד."` [=10a] to `Megillah 7a`, linking *Vayeshev* `"ויהי אחר הדברים האלה"` [Gen. 40:1] to `Genesis 22:1`, and linking Daniel's leopard vision [Dan. 7:6] to `Daniel 2:39`), as well as authentic *girsa* variants (e.g., plural `"הני בני בי רב דיתבו"` vs. singular `"בר בי רב דיתיב"` in *Eruvin* 40b).
   - **For Chassidic/Maharal Parallels**: Scores `shared_anchor` (0–2), `conceptual_depth` (0–5), and `pedagogical_value` (0–3). Enforces a hard acceptance gate of **`conceptual_depth >= 3` AND `total >= 7/10`**.
3. **Negative Canary Decoy Calibration**:
   - **8** real Chassidic passages from neighboring topics with zero conceptual connection were secretly shuffled into the blind packets (`local_db/blind_internal_key.json`).
   - **Result**: `blind-mashgiach` rejected **8/8 (100%)** Canary Decoys, rejected **138** superficial or keyword-only candidate parallels, and accepted **49** substantive conceptual parallels.

---

## 5. Interactive Web Application (`index.html`, `public/` & `web/`)

The frontend is engineered as a fast, RTL-native ES-module web application ([index.html](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/index.html), [styles.css](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/styles.css), [app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js)) built and served with Vite ([vite.config.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/vite.config.js)):

- **Traditional Sefer Visual Aesthetics**: Warm rag-paper sheet (`--paper-sheet`), classic serif Hebrew book typography (`Frank Ruhl Libre` for *Makor*, `Heebo` for *Biur*, `David Libre` for commentary accents), running folio headers, ornamental dividers, and full dark/night study theme (`T` shortcut).
- **Hebrew / English UI Label Setting (`עב | EN`, Shortcut `L`)**: Persists the user's preferred UI language in `localStorage` (`sm_ui_lang`), switching 135+ static and dynamic UI labels, tooltips, ToC bucket headers, discourse/relationship role badges, stream pills, corpus filters, drawers, and provenance modals between Hebrew and English without disturbing the RTL *sefer* layout.
- **Four-Axis Sidebar ToC**: Instant switching and live filtering (`/`) across **Parsha/Moed**, **Chronological Year**, **Special Occasions & Arba Parshiyos**, and **All Maamar Headers**.
- **Three Study Modes**:
  1. **Elucidated (`מבואר`)**: Full *Mavo* route-map + vocalized *Makor* paired lockstep with first-person *Biur*.
  2. **Pure Makor (`לשון הקודש בלבד`)**: Clean *Shem MiShmuel* text with per-paragraph on-demand *Biur* reveal.
  3. **Kinyan Mode (`מצב קנין`)**: Veils the *Mavo* and *Biur* behind active reflection prompts (`kinyan_prompt_he`) so learners toil in the primary text first.
- **Interactive *Mahalach* Highlighting**: Clicking any *Kushya* card in the *Mavo* highlights both the segment raising the question and the downstream segment(s) resolving it, scrolling smoothly to the resolution.
- **Inline *Rashei Tevos* & *Ayen Bifnim* Source Drawer**: Hovering abbreviations expands them in place; clicking any citation superscript or *He'arah* opens the exact Sefaria text, *girsa* notes, cross-corpus appearances, and the `blind-mashgiach` audit receipt.
- **Dedicated Index Views**: Browse the **Topic & Concept Glossary** (with sub-tabs for the **Index of Questions** and **Halacha-to-Chassidus Bridges**), the **Canonical Reverse Source Index**, and **Thematic Constellations**.

---

## 6. Repository Map & Extending to New Sections

```text
shem-mishmuel/
├── README.md                        # Quickstart & developer documentation (English)
├── docs/
│   └── DESIGN.md                    # System architecture & verification design (English)
├── schema/                          # 7 JSON Schema (Draft 2020-12) specifications
├── scripts/
│   ├── fetch_sefaria.py             # Harvests Sefaria texts, co-citations & Dicta nikud
│   ├── build_local_db.py            # Builds local_db/sefaria.sqlite (FTS5 + TF-IDF)
│   ├── enrich_and_repack.py         # Enriches citations, filters classical Hebrew & batches
│   ├── prepare_blind_packets.py     # Context-strips links & injects Canary Decoys
│   ├── assemble_corpus.py           # Compiles shards, ToC, indexes, themes & audits
│   └── validate_data.py             # Enforces schemas, consonant lock, offsets & FKs
├── local_db/
│   ├── AUTHOR_SPEC.md               # Authoring subagent output specification (English)
│   └── sefaria.sqlite               # Local hybrid Sefaria search & co-citation store
├── data/                            # Production Hebrew JSON dataset powering the app
├── index.html                       # Vite SPA entrypoint
├── public/                          # Unbundled static PWA icons, fonts, sw.js & Pages metadata
├── web/                             # Bundled RTL interactive Sefer Web UI modules & CSS
├── vite.config.js                   # Minimal Vite config (local_db watch ignore & 404.html copy)
└── package.json                     # Vite & TinyGesture frontend dependencies
```

To expand the dataset to additional Torah sections, *Arba Parshiyos*, or *Moadim*, add the Sefaria section keys to `TARGET_SECTIONS` in [fetch_sefaria.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/fetch_sefaria.py), re-run the local SQLite + packet builders, run `shem-author` and `blind-mashgiach` on the new batches, and execute [assemble_corpus.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/assemble_corpus.py) followed by [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py).
