#!/usr/bin/env python3
"""Offline unit tests for Commit 2: quote/prefix canonicalization, Step 2.5 pre-fetching,
Step 4.5 self-healing `missing_srefs.json`, and Step 6C-ter unresolved work auditing."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (str(SCRIPTS_DIR), str(PIPELINE_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import external_source_resolver as esr
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import prefetch_missing_sources as pms
import unresolved_sources_store as uss
import verify_and_resolve_extractions as vre
import verify_stage_outputs as vso
from smlib.io import _EMPTY_SQLITE_DDL, atomic_write_json, bump_sqlite_corpus_epoch, open_sqlite


def _seed_test_db(db_path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    """Create a tiny isolated SQLite DB containing `segments` rows `(sref, book_he, cat, he_text)`."""
    with open_sqlite(db_path) as conn:
        esr.ensure_external_tables(conn)
        conn.executescript(_EMPTY_SQLITE_DDL)
        bump_sqlite_corpus_epoch(conn)
        for sref, book_he, cat, he_text in rows:
            conn.execute(
                "INSERT INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, "
                "intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) "
                "VALUES (?, ?, ?, '', ?, '', '', ?, ?, ?, ?)",
                (
                    sref,
                    f"https://www.sefaria.org/{sref.replace(' ', '_')}",
                    book_he,
                    cat,
                    he_text,
                    he_text,
                    len(he_text.split()),
                    sref,
                ),
            )
        conn.commit()


class TestPrefetchAndUnresolvedAudit(unittest.TestCase):
    """Verify quote/alias canonicalization, Step 2.5 prefetch, Step 4.5 recovery, and Step 6C-ter audit."""

    def test_quote_and_prefix_canonicalization(self) -> None:
        self.assertEqual(uss.canonicalize_work_title_he("רש״י"), 'רש"י')
        self.assertEqual(uss.canonicalize_work_title_he("רש''י"), 'רש"י')
        self.assertEqual(uss.canonicalize_work_title_he('פירוש רש"י'), 'רש"י')
        self.assertEqual(uss.canonicalize_work_title_he("פירוש רש״י"), 'רש"י')
        self.assertEqual(uss.canonicalize_work_title_he('פירוש המהר"ל מפראג'), 'מהר"ל')
        self.assertEqual(uss.canonicalize_work_title_he("פירוש מהר״ל מפראג"), 'מהר"ל')

        work_a, loc_a, _, _ = uss.parse_work_and_locus('פירוש רש"י על כתובות קי״א ע״א')
        self.assertEqual(work_a, 'רש"י')
        self.assertEqual(loc_a, 'על כתובות קי"א ע"א')

        self.assertEqual(hrr.parse_hebrew_classical_ref('כתובות קי"א ע"א'), "Ketubot 111a")
        self.assertEqual(hrr.parse_hebrew_classical_ref('כתובות קי"א ע"ב'), "Ketubot 111b")
        self.assertEqual(hrr.parse_hebrew_classical_ref("בראשית מ\"ה:ג'"), "Genesis 45:3")
        self.assertEqual(hrr.parse_hebrew_classical_ref('ב"ר צ"ג י'), "Bereishit Rabbah 93:10")
        self.assertEqual(hrr.parse_hebrew_classical_ref("יומא עב:"), "Yoma 72b")
        # Prose false-positive resistance (canonical gematria ordering & exact 2-part locus)
        for prose in ("שבת היא", "שבת הוא", "בראשית כל דבר", "יומא טבא", "סוכה היא"):
            self.assertEqual(hrr.parse_hebrew_classical_ref(prose), "", msg=f"Unexpected parse for {prose!r}")

    def test_prefetch_explicit_and_companion_synthesis(self) -> None:
        raw_he = (
            'ועיין בגמרא כתובות (קי"א ע"א) וברש"י שם ובבראשית (א, א) וגם ברמב"ן שם. '
            "ובגמרא יומא עב: ואולם שבת היא ומאמר יומא טבא שבת הוא בסוכה היא ובראשית כל דבר."
        )
        ext = pms.extract_candidate_refs_from_text(raw_he)
        self.assertIn("Ketubot 111a", ext["explicit_refs"])
        self.assertIn("Genesis 1:1", ext["explicit_refs"])
        self.assertIn("Yoma 72b", ext["explicit_refs"])
        self.assertNotIn("Shabbat 16a", ext["explicit_refs"])
        self.assertNotIn("Shabbat 12a", ext["explicit_refs"])
        self.assertNotIn("Yoma 12a", ext["explicit_refs"])
        self.assertIn("Rashi on Ketubot 111a", ext["companion_refs"])
        self.assertIn("Rashi on Ketubot 111b", ext["companion_refs"])
        self.assertIn("Ramban on Genesis 1:1", ext["companion_refs"])

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            run_dir = tdir / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                run_dir / "range_plan.json",
                {"run_id": "vayigash-test", "targets": [{"section_id": "vayigash"}]},
            )
            maamar_dir = tdir / "maamarim" / "vayigash"
            maamar_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                maamar_dir / "vayigash-5675-01.json",
                {
                    "maamar_id": "vayigash-5675-01",
                    "section_id": "vayigash",
                    "segments": [{"seg_index": 1, "source_raw": raw_he}],
                },
            )
            db_path = tdir / "test.sqlite"
            _seed_test_db(
                db_path,
                [("Genesis 1:1", "בראשית", "tanach", "בְּרֵאשִׁית בָּרָא אֱלֹהִים")],
            )
            gcs_path = tdir / "gcs_catalog.json"
            atomic_write_json(
                gcs_path,
                {
                    "works": [
                        {
                            "title": "Ketubot",
                            "gcs_name": "json/Talmud/Bavli/Seder Nashim/Ketubot/Hebrew/merged.json",
                        },
                        {
                            "title": "Rashi on Ketubot",
                            "gcs_name": "json/Talmud/Bavli/Rishonim on Talmud/Rashi/Seder Nashim/Ketubot/Hebrew/merged.json",
                        },
                    ]
                },
            )
            with open_sqlite(db_path, readonly=True) as conn:
                plan = pms.build_prefetch_plan(
                    run_dir,
                    sqlite_conn=conn,
                    gcs_catalog_path=gcs_path,
                    maamarim_dir=tdir / "maamarim",
                )
            self.assertGreaterEqual(plan["present_in_sqlite"], 1)
            self.assertIn("Ketubot 111a", plan["missing_details"])
            self.assertIn("Rashi on Ketubot 111a", plan["missing_details"])
            self.assertIn("json/Talmud/Bavli/Seder Nashim/Ketubot/", plan["whole_works_in_gcs"])
            self.assertIn("Ramban on Genesis 1:1", plan["targeted_sefaria_refs"])

    def test_verify_resolve_missing_srefs_and_fetch_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            run_dir = tdir / "run_missing"
            run_dir.mkdir(parents=True, exist_ok=True)
            maamar_dir = tdir / "maamarim" / "vayigash"
            maamar_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                maamar_dir / "vayigash-5675-02.json",
                {
                    "maamar_id": "vayigash-5675-02",
                    "section_id": "vayigash",
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": "כדאיתא בנדה כ ע״ב שאין לדיין אלא מה שעיניו רואות.",
                        }
                    ],
                },
            )
            atomic_write_json(
                run_dir / "deterministic_packets.json",
                [
                    {
                        "maamar_id": "vayigash-5675-02",
                        "seg_index": 1,
                        "source_raw": "כדאיתא בנדה כ ע״ב שאין לדיין אלא מה שעיניו רואות.",
                    }
                ],
            )
            atomic_write_json(
                run_dir / "normalized_extractions.json",
                {
                    "vayigash-5675-02": {
                        "1": {
                            "raw": "כדאיתא בנדה כ ע״ב שאין לדיין אלא מה שעיניו רואות.",
                            "cits": [
                                {
                                    "sref": "Niddah 20b",
                                    "exact_text": "שאין לדיין אלא מה שעיניו רואות",
                                    "m": "explicit_locus",
                                }
                            ],
                        }
                    }
                },
            )
            db_path = tdir / "test.sqlite"
            _seed_test_db(db_path, [])
            cited_dir = tdir / "cited_refs"
            cited_dir.mkdir(parents=True, exist_ok=True)
            ext_cache = tdir / "ext_cache"
            ext_cache.mkdir(parents=True, exist_ok=True)

            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}),
                mock.patch.object(vre, "DB_PATH", db_path),
                mock.patch.object(vre.hrr, "DB_PATH", db_path),
                mock.patch.object(vre.hrr, "RAW_DIR", tdir / "raw"),
                mock.patch.object(ftr, "DB_PATH", db_path),
                mock.patch.object(ftr, "CITED_REFS_DIR", cited_dir),
                mock.patch.object(esr, "DB_PATH", db_path),
                mock.patch.object(esr, "EXT_CACHE_DIR", ext_cache),
                mock.patch.object(esr, "OVERRIDES_PATH", tdir / "overrides.json"),
                mock.patch.object(esr, "CATALOGS_DIR", tdir / "catalogs"),
            ):
                rc = vre.run_resolve_refs(run_dir)
                self.assertEqual(rc, 0)
                missing_list = json.loads((run_dir / "missing_srefs.json").read_text(encoding="utf-8"))
                self.assertEqual(missing_list, ["Niddah 20b"])

                with mock.patch.object(ftr, "fetch_refs_list", return_value=0) as m_fetch:
                    rc_fetch = vre.run_fetch_missing(run_dir)
                self.assertEqual(rc_fetch, 0)
                m_fetch.assert_called_once_with(run_dir / "missing_srefs.json")

    def test_audit_importable_unresolved_works_and_post_merge_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            run_dir = tdir / "run_audit"
            run_dir.mkdir(parents=True, exist_ok=True)
            db_path = tdir / "local_db" / "sefaria.sqlite"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            _seed_test_db(
                db_path,
                [
                    ("Ketubot 111a", "כתובות", "bavli", "מנין לתחיית המתים"),
                    ("Berakhot 2a", "ברכות", "bavli", "מאימתי קורין את שמע בערבין"),
                ],
            )
            gcs_path = tdir / "gcs_catalog.json"
            atomic_write_json(
                gcs_path,
                {
                    "works": [
                        {
                            "title": "Midrash Tanchuma, Vayigash",
                            "gcs_name": "json/Midrash/Midrash Tanchuma/Hebrew/merged.json",
                        }
                    ]
                },
            )
            otz_path = tdir / "otzaria_catalog.json"
            atomic_write_json(
                otz_path,
                [
                    {
                        "title": "אור החיים",
                        "path": "Tanakh/Rishonim/Or HaChaim.txt",
                        "owner": "Otzaria",
                    }
                ],
            )

            shard_doc = {
                "maamar_id": "vayigash-5675-02",
                "section_id": "vayigash",
                "mavo": {
                    "opening_anchor": {
                        "sefaria_ref": "Genesis 1:1",
                        "display_ref_he": "בראשית א׳:א׳",
                    },
                    "kushyos": [],
                    "summary_he": "סיכום המאמר",
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "בדיקה",
                        "source_nikud": "בְּדִיקָה",
                        "step_he": "כותרת צד",
                        "editorial": {"punct_edits": [], "sub_segments": []},
                    }
                ],
                "parallels": [],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "sefaria_ref": "Ketubot 111a",
                        "display_ref_he": 'כתובות קי"א ע"א',
                        "requested_refs": ["Ketubot 111a"],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-cit-1",
                        "source_anchor": {"exact_text": "שלא ירבו", "char_start": 0, "char_end": 5},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    },
                    {
                        "citation_id": "cit-2",
                        "seg_index": 1,
                        "sefaria_ref": "Berakhot 99a",
                        "display_ref_he": 'ברכות צ"ט ע"א',
                        "requested_refs": ["Berakhot 99a"],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-cit-2",
                        "source_anchor": {"exact_text": "דף חסר", "char_start": 0, "char_end": 5},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    },
                    {
                        "citation_id": "cit-3",
                        "seg_index": 1,
                        "sefaria_ref": "External:אור החיים",
                        "display_ref_he": "אור החיים, בראשית א",
                        "requested_refs": [],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-cit-3",
                        "source_anchor": {"exact_text": "מאמר אור החיים", "char_start": 0, "char_end": 5},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    },
                    {
                        "citation_id": "cit-4",
                        "seg_index": 1,
                        "sefaria_ref": "External:אבני נזר על התורה",
                        "display_ref_he": "אבני נזר על התורה",
                        "requested_refs": [],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-cit-4",
                        "source_anchor": {"exact_text": 'שמעתי מכ"ק אבי', "char_start": 0, "char_end": 5},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    },
                    {
                        "citation_id": "cit-5",
                        "seg_index": 1,
                        "sefaria_ref": "External:ספר נדיר שאינו במאגרים",
                        "display_ref_he": "ספר נדיר שאינו במאגרים",
                        "requested_refs": [],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-cit-5",
                        "source_anchor": {"exact_text": "ציטוט נדיר", "char_start": 0, "char_end": 5},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    },
                ],
                "self_refs": [],
            }
            out_audit = tdir / "unresolved_work_audit.json"
            with open_sqlite(db_path, readonly=True) as conn:
                report = esr.audit_importable_unresolved_works(
                    {"vayigash-5675-02": shard_doc},
                    sqlite_conn=conn,
                    run_dir=run_dir,
                    gcs_catalog_path=gcs_path,
                    otzaria_catalog_path=otz_path,
                    out_path=out_audit,
                )
            self.assertTrue(out_audit.exists())
            self.assertEqual(report["summary"]["total_unresolved_citations"], 5)
            self.assertEqual(report["summary"]["unique_works"], 5)
            self.assertEqual(
                [x["work_title_he"] for x in report["buckets"]["already_in_sqlite_needs_recheck"]],
                ["כתובות"],
            )
            self.assertEqual(
                [x["work_title_he"] for x in report["buckets"]["partial_work_missing_loci"]],
                ["ברכות"],
            )
            self.assertEqual(
                [x["work_title_he"] for x in report["buckets"]["available_in_open_catalog_not_indexed"]],
                ["אור החיים הקדוש"],
            )
            self.assertEqual(
                [x["work_title_he"] for x in report["buckets"]["oral_or_family_tradition"]],
                ["אבני נזר"],
            )
            self.assertEqual(
                [x["work_title_he"] for x in report["buckets"]["print_only_gap"]],
                ["ספר נדיר שאינו במאגרים"],
            )

            # Verify Step 6C-ter gate in verify_stage_outputs.scan_post_merge fails on actionable buckets
            fake_data = tdir / "data"
            (fake_data / "audits").mkdir(parents=True, exist_ok=True)
            maamar_dir = fake_data / "maamarim" / "vayigash"
            maamar_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(maamar_dir / "vayigash-5675-02.json", shard_doc)
            atomic_write_json(
                fake_data / "unresolved_sources.json",
                {
                    "schema_version": "1.0.0",
                    "entries": [
                        {
                            "unresolved_id": f"unres-cit-{i}",
                            "occurrences": [{"citation_id": f"cit-{i}", "maamar_id": "vayigash-5675-02"}],
                        }
                        for i in range(1, 6)
                    ],
                },
            )
            (tdir / "local_db" / "external_sources" / "catalogs").mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                tdir / "local_db" / "external_sources" / "catalogs" / "otzaria_catalog.json",
                json.loads(otz_path.read_text(encoding="utf-8")),
            )
            nk_cache_dir = tdir / "local_db" / "nakdan_ktivmale_cache"
            nk_cache_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(nk_cache_dir / "vayigash-5675-02.json", {"maamar_id": "vayigash-5675-02", "segments": {}})
            atomic_write_json(nk_cache_dir / "vayigash-5675-03.json", {"maamar_id": "vayigash-5675-03", "segments": {}})

            atomic_write_json(run_dir / "deterministic_packets.json", [{"maamar_id": "vayigash-5675-02"}])
            atomic_write_json(
                run_dir / "typo_candidates.json",
                {"scoped_maamar_ids": ["vayigash-5675-02"], "total_candidates": 0, "candidates": []},
            )
            atomic_write_json(
                run_dir / "typo_apply_summary.json",
                {"scoped_maamar_ids": ["vayigash-5675-02"], "canary_false_accept_rate": 0.0},
            )
            atomic_write_json(run_dir / "selfref_candidates.json", {"items": []})
            atomic_write_json(run_dir / "unresolved_self_refs.json", {"items": []})

            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}),
                mock.patch.object(vso, "ROOT", tdir),
                mock.patch.object(vso, "DATA_DIR", fake_data),
                mock.patch.object(vso, "ISSUES_JSONL", run_dir / "issues.jsonl"),
                mock.patch.object(vso, "SUMMARY_MD", run_dir / "INVESTIGATION_SUMMARY.md"),
                mock.patch.object(esr, "LOCAL_DB", tdir / "local_db"),
                mock.patch.object(esr, "CATALOGS_DIR", tdir / "local_db" / "external_sources" / "catalogs"),
                mock.patch.object(
                    vso,
                    "verify_obligations_discharged",
                    return_value={"tier1_undischarged_count": 0, "tier1_undischarged": []},
                ),
            ):
                rc_pm = vso.scan_post_merge(run_dir)
            self.assertIn(rc_pm, (2, 4))
            audit_p = run_dir / "unresolved_work_audit.json"
            self.assertTrue(audit_p.exists())
            audit_doc = json.loads(audit_p.read_text(encoding="utf-8"))
            self.assertEqual(audit_doc["summary"]["actionable_work_count"], 3)

            # Homonym prefix guard & Step 6C-ter non-deadlock for already-checked non-matching citations
            with open_sqlite(db_path) as conn_w:
                bump_sqlite_corpus_epoch(conn_w)
                conn_w.execute(
                    "INSERT INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, "
                    "intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) "
                    "VALUES ('Ruth Rabbah 1:1', 'https://www.sefaria.org/Ruth_Rabbah.1.1', 'רות רבה', '', 'midrash', '', '', 'טקסט', 'טקסט', 1, 'רות רבה א:א')"
                )
                conn_w.commit()
            with open_sqlite(db_path, readonly=True) as conn_chk:
                self.assertFalse(esr._book_present_in_segments(conn_chk.cursor(), "Ruth"))
                self.assertTrue(esr._book_present_in_segments(conn_chk.cursor(), "Ruth Rabbah"))

            checked_shard = {
                "maamar_id": "vayigash-5675-03",
                "section_id": "vayigash",
                "mavo": {
                    "opening_anchor": {"sefaria_ref": "Genesis 1:1", "display_ref_he": "בראשית א׳:א׳"},
                    "kushyos": [],
                    "summary_he": "סיכום המאמר",
                },
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "מאמר חסר התאמה",
                        "source_nikud": "מַאֲמָר חֲסַר הַתְאָמָה",
                        "step_he": "כותרת צד",
                        "editorial": {"punct_edits": [], "sub_segments": []},
                    }
                ],
                "parallels": [],
                "citations": [
                    {
                        "citation_id": "cit-checked-ext",
                        "seg_index": 1,
                        "sefaria_ref": "External:אור החיים",
                        "display_ref_he": "אור החיים הקדוש",
                        "requested_refs": [],
                        "source_text_available": False,
                        "source_provider": "unavailable",
                        "unresolved_source_id": "unres-checked-ext",
                        "unavailability_category": "locus_not_matched_in_available_text",
                        "source_anchor": {"exact_text": "מאמר חסר התאמה", "char_start": 0, "char_end": 14},
                        "verification": {"status": "unconfirmed_marked_circle"},
                    }
                ],
                "self_refs": [],
            }
            fake_data2 = tdir / "data2"
            (fake_data2 / "audits").mkdir(parents=True, exist_ok=True)
            (fake_data2 / "maamarim" / "vayigash").mkdir(parents=True, exist_ok=True)
            atomic_write_json(fake_data2 / "maamarim" / "vayigash" / "vayigash-5675-03.json", checked_shard)
            atomic_write_json(
                fake_data2 / "unresolved_sources.json",
                {
                    "schema_version": "1.0.0",
                    "entries": [
                        {
                            "unresolved_id": "unres-checked-ext",
                            "checked_providers": [{"provider": "otzaria", "status": "no_confident_match"}],
                            "occurrences": [{"citation_id": "cit-checked-ext", "maamar_id": "vayigash-5675-03"}],
                        }
                    ],
                },
            )
            run_dir2 = tdir / "run_checked"
            run_dir2.mkdir(parents=True, exist_ok=True)
            atomic_write_json(run_dir2 / "deterministic_packets.json", [{"maamar_id": "vayigash-5675-03"}])
            atomic_write_json(
                run_dir2 / "typo_candidates.json",
                {"scoped_maamar_ids": ["vayigash-5675-03"], "total_candidates": 0, "candidates": []},
            )
            atomic_write_json(
                run_dir2 / "typo_apply_summary.json",
                {"scoped_maamar_ids": ["vayigash-5675-03"], "canary_false_accept_rate": 0.0},
            )
            atomic_write_json(run_dir2 / "selfref_candidates.json", {"items": []})
            atomic_write_json(run_dir2 / "unresolved_self_refs.json", {"items": []})
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir2 / "issues.jsonl")}),
                mock.patch.object(vso, "ROOT", tdir),
                mock.patch.object(vso, "DATA_DIR", fake_data2),
                mock.patch.object(vso, "ISSUES_JSONL", run_dir2 / "issues.jsonl"),
                mock.patch.object(vso, "SUMMARY_MD", run_dir2 / "INVESTIGATION_SUMMARY.md"),
                mock.patch.object(esr, "LOCAL_DB", tdir / "local_db"),
                mock.patch.object(esr, "CATALOGS_DIR", tdir / "local_db" / "external_sources" / "catalogs"),
                mock.patch.object(
                    vso,
                    "verify_obligations_discharged",
                    return_value={"tier1_undischarged_count": 0, "tier1_undischarged": []},
                ),
            ):
                rc_pm2 = vso.scan_post_merge(run_dir2)
            self.assertEqual(rc_pm2, 0)
            audit_doc2 = json.loads((run_dir2 / "unresolved_work_audit.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [x["work_title_he"] for x in audit_doc2["buckets"]["checked_no_exact_match"]],
                ["אור החיים הקדוש"],
            )

    def test_prefetch_run_index_only_threads_db_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            run_dir = tdir / "run_idx"
            run_dir.mkdir(parents=True, exist_ok=True)
            custom_db = tdir / "custom.sqlite"
            _seed_test_db(custom_db, [])
            seen_db_paths: list[tuple[Path, Path]] = []

            def _fake_index_pillars(*, prefixes: tuple[str, ...] | None = None) -> dict[str, Any]:
                seen_db_paths.append((pms.sei.DB_PATH, pms.ftr.DB_PATH))
                return {"prefixes": prefixes}

            def _fake_index_refs() -> int:
                seen_db_paths.append((pms.sei.DB_PATH, pms.ftr.DB_PATH))
                return 0

            plan_doc = {
                "whole_works_in_gcs": ["json/Talmud/Bavli/Seder Nashim/Ketubot/"],
                "targeted_sefaria_refs": ["Niddah 20b"],
            }
            atomic_write_json(run_dir / "prefetch_missing_refs_list.json", ["Niddah 20b"])
            with (
                mock.patch.object(pms.sei, "index_core_pillars", side_effect=_fake_index_pillars),
                mock.patch.object(pms.ftr, "index_cached_cited_refs", side_effect=_fake_index_refs),
            ):
                orig_sei, orig_ftr = pms.sei.DB_PATH, pms.ftr.DB_PATH
                rc = pms.run_index_only(plan_doc, run_dir, db_path=custom_db)
            self.assertEqual(rc, 0)
            self.assertEqual(seen_db_paths, [(custom_db, custom_db), (custom_db, custom_db)])
            self.assertEqual((pms.sei.DB_PATH, pms.ftr.DB_PATH), (orig_sei, orig_ftr))


if __name__ == "__main__":
    unittest.main()
