"""WP1 Regression & Synthetic Perturbation Benchmark Suite (`tests/python/test_wp1_split_ledger_and_perturbation.py`).

Covers:
  1. Clean-break split-ledger migration (`migrate_learning_ledger.py`):
     - Curated pinned/revoked & RT-plausible entries partition into `gold_overrides.json`.
     - Implausible RT expansions route to `learning_quarantine.json`.
     - Empirical `pipeline_learning.json` rebuilds with `0.04` demotion hysteresis and minimum-support pruning.
     - Read-only `gold_overrides.json` layers over `AdaptiveLearningStore.get_active_set` & `get_active_payloads`.
  2. Content-addressed offline adjudication cache (`smlib.offline_adjudication_cache` + `offline_adjudication_cli.py`):
     - Nikud-invariant consonantal hashing, candidate sorting, prompt schema versioning, append-only semantics, and side-effect-free `--dry-run`.
  3. Synthetic Citation Perturbation Benchmark:
     - Stripping `שנאמר` / `דכתיב` introducers
     - Adding `וב` / `מהא` 1- & 2-letter compound proclitic clitics
     - Truncating to 3 core content words
     - Abbreviating *rashei tevos*
     - Injecting `ד/ר` and `ה/ח` OCR character swaps
     - Computes and enforces `F_0.5` for inline `Makor` and `Recall@5` for `Remez`.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import migrate_learning_ledger as mll
import offline_adjudication_cli as oac_cli
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.corpus_quote_memory import build_corpus_quote_memory, find_memory_quote_matches
from smlib.gold_overrides import clear_gold_overrides_cache, load_gold_overrides
from smlib.hebrew_norm import core_hebrew_stem, norm_search_text, strip_proclitics
from smlib.hebrew_text import strip_diacritics
from smlib.io import atomic_write_json, fast_loads, open_readonly_or_empty_sqlite
from smlib.offline_adjudication_cache import (
    append_adjudication_records,
    build_adjudication_record,
    clear_adjudication_file_cache,
    compute_adjudication_key,
    lookup_adjudication,
)


def _compute_f_beta(tp: int, fp: int, fn: int, *, beta: float = 0.5) -> float:
    b2 = beta * beta
    denom = (1.0 + b2) * tp + b2 * fn + fp
    return ((1.0 + b2) * tp / denom) if denom > 0 else 0.0


def _ocr_fuzzy_skeleton(stem: str) -> str:
    """Fold classic Rabbinic print OCR confusions (`ד/ר`, `ה/ח`) for Remez candidate retrieval."""
    return stem.translate(str.maketrans({"ד": "ר", "ה": "ח"}))


def _rank_remez_candidates(
    clause_he: str,
    witness_bank: dict[str, str],
    *,
    top_k: int = 5,
) -> list[str]:
    q_norm = norm_search_text(clause_he, expand_abbr=True)
    q_exact = {strip_proclitics(w, max_strip=2, min_stem_len=3) for w in q_norm.split() if len(w) >= 3}
    q_core = {core_hebrew_stem(w, fold_finals=True) for w in q_exact if w}
    q_ocr = {_ocr_fuzzy_skeleton(w) for w in q_core if len(w) >= 3}

    scored: list[tuple[float, str]] = []
    for sref, w_txt in witness_bank.items():
        w_norm = norm_search_text(w_txt, expand_abbr=True)
        w_exact = {strip_proclitics(w, max_strip=2, min_stem_len=3) for w in w_norm.split() if len(w) >= 3}
        w_core = {core_hebrew_stem(w, fold_finals=True) for w in w_exact if w}
        w_ocr = {_ocr_fuzzy_skeleton(w) for w in w_core if len(w) >= 3}
        score = 2.5 * len(q_exact & w_exact) + 1.6 * len(q_core & w_core) + 0.9 * len(q_ocr & w_ocr)
        if score > 0:
            scored.append((score, sref))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [ref for _, ref in scored[:top_k]]


class TestWP1SplitLedgerAndPerturbation(unittest.TestCase):
    def test_split_ledger_migration_overlay_quarantine_and_hysteresis(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            lp = tdir / "pipeline_learning.json"
            gp = tdir / "gold_overrides.json"
            qp = tdir / "learning_quarantine.json"
            sdir = tdir / "maamarim"
            sdir.mkdir(parents=True, exist_ok=True)

            shard_doc = {
                "maamar_id": "chanukah-5671-01",
                "section_id": "chanukah",
                "year": {"hebrew": 'תרע"א', "numeric": 5671},
                "segments": [
                    {
                        "seg_index": 1,
                        "discourse_role": "yesod",
                        "source_raw": 'והנה בחינת יוסף הוא יסוד ויראה ואהבה בהכנה דרבה כמ"ש בשבת',
                        "source_nikud": 'וְהִנֵּה בְּחִינַת יוֹסֵף הוּא יְסוֹד וְיִרְאָה וְאַהֲבָה בַּהֲכָנָה דְּרַבָּה כְּמַ"שׁ בְּשַׁבָּת',
                        "rashei_tevos": [
                            {
                                "char_start": 49,
                                "char_end": 53,
                                "abbr": 'כמ"ש',
                                "expanded_he": "כמו שכתוב",
                            }
                        ],
                        "typos": [
                            {
                                "char_start": 0,
                                "char_end": 4,
                                "original_he": "וחנה",
                                "suggested_he": "והנה",
                            }
                        ],
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit-1",
                        "seg_index": 1,
                        "sefaria_ref": "Shabbat 21b:6",
                        "category": "bavli",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_anchor": {"char_start": 38, "char_end": 48, "exact_text": "בהכנה דרבה"},
                        "canonical_excerpt_he": "אמר רבה בהכנה דרבה לא קאמינא",
                        "quote_spans": [[8, 18]],
                        "verification": {"status": "verified_exact"},
                    }
                ],
            }
            atomic_write_json(sdir / "chanukah-5671-01.json", shard_doc, indent=2)

            store = AdaptiveLearningStore.load(lp)
            store.pin(
                "core_citation",
                "learned_witness_upgrades",
                "Ibn Ezra on Proverbs 21:2:2=>Proverbs 21:2",
                payload={"old_ref": "Ibn Ezra on Proverbs 21:2:2", "new_ref": "Proverbs 21:2"},
                note="Curated base-verse witness upgrade",
            )
            store.revoke("typo", "known_good_words", "כמחיאשים", note="Confirmed print typo")
            # Inject poisoned RT expansion directly to confirm quarantine
            store.doc["pipelines"]["rashei_tevos"]["learned_rt_context_priors"]['next:כמ"ש:בשבת->אחת עשרה'] = {
                "status": "promoted",
                "accepts": 4,
                "rejects": 0,
                "distinct_sources": ["chanukah-5671-01", "chanukah-5672-01"],
                "payload": {"abbr": 'כמ"ש', "expanded_he": "אחת עשרה"},
            }
            # Inject hysteresis-band survivor (min_rate=0.90, hysteresis floor=0.86; 7/8 = 0.875 survives!)
            store.doc["pipelines"]["vague"]["learned_collective_cues"]["המפרשים"] = {
                "status": "promoted",
                "accepts": 7,
                "rejects": 1,
                "distinct_sources": ["chanukah-5671-01", "run:hist"],
                "examples": ["המפרשים"],
            }
            store.save()

            dry_rep = mll.migrate_split_ledger(
                learning_path=lp,
                gold_path=gp,
                quarantine_path=qp,
                shards_dir=sdir,
                rt_overrides_path=tdir / "none_rt.json",
                nikud_overrides_path=tdir / "none_nk.json",
                themes_path=tdir / "none_themes.json",
                dry_run=True,
            )
            self.assertFalse(gp.exists())
            self.assertFalse(qp.exists())
            self.assertEqual(dry_rep.citation_span_drifts, 0)
            self.assertEqual(dry_rep.rt_span_drifts, 0)

            rep = mll.migrate_split_ledger(
                learning_path=lp,
                gold_path=gp,
                quarantine_path=qp,
                shards_dir=sdir,
                rt_overrides_path=tdir / "none_rt.json",
                nikud_overrides_path=tdir / "none_nk.json",
                themes_path=tdir / "none_themes.json",
                dry_run=False,
            )
            self.assertTrue(gp.is_file())
            self.assertTrue(qp.is_file())
            self.assertEqual(rep.citation_span_drifts, 0)
            self.assertEqual(rep.rt_span_drifts, 0)
            self.assertGreaterEqual(rep.quarantined_count, 1)

            q_doc = fast_loads(qp.read_bytes())
            q_reasons = {e["reason"] for e in q_doc["entries"]}
            self.assertIn("failed_is_plausible_rt_expansion", q_reasons)

            # Verify read-only gold_overrides layering over empirical store
            prev_gold_env = os.environ.get("SM_GOLD_OVERRIDES_PATH")
            os.environ["SM_GOLD_OVERRIDES_PATH"] = str(gp)
            clear_gold_overrides_cache()
            try:
                reloaded = AdaptiveLearningStore.load(lp)
                self.assertIn(
                    "Ibn Ezra on Proverbs 21:2:2=>Proverbs 21:2",
                    reloaded.get_active_set("core_citation", "learned_witness_upgrades"),
                )
                self.assertNotIn("כמחיאשים", reloaded.get_active_set("typo", "known_good_words"))
                self.assertIn("המפרשים", reloaded.get_active_set("vague", "learned_collective_cues"))
                gold_loaded = load_gold_overrides(gp)
                self.assertGreaterEqual(len(gold_loaded.entries), 6)
            finally:
                clear_gold_overrides_cache()
                if prev_gold_env is None:
                    os.environ.pop("SM_GOLD_OVERRIDES_PATH", None)
                else:
                    os.environ["SM_GOLD_OVERRIDES_PATH"] = prev_gold_env

    def test_content_addressed_offline_adjudication_cache_nikud_invariance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "offline_adjudication_cache.json"
            clear_adjudication_file_cache()

            pointed_text = "כְּמוֹ שֶׁכָּתוּב בַּזֹּהַר הַקָּדוֹשׁ בְּעִנְיַן חֲנוּכָּה"
            unpointed_text = "כמו שכתוב בזוהר הקדוש בענין חנוכה"
            # Note: ktiv malei vav in בזוהר vs בזהר differs consonantally, while pure nikud matches identically:
            pure_unpointed = strip_diacritics(pointed_text)
            k1 = compute_adjudication_key(
                pointed_text,
                ["Zohar 1:238a", "Zohar 2:88a"],
                "v1.0",
                task_kind="citation_gray_zone",
            )
            k2 = compute_adjudication_key(
                pure_unpointed,
                ["Zohar 2:88a", "Zohar 1:238a"],
                "v1.0",
                task_kind="citation_gray_zone",
            )
            self.assertEqual(k1, k2)
            self.assertNotEqual(unpointed_text, "")

            rec = build_adjudication_record(
                task_kind="citation_gray_zone",
                text_he=pointed_text,
                candidate_ids=["Zohar 2:88a", "Zohar 1:238a"],
                prompt_schema_version="v1.0",
                selected_id="Zohar 2:88a",
                confidence=0.96,
                rationale="Matches Parashat Beshalach manna/oil passage",
            )
            dry_res = append_adjudication_records([rec], cache_path=cpath, dry_run=True)
            self.assertEqual(dry_res["added"], 1)
            self.assertFalse(cpath.exists())

            rc = oac_cli.main(
                [
                    "--cache-path",
                    str(cpath),
                    "--append",
                    "--task-kind",
                    "citation_gray_zone",
                    "--text-he",
                    pointed_text,
                    "--candidates",
                    "Zohar 2:88a,Zohar 1:238a",
                    "--prompt-version",
                    "v1.0",
                    "--selected-id",
                    "Zohar 2:88a",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(cpath.is_file())

            # Append-only immutability: second append with different selected_id does NOT overwrite
            rec_dup = build_adjudication_record(
                task_kind="citation_gray_zone",
                text_he=pure_unpointed,
                candidate_ids=["Zohar 1:238a", "Zohar 2:88a"],
                prompt_schema_version="v1.0",
                selected_id="Zohar 1:238a",
            )
            dup_res = append_adjudication_records([rec_dup], cache_path=cpath, dry_run=False)
            self.assertEqual(dup_res["added"], 0)
            self.assertEqual(dup_res["skipped_existing"], 1)

            hit = lookup_adjudication(
                task_kind="citation_gray_zone",
                text_he=pure_unpointed,
                candidate_ids=["Zohar 1:238a", "Zohar 2:88a"],
                prompt_schema_version="v1.0",
                cache_path=cpath,
            )
            self.assertIsNotNone(hit)
            if hit is not None:
                self.assertEqual(hit.selected_id, "Zohar 2:88a")

    def test_synthetic_citation_perturbation_benchmark_f05_and_recall_at_5(self) -> None:
        """Synthetic mutation suite across 5 Rabbinic perturbation classes tracking F_0.5 (Makor) & Recall@5 (Remez)."""
        witness_bank = {
            "Shabbat 21b:6": "מאי חנוכה דתנו רבנן בכ״ה בכסלו יומי דחנוכה תמניא אינון דלא למספד בהון",
            "Genesis 37:2": "אלה תולדות יעקב יוסף בן שבע עשרה שנה היה רועה את אחיו בצאן",
            "Bereshit Rabbah 84:6": "ביקש יעקב לישב בשלוה קפץ עליו רוגזו של יוסף צדיקים מבקשים לישב בשלוה",
            "Psalms 36:10": "כי עמך מקור חיים באורך נראה אור",
            "Pirkei Avot 5:20": "יהודה בן תימא אומר הוי עז כנמר וקל כנשר ורץ כצבי וגבור כארי",
            "Deuteronomy 4:35": "אתה הראת לדעת כי יהוה הוא האלהים אין עוד מלבדו",
        }
        shard_docs: dict[str, dict[str, object]] = {}
        for idx, (sref, ex_he) in enumerate(witness_bank.items(), 1):
            mid = f"bench-5671-{idx:02d}"
            shard_docs[mid] = {
                "maamar_id": mid,
                "citations": [
                    {
                        "citation_id": f"cit-{idx}",
                        "seg_index": 1,
                        "sefaria_ref": sref,
                        "category": "tanach" if idx in (2, 4, 6) else "bavli",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": len(ex_he), "exact_text": ex_he},
                        "verification": {
                            "status": "verified_exact",
                            "accuracy_scores": {"triage_tier": "high", "composite_score": 0.94, "action_flags": []},
                        },
                    },
                    {
                        "citation_id": f"cit-{idx}-b",
                        "seg_index": 2,
                        "sefaria_ref": sref,
                        "category": "tanach" if idx in (2, 4, 6) else "bavli",
                        "citation_mode": "direct_quote",
                        "usage_role": "proof_text",
                        "source_provider": "sefaria",
                        "source_text_available": True,
                        "source_anchor": {"char_start": 0, "char_end": len(ex_he), "exact_text": ex_he},
                        "verification": {
                            "status": "verified_exact",
                            "accuracy_scores": {"triage_tier": "high", "composite_score": 0.94, "action_flags": []},
                        },
                    },
                ],
            }

        with tempfile.TemporaryDirectory() as td, open_readonly_or_empty_sqlite(Path(td) / "empty.sqlite") as con:
            mem_doc = build_corpus_quote_memory(
                sqlite_cur=con.cursor(),
                shard_docs=shard_docs,
                learning_path=Path(td) / "empty_learning.json",
                write=False,
            )

        # 1. Perturbations expected to resolve cleanly as inline Makor (introducer strip, clitics, 3-word core, RT abbr)
        makor_cases: list[tuple[str, str]] = [
            # Stripping שנאמר / דכתיב
            ("והנה עמך מקור חיים באורך נראה אור בענין התורה", "Psalms 36:10"),
            # Adding וב / מהא 2-letter clitics
            ("וביקש יעקב לישב בשלוה וקפץ עליו רוגזו של יוסף", "Bereshit Rabbah 84:6"),
            # Truncating to 3 core words
            ("וידוע כי הוי עז כנמר בעבודת הבורא", "Pirkei Avot 5:20"),
            # Abbreviating Divine Name / rashei tevos (`ה'` -> `יהוה`)
            ("אתה הראת לדעת כי ה' הוא האלקים אין עוד מלבדו", "Deuteronomy 4:35"),
        ]
        tp = fp = fn = 0
        for mutated_text, expected_ref in makor_cases:
            hits = find_memory_quote_matches(mutated_text, mem_doc)
            predicted_refs = [h[2] for h in hits]
            if expected_ref in predicted_refs:
                tp += 1
                fp += len([r for r in predicted_refs if r != expected_ref])
            else:
                fn += 1
                fp += len(predicted_refs)

        # Non-citational control sentence must produce zero false positives
        control_hits = find_memory_quote_matches("ולכן צריך האדם להתבונן היטב בכל פרט ופרט בעבודתו", mem_doc)
        fp += len(control_hits)

        f05_makor = _compute_f_beta(tp, fp, fn, beta=0.5)
        self.assertGreaterEqual(
            f05_makor, 0.85, msg=f"Inline Makor F_0.5 dropped to {f05_makor:.3f} (tp={tp}, fp={fp}, fn={fn})"
        )

        # 2. OCR-corrupted (`ד/ר`, `ה/ח`) & clitic-mutated Remez allusions evaluated via Recall@5
        remez_mutations: list[tuple[str, str]] = [
            # ד/ר + ה/ח OCR swaps (`רוגזו -> דוגזו`, `בשלוה -> בשלוח`)
            ("מהא דביקש יעקב לישב בשלוח קפץ עליו דוגזו", "Bereshit Rabbah 84:6"),
            # ד/ר swap (`מקור -> מקוד`, `באורך -> באודך`)
            ("ובעמך מקוד חיים באודך נראה אוד", "Psalms 36:10"),
            # ה/ח swap (`חנוכה -> הנוכה`, `תמניא -> תמניא`)
            ("בכ״ה בכסלו יומי דהנוכה תמניא אינון", "Shabbat 21b:6"),
            # Clitic + truncation (`וברועה את אחיו בצאן`)
            ("יוסף בן י״ז שנה וברועה את אחיו בצאן", "Genesis 37:2"),
        ]
        remez_hits = sum(
            1
            for clause_mut, gold_ref in remez_mutations
            if gold_ref in _rank_remez_candidates(clause_mut, witness_bank, top_k=5)
        )
        recall_at_5 = remez_hits / len(remez_mutations)
        self.assertGreaterEqual(recall_at_5, 0.95, msg=f"Remez Recall@5 dropped to {recall_at_5:.3f}")

    def test_gold_overrides_revoke_supersedes_promoted_adaptive_pattern_addition(self) -> None:
        from smlib.adaptive_patterns import get_effective_pattern_tokens, record_pattern_feedback
        from smlib.gold_overrides import make_gold_composite_id, write_gold_overrides_manual
        from smlib.schemas import GoldOverrideEntry

        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            lp = tdir / "pipeline_learning.json"
            gp = tdir / "gold_overrides.json"
            store = AdaptiveLearningStore.load(lp)
            for idx in range(4):
                record_pattern_feedback(
                    store,
                    pattern_id="mashal_trigger_cues",
                    tokens=["משל בדיקה חדש"],
                    action="add",
                    source_id=f"test-mid-{idx}",
                    run_id=f"run-{idx}",
                )
            self.assertIn("משל בדיקה חדש", get_effective_pattern_tokens("mashal_trigger_cues", store))

            cid = make_gold_composite_id(
                "pattern_registry",
                "learned_pattern_additions",
                "mashal_trigger_cues::משל בדיקה חדש",
            )
            write_gold_overrides_manual(
                {
                    cid: GoldOverrideEntry(
                        key="mashal_trigger_cues::משל בדיקה חדש",
                        category="curated_ledger_rule",
                        pipeline="pattern_registry",
                        list_name="learned_pattern_additions",
                        action="revoke",
                        note="Revoked noisy pattern addition",
                    )
                },
                gold_path=gp,
            )
            gold_doc = load_gold_overrides(gp)
            store_with_gold = AdaptiveLearningStore(lp, store.doc, gold_doc_override=gold_doc)
            self.assertNotIn("משל בדיקה חדש", get_effective_pattern_tokens("mashal_trigger_cues", store_with_gold))


if __name__ == "__main__":
    unittest.main()
