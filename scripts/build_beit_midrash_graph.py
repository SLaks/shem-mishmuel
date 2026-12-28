#!/usr/bin/env python3
"""
Beit Midrash Knowledge Graph Builder (`data/indexes/graph.json`).

Pure 100% Python stdlib so `assemble_and_merge.py` and CI run anywhere cleanly.
Computes 5 cross-corpus scholarly layers across all assembled Maamar shards:
  1. `kushya_matrix`: Recurring opening questions & paradoxes grouped across years/parshiyot.
  2. `mashal_index`: Cross-maamar parables (meshalim) clustered by motif.
  3. `lineage_triads`: Rebbi-Talmid chains (Source Root -> Avnei Nezer -> Shem MiShmuel),
     preserving unavailable intermediary citations (`External:אבני נזר`) as well as parallels.
  4. `rare_pair_bridges`: Multi-source rare co-citation pairs enriched with shared DB passages.
  5. `halacha_bridge_graph`: Halachic-Aggadic conceptual bridges linking halachic texts & insights.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib import citation_graph as cg
from smlib.adaptive_patterns import load_compiled_adaptive_regex_from_disk
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics
from smlib.schemas import JsonObject
from smlib.io import atomic_write_json, open_sqlite
from collections.abc import Mapping
from smlib.graph_predicates import derive_maamar_typed_predicate_edges
from smlib.theme_generalizer import compute_parashah_conditioned_witness_pmi
from smlib.topic_matcher import match_mashal_motifs
from smlib.work_matcher import canonical_work_key, ref_aliases
from smlib.works_registry import get_works_registry

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
GRAPH_PATH = DATA_DIR / "indexes" / "graph.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

_NIKUD_RE = DIACRITICS_RE


def _get_mashal_trigger_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk("mashal_trigger_cues", learning_path=learning_path)


def _get_liturgical_non_mashal_re(learning_path: Path | None = None) -> re.Pattern[str]:
    return load_compiled_adaptive_regex_from_disk("liturgical_non_mashal_cues", learning_path=learning_path)


_MASHAL_TRIGGER_RE = _get_mashal_trigger_re()
_LITURGICAL_NON_MASHAL_RE = _get_liturgical_non_mashal_re()

_HALACHA_REF_PREFIXES = (
    "Mishneh Torah,",
    "Shulchan Arukh,",
    "Shulchan Aruch,",
    "Tur,",
    "Sefer Mitzvot Gadol",
    "Sefer HaIttur",
    "Sefer HaChinukh",
    "Minchat Chinukh",
    "Pnei Yehoshua",
    "Sha'agat Aryeh",
    "Avnei Nezer",
    "Eglei Tal",
)


def _slug_id(prefix: str, key: str) -> str:
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:24]
    return f"{prefix}-{slug}-{h}" if slug else f"{prefix}-{h}"


def _short_excerpt(text: str, pos: int = 0, width: int = 230) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= width:
        return clean
    start = max(0, pos - 40)
    if start > 0:
        sp = clean.find(" ", start)
        if 0 <= sp - start < 25:
            start = sp + 1
    end = min(len(clean), start + width)
    if end < len(clean):
        sp_end = clean.rfind(" ", start, end)
        if sp_end > start + width // 2:
            end = sp_end
    return clean[start:end].strip()


def _maamar_header(doc: dict[str, Any]) -> str:
    t = doc.get("title") or {}
    return (t.get("header_he") or t.get("dibur_hamatchil_he") or doc["maamar_id"]).strip()


_SUGYA_SUBCLUSTER_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "tumah",
        "טומאה הותרה או דחויה בציבור ופך השמן החתום",
        ("טומאה", "הותרה", "דחויה", "דחוי'", "טמאו", "שמנים", "בציבור"),
    ),
    ("kavah", "כבתה אין זקוק לה ופתילות ושמנים", ("כבתה", "זקוק", "פתילות", "הדלקה עושה", "להשתמש לאורה")),
    (
        "mosif",
        "מחלוקת בית שמאי ובית הלל: פוחת או מוסיף והולך",
        ("פוחת", "מוסיף והולך", "בית שמאי", "בית הלל", "מהדרין", "פרי החג"),
    ),
    (
        "kislev",
        "מאי חנוכה וקביעת הנס בכ״ה בכסלו והלל והודאה",
        ("כסלו", "אלול", "מאי חנוכה", "קבעום", "לשנה אחרת", "הלל והודאה"),
    ),
)


def _kushya_cluster_key(canon_ref: str, disp: str, q_text: str) -> tuple[str, str]:
    """Sub-cluster multi-sugya Talmud dafim (such as Shabbat 21a-21b) so distinct kushyos never collapse."""
    if canon_ref.startswith(("Shabbat 21a", "Shabbat 21b")):
        plain_q = strip_diacritics(q_text or "")
        for sub_slug, sub_lbl, kws in _SUGYA_SUBCLUSTER_RULES:
            if any(kw in plain_q for kw in kws):
                return f"{canon_ref}#{sub_slug}", f"{disp} — {sub_lbl}"
    return canon_ref, f"קושיות ועיונים סביב {disp}"


def _build_kushya_matrix(shard_docs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    by_anchor: dict[str, dict[str, Any]] = {}
    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}
        mavo = doc.get("mavo") or {}
        k_list = mavo.get("kushyos") or []
        q_summary = " | ".join(
            (k.get("question_he") or "").strip() for k in k_list[:2] if (k.get("question_he") or "").strip()
        )
        cits = doc.get("citations") or []

        open_cat_ref = next(
            (
                c.get("sefaria_ref", "")
                for c in cits
                if c.get("usage_role") == "opening_catalyst" and c.get("sefaria_ref")
            ),
            "",
        )
        seen_in_maamar: set[str] = set()
        reg_bmg = get_works_registry()
        for c in cits:
            if c.get("usage_role") not in ("kushya_target", "opening_catalyst", "resolved_contradiction"):
                continue
            sref = (c.get("sefaria_ref") or "").strip()
            disp = (c.get("display_ref_he") or sref).strip()
            if not sref or reg_bmg.is_external_ref(sref):
                continue
            canon_ref = min(ref_aliases(sref)) if ref_aliases(sref) else sref
            if canon_ref in seen_in_maamar:
                continue
            seen_in_maamar.add(canon_ref)
            s_idx = int(c.get("seg_index", 1))
            seg_txt = (segs_by_idx.get(s_idx) or {}).get("source_raw", "")
            k_exc = (
                q_summary or _short_excerpt(seg_txt, int(c.get("source_anchor", {}).get("char_start", 0)), 220) or disp
            )
            grp = by_anchor.setdefault(
                canon_ref,
                {
                    "base_ref": canon_ref,
                    "display_he": disp,
                    "label_he": f"קושיות ועיונים סביב {disp}",
                    "summaries": [],
                    "occurrences": [],
                },
            )
            if q_summary:
                grp["summaries"].append(q_summary)
            yr = doc.get("year") or {}
            grp["occurrences"].append(
                {
                    "maamar_id": mid,
                    "title_he": _maamar_header(doc),
                    "parsha_id": doc.get("section_id", ""),
                    "year_he": yr.get("hebrew", ""),
                    "year_num": int(yr.get("numeric") or 0),
                    "occasion_he": (doc.get("occasion") or {}).get("label_he", ""),
                    "seg_index": s_idx,
                    "kushya_excerpt_he": _short_excerpt(k_exc, 0, 320),
                    **({"opening_catalyst_ref": open_cat_ref} if open_cat_ref else {}),
                }
            )

    out: list[dict[str, Any]] = []
    expanded_groups: list[tuple[str, dict[str, Any]]] = []
    for sref, grp in by_anchor.items():
        occs_all = grp["occurrences"]
        if len(occs_all) < 2:
            continue
        if len(occs_all) >= 6 and sref.startswith(("Shabbat 21a", "Shabbat 21b")):
            sub_map: dict[str, dict[str, Any]] = {}
            for oc in occs_all:
                sub_k, sub_lbl = _kushya_cluster_key(sref, grp["display_he"], oc.get("kushya_excerpt_he", ""))
                s_grp = sub_map.setdefault(
                    sub_k,
                    {
                        "base_ref": sref,
                        "display_he": grp["display_he"],
                        "label_he": sub_lbl,
                        "summaries": [],
                        "occurrences": [],
                    },
                )
                s_grp["occurrences"].append(oc)
                if oc.get("kushya_excerpt_he"):
                    s_grp["summaries"].append(oc["kushya_excerpt_he"])
            valid_subs = [(sk, sg) for sk, sg in sub_map.items() if len(sg["occurrences"]) >= 2]
            if len(valid_subs) >= 2:
                expanded_groups.extend(valid_subs)
                continue
        expanded_groups.append((sref, grp))

    for cl_key, grp in expanded_groups:
        out.append(
            {
                "kushya_id": _slug_id("ksh", cl_key),
                "label_he": grp["label_he"],
                "anchor_refs": [{"sefaria_ref": grp["base_ref"], "display_he": grp["display_he"]}],
                "question_summary_he": (
                    _short_excerpt(grp["summaries"][0], 0, 260)
                    if grp["summaries"]
                    else f"מופיע ב-{len(grp['occurrences'])} מאמרים בשם משמואל."
                ),
                "occurrences": sorted(
                    grp["occurrences"], key=lambda o: (o["year_num"], o["parsha_id"], o["maamar_id"])
                ),
            }
        )
    out.sort(key=lambda k: (-len(k["occurrences"]), k["kushya_id"]))
    return out[:60]


def _classify_mashal_motif(plain_window: str) -> tuple[str, str, list[str]]:
    hits = match_mashal_motifs(plain_window)
    if hits:
        h0 = hits[0]
        return str(h0["motif_id"]), str(h0["title_he"]), list(h0.get("keywords_he") or ())
    hits_kw: list[str] = []
    for tok in re.findall(r"[\u05D0-\u05EA]{3,}", plain_window):
        if tok not in ("משל", "כמשל", "למשל", "כמו", "אלא", "הנה", "אמר", "שזה"):
            hits_kw.append(tok)
        if len(hits_kw) >= 4:
            break
    return "general_mashal", "משלים ודוגמאות בעבודת ה׳", hits_kw or ["משל"]


def _build_mashal_index(shard_docs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: dict[str, dict[str, Any]] = {}
    seen_occ: set[tuple[str, str, int]] = set()
    mashal_trigger_re = _get_mashal_trigger_re()
    liturgical_non_mashal_re = _get_liturgical_non_mashal_re()

    for mid, doc in sorted(shard_docs.items()):
        yr_he = (doc.get("year") or {}).get("hebrew", "")
        title_he = _maamar_header(doc)
        parsha_id = doc.get("section_id", "")

        for par in doc.get("parallels") or []:
            if par.get("relationship_type") != "shared_mashal":
                continue
            s_idx = int(par.get("seg_index", 1))
            exc = _short_excerpt(par.get("footnote_he") or par.get("target_excerpt_he") or "", 0, 220)
            m_key, m_title, kws = _classify_mashal_motif(_NIKUD_RE.sub("", exc))
            if (m_key, mid, s_idx) in seen_occ:
                continue
            seen_occ.add((m_key, mid, s_idx))
            c = clusters.setdefault(m_key, {"title_he": m_title, "keywords": set(), "occurrences": []})
            c["keywords"].update(kws)
            c["occurrences"].append(
                {
                    "maamar_id": mid,
                    "title_he": title_he,
                    "parsha_id": parsha_id,
                    "year_he": yr_he,
                    "seg_index": s_idx,
                    "excerpt_he": exc,
                    "parallel_target_ref": par.get("sefaria_ref", ""),
                }
            )

        for seg in doc.get("segments") or []:
            s_idx = int(seg["seg_index"])
            raw = seg.get("source_raw", "")
            plain = _NIKUD_RE.sub("", raw)
            for m in mashal_trigger_re.finditer(plain):
                win = plain[max(0, m.start() - 30) : min(len(plain), m.end() + 180)]
                if liturgical_non_mashal_re.search(win):
                    continue
                m_key, m_title, kws = _classify_mashal_motif(win)
                if (m_key, mid, s_idx) in seen_occ:
                    continue
                seen_occ.add((m_key, mid, s_idx))
                c = clusters.setdefault(m_key, {"title_he": m_title, "keywords": set(), "occurrences": []})
                c["keywords"].update(kws)
                c["occurrences"].append(
                    {
                        "maamar_id": mid,
                        "title_he": title_he,
                        "parsha_id": parsha_id,
                        "year_he": yr_he,
                        "seg_index": s_idx,
                        "excerpt_he": _short_excerpt(raw, m.start(), 220),
                    }
                )

    out: list[dict[str, Any]] = []
    for m_key, grp in sorted(clusters.items(), key=lambda kv: (-len(kv[1]["occurrences"]), kv[0])):
        if not grp["occurrences"]:
            continue
        out.append(
            {
                "mashal_id": _slug_id("msh", m_key),
                "motif_key": m_key,
                "title_he": grp["title_he"],
                "keywords_he": sorted(grp["keywords"])[:8],
                "occurrences": grp["occurrences"],
            }
        )
    return out


def annotate_mashal_nimshal_facets(
    mashal_index: list[dict[str, Any]],
    topics_doc: Any,
) -> list[dict[str, Any]]:
    """Attach majority `nimshal_facet_id` onto each mashal cluster using typed `TopicIndexDocument`."""
    from smlib.schemas import TopicIndexDocument

    typed = topics_doc if isinstance(topics_doc, TopicIndexDocument) else TopicIndexDocument.model_validate(topics_doc)
    maamar_facets: dict[str, list[str]] = {}
    for top in typed.topics:
        for occ in top.occurrences:
            maamar_facets.setdefault(occ.maamar_id, []).append(top.facet_id)
    for item in mashal_index:
        facet_counts: Counter[str] = Counter()
        for occ in item.get("occurrences") or ():
            mid = str(occ.get("maamar_id") or "")
            for fid in maamar_facets.get(mid, ()):
                facet_counts[fid] += 1
        if facet_counts:
            item["nimshal_facet_id"] = sorted(facet_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return mashal_index


def _par_to_triad_node(par: dict[str, Any]) -> dict[str, Any]:
    tw = par.get("target_work") or {}
    return {
        "parallel_id": par["parallel_id"],
        "source_text_available": True,
        "target_sefer_he": tw.get("sefer_he") or par.get("display_ref_he", ""),
        "author_he": tw.get("author_he", ""),
        "intellectual_stream": tw.get("intellectual_stream", "classic_chassidus"),
        "sefaria_ref": par["sefaria_ref"],
        "display_ref_he": par["display_ref_he"],
        "relationship_type": par.get("relationship_type", "parallel_synthesis"),
        "seg_index": int(par.get("seg_index", 1)),
        "one_line_note_he": (par.get("one_line_note_he") or _short_excerpt(par.get("footnote_he", ""), 0, 140)),
    }


def _is_pre_avnei_nezer_ancestor_parallel(par: dict[str, Any]) -> bool:
    """Verify chronological antecedence so contemporaries/juniors (e.g. Sefat Emet, b. 1847) never sit above Avnei Nezer (b. 1838)."""
    sref = str(par.get("sefaria_ref") or "").strip()
    tw = par.get("target_work") or {}
    sefer_he = str(tw.get("sefer_he") or par.get("display_ref_he") or "").strip()
    if sref.startswith(
        (
            "Sefat Emet",
            "Peri Tzadik",
            "Pri Tzadik",
            "Tzidkat HaTzadik",
            "Resisei Layla",
            "Divrei Soferim",
            "Mei HaShiloach, Volume II",
        )
    ) or any(k in sefer_he for k in ("שפת אמת", "פרי צדיק", "צדקת הצדיק", "רסיסי לילה", "שפתי צדיק")):
        return False
    reg = get_works_registry()
    w_ent = (
        reg.lookup_sefaria(sref, book_he=sefer_he)
        if not reg.is_external_ref(sref)
        else reg.lookup_external("", sref, work_he=sefer_he)
    )
    if w_ent is not None:
        eff_yr = w_ent.effective_era_year()
        if eff_yr is not None and eff_yr > 1875:
            return False
    return True


def _build_lineage_triads(shard_docs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    root_streams = {"kotzk_gur_peshischa", "izhbitz_radzin_lublin", "maharal", "classic_chassidus", "kabbalah_rishonim"}
    out: list[dict[str, Any]] = []

    for mid, doc in sorted(shard_docs.items()):
        pars = doc.get("parallels") or []
        roots = [
            _par_to_triad_node(p)
            for p in pars
            if (p.get("target_work") or {}).get("intellectual_stream") in root_streams
            and _is_pre_avnei_nezer_ancestor_parallel(p)
        ]
        avnei = [
            _par_to_triad_node(p)
            for p in pars
            if (p.get("target_work") or {}).get("intellectual_stream") == "sochatchov_avnei_nezer"
        ]

        # Preserve Avnei Nezer / Eglei Tal citations even when source text is unavailable!
        for cit in doc.get("citations") or []:
            disp = (cit.get("display_ref_he") or "").strip()
            sref = (cit.get("sefaria_ref") or "").strip()
            if any(
                k in disp or k in sref for k in ("אבני נזר", "אגלי טל", "Avnei Nezer", "Eglei Tal", 'אדמו"ר', 'אאמו"ר')
            ):
                avnei.append(
                    {
                        "citation_id": cit["citation_id"],
                        "source_text_available": bool(cit.get("source_text_available", True)),
                        "target_sefer_he": "אגלי טל"
                        if "אגלי טל" in disp or "Eglei Tal" in sref
                        else 'אבני נזר / כ"ק אאמו"ר',
                        "author_he": "רבי אברהם בורנשטיין מסוכטשוב",
                        "intellectual_stream": "sochatchov_avnei_nezer",
                        "sefaria_ref": sref or disp,
                        "display_ref_he": disp or sref,
                        "relationship_type": "lineage_root",
                        "seg_index": int(cit.get("seg_index", 1)),
                    }
                )

        if not roots or not avnei:
            continue

        shared: list[str] = []
        for p in pars:
            for sa in p.get("shared_anchors") or []:
                if sa not in shared:
                    shared.append(sa)
        if not shared:
            shared.extend(c["sefaria_ref"] for c in (doc.get("citations") or [])[:4] if c.get("sefaria_ref"))

        out.append(
            {
                "triad_id": _slug_id("trd", mid),
                "maamar_id": mid,
                "title_he": _maamar_header(doc),
                "parsha_id": doc.get("section_id", ""),
                "year_he": (doc.get("year") or {}).get("hebrew", ""),
                "root_nodes": roots[:4],
                "avnei_nezer_nodes": avnei[:4],
                "synthesis_summary_he": _short_excerpt(
                    (doc.get("mavo") or {}).get("core_yesod", {}).get("statement_he", ""), 0, 260
                ),
                "shared_anchors": shared[:6],
            }
        )
    return out


def _build_rare_pair_bridges(
    shard_docs: dict[str, dict[str, Any]],
    db_path: Path,
) -> list[dict[str, Any]]:
    anchor_df: Counter[str] = Counter()
    disp_for_ref: dict[str, str] = {}
    maamar_anchors: dict[str, dict[str, int]] = {}

    reg_rp = get_works_registry()
    for mid, doc in sorted(shard_docs.items()):
        m_refs: dict[str, int] = {}
        for c in doc.get("citations") or []:
            sref = (c.get("sefaria_ref") or "").strip()
            if not sref or reg_rp.is_external_ref(sref):
                continue
            disp_for_ref.setdefault(sref, c.get("display_ref_he") or sref)
            m_refs.setdefault(sref, int(c.get("seg_index", 1)))
        maamar_anchors[mid] = m_refs
        for r in m_refs:
            anchor_df[r] += 1

    n_docs = max(1, len(shard_docs))
    max_df = min(60, max(8, int(n_docs * 0.16)))
    eligible = {r for r, df in anchor_df.items() if 2 <= df <= max_df}

    pairs: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for mid, m_refs in maamar_anchors.items():
        cand_refs = sorted(r for r in m_refs if r in eligible)
        doc = shard_docs[mid]
        title_he = _maamar_header(doc)
        parsha_id = doc.get("section_id", "")
        yr_he = (doc.get("year") or {}).get("hebrew", "")
        for i in range(len(cand_refs)):
            for j in range(i + 1, len(cand_refs)):
                ra, rb = cand_refs[i], cand_refs[j]
                pairs[(ra, rb)].append(
                    {
                        "maamar_id": mid,
                        "title_he": title_he,
                        "parsha_id": parsha_id,
                        "year_he": yr_he,
                        "seg_index_a": m_refs[ra],
                        "seg_index_b": m_refs[rb],
                    }
                )

    pmi_map = compute_parashah_conditioned_witness_pmi(shard_docs)
    rare_list: list[tuple[float, float, int, tuple[str, str], list[dict[str, Any]]]] = []
    for (ra, rb), occs in pairs.items():
        if len(occs) < 2:
            continue
        idf_sc = math.log(1.0 + n_docs / anchor_df[ra]) + math.log(1.0 + n_docs / anchor_df[rb])
        pmi_vals = [
            0.5
            * (
                pmi_map.get((str(oc.get("parsha_id") or ""), ra), 1.5)
                + pmi_map.get((str(oc.get("parsha_id") or ""), rb), 1.5)
            )
            for oc in occs
        ]
        mean_pmi = (sum(pmi_vals) / len(pmi_vals)) if pmi_vals else 0.0
        blended_rank_sc = idf_sc + 0.35 * mean_pmi
        rare_list.append((blended_rank_sc, mean_pmi, len(occs), (ra, rb), occs))
    rare_list.sort(key=lambda t: (-t[2], -t[0], t[3]))
    top_pairs = rare_list[:50]

    def _collect_with_conn(con: sqlite3.Connection | None) -> list[dict[str, Any]]:
        has_ext_cocite = bool(
            con
            and con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_cocitations'").fetchone()
        )
        out: list[dict[str, Any]] = []
        for idf_sc, mean_pmi, _occ_n, (ra, rb), occs in top_pairs:
            ext_bridges: list[dict[str, Any]] = []
            if con is not None:
                for t_ref, bk_he, strm in con.execute(
                    """SELECT c1.target_ref, COALESCE(s.book_he, c1.target_ref), COALESCE(s.intellectual_stream, 'classic_chassidus')
                       FROM cocitations c1
                       JOIN cocitations c2 ON c1.target_ref = c2.target_ref
                       LEFT JOIN segments s ON s.sefaria_ref = c1.target_ref
                       WHERE c1.anchor_ref = ? AND c2.anchor_ref = ?
                       LIMIT 5""",
                    (ra, rb),
                ):
                    ext_bridges.append(
                        {
                            "target_ref": t_ref,
                            "target_work_he": bk_he or t_ref,
                            "target_stream": strm or "classic_chassidus",
                            "source_provider": "sefaria",
                            "relationship_note_he": f"מציין את שני המקורות יחד ({disp_for_ref[ra]} ו{disp_for_ref[rb]}).",
                        }
                    )
                if has_ext_cocite and len(ext_bridges) < 5:
                    for e_ref, whe, prov in con.execute(
                        """SELECT ec1.ext_ref, COALESCE(e.work_he, ec1.ext_ref), COALESCE(e.provider, 'otzaria')
                           FROM external_cocitations ec1
                           JOIN external_cocitations ec2 ON ec1.ext_ref = ec2.ext_ref
                           JOIN external_segments e ON e.ext_ref = ec1.ext_ref
                           WHERE ec1.anchor_ref = ? AND ec2.anchor_ref = ?
                           LIMIT 4""",
                        (ra, rb),
                    ):
                        ext_bridges.append(
                            {
                                "target_ref": e_ref,
                                "target_work_he": whe,
                                "target_stream": "sochatchov_avnei_nezer"
                                if "אבני נזר" in whe or "אגלי טל" in whe
                                else "lomdus_halacha",
                                "source_provider": prov,
                                "relationship_note_he": f"הקבלה בספרות הלומדות המקשרת בין {disp_for_ref[ra]} ל{disp_for_ref[rb]}.",
                            }
                        )

            out.append(
                {
                    "bridge_id": _slug_id("rpb", f"{ra}__{rb}"),
                    "ref_a": ra,
                    "display_a_he": disp_for_ref[ra],
                    "ref_b": rb,
                    "display_b_he": disp_for_ref[rb],
                    "pair_idf_score": round(idf_sc, 3),
                    "parashah_pmi_surprise": round(mean_pmi, 3),
                    "maamar_occurrences": occs,
                    "external_bridges": ext_bridges[:6],
                }
            )
        return out

    if db_path.exists():
        with open_sqlite(db_path, readonly=True) as con:
            return _collect_with_conn(con)
    return _collect_with_conn(None)


_HALACHA_CANONICAL_KEYS: frozenset[str] = frozenset(get_works_registry().get_halachic_work_ids()) | {
    "duties_of_the_heart"
}


def _is_halachic_citation(cit: dict[str, Any]) -> tuple[bool, str, str]:
    sref = (cit.get("sefaria_ref") or "").strip()
    disp = (cit.get("display_ref_he") or sref).strip()
    if sref.startswith("External:") and (
        cit.get("source_text_available") is False or "אבני נזר" in sref or "אבני נזר" in disp
    ):
        has_halachic_locus = any(
            loc in disp or loc in sref
            for loc in ("אורח חיים", 'או"ח', "יורה דעה", 'יו"ד', "אבן העזר", 'אה"ע', "חושן משפט", 'חו"מ', "סימן", "סי'")
        )
        if (
            not has_halachic_locus
            or "מסורת בית אבא" in disp
            or "אבי אדמו" in disp
            or cit.get("source_text_available") is False
        ):
            return False, "", ""
    cwk = canonical_work_key(disp or sref)
    if (
        sref.startswith(_HALACHA_REF_PREFIXES)
        or cwk in _HALACHA_CANONICAL_KEYS
        or any(
            k in disp
            for k in (
                'שו"ע',
                "שולחן ערוך",
                'רמב"ם',
                'סמ"ג',
                "אבני נזר",
                "אגלי טל",
                "שאגת אריה",
                "ספר העיטור",
                "פני יהושע",
            )
        )
    ):
        work_he = disp.split(",")[0].strip()
        stream = (
            "sochatchov_avnei_nezer"
            if cwk in ("avnei_nezer", "eglei_tal") or any(k in disp for k in ("אבני נזר", "אגלי טל"))
            else "lomdus_halacha"
        )
        return True, work_he, stream
    return False, "", ""


_BAVLI_EN_PREFIX_RE = re.compile(
    r"^(?:berakhot|shabbat|eruvin|pesachim|shekalim|yoma|sukkah|beitzah|rosh hashanah|taanit|megillah|"
    r"moed katan|chagigah|yevamot|ketubot|nedarim|nazir|sotah|gittin|kiddushin|bava kamma|bava metzia|"
    r"bava batra|sanhedrin|makkot|shevuot|avodah zarah|horayot|zevachim|menachot|chullin|bekhorot|"
    r"arakhin|temurah|keritot|meilah|tamid|niddah|mishnah|tosefta|jerusalem talmud|pirkei avot|avot derabbi natan)\b",
    re.IGNORECASE,
)
_RISHONIM_EN_PREFIX_RE = re.compile(
    r"^(?:tosafot|penei yehoshua|maharsha|chiddushei|ramban|rashba|ritva|rosh\b|ran\b|rif\b)",
    re.IGNORECASE,
)
_CODES_EN_PREFIX_RE = re.compile(
    r"^(?:shulchan arukh|beit yosef|tur\b|arukh hashulchan|mishnah berurah|sefer mitzvot gadol|bach\b|rama\b|taz\b|magen avraham)",
    re.IGNORECASE,
)
_TANACH_EN_PREFIX_RE = re.compile(
    r"^(?:genesis|exodus|leviticus|numbers|deuteronomy|psalms|proverbs|isaiah|jeremiah|ezekiel)\b",
    re.IGNORECASE,
)


def _classify_halacha_work_family(href: str, work_he: str, stream: str) -> str:
    """Deterministically group Halacha-bridge items into scannable work families."""
    from smlib.hebrew_ref_data import BAVLI_TRACTATES_HE

    ref_s = href.strip()
    low = ref_s.lower()
    if stream == "sochatchov_avnei_nezer" or "אבני נזר" in work_he or "אגלי טל" in work_he:
        return "avnei_nezer"
    if low.startswith(("mishneh torah", "rambam")) or 'רמב"ם' in work_he or "רמב״ם" in work_he:
        return "rambam"
    # Check Talmud / Mishnah BEFORE Rishonim prefixes so "Rosh Hashanah" never hits "rosh".
    if (
        _BAVLI_EN_PREFIX_RE.match(ref_s)
        or any(k in work_he for k in ("משנה ", "תוספתא", "ירושלמי", "פרקי אבות", "אבות דרבי נתן", "מסכת "))
        or any(work_he == tr or work_he.startswith(f"{tr} ") for tr in BAVLI_TRACTATES_HE.values())
    ):
        return "talmud_mishnah"
    if _CODES_EN_PREFIX_RE.match(ref_s) or (
        ("איטור" not in work_he and "עיטור" not in work_he)
        and any(
            k in work_he
            for k in ("שולחן ערוך", 'שו"ע', "בית יוסף", "ערוך השולחן", "משנה ברורה", 'סמ"ג', "סמ״ג", 'ב"ח', "הטור")
        )
    ):
        return "halacha_codes"
    if _RISHONIM_EN_PREFIX_RE.match(ref_s) or any(
        k in work_he for k in ("תוספות", "פני יהושע", 'מהרש"א', 'רמב"ן', 'רשב"א', 'ריטב"א', 'רא"ש')
    ):
        return "rishonim_commentary"
    if _TANACH_EN_PREFIX_RE.match(ref_s):
        return "tanach_midrash"
    return "other_halacha"


def _build_halacha_bridge_graph(shard_docs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    by_ref: dict[str, dict[str, Any]] = {}
    for mid, doc in sorted(shard_docs.items()):
        title_he = _maamar_header(doc)
        parsha_id = doc.get("section_id", "")
        yr_he = (doc.get("year") or {}).get("hebrew", "")
        yesod = (doc.get("mavo") or {}).get("core_yesod", {}).get("statement_he", "")
        segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments", [])}

        for par in doc.get("parallels") or []:
            tw = par.get("target_work") or {}
            strm = tw.get("intellectual_stream", "")
            if par.get("relationship_type") != "halachic_bridge" and strm not in (
                "lomdus_halacha",
                "sochatchov_avnei_nezer",
            ):
                continue
            href = par["sefaria_ref"]
            g = by_ref.setdefault(
                href,
                {
                    "display_he": par["display_ref_he"],
                    "work_he": tw.get("sefer_he") or par["display_ref_he"],
                    "stream": strm or "lomdus_halacha",
                    "occurrences": [],
                },
            )
            g["occurrences"].append(
                {
                    "maamar_id": mid,
                    "title_he": title_he,
                    "parsha_id": parsha_id,
                    "year_he": yr_he,
                    "seg_index": int(par.get("seg_index", 1)),
                    "source_type": "parallel",
                    "synthesis_excerpt_he": _short_excerpt(par.get("footnote_he") or yesod, 0, 220)
                    or par["display_ref_he"],
                    "parallel_id": par["parallel_id"],
                }
            )

        for cit in doc.get("citations") or []:
            is_hal, work_he, strm = _is_halachic_citation(cit)
            if not is_hal:
                continue
            href = (cit.get("sefaria_ref") or cit.get("display_ref_he") or "").strip()
            if not href:
                continue
            s_idx = int(cit.get("seg_index", 1))
            seg_txt = (segs_by_idx.get(s_idx) or {}).get("source_raw", "")
            g = by_ref.setdefault(
                href,
                {
                    "display_he": cit.get("display_ref_he") or href,
                    "work_he": work_he,
                    "stream": strm,
                    "occurrences": [],
                },
            )
            g["occurrences"].append(
                {
                    "maamar_id": mid,
                    "title_he": title_he,
                    "parsha_id": parsha_id,
                    "year_he": yr_he,
                    "seg_index": s_idx,
                    "source_type": "citation",
                    "synthesis_excerpt_he": _short_excerpt(
                        seg_txt, int(cit.get("source_anchor", {}).get("char_start", 0)), 220
                    )
                    or _short_excerpt(yesod, 0, 220)
                    or work_he,
                    "citation_id": cit["citation_id"],
                }
            )

    out: list[dict[str, Any]] = []
    for href, grp in sorted(by_ref.items(), key=lambda kv: (-len(kv[1]["occurrences"]), kv[0])):
        if not grp["occurrences"]:
            continue
        out.append(
            {
                "bridge_id": _slug_id("hlb", href),
                "halacha_ref": href,
                "halacha_display_he": grp["display_he"],
                "halacha_work_he": grp["work_he"],
                "halacha_work_family": _classify_halacha_work_family(href, str(grp["work_he"]), str(grp["stream"])),
                "halacha_stream": grp["stream"],
                "occurrences": grp["occurrences"],
            }
        )
    return out[:90]


def _build_beit_abba_echoes(
    shard_docs: dict[str, dict[str, Any]],
    db_path: Path,
) -> list[dict[str, Any]]:
    """Build layer 6 (`beit_abba_echoes`): repeated Father/Avnei Nezer teachings echoed across years & parshiyos."""
    if not db_path.exists():
        return []

    ref_to_shard_seg: dict[str, tuple[str, str, str, str, int, str]] = {}
    for mid, doc in shard_docs.items():
        title_he = _maamar_header(doc)
        pid = (doc.get("section_id") or (doc.get("parsha") or {}).get("id") or "").strip()
        yr_he = (doc.get("year") or {}).get("hebrew") or ""
        prov_ref = ((doc.get("provenance") or {}).get("sefaria_ref") or "").strip()
        for seg in doc.get("segments") or []:
            s_idx = int(seg.get("seg_index", 1))
            sref = (
                seg.get("sefaria_segment_ref") or seg.get("sefaria_ref") or (f"{prov_ref}:{s_idx}" if prov_ref else "")
            ).strip()
            if sref:
                ref_to_shard_seg[sref] = (mid, title_he, pid, yr_he, s_idx, seg.get("source_raw", ""))

    out: list[dict[str, Any]] = []
    if not db_path.exists():
        return []
    try:
        with open_sqlite(db_path, readonly=True) as con:
            tbl = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='beit_abba_echo_clusters'"
            ).fetchone()
            if not tbl:
                return []
            rows = con.execute(
                """
                SELECT cluster_id, representative_he, stems_json, member_count, parshiyos_count, members_json
                FROM beit_abba_echo_clusters
                ORDER BY parshiyos_count DESC, member_count DESC, cluster_id
                """
            ).fetchall()
    except sqlite3.Error:
        return []

    for cid, rep_he, stems_raw, m_cnt, p_cnt, mem_raw in rows:
        try:
            stems = json.loads(stems_raw or "[]")
            members = json.loads(mem_raw or "[]")
        except json.JSONDecodeError:
            continue
        occs: list[dict[str, Any]] = []
        seen_mid: set[str] = set()
        corpus_refs: list[dict[str, Any]] = []
        for m in members:
            uref = (m.get("unit_ref") or "").strip()
            corpus_refs.append(
                {
                    "unit_ref": uref,
                    "section_id": m.get("section_id") or "",
                    "section_title_he": m.get("section_title_he") or "",
                    "year_he": m.get("year_he") or "",
                    "cue_he": m.get("cue_he") or "",
                    "excerpt_he": m.get("span_he") or "",
                }
            )
            if uref in ref_to_shard_seg:
                mid, title_he, pid, yr_he, s_idx, _raw = ref_to_shard_seg[uref]
                if mid not in seen_mid:
                    seen_mid.add(mid)
                    occs.append(
                        {
                            "maamar_id": mid,
                            "title_he": title_he,
                            "parsha_id": pid,
                            "year_he": yr_he,
                            "seg_index": s_idx,
                            "cue_he": m.get("cue_he") or "",
                            "excerpt_he": m.get("span_he") or "",
                        }
                    )
        # Surface clusters relevant to assembled shards (or multi-parsha echoes >= 3 spans)
        if not occs and int(p_cnt or 1) < 2:
            continue
        out.append(
            {
                "cluster_id": cid,
                "cue_summary_he": rep_he,
                "shared_stems": stems,
                "corpus_spans_count": max(2, int(m_cnt or len(corpus_refs))),
                "parshiyos_count": max(1, int(p_cnt or 1)),
                "corpus_refs": corpus_refs,
                "occurrences": occs,
            }
        )
        if len(out) >= 120:
            break
    return out


def _build_citation_expounder_graph(
    shard_docs: dict[str, dict[str, Any]],
    citation_graph_path: Path | None,
) -> list[dict[str, Any]]:
    """Layer 7: Unify *Shem MiShmuel* occurrences and external expounders grouped by interpretive angle."""
    by_base: dict[str, dict[str, Any]] = {}

    for mid, doc in sorted(shard_docs.items()):
        hdr_he = str((doc.get("title") or {}).get("header_he") or mid)
        pid = str(doc.get("section_id") or "")
        yr_he = str((doc.get("year") or {}).get("hebrew") or "")
        for cit in doc.get("citations") or []:
            bref = str(cit.get("sefaria_ref") or "").strip()
            exps = list(cit.get("expounding_sources") or [])
            aid = str(cit.get("angle_id") or "")
            albl = str(cit.get("angle_label_he") or "")
            if not bref or (not exps and not aid):
                continue
            disp_he = str(cit.get("display_ref_he") or bref)
            entry = by_base.setdefault(
                bref,
                {"base_ref": bref, "display_he": disp_he, "angles": {}},
            )
            eff_lbl = albl or (exps[0].get("angle_label_he") if exps else "") or "כיוון כללי"
            eff_aid = aid or f"ang-{hashlib.sha1(eff_lbl.encode('utf-8')).hexdigest()[:8]}"
            ang = entry["angles"].setdefault(
                eff_aid,
                {
                    "angle_id": eff_aid,
                    "angle_label_he": eff_lbl,
                    "sm_occurrences": [],
                    "seen_sm": set(),
                    "external_expounders": {},
                },
            )
            si = int(cit.get("seg_index") or 1)
            sm_k = (mid, si)
            if sm_k not in ang["seen_sm"]:
                ang["seen_sm"].add(sm_k)
                ang["sm_occurrences"].append(
                    {
                        "maamar_id": mid,
                        "seg_index": si,
                        "citation_id": str(cit.get("citation_id") or ""),
                        "title_he": hdr_he,
                        "parsha_id": pid,
                        "year_he": yr_he,
                    }
                )
            for ex in exps:
                ex_ref = str(ex.get("sefaria_ref") or "").strip()
                ex_note = str(ex.get("one_line_note_he") or "").strip()
                if "Quoting Commentary" in ex_ref or (
                    not ex_note and ex.get("relationship_tier") != "primary_expounder"
                ):
                    continue
                if ex_ref and ex_ref not in ang["external_expounders"]:
                    ang["external_expounders"][ex_ref] = {
                        "sefaria_ref": ex_ref,
                        "display_he": str(ex.get("display_he") or ex_ref),
                        "sefaria_url": str(ex.get("sefaria_url") or ""),
                        "relationship_tier": str(ex.get("relationship_tier") or "primary_expounder"),
                        "one_line_note_he": str(ex.get("one_line_note_he") or eff_lbl),
                    }

    # Enrich with additional angle clusters persisted in citation_graph.sqlite via chunked bulk IN query (avoids N+1)
    eff_gp = cg.DEFAULT_GRAPH_DB_PATH if citation_graph_path is None else citation_graph_path
    if eff_gp.exists() and by_base:
        with cg.open_citation_graph(eff_gp, readonly=True) as gconn:
            brefs_sorted = sorted(by_base.keys())
            for start in range(0, len(brefs_sorted), 400):
                chunk = brefs_sorted[start : start + 400]
                placeholders = ",".join("?" for _ in chunk)
                rows_ag = gconn.execute(
                    f"""
                    SELECT e.base_ref, e.angle_id, e.related_ref, n.display_ref_he
                    FROM citation_graph_edges e
                    LEFT JOIN citation_graph_nodes n ON n.ref_key = e.related_ref
                    WHERE e.base_ref IN ({placeholders})
                      AND e.edge_kind = 'expounds_primary'
                    ORDER BY e.base_ref, e.related_ref
                    """,
                    chunk,
                ).fetchall()
                for bref_r, aid_r, rel_ref, disp_he in rows_ag:
                    entry = by_base.get(str(bref_r))
                    if not entry:
                        continue
                    aid = str(aid_r or "")
                    if aid not in entry["angles"]:
                        continue
                    ang = entry["angles"][aid]
                    er = str(rel_ref or "").strip()
                    if (
                        er
                        and "Quoting Commentary" not in er
                        and er not in ang["external_expounders"]
                        and not er.startswith("sm:")
                    ):
                        ang["external_expounders"][er] = {
                            "sefaria_ref": er,
                            "display_he": str(disp_he or er),
                            "sefaria_url": f"https://www.sefaria.org/{er.replace(' ', '_').replace(':', '.')}",
                            "relationship_tier": "parallel_drasha",
                            "one_line_note_he": str(ang["angle_label_he"]),
                        }

    out: list[dict[str, Any]] = []
    for bref, entry in sorted(by_base.items()):
        angles_list: list[dict[str, Any]] = []
        for ang in entry["angles"].values():
            exts = list(ang["external_expounders"].values())
            if not ang["sm_occurrences"] and not exts:
                continue
            angles_list.append(
                {
                    "angle_id": ang["angle_id"],
                    "angle_label_he": ang["angle_label_he"],
                    "sm_occurrences": ang["sm_occurrences"],
                    "external_expounders": exts,
                }
            )
        if angles_list:
            out.append(
                {
                    "base_ref": bref,
                    "display_he": entry["display_he"],
                    "angles": angles_list,
                }
            )
    return out


def build_graph(
    shard_docs: dict[str, dict[str, Any]],
    db_path: Path | None = None,
    out_path: Path | None = None,
    citation_graph_path: Path | None = None,
    themes_doc: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    eff_db_path = DB_PATH if db_path is None else db_path
    kushya_matrix = _build_kushya_matrix(shard_docs)
    mashal_index = _build_mashal_index(shard_docs)
    lineage_triads = _build_lineage_triads(shard_docs)
    rare_pair_bridges = _build_rare_pair_bridges(shard_docs, eff_db_path)
    halacha_bridge_graph = _build_halacha_bridge_graph(shard_docs)
    beit_abba_echoes = _build_beit_abba_echoes(shard_docs, eff_db_path)
    citation_expounder_graph = _build_citation_expounder_graph(shard_docs, citation_graph_path)
    _typed_edges, evo_links = derive_maamar_typed_predicate_edges(shard_docs, themes_doc=themes_doc)
    longitudinal_chains = [lnk.to_dict() for lnk in evo_links]

    doc: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stats": {
            "maamarim_indexed": len(shard_docs),
            "kushya_clusters": len(kushya_matrix),
            "mashal_clusters": len(mashal_index),
            "lineage_triads_count": len(lineage_triads),
            "rare_pair_bridges_count": len(rare_pair_bridges),
            "halacha_bridges_count": len(halacha_bridge_graph),
            "beit_abba_echoes_count": len(beit_abba_echoes),
            "citation_expounder_graph_count": len(citation_expounder_graph),
            "longitudinal_chains_count": len(longitudinal_chains),
        },
        "kushya_matrix": kushya_matrix,
        "mashal_index": mashal_index,
        "lineage_triads": lineage_triads,
        "rare_pair_bridges": rare_pair_bridges,
        "halacha_bridge_graph": halacha_bridge_graph,
        "beit_abba_echoes": beit_abba_echoes,
        "citation_expounder_graph": citation_expounder_graph,
        "longitudinal_chains": longitudinal_chains,
    }
    if out_path is not None:
        atomic_write_json(out_path, doc)
    return doc


GRAPH_PILLARS_SUBDIR = "graph_pillars"
GRAPH_PILLAR_NAMES: tuple[str, ...] = ("bridges", "meshalim", "lineage", "expounders", "echoes")


def build_graph_pillars_shards(graph_doc: Mapping[str, Any]) -> dict[str, JsonObject]:
    """Split a Beit Midrash graph document into per-study-goal pillar shards plus `manifest.json`."""
    schema_v = str(graph_doc.get("schema_version") or "1.0.0")
    gen_at = str(graph_doc.get("generated_at") or datetime.now(timezone.utc).isoformat())
    stats = dict(graph_doc.get("stats") or {})

    halacha = list(graph_doc.get("halacha_bridge_graph") or [])
    rare = list(graph_doc.get("rare_pair_bridges") or [])
    chains = list(graph_doc.get("longitudinal_chains") or [])
    kushya = list(graph_doc.get("kushya_matrix") or [])
    meshalim = list(graph_doc.get("mashal_index") or [])
    lineage = list(graph_doc.get("lineage_triads") or [])
    expounders = list(graph_doc.get("citation_expounder_graph") or [])
    echoes = list(graph_doc.get("beit_abba_echoes") or [])

    shards: dict[str, JsonObject] = {
        "bridges.json": {
            "schema_version": schema_v,
            "generated_at": gen_at,
            "pillar": "bridges",
            "halacha_bridge_graph": halacha,
            "rare_pair_bridges": rare,
            "longitudinal_chains": chains,
            "kushya_matrix": kushya,
        },
        "meshalim.json": {
            "schema_version": schema_v,
            "generated_at": gen_at,
            "pillar": "meshalim",
            "mashal_index": meshalim,
        },
        "lineage.json": {
            "schema_version": schema_v,
            "generated_at": gen_at,
            "pillar": "lineage",
            "lineage_triads": lineage,
        },
        "expounders.json": {
            "schema_version": schema_v,
            "generated_at": gen_at,
            "pillar": "expounders",
            "citation_expounder_graph": expounders,
        },
        "echoes.json": {
            "schema_version": schema_v,
            "generated_at": gen_at,
            "pillar": "echoes",
            "beit_abba_echoes": echoes,
        },
    }
    counts: dict[str, int] = {
        "bridges": len(halacha) + len(rare),
        "meshalim": len(meshalim),
        "lineage": len(lineage),
        "expounders": len(expounders),
        "echoes": len(echoes),
    }
    shards["manifest.json"] = {
        "schema_version": schema_v,
        "generated_at": gen_at,
        "stats": stats,
        "pillars": {
            name: {
                "path": f"data/indexes/{GRAPH_PILLARS_SUBDIR}/{name}.json",
                "count": counts[name],
            }
            for name in GRAPH_PILLAR_NAMES
        },
    }
    return shards


def main() -> int:
    ap = argparse.ArgumentParser(description="Build Beit Midrash Knowledge Graph (data/indexes/graph.json)")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--build", action="store_true", help="Build data/indexes/graph.json from current shards")
    grp.add_argument("--stats", action="store_true", help="Show current graph.json statistics")
    args = ap.parse_args()

    if args.stats:
        if not GRAPH_PATH.exists():
            print(f"Missing graph file: {GRAPH_PATH}")
            return 1
        g = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
        print(json.dumps(g.get("stats", {}), indent=2))
        return 0

    shards = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(SHARDS_DIR.rglob("*.json"))}
    themes_p = DATA_DIR / "themes.json"
    themes_raw = json.loads(themes_p.read_text(encoding="utf-8")) if themes_p.is_file() else None
    graph_doc = build_graph(shards, out_path=None, themes_doc=themes_raw if isinstance(themes_raw, dict) else None)
    from smlib.corpus_commit import build_graph_section_details, build_graph_topology, build_kushya_index
    from smlib.io import fast_loads
    from smlib.schemas import TopicIndexDocument

    idx_dir = GRAPH_PATH.parent
    topics_p = idx_dir / "topics.json"
    cm_p = idx_dir / "collective_motifs.json"
    topics_doc = fast_loads(topics_p.read_bytes()) if topics_p.is_file() else None
    if isinstance(topics_doc, dict):
        annotate_mashal_nimshal_facets(
            graph_doc["mashal_index"],
            TopicIndexDocument.model_validate(topics_doc),
        )
    atomic_write_json(GRAPH_PATH, graph_doc)
    pillars_dir = idx_dir / GRAPH_PILLARS_SUBDIR
    for p_fname, p_payload in build_graph_pillars_shards(graph_doc).items():
        atomic_write_json(pillars_dir / p_fname, p_payload)
    cm_doc = fast_loads(cm_p.read_bytes()) if cm_p.is_file() else None
    now_iso = str(graph_doc["generated_at"])
    topo = build_graph_topology(
        shards,
        topics_doc=topics_doc if isinstance(topics_doc, dict) else None,
        themes_doc=themes_raw if isinstance(themes_raw, dict) else None,
        collective_motifs_doc=cm_doc if isinstance(cm_doc, dict) else None,
        graph_doc=graph_doc,
        citation_graph_path=cg.DEFAULT_GRAPH_DB_PATH,
        generated_at=now_iso,
    )
    kushya_idx = build_kushya_index(
        shards,
        kushya_matrix=graph_doc.get("kushya_matrix") or [],
        generated_at=now_iso,
    )
    details = build_graph_section_details(shards, graph_doc=graph_doc, generated_at=now_iso)
    atomic_write_json(idx_dir / "graph_topology.json", topo.model_dump(mode="json", exclude_none=True), indent=2)
    atomic_write_json(idx_dir / "kushya_index.json", kushya_idx.model_dump(mode="json", exclude_none=True), indent=2)
    for sec_id, det in sorted(details.items()):
        atomic_write_json(
            idx_dir / "graph_details" / f"{sec_id}.json",
            det.model_dump(mode="json", exclude_none=True),
            indent=2,
        )
    print(
        f"Built {GRAPH_PATH} + sharded topology ({topo.stats.node_count} nodes, {topo.stats.edge_count} edges): "
        f"{json.dumps(graph_doc['stats'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
