---
name: shem-mishmuel-deep-code-review
description: Deep, evidence-backed codebase review and 2-round adversarial engineering debate methodology for Shem MiShmuel. Combines automated AST/duplication census, live pytest-cov coverage measurement, SQLite EXPLAIN QUERY PLAN checks, live adaptive-learning store inspection, 4 parallel specialist research subagents (SSOT & Pipeline Completeness, Accuracy & Adaptive Learning, Reliability & 68-Volume Performance, Test Coverage & Creative Quality), direct spot-verification, and a 2-round Architect vs. Pragmatic Skeptic debate producing a prioritized multi-wave report and separate data-remediation prompt. Activate whenever the user asks for an in-depth codebase review, architecture audit, or engineering debate.
---

# Shem MiShmuel Deep Codebase Review & Adversarial Debate Methodology

Use this skill whenever the user asks for an in-depth, creative, end-to-end review of the Python (or full-stack) codebase and an engineering debate report. Every claim in the final report MUST be directly verified against live files, telemetry, or SQLite query plans — zero hand-waving and zero unverified line numbers.

## Anti-Hang & Hygiene Rules (Mandatory)
- Pair every `invoke_subagent` wave with a one-shot conditional `schedule(DurationSeconds=180..240, TimerCondition=<id or "any">, Prompt=...)` watchdog timer and end the turn cleanly (zero polling loops).
- Pass `NotificationTimeoutSeconds` on every non-daemon `run_command` (`60–120s` quick checks, `240–300s` full coverage runs) and always use `git --no-pager`.
- Never mutate tracked repository files during the audit phase; store census scripts, `coverage.json`, and the debate dossier under `<appDataDir>/brain/<conversation-id>/scratch/`.

---

## Phase 1 — Automated Quantitative Baseline (Parallel)

Run these four read-only telemetry passes in parallel on Turn 1:
1. **Live Coverage Measurement**:
   `uv run pytest -n auto --cov=scripts --cov=.agents/skills/shem-mishmuel-pipeline/scripts --cov-branch --cov-report=term-missing:skip-covered --cov-report=json:<scratch>/coverage.json -q`
   Capture overall statement coverage, any live test failures on `HEAD`, the 0%–25% coverage desert, and the top 25 files by missed statements.
2. **Static Toolchain & Zero-JS Baseline**:
   `uv run ruff check --statistics`, `uv run ty check`, and `npm run check` (`check:no-js` + 4-project `tsc` + `eslint --max-warnings=0` + `test:unit`).
3. **AST & Pattern Census Script (`<scratch>/census.py`)**:
   Scan all active Python files (`scripts/`, `.agents/skills/*/scripts/`, excluding `legacy/` and `__pycache__`) for:
   - Total files, total LOC, top 20 monoliths, longest functions (`>= 120` lines).
   - Duplicate function names, duplicate module-level constants, duplicate regex literals across files.
   - Broad short `except Exception` handlers, direct stdlib `json.loads`/`json.load` counts, raw `open(..., "w")` writes, and `dict[str, Any]` return density.
   - `AdaptiveLearningStore` & `smlib.adaptive_patterns` call graph (verifying every `PIPELINE_POLICIES` bucket and `adaptive_patterns_seed.json` group has both active dynamic readers and post-Canary writers, flagging any `import`-time frozen snapshots or seed-only `get_seed_pattern_*` validator bypasses, and classifying remaining hardcoded regexes/sets into true Unicode/phonological invariants vs. domain heuristics).
   - Validator parity & un-replayed override drift: compare `validate_batch.py` / `repair_*.py` checks against `validate_data.py` and scan live `data/maamarim/**/*.json` (`segments[].rashei_tevos`, `glosses_he`, `citations`, `editorial`) for stale artifacts left behind by earlier `local_db/*_overrides.json` cleanups.
4. **Live Data & DB Telemetry (Read-Only)**:
   - Inspect `local_db/pipeline_learning.json` for `promoted`/`pinned` anomalies (poisoned authority cues, corrupted work priors, key-format mismatches, 0-entry canary pools, `< 15%` channel precision collapses).
   - Run `EXPLAIN QUERY PLAN` on hot queries in `local_db/sefaria.sqlite` and `local_db/citation_graph.sqlite` to spot full table scans (`SCAN ...`).

---

## Phase 2 — Four Parallel Specialist `research` Auditors

Dispatch 4 read-only `research` subagents in parallel (pointing each to `<scratch>/census.json` + `<scratch>/coverage.json`) with crisp, non-overlapping mandates:

1. **SSOT, Duplication & Future-Import Pipeline Completeness Auditor**:
   - Compare every standalone feature, enrichment, repair, index builder, and audit script against `smlib.pipeline_manifest.PIPELINE_STAGES`, `.agents/skills/shem-mishmuel-pipeline/SKILL.md`, `assemble_and_merge.py`, `verify_stage_outputs.py`, `validate_batch.py`, `corpus_commit.py`, `enrich_corpus_post_import.py`, and `validate_data.py`.
   - Flag any stage that bypasses `corpus_commit` / `shard_finalizer`, loses data on shard re-compile, or runs in the wrong order.
   - Separate genuine divergent duplicate functions/regexes from thin backward-compat shims; audit Option-C vs. Standalone sibling parity and raw untyped contract reads.
2. **Accuracy, Adaptive Learning & 68-Volume Generalizability Auditor**:
   - Audit every pipeline and rule list in `AdaptiveLearningStore.PIPELINE_POLICIES` for closed-loop parity (writer exists? reader exists? exact key/payload codec match? survivorship bias or global over-banning? `run_id` collisions? unsaved in-memory mutations?).
   - Hunt for early-section assumptions that break across all 68 volumes (pilot-section verse literals in splitters/matchers, 1-letter-only proclitic stripping that misses 2-letter compound proclitics like `שבי"ז -> שבשבע עשרה`, 2-letter preposition proclitic collisions like `מן`/`על`/`אל`/`של` vs. `שמן`/`בעל`/`מלא`, Chumash Bereishis–Devarim, Moedim, Arba Parshiyos, Yerushalmi, Halacha/Rambam/Shulchan Aruch, two-word Zohar Parshiyot, alphabetical starvation in Phase 3 indexes).
3. **Reliability, Robustness, Performance & 68-Volume Scalability Auditor**:
   - Check every blind merger for missing-verdict Canary bypasses and trivially detectable decoys; check HTTP `POST` retry policy (`retry_non_idempotent`); check `--dry-run` side-effect leaks; check pre-commit `corpus_epoch` bumps, lock/heartbeat races, and unsorted `.glob()` non-determinism.
   - Model 12x scale (~3,500 shards, ~70K citations): find O(N^2) loops, multi-GB RAM slurps, full SQLite table scans, unbatched per-row commits, and redundant full-corpus shard reloads.
4. **Test Coverage, Guardrails & Creative Engineering Auditor**:
   - Map real `coverage.json` holes and mock-only tests; check `tests/python/_isolation.py`, `test_watchdog_and_codebase_guards.py` (including Zero-JavaScript & strict `tsconfig*.json` enforcement via `scripts/check-no-js.ts` and `eslint.config.ts`), `schema/*.schema.json <-> web/src/types/corpus.ts` parity, `run_affected_checks.py`, `verify_docs.py`, `pyproject.toml`, and `.github/workflows/ci.yml`.
   - Propose 5–8 creative, high-leverage engineering upgrades (zero-token E2E replay, golden scholarly replay ratchets, declarative manifests, dynamic isolation, etc.).

---

## Phase 3 — Direct Spot-Verification & Debate Dossier

Before debating, **directly read** the top 5–8 highest-severity source locations and live `local_db/pipeline_learning.json` entries to confirm 100% accuracy (eliminating any subagent misread). Distill all verified findings into `<scratch>/debate_dossier.md`.

---

## Phase 4 — 2-Round Structured Adversarial Engineering Debate

Launch 2 read-only `research` subagents in parallel against `<scratch>/debate_dossier.md`:
- **Debater A (Systems Architect & Accuracy/Learning Maximizer)**: Champions principled architectural unification, executable typed invariants, closed-loop learning, and 68-volume readiness.
- **Debater B (Pragmatic Staff Engineer & Devil's Advocate)**: Ruthlessly attacks premature abstractions, overfit/poisoned learning lists, refactor-before-coverage risk, and high-churn rewrites; champions P0 reliability/scale stoppers and 80/20 high-ROI wins.

Execute **two rounds**:
1. **Round 1**: Each debater submits an opening position (`<= 900` words) plus 3 pointed challenges to the other side.
2. **Round 2**: Forward each debater's Round 1 statement to the other via `send_message` for direct point-by-point answers, explicit **Concessions**, explicit **Non-Negotiable Holds**, and a converged Wave 0–3 roadmap.

---

## Phase 5 — Adjudicated Report Artifact & Execution Handoff

Write a structured user-facing Markdown artifact (`RequestFeedback: true`) containing:
1. Executive Summary & Quantitative Baseline (exact file/LOC/coverage/DB telemetry).
2. Future-Import Pipeline Completeness Matrix.
3. Debate Point-Counterpoint, Concessions & Adjudicator Rulings on contested trade-offs.
4. Verified Findings by Category with clickable `file:///` links to exact line ranges.
5. Converged 4-Wave Implementation Plan (Wave 0 P0 -> Wave 1 Contracts/E2E -> Wave 2 68-Volume Scale & Domain -> Wave 3 SSOT/Coverage/CI).
6. Clear Decision Points (and, when data-side cleanups are needed, a separate ready-to-paste fresh-session prompt honoring `AGENTS.md` Rule 2 logic-vs-data commit separation).
