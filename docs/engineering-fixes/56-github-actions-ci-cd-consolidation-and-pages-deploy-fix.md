# 56 — GitHub Actions CI/CD Consolidation, Parallelization & Pages Deploy Fix

## Summary

Consolidates three fragmented GitHub Actions workflows (`deploy-pages.yml`, `js-tests.yml`, and `python-tests.yml`) into a single unified [ci.yml](../../.github/workflows/ci.yml) pipeline backed by two local composite actions ([setup-python-uv](../../.github/actions/setup-python-uv/action.yml) and [setup-node-deps](../../.github/actions/setup-node-deps/action.yml)), upgrades every action to Node 24 native releases, eliminates redundant cross-workflow setup and Playwright OS dependency installs, runs Python optimized (`PYTHONOPTIMIZE=1`) and Playwright E2E checks in parallel across PRs and `main`, and fixes the recurring `actions/deploy-pages` `Found 0 artifact(s)` race condition by separating artifact upload (`web-checks`) from deployment (`deploy`).

---

## Details

### 1. Root Cause & Fix for the Recurring GitHub Pages Deploy Error

- **Failure Mode**: Runs `49616685997` and `49604592725` (attempt 1) passed `npm run build` and `actions/upload-pages-artifact@v3` (`Artifact github-pages has been successfully uploaded!`), then failed `19 ms` later inside `actions/deploy-pages@v4` with:
  - `Fetching artifact metadata for "github-pages" in this workflow run`
  - `Found 0 artifact(s)`
  - `Error: No artifacts named "github-pages" were found for this workflow run.`
- **Root Cause**: Inspection of `actions/deploy-pages` (`v5.0.1` `src/internal/api-client.js`) confirmed that `getArtifactMetadata()` calls `artifactClient.listArtifacts()` once with zero retry. Running `upload-pages-artifact` and `deploy-pages` back-to-back in the **same job** exposes an eventual-consistency race in GitHub's Twirp ArtifactService between upload finalization and immediate listing.
- **Fix**:
  - Moved `actions/upload-pages-artifact@v5` into the `web-checks` job (with `include-hidden-files: true` so `dist/.nojekyll` is preserved while `.git`/`.github` stay excluded).
  - Moved `actions/deploy-pages@v5` into a separate `deploy` job gated by `needs: [python-quality, python-tests, web-checks, web-e2e]` and `if: (github.event_name == 'push' && github.ref == 'refs/heads/main') || github.event_name == 'workflow_dispatch'`, giving ArtifactService a clean job-handoff boundary and ensuring Pages never deploys if Python tests, JS checks, or Playwright E2E tests fail.
  - Scoped `pages: write` and `id-token: write` permissions exclusively to the `deploy` job (workflow-level `permissions: contents: read`), and removed the unused `actions/configure-pages` step (custom domain via `public/CNAME` and root `/`).

### 2. Deduplication & Node 24 Native Actions

- **Local Composite Actions**:
  - [.github/actions/setup-python-uv/action.yml](../../.github/actions/setup-python-uv/action.yml): wraps `astral-sh/setup-uv@v10.4.2` (`python-version: "3.11"`, `enable-cache: true`, `cache-dependency-glob: "uv.lock"`) + `uv sync --locked` (note `setup-uv` publishes exact semver tags such as `v10.4.2` rather than a floating `v10` tag).
  - [.github/actions/setup-node-deps/action.yml](../../.github/actions/setup-node-deps/action.yml): wraps `actions/setup-node@v7` (`node-version-file: ".node-version"`, `cache: "npm"`) + `npm ci`, eliminating the previous node-version drift (`"22"` in `deploy-pages.yml` vs. `.node-version` `24` in `js-tests.yml`).
- **Node 24 Action Upgrades**: Upgraded all workflow and composite actions to Node 24 native tags (`actions/checkout@v7`, `actions/setup-node@v7`, `astral-sh/setup-uv@v10.4.2`, `actions/cache@v6`, `actions/upload-artifact@v7`, `actions/upload-pages-artifact@v5`, `actions/deploy-pages@v5`), clearing all Node 20 deprecation warnings.

### 3. Parallelization & Redundancy Elimination

- **Single-Run `python-quality` Job**: Runs `ruff format --check`, `ruff check`, `ty check --python-platform linux`, `ty check --python-platform win32`, `scripts/verify_docs.py`, and `scripts/validate_data.py` once on `ubuntu-latest` instead of duplicating `validate_data.py` across 3 jobs/workflows and lint/typecheck/docs across 2 OS runners.
- **4-Way Parallel `python-tests` Matrix**: Runs `[ubuntu-latest, windows-latest]` x `[standard, optimized]` (`PYTHONOPTIMIZE=1` in `optimized` mode) via `uv run pytest -n auto`, replacing single-threaded `python -O -m unittest` (`54–70s`) with 4-worker parallel `pytest-xdist` execution while keeping `__debug__ == False` across workers and spawned `--self-test` subprocesses.
- **Cached, Sharded `web-e2e` Job**: Caches `~/.cache/ms-playwright` via `actions/cache@v6` keyed on the installed `@playwright/test` version from `node_modules/@playwright/test/package.json`, installs `--only-shell chromium` without `--with-deps` (eliminating `~38–55s` of redundant `apt-get` font downloads on `ubuntu-24.04`), shards Playwright E2E tests 2 ways (`--shard=1/2` and `--shard=2/2`) across both PRs and `main`, and uploads `playwright-report/` on failure (`retention-days: 7`).
- **Concurrency & Timeouts**: Cancels superseded PR runs automatically (`cancel-in-progress` gated by `github.ref != 'refs/heads/main'`) while preserving `main` builds and serializing `pages` deployments (`cancel-in-progress: false`), with `timeout-minutes` bounds (`10–15m`) on every job.
