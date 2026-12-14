#!/usr/bin/env python3
"""
Lazy Local CPU Wrappers for Sefaria HuggingFace NLP Models (`scripts/sefaria_nlp.py`).

Models supported:
  1. `Sefaria/BeRTevot` — Siamese BEREL 3.0 contextual ranker & proclitic-safe
     candidate proposer for Rabbinic *rashei tevos* and truncated words.
  2. `Sefaria/berel-linker-ner` + `Sefaria/he_subref_ner` — Linker v3 *maqaf*-safe
     BIO token classifier for Citations (`Cit` / `מקור`) and Persons (`Per` / `בן-אדם`)
     plus sub-reference parsing (`work_he`, `locator_he`).
  3. `Sefaria/BERURIA` — Domain-adapted ModernBERT masked language model (8,192-token
     context) for Rabbinic Hebrew & Aramaic (downloaded via `--download-beruria`).

Strict Isolation Design:
  All ML imports (`torch`, `transformers`, `numpy`, `huggingface_hub`) happen lazily
  inside helper methods so stdlib-only pipelines and offline tests remain lightweight.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import gate  # noqa: E402
from smlib.hebrew_norm import is_valid_proclitic_prefix, norm_quotes  # noqa: E402
from smlib.hebrew_text import HEBREW_LETTER_RE, clean_html, strip_diacritics  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402
from smlib.obligation_ledger import strip_trailing_locator  # noqa: E402

log = get_logger("sefaria_nlp")

BERTEVOT_MODEL_ID = "Sefaria/BeRTevot"
LINKER_NER_MODEL_ID = "Sefaria/berel-linker-ner"
SUBREF_NER_MODEL_ID = "Sefaria/he_subref_ner"
BERURIA_MODEL_ID = "Sefaria/BERURIA"


def is_model_cached(model_id: str) -> bool:
    """Return True if `model_id` is already present in the local HuggingFace cache."""
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(model_id, local_files_only=True)
        return True
    except (ImportError, OSError, ValueError):
        return False


_MAQAF_OR_SPACE_SPLIT_RE = re.compile(r"[^\s\u05be]+")
_OUTER_PUNCT_LEAD = '.,;:!?"״”’“‘-–—'
_OUTER_PUNCT_TRAIL = '.,;!?"״”’“‘-–—'


@dataclass(frozen=True)
class BeRTevotConfig:
    """Immutable configuration for `Sefaria/BeRTevot` sense ranking."""

    model_id: str = BERTEVOT_MODEL_ID
    max_length: int = 256
    context_radius_words: int = 32
    min_confidence_margin: float = 0.015


@dataclass(frozen=True)
class LinkerNERConfig:
    """Immutable configuration for `Sefaria/berel-linker-ner` + `Sefaria/he_subref_ner`."""

    ner_model_id: str = LINKER_NER_MODEL_ID
    subref_model_id: str = SUBREF_NER_MODEL_ID
    window_words: int = 140
    window_stride: int = 100
    max_length: int = 256
    min_score: float = 0.55


@dataclass(frozen=True)
class DetectedLinkerSpan:
    """One extracted citation (`Cit`) or person (`Per`) span with exact `source_raw` offsets."""

    char_start: int
    char_end: int
    surface_he: str
    label: str
    score: float
    work_he: str = ""
    locator_he: str = ""
    subref_parts: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "char_start": self.char_start,
            "char_end": self.char_end,
            "surface_he": self.surface_he,
            "label": self.label,
            "score": round(self.score, 4),
            "work_he": self.work_he,
            "locator_he": self.locator_he,
            "subref_parts": [list(p) for p in self.subref_parts],
        }


def _to_float_list(vec: Any) -> list[float]:
    if hasattr(vec, "detach"):
        vec = vec.detach()
    if hasattr(vec, "cpu"):
        vec = vec.cpu()
    if hasattr(vec, "tolist"):
        raw = vec.tolist()
    else:
        raw = list(vec)
    return [float(x) for x in raw]


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [v / norm for v in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _mean_vectors(rows: list[list[float]]) -> list[float]:
    if not rows:
        return []
    dim = len(rows[0])
    acc = [0.0] * dim
    for r in rows:
        for i in range(dim):
            acc[i] += r[i]
    inv = 1.0 / len(rows)
    return [x * inv for x in acc]


def _extract_hidden_matrix(model_output: Any) -> list[list[float]]:
    hidden = getattr(model_output, "last_hidden_state", None)
    if hidden is None:
        if isinstance(model_output, (tuple, list)) and model_output:
            hidden = model_output[0]
        else:
            hidden = model_output
    if hasattr(hidden, "detach"):
        hidden = hidden.detach()
    if hasattr(hidden, "cpu"):
        hidden = hidden.cpu()
    seq = hidden[0] if hasattr(hidden, "__getitem__") else hidden
    if hasattr(seq, "tolist"):
        seq = seq.tolist()
    return [[float(x) for x in row] for row in seq]


def _extract_logits_matrix(model_output: Any) -> list[list[float]]:
    logits = getattr(model_output, "logits", None)
    if logits is None:
        if isinstance(model_output, (tuple, list)) and model_output:
            logits = model_output[0]
        else:
            logits = model_output
    if hasattr(logits, "detach"):
        logits = logits.detach()
    if hasattr(logits, "cpu"):
        logits = logits.cpu()
    seq = logits[0] if hasattr(logits, "__getitem__") else logits
    if hasattr(seq, "tolist"):
        seq = seq.tolist()
    return [[float(x) for x in row] for row in seq]


def _softmax_row(vals: list[float]) -> list[float]:
    if not vals:
        return []
    mx = max(vals)
    exps = [math.exp(v - mx) for v in vals]
    denom = sum(exps) or 1.0
    return [e / denom for e in exps]


def _clean_sub_word(tok: str) -> str:
    return strip_diacritics(clean_html(tok)).strip()


def _tokenize_with_maqaf_offsets(raw_text: str) -> list[tuple[int, int, str]]:
    """Split text on whitespace and *maqaf* (`U+05BE`) while keeping exact `raw_text` offsets."""
    spans: list[tuple[int, int, str]] = []
    for m in _MAQAF_OR_SPACE_SPLIT_RE.finditer(raw_text or ""):
        s, e = m.start(), m.end()
        if e > s:
            spans.append((s, e, m.group(0)))
    return spans


def _trim_span_balanced(raw: str, cs: int, ce: int) -> tuple[int, int, str]:
    s, e = cs, ce
    while s < e and (raw[s].isspace() or raw[s] in _OUTER_PUNCT_LEAD):
        s += 1
    while e > s:
        ch = raw[e - 1]
        if ch.isspace() or ch in _OUTER_PUNCT_TRAIL:
            e -= 1
        elif ch == ":":
            if e - 2 >= s and (HEBREW_LETTER_RE.match(raw[e - 2]) or raw[e - 2] in ('"', "'", "\u05f4", "\u05f3")):
                break
            e -= 1
        else:
            break
    # Strip unmatched outer parentheses/brackets cleanly while keeping balanced folio parens like `(כ"ג:)`
    while s < e and raw[s] in "([":
        close_ch = ")" if raw[s] == "(" else "]"
        if raw[s:e].count(raw[s]) > raw[s:e].count(close_ch):
            s += 1
        else:
            break
    while e > s and raw[e - 1] in ")]":
        open_ch = "(" if raw[e - 1] == ")" else "["
        if raw[s:e].count(raw[e - 1]) > raw[s:e].count(open_ch):
            e -= 1
        else:
            break
    while e > s:
        ch = raw[e - 1]
        if ch.isspace() or ch in _OUTER_PUNCT_TRAIL:
            e -= 1
        elif ch == ":":
            if e - 2 >= s and (HEBREW_LETTER_RE.match(raw[e - 2]) or raw[e - 2] in ('"', "'", "\u05f4", "\u05f3")):
                break
            e -= 1
        elif ch in ("'", "\u05f3"):
            if e - 2 >= s and HEBREW_LETTER_RE.match(raw[e - 2]):
                break
            e -= 1
        else:
            break
    return s, e, raw[s:e]


def _normalize_ner_label(raw_label: str) -> tuple[str, str]:
    """Map English or Hebrew BIO tag (`B-Cit`, `I-מקור`, `B-בן-אדם`) to `(bio_prefix, entity_type)`."""
    lbl = (raw_label or "").strip()
    if not lbl or lbl.upper() == "O":
        return "O", ""
    bio = "B"
    core = lbl
    if len(lbl) > 2 and lbl[1] == "-" and lbl[0].upper() in ("B", "I", "E", "S"):
        bio = "I" if lbl[0].upper() == "I" else "B"
        core = lbl[2:].strip()
    low = core.lower()
    if low in ("cit", "citation", "מקור"):
        return bio, "Cit"
    if low in ("per", "person", "בן-אדם", "בן אדם"):
        return bio, "Per"
    return "O", ""


def _normalize_subref_label(raw_label: str) -> tuple[str, str]:
    lbl = (raw_label or "").strip()
    if not lbl or lbl.upper() == "O":
        return "O", ""
    bio = "B"
    core = lbl
    if len(lbl) > 2 and lbl[1] == "-" and lbl[0].upper() in ("B", "I", "E", "S"):
        bio = "I" if lbl[0].upper() == "I" else "B"
        core = lbl[2:].strip()
    return bio, core


def _load_bertevot_lexicon_from_cache(model_id: str) -> dict[str, list[str]]:
    try:
        from huggingface_hub import snapshot_download

        folder = Path(snapshot_download(model_id, local_files_only=True))
    except (ImportError, OSError, ValueError):
        return {}
    lex_path = folder / "index" / "lexicon.json"
    if not lex_path.is_file():
        return {}
    try:
        raw_lex = json.loads(lex_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}
    if isinstance(raw_lex, dict):
        for k, vals in raw_lex.items():
            nk = norm_quotes(str(k or "")).strip()
            if not nk:
                continue
            if isinstance(vals, list):
                opts = [str(v).strip() for v in vals if str(v).strip()]
            elif isinstance(vals, dict):
                opts = [str(v).strip() for v in vals.keys() if str(v).strip()]
            else:
                opts = []
            if opts:
                out[nk] = opts
    return out


class BeRTevotRanker:
    """Lazy local CPU wrapper around `Sefaria/BeRTevot` for *rashei tevos* ranking."""

    def __init__(
        self,
        cfg: BeRTevotConfig | None = None,
        *,
        tokenizer: Any = None,
        model: Any = None,
        lexicon: dict[str, list[str]] | None = None,
    ) -> None:
        self.cfg = cfg or BeRTevotConfig()
        self._tokenizer = tokenizer
        self._model = model
        self._lexicon = lexicon
        self._opt_vec_cache: dict[str, list[float]] = {}

    def _ensure_loaded(self) -> tuple[Any, Any]:
        if self._tokenizer is not None and self._model is not None:
            return self._tokenizer, self._model
        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
        self._tokenizer = AutoTokenizer.from_pretrained(self.cfg.model_id, local_files_only=True, use_fast=True)
        self._model = AutoModel.from_pretrained(self.cfg.model_id, local_files_only=True).eval()
        if self._lexicon is None:
            self._lexicon = _load_bertevot_lexicon_from_cache(self.cfg.model_id)
        return self._tokenizer, self._model

    def _get_lexicon(self) -> dict[str, list[str]]:
        if self._lexicon is None:
            self._lexicon = _load_bertevot_lexicon_from_cache(self.cfg.model_id)
        return self._lexicon

    def _encode_target_in_context(self, raw_text: str, char_start: int, char_end: int) -> list[float]:
        import torch

        tok, mdl = self._ensure_loaded()
        left_words = [_clean_sub_word(w) for w in raw_text[:char_start].split()[-self.cfg.context_radius_words :]]
        left_words = [w for w in left_words if w]
        target_tok = _clean_sub_word(raw_text[char_start:char_end]) or raw_text[char_start:char_end].strip()
        right_words = [_clean_sub_word(w) for w in raw_text[char_end:].split()[: self.cfg.context_radius_words]]
        right_words = [w for w in right_words if w]
        words = [*left_words, target_tok, *right_words]
        target_idx = len(left_words)

        enc = tok(
            words,
            is_split_into_words=True,
            truncation=True,
            max_length=self.cfg.max_length,
            return_tensors="pt",
        )
        word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
        model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
        with torch.no_grad():
            out = mdl(**model_inputs)
        hidden = _extract_hidden_matrix(out)
        target_rows = [hidden[pos] for pos, wid in enumerate(word_ids) if wid == target_idx and pos < len(hidden)]
        if not target_rows:
            non_special = [hidden[pos] for pos, wid in enumerate(word_ids) if wid is not None and pos < len(hidden)]
            target_rows = non_special or hidden
        return _l2_normalize(_mean_vectors(target_rows))

    def _encode_candidate(self, text: str) -> list[float]:
        cached = self._opt_vec_cache.get(text)
        if cached is not None:
            return cached
        import torch

        tok, mdl = self._ensure_loaded()
        clean_opt = _clean_sub_word(text) or text.strip()
        words = clean_opt.split() or [clean_opt]
        enc = tok(
            words,
            is_split_into_words=True,
            truncation=True,
            max_length=self.cfg.max_length,
            return_tensors="pt",
        )
        word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
        model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
        with torch.no_grad():
            out = mdl(**model_inputs)
        hidden = _extract_hidden_matrix(out)
        rows = (
            [hidden[pos] for pos, wid in enumerate(word_ids) if wid is not None and pos < len(hidden)]
            if word_ids
            else hidden
        )
        vec = _l2_normalize(_mean_vectors(rows or hidden))
        self._opt_vec_cache[text] = vec
        return vec

    def rank_options(
        self,
        raw_text: str,
        char_start: int,
        char_end: int,
        allowed_options: list[str],
    ) -> list[tuple[str, float]]:
        """Rank `allowed_options` by Siamese contextual similarity to `raw_text[char_start:char_end]`."""
        opts = [str(o) for o in allowed_options if str(o).strip()]
        if not opts:
            return []
        ctx_vec = self._encode_target_in_context(raw_text, char_start, char_end)
        scored = [(opt, round(_cosine(ctx_vec, self._encode_candidate(opt)), 6)) for opt in opts]
        scored.sort(key=lambda kv: (-kv[1], kv[0]))
        return scored

    def choose_best(
        self,
        norm_tok: str,
        raw_text: str,
        char_start: int,
        char_end: int,
        allowed_options: list[str],
    ) -> str | None:
        """Return top candidate when margin over runner-up clears `min_confidence_margin`."""
        _ = norm_tok
        ranked = self.rank_options(raw_text, char_start, char_end, allowed_options)
        if not ranked:
            return None
        if len(ranked) == 1:
            return ranked[0][0]
        if (ranked[0][1] - ranked[1][1]) >= self.cfg.min_confidence_margin:
            return ranked[0][0]
        return None

    def suggest_unknown_acronym(
        self,
        abbr: str,
        raw_text: str,
        char_start: int,
        char_end: int,
        *,
        top_k: int = 5,
    ) -> list[tuple[str, float]]:
        """Proclitic-safe lookup & contextual ranking for an uncatalogued abbreviation."""
        lex = self._get_lexicon()
        if not lex:
            return []
        norm_abbr = norm_quotes(abbr).strip()
        if not norm_abbr:
            return []

        candidates: list[str] = []
        seen: set[str] = set()
        for plen in (3, 2, 1, 0):
            if plen >= len(norm_abbr):
                continue
            pf = norm_abbr[:plen]
            if pf and not is_valid_proclitic_prefix(pf):
                continue
            stem = norm_abbr[plen:]
            if len(stem) < 3 or ('"' not in stem and "'" not in stem):
                continue
            stem_opts = lex.get(stem)
            if not stem_opts:
                continue
            for exp in stem_opts:
                if pf and pf.endswith("ה") and exp.startswith("ה"):
                    continue
                full_exp = f"{pf}{exp}" if pf else exp
                if full_exp not in seen:
                    seen.add(full_exp)
                    candidates.append(full_exp)
        if not candidates:
            return []
        return self.rank_options(raw_text, char_start, char_end, candidates)[: max(1, int(top_k))]


class SefariaLinkerNER:
    """Lazy local CPU wrapper around `Sefaria/berel-linker-ner` + `Sefaria/he_subref_ner`."""

    def __init__(
        self,
        cfg: LinkerNERConfig | None = None,
        *,
        ner_tokenizer: Any = None,
        ner_model: Any = None,
        subref_tokenizer: Any = None,
        subref_model: Any = None,
    ) -> None:
        self.cfg = cfg or LinkerNERConfig()
        self._ner_tokenizer = ner_tokenizer
        self._ner_model = ner_model
        self._subref_tokenizer = subref_tokenizer
        self._subref_model = subref_model
        self._subref_unavailable = False

    def _ensure_ner_loaded(self) -> tuple[Any, Any]:
        if self._ner_tokenizer is not None and self._ner_model is not None:
            return self._ner_tokenizer, self._ner_model
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer

        torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
        self._ner_tokenizer = AutoTokenizer.from_pretrained(self.cfg.ner_model_id, local_files_only=True, use_fast=True)
        self._ner_model = AutoModelForTokenClassification.from_pretrained(
            self.cfg.ner_model_id, local_files_only=True
        ).eval()
        return self._ner_tokenizer, self._ner_model

    def _ensure_subref_loaded(self) -> tuple[Any, Any] | None:
        if self._subref_tokenizer is not None and self._subref_model is not None:
            return self._subref_tokenizer, self._subref_model
        if self._subref_unavailable:
            return None
        try:
            from transformers import AutoModelForTokenClassification, AutoTokenizer

            self._subref_tokenizer = AutoTokenizer.from_pretrained(
                self.cfg.subref_model_id, local_files_only=True, use_fast=True
            )
            self._subref_model = AutoModelForTokenClassification.from_pretrained(
                self.cfg.subref_model_id, local_files_only=True
            ).eval()
            return self._subref_tokenizer, self._subref_model
        except (ImportError, OSError, ValueError) as exc:
            log.debug("Subref NER %s unavailable locally (%s); using locator fallback.", self.cfg.subref_model_id, exc)
            self._subref_unavailable = True
            return None

    def parse_subref(self, span_text: str) -> tuple[str, str, tuple[tuple[str, str], ...]]:
        """Decompose a `Cit` surface into `(work_he, locator_he, subref_parts)`."""
        cleaned = (span_text or "").strip()
        if not cleaned:
            return "", "", ()
        loaded = self._ensure_subref_loaded()
        if loaded is None:
            work, loc = strip_trailing_locator(cleaned)
            return work, loc, ()

        import torch

        tok, mdl = loaded
        raw_spans = _tokenize_with_maqaf_offsets(cleaned)
        if not raw_spans:
            work, loc = strip_trailing_locator(cleaned)
            return work, loc, ()

        words = [_clean_sub_word(w) or w for _s, _e, w in raw_spans]
        enc = tok(words, is_split_into_words=True, truncation=True, max_length=128, return_tensors="pt")
        word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
        model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
        with torch.no_grad():
            out = mdl(**model_inputs)
        logits_mat = _extract_logits_matrix(out)
        id2label = getattr(getattr(mdl, "config", None), "id2label", None) or {}

        word_preds: dict[int, tuple[str, str]] = {}
        for pos, wid in enumerate(word_ids):
            if wid is None or wid in word_preds or pos >= len(logits_mat):
                continue
            row = logits_mat[pos]
            best_idx = max(range(len(row)), key=lambda i: row[i])
            raw_lbl = str(id2label.get(best_idx, id2label.get(str(best_idx), "O")))
            word_preds[wid] = _normalize_subref_label(raw_lbl)

        parts: list[tuple[str, str]] = []
        cur_lbl = ""
        cur_start = -1
        cur_end = -1
        for wid, (ws, we, _wraw) in enumerate(raw_spans):
            bio, ent = word_preds.get(wid, ("O", ""))
            if not ent:
                if cur_lbl:
                    parts.append((cur_lbl, cleaned[cur_start:cur_end].strip()))
                    cur_lbl = ""
                continue
            if bio == "B" or ent != cur_lbl:
                if cur_lbl:
                    parts.append((cur_lbl, cleaned[cur_start:cur_end].strip()))
                cur_lbl = ent
                cur_start = ws
                cur_end = we
            else:
                cur_end = we
        if cur_lbl:
            parts.append((cur_lbl, cleaned[cur_start:cur_end].strip()))

        work_tokens = [txt for lbl, txt in parts if "title" in lbl.lower() or "work" in lbl.lower() or "כותרת" in lbl]
        loc_tokens = [
            txt
            for lbl, txt in parts
            if lbl not in ("", "O") and not ("title" in lbl.lower() or "work" in lbl.lower() or "כותרת" in lbl)
        ]
        if work_tokens or loc_tokens:
            work_he = " ".join(work_tokens).strip()
            loc_he = " ".join(loc_tokens).strip()
            if not work_he:
                work_he, fallback_loc = strip_trailing_locator(cleaned)
                loc_he = loc_he or fallback_loc
            return work_he, loc_he, tuple(parts)
        work, loc = strip_trailing_locator(cleaned)
        return work, loc, tuple(parts)

    def detect_spans(self, raw_text: str) -> list[DetectedLinkerSpan]:
        """Run sliding-window BIO NER over `raw_text`, returning sorted non-overlapping spans."""
        if not (raw_text or "").strip():
            return []
        import torch

        tok, mdl = self._ensure_ner_loaded()
        raw_spans = _tokenize_with_maqaf_offsets(raw_text)
        if not raw_spans:
            return []

        sub_words: list[str] = []
        span_indices: list[int] = []
        for idx, (_cs, _ce, w_raw) in enumerate(raw_spans):
            cw = _clean_sub_word(w_raw)
            if cw:
                sub_words.append(cw)
                span_indices.append(idx)
        if not sub_words:
            return []

        id2label = getattr(getattr(mdl, "config", None), "id2label", None) or {}
        m = len(sub_words)
        # Per-token best `(bio, ent, prob)` across overlapping windows
        best_tok_tag: dict[int, tuple[str, str, float]] = {}

        start = 0
        while start < m:
            end = min(m, start + self.cfg.window_words)
            win = sub_words[start:end]
            enc = tok(
                win,
                is_split_into_words=True,
                truncation=True,
                max_length=self.cfg.max_length,
                return_tensors="pt",
            )
            word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
            model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
            with torch.no_grad():
                out = mdl(**model_inputs)
            logits_mat = _extract_logits_matrix(out)

            seen_local: set[int] = set()
            max_local = -1
            for pos, wid in enumerate(word_ids):
                if wid is None or pos >= len(logits_mat):
                    continue
                if wid > max_local:
                    max_local = wid
                if wid in seen_local:
                    continue
                seen_local.add(wid)
                probs = _softmax_row(logits_mat[pos])
                if not probs:
                    continue
                best_id = max(range(len(probs)), key=lambda i: probs[i])
                p = probs[best_id]
                raw_lbl = str(id2label.get(best_id, id2label.get(str(best_id), "O")))
                bio, ent = _normalize_ner_label(raw_lbl)
                g_tok_idx = span_indices[start + wid]
                if ent and p >= self.cfg.min_score:
                    prev = best_tok_tag.get(g_tok_idx)
                    if prev is None or p > prev[2]:
                        best_tok_tag[g_tok_idx] = (bio, ent, p)

            covered_cnt = max_local + 1 if max_local >= 0 else len(win)
            if start + covered_cnt >= m:
                break
            next_start = max(start + 1, min(start + self.cfg.window_stride, start + covered_cnt - 25))
            if next_start <= start:
                next_start = start + max(1, covered_cnt // 2)
            start = next_start

        # Assemble contiguous BIO entities over `raw_spans`
        raw_entities: list[tuple[int, int, str, float]] = []
        cur_ent = ""
        cur_s = -1
        cur_e = -1
        cur_scores: list[float] = []
        for idx, (cs, ce, _wraw) in enumerate(raw_spans):
            tag = best_tok_tag.get(idx)
            if tag is None:
                if cur_ent:
                    raw_entities.append((cur_s, cur_e, cur_ent, sum(cur_scores) / len(cur_scores)))
                    cur_ent = ""
                    cur_scores = []
                continue
            bio, ent, sc = tag
            if bio == "B" or ent != cur_ent:
                if cur_ent:
                    raw_entities.append((cur_s, cur_e, cur_ent, sum(cur_scores) / len(cur_scores)))
                cur_ent = ent
                cur_s = cs
                cur_e = ce
                cur_scores = [sc]
            else:
                cur_e = ce
                cur_scores.append(sc)
        if cur_ent:
            raw_entities.append((cur_s, cur_e, cur_ent, sum(cur_scores) / len(cur_scores)))

        # Trim punctuation & deduplicate overlaps by keeping higher-score spans
        trimmed: list[DetectedLinkerSpan] = []
        for cs, ce, ent, sc in raw_entities:
            ts, te, surf = _trim_span_balanced(raw_text, cs, ce)
            if te <= ts or not HEBREW_LETTER_RE.search(surf):
                continue
            work_he, loc_he, parts = self.parse_subref(surf) if ent == "Cit" else ("", "", ())
            trimmed.append(
                DetectedLinkerSpan(
                    char_start=ts,
                    char_end=te,
                    surface_he=surf,
                    label=ent,
                    score=sc,
                    work_he=work_he,
                    locator_he=loc_he,
                    subref_parts=parts,
                )
            )
        trimmed.sort(key=lambda sp: (sp.char_start, -(sp.char_end - sp.char_start), -sp.score))
        deduped: list[DetectedLinkerSpan] = []
        for sp in trimmed:
            if deduped and sp.char_start < deduped[-1].char_end:
                if sp.score > deduped[-1].score:
                    deduped[-1] = sp
                continue
            deduped.append(sp)
        return deduped


def download_sefaria_hf_model(model_id: str, *, kind: str) -> int:
    """Download a Sefaria HuggingFace model into the local HF cache (requires network)."""
    from huggingface_hub import snapshot_download
    from transformers import AutoModel, AutoModelForMaskedLM, AutoModelForTokenClassification, AutoTokenizer

    print(f"Downloading {model_id} ({kind})...", flush=True)
    AutoTokenizer.from_pretrained(model_id, use_fast=True)
    if kind == "bertevot":
        AutoModel.from_pretrained(model_id)
        snapshot_download(model_id)
    elif kind == "ner":
        AutoModelForTokenClassification.from_pretrained(model_id)
    elif kind == "mlm":
        AutoModelForMaskedLM.from_pretrained(model_id)
    else:
        raise ValueError(f"Unknown model kind: {kind!r}")
    print(f"Cached {model_id} cleanly.", flush=True)
    return 0


def _run_self_test() -> int:
    gate(
        _normalize_ner_label("B-מקור") == ("B", "Cit") and _normalize_ner_label("I-בן-אדם") == ("I", "Per"),
        "sefaria_nlp",
        "self_test_label_map",
        "Hebrew BIO label normalization mismatch",
    )
    toks = _tokenize_with_maqaf_offsets('דברי־הרמב"ם בפ"א')
    gate(
        len(toks) == 3 and toks[0][2] == "דברי" and toks[1][2] == 'הרמב"ם',
        "sefaria_nlp",
        "self_test_maqaf",
        f"Unexpected maqaf split: {toks}",
    )
    ts, te, surf = _trim_span_balanced("(בגמ' שבת כ\"ג:),", 1, 15)
    gate(surf == "בגמ' שבת כ\"ג:", "sefaria_nlp", "self_test_trim", f"Bad balanced trim ({ts}, {te}): {surf!r}")
    print("sefaria_nlp self-test PASSED.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Local CPU wrappers and downloaders for Sefaria HF NLP models")
    ap.add_argument("--download-bertevot", action="store_true")
    ap.add_argument("--download-linker-ner", action="store_true")
    ap.add_argument("--download-beruria", action="store_true")
    ap.add_argument("--download-all", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return _run_self_test()
    did = False
    if args.download_bertevot or args.download_all:
        download_sefaria_hf_model(BERTEVOT_MODEL_ID, kind="bertevot")
        did = True
    if args.download_linker_ner or args.download_all:
        download_sefaria_hf_model(LINKER_NER_MODEL_ID, kind="ner")
        download_sefaria_hf_model(SUBREF_NER_MODEL_ID, kind="ner")
        did = True
    if args.download_beruria or args.download_all:
        download_sefaria_hf_model(BERURIA_MODEL_ID, kind="mlm")
        did = True
    if not did:
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
