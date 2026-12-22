"""Unified Topic, Concept & Mashal Matching, Clustering, and Sefaria Topic-Graph Expansion.

Pure Python stdlib. Consolidates topic normalization, Chassidic/Torah synonym expansion,
order-independent medoid-guarded topic clustering (`aliases_he`, `related_topic_ids`),
hybrid dense/lexical/synonym relatedness scoring, Mashal motif detection, and Sefaria
`topic_refs` / `topic_graph` expansion.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Iterable, Sequence

from .catalog import CANONICAL_CONCEPT_ROOTS, TOPIC_STOP_PREFIXES
from .hebrew_norm import (
    fold_final_letters,
    load_matching_lexicon,
    norm_quotes,
    norm_search_text,
    skeleton_vav_yod,
    strip_proclitics,
    tokenize_hebrew,
)
from .hebrew_text import strip_diacritics, trim_word_boundary
from .logging_utils import get_logger
from .work_matcher import expand_anchor_refs

log = get_logger("smlib.topic_matcher")

__all__ = [
    "TopicMatchConfig",
    "DEFAULT_TOPIC_CONFIG",
    "TopicSignature",
    "extract_topic_signature",
    "classify_avodah_sub_facet",
    "topic_similarity",
    "cluster_topics",
    "match_mashal_motifs",
    "expand_sefaria_topics_for_refs",
]

_AVODAH_SUB_FACET_CONCEPTS: tuple[tuple[str, tuple[tuple[str, ...], ...]], ...] = (
    (
        "avodah_galus_geulah",
        (
            ("גלות",),
            ("גאולה",),
            ("משיח",),
            ("ציון",),
            ("ירושלים",),
            ("אדום",),
            ("מצרים",),
            ("עמלק",),
            ("חירות", "חרות"),
        ),
    ),
    (
        "avodah_torah_mitzvot",
        (
            ("תורה",),
            ("מצווה", "מצוה", "מצוות", "מצות"),
            ("מזוזה",),
            ("ברית",),
            ("מילה",),
            ("תפילה", "תפלה"),
            ("קריאת",),
            ("ציצית",),
            ("תפילין",),
            ("שחיטה",),
            ("קדושה", "קידוש"),
            ("טומאה",),
            ("טהרה",),
        ),
    ),
    (
        "avodah_teshuvah_tikkun",
        (
            ("תשובה",),
            ("תיקון", "תקון"),
            ("חטא", "חטאים"),
            ("עבירה", "עברה"),
            ("ירידה",),
            ("כפרה",),
            ("סליחה",),
            ("שגגה",),
            ("יצר",),
            ("קליפה", "קליפות"),
            ("בירור",),
            ("נפילה",),
        ),
    ),
    (
        "avodah_emunah_bitachon",
        (
            ("אמונה",),
            ("ביטחון", "בטחון"),
            ("השתדלות",),
            ("השגחה",),
            ("טבע",),
            ("מסירות",),
            ("דביקות", "דבקות"),
            ("יראה",),
            ("אהבה",),
            ("תמימות",),
        ),
    ),
    (
        "avodah_middot_nefesh",
        (
            ("מוח", "מוחין"),
            ("מידות", "מדות", "מידה"),
            ("כעס",),
            ("גאווה", "גאוה"),
            ("ענווה", "ענוה"),
            ("שלווה", "שלוה"),
            ("שמחה",),
            ("עצב", "עצבות"),
            ("חכמה",),
            ("דעת",),
            ("שכל",),
            ("רצון",),
            ("נשמה", "נפשות", "נפש"),
            ("גוף",),
            ("צדיק", "צדיקים"),
        ),
    ),
)


def _norm_avodah_token(tok: str) -> str:
    return skeleton_vav_yod(fold_final_letters(strip_diacritics(tok).replace('"', "").replace("'", "")))


@lru_cache(maxsize=1)
def _compiled_avodah_sub_facet_concepts() -> tuple[tuple[str, tuple[frozenset[str], ...]], ...]:
    compiled: list[tuple[str, tuple[frozenset[str], ...]]] = []
    for sid, concept_groups in _AVODAH_SUB_FACET_CONCEPTS:
        norm_groups = tuple(
            frozenset(_norm_avodah_token(variant) for variant in grp if _norm_avodah_token(variant))
            for grp in concept_groups
        )
        compiled.append((sid, norm_groups))
    return tuple(compiled)


def classify_avodah_sub_facet(term_he: str, glossary_definition_he: str) -> str:
    """Deterministically bucket `avodas_hashem_and_nefesh` topics into balanced sub-facets.

    Uses precompiled, root-preserving token forms (no over-stemming, no substring
    matching, and proclitic stripping via `tokenize_hebrew(..., stem=False)`), counting
    each distinct concept at most once even when ktiv male/chaser spellings appear.
    """
    raw_toks = tokenize_hebrew(
        f"{term_he} {glossary_definition_he}",
        expand_abbr=True,
        stem=False,
        skeleton=False,
        aramaic=False,
        fold_finals=True,
        drop_stopwords=True,
    )
    tok_norms: set[str] = set()
    for t in raw_toks:
        nt = _norm_avodah_token(t)
        if not nt:
            continue
        tok_norms.add(nt)
        if len(nt) >= 4 and nt[0] in ("ו", "ה", "ב", "ל", "מ", "כ", "ש"):
            tok_norms.add(nt[1:])
        if len(nt) >= 5 and nt[0] == "ו" and nt[1] in ("ה", "ב", "ל", "מ", "כ", "ש"):
            tok_norms.add(nt[2:])

    best_id = "avodah_general"
    best_score = 0
    for sid, norm_groups in _compiled_avodah_sub_facet_concepts():
        score = sum(1 for grp in norm_groups if grp & tok_norms)
        if score > best_score or (score == best_score and score > 0 and sid < best_id):
            best_score = score
            best_id = sid
    return best_id


_VALID_FACETS = frozenset(
    {
        "yosf_and_shvatim",
        "ner_chanukah_and_yavan",
        "shabbos_and_zmanim",
        "avodas_hashem_and_nefesh",
        "metaphysics_and_briah",
        "halacha_and_lomdus",
    }
)


@dataclass(frozen=True)
class TopicMatchConfig:
    """Calibrated thresholds for high-precision topic clustering & hybrid relatedness."""

    merge_jaccard_min: float = 0.60
    merge_synonym_jaccard_min: float = 0.55
    merge_embed_cos_min: float = 0.85
    merge_embed_jaccard_min: float = 0.45
    related_embed_weight: float = 0.45
    related_lexical_weight: float = 0.35
    related_synonym_weight: float = 0.20
    related_cooccur_weight: float = 0.15
    related_max_count: int = 5
    related_min_score: float = 0.12


DEFAULT_TOPIC_CONFIG = TopicMatchConfig()


@dataclass(frozen=True)
class TopicSignature:
    canonical_roots: frozenset[str]
    title_stems: frozenset[str]
    glossary_stems: frozenset[str]
    normalized_title: str
    raw_title: str
    canon_he: str | None = None
    canon_facet: str | None = None


@lru_cache(maxsize=1)
def _compiled_topic_synonym_groups() -> tuple[tuple[str, str, frozenset[str], frozenset[str]], ...]:
    """Return `(canonical_key, canonical_he, norm_phrases, stem_phrases)` sorted cleanly."""
    lex = load_matching_lexicon()
    groups: list[tuple[str, str, frozenset[str], frozenset[str]]] = []
    for g in lex.get("topic_synonym_groups") or ():
        key = str(g.get("canonical_key") or "").strip()
        che = str(g.get("canonical_he") or "").strip()
        raw_terms = [str(t) for t in (g.get("terms") or ()) if t]
        norm_p = frozenset(
            norm_search_text(t, expand_abbr=True) for t in raw_terms if norm_search_text(t, expand_abbr=True)
        )
        stem_p: set[str] = set()
        for t in raw_terms:
            toks = tokenize_hebrew(
                t, expand_abbr=True, stem=True, skeleton=True, aramaic=False, fold_finals=True, drop_stopwords=True
            )
            if toks:
                stem_p.add(" ".join(toks))
        if key:
            groups.append((key, che, norm_p, frozenset(stem_p)))
    return tuple(groups)


def _norm_canon_phrase(text: str) -> str:
    """Normalize a phrase preserving stopwords & single vav/yod (`פריעה` != `פרעה`, `זאת חנוכה` intact)."""
    s = norm_quotes(strip_diacritics(text or "")).replace('"', "").replace("'", "").strip()
    s = re.sub(r"[\-–—.,;:!?()\[\]]+", " ", s)
    s = s.replace("וו", "ו").replace("יי", "י")
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=1)
def _compiled_canonical_roots() -> tuple[tuple[tuple[str, ...], str, str], ...]:
    rows: list[tuple[tuple[str, ...], str, str]] = []
    for req_subs, canon_he, canon_facet in CANONICAL_CONCEPT_ROOTS:
        norm_subs = tuple(_norm_canon_phrase(sub) for sub in req_subs if _norm_canon_phrase(sub))
        if norm_subs:
            rows.append((norm_subs, canon_he, canon_facet))
    return tuple(rows)


def extract_topic_signature(term_he: str, glossary_he: str = "") -> TopicSignature:
    """Compute a morphological + skeleton + synonym signature for any Hebrew topic title & glossary."""
    raw = strip_diacritics(term_he or "").strip()
    clean = norm_quotes(raw).replace('"', "").replace("'", "").strip()
    for pref in TOPIC_STOP_PREFIXES:
        if clean.startswith(pref) and len(clean) > len(pref) + 3:
            clean = clean[len(pref) :].strip()
            break

    norm_title = norm_search_text(clean, expand_abbr=True)
    clean_phrase = _norm_canon_phrase(clean)
    title_toks = tokenize_hebrew(
        clean,
        expand_abbr=True,
        stem=True,
        skeleton=True,
        aramaic=False,
        fold_finals=True,
        drop_stopwords=True,
        min_len=2,
    )
    title_stems = frozenset(title_toks)
    title_stem_str = " ".join(title_toks)

    gl_toks = tokenize_hebrew(
        glossary_he or "",
        expand_abbr=True,
        stem=True,
        skeleton=True,
        aramaic=False,
        fold_finals=True,
        drop_stopwords=True,
        min_len=2,
    )
    glossary_stems = frozenset(gl_toks)

    canon_he: str | None = None
    canon_facet: str | None = None
    canon_roots: set[str] = set()

    # Check CANONICAL_CONCEPT_ROOTS using normalized phrase substring matching (never dropping
    # stopwords like "זאת" from "זאת חנוכה" or conflating single-vowel letters like פריעה vs פרעה).
    padded_phrase = f" {clean_phrase} "
    for norm_subs, c_he, c_fac in _compiled_canonical_roots():
        if all((sub in clean_phrase if len(sub) >= 4 else f" {sub} " in padded_phrase) for sub in norm_subs):
            if canon_he is None:
                canon_he, canon_facet = c_he, c_fac
            canon_roots.add(c_he)

    # Check curated topic_synonym_groups against title + stems
    title_stem_set = title_stems
    for key, _c_he, norm_phrases, stem_phrases in _compiled_topic_synonym_groups():
        hit = False
        for np_str in norm_phrases:
            if np_str == norm_title or f" {np_str} " in f" {norm_title} ":
                hit = True
                break
        if not hit:
            for sp_str in stem_phrases:
                sp_parts = sp_str.split()
                if len(sp_parts) == 1 and sp_parts[0] in title_stem_set:
                    hit = True
                    break
                if len(sp_parts) >= 2 and (sp_str in title_stem_str or all(p in title_stem_set for p in sp_parts)):
                    hit = True
                    break
        if hit:
            canon_roots.add(key)

    normalized_title = fold_final_letters(skeleton_vav_yod(norm_title))
    return TopicSignature(
        canonical_roots=frozenset(canon_roots),
        title_stems=title_stems,
        glossary_stems=glossary_stems,
        normalized_title=" ".join(sorted(title_stems)) or normalized_title or clean,
        raw_title=raw,
        canon_he=canon_he,
        canon_facet=canon_facet,
    )


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / len(a | b)


def topic_similarity(
    sig_a: TopicSignature,
    sig_b: TopicSignature,
    *,
    embed_cos: float | None = None,
    config: TopicMatchConfig = DEFAULT_TOPIC_CONFIG,
) -> tuple[float, bool]:
    """Compute `(hybrid_similarity_score, should_merge)` with strict anti-overmerge guards."""
    st_a, st_b = sig_a.title_stems, sig_b.title_stems
    shared_stems = st_a & st_b
    n_shared = len(shared_stems)
    title_jac = _jaccard(st_a, st_b)

    gl_jac = _jaccard(sig_a.glossary_stems | st_a, sig_b.glossary_stems | st_b)
    syn_shared = sig_a.canonical_roots & sig_b.canonical_roots
    syn_jac = _jaccard(sig_a.canonical_roots, sig_b.canonical_roots)

    # High-precision merge decision (anti-overmerge guards prevent distinct sub-angles collapsing)
    should_merge = False
    if (
        (st_a and st_a == st_b)
        or (title_jac >= config.merge_jaccard_min and n_shared >= 2)
        or (
            syn_shared
            and syn_jac >= 0.50
            and title_jac >= config.merge_synonym_jaccard_min
            and (n_shared >= 3 or (n_shared >= 2 and abs(len(st_a) - len(st_b)) <= 1))
        )
        or (
            embed_cos is not None
            and embed_cos >= config.merge_embed_cos_min
            and title_jac >= config.merge_embed_jaccard_min
            and n_shared >= 2
        )
    ):
        should_merge = True

    if embed_cos is not None:
        score = (
            config.related_embed_weight * max(0.0, embed_cos)
            + config.related_lexical_weight * max(title_jac, 0.75 * gl_jac)
            + config.related_synonym_weight * syn_jac
        )
    else:
        total_w = config.related_lexical_weight + config.related_synonym_weight
        lex_w = config.related_lexical_weight / max(1e-6, total_w)
        syn_w = config.related_synonym_weight / max(1e-6, total_w)
        score = lex_w * max(title_jac, 0.75 * gl_jac) + syn_w * syn_jac

    return round(min(1.0, score), 4), should_merge


def _cosine_dot(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    na = math.sqrt(sum(a * a for a in vec_a))
    nb = math.sqrt(sum(b * b for b in vec_b))
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    if abs(na - 1.0) <= 1e-4 and abs(nb - 1.0) <= 1e-4:
        return float(dot)
    return float(dot / (na * nb))


def cluster_topics(
    topics_list: Sequence[dict[str, Any]],
    *,
    embed_fn: Callable[[list[str]], list[list[float]] | None] | None = None,
    config: TopicMatchConfig = DEFAULT_TOPIC_CONFIG,
) -> list[dict[str, Any]]:
    """Cluster synonymous/variant topics with order-independent medoid-guarded components.

    - Canonical sort before edge construction makes output invariant to input order.
    - Medoid guard rejects transitive chaining drift across unrelated sub-angles.
    - Populates `aliases_he` with merged variants, deduplicates per-maamar occurrences
      while preserving `audit_id`s, and recomputes surviving `related_topic_ids`.
    """
    if not topics_list:
        return []

    records: list[dict[str, Any]] = []
    for raw_t in topics_list:
        term = strip_diacritics(raw_t.get("term_he") or "").strip()
        if not term:
            continue
        gloss = strip_diacritics(raw_t.get("glossary_definition_he") or "").strip()
        sig = extract_topic_signature(term, gloss)
        facet = str(raw_t.get("facet_id") or raw_t.get("facet") or "avodas_hashem_and_nefesh")
        if sig.canon_facet and sig.canon_facet in _VALID_FACETS:
            facet = sig.canon_facet
        elif facet not in _VALID_FACETS:
            facet = "avodas_hashem_and_nefesh"
        occs = list(raw_t.get("occurrences") or [])
        records.append(
            {
                "raw": raw_t,
                "topic_id": str(raw_t.get("topic_id") or ""),
                "term_he": term,
                "orig_term_he": term,
                "aliases_he": [str(a) for a in (raw_t.get("aliases_he") or ()) if a],
                "glossary_definition_he": gloss,
                "facet_id": facet,
                "occurrences": occs,
                "sig": sig,
            }
        )

    # Canonical sort guarantees order-independence across runs
    records.sort(key=lambda r: (r["sig"].normalized_title, r["term_he"], r["topic_id"]))
    n = len(records)

    embeddings: list[list[float]] | None = None
    if embed_fn is not None:
        try:
            texts = [
                f"{r['term_he']} — {trim_word_boundary(r['glossary_definition_he'], 160)}".strip(" —") for r in records
            ]
            vecs = embed_fn(texts)
            if vecs is not None and len(vecs) == n:
                embeddings = vecs
        except Exception as exc:
            log.warning("Topic embed_fn failed (%s); falling back to lexical/synonym clustering.", exc)
            embeddings = None

    # Build merge adjacency list via inverted stem/root pre-filtering (O(N * avg_bucket))
    by_token: dict[str, list[int]] = defaultdict(list)
    by_norm_title: dict[str, list[int]] = defaultdict(list)
    for idx, rec in enumerate(records):
        sig: TopicSignature = rec["sig"]
        by_norm_title[sig.normalized_title].append(idx)
        for tok in sig.title_stems | sig.canonical_roots:
            by_token[tok].append(idx)

    adj: list[set[int]] = [set() for _ in range(n)]
    pair_sims: dict[tuple[int, int], float] = {}
    candidate_pairs: set[tuple[int, int]] = set()
    for idxs in by_norm_title.values():
        if len(idxs) >= 2:
            for pos_i in range(len(idxs)):
                a = idxs[pos_i]
                for pos_j in range(pos_i + 1, len(idxs)):
                    b = idxs[pos_j]
                    candidate_pairs.add((a, b) if a < b else (b, a))
    for idxs in by_token.values():
        if len(idxs) > 40:
            # Skip overly broad tokens (e.g., parsha names) to avoid quadratic blowup;
            # exact normalized-title matches are already paired via by_norm_title above.
            continue
        for pos_i in range(len(idxs)):
            a = idxs[pos_i]
            for pos_j in range(pos_i + 1, len(idxs)):
                b = idxs[pos_j]
                candidate_pairs.add((a, b) if a < b else (b, a))

    for a, b in candidate_pairs:
        ecos = _cosine_dot(embeddings[a], embeddings[b]) if embeddings is not None else None
        sim, merge_ok = topic_similarity(records[a]["sig"], records[b]["sig"], embed_cos=ecos, config=config)
        if sim > 0.0:
            pair_sims[(a, b)] = sim
        if merge_ok:
            adj[a].add(b)
            adj[b].add(a)

    # Connected components + medoid guard to prevent transitive drift
    visited = [False] * n
    final_groups: list[list[int]] = []
    for start in range(n):
        if visited[start]:
            continue
        comp: list[int] = []
        stack = [start]
        visited[start] = True
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    stack.append(nb)
        if len(comp) <= 2:
            final_groups.append(sorted(comp))
            continue

        # Select cluster medoid: highest (total_occurrences, edge_degree, shortest clean term)
        medoid = max(
            comp,
            key=lambda i: (len(records[i]["occurrences"]), len(adj[i] & set(comp)), -len(records[i]["orig_term_he"])),
        )
        kept_grp: list[int] = [medoid]
        rejected_outliers: list[int] = []
        for idx in comp:
            if idx == medoid:
                continue
            a, b = (medoid, idx) if medoid < idx else (idx, medoid)
            ecos = _cosine_dot(embeddings[a], embeddings[b]) if embeddings is not None else None
            _sim, ok_med = topic_similarity(records[medoid]["sig"], records[idx]["sig"], embed_cos=ecos, config=config)
            if ok_med:
                kept_grp.append(idx)
            else:
                rejected_outliers.append(idx)
        final_groups.append(sorted(kept_grp))
        final_groups.extend([out_i] for out_i in sorted(rejected_outliers))

    # Assemble clustered topic objects (preserving prior valid IDs even when mixed with brand-new topics)
    reserved_ids: set[str] = {r["topic_id"] for r in records if re.match(r"^[a-z0-9-]+$", r["topic_id"])}
    clusters: list[dict[str, Any]] = []
    cluster_sigs: list[TopicSignature] = []
    cluster_vecs: list[list[float] | None] = []
    used_ids: set[str] = set()
    next_seq = 1

    for grp in final_groups:
        # Canonical representative: highest occ count, then cleanest concise title
        rep_idx = max(
            grp,
            key=lambda i: (len(records[i]["occurrences"]), -len(records[i]["term_he"]), records[i]["topic_id"]),
        )
        rep = records[rep_idx]
        tid = ""
        if re.match(r"^[a-z0-9-]+$", rep["topic_id"]) and rep["topic_id"] not in used_ids:
            tid = rep["topic_id"]
        else:
            for cand_i in sorted(grp, key=lambda i: (-len(records[i]["occurrences"]), records[i]["topic_id"])):
                cand_tid = records[cand_i]["topic_id"]
                if re.match(r"^[a-z0-9-]+$", cand_tid) and cand_tid not in used_ids:
                    tid = cand_tid
                    break
        if not tid:
            while f"top-{next_seq:04d}" in used_ids or f"top-{next_seq:04d}" in reserved_ids:
                next_seq += 1
            tid = f"top-{next_seq:04d}"
            next_seq += 1
        used_ids.add(tid)

        canonical_title = rep["term_he"]
        aliases_set: set[str] = set()
        for i in grp:
            for cand_al in [records[i]["orig_term_he"], records[i]["term_he"]] + records[i]["aliases_he"]:
                ca = strip_diacritics(cand_al).strip()
                if ca and ca != canonical_title:
                    aliases_set.add(ca)

        best_glossary = (
            max(
                (records[i]["glossary_definition_he"] for i in grp),
                key=lambda g: (len(g), g),
            )
            or canonical_title
        )

        # Deduplicate occurrences per maamar_id while unioning seg_indices & keeping best centrality/audit
        centrality_rank = {"primary_axis": 3, "core_mechanism": 2, "supporting_motif": 1}
        occ_by_mid: dict[str, dict[str, Any]] = {}
        for i in grp:
            for occ in records[i]["occurrences"]:
                mid = str(occ.get("maamar_id") or "")
                if not mid:
                    continue
                s_idxs = sorted({int(x) for x in (occ.get("seg_indices") or [1])}) or [1]
                cent = str(occ.get("centrality") or "primary_axis")
                ang = str(occ.get("angle_summary_he") or canonical_title)
                aid = str(occ.get("audit_id") or "")
                if mid not in occ_by_mid:
                    occ_by_mid[mid] = {
                        "maamar_id": mid,
                        "seg_indices": s_idxs,
                        "centrality": cent,
                        "angle_summary_he": ang,
                        "audit_id": aid,
                    }
                else:
                    cur = occ_by_mid[mid]
                    cur["seg_indices"] = sorted(set(cur["seg_indices"]) | set(s_idxs))
                    if centrality_rank.get(cent, 0) > centrality_rank.get(cur["centrality"], 0):
                        cur["centrality"] = cent
                    if len(ang) > len(cur["angle_summary_he"]):
                        cur["angle_summary_he"] = ang
                    if not cur["audit_id"] and aid:
                        cur["audit_id"] = aid

        sorted_occs = sorted(occ_by_mid.values(), key=lambda o: (o["maamar_id"], o["seg_indices"][0]))
        obj: dict[str, Any] = {
            "topic_id": tid,
            "facet_id": rep["facet_id"],
            "term_he": canonical_title,
            "glossary_definition_he": best_glossary,
            "related_topic_ids": [],
            "occurrences": sorted_occs,
        }
        if rep["facet_id"] == "avodas_hashem_and_nefesh":
            obj["sub_facet_id"] = classify_avodah_sub_facet(canonical_title, best_glossary)
        if aliases_set:
            obj["aliases_he"] = sorted(aliases_set)
        clusters.append(obj)
        cluster_sigs.append(
            extract_topic_signature(canonical_title + " " + " ".join(sorted(aliases_set)), best_glossary)
        )
        cluster_vecs.append(embeddings[rep_idx] if embeddings is not None else None)

    # Sort final clusters consistently (occurrence count desc, topic_id asc) before computing related_topic_ids
    order_idxs = sorted(range(len(clusters)), key=lambda i: (-len(clusters[i]["occurrences"]), clusters[i]["topic_id"]))
    clusters = [clusters[i] for i in order_idxs]
    cluster_sigs = [cluster_sigs[i] for i in order_idxs]
    cluster_vecs = [cluster_vecs[i] for i in order_idxs]

    # Compute hybrid `related_topic_ids` using maamar co-occurrence + lexical + synonym + dense embeddings.
    # Pre-bucket clusters by shared stems/roots/maamarim so pairs with zero overlap bypass O(C^2) similarity calls.
    mid_to_cidxs: dict[str, list[int]] = defaultdict(list)
    rel_stem_postings: dict[str, list[int]] = defaultdict(list)
    rel_root_postings: dict[str, list[int]] = defaultdict(list)
    has_vecs = any(v is not None for v in cluster_vecs)
    min_embed_only = (config.related_min_score - 0.04) / max(1e-6, config.related_embed_weight)
    for c_i, cl in enumerate(clusters):
        for occ in cl["occurrences"]:
            mid_to_cidxs[occ["maamar_id"]].append(c_i)
        sig_c = cluster_sigs[c_i]
        for st in sig_c.title_stems | sig_c.glossary_stems:
            rel_stem_postings[st].append(c_i)
        for rt in sig_c.canonical_roots:
            rel_root_postings[rt].append(c_i)

    vec_indices = [i for i, v in enumerate(cluster_vecs) if v is not None] if has_vecs else []
    # Precompute dense neighbor candidates via vectorized NumPy matmul (avoids O(C^2) pure-Python 768-d dot loops)
    dense_neighbors: dict[int, dict[int, float]] = defaultdict(dict)
    if len(vec_indices) >= 2:
        try:
            import numpy as np

            mat = np.asarray([cluster_vecs[i] for i in vec_indices], dtype=np.float32)
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            norms = np.where(norms > 1e-8, norms, 1.0)
            mat /= norms
            chunk_sz = 256
            n_v = mat.shape[0]
            for r0 in range(0, n_v, chunk_sz):
                r1 = min(n_v, r0 + chunk_sz)
                sims = mat[r0:r1] @ mat.T
                hits = np.argwhere(sims >= min_embed_only)
                for local_r, col_c in hits:
                    gi = r0 + int(local_r)
                    gj = int(col_c)
                    if gi == gj:
                        continue
                    ci = vec_indices[gi]
                    cj = vec_indices[gj]
                    dense_neighbors[ci][cj] = float(sims[local_r, gj])
        except ImportError:
            for ci in vec_indices:
                va = cluster_vecs[ci]
                if va is None:
                    continue
                for cj in vec_indices:
                    vb = cluster_vecs[cj]
                    if ci != cj and vb is not None:
                        dense_neighbors[ci][cj] = _cosine_dot(va, vb)

    base_sim_cache: dict[tuple[int, int], float] = {}
    for c_i, cl in enumerate(clusters):
        v_a = cluster_vecs[c_i]
        sig_a = cluster_sigs[c_i]
        cand_others: set[int] = set()
        for occ in cl["occurrences"]:
            cand_others.update(mid_to_cidxs[occ["maamar_id"]])
        for st in sig_a.title_stems | sig_a.glossary_stems:
            post = rel_stem_postings[st]
            if len(post) <= 40:
                cand_others.update(post)
        for rt in sig_a.canonical_roots:
            cand_others.update(rel_root_postings[rt])
        if c_i in dense_neighbors:
            cand_others.update(dense_neighbors[c_i].keys())
        cand_others.discard(c_i)

        co_scores: Counter[int] = Counter()
        for occ in cl["occurrences"]:
            for other_i in mid_to_cidxs[occ["maamar_id"]]:
                if other_i != c_i:
                    co_scores[other_i] += 1

        scored_rels: list[tuple[float, str]] = []
        for o_i in cand_others:
            o_cl = clusters[o_i]
            pair_k = (c_i, o_i) if c_i < o_i else (o_i, c_i)
            base_sim = base_sim_cache.get(pair_k)
            if base_sim is None:
                v_b = cluster_vecs[o_i]
                ecos: float | None = dense_neighbors.get(c_i, {}).get(o_i)
                if ecos is None and v_a is not None and v_b is not None:
                    ecos = _cosine_dot(v_a, v_b)
                if ecos is not None and ecos < min_embed_only and co_scores[o_i] == 0:
                    sig_b = cluster_sigs[o_i]
                    if not (sig_a.canonical_roots & sig_b.canonical_roots) and not (
                        (sig_a.title_stems | sig_a.glossary_stems) & (sig_b.title_stems | sig_b.glossary_stems)
                    ):
                        base_sim_cache[pair_k] = 0.0
                        continue
                base_sim, _ = topic_similarity(sig_a, cluster_sigs[o_i], embed_cos=ecos, config=config)
                base_sim_cache[pair_k] = base_sim
            co_boost = config.related_cooccur_weight * min(1.0, co_scores[o_i] / 2.0)
            tot = base_sim + co_boost
            if cl["facet_id"] == o_cl["facet_id"] and tot > 0:
                tot += 0.04
            if tot >= config.related_min_score:
                scored_rels.append((tot, o_cl["topic_id"]))
        scored_rels.sort(key=lambda x: (-x[0], x[1]))
        cl["related_topic_ids"] = [tid for _sc, tid in scored_rels[: config.related_max_count]]

    return clusters


def _norm_mashal_lemma_token(tok: str, *, word_idx: int = 0) -> str:
    """Normalize a motif dictionary token WITHOUT stripping leading root letters (e.g. ה in היכל, ל in לבנה, מ in מבול)."""
    folded = fold_final_letters(
        strip_diacritics(tok).replace('"', "").replace("'", "").replace("״", "").replace("׳", "")
    )
    if len(folded) >= 3 and folded.startswith("ה") and (word_idx > 0 or folded == "המלכ"):
        folded = folded[1:]
    for suf in ("ים", "ות"):
        if len(folded) >= 5 and folded.endswith(suf):
            folded = folded[: -len(suf)]
            break
    skel = skeleton_vav_yod(folded)
    return skel if len(skel) >= 2 else folded


def _expand_mashal_text_tokens(text: str) -> frozenset[str]:
    """Generate root-preserving proclitic-stripped token variants from an input mashal passage via `hebrew_norm`."""
    raw_toks = tokenize_hebrew(
        text,
        expand_abbr=True,
        stem=False,
        skeleton=False,
        aramaic=False,
        fold_finals=True,
        drop_stopwords=True,
    )
    out: set[str] = set()
    for t in raw_toks:
        clean = fold_final_letters(
            strip_diacritics(t).replace('"', "").replace("'", "").replace("״", "").replace("׳", "")
        )
        if not clean:
            continue
        p1 = fold_final_letters(strip_proclitics(clean, max_strip=1, min_stem_len=3))
        p2 = fold_final_letters(strip_proclitics(clean, max_strip=2, min_stem_len=3))
        for cand in {clean, p1, p2}:
            if not cand:
                continue
            out.add(skeleton_vav_yod(cand))
            for suf in ("ים", "ות", "יהם", "יהן"):
                if len(cand) >= 3 + len(suf) and cand.endswith(suf):
                    out.add(skeleton_vav_yod(cand[: -len(suf)]))
    return frozenset(x for x in out if x)


@lru_cache(maxsize=1)
def _compiled_mashal_motifs() -> tuple[
    tuple[str, str, tuple[str, ...], frozenset[str], dict[str, frozenset[str]]], ...
]:
    lex = load_matching_lexicon()
    out: list[tuple[str, str, tuple[str, ...], frozenset[str], dict[str, frozenset[str]]]] = []
    for item in lex.get("mashal_motifs") or ():
        mid = str(item.get("motif_id") or "")
        title = str(item.get("title_he") or "")
        raw_kws = tuple(str(k) for k in (item.get("keywords_he") or ()) if k)
        norm_kws = frozenset(
            norm_search_text(k, expand_abbr=True) for k in raw_kws if norm_search_text(k, expand_abbr=True)
        )
        stem_kws: dict[str, frozenset[str]] = {}
        for k in raw_kws:
            raw_parts = tokenize_hebrew(
                k, expand_abbr=True, stem=False, skeleton=False, fold_finals=True, drop_stopwords=True
            )
            toks = frozenset(
                norm_tok for idx, p in enumerate(raw_parts) if (norm_tok := _norm_mashal_lemma_token(p, word_idx=idx))
            )
            if toks:
                stem_kws[k] = toks
        if mid:
            out.append((mid, title, raw_kws, norm_kws, stem_kws))
    return tuple(out)


def match_mashal_motifs(text: str) -> list[dict[str, Any]]:
    """Match a mashal text window against curated motifs using root-preserving lemma & phrase forms."""
    plain = norm_search_text(text, expand_abbr=True)
    if not plain:
        return []
    plain_padded = f" {plain} "
    text_stems = _expand_mashal_text_tokens(text)
    matches: list[dict[str, Any]] = []
    for mid, title, raw_kws, norm_kws, stem_kws in _compiled_mashal_motifs():
        matched = False
        for nkw in norm_kws:
            if f" {nkw} " in plain_padded:
                matched = True
                break
        if not matched and text_stems:
            for k_stems in stem_kws.values():
                if k_stems.issubset(text_stems):
                    matched = True
                    break
        if matched:
            matches.append(
                {
                    "motif_id": mid,
                    "title_he": title,
                    "keywords_he": list(raw_kws),
                }
            )
    return matches


def expand_sefaria_topics_for_refs(
    con: sqlite3.Connection,
    refs: Iterable[str],
    *,
    max_seed_topics: int = 20,
    max_expanded_topics: int = 28,
) -> list[str]:
    """Expand cited refs into Sefaria `topic_refs` slugs (+ top weighted 1-hop `topic_graph` neighbors)."""
    has_tr = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='topic_refs'").fetchone()
    if not has_tr:
        return []
    expanded_refs = sorted(expand_anchor_refs(refs))
    if not expanded_refs:
        return []

    topics: list[str] = []
    seen_topics: set[str] = set()
    # Chunk query parameters conservatively well below SQLite's 999 variable limit
    for idx in range(0, min(len(expanded_refs), 120), 60):
        chunk = expanded_refs[idx : idx + 60]
        ph = ",".join("?" for _ in chunk)
        try:
            rows = con.execute(
                f"SELECT DISTINCT topic_slug FROM topic_refs WHERE ref IN ({ph}) LIMIT ?",
                tuple(chunk) + (max_seed_topics,),
            ).fetchall()
            for (slug,) in rows:
                if slug and slug not in seen_topics:
                    seen_topics.add(slug)
                    topics.append(slug)
        except sqlite3.OperationalError:
            break
    if not topics:
        return []

    has_tg = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='topic_graph'").fetchone()
    if has_tg and len(topics) < max_expanded_topics:
        seeds = topics[: min(12, len(topics))]
        t_ph = ",".join("?" for _ in seeds)
        try:
            rel_rows = con.execute(
                f"SELECT to_topic FROM topic_graph WHERE from_topic IN ({t_ph}) ORDER BY to_topic ASC LIMIT ?",
                tuple(seeds) + (max_expanded_topics - len(topics),),
            ).fetchall()
            for (rt,) in rel_rows:
                if rt and rt not in seen_topics:
                    seen_topics.add(rt)
                    topics.append(rt)
        except sqlite3.OperationalError:
            pass
    return topics[:max_expanded_topics]
