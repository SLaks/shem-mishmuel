---
name: shem-mishmuel-pipeline
description: End-to-end token-efficient data assembly, multi-maamar chapter splitting, Rabbinic vocalization, local Sefaria + Dense E5 hybrid retrieval, stateless Context-Free Verification (Blind Mashgiach), automatic missing/blank retry gating, failure logging, and incremental JSON shard merging for arbitrary ranges of Shem MiShmuel (any Parsha, Chumash, Arba Parshiyos, Moed, year filter, or chapter slice). Activate this skill whenever the user asks to add, assemble, vocalize, elucidate, index, or verify new sections or ranges of Shem MiShmuel.
---

# Shem MiShmuel Assembly & Verification Pipeline (v2.0 Option C)

All corpus shards use `schema_version: "2.0.0"` under the Option C editorial model (coherent single-discourse maamarim, unpointed per-paragraph marginal `step_he` summaries alongside primary source text, surgical phrase `glosses_he`, zero verbose `biur_he` paraphrase prose, and Two-Tier 9-stream parallels).

## End-to-End Execution Workflow

### Step 1: Resolve Target Range (`resolve_range.py`)
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py "<user spec>" --run-id <run_id>
```
Outputs `local_db/runs/<run_id>/range_plan.json` across the 68 canonical nodes and virtual slices (e.g., Arba Parshiyos).

### Step 2: Ingest Sefaria & Dicta Nikud (`ingest_range.py`) + Stage Gate
Fetch uncached chapter texts, Sefaria links, co-citations (using the expanded 95-work classical prefix whitelist), and Dicta Rabbinic Nakdan vocalizations with `enforce_exact_consonants`:
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py --plan local_db/runs/<run_id>/range_plan.json
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage ingest --run-dir local_db/runs/<run_id>
```
If exit code is 2, inspect `retry_ingest.json` and retry until exit code is 0.

### Step 2B: Multi-Maamar Chapter Splitting (`maamar_splitter.py`)
Sefaria chapters often bundle multiple distinct discourses under a single year header. Split multi-segment chapters cleanly into individual maamarim:
```powershell
python scripts/maamar_splitter.py --prepare-run --run-dir local_db/runs/<run_id>
```
Run `shem-author` workers (`<= 10` per wave) on `split_batches/sbatch_*.json` (`<= 35 KB`) writing `split_authored/sauthored_*.json`, then verify contiguous segment coverage:
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage split --run-dir local_db/runs/<run_id>
python scripts/maamar_splitter.py --apply-run --run-dir local_db/runs/<run_id>
```
*(For splitting existing shards in `data/maamarim/`, use `--prepare-existing`, `--verify-existing`, `--apply-existing`.)*

### Step 3: Build SQLite Hybrid Index, Dense E5 Search & Compact Option C Packets (`build_compact_packets.py`)
Ensure local Sefaria DB + dense E5 embeddings (`intfloat/multilingual-e5-small` float16 in `passage_embeddings`) are updated when adding new corpora:
```powershell
python scripts/expand_parallel_corpus.py --fetch    # BypassSandbox=true when network fetch needed
python scripts/semantic_embeddings.py --download-model  # BypassSandbox=true once
python scripts/expand_parallel_corpus.py --index
python scripts/semantic_embeddings.py --build
```
Generate `deterministic_packets.json`, `segment_tokens_index.json`, and compact `<= 38 KB` Option C authoring batches (`author_batches/batch_*.json`) using `split_units.json` and the 6-channel Dense+Hybrid parallel retriever:
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py --plan local_db/runs/<run_id>/range_plan.json
```

### Step 4: Unified Option C Single-Pass Authoring (`shem-author`) + Author Gate
Read `.agents/skills/shem-mishmuel-pipeline/references/compact-wire-spec.md` and `local_db/AUTHOR_SPEC.md`. Dispatch `shem-author` subagent waves (`<= 10` workers per wave; max 1 batch per worker; every input batch `<= 38 KB` fits in 1 `read_file` call).
- Workers produce `authored/authored_XX.json` containing:
  - Concise Hebrew `hdr`, `mavo` (`sum`, `k` kushyos, `yesod`, `avodah`), `tops` topics.
  - Per-segment `step` (4-12 unpointed Hebrew words), `sub_steps` matching every paragraph split (`splits` / `sub_segments`), and `0-2` surgical Rashi-style `gl` term glosses.
  - Two-Tier parallel selections (`1-4` Tier 1 `iyun` cards with `gq`, `1-6` Tier 2 `ayen_od` pills with `note`) grounded exclusively to `c_pars[].cid` / `sref`.
  - ZERO `b` (`biur_he`) or `w` (`elucidation_woven_he`) fields.
- Verify completeness before proceeding:
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage author --run-dir local_db/runs/<run_id>
```
If exit code is 2, process `retry_author_batches/retry_batch_*.json` into `authored/authored_retry_*.json` until exit 0.

### Step 5: Stateless Blind Verification (`blind-mashgiach`) + Blind Gate
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py --run-dir local_db/runs/<run_id>
```
Dispatch fresh stateless read-only `blind-mashgiach` workers (`<= 10` per wave) over `blind_batches/blind_*.json` (`<= 36 KB`), containing strictly nikud-stripped source & target passages plus `>= 12%` multi-stream Canary Decoys. Gate before merge:
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage blind --run-dir local_db/runs/<run_id>
```
Canary Decoy false-accept rate MUST remain strictly `< 3%` or merge aborts.

### Step 6: Incremental Merge (`assemble_and_merge.py`) & Post-Merge Steps (6B & 6C)
```powershell
python .agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py --run-dir local_db/runs/<run_id>
```
Then execute Step 6B vague-attribution resolution & Step 6C external-source resolution scoped to `--run-dir`:
```powershell
python scripts/extract_vague_refs.py --run-dir local_db/runs/<run_id>
python scripts/fetch_vague_sefaria_candidates.py --run-dir local_db/runs/<run_id>
python scripts/select_and_prepare_vague_blind.py --run-dir local_db/runs/<run_id> --prepare-author-batches
# Run shem-author -> prepare blind batches -> run blind-mashgiach -> merge
python scripts/select_and_prepare_vague_blind.py --run-dir local_db/runs/<run_id> --build-blind-batches
python scripts/merge_vague_citations.py --run-dir local_db/runs/<run_id>
python scripts/external_source_resolver.py --apply --run-dir local_db/runs/<run_id>
python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage post-merge --run-dir local_db/runs/<run_id> --require-vague-pass
```

### Step 7: End-to-End Validation
Run the deterministic schema, consonant, nikud (`>= 97%`), per-paragraph `step_he`, Two-Tier parallel, and cross-index gates plus docs check:
```powershell
python scripts/validate_data.py
python scripts/verify_docs.py
```

## Engineering Fixes Knowledge Base
Before modifying retrieval, vocalization, splitting, or UI code, consult `docs/engineering-fixes/INDEX.md` ([Engineering Fixes Index](../../../../docs/engineering-fixes/INDEX.md)) for architectural decisions and regression safeguards.

