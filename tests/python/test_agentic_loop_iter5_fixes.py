#!/usr/bin/env python3
"""Regression tests for Agentic Review Loop Wave 5 (Note 101) & Sanity Review #3 fixes."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import cast
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import citation_chain_builder as ccb
import detect_typos as dt
import rashei_tevos_resolver as rtr
import repair_nikud_and_homographs as rnh
import temporal_selfref_resolver as tsr
from smlib.citation_graph import (
    clean_complete_angle_phrase,
    heal_truncated_divine_name_angle,
    is_angle_label_grounded_in_maamar,
)
from smlib.io import open_readonly_or_empty_sqlite
from smlib.print_parity_apparatus import prune_off_section_curated_parallels
from smlib.works_registry import get_works_registry


class TestWave5Sanity3AndSample5Fixes(unittest.TestCase):
    def test_zero_unconditional_override_vs_rule_nikud_conflicts(self) -> None:
        ov = json.loads((ROOT / "local_db/rabbinic_nikud_overrides.json").read_text(encoding="utf-8"))["word_overrides"]
        rules = json.loads((ROOT / "local_db/rabbinic_nikud_rules.json").read_text(encoding="utf-8"))["rules"]
        constraint_keys = {
            "require_prev",
            "require_next",
            "require_next_prefixes",
            "require_prev_stems_proclitic",
            "require_any_window",
            "require_chosen_contains",
            "forbid_prev",
            "forbid_next",
        }
        conflicts: list[str] = []
        for r in rules:
            stem = str(r.get("stem") or "")
            if stem not in ov:
                continue
            allowed_pfs = r.get("allowed_prefixes")
            allows_bare = bool(r.get("allow_proclitics", False)) or (
                isinstance(allowed_pfs, list) and "" in allowed_pfs
            )
            is_unconditional = not any(r.get(k) for k in constraint_keys)
            if allows_bare and is_unconditional and r.get("target_pointed") != ov[stem]:
                conflicts.append(f"{r.get('rule_id')}: {r.get('target_pointed')} vs override {ov[stem]}")
        self.assertEqual(conflicts, [], msg=f"Conflicting override vs unconditional rule: {conflicts}")
        self.assertEqual(ov["שלימת"], "שְׁלֵימֻת")

    def test_works_registry_splits_maharsha_chidushei_agadot_from_maharal(self) -> None:
        reg = get_works_registry()
        ent = reg.lookup_sefaria("Chidushei Agadot on Rosh Hashanah 22b:1")
        self.assertIsNotNone(ent)
        assert ent is not None
        self.assertEqual(ent.work_id, "maharsha_aggadot")
        self.assertEqual(ent.category, "acharonim_chassidus")
        self.assertIn('מהרש"א', ent.sefer_he)

        ent_maharal = reg.lookup_sefaria("Chidushei Agadot (Maharal), Shabbat 1")
        self.assertIsNotNone(ent_maharal)
        assert ent_maharal is not None
        self.assertEqual(ent_maharal.work_id, "chidushei_agadot")
        self.assertEqual(ent_maharal.category, "maharal")

    def test_opening_anchor_strips_editorial_prefixes_and_preserves_mid_verse_expansion(self) -> None:
        doc_editorial = {
            "maamar_id": "miketz-5671-02",
            "mavo": {
                "opening_anchor": {
                    "sefaria_ref": "Bereshit Rabbah 84:20",
                    "sefaria_url": "https://www.sefaria.org/Bereshit_Rabbah.84.20",
                    "display_ref_he": "בראשית רבה פ״ד:כ׳",
                    "focus_quote_he": "במדרש יוסף משלו נתנו לו פיו שלא נשק",
                }
            },
            "segments": [{"seg_index": 1, "source_raw": "במדרש יוסף משלו נתנו לו פיו שלא נשק לדבר עמו וכו'"}],
            "citations": [
                {
                    "citation_id": "cit-1",
                    "seg_index": 1,
                    "sefaria_ref": "Bereshit Rabbah 84:20",
                    "category": "midrash_aggadah",
                    "source_text_available": True,
                    "canonical_excerpt_he": "יוסף משלו נתנו לו פיו שלא נשק לעבירה על פיך ישק כל עמי",
                    "source_anchor": {"char_start": 6, "char_end": 35, "exact_text": "יוסף משלו נתנו לו פיו שלא נשק"},
                }
            ],
        }
        self.assertTrue(ccb.sync_shard_citation_invariants(doc_editorial, {}))
        self.assertEqual(
            doc_editorial["mavo"]["opening_anchor"]["focus_quote_he"],
            "יוסף משלו נתנו לו פיו שלא נשק",
        )

        doc_verse = {
            "maamar_id": "miketz-5676-04",
            "mavo": {
                "opening_anchor": {
                    "sefaria_ref": "Genesis 42:28",
                    "sefaria_url": "https://www.sefaria.org/Genesis.42.28",
                    "display_ref_he": "בראשית מ״ב:כ״ח",
                    "focus_quote_he": "מה זאת עשה אלקים לנו",
                }
            },
            "segments": [{"seg_index": 1, "source_raw": "ויאמרו מה זאת עשה אלקים לנו וגו'"}],
            "citations": [
                {
                    "citation_id": "cit-v1",
                    "seg_index": 1,
                    "sefaria_ref": "Genesis 42:28",
                    "category": "tanach",
                    "source_text_available": True,
                    "canonical_excerpt_he": "ויאמרו איש אל אחיו מה זאת עשה אלהים לנו",
                    "source_anchor": {"char_start": 0, "char_end": 27, "exact_text": "ויאמרו מה זאת עשה אלקים לנו"},
                }
            ],
        }
        self.assertTrue(ccb.sync_shard_citation_invariants(doc_verse, {}))
        self.assertEqual(
            doc_verse["mavo"]["opening_anchor"]["focus_quote_he"],
            "ויאמרו מה זאת עשה אלקים לנו",
        )

    def test_angle_label_preserves_and_heals_divine_name_and_blocks_yavan_leak(self) -> None:
        self.assertEqual(
            clean_complete_angle_phrase("ביאור שכר הבתים הקבוע מכח יראת ה'"),
            "ביאור שכר הבתים הקבוע מכח יראת ה׳",
        )
        healed = heal_truncated_divine_name_angle(
            "פתיחה במדרש הפרת המילה וקושיית גזירות מתוך ברכת",
            "שנתברכו מתוך ברכת ה' אשר בירכם",
        )
        self.assertEqual(healed, "פתיחה במדרש הפרת המילה וקושיית גזירות מתוך ברכת ה׳")
        self.assertFalse(
            is_angle_label_grounded_in_maamar(
                "מקבילות גזרות יוון לנפש רוח ונשמה של ישראל ושלושת הצדיקים",
                "חלום יוסף השני בענין נפש רוח ונשמה של ישראל ושלושת הצדיקים במצרים",
            )
        )

    def test_rashei_tevos_double_definite_contextual_and_typo_overlap_suppression(self) -> None:
        rts = rtr.extract_rashei_tevos(
            'והנה האו"ה בזה הרוה"ק, ובמ"ת דרש כאדרת מלשון אדרא פי\' גורן, שנושה א"ע שהוא לעצמו בע"ח דוחק',
            contextual_overrides={},
        )
        by_abbr = {rt["abbr"]: rt["expanded_he"] for rt in rts}
        self.assertEqual(by_abbr['האו"ה'], "אומות העולם")
        self.assertEqual(by_abbr['הרוה"ק'], "רוח הקודש")
        self.assertEqual(by_abbr['ובמ"ת'], 'ובמתנות כהונה (דפוס: ובמ"ת)')
        self.assertEqual(by_abbr['בע"ח'], "בעל חוב")

        doc_tp: dict[str, object] = {
            "maamar_id": "miketz-5676-03",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": 'וברמ"ז כל התורה',
                    "rashei_tevos": [{"char_start": 0, "char_end": 6, "abbr": 'וברמ"ז', "expanded_he": "ובדברי הרמ״ז"}],
                    "typos": [
                        {
                            "char_start": 0,
                            "char_end": 6,
                            "original_he": 'וברמ"ז',
                            "suggested_he": "וברמז",
                            "kind": "stray_char",
                        }
                    ],
                }
            ],
        }
        self.assertEqual(rtr.suppress_rt_overlapping_non_acronym_typos(doc_tp), 1)
        segs = doc_tp["segments"]
        assert isinstance(segs, list)
        self.assertEqual(segs[0]["rashei_tevos"], [])

    def test_nikud_post_merge_wave5_laws(self) -> None:
        doc = {
            "maamar_id": "shemos-5674-03",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": (
                        "מטבע העולם שהוא משכח וזה שאנו אומרים וכל האומר מה אומר אליהם "
                        "בעיני עצמו ובני ביתו לפי דברי יוסף ותשוקות חיצוניות במצרים שהיינו מדת המשפט"
                    ),
                    "source_nikud": (
                        "מַטְבֵּעַ הָעוֹלָם שֶׁהִוא מְשַׁכֵּחַ וְזֶה שֶׁאֵנוֹ אוֹמְרִים וְכָל הָאוֹמַר מָה אוֹמַר אֲלֵיהֶם "
                        "בְּעֵינַי עַצְמוֹ וּבְנִי בֵּיתוֹ לְפִי דְּבָרַי יוֹסֵף וּתְשׁוּקוֹת חִיצוֹנִיּוּת בְּמִצְּרַיִם שֶׁהָיִינוּ מִדַּת הַמִּשְׁפָּט"
                    ),
                }
            ],
            "citations": [],
        }
        with open_readonly_or_empty_sqlite(":memory:") as con:
            changed = rnh.apply_post_merge_overlay_to_doc(doc, con.cursor(), {}, shingle_index={})
        self.assertTrue(changed)
        nk = doc["segments"][0]["source_nikud"]
        self.assertIn("שֶׁהוּא", nk)
        self.assertIn("שֶׁאָנוּ", nk)
        self.assertIn("הָאוֹמֵר", nk)
        self.assertIn(" אוֹמַר אֲלֵיהֶם", nk)
        self.assertIn("בְּעֵינֵי עַצְמוֹ", nk)
        self.assertIn("וּבְנֵי בֵּיתוֹ", nk)
        self.assertIn("דִּבְרֵי יוֹסֵף", nk)
        self.assertIn("חִיצוֹנִיּוֹת", nk)
        self.assertIn("בְּמִצְרַיִם", nk)
        self.assertIn("שֶׁהַיְינוּ", nk)

    def test_girsa_targum_note_cited_via_local_cue_and_dibbur_hakodem_selfref(self) -> None:
        note = ccb.sanitize_and_verify_girsa_note(
            "קיצור ותמצות לשון הזוהר מהזיכרון",
            "ויקברו יתיה במערת חקל כפילתא",
            "במערת כפילתא",
            category="tanach",
            sefaria_ref="Targum Jonathan on Genesis 50:13",
        )
        self.assertIn("לשון התרגום", note)
        self.assertNotIn("לשון הזוהר", note)

        raw = "וכמו שכתבו התוס' שם, וכבספרי פ' עקב סמוך לפלטין"
        outer = {
            "citation_id": "cit-tos",
            "seg_index": 1,
            "sefaria_ref": "Tosafot on Avodah Zarah 21a:6:2",
            "category": "rishonim",
            "source_text_available": True,
            "canonical_excerpt_he": "סמוך לפלטין של מלך",
            "source_anchor": {"char_start": 0, "char_end": 19, "exact_text": "וכמו שכתבו התוס' שם"},
        }
        inner = {
            "citation_id": "cit-sif",
            "seg_index": 1,
            "sefaria_ref": "External:ספרי דברים",
            "category": "midrash_halacha",
            "source_text_available": False,
            "canonical_excerpt_he": "",
            "source_anchor": {"char_start": 21, "char_end": len(raw), "exact_text": "וכבספרי פ' עקב סמוך לפלטין"},
        }
        self.assertFalse(ccb._are_chained_outer_inner(outer, inner, raw, seg_cits=[outer, inner]))

        cues = tsr.extract_self_ref_cues(
            "והנה עם מה שכתבתי בדיבור הקודם בענין נר חנוכה יובן",
            "chanukah",
        )
        self.assertTrue(any("בדיבור הקודם" in c.exact_text for c in cues))

    def test_adaptive_contextual_print_typos_and_xparsha_footnote_upgrade(self) -> None:
        doc_tp: dict[str, object] = {
            "maamar_id": "vayeshev-5676-02",
            "segments": [
                {
                    "seg_index": 1,
                    "source_raw": 'ובזוה"ק שבת אותו בזה כי ממשיכין אלקית בקרירת רוח',
                }
            ],
        }
        added = dt.apply_known_geresh_ocr_typos_to_shard(doc_tp)
        self.assertGreaterEqual(added, 3)
        segs = cast(list[dict[str, object]], doc_tp["segments"])
        typos_list = cast(list[dict[str, str]], segs[0]["typos"])
        suggs = {tp["original_he"]: tp["suggested_he"] for tp in typos_list}
        self.assertEqual(suggs["שבת"], "שבח")
        self.assertEqual(suggs["אלקית"], "אלקות")
        self.assertEqual(suggs["בקרירת"], "בקרירות")

        doc_par: dict[str, object] = {
            "maamar_id": "shemos-5674-03",
            "section_id": "shemos",
            "segments": [{"seg_index": 1, "source_raw": "ויבן להם בתים"}],
            "parallels": [
                {
                    "parallel_id": "par-xparsha-shemos-5674-03-s01",
                    "seg_index": 1,
                    "display_ref_he": "שם משמואל, ויחי תרע״ד אות ב׳",
                    "sefaria_ref": "Shem MiShmuel, vayechi-5674-01:2",
                    "relationship_type": "self_cross_reference",
                    "rhetorical_stance": "longitudinal_evolution",
                    "stratum": "internal_cross_parsha",
                    "scope": "maamar",
                    "footnote_he": "השווה לדברי רבינו בויחי תרע״ד, שם מתבאר יסוד מקביל המרחיב את מהלך המאמר כאן.",
                    "verification": {
                        "status": "verified",
                        "audit_id": "aud-par-xparsha-shemos-5674-03-s01",
                        "blind_target_thesis_he": "בחינת בית קבוע מתוך יראת ה׳ אמיתית",
                    },
                }
            ],
        }
        _pr, rep = prune_off_section_curated_parallels(doc_par, audits_by_id={})
        self.assertGreaterEqual(rep, 1)
        pars = cast(list[dict[str, object]], doc_par["parallels"])
        self.assertIn("בחינת בית קבוע מתוך יראת ה׳ אמיתית", str(pars[0]["footnote_he"]))


if __name__ == "__main__":
    unittest.main()
