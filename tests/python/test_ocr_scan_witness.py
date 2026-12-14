#!/usr/bin/env python3
"""
Offline unit tests for Strategy F (`scripts/ocr_scan_witness.py` & `detect_typos.py` integration):
  - ALTO XML (v2–v4) parser
  - hOCR HTML and Tesseract LSTM character choice-lattice JSON parsers
  - Google Cloud Vision `DOCUMENT_TEXT_DETECTION` JSON parser
  - Second-witness `.txt` / `.json` / graceful-fallback `.pdf` extraction & 3-gram diffing
  - OCR word alignment, runner-up character hypothesis scoring & `ocr_evidence` signal attachment
  - Cropped-line PNG strip extraction (mocked `PIL.Image` + absent `PIL` graceful fallback)
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import detect_typos as dt  # noqa: E402
import ocr_scan_witness as osw  # noqa: E402


def _make_local_shard(raw: str, nikud: str) -> dict:
    return {
        "schema_version": "2.0.0",
        "maamar_id": "chanukah-5675-02",
        "volume_id": "moadim",
        "section_id": "chanukah",
        "sequence_in_year": 1,
        "year": {
            "hebrew": 'תרע"ה',
            "numeric": 5675,
            "historical_era": "wwi_refugee_lodz",
            "era_label_he": "גלות פולין במלחמת העולם הראשונה",
        },
        "occasion": {"tags": ["chanukah"], "label_he": "חנוכה"},
        "title": {"header_he": "ענין הארת נר חנוכה", "dibur_hamatchil_he": "ויש לומר"},
        "provenance": {
            "sefaria_ref": "Shem MiShmuel, Chanukah 1:1-2",
            "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel,_Chanukah.1.1-2",
            "source_version_title": "Sefer Shem Mishmuel, Piotrkow, 1927-1934",
        },
        "mavo": {
            "summary_he": "ביאור ענין נר חנוכה.",
            "opening_anchor": {
                "display_ref_he": "שבת כ״א ע״ב",
                "sefaria_ref": "Shabbat 21b:1",
                "sefaria_url": "https://www.sefaria.org/Shabbat.21b.1",
                "focus_quote_he": "מאי חנוכה",
            },
            "kushyos": [],
            "core_yesod": {"statement_he": "אור החנוכה.", "intellectual_roots": ['מהר"ל']},
            "avodah_takeaway_he": "להאיר בתורה.",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Chanukah 1:1",
                "discourse_role": "yesod",
                "source_raw": raw,
                "source_nikud": nikud,
                "rashei_tevos": [],
                "step_he": "ביסוד קדושת החנוכה",
            }
        ],
        "citations": [],
        "parallels": [],
        "theme_memberships": [],
    }


class TestOcrParsersAndAlignment(unittest.TestCase):
    def test_parse_alto_xml_namespaced_with_alternative(self) -> None:
        alto = """<?xml version="1.0" encoding="UTF-8"?>
        <alto xmlns="http://www.loc.gov/standards/alto/ns-v4#">
          <Layout>
            <Page ID="P4" PHYSICAL_IMG_NR="4">
              <PrintSpace>
                <TextBlock>
                  <TextLine>
                    <String CONTENT="משכן" WC="0.98" HPOS="500" VPOS="120" WIDTH="90" HEIGHT="32"/>
                    <String CONTENT="חוצונים" WC="0.61" HPOS="390" VPOS="122" WIDTH="100" HEIGHT="30">
                      <ALTERNATIVE CONTENT="חיצונים"/>
                    </String>
                  </TextLine>
                </TextBlock>
              </PrintSpace>
            </Page>
          </Layout>
        </alto>
        """
        words = osw.parse_alto_xml(alto)
        self.assertEqual(len(words), 2)
        self.assertEqual(words[0].page_num, 4)
        self.assertEqual(words[0].bbox, (500, 120, 590, 152))
        self.assertAlmostEqual(words[0].word_conf or 0.0, 0.98)
        self.assertEqual(words[1].text, "חוצונים")
        self.assertIn("חיצונים", words[1].alternatives)

    def test_parse_hocr_and_tesseract_choice_lattice_json(self) -> None:
        hocr = """<html><body>
          <div class='ocr_page' title='ppageno 2'>
            <span class='ocrx_word' title='bbox 100 200 180 230; x_wconf 95'>משכן</span>
            <span class='ocrx_word' title='bbox 190 200 280 232; x_wconf 64' data-choices='[[{"char":"ח","prob":0.95}],[{"char":"ו","prob":0.52},{"char":"י","prob":0.46}]]'>חוצונים</span>
          </div>
        </body></html>"""
        h_words = osw.parse_hocr_or_tesseract_choices(hocr)
        self.assertEqual(len(h_words), 2)
        self.assertEqual(h_words[0].page_num, 3)
        self.assertEqual(h_words[1].bbox, (190, 200, 280, 232))
        self.assertAlmostEqual(h_words[1].word_conf or 0.0, 0.64)
        self.assertEqual(len(h_words[1].char_choices), 2)
        self.assertEqual(h_words[1].char_choices[1][1].char, "י")

        tess_json = json.dumps(
            {
                "page": 7,
                "words": [
                    {
                        "text": "חוצונים",
                        "bbox": [300, 400, 410, 435],
                        "conf": 0.68,
                        "choices": [
                            [{"char": "ח", "prob": 0.99}],
                            [{"char": "ו", "prob": 0.51}, {"char": "י", "prob": 0.47}],
                            [{"char": "צ", "prob": 0.99}],
                            [{"char": "ו", "prob": 0.98}],
                            [{"char": "נ", "prob": 0.97}],
                            [{"char": "י", "prob": 0.99}],
                            [{"char": "ם", "prob": 0.99}],
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        )
        t_words = osw.parse_hocr_or_tesseract_choices(tess_json)
        self.assertEqual(len(t_words), 1)
        self.assertEqual(t_words[0].page_num, 7)
        ev = osw.score_ocr_alternates_for_word(
            "חוצונים",
            t_words[0],
            {"חוצונים": 1, "חיצונים": 250},
            {"חיצונים": 400},
        )
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertTrue(ev["suspicious"])
        self.assertEqual(ev["best_alt"], "חיצונים")
        self.assertEqual(ev["alternates"][0]["top2"], "י")

    def test_parse_google_vision_json(self) -> None:
        vision = {
            "responses": [
                {
                    "fullTextAnnotation": {
                        "pages": [
                            {
                                "pageNumber": 5,
                                "blocks": [
                                    {
                                        "paragraphs": [
                                            {
                                                "words": [
                                                    {
                                                        "confidence": 0.71,
                                                        "boundingBox": {
                                                            "vertices": [
                                                                {"x": 40, "y": 80},
                                                                {"x": 120, "y": 80},
                                                                {"x": 120, "y": 110},
                                                                {"x": 40, "y": 110},
                                                            ]
                                                        },
                                                        "symbols": [
                                                            {"text": "ע", "confidence": 0.99},
                                                            {"text": "י", "confidence": 0.99},
                                                            {"text": "ר", "confidence": 0.99},
                                                            {"text": "ו", "confidence": 0.98},
                                                            {
                                                                "text": "כ",
                                                                "confidence": 0.53,
                                                                "alternatives": [{"text": "ב", "confidence": 0.44}],
                                                            },
                                                            {"text": "י", "confidence": 0.99},
                                                            {"text": "ן", "confidence": 0.99},
                                                        ],
                                                    }
                                                ]
                                            }
                                        ]
                                    }
                                ],
                            }
                        ]
                    }
                }
            ]
        }
        v_words = osw.parse_google_vision_json(vision)
        self.assertEqual(len(v_words), 1)
        self.assertEqual(v_words[0].text, "עירוכין")
        self.assertEqual(v_words[0].page_num, 5)
        self.assertEqual(v_words[0].bbox, (40, 80, 120, 110))
        ev = osw.score_ocr_alternates_for_word(
            "עירוכין",
            v_words[0],
            {"עירוכין": 1, "עירובין": 40},
            {"עירובין": 2600},
        )
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertTrue(ev["suspicious"])
        self.assertEqual(ev["best_alt"], "עירובין")


class TestWitnessDiffAndScanIntegration(unittest.TestCase):
    def test_witness_index_diff_and_pdf_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            txt_p = tdir / "bnei_braq_ed.txt"
            txt_p.write_text("הקדמה ארוכה מאוד ויש לומר כי האדם מכון משכן חיצונים וכחות רעות מאוד", encoding="utf-8")
            js_p = tdir / "alt.json"
            js_p.write_text(
                json.dumps({"he": [["ויש לומר כי האדם מכון משכן חיצונים וכחות רעות מאוד"]]}, ensure_ascii=False),
                encoding="utf-8",
            )
            pdf_p = tdir / "missing_lib.pdf"
            pdf_p.write_bytes(b"%PDF-1.4 dummy")

            w_idx = osw.WitnessIndex.from_text(osw.extract_witness_text(txt_p), label="bnei_braq")
            diffs = osw.diff_segment_against_witness("כי האדם מכון משכן חוצונים וכחות רעות מאוד", w_idx)
            self.assertEqual([(d["original_he"], d["witness_he"]) for d in diffs], [("חוצונים", "חיצונים")])

            # Unrelated segment with low similarity produces zero diffs
            self.assertEqual(osw.diff_segment_against_witness("דברים אחרים לגמרי שאינם בספר", w_idx), [])
            self.assertIn("חיצונים", osw.extract_witness_text(js_p))

            # Graceful PDF extraction fallback when no PDF library is available
            with mock.patch.dict(sys.modules, {"pypdf": None, "pdfplumber": None, "fitz": None}):
                self.assertEqual(osw.extract_witness_text(pdf_p), "")

    def test_scan_attaches_ocr_evidence_witness_and_crops_lines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            raw = "האדם בונה מכון משכן חוצונים וכחות רעות בעולם"
            doc = _make_local_shard(raw, raw)
            sp = tdir / "chanukah-5675-02.json"
            sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            run_dir = tdir / "run_f"
            wit_dir = run_dir / "typo_witnesses"
            ocr_dir = run_dir / "typo_ocr"
            pages_dir = run_dir / "typo_pages"
            wit_dir.mkdir(parents=True)
            ocr_dir.mkdir(parents=True)
            pages_dir.mkdir(parents=True)

            (wit_dir / "modern_print.txt").write_text(
                "תחילת דרוש אחר והנה האדם בונה מכון משכן חיצונים וכחות רעות בעולם ודי בזה",
                encoding="utf-8",
            )
            page_words = []
            for idx, w in enumerate(raw.split()):
                entry: dict = {"text": w, "bbox": [100 + idx * 70, 200, 160 + idx * 70, 232], "conf": 0.96}
                if w == "חוצונים":
                    entry["conf"] = 0.62
                    entry["choices"] = [
                        [{"char": "ח", "prob": 0.99}],
                        [{"char": "ו", "prob": 0.51}, {"char": "י", "prob": 0.46}],
                        [{"char": "צ", "prob": 0.99}],
                        [{"char": "ו", "prob": 0.99}],
                        [{"char": "נ", "prob": 0.99}],
                        [{"char": "י", "prob": 0.99}],
                        [{"char": "ם", "prob": 0.99}],
                    ]
                page_words.append(entry)
            (ocr_dir / "page_0001.json").write_text(
                json.dumps({"page": 1, "words": page_words}, ensure_ascii=False), encoding="utf-8"
            )
            (pages_dir / "page_0001.png").write_bytes(b"FAKEPNG")

            saved_boxes: list[tuple[int, int, int, int]] = []

            class _FakeCropImg:
                def save(self, path, format="PNG"):
                    Path(path).write_bytes(b"CROPPED_PNG")

            class _FakePageImg:
                size = (2000, 3000)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def crop(self, box):
                    saved_boxes.append(box)
                    return _FakeCropImg()

            fake_pil = SimpleNamespace(Image=SimpleNamespace(open=lambda _p: _FakePageImg()))

            with mock.patch.dict(sys.modules, {"PIL": fake_pil, "PIL.Image": fake_pil.Image}):
                summary = dt.scan_corpus_candidates(
                    run_dir,
                    berel_scores_override={("chanukah-5675-02", 1): [0.02] * len(raw.split())},
                    shards_override=[(sp, doc)],
                    sm_counts_override=Counter(
                        {
                            "חיצונים": 200,
                            "האדם": 50,
                            "בונה": 50,
                            "מכון": 50,
                            "משכן": 50,
                            "וכחות": 50,
                            "רעות": 50,
                            "בעולם": 50,
                        }
                    ),
                    classical_counts_override=Counter({"חיצונים": 400}),
                    mlm_hits_override={},
                )

            self.assertEqual(summary["crops_written"], 1)
            cands = json.loads((run_dir / "typo_candidates.json").read_text(encoding="utf-8"))["candidates"]
            self.assertEqual(len(cands), 1)
            c0 = cands[0]
            self.assertEqual(c0["original_he"], "חוצונים")
            self.assertIn("ocr_witness", c0["channels"])
            self.assertIn("ocr_lattice", c0["channels"])
            self.assertIn("corpus_hapax", c0["channels"])
            self.assertEqual(c0["signals"]["ocr_evidence"]["best_alt"], "חיצונים")
            crop_rel = c0["signals"]["ocr_crop_path"]
            self.assertTrue((run_dir / crop_rel).exists())
            # Unioned horizontal line band [0..len-1] with 24px margin clamped inside 2000x3000
            self.assertEqual(len(saved_boxes), 1)
            self.assertLess(saved_boxes[0][0], 100)
            self.assertGreater(saved_boxes[0][2], 500)

            # Without PIL, extract_cropped_line_image returns None cleanly
            with mock.patch.dict(sys.modules, {"PIL": None, "PIL.Image": None}):
                ocr_boxes = osw.load_ocr_directory(ocr_dir)
                self.assertIsNone(osw.extract_cropped_line_image(ocr_boxes, 4, pages_dir, run_dir / "no_pil.png"))


if __name__ == "__main__":
    unittest.main()
