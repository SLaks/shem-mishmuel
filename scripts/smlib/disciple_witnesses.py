"""Oral-Master -> Disciple-Witness Resolution (`scripts/smlib/disciple_witnesses.py`).

Pure `smlib` module (zero upward `scripts/*.py` imports). Resolves teachings attributed
to Chassidic masters whose oral Torah is largely undigitized on Sefaria (e.g. Chidushei
HaRim of Gur, Rebbe of Kotzk, Rebbe Simcha Bunim of Peshischa) to printed disciple-witness
passages in `sefaria.sqlite` (e.g. `Sefat Emet` citing `מאא"ז מו"ר זצלה"ה`), backed by:
  1. Declarative `disciple_witness_rules` in `local_db/authority_cues_registry.json`,
  2. BM25-ranked FTS5 retrieval + explicit attribution-marker verification + core-stem overlap,
  3. Adaptive learning (`core_citation.learned_disciple_witnesses` in `AdaptiveLearningStore`).
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from .adaptive_learning import AdaptiveLearningStore
from .citation_matcher import extract_query_terms_for_fts
from .hebrew_norm import (
    STOPWORDS_HE,
    center_excerpt,
    core_hebrew_stem,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
)
from .hebrew_text import trim_word_boundary
from .io import fast_loads, get_segments_schema_meta, sql_prefix_range
from .schemas import DiscipleWitnessMatch, DiscipleWitnessRule

__all__ = [
    "DEFAULT_REGISTRY_PATH",
    "clear_disciple_rules_cache",
    "load_disciple_witness_rules",
    "detect_oral_master_rule",
    "is_registered_disciple_witness_for_window",
    "make_disciple_witness_key",
    "find_disciple_witness_matches",
    "record_disciple_witness_learning",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"

_HONORIFIC_STOPS: frozenset[str] = frozenset(
    {
        "זצללה",
        "זצלה",
        "זצל",
        "אדמור",
        "אדומור",
        "הגהק",
        "הק",
        "הגיד",
        "אמר",
        "שמעתי",
        "שם",
        "גור",
        "קאצק",
        "קוצק",
        "פרשיסחא",
        "פשיסחא",
        "פסוק",
        "היינו",
        "פירוש",
        "עכד",
        "עכתד",
        "עכל",
        "ענין",
        "לא",
        "כל",
        "עוד",
        "יוכלו",
        "זה",
    }
)

_RULES_CACHE: dict[tuple[str, int], tuple[DiscipleWitnessRule, ...]] = {}


def clear_disciple_rules_cache() -> None:
    """Clear cached `disciple_witness_rules` (e.g., in tests)."""
    _RULES_CACHE.clear()


def load_disciple_witness_rules(registry_path: Path | None = None) -> tuple[DiscipleWitnessRule, ...]:
    """Load `disciple_witness_rules` from `authority_cues_registry.json` (`mtime_ns`-cached)."""
    rp = (Path(registry_path) if registry_path is not None else DEFAULT_REGISTRY_PATH).resolve()
    mtime = rp.stat().st_mtime_ns if rp.is_file() else -1
    ck = (str(rp), mtime)
    cached = _RULES_CACHE.get(ck)
    if cached is not None:
        return cached
    if not rp.is_file():
        return ()
    doc = fast_loads(rp.read_text(encoding="utf-8"))
    rules: list[DiscipleWitnessRule] = []
    for raw_r in doc.get("disciple_witness_rules") or []:
        if not isinstance(raw_r, dict):
            continue
        rules.append(DiscipleWitnessRule.model_validate(raw_r))
    out = tuple(rules)
    _RULES_CACHE.clear()
    _RULES_CACHE[ck] = out
    return out


def detect_oral_master_rule(
    clause_he: str,
    *,
    registry_path: Path | None = None,
) -> DiscipleWitnessRule | None:
    """Return the first `DiscipleWitnessRule` whose prefix-free aliases match `clause_he`."""
    txt = norm_quotes(clause_he or "")
    if not txt:
        return None
    toks = [t.strip(".,;:?!()[]”’“‘ ") for t in txt.split() if t.strip(".,;:?!()[]”’“‘ ")]
    rules = load_disciple_witness_rules(registry_path)
    for rule in rules:
        if not rule.aliases_he:
            continue
        single_aliases = [a for a in rule.aliases_he if " " not in a]
        multi_aliases = [a for a in rule.aliases_he if " " in a]
        if any(ma in txt for ma in multi_aliases):
            return rule
        if single_aliases and any(matches_with_proclitics(tok, single_aliases) for tok in toks):
            return rule
    return None


def is_registered_disciple_witness_for_window(
    sefaria_ref: str,
    window_he: str,
    *,
    registry_path: Path | None = None,
) -> bool:
    """Return True iff `sefaria_ref` is a registered printed disciple witness for an oral master named in `window_he`."""
    sref = (sefaria_ref or "").strip()
    if not sref or not window_he:
        return False
    rule = detect_oral_master_rule(window_he, registry_path=registry_path)
    if rule is None:
        return False
    return any(sref.startswith(pref.rstrip("%")) for pref in rule.disciple_sefaria_prefixes if pref.rstrip("%"))


def _is_honorific_stop(term: str) -> bool:
    return term in STOPWORDS_HE or matches_with_proclitics(term, _HONORIFIC_STOPS)


def _extract_distinctive_stems(text_he: str) -> list[str]:
    terms = extract_query_terms_for_fts(text_he)
    out: list[str] = []
    seen: set[str] = set()
    for t in terms:
        if len(t) < 3 or _is_honorific_stop(t):
            continue
        st = core_hebrew_stem(t)
        if len(st) >= 3 and not _is_honorific_stop(st) and st not in seen:
            seen.add(st)
            out.append(st)
    return out


def make_disciple_witness_key(master_id: str, clause_he: str) -> str:
    """Build a compact canonical learning key `(master_id|top_sorted_core_stems)`."""
    stems = sorted(_extract_distinctive_stems(clause_he))[:5]
    return f"{master_id}|{'+'.join(stems)}"


def record_disciple_witness_learning(
    store: AdaptiveLearningStore,
    *,
    master_id: str,
    clause_he: str,
    sefaria_ref: str,
    he_ref: str,
    source_id: str,
    run_id: str = "disciple_witness",
) -> None:
    """Record a verified oral-master -> disciple-witness resolution into `AdaptiveLearningStore`."""
    key = make_disciple_witness_key(master_id, clause_he)
    if not key or key.endswith("|"):
        return
    payload = {
        "master_id": master_id,
        "sefaria_ref": sefaria_ref,
        "he_ref": he_ref,
        "core_stems": sorted(_extract_distinctive_stems(clause_he))[:6],
    }
    store.record_observation(
        "core_citation",
        "learned_disciple_witnesses",
        key,
        outcome="accept",
        source_id=source_id,
        run_id=run_id,
        example=trim_word_boundary(clause_he, 120),
        payload=payload,
    )


def _text_has_attribution_marker(text_he: str, markers: tuple[str, ...]) -> bool:
    if not text_he or not markers:
        return False
    norm_txt = norm_quotes(text_he)
    toks = [t.strip(".,;:?!()[]”’“‘ ") for t in norm_txt.split() if t.strip(".,;:?!()[]”’“‘ ")]
    single_m = [m for m in markers if " " not in m]
    multi_m = [m for m in markers if " " in m]
    if any(mm in norm_txt for mm in multi_m):
        return True
    return bool(single_m and any(matches_with_proclitics(tok, single_m) for tok in toks))


def _lookup_segment_row(
    sqlite_cur: sqlite3.Cursor,
    sref: str,
    cols: set[str] | frozenset[str],
) -> tuple[str, str, str, str] | None:
    url_sel = "sefaria_url" if "sefaria_url" in cols else "''"
    href_sel = "he_ref" if "he_ref" in cols else "''"
    row = sqlite_cur.execute(
        f"SELECT sefaria_ref, {href_sel}, {url_sel}, he_text FROM segments WHERE sefaria_ref=?",
        (sref,),
    ).fetchone()
    if not row:
        return None
    return str(row[0] or ""), str(row[1] or ""), str(row[2] or ""), str(row[3] or "")


def find_disciple_witness_matches(
    clause_he: str,
    *,
    sqlite_cur: sqlite3.Cursor,
    store: AdaptiveLearningStore,
    registry_path: Path | None = None,
    co_cited_text_he: str = "",
    limit: int = 5,
) -> list[DiscipleWitnessMatch]:
    """Find printed disciple-witness passages preserving an oral Chassidic master's teaching."""
    rule = detect_oral_master_rule(clause_he, registry_path=registry_path)
    if rule is None or not rule.disciple_sefaria_prefixes:
        return []

    combined_query = f"{clause_he} {co_cited_text_he}".strip()
    q_stems = _extract_distinctive_stems(combined_query)
    if len(q_stems) < 2:
        return []
    q_stem_set = set(q_stems)

    cols, _has_he_refs, has_fts = get_segments_schema_meta(sqlite_cur)

    # 1. Check AdaptiveLearningStore for previously verified disciple witnesses matching >= 3 core stems
    learned_matches: list[DiscipleWitnessMatch] = []
    if not store.degraded:
        learned_map = store.get_active_payloads("core_citation", "learned_disciple_witnesses")
        for pay in learned_map.values():
            if not isinstance(pay, dict) or str(pay.get("master_id") or "") != rule.master_id:
                continue
            l_stems = {str(s) for s in (pay.get("core_stems") or []) if s}
            shared_n = len(q_stem_set & l_stems)
            if shared_n >= 3:
                sref = str(pay.get("sefaria_ref") or "").strip()
                row = _lookup_segment_row(sqlite_cur, sref, cols) if sref else None
                if row and row[3]:
                    learned_matches.append(
                        DiscipleWitnessMatch(
                            master_id=rule.master_id,
                            sefaria_ref=row[0],
                            he_ref=row[1] or str(pay.get("he_ref") or ""),
                            sefaria_url=row[2],
                            canonical_excerpt_he=center_excerpt(row[3], combined_query, max_len=520),
                            overlap_stems=shared_n,
                            has_attribution_marker=_text_has_attribution_marker(row[3], rule.attribution_markers_he),
                            score=round(10.0 + float(shared_n), 3),
                            learned=True,
                        )
                    )

    # 2. BM25-ranked FTS5 retrieval constrained to the master's disciple works (or B-tree prefix range fallback)
    raw_terms = [t for t in extract_query_terms_for_fts(combined_query) if len(t) >= 3 and not _is_honorific_stop(t)]
    if not raw_terms:
        return learned_matches[:limit]

    url_sel = "s.sefaria_url" if "sefaria_url" in cols else "''"
    href_sel = "s.he_ref" if "he_ref" in cols else "''"
    range_clauses: list[str] = []
    range_params: list[str] = []
    for pref in rule.disciple_sefaria_prefixes:
        bare_p = pref.rstrip("%")
        if bare_p:
            lo_p, hi_p = sql_prefix_range(bare_p)
            range_clauses.append("(s.sefaria_ref >= ? AND s.sefaria_ref < ?)")
            range_params.extend([lo_p, hi_p])
    if not range_clauses:
        return learned_matches[:limit]
    range_sql = " OR ".join(range_clauses)

    rows: list[tuple[Any, ...]] = []
    if has_fts:
        fts_queries: list[str] = []
        if len(raw_terms) >= 2:
            fts_queries.append(" AND ".join(f'"{t}"' for t in raw_terms[:3]))
            fts_queries.append(" AND ".join(f'"{t}"' for t in raw_terms[:2]))
        fts_queries.append(" OR ".join(f'"{t}"' for t in raw_terms[:6]))
        seen_refs: set[str] = set()
        for fq in fts_queries:
            try:
                batch = sqlite_cur.execute(
                    f"""
                    SELECT s.sefaria_ref, {href_sel}, {url_sel}, s.he_text
                    FROM segments_fts f
                    JOIN segments s ON s.rowid = f.rowid
                    WHERE f.he_consonants MATCH ? AND ({range_sql})
                    ORDER BY bm25(segments_fts)
                    LIMIT 25
                    """,
                    (fq, *range_params),
                ).fetchall()
            except sqlite3.Error:
                batch = []
            for r in batch:
                sr = str(r[0] or "")
                if sr and sr not in seen_refs:
                    seen_refs.add(sr)
                    rows.append(r)
            if len(rows) >= 20:
                break
    else:
        rows = sqlite_cur.execute(
            f"SELECT s.sefaria_ref, {href_sel}, {url_sel}, s.he_text FROM segments s WHERE ({range_sql}) LIMIT 200",
            tuple(range_params),
        ).fetchall()

    results: list[DiscipleWitnessMatch] = list(learned_matches)
    seen_out: set[str] = {m.sefaria_ref for m in results}
    for sref_v, href_v, surl_v, htxt_v in rows:
        sref = str(sref_v or "").strip()
        htxt = str(htxt_v or "").strip()
        if not sref or not htxt or sref in seen_out:
            continue
        has_mk = _text_has_attribution_marker(htxt, rule.attribution_markers_he)
        t_stems = {
            core_hebrew_stem(w)
            for w in norm_search_text(htxt, expand_abbr=True).split()
            if len(w) >= 3 and w not in STOPWORDS_HE
        }
        ov = len(q_stem_set & t_stems)
        # Strict high-precision gate: require explicit master attribution marker + >= 3 shared stems
        if not has_mk or ov < 3:
            continue
        ratio = ov / max(1, len(q_stem_set))
        score = round(ov + 2.5 * ratio + 2.0, 3)
        seen_out.add(sref)
        results.append(
            DiscipleWitnessMatch(
                master_id=rule.master_id,
                sefaria_ref=sref,
                he_ref=str(href_v or ""),
                sefaria_url=str(surl_v or ""),
                canonical_excerpt_he=center_excerpt(htxt, combined_query, max_len=520),
                overlap_stems=ov,
                has_attribution_marker=has_mk,
                score=score,
                learned=False,
            )
        )

    results.sort(key=lambda m: (-m.score, -m.overlap_stems, m.sefaria_ref))
    return results[:limit]
