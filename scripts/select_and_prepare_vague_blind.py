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
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SHORTLIST_PATH = ROOT / "local_db" / "vague_candidates_shortlist.json"
INVENTORY_PATH = ROOT / "local_db" / "vague_refs_inventory.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
MAAMAR_DIR = ROOT / "data" / "maamarim"

AUTHOR_BATCH_DIR = ROOT / "local_db" / "vague_author_batches"
AUTHORED_DIR = ROOT / "local_db" / "vague_authored"
BLIND_BATCH_DIR = ROOT / "local_db" / "vague_blind_batches"
BLIND_KEY_PATH = ROOT / "local_db" / "vague_blind_key.json"

MAX_AUTHOR_BATCH_BYTES = 32_000
MAX_BLIND_BATCH_BYTES = 35_000

NIKUD_RE = re.compile(r"[\u0591-\u05C7]")
HTML_RE = re.compile(r"<[^>]+>")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")

PINNED_REFS: dict[str, str] = {
    "vag-vayeshev-5672-01-03-052": "Sha'ar HaPesukim, Book of Ecclesiastes 8-9",
    "vag-chanukah-5671-01-04-001": "Sha'ar HaPesukim, Book of Ecclesiastes 8-9",
}


def strip_nikud(text: str) -> str:
    return NIKUD_RE.sub("", text or "")


def clean_he(text: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", str(text or ""))
    s = HTML_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&thinsp;", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_tokens(text: str) -> list[str]:
    s = strip_nikud(clean_he(text)).replace("־", " ")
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


def pack_json_batches(items: list[dict[str, Any]], max_bytes: int, wrapper_key: str | None = None) -> list[Any]:
    batches: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for it in items:
        candidate = cur + [it]
        payload = {wrapper_key: candidate} if wrapper_key else candidate
        size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if cur and size > max_bytes:
            batches.append(cur)
            cur = [it]
        else:
            cur = candidate
    if cur:
        batches.append(cur)
    if wrapper_key:
        return [{wrapper_key: b} for b in batches]
    return batches


def cmd_prepare_author_batches() -> int:
    shortlist_doc = json.loads(SHORTLIST_PATH.read_text(encoding="utf-8"))
    items = shortlist_doc["items"]

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    pin_cache: dict[str, tuple[str, str]] = {}
    for pref in set(PINNED_REFS.values()):
        row = cur.execute(
            "SELECT s.he_text, COALESCE(h.he_ref, '') FROM segments s LEFT JOIN seg_he_refs h ON s.sefaria_ref=h.sefaria_ref WHERE s.sefaria_ref=?",
            (pref,),
        ).fetchone()
        if row:
            pin_cache[pref] = (row[0], row[1] or "שער הפסוקים, ספר קהלת ח׳–ט׳")
    conn.close()

    AUTHOR_BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for old_f in AUTHOR_BATCH_DIR.glob("*.json"):
        old_f.unlink()

    compact_items: list[dict[str, Any]] = []
    for it in items:
        vid = it["vague_id"]
        cands_out: list[dict[str, Any]] = []

        pinned_ref = PINNED_REFS.get(vid)
        if pinned_ref and pinned_ref in pin_cache:
            ptxt, phref = pin_cache[pinned_ref]
            qtoks = set(norm_tokens(it["source_anchor"]["exact_text"]))
            cands_out.append({
                "sefaria_ref": pinned_ref,
                "he_ref": phref,
                "centered_excerpt_he": center_excerpt(ptxt, qtoks, 360),
            })

        for c in it["candidates"]:
            sref = c["sefaria_ref"]
            if pinned_ref and sref == pinned_ref:
                continue
            cands_out.append({
                "sefaria_ref": sref,
                "he_ref": strip_nikud(c.get("he_ref") or ""),
                "centered_excerpt_he": strip_nikud(c["centered_excerpt_he"])[:340],
            })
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

        compact_items.append({
            "vague_id": vid,
            "maamar_id": it["maamar_id"],
            "seg_index": it["seg_index"],
            "cue": strip_nikud(it["cue"]),
            "cue_family": it["cue_family"],
            "source_anchor_he": strip_nikud(it["source_anchor"]["exact_text"]),
            "context_he": ctx,
            "candidates": cands_out,
        })

    batches = pack_json_batches(compact_items, MAX_AUTHOR_BATCH_BYTES)
    for idx, batch in enumerate(batches, 1):
        out_p = AUTHOR_BATCH_DIR / f"vbatch_{idx:02d}.json"
        txt = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
        b_len = len(txt.encode("utf-8"))
        assert b_len <= MAX_AUTHOR_BATCH_BYTES, f"{out_p} exceeded {MAX_AUTHOR_BATCH_BYTES} bytes ({b_len})"
        out_p.write_text(txt, encoding="utf-8")
        print(f"  Wrote {out_p.name}: {len(batch)} items, {b_len:,} bytes")

    print(f"Prepared {len(batches)} author batch(es) covering {len(compact_items)} items.")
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


def cmd_build_blind_batches() -> int:
    shortlist_doc = json.loads(SHORTLIST_PATH.read_text(encoding="utf-8"))
    shortlist_by_id = {x["vague_id"]: x for x in shortlist_doc["items"]}
    valid_cands_by_id: dict[str, set[str]] = {}
    for vid, x in shortlist_by_id.items():
        cs = {c["sefaria_ref"] for c in x["candidates"]}
        if vid in PINNED_REFS:
            cs.add(PINNED_REFS[vid])
        valid_cands_by_id[vid] = cs

    authored: dict[str, dict[str, Any]] = {}
    for af in sorted(AUTHORED_DIR.glob("vauthored_*.json")):
        arr = json.loads(af.read_text(encoding="utf-8"))
        for row in arr:
            authored[row["vague_id"]] = row

    missing = [vid for vid in shortlist_by_id if vid not in authored]
    if missing:
        print(f"ERROR: Missing {len(missing)} authored items: {missing[:10]}")
        return 2

    conn = sqlite3.connect(str(DB_PATH))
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
        phash = hashlib.sha256(f"{passage_he}||{sel_ref}||{verbatim_he}".encode("utf-8")).hexdigest()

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

    # Build >= 12% of total items as topical negative Canary Decoys (never matching target claim)
    n_canaries = max(7, math.ceil(0.15 * len(real_entries))) if real_entries else 0
    canary_pool = cur.execute(
        """
        SELECT sefaria_ref, he_text FROM segments
        WHERE sefaria_ref NOT LIKE 'Shem MiShmuel%'
          AND word_count BETWEEN 25 AND 120
          AND (sefaria_ref LIKE 'Peri Tzadik, Chanukah%'
               OR sefaria_ref LIKE 'Peri Tzadik, Vayeshev%'
               OR sefaria_ref LIKE 'Ohev Yisrael%'
               OR sefaria_ref LIKE 'Pri Etz Chaim%'
               OR sefaria_ref LIKE 'Rashi on%'
               OR sefaria_ref LIKE 'Mishneh Torah%')
        ORDER BY sefaria_ref
        """
    ).fetchall()
    conn.close()

    rng = random.Random(20261128)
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
            phash = hashlib.sha256(f"{src_payload['shem_mishmuel_passage_he']}||{cref}||{decoy_verb}".encode("utf-8")).hexdigest()
            c_idx = len(canary_entries) + 1
            d_payload = {
                "blind_id": "",
                "connection_class": "citation",
                "shem_mishmuel_passage_he": src_payload["shem_mishmuel_passage_he"],
                "target_sefaria_ref": cref,
                "target_verbatim_he": decoy_verb,
            }
            d_meta = {
                "vague_id": f"canary-vag-{c_idx:02d}",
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

    BLIND_BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for old_f in BLIND_BATCH_DIR.glob("*.json"):
        old_f.unlink()

    final_packets: list[dict[str, Any]] = []
    blind_key_map: dict[str, dict[str, Any]] = {}
    for idx, (pl, meta) in enumerate(combined, 1):
        bid = f"vblind-{idx:03d}"
        pl["blind_id"] = bid
        final_packets.append(pl)
        blind_key_map[bid] = meta

    batches = pack_json_batches(final_packets, MAX_BLIND_BATCH_BYTES)
    for idx, batch in enumerate(batches, 1):
        out_p = BLIND_BATCH_DIR / f"blind_{idx:02d}.json"
        txt = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
        b_len = len(txt.encode("utf-8"))
        assert b_len <= MAX_BLIND_BATCH_BYTES, f"{out_p} exceeded {MAX_BLIND_BATCH_BYTES} bytes ({b_len})"
        out_p.write_text(txt, encoding="utf-8")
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
    BLIND_KEY_PATH.write_text(json.dumps(key_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Built {len(batches)} blind batch(es): {len(real_entries)} real + {len(canary_entries)} canary decoys ({len(canary_entries)/max(1,len(final_packets)):.1%}).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare vague-reference authoring & blind-verification batches")
    ap.add_argument("--prepare-author-batches", action="store_true")
    ap.add_argument("--build-blind-batches", action="store_true")
    args = ap.parse_args()
    if args.prepare_author_batches:
        return cmd_prepare_author_batches()
    if args.build_blind_batches:
        return cmd_build_blind_batches()
    ap.error("Specify --prepare-author-batches or --build-blind-batches")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
