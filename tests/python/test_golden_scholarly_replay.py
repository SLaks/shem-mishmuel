"""Full Option F: Golden Scholarly Regression Replay Bench (`tests/python/test_golden_scholarly_replay.py`).

Loads declarative Rabbinic edge cases from `tests/python/golden_replay/scholarly_cases.json`,
replays them against the real deterministic `smlib` and pipeline engines (0 LLM tokens,
100% offline), and enforces per-suite precision/recall ratchets from `baselines.json`.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import citation_highlighter as ch
import expand_parallel_corpus as epc
import rashei_tevos_resolver as rtr
from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.citation_scorer import _STRATUM_CATEGORY_RULES
from smlib.cross_year import is_calendar_bridge_pair
from smlib.hebrew_norm import matches_with_proclitics, strip_spurious_leading_dagesh
from smlib.phase3_indexes import build_biurei_musagim_index
from smlib.work_matcher import hebrew_display_to_sefaria_refs

BENCH_DIR = Path(__file__).resolve().parent / "golden_replay"
CASES_PATH = BENCH_DIR / "scholarly_cases.json"
BASELINES_PATH = BENCH_DIR / "baselines.json"


class TestGoldenScholarlyReplayBench(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cases_doc: dict[str, Any] = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        cls.baselines_doc: dict[str, Any] = json.loads(BASELINES_PATH.read_text(encoding="utf-8"))

    def _assert_ratchet(self, suite_name: str, passed: int, total: int, failures: list[str]) -> None:
        min_rate = float((self.baselines_doc.get("suite_min_pass_rate") or {}).get(suite_name, 1.0))
        rate = (passed / total) if total else 1.0
        self.assertGreaterEqual(
            rate,
            min_rate,
            f"Golden Replay suite {suite_name!r} regressed: {passed}/{total} ({rate:.1%}) < ratchet {min_rate:.1%}. "
            f"Failures: {failures}",
        )

    def test_suite_zohar_ref_resolution(self) -> None:
        cases = self.cases_doc["suites"]["zohar_ref_resolution"]
        passed = 0
        failures: list[str] = []
        for c in cases:
            refs = hebrew_display_to_sefaria_refs(c["display_ref_he"])
            if any(r.startswith(c["expected_prefix"]) for r in refs):
                passed += 1
            else:
                failures.append(f"{c['id']}: got {refs!r}, expected prefix {c['expected_prefix']!r}")
        self._assert_ratchet("zohar_ref_resolution", passed, len(cases), failures)

    def test_suite_rt_pe_disambiguation(self) -> None:
        cases = self.cases_doc["suites"]["rt_pe_disambiguation"]
        passed = 0
        failures: list[str] = []
        for c in cases:
            spans = rtr.extract_rashei_tevos(c["text"], contextual_overrides={})
            matched = [s for s in spans if s.get("abbr") == c["abbr"]]
            if matched and matched[0].get("expanded_he") == c["expected"]:
                passed += 1
            else:
                failures.append(f"{c['id']}: got {matched!r}, expected {c['expected']!r}")
        self._assert_ratchet("rt_pe_disambiguation", passed, len(cases), failures)

    def test_suite_diyuk_meta_preservation(self) -> None:
        cases = self.cases_doc["suites"]["diyuk_meta_preservation"]
        passed = 0
        failures: list[str] = []
        for c in cases:
            is_meta = c["token"] in ch._DIYUK_TRAILING_META
            ok = (not is_meta) if c["must_not_be_meta"] else is_meta
            if ok:
                passed += 1
            else:
                failures.append(f"{c['id']}: token={c['token']!r} is_meta={is_meta}")
        self._assert_ratchet("diyuk_meta_preservation", passed, len(cases), failures)

    def test_suite_calendar_bridges_68vol(self) -> None:
        cases = self.cases_doc["suites"]["calendar_bridges_68vol"]
        passed = 0
        failures: list[str] = []
        for c in cases:
            got = is_calendar_bridge_pair(c["sec_a"], c["sec_b"])
            if got == bool(c["expected"]):
                passed += 1
            else:
                failures.append(f"{c['id']}: ({c['sec_a']}, {c['sec_b']}) -> {got}, expected {c['expected']}")
        self._assert_ratchet("calendar_bridges_68vol", passed, len(cases), failures)

    def test_suite_liturgy_and_strata(self) -> None:
        cases = self.cases_doc["suites"]["liturgy_and_strata"]
        passed = 0
        failures: list[str] = []
        for c in cases:
            if "category" in c:
                got = epc.auth_he_for_cat(c["category"])
                if got == c["expected_author_he"]:
                    passed += 1
                else:
                    failures.append(f"{c['id']}: got {got!r}, expected {c['expected_author_he']!r}")
            else:
                cue = c["cue"]
                exp_cat = c["expected_cat"]
                matched = any(cue in cues and exp_cat in cats for cues, _tier, cats in _STRATUM_CATEGORY_RULES)
                if matched:
                    passed += 1
                else:
                    failures.append(f"{c['id']}: cue={cue!r} missing category {exp_cat!r}")
        self._assert_ratchet("liturgy_and_strata", passed, len(cases), failures)

    def test_suite_morphology_and_nikud(self) -> None:
        cases = self.cases_doc["suites"]["morphology_and_nikud"]
        passed = 0
        failures: list[str] = []
        with tempfile.TemporaryDirectory() as td:
            store = AdaptiveLearningStore.load(Path(td) / "lrn.json")
            for c in cases:
                if "phrase" in c:
                    sig = store._normalize_phrase_sig(c["phrase"])
                    if c["must_contain"] in sig.split():
                        passed += 1
                    else:
                        failures.append(f"{c['id']}: sig={sig!r} missing {c['must_contain']!r}")
                elif "pointed" in c:
                    got = strip_spurious_leading_dagesh(c["pointed"])
                    if got == c["expected_stripped"]:
                        passed += 1
                    else:
                        failures.append(f"{c['id']}: got {got!r}, expected {c['expected_stripped']!r}")
                else:
                    got_m = matches_with_proclitics(c["token"], (c["stem"],))
                    if got_m == bool(c["expected"]):
                        passed += 1
                    else:
                        failures.append(f"{c['id']}: matches_with_proclitics={got_m}")
        self._assert_ratchet("morphology_and_nikud", passed, len(cases), failures)

    def test_suite_phase3_era_stratification(self) -> None:
        cases = self.cases_doc["suites"]["phase3_era_stratification"]
        passed = 0
        failures: list[str] = []
        with tempfile.TemporaryDirectory() as td:
            curated_p = Path(td) / "curated.json"
            curated_p.write_text(
                json.dumps(
                    {
                        "schema_version": "1.0.0",
                        "musagim": [
                            {
                                "musag_id": "m-test",
                                "term_he": "דבקות",
                                "term_pointed_he": "דְּבֵקוּת",
                                "translit_en": "Devekut",
                                "title_en": "Cleaving to God",
                                "domain": "chassidus",
                                "aliases_he": [],
                                "plain_intuition_he": "התקשרות הנפש בבורא עולם בכל עניני העבודה.",
                                "plain_intuition_en": "Sustained inner attachment of mind and heart to the Divine.",
                                "analogy_he": "כלהבה הנאחזת בפתילה.",
                                "analogy_en": "Like a flame clinging to a wick.",
                                "sochatchov_angle_he": "בשם משמואל דבקות היא פעולת השכל והרצון יחד.",
                                "sochatchov_angle_en": "In Shem MiShmuel, devekut unites intellect and will.",
                                "root_sources": [
                                    {
                                        "sefaria_ref": "Deuteronomy 11:22",
                                        "display_ref_he": "דברים יא:כב",
                                        "work_he": "תורה",
                                        "work_en": "Torah",
                                        "note_he": "ולדבקה בו.",
                                        "note_en": "And to cleave to Him.",
                                    }
                                ],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            for c in cases:
                shards: dict[str, dict[str, Any]] = {}
                for sec in c["sections"]:
                    for yr in (5671, 5676, 5681):
                        mid = f"{sec}-{yr}-01"
                        shards[mid] = {
                            "maamar_id": mid,
                            "section_id": sec,
                            "year": {"hebrew": str(yr), "numeric": yr},
                            "segments": [{"seg_index": 1, "source_raw": "ענין דבקות הנפש בבורא יתברך."}],
                        }
                idx = build_biurei_musagim_index(
                    shards,
                    curated_path=curated_p,
                    sqlite_path=Path(td) / "absent.sqlite",
                    max_occurrences_per_musag=int(c["max_occurrences"]),
                )
                seen_secs = {occ.section_id for occ in idx.musagim[0].corpus_occurrences}
                missing = [s for s in c["must_include_sections"] if s not in seen_secs]
                if not missing:
                    passed += 1
                else:
                    failures.append(f"{c['id']}: starved sections {missing}; seen={sorted(seen_secs)}")
        self._assert_ratchet("phase3_era_stratification", passed, len(cases), failures)


if __name__ == "__main__":
    unittest.main()
