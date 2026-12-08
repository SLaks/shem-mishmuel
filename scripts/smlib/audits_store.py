"""Sharded Verification Audit Store (`scripts/smlib/audits_store.py`).

Replaces monolithic `data/audits/audits.json` (`~5.26 MB`) with section-sharded files under
`data/audits/`:
  - `data/audits/index.json`: shard inventory (`files`, `schema_version`, `total_audits`, counts)
  - `data/audits/<section_id>.json`: `verification-audit.schema.json` doc for maamar audits
    belonging to `<section_id>` (e.g. `chanukah.json`, `vayeshev.json`)
  - `data/audits/global.json`: global theme / corpus-level audits

Supports clean read fallback to legacy monolithic `data/audits/audits.json` when unsharded.
Pure Python stdlib.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .io import atomic_write_json
from .logging_utils import get_logger

log = get_logger("smlib.audits_store")

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
AUDITS_DIR = DATA_DIR / "audits"
INDEX_FILENAME = "index.json"
GLOBAL_FILENAME = "global.json"
LEGACY_MONOLITHIC_FILENAME = "audits.json"

_AUDIT_ID_SECTION_RE = re.compile(
    r"^(?:aud|audit)-(?:cit(?:-(?:cue|iv|vag))?|par|sref)-([a-z0-9-]+?)-\d{4}-\d{2}\b"
)
_TARGET_ID_SECTION_RE = re.compile(
    r"^(?:cit(?:-(?:cue|iv|vag))?|par|sref)-([a-z0-9-]+?)-\d{4}-\d{2}\b"
)


def audit_section_for_record(audit: dict[str, Any], known_sections: set[str] | None = None) -> str:
    """Resolve owning `section_id` (`chanukah`, `vayeshev`, ..., or `'global'`) for an audit entry."""
    aid = str(audit.get("audit_id") or "").strip()
    tid = str(audit.get("target_object_id") or "").strip()
    bi = audit.get("blind_inputs") or {}
    c_cls = str(audit.get("connection_class") or "").strip()
    sm_ref = str(bi.get("shem_mishmuel_ref") or "").strip() if isinstance(bi, dict) else ""

    if (
        c_cls in ("theme_cluster", "topic_locus")
        or "canary" in aid.lower()
        or "-cnry-" in aid.lower()
        or sm_ref.lower().startswith("canary.")
    ):
        return "global"

    if isinstance(bi, dict):
        sec = str(bi.get("section_id") or "").strip()
        if sec and (known_sections is None or sec in known_sections):
            return sec
    m = _AUDIT_ID_SECTION_RE.match(aid)
    if m:
        sec_cand = m.group(1)
        if known_sections is None or sec_cand in known_sections:
            return sec_cand
    m2 = _TARGET_ID_SECTION_RE.match(tid)
    if m2:
        sec_cand = m2.group(1)
        if known_sections is None or sec_cand in known_sections:
            return sec_cand
    if known_sections and sm_ref:
        sm_ref_lo = sm_ref.lower()
        for ks in sorted(known_sections, key=len, reverse=True):
            if ks.replace("-", " ") in sm_ref_lo or ks in sm_ref_lo:
                return ks
    return "global"


def partition_audits_by_section(
    audits: list[dict[str, Any]],
    *,
    known_sections: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Partition `audits` deterministically into `<section_id>` buckets plus `'global'`."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for aud in audits:
        if not isinstance(aud, dict):
            continue
        sec = audit_section_for_record(aud, known_sections=known_sections)
        grouped[sec].append(aud)
    return {sec: grouped[sec] for sec in sorted(grouped.keys())}


def load_audits_doc(
    audits_dir: Path = AUDITS_DIR,
    *,
    manifest: dict[str, Any] | None = None,
    root: Path | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """
    Load unified `{"schema_version": ..., "audits": [...]}` from sharded `data/audits/index.json`
    (falling back gracefully to legacy monolithic `data/audits/audits.json`).
    """
    base_root = root or audits_dir.parent.parent
    idx_path = audits_dir / INDEX_FILENAME
    if idx_path.exists():
        idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))
        schema_v = str(idx_doc.get("schema_version") or "1.0.0")
        all_audits: list[dict[str, Any]] = []
        rel_files = list(idx_doc.get("files") or [])
        for rel in rel_files:
            fp = base_root / rel
            if not fp.exists():
                if strict:
                    raise FileNotFoundError(f"Missing audit shard listed in {idx_path}: {fp}")
                log.warning("Audit shard listed in %s does not exist: %s", idx_path, fp)
                continue
            sub_doc = json.loads(fp.read_text(encoding="utf-8"))
            all_audits.extend(sub_doc.get("audits") or [])
        return {"schema_version": schema_v, "audits": all_audits}

    # Check manifest entrypoint fallback or legacy monolithic file
    legacy_candidates: list[Path] = []
    if manifest:
        rel_a = (manifest.get("entrypoints") or {}).get("audits")
        if rel_a:
            p = base_root / rel_a
            if p.name != INDEX_FILENAME:
                legacy_candidates.append(p)
    legacy_candidates.append(audits_dir / LEGACY_MONOLITHIC_FILENAME)
    for lp in legacy_candidates:
        if lp.exists():
            doc = json.loads(lp.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and "audits" in doc:
                return doc
    return {"schema_version": "1.0.0", "audits": []}


def build_sharded_audit_writes(
    audits: list[dict[str, Any]],
    *,
    schema_version: str = "1.0.0",
    audits_dir: Path = AUDITS_DIR,
    root: Path | None = None,
    known_sections: set[str] | None = None,
    keep_monolithic: bool = False,
) -> dict[Path, dict[str, Any]]:
    """
    Return `{Path: payload_dict}` writes representing `data/audits/<section>.json`,
    `data/audits/global.json`, and `data/audits/index.json`.
    When `keep_monolithic` is True, also includes `data/audits/audits.json` (used only in tests).
    """
    base_root = root or audits_dir.parent.parent
    partitioned = partition_audits_by_section(audits, known_sections=known_sections)
    if "global" not in partitioned:
        partitioned["global"] = []

    writes: dict[Path, dict[str, Any]] = {}
    shard_rels: list[str] = []
    counts_by_shard: dict[str, int] = {}

    for sec in sorted(partitioned.keys()):
        fname = f"{sec}.json"
        fp = audits_dir / fname
        rel = fp.relative_to(base_root).as_posix()
        sec_audits = partitioned[sec]
        writes[fp] = {
            "schema_version": schema_version,
            "audits": sec_audits,
        }
        shard_rels.append(rel)
        counts_by_shard[sec] = len(sec_audits)

    idx_payload: dict[str, Any] = {
        "schema_version": schema_version,
        "total_audits": sum(counts_by_shard.values()),
        "shards": counts_by_shard,
        "files": shard_rels,
    }
    writes[audits_dir / INDEX_FILENAME] = idx_payload
    if keep_monolithic:
        writes[audits_dir / LEGACY_MONOLITHIC_FILENAME] = {
            "schema_version": schema_version,
            "audits": list(audits),
        }
    return writes


def save_sharded_audits(
    audits_doc: dict[str, Any],
    *,
    audits_dir: Path = AUDITS_DIR,
    root: Path | None = None,
    known_sections: set[str] | None = None,
    remove_legacy_monolith: bool = True,
) -> dict[str, Any]:
    """Write section-sharded audit files atomically and remove obsolete `audits.json` monolith if requested."""
    audits = list(audits_doc.get("audits") or [])
    schema_v = str(audits_doc.get("schema_version") or "1.0.0")
    audits_dir.mkdir(parents=True, exist_ok=True)
    writes = build_sharded_audit_writes(
        audits,
        schema_version=schema_v,
        audits_dir=audits_dir,
        root=root,
        known_sections=known_sections,
        keep_monolithic=False,
    )
    for fp, payload in writes.items():
        atomic_write_json(fp, payload)
    if remove_legacy_monolith:
        legacy_p = audits_dir / LEGACY_MONOLITHIC_FILENAME
        legacy_p.unlink(missing_ok=True)
    return writes[audits_dir / INDEX_FILENAME]
