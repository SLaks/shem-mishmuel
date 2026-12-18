"""In-memory pre-validated, ordered atomic corpus committer (`shards -> indexes -> manifest`).

Eliminates torn corpus states when a gate or serialization error occurs mid-merge:
  1. Executes all `pre_checks` in memory before touching disk.
  2. Verifies every shard, index, and manifest JSON payload serializes cleanly in memory.
  3. Writes shards first, global indexes second, and `manifest.json` strictly last via
     `smlib.io.atomic_write_json`.
"""

from __future__ import annotations

import inspect
import os
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from .audits_store import LEGACY_MONOLITHIC_FILENAME, build_sharded_audit_writes
from .blind import GateError, gate
from .catalog import CORPUS_META, ROLE_HE_MAP, SECTION_META_BY_ID, compute_sort_key
from .hebrew_text import trim_word_boundary
from .io import atomic_write_json, fast_loads, serialize_json_bytes, open_sqlite

from smlib.logging_utils import get_logger

_LOG = get_logger("smlib.corpus_commit")

__all__ = [
    "PathLike",
    "WriteSpec",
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
        loc_dict = reverse_sources[bk_key]
        if s_ref not in loc_dict:
            loc_obj: dict[str, Any] = {
                "sefaria_ref": s_ref,
                "sefaria_url": s_url,
                "display_ref_he": disp_he,
                "sort_key": compute_sort_key(s_ref),
                "canonical_snippet_he": trim_word_boundary(snippet_he, 180),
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
        loc_dict[s_ref]["appearances"].append(appearance)

    for mid, doc in sorted(shard_docs.items()):
        sec_id = doc["section_id"]
        sec_meta = SECTION_META_BY_ID.get(sec_id, {"title_he": sec_id})
        sec_title_he = str(sec_meta["title_he"])
        yr_he = doc["year"]["hebrew"]
        hdr_he = doc["title"]["header_he"]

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
            appearance_obj: dict[str, Any] = {
                "maamar_id": mid,
                "seg_index": cit["seg_index"],
                "reference_kind": "citation",
                "ref_id": cit["citation_id"],
                "role_in_maamar": cit["usage_role"],
                "role_label_he": ROLE_HE_MAP.get(cit["usage_role"], "מקור"),
                "year_he": yr_he,
                "section_title_he": sec_title_he,
                "maamar_header_he": hdr_he,
            }
            if cit.get("angle_id"):
                appearance_obj["angle_id"] = str(cit["angle_id"])
            if cit.get("angle_label_he"):
                appearance_obj["angle_label_he"] = str(cit["angle_label_he"])
            _add_locus(
                bk_key,
                s_ref,
                cit["sefaria_url"],
                cit_disp,
                cit["canonical_excerpt_he"],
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
                resolve_he_ref_fn(s_ref, par.get("display_ref_he", "")),
                par["target_excerpt_he"],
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
        bks_sorted = sorted(
            [
                (bk_slug, bk_he, bk_ord, sorted(loci.values(), key=lambda loc: loc["sort_key"]))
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
        for vol in toc_doc.get("volumes", []):
            for sec in vol.get("sections", []):
                for yr in sec.get("years", []):
                    for m_entry in yr.get("maamarim", []):
                        mid = m_entry["maamar_id"]
                        if mid in cit_count_by_mid:
                            m_entry.setdefault("stats", {})["citation_count"] = cit_count_by_mid[mid]
        index_writes.append((toc_path, toc_doc))

    _LOG.info("[commit:%s] Building sources/unresolved/audits across %d shard(s)...", stage, len(shard_docs))
    build_sources = sources_builder or rebuild_sources_index
    sources_doc = build_sources(shard_docs)
    index_writes.append((sources_path, sources_doc))

    if topics_doc is not None:
        index_writes.append((topics_path, topics_doc))
    if themes_doc is not None:
        index_writes.append((themes_path, themes_doc))
    if isinstance(extra_index_writes, Mapping):
        extra_map = cast(Mapping[PathLike, Any], extra_index_writes)
        index_writes.extend((Path(k), v) for k, v in extra_map.items())
    else:
        index_writes.extend((Path(p), obj) for p, obj in extra_index_writes)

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
    unresolved_doc = unresolved_builder(shard_docs, **unres_kwargs)
    if "write" in sig_params:
        index_writes.append((unresolved_path, unresolved_doc))

    if audits_doc is not None:
        audit_writes = build_sharded_audit_writes(
            list(audits_doc.get("audits") or []),
            schema_version=str(audits_doc.get("schema_version") or "1.0.0"),
            audits_dir=d_dir / "audits",
            root=d_dir.parent,
            known_sections=set(SECTION_META_BY_ID.keys()),
        )
        index_writes.extend(audit_writes.items())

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
    manifest_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
    eps = manifest_doc.setdefault("entrypoints", {})
    eps["unresolved_sources"] = "data/unresolved_sources.json"
    if topics_doc is not None or topics_path.exists():
        eps["topic_index"] = "data/indexes/topics.json"
    if themes_doc is not None or themes_path.exists():
        eps["themes"] = "data/themes.json"
    if audits_doc is not None:
        eps["audits"] = "data/audits/index.json"
        eps["audits_shard_pattern"] = "data/audits/{section_id}.json"
        eps["audits_global"] = "data/audits/global.json"

    graph_doc: dict[str, Any] | None = None
    if build_graph_fn is not None:
        g_params = inspect.signature(build_graph_fn).parameters
        g_kwargs: dict[str, Any] = {}
        if "db_path" in g_params:
            g_kwargs["db_path"] = sqlite_p
        if "out_path" in g_params:
            g_kwargs["out_path"] = None
        graph_doc = build_graph_fn(shard_docs, **g_kwargs)
        if graph_doc is not None and "out_path" in g_params:
            index_writes.append((graph_path, graph_doc))
        if graph_doc is not None or graph_path.exists():
            eps["beit_midrash_graph"] = "data/indexes/graph.json"
    elif graph_path.exists():
        eps["beit_midrash_graph"] = "data/indexes/graph.json"

    collective_motifs_path = d_dir / "indexes" / "collective_motifs.json"
    has_motif_cits = any(bool(c.get("motif_id")) for doc in shard_docs.values() for c in (doc.get("citations") or []))
    if has_motif_cits or collective_motifs_path.exists():
        from .adaptive_learning import AdaptiveLearningStore
        from .collective_motifs import build_collective_motifs_index

        lrn_store = AdaptiveLearningStore.load(workspace_local_db / "pipeline_learning.json")
        collective_motifs_doc = build_collective_motifs_index(
            shard_docs,
            store=lrn_store,
            sqlite_path=sqlite_p if sqlite_p.exists() else None,
            registry_path=workspace_local_db / "collective_motif_registry.json",
            out_path=collective_motifs_path,
            write=False,
        )
        index_writes.append((collective_motifs_path, collective_motifs_doc))
        eps["collective_motifs"] = "data/indexes/collective_motifs.json"
    manifest_doc.setdefault("provenance", {})["source_licenses"] = licenses_fn(shard_docs)
    vs = manifest_doc.setdefault("verification_summary", {})
    vs.pop("total_citations", None)
    vs["citations_verified_deterministic"] = det_total
    vs["citations_verified_blind_agent"] = blind_total
    vs["citations_unconfirmed_marked"] = unconf_total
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
        shard_writes=changed_shard_writes,
        index_writes=index_writes,
        manifest_write=(manifest_path, manifest_doc),
        pre_checks=checks,
        stage=stage,
        log_path=log_path,
    )
    legacy_monolith = d_dir / "audits" / LEGACY_MONOLITHIC_FILENAME
    legacy_monolith.unlink(missing_ok=True)
    # Refresh auto-mined Corpus Quote Memory & Collective Motif Registry whenever committing
    if allow_local_db_writes and sqlite_p.exists():
        from .corpus_quote_memory import build_corpus_quote_memory

        with open_sqlite(sqlite_p, readonly=True) as qm_con:
            build_corpus_quote_memory(
                shard_docs=dict(shard_docs),
                sqlite_cur=qm_con.cursor(),
                learning_path=workspace_local_db / "pipeline_learning.json",
                out_path=workspace_local_db / "corpus_quote_memory.json",
                write=True,
            )
    if allow_local_db_writes and has_motif_cits:
        from .collective_motifs import build_collective_motif_registry

        build_collective_motif_registry(
            shard_docs=dict(shard_docs),
            existing_registry_path=workspace_local_db / "collective_motif_registry.json",
            out_path=workspace_local_db / "collective_motif_registry.json",
            write=True,
        )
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
