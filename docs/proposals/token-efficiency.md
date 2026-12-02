# Use fewer tokens when linking citations & topics

I analyzed the exact telemetry in the main conversation transcript (`steps 0..1452`, excluding this analysis turn) and sampled 9 representative subagent transcripts across every worker category (all `115` subagents had `input_tokens`, `cache_read_tokens`, and `output_tokens` logged per step).

> **Note on token fields:** In the transcript logs, `input_tokens` = **uncached / newly billed** prompt tokens, `cache_read_tokens` = cached prefix re-reads, and `output_tokens` = **internal thinking + tool calls + visible text**. Main-conversation totals below are **100% exact**; subagent totals are **extrapolated from sampled subagent logs** (`2–3` per category) because the sandbox blocks bulk-reading sibling subagent directories from Python.

---

### 1. Grand Total & Cost-Weighted Breakdown by Category

Using standard relative API token weights (uncached input = `1×`, cache read = `0.1×`, output = `5×`) to reflect true cost share:

| Category | Agents | Turns | Uncached Input | Cache Read | Output (incl. Thinking) | Est. Cost Share |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Main Coordinator (exact)** | `1` | `408` | `8.93M` | `106.29M` | `0.78M` | **~40.1%** |
| **Parallel Blind Verification (`blind-mashgiach`, `inherit`)** | `59` | `~177` | `~3.19M` | `~1.33M` | `~2.46M` | **~26.7%** |
| **Parallel Authoring (`shem-author`, `inherit`)** | `18` | `~210` | `~2.13M` | `~11.78M` | `~1.13M` | **~15.3%** |
| **Option C Authoring (`shem-author`, `inherit`)** *(floor)* | `28` | `~250+` | `~1.72M+` | `~6.82M+` | `~1.22M` | **~14.5%+** |
| **Browser QA (`browser`, `flash`)** | `1` | `~45` | `~0.70M` | `~2.20M` | `~0.05M` | **~2.0%** |
| **Chapter Splitting (`shem-author`, `inherit`)** | `9` | `~36` | `~0.26M` | `~0.43M` | `~0.11M` | **~1.4%** |
| **Grand Total (est.)** | **`116`** | **`~1,126+`** | **`~16.9M+`** | **`~128.9M+`** | **`~5.74M`** | **100%** |

*(Option C Authoring is marked as a floor because clean Wave-2 `batch_15` took `7` turns / `244K` cache reads, whereas early Wave-1 `batch_01` took `33` turns / `>1.2M` cache reads exploring the codebase.)*

#### Exact Main-Coordinator Breakdown by Phase (`408` turns, avg context = `282,410` tokens/turn)

| Main Phase | Turns | Uncached In | Cache Read | Output | Avg Context |
| :--- | ---: | ---: | ---: | ---: | ---: |
| 1. Initial Research & Planning (`Plan` model) | `27` | `665,202` | `5,065,996` | `65,021` | `212,266` |
| 2. Code, Schema, Pipeline & Web UI Implementation | `118` | `1,784,069` | `32,520,132` | `263,611` | `290,713` |
| 3. Chapter Splitting (`9` subagents) & Split Apply | `9` | `1,449,124` | `2,840,764` | `9,374` | `476,654` |
| 4. Option C Authoring (`28` subagents) & 7-Strata SQLite | `70` | `1,116,353` | `11,228,936` | `71,616` | `176,361` |
| 5. CPU E5 Optimization & Hybrid Retrieval Tuning | `52` | `554,131` | `12,745,471` | `43,500` | `255,761` |
| 6. Parallel Authoring (`18` subagents / `53` batches) | `40` | `913,723` | `13,265,719` | `27,487` | `354,486` |
| 7. Blind Verification (`59` subagents) + Main `pbverdict` Writes | `57` | `1,016,029` | `17,628,947` | `259,565` | `327,104` |
| 8. Merge Fixes, Validation, Browser QA, Docs & Commits | `35` | `1,431,175` | `10,997,671` | `39,555` | `355,109` |
| **Total Main** (`78` Plan turns / `330` Execute turns) | **`408`** | **`8,929,806`** | **`106,293,636`** | **`779,729`** | **`282,410`** |

---

### 2. Why It Used So Many Tokens (The 6 Dominant Waste Multipliers)

Notice that the **actual corpus JSON inputs were tiny** (`4.69 MB` total across all `147` batch files on disk: `275 KB` split + `863 KB` Option C + `1.64 MB` parallel author + `1.91 MB` parallel blind). The token blow-up came almost entirely from **six orchestration and model-behavior multipliers**:

1. **Unconstrained `thinking` Output Across `114` `Model: "inherit"` Subagents (`~4.96M` output tokens)**
   - All `114` non-browser subagents inherited the high-reasoning execution model with full thinking enabled—even for mechanical tasks like chapter-boundary confirmation or rejecting obvious Canary Decoys.
   - Measured subagent logs show **90%–95% of subagent `output_tokens` were internal `thinking`**, not JSON:
     - `Chapter Split Reviewer 01`: `16,130` output tokens to write `~500 bytes` (`~150` tokens) of JSON.
     - `Blind Mashgiach 01` (`13` items): `42,026` output tokens in one turn (`~3,400` JSON + `~38,600` thinking).
     - `Blind Mashgiach 58` (**`1` single item**): `6,402` output tokens (`293` JSON + `6,109` thinking).
     - `Option C Author 15`: `36,387` output tokens in one `write_file` turn; `Parallel Author W01` & `W10`: `56,065` and `52,646` output tokens in their single `write_file` turns.

2. **The Read-Only `blind-mashgiach` Triple-Output & Main-Context Bloat Tax**
   - Because `blind-mashgiach` had `EnableWriteTools: false` and both `send_message` and final-reply JSON output were triggered, **every one of the `58` verdict arrays (`626.5 KB` total) was generated THREE TIMES**:
     1. Inside `blind-mashgiach`'s `send_message` call (`~3,300` tokens/batch).
     2. Echoed verbatim a **second** time in `blind-mashgiach`'s final turn (`+3,300` output tokens **plus** `36K–42K` uncached input tokens re-reading its own prior thinking/tool call = **`~2.1M` wasted uncached input + `~190K` output across 57 full batches**).
     3. Injected into the main coordinator (`421,791` chars across `56` replies), forcing a compaction (`step 1127`), and then the main coordinator **re-typed all `59` `pbverdict_*.json` files via `write_file`** across `31` turns at `327K` average context—burning **`232,592` output tokens (`29.8%` of ALL main output)** + `9.83M` cache reads + `674K` uncached input.

3. **Prompt-Cache Misses at `250K–500K` Context (`75.1%` of Main Uncached Input = `6.71M / 8.93M`)**
   - **15 Plan ↔ Execute model switches (`2.26M` uncached input = `25.3%`)**: `10` `enter_plan_mode` / `12` `exit_plan_mode` transitions invalidated the prompt cache mid-conversation (e.g., steps `470` and `478` paid back-to-back `408K` and `415K` full cache misses 47s apart), plus `95,244` output tokens writing hand-off plans.
   - **5 Idle / Background-Wait TTL Expirations (`2.23M` uncached input = `25.0%`)**: waiting `5–88` minutes at `257K–503K` context during model downloads, E5 CPU indexing, and Browser QA (`s=579: 485K`, `s=583: 486K`, `s=885: 257K`, `s=1414: 499K`, `s=1419: 503K`).
   - **Other mid-run evictions & resume (`~2.15M` uncached input = `24.1%`)**: e.g., `s=562: 458K`, `s=617: 512K`, `s=958: 304K`, `s=1042: 383K`, `s=1239: 254K`.

4. **Monolithic Session + Polling + Trickle-Wave Dispatch (`106.3M` Main Cache Reads)**
   - Running all code/UI implementation (`118` turns) and all `115` subagent dispatches inside the **same** `282K`-average-context thread meant every dispatch paid `300K–500K` context.
   - **`78` of `408` main turns (`19.1%`) were pure wait/poll/`schedule`/empty turns** (`48` `schedule()` calls, `32` `manage_task`, `18` `manage_subagents`), burning **`22.29M` cache reads + `844K` uncached input** despite automatic reactive wakeups.
   - `59` blind subagents were trickled out across **`25` separate turns** (`1–3` at a time) instead of `5` waves of `10–12`.

5. **Subagent Codebase Scavenger Hunts & PowerShell Self-Validator Crashes**
   - Early subagents lacked a 1-item golden JSON example and a pre-built validator CLI, so they explored the repo: `Option C Author 01` took **`33` turns** (`>1.2M` cached input reading [AUTHOR_SPEC.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/AUTHOR_SPEC.md), [maamar_splitter.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/maamar_splitter.py), [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py), [assemble_and_merge.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py), [maamar.schema.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/schema/maamar.schema.json), and a shard); `Parallel Author W01` took **`14` turns** (`713K` cached input).
   - Asking `46` author subagents to *"run a quick Python check"* caused each one to hand-write a `~60`-line inline `python -c` script (`~1,500–2,500` output tokens each), frequently crashing `1–2×` on PowerShell `\"`/f-string escaping (`batch_15` crashed twice, `batch_01` twice, `W10` once).

6. **38% Blind Rejection Rate on Authored Parallels**
   - `1,272` retrieved candidates → `622` authored proposals → `237` (`38%`) rejected by `blind-mashgiach`, meaning both Author and Blind subagents paid full thinking + JSON cost on `237` weak candidates that tighter deterministic pre-filtering could drop beforehand.

---

### 3. Concrete Ways to Cut Token Cost by ~70–85% Without Losing Accuracy or Relevance

1. **Eliminate Triple-Generation of Blind Verdicts (Saves ~25–30% of Total Cost; Zero Accuracy Loss)**
   - **Option A (Simplest):** Give `blind-mashgiach` write access scoped by instruction to `parallel_blind_verdicts/pbverdict_XX.json` and reply with a 1-line confirmation (`"Wrote pbverdict_XX.json (13 items)"`). Note that isolation is already enforced mathematically by stateless fresh context + `>=12%` shuffled Canary Decoys (`< 3%` abort gate), not by OS write permissions.
   - **Option B (Strictly read-only):** Keep `EnableWriteTools: false`, instruct `blind-mashgiach` to output JSON **only once** (in `send_message`, with `"Done."` as final text—eliminating the `~2.1M` uncached input + `~190K` output echo step), and run a 20-line Python collector script (`scripts/collect_blind_verdicts.py`) to extract the JSON payloads from the subagent transcript logs directly to disk instead of having the main LLM re-type `626 KB` via `write_file`.

2. **Tier Models by Cognitive Difficulty (Saves ~50–65% of Subagent Output Cost; Preserves Full Frontier Rigor Where It Matters)**
   - **Chapter Splitting (`sbatch_*`)**: Use `Model: "flash"` (deterministic heuristics already propose boundaries; checking continuity markers does not need frontier thinking).
   - **Option C `delta_gloss` batches** (existing unsplit chapters needing only 4–12 word `step_he` summaries): Use `Model: "flash"`; keep `inherit`/`pro` only for `mode: "full"` newly split discourses requiring full *Mavo* + *Kushyos* + *Core Yesod* synthesis.
   - **Two-Stage Blind Verification**:
     - **Stage 1 (`flash` triage)** scores all pairs + Canaries and auto-rejects clear mismatches (`conceptual_depth <= 1`, `total <= 3`)—cutting `~40%` of items (including almost all Canaries and lexical-noise misses) at `~1/10` the cost while still running the Canary check on both stages.
     - **Stage 2 (`inherit`/`pro` deep judge)** re-verifies only surviving candidates (`total >= 4`, especially Tier 1 `iyun` candidates) so every published card keeps full scholarly scrutiny.
   - Cap rejected-item `notes` to `<= 10` words and `src_claim_he`/`tgt_claim_he` to `8–18` words to naturally rein in over-deliberative thinking chains.

3. **Split Engineering vs. Pipeline Execution Sessions (Saves ~60–75% of Main Coordinator Cost)**
   - Finish code/schema/UI edits and commit in **Session 1**, then run corpus batch orchestration in a **fresh Session 2** (or trigger `/compact` right before spawning workers). Keeping coordinator context at `20K–50K` instead of `282K–500K` slashes both cache reads and any cache-miss spikes by **6×–10×**.
   - Avoid bouncing `enter_plan_mode` / `exit_plan_mode` mid-session at high context, and run long CPU jobs (`semantic_embeddings.py`, bulk Sefaria fetches) before entering a heavy context window so the prompt cache doesn't expire on a `485K` prefix.

4. **Zero Polling Timers + Large Parallel Waves (Saves `~22M` Cache Reads & `~1M` Uncached Input)**
   - Never call `schedule()` to check on subagents or background commands—dispatch `10–15` subagents in a single turn and end the turn with no tool calls to rely on reactive wakeups.
   - Pack `24–30` blind pairs per batch (`~24` batches instead of `58`, and merge tiny 1-item tail batches like `pbbatch_58.json` into the preceding batch) to halve per-subagent startup prompt overhead (`~7.5K` × subagent count) and coordinator waves.

5. **Eliminate Subagent Codebase Exploration & Inline Python Validators (Saves ~30–40% of Author Subagent Cost)**
   - Add a 1-line CLI validator (`python scripts/validate_batch.py --kind option_c|parallel --in <batch> --out <authored>`) so subagents run **one** `~30`-token command instead of writing and debugging `60`-line inline PowerShell Python scripts (`46` times).
   - Embed one compact 1-item golden JSON example directly in the subagent prompt + an explicit rule: *"Do NOT read any files in `scripts/`, `schema/`, `data/`, or `local_db/` other than the assigned batch file."* This locks every author subagent to **3 turns** (`read_file` → `write_file` → `validate_batch.py` + `send_message`) instead of `14–33` turns.

6. **Tighten Deterministic Pre-Filtering in [parallel_retriever.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/parallel_retriever.py) (Saves ~25–35% of Parallel Author + Blind Volume)**
   - Require non-anchor candidates to clear a stricter hybrid floor (minimum E5 cosine similarity + minimum IDF-weighted Hebrew stem overlap, or explicit co-citation edge) before entering `pabatch_*.json`, cutting the `38%` blind-rejection tail before paying LLM tokens to author and then discard weak links.
