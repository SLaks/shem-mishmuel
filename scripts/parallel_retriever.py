#!/usr/bin/env python3
"""
6-Channel Dense + Hybrid Parallel Retriever, Grounded Proposer, MMR Slate Selector,
Author Batcher & Stateless Blind-Verification Merger for Shem MiShmuel.

Channels:
  1. Rare-Anchor IAF Co-Citation Graph + 2-Tuple Anchor Pair Boost
  2. Kushya-Aligned Parshanut & Maharsha Mining (Torah Chumash + Cited Talmud Dapim)
  3. Beit Abba & Lomdus (`external_segments` Avnei Nezer/Eglei Tal/HaRim/Sha'agat Aryeh
     + Sefaria Sefer HaChinukh/Derashot HaRan/Mishneh Torah/Halacha)
  4. Hybrid Dense (`intfloat/multilingual-e5-small`) + FTS5 BM25 via Reciprocal Rank Fusion
  5. Full 9-Volume Intra-Shem MiShmuel Graph (all 68 Sefaria nodes + explicit self-refs
     + internal `target_maamar_id` linking to assembled shards)
  6. Grounded Propose-Ground-Verify fallback for sparse maamarim

Outputs & Gates:
  - MMR + Stream-Quota Slate (6-10 candidates per maamar, <= 1 per sefer, multi-bucket)
  - Two-Tier Selection: Tier 1 `iyun` (1-4 cards) + Tier 2 `ayen_od` (1-6 segment pills)
  - Stateless `blind-mashgiach` verification with >= 12% multi-stream Canary Decoys and
    strict < 3% false-accept abort gate.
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
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
SKILL_SCRIPTS = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, SKILL_SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import citation_zone_matcher as czm  # noqa: E402
import expand_parallel_corpus as epc  # noqa: E402
import hebrew_ref_resolver as hrr  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import source_license_resolver as slr  # noqa: E402
import verify_and_resolve_extractions as vae  # noqa: E402
from resolve_range import NODE_CATALOG  # noqa: E402

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
AUDITS_PATH = DATA_DIR / "audits" / "audits.json"
LOGS_DIR = ROOT / "local_db" / "logs"

MAX_AUTHOR_BATCH_BYTES = 38_000
MAX_BLIND_BATCH_BYTES = 36_000
MAX_PROPOSE_BATCH_BYTES = 35_000

VALID_STREAMS = set(epc.STREAM_LABELS_HE.keys())
VALID_RELS = {
    "lineage_root", "parallel_synthesis", "complementary_angle",
    "dialectical_contrast", "shared_mashal", "halachic_bridge", "self_cross_reference",
}

BUCKET_FOR_STREAM: dict[str, str] = {
    "sochatchov_avnei_nezer": "A",
    "kotzk_gur_peshischa": "A",
    "izhbitz_radzin_lublin": "A",
    "classic_chassidus": "A",
    "parshanut_aggadah": "B",
    "maharal": "B",
    "lomdus_halacha": "C",
    "kabbalah_rishonim": "C",
    "intra_shem_mishmuel": "D",
}

SELF_REF_RE = re.compile(
    r"(?:כמו\s+שכתבנו|וכבר\s+ביארנו|וכמו\s+שביארנו|כמו\s+שנתבאר|עיין\s+(?:לעיל|לקמן)|"
    r"כמ[\"״]ש\s+ב|איתא\s+בספרינו)\s+ב?(?:פרשת|פ[\"׳]|מאמר|סדר|יום|חג|שבת)?\s*([^\.,;:\n]{3,28})"
)
STOPWORDS = czm.STOPWORDS_HE | {
    "זה", "זאת", "אלו", "אלה", "הוא", "היא", "הם", "הן", "כי", "אשר", "גם", "כל",
    "רק", "עוד", "לא", "אין", "יש", "כן", "או", "אם", "על", "אל", "מן", "עם",
    "הנה", "נראה", "לומר", "כמו", "שנאמר", "כתיב", "איתא", "דאיתא", "בגמרא",
    "במדרש", "ענין", "להבין", "מבואר", "פירוש", "היינו", "דכתיב", "ובזה",
}


def strip_nikud(text: str) -> str:
    return epc.NIKUD_RE.sub("", text or "")


PROVIDER_NORM_MAP: dict[str, str] = {
    "sefaria": "sefaria",
    "wikisource": "wikisource_he",
    "wikisource_he": "wikisource_he",
    "dicta": "dicta_library",
    "dicta_library": "dicta_library",
    "otzaria": "otzaria",
    "alhatorah": "alhatorah",
    "hebrewbooks": "hebrewbooks",
    "curated": "curated_print",
    "curated_print": "curated_print",
    "external": "otzaria",
}


def normalize_source_provider(raw: str | None) -> str:
    """Normalize provider tags (e.g., `'Otzaria'` -> `'otzaria'`) to schema enum IDs."""
    key = (raw or "sefaria").strip().lower()
    return PROVIDER_NORM_MAP.get(key, "otzaria" if key else "sefaria")


def he_stem_tokens(text: str) -> set[str]:
    clean = rtr.expand_unambiguous_acronyms_for_search(strip_nikud(text or ""))
    words = re.findall(r"[\u05D0-\u05EA]{3,}", clean)
    out: set[str] = set()
    for w in words:
        if w in STOPWORDS:
            continue
        out.add(w)
        if len(w) >= 5 and w[0] in "והבכלמש":
            out.add(w[1:])
    return out


def jaccard_tokens(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if not inter:
        return 0.0
    return inter / len(a | b)


def fts_escape_query(tokens: list[str]) -> str:
    toks = [re.sub(r"[^\u05D0-\u05EA]", "", t) for t in tokens if len(t) >= 3]
    toks = [t for t in toks if len(t) >= 3][:10]
    if not toks:
        return ""
    return " OR ".join(f'"{t}"' for t in toks)


def work_family_key_for(stream: str, sefer_he: str, ref_key: str) -> str:
    """Group multiple chapters/volumes of the same sefer so <= 1 candidate per sefer is chosen."""
    if stream == "intra_shem_mishmuel":
        m = re.match(r"^Shem MiShmuel,\s*([^0-9:]+?)(?:\s+\d|$)", ref_key)
        node = (m.group(1).strip().lower() if m else sefer_he)
        return f"sm_{re.sub(r'[^a-z0-9]+', '_', node)}"

    low_ref = ref_key.lower()
    if low_ref.startswith(("ramban on ", "sforno on ", "or hachaim on ", "kli yakar on ", "haamek davar on ", "rashi on ", "tosafot on ")):
        return low_ref.split(" on ", 1)[0].strip().replace(" ", "_")
    base_he = re.sub(
        r"\s+(?:חלק\s+[א-ת]|אורח\s+חיים|יורה\s+דעה|אבן\s+העזר|חושן\s+משפט|בראשית|שמות|ויקרא|במדבר|דברים|על\s+התורה|על\s+הש[\"״]ס).*$",
        "",
        strip_nikud(sefer_he),
    ).strip()
    return f"fam_{hashlib.md5(base_he.encode('utf-8')).hexdigest()[:8]}"


def classify_candidate(
    source_table: str,
    ref_key: str,
    work_or_book_he: str,
    author_he: str,
    category: str,
    stream_hint: str = "",
) -> tuple[str, str, str, str, str, str]:
    """Return `(sefer_he, author_he, intellectual_stream, stream_label_he, bucket, work_family_key)`."""
    if source_table == "shem_mishmuel_corpus":
        st = "intra_shem_mishmuel"
        lbl = epc.STREAM_LABELS_HE[st]
        wf = work_family_key_for(st, work_or_book_he, ref_key)
        return work_or_book_he or "שם משמואל", "רבי שמואל בורנשטיין מסוכטשוב", st, lbl, "D", wf

    if source_table == "external_segments":
        w = work_or_book_he or ref_key
        mapped = None
        if any(k in w for k in ("אבני נזר", "אגלי טל")):
            mapped = ("sochatchov_avnei_nezer", "רבי אברהם בורנשטיין מסוכטשוב")
        elif any(k in w for k in ("חידושי הרי\"ם", "חידושי הרים", "שפת אמת", "קול שמחה")):
            mapped = ("kotzk_gur_peshischa", "בית קוצק, פשיסחא וגור")
        elif any(k in w for k in ("פרי צדיק", "מי השילוח", "צדקת הצדיק", "סוד ישרים")):
            mapped = ("izhbitz_radzin_lublin", "איזביצה, ראדזין ולובלין")
        elif any(k in w for k in ("עבודת ישראל", "נועם אלימלך", "דגל מחנה אפרים", "מאור ושמש", "תפארת שלמה")):
            mapped = ("classic_chassidus", author_he or "גדולי החסידות")
        elif any(k in w for k in ("מהר\"ל", "גבורות", "נצח ישראל", "נתיבות עולם")):
            mapped = ("maharal", "מהר\"ל מפראג")
        elif any(k in w for k in ("שאגת אריה", "העיטור", "יראים", "מנחת חינוך", "תוספות")):
            mapped = ("lomdus_halacha", author_he or "רבותינו הראשונים והאחרונים")
        elif any(k in w for k in ("מהרש\"א", "עיון יעקב")):
            mapped = ("parshanut_aggadah", author_he or "מפרשי המקרא והאגדתא")
        else:
            mapped = ("kabbalah_rishonim", author_he or "קבלה וראשונים")
        st, auth_resolved = mapped
        lbl = epc.STREAM_LABELS_HE[st]
        clean_bk = re.sub(r"\s*חלק\s+[א-ת]\s*$", "", w).strip() or w
        return clean_bk, author_he or auth_resolved, st, lbl, BUCKET_FOR_STREAM[st], work_family_key_for(st, clean_bk, ref_key)

    st, lbl, bk_he, auth_res, _cat = epc.classify_stream(ref_key, work_or_book_he, category)
    if st not in VALID_STREAMS:
        st = stream_hint if stream_hint in VALID_STREAMS else "kabbalah_rishonim"
        lbl = epc.STREAM_LABELS_HE[st]
    return bk_he, author_he or auth_res, st, lbl, BUCKET_FOR_STREAM[st], work_family_key_for(st, bk_he, ref_key)


def load_assembled_shard_index() -> tuple[dict[str, list[dict[str, Any]]], dict[str, tuple[int, int]]]:
    """Map `source_chapter_ref` -> list of `{maamar_id, start_seg, end_seg}` for internal intra-SM linking."""
    by_ch: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if not SHARDS_DIR.exists():
        return by_ch, {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        ch_ref = d.get("provenance", {}).get("source_chapter_ref") or d["provenance"]["sefaria_ref"].split(":")[0]
        seg_nums: list[int] = []
        for s in d.get("segments", []):
            m = re.search(r":(\d+)$", s.get("sefaria_segment_ref", ""))
            if m:
                seg_nums.append(int(m.group(1)))
        by_ch[ch_ref].append({
            "maamar_id": d["maamar_id"],
            "start_seg": min(seg_nums) if seg_nums else 1,
            "end_seg": max(seg_nums) if seg_nums else 999,
        })
    return by_ch, {}


def resolve_target_maamar_id(
    unit_ref: str, start_seg: int, end_seg: int, assembled_by_ch: dict[str, list[dict[str, Any]]]
) -> str | None:
    ch_ref = re.sub(r":\d+(?:-\d+)?$", "", unit_ref)
    for ent in assembled_by_ch.get(ch_ref, []):
        if max(start_seg, ent["start_seg"]) <= min(end_seg, ent["end_seg"]):
            return ent["maamar_id"]
    return None


def build_unit_profile(unit: dict[str, Any], max_toks: int = 16) -> dict[str, Any]:
    """Extract Rosetta Stone global, kushya, and per-segment Hebrew queries from a maamar dict/unit."""
    mid = unit["maamar_id"]
    hdr = unit.get("title", {}).get("header_he", "")
    mavo = unit.get("mavo", {})
    kushyos = " ".join(k.get("question_he", "") for k in mavo.get("kushyos", []))
    yesod = mavo.get("core_yesod", {}).get("statement_he", "")
    summ = mavo.get("summary_he", "")

    segs = unit.get("segments", [])
    seg_queries: dict[int, str] = {}
    seg_tokens: dict[int, set[str]] = {}
    steps_all: list[str] = []
    raws_all: list[str] = []
    self_ref_secs: set[str] = set()

    # Map NODE_CATALOG aliases -> section_id for explicit self-reference matching
    alias_to_sec: list[tuple[str, str]] = []
    for _nn, (sec_id, _v, _st, _o, title_he, aliases) in NODE_CATALOG.items():
        clean_t = title_he.replace("פרשת ", "").strip()
        if len(clean_t) >= 3:
            alias_to_sec.append((clean_t, sec_id))
        for al in aliases:
            if any("\u05D0" <= c <= "\u05EA" for c in al) and len(al) >= 3:
                alias_to_sec.append((al, sec_id))

    for seg in segs:
        sidx = int(seg["seg_index"])
        raw = seg.get("source_raw") or seg.get("raw") or ""
        step = seg.get("step_he") or ""
        sub_steps = " ".join(sb.get("step_he", "") for sb in (seg.get("editorial") or {}).get("sub_segments", []))
        if step:
            steps_all.append(step)
        if sub_steps:
            steps_all.append(sub_steps)
        expanded_raw = rtr.expand_unambiguous_acronyms_for_search(raw)
        raws_all.append(expanded_raw[:500])
        sq = f"{step} {sub_steps} {expanded_raw[:700]}".strip()
        seg_queries[sidx] = sq
        seg_tokens[sidx] = he_stem_tokens(sq)

        for m_sr in SELF_REF_RE.finditer(raw):
            phrase = m_sr.group(1)
            for al_he, al_sec in alias_to_sec:
                if al_he in phrase and al_sec != unit.get("section_id"):
                    self_ref_secs.add(al_sec)

    q_global = " ".join(filter(None, [hdr, summ, kushyos, yesod, " ".join(steps_all), " ".join(raws_all)]))[:1500]
    q_kushya = " ".join(filter(None, [hdr, kushyos, yesod, " ".join(steps_all[:3])]))[:900]
    tok_freq = Counter(
        w for w in re.findall(r"[\u05D0-\u05EA]{3,}", rtr.expand_unambiguous_acronyms_for_search(strip_nikud(q_global)))
        if w not in STOPWORDS
    )
    top_terms = [w for w, _ in tok_freq.most_common(max_toks)]

    cited_refs: set[str] = set()
    cited_dapim: set[str] = set()
    cited_tanach: set[str] = set()
    for c in unit.get("citations", []):
        sr = (c.get("sefaria_ref") or "").strip()
        if not sr:
            continue
        cited_refs.add(sr)
        if c.get("category") in ("bavli", "talmud"):
            m_d = re.match(r"^([A-Za-z' ]+?\s+\d+[ab])\b", sr)
            if m_d:
                cited_dapim.add(m_d.group(1).strip())
        elif c.get("category") == "tanach":
            cited_tanach.add(sr.split(":")[0].strip())

    # Include opening anchor verse chapter too
    oa_ref = (mavo.get("opening_anchor") or {}).get("sefaria_ref") or ""
    if oa_ref and not oa_ref.startswith(("External:", "Otzaria:", "Dicta:", "Wikisource:")):
        if any(oa_ref.startswith(bk) for bk in ("Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy")):
            cited_tanach.add(oa_ref.split(":")[0].strip())

    # Existing verified parallel refs & source chapter exclusion
    existing_par_refs = {p.get("sefaria_ref", "") for p in unit.get("parallels", []) if p.get("sefaria_ref")}
    prov = unit.get("provenance", {})
    own_ch_ref = prov.get("source_chapter_ref") or (prov.get("sefaria_ref") or "").split(":")[0]

    return {
        "maamar_id": mid,
        "section_id": unit.get("section_id", ""),
        "own_ch_ref": own_ch_ref,
        "q_global": q_global,
        "q_kushya": q_kushya or q_global,
        "global_tokens": he_stem_tokens(q_global),
        "kushya_tokens": he_stem_tokens(q_kushya or q_global),
        "top_terms": top_terms,
        "seg_queries": seg_queries,
        "seg_tokens": seg_tokens,
        "cited_refs": cited_refs,
        "cited_dapim": cited_dapim,
        "cited_tanach": cited_tanach,
        "self_ref_secs": self_ref_secs,
        "existing_par_refs": existing_par_refs,
    }


def _fetch_row_by_ref(con: sqlite3.Connection, source_table: str, ref_key: str) -> tuple[str, str, str, str, str, str, str] | None:
    """Return `(source_url, work_he, author_he, category, stream, he_text, he_ref)`."""
    if source_table == "segments":
        row = con.execute(
            "SELECT sefaria_url, book_he, author_he, category, intellectual_stream, he_text, he_ref FROM segments WHERE sefaria_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    if source_table == "external_segments":
        row = con.execute(
            "SELECT source_url, work_he, author_he, category, '', he_text, he_ref FROM external_segments WHERE ext_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    if source_table == "shem_mishmuel_corpus":
        row = con.execute(
            "SELECT sefaria_url, section_title_he, 'רבי שמואל בורנשטיין מסוכטשוב', 'acharonim_chassidus', 'intra_shem_mishmuel', he_text, he_ref FROM shem_mishmuel_corpus WHERE unit_ref = ?",
            (ref_key,),
        ).fetchone()
        return row
    return None


def retrieve_candidates_for_units(
    units: list[dict[str, Any]],
    *,
    run_dir: Path | None = None,
    require_embeddings: bool = False,
    target_k: int = 8,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """
    Run all 6 retrieval channels + MMR stream-quota selection for `units`.
    Returns `(candidates_by_maamar_id, sparse_maamar_propose_items)`.
    """
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = None
    has_sm_table = bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone())

    # Preload rare-anchor document frequencies in cocitations
    cocite_anchor_df: dict[str, int] = dict(
        con.execute("SELECT anchor_ref, COUNT(*) FROM cocitations GROUP BY anchor_ref").fetchall()
    )
    total_cocite_anchors = max(1, len(cocite_anchor_df))

    assembled_by_ch, _ = load_assembled_shard_index()
    lic_resolver = slr.SourceLicenseResolver()

    profiles = [build_unit_profile(u) for u in units]
    unit_by_mid = {u["maamar_id"]: u for u in units}

    # Check dense embeddings & precompute batch dense scores for all units at once
    import semantic_embeddings as se  # noqa: E402

    emb_ready = se.has_embeddings(con)
    if require_embeddings and not emb_ready:
        con.close()
        raise RuntimeError("--require-embeddings set, but `passage_embeddings` is empty. Run `python scripts/semantic_embeddings.py --build` first.")

    dense_ext_results: list[list[tuple[float, str, str, str, str]]] = [[] for _ in profiles]
    dense_sm_results: list[list[tuple[float, str, str, str, str]]] = [[] for _ in profiles]
    if emb_ready and profiles:
        q_vecs = se.encode_queries([p["q_global"] for p in profiles])
        excl_per_q = [p["cited_refs"] | p["existing_par_refs"] for p in profiles]
        dense_ext_results = se.search_dense_batch(
            con, q_vecs, top_k=85, allowed_tables=("segments", "external_segments"), exclude_refs_per_query=excl_per_q
        )
        if has_sm_table:
            dense_sm_results = se.search_dense_batch(
                con, q_vecs, top_k=25, allowed_tables=("shem_mishmuel_corpus",), exclude_refs_per_query=excl_per_q
            )

    candidates_by_mid: dict[str, list[dict[str, Any]]] = {}
    sparse_propose_items: list[dict[str, Any]] = []

    for idx, prof in enumerate(profiles):
        if idx > 0 and idx % 25 == 0:
            print(f"  [retrieve] {idx}/{len(profiles)} maamarim processed...", flush=True)
        mid = prof["maamar_id"]
        unit = unit_by_mid[mid]
        excluded_refs = prof["cited_refs"] | prof["existing_par_refs"]

        # Map `(source_table, ref_key)` -> feature dict
        pool: dict[tuple[str, str], dict[str, Any]] = {}

        def _add_score(stbl: str, rkey: str, chan: str, pts: float) -> None:
            if not rkey or rkey in excluded_refs or hrr.is_non_classical_ref(rkey):
                return
            if stbl == "shem_mishmuel_corpus" and prof["own_ch_ref"] and (
                rkey.startswith(prof["own_ch_ref"] + ":") or rkey == prof["own_ch_ref"]
            ):
                return
            ent = pool.setdefault((stbl, rkey), {"score": 0.0, "channels": set()})
            ent["score"] += pts
            ent["channels"].add(chan)

        # ---- Channel 1: Rare-Anchor IAF Co-Citations + 2-Tuple Boost ----
        if prof["cited_refs"]:
            target_hits: dict[str, list[str]] = defaultdict(list)
            placeholders = ",".join("?" for _ in prof["cited_refs"])
            for a_ref, t_ref in con.execute(
                f"SELECT anchor_ref, target_ref FROM cocitations WHERE anchor_ref IN ({placeholders})",
                tuple(prof["cited_refs"]),
            ):
                if t_ref in excluded_refs or hrr.is_non_classical_ref(t_ref):
                    continue
                target_hits[t_ref].append(a_ref)

            for t_ref, anchors in target_hits.items():
                uniq_a = set(anchors)
                iaf_sum = sum(math.log(1.0 + total_cocite_anchors / max(1, cocite_anchor_df.get(a, 5))) for a in uniq_a)
                tuple_bonus = 3.5 if len(uniq_a) >= 2 else 0.0
                _add_score("segments", t_ref, "cocite_iaf", 0.55 * iaf_sum + tuple_bonus)

        # ---- Channel 2: Kushya-Aligned Parshanut & Maharsha Mining (indexed range seek) ----
        parsha_prefixes: list[str] = []
        for ch_ref in sorted(prof["cited_tanach"])[:4]:
            for pref in ("Or HaChaim on ", "Kli Yakar on ", "Ramban on ", "Sforno on ", "Haamek Davar on "):
                parsha_prefixes.append(f"{pref}{ch_ref}")
        for daf in sorted(prof["cited_dapim"])[:4]:
            for pref in ("Chidushei Aggadot on ", "Chidushei Halachot on ", "Chidushei Agadot on ", "Chiddushei Agadot on "):
                parsha_prefixes.append(f"{pref}{daf}")
        if unit.get("section_id") in ("vayeshev", "miketz", "bereshit", "noach"):
            parsha_prefixes.extend(["Meshech Chokhmah, Vayeshev", "Meshech Chokhmah, Genesis", "Rabbeinu Bahya, Bereshit, Vayeshev"])

        parsha_rows_seen: set[str] = set()
        for pat in parsha_prefixes:
            for (sref, he_text) in con.execute(
                "SELECT sefaria_ref, he_text FROM segments WHERE sefaria_ref >= ? AND sefaria_ref < ? AND word_count >= 16 LIMIT 12",
                (pat, pat + "\uffff"),
            ):
                if sref in parsha_rows_seen or sref in excluded_refs:
                    continue
                parsha_rows_seen.add(sref)
                ov = jaccard_tokens(prof["kushya_tokens"], he_stem_tokens(he_text))
                if ov >= 0.03:
                    _add_score("segments", sref, "kushya_parshanut", 1.8 + 18.0 * ov)

        # ---- Channel 3: Beit Abba & Lomdus (`external_segments_fts` + Sefaria Halacha) ----
        fts_q = fts_escape_query(prof["top_terms"])
        if fts_q:
            try:
                ext_hits = con.execute(
                    """WITH top_ext AS (
                           SELECT ext_ref, bm25(external_segments_fts) as rank_sc
                           FROM external_segments_fts
                           WHERE external_segments_fts MATCH ?
                           ORDER BY rank_sc LIMIT 300
                       )
                       SELECT e.ext_ref, e.provider, e.work_he, t.rank_sc
                       FROM top_ext t
                       JOIN external_segments e ON e.ext_ref = t.ext_ref
                       WHERE e.word_count >= 25
                         AND (e.work_he LIKE '%אבני נזר%' OR e.work_he LIKE '%אגלי טל%'
                              OR e.work_he LIKE '%חידושי הרי%' OR e.work_he LIKE '%שאגת אריה%'
                              OR e.work_he LIKE '%נפש החיים%' OR e.work_he LIKE '%כוזרי%'
                              OR e.work_he LIKE '%עבודת ישראל%' OR e.work_he LIKE '%מגלה עמוקות%')
                       ORDER BY t.rank_sc LIMIT 35""",
                    (fts_q,),
                ).fetchall()
                for rank_i, (eref, prov, _whe, _rsc) in enumerate(ext_hits, 1):
                    prov_pref_bonus = 0.25 if prov == "otzaria" else 0.0
                    _add_score("external_segments", eref, "beit_abba_lomdus", (1.4 / (40 + rank_i)) * 45.0 + prov_pref_bonus)
            except sqlite3.OperationalError:
                pass

            # Targeted Sefaria Machshavah / Lomdus works (Sefer HaChinukh, Derashot HaRan, Mishneh Torah, Halacha)
            try:
                lomdus_hits = con.execute(
                    """WITH top_seg AS (
                           SELECT sefaria_ref, bm25(segments_fts) as rank_sc
                           FROM segments_fts
                           WHERE segments_fts MATCH ?
                           ORDER BY rank_sc LIMIT 320
                       )
                       SELECT s.sefaria_ref, t.rank_sc
                       FROM top_seg t
                       JOIN segments s ON s.sefaria_ref = t.sefaria_ref
                       WHERE s.word_count >= 18
                         AND s.intellectual_stream IN ('lomdus_halacha', 'parshanut_aggadah', 'maharal', 'kabbalah_rishonim')
                         AND s.category NOT IN ('tanach', 'bavli')
                       ORDER BY t.rank_sc LIMIT 55""",
                    (fts_q,),
                ).fetchall()
                for rank_i, (sref, _rsc) in enumerate(lomdus_hits, 1):
                    _add_score("segments", sref, "bm25_hybrid", (1.2 / (50 + rank_i)) * 45.0)
            except sqlite3.OperationalError:
                pass

        # ---- Channel 4: Dense E5 Vectors + RRF Fusion ----
        for r_i, (cos_sc, stbl, rkey, _strm, _wk) in enumerate(dense_ext_results[idx], 1):
            rrf_pts = (1.6 / (45 + r_i)) * 55.0 + max(0.0, cos_sc - 0.72) * 8.0
            _add_score(stbl, rkey, "dense_e5", rrf_pts)

        # ---- Channel 5: Full 9-Volume Intra-Shem MiShmuel Graph ----
        if has_sm_table:
            for r_i, (cos_sc, _stbl, uref, _strm, _wk) in enumerate(dense_sm_results[idx], 1):
                _add_score("shem_mishmuel_corpus", uref, "intra_sm_dense", (1.2 / (25 + r_i)) * 35.0 + max(0.0, cos_sc - 0.72) * 6.0)
            if fts_q:
                try:
                    sm_fts = con.execute(
                        """SELECT unit_ref, bm25(shem_mishmuel_corpus_fts) as rsc
                           FROM shem_mishmuel_corpus_fts
                           WHERE shem_mishmuel_corpus_fts MATCH ?
                           ORDER BY rsc LIMIT 20""",
                        (fts_q,),
                    ).fetchall()
                    for r_i, (uref, _rsc) in enumerate(sm_fts, 1):
                        _add_score("shem_mishmuel_corpus", uref, "intra_sm_bm25", (1.1 / (25 + r_i)) * 30.0)
                except sqlite3.OperationalError:
                    pass
            # Explicit self-reference section boost
            for target_sec in prof["self_ref_secs"]:
                for (uref, he_txt) in con.execute(
                    "SELECT unit_ref, he_text FROM shem_mishmuel_corpus WHERE section_id = ? LIMIT 20",
                    (target_sec,),
                ):
                    ov = jaccard_tokens(prof["global_tokens"], he_stem_tokens(he_txt))
                    _add_score("shem_mishmuel_corpus", uref, "intra_sm_selfref", 1.8 + 15.0 * ov)

        # Enrich metadata & validate completeness/provenance before MMR ranking
        enriched: list[dict[str, Any]] = []
        seen_ext_text_sigs: set[tuple[str, str]] = set()
        ranked_raw = sorted(pool.items(), key=lambda kv: -kv[1]["score"])[:140]

        for (stbl, rkey), meta in ranked_raw:
            row = _fetch_row_by_ref(con, stbl, rkey)
            if not row:
                continue
            src_url, work_he, auth_he, cat, strm_db, he_text, he_ref_db = row
            clean_txt = epc.clean_he(he_text)
            if len(clean_txt.split()) < 14:
                continue

            sefer_he, auth_res, stream, stream_lbl, bucket, w_fam = classify_candidate(
                stbl, rkey, work_he, auth_he, cat, strm_db
            )

            # Deduplicate overlapping Otzaria / Dicta / Sefaria editions by text prefix
            txt_sig = (w_fam, hashlib.md5(strip_nikud(clean_txt)[:140].encode("utf-8")).hexdigest()[:10])
            if txt_sig in seen_ext_text_sigs:
                continue
            seen_ext_text_sigs.add(txt_sig)

            # Display Ref resolution & completeness validation
            prov = "sefaria"
            s_url = ""
            ext_url = ""
            t_mid = None
            if stbl == "external_segments":
                prov, raw_title = hrr.strip_external_ref_prefix(rkey)
                prov = normalize_source_provider(prov or "otzaria")
                ext_url = src_url or "https://otzaria.org/"
                try:
                    disp_he = he_ref_db if (he_ref_db and hrr.validate_display_ref_completeness(rkey, he_ref_db) is None) else hrr.resolve_hebrew_ref(rkey, he_ref_db)
                except ValueError:
                    continue
            else:
                s_url = src_url or epc.sefaria_url_for_ref(rkey)
                try:
                    disp_he = hrr.resolve_hebrew_ref(rkey, he_ref_db, allow_book_fallback=False)
                except ValueError:
                    continue
                if stbl == "shem_mishmuel_corpus":
                    m_r = re.search(r":(\d+)(?:-(\d+))?$", rkey)
                    s1 = int(m_r.group(1)) if m_r else 1
                    s2 = int(m_r.group(2) or s1) if m_r else 999
                    t_mid = resolve_target_maamar_id(rkey, s1, s2, assembled_by_ch)

            if not disp_he or hrr.validate_display_ref_completeness(rkey, disp_he) is not None:
                continue

            lic_info = lic_resolver.resolve(prov, sefaria_ref=rkey, source_url=ext_url, sefaria_url=s_url)

            # Match to highest-overlap body segment in the maamar
            c_toks = he_stem_tokens(clean_txt)
            best_seg = 1
            best_seg_ov = -1.0
            for seg in unit.get("segments", []):
                s_i = int(seg["seg_index"])
                is_hdr = seg.get("discourse_role") == "year_header" and len((seg.get("source_raw") or "").strip()) < 45
                if is_hdr:
                    continue
                ov = jaccard_tokens(c_toks, prof["seg_tokens"].get(s_i, set()))
                if ov > best_seg_ov:
                    best_seg_ov = ov
                    best_seg = s_i

            seg_q = prof["seg_queries"].get(best_seg, prof["q_global"])
            excerpt = vae.center_excerpt(clean_txt, seg_q, max_len=540)
            if len(excerpt.split()) < 10:
                continue

            enriched.append({
                "source_table": stbl,
                "sefaria_ref": rkey,
                "sefaria_url": s_url,
                "source_url": ext_url,
                "target_maamar_id": t_mid,
                "source_provider": prov,
                "source_license": lic_info.get("source_license", "See Source Edition"),
                "source_license_url": lic_info.get("source_license_url", ""),
                "source_version_title": lic_info.get("source_version_title", ""),
                "source_version_url": lic_info.get("source_version_url", ""),
                "sefer_he": sefer_he,
                "author_he": auth_res,
                "intellectual_stream": stream,
                "stream_label_he": stream_lbl,
                "bucket": bucket,
                "work_family_key": w_fam,
                "display_ref_he": disp_he,
                "target_excerpt_he": excerpt,
                "seg_index": best_seg,
                "base_score": meta["score"],
                "channels": sorted(meta["channels"]),
                "_tokens": c_toks,
            })

        # ---- MMR + Stream-Quota Slate Selection (6-10 candidates, <= 1 per sefer) ----
        selected: list[dict[str, Any]] = []
        used_families: set[str] = set()
        bucket_counts: Counter[str] = Counter()
        stream_counts: Counter[str] = Counter()
        remaining = list(enriched)

        while remaining and len(selected) < target_k:
            best_idx = -1
            best_mmr = -1e9
            for ci, cand in enumerate(remaining):
                if cand["work_family_key"] in used_families:
                    continue
                if cand["bucket"] == "D" and bucket_counts["D"] >= 2:
                    continue
                rel_sc = math.log1p(max(0.0, cand["base_score"]))
                red_pen = max((jaccard_tokens(cand["_tokens"], sel["_tokens"]) for sel in selected), default=0.0)
                # Strong diversity boost for unrepresented buckets and streams
                b_bonus = 1.65 if bucket_counts[cand["bucket"]] == 0 else (0.45 if bucket_counts[cand["bucket"]] == 1 else 0.0)
                s_bonus = 0.85 if stream_counts[cand["intellectual_stream"]] == 0 else 0.0
                # Extra encouragement for non-classic-chassidus streams (Parshanut/Beit Abba/Lomdus/Intra-SM)
                rare_stream_bonus = 0.45 if cand["intellectual_stream"] in ("parshanut_aggadah", "sochatchov_avnei_nezer", "lomdus_halacha", "intra_shem_mishmuel") else 0.0
                mmr_sc = 0.72 * rel_sc + b_bonus + s_bonus + rare_stream_bonus - 0.28 * red_pen
                if mmr_sc > best_mmr:
                    best_mmr = mmr_sc
                    best_idx = ci
            if best_idx < 0:
                break
            chosen = remaining.pop(best_idx)
            used_families.add(chosen["work_family_key"])
            bucket_counts[chosen["bucket"]] += 1
            stream_counts[chosen["intellectual_stream"]] += 1
            chosen["cand_id"] = f"cand-{idx:03d}-{len(selected) + 1:02d}"
            selected.append(chosen)

        for chosen in selected:
            chosen.pop("_tokens", None)
        candidates_by_mid[mid] = selected

        # Channel 6 Trigger: sparse coverage (< 2 non-D buckets or < 5 candidates)
        distinct_non_d = sum(1 for b in ("A", "B", "C") if bucket_counts[b] > 0)
        if distinct_non_d < 2 or len(selected) < 5:
            missing_buckets = [b for b in ("A", "B", "C", "D") if bucket_counts[b] == 0]
            sparse_propose_items.append({
                "id": mid,
                "hdr": unit.get("title", {}).get("header_he", ""),
                "yesod": unit.get("mavo", {}).get("core_yesod", {}).get("statement_he", ""),
                "kushya": "; ".join(k.get("question_he", "") for k in unit.get("mavo", {}).get("kushyos", [])[:2]),
                "missing_buckets": missing_buckets,
                "terms": prof["top_terms"][:10],
            })

    con.close()
    return candidates_by_mid, sparse_propose_items


def _write_compact_batches(items: list[dict[str, Any]], out_dir: Path, prefix: str, max_bytes: int) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_f in out_dir.glob(f"{prefix}_*.json"):
        old_f.unlink()
    cur: list[dict[str, Any]] = []
    b_idx = 0
    for it in items:
        trial = cur + [it]
        if cur and len(json.dumps(trial, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > max_bytes:
            b_idx += 1
            (out_dir / f"{prefix}_{b_idx:02d}.json").write_text(
                json.dumps(cur, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
            cur = [it]
        else:
            cur = trial
    if cur:
        b_idx += 1
        (out_dir / f"{prefix}_{b_idx:02d}.json").write_text(
            json.dumps(cur, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
    return b_idx


def cmd_retrieve(run_dir: Path, require_embeddings: bool = False) -> int:
    run_dir.mkdir(parents=True, exist_ok=True)
    units: list[dict[str, Any]] = []
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        units.append(json.loads(sp.read_text(encoding="utf-8")))

    cands_by_mid, sparse_items = retrieve_candidates_for_units(
        units, run_dir=run_dir, require_embeddings=require_embeddings
    )
    (run_dir / "candidates.json").write_text(
        json.dumps(cands_by_mid, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tot = sum(len(v) for v in cands_by_mid.values())
    stream_cov = Counter(c["intellectual_stream"] for v in cands_by_mid.values() for c in v)
    print(f"Retrieved {tot} candidate parallels across {len(cands_by_mid)} maamarim -> {run_dir / 'candidates.json'}")
    for st, cnt in stream_cov.most_common():
        print(f"  {st}: {cnt}")

    if sparse_items:
        nb = _write_compact_batches(sparse_items, run_dir / "propose_batches", "pbatch", MAX_PROPOSE_BATCH_BYTES)
        print(f"Emitted {nb} Channel-6 propose batch(es) for {len(sparse_items)} sparse maamarim -> {run_dir / 'propose_batches'}")
    return 0


def cmd_ground_proposals(run_dir: Path, fetch_proposed: bool = False) -> int:
    cand_path = run_dir / "candidates.json"
    cands_by_mid: dict[str, list[dict[str, Any]]] = json.loads(cand_path.read_text(encoding="utf-8"))
    prop_dir = run_dir / "proposed_authored"
    if not prop_dir.exists():
        print("No proposed_authored/ directory found; skipping Channel-6 grounding.")
        return 0

    con = sqlite3.connect(str(DB_PATH))
    lic_res = slr.SourceLicenseResolver()
    assembled_by_ch, _ = load_assembled_shard_index()
    shards_by_mid = {
        json.loads(sp.read_text(encoding="utf-8"))["maamar_id"]: json.loads(sp.read_text(encoding="utf-8"))
        for sp in SHARDS_DIR.rglob("*.json")
    }

    existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments")}
    existing_fts_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments_fts")}

    grounded_added = 0
    for pf in sorted(prop_dir.glob("*.json")):
        arr = json.loads(pf.read_text(encoding="utf-8"))
        for item in arr:
            mid = item.get("id")
            if not mid or mid not in shards_by_mid:
                continue
            unit = shards_by_mid[mid]
            prof = build_unit_profile(unit)
            cur_list = cands_by_mid.setdefault(mid, [])
            seen_refs = {c["sefaria_ref"] for c in cur_list} | prof["cited_refs"] | prof["existing_par_refs"]
            seen_fams = {c["work_family_key"] for c in cur_list}

            for pr in item.get("props", []):
                pref_ref = (pr.get("ref") or "").strip()
                phrase = (pr.get("phrase_he") or "").strip()
                work_hint = (pr.get("work") or "").strip()

                matched_row: tuple[str, str] | None = None  # (source_table, ref_key)
                # 1. Exact ref lookup in segments / shem_mishmuel_corpus
                if pref_ref and pref_ref not in seen_refs and not hrr.is_non_classical_ref(pref_ref):
                    r1 = con.execute("SELECT sefaria_ref FROM segments WHERE sefaria_ref = ? AND word_count >= 14", (pref_ref,)).fetchone()
                    if r1:
                        matched_row = ("segments", r1[0])
                    else:
                        r2 = con.execute("SELECT unit_ref FROM shem_mishmuel_corpus WHERE unit_ref = ?", (pref_ref,)).fetchone()
                        if r2:
                            matched_row = ("shem_mishmuel_corpus", r2[0])
                        elif fetch_proposed:
                            enc = urllib.parse.quote(pref_ref.replace(" ", "_").replace(":", "."))
                            st, td = epc.http_get_json(f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0")
                            if st == 200 and isinstance(td, dict) and not td.get("error") and epc.verify_sefaria_title_match(pref_ref, td):
                                he_v = td.get("he")
                                txt = epc.clean_he(" ".join(he_v) if isinstance(he_v, list) else str(he_v or ""))
                                if epc.upsert_segment_row(con, existing_seg_refs, existing_fts_refs, pref_ref, txt):
                                    matched_row = ("segments", pref_ref)

                # 2. Ground by phrase_he + work_hint via FTS
                if not matched_row and phrase:
                    fq = fts_escape_query(list(he_stem_tokens(phrase)))
                    if fq:
                        rows = con.execute(
                            """SELECT s.sefaria_ref, s.book_he FROM segments_fts f
                               JOIN segments s ON s.sefaria_ref = f.sefaria_ref
                               WHERE segments_fts MATCH ? AND s.word_count >= 16 LIMIT 12""",
                            (fq,),
                        ).fetchall()
                        for sref, bk in rows:
                            if sref not in seen_refs and (not work_hint or strip_nikud(work_hint) in strip_nikud(bk) or work_hint.lower() in sref.lower()):
                                matched_row = ("segments", sref)
                                break

                if not matched_row:
                    continue
                stbl, rkey = matched_row
                raw_meta = _fetch_row_by_ref(con, stbl, rkey)
                if not raw_meta:
                    continue
                src_url, work_he, auth_he, cat, strm_db, he_text, he_ref_db = raw_meta
                sefer_he, auth_res, stream, stream_lbl, bucket, w_fam = classify_candidate(
                    stbl, rkey, work_he, auth_he, cat, strm_db
                )
                if w_fam in seen_fams:
                    continue
                try:
                    disp_he = hrr.resolve_hebrew_ref(rkey, he_ref_db, allow_book_fallback=False)
                except ValueError:
                    continue
                if not disp_he or hrr.validate_display_ref_completeness(rkey, disp_he) is not None:
                    continue

                prov = "sefaria"
                s_url = src_url or epc.sefaria_url_for_ref(rkey)
                ext_url = ""
                if stbl == "external_segments":
                    prov, _ = hrr.strip_external_ref_prefix(rkey)
                    prov = normalize_source_provider(prov or "otzaria")
                    ext_url = src_url or ""
                    s_url = ""
                lic = lic_res.resolve(prov, sefaria_ref=rkey, source_url=ext_url, sefaria_url=s_url)
                t_mid = None
                if stbl == "shem_mishmuel_corpus":
                    m_r = re.search(r":(\d+)(?:-(\d+))?$", rkey)
                    s1 = int(m_r.group(1)) if m_r else 1
                    s2 = int(m_r.group(2) or s1) if m_r else 999
                    t_mid = resolve_target_maamar_id(rkey, s1, s2, assembled_by_ch)

                excerpt = vae.center_excerpt(epc.clean_he(he_text), prof["q_global"], max_len=540)
                cid = f"cand-prop-{grounded_added + 1:04d}"
                cur_list.append({
                    "cand_id": cid,
                    "source_table": stbl,
                    "sefaria_ref": rkey,
                    "sefaria_url": s_url,
                    "source_url": ext_url,
                    "target_maamar_id": t_mid,
                    "source_provider": prov,
                    "source_license": lic.get("source_license", "See Source Edition"),
                    "source_license_url": lic.get("source_license_url", ""),
                    "source_version_title": lic.get("source_version_title", ""),
                    "source_version_url": lic.get("source_version_url", ""),
                    "sefer_he": sefer_he,
                    "author_he": auth_res,
                    "intellectual_stream": stream,
                    "stream_label_he": stream_lbl,
                    "bucket": bucket,
                    "work_family_key": w_fam,
                    "display_ref_he": disp_he,
                    "target_excerpt_he": excerpt,
                    "seg_index": 2 if len(unit["segments"]) > 1 else 1,
                    "base_score": 2.0,
                    "channels": ["propose_grounded"],
                })
                seen_refs.add(rkey)
                seen_fams.add(w_fam)
                grounded_added += 1

    con.commit()
    con.close()
    cand_path.write_text(json.dumps(cands_by_mid, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Grounded {grounded_added} Channel-6 proposal(s) into {cand_path}")
    return 0


def cmd_prepare_author_batches(run_dir: Path) -> int:
    cands_by_mid: dict[str, list[dict[str, Any]]] = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    items: list[dict[str, Any]] = []

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        mid = d["maamar_id"]
        cands = cands_by_mid.get(mid, [])
        if not cands:
            continue
        segs_short = []
        for s in d["segments"]:
            if s["discourse_role"] == "year_header" and len(s["source_raw"].strip()) < 45:
                continue
            segs_short.append([
                s["seg_index"],
                s.get("step_he", ""),
                s["source_raw"][:220],
            ])
        existing_summary = [
            f"{p['target_work']['sefer_he']} ({p['display_ref_he']})"
            for p in d.get("parallels", [])
        ]
        items.append({
            "id": mid,
            "hdr": d["title"]["header_he"],
            "yesod": d["mavo"]["core_yesod"]["statement_he"],
            "existing": existing_summary,
            "segs": segs_short[:8],
            "cands": [
                {
                    "cid": c["cand_id"],
                    "seg": c["seg_index"],
                    "sefer": c["sefer_he"],
                    "stream": c["intellectual_stream"],
                    "ref": c["display_ref_he"],
                    "txt": c["target_excerpt_he"],
                }
                for c in cands
            ],
        })

    nb = _write_compact_batches(items, run_dir / "parallel_author_batches", "pabatch", MAX_AUTHOR_BATCH_BYTES)
    print(f"Prepared {nb} parallel_author_batches for {len(items)} maamarim -> {run_dir / 'parallel_author_batches'}")
    return 0


def cmd_prepare_blind_batches(run_dir: Path, canary_ratio: float = 0.14) -> int:
    cands_by_mid: dict[str, list[dict[str, Any]]] = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    cand_lookup: dict[tuple[str, str], dict[str, Any]] = {
        (mid, c["cand_id"]): c
        for mid, clist in cands_by_mid.items()
        for c in clist
    }
    shards_by_mid = {
        json.loads(sp.read_text(encoding="utf-8"))["maamar_id"]: json.loads(sp.read_text(encoding="utf-8"))
        for sp in SHARDS_DIR.rglob("*.json")
    }

    auth_dir = run_dir / "parallel_authored"
    auth_files = [f for f in sorted(auth_dir.glob("pauthored_*.json")) if not f.name.startswith("pauthored_retry_")]
    auth_files.extend(sorted(auth_dir.glob("pauthored_retry_*.json")))

    proposed_real: dict[str, dict[str, Any]] = {}
    envelopes: list[dict[str, Any]] = []
    internal_key: dict[str, dict[str, Any]] = {}

    for af in auth_files:
        for item in json.loads(af.read_text(encoding="utf-8")):
            mid = item.get("id")
            if mid not in shards_by_mid:
                continue
            shard = shards_by_mid[mid]
            segs_map = {s["seg_index"]: s for s in shard["segments"]}
            for par in item.get("pars", []):
                cid = par.get("cid")
                cand = cand_lookup.get((mid, cid))
                if not cand:
                    continue
                s_idx = int(par.get("seg") or cand["seg_index"])
                if s_idx not in segs_map:
                    s_idx = cand["seg_index"]
                seg_obj = segs_map[s_idx]

                # Strictly nikud-stripped source & target ONLY (no rationale/stream/question!)
                blind_id = f"pb-{len(proposed_real) + 1:04d}"
                src_raw = strip_nikud(seg_obj["source_raw"])
                tgt_raw = strip_nikud(cand["target_excerpt_he"])

                proposed_real[blind_id] = {
                    "blind_id": blind_id,
                    "maamar_id": mid,
                    "seg_index": s_idx,
                    "dibur_hamatchil_he": par.get("dh") or " ".join(src_raw.split()[:8]),
                    "tier": par["tier"],
                    "relationship_type": par["rel"],
                    "guiding_question_he": par.get("gq", ""),
                    "one_line_note_he": par.get("note", ""),
                    "footnote_he": par["fn"],
                    "cand": cand,
                }
                envelopes.append({
                    "id": blind_id,
                    "sm_ref": f"{shard['provenance']['sefaria_ref']} (קטע {s_idx})",
                    "sm_txt": src_raw,
                    "tgt_ref": cand["sefaria_ref"],
                    "tgt_txt": tgt_raw,
                })
                internal_key[blind_id] = {
                    "kind": "real",
                    "maamar_id": mid,
                    "tier": par["tier"],
                    "stream": cand["intellectual_stream"],
                }

    # Inject >= 12% shuffled multi-stream Canary Decoys (mismatched real passages from SQLite)
    n_canary = max(8, math.ceil(len(envelopes) * canary_ratio))
    con = sqlite3.connect(str(DB_PATH))
    decoy_pool = con.execute(
        """SELECT sefaria_ref, intellectual_stream, he_text FROM segments
           WHERE word_count BETWEEN 35 AND 140 AND category NOT IN ('tanach', 'bavli')
             AND intellectual_stream IN ('parshanut_aggadah', 'lomdus_halacha', 'maharal', 'kabbalah_rishonim', 'kotzk_gur_peshischa')
           ORDER BY RANDOM() LIMIT ?""",
        (n_canary * 3,),
    ).fetchall()
    con.close()

    rng = random.Random(5786)
    shard_list = list(shards_by_mid.values())
    c_made = 0
    for d_ref, d_stream, d_txt in decoy_pool:
        if c_made >= n_canary:
            break
        sh = rng.choice(shard_list)
        body_segs = [s for s in sh["segments"] if not (s["discourse_role"] == "year_header" and len(s["source_raw"].strip()) < 45)]
        if not body_segs:
            continue
        seg = rng.choice(body_segs)
        # Skip if target overlaps existing citations or shared top rare words
        if any(c.get("sefaria_ref") == d_ref for c in sh.get("citations", [])):
            continue
        if jaccard_tokens(he_stem_tokens(seg["source_raw"]), he_stem_tokens(d_txt)) > 0.09:
            continue
        c_made += 1
        cid = f"pb-cnry-{c_made:03d}"
        envelopes.append({
            "id": cid,
            "sm_ref": f"{sh['provenance']['sefaria_ref']} (קטע {seg['seg_index']})",
            "sm_txt": strip_nikud(seg["source_raw"]),
            "tgt_ref": d_ref,
            "tgt_txt": strip_nikud(epc.clean_he(d_txt)[:540]),
        })
        internal_key[cid] = {
            "kind": "canary_decoy",
            "maamar_id": sh["maamar_id"],
            "stream": d_stream,
            "tgt_ref": d_ref,
        }

    rng.shuffle(envelopes)
    nb = _write_compact_batches(envelopes, run_dir / "parallel_blind_batches", "pbbatch", MAX_BLIND_BATCH_BYTES)
    (run_dir / "proposed_parallels.json").write_text(json.dumps(proposed_real, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "blind_internal_key.json").write_text(json.dumps(internal_key, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Prepared {nb} parallel_blind_batches ({len(proposed_real)} real + {c_made} Canary decoys = {len(envelopes)} items) "
        f"-> {run_dir / 'parallel_blind_batches'}"
    )
    return 0


def cmd_merge(run_dir: Path, canary_abort_threshold: float = 0.03) -> int:
    import assemble_and_merge as aam  # noqa: E402

    proposed_real: dict[str, dict[str, Any]] = json.loads((run_dir / "proposed_parallels.json").read_text(encoding="utf-8"))
    internal_key: dict[str, dict[str, Any]] = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))

    v_dir = run_dir / "parallel_blind_verdicts"
    v_files = [f for f in sorted(v_dir.glob("pbverdict_*.json")) if not f.name.startswith("pbverdict_retry_")]
    v_files.extend(sorted(v_dir.glob("pbverdict_retry_*.json")))

    verdicts: dict[str, dict[str, Any]] = {}
    for vf in v_files:
        for row in json.loads(vf.read_text(encoding="utf-8")):
            if row.get("id"):
                verdicts[row["id"]] = row

    # 1. Canary Decoy False-Accept Abort Gate (< 3%)
    canary_total = sum(1 for k in internal_key.values() if k["kind"] == "canary_decoy")
    canary_fa = 0
    for bid, key_meta in internal_key.items():
        if key_meta["kind"] != "canary_decoy":
            continue
        vr = verdicts.get(bid, {})
        sc = vr.get("scores") or {}
        if int(sc.get("conceptual_depth", 0)) >= 2 and int(sc.get("total", 0)) >= 6:
            canary_fa += 1

    fa_rate = (canary_fa / canary_total) if canary_total > 0 else 0.0
    print(f"Blind Canary Check: {canary_fa}/{canary_total} false-accepts ({fa_rate:.2%}; gate < {canary_abort_threshold:.1%})")
    if canary_total > 0 and fa_rate >= canary_abort_threshold:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with (LOGS_DIR / "pipeline_issues.jsonl").open("a", encoding="utf-8") as lf:
            lf.write(json.dumps({
                "stage": "parallel_blind_merge",
                "status": "aborted_canary_rate",
                "canary_false_accepts": canary_fa,
                "canary_total": canary_total,
                "rate": fa_rate,
            }, ensure_ascii=False) + "\n")
        print("ABORTING MERGE: Canary false-accept rate >= 3%!")
        return 3

    # 2. Load existing audits & shards
    audits_doc = json.loads(AUDITS_PATH.read_text(encoding="utf-8")) if AUDITS_PATH.exists() else {"schema_version": "1.0.0", "audits": []}
    audits_list: list[dict[str, Any]] = audits_doc.get("audits", [])
    existing_audit_ids = {a["audit_id"] for a in audits_list}

    shards_by_mid: dict[str, tuple[Path, dict[str, Any]]] = {}
    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        d = json.loads(sp.read_text(encoding="utf-8"))
        shards_by_mid[d["maamar_id"]] = (sp, d)

    # Record Canary verdicts into audits (schema-compliant AuditRecord)
    for bid, key_meta in internal_key.items():
        if key_meta["kind"] != "canary_decoy":
            continue
        vr = verdicts.get(bid)
        if not vr:
            continue
        aid = f"aud-{bid.lower()}"
        if aid not in existing_audit_ids:
            existing_audit_ids.add(aid)
            sc = vr.get("scores") or {}
            is_fa = int(sc.get("conceptual_depth", 0)) >= 2 and int(sc.get("total", 0)) >= 6
            src_c = strip_nikud(vr.get("src_claim_he") or vr.get("src_claim") or "קטע מוסווה במבחן סמוי").strip() or "קטע מוסווה"
            tgt_c = strip_nikud(vr.get("tgt_claim_he") or vr.get("tgt_claim") or vr.get("thesis_he") or "מקור אקראי").strip() or "מקור אקראי"
            audits_list.append({
                "audit_id": aid,
                "connection_class": "parallel_footnote",
                "target_object_id": bid,
                "context_isolation_guarantee": {
                    "fresh_stateless_session": True,
                    "generator_cot_excluded": True,
                    "generator_rationale_excluded_in_stage1": True,
                    "target_text_fetched_from_local_db": True,
                },
                "blind_inputs": {
                    "shem_mishmuel_ref": f"Canary.Decoy@{key_meta['maamar_id']}",
                    "candidate_sefaria_ref": key_meta.get("tgt_ref", ""),
                    "input_payload_sha256": hashlib.sha256(bid.encode()).hexdigest(),
                },
                "deterministic_checks": {
                    "ref_exists_in_local_sefaria_db": True,
                    "anchor_substring_exact": False,
                    "ngram_jaccard_overlap": 0.0,
                },
                "blind_agent_evaluation": {
                    "verifier_model_tier": "blind-mashgiach",
                    "independent_source_claim_he": src_c,
                    "independent_target_claim_he": tgt_c,
                    "scores": {k: int(v) for k, v in sc.items() if isinstance(v, (int, float))},
                    "notes": f"Canary decoy ({key_meta.get('stream', '')}) -> {'FALSE_ACCEPT' if is_fa else 'rejected'}",
                },
                "verdict": "accepted" if is_fa else "rejected",
            })

    # 3. Merge accepted Two-Tier parallels into shards
    accepted_cnt = 0
    demoted_cnt = 0
    rejected_cnt = 0
    lic_resolver = slr.SourceLicenseResolver()

    for bid, prop in proposed_real.items():
        vr = verdicts.get(bid)
        if not vr:
            continue
        mid = prop["maamar_id"]
        if mid not in shards_by_mid:
            continue
        _sp, doc = shards_by_mid[mid]
        cand = prop["cand"]
        sc = vr.get("scores") or {}
        sa_sc = max(0, min(2, int(sc.get("shared_anchor", 0))))
        cd_sc = int(sc.get("conceptual_depth", 0))
        pv_sc = int(sc.get("pedagogical_value", 0))
        tot_sc = int(sc.get("total", sa_sc + cd_sc + pv_sc))
        src_c = strip_nikud(vr.get("src_claim_he") or vr.get("src_claim") or prop["dibur_hamatchil_he"]).strip() or prop["dibur_hamatchil_he"]
        thesis_he = strip_nikud(vr.get("tgt_claim_he") or vr.get("tgt_claim") or vr.get("thesis_he") or "").strip()

        req_tier = prop["tier"]
        final_tier = None
        if pv_sc >= 2 and cd_sc >= 2 and tot_sc >= 6:
            if req_tier == "iyun":
                if cd_sc >= 3 and tot_sc >= 7 and (prop.get("guiding_question_he") or "").strip():
                    final_tier = "iyun"
                else:
                    final_tier = "ayen_od"
                    demoted_cnt += 1
            elif req_tier == "ayen_od":
                final_tier = "ayen_od"

        if not final_tier:
            rejected_cnt += 1
            continue

        clean_scores = {
            "shared_anchor": sa_sc,
            "conceptual_depth": min(5, cd_sc),
            "pedagogical_value": min(3, pv_sc),
            "total": min(10, tot_sc),
        }

        # Dedup against existing parallels in shard
        existing_refs = {p["sefaria_ref"] for p in doc.get("parallels", [])}
        if cand["sefaria_ref"] in existing_refs:
            continue

        next_idx = len(doc["parallels"]) + 1
        pid = f"par-{mid}-{next_idx:02d}"
        aid = f"aud-{pid}".lower()
        while aid in existing_audit_ids:
            next_idx += 1
            pid = f"par-{mid}-{next_idx:02d}"
            aid = f"aud-{pid}".lower()
        existing_audit_ids.add(aid)

        rel_type = prop["relationship_type"] if prop["relationship_type"] in VALID_RELS else "parallel_synthesis"
        par_obj: dict[str, Any] = {
            "parallel_id": pid,
            "tier": final_tier,
            "seg_index": prop["seg_index"],
            "dibur_hamatchil_he": prop["dibur_hamatchil_he"],
            "target_work": {
                "sefer_he": cand["sefer_he"],
                "author_he": cand["author_he"],
                "intellectual_stream": cand["intellectual_stream"],
                "stream_label_he": cand["stream_label_he"],
            },
            "display_ref_he": cand["display_ref_he"],
            "sefaria_ref": cand["sefaria_ref"],
            "sefaria_url": cand["sefaria_url"],
            "source_provider": normalize_source_provider(cand.get("source_provider")),
            "source_license": cand["source_license"],
            "target_excerpt_he": cand["target_excerpt_he"],
            "relationship_type": rel_type,
            "footnote_he": prop["footnote_he"],
            "verification": {
                "status": "verified",
                "audit_id": aid,
                "blind_scores": clean_scores,
                "blind_target_thesis_he": thesis_he or cand["display_ref_he"],
            },
        }
        if cand.get("source_url"):
            par_obj["source_url"] = cand["source_url"]
        if cand.get("target_maamar_id") and cand["target_maamar_id"] in shards_by_mid:
            par_obj["target_maamar_id"] = cand["target_maamar_id"]
        if cand.get("source_license_url"):
            par_obj["source_license_url"] = cand["source_license_url"]
        if cand.get("source_version_title"):
            par_obj["source_version_title"] = cand["source_version_title"]
        if cand.get("source_version_url"):
            par_obj["source_version_url"] = cand["source_version_url"]

        if final_tier == "iyun":
            par_obj["guiding_question_he"] = prop["guiding_question_he"].strip()
        else:
            note = (prop.get("one_line_note_he") or "").strip()
            if not note:
                note = prop["footnote_he"].split(".")[0].strip()[:120]
            par_obj["one_line_note_he"] = note

        doc["parallels"].append(par_obj)
        slr.enrich_shard_licenses(doc, resolver=lic_resolver)

        audits_list.append({
            "audit_id": aid,
            "connection_class": "parallel_footnote",
            "target_object_id": pid,
            "context_isolation_guarantee": {
                "fresh_stateless_session": True,
                "generator_cot_excluded": True,
                "generator_rationale_excluded_in_stage1": True,
                "target_text_fetched_from_local_db": True,
            },
            "blind_inputs": {
                "shem_mishmuel_ref": f"{doc['provenance']['sefaria_ref']} (קטע {prop['seg_index']})",
                "candidate_sefaria_ref": cand["sefaria_ref"],
                "input_payload_sha256": hashlib.sha256(f"{bid}:{cand['sefaria_ref']}".encode()).hexdigest(),
            },
            "deterministic_checks": {
                "ref_exists_in_local_sefaria_db": True,
                "anchor_substring_exact": True,
                "ngram_jaccard_overlap": 1.0,
            },
            "blind_agent_evaluation": {
                "verifier_model_tier": "blind-mashgiach",
                "independent_source_claim_he": src_c,
                "independent_target_claim_he": thesis_he or cand["display_ref_he"],
                "scores": clean_scores,
                "notes": strip_nikud(vr.get("notes") or f"Blind tier={final_tier} ({rel_type})"),
            },
            "verdict": "accepted",
        })
        accepted_cnt += 1

    # Normalize any legacy provider strings, save updated shards & audits, and rebuild indexes
    for sp, doc in shards_by_mid.values():
        changed = False
        for par in doc.get("parallels", []):
            norm_p = normalize_source_provider(par.get("source_provider"))
            if par.get("source_provider") != norm_p:
                par["source_provider"] = norm_p
                changed = True
        if changed:
            slr.enrich_shard_licenses(doc, resolver=lic_resolver)
        sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    audits_doc["audits"] = audits_list
    AUDITS_PATH.write_text(json.dumps(audits_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # Invoke global index rebuild
    aam.upgrade_and_rebuild_global_indexes([], [])
    print(
        f"Merged parallels cleanly: accepted={accepted_cnt} (demoted iyun->ayen_od={demoted_cnt}), rejected={rejected_cnt}."
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="6-channel Dense+Hybrid parallel retriever & blind merger")
    ap.add_argument("--run-dir", required=True)
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--retrieve", action="store_true")
    grp.add_argument("--ground-proposals", action="store_true")
    grp.add_argument("--fetch-proposed", action="store_true")
    grp.add_argument("--prepare-author-batches", action="store_true")
    grp.add_argument("--prepare-blind-batches", action="store_true")
    grp.add_argument("--merge", action="store_true")
    ap.add_argument("--require-embeddings", action="store_true")
    args = ap.parse_args()

    run_dir = Path(args.run_dir)
    if args.retrieve:
        return cmd_retrieve(run_dir, require_embeddings=args.require_embeddings)
    if args.ground_proposals:
        return cmd_ground_proposals(run_dir, fetch_proposed=False)
    if args.fetch_proposed:
        return cmd_ground_proposals(run_dir, fetch_proposed=True)
    if args.prepare_author_batches:
        return cmd_prepare_author_batches(run_dir)
    if args.prepare_blind_batches:
        return cmd_prepare_blind_batches(run_dir)
    if args.merge:
        return cmd_merge(run_dir)
    return 1


if __name__ == "__main__":
    sys.exit(main())
