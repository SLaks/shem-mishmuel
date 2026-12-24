"""WP5 Typed Scholarly Predicates, Longitudinal Idea-Lineage Chains (`evolves_into`), Serrano Multiscale Disparity Filter & MMR Neighborhood Budgeting (`smlib.graph_predicates`).

Implements:
  1. Eight Typed Scholarly Graph Predicates:
     - `resolves_tension`
     - `builds_on_avnei_nezer`
     - `extends_maharal`
     - `transfers_halachic_operator`
     - `reinterprets_pasuk_via`
     - `contrasts_with`
     - `co_develops`
     - `evolves_into` (directed longitudinal idea-lineage chains across `תר"ע`–`תרפ"ו`
       with explicit added/dropped witness & halachic-operator deltas).
  2. Serrano Multiscale Disparity Backbone Filter (`p_ij = (1 - w_ij / s_i)**(k_i - 1) < alpha`)
     preserving multi-scale significant edges around high-degree canonical mega-hubs without
     global weight-threshold amputation.
  3. Maximal Marginal Relevance (MMR) Diverse Neighborhood Selector (`~10-12` topologically &
     thematically diverse neighbors per discourse node, `< 5 MB` shard budget, preserving 100%
     of `/sources` reverse-index lookup completeness).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math

from .hebrew_text import strip_diacritics
from .theme_generalizer import detect_dialectical_dyads, detect_sochatchov_halachic_operators
from .works_registry import get_works_registry

TYPED_SCHOLARLY_PREDICATES: tuple[str, ...] = (
    "resolves_tension",
    "builds_on_avnei_nezer",
    "extends_maharal",
    "transfers_halachic_operator",
    "reinterprets_pasuk_via",
    "contrasts_with",
    "co_develops",
    "evolves_into",
)


@dataclass(frozen=True)
class LongitudinalEvolutionLink:
    chain_id: str
    from_maamar_id: str
    to_maamar_id: str
    section_id: str
    from_year_he: str
    to_year_he: str
    from_year_num: int
    to_year_num: int
    shared_witnesses: tuple[str, ...]
    added_witnesses: tuple[str, ...]
    dropped_witnesses: tuple[str, ...]
    added_operators: tuple[str, ...]
    similarity_score: float

    def to_dict(self) -> dict[str, object]:
        return {
            "chain_id": self.chain_id,
            "from_maamar_id": self.from_maamar_id,
            "to_maamar_id": self.to_maamar_id,
            "section_id": self.section_id,
            "from_year_he": self.from_year_he,
            "to_year_he": self.to_year_he,
            "from_year_num": self.from_year_num,
            "to_year_num": self.to_year_num,
            "shared_witnesses": list(self.shared_witnesses),
            "added_witnesses": list(self.added_witnesses),
            "dropped_witnesses": list(self.dropped_witnesses),
            "added_operators": list(self.added_operators),
            "similarity_score": self.similarity_score,
        }


def derive_maamar_typed_predicate_edges(
    shard_docs: Mapping[str, Mapping[str, object]],
    *,
    themes_doc: Mapping[str, object] | None = None,
) -> tuple[list[tuple[str, str, str, int | None]], list[LongitudinalEvolutionLink]]:
    """Infer typed scholarly edges `(src_node_id, dst_node_id, edge_kind, seg_index)` and longitudinal `evolves_into` chains."""
    reg = get_works_registry()
    typed_edges: list[tuple[str, str, str, int | None]] = []

    maamar_witnesses: dict[str, set[str]] = {}
    maamar_operators: dict[str, set[str]] = {}
    maamar_dyads: dict[str, set[str]] = {}
    by_section: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)

    for mid, doc in sorted(shard_docs.items()):
        m_node = f"maamar:{mid}"
        sec_id = str(doc.get("section_id") or "").strip()
        yr_obj = doc.get("year")
        yr_num = (
            int(yr_obj.get("numeric") or 0)
            if isinstance(yr_obj, Mapping) and isinstance(yr_obj.get("numeric"), (int, float))
            else 0
        )
        yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
        seq_raw = doc.get("sequence_in_year")
        seq_num = int(seq_raw) if isinstance(seq_raw, (int, float)) else 1

        raw_segs = doc.get("segments")
        segs = [s for s in raw_segs if isinstance(s, Mapping)] if isinstance(raw_segs, list) else []
        full_raw = " ".join(str(s.get("source_raw") or "") for s in segs)

        ops = set(detect_sochatchov_halachic_operators(full_raw))
        dyads = set(detect_dialectical_dyads(full_raw))
        maamar_operators[mid] = ops
        maamar_dyads[mid] = dyads

        raw_cits = doc.get("citations")
        cits = [c for c in raw_cits if isinstance(c, Mapping)] if isinstance(raw_cits, list) else []
        w_refs: set[str] = set()
        tanach_by_seg: dict[int, list[tuple[str, int]]] = defaultdict(list)
        chassidus_by_seg: dict[int, list[tuple[str, int]]] = defaultdict(list)

        for c in cits:
            sref = str(c.get("sefaria_ref") or "").strip()
            if not sref:
                continue
            w_refs.add(sref)
            si_raw = c.get("seg_index")
            si = int(si_raw) if isinstance(si_raw, (int, float)) else 1
            cat = str(c.get("category") or "")
            role = str(c.get("usage_role") or "")
            src_node = f"source:{sref}"

            # 1. resolves_tension: explicit contradiction resolution
            if role == "resolved_contradiction":
                typed_edges.append((m_node, src_node, "resolves_tension", si))

            # 2. builds_on_avnei_nezer & 3. extends_maharal
            w_ent = reg.lookup_any("external_segments" if reg.is_external_ref(sref) else "segments", sref)
            wid = w_ent.work_id if w_ent is not None else ""
            stream = w_ent.intellectual_stream if w_ent is not None else ""
            sref_l = sref.lower()
            disp_he = strip_diacritics(str(c.get("display_ref_he") or ""))
            if (
                wid in ("avnei_nezer", "eglei_tal")
                or stream == "sochatchov_avnei_nezer"
                or "avnei nezer" in sref_l
                or "אבני נזר" in disp_he
                or "אגלי טל" in disp_he
            ):
                typed_edges.append((m_node, src_node, "builds_on_avnei_nezer", si))
            elif (
                stream == "maharal"
                or "maharal" in sref_l
                or 'מהר"ל' in disp_he
                or "מהרל" in disp_he
                or "גבורות ה'" in disp_he
                or "נר מצוה" in disp_he
                or "תפארת ישראל" in disp_he
            ):
                typed_edges.append((m_node, src_node, "extends_maharal", si))

            # 4. transfers_halachic_operator: halachic locus in a maamar deploying a Sochatchov halachic operator
            if ops and cat in ("bavli", "halacha", "mishnah_tosefta", "rishonim"):
                typed_edges.append((m_node, src_node, "transfers_halachic_operator", si))

            if cat == "tanach":
                tanach_by_seg[si].append((src_node, si))
            elif cat in ("zohar_kabbalah", "midrash_aggadah", "acharonim_chassidus"):
                chassidus_by_seg[si].append((src_node, si))

        # Also inspect parallels for Avnei Nezer & Maharal streams
        raw_pars = doc.get("parallels")
        pars = [p for p in raw_pars if isinstance(p, Mapping)] if isinstance(raw_pars, list) else []
        for p in pars:
            p_ref = str(p.get("sefaria_ref") or "").strip()
            tw = p.get("target_work")
            if not p_ref or not isinstance(tw, Mapping):
                continue
            p_si_raw = p.get("seg_index")
            p_si = int(p_si_raw) if isinstance(p_si_raw, (int, float)) else 1
            p_stream = str(tw.get("intellectual_stream") or "")
            p_sefer = strip_diacritics(str(tw.get("sefer_he") or ""))
            p_node = f"source:{p_ref}"
            if p_stream == "sochatchov_avnei_nezer" or "אבני נזר" in p_sefer or "אגלי טל" in p_sefer:
                typed_edges.append((m_node, p_node, "builds_on_avnei_nezer", p_si))
            elif p_stream == "maharal" or 'מהר"ל' in p_sefer or "מהרל" in p_sefer:
                typed_edges.append((m_node, p_node, "extends_maharal", p_si))

        # 5. reinterprets_pasuk_via: segment co-anchors a Tanach pasuk alongside Zohar/Midrash/Chassidus lens
        for si_k, tan_nodes in sorted(tanach_by_seg.items()):
            if chassidus_by_seg.get(si_k):
                typed_edges.append((m_node, tan_nodes[0][0], "reinterprets_pasuk_via", si_k))

        maamar_witnesses[mid] = w_refs
        if sec_id and yr_num > 0:
            by_section[sec_id].append((yr_num, seq_num, yr_he, mid))

    # 6. contrasts_with: pair flagship maamarim of contrastive twin themes
    if isinstance(themes_doc, Mapping):
        raw_themes = themes_doc.get("themes")
        themes_list = [t for t in raw_themes if isinstance(t, Mapping)] if isinstance(raw_themes, list) else []
        flagship_by_tid: dict[str, str] = {}
        for th in themes_list:
            tid = str(th.get("theme_id") or "")
            pw = th.get("study_pathway")
            if tid and isinstance(pw, list) and pw and isinstance(pw[0], Mapping):
                f_mid = str(pw[0].get("maamar_id") or "")
                if f_mid in shard_docs:
                    flagship_by_tid[tid] = f_mid
        for th in themes_list:
            tid_a = str(th.get("theme_id") or "")
            mid_a = flagship_by_tid.get(tid_a)
            if not mid_a:
                continue
            for cw_raw in th.get("contrasts_with") or []:
                mid_b = flagship_by_tid.get(str(cw_raw))
                if mid_b and mid_b != mid_a:
                    typed_edges.append((f"maamar:{mid_a}", f"maamar:{mid_b}", "contrasts_with", 1))

    # 7. evolves_into (longitudinal `תר"ע..תרפ"ו` chains within a section) & 8. co_develops (same-year cross-section)
    evolution_links: list[LongitudinalEvolutionLink] = []
    by_year: dict[int, list[str]] = defaultdict(list)
    for mid, doc in sorted(shard_docs.items()):
        yr_obj = doc.get("year")
        yr_num = (
            int(yr_obj.get("numeric") or 0)
            if isinstance(yr_obj, Mapping) and isinstance(yr_obj.get("numeric"), (int, float))
            else 0
        )
        if yr_num > 0:
            by_year[yr_num].append(mid)

    for sec_id, entries in sorted(by_section.items()):
        ordered = sorted(entries)
        for i, (yr_a, _seq_a, yr_he_a, mid_a) in enumerate(ordered):
            w_a = maamar_witnesses.get(mid_a, set())
            op_a = maamar_operators.get(mid_a, set())
            best_target: tuple[float, int, str, str] | None = None
            for yr_b, _seq_b, yr_he_b, mid_b in ordered[i + 1 :]:
                if yr_b <= yr_a:
                    continue
                w_b = maamar_witnesses.get(mid_b, set())
                op_b = maamar_operators.get(mid_b, set())
                shared_w = w_a & w_b
                shared_op = op_a & op_b
                if not shared_w and not shared_op:
                    continue
                denom = max(1, min(len(w_a), len(w_b)))
                sim = round(len(shared_w) / denom + 0.22 * len(shared_op) - 0.02 * (yr_b - yr_a), 4)
                if sim >= 0.24 and (best_target is None or sim > best_target[0]):
                    best_target = (sim, yr_b, yr_he_b, mid_b)
            if best_target is not None:
                sim_s, yr_b, yr_he_b, mid_b = best_target
                w_b = maamar_witnesses.get(mid_b, set())
                op_b = maamar_operators.get(mid_b, set())
                typed_edges.append((f"maamar:{mid_a}", f"maamar:{mid_b}", "evolves_into", 1))
                evolution_links.append(
                    LongitudinalEvolutionLink(
                        chain_id=f"evo-{mid_a}-to-{mid_b}",
                        from_maamar_id=mid_a,
                        to_maamar_id=mid_b,
                        section_id=sec_id,
                        from_year_he=yr_he_a,
                        to_year_he=yr_he_b,
                        from_year_num=yr_a,
                        to_year_num=yr_b,
                        shared_witnesses=tuple(sorted(w_a & w_b)[:8]),
                        added_witnesses=tuple(sorted(w_b - w_a)[:6]),
                        dropped_witnesses=tuple(sorted(w_a - w_b)[:6]),
                        added_operators=tuple(sorted(op_b - op_a)),
                        similarity_score=sim_s,
                    )
                )

    # co_develops: same-year cross-section discourses sharing >= 2 witnesses or >= 1 witness + >= 1 operator/dyad
    for _yr, mids in sorted(by_year.items()):
        for idx_a, mid_a in enumerate(mids):
            sec_a = str(shard_docs[mid_a].get("section_id") or "")
            w_a = maamar_witnesses.get(mid_a, set())
            op_a = maamar_operators.get(mid_a, set()) | maamar_dyads.get(mid_a, set())
            co_count = 0
            for mid_b in mids[idx_a + 1 :]:
                if co_count >= 2:
                    break
                sec_b = str(shard_docs[mid_b].get("section_id") or "")
                if sec_a == sec_b:
                    continue
                shared_w = w_a & maamar_witnesses.get(mid_b, set())
                shared_op = op_a & (maamar_operators.get(mid_b, set()) | maamar_dyads.get(mid_b, set()))
                if len(shared_w) >= 2 or (len(shared_w) >= 1 and len(shared_op) >= 1):
                    typed_edges.append((f"maamar:{mid_a}", f"maamar:{mid_b}", "co_develops", 1))
                    co_count += 1

    return typed_edges, evolution_links


def serrano_disparity_backbone_filter(
    edges: Sequence[tuple[int, int, str, float]],
    *,
    alpha: float = 0.32,
    min_edges_per_node: int = 2,
    protected_kinds: frozenset[str] = frozenset(TYPED_SCHOLARLY_PREDICATES),
) -> list[tuple[int, int, str, float]]:
    """Serrano, Boguna & Vespignani (2009) multiscale disparity backbone filter.

    Evaluates `p_ij = (1 - w_ij / s_i) ** (k_i - 1) < alpha` on either endpoint so local
    bridges around high-degree canonical hubs survive without hairball saturation.
    """
    incident: dict[int, list[tuple[int, str, float]]] = defaultdict(list)
    for src, dst, kind, weight in edges:
        w = max(1e-6, float(weight))
        incident[src].append((dst, kind, w))
        incident[dst].append((src, kind, w))

    strength = {node: sum(item[2] for item in nbrs) for node, nbrs in incident.items()}
    degree = {node: len(nbrs) for node, nbrs in incident.items()}
    top_by_node: dict[int, set[tuple[int, int, str]]] = defaultdict(set)
    for node, nbrs in incident.items():
        ranked = sorted(nbrs, key=lambda item: (-item[2], item[0], item[1]))
        for nbr, kind, _w in ranked[:min_edges_per_node]:
            a, b = (node, nbr) if node <= nbr else (nbr, node)
            top_by_node[node].add((a, b, kind))

    kept: list[tuple[int, int, str, float]] = []
    for src, dst, kind, weight in edges:
        if kind in protected_kinds:
            kept.append((src, dst, kind, weight))
            continue
        a, b = (src, dst) if src <= dst else (dst, src)
        if (a, b, kind) in top_by_node[src] or (a, b, kind) in top_by_node[dst]:
            kept.append((src, dst, kind, weight))
            continue

        w = max(1e-6, float(weight))
        sig = False
        for endpoint in (src, dst):
            k_i = degree.get(endpoint, 1)
            s_i = strength.get(endpoint, w)
            if k_i <= 2 or s_i <= w:
                sig = True
                break
            p_ij = math.pow(max(0.0, 1.0 - (w / s_i)), k_i - 1)
            if p_ij < alpha:
                sig = True
                break
        if sig:
            kept.append((src, dst, kind, weight))
    return kept


def select_mmr_diverse_neighbors(
    candidates: Sequence[tuple[str, str, float, frozenset[str]]],
    *,
    max_neighbors: int = 12,
    lambda_rel: float = 0.72,
) -> list[tuple[str, str, float]]:
    """Select `~10-12` diverse neighbors `(neighbor_id, edge_kind, relevance)` via Maximal Marginal Relevance.

    `candidates`: `[(neighbor_id, edge_kind, relevance_score, feature_tags), ...]`.
    """
    pool = list(candidates)
    selected: list[tuple[str, str, float, frozenset[str]]] = []
    seen_ids: set[str] = set()

    while pool and len(selected) < max_neighbors:
        best_idx = -1
        best_mmr = -1e9
        for idx, (nid, ekind, rel, tags) in enumerate(pool):
            if nid in seen_ids:
                continue
            max_sim = 0.0
            for _s_id, s_kind, _s_rel, s_tags in selected:
                union_len = len(tags | s_tags)
                jacc = (len(tags & s_tags) / union_len) if union_len > 0 else 0.0
                kind_overlap = 0.35 if ekind == s_kind else 0.0
                sim = min(1.0, jacc + kind_overlap)
                if sim > max_sim:
                    max_sim = sim
            mmr_score = lambda_rel * float(rel) - (1.0 - lambda_rel) * max_sim
            if mmr_score > best_mmr:
                best_mmr = mmr_score
                best_idx = idx
        if best_idx < 0:
            break
        chosen = pool.pop(best_idx)
        seen_ids.add(chosen[0])
        selected.append(chosen)

    return [(nid, ekind, round(rel, 4)) for nid, ekind, rel, _tags in selected]


__all__ = [
    "TYPED_SCHOLARLY_PREDICATES",
    "LongitudinalEvolutionLink",
    "derive_maamar_typed_predicate_edges",
    "select_mmr_diverse_neighbors",
    "serrano_disparity_backbone_filter",
]
