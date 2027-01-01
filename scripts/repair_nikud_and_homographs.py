"""Four-layer Rabbinic nikud repair and homograph disambiguation across all 96 shards."""

from __future__ import annotations

import argparse
import atexit
import concurrent.futures
import difflib
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from contextlib import ExitStack
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import nikud_aligner as na
from smlib import net as smnet
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from smlib.blind import gate
from smlib.hebrew_norm import (
    STOPWORDS_HE,
    expand_search_abbreviations,
    fold_final_letters,
    is_phonologically_impossible_nikud,
    is_valid_proclitic_prefix,
    norm_quotes,
    norm_search_text,
    matches_with_proclitics,
    point_proclitic_prefix,
    preserves_proclitic_grammatical_feature,
    repair_impossible_phonological_nikud,
    skeleton_vav_yod,
    strip_proclitic_prefix,
    strip_proclitics,
    strip_spurious_leading_dagesh,
)
from smlib.hebrew_text import (
    DIACRITICS_RE,
    canonicalize_pointed_hebrew_key,
    normalize_pointed_hebrew_surface,
    strip_diacritics,
    strip_outer_punct,
)
from smlib.io import atomic_write_json, get_sqlite_corpus_epoch, open_sqlite, safe_slug
from smlib.logging_utils import get_logger
from smlib.parallel import resolve_sqlite_file_path, resolve_worker_count, run_process_map
from smlib.schemas import JsonObject

log = get_logger("repair_nikud_and_homographs")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"
LOCAL_DB = ROOT / "local_db"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
NAKDAN_RAW_DIR = LOCAL_DB / "sefaria_raw" / "nakdan"
CACHE_DIR = LOCAL_DB / "nakdan_ktivmale_cache"
BATCH_DIR = LOCAL_DB / "nikud_homograph_batches"
AUTHORED_DIR = LOCAL_DB / "nikud_homograph_authored"
OVERRIDES_PATH = LOCAL_DB / "rabbinic_nikud_overrides.json"
CONTEXTUAL_OVERRIDES_PATH = LOCAL_DB / "nikud_contextual_overrides.json"
RABBINIC_RULES_PATH = LOCAL_DB / "rabbinic_nikud_rules.json"
PROVENANCE_PATH = LOCAL_DB / "nikud_overlay_provenance.json"

_PAUSAL_CANTILLATION_RE = re.compile(r"[\u0591\u05C3]")
_SHINGLE_INDEX_CACHE: dict[tuple[str, int], dict[tuple[str, ...], list[tuple[str, list[str]]]]] = {}
_SHADOW_IDIOM_CACHE: dict[tuple[str, int], dict[tuple[str, str], tuple[str, list[str]]]] = {}


# Strictly prefix-free function/stopword stems (matched with 0-3 proclitics via smlib.hebrew_norm).
_SHADOW_IDIOM_STOPWORDS: frozenset[str] = STOPWORDS_HE | frozenset(
    {
        "את",
        "הוא",
        "היא",
        "הם",
        "הן",
        "זה",
        "זו",
        "זאת",
        "אלה",
        "אלו",
        "עד",
        "מה",
        "מי",
        "כל",
        "לו",
        "בו",
        "בה",
        "לה",
        "להם",
        "להן",
        "מהם",
        "מהן",
        "אלא",
        "מאד",
        "מאוד",
        "אשר",
        "הנה",
        "היה",
        "היתה",
        "היו",
        "יהיה",
        "עצמו",
        "עצמם",
        "אליו",
        "עליו",
        "עליהם",
        "אותו",
        "אותה",
        "אותם",
        "אותן",
        "ממנו",
        "אף",
        "בני",
        "ימי",
    }
)


def _is_shadow_stopword(tok: str) -> bool:
    return tok in _SHADOW_IDIOM_STOPWORDS or matches_with_proclitics(tok, _SHADOW_IDIOM_STOPWORDS)


def _shadow_idiom_token_key(tok: str, *, allow_strip_vav: bool = False) -> str:
    """Exact consonantal key for 2-word idioms (optionally stripping only leading conjunction `ו`)."""
    core = strip_diacritics(tok or "").strip(na.PUNCT_TRIM)
    if not core or re.search(r"[^\u05D0-\u05EA]", core):
        return ""
    if allow_strip_vav and len(core) >= 4 and core.startswith("ו"):
        return core[1:]
    return core


def _strip_optional_vav_pointed(tok: str) -> str:
    """Strip only a leading conjunction `ו` from a pointed token and clean any orphaned dagesh."""
    cons = strip_diacritics(tok)
    if len(cons) >= 4 and cons.startswith("ו"):
        i = 1
        while i < len(tok) and DIACRITICS_RE.match(tok[i]):
            i += 1
        return strip_spurious_leading_dagesh(tok[i:])
    return strip_spurious_leading_dagesh(tok)


def build_shadow_idiom_index(
    sqlite_cur: sqlite3.Cursor,
    *,
    categories: tuple[str, ...] = ("tanach", "siddur", "mishnah_tosefta"),
) -> dict[tuple[str, str], tuple[str, list[str]]]:
    """Build a high-precision consensus 2-word idiom nikud index from pointed canonical Tanach/Siddur texts.

    Requires BOTH tokens to be non-stopwords, matches exact consonants (allowing only optional
    leading conjunction `ו` on token 0, never lossy vav/yod collapsing or arbitrary proclitic
    swaps), requires >= 2 canonical witnesses with >= 0.85 agreement, and rejects phonologically
    impossible forms.
    """
    db_file = next(
        (str(row[2] or "") for row in sqlite_cur.execute("PRAGMA database_list").fetchall() if row[1] == "main"),
        "",
    )
    cache_key: tuple[str, int] | None = None
    if db_file:
        epoch = get_sqlite_corpus_epoch(sqlite_cur.connection)
        cache_key = (f"idiom_v2:{Path(db_file).resolve()}:{','.join(categories)}", epoch)
        if cache_key in _SHADOW_IDIOM_CACHE:
            return _SHADOW_IDIOM_CACHE[cache_key]

    cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(segments)").fetchall()}
    cat_set = set(categories)
    wc_cond = "AND word_count <= 2500" if "word_count" in cols else ""
    base_cat_cond = (
        "category IN ('tanach', 'siddur', 'mishnah_tosefta')"
        if cat_set <= {"tanach", "siddur", "mishnah_tosefta"}
        else "1=1"
    )
    rows_raw = sqlite_cur.execute(
        f"SELECT sefaria_ref, category, he_text FROM segments WHERE {base_cat_cond} {wc_cond}",
    ).fetchall()
    rows = [(sr, ht_v) for sr, cat_v, ht_v in rows_raw if str(cat_v or "") in cat_set]

    counts: dict[tuple[str, str], Counter[tuple[str, str]]] = defaultdict(Counter)
    sample_ref: dict[tuple[str, str], str] = {}
    for sref, he_txt in rows:
        if not he_txt or ("word_count" not in cols and len(str(he_txt).split()) > 2500):
            continue
        cleaned = na.clean_sefaria_for_alignment(str(he_txt).replace("\u05be", " "))
        toks = [t for t in cleaned.split() if na.has_vowel(t)]
        for idx in range(len(toks) - 1):
            _, c0, _ = strip_outer_punct(toks[idx])
            _, c1, _ = strip_outer_punct(toks[idx + 1])
            k0_exact = _shadow_idiom_token_key(c0, allow_strip_vav=False)
            k0_novav = _shadow_idiom_token_key(c0, allow_strip_vav=True)
            k1 = _shadow_idiom_token_key(c1, allow_strip_vav=False)
            if not k0_exact or not k1 or len(k0_exact) < 2 or len(k1) < 2:
                continue
            if len(k0_exact) + len(k1) < 5:
                continue
            if _is_shadow_stopword(k0_exact) or _is_shadow_stopword(k0_novav) or _is_shadow_stopword(k1):
                continue
            p0_exact = strip_spurious_leading_dagesh(c0)
            p1 = strip_spurious_leading_dagesh(c1)
            if is_phonologically_impossible_nikud(p0_exact, k1) or is_phonologically_impossible_nikud(p1):
                continue
            sig_exact = (k0_exact, k1)
            counts[sig_exact][(p0_exact, p1)] += 1
            sample_ref.setdefault(sig_exact, str(sref))
            if k0_novav != k0_exact and len(k0_novav) >= 3:
                p0_novav = _strip_optional_vav_pointed(c0)
                if not is_phonologically_impossible_nikud(p0_novav, k1):
                    sig_nv = (k0_novav, k1)
                    counts[sig_nv][(p0_novav, p1)] += 1
                    sample_ref.setdefault(sig_nv, str(sref))

    idiom_idx: dict[tuple[str, str], tuple[str, list[str]]] = {}
    for sig, cnt in counts.items():
        total = sum(cnt.values())
        top_pair, top_freq = cnt.most_common(1)[0]
        if total >= 2 and (top_freq / total) >= 0.85:
            idiom_idx[sig] = (sample_ref[sig], [top_pair[0], top_pair[1]])
    if cache_key is not None:
        _SHADOW_IDIOM_CACHE.clear()
        _SHADOW_IDIOM_CACHE[cache_key] = idiom_idx
    return idiom_idx


def overlay_shadow_idioms(
    tok_spans: list[tuple[int, int, str]],
    idiom_index: dict[tuple[str, str], tuple[str, list[str]]],
    cur_choices: list[str],
    layer_tags: list[str],
    *,
    provenance_out: JsonObject | None = None,
    prov_prefix: str = "",
) -> int:
    """Overlay canonical Tanach/Siddur 2-word idiom vocalization (`סוּר מֵרָע`, `עֲשֵׂה טוֹב`) with exact consonant safety."""
    if not idiom_index or len(tok_spans) < 2:
        return 0
    raw_words = [t[2] for t in tok_spans]
    keys_exact = [
        "" if na.should_skip_token_nikud(w) else _shadow_idiom_token_key(w, allow_strip_vav=False) for w in raw_words
    ]
    applied = 0
    for i in range(len(tok_spans) - 1):
        k0, k1 = keys_exact[i], keys_exact[i + 1]
        if not k0 or not k1:
            continue
        hit = idiom_index.get((k0, k1))
        if not hit:
            k0_nv = _shadow_idiom_token_key(raw_words[i], allow_strip_vav=True)
            if k0_nv and k0_nv != k0:
                hit = idiom_index.get((k0_nv, k1))
        if not hit:
            continue
        sref, src_toks = hit
        for k in range(2):
            idx = i + k
            if layer_tags[idx] in (
                "skip",
                "sefaria_overlay",
                "shingle_overlay",
                "canonical_repeat_overlay",
                "ctx_override",
            ):
                continue
            rtok = raw_words[idx]
            st_tok = src_toks[k]
            proj = na.project_nikud_onto_raw(rtok, st_tok)
            if (
                proj is None
                and k == 0
                and keys_exact[idx].startswith("ו")
                and len(keys_exact[idx]) == len(strip_diacritics(st_tok)) + 1
            ):
                proj = na.project_proclitic_root_nikud(rtok, st_tok)
            if not proj:
                continue
            lead_p, core_p, trail_p = strip_outer_punct(proj)
            clean_core = strip_spurious_leading_dagesh(core_p)
            clean_p = f"{lead_p}{clean_core}{trail_p}"
            nxt_c = keys_exact[idx + 1] if idx + 1 < len(keys_exact) else ""
            if (
                na.has_vowel(clean_p)
                and na.strip_nikud(clean_p) == na.strip_nikud(rtok)
                and na.matches_printer_vowels(rtok, clean_p)
                and not is_phonologically_impossible_nikud(clean_core, nxt_c)
            ):
                if cur_choices[idx] != clean_p:
                    applied += 1
                cur_choices[idx] = clean_p
                layer_tags[idx] = "shadow_idiom_overlay"
                if provenance_out is not None and prov_prefix:
                    provenance_out[f"{prov_prefix}:{idx}"] = {
                        "layer": "shadow_idiom_overlay",
                        "source_ref": sref,
                        "pointed": clean_p,
                    }
    return applied


DICTA_ENDPOINTS = list(na.DICTA_ENDPOINTS)

MAX_CHUNK_CHARS = 2400
MAX_BATCH_BYTES = 41500

# Prefix-free modern doubled-letter spellings present in mavo/step_he context (expanded cleanly with valid proclitics).
_CANONICAL_DOUBLED_BASES: dict[str, tuple[str, tuple[str, ...]]] = {
    "שלוה": ("שלווה", ("", "ב", "ה", "ו", "ל", "מ", "כ", "שה")),
    "פנוים": ("פנויים", ("", "ו", "ה", "ש")),
    "ראוים": ("ראויים", ("", "ו", "ה", "ש")),
    "תלוים": ("תלויים", ("", "ו", "ה", "ש")),
    "מצוים": ("מצויים", ("", "ו", "ה", "ש")),
    "מתאוים": ("מתאווים", ("", "ו", "ה", "ש")),
    "חרבנו": ("חורבנו", ("",)),
    "מרוים": ("מרווים", ("",)),
    "מונים": ("מוניים", ("",)),
    "יון": ("יוון", ("", "ב", "ל", "מ")),
    "פלסופים": ("פילוסופים", ("", "ה")),
}
MODERN_DOUBLED_PAIRS: dict[str, list[str]] = {
    f"{pref}{base}": [f"{pref}{dbl}"] for base, (dbl, prefs) in _CANONICAL_DOUBLED_BASES.items() for pref in prefs
}


def build_segment_hint(raw_text: str, context_hint_he: str) -> tuple[str, list[JsonObject]]:
    """
    Tokenize raw_text into whitespace tokens and construct Layer 2 + geresh hint text
    using Option C mavo/step/gloss context and static Rabbinic homograph rules.
    Returns (hint_text, token_records) preserving exact 1-to-1 correspondence.
    """
    hint_words = {na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in context_hint_he.split()}
    raw_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw_text)]
    raw_stripped = [na.strip_nikud(t[2]).strip(na.PUNCT_TRIM) for t in raw_spans]

    pieces: list[str] = []
    records: list[JsonObject] = []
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


_DICTA_RATE_LIMITER = smnet.HostRateLimiter(rate_per_sec=3.0, burst=5)


def post_dicta(endpoint: str, text: str, retries: int = 5) -> list[JsonObject]:
    body = {
        "task": "nakdan",
        "genre": "rabbinic",
        "data": text,
        "addmorph": True,
        "keepqq": True,
        "keepktivmale": True,
        "keepmetagim": False,
    }
    res = smnet.http_post_json(
        endpoint,
        body,
        headers={"Content-Type": "application/json", "User-Agent": "ShemMiShmuel/1.0"},
        max_retries=retries,
        timeout=45,
        rate_limiter=_DICTA_RATE_LIMITER,
        retry_non_idempotent=True,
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


def _extract_opt_and_morph(raw_o: Any, span_item: JsonObject | None = None) -> tuple[str, dict[str, str]]:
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
    records: list[JsonObject],
    dicta_res: list[JsonObject],
) -> tuple[list[list[str]], list[list[dict[str, str]]]]:
    """Align Dicta response tokens by whitespace-group consonant matching back onto each hint record."""
    groups: list[list[JsonObject]] = []
    cur_g: list[JsonObject] = []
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

    aligned_groups: list[list[JsonObject]] = [[] for _ in records]
    if g_strs == r_strs:
        aligned_groups = groups
    else:
        sm = difflib.SequenceMatcher(None, r_strs, g_strs, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal" or (tag == "replace" and (i2 - i1) == (j2 - j1)):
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


def map_dicta_to_records(hint_text: str, records: list[JsonObject], dicta_res: list[JsonObject]) -> list[list[str]]:
    """Backward-compatible wrapper returning aligned candidate option strings per record."""
    opts, _ = map_dicta_to_records_with_morph(hint_text, records, dicta_res)
    return opts


def cmd_fetch_dicta(limit: int = 0, refresh_morph: bool = False) -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    endpoint = pick_working_endpoint()
    shard_files = sorted(SHARDS_DIR.rglob("*.json"))
    if limit > 0:
        shard_files = shard_files[:limit]

    todo: list[tuple[Path, JsonObject]] = []
    for sp in shard_files:
        doc = json.loads(sp.read_text(encoding="utf-8"))
        cpath = CACHE_DIR / f"{doc['maamar_id']}.json"
        if not cpath.exists():
            todo.append((cpath, doc))
        else:
            try:
                old = json.loads(cpath.read_text(encoding="utf-8"))
                old_ver = int(old.get("schema_version", 1))
                old_segs = old.get("segments") or {}
                need_fetch = old_ver < 3 if refresh_morph else False
                if not need_fetch:
                    for seg in doc.get("segments") or []:
                        skey = str(seg["seg_index"])
                        seg_sha = hashlib.sha256((seg.get("source_raw") or "").encode("utf-8")).hexdigest()
                        cseg = old_segs.get(skey)
                        if not cseg or (cseg.get("seg_raw_sha256") and cseg.get("seg_raw_sha256") != seg_sha):
                            need_fetch = True
                            break
                if need_fetch:
                    todo.append((cpath, doc))
            except (OSError, json.JSONDecodeError, ValueError):
                todo.append((cpath, doc))

    print(f"Dicta fetch: {len(shard_files)} shards total, {len(todo)} to fetch (refresh_morph={refresh_morph}).")
    if not todo:
        return 0

    def process_maamar(item: tuple[Path, JsonObject]) -> tuple[str, int]:
        cpath, doc = item
        mid = doc["maamar_id"]
        seg_payloads: list[tuple[int, str, list[JsonObject]]] = []
        mavo_txt = " ".join(
            [
                doc.get("mavo", {}).get("summary_he", ""),
                doc.get("mavo", {}).get("core_yesod", {}).get("statement_he", ""),
                doc.get("mavo", {}).get("avodah_takeaway_he", ""),
                " ".join(k.get("question_he", "") for k in doc.get("mavo", {}).get("kushyos", [])),
            ]
        )
        raw_by_idx = {int(s["seg_index"]): s.get("source_raw") or "" for s in doc["segments"]}
        for seg in doc["segments"]:
            sub_steps = " ".join(sb.get("step_he", "") for sb in (seg.get("editorial") or {}).get("sub_segments", []))
            gl_txt = " ".join(g.get("gloss_he", "") for g in seg.get("glosses_he", []))
            ctx_h = " ".join(x for x in (seg.get("step_he", ""), sub_steps, gl_txt, mavo_txt) if x)
            htxt, recs = build_segment_hint(seg["source_raw"], ctx_h)
            seg_payloads.append((seg["seg_index"], htxt, recs))

        seg_results: JsonObject = {}
        chunks: list[list[tuple[int, str, list[JsonObject]]]] = []
        cur: list[tuple[int, str, list[JsonObject]]] = []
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
                d_res = post_dicta(endpoint, batch_text)
                flat_recs: list[JsonObject] = []
                seg_slices: list[tuple[int, int, int, list[JsonObject]]] = []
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
                        "seg_raw_sha256": hashlib.sha256(raw_by_idx.get(s_idx, "").encode("utf-8")).hexdigest(),
                        "opts": seg_opts,
                        "morph": seg_morph,
                    }
                    total_toks += len(seg_opts)
                batch_mapped_ok = True
            except Exception as exc:
                log.debug("Dicta batch chunk fallback for %s: %s", mid, exc)
                batch_mapped_ok = False

            if not batch_mapped_ok:
                for s_idx, htxt_seg, recs in ch:
                    d_res = post_dicta(endpoint, htxt_seg)
                    opts, morph = map_dicta_to_records_with_morph(htxt_seg, recs, d_res)
                    seg_results[str(s_idx)] = {
                        "raw_toks": [r["raw_tok"] for r in recs],
                        "seg_raw_sha256": hashlib.sha256(raw_by_idx.get(s_idx, "").encode("utf-8")).hexdigest(),
                        "opts": opts,
                        "morph": morph,
                    }
                    total_toks += len(opts)

        atomic_write_json(cpath, {"maamar_id": mid, "schema_version": 3, "segments": seg_results}, indent=None)
        return mid, total_toks

    done_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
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
    s = strip_proclitics(na.strip_nikud(tok).strip(na.PUNCT_TRIM), max_strip=1, min_stem_len=3)
    if len(s) >= 3:
        s = s[0] + s[1:].replace("ו", "").replace("י", "")
    return s


_OVERLAY_STOPWORDS = {"את", "על", "אל", "כל", "כי", "לא", "הוא", "היא", "הם", "אשר", "של", "מן", "גם", "אם", "או"}


def _fetch_citation_source_text(
    cit: JsonObject,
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


def _is_pausal_contextual_shift(pausal_tok: str, cand_tok: str) -> bool:
    """True when `cand_tok` differs from `pausal_tok` only by a classical pausal vowel shift (e.g. אָרֶץ -> אֶרֶץ)."""
    if pausal_tok == cand_tok or strip_diacritics(pausal_tok) != strip_diacritics(cand_tok):
        return False
    p_clusters = na.cluster_hebrew(pausal_tok)
    c_clusters = na.cluster_hebrew(cand_tok)
    if len(p_clusters) != len(c_clusters):
        return False
    diffs = 0
    for (pb, pm), (cb, cm) in zip(p_clusters, c_clusters, strict=True):
        if pb != cb:
            return False
        if pm == cm:
            continue
        # Only allow qamatz <-> patach or qamatz <-> segol (preserving dagesh / shin-sin / other vowels)
        pm_v = "".join(na.VOWEL_ONLY_RE.findall(pm))
        cm_v = "".join(na.VOWEL_ONLY_RE.findall(cm))
        pm_other = na.VOWEL_ONLY_RE.sub("", pm)
        cm_other = na.VOWEL_ONLY_RE.sub("", cm)
        if pm_other != cm_other:
            return False
        if {pm_v, cm_v} not in ({"\u05b8", "\u05b7"}, {"\u05b8", "\u05b6"}):
            return False
        diffs += 1
    return 1 <= diffs <= 2


def _pausal_positions_in_raw_source(raw_source: str) -> list[bool]:
    """Return per-pointed-token bools indicating whether the raw Masoretic source had Etnachta/Sof-Pasuq."""
    clean_raw = re.sub(r"<[^>]+>", " ", raw_source or "").replace("&nbsp;", " ")
    out: list[bool] = []
    for raw_t in clean_raw.split():
        cleaned = na.clean_sefaria_for_alignment(raw_t)
        is_pausal = bool(_PAUSAL_CANTILLATION_RE.search(raw_t))
        out.extend(is_pausal for sub_t in cleaned.split() if na.has_vowel(sub_t))
    return out


def hydrate_maamar_nakdan_cache(
    maamar_id: str,
    doc: JsonObject,
    *,
    cache_dir: Path | None = None,
    nakdan_raw_dir: Path | None = None,
) -> Path | None:
    """Hydrate missing per-maamar `nakdan_ktivmale_cache/<mid>.json` offline from raw chapter Nakdan caches or `source_nikud`."""
    eff_cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    eff_nakdan_raw_dir = NAKDAN_RAW_DIR if nakdan_raw_dir is None else nakdan_raw_dir
    cpath = eff_cache_dir / f"{maamar_id}.json"
    if cpath.exists():
        return cpath

    sec_id = str(doc.get("section_id") or "")
    sec_slug = safe_slug(sec_id) if sec_id else ""
    alt_slug = re.sub(r"[^a-z0-9]+", "_", sec_id.lower()).strip("_") if sec_id else ""
    raw_by_cons: dict[str, list[str]] = {}
    if sec_slug and eff_nakdan_raw_dir.exists():
        cand_files = list(sorted(eff_nakdan_raw_dir.glob(f"nakdan_{sec_slug}_*.json")))
        if alt_slug and alt_slug != sec_slug:
            cand_files.extend(sorted(eff_nakdan_raw_dir.glob(f"nakdan_{alt_slug}_*.json")))
        for ch_file in dict.fromkeys(cand_files):
            try:
                ch_doc = json.loads(ch_file.read_text(encoding="utf-8"))
                for nk_seg in ch_doc.get("nikud") or []:
                    if isinstance(nk_seg, str) and nk_seg.strip():
                        cons_k = strip_diacritics(nk_seg)
                        raw_by_cons[cons_k] = [m.group(0) for m in re.finditer(r"\S+", nk_seg)]
            except (OSError, json.JSONDecodeError):
                continue

    segs_out: dict[str, JsonObject] = {}
    for seg in doc.get("segments") or []:
        s_idx = int(seg.get("seg_index") or 0)
        raw = str(seg.get("source_raw") or "")
        raw_toks = [m.group(0) for m in re.finditer(r"\S+", raw)]
        nk_toks = raw_by_cons.get(strip_diacritics(raw))
        if nk_toks is None or len(nk_toks) != len(raw_toks):
            existing_nk = str(seg.get("source_nikud") or "")
            cand_toks = [m.group(0) for m in re.finditer(r"\S+", existing_nk)]
            if len(cand_toks) == len(raw_toks) and strip_diacritics(existing_nk) == strip_diacritics(raw):
                nk_toks = cand_toks
            else:
                nk_toks = list(raw_toks)

        opts: list[list[str]] = []
        for rt, nt in zip(raw_toks, nk_toks, strict=True):
            if strip_diacritics(nt) == strip_diacritics(rt) and na.has_vowel(nt):
                opts.append([nt])
            else:
                opts.append([])
        segs_out[str(s_idx)] = {
            "raw_toks": raw_toks,
            "opts": opts,
            "morph": [[] for _ in raw_toks],
            "seg_raw_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        }

    if not segs_out:
        return None
    eff_cache_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        cpath,
        {"maamar_id": maamar_id, "schema_version": "1.0.0", "segments": segs_out},
        indent=None,
    )
    return cpath


def _shingle_token_key(tok: str) -> str:
    core = strip_diacritics(tok or "").strip(na.PUNCT_TRIM)
    norm = norm_search_text(expand_search_abbreviations(core))
    if not norm:
        return ""
    w = norm.split()[0]
    st = fold_final_letters(strip_proclitics(w, max_strip=1, min_stem_len=3))
    if len(st) >= 4 and st.endswith(("הנ", "ינ", "כנ", "תנ")):
        st = st[:-1] + "מ"
    sk = fold_final_letters(skeleton_vav_yod(st) or st)
    return sk


def build_tanach_shingle_index(
    sqlite_cur: sqlite3.Cursor,
    *,
    categories: tuple[str, ...] = ("tanach",),
) -> dict[tuple[str, ...], list[tuple[str, list[str]]]]:
    """Build an unambiguous 3-gram `skeleton_vav_yod` + `ם`/`ן`-folded index over pointed canonical segments."""
    db_file = next(
        (str(row[2] or "") for row in sqlite_cur.execute("PRAGMA database_list").fetchall() if row[1] == "main"),
        "",
    )
    cache_key: tuple[str, int] | None = None
    if db_file:
        epoch = get_sqlite_corpus_epoch(sqlite_cur.connection)
        cache_key = (f"{Path(db_file).resolve()}:{','.join(categories)}", epoch)
        if cache_key in _SHINGLE_INDEX_CACHE:
            return _SHINGLE_INDEX_CACHE[cache_key]

    cols = {str(r[1]) for r in sqlite_cur.execute("PRAGMA table_info(segments)").fetchall()}
    placeholders = ",".join("?" for _ in categories)
    if "word_count" in cols:
        rows = sqlite_cur.execute(
            f"SELECT sefaria_ref, he_text FROM segments WHERE category IN ({placeholders}) AND word_count <= 2500",
            categories,
        ).fetchall()
    else:
        rows = sqlite_cur.execute(
            f"SELECT sefaria_ref, he_text FROM segments WHERE category IN ({placeholders})",
            categories,
        ).fetchall()

    postings: dict[tuple[str, ...], list[tuple[str, list[str]]]] = defaultdict(list)
    for sref, he_txt in rows:
        if not he_txt or ("word_count" not in cols and len(str(he_txt).split()) > 2500):
            continue
        cleaned = na.clean_sefaria_for_alignment(he_txt)
        toks = [t for t in cleaned.split() if na.has_vowel(t)]
        keys = [_shingle_token_key(t) for t in toks]
        if len(toks) < 3:
            continue
        for i in range(len(toks) - 2):
            sig = (keys[i], keys[i + 1], keys[i + 2])
            if not all(sig):
                continue
            if sum(len(s) for s in sig) < 6:
                continue
            postings[sig].append((str(sref), toks[i : i + 3]))

    # Keep only unambiguous (single canonical ref) shingles
    clean_idx: dict[tuple[str, ...], list[tuple[str, list[str]]]] = {}
    for sig, plist in postings.items():
        refs = {r for r, _ in plist}
        if len(refs) == 1:
            clean_idx[sig] = [plist[0]]
    if cache_key is not None:
        _SHINGLE_INDEX_CACHE.clear()
        _SHINGLE_INDEX_CACHE[cache_key] = clean_idx
    return clean_idx


def overlay_uncited_shingles(
    tok_spans: list[tuple[int, int, str]],
    shingle_index: dict[tuple[str, ...], list[tuple[str, list[str]]]],
    cur_choices: list[str],
    layer_tags: list[str],
    *,
    all_opts: list[list[str]] | None = None,
    provenance_out: JsonObject | None = None,
    prov_prefix: str = "",
) -> int:
    """Overlay canonical Masoretic vocalization onto uncited Tanach 3-grams via `skeleton_vav_yod`."""
    if not shingle_index or len(tok_spans) < 3:
        return 0
    raw_words = [t[2] for t in tok_spans]
    keys = ["" if na.should_skip_token_nikud(w) else _shingle_token_key(w) for w in raw_words]
    applied = 0
    for i in range(len(tok_spans) - 2):
        sig = (keys[i], keys[i + 1], keys[i + 2])
        if not all(sig):
            continue
        hits = shingle_index.get(sig)
        if not hits:
            continue
        # Require >= 9 raw Hebrew letters across the 3 tokens to prevent short-word false matches
        raw_letters = sum(len(na.HEBREW_LETTER_RE.findall(strip_diacritics(raw_words[i + k]))) for k in range(3))
        if raw_letters < 9:
            continue
        sref, src_toks = hits[0]
        for k in range(3):
            idx = i + k
            if layer_tags[idx] in ("skip", "sefaria_overlay", "ctx_override"):
                continue
            rtok = raw_words[idx]
            st = src_toks[k]
            proj = na.project_nikud_onto_raw(rtok, st)
            if proj is None:
                proj = na.project_proclitic_root_nikud(rtok, st)
            if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                if cur_choices[idx] != proj:
                    applied += 1
                cur_choices[idx] = proj
                layer_tags[idx] = "shingle_overlay"
                if provenance_out is not None and prov_prefix:
                    provenance_out[f"{prov_prefix}:{idx}"] = {
                        "layer": "shingle_overlay",
                        "source_ref": sref,
                        "pointed": proj,
                    }
    return applied


def _extract_proclitic_stripped_pointed_stem(core: str, ch_core: str) -> tuple[str, str] | None:
    """If `ch_core` starts with a 1-letter proclitic (`ב/כ/ל/מ/ה/ו/ש/ד`) before a `>= 4`-letter stem, return `(stem_cons, stem_pointed)`."""
    if (
        len(core) < 5
        or not (is_valid_proclitic_prefix(core[:1]) or core[0] == "ד")
        or not re.fullmatch(r"[א-ת]+", core)
    ):
        return None
    cl = na.cluster_hebrew(ch_core)
    if len(cl) != len(core) or cl[0][0] != core[0]:
        return None
    stem_cons = core[1:]
    stem_pointed = strip_spurious_leading_dagesh("".join(c + mk for c, mk in cl[1:]))
    if not na.has_vowel(stem_pointed):
        return None
    return stem_cons, stem_pointed


def propagate_canonical_vocalization_in_maamar(
    seg_records: list[JsonObject],
    *,
    mid: str = "",
    provenance_out: JsonObject | None = None,
) -> int:
    """Propagate canonical-overlay vocalization to same-stem and proclitic-variant repeats in the maamar."""
    bigram_map: dict[tuple[str, str], set[str]] = defaultdict(set)
    next_bigram_map: dict[tuple[str, str], set[str]] = defaultdict(set)
    unigram_map: dict[str, set[str]] = defaultdict(set)
    proclitic_stem_map: dict[str, set[str]] = defaultdict(set)
    canonical_tags = ("sefaria_overlay", "shingle_overlay", "shadow_idiom_overlay")

    for rec in seg_records:
        raw_words = rec["raw_words"]
        choices = rec["choices"]
        tags = rec["layer_tags"]
        cores = [strip_diacritics(w).strip(na.PUNCT_TRIM) for w in raw_words]
        dual_counts: dict[tuple[str, str], int] = defaultdict(int)
        for core_d, ch_d in zip(cores, choices, strict=True):
            if not na.has_vowel(ch_d):
                continue
            _, chc_d, _ = strip_outer_punct(ch_d)
            st_d = _extract_proclitic_stripped_pointed_stem(core_d, chc_d)
            if st_d is not None and "ַיִם" in st_d[1]:
                dual_counts[st_d] += 1
        for (stc_d, stp_d), cnt_d in dual_counts.items():
            if cnt_d >= 3:
                proclitic_stem_map[stc_d].add(stp_d)
        for idx, (core, ch, tg) in enumerate(zip(cores, choices, tags, strict=True)):
            if tg not in canonical_tags or not na.has_vowel(ch):
                continue
            _, ch_core, _ = strip_outer_punct(ch)
            if len(na.HEBREW_LETTER_RE.findall(core)) < 2:
                continue
            unigram_map[core].add(ch_core)
            if len(core) >= 4 and re.fullmatch(r"[א-ת]+", core):
                # Record bare canonical dual `-ַיִם` or `>= 5`-letter nominal stems for proclitic projection (`כִּפְלַיִם` -> `הַכִּפְלַיִם`)
                if "ַיִם" in ch_core or (len(core) >= 5 and core.endswith(("ים", "ות"))):
                    proclitic_stem_map[core].add(strip_spurious_leading_dagesh(ch_core))
            stripped_stem = _extract_proclitic_stripped_pointed_stem(core, ch_core)
            if stripped_stem is not None:
                st_cons, st_p = stripped_stem
                if "ַיִם" in st_p or (len(st_cons) >= 5 and st_cons.endswith(("ים", "ות"))):
                    proclitic_stem_map[st_cons].add(st_p)
            if idx > 0 and cores[idx - 1]:
                bigram_map[(cores[idx - 1], core)].add(ch_core)
            if idx + 1 < len(cores) and cores[idx + 1]:
                next_bigram_map[(core, cores[idx + 1])].add(ch_core)

    propagated = 0
    _zachor_shamor_mention_prefs = frozenset({"", "ו", "ב", "ד", "מ", "ש", "וב", "וד", "ומ", "וש"})
    for rec in seg_records:
        s_idx = int(rec.get("seg_index") or 0)
        raw_words = rec["raw_words"]
        choices = rec["choices"]
        tags = rec["layer_tags"]
        cores = [strip_diacritics(w).strip(na.PUNCT_TRIM) for w in raw_words]

        # Detect intra-segment paired Shabbat dibrot `זָכוֹר` + `שָׁמוֹר` (excluding infinitive construct `לזכור`/`לשמור`)
        has_seg_zachor = any(
            (hit := strip_proclitic_prefix(c, ("זכור",), allow_leading_he_drop=False)) is not None
            and hit[0] in _zachor_shamor_mention_prefs
            for c in cores
        )
        has_seg_shamor = any(
            (hit := strip_proclitic_prefix(c, ("שמור",), allow_leading_he_drop=False)) is not None
            and hit[0] in _zachor_shamor_mention_prefs
            for c in cores
        )
        is_zachor_shamor_seg = has_seg_zachor and has_seg_shamor

        rec_opts = rec.get("all_opts")
        for idx, (rtok, core, ch, tg) in enumerate(zip(raw_words, cores, choices, tags, strict=True)):
            if tg in (
                "skip",
                "sefaria_overlay",
                "shingle_overlay",
                "shadow_idiom_overlay",
                "ctx_override",
                "override_cache",
            ) or tg.startswith(("colloc_", "valency_")):
                continue
            if len(na.HEBREW_LETTER_RE.findall(core)) < 2:
                continue
            tok_opts = rec_opts[idx] if isinstance(rec_opts, list) and idx < len(rec_opts) else ()
            distinct_tok_opts = {na.clean_dicta_option(o).strip(na.PUNCT_TRIM) for o in tok_opts if na.has_vowel(o)}
            is_polysemous_unigram = len(distinct_tok_opts) >= 2
            target_core = ""
            proj: str | None = None
            if idx > 0 and (cores[idx - 1], core) in bigram_map and len(bigram_map[(cores[idx - 1], core)]) == 1:
                target_core = next(iter(bigram_map[(cores[idx - 1], core)]))
            elif (
                idx + 1 < len(cores)
                and (core, cores[idx + 1]) in next_bigram_map
                and len(next_bigram_map[(core, cores[idx + 1])]) == 1
            ):
                target_core = next(iter(next_bigram_map[(core, cores[idx + 1])]))
            elif (
                not is_polysemous_unigram
                and len(na.HEBREW_LETTER_RE.findall(core)) >= 3
                and len(unigram_map.get(core, set())) == 1
            ):
                target_core = next(iter(unigram_map[core]))

            if target_core:
                lead, _, trail = strip_outer_punct(rtok)
                proj = na.project_nikud_onto_raw(rtok, f"{lead}{target_core}{trail}")
            elif (
                len(core) >= 5
                and (is_valid_proclitic_prefix(core[:1]) or core[0] == "ד")
                and len(proclitic_stem_map.get(core[1:], set())) == 1
            ):
                stem_target = next(iter(proclitic_stem_map[core[1:]]))
                proj = na.project_proclitic_root_nikud(rtok, stem_target)
            elif is_zachor_shamor_seg:
                zs_hit = strip_proclitic_prefix(core, ("זכור", "שמור"), allow_leading_he_drop=False)
                nxt_tok = cores[idx + 1] if idx + 1 < len(cores) else ""
                if zs_hit is not None and zs_hit[0] in _zachor_shamor_mention_prefs and nxt_tok != "לטוב":
                    pf_zs, stem_zs = zs_hit
                    base_p = "זָכוֹר" if stem_zs == "זכור" else "שָׁמוֹר"
                    pointed_zs = point_proclitic_prefix(pf_zs, base_p) if pf_zs else base_p
                    lead, _, trail = strip_outer_punct(rtok)
                    proj = na.project_nikud_onto_raw(rtok, f"{lead}{pointed_zs}{trail}")

            if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj) and proj != ch:
                choices[idx] = proj
                tags[idx] = "canonical_repeat_overlay"
                propagated += 1
                if provenance_out is not None and mid:
                    provenance_out[f"{mid}:{s_idx}:{idx}"] = {
                        "layer": "canonical_repeat_overlay",
                        "source_ref": "intra_maamar_repeat",
                        "pointed": proj,
                    }
    return propagated


def overlay_sefaria_citations(
    doc: JsonObject,
    seg: JsonObject,
    tok_spans: list[tuple[int, int, str]],
    sqlite_cur: sqlite3.Cursor,
    cur_choices: list[str],
    layer_tags: list[str],
    *,
    all_opts: list[list[str]] | None = None,
    provenance_out: JsonObject | None = None,
) -> None:
    """Layer 3: overlay pointed Sefaria words inside verified citations[].source_anchor and extra_anchors."""
    s_idx = seg["seg_index"]
    mid = str(doc.get("maamar_id") or "")
    cits = [
        c
        for c in doc.get("citations", [])
        if c["seg_index"] == s_idx and (c.get("verification") or {}).get("status") != "unconfirmed_marked_circle"
    ]
    if not cits:
        return

    # Apply outer/non-Tanach citations first, then exact Tanach verses on top so Masoretic vowels win
    cits_ordered = sorted(cits, key=lambda c: 1 if c.get("category") == "tanach" else 0)

    for cit in cits_ordered:
        raw_source = _fetch_citation_source_text(cit, sqlite_cur)
        if not raw_source:
            continue
        pausal_flags = _pausal_positions_in_raw_source(raw_source)
        sef_text = na.clean_sefaria_for_alignment(raw_source)
        sef_toks = [t for t in sef_text.split() if na.has_vowel(t)]
        if not sef_toks:
            continue
        pausal_by_tok: dict[str, bool] = {}
        for st_val, p_flag in zip(sef_toks, pausal_flags, strict=False):
            if p_flag:
                pausal_by_tok[st_val] = True

        is_tan = cit.get("category") == "tanach"
        sref = str(cit.get("sefaria_ref") or "")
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
                    # Pausal-to-contextual guard: when mid-clause in Shem MiShmuel matches a Masoretic pausal
                    # accent and Dicta offers a same-lemma contextual vowel shift, prefer the contextual form.
                    if is_tan and pausal_by_tok.get(st, False) and all_opts is not None and idx < len(all_opts):
                        if not rtok.endswith((",", ".", ";", ":", "?", "!")):
                            for cand_opt in all_opts[idx]:
                                if _is_pausal_contextual_shift(proj, cand_opt):
                                    proj = cand_opt
                                    break
                    cur_choices[idx] = proj
                    layer_tags[idx] = "sefaria_overlay"
                    if provenance_out is not None and mid:
                        provenance_out[f"{mid}:{s_idx}:{idx}"] = {
                            "layer": "sefaria_overlay",
                            "source_ref": sref,
                            "pointed": proj,
                        }


def load_rabbinic_nikud_rules(path: Path | None = None) -> list[JsonObject]:
    """Load declarative Rabbinic nikud collocation rules and verify strict consonant locking."""
    target = Path(path) if path is not None else RABBINIC_RULES_PATH
    if not target.exists():
        return []
    raw = json.loads(target.read_text(encoding="utf-8"))
    rules = list(raw.get("rules") or []) if isinstance(raw, dict) else list(raw)
    for idx, rule in enumerate(rules):
        rid = str(rule.get("rule_id") or f"rule_{idx}")
        stem = str(rule.get("stem") or "")
        pointed = str(rule.get("target_pointed") or "")
        if not stem or not pointed:
            raise ValueError(f"Rabbinic nikud rule {rid!r} missing stem or target_pointed")
        if strip_diacritics(pointed) != strip_diacritics(stem):
            raise ValueError(
                f"Rabbinic nikud rule {rid!r} violates consonant lock: strip_diacritics({pointed!r}) != {stem!r}"
            )
    target_keys = {canonicalize_pointed_hebrew_key(str(r.get("target_pointed") or "")) for r in rules}
    for r in rules:
        rid_f = str(r.get("rule_id") or "")
        for fp in r.get("forbidden_pointed") or ():
            fp_s = str(fp).strip()
            if not fp_s:
                raise ValueError(f"Rabbinic nikud rule {rid_f!r} has empty forbidden_pointed entry")
            if canonicalize_pointed_hebrew_key(fp_s) in target_keys:
                raise ValueError(
                    f"Rabbinic nikud rule {rid_f!r} forbidden_pointed {fp_s!r} collides with an active target_pointed"
                )
    return rules


@lru_cache(maxsize=2)
def _cached_rabbinic_rules(resolved_path: str) -> tuple[JsonObject, ...]:
    return tuple(load_rabbinic_nikud_rules(Path(resolved_path)))


_LEARNED_NIKUD_CACHE: dict[
    tuple[str, int, int],
    tuple[list[JsonObject], set[str], dict[str, JsonObject], dict[str, str], list[JsonObject]],
] = {}


def _load_learned_nikud_full(
    learning_path: Path | None = None,
) -> tuple[list[JsonObject], set[str], dict[str, JsonObject], dict[str, str], list[JsonObject]]:
    lp = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
    if not lp.exists():
        return [], set(), {}, {}, []
    try:
        st = lp.stat()
        ck = (str(lp.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return [], set(), {}, {}, []
    cached = _LEARNED_NIKUD_CACHE.get(ck)
    if cached is not None:
        return cached
    try:
        store = AdaptiveLearningStore.load(lp)
    except (OSError, ValueError) as exc:
        log.warning("Could not load nikud adaptive learning state from %s: %s", lp, exc)
        return [], set(), {}, {}, []
    bigrams: list[JsonObject] = []
    for pay in store.get_active_payloads("nikud", "learned_bigram_overrides").values():
        if pay.get("core_cons") and pay.get("target_pointed"):
            if strip_diacritics(str(pay["target_pointed"])) == str(pay["core_cons"]):
                bigrams.append(pay)
    for pay in store.get_active_payloads("empirical_learners", "homograph_collocations").values():
        ctx_k = str(pay.get("context_key") or "")
        tgt_p = normalize_pointed_hebrew_surface(str(pay.get("pointed") or "").strip())
        parts = ctx_k.split(":", 2)
        if len(parts) == 3 and tgt_p:
            dir_s, c_cons, nbr_cons = parts
            if strip_diacritics(tgt_p) == c_cons:
                bigrams.append(
                    {
                        "core_cons": c_cons,
                        "target_pointed": tgt_p,
                        "neighbor_cons": nbr_cons,
                        "direction": "prev_win2" if dir_s == "left" else "next_win2",
                        "match_proclitics": False,
                    }
                )
    malformed: dict[str, JsonObject] = {}
    for pay in store.get_active_payloads("nikud", "learned_malformed_repairs").values():
        bad_p = canonicalize_pointed_hebrew_key(str(pay.get("bad_pointed") or "").strip())
        good_p = normalize_pointed_hebrew_surface(str(pay.get("good_pointed") or "").strip())
        if bad_p and good_p and strip_diacritics(bad_p) == strip_diacritics(good_p):
            malformed[bad_p] = {**pay, "good_pointed": good_p}
    canonicals: dict[str, str] = {}
    for pay in store.get_active_payloads("nikud", "learned_unigram_canonicals").values():
        cons = str(pay.get("core_cons") or "").strip()
        tgt = normalize_pointed_hebrew_surface(str(pay.get("target_pointed") or "").strip())
        if cons and tgt and strip_diacritics(tgt) == cons and not is_phonologically_impossible_nikud(tgt):
            canonicals[cons] = tgt
    suppressed = store.get_active_set("nikud", "suppressed_morph_rules")
    colloc_rules: list[JsonObject] = []
    for pay in store.get_active_payloads("nikud", "learned_collocation_rules").values():
        rid_l = str(pay.get("rule_id") or "").strip()
        st_l = str(pay.get("stem") or "").strip()
        tp_l = normalize_pointed_hebrew_surface(str(pay.get("target_pointed") or "").strip())
        if (
            rid_l
            and st_l
            and tp_l
            and strip_diacritics(tp_l) == strip_diacritics(st_l)
            and not is_phonologically_impossible_nikud(tp_l)
            and rid_l not in suppressed
            and f"{rid_l}:{st_l}" not in suppressed
        ):
            colloc_rules.append({**pay, "target_pointed": tp_l})
    res = (bigrams, suppressed, malformed, canonicals, colloc_rules)
    _LEARNED_NIKUD_CACHE[ck] = res
    return res


def load_effective_rabbinic_nikud_rules(
    path: Path | None = None,
    *,
    learning_path: Path | None = None,
) -> list[JsonObject]:
    """Merge seed `rabbinic_nikud_rules.json` rules with active `nikud.learned_collocation_rules` (honoring suppressions)."""
    target = Path(path) if path is not None else RABBINIC_RULES_PATH
    base_rules = list(_cached_rabbinic_rules(str(target)))
    _bg, suppressed, _mal, _can, learned_rules = _load_learned_nikud_full(learning_path)
    filtered_base = [
        r
        for r in base_rules
        if str(r.get("rule_id") or "") not in suppressed and f"{r.get('rule_id')}:{r.get('stem')}" not in suppressed
    ]
    if not learned_rules:
        return filtered_base
    forb_keys = {
        canonicalize_pointed_hebrew_key(str(fp).strip())
        for r in filtered_base
        for fp in (r.get("forbidden_pointed") or ())
        if str(fp).strip()
    }
    seen_ids = {str(r.get("rule_id") or "") for r in filtered_base}
    for lr in learned_rules:
        l_id = str(lr.get("rule_id") or "")
        l_tp = canonicalize_pointed_hebrew_key(str(lr.get("target_pointed") or ""))
        if l_id not in seen_ids and l_tp not in forb_keys:
            filtered_base.append(lr)
            seen_ids.add(l_id)
    return filtered_base


def _load_learned_nikud_state(
    learning_path: Path | None = None,
) -> tuple[list[JsonObject], set[str]]:
    bigrams, suppressed, _malformed, _canonicals, _collocs = _load_learned_nikud_full(learning_path)
    return bigrams, suppressed


def _tok_in_set(tok: str, cues: Collection[str], *, use_proclitics: bool = False, strip_q: bool = False) -> bool:
    t = tok.replace('"', "").replace("'", "") if strip_q else tok
    if use_proclitics:
        return matches_with_proclitics(t, cues)
    return t in cues


def _tok_pair_in_set(
    stripped_tok: str,
    core_tok: str,
    cues: Collection[str],
    *,
    use_proclitics: bool = False,
    strip_q: bool = False,
) -> bool:
    """Match neighbor token against `cues` preserving Piotrkow trailing geresh (`הי'`, `בחי'`, `עלי'`)."""
    cands = (core_tok, stripped_tok) if core_tok and core_tok != stripped_tok else (stripped_tok,)
    return any(_tok_in_set(cand, cues, use_proclitics=use_proclitics, strip_q=strip_q) for cand in cands)


def _rule_matches_token(
    rule: Mapping[str, object],
    w: str,
    i: int,
    stripped: list[str],
    opts: list[str],
    chosen: str,
    *,
    raw_words: Sequence[str] = (),
    core_tokens: Sequence[str] = (),
) -> str | None:
    """Return matched proclitic prefix `''` or non-empty string if `rule` fires at index `i`, else `None`."""
    stem = str(rule["stem"])
    allowed_prefs = rule.get("allowed_prefixes")
    if isinstance(allowed_prefs, (list, tuple, set, frozenset)):
        m = strip_proclitic_prefix(w, [stem], allow_leading_he_drop=False)
        if m is None or m[0] not in allowed_prefs:
            return None
        pref = m[0]
    elif rule.get("allow_proclitics", True):
        m = strip_proclitic_prefix(w, [stem], allow_leading_he_drop=False)
        if m is None or not is_valid_proclitic_prefix(m[0]):
            return None
        pref = m[0]
    else:
        if w != stem:
            return None
        pref = ""

    n = len(stripped)
    cores = list(core_tokens) if len(core_tokens) == n else stripped
    if rule.get("require_chosen_sin_or_unpointed"):
        if "\u05e9\u05c2" not in chosen and na.has_vowel(chosen):
            return None
    req_ch = rule.get("require_chosen_contains")
    if isinstance(req_ch, (list, tuple, set)) and not any(str(sub) in chosen for sub in req_ch):
        return None

    prev_has_clause_punct = bool(
        raw_words and i >= 1 and raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
    )
    cur_has_clause_punct = bool(
        raw_words and i < len(raw_words) and raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
    )
    req_prev = rule.get("require_prev")
    if isinstance(req_prev, (list, tuple, set, frozenset)) and (
        i < 1 or prev_has_clause_punct or not _tok_pair_in_set(stripped[i - 1], cores[i - 1], req_prev)
    ):
        return None
    req_prev_proc = rule.get("require_prev_stems_proclitic")
    if isinstance(req_prev_proc, (list, tuple, set, frozenset)) and (
        i < 1
        or prev_has_clause_punct
        or not _tok_pair_in_set(stripped[i - 1], cores[i - 1], req_prev_proc, use_proclitics=True)
    ):
        return None
    forbid_prev = rule.get("forbid_prev")
    if (
        isinstance(forbid_prev, (list, tuple, set, frozenset))
        and i >= 1
        and not prev_has_clause_punct
        and _tok_pair_in_set(stripped[i - 1], cores[i - 1], forbid_prev)
    ):
        return None
    fp_unless = rule.get("forbid_prev_unless_next2")
    if isinstance(fp_unless, Mapping) and i >= 1 and fp_unless.get("prev") in (stripped[i - 1], cores[i - 1]):
        if not (i + 2 < n and fp_unless.get("next2") in (stripped[i + 2], cores[i + 2])):
            return None

    req_next = rule.get("require_next")
    if isinstance(req_next, (list, tuple, set, frozenset)) and (
        i + 1 >= n or cur_has_clause_punct or not _tok_pair_in_set(stripped[i + 1], cores[i + 1], req_next)
    ):
        return None
    forbid_next = rule.get("forbid_next")
    if (
        isinstance(forbid_next, (list, tuple, set, frozenset))
        and i + 1 < n
        and not cur_has_clause_punct
        and _tok_pair_in_set(stripped[i + 1], cores[i + 1], forbid_next)
    ):
        return None
    req_next_pref = rule.get("require_next_prefixes")
    if isinstance(req_next_pref, (list, tuple, set, frozenset)) and (
        i + 1 >= n or cur_has_clause_punct or not stripped[i + 1].startswith(tuple(str(x) for x in req_next_pref))
    ):
        return None

    req_prev_win = rule.get("require_prev_window")
    if isinstance(req_prev_win, Mapping):
        r = int(req_prev_win.get("radius", 3))
        p_cues = set(req_prev_win.get("tokens") or [])
        use_p = bool(req_prev_win.get("match_proclitics", False))
        if not any(
            _tok_pair_in_set(stripped[k], cores[k], p_cues, use_proclitics=use_p) for k in range(max(0, i - r), i)
        ):
            return None
    req_next_win = rule.get("require_next_window")
    if isinstance(req_next_win, Mapping):
        r = int(req_next_win.get("radius", 3))
        n_cues = set(req_next_win.get("tokens") or [])
        use_p = bool(req_next_win.get("match_proclitics", False))
        if not any(
            _tok_pair_in_set(stripped[k], cores[k], n_cues, use_proclitics=use_p)
            for k in range(i + 1, min(n, i + 1 + r))
        ):
            return None

    req_win = rule.get("require_window")
    if isinstance(req_win, Mapping):
        r = int(req_win.get("radius", 4))
        cues = set(req_win.get("stems") or [])
        use_p = bool(req_win.get("match_proclitics", False))
        strip_q = bool(req_win.get("strip_quotes", False))
        if not any(
            _tok_pair_in_set(stripped[k], cores[k], cues, use_proclitics=use_p, strip_q=strip_q)
            for k in range(max(0, i - r), min(n, i + r + 1))
        ):
            return None

    req_any_win = rule.get("require_any_window")
    if isinstance(req_any_win, Mapping):
        pr = int(req_any_win.get("prev_radius", 3))
        nr = int(req_any_win.get("next_radius", 3))
        before = set(stripped[max(0, i - pr) : i]) | set(cores[max(0, i - pr) : i])
        after = set(stripped[i + 1 : min(n, i + nr + 1)]) | set(cores[i + 1 : min(n, i + nr + 1)])
        if not (
            (before & set(req_any_win.get("prev_tokens") or [])) or (after & set(req_any_win.get("next_tokens") or []))
        ):
            return None

    req_seg = rule.get("require_segment_tokens")
    if isinstance(req_seg, (list, tuple, set)) and not ((set(stripped) | set(cores)) & {str(x) for x in req_seg}):
        return None

    req_par = rule.get("require_parallel_cue")
    if isinstance(req_par, Mapping):
        after1 = stripped[i + 1 : min(n, i + 2)]
        np_prefs = tuple(req_par.get("next_prefixes") or [])
        ch_subs = tuple(req_par.get("chosen_contains") or [])
        has_np = any(x.startswith(np_prefs) for x in after1)
        has_ch = any(sub in chosen for sub in ch_subs)
        if not (has_np or has_ch):
            return None

    return pref


_VALENCY_GUTTURALS: frozenset[str] = frozenset({"א", "ה", "ח", "ע", "ר"})
_VALENCY_BGDKFT: frozenset[str] = frozenset({"ב", "ג", "ד", "כ", "פ", "ת"})


def apply_collocation_guardrails(
    raw_words: list[str],
    all_opts: list[list[str]],
    choices: list[str],
    layer_tags: list[str],
    *,
    rules: list[JsonObject] | None = None,
    learned_bigrams: list[JsonObject] | None = None,
    learned_malformed: dict[str, JsonObject] | None = None,
    learned_canonicals: dict[str, str] | None = None,
    learning_path: Path | None = None,
) -> None:
    """Layer 3: universal phonological laws, declarative rules, and adaptive nikud learning."""
    stripped = [na.strip_nikud(w).strip(na.PUNCT_TRIM) for w in raw_words]
    core_tokens = [norm_quotes(strip_outer_punct(na.strip_nikud(w))[1]) for w in raw_words]
    n = len(raw_words)
    active_rules = (
        list(rules)
        if rules is not None
        else load_effective_rabbinic_nikud_rules(RABBINIC_RULES_PATH, learning_path=learning_path)
    )
    if learned_bigrams is None or learned_malformed is None or learned_canonicals is None:
        l_bg, _l_sup, l_mal, l_can, _l_col = _load_learned_nikud_full(learning_path)
        if learned_bigrams is None:
            learned_bigrams = l_bg
        if learned_malformed is None:
            learned_malformed = l_mal
        if learned_canonicals is None:
            learned_canonicals = l_can

    rules_by_stem: dict[str, list[JsonObject]] = defaultdict(list)
    for r in active_rules:
        rules_by_stem[str(r["stem"])].append(r)
    rule_stems = set(rules_by_stem.keys())

    bigrams_by_cons: dict[str, list[JsonObject]] = defaultdict(list)
    for bg in learned_bigrams:
        bigrams_by_cons[str(bg["core_cons"])].append(bg)

    for i in range(n):
        w = stripped[i]
        rtok = raw_words[i]
        lead, _core, trail = strip_outer_punct(rtok)
        opts = all_opts[i]
        if layer_tags[i] == "skip":
            continue

        # Structural 1: Fix patach חַיּוּת -> חִיּוּת everywhere
        if "\u05d7\u05b7\u05d9\u05bc\u05d5\u05bc" in choices[i] or "\u05d7\u05b7\u05d9\u05d5\u05bc" in choices[i]:
            choices[i] = choices[i].replace("\u05d7\u05b7", "\u05d7\u05b4")
            layer_tags[i] = "colloc_chiyus"

        # Structural 2: Illegal hifil segol + tsere-yod (`הֶ...ֵי...ם` -> `הִ...ִי...ם`)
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

        # Structural 3: Definite `האדם` (`הָאֱדֹם` / `דִּכְשֶׁהֻאֲדַם` -> `הָאָדָם`; Edom/Hufal never takes definite `האדם`)
        if layer_tags[i] != "sefaria_overlay":
            _haadam_hit = strip_proclitic_prefix(w, ("האדם",), allow_leading_he_drop=False)
            if _haadam_hit is not None and is_valid_proclitic_prefix(_haadam_hit[0]):
                if (
                    "\u05d0\u05b1\u05d3" in choices[i]
                    or "\u05d0\u05b1\u05d3\u05bc" in choices[i]
                    or "\u05bb\u05d0\u05b2\u05d3" in choices[i]
                ):
                    _p_adam = point_proclitic_prefix(_haadam_hit[0], "הָאָדָם") if _haadam_hit[0] else "הָאָדָם"
                    fixed_adam = f"{lead}{_p_adam}{trail}"
                    if (
                        na.strip_nikud(fixed_adam) == na.strip_nikud(rtok)
                        and fixed_adam != choices[i]
                        and na.matches_printer_vowels(rtok, fixed_adam)
                    ):
                        choices[i] = fixed_adam
                        layer_tags[i] = "colloc_haadam_not_edom"
                        continue

        # Structural 3b: Piotrkow trailing-geresh disambiguation (`יהי'`/`תהי'`, `שמה'` = `שֶׁמֵּה'`, `אלי'` = `אֵלִיָּ'`)
        if layer_tags[i] != "sefaria_overlay" and _core.endswith(("'", "׳")):
            _w_nog = w.rstrip("'׳")
            yh_hit = strip_proclitic_prefix(_w_nog, ("יהי", "תהי"), allow_leading_he_drop=False)
            if yh_hit is not None:
                pf_yh, st_yh = yh_hit
                base_yh = "יִהְיֶ" if st_yh == "יהי" else "תִּהְיֶ"
                pointed_yh = point_proclitic_prefix(pf_yh, base_yh) if pf_yh else base_yh
                cand_yh = f"{lead}{pointed_yh}{_core[-1]}{trail}"
                if (
                    cand_yh != choices[i]
                    and na.strip_nikud(cand_yh) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, cand_yh)
                ):
                    choices[i] = cand_yh
                    layer_tags[i] = "colloc_piotrkow_yihyeh_geresh"
                    continue
            if _w_nog in ("שמה", "ומה", "דמה") and ("מָהּ" in choices[i] or "שְׁמָ" in choices[i] or "שָׁמָּ" in choices[i]):
                _mh_map = {"שמה": "שֶׁמֵּה", "ומה": "וּמֵה", "דמה": "דְּמֵה"}
                cand_mh = f"{lead}{_mh_map[_w_nog]}{_core[-1]}{trail}"
                if na.strip_nikud(cand_mh) == na.strip_nikud(rtok) and na.matches_printer_vowels(rtok, cand_mh):
                    choices[i] = cand_mh
                    layer_tags[i] = "colloc_divine_name_mehashem"
                    continue
            eli_hit = strip_proclitic_prefix(_w_nog, ("אלי",), allow_leading_he_drop=False)
            if eli_hit is not None and eli_hit[0] in ("", "ו", "ש", "ד", "ל", "ב", "כ"):
                nxt_cons_eli = stripped[i + 1] if i + 1 < n else ""
                prv_cons_eli = stripped[i - 1] if i >= 1 else ""
                if nxt_cons_eli in ("הנביא", "התשבי", "ומשיח", "זכור") or (
                    prv_cons_eli in ("משיח", "יוסף") and nxt_cons_eli.startswith("ומשיח")
                ):
                    pf_el = eli_hit[0]
                    pointed_el = point_proclitic_prefix(pf_el, "אֵלִיָּ") if pf_el else "אֵלִיָּ"
                    cand_el = f"{lead}{pointed_el}{_core[-1]}{trail}"
                    if (
                        cand_el != choices[i]
                        and na.strip_nikud(cand_el) == na.strip_nikud(rtok)
                        and na.matches_printer_vowels(rtok, cand_el)
                    ):
                        choices[i] = cand_el
                        layer_tags[i] = "colloc_eliyahu_geresh"
                        continue

        # Structural 4a-4c (SSOT via smlib.nikud_audit + adaptive_patterns + suppressed_morph_rules):
        #   - Law N1: Hitpael infinitive construct + 3ms suffix (`עַל הִתְרַחֲקוֹ`, `בְּהִתְחַזְּקוֹ`) `-וּ` -> `-וֹ`
        #   - Law N2: Passive Niphal plural future (`יִסָּתְמוּ אֶת`, `יִפָּגְמוּ אֶת`) -> active Qal (`יִסְתְּמוּ`, `יִפְגְּמוּ`)
        #   - Law N3: Singular nisba `-ִי` adjective pointed as construct plural `-ֵי` (`בִּלְבוּשׁ חוּמְרֵי מְאֹד` -> `חוּמְרִי`)
        from smlib.nikud_audit import repair_contextual_morph_nikud_token as _repair_ctx_morph

        _morph_fix = _repair_ctx_morph(
            choices[i],
            rtok,
            raw_words[i - 1] if i >= 1 else "",
            raw_words[i + 1] if i + 1 < n else "",
        )
        if (
            _morph_fix is not None
            and (layer_tags[i] != "sefaria_overlay" or _morph_fix[1] == "colloc_al_negative_jussive_over_el")
            and na.strip_nikud(_morph_fix[0]) == na.strip_nikud(rtok)
        ):
            choices[i] = _morph_fix[0]
            layer_tags[i] = _morph_fix[1]
            continue

        # Structural 4: Temporal preposition (`אחר`/`לאחר`/`קודם`/`בעת`/`בשעת`) + verbal noun ending in `וּ` -> `וֹ`
        if (
            i >= 1
            and layer_tags[i] not in ("sefaria_overlay", "shingle_overlay")
            and not raw_words[i - 1].endswith((",", ".", ";", ":", "?", "!", ")"))
            and matches_with_proclitics(stripped[i - 1], ("אחר", "קודם", "בעת", "בשעת"))
            and "\u05b5" not in choices[i - 1]
            and len(na.HEBREW_LETTER_RE.findall(w)) >= 4
            and not w.startswith(("ש", "ו", "ב", "כ", "ל", "מ"))
            and not w.endswith(("נו", "הו", "לו", "יו", "מו"))
            and w not in ("היינו", "אלו", "כמוהו", "עמו", "ממנו", "אותו", "איתו", "עצמו", "עצמו'")
        ):
            _cl_l, _cl_body, _cl_t = strip_outer_punct(choices[i])
            if _cl_body.endswith("\u05d5\u05bc"):
                fixed_vn = f"{_cl_l}{_cl_body[:-2]}\u05d5\u05b9{_cl_t}"
                if na.strip_nikud(fixed_vn) == na.strip_nikud(rtok):
                    choices[i] = fixed_vn
                    layer_tags[i] = "colloc_temporal_verbal_noun"
                    continue

        # Structural 5: Uncited Rabbinic prose `וכו' וַיּ...` spurious vav-hahipukh -> conjunctive future `וְי...`
        m_vav_hip = re.match(r"^([^\u05D0-\u05EA]*)\u05d5\u05b7(\u05d9[^\u05D0-\u05EA]*)(.*)$", choices[i])
        if (
            m_vav_hip is not None
            and i >= 1
            and layer_tags[i] not in ("sefaria_overlay", "shingle_overlay")
            and stripped[i - 1] in ("וכו'", "וכו׳", "וכו")
            and (
                i + 1 >= n
                or stripped[i + 1] not in ("יהודה", "יוסף", "יעקב", "משה", "ישראל", "אהרן", "דוד", "אליו", "אל", "לו")
            )
        ):
            yod_part = m_vav_hip.group(2).replace("\u05bc", "")
            fixed_fut = f"{m_vav_hip.group(1)}\u05d5\u05b0{yod_part}{m_vav_hip.group(3)}"
            if na.strip_nikud(fixed_fut) == na.strip_nikud(rtok) and fixed_fut != choices[i]:
                choices[i] = fixed_fut
                layer_tags[i] = "colloc_prose_future_vav"
                continue

        # Declarative rules from local_db/rabbinic_nikud_rules.json (proclitic-aware, geresh-preserving & multi-stem shadow-safe)
        cw_rule = core_tokens[i] if core_tokens[i] else w
        cand_stems = [
            *([cw_rule] if cw_rule in rule_stems else ()),
            *(
                cw_rule[_plen_r:]
                for _plen_r in (1, 2, 3)
                if len(cw_rule) > _plen_r
                and cw_rule[_plen_r] not in ('"', "'")
                and is_valid_proclitic_prefix(cw_rule[:_plen_r])
                and cw_rule[_plen_r:] in rule_stems
            ),
        ]
        if cand_stems:
            applied_rule = False
            for matched_stem in cand_stems:
                if applied_rule:
                    break
                for rule in rules_by_stem.get(matched_stem, ()):
                    _is_learned_rule = str(rule.get("rule_id") or "").startswith("learned_colloc_")
                    if rule.get("skip_if_sefaria_overlay") and (
                        layer_tags[i] == "sefaria_overlay" or (_is_learned_rule and layer_tags[i] == "shingle_overlay")
                    ):
                        continue
                    forb_win = rule.get("forbid_window")
                    if isinstance(forb_win, dict):
                        fr = int(forb_win.get("radius", 3))
                        f_toks = set(forb_win.get("tokens") or [])
                        use_fp = bool(forb_win.get("match_proclitics", False))
                        win_rng = range(max(0, i - fr), min(n, i + fr + 1))
                        if any(
                            _tok_pair_in_set(stripped[k], core_tokens[k], f_toks, use_proclitics=use_fp)
                            for k in win_rng
                        ):
                            ani_toks = set(forb_win.get("animal_tokens") or [])
                            ani_sub = forb_win.get("if_animal_chosen_contains")
                            if (
                                ani_toks
                                and any(
                                    _tok_pair_in_set(stripped[k], core_tokens[k], ani_toks, use_proclitics=use_fp)
                                    for k in win_rng
                                )
                                and ani_sub
                                and ani_sub in choices[i]
                            ):
                                layer_tags[i] = str(forb_win.get("animal_tag") or "colloc_chayos_animal")
                            continue
                    pref = _rule_matches_token(
                        rule,
                        cw_rule,
                        i,
                        stripped,
                        opts,
                        choices[i],
                        raw_words=raw_words,
                        core_tokens=core_tokens,
                    )
                    if pref is None:
                        continue

                    pref_subs = rule.get("prefer_dicta_substrings") or []
                    forb_subs = rule.get("forbid_dicta_substrings") or []
                    picked_opt = None
                    if pref_subs:
                        picked_opt = next(
                            (o for o in opts if any(s in o for s in pref_subs) and not any(b in o for b in forb_subs)),
                            None,
                        )
                    if picked_opt:
                        new_pointed = picked_opt
                    else:
                        pointed_body = point_proclitic_prefix(pref, str(rule["target_pointed"]))
                        if _core and _core[-1] in ("'", "\u05f3") and pointed_body.endswith(("'", "\u05f3")):
                            pointed_body = f"{pointed_body[:-1]}{_core[-1]}"
                        geresh_suf = (
                            _core[-1]
                            if _core and _core[-1] in ("'", "\u05f3") and not pointed_body.endswith(("'", "\u05f3"))
                            else ""
                        )
                        new_pointed = f"{lead}{pointed_body}{geresh_suf}{trail}"
                    new_pointed = normalize_pointed_hebrew_surface(new_pointed)
                    if na.strip_nikud(new_pointed) != na.strip_nikud(rtok):
                        continue
                    if _is_learned_rule:
                        if canonicalize_pointed_hebrew_key(new_pointed) == canonicalize_pointed_hebrew_key(choices[i]):
                            continue
                        if pref and not preserves_proclitic_grammatical_feature(choices[i], pref, new_pointed):
                            continue
                        if is_phonologically_impossible_nikud(
                            strip_outer_punct(new_pointed)[1], stripped[i + 1] if i + 1 < n else ""
                        ):
                            continue
                    choices[i] = new_pointed
                    layer_tags[i] = str(rule["rule_id"])

                    pfn = rule.get("post_fix_next")
                    if isinstance(pfn, dict) and i + 1 < n and stripped[i + 1] == pfn.get("when_token"):
                        nl, _, nt = strip_outer_punct(raw_words[i + 1])
                        nxt_p = f"{nl}{pfn['pointed']}{nt}"
                        if na.strip_nikud(nxt_p) == na.strip_nikud(raw_words[i + 1]):
                            choices[i + 1] = nxt_p
                            layer_tags[i + 1] = str(rule["rule_id"])

                    pfp = rule.get("post_fix_prev")
                    if isinstance(pfp, dict):
                        pr = int(pfp.get("radius", 2))
                        for k in range(max(0, i - pr), i):
                            if stripped[k] == pfp.get("when_token"):
                                kl, _, kt = strip_outer_punct(raw_words[k])
                                prv_p = f"{kl}{pfp['pointed']}{kt}"
                                if na.strip_nikud(prv_p) == na.strip_nikud(raw_words[k]):
                                    choices[k] = prv_p
                                    layer_tags[k] = str(rule["rule_id"])

                    applied_rule = True
                    break
            if applied_rule:
                continue

        _PROTECTED_OVERLAY_TAGS = {"sefaria_overlay", "shingle_overlay"}

        # Universal Grammar Valency Laws (word-agnostic, zero hardcoded word lists):
        # 1. Post-`של` inseparable-preposition `בְּ-` veto (`של בְּטָלֶה` -> `בַּטָּלָה`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and i >= 1
            and stripped[i - 1] in ("של", "ושל", "דשל")
            and w.startswith("ב")
            and len(w) >= 4
            and re.match(r"^ב[\u05bc]?\u05b0", choices[i].lstrip(".,;:?!()[]\"'״׳–—- "))
        ):
            non_shva_opt = next(
                (
                    o
                    for o in opts
                    if re.match(r"^ב[\u05bc]?\u05b7", o.lstrip(".,;:?!()[]\"'״׳–—- "))
                    and na.strip_nikud(o) == na.strip_nikud(rtok)
                ),
                None,
            )
            if non_shva_opt:
                choices[i] = non_shva_opt
                layer_tags[i] = "valency_post_shel_bet_veto"
                continue

        # 2. 3pl past verb (`-וּ`) vs. 3ms possessed noun (`-וֹ`) before direct-object marker (`את`/`אות*`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and w.endswith("ו")
            and len(w) >= 4
            and not w.startswith(("ב", "ל", "כ", "מ"))
            and w not in ("אינו", "שאינו", "ואינו", "כולו", "שכולו")
            and choices[i].rstrip(".,;:?!()[]\"'״׳–—- ").endswith("וֹ")
            and i + 1 < n
            and stripped[i + 1] in ("את", "אותו", "אותה", "אותם", "אותן", "אותנו", "אותך", "אתכם", "אתכן")
        ):
            nxt_c_val = stripped[i + 1]
            cand_3pl = [
                o
                for o in opts
                if o.rstrip(".,;:?!()[]\"'״׳–—- ").endswith("וּ")
                and na.strip_nikud(o) == na.strip_nikud(rtok)
                and not is_phonologically_impossible_nikud(o, nxt_c_val)
            ]
            verb_3pl_opt = None
            if cand_3pl:
                if w.startswith("ש"):
                    verb_3pl_opt = next(
                        (
                            o
                            for o in cand_3pl
                            if o.lstrip(".,;:?!()[]\"'״׳–—- ").startswith(("שׁ\u05b6", "ש\u05b6\u05c1"))
                        ),
                        cand_3pl[0],
                    )
                else:
                    verb_3pl_opt = cand_3pl[0]
            if verb_3pl_opt:
                choices[i] = verb_3pl_opt
                layer_tags[i] = "valency_3pl_verb_over_3ms_noun"
                continue

        # 3. Unified geresh-abbreviation (`'`) stem protection: prevent Dicta from mispointing short
        #    Divine-Name kitzur `אד'` (e.g. `בְּאֵד'` = "in vapor" for `אד'` = אדנות).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and _core.endswith(("'", "\u05f3"))
            and len(w) <= 4
            and choices[i] != rtok
        ):
            kitzur_hit = strip_proclitic_prefix(w, ("אד",), allow_leading_he_drop=False)
            if kitzur_hit is not None and "א\u05b5ד" in choices[i]:
                pref_p = point_proclitic_prefix(kitzur_hit[0], "אַד") if kitzur_hit[0] else "אַד"
                geresh_c = _core[-1]
                cand_k = f"{lead}{pref_p}{geresh_c}{trail}"
                if na.strip_nikud(cand_k) == na.strip_nikud(rtok):
                    choices[i] = cand_k
                    layer_tags[i] = "valency_geresh_kitzur_guard"
                    continue

        # 4. Preposition `עַל` + `שֶׁכְּמוֹ` syntactic impossibility veto (`עַל שֶׁכְּמוֹ` -> `עַל שִׁכְמוֹ`, respecting punctuation).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and i >= 1
            and stripped[i - 1] == "על"
            and not raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
            and w == "שכמו"
            and "\u05b6" in choices[i]
        ):
            cand_shichmo = f"{lead}שִׁכְמוֹ{trail}"
            if na.strip_nikud(cand_shichmo) == na.strip_nikud(rtok):
                choices[i] = cand_shichmo
                layer_tags[i] = "valency_al_shichmo_veto"
                continue

        # 5. Bare relative-clause construct `-ַת` veto (`אֲשֶׁר טָהֳרַת דְּ...` -> `אֲשֶׁר טִהַרְתָּ דְּ...`, `שֶׁטַּהֲרַת,` -> `שֶׁטִּהַרְתָּ,`).
        _cl_rc, _body_rc, _tr_rc = strip_outer_punct(choices[i])
        _body_rc_norm = canonicalize_pointed_hebrew_key(_body_rc)
        _construct_safe_rel_stems = ("לעומת", "מחמת", "מפאת", "שעת", "מדת", "בחינת")
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and len(w) >= 4
            and w.endswith("ת")
            and not matches_with_proclitics(w, _construct_safe_rel_stems)
            and _body_rc_norm.endswith("\u05b7ת")
        ):
            is_asher_rel = (
                i >= 1
                and stripped[i - 1] == "אשר"
                and not raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
                and not w.startswith(("ב", "כ", "ל", "מ", "ו", "ה"))
            )
            is_she_rel = (
                len(w) >= 5
                and w.startswith("ש")
                and not w[1:].startswith(("ב", "כ", "ל", "מ", "ה"))
                and _body_rc_norm.startswith("ש\u05b6\u05c1")
            )
            has_no_nomen_rectum = bool(
                any(p in _tr_rc for p in (",", ".", ";", ":", "?", "!", ")", "]"))
                or (
                    i + 1 < n
                    and (
                        canonicalize_pointed_hebrew_key(choices[i + 1].lstrip(na.PUNCT_TRIM)).startswith(
                            "ד\u05b0\u05bc"
                        )
                        or stripped[i + 1] in ("כי", "היינו", "דהיינו", "פירוש")
                    )
                )
            )
            if (is_asher_rel or is_she_rel) and has_no_nomen_rectum:
                picked_2ms = next(
                    (
                        o
                        for o in opts
                        if canonicalize_pointed_hebrew_key(o.rstrip(na.PUNCT_TRIM)).endswith("ת\u05b8\u05bc")
                        and na.strip_nikud(o) == na.strip_nikud(rtok)
                    ),
                    None,
                )
                if picked_2ms is None:
                    stem_rc = w[1:] if is_she_rel else w
                    if len(stem_rc) == 4:
                        c1, c2, c3, _c4 = stem_rc[0], stem_rc[1], stem_rc[2], stem_rc[3]
                        d1 = (
                            "\u05bc"
                            if (is_she_rel and c1 not in _VALENCY_GUTTURALS)
                            or (not is_she_rel and c1 in _VALENCY_BGDKFT)
                            else ""
                        )
                        d2 = "" if c2 in _VALENCY_GUTTURALS else "\u05bc"
                        built_2ms = f"{c1}{d1}\u05b4{c2}{d2}\u05b7{c3}\u05b0ת\u05bc\u05b8"
                        if is_she_rel:
                            built_2ms = f"שׁ\u05b6{built_2ms}"
                        cand_2ms = f"{_cl_rc}{built_2ms}{_tr_rc}"
                        if na.strip_nikud(cand_2ms) == na.strip_nikud(rtok):
                            picked_2ms = cand_2ms
                if picked_2ms is not None:
                    choices[i] = picked_2ms
                    layer_tags[i] = "valency_rel_clause_2ms_verb_over_construct"
                    continue

        # 6. Periphrastic `הָיָה` + Subject + `מִC₁ְC₂ָC₃וֹ` before coordinated active participle (`וּמְ...`/`וּמַ...`) -> `מְC₁ָC₂ְC₃וֹ` (`מִטְרָדוֹ` -> `מְטָרְדוֹ`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and len(w) == 5
            and w.startswith("מ")
            and w.endswith("ו")
            and w not in ("ממנו", "מקומו", "משמו", "מכחו")
            and i + 1 < n
            and canonicalize_pointed_hebrew_key(choices[i + 1].lstrip(na.PUNCT_TRIM)).startswith(
                ("ו\u05bcמ\u05b0", "ו\u05bcמ\u05b7")
            )
        ):
            m_prep_noun = re.match(
                r"^מ\u05b4([א-ת])\u05bc?\u05b0([א-ת])\u05bc?\u05b8([א-ת])ו\u05b9$",
                _body_rc_norm,
            )
            if m_prep_noun is not None:
                has_clause_haya = False
                for back_j in range(i - 1, max(-1, i - 7), -1):
                    if raw_words[back_j].rstrip().endswith((".", ";", ":", "?", "!")):
                        break
                    if stripped[back_j] in _HAYA_CUES or stripped[back_j] in ("הי", "יהי", "והי", "שהי"):
                        has_clause_haya = True
                        break
                if has_clause_haya:
                    rc1, rc2, rc3 = m_prep_noun.group(1), m_prep_noun.group(2), m_prep_noun.group(3)
                    d_c2 = "" if rc2 in _VALENCY_GUTTURALS else "\u05bc"
                    cand_ptcp = f"{_cl_rc}מ\u05b0{rc1}\u05b8{rc2}{d_c2}\u05b0{rc3}ו\u05b9{_tr_rc}"
                    if na.strip_nikud(cand_ptcp) == na.strip_nikud(rtok):
                        choices[i] = cand_ptcp
                        layer_tags[i] = "valency_periphrastic_coord_participle"
                        continue

        # 7. Preposition `לְפִי`/`וּלְפִי`/`כְּפִי` + finite 1cp past verb `דִּבַּרְנוּ` -> noun `דְּבָרֵינוּ` (5 corpus hits).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and i >= 1
            and stripped[i - 1] in ("לפי", "ולפי", "כפי", "וכפי")
            and not raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
            and w == "דברנו"
            and "ִ" in choices[i]
        ):
            cand_devareinu = na.project_nikud_onto_raw(rtok, f"{lead}דְּבָרֵינוּ{trail}")
            if cand_devareinu and na.strip_nikud(cand_devareinu) == na.strip_nikud(rtok):
                choices[i] = cand_devareinu
                layer_tags[i] = "valency_lefi_noun_over_past_verb"
                continue

        # 8. Construct smichut definite-article veto before proper noun `יִשְׂרָאֵל` (`לַלֵּב יִשְׂרָאֵל` -> `לְלֵב יִשְׂרָאֵל`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and i + 1 < n
            and stripped[i + 1] == "ישראל"
            and not raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!", ")", "]"))
        ):
            lev_hit = strip_proclitic_prefix(w, ("לב",), allow_leading_he_drop=False)
            if lev_hit is not None and lev_hit[0] in ("ל", "ב", "כ", "ול", "וב", "של", "שב", "דל", "דב"):
                pointed_lev = point_proclitic_prefix(lev_hit[0], "לֵב")
                cand_lev = f"{lead}{pointed_lev}{trail}"
                if (
                    cand_lev != choices[i]
                    and na.strip_nikud(cand_lev) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, cand_lev)
                ):
                    choices[i] = cand_lev
                    layer_tags[i] = "valency_smichut_proper_noun_no_article"
                    continue

        # 8b. Negative `לֹא הֱיֵ'` impossibility veto (`הֱיֵה` imperative cannot follow `לֹא` -> past `הָיָ'`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and _core in ("הי'", "הי׳")
            and i >= 1
            and stripped[i - 1] in ("לא", "ולא", "שלא", "דלא")
            and ("\u05b1" in choices[i] or "\u05b5" in choices[i])
        ):
            geresh_h = _core[-1]
            cand_haya = f"{lead}הָיָ{geresh_h}{trail}"
            if na.strip_nikud(cand_haya) == na.strip_nikud(rtok):
                choices[i] = cand_haya
                layer_tags[i] = "valency_lo_haya_geresh"
                continue

        # 8c. Piotrkow `כפי'` after `בחפץ`/`מפרי`/`תמכו` -> `כַּפֶּי'` (Proverbs 31 כַּפֶּיהָ elision) & Aramaic `מִדְּאַגַּבֵּי'` -> `מִדְּאַגְבֵּי'`.
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and _core in ("כפי'", "כפי׳") and i >= 1:
            if matches_with_proclitics(stripped[i - 1], ("חפץ", "פרי", "תמכו")):
                geresh_kf = _core[-1]
                cand_kf = f"{lead}כַּפֶּי{geresh_kf}{trail}"
                if na.strip_nikud(cand_kf) == na.strip_nikud(rtok):
                    choices[i] = cand_kf
                    layer_tags[i] = "valency_piotrkow_kafeha_geresh"
                    continue
        if _core in ("מדאגבי'", "מדאגבי׳"):
            geresh_ag = _core[-1]
            cand_ag = f"{lead}מִדְּאַגְבֵּי{geresh_ag}{trail}"
            if na.strip_nikud(cand_ag) == na.strip_nikud(rtok):
                choices[i] = cand_ag
                layer_tags[i] = "valency_aramaic_midagbei"
                continue

        # 8d. Mispointed pausal `בֵּנִי` (tzere on bet + chirik on nun) before noun/pronoun -> `בָּנַי` (before `הם`) or construct `בְּנֵי`.
        _bnei_hit = strip_proclitic_prefix(w, ("בני",), allow_leading_he_drop=False)
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and _bnei_hit is not None
            and len(_bnei_hit[0]) <= 1
            and i + 1 < n
            and not raw_words[i].rstrip().endswith((".", ";", ":", "?", "!"))
        ):
            from smlib.hebrew_norm import _split_pointed_clusters as _spc_b

            _cls_b = [(b_c, m_c) for b_c, m_c in _spc_b(choices[i]) if "\u05d0" <= b_c <= "\u05ea"]
            if (
                len(_cls_b) >= 3
                and _cls_b[-3][0] == "ב"
                and "\u05b5" in _cls_b[-3][1]
                and _cls_b[-2][0] == "נ"
                and "\u05b4" in _cls_b[-2][1]
            ):
                _pf_b = w[:-3]
                _base_b = "בָנַי" if (not _pf_b and stripped[i + 1] == "הם") else "בְנֵי"
                _pt_b = point_proclitic_prefix(_pf_b, "בְּנֵי") if _pf_b else ("בָּנַי" if stripped[i + 1] == "הם" else "בְּנֵי")
                _cand_b = f"{lead}{_pt_b}{trail}"
                if na.strip_nikud(_cand_b) == na.strip_nikud(rtok):
                    choices[i] = _cand_b
                    layer_tags[i] = "valency_bnei_construct_over_beni"
                    continue

        # 8e. Smichut definite-article veto (`בַּנֵּס בִּרְכַּת` -> `בְּנֵס`, `בַּמִּלְחָמֹת ל"א` -> `בְּמִלְחֲמֹת`).
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and i + 1 < n
            and not raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!"))
        ):
            if w == "בנס" and stripped[i + 1] in ("ברכת", "פך", "השמן", "חנוכה"):
                choices[i] = f"{lead}בְּנֵס{trail}"
                layer_tags[i] = "valency_smichut_no_article"
                continue
            if w == "במלחמת" and '"' in norm_quotes(raw_words[i + 1]):
                cand_ml = na.project_nikud_onto_raw(rtok, f"{lead}בְּמִלְחֲמֹת{trail}") or f"{lead}בְּמִלְחֲמֹת{trail}"
                if na.strip_nikud(cand_ml) == na.strip_nikud(rtok):
                    choices[i] = cand_ml
                    layer_tags[i] = "valency_smichut_no_article"
                    continue

        # 9. Piotrkow trailing-geresh 3fs preposition elision (`לפני'`/`מלפני'`/`ולפני'` -> `לְפָנֶי'`/`מִלְּפָנֶי'`, never construct `לִפְנֵי`).
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and _core.endswith(("'", "׳")):
            lifnei_hit = strip_proclitic_prefix(w.rstrip("'׳"), ("לפני",), allow_leading_he_drop=False)
            if lifnei_hit is not None and lifnei_hit[0] in ("", "ו", "מ", "ומ", "ש", "שמ", "ד"):
                geresh_ch = _core[-1]
                pointed_lifnei = point_proclitic_prefix(lifnei_hit[0], "לְפָנֶי") if lifnei_hit[0] else "לְפָנֶי"
                cand_lifnei = f"{lead}{pointed_lifnei}{geresh_ch}{trail}"
                if (
                    cand_lifnei != choices[i]
                    and na.strip_nikud(cand_lifnei) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, cand_lifnei)
                ):
                    choices[i] = cand_lifnei
                    layer_tags[i] = "valency_piotrkow_3fs_geresh_lifneha"
                    continue

        # Adaptive learned malformed repairs (exact or proclitic-prefixed garbled/impossible pointed -> canonical pointed)
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and learned_malformed:
            _cl, ch_core, _ct = strip_outer_punct(choices[i])
            ch_key = canonicalize_pointed_hebrew_key(ch_core)
            mal_pay = learned_malformed.get(ch_key)
            if mal_pay is not None:
                proj = na.project_nikud_onto_raw(rtok, str(mal_pay["good_pointed"]))
                if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                    choices[i] = proj
                    layer_tags[i] = "colloc_learned_malformed"
                    continue

        # Structural 5c: Syntactic agreement for `-יוּת` / `-וּת` abstract singular vs `-יּוֹת` / `-וֹת` plural modifier
        if layer_tags[i] not in ("sefaria_overlay", "shingle_overlay") and len(w) >= 5 and w.endswith("ות"):
            from smlib.adaptive_patterns import load_effective_pattern_set_from_disk as _load_ap_set_nk

            _pl_nouns = tuple(
                sorted(
                    _load_ap_set_nk("feminine_plural_nouns_for_shleimot_he")
                    | {
                        "אורות",
                        "השגות",
                        "השפעות",
                        "ידיעות",
                        "כוחות",
                        "כחות",
                        "מעלות",
                        "עולמות",
                        "פעולות",
                        "צורות",
                        "קליפות",
                    }
                )
            )
            _nisba_ut_stems = {
                "חיצוניות": ("חִיצוֹנִיּוּת", "חִיצוֹנִיּוֹת"),
                "פנימיות": ("פְּנִימִיּוּת", "פְּנִימִיּוֹת"),
                "רוחניות": ("רוּחָנִיּוּת", "רוּחָנִיּוֹת"),
                "גשמיות": ("גַּשְׁמִיּוּת", "גַּשְׁמִיּוֹת"),
            }
            _abs_ut_only_stems = {
                "מציאות": "מְצִיאוּת",
                "שלימות": "שְׁלֵימוּת",
                "שלמות": "שְׁלֵמוּת",
                "גסות": "גַּסּוּת",
                "עריבות": "עֲרֵיבוּת",
                "בהמיות": "בְּהֵמִיּוּת",
                "תמידיות": "תְּמִידִיּוּת",
            }
            prev_clean_ut = (
                stripped[i - 1]
                if i >= 1 and not raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                else ""
            )
            next_clean_ut = (
                stripped[i + 1]
                if i + 1 < n and not raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                else ""
            )
            prev2_clean_ut = (
                stripped[i - 2]
                if i >= 2
                and not raw_words[i - 2].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                and not raw_words[i - 1].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                else ""
            )
            ut_hit = strip_proclitic_prefix(w, _nisba_ut_stems, allow_leading_he_drop=False)
            if ut_hit is not None:
                pf_ut, st_ut = ut_hit
                sg_ut, pl_ut = _nisba_ut_stems[st_ut]
                is_pl_mod = bool(
                    (prev_clean_ut and matches_with_proclitics(prev_clean_ut, _pl_nouns))
                    or (
                        prev2_clean_ut
                        and matches_with_proclitics(prev2_clean_ut, _pl_nouns)
                        and prev_clean_ut.endswith("ות")
                        and strip_proclitic_prefix(prev_clean_ut, _nisba_ut_stems, allow_leading_he_drop=False) is None
                        and next_clean_ut not in ("הוא", "היא", "הרי", "זה", "זו")
                    )
                )
                target_ut = pl_ut if is_pl_mod else sg_ut
                p_ut = point_proclitic_prefix(pf_ut, target_ut) if pf_ut else target_ut
                cand_ut = f"{lead}{p_ut}{trail}"
                if (
                    cand_ut != choices[i]
                    and na.strip_nikud(cand_ut) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, cand_ut)
                ):
                    choices[i] = cand_ut
                    layer_tags[i] = "valency_abstract_ut_vs_plural_ot"
            else:
                abs_hit = strip_proclitic_prefix(w, _abs_ut_only_stems, allow_leading_he_drop=False)
                if abs_hit is not None:
                    pf_ab, st_ab = abs_hit
                    next2_clean_ut = (
                        stripped[i + 2]
                        if i + 2 < n
                        and not raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                        and not raw_words[i + 1].rstrip().endswith((",", ".", ";", ":", "?", "!"))
                        else ""
                    )
                    is_pl_adj = st_ab in ("שלימות", "שלמות") and bool(
                        (prev_clean_ut and matches_with_proclitics(prev_clean_ut, _pl_nouns))
                        or (
                            next_clean_ut in ("הן", "היו", "יהיו")
                            and next2_clean_ut
                            and matches_with_proclitics(next2_clean_ut, _pl_nouns)
                        )
                    )
                    is_sg_ctx = not is_pl_adj
                    if is_sg_ctx:
                        p_ab = (
                            point_proclitic_prefix(pf_ab, _abs_ut_only_stems[st_ab])
                            if pf_ab
                            else _abs_ut_only_stems[st_ab]
                        )
                        cand_ab = f"{lead}{p_ab}{trail}"
                        if (
                            cand_ab != choices[i]
                            and na.strip_nikud(cand_ab) == na.strip_nikud(rtok)
                            and na.matches_printer_vowels(rtok, cand_ab)
                        ):
                            choices[i] = cand_ab
                            layer_tags[i] = "valency_abstract_ut_singular"

        # Structural 5e: Rabbinic ketiv-qere guard — masculine `שהוא` outside direct Pentateuch verse overlays is never `שֶׁהִוא`
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and "שֶׁהִוא" in choices[i] and w.endswith("שהוא"):
            cand_shehu = choices[i].replace("שֶׁהִוא", "שֶׁהוּא")
            if na.strip_nikud(cand_shehu) == na.strip_nikud(rtok) and na.matches_printer_vowels(rtok, cand_shehu):
                choices[i] = cand_shehu
                layer_tags[i] = "valency_rabbinic_shehu_lock"

        # Structural 5d: Construct plural (`פְּנֵי`, `עֵינֵי`, `יְדֵי`, `דִּבְרֵי`, `בְּנֵי`) before Divine Name, reflexives, or human/proper nouns (never 1cs `-ַי`/`-ָי`/`-ִי`)
        _nxt_cstr_tok = (
            norm_quotes(raw_words[i + 1].strip('.,;:?!()[]" '))
            if i + 1 < n and not raw_words[i].rstrip().endswith((",", ".", ";", ":", "?", "!"))
            else ""
        )
        if (
            layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and _nxt_cstr_tok
            and (
                _nxt_cstr_tok
                in (
                    "ה'",
                    'הקב"ה',
                    'השי"ת',
                    "אלקים",
                    "אלהים",
                    "עצמו",
                    "עצמם",
                    "עצמה",
                    "עצמנו",
                    "עצמכם",
                    "עצמיכם",
                    "ביתו",
                    "ביתם",
                    "יוסף",
                    "יעקב",
                    "משה",
                    "אהרן",
                    "אברהם",
                    "יצחק",
                    "דוד",
                    "שלמה",
                    "ישראל",
                    "האדם",
                    "העולם",
                    "הכתוב",
                    "התורה",
                    "חכמים",
                    'חז"ל',
                    'רז"ל',
                )
            )
            and w.endswith("י")
        ):
            _div_cstr_map = {
                "פני": "פְּנֵי",
                "עיני": "עֵינֵי",
                "ידי": "יְדֵי",
                "דברי": "דִּבְרֵי",
                "בני": "בְּנֵי",
            }
            cstr_hit = strip_proclitic_prefix(w, _div_cstr_map, allow_leading_he_drop=False)
            if cstr_hit is not None:
                pf_dc, st_dc = cstr_hit
                p_dc = point_proclitic_prefix(pf_dc, _div_cstr_map[st_dc]) if pf_dc else _div_cstr_map[st_dc]
                cand_dc = f"{lead}{p_dc}{trail}"
                if (
                    cand_dc != choices[i]
                    and na.strip_nikud(cand_dc) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, cand_dc)
                ):
                    choices[i] = cand_dc
                    layer_tags[i] = "valency_construct_before_divine_name"

        # Structural 6: Universal Hebrew phonological impossibility guard (word-agnostic)
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS:
            _cl, ch_core, _ct = strip_outer_punct(choices[i])
            nxt_c = stripped[i + 1] if i + 1 < n else ""
            phon_defect = is_phonologically_impossible_nikud(ch_core, nxt_c)
            if phon_defect:
                repaired_core: str | None = None
                if phon_defect == "mah_segol_before_non_guttural":
                    repaired_core = "מַה"
                elif phon_defect == "kamah_segol":
                    repaired_core = "כַּמָּה"
                elif phon_defect == "post_she_heh_shva":
                    repaired_core = ch_core.replace("ה\u05b0יו", "ה\u05b8יו", 1)
                else:
                    cand_rep = repair_impossible_phonological_nikud(ch_core, nxt_c)
                    if cand_rep != ch_core and not is_phonologically_impossible_nikud(cand_rep, nxt_c):
                        repaired_core = cand_rep
                    elif w in learned_canonicals:
                        repaired_core = learned_canonicals[w]
                if repaired_core is None:
                    # Prefer first Dicta option that does not violate phonological grammar
                    for opt in opts:
                        opt_clean = na.clean_dicta_option(opt).strip(na.PUNCT_TRIM)
                        if (
                            opt_clean
                            and strip_diacritics(opt_clean) == w
                            and not is_phonologically_impossible_nikud(opt_clean, nxt_c)
                        ):
                            repaired_core = opt_clean
                            break
                if repaired_core:
                    proj = na.project_nikud_onto_raw(rtok, repaired_core)
                    if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                        choices[i] = proj
                        layer_tags[i] = f"colloc_phonological_{phon_defect}"
                        continue

        # Adaptive learned bigram overrides (exact + proclitic-projected from AdaptiveLearningStore)
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and bigrams_by_cons:
            bg_cands: list[tuple[str, JsonObject]] = []
            if w in bigrams_by_cons:
                bg_cands.extend(("", bg_it) for bg_it in bigrams_by_cons[w])
            else:
                bg_hit = strip_proclitic_prefix(w, bigrams_by_cons, allow_leading_he_drop=False)
                if bg_hit is not None and len(bg_hit[1]) >= 3:
                    bg_cands.extend((bg_hit[0], bg_it) for bg_it in bigrams_by_cons[bg_hit[1]])
            applied_bg = False
            for pf_bg, bg in bg_cands:
                direction = bg.get("direction")
                nbr_c = str(bg.get("neighbor_cons") or bg.get("neighbor_stem") or "")
                tgt_p = str(bg.get("target_pointed") or "")
                use_proc = bool(bg.get("match_proclitics", False))
                if not nbr_c or not tgt_p:
                    continue
                if direction == "next" and i + 1 < n:
                    nxt_norm = norm_quotes(stripped[i + 1])
                    hit_nbr = matches_with_proclitics(nxt_norm, [nbr_c]) if use_proc else (nxt_norm == nbr_c)
                elif direction == "prev" and i >= 1:
                    prv_norm = norm_quotes(stripped[i - 1])
                    hit_nbr = matches_with_proclitics(prv_norm, [nbr_c]) if use_proc else (prv_norm == nbr_c)
                elif direction == "prev_win2":
                    hit_nbr = any(norm_quotes(stripped[j]) == nbr_c for j in (i - 1, i - 2) if j >= 0)
                elif direction == "next_win2":
                    hit_nbr = any(norm_quotes(stripped[j]) == nbr_c for j in (i + 1, i + 2) if j < n)
                else:
                    hit_nbr = False
                if hit_nbr:
                    eff_tgt_p = normalize_pointed_hebrew_surface(
                        point_proclitic_prefix(pf_bg, tgt_p) if pf_bg else tgt_p
                    )
                    proj = na.project_nikud_onto_raw(rtok, eff_tgt_p)
                    if (
                        proj
                        and canonicalize_pointed_hebrew_key(proj) != canonicalize_pointed_hebrew_key(choices[i])
                        and (not pf_bg or preserves_proclitic_grammatical_feature(choices[i], pf_bg, proj))
                        and na.has_vowel(proj)
                        and na.strip_nikud(proj) == na.strip_nikud(rtok)
                        and na.matches_printer_vowels(rtok, proj)
                        and not is_phonologically_impossible_nikud(
                            strip_outer_punct(proj)[1], stripped[i + 1] if i + 1 < n else ""
                        )
                    ):
                        choices[i] = proj
                        layer_tags[i] = "colloc_learned_bigram"
                        applied_bg = True
                        break
            if applied_bg:
                continue

        # Adaptive learned non-homograph unigram canonicals (OOV / optionless fallback on >=5-letter non-homographs)
        if (
            learned_canonicals
            and len(w) >= 5
            and (not na.has_vowel(choices[i]) or not opts)
            and layer_tags[i] not in _PROTECTED_OVERLAY_TAGS
            and not layer_tags[i].startswith(("colloc_", "valency_"))
            and w not in rule_stems
            and w not in bigrams_by_cons
        ):
            can_tgt = learned_canonicals.get(w)
            if can_tgt:
                proj_can = normalize_pointed_hebrew_surface(na.project_nikud_onto_raw(rtok, can_tgt) or "")
                if (
                    proj_can
                    and canonicalize_pointed_hebrew_key(proj_can) != canonicalize_pointed_hebrew_key(choices[i])
                    and na.has_vowel(proj_can)
                    and na.strip_nikud(proj_can) == na.strip_nikud(rtok)
                    and na.matches_printer_vowels(rtok, proj_can)
                    and not is_phonologically_impossible_nikud(
                        strip_outer_punct(proj_can)[1], stripped[i + 1] if i + 1 < n else ""
                    )
                ):
                    choices[i] = proj_can
                    layer_tags[i] = "colloc_learned_unigram_canonical"

        # Final morph-valency invariant check after declarative/learned rules so statistical rules never introduce Law N1-N9 traps
        if layer_tags[i] not in _PROTECTED_OVERLAY_TAGS and layer_tags[i].startswith("colloc_learned"):
            _post_mf = _repair_ctx_morph(
                choices[i],
                rtok,
                raw_words[i - 1] if i >= 1 else "",
                raw_words[i + 1] if i + 1 < n else "",
                learning_path=learning_path,
            )
            if _post_mf is not None and na.strip_nikud(_post_mf[0]) == na.strip_nikud(rtok):
                choices[i] = _post_mf[0]
                layer_tags[i] = _post_mf[1]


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
_QUOTE_CUE_PREV = frozenset({"כתיב", "נאמר", "כתוב", 'כמ"ש'})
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
    *,
    suppressed_rules: Collection[str] | None = None,
) -> tuple[str | None, list[str]]:
    """
    General Morphological Clash Sieve (Layer 4).
    Respects `AdaptiveLearningStore` (`nikud.suppressed_morph_rules`) and returns
    `(rule_tag, augmented_options)` or `(None, opts)`.
    """
    rule_tag, cand_opts = _classify_morph_clash_inner(raw_tok, chosen, opts, morph_list, stripped, tok_idx, layer_tags)
    if rule_tag is None:
        return None, cand_opts
    supp = suppressed_rules
    if supp is None:
        _, supp = _load_learned_nikud_state()
    if rule_tag in supp:
        return None, opts
    return rule_tag, cand_opts


def _classify_morph_clash_inner(
    raw_tok: str,
    chosen: str,
    opts: list[str],
    morph_list: list[dict[str, str]],
    stripped: list[str],
    tok_idx: int,
    layer_tags: list[str],
) -> tuple[str | None, list[str]]:
    """Core rule matcher behind `classify_morph_clash()`."""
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

    # Rule 4: Habitual past הָיָ'/הָיָה/הָיוּ (or coordinated participle) + מ- participle vs מִקָּרְבָּן / מִטְרָדוֹ
    if core.startswith("מ") and len(lets) >= 4:
        prev_win = stripped[max(0, tok_idx - 6) : tok_idx]
        has_coord_next = tok_idx + 1 < n and stripped[tok_idx + 1].startswith("ומ")
        if any(p in _HAYA_CUES or p in ("הי", "יהי", "והי", "שהי") for p in prev_win) or has_coord_next:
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

    # Rule 9c: Quote-cue or post-וכו' vav-hahipuch (`כתיב וַיִּ...` vs `וְיִ...`, `וכו' וַיַּ...` vs `וְיַ...`)
    if core.startswith(("וי", "ות", "וא")) and tok_idx >= 1:
        prev_w = stripped[tok_idx - 1]
        if matches_with_proclitics(prev_w, _QUOTE_CUE_PREV) or raw_tok.startswith(('"', "”", "“")):
            if c_norm.startswith("ו\u05b0") and any(
                na.clean_dicta_option(o).lstrip(na.PUNCT_TRIM).startswith("ו\u05b7") for o in cand_opts[1:]
            ):
                return "r9c_quote_vav_hahipuch", cand_opts
        if prev_w in ("וכו'", "וכו׳", "וכו") and c_norm.startswith("\u05d5\u05b7\u05d9\u05bc"):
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
            or (
                _morph_has(m0, "NOUN")
                and any(
                    _morph_has(morph_list[k] if k < len(morph_list) else {}, "VERB") for k in range(1, len(cand_opts))
                )
            )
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
    bare_core = strip_proclitics(core, max_strip=1, min_stem_len=3)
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
            if tok_idx >= 1 and (
                stripped[tok_idx - 1] in ("מה", "כל", "עד")
                or (
                    not core.startswith("ש")
                    and matches_with_proclitics(stripped[tok_idx - 1], ("אחר", "קודם", "בעת", "בשעת"))
                )
            ):
                return "r14_o_vs_u_pos_clash", cand_opts
    if strip_proclitics(core, max_strip=1, min_stem_len=4) == "האדם" and "\u05d0\u05b1\u05d3" in c_norm:
        return "r14_haadam_vs_haedom", cand_opts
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
    data = json.loads(CONTEXTUAL_OVERRIDES_PATH.read_text(encoding="utf-8"))
    gate(
        isinstance(data, dict),
        "nikud_repair",
        "corrupt_overrides",
        f"Corrupt nikud_contextual_overrides JSON at {CONTEXTUAL_OVERRIDES_PATH}",
    )
    ov = data.get("overrides")
    if ov is None:
        return {}
    gate(
        isinstance(ov, dict),
        "nikud_repair",
        "corrupt_overrides",
        f"Invalid 'overrides' field in {CONTEXTUAL_OVERRIDES_PATH}",
    )
    return {str(k): str(v) for k, v in ov.items()}


def save_contextual_overrides(ov_map: dict[str, str]) -> None:
    atomic_write_json(
        CONTEXTUAL_OVERRIDES_PATH,
        {
            "schema_version": "1.0.0",
            "description": "Context-specific Layer 4 homograph resolutions keyed by maamar:seg:tok:cons (0 LLM tokens on future passes).",
            "overrides": dict(sorted(ov_map.items())),
        },
    )


def _scoped_mids_from_run_dir(run_dir: Path | None) -> set[str] | None:
    if run_dir is None:
        return None
    for fname in ("tokens_index.json", "raw_ingested.json", "split_units.json"):
        p = run_dir / fname
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if isinstance(data.get("maamarim"), list):
                    return {str(m["maamar_id"]) for m in data["maamarim"] if m.get("maamar_id")}
                if isinstance(data.get("units"), list):
                    return {str(u["maamar_id"]) for u in data["units"] if u.get("maamar_id")}
                return {str(k) for k in data.keys()}
    return None


_NIKUD_WORKER_STACK: ExitStack | None = None
_NIKUD_WORKER_CONN: sqlite3.Connection | None = None
_NIKUD_WORKER_SHINGLE: dict[tuple[str, ...], list[tuple[str, list[str]]]] = {}
_NIKUD_WORKER_IDIOM: dict[tuple[str, str], tuple[str, list[str]]] = {}
_NIKUD_WORKER_OVERRIDES: dict[str, str] = {}
_NIKUD_WORKER_CTX_OVERRIDES: dict[str, str] = {}
_NIKUD_WORKER_CACHE_DIR: Path | None = None
_NIKUD_WORKER_WANT_PROV: bool = False


def _close_nikud_worker() -> None:
    global _NIKUD_WORKER_CONN, _NIKUD_WORKER_STACK
    if _NIKUD_WORKER_STACK is not None:
        try:
            _NIKUD_WORKER_STACK.close()
        except sqlite3.Error:
            pass
        _NIKUD_WORKER_STACK = None
    _NIKUD_WORKER_CONN = None


def _init_nikud_layers_worker(
    db_path_str: str,
    cache_dir_str: str,
    overrides: dict[str, str],
    ctx_overrides: dict[str, str],
    want_provenance: bool,
) -> None:
    global _NIKUD_WORKER_CONN, _NIKUD_WORKER_STACK, _NIKUD_WORKER_SHINGLE, _NIKUD_WORKER_IDIOM
    global _NIKUD_WORKER_OVERRIDES, _NIKUD_WORKER_CTX_OVERRIDES, _NIKUD_WORKER_CACHE_DIR, _NIKUD_WORKER_WANT_PROV
    _close_nikud_worker()
    w_stack = ExitStack()
    w_con = w_stack.enter_context(open_sqlite(Path(db_path_str), readonly=True))
    w_cur = w_con.cursor()
    _NIKUD_WORKER_STACK = w_stack
    _NIKUD_WORKER_CONN = w_con
    _NIKUD_WORKER_SHINGLE = build_tanach_shingle_index(w_cur)
    _NIKUD_WORKER_IDIOM = build_shadow_idiom_index(w_cur)
    _NIKUD_WORKER_OVERRIDES = dict(overrides)
    _NIKUD_WORKER_CTX_OVERRIDES = dict(ctx_overrides)
    _NIKUD_WORKER_CACHE_DIR = Path(cache_dir_str)
    _NIKUD_WORKER_WANT_PROV = bool(want_provenance)
    atexit.register(_close_nikud_worker)


def _init_nikud_overlay_worker(db_path_str: str, ctx_overrides: dict[str, str]) -> None:
    global _NIKUD_WORKER_CONN, _NIKUD_WORKER_STACK, _NIKUD_WORKER_SHINGLE, _NIKUD_WORKER_CTX_OVERRIDES
    _close_nikud_worker()
    w_stack = ExitStack()
    w_con = w_stack.enter_context(open_sqlite(Path(db_path_str), readonly=True))
    w_cur = w_con.cursor()
    _NIKUD_WORKER_STACK = w_stack
    _NIKUD_WORKER_CONN = w_con
    _NIKUD_WORKER_SHINGLE = build_tanach_shingle_index(w_cur)
    _NIKUD_WORKER_CTX_OVERRIDES = dict(ctx_overrides)
    atexit.register(_close_nikud_worker)


def _process_layers_1_to_3_single_shard(
    sp: Path,
    cur: sqlite3.Cursor,
    *,
    cache_dir: Path,
    overrides: dict[str, str],
    ctx_overrides: dict[str, str],
    shingle_index: dict[tuple[str, ...], list[tuple[str, list[str]]]],
    idiom_index: dict[tuple[str, str], tuple[str, list[str]]],
    want_provenance: bool,
) -> tuple[str, dict[int, JsonObject], dict[str, int], JsonObject]:
    doc = json.loads(sp.read_text(encoding="utf-8"))
    mid = str(doc["maamar_id"])
    cpath = cache_dir / f"{mid}.json"
    gate(
        cpath.exists(),
        "repair_nikud_and_homographs",
        "missing_dicta_cache",
        f"Missing Dicta cache for {mid}; run --fetch-dicta first.",
    )
    cache = json.loads(cpath.read_text(encoding="utf-8"))["segments"]
    shard_stats: dict[str, int] = {
        "total_tokens": 0,
        "skipped": 0,
        "pointed_layers_1_3": 0,
        "residual_oov": 0,
        "retained_old_fallback": 0,
        "sefaria_overlays": 0,
        "shingle_overlays": 0,
        "repeat_propagations": 0,
        "colloc_fixes": 0,
        "ctx_overrides_applied": 0,
    }
    shard_prov: JsonObject | None = {} if want_provenance else None
    seg_states: dict[int, JsonObject] = {}

    for seg in doc["segments"]:
        s_idx = seg["seg_index"]
        raw = seg["source_raw"]
        old_nk = seg["source_nikud"]
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        raw_words = [t[2] for t in tok_spans]
        old_words = old_nk.split()
        seg_sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        c_seg = cache[str(s_idx)]
        cached_sha = c_seg.get("seg_raw_sha256")
        gate(
            c_seg["raw_toks"] == raw_words and (not cached_sha or cached_sha == seg_sha),
            "repair_nikud_and_homographs",
            "cache_token_mismatch",
            f"Token or hash mismatch in cache {mid}:{s_idx}",
        )
        all_opts: list[list[str]] = [
            [
                o
                for o in (opts_i or ())
                if strip_diacritics(o).strip(na.PUNCT_TRIM) == strip_diacritics(raw_words[t_i]).strip(na.PUNCT_TRIM)
            ]
            for t_i, opts_i in enumerate(c_seg["opts"])
        ]
        all_morphs: list[list[dict[str, str]]] = c_seg.get("morph") or [[] for _ in raw_words]

        choices: list[str] = []
        layer_tags: list[str] = []

        for idx, rtok in enumerate(raw_words):
            shard_stats["total_tokens"] += 1
            if na.should_skip_token_nikud(rtok):
                choices.append(rtok)
                layer_tags.append("skip")
                shard_stats["skipped"] += 1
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

        # Layer 3A: Sefaria citation overlay + uncited Tanach shingle overlay
        before_sef = list(layer_tags)
        overlay_sefaria_citations(
            doc,
            seg,
            tok_spans,
            cur,
            choices,
            layer_tags,
            all_opts=all_opts,
            provenance_out=shard_prov,
        )
        for idx in range(len(raw_words)):
            if layer_tags[idx] == "sefaria_overlay" and before_sef[idx] != "sefaria_overlay":
                shard_stats["sefaria_overlays"] += 1

        if shingle_index:
            shard_stats["shingle_overlays"] += overlay_uncited_shingles(
                tok_spans,
                shingle_index,
                choices,
                layer_tags,
                all_opts=all_opts,
                provenance_out=shard_prov,
                prov_prefix=f"{mid}:{s_idx}",
            )
        if idiom_index:
            overlay_shadow_idioms(
                tok_spans,
                idiom_index,
                choices,
                layer_tags,
                provenance_out=shard_prov,
                prov_prefix=f"{mid}:{s_idx}",
            )

        # Layer 3B: deterministic collocations + Chassidic register lexicon
        before_col = list(layer_tags)
        apply_collocation_guardrails(raw_words, all_opts, choices, layer_tags)
        for idx in range(len(raw_words)):
            if layer_tags[idx].startswith("colloc_") and not before_col[idx].startswith("colloc_"):
                shard_stats["colloc_fixes"] += 1

        # Tally coverage
        oov_indices: list[int] = []
        for idx, ch in enumerate(choices):
            if layer_tags[idx] == "skip":
                continue
            if na.has_vowel(ch):
                shard_stats["pointed_layers_1_3"] += 1
            else:
                if (
                    len(old_words) == len(raw_words)
                    and na.has_vowel(old_words[idx])
                    and na.matches_printer_vowels(raw_words[idx], old_words[idx])
                    and na.strip_nikud(old_words[idx]) == na.strip_nikud(raw_words[idx])
                ):
                    choices[idx] = old_words[idx]
                    layer_tags[idx] = "retained_old"
                    shard_stats["retained_old_fallback"] += 1
                else:
                    oov_indices.append(idx)
                    shard_stats["residual_oov"] += 1

        seg_states[s_idx] = {
            "seg_index": s_idx,
            "tok_spans": tok_spans,
            "raw_words": raw_words,
            "all_opts": all_opts,
            "all_morphs": all_morphs,
            "choices": choices,
            "layer_tags": layer_tags,
            "oov_indices": oov_indices,
            "step_he": seg.get("step_he") or doc.get("mavo", {}).get("summary_he", ""),
        }

    # Propagate canonical vocalizations across intra-maamar repeats, then re-enforce collocation guardrails
    shard_stats["repeat_propagations"] += propagate_canonical_vocalization_in_maamar(
        list(seg_states.values()),
        mid=mid,
        provenance_out=shard_prov,
    )
    for st_re in seg_states.values():
        apply_collocation_guardrails(st_re["raw_words"], st_re["all_opts"], st_re["choices"], st_re["layer_tags"])

    # Layer 3C: persistent contextual overrides (preserve Sefaria and shingle overlays)
    for s_idx, st in seg_states.items():
        st_raw = st["raw_words"]
        st_choices = st["choices"]
        st_tags = st["layer_tags"]
        st_oov = set(st["oov_indices"])
        for idx, rtok in enumerate(st_raw):
            if st_tags[idx] in ("skip", "sefaria_overlay", "shingle_overlay", "canonical_repeat_overlay"):
                continue
            core_cons = na.strip_nikud(rtok)
            ckey = f"{mid}:{s_idx}:{idx}:{core_cons}"
            if ckey in ctx_overrides:
                proj = na.project_nikud_onto_raw(rtok, ctx_overrides[ckey])
                if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                    st_choices[idx] = proj
                    st_tags[idx] = "ctx_override"
                    shard_stats["ctx_overrides_applied"] += 1
                    if idx in st_oov:
                        st_oov.remove(idx)
                        shard_stats["residual_oov"] = max(0, shard_stats["residual_oov"] - 1)
                        shard_stats["pointed_layers_1_3"] += 1
        st["oov_indices"] = sorted(st_oov)

    return mid, seg_states, shard_stats, (shard_prov or {})


def _layers_1_to_3_shard_worker(sp_str: str) -> tuple[str, dict[int, JsonObject], dict[str, int], JsonObject]:
    if _NIKUD_WORKER_CONN is None or _NIKUD_WORKER_CACHE_DIR is None:
        raise RuntimeError("Nikud layers worker was not initialized")
    return _process_layers_1_to_3_single_shard(
        Path(sp_str),
        _NIKUD_WORKER_CONN.cursor(),
        cache_dir=_NIKUD_WORKER_CACHE_DIR,
        overrides=_NIKUD_WORKER_OVERRIDES,
        ctx_overrides=_NIKUD_WORKER_CTX_OVERRIDES,
        shingle_index=_NIKUD_WORKER_SHINGLE,
        idiom_index=_NIKUD_WORKER_IDIOM,
        want_provenance=_NIKUD_WORKER_WANT_PROV,
    )


def _overlay_only_shard_worker(sp_str: str) -> tuple[str, bool, JsonObject | None, JsonObject]:
    if _NIKUD_WORKER_CONN is None:
        raise RuntimeError("Nikud overlay worker was not initialized")
    sp = Path(sp_str)
    doc = json.loads(sp.read_text(encoding="utf-8"))
    shard_prov: JsonObject = {}
    changed = apply_post_merge_overlay_to_doc(
        doc,
        _NIKUD_WORKER_CONN.cursor(),
        ctx_overrides=_NIKUD_WORKER_CTX_OVERRIDES,
        shingle_index=_NIKUD_WORKER_SHINGLE,
        provenance_out=shard_prov,
    )
    return sp_str, changed, (doc if changed else None), shard_prov


def run_layers_1_to_3(
    sqlite_conn: sqlite3.Connection,
    *,
    scope_mids: set[str] | None = None,
    provenance_out: JsonObject | None = None,
    max_workers: int | None = None,
) -> tuple[dict[str, dict[int, JsonObject]], dict[str, int]]:
    """Run Layers 1-3 + existing/contextual overrides across all shards and return rich state per segment."""
    overrides = na.load_overrides(OVERRIDES_PATH)
    ctx_overrides = load_contextual_overrides()
    stats = {
        "total_tokens": 0,
        "skipped": 0,
        "pointed_layers_1_3": 0,
        "residual_oov": 0,
        "retained_old_fallback": 0,
        "sefaria_overlays": 0,
        "shingle_overlays": 0,
        "repeat_propagations": 0,
        "colloc_fixes": 0,
        "ctx_overrides_applied": 0,
    }
    shard_state: dict[str, dict[int, JsonObject]] = {}

    target_paths: list[Path] = []
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc_hdr = json.loads(sp.read_text(encoding="utf-8"))
        mid = str(doc_hdr["maamar_id"])
        if scope_mids is not None and mid not in scope_mids:
            continue
        cpath = CACHE_DIR / f"{mid}.json"
        if not cpath.exists():
            hydrate_maamar_nakdan_cache(mid, doc_hdr, cache_dir=CACHE_DIR, nakdan_raw_dir=NAKDAN_RAW_DIR)
        target_paths.append(sp)

    db_file = resolve_sqlite_file_path(sqlite_conn)
    want_prov = provenance_out is not None
    workers = (
        resolve_worker_count(len(target_paths), cap=8, min_items=4, max_workers=max_workers)
        if db_file is not None
        else 1
    )

    if workers > 1 and db_file is not None:
        results = run_process_map(
            _layers_1_to_3_shard_worker,
            [str(p) for p in target_paths],
            cap=8,
            min_items=4,
            max_workers=workers,
            initializer=_init_nikud_layers_worker,
            initargs=(str(db_file), str(CACHE_DIR), overrides, ctx_overrides, want_prov),
        )
        for mid, seg_states, shard_stats, shard_prov in results:
            shard_state[mid] = seg_states
            for k, v in shard_stats.items():
                stats[k] += v
            if provenance_out is not None and shard_prov:
                provenance_out.update(shard_prov)
    else:
        cur = sqlite_conn.cursor()
        shingle_index = build_tanach_shingle_index(cur)
        idiom_index = build_shadow_idiom_index(cur)
        for sp in target_paths:
            mid, seg_states, shard_stats, shard_prov = _process_layers_1_to_3_single_shard(
                sp,
                cur,
                cache_dir=CACHE_DIR,
                overrides=overrides,
                ctx_overrides=ctx_overrides,
                shingle_index=shingle_index,
                idiom_index=idiom_index,
                want_provenance=want_prov,
            )
            shard_state[mid] = seg_states
            for k, v in shard_stats.items():
                stats[k] += v
            if provenance_out is not None and shard_prov:
                provenance_out.update(shard_prov)

    return shard_state, stats


def cmd_prepare_homograph_batches(run_dir: Path | None = None) -> int:
    from collections import Counter

    batch_dir = (run_dir / "nikud_batches") if run_dir is not None else BATCH_DIR
    batch_dir.mkdir(parents=True, exist_ok=True)
    for f in batch_dir.glob("*.json"):
        f.unlink()

    scope_mids = _scoped_mids_from_run_dir(run_dir)
    with open_sqlite(SQLITE_PATH) as conn:
        shard_state, stats = run_layers_1_to_3(conn, scope_mids=scope_mids)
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

    oov_items: list[JsonObject] = []
    seen_oov_ctx: dict[tuple[str, str], JsonObject] = {}
    homograph_items: list[JsonObject] = []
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
                elif tag in ("dicta_ktm", "colloc_learned_bigram"):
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

    batches: list[list[JsonObject]] = []
    cur_b: list[JsonObject] = []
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
        bp = batch_dir / f"nhbatch_{b_idx:02d}.json"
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


_ARAMAIC_LEIH_PREV_STEMS: frozenset[str] = frozenset(
    {"שלח", "קרי", "אמר", "קאמר", "יהיב", "אית", "לית", "הוי", "קשיא", "ניחא"}
)


def _apply_universal_phonological_and_aramaic_cleanup(
    nikud_text: str,
    *,
    sefaria_protected_indices: frozenset[int] = frozenset(),
) -> str:
    if not nikud_text:
        return nikud_text
    parts = re.split(r"(\s+)", nikud_text)
    word_cons_by_part: dict[int, str] = {}
    word_ord_by_part: dict[int, int] = {}
    w_ord = 0
    for p_idx, part in enumerate(parts):
        if part and not part.isspace():
            word_cons_by_part[p_idx] = strip_diacritics(part).strip(na.PUNCT_TRIM)
            word_ord_by_part[p_idx] = w_ord
            w_ord += 1
    non_ws_indices = sorted(word_cons_by_part)
    next_cons_for_part: dict[int, str] = {
        non_ws_indices[k]: word_cons_by_part[non_ws_indices[k + 1]] for k in range(len(non_ws_indices) - 1)
    }
    prev_cons = ""
    out_parts: list[str] = []
    for p_idx, part in enumerate(parts):
        if not part or part.isspace():
            out_parts.append(part)
            continue
        nxt_cons = (
            "" if word_ord_by_part.get(p_idx, -1) in sefaria_protected_indices else next_cons_for_part.get(p_idx, "")
        )
        fixed = repair_impossible_phonological_nikud(part, nxt_cons)
        cons_clean = strip_diacritics(fixed).strip(na.PUNCT_TRIM).replace("׳", "'")
        if (
            cons_clean == "לי'"
            and prev_cons
            and matches_with_proclitics(prev_cons, _ARAMAIC_LEIH_PREV_STEMS)
            and "לִי" in fixed
        ):
            cand_leih = fixed.replace("לִי", "לֵי", 1)
            if strip_diacritics(cand_leih) == strip_diacritics(fixed):
                fixed = cand_leih
        out_parts.append(fixed)
        if cons_clean:
            prev_cons = cons_clean.rstrip("'")
    res = "".join(out_parts)
    return res if strip_diacritics(res) == strip_diacritics(nikud_text) else nikud_text


def apply_post_merge_overlay_to_doc(
    doc: JsonObject,
    sqlite_cur: sqlite3.Cursor,
    ctx_overrides: dict[str, str],
    *,
    shingle_index: dict[tuple[str, ...], list[tuple[str, list[str]]]],
    provenance_out: JsonObject | None = None,
) -> bool:
    """Apply Sefaria citation overlay, shingle overlay, repeat propagation, collocation guardrails, and overrides."""
    mid = doc.get("maamar_id", "")
    changed = False
    idiom_idx = build_shadow_idiom_index(sqlite_cur)

    seg_records: list[JsonObject] = []
    for seg in doc.get("segments", []):
        raw = seg.get("source_raw", "")
        old_nk = seg.get("source_nikud", "")
        tok_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
        nk_spans = [m.group(0) for m in re.finditer(r"\S+", old_nk)]
        if not tok_spans or len(nk_spans) != len(tok_spans):
            continue
        choices = [
            t[2] if (na.should_skip_token_nikud(t[2]) and not na.has_vowel(t[2])) else nk_w
            for t, nk_w in zip(tok_spans, nk_spans, strict=True)
        ]
        tags = ["skip" if na.should_skip_token_nikud(t[2]) else "existing" for t in tok_spans]
        all_opts: list[list[str]] = [[] for _ in tok_spans]
        overlay_sefaria_citations(
            doc,
            seg,
            tok_spans,
            sqlite_cur,
            choices,
            tags,
            all_opts=all_opts,
            provenance_out=provenance_out,
        )
        if shingle_index:
            overlay_uncited_shingles(
                tok_spans,
                shingle_index,
                choices,
                tags,
                all_opts=all_opts,
                provenance_out=provenance_out,
                prov_prefix=f"{mid}:{seg.get('seg_index')}",
            )
        seg_records.append(
            {
                "seg": seg,
                "seg_index": int(seg.get("seg_index") or 0),
                "raw": raw,
                "old_nk": old_nk,
                "tok_spans": tok_spans,
                "raw_words": [t[2] for t in tok_spans],
                "choices": choices,
                "layer_tags": tags,
            }
        )

    if seg_records:
        if idiom_idx:
            for rec in seg_records:
                overlay_shadow_idioms(
                    rec["tok_spans"],
                    idiom_idx,
                    rec["choices"],
                    rec["layer_tags"],
                    provenance_out=provenance_out,
                    prov_prefix=f"{mid}:{rec['seg_index']}",
                )
        propagate_canonical_vocalization_in_maamar(seg_records, mid=mid, provenance_out=provenance_out)
        # Project unambiguous >=4-letter non-homograph vocalized tokens from each segment's own cited excerpts (e.g. Zohar 'רָחִים', 'אִתְפְּרַשׁ')
        _poly_cons = tuple(
            {str(r["stem"]) for r in load_rabbinic_nikud_rules()}
            | {
                "אבל",
                "אותה",
                "שנים",
                "חטא",
                "מטה",
                "נחש",
                "מצרים",
                "עשו",
                "אות",
                "עול",
                "שאול",
                "אחיו",
                "שם",
                "חיות",
            }
        )
        cits_by_seg_ov: dict[int, list[str]] = defaultdict(list)
        for c_ov in doc.get("citations") or []:
            if isinstance(c_ov, dict) and c_ov.get("canonical_excerpt_he"):
                cits_by_seg_ov[int(c_ov.get("seg_index") or 0)].append(str(c_ov["canonical_excerpt_he"]))
        for rec_w in seg_records:
            s_i_w = int(rec_w["seg_index"])
            seg_wit_map: dict[str, set[str]] = defaultdict(set)
            for ex_w in cits_by_seg_ov.get(s_i_w, ()):
                for m_wt in re.finditer(r"\S+", ex_w):
                    _lw, core_wt, _tw = strip_outer_punct(m_wt.group(0))
                    if not na.has_vowel(core_wt):
                        continue
                    cons_wt = na.strip_nikud(core_wt)
                    if (
                        len(cons_wt) >= 4
                        and not matches_with_proclitics(cons_wt, _poly_cons)
                        and re.fullmatch(r"[א-ת]+", cons_wt)
                    ):
                        seg_wit_map[cons_wt].add(canonicalize_pointed_hebrew_key(core_wt))
            unambig_wit = {k: next(iter(v)) for k, v in seg_wit_map.items() if len(v) == 1}
            if unambig_wit:
                for idx_w, (_, _, rtok_w) in enumerate(rec_w["tok_spans"]):
                    if rec_w["layer_tags"][idx_w] in ("skip", "sefaria_overlay", "shingle_overlay"):
                        continue
                    ld_w, cr_w, tr_w = strip_outer_punct(rtok_w)
                    cs_w = na.strip_nikud(cr_w)
                    if cs_w in unambig_wit:
                        pr_w = na.project_nikud_onto_raw(rtok_w, f"{ld_w}{unambig_wit[cs_w]}{tr_w}")
                        if pr_w and na.has_vowel(pr_w) and na.matches_printer_vowels(rtok_w, pr_w):
                            rec_w["choices"][idx_w] = pr_w
                            rec_w["layer_tags"][idx_w] = "segment_witness_overlay"
            # Intra-segment >=5-letter non-homograph consistency (e.g. 'בְּחַרְקָאיָ\'', 'דִּנְזִיקִין', 'שִׂטְנוֹ')
            seg_tok_forms: dict[str, Counter[str]] = defaultdict(Counter)
            for ch_f in rec_w["choices"]:
                if not na.has_vowel(ch_f):
                    continue
                _lf, cr_f, _tf = strip_outer_punct(ch_f)
                cs_f = na.strip_nikud(cr_f).rstrip("'׳")
                if len(cs_f) >= 5 and cs_f not in _poly_cons:
                    seg_tok_forms[na.strip_nikud(cr_f)][cr_f] += 1
            for idx_f, (_, _, rtok_f) in enumerate(rec_w["tok_spans"]):
                if rec_w["layer_tags"][idx_f] in (
                    "skip",
                    "sefaria_overlay",
                    "shingle_overlay",
                    "segment_witness_overlay",
                ):
                    continue
                ld_f, cr_f, tr_f = strip_outer_punct(rtok_f)
                cs_full = na.strip_nikud(cr_f)
                forms_cnt = seg_tok_forms.get(cs_full)
                if forms_cnt and len(forms_cnt) >= 2:
                    best_form = forms_cnt.most_common(1)[0][0]
                    pr_f = na.project_nikud_onto_raw(rtok_f, f"{ld_f}{best_form}{tr_f}")
                    if pr_f and na.has_vowel(pr_f) and na.matches_printer_vowels(rtok_f, pr_f):
                        rec_w["choices"][idx_f] = pr_f

    oov_ov = {**na.load_overrides(OVERRIDES_PATH), **{k: v for k, v in (ctx_overrides or {}).items() if ":" not in k}}
    single_yod_lex: dict[str, str] = {}
    for rec_lex in seg_records:
        for ch_w in rec_lex["choices"]:
            if not na.has_vowel(ch_w):
                continue
            _, ch_body, _ = strip_outer_punct(ch_w)
            cons_b = na.strip_nikud(ch_body)
            if len(cons_b) >= 3 and cons_b.endswith("י") and not cons_b.endswith("יי") and ch_body.endswith("י"):
                single_yod_lex.setdefault(cons_b, ch_body)

    for rec in seg_records:
        seg = rec["seg"]
        raw = rec["raw"]
        old_nk = rec["old_nk"]
        tok_spans = rec["tok_spans"]
        choices = rec["choices"]
        tags = rec["layer_tags"]
        for idx, (_, _, rtok) in enumerate(tok_spans):
            if tags[idx] in ("skip", "sefaria_overlay", "shingle_overlay"):
                continue
            lead_o, core_o, trail_o = strip_outer_punct(rtok)
            cons_o = na.strip_nikud(core_o)
            if not cons_o:
                continue
            ov_proj: str | None = None
            if cons_o in oov_ov:
                ov_proj = na.project_nikud_onto_raw(rtok, f"{lead_o}{oov_ov[cons_o]}{trail_o}")
            else:
                ov_hit = strip_proclitic_prefix(cons_o, oov_ov, allow_leading_he_drop=False)
                if ov_hit is not None and (
                    not na.has_vowel(choices[idx])
                    or (len(ov_hit[1]) >= 5 and cons_o not in _poly_cons and ov_hit[1] not in _poly_cons)
                    or ov_hit[1] in ("איתא", "אלקות", "כנישו", "מדמא", "למיתי")
                    or (ov_hit[1] == "רגש" and not ov_hit[0].endswith("ה"))
                ):
                    pf_ov, st_ov = ov_hit
                    p_ov = point_proclitic_prefix(pf_ov, oov_ov[st_ov]) if pf_ov else oov_ov[st_ov]
                    ov_proj = na.project_nikud_onto_raw(rtok, f"{lead_o}{p_ov}{trail_o}")
                elif not na.has_vowel(choices[idx]):
                    ov_hit = None
                if ov_proj is None and not na.has_vowel(choices[idx]) and len(cons_o) >= 4 and cons_o.endswith("יי"):
                    sing_cons = cons_o[:-1]
                    sing_p = oov_ov.get(sing_cons) or single_yod_lex.get(sing_cons)
                    if sing_p is None:
                        nis_pool = {**single_yod_lex, **oov_ov}
                        nis_hit = strip_proclitic_prefix(sing_cons, nis_pool, allow_leading_he_drop=False)
                        if nis_hit is not None:
                            sing_p = (
                                point_proclitic_prefix(nis_hit[0], nis_pool[nis_hit[1]])
                                if nis_hit[0]
                                else nis_pool[nis_hit[1]]
                            )
                    if sing_p:
                        ov_proj = na.project_nikud_onto_raw(rtok, f"{lead_o}{sing_p}{trail_o}")
            if ov_proj and na.has_vowel(ov_proj) and na.matches_printer_vowels(rtok, ov_proj):
                choices[idx] = ov_proj
                tags[idx] = "override_cache"
        all_opts = [[] for _ in tok_spans]
        apply_collocation_guardrails([t[2] for t in tok_spans], all_opts, choices, tags)
        for _tp_seg in seg.get("typos") or ():
            if not isinstance(_tp_seg, dict):
                continue
            _tp_cs = int(_tp_seg.get("char_start") or -1)
            _tp_ce = int(_tp_seg.get("char_end") or -1)
            _tp_orig = str(_tp_seg.get("original_he") or "").strip()
            _tp_sugg = str(_tp_seg.get("suggested_he") or "").strip()
            for _t_i, (_ts_s, _ts_e, _ts_rtok) in enumerate(tok_spans):
                if max(_ts_s, _tp_cs) < min(_ts_e, _tp_ce):
                    _l_tp, _c_tp, _r_tp = strip_outer_punct(_ts_rtok)
                    if _tp_orig == "דברנו" and "דברינו" in _tp_sugg and na.strip_nikud(_c_tp) == "דברנו":
                        choices[_t_i] = f"{_l_tp}דְּבָרֵנוּ{_r_tp}"
                        tags[_t_i] = "typo_nominal_projection"
                    elif _tp_orig == "השתוקקת" and "השתוקקות" in _tp_sugg and na.strip_nikud(_c_tp) == "השתוקקת":
                        choices[_t_i] = f"{_l_tp}הִשְׁתּוֹקְקֻת{_r_tp}"
                        tags[_t_i] = "typo_nominal_projection"
        if ctx_overrides and mid:
            s_idx = seg.get("seg_index")
            for idx, (_, _, rtok) in enumerate(tok_spans):
                if tags[idx] in ("skip", "sefaria_overlay", "shingle_overlay"):
                    continue
                ckey = f"{mid}:{s_idx}:{idx}:{na.strip_nikud(rtok)}"
                if ckey in ctx_overrides:
                    proj = na.project_nikud_onto_raw(rtok, ctx_overrides[ckey])
                    if proj and na.has_vowel(proj) and na.matches_printer_vowels(rtok, proj):
                        choices[idx] = proj
                        tags[idx] = "ctx_override"
        tanach_spans = [
            (int(anc.get("char_start") or 0), int(anc.get("char_end") or 0))
            for c_t in (doc.get("citations") or [])
            if int(c_t.get("seg_index") or 0) == int(seg.get("seg_index") or 0) and c_t.get("category") == "tanach"
            for anc in (c_t.get("source_anchor"), *(c_t.get("extra_anchors") or ()))
            if isinstance(anc, dict)
        ]
        sef_prot = frozenset(
            idx_t
            for idx_t, tg in enumerate(tags)
            if tg == "sefaria_overlay" and any(ts <= tok_spans[idx_t][0] < te for ts, te in tanach_spans)
        )
        new_nk = _apply_universal_phonological_and_aramaic_cleanup(
            reconstruct_segment_nikud(raw, tok_spans, choices),
            sefaria_protected_indices=sef_prot,
        )
        if new_nk != old_nk:
            seg["source_nikud"] = new_nk
            changed = True
    return changed


def cmd_overlay_only(*, max_workers: int | None = None) -> int:
    """Re-run Sefaria citation overlay + shingle overlay + collocations onto existing shards."""
    updated = 0
    shards = sorted(SHARDS_DIR.rglob("*.json"))
    ctx_overrides = load_contextual_overrides()
    provenance_out: JsonObject = {}
    workers = (
        resolve_worker_count(len(shards), cap=8, min_items=4, max_workers=max_workers) if SQLITE_PATH.is_file() else 1
    )
    if workers > 1:
        results = run_process_map(
            _overlay_only_shard_worker,
            [str(sp) for sp in shards],
            cap=8,
            min_items=4,
            max_workers=workers,
            initializer=_init_nikud_overlay_worker,
            initargs=(str(SQLITE_PATH), ctx_overrides),
        )
        for sp_str, changed, doc_out, shard_prov in results:
            if shard_prov:
                provenance_out.update(shard_prov)
            if changed and doc_out is not None:
                atomic_write_json(Path(sp_str), doc_out)
                updated += 1
    else:
        with open_sqlite(SQLITE_PATH, readonly=True) as conn:
            cur = conn.cursor()
            shingle_index = build_tanach_shingle_index(cur)
            for sp in shards:
                doc = json.loads(sp.read_text(encoding="utf-8"))
                if apply_post_merge_overlay_to_doc(
                    doc,
                    cur,
                    ctx_overrides=ctx_overrides,
                    shingle_index=shingle_index,
                    provenance_out=provenance_out,
                ):
                    atomic_write_json(sp, doc)
                    updated += 1
    if provenance_out:
        atomic_write_json(PROVENANCE_PATH, {"schema_version": "1.0.0", "entries": provenance_out}, indent=None)
    if DEFAULT_LEARNING_PATH.exists():
        from smlib.adaptive_learning import (
            clear_learning_store_cache,
            mine_authority_grounded_nikud_collocations,
            sync_contextual_overrides_to_learning,
        )

        all_docs_ov = [json.loads(sp.read_text(encoding="utf-8")) for sp in shards]
        epoch_ov = 0
        if SQLITE_PATH.is_file():
            with open_sqlite(SQLITE_PATH, readonly=True) as _c_ep:
                epoch_ov = get_sqlite_corpus_epoch(_c_ep)
        import hashlib as _hl_rnh

        rules_sha8 = (
            _hl_rnh.sha1(RABBINIC_RULES_PATH.read_bytes()).hexdigest()[:8] if RABBINIC_RULES_PATH.is_file() else "none"
        )
        run_tag_ov = f"overlay_nikud_learning_v3_ep{epoch_ov}_r{rules_sha8}_u{updated}"

        def _upd_nk_store(st_nk: AdaptiveLearningStore) -> dict[str, object]:
            if not st_nk.has_applied_run("nikud", "purge_v2_colloc_geresh_bgdkft"):
                st_nk.reset_nikud_collocations_and_normalize_surfaces()
                st_nk.mark_run_applied("nikud", "purge_v2_colloc_geresh_bgdkft")
            s_res = sync_contextual_overrides_to_learning(
                CONTEXTUAL_OVERRIDES_PATH, SHARDS_DIR, st_nk, run_id=f"{run_tag_ov}:ctx_sync"
            )
            m_res = mine_authority_grounded_nikud_collocations(
                all_docs_ov,
                st_nk,
                sqlite_path=SQLITE_PATH,
                rules_path=RABBINIC_RULES_PATH,
                run_id=f"{run_tag_ov}:colloc",
            )
            return {"ctx_sync": s_res, "mined": m_res}

        lrn_stats = AdaptiveLearningStore.locked_update(DEFAULT_LEARNING_PATH, _upd_nk_store)
        _LEARNED_NIKUD_CACHE.clear()
        clear_learning_store_cache()
        print(f"Nikud adaptive learning synced: {lrn_stats}")
    print(f"Overlay-only complete: {updated}/{len(shards)} shards updated.")
    return 0


def cmd_apply(run_dir: Path | None = None) -> int:
    scope_mids = _scoped_mids_from_run_dir(run_dir)
    with open_sqlite(SQLITE_PATH) as conn:
        shard_state, _stats = run_layers_1_to_3(conn, scope_mids=scope_mids)

    batch_dir = (run_dir / "nikud_batches") if run_dir is not None else BATCH_DIR
    authored_dir = (run_dir / "nikud_authored") if run_dir is not None else AUTHORED_DIR
    queue_by_id: dict[str, JsonObject] = {}
    for bp in sorted(batch_dir.glob("nhbatch_*.json")):
        for it in json.loads(bp.read_text(encoding="utf-8")):
            queue_by_id[it["item_id"]] = it

    authored_by_id: dict[str, JsonObject] = {}
    if authored_dir.exists():
        for ap in sorted(authored_dir.glob("nhauthored_*.json")):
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
        if mid not in shard_state:
            continue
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
    ap.add_argument("--run-dir", default="", help="Optional run directory to scope Layer 4 homograph batches/apply")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    rdir = Path(args.run_dir) if args.run_dir else None
    if args.fetch_dicta:
        return cmd_fetch_dicta(args.limit, refresh_morph=args.refresh_morph)
    if args.prepare_homograph_batches:
        return cmd_prepare_homograph_batches(run_dir=rdir)
    if args.apply:
        return cmd_apply(run_dir=rdir)
    if args.overlay_only:
        return cmd_overlay_only()
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
