"""WP3 Teacher-Student Structural CRF & Intra-Paragraph Three-Span Blueprint Extractor (`smlib.structural_crf`).

Models Sochatchov *Shakla v'Tarya* discourse structure across both paragraph chains and
intra-paragraph sub-moves (`ב.1`, `ב.2`, `ב.3`):
  1. Length-bucketed (`short <= 3`, `medium 4..7`, `long >= 8`) linear-chain CRF with
     Viterbi decoding and Forward-Backward marginal posteriors (`P(role | x)`).
  2. Cue-independent structural features:
     - Normalized document position (`pos_ratio`),
     - Ring-composition opening-*pasuk* / catalyst stem echo (`opening_echo`),
     - Witness stratum transitions (Tanach/Chazal -> Zohar/Kabbalah/Beit Abba -> Halacha/Tanach),
     - Interrogative density and cyclic `tirutz -> kushya` re-entry (`ועוד קשה`, `ואכתי קשה`, `אך עדיין`),
     - Per-year (`תר"ע`–`תרפ"ו`) and per-genre (`parsha` vs `moed`) profile priors,
     - Boundary-PMI discourse opener mining & consonantal boundary hashes.
  3. Intra-paragraph Three-Span Blueprint extraction (`hinge_span`, `phrase_span`, `extent_span`)
     using 0-based whitespace word indices `[start_word_idx, end_word_idx]` plus 3-letter Hebrew
     consonantal checksums (`checksum_3cons`) and `resolves_step_id` resolution tethers.
  4. Corpus-level distribution health & checksum drift watchdogs for `validate_data.py`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import re

from .adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore, get_cached_learning_store
from .hebrew_norm import (
    STOPWORDS_HE,
    fold_final_letters,
    int_to_hebrew_gematria,
    norm_quotes,
    skeleton_word_clean,
    strip_proclitics,
)
from .hebrew_text import PUNCT_SEP_RE, strip_diacritics, strip_edge_punct

CRF_ROLES: tuple[str, ...] = (
    "opening",
    "kushya",
    "mashal",
    "yesod",
    "tirutz",
    "avodah",
)

_ROLE_TO_IDX: dict[str, int] = {r: idx for idx, r in enumerate(CRF_ROLES)}
_HE_CONSONANTS_RE = re.compile(r"[^א-ת]+")
_WORD_TOKEN_RE = re.compile(r"\S+")

# Clause-initial rhetorical hinge cues mapped to canonical blueprint roles
_HINGE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "kushya",
        (
            "אך יש להבין",
            "ויש להבין",
            "והנה קשה",
            "ועוד קשה",
            "ואכתי קשה",
            "אך קשה",
            "ולכאורה אינו מובן",
            "ולכאורה קשה",
            "אינו מובן",
            "ויש לדקדק",
            "ויש לעיין",
            "מדוע",
            "למה",
        ),
    ),
    (
        "mashal",
        (
            "משל למה הדבר דומה",
            "למשל",
            "דרך משל",
            "כמשל",
            "והמשל בזה",
        ),
    ),
    (
        "yesod",
        (
            "ואולם נראה לומר",
            "ונראה לומר",
            "אכן הענין הוא",
            "והענין הוא",
            "ויש לומר",
            'וי"ל',
            "דהנה ידוע",
            "והנה ידוע",
            "כי הנה",
            "כללא דמילתא",
        ),
    ),
    (
        "tirutz",
        (
            "ובזה יובן",
            "ומעתה יובן",
            "ולפי זה יובן",
            'ולפ"ז יובן',
            "ובזה מיושב",
            "ובזה יתבאר",
            "היוצא מזה",
            "ונמצא לפי זה",
            "וזהו פירוש הכתוב",
            "וזהו שאמר הכתוב",
        ),
    ),
    (
        "avodah",
        (
            "וכן בעבודת האדם",
            "ובעבודת ה'",
            "והנה כן הוא באדם",
            "וזהו לימוד גדול",
            'והשי"ת יעזרנו',
            "ויהי רצון",
        ),
    ),
)

_CYCLIC_KUSHYA_REENTRY_CUES: tuple[str, ...] = (
    "ועוד קשה",
    "ואכתי קשה",
    "אך עדיין",
    "ועדיין יש להבין",
    "ושוב קשה",
    "אלא דקשה",
)

# Base log-transition matrix T[prev_role][next_role] capturing Sochatchov Shakla v'Tarya grammar,
# explicitly permitting cyclic `tirutz -> kushya` and `yesod -> kushya` re-entry in multi-move maamarim.
_BASE_TRANSITIONS: dict[tuple[str, str], float] = {
    ("opening", "opening"): -0.4,
    ("opening", "kushya"): 1.35,
    ("opening", "mashal"): 0.35,
    ("opening", "yesod"): 0.65,
    ("opening", "tirutz"): -0.9,
    ("opening", "avodah"): -1.4,
    ("kushya", "opening"): -1.5,
    ("kushya", "kushya"): 0.75,
    ("kushya", "mashal"): 0.95,
    ("kushya", "yesod"): 1.40,
    ("kushya", "tirutz"): 0.85,
    ("kushya", "avodah"): -0.9,
    ("mashal", "opening"): -1.6,
    ("mashal", "kushya"): 0.20,
    ("mashal", "mashal"): 0.40,
    ("mashal", "yesod"): 1.35,
    ("mashal", "tirutz"): 1.05,
    ("mashal", "avodah"): 0.10,
    ("yesod", "opening"): -1.6,
    ("yesod", "kushya"): 0.45,  # nested sub-difficulty on the Yesod
    ("yesod", "mashal"): 0.65,
    ("yesod", "yesod"): 0.85,
    ("yesod", "tirutz"): 1.45,
    ("yesod", "avodah"): 0.60,
    ("tirutz", "opening"): -1.8,
    ("tirutz", "kushya"): 0.55,  # cyclic re-entry ("ועוד קשה" / second Kushya)
    ("tirutz", "mashal"): 0.20,
    ("tirutz", "yesod"): 0.50,
    ("tirutz", "tirutz"): 0.95,
    ("tirutz", "avodah"): 1.30,
    ("avodah", "opening"): -2.0,
    ("avodah", "kushya"): -0.6,
    ("avodah", "mashal"): -0.4,
    ("avodah", "yesod"): 0.10,
    ("avodah", "tirutz"): 0.40,
    ("avodah", "avodah"): 1.15,
}


@dataclass(frozen=True)
class WordSpanWithChecksum:
    start_word_idx: int
    end_word_idx: int
    checksum_3cons: str

    def to_dict(self) -> dict[str, object]:
        return {
            "word_range": [self.start_word_idx, self.end_word_idx],
            "checksum_3cons": self.checksum_3cons,
        }


@dataclass(frozen=True)
class BlueprintSubMove:
    step_id: str
    seg_index: int
    move_index: int
    sub_label_he: str
    stage: str
    summary_he: str
    boundary_hash: str
    hinge_span: WordSpanWithChecksum | None
    phrase_span: WordSpanWithChecksum
    extent_span: WordSpanWithChecksum
    resolves_step_id: str | None
    role_marginals: dict[str, float]

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "step_id": self.step_id,
            "seg_index": self.seg_index,
            "move_index": self.move_index,
            "sub_label_he": self.sub_label_he,
            "stage": self.stage,
            "summary_he": self.summary_he,
            "boundary_hash": self.boundary_hash,
            "phrase_span": self.phrase_span.to_dict(),
            "extent_span": self.extent_span.to_dict(),
            "role_marginals": dict(self.role_marginals),
        }
        if self.hinge_span is not None:
            out["hinge_span"] = self.hinge_span.to_dict()
        if self.resolves_step_id:
            out["resolves_step_id"] = self.resolves_step_id
        return out


def tokenize_segment_words(raw_or_pointed: str) -> list[tuple[int, int, str]]:
    """Split segment prose on whitespace (`\\S+`) preserving maqaf-joined words as 1 token.

    Matches `blueprintDomMapper.ts` `TreeWalker` whitespace word indexing 1-for-1 across
    both unpointed `source_raw` and vocalized `source_nikud`.
    """
    return [(m.start(), m.end(), m.group(0)) for m in _WORD_TOKEN_RE.finditer(raw_or_pointed or "")]


def compute_3cons_checksum(words: Sequence[str]) -> str:
    """Return the first 3 Hebrew letters (`[א-ת]`) across `words` after stripping nikud & punctuation."""
    joined = "".join(_HE_CONSONANTS_RE.sub("", strip_diacritics(w)) for w in words)
    return joined[:3]


def compute_boundary_consonantal_hash(words: Sequence[str]) -> str:
    """Content-addressed 12-hex consonantal boundary hash immune to nikud/punctuation re-runs."""
    head = [_HE_CONSONANTS_RE.sub("", strip_diacritics(w)) for w in words[:4]]
    tail = [_HE_CONSONANTS_RE.sub("", strip_diacritics(w)) for w in words[-3:]]
    payload = f"{'|'.join(head)}::{'|'.join(tail)}".encode()
    return hashlib.sha256(payload).hexdigest()[:12]


def _rare_content_stems(text_he: str) -> set[str]:
    cleaned = PUNCT_SEP_RE.sub(" ", norm_quotes(strip_diacritics(text_he or "")))
    out: set[str] = set()
    for raw_w in cleaned.split():
        w = strip_edge_punct(raw_w)
        if len(w) < 3 or w in STOPWORDS_HE:
            continue
        st = fold_final_letters(strip_proclitics(w, max_strip=2, min_stem_len=3))
        sk = fold_final_letters(skeleton_word_clean(st) or st)
        if len(sk) >= 3 and sk not in STOPWORDS_HE:
            out.add(sk)
    return out


def _length_bucket(body_seg_count: int) -> str:
    if body_seg_count <= 3:
        return "short"
    if body_seg_count <= 7:
        return "medium"
    return "long"


def _detect_leading_hinge(
    words: Sequence[str], start_idx: int, end_idx: int
) -> tuple[str | None, WordSpanWithChecksum | None]:
    """Check the first 12 words of `[start_idx, end_idx)` for an explicit rhetorical hinge phrase."""
    probe_end = min(end_idx, start_idx + 12)
    norm_words = [norm_quotes(strip_diacritics(w)).strip(".,;:?!()[]«»–—-”„“") for w in words[start_idx:probe_end]]
    for role, phrases in _HINGE_PATTERNS:
        for phr in sorted(phrases, key=len, reverse=True):
            p_toks = phr.split()
            plen = len(p_toks)
            for rel_i in range(max(0, len(norm_words) - plen + 1)):
                if rel_i > 5:
                    break
                window = norm_words[rel_i : rel_i + plen]
                if window == p_toks or (
                    plen >= 2
                    and window[0].endswith(p_toks[0])
                    and len(window[0]) <= len(p_toks[0]) + 1
                    and window[1:] == p_toks[1:]
                ):
                    hs = start_idx + rel_i
                    he = hs + plen
                    return role, WordSpanWithChecksum(hs, he, compute_3cons_checksum(words[hs:he]))
    return None, None


def _compute_emission_log_potentials(
    clause_text_he: str,
    *,
    pos_ratio: float,
    length_bucket: str,
    opening_stems: set[str],
    citation_categories: Sequence[str],
    existing_role_hint: str = "",
    year_numeric: int = 0,
    is_moed: bool = False,
    learned_openers: Mapping[str, tuple[str, float]] | None = None,
) -> list[float]:
    """Compute cue-independent + cue-aware unary log-potentials across `CRF_ROLES`."""
    plain = norm_quotes(strip_diacritics(clause_text_he or ""))
    stems = _rare_content_stems(plain)
    scores = [0.0] * len(CRF_ROLES)

    # 1. Normalized position priors calibrated per length bucket
    if pos_ratio <= 0.14:
        scores[_ROLE_TO_IDX["opening"]] += 1.25 if length_bucket != "short" else 0.75
        scores[_ROLE_TO_IDX["kushya"]] += 0.90
    elif pos_ratio <= 0.38:
        scores[_ROLE_TO_IDX["kushya"]] += 1.05
        scores[_ROLE_TO_IDX["mashal"]] += 0.45
        scores[_ROLE_TO_IDX["yesod"]] += 0.55
    elif pos_ratio <= 0.76:
        scores[_ROLE_TO_IDX["yesod"]] += 1.05
        scores[_ROLE_TO_IDX["mashal"]] += 0.55
        scores[_ROLE_TO_IDX["tirutz"]] += 0.75
    else:
        scores[_ROLE_TO_IDX["tirutz"]] += 1.15
        scores[_ROLE_TO_IDX["avodah"]] += 1.05

    # 2. Ring-composition opening-pasuk echo (cue-independent signal of Tirutz resolution!)
    if pos_ratio >= 0.45 and opening_stems and stems:
        echo_overlap = len(opening_stems & stems) / max(1, min(8, len(opening_stems)))
        if echo_overlap >= 0.25:
            scores[_ROLE_TO_IDX["tirutz"]] += min(1.35, 1.8 * echo_overlap)

    # 3. Witness stratum distribution shifts
    cats = set(citation_categories)
    if cats & {"zohar_kabbalah", "acharonim_chassidus"}:
        scores[_ROLE_TO_IDX["yesod"]] += 0.70
    if "tanach" in cats and pos_ratio <= 0.20:
        scores[_ROLE_TO_IDX["opening"]] += 0.55
    if cats & {"bavli", "midrash_aggadah"} and pos_ratio <= 0.40:
        scores[_ROLE_TO_IDX["kushya"]] += 0.35

    # 4. Interrogative & cyclic re-entry structural features
    if "?" in clause_text_he or any(q in plain for q in ("קשה", "אינו מובן", "לכאורה", "להבין", "מדוע", "למה")):
        scores[_ROLE_TO_IDX["kushya"]] += 1.45
    if any(cyc in plain for cyc in _CYCLIC_KUSHYA_REENTRY_CUES):
        scores[_ROLE_TO_IDX["kushya"]] += 1.65

    words_list = [w for _, _, w in tokenize_segment_words(clause_text_he)]
    hinge_role, _ = _detect_leading_hinge(words_list, 0, len(words_list))
    if hinge_role and hinge_role in _ROLE_TO_IDX:
        scores[_ROLE_TO_IDX[hinge_role]] += 1.60
    elif learned_openers and len(words_list) >= 2:
        op_bigram = f"{strip_edge_punct(words_list[0])} {strip_edge_punct(words_list[1])}"
        hit_op = learned_openers.get(op_bigram)
        if hit_op is not None and hit_op[0] in _ROLE_TO_IDX:
            scores[_ROLE_TO_IDX[hit_op[0]]] += min(1.25, 0.45 * hit_op[1])

    # 5. Per-year (`תר"ע..תרפ"ו` / `5670..5686`) & Moed genre structural adjustment
    if is_moed:
        scores[_ROLE_TO_IDX["yesod"]] += 0.15
        scores[_ROLE_TO_IDX["avodah"]] += 0.18
    if year_numeric >= 5680:
        scores[_ROLE_TO_IDX["avodah"]] += 0.12

    # 6. Teacher soft distillation prior from existing verified `discourse_role` when non-generic
    hint_map = {
        "opening_quote": "opening",
        "kushya": "kushya",
        "mashal": "mashal",
        "diyuk": "mashal",
        "yesod": "yesod",
        "tirutz": "tirutz",
        "avodah_application": "avodah",
        "chasima": "avodah",
    }
    mapped_hint = hint_map.get(existing_role_hint.strip())
    if mapped_hint is not None:
        scores[_ROLE_TO_IDX[mapped_hint]] += 0.85

    return scores


def _logsumexp(vals: Sequence[float]) -> float:
    if not vals:
        return -1e9
    m = max(vals)
    return m + math.log(sum(math.exp(v - m) for v in vals))


def decode_linear_chain_crf(
    emissions: Sequence[Sequence[float]],
    *,
    cyclic_reentry_flags: Sequence[bool] = (),
) -> tuple[list[str], list[dict[str, float]]]:
    """Run exact Viterbi MAP decoding + Forward-Backward marginal posteriors over a linear CRF."""
    t_len = len(emissions)
    if t_len == 0:
        return [], []
    k_roles = len(CRF_ROLES)

    def _trans(r_prev: int, r_next: int, step_t: int) -> float:
        base = _BASE_TRANSITIONS.get((CRF_ROLES[r_prev], CRF_ROLES[r_next]), -0.5)
        if step_t < len(cyclic_reentry_flags) and cyclic_reentry_flags[step_t] and CRF_ROLES[r_next] == "kushya":
            return base + 1.15
        return base

    # Viterbi pass
    v_dp = [[0.0] * k_roles for _ in range(t_len)]
    back = [[0] * k_roles for _ in range(t_len)]
    for r in range(k_roles):
        v_dp[0][r] = float(emissions[0][r])
    for t in range(1, t_len):
        for r_nxt in range(k_roles):
            best_prev = 0
            best_val = -1e18
            for r_prv in range(k_roles):
                cand = v_dp[t - 1][r_prv] + _trans(r_prv, r_nxt, t)
                if cand > best_val:
                    best_val = cand
                    best_prev = r_prv
            v_dp[t][r_nxt] = best_val + float(emissions[t][r_nxt])
            back[t][r_nxt] = best_prev

    best_last = max(range(k_roles), key=lambda r: v_dp[t_len - 1][r])
    path_idx = [0] * t_len
    path_idx[t_len - 1] = best_last
    for t in range(t_len - 1, 0, -1):
        path_idx[t - 1] = back[t][path_idx[t]]

    # Forward-Backward marginal posteriors
    alpha = [[0.0] * k_roles for _ in range(t_len)]
    beta = [[0.0] * k_roles for _ in range(t_len)]
    for r in range(k_roles):
        alpha[0][r] = float(emissions[0][r])
    for t in range(1, t_len):
        for r_nxt in range(k_roles):
            alpha[t][r_nxt] = float(emissions[t][r_nxt]) + _logsumexp(
                [alpha[t - 1][r_prv] + _trans(r_prv, r_nxt, t) for r_prv in range(k_roles)]
            )
    for t in range(t_len - 2, -1, -1):
        for r_prv in range(k_roles):
            beta[t][r_prv] = _logsumexp(
                [
                    _trans(r_prv, r_nxt, t + 1) + float(emissions[t + 1][r_nxt]) + beta[t + 1][r_nxt]
                    for r_nxt in range(k_roles)
                ]
            )

    marginals: list[dict[str, float]] = []
    for t in range(t_len):
        log_unnorm = [alpha[t][r] + beta[t][r] for r in range(k_roles)]
        log_z = _logsumexp(log_unnorm)
        probs = {CRF_ROLES[r]: round(math.exp(log_unnorm[r] - log_z), 4) for r in range(k_roles)}
        marginals.append(probs)

    return [CRF_ROLES[idx] for idx in path_idx], marginals


def _partition_paragraph_clauses(
    seg_raw: str,
    word_tokens: Sequence[tuple[int, int, str]],
    sub_segments: Sequence[Mapping[str, object]] = (),
) -> list[tuple[int, int, str]]:
    """Partition a paragraph into `1..4` coherent sub-moves `[start_word_idx, end_word_idx)`."""
    n_words = len(word_tokens)
    if n_words == 0:
        return []

    # 1. Prefer verified `editorial.sub_segments` boundaries when >= 2 sub-segments exist
    if len(sub_segments) >= 2:
        spans: list[tuple[int, int, str]] = []
        for sub in sub_segments:
            rs_raw = sub.get("raw_start")
            re_raw = sub.get("raw_end")
            rs = int(rs_raw) if isinstance(rs_raw, (int, float)) else 0
            re_pos = int(re_raw) if isinstance(re_raw, (int, float)) else len(seg_raw)
            matching_idxs = [idx for idx, (ws, we, _w) in enumerate(word_tokens) if ws >= rs and we <= re_pos]
            if matching_idxs:
                w0, w1 = matching_idxs[0], matching_idxs[-1] + 1
                step_lbl = str(sub.get("step_he") or "").strip()
                spans.append((w0, w1, step_lbl))
        if spans:
            # Ensure contiguous partition `[0..n_words)`
            fixed: list[tuple[int, int, str]] = []
            for idx_s, (_w0, w1, lbl) in enumerate(spans):
                eff_w0 = 0 if idx_s == 0 else fixed[-1][1]
                eff_w1 = n_words if idx_s == len(spans) - 1 else max(eff_w0 + 1, w1)
                if eff_w1 > eff_w0:
                    fixed.append((eff_w0, eff_w1, lbl))
            if fixed:
                return fixed

    # 2. For long single-block paragraphs (>= 48 words), split at sentence-initial rhetorical hinges
    if n_words >= 48:
        words_only = [w for _, _, w in word_tokens]
        split_points = [0]
        idx = 18
        while idx < n_words - 16 and len(split_points) < 4:
            prev_word = words_only[idx - 1]
            if prev_word.endswith((".", ":", ";", "?")) or idx - split_points[-1] >= 42:
                h_role, _ = _detect_leading_hinge(words_only, idx, min(n_words, idx + 10))
                if h_role is not None:
                    split_points.append(idx)
                    idx += 18
                    continue
            idx += 1
        if len(split_points) >= 2:
            out_clauses: list[tuple[int, int, str]] = []
            for k, sp_start in enumerate(split_points):
                sp_end = split_points[k + 1] if k + 1 < len(split_points) else n_words
                out_clauses.append((sp_start, sp_end, ""))
            return out_clauses

    return [(0, n_words, "")]


def _select_keystone_phrase_span(
    words_only: Sequence[str],
    start_w: int,
    end_w: int,
    hinge_span: WordSpanWithChecksum | None,
) -> tuple[WordSpanWithChecksum, str]:
    """Extract a concise `6..18`-word self-contained keystone phrase (`phrase_span`) inside `[start_w, end_w)`."""
    p_start = hinge_span.start_word_idx if hinge_span is not None else start_w
    max_end = min(end_w, p_start + 18)
    min_end = min(end_w, p_start + 6)
    chosen_end = max_end
    for idx in range(min_end, max_end):
        if words_only[idx - 1].endswith((".", ",", ";", ":", "?")):
            chosen_end = idx
            break
    if chosen_end <= p_start:
        chosen_end = min(end_w, p_start + 1)
    selected_words = words_only[p_start:chosen_end]
    summary = " ".join(strip_diacritics(w) for w in selected_words[:14]).strip()
    return (
        WordSpanWithChecksum(p_start, chosen_end, compute_3cons_checksum(selected_words)),
        summary,
    )


def _load_learned_crf_openers(learning_path: Path | None = None) -> dict[str, tuple[str, float]]:
    lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if not lp.is_file():
        return {}
    try:
        lstore = get_cached_learning_store(lp)
        payloads = lstore.get_active_payloads("empirical_learners", "crf_boundary_cues")
    except (OSError, ValueError):
        return {}
    out: dict[str, tuple[str, float]] = {}
    for pay in payloads.values():
        st = str(pay.get("stage") or "")
        op = str(pay.get("opener_he") or "").strip()
        pmi_v = pay.get("pmi")
        if st in _ROLE_TO_IDX and op and isinstance(pmi_v, (int, float)) and not isinstance(pmi_v, bool):
            prev = out.get(op)
            if prev is None or float(pmi_v) > prev[1]:
                out[op] = (st, float(pmi_v))
    return out


def extract_maamar_structural_blueprint(
    maamar_doc: Mapping[str, object],
    *,
    is_moed: bool = False,
    learning_path: object = None,
) -> list[BlueprintSubMove]:
    """Run the Teacher-Student Structural CRF across a Maamar and emit verified Three-Span `BlueprintSubMove`s."""
    raw_segs = maamar_doc.get("segments")
    segs = [s for s in raw_segs if isinstance(s, Mapping)] if isinstance(raw_segs, list) else []
    body_segs = [
        s
        for s in segs
        if not (str(s.get("discourse_role") or "") == "year_header" and len(str(s.get("source_raw") or "")) < 40)
    ]
    if not body_segs:
        return []

    raw_cits = maamar_doc.get("citations")
    cits = [c for c in raw_cits if isinstance(c, Mapping)] if isinstance(raw_cits, list) else []
    cits_by_seg: dict[int, list[Mapping[str, object]]] = {}
    for c in cits:
        si_raw = c.get("seg_index")
        si = int(si_raw) if isinstance(si_raw, (int, float)) else 0
        cits_by_seg.setdefault(si, []).append(c)

    yr_obj = maamar_doc.get("year")
    yr_num = 0
    if isinstance(yr_obj, Mapping):
        yn_raw = yr_obj.get("numeric")
        if isinstance(yn_raw, (int, float)):
            yr_num = int(yn_raw)

    first_raw = str(body_segs[0].get("source_raw") or "")
    opening_stems = _rare_content_stems(first_raw[:360])
    bucket = _length_bucket(len(body_segs))

    # Build linear clause sequence across all body paragraphs
    clause_specs: list[tuple[int, int, int, int, str, list[str], str, list[str]]] = []
    for seg in body_segs:
        si_raw = seg.get("seg_index")
        si = int(si_raw) if isinstance(si_raw, (int, float)) else 1
        s_raw = str(seg.get("source_raw") or "")
        wtoks = tokenize_segment_words(s_raw)
        if not wtoks:
            continue
        words_only = [w for _, _, w in wtoks]
        ed = seg.get("editorial")
        subs_raw = ed.get("sub_segments") if isinstance(ed, Mapping) else None
        subs = [x for x in subs_raw if isinstance(x, Mapping)] if isinstance(subs_raw, list) else []
        clauses = _partition_paragraph_clauses(s_raw, wtoks, subs)
        seg_cats = [str(c.get("category") or "") for c in cits_by_seg.get(si, ())]
        seg_role_hint = str(seg.get("discourse_role") or "")
        seg_step_he = str(seg.get("step_he") or "").strip()
        for m_idx, (w0, w1, sub_step_he) in enumerate(clauses, start=1):
            clause_txt = " ".join(words_only[w0:w1])
            lbl_summary = sub_step_he or (seg_step_he if len(clauses) == 1 else "")
            clause_specs.append((si, m_idx, w0, w1, clause_txt, words_only, seg_role_hint, seg_cats + [lbl_summary]))

    if not clause_specs:
        return []

    eff_lp = learning_path if isinstance(learning_path, Path) else None
    learned_openers = _load_learned_crf_openers(eff_lp)
    total_clauses = len(clause_specs)
    emissions: list[list[float]] = []
    cyclic_flags: list[bool] = []
    for idx_c, (_si, _mi, _w0, _w1, c_txt, _wo, r_hint, cats_and_lbl) in enumerate(clause_specs):
        pos_ratio = idx_c / max(1, total_clauses - 1)
        cats = cats_and_lbl[:-1]
        emissions.append(
            _compute_emission_log_potentials(
                c_txt,
                pos_ratio=pos_ratio,
                length_bucket=bucket,
                opening_stems=opening_stems,
                citation_categories=cats,
                existing_role_hint=r_hint,
                year_numeric=yr_num,
                is_moed=is_moed,
                learned_openers=learned_openers,
            )
        )
        plain_c = norm_quotes(strip_diacritics(c_txt))
        cyclic_flags.append(any(cyc in plain_c for cyc in _CYCLIC_KUSHYA_REENTRY_CUES))

    decoded_roles, marginals = decode_linear_chain_crf(emissions, cyclic_reentry_flags=cyclic_flags)

    # Track raised Kushya sub-moves so Yesod/Tirutz sub-moves link back via `resolves_step_id`
    kushya_moves: list[tuple[str, set[str]]] = []
    moves_per_seg = Counter(sp[0] for sp in clause_specs)
    out_moves: list[BlueprintSubMove] = []

    for idx_c, (si, m_idx, w0, w1, c_txt, words_only, _rhint, cats_and_lbl) in enumerate(clause_specs):
        stage = decoded_roles[idx_c]
        marg = marginals[idx_c]
        _h_role, hinge_span = _detect_leading_hinge(words_only, w0, w1)
        phrase_span, fallback_summary = _select_keystone_phrase_span(words_only, w0, w1, hinge_span)
        extent_span = WordSpanWithChecksum(w0, w1, compute_3cons_checksum(words_only[w0:w1]))
        b_hash = compute_boundary_consonantal_hash(words_only[w0:w1])

        step_id = f"p{si}-m{m_idx}"
        g_seg = int_to_hebrew_gematria(si, punctuate=False)
        sub_label_he = f"{g_seg}.{m_idx}" if moves_per_seg[si] > 1 else g_seg
        explicit_lbl = cats_and_lbl[-1].strip()
        summary_he = explicit_lbl if explicit_lbl else fallback_summary

        c_stems = _rare_content_stems(c_txt)
        resolves_id: str | None = None
        if stage == "kushya":
            kushya_moves.append((step_id, c_stems))
        elif stage in ("yesod", "tirutz") and kushya_moves:
            best_kid = kushya_moves[-1][0]
            best_ov = -1
            for kid, k_stems in kushya_moves:
                ov = len(c_stems & k_stems)
                if ov > best_ov:
                    best_ov = ov
                    best_kid = kid
            resolves_id = best_kid

        out_moves.append(
            BlueprintSubMove(
                step_id=step_id,
                seg_index=si,
                move_index=m_idx,
                sub_label_he=sub_label_he,
                stage=stage,
                summary_he=summary_he,
                boundary_hash=b_hash,
                hinge_span=hinge_span,
                phrase_span=phrase_span,
                extent_span=extent_span,
                resolves_step_id=resolves_id,
                role_marginals=marg,
            )
        )
    return out_moves


_BOUND_APPARATUS_MOVE_KEYS: tuple[str, ...] = (
    "linked_parallel_ids",
    "linked_citation_ids",
    "linked_self_ref_ids",
    "sugya_dossier_ids",
)


def annotate_shard_blueprint_moves(
    maamar_doc: dict[str, object],
    *,
    is_moed: bool = False,
) -> bool:
    """Attach `blueprint_moves` onto each body segment in `maamar_doc` idempotently."""
    moves = extract_maamar_structural_blueprint(maamar_doc, is_moed=is_moed)
    by_seg: dict[int, list[dict[str, object]]] = {}
    for mv in moves:
        by_seg.setdefault(mv.seg_index, []).append(mv.to_dict())

    changed = False
    raw_segs = maamar_doc.get("segments")
    if not isinstance(raw_segs, list):
        return False
    for seg in raw_segs:
        if not isinstance(seg, dict):
            continue
        si_raw = seg.get("seg_index")
        si = int(si_raw) if isinstance(si_raw, (int, float)) else 0
        target_list = by_seg.get(si)
        if target_list:
            prev_moves_raw = seg.get("blueprint_moves")
            if isinstance(prev_moves_raw, list):
                prev_by_key = {
                    (str(pm.get("step_id") or ""), str(pm.get("boundary_hash") or "")): pm
                    for pm in prev_moves_raw
                    if isinstance(pm, Mapping)
                }
                for t_mv in target_list:
                    pm_match = prev_by_key.get((str(t_mv.get("step_id") or ""), str(t_mv.get("boundary_hash") or "")))
                    if pm_match is not None:
                        for b_key in _BOUND_APPARATUS_MOVE_KEYS:
                            if b_key not in t_mv and pm_match.get(b_key):
                                t_mv[b_key] = pm_match[b_key]
            if seg.get("blueprint_moves") != target_list:
                seg["blueprint_moves"] = target_list
                changed = True
        elif "blueprint_moves" in seg:
            seg.pop("blueprint_moves", None)
            changed = True
    return changed


def mine_crf_boundary_pmi_openers(
    moves_with_texts: Sequence[tuple[str, str, str]],
    store: AdaptiveLearningStore,
    *,
    min_count: int = 3,
    min_pmi: float = 1.1,
    run_id: str = "wp3_crf_openers",
) -> dict[str, dict[str, float]]:
    """Mine high-PMI 2-word role openers (`(maamar_id, stage, clause_text_he)`) into `crf_boundary_cues`."""
    opener_role_counts: dict[str, Counter[str]] = {r: Counter() for r in CRF_ROLES}
    opener_totals: Counter[str] = Counter()
    role_totals: Counter[str] = Counter()
    opener_sources: dict[tuple[str, str], set[str]] = {}
    total_clauses = 0

    for mid, stage, c_txt in moves_with_texts:
        if stage not in _ROLE_TO_IDX:
            continue
        toks = [strip_edge_punct(w) for w in c_txt.split()]
        toks = [t for t in toks if len(t) >= 2]
        if len(toks) < 2:
            continue
        bigram = f"{toks[0]} {toks[1]}"
        total_clauses += 1
        role_totals[stage] += 1
        opener_totals[bigram] += 1
        opener_role_counts[stage][bigram] += 1
        opener_sources.setdefault((stage, bigram), set()).add(mid)

    discovered: dict[str, dict[str, float]] = {r: {} for r in CRF_ROLES}
    if total_clauses == 0:
        return discovered

    for stage in CRF_ROLES:
        r_tot = role_totals[stage]
        if r_tot <= 0:
            continue
        for bigram, cnt in sorted(opener_role_counts[stage].items()):
            if cnt < min_count:
                continue
            p_b_given_r = cnt / r_tot
            p_b = opener_totals[bigram] / total_clauses
            pmi = math.log(max(1e-9, p_b_given_r / max(1e-9, p_b)))
            if pmi >= min_pmi:
                discovered[stage][bigram] = round(pmi, 4)
                for src_mid in sorted(opener_sources.get((stage, bigram), ()))[:4]:
                    store.record_empirical_learner_observation(
                        "crf_boundary_cues",
                        f"{stage}:{bigram}",
                        source_id=src_mid,
                        run_id=run_id,
                        payload={"stage": stage, "opener_he": bigram, "pmi": round(pmi, 4)},
                    )
    return discovered


def check_structural_crf_distribution_health(
    shard_docs: Mapping[str, Mapping[str, object]],
) -> list[str]:
    """Validate `blueprint_moves` word-index bounds, 3-consonant checksums, and role-collapse drift."""
    errors: list[str] = []
    role_counts: Counter[str] = Counter()
    total_moves = 0

    for mid, doc in sorted(shard_docs.items()):
        raw_segs = doc.get("segments")
        if not isinstance(raw_segs, list):
            continue
        for seg in raw_segs:
            if not isinstance(seg, Mapping):
                continue
            b_moves = seg.get("blueprint_moves")
            if b_moves is None:
                continue
            if not isinstance(b_moves, list):
                errors.append(f"{mid}: segment {seg.get('seg_index')} blueprint_moves must be a list")
                continue
            s_raw = str(seg.get("source_raw") or "")
            words_only = [w for _, _, w in tokenize_segment_words(s_raw)]
            n_words = len(words_only)
            for mv in b_moves:
                if not isinstance(mv, Mapping):
                    continue
                st = str(mv.get("stage") or "")
                if st not in _ROLE_TO_IDX:
                    errors.append(f"{mid}: invalid blueprint_moves stage {st!r}")
                    continue
                role_counts[st] += 1
                total_moves += 1
                for span_key in ("hinge_span", "phrase_span", "extent_span"):
                    sp_obj = mv.get(span_key)
                    if sp_obj is None:
                        if span_key != "hinge_span":
                            errors.append(f"{mid} {mv.get('step_id')}: missing {span_key}")
                        continue
                    if not isinstance(sp_obj, Mapping):
                        errors.append(f"{mid} {mv.get('step_id')}: {span_key} must be an object")
                        continue
                    wr = sp_obj.get("word_range")
                    chk = str(sp_obj.get("checksum_3cons") or "")
                    if (
                        not isinstance(wr, list)
                        or len(wr) != 2
                        or isinstance(wr[0], bool)
                        or isinstance(wr[1], bool)
                        or not isinstance(wr[0], int)
                        or not isinstance(wr[1], int)
                    ):
                        errors.append(f"{mid} {mv.get('step_id')}: invalid {span_key}.word_range {wr!r}")
                        continue
                    w0, w1 = wr[0], wr[1]
                    if not (0 <= w0 < w1 <= n_words):
                        errors.append(
                            f"{mid} {mv.get('step_id')}: {span_key} [{w0}, {w1}) out of bounds for {n_words} words"
                        )
                        continue
                    actual_chk = compute_3cons_checksum(words_only[w0:w1])
                    if chk != actual_chk:
                        errors.append(
                            f"{mid} {mv.get('step_id')}: {span_key} checksum mismatch {chk!r} != {actual_chk!r}"
                        )

    errors.extend(check_crf_role_collapse(role_counts))
    return errors


def check_crf_role_collapse(role_counts: Mapping[str, int]) -> list[str]:
    """Corpus-level distribution drift watchdog: prevent degenerate single-role collapse (> 78%)."""
    total_moves = sum(int(v) for v in role_counts.values() if int(v) > 0)
    if total_moves < 25:
        return []
    top_role, top_cnt = max(role_counts.items(), key=lambda kv: (int(kv[1]), kv[0]))
    if (int(top_cnt) / total_moves) > 0.78:
        return [
            f"CRF role collapse detected: {top_role!r} accounts for {top_cnt}/{total_moves} ({int(top_cnt) / total_moves:.1%}) > 78%"
        ]
    return []


__all__ = [
    "CRF_ROLES",
    "BlueprintSubMove",
    "WordSpanWithChecksum",
    "annotate_shard_blueprint_moves",
    "check_crf_role_collapse",
    "check_structural_crf_distribution_health",
    "compute_3cons_checksum",
    "compute_boundary_consonantal_hash",
    "decode_linear_chain_crf",
    "extract_maamar_structural_blueprint",
    "mine_crf_boundary_pmi_openers",
    "tokenize_segment_words",
]
