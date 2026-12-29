---
name: shem-mishmuel-pipeline
description: End-to-end token-efficient data assembly, multi-maamar chapter splitting, Rabbinic vocalization, local Sefaria + Dense E5 hybrid retrieval, stateless Context-Free Verification (Blind Mashgiach), automatic missing/blank retry gating, failure logging, and incremental JSON shard merging for arbitrary ranges of Shem MiShmuel (any Parsha, Chumash, Arba Parshiyos, Moed, year filter, or chapter slice). Activate this skill whenever the user asks to add, assemble, vocalize, elucidate, index, or verify new sections or ranges of Shem MiShmuel.
---

# Shem MiShmuel Assembly & Verification Pipeline (v2.0 Option C)

All corpus shards use `schema_version: "2.0.0"` under the Option C editorial model (coherent single-discourse maamarim, unpointed per-paragraph marginal `step_he` summaries alongside primary source text, surgical phrase `glosses_he`, zero verbose `biur_he` paraphrase prose, and Two-Tier 9-stream parallels).

## Pre-Flight Session & Token-Efficiency Rules

1. **Session Split, `/compact` vs. Sub-Agents & Cache Preservation**: Complete code/schema/UI changes and commit them in Session 1 before starting bulk corpus runs in a fresh low-context Session 2. Prefer `/compact` over spawning a new sub-agent at major phase transitions (e.g., after Step 6 merge or before Step 7) so you shed stale context without paying cold-start initialization tokens. Never spawn a sub-agent for a 1–3 turn lookup; reserve `research` (`Model: "flash"`) sub-agents for bulky mid-import diagnostics, transcript audits, or post-edit diff reviews that would otherwise pollute coordinator context across many subsequent turns. Execute long CPU/network tasks (`expand_parallel_corpus.py --fetch`, `semantic_embeddings.py --build`) before accumulating heavy context, and avoid mid-session `enter_plan_mode`/`exit_plan_mode` bounces at high context.
2. **Zero Polling Loops, Mandatory Conditional Watchdogs & Tool Timeouts**: Never use recurring crons or sleep loops to poll workers or tasks. Instead, **always attach a one-shot conditional `schedule(DurationSeconds=<N>, TimerCondition=<id or "any">, Prompt=...)` watchdog timer** to every `invoke_subagent` wave (`180s` for `flash`/`research`, `360s` for `inherit`) and `run_workflow` call (`600s` wave cap alongside `worker_timeout_s: 420` built into `run_batch_wave.py`). Because `TimerCondition` cancels automatically upon completion, healthy runs cost zero extra turns while hung subagents (`waiting_for_dependents`) or wedged commands trigger automatic detection. Always pass `NotificationTimeoutSeconds` on every non-daemon `run_command` (`60–120s` quick checks, `240–300s` tests, `600s` heavy CPU/network runs), and if a watchdog fires, immediately inspect `manage_subagents(Action="list")` / `manage_task(Action="list")`, kill any stuck worker/task, and respawn cleanly. For homogeneous multi-batch waves (`>= 4` batches across `split`, `option_c`, `parallel`, `parallel_blind_s1`, `parallel_blind_s2`, `blind`, `vague_author`, `vague_blind`, `typo_triage`, `typo_blind`, or `rtbatch`), prefer `run_workflow` with `.agents/skills/shem-mishmuel-pipeline/scripts/run_batch_wave.py` so workers execute concurrently in waves of `10–15` and wake the coordinator **once per wave**; when dispatching `invoke_subagent` directly, dispatch `10–15` workers + one-shot watchdog timer in a single turn and end the turn cleanly.
3. **3-Turn Worker Budget & Pre-Built Self-Validator**: Always copy the exact prompt + 1-item golden example from [subagent-prompts.md](./references/subagent-prompts.md) (including *"Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than your assigned `<IN_FILE>`"*). Every batch worker runs `uv run python scripts/validate_batch.py --kind <kind> --in <in> --out <out>` in one command instead of writing inline PowerShell checks.
4. **Zero Verdict Re-Typing (Option A Default)**: Grant `blind-mashgiach` write access scoped by instruction to its assigned `verdicts_*.json` / `pbverdict_*.json` file and require a 1-line `send_message` confirmation (`"Wrote <file> (<N> items)"`) + `"Done."`. Epistemic isolation is enforced by fresh stateless context, `>= 12%` shuffled Canary Decoys, and reading ONLY `<IN_FILE>`. (Option B read-only fallback: emit JSON once inside `send_message` and extract via `scripts/collect_blind_verdicts.py`.)
5. **Virtual Environment (`uv`)**: ALWAYS run every pipeline, ML, NLP, OCR, and verification Python command (`detect_typos.py`, `semantic_embeddings.py`, `build_external_cocitations.py`, `ocr_scan_witness.py`, `validate_batch.py`, `validate_data.py`, `verify_stage_outputs.py`, `verify_docs.py`) inside the `uv`-managed `.venv` via `uv run python ...` — NEVER fall back to bare system `python`. `.venv` includes all repository dependencies (`numpy`, CPU `torch`, `transformers`, `sentence-transformers`, `huggingface-hub`, `pillow`, `pypdf`) via `pyproject.toml` / `uv.lock` (run `uv sync --locked` if `.venv` is missing or out of sync; if a new dependency is needed, add it to `pyproject.toml` and run `uv sync`).
6. **Stop-the-Line Red-Flag Pause Protocol (Mandatory)**: Whenever multiple similar errors or other import red flags appear, **ALWAYS pause, investigate, fix the root cause so it cannot recur, and then rerun that task** — never blindly retry failing batches or proceed downstream:
   - **Automatic Circuit Breakers & Gate Exit Codes**:
     - `0`: Stage passed cleanly (clears any stale `<run_dir>/red_flag_pause.json`).
     - `2`: Isolated `1–2` missing/invalid item(s) — process the emitted `retry_*` batch and re-verify.
     - `3`: Canary Decoy gate failed — treat as a critical red flag (`red_flag_pause.json` is written alongside exit `3`); audit blind prompts/items, fix, and rerun.
     - `4` (`EXIT_RED_FLAG_PAUSE`): Systemic red-flag pause (`>= 3` similar normalized error signatures or skips, `>= 20%` failure rate on `>= 3` items, `>= 85%` blind rejection rate on `>= 10` items, `0` accepted on `>= 5` items, any non-zero Canary decoy false-accept, or `ingest_range.py` circuit breaker after `3` consecutive/similar Nakdan or co-citation errors).
   - **Mid-Wave Pause (`run_batch_wave.py`)**: Pass `run_dir` in `Args` so `run_batch_wave.py` halts after any chunk with `>= 2` worker failures (`fail_pause_threshold`, or `>= 3` cumulative similar errors, or any worker returning `status: "red_flag"`), leaving `remaining_batches` unexecuted and writing `<run_dir>/red_flag_pause.json` with `"paused_for_red_flags": true`.
   - **Mandatory 4-Step Recovery**: (1) **Pause** immediately when exit `3`/`4`, `paused_for_red_flags: true`, or repeated identical errors appear; (2) **Investigate** `<run_dir>/red_flag_pause.json`, `local_db/logs/INVESTIGATION_SUMMARY.md`, and sample failing inputs/outputs; (3) **Fix** the underlying code, prompt, registry, or cache bug (and add a regression test); (4) **Rerun** the paused task cleanly until exit `0`. Reserve `--ack-red-flags` strictly for verified false alarms after full investigation (never use it to bypass an unfixed error).

### Model Tiering & Wave Sizing Reference

| Pipeline Stage | Batch Files | Subagent Model | Wave Size | Self-Validator `--kind` |
| :--- | :--- | :--- | :--- | :--- |
| Chapter Split (Step 2B) | `split_batches/sbatch_*.json` (`<= 35 KB`, tail-merged `<= 44 KB`) | `flash` | `10–15` | `split` |
| Option C `full` Author (Step 4) | `batch_*.json` / `batch_full_*.json` (`<= 38 KB`, tail-merged `<= 44 KB`) | `inherit` | `10–15` | `option_c` |
| Option C `delta_gloss` Author (Step 4) | `batch_delta_*.json` (`<= 38 KB`, tail-merged `<= 44 KB`) | `flash` | `10–15` | `option_c` |
| Parallel Author | `parallel_author_batches/pabatch_*.json` (`<= 38 KB`) | `inherit` | `10–15` | `parallel` |
| Parallel Blind Stage 1 Triage | `parallel_blind_batches/pbbatch_*.json` (`24–30` items, `<= 42 KB` / `44.8 KB`) | `flash` | `10–15` | `parallel_blind` |
| Parallel Blind Stage 2 Deep Judge | `parallel_blind_batches_s2/pbbatch_s2_*.json` (`24–30` items, `<= 42 KB` / `44.8 KB`) | `inherit` | `10–15` | `parallel_blind` |
| Citation Blind Verifier | `blind_batches/blind_*.json` (`<= 42 KB`, `<= 30` items) | `flash` / `inherit` | `10–15` | `blind` |
| Vague Author / Vague Blind (Step 6B) | `vbatch_*.json` / `vague_blind_batches/blind_*.json` (`<= 41.5–42 KB`, tail-merged `<= 44.8 KB`) | `inherit` / `flash` | `10–15` | `vague_author` / `vague_blind` |
| Self-Ref Author / Blind (Step 6E) | `selfref_author_batches/srabatch_*.json` / `selfref_blind_batches/srbbatch_*.json` (`<= 41.5 KB`, tail-merged `<= 44.8 KB`) | `flash` / `inherit` | `10–15` | `selfref_author` / `selfref_blind` |
| Typo Triage (Step 6D) | `typo_triage_batches/tbatch_*.json` (`<= 41.5 KB`, tail-merged `<= 44.8 KB`, `<= 36` items) | `flash` | `10–15` | `typo_triage` |
| Typo Blind Judge (Step 6D) | `typo_blind_batches/tbbatch_*.json` (`<= 41.5 KB`, tail-merged `<= 44.8 KB`, `<= 30` items) | `inherit` | `10–15` | `typo_blind` |
| Contextual RT Disambiguator (Step 6F) | `local_db/rt_disambig_batches/rtbatch_[0-9]*.json` (compact `<= 41.5 KB`, tail-merged `<= 44.8 KB`) | `flash` | `10–15` | `rtbatch` |

---

## End-to-End Execution Workflow

### Step 1: Resolve Target Range (`resolve_range.py`)
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py "<user spec>" --run-id <run_id>
```
Outputs `local_db/runs/<run_id>/range_plan.json` (or `--runs-dir <dir>`) across the 68 canonical nodes and virtual slices (e.g., Arba Parshiyos), validating `chapter_start >= 1` and `chapter_start <= chapter_end` and sanitizing `--run-id` via `safe_slug`.

### Step 2: Ingest Sefaria & Dicta Nikud (`ingest_range.py`) + Blocking RT Audit Gate
Fetch uncached chapter texts, Sefaria links, co-citations (using the expanded 95-work classical prefix whitelist), and Dicta Rabbinic Nakdan vocalizations with `enforce_exact_consonants`:
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py --plan local_db/runs/<run_id>/range_plan.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage ingest --run-dir local_db/runs/<run_id>
uv run python scripts/repair_rashei_tevos.py --audit --run-dir local_db/runs/<run_id>
```
If `verify_stage_outputs.py` returns exit code `2` (isolated `1–2` failures), inspect `retry_ingest.json` and retry until exit code is `0`. If `ingest_range.py` or `verify_stage_outputs.py` returns exit code `4` (`EXIT_RED_FLAG_PAUSE`) and writes `<run_dir>/red_flag_pause.json`, **pause immediately**, investigate the grouped error cluster/circuit-breaker cause, fix the root cause (e.g., Nakdan hint/API/cache issue), and rerun the task until exit `0`. **`repair_rashei_tevos.py --audit --run-dir` is a blocking pre-split gate (`exit 0`, `Unknown G2 == 0`)**: add any new parsha acronyms (`scripts/rashei_tevos_resolver.py` + `tests/python/test_nikud_and_rt.py`) before proceeding to Step 2B/Step 3 so assembly/validation never fails at Step 7.

### Step 2B: Multi-Maamar Chapter Splitting (`maamar_splitter.py`)
Sefaria chapters often bundle multiple distinct discourses under a single year header. Split multi-segment chapters cleanly into individual maamarim:
```powershell
uv run python scripts/maamar_splitter.py --prepare-run --run-dir local_db/runs/<run_id>
```
Run `shem-author` workers (`Model: "flash"`, `10–15` per wave, prompt from `references/subagent-prompts.md`) on `split_batches/sbatch_*.json` writing `split_authored/sauthored_*.json` and self-validating via `scripts/validate_batch.py --kind split`, then verify contiguous segment coverage:
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage split --run-dir local_db/runs/<run_id>
uv run python scripts/maamar_splitter.py --apply-run --run-dir local_db/runs/<run_id>
```
*(For existing-corpus migration in `data/maamarim/`, use `--prepare-existing`, `--verify-existing`, `--apply-existing`, which automatically splits Option C outputs into `batch_full_*.json` for `Model: "inherit"` and `batch_delta_*.json` for `Model: "flash"`.)*

### Step 2.5: Pre-Authoring Missing-Source Pre-Fetcher (`prefetch_missing_sources.py`)
Before building authoring packets, scan raw run segments for explicit Bavli/Tanach/Midrash loci and implied commentator companions (`Rashi on`, `Tosafot on`, `Chidushei Halachot/Agadot on`, `Ramban on`, `Ibn Ezra on`, `Sforno on`), diff against `local_db/sefaria.sqlite`, and fetch/index any uncached sources:
```powershell
uv run python scripts/prefetch_missing_sources.py --run-dir local_db/runs/<run_id>
uv run python scripts/prefetch_missing_sources.py --run-dir local_db/runs/<run_id> --fetch-only   # BypassSandbox=true when network fetch needed
uv run python scripts/prefetch_missing_sources.py --run-dir local_db/runs/<run_id> --index-only
```

### Step 3: Build SQLite Hybrid Index, Dense E5 Search & Compact Option C Packets (`build_compact_packets.py`)
Ensure local Sefaria DB + dense E5 embeddings (`intfloat/multilingual-e5-small` float16 in `passage_embeddings`) are updated when adding new corpora (run heavy fetch/embedding steps before accumulating high coordinator context):
```powershell
uv run python scripts/expand_parallel_corpus.py --fetch                # BypassSandbox=true when network fetch needed
uv run python scripts/expand_parallel_corpus.py --fetch --only-liturgy # Liturgy, Semag, Mekhilta, Yosippon, clean Zohar
uv run python scripts/semantic_embeddings.py --download-model          # BypassSandbox=true once
uv run python scripts/expand_parallel_corpus.py --index                # Indexes Sefaria, liturgy, SM chronograms & external_cocitations
uv run python scripts/ingest_otzaria_parallels.py --index              # Indexes cached Otzaria/Wikisource/ChabadLibrary gap works (--fetch when network available)
uv run python scripts/repair_sqlite_taxonomy.py --repair               # Re-derives SQLite categories, chronology_tier, era_year & mega-blob chunks
uv run python scripts/semantic_embeddings.py --recompute-centroids     # Fast linear debiasing centroids (or --rebuild for 140-word chunks)
uv run python scripts/semantic_embeddings.py --sync-meta               # Sync embedding_meta row (model, embed_dim) without recomputing vectors
uv run python scripts/semantic_embeddings.py --build
```
Generate `deterministic_packets.json`, `segment_tokens_index.json`, and compact `<= 38 KB` (tail-merged `<= 44 KB`) Option C authoring batches (`author_batches/batch_*.json`) using `split_units.json` (`build_compact_packets.py` omits `c_pars` so Step 4 focuses on `mavo`/`tops`/`step`/`gl` without duplicating Step 6A `parallel_retriever.py`):
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py --plan local_db/runs/<run_id>/range_plan.json
```

### Step 4: Unified Option C Single-Pass Authoring (`shem-author`) + Author Gate
Use the prompt templates in [subagent-prompts.md](./references/subagent-prompts.md) (referencing [compact-wire-spec.md](./references/compact-wire-spec.md) and `local_db/AUTHOR_SPEC.md`). Dispatch `shem-author` waves (`10–15` workers per wave; max 1 batch per worker; `Model: "inherit"` for `mode: "full"` / `batch_full_*.json`; `Model: "flash"` for `delta_gloss` / `batch_delta_*.json`):
- Every worker runs `uv run python scripts/validate_batch.py --kind option_c --in <batch> --out <authored>` before sending its 1-line confirmation.
- `gl` (`glosses_he`) must strictly explain genuinely non-obvious terms and never mirror `rashei_tevos` or repeat within a maamar (enforced by `scripts/gloss_filter.py` in `validate_batch.py`, `verify_stage_outputs.py`, and `assemble_and_merge.py`).
- ZERO `b` (`biur_he`) or `w` (`elucidation_woven_he`) fields.
- Verify completeness before proceeding:
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage author --run-dir local_db/runs/<run_id>
```
If exit code is `2` (isolated failures), process `retry_author_batches/retry_batch_*.json` (`retry_batch_full_*.json` on `inherit`, `retry_batch_delta_*.json` on `flash`) until exit `0`. If `run_batch_wave.py` reports `paused_for_red_flags: true` or `verify_stage_outputs.py` returns exit code `4` (`red_flag_pause.json`), **pause immediately**, investigate the repeated error pattern, fix the systemic prompt/packet/validator bug, and rerun the stage.

### Step 5: Stateless Core Citation Blind Verification (`blind-mashgiach`)
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py --run-dir local_db/runs/<run_id>
```
(`prepare_blind_batches.py` enforces `citation_scorer.should_auto_accept()` + `score_citation()` + `>= 3` content words before auto-accepting any citation, shuffles items inside every passage envelope as well as envelopes globally, preserves `has_verbal_diyuk` and `opening_quote` discourse roles, and packs chunks via `smlib.batching.pack_batches`, routing questionable/late/coarse citations to `blind-mashgiach` with `cls: "cit"` Canary Decoys.) Dispatch stateless scoped-write `blind-mashgiach` workers (`10–15` per wave, prompt from `references/subagent-prompts.md`) over grouped `blind_batches/blind_*.json` (`24–30` items, `<= 42 KB` / tail-merged `<= 44.8 KB`), writing `blind_verdicts/verdicts_*.json` directly (validated with `scripts/validate_batch.py --kind blind`), or run Option B via `scripts/collect_blind_verdicts.py --kind blind`. Gate before merge:
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage blind --run-dir local_db/runs/<run_id>
```

### Step 6: Incremental Merge (`assemble_and_merge.py`) & Post-Merge Steps (6A–6F)
```powershell
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py --run-dir local_db/runs/<run_id>
```
*(Note on Step 4.5 self-healing recovery: `verify_and_resolve_extractions.py --stage resolve-refs` emits `<run_dir>/missing_srefs.json` whenever downloadable Sefaria refs are absent from SQLite; run `uv run python scripts/verify_and_resolve_extractions.py --stage fetch-missing --run-dir local_db/runs/<run_id>` with `BypassSandbox=true` and re-run `--stage resolve-refs` before Step 5.)*
*(Both `--run-dir` and `--rebuild-existing` preserve prior `topic_id`s alongside newly added topics via `cluster_topics(...)`, content-gate shard writes into `changed_shard_writes`, resolve coarse Tanach container refs down to exact verses (backed dynamically by `smlib.corpus_quote_memory`) and compute 8-dimension `verification.accuracy_scores` across 100% of citations via `citation_scorer.score_maamar_citations`, automatically backfill existing corpus shards outside `--run-dir` using `backfill_discovered_citations` + `shard_finalizer.finalize_shard()`, automatically apply `repair_nikud_and_homographs.apply_post_merge_overlay_to_doc` for Sefaria citation nikud overlays and deterministic Rabbinic homograph guardrails such as shin-dotted `חוֹשֶׁךְ`, replay persistent `local_db/typo_overrides.json` diplomatic typo annotations and `local_db/nikud_contextual_overrides.json` contextual homograph fixes, align `sub_segments` cleanly outside citation and `self_refs` anchors, backfill `target_maamar_id` and `target_seg_index` across all assembled shards via `temporal_selfref_resolver.backfill_assembled_selfref_targets`, run `citation_chain_builder.py` for multi-hop citation chains, same-segment `extra_anchors`, cross-corpus anaphoric context stitching, symmetric *maqaf* boundary extension, `opening_anchor` resync, and verbal diyuk verification, and atomically commit changed shards + indexes + sharded audits + `data/indexes/graph.json` + `data/manifest.json` + `local_db/corpus_quote_memory.json` via `smlib.corpus_commit.rebuild_and_commit_corpus_indexes`.)*

**Step 6A. Standalone Two-Stage Parallel Retrieval & Verification (`parallel_retriever.py`, run AFTER Step 6 merge):**
`parallel_retriever.py --retrieve` auto-scopes to `<run_dir>/range_plan.json` whenever present (pass `--all-shards` only for full-corpus sweeps). Reuses `local_db/query_embedding_cache.sqlite` across reruns/stages, and `--backfill-zero-parallels` automatically archives prior `parallel_*` pass artifacts into `parallel_pass_archive/` while keeping Step 5 `blind_internal_key.json` untouched:
```powershell
# 1. Pre-filtered 6-channel candidate retrieval + parallel authoring (Model: inherit)
uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --retrieve
uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --prepare-author-batches
# Run shem-author (Model: inherit, --kind parallel) -> parallel_authored/pauthored_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage parallel-author --run-dir local_db/runs/<run_id>

# 2. Stage 1 Blind Triage (Model: flash, grouped 24-30 items/batch -> parallel_blind_verdicts_s1/pbverdict_s1_*.json)
uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --prepare-blind-batches
# Run blind-mashgiach (Model: flash, Option A scoped write + validate_batch.py --kind parallel_blind)
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage parallel-blind-s1 --run-dir local_db/runs/<run_id>

# 3. Stage 2 Deep Judge (Model: inherit on Stage 1 survivors total >= 4 & cd >= 2 + fresh >= 12% Stage 2 Canaries)
uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --prepare-blind-stage2
# Run blind-mashgiach (Model: inherit, writing parallel_blind_verdicts/pbverdict_s2_*.json + validate_batch.py --kind parallel_blind)
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage parallel-blind --run-dir local_db/runs/<run_id>
uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --merge
# If any run shard still has 0 parallels after merge:
# uv run python scripts/parallel_retriever.py --run-dir local_db/runs/<run_id> --retrieve --backfill-zero-parallels
```
Canary Decoy false-accept rate MUST remain strictly `< 3%` (and non-empty stages must satisfy `min_decoys > 0`) on both Stage 1 and Stage 2 or merge aborts. *(If running Option B strictly read-only `blind-mashgiach`, extract verdicts from transcript via `uv run python scripts/collect_blind_verdicts.py --transcript <transcript.jsonl> --out-dir <verdicts_dir> --kind parallel_blind --key <key.json> --batches-dir <batches_dir> --prefix pbverdict`.)*

**Step 6B & 6C. Vague-Attribution & External-Source Resolution (Concurrent Disjoint Post-Merge Prep/Waves):**
Because Steps 6B (`vbatch_*`), 6D (`tbatch_*`), and 6E (`srabatch_*`) only read the assembled shards without mutating `data/maamarim/` until their respective `--merge`/`--apply` commands, you can run their read-only candidate-prep scripts and dispatch their initial `run_batch_wave.py` author/triage waves **concurrently** (cutting wall-clock latency with zero extra token tax), then run each stage's blind verification and shard merge sequentially (`6B merge -> 6C apply -> 6D apply -> 6E merge`). All dense stages (`parallel_retriever.py`, `authority_cue_scanner.py`, `external_source_resolver.py`) share `local_db/query_embedding_cache.sqlite` via batch pre-warming, and heavy CPU/SQLite stages (`build_compact_packets.py`, `parallel_retriever.py`, `repair_nikud_and_homographs.py`, `citation_expounder_pipeline.py`, `validate_data.py`, `smlib.corpus_commit`) automatically fan out across CPU cores via `smlib.parallel`.
Execute Step 6B vague-attribution resolution & Step 6C external-source resolution scoped to `--run-dir` (using `references/subagent-prompts.md` + `scripts/validate_batch.py` for `--kind vague_author` / `vague_blind`; `extract_vague_refs.py` clusters cross-year motifs and checks `local_db/collective_motif_registry.json`, `fetch_vague_sefaria_candidates.py` harvests local-first across `segments_fts` + `external_segments_fts` + base-locus commentaries with `10` work-diverse slots for `collective_plural` cues, and `merge_vague_citations.py` propagates verified primary + `collective_witnesses[]` + `motif_id` uniformly across sibling years and rebuilds `data/indexes/collective_motifs.json`; run `external_source_resolver.py --fetch-only --run-dir` outside sandbox when new external print works appear before `--apply --run-dir`):
```powershell
uv run python scripts/extract_vague_refs.py --run-dir local_db/runs/<run_id>
uv run python scripts/fetch_vague_sefaria_candidates.py --run-dir local_db/runs/<run_id>
uv run python scripts/select_and_prepare_vague_blind.py --run-dir local_db/runs/<run_id> --prepare-author-batches
# Run shem-author (Model: inherit, --kind vague_author) -> select_and_prepare_vague_blind --build-blind-batches -> blind-mashgiach (--kind vague_blind) -> merge
uv run python scripts/select_and_prepare_vague_blind.py --run-dir local_db/runs/<run_id> --build-blind-batches
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage vague-author --run-dir local_db/runs/<run_id>
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage vague-blind --run-dir local_db/runs/<run_id>
uv run python scripts/merge_vague_citations.py --run-dir local_db/runs/<run_id>
uv run python scripts/external_source_resolver.py --fetch-only --run-dir local_db/runs/<run_id>   # BypassSandbox=true when new print works appear
uv run python scripts/external_source_resolver.py --apply --run-dir local_db/runs/<run_id>
uv run python scripts/external_source_resolver.py --audit-importable-works --run-dir local_db/runs/<run_id>
```
*(Step 6C-ter: `verify_stage_outputs.py --stage post-merge` fails with exit `2` if any non-oral unresolved citation in the run belongs to `already_in_sqlite_needs_recheck` or `available_in_open_catalog_not_indexed`, or if any production shard lacks `local_db/nakdan_ktivmale_cache/<mid>.json`.)*

### Step 6D: Diplomatic Print-Typo Detection & Homograph Repair (`detect_typos.py`)
Run 10-channel typo & homograph scanning automatically (Channels A–D: multi-subtoken BEREL 3.0 with Piotrkow geresh/acronym filtering, live Sefaria API jagged-text diff, 68-volume SM + 715K SQLite hapax/recurring-OCR/proclitic-stack/2-edit OCR sieve, and universal bibliographic-cue/gematria/full-excerpt diff; plus Strategies E–J: dittography & stray-character scan, optional second-witness `.txt`/`.json`/`.pdf` & raw ALTO/hOCR/Google Vision choice-lattice OCR alignment + automatic line-crop PNG extraction via `scripts/ocr_scan_witness.py`, `Sefaria/BERURIA` Masked-LM log-odds, 68-volume SM bigram collocation OCR sieve, dedicated Rabbinic nikud homograph rules, and `nikud_audit_route` items queued from `local_db/nikud_routed_typo_candidates.json`), Canary-audited blind verification, automatic Dicta Nakdan vocalization fallback on `--apply`, and persistent override replay scoped to `--run-dir`:
```powershell
uv run python scripts/detect_typos.py --download-model                             # BypassSandbox=true once (BEREL 3.0 + BERURIA)
uv run python scripts/detect_typos.py --fetch-sefaria-live --run-dir local_db/runs/<run_id>  # BypassSandbox=true
uv run python scripts/detect_typos.py --scan --run-dir local_db/runs/<run_id>
# Auto-discovered under --run-dir/typo_witnesses, typo_ocr, typo_pages (or pass explicit --witness-dir / --ocr-dir / --page-images-dir)
# Run typo-triage (Model: flash, --kind typo_triage) -> typo_triage_authored/tverdict_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage typo-triage --run-dir local_db/runs/<run_id>
uv run python scripts/detect_typos.py --prepare-blind --run-dir local_db/runs/<run_id>
# Run typo-blind-mashgiach (Model: inherit, --kind typo_blind) -> typo_blind_verdicts/tbverdict_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage typo-blind --run-dir local_db/runs/<run_id>
uv run python scripts/detect_typos.py --apply --run-dir local_db/runs/<run_id>
```
*(`--apply` automatically invokes Dicta Nakdan vocalization whenever an accepted lexical typo lacks a corpus/SQLite pointed attestation, persisting results to `local_db/typo_overrides.json` and `local_db/nikud_contextual_overrides.json` so `source_raw` stays immutable.)*

### Step 6E: Inline Author Self-References (`מה שהגדנו במק"א`) & Target Backfill (`temporal_selfref_resolver.py`)
Extract chronological & inline self-references (`מה שהגדנו במק"א`, `עפי"מ שאמרנו במק"א`, `כבר הגדנו`, `אשתקד`, `בש"ק`) across prior years and earlier pieces in the same year (with all-years fallback excluding self), select from top-5 candidates (`Model: "flash"`, `--kind selfref_author`), verify via Canary-audited `blind-mashgiach` (`Model: "inherit"`, `--kind selfref_blind`), replay `local_db/selfref_overrides.json`, backfill `target_maamar_id` + exact `target_seg_index`, and emit `unresolved_self_refs.json`:
```powershell
uv run python scripts/temporal_selfref_resolver.py --prepare-candidates --run-dir local_db/runs/<run_id>
uv run python scripts/temporal_selfref_resolver.py --prepare-author-batches --run-dir local_db/runs/<run_id>
# Run shem-author (Model: flash, --kind selfref_author) -> selfref_authored/srauthored_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage selfref-author --run-dir local_db/runs/<run_id>
uv run python scripts/temporal_selfref_resolver.py --prepare-blind --run-dir local_db/runs/<run_id>
# Run blind-mashgiach (Model: inherit, --kind selfref_blind) -> selfref_blind_verdicts/srbverdict_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage selfref-blind --run-dir local_db/runs/<run_id>
uv run python scripts/temporal_selfref_resolver.py --merge --run-dir local_db/runs/<run_id>
# Run RT-aware authority-cue rescan (Step 6C-bis), hybrid unresolved hunter, and external-override application (Step 6C-ter) when uncovered obligations or unresolved citations remain:
#   uv run python scripts/authority_cue_scanner.py --scan-uncovered --run-dir local_db/runs/<run_id>
#   uv run python scripts/resolve_unresolved_citations.py --mode harvest --run-dir local_db/runs/<run_id>
#   uv run python scripts/apply_external_source_fixes.py
```
*(Note: Run `verify_stage_outputs.py --stage post-merge` in **Step 7** AFTER Step 6F `--fetch-dicta`, Phase 2 apparatus, cross-year evolution, and `enrich_corpus_post_import.py` so `missing_dicta_cache` and Step 7B `P0 == 0` audit gates verify the final post-mutation shards.)*
*(Both `temporal_selfref_resolver.py --prepare-candidates`/`--merge` and `parallel_retriever.py --retrieve` auto-scope to `<run_dir>/range_plan.json` whenever present; after importing any standalone new range without running Step 6E on older sections, run `uv run python scripts/temporal_selfref_resolver.py --backfill-targets` — also invoked automatically during Step 6 `assemble_and_merge.py` — so older `self_refs` and `intra_shem_mishmuel` parallels link automatically to newly assembled `target_maamar_id` and exact `target_seg_index`.)*

### Self-Healing Adaptive Learning Across All 16 Pipelines & 26 Pattern Groups
All `16` `AdaptiveLearningStore` pipelines (`typo`, `parallel`, `vague`, `authority_cue`, `selfref`, `unresolved_hunter`, `core_citation`, `span_alignment`, `nikud`, `obligation_ledger`, `citation_actions`, `detector_recall`, `citation_zone`, `rashei_tevos`, `external_sources`, `expounder`, plus `pattern_registry` overlaying all `26` declarative word-list/cue/regex groups in `scripts/smlib/adaptive_patterns_seed.json`) dynamically read `mtime_ns`-cached overlays (`FileBackedCache`, zero import-time snapshots) with `0.04` demotion hysteresis, refresh auto-mined `local_db/corpus_quote_memory.json` (`_QUOTE_INDEX_CACHE` `O(S)` lookup) on every corpus commit (`smlib.corpus_commit` + `smlib.corpus_quote_memory`), use SQLite `chronology_tier` (`smlib.chronology`) + `comparative_witness_ab` blind escalation for competing classical witnesses, and update `local_db/pipeline_learning.json` via `AdaptiveLearningStore.locked_update` **strictly after Canary decoy gates pass (`< 3%` false-accepts)**. Inspect learned state, check red-flag precision collapse, sync nikud/RT overrides, record pattern feedback, compact singletons, or apply human overrides with:
```powershell
uv run python scripts/pipeline_learning_cli.py --report
uv run python scripts/pipeline_learning_cli.py --check-red-flags
uv run python scripts/pipeline_learning_cli.py --sync-rt-overrides
uv run python scripts/smlib/adaptive_learning.py --sync-nikud-overrides
uv run python scripts/pipeline_learning_cli.py --record-pattern <pattern_id> <add|suppress> "<token>" --source-id <src>
uv run python scripts/pipeline_learning_cli.py --compact
uv run python scripts/smlib/corpus_quote_memory.py --build
uv run python scripts/pipeline_learning_cli.py --pin <pipeline> <list_name> <key> --note "reason"
uv run python scripts/pipeline_learning_cli.py --revoke <pipeline> <list_name> <key> --note "reason"
```
Commit updates to `local_db/pipeline_learning.json`, `local_db/authority_cues_registry.json`, `local_db/rabbinic_nikud_rules.json`, and `local_db/corpus_quote_memory.json` in separate **data** Git commits per `AGENTS.md` Rule 2.

### Step 6F: Contextual Rashei Tevos & Context-Hinted Dicta Nikud (`repair_rashei_tevos.py`, `repair_nikud_and_homographs.py`) & Post-Merge Backfill / Expounders (`backfill_discovered_citations.py`, `citation_expounder_pipeline.py`)
Before running Step 7 validation, ensure every new shard has context-hinted `local_db/nakdan_ktivmale_cache/<maamar_id>.json` fetched and Layers 2–4 applied (`repair_nikud_and_homographs.py --fetch-dicta` / `--apply`, checked automatically by `audit_corpus_health.py`), disambiguate any newly added polysemous *rashei tevos* spans across the assembled shards (using `run_batch_wave.py` with `batch_glob: "rtbatch_[0-9]*.json"` and `Model: "flash"` when batches exist), run retroactive primary-source upgrades + Laminar/anaphora enforcement (`backfill_discovered_citations.py`), and run the 3-stage expounders & angle-clustering pass (`citation_expounder_pipeline.py`):
```powershell
uv run python scripts/repair_nikud_and_homographs.py --fetch-dicta   # BypassSandbox=true when new shards lack nakdan_ktivmale_cache
uv run python scripts/repair_nikud_and_homographs.py --apply --run-dir local_db/runs/<run_id>
uv run python scripts/repair_rashei_tevos.py --prepare-batches
# Run shem-author (Model: flash, --kind rtbatch) -> local_db/rt_disambig_authored/rtauthored_*.json
uv run python scripts/repair_rashei_tevos.py --apply
uv run python scripts/apply_external_source_fixes.py
uv run python scripts/backfill_discovered_citations.py --run-dir local_db/runs/<run_id>
uv run python scripts/citation_expounder_pipeline.py --stage0 --run-dir local_db/runs/<run_id>
uv run python scripts/citation_expounder_pipeline.py --prepare-s1 --run-dir local_db/runs/<run_id>
# Stage 1 flash triage -> exp_s1_verdicts/es1verdict_*.json -> verify_stage_outputs --stage expounder-s1 -> --merge-s1 -> --prepare-s2
# Stage 2 inherit blind verification -> exp_s2_verdicts/es2verdict_*.json -> verify_stage_outputs --stage expounder-s2 -> --merge-s2
```

### Step 6G & 6H: Phase 2 Apparatus (`enrich_phase2_apparatus.py`) & Cross-Year Evolution (`cross_year_evolution.py`)
Run Canary-gated Phase 2 enrichment (Expounders 2.0 stances & Midrash/Rashi supercommentaries, typed `girsa_variant_kind`, high-IDF `implicit_allusion`, and `Halacha <-> Chassidus` / `Mashal <-> Nimshal` correspondences) and blind-verified cross-year chronological evolution edges (persisted into corpus-wide `local_db/cross_year_verified_edges.json` so subsequent `corpus_commit` runs preserve all `blind_verified` edges):
```powershell
uv run python scripts/enrich_phase2_apparatus.py --prepare-blind --run-dir local_db/runs/<run_id>
# Run blind-mashgiach (--kind phase2_expounders2 / phase2_girsa_diff / phase2_scite_allusions / phase2_correspondences)
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage phase2-blind --run-dir local_db/runs/<run_id>
uv run python scripts/enrich_phase2_apparatus.py --apply --run-dir local_db/runs/<run_id>

uv run python scripts/cross_year_evolution.py --prepare-blind --run-dir local_db/runs/<run_id>
# Run blind-mashgiach (--kind cross_year_blind) -> cross_year_blind/verdicts/cyverdict_*.json
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage cross-year-blind --run-dir local_db/runs/<run_id>
uv run python scripts/cross_year_evolution.py --apply --run-dir local_db/runs/<run_id>
```

### Step 7: End-to-End Validation & Health Telemetry
Run editorial punctuation repair, cross-corpus post-import enrichment (which also refreshes Phase 3 `biurei_musagim.json` & `era_and_lineage.json` indexes via `smlib.corpus_commit`), final parallel/excerpt/highlight/rescore audit refresh (`refresh_corpus_audit_fixes.py`), SQLite optimization, the final blocking `--stage post-merge` gate (including `missing_dicta_cache` and Step 7B `P0 == 0`), the blocking `--audit-process` gate, `validate_data.py --report`, and `verify_docs.py`:
- **Post-Merge Ordering & Hard Gates (incl. Step 7B Auto-Audit)**: Ensure `citation_highlighter.annotate_shard_citations(doc)` runs **after** `citation_chain_builder.process_shard_chains_and_diyuk()` and `editorial_sync.sync_shard_editorial()` (so popped `quote_spans` are always recomputed with adaptive-learning left-edge polarity/clause particles and laminar `quote_spans` x `diyuk_span` nesting), `score_maamar_citations()` scores every citation (`0` missing `accuracy_scores`, `source_text_available=False` capped at `<= 0.45`, cue-masked lexical fidelity and work-dispersion entropy guard active), `POST_1926_ANACHRONISM` citations are replaced or pruned, 1-indexed Bavli amud refs are normalized to `<daf>[ab]`, `verified_girsa_variant` is restricted to `direct_quote`/`composite_quote`, `mavo.kushyos[].resolved_in_segs` stays synced with `segments[].resolves_kushya_ids`, `punct_edits` never split Hebrew words, partial crossing citation overlaps (`PARTIAL_OVERLAP_SPAN`) and duplicate paragraph `implicit_allusion` concepts are eliminated, raw `#<id>` / `(קטע ...)` Otzaria chunk IDs are stripped from `display_ref_he` and `collective_witnesses`, and **Step 7B** (`prepare_citation_review_packets.audit_shard_deterministic` + `summarize_audit_issues`) enforces `P0 == 0` for all in-scope shards inside `verify_stage_outputs.py --stage post-merge`.
```powershell
uv run python scripts/repair_editorial_punct.py --run-dir local_db/runs/<run_id>
uv run python scripts/enrich_corpus_post_import.py
uv run python scripts/refresh_corpus_audit_fixes.py --run-dir local_db/runs/<run_id>
uv run python scripts/optimize_sqlite.py --apply
uv run python .agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py --stage post-merge --run-dir local_db/runs/<run_id>
uv run python scripts/ingest_user_report.py --audit-process --run-dir local_db/runs/<run_id>
uv run python scripts/validate_data.py --report
uv run python scripts/verify_docs.py
```
*(For data-only fixes, `scripts/validate_data.py` is sufficient for unit validation — do **not** run the full TS unit suite (`npm run test:unit`), which is strictly hermetic with zero live `data/` reads. However, if a `data/` commit shifts citation indices, footnote numbering, ToC defaults, or manifest counts, run `npx playwright test` before pushing so CI `web-e2e` catches stale live-corpus assertions. When a pipeline change adds new `schema/*.schema.json` or shard/index/graph fields, also update `web/src/types/corpus.ts`, `tests/js/fixtures/sampleMaamar.ts` (deriving offsets via `spanOf()`), and `tests/js/corpus-smoke.contract.ts` (structural invariants only), and run `npm run test:contract` — use `uv run python scripts/run_affected_checks.py --dry-run` to preview the exact checks for any diff.)*

## Out-of-Band Manual Utilities (`smlib.pipeline_manifest.MANUAL_UTILITIES`)

Every `.py` script outside `scripts/smlib/` and `scripts/legacy/` is exhaustively classified in `scripts/smlib/pipeline_manifest.py` across `PIPELINE_STAGES` (40 in-DAG stages), `MANUAL_UTILITIES` (17 event-driven out-of-band CLIs), or `SHARED_LIBRARY_MODULES` (15 imported helpers), enforced by `validate_script_classification()` in `verify_docs.py` and `test_watchdog_and_codebase_guards.py`. Run manual utilities only when their specific trigger applies (never inside routine linear range imports, which already invoke their shared `smlib` / stage hooks automatically):

- **Rule-change backfills & fast single-artifact rebuilds**: `scripts/clean_corpus_glosses.py` (idempotent `--dry-run` / `--apply` sweep + `shard_finalizer` after editing `gloss_filter.py` or `local_db/curated_gloss_overrides.json`), `scripts/build_beit_midrash_graph.py` (`--build` / `--stats` when iterating on graph triad/bridge rules), `scripts/rebuild_matching_indexes.py` (fast derived index rebuild via `corpus_commit`), `scripts/repair_citation_labels.py` (retroactive citation label/book canonicalization), and standalone citation sub-runners `scripts/prepare_citation_batches.py`, `scripts/prepare_citation_blind_batches.py`, and `scripts/merge_extracted_citations.py`.
- **Registry / local-DB bootstraps (network-enabled `--fetch*` decoupled from pure `--dry-run`)**: `scripts/sefaria_export_ingester.py` (whole-work GCS `Sefaria-Export` bootstrap; also invoked automatically by `prefetch_missing_sources.py` and `expand_parallel_corpus.py`), `scripts/fetch_tanach_and_refs.py` (multi-chapter Tanach/ref cache bootstrap), and `scripts/fetch_sefaria.py` (raw Sefaria chapter fetcher). Note that `expand_parallel_corpus.py --index` runs `check_otzaria_targets_coverage()` automatically to auto-index cached `works_registry.iter_otzaria_targets()` files or warn when `scripts/ingest_otzaria_parallels.py --fetch --index` is needed online.
- **Override management, worker self-validation & diagnostics**: `scripts/pipeline_learning_cli.py` (`--report`, `--check-red-flags`, `--compact`, `--record-pattern`, `--pin`, `--revoke`), `scripts/migrate_learning_ledger.py` (clean-break split-ledger migration into read-only `data/gold_overrides.json` + empirical `local_db/pipeline_learning.json` + `local_db/learning_quarantine.json`), `scripts/offline_adjudication_cli.py` (append-only content-addressed adjudication cache), `scripts/bootstrap_local_witness_sqlite.py` (disk-guarded 20 GiB preflight + 8 GiB circuit-breaker + tracked witness SQLite/FTS5 seed), `scripts/run_wp6_corpus_backfill.py` (deterministic corpus-wide WP1-WP6 split-ledger, Two-Tier Makor/Remez, Structural CRF blueprint, holiday theme generalization, semantic reslugging, and typed longitudinal graph backfill), `scripts/audit_corpus_health.py` (`--report`, `--score-citations`, including `scale_budgets` alerts), `scripts/eval_parallel_recall.py` (4-split non-leaking parallel recall harness), `scripts/validate_batch.py` (3-turn subagent worker self-validator), `scripts/collect_blind_verdicts.py` (Option B read-only `blind-mashgiach` extractor), `scripts/prepare_citation_review_packets.py` (deterministic Step 7B citation audit packet generator), and `scripts/run_affected_checks.py` (change-aware CI check selector).

## Automatic Data & Index Scale-Threshold Playbook (`smlib.scale_budgets`)

You do **not** need the user to remind you when growing indexes, search corpora, or `pipeline_learning.json` require sharding as additional sections (7 through 68) are imported. Step 7 (`validate_data.py --report` and `audit_corpus_health.py`) evaluates all `10` rules in `scripts/smlib/scale_budgets.py` automatically:

1. **On any `Scale budget alerts` `WARN` (`>= warn_threshold`) or `EXCEEDED` (`>= hard_limit`)**: Do **not** raise or weaken the budget ceiling in `scale_budgets.py`. Instead, open the `remediation_skill` anchor printed in the alert (`.agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets` or `.agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets`) and implement the prescribed sharding refactor (`remediation_action`) in a dedicated code/docs commit before committing the new `data/` shards.
2. **Automatic Graduation (`superseded_when_path_exists`)**: Emit the documented sharded manifest path (for example `data/indexes/cross_year/manifest.json`, `data/indexes/kushya/manifest.json`, `data/indexes/concordance/manifest.json`, `data/indexes/graph_pillars/manifest.json`, `data/indexes/search/manifest.json`, `data/indexes/graph_topology_compact.json`, or `local_db/pipeline_learning/manifest.json`) and add per-shard validation in `validate_data.py` so `evaluate_scale_budgets()` transitions that monolithic rule cleanly to `superseded`.

## Engineering Fixes Knowledge Base, Sefaria Report & Python Development Standards
- **Upstream Sefaria Report Discipline**: Whenever any pipeline run, SQLite repair, or user-report audit discovers a new Sefaria export/API/taxonomy/Linker/NLP gap (missing classical works, unsplit mega-blobs, wrong category tags, homonymous collisions, or Rabbinic orthography/nikud traps), append the concise evidence and fix reference to [docs/reports/sefaria-improvement-opportunities.md](../../../../docs/reports/sefaria-improvement-opportunities.md) in the corresponding code/docs commit.
- Before modifying Python scripts, validators, retrievers, or tests, follow `.agents/skills/shem-mishmuel-python-dev/SKILL.md` ([Python Dev Guide](../shem-mishmuel-python-dev/SKILL.md)), parse blind/decision/zone contracts through `smlib.schemas`, pass all runtime dependency parameters explicitly (no optional `=None` dependencies), use `scripts/smlib/` primitives (`open_sqlite`, `bump_sqlite_corpus_epoch`, `SkipCounter`, `gate`), pass explicit `--run-dir` on all run-scoped CLIs, run a fresh `research` subagent review using `.agents/skills/shem-mishmuel-python-review/SKILL.md` after non-trivial Python changes, and run `uv run ruff check`, `uv run ty check`, `uv run pytest -n auto`, and both `uv run python -O -m pytest -n auto` and `uv run python -O -m unittest discover -s tests/python -t tests` (`-t tests` ensures `tests/python/__init__.py` activates `_isolation.py`).
- Consult `docs/engineering-fixes/INDEX.md` ([Engineering Fixes Index](../../../../docs/engineering-fixes/INDEX.md)) for architectural decisions and regression safeguards.
