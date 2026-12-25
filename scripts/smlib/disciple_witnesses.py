"""Oral-Master & Parallel-Redaction Indirect-Witness Resolution (`scripts/smlib/disciple_witnesses.py`).

Pure `smlib` module (zero upward `scripts/*.py` imports). Resolves teachings attributed to:
  1. Oral Chassidic masters (`rule_kind="disciple_carrier"`, e.g. Chidushei HaRim of Gur, Rebbe of Kotzk,
     Rebbe Simcha Bunim of Peshischa) preserved in printed disciple-witness works (`Sefat Emet`, `Peri Tzadik`,
     `Tiferet Shlomo`, `Mei HaShiloach`) carrying explicit attribution markers (`מאא"ז מו"ר`), and
  2. Alternate-title or unindexed manuscript recensions (`rule_kind="parallel_redaction"`, e.g. Arizal's
     *Likkutei HaTorah* / *Kitvei HaAri* preserved across Chaim Vital's *Shemoneh She'arim*, or *Tzava'at HaRivash*
     incorporated in *Ba'al Shem Tov*) grounded via conceptual stem & gematria/number-word equivalence.

Backed by:
  1. Declarative `disciple_witness_rules` in `local_db/authority_cues_registry.json`,
  2. Plene-title, construct-`ה`, and 1-/2-letter proclitic alias matching,
  3. BM25-ranked FTS5 retrieval + `extract_conceptual_stems` + attribution-marker / concept-density gating,
  4. Dynamic `attribution_note_he` synthesis naming the matched witness work, and
  5. Adaptive learning (`core_citation.learned_disciple_witnesses` in `AdaptiveLearningStore`).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import re
import sqlite3
from typing import Any

from .adaptive_learning import AdaptiveLearningStore
from .citation_matcher import extract_query_terms_for_fts
from .hebrew_norm import (
    PLENE_TITLE_PAIRS,
    STOPWORDS_HE,
    center_excerpt,
    core_hebrew_stem,
    extract_conceptual_stems,
    is_valid_proclitic_prefix,
    matches_with_proclitics,
    norm_quotes,
    norm_search_text,
    strip_proclitic_prefix,
)
from .hebrew_text import trim_word_boundary
from .io import fast_loads, get_segments_schema_meta, sql_prefix_range
from .schemas import DiscipleWitnessMatch, DiscipleWitnessRule

__all__ = [
    "DEFAULT_REGISTRY_PATH",
    "clear_disciple_rules_cache",
    "load_disciple_witness_rules",
    "detect_oral_master_rule",
    "iter_indirect_witness_cue_spans",
    "format_indirect_witness_note_he",
    "is_registered_disciple_witness_for_window",
    "make_disciple_witness_key",
    "find_disciple_witness_matches",
    "record_disciple_witness_learning",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"

_WS_TOK_RE = re.compile(r"\S+")
_TRAILING_CUE_TAIL_RE = re.compile(
    r'^(?:\s+(?:מגור|מקוצק|מקאצק|מפרשיסחא|מפשיסחא|ז["״]ל|זצ["״]ל|זצלה["״]ה|זצללה["״]ה|זצוק["״]ל|זי["״]ע|ע["״]ה))+'
    r"(?:\s+(?:אמר|הגיד|כתב)(?=\s+[שדכב]))?"
    r"|^\s+(?:אמר|הגיד|כתב)(?=\s+[שדכב])"
)
_TRAILING_REF_NUM_RE = re.compile(r"\s+(?:[\d:.\-–]+|[א-ת]{1,4}[\"״'׳:][א-ת\"״'׳\d:.\-–]*|[א-ת])(?:\s+[\d:.\-–]+)?$")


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


def _clean_cue_tok(text: str) -> str:
    return norm_quotes(text or "").strip(".,;:?!()[]”’“‘ \t\n")


def _fold_construct_and_plene(phrase: str) -> tuple[str, ...]:
    """Generate canonical construct-`ה` and plene/defective title variants for `phrase`."""
    words = [_clean_cue_tok(w) for w in (phrase or "").split() if _clean_cue_tok(w)]
    if not words:
        return ()

    def _fold_c(ws: list[str]) -> list[str]:
        if len(ws) < 2:
            return ws
        return [ws[0], *(w[1:] if len(w) >= 4 and w.startswith("ה") else w for w in ws[1:])]

    def _fold_p(ws: list[str]) -> list[str]:
        out_w: list[str] = []
        for w in ws:
            rep = w
            for pl_w, df_w in PLENE_TITLE_PAIRS:
                if w == pl_w:
                    rep = df_w
                    break
                for k in (1, 2):
                    if (
                        len(w) == len(pl_w) + k
                        and w.endswith(pl_w)
                        and (is_valid_proclitic_prefix(w[:k]) or w[:k] in ("מה", "לה", "בה", "ד"))
                    ):
                        rep = w[:k] + df_w
                        break
                if rep != w:
                    break
            out_w.append(rep)
        return out_w

    v0 = " ".join(words)
    v1 = " ".join(_fold_c(words))
    v2 = " ".join(_fold_p(words))
    v3 = " ".join(_fold_p(_fold_c(words)))
    return tuple(dict.fromkeys(v for v in (v0, v1, v2, v3) if v))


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


def _build_rule_alias_map(rules: Sequence[DiscipleWitnessRule]) -> tuple[dict[str, DiscipleWitnessRule], int]:
    alias_map: dict[str, DiscipleWitnessRule] = {}
    max_words = 1
    for rule in rules:
        for al in rule.aliases_he:
            for var in _fold_construct_and_plene(al):
                alias_map.setdefault(var, rule)
                wc = len(var.split())
                if wc > max_words:
                    max_words = wc
    return alias_map, min(max_words, 6)


def iter_indirect_witness_cue_spans(
    raw: str,
    *,
    registry_path: Path | None = None,
) -> list[tuple[int, int, DiscipleWitnessRule]]:
    """Scan `raw` for all non-overlapping `(char_start, char_end, DiscipleWitnessRule)` cue spans.

    Matches both single-word and multi-word aliases with 1-/2-letter proclitics, construct-`ה` folding,
    plene/defective title folding (`בליקוטי תורה מהאר"י ז"ל` -> `arizal_likkutei_torah`), and trailing honorifics.
    """
    if not raw:
        return []
    rules = load_disciple_witness_rules(registry_path)
    if not rules:
        return []
    alias_map, max_w = _build_rule_alias_map(rules)
    if not alias_map:
        return []

    raw_toks = [(m.start(), m.end(), m.group(0)) for m in _WS_TOK_RE.finditer(raw)]
    n_toks = len(raw_toks)
    spans: list[tuple[int, int, DiscipleWitnessRule]] = []
    idx = 0
    while idx < n_toks:
        matched_rule: DiscipleWitnessRule | None = None
        matched_end_tok = idx
        for sl in range(min(max_w, n_toks - idx), 0, -1):
            # If an interior token ends with hard sentence punctuation, don't bridge across it
            if any(any(raw_toks[idx + k][2].endswith(p) for p in (".", ";", ":", "?", "!")) for k in range(sl - 1)):
                continue
            phrase = " ".join(_clean_cue_tok(raw_toks[idx + k][2]) for k in range(sl))
            if not phrase:
                continue
            for cand in _fold_construct_and_plene(phrase):
                hit = strip_proclitic_prefix(cand, alias_map, allow_leading_he_drop=True)
                if hit is not None:
                    matched_rule = alias_map[hit[1]]
                    matched_end_tok = idx + sl - 1
                    break
            if matched_rule is not None:
                break
        if matched_rule is None:
            idx += 1
            continue

        cs = raw_toks[idx][0]
        ce = raw_toks[matched_end_tok][1]
        while ce > cs and raw[ce - 1] in ".,;:?!)":
            ce -= 1
        # Absorb optional trailing origin town, honorifics, and complementizer speech verbs (`מגור זצללה"ה אמר ש...`)
        m_tail = _TRAILING_CUE_TAIL_RE.match(raw[ce : min(len(raw), ce + 38)])
        if m_tail is not None:
            ce += m_tail.end()
        spans.append((cs, ce, matched_rule))
        idx = matched_end_tok + 1
    return spans


def detect_oral_master_rule(
    clause_he: str,
    *,
    registry_path: Path | None = None,
) -> DiscipleWitnessRule | None:
    """Return the first `DiscipleWitnessRule` whose aliases match `clause_he`."""
    spans = iter_indirect_witness_cue_spans(clause_he or "", registry_path=registry_path)
    return spans[0][2] if spans else None


def is_registered_disciple_witness_for_window(
    sefaria_ref: str,
    window_he: str,
    *,
    registry_path: Path | None = None,
) -> bool:
    """Return True iff `sefaria_ref` is a registered printed disciple or parallel-redaction witness for `window_he`."""
    sref = (sefaria_ref or "").strip()
    if not sref or not window_he:
        return False
    for _cs, _ce, rule in iter_indirect_witness_cue_spans(window_he, registry_path=registry_path):
        if any(sref.startswith(pref.rstrip("%")) for pref in rule.disciple_sefaria_prefixes if pref.rstrip("%")):
            return True
    return False


def _resolve_witness_work_he(sefaria_ref: str, he_ref: str) -> str:
    """Derive clean Hebrew work title (`שער הפסוקים`, `שפת אמת`, `בעל שם טוב`) without upward imports."""
    if he_ref:
        head = he_ref.split(",")[0].strip()
        head_stripped = _TRAILING_REF_NUM_RE.sub("", head).strip()
        if head_stripped:
            return head_stripped
        if head:
            return head
    return sefaria_ref.split(",")[0].strip()


def format_indirect_witness_note_he(
    rule: DiscipleWitnessRule,
    sefaria_ref: str,
    display_ref_he: str,
) -> str:
    """Format a scholarly Hebrew attribution note explaining an indirect disciple or parallel-redaction witness."""
    work_he = _resolve_witness_work_he(sefaria_ref, display_ref_he)
    disp = display_ref_he or sefaria_ref
    if rule.rule_kind == "parallel_redaction":
        cited = rule.cited_work_he or rule.master_he
        return f"דברי {rule.master_he} המובאים בשם {cited} מופיעים בעריכה המקבילה ב{work_he} ({disp})."
    return f"דברי {rule.master_he} מובאים בספר {work_he} ({disp})."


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
) -> bool:
    """Record a verified oral-master or parallel-redaction witness resolution into `AdaptiveLearningStore`."""
    key = make_disciple_witness_key(master_id, clause_he)
    if not key or key.endswith("|"):
        return False
    applied_token = f"{run_id}:{source_id}:{key}" if run_id else ""
    if applied_token and store.has_applied_run("core_citation", applied_token):
        return False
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
    if applied_token:
        store.mark_run_applied("core_citation", applied_token)
    return True


def _best_concept_window(
    text_he: str, q_concepts: set[str], *, win_words: int = 115, step_words: int = 45
) -> tuple[int, str]:
    words = (text_he or "").split()
    if len(words) <= win_words:
        return len(q_concepts & extract_conceptual_stems(text_he)), text_he
    best_ov = -1
    best_chunk = text_he
    for start in range(0, len(words), step_words):
        chunk = " ".join(words[start : start + win_words])
        ov = len(q_concepts & extract_conceptual_stems(chunk))
        if ov > best_ov:
            best_ov = ov
            best_chunk = chunk
        if start + win_words >= len(words):
            break
    return max(0, best_ov), best_chunk


def _attribution_local_windows(text_he: str, markers: tuple[str, ...], *, radius_words: int = 55) -> list[str]:
    if not text_he or not markers:
        return []
    words = text_he.split()
    if len(words) <= radius_words * 2:
        return [text_he] if _text_has_attribution_marker(text_he, markers) else []
    norm_words = [norm_quotes(w).strip(".,;:?!()[]”’“‘ ") for w in words]
    single_m = [m for m in markers if " " not in m]
    multi_m = [m for m in markers if " " in m]
    hit_indices: list[int] = []
    for idx, nw in enumerate(norm_words):
        if nw and single_m and matches_with_proclitics(nw, single_m):
            hit_indices.append(idx)
        elif multi_m and idx + 1 < len(norm_words):
            two_w = f"{nw} {norm_words[idx + 1]}"
            if any(mm in two_w for mm in multi_m):
                hit_indices.append(idx)
    return [" ".join(words[max(0, hi - radius_words) : min(len(words), hi + radius_words)]) for hi in hit_indices]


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
    rule_override: DiscipleWitnessRule | None = None,
    extra_expansions: Sequence[str] = (),
    co_cited_text_he: str = "",
    limit: int = 5,
) -> list[DiscipleWitnessMatch]:
    """Find printed disciple-carrier or parallel-redaction witnesses for an attributed teaching."""
    rule = rule_override or detect_oral_master_rule(clause_he, registry_path=registry_path)
    if rule is None or not rule.disciple_sefaria_prefixes:
        return []

    combined_query = f"{clause_he} {co_cited_text_he}".strip()
    is_parallel = rule.rule_kind == "parallel_redaction"
    q_stems = _extract_distinctive_stems(combined_query)
    q_concept_stems = extract_conceptual_stems(combined_query, extra_expansions=extra_expansions)
    if is_parallel:
        if len(q_concept_stems) < 6:
            return []
    elif len(q_stems) < 2:
        return []
    q_stem_set = set(q_stems)

    cols, _has_he_refs, has_fts = get_segments_schema_meta(sqlite_cur)

    # 1. Check AdaptiveLearningStore for previously verified indirect witnesses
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
                    href_eff = row[1] or str(pay.get("he_ref") or "")
                    ov_ratio = round(shared_n / max(1, len(q_stem_set)), 4)
                    learned_matches.append(
                        DiscipleWitnessMatch(
                            master_id=rule.master_id,
                            rule_kind=rule.rule_kind,
                            category=rule.category,
                            sefaria_ref=row[0],
                            he_ref=href_eff,
                            sefaria_url=row[2],
                            canonical_excerpt_he=center_excerpt(row[3], combined_query, max_len=560),
                            overlap_stems=shared_n,
                            overlap_ratio=ov_ratio,
                            has_attribution_marker=_text_has_attribution_marker(row[3], rule.attribution_markers_he),
                            attribution_note_he=format_indirect_witness_note_he(rule, row[0], href_eff),
                            score=round(10.0 + float(shared_n), 3),
                            learned=True,
                        )
                    )

    # 2. BM25-ranked FTS5 retrieval constrained to registered witness book prefixes
    raw_terms = [t for t in extract_query_terms_for_fts(combined_query) if len(t) >= 2 and not _is_honorific_stop(t)]
    if is_parallel:
        concept_probe = sorted(
            t for t in q_concept_stems if not t.startswith("num:") and len(t) >= 2 and not _is_honorific_stop(t)
        )
        for cp in concept_probe:
            if cp not in raw_terms:
                raw_terms.append(cp)
    else:
        raw_terms = [t for t in raw_terms if len(t) >= 3]
    if not raw_terms:
        return learned_matches[:limit]

    url_sel = "s.sefaria_url" if "sefaria_url" in cols else "''"
    href_sel = "s.he_ref" if "he_ref" in cols else "''"
    safety_clauses = ["s.sefaria_ref NOT LIKE 'Shem MiShmuel%'"]
    if "word_count" in cols:
        safety_clauses.append("s.word_count <= 2500")
    if "category" in cols:
        safety_clauses.append("s.category != 'shem_mishmuel'")
    safety_sql = " AND ".join(safety_clauses)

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
        if not is_parallel and len(raw_terms) >= 2:
            fts_queries.append(" AND ".join(f'"{t}"' for t in raw_terms[:3]))
            fts_queries.append(" AND ".join(f'"{t}"' for t in raw_terms[:2]))
        fts_queries.append(" OR ".join(f'"{t}"' for t in raw_terms[:12]))
        seen_refs: set[str] = set()
        for fq in fts_queries:
            try:
                batch = sqlite_cur.execute(
                    f"""
                    SELECT s.sefaria_ref, {href_sel}, {url_sel}, s.he_text
                    FROM segments_fts f
                    JOIN segments s ON s.rowid = f.rowid
                    WHERE segments_fts MATCH ? AND ({range_sql}) AND {safety_sql}
                    ORDER BY bm25(segments_fts)
                    LIMIT 30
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
            if len(rows) >= 25:
                break
    else:
        rows = sqlite_cur.execute(
            f"SELECT s.sefaria_ref, {href_sel}, {url_sel}, s.he_text FROM segments s "
            f"WHERE ({range_sql}) AND {safety_sql} LIMIT 200",
            tuple(range_params),
        ).fetchall()

    results: list[DiscipleWitnessMatch] = list(learned_matches)
    seen_out: set[str] = {m.sefaria_ref for m in results}
    for sref_v, href_v, surl_v, htxt_v in rows:
        sref = str(sref_v or "").strip()
        htxt = str(htxt_v or "").strip()
        if not sref or not htxt or sref in seen_out:
            continue
        href_s = str(href_v or "")
        best_excerpt_src = htxt
        if is_parallel:
            ov, best_excerpt_src = _best_concept_window(htxt, q_concept_stems, win_words=115, step_words=45)
            ratio = ov / max(1, len(q_concept_stems))
            if ov < 7 or ratio < 0.42:
                continue
            has_mk = True
            score = round(ov + 4.0 * ratio, 3)
        else:
            local_wins = _attribution_local_windows(htxt, rule.attribution_markers_he, radius_words=55)
            if not local_wins:
                continue
            has_mk = True
            q_eff = q_stem_set | q_concept_stems
            best_pair = (-1, 0.0, htxt)
            for lw in local_wins:
                t_stems_w = {
                    core_hebrew_stem(w)
                    for w in norm_search_text(lw, expand_abbr=True).split()
                    if len(w) >= 3 and w not in STOPWORDS_HE
                } | extract_conceptual_stems(lw)
                ov_w = len(q_stem_set & t_stems_w)
                rat_w = len(q_eff & t_stems_w) / max(1, len(q_eff))
                if (ov_w, rat_w) > (best_pair[0], best_pair[1]):
                    best_pair = (ov_w, rat_w, lw)
            ov, ratio, best_excerpt_src = best_pair
            if ov < 3 or (len(q_stem_set) >= 6 and ratio < 0.30):
                continue
            score = round(ov + 2.5 * ratio + 2.0, 3)
        seen_out.add(sref)
        results.append(
            DiscipleWitnessMatch(
                master_id=rule.master_id,
                rule_kind=rule.rule_kind,
                category=rule.category,
                sefaria_ref=sref,
                he_ref=href_s,
                sefaria_url=str(surl_v or ""),
                canonical_excerpt_he=center_excerpt(best_excerpt_src, combined_query, max_len=580),
                overlap_stems=ov,
                overlap_ratio=round(ratio, 4),
                has_attribution_marker=has_mk,
                attribution_note_he=format_indirect_witness_note_he(rule, sref, href_s),
                score=score,
                learned=False,
            )
        )

    results.sort(key=lambda m: (-m.score, -m.overlap_stems, m.sefaria_ref))
    return results[:limit]
