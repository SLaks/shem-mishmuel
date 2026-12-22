#!/usr/bin/env python3
"""
Exact-Path Non-Sefaria Chassidic & Halachic Parallel Gap Fill (`scripts/ingest_otzaria_parallels.py`).

Decouples online fetching (`--fetch`, BypassSandbox=true) from offline SQLite indexing
(`--index`, sandbox-safe):
  1. Downloads verified exact `repo_path` works from `works_registry.iter_otzaria_targets()`
     (preventing Otzaria homonym collisions on *Pri HaAretz*, *Resisei Layla*, *Bat Ayin*, *Torat Emet*).
  2. Checks Hebrew Wikisource for sparse/missing Chassidic & Arizal works (*Kol Simchah*,
     *Butzina DiNehora*, *Ta'amei HaMitzvot Radbaz*, *Likkutei Torah Arizal* — never Chabad).
  3. Probes ChabadLibrary static targets (skipping cleanly on any anti-bot gate).
  4. Indexes texts cleanly into `external_segments` + `external_segments_fts` with authentic
     `WorkEntry` `author_he`/`category` metadata and shingle deduplication, then rebuilds
     `external_segments_meta` and `external_cocitations`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_external_cocitations as bec
import external_source_resolver as esr
import fetch_tanach_and_refs as ftr
from smlib import net as smnet
from smlib.io import (
    atomic_write_json,
    bump_sqlite_corpus_epoch,
    ensure_sefaria_indexes,
    is_external_content_fts,
    open_sqlite,
)
from smlib.logging_utils import get_logger
from smlib.works_registry import WorkEntry, get_works_registry

log = get_logger("ingest_otzaria_parallels")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
OTZARIA_CATALOG_PATH = ROOT / "local_db" / "external_sources" / "catalogs" / "otzaria_catalog.json"

WIKISOURCE_GAP_ROOTS: tuple[tuple[str, str], ...] = (
    ("קול שמחה", "kotzk_gur_peshischa"),
    ("בוצינא דנהורא", "classic_chassidus"),
    ('טעמי המצות לרדב"ז', "kabbalah_rishonim"),
    ('לקוטי תורה (אריז"ל)', "kabbalah_rishonim"),
)


def _load_otzaria_catalog_map() -> dict[str, dict[str, Any]]:
    if not OTZARIA_CATALOG_PATH.exists():
        return {}
    try:
        items = json.loads(OTZARIA_CATALOG_PATH.read_text(encoding="utf-8"))
        if isinstance(items, dict):
            items = items.get("items") or items.get("files") or []
        return {str(it.get("path") or ""): it for it in items if isinstance(it, dict) and it.get("path")}
    except (OSError, json.JSONDecodeError):
        return {}


def _clean_otzaria_title(repo_path: str, fallback_sefer_he: str) -> str:
    stem = Path(repo_path).stem.strip()
    cleaned = re.sub(r"\s*-\s*רבי\s+.*$", "", stem).strip()
    return cleaned or fallback_sefer_he


def fetch_gap_works(*, dry_run: bool = False, max_workers: int = 6) -> dict[str, Any]:
    """Download verified Otzaria exact-path works, Wikisource gap pages, and ChabadLibrary static targets."""
    reg = get_works_registry()
    targets = reg.iter_otzaria_targets()
    cat_map = _load_otzaria_catalog_map()
    esr.OTZARIA_DIR.mkdir(parents=True, exist_ok=True)

    pending: list[tuple[WorkEntry, str, str, str, str]] = []
    cached_cnt = 0
    for w_ent, repo_path in targets:
        dest = esr.OTZARIA_DIR / f"{esr.safe_slug(repo_path)}.json"
        if dest.exists():
            cached_cnt += 1
            continue
        c_info = cat_map.get(repo_path) or {}
        owner = str(c_info.get("owner") or "Otzaria")
        branch = str(c_info.get("branch") or "main")
        pending.append((w_ent, repo_path, owner, branch, str(dest)))

    log.info("Otzaria exact-path plan: total=%d, cached=%d, to_download=%d", len(targets), cached_cnt, len(pending))
    if dry_run:
        return {"total_otzaria": len(targets), "cached": cached_cnt, "to_download": len(pending)}

    limiter = smnet.HostRateLimiter(rate_per_sec=5.0, burst=10)
    ok_otz = 0
    torat_emet_preview = ""

    def _dl_one(item: tuple[WorkEntry, str, str, str, str]) -> tuple[str, bool, str]:
        w_ent, repo_path, owner, branch, dest_str = item
        enc_path = urllib.parse.quote(repo_path)
        for cand_owner in (owner, "Sivan22" if owner != "Sivan22" else "Otzaria"):
            for br in (branch, "master" if branch != "master" else "main"):
                raw_u = f"https://raw.githubusercontent.com/{cand_owner}/otzaria-library/{br}/{enc_path}"
                res = smnet.http_get_bytes(raw_u, timeout=60.0, rate_limiter=limiter, max_retries=2)
                if res.ok and isinstance(res.data, (bytes, bytearray)):
                    txt = res.data.decode("utf-8", errors="replace").strip()
                    if len(txt) < 120:
                        continue
                    blob_u = f"https://github.com/{cand_owner}/otzaria-library/blob/{br}/{enc_path}"
                    payload = {
                        "title": _clean_otzaria_title(repo_path, w_ent.sefer_he),
                        "work_id": w_ent.work_id,
                        "repo_path": repo_path,
                        "url": blob_u,
                        "text": txt,
                    }
                    atomic_write_json(Path(dest_str), payload, indent=None)
                    return repo_path, True, txt[:260]
        return repo_path, False, ""

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_dl_one, it): it[1] for it in pending}
        for fut in as_completed(futs):
            rpath, ok, preview = fut.result()
            if ok:
                ok_otz += 1
                if "תורת אמת" in rpath:
                    torat_emet_preview = preview
                    print(f"[Torat Emet opening inspection] {rpath}:\n{preview}\n", flush=True)

    # Check Wikisource gaps carefully
    wiki_ok = 0
    for root_title, _stream in WIKISOURCE_GAP_ROOTS:
        try:
            subs = esr._fetch_wikisource_subpages(root_title, max_pages=90)
            if subs:
                wiki_ok += len(esr._fetch_wikisource_pages_batch(subs))
            else:
                pg = esr._fetch_wikisource_page(root_title)
                if pg:
                    wiki_ok += 1
                else:
                    for cand_t in esr._search_wikisource(root_title)[:2]:
                        if 'אדמו"ר הזקן' in cand_t or "תניא" in cand_t:
                            continue
                        if esr._fetch_wikisource_page(cand_t):
                            wiki_ok += 1
        except Exception as e:
            log.debug("Wikisource check for %s skipped: %s", root_title, e)

    # Static ChabadLibrary check (aborts cleanly if anti-bot challenge present)
    try:
        cl_cnt = esr._fetch_chabadlibrary_targets()
    except Exception as e:
        log.debug("ChabadLibrary probe skipped: %s", e)
        cl_cnt = 0

    print(
        f"[gap_fill fetch] Otzaria downloaded={ok_otz}/{len(pending)}, Wikisource pages={wiki_ok}, ChabadLibrary={cl_cnt}",
        flush=True,
    )
    return {
        "otzaria_downloaded": ok_otz,
        "otzaria_total": len(targets),
        "wikisource_pages": wiki_ok,
        "chabadlibrary": cl_cnt,
        "torat_emet_preview": torat_emet_preview,
    }


_OTZ_HEADING_TAG_RE = re.compile(r"<h[1-6][^>]*>(.*?)</h[1-6]>", re.IGNORECASE | re.DOTALL)
_OTZ_SIMAN_LINE_RE = re.compile(r'(?:^|[:.\n])\s*(סימן\s+[א-ת"״׳\']{1,6})(?=\s|$)')


def _extract_otzaria_chunk_heading(raw_chunk: str, prev_heading: str) -> str:
    """Track structural Siman / HTML section headings across sequential Otzaria chunks."""
    headings = [re.sub(r"<[^>]+>", " ", m.group(1)).strip() for m in _OTZ_HEADING_TAG_RE.finditer(raw_chunk)]
    headings = [re.sub(r"\s+", " ", h) for h in headings if h]
    if headings:
        cand = headings[-1]
        if len(cand) <= 48:
            return cand
    m_sim = list(_OTZ_SIMAN_LINE_RE.finditer(re.sub(r"<[^>]+>", " ", raw_chunk)))
    if m_sim:
        return re.sub(r"\s+", " ", m_sim[0].group(1)).strip()
    return prev_heading


def index_gap_works() -> dict[str, int]:
    """Index downloaded Otzaria/Wikisource/ChabadLibrary gap works into `external_segments` + rebuild meta."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    reg = get_works_registry()
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        esr.ensure_external_tables(con)

        ext_fts_managed = is_external_content_fts(con, "external_segments_fts")
        existing_refs = {r[0] for r in con.execute("SELECT ext_ref FROM external_segments").fetchall()}
        existing_fts = (
            set(existing_refs)
            if ext_fts_managed
            else {r[0] for r in con.execute("SELECT ext_ref FROM external_segments_fts").fetchall()}
        )
        existing_hashes: set[str] = {
            hashlib.md5((r[0] or "")[:180].encode("utf-8")).hexdigest()[:12]
            for r in con.execute("SELECT he_consonants FROM external_segments").fetchall()
        }

        target_repo_paths = {rp: w for w, rp in reg.iter_otzaria_targets()}
        seg_rows: list[tuple[Any, ...]] = []
        fts_rows: list[tuple[str, str, str, str]] = []
        skipped_homonyms = 0
        skipped_dups = 0

        if esr.OTZARIA_DIR.exists():
            for of in sorted(esr.OTZARIA_DIR.glob("*.json")):
                try:
                    doc = json.loads(of.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(doc, dict):
                    continue
                txt = str(doc.get("text") or "").strip()
                title = str(doc.get("title") or "").strip()
                rpath = str(doc.get("repo_path") or "").strip()
                if not txt or not title:
                    continue

                w_ent = target_repo_paths.get(rpath) if rpath else None
                if w_ent is None and rpath:
                    w_ent = reg.lookup_external("otzaria", title, work_he=title, repo_path=rpath)
                elif w_ent is None and not rpath:
                    w_ent = reg.lookup_external("otzaria", title, work_he=title)
                if w_ent is not None and (w_ent.is_circular() or w_ent.is_post_1926_or_copyrighted()):
                    skipped_homonyms += 1
                    continue
                # Reject known unverified Otzaria homonym downloads when repo_path isn't bound
                if not rpath and any(h in title for h in reg.homonym_guards.reject_external_substrings):
                    skipped_homonyms += 1
                    continue

                clean_title = re.sub(r"[A-Za-z_\-]+", " ", title).strip() or title
                work_he = w_ent.sefer_he if w_ent else clean_title
                author_he = w_ent.author_he if (w_ent and w_ent.author_he) else clean_title
                cat = reg.normalize_citation_category(w_ent.category if w_ent else "acharonim_chassidus")
                url = str(doc.get("url") or "https://github.com/Otzaria/otzaria-library")

                chunks = esr._chunk_external_text(txt)
                cur_heading = ""
                for idx, ch in enumerate(chunks, 1):
                    cur_heading = _extract_otzaria_chunk_heading(ch, cur_heading)
                    ext_ref = f"Otzaria:{clean_title}#{idx}"
                    if ext_ref in existing_refs:
                        continue
                    cons = ftr.norm_consonants(ch)
                    if not cons or len(cons.split()) < 8:
                        continue
                    c_hash = hashlib.md5(cons[:180].encode("utf-8")).hexdigest()[:12]
                    if c_hash in existing_hashes:
                        skipped_dups += 1
                        continue
                    existing_refs.add(ext_ref)
                    existing_hashes.add(c_hash)
                    he_ref = f"{work_he}, {cur_heading}" if cur_heading and cur_heading not in work_he else work_he
                    seg_rows.append(
                        (ext_ref, "otzaria", url, work_he, author_he, cat, ch, cons, len(cons.split()), he_ref)
                    )
                    if not ext_fts_managed and ext_ref not in existing_fts:
                        existing_fts.add(ext_ref)
                        fts_rows.append((ext_ref, work_he, cons, ftr.make_4grams(cons)))

        # Also ensure Wikisource & ChabadLibrary files downloaded during gap fill are indexed
        for src_dir, prov, pref, def_url in (
            (esr.WIKI_DIR, "wikisource_he", "Wikisource", "https://he.wikisource.org"),
            (esr.CHABADLIB_DIR, "chabadlibrary", "ChabadLibrary", "https://chabadlibrary.org.il/"),
        ):
            if not src_dir.exists():
                continue
            for pf in sorted(src_dir.glob("*.json")):
                try:
                    doc = json.loads(pf.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(doc, dict):
                    continue
                txt = str(doc.get("text") or "").strip()
                title = str(doc.get("title") or "").strip()
                if not txt or not title:
                    continue
                w_ent = reg.lookup_external(prov, title, work_he=title)
                if w_ent is not None and (w_ent.is_circular() or w_ent.is_post_1926_or_copyrighted()):
                    continue
                clean_title = re.sub(r"[A-Za-z_\-]+", " ", title).strip() or title
                work_he = w_ent.sefer_he if w_ent else clean_title
                author_he = w_ent.author_he if (w_ent and w_ent.author_he) else clean_title
                cat = reg.normalize_citation_category(w_ent.category if w_ent else "acharonim_chassidus")
                url = str(doc.get("url") or def_url)
                chunks = esr._chunk_external_text(txt)
                for idx, ch in enumerate(chunks, 1):
                    ext_ref = f"{pref}:{clean_title}#{idx}"
                    if ext_ref in existing_refs:
                        continue
                    cons = ftr.norm_consonants(ch)
                    if not cons or len(cons.split()) < 8:
                        continue
                    existing_refs.add(ext_ref)
                    he_ref = clean_title
                    seg_rows.append((ext_ref, prov, url, work_he, author_he, cat, ch, cons, len(cons.split()), he_ref))
                    if not ext_fts_managed and ext_ref not in existing_fts:
                        existing_fts.add(ext_ref)
                        fts_rows.append((ext_ref, work_he, cons, ftr.make_4grams(cons)))

        if seg_rows:
            con.executemany(
                "INSERT OR IGNORE INTO external_segments (ext_ref, provider, source_url, work_he, author_he, category, he_text, he_consonants, word_count, he_ref) VALUES (?,?,?,?,?,?,?,?,?,?)",
                seg_rows,
            )
        if fts_rows and not ext_fts_managed:
            con.executemany(
                "INSERT INTO external_segments_fts (ext_ref, work_he, he_consonants, shingles_4gram) VALUES (?,?,?,?)",
                fts_rows,
            )
        if seg_rows or fts_rows:
            bump_sqlite_corpus_epoch(con)
        con.commit()

        bec_stats = bec.build_all(con)
        ensure_sefaria_indexes(con)
        tot_ext = con.execute("SELECT COUNT(*) FROM external_segments").fetchone()[0]
    print(
        f"[gap_fill index] added={len(seg_rows)} new external segments (total={tot_ext:,}, "
        f"skipped_dups={skipped_dups}, skipped_homonyms={skipped_homonyms}); "
        f"ext_cocite meta={bec_stats['meta_rows']} deduped={bec_stats['deduped_duplicates']}"
    )
    return {
        "added_segments": len(seg_rows),
        "total_external_segments": tot_ext,
        "skipped_dups": skipped_dups,
        "skipped_homonyms": skipped_homonyms,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Exact-path Otzaria, Wikisource & ChabadLibrary Chassidic/Halachic gap fill"
    )
    ap.add_argument(
        "--fetch", action="store_true", help="Download missing registry Otzaria paths & Wikisource/ChabadLibrary gaps"
    )
    ap.add_argument(
        "--index", action="store_true", help="Index cached gap texts into external_segments + external_cocitations"
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.fetch and not args.index:
        ap.error("Specify --fetch and/or --index")
    if args.fetch:
        fetch_gap_works(dry_run=args.dry_run)
    if args.index and not args.dry_run:
        index_gap_works()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
