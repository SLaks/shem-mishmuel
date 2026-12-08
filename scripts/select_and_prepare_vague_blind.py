#!/usr/bin/env python3
"""
Prepares compact nikud-free authoring batches (`<= 32 KB`) from `vague_candidates_shortlist.json`
and builds context-isolated `blind-mashgiach` verification batches (`<= 35 KB`) with
>= 12% topical negative Canary Decoys strictly from `local_db/sefaria.sqlite`.

Usage:
  python scripts/select_and_prepare_vague_blind.py --prepare-author-batches
  python scripts/select_and_prepare_vague_blind.py --build-blind-batches
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore  # noqa: E402
from smlib.batching import derive_run_seed, pack_batches  # noqa: E402
from smlib.blind import gate  # noqa: E402
from smlib.hebrew_text import (
    DIACRITICS_RE,
    HTML_TAG_RE,
    clean_he as _sm_clean_he,
    norm_search_consonants,
    strip_diacritics,
)  # noqa: E402
from smlib.io import atomic_write_json, open_sqlite  # noqa: E402

SHORTLIST_PATH = ROOT / "local_db" / "vague_candidates_shortlist.json"
INVENTORY_PATH = ROOT / "local_db" / "vague_refs_inventory.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
MAAMAR_DIR = ROOT / "data" / "maamarim"

AUTHOR_BATCH_DIR = ROOT / "local_db" / "vague_author_batches"
AUTHORED_DIR = ROOT / "local_db" / "vague_authored"
BLIND_BATCH_DIR = ROOT / "local_db" / "vague_blind_batches"
BLIND_KEY_PATH = ROOT / "local_db" / "vague_blind_key.json"

MAX_AUTHOR_BATCH_BYTES = 32_000
MAX_BLIND_BATCH_BYTES = 42_000
MAX_BLIND_TAIL_MERGE_BYTES = 44_800

NIKUD_RE = DIACRITICS_RE
HTML_RE = HTML_TAG_RE
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

PINNED_REFS: dict[str, str] = {
    "vag-vayeshev-5672-01-03-052": "Sha'ar HaPesukim, Book of Ecclesiastes 8-9",
    "vag-chanukah-5671-01-04-001": "Sha'ar HaPesukim, Book of Ecclesiastes 8-9",
}


def strip_nikud(text: str) -> str:
    return strip_diacritics(text or "")


def clean_he(text: str) -> str:
    return _sm_clean_he(text)


def norm_tokens(text: str) -> list[str]:
    s = norm_search_consonants(clean_he(text))
    s = NON_HEB_RE.sub(" ", s)
    return [re.sub(r"(?<=.)[וי](?=.)", "", w) for w in s.split() if len(w) >= 2]


def center_excerpt(he_text: str, query_tokens: set[str], max_len: int = 480) -> str:
    cleaned = strip_nikud(clean_he(he_text))
    if len(cleaned) <= max_len:
        return cleaned
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", cleaned)]
    best_i = 0
    best_cnt = -1
    win = 28
    for i in range(max(1, len(words) - 6)):
        sub = " ".join(w[0] for w in words[i : i + win])
        cnt = len(set(norm_tokens(sub)) & query_tokens)
        if cnt > best_cnt:
            best_cnt = cnt
            best_i = i
    start_char = words[max(0, best_i - 4)][1]
    end_char = min(len(cleaned), start_char + max_len)
    if end_char < len(cleaned):
        sp = cleaned.rfind(" ", start_char, end_char)
        if sp > start_char + 120:
            end_char = sp
    prefix = "..." if start_char > 0 else ""
    suffix = "..." if end_char < len(cleaned) else ""
    return f"{prefix}{cleaned[start_char:end_char]}{suffix}"


def center_source_passage(raw_text: str, cs: int, ce: int, max_len: int = 340) -> str:
    cleaned = strip_nikud(raw_text)
    if len(cleaned) <= max_len:
        return cleaned
    mid = (cs + ce) // 2
    half = max_len // 2
    start = max(0, min(cs, mid - half))
    end = min(len(cleaned), max(ce, start + max_len))
    if end - start > max_len:
        # Keep whole anchor centered if anchor alone fits
        if ce - cs <= max_len - 40:
            pad = (max_len - (ce - cs)) // 2
            start = max(0, cs - pad)
            end = min(len(cleaned), start + max_len)
    if start > 0:
        sp = cleaned.find(" ", start, cs + 1)
        if sp != -1 and sp <= cs:
            start = sp + 1
    if end < len(cleaned):
        sp = cleaned.rfind(" ", max(ce - 1, start), end + 1)
        if sp >= ce:
            end = sp
    pre = "..." if start > 0 else ""
    suf = "..." if end < len(cleaned) else ""
    return f"{pre}{cleaned[start:end]}{suf}"


def pack_json_batches(
    items: list[dict[str, Any]],
    max_bytes: int,
    wrapper_key: str | None = None,
    *,
    tail_merge_bytes: int = 44_800,
    min_tail_items: int = 4,
) -> list[Any]:
    def _ser_len(arr: list[dict[str, Any]]) -> int:
        payload = {wrapper_key: arr} if wrapper_key else arr
        return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    batches: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for it in items:
        candidate = cur + [it]
        if cur and _ser_len(candidate) > max_bytes:
            batches.append(cur)
            cur = [it]
        else:
            cur = candidate
    if cur:
        batches.append(cur)

    while len(batches) >= 2 and len(batches[-1]) <= min_tail_items:
        merged = batches[-2] + batches[-1]
        if _ser_len(merged) <= tail_merge_bytes:
            batches[-2] = merged
            batches.pop()
            continue
        mid = len(merged) // 2
        if _ser_len(merged[:mid]) <= tail_merge_bytes and _ser_len(merged[mid:]) <= tail_merge_bytes:
            batches[-2] = merged[:mid]
            batches[-1] = merged[mid:]
        break

    if wrapper_key:
        return [{wrapper_key: b} for b in batches]
    return batches


def safe_slug_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-") or "run"


def load_vague_authored(authored_dir: Path) -> dict[str, dict[str, Any]]:
    """Load vauthored decisions, applying retry files last so retries override cleanly."""
    authored: dict[str, dict[str, Any]] = {}
    if not authored_dir.exists():
        return authored
    cons_p = authored_dir / "vauthored_consolidated.json"
    if cons_p.exists():
        for row in json.loads(cons_p.read_text(encoding="utf-8")):
            if row.get("vague_id"):
                authored[row["vague_id"]] = row
    non_retry = [
        af
        for af in sorted(authored_dir.glob("vauthored_*.json"))
        if af.name != "vauthored_consolidated.json" and not af.name.startswith("vauthored_retry_")
    ]
    retry_files = sorted(authored_dir.glob("vauthored_retry_*.json"))
    for af in non_retry + retry_files:
        for row in json.loads(af.read_text(encoding="utf-8")):
            if row.get("vague_id"):
                authored[row["vague_id"]] = row
    return authored


def filter_vague_candidates_with_learning(
    candidates: list[dict[str, Any]],
    cue_raw: str,
    *,
    rejected_refs: set[str] | frozenset[str] = frozenset(),
    rejected_cue_targets: set[str] | frozenset[str] = frozenset(),
    cue_priors: dict[str, dict[str, Any]] | None = None,
    pinned_ref: str | None = None,
) -> list[dict[str, Any]]:
    """Filter consistently rejected vague candidates and boost learned work priors."""
    cue_norm = strip_nikud(cue_raw or "").strip()
    prior_pref = str((cue_priors or {}).get(cue_norm, {}).get("work_prefix") or "").strip()
    prior_hits: list[dict[str, Any]] = []
    other_hits: list[dict[str, Any]] = []
    for c in candidates:
        sref = str(c.get("sefaria_ref") or "").strip()
        if not sref or (pinned_ref and sref == pinned_ref):
            continue
        if sref in rejected_refs or f"{cue_norm}|{sref}" in rejected_cue_targets:
            continue
        if prior_pref and sref.startswith(prior_pref):
            prior_hits.append(c)
        else:
            other_hits.append(c)
    return prior_hits + other_hits


def cmd_prepare_author_batches(
    run_dir: Path | None = None,
    *,
    learning_path: Path | None = None,
    use_learning: bool = True,
) -> int:
    base_dir = run_dir if run_dir else (ROOT / "local_db")
    shortlist_path = base_dir / "vague_candidates_shortlist.json"
    author_batch_dir = base_dir / "vague_author_batches"

    shortlist_doc = json.loads(shortlist_path.read_text(encoding="utf-8"))
    items = shortlist_doc.get("items", [])

    if use_learning:
        _vstore = AdaptiveLearningStore.load(learning_path if learning_path is not None else DEFAULT_LEARNING_PATH)
        rej_vrefs = _vstore.get_active_set("vague", "rejected_vague_refs")
        rej_cues = _vstore.get_active_set("vague", "rejected_cue_targets")
        cue_priors = _vstore.get_active_payloads("vague", "learned_cue_work_priors")
    else:
        rej_vrefs, rej_cues, cue_priors = set(), set(), {}

    author_batch_dir.mkdir(parents=True, exist_ok=True)
    for old_f in author_batch_dir.glob("*.json"):
        old_f.unlink()

    if not items:
        print(f"Prepared 0 author batch(es) (0 unresolved items in {shortlist_path}).")
        return 0

    pin_cache: dict[str, tuple[str, str]] = {}
    with open_sqlite(DB_PATH, readonly=True) as conn:
        cur = conn.cursor()
        for pref in set(PINNED_REFS.values()):
            row = cur.execute(
                "SELECT s.he_text, COALESCE(h.he_ref, '') FROM segments s LEFT JOIN seg_he_refs h ON s.sefaria_ref=h.sefaria_ref WHERE s.sefaria_ref=?",
                (pref,),
            ).fetchone()
            if row:
                pin_cache[pref] = (row[0], row[1] or "שער הפסוקים, ספר קהלת ח׳–ט׳")

    compact_items: list[dict[str, Any]] = []
    for it in items:
        vid = it["vague_id"]
        cands_out: list[dict[str, Any]] = []

        pinned_ref = PINNED_REFS.get(vid)
        if pinned_ref and pinned_ref in pin_cache:
            ptxt, phref = pin_cache[pinned_ref]
            qtoks = set(norm_tokens(it["source_anchor"]["exact_text"]))
            cands_out.append(
                {
                    "sefaria_ref": pinned_ref,
                    "he_ref": phref,
                    "centered_excerpt_he": center_excerpt(ptxt, qtoks, 360),
                }
            )

        filtered_cands = filter_vague_candidates_with_learning(
            it["candidates"],
            it["cue"],
            rejected_refs=rej_vrefs,
            rejected_cue_targets=rej_cues,
            cue_priors=cue_priors,
            pinned_ref=pinned_ref,
        )
        for c in filtered_cands:
            sref = c["sefaria_ref"]
            cands_out.append(
                {
                    "sefaria_ref": sref,
                    "he_ref": strip_nikud(c.get("he_ref") or ""),
                    "centered_excerpt_he": strip_nikud(c["centered_excerpt_he"])[:340],
                }
            )
            if len(cands_out) >= 5:
                break

        ctx = strip_nikud(it["context_he"])
        if len(ctx) > 220:
            cue = strip_nikud(it["cue"])
            pos = ctx.find(cue)
            if pos >= 0:
                s = max(0, pos - 60)
                e = min(len(ctx), s + 220)
                ctx = ctx[s:e]
            else:
                ctx = ctx[:220]

        compact_items.append(
            {
                "vague_id": vid,
                "maamar_id": it["maamar_id"],
                "seg_index": it["seg_index"],
                "cue": strip_nikud(it["cue"]),
                "cue_family": it["cue_family"],
                "source_anchor_he": strip_nikud(it["source_anchor"]["exact_text"]),
                "context_he": ctx,
                "candidates": cands_out,
            }
        )

    batches = pack_batches(
        compact_items,
        target_bytes=MAX_AUTHOR_BATCH_BYTES,
        max_bytes=44_000,
        hard_cap_bytes=46_080,
        min_tail_items=2,
    )
    for idx, batch in enumerate(batches, 1):
        out_p = author_batch_dir / f"vbatch_{idx:02d}.json"
        b_len = len(json.dumps(batch, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        gate(
            b_len <= 44_000,
            "select_and_prepare_vague_blind",
            "batch_too_large",
            f"{out_p} exceeded 44000 bytes ({b_len})",
        )
        atomic_write_json(out_p, batch, indent=None)
        print(f"  Wrote {out_p.name}: {len(batch)} items, {b_len:,} bytes")

    print(f"Prepared {len(batches)} author batch(es) covering {len(compact_items)} items -> {author_batch_dir}.")
    return 0


def shard_ref_lookup(maamar_id: str, seg_index: int, shard_cache: dict[str, dict[str, Any]]) -> tuple[str, str]:
    if maamar_id not in shard_cache:
        sp = next(MAAMAR_DIR.rglob(f"{maamar_id}.json"))
        shard_cache[maamar_id] = json.loads(sp.read_text(encoding="utf-8"))
    doc = shard_cache[maamar_id]
    for s in doc["segments"]:
        if s["seg_index"] == seg_index:
            return (doc["provenance"]["sefaria_ref"] if seg_index == 1 else s["sefaria_segment_ref"], s["source_raw"])
    raise KeyError(f"Missing segment {maamar_id}:{seg_index}")


def compute_overlap(a_txt: str, b_txt: str) -> float:
    sa = set(norm_tokens(a_txt))
    sb = set(norm_tokens(b_txt))
    if not sa:
        return 0.0
    return round(len(sa & sb) / len(sa), 3)


def cmd_build_blind_batches(run_dir: Path | None = None) -> int:
    base_dir = run_dir if run_dir else (ROOT / "local_db")
    shortlist_path = base_dir / "vague_candidates_shortlist.json"
    authored_dir = base_dir / "vague_authored"
    blind_batch_dir = base_dir / "vague_blind_batches"
    blind_key_path = base_dir / "vague_blind_key.json"
    run_slug = safe_slug_name(run_dir.name) if run_dir else ""

    shortlist_doc = json.loads(shortlist_path.read_text(encoding="utf-8"))
    shortlist_by_id = {x["vague_id"]: x for x in shortlist_doc.get("items", [])}

    blind_batch_dir.mkdir(parents=True, exist_ok=True)
    for old_f in blind_batch_dir.glob("*.json"):
        old_f.unlink()

    if not shortlist_by_id:
        key_doc = {
            "total_items": 0,
            "real_count": 0,
            "canary_count": 0,
            "authored_summary": {"total": 0, "sefaria_match": 0, "external_print": 0, "unresolved": 0},
            "blind_items_meta": {},
        }
        atomic_write_json(blind_key_path, key_doc)
        print(f"Built 0 blind batch(es) (0 unresolved items) -> {blind_key_path}.")
        return 0

    authored = load_vague_authored(authored_dir)

    missing = [vid for vid in shortlist_by_id if vid not in authored]
    if missing:
        print(f"ERROR: Missing {len(missing)} authored items: {missing[:10]}")
        return 2

    with open_sqlite(DB_PATH, readonly=True) as conn:
        cur = conn.cursor()

        def fetch_sqlite_text(sref: str) -> str | None:
            row = cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (sref,)).fetchone()
            return row[0] if row else None

        shard_cache: dict[str, dict[str, Any]] = {}
        real_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
        ext_cnt = 0
        unres_cnt = 0

        for vid, inv_it in sorted(shortlist_by_id.items()):
            dec = authored[vid]
            res = dec["resolution"]
            if res == "external_print":
                ext_cnt += 1
                if not (dec.get("external_title_he") and dec.get("attribution_note_he")):
                    print(f"ERROR: {vid} external_print missing external_title_he or attribution_note_he")
                    return 2
                continue
            if res == "unresolved":
                unres_cnt += 1
                continue
            if res != "sefaria_match":
                print(f"ERROR: Invalid resolution {res!r} on {vid}")
                return 2

            sel_ref = (dec.get("selected_sefaria_ref") or "").strip()
            if not sel_ref:
                print(f"ERROR: {vid} sefaria_match missing selected_sefaria_ref")
                return 2
            if not (dec.get("attribution_note_he") or "").strip():
                print(f"ERROR: {vid} sefaria_match missing attribution_note_he")
                return 2

            db_he = fetch_sqlite_text(sel_ref)
            if not db_he:
                print(f"ERROR: {sel_ref!r} not found in local sefaria.sqlite!")
                return 2

            sm_ref, raw_seg = shard_ref_lookup(inv_it["maamar_id"], inv_it["seg_index"], shard_cache)
            anc = inv_it["source_anchor"]
            passage_he = center_source_passage(raw_seg, anc["char_start"], anc["char_end"], 340)
            qtoks = set(norm_tokens(anc["exact_text"]))
            verbatim_he = center_excerpt(db_he, qtoks, 650)
            phash = hashlib.sha256(f"{passage_he}||{sel_ref}||{verbatim_he}".encode()).hexdigest()

            blind_payload = {
                "blind_id": "",  # populated after shuffling with canaries
                "connection_class": "citation",
                "shem_mishmuel_passage_he": passage_he,
                "target_sefaria_ref": sel_ref,
                "target_verbatim_he": verbatim_he,
            }
            meta = {
                "vague_id": vid,
                "is_canary": False,
                "maamar_id": inv_it["maamar_id"],
                "seg_index": inv_it["seg_index"],
                "shem_mishmuel_ref": sm_ref,
                "candidate_sefaria_ref": sel_ref,
                "ngram_overlap": compute_overlap(anc["exact_text"], verbatim_he),
                "payload_hash": phash,
            }
            real_entries.append((blind_payload, meta))

        # Build >= 12% of total items as topical negative Canary Decoys sampled across all classical DB categories
        n_canaries = max(4, math.ceil(0.15 * len(real_entries))) if real_entries else 0
        canary_pool = cur.execute(
            """
            SELECT sefaria_ref, he_text FROM segments
            WHERE sefaria_ref NOT LIKE 'Shem MiShmuel%'
              AND sefaria_ref NOT LIKE 'External:%'
              AND category IN ('tanach', 'bavli', 'midrash_aggadah', 'rishonim', 'zohar_kabbalah', 'maharal', 'chassidus_acharonim')
              AND word_count BETWEEN 25 AND 120
            ORDER BY sefaria_ref
            LIMIT 2500
            """
        ).fetchall()

    rng = random.Random(derive_run_seed(run_dir.name if run_dir else "default", "vague_blind"))
    shuffled_cands = list(canary_pool)
    rng.shuffle(shuffled_cands)

    canary_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
    source_sample = list(real_entries)
    rng.shuffle(source_sample)

    for src_payload, src_meta in source_sample:
        if len(canary_entries) >= n_canaries:
            break
        src_toks = norm_tokens(src_meta["shem_mishmuel_ref"] + " " + src_payload["shem_mishmuel_passage_he"])
        src_bi = {(src_toks[i], src_toks[i + 1]) for i in range(len(src_toks) - 1)}
        src_book = src_meta["candidate_sefaria_ref"].split(",")[0].split(" on ")[0]
        for cref, ctxt in shuffled_cands:
            cbook = cref.split(",")[0].split(" on ")[0]
            if cbook == src_book or cref == src_meta["candidate_sefaria_ref"]:
                continue
            ctoks = norm_tokens(ctxt)
            cbi = {(ctoks[i], ctoks[i + 1]) for i in range(len(ctoks) - 1)}
            # Require topical distance: zero shared bigrams, low overlap (< 0.15)
            if (src_bi & cbi) or compute_overlap(src_payload["shem_mishmuel_passage_he"], ctxt) >= 0.15:
                continue
            decoy_verb = center_excerpt(ctxt, set(), 420)
            phash = hashlib.sha256(
                f"{src_payload['shem_mishmuel_passage_he']}||{cref}||{decoy_verb}".encode()
            ).hexdigest()
            c_idx = len(canary_entries) + 1
            c_vid = f"canary-vag-{run_slug}-{c_idx:02d}" if run_slug else f"canary-vag-{c_idx:02d}"
            d_payload = {
                "blind_id": "",
                "connection_class": "citation",
                "shem_mishmuel_passage_he": src_payload["shem_mishmuel_passage_he"],
                "target_sefaria_ref": cref,
                "target_verbatim_he": decoy_verb,
            }
            d_meta = {
                "vague_id": c_vid,
                "is_canary": True,
                "maamar_id": src_meta["maamar_id"],
                "seg_index": src_meta["seg_index"],
                "shem_mishmuel_ref": src_meta["shem_mishmuel_ref"],
                "candidate_sefaria_ref": cref,
                "ngram_overlap": compute_overlap(src_payload["shem_mishmuel_passage_he"], decoy_verb),
                "payload_hash": phash,
            }
            canary_entries.append((d_payload, d_meta))
            shuffled_cands.remove((cref, ctxt))
            break

    combined = real_entries + canary_entries
    rng.shuffle(combined)

    final_packets: list[dict[str, Any]] = []
    blind_key_map: dict[str, dict[str, Any]] = {}
    for idx, (pl, meta) in enumerate(combined, 1):
        bid = f"vblind-{run_slug}-{idx:03d}" if run_slug else f"vblind-{idx:03d}"
        pl["blind_id"] = bid
        final_packets.append(pl)
        blind_key_map[bid] = meta

    batches = pack_batches(
        final_packets,
        target_bytes=MAX_BLIND_BATCH_BYTES,
        max_bytes=MAX_BLIND_TAIL_MERGE_BYTES,
        hard_cap_bytes=46_080,
        min_tail_items=4,
    )
    for idx, batch in enumerate(batches, 1):
        out_p = blind_batch_dir / f"blind_{idx:02d}.json"
        b_len = len(json.dumps(batch, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        gate(
            b_len <= 45_000,
            "select_and_prepare_vague_blind",
            "batch_too_large",
            f"{out_p} exceeded 45000 bytes ({b_len})",
        )
        atomic_write_json(out_p, batch, indent=None)
        print(f"  Wrote {out_p.name}: {len(batch)} items, {b_len:,} bytes")

    key_doc = {
        "total_items": len(final_packets),
        "real_count": len(real_entries),
        "canary_count": len(canary_entries),
        "authored_summary": {
            "total": len(shortlist_by_id),
            "sefaria_match": len(real_entries),
            "external_print": ext_cnt,
            "unresolved": unres_cnt,
        },
        "blind_items_meta": blind_key_map,
    }
    atomic_write_json(blind_key_path, key_doc)
    print(
        f"Built {len(batches)} blind batch(es): {len(real_entries)} real + {len(canary_entries)} canary decoys ({len(canary_entries) / max(1, len(final_packets)):.1%}) -> {blind_batch_dir}."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare vague-reference authoring & blind-verification batches")
    ap.add_argument("--run-dir", required=True, help="Run directory containing vague_candidates_shortlist.json")
    ap.add_argument("--prepare-author-batches", action="store_true")
    ap.add_argument("--build-blind-batches", action="store_true")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    if args.prepare_author_batches:
        return cmd_prepare_author_batches(run_dir)
    if args.build_blind_batches:
        return cmd_build_blind_batches(run_dir)
    ap.error("Specify --prepare-author-batches or --build-blind-batches")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
