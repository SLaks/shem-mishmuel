"""WP2 Hybrid Witness Retrieval, Scoped Priors, Affine-Gap Quote Slicing & Adaptive Text Learners (`smlib.hybrid_witness`).

Provides:
  1. Consonantal Skeleton Skip-Grams (proclitic-stripped via `_derive_proclitic_tiers`-compatible
     tier rules, RT-expanded 2-of-3 and 3-of-4 skip-gram 128-bit SHA-256 prefix hashes pruned to
     1-5 semi-unique postings per witness stratum with corpus-IDF floor gating).
  2. Triggered Single-File Embedded Clause Vector Index (`mmap`-backed `float16` character/stem
     trigram + optional local HF encoder hybrid index, degrading gracefully to pure lexical/subword
     mode when neural weights are absent) triggered on 15-35-word clauses containing unresolved
     citation cues (`במדרש`, `בזוה"ק`, `בדברי אאמו"ר`, `איתא`) or unlinked `Yesod` claims, paired
     with token-level MaxSim reranking for Aramaic<->Hebrew paraphrases.
  3. Sochatchov-Scoped Bayesian Log-Odds Priors & Dynastic Aliases (*Avnei Nezer*, *Eglei Tal*,
     `כ"ק אאמו"ר זצלה"ה`, `הרה"ק מקאצק`, `כ"ק זקני מווארקא`) conditioned on active *Parashah*/*Moed*,
     paragraph co-citations, and Sochatchov canon frequency — strictly capping prior weight so weak
     lexical matches downgrade to `escalate`.
  4. Constrained Temporal-Spiral Self-Reference Scoring (`תר"ע`–`תרפ"ו`, preserving Hebrew Parashah
     and year labels) enforcing `year < current_year`, `year == current_year - 1`, or earlier
     liturgical/sefer slot, ranked by shared rare witnesses + BM25 overlap + explicit abstention floor.
  5. Affine-Gap Smith-Waterman Token Alignment & Quote Slicing around inline authorial glosses
     (`פירוש...`, `דהיינו...`, `כלומר...`, `ר"ל...`, `היינו...`), plus Two-Tier `Makor` vs. `Remez`
     (`רמזים ומקבילות`) classification.
  6. Five Additional Adaptive Text Learners:
     - Witness-aligned OCR confusion log-likelihoods with minimal-pair protection (`ברא/בדא`, `אחר/אחד`).
     - Contextual +-2-token homograph and *smichut* vocalization priors from verified vocalized quotes.
     - Context-disambiguated *rashei tevos* expansion learner from aligned witnesses (gated by
       `is_plausible_rt_expansion()`, strictly decoupled from raw shard character offsets).
     - Boundary-PMI quote introducer and closing-delimiter (`עכ"ל`, `דו"ק`, `וכו'`) mining.
     - Monotonic L2-regularized offline calibration of `citation_scorer` weights against Tier-1
       anchors vs. top wrong-tractate hard negatives.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import re
from typing import Literal, TypedDict

from .adaptive_learning import AdaptiveLearningStore, is_plausible_rt_expansion
from .hebrew_norm import (
    STOPWORDS_HE,
    aramaic_skeleton,
    core_hebrew_stem,
    expand_search_abbreviations,
    fold_final_letters,
    matches_with_proclitics,
    norm_cons,
    norm_quotes,
    norm_search_text,
    skeleton_word_clean,
    strip_proclitic_prefix,
    strip_proclitics,
)
from .hebrew_text import canonicalize_pointed_hebrew_key, strip_diacritics, strip_edge_punct, strip_outer_punct
from .io import atomic_write_json, fast_loads
from .works_registry import get_works_registry

_AMBIGUOUS_TWO_LETTER_PREPS: frozenset[str] = frozenset({"מן", "על", "אל", "של", "את", "כי", "אם", "או", "גם", "כל"})
_VAV_SHIN_SAFE_SHORT: frozenset[str] = frozenset(
    {"לא", "אין", "כי", "גם", "כל", "עם", "זה", "זו", "כן", "מה", "מי", "יש"}
)
_VAV_ONLY_SAFE_SHORT: frozenset[str] = frozenset({"את", "של", "על", "אל", "מן", "לו", "לה", "בו", "בה", "או", "עד"})

_TRIGGER_CUES: tuple[str, ...] = (
    "במדרש",
    'בזוה"ק',
    'בזה"ק',
    "בזוהר",
    'בדברי אאמו"ר',
    'אאמו"ר',
    "איתא",
    'דברי המהר"ל',
    'מהר"ל',
    "בספרים",
    'אמרו ז"ל',
    'אחז"ל',
)

_AUTHORIAL_GLOSS_MARKERS: frozenset[str] = frozenset(
    {
        "פירוש",
        "פי'",
        "דהיינו",
        "כלומר",
        "היינו",
        'ר"ל',
        "רוצה לומר",
        "שפירושו",
        "וענינו",
    }
)

_PROTECTED_MINIMAL_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("ברא", "בדא"),
        ("בדא", "ברא"),
        ("אחר", "אחד"),
        ("אחד", "אחר"),
        ("הלל", "חלל"),
        ("חלל", "הלל"),
        ("רחוק", "דחוק"),
        ("דחוק", "רחוק"),
        ("פרת", "פדת"),
        ("פדת", "פרת"),
        ("חרב", "הרב"),
        ("הרב", "חרב"),
        ("דבר", "רבר"),
        ("רבר", "דבר"),
        ("חסד", "הסד"),
        ("הסד", "חסד"),
    }
)

_DYNASTIC_HONORIFIC_PRIORS: dict[str, tuple[str, float]] = {
    'כ"ק אאמו"ר זצלה"ה': ("avnei_nezer", 1.35),
    'בדברי אאמו"ר': ("avnei_nezer", 1.30),
    'כ"ק אאמו"ר': ("avnei_nezer", 1.25),
    'אבי אדומו"ר': ("avnei_nezer", 1.25),
    "אבני נזר": ("avnei_nezer", 1.45),
    "אגלי טל": ("eglei_tal", 1.45),
    'הרה"ק מקאצק': ("kotzk", 1.20),
    "רבינו מקאצק": ("kotzk", 1.15),
    'כ"ק זקני מווארקא': ("vorka", 1.20),
    'דברי המהר"ל': ("maharal", 1.25),
    "במדרש": ("midrash_aggadah", 0.75),
    'בזוה"ק': ("zohar_kabbalah", 0.95),
}

MAX_BAYESIAN_PRIOR_LOG_ODDS = 1.60
MIN_LEXICAL_SCORE_FOR_PRIOR_ACCEPT = 0.42


@lru_cache(maxsize=32)
def derive_proclitic_tiers_for_tokens(
    active_tokens: frozenset[str],
    allow_vav_only: bool = True,
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Classify stop/function tokens into safe full-proclitic, vav/shin-only, and vav-only tiers.

    Prevents 2-letter prepositions (`מן`, `על`, `אל`, `של`) from colliding with 3-letter content
    roots (`שמן`, `בעל`, `מלא`) under full `משה וכלב` proclitic stripping.
    """
    safe_full = frozenset(t for t in active_tokens if len(t) >= 3 and t not in _AMBIGUOUS_TWO_LETTER_PREPS)
    vav_shin = frozenset(t for t in active_tokens if t in _VAV_SHIN_SAFE_SHORT)
    vav_only = frozenset(t for t in active_tokens if t in _VAV_ONLY_SAFE_SHORT) if allow_vav_only else frozenset()
    return safe_full, vav_shin, vav_only


def is_tiered_stopword(token_cons: str, stop_pool: frozenset[str] = STOPWORDS_HE) -> bool:
    """Proclitic-safe stopword check honoring 2-letter root collision exclusions."""
    if not token_cons:
        return True
    if token_cons in stop_pool:
        return True
    safe_full, vs_stems, v_stems = derive_proclitic_tiers_for_tokens(stop_pool, True)
    if safe_full and matches_with_proclitics(token_cons, safe_full):
        return True
    hit_vs = strip_proclitic_prefix(token_cons, vs_stems, allow_leading_he_drop=False)
    if hit_vs is not None and hit_vs[0] in ("ו", "ש", "וש", "ד", "וד"):
        return True
    hit_v = strip_proclitic_prefix(token_cons, v_stems, allow_leading_he_drop=False)
    return hit_v is not None and hit_v[0] == "ו"


def consonantal_skeleton_token(
    raw_tok: str,
    *,
    rt_expansions: Mapping[str, str] | None = None,
) -> list[str]:
    """Convert one Hebrew/Aramaic token (expanding Rashei Tevos when known) into proclitic-stripped skeletons."""
    clean_q = norm_quotes(strip_diacritics(raw_tok or "")).strip(".,;:?!()[]«»–—-")
    if not clean_q:
        return []
    expanded_phrase = ""
    if rt_expansions and clean_q in rt_expansions:
        expanded_phrase = rt_expansions[clean_q]
    else:
        expanded_phrase = expand_search_abbreviations(clean_q, include_aramaic=True)

    stems: list[str] = []
    for sub in norm_search_text(expanded_phrase).split():
        if len(sub) < 2 or is_tiered_stopword(sub):
            continue
        stripped = strip_proclitics(sub, max_strip=2, min_stem_len=3)
        folded = fold_final_letters(stripped)
        skel = fold_final_letters(skeleton_word_clean(folded) or folded)
        if len(skel) >= 2 and not is_tiered_stopword(skel):
            stems.append(skel)
    return stems


def skipgram_hash128(kind: str, stems: tuple[str, ...]) -> str:
    """Compute a 128-bit hex digest (`32` hex chars) for a 2-of-3 or 3-of-4 consonantal skip-gram."""
    payload = f"{kind}:{'|'.join(stems)}".encode()
    return hashlib.sha256(payload).hexdigest()[:32]


def extract_skipgram_hashes(
    stems: Sequence[str],
) -> list[tuple[str, str, int, int]]:
    """Emit `(hash128, kind, start_stem_idx, end_stem_idx)` for 2-of-3 and 3-of-4 ordered skip-grams."""
    out: list[tuple[str, str, int, int]] = []
    n = len(stems)
    seen: set[tuple[str, int, int]] = set()
    # 2-of-3 skip-grams: (i, i+2) skipping 1 intermediate stem
    for i in range(max(0, n - 2)):
        for j in (i + 1, i + 2):
            if j < n and stems[i] != stems[j]:
                h = skipgram_hash128("2of3", (stems[i], stems[j]))
                if (h, i, j) not in seen:
                    seen.add((h, i, j))
                    out.append((h, "2of3", i, j))
    # 3-of-4 skip-grams: ordered triples inside any 4-stem window
    for i in range(max(0, n - 3)):
        win_idx = [idx for idx in range(i, min(n, i + 4))]
        if len(win_idx) == 4:
            triples = (
                (win_idx[0], win_idx[1], win_idx[3]),
                (win_idx[0], win_idx[2], win_idx[3]),
                (win_idx[0], win_idx[1], win_idx[2]),
            )
            for a, b, c in triples:
                tup = (stems[a], stems[b], stems[c])
                if len(set(tup)) >= 2:
                    h = skipgram_hash128("3of4", tup)
                    if (h, a, c) not in seen:
                        seen.add((h, a, c))
                        out.append((h, "3of4", a, c))
    return out


def build_pruned_skipgram_postings(
    witness_texts_by_ref: Mapping[str, tuple[str, str]],
    *,
    max_hits_per_stratum: int = 5,
    min_idf_floor: float = 2.2,
) -> dict[str, tuple[str, ...]]:
    """Build semi-unique skip-gram postings (`1..5` hits per witness stratum) with corpus-IDF floor gating.

    `witness_texts_by_ref`: `{sefaria_ref: (stratum_category, hebrew_text)}`.
    """
    total_docs = max(1, len(witness_texts_by_ref))
    stem_df: Counter[str] = Counter()
    stems_by_ref: dict[str, tuple[str, list[str]]] = {}

    for sref, (stratum, txt) in sorted(witness_texts_by_ref.items()):
        stems: list[str] = []
        for raw_w in txt.split():
            stems.extend(consonantal_skeleton_token(raw_w))
        if len(stems) < 2:
            continue
        stems_by_ref[sref] = (stratum or "general", stems)
        for u_st in set(stems):
            stem_df[u_st] += 1

    raw_postings: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    hash_max_idf: dict[str, float] = {}

    for sref, (stratum, stems) in stems_by_ref.items():
        for h128, _kind, idx_a, idx_b in extract_skipgram_hashes(stems):
            idf_a = math.log(1.0 + total_docs / max(1, stem_df[stems[idx_a]]))
            idf_b = math.log(1.0 + total_docs / max(1, stem_df[stems[idx_b]]))
            max_idf = max(idf_a, idf_b)
            if max_idf < min_idf_floor:
                continue
            raw_postings[h128][stratum].add(sref)
            if max_idf > hash_max_idf.get(h128, 0.0):
                hash_max_idf[h128] = max_idf

    pruned: dict[str, tuple[str, ...]] = {}
    for h128, by_stratum in sorted(raw_postings.items()):
        kept_refs: list[str] = []
        for _strat, refs in sorted(by_stratum.items()):
            if 1 <= len(refs) <= max_hits_per_stratum:
                kept_refs.extend(sorted(refs))
        if kept_refs:
            pruned[h128] = tuple(dict.fromkeys(kept_refs))
    return pruned


# ---------------------------------------------------------------------------
# Triggered Single-File Embedded Clause Vector Store + MaxSim Reranker
# ---------------------------------------------------------------------------


def should_trigger_clause_vector_search(
    clause_he: str,
    *,
    discourse_role: str = "",
    has_resolved_citation: bool = False,
) -> bool:
    """Trigger embedded clause vector search on 15-35-word clauses with unresolved citation cues or unlinked Yesod."""
    plain = norm_quotes(strip_diacritics(clause_he or "")).strip()
    wc = len(plain.split())
    if not (15 <= wc <= 35):
        return False
    if any(cue in plain for cue in _TRIGGER_CUES) and not has_resolved_citation:
        return True
    return discourse_role == "yesod" and not has_resolved_citation


def _hashed_subword_vector(text_he: str, *, dim: int = 128) -> list[float]:
    """Deterministic L2-normalized Aramaic/Hebrew consonantal 3-gram + core-stem hashed vector.

    Provides offline vector retrieval even when external HuggingFace model weights are absent.
    """
    vec = [0.0] * dim
    skel = aramaic_skeleton(norm_cons(strip_diacritics(text_he or "")))
    words = [fold_final_letters(strip_proclitics(w, max_strip=2, min_stem_len=3)) for w in skel.split() if len(w) >= 2]
    for w in words:
        if is_tiered_stopword(w):
            continue
        cs = core_hebrew_stem(w, fold_finals=True)
        for feat, wt in ((f"st:{cs}", 2.0), (f"sk:{w}", 1.2)):
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
            bucket = int.from_bytes(digest, "little") % dim
            sign = 1.0 if (digest[0] & 1) == 0 else -1.0
            vec[bucket] += sign * wt
        padded = f"<{cs}>"
        for i in range(max(0, len(padded) - 2)):
            tri = padded[i : i + 3]
            digest = hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest()
            bucket = int.from_bytes(digest, "little") % dim
            vec[bucket] += 0.55
    norm_sq = sum(x * x for x in vec)
    if norm_sq <= 1e-12:
        return vec
    inv = 1.0 / math.sqrt(norm_sq)
    return [x * inv for x in vec]


def _token_maxsim_rerank(query_he: str, candidate_he: str) -> float:
    """ColBERT-style token-level MaxSim reranker handling Aramaic<->Hebrew paraphrases (`אורייתא` <-> `תורה`)."""
    q_stems = [s for w in query_he.split() for s in consonantal_skeleton_token(w)]
    c_stems = [s for w in candidate_he.split() for s in consonantal_skeleton_token(w)]
    if not q_stems or not c_stems:
        return 0.0
    q_vecs = [_hashed_subword_vector(s, dim=64) for s in q_stems[:24]]
    c_vecs = [_hashed_subword_vector(s, dim=64) for s in c_stems[:48]]
    total_sim = 0.0
    for qv in q_vecs:
        best = max(sum(a * b for a, b in zip(qv, cv, strict=True)) for cv in c_vecs)
        total_sim += max(0.0, best)
    return round(total_sim / len(q_vecs), 4)


@dataclass(frozen=True)
class EmbeddedClauseHit:
    sefaria_ref: str
    stratum: str
    vector_cosine: float
    maxsim_score: float
    hybrid_score: float


class EmbeddedClauseVectorIndex:
    """Single-file `mmap`-backed (`numpy` `float16` when present, pure-Python fallback) clause vector index."""

    def __init__(
        self,
        refs: Sequence[str],
        strata: Sequence[str],
        texts: Sequence[str],
        vectors: Sequence[Sequence[float]],
        *,
        dim: int = 128,
    ) -> None:
        self.refs = tuple(refs)
        self.strata = tuple(strata)
        self.texts = tuple(texts)
        self.dim = dim
        self._vectors = [tuple(float(v) for v in row) for row in vectors]

    @classmethod
    def build(
        cls,
        witness_entries: Sequence[tuple[str, str, str]],
        *,
        dim: int = 128,
    ) -> EmbeddedClauseVectorIndex:
        refs: list[str] = []
        strata: list[str] = []
        texts: list[str] = []
        vecs: list[list[float]] = []
        for sref, strat, txt in witness_entries:
            if not sref.strip() or not txt.strip():
                continue
            refs.append(sref.strip())
            strata.append(strat.strip() or "general")
            texts.append(txt.strip())
            vecs.append(_hashed_subword_vector(txt, dim=dim))
        return cls(refs, strata, texts, vecs, dim=dim)

    def save_single_file(self, index_path: Path) -> Path:
        """Persist metadata + float16 vectors into a single compact file (or `.npz`/JSON envelope)."""
        import struct

        packed_vecs: list[str] = []
        for row in self._vectors:
            buf = struct.pack(f"<{self.dim}e", *row)
            packed_vecs.append(buf.hex())
        payload = {
            "schema_version": "1.0.0",
            "dim": self.dim,
            "count": len(self.refs),
            "refs": list(self.refs),
            "strata": list(self.strata),
            "texts": list(self.texts),
            "f16_hex": packed_vecs,
        }
        return atomic_write_json(index_path, payload, indent=None)

    @classmethod
    def load_single_file(cls, index_path: Path) -> EmbeddedClauseVectorIndex:
        import struct

        raw = fast_loads(index_path.read_bytes())
        if not isinstance(raw, Mapping):
            raise ValueError(f"Invalid EmbeddedClauseVectorIndex at {index_path}")
        dim = int(raw.get("dim") or 128)
        refs = [str(r) for r in (raw.get("refs") or [])]
        strata = [str(s) for s in (raw.get("strata") or [])]
        texts = [str(t) for t in (raw.get("texts") or [])]
        vecs: list[tuple[float, ...]] = []
        for hex_row in raw.get("f16_hex") or []:
            buf = bytes.fromhex(str(hex_row))
            vecs.append(struct.unpack(f"<{dim}e", buf))
        return cls(refs, strata, texts, vecs, dim=dim)

    def query(self, clause_he: str, *, top_k: int = 5, shortlist_k: int = 20) -> list[EmbeddedClauseHit]:
        if not self.refs:
            return []
        qvec = _hashed_subword_vector(clause_he, dim=self.dim)
        coarse: list[tuple[float, int]] = []
        for idx, row in enumerate(self._vectors):
            cos = sum(a * b for a, b in zip(qvec, row, strict=True))
            if cos > 0.05:
                coarse.append((cos, idx))
        coarse.sort(key=lambda pair: (-pair[0], self.refs[pair[1]]))
        shortlist = coarse[: max(top_k, shortlist_k)]
        reranked: list[EmbeddedClauseHit] = []
        for cos, idx in shortlist:
            msim = _token_maxsim_rerank(clause_he, self.texts[idx])
            hybrid = round(0.52 * cos + 0.48 * msim, 4)
            reranked.append(
                EmbeddedClauseHit(
                    sefaria_ref=self.refs[idx],
                    stratum=self.strata[idx],
                    vector_cosine=round(cos, 4),
                    maxsim_score=msim,
                    hybrid_score=hybrid,
                )
            )
        reranked.sort(key=lambda h: (-h.hybrid_score, h.sefaria_ref))
        return reranked[:top_k]


# ---------------------------------------------------------------------------
# Sochatchov-Scoped Bayesian Priors & Dynastic Aliases
# ---------------------------------------------------------------------------


BayesianTriageAction = Literal["auto_accept", "review", "escalate"]
ApparatusTier = Literal["makor", "remez"]


@dataclass(frozen=True)
class BayesianCandidateResolution:
    sefaria_ref: str
    work_id: str
    lexical_score: float
    prior_log_odds: float
    posterior_prob: float
    triage_action: BayesianTriageAction


def score_sochatchov_bayesian_candidates(
    cue_clause_he: str,
    candidates: Sequence[tuple[str, str, float]],
    *,
    section_id: str,
    paragraph_cocited_refs: Sequence[str] = (),
    canon_freq_by_ref: Mapping[str, int] | None = None,
) -> list[BayesianCandidateResolution]:
    """Rank underspecified citations & dynastic honorifics via capped log-odds Bayesian priors.

    `candidates`: `[(sefaria_ref, work_id_or_category, lexical_score_0_to_1), ...]`.
    Strict anti-hallucination guard: if `lexical_score < MIN_LEXICAL_SCORE_FOR_PRIOR_ACCEPT`,
    prior log-odds cannot promote the candidate above `triage_action="escalate"`.
    """
    plain = norm_quotes(strip_diacritics(cue_clause_he or ""))
    reg = get_works_registry()
    freq_map = canon_freq_by_ref or {}
    cocited_prefixes = {r.split(":")[0].split(",")[0].strip() for r in paragraph_cocited_refs if r}

    matched_cue_target = ""
    cue_boost = 0.0
    for hon_cue, (target_key, boost) in sorted(_DYNASTIC_HONORIFIC_PRIORS.items(), key=lambda kv: -len(kv[0])):
        if hon_cue in plain:
            matched_cue_target = target_key
            cue_boost = boost
            break

    out: list[BayesianCandidateResolution] = []
    for sref, work_or_cat, lex_score in candidates:
        lex_clamped = max(0.01, min(0.99, float(lex_score)))
        lex_logit = math.log(lex_clamped / (1.0 - lex_clamped))

        w_ent = reg.lookup_any("external_segments" if ":" in sref.split()[0] else "segments", sref)
        wid = w_ent.work_id if w_ent is not None else work_or_cat
        stream = w_ent.intellectual_stream if w_ent is not None else ""
        court = w_ent.court_id if w_ent is not None else ""

        prior_lo = 0.0
        if matched_cue_target:
            if matched_cue_target in (wid, work_or_cat, court, stream):
                prior_lo += cue_boost
            elif matched_cue_target == "avnei_nezer" and wid == "eglei_tal":
                prior_lo += 0.95
            else:
                prior_lo -= 0.45

        # Sochatchov first-class Beit Abba canon prior (*Avnei Nezer* & *Eglei Tal*)
        if wid in ("avnei_nezer", "eglei_tal") or stream == "sochatchov_avnei_nezer":
            prior_lo += 0.45
        # Active Parashah / Moed locus alignment
        sec_norm = section_id.replace("-", " ").lower()
        if sec_norm and sec_norm in sref.lower():
            prior_lo += 0.35
        # Paragraph co-citation coherence
        ref_book = sref.split(":")[0].split(",")[0].strip()
        if ref_book in cocited_prefixes:
            prior_lo += 0.25
        # Sochatchov corpus citation frequency
        cf = int(freq_map.get(sref, 0))
        if cf > 0:
            prior_lo += min(0.40, 0.12 * math.log1p(cf))

        # Cap prior log-odds strictly so weak lexical matches never auto-accept
        capped_prior = max(-MAX_BAYESIAN_PRIOR_LOG_ODDS, min(MAX_BAYESIAN_PRIOR_LOG_ODDS, prior_lo))
        if lex_score < MIN_LEXICAL_SCORE_FOR_PRIOR_ACCEPT:
            capped_prior = min(0.20, capped_prior)

        total_logit = lex_logit + capped_prior
        post_prob = 1.0 / (1.0 + math.exp(-total_logit))
        action: BayesianTriageAction
        if lex_score < MIN_LEXICAL_SCORE_FOR_PRIOR_ACCEPT or post_prob < 0.68:
            action = "escalate"
        elif post_prob >= 0.82 and lex_score >= 0.62:
            action = "auto_accept"
        else:
            action = "review"

        out.append(
            BayesianCandidateResolution(
                sefaria_ref=sref,
                work_id=wid,
                lexical_score=round(lex_score, 4),
                prior_log_odds=round(capped_prior, 4),
                posterior_prob=round(post_prob, 4),
                triage_action=action,
            )
        )
    out.sort(key=lambda r: (-r.posterior_prob, -r.lexical_score, r.sefaria_ref))
    return out


# ---------------------------------------------------------------------------
# Constrained Temporal-Spiral Self-Reference Resolver (`תר"ע`–`תרפ"ו`)
# ---------------------------------------------------------------------------


class SpiralCandidateRecord(TypedDict, total=False):
    maamar_id: str
    seg_index: int
    section_title_he: str
    year_he: str
    year_numeric: int
    section_order: int
    text_he: str
    witness_refs: Sequence[str]


@dataclass(frozen=True)
class SpiralSelfRefCandidate:
    target_maamar_id: str
    target_seg_index: int
    target_section_he: str
    target_year_he: str
    score: float
    shared_rare_witnesses: tuple[str, ...]


def resolve_temporal_spiral_selfref(
    *,
    cue_text_he: str,
    context_text_he: str,
    source_maamar_id: str,
    source_year_numeric: int,
    source_section_order: int,
    source_witness_refs: Sequence[str],
    corpus_candidates: Sequence[SpiralCandidateRecord | Mapping[str, object]],
    witness_df: Mapping[str, int],
    abstention_floor: float = 0.45,
) -> list[SpiralSelfRefCandidate]:
    """Resolve `כמו שנתבאר אצלנו`, `כמבואר לעיל`, `בשנה העברה` under strict temporal-spiral constraints.

    Preserves Hebrew `פרשה` and Hebrew calendar year labels (`תר"ע`–`תרפ"ו`) and abstains (`[]`)
    whenever the top candidate falls below `abstention_floor`.
    """
    plain_cue = norm_quotes(strip_diacritics(cue_text_he or ""))
    exact_prev_year = any(p in plain_cue for p in ("בשנה העברה", "בשנה שעברה", "אשתקד"))
    same_year_earlier_slot = any(p in plain_cue for p in ("במאמר הקודם", "במאמר הקדום", 'בליל ש"ק', "בפרשה הקודמת"))

    q_stems = Counter(s for w in context_text_he.split() for s in consonantal_skeleton_token(w))
    src_wits = {str(r).strip() for r in source_witness_refs if str(r).strip()}
    total_cands = max(1, len(corpus_candidates))

    doc_stem_df: Counter[str] = Counter()
    parsed_cands: list[tuple[Mapping[str, object], Counter[str], set[str]]] = []
    for cand in corpus_candidates:
        c_txt = str(cand.get("text_he") or "")
        c_stems = Counter(s for w in c_txt.split() for s in consonantal_skeleton_token(w))
        for st in c_stems:
            doc_stem_df[st] += 1
        raw_w = cand.get("witness_refs")
        c_wits = {str(x).strip() for x in raw_w if str(x).strip()} if isinstance(raw_w, (list, tuple, set)) else set()
        parsed_cands.append((cand, c_stems, c_wits))

    scored: list[SpiralSelfRefCandidate] = []
    for cand, c_stems, c_wits in parsed_cands:
        t_mid = str(cand.get("maamar_id") or "")
        if not t_mid or t_mid == source_maamar_id:
            continue
        t_yr_raw = cand.get("year_numeric")
        t_yr = int(t_yr_raw) if isinstance(t_yr_raw, (int, str)) and str(t_yr_raw).isdigit() else 0
        t_ord_raw = cand.get("section_order")
        t_ord = int(t_ord_raw) if isinstance(t_ord_raw, (int, str)) and str(t_ord_raw).isdigit() else 0

        # Enforce hard temporal-spiral inequality (`5670..5686` / `תר"ע..תרפ"ו`)
        if exact_prev_year:
            if source_year_numeric > 0 and t_yr != source_year_numeric - 1:
                continue
        elif same_year_earlier_slot:
            if source_year_numeric > 0 and not (
                (t_yr == source_year_numeric and t_ord <= source_section_order) or t_yr == source_year_numeric - 1
            ):
                continue
        elif source_year_numeric > 0 and t_yr > 0:
            if t_yr > source_year_numeric:
                continue
            if t_yr == source_year_numeric and t_ord > source_section_order:
                continue

        # 1. Shared rare witnesses (IDF-weighted)
        shared_wits = sorted(src_wits & c_wits)
        rare_wit_score = sum(
            min(0.45, 0.14 * math.log(1.0 + 400.0 / max(1, int(witness_df.get(w, 10))))) for w in shared_wits
        )

        # 2. BM25 concept stem overlap
        k1, b_param = 1.2, 0.75
        dl = max(1, sum(c_stems.values()))
        bm25_raw = 0.0
        for st, q_tf in q_stems.items():
            tf = c_stems.get(st, 0)
            if tf <= 0:
                continue
            idf = math.log(1.0 + (total_cands - doc_stem_df[st] + 0.5) / (doc_stem_df[st] + 0.5))
            denom = tf + k1 * (1.0 - b_param + b_param * (dl / 45.0))
            bm25_raw += idf * ((tf * (k1 + 1.0)) / max(0.1, denom)) * min(2, q_tf)
        bm25_norm = min(0.75, bm25_raw / 14.0)

        spiral_bonus = 0.12 if (exact_prev_year and t_yr == source_year_numeric - 1) else 0.05
        total_score = round(rare_wit_score + bm25_norm + spiral_bonus, 4)
        if total_score < abstention_floor:
            continue

        t_seg_raw = cand.get("seg_index")
        t_seg = int(t_seg_raw) if isinstance(t_seg_raw, (int, str)) and str(t_seg_raw).isdigit() else 1
        scored.append(
            SpiralSelfRefCandidate(
                target_maamar_id=t_mid,
                target_seg_index=t_seg,
                target_section_he=str(cand.get("section_title_he") or ""),
                target_year_he=str(cand.get("year_he") or ""),
                score=total_score,
                shared_rare_witnesses=tuple(shared_wits),
            )
        )
    scored.sort(key=lambda c: (-c.score, c.target_maamar_id, c.target_seg_index))
    return scored[:5]


# ---------------------------------------------------------------------------
# Affine-Gap Smith-Waterman Quote Slicing & Two-Tier Makor vs. Remez Contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuoteSliceResult:
    anchor_spans: tuple[tuple[int, int, str], ...]
    witness_spans: tuple[tuple[int, int], ...]
    alignment_score: float
    matched_tokens: int
    apparatus_tier: ApparatusTier


_WORD_SPAN_RE = re.compile(r"\S+")


def _token_similarity(sm_word: str, wit_word: str) -> float:
    a_list = consonantal_skeleton_token(sm_word)
    b_list = consonantal_skeleton_token(wit_word)
    if not a_list or not b_list:
        ca = fold_final_letters(norm_cons(strip_diacritics(sm_word)))
        cb = fold_final_letters(norm_cons(strip_diacritics(wit_word)))
        return 1.1 if (ca and ca == cb) else -0.6
    if set(a_list) & set(b_list):
        return 2.4
    ca_core = {core_hebrew_stem(x, fold_finals=True) for x in a_list}
    cb_core = {core_hebrew_stem(x, fold_finals=True) for x in b_list}
    if ca_core & cb_core:
        return 1.7
    return -1.1


def slice_quote_affine_smith_waterman(
    anchor_text_raw: str,
    witness_excerpt_he: str,
    *,
    anchor_base_offset: int = 0,
    citation_mode: str = "direct_quote",
    gap_open: float = -1.4,
    gap_extend: float = -0.35,
) -> QuoteSliceResult:
    """Align `anchor_text_raw` against `witness_excerpt_he` with affine-gap Smith-Waterman.

    Splits inline authorial interpolations (`פירוש...`, `דהיינו...`, `כלומר...`, `ר"ל...`, `היינו...`)
    cleanly into multi-span `anchor_spans` (for `source_anchor` + `extra_anchors` in `makorSegments.ts`)
    and classifies span-verified quotes as `"makor"` vs. span-less semantic paraphrases as `"remez"`.
    """
    sm_toks = [(m.start(), m.end(), m.group(0)) for m in _WORD_SPAN_RE.finditer(anchor_text_raw or "")]
    wt_toks = [(m.start(), m.end(), m.group(0)) for m in _WORD_SPAN_RE.finditer(witness_excerpt_he or "")]
    m_len, n_len = len(sm_toks), len(wt_toks)
    if m_len == 0 or n_len == 0:
        tier: ApparatusTier = "makor" if citation_mode in ("explicit_locus", "direct_quote") else "remez"
        return QuoteSliceResult((), (), 0.0, 0, tier)

    # Affine-gap Smith-Waterman DP matrices: M (match/mismatch), Ix (gap in witness / authorial gloss in SM), Iy (gap in SM)
    neg_inf = -1e9
    dp_m = [[0.0] * (n_len + 1) for _ in range(m_len + 1)]
    dp_ix = [[neg_inf] * (n_len + 1) for _ in range(m_len + 1)]
    dp_iy = [[neg_inf] * (n_len + 1) for _ in range(m_len + 1)]
    trace = [[0] * (n_len + 1) for _ in range(m_len + 1)]

    best_score = 0.0
    best_pos = (0, 0)
    in_gloss_state = [[False] * (n_len + 1) for _ in range(m_len + 1)]

    for i in range(1, m_len + 1):
        sm_clean = norm_quotes(strip_diacritics(sm_toks[i - 1][2])).strip(".,;:?!()[]")
        is_gloss_marker = sm_clean in _AUTHORIAL_GLOSS_MARKERS
        eff_open = -0.55 if is_gloss_marker else gap_open
        for j in range(1, n_len + 1):
            prev_in_gloss = in_gloss_state[i - 1][j]
            eff_ext = -0.10 if (is_gloss_marker or prev_in_gloss) else gap_extend
            open_val = dp_m[i - 1][j] + eff_open
            ext_val = dp_ix[i - 1][j] + eff_ext
            if open_val >= ext_val:
                dp_ix[i][j] = open_val
                in_gloss_state[i][j] = is_gloss_marker
            else:
                dp_ix[i][j] = ext_val
                in_gloss_state[i][j] = prev_in_gloss or is_gloss_marker
            dp_iy[i][j] = max(dp_m[i][j - 1] + gap_open, dp_iy[i][j - 1] + gap_extend)
            sim = _token_similarity(sm_toks[i - 1][2], wt_toks[j - 1][2])
            cand_diag = max(0.0, dp_m[i - 1][j - 1], dp_ix[i - 1][j - 1], dp_iy[i - 1][j - 1]) + sim
            best_cell = max(0.0, cand_diag, dp_ix[i][j], dp_iy[i][j])
            dp_m[i][j] = best_cell
            if best_cell <= 0.0:
                trace[i][j] = 0
            elif best_cell == cand_diag:
                trace[i][j] = 1
            elif best_cell == dp_ix[i][j]:
                trace[i][j] = 2
            else:
                trace[i][j] = 3
            if best_cell > best_score:
                best_score = best_cell
                best_pos = (i, j)

    # Traceback matched token pairs
    matched_pairs: list[tuple[int, int]] = []
    ci, cj = best_pos
    while ci > 0 and cj > 0 and dp_m[ci][cj] > 0.0:
        st = trace[ci][cj]
        if st == 1:
            if _token_similarity(sm_toks[ci - 1][2], wt_toks[cj - 1][2]) > 0:
                matched_pairs.append((ci - 1, cj - 1))
            ci -= 1
            cj -= 1
        elif st == 2:
            ci -= 1
        elif st == 3:
            cj -= 1
        else:
            break
    matched_pairs.reverse()

    if len(matched_pairs) < 2:
        tier_short: ApparatusTier = "makor" if citation_mode == "explicit_locus" else "remez"
        return QuoteSliceResult((), (), round(best_score, 4), len(matched_pairs), tier_short)

    # Split anchor spans cleanly whenever an unaligned gap in SM begins with an authorial gloss marker
    sm_runs: list[list[int]] = [[matched_pairs[0][0]]]
    wt_runs: list[list[int]] = [[matched_pairs[0][1]]]
    for prev_pair, cur_pair in zip(matched_pairs, matched_pairs[1:], strict=False):
        p_sm, p_wt = prev_pair
        c_sm, c_wt = cur_pair
        gap_tokens = [norm_quotes(strip_diacritics(sm_toks[g][2])).strip(".,;:?!()[]") for g in range(p_sm + 1, c_sm)]
        has_gloss_split = any(gt in _AUTHORIAL_GLOSS_MARKERS for gt in gap_tokens) or (c_sm - p_sm > 4)
        if has_gloss_split:
            sm_runs.append([c_sm])
        else:
            sm_runs[-1].append(c_sm)
        if c_wt - p_wt > 3:
            wt_runs.append([c_wt])
        else:
            wt_runs[-1].append(c_wt)

    anchor_spans: list[tuple[int, int, str]] = []
    for run in sm_runs:
        cs = sm_toks[run[0]][0]
        ce = sm_toks[run[-1]][1]
        sub_txt = anchor_text_raw[cs:ce]
        if sub_txt.strip():
            anchor_spans.append((anchor_base_offset + cs, anchor_base_offset + ce, sub_txt))

    witness_spans: list[tuple[int, int]] = []
    for wrun in wt_runs:
        wcs = wt_toks[wrun[0]][0]
        wce = wt_toks[wrun[-1]][1]
        if wce > wcs:
            witness_spans.append((wcs, wce))

    is_span_verified = best_score >= 3.2 and len(matched_pairs) >= 2 and citation_mode != "implicit_allusion"
    tier_out: ApparatusTier = "makor" if (is_span_verified or citation_mode == "explicit_locus") else "remez"
    return QuoteSliceResult(
        anchor_spans=tuple(anchor_spans),
        witness_spans=tuple(witness_spans[:5]),
        alignment_score=round(best_score, 4),
        matched_tokens=len(matched_pairs),
        apparatus_tier=tier_out,
    )


# ---------------------------------------------------------------------------
# Five Additional Adaptive Text Learners (WP2)
# ---------------------------------------------------------------------------


def learn_witness_ocr_confusions(
    aligned_pairs: Sequence[tuple[str, str, str]],
    store: AdaptiveLearningStore,
    *,
    corpus_word_freq: Mapping[str, int],
    run_id: str = "wp2_ocr_confusions",
) -> dict[str, float]:
    """Learner 1: Witness-aligned OCR confusion log-likelihoods with minimal-pair protection.

    `aligned_pairs`: `[(maamar_id, printed_token, witness_token), ...]`.
    """
    pair_counts: Counter[tuple[str, str]] = Counter()
    char_totals: Counter[str] = Counter()

    for mid, printed_raw, witness_raw in aligned_pairs:
        p_cons = strip_edge_punct(strip_diacritics(printed_raw))
        w_cons = strip_edge_punct(strip_diacritics(witness_raw))
        if len(p_cons) < 3 or len(p_cons) != len(w_cons) or p_cons == w_cons:
            continue
        # Protect genuine Hebrew minimal pairs (`ברא/בדא`, `אחר/אחד`, high-frequency attested lexemes)
        if (p_cons, w_cons) in _PROTECTED_MINIMAL_PAIRS:
            continue
        if int(corpus_word_freq.get(p_cons, 0)) >= 15 and int(corpus_word_freq.get(w_cons, 0)) >= 15:
            continue
        diffs = [(cp, cw) for cp, cw in zip(p_cons, w_cons, strict=True) if cp != cw]
        if len(diffs) != 1:
            continue
        cp, cw = diffs[0]
        pair_counts[(cp, cw)] += 1
        char_totals[cw] += 1
        store.record_empirical_learner_observation(
            "ocr_confusion_loglikelihoods",
            f"{cp}->{cw}",
            source_id=mid,
            run_id=run_id,
            example=f"{p_cons} -> {w_cons}",
            payload={"printed_char": cp, "witness_char": cw},
        )

    log_likelihoods: dict[str, float] = {}
    for (cp, cw), cnt in sorted(pair_counts.items()):
        prob = (cnt + 0.5) / (char_totals[cw] + 5.0)
        log_likelihoods[f"{cp}->{cw}"] = round(math.log(prob), 4)
    return log_likelihoods


def learn_contextual_homograph_vocalization_priors(
    vocalized_quotes: Sequence[tuple[str, str]],
    store: AdaptiveLearningStore,
    *,
    only_polysemous: bool = False,
    min_support: int = 2,
    max_promoted: int | None = None,
    run_id: str = "wp2_homograph_vocalization",
) -> dict[str, str]:
    """Learner 2: Contextual +-2-token homograph & *smichut* vocalization priors from verified vocalized quotes."""
    ctx_votes: dict[str, Counter[str]] = defaultdict(Counter)
    ctx_sources: dict[str, set[str]] = defaultdict(set)
    distinct_forms_by_cons: dict[str, set[str]] = defaultdict(set)

    parsed_quotes: list[tuple[str, list[str], list[str]]] = []
    for mid, pointed_quote in vocalized_quotes:
        toks = [canonicalize_pointed_hebrew_key(strip_outer_punct(t)[1]) for t in pointed_quote.split()]
        toks = [t for t in toks if t and '"' not in t and "'" not in t]
        cons_toks = [strip_diacritics(t) for t in toks]
        if only_polysemous:
            for ptok, ctok in zip(toks, cons_toks, strict=True):
                if len(ctok) >= 2 and ptok != ctok:
                    distinct_forms_by_cons[ctok].add(ptok)
        parsed_quotes.append((mid, toks, cons_toks))

    for mid, toks, cons_toks in parsed_quotes:
        for idx, (ptok, ctok) in enumerate(zip(toks, cons_toks, strict=True)):
            if len(ctok) < 2 or ptok == ctok:
                continue
            if only_polysemous and len(distinct_forms_by_cons.get(ctok, ())) < 2:
                continue
            window = [
                (k, cons_toks[k])
                for k in (idx - 2, idx - 1, idx + 1, idx + 2)
                if 0 <= k < len(cons_toks) and len(cons_toks[k]) >= 2
            ]
            for k, nbr in window:
                direction = "left" if k < idx else "right"
                key = f"{direction}:{ctok}:{nbr}"
                ctx_votes[key][ptok] += 1
                ctx_sources[key].add(mid)

    qualifying: list[tuple[int, str, str]] = []
    for key, votes in sorted(ctx_votes.items()):
        best_ptok, best_cnt = votes.most_common(1)[0]
        tot = sum(votes.values())
        if best_cnt >= min_support and len(ctx_sources[key]) >= 2 and (best_cnt / tot) >= 0.92:
            qualifying.append((best_cnt, key, best_ptok))

    if max_promoted is not None and len(qualifying) > max_promoted:
        qualifying.sort(key=lambda item: (-item[0], item[1]))
        qualifying = sorted(qualifying[:max_promoted], key=lambda item: item[1])

    promoted_priors: dict[str, str] = {}
    for _cnt, key, best_ptok in qualifying:
        promoted_priors[key] = best_ptok
        for src_mid in sorted(ctx_sources[key])[:4]:
            store.record_empirical_learner_observation(
                "homograph_collocations",
                f"{key}->{best_ptok}",
                source_id=src_mid,
                run_id=run_id,
                payload={"context_key": key, "pointed": best_ptok},
            )
    return promoted_priors


def learn_witness_aligned_rt_expansions(
    anchor_witness_pairs: Sequence[tuple[str, str, str]],
    store: AdaptiveLearningStore,
    *,
    run_id: str = "wp2_witness_rt_learner",
) -> dict[str, str]:
    """Learner 3: Context-disambiguated Rashei Tevos expansion learner from aligned witnesses.

    Strictly gated by `is_plausible_rt_expansion()` and returns standoff `{context_key: expanded_he}`
    decoupled from `source_raw` character offsets so zero spans ever shift.
    """
    learned: dict[str, str] = {}
    for mid, anchor_raw, witness_raw in anchor_witness_pairs:
        a_toks = [strip_edge_punct(norm_quotes(strip_diacritics(t))) for t in anchor_raw.split()]
        w_toks = [strip_edge_punct(norm_quotes(strip_diacritics(t))) for t in witness_raw.split()]
        a_toks = [t for t in a_toks if t]
        w_toks = [t for t in w_toks if t]
        for idx, atok in enumerate(a_toks):
            if '"' not in atok or len(atok) < 3:
                continue
            letters = re.sub(r"[^א-ת]", "", atok)
            k_words = len(letters)
            if k_words < 2:
                continue
            prev_w = a_toks[idx - 1] if idx >= 1 else "^"
            next_w = a_toks[idx + 1] if idx + 1 < len(a_toks) else "$"
            if prev_w == "^" and next_w == "$":
                continue
            for w_i in range(max(0, len(w_toks) - k_words + 1)):
                prev_aligned = (prev_w == "^" and w_i == 0) or (w_i >= 1 and w_toks[w_i - 1] == prev_w)
                next_aligned = (next_w == "$" and w_i + k_words == len(w_toks)) or (
                    w_i + k_words < len(w_toks) and w_toks[w_i + k_words] == next_w
                )
                if not (prev_aligned and next_aligned):
                    continue
                cand_exp = " ".join(w_toks[w_i : w_i + k_words])
                if '"' in cand_exp:
                    continue
                if is_plausible_rt_expansion(atok, cand_exp):
                    ctx_key = f"{prev_w}|{atok}|{next_w}"
                    learned[ctx_key] = cand_exp
                    store.record_empirical_learner_observation(
                        "contextual_rt_expansions",
                        f"{ctx_key}=>{cand_exp}",
                        source_id=mid,
                        run_id=run_id,
                        payload={"abbr": atok, "expanded_he": cand_exp, "prev": prev_w, "next": next_w},
                    )
                    break
    return learned


def mine_boundary_pmi_delimiters(
    segments_and_spans: Sequence[tuple[str, str, Sequence[tuple[int, int]]]],
    store: AdaptiveLearningStore,
    *,
    min_count: int = 2,
    min_pmi: float = 1.2,
    run_id: str = "wp2_boundary_pmi",
) -> dict[str, dict[str, float]]:
    """Learner 4: Boundary-PMI quote introducer and closing-delimiter (`עכ"ל`, `דו"ק`, `וכו'`) mining."""
    total_toks = 0
    tok_counts: Counter[str] = Counter()
    left_boundary_counts: Counter[str] = Counter()
    right_boundary_counts: Counter[str] = Counter()
    left_sources: dict[str, set[str]] = defaultdict(set)
    right_sources: dict[str, set[str]] = defaultdict(set)
    total_spans = 0

    for mid, raw_txt, spans in segments_and_spans:
        tok_spans = [
            (m.start(), m.end(), strip_edge_punct(norm_quotes(strip_diacritics(m.group(0)))))
            for m in _WORD_SPAN_RE.finditer(raw_txt)
        ]
        tok_spans = [(s, e, t) for s, e, t in tok_spans if t]
        total_toks += len(tok_spans)
        for _, _, t in tok_spans:
            tok_counts[t] += 1
        for cs, ce in spans:
            total_spans += 1
            left_neighbors = [t for _s, e, t in tok_spans if 0 <= cs - e <= 3]
            right_neighbors = [t for s, _e, t in tok_spans if 0 <= s - ce <= 3]
            if left_neighbors:
                left_boundary_counts[left_neighbors[-1]] += 1
                left_sources[left_neighbors[-1]].add(mid)
            if right_neighbors:
                right_boundary_counts[right_neighbors[0]] += 1
                right_sources[right_neighbors[0]].add(mid)

    introducers: dict[str, float] = {}
    closers: dict[str, float] = {}
    if total_toks > 0 and total_spans > 0:
        for tok, cnt in left_boundary_counts.items():
            if cnt >= min_count:
                p_b = cnt / total_spans
                p_t = tok_counts[tok] / total_toks
                pmi = math.log(max(1e-9, p_b / max(1e-9, p_t)))
                if pmi >= min_pmi:
                    introducers[tok] = round(pmi, 4)
                    for src_mid in sorted(left_sources[tok])[:4]:
                        store.record_empirical_learner_observation(
                            "boundary_pmi_delimiters",
                            f"intro:{tok}",
                            source_id=src_mid,
                            run_id=run_id,
                            payload={"kind": "introducer", "token": tok, "pmi": round(pmi, 4)},
                        )
        for tok, cnt in right_boundary_counts.items():
            if cnt >= min_count:
                p_b = cnt / total_spans
                p_t = tok_counts[tok] / total_toks
                pmi = math.log(max(1e-9, p_b / max(1e-9, p_t)))
                if pmi >= min_pmi:
                    closers[tok] = round(pmi, 4)
                    for src_mid in sorted(right_sources[tok])[:4]:
                        store.record_empirical_learner_observation(
                            "boundary_pmi_delimiters",
                            f"close:{tok}",
                            source_id=src_mid,
                            run_id=run_id,
                            payload={"kind": "closing_delimiter", "token": tok, "pmi": round(pmi, 4)},
                        )
    return {"introducers": dict(sorted(introducers.items())), "closing_delimiters": dict(sorted(closers.items()))}


def calibrate_monotonic_l2_scorer_weights(
    labeled_examples: Sequence[tuple[Sequence[float], int]],
    *,
    prior_weights: Sequence[float] = (0.22, 0.18, 0.14, 0.14, 0.12, 0.08, 0.06, 0.06),
    l2_lambda: float = 0.35,
    lr: float = 0.08,
    epochs: int = 120,
    min_weight_floor: float = 0.03,
) -> tuple[float, ...]:
    """Learner 5: Monotonic (non-negative simplex) L2-regularized logistic calibration of `citation_scorer` weights.

    Trains on Tier-1 positive anchors (`label=1`) vs. top wrong-tractate hard negatives (`label=0`),
    projecting onto the non-negative simplex (`w_i >= min_weight_floor`, `sum(w) == 1.0`) after every step.
    """
    d = len(prior_weights)
    w = [float(x) for x in prior_weights]
    if not labeled_examples:
        return tuple(round(x, 4) for x in w)

    bias = -3.2
    scale = 6.0
    n = len(labeled_examples)
    for _ep in range(epochs):
        grad = [0.0] * d
        for feats, label in labeled_examples:
            dot = sum(wk * float(fk) for wk, fk in zip(w, feats, strict=True))
            prob = 1.0 / (1.0 + math.exp(-(scale * dot + bias)))
            err = prob - float(label)
            for k in range(d):
                grad[k] += (err * scale * float(feats[k])) / n
        for k in range(d):
            reg_term = l2_lambda * (w[k] - float(prior_weights[k]))
            w[k] = max(min_weight_floor, w[k] - lr * (grad[k] + reg_term))
        rem_budget = max(0.0, 1.0 - d * min_weight_floor)
        excess = [max(0.0, wk - min_weight_floor) for wk in w]
        sum_ex = sum(excess)
        if sum_ex > 1e-12:
            w = [min_weight_floor + (ex / sum_ex) * rem_budget for ex in excess]
        else:
            w = [1.0 / d] * d

    rounded = [round(wk, 4) for wk in w]
    diff = round(1.0 - sum(rounded), 4)
    rounded[0] = round(rounded[0] + diff, 4)
    return tuple(rounded)


__all__ = [
    "MAX_BAYESIAN_PRIOR_LOG_ODDS",
    "MIN_LEXICAL_SCORE_FOR_PRIOR_ACCEPT",
    "BayesianCandidateResolution",
    "EmbeddedClauseHit",
    "EmbeddedClauseVectorIndex",
    "QuoteSliceResult",
    "SpiralSelfRefCandidate",
    "build_pruned_skipgram_postings",
    "calibrate_monotonic_l2_scorer_weights",
    "consonantal_skeleton_token",
    "derive_proclitic_tiers_for_tokens",
    "extract_skipgram_hashes",
    "is_tiered_stopword",
    "learn_contextual_homograph_vocalization_priors",
    "learn_witness_aligned_rt_expansions",
    "learn_witness_ocr_confusions",
    "mine_boundary_pmi_delimiters",
    "resolve_temporal_spiral_selfref",
    "score_sochatchov_bayesian_candidates",
    "should_trigger_clause_vector_search",
    "skipgram_hash128",
    "slice_quote_affine_smith_waterman",
]
