#!/usr/bin/env python3
"""
Multi-Channel Rabbinic Typo Detection, Two-Stage Verification & Diplomatic Marking Pipeline.

Channels:
  A. Sefaria's `Sefaria/BEREL_3.0-hebrew-error-detector` (token classification over
     sliding word windows, cached locally via HuggingFace).
  B. Live Sefaria API diff (`Shem MiShmuel, Vayeshev` and `Shem MiShmuel, Chanukah`)
     against diplomatic Piotrków `source_raw`.
  C. 68-volume Shem MiShmuel + 715K classical Sefaria vocabulary hapax / OCR confusion /
     medial-final-letter / split-word / joined-word detection.
  D. Verified citation-anchor vs. canonical excerpt diff (catches misprinted book names
     such as `ה' מלאכים` -> `ה' מלכים` and 1-edit quote corruptions).

Subcommands:
  --download-model                 Download BEREL error detector into local HF cache
  --fetch-sefaria-live --run-dir   Fetch live Sefaria Vayeshev & Chanukah JSON
  --scan --run-dir                 Run all offline channels & emit triage batches
  --prepare-blind --run-dir        Strip triage rationale & inject Canary Decoys
  --apply --run-dir                Enforce Canary gate & apply verified typos/nikud fixes
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import sqlite3
import sys
import urllib.parse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import nikud_aligner as na  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
from smlib.batching import derive_run_seed, pack_batches  # noqa: E402
from smlib.blind import (  # noqa: E402
    enforce_canary_gate,
    gate,
    inject_canary_decoys,
    load_verdicts_map,
)
from smlib.catalog import NODE_CATALOG, SECTION_META_BY_ID  # noqa: E402
from smlib.hebrew_text import (  # noqa: E402
    DIACRITICS_RE,
    HEBREW_LETTER_RE,
    clean_html,
    norm_search_consonants,
    strip_diacritics,
)
from smlib.io import atomic_write_json  # noqa: E402
from smlib.logging_utils import get_logger, record_pipeline_issue  # noqa: E402
from smlib.net import HostRateLimiter, http_get_json, http_post_json  # noqa: E402

log = get_logger("detect_typos")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
TYPO_OVERRIDES_PATH = LOCAL_DB / "typo_overrides.json"
CONTEXTUAL_OVERRIDES_PATH = LOCAL_DB / "nikud_contextual_overrides.json"
TYPO_AUDIT_LOG_PATH = LOCAL_DB / "logs" / "typo_audit_summary.json"

HEBREW_ALPHABET = tuple("אבגדהוזחטיךכלםמןנסעףפץצקרשת")
FINAL_TO_MEDIAL = {"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"}
MEDIAL_FINAL_RE = re.compile(r"[ךםןףץ](?=[\u05D0-\u05EA])")
PLAIN_HEB_RE = re.compile(r"^[\u05D0-\u05EA]+$")
SEG_REF_RE = re.compile(r"^Shem MiShmuel,\s+(.+?)\s+(\d+):(\d+)$")
_SINGLE_CH_SEG_REF_RE = re.compile(r"^Shem MiShmuel,\s+(Introduction)\s+(\d+)$", re.I)

_SEFARIA_NODE_TO_SEC_ID: dict[str, str] = {}
for _sef_k, (_sec_id, _vol, _stype, _ord, _title_he, _aliases) in NODE_CATALOG.items():
    _SEFARIA_NODE_TO_SEC_ID[_sef_k.lower()] = _sec_id
    _SEFARIA_NODE_TO_SEC_ID[_sec_id.lower()] = _sec_id


def resolve_section_id(name: str) -> str | None:
    """Resolve any Sefaria node key, section_id, or catalog alias into canonical section_id."""
    key = (name or "").strip().lower()
    if not key:
        return None
    if key in _SEFARIA_NODE_TO_SEC_ID:
        return _SEFARIA_NODE_TO_SEC_ID[key]
    norm_hyph = key.replace(" ", "-").replace("_", "-")
    if norm_hyph in _SEFARIA_NODE_TO_SEC_ID:
        return _SEFARIA_NODE_TO_SEC_ID[norm_hyph]
    for sec_id, meta in SECTION_META_BY_ID.items():
        for al in meta.get("aliases", []):
            if str(al).strip().lower() == key:
                return sec_id
    return None


def sefaria_live_url_for_section(sec_id: str) -> str | None:
    """Build the Sefaria v1/texts API URL for any canonical Shem MiShmuel section."""
    canon_id = resolve_section_id(sec_id)
    if not canon_id or canon_id not in SECTION_META_BY_ID:
        return None
    book_ref = SECTION_META_BY_ID[canon_id]["sefaria_book_ref"]
    enc_ref = urllib.parse.quote(book_ref)
    return f"https://www.sefaria.org/api/texts/{enc_ref}?context=0&pad=0"


def resolve_typo_live_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_sefaria_live"
    if p.exists():
        return p
    legacy = run_dir / "sefaria_live"
    return legacy if legacy.exists() else p


def resolve_typo_vocab_path(run_dir: Path) -> Path:
    p = run_dir / "typo_vocab_stats.json"
    if p.exists():
        return p
    legacy = run_dir / "vocab_stats.json"
    return legacy if legacy.exists() else p


def resolve_typo_candidates_path(run_dir: Path) -> Path:
    p = run_dir / "typo_candidates.json"
    if p.exists():
        return p
    legacy = run_dir / "candidates.json"
    if legacy.exists():
        try:
            doc = json.loads(legacy.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and "total_candidates" in doc and isinstance(doc.get("candidates"), list):
                cands = doc["candidates"]
                if not cands or (isinstance(cands[0], dict) and "tid" in cands[0]):
                    return legacy
        except Exception:
            pass
    return p


def resolve_typo_triage_batches_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_triage_batches"
    if p.exists():
        return p
    legacy = run_dir / "triage_batches"
    if legacy.is_dir() and any(legacy.glob("tbatch_*.json")):
        return legacy
    return p


def resolve_typo_triage_authored_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_triage_authored"
    if p.exists():
        return p
    legacy = run_dir / "triage_authored"
    if legacy.is_dir() and any(legacy.glob("tverdict_*.json")):
        return legacy
    return p


def resolve_typo_blind_batches_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_blind_batches"
    if p.exists():
        return p
    legacy = run_dir / "blind_batches"
    if legacy.is_dir() and any(legacy.glob("tbbatch_*.json")):
        return legacy
    return p


def resolve_typo_blind_verdicts_dir(run_dir: Path) -> Path:
    p = run_dir / "typo_blind_verdicts"
    if p.exists():
        return p
    legacy = run_dir / "blind_verdicts"
    if legacy.is_dir() and any(legacy.glob("tbverdict_*.json")):
        return legacy
    return p


def resolve_typo_nikud_proposed_path(run_dir: Path) -> Path:
    p = run_dir / "typo_nikud_fixes_proposed.json"
    if p.exists():
        return p
    legacy = run_dir / "nikud_fixes_proposed.json"
    return legacy if legacy.exists() else p


def resolve_typo_nikud_extra_path(run_dir: Path) -> Path:
    p = run_dir / "typo_nikud_fixes_extra.json"
    if p.exists():
        return p
    legacy = run_dir / "nikud_fixes_extra.json"
    return legacy if legacy.exists() else p

OCR_CONFUSION_GROUPS: tuple[str, ...] = (
    "ויזן",
    "דרך",
    "החת",
    "בכפךף",
    "מסם",
    "גנן",
    "עצץ",
    "טמ",
    "שע",
    "אע",
    "כנ",
)
OCR_CONFUSION_MAP: dict[str, set[str]] = {}
for _grp in OCR_CONFUSION_GROUPS:
    for _ch in _grp:
        OCR_CONFUSION_MAP.setdefault(_ch, set()).update(_grp)
for _fch, _mch in FINAL_TO_MEDIAL.items():
    OCR_CONFUSION_MAP.setdefault(_fch, set()).add(_mch)
    OCR_CONFUSION_MAP.setdefault(_mch, set()).add(_fch)

CITATION_CUE_STOPWORDS = frozenset({
    "הנה", "והנה", "אמר", "ואמר", "כתיב", "דכתיב", "שנאמר", "כמו", "שכתוב",
    "איתא", "דאיתא", "הוא", "היא", "היה", "הם", "אשר", "את", "אל", "על", "מן",
    "כי", "לא", "גם", "כל", "אלא", "אבל", "רק", "זה", "זאת", "אלו", "כך",
})


@dataclass(frozen=True)
class TypoDetectionConfig:
    """Immutable configuration controlling multi-channel typo detection and verification."""

    berel_model_id: str = "Sefaria/BEREL_3.0-hebrew-error-detector"
    berel_high_threshold: float = 0.872
    berel_triage_threshold: float = 0.70
    berel_corrob_threshold: float = 0.40
    berel_rt_override_threshold: float = 0.96
    window_words: int = 140
    window_stride: int = 100
    max_length: int = 256
    hapax_max_sm_count: int = 2
    hapax_max_classical_count: int = 2
    neighbor_min_sm_count: int = 30
    neighbor_min_classical_count: int = 500
    min_word_len: int = 4
    canary_ratio: float = 0.12
    min_canaries: int = 6
    canary_max_false_accept_rate: float = 0.03


DEFAULT_CONFIG = TypoDetectionConfig()

_LEAD_TRIM_CHARS = ".,;:!?()[]{}<>\"'״׳”’“‘-–—/"
_TRAIL_PUNCT_CHARS = ".,;:!?()[]{}<>\"״”’“‘-–—/"


def trim_token_span(raw: str, ws_start: int, ws_end: int) -> tuple[int, int, str]:
    """Trim outer punctuation from raw[ws_start:ws_end] while preserving internal quotes and Rabbinic geresh."""
    s, e = ws_start, ws_end
    while s < e and raw[s] in _LEAD_TRIM_CHARS:
        s += 1
    while e > s:
        ch = raw[e - 1]
        if ch in _TRAIL_PUNCT_CHARS:
            e -= 1
        elif ch in ("'", "\u05F3"):
            # Keep geresh only when attached right after a Hebrew letter (e.g. הי', וכו')
            if e - 2 >= s and HEBREW_LETTER_RE.match(raw[e - 2]):
                break
            e -= 1
        else:
            break
    return s, e, raw[s:e]


def strip_outer_punct(tok: str) -> tuple[str, str, str]:
    """Split token into (leading_punct, core, trailing_punct)."""
    s, e, core = trim_token_span(tok, 0, len(tok))
    return tok[:s], core, tok[e:]


def extract_context_window(raw: str, char_start: int, char_end: int, radius_words: int = 20) -> str:
    """Return a clean window of ~2*radius_words centered on raw[char_start:char_end] with 【target】 markers."""
    before_words = raw[:char_start].split()
    after_words = raw[char_end:].split()
    left = " ".join(before_words[-radius_words:])
    right = " ".join(after_words[:radius_words])
    target = raw[char_start:char_end]
    prefix = (left + " ") if left else ""
    suffix = (" " + right) if right else ""
    ellipsis_l = "… " if len(before_words) > radius_words else ""
    ellipsis_r = " …" if len(after_words) > radius_words else ""
    return f"{ellipsis_l}{prefix}【{target}】{suffix}{ellipsis_r}".strip()


def _load_all_shards() -> list[tuple[Path, dict[str, Any]]]:
    out: list[tuple[Path, dict[str, Any]]] = []
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        out.append((sp, json.loads(sp.read_text(encoding="utf-8"))))
    return out


def _has_double_vowel(text: str) -> bool:
    for bchar, cmarks in na.cluster_hebrew(text):
        if HEBREW_LETTER_RE.match(bchar) and len(na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
            return True
    return False


def _is_ocr_confused_pair(a: str, b: str) -> bool:
    if a == b:
        return False
    return b in OCR_CONFUSION_MAP.get(a, ())


def generate_edit1_neighbors(
    word: str,
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    *,
    min_sm: int = 30,
    min_classical: int = 500,
) -> list[dict[str, Any]]:
    """Generate high-frequency 1-edit and 2-word-split Hebrew neighbors in O(|word| * |alphabet|)."""
    cands: dict[str, dict[str, Any]] = {}
    n = len(word)

    def _maybe_add(cand: str, edit_kind: str, ocr_match: bool = False) -> None:
        sm_c = int(sm_counts.get(cand, 0))
        cl_c = int(classical_counts.get(cand, 0))
        if sm_c < min_sm and cl_c < min_classical:
            return
        score = (sm_c * 12) + cl_c + (5000 if ocr_match else 0)
        prev = cands.get(cand)
        if prev is None or score > prev["score"]:
            cands[cand] = {
                "word": cand,
                "edit_kind": edit_kind,
                "ocr_pair": ocr_match,
                "sm_count": sm_c,
                "classical_count": cl_c,
                "score": score,
            }

    # 1. Substitutions
    for i in range(n):
        orig_ch = word[i]
        for ch in HEBREW_ALPHABET:
            if ch == orig_ch:
                continue
            _maybe_add(word[:i] + ch + word[i + 1 :], "sub", ocr_match=_is_ocr_confused_pair(orig_ch, ch))

    # 2. Deletions (extra letter in typo)
    if n >= 4:
        for i in range(n):
            _maybe_add(word[:i] + word[i + 1 :], "del", ocr_match=False)

    # 3. Insertions (missing letter in typo)
    for i in range(n + 1):
        for ch in HEBREW_ALPHABET:
            _maybe_add(word[:i] + ch + word[i:], "ins", ocr_match=False)

    # 4. Adjacent transpositions
    for i in range(n - 1):
        if word[i] != word[i + 1]:
            _maybe_add(word[:i] + word[i + 1] + word[i] + word[i + 2 :], "trans", ocr_match=False)

    # 5. Joined two-word splits (w1 + " " + w2)
    if n >= 5:
        for cut in range(2, n - 1):
            w1, w2 = word[:cut], word[cut:]
            sm1, sm2 = int(sm_counts.get(w1, 0)), int(sm_counts.get(w2, 0))
            cl1, cl2 = int(classical_counts.get(w1, 0)), int(classical_counts.get(w2, 0))
            if (sm1 >= 25 or cl1 >= min_classical) and (sm2 >= 25 or cl2 >= min_classical):
                joined_sugg = f"{w1} {w2}"
                score = min(sm1, sm2) * 12 + min(cl1, cl2) + 3000
                cands[joined_sugg] = {
                    "word": joined_sugg,
                    "edit_kind": "split_joined",
                    "ocr_pair": False,
                    "sm_count": min(sm1, sm2),
                    "classical_count": min(cl1, cl2),
                    "score": score,
                }

    ranked = sorted(cands.values(), key=lambda x: (-x["score"], x["word"]))
    return ranked[:4]


def _resolve_berel_error_label_id(id2label: dict[Any, str] | None) -> int:
    """Resolve the token-classification error class index from HuggingFace `id2label`."""
    if id2label:
        for k, v in id2label.items():
            lu = str(v or "").upper()
            if "ERR" in lu or "BAD" in lu or "TYPO" in lu or lu == "LABEL_1":
                return int(k)
        # Fallback: pick index 1 in binary {0, 1}
        if 1 in id2label or "1" in id2label:
            return 1
    return 1


def score_berel_windows_for_tokens(
    tok_words: list[str],
    tokenizer: Any,
    model: Any,
    *,
    error_label_id: int = 1,
    window_words: int = 140,
    window_stride: int = 100,
    max_length: int = 256,
) -> list[float]:
    """
    Score each normalized word in `tok_words` via overlapping sliding windows over
    `Sefaria/BEREL_3.0-hebrew-error-detector`. Supports mock tokenizers/models for tests.
    """
    import torch  # type: ignore

    n = len(tok_words)
    if n == 0:
        return []

    # Expand maqaf-joined words into sub-words for BEREL while tracking parent token index
    sub_words: list[str] = []
    parent_idx: list[int] = []
    for idx, w in enumerate(tok_words):
        cleaned = strip_diacritics(clean_html(w)).strip()
        if not cleaned:
            continue
        parts = [p for p in cleaned.replace("\u05BE", " ").split() if p]
        if not parts:
            continue
        for p in parts:
            sub_words.append(p)
            parent_idx.append(idx)

    if not sub_words:
        return [0.0] * n

    scores = [0.0] * n
    start = 0
    m = len(sub_words)
    while start < m:
        end = min(m, start + window_words)
        win = sub_words[start:end]
        enc = tokenizer(
            win,
            is_split_into_words=True,
            truncation=True,
            max_length=max_length,
            return_tensors="pt",
        )
        word_ids = enc.word_ids(batch_index=0) if hasattr(enc, "word_ids") else []
        model_inputs = {k: v for k, v in enc.items() if k != "offset_mapping"}
        with torch.no_grad():
            logits = model(**model_inputs).logits
            probs = torch.softmax(logits, dim=-1)[0, :, error_label_id].tolist()

        seen_local: set[int] = set()
        max_local_seen = -1
        for pos, local_w in enumerate(word_ids):
            if local_w is None or local_w in seen_local:
                continue
            seen_local.add(local_w)
            if local_w > max_local_seen:
                max_local_seen = local_w
            orig_tok_i = parent_idx[start + local_w]
            p_err = float(probs[pos])
            if p_err > scores[orig_tok_i]:
                scores[orig_tok_i] = p_err

        covered_local_cnt = max_local_seen + 1 if max_local_seen >= 0 else len(win)
        covered_global_end = start + covered_local_cnt
        if covered_global_end >= m:
            break
        # Advance safely from actual covered span if WordPiece truncation stopped early
        next_start = max(start + 1, min(start + window_stride, covered_global_end - 25))
        if next_start <= start:
            next_start = start + max(1, covered_local_cnt // 2)
        start = next_start

    return scores


def download_berel_model(model_id: str = DEFAULT_CONFIG.berel_model_id) -> int:
    """Download `Sefaria/BEREL_3.0-hebrew-error-detector` into the local HuggingFace cache."""
    from huggingface_hub import hf_hub_download  # type: ignore
    from transformers import AutoModelForTokenClassification, AutoTokenizer  # type: ignore

    print(f"Downloading {model_id} (tokenizer + token classification weights)...", flush=True)
    tok = AutoTokenizer.from_pretrained(model_id, use_fast=True)
    mdl = AutoModelForTokenClassification.from_pretrained(model_id)
    print(f"Cached {model_id} cleanly. fast={getattr(tok, 'is_fast', False)} id2label={mdl.config.id2label}")
    for cfg_name in ("error_detection_config.json", "config.json"):
        try:
            cfg_p = Path(hf_hub_download(model_id, cfg_name, local_files_only=True))
            if cfg_name == "error_detection_config.json":
                print("error_detection_config.json:", cfg_p.read_text(encoding="utf-8").strip())
        except Exception:
            pass
    return 0


def resolve_target_scope(
    run_dir: Path | None,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
) -> tuple[set[str] | None, set[str] | None]:
    """Resolve explicit or run-dir-derived `(target_maamar_ids, target_section_ids)` scope."""
    if maamar_ids:
        mids = {m.strip() for m in maamar_ids if m and m.strip()}
        return (mids or None), None
    if sections:
        secs: set[str] = set()
        for s in sections:
            canon = resolve_section_id(s) or s.strip().lower()
            if canon:
                secs.add(canon)
        return None, (secs or None)
    if all_shards or run_dir is None:
        return None, None
    det_p = run_dir / "deterministic_packets.json"
    if det_p.exists():
        pkts = json.loads(det_p.read_text(encoding="utf-8"))
        mids = {p["maamar_id"] for p in pkts if isinstance(p, dict) and p.get("maamar_id")}
        if mids:
            return mids, None
    plan_p = run_dir / "range_plan.json"
    if plan_p.exists():
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        secs = set()
        for tgt in plan.get("targets", []):
            if isinstance(tgt, dict) and tgt.get("section_id"):
                canon = resolve_section_id(str(tgt["section_id"])) or str(tgt["section_id"]).strip().lower()
                secs.add(canon)
        if secs:
            return None, secs
    return None, None


def _filter_shards_by_scope(
    shards: list[tuple[Path, dict[str, Any]]],
    target_mids: set[str] | None,
    target_secs: set[str] | None,
) -> list[tuple[Path, dict[str, Any]]]:
    if target_mids is not None:
        return [(sp, d) for sp, d in shards if d.get("maamar_id") in target_mids]
    if target_secs is not None:
        out: list[tuple[Path, dict[str, Any]]] = []
        for sp, d in shards:
            sec = resolve_section_id(str(d.get("section_id") or "")) or str(d.get("section_id") or "").lower()
            if sec in target_secs:
                out.append((sp, d))
        return out
    return list(shards)


def _load_scoped_shards(
    run_dir: Path | None,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    shards_override: list[tuple[Path, dict[str, Any]]] | None = None,
) -> tuple[list[tuple[Path, dict[str, Any]]], list[tuple[Path, dict[str, Any]]]]:
    """Return `(target_shards, all_shards_list)` according to run/CLI scope."""
    all_list = list(shards_override) if shards_override is not None else _load_all_shards()
    t_mids, t_secs = resolve_target_scope(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
    )
    return _filter_shards_by_scope(all_list, t_mids, t_secs), all_list


def load_typo_overrides(path: Path = TYPO_OVERRIDES_PATH) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """Load persisted verified typo entries grouped cleanly by `(maamar_id, seg_index)`."""
    by_seg: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    if not path.exists():
        return by_seg
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        raw_ov = doc.get("overrides", {})
        if not isinstance(raw_ov, dict):
            return by_seg
    except Exception:
        return by_seg
    for k, tp in raw_ov.items():
        if not isinstance(tp, dict):
            continue
        parts = str(k).split(":", 4)
        if len(parts) < 2:
            continue
        mid = parts[0].strip()
        try:
            s_idx = int(parts[1])
        except ValueError:
            continue
        by_seg[(mid, s_idx)].append(dict(tp))
    for seg_k in by_seg:
        by_seg[seg_k].sort(key=lambda x: (int(x.get("char_start", 0)), int(x.get("char_end", 0))))
    return by_seg


def load_contextual_nikud_overrides(path: Path = CONTEXTUAL_OVERRIDES_PATH) -> dict[str, str]:
    """Load persisted Layer 4 contextual nikud resolutions keyed by `maamar:seg:tok:cons`."""
    if not path.exists():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        raw_ov = doc.get("overrides", {})
        return dict(raw_ov) if isinstance(raw_ov, dict) else {}
    except Exception:
        return {}


def apply_persisted_typo_overrides_to_shard(
    doc: dict[str, Any],
    overrides_by_seg: dict[tuple[str, int], list[dict[str, Any]]],
) -> int:
    """Replay validated `typo_overrides.json` entries onto a maamar shard without mutating `source_raw`."""
    mid = doc.get("maamar_id", "")
    if not mid or not overrides_by_seg:
        return 0
    applied_cnt = 0
    for seg in doc.get("segments", []):
        s_idx = int(seg["seg_index"])
        candidates = overrides_by_seg.get((mid, s_idx))
        if not candidates:
            continue
        raw = seg.get("source_raw", "")
        replace_edits = [
            pe for pe in (seg.get("editorial") or {}).get("punct_edits", []) if (pe.get("replace_len") or 0) > 0
        ]
        by_span: dict[tuple[int, int], dict[str, Any]] = {}
        for existing_tp in seg.get("typos", []):
            if isinstance(existing_tp, dict) and "char_start" in existing_tp and "char_end" in existing_tp:
                by_span[(int(existing_tp["char_start"]), int(existing_tp["char_end"]))] = dict(existing_tp)
        for cand_tp in candidates:
            try:
                ts = int(cand_tp["char_start"])
                te = int(cand_tp["char_end"])
            except (KeyError, TypeError, ValueError):
                continue
            orig_he = str(cand_tp.get("original_he") or "")
            sugg_he = str(cand_tp.get("suggested_he") or "").strip()
            note_he = str(cand_tp.get("note_he") or "").strip()
            if not (0 <= ts < te <= len(raw)) or raw[ts:te] != orig_he:
                continue
            if not sugg_he or strip_diacritics(sugg_he) == strip_diacritics(orig_he) or DIACRITICS_RE.search(sugg_he):
                continue
            if len(note_he) < 4 or DIACRITICS_RE.search(note_he):
                continue
            sugg_nk = cand_tp.get("suggested_nikud")
            if sugg_nk is not None:
                if strip_diacritics(str(sugg_nk)) != strip_diacritics(sugg_he) or _has_double_vowel(str(sugg_nk)):
                    continue
            if any(not (int(pe["raw_pos"]) + int(pe["replace_len"]) <= ts or int(pe["raw_pos"]) >= te) for pe in replace_edits):
                continue
            if (ts, te) not in by_span:
                applied_cnt += 1
            by_span[(ts, te)] = dict(cand_tp)

        merged_sorted: list[dict[str, Any]] = []
        prev_end = 0
        for (ts, te), tp in sorted(by_span.items()):
            if ts < prev_end:
                continue
            prev_end = te
            merged_sorted.append(tp)
        if merged_sorted:
            seg["typos"] = merged_sorted
    return applied_cnt


def apply_persisted_nikud_overrides_to_shard(
    doc: dict[str, Any],
    ctx_overrides: dict[str, str],
) -> int:
    """Replay Layer 4 contextual nikud homograph fixes onto `source_nikud` preserving exact consonants."""
    mid = doc.get("maamar_id", "")
    if not mid or not ctx_overrides:
        return 0
    prefix = f"{mid}:"
    if not any(k.startswith(prefix) for k in ctx_overrides):
        return 0
    fixed_cnt = 0
    for seg in doc.get("segments", []):
        s_idx = int(seg["seg_index"])
        raw = seg.get("source_raw", "")
        nk = seg.get("source_nikud", "")
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_words = nk.split()
        if not tok_spans or len(tok_spans) != len(nk_words):
            continue
        changed = False
        for t_idx, (_, _, orig_rtok) in enumerate(tok_spans):
            ckey = f"{mid}:{s_idx}:{t_idx}:{strip_diacritics(orig_rtok)}"
            if ckey not in ctx_overrides:
                continue
            cand_nk = str(ctx_overrides[ckey])
            if strip_diacritics(cand_nk) != strip_diacritics(orig_rtok) or _has_double_vowel(cand_nk):
                continue
            if not na.has_vowel(cand_nk) and not na.should_skip_token_nikud(orig_rtok):
                continue
            if nk_words[t_idx] != cand_nk:
                nk_words[t_idx] = cand_nk
                changed = True
                fixed_cnt += 1
        if changed:
            seg["source_nikud"] = _reconstruct_segment_nikud(raw, tok_spans, nk_words)
    return fixed_cnt


def cmd_fetch_sefaria_live(
    run_dir: Path,
    *,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    shards_override: list[tuple[Path, dict[str, Any]]] | None = None,
) -> int:
    """Fetch live Sefaria text JSONs for scoped section(s) into `<run-dir>/typo_sefaria_live/`."""
    live_dir = run_dir / "typo_sefaria_live"
    live_dir.mkdir(parents=True, exist_ok=True)
    target_shards, _all = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    t_mids, t_secs = resolve_target_scope(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
    )
    sec_ids: set[str] = set()
    if t_secs:
        sec_ids.update(t_secs)
    for _sp, doc in target_shards:
        sec = resolve_section_id(str(doc.get("section_id") or "")) or str(doc.get("section_id") or "").lower()
        if sec:
            sec_ids.add(sec)
    if not sec_ids and t_mids is None:
        sec_ids.update(("vayeshev", "chanukah"))

    limiter = HostRateLimiter(rate_per_sec=2.0, burst=2)
    for sec in sorted(sec_ids):
        url = sefaria_live_url_for_section(sec)
        if not url:
            continue
        res = http_get_json(url, timeout=30.0, max_retries=2, rate_limiter=limiter)
        if not res.ok or not isinstance(res.data, dict) or not res.data.get("he"):
            record_pipeline_issue(
                "typo_fetch_sefaria",
                "fetch_failed",
                f"Failed live Sefaria fetch for {sec}: status={res.status} err={res.error}",
                url=url,
            )
            print(f"ERROR fetching live Sefaria {sec}: status={res.status} err={res.error}")
            return 1
        out_p = live_dir / f"{sec}.json"
        atomic_write_json(
            out_p,
            {
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "url": url,
                "ref": res.data.get("ref"),
                "heVersionTitle": res.data.get("heVersionTitle"),
                "he": res.data.get("he"),
            },
            indent=None,
        )
        print(f"Saved live Sefaria {sec}: {len(res.data.get('he') or [])} chapters ({res.data.get('heVersionTitle')})")
    return 0


def _build_or_load_vocab_stats(run_dir: Path, shards: list[tuple[Path, dict[str, Any]]]) -> tuple[Counter[str], Counter[str]]:
    """Build or load cached word-frequency tables across 68 SM volumes and 715K SQLite segments."""
    existing_p = resolve_typo_vocab_path(run_dir)
    if existing_p.exists():
        data = json.loads(existing_p.read_text(encoding="utf-8"))
        return Counter(data.get("sm_counts", {})), Counter(data.get("classical_counts", {}))

    cache_p = run_dir / "typo_vocab_stats.json"
    sm_counts: Counter[str] = Counter()
    classical_counts: Counter[str] = Counter()
    shard_words_set: set[str] = set()
    for _sp, doc in shards:
        for seg in doc.get("segments", []):
            for w in re.findall(r"[\u05D0-\u05EA]+", seg.get("source_raw", "")):
                shard_words_set.add(w)

    con = sqlite3.connect(str(SQLITE_PATH))
    cur = con.cursor()
    for (txt,) in cur.execute("SELECT he_consonants FROM shem_mishmuel_corpus"):
        for w in re.findall(r"[\u05D0-\u05EA]+", txt or ""):
            sm_counts[w] += 1

    print("[Vocab] Counting classical Hebrew words across 715K SQLite segments...", flush=True)
    for (txt,) in cur.execute("SELECT he_consonants FROM segments"):
        for w in re.findall(r"[\u05D0-\u05EA]+", txt or ""):
            classical_counts[w] += 1
    con.close()

    # Compact cache: keep all SM words, all shard words, and classical words with count >= 3
    compact_classical = {
        w: c for w, c in classical_counts.items() if c >= 3 or w in shard_words_set or w in sm_counts
    }
    atomic_write_json(
        cache_p,
        {
            "sm_counts": dict(sm_counts),
            "classical_counts": compact_classical,
        },
        indent=None,
    )
    print(f"[Vocab] Cached {len(sm_counts):,} SM words + {len(compact_classical):,} classical words.", flush=True)
    return sm_counts, Counter(compact_classical)


def _norm_live_compare_word(w: str) -> str:
    return strip_diacritics(w).replace("\u05F4", '"').replace("\u05F3", "'").strip(_LEAD_TRIM_CHARS + _TRAIL_PUNCT_CHARS)


def diff_segment_against_live_sefaria(
    seg: dict[str, Any],
    live_he_by_sec: dict[str, list[Any]],
) -> list[dict[str, Any]]:
    """Channel B: Compare diplomatic `source_raw` against live Sefaria jagged `he` text."""
    sref = seg.get("sefaria_segment_ref", "")
    m = SEG_REF_RE.match(sref)
    if m:
        sec_key = resolve_section_id(m.group(1)) or m.group(1).lower()
        chap_idx = int(m.group(2)) - 1
        seg_idx = int(m.group(3)) - 1
    else:
        m1 = _SINGLE_CH_SEG_REF_RE.match(sref)
        if not m1:
            return []
        sec_key = resolve_section_id(m1.group(1)) or m1.group(1).lower()
        chap_idx = 0
        seg_idx = int(m1.group(2)) - 1

    chapters = live_he_by_sec.get(sec_key) or []
    if chapters and isinstance(chapters[0], str):
        chapters = [chapters]
    if not (0 <= chap_idx < len(chapters)) or not isinstance(chapters[chap_idx], list):
        return []
    chap_segs = chapters[chap_idx]
    if not (0 <= seg_idx < len(chap_segs)):
        return []

    live_txt = clean_html(str(chap_segs[seg_idx] or ""))
    if not live_txt:
        return []

    raw = seg.get("source_raw", "")
    raw_spans = [(m_tok.start(), m_tok.end(), m_tok.group(0)) for m_tok in re.finditer(r"\S+", raw)]
    raw_cmp = [_norm_live_compare_word(t[2]) for t in raw_spans]
    live_toks = live_txt.split()
    live_cmp = [_norm_live_compare_word(t) for t in live_toks]

    if raw_cmp == live_cmp:
        return []

    sm = difflib.SequenceMatcher(None, raw_cmp, live_cmp, autojunk=False)
    diffs: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if i1 < i2:
            ts, _, _ = trim_token_span(raw, raw_spans[i1][0], raw_spans[i1][1])
            _, te, _ = trim_token_span(raw, raw_spans[i2 - 1][0], raw_spans[i2 - 1][1])
            if te <= ts:
                ts, te = raw_spans[i1][0], raw_spans[i2 - 1][1]
            orig_slice = raw[ts:te]
            live_slice = " ".join(live_toks[j1:j2]).strip(_LEAD_TRIM_CHARS + _TRAIL_PUNCT_CHARS)
            if strip_diacritics(orig_slice).replace("\u05F4", '"').replace("\u05F3", "'") == strip_diacritics(live_slice).replace("\u05F4", '"').replace("\u05F3", "'"):
                continue
            diffs.append(
                {
                    "char_start": ts,
                    "char_end": te,
                    "tok_idx": i1,
                    "original_he": orig_slice,
                    "api_suggested_he": live_slice,
                    "tag": tag,
                }
            )
    return diffs


def find_citation_anchor_anomalies(
    seg: dict[str, Any],
    citations: list[dict[str, Any]],
    tok_spans: list[tuple[int, int, str]],
    berel_scores: list[float],
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
) -> list[dict[str, Any]]:
    """Channel D: Flag bibliographic cue errors (e.g. `ה' מלאכים` -> `מלכים`) and 1-edit quote mismatches."""
    raw = seg.get("source_raw", "")
    s_idx = seg["seg_index"]
    anomalies: list[dict[str, Any]] = []

    for cit in citations:
        if cit.get("seg_index") != s_idx or cit.get("source_text_available") is False:
            continue
        excerpt = (cit.get("canonical_excerpt_he") or "").strip()
        if not excerpt:
            continue
        ex_words = {
            w
            for w in re.findall(r"[\u05D0-\u05EA]+", norm_search_consonants(excerpt))
            if len(w) >= 2
        }
        # Strip leading proclitics from excerpt tokens too for lenient comparison
        ex_stems = set(ex_words)
        for w in ex_words:
            if len(w) >= 4 and w[0] in "והבכלמש":
                ex_stems.add(w[1:])

        sref = cit.get("sefaria_ref", "")
        anchors = [cit.get("source_anchor")] + list(cit.get("extra_anchors") or [])
        for anc in anchors:
            if not isinstance(anc, dict):
                continue
            as_pos = int(anc.get("char_start", 0))
            ae_pos = int(anc.get("char_end", 0))
            if ae_pos <= as_pos:
                continue
            for t_idx, (ws_s, ws_e, _rtok) in enumerate(tok_spans):
                if ws_e <= as_pos or ws_s >= ae_pos:
                    continue
                ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                if te <= ts or not PLAIN_HEB_RE.match(orig):
                    continue
                # Explicit Rambam Kings & Wars typo check (`ה' מלאכים` -> `מלכים`)
                if orig == "מלאכים" and ("Kings and Wars" in sref or "Melachim" in sref):
                    anomalies.append(
                        {
                            "tok_idx": t_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "neighbor": "מלכים",
                            "cit_ref": cit.get("display_ref_he") or sref,
                            "cit_excerpt": excerpt[:280],
                            "reason": "biblio_ref_mismatch",
                        }
                    )
                    continue
                # Explicit Tractate Eruvin OCR typo check (`עירוכין` -> `עירובין`)
                if orig == "עירוכין" and "Eruvin" in sref:
                    anomalies.append(
                        {
                            "tok_idx": t_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "neighbor": "עירובין",
                            "cit_ref": cit.get("display_ref_he") or sref,
                            "cit_excerpt": excerpt[:280],
                            "reason": "biblio_ref_mismatch",
                        }
                    )
                    continue
                if len(orig) < 4 or orig in CITATION_CUE_STOPWORDS:
                    continue
                if orig in ex_stems or (orig[0] in "והבכלמש" and orig[1:] in ex_stems):
                    continue
                # Find 1-edit substitution/deletion/insertion neighbor present inside the verified excerpt
                best_ex_nbr = None
                is_ocr = False
                for i in range(len(orig)):
                    for ch in HEBREW_ALPHABET:
                        if ch == orig[i]:
                            continue
                        cand = orig[:i] + ch + orig[i + 1 :]
                        if cand in ex_words:
                            best_ex_nbr = cand
                            is_ocr = _is_ocr_confused_pair(orig[i], ch)
                            break
                    if best_ex_nbr:
                        break
                if not best_ex_nbr:
                    for i in range(len(orig)):
                        cand = orig[:i] + orig[i + 1 :]
                        if len(cand) >= 3 and cand in ex_words:
                            best_ex_nbr = cand
                            break
                if not best_ex_nbr:
                    for i in range(len(orig) + 1):
                        for ch in HEBREW_ALPHABET:
                            cand = orig[:i] + ch + orig[i:]
                            if cand in ex_words:
                                best_ex_nbr = cand
                                break
                        if best_ex_nbr:
                            break
                if not best_ex_nbr:
                    continue

                b_prob = berel_scores[t_idx] if t_idx < len(berel_scores) else 0.0
                sm_c = int(sm_counts.get(orig, 0))
                cl_c = int(classical_counts.get(orig, 0))
                if b_prob >= 0.35 or (sm_c <= 5 and is_ocr) or (cl_c <= 5 and sm_c <= 5):
                    anomalies.append(
                        {
                            "tok_idx": t_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "neighbor": best_ex_nbr,
                            "cit_ref": cit.get("display_ref_he") or sref,
                            "cit_excerpt": excerpt[:280],
                            "reason": "quote_edit1_in_excerpt",
                        }
                    )
    return anomalies


def _run_berel_on_shards(
    shards: list[tuple[Path, dict[str, Any]]],
    cfg: TypoDetectionConfig,
) -> dict[tuple[str, int], list[float]]:
    """Run Sefaria BEREL 3.0 error detector locally over all shard segments."""
    import torch  # type: ignore
    from transformers import AutoModelForTokenClassification, AutoTokenizer  # type: ignore

    torch.set_num_threads(max(1, min(12, torch.get_num_threads())))
    tok = AutoTokenizer.from_pretrained(cfg.berel_model_id, local_files_only=True, use_fast=True)
    mdl = AutoModelForTokenClassification.from_pretrained(cfg.berel_model_id, local_files_only=True).eval()
    err_id = _resolve_berel_error_label_id(getattr(mdl.config, "id2label", None))
    print(f"[BEREL] Loaded {cfg.berel_model_id} (err_label_id={err_id}, id2label={mdl.config.id2label})", flush=True)

    scores_by_seg: dict[tuple[str, int], list[float]] = {}
    for idx_s, (_sp, doc) in enumerate(shards, 1):
        mid = doc["maamar_id"]
        for seg in doc.get("segments", []):
            raw = seg.get("source_raw", "")
            tok_words = [m.group(0) for m in re.finditer(r"\S+", raw)]
            scores_by_seg[(mid, seg["seg_index"])] = score_berel_windows_for_tokens(
                tok_words,
                tok,
                mdl,
                error_label_id=err_id,
                window_words=cfg.window_words,
                window_stride=cfg.window_stride,
                max_length=cfg.max_length,
            )
        if idx_s % 30 == 0 or idx_s == len(shards):
            print(f"[BEREL] Scored {idx_s}/{len(shards)} maamarim...", flush=True)
    return scores_by_seg


def scan_corpus_candidates(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    berel_scores_override: dict[tuple[str, int], list[float]] | None = None,
    shards_override: list[tuple[Path, dict[str, Any]]] | None = None,
    sm_counts_override: Counter[str] | None = None,
    classical_counts_override: Counter[str] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
    skip_curated: bool = True,
    typo_overrides_path: Path = TYPO_OVERRIDES_PATH,
) -> dict[str, Any]:
    """Run all 4 detection channels on scoped shards, merge signals per span, and pack triage batches."""
    run_dir.mkdir(parents=True, exist_ok=True)
    triage_dir = run_dir / "typo_triage_batches"
    triage_dir.mkdir(parents=True, exist_ok=True)
    for old_b in triage_dir.glob("tbatch_*.json"):
        old_b.unlink()

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    if sm_counts_override is not None and classical_counts_override is not None:
        sm_counts, classical_counts = sm_counts_override, classical_counts_override
    else:
        sm_counts, classical_counts = _build_or_load_vocab_stats(run_dir, all_shards_list)

    # Load optional live Sefaria JSONs dynamically across all 68 sections
    live_he_by_sec: dict[str, list[Any]] = {}
    live_dir = resolve_typo_live_dir(run_dir)
    if live_dir.is_dir():
        for lp in sorted(live_dir.glob("*.json")):
            sec_k = resolve_section_id(lp.stem) or lp.stem.lower()
            try:
                live_he_by_sec[sec_k] = json.loads(lp.read_text(encoding="utf-8")).get("he") or []
            except Exception:
                continue

    # Count recurring rashei_tevos across full corpus so small-slice imports keep frequency context
    rt_freq: Counter[str] = Counter()
    for _sp, doc in all_shards_list:
        for seg in doc.get("segments", []):
            for rt in seg.get("rashei_tevos", []):
                rt_freq[rtr.normalize_tok(rt["abbr"])] += 1

    if berel_scores_override is not None:
        berel_scores_by_seg = berel_scores_override
    else:
        berel_scores_by_seg = _run_berel_on_shards(target_shards, cfg)

    curated_spans: set[tuple[str, int, int, int, str]] = set()
    if skip_curated:
        for (cmid, cs_idx), tp_list in load_typo_overrides(typo_overrides_path).items():
            for tp in tp_list:
                curated_spans.add(
                    (
                        cmid,
                        cs_idx,
                        int(tp.get("char_start", -1)),
                        int(tp.get("char_end", -1)),
                        str(tp.get("original_he") or ""),
                    )
                )

    candidates_map: dict[tuple[str, int, int, int], dict[str, Any]] = {}
    chan_counts: Counter[str] = Counter()
    skipped_curated = 0

    def _ensure_cand(
        mid: str,
        s_idx: int,
        ts: int,
        te: int,
        tok_idx: int,
        raw: str,
        nk_words: list[str],
        tok_spans: list[tuple[int, int, str]],
        berel_p: float,
    ) -> dict[str, Any]:
        key = (mid, s_idx, ts, te)
        if key not in candidates_map:
            orig_he = raw[ts:te]
            cur_nk = nk_words[tok_idx] if len(nk_words) == len(tok_spans) and tok_idx < len(nk_words) else orig_he
            # Strip outer punct from current_nikud matching orig_he
            cur_nk_clean = strip_outer_punct(cur_nk)[1] if strip_diacritics(strip_outer_punct(cur_nk)[1]) == strip_diacritics(orig_he) else cur_nk
            nk_ctx_tokens = nk_words[max(0, tok_idx - 7) : min(len(nk_words), tok_idx + 8)] if len(nk_words) == len(tok_spans) else []
            candidates_map[key] = {
                "maamar_id": mid,
                "seg_index": s_idx,
                "char_start": ts,
                "char_end": te,
                "tok_idx": tok_idx,
                "original_he": orig_he,
                "current_nikud": cur_nk_clean,
                "context_raw": extract_context_window(raw, ts, te, radius_words=18),
                "context_nikud": " ".join(nk_ctx_tokens),
                "channels": [],
                "signals": {
                    "berel_prob": round(berel_p, 4),
                    "sm_count": int(sm_counts.get(orig_he, 0)),
                    "classical_count": int(classical_counts.get(orig_he, 0)),
                    "suggested_neighbors": [],
                },
            }
        return candidates_map[key]

    for _sp, doc in target_shards:
        mid = doc["maamar_id"]
        cits = doc.get("citations", [])
        for seg in doc.get("segments", []):
            s_idx = seg["seg_index"]
            raw = seg.get("source_raw", "")
            nk_raw = seg.get("source_nikud", "")
            tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
            nk_words = nk_raw.split()
            b_scores = berel_scores_by_seg.get((mid, s_idx), [0.0] * len(tok_spans))

            rt_by_span = {(rt["char_start"], rt["char_end"]): rt for rt in seg.get("rashei_tevos", [])}
            glosses = seg.get("glosses_he", [])

            # Channel B: Live Sefaria API diff
            api_diffs = diff_segment_against_live_sefaria(seg, live_he_by_sec) if live_he_by_sec else []
            for df in api_diffs:
                bp = b_scores[df["tok_idx"]] if df["tok_idx"] < len(b_scores) else 0.0
                cand = _ensure_cand(mid, s_idx, df["char_start"], df["char_end"], df["tok_idx"], raw, nk_words, tok_spans, bp)
                if "sefaria_api_diff" not in cand["channels"]:
                    cand["channels"].append("sefaria_api_diff")
                    chan_counts["sefaria_api_diff"] += 1
                cand["signals"]["api_diff"] = df["api_suggested_he"]

            # Channel D: Citation anchor anomalies
            cit_anoms = find_citation_anchor_anomalies(seg, cits, tok_spans, b_scores, sm_counts, classical_counts)
            for ca in cit_anoms:
                bp = b_scores[ca["tok_idx"]] if ca["tok_idx"] < len(b_scores) else 0.0
                cand = _ensure_cand(mid, s_idx, ca["char_start"], ca["char_end"], ca["tok_idx"], raw, nk_words, tok_spans, bp)
                if "citation_compare" not in cand["channels"]:
                    cand["channels"].append("citation_compare")
                    chan_counts["citation_compare"] += 1
                cand["signals"]["overlapping_citation_ref"] = ca["cit_ref"]
                cand["signals"]["overlapping_citation_excerpt"] = ca["cit_excerpt"]
                if ca["neighbor"] not in [x["word"] for x in cand["signals"]["suggested_neighbors"]]:
                    cand["signals"]["suggested_neighbors"].append(
                        {"word": ca["neighbor"], "edit_kind": ca["reason"], "ocr_pair": True}
                    )

            # Channel A (BEREL) & Channel C (Hapax / Medial-Final / Split)
            for t_idx, (ws_s, ws_e, rtok) in enumerate(tok_spans):
                ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                if te <= ts or not HEBREW_LETTER_RE.search(orig):
                    continue
                b_prob = float(b_scores[t_idx]) if t_idx < len(b_scores) else 0.0
                is_plain = bool(PLAIN_HEB_RE.match(orig))
                sm_c = int(sm_counts.get(orig, 0)) if is_plain else 0
                cl_c = int(classical_counts.get(orig, 0)) if is_plain else 0

                # Check Channel C first (even if BEREL didn't fire high)
                c_hit = False
                c_neighbors: list[dict[str, Any]] = []
                if is_plain and MEDIAL_FINAL_RE.search(orig):
                    c_hit = True
                    c_neighbors = generate_edit1_neighbors(
                        orig, sm_counts, classical_counts, min_sm=5, min_classical=50
                    )
                elif (
                    is_plain
                    and len(orig) >= cfg.min_word_len
                    and sm_c <= cfg.hapax_max_sm_count
                    and cl_c <= cfg.hapax_max_classical_count
                ):
                    c_neighbors = generate_edit1_neighbors(
                        orig,
                        sm_counts,
                        classical_counts,
                        min_sm=cfg.neighbor_min_sm_count,
                        min_classical=cfg.neighbor_min_classical_count,
                    )
                    if c_neighbors:
                        c_hit = True

                # Check split-word fragment: current word has 0 SM & <=2 classical and joined with next/prev is common
                if not c_hit and is_plain and 1 <= len(orig) <= 4 and sm_c == 0 and cl_c <= 2 and t_idx + 1 < len(tok_spans):
                    _, _, next_orig = trim_token_span(raw, tok_spans[t_idx + 1][0], tok_spans[t_idx + 1][1])
                    if PLAIN_HEB_RE.match(next_orig) and 1 <= len(next_orig) <= 5:
                        joined = orig + next_orig
                        if sm_counts.get(joined, 0) >= 30 or classical_counts.get(joined, 0) >= 500:
                            c_hit = True
                            c_neighbors = [{"word": joined, "edit_kind": "merge_split", "ocr_pair": False}]

                # Check Channel A (BEREL) with Piotrków abbreviation pre-filter
                is_common_rt = False
                if (ts, te) in rt_by_span and rt_freq.get(rtr.normalize_tok(orig), 0) >= 2:
                    is_common_rt = True
                norm_g = na.normalize_geresh(orig)
                if norm_g in na.EXPLICIT_GERESH_EXPANSIONS or norm_g in na.SKIP_GERESH_EXACT:
                    is_common_rt = True

                a_high = b_prob >= cfg.berel_triage_threshold and (not is_common_rt or b_prob >= cfg.berel_rt_override_threshold)
                a_corrob = (b_prob >= cfg.berel_corrob_threshold) and (
                    c_hit
                    or (mid, s_idx, ts, te) in candidates_map
                    or (is_plain and len(orig) >= 4 and sm_c <= 3 and cl_c <= 50 and bool(generate_edit1_neighbors(orig, sm_counts, classical_counts)))
                )

                if a_high or a_corrob or c_hit:
                    cand = _ensure_cand(mid, s_idx, ts, te, t_idx, raw, nk_words, tok_spans, b_prob)
                    if a_high or a_corrob:
                        if "sefaria_berel" not in cand["channels"]:
                            cand["channels"].append("sefaria_berel")
                            chan_counts["sefaria_berel"] += 1
                    if c_hit:
                        if "corpus_hapax" not in cand["channels"]:
                            cand["channels"].append("corpus_hapax")
                            chan_counts["corpus_hapax"] += 1
                    elif a_high and is_plain and not cand["signals"]["suggested_neighbors"]:
                        c_neighbors = generate_edit1_neighbors(
                            orig, sm_counts, classical_counts, min_sm=10, min_classical=100
                        )
                    for nb in c_neighbors:
                        if nb["word"] not in [x["word"] for x in cand["signals"]["suggested_neighbors"]]:
                            cand["signals"]["suggested_neighbors"].append(
                                {"word": nb["word"], "edit_kind": nb["edit_kind"], "ocr_pair": nb.get("ocr_pair", False)}
                            )
                    # Attach any overlapping citation or gloss hint to help triage
                    if not cand["signals"].get("overlapping_citation_ref"):
                        for cit in cits:
                            if cit.get("seg_index") != s_idx:
                                continue
                            anc = cit.get("source_anchor") or {}
                            if anc.get("char_start", 0) <= ts and te <= anc.get("char_end", 0):
                                cand["signals"]["overlapping_citation_ref"] = cit.get("display_ref_he") or cit.get("sefaria_ref")
                                if cit.get("canonical_excerpt_he"):
                                    cand["signals"]["overlapping_citation_excerpt"] = cit["canonical_excerpt_he"][:280]
                                break
                    for gl in glosses:
                        if gl.get("char_start", 0) <= ts and te <= gl.get("char_end", 0):
                            cand["signals"]["overlapping_gloss"] = f"{gl.get('phrase_he')} -> {gl.get('gloss_he')}"
                            break

    ordered_raw = sorted(
        candidates_map.values(),
        key=lambda c: (c["maamar_id"], c["seg_index"], c["char_start"]),
    )
    ordered: list[dict[str, Any]] = []
    for c in ordered_raw:
        if skip_curated and (c["maamar_id"], c["seg_index"], c["char_start"], c["char_end"], c["original_he"]) in curated_spans:
            skipped_curated += 1
            continue
        ordered.append(c)

    for idx, c in enumerate(ordered, 1):
        c["tid"] = f"typo-{idx:04d}"

    scoped_mids = sorted(doc["maamar_id"] for _sp, doc in target_shards)
    atomic_write_json(
        run_dir / "typo_candidates.json",
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "scoped_maamar_ids": scoped_mids,
            "channel_counts": dict(chan_counts),
            "skipped_curated": skipped_curated,
            "total_candidates": len(ordered),
            "candidates": ordered,
        },
        indent=2,
    )

    batches = (
        pack_batches(
            ordered,
            target_bytes=36_000,
            max_bytes=44_000,
            hard_cap_bytes=46_080,
            max_items=28,
            min_tail_items=3,
        )
        if ordered
        else []
    )
    for b_idx, batch in enumerate(batches, 1):
        bp = triage_dir / f"tbatch_{b_idx:02d}.json"
        atomic_write_json(bp, batch, indent=None)

    summary = {
        "scoped_maamar_ids": scoped_mids,
        "skipped_curated": skipped_curated,
        "total_candidates": len(ordered),
        "channel_counts": dict(chan_counts),
        "batch_count": len(batches),
    }
    print(
        f"[Scan] Scoped={len(scoped_mids)} shards; total candidates={len(ordered)} "
        f"(skipped_curated={skipped_curated}) across {len(batches)} triage batches. Channels: {dict(chan_counts)}"
    )
    return summary


def prepare_blind_batches(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    shards_override: list[tuple[Path, dict[str, Any]]] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
) -> dict[str, Any]:
    """Strip triage metadata, inject clean-word Canary Decoys, and emit blind verifier batches."""
    cand_path = resolve_typo_candidates_path(run_dir)
    cand_doc = json.loads(cand_path.read_text(encoding="utf-8"))
    cands = cand_doc.get("candidates", [])
    cand_by_tid = {c["tid"]: c for c in cands}

    triage_dir = resolve_typo_triage_authored_dir(run_dir)
    verdicts_map = load_verdicts_map(triage_dir, pattern="tverdict_*.json") if cands else {}

    gate(
        len(verdicts_map) == len(cands) and all(tid in verdicts_map for tid in cand_by_tid),
        "typo_prepare_blind",
        "incomplete_triage_verdicts",
        f"Missing triage verdicts: {len(verdicts_map)}/{len(cands)} covered in {triage_dir}",
    )

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    shard_by_mid = {doc["maamar_id"]: doc for _sp, doc in all_shards_list}

    real_items: list[dict[str, Any]] = []
    nikud_fixes: list[dict[str, Any]] = []
    flagged_keys: set[tuple[str, int, int, int]] = set()

    for tid, c in cand_by_tid.items():
        flagged_keys.add((c["maamar_id"], c["seg_index"], c["char_start"], c["char_end"]))
        tv = verdicts_map[tid]
        dec = tv.get("decision")
        if dec == "confirmed_typo":
            doc = shard_by_mid[c["maamar_id"]]
            seg = next(s for s in doc["segments"] if s["seg_index"] == c["seg_index"])
            raw = seg["source_raw"]
            ctx_wide = extract_context_window(raw, c["char_start"], c["char_end"], radius_words=24)
            blind_entry: dict[str, Any] = {
                "is_canary": False,
                "tid": tid,
                "maamar_id": c["maamar_id"],
                "seg_index": c["seg_index"],
                "char_start": c["char_start"],
                "char_end": c["char_end"],
                "tok_idx": c["tok_idx"],
                "original_he": c["original_he"],
                "proposed_he": tv["suggested_he"],
                "proposed_kind": tv["kind"],
                "proposed_note_he": tv["note_he"],
                "proposed_nikud": tv.get("suggested_nikud"),
                "channels": c.get("channels", []),
                "context_raw": ctx_wide,
            }
            if c.get("signals", {}).get("overlapping_citation_excerpt"):
                blind_entry["citation_ref_he"] = c["signals"].get("overlapping_citation_ref", "")
                blind_entry["citation_excerpt_he"] = c["signals"]["overlapping_citation_excerpt"]
            real_items.append(blind_entry)
        elif dec == "nikud_only":
            nikud_fixes.append(
                {
                    "tid": tid,
                    "maamar_id": c["maamar_id"],
                    "seg_index": c["seg_index"],
                    "char_start": c["char_start"],
                    "char_end": c["char_end"],
                    "tok_idx": c["tok_idx"],
                    "original_he": c["original_he"],
                    "fixed_nikud": tv["fixed_nikud"],
                    "note_he": tv.get("note_he", ""),
                }
            )

    atomic_write_json(run_dir / "typo_nikud_fixes_proposed.json", {"items": nikud_fixes}, indent=2)

    blind_dir = run_dir / "typo_blind_batches"
    blind_dir.mkdir(parents=True, exist_ok=True)
    for old_b in blind_dir.glob("tbbatch_*.json"):
        old_b.unlink()

    if not real_items:
        seed = derive_run_seed(run_dir.name, "typo_blind")
        atomic_write_json(
            run_dir / "typo_blind_key.json",
            {
                "seed": seed,
                "real_count": 0,
                "canary_count": 0,
                "nikud_only_count": len(nikud_fixes),
                "items": [],
            },
            indent=2,
        )
        print(f"[PrepareBlind] Real=0, Canaries=0, NikudOnly={len(nikud_fixes)}, Batches=0")
        return {
            "real_count": 0,
            "canary_count": 0,
            "nikud_only_count": len(nikud_fixes),
            "batch_count": 0,
        }

    # Build clean-word Canary Decoys with edit-distance-1 distractor replacements
    needed_canaries = max(cfg.min_canaries, math.ceil(len(real_items) * cfg.canary_ratio))
    all_vocab: Counter[str] = Counter()
    for _sp, doc in all_shards_list:
        for seg in doc.get("segments", []):
            for w in re.findall(r"[\u05D0-\u05EA]+", seg.get("source_raw", "")):
                all_vocab[w] += 1

    def _collect_clean_pool(source_shards: list[tuple[Path, dict[str, Any]]], min_freq: int, allow_multi_per_seg: bool = False) -> list[dict[str, Any]]:
        pool: list[dict[str, Any]] = []
        seen_spans: set[tuple[str, int, int, int]] = set()
        for _sp, doc in source_shards:
            mid = doc["maamar_id"]
            for seg in doc.get("segments", []):
                s_idx = seg["seg_index"]
                if seg.get("discourse_role") == "year_header":
                    continue
                raw = seg.get("source_raw", "")
                for ws_s, ws_e, _rtok in [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]:
                    ts, te, orig = trim_token_span(raw, ws_s, ws_e)
                    if not PLAIN_HEB_RE.match(orig) or len(orig) < 4:
                        continue
                    span_k = (mid, s_idx, ts, te)
                    if span_k in flagged_keys or span_k in seen_spans:
                        continue
                    if all_vocab[orig] < min_freq:
                        continue
                    distractors = [
                        nb["word"]
                        for nb in generate_edit1_neighbors(orig, all_vocab, {}, min_sm=2, min_classical=10**9)
                        if nb["edit_kind"] == "sub" and nb["word"] != orig
                    ]
                    if not distractors:
                        continue
                    seen_spans.add(span_k)
                    pool.append(
                        {
                            "maamar_id": mid,
                            "seg_index": s_idx,
                            "char_start": ts,
                            "char_end": te,
                            "original_he": orig,
                            "proposed_he": distractors[0],
                            "context_raw": extract_context_window(raw, ts, te, radius_words=24),
                        }
                    )
                    if not allow_multi_per_seg:
                        break
        return pool

    clean_pool = _collect_clean_pool(target_shards, min_freq=8, allow_multi_per_seg=False)
    if len(clean_pool) < needed_canaries:
        clean_pool = _collect_clean_pool(target_shards, min_freq=2, allow_multi_per_seg=True)
    if len(clean_pool) < needed_canaries and len(all_shards_list) > len(target_shards):
        clean_pool = _collect_clean_pool(all_shards_list, min_freq=8, allow_multi_per_seg=False)

    def _sample_canaries(rng: Any, count: int) -> list[dict[str, Any]]:
        if not clean_pool:
            return []
        k = min(count, len(clean_pool))
        picked = rng.sample(clean_pool, k)
        out_c: list[dict[str, Any]] = []
        for idx_c, p in enumerate(picked, 1):
            out_c.append(
                {
                    "is_canary": True,
                    "tid": f"canary-{idx_c:02d}",
                    "maamar_id": p["maamar_id"],
                    "seg_index": p["seg_index"],
                    "char_start": p["char_start"],
                    "char_end": p["char_end"],
                    "original_he": p["original_he"],
                    "proposed_he": p["proposed_he"],
                    "context_raw": p["context_raw"],
                }
            )
        return out_c

    combined, seed = inject_canary_decoys(
        real_items,
        _sample_canaries,
        run_id=run_dir.name,
        stage="typo_blind",
        ratio=cfg.canary_ratio,
        min_decoys=cfg.min_canaries,
        shuffle=True,
    )

    key_entries: list[dict[str, Any]] = []
    public_items: list[dict[str, Any]] = []
    for idx, item in enumerate(combined, 1):
        bid = f"tb-{idx:04d}"
        key_entries.append({**item, "bid": bid})
        pub: dict[str, Any] = {
            "bid": bid,
            "maamar_id": item["maamar_id"],
            "seg_index": item["seg_index"],
            "original_he": item["original_he"],
            "proposed_he": item["proposed_he"],
            "context_raw": item["context_raw"],
        }
        if item.get("citation_excerpt_he"):
            pub["citation_ref_he"] = item.get("citation_ref_he", "")
            pub["citation_excerpt_he"] = item["citation_excerpt_he"]
        public_items.append(pub)

    atomic_write_json(
        run_dir / "typo_blind_key.json",
        {
            "seed": seed,
            "real_count": len(real_items),
            "canary_count": sum(1 for x in key_entries if x["is_canary"]),
            "nikud_only_count": len(nikud_fixes),
            "items": key_entries,
        },
        indent=2,
    )

    batches = pack_batches(
        public_items,
        target_bytes=36_000,
        max_bytes=44_000,
        hard_cap_bytes=46_080,
        max_items=26,
        min_tail_items=3,
    )
    for b_idx, batch in enumerate(batches, 1):
        atomic_write_json(blind_dir / f"tbbatch_{b_idx:02d}.json", batch, indent=None)

    print(
        f"[PrepareBlind] Real={len(real_items)}, Canaries={sum(1 for x in key_entries if x['is_canary'])}, "
        f"NikudOnly={len(nikud_fixes)}, Batches={len(batches)}"
    )
    return {
        "real_count": len(real_items),
        "canary_count": sum(1 for x in key_entries if x["is_canary"]),
        "nikud_only_count": len(nikud_fixes),
        "batch_count": len(batches),
    }


def _build_corpus_pointed_lookup(shards: list[tuple[Path, dict[str, Any]]]) -> dict[str, str]:
    """Build unpointed_core -> most frequent valid pointed form from corpus source_nikud."""
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for _sp, doc in shards:
        for seg in doc.get("segments", []):
            for ntok in seg.get("source_nikud", "").split():
                _, core, _ = strip_outer_punct(ntok)
                if not na.has_vowel(core) or _has_double_vowel(core):
                    continue
                plain = strip_diacritics(core)
                counts[plain][core] += 1
    return {plain: cnt.most_common(1)[0][0] for plain, cnt in counts.items()}


def _lookup_sqlite_pointed(word: str, cur: sqlite3.Cursor) -> str | None:
    """Search pointed SQLite segments (Tanach/Midrash/Siddur) for a clean pointed spelling of `word`."""
    rows = cur.execute(
        "SELECT he_text FROM segments WHERE he_consonants LIKE ? AND he_text != he_consonants LIMIT 40",
        (f"%{word}%",),
    ).fetchall()
    hits: Counter[str] = Counter()
    for (htxt,) in rows:
        for tok in clean_html(htxt or "").split():
            _, core, _ = strip_outer_punct(tok)
            cleaned = na.CANTILLATION_AND_META_RE.sub("", core)
            if strip_diacritics(cleaned) == word and na.has_vowel(cleaned) and not _has_double_vowel(cleaned):
                hits[cleaned] += 1
    return hits.most_common(1)[0][0] if hits else None


def _vocalize_phrase_via_dicta(phrase_he: str) -> str | None:
    """Optionally call Dicta Nakdan on a short corrected phrase and project back onto `phrase_he`."""
    for ep in na.DICTA_ENDPOINTS:
        res = http_post_json(
            ep,
            {
                "task": "nakdan",
                "genre": "rabbinic",
                "data": phrase_he,
                "addmorph": False,
                "keepqq": True,
                "keepktivmale": True,
                "keepmetagim": False,
            },
            headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuel/1.0"},
            max_retries=2,
            timeout=20.0,
        )
        if not res.ok or not isinstance(res.data, list):
            continue
        pointed_raw = "".join(
            na.clean_dicta_option(it["options"][0]) if (not it.get("sep") and it.get("options")) else str(it.get("word", ""))
            for it in res.data
            if isinstance(it, dict)
        )
        words_raw = phrase_he.split()
        words_p = pointed_raw.split()
        if len(words_raw) != len(words_p):
            continue
        projected: list[str] = []
        for rw, pw in zip(words_raw, words_p):
            pr = na.project_nikud_onto_raw(rw, pw)
            if not pr or not na.has_vowel(pr) or _has_double_vowel(pr):
                projected = []
                break
            projected.append(pr)
        if projected:
            return " ".join(projected)
    return None


def _reconstruct_segment_nikud(raw: str, tok_spans: list[tuple[int, int, str]], choices: list[str]) -> str:
    parts: list[str] = []
    pos = 0
    for (rs, re_end, _), pt in zip(tok_spans, choices):
        parts.append(raw[pos:rs])
        parts.append(pt)
        pos = re_end
    parts.append(raw[pos:])
    out = "".join(parts)
    gate(
        na.strip_nikud(out) == na.strip_nikud(raw),
        "typo_apply",
        "consonant_invariant_failed",
        f"Consonant drift while applying nikud fixes: {raw[:60]!r}",
    )
    return out


def apply_verified_typos_and_nikud(
    run_dir: Path,
    *,
    cfg: TypoDetectionConfig = DEFAULT_CONFIG,
    vocalize_suggestions: bool = False,
    shards_override: list[tuple[Path, dict[str, Any]]] | None = None,
    sqlite_path: Path = SQLITE_PATH,
    typo_overrides_path: Path = TYPO_OVERRIDES_PATH,
    contextual_overrides_path: Path = CONTEXTUAL_OVERRIDES_PATH,
    manifest_path: Path = MANIFEST_PATH,
    audit_log_path: Path = TYPO_AUDIT_LOG_PATH,
    extra_nikud_fixes: list[dict[str, Any]] | None = None,
    sections: list[str] | None = None,
    maamar_ids: list[str] | None = None,
    all_shards: bool = False,
) -> dict[str, Any]:
    """Enforce Canary gate, write persistent overrides, and update scoped shards with verified typos & nikud fixes."""
    key_doc = json.loads((run_dir / "typo_blind_key.json").read_text(encoding="utf-8"))
    key_items = key_doc.get("items", [])

    if key_items:
        verdicts_map = load_verdicts_map(resolve_typo_blind_verdicts_dir(run_dir), pattern="tbverdict_*.json")
        gate(
            len(verdicts_map) == len(key_items) and all(it["bid"] in verdicts_map for it in key_items),
            "typo_blind",
            "incomplete_blind_verdicts",
            f"Missing blind verdicts: {len(verdicts_map)}/{len(key_items)}",
        )
        total_decoys = sum(1 for it in key_items if it.get("is_canary"))
        false_accepts = sum(
            1
            for it in key_items
            if it.get("is_canary") and (verdicts_map[it["bid"]].get("v") or verdicts_map[it["bid"]].get("verdict")) == "accepted"
        )
        canary_rate = enforce_canary_gate(
            total_decoys,
            false_accepts,
            max_rate=cfg.canary_max_false_accept_rate,
            stage="typo_blind",
        )
    else:
        verdicts_map = {}
        total_decoys = 0
        false_accepts = 0
        canary_rate = 0.0

    # Load nikud_only fixes (from triage + optional extra list) before computing target scope
    nikud_prop_path = resolve_typo_nikud_proposed_path(run_dir)
    nikud_items = list(json.loads(nikud_prop_path.read_text(encoding="utf-8")).get("items", [])) if nikud_prop_path.exists() else []
    extra_path = resolve_typo_nikud_extra_path(run_dir)
    if extra_path.exists():
        nikud_items.extend(json.loads(extra_path.read_text(encoding="utf-8")).get("items", []))
    if extra_nikud_fixes:
        nikud_items.extend(extra_nikud_fixes)

    target_shards, all_shards_list = _load_scoped_shards(
        run_dir,
        sections=sections,
        maamar_ids=maamar_ids,
        all_shards=all_shards,
        shards_override=shards_override,
    )
    scoped_mids: set[str] = {doc["maamar_id"] for _sp, doc in target_shards}
    if not sections and not maamar_ids and not all_shards:
        cand_path = resolve_typo_candidates_path(run_dir)
        if cand_path.exists():
            cand_meta = json.loads(cand_path.read_text(encoding="utf-8"))
            for cmid in cand_meta.get("scoped_maamar_ids") or []:
                scoped_mids.add(str(cmid))
        for it in key_items:
            if not it.get("is_canary") and it.get("maamar_id"):
                scoped_mids.add(str(it["maamar_id"]))
        for nf in nikud_items:
            if nf.get("maamar_id"):
                scoped_mids.add(str(nf["maamar_id"]))

    shard_map = {
        doc["maamar_id"]: (sp, doc)
        for sp, doc in all_shards_list
        if doc["maamar_id"] in scoped_mids
    }
    pointed_lookup = _build_corpus_pointed_lookup(all_shards_list)

    sqlite_conn = sqlite3.connect(str(sqlite_path)) if sqlite_path.exists() else None
    sqlite_cur = sqlite_conn.cursor() if sqlite_conn is not None else None

    def _resolve_suggested_nikud(sugg_he: str, proposed_nk: str | None) -> str | None:
        if proposed_nk and na.has_vowel(proposed_nk) and strip_diacritics(proposed_nk) == strip_diacritics(sugg_he):
            cleaned_p = na.CANTILLATION_AND_META_RE.sub("", proposed_nk)
            if not _has_double_vowel(cleaned_p) and strip_diacritics(cleaned_p) == strip_diacritics(sugg_he):
                return cleaned_p
        parts = sugg_he.split()
        resolved_parts: list[str] = []
        for pw in parts:
            p_cand = pointed_lookup.get(pw)
            if not p_cand and sqlite_cur is not None:
                p_cand = _lookup_sqlite_pointed(pw, sqlite_cur)
            if not p_cand or strip_diacritics(p_cand) != pw or _has_double_vowel(p_cand):
                resolved_parts = []
                break
            resolved_parts.append(p_cand)
        if resolved_parts:
            return " ".join(resolved_parts)
        if vocalize_suggestions:
            return _vocalize_phrase_via_dicta(sugg_he)
        return None

    def _detection_source(channels: list[str]) -> str:
        if len(channels) >= 2:
            return "hybrid_verified"
        ch = channels[0] if channels else "sefaria_berel"
        if ch in ("sefaria_berel", "sefaria_api_diff", "corpus_hapax", "citation_compare"):
            return ch
        return "hybrid_verified"

    accepted_by_seg: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    kind_counts: Counter[str] = Counter()
    rejected_real = 0

    for it in key_items:
        if it.get("is_canary"):
            continue
        v = verdicts_map[it["bid"]]
        verdict_val = v.get("v") or v.get("verdict")
        if verdict_val != "accepted":
            rejected_real += 1
            continue
        mid = it["maamar_id"]
        s_idx = int(it["seg_index"])
        sugg_he = str(v.get("suggested_he") or it["proposed_he"]).strip()
        kind = str(v.get("kind") or it["proposed_kind"]).strip()
        note_he = str(v.get("note_he") or it["proposed_note_he"]).strip()
        ts, te = int(it["char_start"]), int(it["char_end"])
        orig_he = it["original_he"]

        tp_obj: dict[str, Any] = {
            "char_start": ts,
            "char_end": te,
            "original_he": orig_he,
            "suggested_he": sugg_he,
            "kind": kind,
            "note_he": note_he,
            "detection_source": _detection_source(it.get("channels", [])),
        }
        sugg_nk = _resolve_suggested_nikud(sugg_he, it.get("proposed_nikud"))
        if sugg_nk:
            tp_obj["suggested_nikud"] = sugg_nk
        accepted_by_seg[(mid, s_idx)].append(tp_obj)
        kind_counts[kind] += 1

    if sqlite_conn is not None:
        sqlite_conn.close()

    # Load existing persistent typo overrides if present, then upsert newly verified ones
    persisted_typos: dict[str, dict[str, Any]] = {}
    if typo_overrides_path.exists():
        try:
            old_t = json.loads(typo_overrides_path.read_text(encoding="utf-8"))
            persisted_typos = dict(old_t.get("overrides", {}))
        except Exception:
            persisted_typos = {}
    curated_by_seg = load_typo_overrides(typo_overrides_path)

    applied_typos = 0
    dirty_mids: set[str] = set()

    # Validate newly accepted typos, upsert into persistent overrides, and apply to scoped shards
    for (mid, s_idx), tp_list in accepted_by_seg.items():
        if mid not in shard_map:
            continue
        _sp, doc = shard_map[mid]
        seg = next(s for s in doc["segments"] if s["seg_index"] == s_idx)
        raw = seg["source_raw"]
        replace_edits = [
            pe for pe in (seg.get("editorial") or {}).get("punct_edits", []) if (pe.get("replace_len") or 0) > 0
        ]
        tp_sorted = sorted(tp_list, key=lambda x: (x["char_start"], x["char_end"]))
        prev_end = 0
        for tp in tp_sorted:
            ts, te = tp["char_start"], tp["char_end"]
            gate(
                ts >= prev_end and 0 <= ts < te <= len(raw) and raw[ts:te] == tp["original_he"],
                "typo_apply",
                "invalid_typo_span",
                f"Invalid/overlapping typo span [{ts}:{te}] in {mid} seg {s_idx}",
            )
            gate(
                strip_diacritics(tp["suggested_he"]) != strip_diacritics(tp["original_he"]),
                "typo_apply",
                "noop_typo",
                f"Typo suggestion identical to original consonants in {mid} seg {s_idx}: {tp['original_he']!r}",
            )
            for pe in replace_edits:
                rp, rlen = pe["raw_pos"], pe["replace_len"]
                gate(
                    rp + rlen <= ts or rp >= te,
                    "typo_apply",
                    "punct_collision",
                    f"Typo [{ts}:{te}] collides with replace_len>0 punct_edit [{rp}:{rp+rlen}] in {mid} seg {s_idx}",
                )
            prev_end = te
            ov_key = f"{mid}:{s_idx}:{ts}:{te}:{tp['original_he']}"
            persisted_typos[ov_key] = tp
            curated_by_seg[(mid, s_idx)] = [
                c for c in curated_by_seg.get((mid, s_idx), []) if (int(c.get("char_start", -1)), int(c.get("char_end", -1))) != (ts, te)
            ] + [tp]
            applied_typos += 1

    # Replay merged curated + newly verified typos only on scoped shards (never wiping out-of-scope shards)
    for mid, (_sp, doc) in shard_map.items():
        before_typos = [list(seg.get("typos", [])) for seg in doc.get("segments", [])]
        apply_persisted_typo_overrides_to_shard(doc, curated_by_seg)
        after_typos = [list(seg.get("typos", [])) for seg in doc.get("segments", [])]
        if after_typos != before_typos:
            dirty_mids.add(mid)

    ctx_ov_data = load_contextual_nikud_overrides(contextual_overrides_path)

    applied_nikud_fixes = 0
    for nf in nikud_items:
        mid = nf["maamar_id"]
        if mid not in shard_map:
            continue
        _sp, doc = shard_map[mid]
        s_idx = int(nf["seg_index"])
        seg = next((s for s in doc["segments"] if s["seg_index"] == s_idx), None)
        if not seg:
            continue
        raw = seg["source_raw"]
        nk = seg["source_nikud"]
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_words = nk.split()
        if len(tok_spans) != len(nk_words):
            continue

        t_idx = nf.get("tok_idx")
        if t_idx is None:
            cs, ce = int(nf["char_start"]), int(nf["char_end"])
            for idx_w, (ws_s, ws_e, _) in enumerate(tok_spans):
                if ws_s <= cs and ce <= ws_e:
                    t_idx = idx_w
                    break
        if t_idx is None or not (0 <= t_idx < len(tok_spans)):
            continue

        orig_rtok = tok_spans[t_idx][2]
        lead, core, trail = strip_outer_punct(orig_rtok)
        fixed_core = str(nf["fixed_nikud"]).strip()
        # Allow passing either bare core or full token matching orig_rtok
        if strip_diacritics(fixed_core) == strip_diacritics(orig_rtok):
            new_tok = fixed_core
        elif strip_diacritics(fixed_core) == strip_diacritics(core):
            new_tok = f"{lead}{fixed_core}{trail}"
        else:
            gate(
                False,
                "typo_apply",
                "nikud_fix_consonant_drift",
                f"nikud_only fix {fixed_core!r} drifted from {orig_rtok!r} in {mid}:{s_idx}",
            )
            continue

        gate(
            na.has_vowel(new_tok) and not _has_double_vowel(new_tok) and strip_diacritics(new_tok) == strip_diacritics(orig_rtok),
            "typo_apply",
            "invalid_nikud_fix",
            f"Invalid fixed_nikud {new_tok!r} for {orig_rtok!r} in {mid}:{s_idx}",
        )
        if nk_words[t_idx] != new_tok:
            nk_words[t_idx] = new_tok
            seg["source_nikud"] = _reconstruct_segment_nikud(raw, tok_spans, nk_words)
            applied_nikud_fixes += 1
            dirty_mids.add(mid)
        ckey = f"{mid}:{s_idx}:{t_idx}:{strip_diacritics(orig_rtok)}"
        ctx_ov_data[ckey] = new_tok

    # Persist changed scoped shards atomically
    modified_shards = 0
    for mid in sorted(dirty_mids):
        sp, doc = shard_map[mid]
        atomic_write_json(sp, doc)
        modified_shards += 1

    atomic_write_json(
        typo_overrides_path,
        {
            "schema_version": "1.0.0",
            "description": "Curated diplomatic print/OCR typo annotations (צ\"ל) verified across Shem MiShmuel.",
            "overrides": dict(sorted(persisted_typos.items())),
        },
    )
    atomic_write_json(
        contextual_overrides_path,
        {
            "schema_version": "1.0.0",
            "description": "Context-specific Layer 4 homograph resolutions keyed by maamar:seg:tok:cons (0 LLM tokens on future passes).",
            "overrides": dict(sorted(ctx_ov_data.items())),
        },
    )

    if manifest_path.exists():
        m_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        m_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(manifest_path, m_doc)

    summary = {
        "run_dir": str(run_dir.relative_to(ROOT)) if run_dir.is_relative_to(ROOT) else str(run_dir),
        "applied_at": datetime.now(timezone.utc).isoformat(),
        "scoped_maamar_ids": sorted(shard_map.keys()),
        "canary_total": total_decoys,
        "canary_false_accepts": false_accepts,
        "canary_false_accept_rate": round(canary_rate, 6),
        "accepted_typos": applied_typos,
        "rejected_real_candidates": rejected_real,
        "typos_by_kind": dict(sorted(kind_counts.items())),
        "applied_nikud_fixes": applied_nikud_fixes,
        "shards_written": modified_shards,
    }
    atomic_write_json(run_dir / "typo_apply_summary.json", summary, indent=2)
    atomic_write_json(audit_log_path, summary, indent=2)
    print(
        f"[Apply] Applied {applied_typos} verified typos ({dict(kind_counts)}) + {applied_nikud_fixes} nikud fixes; "
        f"Canary {false_accepts}/{total_decoys} ({canary_rate:.2%}); rejected {rejected_real} non-typos."
    )
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-channel Rabbinic print typo detector & diplomatic annotation pipeline")
    ap.add_argument("--download-model", action="store_true", help="Download Sefaria/BEREL_3.0-hebrew-error-detector into HF cache")
    ap.add_argument("--fetch-sefaria-live", action="store_true", help="Fetch live Sefaria section text(s) into --run-dir")
    ap.add_argument("--scan", action="store_true", help="Run all 4 offline typo channels on scoped shards and emit triage batches")
    ap.add_argument("--prepare-blind", action="store_true", help="Strip rationale, inject Canary Decoys, emit blind batches")
    ap.add_argument("--apply", action="store_true", help="Verify Canary gate and apply blind-accepted typos + nikud fixes")
    ap.add_argument("--vocalize-suggestions", action="store_true", help="Allow Dicta Nakdan fallback for missing suggested_nikud during --apply")
    ap.add_argument("--section", action="append", default=None, help="Repeatable target section filter (e.g. miketz, chanukah)")
    ap.add_argument("--maamar-ids", default=None, help="Comma-separated maamar_id list to scope scan/apply")
    ap.add_argument("--all-shards", action="store_true", help="Override run-dir auto-scoping and scan/apply across all shards in data/")
    ap.add_argument("--recheck-curated", action="store_true", help="Re-emit candidates even if already verified in local_db/typo_overrides.json")
    ap.add_argument("--run-dir", type=Path, help="Run directory (required for --fetch-sefaria-live, --scan, --prepare-blind, --apply)")
    args = ap.parse_args()

    if args.download_model:
        return download_berel_model()

    if args.fetch_sefaria_live or args.scan or args.prepare_blind or args.apply:
        if args.run_dir is None:
            ap.error("--run-dir is required for --fetch-sefaria-live, --scan, --prepare-blind, and --apply")

    mids_list = [x.strip() for x in args.maamar_ids.split(",") if x.strip()] if args.maamar_ids else None
    secs_list = list(args.section) if args.section else None

    if args.fetch_sefaria_live:
        return cmd_fetch_sefaria_live(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
    if args.scan:
        scan_corpus_candidates(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
            skip_curated=not args.recheck_curated,
        )
        return 0
    if args.prepare_blind:
        prepare_blind_batches(
            args.run_dir,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
        return 0
    if args.apply:
        apply_verified_typos_and_nikud(
            args.run_dir,
            vocalize_suggestions=args.vocalize_suggestions,
            sections=secs_list,
            maamar_ids=mids_list,
            all_shards=args.all_shards,
        )
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
