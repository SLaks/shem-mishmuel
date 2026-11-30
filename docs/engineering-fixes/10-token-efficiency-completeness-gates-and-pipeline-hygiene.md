# 10 — Token Economics, Completeness Gates & Pipeline Hygiene

- **Category**: Token Economics, Pipeline Safeguards & Engineering Workflow
- **Key Files**: [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py), [build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py), [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py), [validate_data.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/validate_data.py), [AGENTS.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/AGENTS.md)
- **Primary Commits**: `12d8157`, `3a77d9a`, `92fcd94`, `72a4388`

---

## Summary

Scaling grounded authoring and verification across `96` discourses (`635` segments) and arbitrary future *parsha*/*moed* ranges on local hardware with zero paid cloud APIs required both **token-cost engineering** (`-71.0%` authoring batch bytes / `~78%` fewer BPE tokens via *nikud* stripping, single-read `< 46,080`-byte packets, IAF co-citation gating, and zero-offset-token wire formats) and **hard completeness & schema guardrails** (`verify_stage_outputs.py` 6-stage gates covering `ingest`, `author`, `blind`, `vague-author`, `vague-blind`, and `post-merge --require-vague-pass`, non-destructive `--run-dir`-scoped merges across both core authoring and Step 6B/6C citation/vague pipelines, persistent `pipeline_issues.jsonl` logging, strict `additionalProperties: false` compliance, separate logic-vs-data Git commits, and Windows PowerShell 5.1 quoting hygiene).

---

## Details

### The Problem & Real-World Failure Example

1. **Unicode *Nikud* BPE Bloat & `read_file` Multi-Turn Billing**: Every Hebrew vowel/cantillation mark (`U+0591..U+05C7`) tokenizes as a separate BPE token (`2.5x–3x` token inflation), pushing `96`-discourse packets to `3.40 MB`, while `> 46,080`-byte files forced multiple paginated `read_file` turns that re-billed conversation history on every call.
2. **Ubiquitous Co-Citation Flooding & Topic Fragmentation**: Common verses (`Shabbat 21b:11`, `Genesis 37:1`) connected to hundreds of Chassidic pieces, wasting parallel verification tokens on generic analogies, while parallel authoring agents coined `268/270` singleton topic names.
3. **Destructive Rebuilds, Silent Missing Batches & Schema Drift**: Early `shutil.rmtree` wiped existing shards; crashed subagents silently turned missing verdicts into `"rejected"`; and writing an un-schematized summary field (`vs["total_citations"]` in `manifest.json`) tripped Draft 2020-12 `"additionalProperties": false` validation.
4. **Windows PowerShell 5.1 & Sandbox Quoting Failures**: Using Bash `&&` or unescaped double quotes inside inline `python -c` on PowerShell 5.1 caused syntax errors, while mixing large JSON shard diffs with Python edits polluted Git history.

### Root Cause

- Naive LLM workflows push formatting, offset math, vocalization, and raw HTML into context windows instead of handling deterministic work in Python/SQLite and enforcing automated completeness/retry boundaries between stages.

### The Clever Fix

1. **Zero-Quality-Loss Token Engineering** ([build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py), [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py)):
   - **Strip Unused *Nikud* & *Rashei Tevos* from Worker Packets**: Reduced authoring packet size across `96` discourses from `3,400,037` bytes to `987,839` bytes (`-71.0%`), cutting BPE tokens ~78%.
   - **Single-Read Packet Caps**: Author batches stay `<= 38 KB` and blind batches stay `<= 35 KB` (strictly under `read_file`'s `46,080`-byte truncation threshold), guaranteeing 1-read + 1-response execution per worker.
   - **Inverse Anchor Frequency (IAF) * TF-IDF Gate**: Weights co-citations by `log(1 + N / df_anchor)` so ubiquitous verses are down-weighted and `0–3` high-precision candidates replace fixed `4`-item padding (`-60%+` parallel waste).
   - **Compact Wire Keys & Zero-Offset Clause Weaves**: Subagents emit short keys (`id`, `hdr`, `s`, `r`, `b`, `w`) and prefix anchors `w: [["anchor", "biur"], ...]`; Python resolves exact byte offsets (`resolve_clause_weave`), groups topics (`CANONICAL_CONCEPT_ROOTS`), propagates `שנת תרע"...` years across undated Sefaria chapters, and merges new sections non-destructively into all `6` Chumash/Moed volumes.
2. **6-Stage Completeness, Auto-Retry & Investigation Logging** ([verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py)):
   - `--stage ingest`: Ensures `>= 90%` vocalizable words pointed (`retry_ingest.json`, `exit 2`).
   - `--stage author`: Checks all `maamar_id`s, unpointed headers, non-blank `mavo`/`biur_he != source_raw`, monotonic clause weaves, and candidate whitelist (`retry_author_batches/`, `exit 2`).
   - `--stage blind`: Checks all `blind_id`s (`2,484/2,484`) have non-blank claims and valid enums before assembly (`retry_blind_batches/`, `exit 2`).
   - `--stage vague-author` & `--stage vague-blind`: Enforces 100% completion of Step 6B vague-attribution resolution and blind Canary verification inside `--run-dir` (`retry_vague_author_batches/`, `retry_vague_blind_batches/`, `exit 2`), while `prepare_citation_batches.py`, `verify_and_resolve_extractions.py`, `prepare_citation_blind_batches.py`, `merge_extracted_citations.py`, and `merge_vague_citations.py` accept `--run-dir` for non-destructive per-range updates.
   - `--stage post-merge`: Logs non-blocking scholarly items (`rejected_sefaria_autolink`, `girsa_variant_detected`, `external_or_unconfirmed_source`, `unmatched_citation_cue`, `unresolved_vague_cue`, `low_nikud_segment`, `unexpanded_rashei_tevos`) into `local_db/logs/pipeline_issues.jsonl` and `INVESTIGATION_SUMMARY.md`, and fails (`exit 2`) with `--require-vague-pass` if a run has uncovered vague cues without Step 6B artifacts.
3. **Schema Hygiene, Separated Commits & Shell Discipline** ([merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py), [AGENTS.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/AGENTS.md)):
   - Keep `manifest.json` `verification_summary` strictly compliant with Draft 2020-12 `"additionalProperties": false` (`vs.pop("total_citations", None)`).
   - Enforce `AGENTS.md` Rule 2 (never mix `scripts/`/`schema/`/`web/`/`docs/` changes with `data/`/`local_db/` diffs in one Git commit) and run multi-line Python helpers from standalone `.py` files on Windows PowerShell 5.1 rather than passing embedded double quotes inside `python -c`.

### Key Scripts, Functions & Data Artifacts

- [.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py) — 4-stage completeness, retry-chunk emitter, and investigation log builder.
- [.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py) — Nikud-stripped `<= 38 KB` packet builder with IAF * TF-IDF gating.
- [.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py) — Non-destructive multi-section assembler, `resolve_clause_weave()`, and `CANONICAL_CONCEPT_ROOTS`.
- [local_db/logs/INVESTIGATION_SUMMARY.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/logs/INVESTIGATION_SUMMARY.md) & [local_db/logs/pipeline_issues.jsonl](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/logs/pipeline_issues.jsonl) — Persistent scholarly follow-up audit trail.

### Verification & Regression Gates

- `python scripts/validate_data.py` validates all `7` Draft 2020-12 schemas (`additionalProperties: false`), `96` shards, `2,796` citations, `5,737` acronyms, `3,820` audits, and `100.00%` nikud coverage (`exit 0`).
- `verify_stage_outputs.py` (`ingest`, `author`, `blind`, `post-merge`) blocks incomplete merges deterministically (`exit 2`).
