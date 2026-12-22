#!/usr/bin/env python3
"""Regression tests for SSOT primitives, prefix-free dynamic proclitics, run scoping,
catalog completeness, and newly wired AdaptiveLearningStore feedback loops."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
PIPELINE_SCRIPTS_DIR = ROOT / ".agents" / "skills" / "shem-mishmuel-pipeline" / "scripts"
for _p in (str(SCRIPTS_DIR), str(PIPELINE_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audit_corpus_health as ach
import citation_highlighter as ch
import enrich_corpus_post_import as ecpi
import extract_vague_refs as evr
import merge_extracted_citations as mec
import nikud_aligner as na
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import temporal_selfref_resolver as tsr
from smlib.adaptive_learning import (
    AdaptiveLearningStore,
    clear_learning_store_cache,
    get_cached_learning_store,
    load_nikud_rule_excluded_stems,
    sync_rt_overrides_to_learning,
)
from smlib.blind import clean_for_blind_llm
from smlib.catalog import (
    SECTION_META_BY_ID,
    SECTION_OPENING_ANCHOR_DEFAULTS,
    build_special_occasions_index,
    default_opening_anchor_for_section,
)
from smlib.editorial_sync import is_leading_intro_token
from smlib.hebrew_norm import (
    expand_proclitic_options_map,
    expand_proclitic_stem_map,
    matches_with_proclitics,
    norm_cons,
)
from smlib.hebrew_text import is_valid_unpointed_he, strip_edge_punct, strip_outer_punct
from smlib.schemas import (
    ExpounderFeedback,
    ExternalResolutionFeedback,
    RTContextFeedback,
    extract_run_maamar_ids,
    load_corpus_shards,
    load_range_plan,
    load_scoped_shards,
    resolve_run_scope,
)
from smlib.sefaria_client import summarize_schema_nodes


class TestCatalogAndRunScopeSSOT(unittest.TestCase):
    def test_opening_anchor_defaults_cover_all_68_sections(self) -> None:
        self.assertEqual(set(SECTION_OPENING_ANCHOR_DEFAULTS.keys()), set(SECTION_META_BY_ID.keys()))
        for sec_id in SECTION_META_BY_ID:
            sref, disp_he = default_opening_anchor_for_section(sec_id)
            self.assertTrue(sref and disp_he, msg=f"Missing opening anchor default for {sec_id}")
        # Non-pilot parshiyot must never fall back to Genesis 1:1
        shemos_ref, _ = default_opening_anchor_for_section("shemos")
        self.assertEqual(shemos_ref, "Exodus 1:1")
        vaet_ref, _ = default_opening_anchor_for_section("vaeschanan")
        self.assertEqual(vaet_ref, "Deuteronomy 3:23")

    def test_build_special_occasions_index_matches_toc_schema(self) -> None:
        toc_schema = json.loads((ROOT / "schema" / "toc.schema.json").read_text(encoding="utf-8"))
        spec_schema = {
            "$defs": toc_schema.get("$defs", {}),
            **toc_schema["properties"]["special_occasions_index"],
        }
        idx = build_special_occasions_index(
            {
                "parshas_shekalim": ["terumah-5671-01"],
                "shabbos_chanukah": ["miketz-5671-02"],
                "rosh_chodesh_tevet": ["miketz-5672-01"],
                "rosh_chodesh_nisan": ["tzav-5671-01"],
                "ner_rishon": ["chanukah-5671-01"],
                "shabbat_hagadol": ["tzav-5672-01"],
            }
        )
        jsonschema.validate(instance=idx, schema=spec_schema)
        by_id = {entry["bucket_id"]: entry for entry in idx}
        self.assertEqual(by_id["arba_parshiyos_index"]["maamar_ids"], ["terumah-5671-01"])
        self.assertEqual(by_id["shabbos_chanukah"]["maamar_ids"], ["miketz-5671-02"])
        self.assertEqual(by_id["rosh_chodesh_tevet"]["maamar_ids"], ["miketz-5672-01"])
        self.assertEqual(by_id["roshei_chadashim_all"]["maamar_ids"], ["tzav-5671-01"])
        self.assertEqual(by_id["nerot_1_to_8"]["maamar_ids"], ["chanukah-5671-01"])
        self.assertEqual(by_id["shabbatot_meyuchadot_all"]["maamar_ids"], ["tzav-5672-01"])

    def test_resolve_run_scope_handles_list_and_dict_packets_and_split_units(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            shards = root / "maamarim"
            (shards / "miketz").mkdir(parents=True)
            for mid in ("miketz-5671-01", "miketz-5671-02", "miketz-5672-01"):
                (shards / "miketz" / f"{mid}.json").write_text(
                    json.dumps({"maamar_id": mid, "section_id": "miketz", "segments": []}),
                    encoding="utf-8",
                )

            # 1) List-format deterministic_packets.json (real pipeline output) + minimal range_plan.json without run_id
            run_list = root / "run_list"
            run_list.mkdir()
            (run_list / "range_plan.json").write_text(
                json.dumps({"targets": [{"section_id": "miketz"}]}), encoding="utf-8"
            )
            (run_list / "deterministic_packets.json").write_text(
                json.dumps([{"maamar_id": "miketz-5671-01"}, {"maamar_id": "miketz-5671-02"}]),
                encoding="utf-8",
            )
            plan = load_range_plan(run_list)
            self.assertEqual(plan.run_id, "run_list")
            scope = resolve_run_scope(run_list, shards)
            self.assertEqual(scope.maamar_ids, frozenset({"miketz-5671-01", "miketz-5671-02"}))
            self.assertEqual(len(scope.shard_paths), 2)

            # 2) Dict-format deterministic_packets.json
            run_dict = root / "run_dict"
            run_dict.mkdir()
            (run_dict / "range_plan.json").write_text(
                json.dumps({"run_id": "run_dict", "targets": [{"section_id": "miketz"}]}), encoding="utf-8"
            )
            (run_dict / "deterministic_packets.json").write_text(
                json.dumps({"packets": [{"maamar_id": "miketz-5672-01"}]}), encoding="utf-8"
            )
            scope_dict = resolve_run_scope(run_dict, shards)
            self.assertEqual(scope_dict.maamar_ids, frozenset({"miketz-5672-01"}))

            # 3) split_units.json fallback + load_scoped_shards / load_corpus_shards
            run_split = root / "run_split"
            run_split.mkdir()
            (run_split / "range_plan.json").write_text(
                json.dumps({"run_id": "run_split", "targets": [{"section_id": "miketz"}]}), encoding="utf-8"
            )
            (run_split / "split_units.json").write_text(
                json.dumps({"units": [{"maamar_id": "miketz-5671-02"}]}), encoding="utf-8"
            )
            scoped_docs = load_scoped_shards(shards, run_dir=run_split)
            self.assertEqual(list(scoped_docs.keys()), ["miketz-5671-02"])
            all_docs = load_corpus_shards(shards)
            self.assertEqual(len(all_docs), 3)

    def test_shared_smlib_text_blind_and_schema_primitives(self) -> None:
        self.assertTrue(is_valid_unpointed_he("בראשית ברא אלקים"))
        self.assertFalse(is_valid_unpointed_he("בְּרֵאשִׁית"))
        self.assertEqual(strip_outer_punct("(שלום),"), ("(", "שלום", "),"))
        self.assertEqual(strip_edge_punct(' "בראשית." '), "בראשית")
        self.assertEqual(clean_for_blind_llm("<b>בְּרֵאשִׁית</b> (שמות א)"), "בראשית (שמות א)")
        self.assertIn("יהוה", norm_cons("ה' צבאות"))
        leaves = summarize_schema_nodes(
            {
                "title": "Root",
                "heTitle": "שורש",
                "nodes": [{"title": "Child", "heTitle": "ענף", "depth": 2, "lengths": [5]}],
            }
        )
        self.assertEqual(len(leaves), 1)
        self.assertEqual(leaves[0]["ref_prefix"], "Root, Child")
        self.assertEqual(leaves[0]["en"], "Child")
        self.assertEqual(leaves[0]["depth"], "2")


class TestPrefixFreeDynamicProclitics(unittest.TestCase):
    def test_expand_proclitic_helpers_and_nikud_aligner_geresh(self) -> None:
        expanded = expand_proclitic_stem_map("ולבחי'", {"בחי'": "בחינת"})
        self.assertEqual(expanded, "ולבחינת")
        opts = expand_proclitic_options_map("וכתוס'", {"תוס'": ["תוספות", "תוספתא"]})
        self.assertEqual(opts, ["וכתוספות", "וכתוספתא"])

        # Nikud aligner dynamically handles unseen proclitic chains on multi-letter stems
        self.assertTrue(na.should_skip_token_nikud("ולתוס'"))
        self.assertTrue(na.should_skip_token_nikud("דתוס'"))
        self.assertTrue(na.should_skip_token_nikud("מהל'"))
        # 1-letter numeral stems must NEVER trigger 2-3 proclitic stripping on truncated Hebrew words
        for truncated_word in ("מלא'", "מהר'", "ושנ'", "בכנ'"):
            self.assertFalse(
                na.should_skip_token_nikud(truncated_word),
                msg=f"Truncated word must remain vocalizable: {truncated_word}",
            )
        self.assertEqual(na.expand_geresh_for_hint("ולבחי'"), ("ולבחינת", True))
        self.assertEqual(na.expand_geresh_for_hint("לאפי'"), ("לאפילו", True))

    def test_rashei_tevos_dynamic_proclitics_and_irregular_exceptions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            isolated_lp = Path(td) / "empty_learning.json"
            # Unseen proclitic chains on prefix-free GERESH_UNAMBIGUOUS / POLYSEMOUS_GERESH / COMMENTATOR_FOLLOWERS
            txt_unamb = "כמבואר וכתוס' שם"
            s0 = txt_unamb.index("וכתוס'")
            exp_unamb, _opts, _kind = rtr.resolve_geresh_token(
                txt_unamb, s0, s0 + len("וכתוס'"), "וכתוס'", learning_path=isolated_lp
            )
            self.assertEqual(exp_unamb, "וכתוספות")

            txt_irreg = "זהו הבחי' העליונה"
            s1 = txt_irreg.index("הבחי'")
            exp_irreg, _opts1, _kind1 = rtr.resolve_geresh_token(
                txt_irreg, s1, s1 + len("הבחי'"), "הבחי'", learning_path=isolated_lp
            )
            self.assertEqual(exp_irreg, "הבחינה")

            # Proclitics on הבחי' must preserve הבחינה (never fall back to שהבחינת)
            txt_she = "כיון שהבחי' הזאת"
            s_she = txt_she.index("שהבחי'")
            exp_she, _opts_she, _kind_she = rtr.resolve_geresh_token(
                txt_she, s_she, s_she + len("שהבחי'"), "שהבחי'", learning_path=isolated_lp
            )
            self.assertEqual(exp_she, "שהבחינה")

            # ובר' must remain polysemous ["וברבי", "ובן רב"] (never fall through to ר' -> וברבי deterministically)
            txt_ubar = "איתא ובר' אמי"
            s_ubar = txt_ubar.index("ובר'")
            exp_ubar, opts_ubar, kind_ubar = rtr.resolve_geresh_token(
                txt_ubar, s_ubar, s_ubar + len("ובר'"), "ובר'", learning_path=isolated_lp
            )
            self.assertIsNone(exp_ubar)
            self.assertEqual(opts_ubar, ["וברבי", "ובן רב"])
            self.assertEqual(kind_ubar, "polysemous_geresh")

            # Prefixed פ' heuristic fallback must recognize לפ' שני -> לפרק
            txt_pe = "עיין לפ' שני"
            s_pe = txt_pe.index("לפ'")
            fb_pe = rtr._heuristic_fallback_polysemous(
                "לפ'", txt_pe, s_pe, s_pe + len("לפ'"), ["לפרשת", "לפרשה", "לפרק"], learning_path=isolated_lp
            )
            self.assertEqual(fb_pe, "לפרק")

            txt_pirshi = 'כמו שכתב לפירש"י שם'
            s2 = txt_pirshi.index('לפירש"י')
            exp_pirshi, _opts2, _kind2 = rtr.resolve_gershayim_token(txt_pirshi, s2, s2 + len('לפירש"י'), 'לפירש"י')
            self.assertEqual(exp_pirshi, 'לפירוש רש"י (רבי שלמה יצחקי)')

            # Bare ס' remains protected from over-expansion (could be numeral 60)
            txt_samech = "דף ס' עמוד א"
            s3 = txt_samech.index("ס'")
            exp_s, opts_s, _kind_s = rtr.resolve_geresh_token(
                txt_samech, s3, s3 + len("ס'"), "ס'", learning_path=isolated_lp
            )
            self.assertIsNone(exp_s)
            self.assertIsNone(opts_s)

    def test_editorial_sync_and_merge_intro_token_parity(self) -> None:
        for tok in ("כתיב", "דכתיב", "וכדכתיב", 'כמ"ש', 'וכמ"ש', 'שמ"ש', "שנאמר", "ושנאמר", "במדרש", "כבמדרש", "כגמ'"):
            self.assertTrue(is_leading_intro_token(tok), msg=f"Expected introducer: {tok}")
            self.assertEqual(is_leading_intro_token(tok), mec.is_leading_intro_token(tok))
        for non_intro in ("בראשית", "כשם", "שמים"):
            self.assertFalse(is_leading_intro_token(non_intro))

    def test_extract_vague_refs_dangling_end_protects_content_words(self) -> None:
        for dangling in ("ואמר", "שאמר", "לאמר", "ולא", "שלא", "ואת", "ודוק", "ולכך", "ורבי"):
            self.assertTrue(evr._is_dangling_end_token(dangling), msg=f"Expected dangling: {dangling}")
        # Content words that start with a proclitic + 2-3 letter stem must NEVER be stripped
        for content in ("מאמר", "שמן", "לבן", "המן", "שאל", "בכי", "כלא", "מלא", "שאת", "בדוק"):
            self.assertFalse(evr._is_dangling_end_token(content), msg=f"Must not strip content word: {content}")

    def test_citation_highlighter_and_nikud_quote_cue_proclitics(self) -> None:
        for stop in ("וכאשר", "מהם", "מפני", "ולא", "וכתיב", "שנאמר"):
            self.assertTrue(ch._is_stop_word(stop), msg=f"Expected stop word: {stop}")
        # Content words must NEVER be misclassified as stopwords, dangling tails, or leading meta
        for content in ("שמן", "המן", "מלא", "בעל", "שאל", "שדי", "שאת", "בכי", "מאמר", "לעד"):
            self.assertFalse(ch._is_stop_word(content), msg=f"False stop word: {content}")
            self.assertFalse(ch._is_trailing_dangling(content), msg=f"False trailing dangling: {content}")
            self.assertFalse(ch._is_leading_meta(content), msg=f"False leading meta: {content}")
        self.assertTrue(matches_with_proclitics("וכדכתיב", rnh._QUOTE_CUE_PREV))
        self.assertTrue(matches_with_proclitics('וכמ"ש', rnh._QUOTE_CUE_PREV))


class TestAdaptiveLearningAndPostMergeLoops(unittest.TestCase):
    def tearDown(self) -> None:
        clear_learning_store_cache()

    def test_rt_external_expounder_and_paraphrase_learning_pipelines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            lp = tdir / "pipeline_learning.json"
            shards = tdir / "maamarim"
            shards.mkdir()
            raw_m1 = "איתא בגמ' שבת דף כא"
            raw_m2 = "כדאיתא בגמ' שבת פרק ב"
            (shards / "m1.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "m1",
                        "segments": [{"seg_index": 1, "source_raw": raw_m1}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (shards / "m2.json").write_text(
                json.dumps(
                    {
                        "maamar_id": "m2",
                        "segments": [{"seg_index": 1, "source_raw": raw_m2}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rt_ov = tdir / "rt_overrides.json"
            rt_ov.write_text(
                json.dumps(
                    {
                        "overrides": {
                            f"m1:1:{raw_m1.index(chr(0x5D1) + chr(0x5D2) + chr(0x5DE) + chr(0x27))}:בגמ'": "בגמרא",
                            f"m2:1:{raw_m2.index(chr(0x5D1) + chr(0x5D2) + chr(0x5DE) + chr(0x27))}:בגמ'": "בגמרא",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            def _populate(store: AdaptiveLearningStore) -> None:
                # 1) rashei_tevos pipeline (explicit feedback + override sync)
                sync_rt_overrides_to_learning(rt_ov, shards, store, run_id="rt_sync_1")
                store.record_rt_context_feedback(
                    "rt_fb_1",
                    [
                        RTContextFeedback(
                            abbr="פ'",
                            prev_tok="איתא",
                            next_tok="ויצא",
                            expanded_he="פרשת",
                            maamar_id="m1",
                        ),
                        RTContextFeedback(
                            abbr="פ'",
                            prev_tok="כתיב",
                            next_tok="ויצא",
                            expanded_he="פרשת",
                            maamar_id="m2",
                        ),
                    ],
                )
                # 2) external_sources pipeline (typed Pydantic v2 models)
                store.record_external_resolution_feedback(
                    "ext_1",
                    [
                        ExternalResolutionFeedback(
                            display_ref_he="אבני נזר או״ח סי׳ לד",
                            sefaria_ref="JewishBooks:Avnei_Nezer_OC_34",
                            source_provider="jewishbooks",
                            category="chassidus_acharonim",
                            accepted=True,
                            maamar_id="m1",
                        ),
                        ExternalResolutionFeedback(
                            display_ref_he="אבני נזר או״ח סי׳ לד",
                            sefaria_ref="JewishBooks:Avnei_Nezer_OC_34",
                            source_provider="jewishbooks",
                            category="chassidus_acharonim",
                            accepted=True,
                            maamar_id="m2",
                        ),
                    ],
                )
                # 3) expounder pipeline (typed Pydantic v2 models)
                store.record_expounder_feedback(
                    "exp_1",
                    [
                        ExpounderFeedback(
                            base_ref="Genesis 1:1",
                            cand_ref="Rashi on Genesis 1:1:99",
                            accepted=False,
                            maamar_id="m1",
                        )
                    ],
                )
                # 4) paraphrase redirect + unattributed precision + homonymous prior
                store.record_paraphrase_redirect(
                    "כל ישראל יש להם חלק", "Mishnah Sanhedrin 10:1", source_id="m1", run_id="c1"
                )
                store.record_paraphrase_redirect(
                    "כל ישראל יש להם חלק", "Mishnah Sanhedrin 10:1", source_id="m2", run_id="c1"
                )
                store.record_work_unattributed_outcome("sefat_emet", accepted=True, source_id="m1", run_id="c1")
                store.record_homonymous_title_prior(
                    "זוהר", "kabbalah", preferred_work_id="zohar", accepted=True, source_id="m1", run_id="c1"
                )
                store.record_homonymous_title_prior(
                    "זוהר", "kabbalah", preferred_work_id="zohar", accepted=True, source_id="m2", run_id="c1"
                )

            AdaptiveLearningStore.locked_update(lp, _populate)

            # Cached loader reads persisted state and invalidates on mtime/content change
            cached = get_cached_learning_store(lp)
            self.assertEqual(cached.lookup_rt_context_prior("פ'", next_tok="ויצא"), "פרשת")
            self.assertEqual(cached.lookup_rt_context_prior("בגמ'", next_tok="שבת"), "בגמרא")
            ext_hit = cached.lookup_learned_external_resolution("אבני נזר או״ח סי׳ לד")
            self.assertIsNotNone(ext_hit)
            self.assertEqual(ext_hit.sefaria_ref if ext_hit else None, "JewishBooks:Avnei_Nezer_OC_34")
            self.assertTrue(cached.is_rejected_expounder("Genesis 1:1", "Rashi on Genesis 1:1:99"))
            self.assertEqual(cached.lookup_paraphrase_redirect("כל ישראל יש להם חלק"), "Mishnah Sanhedrin 10:1")
            prior = cached.get_homonymous_title_prior("זוהר", "kabbalah")
            self.assertEqual((prior or {}).get("preferred_work_id"), "zohar")

            # Mutate file on disk (bump mtime explicitly) and verify cache invalidates
            AdaptiveLearningStore.locked_update(
                lp,
                lambda st: st.record_expounder_feedback(
                    "exp_2",
                    [ExpounderFeedback(base_ref="Genesis 1:2", cand_ref="BadRef 1:1", accepted=False, maamar_id="m2")],
                ),
            )
            st_info = lp.stat()
            os.utime(lp, (st_info.st_atime + 2, st_info.st_mtime + 2))
            reloaded = get_cached_learning_store(lp)
            self.assertTrue(reloaded.is_rejected_expounder("Genesis 1:2", "BadRef 1:1"))

    def test_audit_corpus_health_reports_learning_channel_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            shards = tdir / "maamarim"
            shards.mkdir()
            lp = tdir / "pipeline_learning.json"
            AdaptiveLearningStore.locked_update(
                lp,
                lambda st: [st.record_channel_metric("parallel", "dense", outcome="accepted") for _ in range(10)],
            )
            report = ach.run_corpus_health_audit(
                shards_dir=shards,
                sqlite_path=tdir / "missing.sqlite",
                cache_dir=tdir / "cache",
                nakdan_dir=tdir / "nakdan",
                learning_path=lp,
                write=False,
            )
            self.assertIn("learning_channel_drift", report)
            self.assertIsInstance(report["learning_channel_drift"]["alerts"], list)

    def test_enrich_corpus_post_import_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            data_dir = tdir / "data"
            shards_dir = data_dir / "maamarim" / "miketz"
            shards_dir.mkdir(parents=True)
            shard_p = shards_dir / "miketz-5671-01.json"
            orig_txt = json.dumps(
                {
                    "maamar_id": "miketz-5671-01",
                    "section_id": "miketz",
                    "segments": [{"seg_index": 1, "source_raw": "תוכן המאמר"}],
                    "citations": [],
                    "parallels": [],
                },
                ensure_ascii=False,
            )
            shard_p.write_text(orig_txt, encoding="utf-8")
            lp = tdir / "learning.json"
            qmem = tdir / "qmem.json"
            with mock.patch.object(ecpi.bdc, "main", return_value=0):
                summary = ecpi.enrich_all_existing_works(
                    dry_run=True,
                    shards_dir=data_dir / "maamarim",
                    data_dir=data_dir,
                    sqlite_path=tdir / "missing.sqlite",
                    citation_graph_path=tdir / "graph.sqlite",
                    quote_memory_path=qmem,
                    learning_path=lp,
                )
            self.assertTrue(summary["dry_run"])
            self.assertFalse(lp.exists())
            self.assertFalse(qmem.exists())
            self.assertEqual(shard_p.read_text(encoding="utf-8"), orig_txt)

    def test_load_nikud_rule_excluded_stems_reads_real_rules_and_fails_loudly_on_corrupt(self) -> None:
        stems = load_nikud_rule_excluded_stems(ROOT / "local_db" / "rabbinic_nikud_rules.json")
        self.assertGreater(len(stems), 5)
        self.assertEqual(stems, ecpi._load_nikud_excluded_stems(ROOT / "local_db" / "rabbinic_nikud_rules.json"))
        with tempfile.TemporaryDirectory() as td:
            corrupt = Path(td) / "corrupt_rules.json"
            corrupt.write_text("{not valid json", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_nikud_rule_excluded_stems(corrupt)
            bad_schema = Path(td) / "missing_rules.json"
            bad_schema.write_text(json.dumps({"schema_version": "1.0.0"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_nikud_rule_excluded_stems(bad_schema)
            # extract_run_maamar_ids supports both list and dict deterministic_packets.json
            run_d = Path(td) / "rdict"
            run_d.mkdir()
            (run_d / "deterministic_packets.json").write_text(
                json.dumps({"packets": [{"maamar_id": "miketz-5671-01"}]}), encoding="utf-8"
            )
            self.assertEqual(extract_run_maamar_ids(run_d), {"miketz-5671-01"})

    def test_dynamic_learning_of_irregular_geresh_exceptions_suppressions_and_proclitic_priors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / "rt_learning.json"

            def _train(store: AdaptiveLearningStore) -> None:
                # 1) Dynamically learn a brand-new irregular geresh exception (העני' -> הענין)
                store.record_rt_context_feedback(
                    "rt_dyn_1",
                    [
                        RTContextFeedback(maamar_id="m1", abbr="העני'", expanded_he="הענין", allow_proclitics=True),
                        RTContextFeedback(maamar_id="m2", abbr="העני'", expanded_he="הענין", allow_proclitics=True),
                        # 2) Dynamically learn a contextual prior on prefixed בפ' תשיעי -> בפרק (generalizes to לפ')
                        RTContextFeedback(maamar_id="m1", abbr="בפ'", next_tok="תשיעי", expanded_he="בפרק"),
                        RTContextFeedback(maamar_id="m2", abbr="פ'", next_tok="תשיעי", expanded_he="פרק"),
                        # 3) Dynamically suppress a non-abbreviation geresh token across 2 maamarim
                        RTContextFeedback(maamar_id="m1", abbr="כח'", expanded_he="", accepted=False),
                        RTContextFeedback(maamar_id="m2", abbr="כח'", expanded_he="", accepted=False),
                        # 4) Conflicting monosemous geresh expansions must permanently revoke (never re-promote)
                        RTContextFeedback(maamar_id="m1", abbr="מדר'", next_tok="רבה", expanded_he="מדרש"),
                        RTContextFeedback(maamar_id="m2", abbr="מדר'", next_tok="אחר", expanded_he="מדרגת"),
                        # 5) Polysemous geresh `בפ'` (even with 2 consistent accepts) must NEVER promote as monosemous
                        RTContextFeedback(maamar_id="m1", abbr="בפ'", next_tok="ראשון", expanded_he="בפרק"),
                        RTContextFeedback(maamar_id="m2", abbr="בפ'", next_tok="שני", expanded_he="בפרק"),
                        # 6) Learned context-gated geresh rule must block fallthrough when left_ctx is absent
                        RTContextFeedback(
                            maamar_id="m1",
                            abbr="תוס'",
                            expanded_he="תוספות מיוחד",
                            allow_proclitics=False,
                            left_ctx_required=("רש״י",),
                        ),
                        RTContextFeedback(
                            maamar_id="m2",
                            abbr="תוס'",
                            expanded_he="תוספות מיוחד",
                            allow_proclitics=False,
                            left_ctx_required=("רש״י",),
                        ),
                        # 7) Short base acronyms (`ב"ה`, `כמ"ש`) must never be stripped into invalid keys
                        RTContextFeedback(maamar_id="m1", abbr='ב"ה', next_tok="שמו", expanded_he="ברוך הוא"),
                        RTContextFeedback(maamar_id="m2", abbr='ב"ה', next_tok="שמו", expanded_he="ברוך הוא"),
                    ],
                )

            AdaptiveLearningStore.locked_update(lp, _train)

            # Brand-new irregular geresh resolves both exact and with unseen proclitics (`שהעני'`)
            txt_exact = "וזהו העני' כולו"
            s0 = txt_exact.index("העני'")
            exp0, _o0, k0 = rtr.resolve_geresh_token(txt_exact, s0, s0 + len("העני'"), "העני'", learning_path=lp)
            self.assertEqual(exp0, "הענין")
            self.assertEqual(k0, "deterministic_geresh_exception")

            txt_proc = "כיון שהעני' עמוק"
            s1 = txt_proc.index("שהעני'")
            exp1, _o1, _k1 = rtr.resolve_geresh_token(txt_proc, s1, s1 + len("שהעני'"), "שהעני'", learning_path=lp)
            self.assertEqual(exp1, "שהענין")

            # Unseen proclitic `לפ' תשיעי` resolves via proclitic-generalized learned prior -> `לפרק`
            txt_pe = "עיין לפ' תשיעי"
            s2 = txt_pe.index("לפ'")
            chosen_pe = rtr._heuristic_fallback_polysemous(
                "לפ'", txt_pe, s2, s2 + len("לפ'"), ["לפרשת", "לפרשה", "לפרק"], learning_path=lp
            )
            self.assertEqual(chosen_pe, "לפרק")
            extracted = rtr.extract_rashei_tevos(txt_pe, contextual_overrides={}, learning_path=lp)
            self.assertEqual([e["expanded_he"] for e in extracted], ["לפרק"])

            # Dynamically suppressed geresh token is skipped
            self.assertTrue(rtr.is_suppressed_geresh("ס'", learning_path=lp))
            self.assertTrue(rtr.is_suppressed_geresh("כח'", learning_path=lp))
            txt_sup = "בגימטריא כח' הנה"
            s3 = txt_sup.index("כח'")
            exp3, o3, k3 = rtr.resolve_geresh_token(txt_sup, s3, s3 + len("כח'"), "כח'", learning_path=lp)
            self.assertIsNone(exp3)
            self.assertIsNone(o3)
            self.assertEqual(k3, "skip_suppressed_geresh")

            # Polysemous `בפ'` and conflicting `מדר'` did NOT promote into learned_geresh_exceptions
            st_loaded = get_cached_learning_store(lp)
            learned_exc = st_loaded.get_learned_geresh_exceptions()
            self.assertNotIn("בפ'", learned_exc)
            self.assertNotIn("פ'", learned_exc)
            self.assertNotIn("מדר'", learned_exc)
            # Short acronym `ב"ה` must NOT create mutilated `'"ה'` key in learned_rt_context_priors
            prior_keys = set(st_loaded.get_active_payloads("rashei_tevos", "learned_rt_context_priors").keys())
            self.assertFalse(any(':"ה:' in k for k in prior_keys), msg=f"Mutilated key found: {prior_keys}")
            # Learned context-gated `תוס'` blocks fallthrough to GERESH_UNAMBIGUOUS when left_ctx is absent
            txt_ctx_miss = "בדברי תוס' שם"
            s_cm = txt_ctx_miss.index("תוס'")
            exp_cm, _o_cm, k_cm = rtr.resolve_geresh_token(
                txt_ctx_miss, s_cm, s_cm + len("תוס'"), "תוס'", learning_path=lp
            )
            self.assertIsNone(exp_cm)
            self.assertEqual(k_cm, "skip_non_abbr_geresh")

    def test_temporal_selfref_resolver_imports_editorial_sync(self) -> None:
        self.assertTrue(callable(tsr.sync_shard_editorial))


if __name__ == "__main__":
    unittest.main()
