"""Unified Adaptive Pattern Registry (`smlib.adaptive_patterns`).

Single source of truth combining declarative seed word lists/patterns from
`scripts/smlib/adaptive_patterns_seed.json` with live runtime overlays from
`AdaptiveLearningStore` (`pattern_registry` pipeline):

    effective_set(pattern_id) = (seed | promoted_or_pinned_additions) - promoted_or_pinned_suppressions

Also provides safe, longest-first compiled alternation regexes (`compile_adaptive_regex`)
and structured feedback recording (`record_pattern_feedback`) with `run_id` idempotency,
quote-normalized keys (`norm_quotes`), counter-evidence mirroring, and per-pattern
anti-poisoning promotion thresholds from `AdaptivePatternSeedEntry`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from .adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    AdaptiveLearningStore,
    get_cached_learning_store,
)
from .hebrew_norm import norm_quotes
from .hebrew_text import strip_diacritics
from .io import fast_loads
from .paths import ADAPTIVE_PATTERNS_SEED_PATH
from .schemas import (
    AdaptivePatternAuditRow,
    AdaptivePatternSeedEntry,
    AdaptivePatternSeedRegistry,
)

PATTERN_PIPELINE_NAME = "pattern_registry"
ADDITIONS_LIST_NAME = "learned_pattern_additions"
SUPPRESSIONS_LIST_NAME = "suppressed_pattern_tokens"
_PROCLITIC_PREFIX_EXPR = r"(?:[ובהלמשכד]{1,2})?"


def _norm_pattern_token(token: str) -> str:
    """Normalize pointed Hebrew and gershayim/geresh quotes to canonical ASCII-quoted form."""
    return norm_quotes(strip_diacritics(str(token or ""))).strip()


@lru_cache(maxsize=4)
def _load_seed_registry_cached(seed_path_str: str, mtime_ns: int, size_bytes: int) -> AdaptivePatternSeedRegistry:
    del mtime_ns, size_bytes
    raw = fast_loads(Path(seed_path_str).read_bytes())
    return AdaptivePatternSeedRegistry.model_validate(raw)


def load_pattern_seed_registry(*, seed_path: Path | None = None) -> AdaptivePatternSeedRegistry:
    """Load and Pydantic-validate the declarative adaptive pattern seed registry (mtime-cached)."""
    target = ADAPTIVE_PATTERNS_SEED_PATH if seed_path is None else Path(seed_path)
    st = target.stat()
    return _load_seed_registry_cached(str(target.resolve()), st.st_mtime_ns, st.st_size)


def make_pattern_overlay_key(pattern_id: str, token: str) -> str:
    """Canonical overlay key `<pattern_id>::<normalized_token>` stored in `pattern_registry`."""
    norm_tok = _norm_pattern_token(token)
    return f"{pattern_id.strip()}::{norm_tok}"


def _entry_active_for_spec(
    entry: dict[str, Any],
    spec: AdaptivePatternSeedEntry,
    *,
    mode: str,
) -> bool:
    """Evaluate entry promotion against `spec`'s per-pattern thresholds (`pinned`/`revoked` honored)."""
    st = str(entry.get("status") or "observing")
    if st == "pinned":
        return True
    if st == "revoked":
        return False
    acc = int(entry.get("accepts", 0) or 0)
    rej = int(entry.get("rejects", 0) or 0)
    tot = acc + rej
    if tot <= 0:
        return False
    srcs = entry.get("distinct_sources") or []
    src_cnt = len(srcs) if isinstance(srcs, list) else int(srcs or 0)
    target_cnt = acc if mode == "accept" else rej
    eff_min_rate = max(0.0, spec.min_rate - 0.04) if (st == "promoted" and spec.min_rate < 1.0) else spec.min_rate
    return target_cnt >= spec.min_count and src_cnt >= spec.min_distinct_sources and (target_cnt / tot) >= eff_min_rate


def _extract_overlay_tokens(
    store: AdaptiveLearningStore,
    list_name: str,
    pattern_id: str,
    spec: AdaptivePatternSeedEntry,
) -> set[str]:
    from .gold_overrides import overlay_gold_active_set

    prefix = f"{pattern_id}::"
    mode = "accept" if list_name == ADDITIONS_LIST_NAME else "reject"
    bucket = (store.doc.get("pipelines") or {}).get(PATTERN_PIPELINE_NAME, {}).get(list_name, {})
    emp_keys: set[str] = set()
    if isinstance(bucket, dict):
        for key, ent in bucket.items():
            if not isinstance(key, str) or not key.startswith(prefix) or not isinstance(ent, dict):
                continue
            if _entry_active_for_spec(ent, spec, mode=mode):
                emp_keys.add(key)
    effective_keys = overlay_gold_active_set(
        PATTERN_PIPELINE_NAME,
        list_name,
        emp_keys,
        gold_doc=store.resolve_gold_doc(),
    )
    out: set[str] = set()
    for eff_key in effective_keys:
        if eff_key.startswith(prefix):
            tok = _norm_pattern_token(eff_key[len(prefix) :])
            if tok:
                out.add(tok)
    return out


def get_pattern_spec(pattern_id: str, *, seed_path: Path | None = None) -> AdaptivePatternSeedEntry:
    """Return the validated seed spec for `pattern_id`, raising `KeyError` if undeclared."""
    reg = load_pattern_seed_registry(seed_path=seed_path)
    return reg.patterns[pattern_id]


def get_effective_pattern_tokens(
    pattern_id: str,
    store: AdaptiveLearningStore,
    *,
    seed_path: Path | None = None,
) -> frozenset[str]:
    """Return `frozenset((seed | learned_additions) - learned_suppressions)` for `pattern_id`."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    seeds = {_norm_pattern_token(t) for t in spec.seeds if _norm_pattern_token(t)}
    added = _extract_overlay_tokens(store, ADDITIONS_LIST_NAME, pattern_id, spec)
    suppressed = _extract_overlay_tokens(store, SUPPRESSIONS_LIST_NAME, pattern_id, spec)
    return frozenset((seeds | added) - suppressed)


def get_effective_pattern_tuple(
    pattern_id: str,
    store: AdaptiveLearningStore,
    *,
    seed_path: Path | None = None,
) -> tuple[str, ...]:
    """Return deterministic tuple preserving seed order first, then sorted learned additions."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    added = _extract_overlay_tokens(store, ADDITIONS_LIST_NAME, pattern_id, spec)
    suppressed = _extract_overlay_tokens(store, SUPPRESSIONS_LIST_NAME, pattern_id, spec)
    ordered: list[str] = []
    seed_norm_set: set[str] = set()
    for raw_seed in spec.seeds:
        nt = _norm_pattern_token(raw_seed)
        if nt and nt not in suppressed and nt not in seed_norm_set:
            ordered.append(nt)
            seed_norm_set.add(nt)
    ordered.extend(sorted(tok for tok in added if tok not in seed_norm_set and tok not in suppressed))
    return tuple(ordered)


def get_seed_pattern_set(pattern_id: str, *, seed_path: Path | None = None) -> frozenset[str]:
    """Return quote-normalized seed-only `frozenset` for `pattern_id`."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    return frozenset(_norm_pattern_token(t) for t in spec.seeds if _norm_pattern_token(t))


def get_seed_pattern_tuple(pattern_id: str, *, seed_path: Path | None = None) -> tuple[str, ...]:
    """Return quote-normalized seed-only ordered tuple for `pattern_id`."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    out: list[str] = []
    seen: set[str] = set()
    for t in spec.seeds:
        nt = _norm_pattern_token(t)
        if nt and nt not in seen:
            out.append(nt)
            seen.add(nt)
    return tuple(out)


_SNAPSHOT_SET_CACHE: dict[tuple[Any, ...], dict[str, frozenset[str]]] = {}
_SNAPSHOT_TUPLE_CACHE: dict[tuple[Any, ...], dict[str, tuple[str, ...]]] = {}


def _aux_file_sig(p: Path) -> tuple[int, int]:
    try:
        st = p.stat()
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return (0, 0)


def _store_snapshot_key(
    store: AdaptiveLearningStore,
    target_path: Path,
    seed_path: Path | None,
) -> tuple[Any, ...]:
    import os

    eff_seed = ADAPTIVE_PATTERNS_SEED_PATH if seed_path is None else Path(seed_path)
    tp_key = os.path.normpath(str(target_path)) if target_path.is_absolute() else str(target_path.resolve())
    sp_key = os.path.normpath(str(eff_seed)) if eff_seed.is_absolute() else str(eff_seed.resolve())
    bucket = (store.doc.get("pipelines") or {}).get(PATTERN_PIPELINE_NAME, {})
    add_map = bucket.get(ADDITIONS_LIST_NAME) if isinstance(bucket, dict) else None
    sup_map = bucket.get(SUPPRESSIONS_LIST_NAME) if isinstance(bucket, dict) else None
    add_len = len(add_map) if isinstance(add_map, dict) else 0
    sup_len = len(sup_map) if isinstance(sup_map, dict) else 0
    gold_p = target_path.parent.parent / "data" / "gold_overrides.json"
    quar_p = target_path.parent / "learning_quarantine.json"
    return (
        tp_key,
        id(store),
        int(getattr(store, "_mutation_seq", 0)),
        str(store.doc.get("updated_at") or ""),
        add_len,
        sup_len,
        sp_key,
        _aux_file_sig(eff_seed),
        _aux_file_sig(gold_p),
        _aux_file_sig(quar_p),
    )


def load_effective_pattern_set_from_disk(
    pattern_id: str,
    *,
    learning_path: Path | None = None,
    seed_path: Path | None = None,
) -> frozenset[str]:
    """Load effective pattern set in O(1) on cache hit, invalidating on store/seed/gold/quarantine updates."""
    target = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if not target.is_file():
        return get_seed_pattern_set(pattern_id, seed_path=seed_path)
    store = get_cached_learning_store(target)
    sk = _store_snapshot_key(store, target, seed_path)
    per_pat = _SNAPSHOT_SET_CACHE.get(sk)
    if per_pat is None:
        if len(_SNAPSHOT_SET_CACHE) > 32:
            _SNAPSHOT_SET_CACHE.clear()
        per_pat = {}
        _SNAPSHOT_SET_CACHE[sk] = per_pat
    hit = per_pat.get(pattern_id)
    if hit is not None:
        return hit
    res = get_effective_pattern_tokens(pattern_id, store, seed_path=seed_path)
    per_pat[pattern_id] = res
    return res


def load_effective_pattern_tuple_from_disk(
    pattern_id: str,
    *,
    learning_path: Path | None = None,
    seed_path: Path | None = None,
) -> tuple[str, ...]:
    """Load effective ordered pattern tuple in O(1) on cache hit, invalidating on store/seed/gold/quarantine updates."""
    target = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if not target.is_file():
        return get_seed_pattern_tuple(pattern_id, seed_path=seed_path)
    store = get_cached_learning_store(target)
    sk = _store_snapshot_key(store, target, seed_path)
    per_pat = _SNAPSHOT_TUPLE_CACHE.get(sk)
    if per_pat is None:
        if len(_SNAPSHOT_TUPLE_CACHE) > 32:
            _SNAPSHOT_TUPLE_CACHE.clear()
        per_pat = {}
        _SNAPSHOT_TUPLE_CACHE[sk] = per_pat
    hit = per_pat.get(pattern_id)
    if hit is not None:
        return hit
    res = get_effective_pattern_tuple(pattern_id, store, seed_path=seed_path)
    per_pat[pattern_id] = res
    return res


_QUOTE_CLASS = r'["״' "\u05f4]"
_APOS_CLASS = r"['׳\u05F3]"


def _flex_quote_escape(token: str) -> str:
    """Escape a Hebrew token/phrase for regex compilation with flexible ASCII/Hebrew quote & whitespace matching."""
    parts: list[str] = []
    i = 0
    n = len(token)
    while i < n:
        ch = token[i]
        if ch.isspace():
            while i < n and token[i].isspace():
                i += 1
            parts.append(r"\s+")
            continue
        if ch in ('"', "״"):
            parts.append(_QUOTE_CLASS)
        elif ch in ("'", "׳"):
            parts.append(_APOS_CLASS)
        else:
            parts.append(re.escape(ch))
        i += 1
    return "".join(parts)


@lru_cache(maxsize=256)
def _compile_cached_regex(
    tokens_key: tuple[str, ...],
    eff_prefix: str,
    suffix_expr: str,
    flags: int,
    quote_flexible: bool,
) -> re.Pattern[str]:
    if not tokens_key:
        return re.compile(r"(?!x)x", flags)
    esc = _flex_quote_escape if quote_flexible else re.escape
    alt = "|".join(esc(t) for t in tokens_key)
    return re.compile(f"{eff_prefix}(?:{alt}){suffix_expr}", flags)


def compile_adaptive_regex(
    pattern_id: str,
    store: AdaptiveLearningStore,
    *,
    prefix_expr: str | None = None,
    suffix_expr: str = "",
    flags: int = 0,
    quote_flexible: bool = True,
    seed_path: Path | None = None,
) -> re.Pattern[str]:
    """Compile a longest-first escaped alternation regex from the effective adaptive token set."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    tokens = tuple(
        sorted(get_effective_pattern_tokens(pattern_id, store, seed_path=seed_path), key=lambda t: (-len(t), t))
    )
    eff_prefix = (_PROCLITIC_PREFIX_EXPR if spec.proclitic_aware else "") if prefix_expr is None else prefix_expr
    return _compile_cached_regex(tokens, eff_prefix, suffix_expr, flags, quote_flexible)


def load_compiled_adaptive_regex_from_disk(
    pattern_id: str,
    *,
    prefix_expr: str | None = None,
    suffix_expr: str = "",
    flags: int = 0,
    quote_flexible: bool = True,
    learning_path: Path | None = None,
    seed_path: Path | None = None,
) -> re.Pattern[str]:
    """Compile an `mtime_ns`-invalidated adaptive regex using the O(1) snapshot effective-set cache."""
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    eff_set = load_effective_pattern_set_from_disk(pattern_id, learning_path=learning_path, seed_path=seed_path)
    tokens = tuple(sorted(eff_set, key=lambda t: (-len(t), t)))
    eff_prefix = (_PROCLITIC_PREFIX_EXPR if spec.proclitic_aware else "") if prefix_expr is None else prefix_expr
    return _compile_cached_regex(tokens, eff_prefix, suffix_expr, flags, quote_flexible)


def compile_explicit_source_cue_regex(
    *,
    with_capture_clause: bool = False,
    learning_path: Path | None = None,
) -> re.Pattern[str]:
    """SSOT explicit classical citation cue regex shared across assemble_and_merge and verify_stage_outputs."""
    lead = r"(?:^|(?<=[\s(\[\"']))" + _PROCLITIC_PREFIX_EXPR
    tail = r"\s+([^.,:;]{12,75})" if with_capture_clause else r"(?=$|[\s.,;:?!()\[\]\"'״׳])"
    return load_compiled_adaptive_regex_from_disk(
        "explicit_source_cue_markers_he",
        prefix_expr=lead,
        suffix_expr=tail,
        learning_path=learning_path,
    )


def record_pattern_feedback(
    store: AdaptiveLearningStore,
    *,
    pattern_id: str,
    tokens: Iterable[str],
    action: str,
    source_id: str,
    run_id: str,
    example: str = "",
    seed_path: Path | None = None,
) -> dict[str, int]:
    """Record adaptive add/suppress feedback for `pattern_id` with anti-poisoning validation.

    `action`: `"add"` (promote token into effective set) or `"suppress"` (remove noisy token).
    Idempotent across repeated calls with the same non-empty `run_id`.
    """
    if action not in ("add", "suppress"):
        raise ValueError(f"Unsupported pattern feedback action {action!r}; expected 'add' or 'suppress'")
    spec = get_pattern_spec(pattern_id, seed_path=seed_path)
    scoped_run_key = (
        f"{pattern_id}::{source_id}::{run_id}"
        if (run_id and source_id)
        else (f"{pattern_id}::{run_id}" if run_id else "")
    )
    if run_id and (
        store.has_applied_run(PATTERN_PIPELINE_NAME, scoped_run_key)
        or store.has_applied_run(PATTERN_PIPELINE_NAME, run_id)
    ):
        return {"recorded": 0, "promoted": 0, "skipped_already_applied": 1}

    list_name = ADDITIONS_LIST_NAME if action == "add" else SUPPRESSIONS_LIST_NAME
    opp_list = SUPPRESSIONS_LIST_NAME if action == "add" else ADDITIONS_LIST_NAME
    outcome = "accept" if action == "add" else "reject"
    mode = "accept" if action == "add" else "reject"
    opp_mode = "reject" if action == "add" else "accept"

    pnode = store.doc["pipelines"][PATTERN_PIPELINE_NAME]
    bucket = pnode[list_name]
    opp_bucket = pnode[opp_list]

    recorded = 0
    promoted = 0
    for raw_tok in tokens:
        tok = _norm_pattern_token(str(raw_tok or ""))
        if not tok or len(tok) < 2 or "::" in tok or "<" in tok or ">" in tok or not re.search(r"[\u05D0-\u05EA]", tok):
            continue
        key = make_pattern_overlay_key(pattern_id, tok)
        was_active = isinstance(bucket.get(key), dict) and _entry_active_for_spec(bucket[key], spec, mode=mode)
        store.record_observation(
            PATTERN_PIPELINE_NAME,
            list_name,
            key,
            outcome=outcome,
            source_id=source_id,
            run_id=run_id,
            example=example or tok,
            payload={"pattern_id": pattern_id, "token": tok, "action": action},
        )
        ent = bucket.get(key)
        is_active = False
        if isinstance(ent, dict) and ent.get("status") not in ("pinned", "revoked"):
            is_active = _entry_active_for_spec(ent, spec, mode=mode)
            ent["status"] = "promoted" if is_active else "observing"
        elif isinstance(ent, dict):
            is_active = ent.get("status") == "pinned"

        # Mirror counter-evidence ONLY when key already exists in the opposite overlay bucket
        if isinstance(opp_bucket, dict) and key in opp_bucket:
            store.record_observation(
                PATTERN_PIPELINE_NAME,
                opp_list,
                key,
                outcome=outcome,
                source_id=source_id,
                run_id=run_id,
                example=example or tok,
                payload={"pattern_id": pattern_id, "token": tok, "action": f"counter_{action}"},
            )
            opp_ent = opp_bucket.get(key)
            if isinstance(opp_ent, dict) and opp_ent.get("status") not in ("pinned", "revoked"):
                opp_ent["status"] = "promoted" if _entry_active_for_spec(opp_ent, spec, mode=opp_mode) else "observing"

        recorded += 1
        if not was_active and is_active:
            promoted += 1

    if scoped_run_key and recorded > 0:
        store.mark_run_applied(PATTERN_PIPELINE_NAME, scoped_run_key)
    return {"recorded": recorded, "promoted": promoted, "skipped_already_applied": 0}


def audit_pattern_registry_stats(
    store: AdaptiveLearningStore,
    *,
    seed_path: Path | None = None,
) -> dict[str, AdaptivePatternAuditRow]:
    """Summarize seed counts and active learned additions/suppressions per registered pattern."""
    reg = load_pattern_seed_registry(seed_path=seed_path)
    out: dict[str, AdaptivePatternAuditRow] = {}
    for pid, spec in sorted(reg.patterns.items()):
        adds = _extract_overlay_tokens(store, ADDITIONS_LIST_NAME, pid, spec)
        sups = _extract_overlay_tokens(store, SUPPRESSIONS_LIST_NAME, pid, spec)
        seeds = {_norm_pattern_token(t) for t in spec.seeds if _norm_pattern_token(t)}
        eff = (seeds | adds) - sups
        out[pid] = AdaptivePatternAuditRow(
            kind=spec.kind,
            seed_count=len(seeds),
            learned_additions=len(adds),
            learned_suppressions=len(sups),
            effective_count=len(eff),
        )
    return out


__all__ = [
    "PATTERN_PIPELINE_NAME",
    "ADDITIONS_LIST_NAME",
    "SUPPRESSIONS_LIST_NAME",
    "load_pattern_seed_registry",
    "make_pattern_overlay_key",
    "get_pattern_spec",
    "get_effective_pattern_tokens",
    "get_effective_pattern_tuple",
    "get_seed_pattern_set",
    "get_seed_pattern_tuple",
    "load_effective_pattern_set_from_disk",
    "load_effective_pattern_tuple_from_disk",
    "compile_adaptive_regex",
    "load_compiled_adaptive_regex_from_disk",
    "record_pattern_feedback",
    "audit_pattern_registry_stats",
]
