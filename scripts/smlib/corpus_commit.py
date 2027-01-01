"""In-memory pre-validated, ordered atomic corpus committer (`shards -> indexes -> manifest`).

Eliminates torn corpus states when a gate or serialization error occurs mid-merge:
  1. Executes all `pre_checks` in memory before touching disk.
  2. Verifies every shard, index, and manifest JSON payload serializes cleanly in memory.
  3. Writes shards first, global indexes second, and `manifest.json` strictly last via
     `smlib.io.atomic_write_json`.
"""

from __future__ import annotations

import hashlib
import inspect
import math
import os
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from .audits_store import LEGACY_MONOLITHIC_FILENAME, build_sharded_audit_writes
from .blind import GateError, gate
from .catalog import CORPUS_META, ROLE_HE_MAP, SECTION_META_BY_ID, compute_sort_key, era_for_year
from .chronology import classify_witness_chronology
from .citation_graph import open_citation_graph
from .cross_year import (
    build_cross_year_matrix,
    extract_topology_cross_year_edges,
    load_verified_cross_year_edges,
)
from .phase3_indexes import (
    DEFAULT_BIUREI_MUSAGIM_CURATED_PATH,
    DEFAULT_ERA_AND_LINEAGE_CURATED_PATH,
    build_biurei_musagim_index,
    build_era_and_lineage_index,
)
from .hebrew_norm import (
    STOPWORDS_HE,
    center_excerpt,
    expand_piotrkow_contractions,
    is_valid_proclitic_prefix,
)
from .hebrew_text import strip_diacritics, trim_word_boundary
from .io import atomic_write_json, fast_loads, open_sqlite, serialize_json_bytes
from .parallel import run_named_tasks
from .schemas import (
    GRAPH_EDGE_KINDS,
    GRAPH_NODE_KINDS,
    SCITE_CITATION_INTENTS,
    ConcordanceMaamarEntry,
    ConcordanceOccurrence,
    ConcordanceTermEntry,
    ConcordanceTermsDocument,
    ConcordanceTermsStats,
    CrossYearMatrixDocument,
    GraphDetailAngleGroup,
    GraphDetailBeitAbbaCorpusRef,
    GraphDetailBeitAbbaEcho,
    GraphDetailBeitAbbaOccurrence,
    GraphDetailCitationExpounder,
    GraphDetailExpounderSmOccurrence,
    GraphDetailExternalBridge,
    GraphDetailExternalExpounder,
    GraphDetailHalachaBridge,
    GraphDetailHalachaOccurrence,
    GraphDetailLineageTriad,
    GraphDetailMaamarCard,
    GraphDetailMashalCluster,
    GraphDetailMashalOccurrence,
    GraphDetailRarePairBridge,
    GraphDetailRarePairOccurrence,
    GraphDetailTriadNode,
    GraphEdgeKind,
    GraphNodeKind,
    GraphSectionDetailsShard,
    GraphTopologyDocument,
    GraphTopologyEdge,
    GraphTopologyNode,
    GraphTopologyStats,
    JsonObject,
    KushyaAnchorRef,
    KushyaIndexDocument,
    KushyaIndexStats,
    KushyaMatrixClusterModel,
    KushyaMatrixOccurrenceModel,
    KushyaQuestionEntry,
    SciteCitationIntent,
    SourcesManifestBookSummary,
    SourcesManifestCategory,
    SourcesManifestDocument,
)
from .work_matcher import ref_aliases
from .works_registry import WorkEntry, WorksRegistry, get_works_registry

from smlib.logging_utils import get_logger

_LOG = get_logger("smlib.corpus_commit")

__all__ = [
    "PathLike",
    "WriteSpec",
    "classify_scite_citation_intent",
    "build_sharded_sources_indexes",
    "build_kushya_index",
    "build_concordance_terms_index",
    "build_cross_year_matrix",
    "build_biurei_musagim_index",
    "build_era_and_lineage_index",
    "build_graph_topology",
    "build_graph_section_details",
    "commit_corpus_files",
    "rebuild_sources_index",
    "rebuild_and_commit_corpus_indexes",
]

PathLike = str | os.PathLike[str]
WriteSpec = Mapping[PathLike, Any] | Iterable[tuple[PathLike, Any]]


def _normalize_write_spec(
    spec: WriteSpec | None,
    *,
    label: str,
    seen_paths: set[Path],
    stage: str,
    log_path: PathLike | None,
) -> list[tuple[Path, Any]]:
    if spec is None:
        return []

    raw_pairs: list[tuple[Path, Any]] = []
    if isinstance(spec, Mapping):
        spec_map = cast(Mapping[PathLike, Any], spec)
        spec_items = [(Path(k), v) for k, v in spec_map.items()]
        spec_items.sort(key=lambda kv: str(kv[0]).replace("\\", "/"))
        raw_pairs.extend(spec_items)
    else:
        for pair in spec:
            gate(
                isinstance(pair, tuple) and len(pair) == 2,
                stage,
                "invalid_write_spec",
                f"{label} entries must be (path, obj) 2-tuples, got {type(pair).__name__}",
                log_path=log_path,
            )
            raw_pairs.append((Path(pair[0]), pair[1]))

    normalized: list[tuple[Path, Any]] = []
    for path, obj in raw_pairs:
        resolved = path.resolve()
        gate(
            resolved not in seen_paths,
            stage,
            "duplicate_commit_target",
            f"Duplicate target path in corpus commit ({label}): {path}",
            log_path=log_path,
            target_path=str(path),
        )
        seen_paths.add(resolved)
        normalized.append((path, obj))
    return normalized


def _normalize_manifest_spec(
    manifest_write: tuple[PathLike, Any] | Mapping[PathLike, Any] | None,
    *,
    seen_paths: set[Path],
    stage: str,
    log_path: PathLike | None,
) -> tuple[Path, Any] | None:
    if manifest_write is None:
        return None
    if isinstance(manifest_write, Mapping):
        gate(
            len(manifest_write) == 1,
            stage,
            "invalid_manifest_spec",
            f"manifest_write mapping must contain exactly 1 entry, got {len(manifest_write)}",
            log_path=log_path,
        )
        k, v = next(iter(manifest_write.items()))
        pair = (Path(k), v)
    else:
        gate(
            isinstance(manifest_write, tuple) and len(manifest_write) == 2,
            stage,
            "invalid_manifest_spec",
            "manifest_write must be a (path, obj) 2-tuple, 1-item mapping, or None",
            log_path=log_path,
        )
        pair = (Path(manifest_write[0]), manifest_write[1])

    resolved = pair[0].resolve()
    gate(
        resolved not in seen_paths,
        stage,
        "duplicate_commit_target",
        f"manifest_write path collides with shard/index target: {pair[0]}",
        log_path=log_path,
        target_path=str(pair[0]),
    )
    seen_paths.add(resolved)
    return pair


def commit_corpus_files(
    shard_writes: WriteSpec,
    index_writes: WriteSpec,
    manifest_write: tuple[PathLike, Any] | Mapping[PathLike, Any] | None,
    *,
    pre_checks: Iterable[Callable[[], Any]] = (),
    ensure_ascii: bool = False,
    indent: int | None = 2,
    sort_keys: bool = False,
    trailing_newline: bool = False,
    stage: str = "corpus_commit",
    log_path: PathLike | None = None,
) -> dict[str, Any]:
    """Validate all `pre_checks` and payloads in memory, then atomically commit corpus files.

    Each callable in `pre_checks` may:
      - Raise `GateError` (or any exception) to abort before any disk write.
      - Return `False` to trigger a `GateError`.
      - Return a non-empty `list[str]` / `tuple[str, ...]` of error messages to trigger a `GateError`.
      - Return `None`, `True`, or `[]` to indicate pass.

    Write order on pass: `shard_writes` -> `index_writes` -> `manifest_write` (last).
    """
    seen_paths: set[Path] = set()
    shards = _normalize_write_spec(
        shard_writes, label="shard_writes", seen_paths=seen_paths, stage=stage, log_path=log_path
    )
    indexes = _normalize_write_spec(
        index_writes, label="index_writes", seen_paths=seen_paths, stage=stage, log_path=log_path
    )
    manifest = _normalize_manifest_spec(manifest_write, seen_paths=seen_paths, stage=stage, log_path=log_path)

    # 1. Run all caller pre-checks before touching disk
    for idx, check_fn in enumerate(pre_checks):
        check_name = getattr(check_fn, "__name__", f"pre_check_{idx}")
        result = check_fn()
        if result is False:
            gate(
                False,
                stage,
                "pre_check_failed",
                f"Pre-commit check '{check_name}' returned False",
                log_path=log_path,
                check=check_name,
            )
        elif isinstance(result, (list, tuple)) and len(result) > 0:
            preview = "; ".join(str(e) for e in result[:5])
            gate(
                False,
                stage,
                "pre_check_errors",
                f"Pre-commit check '{check_name}' reported {len(result)} error(s): {preview}",
                log_path=log_path,
                check=check_name,
                error_count=len(result),
            )

    # 2. Pre-validate JSON serialization of every payload in memory (serialize once, write once)
    all_targets = list(shards) + list(indexes) + ([manifest] if manifest is not None else [])
    serialized_by_path: dict[Path, bytes] = {}
    for path, payload in all_targets:
        try:
            serialized_by_path[path] = serialize_json_bytes(
                payload,
                ensure_ascii=ensure_ascii,
                indent=indent,
                sort_keys=sort_keys,
                trailing_newline=trailing_newline,
            )
        except (TypeError, ValueError) as exc:
            raise GateError(
                f"[{stage}:serialization_failed] Non-serializable JSON payload for {path}: {exc}",
                stage=stage,
                code="serialization_failed",
                details={"target_path": str(path), "error": str(exc)},
            ) from exc

    # 3. Atomic writes strictly ordered: shards -> indexes -> manifest.json last
    written_shards: list[Path] = [
        atomic_write_json(
            path,
            payload,
            ensure_ascii=ensure_ascii,
            indent=indent,
            sort_keys=sort_keys,
            trailing_newline=trailing_newline,
            pre_serialized=serialized_by_path[path],
        )
        for path, payload in shards
    ]

    written_indexes: list[Path] = [
        atomic_write_json(
            path,
            payload,
            ensure_ascii=ensure_ascii,
            indent=indent,
            sort_keys=sort_keys,
            trailing_newline=trailing_newline,
            pre_serialized=serialized_by_path[path],
        )
        for path, payload in indexes
    ]

    written_manifest: Path | None = None
    if manifest is not None:
        written_manifest = atomic_write_json(
            manifest[0],
            manifest[1],
            ensure_ascii=ensure_ascii,
            indent=indent,
            sort_keys=sort_keys,
            trailing_newline=trailing_newline,
            pre_serialized=serialized_by_path[manifest[0]],
        )

    return {
        "shards_written": written_shards,
        "indexes_written": written_indexes,
        "manifest_written": written_manifest,
    }


def rebuild_sources_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    match_book_fn: Callable[[str, str], tuple[str, str, str, int]] | None = None,
    resolve_he_ref_fn: Callable[[str, str], str] | None = None,
    is_curated_composite_fn: Callable[[str, str], bool] | None = None,
) -> dict[str, Any]:
    """Rebuild `data/indexes/sources.json` consistently across citations and parallels."""
    from .catalog import canonicalize_locus_ref

    if match_book_fn is None or resolve_he_ref_fn is None or is_curated_composite_fn is None:
        import hebrew_ref_resolver as hrr

        match_book_fn = match_book_fn or hrr.resolve_book_meta
        resolve_he_ref_fn = resolve_he_ref_fn or hrr.resolve_hebrew_ref
        is_curated_composite_fn = is_curated_composite_fn or hrr.is_curated_composite_ref_he

    reverse_sources: dict[tuple[str, str, str, int], dict[str, dict[str, Any]]] = defaultdict(dict)

    def _add_locus(
        bk_key: tuple[str, str, str, int],
        s_ref: str,
        s_url: str,
        disp_he: str,
        snippet_he: str,
        appearance: dict[str, Any],
        source_provider: str | None = None,
        source_url: str | None = None,
        source_license: str | None = None,
        source_license_url: str | None = None,
        source_version_title: str | None = None,
    ) -> None:
        s_ref = canonicalize_locus_ref(s_ref)
        loc_dict = reverse_sources[bk_key]
        if s_ref not in loc_dict:
            loc_obj: dict[str, Any] = {
                "sefaria_ref": s_ref,
                "sefaria_url": s_url,
                "display_ref_he": disp_he,
                "sort_key": compute_sort_key(s_ref),
                "canonical_snippet_he": snippet_he,
                "appearances": [],
            }
            if source_provider and source_provider != "unavailable":
                loc_obj["source_provider"] = source_provider
            if source_url:
                loc_obj["source_url"] = source_url
            if source_license:
                loc_obj["source_license"] = source_license
            if source_license_url:
                loc_obj["source_license_url"] = source_license_url
            if source_version_title:
                loc_obj["source_version_title"] = source_version_title
            loc_dict[s_ref] = loc_obj
        ref_id_val = appearance.get("ref_id")
        if ref_id_val:
            dup_app = any(a.get("ref_id") == ref_id_val for a in loc_dict[s_ref]["appearances"])
        else:
            app_key = (
                appearance.get("maamar_id"),
                appearance.get("seg_index"),
                appearance.get("reference_kind"),
            )
            dup_app = any(
                (a.get("maamar_id"), a.get("seg_index"), a.get("reference_kind")) == app_key
                for a in loc_dict[s_ref]["appearances"]
            )
        if not dup_app:
            loc_dict[s_ref]["appearances"].append(appearance)

    for mid, doc in sorted(shard_docs.items()):
        sec_id = doc["section_id"]
        sec_meta = SECTION_META_BY_ID.get(sec_id, {"title_he": sec_id})
        sec_title_he = str(sec_meta["title_he"])
        yr_he = doc["year"]["hebrew"]
        hdr_he = doc["title"]["header_he"]
        segs_by_idx = {
            int(s["seg_index"]): s for s in (doc.get("segments") or []) if isinstance(s, Mapping) and "seg_index" in s
        }
        maamar_kushya_refs = frozenset(
            str(c.get("sefaria_ref") or "").strip()
            for c in (doc.get("citations") or [])
            if c.get("sefaria_ref")
            and (
                c.get("usage_role") == "kushya_target"
                or (segs_by_idx.get(int(c.get("seg_index") or 0)) or {}).get("discourse_role") == "kushya"
            )
        )

        for cit in doc.get("citations", []):
            if (
                cit["verification"]["status"] == "unconfirmed_marked_circle"
                or cit.get("source_text_available") is False
            ):
                continue
            s_ref = cit["sefaria_ref"]
            bk_key = match_book_fn(s_ref, cit.get("category", ""))
            raw_disp = cit.get("display_ref_he", "")
            cit_disp = raw_disp if is_curated_composite_fn(s_ref, raw_disp) else resolve_he_ref_fn(s_ref, raw_disp)
            scite_intent = classify_scite_citation_intent(
                cit,
                seg=segs_by_idx.get(int(cit.get("seg_index") or 0)),
                maamar_kushya_refs=maamar_kushya_refs,
            )
            appearance_obj: dict[str, Any] = {
                "maamar_id": mid,
                "seg_index": cit["seg_index"],
                "reference_kind": "citation",
                "ref_id": cit["citation_id"],
                "role_in_maamar": cit["usage_role"],
                "role_label_he": ROLE_HE_MAP.get(cit["usage_role"], "מקור"),
                "scite_intent": scite_intent,
                "year_he": yr_he,
                "section_title_he": sec_title_he,
                "maamar_header_he": hdr_he,
            }
            if cit.get("angle_id"):
                appearance_obj["angle_id"] = str(cit["angle_id"])
            if cit.get("angle_label_he"):
                appearance_obj["angle_label_he"] = str(cit["angle_label_he"])
            raw_exc = str(cit.get("canonical_excerpt_he") or "")
            q_spans = cit.get("quote_spans")
            q_anchor_pos = (
                int(q_spans[0][0])
                if isinstance(q_spans, list) and q_spans and isinstance(q_spans[0], list) and len(q_spans[0]) >= 1
                else None
            )
            cit_snip = (
                center_excerpt(
                    raw_exc,
                    str((cit.get("source_anchor") or {}).get("exact_text") or ""),
                    max_len=180,
                    anchor_char_pos=q_anchor_pos,
                )
                if len(raw_exc) > 180
                else trim_word_boundary(raw_exc, 180)
            )
            _add_locus(
                bk_key,
                s_ref,
                cit["sefaria_url"],
                cit_disp,
                cit_snip,
                appearance_obj,
                source_provider=cit.get("source_provider"),
                source_url=cit.get("source_url"),
                source_license=cit.get("source_license"),
                source_license_url=cit.get("source_license_url"),
                source_version_title=cit.get("source_version_title"),
            )

        for par in doc.get("parallels", []):
            s_ref = par["sefaria_ref"]
            bk_key = match_book_fn(s_ref, par["target_work"]["intellectual_stream"])
            _add_locus(
                bk_key,
                s_ref,
                par.get("sefaria_url", ""),
                (
                    par["display_ref_he"]
                    if is_curated_composite_fn(s_ref, par.get("display_ref_he", ""))
                    else resolve_he_ref_fn(s_ref, par.get("display_ref_he", ""))
                ),
                trim_word_boundary(str(par.get("target_excerpt_he") or ""), 180),
                {
                    "maamar_id": mid,
                    "seg_index": par["seg_index"],
                    "reference_kind": "parallel_footnote",
                    "ref_id": par["parallel_id"],
                    "role_in_maamar": par["relationship_type"],
                    "role_label_he": ROLE_HE_MAP.get(par["relationship_type"], "השוואה"),
                    "year_he": yr_he,
                    "section_title_he": sec_title_he,
                    "maamar_header_he": hdr_he,
                },
                source_provider=par.get("source_provider"),
                source_url=par.get("source_url"),
                source_license=par.get("source_license"),
                source_license_url=par.get("source_license_url"),
                source_version_title=par.get("source_version_title"),
            )

    corpora_groups: dict[str, dict[str, tuple[str, int, dict[str, dict[str, Any]]]]] = defaultdict(dict)
    for (corp_id, bk_slug, bk_he, bk_ord), loc_dict in reverse_sources.items():
        if bk_slug not in corpora_groups[corp_id]:
            corpora_groups[corp_id][bk_slug] = (bk_he, bk_ord, dict(loc_dict))
        else:
            existing_he, existing_ord, merged_loci = corpora_groups[corp_id][bk_slug]
            for s_ref, loc in loc_dict.items():
                if s_ref not in merged_loci:
                    merged_loci[s_ref] = loc
                else:
                    merged_loci[s_ref]["appearances"].extend(loc["appearances"])
            corpora_groups[corp_id][bk_slug] = (existing_he, min(existing_ord, bk_ord), merged_loci)

    built_corpora: list[dict[str, Any]] = []
    for corp_id, (corp_he, corp_ord) in sorted(CORPUS_META.items(), key=lambda kv: kv[1][1]):
        slug_map = corpora_groups.get(corp_id)
        if not slug_map:
            continue
        for _bk_h, _bk_o, loci_map in slug_map.values():
            disp_counts = Counter(loc["display_ref_he"] for loc in loci_map.values())
            for loc in loci_map.values():
                if disp_counts[loc["display_ref_he"]] > 1:
                    m_chunk = re.search(r"#(\d+)\s*$", loc["sefaria_ref"])
                    if m_chunk and "(קטע" not in loc["display_ref_he"] and "#" not in loc["display_ref_he"]:
                        loc["display_ref_he"] = f"{loc['display_ref_he']} (קטע #{m_chunk.group(1)})"

        bks_sorted = sorted(
            [
                (
                    bk_slug,
                    bk_he,
                    bk_ord,
                    sorted(loci.values(), key=lambda loc: (loc["sort_key"], loc["sefaria_ref"])),
                )
                for bk_slug, (bk_he, bk_ord, loci) in slug_map.items()
            ],
            key=lambda x: (x[2], x[1]),
        )
        built_books = [
            {
                "book_slug": bk_slug,
                "title_he": bk_he,
                "canonical_order": idx_b,
                "loci": sorted_loci,
            }
            for idx_b, (bk_slug, bk_he, _, sorted_loci) in enumerate(bks_sorted, 1)
        ]
        built_corpora.append(
            {
                "corpus_id": corp_id,
                "title_he": corp_he,
                "order": corp_ord,
                "books": built_books,
            }
        )
    return {"schema_version": "1.0.0", "corpora": built_corpora}


_HEB_TOKEN_RE = re.compile(r"[\u05D0-\u05EA]+(?:['׳״\"][\u05D0-\u05EA]+)*['׳]?")
_PARALLEL_REL_TO_EDGE_KIND: dict[str, GraphEdgeKind] = {
    "halachic_bridge": "halacha_bridge",
    "shared_mashal": "uses_mashal",
}


def classify_scite_citation_intent(
    cit: Mapping[str, Any],
    *,
    seg: Mapping[str, Any] | None = None,
    maamar_kushya_refs: frozenset[str] | set[str] = frozenset(),
) -> SciteCitationIntent:
    """Deterministically classify a citation into one of 7 Scite-style scholarly intent roles."""
    diyuk = cit.get("diyuk_check") or {}
    usage_role = str(cit.get("usage_role") or "")
    if bool(diyuk.get("has_verbal_diyuk")) or usage_role == "diyuk_wording":
        return "extracts_verbal_diyuk"

    seg_role = str((seg or {}).get("discourse_role") or "")
    resolves_kids = bool((seg or {}).get("resolves_kushya_ids"))
    sref = str(cit.get("sefaria_ref") or "").strip()
    if usage_role == "resolved_contradiction" or (
        resolves_kids and sref and sref in maamar_kushya_refs and seg_role != "kushya"
    ):
        return "resolves_contradiction_with"

    if usage_role == "kushya_target" or (usage_role == "proof_text" and seg_role == "kushya"):
        return "targets_with_kushya"

    if bool(cit.get("cited_via")) or bool(cit.get("quoted_in_witnesses")):
        return "transmits_via_intermediary"

    cmode = str(cit.get("citation_mode") or "")
    if cmode == "implicit_allusion":
        return "echoes_without_naming"

    ver = cit.get("verification") or {}
    acc = ver.get("accuracy_scores") if isinstance(ver, Mapping) else None
    dims = (acc.get("dimensions") if isinstance(acc, Mapping) else None) or {}
    lex_fid = float(dims.get("lexical_fidelity") or 0.0) if isinstance(dims, Mapping) else 0.0
    if cmode in ("direct_quote", "composite_quote") and (
        lex_fid >= 0.70 or (ver.get("status") == "verified_exact" and bool(cit.get("quote_spans")))
    ):
        return "quotes_verbatim_corroboration"

    return "reinterprets_or_supports"


def _canonical_shard_order_key(mid: str, doc: Mapping[str, Any]) -> tuple[int, int, int, str]:
    sec_id = str(doc.get("section_id") or "")
    sec_meta = SECTION_META_BY_ID.get(sec_id) or {}
    sec_ord = int(sec_meta.get("order") or 999)
    yr = doc.get("year") or {}
    yr_num = int(yr.get("numeric") or yr.get("gregorian") or 0) if isinstance(yr, Mapping) else 0
    seq = int(doc.get("sequence_in_year") or 0)
    return (sec_ord, yr_num, seq, mid)


def _slug_hash_id(prefix: str, key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:24]
    return f"{prefix}-{slug}-{digest}" if slug else f"{prefix}-{digest}"


def build_sharded_sources_indexes(
    sources_doc: Mapping[str, Any],
    *,
    generated_at: str | None = None,
) -> tuple[SourcesManifestDocument, dict[str, dict[str, Any]]]:
    """Split monolithic `sources.json` into `sources/<corpus_id>.json` + `sources_manifest.json`."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    schema_ver = str(sources_doc.get("schema_version") or "1.0.0")
    category_shards: dict[str, dict[str, Any]] = {}
    categories: list[SourcesManifestCategory] = []
    tot_books = 0
    tot_loci = 0
    tot_apps = 0

    for corp in sources_doc.get("corpora") or []:
        if not isinstance(corp, Mapping):
            continue
        corp_id = str(corp.get("corpus_id") or "").strip()
        if not corp_id:
            continue
        books_raw = list(corp.get("books") or [])
        if not books_raw:
            continue
        book_summaries: list[SourcesManifestBookSummary] = []
        corp_loci = 0
        corp_apps = 0
        for bk in books_raw:
            if not isinstance(bk, Mapping):
                continue
            loci = list(bk.get("loci") or [])
            if not loci:
                continue
            loc_cnt = len(loci)
            app_cnt = sum(len(loc.get("appearances") or []) for loc in loci if isinstance(loc, Mapping))
            if app_cnt <= 0:
                continue
            corp_loci += loc_cnt
            corp_apps += app_cnt
            book_summaries.append(
                SourcesManifestBookSummary(
                    book_slug=str(bk.get("book_slug") or "book"),
                    title_he=str(bk.get("title_he") or bk.get("book_slug") or "ספר"),
                    canonical_order=max(1, int(bk.get("canonical_order") or len(book_summaries) + 1)),
                    locus_count=loc_cnt,
                    appearance_count=app_cnt,
                )
            )
        if not book_summaries:
            continue
        tot_books += len(book_summaries)
        tot_loci += corp_loci
        tot_apps += corp_apps
        category_shards[corp_id] = {
            "schema_version": schema_ver,
            "corpora": [dict(corp)],
        }
        categories.append(
            SourcesManifestCategory(
                corpus_id=corp_id,
                title_he=str(corp.get("title_he") or corp_id),
                order=max(1, int(corp.get("order") or len(categories) + 1)),
                shard_path=f"data/indexes/sources/{corp_id}.json",
                book_count=len(book_summaries),
                locus_count=corp_loci,
                appearance_count=corp_apps,
                books=tuple(book_summaries),
            )
        )

    manifest_model = SourcesManifestDocument(
        schema_version=schema_ver,
        generated_at=ts,
        total_books=tot_books,
        total_loci=tot_loci,
        total_appearances=tot_apps,
        corpora=tuple(categories),
    )
    return manifest_model, category_shards


def _fallback_kushya_matrix(shard_docs: Mapping[str, Mapping[str, Any]]) -> list[KushyaMatrixClusterModel]:
    """Compute recurring cross-maamar kushya clusters when `graph_doc` is not supplied."""
    reg = get_works_registry()
    by_anchor: dict[str, dict[str, Any]] = {}
    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {
            int(s["seg_index"]): s for s in (doc.get("segments") or []) if isinstance(s, Mapping) and "seg_index" in s
        }
        mavo = doc.get("mavo") or {}
        k_list = (mavo.get("kushyos") if isinstance(mavo, Mapping) else None) or []
        q_summary = " | ".join(
            str(k.get("question_he") or "").strip()
            for k in k_list[:2]
            if isinstance(k, Mapping) and str(k.get("question_he") or "").strip()
        )
        cits = list(doc.get("citations") or [])
        open_cat_ref = next(
            (
                str(c.get("sefaria_ref") or "").strip()
                for c in cits
                if isinstance(c, Mapping) and c.get("usage_role") == "opening_catalyst" and c.get("sefaria_ref")
            ),
            "",
        )
        seen_in_m: set[str] = set()
        title_obj = doc.get("title") or {}
        hdr_he = str(
            (title_obj.get("header_he") if isinstance(title_obj, Mapping) else None)
            or (title_obj.get("dibur_hamatchil_he") if isinstance(title_obj, Mapping) else None)
            or mid
        ).strip()
        yr_obj = doc.get("year") or {}
        yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
        yr_num = int(yr_obj.get("numeric") or 0) if isinstance(yr_obj, Mapping) else 0
        occ_obj = doc.get("occasion") or {}
        occ_he = str(occ_obj.get("label_he") or "") if isinstance(occ_obj, Mapping) else ""
        sec_id = str(doc.get("section_id") or mid)
        for c in cits:
            if not isinstance(c, Mapping):
                continue
            if c.get("usage_role") not in ("kushya_target", "opening_catalyst", "resolved_contradiction"):
                continue
            sref = str(c.get("sefaria_ref") or "").strip()
            disp = str(c.get("display_ref_he") or sref).strip()
            if not sref or reg.is_external_ref(sref):
                continue
            aliases = ref_aliases(sref)
            canon_ref = min(aliases) if aliases else sref
            if canon_ref in seen_in_m:
                continue
            seen_in_m.add(canon_ref)
            s_idx = max(1, int(c.get("seg_index") or 1))
            seg_txt = str((segs_by_idx.get(s_idx) or {}).get("source_raw") or "")
            k_exc = trim_word_boundary(q_summary or seg_txt or disp, 300) or disp
            grp = by_anchor.setdefault(canon_ref, {"display_he": disp, "summaries": [], "occs": []})
            if q_summary:
                grp["summaries"].append(q_summary)
            grp["occs"].append(
                KushyaMatrixOccurrenceModel(
                    maamar_id=mid,
                    title_he=hdr_he,
                    parsha_id=sec_id,
                    year_he=yr_he,
                    year_num=yr_num,
                    occasion_he=occ_he,
                    seg_index=s_idx,
                    kushya_excerpt_he=k_exc,
                    opening_catalyst_ref=open_cat_ref or None,
                )
            )

    clusters: list[KushyaMatrixClusterModel] = []
    for sref, grp in by_anchor.items():
        occs: list[KushyaMatrixOccurrenceModel] = grp["occs"]
        if len(occs) < 2:
            continue
        occs_sorted = tuple(sorted(occs, key=lambda o: (o.year_num, o.parsha_id, o.maamar_id)))
        summaries: list[str] = grp["summaries"]
        q_sum = trim_word_boundary(summaries[0], 260) if summaries else f"מופיע ב-{len(occs_sorted)} מאמרים בשם משמואל."
        clusters.append(
            KushyaMatrixClusterModel(
                kushya_id=_slug_hash_id("ksh", sref),
                label_he=f"קושיות ועיונים סביב {grp['display_he']}",
                anchor_refs=(KushyaAnchorRef(sefaria_ref=sref, display_he=str(grp["display_he"])),),
                question_summary_he=q_sum,
                occurrences=occs_sorted,
            )
        )
    clusters.sort(key=lambda k: (-len(k.occurrences), k.kushya_id))
    return clusters[:60]


def _coerce_kushya_matrix_models(raw_matrix: Sequence[Mapping[str, Any]]) -> tuple[KushyaMatrixClusterModel, ...]:
    models: list[KushyaMatrixClusterModel] = []
    for row in raw_matrix:
        if not isinstance(row, Mapping):
            continue
        occs = tuple(
            KushyaMatrixOccurrenceModel(
                maamar_id=str(o["maamar_id"]),
                title_he=str(o.get("title_he") or o["maamar_id"]),
                parsha_id=str(o.get("parsha_id") or o["maamar_id"]),
                year_he=str(o.get("year_he") or ""),
                year_num=max(0, int(o.get("year_num") or 0)),
                occasion_he=str(o.get("occasion_he") or ""),
                seg_index=max(1, int(o.get("seg_index") or 1)),
                kushya_excerpt_he=str(o.get("kushya_excerpt_he") or o.get("title_he") or o["maamar_id"]),
                opening_catalyst_ref=str(o["opening_catalyst_ref"]) if o.get("opening_catalyst_ref") else None,
            )
            for o in (row.get("occurrences") or [])
            if isinstance(o, Mapping) and o.get("maamar_id")
        )
        if not occs:
            continue
        anchors = tuple(
            KushyaAnchorRef(
                sefaria_ref=str(ar["sefaria_ref"]),
                display_he=str(ar.get("display_he") or ar["sefaria_ref"]),
            )
            for ar in (row.get("anchor_refs") or [])
            if isinstance(ar, Mapping) and ar.get("sefaria_ref")
        )
        models.append(
            KushyaMatrixClusterModel(
                kushya_id=str(row.get("kushya_id") or _slug_hash_id("ksh", str(len(models)))),
                label_he=str(row.get("label_he") or "קושיה"),
                anchor_refs=anchors,
                question_summary_he=str(row.get("question_summary_he") or ""),
                occurrences=occs,
            )
        )
    return tuple(models)


def build_kushya_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    kushya_matrix: Sequence[Mapping[str, Any]] | None = None,
    generated_at: str | None = None,
) -> KushyaIndexDocument:
    """Build `data/indexes/kushya_index.json` across all sections so `TopicsView` needs zero shard prefetch."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    matrix_models = (
        _coerce_kushya_matrix_models(kushya_matrix)
        if kushya_matrix is not None
        else tuple(_fallback_kushya_matrix(shard_docs))
    )

    ordered_shards = sorted(shard_docs.items(), key=lambda kv: _canonical_shard_order_key(kv[0], kv[1]))
    questions: list[KushyaQuestionEntry] = []
    disc_cnt = 0
    par_cnt = 0

    for mid, doc in ordered_shards:
        sec_id = str(doc.get("section_id") or "unknown")
        sec_meta = SECTION_META_BY_ID.get(sec_id) or {}
        sec_title_he = str(sec_meta.get("title_he") or sec_id)
        yr_obj = doc.get("year") or {}
        yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
        yr_num = max(0, int(yr_obj.get("numeric") or 0)) if isinstance(yr_obj, Mapping) else 0
        title_obj = doc.get("title") or {}
        hdr_he = str((title_obj.get("header_he") if isinstance(title_obj, Mapping) else None) or mid).strip() or mid

        mavo = doc.get("mavo") or {}
        for k in (mavo.get("kushyos") if isinstance(mavo, Mapping) else None) or []:
            if not isinstance(k, Mapping):
                continue
            q_he = str(k.get("question_he") or "").strip()
            kid = str(k.get("kushya_id") or "").strip()
            if not q_he or not kid:
                continue
            r_seg = max(1, int(k.get("raised_in_seg") or 1))
            res_segs = tuple(sorted({max(1, int(s)) for s in (k.get("resolved_in_segs") or []) if int(s) >= 1}))
            disc_cnt += 1
            questions.append(
                KushyaQuestionEntry(
                    item_id=f"{mid}:{kid}",
                    kind="discourse_kushya",
                    maamar_id=mid,
                    section_id=sec_id,
                    section_title_he=sec_title_he,
                    year_he=yr_he,
                    year_num=yr_num,
                    header_he=hdr_he,
                    seg_index=r_seg,
                    resolved_in_segs=res_segs,
                    kushya_id=kid,
                    label_he=str(k.get("label_he") or "").strip(),
                    question_he=q_he,
                )
            )

        for par in doc.get("parallels") or []:
            if not isinstance(par, Mapping):
                continue
            gq_he = str(par.get("guiding_question_he") or "").strip()
            pid = str(par.get("parallel_id") or "").strip()
            if not gq_he or not pid:
                continue
            tw = par.get("target_work") or {}
            sefer_he = str((tw.get("sefer_he") if isinstance(tw, Mapping) else None) or "").strip()
            court_id = str((tw.get("court_id") if isinstance(tw, Mapping) else None) or "").strip()
            stream_id = str((tw.get("intellectual_stream") if isinstance(tw, Mapping) else None) or "").strip()
            disp_he = str(par.get("display_ref_he") or sefer_he or pid).strip()
            par_cnt += 1
            questions.append(
                KushyaQuestionEntry(
                    item_id=f"{mid}:{pid}",
                    kind="parallel_iyun",
                    maamar_id=mid,
                    section_id=sec_id,
                    section_title_he=sec_title_he,
                    year_he=yr_he,
                    year_num=yr_num,
                    header_he=hdr_he,
                    seg_index=max(1, int(par.get("seg_index") or 1)),
                    resolved_in_segs=(),
                    parallel_id=pid,
                    target_sefer_he=sefer_he or None,
                    court_id=court_id or None,
                    intellectual_stream=stream_id or None,
                    label_he=disp_he,
                    question_he=gq_he,
                )
            )

    return KushyaIndexDocument(
        schema_version="1.0.0",
        generated_at=ts,
        stats=KushyaIndexStats(
            maamarim_indexed=len(shard_docs),
            matrix_cluster_count=len(matrix_models),
            discourse_kushya_count=disc_cnt,
            parallel_iyun_count=par_cnt,
            total_questions=len(questions),
        ),
        kushya_matrix=matrix_models,
        questions=tuple(questions),
    )


def _clean_concordance_word(raw_token: str) -> str:
    """Strip diacritics, gershayim acronyms, contractions, and punctuation into clean Hebrew letters."""
    unpointed = strip_diacritics(raw_token).strip()
    if not unpointed or '"' in unpointed or "״" in unpointed:
        return ""
    expanded = expand_piotrkow_contractions(unpointed)
    letters_only = re.sub(r"[^\u05D0-\u05EA]", "", expanded)
    if len(letters_only) < 3 or letters_only in STOPWORDS_HE:
        return ""
    return letters_only


def _resolve_attested_concordance_stem(
    clean_word: str,
    raw_word_counts: Mapping[str, int],
    curated_roots: frozenset[str] | set[str],
) -> str:
    """Resolve `clean_word` to a corpus-attested prefix-free stem without chopping root-initial letters."""
    if not clean_word or clean_word in STOPWORDS_HE:
        return ""
    if clean_word in curated_roots:
        return clean_word

    # Definite article `ה-` before a `ה`-initial noun (e.g. `ההיולי` -> `היולי`)
    if clean_word.startswith("הה") and len(clean_word) >= 4:
        rest_he = clean_word[1:]
        if rest_he not in STOPWORDS_HE:
            return rest_he

    w_cnt = raw_word_counts.get(clean_word, 0)
    for plen in (3, 2, 1):
        if len(clean_word) - plen < 3:
            continue
        pref = clean_word[:plen]
        rest = clean_word[plen:]
        if rest in STOPWORDS_HE or not is_valid_proclitic_prefix(pref):
            continue
        if rest in curated_roots:
            return rest
        r_cnt = raw_word_counts.get(rest, 0)
        if r_cnt > 0:
            if plen >= 2 or pref in ("ה", "ו") or (r_cnt * 3 >= max(1, w_cnt)):
                return rest
        elif plen >= 2:
            # Unambiguous multi-letter proclitic stack (e.g. `והצמצום` -> `צמצום`, `ובבטחון` -> `בטחון`)
            return rest

    return clean_word


def build_concordance_terms_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    topics_doc: Mapping[str, Any] | None = None,
    max_terms: int = 1600,
    max_occs_per_term: int = 3,
    generated_at: str | None = None,
) -> ConcordanceTermsDocument:
    """Build `data/indexes/concordance_terms.json` for fast offline click-any-word corpus self-concordance."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    ordered_shards = sorted(shard_docs.items(), key=lambda kv: _canonical_shard_order_key(kv[0], kv[1]))
    n_maamarim = len(ordered_shards)

    maamar_entries: list[ConcordanceMaamarEntry] = []
    for m_idx, (mid, doc) in enumerate(ordered_shards):
        sec_id = str(doc.get("section_id") or "unknown")
        sec_meta = SECTION_META_BY_ID.get(sec_id) or {}
        sec_title_he = str(sec_meta.get("title_he") or sec_id)
        yr_obj = doc.get("year") or {}
        yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
        yr_num = max(0, int(yr_obj.get("numeric") or 0)) if isinstance(yr_obj, Mapping) else 0
        title_obj = doc.get("title") or {}
        hdr_he = str((title_obj.get("header_he") if isinstance(title_obj, Mapping) else None) or mid).strip() or mid
        maamar_entries.append(
            ConcordanceMaamarEntry(
                idx=m_idx,
                maamar_id=mid,
                section_id=sec_id,
                section_title_he=sec_title_he,
                year_he=yr_he,
                year_num=yr_num,
                header_he=hdr_he,
            )
        )

    # Pass 1: Collect corpus surface-word counts & curated topic headwords so root-initial letters stay intact
    clean_cache: dict[str, str] = {}

    def _cached_clean(tok: str) -> str:
        cached = clean_cache.get(tok)
        if cached is not None:
            return cached
        res = _clean_concordance_word(tok)
        clean_cache[tok] = res
        return res

    raw_word_counts: Counter[str] = Counter()
    parsed_segments: list[tuple[int, int, str, int, list[tuple[str, str, int]], list[tuple[str, str]]]] = []
    for m_idx, (_mid, doc) in enumerate(ordered_shards):
        sec_id = maamar_entries[m_idx].section_id
        for seg in doc.get("segments") or []:
            if not isinstance(seg, Mapping):
                continue
            s_idx = max(1, int(seg.get("seg_index") or 1))
            raw_txt = strip_diacritics(str(seg.get("source_raw") or "")).strip()
            if not raw_txt:
                continue
            d_role = str(seg.get("discourse_role") or "")
            if d_role == "year_header" and len(raw_txt) < 45:
                continue
            is_core_role = 1 if d_role in ("yesod", "tirutz", "diyuk", "avodah_application") else 0
            seg_toks: list[tuple[str, str, int]] = []
            for m_tok in _HEB_TOKEN_RE.finditer(raw_txt):
                surf = m_tok.group(0)
                cw = _cached_clean(surf)
                if not cw:
                    continue
                raw_word_counts[cw] += 1
                seg_toks.append((cw, surf, m_tok.start()))
            seg_glosses: list[tuple[str, str]] = []
            for gl in seg.get("glosses_he") or []:
                if not isinstance(gl, Mapping):
                    continue
                ph = str(gl.get("phrase_he") or "").strip()
                gh = trim_word_boundary(str(gl.get("gloss_he") or "").strip(), 110)
                if ph and gh and " " not in ph and "\u05be" not in ph:
                    cw_gl = _cached_clean(ph)
                    if cw_gl:
                        seg_glosses.append((cw_gl, gh))
            parsed_segments.append((m_idx, s_idx, sec_id, is_core_role, seg_toks, seg_glosses))
            # Store raw_txt via separate lookup keyed by (m_idx, s_idx)

    raw_text_by_seg: dict[tuple[int, int], str] = {}
    for m_idx, (_mid, doc) in enumerate(ordered_shards):
        for seg in doc.get("segments") or []:
            if isinstance(seg, Mapping):
                s_idx = max(1, int(seg.get("seg_index") or 1))
                raw_text_by_seg[(m_idx, s_idx)] = strip_diacritics(str(seg.get("source_raw") or "")).strip()

    curated_roots: set[str] = set()
    raw_topics: list[tuple[str, str, str]] = []
    if isinstance(topics_doc, Mapping):
        for top in topics_doc.get("topics") or []:
            if not isinstance(top, Mapping):
                continue
            tid = str(top.get("topic_id") or "").strip()
            gdef = trim_word_boundary(str(top.get("glossary_definition_he") or "").strip(), 130)
            if not tid:
                continue
            for surface in [str(top.get("term_he") or ""), *(str(a) for a in (top.get("aliases_he") or []))]:
                clean_s = surface.strip()
                if not clean_s or " " in clean_s or "\u05be" in clean_s:
                    continue
                cw_t = _cached_clean(clean_s)
                if cw_t:
                    base_t = (
                        cw_t[1:] if (cw_t.startswith("ה") and len(cw_t) >= 4 and cw_t[1:] in raw_word_counts) else cw_t
                    )
                    curated_roots.add(base_t)
                    raw_topics.append((base_t, tid, gdef))

    curated_frozen = frozenset(curated_roots)
    stem_cache: dict[str, str] = {}

    def _cached_stem(clean_w: str) -> str:
        cached = stem_cache.get(clean_w)
        if cached is not None:
            return cached
        res = _resolve_attested_concordance_stem(clean_w, raw_word_counts, curated_frozen)
        stem_cache[clean_w] = res
        return res

    topic_by_stem: dict[str, tuple[str, str]] = {}
    for base_t, tid, gdef in raw_topics:
        st = _cached_stem(base_t)
        if st and st not in topic_by_stem:
            topic_by_stem[st] = (tid, gdef)

    gloss_votes: dict[str, Counter[str]] = defaultdict(Counter)
    tf_by_stem: Counter[str] = Counter()
    df_sets: dict[str, set[int]] = defaultdict(set)
    # Candidate tuple: (priority_flag, seg_tf, m_idx, seg_index, sec_id, surface_word, char_pos)
    occ_candidates: dict[str, list[tuple[int, int, int, int, str, str, int]]] = defaultdict(list)

    for m_idx, s_idx, sec_id, is_core_role, seg_toks, seg_glosses in parsed_segments:
        seg_glossed_stems: set[str] = set()
        for cw_gl, gh in seg_glosses:
            gst = _cached_stem(cw_gl)
            if gst:
                gloss_votes[gst][gh] += 1
                seg_glossed_stems.add(gst)

        seg_counts: Counter[str] = Counter()
        first_surface: dict[str, tuple[str, int]] = {}
        for cw, surf, char_pos in seg_toks:
            st = _cached_stem(cw)
            if not st:
                continue
            seg_counts[st] += 1
            if st not in first_surface:
                first_surface[st] = (surf, char_pos)

        for st, cnt in seg_counts.items():
            tf_by_stem[st] += cnt
            df_sets[st].add(m_idx)
            prio = (2 if st in seg_glossed_stems else 0) + is_core_role
            surf_tok, surf_pos = first_surface[st]
            occ_candidates[st].append((prio, cnt, m_idx, s_idx, sec_id, surf_tok, surf_pos))

    min_df = 1 if n_maamarim < 3 else 2
    max_df = max(1, n_maamarim) if n_maamarim < 10 else max(10, int(n_maamarim * 0.42))

    scored_stems: list[tuple[int, float, int, str]] = []
    for st, m_set in df_sets.items():
        df_val = len(m_set)
        has_curated = st in gloss_votes or st in topic_by_stem
        if not has_curated and (df_val < min_df or df_val > max_df):
            continue
        tf_val = tf_by_stem[st]
        salience = round(tf_val * math.log(1.0 + max(1, n_maamarim) / max(1, df_val)), 4)
        scored_stems.append((1 if has_curated else 0, salience, df_val, st))

    scored_stems.sort(key=lambda t: (-t[0], -t[1], -t[2], t[3]))
    kept_stems = [t[3] for t in scored_stems[: max(1, max_terms)]]
    kept_stems.sort()

    terms_map: dict[str, ConcordanceTermEntry] = {}
    glossed_cnt = 0
    occ_total = 0

    for st in kept_stems:
        cands = occ_candidates[st]
        # Rank occurrences by (glossed/core priority desc, seg_tf desc, m_idx asc, seg_index asc)
        cands_sorted = sorted(cands, key=lambda c: (-c[0], -c[1], c[2], c[3]))
        picked: list[tuple[int, int, int, int, str, str, int]] = []
        seen_m: set[int] = set()
        seen_sec: set[str] = set()
        # Pass 1: maximize section diversity
        for c in cands_sorted:
            if len(picked) >= max_occs_per_term:
                break
            if c[4] not in seen_sec:
                picked.append(c)
                seen_m.add(c[2])
                seen_sec.add(c[4])
        # Pass 2: distinct maamarim
        for c in cands_sorted:
            if len(picked) >= max_occs_per_term:
                break
            if c[2] not in seen_m:
                picked.append(c)
                seen_m.add(c[2])
        # Pass 3: fallback for single-maamar rare glossed term
        if not picked and cands_sorted:
            picked.append(cands_sorted[0])

        built_occs: list[ConcordanceOccurrence] = []
        for _prio, _cnt, m_idx, s_idx, _sec, surf, char_pos in picked:
            raw_txt = raw_text_by_seg.get((m_idx, s_idx), surf)
            snip = center_excerpt(raw_txt, surf, max_len=58, anchor_char_pos=char_pos).strip() or trim_word_boundary(
                raw_txt, 58
            )
            built_occs.append(
                ConcordanceOccurrence(
                    maamar_idx=m_idx,
                    maamar_id=maamar_entries[m_idx].maamar_id,
                    seg_index=s_idx,
                    snippet_he=snip,
                )
            )

        best_gloss: str | None = None
        if st in gloss_votes:
            best_gloss = gloss_votes[st].most_common(1)[0][0]
        elif st in topic_by_stem and topic_by_stem[st][1]:
            best_gloss = topic_by_stem[st][1]
        tid_match = topic_by_stem[st][0] if st in topic_by_stem else None
        if best_gloss:
            glossed_cnt += 1
        occ_total += len(built_occs)

        terms_map[st] = ConcordanceTermEntry(
            df=len(df_sets[st]),
            count=tf_by_stem[st],
            gloss_he=best_gloss,
            topic_id=tid_match,
            occurrences=tuple(built_occs),
        )

    return ConcordanceTermsDocument(
        schema_version="1.0.0",
        generated_at=ts,
        stats=ConcordanceTermsStats(
            maamarim_indexed=n_maamarim,
            term_count=len(terms_map),
            glossed_term_count=glossed_cnt,
            occurrence_count=occ_total,
        ),
        maamar_ids=tuple(m.maamar_id for m in maamar_entries),
        maamarim=tuple(maamar_entries),
        terms=terms_map,
    )


def _compute_bridge_weight(
    maamar_ids: set[str],
    maamar_sec_era: Mapping[str, tuple[str, str]],
    *,
    total_maamarim: int,
    total_sections: int,
) -> float:
    df = len(maamar_ids)
    if df <= 0 or total_maamarim <= 0:
        return 0.0
    secs = {maamar_sec_era[m][0] for m in maamar_ids if m in maamar_sec_era}
    eras = {maamar_sec_era[m][1] for m in maamar_ids if m in maamar_sec_era and maamar_sec_era[m][1]}
    sec_ratio = len(secs) / max(1, total_sections)
    era_ratio = min(1.0, len(eras) / 3.0)
    deg_norm = min(1.0, math.log1p(df) / math.log1p(max(2, total_maamarim)))
    hub_damp = 1.0 / (1.0 + max(0.0, df / max(10.0, total_maamarim * 0.25)))
    raw = 0.42 * sec_ratio + 0.23 * era_ratio + 0.35 * min(1.0, deg_norm * hub_damp * 1.45)
    return round(min(1.0, max(0.0, raw)), 4)


def _lookup_registry_work_for_ref(
    reg: WorksRegistry,
    sref: str,
    *,
    provider: str = "",
    work_he: str = "",
) -> WorkEntry | None:
    if not sref:
        return None
    src_tbl = (
        "shem_mishmuel_corpus"
        if sref.startswith("Shem MiShmuel")
        else (
            "external_segments" if (reg.is_external_ref(sref) or (provider and provider != "sefaria")) else "segments"
        )
    )
    return reg.lookup_any(src_tbl, sref, work_he=work_he)


def _load_sqlite_angle_clusters(
    citation_graph_path: Path | None,
    cited_base_refs: set[str],
) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], list[tuple[str, str]]]]:
    """Read `citation_angle_clusters` and `expounds_primary` members when `citation_graph.sqlite` exists."""
    cluster_labels: dict[tuple[str, str], str] = {}
    ext_by_angle: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    if citation_graph_path is None or not Path(citation_graph_path).is_file() or not cited_base_refs:
        return cluster_labels, ext_by_angle

    sorted_refs = sorted(cited_base_refs)
    try:
        with open_citation_graph(Path(citation_graph_path), readonly=True) as cg_conn:
            has_clusters = cg_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_angle_clusters'"
            ).fetchone()
            if has_clusters:
                for start in range(0, len(sorted_refs), 400):
                    chunk = sorted_refs[start : start + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    for bref, aid, lbl_he in cg_conn.execute(
                        f"SELECT base_ref, angle_id, label_he FROM citation_angle_clusters WHERE base_ref IN ({placeholders})",
                        chunk,
                    ):
                        if bref and aid and lbl_he:
                            cluster_labels[(str(bref), str(aid))] = str(lbl_he)
            has_edges = cg_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_graph_edges'"
            ).fetchone()
            if has_edges:
                for start in range(0, len(sorted_refs), 400):
                    chunk = sorted_refs[start : start + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    for bref, aid, rel_ref, disp_he in cg_conn.execute(
                        f"""
                        SELECT e.base_ref, e.angle_id, e.related_ref, COALESCE(n.display_ref_he, e.related_ref)
                        FROM citation_graph_edges e
                        LEFT JOIN citation_graph_nodes n ON n.ref_key = e.related_ref
                        WHERE e.edge_kind = 'expounds_primary'
                          AND e.angle_id != ''
                          AND e.base_ref IN ({placeholders})
                        """,
                        chunk,
                    ):
                        if bref and aid and rel_ref and not str(rel_ref).startswith("sm:"):
                            ext_by_angle[(str(bref), str(aid))].append((str(rel_ref), str(disp_he or rel_ref)))
    except sqlite3.Error as exc:
        _LOG.warning("Skipping citation_graph.sqlite angle enrichment (%s); using deterministic shard fallback.", exc)

    return cluster_labels, ext_by_angle


def build_graph_topology(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    topics_doc: Mapping[str, Any] | None = None,
    themes_doc: Mapping[str, Any] | None = None,
    collective_motifs_doc: Mapping[str, Any] | None = None,
    graph_doc: Mapping[str, Any] | None = None,
    cross_year_matrix: CrossYearMatrixDocument | None = None,
    citation_graph_path: Path | None = None,
    generated_at: str | None = None,
) -> GraphTopologyDocument:
    """Build compact integer-indexed `data/indexes/graph_topology.json` (< 350 KB gzipped at 68 sections)."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    reg = get_works_registry()
    halachic_work_ids = reg.get_halachic_work_ids()
    ordered_shards = sorted(shard_docs.items(), key=lambda kv: _canonical_shard_order_key(kv[0], kv[1]))
    n_maamarim = len(ordered_shards)
    detail_sections = tuple(
        sorted({str(doc.get("section_id") or "") for _, doc in ordered_shards if doc.get("section_id")})
    )
    n_sections = max(1, len(detail_sections))

    maamar_sec_era: dict[str, tuple[str, str]] = {}
    for mid, doc in ordered_shards:
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year") or {}
        yr_num = int(yr_obj.get("numeric") or 0) if isinstance(yr_obj, Mapping) else 0
        era_id = str(yr_obj.get("historical_era") or "") if isinstance(yr_obj, Mapping) else ""
        if not era_id and yr_num > 0:
            era_id = era_for_year(yr_num)[0]
        maamar_sec_era[mid] = (sec_id, era_id)

    # Pre-collect node metadata and distinct maamar sets per node_id
    node_meta: dict[str, dict[str, Any]] = {}
    node_mids: dict[str, set[str]] = defaultdict(set)
    # Pending symbolic edges: (src_id, dst_id, kind, seg, angle_id, inferred)
    raw_edges: list[tuple[str, str, GraphEdgeKind, int | None, str | None, bool | None]] = []
    scite_counts: Counter[str] = Counter({k: 0 for k in SCITE_CITATION_INTENTS})

    def _register_node(
        node_id: str,
        *,
        kind: GraphNodeKind,
        label_he: str,
        year: int | None = None,
        seq: int | None = None,
        tier: int | None = None,
        stream: str | None = None,
        court: str | None = None,
        section_id: str | None = None,
        sefaria_ref: str | None = None,
        base_ref: str | None = None,
        is_halachic: bool | None = None,
        is_ghost: bool | None = None,
        unresolved_id: str | None = None,
    ) -> str:
        existing = node_meta.get(node_id)
        if existing is None:
            node_meta[node_id] = {
                "kind": kind,
                "label_he": label_he.strip() or node_id,
                "year": year,
                "seq": seq if (seq is not None and seq >= 1) else None,
                "tier": tier,
                "stream": stream or None,
                "court": court or None,
                "section_id": section_id or None,
                "sefaria_ref": sefaria_ref or None,
                "base_ref": base_ref or None,
                "is_halachic": True if is_halachic else None,
                "is_ghost": True if is_ghost else None,
                "unresolved_id": unresolved_id or None,
            }
        else:
            if not existing["label_he"] and label_he.strip():
                existing["label_he"] = label_he.strip()
            if existing["year"] is None and year is not None:
                existing["year"] = year
            if existing["seq"] is None and seq is not None and seq >= 1:
                existing["seq"] = seq
            if existing["tier"] is None and tier is not None:
                existing["tier"] = tier
            if existing["stream"] is None and stream:
                existing["stream"] = stream
            if existing["court"] is None and court:
                existing["court"] = court
            if existing["sefaria_ref"] is None and sefaria_ref:
                existing["sefaria_ref"] = sefaria_ref
            if is_halachic:
                existing["is_halachic"] = True
            if is_ghost is False and existing.get("is_ghost"):
                existing["is_ghost"] = None
            if existing["unresolved_id"] is None and unresolved_id:
                existing["unresolved_id"] = unresolved_id
        return node_id

    # 1. Courts, Works & Authors from works_registry
    for court_id, c_meta in sorted(reg.courts.items()):
        _register_node(
            f"court:{court_id}",
            kind="ChassidicCourt",
            label_he=str(c_meta.get("label_he") or court_id),
            stream=str(c_meta.get("stream") or "") or None,
            court=court_id,
        )

    included_work_ids: set[str] = set()
    included_author_ids: set[str] = set()
    for w in sorted(reg.works, key=lambda item: item.work_id):
        if w.is_umbrella or not reg.is_active_classical_work(w):
            continue
        included_work_ids.add(w.work_id)
        if w.author_id and w.author_id in reg.authors:
            included_author_ids.add(w.author_id)
        if w.published_year is not None and w.author_death_year is not None:
            w_year = min(w.published_year, w.author_death_year)
        else:
            w_year = w.published_year if w.published_year is not None else w.author_death_year
        _register_node(
            f"work:{w.work_id}",
            kind="Work",
            label_he=w.sefer_he or w.work_id,
            year=w_year,
            tier=w.chronology_tier if w.chronology_tier and 1 <= w.chronology_tier <= 7 else None,
            stream=w.intellectual_stream or None,
            court=w.court_id,
            is_halachic=w.work_id in halachic_work_ids,
        )

    for author_id, a_ent in sorted(reg.authors.items()):
        if author_id not in included_author_ids and a_ent.court_id is None:
            continue
        included_author_ids.add(author_id)
        _register_node(
            f"author:{author_id}",
            kind="Author",
            label_he=a_ent.canonical_he or author_id,
            year=a_ent.death_year,
            tier=a_ent.era_tier if a_ent.era_tier and 1 <= a_ent.era_tier <= 7 else None,
            court=a_ent.court_id,
        )
        if a_ent.court_id and a_ent.court_id in reg.courts:
            raw_edges.append((f"author:{author_id}", f"court:{a_ent.court_id}", "court_member", None, None, None))

    for w in sorted(reg.works, key=lambda item: item.work_id):
        if w.work_id not in included_work_ids:
            continue
        if w.author_id in included_author_ids:
            raw_edges.append((f"author:{w.author_id}", f"work:{w.work_id}", "author_of", None, None, None))
        if w.court_id and w.court_id in reg.courts:
            a_court = reg.authors[w.author_id].court_id if w.author_id in reg.authors else None
            if a_court != w.court_id:
                raw_edges.append((f"work:{w.work_id}", f"court:{w.court_id}", "court_member", None, None, None))
        if w.is_supercommentary_of and w.is_supercommentary_of in included_work_ids:
            raw_edges.append((f"work:{w.work_id}", f"work:{w.is_supercommentary_of}", "work_lineage", None, None, None))

    def _ensure_source_node(
        sref: str,
        display_he: str,
        *,
        category: str = "",
        provider: str = "",
        work_he: str = "",
        available: bool = True,
        unresolved_id: str = "",
    ) -> tuple[str, WorkEntry | None]:
        key = (sref or unresolved_id or display_he).strip()
        nid = f"source:{key}"
        w_ent = _lookup_registry_work_for_ref(reg, sref, provider=provider, work_he=work_he or display_he)
        tier_val, era_yr = classify_witness_chronology(sref or key, category)
        eff_tier = (
            w_ent.chronology_tier
            if (w_ent is not None and w_ent.chronology_tier and 1 <= w_ent.chronology_tier <= 7)
            else (tier_val if 1 <= tier_val <= 7 else 6)
        )
        eff_year = (
            (w_ent.published_year if w_ent.published_year is not None else w_ent.author_death_year)
            if w_ent is not None
            else era_yr
        )
        _register_node(
            nid,
            kind="CanonicalSource",
            label_he=display_he or sref or key,
            year=eff_year,
            tier=eff_tier,
            stream=w_ent.intellectual_stream if w_ent is not None else None,
            court=w_ent.court_id if w_ent is not None else None,
            sefaria_ref=sref or None,
            is_halachic=(w_ent.work_id in halachic_work_ids) if w_ent is not None else None,
            is_ghost=not available,
            unresolved_id=unresolved_id if not available else "",
        )
        if w_ent is not None and w_ent.work_id in included_work_ids:
            raw_edges.append((nid, f"work:{w_ent.work_id}", "work_lineage", None, None, None))
        return nid, w_ent

    # 2. Maamarim, Citations, Parallels, Self-Refs & Angles
    cited_base_refs: set[str] = {
        str(c.get("sefaria_ref") or "").strip()
        for doc in shard_docs.values()
        for c in (doc.get("citations") or [])
        if isinstance(c, Mapping) and c.get("sefaria_ref")
    }
    sql_angle_labels, sql_angle_exts = _load_sqlite_angle_clusters(citation_graph_path, cited_base_refs)
    known_mids = set(shard_docs.keys())

    for mid, doc in ordered_shards:
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year") or {}
        yr_num = int(yr_obj.get("numeric") or 0) if isinstance(yr_obj, Mapping) else 0
        seq_num = int(doc.get("sequence_in_year") or 0)
        title_obj = doc.get("title") or {}
        hdr_he = str((title_obj.get("header_he") if isinstance(title_obj, Mapping) else None) or mid).strip() or mid
        m_nid = _register_node(
            f"maamar:{mid}",
            kind="Maamar",
            label_he=hdr_he,
            year=yr_num if yr_num > 0 else None,
            seq=seq_num if seq_num >= 1 else None,
            tier=7,
            stream="sochatchov_avnei_nezer",
            court="sochatchov",
            section_id=sec_id or None,
        )
        node_mids[m_nid].add(mid)
        if "sochatchov" in reg.courts:
            node_mids["court:sochatchov"].add(mid)

        segs_by_idx = {
            int(s["seg_index"]): s for s in (doc.get("segments") or []) if isinstance(s, Mapping) and "seg_index" in s
        }
        maamar_kushya_refs = frozenset(
            str(c.get("sefaria_ref") or "").strip()
            for c in (doc.get("citations") or [])
            if isinstance(c, Mapping)
            and c.get("sefaria_ref")
            and (
                c.get("usage_role") == "kushya_target"
                or (segs_by_idx.get(int(c.get("seg_index") or 0)) or {}).get("discourse_role") == "kushya"
            )
        )

        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            sref = str(cit.get("sefaria_ref") or "").strip()
            disp = str(cit.get("display_ref_he") or sref).strip()
            uid = str(cit.get("unresolved_source_id") or "").strip()
            if not sref and not uid and not disp:
                continue
            avail = not (
                cit.get("source_text_available") is False
                or (cit.get("verification") or {}).get("status") == "unconfirmed_marked_circle"
                or cit.get("source_provider") == "unavailable"
            )
            seg_i = max(1, int(cit.get("seg_index") or 1))
            src_nid, w_ent = _ensure_source_node(
                sref,
                disp,
                category=str(cit.get("category") or ""),
                provider=str(cit.get("source_provider") or ""),
                available=avail,
                unresolved_id=uid,
            )
            node_mids[src_nid].add(mid)
            if w_ent is not None and w_ent.work_id in included_work_ids:
                node_mids[f"work:{w_ent.work_id}"].add(mid)

            intent = classify_scite_citation_intent(
                cit,
                seg=segs_by_idx.get(seg_i),
                maamar_kushya_refs=maamar_kushya_refs,
            )
            scite_counts[intent] += 1
            aid = str(cit.get("angle_id") or "").strip()
            raw_edges.append((m_nid, src_nid, intent, seg_i, aid or None, None))

            # Intermediary & secondary-witness transmission chains (including dotted ghost intermediaries)
            for via in cit.get("cited_via") or []:
                if not isinstance(via, Mapping):
                    continue
                v_ref = str(via.get("sefaria_ref") or "").strip()
                v_disp = str(via.get("display_he") or v_ref).strip()
                v_uid = str(via.get("unresolved_source_id") or "").strip()
                if not v_ref and not v_disp:
                    continue
                v_avail = bool(via.get("source_text_available", True)) and via.get("source_provider") != "unavailable"
                via_nid, vw_ent = _ensure_source_node(
                    v_ref,
                    v_disp,
                    provider=str(via.get("source_provider") or ""),
                    available=v_avail,
                    unresolved_id=v_uid,
                )
                node_mids[via_nid].add(mid)
                if vw_ent is not None and vw_ent.work_id in included_work_ids:
                    node_mids[f"work:{vw_ent.work_id}"].add(mid)
                if via_nid != src_nid:
                    raw_edges.append((via_nid, src_nid, "transmits_via_intermediary", seg_i, None, None))

            for qiw in cit.get("quoted_in_witnesses") or []:
                if not isinstance(qiw, Mapping):
                    continue
                q_ref = str(qiw.get("sefaria_ref") or "").strip()
                q_disp = str(qiw.get("display_he") or q_ref).strip()
                if not q_ref:
                    continue
                q_nid, qw_ent = _ensure_source_node(
                    q_ref,
                    q_disp,
                    available=bool(qiw.get("source_text_available", True)),
                )
                node_mids[q_nid].add(mid)
                if qw_ent is not None and qw_ent.work_id in included_work_ids:
                    node_mids[f"work:{qw_ent.work_id}"].add(mid)
                if q_nid != src_nid:
                    raw_edges.append((q_nid, src_nid, "transmits_via_intermediary", seg_i, None, None))

            # InterpretiveAngle node & edges (SQLite-enriched when available, shard fallback in CI)
            exps = list(cit.get("expounding_sources") or [])
            if sref and (aid or exps):
                eff_lbl = (
                    sql_angle_labels.get((sref, aid))
                    or str(cit.get("angle_label_he") or "").strip()
                    or (
                        str(exps[0].get("angle_label_he") or "").strip()
                        if exps and isinstance(exps[0], Mapping)
                        else ""
                    )
                    or "כיוון פרשני"
                )
                eff_aid = aid or f"ang-{hashlib.sha1(eff_lbl.encode('utf-8')).hexdigest()[:8]}"
                ang_nid = _register_node(
                    f"angle:{sref}#{eff_aid}",
                    kind="InterpretiveAngle",
                    label_he=eff_lbl,
                    base_ref=sref,
                )
                node_mids[ang_nid].add(mid)
                raw_edges.append((m_nid, ang_nid, "interprets_via_angle", seg_i, eff_aid, None))
                raw_edges.append((ang_nid, src_nid, "angle_on_source", None, eff_aid, None))
                for ex in exps:
                    if not isinstance(ex, Mapping):
                        continue
                    ex_ref = str(ex.get("sefaria_ref") or "").strip()
                    if not ex_ref:
                        continue
                    ex_nid, ex_w = _ensure_source_node(
                        ex_ref,
                        str(ex.get("display_he") or ex_ref),
                        available=True,
                    )
                    node_mids[ex_nid].add(mid)
                    if ex_w is not None and ex_w.work_id in included_work_ids:
                        node_mids[f"work:{ex_w.work_id}"].add(mid)
                    raw_edges.append((ex_nid, ang_nid, "expounds_angle", None, eff_aid, True))
                for sql_ex_ref, sql_ex_disp in sql_angle_exts.get((sref, eff_aid), ()):
                    ex_nid, _ = _ensure_source_node(sql_ex_ref, sql_ex_disp, available=True)
                    raw_edges.append((ex_nid, ang_nid, "expounds_angle", None, eff_aid, True))

            m_id = str(cit.get("motif_id") or "").strip()
            if m_id:
                mot_nid = _register_node(
                    f"motif:{m_id}",
                    kind="Motif",
                    label_he=disp or m_id,
                    base_ref=sref or None,
                )
                node_mids[mot_nid].add(mid)
                raw_edges.append((m_nid, mot_nid, "shares_motif", seg_i, None, None))
                raw_edges.append((mot_nid, src_nid, "motif_witness", None, None, None))

        for par in doc.get("parallels") or []:
            if not isinstance(par, Mapping):
                continue
            p_seg = max(1, int(par.get("seg_index") or 1))
            rel = str(par.get("relationship_type") or "parallel_synthesis")
            default_p_kind: GraphEdgeKind = "parallel_ayen_od" if par.get("tier") == "ayen_od" else "parallel_iyun"
            p_kind = _PARALLEL_REL_TO_EDGE_KIND.get(rel, default_p_kind)
            t_mid = str(par.get("target_maamar_id") or "").strip()
            if t_mid and t_mid in known_mids and t_mid != mid:
                is_inf = None if par.get("explicit_author_self_ref") else True
                raw_edges.append((m_nid, f"maamar:{t_mid}", p_kind, p_seg, None, is_inf))
                continue
            p_ref = str(par.get("sefaria_ref") or "").strip()
            if not p_ref:
                continue
            tw = par.get("target_work") or {}
            sefer_he = str((tw.get("sefer_he") if isinstance(tw, Mapping) else None) or "")
            p_nid, pw_ent = _ensure_source_node(
                p_ref,
                str(par.get("display_ref_he") or sefer_he or p_ref),
                provider=str(par.get("source_provider") or ""),
                work_he=sefer_he,
                available=True,
            )
            node_mids[p_nid].add(mid)
            if pw_ent is not None and pw_ent.work_id in included_work_ids:
                node_mids[f"work:{pw_ent.work_id}"].add(mid)
            raw_edges.append((m_nid, p_nid, p_kind, p_seg, None, True))

        for sr in doc.get("self_refs") or []:
            if not isinstance(sr, Mapping):
                continue
            t_mid = str(sr.get("target_maamar_id") or "").strip()
            if t_mid and t_mid in known_mids and t_mid != mid:
                sr_seg = max(1, int(sr.get("seg_index") or 1))
                raw_edges.append((m_nid, f"maamar:{t_mid}", "self_ref", sr_seg, None, None))

    # 3. Topics, Collective Motifs, Kushya Clusters, and Mashal Clusters
    if isinstance(topics_doc, Mapping):
        for top in topics_doc.get("topics") or []:
            if not isinstance(top, Mapping):
                continue
            tid = str(top.get("topic_id") or "").strip()
            if not tid:
                continue
            t_nid = _register_node(
                f"topic:{tid}",
                kind="Topic",
                label_he=str(top.get("term_he") or tid),
            )
            for occ in top.get("occurrences") or []:
                if not isinstance(occ, Mapping):
                    continue
                omid = str(occ.get("maamar_id") or "").strip()
                if omid in known_mids:
                    node_mids[t_nid].add(omid)
                    segs = list(occ.get("seg_indices") or [])
                    first_seg = max(1, int(segs[0])) if segs else None
                    raw_edges.append((f"maamar:{omid}", t_nid, "shares_topic", first_seg, None, None))

    if isinstance(collective_motifs_doc, Mapping):
        for mot in collective_motifs_doc.get("motifs") or []:
            if not isinstance(mot, Mapping):
                continue
            m_id = str(mot.get("motif_id") or "").strip()
            if not m_id:
                continue
            mot_nid = _register_node(
                f"motif:{m_id}",
                kind="Motif",
                label_he=str(mot.get("title_he") or m_id),
                base_ref=str(mot.get("base_locus_ref") or "") or None,
            )
            # Ensure rich motif title_he wins over citation display_ref_he
            if mot.get("title_he"):
                node_meta[mot_nid]["label_he"] = str(mot["title_he"]).strip()
            for occ in mot.get("occurrences") or []:
                if isinstance(occ, Mapping) and str(occ.get("maamar_id") or "") in known_mids:
                    omid = str(occ["maamar_id"])
                    node_mids[mot_nid].add(omid)
                    raw_edges.append(
                        (
                            f"maamar:{omid}",
                            mot_nid,
                            "shares_motif",
                            max(1, int(occ.get("seg_index") or 1)),
                            None,
                            None,
                        )
                    )
            for wit in mot.get("witnesses") or []:
                if not isinstance(wit, Mapping) or not wit.get("sefaria_ref"):
                    continue
                w_nid, _ = _ensure_source_node(
                    str(wit["sefaria_ref"]),
                    str(wit.get("display_ref_he") or wit["sefaria_ref"]),
                    provider=str(wit.get("source_provider") or ""),
                    work_he=str(wit.get("work_he") or ""),
                    available=wit.get("source_provider") != "unavailable",
                )
                raw_edges.append((mot_nid, w_nid, "motif_witness", None, None, None))

    kushya_clusters = (
        _coerce_kushya_matrix_models(list(graph_doc.get("kushya_matrix") or []))
        if isinstance(graph_doc, Mapping) and "kushya_matrix" in graph_doc
        else tuple(_fallback_kushya_matrix(shard_docs))
    )
    for k_cl in kushya_clusters:
        k_nid = _register_node(
            f"kushya:{k_cl.kushya_id}",
            kind="Kushya",
            label_he=k_cl.label_he,
        )
        for occ in k_cl.occurrences:
            if occ.maamar_id in known_mids:
                node_mids[k_nid].add(occ.maamar_id)
                raw_edges.append((f"maamar:{occ.maamar_id}", k_nid, "raises_kushya", occ.seg_index, None, None))
        for ar in k_cl.anchor_refs:
            ar_nid, _ = _ensure_source_node(ar.sefaria_ref, ar.display_he, available=True)
            raw_edges.append((k_nid, ar_nid, "kushya_anchors_source", None, None, None))

    if isinstance(graph_doc, Mapping):
        for msh in graph_doc.get("mashal_index") or []:
            if not isinstance(msh, Mapping):
                continue
            msh_id = str(msh.get("mashal_id") or "").strip()
            if not msh_id:
                continue
            msh_nid = _register_node(
                f"mashal:{msh_id}",
                kind="Mashal",
                label_he=str(msh.get("title_he") or msh_id),
            )
            for occ in msh.get("occurrences") or []:
                if isinstance(occ, Mapping) and str(occ.get("maamar_id") or "") in known_mids:
                    omid = str(occ["maamar_id"])
                    node_mids[msh_nid].add(omid)
                    raw_edges.append(
                        (
                            f"maamar:{omid}",
                            msh_nid,
                            "uses_mashal",
                            max(1, int(occ.get("seg_index") or 1)),
                            None,
                            None,
                        )
                    )

    # 3b. Cross-Year Chronological Evolution & Parsha<->Moed Calendar Bridge edges (O(N)-bounded)
    eff_cy_matrix = (
        cross_year_matrix if cross_year_matrix is not None else build_cross_year_matrix(shard_docs, generated_at=ts)
    )
    for cy_src, cy_dst, cy_kind, cy_inf in extract_topology_cross_year_edges(eff_cy_matrix, max_edges_per_maamar=2):
        if cy_src in node_meta and cy_dst in node_meta:
            raw_edges.append((cy_src, cy_dst, cast(GraphEdgeKind, cy_kind), None, None, cy_inf))

    # 3c. WP5 Typed Scholarly Predicates & Longitudinal `evolves_into` Chains
    from .graph_predicates import (
        TYPED_SCHOLARLY_PREDICATES,
        derive_maamar_typed_predicate_edges,
        serrano_disparity_backbone_filter,
    )

    typed_pred_edges, _evo_links = derive_maamar_typed_predicate_edges(shard_docs, themes_doc=themes_doc)
    for t_src, t_dst, t_kind, t_seg in typed_pred_edges:
        if t_dst.startswith("source:") and t_dst not in node_meta:
            raw_sref = t_dst.removeprefix("source:")
            _ensure_source_node(raw_sref, raw_sref, available=not reg.is_external_ref(raw_sref))
        if t_src in node_meta and t_dst in node_meta:
            if t_src.startswith("maamar:"):
                t_mid = t_src.removeprefix("maamar:")
                if t_mid in known_mids:
                    node_mids[t_dst].add(t_mid)
            raw_edges.append((t_src, t_dst, cast(GraphEdgeKind, t_kind), t_seg, None, None))

    # 4. Propagate transitive maamar DF sets up `Work -> Author -> ChassidicCourt`
    for w in reg.works:
        w_nid = f"work:{w.work_id}"
        if w_nid not in node_meta:
            continue
        w_set = node_mids.get(w_nid, set())
        if w.author_id and f"author:{w.author_id}" in node_meta:
            node_mids[f"author:{w.author_id}"].update(w_set)
        if w.court_id and f"court:{w.court_id}" in node_meta:
            node_mids[f"court:{w.court_id}"].update(w_set)
    for author_id, a_ent in reg.authors.items():
        a_nid = f"author:{author_id}"
        if a_nid in node_meta and a_ent.court_id and f"court:{a_ent.court_id}" in node_meta:
            node_mids[f"court:{a_ent.court_id}"].update(node_mids.get(a_nid, set()))

    # 5. Prune pure degree-1 leaf CanonicalSource & InterpretiveAngle singletons on multi-section corpora
    #    (rolling single-maamar leaf citations/parallels onto their Work node so 68-section gzip stays < 350 KB!)
    source_to_work_id: dict[str, str] = {
        s_id: d_id
        for s_id, d_id, ek, _sg, _ag, _inf in raw_edges
        if ek == "work_lineage" and s_id.startswith("source:") and d_id.startswith("work:")
    }
    protected_source_ids: set[str] = set()
    for s_id, d_id, ek, _sg, _ag, _inf in raw_edges:
        if ek in ("transmits_via_intermediary", "kushya_anchors_source", "motif_witness"):
            protected_source_ids.add(s_id)
            protected_source_ids.add(d_id)

    dropped_angle_ids: set[str] = set()
    dropped_source_ids: set[str] = set()
    if n_maamarim >= 10:
        for nid, meta in node_meta.items():
            df_cnt = len(node_mids.get(nid, set()))
            if meta["kind"] == "InterpretiveAngle" and df_cnt < 2:
                dropped_angle_ids.add(nid)
            elif (
                meta["kind"] == "CanonicalSource"
                and df_cnt < 2
                and not meta.get("is_ghost")
                and nid not in protected_source_ids
            ):
                dropped_source_ids.add(nid)

    surviving_ids = [nid for nid in node_meta if nid not in dropped_angle_ids and nid not in dropped_source_ids]

    # 6. Assign contiguous integer node indices in canonical `(kind_rank, node_id)` order
    kind_rank = {k: idx for idx, k in enumerate(GRAPH_NODE_KINDS)}
    sorted_node_ids = sorted(surviving_ids, key=lambda nid: (kind_rank[node_meta[nid]["kind"]], nid))
    idx_by_id: dict[str, int] = {}
    built_nodes: list[GraphTopologyNode] = []
    node_counts: Counter[str] = Counter()

    for idx, nid in enumerate(sorted_node_ids):
        idx_by_id[nid] = idx
        meta = node_meta[nid]
        m_set = node_mids.get(nid, set())
        df_val = 1 if meta["kind"] == "Maamar" else len(m_set)
        bw = (
            round(min(1.0, 0.15 + 0.05 * len(m_set)), 3)
            if meta["kind"] == "Maamar"
            else round(
                _compute_bridge_weight(
                    m_set,
                    maamar_sec_era,
                    total_maamarim=n_maamarim,
                    total_sections=n_sections,
                ),
                3,
            )
        )
        node_counts[meta["kind"]] += 1
        built_nodes.append(
            GraphTopologyNode(
                idx=idx,
                id=nid,
                kind=meta["kind"],
                label_he=meta["label_he"],
                df=df_val,
                year=meta["year"],
                seq=meta["seq"],
                tier=meta["tier"],
                stream=meta["stream"],
                court=meta["court"],
                section_id=meta["section_id"],
                sefaria_ref=meta["sefaria_ref"],
                base_ref=meta["base_ref"] if meta["kind"] == "Motif" else None,
                is_halachic=meta["is_halachic"],
                is_ghost=meta["is_ghost"],
                unresolved_id=meta["unresolved_id"],
                bridge_weight=bw,
            )
        )

    # 7. Deduplicate, weight (`1 / log(1 + N / df)`), and sort edges
    n_denom = max(1, n_maamarim)
    dedup_edges: dict[tuple[int, int, GraphEdgeKind], tuple[int | None, str | None, bool | None]] = {}
    for src_id, dst_id, ekind, seg_val, ang_val, inf_val in raw_edges:
        if src_id in dropped_angle_ids or dst_id in dropped_angle_ids or src_id in dropped_source_ids:
            continue
        eff_dst_id = dst_id
        eff_ang_val = ang_val
        if eff_dst_id in dropped_source_ids:
            mapped_work = source_to_work_id.get(eff_dst_id)
            if mapped_work and node_meta.get(src_id, {}).get("kind") == "Maamar":
                eff_dst_id = mapped_work
                eff_ang_val = None
            else:
                continue
        s_i = idx_by_id.get(src_id)
        d_i = idx_by_id.get(eff_dst_id)
        if s_i is None or d_i is None or s_i == d_i:
            continue
        ekey = (s_i, d_i, ekind)
        if ekey not in dedup_edges:
            dedup_edges[ekey] = (seg_val, eff_ang_val, inf_val)
        else:
            prev_seg, prev_ang, prev_inf = dedup_edges[ekey]
            best_seg = prev_seg if prev_seg is not None else seg_val
            best_ang = prev_ang if prev_ang is not None else eff_ang_val
            # Prefer deterministic (solid) over inferred (dashed) when both exist
            best_inf = None if (prev_inf is None or inf_val is None) else True
            dedup_edges[ekey] = (best_seg, best_ang, best_inf)

    # Apply Serrano multiscale disparity backbone filter to high-degree topic/motif hub edges
    # while protecting 100% of Scite intents, parallels, self-refs, lineage, and typed scholarly predicates.
    protected_edge_kinds: frozenset[str] = (
        frozenset(GRAPH_EDGE_KINDS) - frozenset({"shares_topic", "shares_motif"})
    ) | frozenset(TYPED_SCHOLARLY_PREDICATES)
    disparity_inputs: list[tuple[int, int, str, float]] = []
    path_weights_by_key: dict[tuple[int, int, GraphEdgeKind], float] = {}
    for s_i, d_i, ekind in sorted(dedup_edges, key=lambda k: (k[0], k[1], k[2])):
        hub_df = min(n_denom, max(1, built_nodes[s_i].df, built_nodes[d_i].df))
        pw = round(1.0 / math.log(1.0 + n_denom / hub_df), 3)
        path_weights_by_key[(s_i, d_i, ekind)] = pw
        importance = round(1.0 / max(0.05, pw), 4)
        disparity_inputs.append((s_i, d_i, str(ekind), importance))

    surviving_keys = (
        {
            (s_i, d_i, cast(GraphEdgeKind, ek))
            for s_i, d_i, ek, _imp in serrano_disparity_backbone_filter(
                disparity_inputs,
                alpha=0.35,
                min_edges_per_node=3,
                protected_kinds=protected_edge_kinds,
            )
        }
        if n_maamarim >= 10
        else set(dedup_edges.keys())
    )

    built_edges: list[GraphTopologyEdge] = []
    edge_counts: Counter[str] = Counter()
    for (s_i, d_i, ekind), (seg_val, ang_val, inf_val) in sorted(
        dedup_edges.items(),
        key=lambda item: (item[0][0], item[0][1], item[0][2]),
    ):
        if (s_i, d_i, ekind) not in surviving_keys:
            continue
        path_weight = path_weights_by_key[(s_i, d_i, ekind)]
        edge_counts[ekind] += 1
        built_edges.append(
            GraphTopologyEdge(
                src=s_i,
                dst=d_i,
                kind=ekind,
                weight=path_weight,
                seg_index=seg_val,
                angle_id=ang_val if n_maamarim < 10 else None,
                verified=False if inf_val else None,
            )
        )

    return GraphTopologyDocument(
        schema_version="1.0.0",
        generated_at=ts,
        total_maamarim=n_maamarim,
        detail_sections=detail_sections,
        node_kinds=GRAPH_NODE_KINDS,
        edge_kinds=GRAPH_EDGE_KINDS,
        stats=GraphTopologyStats(
            node_count=len(built_nodes),
            edge_count=len(built_edges),
            node_counts_by_kind={k: int(node_counts[k]) for k in GRAPH_NODE_KINDS if node_counts[k] > 0},
            edge_counts_by_kind={k: int(edge_counts[k]) for k in GRAPH_EDGE_KINDS if edge_counts[k] > 0},
            scite_intent_counts={k: int(scite_counts[k]) for k in SCITE_CITATION_INTENTS},
        ),
        nodes=tuple(built_nodes),
        edges=tuple(built_edges),
    )


def build_graph_section_details(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    graph_doc: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, GraphSectionDetailsShard]:
    """Build per-section lazy graph detail packs `data/indexes/graph_details/<section_id>.json`."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    ordered_shards = sorted(shard_docs.items(), key=lambda kv: _canonical_shard_order_key(kv[0], kv[1]))
    shards_by_sec: dict[str, list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    cit_intent_by_id: dict[str, SciteCitationIntent] = {}

    for mid, doc in ordered_shards:
        sec_id = str(doc.get("section_id") or "").strip()
        if not sec_id:
            continue
        shards_by_sec[sec_id].append((mid, doc))
        segs_by_idx = {
            int(s["seg_index"]): s for s in (doc.get("segments") or []) if isinstance(s, Mapping) and "seg_index" in s
        }
        k_refs = frozenset(
            str(c.get("sefaria_ref") or "").strip()
            for c in (doc.get("citations") or [])
            if isinstance(c, Mapping)
            and c.get("sefaria_ref")
            and (
                c.get("usage_role") == "kushya_target"
                or (segs_by_idx.get(int(c.get("seg_index") or 0)) or {}).get("discourse_role") == "kushya"
            )
        )
        for c in doc.get("citations") or []:
            if isinstance(c, Mapping) and c.get("citation_id"):
                cit_intent_by_id[str(c["citation_id"])] = classify_scite_citation_intent(
                    c,
                    seg=segs_by_idx.get(int(c.get("seg_index") or 0)),
                    maamar_kushya_refs=k_refs,
                )

    g_map = graph_doc if isinstance(graph_doc, Mapping) else {}
    out: dict[str, GraphSectionDetailsShard] = {}

    for sec_id, sec_items in sorted(shards_by_sec.items()):
        sec_mids = {mid for mid, _ in sec_items}
        sec_meta = SECTION_META_BY_ID.get(sec_id) or {}
        sec_title_he = str(sec_meta.get("title_he") or sec_id)

        cards: list[GraphDetailMaamarCard] = []
        for mid, doc in sec_items:
            title_obj = doc.get("title") or {}
            hdr_he = str((title_obj.get("header_he") if isinstance(title_obj, Mapping) else None) or mid).strip() or mid
            dh_he = str((title_obj.get("dibur_hamatchil_he") if isinstance(title_obj, Mapping) else None) or "").strip()
            yr_obj = doc.get("year") or {}
            yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
            yr_num = max(0, int(yr_obj.get("numeric") or 0)) if isinstance(yr_obj, Mapping) else 0
            era = str(yr_obj.get("historical_era") or "") if isinstance(yr_obj, Mapping) else ""
            if not era and yr_num > 0:
                era = era_for_year(yr_num)[0]
            occ_obj = doc.get("occasion") or {}
            occ_he = str(occ_obj.get("label_he") or "") if isinstance(occ_obj, Mapping) else ""
            raw_mavo = doc.get("mavo")
            mavo: Mapping[str, Any] = raw_mavo if isinstance(raw_mavo, Mapping) else {}
            raw_oa = mavo.get("opening_anchor")
            oa: Mapping[str, Any] = raw_oa if isinstance(raw_oa, Mapping) else {}
            raw_cy = mavo.get("core_yesod")
            cy: Mapping[str, Any] = raw_cy if isinstance(raw_cy, Mapping) else {}
            cards.append(
                GraphDetailMaamarCard(
                    maamar_id=mid,
                    section_id=sec_id,
                    header_he=hdr_he,
                    dibur_hamatchil_he=trim_word_boundary(dh_he, 120),
                    year_he=yr_he,
                    year_num=yr_num,
                    historical_era=era,
                    occasion_he=occ_he,
                    opening_anchor_ref=str(oa.get("sefaria_ref") or ""),
                    opening_anchor_he=str(oa.get("display_ref_he") or ""),
                    summary_he=trim_word_boundary(str(mavo.get("summary_he") or ""), 240),
                    core_yesod_he=trim_word_boundary(str(cy.get("statement_he") or ""), 240),
                    avodah_takeaway_he=trim_word_boundary(str(mavo.get("avodah_takeaway_he") or ""), 200),
                    citation_count=len(doc.get("citations") or []),
                    parallel_count=len(doc.get("parallels") or []),
                    kushya_count=len(mavo.get("kushyos") or []),
                )
            )

        halacha_list: list[GraphDetailHalachaBridge] = []
        for hlb in g_map.get("halacha_bridge_graph") or []:
            if not isinstance(hlb, Mapping):
                continue
            occs_raw = list(hlb.get("occurrences") or [])
            if not any(isinstance(o, Mapping) and o.get("maamar_id") in sec_mids for o in occs_raw):
                continue
            h_occs = tuple(
                GraphDetailHalachaOccurrence(
                    maamar_id=str(o["maamar_id"]),
                    title_he=str(o.get("title_he") or o["maamar_id"]),
                    parsha_id=str(o.get("parsha_id") or sec_id),
                    year_he=str(o.get("year_he") or ""),
                    seg_index=max(1, int(o.get("seg_index") or 1)),
                    source_type="parallel" if o.get("source_type") == "parallel" else "citation",
                    synthesis_excerpt_he=str(o.get("synthesis_excerpt_he") or ""),
                    parallel_id=str(o["parallel_id"]) if o.get("parallel_id") else None,
                    citation_id=str(o["citation_id"]) if o.get("citation_id") else None,
                )
                for o in occs_raw
                if isinstance(o, Mapping) and o.get("maamar_id")
            )
            if h_occs:
                halacha_list.append(
                    GraphDetailHalachaBridge(
                        bridge_id=str(hlb["bridge_id"]),
                        halacha_ref=str(hlb["halacha_ref"]),
                        halacha_display_he=str(hlb["halacha_display_he"]),
                        halacha_work_he=str(hlb["halacha_work_he"]),
                        halacha_stream=str(hlb["halacha_stream"]),
                        occurrences=h_occs,
                    )
                )

        rare_list: list[GraphDetailRarePairBridge] = []
        for rpb in g_map.get("rare_pair_bridges") or []:
            if not isinstance(rpb, Mapping):
                continue
            m_occs_raw = list(rpb.get("maamar_occurrences") or [])
            if not any(isinstance(o, Mapping) and o.get("maamar_id") in sec_mids for o in m_occs_raw):
                continue
            rp_occs = tuple(
                GraphDetailRarePairOccurrence(
                    maamar_id=str(o["maamar_id"]),
                    title_he=str(o.get("title_he") or o["maamar_id"]),
                    parsha_id=str(o.get("parsha_id") or sec_id),
                    year_he=str(o.get("year_he") or ""),
                    seg_index_a=max(1, int(o.get("seg_index_a") or 1)),
                    seg_index_b=max(1, int(o.get("seg_index_b") or 1)),
                )
                for o in m_occs_raw
                if isinstance(o, Mapping) and o.get("maamar_id")
            )
            ext_brs = tuple(
                GraphDetailExternalBridge(
                    target_ref=str(eb["target_ref"]),
                    target_work_he=str(eb["target_work_he"]),
                    target_stream=str(eb["target_stream"]),
                    source_provider=str(eb["source_provider"]),
                    relationship_note_he=str(eb["relationship_note_he"]) if eb.get("relationship_note_he") else None,
                )
                for eb in (rpb.get("external_bridges") or [])
                if isinstance(eb, Mapping) and eb.get("target_ref")
            )
            if rp_occs:
                rare_list.append(
                    GraphDetailRarePairBridge(
                        bridge_id=str(rpb["bridge_id"]),
                        ref_a=str(rpb["ref_a"]),
                        display_a_he=str(rpb["display_a_he"]),
                        ref_b=str(rpb["ref_b"]),
                        display_b_he=str(rpb["display_b_he"]),
                        pair_idf_score=float(rpb.get("pair_idf_score") or 0.0),
                        maamar_occurrences=rp_occs,
                        external_bridges=ext_brs,
                    )
                )

        mashal_list: list[GraphDetailMashalCluster] = []
        for msh in g_map.get("mashal_index") or []:
            if not isinstance(msh, Mapping):
                continue
            occs_raw = list(msh.get("occurrences") or [])
            if not any(isinstance(o, Mapping) and o.get("maamar_id") in sec_mids for o in occs_raw):
                continue
            m_occs = tuple(
                GraphDetailMashalOccurrence(
                    maamar_id=str(o["maamar_id"]),
                    title_he=str(o.get("title_he") or o["maamar_id"]),
                    parsha_id=str(o.get("parsha_id") or sec_id),
                    year_he=str(o.get("year_he") or ""),
                    seg_index=max(1, int(o.get("seg_index") or 1)),
                    excerpt_he=str(o.get("excerpt_he") or msh.get("title_he") or "משל"),
                    parallel_target_ref=str(o["parallel_target_ref"]) if o.get("parallel_target_ref") else None,
                )
                for o in occs_raw
                if isinstance(o, Mapping) and o.get("maamar_id")
            )
            if m_occs:
                mashal_list.append(
                    GraphDetailMashalCluster(
                        mashal_id=str(msh["mashal_id"]),
                        motif_key=str(msh["motif_key"]),
                        title_he=str(msh["title_he"]),
                        keywords_he=tuple(str(kw) for kw in (msh.get("keywords_he") or []) if kw),
                        occurrences=m_occs,
                    )
                )

        triad_list: list[GraphDetailLineageTriad] = []
        for trd in g_map.get("lineage_triads") or []:
            if not isinstance(trd, Mapping) or trd.get("maamar_id") not in sec_mids:
                continue

            def _coerce_tnode(n: Mapping[str, Any]) -> GraphDetailTriadNode:
                return GraphDetailTriadNode(
                    parallel_id=str(n["parallel_id"]) if n.get("parallel_id") else None,
                    citation_id=str(n["citation_id"]) if n.get("citation_id") else None,
                    source_text_available=bool(n.get("source_text_available", True)),
                    target_sefer_he=str(n["target_sefer_he"]),
                    author_he=str(n.get("author_he") or ""),
                    intellectual_stream=str(n["intellectual_stream"]),
                    sefaria_ref=str(n["sefaria_ref"]),
                    display_ref_he=str(n["display_ref_he"]),
                    relationship_type=str(n["relationship_type"]),
                    seg_index=max(1, int(n["seg_index"])) if n.get("seg_index") else None,
                    one_line_note_he=str(n["one_line_note_he"]) if n.get("one_line_note_he") else None,
                )

            roots = tuple(_coerce_tnode(n) for n in (trd.get("root_nodes") or []) if isinstance(n, Mapping))
            if not roots:
                continue
            avnei = tuple(_coerce_tnode(n) for n in (trd.get("avnei_nezer_nodes") or []) if isinstance(n, Mapping))
            triad_list.append(
                GraphDetailLineageTriad(
                    triad_id=str(trd["triad_id"]),
                    maamar_id=str(trd["maamar_id"]),
                    title_he=str(trd["title_he"]),
                    parsha_id=str(trd.get("parsha_id") or sec_id),
                    year_he=str(trd.get("year_he") or ""),
                    root_nodes=roots,
                    avnei_nezer_nodes=avnei,
                    synthesis_summary_he=str(trd.get("synthesis_summary_he") or ""),
                    shared_anchors=tuple(str(a) for a in (trd.get("shared_anchors") or []) if a),
                )
            )

        expounder_list: list[GraphDetailCitationExpounder] = []
        for ceg in g_map.get("citation_expounder_graph") or []:
            if not isinstance(ceg, Mapping):
                continue
            angles_out: list[GraphDetailAngleGroup] = []
            touches_sec = False
            for ang in ceg.get("angles") or []:
                if not isinstance(ang, Mapping):
                    continue
                sm_raw = list(ang.get("sm_occurrences") or [])
                if any(isinstance(o, Mapping) and o.get("maamar_id") in sec_mids for o in sm_raw):
                    touches_sec = True
                sm_occs = tuple(
                    GraphDetailExpounderSmOccurrence(
                        maamar_id=str(o["maamar_id"]),
                        seg_index=max(1, int(o.get("seg_index") or 1)),
                        citation_id=str(o["citation_id"]) if o.get("citation_id") else None,
                        scite_intent=cit_intent_by_id.get(str(o.get("citation_id") or "")),
                        title_he=str(o.get("title_he") or o["maamar_id"]),
                        parsha_id=str(o.get("parsha_id") or sec_id),
                        year_he=str(o.get("year_he") or ""),
                    )
                    for o in sm_raw
                    if isinstance(o, Mapping) and o.get("maamar_id")
                )
                ext_exps = tuple(
                    GraphDetailExternalExpounder(
                        sefaria_ref=str(ex["sefaria_ref"]),
                        display_he=str(ex["display_he"]),
                        sefaria_url=str(ex["sefaria_url"]) if ex.get("sefaria_url") else None,
                        relationship_tier=(
                            "parallel_drasha"
                            if ex.get("relationship_tier") == "parallel_drasha"
                            else "primary_expounder"
                        ),
                        one_line_note_he=str(ex.get("one_line_note_he") or ""),
                    )
                    for ex in (ang.get("external_expounders") or [])
                    if isinstance(ex, Mapping) and ex.get("sefaria_ref")
                )
                if sm_occs or ext_exps:
                    angles_out.append(
                        GraphDetailAngleGroup(
                            angle_id=str(ang["angle_id"]),
                            angle_label_he=str(ang["angle_label_he"]),
                            sm_occurrences=sm_occs,
                            external_expounders=ext_exps,
                        )
                    )
            if touches_sec and angles_out:
                expounder_list.append(
                    GraphDetailCitationExpounder(
                        base_ref=str(ceg["base_ref"]),
                        display_he=str(ceg["display_he"]),
                        angles=tuple(angles_out),
                    )
                )

        echo_list: list[GraphDetailBeitAbbaEcho] = []
        for bae in g_map.get("beit_abba_echoes") or []:
            if not isinstance(bae, Mapping):
                continue
            occs_raw = list(bae.get("occurrences") or [])
            crefs_raw = list(bae.get("corpus_refs") or [])
            touches_echo = any(isinstance(o, Mapping) and o.get("maamar_id") in sec_mids for o in occs_raw) or any(
                isinstance(cr, Mapping) and cr.get("section_id") == sec_id for cr in crefs_raw
            )
            if not touches_echo:
                continue
            b_occs = tuple(
                GraphDetailBeitAbbaOccurrence(
                    maamar_id=str(o["maamar_id"]),
                    title_he=str(o.get("title_he") or ""),
                    parsha_id=str(o.get("parsha_id") or ""),
                    year_he=str(o.get("year_he") or ""),
                    seg_index=max(1, int(o.get("seg_index") or 1)),
                    cue_he=str(o.get("cue_he") or ""),
                    excerpt_he=str(o.get("excerpt_he") or ""),
                )
                for o in occs_raw
                if isinstance(o, Mapping) and o.get("maamar_id")
            )
            b_crefs = tuple(
                GraphDetailBeitAbbaCorpusRef(
                    unit_ref=str(cr["unit_ref"]),
                    section_id=str(cr["section_id"]),
                    section_title_he=str(cr.get("section_title_he") or ""),
                    year_he=str(cr.get("year_he") or ""),
                    cue_he=str(cr.get("cue_he") or ""),
                    excerpt_he=str(cr.get("excerpt_he") or ""),
                )
                for cr in crefs_raw
                if isinstance(cr, Mapping) and cr.get("unit_ref") and cr.get("section_id")
            )
            echo_list.append(
                GraphDetailBeitAbbaEcho(
                    cluster_id=str(bae["cluster_id"]),
                    cue_summary_he=str(bae["cue_summary_he"]),
                    shared_stems=tuple(str(s) for s in (bae.get("shared_stems") or []) if s),
                    corpus_spans_count=max(2, int(bae.get("corpus_spans_count") or 2)),
                    parshiyos_count=max(1, int(bae.get("parshiyos_count") or 1)),
                    corpus_refs=b_crefs,
                    occurrences=b_occs,
                )
            )

        out[sec_id] = GraphSectionDetailsShard(
            schema_version="1.0.0",
            generated_at=ts,
            section_id=sec_id,
            section_title_he=sec_title_he,
            maamar_cards=tuple(cards),
            halacha_bridge_graph=tuple(halacha_list),
            rare_pair_bridges=tuple(rare_list),
            mashal_index=tuple(mashal_list),
            lineage_triads=tuple(triad_list),
            citation_expounder_graph=tuple(expounder_list),
            beit_abba_echoes=tuple(echo_list),
        )

    return out


_STAGE_INVARIANT_NON_PARALLEL_STAGES: frozenset[str] = frozenset({"parallel_merge", "rashei_tevos"})


def _index_fingerprint_payload(
    kind: str,
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    extra_sig: object = None,
) -> str:
    """Compute a deterministic SHA-256 fingerprint over the full non-parallel/non-RT shard slice."""
    rows: list[object] = [kind, extra_sig]
    for mid, doc in sorted(shard_docs.items()):
        segs_slice = [
            {sk: sv for sk, sv in s.items() if sk != "rashei_tevos"}
            for s in (doc.get("segments") or ())
            if isinstance(s, Mapping)
        ]
        doc_slice = {k: v for k, v in doc.items() if k not in ("parallels", "segments")}
        doc_slice["segments"] = segs_slice
        rows.append((mid, doc_slice))
    return hashlib.sha256(serialize_json_bytes(rows)).hexdigest()


def _load_index_fingerprints(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        raw = fast_loads(path.read_bytes())
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
    except (OSError, ValueError, TypeError):
        return {}
    return {}


def _file_stat_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def rebuild_and_commit_corpus_indexes(
    *,
    data_dir: PathLike,
    shard_docs: dict[str, dict[str, Any]],
    audits_doc: dict[str, Any],
    sqlite_path: PathLike,
    changed_shard_writes: WriteSpec = (),
    extra_meta_by_cid: dict[str, dict[str, Any]] | None = None,
    pre_checks: Iterable[Callable[[], Any]] = (),
    local_db_indexed_segments: int | None = None,
    stage: str = "corpus_index_commit",
    log_path: PathLike | None = None,
    sources_builder: Callable[[Mapping[str, Mapping[str, Any]]], dict[str, Any]] | None = None,
    unresolved_builder: Callable[..., dict[str, Any]] | None = None,
    manifest_licenses_builder: Callable[..., Any] | None = None,
    prebuilt_toc_doc: dict[str, Any] | None = None,
    topics_doc: dict[str, Any] | None = None,
    themes_doc: dict[str, Any] | None = None,
    extra_index_writes: WriteSpec = (),
    build_graph_fn: Callable[..., dict[str, Any]] | None = None,
    manifest_overrides: Mapping[str, Any] | None = None,
    local_db_dir: PathLike | None = None,
) -> dict[str, Any]:
    """Compute toc, sources, unresolved_sources, audits, optional topics/themes/graph, and manifest, validate, and commit atomically."""
    d_dir = Path(data_dir)
    repo_root = Path(__file__).resolve().parents[2]
    d_resolved = d_dir.resolve()
    toc_path = d_dir / "toc.json"
    sources_path = d_dir / "indexes" / "sources.json"
    topics_path = d_dir / "indexes" / "topics.json"
    themes_path = d_dir / "themes.json"
    unresolved_path = d_dir / "unresolved_sources.json"
    manifest_path = d_dir / "manifest.json"
    graph_path = d_dir / "indexes" / "graph.json"
    workspace_local_db = Path(local_db_dir) if local_db_dir is not None else (d_dir.parent / "local_db")
    allow_local_db_writes = (
        local_db_dir is not None
        or d_resolved == (repo_root / "data").resolve()
        or not d_resolved.is_relative_to(repo_root)
        or d_resolved.parent != repo_root
    )
    sqlite_p = Path(sqlite_path)

    # Compute citation verification summary counts & per-maamar citation counts in memory
    det_total = 0
    blind_total = 0
    unconf_total = 0
    cit_count_by_mid: dict[str, int] = {}
    used_cit_aids: set[str] = set()
    for mid, doc in sorted(shard_docs.items()):
        cits = doc.get("citations") or []
        cit_count_by_mid[mid] = len(cits)
        for c in cits:
            aid = (c.get("verification") or {}).get("audit_id")
            if aid:
                used_cit_aids.add(aid)
            st = (c.get("verification") or {}).get("status")
            if st == "unconfirmed_marked_circle" or c.get("source_text_available") is False:
                unconf_total += 1
            elif (c.get("verification") or {}).get("method") == "deterministic_ngram":
                det_total += 1
            else:
                blind_total += 1

    index_writes: list[tuple[Path, Any]] = []

    if prebuilt_toc_doc is not None:
        index_writes.append((toc_path, prebuilt_toc_doc))
    elif toc_path.exists():
        toc_doc = fast_loads(toc_path.read_bytes())
        par_stats_by_mid: dict[str, tuple[int, int, int]] = {}
        for mid_p, doc_p in shard_docs.items():
            pars_p = doc_p.get("parallels") or ()
            iyun_p = sum(1 for p in pars_p if isinstance(p, Mapping) and (p.get("tier") or "iyun") == "iyun")
            ayen_p = sum(1 for p in pars_p if isinstance(p, Mapping) and p.get("tier") == "ayen_od")
            par_stats_by_mid[mid_p] = (len(pars_p), iyun_p, ayen_p)
        for vol in toc_doc.get("volumes", []):
            for sec in vol.get("sections", []):
                for yr in sec.get("years", []):
                    for m_entry in yr.get("maamarim", []):
                        mid = m_entry["maamar_id"]
                        st_obj = m_entry.setdefault("stats", {})
                        if mid in cit_count_by_mid:
                            st_obj["citation_count"] = cit_count_by_mid[mid]
                        if mid in par_stats_by_mid:
                            p_tot, p_iyun, p_ayen = par_stats_by_mid[mid]
                            st_obj["parallel_count"] = p_tot
                            st_obj["iyun_count"] = p_iyun
                            st_obj["ayen_od_count"] = p_ayen
                        if mid in shard_docs:
                            t_ids_now = [
                                str(tm.get("theme_id") or "")
                                for tm in (shard_docs[mid].get("theme_memberships") or ())
                                if isinstance(tm, Mapping) and str(tm.get("theme_id") or "").strip()
                            ]
                            m_entry["theme_ids"] = list(dict.fromkeys(t_ids_now))
        index_writes.append((toc_path, toc_doc))

    _LOG.info("[commit:%s] Building sources/unresolved/audits/indexes across %d shard(s)...", stage, len(shard_docs))
    now_iso = datetime.now(timezone.utc).isoformat()
    build_sources = sources_builder or rebuild_sources_index

    if topics_doc is not None:
        index_writes.append((topics_path, topics_doc))
    if themes_doc is not None:
        index_writes.append((themes_path, themes_doc))
    if isinstance(extra_index_writes, Mapping):
        extra_map = cast(Mapping[PathLike, Any], extra_index_writes)
        index_writes.extend((Path(k), v) for k, v in extra_map.items())
    else:
        index_writes.extend((Path(p), obj) for p, obj in extra_index_writes)

    default_unresolved = unresolved_builder is None
    if unresolved_builder is None:
        import unresolved_sources_store as uss

        unresolved_builder = uss.rebuild_unresolved_sources_from_shards

    unres_kwargs: dict[str, Any] = {"out_path": unresolved_path}
    if extra_meta_by_cid is not None:
        unres_kwargs["extra_meta_by_cid"] = extra_meta_by_cid
    sig_params = inspect.signature(unresolved_builder).parameters
    if "confirmed_oral_uids" in sig_params:
        import unresolved_sources_store as uss_mod

        unres_kwargs["confirmed_oral_uids"] = uss_mod.load_confirmed_oral_uids(
            workspace_local_db / "external_source_overrides.json"
        )
    if "write" in sig_params:
        unres_kwargs["write"] = False

    licenses_fn: Callable[..., Any]
    if manifest_licenses_builder is None:
        import source_license_resolver as slr

        licenses_fn = slr.build_manifest_source_licenses
    else:
        licenses_fn = manifest_licenses_builder

    manifest_doc: dict[str, Any] = fast_loads(manifest_path.read_bytes()) if manifest_path.exists() else {}
    if manifest_overrides:
        for mk, mv in manifest_overrides.items():
            if mk in ("provenance", "verification_summary", "entrypoints") and isinstance(mv, Mapping):
                manifest_doc.setdefault(mk, {}).update(mv)
            else:
                manifest_doc[mk] = mv
    manifest_doc["generated_at"] = now_iso
    eps = manifest_doc.setdefault("entrypoints", {})
    eps["unresolved_sources"] = "data/unresolved_sources.json"
    eps["sources_manifest"] = "data/indexes/sources_manifest.json"
    eps["sources_shard_pattern"] = "data/indexes/sources/{category}.json"
    eps["kushya_index"] = "data/indexes/kushya_index.json"
    eps["concordance_terms"] = "data/indexes/concordance_terms.json"
    eps["cross_year_matrix"] = "data/indexes/cross_year_matrix.json"
    eps["biurei_musagim"] = "data/indexes/biurei_musagim.json"
    eps["era_and_lineage"] = "data/indexes/era_and_lineage.json"
    eps["graph_topology"] = "data/indexes/graph_topology.json"
    eps["graph_details_pattern"] = "data/indexes/graph_details/{section_id}.json"
    eps["sugya_dossiers"] = "data/indexes/sugya_dossiers.json"
    eps["blueprint_matches"] = "data/indexes/blueprint_matches.json"
    if topics_doc is not None or topics_path.exists():
        eps["topic_index"] = "data/indexes/topics.json"
    if themes_doc is not None or themes_path.exists():
        eps["themes"] = "data/themes.json"
    if audits_doc is not None:
        eps["audits"] = "data/audits/index.json"
        eps["audits_shard_pattern"] = "data/audits/{section_id}.json"
        eps["audits_global"] = "data/audits/global.json"

    eff_topics_doc: Mapping[str, Any] | None = topics_doc
    if eff_topics_doc is None and topics_path.exists():
        loaded_t = fast_loads(topics_path.read_bytes())
        if isinstance(loaded_t, Mapping):
            eff_topics_doc = loaded_t

    eff_themes_doc: Mapping[str, Any] | None = themes_doc
    if eff_themes_doc is None and themes_path.exists():
        loaded_th = fast_loads(themes_path.read_bytes())
        if isinstance(loaded_th, Mapping):
            eff_themes_doc = loaded_th

    if build_graph_fn is None and graph_path.exists():
        import build_beit_midrash_graph as _bbmg

        build_graph_fn = _bbmg.build_graph

    g_params: Mapping[str, inspect.Parameter] = {}
    g_kwargs: dict[str, Any] = {}
    if build_graph_fn is not None:
        g_params = inspect.signature(build_graph_fn).parameters
        if "db_path" in g_params:
            g_kwargs["db_path"] = sqlite_p
        if "out_path" in g_params:
            g_kwargs["out_path"] = None
        if "citation_graph_path" in g_params:
            g_kwargs["citation_graph_path"] = workspace_local_db / "citation_graph.sqlite"
        if "themes_doc" in g_params and isinstance(eff_themes_doc, Mapping):
            g_kwargs["themes_doc"] = eff_themes_doc

    sources_manifest_path = d_dir / "indexes" / "sources_manifest.json"
    sources_shards_dir = d_dir / "indexes" / "sources"
    collective_motifs_path = d_dir / "indexes" / "collective_motifs.json"
    kushya_index_path = d_dir / "indexes" / "kushya_index.json"
    concordance_path = d_dir / "indexes" / "concordance_terms.json"
    cross_year_path = d_dir / "indexes" / "cross_year_matrix.json"
    biurei_musagim_path = d_dir / "indexes" / "biurei_musagim.json"
    era_and_lineage_path = d_dir / "indexes" / "era_and_lineage.json"
    topology_path = d_dir / "indexes" / "graph_topology.json"
    graph_details_dir = d_dir / "indexes" / "graph_details"
    sugya_dossiers_path = d_dir / "indexes" / "sugya_dossiers.json"
    blueprint_matches_path = d_dir / "indexes" / "blueprint_matches.json"

    has_motif_cits = any(bool(c.get("motif_id")) for doc in shard_docs.values() for c in (doc.get("citations") or []))
    cy_edges_path = workspace_local_db / "cross_year_verified_edges.json"
    verified_cy_edges = load_verified_cross_year_edges(cy_edges_path) if cy_edges_path.is_file() else ()
    bm_curated = workspace_local_db / "biurei_musagim_curated.json"
    eff_bm_curated = bm_curated if bm_curated.is_file() else DEFAULT_BIUREI_MUSAGIM_CURATED_PATH
    el_curated = workspace_local_db / "era_and_lineage_curated.json"
    eff_el_curated = el_curated if el_curated.is_file() else DEFAULT_ERA_AND_LINEAGE_CURATED_PATH

    # Per-index input fingerprints allow `parallel_merge` / `rashei_tevos` commits to skip
    # rebuilding indexes whose inputs are provably invariant to those stages.
    fp_path = workspace_local_db / "index_build_fingerprints.json"
    prev_fps = _load_index_fingerprints(fp_path) if allow_local_db_writes else {}
    stage_allows_skip = allow_local_db_writes and stage in _STAGE_INVARIANT_NON_PARALLEL_STAGES
    cur_fps: dict[str, str] = {
        "concordance_terms": _index_fingerprint_payload(
            "concordance_terms",
            shard_docs,
            extra_sig=hashlib.sha256(serialize_json_bytes(eff_topics_doc)).hexdigest()
            if eff_topics_doc is not None
            else "",
        ),
        "biurei_musagim": _index_fingerprint_payload(
            "biurei_musagim",
            shard_docs,
            extra_sig=(_file_stat_sig(eff_bm_curated), _file_stat_sig(sqlite_p)),
        ),
        "era_and_lineage": _index_fingerprint_payload(
            "era_and_lineage",
            shard_docs,
            extra_sig=_file_stat_sig(eff_el_curated),
        ),
        "collective_motifs": _index_fingerprint_payload(
            "collective_motifs",
            shard_docs,
            extra_sig=(
                _file_stat_sig(workspace_local_db / "collective_motif_registry.json"),
                _file_stat_sig(workspace_local_db / "pipeline_learning.json"),
            ),
        ),
        "unresolved_sources": _index_fingerprint_payload(
            "unresolved_sources",
            shard_docs,
            extra_sig=(
                sorted(unres_kwargs.get("confirmed_oral_uids") or ()),
                extra_meta_by_cid is not None,
                _file_stat_sig(toc_path),
                _file_stat_sig(unresolved_path),
            ),
        ),
    }

    skip_concordance = (
        stage_allows_skip
        and concordance_path.is_file()
        and prev_fps.get("concordance_terms") == cur_fps["concordance_terms"]
    )
    skip_biurei = (
        stage_allows_skip
        and biurei_musagim_path.is_file()
        and prev_fps.get("biurei_musagim") == cur_fps["biurei_musagim"]
    )
    skip_era = (
        stage_allows_skip
        and era_and_lineage_path.is_file()
        and prev_fps.get("era_and_lineage") == cur_fps["era_and_lineage"]
    )
    skip_collective = (
        stage_allows_skip
        and collective_motifs_path.is_file()
        and prev_fps.get("collective_motifs") == cur_fps["collective_motifs"]
    )
    skip_unresolved = (
        stage_allows_skip
        and default_unresolved
        and extra_meta_by_cid is None
        and "write" in sig_params
        and unresolved_path.is_file()
        and prev_fps.get("unresolved_sources") == cur_fps["unresolved_sources"]
    )

    # Run `unresolved_builder` sequentially BEFORE Wave A because `rebuild_unresolved_sources_from_shards`
    # stamps canonical unavailable defaults (`unresolved_source_id`, etc.) onto `shard_docs` in-place.
    if skip_unresolved:
        unresolved_doc = fast_loads(unresolved_path.read_bytes())
    else:
        unresolved_doc = unresolved_builder(shard_docs, **unres_kwargs)
        if "write" in sig_params:
            index_writes.append((unresolved_path, unresolved_doc))

    # Pre-warm shared thread-safe singleton registries once on the main thread before Wave A
    get_works_registry()

    # Wave A: strictly read-only index builders executed concurrently via ThreadPoolExecutor
    wave_a_tasks: dict[str, Callable[[], Any]] = {}

    def _task_sources() -> tuple[JsonObject, SourcesManifestDocument, dict[str, JsonObject]]:
        s_doc = build_sources(shard_docs)
        s_manifest, s_shards = build_sharded_sources_indexes(s_doc, generated_at=now_iso)
        return s_doc, s_manifest, s_shards

    wave_a_tasks["sources"] = _task_sources

    if audits_doc is not None:
        wave_a_tasks["audits"] = lambda: build_sharded_audit_writes(
            list(audits_doc.get("audits") or []),
            schema_version=str(audits_doc.get("schema_version") or "1.0.0"),
            audits_dir=d_dir / "audits",
            root=d_dir.parent,
            known_sections=set(SECTION_META_BY_ID.keys()),
        )

    if build_graph_fn is not None:
        _bg_fn = build_graph_fn
        wave_a_tasks["graph"] = lambda: _bg_fn(shard_docs, **g_kwargs)

    if has_motif_cits or collective_motifs_path.exists():
        if not skip_collective:
            from .adaptive_learning import AdaptiveLearningStore
            from .collective_motifs import build_collective_motifs_index

            _lrn_store = AdaptiveLearningStore.load(workspace_local_db / "pipeline_learning.json")
            wave_a_tasks["collective_motifs"] = lambda: build_collective_motifs_index(
                shard_docs,
                store=_lrn_store,
                sqlite_path=sqlite_p if sqlite_p.exists() else None,
                registry_path=workspace_local_db / "collective_motif_registry.json",
                out_path=collective_motifs_path,
                write=False,
            )

    if not skip_concordance:
        wave_a_tasks["concordance"] = lambda: build_concordance_terms_index(
            shard_docs,
            topics_doc=eff_topics_doc,
            generated_at=now_iso,
        )

    wave_a_tasks["cross_year"] = lambda: build_cross_year_matrix(
        shard_docs,
        verified_edges=verified_cy_edges,
        generated_at=now_iso,
    )

    if not skip_biurei:
        wave_a_tasks["biurei_musagim"] = lambda: build_biurei_musagim_index(
            shard_docs,
            curated_path=eff_bm_curated,
            sqlite_path=sqlite_p,
            generated_at=now_iso,
        )

    if not skip_era:
        wave_a_tasks["era_and_lineage"] = lambda: build_era_and_lineage_index(
            shard_docs,
            curated_path=eff_el_curated,
            generated_at=now_iso,
        )

    wave_a_tasks["licenses"] = lambda: licenses_fn(shard_docs)

    wave_a_res = run_named_tasks(wave_a_tasks, cap=6)

    sources_doc, sources_manifest_model, category_source_shards = wave_a_res["sources"]
    index_writes.append((sources_path, sources_doc))
    index_writes.append((sources_manifest_path, sources_manifest_model.model_dump(mode="json", exclude_none=True)))
    for corp_id, corp_shard_doc in sorted(category_source_shards.items()):
        index_writes.append((sources_shards_dir / f"{corp_id}.json", corp_shard_doc))

    if "audits" in wave_a_res:
        index_writes.extend(wave_a_res["audits"].items())

    graph_doc: dict[str, Any] | None = None
    if build_graph_fn is not None:
        graph_doc = wave_a_res["graph"]
        if graph_doc is not None and "out_path" in g_params:
            index_writes.append((graph_path, graph_doc))
        if graph_doc is not None or graph_path.exists():
            eps["beit_midrash_graph"] = "data/indexes/graph.json"
    elif graph_path.exists():
        eps["beit_midrash_graph"] = "data/indexes/graph.json"
        if (d_dir / "indexes" / "graph_pillars" / "manifest.json").exists():
            eps["beit_midrash_graph_pillars"] = "data/indexes/graph_pillars/manifest.json"

    eff_graph_doc: Mapping[str, Any] | None = graph_doc
    if eff_graph_doc is None and graph_path.exists():
        loaded_g = fast_loads(graph_path.read_bytes())
        if isinstance(loaded_g, Mapping):
            eff_graph_doc = loaded_g

    collective_motifs_doc: dict[str, Any] | None = None
    if has_motif_cits or collective_motifs_path.exists():
        if skip_collective:
            loaded_cm = fast_loads(collective_motifs_path.read_bytes())
            if isinstance(loaded_cm, dict):
                collective_motifs_doc = loaded_cm
        else:
            collective_motifs_doc = wave_a_res["collective_motifs"]
            index_writes.append((collective_motifs_path, collective_motifs_doc))
        eps["collective_motifs"] = "data/indexes/collective_motifs.json"

    if (
        isinstance(eff_graph_doc, dict)
        and isinstance(eff_topics_doc, Mapping)
        and isinstance(eff_graph_doc.get("mashal_index"), list)
        and eff_graph_doc["mashal_index"]
        and any("mashal_facets" not in m for m in eff_graph_doc["mashal_index"] if isinstance(m, Mapping))
    ):
        import build_beit_midrash_graph as _bbmg_facets
        from .schemas import TopicIndexDocument

        _bbmg_facets.annotate_mashal_nimshal_facets(
            eff_graph_doc["mashal_index"],
            TopicIndexDocument.model_validate(eff_topics_doc),
        )
        if not any(wp == graph_path for wp, _ in index_writes):
            index_writes.append((graph_path, eff_graph_doc))

    cross_year_model = wave_a_res["cross_year"]
    need_pillars = isinstance(eff_graph_doc, Mapping) and (
        any(wp == graph_path for wp, _ in index_writes)
        or not (d_dir / "indexes" / "graph_pillars" / "manifest.json").exists()
    )

    # Wave B: read-only builders dependent on `eff_graph_doc` / `cross_year_model` run concurrently
    wave_b_tasks: dict[str, Callable[[], Any]] = {
        "kushya": lambda: build_kushya_index(
            shard_docs,
            kushya_matrix=(
                list(eff_graph_doc.get("kushya_matrix") or [])
                if isinstance(eff_graph_doc, Mapping) and "kushya_matrix" in eff_graph_doc
                else None
            ),
            generated_at=now_iso,
        ),
        "topology": lambda: build_graph_topology(
            shard_docs,
            topics_doc=eff_topics_doc,
            themes_doc=eff_themes_doc,
            collective_motifs_doc=collective_motifs_doc,
            graph_doc=eff_graph_doc,
            cross_year_matrix=cross_year_model,
            citation_graph_path=workspace_local_db / "citation_graph.sqlite",
            generated_at=now_iso,
        ),
        "section_details": lambda: build_graph_section_details(
            shard_docs,
            graph_doc=eff_graph_doc,
            generated_at=now_iso,
        ),
    }
    if need_pillars and isinstance(eff_graph_doc, Mapping):
        import build_beit_midrash_graph as _bbmg_pil

        _g_for_pil = eff_graph_doc
        wave_b_tasks["graph_pillars"] = lambda: (
            _bbmg_pil.GRAPH_PILLARS_SUBDIR,
            _bbmg_pil.build_graph_pillars_shards(_g_for_pil),
        )

    wave_b_res = run_named_tasks(wave_b_tasks, cap=4)

    if "graph_pillars" in wave_b_res:
        pil_subdir, pil_shards = wave_b_res["graph_pillars"]
        pillars_dir = d_dir / "indexes" / pil_subdir
        for p_fname, p_payload in pil_shards.items():
            index_writes.append((pillars_dir / p_fname, p_payload))
        eps["beit_midrash_graph_pillars"] = f"data/indexes/{pil_subdir}/manifest.json"

    kushya_model = wave_b_res["kushya"]
    topology_model = wave_b_res["topology"]
    section_details_map = wave_b_res["section_details"]

    index_writes.append((kushya_index_path, kushya_model.model_dump(mode="json", exclude_none=True)))
    if not skip_concordance:
        index_writes.append((concordance_path, wave_a_res["concordance"].model_dump(mode="json", exclude_none=True)))
    index_writes.append((cross_year_path, cross_year_model.model_dump(mode="json", exclude_none=True)))
    if not skip_biurei:
        index_writes.append(
            (biurei_musagim_path, wave_a_res["biurei_musagim"].model_dump(mode="json", exclude_none=True))
        )
    if not skip_era:
        index_writes.append(
            (era_and_lineage_path, wave_a_res["era_and_lineage"].model_dump(mode="json", exclude_none=True))
        )
    from .print_parity_apparatus import (
        build_blueprint_matches_index,
        build_sugya_dossiers_and_composite_threads,
    )

    import copy as _copy_mod

    if isinstance(changed_shard_writes, Mapping):
        changed_map = cast(Mapping[PathLike, Mapping[str, Any]], changed_shard_writes)
        effective_shard_writes: list[tuple[Path, Mapping[str, Any]]] = [(Path(k), v) for k, v in changed_map.items()]
    else:
        effective_shard_writes = [(Path(p), obj) for p, obj in changed_shard_writes]

    queued_mids: set[str] = set()
    for q_path, q_doc in effective_shard_writes:
        queued_mids.add(q_path.stem)
        if isinstance(q_doc, Mapping) and q_doc.get("maamar_id"):
            queued_mids.add(str(q_doc["maamar_id"]))

    dossier_input_docs: dict[str, dict[str, object]] = {k: _copy_mod.deepcopy(dict(v)) for k, v in shard_docs.items()}
    on_disk_candidates: dict[str, tuple[Path, bytes]] = {}
    for mid_k, doc_k in dossier_input_docs.items():
        if mid_k in queued_mids:
            continue
        sec_k = str(doc_k.get("section_id") or "")
        if not sec_k:
            continue
        cand_p = d_dir / "maamarim" / sec_k / f"{mid_k}.json"
        if cand_p.is_file():
            on_disk_candidates[mid_k] = (cand_p, serialize_json_bytes(doc_k))

    sugya_dossiers_model = build_sugya_dossiers_and_composite_threads(
        dossier_input_docs,
        generated_at=now_iso,
    )
    blueprint_matches_model = build_blueprint_matches_index(
        dossier_input_docs,
        generated_at=now_iso,
    )

    refreshed_shard_writes: list[tuple[Path, Mapping[str, Any]]] = []
    for q_path, q_doc in effective_shard_writes:
        q_mid = str(q_doc.get("maamar_id") or q_path.stem) if isinstance(q_doc, Mapping) else q_path.stem
        refreshed_shard_writes.append((q_path, dossier_input_docs.get(q_mid, q_doc)))
    for mid_k, (cand_p, pre_bytes) in sorted(on_disk_candidates.items()):
        mut_doc = dossier_input_docs[mid_k]
        if serialize_json_bytes(mut_doc) != pre_bytes:
            refreshed_shard_writes.append((cand_p, mut_doc))

    index_writes.append((topology_path, topology_model.model_dump(mode="json", exclude_none=True)))
    index_writes.append((sugya_dossiers_path, sugya_dossiers_model.model_dump(mode="json", exclude_none=True)))
    index_writes.append((blueprint_matches_path, blueprint_matches_model.model_dump(mode="json", exclude_none=True)))
    for sec_id, detail_model in sorted(section_details_map.items()):
        index_writes.append(
            (graph_details_dir / f"{sec_id}.json", detail_model.model_dump(mode="json", exclude_none=True))
        )
    manifest_doc.setdefault("provenance", {})["source_licenses"] = wave_a_res["licenses"]
    vs = manifest_doc.setdefault("verification_summary", {})
    vs.pop("total_citations", None)
    vs["total_sections"] = len(
        {str(_d_vs.get("section_id") or "") for _d_vs in shard_docs.values() if _d_vs.get("section_id")}
    )
    vs["total_maamarim"] = len(shard_docs)
    vs["total_segments"] = sum(len(_d_vs.get("segments") or ()) for _d_vs in shard_docs.values())
    vs["citations_verified_deterministic"] = det_total
    vs["citations_verified_blind_agent"] = blind_total
    vs["citations_unconfirmed_marked"] = unconf_total
    par_t1 = sum(
        1
        for _d_vs in shard_docs.values()
        for _p_vs in (_d_vs.get("parallels") or ())
        if isinstance(_p_vs, Mapping) and _p_vs.get("tier") == "iyun"
    )
    par_t2 = sum(
        1
        for _d_vs in shard_docs.values()
        for _p_vs in (_d_vs.get("parallels") or ())
        if isinstance(_p_vs, Mapping) and _p_vs.get("tier") == "ayen_od"
    )
    vs["parallels_verified_blind_agent"] = par_t1 + par_t2
    vs["parallels_tier1_iyun"] = par_t1
    vs["parallels_tier2_ayen_od"] = par_t2
    if audits_doc is not None and isinstance(audits_doc.get("audits"), list):
        vs["parallels_rejected_by_verifier"] = sum(
            1
            for a_v in audits_doc["audits"]
            if isinstance(a_v, Mapping) and a_v.get("target_type") == "parallel" and a_v.get("verdict") == "rejected"
        )
    if eff_themes_doc is not None and isinstance(eff_themes_doc.get("themes"), list):
        vs["themes_verified_blind_agent"] = len(eff_themes_doc["themes"])
    if local_db_indexed_segments is not None:
        vs["local_db_indexed_segments"] = int(local_db_indexed_segments)

    checks: list[Callable[[], Any]] = list(pre_checks)
    if audits_doc is not None:
        by_aid = {a["audit_id"] for a in audits_doc.get("audits", []) if "audit_id" in a}

        def _check_audits_complete() -> None:
            missing = sorted(aid for aid in used_cit_aids if aid not in by_aid)
            gate(
                not missing,
                stage,
                "missing_citation_audits",
                f"Citation audit_ids missing from audits.json ({len(missing)}): {missing[:5]}",
                log_path=log_path,
                missing_count=len(missing),
            )

        checks.append(_check_audits_complete)

    result = commit_corpus_files(
        shard_writes=refreshed_shard_writes,
        index_writes=index_writes,
        manifest_write=(manifest_path, manifest_doc),
        pre_checks=checks,
        stage=stage,
        log_path=log_path,
    )
    committed_mids = {p.stem for p, _ in refreshed_shard_writes}
    for mid_sync in committed_mids:
        orig_doc = shard_docs.get(mid_sync)
        mut_doc_sync = dossier_input_docs.get(mid_sync)
        if isinstance(orig_doc, dict) and mut_doc_sync is not None:
            orig_doc.clear()
            orig_doc.update(mut_doc_sync)
    legacy_monolith = d_dir / "audits" / LEGACY_MONOLITHIC_FILENAME
    legacy_monolith.unlink(missing_ok=True)
    if sources_shards_dir.is_dir():
        for stale_src in sorted(sources_shards_dir.glob("*.json")):
            if stale_src.stem not in category_source_shards:
                stale_src.unlink(missing_ok=True)
    if graph_details_dir.is_dir():
        for stale_det in sorted(graph_details_dir.glob("*.json")):
            if stale_det.stem not in section_details_map:
                stale_det.unlink(missing_ok=True)
    # Refresh auto-mined Corpus Quote Memory, Collective Motif Registry, and index fingerprints post-commit
    post_local_tasks: dict[str, Callable[[], Any]] = {}
    if allow_local_db_writes and sqlite_p.exists():
        from .corpus_quote_memory import build_corpus_quote_memory

        def _refresh_quote_memory() -> None:
            with open_sqlite(sqlite_p, readonly=True) as qm_con:
                build_corpus_quote_memory(
                    shard_docs=dict(shard_docs),
                    sqlite_cur=qm_con.cursor(),
                    learning_path=workspace_local_db / "pipeline_learning.json",
                    out_path=workspace_local_db / "corpus_quote_memory.json",
                    write=True,
                )

        post_local_tasks["quote_memory"] = _refresh_quote_memory
    if allow_local_db_writes and has_motif_cits:
        from .collective_motifs import build_collective_motif_registry

        post_local_tasks["motif_registry"] = lambda: build_collective_motif_registry(
            shard_docs=dict(shard_docs),
            existing_registry_path=workspace_local_db / "collective_motif_registry.json",
            out_path=workspace_local_db / "collective_motif_registry.json",
            write=True,
        )
    if post_local_tasks:
        run_named_tasks(post_local_tasks, cap=2)
    if allow_local_db_writes:
        merged_fps = dict(prev_fps)
        merged_fps.update(cur_fps)
        atomic_write_json(fp_path, merged_fps, indent=2)
    result.update(
        {
            "counts": {
                "deterministic": det_total,
                "blind_agent": blind_total,
                "unconfirmed_marked": unconf_total,
            },
            "sources_doc": sources_doc,
            "unresolved_doc": unresolved_doc,
            "graph_doc": graph_doc,
            "manifest_doc": manifest_doc,
        }
    )
    return result
