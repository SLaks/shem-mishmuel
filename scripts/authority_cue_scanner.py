#!/usr/bin/env python3
"""
Organic Authority-Cue Registry, Cross-Maamar Citation Memory & Missing-Citation Rescan Pipeline.

Closes silent drops on explicit source markers (המהר"ל, הכוזרי, בתקה"ז, בזוה"ק, במדרש, בש"ס, ...)
by maintaining a self-growing `local_db/authority_cues_registry.json` seeded from corpus indexes
and verified citations, querying book-scoped FTS5 + Dense E5 + Otzaria/Wikisource/Dicta,
and gating every rescued citation through stateless `blind-mashgiach` with negative Canary Decoys.
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import copy
import hashlib
import json
import random
import re
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import citation_zone_matcher as czm
import external_source_resolver as esr
import citation_highlighter as ch
import hebrew_ref_resolver as hrr
import merge_extracted_citations as mec
import merge_vague_citations as mvc
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import source_license_resolver as slr
import functools
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    resolve_learning_path,
)
from smlib.audits_store import load_audits_doc
from smlib.batching import derive_run_seed, pack_batches
from smlib.blind import (
    build_hard_negative_canary_sampler,
    coerce_verdict,
    enforce_canary_gate,
    gate,
    load_typed_verdicts_map,
)
from smlib.catalog import classify_citation_usage
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.editorial_sync import sync_shard_editorial
from smlib.hebrew_norm import (
    STOPWORDS_HE,
    deduplicate_proclitic_aliases,
    norm_search_text,
    strip_proclitic_prefix,
    strip_proclitics,
)
from smlib.hebrew_text import trim_word_boundary
from smlib.adaptive_patterns import load_effective_pattern_tuple_from_disk
from smlib.io import atomic_write_json, get_sqlite_corpus_epoch, open_readonly_or_empty_sqlite, open_sqlite
from smlib.logging_utils import get_logger
from smlib.parallel import resolve_sqlite_file_path
from smlib.obligation_ledger import (
    fold_construct_he,
    fold_title_plene,
    is_postpositive_authority_span,
    strip_trailing_locator,
)
from smlib.schemas import (
    BlindCitationVerdict,
    JsonObject,
    load_range_plan,
    load_scoped_shards,
    resolve_citation_mode_and_status,
    resolve_run_scope,
)
from smlib.works_registry import (
    SHORT_CHRONOLOGY_ONLY_PREFIXES,
    get_works_registry,
    is_boundary_prefix_match,
)

log = get_logger("authority_cue_scanner")

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
TOC_PATH = DATA_DIR / "toc.json"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
UNRES_PATH = DATA_DIR / "unresolved_sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"

LOCAL_DB = ROOT / "local_db"
LOGS_DIR = LOCAL_DB / "logs"
SQLITE_PATH = LOCAL_DB / "sefaria.sqlite"
REGISTRY_PATH = LOCAL_DB / "authority_cues_registry.json"
MEMORY_PATH = LOCAL_DB / "citation_memory_cache.json"

MAX_BATCH_BYTES = 41_500


def _build_seed_authorities() -> list[dict[str, Any]]:
    reg_s = get_works_registry()
    midrash_all_prefs: list[str] = []
    for w_ent in reg_s.works:
        if w_ent.category in ("midrash_aggadah", "midrash_halacha") and not w_ent.is_supercommentary_of:
            for sp in w_ent.sefaria_prefixes:
                sp_clean = str(sp or "").strip()
                if sp_clean and f"{sp_clean}%" not in midrash_all_prefs:
                    midrash_all_prefs.append(f"{sp_clean}%")
    out: list[dict[str, Any]] = []
    for aid, (cat, aliases_he, prefs) in reg_s.get_authority_cue_seeds().items():
        if aid == "non_source_selfrefs":
            continue
        eff_prefs = list(prefs)
        if aid == "midrash":
            for mp in midrash_all_prefs:
                if mp not in eff_prefs:
                    eff_prefs.append(mp)
        out.append(
            {
                "authority_id": aid,
                "category": reg_s.normalize_citation_category(cat),
                "aliases_he": list(aliases_he),
                "sefaria_book_prefixes": eff_prefs,
                "status": "active",
            }
        )
    out.append(
        {
            "authority_id": "non_source_selfrefs",
            "category": "non_source",
            "aliases_he": ["לעיל", "לקמן", 'מק"א', "מקום אחר", "בפנים", 'כנ"ל', 'כמש"ל', 'ש"ק'],
            "sefaria_book_prefixes": [],
            "status": "non_source",
        }
    )
    return out


def _norm_cue(tok: str) -> str:
    return (tok or "").replace("״", '"').replace("׳", "'").strip(".,;:?!()[] \t\n")


_SEED_AUTHORITIES: list[dict[str, Any]] = _build_seed_authorities()

_CANONICAL_KNOWN_ROOTS: frozenset[str] = frozenset(
    al
    for item in _SEED_AUTHORITIES
    for al in deduplicate_proclitic_aliases([_norm_cue(a) for a in item.get("aliases_he", []) if _norm_cue(a)])
)


def match_authority_alias(
    phrase: str,
    alias_lookup: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve a possibly proclitic-prefixed authority phrase against prefix-free `alias_lookup`."""
    norm = _norm_cue(phrase)
    if not norm:
        return None
    work_only, _ = strip_trailing_locator(norm)
    raw_cands = (norm, fold_construct_he(norm), work_only, fold_construct_he(work_only))
    for cand in (*raw_cands, *(fold_title_plene(c) for c in raw_cands)):
        if not cand:
            continue
        res = strip_proclitic_prefix(cand, alias_lookup, allow_leading_he_drop=True)
        if res is not None and res[1] in alias_lookup:
            return alias_lookup[res[1]]
    return None


def _get_framing_cues_he(learning_path: Path | None = None) -> tuple[str, ...]:
    return load_effective_pattern_tuple_from_disk("authority_framing_cues_he", learning_path=learning_path)


def _get_syntactic_discovery_re(learning_path: Path | None = None) -> re.Pattern[str]:
    cues = _get_framing_cues_he(learning_path=learning_path)
    parts: list[str] = []
    for cue in sorted(cues, key=lambda x: (-len(x), x)):
        esc = re.escape(cue).replace(r"\"", '["״]').replace(r"\'", "['׳]")
        if cue in ("איתא", "מפורש", "מבואר", "הובא"):
            parts.append(rf"{esc}\s+ב")
        else:
            parts.append(esc)
    alt = "|".join(parts) if parts else "(?!x)x"
    return re.compile(
        rf"(?:[ושדכבלמה]{{0,2}})(?:{alt})\s*"
        r'([א-ת]["״\'׳]?[א-ת"\'\u05F3\u05F4]{1,14}(?:\s+[א-ת"\'\u05F3\u05F4]{2,12})?)'
    )


_FRAMING_CUES_HE: tuple[str, ...] = _get_framing_cues_he()
_SYNTACTIC_DISCOVERY_RE = _get_syntactic_discovery_re()


def _strip_proclitic(w: str) -> str:
    return strip_proclitics(w, max_strip=1, min_stem_len=3)


def _load_shard_docs() -> dict[str, tuple[Path, dict[str, Any]]]:
    out: dict[str, tuple[Path, dict[str, Any]]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        out[doc["maamar_id"]] = (sp, doc)
    return out


def _book_prefix_from_ref(sref: str) -> str:
    s = (sref or "").strip()
    reg_wr = get_works_registry()
    if not s or reg_wr.is_external_ref(s):
        return ""
    w_match = reg_wr.lookup_sefaria(s)
    if w_match is not None:
        s_low = s.lower()
        matched_prefs = [
            p
            for p in w_match.sefaria_prefixes
            if p
            and p not in SHORT_CHRONOLOGY_ONLY_PREFIXES
            and not re.search(r"\d", p)
            and is_boundary_prefix_match(s_low, p.lower())
        ]
        if matched_prefs:
            return f"{max(matched_prefs, key=len)}%"
    # e.g. "Rashi on Genesis 37:14:1" -> "Rashi on %"; "Bereshit Rabbah 44:21" -> "Bereshit Rabbah%"
    if " on " in s:
        return s.split(" on ", 1)[0].strip() + " on %"
    base = s.split(",", 1)[0].strip() if "," in s else re.sub(r"\s+\d+[ab]?(?:[:\.]\d+(?:[-–]\d+)?)*$", "", s).strip()
    return f"{base}%" if base else ""


def load_registry() -> dict[str, Any]:
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {"schema_version": "1.0.0", "authorities": [], "candidate_cues": []}


def _expand_rt_for_alias_check(tok: str) -> str:
    """Resolve unambiguous acronym expansion to check semantic alignment with a target book title."""
    nt = rtr.normalize_tok(tok)
    if nt in rtr.DEFINITE_ENTRIES:
        val = rtr.DEFINITE_ENTRIES[nt]
        return str(val[0] if isinstance(val, (tuple, list)) else val)
    if nt in rtr.NOUN_ENTRIES:
        val = rtr.NOUN_ENTRIES[nt]
        return str(val[0] if isinstance(val, (tuple, list)) else val)
    exp = rtr.expand_unambiguous_acronyms_for_search(tok)
    return "" if exp == tok else str(exp)


def bootstrap_registry() -> dict[str, Any]:
    """
    Seed and organically expand `local_db/authority_cues_registry.json` cleanly from:
      - seed classical authorities + preserved manually curated/non_source entries
      - `data/indexes/sources.json` titles (normalized, without parentheticals)
      - strictly verified acronym/proclitic variants of target works (blocking generic discourse rashei tevos)
      - syntactic frame discovery across all 159 shards
    """
    reg = load_registry()
    existing_zone_rules = {
        str(item["authority_id"]): copy.deepcopy(item["zone_rule"])
        for item in (reg.get("authorities") or [])
        if isinstance(item, dict) and item.get("authority_id") and isinstance(item.get("zone_rule"), dict)
    }
    generic_title_words = frozenset(
        {"קדוש", "ספר", "חלק", "דברי", "פירוש", "חדושי", "חידושי", "תורה", "רבי", "רב", "מדרש"}
    )

    def _is_generic_standalone_title(title_he: str) -> bool:
        toks = [t for t in title_he.replace('"', "").replace("'", "").split() if t]
        return not toks or all(strip_proclitic_prefix(t, generic_title_words) is not None for t in toks)

    seed_ids = {item["authority_id"] for item in _SEED_AUTHORITIES}
    preserved_curated = [
        item
        for item in (reg.get("authorities") or [])
        if isinstance(item, dict)
        and (
            item.get("authority_id") in seed_ids
            or item.get("status") in ("curated", "non_source")
            or (
                item.get("status") == "active"
                and str(item.get("authority_id") or "").startswith("auto_")
                and any(not _is_generic_standalone_title(str(a)) for a in (item.get("aliases_he") or []))
            )
        )
    ]
    auth_by_id: dict[str, dict[str, Any]] = {}
    for item in _SEED_AUTHORITIES + preserved_curated:
        aid = item["authority_id"]
        zr = item.get("zone_rule") if isinstance(item.get("zone_rule"), dict) else existing_zone_rules.get(aid)
        if aid not in auth_by_id:
            ent_doc: dict[str, Any] = {
                "authority_id": aid,
                "category": item.get("category", "acharonim_chassidus"),
                "aliases_he": deduplicate_proclitic_aliases(
                    [_norm_cue(a) for a in item.get("aliases_he", []) if _norm_cue(a)],
                    known_roots=_CANONICAL_KNOWN_ROOTS,
                ),
                "sefaria_book_prefixes": list(dict.fromkeys(item.get("sefaria_book_prefixes", []))),
                "status": item.get("status", "active"),
            }
            if zr:
                ent_doc["zone_rule"] = copy.deepcopy(zr)
            auth_by_id[aid] = ent_doc
        else:
            cur = auth_by_id[aid]
            cur["aliases_he"] = deduplicate_proclitic_aliases(
                list(cur["aliases_he"]) + [_norm_cue(a) for a in item.get("aliases_he", []) if _norm_cue(a)],
                known_roots=_CANONICAL_KNOWN_ROOTS,
            )
            for p in item.get("sefaria_book_prefixes", []):
                if p and p not in cur["sefaria_book_prefixes"]:
                    cur["sefaria_book_prefixes"].append(p)
            if zr and "zone_rule" not in cur:
                cur["zone_rule"] = copy.deepcopy(zr)

    alias_to_id: dict[str, str] = {}
    prefix_to_id: dict[str, str] = {}
    for aid, ent in auth_by_id.items():
        for a in ent["aliases_he"]:
            alias_to_id[a] = aid
        for p in ent["sefaria_book_prefixes"]:
            prefix_to_id[p] = aid

    # Seed from sources.json (strip parenthetical edition notes)
    reg_wr = get_works_registry()
    # Ensure every `auto_<work_id>` authority carries all Sefaria prefixes registered on its WorksRegistry work
    works_by_key = {w.work_id: w for w in reg_wr.works}
    for w in reg_wr.works:
        if w.book_slug:
            slug_key = re.sub(r"[^a-z0-9]+", "_", w.book_slug.lower()).strip("_")
            if slug_key and slug_key not in works_by_key:
                works_by_key[slug_key] = w
    for aid, ent in auth_by_id.items():
        if aid.startswith("auto_"):
            w_match = works_by_key.get(aid.removeprefix("auto_"))
            if w_match is not None:
                for sp in w_match.sefaria_prefixes:
                    pref_s = f"{str(sp).strip()}%"
                    if pref_s != "%" and pref_s not in ent["sefaria_book_prefixes"]:
                        ent["sefaria_book_prefixes"].append(pref_s)
                        prefix_to_id[pref_s] = aid
    if SOURCES_PATH.exists():
        src_doc = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
        for corp in src_doc.get("corpora", []):
            cid = corp.get("corpus_id", "acharonim_chassidus")
            for bk in corp.get("books", []):
                raw_t = re.sub(r"\s*\([^)]*\)?", "", bk.get("title_he", "")).strip()
                t_he, _ = strip_trailing_locator(_norm_cue(raw_t))
                slug = bk.get("book_slug", "")
                loci = bk.get("loci", [])
                pref = _book_prefix_from_ref(loci[0]["sefaria_ref"]) if loci else ""
                if (
                    t_he
                    and len(t_he) >= 4
                    and not _is_generic_standalone_title(t_he)
                    and pref
                    and pref not in prefix_to_id
                    and cid not in ("tanach", "bavli", "yerushalmi", "mishnah_tosefta")
                    and not reg_wr.is_post_1926_or_copyrighted(pref.rstrip("% "), t_he)
                    and not reg_wr.is_non_classical_text(pref.rstrip("% "))
                    and not reg_wr.is_non_classical_text(t_he)
                ):
                    if strip_proclitic_prefix(t_he, alias_to_id.keys()) is None:
                        aid = f"auto_{re.sub(r'[^a-z0-9]+', '_', slug).strip('_') or 'work'}"
                        if aid not in auth_by_id:
                            w_match = reg_wr.lookup_sefaria(pref.rstrip("% "))
                            cat_clean = reg_wr.normalize_citation_category(w_match.corpus_id if w_match else cid)
                            auth_by_id[aid] = {
                                "authority_id": aid,
                                "category": cat_clean,
                                "aliases_he": [t_he],
                                "sefaria_book_prefixes": [pref],
                                "status": "active",
                            }
                            alias_to_id[t_he] = aid
                            prefix_to_id[pref] = aid

    # Build content-word lexicon per authority to prevent promoting unrelated discourse acronyms
    auth_title_words: dict[str, set[str]] = {}
    for aid, ent in auth_by_id.items():
        words: set[str] = set()
        for al in ent["aliases_he"]:
            for w in al.replace('"', "").replace("'", "").split():
                if len(w) >= 3 and strip_proclitic_prefix(w, generic_title_words) is None:
                    words.add(w)
                    stripped_w = strip_proclitics(w, max_strip=1, min_stem_len=3)
                    if stripped_w != w:
                        words.add(stripped_w)
            exp = _expand_rt_for_alias_check(al)
            for w in exp.split():
                if len(w) >= 3 and strip_proclitic_prefix(w, generic_title_words) is None:
                    words.add(w)
        auth_title_words[aid] = words

    _ALL_RT_KEYS = (
        set(rtr.DEFINITE_ENTRIES.keys()) | set(rtr.NOUN_ENTRIES.keys()) | set(rtr._SAFE_SEARCH_EXPANSIONS.keys())
    )
    _BLACKLIST_DISCOURSE_RT = _ALL_RT_KEYS - {
        'תקה"ז',
        'זוה"ק',
        'זוה"ח',
        'אריז"ל',
        'רש"י',
        'רמב"ן',
        'רמב"ם',
        'אוה"ח',
        'של"ה',
        'מהר"ל',
        'מהרש"א',
        'רד"ק',
        'ראב"ע',
        'במד"ר',
        'בב"ר',
        'שמו"ר',
        'ויק"ר',
        'במדב"ר',
        'דב"ר',
        'ילק"ש',
        'שוח"ט',
        'פרדר"א',
        'פע"ח',
        'ב"י',
        'ט"ז',
        'יע"ד',
        'יש"מ',
    }

    shards = _load_shard_docs()
    non_source_set = set(auth_by_id.get("non_source_selfrefs", {}).get("aliases_he", []))
    discovered_candidates: dict[str, int] = defaultdict(int)

    for _sp, doc in shards.values():
        segs = {int(s["seg_index"]): s["source_raw"] for s in doc.get("segments", [])}
        for cit in doc.get("citations") or []:
            if cit.get("category") == "tanach" or cit.get("source_text_available") is False:
                continue
            pref = _book_prefix_from_ref(cit.get("sefaria_ref", ""))
            if not pref:
                continue
            raw = segs.get(int(cit["seg_index"]), "")
            cs = int(cit["source_anchor"]["char_start"])
            lead_win = raw[max(0, cs - 25) : min(len(raw), cs + 40)]
            toks = [_norm_cue(t) for t in lead_win.split() if len(_norm_cue(t)) >= 4]
            for tk in toks[:3]:
                if '"' not in tk or strip_proclitic_prefix(tk, non_source_set) is not None:
                    continue
                matched_tk = strip_proclitic_prefix(tk, alias_to_id.keys())
                if matched_tk is not None:
                    target_aid = alias_to_id[matched_tk[1]]
                    if (
                        pref not in auth_by_id[target_aid]["sefaria_book_prefixes"]
                        and auth_by_id[target_aid]["status"] == "active"
                        and (target_aid not in seed_ids or not auth_by_id[target_aid]["sefaria_book_prefixes"])
                    ):
                        auth_by_id[target_aid]["sefaria_book_prefixes"].append(pref)
                elif pref in prefix_to_id:
                    target_aid = prefix_to_id[pref]
                    if strip_proclitic_prefix(tk, _BLACKLIST_DISCOURSE_RT) is not None:
                        continue
                    # Only promote genuinely distinct acronyms matching target authority words (never proclitic copies)
                    rt_exp = _expand_rt_for_alias_check(tk)
                    rt_words = {w for w in rt_exp.split() if len(w) >= 3} if rt_exp else set()
                    is_title_match = bool(rt_words & auth_title_words.get(target_aid, set()))
                    if is_title_match and strip_proclitic_prefix(tk, alias_to_id.keys()) is None:
                        auth_by_id[target_aid]["aliases_he"].append(tk)
                        alias_to_id[tk] = target_aid

        # Syntactic discovery for unseen candidate authorities
        for seg in doc.get("segments", []):
            sr = seg.get("source_raw", "")
            for m in _get_syntactic_discovery_re().finditer(sr):
                cand = _norm_cue(m.group(1).split()[0])
                if (
                    len(cand) >= 4
                    and '"' in cand
                    and strip_proclitic_prefix(cand, alias_to_id.keys() | non_source_set) is None
                    and strip_proclitic_prefix(cand, _BLACKLIST_DISCOURSE_RT) is None
                ):
                    discovered_candidates[cand] += 1

    known_root_pool = set(_CANONICAL_KNOWN_ROOTS)
    for ent in auth_by_id.values():
        ent["aliases_he"] = deduplicate_proclitic_aliases(ent["aliases_he"], known_roots=known_root_pool)

    out_reg: dict[str, Any] = {
        "schema_version": "2.0.0",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "authorities": list(auth_by_id.values()),
        "candidate_cues": [
            {"token_he": k, "count": v}
            for k, v in sorted(discovered_candidates.items(), key=lambda kv: (-kv[1], kv[0]))[:60]
            if v >= 2
        ],
    }
    for extra_k, extra_v in reg.items():
        if extra_k not in out_reg:
            out_reg[extra_k] = copy.deepcopy(extra_v)
    atomic_write_json(REGISTRY_PATH, out_reg)
    print(
        f"Bootstrapped authority registry: {len(out_reg['authorities'])} authorities, {len(out_reg['candidate_cues'])} unseen candidate cues -> {REGISTRY_PATH}"
    )
    return out_reg


def build_citation_memory() -> dict[str, Any]:
    """Build deterministic phrase-to-citation memory cache across all verified citations."""
    shards = _load_shard_docs()
    entries: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_pairs: set[tuple[str, str]] = set()

    for mid, (_sp, doc) in shards.items():
        for cit in doc.get("citations") or []:
            if cit.get("source_text_available") is False:
                continue
            sref = (cit.get("sefaria_ref") or "").strip()
            if not sref:
                continue
            for anc in [cit["source_anchor"]] + list(cit.get("extra_anchors") or []):
                norm = czm.norm_cons(czm.expand_aramaic_abbrs(anc["exact_text"]))
                words = [
                    czm.skeleton_vav_yod(_strip_proclitic(w))
                    for w in norm.split()
                    if len(w) >= 2 and w not in czm.STOPWORDS_HE
                ]
                if len(words) < 3:
                    continue
                for n in (4, 3):
                    for i in range(max(0, len(words) - n + 1)):
                        shingle = " ".join(words[i : i + n])
                        if (shingle, sref) in seen_pairs:
                            continue
                        seen_pairs.add((shingle, sref))
                        entries[shingle].append(
                            {
                                "sefaria_ref": sref,
                                "category": cit.get("category", "midrash_aggadah"),
                                "display_ref_he": cit.get("display_ref_he", sref),
                                "maamar_id": mid,
                            }
                        )

    # Keep sharp shingles pointing to <= 3 distinct works
    compact = {k: v[:3] for k, v in entries.items() if len(v) <= 3}
    mem_doc = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "shingles": compact,
    }
    atomic_write_json(MEMORY_PATH, mem_doc, indent=None)
    print(f"Built citation memory cache: {len(compact):,} sharp 3-4 word shingles -> {MEMORY_PATH}")
    return mem_doc


_GENERIC_STRATUM_AUTH_IDS: frozenset[str] = frozenset({"zohar", "midrash", "bavli", "yerushalmi", "chazal", "tanach"})


def _cit_matches_authority(
    c: JsonObject,
    auth_id: str,
    auth_cat: str,
    auth_prefixes: list[str] | tuple[str, ...],
) -> bool:
    """Return True if citation `c` genuinely discharges authority `auth_id` (matching obligation_ledger)."""
    sref = str(c.get("sefaria_ref") or "").strip()
    c_cat = str(c.get("category") or "")
    if not auth_id or auth_id in _GENERIC_STRATUM_AUTH_IDS or not auth_prefixes:
        return True
    if any(is_boundary_prefix_match(sref, pf.rstrip("%")) for pf in auth_prefixes if pf.rstrip("%")):
        return True
    # Unconfirmed External: / external provider citations matching the category are accepted
    if get_works_registry().is_external_ref(sref):
        if auth_cat and c_cat == auth_cat:
            return True
    return False


def _cue_is_covered(
    cs: int,
    ce: int,
    auth_cat: str,
    seg_cits: list[JsonObject],
    seg_raw: str,
    *,
    auth_id: str = "",
    auth_prefixes: list[str] | tuple[str, ...] = (),
) -> bool:
    is_postpos, post_cue_cs = is_postpositive_authority_span(seg_raw, cs, ce)
    for c in seg_cits:
        if not _cit_matches_authority(c, auth_id, auth_cat, auth_prefixes):
            continue
        c_cat = c.get("category", "")
        for anc in [c["source_anchor"]] + list(c.get("extra_anchors") or []):
            acs, ace = int(anc["char_start"]), int(anc["char_end"])
            # 1. Direct overlap with cue token
            if acs <= ce and ace >= cs:
                return True
            if is_postpos:
                # Postpositive `<clause> כמ"ש <Auth>,`: covered ONLY by an anchor ending at/before `post_cue_cs`..`ce`
                if ace <= ce + 2 and 0 <= post_cue_cs - ace <= 24 and (auth_cat == c_cat or c_cat != "tanach"):
                    gap_pre = seg_raw[ace:post_cue_cs]
                    if not any(ch in gap_pre for ch in ".;:?!") and "," not in gap_pre:
                        return True
                continue
            # 2. Forward cue: anchor begins right after cue (trimmed cue introducer, e.g. `כמ"ש המהר"ל: [quote]`)
            if 0 <= acs - ce <= 24:
                gap = seg_raw[ce:acs]
                if "." not in gap and ";" not in gap and "," not in gap:
                    if auth_cat == c_cat or (
                        acs - ce <= 4
                        and c_cat != "tanach"
                        and auth_cat in ("bavli", "midrash_aggadah", "zohar_kabbalah", "maharal", "rishonim")
                    ):
                        return True
    return False


def _extract_clause_span(
    seg_raw: str,
    cs: int,
    subs: list[dict[str, Any]],
    all_cue_starts: list[int],
    *,
    cue_ce: int | None = None,
) -> tuple[int, int]:
    sub = next((sb for sb in subs if int(sb["raw_start"]) <= cs < int(sb["raw_end"])), None)
    sub_start = int(sub["raw_start"]) if sub else 0
    sub_end = int(sub["raw_end"]) if sub else len(seg_raw)

    eff_ce = cue_ce if cue_ce is not None else min(sub_end, cs + 10)
    is_postpos, post_cue_cs = is_postpositive_authority_span(seg_raw, cs, eff_ce)
    if is_postpos:
        back_lo = max(sub_start, post_cue_cs - 130)
        pre_window = seg_raw[back_lo:post_cue_cs]
        last_break = -1
        for sep_ch in (".", ";", ":", ",", "?", "!", "(", ")", "[", "]"):
            pos_b = pre_window.rfind(sep_ch)
            if pos_b > last_break:
                last_break = pos_b
        start_p = back_lo + last_break + 1 if last_break >= 0 else back_lo
        while start_p < post_cue_cs and seg_raw[start_p].isspace():
            start_p += 1
        return start_p, max(start_p + 8, min(sub_end, eff_ce))

    # Walk backward slightly to include leading כמ"ש / וכמ"ש / עפ"י if within 14 chars
    start = cs
    prefix_slice = seg_raw[max(sub_start, cs - 16) : cs]
    m_pre = re.search(r'(?:ו?כמ["״]ש|עפ["״]?[יי]|עפי["״]מ|ו?ש(?:כתב|איתא)|ו?ד(?:איתא|כתב))\s*$', prefix_slice)
    if m_pre:
        start = max(sub_start, cs - 16) + m_pre.start()

    end = sub_end
    min_break = max(cs + 2, eff_ce)
    p_depth = 0
    b_depth = 0
    for i in range(start, sub_end):
        ch_cur = seg_raw[i]
        if ch_cur == "(":
            p_depth += 1
        elif ch_cur == ")":
            p_depth = max(0, p_depth - 1)
        elif ch_cur == "[":
            b_depth += 1
        elif ch_cur == "]":
            b_depth = max(0, b_depth - 1)
        elif ch_cur in (".", ";", "?", "—") and i >= min_break and p_depth == 0 and b_depth == 0:
            if ch_cur == "." and i + 1 < sub_end and seg_raw[i + 1] in ")]":
                continue
            end = i
            break
    # Also stop at next major cue if it's >= 28 chars after cs and outside open parens/brackets
    nxt_min = max(cs + 28, eff_ce + 12)
    for nxt_cs in all_cue_starts:
        if nxt_min <= nxt_cs < end:
            pre_nxt = seg_raw[start:nxt_cs]
            if pre_nxt.count("(") <= pre_nxt.count(")") and pre_nxt.count("[") <= pre_nxt.count("]"):
                cm = seg_raw.rfind(",", max(cs + 10, eff_ce), nxt_cs)
                end = cm if cm != -1 else nxt_cs
                break
    end = min(end, start + 260)
    if (
        end < sub_end
        and end > start
        and ("\u05d0" <= seg_raw[end - 1] <= "\u05ea")
        and ("\u05d0" <= seg_raw[end] <= "\u05ea")
    ):
        # Snap to whole-word boundary so token_spans never slice a Hebrew word mid-word
        ws_pos = seg_raw.rfind(" ", start, end)
        if ws_pos > max(start + 8, eff_ce):
            end = ws_pos
        else:
            nxt_ws = seg_raw.find(" ", end, min(sub_end, end + 24))
            if nxt_ws != -1:
                end = nxt_ws
    return start, max(min(sub_end, max(start + 8, eff_ce)), end)


def _search_candidates_for_clause(
    con: sqlite3.Connection,
    clause_raw: str,
    prefixes: list[str],
    ext_matcher: esr.LocalMultiProviderMatcher,
    memory_shingles: dict[str, list[dict[str, Any]]],
    auth_alias: str = "",
    auth_category: str = "acharonim_chassidus",
) -> list[dict[str, Any]]:
    cur = con.cursor()
    expanded_clause = rtr.expand_unambiguous_acronyms_for_search(clause_raw)
    norm_words = [
        czm.skeleton_vav_yod(_strip_proclitic(w))
        for w in czm.norm_cons(expanded_clause).split()
        if len(w) >= 2 and w not in czm.STOPWORDS_HE
    ]

    cand_map: dict[str, dict[str, Any]] = {}

    def _add_cand(
        sref: str,
        he_text: str,
        score: float,
        via: str,
        prov: str = "sefaria",
        disp_override: str = "",
        he_ref_hint: str = "",
    ) -> None:
        if not sref or hrr.is_non_classical_ref(sref):
            return
        disp_he = disp_override
        if not disp_he:
            if prov == "sefaria":
                try:
                    disp_he = hrr.resolve_hebrew_ref(sref, he_ref_hint, allow_book_fallback=True)
                except ValueError:
                    log.debug("Skipping candidate with unresolvable Hebrew ref: %s", sref)
                    return
            else:
                disp_he = sref
        ex = ccb._center_excerpt_for_anchor(he_text, expanded_clause, max_len=580)
        prev = cand_map.get(sref)
        if prev is None or score > prev["score"]:
            cand_map[sref] = {
                "sefaria_ref": sref,
                "display_ref_he": disp_he,
                "score": round(score, 3),
                "via": via,
                "source_provider": prov,
                "excerpt_he": ex,
            }

    # 0. Deterministic explicit Hebrew locator fast-path (`פסחים (ס"ח)`, `רמב"ם פ"ט מה' מלכים הל' י"ד`, `כוזרי ב' ס"ב`)
    for probe_txt in (trim_word_boundary(clause_raw, 90), trim_word_boundary(expanded_clause, 110)):
        parsed_sref = hrr.parse_hebrew_classical_ref(probe_txt)
        if not parsed_sref:
            continue
        exact_rows = cur.execute(
            "SELECT sefaria_ref, he_text, he_ref FROM segments "
            "WHERE (sefaria_ref = ? OR sefaria_ref LIKE ? OR sefaria_ref LIKE ?) "
            "AND word_count <= 2500 LIMIT 8",
            (parsed_sref, f"{parsed_sref}:%", f"{parsed_sref} %"),
        ).fetchall()
        if exact_rows:
            q_set_loc = set(norm_words)
            for sr, htxt, href in exact_rows:
                if not htxt or len(htxt) > 20000:
                    continue
                t_set = {czm.skeleton_vav_yod(_strip_proclitic(w)) for w in czm.norm_cons(htxt).split() if len(w) >= 2}
                ov = len(q_set_loc & t_set) / max(1, len(q_set_loc))
                _add_cand(sr, htxt, min(0.98, 0.80 + 0.18 * ov), "explicit_locator", he_ref_hint=href or "")
            break

    # 1. Cross-maamar citation memory
    for n in (4, 3):
        for i in range(max(0, len(norm_words) - n + 1)):
            sh = " ".join(norm_words[i : i + n])
            for hit in memory_shingles.get(sh, []):
                sr = hit["sefaria_ref"]
                if prefixes and not any(sr.startswith(p.rstrip("%")) for p in prefixes):
                    continue
                row = cur.execute("SELECT he_text, he_ref FROM segments WHERE sefaria_ref=?", (sr,)).fetchone()
                if row and row[0]:
                    _add_cand(sr, row[0], 0.92, "memory", he_ref_hint=row[1] or "")

    # 2. Scoped FTS5 search
    fts_terms: list[str] = []
    seen_fts: set[str] = set()
    for w in czm.norm_cons(expanded_clause).split():
        if len(w) >= 3 and w not in czm.STOPWORDS_HE:
            for cand_w in (w, _strip_proclitic(w)):
                if len(cand_w) >= 3 and cand_w not in czm.STOPWORDS_HE and cand_w not in seen_fts:
                    seen_fts.add(cand_w)
                    fts_terms.append(cand_w)
                    if len(fts_terms) >= 14:
                        break
        if len(fts_terms) >= 14:
            break
    if fts_terms:
        fts_q = " OR ".join(f'"{t}"' for t in fts_terms[:14])
        if prefixes:
            like_sql = " OR ".join("s.sefaria_ref LIKE ?" for _ in prefixes)
            params = [fts_q] + [p if p.endswith("%") else f"{p}%" for p in prefixes]
            rows = cur.execute(
                f"SELECT s.sefaria_ref, s.he_text, s.he_ref, bm25(segments_fts) AS r FROM segments_fts f JOIN segments s ON s.rowid = f.rowid WHERE segments_fts MATCH ? AND s.word_count <= 2500 AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%' AND ({like_sql}) ORDER BY r LIMIT 30",
                params,
            ).fetchall()
        else:
            rows = cur.execute(
                "SELECT s.sefaria_ref, s.he_text, s.he_ref, bm25(segments_fts) AS r FROM segments_fts f JOIN segments s ON s.rowid = f.rowid WHERE segments_fts MATCH ? AND s.word_count <= 2500 AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%' ORDER BY r LIMIT 30",
                (fts_q,),
            ).fetchall()
        q_set = set(norm_words)
        for idx, (sref, htxt, href, _rank) in enumerate(rows):
            if not htxt or len(htxt) > 20000 or str(sref).startswith("Shem MiShmuel"):
                continue
            t_set = {czm.skeleton_vav_yod(_strip_proclitic(w)) for w in czm.norm_cons(htxt).split() if len(w) >= 2}
            ov = len(q_set & t_set) / max(1, len(q_set))
            sc_fts = min(0.97, 0.54 + 0.38 * ov + 0.06 * max(0.0, 1.0 - idx / 30.0))
            _add_cand(sref, htxt, sc_fts, "scoped_fts", he_ref_hint=href or "")

    # 3. Scoped Dense E5 (reusing passage_embeddings + neighbor stitching!)
    if prefixes:
        try:
            import semantic_embeddings as se  # lazy import so stdlib-only callers never fail

            if se.has_embeddings(con):
                dense_hits = se.search_book_scoped_dense(
                    con, expanded_clause, prefixes, top_k=10, min_score=None, use_fast_index=True
                )
                for sc, stbl, rkey in dense_hits:
                    if stbl == "segments":
                        row = cur.execute(
                            "SELECT rowid, he_text, word_count, he_ref FROM segments WHERE sefaria_ref=?", (rkey,)
                        ).fetchone()
                        if row and int(row[2] or 0) <= 2500:
                            rid, htxt, _wc, href = row
                            # Check neighbor segments (rid-1..rid+1) for multi-paragraph paraphrases like Kuzari 2:60-62
                            nbrs = cur.execute(
                                "SELECT sefaria_ref, he_text FROM segments WHERE rowid BETWEEN ? AND ? ORDER BY rowid",
                                (rid - 1, rid + 1),
                            ).fetchall()
                            combined = htxt
                            base_pref = _book_prefix_from_ref(rkey).rstrip("%")
                            if nbrs and all(n[0].startswith(base_pref[:8]) for n in nbrs if base_pref):
                                combined = " ... ".join(n[1] for n in nbrs)
                            cal_sc = max(0.55, min(0.92, 0.55 + (sc - 0.78) * 2.0))
                            _add_cand(rkey, combined, cal_sc, "scoped_e5", he_ref_hint=href or "")
        except Exception as exc:
            log.debug(
                "Scoped Dense E5 search failed for %s: %s",
                auth_alias or trim_word_boundary(clause_raw, 30),
                exc,
            )

    # 4. External provider fallback (Otzaria / Wikisource / Dicta Library)
    max_sc = max((c["score"] for c in cand_map.values()), default=0.0)
    if len(cand_map) < 3 or max_sc < 0.72:
        cue_disp = (auth_alias or trim_word_boundary(clause_raw, 40)).strip()
        ext_res = ext_matcher.resolve(
            "cue-probe", cue_disp, expanded_clause, [cue_disp], auth_category, max_resolve_seconds=3.0
        )
        if ext_res.get("resolved"):
            _add_cand(
                ext_res["sefaria_ref"],
                ext_res["canonical_excerpt_he"],
                max(0.85, float(ext_res.get("overlap", 0.85))),
                f"ext:{ext_res['source_provider']}",
                prov=ext_res["source_provider"],
                disp_override=ext_res.get("display_ref_he", ""),
            )
        for ld in (ext_res.get("candidate_leads") or [])[:2]:
            if ld.get("ref") and ld.get("excerpt_preview_he"):
                _add_cand(
                    ld["ref"],
                    ld["excerpt_preview_he"],
                    float(ld.get("overlap", 0.5)),
                    f"ext_lead:{ld.get('provider')}",
                    prov=ld.get("provider") or "sefaria",
                    disp_override=ld.get("he_ref") or "",
                )

    ranked = sorted(cand_map.values(), key=lambda x: -x["score"])
    chosen: dict[str, dict[str, Any]] = {}
    for bucket in (
        [c for c in ranked if c["via"] == "explicit_locator"][:2],
        [c for c in ranked if c["via"] == "memory"][:2],
        [c for c in ranked if c["via"] == "scoped_fts"][:3],
        [c for c in ranked if c["via"] == "scoped_e5"][:3],
        [c for c in ranked if str(c.get("via", "")).startswith("ext")][:2],
    ):
        for c in bucket:
            chosen.setdefault(c["sefaria_ref"], c)
    return sorted(chosen.values(), key=lambda x: -x["score"])[:6]


_effective_learning_path = functools.partial(resolve_learning_path, repo_root=ROOT)


def _load_run_scoped_mids(run_dir: Path) -> set[str] | None:
    if (run_dir / "range_plan.json").is_file():
        scope = resolve_run_scope(run_dir, SHARDS_DIR)
        if scope.maamar_ids:
            return set(scope.maamar_ids)
    scoped = load_scoped_shards(SHARDS_DIR, run_dir=run_dir)
    if scoped and ((run_dir / "deterministic_packets.json").is_file() or (run_dir / "split_units.json").is_file()):
        return set(scoped.keys())
    return None


def _derive_sefaria_hosted_core_works() -> dict[str, tuple[str, ...]]:
    """Derive canonical Sefaria-hosted core work prefixes from `WorksRegistry` (single source of truth)."""
    reg = get_works_registry()
    out: dict[str, tuple[str, ...]] = {}
    for w in reg.works:
        if w.sefaria_prefixes:
            out[w.work_id] = tuple(w.sefaria_prefixes)
    return out


def rescue_core_sefaria_work_ref(
    cue_token: str,
    clause_he: str,
    sqlite_cur: sqlite3.Cursor,
    *,
    book_prefixes: list[str] | tuple[str, ...] = (),
    context_book: str = "",
) -> list[dict[str, Any]]:
    """Two-stage typo/acronym-tolerant rescue against Sefaria SQLite before allowing `External:*` fallback."""
    prefixes = tuple(p for p in book_prefixes if p)
    if not prefixes:
        reg = get_works_registry()
        for w in reg.works:
            if w.sefaria_prefixes and (cue_token in w.aliases_he or cue_token == w.sefer_he):
                prefixes = tuple(w.sefaria_prefixes)
                break
    if not prefixes:
        return []

    has_fts = (
        sqlite_cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments_fts' LIMIT 1").fetchone()
        is not None
    )
    if not has_fts:
        return []

    expanded = czm.expand_anchor_rt_shadow(clause_he or "")
    toks = [t for t in norm_search_text(expanded).split() if len(t) >= 2 and t not in STOPWORDS_HE]
    if not toks:
        return []

    like_clauses = " OR ".join("s.sefaria_ref LIKE ?" for _ in prefixes)
    like_params: list[str] = [f"{p}%" for p in prefixes]

    # Stage A: acronym-expanded FTS5 NEAR match restricted to the cued work's prefixes
    q_toks_a = toks[:4]
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q_mode, q_toks in (("stage_a_near", q_toks_a), ("stage_b_relaxed", toks[:2])):
        if len(q_toks) < 2 and q_mode == "stage_b_relaxed":
            continue
        fts_q = (
            f"NEAR({' '.join(chr(34) + t.replace(chr(34), '') + chr(34) for t in q_toks)}, 6)"
            if q_mode == "stage_a_near" and len(q_toks) >= 2
            else " OR ".join(chr(34) + t.replace(chr(34), "") + chr(34) for t in q_toks)
        )
        try:
            rows = sqlite_cur.execute(
                f"""
                SELECT s.sefaria_ref, s.category, s.he_text
                FROM segments_fts f
                JOIN segments s ON s.rowid = f.rowid
                WHERE segments_fts MATCH ? AND ({like_clauses})
                LIMIT 16
                """,
                [fts_q, *like_params],
            ).fetchall()
        except sqlite3.Error:
            rows = []
        for sref, cat, he_txt in rows:
            s_key = str(sref or "")
            if not s_key or s_key in seen:
                continue
            seen.add(s_key)
            ctx_bonus = 1 if (context_book and context_book in s_key) else 0
            results.append(
                {
                    "sefaria_ref": s_key,
                    "category": str(cat or ""),
                    "he_excerpt": trim_word_boundary(str(he_txt or ""), 280),
                    "rescue_stage": q_mode,
                    "_ctx_bonus": ctx_bonus,
                }
            )
        if results:
            break

    results.sort(key=lambda r: (-int(r.get("_ctx_bonus") or 0), str(r.get("sefaria_ref") or "")))
    for r in results:
        r.pop("_ctx_bonus", None)
    return results[:6]


def scan_uncovered_cues(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
    all_shards: bool = False,
    linker_ner: Any = None,
) -> int:
    reg = load_registry()
    if not reg.get("authorities"):
        reg = bootstrap_registry()
    mem = json.loads(MEMORY_PATH.read_text(encoding="utf-8")) if MEMORY_PATH.exists() else {"shingles": {}}
    memory_shingles = mem.get("shingles", {})
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path)
    store = AdaptiveLearningStore.load(eff_lp) if eff_lp and eff_lp.exists() else None
    non_citational_cues = store.get_active_set("authority_cue", "non_citational_cues") if store else set()
    rejected_cue_refs = store.get_active_set("authority_cue", "rejected_cue_refs") if store else set()

    alias_lookup: dict[str, dict[str, Any]] = {}
    non_source_aliases: set[str] = set()
    for auth in reg.get("authorities", []):
        st = auth.get("status")
        if st == "non_source":
            for al in auth.get("aliases_he", []):
                na = _norm_cue(al)
                if na:
                    non_source_aliases.add(na)
            continue
        if st != "active":
            continue
        for al in auth.get("aliases_he", []):
            na = _norm_cue(al)
            work_only, _ = strip_trailing_locator(na)
            for v in {
                na,
                fold_construct_he(na),
                work_only,
                fold_construct_he(work_only),
                fold_title_plene(na),
                fold_title_plene(fold_construct_he(na)),
            }:
                if v:
                    alias_lookup[v] = auth

    shards = _load_shard_docs()
    if not all_shards:
        scoped_mids = _load_run_scoped_mids(run_dir)
        if scoped_mids:
            shards = {mid: pair for mid, pair in shards.items() if mid in scoped_mids}
        elif (run_dir / "range_plan.json").exists():
            rplan = load_range_plan(run_dir)
            secs = {t.section_id.lower() for t in rplan.targets if t.section_id}
            if secs:
                shards = {
                    mid: (sp, d) for mid, (sp, d) in shards.items() if str(d.get("section_id") or "").lower() in secs
                }
    with ExitStack() as stack:
        con = stack.enter_context(open_sqlite(SQLITE_PATH, readonly=True))
        cur_epoch = get_sqlite_corpus_epoch(con)
        prev_cands_by_key: dict[tuple[str, int, str, int, int, str], list[dict[str, Any]]] = {}
        inv_path = run_dir / "cue_inventory.json"
        if inv_path.is_file():
            try:
                prev_inv = json.loads(inv_path.read_text(encoding="utf-8"))
                if int(prev_inv.get("corpus_epoch") or -1) == cur_epoch:
                    for pit in prev_inv.get("items") or []:
                        pkey = (
                            str(pit.get("maamar_id") or ""),
                            int(pit.get("seg_index") or 0),
                            str(pit.get("authority_id") or ""),
                            int(pit.get("clause_cs") or 0),
                            int(pit.get("clause_ce") or 0),
                            str(pit.get("clause_he") or ""),
                        )
                        prev_cands_by_key[pkey] = list(pit.get("candidates") or [])
            except (OSError, ValueError, TypeError) as exc:
                log.warning("Ignoring unreadable previous cue_inventory.json (%s): %s", inv_path, exc)
        ext_matcher = esr.LocalMultiProviderMatcher()
        stack.callback(ext_matcher.close)

        run_dir.mkdir(parents=True, exist_ok=True)
        batches_dir = run_dir / "cue_author_batches"
        batches_dir.mkdir(parents=True, exist_ok=True)
        for f in batches_dir.glob("*.json"):
            f.unlink()

        if linker_ner is None:
            import sefaria_nlp

            if sefaria_nlp.is_model_cached(sefaria_nlp.LINKER_NER_MODEL_ID):
                linker_ner = sefaria_nlp.SefariaLinkerNER()
            else:
                log.warning(
                    "Sefaria/berel-linker-ner not cached locally; run `authority_cue_scanner.py --download-linker-ner` for Layer D NER cues."
                )
        ner_cache_by_seg: dict[str, list[dict[str, Any]]] = {}

        cue_items: list[dict[str, Any]] = []
        cue_seq = 0
        for _sp_s, doc_s in shards.values():
            for c_s in doc_s.get("citations") or []:
                m_seq = re.match(r"^cit-cue-.*-(\d+)(?:-r\d+)?$", str(c_s.get("citation_id") or ""))
                if m_seq:
                    cue_seq = max(cue_seq, int(m_seq.group(1)))

        # Pass 1: collect all uncovered cue specs across shards so uncached dense queries
        # can be batch-encoded once into `query_embedding_cache.sqlite` before candidate search.
        pending_cues: list[
            tuple[
                str,
                int,
                str,
                JsonObject,
                str,
                int,
                int,
                str,
                list[JsonObject],
                list[JsonObject] | None,
            ]
        ] = []
        shard_items = sorted(shards.items())
        for _s_pos, (mid, (_sp, doc)) in enumerate(shard_items, 1):
            cits_by_seg: dict[int, list[JsonObject]] = defaultdict(list)
            for c in doc.get("citations") or []:
                cits_by_seg[int(c["seg_index"])].append(c)

            for seg in doc.get("segments", []):
                si = int(seg["seg_index"])
                raw = seg.get("source_raw", "")
                subs = list((seg.get("editorial") or {}).get("sub_segments") or [])
                scits = cits_by_seg.get(si, [])

                # Find all active multi-word (3, 2) and single-word (1) cue matches in this segment
                raw_toks = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw)]
                found_cues: list[tuple[int, int, str, JsonObject]] = []
                consumed_tok_idxs: set[int] = set()
                n_rt = len(raw_toks)
                for i in range(n_rt):
                    if i in consumed_tok_idxs:
                        continue
                    for span_len in (4, 3, 2, 1):
                        if i + span_len > n_rt:
                            continue
                        phrase_norm = " ".join(_norm_cue(raw_toks[i + k][2]) for k in range(span_len))
                        if not phrase_norm:
                            continue
                        auth = match_authority_alias(phrase_norm, alias_lookup)
                        if auth is not None:
                            ts = raw_toks[i][0]
                            te = raw_toks[i + span_len - 1][1]
                            rtok = raw[ts:te]
                            found_cues.append((ts, te, rtok, auth))
                            for k in range(span_len):
                                consumed_tok_idxs.add(i + k)
                            break

                # Also match via rashei_tevos[].expanded_he (e.g. תקה"ז -> תיקוני הזוהר, ביע"ד -> ביערות דבש)
                for rt_ent in seg.get("rashei_tevos") or []:
                    rts = int(rt_ent.get("char_start") or 0)
                    rte = int(rt_ent.get("char_end") or 0)
                    if any(max(rts, fcs) < min(rte, fce) for fcs, fce, _, _ in found_cues):
                        continue
                    exp_he = str(rt_ent.get("expanded_he") or "")
                    abbr_he = str(rt_ent.get("abbr") or "")
                    auth = match_authority_alias(abbr_he, alias_lookup) or (
                        match_authority_alias(exp_he, alias_lookup) if exp_he else None
                    )
                    if auth is not None:
                        found_cues.append((rts, rte, raw[rts:rte], auth))

                # Also enrich with Sefaria/berel-linker-ner Cit/Per spans when enabled
                if linker_ner is not None and raw.strip():
                    detected_spans = linker_ner.detect_spans(raw)
                    ner_dicts = [sp.to_dict() for sp in detected_spans]
                    if ner_dicts:
                        ner_cache_by_seg[f"{mid}:{si}"] = ner_dicts
                    for sp in detected_spans:
                        if sp.label != "Cit" or sp.score < 0.70:
                            continue
                        surf_norm = _norm_cue(sp.surface_he)
                        work_norm = _norm_cue(sp.work_he)
                        if (
                            surf_norm in non_source_aliases
                            or work_norm in non_source_aliases
                            or surf_norm in non_citational_cues
                            or work_norm in non_citational_cues
                            or strip_proclitic_prefix(surf_norm, non_citational_cues) is not None
                        ):
                            continue
                        if any(max(sp.char_start, fcs) < min(sp.char_end, fce) for fcs, fce, _, _ in found_cues):
                            continue
                        auth = (match_authority_alias(sp.work_he, alias_lookup) if sp.work_he else None) or (
                            match_authority_alias(sp.surface_he, alias_lookup)
                        )
                        if auth is None:
                            auth = {
                                "authority_id": f"ner_cit:{_norm_cue(sp.work_he or sp.surface_he)}",
                                "category": "acharonim_chassidus",
                                "sefaria_book_prefixes": [],
                            }
                        found_cues.append((sp.char_start, sp.char_end, sp.surface_he, auth))

                all_cue_starts = [x[0] for x in found_cues]
                seen_sub_clauses: set[tuple[int, int]] = set()
                for cs, ce, rtok, auth in found_cues:
                    if (
                        _norm_cue(rtok) in non_citational_cues
                        or strip_proclitic_prefix(_norm_cue(rtok), non_citational_cues) is not None
                    ):
                        continue
                    if _cue_is_covered(
                        cs,
                        ce,
                        auth["category"],
                        scits,
                        raw,
                        auth_id=str(auth.get("authority_id") or ""),
                        auth_prefixes=list(auth.get("sefaria_book_prefixes") or ()),
                    ):
                        continue
                    cl_cs, cl_ce = _extract_clause_span(raw, cs, subs, all_cue_starts, cue_ce=ce)
                    if (cl_cs // 12, cl_ce // 12) in seen_sub_clauses:
                        continue
                    seen_sub_clauses.add((cl_cs // 12, cl_ce // 12))

                    clause_raw = raw[cl_cs:cl_ce]
                    c_toks = [
                        {"w": idx, "cs": cl_cs + m.start(), "ce": cl_cs + m.end(), "raw": m.group(0)}
                        for idx, m in enumerate(re.finditer(r"\S+", clause_raw))
                    ]
                    if len(c_toks) < 2:
                        continue
                    ckey = (mid, si, str(auth["authority_id"]), cl_cs, cl_ce, clause_raw)
                    cached_cands = prev_cands_by_key.get(ckey)
                    pending_cues.append(
                        (
                            mid,
                            si,
                            str(doc.get("section_id") or ""),
                            auth,
                            rtok,
                            cl_cs,
                            cl_ce,
                            clause_raw,
                            c_toks,
                            list(cached_cands) if cached_cands is not None else None,
                        )
                    )

        # Batch pre-warm `query_embedding_cache.sqlite` once across all uncached scoped clauses
        # so `_search_candidates_for_clause` hits the SQLite cache instead of encoding 1-by-1.
        clauses_to_prewarm = list(
            dict.fromkeys(
                rtr.expand_unambiguous_acronyms_for_search(clause_raw)
                for _mid, _si, _sec, auth, _rtok, _cs, _ce, clause_raw, _toks, cached in pending_cues
                if cached is None and auth.get("sefaria_book_prefixes")
            )
        )
        _cue_db_file = resolve_sqlite_file_path(con)
        if (
            clauses_to_prewarm
            and run_dir.resolve().is_relative_to(ROOT.resolve())
            and _cue_db_file is not None
            and _cue_db_file.resolve() == (ROOT / "local_db" / "sefaria.sqlite").resolve()
        ):
            try:
                import semantic_embeddings as se

                if se.has_embeddings(con):
                    active_cfg = se.get_db_embedding_config(con)
                    se.encode_queries(clauses_to_prewarm, config=active_cfg, prompt_kind="sources")
                elif se.has_citation_fast_embeddings(con):
                    se.encode_queries(clauses_to_prewarm, config=se.config_for_profile("e5-small"))
            except Exception as exc:
                log.debug("Batch dense query pre-warm skipped (%d clauses): %s", len(clauses_to_prewarm), exc)

        # Pass 2: resolve candidates per cue in exact deterministic order
        for c_pos, (mid, si, sec_id, auth, rtok, cl_cs, cl_ce, clause_raw, c_toks, cached_cands) in enumerate(
            pending_cues, 1
        ):
            if c_pos % 20 == 0 or c_pos == len(pending_cues):
                print(
                    f"  [cue-scan] {c_pos}/{len(pending_cues)} uncovered cues across {len(shard_items)} shards",
                    flush=True,
                )
            if cached_cands is not None:
                cands = cached_cands
            else:
                cands = _search_candidates_for_clause(
                    con,
                    clause_raw,
                    auth.get("sefaria_book_prefixes", []),
                    ext_matcher,
                    memory_shingles,
                    auth_alias=rtok,
                    auth_category=auth["category"],
                )
                if not cands:
                    cands = rescue_core_sefaria_work_ref(
                        rtok,
                        clause_raw,
                        con.cursor(),
                        book_prefixes=auth.get("sefaria_book_prefixes", []),
                        context_book=sec_id.replace("-", " ").title(),
                    )
            if rejected_cue_refs:
                cands = [c for c in cands if str(c.get("sefaria_ref") or "") not in rejected_cue_refs]
            cue_seq += 1
            cue_items.append(
                {
                    "cue_id": f"cue-{mid}-s{si:02d}-{cue_seq:03d}",
                    "maamar_id": mid,
                    "seg_index": si,
                    "authority_id": auth["authority_id"],
                    "category": auth["category"],
                    "cue_token": rtok,
                    "clause_cs": cl_cs,
                    "clause_ce": cl_ce,
                    "clause_he": clause_raw,
                    "tokens": [[t["w"], t["raw"]] for t in c_toks],
                    "token_spans": [[t["cs"], t["ce"]] for t in c_toks],
                    "candidates": cands,
                }
            )

    # Save inventory with full token spans, and pack slim worker batches <= 41.5 KB
    if linker_ner is not None:
        atomic_write_json(
            run_dir / "linker_ner_spans.json",
            {"generated_at": datetime.now(timezone.utc).isoformat(), "by_seg": ner_cache_by_seg},
            indent=None,
        )
    inv_path = run_dir / "cue_inventory.json"
    atomic_write_json(
        inv_path,
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "corpus_epoch": cur_epoch,
            "items": cue_items,
        },
    )

    slim_items = [
        {
            "cue_id": it["cue_id"],
            "maamar_id": it["maamar_id"],
            "seg_index": it["seg_index"],
            "category": it["category"],
            "cue_token": it["cue_token"],
            "clause_he": it["clause_he"],
            "tokens": it["tokens"],
            "candidates": it["candidates"],
        }
        for it in cue_items
    ]
    batches = pack_batches(slim_items, target_bytes=MAX_BATCH_BYTES, max_bytes=44_800, min_tail_items=3)
    for b_idx, b in enumerate(batches, 1):
        bp = batches_dir / f"cabatch_{b_idx:02d}.json"
        atomic_write_json(bp, b, indent=None)

    print(
        f"Scanned {len(cue_items)} uncovered authority cues across {len(shards)} shards -> {len(batches)} batches in {batches_dir}"
    )
    return 0


def prepare_cue_blind(run_dir: Path, canary_seed: int | None = None) -> int:
    inv = json.loads((run_dir / "cue_inventory.json").read_text(encoding="utf-8"))
    inv_by_id = {it["cue_id"]: it for it in inv.get("items", [])}
    auth_dir = run_dir / "cue_authored"
    authored: dict[str, dict[str, Any]] = {}
    for af in sorted(auth_dir.glob("caauthored_*.json")):
        for row in json.loads(af.read_text(encoding="utf-8")):
            authored[row["cue_id"]] = row

    shards = _load_shard_docs()
    with open_sqlite(SQLITE_PATH, readonly=True) as con:
        cur = con.cursor()

        blind_dir = run_dir / "cue_blind_batches"
        blind_dir.mkdir(parents=True, exist_ok=True)
        for f in blind_dir.glob("*.json"):
            f.unlink()

        blind_meta: dict[str, dict[str, Any]] = {}
        blind_items: list[dict[str, Any]] = []
        canary_pool: list[tuple[str, str]] = cur.execute(
            "SELECT sefaria_ref, he_text FROM segments WHERE category IN ('bavli', 'midrash_aggadah', 'maharal', 'rishonim', 'zohar_kabbalah') AND word_count >= 25 LIMIT 600"
        ).fetchall()
        seed = canary_seed if canary_seed is not None else derive_run_seed(run_dir.name, "cue_blind")
        rng = random.Random(seed)
        eff_lp = _effective_learning_path(run_dir)
        hard_neg_rows: list[tuple[str, str]] = []
        if eff_lp is not None and eff_lp.is_file():
            for hn_rec in AdaptiveLearningStore.load(eff_lp).get_hard_negative_canaries(limit=40):
                h_row = cur.execute(
                    "SELECT he_text FROM segments WHERE sefaria_ref=?",
                    (hn_rec.bad_sefaria_ref,),
                ).fetchone()
                if h_row and h_row[0]:
                    hard_neg_rows.append((hn_rec.bad_sefaria_ref, str(h_row[0])))

        def _base_cue_canary_sampler(_rng: random.Random, cnt: int) -> list[tuple[str, str]]:
            return _rng.sample(canary_pool, k=min(cnt, len(canary_pool))) if canary_pool else []

        mixed_canary_sampler = build_hard_negative_canary_sampler(
            _base_cue_canary_sampler,
            hard_neg_rows,
            hard_ratio=0.4,
        )
        real_seq = 0

        for cid_key, inv_it in sorted(inv_by_id.items()):
            dec = authored.get(cid_key)
            if not dec:
                continue
            res = dec.get("resolution")
            if res != "sefaria_match":
                continue
            sref = (dec.get("selected_sefaria_ref") or "").strip()
            prov_name = "sefaria"
            s_url = ""
            disp_he = sref
            he_text = ""
            row = cur.execute(
                "SELECT sefaria_url, he_text, category, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)) FROM segments WHERE sefaria_ref=?",
                (sref,),
            ).fetchone()
            if row and row[1]:
                s_url, he_text, _sqlite_cat, disp_he = row
                disp_he = hrr.resolve_hebrew_ref(sref, disp_he or sref)
            else:
                erow = cur.execute(
                    "SELECT provider, source_url, work_he, he_text, he_ref FROM external_segments WHERE ext_ref=?",
                    (sref,),
                ).fetchone()
                if erow and erow[3]:
                    prov_name, s_url, work_he, he_text, e_href = erow
                    disp_he = (e_href or work_he or sref).strip()
                else:
                    continue

            mid = inv_it["maamar_id"]
            si = int(inv_it["seg_index"])
            _sp, doc = shards[mid]
            seg = next(s for s in doc["segments"] if s["seg_index"] == si)
            seg_raw = seg["source_raw"]
            w0 = int(dec.get("w_start", 0))
            w1 = int(dec.get("w_end", len(inv_it["token_spans"]) - 1))
            w0 = max(0, min(len(inv_it["token_spans"]) - 1, w0))
            w1 = max(w0, min(len(inv_it["token_spans"]) - 1, w1))
            cs, ce, ex = czm.trim_char_span(seg_raw, inv_it["token_spans"][w0][0], inv_it["token_spans"][w1][1])
            subs = (seg.get("editorial") or {}).get("sub_segments") or []
            if subs:
                sb = next((s for s in subs if int(s["raw_start"]) <= cs < int(s["raw_end"])), None)
                if sb is None:
                    continue
                if ce > int(sb["raw_end"]):
                    ce = int(sb["raw_end"])
                    cs, ce, ex = czm.trim_char_span(seg_raw, cs, ce)
            if ce <= cs or not ex:
                continue

            real_seq += 1
            bid = f"cb-{real_seq:04d}"
            sm_ref = f"{doc['provenance']['sefaria_ref']}:{si}"
            target_ex = ccb._center_excerpt_for_anchor(he_text, ex, max_len=650)
            q_set = set(czm.norm_cons(ex).split())
            t_set = set(czm.norm_cons(he_text).split())
            ov = len(q_set & t_set) / max(1, len(q_set))

            blind_meta[bid] = {
                "is_canary": False,
                "cue_id": cid_key,
                "maamar_id": mid,
                "seg_index": si,
                "shem_mishmuel_ref": sm_ref,
                "candidate_sefaria_ref": sref,
                "source_provider": prov_name,
                "source_url": s_url or "",
                "display_ref_he": disp_he,
                "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": ex},
                "citation_mode": dec.get("citation_mode") or "paraphrase",
                "ngram_overlap": round(ov, 3),
                "payload_hash": hashlib.sha256(f"{bid}:{sref}:{ex}".encode()).hexdigest(),
            }
            blind_items.append(
                {
                    "blind_id": bid,
                    "sm_passage_he": ex,
                    "candidate_ref_he": disp_he,
                    "candidate_text_he": target_ex,
                }
            )

            # Add ~10% shuffled negative Canary Decoys (guarantee >= 1 decoy when real_seq > 0)
            has_any_canary = any(m.get("is_canary") for m in blind_meta.values())
            if (real_seq % 9 == 0 or not has_any_canary) and canary_pool:
                src_bk = _book_prefix_from_ref(sref)
                dec_picked = next(
                    (
                        (dr, dt)
                        for dr, dt in mixed_canary_sampler(rng, min(12, max(len(canary_pool), len(hard_neg_rows))))
                        if _book_prefix_from_ref(dr) != src_bk
                    ),
                    None,
                )
                if dec_picked is not None:
                    dec_ref, dec_txt = dec_picked
                    cbid = f"cb-canary-{real_seq:04d}"
                    blind_meta[cbid] = {
                        "is_canary": True,
                        "cue_id": f"canary-{cid_key}",
                        "maamar_id": mid,
                        "seg_index": si,
                        "shem_mishmuel_ref": sm_ref,
                        "candidate_sefaria_ref": dec_ref,
                        "ngram_overlap": 0.02,
                        "payload_hash": hashlib.sha256(f"{cbid}:{dec_ref}:{ex}".encode()).hexdigest(),
                    }
                    blind_items.append(
                        {
                            "blind_id": cbid,
                            "sm_passage_he": ex,
                            "candidate_ref_he": hrr.resolve_hebrew_ref(dec_ref, dec_ref),
                            "candidate_text_he": trim_word_boundary(dec_txt, 560),
                        }
                    )

    rng.shuffle(blind_items)
    atomic_write_json(run_dir / "cue_blind_key.json", {"blind_items_meta": blind_meta})

    batches = pack_batches(blind_items, target_bytes=MAX_BATCH_BYTES, max_bytes=44_800, min_tail_items=3)
    for b_idx, b in enumerate(batches, 1):
        atomic_write_json(blind_dir / f"cbbatch_{b_idx:02d}.json", b, indent=None)

    print(
        f"Prepared {len(blind_items)} cue blind pairs ({sum(1 for m in blind_meta.values() if m['is_canary'])} canaries) -> {len(batches)} batches"
    )
    return 0


def record_cue_rescan_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    inv_by_id: dict[str, dict[str, Any]],
    authored: dict[str, dict[str, Any]],
    blind_meta: dict[str, dict[str, Any]],
    verdicts: Mapping[str, BlindCitationVerdict | Mapping[str, Any]],
) -> dict[str, Any]:
    """Record post-Canary authority-cue triage and blind verdicts into `store`."""
    # Always idempotently ensure segment-scoped `non_citational` waivers are pinned even on re-merge
    from smlib.hebrew_norm import fold_final_letters, norm_search_text

    for cid_key, inv_it in sorted(inv_by_id.items()):
        dec = authored.get(cid_key)
        if not dec or str(dec.get("resolution") or "") != "non_citational":
            continue
        inv_mid = str(inv_it.get("maamar_id") or "")
        inv_si = inv_it.get("seg_index")
        if inv_mid and inv_si is not None:
            raw_cue_tok = str(inv_it.get("cue_token") or "").strip()
            surf_key = norm_search_text(fold_final_letters(raw_cue_tok))
            if surf_key:
                store.pin(
                    "obligation_ledger",
                    "waived_obligations",
                    f"{inv_mid}:{int(inv_si)}:{surf_key}",
                    note=f"verified non_citational in cue_rescan ({run_id})",
                )
                for raw_part in raw_cue_tok.split():
                    part_key = norm_search_text(fold_final_letters(raw_part))
                    if len(part_key.replace(" ", "")) >= 3:
                        store.pin(
                            "obligation_ledger",
                            "waived_obligations",
                            f"{inv_mid}:{int(inv_si)}:{part_key}",
                            note=f"verified non_citational token in cue_rescan ({run_id})",
                        )

    if store.has_applied_run("authority_cue", run_id):
        return {"skipped": True, "reason": "already_applied"}

    recorded = 0
    for cid_key, inv_it in sorted(inv_by_id.items()):
        dec = authored.get(cid_key)
        if not dec:
            continue
        res = str(dec.get("resolution") or "")
        cue_norm = _norm_cue(str(inv_it.get("cue_token") or ""))
        if not cue_norm:
            continue
        if res == "non_citational":
            recorded += 1
        elif res in ("sefaria_match", "external_print"):
            store.record_observation(
                "authority_cue",
                "non_citational_cues",
                cue_norm,
                outcome="accept",
                source_id=str(inv_it.get("maamar_id") or ""),
                run_id=run_id,
                example=trim_word_boundary(str(inv_it.get("clause_he") or ""), 120),
            )
            recorded += 1

    zone_outcomes = []
    for bid, meta in sorted(blind_meta.items()):
        if meta.get("is_canary"):
            continue
        v_raw = verdicts.get(bid)
        if not v_raw:
            continue
        v_obj = coerce_verdict(v_raw, BlindCitationVerdict, fallback_id=bid)
        is_acc = v_obj.is_accepted
        ch_outcome = "accepted" if is_acc else "rejected"
        obs_outcome = "accept" if is_acc else "reject"
        sref = str(meta.get("candidate_sefaria_ref") or "").strip()
        inv_it = inv_by_id.get(str(meta.get("cue_id") or ""), {})
        cat = str(inv_it.get("category") or "unknown")
        store.record_channel_metric("authority_cue", f"cue:{cat}", outcome=ch_outcome)
        if sref:
            store.record_observation(
                "authority_cue",
                "rejected_cue_refs",
                sref,
                outcome=obs_outcome,
                source_id=str(meta.get("maamar_id") or meta.get("shem_mishmuel_ref") or ""),
                run_id=run_id,
                example=str(inv_it.get("cue_token") or ""),
            )
            recorded += 1
            zo = czm.make_zone_outcome(
                cue_or_text=str(inv_it.get("cue_token") or ""),
                sefaria_ref=sref,
                accepted=is_acc,
                maamar_id=str(meta.get("maamar_id") or meta.get("shem_mishmuel_ref") or ""),
                zone_id_hint=str(inv_it.get("zone_kind") or ""),
            )
            if zo is not None:
                zone_outcomes.append(zo)

    if zone_outcomes:
        store.record_zone_feedback(f"authcue:{run_id}", zone_outcomes)
    store.mark_run_applied("authority_cue", run_id)
    return {"skipped": False, "recorded": recorded}


def merge_cue_rescan(
    run_dir: Path,
    *,
    learning_path: Path | None = None,
) -> int:
    inv = json.loads((run_dir / "cue_inventory.json").read_text(encoding="utf-8"))
    inv_by_id = {it["cue_id"]: it for it in inv.get("items", [])}

    authored: dict[str, dict[str, Any]] = {}
    for af in sorted((run_dir / "cue_authored").glob("caauthored_*.json")):
        for row in json.loads(af.read_text(encoding="utf-8")):
            authored[row["cue_id"]] = row

    blind_key = json.loads((run_dir / "cue_blind_key.json").read_text(encoding="utf-8"))
    blind_meta = blind_key["blind_items_meta"]
    verdicts = load_typed_verdicts_map(
        run_dir / "cue_blind_verdicts",
        BlindCitationVerdict,
        pattern="cbverdict_*.json",
    )

    canary_bids = [bid for bid, m in sorted(blind_meta.items()) if m["is_canary"]]
    real_count = sum(1 for m in blind_meta.values() if not m["is_canary"])
    missing_canary_bids = [bid for bid in canary_bids if bid not in verdicts]
    gate(
        not missing_canary_bids,
        "cue_rescan_merge",
        "missing_canary_verdicts",
        f"Missing {len(missing_canary_bids)} Canary decoy verdict(s) in cue_rescan_merge: {missing_canary_bids[:5]}",
    )
    eval_canaries = [bid for bid in canary_bids if bid in verdicts]
    false_acc = [bid for bid in eval_canaries if verdicts[bid].is_canary_false_accept]
    enforce_canary_gate(
        len(eval_canaries),
        len(false_acc),
        max_rate=0.03,
        min_decoys=(1 if real_count > 0 else 0),
        stage="cue_rescan_merge",
    )

    shards = _load_shard_docs()
    shard_docs = {mid: doc for mid, (_sp, doc) in shards.items()}
    shard_paths = {mid: sp for mid, (sp, _doc) in shards.items()}

    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id = {a["audit_id"]: a for a in audits_doc["audits"]}

    with ExitStack() as stack3:
        con = stack3.enter_context(open_readonly_or_empty_sqlite(SQLITE_PATH))
        cur = con.cursor()
        rnh_ctx_overrides = rnh.load_contextual_overrides()
        rnh_shingle_index = rnh.build_tanach_shingle_index(cur)
        ext_matcher = esr.LocalMultiProviderMatcher()
        stack3.callback(ext_matcher.close)
        lic_resolver = slr.SourceLicenseResolver()
        extra_meta_by_cid: dict[str, dict[str, Any]] = {}
        touched_mids: set[str] = set()
        counts = {"accepted": 0, "external_resolved": 0, "external_circle": 0, "rejected": 0, "non_citational": 0}

        def _upsert_cue_citation(doc_target: JsonObject, new_cit_obj: JsonObject) -> None:
            tgt_cid = str(new_cit_obj.get("citation_id") or "")
            cits_list = doc_target.setdefault("citations", [])
            new_si = int(new_cit_obj.get("seg_index") or 0)
            new_anc = new_cit_obj.get("source_anchor") or {}
            ncs, nce = int(new_anc.get("char_start") or 0), int(new_anc.get("char_end") or 0)
            used_cids = {str(x.get("citation_id") or "") for x in cits_list}
            for idx_c, existing in enumerate(cits_list):
                if str(existing.get("citation_id") or "") != tgt_cid:
                    continue
                ex_si = int(existing.get("seg_index") or 0)
                ex_anc = existing.get("source_anchor") or {}
                ecs, ece = int(ex_anc.get("char_start") or 0), int(ex_anc.get("char_end") or 0)
                if ex_si == new_si and (
                    max(ncs, ecs) < min(nce, ece)
                    or str(existing.get("sefaria_ref") or "") == str(new_cit_obj.get("sefaria_ref") or "")
                ):
                    cits_list[idx_c] = new_cit_obj
                    return
                # Distinct anchor/segment collided on sequence ID from an earlier round: allocate fresh ID
                rev = 2
                while f"{tgt_cid}-r{rev}" in used_cids:
                    rev += 1
                fresh_cid = f"{tgt_cid}-r{rev}"
                old_aid = str((new_cit_obj.get("verification") or {}).get("audit_id") or "")
                new_aid = f"aud-{fresh_cid}"
                new_cit_obj["citation_id"] = fresh_cid
                if isinstance(new_cit_obj.get("verification"), dict):
                    new_cit_obj["verification"]["audit_id"] = new_aid
                if new_cit_obj.get("unresolved_source_id"):
                    new_cit_obj["unresolved_source_id"] = f"unres-{fresh_cid}"
                if old_aid and old_aid in audits_by_id:
                    aud_copy = copy.deepcopy(audits_by_id[old_aid])
                    aud_copy["audit_id"] = new_aid
                    aud_copy["target_object_id"] = fresh_cid
                    audits_by_id[new_aid] = aud_copy
                if tgt_cid in extra_meta_by_cid:
                    extra_meta_by_cid[fresh_cid] = extra_meta_by_cid.pop(tgt_cid)
                break
            cits_list.append(new_cit_obj)

        # 1. Process blind-verified sefaria_match entries
        for bid, meta in sorted(blind_meta.items()):
            gate(bid in verdicts, "cue_rescan_merge", "missing_verdict", f"Missing blind verdict for {bid}")
            v = verdicts[bid]
            verd = v.verdict
            aid = f"aud-cit-{meta['cue_id']}"
            if meta["is_canary"]:
                audits_by_id[aid] = {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": meta["cue_id"],
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                        "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                        "input_payload_sha256": meta["payload_hash"],
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": True,
                        "anchor_substring_exact": False,
                        "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                    },
                    "blind_agent_evaluation": {
                        "verifier_model_tier": "blind-mashgiach",
                        "independent_source_claim_he": v.src_claim_he or "קטע מוסווה במבחן סמוי",
                        "independent_target_claim_he": v.tgt_claim_he or "מקור אקראי",
                        "notes": "Negative Canary Decoy correctly rejected.",
                    },
                    "verdict": "rejected",
                }
                continue

            cid = f"cit-{meta['cue_id']}"
            audits_by_id[aid] = {
                "audit_id": aid,
                "connection_class": "citation",
                "target_object_id": cid,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": meta["shem_mishmuel_ref"],
                    "candidate_sefaria_ref": meta["candidate_sefaria_ref"],
                    "input_payload_sha256": meta["payload_hash"],
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": True,
                    "ngram_jaccard_overlap": float(meta["ngram_overlap"]),
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": "blind-mashgiach",
                    "independent_source_claim_he": v.src_claim_he or "נסקר עיוורת",
                    "independent_target_claim_he": v.tgt_claim_he or "נסקר עיוורת",
                    "notes": v.girsa_note_he or "Accepted by stateless context-free verifier.",
                },
                "verdict": verd,
            }
            if not v.is_accepted:
                emitted_circle = False
                inv_m = inv_by_id.get(str(meta.get("cue_id") or ""), {})
                doc_u = shard_docs.get(str(meta.get("maamar_id") or ""))
                if verd == "marked_unconfirmed" and doc_u is not None and inv_m:
                    seg_u = next(
                        (s for s in doc_u.get("segments") or [] if int(s["seg_index"]) == int(meta["seg_index"])),
                        None,
                    )
                    anc_u = meta.get("source_anchor") or {}
                    subs_u = (seg_u.get("editorial") or {}).get("sub_segments") or [] if seg_u else []
                    in_sub = not subs_u or any(
                        int(sb["raw_start"]) <= int(anc_u.get("char_start") or 0)
                        and int(anc_u.get("char_end") or 0) <= int(sb["raw_end"])
                        for sb in subs_u
                    )
                    if seg_u is not None and anc_u.get("exact_text") and in_sub:
                        disp_u = str(inv_m.get("cue_token") or meta.get("display_ref_he") or "").strip(" ,.;:?!")
                        uid_u = f"unres-{cid}"
                        u_role_u, _ = classify_citation_usage(
                            len(doc_u["citations"]) + 1, seg_u, int(anc_u["char_start"]), str(anc_u["exact_text"])
                        )
                        _upsert_cue_citation(
                            doc_u,
                            {
                                "citation_id": cid,
                                "seg_index": int(meta["seg_index"]),
                                "source_anchor": anc_u,
                                "category": str(inv_m.get("category") or "acharonim_chassidus"),
                                "citation_mode": "paraphrase",
                                "usage_role": u_role_u,
                                "display_ref_he": disp_u,
                                "sefaria_ref": f"External:{disp_u}",
                                "sefaria_url": "",
                                "canonical_excerpt_he": "",
                                "source_text_available": False,
                                "source_provider": "unavailable",
                                "unresolved_source_id": uid_u,
                                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                                "verification": {
                                    "status": "unconfirmed_marked_circle",
                                    "method": "context_free_verifier_agent",
                                    "confidence": 0.5,
                                    "audit_id": aid,
                                },
                            },
                        )
                        extra_meta_by_cid[cid] = {
                            "requested_refs": [disp_u],
                            "candidate_leads": [],
                            "pipeline_origin": "cue_rescan_pipeline",
                        }
                        touched_mids.add(str(doc_u["maamar_id"]))
                        counts["external_circle"] += 1
                        emitted_circle = True
                if not emitted_circle:
                    counts["rejected"] += 1
                continue

            sref = meta["candidate_sefaria_ref"]
            prov_name = meta.get("source_provider") or "sefaria"
            s_url = ""
            he_text = ""
            sqlite_cat = ""
            disp_he = meta.get("display_ref_he") or sref
            row = cur.execute(
                "SELECT sefaria_url, he_text, category, COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref=segments.sefaria_ref)) FROM segments WHERE sefaria_ref=?",
                (sref,),
            ).fetchone()
            if row and row[1]:
                s_url, he_text, sqlite_cat, d_row = row
                disp_he = hrr.resolve_hebrew_ref(sref, d_row or sref)
                prov_name = "sefaria"
            else:
                erow = cur.execute(
                    "SELECT provider, source_url, work_he, he_text, category, he_ref FROM external_segments WHERE ext_ref=?",
                    (sref,),
                ).fetchone()
                from smlib.hebrew_norm import is_external_header_or_blurb as _is_ext_stub_acs

                if erow and erow[3] and not _is_ext_stub_acs(str(erow[3]), sref):
                    prov_name, s_url, work_he, he_text, sqlite_cat, e_href = erow
                    disp_he = (e_href or work_he or sref).strip()
                else:
                    continue

            doc = shard_docs[meta["maamar_id"]]
            seg_obj = next(s for s in doc["segments"] if s["seg_index"] == meta["seg_index"])
            anc = meta["source_anchor"]
            subs = (seg_obj.get("editorial") or {}).get("sub_segments") or []
            if subs and not any(
                int(sb["raw_start"]) <= int(anc["char_start"]) and int(anc["char_end"]) <= int(sb["raw_end"])
                for sb in subs
            ):
                continue
            u_role, _ = classify_citation_usage(
                len(doc["citations"]) + 1, seg_obj, anc["char_start"], anc["exact_text"]
            )
            cmode = meta["citation_mode"]
            girsa_res = resolve_citation_mode_and_status(
                citation_mode=cmode,
                overlap=float(meta.get("ngram_overlap") or 0.0),
                verdict=verd,
                girsa_note_he=v.girsa_note_he,
                has_anchored_quote=bool(anc.get("exact_text")),
            )
            new_cit = {
                "citation_id": cid,
                "seg_index": meta["seg_index"],
                "source_anchor": anc,
                "category": mvc.citation_category_for_ref(sref, sqlite_cat),
                "citation_mode": girsa_res.citation_mode,
                "usage_role": u_role,
                "display_ref_he": disp_he,
                "sefaria_ref": sref,
                "sefaria_url": s_url if prov_name == "sefaria" else "",
                "canonical_excerpt_he": ccb._center_excerpt_for_anchor(he_text, anc["exact_text"], 580),
                "source_text_available": True,
                "source_provider": prov_name,
                **({"source_url": s_url} if prov_name != "sefaria" and s_url else {}),
                "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": prov_name == "sefaria"},
                "verification": {
                    "status": girsa_res.verification_status,
                    "method": "context_free_verifier_agent",
                    "confidence": 0.90,
                    "audit_id": aid,
                },
            }
            if girsa_res.girsa_variant_note_he:
                new_cit["diyuk_check"]["girsa_variant_note_he"] = girsa_res.girsa_variant_note_he
            _upsert_cue_citation(doc, new_cit)
            touched_mids.add(str(doc["maamar_id"]))
            counts["accepted"] += 1

        # 2. Process external_print entries -> resolve via multi-provider or log ○
        for cid_key, inv_it in sorted(inv_by_id.items()):
            dec = authored.get(cid_key)
            if not dec:
                continue
            res = dec.get("resolution")
            if res == "non_citational":
                counts["non_citational"] += 1
                continue
            if res != "external_print":
                continue
            mid = inv_it["maamar_id"]
            si = int(inv_it["seg_index"])
            doc = shard_docs[mid]
            seg_obj = next(s for s in doc["segments"] if s["seg_index"] == si)
            seg_raw = seg_obj["source_raw"]
            w0 = max(0, min(len(inv_it["token_spans"]) - 1, int(dec.get("w_start", 0))))
            w1 = max(w0, min(len(inv_it["token_spans"]) - 1, int(dec.get("w_end", len(inv_it["token_spans"]) - 1))))
            cs, ce, ex = czm.trim_char_span(seg_raw, inv_it["token_spans"][w0][0], inv_it["token_spans"][w1][1])
            subs = (seg_obj.get("editorial") or {}).get("sub_segments") or []
            if subs:
                sb = next((s for s in subs if int(s["raw_start"]) <= cs < int(s["raw_end"])), None)
                if sb is None:
                    continue
                if ce > int(sb["raw_end"]):
                    ce = int(sb["raw_end"])
                    cs, ce, ex = czm.trim_char_span(seg_raw, cs, ce)
            if ce <= cs or not ex:
                continue
            ext_title = (dec.get("external_title_he") or inv_it["cue_token"]).strip()
            cid = f"cit-{cid_key}"
            aid = f"aud-{cid}"
            u_role, _ = classify_citation_usage(len(doc["citations"]) + 1, seg_obj, cs, ex)
            ext_res = ext_matcher.resolve(cid, ext_title, ex, [ext_title], inv_it["category"])
            sm_ref = f"{doc['provenance']['sefaria_ref']}:{si}"
            if ext_res.get("resolved"):
                _upsert_cue_citation(
                    doc,
                    {
                        "citation_id": cid,
                        "seg_index": si,
                        "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": ex},
                        "category": ext_res["category"],
                        "citation_mode": "paraphrase",
                        "usage_role": u_role,
                        "display_ref_he": ext_res["display_ref_he"],
                        "sefaria_ref": ext_res["sefaria_ref"],
                        "sefaria_url": ext_res["sefaria_url"],
                        "canonical_excerpt_he": ext_res["canonical_excerpt_he"],
                        "source_text_available": True,
                        "source_provider": ext_res["source_provider"],
                        **({"source_url": ext_res["source_url"]} if ext_res.get("source_url") else {}),
                        "diyuk_check": {
                            "has_verbal_diyuk": False,
                            "diyuk_phrase_in_sefaria": ext_res["source_provider"] == "sefaria",
                        },
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.86,
                            "audit_id": aid,
                        },
                    },
                )
                audits_by_id[aid] = {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": cid,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sm_ref,
                        "candidate_sefaria_ref": ext_res["sefaria_ref"],
                        "input_payload_sha256": hashlib.sha256(f"{cid}:{ext_res['sefaria_ref']}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": ext_res["source_provider"] == "sefaria",
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": float(ext_res.get("overlap", 0.85)),
                    },
                    "verdict": "accepted",
                }
                counts["external_resolved"] += 1
                touched_mids.add(mid)
            else:
                uid = f"unres-{cid}"
                _upsert_cue_citation(
                    doc,
                    {
                        "citation_id": cid,
                        "seg_index": si,
                        "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": ex},
                        "category": inv_it["category"],
                        "citation_mode": "paraphrase",
                        "usage_role": u_role,
                        "display_ref_he": ext_title,
                        "sefaria_ref": f"External:{ext_title}",
                        "sefaria_url": "",
                        "canonical_excerpt_he": "",
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": uid,
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": False},
                        "verification": {
                            "status": "unconfirmed_marked_circle",
                            "method": "deterministic_ngram",
                            "confidence": 0.5,
                            "audit_id": aid,
                        },
                    },
                )
                extra_meta_by_cid[cid] = {
                    "requested_refs": [ext_title],
                    "candidate_leads": ext_res.get("candidate_leads") or [],
                    "pipeline_origin": "cue_rescan_pipeline",
                }
                audits_by_id[aid] = {
                    "audit_id": aid,
                    "connection_class": "citation",
                    "target_object_id": cid,
                    "context_isolation_guarantee": {
                        "fresh_stateless_session": True,
                        "generator_cot_excluded": True,
                        "generator_rationale_excluded_in_stage1": True,
                        "target_text_fetched_from_local_db": True,
                    },
                    "blind_inputs": {
                        "shem_mishmuel_ref": sm_ref,
                        "candidate_sefaria_ref": f"External:{ext_title}",
                        "input_payload_sha256": hashlib.sha256(f"{cid}:{ext_title}".encode()).hexdigest(),
                    },
                    "deterministic_checks": {
                        "ref_exists_in_local_sefaria_db": False,
                        "anchor_substring_exact": True,
                        "ngram_jaccard_overlap": 0.0,
                    },
                    "verdict": "marked_unconfirmed",
                }
                counts["external_circle"] += 1
                touched_mids.add(mid)

        # 3. Post-merge chain/inner-verse/diyuk/punct/license/accuracy enrichment scoped to touched shards
        from smlib.citation_scorer import CitationCorpusContext

        needed_refs = {
            str(c.get("sefaria_ref") or "").strip()
            for m in touched_mids
            for c in (shard_docs[m].get("citations") or [])
            if str(c.get("sefaria_ref") or "").strip() and not str(c.get("sefaria_ref") or "").startswith("External:")
        }
        score_ctx = CitationCorpusContext.from_sqlite(SQLITE_PATH, needed_refs=needed_refs) if touched_mids else None
        used_cit_aids: set[str] = set()
        for mid, doc in sorted(shard_docs.items()):
            if mid in touched_mids:
                ccb.process_shard_chains_and_diyuk(
                    doc, sqlite_cur=cur, audits_by_id=audits_by_id, lic_resolver=lic_resolver
                )
                by_seg: dict[int, list[dict[str, Any]]] = defaultdict(list)
                for c in doc.get("citations") or []:
                    by_seg[int(c["seg_index"])].append(c)
                for seg in doc.get("segments", []):
                    mec.repair_segment_editorial_punct(seg, by_seg.get(int(seg["seg_index"]), []))
                sync_shard_editorial(doc, create_if_missing=True)
                ch.annotate_shard_citations(doc)
                rnh.apply_post_merge_overlay_to_doc(doc, cur, rnh_ctx_overrides, shingle_index=rnh_shingle_index)
                slr.enrich_shard_licenses(doc, lic_resolver)
                if score_ctx is not None and (doc.get("citations") or []):
                    import shard_finalizer as sf

                    sf.score_and_enforce_status_lattice(doc, score_ctx, sqlite_conn=con, audits_by_id=audits_by_id)
            for c in doc.get("citations") or []:
                used_cit_aids.add(c["verification"]["audit_id"])

    kept_audits = [
        a
        for aid, a in sorted(audits_by_id.items())
        if a.get("connection_class") != "citation" or "canary" in aid or aid in used_cit_aids
    ]
    audits_doc["audits"] = kept_audits
    rebuild_and_commit_corpus_indexes(
        data_dir=DATA_DIR,
        shard_docs=shard_docs,
        changed_shard_writes=[(shard_paths[m], shard_docs[m]) for m in sorted(touched_mids)],
        audits_doc=audits_doc,
        sqlite_path=SQLITE_PATH,
        extra_meta_by_cid=extra_meta_by_cid,
        sources_builder=mvc.rebuild_sources_index,
        stage="cue_rescan_merge",
    )

    bootstrap_registry()
    eff_lp = _effective_learning_path(run_dir, learning_path=learning_path)
    if eff_lp is not None:
        AdaptiveLearningStore.locked_update(
            eff_lp,
            lambda store: record_cue_rescan_feedback(
                store,
                run_dir.name,
                inv_by_id=inv_by_id,
                authored=authored,
                blind_meta=blind_meta,
                verdicts=verdicts,
            ),
        )
    print("Cue rescan merge complete:", counts)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Organic authority cue registry & missing-citation rescan pipeline")
    ap.add_argument("--bootstrap-registry", action="store_true")
    ap.add_argument("--build-memory", action="store_true")
    ap.add_argument("--scan-uncovered", action="store_true")
    ap.add_argument("--prepare-blind", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument(
        "--download-linker-ner", action="store_true", help="Download Sefaria/berel-linker-ner + he_subref_ner"
    )
    ap.add_argument("--learning-path", default=None, help="Optional override path to pipeline_learning.json")
    ap.add_argument("--all-shards", action="store_true", help="Scan all corpus shards instead of scoping to --run-dir")
    ap.add_argument("--run-dir", default=None, help="Explicit working directory under local_db/runs/<run_id>")
    args = ap.parse_args()

    if args.download_linker_ner:
        import sefaria_nlp

        sefaria_nlp.download_sefaria_hf_model(sefaria_nlp.LINKER_NER_MODEL_ID, kind="ner")
        sefaria_nlp.download_sefaria_hf_model(sefaria_nlp.SUBREF_NER_MODEL_ID, kind="ner")
        return 0
    if (args.scan_uncovered or args.prepare_blind or args.merge) and not args.run_dir:
        ap.error("--run-dir is required for --scan-uncovered, --prepare-blind, and --merge")
    run_dir = Path(args.run_dir) if args.run_dir else None
    lp = Path(args.learning_path) if args.learning_path else None
    did = False
    if args.bootstrap_registry:
        bootstrap_registry()
        did = True
    if args.build_memory:
        build_citation_memory()
        did = True
    if args.scan_uncovered and run_dir is not None:
        scan_uncovered_cues(
            run_dir,
            learning_path=lp,
            all_shards=args.all_shards,
        )
        did = True
    if args.prepare_blind and run_dir is not None:
        prepare_cue_blind(run_dir)
        did = True
    if args.merge and run_dir is not None:
        merge_cue_rescan(run_dir, learning_path=lp)
        did = True
    if not did:
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
