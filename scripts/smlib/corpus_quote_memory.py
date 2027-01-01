"""Auto-Mined Corpus Citation Memory (`scripts/smlib/corpus_quote_memory.py`).

Pure Python stdlib. Mines all assembled Maamar shards (`data/maamarim/**/*.json`)
for verified_exact direct quotes (plus promoted `AdaptiveLearningStore` entries
under `core_citation.learned_quote_witnesses`) whose distinctive normalized token
ngrams resolve unambiguously (`0` conflicting refs) to one canonical `sefaria_ref`.

Replaces hardcoded single-quote tuples in `citation_chain_builder.py` and
regenerates `local_db/corpus_quote_memory.json` automatically during corpus commits.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

if __package__ in (None, ""):
    _SCRIPTS_DIR = Path(__file__).resolve().parents[1]
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS_DIR))
    from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
    from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
    from smlib.works_registry import get_works_registry
    from smlib.hebrew_norm import (
        STOPWORDS_HE,
        core_hebrew_stem,
        expand_search_abbreviations,
        fold_final_letters,
        matches_with_proclitics,
        norm_search_text,
        skeleton_word_clean,
        strip_proclitic_prefix,
        strip_proclitics,
    )
    from smlib.hebrew_text import trim_word_boundary
    from smlib.io import atomic_write_json, open_readonly_or_empty_sqlite
    from smlib.logging_utils import get_logger
    from smlib.hybrid_witness import build_pruned_skipgram_postings, extract_skipgram_hashes
    from smlib.quote_worthiness import compute_prose_log_odds
else:
    from .adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
    from .chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
    from .works_registry import get_works_registry
    from .hebrew_norm import (
        STOPWORDS_HE,
        core_hebrew_stem,
        expand_search_abbreviations,
        fold_final_letters,
        matches_with_proclitics,
        norm_search_text,
        skeleton_word_clean,
        strip_proclitic_prefix,
        strip_proclitics,
    )
    from .hebrew_text import trim_word_boundary
    from .io import atomic_write_json, open_readonly_or_empty_sqlite
    from .logging_utils import get_logger
    from .hybrid_witness import build_pruned_skipgram_postings, consonantal_skeleton_token, extract_skipgram_hashes
    from .quote_worthiness import compute_prose_log_odds

__all__ = [
    "DEFAULT_MEMORY_PATH",
    "build_corpus_quote_memory",
    "content_stem_for_word",
    "load_corpus_quote_memory",
    "find_memory_quote_matches",
    "count_predicative_quote_memory_stems",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SHARDS_DIR = ROOT / "data" / "maamarim"
DEFAULT_MEMORY_PATH = ROOT / "local_db" / "corpus_quote_memory.json"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"
SCHEMA_VERSION = "1.0.0"

log = get_logger("smlib.corpus_quote_memory")

_WS_TOK_RE = re.compile(r"\S+")


def _load_honorific_abbr_set(learning_path: Path | None = None) -> frozenset[str]:
    if __package__ in (None, ""):
        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    else:
        from .adaptive_patterns import load_effective_pattern_set_from_disk
    return load_effective_pattern_set_from_disk("quote_memory_honorific_abbrs_he", learning_path=learning_path)


def _load_non_citational_quote_memory_stems(learning_path: Path | None = None) -> frozenset[str]:
    if __package__ in (None, ""):
        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk
    else:
        from .adaptive_patterns import load_effective_pattern_set_from_disk
    raw_set = load_effective_pattern_set_from_disk("quote_memory_non_citational_stems_he", learning_path=learning_path)
    stems: set[str] = set()
    for item in raw_set:
        st = _content_stem(item)
        if st:
            stems.add(st)
        cs = _core_stem_for_tok(item)
        if cs:
            stems.add(cs)
    return frozenset(stems)


@lru_cache(maxsize=8)
def _cached_raw_non_citational_stems(resolved_lp: str, mtime_ns: int, size_bytes: int) -> frozenset[str]:
    del mtime_ns, size_bytes
    if __package__ in (None, ""):
        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _lep_cqm
    else:
        from .adaptive_patterns import load_effective_pattern_set_from_disk as _lep_cqm
    lp_arg = Path(resolved_lp) if resolved_lp else None
    return frozenset(_lep_cqm("quote_memory_non_citational_stems_he", learning_path=lp_arg))


@lru_cache(maxsize=8)
def _cached_short_function_bases(resolved_lp: str, mtime_ns: int, size_bytes: int) -> frozenset[str]:
    del mtime_ns, size_bytes
    if __package__ in (None, ""):
        from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _lep_sfb
    else:
        from .adaptive_patterns import load_effective_pattern_set_from_disk as _lep_sfb
    lp_arg = Path(resolved_lp) if resolved_lp else None
    return frozenset(_lep_sfb("short_function_proclitic_bases_he", learning_path=lp_arg))


def _load_raw_non_citational_quote_memory_stems(learning_path: Path | None = None) -> frozenset[str]:
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    st_lp = eff_lp.stat() if eff_lp.exists() else None
    return _cached_raw_non_citational_stems(
        str(eff_lp.resolve()),
        int(st_lp.st_mtime_ns) if st_lp is not None else 0,
        int(st_lp.st_size) if st_lp is not None else 0,
    )


def _load_short_function_proclitic_bases(learning_path: Path | None = None) -> frozenset[str]:
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    st_lp = eff_lp.stat() if eff_lp.exists() else None
    return _cached_short_function_bases(
        str(eff_lp.resolve()),
        int(st_lp.st_mtime_ns) if st_lp is not None else 0,
        int(st_lp.st_size) if st_lp is not None else 0,
    )


def count_predicative_quote_memory_stems(
    text: str,
    *,
    learning_path: Path | None = None,
    preloaded_non_cit_stems: frozenset[str] | None = None,
) -> int:
    """Count distinct non-entity, non-quantifier predicative content stems in `text`."""
    # Strip leading authorial lomdic/attribution introducers (`לי, ונראה דהנה אמרו ז"ל ש...`)
    norm_t = text.replace("״", '"').replace("׳", "'")
    m_intro = re.search(r'(?:אמרו\s+ז"ל|ארז"ל|אמרז"ל|אחז"ל)\s+', norm_t)
    if m_intro is not None and m_intro.start() <= 32:
        tail_t = norm_t[m_intro.end() :].lstrip()
        if len(tail_t) >= 3 and tail_t[0] in ("ש", "ד"):
            tail_t = tail_t[1:]
        text = tail_t
    hon = _load_honorific_abbr_set(learning_path)
    non_cit = (
        _load_non_citational_quote_memory_stems(learning_path)
        if preloaded_non_cit_stems is None
        else preloaded_non_cit_stems
    )
    raw_non_cit = _load_raw_non_citational_quote_memory_stems(learning_path)
    short_fn_bases = _load_short_function_proclitic_bases(learning_path)
    pred_stems: set[str] = set()
    for _cs, _ce, raw_w, st in _tokenize_with_spans(text, honorific_set=hon):
        if not st or st in non_cit:
            continue
        w_norm_cqm = norm_search_text(raw_w)
        if w_norm_cqm and (
            w_norm_cqm in raw_non_cit
            or w_norm_cqm in STOPWORDS_HE
            or matches_with_proclitics(w_norm_cqm, raw_non_cit)
            or matches_with_proclitics(w_norm_cqm, STOPWORDS_HE)
            or strip_proclitic_prefix(
                w_norm_cqm,
                short_fn_bases,
                allow_leading_he_drop=False,
            )
            is not None
        ):
            continue
        core_s = _core_stem_for_tok(raw_w, hon)
        if core_s and core_s in non_cit:
            continue
        pred_stems.add(st)
    return len(pred_stems)


def _is_honorific_abbr_token(raw_tok: str, honorific_set: frozenset[str]) -> bool:
    norm_q = raw_tok.strip(".,;:?!()[] \t\n-'\"׳״").replace("״", '"').replace("׳", "'")
    if '"' not in norm_q or not honorific_set:
        return False
    if norm_q in honorific_set:
        return True
    return matches_with_proclitics(norm_q, honorific_set)


def _fold_suffix_mem_nun(word: str) -> str:
    """Normalize final letters and plural/pronominal `ם`/`ן` suffixes (`ראשיהם` <-> `ראשיהן`, `יושבין` <-> `יושבים`)."""
    s = fold_final_letters(word)
    if len(s) >= 4 and s.endswith(("הנ", "ינ", "כנ", "תנ")):
        return s[:-1] + "מ"
    return s


_TWO_LETTER_PREDICATIVE_WORDS_HE: frozenset[str] = frozenset(
    {"מת", "חי", "רע", "קם", "בא", "שב", "רם", "דן", "זז", "נח"}
)


def _content_stem(word: str) -> str:
    """Reduce one Hebrew word to a proclitic-stripped, final-folded vav/yod skeleton."""
    norm = norm_search_text(expand_search_abbreviations(word))
    if not norm:
        return ""
    w = norm.split()[0]
    if w in _TWO_LETTER_PREDICATIVE_WORDS_HE:
        return _fold_suffix_mem_nun(w)
    st = _fold_suffix_mem_nun(strip_proclitics(w, max_strip=2, min_stem_len=3))
    sk = skeleton_word_clean(st) or st
    return _fold_suffix_mem_nun(sk)


def content_stem_for_word(word: str) -> str:
    """Public SSOT content-stem normalizer shared with highlight/review boundary detectors."""
    return _content_stem(word)


def _canonicalize_midrash_ref(sref: str) -> str:
    """Fold alternate `Bereishit Rabbah` spelling onto canonical Sefaria `Bereshit Rabbah`."""
    if sref.startswith("Bereishit Rabbah"):
        return "Bereshit Rabbah" + sref[len("Bereishit Rabbah") :]
    return sref


def _core_stem_for_tok(word: str, honorific_set: frozenset[str] = frozenset()) -> str:
    if honorific_set and _is_honorific_abbr_token(word, honorific_set):
        return ""
    norm = norm_search_text(expand_search_abbreviations(word))
    if not norm:
        return ""
    w = norm.split()[0]
    if w in _TWO_LETTER_PREDICATIVE_WORDS_HE:
        return _fold_suffix_mem_nun(w)
    if len(w) < 3 or w in STOPWORDS_HE:
        return ""
    cs = core_hebrew_stem(w, fold_finals=True)
    # Handle compound feminine-plural + possessive suffixes (`גזירותיהם` -> `גזירות` -> `גזיר`, `גזירתם` -> `גזיר`)
    for suf in ("ות", "תמ", "תנ", "תי", "תו", "תה"):
        if len(cs) - len(suf) >= 3 and cs.endswith(suf):
            cs = cs[: -len(suf)]
            break
    if len(cs) < 3 or cs in STOPWORDS_HE:
        return ""
    sk = skeleton_word_clean(cs) or cs
    return _fold_suffix_mem_nun(sk) if len(sk) >= 2 and sk not in STOPWORDS_HE else ""


def _tokenize_with_spans(
    text: str,
    *,
    honorific_set: frozenset[str] | None = None,
) -> list[tuple[int, int, str, str]]:
    """Return `[(char_start, char_end, raw_tok, content_stem_or_empty), ...]`."""
    hon = _load_honorific_abbr_set() if honorific_set is None else honorific_set
    out: list[tuple[int, int, str, str]] = []
    for m in _WS_TOK_RE.finditer(text or ""):
        raw = m.group(0)
        if _is_honorific_abbr_token(raw, hon):
            out.append((m.start(), m.end(), raw, ""))
            continue
        norm = norm_search_text(expand_search_abbreviations(raw))
        if not norm or norm in STOPWORDS_HE:
            out.append((m.start(), m.end(), raw, ""))
            continue
        sub_words = norm.split()
        emitted_any = False
        for w in sub_words:
            if w in STOPWORDS_HE or (len(w) < 3 and w not in _TWO_LETTER_PREDICATIVE_WORDS_HE):
                continue
            stem = _content_stem(w)
            if stem:
                out.append((m.start(), m.end(), w if len(sub_words) > 1 else raw, stem))
                emitted_any = True
        if not emitted_any:
            out.append((m.start(), m.end(), raw, ""))
    return out


def _stem_equiv(a: str, b: str) -> bool:
    fa, fb = _fold_suffix_mem_nun(a), _fold_suffix_mem_nun(b)
    if fa == fb:
        return True
    if len(fa) >= 4 and len(fb) >= 4 and fa[:-1] == fb[:-1] and {fa[-1], fb[-1]} == {"מ", "נ"}:
        return True
    # Allow shared 3+ char verbal root (e.g. תבעל vs היבעל -> בעל)
    for x in (fa, fb):
        if len(x) >= 4 and x[0] in ("ת", "א", "מ", "י", "ה", "נ"):
            root = x[1:]
            other = fb if x == fa else fa
            if len(root) >= 3 and (other == root or other.endswith(root)):
                return True
    return False


def _sqlite_rare_df(sqlite_cur: sqlite3.Cursor | None, stem: str, cache: dict[str, int]) -> int:
    if sqlite_cur is None or not stem or len(stem) < 3:
        return 9999
    if stem in cache:
        return cache[stem]
    try:
        rows = sqlite_cur.execute(
            "SELECT 1 FROM segments_fts WHERE he_consonants MATCH ? LIMIT 60",
            (f'"{stem}"',),
        ).fetchall()
        df = len(rows)
    except sqlite3.Error:
        df = 9999
    cache[stem] = df
    return df


def build_corpus_quote_memory(
    *,
    sqlite_cur: sqlite3.Cursor,
    shards_dir: Path | None = None,
    shard_docs: dict[str, dict[str, Any]] | None = None,
    learning_path: Path | None = None,
    out_path: Path | None = None,
    write: bool = True,
) -> dict[str, Any]:
    """Mine unambiguous verified direct-quote phrases across all shards into a compact JSON index."""
    eff_shards_dir = DEFAULT_SHARDS_DIR if shards_dir is None else shards_dir
    eff_learning = DEFAULT_LEARNING_PATH if learning_path is None else learning_path
    eff_out = DEFAULT_MEMORY_PATH if out_path is None else out_path
    docs: dict[str, dict[str, Any]] = {}
    unreadable_shards: list[str] = []
    if shard_docs is not None:
        docs = {str(k): dict(v) for k, v in shard_docs.items()}
    elif eff_shards_dir.exists():
        for sp in sorted(eff_shards_dir.rglob("*.json")):
            try:
                doc = json.loads(sp.read_text(encoding="utf-8"))
                if not isinstance(doc, dict):
                    raise ValueError(f"Expected JSON object in {sp}")
                mid = str(doc.get("maamar_id") or sp.stem)
                docs[mid] = doc
            except (OSError, ValueError) as exc:
                unreadable_shards.append(f"{sp}: {exc}")
                log.warning("Unreadable shard %s during quote-memory build: %s", sp, exc)

    if write and unreadable_shards:
        raise RuntimeError(
            f"Refusing to overwrite {eff_out}: {len(unreadable_shards)} unreadable shard(s) "
            f"(first: {unreadable_shards[0]})"
        )

    store: AdaptiveLearningStore | None = None
    if eff_learning is not None and Path(eff_learning).exists():
        store = AdaptiveLearningStore.load(eff_learning)
        if write and store.degraded:
            raise RuntimeError(f"Refusing to overwrite {eff_out}: adaptive learning store {eff_learning} is degraded")

    # Map signature tuple -> {sefaria_ref: {"mids": set, "roles": list, "cats": list, "sample": str}}
    sig_stats: dict[tuple[str, ...], dict[str, dict[str, Any]]] = defaultdict(dict)
    # Morphological core-stem bag signatures (catches inflected Chazal allusions like `והחשיכו עיני ישראל בגזירתם`)
    core_bag_stats: dict[tuple[str, ...], dict[str, dict[str, Any]]] = defaultdict(dict)
    # Track Tier >= TIER_EARLY_ACHARONIM secondary refs separately so they never win as standalone primary entries,
    # while still being captured in `canonical_over_refs` and `witness_canonical_map`.
    secondary_by_sig: dict[tuple[str, ...], set[str]] = defaultdict(set)
    hon_build = _load_honorific_abbr_set(eff_learning)
    non_cit_build = _load_non_citational_quote_memory_stems(eff_learning)
    reg_build = get_works_registry()
    for mid, doc in sorted(docs.items()):
        for cit in doc.get("citations") or []:
            mode = str(cit.get("citation_mode") or "")
            if mode not in ("direct_quote", "implicit_allusion"):
                continue
            ver = cit.get("verification") or {}
            if ver.get("status") != "verified_exact":
                continue
            acc_scores = ver.get("accuracy_scores")
            if mode == "implicit_allusion" and not isinstance(acc_scores, dict):
                continue
            if isinstance(acc_scores, dict):
                tier_s = acc_scores.get("triage_tier")
                comp_s = float(acc_scores.get("composite_score") or 0.0)
                if acc_scores.get("action_flags") or not (tier_s == "high" or (tier_s == "review" and comp_s >= 0.70)):
                    continue
            if cit.get("source_provider", "sefaria") != "sefaria" or not cit.get("source_text_available", True):
                continue
            sref = _canonicalize_midrash_ref(str(cit.get("sefaria_ref") or "").strip())
            if not sref:
                continue
            cit_cat = str(cit.get("category") or "")
            is_secondary_witness = (
                classify_witness_chronology(sref, cit_cat)[0] >= TIER_EARLY_ACHARONIM
                or reg_build.is_secondary_anthology_ref(sref)
                or sref.startswith(("Midrash Aggadah", "Midrash Lekach Tov"))
            )
            role = str(cit.get("usage_role") or "proof_text")
            for anc in [cit.get("source_anchor")] + list(cit.get("extra_anchors") or []):
                if not isinstance(anc, dict):
                    continue
                ex = str(anc.get("exact_text") or "").strip()
                if not ex:
                    continue
                if store is not None and store.is_non_citational_phrase(ex):
                    continue
                tok_spans = _tokenize_with_spans(ex, honorific_set=hon_build)
                toks = [st for _, _, _, st in tok_spans if st]
                if len(toks) < 2:
                    continue
                if not is_secondary_witness:
                    c_stems = list(
                        dict.fromkeys(
                            cs for _, _, raw_w, _ in tok_spans if (cs := _core_stem_for_tok(raw_w, hon_build))
                        )
                    )
                    if 3 <= len(c_stems) <= 6:
                        for i_cs in range(max(0, len(c_stems) - 3 + 1)):
                            sub_bag = tuple(sorted(c_stems[i_cs : i_cs + min(4, len(c_stems) - i_cs)]))
                            if len(sub_bag) >= 3 and len({s for s in sub_bag if s not in non_cit_build}) >= 2:
                                c_rec = core_bag_stats[sub_bag].setdefault(
                                    sref,
                                    {"mids": set(), "roles": [], "cats": [], "sample": trim_word_boundary(ex, 160)},
                                )
                                c_rec["mids"].add(mid)
                                c_rec["roles"].append(role)
                                if cit_cat:
                                    c_rec["cats"].append(cit_cat)
                # Extract 2..4 word contiguous content windows capped to avoid bloat
                for n in (3, 4):
                    for i in range(max(0, len(toks) - n + 1)):
                        sig = tuple(toks[i : i + n])
                        if len(set(sig)) < 2 or len({s for s in sig if s not in non_cit_build}) < 2:
                            continue
                        if is_secondary_witness:
                            secondary_by_sig[sig].add(sref)
                            continue
                        rec = sig_stats[sig].setdefault(
                            sref, {"mids": set(), "roles": [], "cats": [], "sample": trim_word_boundary(ex, 160)}
                        )
                        rec["mids"].add(mid)
                        rec["roles"].append(role)
                        if cit_cat:
                            rec["cats"].append(cit_cat)
                if len(toks) == 2 and len(set(toks)) == 2 and len({s for s in toks if s not in non_cit_build}) >= 2:
                    sig2 = tuple(toks)
                    if is_secondary_witness:
                        secondary_by_sig[sig2].add(sref)
                        continue
                    rec2 = sig_stats[sig2].setdefault(
                        sref, {"mids": set(), "roles": [], "cats": [], "sample": trim_word_boundary(ex, 160)}
                    )
                    rec2["mids"].add(mid)
                    rec2["roles"].append(role)
                    if cit_cat:
                        rec2["cats"].append(cit_cat)

    reg = get_works_registry()
    cat_priority = {c.citation_category: c.priority for c in reg.corpora.values()}

    df_cache: dict[str, int] = {}
    entries: list[dict[str, Any]] = []
    seen_sigs: set[tuple[str, ...]] = set()
    wmap_votes: dict[str, set[str]] = defaultdict(set)
    for sig, by_ref in sorted(sig_stats.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        canonical_over: list[str] = []
        if len(by_ref) == 1:
            sref, info = next(iter(by_ref.items()))
        else:
            scored: list[tuple[int, int, int, str, dict[str, Any]]] = []
            for r_cand, r_info in by_ref.items():
                top_cat = max(set(r_info["cats"]), key=r_info["cats"].count) if r_info["cats"] else ""
                c_tier, _ = classify_witness_chronology(r_cand, top_cat)
                c_prio = cat_priority.get(top_cat, 99)
                scored.append((c_tier, c_prio, -len(r_info["mids"]), r_cand, r_info))
            scored.sort()
            best_tier, best_prio, _, sref, info = scored[0]
            strictly_dominant = best_tier <= TIER_RISHONIM and all(
                (best_tier, best_prio) < (ot, op) for ot, op, _, _, _ in scored[1:]
            )
            if not strictly_dominant:
                continue  # Same-tier / same-category ties remain uncollapsed
            canonical_over = sorted(or_ref for _, _, _, or_ref, _ in scored[1:])
        mid_cnt = len(info["mids"])
        if len(sig) == 2 and mid_cnt < 2:
            continue
        min_df = min((_sqlite_rare_df(sqlite_cur, st, df_cache) for st in sig), default=9999)
        # Keep if repeated across >= 2 maamarim OR (rare lexical token df < 40 and >= 3 content words or 2 rare)
        qualifies = (len(sig) >= 3 and (mid_cnt >= 2 or min_df < 40)) or (
            len(sig) == 2 and min_df < 30 and mid_cnt >= 2
        )
        if not qualifies:
            continue
        if min_df >= 50:
            log_odds, _sm_df, canon_df = compute_prose_log_odds(str(info.get("sample") or ""), sqlite_cur=sqlite_cur)
            if log_odds >= 1.5 and canon_df <= 2:
                continue
        # Prefer shortest 3-word signature over longer 4-word extensions if same ref already covered
        if len(sig) == 4 and (sig[:3] in seen_sigs or sig[1:] in seen_sigs):
            continue
        seen_sigs.add(sig)
        top_role = max(set(info["roles"]), key=info["roles"].count)
        ent_out: dict[str, Any] = {
            "stems": list(sig),
            "sefaria_ref": sref,
            "default_role": top_role,
            "distinct_maamarim": mid_cnt,
            "min_sqlite_df": min_df if min_df < 9999 else None,
            "sample_he": info["sample"],
        }
        sec_extra = secondary_by_sig.get(sig, set())
        all_over = sorted((set(canonical_over) | sec_extra) - {sref})
        if all_over:
            ent_out["canonical_over_refs"] = all_over
            for sec_r in all_over:
                wmap_votes[sec_r].add(sref)
        entries.append(ent_out)

    # Merge promoted entries from AdaptiveLearningStore (`core_citation.learned_quote_witnesses`)
    if store is not None:
        learned_map = store.get_active_payloads("core_citation", "learned_quote_witnesses")
        for _k, payload in sorted(learned_map.items()):
            if not isinstance(payload, dict):
                continue
            stems = [str(s) for s in (payload.get("stems") or []) if s]
            sref = str(payload.get("sefaria_ref") or "").strip()
            if sref and classify_witness_chronology(sref, "")[0] >= TIER_EARLY_ACHARONIM:
                continue
            sample_he = str(payload.get("sample_he") or "")
            if sample_he and store.is_non_citational_phrase(sample_he):
                continue
            if len(stems) >= 2 and sref and tuple(stems) not in seen_sigs:
                seen_sigs.add(tuple(stems))
                entries.append(
                    {
                        "stems": stems,
                        "sefaria_ref": sref,
                        "default_role": str(payload.get("default_role") or "proof_text"),
                        "distinct_maamarim": int(payload.get("distinct_maamarim") or 2),
                        "min_sqlite_df": payload.get("min_sqlite_df"),
                        "sample_he": trim_word_boundary(str(payload.get("sample_he") or ""), 160),
                    }
                )

    core_stem_entries: list[dict[str, Any]] = []
    for c_sig, by_ref in sorted(core_bag_stats.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        if len(by_ref) != 1:
            continue
        sref, info = next(iter(by_ref.items()))
        mid_cnt = len(info["mids"])
        min_df = min((_sqlite_rare_df(sqlite_cur, st, df_cache) for st in c_sig), default=9999)
        if not ((mid_cnt >= 2 and min_df < 60) or (len(c_sig) >= 4 and min_df < 40)):
            continue
        top_role = max(set(info["roles"]), key=info["roles"].count)
        core_stem_entries.append(
            {
                "core_stems": list(c_sig),
                "sefaria_ref": sref,
                "default_role": top_role,
                "distinct_maamarim": mid_cnt,
                "min_sqlite_df": min_df if min_df < 9999 else None,
                "sample_he": info["sample"],
            }
        )

    witness_canonical_map = {
        sec_r: next(iter(prim_set)) for sec_r, prim_set in sorted(wmap_votes.items()) if len(prim_set) == 1
    }
    entries.sort(key=lambda e: (-len(e["stems"]), -e["distinct_maamarim"], e["sefaria_ref"], e["stems"]))
    core_stem_entries.sort(key=lambda e: (-len(e["core_stems"]), -e["distinct_maamarim"], e["sefaria_ref"]))
    witness_for_skip: dict[str, tuple[str, str]] = {}
    for ent_s in entries:
        s_ref = str(ent_s["sefaria_ref"])
        samp = str(ent_s.get("sample_he") or "")
        if s_ref and samp and s_ref not in witness_for_skip:
            w_ent = get_works_registry().lookup_any("segments", s_ref)
            tier_num, _yr = classify_witness_chronology(s_ref, "")
            stratum_cat = (w_ent.category if w_ent is not None else "") or f"tier_{tier_num}"
            witness_for_skip[s_ref] = (stratum_cat, samp)
    skipgram_postings = {
        h128: list(refs)
        for h128, refs in build_pruned_skipgram_postings(
            witness_for_skip, max_hits_per_stratum=5, min_idf_floor=1.8
        ).items()
    }
    mem_doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entry_count": len(entries),
        "core_stem_entry_count": len(core_stem_entries),
        "skipgram_entry_count": len(skipgram_postings),
        "witness_canonical_map": witness_canonical_map,
        "entries": entries,
        "core_stem_entries": core_stem_entries,
        "skipgram_postings": skipgram_postings,
    }
    if write and eff_out is not None:
        if eff_out.exists() and is_degraded_quote_memory(load_corpus_quote_memory(eff_out)) and not entries:
            raise RuntimeError(f"Refusing to overwrite degraded corpus quote memory {eff_out} with empty entries.")
        atomic_write_json(eff_out, mem_doc, indent=2)
    return mem_doc


def load_corpus_quote_memory(memory_path: Path | None = None) -> dict[str, Any]:
    """Load `corpus_quote_memory.json` cleanly, returning a degraded-flagged shell if corrupt."""
    eff_mem = Path(DEFAULT_MEMORY_PATH if memory_path is None else memory_path)
    if not eff_mem.exists():
        return {"schema_version": SCHEMA_VERSION, "entry_count": 0, "witness_canonical_map": {}, "entries": []}
    try:
        from .io import fast_loads

        doc = fast_loads(eff_mem.read_bytes())
        if isinstance(doc, dict) and isinstance(doc.get("entries"), list):
            return doc
        log.warning("Invalid corpus quote memory shape at %s; marking degraded.", eff_mem)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        log.warning("Failed reading corpus quote memory %s: %s", eff_mem, exc)
    return {
        "schema_version": SCHEMA_VERSION,
        "entry_count": 0,
        "witness_canonical_map": {},
        "entries": [],
        "_degraded": True,
    }


def is_degraded_quote_memory(memory_doc: Mapping[str, object]) -> bool:
    """Return True if `memory_doc` was flagged degraded due to an I/O or JSON parse error."""
    return bool(memory_doc.get("_degraded"))


_QUOTE_INDEX_CACHE: dict[
    int,
    tuple[
        dict[str, Any],
        tuple[int, int, int, str],
        dict[str, tuple[dict[str, Any], ...]],
        dict[str, tuple[tuple[dict[str, Any], frozenset[str]], ...]],
        dict[str, tuple[str, ...]],
    ],
] = {}
_QUOTE_INDEX_MAX = 8


def _get_compiled_quote_memory_index(
    memory_doc: dict[str, Any],
) -> tuple[
    dict[str, tuple[dict[str, Any], ...]],
    dict[str, tuple[tuple[dict[str, Any], frozenset[str]], ...]],
    dict[str, tuple[str, ...]],
]:
    entries = memory_doc.get("entries") or []
    core_entries = memory_doc.get("core_stem_entries") or []
    raw_skip = memory_doc.get("skipgram_postings") or {}
    doc_id = id(memory_doc)
    sig = (len(entries), len(core_entries), len(raw_skip), str(memory_doc.get("generated_at") or ""))
    cached = _QUOTE_INDEX_CACHE.get(doc_id)
    if cached is not None and cached[0] is memory_doc and cached[1] == sig:
        return cached[2], cached[3], cached[4]

    by_anchor_tmp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ent in entries:
        stems = ent.get("stems") or []
        if len(stems) >= 2:
            by_anchor_tmp[stems[1]].append(ent)
    by_anchor_stem = {k: tuple(v) for k, v in by_anchor_tmp.items()}

    by_core_tmp: dict[str, list[tuple[dict[str, Any], frozenset[str]]]] = defaultdict(list)
    for ce_ent in core_entries:
        c_list = ce_ent.get("core_stems") or []
        if len(c_list) >= 3:
            req_set = frozenset(c_list)
            for cst in c_list:
                by_core_tmp[cst].append((ce_ent, req_set))
    by_rare_core = {k: tuple(v) for k, v in by_core_tmp.items()}

    by_skipgram: dict[str, tuple[str, ...]] = {
        str(hk): tuple(str(r) for r in rv) for hk, rv in raw_skip.items() if isinstance(rv, (list, tuple)) and rv
    }
    if len(_QUOTE_INDEX_CACHE) >= _QUOTE_INDEX_MAX:
        _QUOTE_INDEX_CACHE.clear()
    _QUOTE_INDEX_CACHE[doc_id] = (memory_doc, sig, by_anchor_stem, by_rare_core, by_skipgram)
    return by_anchor_stem, by_rare_core, by_skipgram


def find_memory_quote_matches(raw_text: str, memory_doc: dict[str, Any]) -> list[tuple[int, int, str, str]]:
    """Find non-overlapping verified quote-memory spans inside `raw_text`.

    Returns `[(char_start, char_end, sefaria_ref, default_role), ...]`.
    """
    entries = memory_doc.get("entries") or []
    core_entries = memory_doc.get("core_stem_entries") or []
    skip_entries = memory_doc.get("skipgram_postings") or {}
    if not raw_text or (not entries and not core_entries and not skip_entries):
        return []

    hon_match = _load_honorific_abbr_set()
    toks = _tokenize_with_spans(raw_text, honorific_set=hon_match)
    content_toks = [(i, cs, ce, raw, st) for i, (cs, ce, raw, st) in enumerate(toks) if st]
    if len(content_toks) < 2:
        return []

    by_anchor_stem, by_rare_core, by_skipgram = _get_compiled_quote_memory_index(memory_doc)

    hits: list[tuple[int, int, str, str]] = []
    for c_pos, (_ti, _cs, _ce, _raw, st1) in enumerate(content_toks):
        cands = by_anchor_stem.get(st1)
        if not cands or c_pos == 0:
            continue
        for ent in cands:
            stems = ent["stems"]
            n = len(stems)
            if c_pos - 1 + n > len(content_toks):
                continue
            window = [content_toks[c_pos - 1 + k] for k in range(n)]
            # Require content tokens to be reasonably close in segment token indices (no cross-paragraph matches)
            if window[-1][0] - window[0][0] > n + 3:
                continue
            if not _stem_equiv(window[0][4], stems[0]):
                continue
            if all(_stem_equiv(window[k][4], stems[k]) for k in range(1, n)):
                cs_span = window[0][1]
                ce_span = window[-1][2]
                while cs_span < ce_span and raw_text[cs_span] in '(["״”’':
                    cs_span += 1
                while ce_span > cs_span and raw_text[ce_span - 1] in '.,;:?!)]"״“‘':
                    ce_span -= 1
                if ce_span > cs_span:
                    sample_wit = str(ent.get("sample_he") or "")
                    if sample_wit:
                        from .citation_matcher import (
                            recover_leading_witness_particles,
                            recover_trailing_witness_tokens,
                        )

                        cs_span = recover_leading_witness_particles(raw_text, cs_span, ce_span, sample_wit)
                        ce_span = recover_trailing_witness_tokens(raw_text, cs_span, ce_span, sample_wit)
                    hits.append((cs_span, ce_span, ent["sefaria_ref"], ent.get("default_role", "proof_text")))

    # Inflection-tolerant morphological core-stem window match (e.g. `והחשיכו עיני ישראל בגזירתם` -> `Bereshit Rabbah 2:4`)
    if core_entries:
        core_toks = [
            (i, cs, ce, raw, cst)
            for i, (cs, ce, raw, _st) in enumerate(toks)
            if (cst := _core_stem_for_tok(raw, hon_match))
        ]
        if len(core_toks) >= 3:
            seen_core_hits: set[tuple[int, int, str]] = set()
            for idx_ct, (ti, _cs_i, _ce_i, _raw_i, cst) in enumerate(core_toks):
                cand_ents = by_rare_core.get(cst)
                if not cand_ents:
                    continue
                for ce_ent, req_set in cand_ents:
                    win_end = min(len(core_toks), idx_ct + len(req_set) + 3)
                    matched_toks = [
                        ct for ct in core_toks[idx_ct:win_end] if ct[4] in req_set and (ct[0] - ti) <= len(req_set) + 4
                    ]
                    matched_stems = {ct[4] for ct in matched_toks}
                    if req_set <= matched_stems and matched_toks:
                        cs_span = matched_toks[0][1]
                        ce_span = matched_toks[-1][2]
                        while cs_span < ce_span and raw_text[cs_span] in '(["״”’':
                            cs_span += 1
                        while ce_span > cs_span and raw_text[ce_span - 1] in '.,;:?!)]"״“‘':
                            ce_span -= 1
                        hk = (cs_span, ce_span, ce_ent["sefaria_ref"])
                        if ce_span > cs_span and hk not in seen_core_hits:
                            seen_core_hits.add(hk)
                            hits.append(
                                (cs_span, ce_span, ce_ent["sefaria_ref"], ce_ent.get("default_role", "proof_text"))
                            )

    # 128-bit 3-of-4 consonantal skeleton skip-gram lookup using identical consonantal_skeleton_token parity
    if by_skipgram:
        skip_toks: list[tuple[int, int, int, str]] = [
            (word_ord, m_w.start(), m_w.end(), sk_stem)
            for word_ord, m_w in enumerate(re.finditer(r"\S+", raw_text))
            if not _is_honorific_abbr_token(m_w.group(0), hon_match)
            for sk_stem in consonantal_skeleton_token(m_w.group(0))
        ]
        if len(skip_toks) >= 3:
            stems_only = [st[3] for st in skip_toks]
            for h128, kind, idx_a, idx_b in extract_skipgram_hashes(stems_only):
                if kind != "3of4":
                    continue
                cand_refs = by_skipgram.get(h128)
                if cand_refs and len(cand_refs) == 1 and (skip_toks[idx_b][0] - skip_toks[idx_a][0] <= 6):
                    cs_sp = skip_toks[idx_a][1]
                    ce_sp = skip_toks[idx_b][2]
                    while cs_sp < ce_sp and raw_text[cs_sp] in '(["״”’':
                        cs_sp += 1
                    while ce_sp > cs_sp and raw_text[ce_sp - 1] in '.,;:?!)]"״“‘':
                        ce_sp -= 1
                    if ce_sp > cs_sp:
                        hits.append((cs_sp, ce_sp, cand_refs[0], "proof_text"))

    # Filter idiom collisions ('שלח יד ב-' != 'שלח לפניו') and <=3-word non-predicative entity/place spans
    sample_by_ref_cqm = {
        str(e.get("sefaria_ref") or ""): str(e.get("sample_he") or "") for e in entries if e.get("sefaria_ref")
    }
    filtered_hits: list[tuple[int, int, str, str]] = []
    for cs_f, ce_f, ref_f, role_f in hits:
        span_f = raw_text[cs_f:ce_f]
        span_norm_f = norm_search_text(span_f)
        if re.search(r"\b[ובלכמשד]*שלחו?\s+יד\b", span_norm_f):
            wit_sample_f = norm_search_text(sample_by_ref_cqm.get(ref_f, ""))
            if "יד" not in wit_sample_f.split() and ref_f == "Genesis 46:28":
                continue
            if wit_sample_f and "יד" not in wit_sample_f.split():
                continue
        if len(span_norm_f.split()) <= 3 and count_predicative_quote_memory_stems(span_f) < 2:
            continue
        filtered_hits.append((cs_f, ce_f, ref_f, role_f))
    hits = filtered_hits

    # Deduplicate overlapping hits preferring longer spans
    hits.sort(key=lambda h: (-(h[1] - h[0]), h[0]))
    accepted: list[tuple[int, int, str, str]] = []
    for h in hits:
        if any(max(h[0], a[0]) < min(h[1], a[1]) for a in accepted):
            continue
        accepted.append(h)
    accepted.sort(key=lambda h: h[0])
    merged: list[tuple[int, int, str, str]] = []
    for cs_h, ce_h, ref_h, role_h in accepted:
        if merged and merged[-1][2] == ref_h and raw_text[merged[-1][1] : cs_h].strip() == "":
            prev_cs, _prev_ce, prev_ref, prev_role = merged[-1]
            merged[-1] = (prev_cs, max(_prev_ce, ce_h), prev_ref, prev_role)
        else:
            merged.append((cs_h, ce_h, ref_h, role_h))
    return merged


def main() -> int:
    ap = argparse.ArgumentParser(description="Build auto-mined Corpus Citation Memory index")
    ap.add_argument("--build", action="store_true", help="Mine shards and write local_db/corpus_quote_memory.json")
    ap.add_argument("--out", default=str(DEFAULT_MEMORY_PATH))
    args = ap.parse_args()
    if args.build:
        with open_readonly_or_empty_sqlite(DEFAULT_SQLITE_PATH) as con:
            res = build_corpus_quote_memory(sqlite_cur=con.cursor(), out_path=Path(args.out))
        print(f"Built corpus quote memory: {res['entry_count']} unambiguous entries -> {args.out}")
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
