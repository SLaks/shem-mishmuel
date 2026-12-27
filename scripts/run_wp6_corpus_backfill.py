#!/usr/bin/env python3
"""Deterministic Corpus-Wide Enrichment & Re-Import Backfill Utility (`scripts/run_wp6_corpus_backfill.py`).

Classified in `smlib.pipeline_manifest.MANUAL_UTILITIES`.
Executes the full deterministic WP1–WP6 enrichment across all assembled corpus shards:
  1. Disk-guarded witness SQLite seed (`bootstrap_local_witness_sqlite.seed_sqlite_from_tracked_witnesses`).
  2. Clean-break split-ledger migration (`migrate_learning_ledger.migrate_split_ledger`)
     into read-only `data/gold_overrides.json`, `local_db/learning_quarantine.json`, and
     compacted empirical `local_db/pipeline_learning.json` with pre/post span parity verification.
  3. Empirical corpus learners (`ocr_confusion_loglikelihoods`, `homograph_collocations`,
     `contextual_rt_expansions`, `boundary_pmi_delimiters`, `calibrated_scorer_weights`,
     `crf_boundary_cues`, `halachic_operators`, `dialectical_dyad_counts`) persisted via
     `AdaptiveLearningStore.locked_update`.
  4. Per-shard status-lattice downgrade enforcement + Two-Tier `Makor`/`Remez` classification +
     affine-gap Smith-Waterman inline authorial gloss slicing (`shard_finalizer` + editorial/highlight
     re-sync) and Teacher-Student Structural CRF Three-Span `blueprint_moves`
     (`structural_crf.annotate_shard_blueprint_moves`) + collapsed-role distribution watchdog.
  5. Cross-section Holiday Generalization, Contrastive-Twin Veto (`contrasts_with`), and
     Deterministic 3-Tier Semantic Slugger (`theme_generalizer.generalize_and_reslug_themes_corpus`,
     `schema_version = "1.1.0"`, zero `auto-theme-*` slugs remaining).
  6. Atomic `rebuild_and_commit_corpus_indexes` rebuilding all global/sharded indexes,
     `graph.json` (`parashah_pmi_surprise` + `longitudinal_chains`), `graph_topology.json`
     (33 edge kinds + Serrano multiscale disparity backbone), `corpus_quote_memory.json`
     (consonantal skeleton skip-grams), `manifest.json`, and downward-ratcheted
     `local_db/status_lattice_baseline.json`.
"""

from __future__ import annotations

import argparse
from collections import Counter
import copy
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bootstrap_local_witness_sqlite as blws
import citation_highlighter as ch
import migrate_learning_ledger as mll
import shard_finalizer as sf
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.audits_store import load_audits_doc
from smlib.blind import gate
from smlib.citation_scorer import DIMENSIONS, check_status_lattice
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_text import strip_diacritics, strip_edge_punct
from smlib.hybrid_witness import (
    calibrate_monotonic_l2_scorer_weights,
    learn_contextual_homograph_vocalization_priors,
    learn_witness_aligned_rt_expansions,
    learn_witness_ocr_confusions,
    mine_boundary_pmi_delimiters,
)
from smlib.io import atomic_write_json, ensure_utf8_stdio, fast_loads
from smlib.paths import DATA_DIR, LOCAL_DB_DIR, MAAMARIM_DIR, PIPELINE_LEARNING_PATH, SEFARIA_SQLITE_PATH
from smlib.print_parity_apparatus import (
    bind_apparatus_to_blueprint_moves,
    build_merged_curated_musagim_payload,
    build_sugya_dossiers_and_composite_threads,
    discover_curated_multigranularity_parallels,
    enrich_shard_print_parity,
    record_print_parity_pattern_feedback,
)
from smlib.structural_crf import (
    annotate_shard_blueprint_moves,
    check_structural_crf_distribution_health,
    mine_crf_boundary_pmi_openers,
)
from smlib.theme_generalizer import (
    AUTO_THEME_SLUG_RE,
    detect_dialectical_dyads,
    detect_sochatchov_halachic_operators,
    generalize_and_reslug_themes_corpus,
)

_MOED_SECTIONS: frozenset[str] = frozenset(
    {
        "chanukah",
        "purim",
        "pesach",
        "shavuot",
        "rosh-hashanah",
        "erev-rosh-hashanah",
        "shabbat-shuvah",
        "yom-kippur",
        "sukkot",
        "shabbat-chol-hamoed-sukkot",
        "hoshana-rabbah",
        "shemini-atzeret",
    }
)


def _ratchet_status_lattice_baseline(
    *,
    baseline_path: Path,
    shard_docs: dict[str, dict[str, Any]],
    audits_by_id: dict[str, dict[str, Any]],
) -> int | None:
    """Monotonically ratchet `status_lattice_baseline.json` downward when legacy warnings decrease."""
    if not baseline_path.is_file():
        return None
    lat_doc = fast_loads(baseline_path.read_bytes())
    if not isinstance(lat_doc, dict) or not isinstance(lat_doc.get("entries"), dict):
        return None
    prev_entries: dict[str, set[str]] = {
        str(k): {str(x) for x in v} for k, v in lat_doc["entries"].items() if isinstance(v, list)
    }
    prev_max = int(lat_doc.get("max_total_warnings", sum(len(v) for v in prev_entries.values())))
    remaining_entries: dict[str, list[str]] = {}
    remaining_total = 0
    for mid, doc in sorted(shard_docs.items()):
        for cit in doc.get("citations") or []:
            if not isinstance(cit, dict):
                continue
            cid = str(cit.get("citation_id") or "")
            issues = check_status_lattice(cit, audits_by_id)
            if issues:
                key = f"{mid}::{cid}"
                allowed = prev_entries.get(key)
                if allowed is None or not set(issues).issubset(allowed):
                    # Never silently widen the baseline with unapproved warnings
                    return None
                remaining_entries[key] = sorted(issues)
                remaining_total += len(issues)
    if remaining_total < prev_max or len(remaining_entries) < len(prev_entries):
        updated_doc: dict[str, Any] = {
            "schema_version": str(lat_doc.get("schema_version") or "1.0.0"),
            "description": str(
                lat_doc.get("description")
                or (
                    "Frozen status-lattice warning ratchet baseline. Zero net-new citation status-lattice "
                    "warnings may be introduced; existing warnings may only decrease as legacy citations are tightened."
                )
            ),
            "max_total_warnings": remaining_total,
            "entries": remaining_entries,
        }
        atomic_write_json(baseline_path, updated_doc)
    return remaining_total


def run_wp6_backfill(
    *,
    data_dir: Path | None = None,
    local_db_dir: Path | None = None,
    reseed_sqlite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute deterministic WP1-WP6 backfill across all shards (`dry_run=True` performs zero disk writes)."""
    d_dir = DATA_DIR if data_dir is None else Path(data_dir)
    ldb_dir = LOCAL_DB_DIR if local_db_dir is None else Path(local_db_dir)
    shards_dir = d_dir / "maamarim" if data_dir is not None else MAAMARIM_DIR
    sqlite_path = ldb_dir / "sefaria.sqlite" if local_db_dir is not None else SEFARIA_SQLITE_PATH
    learning_path = ldb_dir / "pipeline_learning.json" if local_db_dir is not None else PIPELINE_LEARNING_PATH
    gold_path = d_dir / "gold_overrides.json"
    quarantine_path = ldb_dir / "learning_quarantine.json"

    # 1. Disk preflight & witness SQLite seed
    sqlite_rep: dict[str, Any] = {}
    if dry_run or reseed_sqlite or not sqlite_path.is_file():
        sqlite_rep = blws.seed_sqlite_from_tracked_witnesses(
            sqlite_path=sqlite_path,
            shards_dir=shards_dir,
            dry_run=dry_run,
        )
    else:
        blws.check_emergency_circuit_breaker(ldb_dir if ldb_dir.exists() else ROOT)
        with blws.open_sqlite(sqlite_path, readonly=True) as _scon:
            _seg_row = _scon.execute("SELECT COUNT(*) FROM segments").fetchone()
            sqlite_rep = {"seeded_segments": int(_seg_row[0]) if _seg_row else 0}

    # 2. Split-ledger migration & pre/post span parity verification
    parity_rep = mll.migrate_split_ledger(
        learning_path=learning_path,
        gold_path=gold_path,
        quarantine_path=quarantine_path,
        shards_dir=shards_dir,
        dry_run=dry_run,
    )
    gate(
        parity_rep.citation_span_drifts == 0 and parity_rep.rt_span_drifts == 0,
        "wp6_backfill",
        "split_ledger_parity_drift",
        f"Split-ledger migration reported drifts: cit={parity_rep.citation_span_drifts}, rt={parity_rep.rt_span_drifts}",
    )

    # Load all shards and verification audits into memory
    audits_doc: dict[str, Any] = load_audits_doc(d_dir / "audits")
    if dry_run:
        audits_doc = copy.deepcopy(audits_doc)
    audits_by_id: dict[str, dict[str, Any]] = {
        str(a["audit_id"]): a for a in (audits_doc.get("audits") or []) if isinstance(a, dict) and a.get("audit_id")
    }

    shard_paths_by_id: dict[str, Path] = {}
    shard_docs: dict[str, dict[str, Any]] = {}
    for sp in sorted(shards_dir.rglob("*.json")):
        loaded = fast_loads(sp.read_bytes())
        if isinstance(loaded, dict):
            mid = str(loaded.get("maamar_id") or sp.stem)
            shard_paths_by_id[mid] = sp
            shard_docs[mid] = copy.deepcopy(loaded) if dry_run else loaded

    # Enforce status-lattice downgrades upfront so calibrated learners see post-lattice statuses
    status_lattice_downgraded_shards = 0
    for _mid, doc in sorted(shard_docs.items()):
        if sf.enforce_severe_escalate_downgrades(doc, audits_by_id=audits_by_id):
            status_lattice_downgraded_shards += 1
            sync_shard_editorial(doc, create_if_missing=False)
            ch.annotate_shard_citations(doc)

    # 3. Extract aligned corpus inputs for all empirical text, CRF, operator, dyad & scorer learners
    typo_pairs: list[tuple[str, str, str]] = []
    corpus_word_freq: Counter[str] = Counter()
    vocalized_quotes: list[tuple[str, str]] = []
    anchor_witness_pairs: list[tuple[str, str, str]] = []
    segments_and_spans: list[tuple[str, str, list[tuple[int, int]]]] = []
    calibrated_samples: list[tuple[list[float], int]] = []
    cal_source_mids: list[str] = []

    for mid, doc in sorted(shard_docs.items()):
        segs_raw_by_idx: dict[int, str] = {}
        spans_by_seg: dict[int, list[tuple[int, int]]] = {}
        for seg in doc.get("segments") or []:
            if not isinstance(seg, dict):
                continue
            sidx = int(seg.get("seg_index") or 1)
            s_raw = str(seg.get("source_raw") or "")
            segs_raw_by_idx[sidx] = s_raw
            for w in strip_diacritics(s_raw).split():
                cw = strip_edge_punct(w)
                if len(cw) >= 2:
                    corpus_word_freq[cw] += 1
            s_nk = str(seg.get("source_nikud") or "")
            if s_nk:
                vocalized_quotes.append((mid, s_nk))
            for tp in seg.get("typos") or []:
                if isinstance(tp, dict):
                    orig_h = str(tp.get("original_he") or "").strip()
                    sugg_h = str(tp.get("suggested_he") or "").strip()
                    if orig_h and sugg_h:
                        typo_pairs.append((mid, orig_h, sugg_h))

        for cit in doc.get("citations") or []:
            if not isinstance(cit, dict):
                continue
            sidx_c = int(cit.get("seg_index") or 1)
            anc = cit.get("source_anchor") if isinstance(cit.get("source_anchor"), dict) else {}
            cs = int(anc.get("char_start") or 0)
            ce = int(anc.get("char_end") or 0)
            exact_txt = str(anc.get("exact_text") or "")
            ex_he = str(cit.get("canonical_excerpt_he") or "")
            if 0 <= cs < ce:
                spans_by_seg.setdefault(sidx_c, []).append((cs, ce))
            if exact_txt and ex_he and '"' in exact_txt:
                anchor_witness_pairs.append((mid, exact_txt, ex_he))
            ver = cit.get("verification") if isinstance(cit.get("verification"), dict) else {}
            acc = ver.get("accuracy_scores") if isinstance(ver.get("accuracy_scores"), dict) else None
            dims = acc.get("dimensions") if (acc is not None and isinstance(acc.get("dimensions"), dict)) else None
            if isinstance(dims, dict):
                vec = [float(dims.get(k, 0.5) or 0.5) for k in DIMENSIONS]
                st = str(ver.get("status") or "")
                label = 1 if st in ("verified_exact", "verified_girsa_variant", "verified_paraphrase") else 0
                calibrated_samples.append((vec, label))
                if len(cal_source_mids) < 6 and mid not in cal_source_mids:
                    cal_source_mids.append(mid)

        for sidx_k, s_raw_k in sorted(segs_raw_by_idx.items()):
            seg_sp = spans_by_seg.get(sidx_k, [])
            if seg_sp:
                segments_and_spans.append((mid, s_raw_k, seg_sp))

    # First-pass Structural CRF extraction so `mine_crf_boundary_pmi_openers` mines closed-loop openers
    crf_move_clauses: list[tuple[str, str, str]] = []
    for mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "")
        annotate_shard_blueprint_moves(doc, is_moed=(sec_id in _MOED_SECTIONS))
        for seg in doc.get("segments") or []:
            if not isinstance(seg, dict):
                continue
            words = str(seg.get("source_raw") or "").split()
            for mv in seg.get("blueprint_moves") or []:
                if not isinstance(mv, dict):
                    continue
                ext_sp = mv.get("extent_span") if isinstance(mv.get("extent_span"), dict) else {}
                wr = ext_sp.get("word_range")
                if isinstance(wr, (list, tuple)) and len(wr) == 2:
                    w0, w1 = int(wr[0]), int(wr[1])
                    if 0 <= w0 <= w1 < len(words):
                        clause_txt = " ".join(words[w0 : min(len(words), w0 + 6)])
                        crf_move_clauses.append((mid, str(mv.get("stage") or ""), clause_txt))

    def _populate_empirical_learners(store: AdaptiveLearningStore) -> dict[str, int]:
        n_ocr = len(
            learn_witness_ocr_confusions(
                typo_pairs,
                store,
                corpus_word_freq=corpus_word_freq,
                run_id="wp6_backfill",
            )
        )
        n_homo = len(
            learn_contextual_homograph_vocalization_priors(
                vocalized_quotes,
                store,
                only_polysemous=True,
                min_support=4,
                max_promoted=600,
                run_id="wp6_backfill",
            )
        )
        n_rt = len(
            learn_witness_aligned_rt_expansions(
                anchor_witness_pairs,
                store,
                run_id="wp6_backfill",
            )
        )
        delim_res = mine_boundary_pmi_delimiters(
            segments_and_spans,
            store,
            run_id="wp6_backfill",
        )
        n_crf_cues = sum(
            len(v) for v in mine_crf_boundary_pmi_openers(crf_move_clauses, store, run_id="wp6_backfill").values()
        )
        cal_weights = calibrate_monotonic_l2_scorer_weights(calibrated_samples)
        cal_payload: dict[str, float] = {dim: float(wt) for dim, wt in zip(DIMENSIONS, cal_weights, strict=True)}
        for src_mid in cal_source_mids[:4]:
            store.record_empirical_learner_observation(
                "calibrated_scorer_weights",
                "active_simplex_v1",
                source_id=src_mid,
                run_id="wp6_backfill",
                payload=cal_payload,
            )
        op_hits = 0
        dyad_hits = 0
        for mid_k, sdoc in sorted(shard_docs.items()):
            raw_joined = " ".join(
                str(s.get("source_raw") or "") for s in (sdoc.get("segments") or []) if isinstance(s, dict)
            )
            op_hits += len(
                detect_sochatchov_halachic_operators(
                    raw_joined,
                    maamar_id=mid_k,
                    learning_store=store,
                    run_id="wp6_backfill",
                )
            )
            dyad_hits += len(
                detect_dialectical_dyads(
                    raw_joined,
                    maamar_id=mid_k,
                    learning_store=store,
                    run_id="wp6_backfill",
                )
            )
        pp_fb = record_print_parity_pattern_feedback(store, shard_docs, run_id="wp6_backfill")
        return {
            "print_parity_pattern_feedback": pp_fb,
            "ocr_confusions": n_ocr,
            "homograph_priors": n_homo,
            "witness_rt_expansions": n_rt,
            "intro_delimiters": len(delim_res.get("introducers", {})),
            "closing_delimiters": len(delim_res.get("closing_delimiters", {})),
            "crf_boundary_cues": n_crf_cues,
            "calibrated_dims": len(cal_weights),
            "operator_observations": op_hits,
            "dyad_observations": dyad_hits,
        }

    if dry_run:
        mem_store = AdaptiveLearningStore.load(learning_path)
        learner_counts = _populate_empirical_learners(mem_store)
    else:
        learner_counts = {}

        def _apply_learners(locked_store: AdaptiveLearningStore) -> None:
            nonlocal learner_counts
            learner_counts = _populate_empirical_learners(locked_store)

        AdaptiveLearningStore.locked_update(learning_path, _apply_learners)

    # 4. Print-Parity Apparatus, Multi-Granularity Curated Parallels, Two-Tier Makor/Remez & Structural CRF
    bm_curated_path = ldb_dir / "biurei_musagim_curated.json"
    bm_raw_doc = (
        fast_loads(bm_curated_path.read_bytes())
        if bm_curated_path.is_file()
        else {"schema_version": "1.0.0", "musagim": []}
    )
    merged_bm_doc = build_merged_curated_musagim_payload(
        bm_raw_doc if isinstance(bm_raw_doc, dict) else {"musagim": []}
    )
    if not dry_run and bm_curated_path.parent.is_dir():
        atomic_write_json(bm_curated_path, merged_bm_doc)
    raw_musagim_field = merged_bm_doc.get("musagim")
    musagim_entries_list: list[dict[str, object]] = (
        list(raw_musagim_field) if isinstance(raw_musagim_field, list) else []
    )

    needed_next_verse_refs: list[str] = []
    _seen_next_refs: set[str] = set()
    for _doc_v in shard_docs.values():
        for _cit_v in _doc_v.get("citations") or []:
            if not isinstance(_cit_v, dict) or _cit_v.get("category") != "tanach":
                continue
            _sref_raw = str(_cit_v.get("sefaria_ref") or "").strip()
            if ":" not in _sref_raw or "-" in _sref_raw.rsplit(":", 1)[-1]:
                continue
            _prefix_v, _v_str = _sref_raw.rsplit(":", 1)
            if _v_str.isdigit():
                _cand_next = f"{_prefix_v}:{int(_v_str) + 1}"
                if _cand_next not in _seen_next_refs:
                    _seen_next_refs.add(_cand_next)
                    needed_next_verse_refs.append(_cand_next)

    adjacent_verse_lookup: dict[str, str] = {}
    if sqlite_path.is_file() and needed_next_verse_refs:
        with blws.open_sqlite(sqlite_path, readonly=True) as _vcon:
            for _chunk_i in range(0, len(needed_next_verse_refs), 400):
                _chunk_refs = needed_next_verse_refs[_chunk_i : _chunk_i + 400]
                _ph = ",".join("?" for _ in _chunk_refs)
                for sref_v, txt_v in _vcon.execute(
                    f"SELECT sefaria_ref, he_text FROM segments WHERE sefaria_ref IN ({_ph})",
                    _chunk_refs,
                ).fetchall():
                    if sref_v and txt_v:
                        adjacent_verse_lookup[str(sref_v)] = str(txt_v)

    audits_list_mut: list[dict[str, object]] = list(audits_doc.get("audits") or [])
    existing_audit_ids_set: set[str] = set(audits_by_id.keys())
    curated_parallels_added = discover_curated_multigranularity_parallels(
        shard_docs,
        audits_list_mut,
        existing_audit_ids_set,
    )
    print_parity_totals: Counter[str] = Counter()
    for _mid_pp, doc_pp in sorted(shard_docs.items()):
        sec_id_pp = str(doc_pp.get("section_id") or "")
        annotate_shard_blueprint_moves(doc_pp, is_moed=(sec_id_pp in _MOED_SECTIONS))
        pp_stats = enrich_shard_print_parity(
            doc_pp,
            adjacent_verse_lookup=adjacent_verse_lookup,
            musagim_entries=musagim_entries_list,
            audits_list=audits_list_mut,
            existing_audit_ids=existing_audit_ids_set,
        )
        print_parity_totals.update(pp_stats)

    audits_doc["audits"] = audits_list_mut
    for _anew in audits_list_mut:
        if isinstance(_anew, dict) and _anew.get("audit_id"):
            audits_by_id[str(_anew["audit_id"])] = _anew

    makor_count = 0
    remez_count = 0
    split_gloss_citations = 0
    blueprint_moves_total = 0

    for _mid, doc in sorted(shard_docs.items()):
        from smlib.editorial_sync import verify_segment_editorial_parity

        _tier_changed, anchors_split = sf.assign_two_tier_makor_remez(doc)
        if anchors_split:
            split_gloss_citations += 1
        c_by_si: dict[int, list[dict[str, Any]]] = {}
        for _c_ed in doc.get("citations") or []:
            if isinstance(_c_ed, dict):
                c_by_si.setdefault(int(_c_ed.get("seg_index") or 0), []).append(_c_ed)
        sr_by_si: dict[int, list[dict[str, Any]]] = {}
        for _sr_ed in doc.get("self_refs") or []:
            if isinstance(_sr_ed, dict):
                sr_by_si.setdefault(int(_sr_ed.get("seg_index") or 0), []).append(_sr_ed)
        has_ed_drift = any(
            bool(
                verify_segment_editorial_parity(
                    _s_ed,
                    c_by_si.get(int(_s_ed.get("seg_index") or 0), []),
                    sr_by_si.get(int(_s_ed.get("seg_index") or 0), []),
                )
            )
            for _s_ed in (doc.get("segments") or [])
            if isinstance(_s_ed, dict)
        )
        if anchors_split or has_ed_drift:
            sync_shard_editorial(doc, create_if_missing=False)
            ch.annotate_shard_citations(doc)
        for cit in doc.get("citations") or []:
            if isinstance(cit, dict):
                if cit.get("apparatus_tier") == "remez":
                    remez_count += 1
                else:
                    makor_count += 1

        if anchors_split or has_ed_drift:
            sec_id = str(doc.get("section_id") or "")
            annotate_shard_blueprint_moves(doc, is_moed=(sec_id in _MOED_SECTIONS))
        bind_apparatus_to_blueprint_moves(doc)
        for seg in doc.get("segments") or []:
            if isinstance(seg, dict):
                blueprint_moves_total += len(seg.get("blueprint_moves") or [])

    sugya_dossiers_preview = build_sugya_dossiers_and_composite_threads(shard_docs)
    crf_warnings = check_structural_crf_distribution_health(shard_docs)
    gate(
        len(crf_warnings) == 0,
        "wp6_backfill",
        "crf_role_collapse",
        f"Structural CRF distribution watchdog reported warnings: {crf_warnings}",
    )

    # 5. Holiday Generalization, Contrastive-Twin Veto & 3-Tier Semantic Slugger
    themes_path = d_dir / "themes.json"
    toc_path = d_dir / "toc.json"
    themes_doc: dict[str, Any] = fast_loads(themes_path.read_bytes())
    toc_doc: dict[str, Any] = fast_loads(toc_path.read_bytes())
    if dry_run:
        themes_doc = copy.deepcopy(themes_doc)
        toc_doc = copy.deepcopy(toc_doc)

    slug_map = generalize_and_reslug_themes_corpus(
        themes_doc,
        shard_docs,
        toc_doc=toc_doc,
        global_audits_doc=audits_doc,
    )
    themes_doc["schema_version"] = "1.1.0"
    remaining_auto = [
        str(th.get("theme_id") or "")
        for th in (themes_doc.get("themes") or [])
        if isinstance(th, dict) and AUTO_THEME_SLUG_RE.match(str(th.get("theme_id") or ""))
    ]
    gate(
        len(remaining_auto) == 0,
        "wp6_backfill",
        "residual_auto_theme_slugs",
        f"Residual auto-theme-* slugs remained after 3-Tier Semantic Slugger: {remaining_auto}",
    )

    generalized_count = sum(
        1 for th in (themes_doc.get("themes") or []) if isinstance(th, dict) and th.get("scope_generalized")
    )
    contrastive_count = sum(
        1 for th in (themes_doc.get("themes") or []) if isinstance(th, dict) and bool(th.get("contrasts_with"))
    )

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "shards_processed": len(shard_docs),
        "status_lattice_downgraded_shards": status_lattice_downgraded_shards,
        "makor_citations": makor_count,
        "remez_citations": remez_count,
        "split_inline_gloss_citations": split_gloss_citations,
        "blueprint_moves_total": blueprint_moves_total,
        "curated_parallels_added": curated_parallels_added,
        "print_parity_stats": dict(print_parity_totals),
        "sugya_dossiers_count": sugya_dossiers_preview.stats.dossier_count,
        "renamed_theme_slugs": slug_map,
        "generalized_themes_count": generalized_count,
        "contrastive_themes_count": contrastive_count,
        "learner_counts": learner_counts,
        "split_ledger_parity": parity_rep.model_dump(mode="json"),
        "sqlite_bootstrap": sqlite_rep,
    }

    if dry_run:
        return summary

    # 6. Atomic commit across all 331 shards, themes, toc, audits, graph, topology & manifest
    changed_shards: list[tuple[Path, dict[str, Any]]] = [
        (shard_paths_by_id[mid], doc) for mid, doc in sorted(shard_docs.items())
    ]
    seeded_segs_raw = sqlite_rep.get("seeded_segments")
    local_db_cnt = int(seeded_segs_raw) if isinstance(seeded_segs_raw, int) and seeded_segs_raw > 0 else None
    manifest_p = d_dir / "manifest.json"
    if local_db_cnt is not None and manifest_p.is_file():
        prev_man = fast_loads(manifest_p.read_bytes())
        prev_idx_cnt = int(((prev_man.get("verification_summary") or {}).get("local_db_indexed_segments")) or 0)
        if prev_idx_cnt > local_db_cnt:
            local_db_cnt = prev_idx_cnt
    commit_res = rebuild_and_commit_corpus_indexes(
        data_dir=d_dir,
        shard_docs=shard_docs,
        audits_doc=audits_doc,
        sqlite_path=sqlite_path,
        changed_shard_writes=changed_shards,
        prebuilt_toc_doc=toc_doc,
        themes_doc=themes_doc,
        local_db_indexed_segments=local_db_cnt,
        local_db_dir=ldb_dir,
        stage="wp6_corpus_backfill",
    )
    ratcheted_lat = _ratchet_status_lattice_baseline(
        baseline_path=ldb_dir / "status_lattice_baseline.json",
        shard_docs=shard_docs,
        audits_by_id=audits_by_id,
    )
    if ratcheted_lat is not None:
        summary["status_lattice_warnings_remaining"] = ratcheted_lat
    blws.check_emergency_circuit_breaker(ldb_dir if ldb_dir.exists() else ROOT)
    summary["shards_committed"] = len(commit_res["shards_written"])
    summary["indexes_committed"] = len(commit_res["indexes_written"])
    return summary


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Execute deterministic WP1-WP6 corpus-wide backfill & index rebuild")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--local-db-dir", default=None)
    ap.add_argument("--reseed-sqlite", action="store_true", help="Force re-seeding local_db/sefaria.sqlite")
    ap.add_argument("--dry-run", action="store_true", help="Simulate full backfill in memory with zero disk writes")
    args = ap.parse_args(argv)

    rep = run_wp6_backfill(
        data_dir=Path(args.data_dir) if args.data_dir else None,
        local_db_dir=Path(args.local_db_dir) if args.local_db_dir else None,
        reseed_sqlite=args.reseed_sqlite,
        dry_run=args.dry_run,
    )
    print(
        f"WP6 Corpus Backfill Complete (dry_run={args.dry_run}):\n"
        f"  Shards processed:          {rep['shards_processed']} "
        f"(status-lattice downgraded shards: {rep['status_lattice_downgraded_shards']})\n"
        f"  Two-Tier Makor / Remez:    {rep['makor_citations']} makor / {rep['remez_citations']} remez "
        f"(split glosses: {rep['split_inline_gloss_citations']})\n"
        f"  Blueprint sub-moves:       {rep['blueprint_moves_total']}\n"
        f"  Renamed auto-theme slugs:  {len(rep['renamed_theme_slugs'])} "
        f"(generalized: {rep['generalized_themes_count']}, contrastive: {rep['contrastive_themes_count']})\n"
        f"  Empirical learners:        {rep['learner_counts']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
