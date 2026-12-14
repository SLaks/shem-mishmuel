#!/usr/bin/env python3
"""Offline regression tests for post-Vayigash accuracy, scoping, health, BEREL & embedding cache fixes."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import assemble_and_merge as aam  # noqa: E402
import audit_corpus_health as ach  # noqa: E402
import build_compact_packets as bcp  # noqa: E402
import citation_chain_builder as ccb  # noqa: E402
import citation_zone_matcher as czm  # noqa: E402
import detect_typos as dt  # noqa: E402
import parallel_retriever as pr  # noqa: E402
import prepare_blind_batches as pbb  # noqa: E402
import semantic_embeddings as se  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
from smlib.citation_matcher import is_coarse_tanach_ref, parse_coarse_tanach_bounds  # noqa: E402
from smlib.citation_scorer import CitationCorpusContext, score_citation, should_auto_accept  # noqa: E402
from smlib.hebrew_text import canonicalize_pointed_hebrew_key  # noqa: E402
from smlib.io import open_sqlite  # noqa: E402


def _create_min_sefaria_db(db_path: Path, rows: list[tuple[str, str, str, str, str]]) -> None:
    """Create minimal offline `segments` + FTS5 + `seg_he_refs` SQLite DB."""
    with open_sqlite(db_path) as con:
        con.execute(
            """CREATE TABLE segments (
                sefaria_ref TEXT PRIMARY KEY,
                he_ref TEXT,
                book_he TEXT,
                category TEXT,
                intellectual_stream TEXT,
                he_text TEXT,
                he_consonants TEXT,
                word_count INTEGER,
                chronology_tier INTEGER,
                era_year INTEGER,
                sefaria_url TEXT
            )"""
        )
        con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
        con.execute("CREATE TABLE cocitations (anchor_ref TEXT, target_ref TEXT)")
        con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
        for sref, he_ref, cat, stream, he_text in rows:
            cons = czm.norm_cons(he_text)
            wc = len(cons.split())
            con.execute(
                "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
                (
                    sref,
                    he_ref,
                    he_ref.split()[0] if he_ref else "",
                    cat,
                    stream,
                    he_text,
                    cons,
                    wc,
                    f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}",
                ),
            )
            con.execute("INSERT INTO seg_he_refs VALUES (?, ?)", (sref, he_ref))
            con.execute("INSERT INTO segments_fts VALUES (?, ?)", (sref, cons))
        con.commit()


class TestPostVayigashFixes(unittest.TestCase):
    def test_canonicalize_pointed_hebrew_key_and_nikud_outlier_collapsing(self) -> None:
        # Different combining-mark ordering on שְׂ vs שְׂ and kamatz vs kamatz-katan
        s1 = "י\u05b4ש\u05c2\u05b0ר\u05b8א\u05b5ל"
        s2 = "י\u05b4ש\u05b0\u05c2ר\u05b8א\u05b5ל"
        self.assertNotEqual(s1, s2)
        self.assertEqual(canonicalize_pointed_hebrew_key(s1), canonicalize_pointed_hebrew_key(s2))
        self.assertEqual(
            canonicalize_pointed_hebrew_key("כ\u05bc\u05b8ל"), canonicalize_pointed_hebrew_key("כ\u05bc\u05c7ל")
        )

        shards = {}
        for i in range(1, 6):
            mid = f"vayigash-567{i}-01"
            pointed_first = s1 if i < 5 else s2
            shards[mid] = {
                "maamar_id": mid,
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "בני ישראל הם",
                        "source_nikud": f"ב\u05bc\u05b0נ\u05b5י {pointed_first} ה\u05b5ם",
                    }
                ],
            }
        self.assertEqual(ach.audit_global_nikud_consistency(shards), [])

    def test_coarse_tanach_detection_resolution_and_scorer(self) -> None:
        self.assertTrue(is_coarse_tanach_ref("Genesis 44"))
        self.assertTrue(is_coarse_tanach_ref("Psalms 118"))
        self.assertTrue(is_coarse_tanach_ref("Genesis 41:1-44:17"))
        self.assertTrue(is_coarse_tanach_ref("Genesis 44:1-17"))
        self.assertFalse(is_coarse_tanach_ref("Genesis 43:27"))
        self.assertFalse(is_coarse_tanach_ref("Genesis 45:4-5"))
        self.assertFalse(is_coarse_tanach_ref("Zechariah 9:13-14"))
        self.assertFalse(is_coarse_tanach_ref("Rashi on Genesis 44:1"))
        self.assertFalse(is_coarse_tanach_ref("Shabbat 21b"))
        self.assertEqual(parse_coarse_tanach_bounds("Genesis 41:1-44:17"), ("Genesis", 41, 1, 44, 17))
        self.assertEqual(parse_coarse_tanach_bounds("Genesis 44"), ("Genesis", 44, 1, 44, 999))

        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sef.sqlite"
            rows = [
                ("Genesis 41:1-44:17", "בראשית מא:א-מד:יז", "tanach", "parshanut_aggadah", "ויהי מקץ שנתיים ימים"),
                (
                    "Genesis 43:27",
                    "בראשית מג:כז",
                    "tanach",
                    "parshanut_aggadah",
                    "וישאל להם לשלום ויאמר השלום אביכם הזקן אשר אמרתם העודנו חי",
                ),
                (
                    "Genesis 44",
                    "בראשית מד",
                    "tanach",
                    "parshanut_aggadah",
                    "ויצו את אשר על ביתו לאמר מלא את אמתחות האנשים",
                ),
                (
                    "Genesis 44:34",
                    "בראשית מד:לד",
                    "tanach",
                    "parshanut_aggadah",
                    "כי איך אעלה אל אבי והנער איננו אתי פן אראה ברע",
                ),
            ]
            _create_min_sefaria_db(db_p, rows)
            with open_sqlite(db_p, readonly=True) as con:
                res1 = czm.resolve_coarse_tanach_ref(con, "Genesis 41:1-44:17", "אביכם הזקן אשר אמרתם העודנו חי")
                self.assertIsNotNone(res1)
                assert res1 is not None
                self.assertEqual(res1[0], "Genesis 43:27")

                res2 = czm.resolve_coarse_tanach_ref(con, "Genesis 44", "אעלה אל אבי והנער איננו אתי")
                self.assertIsNotNone(res2)
                assert res2 is not None
                self.assertEqual(res2[0], "Genesis 44:34")

                doc = {
                    "maamar_id": "vayigash-5676-02",
                    "segments": [{"seg_index": 2, "source_raw": "אביכם הזקן אשר אמרתם העודנו חי"}],
                    "citations": [
                        {
                            "citation_id": "cit-vayigash-5676-02-01",
                            "seg_index": 2,
                            "source_anchor": {
                                "char_start": 0,
                                "char_end": 32,
                                "exact_text": "אביכם הזקן אשר אמרתם העודנו חי",
                            },
                            "category": "tanach",
                            "citation_mode": "direct_quote",
                            "sefaria_ref": "Genesis 41:1-44:17",
                            "display_ref_he": "בראשית מ״א:א׳–מ״ד:י״ז",
                            "canonical_excerpt_he": "ויהי מקץ שנתיים ימים",
                            "source_text_available": True,
                            "source_provider": "sefaria",
                            "verification": {"status": "verified_exact", "audit_id": "aud-1"},
                        }
                    ],
                }
                audits = {
                    "aud-1": {"audit_id": "aud-1", "blind_inputs": {"candidate_sefaria_ref": "Genesis 41:1-44:17"}}
                }
                self.assertTrue(
                    ccb.resolve_coarse_tanach_citations(doc, con.cursor(), audits_by_id=audits, lic_resolver=None)
                )
                self.assertEqual(doc["citations"][0]["sefaria_ref"], "Genesis 43:27")
                self.assertEqual(audits["aud-1"]["blind_inputs"]["candidate_sefaria_ref"], "Genesis 43:27")

            ctx = CitationCorpusContext.from_sqlite(db_p, needed_refs={"Genesis 41:1-44:17"})
            coarse_cit = {
                "citation_id": "c1",
                "seg_index": 2,
                "source_anchor": {"char_start": 0, "char_end": 32, "exact_text": "אביכם הזקן אשר אמרתם העודנו חי"},
                "category": "tanach",
                "citation_mode": "direct_quote",
                "sefaria_ref": "Genesis 41:1-44:17",
                "display_ref_he": "בראשית מ״א:א׳–מ״ד:י״ז",
                "canonical_excerpt_he": "אביכם הזקן אשר אמרתם העודנו חי",
                "source_text_available": True,
                "verification": {"method": "deterministic_ngram"},
            }
            from smlib.io import open_readonly_or_empty_sqlite

            with open_readonly_or_empty_sqlite(":memory:") as _sc_con:
                sc = score_citation(
                    coarse_cit,
                    "אביכם הזקן אשר אמרתם העודנו חי",
                    {"maamar_id": "m1", "title": {}, "mavo": {}, "segments": []},
                    ctx,
                    sqlite_conn=_sc_con,
                )
            self.assertIn("MULTI_CHAPTER_SPAN", sc["action_flags"])
            ok, _reason = should_auto_accept(coarse_cit, sc)
            self.assertFalse(ok)

    def test_fts_scan_blocks_late_works_and_short_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "sef.sqlite"
            rows = [
                (
                    "Torah Temimah on Torah, Exodus 20:7:7",
                    "תורה תמימה שמות כ:ז",
                    "acharonim_chassidus",
                    "classic_chassidus",
                    "ממנו ומכל העולם כולו וזה הענין",
                ),
                (
                    "Be'er Mayim Chaim, Genesis 37:24:1",
                    "באר מים חיים בראשית לז:כד",
                    "acharonim_chassidus",
                    "classic_chassidus",
                    "על פי מאמר הנורא הזה בזכות אבות",
                ),
                (
                    "Rashi on Genesis 44:18:1",
                    'רש"י בראשית מד:יח',
                    "rishonim",
                    "parshanut_aggadah",
                    "דברים הקשים כגידים ונכנס בלבו של יוסף",
                ),
            ]
            _create_min_sefaria_db(db_p, rows)
            with open_sqlite(db_p, readonly=True) as con:
                seg_late = "הנה ממנו ומכל העולם כולו וזה הענין מפורש היטב וגם על פי מאמר הנורא"
                toks = czm.tokenize_raw(seg_late)
                zones = czm.partition_citation_zones(seg_late, toks)
                hits = czm.scan_fts_candidates_in_segment(con, seg_late, zones, toks)
                refs = {h["sefaria_ref"] for h in hits}
                self.assertNotIn("Torah Temimah on Torah, Exodus 20:7:7", refs)
                self.assertNotIn("Be'er Mayim Chaim, Genesis 37:24:1", refs)

                seg_rashi = 'ופירש"י דברים הקשים כגידים ונכנס בלבו של יוסף הצדיק'
                t2 = czm.tokenize_raw(seg_rashi)
                z2 = czm.partition_citation_zones(seg_rashi, t2)
                hits2 = czm.scan_fts_candidates_in_segment(con, seg_rashi, z2, t2)
                self.assertTrue(any(h["sefaria_ref"] == "Rashi on Genesis 44:18:1" for h in hits2))

    def test_option_c_blind_gate_blocks_escalate_and_respects_blind_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            db_p = tdir / "sef.sqlite"
            run_dir = tdir / "run_test"
            run_dir.mkdir(parents=True)
            rows = [
                (
                    "Torah Temimah on Torah, Exodus 20:7:7",
                    "תורה תמימה שמות כ:ז",
                    "acharonim_chassidus",
                    "classic_chassidus",
                    "ממנו ומכל העולם כולו וזה הי",
                ),
                (
                    "Peri Tzadik, The Fifteenth of Av 4:2",
                    "פרי צדיק טו באב ד:ב",
                    "acharonim_chassidus",
                    "izhbitz_radzin_lublin",
                    "וכבר דברנו מזה בענין קדושת ישראל",
                ),
                (
                    "Rashi on Genesis 44:18:1",
                    'רש"י בראשית מד:יח',
                    "rishonim",
                    "parshanut_aggadah",
                    "בי אדוני דברים הקשים כגידים ונאמר בתורה הקדושה",
                ),
            ]
            _create_min_sefaria_db(db_p, rows)

            s_raw = "ופירש\"י בי אדוני דברים הקשים כגידים, וגם ממנו ומכל העולם כולו וזה הי', ועוד וכבר דברנו מזה."
            packets = [
                {
                    "maamar_id": "vayigash-5675-01",
                    "volume_id": "vol1",
                    "section_id": "vayigash",
                    "section_type": "parsha",
                    "section_title_he": "ויגש",
                    "section_order": 11,
                    "sefaria_book_ref": "Shem MiShmuel, Vayigash",
                    "sequence_in_year": 1,
                    "year": {"hebrew": 'תרע"ה', "numeric": 5675, "historical_era": "early", "era_label_he": "מוקדם"},
                    "occasion": {"tags": ["shabbos"], "label_he": "שבת"},
                    "dibur_hamatchil_he": "ויגש אליו יהודה",
                    "sefaria_ref": "Shem MiShmuel, Vayigash 5",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Vayigash.5",
                    "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
                    "candidate_parallels": [],
                    "segments": [
                        {
                            "seg_index": 1,
                            "sefaria_segment_ref": "Shem MiShmuel, Vayigash 5:1",
                            "source_raw": s_raw,
                            "source_nikud": s_raw,
                            "is_year_header": False,
                            "rashei_tevos": [],
                        }
                    ],
                    "candidate_citations": [
                        {
                            "seg_index": 1,
                            "source_anchor": {
                                "char_start": s_raw.index("ממנו"),
                                "char_end": s_raw.index("ממנו") + len("ממנו ומכל העולם כולו וזה הי'"),
                                "exact_text": "ממנו ומכל העולם כולו וזה הי'",
                            },
                            "category": "acharonim_chassidus",
                            "display_ref_he": "תורה תמימה שמות כ:ז",
                            "sefaria_ref": "Torah Temimah on Torah, Exodus 20:7:7",
                            "sefaria_url": "https://www.sefaria.org/Torah_Temimah",
                            "canonical_excerpt_he": "ממנו ומכל העולם כולו וזה הי",
                            "ngram_overlap": 0.99,
                            "unconfirmed_external": False,
                        },
                        {
                            "seg_index": 1,
                            "source_anchor": {
                                "char_start": s_raw.index("וכבר"),
                                "char_end": s_raw.index("וכבר") + len("וכבר דברנו מזה"),
                                "exact_text": "וכבר דברנו מזה",
                            },
                            "category": "acharonim_chassidus",
                            "display_ref_he": "פרי צדיק טו באב",
                            "sefaria_ref": "Peri Tzadik, The Fifteenth of Av 4:2",
                            "sefaria_url": "https://www.sefaria.org/Peri_Tzadik",
                            "canonical_excerpt_he": "וכבר דברנו מזה",
                            "ngram_overlap": 0.99,
                            "unconfirmed_external": False,
                        },
                    ],
                }
            ]
            (run_dir / "deterministic_packets.json").write_text(
                json.dumps(packets, ensure_ascii=False), encoding="utf-8"
            )

            with (
                mock.patch.object(pbb, "DB_PATH", db_p),
                mock.patch.object(sys, "argv", ["prepare_blind_batches.py", "--run-dir", str(run_dir)]),
            ):
                rc = pbb.main()
            self.assertEqual(rc, 0)

            key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
            self.assertEqual(key_doc["deterministic_audits"], [])
            real_items = [m for m in key_doc["internal_mapping"].values() if not m["is_canary"]]
            canary_items = [m for m in key_doc["internal_mapping"].values() if m["is_canary"]]
            self.assertEqual(len(real_items), 2)
            self.assertTrue(len(canary_items) >= 2)
            # Citation-only blind batch must inject citation-shaped canaries with anchors
            self.assertTrue(all(m["connection_class"] == "citation" for m in canary_items))
            b1 = json.loads((run_dir / "blind_batches" / "blind_01.json").read_text(encoding="utf-8"))
            flat_items = [it for env in b1 for it in env["items"]]
            self.assertTrue(all("anchor" in it and it["cls"] == "cit" for it in flat_items))

            # Verify assemble_and_merge.compile_run_shards respects blind rejections even when ov=0.99
            auth_dir = run_dir / "authored"
            auth_dir.mkdir()
            (auth_dir / "authored_01.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "vayigash-5675-01",
                            "hdr": "כותרת מאמר ויגש",
                            "mavo": {
                                "sum": "סיכום קצר וארוך מספיק לבדיקת שער האימות העיוור בהרכבה",
                                "k": [],
                                "yesod": {"st": "יסוד המאמר בהבנת עבודת השם בדבקות", "roots": ["סוכטשוב"]},
                                "avodah": "עבודת האדם לברר דרכו בתורה",
                            },
                            "segs": [
                                {"s": 1, "r": "opening_quote", "rk": [], "step": "דברי רש״י בפתיחת הפרשה", "gl": []}
                            ],
                            "tops": [
                                {"term": "ויגש אליו", "facet": "yosf_and_shvatim", "segs": [1], "ang": "עמידת יהודה"}
                            ],
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            verdicts_dir = run_dir / "blind_verdicts"
            verdicts_dir.mkdir()
            verdicts = [
                {
                    "bid": bid,
                    "src_claim": "קטע זה דן בפתיחת המאמר ללא מקור",
                    "tgt_claim": "המקור שהובא אינו תואם לעניין",
                    "v": "rejected",
                }
                for bid in key_doc["internal_mapping"]
            ]
            (verdicts_dir / "verdicts_01.json").write_text(json.dumps(verdicts, ensure_ascii=False), encoding="utf-8")

            with mock.patch.object(aam, "DATA_DIR", tdir / "data"), mock.patch.object(aam, "DB_PATH", db_p):
                shards_out, _auds, _tops = aam.compile_run_shards(run_dir)
            self.assertEqual(len(shards_out), 1)
            self.assertEqual(shards_out[0]["citations"], [])

    def test_build_compact_packets_omits_c_pars_by_default(self) -> None:
        pkt = {
            "maamar_id": "vayigash-5671-01",
            "section_title_he": "ויגש",
            "year": {"hebrew": 'תרע"א'},
            "occasion": {"label_he": "שבת"},
            "segments": [{"seg_index": 1, "source_raw": "אין שום דבר ארוך מדי כאן", "is_year_header": False}],
            "candidate_citations": [],
            "candidate_parallels": [],
        }
        lean_default = bcp._build_lean_author_item(pkt)
        self.assertNotIn("c_pars", lean_default)

        pkt["candidate_parallels"] = [
            {
                "cand_id": "p1",
                "sefaria_ref": "Sefat Emet, Genesis 44:18",
                "seg_index": 1,
                "sefer_he": "שפת אמת",
                "intellectual_stream": "kotzk_gur_peshischa",
                "display_ref_he": "שפת אמת ויגש",
                "target_excerpt_he": "ביאור עמוק",
            }
        ]
        lean_with = bcp._build_lean_author_item(pkt)
        self.assertIn("c_pars", lean_with)

    def test_parallel_retriever_auto_scope_all_shards_and_backfill_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_root = tdir / "maamarim"
            (shards_root / "vayigash").mkdir(parents=True)
            (shards_root / "chanukah").mkdir(parents=True)
            for sec in ("vayigash", "chanukah"):
                (shards_root / sec / f"{sec}-5671-01.json").write_text(
                    json.dumps(
                        {
                            "maamar_id": f"{sec}-5671-01",
                            "section_id": sec,
                            "segments": [{"seg_index": 1, "source_raw": "תוכן המאמר"}],
                            "parallels": [],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            run_dir = tdir / "run_vg"
            run_dir.mkdir()
            (run_dir / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "vayigash"}]}), encoding="utf-8"
            )
            # Pre-seed Step 5A key and prior Pass 1 parallel artifacts
            (run_dir / "blind_internal_key.json").write_text('{"keep": true}', encoding="utf-8")
            (run_dir / "candidates.json").write_text("{}", encoding="utf-8")
            (run_dir / "parallel_blind_internal_key.json").write_text("{}", encoding="utf-8")

            seen_scopes: list[list[str]] = []

            def _fake_retrieve(units, **_kwargs):
                seen_scopes.append([u["maamar_id"] for u in units])
                return ({u["maamar_id"]: [] for u in units}, [])

            with (
                mock.patch.object(pr, "SHARDS_DIR", shards_root),
                mock.patch.object(pr, "retrieve_candidates_for_units", side_effect=_fake_retrieve),
            ):
                # Default auto-scopes to range_plan.json (vayigash only)
                pr.cmd_retrieve(run_dir)
                self.assertEqual(seen_scopes[-1], ["vayigash-5671-01"])

                # --all-shards scans full corpus
                pr.cmd_retrieve(run_dir, all_shards=True)
                self.assertEqual(sorted(seen_scopes[-1]), ["chanukah-5671-01", "vayigash-5671-01"])

                # Backfill archives prior parallel pass without touching blind_internal_key.json
                pr.cmd_retrieve(run_dir, backfill_zero_parallels=True)
                self.assertTrue((run_dir / "blind_internal_key.json").exists())
                self.assertTrue(
                    (run_dir / "parallel_pass_archive" / "pass_01" / "parallel_blind_internal_key.json").exists()
                )

    def test_temporal_selfref_cli_auto_scopes_and_all_shards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run_vg"
            run_dir.mkdir()
            (run_dir / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "vayigash"}]}), encoding="utf-8"
            )
            calls: list[bool] = []

            def _fake_prep(_run_dir, *, all_shards=False, **_kwargs):
                calls.append(not all_shards)
                return []

            with mock.patch.object(tsr, "prepare_inline_selfref_candidates", side_effect=_fake_prep):
                with mock.patch.object(
                    sys, "argv", ["temporal_selfref_resolver.py", "--prepare-candidates", "--run-dir", str(run_dir)]
                ):
                    self.assertEqual(tsr.main(), 0)
                with mock.patch.object(
                    sys,
                    "argv",
                    ["temporal_selfref_resolver.py", "--prepare-candidates", "--all-shards", "--run-dir", str(run_dir)],
                ):
                    self.assertEqual(tsr.main(), 0)
            self.assertEqual(calls, [True, False])

    def test_audit_corpus_health_recognizes_nakdan_raw_caches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards_dir = tdir / "shards"
            (shards_dir / "vayigash").mkdir(parents=True)
            (shards_dir / "vayigash" / "vayigash-5671-01.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "vayigash-5671-01",
                        "section_id": "vayigash",
                        "provenance": {"sefaria_ref": "Shem MiShmuel, Vayigash 3"},
                        "segments": [],
                        "citations": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cache_dir = tdir / "legacy_cache"
            nakdan_dir = tdir / "sefaria_raw" / "nakdan"
            nakdan_dir.mkdir(parents=True)
            (nakdan_dir / "nakdan_vayigash_003.json").write_text("{}", encoding="utf-8")

            rep = ach.run_corpus_health_audit(
                shards_dir=shards_dir,
                sqlite_path=tdir / "missing.sqlite",
                cache_dir=cache_dir,
                nakdan_dir=nakdan_dir,
                report_path=None,
                write=False,
            )
            self.assertEqual(rep["dicta_cache"]["cached_shards"], 1)
            self.assertEqual(rep["dicta_cache"]["missing_count"], 0)

    def test_query_embedding_cache_hits_and_misses(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            cache_p = tdir / "qcache.sqlite"
            cfg = se.EmbeddingSearchConfig(model_name="mock/model", embed_dim=4, use_e5_prefix=False)
            encode_calls = {"n": 0}

            def _fake_batch(_model, texts, *, batch_size=32, prompt_name=None):
                encode_calls["n"] += 1
                out = []
                for idx, _t in enumerate(texts):
                    v = np.array([1.0, float(idx + 1), 0.0, 0.0], dtype=np.float32)
                    out.append(v / np.linalg.norm(v))
                return np.stack(out)

            # Non-default DB_PATH must return None from _resolve_query_cache_path
            with mock.patch.object(se, "DB_PATH", tdir / "other.sqlite"):
                self.assertIsNone(se._resolve_query_cache_path(None))

            with (
                mock.patch.object(se, "_get_cached_model", return_value=object()) as mock_get_model,
                mock.patch.object(se, "_encode_text_batch", side_effect=_fake_batch),
            ):
                m1 = se.encode_queries(["טקסט ראשון", "טקסט שני"], config=cfg, cache_path=cache_p)
                self.assertEqual(m1.shape, (2, 4))
                self.assertEqual(encode_calls["n"], 1)
                self.assertEqual(mock_get_model.call_count, 1)

            # Pure cache hit must never load model or re-encode
            with (
                mock.patch.object(se, "_get_cached_model", side_effect=AssertionError("should not load model")),
                mock.patch.object(se, "_encode_text_batch", side_effect=AssertionError("should not encode")),
            ):
                m2 = se.encode_queries(["טקסט שני", "טקסט ראשון"], config=cfg, cache_path=cache_p)
                self.assertEqual(m2.shape, (2, 4))
                np.testing.assert_allclose(m2[0], m1[1], atol=1e-2)
                np.testing.assert_allclose(m2[1], m1[0], atol=1e-2)

    def test_berel_attested_precision_config(self) -> None:
        cfg = dt.TypoDetectionConfig()
        self.assertGreater(cfg.berel_triage_threshold, 0.85)
        self.assertGreater(cfg.berel_attested_threshold, cfg.berel_triage_threshold)
        self.assertGreater(cfg.berel_common_word_threshold, cfg.berel_attested_threshold)


if __name__ == "__main__":
    unittest.main()
