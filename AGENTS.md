# Shem MiShmuel Workspace Guidelines

1. **English Documentation in Plain Text**:
   - All engineering, design, review, and specification documents (`README.md`, `AGENTS.md`, `docs/*.md`, `local_db/AUTHOR_SPEC.md`, `local_db/logs/*.md`, and `.agents/skills/**/*.md`) must be written in clear **English** plain text/Markdown.
   - Avoid LaTeX math delimiters (`$...$`, `$$...$$`) in documentation and chat prose for inline comparisons, counts, or simple formulas; use plain text or Unicode (`>= 0.85`, `log(1 + N / df_anchor)`, `2.5x–3x`).
   - All *sefer* corpus content in `data/` must remain strictly in Rabbinic Hebrew (with unpointed display headers and consonant-locked `source_nikud`).

2. **Git Commit Discipline (Separate Logic vs. Data Commits)**:
   - Every meaningful change in this repository must be committed to Git with a detailed, multi-line commit message explaining *what* changed and *why*.
   - **Never mix code/logic/documentation changes with `data/` changes in the same commit**:
     - Commit changes to `scripts/`, `schema/`, `web/`, `.agents/`, `docs/`, `README.md`, `AGENTS.md`, `.gitignore`, and `local_db/AUTHOR_SPEC.md` in dedicated **code/docs** commits.
     - Commit generated or updated JSON shards, indexes, audits, and pipeline logs (`data/`, `local_db/logs/`, `local_db/authored/`, `local_db/blind_verdicts/`, `local_db/blind_internal_key.json`) in separate **data** commits.

3. **Completeness, Retry & Failure-Logging Discipline**:
   - When assembling or updating any range of *Shem MiShmuel*, use the `.agents/skills/shem-mishmuel-pipeline` skill and run `verify_stage_outputs.py` (`--stage ingest`, `--stage author`, `--stage blind`, `--stage post-merge`) plus `scripts/validate_data.py` so missing/blank items are retried before assembly and anomalies are recorded in `local_db/logs/pipeline_issues.jsonl`.
