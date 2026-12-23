---
name: shem-mishmuel-citation-review
description: Stratified frontier-model audit of imported Shem MiShmuel shards for citation relevance, sourcing/authority fidelity, wording and highlighted-span alignment, redundancies, editorial punctuation, expounders, and parallel insightfulness/new angles using a standardized 0-4 scoring scale and 22-point past-complaint checklist. Activate whenever reviewing imported works for citation, span, or parallel quality.
---

# Shem MiShmuel Citation, Highlighted-Span & Parallel Review

## Purpose & When to Use

Use this skill to run reproducible, high-signal quality audits on imported *Shem MiShmuel* JSON shards (`data/maamarim/**/*.json`) covering:
- **Citations**: relevance, worthiness/helpfulness, primary-source fidelity, wording alignment, and excerpt centering.
- **Highlighted spans**: `source_anchor`, `extra_anchors`, inside-excerpt `quote_spans`, `diyuk_span`, laminar nesting, and editorial punctuation (`punct_edits` curly quotes and `sub_segments` splits).
- **Redundancies & inconsistencies**: duplicates, concept over-linking, intra-maamar splits, `glosses_he` mirroring `rashei_tevos`, and chapter-index refs on year-based works.
- **Parallels & expounders**: whether each parallel/expounder is genuinely insightful, adds a new angle beyond already-cited sources, and frames its contribution accurately.

Activate this workflow:
- After importing a new *Parsha* / *Moed* range (`--run-dir`).
- After systemic changes to citation retrieval, chain building, highlighting, editorial sync, or parallel selection.
- Periodically across the full corpus to benchmark quality trends using the standardized 0-4 scoring scale.

---

## Step 0 — Run Zero-LLM Global Pre-Check Telemetry First

Before sampling for LLM reading, run both zero-LLM corpus scanners:

```powershell
uv run python scripts/ingest_user_report.py --audit-process
uv run python scripts/prepare_citation_review_packets.py --audit-all
uv run python scripts/validate_data.py
```

These report exact corpus-wide counts for deterministic defects (`mid_word_anchor_slice`, `unbalanced_bracket_span`, `non_laminar_crossing`, `raw_otzaria_chunk_ref`, `chapter_index_year_work_ref`, `post_1926_anachronism`, `paraphrase_verified_girsa`, `editorial_parity_issue`, `quote_only_parallel`, `garbled_angle_label`, `tier5plus_cited_via`, `duplicate_same_seg_ref`, `duplicate_paragraph_concept`, `missing_long_quote_spans`, `overwide_quote_spans`, `anaphoric_zohar_no_referent`, `intra_maamar_work_split`, `gloss_rt_overlap`, `scorer_escalate_or_flags`).

---

## Step 1 — Stratified Random Sampling & Pre-Rendered Packet Generation

Generate compact, pre-rendered, byte-capped Markdown packets (`<= 40,000` bytes by default, hard-capped `<= 44,000` bytes so `read_file` never paginates). Pre-rendering inserts `¶[n]` sub-segment breaks, editorial punctuation (`”`/`“`), `⟦C1:...⟧` / `⟦S1:...⟧` span boundaries, `«...»` (`quote_spans`), and `⟪...⟫` (`diyuk_span`) in a single sorted offset sweep so reviewers never estimate Unicode nikud/character offsets mentally.

Write packets to a conversation scratch directory (keeping `git status` clean):

```powershell
uv run python scripts/prepare_citation_review_packets.py `
  --seed 20261218 `
  --per-section 3 `
  --exclude-ids miketz-5671-01,vayigash-5672-03,vayigash-5675-01,vayigash-5675-02,vayigash-5678-01 `
  --out-dir <SCRATCH_DIR>/citation_review_packets
```

Read `<SCRATCH_DIR>/citation_review_packets/manifest.json` to inspect sampled IDs, byte sizes, counts, and deterministic pre-check alerts before dispatching reviewers. Pass `--run-dir <RUN_DIR>` to scope sampling to a newly imported range, or `--maamar-ids id1,id2` to re-audit specific shards after remediation.

---

## Step 2 — Standardized Reusable Scoring Scale & Rubric

Every reviewer scores each maamar on **Scale A (Citations & Spans)** and **Scale B (Parallels & Expounders)** from `0` to `4`, classifies every defect using **Scale C (Severity)**, and assigns an overall **Health Band**.

### Scale A — Citation & Span Quality (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **A1. Relevance & Helpfulness** | Every citation is pertinent, worthy, and illuminates the text; zero glue/clutter | Almost all helpful; 1 minor borderline or trivial citation | Several off-topic, glue, or unhelpful citations diluting readability | Frequent irrelevant/unworthy citations or major missing core quotes | Systemic off-topic hallucinations or core authorities missing |
| **A2. Sourcing & Authority Fidelity** | Primary sources honored (Tanach/Chazal/Rishonim over shadows), clean Hebrew refs, exact witnesses | 1 minor secondary-witness or ref-formatting imperfection | Multiple secondary hijacks, imprecise locators, or unattributed Tier 5+ refs | Wrong authors/homonyms, chapter-index year-work refs, or Otzaria chunk leaks | Fabricated, anachronistic (post-1926), or contradictory attributions |
| **A3. Anchor, Highlight & Wording Alignment** | Exact `⟦C...⟧` bounds, clean `«quote_spans»` and `⟪diyuk_span⟫`, balanced curly quotes and `¶` breaks | 1–2 tiny boundary trims or missing minor `quote_spans` | Recurring introducer/tail swallowing, missing `«...»` on long excerpts, or quote-mark slip | Broken/holey spans, mis-centered excerpts, unbalanced brackets, or mid-word slices | Severe crossing overlaps, inverted chains, or garbled wording/markup |
| **A4. Completeness & Non-Redundancy** | All explicit/inner/vague/self-refs linked cleanly; zero duplicates or redundant glosses | 1 minor omission or redundant item | Noticeable missing inner verses/`self_refs`, duplicate refs, or gloss-RT echoes | Multiple missed explicit sources, concept over-linking, or intra-maamar work splits | Major unlinked authorities alongside pervasive duplication |

### Scale B — Parallels & Expounders Quality (`0–4`)

| Dimension | 4 (Exemplary) | 3 (Good) | 2 (Mixed) | 1 (Weak) | 0 (Broken) |
| --- | --- | --- | --- | --- | --- |
| **B1. Insightfulness & New Angle** | Every parallel/expounder adds a genuinely fresh mechanism, contrast, or lineage insight beyond the base quote | Mostly insightful; 1 mild overlap or predictable echo | Mix of insightful items and shallow keyword echoes or repetitive angles | Mostly quote-only repetitions, obvious restatements, or loose topical links | Purely quote-only, circular, or unrelated matches |
| **B2. Annotation Accuracy & Framing** | Accurate, crisp `footnote_he`, `guided_question_he`, and `short_note_he`; states clearly what new angle is added; right `tier` and `relationship`; year-based *Sefat Emet*/*Shem MiShmuel* refs | Minor wording softness or 1 slight `tier` drift | Generic notes that summarize without stating the new angle, or 1 inaccurate `relationship` | Misrepresents target excerpt, chapter-index year-work ref, or wrong `iyun` promotion | Contradicts target text, leaks raw chunk IDs, or fabricates claims |

*(If a maamar has `0` parallels and `0` expounders, mark B1/B2 as `N/A` and average A1–A4.)*

### Scale C — Defect Severity & Maamar Health Bands

**Defect Severity Levels**:
- **`P0` (Critical)**: Wrong/irrelevant/anachronistic source, wrong author/homonym, quote-only parallel, chapter-index *Sefat Emet*/*Shem MiShmuel* ref, raw Otzaria chunk ID, crossing span overlap, unbalanced bracket/paren span, mid-word slice, garbled `angle_label_he`, `verified_girsa_variant` on paraphrase/allusion, or severe editorial quote corruption.
- **`P1` (Major)**: Secondary-work hijack over primary source, missing explicit authority / inner verse / core `self_ref`, duplicate same-seg ref, concept over-linking, missing `quote_spans` on long (`>= 12`-word) excerpt, anaphoric Zohar missing `[...]` referent, `cited_via` pointing to Tier 5+, intra-maamar work split, or clearly non-insightful / inaccurate parallel framing.
- **`P2` (Moderate)**: Minor anchor boundary overshoot/undershoot (1–2 words), overwide `quote_spans` (`> 82%`), generic parallel note not stating new angle, minor `tier` drift (`iyun` vs `ayen_od`), gloss overlapping `rashei_tevos`, or borderline clutter citation.
- **`P3` (Polish)**: Stylistic refinement, nicer `dibur_hamatchil_he` / `guided_question_he` phrasing, optional extra angle or wording polish.

**Maamar Health Bands (Mean of Scored Dimensions)**:
- **`3.6–4.0` — Publication-Grade**: Ready for readers as-is.
- **`3.0–3.5` — Solid**: Minor targeted polish only.
- **`2.3–2.9` — Targeted Remediation**: Queue systemic classes for pipeline fix and shard refresh.
- **`< 2.3` — Systemic Defect (Stop-the-Line)**: Pause imports, isolate pipeline root cause, fix + add regression test, rerun affected stage.

---

## Step 3 — Complete 22-Point Historical User-Complaint Checklist (`A1–C22`)

Every complaint class raised across past *Shem MiShmuel* review threads is mapped below so reviewers catch recurring patterns systematically:

### A. Citation Relevance, Sourcing & Excerpts (`A1–A9`)
- **`A1` Irrelevant / Off-Topic Citation**: Source does not actually discuss the claimed topic (e.g., *Zohar Pinchas* linked to Mashiach ben Yosef, *Zohar Emor* not discussing Yom Tov, *Tanna DeBei Eliyahu Zuta* mismatch).
- **`A2` Unworthy Prose / Glue / Bare-Introducer Citation**: Citing boilerplate transitions (`והנה ידוע מה שאמרו ז"ל`) or ordinary Rabbinic idioms (`את מה שאינו ראוי`, `יותר מהראוי לו`) that are not substantive Torah quotes or concepts.
- **`A3` Secondary / Acharon Hijack Over Primary Source**: Late commentary shadowing a base verse/Chazal (*Ibn Ezra* shadowing *Proverbs*, *Maor VaShemesh*/*Tiferet Shlomo* shadowing Tanach/Midrash, *Tanchuma Buber* preferred over *Midrash Rabbah* or *Rashi*, *Siddur* misattributed to a commentary, explicit `ובזוה"ק` attributed to *Tzror HaMor*).
- **`A4` Homonymous Title / Wrong-Author Collision**: Arizal *Likkutei Torah* mapped to Chabad (1812), *Siftei Kohen on Torah* confused with Shach, *Rabbeinu Yonah* vs *Tosafot*, *Maharal* vs *Maharsha*.
- **`A5` Wrong Witness / Rare-Word Mismatch**: Citation matches common words while missing the distinctive rare word (e.g., `טפסר` cited to *Ketubot 3b* instead of *Rashi on Shabbat 23a*).
- **`A6` Missing Explicit Authority, Inner Verse, Vague Attribution, or Self-Ref**: Unlinked named authorities (`רמב"ם`, `כוזרי`, `תקה"ז`), embedded Tanach verses inside Midrash/Rashi, sources named in `glosses_he` (`בתי גואי`), ungrounded vague cues (`בספרים`, `חכמי האמת`, `האריז"ל`), or missing inline `self_refs` (`כבר ביארנו`, `במק"א`, `כמו שכבר אמרנו בשם כ"ק אבי אדומו"ר`).
- **`A7` Post-1926 Anachronism or Non-Classical Leak**: Citation to a work written after 1926 or modern/English commentary.
- **`A8` Imprecise / Broken Hebrew Reference Label**: Missing *Hilchot* section on Rambam, 1-indexed Bavli *amud* (`Pesachim 111:7` instead of `56a:7`), raw Otzaria `#N` or `(קטע תתת...)` chunk label, sequential Sefaria chapter index instead of Hebrew year on *Sefat Emet* or *Shem MiShmuel*, English book names, or synthetic placeholder text.
- **`A9` Anaphoric / Context-Starved or Mis-Centered Excerpt**: Pronoun-opening *Zohar* (`ביה`, `איהו`, `אמאי`) missing stitched `[...]` referent, cut-off *diyuk* target (`נפח`/`זהבי`), single-letter dangling stub (`", א..."`), or `extra_anchors` lacking centered `excerpt_he`.

### B. Highlighted Spans, Alignment, Redundancies & Editorial Punctuation (`B10–B16`)
- **`B10` Anchor Span Too Long/Short or Wrong on Either End**: Swallowing introducers (`אמר`, `פירש"י`, `שפירש"י`, `שכתוב`, `כבמדרש`, `ויחי`, `כי,`), trailing meta/contrast tails (`, ולא נאמר`, `אך כ"ז בדין`, `ובזוה"ק`, `עכ"ל`, `וכו'`), dropping a leading `כל`, mid-word slicing, or unbalanced `[`/`]`/`(`/`)`.
- **`B11` Span Holes, Broken Multi-Source Spans & Non-Laminar Crossings**: Internal unlinked hole (`בראשיהם`/`בראשיהן`), split adjacent phrase (`פני ארי'` separated from its citation), partial crossing overlap, tail-swallowing into the next verse, or swallowed inner verse.
- **`B12` Redundant / Duplicate Citations & Concept Over-Linking**: Identical `sefaria_ref` twice in one segment, overlapping ranges (`43` vs `43-45`), `implicit_allusion` concept linked multiple times in the same paragraph or given `extra_anchors`, inconsistent `כנ"ל` witness within a maamar, or intra-maamar resolved-vs-unavailable split for the same work.
- **`B13` Inside-Excerpt `quote_spans` & `diyuk_span` Highlight Bugs**: Wrong clause highlighted in `«...»`, missing `quote_spans` on a long (`>= 12`-word) excerpt, over-highlighting (`> 82%`), missing/misaligned `diyuk_span` (`⟪...⟫`), or false `verified_girsa_variant` boilerplate on paraphrase/allusion.
- **`B14` Editorial Punctuation & Curly-Quote Misalignment**: Orphan/unbalanced `”`/`“`, curly quotes wrapping introducers/meta-tokens/paraphrases/`implicit_allusion`, mid-word quote (`ש”תבעל`), `¶` sub-segment split severing a quote introducer (`שאמרו\n\n”יפה שעה`), or stray indirect-question `?`.
- **`B15` Broken Citation Chains & Garbled Angle Labels**: `cited_via` pointing to Tier 5+ Acharonim, backward commentary inversion, cross-block stealing, or folded/truncated `angle_label_he` (e.g., `תירוצימ`).
- **`B16` Term Gloss (`glosses_he`) & `rashei_tevos` Plausibility Defects**: Glosses mirroring or overlapping `rashei_tevos` abbreviations, explaining plain/obvious Hebrew, repeating a gloss within the same maamar, naming a source inside a gloss without linking it, or offset-shifted/implausible `segments[].rashei_tevos` expansions whose initials or 1-/2-letter proclitic gematria contradict `abbr` (`is_plausible_rt_expansion`).

### C. Parallels & Expounders Insightfulness & New Angles (`C17–C22`)
- **`C17` Quote-Only / Non-Additive Parallel**: Merely re-quotes an already-cited Midrash, Gemara, or verse without adding original reasoning, mechanism, or application.
- **`C18` Superficial Keyword Echo / Off-Topic Parallel**: Shares a surface word or generic topic without illuminating the maamar's actual *kushya* or *yesod*.
- **`C19` Redundant / Repetitive Parallel or Expounder**: Multiple parallels or expounders in the same maamar repeat the same point or angle instead of broadening perspective.
- **`C20` Weak, Generic, or Inaccurate Annotation Framing**: `footnote_he`, `guided_question_he`, or `short_note_he` fails to state *what new angle* the parallel adds, misrepresents `target_excerpt_he`, assigns a wrong `relationship` (e.g., `lineage_root` on a later/contemporary work), or cites *Sefat Emet*/*Shem MiShmuel* by chapter index instead of Hebrew year.
- **`C21` Miscalibrated Tier (`iyun` vs `ayen_od`)**: Marginal supplementary note promoted to Tier 1 `iyun`, or genuinely deep structural parallel buried in Tier 2 `ayen_od`.
- **`C22` Citation Clutter vs. Helpfulness Balance**: Excessive low-value linking around trivial background phrases versus genuinely helpful scholarly connections for a learner studying the *maamar*.

---

## Step 4 — Parallel Frontier-Model Fan-Out (`Model: "inherit"`)

Dispatch read-only `research` subagents pinned to **`Model: "inherit"`** (never `flash`, because primary-source precedence, subtle Chassidic relevance, and parallel insightfulness require deep Rabbinic Hebrew judgment). Launch one subagent per packet in a **single turn**, paired with one conditional watchdog timer:

```text
schedule(DurationSeconds=360, TimerCondition="any", Prompt="Watchdog: check citation-review subagents")
```

### Reusable Reviewer Prompt Template

```text
You are a senior Rabbinic Hebrew & Chassidic scholarship reviewer auditing a pre-rendered Shem MiShmuel review packet for citation quality, highlighted-span accuracy, editorial punctuation, redundancies/inconsistencies, expounders, and parallel insightfulness.

Assigned packet (read ONLY this single file; do NOT read scripts/, schema/, data/, or local_db/; never spawn nested subagents or background commands):
- `<ABS_PACKET_PATH>`

Packet markup legend:
- `¶[n]` = editorial sub-segment break
- `⟦C1: ... :C1⟧` = exact `source_anchor` bounds relative to editorial `”`/`“` quotes (and `⟦C1.1:...⟧` for `extra_anchors`, `⟦S1:...⟧` for `self_refs`)
- `«...»` = `quote_spans` highlighted inside `canonical_excerpt_he`
- `⟪...⟫` = `diyuk_span` highlighted inside `canonical_excerpt_he`

Score EVERY maamar in your packet on a 0-4 scale:
- A1 Relevance & Helpfulness (0-4)
- A2 Sourcing & Authority Fidelity (0-4)
- A3 Anchor, Highlight & Wording Alignment (0-4)
- A4 Completeness & Non-Redundancy (0-4)
- B1 Parallel/Expounder Insightfulness & New Angle (0-4, or N/A if none)
- B2 Parallel/Expounder Annotation Accuracy & Framing (0-4, or N/A if none)
Health Bands (avg of scored dims): 3.6-4.0 Publication-Grade | 3.0-3.5 Solid | 2.3-2.9 Targeted Remediation | <2.3 Systemic Defect.
Severity: P0 Critical | P1 Major | P2 Moderate | P3 Polish.

Apply the 22-point past-complaint checklist:
A1 irrelevant/off-topic | A2 unworthy prose/glue | A3 secondary/Acharon hijack over primary source | A4 homonym/wrong-author collision | A5 wrong witness/rare word missing | A6 missing explicit/inner/vague/self-ref | A7 post-1926 anachronism | A8 broken/imprecise Hebrew ref (missing Hilchot, 1-indexed Bavli, Otzaria chunk ID, Sefat Emet/Shem MiShmuel chapter index instead of Hebrew year) | A9 anaphoric Zohar missing [...] referent or mis-centered/stub excerpt
B10 anchor too long/short/introducer/tail/mid-word/unbalanced bracket | B11 span hole/split/crossing/tail-swallow | B12 duplicate/concept over-link/intra-maamar split/witness mismatch | B13 wrong/missing/overwide quote_spans or diyuk_span or false girsa boilerplate | B14 orphan/misplaced curly quote or split-after-introducer or weird ? | B15 Tier5+ cited_via/inverted chain/garbled angle_label_he | B16 gloss mirroring/overlapping RT or obvious/duplicate
C17 quote-only non-additive parallel | C18 superficial keyword echo | C19 redundant parallel/expounder angle | C20 weak/generic/inaccurate footnote/guided_q/wrong relationship/non-year SE/SM ref | C21 miscalibrated iyun/ayen_od tier | C22 clutter vs helpfulness imbalance

Return strictly these 4 concise Markdown sections:
1. **Per-Maamar Scorecard**: `maamar_id | A1 | A2 | A3 | A4 | B1 | B2 | Avg | Band | P0/P1/P2/P3`
2. **Verified Defects**: `maamar_id | seg | target_id | sev | checklist | exact_text_or_span | defect | suggested_fix` (cite exact text from the packet; distinguish genuine bugs from minor P3 polish; do NOT invent offsets or defects not visible in the packet).
3. **Parallels & Expounders Audit**: `maamar_id | id | tier | B1 | B2 | verdict (Keep/Demote/Rewrite/Remove) | new_angle_or_flaw` (audit EVERY parallel P1..Pn and any questionable expounder).
4. **Top 3 Systemic Patterns**: 3 crisp bullets naming the highest-leverage pipeline/data improvements you saw.
```

---

## Step 5 — Programmatic Verification, Corpus Quantification & Follow-Up

1. **Verify before reporting**: Spot-check reported `P0`/`P1` defects programmatically against the underlying `data/maamarim/**/*.json` shards so zero hallucinated findings reach the report.
2. **Quantify corpus-wide**: For every newly discovered recurring class (`>= 2` occurrences in sample), run a read-only scan across all shards in `data/maamarim/**/*.json` to measure true corpus prevalence.
3. **Stop-the-Line escalation**: If any sampled maamar falls into `< 2.3` Systemic Defect or multiple `P0` defects share one root cause, pause imports per `AGENTS.md` Rule 3, fix the systemic pipeline rule/registry/learning store + add regression tests in `tests/python/`, run the full `uv` verification suite, and re-audit those exact maamarim via `--maamar-ids`.
4. **Cross-reference related tools**:
   - Nikud audit skill: [shem-mishmuel-nikud-review](../shem-mishmuel-nikud-review/SKILL.md)
   - User-report ingestion & never-forget canaries: [ingest_user_report.py](../../../scripts/ingest_user_report.py)
   - Engineering Fixes Knowledge Base: [INDEX.md](../../../docs/engineering-fixes/INDEX.md)
