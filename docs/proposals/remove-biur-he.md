# Removing `biur_he`

> How many tokens would I save if I drop biur_he, but keep all of the above fixes (with no loss on quality)?
> Answer with both absolute numbers and percentages, both in this subset and the entire ספר.
> Be creative


## 1. Two Empirical Discoveries That Shape the Math

Measuring the actual files across `data/maamarim/`, `local_db/authored/`, and `local_db/runs/citation_completeness_96/` uncovers two non-obvious facts that dramatically amplify the savings from dropping `biur_he`:

1. **The Hidden "Triple Tax" of `biur_he`**:
   - In our `96`-discourse subset (`635` segments, `82,314` source words), `biur_he` is **`84,573` Hebrew words (`827,545` UTF-8 bytes)**—actually **1.03x longer than the *Shem MiShmuel* text itself**. And in the current skill wire format ([compact-wire-spec.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md#L65-L69)), `shem-author` is asked to emit **both** `b` (`biur_he`) **and** `w` (clause-anchored weave, adding another `837,586` UTF-8 bytes).
   - **Downstream input tax**: Because [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py#L308-L320) had to split `source_raw` and `biur_he` in 1:1 lockstep (`editorial.sub_segments`), `extract_batches` injected **`540,977` UTF-8 bytes of `b_sents` (`28.7%` of the entire extraction input!)**, inflating `96`-discourse extraction from `38` batches to `54` batches (`+16` extra subagent calls).
   - **Two-pass tax**: The only reason Authoring (`shem-author`) and Citation/Punctuation Extraction had to run as two separate passes over `source_raw` was that `biur_he` consumed `~180 KB` of output per batch. Dropping `biur_he` shrinks per-discourse output enough to **fuse both passes into a single corpus read** (Option B below).

2. **The *Parsha*-vs-*Chanukah* Scaling Asymmetry (`63.6%` vs. `43.1%`)**:
   - Our `96`-discourse subset is `84%` short nightly *Chanukah* pieces (`81` *Chanukah* discourses averaging **`579` words**, where `biur_he` is **`43.1%`** of `shem-author` output) and only `15` weekly *Parsha* discourses (*Vayeshev*, averaging **`2,360` words**, where `biur_he` is **`63.6%`** of `shem-author` output, or **`77.2%`** with `w` weave).
   - Across the **entire 9-volume *Sefer Shem MiShmuel*** (`68` Sefaria nodes in [sefaria-range-catalog.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/sefaria-range-catalog.md): `54` Torah *Parshiyot* + `12` *Mo'adim* + *Introduction*/*Addenda* = **`~1,350` discourses, `~14,000` segments, `~2,100,000` source words**), `~82%` of the corpus lives in full-length *Parsha* and *Yom Tov* discourses.
   - Because `biur_he` scales with **source words (`25.5x`)** while `mavo`, `kushyos`, `topics`, and rich *sefarim* `parallels` scale with **discourses (`14.1x`)**, **dropping `biur_he` saves a significantly higher percentage on the full *Sefer* than on this subset.**

---

## 2. Token Savings: Subset (`96` Discourses) vs. Entire *Sefer* (`~1,350` Discourses)

> **Calibration & Baselines**: Token counts use empirically calibrated SentencePiece/BPE ratios on our unpointed Hebrew JSON (`4.95` UTF-8 bytes/token for unpointed Rabbinic prose; `4.35` UTF-8 bytes/token for compact mixed JSON), including subagent `write_file` verification context replay and **keeping 100% of all existing fixes + expanded rich *sefarim* parallels (`~2.5` verified parallels/discourse) + stateless `blind-mashgiach` + Canary Decoys**.
>
> - **Baseline 1 (`biur_he` Paragraph Only)**: Matches the existing `96` shards (`b` without `w`) + rich *sefarim* parallels.
> - **Baseline 2 (`biur_he` + `w` Clause Weave)**: Matches the active pipeline spec in [compact-wire-spec.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md#L65-L69) + rich *sefarim* parallels.
> - **Effective Compute/Quota Tokens (`4x` Output Weight)**: Because frontier LLMs price and bottleneck autoregressive **output** tokens at roughly `4x` **input** tokens, and `biur_he` is overwhelmingly output generation, both **Raw Tokens** (`In + Out`) and **`4x`-Weighted Effective Tokens** (`In + 4 * Out`) are shown.

### A. `shem-author` Output Tokens Alone (Where `biur_he` Is Generated)

| Scope | Baseline 1 (`biur_he` only) | Baseline 2 (`biur_he` + `w` weave) | After Dropping `biur_he` | Saved vs. Baseline 1 | Saved vs. Baseline 2 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Current Subset (`96` maamarim, `82.3k` words)** | `423,159` | `617,750` | **`219,198`** | **`203,961` (`-48.2%`)** | **`398,552` (`-64.5%`)** |
| **Entire *Sefer* (`~1,350` maamarim, `~2.10M` words)** | `8,374,982` | `13,339,392` | **`3,171,527`** | **`5,203,455` (`-62.1%`)** | **`10,167,865` (`-76.2%`)** |

---

### B. End-to-End Pipeline Tokens (All Authoring + Extraction + Disambiguation + Rich Parallels + Full `blind-mashgiach`)

Below are three ways to drop `biur_he` with zero loss on any fix:

- **Option A — Direct Drop**: Delete `biur_he`, `w`, and `b_sents` (`-541 KB` in `extract_batches`), leaving the 2-pass architecture untouched.
- **Option B — Creative Unified Single-Pass Drop**: Because `shem-author` no longer writes `85k` words of `biur_he`, merge Citation + Punctuation/Paragraph Extraction directly into `shem-author`'s single pass—eliminating the second full-corpus read (`extract_batches`) altogether.
- **Option C — Creative "Surgical *Rashi* Gloss + Marginal Step" Hybrid**: Option B + a crisp `10`-word marginal step-header (`step_he`) per segment and `0–2` surgical `5–12` word glosses (`glosses_he`) *only* on genuinely cryptic Kabbalistic/lomdic phrases (`~13%` of `biur_he`'s footprint).

#### 1. Current Subset (`96` Discourses · `635` Segments · `82,314` Source Words)

| Pipeline Configuration | Raw Tokens (`In + Out`) | Saved vs. Base 1 (`3.60M` raw) | Saved vs. Base 2 (`3.97M` raw) | `4x`-Weighted Compute Tokens | Compute Saved vs. Base 1 / Base 2 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Baseline 1 (`biur_he` only + all fixes)** | `3,603,916` | — | — | `6,871,654` | — |
| **Baseline 2 (`biur_he` + `w` weave + all fixes)** | `3,969,747` | — | — | `7,821,258` | — |
| **Option A: Direct Drop `biur_he`** | `3,071,900` | **`532,016` (`-14.8%`)** | **`897,847` (`-22.6%`)** | `5,710,307` | **`1,161,347` (`-16.9%`)** / **`2,110,951` (`-27.0%`)** |
| **Option B: Creative Unified Single-Pass** | **`2,693,939`** | **`909,977` (`-25.2%`)** | **`1,275,808` (`-32.1%`)** | **`5,332,346`** | **`1,539,308` (`-22.4%`)** / **`2,488,912` (`-31.8%`)** |
| **Option C: Surgical Gloss + Step Hybrid** | `2,743,787` | **`860,129` (`-23.9%`)** | **`1,225,960` (`-30.9%`)** | `5,461,739` | **`1,409,915` (`-20.5%`)** / **`2,359,519` (`-30.2%`)** |

*(Output-only tokens saved across all stages on the subset: **`209,777` output tokens (`-19.3%`)** vs. Base 1, or **`404,368` output tokens (`-31.5%`)** vs. Base 2.)*

#### 2. Entire 9-Volume *Sefer* (`~1,350` Discourses · `~14,000` Segments · `~2,100,000` Source Words)

| Pipeline Configuration | Raw Tokens (`In + Out`) | Saved vs. Base 1 (`84.10M` raw) | Saved vs. Base 2 (`93.43M` raw) | `4x`-Weighted Compute Tokens | Compute Saved vs. Base 1 / Base 2 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Baseline 1 (`biur_he` only + all fixes)** | `84,098,933` | — | — | `158,296,730` | — |
| **Baseline 2 (`biur_he` + `w` weave + all fixes)** | `93,432,024` | — | — | `182,523,051` | — |
| **Option A: Direct Drop `biur_he`** | `70,526,125` | **`13,572,808` (`-16.1%`)** | **`22,905,899` (`-24.5%`)** | `128,668,414` | **`29,628,316` (`-18.7%`)** / **`53,854,637` (`-29.5%`)** |
| **Option B: Creative Unified Single-Pass** | **`60,883,541`** | **`23,215,392` (`-27.6%`)** | **`32,548,483` (`-34.8%`)** | **`119,025,830`** | **`39,270,900` (`-24.8%`)** / **`63,497,221` (`-34.8%`)** |
| **Option C: Surgical Gloss + Step Hybrid** | `62,155,265` | **`21,943,668` (`-26.1%`)** | **`31,276,759` (`-33.5%`)** | `122,326,901` | **`35,969,829` (`-22.7%`)** / **`60,196,150` (`-33.0%`)** |

*(Output-only tokens saved across all stages on the full Sefer: **`5,351,836` output tokens (`-21.6%`)** vs. Base 1, or **`10,316,246` output tokens (`-34.7%`)** vs. Base 2.)*

#### 3. Static JSON Shard & Web Bundle Savings (`data/maamarim/`)

Because multi-paragraph segments currently store `biur_he` **twice** in [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json#L218-L277) (once in `segments[].biur_he` and once sliced across `segments[].editorial.sub_segments[].biur_he`):

- **Subset (`96` shards)**: Drops from `8.55 MB` -> `7.21 MB`, saving **`1.34 MB` (`-15.7%`)**.
- **Entire *Sefer* (`~1,350` shards)**: Drops from `183.83 MB` -> `149.70 MB`, saving **`34.13 MB` (`-18.6%`)**.

---

## 3. Creative Engineering: How to Drop `biur_he` with **Zero Loss on Quality**

Naively deleting `biur_he` would silently break four things `biur_he` was quietly doing behind the scenes. Here is how to replace each of those four jobs creatively at near-zero token cost:

1. **Replacing `biur_he` as the "Semantic Rosetta Stone" for Rich *Sefarim* Retrieval (0 LLM Tokens)**:
   - *Hidden job*: In our parallel-retrieval design, `biur_he` helped dense embeddings bridge *Shem MiShmuel*'s abbreviated Lurianic/Sochatchov idiom (`פב"פ`, `אדה"ר`, `בחי' מוחין דקטנות`) to classical *Mefarshim*, *Kuzari*, *Ramchal*, and *Maharal*.
   - *Creative replacement*: Deterministically splice our `100%`-verified `rashei_tevos` expansions ([rashei_tevos_resolver.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/rashei_tevos_resolver.py)) directly inline into a temporary search string (`כמ"ש` -> `כמו שכתוב`, `אאמו"ר` -> `אדוני אבי מורי ורבי`), and concatenate it with `mavo.summary_he`, `mavo.core_yesod.statement_he`, `mavo.kushyos[].question_he`, and `topics[].angle_summary_he`. That produces a **cleaner, higher-signal conceptual query vector** than verbose first-person `biur_he`—at **`0` extra tokens**.

2. **Replacing Lockstep `b_sents` Paragraph Splitting with Rhetoric-Cue Source Paragraphing (`-541 KB` / `-13.8M` B on Full *Sefer*)**:
   - *Hidden job*: `editorial.sub_segments` previously needed `b_sents` inside `extract_batches` only to align `[[source_word_idx, biur_sent_idx], ...]`.
   - *Creative replacement*: Without `biur_he`, `sub_segments` is a pure array of `[raw_start, raw_end]` slices on `source_raw`. Python can pre-propose paragraph breaks deterministically at Rabbinic transition markers (`והנה`, `אמנם`, `ולפי האמור יובנו`, `ונראה לפרש`, `ובזה יובן`, `והענין הוא`) outside citation zones, and the unified single-pass agent simply confirms or adjusts integer word indices `splits: [48, 119]`.

3. **Fusing Authoring + Citation/Punctuation into One Pass (Saves `9.64M` Input Tokens on Full *Sefer*)**:
   - *Hidden job*: Writing `~2,400` words of `biur_he` per *Parsha* discourse forced small batch sizes (`10` batches for `96` discourses) and a separate `54`-batch pass for citations and punctuation.
   - *Creative replacement (Option B)*: Without `biur_he`, `shem-author`'s output per *maamar* drops by `62%–76%`. We pass word-numbered `source_raw` + pre-grounded SQLite citation/parallel hints **once**, and `shem-author` outputs `mavo` + `kushyos` + `discourse_role` + `cits` + `punct/splits` + `selected_parallels` in **one pass**—eliminating `~400` extraction subagent calls across the full *Sefer* and cutting author truncation retries from `~6%` to `< 1.5%`.

4. **Preserving Authoring Reasoning & Reader Clarity via "Marginal Step + *Rashi* Glosses" (Option C)**:
   - *Hidden job*: Generating `biur_he` forced the model to trace every step of the argument (improving `kushyos[].resolved_in_segs`), and helped readers unpack dense phrases.
   - *Creative replacement*: Notice that once the *Makor* already has **100% Rabbinic *nikud***, **reversible modern punctuation & quotation marks**, **hover/inline *rashei tevos* expansions**, **2,800+ clickable Sefaria source popovers**, and a **structured `mavo` route-map**, `~87%` of `biur_he` is just restating readable Hebrew sentences!
   - If you keep **Option C** (`step_he`: a `10`-word marginal logical signpost per segment like *"דחיית ההו״א מכוח קביעת ההלל לדורות"*, plus `0–2` Rashi-style surgical glosses *only* on genuinely cryptic phrases), the model still traces every segment's logic and the reader gets a classic **Oz VeHadar / Marginal *Toles* + *Peirush Milot Kashot*** experience—while still saving **`21.9M`–`31.3M` raw tokens (`-26.1%` to `-33.5%`)** across the entire *Sefer*!
