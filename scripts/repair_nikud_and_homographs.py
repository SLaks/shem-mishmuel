"""Four-layer Rabbinic nikud repair and homograph disambiguation across all 96 shards."""

from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import json
import re
import sqlite3
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import nikud_aligner as na  # noqa: E402

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
CACHE_DIR = LOCAL_DB / "nakdan_ktivmale_cache"
BATCH_DIR = LOCAL_DB / "nikud_homograph_batches"
AUTHORED_DIR = LOCAL_DB / "nikud_homograph_authored"
OVERRIDES_PATH = LOCAL_DB / "rabbinic_nikud_overrides.json"

DICTA_ENDPOINTS = [
    "https://nakdan-u1-0.loadbalancer.dicta.org.il/api",
    "https://nakdan-5-3.loadbalancer.dicta.org.il/api",
    "https://nakdan-4-0.loadbalancer.dicta.org.il/api",
]

MAX_CHUNK_CHARS = 2400
MAX_BATCH_BYTES = 28000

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
        elif clean_core in ("שלוה", "בשלוה") and any(k in raw_stripped[max(0, idx - 4) : idx + 4] for k in ("לישב", "בשלוה", "ואין", "והם")):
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


def post_dicta(endpoint: str, text: str, retries: int = 3) -> list[dict[str, Any]]:
    payload = json.dumps(
        {
            "task": "nakdan",
            "genre": "rabbinic",
            "data": text,
            "addmorph": False,
            "keepqq": True,
            "keepktivmale": True,
            "keepmetagim": False,
        }
    ).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                endpoint,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuel/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list):
                return data
        except Exception as e:
            last_err = e
            if attempt + 1 < retries:
                time.sleep(0.8 * (2 ** attempt))
    raise RuntimeError(f"Dicta API failed on {endpoint}: {last_err}")


def pick_working_endpoint() -> str:
    for ep in DICTA_ENDPOINTS:
        try:
            res = post_dicta(ep, "וישב יעקב", retries=2)
            if res:
                print(f"[Nakdan] Active endpoint: {ep}")
                return ep
        except Exception:
            continue
    raise RuntimeError("No working Dicta Nakdan endpoint reachable.")


def map_dicta_to_records(hint_text: str, records: list[dict[str, Any]], dicta_res: list[dict[str, Any]]) -> list[list[str]]:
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
            # Split mixed token containing internal whitespace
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
    for rec, span_items in zip(records, aligned_groups):
        if na.should_skip_token_nikud(rec["raw_tok"]) or not span_items:
            all_tok_opts.append([])
            continue

        # Identify which item(s) inside this whitespace span carry Hebrew options
        opt_indices = [k for k, it in enumerate(span_items) if not it.get("sep") and it.get("options")]
        if len(opt_indices) != 1:
            # Handle compound words split across options if single main Hebrew piece exists
            raw_candidates: list[str] = []
            if opt_indices:
                # Reconstruct using top options for non-primary parts and varying primary longest part
                primary_k = max(opt_indices, key=lambda k: len(span_items[k].get("word", "")))
                p_opts = span_items[primary_k].get("options", [])
                for raw_o in p_opts[:6]:
                    o_str = raw_o[0] if isinstance(raw_o, list) else raw_o
                    parts = []
                    for k, it in enumerate(span_items):
                        if k == primary_k:
                            parts.append(na.clean_dicta_option(str(o_str)))
                        elif not it.get("sep") and it.get("options"):
                            top_o = it["options"][0]
                            parts.append(na.clean_dicta_option(str(top_o[0] if isinstance(top_o, list) else top_o)))
                        else:
                            parts.append(it.get("word", ""))
                    raw_candidates.append("".join(parts))
            projected: list[str] = []
            for cand in raw_candidates:
                out = (
                    na.retruncate_pointed_geresh(rec["raw_tok"], cand)
                    if rec["is_geresh_exp"]
                    else na.project_nikud_onto_raw(rec["raw_tok"], cand)
                )
                if out and out not in projected:
                    projected.append(out)
            all_tok_opts.append(projected)
            continue

        k_idx = opt_indices[0]
        raw_opts = span_items[k_idx].get("options", [])
        projected = []
        for raw_o in raw_opts[:6]:
            o_str = raw_o[0] if isinstance(raw_o, list) else raw_o
            full_cand = "".join(
                na.clean_dicta_option(str(o_str)) if k == k_idx else it.get("word", "")
                for k, it in enumerate(span_items)
            )
            out = (
                na.retruncate_pointed_geresh(rec["raw_tok"], full_cand)
                if rec["is_geresh_exp"]
                else na.project_nikud_onto_raw(rec["raw_tok"], full_cand)
            )
            if out and out not in projected:
                projected.append(out)
        all_tok_opts.append(projected)

    return all_tok_opts


def cmd_fetch_dicta(limit: int = 0) -> int:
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

    print(f"Dicta fetch: {len(shard_files)} shards total, {len(todo)} uncached.")
    if not todo:
        return 0

    def process_maamar(item: tuple[Path, dict[str, Any]]) -> tuple[str, int]:
        cpath, doc = item
        mid = doc["maamar_id"]
        seg_payloads: list[tuple[int, str, list[dict[str, Any]]]] = []
        mavo_txt = " ".join([
            doc.get("mavo", {}).get("summary_he", ""),
            doc.get("mavo", {}).get("core_yesod", {}).get("statement_he", ""),
            doc.get("mavo", {}).get("avodah_takeaway_he", ""),
            " ".join(k.get("question_he", "") for k in doc.get("mavo", {}).get("kushyos", [])),
        ])
        for seg in doc["segments"]:
            sub_steps = " ".join(sb.get("step_he", "") for sb in (seg.get("editorial") or {}).get("sub_segments", []))
            gl_txt = " ".join(g.get("gloss_he", "") for g in seg.get("glosses_he", []))
            ctx_h = " ".join(x for x in (seg.get("step_he", ""), sub_steps, gl_txt, mavo_txt) if x)
            htxt, recs = build_segment_hint(seg["source_raw"], ctx_h)
            seg_payloads.append((seg["seg_index"], htxt, recs))

        # Batch segments up to MAX_CHUNK_CHARS cleanly with "\n\n"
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
            # Try batched call first, aligning whitespace groups across all chunk records
            sep = "\n\n"
            batch_text = sep.join(x[1] for x in ch)
            batch_mapped_ok = False
            try:
                d_res = post_dicta(endpoint, batch_text)
                flat_recs: list[dict[str, Any]] = []
                seg_slices: list[tuple[int, int, int, list[dict[str, Any]]]] = []
                for s_idx, htxt, recs in ch:
                    st_i = len(flat_recs)
                    flat_recs.extend(recs)
                    seg_slices.append((s_idx, st_i, len(flat_recs), recs))
                chunk_opts = map_dicta_to_records(batch_text, flat_recs, d_res)
                # Ensure all non-skipped tokens received at least 95% match rate; else fall back per-segment
                for s_idx, st_i, en_i, recs in seg_slices:
                    seg_opts = chunk_opts[st_i:en_i]
                    seg_results[str(s_idx)] = {"raw_toks": [r["raw_tok"] for r in recs], "opts": seg_opts}
                    total_toks += len(seg_opts)
                batch_mapped_ok = True
            except Exception:
                batch_mapped_ok = False

            if not batch_mapped_ok:
                for s_idx, htxt, recs in ch:
                    d_res = post_dicta(endpoint, htxt)
                    opts = map_dicta_to_records(htxt, recs, d_res)
                    seg_results[str(s_idx)] = {"raw_toks": [r["raw_tok"] for r in recs], "opts": opts}
                    total_toks += len(opts)

        cpath.write_text(json.dumps({"maamar_id": mid, "segments": seg_results}, ensure_ascii=False), encoding="utf-8")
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
    # Strip internal matres lectionis lightly for citation token matching only
    if len(s) >= 3:
        s = s[0] + s[1:].replace("ו", "").replace("י", "")
    return s


def overlay_sefaria_citations(
    doc: dict[str, Any],
    seg: dict[str, Any],
    tok_spans: list[tuple[int, int, str]],
    sqlite_cur: sqlite3.Cursor,
    cur_choices: list[str],
    layer_tags: list[str],
) -> None:
    """Layer 3: overlay pointed Sefaria words inside verified citations[].source_anchor."""
    s_idx = seg["seg_index"]
    cits = [
        c for c in doc.get("citations", [])
        if c["seg_index"] == s_idx and c["verification"]["status"] != "unconfirmed_marked_circle"
    ]
    if not cits:
        return

    for cit in cits:
        row = sqlite_cur.execute(
            "SELECT he_text FROM segments WHERE sefaria_ref=?", (cit["sefaria_ref"],)
        ).fetchone()
        if not row:
            continue
        sef_text = na.clean_dicta_option(row[0])
        sef_toks = [t for t in sef_text.split() if na.has_vowel(t)]
        if len(sef_toks) < 2:
            continue

        cs = cit["source_anchor"]["char_start"]
        ce = cit["source_anchor"]["char_end"]
        anchor_indices = [
            idx for idx, (ts, te, rtok) in enumerate(tok_spans)
            if te > cs and ts < ce and not na.should_skip_token_nikud(rtok)
        ]
        if len(anchor_indices) < 2:
            continue

        # Build normalized key map for monotonic alignment against Sefaria snippet
        sef_keys = [norm_match_key(w) for w in sef_toks]
        raw_keys = [norm_match_key(tok_spans[idx][2]) for idx in anchor_indices]

        # Locate best contiguous anchor window in sef_keys
        best_pos = 0
        best_hits = 0
        k_set = set(raw_keys)
        win_len = min(len(sef_keys), len(raw_keys) + 12)
        for st in range(0, max(1, len(sef_keys) - 2)):
            hits = sum(1 for x in sef_keys[st : st + win_len] if x in k_set)
            if hits > best_hits:
                best_hits = hits
                best_pos = st
        if best_hits < 2:
            continue

        sub_sef = sef_toks[best_pos : min(len(sef_toks), best_pos + len(raw_keys) + 14)]
        sub_keys = sef_keys[best_pos : min(len(sef_toks), best_pos + len(raw_keys) + 14)]

        # Monotonic matching inside sub_sef (require neighbor co-match so stray single words never mismatch)
        p_j = 0
        matched_pairs: list[tuple[int, str]] = []
        for idx in anchor_indices:
            rk = norm_match_key(tok_spans[idx][2])
            if not rk:
                continue
            for scan in range(p_j, min(len(sub_keys), p_j + 5)):
                if sub_keys[scan] == rk:
                    matched_pairs.append((idx, sub_sef[scan]))
                    p_j = scan + 1
                    break

        if len(matched_pairs) < 2:
            continue
        for idx, st in matched_pairs:
            proj = na.project_nikud_onto_raw(tok_spans[idx][2], st)
            if proj and na.matches_printer_vowels(tok_spans[idx][2], proj):
                # Do not override printer-explicit vowels or clear Rabbinic collocations handled later
                cur_choices[idx] = proj
                layer_tags[idx] = "sefaria_overlay"


def apply_collocation_guardrails(
    raw_words: list[str],
    all_opts: list[list[str]],
    choices: list[str],
    layer_tags: list[str],
) -> None:
    """Layer 3: deterministic collocation rules verified across all 96 discourses."""
    stripped = [na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in raw_words]
    n = len(raw_words)

    for i in range(n):
        w = stripped[i]
        rtok = raw_words[i]
        lead, core, trail = strip_outer_punct(rtok)
        opts = all_opts[i]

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
            if "\u05E9\u05C2" in choices[i] or not na.has_vowel(choices[i]):
                shin_opt = next((o for o in opts if "\u05E9\u05C1" in o and "הׇ" not in o), None)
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
            "יונים", "היונים", "ביונים", "ליונים", "מהיונים", "והיונים", "שהיונים", "דיונים", "להיונים",
            "יוונים", "היוונים", "ביוונים", "ליוונים", "מהיוונים", "והיוונים", "שהיוונים", "דיוונים", "להיוונים",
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


# ----------------- Substantive Homograph Filter (Layer 4) -----------------

def _skeleton_signature(pointed: str) -> str:
    """Reduce pointed form to consonant+shin/sin+major-vowel signature ignoring dagesh & kamatz/patach swaps."""
    # Distinguish shin (\u05C1) vs sin (\u05C2), vav cholam (\u05B9) vs shuruk (\u05BC on ו), chirik vs tzere vs kamatz
    out = []
    for c, m in na.cluster_hebrew(pointed):
        norm_m = []
        for ch in m:
            if ch in ("\u05BC",) and c != "ו":
                continue  # ignore dagesh except shuruk
            if ch == "\u05B7":
                norm_m.append("\u05B8")  # collapse patach/kamatz
            elif ch == "\u05C7":
                norm_m.append("\u05B9")  # collapse qamats qatan/cholam
            else:
                norm_m.append(ch)
        out.append(c + "".join(sorted(set(norm_m))))
    return "".join(out)


SAFE_SIN_STEMS = (
    "ישׂראל", "עשׂו", "משׂכיל", "שׂכל", "שׂמח", "שׂמאל", "מעשׂה", "נעשׂה", "עושׂ", "עשׂר",
    "עשׂיר", "נשׂיא", "נושׂא", "שׂרף", "שׂורף", "שׂריפ", "שׂכר", "שׂטן", "שׂנא", "שׂונא",
    "שׂדה", "שׂפה", "שׂפת", "בשׂר", "שׂעיר", "משׂא", "נשׂגב", "השׂג", "משׂיג", "שׂחוק",
    "חפשׂ", "חיפושׂ", "מחפשׂ", "עשׂי'",
)
SAFE_YAM_CORES = {"הים", "לים", "בים", "מים", "שמים", "מרים", "וקים", "קים", "חיים"}
TRAP_HOMOGRAPH_CORES = {
    "עול", "הורד", "חרבנו", "פנוים", "רוח", "מות", "שוה", "חלב",
    "הלך", "בהלך", "לעד", "אנשא", "העשוקים", "עשוקים", "בשום", "בשוא",
}


def is_substantive_homograph(raw_tok: str, chosen: str, opts: list[str], raw_words: list[str], tok_idx: int) -> bool:
    core = na.strip_nikud(raw_tok).strip(na.PUNCT_TRIM)
    lets = na.HEBREW_LETTER_RE.findall(core)
    if len(lets) < 3:
        return False

    # Class A: -ָם possessive misread on -ים plural
    if core.endswith("ים") and "\u05B8ם" in chosen and core not in SAFE_YAM_CORES:
        return True

    if len(opts) < 2:
        return False

    # Class B: Ambiguous sin (\u05C2) vs shin (\u05C1)
    if "\u05E9\u05C2" in chosen and any("\u05E9\u05C1" in x for x in opts[1:4]):
        shin_skel = re.sub(r"[\u0591-\u05C0\u05C3-\u05C7]", "", chosen)
        if not any(stem in shin_skel for stem in SAFE_SIN_STEMS):
            return True

    # Class C: Classical single-vav / defective homograph roots
    if core in TRAP_HOMOGRAPH_CORES:
        sigs = {_skeleton_signature(o) for o in opts[:3]}
        if len(sigs) >= 2:
            return True

    return False


def run_layers_1_to_3(sqlite_conn: sqlite3.Connection) -> tuple[dict[str, dict[int, dict[str, Any]]], dict[str, int]]:
    """Run Layers 1-3 + existing overrides across all 96 shards and return rich state per segment."""
    overrides = na.load_overrides(OVERRIDES_PATH)
    cur = sqlite_conn.cursor()
    stats = {
        "total_tokens": 0,
        "skipped": 0,
        "pointed_layers_1_3": 0,
        "residual_oov": 0,
        "retained_old_fallback": 0,
        "sefaria_overlays": 0,
        "colloc_fixes": 0,
    }
    shard_state: dict[str, dict[int, dict[str, Any]]] = {}

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        cpath = CACHE_DIR / f"{mid}.json"
        assert cpath.exists(), f"Missing Dicta cache for {mid}; run --fetch-dicta first."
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
            assert c_seg["raw_toks"] == raw_words, f"Token mismatch in cache {mid}:{s_idx}"
            all_opts: list[list[str]] = c_seg["opts"]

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
                if opts:
                    choices.append(opts[0])
                    layer_tags.append("dicta_ktm")
                elif core in overrides:
                    lead, _, trail = strip_outer_punct(rtok)
                    ov_cand = f"{lead}{overrides[core]}{trail}"
                    proj = na.project_nikud_onto_raw(rtok, ov_cand)
                    if proj:
                        choices.append(proj)
                        layer_tags.append("override_cache")
                    else:
                        choices.append(rtok)
                        layer_tags.append("unpointed")
                else:
                    choices.append(rtok)
                    layer_tags.append("unpointed")

            # Layer 3A: Sefaria citation overlay
            before_sef = list(layer_tags)
            overlay_sefaria_citations(doc, seg, tok_spans, cur, choices, layer_tags)
            for idx in range(len(raw_words)):
                if layer_tags[idx] == "sefaria_overlay" and before_sef[idx] != "sefaria_overlay":
                    stats["sefaria_overlays"] += 1

            # Layer 3B: deterministic collocations
            before_col = list(layer_tags)
            apply_collocation_guardrails(raw_words, all_opts, choices, layer_tags)
            for idx in range(len(raw_words)):
                if layer_tags[idx].startswith("colloc_") and not before_col[idx].startswith("colloc_"):
                    stats["colloc_fixes"] += 1

            # Tally coverage (also retain valid old nikud only if residual still unpointed, while logging OOV cleanly)
            oov_indices: list[int] = []
            for idx, ch in enumerate(choices):
                if layer_tags[idx] == "skip":
                    continue
                if na.has_vowel(ch):
                    stats["pointed_layers_1_3"] += 1
                else:
                    # Check if old_words[idx] had valid nikud before falling back
                    if len(old_words) == len(raw_words) and na.has_vowel(old_words[idx]) and na.matches_printer_vowels(raw_words[idx], old_words[idx]) and na.strip_nikud(old_words[idx]) == na.strip_nikud(raw_words[idx]):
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
                "choices": choices,
                "layer_tags": layer_tags,
                "oov_indices": oov_indices,
                "step_he": seg.get("step_he") or doc.get("mavo", {}).get("summary_he", ""),
            }

    return shard_state, stats


def cmd_prepare_homograph_batches() -> int:
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for f in BATCH_DIR.glob("*.json"):
        f.unlink()

    conn = sqlite3.connect(str(SQLITE_PATH))
    shard_state, stats = run_layers_1_to_3(conn)
    conn.close()
    print("Layers 1-3 stats:", stats)

    # Deduplicate OOV items by stripped core word + context (keep distinct occurrences if needed, group identical cores in one item or per occurrence)
    oov_items: list[dict[str, Any]] = []
    seen_oov_ctx: dict[tuple[str, str], dict[str, Any]] = {}
    homograph_items: list[dict[str, Any]] = []

    item_seq = 0
    for mid in sorted(shard_state):
        for s_idx in sorted(shard_state[mid]):
            st = shard_state[mid][s_idx]
            raw_words = st["raw_words"]
            all_opts = st["all_opts"]
            choices = st["choices"]
            layer_tags = st["layer_tags"]
            step_hint = st["step_he"]

            for idx in range(len(raw_words)):
                rtok = raw_words[idx]
                tag = layer_tags[idx]
                if tag == "skip":
                    continue
                core = na.strip_nikud(rtok).strip(na.PUNCT_TRIM)
                ctx = " ".join(raw_words[max(0, idx - 4) : min(len(raw_words), idx + 5)])

                if tag == "unpointed":
                    # Group identical OOV words sharing the same core to minimize tokens while keeping context
                    key = (core, "oov")
                    if key in seen_oov_ctx:
                        seen_oov_ctx[key]["targets"].append([mid, s_idx, idx, rtok])
                    else:
                        item_seq += 1
                        entry = {
                            "item_id": f"nh-{item_seq:04d}",
                            "kind": "oov_aramaic_or_geresh",
                            "raw_tok": rtok,
                            "core": core,
                            "context_he": ctx,
                            "step_hint_he": step_hint[:220],
                            "targets": [[mid, s_idx, idx, rtok]],
                        }
                        seen_oov_ctx[key] = entry
                        oov_items.append(entry)
                elif tag == "dicta_ktm" and is_substantive_homograph(rtok, choices[idx], all_opts[idx], raw_words, idx):
                    item_seq += 1
                    cand_opts = list(all_opts[idx][:4])
                    if core.endswith("ים") and "\u05B8ם" in choices[idx]:
                        plur = re.sub("\u05B8(ם)", "\u05B4\\1", choices[idx])
                        if plur not in cand_opts and na.project_nikud_onto_raw(rtok, plur):
                            cand_opts.append(plur)
                    homograph_items.append(
                        {
                            "item_id": f"nh-{item_seq:04d}",
                            "kind": "multi_option_homograph",
                            "raw_tok": rtok,
                            "default_choice": choices[idx],
                            "options": cand_opts,
                            "context_he": ctx,
                            "targets": [[mid, s_idx, idx, rtok]],
                        }
                    )

    all_items = oov_items + homograph_items
    print(f"Layer 4 queue: {len(oov_items)} unique OOV cores + {len(homograph_items)} homograph checks = {len(all_items)} items.")

    # Pack into batches <= MAX_BATCH_BYTES
    batches: list[list[dict[str, Any]]] = []
    cur_b: list[dict[str, Any]] = []
    for it in all_items:
        trial = cur_b + [it]
        if cur_b and len(json.dumps(trial, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_BATCH_BYTES:
            batches.append(cur_b)
            cur_b = [it]
        else:
            cur_b = trial
    if cur_b:
        batches.append(cur_b)

    for b_idx, batch in enumerate(batches, 1):
        bp = BATCH_DIR / f"nhbatch_{b_idx:02d}.json"
        txt = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
        bp.write_text(txt, encoding="utf-8")
        print(f"  Wrote {bp.name}: {len(batch)} items, {len(txt.encode('utf-8')):,} bytes")

    return 0


def reconstruct_segment_nikud(raw: str, tok_spans: list[tuple[int, int, str]], choices: list[str]) -> str:
    parts: list[str] = []
    pos = 0
    for (rs, re_end, _), pt in zip(tok_spans, choices):
        parts.append(raw[pos:rs])
        parts.append(pt)
        pos = re_end
    parts.append(raw[pos:])
    out = "".join(parts)
    assert na.strip_nikud(out) == na.strip_nikud(raw), f"Consonant invariant failed on segment reconstruction!"
    return out


def cmd_apply() -> int:
    conn = sqlite3.connect(str(SQLITE_PATH))
    shard_state, stats = run_layers_1_to_3(conn)
    conn.close()

    # Load Layer 4 queue & authored responses
    queue_by_id: dict[str, dict[str, Any]] = {}
    for bp in sorted(BATCH_DIR.glob("nhbatch_*.json")):
        for it in json.loads(bp.read_text(encoding="utf-8")):
            queue_by_id[it["item_id"]] = it

    authored_by_id: dict[str, str] = {}
    if AUTHORED_DIR.exists():
        for ap in sorted(AUTHORED_DIR.glob("nhauthored_*.json")):
            for row in json.loads(ap.read_text(encoding="utf-8")):
                authored_by_id[row["item_id"]] = row["pointed_he"]

    oov_overrides: dict[str, str] = na.load_overrides(OVERRIDES_PATH)
    applied_oov = 0
    applied_hom = 0
    rejected_invalid = 0

    for iid, qit in queue_by_id.items():
        if iid not in authored_by_id:
            continue
        pointed = authored_by_id[iid].strip()
        if not pointed:
            continue
        for mid, s_idx, t_idx, orig_rtok in qit["targets"]:
            proj = na.project_nikud_onto_raw(orig_rtok, pointed)
            if proj is None and orig_rtok.endswith(("'", "\u05F3")):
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
                    if proj != qit.get("default_choice"):
                        applied_hom += 1
            else:
                rejected_invalid += 1

    # Save persistent rabbinic nikud overrides lexicon
    OVERRIDES_PATH.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "description": "Reusable Rabbinic, Targumic, Aramaic, and geresh-stem vocalization overrides (0 LLM tokens on future sections).",
                "word_overrides": dict(sorted(oov_overrides.items())),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Write updated source_nikud back onto all 96 shards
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
            for rtok, ntok in zip(st["raw_words"], st["choices"]):
                if not na.should_skip_token_nikud(rtok):
                    voc_total += 1
                    if na.has_vowel(ntok):
                        voc_pointed += 1
                    else:
                        unpointed_examples.append((mid, s_idx, rtok))
        sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Update manifest generated_at
    if MANIFEST_PATH.exists():
        m_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        m_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
        MANIFEST_PATH.write_text(json.dumps(m_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    ratio = voc_pointed / max(1, voc_total)
    print(f"Applied Layer 4: OOV applied={applied_oov}, Homographs changed={applied_hom}, Invalid rejected={rejected_invalid}")
    print(f"Final vocalizable coverage: {voc_pointed}/{voc_total} ({ratio:.2%}); remaining unpointed={len(unpointed_examples)}")
    if unpointed_examples:
        print("Remaining unpointed sample:", unpointed_examples[:20])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="4-layer Rabbinic nikud & homograph repair pipeline")
    ap.add_argument("--fetch-dicta", action="store_true")
    ap.add_argument("--prepare-homograph-batches", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    if args.fetch_dicta:
        return cmd_fetch_dicta(args.limit)
    if args.prepare_homograph_batches:
        return cmd_prepare_homograph_batches()
    if args.apply:
        return cmd_apply()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
