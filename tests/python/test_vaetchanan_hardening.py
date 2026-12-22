"""Regression tests for Va'etchanan accuracy, reliability, and zero-timeout hardening."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import authority_cue_scanner as acs
import detect_typos as dt
import prefetch_missing_sources as pms
import rashei_tevos_resolver as rtr
import validate_batch as vb
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_graph import _build_natural_angle_label
from smlib.obligation_ledger import audit_maamar_obligations
from smlib.schemas import ParallelBlindVerdict


class TestVaetchananHardening(unittest.TestCase):
    def test_prefetch_loads_split_units_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "split_units.json").write_text(
                json.dumps(
                    {
                        "units": [
                            {
                                "maamar_id": "vaeschanan-5670-01",
                                "segments": [{"seg_index": 2, "raw": 'כדאיתא בש"ס תענית ל"א.'}],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            segs = pms._load_run_segments(rdir, maamarim_dir=rdir / "maamarim")
            self.assertEqual(len(segs), 1)
            self.assertEqual(segs[0][0], "vaeschanan-5670-01")
            self.assertEqual(segs[0][1], 2)

    def test_angle_label_pops_trailing_construct_noun_when_truncated(self) -> None:
        long_step = "הפיכת התפילה לתחנונים בכוח ההתחדשות שבקריאת שמע של שחרית וערבית"
        lbl = _build_natural_angle_label(
            members=[("m1", "sm_expounds_primary")],
            top_stems=["תפיל", "תחנונ"],
            surface_phrases_by_rel={"m1": long_step},
            fallback_idx=1,
        )
        self.assertFalse(lbl.startswith("כיוון:"), f"Unexpected legacy prefix: {lbl!r}")
        self.assertTrue(len(lbl) >= 10, f"Unexpectedly short label: {lbl!r}")
        self.assertFalse(lbl.endswith("שבקריאת"), f"Label ended mid-construct: {lbl!r}")

    def test_span_scoped_obligation_waiver_does_not_waive_globally(self) -> None:
        from smlib.hebrew_norm import fold_final_letters, norm_search_text

        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "learning.json"
            store = AdaptiveLearningStore.load(lp)
            surf_key = norm_search_text(fold_final_letters('המ"ר'))
            store.pin("obligation_ledger", "waived_obligations", f"test-5670-01:2:{surf_key}", note="non_citational")
            con = sqlite3.connect(":memory:")
            doc = {
                "maamar_id": "test-5670-01",
                "segments": [
                    {
                        "seg_index": 2,
                        "source_raw": 'כמו שאמר המ"ר כאן',
                        "rashei_tevos": [{"abbr": 'המ"ר', "expanded_he": "המדרש רבה", "char_start": 9, "char_end": 13}],
                    },
                    {
                        "seg_index": 3,
                        "source_raw": 'ועוד אמר המ"ר שם',
                        "rashei_tevos": [{"abbr": 'המ"ר', "expanded_he": "המדרש רבה", "char_start": 9, "char_end": 13}],
                    },
                ],
                "citations": [],
                "self_refs": [],
            }
            res = audit_maamar_obligations(doc, store=store, sqlite_cur=con.cursor())
            by_seg = {ob["seg_index"]: ob["status"] for ob in res["obligations"] if ob["surface_he"] == 'המ"ר'}
            self.assertEqual(by_seg.get(2), "discharged_by_waiver")
            self.assertEqual(by_seg.get(3), "undischarged")
            con.close()

    def test_validate_batch_expounder_s1_and_s2(self) -> None:
        s1_in = [{"bid": "es1-0001"}]
        s1_ok = [{"bid": "es1-0001", "pass_to_s2": True, "reason_short": "מפרש את אותו הפסוק"}]
        _, errs, _ = vb.validate_expounder_s1(s1_in, s1_ok)
        self.assertEqual(errs, [])

        s1_bad = [{"bid": "es1-0001", "pass_to_s2": True, "reason_short": "valid", "extra_k": 1}]
        _, errs_bad, _ = vb.validate_expounder_s1(s1_in, s1_bad)
        self.assertTrue(errs_bad)

        s2_in = [{"bid": "es2-0001"}]
        s2_ok = [
            {
                "bid": "es2-0001",
                "v": "accepted",
                "relationship_tier": "primary_expounder",
                "angle_label_he": "מתנת חינם ותפילה",
                "one_line_note_he": "המפרש מבאר את כוח תפילת משה כמתנת חינם",
                "notes": "ביאור מדויק",
            }
        ]
        _, errs2, _ = vb.validate_expounder_s2(s2_in, s2_ok)
        self.assertEqual(errs2, [])

        with tempfile.TemporaryDirectory() as td:
            in_p = Path(td) / "es1batch_001.json"
            out_p = Path(td) / "es1verdict_001.json"
            in_p.write_text(json.dumps({"batch_index": 1, "stage": "s1", "items": s1_in}), encoding="utf-8")
            out_p.write_text(json.dumps(s1_ok, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(
                sys, "argv", ["validate_batch.py", "--kind", "expounder_s1", "--in", str(in_p), "--out", str(out_p)]
            ):
                self.assertEqual(vb.main(), 0)

    def test_parallel_blind_verdict_roundtrip_canonical_verifier_tier(self) -> None:
        v = ParallelBlindVerdict.model_validate(
            {
                "id": "pb-0001",
                "src_claim_he": "המאמר מבאר את כוח התפילה",
                "tgt_claim_he": "המקור דן בעניין התפילה והתחנונים",
                "scores": {"shared_anchor": 2, "conceptual_depth": 1, "pedagogical_value": 0, "total": 3},
                "notes": "חפיפה כללית בלבד",
            }
        )
        dumped = v.model_dump(by_alias=False)
        dumped["verifier_tier"] = "blind-mashgiach-s1-flash"
        v2 = ParallelBlindVerdict.model_validate(dumped)
        self.assertEqual(v2.verifier_tier, "blind-mashgiach-s1-flash")

    def test_rt_shortcut_expansions_exist_in_polysemous_options(self) -> None:
        self.assertIn("רחמנא ליצלן", rtr.POLYSEMOUS_OPTIONS['ר"ל'])
        self.assertIn("ורחמנא ליצלן", rtr.POLYSEMOUS_OPTIONS['ור"ל'])
        self.assertIn("כמו שכתבו", rtr.POLYSEMOUS_OPTIONS['כמ"ש'])
        self.assertIn("וכמו שכתבו", rtr.POLYSEMOUS_OPTIONS['וכמ"ש'])

    def test_bootstrap_registry_blocks_generic_standalone_titles_and_preserves_auto(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            reg_p = td_p / "authority_cues_registry.json"
            src_p = td_p / "sources.json"
            reg_p.write_text(
                json.dumps(
                    {
                        "schema_version": "2.0.0",
                        "authorities": [
                            {
                                "authority_id": "auto_zera_kodesh",
                                "category": "acharonim_chassidus",
                                "aliases_he": ["זרע קודש"],
                                "sefaria_book_prefixes": ["Zera Kodesh%"],
                                "status": "active",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            src_p.write_text(
                json.dumps(
                    {
                        "corpora": [
                            {
                                "corpus_id": "midrash_aggadah",
                                "books": [
                                    {
                                        "title_he": "פירוש",
                                        "book_slug": "perush_maharzu",
                                        "loci": [{"sefaria_ref": "Perush Maharzu on Eichah Rabbah 1:1"}],
                                    }
                                ],
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(acs, "REGISTRY_PATH", reg_p),
                mock.patch.object(acs, "SOURCES_PATH", src_p),
                mock.patch.object(acs, "_load_shard_docs", return_value={}),
            ):
                out = acs.bootstrap_registry()
            ids = {a["authority_id"] for a in out["authorities"]}
            self.assertIn("auto_zera_kodesh", ids)
            self.assertNotIn("auto_perush_maharzu", ids)

    def test_mlm_batched_scoring_handles_multiple_targets(self) -> None:
        try:
            import torch
        except ImportError:
            self.skipTest("torch not installed")

        class _FakeTok:
            mask_token = "[MASK]"
            mask_token_id = 4

            def __init__(self) -> None:
                self.vocab = {"[MASK]": 4, "שלום": 5, "שלומ": 6, "דבר": 7, "דבד": 8}

            def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
                return [self.vocab.get(text, 9)]

            def __call__(self, texts, **kwargs):
                if isinstance(texts, str):
                    texts = [texts]
                rows = []
                for t in texts:
                    rows.append([4 if w == "[MASK]" else 1 for w in t.split()])
                max_l = max(len(r) for r in rows)
                padded = [r + [0] * (max_l - len(r)) for r in rows]
                return {"input_ids": torch.tensor(padded, dtype=torch.long)}

        class _FakeModel:
            def __call__(self, input_ids):
                bsz, seq = input_ids.shape
                logits = torch.zeros((bsz, seq, 12), dtype=torch.float32)
                logits[:, :, 5] = 8.0
                logits[:, :, 7] = 8.0
                return type("Out", (), {"logits": logits})()

        toks = ["שלומ", "דבד"]
        sm_c = Counter({"שלום": 50, "דבר": 50})
        cl_c = Counter({"שלום": 500, "דבר": 500})
        hits = dt.score_mlm_logodds_for_segment(toks, sm_c, cl_c, _FakeTok(), _FakeModel())
        self.assertEqual(len(hits), 2)
        self.assertEqual({h["neighbor"] for h in hits}, {"שלום", "דבר"})
        self.assertEqual([h["tok_idx"] for h in hits], [0, 1])

    def test_enrich_corpus_post_import_dry_run_is_side_effect_free(self) -> None:
        import enrich_corpus_post_import as ecpi

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            data_dir = td_p / "data"
            shards_dir = data_dir / "maamarim" / "vaeschanan"
            shards_dir.mkdir(parents=True, exist_ok=True)
            shard_p = shards_dir / "vaeschanan-5670-01.json"
            shard_payload = {
                "maamar_id": "vaeschanan-5670-01",
                "section_id": "vaeschanan",
                "year_he": "תר״ע",
                "provenance": {"sefaria_ref": "Shem MiShmuel, Vaetchanan 1:1-2"},
                "segments": [{"seg_index": 1, "source_raw": "שנת תר״ע", "source_nikud": "שְׁנַת תר״ע"}],
                "citations": [],
                "parallels": [],
                "self_refs": [],
            }
            orig_bytes = json.dumps(shard_payload, ensure_ascii=False, indent=2).encode("utf-8")
            shard_p.write_bytes(orig_bytes)
            with (
                mock.patch.object(ecpi.bdc, "main", return_value=0) as m_bdc,
                mock.patch.object(ecpi.cep, "run_stage0", return_value={"shards": 1}) as m_s0,
            ):
                res = ecpi.enrich_all_existing_works(
                    dry_run=True,
                    data_dir=data_dir,
                    shards_dir=data_dir / "maamarim",
                    audits_dir=data_dir / "audits",
                    sqlite_path=td_p / "empty.sqlite",
                    citation_graph_path=td_p / "graph.sqlite",
                    quote_memory_path=td_p / "qmem.json",
                )
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["shards_scanned"], 1)
            m_bdc.assert_called_once_with(
                [
                    "--all-shards",
                    "--maamarim-dir",
                    str(data_dir / "maamarim"),
                    "--db-path",
                    str(td_p / "empty.sqlite"),
                    "--graph-path",
                    str(td_p / "graph.sqlite"),
                    "--dry-run",
                ]
            )
            m_s0.assert_not_called()
            self.assertEqual(shard_p.read_bytes(), orig_bytes)
            self.assertFalse((td_p / "qmem.json").exists())
            self.assertFalse((td_p / "graph.sqlite").exists())


if __name__ == "__main__":
    unittest.main()
