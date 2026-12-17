#!/usr/bin/env python3
"""
Whole-Work `Sefaria-Export` GCS Ingester & Corpus Coverage Auditor (`scripts/sefaria_export_ingester.py`).

Decouples online GCS fetching (`--fetch-export`, BypassSandbox=true) from offline local SQLite
indexing (`--index-export`, sandbox-safe) and coverage reporting (`--coverage-report`).

Pulls open pre-1926 works from `gs://sefaria-export`:
  - `json/Chasidut/`
  - `json/Jewish Thought/Acharonim/Maharal/`
  - `json/Musar/`
  - `json/Kabbalah/`
  - `json/Tanakh/Rishonim on Tanakh/`
  - `json/Tanakh/Acharonim on Tanakh/`
  - `json/Talmud/Bavli/Acharonim on Talmud/Maharsha/`
Plus `links/links0..17.csv` and `misc/topic_graph.csv` (+ topic-ref links when available).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import expand_parallel_corpus as epc
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
from smlib import net as smnet
from smlib.catalog import STREAM_LABELS_HE, classify_stream
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    bump_sqlite_corpus_epoch,
    ensure_sefaria_indexes,
    is_external_content_fts,
    open_sqlite,
)
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry

log = get_logger("sefaria_export_ingester")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
RAW_EXPORT_DIR = ROOT / "local_db" / "sefaria_raw" / "export"
WORKS_DIR = RAW_EXPORT_DIR / "works"
LINKS_DIR = RAW_EXPORT_DIR / "links"
MISC_DIR = RAW_EXPORT_DIR / "misc"
CATALOG_CACHE = RAW_EXPORT_DIR / "gcs_catalog.json"
COVERAGE_PATH = ROOT / "local_db" / "corpus_coverage.json"

GCS_LIST_API = "https://storage.googleapis.com/storage/v1/b/sefaria-export/o"
GCS_PUBLIC_BASE = "https://storage.googleapis.com/sefaria-export"

CORE_PILLAR_GCS_PREFIXES: tuple[str, ...] = (
    "json/Halakhah/Tur/Tur/",
    "json/Liturgy/Siddur/Siddur Ashkenaz/",
    "json/Liturgy/Siddur/Siddur Sefard/",
    "json/Responsa/Rishonim/Rashba/",
    # Tier A Classical Pillars (pre-1926 Bavli, Bavli Rishonim/Maharsha, Mishnah/Tosefta, Yerushalmi, Midrash, core Halakhah)
    "json/Talmud/Bavli/Seder Zeraim/",
    "json/Talmud/Bavli/Seder Moed/",
    "json/Talmud/Bavli/Seder Nashim/",
    "json/Talmud/Bavli/Seder Nezikin/",
    "json/Talmud/Bavli/Seder Kodashim/",
    "json/Talmud/Bavli/Seder Tahorot/",
    "json/Talmud/Bavli/Rishonim on Talmud/Rashi/",
    "json/Talmud/Bavli/Rishonim on Talmud/Tosafot/",
    "json/Talmud/Bavli/Rishonim on Talmud/Rashbam/",
    "json/Talmud/Bavli/Rishonim on Talmud/Ran/",
    "json/Talmud/Bavli/Rishonim on Talmud/Rosh/",
    "json/Talmud/Bavli/Rishonim on Talmud/Ritva/",
    "json/Talmud/Bavli/Acharonim on Talmud/Chidushei Agadot/",
    "json/Talmud/Bavli/Acharonim on Talmud/Chidushei Halachot/",
    "json/Mishnah/Seder Zeraim/",
    "json/Mishnah/Seder Moed/",
    "json/Mishnah/Seder Nashim/",
    "json/Mishnah/Seder Nezikin/",
    "json/Mishnah/Seder Kodashim/",
    "json/Mishnah/Seder Tahorot/",
    "json/Tosefta/Vilna Edition/",
    "json/Talmud/Yerushalmi/Seder Zeraim/",
    "json/Talmud/Yerushalmi/Seder Moed/",
    "json/Talmud/Yerushalmi/Seder Nashim/",
    "json/Talmud/Yerushalmi/Seder Nezikin/",
    "json/Talmud/Yerushalmi/Seder Tahorot/",
    "json/Midrash/Aggadah/",
    "json/Midrash/Halakhah/Mekhilta DeRabbi Shimon Ben Yochai/",
    "json/Midrash/Halakhah/Mekhilta DeRabbi Yishmael/",
    "json/Midrash/Halakhah/Midrash Tannaim on Deuteronomy/",
    "json/Midrash/Halakhah/Sifra/",
    "json/Midrash/Halakhah/Sifrei Bamidbar/",
    "json/Midrash/Halakhah/Sifrei Devarim/",
    "json/Midrash/Halakhah/Sifrei Zuta/",
    "json/Halakhah/Mishneh Torah/Sefer ",
    "json/Halakhah/Shulchan Arukh/Shulchan Arukh, ",
)

EXPORT_JSON_PREFIXES: tuple[str, ...] = (
    "json/Chasidut/",
    "json/Jewish Thought/Acharonim/Maharal/",
    "json/Musar/",
    "json/Kabbalah/",
    "json/Tanakh/Rishonim on Tanakh/",
    "json/Tanakh/Acharonim on Tanakh/",
    *CORE_PILLAR_GCS_PREFIXES,
)

# Explicit modern/post-1926 Sefaria work folder names or prefixes excluded from retrieval corpus
MODERN_EXPORT_EXCLUDES: tuple[str, ...] = tuple(
    sorted(
        set(get_works_registry().get_non_classical_blacklist())
        | set(get_works_registry().homonym_guards.noisy_external_excludes)
    )
)

LINKS_CSVS: tuple[str, ...] = tuple(f"links/links{i}.csv" for i in range(18))


def _is_excluded_export_work(
    gcs_name: str, title: str, he_title: str = "", raw_meta: dict[str, Any] | None = None
) -> bool:
    low_all = f"{gcs_name} {title} {he_title}".lower()
    reg = get_works_registry()
    if reg.is_non_classical_text(low_all) or any(ex in low_all for ex in reg.homonym_guards.noisy_external_excludes):
        return True
    if hrr.is_non_classical_ref(title) or "שטיינזלץ" in (he_title or ""):
        return True
    if reg.is_post_1926_or_copyrighted(title, he_title, source_table="segments") or reg.is_circular(title, he_title):
        return True
    if raw_meta:
        comp = raw_meta.get("compDate")
        if isinstance(comp, list) and comp:
            try:
                if int(comp[0]) > 1926:
                    return True
            except (TypeError, ValueError):
                pass
        elif isinstance(comp, (int, float)) and int(comp) > 1926:
            return True
    return False


def _slug_for_gcs(obj_name: str) -> str:
    h = hashlib.sha1(obj_name.encode("utf-8")).hexdigest()[:10]
    parts = [p for p in obj_name.split("/") if p]
    base = parts[-3] if len(parts) >= 3 else parts[-1]
    slug = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in base)[:72].strip("_")
    return f"{slug}_{h}"


def list_gcs_objects(prefix: str, *, limiter: smnet.HostRateLimiter | None = None) -> list[dict[str, Any]]:
    """List GCS bucket objects under `prefix`, paginating cleanly via `pageToken`."""
    items: list[dict[str, Any]] = []
    page_token = ""
    while True:
        qs: dict[str, str] = {"prefix": prefix, "maxResults": "1000"}
        if page_token:
            qs["pageToken"] = page_token
        url = f"{GCS_LIST_API}?{urllib.parse.urlencode(qs)}"
        res = smnet.http_get_json(url, timeout=45.0, rate_limiter=limiter, max_retries=3)
        if not res.ok or not isinstance(res.data, dict):
            log.warning("GCS list failed for %s: status=%s err=%s", prefix, res.status, res.error)
            break
        batch = res.data.get("items") or []
        items.extend(batch)
        page_token = str(res.data.get("nextPageToken") or "")
        if not page_token:
            break
    return items


def discover_export_targets(*, use_cache: bool = True) -> dict[str, Any]:
    """Discover all target `Hebrew/merged.json`, `links*.csv`, and `misc/*topic*` objects on gs://sefaria-export."""
    RAW_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    if use_cache and CATALOG_CACHE.exists():
        try:
            cached = json.loads(CATALOG_CACHE.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("works"):
                return cached
        except json.JSONDecodeError:
            pass

    limiter = smnet.HostRateLimiter(rate_per_sec=6.0, burst=12)
    works: list[dict[str, str]] = []
    seen_names: set[str] = set()
    for pfx in EXPORT_JSON_PREFIXES:
        objs = list_gcs_objects(pfx, limiter=limiter)
        for obj in objs:
            name = str(obj.get("name") or "")
            if not name.endswith("/Hebrew/merged.json") or name in seen_names:
                continue
            parts = name.split("/")
            title = parts[-3] if len(parts) >= 3 else name
            if _is_excluded_export_work(name, title):
                continue
            seen_names.add(name)
            works.append(
                {
                    "gcs_name": name,
                    "title": title,
                    "prefix": pfx,
                    "size": str(obj.get("size") or "0"),
                }
            )

    misc_objs = list_gcs_objects("misc/", limiter=limiter)
    misc_files = [str(o.get("name") or "") for o in misc_objs if "topic" in str(o.get("name") or "").lower()]
    if "misc/topic_graph.csv" not in misc_files:
        misc_files.append("misc/topic_graph.csv")

    links_objs = list_gcs_objects("links/", limiter=limiter)
    link_files = sorted(
        {str(o.get("name") or "") for o in links_objs if str(o.get("name") or "").endswith(".csv")}
    ) or list(LINKS_CSVS)

    manifest = {
        "discovered_at": datetime.now(timezone.utc).isoformat(),
        "works": works,
        "link_files": link_files,
        "misc_files": sorted(set(misc_files)),
    }
    atomic_write_json(CATALOG_CACHE, manifest)
    return manifest


def fetch_export_phase(*, dry_run: bool = False, max_workers: int = 6) -> dict[str, int]:
    """Download uncached `Sefaria-Export` works, links CSVs, and topic graphs into `local_db/sefaria_raw/export/`."""
    manifest = discover_export_targets(use_cache=False)
    WORKS_DIR.mkdir(parents=True, exist_ok=True)
    LINKS_DIR.mkdir(parents=True, exist_ok=True)
    MISC_DIR.mkdir(parents=True, exist_ok=True)

    works_to_dl = [
        w for w in manifest.get("works", []) if not (WORKS_DIR / f"{_slug_for_gcs(w['gcs_name'])}.json").exists()
    ]
    links_to_dl = [lf for lf in manifest.get("link_files", []) if not (LINKS_DIR / Path(lf).name).exists()]
    misc_to_dl = [mf for mf in manifest.get("misc_files", []) if not (MISC_DIR / Path(mf).name).exists()]

    log.info(
        "Sefaria-Export fetch plan: works=%d (to_dl=%d), links=%d (to_dl=%d), misc=%d (to_dl=%d)",
        len(manifest.get("works", [])),
        len(works_to_dl),
        len(manifest.get("link_files", [])),
        len(links_to_dl),
        len(manifest.get("misc_files", [])),
        len(misc_to_dl),
    )
    if dry_run:
        return {
            "works_planned": len(works_to_dl),
            "links_planned": len(links_to_dl),
            "misc_planned": len(misc_to_dl),
        }

    limiter = smnet.HostRateLimiter(rate_per_sec=8.0, burst=16)
    ok_works = 0
    ok_links = 0
    ok_misc = 0

    def _dl_work(w: dict[str, str]) -> bool:
        gname = w["gcs_name"]
        url = f"{GCS_PUBLIC_BASE}/{urllib.parse.quote(gname)}"
        res = smnet.http_get_json(url, timeout=60.0, rate_limiter=limiter, max_retries=3)
        if not res.ok or not isinstance(res.data, dict):
            return False
        if _is_excluded_export_work(
            gname, str(res.data.get("title") or w["title"]), str(res.data.get("heTitle") or ""), res.data
        ):
            return False
        out_p = WORKS_DIR / f"{_slug_for_gcs(gname)}.json"
        atomic_write_json(out_p, {"gcs_name": gname, "prefix": w["prefix"], "merged": res.data}, indent=None)
        return True

    def _dl_text_file(rel: str, dest: Path) -> bool:
        url = f"{GCS_PUBLIC_BASE}/{urllib.parse.quote(rel)}"
        res = smnet.http_get_bytes(url, timeout=120.0, rate_limiter=limiter, max_retries=3)
        if not res.ok or not isinstance(res.data, (bytes, bytearray)):
            return False
        atomic_write_text(dest, res.data.decode("utf-8", errors="replace"))
        return True

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        f_works = {pool.submit(_dl_work, w): w["title"] for w in works_to_dl}
        for i, fut in enumerate(as_completed(f_works), 1):
            if fut.result():
                ok_works += 1
            if i % 25 == 0 or i == len(f_works):
                print(f"  [export works] {i}/{len(f_works)} downloaded ({ok_works} kept)", flush=True)

        for mf in misc_to_dl:
            if _dl_text_file(mf, MISC_DIR / Path(mf).name):
                ok_misc += 1

        if links_to_dl:
            f_links = {pool.submit(_dl_text_file, lf, LINKS_DIR / Path(lf).name): lf for lf in links_to_dl}
            for i, fut in enumerate(as_completed(f_links), 1):
                if fut.result():
                    ok_links += 1
                print(f"  [export links] {i}/{len(f_links)} downloaded ({ok_links} ok)", flush=True)

    return {"works_downloaded": ok_works, "links_downloaded": ok_links, "misc_downloaded": ok_misc}


def _flatten_daf_list(
    text_node: list[Any],
    base_ref: str,
) -> list[tuple[str, str, str]]:
    """Flatten Sefaria Bavli `Daf`-indexed 0-based arrays (`idx >= 2` -> `2a`, `2b`, ...)."""
    out: list[tuple[str, str, str]] = []

    def _walk_lines(node: Any, daf_ref: str, sub_path: tuple[int, ...]) -> None:
        if isinstance(node, str):
            txt = epc.clean_he(node)
            if len(txt.split()) < 8 or not sub_path:
                return
            sref = f"{daf_ref}:{':'.join(str(x) for x in sub_path)}"
            out.append((sref, "", txt))
        elif isinstance(node, list):
            for s_idx, child in enumerate(node, 1):
                _walk_lines(child, daf_ref, sub_path + (s_idx,))

    for idx, daf_node in enumerate(text_node):
        if idx < 2 or not daf_node:
            continue
        daf_num = (idx // 2) + 1
        amud = "a" if idx % 2 == 0 else "b"
        _walk_lines(daf_node, f"{base_ref} {daf_num}{amud}", ())
    return out


def flatten_merged_text(
    text_node: Any,
    base_ref: str,
    base_he: str = "",
    *,
    section_names: list[str] | tuple[str, ...] | None = None,
) -> list[tuple[str, str, str]]:
    """
    Recursively flatten both simple (`list[...]`) and complex schema (`dict[str, ...]`)
    `Sefaria-Export` `Hebrew/merged.json` `text` payloads into `(sefaria_ref, he_ref, text_he)`.
    Supports 0-based `Daf`-indexed Bavli arrays (`idx >= 2 -> 2a, 2b, ...`).
    """
    if not text_node or not base_ref:
        return []
    out: list[tuple[str, str, str]] = []
    if isinstance(text_node, list):
        if section_names and str(section_names[0] or "").strip().lower() == "daf":
            return _flatten_daf_list(text_node, base_ref)
        for sref, href, txt in epc.flatten_sefaria_he(text_node, base_ref, base_he):
            if isinstance(txt, str) and txt.strip():
                out.append((sref, href, txt))
        return out

    if isinstance(text_node, dict):
        for node_key, sub_val in text_node.items():
            k = str(node_key or "").strip()
            if not k or k == "default":
                sub_ref = base_ref
                sub_he = base_he
            else:
                sub_ref = f"{base_ref}, {k}"
                sub_he = base_he
            out.extend(flatten_merged_text(sub_val, sub_ref, sub_he, section_names=section_names))
    return out


def ensure_topic_tables(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS topic_graph (
            from_topic TEXT NOT NULL,
            to_topic TEXT NOT NULL,
            link_type TEXT NOT NULL DEFAULT 'related-to',
            PRIMARY KEY (from_topic, to_topic, link_type)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS topic_refs (
            topic_slug TEXT NOT NULL,
            ref TEXT NOT NULL,
            PRIMARY KEY (topic_slug, ref)
        )
        """
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_topic_refs_ref ON topic_refs(ref)")
    ensure_sefaria_indexes(con)


def compute_corpus_coverage(con: sqlite3.Connection) -> dict[str, Any]:
    """Compute stream & table statistics plus invariant checks -> `local_db/corpus_coverage.json`."""
    seg_by_stream = dict(
        con.execute("SELECT intellectual_stream, COUNT(*) FROM segments GROUP BY intellectual_stream").fetchall()
    )
    reg = get_works_registry()
    ext_by_stream: Counter[str] = Counter()
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'").fetchone():
        has_meta = bool(
            con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments_meta'").fetchone()
        )
        q = (
            "SELECT e.ext_ref, e.work_he FROM external_segments e LEFT JOIN external_segments_meta m ON m.ext_ref = e.ext_ref WHERE COALESCE(m.is_duplicate, 0) = 0"
            if has_meta
            else "SELECT ext_ref, work_he FROM external_segments"
        )
        for eref, whe in con.execute(q):
            prov = reg.extract_provider_from_ref(eref) or eref.split(":", 1)[0].lower()
            ent = reg.lookup_external(prov, eref, work_he=whe or "")
            st = ent.intellectual_stream if ent else "kabbalah_rishonim"
            ext_by_stream[st] += 1

    sm_count = 0
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shem_mishmuel_corpus'").fetchone():
        sm_count = int(con.execute("SELECT COUNT(*) FROM shem_mishmuel_corpus").fetchone()[0])

    total_segments = sum(seg_by_stream.values())
    total_external = sum(ext_by_stream.values())
    fts_dups = int(
        con.execute(
            "SELECT COUNT(*) FROM (SELECT sefaria_ref FROM segments_fts GROUP BY sefaria_ref HAVING COUNT(*) > 1)"
        ).fetchone()[0]
    )
    steinsaltz_count = int(
        con.execute(
            "SELECT COUNT(*) FROM segments WHERE LOWER(sefaria_ref) LIKE '%steinsaltz%' OR book_he LIKE '%שטיינזלץ%'"
        ).fetchone()[0]
    )
    cocitations_count = int(con.execute("SELECT COUNT(*) FROM cocitations").fetchone()[0])

    streams_report: dict[str, dict[str, int]] = {}
    for sid in STREAM_LABELS_HE:
        s_cnt = int(seg_by_stream.get(sid, 0))
        e_cnt = int(ext_by_stream.get(sid, 0))
        sm_c = sm_count if sid == "intra_shem_mishmuel" else 0
        streams_report[sid] = {
            "segments": s_cnt,
            "external_segments": e_cnt,
            "shem_mishmuel_corpus": sm_c,
            "total": s_cnt + e_cnt + sm_c,
        }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "segments": total_segments,
            "external_segments_deduped": total_external,
            "shem_mishmuel_corpus": sm_count,
            "cocitations": cocitations_count,
            "fts_duplicates": fts_dups,
            "steinsaltz_rows": steinsaltz_count,
        },
        "streams": streams_report,
    }


def index_export_phase() -> dict[str, Any]:
    """Index downloaded `Sefaria-Export` works, links CSVs, and topic files into `local_db/sefaria.sqlite`."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        ftr.ensure_db_schema(con)
        ensure_topic_tables(con)

        # First purge any polluted/blacklisted rows cleanly
        ftr.purge_polluted_sefaria_rows(con)
        existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments")}
        existing_fts_refs = (
            set(existing_seg_refs)
            if is_external_content_fts(con, "segments_fts")
            else {r[0] for r in con.execute("SELECT sefaria_ref FROM segments_fts")}
        )

        works_indexed = 0
        segs_added = 0
        if WORKS_DIR.exists():
            work_files = sorted(WORKS_DIR.glob("*.json"))
            for idx, wf in enumerate(work_files, 1):
                try:
                    wrapper = json.loads(wf.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                gcs_name = str(wrapper.get("gcs_name") or "")
                merged = wrapper.get("merged") or wrapper
                if not isinstance(merged, dict):
                    continue
                title = str(merged.get("title") or "").strip()
                he_title = str(merged.get("heTitle") or "").strip()
                text_node = merged.get("text")
                if not title or not text_node:
                    continue
                if _is_excluded_export_work(gcs_name, title, he_title, merged):
                    continue
                cats = merged.get("categories") or []
                cat_hint = "/".join(str(c) for c in cats if c)
                sec_names = merged.get("sectionNames") or []
                works_indexed += 1
                for sref, href, txt in flatten_merged_text(text_node, title, he_title, section_names=sec_names):
                    if _is_excluded_export_work(gcs_name, sref, he_title):
                        continue
                    resolved_href = href
                    try:
                        # Only keep refs whose Hebrew display ref can be resolved cleanly
                        if not resolved_href or resolved_href == he_title:
                            resolved_href = hrr.resolve_hebrew_ref(sref, href or he_title, allow_book_fallback=True)
                    except ValueError as exc:
                        log.debug("Skipping unresolvable export ref %s: %s", sref, exc)
                        continue
                    segs_added += epc.upsert_segment_row(
                        con,
                        existing_seg_refs,
                        existing_fts_refs,
                        sref,
                        txt,
                        he_ref=resolved_href or href or he_title,
                        book_he_hint=he_title,
                        cat_hint=cat_hint,
                    )
                if idx % 20 == 0:
                    if segs_added:
                        bump_sqlite_corpus_epoch(con)
                    con.commit()
                    print(f"  [export index] {idx}/{len(work_files)} works processed (+{segs_added} segs)", flush=True)
            if segs_added:
                bump_sqlite_corpus_epoch(con)
            con.commit()

        # Reclassify all segments using updated works_registry
        reclass: list[tuple[str, str, str]] = []
        for sref, old_st, bk_he, cat in con.execute(
            "SELECT sefaria_ref, intellectual_stream, book_he, category FROM segments"
        ):
            nst, nlbl, _b, _a, _c = classify_stream(sref, bk_he, cat)
            if nst != old_st:
                reclass.append((nst, nlbl, sref))
        if reclass:
            con.executemany(
                "UPDATE segments SET intellectual_stream = ?, stream_label_he = ? WHERE sefaria_ref = ?", reclass
            )
            bump_sqlite_corpus_epoch(con)
            con.commit()

        # Topic graph & topic_refs from misc/
        topic_edges = 0
        topic_ref_cnt = 0
        if MISC_DIR.exists():
            tg_csv = MISC_DIR / "topic_graph.csv"
            if tg_csv.exists():
                batch_tg: list[tuple[str, str, str]] = []
                with tg_csv.open("r", encoding="utf-8", errors="replace", newline="") as f:
                    reader = csv.reader(f)
                    _hdr = next(reader, None)
                    for row in reader:
                        if len(row) >= 2 and row[0].strip() and row[1].strip():
                            lt = row[2].strip() if len(row) >= 3 and row[2].strip() else "related-to"
                            batch_tg.append((row[0].strip(), row[1].strip(), lt))
                if batch_tg:
                    con.executemany(
                        "INSERT OR IGNORE INTO topic_graph(from_topic, to_topic, link_type) VALUES (?, ?, ?)", batch_tg
                    )
                    topic_edges = len(batch_tg)
            for tr_csv in sorted(MISC_DIR.glob("*topic*links*.csv")) + sorted(MISC_DIR.glob("*topic*refs*.csv")):
                batch_tr: list[tuple[str, str]] = []
                with tr_csv.open("r", encoding="utf-8", errors="replace", newline="") as f:
                    reader = csv.reader(f)
                    _hdr = next(reader, None)
                    for row in reader:
                        if len(row) >= 2:
                            slug, r = row[0].strip(), row[1].strip()
                            if slug and r and r in existing_seg_refs:
                                batch_tr.append((slug, r))
                if batch_tr:
                    con.executemany("INSERT OR IGNORE INTO topic_refs(topic_slug, ref) VALUES (?, ?)", batch_tr)
                    topic_ref_cnt += len(batch_tr)
            con.commit()

        # Links CSV -> cocitations touching indexed classical segments
        links_added = 0
        if LINKS_DIR.exists():
            reg = get_works_registry()
            link_batch: list[tuple[str, str, str]] = []
            for lcsv in sorted(LINKS_DIR.glob("links*.csv")):
                with lcsv.open("r", encoding="utf-8", errors="replace", newline="") as f:
                    reader = csv.reader(f)
                    _hdr = next(reader, None)
                    for row in reader:
                        if len(row) < 2:
                            continue
                        c1, c2 = row[0].strip(), row[1].strip()
                        if not c1 or not c2 or c1 == c2:
                            continue
                        if c1 not in existing_seg_refs and c2 not in existing_seg_refs:
                            continue
                        if hrr.is_non_classical_ref(c1) or hrr.is_non_classical_ref(c2):
                            continue
                        if reg.is_post_1926_or_copyrighted(c1) or reg.is_post_1926_or_copyrighted(c2):
                            continue
                        conn_type = row[2].strip() if len(row) >= 3 and row[2].strip() else "reference"
                        if c1 in existing_seg_refs:
                            link_batch.append((c2, c1, conn_type))
                        if c2 in existing_seg_refs:
                            link_batch.append((c1, c2, conn_type))
                        if len(link_batch) >= 25_000:
                            con.executemany(
                                "INSERT OR IGNORE INTO cocitations(anchor_ref, target_ref, category) VALUES (?, ?, ?)",
                                link_batch,
                            )
                            links_added += len(link_batch)
                            link_batch.clear()
            if link_batch:
                con.executemany(
                    "INSERT OR IGNORE INTO cocitations(anchor_ref, target_ref, category) VALUES (?, ?, ?)",
                    link_batch,
                )
                links_added += len(link_batch)
            con.commit()

        ensure_sefaria_indexes(con)
        cov = compute_corpus_coverage(con)
    atomic_write_json(COVERAGE_PATH, cov)
    print(
        f"[Sefaria-Export index] works={works_indexed}, new_segs={segs_added}, "
        f"topic_edges={topic_edges}, topic_refs={topic_ref_cnt}, link_pairs_processed={links_added}, "
        f"total_segments={cov['totals']['segments']:,}, fts_dups={cov['totals']['fts_duplicates']}"
    )
    return cov


def fetch_core_pillars(*, max_workers: int = 6, prefixes: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Download the complete `Sefaria-Export` JSONs for `CORE_PILLAR_GCS_PREFIXES` (or subset `prefixes`)."""
    WORKS_DIR.mkdir(parents=True, exist_ok=True)
    limiter = smnet.HostRateLimiter(rate_per_sec=8.0, burst=16)
    active_prefixes = tuple(prefixes) if prefixes else CORE_PILLAR_GCS_PREFIXES
    targets: list[dict[str, str]] = []
    seen_gcs: set[str] = set()
    for pfx in active_prefixes:
        for obj in list_gcs_objects(pfx, limiter=limiter):
            name = str(obj.get("name") or "")
            if not name.endswith("/Hebrew/merged.json") or name in seen_gcs:
                continue
            parts = name.split("/")
            title = parts[-3] if len(parts) >= 3 else name
            if _is_excluded_export_work(name, title):
                continue
            seen_gcs.add(name)
            targets.append({"gcs_name": name, "title": title, "prefix": pfx})

    todo = [w for w in targets if not (WORKS_DIR / f"{_slug_for_gcs(w['gcs_name'])}.json").exists()]
    skipped_cached = len(targets) - len(todo)
    print(f"[fetch_core_pillars] total={len(targets)}, cached={skipped_cached}, to_download={len(todo)}", flush=True)

    downloaded: list[str] = []

    def _dl_one(w: dict[str, str]) -> str | None:
        gname = w["gcs_name"]
        out_p = WORKS_DIR / f"{_slug_for_gcs(gname)}.json"
        if out_p.exists():
            return None
        url = f"{GCS_PUBLIC_BASE}/{urllib.parse.quote(gname)}"
        res = smnet.http_get_json(url, timeout=60.0, rate_limiter=limiter, max_retries=3)
        if not res.ok or not isinstance(res.data, dict):
            log.warning("Failed downloading pillar %s: status=%s err=%s", gname, res.status, res.error)
            return None
        if _is_excluded_export_work(
            gname, str(res.data.get("title") or w["title"]), str(res.data.get("heTitle") or ""), res.data
        ):
            return None
        atomic_write_json(out_p, {"gcs_name": gname, "prefix": w["prefix"], "merged": res.data}, indent=None)
        return w["title"]

    if todo:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_dl_one, w) for w in todo]
            for idx, fut in enumerate(as_completed(futs), 1):
                res_title = fut.result()
                if res_title:
                    downloaded.append(res_title)
                if idx % 25 == 0 or idx == len(futs):
                    print(f"  [pillars] {idx}/{len(futs)} processed ({len(downloaded)} kept)", flush=True)
    return {"planned": len(targets), "downloaded": downloaded, "skipped_cached": skipped_cached}


def index_core_pillars(*, prefixes: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Index cached whole-work `CORE_PILLAR_GCS_PREFIXES` JSONs into `local_db/sefaria.sqlite`."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    import repair_sqlite_taxonomy as rst
    from smlib import chronology as chron

    active_prefixes = tuple(prefixes) if prefixes else CORE_PILLAR_GCS_PREFIXES
    target_files: list[Path] = []
    for wf in sorted(WORKS_DIR.glob("*.json")):
        try:
            wrapper = json.loads(wf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        gname = str(wrapper.get("gcs_name") or "")
        if any(gname.startswith(p) for p in active_prefixes):
            target_files.append(wf)

    segs_added = 0
    works_indexed = 0
    with open_sqlite(DB_PATH) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        ftr.ensure_db_schema(con)
        ensure_topic_tables(con)
        existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments")}
        existing_fts_refs = (
            set(existing_seg_refs)
            if is_external_content_fts(con, "segments_fts")
            else {r[0] for r in con.execute("SELECT sefaria_ref FROM segments_fts")}
        )

        for idx, wf in enumerate(target_files, 1):
            wrapper = json.loads(wf.read_text(encoding="utf-8"))
            gcs_name = str(wrapper.get("gcs_name") or "")
            merged = wrapper.get("merged") or wrapper
            if not isinstance(merged, dict):
                continue
            title = str(merged.get("title") or "").strip()
            he_title = str(merged.get("heTitle") or "").strip()
            text_node = merged.get("text")
            if not title or not text_node or _is_excluded_export_work(gcs_name, title, he_title, merged):
                continue
            cats = merged.get("categories") or []
            cat_hint = "/".join(str(c) for c in cats if c)
            sec_names = merged.get("sectionNames") or []
            works_indexed += 1
            added_this_work: list[str] = []
            for sref, href, txt in flatten_merged_text(text_node, title, he_title, section_names=sec_names):
                if _is_excluded_export_work(gcs_name, sref, he_title):
                    continue
                resolved_href = href
                try:
                    if not resolved_href or resolved_href == he_title:
                        resolved_href = hrr.resolve_hebrew_ref(sref, href or he_title, allow_book_fallback=True)
                except ValueError:
                    resolved_href = href or he_title
                n_ins = epc.upsert_segment_row(
                    con,
                    existing_seg_refs,
                    existing_fts_refs,
                    sref,
                    txt,
                    he_ref=resolved_href or href or he_title,
                    book_he_hint=he_title,
                    cat_hint=cat_hint,
                )
                if n_ins:
                    segs_added += n_ins
                    added_this_work.append(sref)
            if added_this_work:
                canon_cat = rst._map_raw_sql_category(title, cat_hint)
                tier, era_yr = chron.classify_witness_chronology(title, canon_cat)
                for chunk_start in range(0, len(added_this_work), 400):
                    chunk = added_this_work[chunk_start : chunk_start + 400]
                    ph = ",".join("?" for _ in chunk)
                    con.execute(
                        f"UPDATE segments SET category=?, chronology_tier=?, era_year=? WHERE sefaria_ref IN ({ph})",
                        (canon_cat, tier, era_yr, *chunk),
                    )
                bump_sqlite_corpus_epoch(con)
                con.commit()
            if idx % 25 == 0 or idx == len(target_files):
                print(
                    f"  [pillar index] {idx}/{len(target_files)} works processed (+{segs_added:,} new segs)", flush=True
                )

    rep = rst.repair_sqlite_taxonomy(DB_PATH)
    return {"works_indexed": works_indexed, "new_segments": segs_added, "repair": rep}


def write_coverage_report() -> dict[str, Any]:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    with open_sqlite(DB_PATH, readonly=True) as con:
        cov = compute_corpus_coverage(con)
    atomic_write_json(COVERAGE_PATH, cov)
    print(json.dumps(cov, ensure_ascii=False, indent=2))
    return cov


def main() -> int:
    ap = argparse.ArgumentParser(description="Whole-Work Sefaria-Export GCS Ingester & Corpus Coverage Auditor")
    ap.add_argument(
        "--fetch-export",
        action="store_true",
        help="Discover and download Sefaria-Export merged.json, links*.csv, and topic_graph.csv",
    )
    ap.add_argument(
        "--index-export", action="store_true", help="Index cached Sefaria-Export data into local_db/sefaria.sqlite"
    )
    ap.add_argument(
        "--fetch-pillars",
        action="store_true",
        help="Download complete Sefaria-Export works for core missing pillars (Tur, Siddur, Tanchuma, Rashba)",
    )
    ap.add_argument(
        "--index-pillars",
        action="store_true",
        help="Index cached whole-work core pillars into local_db/sefaria.sqlite",
    )
    ap.add_argument(
        "--prefixes",
        default="",
        help="Optional comma-separated GCS prefix filter for --fetch-pillars / --index-pillars.",
    )
    ap.add_argument("--coverage-report", action="store_true", help="Compute and write local_db/corpus_coverage.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pfx_tuple: tuple[str, ...] | None = (
        tuple(p.strip() for p in args.prefixes.split(",") if p.strip()) if args.prefixes else None
    )

    if (
        not args.fetch_export
        and not args.index_export
        and not args.fetch_pillars
        and not args.index_pillars
        and not args.coverage_report
    ):
        ap.error("Specify --fetch-export, --index-export, --fetch-pillars, --index-pillars, and/or --coverage-report")

    if args.fetch_export:
        fetch_export_phase(dry_run=args.dry_run)
    if args.fetch_pillars and not args.dry_run:
        res_fp = fetch_core_pillars(prefixes=pfx_tuple)
        log.info("Core pillars downloaded: %s", res_fp)
    if args.index_export and not args.dry_run:
        index_export_phase()
    if args.index_pillars and not args.dry_run:
        res_ip = index_core_pillars(prefixes=pfx_tuple)
        log.info("Core pillars indexed: %s", res_ip)
    if args.coverage_report and not args.index_export and not args.index_pillars and not args.dry_run:
        write_coverage_report()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
