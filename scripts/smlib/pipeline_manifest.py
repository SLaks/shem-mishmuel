"""Declarative Shem MiShmuel Import Pipeline Stage Registry (`smlib.pipeline_manifest`).

Single source of truth for all ordered stages of a *Shem MiShmuel* range import,
from range resolution through Option C authoring, post-merge Steps 6A-6F, Phase 2
apparatus, cross-year evolution, post-import cross-corpus enrichment, and Step 7
validation gates.

Verified by `scripts/verify_docs.py` (ensuring `SKILL.md` documents every stage and
every entrypoint exists) and `tests/python/test_e2e_mini_pipeline.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from .schemas import _StrictSchemaModel

ROOT = Path(__file__).resolve().parent.parent.parent

ModelTier = Literal["deterministic", "flash", "inherit"]


class PipelineStageSpec(_StrictSchemaModel):
    """Frozen declarative contract for one stage in the Shem MiShmuel import pipeline."""

    stage_id: str
    step_label: str
    entrypoint: str
    model_tier: ModelTier = "deterministic"
    verifier_stage: str | None = None
    batch_kind: str | None = None
    requires_run_dir: bool = True
    depends_on: tuple[str, ...] = ()
    emitted_artifacts: tuple[str, ...] = ()


PIPELINE_STAGES: tuple[PipelineStageSpec, ...] = (
    PipelineStageSpec(
        stage_id="resolve_range",
        step_label="Step 1",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py",
        requires_run_dir=False,
        emitted_artifacts=("range_plan.json",),
    ),
    PipelineStageSpec(
        stage_id="ingest",
        step_label="Step 2",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/ingest_range.py",
        verifier_stage="ingest",
        depends_on=("resolve_range",),
        emitted_artifacts=("ingest_manifest.json",),
    ),
    PipelineStageSpec(
        stage_id="rt_audit_gate",
        step_label="Step 2",
        entrypoint="scripts/repair_rashei_tevos.py",
        depends_on=("ingest",),
    ),
    PipelineStageSpec(
        stage_id="split",
        step_label="Step 2B",
        entrypoint="scripts/maamar_splitter.py",
        model_tier="flash",
        verifier_stage="split",
        batch_kind="split",
        depends_on=("rt_audit_gate",),
        emitted_artifacts=("split_units.json",),
    ),
    PipelineStageSpec(
        stage_id="prefetch_missing_sources",
        step_label="Step 2.5",
        entrypoint="scripts/prefetch_missing_sources.py",
        depends_on=("split",),
    ),
    PipelineStageSpec(
        stage_id="expand_parallel_corpus",
        step_label="Step 3",
        entrypoint="scripts/expand_parallel_corpus.py",
        requires_run_dir=False,
        depends_on=("prefetch_missing_sources",),
    ),
    PipelineStageSpec(
        stage_id="ingest_otzaria_parallels",
        step_label="Step 3",
        entrypoint="scripts/ingest_otzaria_parallels.py",
        requires_run_dir=False,
        depends_on=("expand_parallel_corpus",),
    ),
    PipelineStageSpec(
        stage_id="repair_sqlite_taxonomy",
        step_label="Step 3",
        entrypoint="scripts/repair_sqlite_taxonomy.py",
        requires_run_dir=False,
        depends_on=("ingest_otzaria_parallels",),
    ),
    PipelineStageSpec(
        stage_id="build_external_cocitations",
        step_label="Step 3",
        entrypoint="scripts/build_external_cocitations.py",
        requires_run_dir=False,
        depends_on=("repair_sqlite_taxonomy",),
    ),
    PipelineStageSpec(
        stage_id="semantic_embeddings",
        step_label="Step 3",
        entrypoint="scripts/semantic_embeddings.py",
        requires_run_dir=False,
        depends_on=("build_external_cocitations",),
    ),
    PipelineStageSpec(
        stage_id="build_compact_packets",
        step_label="Step 3",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/build_compact_packets.py",
        depends_on=("semantic_embeddings",),
        emitted_artifacts=("deterministic_packets.json", "segment_tokens_index.json"),
    ),
    PipelineStageSpec(
        stage_id="author",
        step_label="Step 4",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py",
        model_tier="inherit",
        verifier_stage="author",
        batch_kind="option_c",
        depends_on=("build_compact_packets",),
    ),
    PipelineStageSpec(
        stage_id="verify_and_resolve_extractions",
        step_label="Step 4.5",
        entrypoint="scripts/verify_and_resolve_extractions.py",
        depends_on=("author",),
        emitted_artifacts=("resolved_citations.json", "missing_srefs.json"),
    ),
    PipelineStageSpec(
        stage_id="blind",
        step_label="Step 5",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/prepare_blind_batches.py",
        model_tier="inherit",
        verifier_stage="blind",
        batch_kind="blind",
        depends_on=("verify_and_resolve_extractions",),
        emitted_artifacts=("blind_internal_key.json",),
    ),
    PipelineStageSpec(
        stage_id="assemble_and_merge",
        step_label="Step 6",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/assemble_and_merge.py",
        depends_on=("blind",),
    ),
    PipelineStageSpec(
        stage_id="parallels",
        step_label="Step 6A",
        entrypoint="scripts/parallel_retriever.py",
        model_tier="inherit",
        verifier_stage="parallel-blind",
        batch_kind="parallel_blind",
        depends_on=("assemble_and_merge",),
    ),
    PipelineStageSpec(
        stage_id="vague_extract",
        step_label="Step 6B",
        entrypoint="scripts/extract_vague_refs.py",
        depends_on=("assemble_and_merge",),
    ),
    PipelineStageSpec(
        stage_id="vague_fetch",
        step_label="Step 6B",
        entrypoint="scripts/fetch_vague_sefaria_candidates.py",
        depends_on=("vague_extract",),
    ),
    PipelineStageSpec(
        stage_id="vague_blind",
        step_label="Step 6B",
        entrypoint="scripts/select_and_prepare_vague_blind.py",
        model_tier="flash",
        verifier_stage="vague-blind",
        batch_kind="vague_blind",
        depends_on=("vague_fetch",),
    ),
    PipelineStageSpec(
        stage_id="vague_merge",
        step_label="Step 6B",
        entrypoint="scripts/merge_vague_citations.py",
        depends_on=("vague_blind",),
    ),
    PipelineStageSpec(
        stage_id="external_sources",
        step_label="Step 6C",
        entrypoint="scripts/external_source_resolver.py",
        depends_on=("vague_merge",),
    ),
    PipelineStageSpec(
        stage_id="authority_cue_rescan",
        step_label="Step 6C-bis",
        entrypoint="scripts/authority_cue_scanner.py",
        model_tier="inherit",
        batch_kind="cue_blind",
        depends_on=("external_sources",),
    ),
    PipelineStageSpec(
        stage_id="unresolved_hunter",
        step_label="Step 6C-ter",
        entrypoint="scripts/resolve_unresolved_citations.py",
        model_tier="inherit",
        batch_kind="unresolved_blind",
        depends_on=("authority_cue_rescan",),
    ),
    PipelineStageSpec(
        stage_id="apply_external_source_fixes",
        step_label="Step 6C-ter",
        entrypoint="scripts/apply_external_source_fixes.py",
        requires_run_dir=False,
        depends_on=("unresolved_hunter",),
    ),
    PipelineStageSpec(
        stage_id="typo_detection",
        step_label="Step 6D",
        entrypoint="scripts/detect_typos.py",
        model_tier="inherit",
        verifier_stage="typo-blind",
        batch_kind="typo_blind",
        depends_on=("assemble_and_merge",),
    ),
    PipelineStageSpec(
        stage_id="selfref",
        step_label="Step 6E",
        entrypoint="scripts/temporal_selfref_resolver.py",
        model_tier="inherit",
        verifier_stage="selfref-blind",
        batch_kind="selfref_blind",
        depends_on=("assemble_and_merge",),
    ),
    PipelineStageSpec(
        stage_id="nikud_homographs",
        step_label="Step 6F",
        entrypoint="scripts/repair_nikud_and_homographs.py",
        depends_on=("typo_detection", "selfref"),
    ),
    PipelineStageSpec(
        stage_id="rt_disambig",
        step_label="Step 6F",
        entrypoint="scripts/repair_rashei_tevos.py",
        model_tier="flash",
        batch_kind="rtbatch",
        depends_on=("nikud_homographs",),
    ),
    PipelineStageSpec(
        stage_id="backfill_citations",
        step_label="Step 6F",
        entrypoint="scripts/backfill_discovered_citations.py",
        depends_on=("rt_disambig", "external_sources", "apply_external_source_fixes"),
    ),
    PipelineStageSpec(
        stage_id="citation_expounders",
        step_label="Step 6F",
        entrypoint="scripts/citation_expounder_pipeline.py",
        model_tier="inherit",
        verifier_stage="expounder-s2",
        batch_kind="expounder_s2",
        depends_on=("backfill_citations",),
    ),
    PipelineStageSpec(
        stage_id="phase2_apparatus",
        step_label="Step 6G",
        entrypoint="scripts/enrich_phase2_apparatus.py",
        model_tier="inherit",
        verifier_stage="phase2-blind",
        batch_kind="phase2_expounders2",
        depends_on=("citation_expounders",),
    ),
    PipelineStageSpec(
        stage_id="cross_year_evolution",
        step_label="Step 6H",
        entrypoint="scripts/cross_year_evolution.py",
        model_tier="inherit",
        verifier_stage="cross-year-blind",
        batch_kind="cross_year_blind",
        depends_on=("phase2_apparatus", "selfref"),
    ),
    PipelineStageSpec(
        stage_id="repair_editorial_punct",
        step_label="Step 7",
        entrypoint="scripts/repair_editorial_punct.py",
        depends_on=("cross_year_evolution",),
    ),
    PipelineStageSpec(
        stage_id="enrich_post_import",
        step_label="Step 7",
        entrypoint="scripts/enrich_corpus_post_import.py",
        requires_run_dir=False,
        depends_on=("parallels", "repair_editorial_punct"),
    ),
    PipelineStageSpec(
        stage_id="refresh_audit_fixes",
        step_label="Step 7",
        entrypoint="scripts/refresh_corpus_audit_fixes.py",
        depends_on=("enrich_post_import",),
    ),
    PipelineStageSpec(
        stage_id="optimize_sqlite",
        step_label="Step 7",
        entrypoint="scripts/optimize_sqlite.py",
        requires_run_dir=False,
        depends_on=("refresh_audit_fixes",),
    ),
    PipelineStageSpec(
        stage_id="post_merge_verify",
        step_label="Step 7",
        entrypoint=".agents/skills/shem-mishmuel-pipeline/scripts/verify_stage_outputs.py",
        verifier_stage="post-merge",
        depends_on=(
            "enrich_post_import",
            "refresh_audit_fixes",
            "optimize_sqlite",
            "nikud_homographs",
            "phase2_apparatus",
        ),
    ),
    PipelineStageSpec(
        stage_id="audit_process_gate",
        step_label="Step 7",
        entrypoint="scripts/ingest_user_report.py",
        depends_on=("post_merge_verify",),
    ),
    PipelineStageSpec(
        stage_id="validate_data",
        step_label="Step 7",
        entrypoint="scripts/validate_data.py",
        requires_run_dir=False,
        depends_on=("audit_process_gate",),
    ),
    PipelineStageSpec(
        stage_id="verify_docs",
        step_label="Step 7",
        entrypoint="scripts/verify_docs.py",
        requires_run_dir=False,
        depends_on=("validate_data",),
    ),
)

STAGES_BY_ID: dict[str, PipelineStageSpec] = {s.stage_id: s for s in PIPELINE_STAGES}


def get_stage(stage_id: str) -> PipelineStageSpec:
    """Return the `PipelineStageSpec` for `stage_id`, raising `KeyError` if unknown."""
    return STAGES_BY_ID[stage_id]


def validate_manifest_dag(*, repo_root: Path | None = None) -> list[str]:
    """Validate stage uniqueness, topological dependency ordering, and entrypoint file existence."""
    root = ROOT if repo_root is None else Path(repo_root)
    errors: list[str] = []
    seen_order: dict[str, int] = {}
    for idx, st in enumerate(PIPELINE_STAGES):
        if st.stage_id in seen_order:
            errors.append(f"Duplicate stage_id in PIPELINE_STAGES: {st.stage_id}")
        seen_order[st.stage_id] = idx
        ep = root / st.entrypoint
        if not ep.is_file():
            errors.append(f"Missing entrypoint for stage {st.stage_id}: {st.entrypoint}")
        errors.extend(
            f"Stage {st.stage_id} depends on undeclared or later stage: {dep}"
            for dep in st.depends_on
            if dep not in seen_order
        )
    return errors


def all_required_verifier_stages() -> tuple[str, ...]:
    """Return all unique `verify_stage_outputs.py --stage` names declared in the manifest."""
    seen: list[str] = []
    for st in PIPELINE_STAGES:
        if st.verifier_stage and st.verifier_stage not in seen:
            seen.append(st.verifier_stage)
    return tuple(seen)


def all_required_batch_kinds() -> tuple[str, ...]:
    """Return all unique `validate_batch.py --kind` names declared in the manifest."""
    seen: list[str] = []
    for st in PIPELINE_STAGES:
        if st.batch_kind and st.batch_kind not in seen:
            seen.append(st.batch_kind)
    return tuple(seen)


__all__ = [
    "ModelTier",
    "PipelineStageSpec",
    "PIPELINE_STAGES",
    "STAGES_BY_ID",
    "get_stage",
    "validate_manifest_dag",
    "all_required_verifier_stages",
    "all_required_batch_kinds",
]
