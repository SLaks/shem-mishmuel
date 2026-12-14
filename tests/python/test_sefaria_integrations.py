#!/usr/bin/env python3
"""Offline unit tests for Sefaria HF models, Linker/v3/Name APIs, BERURIA MLM, and Patot chunking."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_zone_matcher as czm  # noqa: E402
import detect_typos as dt  # noqa: E402
import rashei_tevos_resolver as rtr  # noqa: E402
import repair_rashei_tevos as rrt  # noqa: E402
import sefaria_nlp as snlp  # noqa: E402
import semantic_embeddings as se  # noqa: E402
from smlib import net as smnet  # noqa: E402
from smlib import obligation_ledger as ol  # noqa: E402
from smlib import sefaria_client as sc  # noqa: E402


class _FakeTorchMod:
    @staticmethod
    def no_grad():
        class _Ctx:
            def __enter__(self):
                return None

            def __exit__(self, *_a):
                return False

        return _Ctx()

    @staticmethod
    def set_num_threads(_n: int) -> None:
        return None

    @staticmethod
    def log_softmax(logits, dim: int = -1):
        import math

        _ = dim
        out = []
        for batch_seq in logits:
            seq_out = []
            for row in batch_seq:
                mx = max(row)
                lse = mx + math.log(sum(math.exp(x - mx) for x in row))
                seq_out.append([x - lse for x in row])
            out.append(seq_out)
        return out


class _FakeEnc(dict):
    def __init__(self, data: dict[str, list[list[int]]], word_ids_list: list[int | None]) -> None:
        super().__init__(data)
        self._word_ids = word_ids_list

    def word_ids(self, batch_index: int = 0) -> list[int | None]:
        _ = batch_index
        return list(self._word_ids)


class _FakeSiameseTokenizer:
    def __call__(self, words, is_split_into_words: bool = True, **_kw):
        _ = is_split_into_words
        wlist = list(words) if isinstance(words, list) else str(words).split()
        ids = [abs(hash(w)) % 1000 for w in wlist]
        self._last_words = wlist
        return _FakeEnc({"input_ids": [ids]}, list(range(len(wlist))))


class _FakeSiameseModel:
    """Produces deterministic hidden states separating halachic vs messianic contexts."""

    def __init__(self, tok: _FakeSiameseTokenizer) -> None:
        self._tok = tok

    def __call__(self, **_kw):
        words = getattr(self._tok, "_last_words", [])
        joined = " ".join(words)
        is_messianic = ("מלכות" in joined) or ("דוד" in joined)
        is_halachic = ("עיברו" in joined) or ("דין" in joined)
        vecs = []
        for _w in words:
            if is_messianic and not is_halachic:
                vecs.append([1.0, 0.0, 0.0])
            elif is_halachic:
                vecs.append([0.0, 1.0, 0.0])
            else:
                vecs.append([0.2, 0.2, 0.9])
        return SimpleNamespace(last_hidden_state=[vecs])


class TestBeRTevotIntegration(unittest.TestCase):
    def test_rank_options_and_proclitic_safe_unknown_suggestions(self) -> None:
        tok = _FakeSiameseTokenizer()
        mdl = _FakeSiameseModel(tok)
        lex = {
            'תקה"ז': ["תיקוני הזוהר", "תיקון הזוהר"],
            'עוה"ז': ["העולם הזה"],
        }
        ranker = snlp.BeRTevotRanker(tokenizer=tok, model=mdl, lexicon=lex)

        halachic_ctx = 'עיברו ב"ד את החודש בזמנו'
        pos_h = halachic_ctx.index('ב"ד')
        with mock.patch.dict(sys.modules, {"torch": _FakeTorchMod}):
            ranked_h = ranker.rank_options(halachic_ctx, pos_h, pos_h + 3, ["בית דוד", "בית דין", "בן דוד"])
            self.assertEqual(ranked_h[0][0], "בית דין")
            chosen = ranker.choose_best('ב"ד', halachic_ctx, pos_h, pos_h + 3, ["בית דוד", "בית דין"])
            self.assertEqual(chosen, "בית דין")

            messianic_ctx = 'התחלקות מלכות ב"ד לעתיד לבוא'
            pos_m = messianic_ctx.index('ב"ד')
            ranked_m = ranker.rank_options(messianic_ctx, pos_m, pos_m + 3, ["בית דוד", "בית דין"])
            self.assertEqual(ranked_m[0][0], "בית דוד")

            # Resolver callback overrides heuristic fallback cleanly
            extracted = rtr.extract_rashei_tevos(
                messianic_ctx,
                maamar_id="test-m",
                seg_index=1,
                contextual_overrides={},
                poly_ranker=ranker.choose_best,
            )
            bd = next(it for it in extracted if it["abbr"] == 'ב"ד')
            self.assertEqual(bd["expanded_he"], "בית דוד")

            # Unknown acronym proclitic stripping & safe reattachment
            unk_ctx = 'ומבואר ובתקה"ז פרק א'
            pos_u = unk_ctx.index('ובתקה"ז')
            sugg = ranker.suggest_unknown_acronym('ובתקה"ז', unk_ctx, pos_u, pos_u + 7, top_k=3)
            self.assertTrue(any(s == "ובתיקוני הזוהר" for s, _ in sugg), msg=sugg)

            # Corrupt double-ה attachment (`העולם הזה` with `ה`) must be blocked
            bad_ctx = 'האדם חי העוה"ז'
            sugg_bad = ranker.suggest_unknown_acronym('העוה"ז', bad_ctx, 9, 15)
            self.assertEqual(sugg_bad, [])

            # Batch enrichment attaches bertevot_top and bertevot_margin
            enriched = rrt._enrich_item_with_bertevot(
                {"item_id": "rt_0001", "abbr": 'ב"ד', "allowed_options": ["בית דוד", "בית דין"]},
                halachic_ctx,
                pos_h,
                pos_h + 3,
                ranker,
            )
            self.assertEqual(enriched.get("bertevot_top"), "בית דין")
            self.assertGreater(enriched.get("bertevot_margin", 0.0), 0.1)


class _FakeNERTok:
    def __call__(self, words, is_split_into_words: bool = True, **_kw):
        _ = is_split_into_words
        wlist = list(words)
        self._words = wlist
        return _FakeEnc({"input_ids": [[i + 1 for i in range(len(wlist))]]}, list(range(len(wlist))))


class _FakeNERModel:
    def __init__(self, tok: _FakeNERTok, id2label: dict[int, str], tag_by_word: dict[str, int]) -> None:
        self._tok = tok
        self._tag_by_word = tag_by_word
        self.config = SimpleNamespace(id2label=id2label)

    def __call__(self, **_kw):
        rows = []
        n_cls = len(self.config.id2label)
        for w in self._tok._words:
            clean_w = w.strip(",.;:!?()[]")
            cls_idx = self._tag_by_word.get(w, self._tag_by_word.get(clean_w, 0))
            row = [0.0] * n_cls
            row[cls_idx] = 8.0
            rows.append(row)
        return SimpleNamespace(logits=[rows])


class TestLinkerNERAndObligations(unittest.TestCase):
    def test_maqaf_safe_hebrew_and_english_bio_spans_and_layer_d(self) -> None:
        raw = 'ועיין בדברי־הרמב"ם בהלכות שבת פ"א, וכ"כ האלשיך הקדוש.'
        ner_tok = _FakeNERTok()
        he_id2label = {0: "O", 1: "B-מקור", 2: "I-מקור", 3: "B-בן-אדם", 4: "I-בן-אדם"}
        he_tags = {'הרמב"ם': 1, "בהלכות": 2, "שבת": 2, 'פ"א': 2, "האלשיך": 3, "הקדוש": 4}
        ner_mdl = _FakeNERModel(ner_tok, he_id2label, he_tags)

        sub_tok = _FakeNERTok()
        sub_id2label = {0: "O", 1: "B-Title", 2: "I-Title", 3: "B-Section", 4: "I-Section"}
        sub_tags = {'הרמב"ם': 1, "בהלכות": 2, "שבת": 2, 'פ"א': 3}
        sub_mdl = _FakeNERModel(sub_tok, sub_id2label, sub_tags)

        ner = snlp.SefariaLinkerNER(
            ner_tokenizer=ner_tok,
            ner_model=ner_mdl,
            subref_tokenizer=sub_tok,
            subref_model=sub_mdl,
        )
        with mock.patch.dict(sys.modules, {"torch": _FakeTorchMod}):
            spans = ner.detect_spans(raw)
        self.assertEqual(len(spans), 2)
        cit_sp, per_sp = spans[0], spans[1]
        self.assertEqual(cit_sp.label, "Cit")
        self.assertEqual(raw[cit_sp.char_start : cit_sp.char_end], cit_sp.surface_he)
        self.assertIn('הרמב"ם', cit_sp.work_he)
        self.assertIn('פ"א', cit_sp.locator_he)
        self.assertEqual(per_sp.label, "Per")
        self.assertEqual(per_sp.surface_he, "האלשיך הקדוש")

        # Also test English BIO labels (`B-Cit` / `I-Cit`) and Layer D in obligation_ledger
        en_mdl = _FakeNERModel(ner_tok, {0: "O", 1: "B-Cit", 2: "I-Cit"}, {"פנים": 1, "יפות": 2, 'פ"ב': 2})
        ner_en = snlp.SefariaLinkerNER(ner_tokenizer=ner_tok, ner_model=en_mdl)
        raw2 = 'כמו שכתב בספר פנים יפות פ"ב ודוק, וכתוב בתקה"ז דף כ.'
        with mock.patch.dict(sys.modules, {"torch": _FakeTorchMod}):
            spans2 = ner_en.detect_spans(raw2)
        self.assertEqual(len(spans2), 1)
        self.assertEqual(spans2[0].label, "Cit")
        self.assertEqual(spans2[0].work_he, "פנים יפות")

        from smlib.adaptive_learning import AdaptiveLearningStore
        from smlib.io import open_readonly_or_empty_sqlite

        with tempfile.TemporaryDirectory() as _td, open_readonly_or_empty_sqlite(":memory:") as _con:
            seg = {"seg_index": 1, "source_raw": raw2, "rashei_tevos": [], "glosses_he": []}
            obs = ol.extract_segment_obligations(
                seg,
                alias_lookup={},
                store=AdaptiveLearningStore.load(Path(_td) / "lrn.json"),
                sqlite_cur=_con.cursor(),
                non_source_aliases=set(),
                ner_spans=[sp.to_dict() for sp in spans2],
            )
        ner_obs = [o for o in obs if o["channel"] == "linker_ner_cit"]
        self.assertEqual(len(ner_obs), 1)
        self.assertEqual(ner_obs[0]["tier"], "tier1")
        self.assertEqual(ner_obs[0]["locator_he"], 'פ"ב')

        # Zone matcher accepts optional ner_spans
        zones = czm.partition_citation_zones(raw, ner_spans=[sp.to_dict() for sp in spans])
        self.assertTrue(any(z["cue_kind"] == "rambam" for z in zones))


class TestBeruriaMultiSubtokenMLM(unittest.TestCase):
    def test_beruria_default_and_multi_subtoken_pll(self) -> None:
        self.assertEqual(dt.DEFAULT_CONFIG.mlm_model_id, "Sefaria/BERURIA")
        self.assertGreaterEqual(dt.DEFAULT_CONFIG.mlm_max_length, 1024)

        sub_map = {
            "בהשתלשלית": [10, 21],
            "בהשתלשלות": [10, 22],
            "העליונה": [30],
            "ענין": [31],
            "[MASK]": [1],
        }

        class _FakeBpeTok:
            mask_token = "[MASK]"
            mask_token_id = 1
            unk_token_id = 999

            def convert_tokens_to_ids(self, tok: str) -> int:
                # Multi-subtoken words are NOT single-vocab tokens -> returns unk_id
                if tok in ("בהשתלשלית", "בהשתלשלות"):
                    return 999
                return sub_map.get(tok, [0])[0]

            def encode(self, word: str, add_special_tokens: bool = False) -> list[int]:
                _ = add_special_tokens
                return list(sub_map.get(word, [999]))

            def __call__(self, text: str, **_kw):
                ids: list[int] = []
                for w in text.split():
                    ids.extend(sub_map.get(w, [0]))
                return {"input_ids": [ids]}

        class _FakeBpeModel:
            def __call__(self, input_ids=None, **_kw):
                assert input_ids is not None
                seq = []
                mask_seen = 0
                for tid in input_ids[0]:
                    row = [0.0] * 40
                    if tid == 1:
                        if mask_seen == 0:
                            row[10] = 3.0
                        elif mask_seen == 1:
                            row[22] = 6.5
                            row[21] = 0.0
                        mask_seen += 1
                    seq.append(row)
                return SimpleNamespace(logits=[seq])

        with mock.patch.dict(sys.modules, {"torch": _FakeTorchMod}):
            hits = dt.score_mlm_logodds_for_segment(
                ["ענין", "בהשתלשלית", "העליונה"],
                {"בהשתלשלות": 120},
                {},
                _FakeBpeTok(),
                _FakeBpeModel(),
            )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["original_he"], "בהשתלשלית")
        self.assertEqual(hits[0]["neighbor"], "בהשתלשלות")
        self.assertGreaterEqual(hits[0]["log_odds"], 6.0)


class TestSefariaClientV3NameAndFindRefs(unittest.TestCase):
    def test_v3_texts_name_and_async_find_refs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            v3_zohar_bad = {
                "ref": "Tikkunei Zohar 1a",
                "indexTitle": "Tikkunei Zohar",
                "heRef": "תיקוני זוהר א.",
                "versions": [{"language": "he", "text": ["פתח אליהו"], "license": "Public Domain"}],
            }
            v3_gen_ok = {
                "ref": "Genesis 1:1",
                "indexTitle": "Genesis",
                "heRef": "בראשית א׳:א׳",
                "versions": [
                    {"language": "en", "text": "In the beginning"},
                    {"language": "he", "text": "בְּרֵאשִׁית בָּרָא אֱלֹהִים", "versionTitle": "Mamre"},
                ],
            }
            name_ok = {
                "completion_objects": [
                    {"title": "Genesis", "heTitle": "בראשית", "key": "Genesis", "type": "Index", "is_primary": True}
                ]
            }
            async_pending = {"ready": False, "state": "PENDING"}
            async_done = {
                "ready": True,
                "state": "SUCCESS",
                "result": {
                    "body": {
                        "results": [
                            {
                                "startChar": 0,
                                "endChar": 11,
                                "text": "בראשית א:א",
                                "refs": ["Genesis 1:1"],
                                "linkFailed": False,
                            }
                        ]
                    }
                },
            }

            v3_en_only = {
                "ref": "Berakhot 2a:1",
                "indexTitle": "Berakhot",
                "heRef": "ברכות ב.",
                "versions": [{"language": "en", "direction": "ltr", "text": "From when do we recite"}],
            }

            get_queue = [
                smnet.HttpResult(200, v3_gen_ok, False, "", "u1"),
                smnet.HttpResult(200, v3_zohar_bad, False, "", "u2"),
                smnet.HttpResult(200, v3_en_only, False, "", "u_en"),
                smnet.HttpResult(503, None, True, "HTTP 503", "u3"),
                smnet.HttpResult(200, name_ok, False, "", "u4"),
                smnet.HttpResult(200, async_pending, False, "", "u5"),
                smnet.HttpResult(200, async_done, False, "", "u6"),
            ]
            seen_get_urls: list[str] = []

            def fake_get(url: str) -> smnet.HttpResult:
                seen_get_urls.append(url)
                return get_queue.pop(0)

            def fake_post(url: str, _payload: dict) -> smnet.HttpResult:
                self.assertIn("/find-refs", url)
                return smnet.HttpResult(202, {"task_id": "job-42"}, False, "", url)

            cl = sc.SefariaClient(cache_dir, api_version="v3", http_get=fake_get, http_post=fake_post)
            p = cl.get_text("Genesis 1:1")
            self.assertIsNotNone(p)
            assert p is not None
            self.assertIn("/v3/texts/Genesis_1:1", seen_get_urls[0])
            self.assertEqual(p.version_title, "Mamre")
            self.assertIn("בְּרֵאשִׁית", p.he_text)

            # Served from v3 cache on second call
            r2 = cl.get_text_result("Genesis 1:1")
            self.assertTrue(r2.from_cache)

            # Zohar fallback to Tikkunei Zohar rejected by verify_title_match
            self.assertIsNone(cl.get_text("Zohar 2:85a"))

            # English-only v3 payload must NOT be accepted as Hebrew text
            en_res = cl.get_text_result("Berakhot 2a:1")
            self.assertIsNone(en_res.payload)
            self.assertEqual(en_res.reason, "empty_he")

            # Transient 503 on /api/name/ is NOT negative-cached, so retry succeeds
            self.assertEqual(cl.resolve_name("בראשית"), [])
            names = cl.resolve_name("בראשית")
            self.assertEqual(len(names), 1)
            self.assertEqual(names[0].title, "Genesis")

            # Async find-refs polls until SUCCESS and caches
            spans = cl.find_refs("בראשית א:א פתח אליהו", sleep_fn=lambda _s: None)
            self.assertIsNotNone(spans)
            assert spans is not None
            self.assertEqual(len(spans), 1)
            self.assertEqual(spans[0].refs, ("Genesis 1:1",))
            spans_cached = cl.find_refs("בראשית א:א פתח אליהו", sleep_fn=lambda _s: None)
            self.assertEqual(spans_cached, spans)


class TestPatotChunkingAndNeoDictaBERT(unittest.TestCase):
    def test_discourse_boundary_chunking_and_section_grouping(self) -> None:
        self.assertEqual(se.MODEL_PROFILES["ein-mishpat-ai-1.7b"]["chunk_stride"], 240)
        nd_cfg = se.config_for_profile("neodictabert-bilingual-embed")
        self.assertEqual(nd_cfg.embed_dim, 768)
        self.assertEqual(nd_cfg.max_seq_length, 1024)

        # Build passage with parenthetical locator and explicit sentence/discourse break inside snap zone
        part1 = " ".join(["מלה"] * 18) + ' (שבת כ"ג:).'
        part2 = "והנה " + " ".join(["דבר"] * 14) + "."
        part3 = "ויש להבין " + " ".join(["ענין"] * 16) + "."
        full = f"{part1} {part2} {part3}"
        chunks = se.split_sliding_word_chunks(full, window_words=28, stride_words=20)
        self.assertGreaterEqual(len(chunks), 2)
        # First chunk must snap cleanly at `.` rather than splitting inside `(שבת כ"ג:)`
        self.assertTrue(chunks[0].endswith('(שבת כ"ג:).'), msg=chunks[0])

        # Section-bounded grouping stops before bold header `<b>...</b>`
        con = sqlite3.connect(":memory:")
        try:
            con.execute("CREATE TABLE segments (sefaria_ref TEXT PRIMARY KEY, he_text TEXT)")
            con.execute(
                "INSERT INTO segments VALUES (?, ?)",
                ("Shem MiShmuel, Miketz 1:1", "דבר קצר ראשון"),
            )
            con.execute(
                "INSERT INTO segments VALUES (?, ?)",
                ("Shem MiShmuel, Miketz 1:2", '<b>שנת תרע"ב</b> פתיחת מאמר חדש לגמרי'),
            )
            grouped = se._group_section_bounded_passages(con, "Shem MiShmuel, Miketz 1:1", "דבר קצר ראשון")
            self.assertNotIn("תרע", grouped)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
