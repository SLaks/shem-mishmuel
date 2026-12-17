#!/usr/bin/env python3
"""
Deterministic Zero-Token Citation Label Repair, Non-Classical FTS Replacement,
SQLite `he_ref` Migration, and Reverse Source Index Rebuilder.

1. Migrates `local_db/sefaria.sqlite`:
   - Adds `segments.he_ref` if missing, deletes blacklisted modern/duplicate works
     from `segments`, `segments_fts`, `seg_he_refs`, and `cocitations`.
   - Inserts `I Samuel 2:9` (`שמואל א ב׳:ט׳`) into `segments`, `segments_fts`, and `seg_he_refs`.
   - Populates clean Hebrew `book_he`, `category`, and `he_ref` across all classical rows.
2. Replaces the 4 non-classical `-fts` citations in `data/` and `data/audits/audits.json`
   with their exact classical Torah sources (`Shabbat 21b:10`, `Zechariah 9:13`,
   `Proverbs 10:25`, `I Samuel 2:9`).
3. Re-resolves incomplete `display_ref_he` labels and fixes `Ruth/Esther Rabbah`
   categories across all 96 shards (preserving curated composite labels and leaving
   all `segments` untouched).
4. Rebuilds `data/indexes/sources.json` (unifying `Bereishit/Bereshit Rabbah`,
   moving `Ruth Rabbah` to `midrash_aggadah`, removing blacklisted books) and refreshes
   `data/manifest.json`.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
from smlib.audits_store import LEGACY_MONOLITHIC_FILENAME, build_sharded_audit_writes, load_audits_doc
from smlib.blind import gate
from smlib.catalog import SECTION_META_BY_ID
from smlib.corpus_commit import commit_corpus_files, rebuild_sources_index
from smlib.hebrew_text import norm_search_consonants
from smlib.io import bump_sqlite_corpus_epoch, is_external_content_fts, open_sqlite

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
SOURCES_PATH = DATA_DIR / "indexes" / "sources.json"
AUDITS_DIR = DATA_DIR / "audits"
MANIFEST_PATH = DATA_DIR / "manifest.json"
DB_PATH = ROOT / "local_db" / "sefaria.sqlite"

# Exact classical replacements for the 4 non-classical FTS5 backfill citations
NON_CLASSICAL_REPLACEMENTS: dict[str, tuple[str, str, str]] = {
    "cit-chanukah-5672-01-fts01": ("Shabbat 21b:10", "שבת כ״א ע״ב", "bavli"),
    "cit-chanukah-5673-02-fts02": ("Zechariah 9:13", "זכריה ט׳:י״ג", "tanach"),
    "cit-chanukah-5677-04-fts04": ("Proverbs 10:25", "משלי י׳:כ״ה", "tanach"),
    "cit-vayeshev-5680-01-fts03": ("I Samuel 2:9", "שמואל א ב׳:ט׳", "tanach"),
}

I_SAMUEL_2_9_TEXT = "רַגְלֵי חֲסִידָיו יִשְׁמֹר וּרְשָׁעִים בַּחֹשֶׁךְ יִדָּמּוּ כִּי־לֹא בְכֹחַ יִגְבַּר־אִישׁ׃"


def _make_4grams(norm_text: str) -> str:
    toks = norm_text.split()
    if len(toks) < 4:
        return norm_text
    return " ".join("_".join(toks[i : i + 4]) for i in range(len(toks) - 3))


def migrate_and_clean_sqlite() -> int:
    """Clean blacklisted rows, insert I Samuel 2:9, and populate segments.he_ref."""
    hrr._load_local_cache(force=True)
    with open_sqlite(DB_PATH) as conn:
        cur = conn.cursor()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS seg_he_refs (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT NOT NULL
            )
            """
        )
        cols = {r[1] for r in cur.execute("PRAGMA table_info(segments)").fetchall()}
        if "he_ref" not in cols:
            cur.execute("ALTER TABLE segments ADD COLUMN he_ref TEXT NOT NULL DEFAULT ''")

        # 1. Delete non-classical works from segments, FTS, seg_he_refs, and cocitations
        fts_managed = is_external_content_fts(conn, "segments_fts")
        all_seg_refs = [r[0] for r in cur.execute("SELECT sefaria_ref FROM segments").fetchall()]
        blacklisted_refs = [r for r in all_seg_refs if hrr.is_non_classical_ref(r)]
        if blacklisted_refs:
            for sr in blacklisted_refs:
                cur.execute("DELETE FROM segments WHERE sefaria_ref=?", (sr,))
                if not fts_managed:
                    cur.execute("DELETE FROM segments_fts WHERE sefaria_ref=?", (sr,))
                cur.execute("DELETE FROM seg_he_refs WHERE sefaria_ref=?", (sr,))
                cur.execute("DELETE FROM cocitations WHERE anchor_ref=? OR target_ref=?", (sr, sr))

        # Also scrub any stray blacklisted cocitation edges
        all_cocites = cur.execute("SELECT anchor_ref, target_ref FROM cocitations").fetchall()
        bad_edges = [(a, t) for a, t in all_cocites if hrr.is_non_classical_ref(a) or hrr.is_non_classical_ref(t)]
        if bad_edges:
            cur.executemany("DELETE FROM cocitations WHERE anchor_ref=? AND target_ref=?", bad_edges)

        # 2. Ensure I Samuel 2:9 is indexed in segments, segments_fts, and seg_he_refs
        sam_ref = "I Samuel 2:9"
        sam_url = "https://www.sefaria.org/I_Samuel_2.9"
        sam_cons = norm_search_consonants(I_SAMUEL_2_9_TEXT)
        sam_shingles = _make_4grams(sam_cons)
        sam_he_ref = "שמואל א ב׳:ט׳"
        cur.execute(
            """
            INSERT OR REPLACE INTO segments
            (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream,
             stream_label_he, he_text, he_consonants, word_count, he_ref)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                sam_ref,
                sam_url,
                "שמואל א",
                "",
                "tanach",
                "chazal",
                'מקרא וחז"ל',
                I_SAMUEL_2_9_TEXT,
                sam_cons,
                len(sam_cons.split()),
                sam_he_ref,
            ),
        )
        if not fts_managed:
            cur.execute("DELETE FROM segments_fts WHERE sefaria_ref=?", (sam_ref,))
            cur.execute(
                "INSERT INTO segments_fts (sefaria_ref, he_consonants, shingles_4gram) VALUES (?,?,?)",
                (sam_ref, sam_cons, sam_shingles),
            )
        cur.execute("INSERT OR REPLACE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?,?)", (sam_ref, sam_he_ref))

        # 3. Populate clean Hebrew book_he, category, and he_ref across all classical rows
        rows = cur.execute("SELECT sefaria_ref, book_he, category, he_ref FROM segments").fetchall()
        seg_updates: list[tuple[str, str, str, str]] = []
        shr_upserts: list[tuple[str, str]] = []

        for sr, cur_bk_he, cur_cat, cur_he_ref in rows:
            corp_id, _slug, meta_bk_he, _ord = hrr.resolve_book_meta(sr, cur_cat)
            new_cat = corp_id
            new_bk_he = (
                meta_bk_he
                if hrr.ASCII_ALPHA_RE.search(cur_bk_he)
                or corp_id in ("midrash_aggadah", "midrash_halacha", "tanach", "bavli")
                else cur_bk_he
            )
            new_he_ref = hrr.resolve_hebrew_ref(sr, cur_he_ref, allow_book_fallback=True)
            if new_bk_he != cur_bk_he or new_cat != cur_cat or new_he_ref != cur_he_ref:
                seg_updates.append((new_bk_he, new_cat, new_he_ref, sr))
            shr_upserts.append((sr, new_he_ref))

        if seg_updates:
            cur.executemany(
                "UPDATE segments SET book_he=?, category=?, he_ref=? WHERE sefaria_ref=?",
                seg_updates,
            )
        cur.executemany("INSERT OR REPLACE INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?,?)", shr_upserts)
        bump_sqlite_corpus_epoch(conn)
        conn.commit()

        bad_sqlite = cur.execute("SELECT COUNT(*) FROM segments WHERE he_ref = '' OR book_he = ''").fetchone()[0]
        total_sqlite = cur.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
        all_chk = cur.execute("SELECT sefaria_ref, book_he, he_ref FROM segments").fetchall()
        alpha_err = [r for r in all_chk if hrr.ASCII_ALPHA_RE.search(r[1]) or hrr.ASCII_ALPHA_RE.search(r[2])]

    gate(
        bad_sqlite == 0 and not alpha_err,
        "repair_citation_labels",
        "sqlite_post_check_failed",
        f"SQLite post-check failed: empty={bad_sqlite}, alpha={alpha_err[:5]}",
    )
    print(
        f"SQLite migrated & cleaned: deleted {len(blacklisted_refs)} blacklisted rows "
        f"({len(bad_edges)} edges), updated {len(seg_updates)} rows, total={total_sqlite:,}."
    )
    return total_sqlite


def main() -> int:
    total_sqlite = migrate_and_clean_sqlite()
    hrr._load_local_cache(force=True)

    # Fetch replacement rows directly from cleaned SQLite DB
    with open_sqlite(DB_PATH, readonly=True) as conn:
        repl_data: dict[str, tuple[str, str, str, str, str]] = {}
        for cid, (new_sref, new_disp_he, new_cat) in NON_CLASSICAL_REPLACEMENTS.items():
            row = conn.execute(
                "SELECT sefaria_url, he_text FROM segments WHERE sefaria_ref=?",
                (new_sref,),
            ).fetchone()
            gate(
                row is not None,
                "repair_citation_labels",
                "missing_sqlite_ref",
                f"Missing replacement ref in SQLite: {new_sref}",
            )
            if row is None:
                raise RuntimeError(f"Unreachable: missing SQLite ref {new_sref}")
            repl_data[cid] = (new_sref, new_disp_he, new_cat, row[0], row[1][:360])

    # Load audits & update the 4 replaced -fts audits
    audits_doc = load_audits_doc(AUDITS_DIR, root=ROOT)
    audits_by_id = {a["audit_id"]: a for a in audits_doc["audits"]}
    updated_audits = 0
    for cid, (new_sref, _, _, _, _) in repl_data.items():
        aid = f"aud-{cid}"
        aud = audits_by_id.get(aid)
        gate(aud is not None, "repair_citation_labels", "missing_audit", f"Missing audit {aid}")
        if aud is None:
            raise RuntimeError(f"Unreachable: missing audit {aid}")
        aud["blind_inputs"]["candidate_sefaria_ref"] = new_sref
        aud["blind_inputs"]["input_payload_sha256"] = hashlib.sha256(f"{cid}:{new_sref}".encode()).hexdigest()
        updated_audits += 1

    # Repair all shards in memory first
    shard_docs: dict[str, dict[str, Any]] = {}
    changed_shard_writes: list[tuple[Path, dict[str, Any]]] = []
    stats = {
        "fts_replaced": 0,
        "oa_fixed": 0,
        "cit_disp_fixed": 0,
        "cit_cat_fixed": 0,
        "par_disp_fixed": 0,
    }
    diff_samples: list[str] = []

    for sp in sorted(SHARDS_DIR.rglob("*.json")):
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        orig_segments = json.dumps(doc["segments"], ensure_ascii=False, sort_keys=True)
        changed = False

        # Opening anchor
        oa = doc["mavo"]["opening_anchor"]
        oa_sref = oa["sefaria_ref"]
        oa_old = oa["display_ref_he"]
        if not hrr.is_curated_composite_ref_he(oa_sref, oa_old):
            oa_new = hrr.resolve_hebrew_ref(oa_sref, oa_old)
            if oa_new != oa_old:
                oa["display_ref_he"] = oa_new
                stats["oa_fixed"] += 1
                changed = True
                diff_samples.append(f"OA  {mid} ({oa_sref}): {oa_old!r} -> {oa_new!r}")

        # Citations
        for cit in doc["citations"]:
            cid = cit["citation_id"]
            if cid in repl_data:
                new_sref, new_disp_he, new_cat, new_url, new_exc = repl_data[cid]
                old_sref, old_disp = cit["sefaria_ref"], cit["display_ref_he"]
                cit["sefaria_ref"] = new_sref
                cit["display_ref_he"] = new_disp_he
                cit["category"] = new_cat
                cit["sefaria_url"] = new_url
                cit["canonical_excerpt_he"] = new_exc
                stats["fts_replaced"] += 1
                changed = True
                diff_samples.append(f"FTS {cid}: {old_sref} ({old_disp!r}) -> {new_sref} ({new_disp_he!r})")
            else:
                sref = cit["sefaria_ref"]
                old_disp = cit["display_ref_he"]
                old_cat = cit["category"]
                new_cat = hrr.citation_category_for_ref(sref, old_cat)
                if new_cat != old_cat:
                    cit["category"] = new_cat
                    stats["cit_cat_fixed"] += 1
                    changed = True
                    diff_samples.append(f"CAT {cid} ({sref}): {old_cat} -> {new_cat}")
                if not hrr.is_curated_composite_ref_he(sref, old_disp):
                    new_disp = hrr.resolve_hebrew_ref(sref, old_disp)
                    if new_disp != old_disp:
                        cit["display_ref_he"] = new_disp
                        stats["cit_disp_fixed"] += 1
                        changed = True
                        diff_samples.append(f"CIT {cid} ({sref}): {old_disp!r} -> {new_disp!r}")

        # Parallels
        for par in doc["parallels"]:
            pid = par["parallel_id"]
            p_sref = par["sefaria_ref"]
            p_old = par["display_ref_he"]
            p_new = hrr.resolve_hebrew_ref(p_sref, p_old)
            if p_new != p_old:
                par["display_ref_he"] = p_new
                stats["par_disp_fixed"] += 1
                changed = True
                diff_samples.append(f"PAR {pid} ({p_sref}): {p_old!r} -> {p_new!r}")

        gate(
            json.dumps(doc["segments"], ensure_ascii=False, sort_keys=True) == orig_segments,
            "repair_citation_labels",
            "segments_modified",
            f"Protected segments modified unexpectedly in {mid}!",
        )
        if changed:
            changed_shard_writes.append((sp, doc))
        shard_docs[mid] = doc

    sources_doc = rebuild_sources_index(shard_docs)
    manifest_doc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_doc["generated_at"] = datetime.now(timezone.utc).isoformat()
    manifest_doc["verification_summary"]["local_db_indexed_segments"] = total_sqlite
    eps = manifest_doc.setdefault("entrypoints", {})
    eps["audits"] = "data/audits/index.json"
    eps["audits_shard_pattern"] = "data/audits/{section_id}.json"
    eps["audits_global"] = "data/audits/global.json"

    audit_writes = build_sharded_audit_writes(
        list(audits_doc.get("audits") or []),
        schema_version=str(audits_doc.get("schema_version") or "1.0.0"),
        audits_dir=AUDITS_DIR,
        root=ROOT,
        known_sections=set(SECTION_META_BY_ID.keys()),
    )

    commit_corpus_files(
        shard_writes=changed_shard_writes,
        index_writes=[*audit_writes.items(), (SOURCES_PATH, sources_doc)],
        manifest_write=(MANIFEST_PATH, manifest_doc),
        stage="repair_citation_labels",
    )
    legacy_monolith = AUDITS_DIR / LEGACY_MONOLITHIC_FILENAME
    if legacy_monolith.exists():
        legacy_monolith.unlink()

    print(f"\nRepair summary across {len(shard_docs)} shards (+ {updated_audits} audits):")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(
        f"Sources index rebuilt: {len(sources_doc['corpora'])} corpora, {sum(len(c['books']) for c in sources_doc['corpora'])} books."
    )
    for line in diff_samples:
        print(" ", line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
