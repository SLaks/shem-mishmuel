"""Offline, zero-token end-to-end mini-pipeline integration test (`test_e2e_mini_pipeline.py`).

Exercises the declarative `PIPELINE_STAGES` manifest, Phase 2 apparatus (`prepare` + replayed
recorded verdicts + `apply`), Cross-Year evolution (`prepare` + replayed recorded verdicts +
`apply` -> corpus-wide persisted `cross_year_verified_edges.json`), `corpus_commit` full
re-compile idempotency, `validate_batch.py` on all newly registered `--kind`s, and
`verify_stage_outputs.py` on `phase2-blind` and `cross-year-blind` — at **zero LLM tokens**
and **zero network calls**.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import cross_year_evolution as cye
import enrich_phase2_apparatus as ep2
import validate_batch as vb
import verify_stage_outputs as vso
from smlib.audits_store import load_audits_doc
from smlib.blind import GateError
from smlib.corpus_commit import rebuild_and_commit_corpus_indexes
from smlib.cross_year import load_verified_cross_year_edges, save_verified_cross_year_edges
from smlib.io import open_sqlite
from smlib.pipeline_manifest import (
    PIPELINE_STAGES,
    all_required_batch_kinds,
    all_required_verifier_stages,
    validate_manifest_dag,
)


def _make_mini_shards() -> dict[str, dict[str, Any]]:
    """Build 2 realistic synthetic maamarim spanning 2 years of Chanukah for offline E2E replay."""
    base_mavo = {
        "summary_he": "ביאור ענין אור הגנוז בחנוכה והקשר בין שמן המשחה לנרות המנורה.",
        "opening_anchor": {
            "display_ref_he": "בראשית רבה ג:ו",
            "sefaria_ref": "Bereshit Rabbah 3:6",
            "opening_quote_he": "אור שברא הקדוש ברוך הוא ביום הראשון",
        },
        "kushyos": [
            {
                "kushya_id": "k1",
                "question_he": "מה ענין אור הגנוז לנרות חנוכה",
                "resolved_in_segs": [1],
            }
        ],
        "core_yesod": {
            "statement_he": "האור הגנוז מאיר בימי החנוכה על ידי מסירות נפש לתורה.",
            "intellectual_roots": ["תורת סוכטשוב וקוצק"],
            "halacha_to_chassidus_bridge": {
                "halachic_topic_he": "הדלקת נר חנוכה משקיעת החמה",
                "source_ref_he": "שבת כא ע״ב",
                "conceptual_translation_he": "הארת האור הגנוז בזמן הסתר וחושך הגלות",
            },
        },
        "avodah_takeaway_he": "להאיר אור התורה גם בשעת הסתר.",
    }

    s1_raw = (
        "איתא במדרש בראשית רבה אור שברא הקדוש ברוך הוא ביום הראשון גנזו לצדיקים לעתיד לבוא, "
        "כי תורת ה׳ תמימה משיבת נפש ונר מצוה ותורה אור, וזהו ענין נרות חנוכה."
    )
    s2_raw = (
        "וכבר ביארנו אשתקד בענין אור הגנוז שברא הקדוש ברוך הוא ביום הראשון, "
        "ומשל לנר המאיר בחושך הלילה והנמשל הוא הארת התורה בנפש ישראל."
    )

    def _shard(mid: str, yr_num: int, yr_he: str, raw: str, seq: int) -> dict[str, Any]:
        return {
            "schema_version": "2.0.0",
            "maamar_id": mid,
            "volume_id": "bereishis",
            "section_id": "chanukah",
            "sequence_in_year": seq,
            "year": {"hebrew": yr_he, "numeric": yr_num},
            "occasion": {"hebrew": "לחנוכה", "english": "For Chanukah"},
            "title": {"header_he": f"חנוכה {yr_he}", "dibur_hamatchil_he": "אור שברא הקב״ה"},
            "provenance": {
                "sefaria_ref": f"Shem MiShmuel, Chanukah {seq}",
                "sefaria_url": f"https://www.sefaria.org/Shem_MiShmuel,_Chanukah.{seq}",
                "source_version_title": "Shem MiShmuel -- Piotrkow",
            },
            "mavo": base_mavo,
            "segments": [
                {
                    "seg_index": 1,
                    "sefaria_segment_ref": f"Shem MiShmuel, Chanukah {seq}:1",
                    "source_raw": raw,
                    "source_nikud": raw,
                    "step_he": "פתיחה בענין אור הגנוז בחנוכה",
                    "resolves_kushya_ids": ["k1"],
                    "rashei_tevos": [],
                    "glosses_he": [],
                }
            ],
            "citations": [
                {
                    "citation_id": f"cit-{mid}-01",
                    "seg_index": 1,
                    "source_anchor": {
                        "char_start": raw.index("אור"),
                        "char_end": raw.index("הראשון") + len("הראשון"),
                        "exact_text": raw[raw.index("אור") : raw.index("הראשון") + len("הראשון")],
                    },
                    "category": "midrash_aggadah",
                    "citation_mode": "direct_quote",
                    "usage_role": "opening_catalyst",
                    "display_ref_he": "בראשית רבה ג:ו",
                    "sefaria_ref": "Bereshit Rabbah 3:6",
                    "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.3.6",
                    "canonical_excerpt_he": "אור שברא הקדוש ברוך הוא ביום הראשון אדם צופה בו מסוף העולם ועד סופו",
                    "source_text_available": True,
                    "source_provider": "sefaria",
                    "source_license": "Public Domain",
                    "verification": {
                        "status": "verified_exact",
                        "method": "deterministic_local_db",
                        "confidence": 0.99,
                        "audit_id": f"aud-cit-{mid}-01",
                    },
                }
            ],
            "parallels": [],
            "self_refs": [],
        }

    return {
        "chanukah-5671-01": _shard("chanukah-5671-01", 5671, 'תרע"א', s1_raw, 1),
        "chanukah-5672-01": _shard("chanukah-5672-01", 5672, 'תרע"ב', s2_raw, 2),
    }


class TestOfflineZeroTokenMiniPipeline(unittest.TestCase):
    def test_pipeline_manifest_dag_and_cli_parity(self) -> None:
        errors = validate_manifest_dag()
        self.assertEqual(errors, [], f"Pipeline manifest DAG errors: {errors}")

        # Verify every batch_kind in manifest is registered in validate_batch.VALIDATORS
        for kind in all_required_batch_kinds():
            self.assertIn(kind, vb.VALIDATORS, f"Manifest batch_kind {kind!r} missing from validate_batch.VALIDATORS")

        # Verify post_merge_verify comes strictly after nikud_homographs, phase2_apparatus, and enrich_post_import
        order = {s.stage_id: idx for idx, s in enumerate(PIPELINE_STAGES)}
        self.assertGreater(order["post_merge_verify"], order["nikud_homographs"])
        self.assertGreater(order["post_merge_verify"], order["phase2_apparatus"])
        self.assertGreater(order["post_merge_verify"], order["cross_year_evolution"])
        self.assertGreater(order["post_merge_verify"], order["enrich_post_import"])
        self.assertIn("phase2-blind", all_required_verifier_stages())
        self.assertIn("cross-year-blind", all_required_verifier_stages())

    def test_zero_token_replay_phase2_cross_year_and_recompile_survival(self) -> None:
        """Full offline replay with stubbed LLM verdicts: zero tokens, zero network, proves persistence across re-commit."""
        shards = _make_mini_shards()
        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(Path(td) / "issues.jsonl")}),
        ):
            tdir = Path(td)
            data_dir = tdir / "data"
            local_db_dir = tdir / "local_db"
            shards_dir = data_dir / "maamarim"
            audits_dir = data_dir / "audits"
            run_dir = local_db_dir / "runs" / "mini_e2e"
            run_dir.mkdir(parents=True, exist_ok=True)
            audits_dir.mkdir(parents=True, exist_ok=True)

            # Seed minimal offline SQLite DB
            db_p = local_db_dir / "sefaria.sqlite"
            with open_sqlite(db_p, readonly=False) as con:
                con.execute(
                    "CREATE TABLE segments ("
                    "sefaria_ref TEXT PRIMARY KEY, book_he TEXT, he_text TEXT, "
                    "category TEXT, he_consonants TEXT, he_ref TEXT)"
                )
                con.executemany(
                    "INSERT INTO segments VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (
                            "Bereshit Rabbah 3:6",
                            "בראשית רבה",
                            "אור שברא הקדוש ברוך הוא ביום הראשון אדם צופה בו מסוף העולם ועד סופו",
                            "midrash_aggadah",
                            "אור שברא הקדוש ברוך הוא ביום הראשון אדם צופה בו מסוף העולם ועד סופו",
                            "בראשית רבה ג:ו",
                        ),
                        (
                            "Yefeh Toar on Bereshit Rabbah 3:6:1",
                            "יפה תואר על בראשית רבה",
                            "פירש יפה תואר כי האור הגנוז מתגלה לצדיקים בימי החנוכה ובשמחת התורה.",
                            "midrash_aggadah",
                            "פירש יפה תואר כי האור הגנוז מתגלה לצדיקים בימי החנוכה ובשמחת התורה",
                            "יפה תואר על בראשית רבה ג:ו",
                        ),
                        (
                            "Psalms 19:8",
                            "תהלים",
                            "תורת יהוה תמימה משיבת נפש עדות יהוה נאמנה מחכימת פתי",
                            "tanach",
                            "תורת יהוה תמימה משיבת נפש עדות יהוה נאמנה מחכימת פתי",
                            "תהלים יט:ח",
                        ),
                    ],
                )
                con.commit()

            # Write synthetic shards and initial audits
            shard_map: dict[str, tuple[Path, dict[str, Any]]] = {}
            base_audits: list[dict[str, Any]] = []
            for mid, doc in shards.items():
                sp = shards_dir / doc["section_id"] / f"{mid}.json"
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
                shard_map[mid] = (sp, doc)
                base_audits.append(
                    {
                        "audit_id": f"aud-cit-{mid}-01",
                        "connection_class": "citation",
                        "target_object_id": f"cit-{mid}-01",
                        "context_isolation_guarantee": {
                            "fresh_stateless_session": True,
                            "generator_cot_excluded": True,
                            "generator_rationale_excluded_in_stage1": True,
                            "target_text_fetched_from_local_db": True,
                        },
                        "blind_inputs": {
                            "shem_mishmuel_ref": "Shem MiShmuel, Chanukah 1:1",
                            "candidate_sefaria_ref": "Bereshit Rabbah 3:6",
                        },
                        "deterministic_checks": {
                            "ref_exists_in_local_sefaria_db": True,
                            "anchor_substring_exact": True,
                            "ngram_jaccard_overlap": 1.0,
                        },
                        "verdict": "accepted",
                    }
                )
            (audits_dir / "chanukah.json").write_text(
                json.dumps({"schema_version": "1.0.0", "audits": base_audits}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (audits_dir / "index.json").write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "total_audits": len(base_audits),
                        "shards": {"chanukah": len(base_audits)},
                        "files": ["data/audits/chanukah.json"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            # 1. Phase 2 Prepare -> verify realistic schema-identical decoys (no giveaway text or "nonce")
            idf_map = {"תורת": 4.2, "תמימה": 6.5, "משיבת": 6.8, "נפש": 3.5}
            with open_sqlite(db_p, readonly=True) as con:
                ep2.prepare_phase2_blind_batches(
                    {m: d for m, (_p, d) in shard_map.items()},
                    run_dir=run_dir,
                    sqlite_cur=con.cursor(),
                    idf_weights=idf_map,
                )
            exp_batch_raw = json.loads(
                (run_dir / "phase2_apparatus" / "expounders2" / "exp2_s2_batch_01.json").read_text(encoding="utf-8")
            )
            for item in exp_batch_raw["items"]:
                self.assertNotIn("nonce", item)
                self.assertNotIn("ואין שייכות", str(item.get("candidate_excerpt_he") or ""))
                self.assertIn("allowed_stances", item)

            # 2. Verify missing-canary verdict gate blocks before apply
            with self.assertRaises(GateError):
                ep2.apply_phase2_blind_verdicts(shard_map, run_dir=run_dir, tasks=("expounders2",))

            # 3. Replay recorded deterministic Phase 2 verdicts (0 LLM tokens) + verify via validate_batch & verify_stage_outputs
            for task in ep2.ALL_TASKS:
                t_dir = run_dir / "phase2_apparatus" / task
                k_doc = json.loads((t_dir / "blind_key.json").read_text(encoding="utf-8"))
                v_dir = t_dir / "verdicts"
                v_dir.mkdir(parents=True, exist_ok=True)
                v_rows: list[dict[str, Any]] = []
                for e in k_doc["entries"]:
                    acc = not e["is_canary"]
                    if task == "expounders2":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "stance": "expands" if acc else "parallel_reading",
                                "supercommentary_of": e.get("supercommentary_of", ""),
                                "stance_note_he": "מרחיב בביאור המקור" if acc else "",
                                "angle_label_he": "ביאור האור הגנוז" if acc else "",
                                "one_line_note_he": "מפרש על המדרש" if acc else "",
                                "confidence": 0.9 if acc else 0.1,
                            }
                        )
                    elif task == "girsa_diff":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "girsa_variant_kind": "intentional_reframe" if acc else "memory_paraphrase",
                                "girsa_variant_note_he": "שינוי לשון" if acc else "",
                                "confidence": 0.9 if acc else 0.1,
                            }
                        )
                    elif task == "scite_allusions":
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "sefaria_ref": e.get("candidate_ref", ""),
                                "matched_shingle_he": e.get("matched_shingle_he", ""),
                                "confidence": 0.9 if acc else 0.1,
                            }
                        )
                    else:
                        v_rows.append(
                            {
                                "blind_id": e["blind_id"],
                                "accepted": acc,
                                "kind": e.get("correspondence_kind") or "halacha_chassidus",
                                "title_he": e.get("correspondence_title_he") or "הקבלה",
                                "confidence": 0.9 if acc else 0.1,
                            }
                        )
                (v_dir / f"{task}_verdict_01.json").write_text(json.dumps(v_rows, ensure_ascii=False), encoding="utf-8")

            self.assertEqual(vso.check_phase2_blind_stage(run_dir), 0)
            ep2.apply_phase2_blind_verdicts(shard_map, run_dir=run_dir, sqlite_path=db_p, audits_dir=audits_dir)

            # 4. Cross-Year Evolution prepare -> replay verdicts -> persist into corpus-wide local_db store
            cy_prep = cye.prepare_cross_year_blind_batches(
                {m: d for m, (_p, d) in shard_map.items()},
                run_dir=run_dir,
            )
            self.assertGreaterEqual(cy_prep["real_candidates"], 1)
            cy_key = json.loads((run_dir / "cross_year_blind" / "cy_blind_key.json").read_text(encoding="utf-8"))
            cy_vdir = run_dir / "cross_year_blind" / "verdicts"
            cy_vdir.mkdir(parents=True, exist_ok=True)
            cy_vrows = [
                {
                    "blind_id": e["blind_id"],
                    "accepted": not e["is_canary"],
                    "relation": "deepens_mechanism" if not e["is_canary"] else "unrelated",
                    "note_he": "הרחבה בענין האור הגנוז" if not e["is_canary"] else "",
                    "confidence": 0.92 if not e["is_canary"] else 0.05,
                }
                for e in cy_key["entries"]
            ]
            (cy_vdir / "cyverdict_01.json").write_text(json.dumps(cy_vrows, ensure_ascii=False), encoding="utf-8")
            cy_batch_files = sorted((run_dir / "cross_year_blind").glob("cybatch_*.json"))
            self.assertGreaterEqual(len(cy_batch_files), 1)
            cy_batch_in = json.loads(cy_batch_files[0].read_text(encoding="utf-8"))
            _n, cy_errs, _w = vb.validate_cross_year_blind(cy_batch_in["items"], cy_vrows)
            self.assertEqual(cy_errs, [])

            cy_matrix_out = data_dir / "indexes" / "cross_year_matrix.json"
            cy_res = cye.apply_cross_year_blind_verdicts(
                {m: d for m, (_p, d) in shard_map.items()},
                run_dir=run_dir,
                matrix_out_path=cy_matrix_out,
            )
            self.assertGreaterEqual(cy_res["verified_edges_applied"], 1)

            # Persist into workspace local_db store and prove full corpus_commit preserves blind_verified edges!
            cy_store_path = local_db_dir / "cross_year_verified_edges.json"
            run_edges_raw = json.loads((run_dir / "cross_year_verified_edges.json").read_text(encoding="utf-8"))
            from smlib.schemas import CrossYearEdge

            save_verified_cross_year_edges(
                [CrossYearEdge.model_validate(e) for e in run_edges_raw["edges"]],
                path=cy_store_path,
                run_id="mini_e2e",
            )
            self.assertGreaterEqual(len(load_verified_cross_year_edges(cy_store_path)), 1)

            # 5. Full corpus_commit re-compile: verify blind_verified cross-year edges survive intact!
            all_docs = {m: json.loads(p.read_text(encoding="utf-8")) for m, (p, _d) in shard_map.items()}
            audits_doc = load_audits_doc(audits_dir, root=tdir)
            rebuild_and_commit_corpus_indexes(
                data_dir=data_dir,
                shard_docs=all_docs,
                audits_doc=audits_doc,
                sqlite_path=db_p,
                local_db_dir=local_db_dir,
                stage="mini_e2e_recompile",
            )
            persisted_matrix = json.loads(cy_matrix_out.read_text(encoding="utf-8"))
            all_matrix_edges: list[dict[str, Any]] = list(persisted_matrix.get("evolution_edges") or [])
            for g in persisted_matrix.get("groups", []):
                all_matrix_edges.extend(g.get("edges") or g.get("evolution_edges") or [])
                for row in g.get("rows", []):
                    all_matrix_edges.extend(row.get("evolution_edges") or [])
            blind_edges_after = [e for e in all_matrix_edges if e.get("provenance") == "blind_verified"]
            self.assertGreaterEqual(
                len(blind_edges_after),
                1,
                "blind_verified cross-year edges were wiped by rebuild_and_commit_corpus_indexes!",
            )

            # 6. Verify expounder-s1 and expounder-s2 stage verifiers read real manifest/key filenames & schemas
            from smlib.schemas import ExpounderStage1Verdict, ExpounderStage2Verdict

            (run_dir / "expounder_s1_manifest.json").write_text(
                json.dumps({"items": [{"bid": "es1-0001"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            (run_dir / "exp_s1_verdicts").mkdir(parents=True, exist_ok=True)
            (run_dir / "exp_s1_verdicts" / "es1verdict_001.json").write_text(
                json.dumps([{"bid": "es1-0001", "pass_to_s2": True}], ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertEqual(
                vso._check_generic_blind_stage(
                    run_dir,
                    stage_name="expounder-s1",
                    key_rel="expounder_s1_manifest.json",
                    verdicts_rel="exp_s1_verdicts",
                    verdict_pattern="es1verdict_*.json",
                    model_cls=ExpounderStage1Verdict,
                    require_decoys=False,
                ),
                0,
            )
            (run_dir / "expounder_internal_key.json").write_text(
                json.dumps(
                    {
                        "items": {
                            "es2-0001": {"bid": "es2-0001", "is_canary": False},
                            "es2-0002": {"bid": "es2-0002", "is_canary": True},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (run_dir / "exp_s2_verdicts").mkdir(parents=True, exist_ok=True)
            (run_dir / "exp_s2_verdicts" / "es2verdict_001.json").write_text(
                json.dumps(
                    [
                        {
                            "bid": "es2-0001",
                            "verdict": "accepted",
                            "relationship_tier": "primary_expounder",
                            "angle_label_he": "ביאור האור",
                            "one_line_note_he": "מפרש את המדרש",
                        },
                        {
                            "bid": "es2-0002",
                            "verdict": "rejected",
                            "relationship_tier": "primary_expounder",
                            "angle_label_he": "",
                            "one_line_note_he": "",
                        },
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                vso._check_generic_blind_stage(
                    run_dir,
                    stage_name="expounder-s2",
                    key_rel="expounder_internal_key.json",
                    verdicts_rel="exp_s2_verdicts",
                    verdict_pattern="es2verdict_*.json",
                    model_cls=ExpounderStage2Verdict,
                ),
                0,
            )


if __name__ == "__main__":
    unittest.main()
