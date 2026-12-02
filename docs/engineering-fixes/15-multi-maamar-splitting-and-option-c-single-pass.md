# 15 — Multi-Maamar Chapter Splitting & Option C Single-Pass Marginal Glosses

## Summary

Divides multi-discourse Sefaria year/date chapters (where multiple independent *maamarim* were bundled under a single Sefaria chapter node) into cohesive individual discourses via [maamar_splitter.py](../../scripts/maamar_splitter.py), expanding *Parshas Vayeshev* and *Chanukah* from `96` raw chapters (`15` + `81`) into `159` standalone discourses (`57` *Vayeshev* + `102` *Chanukah*, `0` orphan files). Concurrently implements the Option C single-pass editorial simplification: removes verbose redundant `biur_he`, `elucidation_woven_he`, `b_sents`, and `sub_segments[].biur_he` fields (`0` remaining across all `159` shards) and replaces them with concise unpointed Hebrew marginal glosses (`step_he`, `4`–`12` words on all `539/539` body segments and all `955/955` lockstep `sub_segments` across `228` split segments) plus optional surgical phrase glosses (`glosses_he`, initially `658` and subsequently tightened to `477` non-obvious glosses in [Note 19](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md)), rendered in the web UI as RTL side-margin eyebrows (`>= 960px`) or inline paragraph eyebrows (`< 960px`) that hide cleanly in Pure Mode and veil in *Kinyan* Mode.

---

## Details

### 1. Problem & Motivation

- **Bundled Sefaria Chapter Nodes**: In Sefaria's *Shem MiShmuel* edition, a single year/date chapter often contains multiple independent discourses (e.g., *Vayeshev 5671* holds `8` separate *maamarim*; *Chanukah 5673* splits into `12`). Treating an entire Sefaria chapter as one giant JSON shard produced overlong *Mavo* maps, diluted topic clustering, and hid individual teachings behind one umbrella title.
- **Redundant Paragraph-Level Rewrites (`biur_he`)**: Full sentence-by-sentence paraphrases (`biur_he`) alongside every `sub_segment` nearly doubled reading length and authoring token spend without improving comprehension of clear Rabbinic Hebrew prose—whereas readers actually need a fast structural breadcrumb (`step_he`) to track the *mahalakh* alongside targeted micro-glosses (`glosses_he`) only on cryptic Kabbalistic, Aramaic, or Halachic idioms.

### 2. Two-Workflow Multi-Maamar Chapter Splitter ([maamar_splitter.py](../../scripts/maamar_splitter.py))

- **Future Pipeline Ranges (`--prepare-run`, `--verify-run`, `--apply-run`)**: Reads `range_plan.json` and Sefaria raw/nakdan caches, resolves single-body-segment chapters deterministically at `0` LLM tokens, packs multi-segment chapters into compact `split_batches/sbatch_XX.json` (`<= 35 KB`), verifies contiguous non-overlapping segment boundaries (`--verify-run`, exit code `2` + retry batches on any gap), and emits `split_units.json` fed directly into [build_compact_packets.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py).
- **Lossless Existing-Corpus Migration (`--prepare-existing`, `--verify-existing`, `--apply-existing`)**: Splits existing multi-discourse shards (`chanukah-5671` -> `-01`..`-06`, `vayeshev-5671` -> `-01`..`-08`, etc.) without mutating a single consonant of `source_nikud` (`76,231/76,231` = `100.00%` vocalizable coverage preserved), remapping all `5,737` `rashei_tevos` offsets, `rashei_tevos_contextual_overrides.json`, `2,796` `citations[]`, `7,327` `editorial.punct_edits`, `955` `editorial.sub_segments`, and `24` thematic pathway references in `data/themes.json`, then producing compact Option C authoring packets (`<= 38 KB`).
- **Chapter Sibling Continuity ([assemble_and_merge.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py), [toc.schema.json](../../schema/toc.schema.json))**: Records `source_chapter_ref`, `sequence_in_year`, `sequence_in_chapter`, and `chapter_total_maamarim` on split discourses and indexes sibling navigation links directly in `data/toc.json`.

### 3. Option C Single-Pass Marginal Gloss Schema & Pipeline Updates

- **Schema & Compact Wire Migration ([maamar.schema.json](../../schema/maamar.schema.json), [compact-wire-spec.md](../../.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md), [AUTHOR_SPEC.md](../../local_db/AUTHOR_SPEC.md))**: Replaced `biur_he`, `elucidation_woven_he`, `b_sents`, and `sub_segments[].biur_he` with unpointed Hebrew `step_he` on both segment and `editorial.sub_segments[]` levels plus optional `glosses_he: [{phrase_he, gloss_he}]` (`0`–`2` per paragraph), enforced strictly by [validate_data.py](../../scripts/validate_data.py) and `--stage author` in [verify_stage_outputs.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py) (including normalized role-alias mapping and safe `rk` integer/index resolution during `--merge-option-c`).
- **UI Marginal Gloss Projection & Study Mode Integration ([app.js](../../web/app.js), [styles.css](../../web/styles.css))**:
  - Desktop (`>= 960px`): Renders `<aside class="para-margin-gloss" dir="rtl">` inside a dedicated side track alongside each paragraph/sub-paragraph without overlapping body text, paired with `.seg-glosses-strip` below segments carrying surgical phrase glosses.
  - Mobile (`<= 430px`): Stacks `.para-margin-gloss` cleanly as a compact eyebrow above its paragraph with zero horizontal overflow.
  - Mode responsiveness: Hidden completely in Pure Mode (`?mode=pure`, with per-segment reveal controls) and veiled behind active-recall controls in *Kinyan* Mode (`?mode=kinyan`).

### 4. Verification

- `python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage author --run-dir local_db/runs/split_existing_v2`: `AUTHOR CHECK PASSED: All 159 maamar(im) complete with zero blank, missing, or hallucinated fields.`
- `python scripts/validate_data.py`: `ALL CHECKS PASSED!` (`159` shards, `539/539` body segments + `955/955` sub-segments with `step_he`, `658` initial `glosses_he` -> `477` after [Note 19](./19-non-obvious-term-gloss-guardrail-and-anti-rt-mirroring.md), `0` legacy `biur_he`, `76,231/76,231` nikud coverage, `0` orphans against `data/toc.json`).
- Live desktop (`1440x900`) & mobile (`390x844`) browser QA confirmed sibling switcher navigation, margin/eyebrow gloss placement, Pure/Kinyan mode gating, and `0` console/network errors.
