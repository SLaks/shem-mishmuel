"""Declarative Data, Index, Learning-Store & Build Scale Budgets (`smlib.scale_budgets`).

Single source of truth for self-triggering scale ratchets across the 6 -> 68 section
expansion of *Shem MiShmuel*. Evaluated automatically by:
  - `scripts/validate_data.py` (blocking CI and Step 7 import gate on `exceeded`)
  - `scripts/audit_corpus_health.py` (proactive early warnings on `warn`)
  - `tests/js/corpus-smoke.contract.ts` and `tests/python/` unit tests

Each `ScaleBudgetRule` carries an actionable `remediation_skill` pointer and concrete
`remediation_action` instructions, plus an optional `superseded_when_path_exists`
handoff path so that once an agent implements the prescribed sharding refactor,
the monolithic budget cleanly transitions to `"superseded"`.
"""

from __future__ import annotations

import gzip
from pathlib import Path
import re

from .schemas import ScaleBudgetCheckResult, ScaleBudgetReport, ScaleBudgetRule, ScaleBudgetStatus

ROOT = Path(__file__).resolve().parents[2]

# Heuristic pattern matching Vite/Rollup hashed JS chunks generated from `/data/**/*.json`
# (which embed top-level corpus JSON keys such as `maamar_id`, `sefaria_segment_ref`, or `locus_count`).
_BUNDLED_CORPUS_JSON_MARKERS: tuple[bytes, ...] = (
    b"sefaria_segment_ref",
    b"citations_verified_deterministic",
    b"sources_shard_pattern",
    b"halacha_bridge_graph",
)
_APP_ENTRY_CHUNK_RE = re.compile(r"^(?:main|index|demo|d[123]-)[A-Za-z0-9_-]*\.js$")

SCALE_BUDGET_RULES: tuple[ScaleBudgetRule, ...] = (
    ScaleBudgetRule(
        budget_id="dist_assets_bundle_ceiling",
        target_glob="dist/assets",
        metric="dir_total_bytes",
        warn_threshold=3_500_000,
        hard_limit=5_000_000,
        optional_target=True,
        remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Keep all data/**/*.json out of Vite/Rollup imports (never use import.meta.glob on /data/); "
            "if compiled application code in dist/assets approaches 3.5-5.0 MB, split secondary routes "
            "(TopicsView, SourcesView, GraphNodeView, StudyHubModal) with React.lazy()."
        ),
    ),
    ScaleBudgetRule(
        budget_id="dist_index_html_gzip_ceiling",
        target_glob="dist/index.html",
        metric="gzip_bytes",
        warn_threshold=45 * 1024,
        hard_limit=65 * 1024,
        optional_target=True,
        remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Embedded <script id='sm-url-hashes'> in dist/index.html approaches 45-65 KB gzipped: "
            "keep only top-level entrypoints + /data/asset_manifest.json?v=<sha8> + public/* + /sw.js "
            "embedded directly in index.html while resolving per-discourse /data/maamarim/** hashes "
            "from the content-hashed /data/asset_manifest.json?v=<sha8>."
        ),
    ),
    ScaleBudgetRule(
        budget_id="deployed_static_data_total_ceiling",
        target_glob="dist/data",
        metric="dir_total_bytes",
        warn_threshold=600_000_000,
        hard_limit=800_000_000,
        optional_target=True,
        remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Total minified dist/data approaches GitHub Pages' 1 GB artifact limit: omit or archive "
            "data/audits/*.json out of dist/data (or split per-maamar compact audit summaries) and "
            "enable compact short-key wire projections before exceeding 800 MB."
        ),
    ),
    ScaleBudgetRule(
        budget_id="graph_topology_gzip_ceiling",
        target_glob="data/indexes/graph_topology.json",
        metric="gzip_bytes",
        warn_threshold=300 * 1024,
        hard_limit=350 * 1024,
        superseded_when_path_exists="data/indexes/graph_topology_compact.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Move verbose edge snippets/titles out of build_graph_topology() in scripts/smlib/corpus_commit.py "
            "into data/indexes/graph_details/{section_id}.json and encode global topology nodes/edges as "
            "compact integer-indexed tables (or emit data/indexes/graph_topology_compact.json) under 300 KB gzipped."
        ),
    ),
    ScaleBudgetRule(
        budget_id="beit_midrash_graph_raw_ceiling",
        target_glob="data/indexes/graph.json",
        metric="raw_bytes",
        warn_threshold=6_000_000,
        hard_limit=8_500_000,
        superseded_when_path_exists="data/indexes/graph_pillars/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/graph.json by study-goal subtab in scripts/build_beit_midrash_graph.py and "
            "scripts/smlib/corpus_commit.py into data/indexes/graph_pillars/{bridges,meshalim,lineage,expounders,echoes}.json "
            "+ data/indexes/graph_pillars/manifest.json, and update TopicsView.tsx / App.tsx to lazy-load only the active pillar."
        ),
    ),
    ScaleBudgetRule(
        budget_id="cross_year_matrix_raw_ceiling",
        target_glob="data/indexes/cross_year_matrix.json",
        metric="raw_bytes",
        warn_threshold=6_000_000,
        hard_limit=8_500_000,
        superseded_when_path_exists="data/indexes/cross_year/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/cross_year_matrix.json per section in scripts/smlib/corpus_commit.py into "
            "data/indexes/cross_year/{section_id}.json + data/indexes/cross_year/manifest.json, and update "
            "SeferReader.tsx and TopicsView.tsx to fetch only the active section shard."
        ),
    ),
    ScaleBudgetRule(
        budget_id="kushya_index_raw_ceiling",
        target_glob="data/indexes/kushya_index.json",
        metric="raw_bytes",
        warn_threshold=3_500_000,
        hard_limit=5_500_000,
        superseded_when_path_exists="data/indexes/kushya/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/kushya_index.json per section in scripts/smlib/corpus_commit.py into "
            "data/indexes/kushya/{section_id}.json + compact summary data/indexes/kushya/manifest.json, "
            "and update TopicsView.tsx (/topics/questions) to load question details on section/filter expansion."
        ),
    ),
    ScaleBudgetRule(
        budget_id="concordance_terms_raw_ceiling",
        target_glob="data/indexes/concordance_terms.json",
        metric="raw_bytes",
        warn_threshold=4_000_000,
        hard_limit=6_500_000,
        superseded_when_path_exists="data/indexes/concordance/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/concordance_terms.json by initial Hebrew root letter in scripts/smlib/corpus_commit.py "
            "into data/indexes/concordance/{letter}.json + data/indexes/concordance/manifest.json, and update "
            "WordLookupPopover.tsx to fetch only the clicked token's letter shard."
        ),
    ),
    ScaleBudgetRule(
        budget_id="sources_category_shard_raw_ceiling",
        target_glob="data/indexes/sources/*.json",
        metric="raw_bytes",
        warn_threshold=5_000_000,
        hard_limit=7_500_000,
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Sub-shard oversized data/indexes/sources/<category>.json files (such as splitting tanach.json into "
            "tanach_torah.json, tanach_neviim.json, and tanach_ketuvim.json) in build_sharded_sources_indexes() "
            "inside scripts/smlib/corpus_commit.py while keeping sources_manifest.json book_slug routing updated."
        ),
    ),
    ScaleBudgetRule(
        budget_id="full_text_search_shard_count_trigger",
        target_glob="data/maamarim/**/*.json",
        metric="file_count",
        warn_threshold=600,
        hard_limit=850,
        superseded_when_path_exists="data/indexes/search/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-web-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Emit prebuilt per-volume inverted/posting search shards (data/indexes/search/{volume_id}.json + "
            "data/indexes/search/manifest.json) in scripts/smlib/corpus_commit.py and update SearchModal.tsx / "
            "web/search-matcher.ts to query posting shards instead of prefetchAllMaamarim() across all discourse files."
        ),
    ),
    ScaleBudgetRule(
        budget_id="pipeline_learning_raw_ceiling",
        target_glob="local_db/pipeline_learning.json",
        metric="raw_bytes",
        warn_threshold=7_500_000,
        hard_limit=10_000_000,
        optional_target=True,
        superseded_when_path_exists="local_db/pipeline_learning/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Run `uv run python scripts/pipeline_learning_cli.py --compact` first; if compacted size still exceeds "
            "10 MB (or locked write exceeds 1.5s), shard AdaptiveLearningStore per pipeline into "
            "local_db/pipeline_learning/{pipeline_id}.json + local_db/pipeline_learning/manifest.json with per-pipeline locks."
        ),
    ),
    ScaleBudgetRule(
        budget_id="sugya_dossiers_raw_ceiling",
        target_glob="data/indexes/sugya_dossiers.json",
        metric="raw_bytes",
        warn_threshold=3_500_000,
        hard_limit=5_500_000,
        optional_target=True,
        superseded_when_path_exists="data/indexes/sugya_dossiers/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/sugya_dossiers.json by canonical anchor corpus in scripts/smlib/corpus_commit.py "
            "into data/indexes/sugya_dossiers/{corpus_id}.json + data/indexes/sugya_dossiers/manifest.json."
        ),
    ),
    ScaleBudgetRule(
        budget_id="blueprint_matches_raw_ceiling",
        target_glob="data/indexes/blueprint_matches.json",
        metric="raw_bytes",
        warn_threshold=2_500_000,
        hard_limit=4_000_000,
        optional_target=True,
        superseded_when_path_exists="data/indexes/blueprint_matches/manifest.json",
        remediation_skill=".agents/skills/shem-mishmuel-python-dev/SKILL.md#scale-budgets",
        remediation_action=(
            "Shard data/indexes/blueprint_matches.json by section_id in scripts/smlib/corpus_commit.py "
            "into data/indexes/blueprint_matches/{section_id}.json + data/indexes/blueprint_matches/manifest.json."
        ),
    ),
)

RULES_BY_ID: dict[str, ScaleBudgetRule] = {r.budget_id: r for r in SCALE_BUDGET_RULES}


def _classify_value(val: int, rule: ScaleBudgetRule) -> ScaleBudgetStatus:
    if val >= rule.hard_limit:
        return "exceeded"
    if val >= rule.warn_threshold:
        return "warn"
    return "ok"


def find_bundled_corpus_chunks_in_dist_assets(dist_assets_dir: Path) -> tuple[str, ...]:
    """Detect any Vite/Rollup JS chunks inside `dist/assets/` that embed corpus `data/**/*.json` payloads."""
    if not dist_assets_dir.is_dir():
        return ()
    offenders: list[str] = []
    for js_file in sorted(dist_assets_dir.glob("*.js")):
        if _APP_ENTRY_CHUNK_RE.match(js_file.name):
            continue
        raw = js_file.read_bytes()
        if any(marker in raw for marker in _BUNDLED_CORPUS_JSON_MARKERS):
            offenders.append(js_file.name)
    return tuple(offenders)


def evaluate_scale_budgets(
    *,
    repo_root: Path | None = None,
    include_build_outputs: bool = True,
    rules: tuple[ScaleBudgetRule, ...] = SCALE_BUDGET_RULES,
) -> ScaleBudgetReport:
    """Evaluate all declarative scale budgets against `repo_root` (defaults to repository root)."""
    root = ROOT if repo_root is None else Path(repo_root)
    results: list[ScaleBudgetCheckResult] = []

    for rule in rules:
        if not include_build_outputs and rule.target_glob.startswith("dist/"):
            continue

        if rule.superseded_when_path_exists:
            sup_path = root / rule.superseded_when_path_exists
            if sup_path.exists():
                results.append(
                    ScaleBudgetCheckResult(
                        budget_id=rule.budget_id,
                        subject_path=rule.target_glob,
                        metric=rule.metric,
                        status="superseded",
                        measured_value=0,
                        warn_threshold=rule.warn_threshold,
                        hard_limit=rule.hard_limit,
                        remediation_skill=rule.remediation_skill,
                        remediation_action=rule.remediation_action,
                    )
                )
                continue

        if rule.metric == "dir_total_bytes":
            target_dir = root / rule.target_glob
            if not target_dir.is_dir():
                status: ScaleBudgetStatus = "missing_optional" if rule.optional_target else "exceeded"
                results.append(
                    ScaleBudgetCheckResult(
                        budget_id=rule.budget_id,
                        subject_path=rule.target_glob,
                        metric=rule.metric,
                        status=status,
                        measured_value=0,
                        warn_threshold=rule.warn_threshold,
                        hard_limit=rule.hard_limit,
                        remediation_skill=rule.remediation_skill,
                        remediation_action=rule.remediation_action,
                    )
                )
                continue
            total_b = sum(f.stat().st_size for f in target_dir.rglob("*") if f.is_file())
            results.append(
                ScaleBudgetCheckResult(
                    budget_id=rule.budget_id,
                    subject_path=rule.target_glob,
                    metric=rule.metric,
                    status=_classify_value(total_b, rule),
                    measured_value=total_b,
                    warn_threshold=rule.warn_threshold,
                    hard_limit=rule.hard_limit,
                    remediation_skill=rule.remediation_skill,
                    remediation_action=rule.remediation_action,
                )
            )
            continue

        if rule.metric == "file_count":
            matched_files = sorted(f for f in root.glob(rule.target_glob) if f.is_file())
            cnt = len(matched_files)
            results.append(
                ScaleBudgetCheckResult(
                    budget_id=rule.budget_id,
                    subject_path=rule.target_glob,
                    metric=rule.metric,
                    status=_classify_value(cnt, rule),
                    measured_value=cnt,
                    warn_threshold=rule.warn_threshold,
                    hard_limit=rule.hard_limit,
                    remediation_skill=rule.remediation_skill,
                    remediation_action=rule.remediation_action,
                )
            )
            continue

        has_wildcard = any(ch in rule.target_glob for ch in ("*", "?", "["))
        candidates = (
            sorted(f for f in root.glob(rule.target_glob) if f.is_file())
            if has_wildcard
            else ([root / rule.target_glob] if (root / rule.target_glob).is_file() else [])
        )
        if not candidates:
            status: ScaleBudgetStatus = "missing_optional" if rule.optional_target else "exceeded"
            results.append(
                ScaleBudgetCheckResult(
                    budget_id=rule.budget_id,
                    subject_path=rule.target_glob,
                    metric=rule.metric,
                    status=status,
                    measured_value=0,
                    warn_threshold=rule.warn_threshold,
                    hard_limit=rule.hard_limit,
                    remediation_skill=rule.remediation_skill,
                    remediation_action=rule.remediation_action,
                )
            )
            continue

        for fp in candidates:
            rel_str = fp.resolve().relative_to(root.resolve()).as_posix()
            if rule.metric == "raw_bytes":
                val = fp.stat().st_size
            else:
                val = len(gzip.compress(fp.read_bytes(), compresslevel=6))
            results.append(
                ScaleBudgetCheckResult(
                    budget_id=rule.budget_id,
                    subject_path=rel_str,
                    metric=rule.metric,
                    status=_classify_value(val, rule),
                    measured_value=val,
                    warn_threshold=rule.warn_threshold,
                    hard_limit=rule.hard_limit,
                    remediation_skill=rule.remediation_skill,
                    remediation_action=rule.remediation_action,
                )
            )

    bundled_chunks = (
        find_bundled_corpus_chunks_in_dist_assets(root / "dist" / "assets") if include_build_outputs else ()
    )
    return ScaleBudgetReport(
        results=tuple(results),
        bundled_corpus_chunks_in_dist_assets=bundled_chunks,
    )


def format_exceeded_budget_error(res: ScaleBudgetCheckResult) -> str:
    """Format a blocking validation message with explicit sharding instructions and skill anchor."""
    return (
        f"[{res.budget_id}] {res.subject_path} {res.metric}={res.measured_value:,} "
        f"exceeds hard_limit={res.hard_limit:,} (warn={res.warn_threshold:,}). "
        f"Required sharding refactor ({res.remediation_skill}): {res.remediation_action}"
    )


def format_warn_budget_notice(res: ScaleBudgetCheckResult) -> str:
    """Format an early-warning telemetry notice when a growing artifact crosses `warn_threshold`."""
    return (
        f"[{res.budget_id}] {res.subject_path} {res.metric}={res.measured_value:,} "
        f">= warn_threshold={res.warn_threshold:,} (hard_limit={res.hard_limit:,}). "
        f"Plan sharding per {res.remediation_skill}: {res.remediation_action}"
    )


__all__ = [
    "RULES_BY_ID",
    "SCALE_BUDGET_RULES",
    "evaluate_scale_budgets",
    "find_bundled_corpus_chunks_in_dist_assets",
    "format_exceeded_budget_error",
    "format_warn_budget_notice",
]
