# Improving topic & citation coverage

When implementing this:

 - Preserve all links in citation chains, even when you don't have source text for the intermediary link
 - Prefer Sefaria over Dicta when they both have a text
 - When implementing temporal cues, include fixes relevant to other parts of שם משמואל as well
 
---

Here is an empirical audit and creative improvement roadmap for both the **citation resolution pipeline** and the **7-strata parallel/connection engine**, grounded in measurements from the assembled 159-maamar corpus (`data/`, `local_db/sefaria.sqlite`, `data/unresolved_sources.json`, and `local_db/runs/rich_parallels_v2/`).

---

### 1. What the Live Data Actually Revealed (Key Diagnostic Surprises)

Before proposing upgrades, five hard numbers from the run expose where the current architecture is quietly leaving scholarly quality on the table:

1. **The *Avnei Nezer* Collapse (`84` candidates → `6` proposed → `1` accepted)**  
   *Shem MiShmuel* explicitly mentions his father (`כ"ק אבי אדמו"ר זצללה"ה`) **`46` times across `39` maamarim**, yet `sochatchov_avnei_nezer` produced only **`1` of `434` final parallels**—while simultaneously being the **#1 unresolved citation source (`50/226` entries)**.
   - **Why:** `intfloat/multilingual-e5-small` was fed raw, acronym-heavy Rabbinic Hebrew truncated to `540` chars (`max_seq_length = 160` in [semantic_embeddings.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/semantic_embeddings.py#L83-L145)). Because *Shem MiShmuel* writes in his father's exact 19th-century Sochatchov dialect (`ע"כ`, `מ"מ`, `כיון ד`, `א"כ`, `עיי"ש`), E5 matched **stylistic register instead of topic**, pulling completely unrelated *Avnei Nezer* Yoreh Deah / Choshen Mishpat / Even HaEzer responsa and *Eglei Tal* melachot.
2. **Solo Dense E5 Has `36.8%` Precision vs. `66%–100%` for Multi-Channel Agreement**  
   Exact blind-verifier acceptance rates across the `622` proposed parallels in `rich_parallels_v2`:
   - `cocite_iaf + kushya_parshanut`: **`100.0%`** (`5/5`) — yet `kushya_parshanut` fired only `18` times across `159` maamarim.
   - `intra_sm_bm25 + intra_sm_dense`: **`82.6%`** (`128/155`)
   - `bm25_hybrid + cocite_iaf + dense_e5`: **`66.7%`** (`22/33`)
   - `cocite_iaf + dense_e5`: **`66.1%`** (`74/112`)
   - `cocite_iaf` alone: **`56.5%`** (`91/161`)
   - `dense_e5` alone: **`36.8%`** (`28/76`)
   - `intra_sm_dense` alone: **`20.0%`** (`2/10`)
   - `Otzaria` overall: **`25.0%`** (`3/12`) vs. Sefaria **`62.6%`** (`382/610`) — because `external_segments` has **zero co-citation edges** and relies almost entirely on unanchored dense E5.
3. **Excerpt Truncation & Single-Segment Blindness Killed Dozens of Strong Parallels**  
   **`60` blind verdicts** explicitly noted that the target passage was cut off mid-thought (`נקטע` / `קטוע` / `חסר ההמשך`), and **`33` of those `60` were rejected**. Moreover, **`74` real proposals landed at `score = 5/10`** (the single largest rejected bucket), repeatedly showing the same failure mode: the shared verse/Gemara appears in segment `N` of *Maharal* / *Kedushat Levi* / *Sefat Emet*, so `cocite_iaf` grabs segment `N`, which gets truncated right after posing the *kushya*—before the *tirutz* arrives in segment `N+1`.
4. **Dead / Unfired High-Value Signals**
   - `intra_sm_selfref` ([parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py#L556-L563)) produced **`0` candidates** despite **`78` explicit internal back-references** (`כבר אמרנו`, `תמול הגדנו`, `בשנה שעברה`, `כבר פירשנו`, `כמ"ש לעיל`) across **`46` maamarim**.
   - **`63/159` maamarim lack an `opening_catalyst` citation** (`96` remain—left over from the pre-split `96` chapters!).
   - **`17.4%` (`257/1,476`) of unique citation `sefaria_ref`s** missed exact lookup in `cocitations.anchor_ref` (range refs like `Deuteronomy 17:8-11`, page-level Talmud refs like `Berachot 12b`, `External:*` refs).
   - **`5` maamarim ended with `0` parallels**—including `chanukah-5671-01` (`18` citations!) and `vayeshev-5674-05` (`30` citations!)—because all `3` proposed candidates were rejected with no fallback pass.
5. **Citation Resolution Blind Spots Hidden Inside `226` Unresolved Sources**
   - `156/226` (`69%`) are `locus_not_matched_in_available_text`—including books we **already have or Sefaria hosts**: `22× זוהר הקדוש` (even famous lines like `דאורייתא מחכמה עלאה נפקת`), `7× תוספות`, `6× מכילתא`, `4× חידושי אגדות` (*Maharsha*), `9× יוסיפון`, `4× סמ"ג`.
   - **Parser truncation bug:** `10×` entries have `work_title_he = "הגדה של פסח (אנוס"` (split inside the parenthetical `"הגדה של פסח (אנוס על פי הדיבור)"`).
   - **Liturgy & Piyut blind spot:** `7× פיוט מעוז צור`, `2× תפילת מוסף לשבת`, `ברכת המזון`, `שמונה עשרה` are missing from the local Sefaria SQLite text set.
   - **External providers barely touched citations:** `citations[]` has `2,570` `sefaria`, `226` `unavailable`, and **`0` `otzaria`/`dicta_library`/`wikisource_he`**, alongside **`315` duplicate `(seg_index, sefaria_ref)` citations** inside the same segment.

---

### 2. Room for Improvement: Citation Logic (Concrete & Creative Upgrades)

#### A. Multi-Layer & Telescoped Citations ("Cited-Via" Provenance Graph)

*Shem MiShmuel* constantly quotes a Midrash *through* Rashi, a *Zohar* *through* *Bnei Yissaschar*, or a *Maharal* *through* his father's summary. Right now, the pipeline forces a binary choice (attach only to the verse OR only to Rashi), causing both `315` same-segment duplicate refs and awkward `verified_paraphrase` mismatches.

- **Creative fix:** Model **citation chains (`cited_via_ref`)**—when a segment quotes `ברש"י בשם המדרש`, link the primary anchor to the Rashi segment *and* attach the underlying Midrash as a secondary node in one unified footnote card instead of competing spans.

#### B. Aramaic + Abbreviation-Normalized Fuzzy Matching for Zohar, Arizal & Maharsha

`45/226` unresolved citations are Zohar/Kabbalah (`22×` Zohar, `18×` Arizal/Ramaz) and `17×` are *Tosafot* / *Mechilta* / *Maharsha*—mostly because *Shem MiShmuel* quotes Aramaic from memory with plene/defective spelling shifts (`אורייתא`/`אוריתא`, `י'`/`יי`, `הי'`/`הוה`, `ז"ל`, `עלאה`/`עילאה`).

- **Creative fix:**
  1. Build a **consonant-skeleton + Aramaic-stem normalizer** (stripping matres lectionis `ו/י` inside roots, normalizing `א/ה` final endings and Aramaic suffixes `-א/-ין/-יה`, and expanding `5,737` already-resolved *rashei tevos* **before** sliding-window lookup!).
  2. Use **local E5 + character 4-gram search over Zohar/Arizal/Tosafot/Maharsha** specifically as a *citation rescue pass* for the `156` `locus_not_matched_in_available_text` entries (right now E5 is only used for parallels, never for rescuing unlocated citations!).

#### C. Add a Dedicated "Liturgy, Piyut & Haggadah" Micro-Corpus + Fix Parenthetical Splitting

Pull Sefaria's *Siddur Ashkenaz*, *Pesach Haggadah*, *Piyutim* (*Ma'oz Tzur*, *Al HaNissim*, *Kaddish*, *Birkat HaMazon*), and *Yosippon* once into `local_db/sefaria.sqlite` (~5,000 tiny segments). Combined with fixing the parenthetical tokenizer bug (`הגדה של פסח (אנוס...`), this deterministically resolves **~30+ unresolved entries** at zero LLM cost.

#### D. Automatic Post-Split Citation Role Re-Sync & Semantic `diyuk_check`

- **Post-split `opening_catalyst` re-election:** Update [maamar_splitter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/maamar_splitter.py) / [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py) so every split child maamar re-elects its own `opening_catalyst` (eliminating the `63/159` gap) and deduplicates repeated `(seg_index, sefaria_ref)` entries (merging multiple anchor spans into one footnote with back-links rather than cloning the footnote).
- **Turn `519` `verified_girsa_variant` into active scholarly gold:** Currently `diyuk_check.girsa_note_he` is populated on `0` citations and `diyuk_check` on only `156/2,796`. Run a deterministic **diff-of-key-words detector** whenever `Shem MiShmuel` explicitly says `יש לדקדק בלשון` / `ודיק` / `ששינה הלשון` (`usage_role == "diyuk_wording"`): check whether the exact word he is making a *diyuk* on actually matches the canonical Sefaria text—and flag real *girsa* divergences (e.g., *Ein Yaakov* vs. *Vilna Shas* vs. *Rashi* wording) right on the citation card.

#### E. Anchor-Ref Normalization for Co-Citation Recall (`82.6%` → `~96%`)

Normalize citation refs before querying `cocitations` in [parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py):

- Expand verse ranges (`Deuteronomy 17:8-11` → query `17:8`, `17:9`, `17:10`, `17:11`).
- Strip Talmudic segment suffixes / fall back from `Shabbat 21b:11` ↔ `Shabbat 21b` (and check neighboring `±1` Talmud segments, since Sefaria splits a single *sugya* across 3–5 segments).
- Map `Bnei Yissaschar` / `External:*` citations to their underlying Tanach/Gemara anchor when possible.

---

### 3. Room for Improvement: Connection & Parallel Logic (Creative Architectural Leaps)

#### A. Fix the *Avnei Nezer* / Sochatchov Dialect Trap (3-Part Solution)

Why did `2,400` *Avnei Nezer* embeddings collapse to `1` parallel? Because we embedded raw dialect instead of **structural halachic anchors**, and lacked non-Sefaria co-citations.

1. **Extract a Synthetic Co-Citation Graph for `external_segments` (Otzaria & Dicta)!**  
   Run [hebrew_ref_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/hebrew_ref_resolver.py) over all `115,555` `external_segments` (especially *Avnei Nezer*, *Eglei Tal*, *Chiddushei HaRim*, *Pri Tzaddik*, *Bnei Yissaschar*) to extract every Talmud daf, Shulchan Aruch siman, Rambam halacha, and Tanach verse cited *inside* those external works, and insert them into `cocitations`! Suddenly, *Avnei Nezer Orach Chaim* on Chanukah/Shabbos and *Chiddushei HaRim* get **true co-citation edges**—raising `Otzaria`/`Dicta` precision from `25%` toward Sefaria's `62%+`—and deduplicating the `28,000+` duplicate rows currently stored in BOTH Otzaria and Dicta!
2. **Prepend Siman / Topic Headers & Strip Dialect Stopwords Before E5 Encoding:**  
   When encoding *Avnei Nezer* / *Eglei Tal*, prepend the *siman* / *melacha* heading (e.g. `"אבני נזר אורח חיים סימן תקא הלכות חנוכה: "`) and strip high-frequency Rabbinic boilerplate (`ע"כ`, `מ"מ`, `וא"כ`, `והנה`, `עיי"ש`, `לכאורה`, `ויש לומר`). That stops E5 from matching Sochatchover syntax across unrelated Yoreh Deah responsa!
3. **Add *Beit Abba* / *Neot HaDeshe* / Oral Sochatchov *Torah* Indexing + Explicit `"אבי אדמו"ר"` Anchor Extraction:**  
   For the `46` mentions of `כ"ק אבי אדמו"ר זצללה"ה`, extract the **exact clause immediately following the attribution** and run targeted retrieval over *Avnei Nezer* (Chumash/Moed + Orach Chaim), *Eglei Tal* introduction/halachot, and *other* *Shem MiShmuel* volumes where the author quotes the same teaching from his father more fully! (We literally saw `pb-0297` score **`10/10`** because *Shem MiShmuel, Shavuot* gave the full version of his father's teaching on Bilaam!)

#### B. Embed **Structured Conceptual Abstracts**, Not Truncated Raw Opening Quotes

Right now [semantic_embeddings.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/semantic_embeddings.py) embeds the first `540–650` characters of raw unexpanded Hebrew. In *Shem MiShmuel*, the first `540` chars are frequently **just the quoted Gemara/Midrash setup**, cutting off *before* the actual *yesod*!

- **Creative fix (Dual-Vector Representation):**
  - **Query side (already authored at zero extra LLM cost!):** Embed `header_he + mavo.core_yesod.statement_he + mavo.kushyos[].question_he + step_he` (already clean, unpointed, acronym-free conceptual Hebrew!) as **Vector A (Conceptual Thesis)**, and the expanded-acronym `source_raw` as **Vector B (Textual/Motif)**.
  - **Target side:** For long passages (`> 120` words), embed **sliding overlapping windows** (`chunks` of `140` words with `40`-word stride) rather than only the first `540` chars—and expand standard *rashei tevos* (`ש"ס`, `ק"ש`, `נ"ח`, `יצה"ר`, `עומ"ש`, `מ"ת`, `אוה"ע`) before encoding so E5 actually understands them!
  - **Contrastive / Centroid Debiasing (Whitening):** Subtract each stream's mean E5 embedding vector (`v_debiased = normalize(v - 0.5 * mean_stream_vec)`) before cosine scoring. This 5-line linear-algebra trick **mathematically cancels out author/dialect style bias** (like the Sochatchov dialect trap) so cosine similarity measures pure *conceptual* proximity!

#### C. Discourse-Window Stitching ("Never Truncate Before the *Tirutz*")

To eliminate the `60` truncation complaints and rescue the `74` `score = 5` borderline gems:

- When a retrieval channel hits segment `N` of a multi-segment discourse (*Maharal*, *Sefat Emet*, *Pri Tzaddik*, *Kedushat Levi*, *Shem MiShmuel*), **automatically stitch a coherent discourse window (`N` + `N+1`, up to ~1,100 chars at sentence boundaries)** rather than hard-chopping at `540` chars mid-sentence!
- In `shem_mishmuel_corpus`, split multi-discourse chapters in the *other 66 Sefaria volumes* using the heuristic boundary detector from [maamar_splitter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/maamar_splitter.py) so `intra_shem_mishmuel` targets individual cohesive discourses instead of arbitrary 5-segment chunks.

#### D. Turn `intra_sm_selfref` Into a Real Cross-Temporal Resolver (`0` → `~50+` Direct Author Links)

Right now `78` explicit author self-references (`כבר אמרנו בש"ק`, `תמול הגדנו`, `בשנה שעברה`, `כבר פירשנו`, `כמ"ש בפרשת מקץ`) produced `0` candidates.

- **Creative fix (Temporal + Lexical Self-Ref Resolver):**
  - Parse temporal cues directly against `year_num` + `occasion` + `section_id`:
    - `"תמול הגדנו"` on Night 4 of Chanukah `תרע"ט` → search Night 3 of Chanukah `תרע"ט` FIRST!
    - `"בשנה שעברה"` in `תרע"ד` → search `תרע"ג` of the same section FIRST!
    - `"כבר אמרנו בש"ק"` during Chanukah → search that exact year's *Vayeshev* / *Miketz* / *Shabbos Chanukah* FIRST!
    - `"כבר פירשנו"` → search earlier years (`year_num <= current`) across all `68` volumes ranked by rare-stem overlap on the 25 words immediately following `"כבר פירשנו"`!
  - Surface these in the UI with a special badge (**`"מראה מקום מפורש של המחבר"` — Explicit Author Self-Reference**), distinguishing author-intended links from algorithmically discovered parallels.

#### E. Supercharge the Two Highest-Signal Underused Channels + Add Multi-Channel Consensus Gating

1. **Expand `kushya_parshanut` (`100%` precision, currently only `18` candidates!)**:
   - Instead of narrow string cues, take each maamar's authored `mavo.kushyos[].question_he` + its `kushya_target` citations, and specifically retrieve **classical *kushya*-focused commentaries** on the exact same verse/daf (*Ramban*, *Ohr HaChaim*, *Kli Yakar*, *Alshich*, *Abarbanel*, *Maharsha*, *Pnei Yehoshua*, *Beit Yosef*, *Taz*). When two thinkers ask the **same question** on the same verse/Gemara and give **different answers**, that is the highest pedagogical value link in a Beit Midrash!
2. **Enforce Multi-Channel Confirmation & Second-Chance Backfill**:
   - Require solo `dense_e5` (`36.8%` precision) and solo `intra_sm_dense` (`20.0%` precision) candidates to clear either a much higher debiased cosine threshold OR a minimum rare-IDF Hebrew stem overlap before entering authoring—eliminating ~60% of blind rejections up front.
   - Add an automatic **0-parallel backfill loop**: if any maamar (like `chanukah-5671-01` or `vayeshev-5674-05`) finishes blind verification with `0` accepted parallels, automatically fetch its next-tier `4` candidates (using stitched `N..N+1` windows + `kushya_parshanut`) so no substantial maamar sits completely unlinked.

---

### 4. Creative "Beit Midrash Graph" Ideas (Beyond Pairwise Retrieval)

If you want connections that feel like learning with a true *talmid chacham* rather than a search engine, consider five genuinely novel graph layers built on data you **already have**:

1. **The "Same *Kushya*, Different *Tirutz*" Matrix (Cross-Year & Cross-Author)**  
   *Shem MiShmuel* returns to the *exact same* *kushya* across 10–15 consecutive years (e.g., *Beit Yosef*'s 8-day Chanukah question, *Beit Shammai* vs. *Beit Hillel*, why *Chanukah* has no *se'udah* obligation, why *Vayeshev* interrupts Yosef with Yehudah & Tamar), answering it from a fresh angle each year—often tracking his lived history (pre-WWI Sochatchov → WWI refugee Łódź → post-WWI Otwock). Clustering `mavo.kushyos[]` by shared `kushya_target` citation + E5 similarity creates a **chronological *Tirutz* Timeline** for every classic question!
2. ***Mashal* (Parable) & Conceptual-Vocabulary Family Index**  
   *Shem MiShmuel* reuses signature *meshalim* and Kotzk/Sochatchov conceptual primitives (`נקודה פנימית`, `כח הכללי`, `קדושה במותר`, `אדם קטן`, `צנור / רצון`, `אור חוזר`, `חרב וקשת`). Indexing segments tagged `discourse_role == "mashal"` and clustering them across all 68 volumes unlocks **"Where else does the Rebbe use this parable or metaphor?"**
3. **Lineage Transmission Triads (`Kotzk / Peshischa / Maharal → Avnei Nezer → Shem MiShmuel`)**  
   Instead of flat 1-to-1 parallel cards, link **triads** when *Shem MiShmuel* cites a *Maharal* or *Chiddushei HaRim* / *Avnei Nezer* root and *transforms* it (`lineage_root` → `halachic_bridge` → `chassidic_yesod`). Even a 3-node lineage mini-diagram inside the *Iyunim* card shows the reader *how* a Sochatchov *yesod* evolved over 3 generations!
4. **Reverse-Citation Co-Occurrence Graphs ("Unexpected Bridge Passages")**  
   Look for passages in *Sefat Emet*, *Pri Tzaddik*, *Maharal*, or another *Shem MiShmuel* volume that **co-cite 2+ of the same unusual sources** (e.g., the same *Zohar* + the same *Gemara*, or the same *Psalms* verse + *Bereshit Rabbah* passage) even if they are on a *completely different Parsha*! Currently `cocite_iaf` mostly boosts single-anchor frequency; weighting **pairs of rare co-cited anchors** (`anchor_A ∩ anchor_B`) discovers astonishing cross-parsha conceptual bridges that neither BM25 nor E5 ever finds!
5. **Halacha-to-Chassidus Structural Bridge Graph**  
   Every `mavo.core_yesod.halacha_to_chassidus_bridge` already pairs a halachic *sugya* with a Chassidic *yesod*. Indexing all bridges across volumes lets a learner browse by **Halachic Sugya** (e.g., *Bittul b'Shishim*, *Ein Mevatlin Issur*, *Muktzeh*, *Hadlakah Osah Mitzvah*, *Shome'a k'Oneh*) and jump directly to every *Shem MiShmuel* discourse—and every *Avnei Nezer* / *Eglei Tal* / *Minchat Chinukh* parallel—built on that exact lomdic mechanism.

---

### 5. Prioritized Roadmap (Highest Quality Gain per Engineering Hour)

| Priority | Improvement | Expected Impact | Effort |
| :--- | :--- | :--- | :--- |
| **P0** | **Stitch `N..N+1` target windows** (stop truncating before the *tirutz*) + **0-parallel backfill** | Recovers ~30–50% of truncated/`score=5` rejections; eliminates 0-parallel maamarim | Low (`~50` LoC in [parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py)) |
| **P0** | **Temporal + lexical `intra_sm_selfref` resolver** (`תמול`, `בשנה שעברה`, `כבר אמרנו`) + **post-split `opening_catalyst` re-election & same-seg citation dedup** | Activates `78` author self-refs; fixes `63` missing opening catalysts & `315` dup spans | Low |
| **P0** | **Fix parenthetical parser bug (`הגדה של פסח`) + ingest Liturgy/Haggadah/Piyut micro-corpus + anchor-ref range/daf expansion** | Resolves `~30+` unresolved citations; raises `cocitations` anchor coverage `82.6%` → `~96%` | Low |
| **P1** | **Extract synthetic `cocitations` for `external_segments` (Otzaria/Dicta) + deduplicate editions + prepend siman headers & stream-mean E5 debiasing** | Fixes the *Avnei Nezer* collapse (`1` → dozens of true halachic/conceptual links); cuts solo-E5 noise | Medium |
| **P1** | **Dual-vector E5 (`mavo`+`step_he` conceptual vector + acronym-expanded chunked text vector) + E5/4-gram citation rescue for Zohar/Arizal/Tosafot/Maharsha** | Cuts blind rejection rate (`38%` → `< 18%`); rescues dozens of the `156` unmatched classical citations | Medium |
| **P2** | **Rare-pair co-citation bridges (`A ∩ B`), expanded `kushya_parshanut`, and "Same *Kushya*, Cross-Year *Tirutz*" + Lineage Triad UI** | Transforms flat footnotes into a genuine cross-generational Beit Midrash knowledge graph | Medium–High |
