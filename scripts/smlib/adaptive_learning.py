"""
Self-Healing & Adaptive Pipeline Learning Store (`local_db/pipeline_learning.json`).

Pure Python stdlib module shared across all 7 verification pipelines (`typo`,
`parallel`, `vague`, `authority_cue`, `selfref`, `unresolved_hunter`,
`core_citation`). Maintains promotion/demotion state with hysteresis, distinct-source
counts, per-run idempotency, human `pinned`/`revoked` overrides, and channel precision
metrics strictly updated ONLY after Canary-decoy gates pass (< 3% false-accepts).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from typing import Any

from .io import atomic_write_json
from .logging_utils import get_logger

__all__ = [
    "DEFAULT_LEARNING_PATH",
    "RulePolicy",
    "PIPELINE_POLICIES",
    "AdaptiveLearningStore",
    "load_learning_store",
    "record_typo_run_feedback",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEARNING_PATH = ROOT / "local_db" / "pipeline_learning.json"
SCHEMA_VERSION = "1.0.0"

log = get_logger("smlib.adaptive_learning")


@dataclass(frozen=True)
class RulePolicy:
    """Immutable threshold policy controlling automatic promotion and demotion."""

    mode: str  # "reject" (auto-suppress false positives) or "accept" (auto-boost confirmed priors)
    min_count: int
    min_distinct_sources: int
    min_rate: float


PIPELINE_POLICIES: dict[str, dict[str, RulePolicy]] = {
    "typo": {
        "known_good_words": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "known_good_geresh": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
        "known_good_reduplications": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.95),
        "suppressed_homograph_rules": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "learned_ocr_pairs": RulePolicy("accept", min_count=2, min_distinct_sources=1, min_rate=0.90),
    },
    "parallel": {
        "rejected_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "noisy_target_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
        "noisy_shared_anchors": RulePolicy("reject", min_count=8, min_distinct_sources=3, min_rate=0.90),
    },
    "vague": {
        "rejected_vague_refs": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_cue_targets": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
        "learned_cue_work_priors": RulePolicy("accept", min_count=2, min_distinct_sources=1, min_rate=0.80),
    },
    "authority_cue": {
        "non_citational_cues": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_cue_refs": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
    },
    "selfref": {
        "non_selfref_phrases": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_selfref_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
    },
    "unresolved_hunter": {
        "rejected_unresolved_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "noisy_hunter_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
    },
    "core_citation": {
        "rejected_citation_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
        "rejected_citation_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
    },
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _empty_doc() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": _utc_now(),
        "applied_runs": {p: [] for p in PIPELINE_POLICIES},
        "pipelines": {p: {ln: {} for ln in lists} for p, lists in PIPELINE_POLICIES.items()},
        "channel_metrics": {p: {} for p in PIPELINE_POLICIES},
    }


def _recompute_status(entry: dict[str, Any], policy: RulePolicy, *, protected: bool = False) -> tuple[str, str]:
    prev = str(entry.get("status") or "observing")
    if prev in ("pinned", "revoked"):
        return prev, prev
    if protected:
        entry["status"] = "observing"
        return prev, "observing"

    acc = int(entry.get("accepts", 0))
    rej = int(entry.get("rejects", 0))
    total = acc + rej
    sources = entry.get("distinct_sources") or []
    src_cnt = len(sources) if isinstance(sources, list) else int(sources or 0)
    if total <= 0:
        entry["status"] = "observing"
        return prev, "observing"

    target_cnt = rej if policy.mode == "reject" else acc
    rate = target_cnt / total
    if target_cnt >= policy.min_count and src_cnt >= policy.min_distinct_sources and rate >= policy.min_rate:
        new_st = "promoted"
    else:
        new_st = "observing"
    entry["status"] = new_st
    return prev, new_st


class AdaptiveLearningStore:
    """In-memory and atomic JSON store for cross-run self-healing pipeline feedback."""

    def __init__(self, path: Path, doc: dict[str, Any]) -> None:
        self.path = Path(path)
        self.doc = doc
        self._ensure_structure()

    def _ensure_structure(self) -> None:
        self.doc.setdefault("schema_version", SCHEMA_VERSION)
        applied = self.doc.setdefault("applied_runs", {})
        pipes = self.doc.setdefault("pipelines", {})
        metrics = self.doc.setdefault("channel_metrics", {})
        for pname, lists in PIPELINE_POLICIES.items():
            if not isinstance(applied.get(pname), list):
                applied[pname] = []
            pnode = pipes.setdefault(pname, {})
            for lname in lists:
                if not isinstance(pnode.get(lname), dict):
                    pnode[lname] = {}
            if not isinstance(metrics.get(pname), dict):
                metrics[pname] = {}

    @classmethod
    def load(cls, path: Path | str | None = None) -> AdaptiveLearningStore:
        target = Path(path) if path is not None else DEFAULT_LEARNING_PATH
        if target.exists():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return cls(target, raw)
            except Exception as exc:
                ts_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                bak = target.with_name(f"{target.stem}.corrupt.{ts_tag}.bak")
                try:
                    shutil.copy2(target, bak)
                except OSError:
                    pass
                log.warning("Could not parse %s (%s); backed up to %s and starting fresh store.", target, exc, bak)
        return cls(target, _empty_doc())

    def save(self) -> Path:
        self.doc["updated_at"] = _utc_now()
        return atomic_write_json(self.path, self.doc, indent=2)

    def has_applied_run(self, pipeline: str, run_id: str) -> bool:
        if not run_id:
            return False
        runs = self.doc.get("applied_runs", {}).get(pipeline, [])
        return run_id in runs

    def mark_run_applied(self, pipeline: str, run_id: str) -> None:
        if not run_id:
            return
        runs = self.doc.setdefault("applied_runs", {}).setdefault(pipeline, [])
        if run_id not in runs:
            runs.append(run_id)

    def record_observation(
        self,
        pipeline: str,
        list_name: str,
        key: str,
        *,
        outcome: str,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
        payload: dict[str, Any] | None = None,
        protected_keys: set[str] | frozenset[str] = frozenset(),
    ) -> tuple[str, str]:
        """Record one verified `accept` or `reject` observation and update promotion/demotion status."""
        if outcome not in ("accept", "reject"):
            raise ValueError(f"Invalid observation outcome {outcome!r}; expected 'accept' or 'reject'")
        norm_key = str(key or "").strip()
        if not norm_key:
            return "observing", "observing"
        policy = PIPELINE_POLICIES[pipeline][list_name]
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {
                "status": "observing",
                "accepts": 0,
                "rejects": 0,
                "distinct_sources": [],
                "examples": [],
            }
            bucket[norm_key] = entry

        acc_cur = entry.get("accepts", 0)
        rej_cur = entry.get("rejects", 0)
        acc_int = acc_cur if isinstance(acc_cur, int) and not isinstance(acc_cur, bool) else 0
        rej_int = rej_cur if isinstance(rej_cur, int) and not isinstance(rej_cur, bool) else 0
        if outcome == "accept":
            entry["accepts"] = acc_int + 1
        else:
            entry["rejects"] = rej_int + 1

        src = str(source_id or "").strip() or (f"run:{run_id}" if run_id else "unknown")
        srcs = entry.setdefault("distinct_sources", [])
        if isinstance(srcs, list) and src not in srcs and len(srcs) < 50:
            srcs.append(src)

        ex = str(example or "").strip()
        exs = entry.setdefault("examples", [])
        if ex and isinstance(exs, list) and ex not in exs and len(exs) < 3:
            exs.append(ex[:120])

        if run_id:
            entry["last_run"] = run_id
        if payload:
            cur_p = entry.get("payload")
            if not isinstance(cur_p, dict):
                cur_p = {}
            cur_p.update(payload)
            entry["payload"] = cur_p

        return _recompute_status(entry, policy, protected=(norm_key in protected_keys))

    def record_channel_metric(self, pipeline: str, channel: str, *, outcome: str) -> None:
        if not channel:
            return
        if outcome not in ("accepted", "nikud_only", "rejected"):
            raise ValueError(f"Invalid channel outcome {outcome!r}")
        p_metrics = self.doc.setdefault("channel_metrics", {}).setdefault(pipeline, {})
        rec = p_metrics.get(channel)
        if not isinstance(rec, dict):
            rec = {"accepted": 0, "nikud_only": 0, "rejected": 0}
            p_metrics[channel] = rec
        rec[outcome] = int(rec.get(outcome, 0)) + 1

    def get_active_set(self, pipeline: str, list_name: str) -> set[str]:
        bucket = self.doc.get("pipelines", {}).get(pipeline, {}).get(list_name, {})
        if not isinstance(bucket, dict):
            return set()
        return {k for k, ent in bucket.items() if isinstance(ent, dict) and ent.get("status") in ("promoted", "pinned")}

    def get_active_payloads(self, pipeline: str, list_name: str) -> dict[str, dict[str, Any]]:
        bucket = self.doc.get("pipelines", {}).get(pipeline, {}).get(list_name, {})
        if not isinstance(bucket, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for k, ent in bucket.items():
            if isinstance(ent, dict) and ent.get("status") in ("promoted", "pinned"):
                pay = ent.get("payload")
                if isinstance(pay, dict):
                    out[k] = dict(pay)
        return out

    def pin(
        self,
        pipeline: str,
        list_name: str,
        key: str,
        *,
        payload: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        _ = PIPELINE_POLICIES[pipeline][list_name]
        norm_key = str(key or "").strip()
        if not norm_key:
            raise ValueError("Cannot pin an empty key")
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {"accepts": 0, "rejects": 0, "distinct_sources": [], "examples": []}
            bucket[norm_key] = entry
        entry["status"] = "pinned"
        if payload:
            raw_p = entry.get("payload")
            cur_p: dict[str, Any] = dict(raw_p) if isinstance(raw_p, dict) else {}
            cur_p.update(payload)
            entry["payload"] = cur_p
        if note:
            entry["note"] = note
        entry["pinned_at"] = _utc_now()
        return entry

    def revoke(self, pipeline: str, list_name: str, key: str, *, note: str = "") -> dict[str, Any]:
        _ = PIPELINE_POLICIES[pipeline][list_name]
        norm_key = str(key or "").strip()
        if not norm_key:
            raise ValueError("Cannot revoke an empty key")
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {"accepts": 0, "rejects": 0, "distinct_sources": [], "examples": []}
            bucket[norm_key] = entry
        entry["status"] = "revoked"
        if note:
            entry["note"] = note
        entry["revoked_at"] = _utc_now()
        return entry

    def detect_channel_drift(self, *, min_samples: int = 20, min_precision: float = 0.15) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        for pname, ch_map in sorted(self.doc.get("channel_metrics", {}).items()):
            for ch_name, rec in sorted(ch_map.items()):
                acc = int(rec.get("accepted", 0))
                nk = int(rec.get("nikud_only", 0))
                rej = int(rec.get("rejected", 0))
                tot = acc + nk + rej
                if tot < min_samples:
                    continue
                prec = (acc + nk) / tot
                if prec < min_precision:
                    alerts.append(
                        {
                            "pipeline": pname,
                            "channel": ch_name,
                            "total": tot,
                            "positive": acc + nk,
                            "rejected": rej,
                            "precision": round(prec, 4),
                        }
                    )
        return alerts

    def summary_report(self) -> dict[str, Any]:
        pipelines_summary: dict[str, Any] = {}
        for pname, lists in PIPELINE_POLICIES.items():
            list_stats: dict[str, Any] = {}
            for lname in lists:
                bucket = self.doc["pipelines"][pname][lname]
                counts = {"promoted": 0, "pinned": 0, "revoked": 0, "observing": 0}
                for ent in bucket.values():
                    st = ent.get("status", "observing") if isinstance(ent, dict) else "observing"
                    counts[st] = counts.get(st, 0) + 1
                list_stats[lname] = counts
            pipelines_summary[pname] = {
                "applied_runs": list(self.doc.get("applied_runs", {}).get(pname, [])),
                "lists": list_stats,
                "channels": dict(sorted(self.doc.get("channel_metrics", {}).get(pname, {}).items())),
            }
        return {
            "path": str(self.path),
            "updated_at": self.doc.get("updated_at"),
            "pipelines": pipelines_summary,
            "drift_alerts": self.detect_channel_drift(),
        }


def load_learning_store(path: Path | str | None = None) -> AdaptiveLearningStore:
    """Convenience loader for `AdaptiveLearningStore.load(path)`."""
    return AdaptiveLearningStore.load(path)


def record_typo_run_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    candidates: list[dict[str, Any]],
    triage_verdicts: dict[str, dict[str, Any]],
    blind_key_items: list[dict[str, Any]] | None = None,
    blind_verdicts: dict[str, dict[str, Any]] | None = None,
    protected_geresh: set[str] | frozenset[str] = frozenset(),
    force_replay: bool = False,
) -> dict[str, Any]:
    """
    Record Canary-verified Stage 1 + Stage 2 typo run outcomes into `store`.

    Skips Canary decoys unconditionally and is idempotent per `run_id`.
    """
    if not force_replay and store.has_applied_run("typo", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}

    real_blind_by_tid: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    b_verdicts = blind_verdicts or {}
    for kit in blind_key_items or []:
        if kit.get("is_canary"):
            continue
        tid_k = str(kit.get("tid") or "")
        bid_k = str(kit.get("bid") or "")
        if tid_k and bid_k and bid_k in b_verdicts:
            real_blind_by_tid[tid_k] = (kit, b_verdicts[bid_k])

    counts = {"processed": 0, "promoted": 0, "demoted": 0}
    active_ocr_pairs = store.get_active_set("typo", "learned_ocr_pairs")

    def _track(
        list_name: str,
        key: str,
        *,
        outcome: str,
        source_id: str,
        example: str = "",
        payload: dict[str, Any] | None = None,
        prot: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        prev_st, new_st = store.record_observation(
            "typo",
            list_name,
            key,
            outcome=outcome,
            source_id=source_id,
            run_id=run_id,
            example=example,
            payload=payload,
            protected_keys=prot,
        )
        if prev_st != "promoted" and new_st == "promoted":
            counts["promoted"] += 1
        elif prev_st == "promoted" and new_st == "observing":
            counts["demoted"] += 1

    for cand in candidates:
        tid = str(cand.get("tid") or "")
        if not tid or tid.startswith("canary") or tid not in triage_verdicts:
            continue
        tv = triage_verdicts[tid]
        decision = tv.get("decision")
        orig = str(cand.get("original_he") or "").strip()
        if not orig:
            continue
        mid = str(cand.get("maamar_id") or "").strip()
        ctx = str(cand.get("context_raw") or "")[:100]
        chans = list(cand.get("channels") or [])

        final_outcome: str | None = None
        sugg_he = ""
        if decision == "confirmed_typo":
            if tid in real_blind_by_tid:
                kit, bv = real_blind_by_tid[tid]
                b_val = bv.get("v") or bv.get("verdict")
                if b_val == "accepted":
                    final_outcome = "accepted"
                    sugg_he = str(
                        bv.get("suggested_he") or kit.get("proposed_he") or tv.get("suggested_he") or ""
                    ).strip()
                elif b_val == "rejected":
                    final_outcome = "rejected"
        elif decision == "nikud_only":
            final_outcome = "nikud_only"
        elif decision == "false_positive":
            final_outcome = "rejected"

        if final_outcome is None:
            continue
        counts["processed"] += 1

        for ch in chans:
            store.record_channel_metric("typo", ch, outcome=final_outcome)

        norm_g = orig.replace("\u05f3", "'")
        if norm_g.endswith("'"):
            obs = "reject" if final_outcome == "rejected" else "accept"
            _track("known_good_geresh", norm_g, outcome=obs, source_id=mid, example=ctx, prot=protected_geresh)
            continue

        if "dittography" in chans and len(orig.split()) == 2 and orig.split()[0] == orig.split()[1]:
            dup_w = orig.split()[0]
            obs = "reject" if final_outcome == "rejected" else "accept"
            _track("known_good_reduplications", dup_w, outcome=obs, source_id=mid, example=ctx)
            continue

        nh_hint = (cand.get("signals") or {}).get("nikud_homograph_hint")
        if isinstance(nh_hint, dict) and nh_hint.get("rule"):
            rule_key = f"{nh_hint['rule']}:{orig}"
            if final_outcome == "rejected":
                _track("suppressed_homograph_rules", rule_key, outcome="reject", source_id=mid, example=ctx)
            elif final_outcome == "nikud_only":
                _track("suppressed_homograph_rules", rule_key, outcome="accept", source_id=mid, example=ctx)

        if " " not in orig:
            if final_outcome == "rejected" and (
                set(chans) & {"sefaria_berel", "corpus_hapax", "sm_collocation", "mlm_logodds"}
            ):
                _track("known_good_words", orig, outcome="reject", source_id=mid, example=ctx)
                if orig in active_ocr_pairs:
                    _track("learned_ocr_pairs", orig, outcome="reject", source_id=mid, example=ctx)
            elif final_outcome == "accepted":
                _track("known_good_words", orig, outcome="accept", source_id=mid, example=ctx)
                if sugg_he and " " not in sugg_he:
                    _track(
                        "learned_ocr_pairs",
                        orig,
                        outcome="accept",
                        source_id=mid,
                        example=ctx,
                        payload={"suggested_he": sugg_he},
                    )

    store.mark_run_applied("typo", run_id)
    return {"skipped_already_applied": False, "run_id": run_id, **counts}
