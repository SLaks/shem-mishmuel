"""Offline regression tests for upgraded inline self-references, backfill, and Step 6B external bmak."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import assemble_and_merge as aam  # noqa: E402
import extract_vague_refs as evr  # noqa: E402
import temporal_selfref_resolver as tsr  # noqa: E402
import validate_batch as vb  # noqa: E402
import verify_stage_outputs as vso  # noqa: E402
from smlib.catalog import (  # noqa: E402
    LITURGICAL_CALENDAR_ORDER,
    NODE_CATALOG,
    is_chronologically_prior_sm,
)
from smlib.io import open_sqlite  # noqa: E402


def _make_shard(
    mid: str,
    sec_id: str,
    yr_num: int,
    prov_ref: str,
    segs: list[tuple[int, str, str]],
    *,
    citations: list[dict] | None = None,
    self_refs: list[dict] | None = None,
    parallels: list[dict] | None = None,
) -> dict:
    return {
        "schema_version": "2.0.0",
        "maamar_id": mid,
        "volume_id": "moadim" if sec_id in ("chanukah", "rosh-hashanah") else "bereishis",
        "section_id": sec_id,
        "sequence_in_year": 1,
        "year": {
            "hebrew": 'תרע"ד' if yr_num == 5674 else 'תרע"ב',
            "numeric": yr_num,
            "historical_era": "pre_wwi_sochatchov",
            "era_label_he": "סוכטשוב",
        },
        "occasion": {"tags": ["shabbos_kodesh"], "label_he": "שבת קודש"},
        "title": {"header_he": f"כותרת {mid}", "dibur_hamatchil_he": segs[0][1][:24]},
        "provenance": {
            "sefaria_ref": prov_ref,
            "sefaria_url": f"https://www.sefaria.org/{prov_ref.replace(' ', '_')}",
            "source_version_title": "Test",
        },
        "mavo": {
            "summary_he": "סיכום המאמר לדוגמה",
            "opening_anchor": {
                "sefaria_ref": "Genesis 1:1",
                "display_ref_he": "בראשית א׳:א׳",
                "sefaria_url": "https://www.sefaria.org/Genesis.1.1",
            },
            "kushyos": [],
            "core_yesod": {"statement_he": "יסוד", "intellectual_roots": []},
            "avodah_takeaway_he": "עבודה",
        },
        "segments": [
            {
                "seg_index": si,
                "discourse_role": "yesod",
                "sefaria_segment_ref": sref,
                "source_raw": raw,
                "source_nikud": raw,
                "step_he": f"סיכום אות {si}",
            }
            for si, raw, sref in segs
        ],
        "citations": citations or [],
        "parallels": parallels or [],
        **({"self_refs": self_refs} if self_refs else {}),
        "theme_memberships": [],
    }


def _populate_test_sqlite(db_path: Path) -> None:
    with open_sqlite(db_path) as con:
        con.execute(
            """CREATE TABLE shem_mishmuel_corpus (
                unit_ref TEXT PRIMARY KEY,
                section_id TEXT NOT NULL,
                section_title_he TEXT NOT NULL,
                volume_id TEXT NOT NULL,
                chapter INTEGER NOT NULL,
                start_seg INTEGER NOT NULL,
                end_seg INTEGER NOT NULL,
                year_he TEXT NOT NULL,
                year_num INTEGER NOT NULL,
                occasion_he TEXT NOT NULL,
                sefaria_url TEXT NOT NULL,
                he_text TEXT NOT NULL,
                he_consonants TEXT NOT NULL,
                word_count INTEGER NOT NULL,
                he_ref TEXT NOT NULL DEFAULT ''
            )"""
        )
        con.execute(
            """CREATE VIRTUAL TABLE shem_mishmuel_corpus_fts USING fts5(
                unit_ref UNINDEXED,
                he_consonants,
                shingles_4gram
            )"""
        )
        con.execute(
            """CREATE TABLE cocitations (
                anchor_ref TEXT NOT NULL,
                target_ref TEXT NOT NULL,
                category TEXT NOT NULL,
                PRIMARY KEY (anchor_ref, target_ref)
            )"""
        )
        con.execute(
            """CREATE TABLE beit_abba_echo_clusters (
                cluster_id TEXT PRIMARY KEY,
                representative_he TEXT NOT NULL,
                stems_json TEXT NOT NULL,
                member_count INTEGER NOT NULL,
                parshiyos_count INTEGER NOT NULL,
                members_json TEXT NOT NULL
            )"""
        )
        con.execute(
            """CREATE TABLE beit_abba_echo_members (
                unit_ref TEXT NOT NULL,
                cluster_id TEXT NOT NULL,
                section_id TEXT NOT NULL,
                span_he TEXT NOT NULL,
                cue_he TEXT NOT NULL,
                PRIMARY KEY (unit_ref, cluster_id)
            )"""
        )
        rows = [
            (
                "Shem MiShmuel, Rosh Hashanah 2",
                "rosh-hashanah",
                "ראש השנה",
                "moadim",
                2,
                1,
                2,
                'תרע"ד',
                5674,
                "ראש השנה",
                "https://www.sefaria.org/Shem_MiShmuel%2C_Rosh_Hashanah.2",
                "שמות קין והבל מורים על מהותם הפנימית שקין הוא מלשון קנין והבל הוא ביטול ורוחניות עליונה",
                "שמות קין והבל מורים על מהותם הפנימית שקין הוא מלשון קנין והבל הוא ביטול ורוחניות עליונה",
                36,
                "שם משמואל, ראש השנה ב׳",
            ),
            (
                "Shem MiShmuel, Vayeshev 3",
                "vayeshev",
                "פרשת וישב",
                "bereishis",
                3,
                1,
                2,
                'תרע"ד',
                5674,
                "שבת",
                "https://www.sefaria.org/Shem_MiShmuel%2C_Vayeshev.3",
                "כ" + '״ק אבי אדמו"ר פירש בענין מכירת יוסף וגלות מצרים שנתבררו ניצוצי הקדושה מעמקי הקליפות',
                "כק אבי אדמור פירש בענין מכירת יוסף וגלות מצרים שנתבררו ניצוצי הקדושה מעמקי הקליפות",
                34,
                "שם משמואל, וישב ג׳",
            ),
            (
                "Shem MiShmuel, Miketz 8:1-2",
                "miketz",
                "פרשת מקץ",
                "bereishis",
                8,
                1,
                2,
                'תרע"ו',
                5676,
                "שבת",
                "https://www.sefaria.org/Shem_MiShmuel%2C_Miketz.8.1-2",
                "אש יש בו שני מיני פעולות ששורף את הקש והגבבא ומחמם את הלבבות לעבודת השם יתברך",
                "אש יש בו שני מיני פעולות ששורף את הקש והגבבא ומחמם את הלבבות לעבודת השם יתברך",
                35,
                "שם משמואל, מקץ ח׳:א׳–ב׳",
            ),
        ]
        for r in rows:
            con.execute(
                "INSERT INTO shem_mishmuel_corpus VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                r,
            )
            con.execute(
                "INSERT INTO shem_mishmuel_corpus_fts(unit_ref, he_consonants, shingles_4gram) VALUES (?,?,?)",
                (r[0], r[12], ""),
            )
        con.execute(
            "INSERT INTO cocitations VALUES (?,?,?)",
            ("Genesis 4:1", "Shem MiShmuel, Rosh Hashanah 2", "Chasidut"),
        )
        con.execute(
            "INSERT INTO beit_abba_echo_clusters VALUES (?,?,?,?,?,?)",
            (
                "bae-test01",
                "מכירת יוסף וגלות מצרים שנתבררו ניצוצי הקדושה",
                json.dumps(["מכיר", "יוסף", "מצר", "ניצוצ"], ensure_ascii=False),
                2,
                2,
                "[]",
            ),
        )
        con.execute(
            "INSERT INTO beit_abba_echo_members VALUES (?,?,?,?,?)",
            ("Shem MiShmuel, Vayeshev 3", "bae-test01", "vayeshev", "מכירת יוסף", 'אבי אדמו"ר'),
        )
        con.commit()


class TestSelfRefPipelineAndBackfill(unittest.TestCase):
    def test_expanded_lexicon_and_external_bmak_routing(self) -> None:
        text = (
            'ויתבאר עפ"י מה שהגדנו במק"א שהשמות של קין והבל מורים על מהותם, '
            'וכמו שכתבנו בזה במק"א בענין הנרות, ומבואר אצלינו במק"א שהוא דוקא, '
            'וכבר הגדנו בשם כ"ק אבי אדמו"ר זצללה"ה, וכמשל הזוה"ק במק"א שהיוצא מחושך.'
        )
        cues = tsr.extract_self_ref_cues(text, "chanukah")
        exacts = [c.exact_text for c in cues]
        self.assertTrue(any("מה שהגדנו במק" in e for e in exacts), msg=f"Missing full phrase in {exacts}")
        self.assertTrue(any("שכתבנו בזה במק" in e for e in exacts), msg=f"Missing middle-modifier phrase in {exacts}")
        self.assertTrue(any("מבואר אצלינו במק" in e for e in exacts), msg=f"Missing אצלינו phrase in {exacts}")
        self.assertTrue(any("כבר הגדנו" in e for e in exacts), msg=f"Missing כבר הגדנו in {exacts}")
        self.assertFalse(any("הזוה" in text[max(0, c.char_start - 12) : c.char_end] for c in cues))

        # External-work במק"א must be captured by Step 6B extract_vague_refs as external_work_bmak
        m_ext = evr.VAGUE_CUE_RE.search(text)
        self.assertIsNotNone(m_ext)
        assert m_ext is not None
        self.assertIn("זוה", m_ext.group(0))
        self.assertEqual(evr.classify_cue_family(m_ext.group(0)), "external_work_bmak")
        self.assertEqual(evr.classify_cue_family("במקובלים"), "kabbalah_chachmei_haemet")
        self.assertEqual(evr.classify_cue_family("בספרי המקובלים"), "kabbalah_chachmei_haemet")
        self.assertEqual(evr.classify_cue_family('כמשל הזוה"ק במק"א'), "external_work_bmak")
        self.assertEqual(evr.classify_cue_family("הזוהר במקום אחר"), "external_work_bmak")

    def test_liturgical_calendar_order_and_all_years_fallback(self) -> None:
        catalog_secs = {meta[0] for meta in NODE_CATALOG.values()}
        self.assertTrue(catalog_secs <= set(LITURGICAL_CALENDAR_ORDER.keys()))

        # Same year 5674: Rosh Hashanah (Tishrei) precedes Chanukah (Kislev), even though order_in_vol was 2 vs 9
        self.assertTrue(is_chronologically_prior_sm(5674, "chanukah", 4, 1, 5674, "rosh-hashanah", 2, 1))
        # Same year, same section: earlier chapter precedes later chapter
        self.assertTrue(is_chronologically_prior_sm(5674, "chanukah", 4, 1, 5674, "chanukah", 2, 1))
        # Later year is NOT chronologically prior
        self.assertFalse(is_chronologically_prior_sm(5674, "chanukah", 4, 1, 5676, "miketz", 8, 1))

        with tempfile.TemporaryDirectory() as tmpd:
            dbp = Path(tmpd) / "sm.sqlite"
            _populate_test_sqlite(dbp)
            with open_sqlite(dbp, readonly=True) as con:
                # Same-year Tishrei hit should resolve without fallback
                res_same_yr = tsr.resolve_self_refs_for_unit(
                    con,
                    unit_ref="Shem MiShmuel, Chanukah 4",
                    section_id="chanukah",
                    year_num=5674,
                    chapter=4,
                    unit_text='עפ"י מה שהגדנו במק"א שהשמות של קין והבל מורים על מהותם הפנימית שקין הוא קנין',
                )
                self.assertTrue(any(r["target_ref"] == "Shem MiShmuel, Rosh Hashanah 2" for r in res_same_yr))

                # When the only matching unit is in a later year (5676), all-years fallback still recovers it
                res_fb = tsr.resolve_self_refs_for_unit(
                    con,
                    unit_ref="Shem MiShmuel, Chanukah 4",
                    section_id="chanukah",
                    year_num=5674,
                    chapter=4,
                    unit_text='עפי"מ שאמרנו במק"א שאש יש בו שני מיני פעולות ששורף את הקש ומחמם את הלבבות',
                )
                self.assertTrue(any(r["target_ref"] == "Shem MiShmuel, Miketz 8:1-2" for r in res_fb))

    def test_step6e_author_blind_merge_scope_overrides_and_backfill(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            tmp = Path(tmpd)
            dbp = tmp / "sefaria.sqlite"
            _populate_test_sqlite(dbp)

            shards_dir = tmp / "maamarim"
            (shards_dir / "chanukah").mkdir(parents=True, exist_ok=True)
            (shards_dir / "vayeshev").mkdir(parents=True, exist_ok=True)

            ch_raw = (
                'ויתבאר עפ"י מה שהגדנו במק"א שהשמות של קין והבל מורים על מהותם הפנימית שקין הוא קנין והבל ביטול. '
                'וגם עפי"מ שאמרנו במק"א שאש יש בו שני מיני פעולות ששורף את הקש והגבבא ומחמם את הלבבות.'
            )
            ch_shard = _make_shard(
                "chanukah-5674-07",
                "chanukah",
                5674,
                "Shem MiShmuel, Chanukah 4",
                [(1, ch_raw, "Shem MiShmuel, Chanukah 4:1")],
                citations=[
                    {
                        "citation_id": "cit-chanukah-5674-07-01",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 33, "char_end": 41, "exact_text": "קין והבל"},
                        "category": "tanach",
                        "citation_mode": "paraphrase",
                        "usage_role": "proof_text",
                        "display_ref_he": "בראשית ד׳:א׳",
                        "sefaria_ref": "Genesis 4:1",
                        "sefaria_url": "https://www.sefaria.org/Genesis.4.1",
                        "canonical_excerpt_he": "והאדם ידע",
                        "diyuk_check": {"has_verbal_diyuk": False, "diyuk_phrase_in_sefaria": True},
                        "verification": {
                            "status": "verified_exact",
                            "method": "deterministic_ngram",
                            "confidence": 0.95,
                            "audit_id": "aud-cit-1",
                        },
                    }
                ],
            )
            vy_raw = "דברי פתיחה בפרשת וישב."
            vy_shard = _make_shard(
                "vayeshev-5674-01",
                "vayeshev",
                5674,
                "Shem MiShmuel, Vayeshev 1",
                [(1, vy_raw, "Shem MiShmuel, Vayeshev 1:1")],
                self_refs=[
                    {
                        "self_ref_id": "sref-existing-vy",
                        "seg_index": 1,
                        "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "דברי "},
                        "cue_kind": "generic_self",
                        "target_unit_ref": "Shem MiShmuel, Noach 1",
                        "display_ref_he": "שם משמואל, נח א׳",
                        "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel%2C_Noach.1",
                        "target_excerpt_he": "קיים",
                        "resolution_method": "blind_verified",
                        "confidence": 0.9,
                    }
                ],
            )
            (shards_dir / "chanukah" / "chanukah-5674-07.json").write_text(
                json.dumps(ch_shard, ensure_ascii=False), encoding="utf-8"
            )
            (shards_dir / "vayeshev" / "vayeshev-5674-01.json").write_text(
                json.dumps(vy_shard, ensure_ascii=False), encoding="utf-8"
            )

            run_dir = tmp / "run_01"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "chanukah"}]}), encoding="utf-8"
            )

            rc = tsr.prepare_inline_selfref_candidates(
                run_dir,
                shards_dir=shards_dir,
                db_path=dbp,
            )
            self.assertEqual(rc, 0)
            cand_doc = json.loads((run_dir / "selfref_candidates.json").read_text(encoding="utf-8"))
            self.assertEqual(cand_doc["scoped_maamar_ids"], ["chanukah-5674-07"])
            self.assertGreaterEqual(len(cand_doc["items"]), 2)
            # Top-K slate populated
            self.assertGreaterEqual(len(cand_doc["items"][0]["candidates"]), 1)

            # Author selection + validation
            self.assertEqual(tsr.prepare_selfref_author_batches(run_dir, shards_dir=shards_dir), 0)
            srabatch = json.loads((run_dir / "selfref_author_batches" / "srabatch_01.json").read_text(encoding="utf-8"))
            selections = [
                {"sref_id": it["sref_id"], "pick": 0, "reason_he": "המאמר המוצע עוסק ישירות בנושא המובא כאן"}
                for it in srabatch
            ]
            n_checked, errs, _w = vb.validate_selfref_author(srabatch, selections)
            self.assertEqual(n_checked, len(srabatch))
            self.assertEqual(errs, [])
            (run_dir / "selfref_authored").mkdir(parents=True, exist_ok=True)
            (run_dir / "selfref_authored" / "srauthored_01.json").write_text(
                json.dumps({"selections": selections}, ensure_ascii=False), encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}):
                self.assertEqual(vso.check_selfref_author_stage(run_dir), 0)

            # Blind preparation + validation + merge
            self.assertEqual(tsr.prepare_selfref_blind(run_dir, canary_seed=42, shards_dir=shards_dir, db_path=dbp), 0)
            key_doc = json.loads((run_dir / "selfref_blind_key.json").read_text(encoding="utf-8"))
            blind_meta = key_doc["blind_items_meta"]
            self.assertGreaterEqual(sum(1 for m in blind_meta.values() if m["is_canary"]), 1)

            srbbatch = json.loads((run_dir / "selfref_blind_batches" / "srbbatch_01.json").read_text(encoding="utf-8"))
            verdicts = [
                {
                    "blind_id": it["blind_id"],
                    "src_claim_he": "המאמר מזכיר את מהות השמות של קין והבל שהתבאר במקום אחר",
                    "tgt_claim_he": "המקור המוצע מבאר את סוד שמות קין והבל או מהות האש",
                    "verdict": "rejected" if blind_meta[it["blind_id"]]["is_canary"] else "accepted",
                }
                for it in srbbatch
            ]
            (run_dir / "selfref_blind_verdicts").mkdir(parents=True, exist_ok=True)
            (run_dir / "selfref_blind_verdicts" / "srbverdict_01.json").write_text(
                json.dumps({"verdicts": verdicts}, ensure_ascii=False), encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}):
                self.assertEqual(vso.check_selfref_blind_stage(run_dir), 0)

            overrides_p = tmp / "selfref_overrides.json"
            overrides_p.write_text(json.dumps({"overrides": []}), encoding="utf-8")
            self.assertEqual(
                tsr.merge_selfref_verdicts(
                    run_dir,
                    shards_dir=shards_dir,
                    overrides_path=overrides_p,
                ),
                0,
            )
            self.assertTrue((run_dir / "unresolved_self_refs.json").exists())

            # Unscoped vayeshev shard must NOT have been wiped
            vy_after = json.loads((shards_dir / "vayeshev" / "vayeshev-5674-01.json").read_text(encoding="utf-8"))
            self.assertEqual(len(vy_after.get("self_refs") or []), 1)

            # Now import Miketz 8:1-2 and Rosh Hashanah 2 and verify automatic backfill links target_maamar_id + exact target_seg_index!
            ch_after = json.loads((shards_dir / "chanukah" / "chanukah-5674-07.json").read_text(encoding="utf-8"))
            self.assertTrue(len(ch_after.get("self_refs") or []) >= 2)
            # Before Miketz is assembled, target_maamar_id is absent for Miketz ref
            mk_sref = next(
                (sr for sr in ch_after["self_refs"] if sr["target_unit_ref"] == "Shem MiShmuel, Miketz 8:1-2"), None
            )
            self.assertIsNotNone(mk_sref)
            assert mk_sref is not None
            self.assertNotIn("target_maamar_id", mk_sref)

            mk_shard = _make_shard(
                "miketz-5676-08",
                "miketz",
                5676,
                "Shem MiShmuel, Miketz 8:1-2",
                [
                    (1, "פתיחה לפרשת מקץ בענין יוסף הצדיק.", "Shem MiShmuel, Miketz 8:1"),
                    (
                        2,
                        "אש יש בו שני מיני פעולות ששורף את הקש והגבבא ומחמם את הלבבות לעבודת השם יתברך.",
                        "Shem MiShmuel, Miketz 8:2",
                    ),
                ],
            )
            # Also verify intra_shem_mishmuel parallel backfill
            ch_after["parallels"] = [
                {
                    "parallel_id": "par-ch-01",
                    "seg_index": 1,
                    "relationship_type": "thematic_elaboration",
                    "target_work": {
                        "work_he": "שם משמואל",
                        "author_he": "רבי שמואל בורנשטיין",
                        "intellectual_stream": "intra_shem_mishmuel",
                        "stream_label_he": "הקבלות פנימיות",
                    },
                    "sefaria_ref": "Shem MiShmuel, Miketz 8:1-2",
                    "display_ref_he": "שם משמואל, מקץ ח׳:א׳–ב׳",
                    "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel%2C_Miketz.8.1-2",
                    "target_excerpt_he": "אש יש בו שני מיני פעולות ששורף את הקש",
                    "dibur_hamatchil_he": "אש",
                    "footnote_he": "השוואה פנימית",
                    "verification": {
                        "status": "blind_verified",
                        "method": "blind_agent",
                        "confidence": 0.9,
                        "audit_id": "aud-par-1",
                    },
                }
            ]
            docs_map = {
                "chanukah-5674-07": ch_after,
                "vayeshev-5674-01": vy_after,
                "miketz-5676-08": mk_shard,
            }
            bf = tsr.backfill_assembled_selfref_targets(docs_map)
            self.assertIn("chanukah-5674-07", bf["changed_maamar_ids"])
            self.assertEqual(mk_sref["target_maamar_id"], "miketz-5676-08")
            self.assertEqual(mk_sref["target_seg_index"], 2)
            self.assertEqual(ch_after["parallels"][0]["target_maamar_id"], "miketz-5676-08")

    def test_sub_segment_alignment_protects_self_refs(self) -> None:
        raw = 'תחילת הפסקה הארוכה. וענין זה הוא עפי"מ שהגדנו במק"א שצריך בירור. וסיום הפסקה.'
        # Split starts inside `שהגדנו במק"א`
        subs = [
            {"sub_index": 1, "raw_start": 0, "raw_end": 44, "step_he": "חלק א"},
            {"sub_index": 2, "raw_start": 45, "raw_end": len(raw), "step_he": "חלק ב"},
        ]
        srefs = [{"source_anchor": {"char_start": 30, "char_end": 49, "exact_text": 'עפי"מ שהגדנו במק"א'}}]
        aligned = aam._align_sub_segments_to_citations(raw, subs, [], srefs)
        self.assertFalse(30 < aligned[1]["raw_start"] and 49 > aligned[0]["raw_end"])


if __name__ == "__main__":
    unittest.main()
