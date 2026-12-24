#!/usr/bin/env python3
"""Clean-Break Split-Ledger Migration Utility (`scripts/migrate_learning_ledger.py`).

Classified in `smlib.pipeline_manifest.MANUAL_UTILITIES`. Replaces the monolithic
`local_db/pipeline_learning.json` cleanly without legacy shims:
  1. Partitions curated, non-decaying entries (*rashei tevos* passing
     `is_plausible_rt_expansion()`, homograph/*nikud* overrides, dynastic honorifics,
     `works_registry.json` pins, consonantal-boundary zone anchors, pinned theme
     titles/slugs, and human-pinned/revoked rules) into read-only `data/gold_overrides.json`.
  2. Rebuilds empirical `local_db/pipeline_learning.json` strictly from verified
     Tier-1 corpus matches across all 26+ unified adaptive pattern groups plus all
     empirical learners (`cocitation_priors`, `halachic_operators`,
     `typological_entity_priors`, `crf_boundary_cues`, `dialectical_dyad_counts`,
     `ocr_confusion_loglikelihoods`, `homograph_collocations`,
     `contextual_rt_expansions`, `year_genre_profiles`, and
     `theme_generalization_hysteresis`), enforcing minimum-support pruning and the
     `0.04` demotion hysteresis band.
  3. Routes non-reproducible high-weight legacy items to `local_db/learning_quarantine.json`.
  4. Runs a pre/post citation & Rashei Tevos span parity diff across shards so any
     load-bearing curated entry is promoted to `data/gold_overrides.json` before
     retiring the monolith (`0` citation span drifts, `0` RT span drifts).
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import Literal
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from smlib.adaptive_learning import (
    DEFAULT_LEARNING_PATH,
    PIPELINE_POLICIES,
    AdaptiveLearningStore,
    is_plausible_rt_expansion,
    load_nikud_rule_excluded_stems,
    mine_corpus_nikud_consensus,
    mine_corpus_span_edge_particles,
    sync_contextual_overrides_to_learning,
    sync_rt_overrides_to_learning,
)
from smlib.adaptive_patterns import get_effective_pattern_tokens, load_pattern_seed_registry
from smlib.gold_overrides import (
    DEFAULT_GOLD_OVERRIDES_PATH,
    GOLD_SCHEMA_VERSION,
    make_gold_composite_id,
    write_gold_overrides_manual,
)
from smlib.hebrew_norm import norm_cons, norm_quotes
from smlib.hebrew_text import strip_diacritics, trim_word_boundary
from smlib.io import atomic_write_json, ensure_utf8_stdio, fast_loads
from smlib.paths import (
    LEARNING_QUARANTINE_PATH,
    MAAMARIM_DIR,
    NIKUD_CONTEXTUAL_OVERRIDES_PATH,
    RT_OVERRIDES_PATH,
)
from smlib.schemas import (
    GoldOverrideEntry,
    GoldOverridesDocument,
    LearningQuarantineDocument,
    LearningQuarantineEntry,
    SplitLedgerParityReport,
)
from smlib.works_registry import get_works_registry

_HALACHIC_OPERATORS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cheftza_gavra", ("חפצא", "גברא")),
    ("koach_poel", ("בכח", "בפועל", "כח ופועל")),
    ("bitul_berov_bemino", ("בטל ברוב", "ביטול ברוב", "מין במינו")),
    ("hachanah_drabbah", ("הכנה דרבה", "הכנה לשבת", "מכין לשבת")),
    ("bereirah", ("ברירה", "אין ברירה", "יש ברירה")),
    ("shlichut", ("שליחות", "שלוחו של אדם")),
    ("muktzeh", ("מוקצה", "הקצה מדעתו")),
    ("melachah_sheeinah_tzrichah", ("מלאכה שאינה צריכה לגופה", "צריכה לגופה")),
)

_DIALECTICAL_DYADS: tuple[tuple[str, str, str], ...] = (
    ("yirah_ahavah", "יראה", "אהבה"),
    ("hachanah_kedushah", "הכנה", "קדושה"),
    ("mochin_middos", "מוחין", "מדות"),
    ("klal_prat", "כלל", "פרט"),
    ("teva_nes", "טבע", "נס"),
    ("shabbos_yomtov", "שבת", "יום טוב"),
    ("isarusa_diltata_dileila", "אתערותא דלתתא", "אתערותא דלעילא"),
    ("chitzoniyus_pnimiyus", "חיצוניות", "פנימיות"),
)

_TYPOLOGICAL_ENTITIES: tuple[tuple[str, str], ...] = (
    ("יוסף", "יסוד"),
    ("יהודה", "מלכות"),
    ("מצרים", "מיצרים"),
    ("יוון", "חכמה חיצונית"),
    ("עשו", "חיצוניות"),
    ("יעקב", "אמת"),
    ("משה", "דעת"),
    ("דוד", "מלכות"),
)

_TYPOLOGICAL_FRAMES: tuple[str, ...] = ("בחינת", "בחי'", "מדת", "סוד", "לשון", "ענין")

_DYNASTIC_HONORIFICS: tuple[tuple[str, str], ...] = (
    ('כ"ק אאמו"ר זצלה"ה', "avnei_nezer"),
    ('בדברי אאמו"ר', "avnei_nezer"),
    ('הרה"ק מקאצק', "kotzk"),
    ('כ"ק זקני מווארקא', "vorka"),
)

_HOLIDAY_ANCHOR_TOKENS: tuple[str, ...] = ("חנוכה", "פורים", "פסח", "שבועות", "סוכות")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


GoldCategoryLiteral = Literal[
    "rashei_tevos",
    "homograph_nikud",
    "dynastic_honorific",
    "works_registry_pin",
    "boundary_zone_anchor",
    "pinned_theme",
    "curated_ledger_rule",
]


def _classify_gold_category(
    pipeline: str,
    list_name: str,
    key: str,
) -> GoldCategoryLiteral:
    if pipeline == "rashei_tevos":
        return "rashei_tevos"
    if pipeline in ("nikud", "typo") and ("nikud" in list_name or "bigram" in list_name or "malformed" in list_name):
        return "homograph_nikud"
    if pipeline == "citation_zone":
        return "boundary_zone_anchor"
    if any(h in key for h, _ in _DYNASTIC_HONORIFICS):
        return "dynastic_honorific"
    if pipeline in ("core_citation", "external_sources") and "upgrade" in list_name:
        return "works_registry_pin"
    return "curated_ledger_rule"


def _sanitize_scalar_payload(raw_pay: object) -> dict[str, str | int | float | bool | list[str]]:
    if not isinstance(raw_pay, Mapping):
        return {}
    out: dict[str, str | int | float | bool | list[str]] = {}
    for k, v in raw_pay.items():
        ks = str(k)
        if isinstance(v, (bool, int, float, str)):
            out[ks] = v
        elif isinstance(v, (list, tuple)):
            out[ks] = [str(item) for item in v]
    return out


def _load_all_shard_docs(shards_dir: Path) -> dict[str, dict[str, object]]:
    docs: dict[str, dict[str, object]] = {}
    if not shards_dir.is_dir():
        return docs
    for sp in sorted(shards_dir.rglob("*.json")):
        raw = fast_loads(sp.read_bytes())
        if isinstance(raw, dict):
            mid = str(raw.get("maamar_id") or sp.stem)
            docs[mid] = raw
    return docs


def _capture_span_signatures(
    shard_docs: Mapping[str, Mapping[str, object]],
    store: AdaptiveLearningStore,
) -> tuple[dict[str, tuple[int, int, str]], dict[str, tuple[int, int, str, bool]], set[tuple[str, str]]]:
    """Capture deterministic citation span, RT span, and active-rule signatures for pre/post parity."""
    cit_sigs: dict[str, tuple[int, int, str]] = {}
    rt_sigs: dict[str, tuple[int, int, str, bool]] = {}
    eff_rt_idioms = get_effective_pattern_tokens("classical_rt_idioms", store)

    for mid, doc in sorted(shard_docs.items()):
        cits = doc.get("citations")
        if isinstance(cits, list):
            for cit in cits:
                if not isinstance(cit, Mapping):
                    continue
                cid = str(cit.get("citation_id") or "")
                anc = cit.get("source_anchor")
                sref = str(cit.get("sefaria_ref") or "")
                if cid and isinstance(anc, Mapping):
                    cs = int(anc.get("char_start") or 0)
                    ce = int(anc.get("char_end") or 0)
                    cit_sigs[f"{mid}:{cid}"] = (cs, ce, sref)
        segs = doc.get("segments")
        if isinstance(segs, list):
            for seg in segs:
                if not isinstance(seg, Mapping):
                    continue
                sidx = int(seg.get("seg_index") or 0)
                rts = seg.get("rashei_tevos")
                if isinstance(rts, list):
                    for r_i, rt in enumerate(rts):
                        if not isinstance(rt, Mapping):
                            continue
                        rs = int(rt.get("char_start") or 0)
                        re_pos = int(rt.get("char_end") or 0)
                        abbr = str(rt.get("abbr") or "")
                        exp = str(rt.get("expanded_he") or "")
                        ok = is_plausible_rt_expansion(abbr, exp, active_rt_idioms=eff_rt_idioms)
                        rt_sigs[f"{mid}:{sidx}:{r_i}"] = (rs, re_pos, exp, ok)

    active_rules: set[tuple[str, str]] = set()
    for pname, lists in PIPELINE_POLICIES.items():
        for lname in lists:
            for k in store.get_active_set(pname, lname):
                active_rules.add((f"{pname}.{lname}", k))
    return cit_sigs, rt_sigs, active_rules


def _mine_new_empirical_learners(
    shard_docs: Mapping[str, Mapping[str, object]],
    store: AdaptiveLearningStore,
    *,
    themes_path: Path | None = None,
    run_id: str = "split_ledger_empirical_rebuild",
) -> dict[str, int]:
    """Harvest verified corpus observations across all 10 new empirical learner buckets."""
    counts: Counter[str] = Counter()
    year_role_counts: dict[str, Counter[str]] = defaultdict(Counter)

    for mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year")
        yr_he = str(yr_obj.get("hebrew") or "") if isinstance(yr_obj, Mapping) else ""

        raw_cits = doc.get("citations")
        cits: list[object] = list(raw_cits) if isinstance(raw_cits, list) else []
        cits_by_seg: dict[int, list[str]] = defaultdict(list)
        for cit in cits:
            if not isinstance(cit, Mapping):
                continue
            ver = cit.get("verification")
            st = str(ver.get("status") or "") if isinstance(ver, Mapping) else ""
            sref = str(cit.get("sefaria_ref") or "").strip()
            sidx = int(cit.get("seg_index") or 0)
            if sref and st in ("verified_exact", "verified_paraphrase"):
                cits_by_seg[sidx].append(sref)

        # 1. Co-citation priors per segment
        for _sidx, refs in sorted(cits_by_seg.items()):
            uniq = sorted(set(refs))
            for i in range(len(uniq)):
                for j in range(i + 1, min(len(uniq), i + 5)):
                    pair_k = f"{sec_id}::{uniq[i]}<->{uniq[j]}"
                    store.record_empirical_learner_observation(
                        "cocitation_priors",
                        pair_k,
                        source_id=mid,
                        run_id=run_id,
                        payload={"section_id": sec_id, "ref_a": uniq[i], "ref_b": uniq[j]},
                    )
                    counts["cocitation_priors"] += 1

        raw_segs = doc.get("segments")
        segs: list[object] = list(raw_segs) if isinstance(raw_segs, list) else []
        for seg in segs:
            if not isinstance(seg, Mapping):
                continue
            role = str(seg.get("discourse_role") or "")
            raw = str(seg.get("source_raw") or "")
            plain = strip_diacritics(raw)
            if yr_he and role and role != "year_header":
                year_role_counts[yr_he][role] += 1

            # 2. Halachic operators
            for op_id, op_cues in _HALACHIC_OPERATORS:
                if any(c in plain for c in op_cues):
                    store.record_empirical_learner_observation(
                        "halachic_operators",
                        op_id,
                        source_id=mid,
                        run_id=run_id,
                        example=trim_word_boundary(plain, 100),
                        payload={"operator_id": op_id, "section_id": sec_id},
                    )
                    counts["halachic_operators"] += 1

            # 3. Typological entity priors (when co-occurring with בחינת / מדת / סוד / לשון)
            has_frame = any(fr in plain for fr in _TYPOLOGICAL_FRAMES)
            if has_frame or role == "yesod":
                for ent_he, corr_he in _TYPOLOGICAL_ENTITIES:
                    if ent_he in plain:
                        store.record_empirical_learner_observation(
                            "typological_entity_priors",
                            f"{ent_he}=>{corr_he}",
                            source_id=mid,
                            run_id=run_id,
                            example=trim_word_boundary(plain, 100),
                            payload={"entity_he": ent_he, "correlate_he": corr_he, "role": role},
                        )
                        counts["typological_entity_priors"] += 1

            # 4. CRF boundary cues (first 2 consonantal words of non-header role segments)
            if role in ("kushya", "yesod", "mashal", "tirutz") and len(plain.split()) >= 5:
                lead_words = " ".join(norm_cons(plain).split()[:2])
                if len(lead_words) >= 4:
                    b_hash = hashlib.sha256(lead_words.encode("utf-8")).hexdigest()[:12]
                    store.record_empirical_learner_observation(
                        "crf_boundary_cues",
                        f"{role}::{lead_words}",
                        source_id=mid,
                        run_id=run_id,
                        payload={"role": role, "lead_words": lead_words, "cons_hash12": b_hash},
                    )
                    counts["crf_boundary_cues"] += 1

            # 5. Dialectical dyads
            for dyad_id, pole_a, pole_b in _DIALECTICAL_DYADS:
                if pole_a in plain and pole_b in plain:
                    store.record_empirical_learner_observation(
                        "dialectical_dyad_counts",
                        dyad_id,
                        source_id=mid,
                        run_id=run_id,
                        payload={"dyad_id": dyad_id, "pole_a": pole_a, "pole_b": pole_b},
                    )
                    counts["dialectical_dyad_counts"] += 1

            # 6. OCR confusion log-likelihoods from verified diplomatic typos
            raw_typos = seg.get("typos")
            typos: list[object] = list(raw_typos) if isinstance(raw_typos, list) else []
            for tp in typos:
                if not isinstance(tp, Mapping):
                    continue
                orig_w = strip_diacritics(str(tp.get("original_he") or "")).strip()
                sugg_w = strip_diacritics(str(tp.get("suggested_he") or "")).strip()
                if orig_w and sugg_w and len(orig_w) == len(sugg_w):
                    diffs = [(ca, cb) for ca, cb in zip(orig_w, sugg_w, strict=True) if ca != cb]
                    if len(diffs) == 1:
                        ca, cb = diffs[0]
                        store.record_empirical_learner_observation(
                            "ocr_confusion_loglikelihoods",
                            f"{ca}->{cb}",
                            source_id=mid,
                            run_id=run_id,
                            example=f"{orig_w} -> {sugg_w}",
                            payload={"printed_char": ca, "target_char": cb},
                        )
                        counts["ocr_confusion_loglikelihoods"] += 1

            # 7. Contextual RT expansions from verified plausible shard spans
            raw_rts = seg.get("rashei_tevos")
            rts: list[object] = list(raw_rts) if isinstance(raw_rts, list) else []
            for rt in rts:
                if not isinstance(rt, Mapping):
                    continue
                abbr = norm_quotes(strip_diacritics(str(rt.get("abbr") or ""))).strip()
                exp = str(rt.get("expanded_he") or "").strip()
                if abbr and exp and is_plausible_rt_expansion(abbr, exp):
                    store.record_empirical_learner_observation(
                        "contextual_rt_expansions",
                        f"{abbr}=>{exp}",
                        source_id=mid,
                        run_id=run_id,
                        payload={"abbr": abbr, "expanded_he": exp},
                    )
                    counts["contextual_rt_expansions"] += 1

    # 8. Year/genre profiles
    for yr_he, r_counts in sorted(year_role_counts.items()):
        tot_r = sum(r_counts.values())
        if tot_r >= 2:
            yesod_share = round(r_counts.get("yesod", 0) / tot_r, 4)
            kushya_share = round(r_counts.get("kushya", 0) / tot_r, 4)
            for s_idx in range(min(3, tot_r)):
                store.record_empirical_learner_observation(
                    "year_genre_profiles",
                    yr_he,
                    source_id=f"year:{yr_he}:{s_idx}",
                    run_id=run_id,
                    payload={"year_he": yr_he, "yesod_share": yesod_share, "kushya_share": kushya_share},
                )
            counts["year_genre_profiles"] += 1

    # 9. Homograph collocations from promoted nikud bigram overrides
    for bkey, bpay in sorted(store.get_active_payloads("nikud", "learned_bigram_overrides").items()):
        for s_idx in range(2):
            store.record_empirical_learner_observation(
                "homograph_collocations",
                bkey,
                source_id=f"nikud_sync:{s_idx}",
                run_id=run_id,
                payload=_sanitize_scalar_payload(bpay),
            )
        counts["homograph_collocations"] += 1

    # 10. Theme generalization & slug hysteresis flags
    eff_themes = (ROOT / "data" / "themes.json") if themes_path is None else Path(themes_path)
    if eff_themes.is_file():
        tdoc = fast_loads(eff_themes.read_bytes())
        tlist = tdoc.get("themes", []) if isinstance(tdoc, Mapping) else []
        if isinstance(tlist, list):
            for thm in tlist:
                if not isinstance(thm, Mapping):
                    continue
                tid = str(thm.get("theme_id") or "")
                title_he = str(thm.get("title_he") or "")
                steps = thm.get("study_pathway") if isinstance(thm.get("study_pathway"), list) else []
                secs = [
                    str(shard_docs[str(st.get("maamar_id") or "")].get("section_id") or "")
                    for st in steps
                    if isinstance(st, Mapping) and str(st.get("maamar_id") or "") in shard_docs
                ]
                secs = [s for s in secs if s]
                if secs:
                    sec_counts = Counter(secs)
                    home_sec, home_cnt = sec_counts.most_common(1)[0]
                    ex_share = round(1.0 - (home_cnt / len(secs)), 4)
                    non_home_secs = len(sec_counts) - 1
                    has_holiday = any(tok in title_he for tok in _HOLIDAY_ANCHOR_TOKENS)
                    if ex_share >= 0.25 and non_home_secs >= 2:
                        for st_m in steps[:3]:
                            if isinstance(st_m, Mapping):
                                store.record_empirical_learner_observation(
                                    "theme_generalization_hysteresis",
                                    tid,
                                    source_id=str(st_m.get("maamar_id") or tid),
                                    run_id=run_id,
                                    payload={
                                        "theme_id": tid,
                                        "home_section": home_sec,
                                        "ex_scope_share": ex_share,
                                        "non_home_sections": non_home_secs,
                                        "has_holiday_token": has_holiday,
                                    },
                                )
                        counts["theme_generalization_hysteresis"] += 1

    return dict(counts)


def migrate_split_ledger(
    *,
    learning_path: Path | None = None,
    gold_path: Path | None = None,
    quarantine_path: Path | None = None,
    shards_dir: Path | None = None,
    rt_overrides_path: Path | None = None,
    nikud_overrides_path: Path | None = None,
    themes_path: Path | None = None,
    dry_run: bool = False,
) -> SplitLedgerParityReport:
    """Execute clean-break split-ledger migration with pre/post span & rule parity verification."""
    eff_learning = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    eff_gold = DEFAULT_GOLD_OVERRIDES_PATH if gold_path is None else Path(gold_path)
    eff_quarantine = LEARNING_QUARANTINE_PATH if quarantine_path is None else Path(quarantine_path)
    eff_shards = MAAMARIM_DIR if shards_dir is None else Path(shards_dir)
    eff_rt_ov = RT_OVERRIDES_PATH if rt_overrides_path is None else Path(rt_overrides_path)
    eff_nk_ov = NIKUD_CONTEXTUAL_OVERRIDES_PATH if nikud_overrides_path is None else Path(nikud_overrides_path)

    before_bytes = eff_learning.stat().st_size if eff_learning.is_file() else 0
    legacy_store = AdaptiveLearningStore.load(eff_learning)
    if legacy_store.degraded:
        raise RuntimeError(f"Cannot migrate degraded learning store at {eff_learning}")

    shard_docs = _load_all_shard_docs(eff_shards)
    known_mids = set(shard_docs.keys())
    pre_cits, pre_rts, pre_active_rules = _capture_span_signatures(shard_docs, legacy_store)

    # Start with any already-saved gold_overrides entries so migration is idempotent
    gold_entries: dict[str, GoldOverrideEntry] = {}
    if eff_gold.is_file():
        existing_gold = GoldOverridesDocument.model_validate(fast_loads(eff_gold.read_bytes()))
        gold_entries.update(existing_gold.entries)

    # Seed dynastic honorifics, works_registry pins, and curated semantic theme pins into gold_overrides
    for hon_he, target_id in _DYNASTIC_HONORIFICS:
        cid = make_gold_composite_id("vague", "learned_cue_work_priors", f"{hon_he}=>{target_id}")
        gold_entries.setdefault(
            cid,
            GoldOverrideEntry(
                key=f"{hon_he}=>{target_id}",
                category="dynastic_honorific",
                pipeline="vague",
                list_name="learned_cue_work_priors",
                action="pin",
                payload={"cue": hon_he, "work_id": target_id},
                note="Sochatchov dynastic honorific pin",
                provenance="works_registry+authority_cues_registry",
            ),
        )

    reg = get_works_registry()
    for wid in ("avnei_nezer", "eglei_tal"):
        if wid in reg.works:
            cid = make_gold_composite_id("core_citation", "work_unattributed_precision", wid)
            gold_entries.setdefault(
                cid,
                GoldOverrideEntry(
                    key=wid,
                    category="works_registry_pin",
                    pipeline="core_citation",
                    list_name="work_unattributed_precision",
                    action="pin",
                    payload={"work_id": wid, "stream": "sochatchov_avnei_nezer"},
                    note="First-class Sochatchov Beit Abba witness stratum pin",
                    provenance="works_registry.json",
                ),
            )

    eff_themes = (ROOT / "data" / "themes.json") if themes_path is None else Path(themes_path)
    if eff_themes.is_file():
        tdoc = fast_loads(eff_themes.read_bytes())
        for thm in tdoc.get("themes", []) if isinstance(tdoc, Mapping) else []:
            if isinstance(thm, Mapping):
                tid = str(thm.get("theme_id") or "")
                title_he = str(thm.get("title_he") or "")
                if tid and not re.match(r"^(?:auto-)?theme-", tid):
                    cid = make_gold_composite_id(
                        "empirical_learners", "theme_generalization_hysteresis", f"pin_slug::{tid}"
                    )
                    gold_entries.setdefault(
                        cid,
                        GoldOverrideEntry(
                            key=f"pin_slug::{tid}",
                            category="pinned_theme",
                            pipeline="empirical_learners",
                            list_name="theme_generalization_hysteresis",
                            action="pin",
                            payload={"theme_id": tid, "seed_title_he": title_he},
                            note="Curated semantic theme slug pin",
                            provenance="data/themes.json",
                        ),
                    )

    # Fresh empirical store
    empirical_store = AdaptiveLearningStore(
        eff_learning,
        {
            "schema_version": "1.0.0",
            "updated_at": _utc_now(),
            "applied_runs": {p: [] for p in PIPELINE_POLICIES},
            "pipelines": {p: {ln: {} for ln in lists} for p, lists in PIPELINE_POLICIES.items()},
            "channel_metrics": dict(legacy_store.doc.get("channel_metrics") or {}),
        },
        degraded=False,
    )

    quarantined: list[LearningQuarantineEntry] = []
    seed_reg = load_pattern_seed_registry()
    eff_rt_idioms = get_effective_pattern_tokens("classical_rt_idioms", legacy_store)

    # Partition legacy entries into: (a) gold_overrides, (b) reproducible empirical, or (c) quarantine
    for pname, lists in sorted(PIPELINE_POLICIES.items()):
        legacy_pnode = (legacy_store.doc.get("pipelines") or {}).get(pname, {})
        if not isinstance(legacy_pnode, Mapping):
            continue
        for lname, policy in sorted(lists.items()):
            legacy_bucket = legacy_pnode.get(lname, {})
            if not isinstance(legacy_bucket, Mapping):
                continue
            for key, ent in sorted(legacy_bucket.items()):
                if not isinstance(ent, Mapping):
                    continue
                st = str(ent.get("status") or "observing")
                acc = int(ent.get("accepts", 0) or 0)
                rej = int(ent.get("rejects", 0) or 0)
                srcs_raw = ent.get("distinct_sources")
                srcs = tuple(str(s) for s in srcs_raw if str(s).strip()) if isinstance(srcs_raw, list) else ()
                pay = _sanitize_scalar_payload(ent.get("payload"))

                # Validate RT plausibility before promoting or retaining any rashei_tevos entry
                if pname == "rashei_tevos" and lname in ("learned_rt_context_priors", "learned_geresh_exceptions"):
                    abbr_v = str(pay.get("abbr") or (key if lname == "learned_geresh_exceptions" else ""))
                    exp_v = str(pay.get("expanded_he") or "")
                    if (
                        abbr_v
                        and exp_v
                        and not is_plausible_rt_expansion(abbr_v, exp_v, active_rt_idioms=eff_rt_idioms)
                    ):
                        quarantined.append(
                            LearningQuarantineEntry(
                                pipeline=pname,
                                list_name=lname,
                                key=key,
                                legacy_status=st,
                                accepts=acc,
                                rejects=rej,
                                distinct_sources=srcs,
                                reason="failed_is_plausible_rt_expansion",
                                payload=pay,
                            )
                        )
                        continue

                # 1. Human-curated pinned / revoked entries -> gold_overrides.json
                if st in ("pinned", "revoked"):
                    cid = make_gold_composite_id(pname, lname, key)
                    gold_entries[cid] = GoldOverrideEntry(
                        key=key,
                        category=_classify_gold_category(pname, lname, key),
                        pipeline=pname,
                        list_name=lname,
                        action="pin" if st == "pinned" else "revoke",
                        payload=pay,
                        note=str(ent.get("note") or f"Migrated {st} entry from monolithic ledger"),
                        provenance="migrate_learning_ledger",
                    )
                    continue

                # 2. Check corpus reproducibility & minimum-support hysteresis
                tot = acc + rej
                if tot <= 0:
                    continue
                target_cnt = rej if policy.mode == "reject" else acc
                rate = target_cnt / tot
                eff_min_rate = (
                    max(0.0, policy.min_rate - 0.04)
                    if (st == "promoted" and policy.min_rate < 1.0)
                    else policy.min_rate
                )
                has_verified_source = (not known_mids) or any(
                    (s in known_mids) or s.startswith(("run:", "nikud", "corpus", "year:", "user_report")) for s in srcs
                )
                # Pattern registry keys must reference one of the >=26 declared adaptive pattern groups
                if pname == "pattern_registry":
                    pid_part = key.split("::", 1)[0] if "::" in key else ""
                    if pid_part not in seed_reg.patterns:
                        quarantined.append(
                            LearningQuarantineEntry(
                                pipeline=pname,
                                list_name=lname,
                                key=key,
                                legacy_status=st,
                                accepts=acc,
                                rejects=rej,
                                distinct_sources=srcs,
                                reason="undeclared_adaptive_pattern_group",
                                payload=pay,
                            )
                        )
                        continue

                meets_support = (
                    target_cnt >= policy.min_count and len(srcs) >= policy.min_distinct_sources and rate >= eff_min_rate
                )
                if st == "promoted" and (not has_verified_source or not meets_support):
                    quarantined.append(
                        LearningQuarantineEntry(
                            pipeline=pname,
                            list_name=lname,
                            key=key,
                            legacy_status=st,
                            accepts=acc,
                            rejects=rej,
                            distinct_sources=srcs,
                            reason="non_reproducible_or_below_hysteresis_support",
                            payload=pay,
                        )
                    )
                    continue

                # Minimum-support pruning: keep only active/promoted reproducible rules or multi-observation counter-evidence (`tot >= 3`)
                if (
                    st == "observing"
                    and tot < 3
                    and pname not in ("detector_recall", "citation_actions", "obligation_ledger")
                ):
                    continue

                emp_entry: dict[str, object] = {
                    "status": "promoted" if meets_support else "observing",
                    "accepts": acc,
                    "rejects": rej,
                    "distinct_sources": list(srcs[:32]),
                    "examples": list((ent.get("examples") or [])[:1]),
                }
                if pay:
                    emp_entry["payload"] = dict(pay)
                if ent.get("last_run"):
                    emp_entry["last_run"] = str(ent["last_run"])
                empirical_store.doc["pipelines"][pname][lname][key] = emp_entry

    # Re-harvest verified Tier-1 corpus learners deterministically
    if shard_docs:
        if eff_nk_ov.is_file():
            sync_contextual_overrides_to_learning(eff_nk_ov, eff_shards, empirical_store, run_id="split_nikud_sync")
        if eff_rt_ov.is_file():
            sync_rt_overrides_to_learning(eff_rt_ov, eff_shards, empirical_store, run_id="split_rt_sync")
        excl_stems = load_nikud_rule_excluded_stems()
        mine_corpus_nikud_consensus(
            eff_shards, empirical_store, excluded_stems=excl_stems, run_id="split_nikud_consensus"
        )
        mine_corpus_span_edge_particles(list(shard_docs.values()), empirical_store, run_id="split_span_particles")
        _mine_new_empirical_learners(shard_docs, empirical_store, themes_path=eff_themes)

    empirical_store.compact_store(max_observing_examples=1, prune_singleton_observing=True)

    # Pre/Post Parity Diff: promote any load-bearing quarantined entry needed for 100% active-rule & span parity
    promoted_for_parity = 0
    quarantined_by_id = {(q.pipeline, q.list_name, q.key): q for q in quarantined}
    remaining_quarantine: list[LearningQuarantineEntry] = []

    post_emp_active: set[tuple[str, str]] = set()
    for pname, lists in PIPELINE_POLICIES.items():
        for lname in lists:
            bucket = empirical_store.doc["pipelines"][pname][lname]
            for k, ent in bucket.items():
                if isinstance(ent, Mapping) and ent.get("status") in ("promoted", "pinned"):
                    post_emp_active.add((f"{pname}.{lname}", k))
    for gent in gold_entries.values():
        if gent.action == "pin":
            post_emp_active.add((f"{gent.pipeline}.{gent.list_name}", gent.key))

    for (q_pipe, q_list, q_key), q_ent in sorted(quarantined_by_id.items()):
        rule_pair = (f"{q_pipe}.{q_list}", q_key)
        # Never promote implausible RT expansions; otherwise preserve load-bearing active rules
        if (
            rule_pair in pre_active_rules
            and rule_pair not in post_emp_active
            and q_ent.reason != "failed_is_plausible_rt_expansion"
        ):
            cid = make_gold_composite_id(q_pipe, q_list, q_key)
            gold_entries[cid] = GoldOverrideEntry(
                key=q_key,
                category=_classify_gold_category(q_pipe, q_list, q_key),
                pipeline=q_pipe,
                list_name=q_list,
                action="pin",
                payload=q_ent.payload,
                note="Promoted to gold_overrides during pre/post parity audit",
                provenance="parity_guard",
            )
            promoted_for_parity += 1
        else:
            remaining_quarantine.append(q_ent)

    # Evaluate final post-migration parity with explicit in-memory gold overlay (zero process-global env mutation)
    tmp_gold_doc = GoldOverridesDocument(
        schema_version=GOLD_SCHEMA_VERSION,
        updated_at=_utc_now(),
        entries=dict(sorted(gold_entries.items())),
    )
    parity_store = AdaptiveLearningStore(
        eff_learning,
        empirical_store.doc,
        degraded=False,
        gold_doc_override=tmp_gold_doc,
    )
    post_cits, post_rts, _ = _capture_span_signatures(shard_docs, parity_store)

    if not dry_run:
        write_gold_overrides_manual(gold_entries, gold_path=eff_gold)
        q_doc = LearningQuarantineDocument(
            schema_version="1.0.0",
            updated_at=_utc_now(),
            quarantined_count=len(remaining_quarantine),
            entries=tuple(remaining_quarantine),
        )
        atomic_write_json(eff_quarantine, q_doc.model_dump(mode="json"), indent=2)

        def _apply_emp(target_store: AdaptiveLearningStore) -> None:
            target_store.doc.clear()
            target_store.doc.update(empirical_store.doc)

        AdaptiveLearningStore.locked_update(eff_learning, _apply_emp)
        after_bytes = eff_learning.stat().st_size
    else:
        import orjson as _orjson

        after_bytes = len(_orjson.dumps(empirical_store.doc))

    cit_drifts = sum(1 for k, v in pre_cits.items() if post_cits.get(k) != v)
    rt_drifts = sum(1 for k, v in pre_rts.items() if post_rts.get(k) != v)

    emp_active_total = sum(
        1
        for pname, lists in PIPELINE_POLICIES.items()
        for lname in lists
        for ent in empirical_store.doc["pipelines"][pname][lname].values()
        if isinstance(ent, Mapping) and ent.get("status") in ("promoted", "pinned")
    )

    return SplitLedgerParityReport(
        checked_shards=len(shard_docs),
        total_citations=len(pre_cits),
        total_rt_spans=len(pre_rts),
        gold_entries_count=len(tmp_gold_doc.entries),
        empirical_active_count=emp_active_total,
        quarantined_count=len(remaining_quarantine),
        promoted_for_parity_count=promoted_for_parity,
        citation_span_drifts=cit_drifts,
        rt_span_drifts=rt_drifts,
        before_bytes=before_bytes,
        after_empirical_bytes=after_bytes,
    )


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(
        description="Migrate monolithic pipeline_learning.json into split gold + empirical ledgers"
    )
    ap.add_argument("--learning-path", default=None)
    ap.add_argument("--gold-path", default=None)
    ap.add_argument("--quarantine-path", default=None)
    ap.add_argument("--shards-dir", default=None)
    ap.add_argument("--dry-run", action="store_true", help="Simulate split-ledger migration with zero disk writes")
    args = ap.parse_args(argv)

    rep = migrate_split_ledger(
        learning_path=Path(args.learning_path) if args.learning_path else None,
        gold_path=Path(args.gold_path) if args.gold_path else None,
        quarantine_path=Path(args.quarantine_path) if args.quarantine_path else None,
        shards_dir=Path(args.shards_dir) if args.shards_dir else None,
        dry_run=args.dry_run,
    )
    print(
        f"Split-Ledger Migration ({'DRY-RUN' if args.dry_run else 'APPLIED'}):\n"
        f"  Shards checked:      {rep.checked_shards} ({rep.total_citations} citations, {rep.total_rt_spans} RT spans)\n"
        f"  Gold overrides:      {rep.gold_entries_count} (promoted for parity: {rep.promoted_for_parity_count})\n"
        f"  Empirical active:    {rep.empirical_active_count}\n"
        f"  Quarantined items:   {rep.quarantined_count}\n"
        f"  Citation drifts:     {rep.citation_span_drifts}\n"
        f"  RT span drifts:      {rep.rt_span_drifts}\n"
        f"  Empirical byte size: {rep.before_bytes:,} B -> {rep.after_empirical_bytes:,} B"
    )
    if rep.citation_span_drifts > 0 or rep.rt_span_drifts > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
