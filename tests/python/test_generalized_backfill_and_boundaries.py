#!/usr/bin/env python3
"""Offline unit tests for Commit 3 generalizations:
- Symmetric rightward maqaf/bigram extension & stopword exclusions
- Rabbinic geresh-contraction stem equivalence & short-stem guard
- Cross-corpus anaphoric context stitching (Zohar, Bavli, Rashi [ד"ה ...])
- Primary-witness canonicalization in corpus_quote_memory & tie preservation
- Unified idempotent finalize_shard(), witness canonicalization + GateError >2% drop guard
- Automatic cross-shard backfill inside assemble_and_merge
- Blocking production missing_dicta_cache & Dicta POS audit enrichment
"""

from __future__ import annotations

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

import assemble_and_merge as aam
import audit_corpus_health as ach
import backfill_discovered_citations as bdc
import citation_chain_builder as ccb
import shard_finalizer as sf
import source_license_resolver as slr
import verify_stage_outputs as vso
from smlib import citation_graph as cg
from smlib.blind import GateError
from smlib.chronology import TIER_EARLY_ACHARONIM, TIER_RISHONIM, classify_witness_chronology
from smlib.citation_scorer import CitationCorpusContext
from smlib.corpus_quote_memory import _tokenize_with_spans, build_corpus_quote_memory
from smlib.io import _EMPTY_SQLITE_DDL, atomic_write_json, bump_sqlite_corpus_epoch, open_sqlite


def _seed_db(db_path: Path, seg_rows: list[tuple[str, str, str, str, str]]) -> None:
    """Create isolated SQLite DB seeded with `(sefaria_ref, book_he, category, he_text, he_ref)`."""
    with open_sqlite(db_path) as conn:
        conn.executescript(_EMPTY_SQLITE_DDL)
        bump_sqlite_corpus_epoch(conn)
        for sref, bhe, cat, he_txt, href in seg_rows:
            conn.execute(
                "INSERT INTO segments (sefaria_ref, sefaria_url, book_he, author_he, category, "
                "intellectual_stream, stream_label_he, he_text, he_consonants, word_count, he_ref) "
                "VALUES (?, ?, ?, '', ?, '', '', ?, ?, ?, ?)",
                (
                    sref,
                    f"https://www.sefaria.org/{sref.replace(' ', '_')}",
                    bhe,
                    cat,
                    he_txt,
                    he_txt,
                    len(he_txt.split()),
                    href,
                ),
            )
        conn.commit()


def _minimal_shard(mid: str, raw: str, cits: list[dict[str, Any]], *, yr: int = 5675) -> dict[str, Any]:
    return {
        "schema_version": "2.0.0",
        "maamar_id": mid,
        "section_id": "vayigash",
        "volume_id": "bereshit",
        "sequence_in_year": 1,
        "year": {"numeric": yr, "hebrew": 'תרע"ה', "historical_era": "pre_wwi", "era_label_he": "תקופה"},
        "occasion": {"tags": ["parsha"], "label_he": "פרשה"},
        "title": {"header_he": "כותרת", "dibur_hamatchil_he": "ויגש אליו"},
        "provenance": {"sefaria_ref": "Shem MiShmuel, Vayigash 1", "source_chapter_ref": "Shem MiShmuel, Vayigash 1"},
        "mavo": {
            "opening_anchor": {"sefaria_ref": "Genesis 44:18", "display_ref_he": 'בראשית מ"ד:י"ח'},
            "kushyos": [],
            "summary_he": "תקציר קצר של המאמר לבדיקה.",
        },
        "segments": [
            {
                "seg_index": 1,
                "source_raw": raw,
                "source_nikud": raw,
                "step_he": "סיכום צד",
                "glosses_he": [],
                "rashei_tevos": [],
                "editorial": {"punct_edits": [], "sub_segments": []},
            }
        ],
        "citations": cits,
        "self_refs": [],
        "parallels": [],
        "topics": [],
    }


class TestGeneralizedBackfillAndBoundaries(unittest.TestCase):
    """Verify Commit 3 generalizations end-to-end offline."""

    def test_rightward_maqaf_bigram_extension_and_stopword_exclusion(self) -> None:
        raw_pass = "כתיב זרע ברך ה' ויאמר לו שלום"
        cs = raw_pass.index("זרע ברך")
        ce = cs + len("זרע ברך")
        cit_stop = {
            "citation_id": "c1",
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": cs, "char_end": ce, "exact_text": raw_pass[cs:ce]},
        }
        full_src = "כׇּל־רֹֽאֵיהֶם֙ יַכִּיר֔וּם זֶ֖רַע בֵּרַ֥ךְ־ה' וַיֹּאמֶר לוֹ"
        changed = ccb._extend_trailing_matched_word(cit_stop, raw_pass, full_src)
        self.assertTrue(changed)
        self.assertEqual(cit_stop["source_anchor"]["exact_text"], "זרע ברך ה' ויאמר")

        # Clause-break stopwords like `כי` and `ולא` must never be swallowed rightward
        raw_blk = "כי נבהלו מפניו, ולא נאמר"
        cs_b = raw_blk.index("נבהלו מפניו")
        ce_b = cs_b + len("נבהלו מפניו")
        cit_blk = {
            "citation_id": "c2",
            "citation_mode": "direct_quote",
            "source_anchor": {"char_start": cs_b, "char_end": ce_b, "exact_text": raw_blk[cs_b:ce_b]},
        }
        src_blk = "כִּ֥י נִבְהֲל֖וּ מִפָּנָֽיו וְלֹא יָכְלוּ"
        self.assertFalse(ccb._extend_trailing_matched_word(cit_blk, raw_blk, src_blk))

    def test_geresh_contraction_stems_and_non_contraction_guard(self) -> None:
        stems = ccb._stem_set_for_text("שיהיה ראיה לו ביה עליה מדאורייתא שהיה")
        for tok in ("הי'", "יהי'", "ראי'", "בי'", "עלי'", "דאוריית'", "יהי", "ראי", "דאוריית"):
            self.assertTrue(ccb._word_matches_stems(tok, stems), msg=f"Expected match for {tok!r}")

        # Short uncontracted stems without geresh/trailing yod must not over-expand (`רב` != `רבה`)
        stems_rab = ccb._stem_set_for_text("רבה בר בר חנה")
        self.assertFalse(ccb._word_matches_stems("רב", stems_rab))

    def test_cross_corpus_anaphoric_context_stitching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.sqlite"
            _seed_db(
                db_path,
                [
                    ("Zohar, Tetzaveh 15:1", "זוהר", "zohar", "וּמַאן אִיהוּ דַּרְגָּא טְמִירָא שֶׁל מֶלֶךְ.", "זוהר תצוה טו:א"),
                    ("Zohar, Tetzaveh 15:2", "זוהר", "zohar", "בֵּיהּ כָּל הִדּוּרָא דְּגוּפָא בֵּיהּ.", "זוהר תצוה טו:ב"),
                    (
                        "Rashi on Genesis 1:1:1",
                        'רש"י',
                        "rishonim",
                        "<b>בראשית ברא.</b> אמר רבי יצחק מידת הדין.",
                        'רש"י בראשית א:א:א',
                    ),
                    (
                        "Rashi on Genesis 1:1:2",
                        'רש"י',
                        "rishonim",
                        "דבר אחר בראשית שברא בשביל ישראל.",
                        'רש"י בראשית א:א:ב',
                    ),
                    (
                        "Ketubot 111a:1",
                        "כתובות",
                        "bavli",
                        "תָּנוּ רַבָּנַן שָׁלֹשׁ שְׁבוּעוֹת הִשְׁבִּיעַ הַקָּדוֹשׁ בָּרוּךְ הוּא.",
                        'כתובות קי"א ע"א',
                    ),
                    ("Ketubot 111a:2", "כתובות", "bavli", "בֵּיהּ שֶׁלֹּא יְגַלּוּ אֶת הַקֵּץ.", 'כתובות קי"א ע"א'),
                ],
            )
            doc = _minimal_shard(
                "vayigash-5675-02",
                "דרגא טמירא הדורא דגופא ביה ומידת הדין בראשית שלש שבועות שלא יגלו הקץ.",
                [
                    {
                        "citation_id": "cz",
                        "seg_index": 1,
                        "sefaria_ref": "Zohar, Tetzaveh 15:2",
                        "category": "zohar",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "canonical_excerpt_he": "בֵּיהּ כָּל הִדּוּרָא דְּגוּפָא בֵּיהּ.",
                        "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": "הדורא דגופא ביה"},
                    },
                    {
                        "citation_id": "cr",
                        "seg_index": 1,
                        "sefaria_ref": "Rashi on Genesis 1:1:2",
                        "category": "rishonim",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "canonical_excerpt_he": "דבר אחר בראשית שברא בשביל ישראל.",
                        "source_anchor": {"char_start": 20, "char_end": 35, "exact_text": "בראשית שברא"},
                    },
                    {
                        "citation_id": "cb",
                        "seg_index": 1,
                        "sefaria_ref": "Ketubot 111a:2",
                        "category": "bavli",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "canonical_excerpt_he": "בֵּיהּ שֶׁלֹּא יְגַלּוּ אֶת הַקֵּץ.",
                        "source_anchor": {"char_start": 40, "char_end": 55, "exact_text": "שלא יגלו הקץ"},
                    },
                ],
            )
            with open_sqlite(db_path, readonly=True) as conn:
                changed = ccb._stitch_anaphoric_context(doc, conn.cursor())
                self.assertTrue(changed)
                changed_again = ccb._stitch_anaphoric_context(doc, conn.cursor())
                self.assertFalse(changed_again)
                # Explicit Rashi snippet with BOTH <b> DH and tail clause must remain idempotent
                rashi_both = _minimal_shard(
                    "r-both",
                    "בראשית ברא מידת הדין.",
                    [
                        {
                            "citation_id": "cr2",
                            "seg_index": 1,
                            "sefaria_ref": "Rashi on Genesis 1:1:2",
                            "category": "rishonim",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                            "canonical_excerpt_he": "דבר אחר בראשית שברא בשביל ישראל.",
                            "source_anchor": {"char_start": 0, "char_end": 11, "exact_text": "בראשית ברא"},
                        }
                    ],
                )
                with open_sqlite(db_path) as cw:
                    bump_sqlite_corpus_epoch(cw)
                    cw.execute(
                        "UPDATE segments SET he_text=? WHERE sefaria_ref=?",
                        ("<b>בראשית ברא.</b> תנו רבנן שלוש מידות בדין.", "Rashi on Genesis 1:1:1"),
                    )
                    cw.commit()
                self.assertTrue(ccb._stitch_anaphoric_context(rashi_both, conn.cursor()))
                snap_ex = rashi_both["citations"][0]["canonical_excerpt_he"]
                self.assertIn('ד"ה בראשית ברא', snap_ex)
                self.assertFalse(ccb._stitch_anaphoric_context(rashi_both, conn.cursor()))
                self.assertEqual(rashi_both["citations"][0]["canonical_excerpt_he"], snap_ex)
            cits = {c["citation_id"]: c["canonical_excerpt_he"] for c in doc["citations"]}
            self.assertTrue(cits["cz"].startswith("["))
            self.assertIn('ד"ה בראשית ברא', cits["cr"])
            self.assertIn("תָּנוּ רַבָּנַן", cits["cb"])

    def test_memory_primary_witness_canonicalization_and_tie_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_path = tdir / "test.sqlite"
            _seed_db(
                db_path,
                [
                    ("Isaiah 61:9", "ישעיהו", "tanach", "כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ ה'", "ישעיהו ס\"א:ט'"),
                    ("Genesis 1:1", "בראשית", "tanach", "בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם", "בראשית א':א'"),
                    ("Psalms 33:6", "תהילים", "tanach", "בִּדְבַר ה' שָׁמַיִם נַעֲשׂוּ", "תהילים ל\"ג:ו'"),
                    (
                        "Avot D'Rabbi Natan 1:1",
                        "אבות דרבי נתן",
                        "midrash",
                        "כָּל רוֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ ה'",
                        'אדר"נ א:א',
                    ),
                ],
            )
            # Dominant pair: Tanach (tier 1) vs Midrash (tier 2) for exact phrase "זרע ברך אלקים" / "רואיהם יכירום"
            shard_a = _minimal_shard(
                "m-a",
                "כל רואיהם יכירום כי הם זרע",
                [
                    {
                        "citation_id": "ca1",
                        "seg_index": 1,
                        "sefaria_ref": "Isaiah 61:9",
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 26, "exact_text": "כל רואיהם יכירום כי הם זרע"},
                        "verification": {"status": "verified_exact"},
                    }
                ],
            )
            shard_b = _minimal_shard(
                "m-b",
                "כל רואיהם יכירום כי הם זרע וגם טובה גדולה משותפת",
                [
                    {
                        "citation_id": "cb1",
                        "seg_index": 1,
                        "sefaria_ref": "Avot D'Rabbi Natan 1:1",
                        "category": "midrash",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 26, "exact_text": "כל רואיהם יכירום כי הם זרע"},
                        "verification": {"status": "verified_exact"},
                    },
                    {
                        "citation_id": "cb2",
                        "seg_index": 1,
                        "sefaria_ref": "Genesis 1:1",
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 30, "char_end": 47, "exact_text": "טובה גדולה משותפת"},
                        "verification": {"status": "verified_exact"},
                    },
                ],
            )
            shard_c = _minimal_shard(
                "m-c",
                "טובה גדולה משותפת היא בעולם",
                [
                    {
                        "citation_id": "cc1",
                        "seg_index": 1,
                        "sefaria_ref": "Psalms 33:6",
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": 17, "exact_text": "טובה גדולה משותפת"},
                        "verification": {"status": "verified_exact"},
                    }
                ],
            )
            with open_sqlite(db_path, readonly=True) as conn:
                mem = build_corpus_quote_memory(
                    sqlite_cur=conn.cursor(),
                    shard_docs={"m-a": shard_a, "m-b": shard_b, "m-c": shard_c},
                    learning_path=tdir / "missing_learn.json",
                    out_path=tdir / "mem.json",
                    write=True,
                )
            refs_found = {e["sefaria_ref"] for e in mem["entries"]}
            self.assertIn("Isaiah 61:9", refs_found)
            # Same-tier / same-category tie (`Genesis 1:1` vs `Psalms 33:6`) must NOT collapse
            self.assertNotIn("Genesis 1:1", refs_found)
            self.assertNotIn("Psalms 33:6", refs_found)
            isa_entries = [e for e in mem["entries"] if e["sefaria_ref"] == "Isaiah 61:9"]
            self.assertTrue(any("Avot D'Rabbi Natan 1:1" in (e.get("canonical_over_refs") or []) for e in isa_entries))
            self.assertEqual(mem["witness_canonical_map"].get("Avot D'Rabbi Natan 1:1"), "Isaiah 61:9")

    def test_shard_finalizer_idempotency_explicit_skip_archiving_and_drop_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_path = tdir / "test.sqlite"
            graph_path = tdir / "citation_graph.sqlite"
            _seed_db(
                db_path,
                [
                    ("Isaiah 61:9", "ישעיהו", "tanach", "כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ ה'", "ישעיהו ס\"א:ט'"),
                    ("Pele Yoetz, Ahavah 1:1", "פלא יועץ", "acharonim", "כׇּל רֹאֵיהֶם יַכִּירוּם", "פלא יועץ, אהבה"),
                    ("Bereishit Rabbah 1:1", "בראשית רבה", "midrash", "בְּרֵאשִׁית בָּרָא אֱלֹהִים", 'ב"ר א:א'),
                ],
            )
            raw = "כתיב כל רואיהם יכירום כי הם זרע וגם במדרש כתיב כל רואיהם יכירום ובמדרש רבה בראשית ברא"
            doc = _minimal_shard(
                "m-fin",
                raw,
                [
                    {
                        "citation_id": "cf1",
                        "seg_index": 1,
                        "sefaria_ref": "Pele Yoetz, Ahavah 1:1",
                        "display_ref_he": "פלא יועץ, אהבה",
                        "category": "acharonim",
                        "citation_mode": "paraphrase",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 5, "char_end": 31, "exact_text": "כל רואיהם יכירום כי הם זרע"},
                        "verification": {"status": "verified_exact", "audit_id": "aud-1"},
                    },
                    {
                        "citation_id": "cf2",
                        "seg_index": 1,
                        "sefaria_ref": "Bereishit Rabbah 1:1",
                        "display_ref_he": "מדרש רבה, בראשית א:א",
                        "category": "midrash",
                        "citation_mode": "explicit_locus",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {
                            "char_start": raw.index("בראשית ברא"),
                            "char_end": len(raw),
                            "exact_text": "בראשית ברא",
                        },
                        "verification": {"status": "verified_exact"},
                    },
                ],
            )
            audits_by_id = {
                "aud-1": {
                    "audit_id": "aud-1",
                    "blind_inputs": {"candidate_sefaria_ref": "Pele Yoetz, Ahavah 1:1"},
                    "verdict": "accepted",
                }
            }
            mem_stems = [st for _, _, _, st in _tokenize_with_spans("כל רואיהם יכירום כי הם זרע") if st]
            mem_doc = {
                "entries": [
                    {
                        "stems": mem_stems[:3],
                        "sefaria_ref": "Isaiah 61:9",
                        "canonical_over_refs": ["Pele Yoetz, Ahavah 1:1"],
                    }
                ],
                "witness_canonical_map": {"Pele Yoetz, Ahavah 1:1": "Isaiah 61:9"},
            }
            lic = slr.SourceLicenseResolver()
            ctx = CitationCorpusContext.from_sqlite(db_path)
            with open_sqlite(db_path, readonly=True) as sconn, cg.open_citation_graph(graph_path) as gconn:
                self.assertEqual(classify_witness_chronology("Isaiah 61:9", "tanach")[0], 1)
                self.assertGreaterEqual(TIER_RISHONIM, 3)
                self.assertGreaterEqual(TIER_EARLY_ACHARONIM, 4)
                res_can = bdc.canonicalize_shard_witnesses_from_memory(
                    doc,
                    memory_doc=mem_doc,
                    sqlite_cur=sconn.cursor(),
                    graph_conn=gconn,
                    lic_resolver=lic,
                    audits_by_id=audits_by_id,
                )
                self.assertEqual(res_can["canonicalized"], 1)
                self.assertEqual(res_can["archived"], 1)
                self.assertEqual(doc["citations"][0]["sefaria_ref"], "Isaiah 61:9")
                self.assertEqual(doc["citations"][1]["sefaria_ref"], "Bereishit Rabbah 1:1")
                self.assertEqual(audits_by_id["aud-1"]["blind_inputs"]["candidate_sefaria_ref"], "Isaiah 61:9")
                edges = gconn.execute("SELECT base_ref, related_ref, edge_kind FROM citation_graph_edges").fetchall()
                self.assertIn(("Isaiah 61:9", "Pele Yoetz, Ahavah 1:1", "expounds_primary"), edges)

                r1 = sf.finalize_shard(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic,
                    ctx=ctx,
                    close_spans=True,
                    create_editorial_if_missing=False,
                    re_score=False,
                )
                r2 = sf.finalize_shard(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic,
                    ctx=ctx,
                    close_spans=True,
                    create_editorial_if_missing=False,
                    re_score=False,
                )
                self.assertTrue(r1["changed"])
                self.assertFalse(r2["changed"])

                doc["segments"][0]["editorial"] = {
                    "punct_edits": [
                        {"raw_pos": 0, "replace_len": 0, "text": "”"},
                        {"raw_pos": 5, "replace_len": 0, "text": "“"},
                    ]
                }
                r3 = sf.finalize_shard(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic,
                    ctx=ctx,
                    close_spans=True,
                    create_editorial_if_missing=False,
                    re_score=False,
                )
                self.assertFalse(r3["chains_changed"])
                self.assertTrue(r3["editorial_changed"])
                self.assertTrue(r3["changed"])
                r4 = sf.finalize_shard(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic,
                    ctx=ctx,
                    close_spans=True,
                    create_editorial_if_missing=False,
                    re_score=False,
                )
                self.assertFalse(r4["changed"])

                res_bf1 = bdc.backfill_shard_citations(
                    doc,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    graph_conn=gconn,
                    audits_by_id=audits_by_id,
                    lic_resolver=lic,
                    ctx=ctx,
                    memory_doc=mem_doc,
                )
                self.assertFalse(res_bf1["changed"])
                # Reset a fresh shard and verify end-to-end single-counting via backfill_shard_citations()
                doc_e2e = _minimal_shard(
                    "m-fin-e2e",
                    raw,
                    [
                        {
                            "citation_id": "cf_e2e",
                            "seg_index": 1,
                            "sefaria_ref": "Pele Yoetz, Ahavah 1:1",
                            "display_ref_he": "פלא יועץ, אהבה",
                            "category": "acharonim",
                            "citation_mode": "paraphrase",
                            "usage_role": "proof_text",
                            "source_provider": "sefaria",
                            "source_text_available": True,
                            "source_anchor": {
                                "char_start": 5,
                                "char_end": 31,
                                "exact_text": "כל רואיהם יכירום כי הם זרע",
                            },
                            "verification": {"status": "verified_exact", "audit_id": "aud-e2e"},
                        }
                    ],
                )
                audits_e2e = {"aud-e2e": {"audit_id": "aud-e2e", "blind_inputs": {}}}
                res_e2e_1 = bdc.backfill_shard_citations(
                    doc_e2e,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    graph_conn=gconn,
                    audits_by_id=audits_e2e,
                    lic_resolver=lic,
                    ctx=ctx,
                    memory_doc=mem_doc,
                )
                self.assertEqual(res_e2e_1["upgraded"], 1)
                self.assertEqual(res_e2e_1["archived_expounders"], 1)
                res_e2e_2 = bdc.backfill_shard_citations(
                    doc_e2e,
                    sqlite_cur=sconn.cursor(),
                    sqlite_conn=sconn,
                    graph_conn=gconn,
                    audits_by_id=audits_e2e,
                    lic_resolver=lic,
                    ctx=ctx,
                    memory_doc=mem_doc,
                )
                self.assertFalse(res_e2e_2["changed"])

                # Circuit-breaker raises GateError if >2% and >=2 unexplained citations drop on normal shards (>=8 citations)
                doc_drop = _minimal_shard(
                    "m-drop",
                    " ".join(["בדיקה"] * 10),
                    [
                        {
                            "citation_id": f"d{i}",
                            "seg_index": 1,
                            "sefaria_ref": "Genesis 1:1",
                            "source_anchor": {"char_start": i * 6, "char_end": i * 6 + 5, "exact_text": "בדיקה"},
                            "verification": {"status": "verified_exact"},
                        }
                        for i in range(10)
                    ],
                )
                with mock.patch.object(
                    sf,
                    "finalize_shard",
                    side_effect=lambda d, **_kw: d.__setitem__("citations", d["citations"][:8]) or {"changed": True},
                ):
                    with self.assertRaises(GateError):
                        bdc.backfill_shard_citations(
                            doc_drop,
                            sqlite_cur=sconn.cursor(),
                            sqlite_conn=sconn,
                            graph_conn=gconn,
                            audits_by_id={},
                            lic_resolver=lic,
                            ctx=ctx,
                            memory_doc=None,
                        )

                # Explained same-ref deduplication and overlapping <= TIER_RISHONIM primary subsumption do NOT trip the breaker
                doc_subsumed = _minimal_shard(
                    "m-subsumed",
                    " ".join(["בדיקה"] * 10),
                    [
                        {
                            "citation_id": "sub-dup",
                            "seg_index": 1,
                            "sefaria_ref": "Isaiah 61:9",
                            "category": "tanach",
                            "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "בדיקה"},
                            "verification": {"status": "verified_exact"},
                        },
                        {
                            "citation_id": "sub-ach",
                            "seg_index": 1,
                            "sefaria_ref": "Pele Yoetz, Ahavah 1:1",
                            "category": "acharonim",
                            "source_anchor": {"char_start": 6, "char_end": 11, "exact_text": "בדיקה"},
                            "verification": {"status": "verified_exact"},
                        },
                        *[
                            {
                                "citation_id": f"keep-{i}",
                                "seg_index": 1,
                                "sefaria_ref": "Isaiah 61:9",
                                "category": "tanach",
                                "source_anchor": {"char_start": i * 6, "char_end": i * 6 + 5, "exact_text": "בדיקה"},
                                "verification": {"status": "verified_exact"},
                            }
                            for i in range(8)
                        ],
                    ],
                )
                with mock.patch.object(
                    sf,
                    "finalize_shard",
                    side_effect=lambda d, **_kw: d.__setitem__("citations", d["citations"][2:]) or {"changed": True},
                ):
                    res_sub = bdc.backfill_shard_citations(
                        doc_subsumed,
                        sqlite_cur=sconn.cursor(),
                        sqlite_conn=sconn,
                        graph_conn=gconn,
                        audits_by_id={},
                        lic_resolver=lic,
                        ctx=ctx,
                        memory_doc=None,
                    )
                    self.assertTrue(res_sub["changed"])

    def test_assemble_and_merge_auto_backfills_existing_shards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            fake_data = tdir / "data"
            fake_maamarim = fake_data / "maamarim" / "vayigash"
            fake_maamarim.mkdir(parents=True, exist_ok=True)
            (fake_data / "audits").mkdir(parents=True, exist_ok=True)
            (fake_data / "indexes").mkdir(parents=True, exist_ok=True)
            db_path = tdir / "local_db" / "sefaria.sqlite"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            _seed_db(
                db_path,
                [
                    ("Isaiah 61:9", "ישעיהו", "tanach", "כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ ה'", "ישעיהו ס\"א:ט'"),
                    ("Pele Yoetz, Ahavah 1:1", "פלא יועץ", "acharonim", "כׇּל רֹאֵיהֶם יַכִּירוּם", "פלא יועץ, אהבה"),
                    ("Genesis 44:18", "בראשית", "tanach", "וַיִּגַּשׁ אֵלָיו יְהוּדָה", 'בראשית מ"ד:י"ח'),
                ],
            )
            # Run shard teaches Isaiah 61:9 for "כל רואיהם יכירום כי הם זרע"
            new_shard = _minimal_shard(
                "new-run-01",
                "כל רואיהם יכירום כי הם זרע",
                [
                    {
                        "citation_id": "cn1",
                        "seg_index": 1,
                        "sefaria_ref": "Isaiah 61:9",
                        "display_ref_he": "ישעיהו ס\"א:ט'",
                        "category": "tanach",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "canonical_excerpt_he": "כׇּל־רֹאֵיהֶם יַכִּירוּם כִּי הֵם זֶרַע בֵּרַךְ ה'",
                        "source_anchor": {"char_start": 0, "char_end": 26, "exact_text": "כל רואיהם יכירום כי הם זרע"},
                        "verification": {"status": "verified_exact"},
                    }
                ],
            )
            old_shard = _minimal_shard(
                "old-shard-01",
                "כל רואיהם יכירום כי הם זרע",
                [
                    {
                        "citation_id": "co1",
                        "seg_index": 1,
                        "sefaria_ref": "Pele Yoetz, Ahavah 1:1",
                        "display_ref_he": "פלא יועץ, אהבה",
                        "category": "acharonim",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "canonical_excerpt_he": "כׇּל רֹאֵיהֶם יַכִּירוּם",
                        "source_anchor": {"char_start": 0, "char_end": 26, "exact_text": "כל רואיהם יכירום כי הם זרע"},
                        "verification": {"status": "verified_exact"},
                    }
                ],
            )
            atomic_write_json(fake_maamarim / "new-run-01.json", new_shard)
            atomic_write_json(fake_maamarim / "old-shard-01.json", old_shard)
            atomic_write_json(fake_data / "themes.json", {"schema_version": "1.0.0", "themes": []})

            seen_writes: list[str] = []

            def _fake_commit(**kwargs: Any) -> dict[str, Any]:
                for sp, doc_w in kwargs.get("changed_shard_writes") or []:
                    seen_writes.append(str(sp))
                    atomic_write_json(sp, doc_w)
                return {"graph_doc": {"stats": {}}}

            with (
                mock.patch.object(aam, "DATA_DIR", fake_data),
                mock.patch.object(aam, "DB_PATH", db_path),
                mock.patch.object(aam, "ROOT", tdir),
                mock.patch.object(aam, "rebuild_and_commit_corpus_indexes", side_effect=_fake_commit),
                mock.patch.object(aam.rnh, "apply_post_merge_overlay_to_doc", return_value=False),
                mock.patch.object(aam.dt, "apply_persisted_nikud_overrides_to_shard", return_value=0),
                mock.patch.object(aam.dt, "apply_persisted_typo_overrides_to_shard", return_value=0),
            ):
                aam.upgrade_and_rebuild_global_indexes([], [], run_mids={"new-run-01"})

            self.assertTrue(any("old-shard-01.json" in sw for sw in seen_writes))
            updated_old = aam.fast_loads((fake_maamarim / "old-shard-01.json").read_bytes())
            self.assertEqual(updated_old["citations"][0]["sefaria_ref"], "Isaiah 61:9")

    def test_blocking_production_missing_dicta_cache_and_pos_enrichment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # 1. Production DATA_DIR == ROOT / "data" blocks when missing_dicta_cache is non-empty
            fake_root = tdir / "repo"
            fake_data = fake_root / "data"
            fake_mdir = fake_data / "maamarim" / "vayigash"
            fake_mdir.mkdir(parents=True, exist_ok=True)
            (fake_data / "audits").mkdir(parents=True, exist_ok=True)
            shard = _minimal_shard("vayigash-5675-99", "מילים של בדיקה תמימות להפליא כאן", [])
            atomic_write_json(fake_mdir / "vayigash-5675-99.json", shard)
            run_dir = tdir / "run_dicta"
            run_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(run_dir / "deterministic_packets.json", [{"maamar_id": "vayigash-5675-99"}])
            atomic_write_json(
                run_dir / "typo_candidates.json",
                {"scoped_maamar_ids": ["vayigash-5675-99"], "total_candidates": 0, "candidates": []},
            )
            atomic_write_json(
                run_dir / "typo_apply_summary.json",
                {"scoped_maamar_ids": ["vayigash-5675-99"], "canary_false_accept_rate": 0.0},
            )
            atomic_write_json(run_dir / "selfref_candidates.json", {"items": []})
            atomic_write_json(run_dir / "unresolved_self_refs.json", {"items": []})
            with (
                mock.patch.dict(os.environ, {"SM_ISSUES_LOG_PATH": str(run_dir / "issues.jsonl")}),
                mock.patch.object(vso, "ROOT", fake_root),
                mock.patch.object(vso, "DATA_DIR", fake_data),
                mock.patch.object(vso, "NAKDAN_DIR", tdir / "no_nakdan"),
                mock.patch.object(vso, "ISSUES_JSONL", run_dir / "issues.jsonl"),
                mock.patch.object(vso, "SUMMARY_MD", run_dir / "INVESTIGATION_SUMMARY.md"),
                mock.patch.object(
                    vso,
                    "verify_obligations_discharged",
                    return_value={"tier1_undischarged_count": 0, "tier1_undischarged": []},
                ),
            ):
                rc_block = vso.scan_post_merge(run_dir)
            self.assertEqual(rc_block, 2)

            # 2. Dicta POS enrichment on audit_global_nikud_consistency() (10/11 >= 90%)
            docs: dict[str, dict[str, Any]] = {}
            for i in range(10):
                mid = f"dom-{i}"
                docs[mid] = {
                    "maamar_id": mid,
                    "segments": [
                        {
                            "seg_index": 1,
                            "source_raw": "עם הארץ ועמו",
                            "source_nikud": "עַם הָאָרֶץ וְעַמּוֹ",
                        }
                    ],
                }
            docs["min-1"] = {
                "maamar_id": "min-1",
                "segments": [
                    {
                        "seg_index": 1,
                        "source_raw": "עם הארץ ועמו",
                        "source_nikud": "עִם הָאָרֶץ וְעַמּוֹ",
                    }
                ],
            }
            cache_dir = tdir / "nakdan_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                cache_dir / "min-1.json",
                {
                    "maamar_id": "min-1",
                    "segments": {
                        "1": {
                            "raw_toks": ["עם", "הארץ", "ועמו"],
                            "opts": [["עִם", "עַם"], ["הָאָרֶץ"], ["וְעַמּוֹ"]],
                            "morph": [[{"pos": "PREP"}, {"pos": "NOUN"}], [{"pos": "NOUN"}], [{"pos": "NOUN"}]],
                        }
                    },
                },
            )
            outliers = ach.audit_global_nikud_consistency(docs, nakdan_cache_dir=cache_dir)
            self.assertEqual(len(outliers), 1)
            m_opts = outliers[0]["dicta_morph_options"]
            self.assertEqual(len(m_opts), 2)
            self.assertEqual(m_opts[0]["pointed"], "עִם")
            self.assertEqual(m_opts[0]["morph"]["pos"], "PREP")

    def test_paraphrase_bridge_stem_floor_pruning_and_unconfirmed_external_subsumption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_path = tdir / "test.sqlite"
            graph_path = tdir / "citation_graph.sqlite"
            _seed_db(
                db_path,
                [
                    ("Job 38:28", "איוב", "tanach", "הֲיֵשׁ לַמָּטָר אָב אוֹ מִי הוֹלִיד אֶגְלֵי טָל", 'איוב ל"ח:כ"ח'),
                    ("Zohar, Miketz 11:19", "זוהר הקדוש", "zohar_kabbalah", "וְכַד סְלִיק עֲמּוּדָא דְּשַׁחְרָא", "זוהר מקץ"),
                    (
                        "Ramban on Leviticus 23:2:1",
                        'רמב"ן על התורה',
                        "rishonim",
                        "וְזֶהוּ מִדְרַשׁ חֲכָמִים שֶׁאָמְרוּ מָה עִנְיַן שַׁבָּת אֵצֶל מוֹעֲדוֹת",
                        'רמב"ן ויקרא כ"ג:ב\'',
                    ),
                ],
            )
            with cg.open_citation_graph(graph_path) as gconn:
                # 1. Weak < 3 content-stem phrases are rejected by upsert_paraphrase_bridge
                self.assertEqual(
                    cg.upsert_paraphrase_bridge(gconn, phrase_text='כבזוה"ק', canonical_ref="Zohar, Miketz 11:19"), ""
                )
                self.assertEqual(
                    cg.upsert_paraphrase_bridge(gconn, phrase_text="אגלי טל", canonical_ref="Job 38:28"), ""
                )
                self.assertEqual(
                    cg.upsert_paraphrase_bridge(
                        gconn, phrase_text='כמ"ש הרמב"ן', canonical_ref="Ramban on Leviticus 23:2:1"
                    ),
                    "",
                )
                # Seed legacy poisoned <3-stem rows directly and confirm prune_weak_paraphrase_bridges deletes them
                gconn.execute(
                    """
                    INSERT INTO paraphrase_bridges
                        (phrase_sig, sample_phrase_he, canonical_ref, alt_refs_json, evidence_count, confidence, source_origin, updated_at)
                    VALUES ('אגלי', 'אגלי טל', 'Job 38:28', '[]', 10, 0.9, 'backfill', '2026-01-01T00:00:00+00:00'),
                           ('מדרש חכמ שבת מועד', 'מדרש חכמים שבת מועדות', 'Ramban on Leviticus 23:2:1', '[]', 3, 0.9, 'backfill', '2026-01-01T00:00:00+00:00')
                    """
                )
                gconn.commit()
                self.assertEqual(cg.prune_weak_paraphrase_bridges(gconn), 1)
                self.assertIsNotNone(
                    gconn.execute("SELECT 1 FROM paraphrase_bridges WHERE phrase_sig = 'מדרש חכמ שבת מועד'").fetchone()
                )

                # 2. _try_upgrade_unavailable_via_bridge refuses Tier >= 4 overwrite and zero-overlap bridges
                doc_bridge = _minimal_shard(
                    "m-br",
                    'כמ"ש באגלי טל וכבזוה"ק',
                    [
                        {
                            "citation_id": "br-ext",
                            "seg_index": 1,
                            "sefaria_ref": "External:אגלי טל",
                            "category": "acharonim",
                            "source_text_available": False,
                            "source_provider": "external",
                            "source_anchor": {"char_start": 5, "char_end": 12, "exact_text": "אגלי טל"},
                            "verification": {"status": "unconfirmed_marked_circle"},
                        },
                        {
                            "citation_id": "br-bad",
                            "seg_index": 1,
                            "sefaria_ref": "External:זוהר הקדוש",
                            "category": "zohar_kabbalah",
                            "source_text_available": False,
                            "source_provider": "external",
                            "source_anchor": {"char_start": 14, "char_end": 21, "exact_text": 'כבזוה"ק'},
                            "verification": {"status": "unconfirmed_marked_circle"},
                        },
                    ],
                )
                lic = slr.SourceLicenseResolver()
                ctx = CitationCorpusContext.from_sqlite(db_path)
                with open_sqlite(db_path, readonly=True) as sconn:
                    self.assertFalse(bdc._try_upgrade_unavailable_via_bridge(doc_bridge, sconn.cursor(), gconn, lic))
                    self.assertEqual(doc_bridge["citations"][0]["sefaria_ref"], "External:אגלי טל")

                    # 3. Unconfirmed External stub upgraded to verified ref & merged into overlapping verified survivor does NOT trip GateError
                    doc_unconf = _minimal_shard(
                        "m-unconf",
                        " ".join(["בדיקה"] * 10),
                        [
                            {
                                "citation_id": "unc-1",
                                "seg_index": 1,
                                "sefaria_ref": "External:ספרא",
                                "category": "midrash_halacha",
                                "source_text_available": False,
                                "source_anchor": {"char_start": 0, "char_end": 5, "exact_text": "בדיקה"},
                                "verification": {"status": "unconfirmed_marked_circle"},
                            },
                            {
                                "citation_id": "unc-2",
                                "seg_index": 1,
                                "sefaria_ref": "External:זוהר הקדוש",
                                "category": "zohar_kabbalah",
                                "source_text_available": False,
                                "source_anchor": {"char_start": 6, "char_end": 11, "exact_text": "בדיקה"},
                                "verification": {"status": "unconfirmed_marked_circle"},
                            },
                            *[
                                {
                                    "citation_id": f"ok-{i}",
                                    "seg_index": 1,
                                    "sefaria_ref": "Ramban on Leviticus 23:2:1",
                                    "category": "rishonim",
                                    "source_text_available": True,
                                    "source_anchor": {
                                        "char_start": i * 6,
                                        "char_end": i * 6 + 5,
                                        "exact_text": "בדיקה",
                                    },
                                    "verification": {"status": "verified_exact"},
                                }
                                for i in range(8)
                            ],
                        ],
                    )
                    with mock.patch.object(
                        sf,
                        "finalize_shard",
                        side_effect=lambda d, **_kw: (
                            d.__setitem__("citations", d["citations"][2:]) or {"changed": True}
                        ),
                    ):
                        res_unconf = bdc.backfill_shard_citations(
                            doc_unconf,
                            sqlite_cur=sconn.cursor(),
                            sqlite_conn=sconn,
                            graph_conn=gconn,
                            audits_by_id={},
                            lic_resolver=lic,
                            ctx=ctx,
                            memory_doc=None,
                        )
                        self.assertTrue(res_unconf["changed"])


if __name__ == "__main__":
    unittest.main()
