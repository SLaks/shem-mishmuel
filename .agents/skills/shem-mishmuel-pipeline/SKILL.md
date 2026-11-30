---
name: shem-mishmuel-pipeline
description: >-
  End-to-end token-efficient data assembly, Rabbinic vocalization, local Sefaria
  hybrid retrieval, stateless Context-Free Verification (Blind Mashgiach),
  automatic missing/blank retry gating, failure logging, and incremental JSON
  shard merging for arbitrary ranges of Shem MiShmuel (any Parsha, Chumash,
  Arba Parshiyos, Moed, year filter, or chapter slice). Activate this skill
  whenever the user asks to add, assemble, vocalize, elucidate, index, or verify
  new sections or ranges of Shem MiShmuel.
---

# Shem MiShmuel Range Assembly Pipeline

This skill executes the verified, token-optimized pipeline to ingest, vocalize, elucidate, blind-verify, retry any incomplete items, log scholarly anomalies, merge **any arbitrary range of *Shem MiShmuel*** into `data/`, and commit code vs. data separately to Git.

## Core Invariants & Rules

1. **Zero Paid Cloud APIs**: Use only local Python + `local_db/sefaria.sqlite` (SQLite FTS5 + Inverse-Anchor-Frequency Co-Citation + TF-IDF) + public Sefaria/Dicta endpoints + Antigravity subagents (`shem-author` and `blind-mashgiach`).
2. **Never Send `source_nikud` or `rashei_tevos` to Subagents**: Unicode vowel/cantillation marks (`U+0591..U+05C7`) inflate LLM BPE token counts by 2.5x–3x. All authoring and blind-verification packets carry unpointed text only; `assemble_and_merge.py` merges vocalized `source_nikud` and grammar-aware `rashei_tevos` (via [rashei_tevos_resolver.py](../../../scripts/rashei_tevos_resolver.py) and `local_db/rashei_tevos_contextual_overrides.json`) deterministically at 0 LLM tokens. Every non-exempt acronym and mandatory *geresh* abbreviation must have a single-sense expansion with zero lazy slashes or corrupt prefixes (`validate_data.py` + `verify_stage_outputs.py` gate).
3. **Single-Read Packet Sizing (`<= 38 KB`)**: Keep every authoring batch `<= 38,000` bytes and blind batch `<= 36,000` bytes so each subagent reads its input in **1 single `read_file` call** without 46,080-byte pagination or multi-turn context re-billing.
4. **Mandatory Completeness Gates & Retry Loops (`verify_stage_outputs.py`)**: Never allow missing `maamar_id`s, blank/short fields, `biur_he == source_raw` copy-paste fallbacks, unvocalized Nakdan fallbacks, or missing `blind_id` verdicts to pass silently. Always run `verify_stage_outputs.py` after `ingest`, `author`, `blind`, and `post-merge`. Whenever exit code is `2`, re-run only the generated `retry_*` batch(es) until exit code is `0`.
5. **Strict Context Isolation & `< 3%` Canary Decoy Gate**: `blind-mashgiach` is read-only and sees **only** its assigned `blind_XX.json` file. Every run injects `>= 5%` negative Canary Decoys (`max(2, round(0.05 * N))`), and `assemble_and_merge.py` aborts if decoy false-acceptance exceeds `3%`.
6. **Incremental Non-Destructive Merging & Separate Git Commits**: Never delete existing `data/maamarim/<other_section>/` shards. Commit any code/script/skill/doc changes and `data/` + `local_db/logs/` changes in **separate Git commits** with detailed commit messages. Keep all documentation in plain English text.

---

## Step-by-Step Workflow

### Step 1: Resolve Target Range into a Run Plan

Parse any user-requested range (Parsha, comma-separated Parshiyos, Chumash `volume:<id>`, Moed, virtual liturgical slice like `Arba Parshiyos` / `Shekalim` / `Zachor` / `Parah` / `HaChodesh` / `Shabbat HaGadol`, chapter slice `Bereshit:1-5`, or `--years 5671-5678`) using [resolve_range.py](./scripts/resolve_range.py) (see [sefaria-range-catalog.md](./references/sefaria-range-catalog.md)):

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "<RANGE_SPEC>" --run-id "<RUN_SLUG>"
```

### Step 2: Fetch Uncached Sefaria Texts, Co-Citations & Rabbinic *Nikud* (+ Retry Gate)

Run [ingest_range.py](./scripts/ingest_range.py) (re-run this single step with `BypassSandbox: true` if network access is blocked in the sandbox; run Steps 3–7 inside the sandbox). It sends `"keepktivmale": true` to Dicta's Rabbinic Nakdan API, expands Rabbinic *geresh* stems, consults `local_db/rabbinic_nikud_overrides.json`, and projects vowels via [nikud_aligner.py](../../../scripts/nikud_aligner.py) onto exact consonants (`>= 97%` corpus vocalizable-word coverage):

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py --plan local_db/runs/<RUN_SLUG>/range_plan.json
```

Immediately run the **Ingest Completeness Gate** ([verify_stage_outputs.py](./scripts/verify_stage_outputs.py)):

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage ingest --run-dir local_db/runs/<RUN_SLUG>
```

If exit code is `2` (missing cache, `< 90%` segment vocalization ratio, or unvocalized Dicta Nakdan fallback recorded in `retry_ingest.json`), re-run `ingest_range.py` until `--stage ingest` exits `0`. For corpus-wide 4-layer *nikud* and homograph repairs, use [repair_nikud_and_homographs.py](../../../scripts/repair_nikud_and_homographs.py).

### Step 3: Update Local Hybrid SQLite DB & Build Compact Authoring Batches

Run [build_compact_packets.py](./scripts/build_compact_packets.py) in the sandbox:

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py --plan local_db/runs/<RUN_SLUG>/range_plan.json
```

This updates `local_db/sefaria.sqlite` (ingesting full 39-book Tanach and cached `cited_refs`, populating `segments.he_ref` and `seg_he_refs` via [hebrew_ref_resolver.py](../../../scripts/hebrew_ref_resolver.py), and filtering out blacklisted non-classical/modern works), runs stateful year propagation, grounds citations via cue-partitioned zone matching ([citation_zone_matcher.py](../../../scripts/citation_zone_matcher.py)) across 3 tiers (`Sefaria links` -> `Local FTS5 4-gram` across all segments -> `Explicit External Citation Detector` for `○` circle markers), filters Chassidic/Maharal parallels via `IAF * RRF + TF-IDF >= threshold` (`0–3` high-precision candidates), and writes nikud-free batches `author_batches/batch_XX.json` (`<= 38 KB`). For on-demand Tanach and cited reference fetching, see [fetch_tanach_and_refs.py](../../../scripts/fetch_tanach_and_refs.py).

### Step 4: Parallel Single-Pass Authoring (`shem-author`) + Author Completeness Retry Gate

1. Spawn one `shem-author` subagent per `batch_XX.json` in parallel (defining `shem-author` first if in a fresh conversation; see [compact-wire-spec.md](./references/compact-wire-spec.md)), writing `local_db/runs/<RUN_SLUG>/authored/authored_XX.json`.
2. Once all subagents complete, run the **Author Completeness & Non-Blank Gate**:

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage author --run-dir local_db/runs/<RUN_SLUG>
```

   - Checks that **100%** of `maamar_id`s and segments `1..N` are present, headers are unpointed and non-blank, `mavo` summaries/yesod/avodah/kushyos/topics are non-blank, `biur_he != source_raw`, clause-weave anchors (`w`) align monotonically, and zero parallel `sref`s are hallucinated.
   - If exit code is `2`, spawn `shem-author` ONLY on `local_db/runs/<RUN_SLUG>/retry_author_batches/retry_batch_*.json` (writing `authored/authored_retry_XX.json`) and re-run `--stage author` until exit code is `0`.

### Step 5: Context-Stripped Blind Verification (`blind-mashgiach`) + Blind Completeness Retry Gate

1. Build nikud/taamim-stripped, passage-deduplicated blind chunks (`<= 36 KB` + `>= 5%` Canary Decoys) via [prepare_blind_batches.py](./scripts/prepare_blind_batches.py):

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py --run-dir local_db/runs/<RUN_SLUG>
```

2. Spawn one read-only `blind-mashgiach` subagent per `blind_XX.json` in parallel (reading **only** its assigned `blind_XX.json`) and save returned JSON arrays to `local_db/runs/<RUN_SLUG>/blind_verdicts/verdicts_XX.json`.
3. Run the **Blind Verdict Completeness Gate**:

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage blind --run-dir local_db/runs/<RUN_SLUG>
```

   - Ensures **100%** of `blind_id`s exist with non-blank independent source/target claims and valid scorecards (never silently defaulting missing chunks to `"rejected"`).
   - If exit code is `2`, run `blind-mashgiach` ONLY on `local_db/runs/<RUN_SLUG>/retry_blind_batches/retry_blind_*.json`, save `verdicts_retry_XX.json`, and re-run `--stage blind` until exit code is `0`.

### Step 6: Incremental Corpus Merge, Schema Validation & Investigation Log Scan

Run [assemble_and_merge.py](./scripts/assemble_and_merge.py), [validate_data.py](../../../scripts/validate_data.py), and the post-merge investigation scanner in the sandbox:

```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py --run-dir local_db/runs/<RUN_SLUG>
python scripts/validate_data.py
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage post-merge
```

Verify:
- Canary Decoy false-acceptance rate is `<= 3%`.
- `ALL CHECKS PASSED!` is printed by `scripts/validate_data.py` (including 100% acronym and mandatory *geresh* completeness, `0` lazy slashes, `>= 97%` vocalizable word coverage, and 100% complete Rabbinic Hebrew `display_ref_he` hierarchy with zero English ASCII letters or blacklisted non-classical FTS leaks).
- For corpus-wide *rashei tevos* and *geresh* audits or contextual batch disambiguation (`local_db/rashei_tevos_contextual_overrides.json`), use [repair_rashei_tevos.py](../../../scripts/repair_rashei_tevos.py) (`--audit`, `--prepare-batches`, `--apply`).
- For zero-token `display_ref_he` repair across Sefaria shards, `local_db/sefaria.sqlite`, and `data/indexes/sources.json`, use [repair_citation_labels.py](../../../scripts/repair_citation_labels.py).
- Non-blocking scholarly follow-up items (unmatched cues, unresolved vague references, `○` external sources, rejected upstream Sefaria links, *girsa* variants, low-nikud segments, unexpanded *rashei tevos*) are logged to `local_db/logs/pipeline_issues.jsonl` and summarized in `local_db/logs/INVESTIGATION_SUMMARY.md`.

### Step 6B: Resolving Vague Attributions (`בספרים`, `חכמי האמת`, `האריז"ל`, `המקובלים`, `המפרשים`)

Whenever segments contain unspecific attributions (`חכמי האמת`, `המקובלים`, `האריז"ל`, `בספרים`, `בספה"ק`, `המפרשים`, `קושית הראשונים/האחרונים`):
1. Run `python scripts/extract_vague_refs.py` to locate uncovered vague attributions with clause-bounded anchors.
2. Run `python scripts/fetch_vague_sefaria_candidates.py` (with `BypassSandbox: true` if network access is needed) to query Sefaria index trees (`/api/v2/raw/index/`) and `/api/search-wrapper` across Kitvei HaArizal, Zohar/Kabbalah, Halacha/Poskim, Rishonim, Maharal, and Chassidus.
3. Pair each vague cue with its best Sefaria candidate and verify every match through context-isolated `blind-mashgiach` batches (`<= 35 KB` each, `>= 10%` Canary Decoys).
4. Merge accepted citations (`attribution_note_he` + complete Sefaria Hebrew hierarchy in `display_ref_he`) into `data/` via `python scripts/merge_vague_citations.py` and re-run `validate_data.py` + `verify_stage_outputs.py --stage post-merge`.

### Step 7: Separate Git Commits (Logic vs. Data)

Always commit changes in separate, well-documented Git commits:
1. If any scripts, schemas, web UI files, skills, or docs changed: update the relevant notes in `docs/engineering-fixes/` and `docs/engineering-fixes/INDEX.md` whenever you add or refine a fix, safeguard, or resolver behavior, run `python scripts/verify_docs.py`, and stage/commit **only** code/logic/doc paths first with a detailed commit message.
2. Stage `data/` and `local_db/logs/` (plus any persisted `local_db/authored/` or `blind_verdicts/`) in a **separate data commit** with a detailed commit message summarizing the newly assembled range, discourse/segment counts, and verification metrics.
