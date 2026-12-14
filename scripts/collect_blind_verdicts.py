#!/usr/bin/env python3
"""
Read-Only Blind Verdict Collector for Shem MiShmuel (Option B Fallback).

Extracts blind-verification JSON arrays directly from a conversation transcript
(`transcript.jsonl` + lazy `transcript_full.jsonl` lookup when `truncated_fields`
includes `"content"` or `"tool_calls"`) so the coordinator never re-types
verdict JSON into `write_file`.

Usage:
  python scripts/collect_blind_verdicts.py --transcript <transcript.jsonl> --out-dir <verdicts_dir> [--kind parallel_blind|blind|vague_blind] [--key <key.json>] [--batches-dir <batches_dir>] [--prefix pbverdict] [--since-step 0]
  python scripts/collect_blind_verdicts.py --self-test
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any


SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.blind import try_parse_verdict  # noqa: E402
from smlib.io import atomic_write_json  # noqa: E402
from smlib.schemas import (  # noqa: E402
    BlindCitationVerdict,
    OptionCBlindVerdict,
    ParallelBlindVerdict,
    SelfRefBlindVerdict,
    extract_raw_verdict_fields,
)


def _is_parallel_blind_obj(obj: Any) -> str | None:
    if not isinstance(obj, dict):
        return None
    pv, _ = try_parse_verdict(obj, ParallelBlindVerdict)
    if pv is not None and (pv.src_claim_he or pv.tgt_claim_he):
        return pv.id
    return None


def _is_standard_blind_obj(obj: Any) -> str | None:
    if not isinstance(obj, dict):
        return None
    for cls in (BlindCitationVerdict, OptionCBlindVerdict, SelfRefBlindVerdict):
        parsed, _ = try_parse_verdict(obj, cls)
        if parsed is not None:
            return parsed.blind_id
    # Also extract malformed-verdict objects from transcripts so downstream validators flag them rather than dropping silently.
    verd_val, _, _ = extract_raw_verdict_fields(obj)
    raw_id = obj.get("blind_id") or obj.get("bid")
    if isinstance(raw_id, str) and raw_id.strip() and verd_val.strip():
        return raw_id.strip()
    return None


_is_blind_obj = _is_standard_blind_obj
_is_vague_blind_obj = _is_standard_blind_obj


KIND_MATCHERS = {
    "parallel_blind": _is_parallel_blind_obj,
    "blind": _is_standard_blind_obj,
    "vague_blind": _is_standard_blind_obj,
    "cue_blind": _is_standard_blind_obj,
    "selfref_blind": _is_standard_blind_obj,
}


def _collect_strings_from_obj(val: Any, out: list[str]) -> None:
    if isinstance(val, str):
        if "{" in val or "[" in val:
            out.append(val)
    elif isinstance(val, dict):
        for v in val.values():
            _collect_strings_from_obj(v, out)
    elif isinstance(val, list):
        for v in val:
            _collect_strings_from_obj(v, out)


def _extract_verdicts_from_decoded(decoded: Any, matcher: Any) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    if isinstance(decoded, list):
        for elem in decoded:
            vid = matcher(elem)
            if vid:
                found.append((vid, elem))
    elif isinstance(decoded, dict):
        if isinstance(decoded.get("verdicts"), list):
            for elem in decoded["verdicts"]:
                vid = matcher(elem)
                if vid:
                    found.append((vid, elem))
        else:
            vid = matcher(decoded)
            if vid:
                found.append((vid, decoded))
    return found


def extract_verdicts_from_text(text: str, kind: str) -> list[tuple[str, dict[str, Any]]]:
    """Scan all non-overlapping JSON arrays/objects in `text` via `raw_decode`."""
    matcher = KIND_MATCHERS[kind]
    decoder = json.JSONDecoder()
    results: list[tuple[str, dict[str, Any]]] = []
    n = len(text)
    idx = 0
    while idx < n:
        next_brace = text.find("{", idx)
        next_brack = text.find("[", idx)
        if next_brace == -1 and next_brack == -1:
            break
        if next_brace == -1:
            pos = next_brack
        elif next_brack == -1:
            pos = next_brace
        else:
            pos = min(next_brace, next_brack)
        try:
            decoded, end_pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            idx = pos + 1
            continue
        hits = _extract_verdicts_from_decoded(decoded, matcher)
        if hits:
            results.extend(hits)
            idx = end_pos
        else:
            idx = pos + 1
    return results


def _load_full_step_lookup(full_path: Path) -> dict[int, dict[str, Any]]:
    lookup: dict[int, dict[str, Any]] = {}
    if not full_path.exists():
        return lookup
    with full_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                step = json.loads(line)
            except json.JSONDecodeError:
                continue
            si = step.get("step_index")
            if isinstance(si, int):
                lookup[si] = step
    return lookup


def _load_expected_ids(key_path: Path) -> set[str]:
    key_doc = json.loads(key_path.read_text(encoding="utf-8"))
    if isinstance(key_doc, dict):
        if isinstance(key_doc.get("blind_items_meta"), dict):
            return set(key_doc["blind_items_meta"].keys())
        if isinstance(key_doc.get("internal_mapping"), dict):
            return set(key_doc["internal_mapping"].keys())
        if isinstance(key_doc.get("items"), dict):
            return set(key_doc["items"].keys())
        return {str(k) for k, v in key_doc.items() if isinstance(v, dict)}
    return set()


def _extract_batch_ids(batch_data: Any) -> list[str]:
    ids: list[str] = []
    if not isinstance(batch_data, list):
        return ids
    for entry in batch_data:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("items"), list):
            for sub in entry["items"]:
                if isinstance(sub, dict):
                    bid = sub.get("id") or sub.get("bid") or sub.get("blind_id")
                    if bid:
                        ids.append(str(bid))
        else:
            bid = entry.get("id") or entry.get("bid") or entry.get("blind_id")
            if bid:
                ids.append(str(bid))
    return ids


def collect_verdicts(
    transcript_path: Path,
    out_dir: Path,
    *,
    kind: str = "parallel_blind",
    key_path: Path | None = None,
    batches_dir: Path | None = None,
    prefix: str = "pbverdict",
    since_step: int = 0,
) -> dict[str, Any]:
    if not transcript_path.exists():
        raise FileNotFoundError(f"Missing transcript file: {transcript_path}")

    full_path = transcript_path.with_name("transcript_full.jsonl")
    full_lookup: dict[int, dict[str, Any]] | None = None
    verdicts_by_id: dict[str, dict[str, Any]] = {}
    steps_scanned = 0

    with transcript_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                step = json.loads(line)
            except json.JSONDecodeError:
                continue
            step_idx = step.get("step_index")
            if isinstance(step_idx, int) and step_idx < since_step:
                continue
            steps_scanned += 1

            trunc = set(step.get("truncated_fields") or [])
            if ("content" in trunc or "tool_calls" in trunc) and isinstance(step_idx, int):
                if full_lookup is None:
                    full_lookup = _load_full_step_lookup(full_path)
                if step_idx in full_lookup:
                    step = full_lookup[step_idx]

            text_blobs: list[str] = []
            content = step.get("content")
            if isinstance(content, str) and ("{" in content or "[" in content):
                text_blobs.append(content)
            if step.get("tool_calls"):
                _collect_strings_from_obj(step["tool_calls"], text_blobs)

            verdicts_by_id.update(
                {vid: obj for blob in text_blobs for vid, obj in extract_verdicts_from_text(blob, kind)}
            )

    expected_ids: set[str] | None = _load_expected_ids(key_path) if key_path else None
    if expected_ids is not None:
        verdicts_by_id = {k: v for k, v in verdicts_by_id.items() if k in expected_ids}

    out_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []

    if batches_dir and batches_dir.exists():
        batch_files = sorted(p for p in batches_dir.glob("*.json"))
        matched_ids: set[str] = set()
        for bf in batch_files:
            b_ids = _extract_batch_ids(json.loads(bf.read_text(encoding="utf-8")))
            b_rows = [verdicts_by_id[bid] for bid in b_ids if bid in verdicts_by_id]
            if not b_rows:
                continue
            matched_ids.update(b_ids)
            suffix = bf.stem.split("_", 1)[1] if "_" in bf.stem else bf.stem
            out_file = out_dir / f"{prefix}_{suffix}.json"
            atomic_write_json(out_file, b_rows)
            written_files.append(out_file.name)
        leftover = [v for k, v in sorted(verdicts_by_id.items()) if k not in matched_ids]
        if leftover:
            extra_file = out_dir / f"{prefix}_extra.json"
            atomic_write_json(extra_file, leftover)
            written_files.append(extra_file.name)
    else:
        out_file = out_dir / f"{prefix}_collected.json"
        ordered = [verdicts_by_id[k] for k in sorted(verdicts_by_id.keys())]
        atomic_write_json(out_file, ordered)
        written_files.append(out_file.name)

    missing_ids = sorted(expected_ids - set(verdicts_by_id.keys())) if expected_ids is not None else []
    return {
        "steps_scanned": steps_scanned,
        "collected": len(verdicts_by_id),
        "expected": len(expected_ids) if expected_ids is not None else len(verdicts_by_id),
        "missing_ids": missing_ids,
        "written_files": written_files,
    }


def run_self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        transcript = td / "transcript.jsonl"
        transcript_full = td / "transcript_full.jsonl"
        batches_dir = td / "parallel_blind_batches"
        batches_dir.mkdir()
        out_dir = td / "parallel_blind_verdicts"
        key_path = td / "parallel_blind_internal_key.json"
        if not key_path.exists() and (td / "blind_internal_key.json").exists():
            key_path = td / "blind_internal_key.json"

        # 1. Grouped & flat batch fixtures
        (batches_dir / "pbbatch_01.json").write_text(
            json.dumps(
                [
                    {
                        "sm_ref": "Shem MiShmuel, Vayeshev 1:2",
                        "sm_txt": "קטע ראשון",
                        "items": [
                            {"id": "pb-0001", "tgt_ref": "Rashi on Genesis 37:1", "tgt_txt": "יעקב ביקש לישב בשלוה"},
                            {"id": "pb-cnry-001", "tgt_ref": "Sefat Emet, Noah 1", "tgt_txt": "תיבת נח"},
                        ],
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (batches_dir / "pbbatch_02.json").write_text(
            json.dumps(
                [
                    {
                        "id": "pb-0002",
                        "sm_ref": "Shem MiShmuel, Chanukah 1:2",
                        "sm_txt": "קטע שני",
                        "tgt_ref": "Maharal",
                        "tgt_txt": "נר מצוה",
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        key_path.write_text(
            json.dumps(
                {
                    "pb-0001": {"kind": "real"},
                    "pb-cnry-001": {"kind": "canary_decoy"},
                    "pb-0002": {"kind": "real"},
                }
            ),
            encoding="utf-8",
        )

        # 2. Transcript with bundled replies, a retry override, and a truncated_fields entry
        v1_old = {
            "id": "pb-0001",
            "src_claim_he": "טענה ישנה שגויה",
            "tgt_claim_he": "טענת מקור ישנה",
            "scores": {"shared_anchor": 1, "conceptual_depth": 1, "pedagogical_value": 1, "total": 3},
            "notes": "ישן",
        }
        v1_new = {
            "id": "pb-0001",
            "src_claim_he": "ביקש יעקב לישב בשלוה וקפץ עליו רוגזו של יוסף",
            "tgt_claim_he": 'רש"י מבאר שביקש יעקב שלוה בעולם הזה',
            "scores": {"shared_anchor": 2, "conceptual_depth": 4, "pedagogical_value": 3, "total": 9},
            "notes": "הקבלה מדויקת",
        }
        v_cnry = {
            "id": "pb-cnry-001",
            "src_claim_he": "יעקב ביקש לישב בשלוה",
            "tgt_claim_he": "מדבר בענין תיבת נח והמבול",
            "scores": {"shared_anchor": 0, "conceptual_depth": 0, "pedagogical_value": 0, "total": 0},
            "notes": "אין שום קשר",
        }
        v2 = {
            "id": "pb-0002",
            "src_claim_he": "אור הנרות מברר ניצוצות",
            "tgt_claim_he": 'המהר"ל מבאר ענין נר מצוה ותורה אור',
            "scores": {"shared_anchor": 2, "conceptual_depth": 3, "pedagogical_value": 2, "total": 7},
            "notes": "מאיר את היסוד",
        }
        v_extra = {
            "id": "pb-9999",
            "src_claim_he": "מחוץ למפתח",
            "tgt_claim_he": "לא צריך להישמר",
            "scores": {"shared_anchor": 1, "conceptual_depth": 1, "pedagogical_value": 1, "total": 3},
            "notes": "חוץ",
        }

        step1_compact = {"step_index": 1, "content": json.dumps([v1_old, v_extra], ensure_ascii=False)}
        step2_trunc = {"step_index": 2, "truncated_fields": ["content"], "content": "<SYSTEM_MESSAGE>truncated..."}
        step2_full = {
            "step_index": 2,
            "content": (
                f"<SYSTEM_MESSAGE>\nReply A:\n```json\n{json.dumps([v1_new, v_cnry], ensure_ascii=False)}\n```\n"
                f"Reply B:\n{json.dumps({'verdicts': [v2]}, ensure_ascii=False)}\n</SYSTEM_MESSAGE>"
            ),
        }

        transcript.write_text(
            "\n".join([json.dumps(step1_compact, ensure_ascii=False), json.dumps(step2_trunc, ensure_ascii=False)])
            + "\n",
            encoding="utf-8",
        )
        transcript_full.write_text(
            "\n".join([json.dumps(step1_compact, ensure_ascii=False), json.dumps(step2_full, ensure_ascii=False)])
            + "\n",
            encoding="utf-8",
        )

        stats = collect_verdicts(
            transcript,
            out_dir,
            kind="parallel_blind",
            key_path=key_path,
            batches_dir=batches_dir,
            prefix="pbverdict",
        )

        def _check(cond: bool, msg: Any = "") -> None:
            if not cond:
                raise AssertionError(str(msg))

        _check(stats["collected"] == 3 and stats["expected"] == 3, stats)
        _check(not stats["missing_ids"], stats)
        f1 = json.loads((out_dir / "pbverdict_01.json").read_text(encoding="utf-8"))
        f2 = json.loads((out_dir / "pbverdict_02.json").read_text(encoding="utf-8"))
        _check(len(f1) == 2 and f1[0]["scores"]["total"] == 9, f1)  # retry superseded step 1
        _check(len(f2) == 1 and f2[0]["id"] == "pb-0002", f2)
        _check(not (out_dir / "pbverdict_extra.json").exists(), "unexpected extra verdict file")
    print("collect_blind_verdicts.py self-test PASSED!")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect blind verdicts from conversation transcript JSONL")
    ap.add_argument("--transcript", default=None, help="Path to transcript.jsonl")
    ap.add_argument("--out-dir", default=None, help="Destination verdicts directory")
    ap.add_argument("--kind", default="parallel_blind", choices=sorted(KIND_MATCHERS.keys()))
    ap.add_argument("--key", default=None, help="Optional key JSON file to filter & check completeness")
    ap.add_argument("--batches-dir", default=None, help="Optional input batches dir to split output files per batch")
    ap.add_argument("--prefix", default="pbverdict", help="Output filename prefix (e.g. pbverdict, verdicts)")
    ap.add_argument("--since-step", type=int, default=0, help="Ignore transcript steps below this step_index")
    ap.add_argument("--self-test", action="store_true", help="Run isolated temporary self-tests")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.transcript or not args.out_dir:
        ap.error("--transcript and --out-dir are required unless --self-test is set")

    stats = collect_verdicts(
        Path(args.transcript),
        Path(args.out_dir),
        kind=args.kind,
        key_path=Path(args.key) if args.key else None,
        batches_dir=Path(args.batches_dir) if args.batches_dir else None,
        prefix=args.prefix,
        since_step=args.since_step,
    )
    print(
        f"Collected {stats['collected']}/{stats['expected']} {args.kind} verdict(s) "
        f"from {stats['steps_scanned']} step(s) -> {len(stats['written_files'])} file(s): {', '.join(stats['written_files'])}"
    )
    if stats["missing_ids"]:
        print(f"Missing {len(stats['missing_ids'])} ID(s): {', '.join(stats['missing_ids'][:15])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
