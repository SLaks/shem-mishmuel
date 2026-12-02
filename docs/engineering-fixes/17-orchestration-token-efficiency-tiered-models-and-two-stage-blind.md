# 17 — Orchestration Token Efficiency, Model Tiering, Grouped Two-Stage Blind Verification & Pre-Filtering

- **Category**: Token Economics, Pipeline Safeguards & Engineering Workflow
- **Key Files**: [validate_batch.py](../../scripts/validate_batch.py), [collect_blind_verdicts.py](../../scripts/collect_blind_verdicts.py), [parallel_retriever.py](../../scripts/parallel_retriever.py), [maamar_splitter.py](../../scripts/maamar_splitter.py), [verify_stage_outputs.py](../../.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py), [subagent-prompts.md](../../.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md), [SKILL.md](../../.agents/skills/shem-mishmuel-pipeline/SKILL.md), [AGENTS.md](../../AGENTS.md)
- **Proposal Reference**: [token-efficiency.md](../proposals/token-efficiency.md)

---

## Summary

Full transcript telemetry across the `116`-agent *Vayeshev* & *Chanukah* rebuild (`408` main coordinator turns averaging `282,410` context tokens + `115` subagents) revealed that while all `147` batch files totaled only `4.69 MB`, six orchestration multipliers inflated usage to `~16.9M+` uncached input, `~128.9M+` cache reads, and `~5.74M` output tokens (including thinking). Eliminating those multipliers across code, skills, and workspace rules preserves full scholarly rigor while shrinking expected orchestration cost by an estimated `70–85%`: scoped-write `blind-mashgiach` (plus a `collect_blind_verdicts.py` transcript extractor fallback), cognitive model tiering (`flash` triage/split/`delta_gloss` vs. `inherit` synthesis/deep blind judge), a single-command `validate_batch.py` CLI paired with 3-turn anti-exploration golden prompts, grouped `24–30` pair blind packing with tiny-tail merging (`<= 44.8 KB`), calibrated pre-filtering in `parallel_retriever.py`, and session-split / zero-polling orchestration rules in `AGENTS.md` and `SKILL.md`.

---

## Details

### The Problem & Telemetry Diagnosis

1. **Read-Only Blind Triple-Output Tax**: Running `blind-mashgiach` with `EnableWriteTools: false` forced every verdict array (`626.5 KB` across `58` files) to be emitted in `send_message`, echoed verbatim in the final assistant turn (`~2.1M` uncached input + `~190K` output), and then re-typed into `pbverdict_*.json` by the main coordinator at `327K` average context (`232,592` output tokens = `29.8%` of all main output, plus `9.83M` cache reads).
2. **Unconstrained `thinking` on Mechanical & Triage Tasks**: All `114` non-browser subagents inherited the frontier reasoning model (`90–95%` internal thinking), burning `16K–56K` output tokens per batch even on chapter-boundary confirmation or rejecting obvious Canary Decoys.
3. **High-Context Coordinator Cache Misses & Polling Turns**: Mixing engineering (`118` turns) with subagent dispatch inside one `282K`-avg-context session caused `15` Plan/Execute cache invalidations (`2.26M` uncached input) and `5` long-wait TTL expirations (`2.23M` uncached input), while `78` wait/`schedule()`/poll turns (`19.1%` of main turns) burned `22.29M` cache reads and trickling `59` blind workers across `25` small turns multiplied context reads.
4. **Repo Scavenger Hunts & Inline Validator Crashes**: Without golden 1-item examples or a CLI validator, early author subagents spent `14–33` turns (`> 1.2M` cache reads) reading `scripts/`, `schema/`, and `data/`, then burned `1,500–2,500` tokens each writing inline PowerShell Python checks that often failed on quote escaping.
5. **38% Blind Rejection Tail & Tiny Orphan Batches**: `1,272` retrieved candidates yielded `622` authored parallels, of which `237` (`38%`) failed `blind-mashgiach`, while flat ungrouped blind packing stretched `710` items across `58` batches (`1–15` items/batch, ending with `1`-item `pbbatch_58.json`).

### Implemented Fixes

1. **Single-Command Batch Self-Validator (`scripts/validate_batch.py`)**:
   - Validates `split`, `option_c` (`full` & `delta_gloss`), `parallel`, `parallel_blind` (grouped & flat), `blind`, `vague_author`, and `vague_blind` outputs in one `~30`-token CLI call (`exit 0` / actionable `exit 1` errors).
   - Verified across all `147` existing `split_existing_v2` and `rich_parallels_v2` batch pairs (`145/147` clean pass; accurately isolated the `2` known unretried missing items `pb-0401` and `pb-0497` in `pbbatch_10.json` and `pbbatch_27.json`).
2. **Eliminated Verdict Re-Typing (`Option A` Scoped Write + `Option B` `scripts/collect_blind_verdicts.py`)**:
   - Default workflow grants `blind-mashgiach` scoped write permission to its single assigned verdict file (`pbverdict_*.json` / `verdicts_*.json`) with a 1-line `send_message` confirmation (`"Wrote <file> (<N> items)"`) and `"Done."`, keeping epistemic isolation intact via stateless context, `>= 12%` Canary Decoys, and strict `<IN_FILE>` read boundaries.
   - Added stdlib-only `scripts/collect_blind_verdicts.py` for strictly read-only runs: uses iterative `json.JSONDecoder().raw_decode` across `transcript.jsonl` + lazy `transcript_full.jsonl` fallback on `truncated_fields` so bundled `<SYSTEM_MESSAGE>` subagent replies are collected cleanly without coordinator re-typing.
3. **Model Tiering & Two-Stage Blind Verification (`parallel_retriever.py`, `maamar_splitter.py`, `verify_stage_outputs.py`)**:
   - `maamar_splitter.py --apply-existing` separates `batch_full_XX.json` (`Model: "inherit"`) from `batch_delta_XX.json` (`Model: "flash"`), and `verify_stage_outputs.py --stage author` preserves the split in `retry_batch_full_*` / `retry_batch_delta_*`.
   - `parallel_retriever.py --prepare-blind-stage2` + `verify_stage_outputs.py --stage parallel-blind-s1` add **Stage 1 (`flash`) triage**: scores all items + Stage 1 Canaries, enforces `< 3%` Stage 1 Canary FA gate, auto-rejects clear mismatches (`conceptual_depth <= 1` or `total <= 3`) into `parallel_blind_verdicts/pbverdict_s1_autoreject.json`, and packs surviving candidates (`total >= 4`, `cd >= 2`) plus fresh `>= 12%` Stage 2 Canaries into `parallel_blind_batches_s2/pbbatch_s2_*.json` for **Stage 2 (`inherit`) deep judging**. `cmd_merge` and `--stage parallel-blind` validate Canary FA `< 3%` independently on both stages.
4. **Grouped `24–30` Blind Packing & Tiny-Tail Merging**:
   - Upgraded `_write_compact_batches` (`parallel_retriever.py`), `prepare_blind_batches.py`, `build_compact_packets.py`, `select_and_prepare_vague_blind.py`, `maamar_splitter.py`, and `_pack_retry_batches` (`verify_stage_outputs.py`) to merge or evenly rebalance tiny tail batches while staying strictly `< 46,080` bytes (`<= 44.8 KB`).
   - `parallel_retriever.py --prepare-blind-batches` groups items by `(sm_ref, sm_txt)`, trims long passages at word boundaries (`sm_txt <= 650`, `tgt_txt <= 460` chars), injects Canaries directly into shared passage groups, and packs `24–30` items per batch (`<= 42 KB` / tail-merged `<= 44.8 KB`), cutting `710` items from `58` batches down to `~25` batches.
5. **Empirically Calibrated Candidate Pre-Filter (`parallel_retriever.py`)**:
   - Added length-invariant corpus stem IDF (`_build_corpus_stem_idf` normalized to `log(160)` scale) and `full_tokens` overlap gating before MMR selection (`--no-strict-prefilter` escape hatch): keeps anchor channels (dropping only weak single-source `cocite_iaf` `base < 7.0` with `idf_ov < 18` or `idf_ratio < 0.07`) while requiring non-anchor dense/BM25 candidates to pass `dense_cos >= 0.80` + `idf_ov >= 22.0` + `idf_ratio >= 0.10` (`idf_ov >= 28.0` for `intra_sm_bm25` + `intra_sm_dense`). On the `1,272`-candidate `rich_parallels_v2` pool, this drops `326` (`25.6%`) weak candidates (`267` unchosen, `49` rejected) with only `10/385` (`2.60%`) accepted loss.
6. **Golden 3-Turn Prompts & Workflow Rules (`AGENTS.md`, `SKILL.md`, `subagent-prompts.md`, `compact-wire-spec.md`, `AUTHOR_SPEC.md`)**:
   - Codified Session 1 (code/commit) vs. Session 2 (corpus orchestration), zero `schedule()` polling, `10–15` worker waves, `8–18` word claim / `<= 10` word reject-note caps, and 1-item golden templates banning repo exploration.

### Verification & Regression Gates

- `python scripts/validate_batch.py` verified on existing `split_existing_v2` / `rich_parallels_v2` / `vague_blind` batches plus negative error cases.
- `python scripts/collect_blind_verdicts.py --self-test` verified multi-message decoding, `transcript_full.jsonl` truncated fallback, retry override precedence, and grouped batch routing.
- `verify_stage_outputs.py --stage parallel-blind` passed backwards-compat check on `local_db/runs/rich_parallels_v2` (`710 verdicts valid. Canary FA: 0/88 (0.00%).`) and full Two-Stage + grouped packing + mocked `--merge` smoke tests in isolated scratch storage.
- `python scripts/validate_data.py` and `python scripts/verify_docs.py` both exited `0`.
