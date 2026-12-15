#!/usr/bin/env python3
"""Targeted regression tests for P0-P3 Python hardening and offline coverage of CLI modules."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (SCRIPTS_DIR, PIPELINE_SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import apply_external_source_fixes as aesf
import citation_zone_matcher as czm
import eval_parallel_recall as epr
import fetch_sefaria as fs
import hebrew_ref_resolver as hrr
import ingest_otzaria_parallels as iop
import prepare_blind_batches as pbb
import prepare_citation_blind_batches as pcbb
import rashei_tevos_resolver as rtr
import rebuild_matching_indexes as rmi
import repair_citation_labels as rcl
import repair_editorial_punct as rep
import resolve_range as rr
import validate_data as vd
from smlib import blind as sm_blind
from smlib import corpus_commit as sm_cc
from smlib import hebrew_norm as hn
from smlib import io as sm_io
from smlib import net as sm_net
from smlib import schemas as sm_schemas


# ---------------------------------------------------------------------------
# P0-P2 Hardening Regression Tests
# ---------------------------------------------------------------------------


def test_parse_canonical_hebrew_gematria_and_rt_proclitic_expansion() -> None:
    assert hn.parse_canonical_hebrew_gematria('ט"ו') == 15
    assert hn.parse_canonical_hebrew_gematria('ט"ז') == 16
    assert hn.parse_canonical_hebrew_gematria('רס"ה') == 265
    assert hn.parse_canonical_hebrew_gematria('אב"ג') is None
    assert rtr.hebrew_numeral_value('אב"ג') is None
    assert rtr.hebrew_numeral_value('תט"ו') == 415

    expanded = rtr.expand_unambiguous_acronyms_for_search('להקב"ה בעוה"ב ולעוה"ז א"ר בא"ר')
    assert "להקדוש ברוך הוא" in expanded
    assert "בעולם הבא" in expanded
    assert "ולעולם הזה" in expanded
    assert "אמר רבי" in expanded
    # 2-letter acronyms must not attach arbitrary proclitics dynamically.
    assert 'בא"ר' in expanded


def test_hebrew_ref_resolver_prefix_delegation_and_epoch_invalidation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prov, body = hrr.strip_external_ref_prefix("Otzaria: מאור ושמש#1")
    assert prov == "otzaria"
    assert body == "מאור ושמש#1"

    db_path = tmp_path / "test_sefaria.sqlite"
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    with sm_io.open_sqlite(db_path) as con:
        con.execute("CREATE TABLE seg_he_refs (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL)")
        con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT NOT NULL DEFAULT '')")
        con.execute("INSERT INTO seg_he_refs VALUES (?, ?)", ("TestBook 1:1", "ספר בדיקה א׳:א׳"))
        sm_io.bump_sqlite_corpus_epoch(con)
        con.commit()

    monkeypatch.setattr(hrr, "DB_PATH", db_path)
    monkeypatch.setattr(hrr, "RAW_DIR", raw_dir)
    hrr._load_local_cache(force=True)
    try:
        assert hrr._EXACT_HE_REFS.get("TestBook 1:1") == "ספר בדיקה א׳:א׳"
        with sm_io.open_sqlite(db_path) as con:
            con.execute("INSERT INTO seg_he_refs VALUES (?, ?)", ("TestBook 2:2", "ספר בדיקה ב׳:ב׳"))
            sm_io.bump_sqlite_corpus_epoch(con)
            con.commit()
        hrr._load_local_cache()
        assert hrr._EXACT_HE_REFS.get("TestBook 2:2") == "ספר בדיקה ב׳:ב׳"
    finally:
        monkeypatch.undo()
        hrr._load_local_cache(force=True)


def test_strict_schemas_and_extensible_audit_models() -> None:
    with pytest.raises(ValidationError) as extra_exc:
        sm_schemas.BlindCitationVerdict.model_validate(
            {
                "blind_id": "b1",
                "verdict": "accepted",
                "src_claim_he": "טענה מן המקור",
                "tgt_claim_he": "טענה מן היעד",
                "unexpected_extra": 123,
            }
        )
    assert "extra_forbidden" in str(extra_exc.value)

    nullable_verdict = sm_schemas.BlindCitationVerdict.model_validate(
        {"blind_id": "b1", "verdict": "accepted", "cls": None, "preferred_candidate": None}
    )
    assert nullable_verdict.cls == ""
    assert nullable_verdict.preferred_candidate == ""

    with pytest.raises(ValidationError, match="selected_sefaria_ref"):
        sm_schemas.VagueAuthorDecision.model_validate(
            {"vague_id": "v1", "resolution": "sefaria_match", "selected_sefaria_ref": ""}
        )

    with pytest.raises(ValidationError, match="w_start"):
        sm_schemas.CueAuthorDecision.model_validate(
            {
                "cue_id": "c1",
                "resolution": "sefaria_match",
                "selected_sefaria_ref": "Genesis 1:1",
                "w_start": 5,
                "w_end": 2,
            }
        )

    aud = sm_schemas.AuditRecord.model_validate(
        {
            "audit_id": "a1",
            "connection_class": "parallel",
            "verdict": "accepted",
            "custom_legacy_tag": "ok",
        }
    )
    assert aud.audit_id == "a1"
    assert aud.model_dump().get("custom_legacy_tag") == "ok"


def test_scan_fts_candidates_without_word_count_column(tmp_path: Path) -> None:
    db_path = tmp_path / "no_word_count.sqlite"
    with sm_io.open_sqlite(db_path, readonly=False) as con:
        con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_ref TEXT, category TEXT, he_text TEXT)")
        con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref, he_consonants)")
        con.execute(
            "INSERT INTO segments VALUES (?, ?, ?, ?)",
            ("Genesis 1:1", "בראשית א׳:א׳", "tanach", "בראשית ברא אלהים את השמים ואת הארץ"),
        )
        con.execute(
            "INSERT INTO segments_fts VALUES (?, ?)",
            ("Genesis 1:1", "בראשית ברא אלהים את השמים ואת הארץ"),
        )
        con.commit()

    src = "כתיב בראשית ברא אלהים את השמים"
    tokens = czm.tokenize_raw(src)
    zones = czm.partition_citation_zones(src)
    with sm_io.open_sqlite(db_path, readonly=True) as con:
        cands = czm.scan_fts_candidates_in_segment(con, src, zones, tokens)
    assert isinstance(cands, list)
    assert any(c.get("sefaria_ref") == "Genesis 1:1" for c in cands)


def test_blind_unwrap_rejects_non_dict_rows(tmp_path: Path) -> None:
    bad_file = tmp_path / "verdicts_bad.json"
    bad_file.write_text('{"verdicts": [{"blind_id": "ok"}, "stray_string"]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Expected verdict objects"):
        sm_blind.load_verdicts_deterministic(tmp_path, pattern="verdicts_*.json")


def test_io_maqaf_prefix_search_and_schema_meta_cache(tmp_path: Path) -> None:
    db_path = tmp_path / "io_test.sqlite"
    with sm_io.open_sqlite(db_path) as con:
        con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT NOT NULL, word_count INT)")
        con.execute("CREATE VIRTUAL TABLE segments_fts USING fts5(sefaria_ref UNINDEXED, he_consonants)")
        con.execute("INSERT INTO segments VALUES ('Exod.1.1', 'בני־ישראל היו במצרים', 3)")
        con.execute("INSERT INTO segments_fts VALUES ('Exod.1.1', 'בני ישראל היו במצרים')")
        con.commit()
        cur = con.cursor()
        cols1, has_shr1, has_fts1 = sm_io.get_segments_schema_meta(cur)
        assert has_shr1 is False
        assert has_fts1 is True
        assert "word_count" in cols1
        rows = sm_io.search_segments_by_prefix(cur, "Exod", ["בְּנֵי־יִשְׂרָאֵל"])
        assert len(rows) == 1
        assert rows[0][0] == "Exod.1.1"
        key_id = id(con)
        assert any(k[0] == key_id for k in sm_io._SCHEMA_META_CACHE)
    assert not any(k[0] == key_id for k in sm_io._SCHEMA_META_CACHE)


def test_net_urllib_status_parity() -> None:
    class _FakeResp:
        def __init__(self, status: int, body: bytes, hdrs: dict[str, str] | None = None) -> None:
            self.status = status
            self._body = body
            self.headers = hdrs or {}

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    res_ok = sm_net.http_request(
        "https://example.org/ok",
        max_retries=0,
        opener=lambda _req, timeout=20.0: _FakeResp(201, b'{"ok": true}'),
    )
    assert res_ok.ok is True
    assert res_ok.status == 201
    assert res_ok.definitive_failure is False

    res_allowed = sm_net.http_request(
        "https://example.org/404",
        max_retries=0,
        allow_statuses=(404,),
        opener=lambda _req, timeout=20.0: _FakeResp(404, b'{"error": "missing"}'),
    )
    assert res_allowed.status == 404
    assert res_allowed.transient is False
    assert res_allowed.definitive_failure is True

    res_503 = sm_net.http_request(
        "https://example.org/503",
        max_retries=0,
        opener=lambda _req, timeout=20.0: _FakeResp(503, b"busy"),
    )
    assert res_503.transient is True
    assert res_503.ok is False


def test_corpus_commit_respects_local_db_isolation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    local_db_dir = tmp_path / "local_db"
    (data_dir / "indexes").mkdir(parents=True)
    (data_dir / "audits").mkdir(parents=True)
    local_db_dir.mkdir(parents=True)

    shard_doc: dict[str, Any] = {
        "schema_version": "2.0.0",
        "maamar_id": "bereshit-5670-01",
        "volume_id": "bereishit",
        "section_id": "bereishit",
        "sequence_in_year": 1,
        "year": {"hebrew": "תר״ע", "gregorian": 1909},
        "occasion": "shabbat",
        "title": {"header_he": "פרשת בראשית", "dibur_hamatchil_he": "בראשית ברא"},
        "provenance": {"sefaria_ref": "Shem MiShmuel, Bereishit 1", "sefaria_url": "https://www.sefaria.org/x"},
        "mavo": {
            "summary_he": "סיכום המאמר",
            "opening_anchor": {
                "sefaria_ref": "Genesis 1:1",
                "sefaria_url": "https://www.sefaria.org/Genesis.1.1",
                "display_ref_he": "בראשית א׳:א׳",
                "focus_quote_he": "בראשית ברא",
            },
            "kushyos": [],
            "core_yesod": {"statement_he": "יסוד המאמר", "intellectual_roots": []},
            "avodah_takeaway_he": "לקח לעבודה",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Bereishit 1:1",
                "discourse_role": "opening_quote",
                "source_raw": "בראשית ברא אלקים.",
                "source_nikud": "בְּרֵאשִׁית בָּרָא אֱלֹקִים.",
                "rashei_tevos": [],
                "step_he": "פתיחת המאמר",
                "glosses_he": [],
                "resolves_kushya_ids": [],
            }
        ],
        "citations": [
            {
                "citation_id": "cit-b1-1",
                "seg_index": 1,
                "sefaria_ref": "Genesis 1:1",
                "sefaria_url": "https://www.sefaria.org/Genesis.1.1",
                "display_ref_he": "בראשית א׳:א׳",
                "category": "tanach",
                "citation_mode": "direct_quote",
                "usage_role": "opening_catalyst",
                "source_text_available": True,
                "canonical_excerpt_he": "בְּרֵאשִׁית בָּרָא אֱלֹהִים",
                "source_anchor": {"char_start": 0, "char_end": 18, "exact_text": "בראשית ברא אלקים"},
                "verification": {
                    "status": "verified_exact",
                    "confidence": 0.95,
                    "method": "deterministic_ngram",
                    "audit_id": "aud-cit-b1-1",
                },
            }
        ],
        "parallels": [],
        "theme_memberships": [],
    }
    from smlib.io import open_sqlite

    empty_sqlite = tmp_path / "empty.sqlite"
    with open_sqlite(empty_sqlite, readonly=False) as con:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(he_consonants)")
        con.commit()

    res = sm_cc.rebuild_and_commit_corpus_indexes(
        data_dir=data_dir,
        shard_docs={"bereshit-5670-01": shard_doc},
        audits_doc={
            "schema_version": "1.0.0",
            "audits": [
                {
                    "audit_id": "aud-cit-b1-1",
                    "connection_class": "citation",
                    "target_object_id": "cit-b1-1",
                    "verdict": "accepted",
                }
            ],
        },
        sqlite_path=empty_sqlite,
        local_db_dir=local_db_dir,
    )
    assert res["counts"]["deterministic"] == 1
    assert (local_db_dir / "corpus_quote_memory.json").is_file()
    assert (data_dir / "manifest.json").is_file()


def test_validate_data_load_declarative_homograph_traps(tmp_path: Path) -> None:
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(
        json.dumps(
            {
                "homograph_traps": [{"pattern": "חֶבֶל_בדיקה", "message": "trap test"}],
                "rules": [{"rule_id": "r_custom", "forbidden_pointed": ["קָרַע_בדיקה"]}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    traps = dict(vd._load_declarative_homograph_traps(rules_path))
    assert traps.get("חֶבֶל_בדיקה") == "trap test"
    assert "r_custom" in traps.get("קָרַע_בדיקה", "")


def test_prepare_blind_batches_shuffles_envelopes_and_sets_discourse_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run_pbb"
    run_dir.mkdir(parents=True)
    pkts = [
        {
            "maamar_id": "m1",
            "section_id": "bereishit",
            "sefaria_ref": "Shem MiShmuel, Bereishit 1",
            "dibur_hamatchil_he": "בראשית ברא",
            "segments": [
                {"seg_index": 1, "source_raw": "ב״ה", "is_year_header": True},
                {"seg_index": 2, "source_raw": "איתא במדרש ענין בראשית ברא", "is_year_header": False},
                {"seg_index": 3, "source_raw": "וביאור הדבר הוא כן", "is_year_header": False},
            ],
            "candidate_citations": [
                {
                    "seg_index": 2,
                    "sefaria_ref": f"Sefat Emet, Bereishit {i}",
                    "display_ref_he": f"שפת אמת, בראשית {i}",
                    "category": "acharonim_chassidus",
                    "ngram_overlap": 0.4,
                    "source_anchor": {"char_start": 0, "char_end": 12, "exact_text": "איתא במדרש"},
                }
                for i in range(1, 5)
            ],
        }
    ]
    (run_dir / "deterministic_packets.json").write_text(json.dumps(pkts, ensure_ascii=False), encoding="utf-8")
    pauthored = run_dir / "authored"
    pauthored.mkdir(parents=True)
    authored_doc = [
        {
            "id": "m1",
            "pars": [
                {
                    "sref": f"Sefat Emet, Bereishit {i}",
                    "note_he": f"הקבלת עומק בענין בראשית מספר {i}",
                }
                for i in range(1, 3)
            ],
        }
    ]
    (pauthored / "authored_01.json").write_text(json.dumps(authored_doc, ensure_ascii=False), encoding="utf-8")
    db_path = tmp_path / "sefaria.sqlite"
    with sm_io.open_sqlite(db_path) as con:
        con.execute(
            "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT NOT NULL, "
            "he_consonants TEXT DEFAULT '', he_ref TEXT DEFAULT '', sefaria_url TEXT DEFAULT '', "
            "word_count INT DEFAULT 40, category TEXT DEFAULT 'acharonim_chassidus', "
            "intellectual_stream TEXT DEFAULT 'kotzk_gur_peshischa')"
        )
        for i in range(1, 5):
            htxt = " ".join(["איתא במדרש ענין בראשית ברא וביאור עמוק בסוד הבריאה"] * 6)
            con.execute(
                "INSERT INTO segments(sefaria_ref, he_text, he_consonants, he_ref, word_count, category, intellectual_stream) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    f"Sefat Emet, Bereishit {i}",
                    htxt,
                    htxt,
                    f"שפת אמת, בראשית {i}",
                    48,
                    "acharonim_chassidus",
                    "kotzk_gur_peshischa",
                ),
            )
        con.commit()

    monkeypatch.setattr(pbb, "DB_PATH", db_path)
    with mock.patch.object(sys, "argv", ["prepare_blind_batches.py", "--run-dir", str(run_dir)]):
        rc = pbb.main()
    assert rc == 0
    key_doc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    assert len(key_doc["internal_mapping"]) >= 4
    batch_files = sorted((run_dir / "blind_batches").glob("blind_*.json"))
    assert batch_files
    bdoc = json.loads(batch_files[0].read_text(encoding="utf-8"))
    assert isinstance(bdoc, list) and bdoc
    assert "sm_he" in bdoc[0] and bdoc[0]["items"]


# ---------------------------------------------------------------------------
# Offline Unit Tests for All 9 Previously 0%-Covered CLI Modules
# ---------------------------------------------------------------------------


def test_resolve_range_valid_sanitized_and_bounds(tmp_path: Path) -> None:
    nodes = rr.resolve_spec("chanukah:1-2", (5670, 5672))
    assert nodes
    assert all(n["chapter_start"] == 1 and n["chapter_end"] == 2 for n in nodes)

    with pytest.raises(ValueError):
        rr.resolve_spec("chanukah:0-2", None)
    with pytest.raises(ValueError):
        rr.resolve_spec("chanukah:5-2", None)

    runs_dir = tmp_path / "runs"
    with mock.patch.object(
        sys,
        "argv",
        [
            "resolve_range.py",
            "--range",
            "chanukah:1-1",
            "--years",
            "5670-5670",
            "--run-id",
            "../unsafe/run id!",
            "--runs-dir",
            str(runs_dir),
        ],
    ):
        rc = rr.main()
    assert rc == 0
    planned = list(runs_dir.glob("*/range_plan.json"))
    assert len(planned) == 1
    assert ".." not in planned[0].parent.name


def test_prepare_citation_blind_batches_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shards_dir = tmp_path / "data" / "maamarim" / "bereishit"
    shards_dir.mkdir(parents=True)
    run_dir = tmp_path / "run_pcbb"
    run_dir.mkdir(parents=True)
    db_path = tmp_path / "sefaria.sqlite"
    with sm_io.open_sqlite(db_path) as con:
        con.execute(
            "CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT NOT NULL, "
            "he_consonants TEXT DEFAULT '', he_ref TEXT DEFAULT '', sefaria_url TEXT DEFAULT '', category TEXT)"
        )
        con.execute(
            "INSERT INTO segments(sefaria_ref, he_text, he_consonants, he_ref, category) VALUES (?, ?, ?, ?, ?)",
            (
                "Genesis 1:1",
                "בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַים וְאֵת הָאָרֶץ",
                "בראשית ברא אלהים את השמים ואת הארץ",
                "בראשית א׳:א׳",
                "tanach",
            ),
        )
        con.execute(
            "INSERT INTO segments(sefaria_ref, he_text, he_consonants, he_ref, category) VALUES (?, ?, ?, ?, ?)",
            (
                "Shabbat 21b:10",
                "מאי חנוכה דתנו רבנן בכ״ה בכסליו יומי דחנוכה תמניא אינון דלא למספד בהון",
                "מאי חנוכה דתנו רבנן בכה בכסליו יומי דחנוכה תמניא אינון דלא למספד בהון",
                "שבת כ״א ע״ב",
                "bavli",
            ),
        )
        con.commit()

    shard = {
        "maamar_id": "bereshit-5670-01",
        "section_id": "bereishit",
        "provenance": {"sefaria_ref": "Shem MiShmuel, Bereishit 1"},
        "title": {"header_he": "בראשית", "dibur_hamatchil_he": "בראשית"},
        "mavo": {"summary_he": "סיכום"},
        "segments": [{"seg_index": 1, "source_raw": "בראשית ברא אלהים את השמים."}],
        "citations": [],
    }
    shard_rel = "data/maamarim/bereishit/bereshit-5670-01.json"
    (shards_dir / "bereshit-5670-01.json").write_text(json.dumps(shard, ensure_ascii=False), encoding="utf-8")
    (run_dir / "segment_tokens_index.json").write_text(
        json.dumps({"bereshit-5670-01": {"shard_path": shard_rel}}, ensure_ascii=False),
        encoding="utf-8",
    )
    resolved_doc = {
        "bereshit-5670-01": {
            "1": {
                "cits": [
                    {
                        "cs": 0,
                        "ce": 25,
                        "exact_text": "בראשית ברא אלהים את השמים",
                        "canonical_excerpt_he": "בראשית ברא אלהים את השמים",
                        "sefaria_ref": "Genesis 1:1",
                        "category": "tanach",
                        "overlap": 0.9,
                    }
                ]
            }
        }
    }
    (run_dir / "resolved_citations.json").write_text(json.dumps(resolved_doc, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setattr(pcbb, "ROOT", tmp_path)
    monkeypatch.setattr(pcbb, "DB_PATH", db_path)
    assert pcbb.clean_for_blind_llm("<span>שָׁלוֹם</span>") == "שלום"
    with mock.patch.object(sys, "argv", ["prepare_citation_blind_batches.py", "--run-dir", str(run_dir)]):
        rc = pcbb.main()
    assert rc == 0
    kdoc = json.loads((run_dir / "blind_internal_key.json").read_text(encoding="utf-8"))
    assert len(kdoc["internal_mapping"]) >= 1


def test_apply_external_source_fixes_validation_helpers() -> None:
    aesf.validate_override_entry(
        "ok",
        {
            "canonical_excerpt_he": "וזו לשון הקודש של המחבר זצ״ל",
            "source_provider": "sefaria",
            "source_url": "https://www.sefaria.org/Genesis.1.1",
        },
    )
    with pytest.raises(ValueError, match="empty canonical_excerpt_he"):
        aesf.validate_override_entry("empty", {"canonical_excerpt_he": "  "})
    with pytest.raises(ValueError, match="invalid source_provider"):
        aesf.validate_override_entry(
            "bad_prov", {"canonical_excerpt_he": "טקסט תקין", "source_provider": "not_a_provider"}
        )
    with pytest.raises(ValueError, match="requires Sefaria URL"):
        aesf.validate_override_entry(
            "bad_url",
            {
                "canonical_excerpt_he": "טקסט תקין",
                "source_provider": "sefaria",
                "source_url": "https://example.org/other",
            },
        )
    aesf.validate_confirmed_oral_entry("u1", {"reason_he": "קבלה מרבותינו"})
    with pytest.raises(ValueError, match="missing reason_he"):
        aesf.validate_confirmed_oral_entry("u2", {"reason_he": ""})


def test_rebuild_matching_indexes_dry_run_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shards_dir = tmp_path / "maamarim" / "chanukah"
    shards_dir.mkdir(parents=True)
    shard = {
        "maamar_id": "chanukah-5671-01",
        "section_id": "chanukah",
        "year": {"hebrew": "תרע״א", "gregorian": 1911},
        "title": {"header_he": "חנוכה"},
        "segments": [{"seg_index": 1, "source_raw": "מאי חנוכה."}],
        "citations": [],
        "parallels": [],
    }
    (shards_dir / "chanukah-5671-01.json").write_text(json.dumps(shard, ensure_ascii=False), encoding="utf-8")
    sources_p = tmp_path / "indexes" / "sources.json"
    sources_p.parent.mkdir(parents=True)
    sources_p.write_text('{"corpora": []}', encoding="utf-8")

    monkeypatch.setattr(rmi, "SHARDS_DIR", tmp_path / "maamarim")
    monkeypatch.setattr(rmi, "SOURCES_PATH", sources_p)
    rep_out = rmi.rebuild_indexes(only={"sources"}, dry_run=True)
    assert "sources" in rep_out
    assert rep_out["sources"]["books_before"] == 0


def test_repair_citation_labels_sqlite_migration_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert rcl._make_4grams("א ב ג ד ה") == "א_ב_ג_ד ב_ג_ד_ה"
    db_path = tmp_path / "rcl.sqlite"
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    with sm_io.open_sqlite(db_path) as con:
        con.execute(
            "CREATE TABLE segments ("
            "sefaria_ref TEXT PRIMARY KEY, sefaria_url TEXT, book_he TEXT, author_he TEXT, "
            "category TEXT, intellectual_stream TEXT, stream_label_he TEXT, "
            "he_text TEXT NOT NULL, he_consonants TEXT, word_count INT)"
        )
        con.execute("CREATE TABLE segments_fts (sefaria_ref, he_consonants, shingles_4gram)")
        con.execute("CREATE TABLE cocitations (anchor_ref TEXT, target_ref TEXT)")
        con.execute(
            "INSERT INTO segments(sefaria_ref, book_he, category, he_text, he_consonants, word_count) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("Genesis 1:1", "בראשית", "tanach", "בראשית ברא", "בראשית ברא", 2),
        )
        con.commit()

    monkeypatch.setattr(rcl, "DB_PATH", db_path)
    monkeypatch.setattr(hrr, "DB_PATH", db_path)
    monkeypatch.setattr(hrr, "RAW_DIR", raw_dir)
    try:
        cnt = rcl.migrate_and_clean_sqlite()
        assert cnt >= 1
        with sm_io.open_sqlite(db_path, readonly=True) as con:
            cols = {r[1] for r in con.execute("PRAGMA table_info(segments)").fetchall()}
            assert "he_ref" in cols
            row = con.execute("SELECT he_ref FROM segments WHERE sefaria_ref='I Samuel 2:9'").fetchone()
            assert row is not None and "שמואל" in row[0]
            assert sm_io.get_sqlite_corpus_epoch(con) >= 1
    finally:
        monkeypatch.undo()
        hrr._load_local_cache(force=True)


def test_repair_editorial_punct_helpers_offline() -> None:
    doc = {
        "title": {"dibur_hamatchil_he": "להבין ענין נר חנוכה המאיר"},
        "mavo": {"kushyos": [{"kushya_id": "k1", "resolved_in_segs": [2]}]},
        "segments": [
            {"seg_index": 1, "resolves_kushya_ids": ["k1"]},
            {"seg_index": 2, "resolves_kushya_ids": []},
        ],
        "parallels": [
            {
                "parallel_id": "p1",
                "sefaria_ref": "Sefat Emet, Chanukah 1",
                "source_provider": "sefaria",
                "display_ref_he": "שפת אמת, חנוכה א׳ #3",
                "dibur_hamatchil_he": "להבין ענין נר",
                "one_line_note_he": "טקסט הערה ארוך",
            }
        ],
    }
    assert rep._repair_kushya_links(doc) is True
    assert "k1" in doc["segments"][1]["resolves_kushya_ids"]
    reg = rep.get_works_registry()
    assert rep._repair_parallels_metadata(doc, reg) is True
    assert doc["parallels"][0]["display_ref_he"] == "שפת אמת, חנוכה א׳"


def test_eval_parallel_recall_helpers_offline(capsys: Any) -> None:
    assert epr._base_ref_prefix("Shabbat 21b:10") == "Shabbat 21b"
    assert epr.ref_matches_gold("Shabbat 21b:10", "Shabbat 21b") is True
    assert epr.ref_matches_gold("Zohar, Yitro 22:2", "Zohar, Yitro 22:1") is True
    assert epr.ref_matches_gold("Genesis 1:1", "Exodus 1:1") is False

    cur = {
        "model_tag": "new",
        "generated_at": "2026-12-15T00:00:00",
        "overall": {"count": 10, "recall_at_50": 0.9, "recall_at_12": 0.7, "mrr": 0.5},
        "by_split": {"valid_parallels": {"count": 10, "recall_at_50": 0.9, "recall_at_12": 0.7, "mrr": 0.5}},
        "by_stream": {},
        "hard_negatives": {"hard_neg_rate_at_12": 0.0, "hard_neg_hits_at_12": 0, "slots_checked": 5},
    }
    epr.print_comparison(cur, cur)
    out = capsys.readouterr().out
    assert "OVERALL" in out


def test_fetch_sefaria_summarize_schema_nodes_offline() -> None:
    schema = {
        "title": "Shem MiShmuel",
        "heTitle": "שם משמואל",
        "nodes": [
            {"title": "Bereishit", "heTitle": "בראשית", "lengths": [12]},
            {
                "title": "Moadim",
                "heTitle": "מועדים",
                "nodes": [{"title": "Chanukah", "heTitle": "חנוכה", "lengths": [8]}],
            },
        ],
    }
    leaves = fs.summarize_schema_nodes(schema)
    assert len(leaves) == 2
    assert leaves[0]["ref_prefix"] == "Shem MiShmuel, Bereishit"
    assert leaves[1]["ref_prefix"] == "Shem MiShmuel, Moadim, Chanukah"


def test_ingest_otzaria_parallels_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert iop._clean_otzaria_title("Otzaria/קול שמחה - רבי שמחה בונם.json", "קול שמחה") == "קול שמחה"
    cat_p = tmp_path / "otzaria_catalog.json"
    cat_p.write_text(json.dumps([{"path": "Books/Test.txt", "owner": "Otzaria"}]), encoding="utf-8")
    monkeypatch.setattr(iop, "OTZARIA_CATALOG_PATH", cat_p)
    cmap = iop._load_otzaria_catalog_map()
    assert "Books/Test.txt" in cmap

    otz_dir = tmp_path / "otzaria_raw"
    monkeypatch.setattr(iop.esr, "OTZARIA_DIR", otz_dir)
    plan = iop.fetch_gap_works(dry_run=True)
    assert plan["total_otzaria"] >= 1
    assert plan["to_download"] == plan["total_otzaria"]
