#!/usr/bin/env python3
"""Regression tests for T0/T2 bug fixes across graph building, validation, splitting,
cleanup, docs verification, and legacy tools (runs under both standard and `python -O`)."""

from __future__ import annotations

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
LEGACY_DIR = SCRIPTS_DIR / "legacy"
SCHEMA_DIR = ROOT / "schema"
for p in (str(SCRIPTS_DIR), str(LEGACY_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_beit_midrash_graph as bmg
import build_external_cocitations as bec
import clean_corpus_glosses as ccg
import collect_blind_verdicts as cbv
import maamar_splitter as ms
import rashei_tevos_resolver as rtr
import validate_batch as vb
import validate_data as vd
import verify_docs as vdocs


def _make_schema_shard(
    mid: str,
    *,
    section_id: str = "vayeshev",
    yr_he: str = 'תרע"ה',
    yr_num: int = 5675,
    header_he: str = 'לשנת תרע"ה',
    seg_raw: str = "וישב יעקב בארץ מגורי אביו משל למלך שבנו הרחיק ללכת ועל נגיד עוד ענין גדול.",
) -> dict:
    """Build a minimal maamar shard strictly conforming to `schema/maamar.schema.json`."""
    raw = seg_raw
    w0 = raw.split()[0]
    w_len = len(w0)
    cits = [
        {
            "citation_id": f"cit-{mid}-001",
            "seg_index": 1,
            "source_anchor": {"char_start": 0, "char_end": w_len, "exact_text": w0},
            "category": "tanach",
            "citation_mode": "paraphrase",
            "usage_role": "opening_catalyst",
            "display_ref_he": "בראשית ל״ז:א׳",
            "sefaria_ref": "Genesis 37:1",
            "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
            "canonical_excerpt_he": "וישב יעקב בארץ מגורי אביו בארץ כנען.",
            "source_text_available": True,
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.99,
                "audit_id": "aud-test-001",
            },
        },
        {
            "citation_id": f"cit-{mid}-002",
            "seg_index": 1,
            "source_anchor": {"char_start": 0, "char_end": w_len, "exact_text": w0},
            "category": "rishonim",
            "citation_mode": "paraphrase",
            "usage_role": "proof_text",
            "display_ref_he": 'רמב"ם הלכות שבת א׳:א׳',
            "sefaria_ref": "Mishneh Torah, Sabbath 1:1",
            "sefaria_url": "https://www.sefaria.org/Mishneh_Torah%2C_Sabbath.1.1",
            "canonical_excerpt_he": "שביתת עשור מלאכה היא מצוות עשה.",
            "source_text_available": True,
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.95,
                "audit_id": "aud-test-001",
            },
        },
        {
            "citation_id": f"cit-{mid}-003",
            "seg_index": 1,
            "source_anchor": {"char_start": 0, "char_end": w_len, "exact_text": w0},
            "category": "tanach",
            "citation_mode": "paraphrase",
            "usage_role": "proof_text",
            "display_ref_he": "תהלים י״ט:ב׳",
            "sefaria_ref": "Psalms 19:2",
            "sefaria_url": "https://www.sefaria.org/Psalms.19.2",
            "canonical_excerpt_he": "השמים מספרים כבוד אל.",
            "source_text_available": True,
            "verification": {
                "status": "verified_exact",
                "method": "deterministic_ngram",
                "confidence": 0.96,
                "audit_id": "aud-test-001",
            },
        },
    ]
    pars = [
        {
            "parallel_id": f"par-{mid}-001",
            "tier": "iyun",
            "seg_index": 1,
            "dibur_hamatchil_he": "וישב יעקב",
            "target_work": {
                "sefer_he": 'חידושי הרי"ם',
                "author_he": 'רבי יצחק מאיר אלתר מגור (בעל חידושי הרי"ם)',
                "intellectual_stream": "kotzk_gur_peshischa",
                "stream_label_he": "קוצק – גור – פשיסחא",
            },
            "display_ref_he": 'חידושי הרי"ם על התורה, וישב א׳',
            "sefaria_ref": "Chiddushei HaRim on Torah, Vayeshev 1",
            "sefaria_url": "https://www.sefaria.org/Chiddushei_HaRim_on_Torah",
            "target_excerpt_he": "עניין ישיבת יעקב בשלווה.",
            "relationship_type": "parallel_synthesis",
            "shared_anchors": ["Genesis 37:1"],
            "footnote_he": "בשפת אמת מבואר שהצדיקים מבקשים שלווה רק כדי להוסיף עבודה.",
            "verification": {
                "status": "verified",
                "audit_id": "aud-test-p1",
                "blind_scores": {
                    "shared_anchor": 1,
                    "conceptual_depth": 4,
                    "pedagogical_value": 3,
                    "total": 8,
                },
                "blind_target_thesis_he": "שלוות הצדיקים להוספת עבודה.",
            },
        },
        {
            "parallel_id": f"par-{mid}-002",
            "tier": "ayen_od",
            "seg_index": 1,
            "dibur_hamatchil_he": "משל למלך",
            "target_work": {
                "sefer_he": "אבני נזר",
                "author_he": "רבי אברהם בורנשטיין מסוכטשוב",
                "intellectual_stream": "sochatchov_avnei_nezer",
                "stream_label_he": "סוכטשוב – אבני נזר",
            },
            "display_ref_he": "אבני נזר וישב",
            "sefaria_ref": "Otzaria:אבני נזר א",
            "sefaria_url": "",
            "target_excerpt_he": "שורש הישיבה בבינה.",
            "relationship_type": "lineage_root",
            "shared_anchors": ["Genesis 37:1"],
            "footnote_he": "מרן בעל השם משמואל ממשיך כאן את יסוד אביו בעל האבני נזר.",
            "verification": {
                "status": "verified",
                "audit_id": "aud-test-p2",
                "blind_scores": {
                    "shared_anchor": 1,
                    "conceptual_depth": 3,
                    "pedagogical_value": 2,
                    "total": 6,
                },
                "blind_target_thesis_he": "דין הלכתי והשורש בבינה.",
            },
        },
    ]
    return {
        "schema_version": "1.0.0",
        "maamar_id": mid,
        "volume_id": "bereishis",
        "section_id": section_id,
        "sequence_in_year": 1,
        "year": {
            "hebrew": yr_he,
            "numeric": yr_num,
            "historical_era": "pre_wwi_sochatchov",
            "era_label_he": "קודם מלחמת העולם הראשונה",
        },
        "occasion": {"tags": ["shabbos_parsha"], "label_he": "פרשת וישב"},
        "title": {"header_he": header_he, "dibur_hamatchil_he": "וישב יעקב"},
        "provenance": {
            "sefaria_ref": "Shem MiShmuel, Vayeshev 1",
            "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel",
            "source_version_title": "Shem MiShmuel Hebrew Edition",
        },
        "mavo": {
            "summary_he": "ביסוס דרכו של השם משמואל בעניין בירור השלווה והשליחות בעולם.",
            "opening_anchor": {
                "display_ref_he": "בראשית ל״ז:א׳",
                "sefaria_ref": "Genesis 37:1",
                "sefaria_url": "https://www.sefaria.org/Genesis.37.1",
                "focus_quote_he": "וישב יעקב בארץ מגורי אביו",
            },
            "kushyos": [
                {
                    "kushya_id": "k1",
                    "label_he": "קושיא",
                    "question_he": "מדוע ביקש יעקב לישב בשלווה בלא רוגזו של יוסף?",
                    "raised_in_seg": 1,
                    "resolved_in_segs": [1],
                }
            ],
            "core_yesod": {
                "statement_he": "השלווה האמיתית של הצדיק אינה בריחה מן המלחמה אלא הכנה להמשכת הקדושה לכל סביבותיו.",
                "intellectual_roots": ["תורת רש״י והמדרש", "שפת אמת וגישת פשיסחא"],
            },
            "avodah_takeaway_he": "לזכך את המנוחה כך שתיהפך לכלי להארת הכלל.",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Vayeshev 1:1",
                "discourse_role": "opening_quote",
                "source_raw": raw,
                "source_nikud": raw,
                "rashei_tevos": [],
            }
        ],
        "citations": cits,
        "parallels": pars,
        "theme_memberships": [],
    }


class TestBuildGraphRegressions(unittest.TestCase):
    def test_short_excerpt_word_boundary_never_cuts_mid_word(self) -> None:
        text = "אחד שתיים שלוש ועל נגיד עוד מילה ארוכה"
        excerpt = bmg._short_excerpt(text, 0, 19)
        self.assertNotIn("ועל נ", excerpt)
        self.assertTrue(excerpt.endswith(("ועל", "שלוש")))

    def test_build_graph_populates_canonical_year_across_all_5_layers(self) -> None:
        d1 = _make_schema_shard("vayeshev-5675-01", yr_he='תרע"ה', yr_num=5675)
        d2 = _make_schema_shard("vayeshev-5676-01", yr_he='תרע"ו', yr_num=5676)
        shard_docs = {"vayeshev-5675-01": d1, "vayeshev-5676-01": d2}
        maamar_schema = json.loads((SCHEMA_DIR / "maamar.schema.json").read_text(encoding="utf-8"))
        graph_schema = json.loads((SCHEMA_DIR / "graph.schema.json").read_text(encoding="utf-8"))

        shard_errs = vd.ValidationErrorList()
        for mid, sdoc in shard_docs.items():
            vd.validate_against_schema(sdoc, maamar_schema, maamar_schema, mid, shard_errs)
        self.assertEqual(shard_errs.errors, [])

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "graph.json"
            missing_db = Path(tmp) / "missing.sqlite"
            doc = bmg.build_graph(shard_docs, db_path=missing_db, out_path=out_path)

            errs = vd.ValidationErrorList()
            vd.validate_against_schema(doc, graph_schema, graph_schema, "graph", errs)
            self.assertEqual(errs.errors, [])

            self.assertTrue(doc["kushya_matrix"])
            self.assertTrue(doc["mashal_index"])
            self.assertTrue(doc["lineage_triads"])
            self.assertTrue(doc["rare_pair_bridges"])
            self.assertTrue(doc["halacha_bridge_graph"])

            for section_key in ("kushya_matrix", "mashal_index", "halacha_bridge_graph"):
                for entry in doc[section_key]:
                    for occ in entry["occurrences"]:
                        self.assertNotEqual(occ["year_he"], "")
                        self.assertIn(occ["year_he"], {'תרע"ה', 'תרע"ו'})
                        if "year_num" in occ:
                            self.assertIn(occ["year_num"], (5675, 5676))

            for triad in doc["lineage_triads"]:
                self.assertIn(triad["year_he"], {'תרע"ה', 'תרע"ו'})

            for rpb in doc["rare_pair_bridges"]:
                for occ in rpb["maamar_occurrences"]:
                    self.assertIn(occ["year_he"], {'תרע"ה', 'תרע"ו'})


class TestValidateDataAndBatchRegressions(unittest.TestCase):
    def test_validate_against_schema_rejects_unsupported_constructs(self) -> None:
        errs = vd.ValidationErrorList()
        with self.assertRaises(ValueError):
            vd.validate_against_schema({}, {"allOf": [{"type": "object"}]}, {}, "x", errs)
        with self.assertRaises(ValueError):
            vd.validate_against_schema("a", {"type": ["string", "null"]}, {}, "x", errs)
        with self.assertRaises(ValueError):
            vd.validate_against_schema(
                "a",
                {"$ref": "#/definitions/s", "minLength": 1},
                {"definitions": {"s": {"type": "string"}}},
                "x",
                errs,
            )

    def test_validate_data_strip_nikud_preserves_maqaf(self) -> None:
        pointed = "ב\u05bc\u05b0נ\u05b5י\u05beי\u05b4ש\u05c2\u05b0ר\u05b8א\u05b5ל"
        self.assertEqual(vd.strip_nikud(pointed), "בני\u05beישראל")

    def test_validate_graph_integrity_catches_all_5_section_year_mismatches(self) -> None:
        d1 = _make_schema_shard("vayeshev-5675-01", yr_he='תרע"ה', yr_num=5675)
        d2 = _make_schema_shard("vayeshev-5676-01", yr_he='תרע"ו', yr_num=5676)
        shard_docs = {"vayeshev-5675-01": d1, "vayeshev-5676-01": d2}
        all_cits = {c["citation_id"]: (mid, c) for mid, doc in shard_docs.items() for c in doc["citations"]}
        all_pars = {p["parallel_id"]: (mid, p) for mid, doc in shard_docs.items() for p in doc["parallels"]}

        with tempfile.TemporaryDirectory() as tmp:
            clean_graph = bmg.build_graph(
                shard_docs,
                db_path=Path(tmp) / "missing.sqlite",
                out_path=Path(tmp) / "graph.json",
            )

        # Clean build passes all graph integrity & year-parity checks
        errs_ok = vd.ValidationErrorList()
        vd.validate_graph_integrity(clean_graph, shard_docs, all_cits, all_pars, errs_ok)
        self.assertEqual(errs_ok.errors, [])

        # Corrupting year metadata in any of the 5 sections is caught deterministically
        corruptors = [
            ("kushya_matrix", lambda g: g["kushya_matrix"][0]["occurrences"][0].update({"year_he": "", "year_num": 0})),
            ("mashal_index", lambda g: g["mashal_index"][0]["occurrences"][0].update({"year_he": ""})),
            ("lineage_triads", lambda g: g["lineage_triads"][0].update({"year_he": ""})),
            ("rare_pair_bridges", lambda g: g["rare_pair_bridges"][0]["maamar_occurrences"][0].update({"year_he": ""})),
            ("halacha_bridge_graph", lambda g: g["halacha_bridge_graph"][0]["occurrences"][0].update({"year_he": ""})),
        ]
        for label, corrupt_fn in corruptors:
            with self.subTest(layer=label):
                g_bad = copy.deepcopy(clean_graph)
                corrupt_fn(g_bad)
                errs_bad = vd.ValidationErrorList()
                vd.validate_graph_integrity(g_bad, shard_docs, all_cits, all_pars, errs_bad)
                self.assertTrue(
                    any("year_he mismatch" in e or "year_num mismatch" in e for e in errs_bad.errors),
                    msg=f"Expected year mismatch error in {label}, got {errs_bad.errors}",
                )

    def test_validate_batch_maqaf_and_wrappers(self) -> None:
        self.assertTrue(vb._is_valid_unpointed_he("בני\u05beישראל הכשר"))
        self.assertFalse(vb._is_valid_unpointed_he("ב\u05bc\u05b0נ\u05b5י\u05beי\u05b4ש\u05c2\u05b0ר\u05b8א\u05b5ל"))

        self.assertEqual(vb.VALIDATORS["cbatch"], (vb.validate_cbatch, None))
        self.assertEqual(vb.VALIDATORS["rtbatch"], (vb.validate_rtbatch, "items"))

        in_cb = [{"id": "m1", "segs": [{"s": 1, "wc": 3}]}]
        out_cb_ok = [
            {"id": "m1", "segs": [{"s": 1, "cits": [{"w": [0, 1], "sref": "Genesis 1:1", "m": "direct_quote"}]}]}
        ]
        n_cb, errs_cb, _ = vb.validate_cbatch(in_cb, out_cb_ok)
        self.assertEqual((n_cb, errs_cb), (1, []))

        out_cb_bad = [
            {"id": "m1", "segs": [{"s": 1, "cits": [{"w": [0, 1], "sref": "Genesis 1:1", "m": "explicit_verbatim"}]}]}
        ]
        _, errs_cb_bad, _ = vb.validate_cbatch(in_cb, out_cb_bad)
        self.assertTrue(any("invalid mode" in e for e in errs_cb_bad))

        in_rt = [{"item_id": "rt-1", "allowed_options": ["רבי שמעון"]}]
        out_rt = [{"item_id": "rt-1", "expanded_he": "רבי שמעון"}]
        n_rt, errs_rt, _ = vb.validate_rtbatch(in_rt, out_rt)
        self.assertEqual((n_rt, errs_rt), (1, []))


class TestCollectBlindAndSplitterAndMisc(unittest.TestCase):
    def test_collect_blind_verdicts_supports_cue_and_selfref_kinds(self) -> None:
        self.assertIs(cbv.KIND_MATCHERS["cue_blind"], cbv._is_standard_blind_obj)
        self.assertIs(cbv.KIND_MATCHERS["selfref_blind"], cbv._is_standard_blind_obj)
        payload = json.dumps(
            {"verdicts": [{"blind_id": "cb-001", "verdict": "ACCEPT"}, {"bid": "sr-001", "v": "REJECT"}]}
        )
        self.assertEqual(len(cbv.extract_verdicts_from_text(payload, "cue_blind")), 2)
        self.assertEqual(len(cbv.extract_verdicts_from_text(payload, "selfref_blind")), 2)

    def test_maamar_splitter_occasions_and_labels(self) -> None:
        _, occ_hr = ms.parse_year_and_occasion('שנת תרע"ה', ('תרע"ה', 5675), "hoshana-rabbah", "moed")
        self.assertIn("hoshana_rabba", occ_hr["tags"])

        _, occ_ps = ms.parse_year_and_occasion("ליל א' דפסח תרע\"ו", ('תרע"ו', 5676), "pesach", "moed")
        self.assertIn("pesach", occ_ps["tags"])

        _, occ_va = ms.parse_year_and_occasion('שבת נחמו תרע"ז', ('תרע"ז', 5677), "vaeschanan", "parsha")
        self.assertIn("shabbat_nachamu", occ_va["tags"])

        _, occ_hg = ms.parse_year_and_occasion('שבת הגדול תרע"ז', ('תרע"ז', 5677), "tzav", "parsha")
        self.assertIn("shabbat_hagadol", occ_hg["tags"])

        _, occ_ch = ms.parse_year_and_occasion('שבת חזון תרע"ז', ('תרע"ז', 5677), "devarim", "parsha")
        self.assertIn("shabbat_chazon", occ_ch["tags"])

        # Precedence bug regression: `("ברית" in s and "מילה" in s) or "למילה" in s`
        _, occ_bm = ms.parse_year_and_occasion("מאמר למילה ושלום", ('תרע"ז', 5677), "tazria", "parsha")
        self.assertIn("brit_milah", occ_bm["tags"])

        self.assertEqual(ms.section_title_he("hoshana-rabbah"), "הושענא רבה")

    def test_gate_enforced_under_python_dash_o(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "issues.jsonl"
            code = (
                "import sys; sys.path.insert(0, 'scripts'); "
                "from pathlib import Path; from smlib.blind import GateError, gate, enforce_canary_gate; "
                f"lp = Path({str(log_file)!r}); "
                "assert not __debug__, 'Expected -O mode'; "
                "raised = False\n"
                "try:\n"
                "    gate(False, 'unit', 'bad_inv', 'broken', log_path=lp)\n"
                "except GateError:\n"
                "    raised = True\n"
                "if not raised: raise SystemExit(10)\n"
                "raised_c = False\n"
                "try:\n"
                "    enforce_canary_gate(10, 2, min_decoys=1, max_rate=0.03, stage='unit', log_path=lp)\n"
                "except GateError:\n"
                "    raised_c = True\n"
                "if not raised_c: raise SystemExit(11)\n"
            )
            res = subprocess.run([sys.executable, "-O", "-c", code], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            lines = log_file.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)

    def test_canonical_work_key_and_verify_docs_and_cleanup(self) -> None:
        self.assertEqual(bec.canonical_work_key('שו"ת אבני נזר'), "avnei_nezer")
        self.assertEqual(bec.canonical_work_key("ספר שפת אמת"), "sefat_emet")

        self.assertIsNotNone(vdocs.NUMBERED_NOTE_RE.match("100-some-note.md"))
        uri = (ROOT / "AGENTS.md").resolve().as_uri()
        self.assertEqual(vdocs.resolve_local_link(ROOT / "README.md", uri), (ROOT / "AGENTS.md").resolve())

        with tempfile.TemporaryDirectory() as tmp:
            shards = Path(tmp) / "maamarim"
            (shards / "vayeshev").mkdir(parents=True)
            doc = _make_schema_shard("vayeshev-5675-01")
            doc["segments"][0]["glosses_he"] = []
            sp = shards / "vayeshev" / "vayeshev-5675-01.json"
            sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            with (
                mock.patch.object(ccg, "SHARDS_DIR", shards),
                mock.patch.object(rtr, "load_contextual_overrides", return_value={}),
            ):
                self.assertEqual(ccg.run_cleanup(apply=False), 1)

    def test_legacy_assemble_force_and_atomic_sqlite_swap(self) -> None:
        import importlib

        ac = importlib.import_module("assemble_corpus")
        bldb = importlib.import_module("build_local_db")

        self.assertEqual(ac.main([]), 2)

        with tempfile.TemporaryDirectory() as tmp:
            existing_db = Path(tmp) / "sefaria.sqlite"
            existing_db.write_bytes(b"ORIGINAL_DB")
            tmp_db = existing_db.with_suffix(".sqlite.tmp")
            tmp_db.write_bytes(b"NEW_ATOMIC_DB")
            bldb.atomic_replace_file(tmp_db, existing_db)
            self.assertEqual(existing_db.read_bytes(), b"NEW_ATOMIC_DB")
            self.assertFalse(tmp_db.exists())

    def test_ensure_utf8_stdio_reconfigures_cp1252_and_skips_stringio(self) -> None:
        from smlib.io import ensure_utf8_stdio

        out_buf = io.BytesIO()
        err_buf = io.BytesIO()
        cp_out = io.TextIOWrapper(out_buf, encoding="cp1252", errors="strict", newline="\n")
        cp_err = io.TextIOWrapper(err_buf, encoding="cp1252", errors="strict", newline="\n")
        with mock.patch.object(sys, "stdout", cp_out), mock.patch.object(sys, "stderr", cp_err):
            ensure_utf8_stdio()
            sys.stdout.write("קושטא\n")
            sys.stderr.write("שלום\n")
            sys.stdout.flush()
            sys.stderr.flush()
        self.assertEqual(out_buf.getvalue().decode("utf-8"), "קושטא\n")
        self.assertEqual(err_buf.getvalue().decode("utf-8"), "שלום\n")

        str_out = io.StringIO()
        str_err = io.StringIO()
        with mock.patch.object(sys, "stdout", str_out), mock.patch.object(sys, "stderr", str_err):
            ensure_utf8_stdio()
            sys.stdout.write("קושטא")
            sys.stderr.write("שלום")
        self.assertEqual(str_out.getvalue(), "קושטא")
        self.assertEqual(str_err.getvalue(), "שלום")


if __name__ == "__main__":
    unittest.main()
