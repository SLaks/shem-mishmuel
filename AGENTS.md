# Shem MiShmuel Workspace Guidelines

1. **English Documentation in Plain Text**:
   - All engineering, design, review, and specification documents (`README.md`, `AGENTS.md`, `docs/**/*.md`, `local_db/AUTHOR_SPEC.md`, `local_db/logs/*.md`, and `.agents/skills/**/*.md`) must be written in clear **English** plain text/Markdown.
   - Avoid LaTeX math delimiters (`$...$`, `$$...$$`) in documentation and chat prose for inline comparisons, counts, or simple formulas; use plain text or Unicode (`>= 0.85`, `log(1 + N / df_anchor)`, `2.5x–3x`).
   - All *sefer* corpus content in `data/` must remain strictly in Rabbinic Hebrew (with unpointed display headers and consonant-locked `source_nikud`).

2. **Git Commit Discipline (Separate Logic vs. Data Commits)**:
   - Every meaningful change in this repository must be committed to Git with a detailed, multi-line commit message explaining *what* changed and *why*.
   - **Never mix code/logic/documentation changes with `data/` changes in the same commit**:
     - Commit changes to `scripts/`, `schema/`, `web/`, `.agents/`, `docs/`, `README.md`, `AGENTS.md`, `.gitignore`, and `local_db/AUTHOR_SPEC.md` in dedicated **code/docs** commits.
     - Commit generated or updated JSON shards, indexes, audits, and pipeline logs (`data/`, `local_db/logs/`, `local_db/authored/`, `local_db/blind_verdicts/`, `local_db/blind_internal_key.json`) in separate **data** commits.

3. **Completeness, Retry & Failure-Logging Discipline**:
   - When assembling or updating any range of *Shem MiShmuel*, use the `.agents/skills/shem-mishmuel-pipeline` skill, run the Step 6B vague-attribution pipeline (`scripts/extract_vague_refs.py` + `scripts/fetch_vague_sefaria_candidates.py` + `scripts/select_and_prepare_vague_blind.py` + `scripts/merge_vague_citations.py`) scoped to `--run-dir`, and run `verify_stage_outputs.py` (`--stage ingest`, `--stage author`, `--stage blind`, `--stage vague-author`, `--stage vague-blind`, and `--stage post-merge --require-vague-pass`) plus `scripts/validate_data.py` so missing/blank items are retried before assembly and anomalies are recorded in `local_db/logs/pipeline_issues.jsonl`.

4. **Engineering Fixes Knowledge Base Maintenance**:
   - Maintain `docs/engineering-fixes/` alongside [docs/engineering-fixes/INDEX.md](file:///c:/Users/SSL/Development/Vibe/shem-mishmuel/docs/engineering-fixes/INDEX.md) as the living technical record of non-obvious bug fixes, retrieval/vocalization/alignment algorithms, UI/BiDi solutions, and pipeline safeguards.
   - Whenever you implement a new fix, extend an existing resolver or UI subsystem, or add a new validation gate, either update the relevant numbered document in `docs/engineering-fixes/` (`## Summary` first, `## Details` below) or add a new sequential `NN-<slug>.md` file and update `docs/engineering-fixes/INDEX.md` with its categorized summary and link.
   - Run `python scripts/verify_docs.py` before committing code or documentation changes, and include all `docs/engineering-fixes/` updates in dedicated **code/docs** Git commits (never mixed with `data/` diffs).
