# Brainstorming Report: Expanding References to a Rich Variety of Other *Sefarim*

> Brainstorm how to add references to a rich variety of relevant passages from other ספרים.  Give me a report of approaches

## 1. Where We Stand Today (Baseline & Root-Cause Diagnostic)

An audit of all `96` published discourses in `data/maamarim/` and the local index in [sefaria.sqlite](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/sefaria.sqlite) shows why external *sefer* references (`parallels[]`) are currently sparse and narrow—and why our recent citation upgrades unlocked a major opportunity:

- **Sparse per-discourse coverage**: Across `96` discourses, there are only **`49` accepted parallels total** (`0.51` per discourse). **`53` of `96` discourses (`55.2%`) have `0` parallels**, `37` (`38.5%`) have `1`, `6` (`6.3%`) have `2`, and none have `3+`.
- **Book monoculture**: Just three works—*Sefat Emet* (`24`), Maharal's *Ner Mitzvah* (`10`), and *Pri Tzadik* (`6`)—make up **`40` of `49` (`81.6%`)** of all parallels. Only `10` distinct *sefarim* appear anywhere in `parallels[]`, and two streams already defined in [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json#L401-L408) (`sochatchov_avnei_nezer` and `kabbalah_rishonim`) have **`0` entries**.
- **Three concrete bottlenecks in the current pipeline**:
  1. **90.6% unindexed co-citation anchors**: `cocitations` in [sefaria.sqlite](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/sefaria.sqlite) was built when the corpus had only `237` pre-linked citations (`144` distinct anchor refs, `3,917` edges). Today we have **`2,556` verified Sefaria citations across `1,352` distinct canonical refs** (`496` Bavli, `403` Midrash Aggadah, `321` Rishonim, `160` Zohar/Kabbalah, `1,066` Tanach)—leaving **`1,225` newly verified anchors (`90.6%`)** with zero fetched co-citation edges.
  2. **24-book catalog gatekeeper**: `CHASSIDIC_MAHARAL_CATALOG` in [build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py#L82-L107) whitelists only `24` prefixes. It filters out **`86,108` segments already sitting in `local_db/sefaria.sqlite`**, including *Shenei Luchot HaBrit / Shlah* (`4,111` segments), *Tanya* (`1,253`), *Chovot HaLevavot* (`343`), *Be'er Mayim Chaim* (`111`), *Agra DeKallah* (`111`), *Yismach Moshe* (`103`), *Beit Yaakov* (`95`), `27,268` *Rishonim/Mefarshim* segments, and `21,101` *Zohar/Kabbalah* segments.
  3. **Whole-discourse bag-of-words + winner-take-all top-3**: [build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py#L614-L667) collapses an entire *maamar* into one TF-IDF vector and keeps at most `3` candidates globally with no diversity quota across streams. High-frequency Chanukah/Vayeshev works (*Sefat Emet*, *Ner Mitzvah*) crowd out all other voices; when their match is merely topical, `blind-mashgiach` rightly rejects it (`146/195` = `74.9%` rejection rate), leaving `53` discourses empty.

---

## 2. Target Taxonomy: Seven Strata That Illuminate *Shem MiShmuel*

To make the study experience feel like a true *beit midrash* around R' Shmuel Bornstein's table, references should draw systematically from seven distinct strata:

| Stratum | Representative *Sefarim* | Why It Illuminates *Shem MiShmuel* |
| :--- | :--- | :--- |
| **1. Beit Abba & Peshischa–Kotzk–Sochatchov** | *Avnei Nezer* (Shut & Likkutim), *Eglei Tal*, *Neot HaDeshe*, *Chiddushei HaRim* (Torah & Shas), *Kol Simchah* (Peshischa), *Amud HaEmet / Kotzk*, *Sefat Emet* (Torah & Shas) | Direct intellectual DNA: R' Shmuel explicitly builds on his father's (*Avnei Nezer*) lomdic definitions and Kotzk/Peshischa psychological sharpness. |
| **2. Izhbitz–Radzin–Lublin & Polish Chassidus** | *Mei HaShiloach*, *Beit Yaakov*, *Sod Yesharim*, *Pri Tzadik*, *Tzidkat HaTzadik*, *Resisei Laylah*, *Tiferet Shlomo* (Radomsk), *Avodat Yisrael*, *Maor VaShemesh*, *Bnei Yissaschar* | Shared Polish Chassidic milieu; R' Tzadok and *Beit Yaakov* frequently work the exact same *midrashim* on Yosef, Yehudah, Shabbos, and *mo'adim* from a complementary angle. |
| **3. Early Chassidus, Chabad & Breslov** | *Toldot Yaakov Yosef*, *Degel Machaneh Ephraim*, *Me'or Einayim*, *Kedushat Levi*, *Noam Elimelech*, *Be'er Mayim Chaim*, *Ohev Yisrael*, *Tanya / Torah Or / Likkutei Torah*, *Likkutei Moharan* | Foundational Chassidic concepts (*tzaddik*, *bittul*, elevating fallen sparks, *mochin*) that *Shem MiShmuel* re-anchors in halachic structure. |
| **4. Maharal & Classical Machshavah / Mussar** | Full Maharal (*Gur Aryeh*, *Gevurot Hashem*, *Tiferet Yisrael*, *Netzach Yisrael*, *Ner Mitzvah*, *Or Chadash*, *Derekh Chayim*, *Netivot Olam*, *Be'er HaGolah*, *Chiddushei Aggadot*), *Kuzari*, *Chovot HaLevavot*, *Derashot HaRan*, *Akedat Yitzchak*, *Shlah HaKadosh*, *Ramchal* (*Mesillat Yesharim*, *Derekh Hashem*, *Da'at Tevunot*), *Nefesh HaChayim* | *Shem MiShmuel* is arguably the single most Maharalian work in Chassidus (form vs. matter, *emtzai*, Israel among the nations, natural vs. miraculous order), alongside *Kuzari* and *Shlah*. |
| **5. Kabbalah & Torat HaAri** | *Zohar*, *Tikkunei Zohar*, *Zohar Chadash*, *Pardes Rimmonim* & *Tomer Devorah* (Ramak), *Etz Chaim / Pri Etz Chaim / Sha'ar HaPesukim / Sha'ar HaKavanot / Likkutei Torah* (Arizal), *Megaleh Amukot*, *Chesed LeAvraham* | Surfaces the unstated Lurianic mechanics (*katnut/gadlut*, *achorayim/panim*, *נסירה*, *אור מקיף ופנימי*) behind *Shem MiShmuel*'s "בספרים" and "חכמי האמת" allusions. |
| **6. Classical Parshanut & Aggadah Commentaries** | *Ramban*, *Rabbeinu Bahya*, *Sforno*, *Or HaChaim*, *Kli Yakar*, *Alshich*, *Abarbanel*, *Panim Yafot* (Hafla'ah), *Chatam Sofer / Ketav Sofer*, *Haamek Davar* (Netziv), *Meshech Chokhmah*, *Malbim*, *Maharsha (Chiddushei Aggadot)*, *Iyun Yaakov / Etz Yosef* | Most *Shem MiShmuel* discourses launch from a textual *kushya* on a *pasuk*, *Rashi*, or *aggadah* that classic *Mefarshim* also confront—often yielding striking `dialectical_contrast` or `parallel_synthesis`. |
| **7. Lomdic Bridges & Intra-*Shem MiShmuel* Cross-Links** | *Sefer HaChinukh*, *Minchat Chinukh*, *Rambam / Ra'avad / Nosei Kelim*, *Sha'agat Aryeh*, plus **sister discourses across all 9 volumes of *Shem MiShmuel*** | Connects `mavo.core_yesod.halacha_to_chassidus_bridge` (*kavah ein zakuk lah*, *muktzeh*, *borer*, *chatzitzah*, *mezuzah*) to its classic halachic *chakirah*, and links a *maamar* to R' Shmuel's own treatments in other *parshiyot*, *mo'adim*, and eras. |

---

## 3. Concrete Technical Approaches

### Approach 1: Rare-Anchor & 2-Tuple Co-Citation Graph Expansion ("Shared Sugya / Shared Midrash Mining")

- **Core Idea**: Backfill Sefaria's `/api/links/<anchor_ref>` across all **`1,225` newly verified citations** that currently lack co-citation edges, and upgrade scoring from single-anchor overlap to **2-tuple (pair) co-citation intersections**.
- **How It Works**:
  - Single-anchor Inverse Anchor Frequency (`log(1 + N / df_anchor)`) already rewards rare sources (e.g., *Bereishit Rabbah 84:6* "משל לנפח", *Midrash Tehillim*, or a specific *Rambam* halacha) over ubiquitous ones (*Shabbat 21b*).
  - **2-Tuple Co-Citation Boost**: When a single passage in *Or HaChaim*, *Kli Yakar*, *Shlah*, *Maharsha*, *Mei HaShiloach*, or *Meshech Chokhmah* cites **both** Anchor A and Anchor B that *Shem MiShmuel* weaves together in the same discourse (for example, an unusual *pasuk* in *Zechariah* + a *Midrash Rabbah* + a *Gemara* in *Sotah*), multiply its score by a nonlinear pair bonus. Two authors combining the same two distant sources are almost always developing a genuinely related *mahalach*.
- **Strengths**: Highest precision per compute dollar; zero LLM tokens at retrieval time; naturally surfaces *Rishonim*, *Mefarshim*, *Maharsha*, *Shlah*, and *Kabbalah* alongside Chassidus.
- **Limitations**: Only finds passages whose Sefaria text has explicit link metadata to those anchors; misses conceptual parallels that discuss the same idea using different prooftexts.

### Approach 2: *Kushya*-Aligned Parshanut & *Maharsha* Mining ("Same Question, Parallel or Contrasting *Tirutz*")

- **Core Idea**: Exploit the structured `mavo.kushyos[]` array we already authored in every shard to find *Mefarshim* and *Aggadah* commentators asking the **exact same opening question**.
- **How It Works**:
  - Identify each discourse's primary opening verse(s) and *aggadic* locus from Segment 1–2 citations.
  - Pull all commentaries directly attached to those loci (*Ramban*, *Or HaChaim*, *Sforno*, *Kli Yakar*, *Alshich*, *Panim Yafot*, *Gur Aryeh*, *Haamek Davar*, *Meshech Chokhmah*, *Malbim*, and *Maharsha* / *Iyun Yaakov* on *aggadot*).
  - Segment those commentaries on rabbinic question cues (`קשה`, `ויש לדקדק`, `וצריך להבין`, `למה נאמר`, `מדוע`, `ואם תאמר`) and score similarity specifically between the commentator's question and `mavo.kushyos[].question_he`.
- **Strengths**: Directly remedies our biggest relationship imbalance (currently only `3/49` parallels are `dialectical_contrast`). Learners love seeing: *"Both the Or HaChaim and the Shem MiShmuel ask why this word is repeated; Or HaChaim answers via X, whereas Shem MiShmuel answers via Y."*
- **Limitations**: Scoped to discourses anchored in a canonical verse or *aggadah* (though that covers over `90%` of *Shem MiShmuel*).

### Approach 3: Halacha-to-Chassidus Lomdic Bridge Retrieval

- **Core Idea**: Target *Shem MiShmuel*'s signature Sochatchov move—translating a technical halachic *geder* into inner *avodah* (`mavo.core_yesod.halacha_to_chassidus_bridge`).
- **How It Works**:
  - Whenever a discourse cites *Bavli*, *Mishnah/Tosefta*, *Rambam*, *Tosafot*, or *Shulchan Arukh* on a halachic topic (e.g., *ner Chanukah*, *muktzeh*, *mezuzah*, *borer*, *tum'ah dechuyah be-tzibbur*, *milah*, *chatzitzah*), query halachic-conceptual works linked to that *sugya* or *mitzvah*: *Sefer HaChinukh*, *Minchat Chinukh*, *Derashot HaRan*, *Panim Yafot*, *Chiddushei HaRim* on Shas, and *Avnei Nezer* (via Wikisource/public-domain import or Sefaria).
  - Match technical halachic *chakirah* terms (`פטור ומותר`, `דחויה או הותרה`, `הדלקה עושה מצוה`, `חפצא וגברא`, `חיובא או מצוה`).
- **Strengths**: Unlocks a dimension almost no digital Chassidus edition offers—connecting Chassidic *penimiyut* directly back to the *beit midrash* *sugya* and *Beit Abba* (*Avnei Nezer* / *Eglei Tal*).
- **Limitations**: Only applies to discourses with a halachic bridge (roughly `45%–60%` of *Shem MiShmuel* discourses).

### Approach 4: Local Dense Embeddings + FTS5 BM25 Hybrid ("Biur-as-Rosetta-Stone" Retrieval)

- **Core Idea**: Bridge the severe vocabulary gap across rabbinic genres using local multilingual/Hebrew dense embeddings fused with FTS5 BM25 via Reciprocal Rank Fusion (RRF).
- **How It Works**:
  - Lexical TF-IDF misses deep parallels because *Maharal* writes in `חומר וצורה / אמצעי / הדרגה`, *Ramchal* writes in `הנהגת המשפט והייחוד`, *Kuzari* writes in `העניין האלהי`, and *Arizal* writes in `מוחין דקטנות וגדלות`—even when articulating the **exact same mechanism**.
  - **Key trick unique to our repo**: Every segment in our shards already has `biur_he` and `mavo.core_yesod.statement_he` written in clear, modern-rabbinic explanatory Hebrew! Using `core_yesod` + `biur_he` (alongside acronym-expanded `source_raw`) as the dense query acts as a **semantic Rosetta Stone** across Lurianic, Maharalian, philosophical, and parshanut idioms.
  - Pre-embed a curated local SQLite corpus of `60–100` classic *sefarim* (`~100k–150k` passages) once offline using a strong multilingual/Hebrew embedding model (e.g., `BAAI/bge-m3`, `intfloat/multilingual-e5-large`, or Dicta/AlephBERT-family embeddings stored as compact `float16` blobs), and fuse dense cosine top-K with SQLite FTS5 BM25 top-K.
- **Strengths**: Discovers conceptual parallels in *Kuzari*, *Derashot HaRan*, *Mesillat Yesharim*, *Nefesh HaChayim*, *Tomer Devorah*, and *Maharal* (`Netivot Olam`, `Tiferet Yisrael`, `Derekh Chayim`) even when zero prooftexts overlap.
- **Limitations**: Requires downloading/running a local embedding model (~1–2 GB) and strict `blind-mashgiach` gating because dense embeddings alone can surface "vibe-similar" passages that lack sharp analytical bite.

### Approach 5: LLM Scholarly Recall -> Deterministic Grounding -> Blind Mashgiach ("Propose–Ground–Verify")

- **Core Idea**: Use a Torah-literate model's broad recall to *propose* famous classical loci across under-represented strata, then enforce **100% deterministic local/Sefaria text resolution** and **stateless `blind-mashgiach` verification** before a single reference can enter `data/`.
- **How It Works**:
  1. **Propose**: Feed only the compact `mavo` (`core_yesod`, `kushyos`, `halacha_to_chassidus_bridge`) to a proposer prompt asking for `4–6` specific classical *marei mekomot* across distinct streams (e.g., one *Rishon/Mefaresh*, one *Maharal/Machshavah*, one *Kabbalah/Ramchal*, one *Polish Chassidus / Lomdus*).
  2. **Deterministic Grounding Gate**: Resolve every proposed ref against [sefaria.sqlite](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/sefaria.sqlite) or Sefaria's `/api/texts/` (plus a local public-domain import of *Avnei Nezer* / *Eglei Tal* if added). **Hard rule**: if the ref does not resolve to real verbatim Hebrew text or fails minimum lexical/motif overlap with the proposer's claim, drop it automatically at `0` verifier cost.
  3. **Blind Verification**: Survivor excerpts enter `blind-mashgiach` alongside `>= 10%` Canary Decoys (`>= 7/10` score required).
- **Strengths**: Surfaces iconic Torah classics (*Ramban* on *nissim nistarim*, *Kuzari* on *inyan ha-elohi*, *Derashot HaRan* Derush 7/8, *Nefesh HaChayim* Sha'ar 1–4, *Ramchal* *Da'at Tevunot*) that neither co-citation nor verse-commentary lookup would catch if *Shem MiShmuel* didn't quote their base verse.
- **Limitations**: Costs LLM tokens at the proposal step; ~30%–50% of raw LLM-recalled refs may be imprecise (*perek* off by 1) unless fuzzy chapter-neighborhood lookup (`perek +/- 1` FTS check, similar to our citation resolver) is applied during deterministic grounding.

### Approach 6: Full 9-Volume Intra-*Shem MiShmuel* Cross-Referencing ("Torat Shem MiShmuel MiGufo")

- **Core Idea**: Index all 9 volumes of *Shem MiShmuel* from Sefaria (*Bereshit* through *Devarim* + *Mo'adim*) into a dedicated `shem_mishmuel_corpus` table in [sefaria.sqlite](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/sefaria.sqlite) and link each *maamar* to its sister discourses across the entire *sefer*.
- **How It Works**:
  - **Explicit Cross-Reference Resolver**: Detect R' Shmuel's frequent self-citations (`כמו שנתבאר במקום אחר`, `כמבואר בדרושים הקודמים`, `בדרוש לחג השבועות`, `כמו שכתבנו לעיל`) and resolve them to exact `Shem MiShmuel` refs.
  - **Thematic/Co-Citation Sister Finder**: Find discourses from other *parshiyot*, *mo'adim*, or historical eras (`pre_wwi_sochatchov` `5670–5674` vs. `wwi_refugee_lodz` `5675–5678` vs. `post_wwi_poland_otwock` `5679–5686`) that share `>= 2` rare citations + high conceptual similarity.
- **Strengths**: Immense scholarly value—R' Shmuel constantly develops half of a *yesod* in *Vayeshev* and its mirror image in *Pesach* or *Sukkot*, or revisits a pre-war `5671` idea through a darker/deeper lens during WWI in `5676`.
- **Limitations**: Intra-author rather than "other *sefarim*", so it works best as a dedicated companion lane alongside external *sefarim* rather than replacing them.

### Approach 7: Stream-Quota MMR Ranking + Two-Tier Study Presentation

- **Core Idea**: Fix *selection and UI ergonomics* simultaneously so adding rich variety neither lets one book monopolize slots nor overwhelms the reader with 10 massive essay cards at the bottom of a *maamar*.
- **How It Works**:
  1. **Diversity-Constrained Candidate Slates (MMR + Stream Quotas)**: Instead of global top-3, select up to `6–8` candidates per *maamar* using **Maximal Marginal Relevance (MMR)** across mandatory stream buckets:
     - *Bucket A*: Lineage & Chassidus (*Sochatchov / Kotzk / Gur / Izhbitz / Classic Chassidus*)
     - *Bucket B*: Maharal, Kabbalah & Machshavah (*Maharal, Arizal, Shlah, Ramchal, Kuzari, Nefesh HaChayim*)
     - *Bucket C*: Parshanut, Aggadah & Lomdus (*Ramban, Or HaChaim, Kli Yakar, Panim Yafot, Meshech Chokhmah, Haamek Davar, Maharsha, Chinukh*)
     - *Bucket D*: Intra-*Shem MiShmuel* cross-references
     Cap any single *sefer* (e.g., *Sefat Emet*) at `<= 1` slot per discourse unless no other candidate passes verification.
  2. **Two-Tier Presentation in Schema & [web/app.js](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/web/app.js#L1805-L1850)**:
     - **Tier 1 — Deep *Iyunim veHashva'ot* Cards (`2–4` per discourse)**: Existing bottom comparative study cards (`guiding_question_he`, verbatim excerpt, full comparative `footnote_he`, `blind-mashgiach` score `>= 7/10`).
     - **Tier 2 — Lightweight Segment-Level *Ma'arei Mekomot le'Iyun* ("עיין עוד / See Also" pills, `2–6` per discourse)**: Compact references attached directly to a segment or *kushya* (`display_ref_he`, `stream`, `relationship_type`, a crisp 1-sentence gloss `one_line_note_he`, and click-to-expand verbatim excerpt). This lets a discourse reference `6–10` varied *sefarim* effortlessly without visual clutter!

---

## 4. Side-by-Side Comparison Matrix

| Approach | Variety Unlocked | Precision | Token / Compute Cost | Offline Reproducible | Engineering Effort | Primary Pitfall & Safeguard |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. 2-Tuple & Rare-Anchor Co-Citations (`1,352` refs)** | High (Chassidus, Mefarshim, Shlah, Maharsha, Kabbalah) | Very High | Near-zero retrieval; low blind-verify cost | Yes (`local_db/sefaria.sqlite`) | **Low–Medium** | Ubiquitous verses flood edges -> damp via `log(1 + N / df)` + 2-tuple pair bonus |
| **2. *Kushya*-Aligned Parshanut & *Maharsha* Mining** | Very High (*Ramban, Or HaChaim, Kli Yakar, Alshich, Netziv, Maharsha*) | High | Low | Yes | **Low–Medium** | Commentator discusses a different clause of the verse -> match against `mavo.kushyos[]` + blind gate |
| **3. Halacha-to-Chassidus Lomdic Bridge** | Niche but Deep (*Chinukh, Minchat Chinukh, Ran, Avnei Nezer, HaRim*) | High | Low | Yes (once halachic works indexed) | **Medium** | Purely technical halacha with no conceptual link -> require bridge alignment in `blind-mashgiach` |
| **4. Local Dense Embeddings + BM25 RRF (`biur_he` query)** | Highest across idioms (*Kuzari, Ramchal, Maharal, Arizal, Mussar*) | Medium–High | Zero API tokens (local GPU/CPU embedding) | Yes (stored `float16` vectors) | **Medium–High** | "Thematic vibe" false positives -> fuse with BM25 via RRF + strict `>= 7/10` blind gate |
| **5. LLM Propose -> Deterministic Ground -> Blind Verify** | Very High (iconic classics & non-obvious *sugyot*) | High *after* grounding + blind gate | Medium (proposer + blind verifier tokens) | Cached in `local_db/` once grounded | **Medium** | Off-by-one *perek/daf* recall -> fuzzy `+/- 1` chapter FTS grounding + drop ungrounded refs |
| **6. Full 9-Vol Intra-*Shem MiShmuel* Graph** | Deep intra-author & historical-era depth | Very High | Very Low | Yes (all 9 vols on Sefaria) | **Low** | Repetitive restatements -> prioritize discourses that add a new angle or resolve "כמבואר במ"א" |
| **7. Stream-Quota MMR + Two-Tier UI (*Iyunim* + *Ayen Od*)** | Multiplies *realized* diversity across all approaches | N/A (ranking & UX layer) | Zero retrieval cost | Yes | **Low–Medium** | Forcing weak matches to fill a quota -> quotas apply only to *candidate slates*; `blind-mashgiach` still rejects weak items |

---

## 5. Recommended Combined Strategy (Phased Architecture)

Rather than betting on a single retrieval mechanism, the strongest architecture combines **deterministic multi-channel retrieval** with **stream-diversified candidate slates** and our proven **stateless `blind-mashgiach` gate (`>= 10%` Canary Decoys)**:

1. **Phase 1 — High-ROI Deterministic Expansion (Approaches 1 + 2 + 7)**:
   - Expand the catalog and `intellectual_stream` enum in [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json#L401-L408) and [build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py#L82-L107) to unlock the `86k+` segments already in [sefaria.sqlite](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/sefaria.sqlite) plus targeted Sefaria fetches for *Or HaChaim*, *Kli Yakar*, *Sforno*, *Panim Yafot*, *Meshech Chokhmah*, *Haamek Davar*, *Maharsha*, *Ramchal*, *Kuzari*, *Derashot HaRan*, and *Nefesh HaChayim*.
   - Backfill Sefaria co-citations for the **`1,225` newly verified citations**, add **2-tuple co-citation scoring** + **opening-verse *kushya* commentary matching**, and enforce **MMR stream quotas** (`<= 1` candidate per *sefer* per discourse across 3–4 distinct intellectual streams).
   - Run delta authoring + `blind-mashgiach` verification (`0%` Canary false-accept gate) to lift coverage from `0.51` parallels/discourse (`55%` empty) to **`2–3` diverse, high-scoring parallels on nearly every discourse**.

2. **Phase 2 — Intra-*Shem MiShmuel* Graph & Lomdic / *Beit Abba* Bridges (Approaches 3 + 6 + Two-Tier UI)**:
   - Index all 9 volumes of *Shem MiShmuel* + *Sefer HaChinukh / Minchat Chinukh* (and public-domain *Avnei Nezer* / *Eglei Tal* texts from Wikisource/Sefaria where available).
   - Add lightweight segment-level **"עיין עוד" (*Ma'arei Mekomot le'Iyun*)** cross-references in the UI alongside the full bottom *Iyunim veHashva'ot* essays.

3. **Phase 3 — Semantic "Rosetta Stone" Embeddings & Grounded Scholarly Recall (Approaches 4 + 5)**:
   - Add local `biur_he`-to-classic-corpus dense embeddings + Propose-Ground-Verify recall specifically for philosophical/Kabbalistic discourses where lexical and co-citation signals remain sparse.

---

### Questions to Guide Next Steps

If you want to turn any part of this into an implementation plan, let me know your preferences on:

1. **Target Scope**: Which *sefarim* strata excite you most first (e.g., *Parshanut & Maharsha* on the same *kushya*, *Maharal/Ramchal/Kuzari/Shlah*, *Sochatchov/Lomdic bridges*, or *Intra-Shem MiShmuel* cross-links—or all of Phase 1 together)?
2. **UI Format**: Do you want all new references rendered as full bottom *Iyunim* cards, or do you like the **Two-Tier model** (`2–4` deep *Iyunim* cards at the bottom + compact segment-level *"עיין עוד / See Also"* pills with expandable quotes)?
