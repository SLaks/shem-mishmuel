"""Offline Python unit tests for `smlib.print_parity_apparatus` (14-category print-parity apparatus,
zero-token residual novelty funnel, lineage/shingle collapse, 3-axis parallel taxonomy, cross-maamar
`SugyaDossier` deduplication, and whole-piece `BlueprintMatches` structural isomorphism).
"""

from __future__ import annotations

from pathlib import Path

import jsonschema
import numpy as np
import pytest

from smlib.adaptive_learning import AdaptiveLearningStore
from smlib.io import fast_loads
from smlib.paths import SCHEMA_DIR
from smlib.print_parity_apparatus import (
    apply_cross_granularity_subsumption,
    bind_apparatus_to_blueprint_moves,
    build_blueprint_matches_index,
    build_merged_curated_musagim_payload,
    build_sugya_dossiers_and_composite_threads,
    classify_parallel_three_axes,
    collapse_anthology_and_shingle_duplicates,
    discover_curated_multigranularity_parallels,
    enrich_shard_print_parity,
    extract_quote_masked_residual_stems,
    passes_residual_novelty_gate,
    record_print_parity_pattern_feedback,
    subtract_anchor_projection,
)
from smlib.schemas import (
    BlueprintMatchesDocument,
    SugyaDossiersDocument,
)


def _make_sample_vayigash_5677_shard() -> dict[str, object]:
    """Build a compact synthetic `vayigash-5677-01` shard conforming 100% to `maamar.schema.json`."""
    seg2_raw = (
        "להבין ענין התגלות יוסף לאחיו, דכתיב וירא יוסף את אחיו ויכירם ויתנכר אליהם וגו' "
        "ויש להתבונן מדוע הסתיר יוסף את מדותיו ועצמו כל כך."
    )
    seg10_raw = (
        'ובזה יובן כנ"ל מה שהסתיר יוסף את מדותיו כשהי\' במצרים כמ"ש כי אם זכרתני אתך, '
        "וכמו שכידוע שבכלל בניה של רחל תפסו פלך שתיקה, ולכן נקרא צפנת פענח שהצפין את עצמו, "
        "ועפ\"ז יש ב' דברים בעבודת הצדיק: הא' להסתיר מדותיו, והב' להשפיע לכל ישראל."
    )
    p1 = seg10_raw.index("תפסו פלך שתיקה")
    p2 = p1 + len("תפסו פלך שתיקה")
    c1_anchor = "וירא יוסף את אחיו ויכירם ויתנכר אליהם וגו'"
    c1_start = seg2_raw.index(c1_anchor)
    c1_end = c1_start + len(c1_anchor)
    c2_anchor = "כי אם זכרתני אתך"
    c2_start = seg10_raw.index(c2_anchor)
    c2_end = c2_start + len(c2_anchor)

    return {
        "schema_version": "1.0.0",
        "maamar_id": "vayigash-5677-01",
        "volume_id": "bereishis",
        "section_id": "vayigash",
        "sequence_in_year": 1,
        "year": {
            "hebrew": 'תרע"ז',
            "numeric": 5677,
            "historical_era": "wwi_refugee_lodz",
            "era_label_he": "לודז׳ — שנות המלחמה",
        },
        "occasion": {"label_he": 'פרשת ויגש תרע"ז', "tags": ["parsha"]},
        "title": {
            "header_he": "הסתר מדותיו של יוסף הצדיק",
            "dibur_hamatchil_he": "להבין ענין התגלות יוסף לאחיו",
        },
        "mavo": {
            "summary_he": "ביאור הסתר צדקתו של יוסף הצדיק במצרים ובחינת פלך שתיקה.",
            "opening_anchor": {
                "display_ref_he": "בראשית מ״ב:ז׳",
                "sefaria_ref": "Genesis 42:7",
                "sefaria_url": "https://www.sefaria.org/Genesis.42.7",
                "focus_quote_he": "וירא יוסף את אחיו ויכירם ויתנכר אליהם",
            },
            "kushyos": [
                {
                    "kushya_id": "k1",
                    "label_he": "מדוע הסתיר יוסף עצמו מאחיו?",
                    "question_he": "מדוע התנכר יוסף לאחיו הצדיקים ולא גילה להם מיד?",
                    "raised_in_seg": 2,
                    "resolved_in_segs": [10],
                }
            ],
            "core_yesod": {
                "statement_he": "יוסף הצדיק אחז בפלך שתיקה והצפין את מדותיו כדי להשפיע לאחיו בהסתר.",
                "intellectual_roots": ["פשיסחא–קוצק–סוכטשוב"],
            },
            "avodah_takeaway_he": "להצניע את עבודת ה׳ הפנימית בלא התפארות חיצונית.",
        },
        "provenance": {
            "sefaria_ref": "Shem MiShmuel, Genesis, Vayigash 8",
            "sefaria_url": "https://www.sefaria.org/Shem_MiShmuel%2C_Genesis%2C_Vayigash.8",
            "source_version_title": "Piotrków 5687",
        },
        "segments": [
            {
                "seg_index": 1,
                "sefaria_segment_ref": "Shem MiShmuel, Genesis, Vayigash 8:1",
                "discourse_role": "year_header",
                "source_raw": 'שנת תרע"ז.',
                "source_nikud": 'שְׁנַת תרע"ז.',
                "rashei_tevos": [],
                "step_he": "כותרת השנה",
            },
            {
                "seg_index": 2,
                "sefaria_segment_ref": "Shem MiShmuel, Genesis, Vayigash 8:2",
                "discourse_role": "kushya",
                "source_raw": seg2_raw,
                "source_nikud": seg2_raw,
                "rashei_tevos": [],
                "step_he": "הקושיא מהתנכרות יוסף לאחיו",
                "blueprint_moves": [
                    {
                        "step_id": "p2-m1",
                        "seg_index": 2,
                        "move_index": 1,
                        "sub_label_he": "הקושיא",
                        "stage": "kushya",
                        "summary_he": "מדוע התנכר יוסף לאחיו",
                        "phrase_span": {"word_range": [0, 5], "checksum_3cons": "להב"},
                        "extent_span": {"word_range": [0, 12], "checksum_3cons": "להב"},
                    }
                ],
            },
            {
                "seg_index": 10,
                "sefaria_segment_ref": "Shem MiShmuel, Genesis, Vayigash 8:10",
                "discourse_role": "tirutz",
                "source_raw": seg10_raw,
                "source_nikud": seg10_raw,
                "rashei_tevos": [],
                "step_he": "הסתר צדקתו של יוסף בבחינת פלך שתיקה",
                "resolves_kushya_ids": ["k1"],
                "glosses_he": [
                    {
                        "char_start": p1,
                        "char_end": p2,
                        "phrase_he": "תפסו פלך שתיקה",
                        "gloss_he": "אחזו באומנות השתיקה וההסתר כדרכה של רחל אמנו",
                    }
                ],
                "blueprint_moves": [
                    {
                        "step_id": "p10-m1",
                        "seg_index": 10,
                        "move_index": 1,
                        "sub_label_he": "התירוץ",
                        "stage": "tirutz",
                        "summary_he": "הסתר מדותיו בבחינת פלך שתיקה",
                        "phrase_span": {"word_range": [0, 8], "checksum_3cons": "ובז"},
                        "extent_span": {"word_range": [0, 28], "checksum_3cons": "ובז"},
                    }
                ],
            },
        ],
        "citations": [
            {
                "citation_id": "cit-vg77-1",
                "seg_index": 2,
                "category": "tanach",
                "apparatus_tier": "makor",
                "citation_mode": "direct_quote",
                "usage_role": "kushya_target",
                "display_ref_he": "בראשית מ״ב:ז׳",
                "sefaria_ref": "Genesis 42:7",
                "sefaria_url": "https://www.sefaria.org/Genesis.42.7",
                "source_anchor": {
                    "char_start": c1_start,
                    "char_end": c1_end,
                    "exact_text": c1_anchor,
                },
                "canonical_excerpt_he": ("וַיַּרְא יוֹסֵף אֶת־אֶחָיו וַיַּכִּרֵם וַיִּתְנַכֵּר אֲלֵיהֶם וַיְדַבֵּר אִתָּם קָשׁוֹת וַיֹּאמֶר אֲלֵהֶם מֵאַיִן בָּאתֶם"),
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.99,
                    "audit_id": "aud-cit-vg77-1",
                },
                "expounding_sources": [
                    {
                        "sefaria_ref": "Ramban on Genesis 42:7:1",
                        "display_he": "רמב״ן בראשית מ״ב:ז׳",
                        "relationship_tier": "primary_expounder",
                        "angle_label_he": "התנכרות לקיום החלומות",
                        "one_line_note_he": "ולא כדברי רש״י אלא הקשה עליו דהיה כדי שיתקיימו החלומות.",
                        "excerpt_he": "ולא כדברי רש״י אלא עשה כן שיתקיימו החלומות.",
                    }
                ],
            },
            {
                "citation_id": "cit-vg77-2",
                "seg_index": 10,
                "category": "tanach",
                "apparatus_tier": "makor",
                "citation_mode": "direct_quote",
                "usage_role": "proof_text",
                "display_ref_he": "בראשית מ׳:י״ד",
                "sefaria_ref": "Genesis 40:14",
                "sefaria_url": "https://www.sefaria.org/Genesis.40.14",
                "source_anchor": {
                    "char_start": c2_start,
                    "char_end": c2_end,
                    "exact_text": c2_anchor,
                },
                "canonical_excerpt_he": "כִּי אִם־זְכַרְתַּנִי אִתְּךָ כַּאֲשֶׁר יִיטב לָךְ וְעָשִׂיתָ־נָּא עִמָּדִי חָסֶד",
                "source_text_available": True,
                "source_provider": "sefaria",
                "verification": {
                    "status": "verified_exact",
                    "method": "deterministic_ngram",
                    "confidence": 0.99,
                    "audit_id": "aud-cit-vg77-2",
                },
            },
        ],
        "parallels": [],
        "self_refs": [],
        "theme_memberships": [
            {
                "theme_id": "yosef-tzaddik",
                "centrality": "core",
                "distinctive_contribution_he": "פלך שתיקה והסתר מדותיו של יוסף הצדיק.",
            }
        ],
    }


def test_quote_masked_residual_stems_and_novelty_gate() -> None:
    raw = "הנה כתיב וירא יוסף את אחיו ויכירם ויתנכר אליהם, והענין הוא שהצדיק מסתיר מדותיו בענווה עצומה."
    anc_txt = "וירא יוסף את אחיו ויכירם ויתנכר אליהם"

    quote_only_stems = set(extract_quote_masked_residual_stems(anc_txt, []))
    res_stems = extract_quote_masked_residual_stems(raw, [anc_txt])
    assert len(res_stems) >= 3
    assert quote_only_stems.isdisjoint(res_stems)
    chiddush_stems = set(extract_quote_masked_residual_stems("שהצדיק מסתיר מדותיו בענווה עצומה", []))
    assert len(chiddush_stems.intersection(res_stems)) >= 3

    # Candidate repeating only the verse fails the residual novelty gate
    verse_only_cand = "וירא יוסף את אחיו ויכירם ויתנכר אליהם."
    passed_v, shared_v, _ratio_v = passes_residual_novelty_gate(raw, verse_only_cand, [anc_txt])
    assert not passed_v
    assert shared_v < 2

    # Candidate sharing the chiddush (שהצדיק מסתיר מדותיו בענווה עצומה) passes the residual novelty gate
    true_parallel_cand = "הצדיק מסתיר את מדותיו בענווה עצומה שלא יכירו אחיו בקדושתו."
    passed_t, shared_t, _ratio_t = passes_residual_novelty_gate(raw, true_parallel_cand, [anc_txt])
    assert passed_t
    assert shared_t >= 2


def test_anchor_projection_vector_subtraction_orthogonality() -> None:
    anchor_v = [1.0, 0.0, 0.0, 0.0]
    seg_v = [0.8, 0.6, 0.0, 0.0]
    # Default soft subtraction (beta=0.85) sharply dampens anchor alignment while preserving unit norm
    soft_res = np.asarray(subtract_anchor_projection(seg_v, [anchor_v]), dtype=np.float32)
    anc_arr = np.asarray(anchor_v, dtype=np.float32)
    assert float(np.dot(soft_res, anc_arr)) < 0.25
    assert pytest.approx(float(np.linalg.norm(soft_res)), rel=1e-4) == 1.0

    # Full orthogonalization (beta=1.0) zeroes out the anchor projection
    orth_res = np.asarray(subtract_anchor_projection(seg_v, [anchor_v], beta=1.0), dtype=np.float32)
    assert abs(float(np.dot(orth_res, anc_arr))) < 1e-5
    assert pytest.approx(float(np.linalg.norm(orth_res)), rel=1e-4) == 1.0
    assert float(orth_res[1]) > 0.99


def test_anthology_and_shingle_duplicate_collapse() -> None:
    shared_quote = "כי יוסף הצדיק הסתיר את מדותיו ואת צדקתו בפני אחיו הקדושים שלא יכירו במעלתו העליונה"
    pars: list[dict[str, object]] = [
        {
            "parallel_id": "par-anth-1",
            "seg_index": 10,
            "target_work": {"sefer_he": "ליקוטי יהודה", "intellectual_stream": "kotzk_gur_peshischa"},
            "sefaria_ref": "Otzaria:ליקוטי יהודה ויגש#12",
            "display_ref_he": "ליקוטי יהודה ויגש עמ׳ י״ב",
            "target_excerpt_he": shared_quote,
        },
        {
            "parallel_id": "par-prim-1",
            "seg_index": 10,
            "target_work": {"sefer_he": "שפת אמת", "intellectual_stream": "kotzk_gur_peshischa"},
            "sefaria_ref": "Sefat Emet, Genesis, Vayigash 4:2",
            "display_ref_he": "שפת אמת ויגש תרל״ד",
            "target_excerpt_he": shared_quote,
        },
    ]
    collapsed = collapse_anthology_and_shingle_duplicates(pars, [])
    assert len(collapsed) == 1
    winner = collapsed[0]
    assert winner["parallel_id"] == "par-prim-1"
    also = winner.get("also_in_anthology")
    assert isinstance(also, list) and "ליקוטי יהודה ויגש עמ׳ י״ב" in also


def test_three_axis_classification_and_subsumption() -> None:
    doc = _make_sample_vayigash_5677_shard()
    par: dict[str, object] = {
        "parallel_id": "par-1",
        "seg_index": 2,
        "tier": "iyun",
        "relationship_type": "halachic_bridge",
        "target_work": {
            "sefer_he": "אבני נזר",
            "intellectual_stream": "sochatchov_avnei_nezer",
        },
        "sefaria_ref": "Otzaria:אבני נזר או״ח#34:1",
        "display_ref_he": "אבני נזר או״ח סי׳ ל״ד",
        "footnote_he": "גשר הלכתי מסוגיית קניין כסף לעליית הבירורים בשבת קודש.",
        "one_line_note_he": "גשר הלכתי מסוגיית קניין כסף לשבת.",
    }
    scope, stance, stratum = classify_parallel_three_axes(par, doc)
    assert scope in ("source", "segment", "maamar")
    assert stance == "halachic_aggadic_bridge"
    assert stratum == "polish_pshischa_kotzk_sochatchov"

    # Cross-granularity subsumption: >= 2 distinct segment hits of the same external chapter roll up to scope="maamar"
    dups: list[dict[str, object]] = [
        {**par, "parallel_id": "p-seg2", "seg_index": 2, "sefaria_ref": "Otzaria:אבני נזר או״ח#34:1"},
        {
            **par,
            "parallel_id": "p-seg10",
            "seg_index": 10,
            "tier": "ayen_od",
            "sefaria_ref": "Otzaria:אבני נזר או״ח#34:2",
        },
    ]
    subsumed = apply_cross_granularity_subsumption(dups, [], [])
    assert len(subsumed) == 1
    assert subsumed[0]["scope"] == "maamar"
    assert subsumed[0]["anchored_segs"] == [2, 10]


def test_full_print_parity_enrichment_on_vayigash_5677_and_schema_validation(tmp_path: Path) -> None:
    doc = _make_sample_vayigash_5677_shard()
    other_doc = _make_sample_vayigash_5677_shard()
    other_doc["maamar_id"] = "vayigash-5680-01"
    other_doc["year"] = {
        "hebrew": 'תר"פ',
        "numeric": 5680,
        "historical_era": "post_wwi_poland_otwock",
        "era_label_he": "אוטבוצק",
    }

    cross_doc = _make_sample_vayigash_5677_shard()
    cross_doc["maamar_id"] = "miketz-5680-01"
    cross_doc["section_id"] = "miketz"
    cross_doc["year"] = {
        "hebrew": 'תר"פ',
        "numeric": 5680,
        "historical_era": "post_wwi_poland_otwock",
        "era_label_he": "אוטבוצק",
    }

    shard_docs = {
        "vayigash-5677-01": doc,
        "vayigash-5680-01": other_doc,
        "miketz-5680-01": cross_doc,
    }
    audits_list: list[dict[str, object]] = []
    existing_audit_ids: set[str] = set()

    seed_musagim = {
        "schema_version": "1.0.0",
        "musagim": [{"musag_id": "hiyuli", "term_he": "היולי", "root_sources": []}],
    }
    merged_musagim = build_merged_curated_musagim_payload(seed_musagim)
    raw_musagim = merged_musagim.get("musagim")
    musagim_list: list[dict[str, object]] = list(raw_musagim) if isinstance(raw_musagim, list) else []
    hiyuli_entry = next(m for m in musagim_list if m.get("musag_id") == "hiyuli")
    raw_roots = hiyuli_entry.get("root_sources")
    assert isinstance(raw_roots, list) and len(raw_roots) >= 2
    assert len(musagim_list) >= 5

    added_curated = discover_curated_multigranularity_parallels(
        shard_docs,
        audits_list,
        existing_audit_ids,
    )
    assert added_curated >= 2

    stats = enrich_shard_print_parity(
        doc,
        adjacent_verse_lookup={"Genesis 42:8": "וַיַּכֵּר יוֹסֵף אֶת־אֶחָיו וְהֵם לֹא הִכִּרֻהוּ"},
        musagim_entries=musagim_list,
        audits_list=audits_list,
        existing_audit_ids=existing_audit_ids,
    )
    enrich_shard_print_parity(
        other_doc,
        adjacent_verse_lookup={"Genesis 42:8": "וַיַּכֵּר יוֹסֵף אֶת־אֶחָיו וְהֵם לֹא הִכִּרֻהוּ"},
        musagim_entries=musagim_list,
        audits_list=audits_list,
        existing_audit_ids=existing_audit_ids,
    )
    enrich_shard_print_parity(
        cross_doc,
        adjacent_verse_lookup={"Genesis 42:8": "וַיַּכֵּר יוֹסֵף אֶת־אֶחָיו וְהֵם לֹא הִכִּרֻהוּ"},
        musagim_entries=musagim_list,
        audits_list=audits_list,
        existing_audit_ids=existing_audit_ids,
    )

    # 1. Truncated וגו' tail completed + adjacent verse appended
    cits = doc["citations"]
    assert isinstance(cits, list)
    cit1 = next(c for c in cits if c["citation_id"] == "cit-vg77-1")
    assert cit1.get("ellipsis_tail_he")
    assert "וְהֵם לֹא הִכִּרֻהוּ" in str(cit1.get("ellipsis_tail_he"))

    # 2. Silent Chazal idiom gloss promoted to verified citation (תפסו פלך שתיקה -> Bereishit Rabbah 71:5)
    assert stats["idiom_citations_added"] >= 1
    assert any(c.get("sefaria_ref") == "Bereishit Rabbah 71:5" for c in cits)

    # 3. Intra-maamar כנ"ל resolved to earlier segment with valid sref-knal-* ID & zero citation overlap
    srefs = doc["self_refs"]
    assert isinstance(srefs, list) and len(srefs) >= 1
    knal = srefs[0]
    assert str(knal["self_ref_id"]).startswith("sref-knal-")
    assert knal["target_same_maamar"] is True
    assert knal["target_seg_index"] == 2

    # 4. Band-2 biur_notes populated for כידוע & ב' דברים without reviving banned biur_he
    segs = doc["segments"]
    assert isinstance(segs, list)
    seg10 = next(s for s in segs if s["seg_index"] == 10)
    assert "biur_he" not in seg10
    bnotes = seg10.get("biur_notes")
    assert isinstance(bnotes, list) and len(bnotes) >= 1
    note_kinds = {bn["kind"] for bn in bnotes}
    assert "kiyzua_axiom" in note_kinds or "enumerated_referent" in note_kinds

    # 5. Expounder stance backfilled from Hebrew cue ("הקשה עליו" -> "disagrees")
    exp0 = cit1["expounding_sources"][0]
    assert exp0["stance"] == "disagrees"

    # 6. Curated parallels on vayigash-5677-01 include Sefat Emet, biographical bracket, and downstream reception
    pars = doc["parallels"]
    assert isinstance(pars, list) and len(pars) >= 2
    for p in pars:
        assert p.get("scope") in ("source", "segment", "maamar")
        if "era_band" in p:
            assert isinstance(p["era_band"], str)
        assert p.get("rhetorical_stance")
        assert p.get("stratum")

    # 7. Blueprint move binding attaches parallel/citation IDs
    bind_apparatus_to_blueprint_moves(doc)

    # 8. Cross-maamar SugyaDossiers & CompositeSugyaThreads + BlueprintMatches build & validate via Pydantic & JSON Schema
    dossiers_doc = build_sugya_dossiers_and_composite_threads(shard_docs)
    dossiers_json = dossiers_doc.model_dump(mode="json", exclude_none=True)
    validated_dossiers = SugyaDossiersDocument.model_validate(dossiers_json)
    assert validated_dossiers.schema_version == "1.0.0"

    bp_matches_doc = build_blueprint_matches_index(shard_docs)
    bp_json = bp_matches_doc.model_dump(mode="json", exclude_none=True)
    validated_bp = BlueprintMatchesDocument.model_validate(bp_json)
    assert validated_bp.stats.pair_count >= 1

    maamar_schema = fast_loads((SCHEMA_DIR / "maamar.schema.json").read_bytes())
    dossiers_schema = fast_loads((SCHEMA_DIR / "sugya-dossiers.schema.json").read_bytes())
    bp_schema = fast_loads((SCHEMA_DIR / "blueprint-matches.schema.json").read_bytes())
    jsonschema.validate(instance=doc, schema=maamar_schema)
    jsonschema.validate(instance=dossiers_json, schema=dossiers_schema)
    jsonschema.validate(instance=bp_json, schema=bp_schema)

    # 9. Adaptive pattern feedback records hits cleanly into AdaptiveLearningStore
    store = AdaptiveLearningStore.load(tmp_path / "pipeline_learning.json")
    fb_hits = record_print_parity_pattern_feedback(store, shard_docs, run_id="pytest_pp")
    assert fb_hits >= 1
