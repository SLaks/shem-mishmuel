# 08 — Stateless `blind-mashgiach`, Negative Canary Decoys & Verdict Delta Reuse

- **Category**: Citation Extraction, Vague Attribution & Stateless Blind Verification
- **Key Files**: [prepare_citation_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_blind_batches.py), [prepare_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py), [merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py), [verify_stage_outputs.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/.agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py), [citation_completeness_key.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/citation_completeness_key.json)
- **Primary Commits**: `12d8157`, `3a77d9a`, `92fcd94`, `72a4388`

---

## Summary

Asking the same agent that proposes a citation or Chassidic parallel to verify it induces severe confirmation bias, and naively re-verifying `2,484+` items from scratch after every database or script bug fix burns huge time and quota. We isolated verification into a stateless, read-only `blind-mashgiach` agent tested with `5.7%`–`12%` shuffled negative Canary Decoys (`0/141` = `0.00%` Canary false accepts on citations; `8/8` = `100%` rejected on Chassidic parallels), protected by a hard `< 3%` abort gate. When we later repaired SQLite Tanach ranges and excerpt centering, payload-quad/triple snapshotting reused `1,680` already-verified items at zero LLM cost and re-ran `blind-mashgiach` cleanly in two throttled waves on only the `804` changed/repaired items (`663` real + `141` live Canaries).

---

## Details

### The Problem & Real-World Failure Example

1. **Confirmation Bias & Upstream Auto-Link False Positives**: Sefaria's automated links included wrong chapters and superficial keyword echoes (`Megillah 7a` for `"מגילה יוד."`, `Genesis 22:1` for `Genesis 40:1`, `Daniel 2:39` for `Daniel 7:6`), while keyword search matched superficial phrases (`Peri Tzadik` quoting `ישת חושך סתרו` instead of `Psalms 18:12`, or `Zohar Mishpatim` sharing two words with another verse).
2. **Quota Spikes & Multi-Message Transcript Parsing Gaps**: Spawning `33` paired verification workers in one burst hit `429 RESOURCE_EXHAUSTED` rate limits, and when multiple subagent replies arrived batched inside a single transcript step's `<SYSTEM_MESSAGE>`, greedy `re.search` skipped all but the final JSON payload.
3. **Full Re-Verification Cost After Targeted Repairs**: After fixing range-shifted Tanach verses (`3,523` repaired refs in SQLite) and expanding long commentary excerpts from `540` to `950` chars, re-verifying all `2,484` items would duplicate work on ~1,700 completely unchanged pairs.

### Root Cause

- Verification had to guarantee true epistemic independence (zero leaked rationale or *girsa* notes from `shem-author`), deterministic measurement of verifier rigor (negative Canaries), and content-addressed incrementality across pipeline rebuilds.

### The Clever Fix

1. **Strict Context-Isolation Protocol** ([prepare_citation_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_blind_batches.py), [DESIGN.md](../DESIGN.md)):
   - `shem-author`'s rationales, internal IDs, and `g` (*girsa*) hints are stripped completely before creating `blind_XX.json`.
   - `blind-mashgiach` receives only `sm_he` (raw passage window `[-200..+220]` chars snapped to whitespace), `anchor`, `sref`, `tgt_he` (from local SQLite with *nikud*/*taamim* stripped unless `נקוד`/`שלשלת`/`טעם` is discussed), and an optional bare `diyuk` word.
   - Prompts strictly forbid reading `blind_internal_key.json`, `resolved_citations.json`, `extracted/`, or `data/`, or calling `search_web`.
   - Every response must record independent Hebrew summaries (`src_claim`, `tgt_claim`) before rendering `"accepted"`, `"accepted_with_girsa_note"`, or `"rejected"`; accepted parallels additionally require `conceptual_depth >= 3` and `total >= 7/10`.
2. **Shuffled Negative Canary Decoys & Hard `< 3%` Abort Gate**:
   - `prepare_citation_blind_batches.py` injects `ceil(0.06 * seq)` real Sefaria passages with `< 0.08` overlap (`141` Canaries out of `2,484` items), shuffled uniformly into real envelopes.
   - `merge_extracted_citations.py` computes the Canary false-acceptance rate and aborts immediately if `>= 3.0%` (latest run: **`0/141` = `0.00%`** false accepts; initial parallels run: `8/8` = `100%` rejected).
3. **Deterministic Exact Bypass (`0` Tokens)**:
   - Unmodified `direct_quote` items with `>= 0.80` overlap, `>= 3` content words, no `diyuk`, and no *girsa* note (`579` citations) are deterministically audited and verified (`audited` in `audits.json`) at `0` LLM tokens, alongside `234` `External:` circle items.
4. **Content-Addressed Verdict Snapshot & Wave-Throttled Delta Execution**:
   - Before regenerating blind batches, verdicts are snapshotted by exact payload quad (`sm_he||anchor||sref||tgt_he`) and accepted triple (`sm_he||anchor||sref` restricted to unchanged SQLite `sref`s not in `repaired_srefs`).
   - Matching unchanged items (`1,249` quads + `431` accepted triples = `1,680`) are preserved cleanly, while previously rejected items, repaired SQLite refs (`62`), newly un-truncated excerpts (`601`), and `141` live Canaries (`804` delta items across `39` compact ~30 KB batches) run in throttled `10`-worker waves and are collected using non-greedy `re.finditer` transcript parsing.

### Key Scripts, Functions & Data Artifacts

- [scripts/prepare_citation_blind_batches.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/prepare_citation_blind_batches.py) — Deterministic exact bypass + Canary injector + SHA-256 `input_payload_sha256` key builder.
- [scripts/merge_extracted_citations.py](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/scripts/merge_extracted_citations.py) — `< 3%` Canary gate, verdict compiler, and immutable receipt builder.
- [data/audits/index.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/data/audits/index.json) — Section-sharded permanent audit index (`chanukah.json`, `vayeshev.json`, `global.json`, originally `3,820` receipts from the monolithic store) linking every shard connection to its SHA-256 blind input hash and independent verifier claims.
- [local_db/citation_completeness_key.json](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/local_db/citation_completeness_key.json) — Tracked key for `cit_comp_verdicts_*.json` (`blind_acc=1444`, `blind_girsa=503`, `blind_rej=396`, `canary_rej=141`).

### Verification & Regression Gates

- `verify_stage_outputs.py --stage blind` checks that `100%` of `bid`s (`2,484/2,484`) exist with non-blank `src_claim`/`tgt_claim` (`>= 8` chars) and valid verdict enums before `merge_extracted_citations.py` is allowed to run.
- `merge_extracted_citations.py` hard-aborts on `Canary false_accept >= 3%` (`0/141 = 0.00%`).
