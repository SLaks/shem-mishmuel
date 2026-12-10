"""Four-layer Rabbinic nikud repair and homograph disambiguation across all 96 shards."""

from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import nikud_aligner as na  # noqa: E402
from smlib import net as smnet  # noqa: E402
from smlib.blind import gate  # noqa: E402
from smlib.io import atomic_write_json, open_sqlite  # noqa: E402
from smlib.logging_utils import get_logger  # noqa: E402

log = get_logger("repair_nikud_and_homographs")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
CACHE_DIR = LOCAL_DB / "nakdan_ktivmale_cache"
BATCH_DIR = LOCAL_DB / "nikud_homograph_batches"
AUTHORED_DIR = LOCAL_DB / "nikud_homograph_authored"
OVERRIDES_PATH = LOCAL_DB / "rabbinic_nikud_overrides.json"
CONTEXTUAL_OVERRIDES_PATH = LOCAL_DB / "nikud_contextual_overrides.json"

DICTA_ENDPOINTS = list(na.DICTA_ENDPOINTS)

MAX_CHUNK_CHARS = 2400
MAX_BATCH_BYTES = 41500

# Modern doubled-letter spellings present in mavo/step_he context that disambiguate classical single-letter raw spellings
MODERN_DOUBLED_PAIRS: dict[str, list[str]] = {
    "שלוה": ["שלווה"],
    "בשלוה": ["בשלווה"],
    "השלוה": ["השלווה"],
    "ושלוה": ["ושלווה"],
    "לשלוה": ["לשלווה"],
    "משלוה": ["משלווה"],
    "כשלוה": ["כשלווה"],
    "שהשלוה": ["שהשלווה"],
    "פנוים": ["פנויים"],
    "ופנוים": ["ופנויים"],
    "הפנוים": ["הפנויים"],
    "שפנוים": ["שפנויים"],
    "ראוים": ["ראויים"],
    "וראוים": ["וראויים"],
    "הראוים": ["הראויים"],
    "תלוים": ["תלויים"],
    "ותלוים": ["ותלויים"],
    "מצוים": ["מצויים"],
    "ומצוים": ["ומצויים"],
    "מתאוים": ["מתאווים"],
    "ומתאוים": ["ומתאווים"],
    "המתאוים": ["המתאווים"],
    "חרבנו": ["חורבנו"],
    "מרוים": ["מרווים"],
    "מונים": ["מוניים"],
    "יון": ["יוון"],
    "ביון": ["ביוון"],
    "ליון": ["ליוון"],
    "מיון": ["מיוון"],
    "הפלסופים": ["הפילוסופים"],
    "פלסופים": ["פילוסופים"],
}


def strip_outer_punct(tok: str) -> tuple[str, str, str]:
    m = re.match(r"^([^א-ת\u05B0-\u05C7]*)(.+?)([^א-ת'\u05F3\u05B0-\u05C7]*)$", tok)
    if not m:
        return "", tok, ""
    return m.group(1), m.group(2), m.group(3)


def build_segment_hint(raw_text: str, context_hint_he: str) -> tuple[str, list[dict[str, Any]]]:
    """
    Tokenize raw_text into whitespace tokens and construct Layer 2 + geresh hint text
    using Option C mavo/step/gloss context and static Rabbinic homograph rules.
    Returns (hint_text, token_records) preserving exact 1-to-1 correspondence.
    """
    hint_words = {na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in context_hint_he.split()}
    raw_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw_text)]
    raw_stripped = [na.strip_nikud(t[2]).strip(na.PUNCT_TRIM) for t in raw_spans]

    pieces: list[str] = []
    records: list[dict[str, Any]] = []
    raw_cursor = 0
    hint_cursor = 0

    for idx, (rs, re_end, rtok) in enumerate(raw_spans):
        ws = raw_text[raw_cursor:rs]
        pieces.append(ws)
        hint_cursor += len(ws)
        raw_cursor = re_end

        lead, core, trail = strip_outer_punct(rtok)
        clean_core = na.strip_nikud(core)
        hint_tok = rtok
        is_geresh_exp = False
        hint_reason = ""

        # Geresh stem expansion
        g_hint, g_flag = na.expand_geresh_for_hint(rtok)
        if g_flag:
            hint_tok = g_hint
            is_geresh_exp = True
            hint_reason = "geresh"
        elif clean_core == "עול" and "עוול" in hint_words:
            # Exclude unambiguous yoke idioms
            nbrs = " ".join(raw_stripped[max(0, idx - 2) : min(len(raw_stripped), idx + 4)])
            if not any(y in nbrs for y in ("מלכות", "תורה", "יחוד", "גזירות", "הרשעים", "שיעבוד", "כשור", "מרימי")):
                hint_tok = f"{lead}עוול{trail}"
                hint_reason = "ctx_avel"
        elif clean_core in ("שלוה", "בשלוה") and any(
            k in raw_stripped[max(0, idx - 4) : idx + 4] for k in ("לישב", "בשלוה", "ואין", "והם")
        ):
            hint_tok = f"{lead}{'בשלווה' if clean_core == 'בשלוה' else 'שלווה'}{trail}"
            hint_reason = "static_shalvah"
        elif clean_core in MODERN_DOUBLED_PAIRS:
            for mod_cand in MODERN_DOUBLED_PAIRS[clean_core]:
                if mod_cand in hint_words or any(mod_cand == bw for bw in hint_words):
                    hint_tok = f"{lead}{mod_cand}{trail}"
                    hint_reason = "ctx_doubled"
                    break

        hs = hint_cursor
        pieces.append(hint_tok)
        hint_cursor += len(hint_tok)
        records.append(
            {
                "tok_idx": idx,
                "raw_start": rs,
                "raw_end": re_end,
                "raw_tok": rtok,
                "hint_start": hs,
                "hint_end": hint_cursor,
                "hint_tok": hint_tok,
                "is_geresh_exp": is_geresh_exp,
                "hint_reason": hint_reason,
            }
        )

    pieces.append(raw_text[raw_cursor:])
    return "".join(pieces), records


def post_dicta(endpoint: str, text: str, retries: int = 3, addmorph: bool = True) -> list[dict[str, Any]]:
    body = {
        "task": "nakdan",
        "genre": "rabbinic",
        "data": text,
        "addmorph": addmorph,
        "keepqq": True,
        "keepktivmale": True,
        "keepmetagim": False,
    }
    res = smnet.http_post_json(
        endpoint,
        body,
        headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuel/1.0"},
        max_retries=retries,
        timeout=30,
    )
    if res.ok and isinstance(res.data, list):
        return res.data
    raise RuntimeError(f"Dicta API failed on {endpoint}: status={res.status} err={res.error}")


def pick_working_endpoint() -> str:
    for ep in DICTA_ENDPOINTS:
        try:
            res = post_dicta(ep, "וישב יעקב", retries=2)
            if res:
                print(f"[Nakdan] Active endpoint: {ep}")
                return ep
        except Exception as e:
            log.debug("Dicta endpoint probe %s failed: %s", ep, e)
            continue
    raise RuntimeError("No working Dicta Nakdan endpoint reachable.")


def _decode_dicta_analyses(word_with_pipes: str, analyses: Any) -> dict[str, str]:
    """Decode Dicta addmorph `[mask_str, lemma, flag]` entries into compact POS/morph metadata."""
    meta: dict[str, str] = {}
    pipe_cnt = word_with_pipes.count("|")
    if not isinstance(analyses, list) or not analyses:
        if pipe_cnt > 0:
            meta["prefixes"] = str(pipe_cnt)
        return meta

    pos_tags: list[str] = []
    extra_tags: list[str] = []
    max_pref = pipe_cnt
    lemma = ""
    for entry in analyses[:4]:
        if not isinstance(entry, (list, tuple)) or not entry:
            continue
        if not lemma and len(entry) > 1 and entry[1]:
            lemma = str(entry[1])
        m_str = str(entry[0])
        if not m_str.isdigit():
            continue
        mask = int(m_str)
        # Prefix bits reside in the low 12 bits (e.g. 0x02=ו, 0x04=ה, 0x10=ה, 0x40=ב/כ/ל/מ, 0x100=ש)
        pref_bits = bin(mask & 0x3FF).count("1")
        if pref_bits > max_pref:
            max_pref = pref_bits
        if pref_bits > 0:
            extra_tags.append("PREP")

        pos_nib = (mask >> 16) & 0xF
        gen_num = (mask >> 20) & 0xFF
        binyan_top = (mask >> 40) & 0xFFFFFF

        if pos_nib in (0xD, 0xA):
            pos_tags.append("VERB")
        elif pos_nib == 0x1:
            if binyan_top and (mask & 0xFFFF000000000000) in (
                0x2000000000000,
                0x8000000000000,
                0x18000000000000,
                0x28000000000000,
                0x38000000000000,
            ):
                pos_tags.extend(["VERB", "PTCP"])
            else:
                pos_tags.append("ADJ")
        elif pos_nib == 0x6:
            pos_tags.append("NOUN")
        elif pos_nib == 0x7:
            pos_tags.append("NUM")

        if gen_num == 0x42:
            extra_tags.append("FEM_PL")
        elif gen_num == 0x41:
            extra_tags.append("FEM_SG")
        elif gen_num in (0x21, 0x26):
            extra_tags.append("MASC_SG")

        if pos_nib in (0x6, 0x7) and ((mask >> 48) & 0xFF00) in (0x6400, 0x6500):
            extra_tags.append("POSS")

    dedup_pos = ",".join(dict.fromkeys(pos_tags)) if pos_tags else ""
    dedup_morph = ",".join(dict.fromkeys(pos_tags + extra_tags))
    if dedup_pos:
        meta["pos"] = dedup_pos
    if dedup_morph:
        meta["morph"] = dedup_morph
    if max_pref > 0:
        meta["prefixes"] = str(max_pref)
    if lemma:
        meta["lex"] = lemma
    return meta


def _extract_opt_and_morph(raw_o: Any, span_item: dict[str, Any] | None = None) -> tuple[str, dict[str, str]]:
    """Extract pointed string and optional Dicta morph/pos/lex metadata from an option entry."""
    meta: dict[str, str] = {}
    if isinstance(raw_o, dict):
        o_str = str(raw_o.get("w") or raw_o.get("word") or raw_o.get("nikud") or "")
        for k_src, k_dst in (
            ("morph", "morph"),
            ("pos", "pos"),
            ("tag", "morph"),
            ("lex", "lex"),
            ("lemma", "lex"),
            ("prefixes", "prefixes"),
        ):
            val = raw_o.get(k_src)
            if val:
                meta[k_dst] = str(val)
        return o_str, meta
    if isinstance(raw_o, (list, tuple)):
        o_str = str(raw_o[0]) if raw_o else ""
        if len(raw_o) > 1 and raw_o[1]:
            if isinstance(raw_o[1], list):
                return o_str, _decode_dicta_analyses(o_str, raw_o[1])
            meta["morph"] = str(raw_o[1])
        if len(raw_o) > 2 and raw_o[2]:
            meta["lex"] = str(raw_o[2])
        return o_str, meta
    if span_item:
        for k_src in ("morph", "pos", "prefixes", "lex"):
            if span_item.get(k_src):
                meta[k_src] = str(span_item[k_src])
    return str(raw_o), meta


def map_dicta_to_records_with_morph(
    hint_text: str,
    records: list[dict[str, Any]],
    dicta_res: list[dict[str, Any]],
) -> tuple[list[list[str]], list[list[dict[str, str]]]]:
    """Align Dicta response tokens by whitespace-group consonant matching back onto each hint record."""
    groups: list[list[dict[str, Any]]] = []
    cur_g: list[dict[str, Any]] = []
    for it in dicta_res:
        if not isinstance(it, dict):
            continue
        w = it.get("word", "")
        if not w:
            continue
        if w.strip() == "":
            if cur_g:
                groups.append(cur_g)
                cur_g = []
        elif any(ch.isspace() for ch in w):
            parts = re.split(r"(\s+)", w)
            for p in parts:
                if not p:
                    continue
                if p.strip() == "":
                    if cur_g:
                        groups.append(cur_g)
                        cur_g = []
                else:
                    sub_it = dict(it)
                    sub_it["word"] = p
                    cur_g.append(sub_it)
        else:
            cur_g.append(it)
    if cur_g:
        groups.append(cur_g)

    r_strs = [na.strip_nikud(r["hint_tok"]) for r in records]
    g_strs = [na.strip_nikud("".join(it.get("word", "") for it in g)) for g in groups]

    aligned_groups: list[list[dict[str, Any]]] = [[] for _ in records]
    if g_strs == r_strs:
        aligned_groups = groups
    else:
        sm = difflib.SequenceMatcher(None, r_strs, g_strs, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    aligned_groups[i1 + k] = groups[j1 + k]
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    aligned_groups[i1 + k] = groups[j1 + k]

    all_tok_opts: list[list[str]] = []
    all_tok_morph: list[list[dict[str, str]]] = []
    for rec, span_items in zip(records, aligned_groups, strict=True):
        if na.should_skip_token_nikud(rec["raw_tok"]) or not span_items:
            all_tok_opts.append([])
            all_tok_morph.append([])
            continue

        opt_indices = [k for k, it in enumerate(span_items) if not it.get("sep") and it.get("options")]
        if len(opt_indices) != 1:
            raw_candidates: list[tuple[str, dict[str, str]]] = []
            if opt_indices:
                primary_k = max(opt_indices, key=lambda k: len(span_items[k].get("word", "")))
                p_opts = span_items[primary_k].get("options", [])
                for raw_o in p_opts[:6]:
                    o_str, m_meta = _extract_opt_and_morph(raw_o, span_items[primary_k])
                    parts = []
                    for k, it in enumerate(span_items):
                        if k == primary_k:
                            parts.append(na.clean_dicta_option(o_str))
                        elif not it.get("sep") and it.get("options"):
                            top_o, _ = _extract_opt_and_morph(it["options"][0], it)
                            parts.append(na.clean_dicta_option(top_o))
                        else:
                            parts.append(it.get("word", ""))
                    raw_candidates.append(("".join(parts), m_meta))
            projected: list[str] = []
            proj_morph: list[dict[str, str]] = []
            for cand, m_meta in raw_candidates:
                out = (
                    na.retruncate_pointed_geresh(rec["raw_tok"], cand)
                    if rec["is_geresh_exp"]
                    else na.project_nikud_onto_raw(rec["raw_tok"], cand)
                )
                if out and out not in projected:
                    projected.append(out)
                    proj_morph.append(m_meta)
            all_tok_opts.append(projected)
            all_tok_morph.append(proj_morph)
            continue

        k_idx = opt_indices[0]
        raw_opts = span_items[k_idx].get("options", [])
        projected = []
        proj_morph = []
        for raw_o in raw_opts[:6]:
            o_str, m_meta = _extract_opt_and_morph(raw_o, span_items[k_idx])
            full_cand = "".join(
                na.clean_dicta_option(o_str) if k == k_idx else it.get("word", "") for k, it in enumerate(span_items)
            )
            out = (
                na.retruncate_pointed_geresh(rec["raw_tok"], full_cand)
                if rec["is_geresh_exp"]
                else na.project_nikud_onto_raw(rec["raw_tok"], full_cand)
            )
            if out and out not in projected:
                projected.append(out)
                proj_morph.append(m_meta)
        all_tok_opts.append(projected)
        all_tok_morph.append(proj_morph)

    return all_tok_opts, all_tok_morph


def map_dicta_to_records(
    hint_text: str, records: list[dict[str, Any]], dicta_res: list[dict[str, Any]]
) -> list[list[str]]:
    """Backward-compatible wrapper returning aligned candidate option strings per record."""
    opts, _ = map_dicta_to_records_with_morph(hint_text, records, dicta_res)
    return opts


def cmd_fetch_dicta(limit: int = 0, refresh_morph: bool = False) -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    endpoint = pick_working_endpoint()
    shard_files = sorted(SHARDS_DIR.rglob("*.json"))
    if limit > 0:
        shard_files = shard_files[:limit]

    todo: list[tuple[Path, dict[str, Any]]] = []
    for sp in shard_files:
        doc = json.loads(sp.read_text(encoding="utf-8"))
        cpath = CACHE_DIR / f"{doc['maamar_id']}.json"
        if not cpath.exists():
            todo.append((cpath, doc))
        elif refresh_morph:
            try:
                old = json.loads(cpath.read_text(encoding="utf-8"))
                if int(old.get("schema_version", 1)) < 2:
                    todo.append((cpath, doc))
            except Exception:
                todo.append((cpath, doc))

    print(f"Dicta fetch: {len(shard_files)} shards total, {len(todo)} to fetch (refresh_morph={refresh_morph}).")
    if not todo:
        return 0

    def process_maamar(item: tuple[Path, dict[str, Any]]) -> tuple[str, int]:
        cpath, doc = item
        mid = doc["maamar_id"]
        seg_payloads: list[tuple[int, str, list[dict[str, Any]]]] = []
        mavo_txt = " ".join(
            [
                doc.get("mavo", {}).get("summary_he", ""),
                doc.get("mavo", {}).get("core_yesod", {}).get("statement_he", ""),
                doc.get("mavo", {}).get("avodah_takeaway_he", ""),
                " ".join(k.get("question_he", "") for k in doc.get("mavo", {}).get("kushyos", [])),
            ]
        )
        for seg in doc["segments"]:
            sub_steps = " ".join(sb.get("step_he", "") for sb in (seg.get("editorial") or {}).get("sub_segments", []))
            gl_txt = " ".join(g.get("gloss_he", "") for g in seg.get("glosses_he", []))
            ctx_h = " ".join(x for x in (seg.get("step_he", ""), sub_steps, gl_txt, mavo_txt) if x)
            htxt, recs = build_segment_hint(seg["source_raw"], ctx_h)
            seg_payloads.append((seg["seg_index"], htxt, recs))

        seg_results: dict[str, Any] = {}
        chunks: list[list[tuple[int, str, list[dict[str, Any]]]]] = []
        cur: list[tuple[int, str, list[dict[str, Any]]]] = []
        cur_len = 0
        for sp_it in seg_payloads:
            add_len = len(sp_it[1]) + 2
            if cur and cur_len + add_len > MAX_CHUNK_CHARS:
                chunks.append(cur)
                cur = [sp_it]
                cur_len = len(sp_it[1])
            else:
                cur.append(sp_it)
                cur_len += add_len
        if cur:
            chunks.append(cur)

        total_toks = 0
        for ch in chunks:
            sep = "\n\n"
            batch_text = sep.join(x[1] for x in ch)
            batch_mapped_ok = False
            try:
                d_res = post_dicta(endpoint, batch_text, addmorph=True)
                flat_recs: list[dict[str, Any]] = []
                seg_slices: list[tuple[int, int, int, list[dict[str, Any]]]] = []
                for s_idx, _htxt, recs in ch:
                    st_i = len(flat_recs)
                    flat_recs.extend(recs)
                    seg_slices.append((s_idx, st_i, len(flat_recs), recs))
                chunk_opts, chunk_morph = map_dicta_to_records_with_morph(batch_text, flat_recs, d_res)
                for s_idx, st_i, en_i, recs in seg_slices:
                    seg_opts = chunk_opts[st_i:en_i]
                    seg_morph = chunk_morph[st_i:en_i]
                    seg_results[str(s_idx)] = {
                        "raw_toks": [r["raw_tok"] for r in recs],
                        "opts": seg_opts,
                        "morph": seg_morph,
                    }
                    total_toks += len(seg_opts)
                batch_mapped_ok = True
            except Exception:
                batch_mapped_ok = False

            if not batch_mapped_ok:
                for s_idx, _htxt, recs in ch:
                    d_res = post_dicta(endpoint, htxt, addmorph=True)
                    opts, morph = map_dicta_to_records_with_morph(htxt, recs, d_res)
                    seg_results[str(s_idx)] = {"raw_toks": [r["raw_tok"] for r in recs], "opts": opts, "morph": morph}
                    total_toks += len(opts)

        atomic_write_json(cpath, {"maamar_id": mid, "schema_version": 2, "segments": seg_results}, indent=None)
        return mid, total_toks

    done_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for mid, tcnt in pool.map(process_maamar, todo):
            done_cnt += 1
            if done_cnt % 16 == 0 or done_cnt == len(todo):
                print(f"  Cached {done_cnt}/{len(todo)}: {mid} ({tcnt} tokens)")
    return 0


# ----------------- Layers 1-3 Deterministic Resolution -----------------


def norm_match_key(tok: str) -> str:
    s = na.strip_nikud(tok).strip(na.PUNCT_TRIM)
    if len(s) >= 3:
        s = s[0] + s[1:].replace("ו", "").replace("י", "")
    return s


def _strip_single_proclitic_key(tok: str) -> str:
    s = na.strip_nikud(tok).strip(na.PUNCT_TRIM)
    if len(s) >= 4 and s[0] in "שולבכמהד":
        s = s[1:]
    if len(s) >= 3:
        s = s[0] + s[1:].replace("ו", "").replace("י", "")
    return s


_OVERLAY_STOPWORDS = {"את", "על", "אל", "כל", "כי", "לא", "הוא", "היא", "הם", "אשר", "של", "מן", "גם", "אם", "או"}


def _fetch_citation_source_text(
    cit: dict[str, Any],
    sqlite_cur: sqlite3.Cursor | None,
) -> str:
    """Fetch canonical vocalized Hebrew text for a verified citation (single ref, range, or external)."""
    sref = re.sub(r"\s+(\d+)$", r":\1", (cit.get("sefaria_ref") or "").strip())
    if not sref:
        return ""
    prov = cit.get("source_provider") or "sefaria"
    if sqlite_cur is None:
        ex_c = cit.get("canonical_excerpt_he") or ""
        return ex_c if na.has_vowel(ex_c) else ""

    if prov != "sefaria":
        try:
            erow = sqlite_cur.execute("SELECT he_text FROM external_segments WHERE ext_ref=?", (sref,)).fetchone()
            if erow and erow[0] and na.has_vowel(erow[0]):
                return erow[0]
        except sqlite3.Error:
            pass
        ex_c = cit.get("canonical_excerpt_he") or ""
        return ex_c if na.has_vowel(ex_c) else ""

    try:
        row = sqlite_cur.execute("SELECT he_text FROM segments WHERE sefaria_ref=?", (sref,)).fetchone()
        if row and row[0]:
            return row[0]

        # Stitch simple verse/halacha ranges like "Genesis 37:2-3"
        m_rng = re.match(r"^(.+:?)(\d+)-(\d+)$", sref)
        if m_rng:
            base_p, s_i, e_i = m_rng.group(1), int(m_rng.group(2)), int(m_rng.group(3))
            if 0 <= e_i - s_i <= 12:
                parts = []
                for k in range(s_i, e_i + 1):
                    r2 = sqlite_cur.execute(
                        "SELECT he_text FROM segments WHERE sefaria_ref=?", (f"{base_p}{k}",)
                    ).fetchone()
                    if r2 and r2[0]:
                        parts.append(r2[0])
                if parts:
                    return " ".join(parts)
    except sqlite3.Error:
        pass

    ex_c = cit.get("canonical_excerpt_he") or ""
    return ex_c if na.has_vowel(ex_c) else ""


def _align_anchor_to_sefaria(
    anchor_indices: list[int],
    tok_spans: list[tuple[int, int, str]],
    sef_toks: list[str],
    is_tanach: bool,
) -> list[tuple[int, str]]:
    """
    Align anchor token indices onto vocalized Sefaria tokens using IDF-weighted windowing
    and shortest-gap monotonic DP (with 1-word Tanach & single-proclitic stem fallback).
    """
    sef_keys = [norm_match_key(w) for w in sef_toks]
    sef_roots = [_strip_single_proclitic_key(w) for w in sef_toks]
    raw_toks = [tok_spans[idx][2] for idx in anchor_indices]
    raw_keys = [norm_match_key(t) for t in raw_toks]
    raw_roots = [_strip_single_proclitic_key(t) for t in raw_toks]

    if len(anchor_indices) == 1:
        if not is_tanach or not raw_keys[0]:
            return []
        rk, rr = raw_keys[0], raw_roots[0]
        hits = [st for st, sk in zip(sef_toks, sef_keys, strict=True) if sk == rk]
        if not hits and len(na.strip_nikud(raw_toks[0]).strip(na.PUNCT_TRIM)) >= 4:
            hits = [st for st, sr in zip(sef_toks, sef_roots, strict=True) if sr == rr]
        if not hits:
            return []
        cands: list[str] = []
        for st in hits:
            proj = na.project_nikud_onto_raw(raw_toks[0], st) or na.project_proclitic_root_nikud(raw_toks[0], st)
            if proj:
                cands.append(proj)
        uniq = set(cands)
        if len(uniq) == 1:
            return [(anchor_indices[0], hits[0])]
        return []

    if len(sef_toks) < 2:
        return []

    # Frequency weights over Sefaria tokens so content words dominate stopwords
    freq: dict[str, int] = defaultdict(int)
    for sk in sef_keys:
        freq[sk] += 1
    k_weights: dict[str, float] = {}
    for rk, rt in zip(raw_keys, raw_toks, strict=True):
        cons = na.strip_nikud(rt).strip(na.PUNCT_TRIM)
        if cons in _OVERLAY_STOPWORDS or len(cons) <= 2:
            k_weights[rk] = 0.15
        else:
            k_weights[rk] = 1.0 / (1.0 + 0.45 * max(0, freq.get(rk, 1) - 1))

    # Locate best contiguous window via weighted unigram + ordered bigram hits
    r_bigrams = {(raw_keys[i], raw_keys[i + 1]) for i in range(len(raw_keys) - 1) if raw_keys[i] and raw_keys[i + 1]}
    r_set = {k for k in raw_keys if k}
    win_len = min(len(sef_keys), max(len(raw_keys) + 12, int(len(raw_keys) * 1.4) + 4))
    best_st = 0
    best_win_sc = -1.0
    step = 1 if len(sef_keys) <= 220 else 3
    for st in range(0, max(1, len(sef_keys) - 1), step):
        w_sl = sef_keys[st : st + win_len]
        seen_k = set(w_sl) & r_set
        uni_sc = sum(k_weights.get(k, 0.4) for k in seen_k)
        bi_sc = sum(2.5 for i in range(len(w_sl) - 1) if (w_sl[i], w_sl[i + 1]) in r_bigrams)
        tot = uni_sc + bi_sc
        if tot > best_win_sc:
            best_win_sc = tot
            best_st = st

    if best_win_sc < 0.8:
        return []

    w_end = min(len(sef_toks), best_st + win_len + 8)
    sub_sef = sef_toks[best_st:w_end]
    sub_keys = sef_keys[best_st:w_end]
    sub_roots = sef_roots[best_st:w_end]

    # Shortest-gap monotonic alignment DP across anchor_indices x sub_sef
    A, B = len(anchor_indices), len(sub_sef)
    best_pairs_by_end: dict[tuple[int, int], tuple[float, list[tuple[int, int]]]] = {}
    for a in range(A):
        rk, rr = raw_keys[a], raw_roots[a]
        if not rk:
            continue
        w_val = k_weights.get(rk, 0.5)
        for b in range(B):
            exact_hit = sub_keys[b] == rk
            root_hit = (not exact_hit) and (
                (
                    len(na.strip_nikud(raw_toks[a]).strip(na.PUNCT_TRIM)) >= 4
                    and (sub_roots[b] == rr or sub_keys[b] == rr)
                )
                or (len(na.strip_nikud(sub_sef[b]).strip(na.PUNCT_TRIM)) >= 4 and sub_roots[b] == rk)
            )
            if not (exact_hit or root_hit):
                continue
            local_sc = (2.0 + w_val) if exact_hit else (1.1 + 0.5 * w_val)
            best_sc = local_sc
            best_chain: list[tuple[int, int]] = [(a, b)]
            for (pa, pb), (psc, pchain) in best_pairs_by_end.items():
                if pa >= a or pb >= b or (b - pb) > 12 or (a - pa) > 5:
                    continue
                adj_bonus = 1.8 if (b - pb == 1 and a - pa == 1) else (-0.25 * (b - pb - 1) - 0.15 * (a - pa - 1))
                cand_sc = psc + local_sc + adj_bonus
                if cand_sc > best_sc:
                    best_sc = cand_sc
                    best_chain = pchain + [(a, b)]
            best_pairs_by_end[(a, b)] = (best_sc, best_chain)

    if not best_pairs_by_end:
        return []
    top_sc, top_chain = max(best_pairs_by_end.values(), key=lambda x: x[0])
    if len(top_chain) < 2 and top_sc < 3.0:
        return []
    return [(anchor_indices[a], sub_sef[b]) for a, b in top_chain]


def overlay_sefaria_citations(
    doc: dict[str, Any],
    seg: dict[str, Any],
    tok_spans: list[tuple[int, int, str]],
    sqlite_cur: sqlite3.Cursor,
    cur_choices: list[str],
    layer_tags: list[str],
) -> None:
    """Layer 3: overlay pointed Sefaria words inside verified citations[].source_anchor and extra_anchors."""
    s_idx = seg["seg_index"]
    cits = [
        c
        for c in doc.get("citations", [])
        if c["seg_index"] == s_idx and c["verification"]["status"] != "unconfirmed_marked_circle"
    ]
    if not cits:
        return

    # Apply outer/non-Tanach citations first, then exact Tanach verses on top so Masoretic vowels win
    cits_ordered = sorted(cits, key=lambda c: 1 if c.get("category") == "tanach" else 0)

    for cit in cits_ordered:
        raw_source = _fetch_citation_source_text(cit, sqlite_cur)
        if not raw_source:
            continue
        sef_text = na.clean_sefaria_for_alignment(raw_source)
        sef_toks = [t for t in sef_text.split() if na.has_vowel(t)]
        if not sef_toks:
            continue

        is_tan = cit.get("category") == "tanach"
        for anc in [cit["source_anchor"]] + list(cit.get("extra_anchors") or []):
            cs = int(anc["char_start"])
            ce = int(anc["char_end"])
            anchor_indices = [
                idx
                for idx, (ts, te, rtok) in enumerate(tok_spans)
                if te > cs and ts < ce and not na.should_skip_token_nikud(rtok)
            ]
            if not anchor_indices:
                continue
            matched_pairs = _align_anchor_to_sefaria(anchor_indices, tok_spans, sef_toks, is_tanach=is_tan)
            for idx, st in matched_pairs:
                rtok = tok_spans[idx][2]
                proj = na.project_nikud_onto_raw(rtok, st)
                if proj is None:
                    proj = na.project_proclitic_root_nikud(rtok, st)
                if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                    cur_choices[idx] = proj
                    layer_tags[idx] = "sefaria_overlay"


_HAYNU_PAST_1PL_CUES = {
    "אנו",
    "אנחנו",
    "לשעבר",
    "עבדים",
    "במצרים",
    "שם",
    "כחולמים",
    "בעינינו",
    "חיים",
    "עומדים",
    "שהיינו",
}
_MADAI_CUES = {"בבל", "יון", "פרס", "מלכות", "מלכיות", "אחשורוש", "אדום", "גליות", "גלות", "לעז", "לגע", "לשפד"}
_VASHTI_CUES = {"אחשורוש", "המלך", "סעודת", "משתה", "מלכה", "המלכה", "ומעשה", "בסעודת"}
_CHAYOS_ANIMAL_CUES = {
    "בהמה",
    "בהמות",
    "עוף",
    "עופות",
    "צורת",
    "פני",
    "אריה",
    "שור",
    "נשר",
    "ארבע",
    "ארבעה",
    "מרכבה",
    "אופנים",
    "שרפים",
    "חית",
    "שדה",
    "רעות",
    "טמאות",
    "טהורות",
    "מלאכים",
    "יחזקאל",
    "כסא",
}
_CHAYOS_AMBIG_CUES = {"קדושות", "עליונות", "פנימיות", "תחתונות"}
_CHIYUS_PROCLITICS: dict[str, str] = {
    "חיות": "חִיּוּת",
    "וחיות": "וְחִיּוּת",
    "בחיות": "בְּחִיּוּת",
    "לחיות": "לְחִיּוּת",
    "מחיות": "מֵחִיּוּת",
    "החיות": "הַחִיּוּת",
    "שחיות": "שֶׁחִיּוּת",
    "דחיות": "דְּחִיּוּת",
    "כחיות": "כְּחִיּוּת",
    "ובחיות": "וּבְחִיּוּת",
    "ולחיות": "וּלְחִיּוּת",
    "ומהחיות": "וּמֵהַחִיּוּת",
    "מהחיות": "מֵהַחִיּוּת",
    "שהחיות": "שֶׁהַחִיּוּת",
}


def apply_collocation_guardrails(
    raw_words: list[str],
    all_opts: list[list[str]],
    choices: list[str],
    layer_tags: list[str],
) -> None:
    """Layer 3: deterministic collocation rules, Tanach/Chazal harmonizer & Chassidic register lexicon."""
    stripped = [na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in raw_words]
    n = len(raw_words)

    for i in range(n):
        w = stripped[i]
        rtok = raw_words[i]
        lead, core, trail = strip_outer_punct(rtok)
        opts = all_opts[i]
        if layer_tags[i] == "skip":
            continue

        # Fix patach חַיּוּת -> חִיּוּת everywhere
        if "\u05d7\u05b7\u05d9\u05bc\u05d5\u05bc" in choices[i] or "\u05d7\u05b7\u05d9\u05d5\u05bc" in choices[i]:
            choices[i] = choices[i].replace("\u05d7\u05b7", "\u05d7\u05b4")
            layer_tags[i] = "colloc_chiyus"

        # 0a. Chassidic register חיות -> חִיּוּת except animal/ambiguous contexts
        if w in _CHIYUS_PROCLITICS and layer_tags[i] != "sefaria_overlay":
            nbrs = set(stripped[max(0, i - 4) : min(n, i + 5)])
            if nbrs & _CHAYOS_ANIMAL_CUES:
                if "חַיּ" in choices[i]:
                    layer_tags[i] = "colloc_chayos_animal"
            elif nbrs & _CHAYOS_AMBIG_CUES:
                pass  # Leave for Layer 4 morph sieve
            elif "ליצן" not in nbrs:
                choices[i] = f"{lead}{_CHIYUS_PROCLITICS[w]}{trail}"
                layer_tags[i] = "colloc_chiyus"
            continue

        # 0b. Cross-Corpus Tanach / Chazal / Maharal Phrase Harmonizer
        if w == "דבתם":
            choices[i] = f"{lead}דִּבָּתָם{trail}"
            layer_tags[i] = "colloc_dibas"
            if i + 1 < n and stripped[i + 1] == "רעה":
                rl, _, rt2 = strip_outer_punct(raw_words[i + 1])
                choices[i + 1] = f"{rl}רָעָה{rt2}"
                layer_tags[i + 1] = "colloc_dibas"
            continue

        if w == "ויקנהו" and i + 1 < n and stripped[i + 1] == "פוטיפר":
            choices[i] = f"{lead}וַיִּקְנֵהוּ{trail}"
            layer_tags[i] = "colloc_vayikneihu"
            continue

        if w == "וינפש":
            nbrs = set(stripped[max(0, i - 6) : min(n, i + 6)])
            if nbrs & {"שבת", "בשבת", "השבת", "וישבות", "ששת", "ימים", "וביום", "השביעי"}:
                choices[i] = f"{lead}וַיִּנָּפַשׁ{trail}"
                layer_tags[i] = "colloc_vayinafash"
                continue

        if w == "ונפזר":
            nbrs = stripped[max(0, i - 2) : min(n, i + 3)]
            if "בואו" in nbrs or "עצמינו" in nbrs or "עצמנו" in nbrs:
                choices[i] = f"{lead}וּנְפַזֵּר{trail}"
                layer_tags[i] = "colloc_unefazer"
                continue

        if w == "מדי":
            nbrs = {
                na.strip_nikud(x).replace('"', "").replace("'", "") for x in stripped[max(0, i - 8) : min(n, i + 9)]
            }
            if nbrs & _MADAI_CUES:
                choices[i] = f"{lead}מָדַי{trail}"
                layer_tags[i] = "colloc_madai"
                continue

        if w == "ושתי":
            nbrs = set(stripped[max(0, i - 6) : min(n, i + 6)])
            if nbrs & _VASHTI_CUES:
                choices[i] = f"{lead}וַשְׁתִּי{trail}"
                layer_tags[i] = "colloc_vashti"
                continue

        if w in ("היינו", "והיינו"):
            nbrs = set(stripped[max(0, i - 3) : min(n, i + 4)])
            if not (nbrs & _HAYNU_PAST_1PL_CUES):
                choices[i] = f"{lead}{'וְהַיְינוּ' if w == 'והיינו' else 'הַיְינוּ'}{trail}"
                layer_tags[i] = "colloc_haynu"
                continue

        _echad_verb_map = {
            "לאחד": "לְאַחֵד",
            "ולאחד": "וּלְאַחֵד",
            "שלאחד": "שֶׁלְּאַחֵד",
            "מאחד": "מְאַחֵד",
            "ומאחד": "וּמְאַחֵד",
            "שמאחד": "שֶׁמְּאַחֵד",
            "המאחד": "הַמְאַחֵד",
        }
        if w in _echad_verb_map and i + 1 < n and stripped[i + 1] in ("את", "אותו", "אותם", "אותן", "אותנו"):
            choices[i] = f"{lead}{_echad_verb_map[w]}{trail}"
            layer_tags[i] = "colloc_echad_verb"
            continue

        # 1. שלוה -> always שַׁלְוָה family (never שֶׁלָּוָה / בְּשֶׁלָּוָה)
        if w in ("שלוה", "בשלוה", "השלוה", "ושלוה", "לשלוה", "משלוה", "כשלוה", "שהשלוה"):
            shalva_opt = next((o for o in opts if "שַׁלְוָ" in o or "שַּׁלְוָ" in o), None)
            if shalva_opt:
                choices[i] = shalva_opt
                layer_tags[i] = "colloc_shalva"
            else:
                fb_map = {
                    "שלוה": "שַׁלְוָה",
                    "בשלוה": "בְּשַׁלְוָה",
                    "השלוה": "הַשַּׁלְוָה",
                    "ושלוה": "וְשַׁלְוָה",
                    "לשלוה": "לְשַׁלְוָה",
                    "משלוה": "מִשַּׁלְוָה",
                    "כשלוה": "כְּשַׁלְוָה",
                    "שהשלוה": "שֶׁהַשַּׁלְוָה",
                }
                choices[i] = f"{lead}{fb_map[w]}{trail}"
                layer_tags[i] = "colloc_shalva"
            continue

        # 2. חושך -> always חוֹשֶׁךְ with shin dot (\u05C1), never חוֹשֵׂךְ with sin dot (\u05C2)
        if w in ("חושך", "החושך", "וחושך", "בחושך", "דחושך", "שחושך", "מהחושך", "והחושך"):
            if "\u05e9\u05c2" in choices[i] or not na.has_vowel(choices[i]):
                shin_opt = next((o for o in opts if "\u05e9\u05c1" in o and "הׇ" not in o), None)
                if shin_opt:
                    choices[i] = shin_opt
                else:
                    hs_map = {
                        "חושך": "חוֹשֶׁךְ",
                        "החושך": "הַחוֹשֶׁךְ",
                        "וחושך": "וְחוֹשֶׁךְ",
                        "בחושך": "בַּחוֹשֶׁךְ",
                        "דחושך": "דְּחוֹשֶׁךְ",
                        "שחושך": "שֶׁחוֹשֶׁךְ",
                        "מהחושך": "מֵהַחוֹשֶׁךְ",
                        "והחושך": "וְהַחוֹשֶׁךְ",
                    }
                    choices[i] = f"{lead}{hs_map[w]}{trail}"
                layer_tags[i] = "colloc_choshech"
            continue

        # 2b. יונים / יוונים -> always Greeks (יְוָנִים), never doves (יוֹנִים)
        if w in (
            "יונים",
            "היונים",
            "ביונים",
            "ליונים",
            "מהיונים",
            "והיונים",
            "שהיונים",
            "דיונים",
            "להיונים",
            "יוונים",
            "היוונים",
            "ביוונים",
            "ליוונים",
            "מהיוונים",
            "והיוונים",
            "שהיוונים",
            "דיוונים",
            "להיוונים",
        ):
            yv_opt = next((o for o in opts if "יְוָ" in o or "יְּוָ" in o), None)
            if yv_opt:
                choices[i] = yv_opt
            else:
                yv_map = {
                    "יונים": "יְוָנִים",
                    "היונים": "הַיְּוָנִים",
                    "ביונים": "בַּיְּוָנִים",
                    "ליונים": "לַיְּוָנִים",
                    "מהיונים": "מֵהַיְּוָנִים",
                    "והיונים": "וְהַיְּוָנִים",
                    "שהיונים": "שֶׁהַיְּוָנִים",
                    "דיונים": "דִּיוָנִים",
                    "להיונים": "לְהַיְּוָנִים",
                    "יוונים": "יְוָונִים",
                    "היוונים": "הַיְּוָונִים",
                    "ביוונים": "בַּיְּוָונִים",
                    "ליוונים": "לַיְּוָונִים",
                    "מהיוונים": "מֵהַיְּוָונִים",
                    "והיוונים": "וְהַיְּוָונִים",
                    "שהיוונים": "שֶׁהַיְּוָונִים",
                    "דיוונים": "דִּיוָונִים",
                    "להיוונים": "לְהַיְּוָונִים",
                }
                choices[i] = f"{lead}{yv_map[w]}{trail}"
            layer_tags[i] = "colloc_yevanim"
            continue

        # 3. עול -> yoke vs injustice (עָוֶל)
        if w in ("עול", "לעול", "העול"):
            after = stripped[i + 1 : min(n, i + 4)]
            before = stripped[max(0, i - 3) : i]
            if w == "עול" and "מה" in before and "מצאו" in after:
                avel_opt = next((o for o in opts if "עָוֶל" in o), None)
                choices[i] = avel_opt or f"{lead}עָוֶל{trail}"
                layer_tags[i] = "colloc_avel"
                for k in range(max(0, i - 2), i):
                    if stripped[k] == "מה":
                        kl, _, kt = strip_outer_punct(raw_words[k])
                        choices[k] = f"{kl}מֶה{kt}"
                        layer_tags[k] = "colloc_avel"
            elif any(x in after for x in ("מלכות", "תורה", "יחוד", "גזירות", "גזירותיהם", "הרשעים", "שיעבוד")) or any(
                x in before for x in ("כשור", "מרימי", "מקבלין", "מקבלים", "קבלת", "לקבל", "מתחת")
            ):
                ol_opt = next((o for o in opts if "עוֹל" in o), None)
                if not ol_opt:
                    ol_map = {"עול": "עוֹל", "לעול": "לְעוֹל", "העול": "הָעוֹל"}
                    ol_opt = f"{lead}{ol_map[w]}{trail}"
                choices[i] = ol_opt
                layer_tags[i] = "colloc_ol"
            continue

        # 4. הורד in Joseph Egypt verse -> הוּרַד (never הַוֶּרֶד)
        if w == "הורד":
            nbrs = stripped[max(0, i - 2) : min(n, i + 3)]
            if any(x in nbrs for x in ("ויוסף", "יוסף", "מצרימה")):
                hurad = next((o for o in opts if "הוּרַד" in o), None)
                choices[i] = hurad or f"{lead}הוּרַד{trail}"
                layer_tags[i] = "colloc_hurad"
            continue

        # 5. פנוים -> פְּנוּיִם (never פְּנוּיָם)
        if w in ("פנוים", "ופנוים"):
            after = stripped[i + 1 : min(n, i + 3)]
            if any(x in after for x in ("לעסוק", "בתורה", "בעבודה", "מטרדות")):
                pn = "וּפְנוּיִם" if w == "ופנוים" else "פְּנוּיִם"
                choices[i] = f"{lead}{pn}{trail}"
                layer_tags[i] = "colloc_penuyim"
            continue

        # 6. מַקְבִּיל / מַקְבִּילִין vs. illegal keepktivmale מְקַבֵּיל / מִקְּבִילִין
        if w in ("מקביל", "ומקביל", "שמקביל", "המקביל", "מקבילין", "מקבילים"):
            after = stripped[i + 1 : min(n, i + 3)]
            before = stripped[max(0, i - 2) : i]
            recv_cues = {"עולבן", "עלבון", "עולבונו", "שכר", "פני", "פנים", "תורה", "מתנה", "שפע", "מעשר"}
            is_parallel = any(x.startswith(("ל", "כנגד", "נגד", "לעומת")) for x in after[:1]) or (
                not (set(after) & recv_cues)
                and not (set(before) & recv_cues)
                and ("מְקַבֵּיל" in choices[i] or "מִקְּבִיל" in choices[i])
            )
            if is_parallel:
                mk_map = {
                    "מקביל": "מַקְבִּיל",
                    "ומקביל": "וּמַקְבִּיל",
                    "שמקביל": "שֶׁמַּקְבִּיל",
                    "המקביל": "הַמַּקְבִּיל",
                    "מקבילין": "מַקְבִּילִין",
                    "מקבילים": "מַקְבִּילִים",
                }
                choices[i] = f"{lead}{mk_map[w]}{trail}"
                layer_tags[i] = "colloc_makbil"
            continue

        # 7. לְהַדְחוֹת (active hifil) vs. לְהִדָּחוֹת (passive nifal)
        if w in ("להדחות", "ולהדחות", "שלהדחות") and "לְהִדָּחוֹת" in choices[i]:
            hd_map = {"להדחות": "לְהַדְחוֹת", "ולהדחות": "וּלְהַדְחוֹת", "שלהדחות": "שֶׁלְּהַדְחוֹת"}
            choices[i] = f"{lead}{hd_map[w]}{trail}"
            layer_tags[i] = "colloc_lehadchos"
            continue

        # 8. Illegal hifil segol + tsere-yod (`הֶ...ֵי...ם` -> `הִ...ִי...ם`, e.g. הֶכְנֵיעָם / הֶשֵּׂיאָם)
        if "\u05b5\u05d9" in choices[i] and re.search(
            r"ה\u05b6(?:[\u05D0-\u05EA][\u05B0-\u05C7]*){1,2}\u05b5\u05d9", choices[i]
        ):
            fixed_hif = re.sub(
                r"(ה)\u05b6((?:[\u05D0-\u05EA][\u05B0-\u05C7]*){1,2})\u05b5(\u05d9)",
                lambda m: f"{m.group(1)}\u05b4{m.group(2)}\u05b4{m.group(3)}",
                choices[i],
            )
            if na.strip_nikud(fixed_hif) == na.strip_nikud(rtok):
                choices[i] = fixed_hif
                layer_tags[i] = "colloc_hifil_iy"
            continue

        # 9. Reverse -וּת / -וֹת: plural nouns + חִיצוֹנִיּוֹת, and abstract בִּפְנִימִיּוּת
        if w == "חיצוניות" and i >= 1:
            _pl_nouns = {"כחות", "כוחות", "מדות", "מידות", "קליפות", "מדרגות", "בחינות", "דברים", "ענינים"}
            pw = stripped[i - 1]
            if pw in _pl_nouns or (len(pw) >= 5 and pw[0] in "ושדכבלמה" and pw[1:] in _pl_nouns):
                choices[i] = f"{lead}חִיצוֹנִיּוֹת{trail}"
                layer_tags[i] = "colloc_chitzoniyot"
                continue
        if w in ("בפנימיות", "ובפנימיות") and ("יּוֹת" in choices[i] or "פְנִימִיּוֹת" in choices[i]):
            choices[i] = f"{lead}{'וּבִפְנִימִיּוּת' if w == 'ובפנימיות' else 'בִּפְנִימִיּוּת'}{trail}"
            layer_tags[i] = "colloc_penimiyut"
            continue

        # 10. Invariant Rabbinic idioms & proper-noun collocations
        if (
            w in ("קדושי", "וקדושי", "כקדושי", "שקדושי", "בקדושי", "לקדושי", "דקדושי", "מקדושי")
            and i + 1 < n
            and stripped[i + 1] in ("עליון", "ישראל")
        ):
            kd_map = {
                "קדושי": "קְדוֹשֵׁי",
                "וקדושי": "וּקְדוֹשֵׁי",
                "כקדושי": "כִּקְדוֹשֵׁי",
                "שקדושי": "שֶׁקְּדוֹשֵׁי",
                "בקדושי": "בִּקְדוֹשֵׁי",
                "לקדושי": "לִקְדוֹשֵׁי",
                "דקדושי": "דִּקְדוֹשֵׁי",
                "מקדושי": "מִקְּדוֹשֵׁי",
            }
            choices[i] = f"{lead}{kd_map[w]}{trail}"
            layer_tags[i] = "colloc_kedoshei"
            continue
        if w == "המעור" and i >= 1 and stripped[i - 1] == "ברית":
            choices[i] = f"{lead}הַמָּעוֹר{trail}"
            layer_tags[i] = "colloc_hamaor"
            continue
        if w == "שבאשר" and not (i >= 1 and stripped[i - 1] in ("שבט", "נחלת", "ברכת", "חלק", "דגל")):
            choices[i] = f"{lead}שֶׁבַּאֲשֶׁר{trail}"
            layer_tags[i] = "colloc_shebaasher"
            continue
        if w == "העדר" and not (set(stripped[max(0, i - 3) : min(n, i + 4)]) & {"צאן", "הצאן", "רועה", "כבשים", "בקר"}):
            choices[i] = f"{lead}הֶעְדֵּר{trail}"
            layer_tags[i] = "colloc_heeder"
            continue
        if w in ("המן", "בהמן") and (
            set(stripped[max(0, i - 3) : min(n, i + 4)])
            & {
                "גזירת",
                "ימי",
                "מפלת",
                "פורים",
                "מרדכי",
                "אסתר",
                "עמלק",
                "אחשורוש",
                "כחו",
                "כוחו",
                "ובבבל",
                "בבבל",
                "בלבו",
                "ויאמר",
                "יוונים",
            }
        ):
            choices[i] = f"{lead}{'בְּהָמָן' if w == 'בהמן' else 'הָמָן'}{trail}"
            layer_tags[i] = "colloc_haman"
            continue
        if w == "הוי" and i + 1 < n and stripped[i + 1] == "עז":
            choices[i] = f"{lead}הֱוֵי{trail}"
            layer_tags[i] = "colloc_hevei_az"
            rl, _, rt2 = strip_outer_punct(raw_words[i + 1])
            choices[i + 1] = f"{rl}עַז{rt2}"
            layer_tags[i + 1] = "colloc_hevei_az"
            continue
        if w == "ידועין" and "יִדּוּעִין" in choices[i]:
            choices[i] = f"{lead}יְדוּעִין{trail}"
            layer_tags[i] = "colloc_yeduin"
            continue
        if w in ("הפלסופים", "פלסופים", "ופלסופים", "הפלסופין", "פלסופין", "ופלסופין"):
            fl_map = {
                "הפלסופים": "הַפִּלְסוֹפִים",
                "פלסופים": "פִּלְסוֹפִים",
                "ופלסופים": "וּפִלְסוֹפִים",
                "הפלסופין": "הַפִּלְסוֹפִין",
                "פלסופין": "פִּלְסוֹפִין",
                "ופלסופין": "וּפִלְסוֹפִין",
            }
            choices[i] = f"{lead}{fl_map[w]}{trail}"
            layer_tags[i] = "colloc_filsofim"
            continue
        if w == "הרשימו" and (
            set(stripped[max(0, i - 3) : min(n, i + 4)])
            & {"נשאר", "נשארת", "נשארו", "ממנו", "מהם", "מזה", "דאור", "דקדושה", "האור", 'מ"מ'}
        ):
            choices[i] = f"{lead}הָרְשִׁימוּ{trail}"
            layer_tags[i] = "colloc_hareshimu"
            continue
        if w == "שכלי" and i >= 1 and stripped[i - 1] in ("ענין", "פגם", "דבר", "כח", "כוח", "מושג", "שכל", "חכמה"):
            choices[i] = f"{lead}שִׂכְלִי{trail}"
            layer_tags[i] = "colloc_sichli"
            continue
        if w == "המשל" and i + 1 < n and stripped[i + 1] in ("ופחד", "פחד"):
            choices[i] = f"{lead}הַמְשֵׁל{trail}"
            layer_tags[i] = "colloc_hamshel"
            continue
        if w == "בחיי" and i >= 1 and stripped[i - 1] in ("רבינו", "רבנו", 'ר"ב'):
            choices[i] = f"{lead}בַּחְיֵי{trail}"
            layer_tags[i] = "colloc_bachyei"
            continue
        if w == "ביון" and (set(stripped) & {"יון", "יונים", "יוונים", "בבל", "מדי", "חנוכה"}):
            choices[i] = f"{lead}בְּיָוָן{trail}"
            layer_tags[i] = "colloc_beyavan"
            continue
        if w in ("דמחכמה", "מחכמה") and i + 1 < n and stripped[i + 1] == "עלאה":
            choices[i] = f"{lead}{'דְּמֵחָכְמָה' if w == 'דמחכמה' else 'מֵחָכְמָה'}{trail}"
            layer_tags[i] = "colloc_chochma_ilaah"
            continue
        if w == "כמה" and i + 1 < n and stripped[i + 1] in ("שנאמר", "שכתוב", "דכתיב", "שכבר"):
            choices[i] = f"{lead}כְּמָה{trail}"
            layer_tags[i] = "colloc_kemah"
            continue
        if w in ("והנשא", "ונשא") and i >= 1 and stripped[i - 1] in ("רם", "הרם"):
            choices[i] = f"{lead}{'וְהַנִּשָּׂא' if w == 'והנשא' else 'וְנִשָּׂא'}{trail}"
            layer_tags[i] = "colloc_venisa"
            continue
        if w == "מתאוה" and i + 1 < n and stripped[i + 1] in ("זו", "הזאת", "כזו"):
            choices[i] = f"{lead}מִתַּאֲוָה{trail}"
            layer_tags[i] = "colloc_mitaavah"
            continue
        if w == "שידע" and i + 1 < n and stripped[i + 1].startswith(("וישכיל", "וידע", "ויבין", "ויראה")):
            choices[i] = f"{lead}שֶׁיֵּדַע{trail}"
            layer_tags[i] = "colloc_sheyeda"
            continue
        if w in ("שכפאן", "כפאן"):
            choices[i] = f"{lead}{'שֶׁכְּפָאָן' if w == 'שכפאן' else 'כְּפָאָן'}{trail}"
            layer_tags[i] = "colloc_kefaan"
            continue
        if w == "למול" and i >= 1 and stripped[i - 1] in ("שכפאן", "כפאן"):
            choices[i] = f"{lead}לָמוּל{trail}"
            layer_tags[i] = "colloc_lamul"
            continue
        if w in ("לאחיו", "ואחיו") and (
            set(stripped[max(0, i - 4) : min(n, i + 5)]) & {"יוסף", "להתוודע", "השבטים", "אותם", "שהם"}
        ):
            choices[i] = f"{lead}{'לְאֶחָיו' if w == 'לאחיו' else 'וְאֶחָיו'}{trail}"
            layer_tags[i] = "colloc_echav"
            continue
        if w == "שעשו" and (set(stripped) & {"עשו", "יעקב", "אדום"}) and i + 1 < n:
            prev_w = stripped[i - 1] if i >= 1 else ""
            nxt_w = stripped[i + 1]
            esav_3ms = {
                "הוא",
                "הי'",
                "היה",
                "בחר",
                "נולד",
                "נוצר",
                "יצא",
                "יהי'",
                "יהיה",
                "מתנגד",
                "לא",
                "בראשו",
                "שהי'",
                "לעומת",
            }
            if nxt_w in esav_3ms and (prev_w != "מה" or (i + 2 < n and stripped[i + 2] == "נוצר")):
                choices[i] = f"{lead}שֶׁעֵשָׂו{trail}"
                layer_tags[i] = "colloc_sheesav"
            continue


# ----------------- 9-Rule Morphological Clash Sieve (Layer 4) -----------------


def _skeleton_signature(pointed: str) -> str:
    """Reduce pointed form to punctuation-free consonant+shin/sin+major-vowel signature."""
    p = na.clean_dicta_option(pointed).strip(na.PUNCT_TRIM)
    out = []
    for c, m in na.cluster_hebrew(p):
        if not na.HEBREW_LETTER_RE.match(c):
            continue
        norm_m = []
        for ch in m:
            if ch == "\u05bc" and c != "ו":
                continue
            if ch in ("\u05b7", "\u05b2"):
                norm_m.append("\u05b8")
            elif ch in ("\u05c7", "\u05b3"):
                norm_m.append("\u05b9")
            elif ch == "\u05b6":
                norm_m.append("\u05b5")
            elif ch == "\u05b1":
                norm_m.append("\u05b0")
            else:
                norm_m.append(ch)
        out.append(c + "".join(sorted(set(norm_m))))
    return "".join(out)


SAFE_SIN_STEMS = (
    "ישׂראל",
    "עשׂו",
    "משׂכיל",
    "שׂכל",
    "שׂמח",
    "שׂמאל",
    "מעשׂה",
    "נעשׂה",
    "עושׂ",
    "עשׂר",
    "עשׂיר",
    "נשׂיא",
    "נושׂא",
    "שׂרף",
    "שׂורף",
    "שׂריפ",
    "שׂכר",
    "שׂטן",
    "שׂנא",
    "שׂונא",
    "שׂדה",
    "שׂפה",
    "שׂפת",
    "בשׂר",
    "שׂעיר",
    "משׂא",
    "נשׂגב",
    "השׂג",
    "משׂיג",
    "שׂחוק",
    "חפשׂ",
    "חיפושׂ",
    "מחפשׂ",
    "עשׂי'",
    "שׂר",
    "שׂרו",
)
SAFE_SHIN_STEMS = (
    "שׁם",
    "שׁל",
    "אשׁר",
    "שׁמות",
    "ישׁ",
    "לשׁון",
    "נשׁמה",
    "שׁמים",
    "שׁלום",
    "קדשׁ",
    "קדושׁ",
    "שׁפע",
    "שׁבת",
    "שׁנה",
    "שׁני",
    "שׁעור",
    "שׁעה",
    "נפשׁ",
    "ראשׁ",
    "אישׁ",
    "מועשׁ",
    "שׁאר",
    "פרשׁ",
    "פירשׁ",
    "מפורשׁ",
    "שׁוב",
    "תשׁוב",
    "שׁום",
    "משׁיח",
    "שׁבע",
    "שׁשׁ",
    "שׁכם",
    "ישׁוע",
    "רשׁע",
    "שׁמו",
)
SAFE_YAM_CORES = {"הים", "לים", "בים", "מים", "שמים", "מרים", "וקים", "קים", "חיים"}
TRAP_HOMOGRAPH_CORES = {
    "עול",
    "הורד",
    "חרבנו",
    "פנוים",
    "רוח",
    "מות",
    "שוה",
    "חלב",
    "הלך",
    "בהלך",
    "לעד",
    "אנשא",
    "העשוקים",
    "עשוקים",
    "בשום",
    "בשוא",
}

_DIRECT_OBJ_CUES = {"את", "אותו", "אותם", "אותן", "אותנו", "עצמו", "עצמם", "עצמינו", "עצמנו"}
_NON_VERB_L_M_STOPS = {
    "לכל",
    "מכל",
    "לפי",
    "מפי",
    "ליד",
    "מיד",
    "למען",
    "מפני",
    "לגבי",
    "לעומת",
    "מכח",
    "לצורך",
    "מבחינת",
    "לבחינת",
}
_MODAL_CUES = {"יכול", "יכולה", "צריך", "צריכה", "רוצה", "בא", "עומד", "התחיל", "לעסוק", "עלול", "עתיד", "ראוי"}
_REL_SUBJECTS = {
    "אברהם",
    "יצחק",
    "יעקב",
    "יוסף",
    "משה",
    "דוד",
    "אהרן",
    'הקב"ה',
    'הש"י',
    "ישראל",
    "פרעה",
    "האדם",
    "התורה",
}
_HAYA_CUES = {"הי'", "היה", "היו", "יהי'", "יהיה", "ותהי", "ויהי"}
_TEMPORAL_SUB_CUES = {"מעת", "משעה", "כש", "כאשר", "אחר", "טרם"}
_DATIVE_CUES = {"לו", "לה", "להם", "להן", "לנו", "לך"}
_SINGULAR_MODIFIERS = {"אחד", "חדש", "גדול", "קטן", "עצם", "עיקר", "כל", "שלו", "אמיתי", "פנימי", "חיצוני", "עליון"}
_QUOTE_CUE_PREV = {"כתיב", "וכתיב", "דכתיב", "שנאמר", 'כמ"ש', 'וכמ"ש', "נאמר", "מכתיב", "וכתוב", "כדכתיב"}
_CONSISTENCY_STOP_CORES = {
    "את",
    "על",
    "עם",
    "אל",
    "מן",
    "לו",
    "שם",
    "כל",
    "מה",
    "זה",
    "זו",
    "כן",
    "כי",
    "לא",
    "גם",
    "עד",
    "או",
    "בין",
}


def _has_positional_shin_sin_flip(chosen_str: str, alt_str: str) -> bool:
    cl1 = [
        (c, m)
        for c, m in na.cluster_hebrew(na.clean_dicta_option(chosen_str).strip(na.PUNCT_TRIM))
        if na.HEBREW_LETTER_RE.match(c)
    ]
    cl2 = [
        (c, m)
        for c, m in na.cluster_hebrew(na.clean_dicta_option(alt_str).strip(na.PUNCT_TRIM))
        if na.HEBREW_LETTER_RE.match(c)
    ]
    if len(cl1) != len(cl2):
        return False
    return any(
        c1 == "\u05e9" and c2 == "\u05e9" and "\u05c1" in m1 and "\u05c2" in m2
        for (c1, m1), (c2, m2) in zip(cl1, cl2, strict=True)
    )


def _morph_has(meta: dict[str, str] | None, *keywords: str) -> bool:
    if not meta:
        return False
    blob = " ".join(meta.values()).upper()
    return any(kw.upper() in blob for kw in keywords)


def _prefix_count(meta: dict[str, str] | None, pointed: str) -> int:
    if meta and meta.get("prefixes"):
        p_raw = str(meta["prefixes"])
        if p_raw.isdigit():
            return int(p_raw)
        # comma or pipe delimited prefixes (excluding merged definite article DEF/H)
        parts = [x for x in re.split(r"[,|+;]+", p_raw.strip()) if x and x.strip().upper() not in ("DEF", "H")]
        if parts:
            return len(parts)
    if meta and meta.get("morph"):
        # Count explicit non-definite prefix markers if present
        m_str = str(meta["morph"])
        if "+" in m_str:
            m_parts = [x for x in re.split(r"[,|+;]+", m_str.strip()) if x and x.strip().upper() not in ("DEF", "H")]
            if len(m_parts) >= 2:
                return len(m_parts) - 1
    return 0


def _starts_piel_or_hifil_l_m(pointed: str, prefix_char: str) -> bool:
    """Detect לְאַ../לְהַ../לְ../מְ../מַ.. verbal/participle vocalization."""
    c_str = na.clean_dicta_option(pointed).lstrip(na.PUNCT_TRIM)
    return c_str.startswith(
        (
            f"{prefix_char}\u05b0",
            f"{prefix_char}\u05b7",
            f"{prefix_char}\u05b4",
            f"{prefix_char}\u05bb",
        )
    )


def _starts_noun_prep_l_m(pointed: str, prefix_char: str) -> bool:
    c_str = na.clean_dicta_option(pointed).lstrip(na.PUNCT_TRIM)
    # e.g. מֵאֶחָד / מִקָּרְבָּן / לְאֶחָד
    return (
        c_str.startswith((f"{prefix_char}\u05b5", f"{prefix_char}\u05b4"))
        or (prefix_char == "ל" and c_str.startswith("ל\u05b0א\u05b6"))
        or (prefix_char == "מ" and c_str.startswith("מ\u05b4ק"))
    )


def classify_morph_clash(
    raw_tok: str,
    chosen: str,
    opts: list[str],
    morph_list: list[dict[str, str]],
    stripped: list[str],
    tok_idx: int,
    layer_tags: list[str],
) -> tuple[str | None, list[str]]:
    """
    9-Rule General Morphological Clash Sieve (Layer 4).
    Returns `(rule_tag, augmented_options)` or `(None, opts)`.
    """
    core = na.strip_nikud(raw_tok).strip(na.PUNCT_TRIM)
    lets = na.HEBREW_LETTER_RE.findall(core)
    if len(lets) < 3:
        return None, opts

    # Existing Trap Class A: -ָם possessive misread on -ים plural
    if core.endswith("ים") and "\u05b8ם" in chosen and core not in SAFE_YAM_CORES:
        cand = list(opts[:4])
        plur = re.sub("\u05b8(ם)", "\u05b4\\1", chosen)
        if plur not in cand and na.project_nikud_onto_raw(raw_tok, plur):
            cand.append(plur)
        return "class_a_plur_poss", cand

    if len(opts) < 2 and not core.startswith("ו") and not core.endswith("ות"):
        return None, opts

    cand_opts = list(opts[:5])
    sigs = {_skeleton_signature(o) for o in cand_opts}
    m0 = morph_list[0] if morph_list else {}
    n = len(stripped)

    # Rule 8: Feminine Plural (-וֹת) vs Abstract Singular Noun (-וּת) and reverse
    if core.endswith("ות") and len(lets) >= 4:
        has_ot = any("\u05b9\u05ea" in na.clean_dicta_option(o) for o in cand_opts)
        has_ut = any(
            "\u05d5\u05bc\u05ea" in na.clean_dicta_option(o) or "\u05bb\u05ea" in na.clean_dicta_option(o)
            for o in cand_opts
        )
        if has_ot and has_ut and ("\u05b9\u05ea" in na.clean_dicta_option(chosen)):
            nbrs = set(stripped[max(0, tok_idx - 2) : min(n, tok_idx + 3)])
            if (nbrs & _SINGULAR_MODIFIERS) or _morph_has(m0, "FEM_PL", "PLURAL"):
                return "r8_fem_pl_vs_ut", cand_opts
        # Rule 8b: Reverse -וּת chosen after plural nouns (e.g. כֹּחוֹת חִיצוֹנִיּוּת -> חִיצוֹנִיּוֹת)
        if has_ot and has_ut and ("\u05bc\u05ea" in na.clean_dicta_option(chosen)):
            if tok_idx >= 1 and stripped[tok_idx - 1].endswith("ות"):
                return "r8b_ut_after_plural", cand_opts

    if len(sigs) < 2:
        return None, cand_opts

    # Rule 1: Transitive direct-object governance (e.g. לְאֶחָד אֶת / מֵאֶחָד אֶת / לְסַמָּא אֶת)
    if tok_idx + 1 < n and stripped[tok_idx + 1] in _DIRECT_OBJ_CUES and core not in _NON_VERB_L_M_STOPS:
        eff_core = core[1:] if len(core) >= 5 and core[0] in ("ש", "ה", "ו", "כ") and core[1] in ("מ", "ל") else core
        if eff_core[0] in ("ל", "מ", "ו"):
            chosen_is_nonverb = _morph_has(m0, "NOUN", "ADJ", "NUM", "PREP") or (
                eff_core == core and _starts_noun_prep_l_m(chosen, eff_core[0])
            )
            has_verb_alt = any(
                _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB", "PTCP")
                or (eff_core == core and _starts_piel_or_hifil_l_m(o, eff_core[0]))
                for k, o in enumerate(cand_opts[1:], 1)
            )
            if chosen_is_nonverb and has_verb_alt and not _morph_has(m0, "VERB"):
                return "r1_direct_obj_verb", cand_opts

    # Rule 1b: Passive nifal infinitive (`לְהִ...`) before direct object vs. active hifil (`לְהַ...`)
    if core.startswith(("לה", "ולה", "שלה")) and tok_idx + 1 < n:
        c_cln = na.clean_dicta_option(chosen).lstrip(na.PUNCT_TRIM)
        if ("לְהִ" in c_cln or "ל\u05bc\u05b0ה\u05b4" in c_cln) and (
            stripped[tok_idx + 1] in _DIRECT_OBJ_CUES or stripped[tok_idx + 1].startswith("ה")
        ):
            if any("לְהַ" in na.clean_dicta_option(o) for o in cand_opts[1:]):
                return "r1b_nifal_vs_hifil_obj", cand_opts

    # Rule 2: Coordinated parallelism (ל-X ול-Y / מ-X ומ-Y / X ו-Y)
    if tok_idx >= 1 and core[0] in ("ל", "מ", "ו") and core not in _NON_VERB_L_M_STOPS:
        prev_w = stripped[tok_idx - 1]
        if prev_w.startswith("ל") and core.startswith("ו") and len(core) >= 5 and core[1] == "ל":
            if _morph_has(m0, "NOUN", "ADJ", "NUM") and any(
                _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB", "PTCP")
                for k in range(1, len(cand_opts))
            ):
                return "r2_coord_parallel", cand_opts
        if tok_idx + 1 < n and stripped[tok_idx + 1].startswith("ו" + core[0]):
            if _morph_has(m0, "NOUN", "ADJ", "NUM") and any(
                _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB", "PTCP")
                for k in range(1, len(cand_opts))
            ):
                return "r2_coord_parallel", cand_opts

    # Rule 3: Modal + ל- OR verbless relative ש- before explicit subject (שֶׁשָּׁתַל אַבְרָהָם)
    if (
        core.startswith("ל")
        and tok_idx >= 1
        and stripped[tok_idx - 1] in _MODAL_CUES
        and core not in _NON_VERB_L_M_STOPS
    ):
        if _morph_has(m0, "NOUN", "ADJ", "NUM") or _starts_noun_prep_l_m(chosen, "ל"):
            if any(
                _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB") or "\u05b0\u05d0\u05b7" in o
                for k, o in enumerate(cand_opts[1:], 1)
            ):
                return "r3_modal_verb", cand_opts
    if core.startswith("ש") and len(lets) >= 4 and tok_idx + 1 < n and stripped[tok_idx + 1] in _REL_SUBJECTS:
        # Check if chosen is noun while a VERB option exists
        has_alt_verb = any(
            _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB") for k in range(1, len(cand_opts))
        ) or ("שֶׁשַּׁתָּל" in na.clean_dicta_option(chosen))
        if has_alt_verb and not _morph_has(m0, "VERB"):
            return "r3_rel_verb", cand_opts

    # Rule 4: Habitual past הָיָ'/הָיָה/הָיוּ + מ- participle vs מִקָּרְבָּן
    if core.startswith("מ") and len(lets) >= 4:
        prev_win = stripped[max(0, tok_idx - 2) : tok_idx]
        if any(p in _HAYA_CUES for p in prev_win):
            c_clean = na.clean_dicta_option(chosen).lstrip(na.PUNCT_TRIM)
            if c_clean.startswith("מ\u05b4") or _morph_has(m0, "PREP+NOUN", "NOUN"):
                if any(
                    na.clean_dicta_option(o).lstrip(na.PUNCT_TRIM).startswith("מ\u05b0")
                    or _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB", "PTCP")
                    for k, o in enumerate(cand_opts[1:], 1)
                ):
                    return "r4_habitual_haya_m", cand_opts

    # Rule 5: Pre-שֶׁל noun constraint (שָׂרוֹ שֶׁל עֵשָׂו vs שָׁרוּ שֶׁל)
    if tok_idx + 1 < n and stripped[tok_idx + 1] in ("של", "ד") and tok_idx + 2 < n:
        c_clean = na.clean_dicta_option(chosen).rstrip(na.PUNCT_TRIM)
        ends_shuruk = c_clean.endswith("\u05d5\u05bc")
        has_cholam_opt = any(
            na.clean_dicta_option(o).rstrip(na.PUNCT_TRIM).endswith("\u05d5\u05b9") for o in cand_opts[1:]
        )
        if (_morph_has(m0, "VERB") or ends_shuruk) and (
            has_cholam_opt
            or any(_morph_has(morph_list[k] if k < len(morph_list) else {}, "NOUN") for k in range(1, len(cand_opts)))
        ):
            return "r5_pre_shel_noun", cand_opts

    # Rule 6: נ- subject-person clash (1PL נְבָרֵר vs 3SG NIFAL נִבְרַר)
    if core.startswith(("נ", "ונ")) and len(lets) >= 4:
        has_1pl = any("\u05e0\u05b0" in na.clean_dicta_option(o) for o in cand_opts)
        has_3sg = any("\u05e0\u05b4" in na.clean_dicta_option(o) for o in cand_opts)
        if has_1pl and has_3sg:
            prev_win = set(stripped[max(0, tok_idx - 4) : tok_idx])
            if (prev_win & {"בואו", "אנחנו", "הבה"}) or (
                prev_win & {"שר", "אבל", "יוסף", "אדם", "הדבר", "הענין", "כי"}
            ):
                return "r6_nun_person_clash", cand_opts

    # Rule 7: Verbless temporal/subordinate + dative/cognate (מֵעֵת בִּשֵּׂר לוֹ בְּשׂוֹרָה)
    prev_t = set(stripped[max(0, tok_idx - 3) : tok_idx])
    after_t = stripped[tok_idx + 1 : min(n, tok_idx + 4)]
    if any(p in _TEMPORAL_SUB_CUES or p.startswith(("כש", "מש")) for p in prev_t):
        if any(a in _DATIVE_CUES for a in after_t):
            if _morph_has(m0, "NOUN") or ("\u05b8" in chosen and any("\u05b4" in o for o in cand_opts[1:])):
                return "r7_temporal_dative_verb", cand_opts

    # Rule 9a: Over-segmented >=3 prefix hallucination (וְשֶׁלְּיַמַּת / שֶׁהַפִּירוֹ)
    if _prefix_count(m0, chosen) >= 3 and len(sigs) >= 2:
        return "r9a_oversegmented_prefix", cand_opts
    c_norm = na.clean_dicta_option(chosen).lstrip(na.PUNCT_TRIM)
    if re.match(r"^ו\u05B0שׁ\u05B6ל", c_norm):
        return "r9a_oversegmented_prefix", cand_opts

    # Rule 9b: Bidirectional שׁ / שׂ clash (excluding unambiguous sin/shin stems)
    if "\u05e9\u05c2" in chosen and any("\u05e9\u05c1" in x for x in cand_opts[1:4]):
        skel = re.sub(r"[\u0591-\u05C0\u05C3-\u05C7]", "", chosen)
        if not any(stem in skel for stem in SAFE_SIN_STEMS):
            return "r9b_sin_to_shin", cand_opts
    if "\u05e9\u05c1" in chosen and any(_has_positional_shin_sin_flip(chosen, x) for x in cand_opts[1:4]):
        skel = re.sub(r"[\u0591-\u05C0\u05C3-\u05C7]", "", c_norm)
        is_she_prefix_only = c_norm.startswith("ש\u05c1\u05b6") and "\u05e9\u05c1" not in c_norm[3:]
        if not (is_she_prefix_only and core not in ("שכל", "שכלי")):
            if not any(stem in skel for stem in SAFE_SHIN_STEMS):
                return "r9b_shin_to_sin", cand_opts

    # Rule 9c: Quote-cue vav-hahipuch (כתיב וַיִּ... instead of וְיִ...)
    if core.startswith(("וי", "ות", "וא")) and tok_idx >= 1:
        prev_w = stripped[tok_idx - 1]
        if prev_w in _QUOTE_CUE_PREV or raw_tok.startswith(('"', "”", "“")):
            if c_norm.startswith("ו\u05b0") and any(
                na.clean_dicta_option(o).lstrip(na.PUNCT_TRIM).startswith("ו\u05b7") for o in cand_opts[1:]
            ):
                return "r9c_quote_vav_hahipuch", cand_opts

    # Rule 10: Illegal keepktivmale tsere-yod (`ֵי`) vs. chirik-yod (`ִי`) + hifil הֶ...ֵי...ם
    if "\u05b5\u05d9" in c_norm:
        has_chirik_alt = any(
            "\u05b4\u05d9" in na.clean_dicta_option(o)
            or (
                k < len(morph_list)
                and m0.get("lex")
                and morph_list[k].get("lex")
                and morph_list[k].get("lex") != m0.get("lex")
            )
            for k, o in enumerate(cand_opts[1:], 1)
        )
        if has_chirik_alt and (
            re.search(r"ה\u05b6[\u05D0-\u05EA][\u05B0-\u05C7]*\u05b5\u05d9", c_norm)
            or "\u05de\u05b0\u05e7\u05b7\u05d1\u05bc\u05b5\u05d9\u05dc" in c_norm
            or _morph_has(m0, "NOUN")
            and any(_morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB") for k in range(1, len(cand_opts)))
        ):
            return "r10_tsere_yod_vs_chirik_yod", cand_opts

    # Rule 11: Masculine VERB/PTCP before feminine demonstrative (`זוֹ`/`הַזֹּאת`) vs. PREP+NOUN
    if tok_idx + 1 < n and stripped[tok_idx + 1] in ("זו", "הזאת", "כזו"):
        if _morph_has(m0, "VERB", "PTCP") and any(
            _morph_has(morph_list[k] if k < len(morph_list) else {}, "NOUN") for k in range(1, len(cand_opts))
        ):
            return "r11_fem_dem_pos_clash", cand_opts

    # Rule 12: Coordinated verb tense parallelism (`שֶׁ-` + past 3ms + `וְ-` + future 3ms)
    if core.startswith("ש") and tok_idx + 1 < n and stripped[tok_idx + 1].startswith(("וי", "ות")):
        if "\u05b8" in c_norm and any("\u05b5" in na.clean_dicta_option(o) for o in cand_opts[1:]):
            return "r12_tense_parallel_clash", cand_opts

    # Rule 13: Intra-segment stem/lemma consistency (`בִּיוֵן`/`דְּמֵחֲכָמָה`/`שֶׁעָשׂוּ`)
    bare_core = core[1:] if len(core) >= 4 and core[0] in "ושדהלכמב" else core
    if len(bare_core) >= 3 and sum(1 for sw in stripped if bare_core in sw) >= 2:
        lex0 = m0.get("lex") or ""
        if lex0 and any(
            k < len(morph_list) and morph_list[k].get("lex") and morph_list[k].get("lex") != lex0
            for k in range(1, len(cand_opts))
        ):
            return "r13_intra_seg_lemma_clash", cand_opts

    # Rule 14: `-וֹ` vs. `-וּ` verb/possessive clash, `אַתֶּם`/`אִתָּם`, and unpointed medial `א`
    if core.endswith("ו") and len(lets) >= 3:
        ends_cholam = c_norm.rstrip(na.PUNCT_TRIM).endswith("\u05d5\u05b9")
        ends_shuruk = c_norm.rstrip(na.PUNCT_TRIM).endswith("\u05d5\u05bc")
        if ends_cholam and any(
            na.clean_dicta_option(o).rstrip(na.PUNCT_TRIM).endswith("\u05d5\u05bc") for o in cand_opts[1:]
        ):
            if _morph_has(m0, "NOUN") and any(
                _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB") for k in range(1, len(cand_opts))
            ):
                return "r14_o_vs_u_pos_clash", cand_opts
        if ends_shuruk and any(
            na.clean_dicta_option(o).rstrip(na.PUNCT_TRIM).endswith("\u05d5\u05b9") for o in cand_opts[1:]
        ):
            if tok_idx >= 1 and stripped[tok_idx - 1] in ("מה", "כל", "עד"):
                return "r14_o_vs_u_pos_clash", cand_opts
    if core == "אתם" and (
        set(stripped[max(0, tok_idx - 3) : min(n, tok_idx + 4)]) & {"יוסף", "בנימין", "חשבו", "עצמם", "אחיו"}
    ):
        return "r14_atem_vs_itam", cand_opts
    if re.search(r"[\u05D0-\u05EA]\u05b7\u05d0[\u05D0-\u05EA]", c_norm) and any(
        re.search(r"[\u05D0-\u05EA][\u05b8\u05b7]\u05d0[\u05b8\u05b7]", na.clean_dicta_option(o)) for o in cand_opts[1:]
    ):
        return "r14_unpointed_medial_alef", cand_opts

    # Existing Class C: Classic single-vav trap cores
    if core in TRAP_HOMOGRAPH_CORES:
        return "class_c_trap_core", cand_opts

    return None, cand_opts


def load_contextual_overrides() -> dict[str, str]:
    if not CONTEXTUAL_OVERRIDES_PATH.exists():
        return {}
    try:
        data = json.loads(CONTEXTUAL_OVERRIDES_PATH.read_text(encoding="utf-8"))
        return dict(data.get("overrides", {})) if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_contextual_overrides(ov_map: dict[str, str]) -> None:
    atomic_write_json(
        CONTEXTUAL_OVERRIDES_PATH,
        {
            "schema_version": "1.0.0",
            "description": "Context-specific Layer 4 homograph resolutions keyed by maamar:seg:tok:cons (0 LLM tokens on future passes).",
            "overrides": dict(sorted(ov_map.items())),
        },
    )


def run_layers_1_to_3(sqlite_conn: sqlite3.Connection) -> tuple[dict[str, dict[int, dict[str, Any]]], dict[str, int]]:
    """Run Layers 1-3 + existing/contextual overrides across all shards and return rich state per segment."""
    overrides = na.load_overrides(OVERRIDES_PATH)
    ctx_overrides = load_contextual_overrides()
    cur = sqlite_conn.cursor()
    stats = {
        "total_tokens": 0,
        "skipped": 0,
        "pointed_layers_1_3": 0,
        "residual_oov": 0,
        "retained_old_fallback": 0,
        "sefaria_overlays": 0,
        "colloc_fixes": 0,
        "ctx_overrides_applied": 0,
    }
    shard_state: dict[str, dict[int, dict[str, Any]]] = {}

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        cpath = CACHE_DIR / f"{mid}.json"
        gate(
            cpath.exists(),
            "repair_nikud_and_homographs",
            "missing_dicta_cache",
            f"Missing Dicta cache for {mid}; run --fetch-dicta first.",
        )
        cache = json.loads(cpath.read_text(encoding="utf-8"))["segments"]

        shard_state[mid] = {}
        for seg in doc["segments"]:
            s_idx = seg["seg_index"]
            raw = seg["source_raw"]
            old_nk = seg["source_nikud"]
            tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
            raw_words = [t[2] for t in tok_spans]
            old_words = old_nk.split()
            c_seg = cache[str(s_idx)]
            gate(
                c_seg["raw_toks"] == raw_words,
                "repair_nikud_and_homographs",
                "cache_token_mismatch",
                f"Token mismatch in cache {mid}:{s_idx}",
            )
            all_opts: list[list[str]] = c_seg["opts"]
            all_morphs: list[list[dict[str, str]]] = c_seg.get("morph") or [[] for _ in raw_words]

            choices: list[str] = []
            layer_tags: list[str] = []

            for idx, rtok in enumerate(raw_words):
                stats["total_tokens"] += 1
                if na.should_skip_token_nikud(rtok):
                    choices.append(rtok)
                    layer_tags.append("skip")
                    stats["skipped"] += 1
                    continue

                opts = all_opts[idx]
                core = na.strip_nikud(rtok).strip(na.PUNCT_TRIM)
                if core in overrides:
                    lead, _, trail = strip_outer_punct(rtok)
                    ov_cand = f"{lead}{overrides[core]}{trail}"
                    proj = na.project_nikud_onto_raw(rtok, ov_cand)
                    if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                        choices.append(proj)
                        layer_tags.append("override_cache")
                        continue
                if opts:
                    choices.append(opts[0])
                    layer_tags.append("dicta_ktm")
                else:
                    choices.append(rtok)
                    layer_tags.append("unpointed")

            # Layer 3A: Sefaria citation overlay
            before_sef = list(layer_tags)
            overlay_sefaria_citations(doc, seg, tok_spans, cur, choices, layer_tags)
            for idx in range(len(raw_words)):
                if layer_tags[idx] == "sefaria_overlay" and before_sef[idx] != "sefaria_overlay":
                    stats["sefaria_overlays"] += 1

            # Layer 3B: deterministic collocations + Chassidic register lexicon
            before_col = list(layer_tags)
            apply_collocation_guardrails(raw_words, all_opts, choices, layer_tags)
            for idx in range(len(raw_words)):
                if layer_tags[idx].startswith("colloc_") and not before_col[idx].startswith("colloc_"):
                    stats["colloc_fixes"] += 1

            # Layer 3C: persistent contextual overrides (preserving sefaria_overlay precedence)
            for idx, rtok in enumerate(raw_words):
                if layer_tags[idx] in ("skip", "sefaria_overlay"):
                    continue
                core_cons = na.strip_nikud(rtok)
                ckey = f"{mid}:{s_idx}:{idx}:{core_cons}"
                if ckey in ctx_overrides:
                    proj = na.project_nikud_onto_raw(rtok, ctx_overrides[ckey])
                    if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                        choices[idx] = proj
                        layer_tags[idx] = "ctx_override"
                        stats["ctx_overrides_applied"] += 1

            # Tally coverage
            oov_indices: list[int] = []
            for idx, ch in enumerate(choices):
                if layer_tags[idx] == "skip":
                    continue
                if na.has_vowel(ch):
                    stats["pointed_layers_1_3"] += 1
                else:
                    if (
                        len(old_words) == len(raw_words)
                        and na.has_vowel(old_words[idx])
                        and na.matches_printer_vowels(raw_words[idx], old_words[idx])
                        and na.strip_nikud(old_words[idx]) == na.strip_nikud(raw_words[idx])
                    ):
                        choices[idx] = old_words[idx]
                        layer_tags[idx] = "retained_old"
                        stats["retained_old_fallback"] += 1
                    else:
                        oov_indices.append(idx)
                        stats["residual_oov"] += 1

            shard_state[mid][s_idx] = {
                "tok_spans": tok_spans,
                "raw_words": raw_words,
                "all_opts": all_opts,
                "all_morphs": all_morphs,
                "choices": choices,
                "layer_tags": layer_tags,
                "oov_indices": oov_indices,
                "step_he": seg.get("step_he") or doc.get("mavo", {}).get("summary_he", ""),
            }

    return shard_state, stats


def cmd_prepare_homograph_batches() -> int:
    from collections import Counter

    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for f in BATCH_DIR.glob("*.json"):
        f.unlink()

    with open_sqlite(SQLITE_PATH) as conn:
        shard_state, stats = run_layers_1_to_3(conn)
    print("Layers 1-3 stats:", stats)

    # Rule 9d pre-pass: detect within-maamar minority outliers among dicta_ktm tokens
    dominant_sig_by_mid: dict[str, dict[str, str]] = {}
    for mid, segs in shard_state.items():
        cnt_by_core: dict[str, Counter[str]] = defaultdict(Counter)
        for st in segs.values():
            for rtok, ch, tg in zip(st["raw_words"], st["choices"], st["layer_tags"], strict=True):
                if tg != "dicta_ktm":
                    continue
                core = na.strip_nikud(rtok).strip(na.PUNCT_TRIM)
                if len(na.HEBREW_LETTER_RE.findall(core)) < 3 or core in _CONSISTENCY_STOP_CORES:
                    continue
                cnt_by_core[core][_skeleton_signature(ch)] += 1
        dominant_sig_by_mid[mid] = {c: cnt.most_common(1)[0][0] for c, cnt in cnt_by_core.items() if len(cnt) >= 2}

    oov_items: list[dict[str, Any]] = []
    seen_oov_ctx: dict[tuple[str, str], dict[str, Any]] = {}
    homograph_items: list[dict[str, Any]] = []
    rule_counts: Counter[str] = Counter()

    item_seq = 0
    for mid in sorted(shard_state):
        dom_sigs = dominant_sig_by_mid.get(mid, {})
        for s_idx in sorted(shard_state[mid]):
            st = shard_state[mid][s_idx]
            raw_words = st["raw_words"]
            stripped = [na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in raw_words]
            all_opts = st["all_opts"]
            all_morphs = st["all_morphs"]
            choices = st["choices"]
            layer_tags = st["layer_tags"]
            step_hint = st["step_he"]

            for idx in range(len(raw_words)):
                rtok = raw_words[idx]
                tag = layer_tags[idx]
                if tag == "skip":
                    continue
                core = stripped[idx]
                ctx = " ".join(raw_words[max(0, idx - 5) : min(len(raw_words), idx + 6)])

                if tag == "unpointed":
                    rule_counts["oov_unpointed"] += 1
                    key = (core, "oov")
                    if key in seen_oov_ctx:
                        seen_oov_ctx[key]["targets"].append([mid, s_idx, idx, rtok])
                    else:
                        item_seq += 1
                        entry = {
                            "item_id": f"nh-{item_seq:04d}",
                            "kind": "oov_aramaic_or_geresh",
                            "rule": "oov_unpointed",
                            "raw_tok": rtok,
                            "core": core,
                            "context_he": ctx,
                            "step_hint_he": step_hint[:180],
                            "targets": [[mid, s_idx, idx, rtok]],
                        }
                        seen_oov_ctx[key] = entry
                        oov_items.append(entry)
                elif tag == "dicta_ktm":
                    morph_l = all_morphs[idx] if idx < len(all_morphs) else []
                    rule_tag, cand_opts = classify_morph_clash(
                        rtok, choices[idx], all_opts[idx], morph_l, stripped, idx, layer_tags
                    )
                    if (
                        rule_tag is None
                        and core in dom_sigs
                        and _skeleton_signature(choices[idx]) != dom_sigs[core]
                        and len({_skeleton_signature(o) for o in all_opts[idx][:4]}) >= 2
                    ):
                        rule_tag = "r9d_within_maamar_inconsistency"
                        cand_opts = list(all_opts[idx][:5])
                    if rule_tag:
                        rule_counts[rule_tag] += 1
                        item_seq += 1
                        homograph_items.append(
                            {
                                "item_id": f"nh-{item_seq:04d}",
                                "kind": "multi_option_homograph",
                                "rule": rule_tag,
                                "raw_tok": rtok,
                                "default_choice": choices[idx],
                                "options": cand_opts,
                                "indexed_options": [f"{k}:{opt}" for k, opt in enumerate(cand_opts)],
                                "context_he": ctx,
                                "targets": [[mid, s_idx, idx, rtok]],
                            }
                        )

    all_items = oov_items + homograph_items
    print(
        f"Layer 4 queue: {len(oov_items)} unique OOV + {len(homograph_items)} morph-clash checks = {len(all_items)} items."
    )
    print("  Per-rule counts:", dict(sorted(rule_counts.items())))

    batches: list[list[dict[str, Any]]] = []
    cur_b: list[dict[str, Any]] = []
    for it in all_items:
        trial = cur_b + [it]
        if (
            cur_b
            and len(json.dumps(trial, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_BATCH_BYTES
        ):
            batches.append(cur_b)
            cur_b = [it]
        else:
            cur_b = trial
    if cur_b:
        batches.append(cur_b)

    # Merge tiny last batch into second-to-last if <= 44.8 KB
    if len(batches) >= 2:
        merged_last = batches[-2] + batches[-1]
        if len(json.dumps(merged_last, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= 44_800:
            batches[-2] = merged_last
            batches.pop()

    for b_idx, batch in enumerate(batches, 1):
        bp = BATCH_DIR / f"nhbatch_{b_idx:02d}.json"
        txt = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
        atomic_write_json(bp, batch, indent=None)
        print(f"  Wrote {bp.name}: {len(batch)} items, {len(txt.encode('utf-8')):,} bytes")

    return 0


def reconstruct_segment_nikud(raw: str, tok_spans: list[tuple[int, int, str]], choices: list[str]) -> str:
    parts: list[str] = []
    pos = 0
    for (rs, re_end, _), pt in zip(tok_spans, choices, strict=True):
        parts.append(raw[pos:rs])
        parts.append(pt)
        pos = re_end
    parts.append(raw[pos:])
    out = "".join(parts)
    gate(
        na.strip_nikud(out) == na.strip_nikud(raw),
        "nikud_reconstruct",
        "consonant_invariant_failed",
        "Consonant invariant failed on segment reconstruction!",
    )
    return out


def apply_post_merge_overlay_to_doc(
    doc: dict[str, Any],
    sqlite_cur: sqlite3.Cursor | None,
    ctx_overrides: dict[str, str] | None = None,
) -> bool:
    """Apply Sefaria citation overlay, collocation guardrails, and contextual overrides onto an already-vocalized Maamar shard."""
    if ctx_overrides is None:
        ctx_overrides = load_contextual_overrides()
    mid = doc.get("maamar_id", "")
    changed = False
    for seg in doc.get("segments", []):
        raw = seg.get("source_raw", "")
        old_nk = seg.get("source_nikud", "")
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_spans = [m.group(0) for m in re.finditer(r"\S+", old_nk)]
        if not tok_spans or len(nk_spans) != len(tok_spans):
            continue
        choices = list(nk_spans)
        tags = ["skip" if na.should_skip_token_nikud(t[2]) else "existing" for t in tok_spans]
        all_opts = [[] for _ in tok_spans]
        if sqlite_cur is not None:
            overlay_sefaria_citations(doc, seg, tok_spans, sqlite_cur, choices, tags)
        apply_collocation_guardrails([t[2] for t in tok_spans], all_opts, choices, tags)
        if ctx_overrides and mid:
            s_idx = seg.get("seg_index")
            for idx, (_, _, rtok) in enumerate(tok_spans):
                if tags[idx] in ("skip", "sefaria_overlay"):
                    continue
                ckey = f"{mid}:{s_idx}:{idx}:{na.strip_nikud(rtok)}"
                if ckey in ctx_overrides:
                    proj = na.project_nikud_onto_raw(rtok, ctx_overrides[ckey])
                    if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                        choices[idx] = proj
                        tags[idx] = "ctx_override"
        new_nk = reconstruct_segment_nikud(raw, tok_spans, choices)
        if new_nk != old_nk:
            seg["source_nikud"] = new_nk
            changed = True
    return changed


def cmd_overlay_only() -> int:
    """Re-run Sefaria citation overlay + collocations onto existing shards without regenerating Layer 4."""
    updated = 0
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    ctx_overrides = load_contextual_overrides()
    with open_sqlite(SQLITE_PATH, readonly=True) as conn:
        cur = conn.cursor()
        for sp in shards:
            doc = json.loads(sp.read_text(encoding="utf-8"))
            if apply_post_merge_overlay_to_doc(doc, cur, ctx_overrides=ctx_overrides):
                atomic_write_json(sp, doc)
                updated += 1
    print(f"Overlay-only complete: {updated}/{len(shards)} shards updated.")
    return 0


def cmd_apply() -> int:
    with open_sqlite(SQLITE_PATH) as conn:
        shard_state, stats = run_layers_1_to_3(conn)

    queue_by_id: dict[str, dict[str, Any]] = {}
    for bp in sorted(BATCH_DIR.glob("nhbatch_*.json")):
        for it in json.loads(bp.read_text(encoding="utf-8")):
            queue_by_id[it["item_id"]] = it

    authored_by_id: dict[str, dict[str, Any]] = {}
    if AUTHORED_DIR.exists():
        for ap in sorted(AUTHORED_DIR.glob("nhauthored_*.json")):
            for row in json.loads(ap.read_text(encoding="utf-8")):
                authored_by_id[row["item_id"]] = row

    oov_overrides: dict[str, str] = na.load_overrides(OVERRIDES_PATH)
    ctx_overrides: dict[str, str] = load_contextual_overrides()
    applied_oov = 0
    applied_hom = 0
    rejected_invalid = 0

    for iid, qit in queue_by_id.items():
        if iid not in authored_by_id:
            continue
        ans = authored_by_id[iid]
        pointed = ""
        if isinstance(ans.get("pick"), int) and not isinstance(ans.get("pick"), bool):
            p_idx = int(ans["pick"])
            opts_list = qit.get("options") or []
            if 0 <= p_idx < len(opts_list):
                pointed = str(opts_list[p_idx]).strip()
        if not pointed:
            pointed = str(ans.get("pointed_he") or "").strip()
        if not pointed:
            continue

        for mid, s_idx, t_idx, orig_rtok in qit["targets"]:
            proj = na.project_nikud_onto_raw(orig_rtok, pointed)
            if proj is None and orig_rtok.endswith(("'", "\u05f3")):
                proj = na.retruncate_pointed_geresh(orig_rtok, pointed)
            if proj and na.has_vowel(proj) and na.matches_printer_vowels(orig_rtok, proj):
                st = shard_state[mid][s_idx]
                st["choices"][t_idx] = proj
                if qit["kind"] == "oov_aramaic_or_geresh":
                    applied_oov += 1
                    _, core_clean, _ = strip_outer_punct(orig_rtok)
                    _, p_core, _ = strip_outer_punct(proj)
                    if na.strip_nikud(core_clean) == qit["core"]:
                        oov_overrides[qit["core"]] = p_core
                else:
                    ckey = f"{mid}:{s_idx}:{t_idx}:{na.strip_nikud(orig_rtok)}"
                    ctx_overrides[ckey] = proj
                    if proj != qit.get("default_choice"):
                        applied_hom += 1
            else:
                rejected_invalid += 1

    atomic_write_json(
        OVERRIDES_PATH,
        {
            "schema_version": "1.0.0",
            "description": "Reusable Rabbinic, Targumic, Aramaic, and geresh-stem vocalization overrides (0 LLM tokens on future sections).",
            "word_overrides": dict(sorted(oov_overrides.items())),
        },
    )
    save_contextual_overrides(ctx_overrides)

    voc_total = 0
    voc_pointed = 0
    unpointed_examples: list[tuple[str, int, str]] = []

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        for seg in doc["segments"]:
            s_idx = seg["seg_index"]
            st = shard_state[mid][s_idx]
            new_nk = reconstruct_segment_nikud(seg["source_raw"], st["tok_spans"], st["choices"])
            seg["source_nikud"] = new_nk
            for rtok, ntok in zip(st["raw_words"], st["choices"], strict=True):
                if not na.should_skip_token_nikud(rtok):
                    voc_total += 1
                    if na.has_vowel(ntok):
                        voc_pointed += 1
                    else:
                        unpointed_examples.append((mid, s_idx, rtok))
        atomic_write_json(sp, doc)

    if MANIFEST_PATH.exists():
        m_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        m_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(MANIFEST_PATH, m_doc)

    ratio = voc_pointed / max(1, voc_total)
    print(
        f"Applied Layer 4: OOV applied={applied_oov}, Homographs changed={applied_hom}, Invalid rejected={rejected_invalid}"
    )
    print(
        f"Final vocalizable coverage: {voc_pointed}/{voc_total} ({ratio:.2%}); remaining unpointed={len(unpointed_examples)}"
    )
    if unpointed_examples:
        print("Remaining unpointed sample:", unpointed_examples[:20])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="4-layer Rabbinic nikud & homograph repair pipeline")
    ap.add_argument("--fetch-dicta", action="store_true")
    ap.add_argument("--refresh-morph", action="store_true")
    ap.add_argument("--prepare-homograph-batches", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--overlay-only", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if args.fetch_dicta:
        return cmd_fetch_dicta(args.limit, refresh_morph=args.refresh_morph)
    if args.prepare_homograph_batches:
        return cmd_prepare_homograph_batches()
    if args.apply:
        return cmd_apply()
    if args.overlay_only:
        return cmd_overlay_only()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
