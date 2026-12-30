"""Regression & parity tests for Multi-Subagent Code Review & Debate Round 1 (Note 98)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import shard_finalizer as sf
import source_license_resolver as slr
from smlib import adaptive_patterns as ap
from smlib import citation_graph as cg
from smlib import hebrew_norm as hn
from smlib import nikud_audit as na
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_scorer import CitationCorpusContext
from smlib.io import open_sqlite
from smlib.works_registry import get_works_registry


class TestCodeReviewRound1Fixes(unittest.TestCase):
    def test_phonological_mem_shva_bgdkft_repair_and_folio_locator(self) -> None:
        # A2: detector and repairer both handle Piel מְ + begadkefat dagesh (`מְבַּקֵּשׁ -> מְבַקֵּשׁ`)
        bad_mem = "מ\u05b0ב\u05bc\u05b7ק\u05bc\u05b5ש\u05c1"
        self.assertEqual(hn.is_phonologically_impossible_nikud(bad_mem), "initial_shva_bgdkft_dagesh")
        self.assertEqual(hn.repair_impossible_phonological_nikud(bad_mem), "מ\u05b0ב\u05b7ק\u05bc\u05b5ש\u05c1")

        # A8: is_talmudic_folio_locator accepts valid gematria daf/amud locators and rejects ordinary unvocalized words
        self.assertTrue(na.is_talmudic_folio_locator("(יח:)"))
        self.assertTrue(na.is_talmudic_folio_locator("(יוד.)"))
        self.assertTrue(na.is_talmudic_folio_locator("(קכ.)"))
        self.assertFalse(na.is_talmudic_folio_locator("(שם.)"))
        self.assertFalse(na.is_talmudic_folio_locator("(רמז.)"))

    def test_adaptive_pattern_snapshot_cache_and_anti_poisoning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "pipeline_learning.json"
            store = AdaptiveLearningStore.load(lp)
            # Invalid tokens (1-char, '::', HTML) must be rejected without marking run applied
            res_bad = ap.record_pattern_feedback(
                store,
                pattern_id="oral_tradition_cues",
                tokens=["א", "bad::tok", "<b>אבג</b>"],
                action="add",
                source_id="m1",
                run_id="r_bad",
            )
            self.assertEqual(res_bad["recorded"], 0)
            self.assertFalse(store.has_applied_run(ap.PATTERN_PIPELINE_NAME, "oral_tradition_cues::m1::r_bad"))

            # Reject observation must not overwrite accepted payload metadata; long examples deduplicate after trim
            long_ex = "אבגד " * 40
            store.record_observation(
                "typo",
                "known_good_words",
                "נזכר",
                outcome="accept",
                source_id="m1",
                example=long_ex,
                payload={"canonical": "good_meta"},
            )
            store.record_observation(
                "typo",
                "known_good_words",
                "נזכר",
                outcome="reject",
                source_id="m2",
                example=long_ex,
                payload={"canonical": "bad_clobber"},
            )
            ent = store.doc["pipelines"]["typo"]["known_good_words"]["נזכר"]
            self.assertEqual(ent["payload"]["canonical"], "good_meta")
            self.assertEqual(len(ent["examples"]), 1)

    def test_nikud_audit_mtime_invalidation_and_combining_mark_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rp = Path(td) / "rules.json"
            rp.write_text(json.dumps({"rules": [], "homograph_traps": []}), encoding="utf-8")
            self.assertFalse(any(p == "ט\u05b8ע\u05b7ם" for p, _ in na.load_declarative_homograph_traps(rp)))

            rp.write_text(
                json.dumps(
                    {
                        "rules": [],
                        "homograph_traps": [{"pattern": "ט\u05b8ע\u05b7ם", "message": "Test trap"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertTrue(any(p == "ט\u05b8ע\u05b7ם" for p, _ in na.load_declarative_homograph_traps(rp)))
            # Preceding pointed letter (`הַטָעַם`) must NOT false-trigger standalone `טָעַם` trap due to combining-mark lookbehind
            defs_prefixed = na.scan_segment_nikud_defects(
                {"seg_index": 1, "source_raw": "הטעם", "source_nikud": "ה\u05b7ט\u05b8ע\u05b7ם"},
                rules_path=rp,
            )
            self.assertFalse(any(d.detail == "Test trap" for d in defs_prefixed))

    def test_future_import_finalize_shard_prunes_nizkar_adds_geresh_and_normalizes_selfref(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mini.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.commit()
            raw = "וכאשר נזכר בדבריו אפו' במקום רחוק"
            i_niz = raw.index("נזכר")
            doc: dict[str, Any] = {
                "maamar_id": "vayechi-5681-02",
                "section_id": "vayechi",
                "segments": [
                    {
                        "seg_index": 1,
                        "discourse_role": "body",
                        "source_raw": raw,
                        "source_nikud": raw,
                        "typos": [
                            {
                                "char_start": i_niz,
                                "char_end": i_niz + 4,
                                "original_he": "נזכר",
                                "suggested_he": "ניכר",
                                "kind": "ocr_letter_swap",
                            }
                        ],
                    }
                ],
                "citations": [],
                "parallels": [],
                "self_refs": [
                    {
                        "self_ref_id": "sr-1",
                        "seg_index": 1,
                        "target_maamar_id": "vayechi-5675-01",
                        "target_seg_index": 2,
                        "resolution_method": "deterministic_idf_selfref",
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "וכאשר"},
                    }
                ],
            }
            with open_sqlite(db_p, readonly=True) as con:
                ctx = CitationCorpusContext.from_sqlite(db_p, needed_refs=set(), dry_run=True)
                sf.finalize_shard(
                    doc,
                    sqlite_cur=con.cursor(),
                    sqlite_conn=con,
                    audits_by_id={},
                    lic_resolver=slr.SourceLicenseResolver.empty(),
                    ctx=ctx,
                )
            seg0: dict[str, Any] = doc["segments"][0]
            typos: list[dict[str, Any]] = list(seg0.get("typos") or [])
            self.assertFalse(any(t.get("original_he") == "נזכר" for t in typos))
            self.assertTrue(any(t.get("original_he") == "אפו'" and t.get("suggested_he") == "אפי'" for t in typos))
            self.assertEqual(doc["self_refs"][0]["resolution_method"], "shared_source_plus_e5")

    def test_all_yom_tov_proper_entity_grounding_and_hostname_provider_resolution(self) -> None:
        # Rosh Hashanah / Yom Kippur / Arba Parshiyos entity leak blocked when absent from maamar
        self.assertFalse(
            cg.is_angle_label_grounded_in_maamar(
                "תקיעת שופר ביום כיפור",
                "והנה בחנוכה ענין הדלקת הנרות הוא פרסומי ניסא",
            )
        )
        reg = get_works_registry()
        self.assertEqual(reg.infer_source_provider_from_url(None, "https://example.com/?q=otzaria"), "sefaria")
        self.assertEqual(reg.infer_source_provider_from_url(None, "https://en.wikipedia.org/wiki/Tashma"), "sefaria")
        self.assertEqual(
            reg.infer_source_provider_from_url(None, "https://github.com/sivan22/otzaria/blob/main/a.txt"),
            "otzaria",
        )
        self.assertTrue(reg.sync_web_lexicon(check_only=True))


if __name__ == "__main__":
    unittest.main()
