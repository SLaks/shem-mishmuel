"""Self-Tuning Citation Action Executor (`scripts/smlib/citation_actions.py`).

Pure Python stdlib module mapping `citation_scorer` `action_flags` across three
execution tiers:
  - **Tier D (deterministic)**: invariant-checked span closure (`snap_or_trim`,
    `bridge_canonical_hole`, `clip_chain_child`, `drop_self_citation`), applied
    only when neither `composite_score` nor `lexical_fidelity` drops.
  - **Tier R (retrieval)**: named-work scoped re-retrieval for
    `EXPLICIT_WORK_MISMATCH`, `UNATTRIBUTED_LATE_CONCURRENCY`, and
    `POST_1926_ANACHRONISM`, feeding `learned_witness_upgrades` and
    `rejected_citation_pairs` in `AdaptiveLearningStore`.
  - **Tier B (blind)**: stateless `blind-mashgiach` packet builder with shuffled
    candidates + canary decoys (never exposing current pick or flag).

Every executed mutation is journaled with before/after snapshots to
`citation_actions.jsonl` for deterministic rollback, and handler precision is
tracked in `AdaptiveLearningStore` so low-precision handlers auto-degrade to Tier B.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import sys
from typing import Any

_SCRIPTS_ROOT = str(Path(__file__).resolve().parents[1])
if _SCRIPTS_ROOT not in sys.path:
    sys.path.insert(0, _SCRIPTS_ROOT)

from .adaptive_learning import (  # noqa: E402
    AdaptiveLearningStore,
    make_core_pair_key,
    make_witness_upgrade_key,
)
import hebrew_ref_resolver as hrr  # noqa: E402  # type: ignore[import-not-found]
from .chronology import classify_witness_chronology  # noqa: E402
from .citation_matcher import close_citation_spans  # noqa: E402
from .citation_scorer import SEVERE_ACTION_FLAGS, CitationCorpusContext, score_citation  # noqa: E402
from .hebrew_norm import (  # noqa: E402
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    norm_search_text,
    skeleton_vav_yod,
)
from .io import file_lock  # noqa: E402
from .obligation_ledger import load_authority_index, match_authority_with_folding  # noqa: E402

__all__ = [
    "DEFAULT_JOURNAL_PATH",
    "ActionHandlerSpec",
    "ACTION_REGISTRY",
    "execute_citation_action",
    "build_blind_action_packet",
    "rollback_citation_action",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_JOURNAL_PATH = ROOT / "local_db" / "logs" / "citation_actions.jsonl"


@dataclass(frozen=True)
class ActionHandlerSpec:
    """Metadata describing one flag -> action handler mapping."""

    flag: str
    handler_name: str
    tier: str  # "D" | "R" | "B"
    description: str


ACTION_REGISTRY: dict[str, ActionHandlerSpec] = {
    "TRUNCATED_QUOTE_EDGE": ActionHandlerSpec(
        flag="TRUNCATED_QUOTE_EDGE",
        handler_name="span_closure_trim_bridge",
        tier="D",
        description="Bridge canonical-aligned anchor holes, trim introducers/tails, and clip chain children.",
    ),
    "DANGLING_PREFIX_TAIL": ActionHandlerSpec(
        flag="DANGLING_PREFIX_TAIL",
        handler_name="span_closure_trim_bridge",
        tier="D",
        description="Trim dangling trailing conjunctions/prepositions outside canonical alignment.",
    ),
    "SELF_CITATION_LEAK": ActionHandlerSpec(
        flag="SELF_CITATION_LEAK",
        handler_name="drop_self_citation",
        tier="D",
        description="Remove invalid Shem MiShmuel self-citation entry from citations[].",
    ),
    "EXPLICIT_WORK_MISMATCH": ActionHandlerSpec(
        flag="EXPLICIT_WORK_MISMATCH",
        handler_name="named_work_reretrieve",
        tier="R",
        description="Re-retrieve inside explicitly named classical work prefix and demote wrong witness.",
    ),
    "UNATTRIBUTED_LATE_CONCURRENCY": ActionHandlerSpec(
        flag="UNATTRIBUTED_LATE_CONCURRENCY",
        handler_name="named_work_reretrieve",
        tier="R",
        description="Replace unattributed late witness with earlier classical source in named work.",
    ),
    "POST_1926_ANACHRONISM": ActionHandlerSpec(
        flag="POST_1926_ANACHRONISM",
        handler_name="named_work_reretrieve",
        tier="R",
        description="Replace post-1926 anachronistic citation via earlier classical re-retrieval or Tier B.",
    ),
    "LEXICAL_COLLAPSE": ActionHandlerSpec(
        flag="LEXICAL_COLLAPSE",
        handler_name="blind_reverify",
        tier="B",
        description="Escalate low-lexical citation to stateless blind-mashgiach verification.",
    ),
}


def _cit_hash(cit: dict[str, Any]) -> str:
    payload = json.dumps(cit, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _append_journal(journal_path: Path, entry: dict[str, Any]) -> None:
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(journal_path):
        with journal_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _extract_named_work_prefixes(
    raw: str,
    cs: int,
    ce: int,
    alias_lookup: dict[str, dict[str, Any]],
) -> list[str]:
    win = raw[max(0, cs - 60) : min(len(raw), ce + 30)]
    toks = [t.strip(".,;:?!()[]\"'׳״") for t in win.split() if t.strip(".,;:?!()[]\"'׳״")]
    prefixes: list[str] = []
    for i in range(len(toks)):
        for sl in (3, 2, 1):
            if i + sl <= len(toks):
                hit = match_authority_with_folding(" ".join(toks[i : i + sl]), alias_lookup)
                if hit is not None:
                    for p in hit[0].get("sefaria_book_prefixes") or []:
                        if p and p not in prefixes:
                            prefixes.append(str(p))
    return prefixes


def build_blind_action_packet(
    doc: dict[str, Any],
    cit: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    canary_decoys: list[dict[str, Any]] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Build a stateless `blind-mashgiach` packet hiding the current citation pick and action flag."""
    si = int(cit.get("seg_index") or 0)
    seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), {})
    anc = cit.get("source_anchor") or {}
    clean_cands = [
        {
            "candidate_id": f"cand-{i + 1}",
            "sefaria_ref": str(c.get("sefaria_ref") or ""),
            "canonical_excerpt_he": str(c.get("canonical_excerpt_he") or "")[:560],
            "is_canary": False,
        }
        for i, c in enumerate(candidates)
        if c.get("sefaria_ref")
    ]
    for j, dec in enumerate(canary_decoys or []):
        clean_cands.append(
            {
                "candidate_id": f"canary-{j + 1}",
                "sefaria_ref": str(dec.get("sefaria_ref") or ""),
                "canonical_excerpt_he": str(dec.get("canonical_excerpt_he") or "")[:560],
                "is_canary": True,
            }
        )
    rng = random.Random(seed)
    rng.shuffle(clean_cands)
    return {
        "maamar_id": str(doc.get("maamar_id") or ""),
        "seg_index": si,
        "citation_id": str(cit.get("citation_id") or ""),
        "anchor_text": str(anc.get("exact_text") or ""),
        "segment_context_he": str(seg.get("source_raw") or "")[
            max(0, int(anc.get("char_start") or 0) - 80) : int(anc.get("char_end") or 0) + 80
        ],
        "candidates": clean_cands,
    }


def _find_earlier_work_candidates(
    anchor_text: str,
    prefixes: list[str],
    sqlite_cur: sqlite3.Cursor,
    current_tier: int,
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    q_skels = {
        fold_final_letters(skeleton_vav_yod(w))
        for w in norm_search_text(expand_search_abbreviations(anchor_text, include_aramaic=True)).split()
        if len(w) >= 2 and w not in STOPWORDS_HE
    }
    if not q_skels:
        return []

    hits: list[dict[str, Any]] = []
    for pref in prefixes:
        like_pat = pref if "%" in pref else f"{pref}%"
        try:
            rows = sqlite_cur.execute(
                """
                SELECT s.sefaria_ref, s.sefaria_url, s.category, s.he_text,
                       COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=s.sefaria_ref))
                FROM segments s
                WHERE s.sefaria_ref LIKE ? AND s.word_count <= 2500
                LIMIT 250
                """,
                (like_pat,),
            ).fetchall()
        except sqlite3.Error:
            rows = []
        for sref, surl, cat_raw, he_txt, he_ref in rows:
            if not he_txt:
                continue
            cand_tier = classify_witness_chronology(str(sref), str(cat_raw or ""))[0]
            if cand_tier >= current_tier:
                continue
            t_skels = {
                fold_final_letters(skeleton_vav_yod(w))
                for w in norm_search_text(expand_search_abbreviations(he_txt, include_aramaic=True)).split()
                if len(w) >= 2
            }
            ov = len(q_skels & t_skels) / max(1, len(q_skels))
            if ov >= 0.40:
                hits.append(
                    {
                        "sefaria_ref": str(sref),
                        "sefaria_url": str(surl or ""),
                        "category": str(cat_raw or ""),
                        "he_ref": str(he_ref or ""),
                        "canonical_excerpt_he": str(he_txt)[:560],
                        "stem_overlap": round(ov, 4),
                        "chronology_tier": cand_tier,
                    }
                )
    hits.sort(key=lambda h: (-h["stem_overlap"], h["chronology_tier"], h["sefaria_ref"]))
    return hits[:limit]


def execute_citation_action(
    doc: dict[str, Any],
    cit: dict[str, Any],
    *,
    flag: str,
    ctx: CitationCorpusContext | None = None,
    sqlite_cur: sqlite3.Cursor | None = None,
    store: AdaptiveLearningStore | None = None,
    journal_path: Path | None = None,
    registry_path: Path | None = None,
    run_id: str = "action_exec",
) -> dict[str, Any]:
    """Execute one flag-driven repair on `cit`, honoring invariants, precision auto-degradation, and rollback journaling."""
    spec = ACTION_REGISTRY.get(flag)
    if spec is None:
        return {"status": "no_handler", "flag": flag, "citation_id": cit.get("citation_id")}

    # Self-tuning auto-degradation: if handler precision dropped below prior, escalate directly to Tier B
    effective_tier = spec.tier
    if store is not None and spec.tier in ("D", "R") and store.should_degrade_handler(spec.handler_name):
        effective_tier = "B"

    mid = str(doc.get("maamar_id") or "")
    cid = str(cit.get("citation_id") or "")
    si = int(cit.get("seg_index") or 0)
    seg = next((s for s in (doc.get("segments") or []) if int(s.get("seg_index") or 0) == si), None)
    raw = str((seg or {}).get("source_raw") or "")
    subs = list(((seg or {}).get("editorial") or {}).get("sub_segments") or [])

    if effective_tier == "B":
        cands: list[dict[str, Any]] = []
        if sqlite_cur is not None and raw:
            alias_lookup, _ = load_authority_index(registry_path)
            anc = cit.get("source_anchor") or {}
            prefs = _extract_named_work_prefixes(
                raw, int(anc.get("char_start") or 0), int(anc.get("char_end") or 0), alias_lookup
            )
            if prefs:
                cur_tier = classify_witness_chronology(
                    str(cit.get("sefaria_ref") or ""), str(cit.get("category") or "")
                )[0]
                cands = _find_earlier_work_candidates(
                    str(anc.get("exact_text") or ""), prefs, sqlite_cur, max(cur_tier, 99)
                )
        pkt = build_blind_action_packet(doc, cit, cands)
        return {"status": "escalated_tier_b", "flag": flag, "citation_id": cid, "blind_packet": pkt}

    before_snap = copy.deepcopy(cit)
    before_hash = _cit_hash(before_snap)
    old_scores = ((cit.get("verification") or {}).get("accuracy_scores") or {}).get("dimensions") or {}
    old_comp = float(((cit.get("verification") or {}).get("accuracy_scores") or {}).get("composite_score") or 0.0)
    old_lex = float(old_scores.get("lexical_fidelity") or 0.0)

    action_id = f"act-{mid}-{cid}-{before_hash[:8]}"
    applied_outcome = "noop"
    extra_meta: dict[str, Any] = {}

    if spec.handler_name == "drop_self_citation":
        if str(cit.get("sefaria_ref") or "").startswith("Shem MiShmuel"):
            doc["citations"] = [c for c in (doc.get("citations") or []) if c is not cit]
            applied_outcome = "applied_dropped"

    elif spec.handler_name == "span_closure_trim_bridge":
        if raw and close_citation_spans(raw, [cit], seg_index=si, seg_subs=subs):
            # Postcondition gate: check that neither composite_score nor lexical_fidelity drops
            if ctx is not None:
                res = score_citation(cit, raw, doc, ctx, sqlite_conn=(sqlite_cur.connection if sqlite_cur else None))
                new_comp = float(res["composite_score"])
                new_lex = float(res["dimensions"]["lexical_fidelity"])
                if (old_comp > 0.0 and new_comp + 1e-6 < old_comp) or (old_lex > 0.0 and new_lex + 1e-6 < old_lex):
                    # Restore pre-action snapshot & escalate to Tier B
                    cit.clear()
                    cit.update(before_snap)
                    if store is not None:
                        store.record_handler_outcome(
                            spec.handler_name, accepted=False, source_id=mid, run_id=run_id, example=cid
                        )
                    return {
                        "status": "postcondition_failed_escalate_b",
                        "flag": flag,
                        "citation_id": cid,
                        "blind_packet": build_blind_action_packet(doc, cit, []),
                    }
                cit.setdefault("verification", {})["accuracy_scores"] = res
            applied_outcome = "applied_span_closure"
            if store is not None:
                store.record_handler_outcome(
                    spec.handler_name, accepted=True, source_id=mid, run_id=run_id, example=cid
                )

    elif spec.handler_name == "named_work_reretrieve":
        if sqlite_cur is None or not raw:
            return {
                "status": "escalated_tier_b",
                "flag": flag,
                "citation_id": cid,
                "blind_packet": build_blind_action_packet(doc, cit, []),
            }
        alias_lookup, _ = load_authority_index(registry_path)
        anc = cit.get("source_anchor") or {}
        prefs = _extract_named_work_prefixes(
            raw, int(anc.get("char_start") or 0), int(anc.get("char_end") or 0), alias_lookup
        )
        old_ref = str(cit.get("sefaria_ref") or "")
        cur_tier = classify_witness_chronology(old_ref, str(cit.get("category") or ""))[0]
        cands = (
            _find_earlier_work_candidates(str(anc.get("exact_text") or ""), prefs, sqlite_cur, cur_tier)
            if prefs
            else []
        )
        if not cands or cands[0]["stem_overlap"] < 0.65:
            return {
                "status": "escalated_tier_b",
                "flag": flag,
                "citation_id": cid,
                "blind_packet": build_blind_action_packet(doc, cit, cands),
            }
        best = cands[0]
        new_ref = best["sefaria_ref"]
        cit["sefaria_ref"] = new_ref
        if best["sefaria_url"]:
            cit["sefaria_url"] = best["sefaria_url"]
        new_cat = hrr.citation_category_for_ref(new_ref, str(best.get("category") or cit.get("category") or ""))
        if new_cat:
            cit["category"] = new_cat
        new_disp = hrr.resolve_hebrew_ref(new_ref, str(best.get("he_ref") or ""), allow_book_fallback=True)
        if new_disp:
            cit["display_ref_he"] = new_disp
        elif best.get("he_ref"):
            cit["display_ref_he"] = str(best["he_ref"])
        cit["canonical_excerpt_he"] = best["canonical_excerpt_he"]
        cit.pop("quote_spans", None)

        ver = cit.setdefault("verification", {})
        if ctx is not None:
            ver["accuracy_scores"] = score_citation(cit, raw, doc, ctx, sqlite_conn=sqlite_cur.connection)
        else:
            acc = ver.get("accuracy_scores") or {}
            old_flags = [str(f) for f in (acc.get("action_flags") or []) if str(f) != flag]
            if isinstance(acc, dict) and "action_flags" in acc:
                acc["action_flags"] = old_flags
            remaining_severe = set(old_flags) & SEVERE_ACTION_FLAGS
            if ver.get("status") == "verified_exact" and (remaining_severe or not acc):
                ver["status"] = "needs_blind_review"

        extra_meta = {"old_ref": old_ref, "new_ref": new_ref, "new_category": cit.get("category", "")}
        applied_outcome = "applied_witness_upgrade"

        if store is not None:
            anc_txt = str(anc.get("exact_text") or "")
            store.record_observation(
                "core_citation",
                "learned_witness_upgrades",
                make_witness_upgrade_key(old_ref, new_ref),
                outcome="accept",
                source_id=mid,
                run_id=run_id,
                example=anc_txt[:120],
                payload={"old_ref": old_ref, "new_ref": new_ref, "anchor_text": anc_txt[:120]},
            )
            store.record_observation(
                "core_citation",
                "rejected_citation_pairs",
                make_core_pair_key(anc_txt, old_ref),
                outcome="reject",
                source_id=mid,
                run_id=run_id,
                example=flag,
            )
            store.record_handler_outcome(spec.handler_name, accepted=True, source_id=mid, run_id=run_id, example=cid)

    if applied_outcome != "noop" and journal_path is not None:
        _append_journal(
            journal_path,
            {
                "action_id": action_id,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "maamar_id": mid,
                "citation_id": cid,
                "flag": flag,
                "handler": spec.handler_name,
                "outcome": applied_outcome,
                "before_hash": before_hash,
                "after_hash": _cit_hash(cit),
                "before_snapshot": before_snap,
                "meta": extra_meta,
            },
        )

    return {
        "status": applied_outcome,
        "action_id": action_id,
        "flag": flag,
        "citation_id": cid,
        **extra_meta,
    }


def rollback_citation_action(journal_path: Path, action_id: str, doc: dict[str, Any]) -> bool:
    """Restore a citation in `doc` back to its journaled `before_snapshot` for `action_id`."""
    if not journal_path.exists():
        return False
    target_entry: dict[str, Any] | None = None
    for line in journal_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("action_id") == action_id:
            target_entry = obj
    if target_entry is None:
        return False

    snap = target_entry.get("before_snapshot")
    cid = target_entry.get("citation_id")
    if not isinstance(snap, dict) or not cid:
        return False

    cits = list(doc.get("citations") or [])
    for idx, c in enumerate(cits):
        if c.get("citation_id") == cid:
            cits[idx] = copy.deepcopy(snap)
            doc["citations"] = cits
            return True
    # Re-insert if it had been dropped (e.g. drop_self_citation rollback)
    cits.append(copy.deepcopy(snap))
    doc["citations"] = cits
    return True
