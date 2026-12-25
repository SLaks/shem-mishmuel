"""Deterministic Cross-Year Chronological Evolution Matrix (`5670-5686`) & Calendar Bridges.

Groups *Shem MiShmuel* discourses across years sharing:
  1. `opening_anchor` (`mavo.opening_anchor.sefaria_ref`)
  2. `kushya_target` / `opening_catalyst` citations
  3. High-IDF canonical anchors (`df >= 2`, excluding mega-hubs)
  4. Explicit `self_refs` chains (`לעיל`, `בשנה קודמת`, `במק"א`)
  5. Parsha <-> Moed calendar bridges (*Vayeshev* <-> *Chanukah* <-> *Miketz* <-> *Vayigash*, etc.)

Pure `smlib` module (zero upward imports into top-level `scripts/`) reused by
`smlib.corpus_commit`, `scripts/rebuild_matching_indexes.py`, and `scripts/cross_year_evolution.py`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re
from typing import Any, cast

from .catalog import (
    LITURGICAL_CALENDAR_ORDER,
    MOVABLE_SAME_YEAR_NEIGHBORS,
    era_for_year,
    section_title_he,
)
from .hebrew_text import trim_word_boundary
from .io import atomic_write_json, file_lock, read_json
from .schemas import (
    CrossYearAnchor,
    CrossYearCalendarBridge,
    CrossYearEdge,
    CrossYearEvolutionKind,
    CrossYearGroup,
    CrossYearGroupBasis,
    CrossYearMatrixDocument,
    CrossYearMatrixStats,
    CrossYearRow,
    HistoricalEraBand,
    HistoricalEraId,
)
from .work_matcher import ref_aliases
from .works_registry import get_works_registry

__all__ = [
    "DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH",
    "HISTORICAL_ERA_BANDS",
    "CALENDAR_BRIDGE_CLUSTERS",
    "load_verified_cross_year_edges",
    "save_verified_cross_year_edges",
    "is_calendar_bridge_pair",
    "build_cross_year_matrix",
    "extract_topology_cross_year_edges",
]

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH = ROOT / "local_db" / "cross_year_verified_edges.json"


def load_verified_cross_year_edges(path: Path | None = None) -> tuple[CrossYearEdge, ...]:
    """Load corpus-wide persisted blind-verified cross-year edges from JSON."""
    eff_path = DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH if path is None else Path(path)
    if not eff_path.is_file():
        return ()
    raw = read_json(eff_path)
    if not isinstance(raw, Mapping):
        raise ValueError(f"Malformed verified cross-year edges store {eff_path}: expected JSON object")
    raw_edges = raw.get("edges")
    if not isinstance(raw_edges, list):
        raise ValueError(f"Malformed verified cross-year edges store {eff_path}: expected 'edges' list")
    by_pair: dict[tuple[str, str], CrossYearEdge] = {}
    for row in raw_edges:
        edge = CrossYearEdge.model_validate(row)
        by_pair[(edge.from_maamar_id, edge.to_maamar_id)] = edge
    return tuple(by_pair[k] for k in sorted(by_pair.keys()))


def save_verified_cross_year_edges(
    edges: Sequence[CrossYearEdge],
    *,
    path: Path | None = None,
    run_id: str = "",
) -> Path:
    """Merge and atomically persist blind-verified cross-year edges into the corpus-wide store."""
    eff_path = DEFAULT_VERIFIED_CROSS_YEAR_EDGES_PATH if path is None else Path(path)
    with file_lock(eff_path):
        merged: dict[tuple[str, str], CrossYearEdge] = {}
        if eff_path.is_file():
            for existing in load_verified_cross_year_edges(eff_path):
                merged[(existing.from_maamar_id, existing.to_maamar_id)] = existing
        for edge in edges:
            merged[(edge.from_maamar_id, edge.to_maamar_id)] = edge
        ordered = [merged[k] for k in sorted(merged.keys())]
        payload: dict[str, Any] = {
            "schema_version": "1.0.0",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "edges": [e.model_dump(mode="json", exclude_none=True) for e in ordered],
        }
        if run_id:
            payload["last_run_id"] = run_id
        return atomic_write_json(eff_path, payload, indent=2)


HISTORICAL_ERA_BANDS: tuple[HistoricalEraBand, ...] = (
    HistoricalEraBand(
        era_id="pre_wwi_sochatchov",
        label_he='לפני מלה"ע א׳ – סוכטשוב (תר"ע–תרע"ד)',
        short_label_he="סוכטשוב",
        start_year=5670,
        end_year=5674,
    ),
    HistoricalEraBand(
        era_id="wwi_refugee_lodz",
        label_he='שנות המלחמה והגלות ללודז׳ (תרע"ה–תרע"ח)',
        short_label_he="לודז׳ במלחמה",
        start_year=5675,
        end_year=5678,
    ),
    HistoricalEraBand(
        era_id="post_wwi_poland_otwock",
        label_he='לאחר המלחמה – פולין ואוטבוצק (תרע"ט–תרפ"ו)',
        short_label_he="אוטבוצק",
        start_year=5679,
        end_year=5686,
    ),
)

# Canonical Parsha <-> Moed calendar clusters (extending MOVABLE_SAME_YEAR_NEIGHBORS)
CALENDAR_BRIDGE_CLUSTERS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "chanukah-joseph-cycle",
        ("vayeshev", "chanukah", "miketz", "vayigash"),
        "גשר וישב · חנוכה · מקץ · ויגש",
    ),
    (
        "purim-adar-cycle",
        ("tetzaveh", "purim", "ki-sisa", "vayakhel", "pekudei"),
        "גשר תצוה · פורים · כי תשא · ויקהל־פקודי",
    ),
    (
        "pesach-nisan-cycle",
        ("tzav", "pesach", "shemini", "tazria", "metzora"),
        "גשר צו · פסח · שמיני",
    ),
    (
        "shavuot-sivan-cycle",
        ("bechukosai", "bamidbar", "shavuot", "nasso"),
        "גשר בחקותי · במדבר · שבועות · נשא",
    ),
    (
        "tishrei-teshuvah-cycle",
        (
            "nitzavim",
            "vayeilech",
            "erev-rosh-hashanah",
            "rosh-hashanah",
            "shabbat-shuvah",
            "yom-kippur",
            "haazinu",
            "sukkot",
            "shabbat-chol-hamoed-sukkot",
            "hoshana-rabbah",
            "shemini-atzeret",
            "vezos-haberachah",
            "bereishis",
        ),
        "גשר ימי תשובה · ראש השנה · סוכות · שמיני עצרת",
    ),
    (
        "three-weeks-nachamu-cycle",
        ("pinchas", "matos", "masei", "devarim", "vaeschanan", "eikev"),
        "גשר בין המצרים · תשעה באב · נחמו",
    ),
    (
        "arba-parshiyos-cycle",
        ("shekalim", "zachor", "parah", "hachodesh", "purim", "pesach"),
        "גשר ארבע פרשיות · פורים · פסח",
    ),
    (
        "sefirat-haomer-cycle",
        ("pesach", "acharei-mos", "kedoshim", "emor", "behar", "bechukosai", "shavuot"),
        "גשר ימי ספירת העומר · פסח · שבועות",
    ),
)

_BRIDGE_PAIR_SET: frozenset[frozenset[str]] = frozenset(
    frozenset((a, b))
    for _key, members, _lbl in CALENDAR_BRIDGE_CLUSTERS
    for i, a in enumerate(members)
    for b in members[i + 1 :]
) | frozenset(frozenset((sec, nb)) for sec, nbs in MOVABLE_SAME_YEAR_NEIGHBORS.items() for nb in nbs if sec != nb)


def is_calendar_bridge_pair(sec_a: str, sec_b: str) -> bool:
    """Return True if two distinct sections form a Parsha<->Moed calendar bridge."""
    if not sec_a or not sec_b or sec_a == sec_b:
        return False
    return frozenset((sec_a, sec_b)) in _BRIDGE_PAIR_SET


def _slug_group_id(prefix: str, key: str) -> str:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:24]
    return f"{prefix}-{slug}-{digest}" if slug else f"{prefix}-{digest}"


def _canon_ref(sref: str) -> str:
    s = (sref or "").strip()
    if not s:
        return ""
    aliases = ref_aliases(s)
    return min(aliases) if aliases else s


def _normalize_era(raw_era: str, yr_num: int) -> HistoricalEraId:
    if raw_era in ("pre_wwi_sochatchov", "wwi_refugee_lodz", "post_wwi_poland_otwock"):
        return raw_era
    if yr_num > 0:
        return cast(HistoricalEraId, era_for_year(yr_num)[0])
    return "pre_wwi_sochatchov"


def _row_sort_key(mid: str, doc: Mapping[str, Any]) -> tuple[int, int, int, str]:
    yr_obj = doc.get("year") or {}
    yr_num = int(yr_obj.get("numeric") or 0) if isinstance(yr_obj, Mapping) else 0
    sec_id = str(doc.get("section_id") or "")
    lit_ord = LITURGICAL_CALENDAR_ORDER.get(sec_id, 50)
    seq = int(doc.get("sequence_in_year") or 0)
    return (yr_num, lit_ord, seq, mid)


def _extract_maamar_fields(
    mid: str,
    doc: Mapping[str, Any],
) -> dict[str, Any]:
    sec_id = str(doc.get("section_id") or "unknown").strip() or "unknown"
    yr_obj = doc.get("year") or {}
    raw_yr = int(yr_obj.get("numeric") or 0) if isinstance(yr_obj, Mapping) else 0
    yr_num = min(5687, max(5665, raw_yr)) if raw_yr > 0 else 5670
    yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""
    raw_era = str(yr_obj.get("historical_era") or "") if isinstance(yr_obj, Mapping) else ""
    era_id = _normalize_era(raw_era, yr_num)

    title_obj = doc.get("title") or {}
    hdr_he = (
        str(
            (title_obj.get("header_he") if isinstance(title_obj, Mapping) else None)
            or (title_obj.get("dibur_hamatchil_he") if isinstance(title_obj, Mapping) else None)
            or mid
        ).strip()
        or mid
    )
    dh_he = str((title_obj.get("dibur_hamatchil_he") if isinstance(title_obj, Mapping) else None) or "").strip()

    mavo = doc.get("mavo") if isinstance(doc.get("mavo"), Mapping) else {}
    assert_mavo: Mapping[str, Any] = mavo if isinstance(mavo, Mapping) else {}
    oa = assert_mavo.get("opening_anchor") if isinstance(assert_mavo.get("opening_anchor"), Mapping) else {}
    oa_ref = _canon_ref(str(oa.get("sefaria_ref") or "")) if isinstance(oa, Mapping) else ""
    oa_disp = str(oa.get("display_ref_he") or oa_ref).strip() if isinstance(oa, Mapping) else ""
    oa_quote = str(oa.get("focus_quote_he") or "").strip() if isinstance(oa, Mapping) else ""
    opening_catalyst_he = trim_word_boundary(
        f"{oa_disp}: {oa_quote}" if (oa_disp and oa_quote) else (oa_disp or dh_he or hdr_he),
        180,
    )

    kushyos = assert_mavo.get("kushyos") or []
    k_parts = [
        str(k.get("question_he") or k.get("label_he") or "").strip()
        for k in kushyos[:2]
        if isinstance(k, Mapping) and str(k.get("question_he") or k.get("label_he") or "").strip()
    ]
    kushya_he = trim_word_boundary(" | ".join(k_parts), 220)

    cy = assert_mavo.get("core_yesod") if isinstance(assert_mavo.get("core_yesod"), Mapping) else {}
    core_yesod_he = (
        trim_word_boundary(str(cy.get("statement_he") or "").strip(), 220) if isinstance(cy, Mapping) else ""
    )
    avodah_he = trim_word_boundary(str(assert_mavo.get("avodah_takeaway_he") or "").strip(), 180)

    reg = get_works_registry()
    cit_refs: dict[str, str] = {}
    kushya_refs: dict[str, str] = {}
    if oa_ref and not reg.is_external_ref(oa_ref):
        cit_refs[oa_ref] = oa_disp or oa_ref

    for cit in doc.get("citations") or []:
        if not isinstance(cit, Mapping):
            continue
        sref_raw = str(cit.get("sefaria_ref") or "").strip()
        if not sref_raw or reg.is_external_ref(sref_raw):
            continue
        if (cit.get("verification") or {}).get("status") == "unconfirmed_marked_circle":
            continue
        if cit.get("source_text_available") is False:
            continue
        cref = _canon_ref(sref_raw)
        disp = str(cit.get("display_ref_he") or sref_raw).strip() or cref
        cit_refs.setdefault(cref, disp)
        if cit.get("usage_role") in ("kushya_target", "opening_catalyst", "resolved_contradiction"):
            kushya_refs.setdefault(cref, disp)

    self_ref_targets: set[str] = set()
    for sr in doc.get("self_refs") or []:
        if isinstance(sr, Mapping):
            t_mid = str(sr.get("target_maamar_id") or "").strip()
            if t_mid and t_mid != mid:
                self_ref_targets.add(t_mid)

    return {
        "maamar_id": mid,
        "section_id": sec_id,
        "section_title_he": section_title_he(sec_id),
        "header_he": hdr_he,
        "year_num": yr_num,
        "year_he": yr_he,
        "historical_era": era_id,
        "opening_anchor_ref": oa_ref,
        "opening_anchor_disp": oa_disp,
        "opening_catalyst_he": opening_catalyst_he,
        "kushya_he": kushya_he,
        "core_yesod_he": core_yesod_he,
        "avodah_he": avodah_he,
        "cit_refs": cit_refs,
        "kushya_refs": kushya_refs,
        "self_ref_targets": self_ref_targets,
    }


def _spans_calendar_bridge(section_ids: Sequence[str]) -> bool:
    unique_secs = list(dict.fromkeys(section_ids))
    for i, a in enumerate(unique_secs):
        for b in unique_secs[i + 1 :]:
            if is_calendar_bridge_pair(a, b):
                return True
    return False


def build_cross_year_matrix(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    verified_edges: Sequence[CrossYearEdge] = (),
    max_groups: int = 240,
    generated_at: str | None = None,
) -> CrossYearMatrixDocument:
    """Deterministically build `data/indexes/cross_year_matrix.json` across loaded shards."""
    ts = generated_at or datetime.now(timezone.utc).isoformat()
    ordered_mids = sorted(shard_docs.keys(), key=lambda m: _row_sort_key(m, shard_docs[m]))
    n_total = len(ordered_mids)
    known_mids = set(ordered_mids)

    info_by_mid: dict[str, dict[str, Any]] = {mid: _extract_maamar_fields(mid, shard_docs[mid]) for mid in ordered_mids}

    # Global document frequency across all citations to compute IDF for shared anchors
    ref_df: Counter[str] = Counter()
    ref_disp: dict[str, str] = {}
    for mid in ordered_mids:
        for cref, disp in info_by_mid[mid]["cit_refs"].items():
            ref_df[cref] += 1
            ref_disp.setdefault(cref, disp)

    def _idf(cref: str) -> float:
        df = max(1, ref_df.get(cref, 1))
        return math.log(1.0 + max(1, n_total) / df)

    # Index blind-verified evolution edges by ordered pair
    verified_by_pair: dict[tuple[str, str], CrossYearEdge] = {}
    for edge in verified_edges:
        if edge.from_maamar_id in known_mids and edge.to_maamar_id in known_mids:
            if edge.from_maamar_id != edge.to_maamar_id:
                verified_by_pair[(edge.from_maamar_id, edge.to_maamar_id)] = edge

    # Index explicit self_ref pairs (direction: earlier -> later in river, or referencing -> referenced)
    explicit_self_refs: set[tuple[str, str]] = set()
    for mid in ordered_mids:
        for t_mid in info_by_mid[mid]["self_ref_targets"]:
            if t_mid in known_mids:
                explicit_self_refs.add((mid, t_mid))

    # Candidate groups keyed by `(basis_priority, group_key)`
    raw_groups: list[tuple[CrossYearGroupBasis, str, str, str, list[str]]] = []
    used_anchor_refs: set[str] = set()

    # 1. Opening Anchor groups
    by_opening: dict[str, list[str]] = defaultdict(list)
    for mid in ordered_mids:
        oa_ref = info_by_mid[mid]["opening_anchor_ref"]
        if oa_ref:
            by_opening[oa_ref].append(mid)
    for oa_ref, mids in sorted(by_opening.items()):
        if len(mids) < 2:
            continue
        yrs = {info_by_mid[m]["year_num"] for m in mids}
        secs = [info_by_mid[m]["section_id"] for m in mids]
        if len(yrs) < 2 and not _spans_calendar_bridge(secs):
            continue
        used_anchor_refs.add(oa_ref)
        disp = ref_disp.get(oa_ref) or info_by_mid[mids[0]]["opening_anchor_disp"] or oa_ref
        raw_groups.append(("opening_anchor", oa_ref, disp, f"עוגן פתיחה: {disp}", mids))

    # 2. Kushya Target groups
    by_kushya: dict[str, list[str]] = defaultdict(list)
    for mid in ordered_mids:
        for kref in info_by_mid[mid]["kushya_refs"]:
            by_kushya[kref].append(mid)
    for kref, mids in sorted(by_kushya.items()):
        if kref in used_anchor_refs or len(mids) < 2:
            continue
        yrs = {info_by_mid[m]["year_num"] for m in mids}
        secs = [info_by_mid[m]["section_id"] for m in mids]
        if len(yrs) < 2 and not _spans_calendar_bridge(secs):
            continue
        used_anchor_refs.add(kref)
        disp = ref_disp.get(kref, kref)
        raw_groups.append(("kushya_target", kref, disp, f"קושיה חוזרת: {disp}", mids))

    # 3. High-IDF shared anchors (distinctive loci shared across years or calendar bridges)
    max_df_high_idf = max(14, int(n_total * 0.09))
    by_anchor: dict[str, list[str]] = defaultdict(list)
    for mid in ordered_mids:
        for cref in info_by_mid[mid]["cit_refs"]:
            by_anchor[cref].append(mid)

    high_idf_cands: list[tuple[float, str, list[str]]] = []
    for cref, mids in by_anchor.items():
        if cref in used_anchor_refs or len(mids) < 2 or len(mids) > max_df_high_idf:
            continue
        yrs = {info_by_mid[m]["year_num"] for m in mids}
        secs = [info_by_mid[m]["section_id"] for m in mids]
        is_br = _spans_calendar_bridge(secs)
        if len(yrs) < 2 and not is_br:
            continue
        score = _idf(cref) * (1.25 if is_br else 1.0) * math.log2(len(mids) + 1)
        high_idf_cands.append((score, cref, mids))
    high_idf_cands.sort(key=lambda t: (-t[0], t[1]))
    for _sc, cref, mids in high_idf_cands[: max(60, max_groups)]:
        used_anchor_refs.add(cref)
        disp = ref_disp.get(cref, cref)
        secs = [info_by_mid[m]["section_id"] for m in mids]
        basis: CrossYearGroupBasis = "calendar_bridge" if _spans_calendar_bridge(secs) else "high_idf_anchor"
        prefix_he = "גשר מועד ופרשה" if basis == "calendar_bridge" else "מקור משותף"
        raw_groups.append((basis, cref, disp, f"{prefix_he}: {disp}", mids))

    # 4. Explicit self_ref connected components not already wholly inside a single group
    existing_member_sets = [frozenset(mids) for _b, _r, _d, _t, mids in raw_groups]
    adj_sr: dict[str, set[str]] = defaultdict(set)
    for src_m, dst_m in explicit_self_refs:
        adj_sr[src_m].add(dst_m)
        adj_sr[dst_m].add(src_m)
    visited_sr: set[str] = set()
    for mid in sorted(adj_sr):
        if mid in visited_sr:
            continue
        comp: list[str] = []
        stack = [mid]
        visited_sr.add(mid)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nxt in sorted(adj_sr[cur]):
                if nxt not in visited_sr:
                    visited_sr.add(nxt)
                    stack.append(nxt)
        if len(comp) < 2:
            continue
        comp_set = frozenset(comp)
        if any(comp_set <= existing for existing in existing_member_sets):
            continue
        comp.sort(key=lambda m: _row_sort_key(m, shard_docs[m]))
        first_hdr = info_by_mid[comp[0]]["header_he"]
        raw_groups.append(("self_ref_chain", "", "", f"רצף הפניות פנימיות: {trim_word_boundary(first_hdr, 70)}", comp))

    # Build typed CrossYearGroup models, ranking by scholarly richness and deduplicating identical member sets
    built_groups: list[CrossYearGroup] = []
    seen_member_keys: set[tuple[str, ...]] = set()
    total_edges = 0
    verified_edge_count = 0

    for basis, anchor_ref, anchor_disp, title_he, mids_raw in raw_groups:
        mids_sorted = sorted(dict.fromkeys(mids_raw), key=lambda m: _row_sort_key(m, shard_docs[m]))
        if len(mids_sorted) < 2:
            continue
        mkey = tuple(mids_sorted)
        if mkey in seen_member_keys:
            continue
        seen_member_keys.add(mkey)

        sec_ids = tuple(dict.fromkeys(info_by_mid[m]["section_id"] for m in mids_sorted))
        is_bridge = _spans_calendar_bridge(sec_ids)
        gid = _slug_group_id("cy", f"{basis}:{anchor_ref or ','.join(mids_sorted[:4])}")

        # Shared vs unique anchors within this group
        grp_ref_counts: Counter[str] = Counter()
        for m in mids_sorted:
            for cref in info_by_mid[m]["cit_refs"]:
                grp_ref_counts[cref] += 1
        shared_set = {r for r, cnt in grp_ref_counts.items() if cnt >= 2}
        if anchor_ref:
            shared_set.add(anchor_ref)

        # Build edges attached to rows in this group
        row_edges_map: dict[str, list[CrossYearEdge]] = defaultdict(list)
        added_pairs: set[tuple[str, str]] = set()

        # 4a. Explicit self_refs inside group
        for src_m in mids_sorted:
            for dst_m in mids_sorted:
                if src_m == dst_m:
                    continue
                if (src_m, dst_m) in explicit_self_refs:
                    sh_refs = tuple(
                        sorted(set(info_by_mid[src_m]["cit_refs"]) & set(info_by_mid[dst_m]["cit_refs"]))[:5]
                    )
                    row_edges_map[src_m].append(
                        CrossYearEdge(
                            from_maamar_id=src_m,
                            to_maamar_id=dst_m,
                            relation="self_ref",
                            provenance="explicit_self_ref",
                            shared_refs=sh_refs,
                            note_he="הפניה מפורשת של בעל השם משמואל",
                            confidence=1.0,
                        )
                    )
                    added_pairs.add((src_m, dst_m))
                    added_pairs.add((dst_m, src_m))

        # 4b. Blind-verified edges inside group
        for src_m in mids_sorted:
            for dst_m in mids_sorted:
                if src_m == dst_m or (src_m, dst_m) in added_pairs:
                    continue
                vedge = verified_by_pair.get((src_m, dst_m))
                if vedge is not None:
                    row_edges_map[src_m].append(vedge)
                    added_pairs.add((src_m, dst_m))

        # 4c. Consecutive chronological progression / calendar-bridge edges
        for idx in range(len(mids_sorted) - 1):
            earlier_m = mids_sorted[idx]
            later_m = mids_sorted[idx + 1]
            if (earlier_m, later_m) in added_pairs or (later_m, earlier_m) in added_pairs:
                continue
            sec_e = info_by_mid[earlier_m]["section_id"]
            sec_l = info_by_mid[later_m]["section_id"]
            rel: CrossYearEvolutionKind = (
                "calendar_bridge" if is_calendar_bridge_pair(sec_e, sec_l) else "shared_anchor_revisit"
            )
            sh_refs = tuple(
                sorted(
                    (set(info_by_mid[earlier_m]["cit_refs"]) & set(info_by_mid[later_m]["cit_refs"]))
                    | ({anchor_ref} if anchor_ref else set())
                )[:5]
            )
            row_edges_map[earlier_m].append(
                CrossYearEdge(
                    from_maamar_id=earlier_m,
                    to_maamar_id=later_m,
                    relation=rel,
                    provenance="deterministic",
                    shared_refs=sh_refs,
                )
            )
            added_pairs.add((earlier_m, later_m))

        rows: list[CrossYearRow] = []
        for m in mids_sorted:
            inf = info_by_mid[m]
            m_refs: dict[str, str] = inf["cit_refs"]
            shared_anchors = tuple(
                CrossYearAnchor(sefaria_ref=r, display_he=m_refs.get(r) or ref_disp.get(r, r))
                for r in sorted(
                    (r for r in m_refs if r in shared_set),
                    key=lambda r: (0 if r == anchor_ref else 1, -_idf(r), r),
                )[:8]
            )
            unique_anchors = tuple(
                CrossYearAnchor(sefaria_ref=r, display_he=m_refs[r])
                for r in sorted((r for r in m_refs if r not in shared_set), key=lambda r: (-_idf(r), r))[:6]
            )
            r_edges = tuple(row_edges_map.get(m, ()))
            total_edges += len(r_edges)
            verified_edge_count += sum(1 for e in r_edges if e.provenance == "blind_verified")
            rows.append(
                CrossYearRow(
                    maamar_id=m,
                    section_id=inf["section_id"],
                    section_title_he=inf["section_title_he"],
                    header_he=inf["header_he"],
                    year_num=inf["year_num"],
                    year_he=inf["year_he"],
                    historical_era=inf["historical_era"],
                    opening_catalyst_he=inf["opening_catalyst_he"],
                    kushya_he=inf["kushya_he"],
                    core_yesod_he=inf["core_yesod_he"],
                    avodah_he=inf["avodah_he"],
                    shared_anchors=shared_anchors,
                    unique_anchors=unique_anchors,
                    evolution_edges=r_edges,
                )
            )

        yrs = [r.year_num for r in rows]
        distinct_yrs = len({y for y in yrs if y > 0}) or 1
        built_groups.append(
            CrossYearGroup(
                group_id=gid,
                title_he=title_he,
                basis=basis,
                anchor_ref=anchor_ref or None,
                anchor_display_he=anchor_disp or None,
                section_ids=sec_ids,
                year_span=(min(yrs), max(yrs)),
                distinct_year_count=distinct_yrs,
                is_calendar_bridge=is_bridge,
                rows=tuple(rows),
            )
        )

    # Sort groups deterministically: calendar bridges & opening_anchor/kushya_target with widest year span first
    basis_rank = {
        "opening_anchor": 0,
        "kushya_target": 1,
        "calendar_bridge": 2,
        "self_ref_chain": 3,
        "high_idf_anchor": 4,
    }

    def _group_sort_key(g: CrossYearGroup) -> tuple[int, int, int, int, int, str]:
        return (
            basis_rank.get(g.basis, 9),
            0 if g.is_calendar_bridge else 1,
            -(g.distinct_year_count or len({r.year_num for r in g.rows})),
            -(g.year_span[1] - g.year_span[0]),
            -len(g.rows),
            g.group_id,
        )

    built_groups.sort(key=_group_sort_key)
    if len(built_groups) > max_groups:
        selected: list[CrossYearGroup] = []
        selected_ids: set[str] = set()
        covered_mids: set[str] = set()
        priority_cap = max_groups // 2
        for g in built_groups:
            if len(selected) >= priority_cap:
                break
            if g.basis in ("self_ref_chain", "calendar_bridge") or g.is_calendar_bridge:
                selected.append(g)
                selected_ids.add(g.group_id)
                covered_mids.update(r.maamar_id for r in g.rows)
        for g in built_groups:
            if len(selected) >= max_groups:
                break
            if g.group_id not in selected_ids and any(r.maamar_id not in covered_mids for r in g.rows):
                selected.append(g)
                selected_ids.add(g.group_id)
                covered_mids.update(r.maamar_id for r in g.rows)
        for g in built_groups:
            if len(selected) >= max_groups:
                break
            if g.group_id not in selected_ids:
                selected.append(g)
                selected_ids.add(g.group_id)
        selected.sort(key=_group_sort_key)
        built_groups = selected
        total_edges = sum(len(r.evolution_edges) for g in built_groups for r in g.rows)
        verified_edge_count = sum(
            1 for g in built_groups for r in g.rows for e in r.evolution_edges if e.provenance == "blind_verified"
        )

    # Build maamar_to_groups O(1) reverse map
    m2g_lists: dict[str, list[str]] = defaultdict(list)
    for grp in built_groups:
        for row in grp.rows:
            if grp.group_id not in m2g_lists[row.maamar_id]:
                m2g_lists[row.maamar_id].append(grp.group_id)
    maamar_to_groups = {mid: tuple(gids) for mid, gids in sorted(m2g_lists.items())}

    # Aggregate Parsha <-> Moed calendar bridges across groups
    calendar_bridges: list[CrossYearCalendarBridge] = []
    for cl_key, cl_members, cl_label in CALENDAR_BRIDGE_CLUSTERS:
        cl_set = set(cl_members)
        matching_groups = [g for g in built_groups if g.is_calendar_bridge and len(set(g.section_ids) & cl_set) >= 2]
        if not matching_groups:
            continue
        present_secs = tuple(s for s in cl_members if any(s in g.section_ids for g in matching_groups))
        if len(present_secs) < 2:
            continue
        br_mids = tuple(
            sorted(
                {r.maamar_id for g in matching_groups for r in g.rows if r.section_id in cl_set},
                key=lambda m: _row_sort_key(m, shard_docs[m]),
            )
        )
        anchor_pairs: dict[str, str] = {}
        for g in matching_groups:
            if g.anchor_ref:
                anchor_pairs.setdefault(g.anchor_ref, g.anchor_display_he or g.anchor_ref)
        br_anchors = tuple(CrossYearAnchor(sefaria_ref=r, display_he=d) for r, d in sorted(anchor_pairs.items())[:12])
        calendar_bridges.append(
            CrossYearCalendarBridge(
                bridge_id=_slug_group_id("bridge", cl_key),
                pair_key=cl_key,
                section_ids=present_secs,
                label_he=cl_label,
                group_ids=tuple(g.group_id for g in matching_groups),
                maamar_ids=br_mids,
                shared_anchors=br_anchors,
            )
        )

    all_years = [info_by_mid[m]["year_num"] for m in ordered_mids if info_by_mid[m]["year_num"] > 0]
    stats = CrossYearMatrixStats(
        total_maamarim=n_total,
        grouped_maamarim=len(maamar_to_groups),
        group_count=len(built_groups),
        calendar_bridge_count=len(calendar_bridges),
        evolution_edge_count=total_edges,
        verified_evolution_edge_count=verified_edge_count,
        year_min=min(all_years) if all_years else 0,
        year_max=max(all_years) if all_years else 0,
    )
    return CrossYearMatrixDocument(
        schema_version="1.0.0",
        generated_at=ts,
        era_bands=HISTORICAL_ERA_BANDS,
        stats=stats,
        groups=tuple(built_groups),
        calendar_bridges=tuple(calendar_bridges),
        maamar_to_groups=maamar_to_groups,
    )


def extract_topology_cross_year_edges(
    matrix_doc: CrossYearMatrixDocument,
    *,
    max_edges_per_maamar: int = 2,
) -> list[tuple[str, str, str, bool | None]]:
    """Extract sparse `(src_maamar_nid, dst_maamar_nid, edge_kind, is_inferred)` tuples for `graph_topology.json`.

    Bounded to `O(N)` (`<= max_edges_per_maamar` outgoing cross-year edges per maamar) so
    full 68-section `graph_topology.json` remains comfortably `< 350 KB` gzipped.
    """
    out: list[tuple[str, str, str, bool | None]] = []
    seen_pairs: set[tuple[str, str, str]] = set()
    out_counts: Counter[str] = Counter()

    for grp in matrix_doc.groups:
        for row in grp.rows:
            for edge in row.evolution_edges:
                if edge.relation == "self_ref":
                    continue  # already emitted as explicit `self_ref` edge in graph_topology
                ekind = "calendar_bridge" if edge.relation == "calendar_bridge" else "cross_year_evolution"
                pair_key = (edge.from_maamar_id, edge.to_maamar_id, ekind)
                if pair_key in seen_pairs:
                    continue
                if out_counts[edge.from_maamar_id] >= max_edges_per_maamar:
                    continue
                seen_pairs.add(pair_key)
                out_counts[edge.from_maamar_id] += 1
                is_inferred = None if edge.provenance == "blind_verified" else True
                out.append((f"maamar:{edge.from_maamar_id}", f"maamar:{edge.to_maamar_id}", ekind, is_inferred))

    return out
