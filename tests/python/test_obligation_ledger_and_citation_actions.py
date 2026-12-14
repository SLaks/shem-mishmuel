#!/usr/bin/env python3
"""Offline, -O-safe tests for P0 span-closure/memory/status-lattice, P1 obligation ledger, and P3 citation actions."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import ingest_user_report as iur  # noqa: E402
from smlib.adaptive_learning import AdaptiveLearningStore  # noqa: E402
from smlib.citation_actions import (  # noqa: E402
    build_blind_action_packet,
    execute_citation_action,
    rollback_citation_action,
)
from smlib.citation_matcher import close_citation_spans  # noqa: E402
from smlib.citation_scorer import CitationCorpusContext, check_status_lattice, score_citation  # noqa: E402
from smlib.corpus_quote_memory import _content_stem, _stem_equiv, build_corpus_quote_memory, find_memory_quote_matches  # noqa: E402
from smlib.obligation_ledger import (  # noqa: E402
    audit_maamar_obligations,
    check_obligations_ratchet,
    fold_construct_he,
    match_authority_with_folding,
    resolve_locator_obligation,
    strip_trailing_locator,
)


class TestSpanClosureMemoryAndStatusLattice(unittest.TestCase):
    def test_memory_mem_nun_folding_prevents_berakhot_split(self) -> None:
        self.assertEqual(_content_stem("בראשיהם"), _content_stem("בראשיהן"))
        self.assertEqual(_content_stem("יושבין"), _content_stem("יושבים"))
        self.assertTrue(_stem_equiv(_content_stem("בראשיהם"), _content_stem("בראשיהן")))

        raw_donor = "צדיקים יושבין ועטרותיהם בראשיהן ונהנים מזיו השכינה"
        donor_doc = {
            "maamar_id": "vayeshev-5671-01",
            "citations": [
                {
                    "citation_id": "cit-d1",
                    "seg_index": 2,
                    "citation_mode": "direct_quote",
                    "usage_role": "proof_text",
                    "sefaria_ref": "Berakhot 17a:12",
                    "source_provider": "sefaria",
                    "source_text_available": True,
                    "verification": {"status": "verified_exact"},
                    "source_anchor": {"char_start": 0, "char_end": len(raw_donor), "exact_text": raw_donor},
                }
            ],
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _qm_con:
            mem = build_corpus_quote_memory(
                shard_docs={"vayeshev-5671-01": donor_doc, "vayeshev-5672-01": donor_doc},
                sqlite_cur=_qm_con.cursor(),
                learning_path=None,
                write=False,
            )
        hits = find_memory_quote_matches("שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה", mem)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][2], "Berakhot 17a:12")

    def test_close_citation_spans_bridges_hole_and_clips_chain_child(self) -> None:
        raw = "שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה ואני הראש תבואתה לראש יוסף"
        cit_hole = {
            "citation_id": "cit-ber",
            "seg_index": 3,
            "sefaria_ref": "Berakhot 17a:12",
            "canonical_excerpt_he": "אֶלָּא צַדִּיקִים יוֹשְׁבִין וְעַטְרוֹתֵיהֶם בְּרָאשֵׁיהֶם וְנֶהֱנִים מִזִּיו הַשְּׁכִינָה",
            "source_anchor": {
                "char_start": raw.index("שהצדיקים"),
                "char_end": raw.index(" בראשיהם"),
                "exact_text": "שהצדיקים יושבין ועטרותיהם",
            },
            "extra_anchors": [
                {
                    "char_start": raw.index("ונהנים"),
                    "char_end": raw.index(" ואני"),
                    "exact_text": "ונהנים מזיו השכינה",
                }
            ],
        }
        cit_child = {
            "citation_id": "cit-deut",
            "seg_index": 3,
            "sefaria_ref": "Deuteronomy 33:16",
            "canonical_excerpt_he": "וּמִמֶּגֶד אֶרֶץ וּמְלֹאָהּ וּרְצוֹן שֹׁכְנִי סְנֶה תָּבוֹאתָה לְרֹאשׁ יוֹסֵף",
            "cited_via": [{"citation_id": "cit-mid", "sefaria_ref": "Bereshit Rabbah 100"}],
            "source_anchor": {
                "char_start": raw.index("הראש תבואתה"),
                "char_end": len(raw),
                "exact_text": "הראש תבואתה לראש יוסף",
            },
        }
        changed = close_citation_spans(raw, [cit_hole, cit_child], seg_index=3)
        self.assertTrue(changed)
        self.assertNotIn("extra_anchors", cit_hole)
        self.assertEqual(
            cit_hole["source_anchor"]["exact_text"], "שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה"
        )
        self.assertEqual(cit_child["source_anchor"]["exact_text"], "תבואתה לראש יוסף")

    def test_status_lattice_blocks_verified_exact_with_severe_flags_unless_reverified(self) -> None:
        cit = {
            "citation_id": "cit-x",
            "verification": {
                "status": "verified_exact",
                "audit_id": "aud-cit-x",
                "accuracy_scores": {"action_flags": ["EXPLICIT_WORK_MISMATCH"]},
            },
        }
        self.assertTrue(check_status_lattice(cit, {}))
        audits = {"aud-cit-x": {"verdict": "accepted", "blind_reverified_after_flags": True}}
        self.assertEqual(check_status_lattice(cit, audits), [])


class TestObligationLedgerAndActions(unittest.TestCase):
    def test_obligation_ledger_catches_rt_fold_locator_and_gloss_with_anaphora(self) -> None:
        self.assertEqual(fold_construct_he("תיקוני הזוהר"), "תיקוני זוהר")
        self.assertEqual(strip_trailing_locator("יערות דבש חלק ב"), ("יערות דבש", "חלק ב"))

        aliases = {
            "תיקוני זוהר": {
                "authority_id": "tikkunei_zohar",
                "category": "zohar_kabbalah",
                "sefaria_book_prefixes": ["Tikkunei Zohar%"],
            },
            "יערות דבש": {
                "authority_id": "yaarot_devash",
                "category": "rishonim",
                "sefaria_book_prefixes": ["Ya'arot Devash II%"],
            },
            "חגיגה": {
                "authority_id": "chagigah",
                "category": "bavli",
                "sefaria_book_prefixes": ["Chagigah%"],
            },
        }
        self.assertIsNotNone(match_authority_with_folding("ביערות דבש חלק ב", aliases))

        raw = 'בתי גואי ובתי בראי ועי\' ביע"ד ח"ב דרוש א\' ודברי תקה"ז וגם בתי גואי ובתי בראי האמור לעיל'
        doc = {
            "maamar_id": "miketz-5671-01",
            "segments": [
                {
                    "seg_index": 3,
                    "source_raw": raw,
                    "rashei_tevos": [
                        {
                            "char_start": raw.index('ביע"ד'),
                            "char_end": raw.index('ביע"ד') + 5,
                            "abbr": 'ביע"ד',
                            "expanded_he": "ביערות דבש",
                        },
                        {
                            "char_start": raw.index('תקה"ז'),
                            "char_end": raw.index('תקה"ז') + 5,
                            "abbr": 'תקה"ז',
                            "expanded_he": "תיקוני הזוהר",
                        },
                    ],
                    "glosses_he": [
                        {
                            "char_start": 0,
                            "char_end": 18,
                            "phrase_he": "בתי גואי ובתי בראי",
                            "gloss_he": "חדרים פנימיים בגמרא בחגיגה",
                        },
                        {
                            "char_start": raw.rindex("בתי גואי"),
                            "char_end": raw.rindex("בתי גואי") + 18,
                            "phrase_he": "בתי גואי ובתי בראי",
                            "gloss_he": "כאמור בגמרא",
                        },
                    ],
                }
            ],
            "citations": [],
            "self_refs": [],
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with tempfile.TemporaryDirectory() as _td, open_readonly_or_empty_sqlite(":memory:") as _ob_con:
            _store = AdaptiveLearningStore.load(Path(_td) / "lrn.json")
            _ob_cur = _ob_con.cursor()
            res = audit_maamar_obligations(
                doc, store=_store, sqlite_cur=_ob_cur, alias_lookup=aliases, non_source_aliases=set()
            )
            auths = {o["authority_id"] for o in res["tier1_undischarged"]}
            self.assertIn("tikkunei_zohar", auths)
            self.assertIn("yaarot_devash", auths)
            self.assertIn("chagigah", auths)

            # Once Chagigah 5b:11 discharges mention #1, mention #2 (tier2 repeat) discharges by anaphora
            doc["citations"].append(
                {
                    "citation_id": "cit-chag",
                    "seg_index": 3,
                    "category": "bavli",
                    "sefaria_ref": "Chagigah 5b:11",
                    "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "בתי גואי ובתי בראי"},
                }
            )
            res2 = audit_maamar_obligations(
                doc, store=_store, sqlite_cur=_ob_cur, alias_lookup=aliases, non_source_aliases=set()
            )
            chag_obs = [o for o in res2["obligations"] if o["channel"] == "gloss_source_ref"]
            self.assertEqual(chag_obs[0]["status"], "discharged_by_citation")

    def test_locator_resolution_d2_blind_first_and_ratchet(self) -> None:
        con = sqlite3.connect(":memory:")
        con.execute(
            "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, word_count INTEGER, he_text TEXT, he_ref TEXT)"
        )
        con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
        con.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            (
                "Yismach Moshe, Achrei Mot 1:1",
                "https://www.sefaria.org/Yismach_Moshe,_Achrei_Mot.1.1",
                20,
                "יש מיני צדיקים העובדים בשמחה",
                "",
            ),
        )
        con.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?, ?)",
            (
                "Yismach Moshe, Achrei Mot 2:1",
                "https://www.sefaria.org/Yismach_Moshe,_Achrei_Mot.2.1",
                20,
                "ענין אחר בפרשה",
                "",
            ),
        )
        con.commit()
        cur = con.cursor()
        # Low overlap -> D2 blind_review_top3
        res_blind = resolve_locator_obligation(
            "עבודה פנימית", ["Yismach Moshe, Achrei Mot"], cur, low_overlap_locator_policy="blind_first"
        )
        self.assertEqual(res_blind["resolution"], "blind_review_top3")
        self.assertEqual(len(res_blind["candidates"]), 2)
        con.close()

        with tempfile.TemporaryDirectory() as td:
            bp = Path(td) / "ratchet.json"
            bp.write_text(
                json.dumps({"tier1_undischarged_count": 5, "tier1_by_channel": {"rt_authority": 3}}), encoding="utf-8"
            )
            self.assertTrue(
                check_obligations_ratchet({"tier1_undischarged_count": 4, "tier1_by_channel": {"rt_authority": 2}}, bp)[
                    0
                ]
            )
            self.assertFalse(
                check_obligations_ratchet({"tier1_undischarged_count": 6, "tier1_by_channel": {"rt_authority": 2}}, bp)[
                    0
                ]
            )

    def test_citation_actions_tier_d_r_b_rollback_and_auto_degrade(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            journal_p = tdir / "actions.jsonl"
            learn_p = tdir / "learning.json"
            store = AdaptiveLearningStore.load(learn_p)

            raw = "שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה"
            cit: dict[str, Any] = {
                "citation_id": "cit-hole",
                "seg_index": 3,
                "sefaria_ref": "Berakhot 17a:12",
                "canonical_excerpt_he": "צַדִּיקִים יוֹשְׁבִין וְעַטְרוֹתֵיהֶם בְּרָאשֵׁיהֶם וְנֶהֱנִים מִזִּיו הַשְּׁכִינָה",
                "source_anchor": {
                    "char_start": 0,
                    "char_end": raw.index(" בראשיהם"),
                    "exact_text": "שהצדיקים יושבין ועטרותיהם",
                },
                "extra_anchors": [
                    {"char_start": raw.index("ונהנים"), "char_end": len(raw), "exact_text": "ונהנים מזיו השכינה"}
                ],
                "verification": {"status": "verified_exact"},
            }
            doc: dict[str, Any] = {
                "maamar_id": "miketz-5671-01",
                "segments": [{"seg_index": 3, "source_raw": raw}],
                "citations": [cit],
            }
            from smlib.io import open_readonly_or_empty_sqlite

            with open_readonly_or_empty_sqlite(":memory:") as _act_con:
                _act_cur = _act_con.cursor()
                _act_ctx = CitationCorpusContext()
                res = execute_citation_action(
                    doc,
                    cit,
                    flag="TRUNCATED_QUOTE_EDGE",
                    ctx=_act_ctx,
                    sqlite_cur=_act_cur,
                    store=store,
                    journal_path=journal_p,
                    run_id="r1",
                )
                self.assertEqual(res["status"], "applied_span_closure")
                self.assertEqual(cit["source_anchor"]["exact_text"], raw)
                self.assertTrue(rollback_citation_action(journal_p, res["action_id"], doc))
                self.assertEqual(doc["citations"][0]["source_anchor"]["exact_text"], "שהצדיקים יושבין ועטרותיהם")

                # Handler precision auto-degradation -> Tier B when failures exceed threshold
                for idx in range(5):
                    store.record_handler_outcome("span_closure_trim_bridge", accepted=False, source_id=f"m{idx}")
                self.assertTrue(store.should_degrade_handler("span_closure_trim_bridge"))
                res_deg = execute_citation_action(
                    doc,
                    doc["citations"][0],
                    flag="TRUNCATED_QUOTE_EDGE",
                    ctx=_act_ctx,
                    sqlite_cur=_act_cur,
                    store=store,
                )
                self.assertEqual(res_deg["status"], "escalated_tier_b")

            # Blind packet hides flag and current ref
            pkt = build_blind_action_packet(
                doc, doc["citations"][0], [{"sefaria_ref": "Berakhot 17a:12", "canonical_excerpt_he": "..."}], seed=7
            )
            self.assertNotIn("flag", pkt)
            self.assertEqual(len(pkt["candidates"]), 1)

    def test_ingest_user_report_and_8_synthetic_canaries(self) -> None:
        # Fully offline synthetic canary verification mirroring all 8 miketz-5671-01 defect classes
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            raw = (
                'הגוף, וע"כ מביא שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה '
                'וכלשון שאמרו יפה שעה אחת של קורת רוח בעוה"ב, אך יו"ט הוא וירונו מטוב לב '
                'בתי גואי ובתי בראי ועי\' ביע"ד ח"ב דרוש א\' דברי תקה"ז'
            )
            seg = {
                "seg_index": 3,
                "source_raw": raw,
                "source_nikud": raw,
                "rashei_tevos": [
                    {
                        "char_start": raw.index('ביע"ד'),
                        "char_end": raw.index('ביע"ד') + 5,
                        "abbr": 'ביע"ד',
                        "expanded_he": "ביערות דבש",
                    },
                    {
                        "char_start": raw.index('תקה"ז'),
                        "char_end": raw.index('תקה"ז') + 5,
                        "abbr": 'תקה"ז',
                        "expanded_he": "תיקוני הזוהר",
                    },
                ],
                "glosses_he": [
                    {
                        "char_start": raw.index("בתי גואי"),
                        "char_end": raw.index("בתי גואי") + 18,
                        "phrase_he": "בתי גואי ובתי בראי",
                        "gloss_he": "בגמרא בחגיגה",
                    },
                ],
                "editorial": {
                    "sub_segments": [
                        {"sub_index": 1, "raw_start": 0, "raw_end": raw.index(" יפה"), "step_he": "חלק ראשון"},
                        {"sub_index": 2, "raw_start": raw.index("יפה"), "raw_end": len(raw), "step_he": "חלק שני"},
                    ],
                    "punct_edits": [
                        {"raw_pos": 0, "replace_len": 0, "text": "”"},
                        {"raw_pos": 10, "replace_len": 0, "text": "“"},
                        {"raw_pos": raw.index("יפה"), "replace_len": 0, "text": "”"},
                        {"raw_pos": raw.index(", אך") + 4, "replace_len": 0, "text": "“"},
                    ],
                },
            }
            cits = [
                {
                    "citation_id": "cit-ber",
                    "seg_index": 3,
                    "citation_mode": "direct_quote",
                    "sefaria_ref": "Berakhot 17a:12",
                    "canonical_excerpt_he": "צַדִּיקִים יוֹשְׁבִין וְעַטְרוֹתֵיהֶם בְּרָאשֵׁיהֶם וְנֶהֱנִים מִזִּיו הַשְּׁכִינָה",
                    "source_anchor": {
                        "char_start": raw.index("שהצדיקים"),
                        "char_end": raw.index(" בראשיהם"),
                        "exact_text": "שהצדיקים יושבין ועטרותיהם",
                    },
                    "extra_anchors": [
                        {
                            "char_start": raw.index("ונהנים"),
                            "char_end": raw.index(" וכלשון"),
                            "exact_text": "ונהנים מזיו השכינה",
                        }
                    ],
                },
                {
                    "citation_id": "cit-avot",
                    "seg_index": 3,
                    "citation_mode": "direct_quote",
                    "sefaria_ref": "Pirkei Avot 4:17",
                    "canonical_excerpt_he": "יָפָה שָׁעָה אַחַת שֶׁל קוֹרַת רוּחַ בָּעוֹלָם הַבָּא",
                    "source_anchor": {
                        "char_start": raw.index("יפה"),
                        "char_end": raw.index(", אך"),
                        "exact_text": 'יפה שעה אחת של קורת רוח בעוה"ב',
                    },
                },
            ]
            shard_dir = tdir / "maamarim" / "miketz"
            shard_dir.mkdir(parents=True)
            (shard_dir / "miketz-5671-01.json").write_text(
                json.dumps(
                    {"maamar_id": "miketz-5671-01", "segments": [seg], "citations": cits, "self_refs": []},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep_p = tdir / "report.md"
            rep_p.write_text(
                "\n".join(
                    [
                        "1. **[citation]** `miketz-5671-01` · Segment 3.2",
                        '   - Selected text: `דברי תקה"ז`',
                        "2. **[nikud]** `miketz-5671-01` · Segment 3.2",
                        "   - Selected text: `וַיָּרוֹנּוּ מִטּוֹב לֵב`",
                        "3. **[citation]** `miketz-5671-01` · Segment 3",
                        "   - Selected text: `ועי' ביע\"ד ח\"ב דרוש א'`",
                        "4. **[citation]** `miketz-5671-01` · Segment 3.1",
                        "   - Target: `gloss` · id=`s3-g0`",
                        "   - Selected text: `בתי גואי ובתי בראי`",
                        "5. **[punctuation]** `miketz-5671-01` · Segment 3.1",
                        "   - Selected text: `שאמרו\n\n”יפה שעה`",
                        "6. **[punctuation]** `miketz-5671-01` · Segment 3",
                        '   - Selected text: `אַךְ“ יו"ט הוּא`',
                        "7. **[punctuation]** `miketz-5671-01` · Segment 3",
                        "   - Selected text: `בְּתוֹךְ ”הַגּוּף`",
                        "8. **[citation]** `miketz-5671-01` · Segment 3.1",
                        "   - Target: `citation` · id=`cit-ber`",
                        "   - Selected text: `שהצדיקים יושבין ועטרותיהם`",
                        "   - Context: Hole in source span",
                    ]
                ),
                encoding="utf-8",
            )
            can_p = tdir / "canaries.json"
            learn_p = tdir / "learning.json"
            out = iur.ingest_report(rep_p, shards_dir=tdir / "maamarim", learning_path=learn_p, canaries_path=can_p)
            self.assertEqual(out["total_items"], 8)
            self.assertEqual(out["detected_count"], 8)
            can_res = iur.verify_never_forget_canaries(canaries_path=can_p)
            self.assertEqual((can_res["passed"], can_res["total"]), (8, 8))

    def test_ingest_user_report_logs_detector_gap_to_isolated_issues_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shard_dir = tdir / "maamarim" / "miketz"
            shard_dir.mkdir(parents=True)
            (shard_dir / "miketz-5671-01.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "miketz-5671-01",
                        "segments": [{"seg_index": 3, "source_raw": "טקסט ללא סימון כלל", "source_nikud": "טקסט"}],
                        "citations": [],
                        "self_refs": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep_p = tdir / "report_miss.md"
            rep_p.write_text(
                "1. **[citation]** `miketz-5671-01` · Segment 3\n"
                "   - Target: `gloss` · id=`s3-g0`\n"
                "   - Selected text: `בתי גואי ובתי בראי`\n",
                encoding="utf-8",
            )
            issues_p = tdir / "issues.jsonl"
            learn_p = tdir / "learning.json"
            old_env = os.environ.get("SM_ISSUES_LOG_PATH")
            os.environ["SM_ISSUES_LOG_PATH"] = str(issues_p)
            try:
                out = iur.ingest_report(rep_p, shards_dir=tdir / "maamarim", learning_path=learn_p)
            finally:
                if old_env is None:
                    os.environ.pop("SM_ISSUES_LOG_PATH", None)
                else:
                    os.environ["SM_ISSUES_LOG_PATH"] = old_env

            self.assertEqual(out["detected_count"], 0)
            self.assertTrue(issues_p.exists())
            lines = [json.loads(line) for line in issues_p.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["code"], "detector_gap")
            self.assertEqual(lines[0]["stage"], "ingest_user_report")

    def test_citation_actions_tier_r_witness_upgrade_updates_category_display_and_status(self) -> None:
        con = sqlite3.connect(":memory:")
        con.execute(
            "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, category TEXT, word_count INTEGER, he_text TEXT, he_consonants TEXT NOT NULL DEFAULT '', he_ref TEXT)"
        )
        con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT)")
        con.execute(
            "INSERT INTO segments (sefaria_ref, sefaria_url, category, word_count, he_text, he_consonants, he_ref) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "Zohar, Vayeishev 182b:1",
                "https://www.sefaria.org/Zohar.1.182b.1",
                "zohar_kabbalah",
                20,
                "רבי שמעון פתח ואמר אור תורה שבת",
                "רבי שמעון פתח ואמר אור תורה שבת",
                "זוהר וישב קפ״ב ע״ב",
            ),
        )
        con.commit()
        raw = "וכמבואר בזוהר הקדוש פ' וישב רבי שמעון פתח ואמר אור תורה שבת"
        cit: dict[str, Any] = {
            "citation_id": "cit-late",
            "seg_index": 1,
            "category": "chassidus",
            "sefaria_ref": "Degel Machaneh Efraim, Vayeishev 1:1",
            "display_ref_he": "דגל מחנה אפרים וישב",
            "source_anchor": {
                "char_start": raw.index("רבי"),
                "char_end": len(raw),
                "exact_text": "רבי שמעון פתח ואמר אור תורה שבת",
            },
            "verification": {
                "status": "verified_exact",
                "accuracy_scores": {"action_flags": ["EXPLICIT_WORK_MISMATCH"]},
            },
        }
        doc: dict[str, Any] = {
            "maamar_id": "test-01",
            "segments": [{"seg_index": 1, "source_raw": raw}],
            "citations": [cit],
        }
        with tempfile.TemporaryDirectory() as _td:
            _lrn = AdaptiveLearningStore.load(Path(_td) / "lrn.json")
            res = execute_citation_action(
                doc,
                cit,
                flag="EXPLICIT_WORK_MISMATCH",
                ctx=CitationCorpusContext(),
                sqlite_cur=con.cursor(),
                store=_lrn,
                run_id="r_tier_r",
            )
        con.close()
        self.assertEqual(res["status"], "applied_witness_upgrade")
        self.assertEqual(cit["sefaria_ref"], "Zohar, Vayeishev 182b:1")
        self.assertEqual(cit["category"], "zohar_kabbalah")
        self.assertTrue(cit.get("display_ref_he"))
        self.assertEqual(check_status_lattice(cit, {}), [])

    def test_directional_truncated_quote_edge_ignores_later_matching_parent_word(self) -> None:
        raw = 'ואני הראש תבואתה לראש יוסף ע"כ'
        deut_target = "וּמִמֶּגֶד אֶרֶץ וּמְלֹאָהּ וּרְצוֹן שֹׁכְנִי סְנֶה תָּבוֹאתָה לְרֹאשׁ יוֹסֵף וּלְקׇדְקֹד נְזִיר אֶחָיו"
        ver: dict[str, Any] = {"status": "verified_exact", "audit_id": "aud-cit-deut-dir"}
        cit: dict[str, Any] = {
            "citation_id": "cit-deut-dir",
            "seg_index": 3,
            "category": "tanach",
            "citation_mode": "direct_quote",
            "usage_role": "proof_text",
            "sefaria_ref": "Deuteronomy 33:16",
            "canonical_excerpt_he": deut_target,
            "quote_spans": [[45, 70]],
            "source_anchor": {
                "char_start": raw.index("תבואתה"),
                "char_end": raw.index(' ע"כ'),
                "exact_text": "תבואתה לראש יוסף",
            },
            "verification": ver,
        }
        ctx = CitationCorpusContext(
            segments_by_ref={
                "Deuteronomy 33:16": {
                    "sefaria_ref": "Deuteronomy 33:16",
                    "category": "tanach",
                    "he_text": deut_target,
                    "he_consonants": "וממגד ארץ ומלאה ורצון שכני סנה תבואתה לראש יוסף ולקדקד נזיר אחיו",
                    "he_ref": "דברים ל״ג:ט״ז",
                }
            }
        )
        doc: dict[str, Any] = {
            "maamar_id": "miketz-5671-01",
            "segments": [{"seg_index": 3, "source_raw": raw}],
            "citations": [cit],
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _sc_con:
            sc = score_citation(cit, raw, doc, ctx, sqlite_conn=_sc_con)
        ver["accuracy_scores"] = sc
        self.assertNotIn("TRUNCATED_QUOTE_EDGE", sc["action_flags"])
        self.assertEqual(check_status_lattice(cit, {}), [])

    def test_berakhot_sheha_proclitic_opening_has_no_false_truncated_edge(self) -> None:
        raw = 'ומעין עוה"ב שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה, וממה שאמרו'
        berakhot_txt = (
            "מרגלא בפומיה דרב לא כעולם הזה העולם הבא העולם הבא אין בו לא אכילה ולא שתיה "
            "אלא צדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה"
        )
        ver: dict[str, Any] = {"status": "verified_exact", "audit_id": "aud-cit-ber-dir"}
        cit: dict[str, Any] = {
            "citation_id": "cit-ber-dir",
            "seg_index": 3,
            "category": "bavli",
            "citation_mode": "direct_quote",
            "usage_role": "supporting_illustration",
            "sefaria_ref": "Berakhot 17a:12",
            "canonical_excerpt_he": berakhot_txt,
            "quote_spans": [[60, 120]],
            "source_anchor": {
                "char_start": raw.index("שהצדיקים"),
                "char_end": raw.index(", וממה"),
                "exact_text": "שהצדיקים יושבין ועטרותיהם בראשיהם ונהנים מזיו השכינה",
            },
            "verification": ver,
        }
        ctx = CitationCorpusContext(
            segments_by_ref={
                "Berakhot 17a:12": {
                    "sefaria_ref": "Berakhot 17a:12",
                    "category": "bavli",
                    "he_text": berakhot_txt,
                    "he_consonants": berakhot_txt,
                    "he_ref": "ברכות י״ז ע״א",
                }
            }
        )
        doc: dict[str, Any] = {
            "maamar_id": "miketz-5671-01",
            "segments": [{"seg_index": 3, "source_raw": raw}],
            "citations": [cit],
        }
        from smlib.io import open_readonly_or_empty_sqlite

        with open_readonly_or_empty_sqlite(":memory:") as _sc_con:
            sc = score_citation(cit, raw, doc, ctx, sqlite_conn=_sc_con)
        ver["accuracy_scores"] = sc
        self.assertNotIn("TRUNCATED_QUOTE_EDGE", sc["action_flags"])
        self.assertEqual(check_status_lattice(cit, {}), [])


if __name__ == "__main__":
    unittest.main()
