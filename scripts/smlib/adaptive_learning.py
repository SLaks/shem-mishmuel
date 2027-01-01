"""
Self-Healing & Adaptive Pipeline Learning Store (`local_db/pipeline_learning.json`).

Pure Python stdlib module shared across all verification and resolution pipelines (`typo`,
`parallel`, `vague`, `authority_cue`, `selfref`, `unresolved_hunter`, `core_citation`,
`span_alignment`, `nikud`, `obligation_ledger`, `citation_actions`, `detector_recall`,
`citation_zone`, `rashei_tevos`, `external_sources`, `expounder`). Maintains promotion/demotion
state with hysteresis, distinct-source counts, per-run idempotency, human `pinned`/`revoked`
overrides, and channel precision metrics strictly updated ONLY after Canary-decoy gates pass
(`< 3%` false-accepts).
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cache
import json
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any, TypeVar

if __package__ in (None, ""):
    _SCRIPTS_DIR = Path(__file__).resolve().parents[1]
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS_DIR))
    from collections.abc import Callable, Collection, Mapping, Sequence
    from smlib.blind import coerce_verdict
    from pydantic import ValidationError
    from smlib.hebrew_norm import (
        STOPWORDS_HE,
        is_phonologically_impossible_nikud,
        is_valid_proclitic_prefix,
        matches_with_proclitics,
        norm_quotes,
        parse_canonical_hebrew_gematria,
        parse_hebrew_gematria,
        strip_proclitic_prefix,
        strip_proclitics,
    )
    from smlib.hebrew_text import (
        DIACRITICS_RE,
        canonicalize_pointed_hebrew_key,
        strip_diacritics,
        strip_edge_punct,
        trim_word_boundary,
    )
    from smlib.io import FileBackedCache, atomic_write_json, fast_loads, file_lock
    from smlib.logging_utils import get_logger
    from smlib.schemas import (
        CoreCitationOutcome,
        ExpounderFeedback,
        ExternalResolutionFeedback,
        GoldOverridesDocument,
        HardNegativeCanaryRecord,
        LearnedExternalResolution,
        LearnedGereshException,
        NikudRepairFeedback,
        RTContextFeedback,
        SpanEdgeFeedback,
        TypoBlindVerdict,
        TypoTriageVerdict,
        ZoneCompatibilityOutcome,
    )
else:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from pydantic import ValidationError
    from .blind import coerce_verdict
    from .hebrew_norm import (
        STOPWORDS_HE,
        is_phonologically_impossible_nikud,
        is_valid_proclitic_prefix,
        matches_with_proclitics,
        norm_quotes,
        parse_canonical_hebrew_gematria,
        parse_hebrew_gematria,
        strip_proclitic_prefix,
        strip_proclitics,
    )
    from .hebrew_text import (
        DIACRITICS_RE,
        canonicalize_pointed_hebrew_key,
        strip_diacritics,
        strip_edge_punct,
        trim_word_boundary,
    )
    from .io import FileBackedCache, atomic_write_json, fast_loads, file_lock
    from .logging_utils import get_logger
    from .schemas import (
        CoreCitationOutcome,
        ExpounderFeedback,
        ExternalResolutionFeedback,
        GoldOverridesDocument,
        HardNegativeCanaryRecord,
        LearnedExternalResolution,
        LearnedGereshException,
        NikudRepairFeedback,
        RTContextFeedback,
        SpanEdgeFeedback,
        TypoBlindVerdict,
        TypoTriageVerdict,
        ZoneCompatibilityOutcome,
    )

BASE_LEFT_EDGE_POLARITY_STEMS: frozenset[str] = frozenset({"לא", "אין"})
BASE_ANAPHORIC_SECTION_CUES: frozenset[str] = frozenset({"במקומו", "במועדו", "בשעתו"})
BASE_RIGHT_EDGE_PARTICLE_STEMS: frozenset[str] = frozenset(
    {"לו", "לה", "לי", "לך", "בו", "בה", "להם", "בנו", "הוא", "חי", "לב", "כולו", "תחת", "מתחת"}
)

__all__ = [
    "DEFAULT_LEARNING_PATH",
    "BASE_ANAPHORIC_SECTION_CUES",
    "BASE_LEFT_EDGE_POLARITY_STEMS",
    "BASE_RIGHT_EDGE_PARTICLE_STEMS",
    "RulePolicy",
    "PIPELINE_POLICIES",
    "AdaptiveLearningStore",
    "load_learning_store",
    "get_cached_learning_store",
    "clear_learning_store_cache",
    "make_core_pair_key",
    "make_parallel_pair_key",
    "make_vague_cue_target_key",
    "make_selfref_pair_key",
    "make_quote_witness_key",
    "make_witness_upgrade_key",
    "backfill_hard_negative_canaries",
    "check_channel_precision_red_flags",
    "resolve_learning_path",
    "record_typo_run_feedback",
    "load_nikud_rule_excluded_stems",
    "sync_contextual_overrides_to_learning",
    "sync_rt_overrides_to_learning",
    "record_nikud_repair_feedback",
    "mine_corpus_nikud_consensus",
    "mine_authority_grounded_nikud_collocations",
    "mine_corpus_span_edge_particles",
]


def make_core_pair_key(anchor_text: str, sefaria_ref: str) -> str:
    """Canonical key for `core_citation.rejected_citation_pairs` (`<anchor[:80]>=><sefaria_ref>`)."""
    anchor = _strip_edge_punct(str(anchor_text or ""))
    return f"{anchor[:80]}=>{str(sefaria_ref or '').strip()}"


def make_witness_upgrade_key(old_ref: str, new_ref: str) -> str:
    """Canonical key for `core_citation.learned_witness_upgrades` (`<old_ref>=><new_ref>`)."""
    return f"{str(old_ref or '').strip()}=>{str(new_ref or '').strip()}"


def make_parallel_pair_key(maamar_id: str, sefaria_ref: str) -> str:
    """Canonical key for `parallel.rejected_pairs` (`<full_maamar_id>|<sefaria_ref>`)."""
    ref_clean = str(sefaria_ref or "").strip()
    if "||" in ref_clean:
        ref_clean = ref_clean.split("||", 1)[1].strip()
    return f"{str(maamar_id or '').strip()}|{ref_clean}"


def make_vague_cue_target_key(cue: str, sefaria_ref: str) -> str:
    """Canonical key for `vague.rejected_cue_targets` (`<cue>|<sefaria_ref>`)."""
    return f"{strip_diacritics(str(cue or '')).strip()}|{str(sefaria_ref or '').strip()}"


def make_selfref_pair_key(maamar_id: str, seg_index: int, target_ref: str) -> str:
    """Canonical key for `selfref.rejected_selfref_pairs` (`<maamar_id>:<seg_index>|<target_ref>`)."""
    return f"{str(maamar_id or '').strip()}:{int(seg_index)}|{str(target_ref or '').strip()}"


def make_quote_witness_key(anchor_text: str, sefaria_ref: str) -> tuple[str, list[str]]:
    """Canonical stemmed key + stems for `core_citation.learned_quote_witnesses` matching `corpus_quote_memory`."""
    from .hebrew_norm import fold_final_letters, norm_search_text

    cleaned = norm_search_text(strip_diacritics(str(anchor_text or "")))
    stems = [
        fold_final_letters(strip_proclitics(w, max_strip=2, min_stem_len=3))
        for w in cleaned.split()
        if len(w) >= 2 and w not in STOPWORDS_HE
    ]
    stems = [s for s in stems if len(s) >= 2][:5]
    return f"{' '.join(stems)}=>{str(sefaria_ref or '').strip()}", stems


def backfill_hard_negative_canaries(store: AdaptiveLearningStore, *, run_id: str = "backfill_hard_neg_canaries") -> int:
    """Seed `core_citation.hard_negative_canaries` from existing promoted `rejected_citation_pairs`."""
    pairs = (store.doc.get("pipelines") or {}).get("core_citation", {}).get("rejected_citation_pairs", {})
    if not isinstance(pairs, dict):
        return 0
    added = 0
    for raw_key, entry in sorted(pairs.items()):
        if not isinstance(entry, dict) or entry.get("status") not in ("promoted", "pinned"):
            continue
        if "=>" not in raw_key:
            continue
        anc, sref = raw_key.split("=>", 1)
        anc_s, sref_s = anc.strip(), sref.strip()
        if not anc_s or not sref_s:
            continue
        srcs = entry.get("distinct_sources") or []
        src_id = str(srcs[0]) if srcs else "corpus_backfill"
        store.record_hard_negative_canary(
            HardNegativeCanaryRecord(
                anchor_text=anc_s,
                bad_sefaria_ref=sref_s,
                maamar_id=src_id,
                defect_class="backfilled_rejected_citation_pair",
                example_context_he=anc_s,
            ),
            run_id=run_id,
        )
        added += 1
    return added


def entry_effective_rate(pipeline: str, rule_list: str, entry: Mapping[str, Any]) -> float:
    """Return direction-aware empirical precision rate for an `AdaptiveLearningStore` entry.

    Positive (`RulePolicy.direction == "accept"`) buckets evaluate `accepts / (accepts + rejects)`,
    while negative/veto (`RulePolicy.direction == "reject"`, including `typo.known_good_words` and
    `typo.known_good_geresh`) buckets evaluate `rejects / (accepts + rejects)`.
    """
    acc = int(entry.get("accepts", 0) or 0)
    rej = int(entry.get("rejects", 0) or 0)
    tot = acc + rej
    if tot <= 0:
        return 0.0
    pol = (PIPELINE_POLICIES.get(pipeline) or {}).get(rule_list)
    if pol is not None and pol.mode == "reject":
        return rej / tot
    return acc / tot


def check_channel_precision_red_flags(
    store: AdaptiveLearningStore,
    *,
    min_total: int = 50,
    min_precision: float = 0.15,
) -> list[str]:
    """Return Stop-the-Line red-flag alerts for channels with sustained low precision (`N >= min_total`)."""
    alerts: list[str] = []
    cm = store.doc.get("channel_metrics") or {}
    if not isinstance(cm, dict):
        return alerts
    for pipe_name, channels in sorted(cm.items()):
        if not isinstance(channels, dict):
            continue
        for chan_name, stats in sorted(channels.items()):
            if not isinstance(stats, dict):
                continue
            acc = int(stats.get("accepted", 0) or 0) + int(stats.get("nikud_only", 0) or 0)
            rej = int(stats.get("rejected", 0) or 0)
            tot = acc + rej
            if tot >= min_total:
                prec = acc / tot
                if prec < min_precision:
                    alerts.append(
                        f"channel_precision_collapse:{pipe_name}/{chan_name} "
                        f"({acc}/{tot} = {prec:.1%} < {min_precision:.0%})"
                    )
    pipes = store.doc.get("pipelines") or {}
    if isinstance(pipes, dict):
        for pipe_name, lists in sorted(pipes.items()):
            if not isinstance(lists, dict):
                continue
            for list_name, bucket in sorted(lists.items()):
                if not isinstance(bucket, dict):
                    continue
                active_acc = 0
                active_tot = 0
                eff_num = 0.0
                for ent in bucket.values():
                    if not isinstance(ent, dict) or ent.get("status") not in ("promoted", "pinned"):
                        continue
                    e_tot = int(ent.get("accepts", 0) or 0) + int(ent.get("rejects", 0) or 0)
                    if e_tot <= 0:
                        continue
                    rate = entry_effective_rate(pipe_name, list_name, ent)
                    eff_num += rate * e_tot
                    active_acc += int(round(rate * e_tot))
                    active_tot += e_tot
                if active_tot >= min_total:
                    eff_prec = eff_num / active_tot
                    if eff_prec < min_precision:
                        alerts.append(
                            f"bucket_precision_collapse:{pipe_name}/{list_name} "
                            f"({active_acc}/{active_tot} = {eff_prec:.1%} < {min_precision:.0%})"
                        )
    return alerts


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LEARNING_PATH = ROOT / "local_db" / "pipeline_learning.json"
SCHEMA_VERSION = "1.0.0"


def resolve_learning_path(
    run_dir: Path | None,
    learning_path: Path | None = None,
    *,
    repo_root: Path | None = None,
) -> Path | None:
    """Resolve effective learning JSON path while isolating temp/test `run_dir` outside the repo."""
    if learning_path is not None:
        return Path(learning_path)
    root = repo_root if repo_root is not None else ROOT
    if run_dir is not None:
        try:
            if Path(run_dir).resolve().is_relative_to(root.resolve()):
                return (
                    (Path(repo_root) / "local_db" / "pipeline_learning.json")
                    if repo_root is not None
                    else DEFAULT_LEARNING_PATH
                )
        except OSError:
            pass
    return None


log = get_logger("smlib.adaptive_learning")


@dataclass(frozen=True)
class RulePolicy:
    """Immutable threshold policy controlling automatic promotion and demotion."""

    mode: str  # "reject" (auto-suppress false positives) or "accept" (auto-boost confirmed priors)
    min_count: int
    min_distinct_sources: int
    min_rate: float


PIPELINE_POLICIES: dict[str, dict[str, RulePolicy]] = {
    "typo": {
        "known_good_words": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "known_good_geresh": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
        "known_good_reduplications": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.95),
        "suppressed_homograph_rules": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "learned_ocr_pairs": RulePolicy("accept", min_count=3, min_distinct_sources=3, min_rate=0.95),
    },
    "parallel": {
        "rejected_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "noisy_target_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
        "noisy_shared_anchors": RulePolicy("reject", min_count=8, min_distinct_sources=3, min_rate=0.90),
    },
    "vague": {
        "rejected_vague_refs": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_cue_targets": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
        "rejected_motif_targets": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "learned_cue_work_priors": RulePolicy("accept", min_count=2, min_distinct_sources=1, min_rate=0.80),
        "learned_collective_cues": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.80),
        "suppressed_collective_cues": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
    },
    "authority_cue": {
        "non_citational_cues": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_cue_refs": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.90),
    },
    "selfref": {
        "non_selfref_phrases": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_selfref_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "anaphoric_section_cues": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
    },
    "unresolved_hunter": {
        "rejected_unresolved_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "noisy_hunter_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
    },
    "core_citation": {
        "rejected_citation_refs": RulePolicy("reject", min_count=3, min_distinct_sources=3, min_rate=0.90),
        "rejected_citation_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "learned_quote_witnesses": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.95),
        "learned_witness_upgrades": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "learned_disciple_witnesses": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "non_citational_phrases": RulePolicy("reject", min_count=2, min_distinct_sources=1, min_rate=0.85),
        "non_citational_templates": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.85),
        "work_unattributed_precision": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.70),
        "paraphrase_to_primary_redirects": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "homonymous_title_priors": RulePolicy("accept", min_count=1, min_distinct_sources=1, min_rate=0.85),
        "coordinated_authority_pairs": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "hard_negative_canaries": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
    },
    "span_alignment": {
        "learned_left_edge_particles": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "suppressed_left_edge_particles": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "learned_right_edge_particles": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "suppressed_right_edge_particles": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "learned_dangling_angle_tails": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.85),
    },
    "nikud": {
        "learned_bigram_overrides": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.95),
        "learned_collocation_rules": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92),
        "learned_malformed_repairs": RulePolicy("accept", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "learned_unigram_canonicals": RulePolicy("accept", min_count=8, min_distinct_sources=4, min_rate=0.94),
        "suppressed_morph_rules": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.85),
    },
    "obligation_ledger": {
        "obligation_thresholds": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.80),
        "waived_obligations": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
    },
    "citation_actions": {
        "action_handler_precision": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.85),
    },
    "detector_recall": {
        "class_recall": RulePolicy("accept", min_count=1, min_distinct_sources=1, min_rate=0.80),
    },
    "citation_zone": {
        "learned_zone_cues": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "learned_zone_ref_compat": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "rejected_zone_ref_pairs": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
        "learned_discourse_breaks": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.90),
    },
    "rashei_tevos": {
        "learned_rt_context_priors": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92),
        "learned_geresh_exceptions": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.95),
        "suppressed_geresh_tokens": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.95),
    },
    "external_sources": {
        "learned_external_resolutions": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.95),
        "rejected_external_candidates": RulePolicy("reject", min_count=2, min_distinct_sources=2, min_rate=0.90),
    },
    "expounder": {
        "rejected_expounder_pairs": RulePolicy("reject", min_count=1, min_distinct_sources=1, min_rate=1.0),
        "noisy_expounder_refs": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.90),
    },
    "pattern_registry": {
        "learned_pattern_additions": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.90),
        "suppressed_pattern_tokens": RulePolicy("reject", min_count=3, min_distinct_sources=2, min_rate=0.92),
    },
    "empirical_learners": {
        "cocitation_priors": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.82),
        "halachic_operators": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "typological_entity_priors": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.80),
        "crf_boundary_cues": RulePolicy("accept", min_count=3, min_distinct_sources=2, min_rate=0.86),
        "dialectical_dyad_counts": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.84),
        "ocr_confusion_loglikelihoods": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92),
        "homograph_collocations": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92),
        "contextual_rt_expansions": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.92),
        "year_genre_profiles": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.80),
        "theme_generalization_hysteresis": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.75),
        "calibrated_scorer_weights": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.85),
        "boundary_pmi_delimiters": RulePolicy("accept", min_count=2, min_distinct_sources=2, min_rate=0.88),
    },
}

_EXCESS_TAV_GEMATRIA_RE = re.compile(r"ת{5,}")
_HEB_LETTERS_ONLY_RE = re.compile(r"[^א-ת]+")
_FINAL_FOLD_TRANS = str.maketrans("ךםןףץ", "כמנפצ")


def _has_balanced_delimiters(text: str) -> bool:
    """Return True if parentheses and square brackets are balanced and properly nested."""
    for op, cl in (("(", ")"), ("[", "]")):
        depth = 0
        for ch in text:
            if ch == op:
                depth += 1
            elif ch == cl:
                depth -= 1
                if depth < 0:
                    return False
        if depth != 0:
            return False
    return True


_HEB_NUMERAL_VALUES: dict[str, int] = {
    "אחד": 1,
    "אחת": 1,
    "שנים": 2,
    "שניים": 2,
    "שתים": 2,
    "שתיים": 2,
    "שתי": 2,
    "שני": 2,
    "שלש": 3,
    "שלוש": 3,
    "שלשה": 3,
    "שלושה": 3,
    "ארבע": 4,
    "ארבעה": 4,
    "חמש": 5,
    "חמשה": 5,
    "חמישה": 5,
    "שש": 6,
    "ששה": 6,
    "שישה": 6,
    "שבע": 7,
    "שבעה": 7,
    "שמונה": 8,
    "תשע": 9,
    "תשעה": 9,
    "עשר": 10,
    "עשרה": 10,
    "עשרים": 20,
    "שלשים": 30,
    "שלושים": 30,
    "ארבעים": 40,
    "חמשים": 50,
    "חמישים": 50,
    "ששים": 60,
    "שישים": 60,
    "שבעים": 70,
    "שמונים": 80,
    "תשעים": 90,
    "מאה": 100,
    "מאתים": 200,
    "מאתיים": 200,
    "מאות": 100,
    "אלף": 1000,
    "אלפים": 1000,
    "אלפיים": 2000,
}
_HEB_NUMERAL_VALUES_FOLDED: dict[str, int] = {k.translate(_FINAL_FOLD_TRANS): v for k, v in _HEB_NUMERAL_VALUES.items()}


def _parse_hebrew_numeral_words(e_words_unfolded: Sequence[str], e_words_folded: Sequence[str]) -> int | None:
    """Parse purely numeric Hebrew word phrases (e.g. `עשרים וחמשה`, `שארבעים ושנים`) to int."""
    if not e_words_folded:
        return None
    total = 0
    prev = 0
    for wu, wf in zip(e_words_unfolded, e_words_folded, strict=True):
        val = _HEB_NUMERAL_VALUES_FOLDED.get(wf)
        if val is None and len(wu) >= 3 and is_valid_proclitic_prefix(wu[0]):
            val = _HEB_NUMERAL_VALUES_FOLDED.get(wu[1:].translate(_FINAL_FOLD_TRANS))
        if val is None and len(wu) >= 4 and is_valid_proclitic_prefix(wu[:2]):
            val = _HEB_NUMERAL_VALUES_FOLDED.get(wu[2:].translate(_FINAL_FOLD_TRANS))
        if val is None:
            return None
        if val in (100, 1000) and prev in range(1, 10):
            total += prev * val - prev
            prev = prev * val
        else:
            total += val
            prev = val
    return total if total > 0 else None


_T = TypeVar("_T")

_RT_INTERNAL_CONNECTORS: frozenset[str] = frozenset(
    {"ו", "של", "על", "אל", "מן", "בן", "בר", "אבן", "הרב", "רבי", "רבינו", "מורנו", "לחיי", "העולם", "הבא"}
)


def _word_prefix_align_rt(
    av: str,
    ew: list[str],
    *,
    max_skips: int,
    allow_single_word: bool,
    from_paren: bool,
) -> bool:
    """Dynamic-programming word-prefix alignment for Rashei Tevos anti-poisoning.

    Each word in `ew` contributes a contiguous leading prefix (`1..6` letters, optionally after a
    grammatical proclitic) rather than arbitrary mid-word letters, blocking misaligned witness
    phrases (`כמ"ש -> מעט כפשוטו לעת`, `א"ר -> אמר לו`, `ע"ה -> ועבודה זרה`, `בא"י -> אמר ליה`).
    """
    m = len(av)
    n = len(ew)
    if m == 0 or n == 0:
        return False
    if n == 1:
        if not allow_single_word:
            return False
        w0 = ew[0]
        return len(w0) > m and w0.startswith(av)

    word_cands: list[set[str]] = []
    for w_idx, w in enumerate(ew):
        cands: set[str] = set()
        stems = [w]
        if len(w) >= 2:
            if w_idx == 0:
                if w[0] in ("ו", "ה") or w[0] == w[1]:
                    stems.append(w[1:])
            else:
                if is_valid_proclitic_prefix(w[0]) or w[0] == w[1]:
                    stems.append(w[1:])
                if len(w) >= 3 and is_valid_proclitic_prefix(w[:2]):
                    stems.append(w[2:])
        for st in stems:
            for k in range(1, min(6, len(st)) + 1):
                cands.add(st[:k])
        word_cands.append(cands)

    @cache
    def dp(i: int, j: int, skips: int, matched_words: int, skipped_words: int) -> bool:
        if i == m:
            if j < n:
                rem = ew[j:]
                if len(rem) > 1:
                    return False
                if from_paren:
                    if not (m >= 3 and n >= 3 and len(rem[0]) >= 4):
                        return False
                elif not (m >= 3 and rem[0].startswith("מ") and len(rem[0]) >= 4):
                    return False
            if matched_words == 0 or (
                m >= 2
                and matched_words < 2
                and not (allow_single_word and matched_words == 1 and len(ew[0]) > m and ew[0].startswith(av))
            ):
                return False
            return skipped_words <= max(1, m - 2)
        if j == n:
            if skips + (m - i) <= max_skips and matched_words >= 2:
                return not (i < m and m <= 4)
            return False

        cands = word_cands[j]
        max_k = min(6, m - i)
        for k in range(1, max_k + 1):
            seg = av[i : i + k]
            if seg in cands and dp(i + k, j + 1, skips, matched_words + 1, skipped_words):
                return True
            if (
                i == 0
                and k == 1
                and ((seg == "א" and "ה" in cands) or (seg == "ה" and "א" in cands))
                and dp(1, j + 1, skips, matched_words + 1, skipped_words)
            ):
                return True

        if (
            j < n - 1
            and skipped_words + 1 <= max(1, m - 2)
            and (ew[j] in _RT_INTERNAL_CONNECTORS or len(ew[j]) <= 3)
            and dp(i, j + 1, skips, matched_words, skipped_words + 1)
        ):
            return True

        if skips < max_skips and 0 < i < m - 1 and dp(i + 1, j, skips + 1, matched_words, skipped_words):
            return True

        return False

    return dp(0, 0, 0, 0, 0)


def is_plausible_rt_expansion(
    abbr: str,
    expanded_he: str,
    *,
    learning_path: Path | None = None,
    active_rt_idioms: frozenset[str] | None = None,
) -> bool:
    """Reject clearly poisoned Rashei Tevos expansions using word-prefix DP alignment.

    Allows:
      - Classical Rabbinic RT idioms (`classical_rt_idioms` overlay, including proclitic prefixes)
      - Hebrew numeral / gematria expansions whose parsed value matches the abbreviation gematria
      - Explicit print-typo or self-cited glosses (`(abbr)` or `דפוס: abbr` / proclitic `דפוס: stem`)
      - Honorific/gloss lead-in (`שם ...`, e.g. `אד'` -> `שם אדני`) and parenthetical author expansions
      - Word-prefix dynamic-programming alignment across `expanded_he` words (blocking mid-word
        accidental subsequence matches, unexpanded identities, and mismatched 3-letter proclitics).
    """
    a_raw = strip_diacritics(abbr or "").strip()
    e_raw = strip_diacritics(expanded_he or "").strip()
    a_cons = _HEB_LETTERS_ONLY_RE.sub("", a_raw).translate(_FINAL_FOLD_TRANS)
    e_no_paren = re.sub(r"\([^)]*\)", " ", e_raw).strip()
    e_words_unfolded = [_HEB_LETTERS_ONLY_RE.sub("", w) for w in (e_no_paren or e_raw).split()]
    e_words_unfolded = [w for w in e_words_unfolded if w]
    e_words = [w.translate(_FINAL_FOLD_TRANS) for w in e_words_unfolded]
    e_ints = {int(tok) for tok in re.findall(r"\d+", e_raw)}
    if not a_cons or (not e_words and not e_ints):
        return False

    a_nq = norm_quotes(a_raw)
    e_nq = norm_quotes(e_raw)
    pair_key = f"{a_nq}=>{e_nq}"
    if active_rt_idioms is not None:
        eff_idioms = active_rt_idioms
    else:
        from .adaptive_patterns import load_effective_pattern_set_from_disk

        eff_idioms = load_effective_pattern_set_from_disk("classical_rt_idioms", learning_path=learning_path)
    if pair_key in eff_idioms:
        return True
    for k_pref in (1, 2):
        if (
            len(a_nq) > k_pref + 2
            and len(e_nq) > k_pref + 2
            and a_nq[:k_pref] == e_nq[:k_pref]
            and is_valid_proclitic_prefix(a_nq[:k_pref])
            and (f"{a_nq[k_pref:]}=>{e_nq[k_pref:]}" in eff_idioms or f"{a_nq[k_pref:]}=>{e_nq}" in eff_idioms)
        ):
            return True

    if f"דפוס: {a_nq}" in e_nq or f"בכתיב: {a_nq}" in e_nq:
        return True
    for k_pref in (1, 2):
        if (
            len(a_nq) > k_pref + 2
            and e_nq.startswith(a_nq[:k_pref])
            and is_valid_proclitic_prefix(a_nq[:k_pref])
            and (f"דפוס: {a_nq[k_pref:]}" in e_nq or f"בכתיב: {a_nq[k_pref:]}" in e_nq)
        ):
            return True
    if f"({a_raw})" in e_raw and len(e_words) <= len(a_cons) <= len(e_words) + 1:
        init_pool = Counter(w[0] for w in e_words)
        for w in e_words:
            if len(w) >= 2 and is_valid_proclitic_prefix(w[0]):
                init_pool[w[1]] += 1
        if all(init_pool[ch] >= cnt for ch, cnt in Counter(a_cons).items()):
            return True

    num_val = _parse_hebrew_numeral_words(e_words_unfolded, e_words)
    if num_val is not None or e_ints:
        a_gem_cands: set[int] = set()
        g_full = parse_canonical_hebrew_gematria(a_raw) or parse_hebrew_gematria(a_raw)
        if g_full is not None and g_full > 0:
            a_gem_cands.add(g_full)
        if (
            len(a_cons) >= 3 or (len(a_cons) == 2 and e_words and e_words[0].startswith(a_cons[0]))
        ) and is_valid_proclitic_prefix(a_cons[0]):
            g_strip_canon = parse_canonical_hebrew_gematria(a_cons[1:])
            if g_strip_canon is not None and g_strip_canon > 0:
                a_gem_cands.add(g_strip_canon)
        if len(a_cons) >= 3 and is_valid_proclitic_prefix(a_cons[:2]) and e_words and e_words[0].startswith(a_cons[:2]):
            g_strip2_canon = parse_canonical_hebrew_gematria(a_cons[2:])
            if g_strip2_canon is not None and g_strip2_canon > 0:
                a_gem_cands.add(g_strip2_canon)
        if num_val is not None:
            if num_val in a_gem_cands:
                return True
            if len(a_cons) < 3 or len(e_words) < 2:
                return False
        canon_cands: set[int] = set()
        gc_full = parse_canonical_hebrew_gematria(a_raw)
        if gc_full is not None and gc_full > 0:
            canon_cands.add(gc_full)
        if len(a_cons) >= 3 and is_valid_proclitic_prefix(a_cons[0]):
            gc_strip = parse_canonical_hebrew_gematria(a_cons[1:])
            if gc_strip is not None and gc_strip > 0:
                canon_cands.add(gc_strip)
        if e_ints & canon_cands:
            return True

    is_geresh_trunc = '"' not in a_nq and a_nq.endswith("'")
    a_vars = [a_cons]
    if is_valid_proclitic_prefix(a_cons[0]) and (
        len(a_cons) >= 4 or (len(a_cons) == 3 and bool(e_words) and e_words[0].startswith(a_cons[0]))
    ):
        a_vars.append(a_cons[1:])
    if len(a_cons) >= 5:
        a_dedup = re.sub(r"(.)\1+", r"\1", a_cons)
        if a_dedup != a_cons:
            a_vars.append(a_dedup)

    e_word_lists: list[tuple[list[str], list[str], bool]] = [(e_words, a_vars, False)]
    if len(e_words) >= 2 and e_words_unfolded[0] == "שם":
        e_word_lists.append((e_words[1:], a_vars, False))

    for pm in re.finditer(r"\(([^)]+)\)", e_raw):
        inner = pm.group(1).strip()
        if "דפוס" in inner or "בכתיב" in inner:
            continue
        p_words = [_HEB_LETTERS_ONLY_RE.sub("", w).translate(_FINAL_FOLD_TRANS) for w in inner.split()]
        p_words = [w for w in p_words if w]
        if len(p_words) >= 2:
            p_avars = list(a_vars)
            if e_words and a_cons[0] == e_words[0][0]:
                p_avars.extend(
                    a_cons[k_strip:]
                    for k_strip in (1, 2, 3)
                    if len(a_cons) - k_strip >= 3 and is_valid_proclitic_prefix(a_cons[:k_strip])
                )
            elif a_cons.startswith("ה") and len(a_cons) >= 4:
                p_avars.append(a_cons[1:])
            e_word_lists.append((p_words, p_avars, True))

    for ew, av_list, from_paren in e_word_lists:
        for av in av_list:
            if _word_prefix_align_rt(
                av,
                ew,
                max_skips=1 if len(av) >= 4 else 0,
                allow_single_word=is_geresh_trunc,
                from_paren=from_paren,
            ):
                return True
    return False


def _utc_now() -> str:
    from .io import utc_now_iso

    return utc_now_iso()


def _empty_doc() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": _utc_now(),
        "applied_runs": {p: [] for p in PIPELINE_POLICIES},
        "pipelines": {p: {ln: {} for ln in lists} for p, lists in PIPELINE_POLICIES.items()},
        "channel_metrics": {p: {} for p in PIPELINE_POLICIES},
    }


def _recompute_status(entry: dict[str, Any], policy: RulePolicy, *, protected: bool = False) -> tuple[str, str]:
    prev = str(entry.get("status") or "observing")
    if prev in ("pinned", "revoked"):
        return prev, prev
    if protected:
        entry["status"] = "observing"
        return prev, "observing"

    acc = int(entry.get("accepts", 0))
    rej = int(entry.get("rejects", 0))
    total = acc + rej
    sources = entry.get("distinct_sources") or []
    src_cnt = len(sources) if isinstance(sources, list) else int(sources or 0)
    if total <= 0:
        entry["status"] = "observing"
        return prev, "observing"

    target_cnt = rej if policy.mode == "reject" else acc
    rate = target_cnt / total
    eff_min_rate = (
        max(0.0, policy.min_rate - 0.04) if (prev == "promoted" and policy.min_rate < 1.0) else policy.min_rate
    )
    if target_cnt >= policy.min_count and src_cnt >= policy.min_distinct_sources and rate >= eff_min_rate:
        new_st = "promoted"
    else:
        new_st = "observing"
    entry["status"] = new_st
    return prev, new_st


class AdaptiveLearningStore:
    """In-memory and atomic JSON store for cross-run self-healing pipeline feedback."""

    def __init__(
        self,
        path: Path,
        doc: dict[str, Any],
        *,
        degraded: bool = False,
        gold_doc_override: GoldOverridesDocument | None = None,
    ) -> None:
        self.path = Path(path)
        self.doc = doc
        self._degraded = bool(degraded)
        self._gold_doc_override = gold_doc_override
        self._mutation_seq: int = 0
        self._ensure_structure()

    @property
    def degraded(self) -> bool:
        return self._degraded

    def _ensure_structure(self) -> None:
        self.doc.setdefault("schema_version", SCHEMA_VERSION)
        applied = self.doc.setdefault("applied_runs", {})
        pipes = self.doc.setdefault("pipelines", {})
        metrics = self.doc.setdefault("channel_metrics", {})
        for pname, lists in PIPELINE_POLICIES.items():
            if not isinstance(applied.get(pname), list):
                applied[pname] = []
            pnode = pipes.setdefault(pname, {})
            for lname in lists:
                if not isinstance(pnode.get(lname), dict):
                    pnode[lname] = {}
            if not isinstance(metrics.get(pname), dict):
                metrics[pname] = {}

    @classmethod
    def load(
        cls,
        path: Path | str | None = None,
        *,
        _retries: int = 5,
        _retry_delay: float = 0.04,
    ) -> AdaptiveLearningStore:
        target = Path(path) if path is not None else DEFAULT_LEARNING_PATH
        if not target.exists():
            return cls(target, _empty_doc(), degraded=False)
        raw_text: str | None = None
        attempts = max(0, int(_retries)) + 1
        for attempt in range(attempts):
            try:
                raw_text = target.read_text(encoding="utf-8")
                break
            except OSError:
                if attempt + 1 >= attempts:
                    raise
                time.sleep(_retry_delay * (attempt + 1))
        text_val = raw_text if raw_text is not None else ""
        try:
            raw = fast_loads(text_val)
            if isinstance(raw, dict):
                return cls(target, raw, degraded=False)
            raise ValueError(f"Expected JSON object in {target}, got {type(raw).__name__}")
        except (json.JSONDecodeError, ValueError) as exc:
            import os as _os
            import uuid as _uuid

            ts_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
            bak = target.with_name(f"{target.stem}.corrupt.{ts_tag}.p{_os.getpid()}.{_uuid.uuid4().hex[:6]}.bak")
            try:
                shutil.copy2(target, bak)
            except OSError:
                pass
            log.warning(
                "Could not parse %s (%s); backed up to %s and returning degraded read-only store.",
                target,
                exc,
                bak,
            )
            return cls(target, _empty_doc(), degraded=True)

    def record_core_citation_feedback(
        self,
        run_id: str,
        outcomes: list[CoreCitationOutcome] | list[dict[str, Any]],
    ) -> dict[str, int]:
        """Record verified core-citation blind verdicts / scorer rejections into `core_citation` buckets."""
        if self.has_applied_run("core_citation", run_id):
            return {"skipped_already_applied": 1}
        counts = {"accepts": 0, "rejects": 0, "upgrades": 0}
        for raw_row in outcomes:
            row = raw_row if isinstance(raw_row, CoreCitationOutcome) else CoreCitationOutcome.model_validate(raw_row)
            mid = row.maamar_id
            sref = row.sefaria_ref
            anchor = _strip_edge_punct(row.anchor_text)
            verdict = row.verdict
            if not sref or not anchor:
                continue
            pair_key = make_core_pair_key(anchor, sref)
            if verdict in ("rejected", "escalate_rejected", "wrong_source"):
                self.record_observation(
                    "core_citation",
                    "rejected_citation_refs",
                    sref,
                    outcome="reject",
                    source_id=mid,
                    run_id=run_id,
                    example=trim_word_boundary(anchor, 120),
                )
                self.record_observation(
                    "core_citation",
                    "rejected_citation_pairs",
                    pair_key,
                    outcome="reject",
                    source_id=mid,
                    run_id=run_id,
                    example=row.reason or trim_word_boundary(anchor, 120),
                )
                self.record_hard_negative_canary(
                    HardNegativeCanaryRecord(
                        maamar_id=mid or "unknown",
                        anchor_text=trim_word_boundary(anchor, 120),
                        bad_sefaria_ref=sref,
                        defect_class=verdict,
                        category="",
                        example_context_he=trim_word_boundary(row.reason or anchor, 160),
                    ),
                    run_id=run_id,
                )
                counts["rejects"] += 1
            elif verdict in ("accepted", "accepted_with_girsa_note"):
                self.record_observation(
                    "core_citation",
                    "rejected_citation_refs",
                    sref,
                    outcome="accept",
                    source_id=mid,
                    run_id=run_id,
                    example=trim_word_boundary(anchor, 120),
                )
                qw_key, stems = make_quote_witness_key(anchor, sref)
                if len(stems) >= 3 and any("\u05d0" <= ch <= "\u05ea" for ch in anchor):
                    self.record_observation(
                        "core_citation",
                        "learned_quote_witnesses",
                        qw_key,
                        outcome="accept",
                        source_id=mid,
                        run_id=run_id,
                        example=trim_word_boundary(anchor, 120),
                        payload={
                            "stems": stems,
                            "sefaria_ref": sref,
                            "default_role": row.usage_role or "proof_text",
                        },
                    )
                counts["accepts"] += 1
            elif verdict == "witness_upgrade":
                old_ref = row.old_ref
                if old_ref:
                    self.record_observation(
                        "core_citation",
                        "learned_witness_upgrades",
                        make_witness_upgrade_key(old_ref, sref),
                        outcome="accept",
                        source_id=mid,
                        run_id=run_id,
                        example=trim_word_boundary(anchor, 120),
                        payload={
                            "old_ref": old_ref,
                            "new_ref": sref,
                            "anchor_text": trim_word_boundary(anchor, 120),
                        },
                    )
                    counts["upgrades"] += 1
        self.mark_run_applied("core_citation", run_id)
        return counts

    def save(self) -> Path:
        if self._degraded:
            raise RuntimeError(
                f"Refusing to overwrite {self.path} from a degraded AdaptiveLearningStore load "
                "(inspect backup and repair or remove the corrupt file first)."
            )
        self.doc["updated_at"] = _utc_now()
        with file_lock(self.path):
            return atomic_write_json(self.path, self.doc, indent=None)

    @classmethod
    def locked_update(cls, path: Path | str | None, updater: Callable[[AdaptiveLearningStore], _T]) -> _T:
        """Hold the file lock across `load -> updater(store) -> atomic write` so concurrent writers never clobber updates."""
        target = Path(path) if path is not None else DEFAULT_LEARNING_PATH
        with file_lock(target):
            store = cls.load(target)
            if store.degraded:
                raise RuntimeError(
                    f"Refusing locked_update on {target}: store loaded in degraded state after parse failure."
                )
            result = updater(store)
            try:
                approx_sz = target.stat().st_size if target.exists() else 0
            except OSError:
                approx_sz = 0
            if approx_sz >= 6_500_000 or len(json.dumps(store.doc, ensure_ascii=False)) >= 6_500_000:
                store.compact_store()
            store.doc["updated_at"] = _utc_now()
            atomic_write_json(target, store.doc, indent=None)
            return result

    def has_applied_run(self, pipeline: str, run_id: str) -> bool:
        if not run_id:
            return False
        runs = self.doc.get("applied_runs", {}).get(pipeline, [])
        return run_id in runs

    def mark_run_applied(self, pipeline: str, run_id: str) -> None:
        if not run_id:
            return
        runs = self.doc.setdefault("applied_runs", {}).setdefault(pipeline, [])
        if run_id not in runs:
            runs.append(run_id)

    def record_observation(
        self,
        pipeline: str,
        list_name: str,
        key: str,
        *,
        outcome: str,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
        payload: dict[str, Any] | None = None,
        protected_keys: set[str] | frozenset[str] = frozenset(),
    ) -> tuple[str, str]:
        """Record one verified `accept` or `reject` observation and update promotion/demotion status."""
        if outcome not in ("accept", "reject"):
            raise ValueError(f"Invalid observation outcome {outcome!r}; expected 'accept' or 'reject'")
        norm_key = str(key or "").strip()
        if not norm_key:
            return "observing", "observing"
        policy = PIPELINE_POLICIES[pipeline][list_name]
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {
                "status": "observing",
                "accepts": 0,
                "rejects": 0,
                "distinct_sources": [],
                "examples": [],
            }
            bucket[norm_key] = entry

        acc_cur = entry.get("accepts", 0)
        rej_cur = entry.get("rejects", 0)
        acc_int = acc_cur if isinstance(acc_cur, int) and not isinstance(acc_cur, bool) else 0
        rej_int = rej_cur if isinstance(rej_cur, int) and not isinstance(rej_cur, bool) else 0
        if outcome == "accept":
            entry["accepts"] = acc_int + 1
        else:
            entry["rejects"] = rej_int + 1

        src = str(source_id or "").strip() or (f"run:{run_id}" if run_id else "unknown")
        srcs = entry.setdefault("distinct_sources", [])
        if isinstance(srcs, list) and src not in srcs and len(srcs) < 50:
            srcs.append(src)

        ex = trim_word_boundary(str(example or "").strip(), 120)
        exs = entry.setdefault("examples", [])
        if ex and isinstance(exs, list) and ex not in exs and len(exs) < 3:
            exs.append(ex)

        if run_id:
            entry["last_run"] = run_id
        if payload and (outcome == "accept" or not isinstance(entry.get("payload"), dict)):
            cur_p = entry.get("payload")
            if not isinstance(cur_p, dict):
                cur_p = {}
            cur_p.update(payload)
            entry["payload"] = cur_p

        self._mutation_seq += 1
        return _recompute_status(entry, policy, protected=(norm_key in protected_keys))

    def record_channel_metric(self, pipeline: str, channel: str, *, outcome: str) -> None:
        if not channel:
            return
        if outcome not in ("accepted", "nikud_only", "rejected"):
            raise ValueError(f"Invalid channel outcome {outcome!r}")
        p_metrics = self.doc.setdefault("channel_metrics", {}).setdefault(pipeline, {})
        rec = p_metrics.get(channel)
        if not isinstance(rec, dict):
            rec = {"accepted": 0, "nikud_only": 0, "rejected": 0}
            p_metrics[channel] = rec
        rec[outcome] = int(rec.get(outcome, 0)) + 1

    def resolve_gold_doc(self) -> GoldOverridesDocument:
        if self._gold_doc_override is not None:
            return self._gold_doc_override
        from .gold_overrides import load_gold_overrides

        return load_gold_overrides(learning_path=self.path)

    def get_active_set(self, pipeline: str, list_name: str) -> set[str]:
        from .gold_overrides import overlay_gold_active_set

        bucket = self.doc.get("pipelines", {}).get(pipeline, {}).get(list_name, {})
        emp = (
            {k for k, ent in bucket.items() if isinstance(ent, dict) and ent.get("status") in ("promoted", "pinned")}
            if isinstance(bucket, dict)
            else set()
        )
        return overlay_gold_active_set(pipeline, list_name, emp, gold_doc=self.resolve_gold_doc())

    def get_active_payloads(self, pipeline: str, list_name: str) -> dict[str, dict[str, Any]]:
        from .gold_overrides import overlay_gold_active_payloads

        bucket = self.doc.get("pipelines", {}).get(pipeline, {}).get(list_name, {})
        emp: dict[str, dict[str, Any]] = {}
        if isinstance(bucket, dict):
            for k, ent in bucket.items():
                if isinstance(ent, dict) and ent.get("status") in ("promoted", "pinned"):
                    pay = ent.get("payload")
                    if isinstance(pay, dict):
                        emp[k] = dict(pay)
        return overlay_gold_active_payloads(pipeline, list_name, emp, gold_doc=self.resolve_gold_doc())

    def reset_nikud_collocations_and_normalize_surfaces(self) -> None:
        """Clear `nikud.learned_collocation_rules` and normalize SI-1452 surface combining marks on nikud payloads."""
        from .hebrew_text import normalize_pointed_hebrew_surface

        pipelines = self.doc.get("pipelines")
        if not isinstance(pipelines, dict):
            return
        nk_pipe = pipelines.get("nikud")
        if not isinstance(nk_pipe, dict):
            return
        from .hebrew_norm import is_phonologically_impossible_nikud

        colloc_b = nk_pipe.get("learned_collocation_rules")
        if isinstance(colloc_b, dict):
            colloc_b.clear()
        mal_b = nk_pipe.get("learned_malformed_repairs")
        if isinstance(mal_b, dict):
            stale_mal = [
                mk
                for mk, ment in mal_b.items()
                if isinstance(ment, dict)
                and isinstance(ment.get("payload"), dict)
                and not is_phonologically_impossible_nikud(str(ment["payload"].get("bad_pointed") or ""))
            ]
            for mk in stale_mal:
                del mal_b[mk]
        for b_nm in ("learned_unigram_canonicals", "learned_bigram_overrides"):
            b_map = nk_pipe.get(b_nm)
            if isinstance(b_map, dict):
                stale_trunc_keys: list[str] = []
                for bk_k, ent in b_map.items():
                    if isinstance(ent, dict):
                        pay = ent.get("payload")
                        if isinstance(pay, dict) and isinstance(pay.get("target_pointed"), str):
                            norm_tp = normalize_pointed_hebrew_surface(pay["target_pointed"])
                            if _has_dangling_truncation_vowel(norm_tp):
                                stale_trunc_keys.append(bk_k)
                            else:
                                pay["target_pointed"] = norm_tp
                for bk_k in stale_trunc_keys:
                    del b_map[bk_k]

    def record_empirical_learner_observation(
        self,
        list_name: str,
        key: str,
        *,
        outcome: str = "accept",
        source_id: str = "",
        run_id: str = "",
        example: str = "",
        payload: dict[str, Any] | None = None,
    ) -> tuple[str, str]:
        """Record a run-idempotent empirical corpus observation into the `empirical_learners` pipeline."""
        norm_key = str(key or "").strip()
        if not norm_key:
            return "observing", "observing"
        if list_name == "contextual_rt_expansions" and outcome == "accept" and isinstance(payload, Mapping):
            p_abbr = str(payload.get("abbr") or "")
            p_exp = str(payload.get("expanded_he") or "")
            if not is_plausible_rt_expansion(p_abbr, p_exp, learning_path=self.path):
                return "observing", "observing"
        emp_run_token = f"{list_name}::{norm_key}::{source_id}::{run_id}" if run_id else ""
        if emp_run_token and self.has_applied_run("empirical_learners", emp_run_token):
            bucket = self.doc.get("pipelines", {}).get("empirical_learners", {}).get(list_name, {})
            ent = bucket.get(norm_key) if isinstance(bucket, Mapping) else None
            cur_st = str(ent.get("status") or "observing") if isinstance(ent, Mapping) else "observing"
            return cur_st, cur_st
        res = self.record_observation(
            "empirical_learners",
            list_name,
            norm_key,
            outcome=outcome,
            source_id=source_id,
            run_id=run_id,
            example=example,
            payload=payload,
        )
        if emp_run_token:
            self.mark_run_applied("empirical_learners", emp_run_token)
        return res

    def pin(
        self,
        pipeline: str,
        list_name: str,
        key: str,
        *,
        payload: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        _ = PIPELINE_POLICIES[pipeline][list_name]
        norm_key = str(key or "").strip()
        if not norm_key:
            raise ValueError("Cannot pin an empty key")
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {"accepts": 0, "rejects": 0, "distinct_sources": [], "examples": []}
            bucket[norm_key] = entry
        entry["status"] = "pinned"
        if payload:
            raw_p = entry.get("payload")
            cur_p: dict[str, Any] = dict(raw_p) if isinstance(raw_p, dict) else {}
            cur_p.update(payload)
            entry["payload"] = cur_p
        if note:
            entry["note"] = note
        entry["pinned_at"] = _utc_now()
        self._mutation_seq += 1
        return entry

    def revoke(self, pipeline: str, list_name: str, key: str, *, note: str = "") -> dict[str, Any]:
        _ = PIPELINE_POLICIES[pipeline][list_name]
        norm_key = str(key or "").strip()
        if not norm_key:
            raise ValueError("Cannot revoke an empty key")
        bucket = self.doc["pipelines"][pipeline][list_name]
        entry = bucket.get(norm_key)
        if not isinstance(entry, dict):
            entry = {"accepts": 0, "rejects": 0, "distinct_sources": [], "examples": []}
            bucket[norm_key] = entry
        entry["status"] = "revoked"
        if note:
            entry["note"] = note
        entry["revoked_at"] = _utc_now()
        self._mutation_seq += 1
        return entry

    def detect_channel_drift(self, *, min_samples: int = 20, min_precision: float = 0.15) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        for pname, ch_map in sorted(self.doc.get("channel_metrics", {}).items()):
            for ch_name, rec in sorted(ch_map.items()):
                acc = int(rec.get("accepted", 0))
                nk = int(rec.get("nikud_only", 0))
                rej = int(rec.get("rejected", 0))
                tot = acc + nk + rej
                if tot < min_samples:
                    continue
                prec = (acc + nk) / tot
                if prec < min_precision:
                    alerts.append(
                        {
                            "pipeline": pname,
                            "channel": ch_name,
                            "total": tot,
                            "positive": acc + nk,
                            "rejected": rej,
                            "precision": round(prec, 4),
                        }
                    )
        return alerts

    def compact_store(
        self,
        *,
        max_observing_examples: int = 1,
        prune_singleton_observing: bool = True,
        protected_keys_by_bucket: Mapping[tuple[str, str], set[str] | frozenset[str]] | None = None,
    ) -> dict[str, int]:
        """Re-evaluate promotion policies, prune low-signal observing singletons, and cap observing examples."""
        pruned_entries = 0
        demoted_entries = 0
        trimmed_examples = 0
        prot_map = protected_keys_by_bucket or {}
        preserve_observing_pipelines = {"detector_recall", "citation_actions", "obligation_ledger"}
        # Normalize legacy `<mid>|<seg>||<sref>` keys in `parallel.rejected_pairs` to `<mid>|<sref>`
        par_rej = (self.doc.get("pipelines") or {}).get("parallel", {}).get("rejected_pairs")
        if isinstance(par_rej, dict):
            for raw_k in list(par_rej.keys()):
                if "||" in raw_k and "|" in raw_k:
                    mid_part, rhs_part = raw_k.split("|", 1)
                    norm_k = make_parallel_pair_key(mid_part, rhs_part)
                    old_ent = par_rej.pop(raw_k)
                    if norm_k != raw_k and isinstance(old_ent, dict):
                        if norm_k in par_rej and isinstance(par_rej[norm_k], dict):
                            dst = par_rej[norm_k]
                            dst["accepts"] = int(dst.get("accepts", 0) or 0) + int(old_ent.get("accepts", 0) or 0)
                            dst["rejects"] = int(dst.get("rejects", 0) or 0) + int(old_ent.get("rejects", 0) or 0)
                            dst["sources"] = sorted(set(dst.get("sources") or []) | set(old_ent.get("sources") or []))
                        else:
                            par_rej[norm_k] = old_ent
        for pname, lists in PIPELINE_POLICIES.items():
            pnode = self.doc.get("pipelines", {}).get(pname, {})
            if not isinstance(pnode, dict):
                continue
            for lname, policy in lists.items():
                bucket = pnode.get(lname)
                if not isinstance(bucket, dict):
                    continue
                prot_keys = prot_map.get((pname, lname), frozenset())
                for k in list(bucket.keys()):
                    ent = bucket[k]
                    if not isinstance(ent, dict):
                        del bucket[k]
                        pruned_entries += 1
                        continue
                    prev_st, new_st = _recompute_status(ent, policy, protected=(k in prot_keys))
                    # Only prune true zero-signal observing entries (both counts zero) or strictly
                    # one-sided buckets explicitly allowlisted; preserve counter-evidence on two-sided buckets.
                    one_sided_zero_prune_buckets = {
                        ("vague", "learned_collective_cues"),
                    }
                    if new_st == "observing" and k not in prot_keys and pname not in preserve_observing_pipelines:
                        acc_n = int(ent.get("accepts", 0) or 0)
                        rej_n = int(ent.get("rejects", 0) or 0)
                        if (acc_n + rej_n) == 0:
                            del bucket[k]
                            pruned_entries += 1
                            continue
                        if (pname, lname) in one_sided_zero_prune_buckets and (
                            (policy.mode == "accept" and acc_n == 0) or (policy.mode == "reject" and rej_n == 0)
                        ):
                            del bucket[k]
                            pruned_entries += 1
                            continue
                    if prev_st == "promoted" and new_st != "promoted":
                        demoted_entries += 1
                    if new_st == "observing":
                        tot = int(ent.get("accepts", 0)) + int(ent.get("rejects", 0))
                        if (
                            prune_singleton_observing
                            and tot <= 1
                            and k not in prot_keys
                            and pname not in preserve_observing_pipelines
                        ):
                            del bucket[k]
                            pruned_entries += 1
                            continue
                        exs = ent.get("examples")
                        if isinstance(exs, list) and len(exs) > max_observing_examples:
                            ent["examples"] = exs[:max_observing_examples]
                            trimmed_examples += 1
        if pruned_entries or demoted_entries or trimmed_examples:
            self._mutation_seq += 1
        return {
            "pruned_entries": pruned_entries,
            "demoted_entries": demoted_entries,
            "trimmed_examples": trimmed_examples,
        }

    def summary_report(self) -> dict[str, Any]:
        pipelines_summary: dict[str, Any] = {}
        for pname, lists in PIPELINE_POLICIES.items():
            list_stats: dict[str, Any] = {}
            for lname in lists:
                bucket = self.doc["pipelines"][pname][lname]
                counts: dict[str, Any] = {"promoted": 0, "pinned": 0, "revoked": 0, "observing": 0}
                eff_rates: list[float] = []
                for ent in bucket.values():
                    st = ent.get("status", "observing") if isinstance(ent, dict) else "observing"
                    counts[st] = int(counts.get(st, 0)) + 1
                    if isinstance(ent, dict) and st in ("promoted", "pinned"):
                        if (int(ent.get("accepts", 0) or 0) + int(ent.get("rejects", 0) or 0)) > 0:
                            eff_rates.append(entry_effective_rate(pname, lname, ent))
                if eff_rates:
                    counts["mean_effective_rate"] = round(sum(eff_rates) / len(eff_rates), 4)
                list_stats[lname] = counts
            pipelines_summary[pname] = {
                "applied_runs": list(self.doc.get("applied_runs", {}).get(pname, [])),
                "lists": list_stats,
                "channels": dict(sorted(self.doc.get("channel_metrics", {}).get(pname, {}).items())),
            }
        return {
            "path": str(self.path),
            "updated_at": self.doc.get("updated_at"),
            "pipelines": pipelines_summary,
            "drift_alerts": self.detect_channel_drift(),
        }

    def record_handler_outcome(
        self,
        handler_name: str,
        *,
        accepted: bool,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
    ) -> tuple[str, str]:
        """Track precision of a `citation_actions` repair handler for Tier D -> Tier B auto-degradation."""
        return self.record_observation(
            "citation_actions",
            "action_handler_precision",
            handler_name,
            outcome=("accept" if accepted else "reject"),
            source_id=source_id,
            run_id=run_id,
            example=example,
        )

    def should_degrade_handler(
        self,
        handler_name: str,
        *,
        min_samples: int = 4,
        min_precision: float = 0.70,
    ) -> bool:
        """True when a deterministic/retrieval handler fell below `min_precision` and must escalate to Tier B."""
        bucket = self.doc.get("pipelines", {}).get("citation_actions", {}).get("action_handler_precision", {})
        entry = bucket.get(str(handler_name or "").strip())
        if not isinstance(entry, dict):
            return False
        if entry.get("status") == "revoked":
            return True
        if entry.get("status") == "pinned":
            return False
        acc = int(entry.get("accepts", 0))
        rej = int(entry.get("rejects", 0))
        tot = acc + rej
        if tot < min_samples:
            return False
        return (acc / tot) < min_precision

    def get_obligation_threshold(self, key: str, default: float) -> float:
        """Read an adaptive obligation threshold (e.g. `register_idiom_min_df`) from active payloads."""
        payloads = self.get_active_payloads("obligation_ledger", "obligation_thresholds")
        pay = payloads.get(key)
        if isinstance(pay, dict) and isinstance(pay.get("value"), (int, float)):
            return float(pay["value"])
        return float(default)

    def record_detector_recall(
        self,
        defect_class: str,
        *,
        detected: bool,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
    ) -> tuple[str, str]:
        """Track per-defect-class recall when ingesting user reports or regression canaries."""
        run_tok = f"{run_id}:{defect_class}:{source_id}" if run_id else ""
        if run_tok and self.has_applied_run("detector_recall", run_tok):
            cur_ent = self.doc["pipelines"]["detector_recall"]["class_recall"].get(str(defect_class or "").strip(), {})
            cur_st = str(cur_ent.get("status") or "observing") if isinstance(cur_ent, dict) else "observing"
            return cur_st, cur_st
        res = self.record_observation(
            "detector_recall",
            "class_recall",
            defect_class,
            outcome=("accept" if detected else "reject"),
            source_id=source_id,
            run_id=run_id,
            example=example,
        )
        if run_tok:
            self.mark_run_applied("detector_recall", run_tok)
        return res

    def record_zone_feedback(
        self,
        run_id: str,
        outcomes: Sequence[ZoneCompatibilityOutcome | Mapping[str, Any]],
    ) -> dict[str, int]:
        """Record Canary-verified citation-zone cue & category compatibility outcomes."""
        if run_id and self.has_applied_run("citation_zone", run_id):
            return {"recorded": 0, "skipped_already_applied": 1}

        recorded = 0
        for raw in outcomes:
            out = raw if isinstance(raw, ZoneCompatibilityOutcome) else ZoneCompatibilityOutcome.model_validate(raw)
            zone_id = str(out.zone_id).strip()
            if not zone_id:
                continue
            outcome_str = "accept" if out.accepted else "reject"
            cue_clean = norm_quotes(strip_diacritics(out.cue_tok)).strip(".,;:?!()[]")
            if cue_clean and zone_id not in ("opening", "discourse"):
                self.record_observation(
                    "citation_zone",
                    "learned_zone_cues",
                    f"{zone_id}::{cue_clean}",
                    outcome=outcome_str,
                    source_id=out.maamar_id,
                    run_id=run_id,
                    payload={"zone_id": zone_id, "cue": cue_clean},
                    example=out.sefaria_ref,
                )
            cat = str(out.category or "").strip()
            if cat:
                pair_key = f"{zone_id}=>{cat}"
                primary_list = "learned_zone_ref_compat" if outcome_str == "accept" else "rejected_zone_ref_pairs"
                counter_list = "rejected_zone_ref_pairs" if outcome_str == "accept" else "learned_zone_ref_compat"
                self.record_observation(
                    "citation_zone",
                    primary_list,
                    pair_key,
                    outcome=outcome_str,
                    source_id=out.maamar_id,
                    run_id=run_id,
                    payload={"zone_id": zone_id, "category": cat},
                    example=out.sefaria_ref,
                )
                if pair_key in self.doc["pipelines"]["citation_zone"][counter_list]:
                    self.record_observation(
                        "citation_zone",
                        counter_list,
                        pair_key,
                        outcome=outcome_str,
                        source_id=out.maamar_id,
                        run_id=run_id,
                        payload={"zone_id": zone_id, "category": cat},
                        example=out.sefaria_ref,
                    )
            recorded += 1
        if run_id:
            self.mark_run_applied("citation_zone", run_id)
        return {"recorded": recorded, "skipped_already_applied": 0}

    def get_learned_zone_cues(self) -> dict[str, set[str]]:
        """Return `{zone_id: {promoted_or_pinned_cues...}}` from `citation_zone.learned_zone_cues`."""
        out: dict[str, set[str]] = defaultdict(set)
        payloads = self.get_active_payloads("citation_zone", "learned_zone_cues")
        for key in self.get_active_set("citation_zone", "learned_zone_cues"):
            pay = payloads.get(key) or {}
            zid = str(pay.get("zone_id") or "").strip()
            cue = str(pay.get("cue") or "").strip()
            if (not zid or not cue) and "::" in key:
                zid, cue = key.split("::", 1)
            if zid and cue:
                out[zid].add(cue)
        return dict(out)

    def get_learned_zone_compat(self) -> dict[str, set[str]]:
        """Return `{zone_id: {promoted_categories...}}` from `citation_zone.learned_zone_ref_compat`."""
        out: dict[str, set[str]] = defaultdict(set)
        for key in self.get_active_set("citation_zone", "learned_zone_ref_compat"):
            if "=>" in key:
                zid, cat = key.split("=>", 1)
                if zid and cat:
                    out[zid].add(cat)
        return dict(out)

    def get_rejected_zone_pairs(self) -> set[tuple[str, str]]:
        """Return `{(zone_id, category), ...}` from `citation_zone.rejected_zone_ref_pairs`."""
        out: set[tuple[str, str]] = set()
        for key in self.get_active_set("citation_zone", "rejected_zone_ref_pairs"):
            if "=>" in key:
                zid, cat = key.split("=>", 1)
                if zid and cat:
                    out.add((zid, cat))
        return out

    def get_learned_left_edge_particles(self) -> frozenset[str]:
        """Return active prefix-free Hebrew/Aramaic left-edge polarity/clause particle stems."""
        promoted = self.get_active_set("span_alignment", "learned_left_edge_particles")
        suppressed = self.get_active_set("span_alignment", "suppressed_left_edge_particles")
        return frozenset((BASE_LEFT_EDGE_POLARITY_STEMS | promoted) - suppressed)

    def get_learned_right_edge_particles(self) -> frozenset[str]:
        """Return active Hebrew/Aramaic right-edge clitic/pronoun/particle tokens."""
        promoted = self.get_active_set("span_alignment", "learned_right_edge_particles")
        suppressed = self.get_active_set("span_alignment", "suppressed_right_edge_particles")
        return frozenset((BASE_RIGHT_EDGE_PARTICLE_STEMS | promoted) - suppressed)

    def get_learned_dangling_angle_tails(self) -> frozenset[str]:
        """Return active prefix-free trailing tokens learned as incomplete angle-label endings."""
        return frozenset(self.get_active_set("span_alignment", "learned_dangling_angle_tails"))

    def record_span_alignment_feedback(
        self,
        run_id: str,
        outcomes: Sequence[SpanEdgeFeedback],
    ) -> int:
        """Record adaptive feedback for left-edge span particles and dangling angle tails."""
        if run_id and self.has_applied_run("span_alignment", run_id):
            return 0
        recorded = 0
        for item in outcomes:
            raw_tok = _strip_edge_punct(norm_quotes(strip_diacritics(item.particle_stem)))
            if (
                item.kind == "right_edge_particle"
                or raw_tok in BASE_LEFT_EDGE_POLARITY_STEMS
                or raw_tok in BASE_RIGHT_EDGE_PARTICLE_STEMS
                or raw_tok in _ARAMAIC_SHORT_POLARITY_SEEDS
            ):
                stem = raw_tok
            else:
                stem = strip_proclitics(raw_tok, max_strip=1, min_stem_len=2)
            if len(stem) < 2 or not re.fullmatch(r"[א-ת]+", stem):
                continue
            example = trim_word_boundary(item.example_context_he, 120) if item.example_context_he else ""
            if item.kind == "dangling_angle_tail":
                self.record_observation(
                    "span_alignment",
                    "learned_dangling_angle_tails",
                    stem,
                    outcome="accept" if item.accepted else "reject",
                    source_id=item.maamar_id,
                    run_id=run_id,
                    example=example,
                )
            elif item.kind == "right_edge_particle":
                outcome_str = "accept" if item.accepted else "reject"
                primary_sp = (
                    "learned_right_edge_particles" if outcome_str == "accept" else "suppressed_right_edge_particles"
                )
                counter_sp = (
                    "suppressed_right_edge_particles" if outcome_str == "accept" else "learned_right_edge_particles"
                )
                self.record_observation(
                    "span_alignment",
                    primary_sp,
                    stem,
                    outcome=outcome_str,
                    source_id=item.maamar_id,
                    run_id=run_id,
                    example=example,
                )
                if stem in self.doc["pipelines"]["span_alignment"][counter_sp]:
                    self.record_observation(
                        "span_alignment",
                        counter_sp,
                        stem,
                        outcome=outcome_str,
                        source_id=item.maamar_id,
                        run_id=run_id,
                        example=example,
                    )
            else:
                outcome_str = "accept" if item.accepted else "reject"
                primary_sp = (
                    "learned_left_edge_particles" if outcome_str == "accept" else "suppressed_left_edge_particles"
                )
                counter_sp = (
                    "suppressed_left_edge_particles" if outcome_str == "accept" else "learned_left_edge_particles"
                )
                self.record_observation(
                    "span_alignment",
                    primary_sp,
                    stem,
                    outcome=outcome_str,
                    source_id=item.maamar_id,
                    run_id=run_id,
                    example=example,
                )
                if stem in self.doc["pipelines"]["span_alignment"][counter_sp]:
                    self.record_observation(
                        "span_alignment",
                        counter_sp,
                        stem,
                        outcome=outcome_str,
                        source_id=item.maamar_id,
                        run_id=run_id,
                        example=example,
                    )
            recorded += 1
        if run_id:
            self.mark_run_applied("span_alignment", run_id)
        return recorded

    def record_hard_negative_canary(self, record: HardNegativeCanaryRecord, *, run_id: str) -> None:
        """Persist a verified false-positive citation trap for future Blind Mashgiach Canary pools."""
        key = make_core_pair_key(record.anchor_text, record.bad_sefaria_ref)
        self.record_observation(
            "core_citation",
            "hard_negative_canaries",
            key,
            outcome="reject",
            source_id=record.maamar_id,
            run_id=run_id,
            example=trim_word_boundary(record.example_context_he or record.anchor_text, 160),
            payload=record.model_dump(),
        )

    def get_hard_negative_canaries(self, *, limit: int = 100) -> list[HardNegativeCanaryRecord]:
        """Return active hard-negative Canary trap records (sorted by key for determinism)."""
        payloads = self.get_active_payloads("core_citation", "hard_negative_canaries")
        out: list[HardNegativeCanaryRecord] = []
        for _key, pay in sorted(payloads.items()):
            try:
                out.append(HardNegativeCanaryRecord.model_validate(pay))
            except ValidationError as exc:
                log.debug("Skipping invalid hard_negative_canary payload %r: %s", _key, exc)
            if len(out) >= limit:
                break
        return out

    def get_learned_discourse_breaks(self) -> set[str]:
        """Return active promoted/pinned discourse-break phrases."""
        return self.get_active_set("citation_zone", "learned_discourse_breaks")

    def record_coordinated_authority_pair(
        self,
        ref_a: str,
        ref_b: str,
        *,
        cue_pair: str = "",
        source_id: str = "",
        run_id: str = "",
    ) -> str:
        """Record a verified coordinated dual-authority locus pair (`ובזוה"ק ובאר"י ז"ל`, `ברש"י וברמב"ן`)."""
        ra = str(ref_a or "").strip()
        rb = str(ref_b or "").strip()
        if not ra or not rb or ra == rb:
            return ""
        r1, r2 = sorted((ra, rb))
        key = f"{r1}<=>{r2}"
        self.record_observation(
            "core_citation",
            "coordinated_authority_pairs",
            key,
            outcome="accept",
            source_id=source_id,
            run_id=run_id,
            example=trim_word_boundary(f"{cue_pair}: {key}" if cue_pair else key, 140),
            payload={"ref_a": r1, "ref_b": r2, "cue_pair": str(cue_pair or "").strip()},
        )
        return key

    def get_coordinated_pair_partners(self, anchor_refs: Sequence[str] | set[str]) -> set[str]:
        """Return partner `sefaria_ref`s promoted in `core_citation.coordinated_authority_pairs` for `anchor_refs`."""
        anchors = {str(r).strip() for r in anchor_refs if str(r).strip()}
        if not anchors:
            return set()
        partners: set[str] = set()
        for pay in self.get_active_payloads("core_citation", "coordinated_authority_pairs").values():
            ra = str(pay.get("ref_a") or "").strip()
            rb = str(pay.get("ref_b") or "").strip()
            if ra in anchors and rb and rb not in anchors:
                partners.add(rb)
            elif rb in anchors and ra and ra not in anchors:
                partners.add(ra)
        return partners

    def record_anaphoric_section_cue(
        self,
        cue_token: str,
        *,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
    ) -> tuple[str, str]:
        """Record a verified anaphoric section-locator token (`במקומו`, `במועדו`, `בשעתו`) in `selfref`."""
        clean = norm_quotes(strip_diacritics(cue_token or "")).strip(".,;:?!()[]{}\"'")
        if len(clean) < 4 or not re.fullmatch(r"[א-ת]+", clean):
            return "observing", "observing"
        return self.record_observation(
            "selfref",
            "anaphoric_section_cues",
            clean,
            outcome="accept",
            source_id=source_id,
            run_id=run_id,
            example=trim_word_boundary(example or clean, 120),
        )

    def get_learned_anaphoric_section_cues(self) -> frozenset[str]:
        """Return active anaphoric section-locator tokens (`BASE_ANAPHORIC_SECTION_CUES` + promoted)."""
        return frozenset(BASE_ANAPHORIC_SECTION_CUES | self.get_active_set("selfref", "anaphoric_section_cues"))

    def get_cocitation_partners(self, anchor_refs: Sequence[str] | set[str], *, section_id: str = "") -> set[str]:
        """Return target `sefaria_ref`s co-cited with `anchor_refs` in promoted `empirical_learners.cocitation_priors`."""
        anchors = {str(r).strip() for r in anchor_refs if str(r).strip()}
        if not anchors:
            return set()
        sec_norm = str(section_id or "").strip().lower()
        partners: set[str] = set()
        for pay in self.get_active_payloads("empirical_learners", "cocitation_priors").values():
            p_sec = str(pay.get("section_id") or "").strip().lower()
            if sec_norm and p_sec and p_sec != sec_norm:
                continue
            ref_a = str(pay.get("ref_a") or "").strip()
            ref_b = str(pay.get("ref_b") or "").strip()
            if ref_a in anchors and ref_b and ref_b not in anchors:
                partners.add(ref_b)
            elif ref_b in anchors and ref_a and ref_a not in anchors:
                partners.add(ref_a)
        return partners

    def get_boundary_pmi_closers(self, *, min_pmi: float = 1.8) -> frozenset[str]:
        """Return high-PMI closing delimiter tokens (`"`/`'` abbreviations or function/break tokens) from `boundary_pmi_delimiters`."""
        out: set[str] = set()
        for pay in self.get_active_payloads("empirical_learners", "boundary_pmi_delimiters").values():
            if str(pay.get("kind") or "") != "closing_delimiter":
                continue
            pmi_raw = pay.get("pmi")
            pmi_val = float(pmi_raw) if isinstance(pmi_raw, (int, float)) and not isinstance(pmi_raw, bool) else 0.0
            tok = norm_quotes(strip_diacritics(str(pay.get("token") or ""))).strip()
            if pmi_val < min_pmi or not tok:
                continue
            if '"' in tok or "'" in tok or tok in STOPWORDS_HE:
                out.add(tok)
        return frozenset(out)

    def get_learned_witness_upgrades(self) -> dict[str, str]:
        """Return `{old_ref: new_ref}` from promoted/pinned `core_citation.learned_witness_upgrades`."""
        out: dict[str, str] = {}
        payloads = self.get_active_payloads("core_citation", "learned_witness_upgrades")
        for key in self.get_active_set("core_citation", "learned_witness_upgrades"):
            pay = payloads.get(key) or {}
            old_r = str(pay.get("old_ref") or "").strip()
            new_r = str(pay.get("new_ref") or "").strip()
            if (not old_r or not new_r) and "=>" in key:
                old_r, new_r = (p.strip() for p in key.split("=>", 1))
            if old_r and new_r and old_r != new_r:
                out[old_r] = new_r
        return out

    def record_witness_upgrade(
        self,
        old_ref: str,
        new_ref: str,
        *,
        anchor_text: str = "",
        source_id: str = "",
        run_id: str = "",
    ) -> None:
        """Record a verified secondary/wrong-locus -> primary witness upgrade + hard-negative canary."""
        old_s = str(old_ref or "").strip()
        new_s = str(new_ref or "").strip()
        if not old_s or not new_s or old_s == new_s:
            return
        key = make_witness_upgrade_key(old_s, new_s)
        self.record_observation(
            "core_citation",
            "learned_witness_upgrades",
            key,
            outcome="accept",
            source_id=source_id,
            run_id=run_id,
            example=trim_word_boundary(anchor_text or key, 120),
            payload={"old_ref": old_s, "new_ref": new_s},
        )
        if anchor_text.strip() and source_id:
            self.record_hard_negative_canary(
                HardNegativeCanaryRecord(
                    anchor_text=trim_word_boundary(anchor_text.strip(), 120),
                    bad_sefaria_ref=old_s,
                    maamar_id=source_id,
                    defect_class="witness_upgrade_superseded",
                    example_context_he=f"{old_s} -> {new_s}",
                ),
                run_id=run_id or "witness_upgrade",
            )

    def _normalize_phrase_sig(self, phrase_text: str) -> str:
        from .hebrew_norm import expand_search_abbreviations, fold_final_letters, norm_search_text, strip_proclitics

        cleaned = norm_search_text(expand_search_abbreviations(strip_diacritics(phrase_text or "")))
        stems: list[str] = []
        for tok in cleaned.split():
            if len(tok) < 2 or tok in STOPWORDS_HE:
                continue
            stems.append(fold_final_letters(strip_proclitics(tok, max_strip=2, min_stem_len=3)))
        return " ".join(stems)

    def is_non_citational_phrase(self, phrase_text: str) -> bool:
        """True if `phrase_text` matches an active suppressed non-citational prose/glue pattern."""
        sig = self._normalize_phrase_sig(phrase_text)
        if not sig:
            return False
        active_phrases = self.get_active_set("core_citation", "non_citational_phrases")
        if sig in active_phrases:
            return True
        toks = sig.split()
        if len(toks) >= 3:
            active_templates = self.get_active_set("core_citation", "non_citational_templates")
            for idx in range(len(toks)):
                masked = " ".join(toks[:idx] + ["<X>"] + toks[idx + 1 :])
                if masked in active_templates:
                    return True
        return False

    def revoke_non_citational_phrase(
        self,
        phrase_text: str,
        *,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
        record_template: bool = True,
    ) -> str:
        """Track 1 revocation: mark prose/boilerplate non-citational globally for quote-memory purge."""
        sig = self._normalize_phrase_sig(phrase_text)
        if not sig:
            return ""
        self.record_observation(
            "core_citation",
            "non_citational_phrases",
            sig,
            outcome="reject",
            source_id=source_id,
            run_id=run_id,
            example=example or trim_word_boundary(phrase_text, 100),
            payload={"sample_he": trim_word_boundary(phrase_text, 120)},
        )
        toks = sig.split()
        if record_template and len(toks) >= 4:
            # Generalize the middle or last content slot to catch `אלא שזכה <X> ונטלו` / `וזה הי' מדתו של <X>`
            slot_idx = len(toks) - 2 if len(toks) >= 4 else len(toks) - 1
            tpl = " ".join(toks[:slot_idx] + ["<X>"] + toks[slot_idx + 1 :])
            self.record_observation(
                "core_citation",
                "non_citational_templates",
                tpl,
                outcome="reject",
                source_id=source_id,
                run_id=run_id,
                example=example or trim_word_boundary(phrase_text, 100),
            )
        return sig

    def archive_off_topic_expounder(
        self,
        base_ref: str,
        related_ref: str,
        *,
        graph_conn: Any,
        q_delta: Any = None,
        edge_kind: str = "expounds_primary",
    ) -> bool:
        """Track 2 revocation: keep real Torah commentary in `citation_graph.sqlite` with updated `neg_proto_vec`."""
        from . import citation_graph as cg

        return cg.record_edge_feedback(
            graph_conn,
            base_ref,
            related_ref,
            edge_kind,
            q_delta,
            accepted=False,
        )

    def get_work_unattributed_precision(self, work_key: str) -> tuple[float, int]:
        """Return `(beta_binomial_posterior, total_observations)` for unattributed hits on `work_key`."""
        bucket = self.doc.get("pipelines", {}).get("core_citation", {}).get("work_unattributed_precision", {})
        entry = bucket.get(str(work_key or "").strip())
        if not isinstance(entry, dict):
            return 0.5, 0
        if entry.get("status") == "revoked":
            return 0.0, int(entry.get("accepts", 0)) + int(entry.get("rejects", 0))
        if entry.get("status") == "pinned":
            return 1.0, int(entry.get("accepts", 0)) + int(entry.get("rejects", 0))
        acc = int(entry.get("accepts", 0))
        rej = int(entry.get("rejects", 0))
        tot = acc + rej
        posterior = (acc + 1.0) / (tot + 2.0)
        return round(posterior, 4), tot

    def record_work_unattributed_outcome(
        self,
        work_key: str,
        *,
        accepted: bool,
        source_id: str = "",
        run_id: str = "",
        example: str = "",
    ) -> tuple[str, str]:
        """Track per-work precision when a work matches without an explicit attribution cue."""
        return self.record_observation(
            "core_citation",
            "work_unattributed_precision",
            str(work_key or "").strip(),
            outcome=("accept" if accepted else "reject"),
            source_id=source_id,
            run_id=run_id,
            example=example,
        )

    def lookup_paraphrase_redirect(self, phrase_text: str) -> str | None:
        """Return canonical primary `sefaria_ref` if a Rabbinic paraphrase redirect is active."""
        sig = self._normalize_phrase_sig(phrase_text)
        if not sig:
            return None
        pay = self.get_active_payloads("core_citation", "paraphrase_to_primary_redirects").get(sig)
        if isinstance(pay, dict) and pay.get("canonical_ref"):
            return str(pay["canonical_ref"])
        return None

    def record_paraphrase_redirect(
        self,
        phrase_text: str,
        canonical_ref: str,
        *,
        source_id: str = "",
        run_id: str = "",
    ) -> str:
        """Record a verified Rabbinic paraphrase -> classical primary source redirect (>= 3 content stems)."""
        sig = self._normalize_phrase_sig(phrase_text)
        if not sig or not canonical_ref or len(sig.split()) < 3:
            return ""
        self.record_observation(
            "core_citation",
            "paraphrase_to_primary_redirects",
            sig,
            outcome="accept",
            source_id=source_id,
            run_id=run_id,
            payload={"canonical_ref": canonical_ref, "sample_he": trim_word_boundary(phrase_text, 120)},
            example=canonical_ref,
        )
        return sig

    def get_homonymous_title_prior(self, norm_title: str, cue_context: str) -> dict[str, Any] | None:
        """Return active homonymous title disambiguation prior `{preferred_work_id, blocked_work_ids}`."""
        key = f"{str(norm_title or '').strip()}::{str(cue_context or '').strip()}"
        pay = self.get_active_payloads("core_citation", "homonymous_title_priors").get(key)
        return dict(pay) if isinstance(pay, dict) else None

    def record_homonymous_title_prior(
        self,
        norm_title: str,
        cue_context: str,
        *,
        preferred_work_id: str,
        blocked_work_ids: list[str] | tuple[str, ...] = (),
        accepted: bool = True,
        source_id: str = "",
        run_id: str = "",
    ) -> str:
        """Record context-conditioned disambiguation prior for a colliding work title."""
        key = f"{str(norm_title or '').strip()}::{str(cue_context or '').strip()}"
        self.record_observation(
            "core_citation",
            "homonymous_title_priors",
            key,
            outcome=("accept" if accepted else "reject"),
            source_id=source_id,
            run_id=run_id,
            payload={
                "norm_title": norm_title,
                "cue_context": cue_context,
                "preferred_work_id": preferred_work_id,
                "blocked_work_ids": list(blocked_work_ids),
            },
            example=f"{key} -> {preferred_work_id}",
        )
        return key

    def record_rt_context_feedback(
        self,
        run_id: str,
        outcomes: Sequence[RTContextFeedback | Mapping[str, Any]],
    ) -> dict[str, int]:
        """Record contextual Rashei Tevos priors, irregular geresh exceptions, and suppressed geresh tokens."""
        if run_id and self.has_applied_run("rashei_tevos", run_id):
            return {"recorded": 0, "promoted": 0, "skipped_already_applied": 1}
        recorded = 0
        promoted = 0
        geresh_bucket = self.doc["pipelines"]["rashei_tevos"]["learned_geresh_exceptions"]
        from smlib.adaptive_patterns import get_effective_pattern_tokens

        eff_rt_idioms = get_effective_pattern_tokens("classical_rt_idioms", self)
        for raw in outcomes:
            fb = raw if isinstance(raw, RTContextFeedback) else RTContextFeedback.model_validate(raw)
            abbr_norm = norm_quotes(strip_diacritics(fb.abbr)).strip()
            exp_clean = fb.expanded_he.strip()
            if not abbr_norm:
                continue
            prev_c = _strip_edge_punct(fb.prev_tok)
            next_c = _strip_edge_punct(fb.next_tok)
            ex_snip = trim_word_boundary(fb.example or f"{prev_c} {abbr_norm} {next_c}", 120)

            # Explicit suppression of a bare numeral/letter geresh token (accepted=False with empty expansion)
            if not fb.accepted and not exp_clean and abbr_norm.endswith("'"):
                prev_st, new_st = self.record_observation(
                    "rashei_tevos",
                    "suppressed_geresh_tokens",
                    abbr_norm,
                    outcome="reject",
                    source_id=fb.maamar_id,
                    run_id=run_id,
                    example=ex_snip,
                )
                recorded += 1
                if prev_st != "promoted" and new_st == "promoted":
                    promoted += 1
                continue

            if not exp_clean:
                continue
            if fb.accepted and not is_plausible_rt_expansion(abbr_norm, exp_clean, active_rt_idioms=eff_rt_idioms):
                log.debug("Rejected implausible RT expansion %r -> %r (%s)", abbr_norm, exp_clean, fb.maamar_id)
                continue

            # Positive geresh expansion records counter-evidence against any prior auto-suppression
            sup_bucket = self.doc["pipelines"]["rashei_tevos"]["suppressed_geresh_tokens"]
            if fb.accepted and abbr_norm.endswith("'") and abbr_norm in sup_bucket:
                self.record_observation(
                    "rashei_tevos",
                    "suppressed_geresh_tokens",
                    abbr_norm,
                    outcome="accept",
                    source_id=fb.maamar_id,
                    run_id=run_id,
                    example=ex_snip,
                )

            obs = "accept" if fb.accepted else "reject"
            # Build exact + safely proclitic-stripped canonical pairs (never mutilate base acronyms like ב"ה, כמ"ש, בר', הבחי')
            abbr_exp_pairs: list[tuple[str, str]] = [(abbr_norm, exp_clean)]
            _poly_geresh_bases = ("פ'", "פי'", "בר'")
            if abbr_norm.endswith("'"):
                hit_poly = strip_proclitic_prefix(abbr_norm, _poly_geresh_bases, allow_leading_he_drop=False)
                if hit_poly is not None and hit_poly[0] and exp_clean.startswith(hit_poly[0]):
                    pf_p, base_p = hit_poly
                    if len(exp_clean) - len(pf_p) >= 2:
                        abbr_exp_pairs.append((base_p, exp_clean[len(pf_p) :]))
            elif '"' in abbr_norm and abbr_norm not in frozenset(
                {
                    'ב"ה',
                    'כמ"ש',
                    'מ"ש',
                    'ב"ד',
                    'ב"מ',
                    'ב"נ',
                    'ב"ח',
                    'ב"ב',
                    'ב"ק',
                    'כ"ג',
                    'כ"א',
                    'כ"ה',
                    'ה"ג',
                    'ה"ה',
                    'ל"ג',
                    'ש"ס',
                }
            ):
                q_pos = abbr_norm.find('"')
                for k in (3, 2, 1):
                    if (
                        q_pos >= k + 1
                        and len(abbr_norm) - k >= 3
                        and abbr_norm[k] not in ('"', "'")
                        and is_valid_proclitic_prefix(abbr_norm[:k])
                        and exp_clean.startswith(abbr_norm[:k])
                        and len(exp_clean) - k >= 3
                    ):
                        abbr_exp_pairs.append((abbr_norm[k:], exp_clean[k:]))
                        break

            keys_payloads: list[tuple[str, dict[str, str]]] = []
            for a_form, e_form in abbr_exp_pairs:
                if prev_c and len(prev_c) >= 2 and prev_c not in STOPWORDS_HE:
                    keys_payloads.append(
                        (
                            f"prev:{a_form}:{prev_c}->{e_form}",
                            {"direction": "prev", "abbr": a_form, "neighbor": prev_c, "expanded_he": e_form},
                        )
                    )
                if next_c and len(next_c) >= 2 and next_c not in STOPWORDS_HE:
                    keys_payloads.append(
                        (
                            f"next:{a_form}:{next_c}->{e_form}",
                            {"direction": "next", "abbr": a_form, "neighbor": next_c, "expanded_he": e_form},
                        )
                    )
            for rkey, pay in keys_payloads:
                prev_st, new_st = self.record_observation(
                    "rashei_tevos",
                    "learned_rt_context_priors",
                    rkey,
                    outcome=obs,
                    source_id=fb.maamar_id,
                    run_id=run_id,
                    example=ex_snip,
                    payload=pay,
                )
                recorded += 1
                if prev_st != "promoted" and new_st == "promoted":
                    promoted += 1

            # Dynamically learn monosemous irregular geresh expansions.
            # Never promote inherently polysemous/context-gated geresh stems (פ', פי', בר', ה', ע' + proclitics);
            # permanently revoke any key that exhibits conflicting accepted expansions so it cannot re-promote.
            _excluded_geresh_stems = ("פ'", "פי'", "בר'", "ה'", "ע'")
            is_poly_geresh = abbr_norm.endswith("'") and (
                strip_proclitic_prefix(abbr_norm, _excluded_geresh_stems, allow_leading_he_drop=False) is not None
            )
            if abbr_norm.endswith("'") and fb.accepted and not is_poly_geresh:
                existing = geresh_bucket.get(abbr_norm)
                existing_exp = (
                    str((existing.get("payload") or {}).get("expanded_he") or "").strip()
                    if isinstance(existing, Mapping)
                    else ""
                )
                if existing_exp and existing_exp != exp_clean:
                    self.revoke(
                        "rashei_tevos",
                        "learned_geresh_exceptions",
                        abbr_norm,
                        note=f"polysemous_conflict:{existing_exp}!={exp_clean}",
                    )
                else:
                    g_pay = LearnedGereshException(
                        abbr=abbr_norm,
                        expanded_he=exp_clean,
                        allow_proclitics=fb.allow_proclitics,
                        left_ctx_required=fb.left_ctx_required,
                    ).model_dump()
                    prev_st, new_st = self.record_observation(
                        "rashei_tevos",
                        "learned_geresh_exceptions",
                        abbr_norm,
                        outcome="accept",
                        source_id=fb.maamar_id,
                        run_id=run_id,
                        example=ex_snip,
                        payload=g_pay,
                    )
                    recorded += 1
                    if prev_st != "promoted" and new_st == "promoted":
                        promoted += 1
        if run_id:
            self.mark_run_applied("rashei_tevos", run_id)
        return {"recorded": recorded, "promoted": promoted, "skipped_already_applied": 0}

    def get_learned_geresh_exceptions(self) -> dict[str, LearnedGereshException]:
        """Return promoted/pinned irregular geresh exception rules keyed by normalized token."""
        out: dict[str, LearnedGereshException] = {}
        for k, pay in sorted(self.get_active_payloads("rashei_tevos", "learned_geresh_exceptions").items()):
            if isinstance(pay, Mapping):
                out[k] = LearnedGereshException.model_validate(pay)
        return out

    def lookup_learned_geresh_exception(self, norm_tok: str, *, left_ctx: str = "") -> tuple[str | None, bool]:
        """Resolve `norm_tok` against promoted/pinned irregular geresh exceptions (with proclitic support).

        Returns `(expanded_he, blocked_by_ctx)` so context-gated rules cleanly prevent fallthrough
        when their required `left_ctx_required` markers are absent.
        """
        tok = norm_quotes(strip_diacritics(norm_tok or "")).strip()
        if not tok:
            return None, False
        rules = self.get_learned_geresh_exceptions()
        if not rules:
            return None, False
        exact = rules.get(tok)
        if exact is not None:
            if not exact.left_ctx_required or any(m in left_ctx for m in exact.left_ctx_required):
                return exact.expanded_he, False
            return None, True
        proclitic_stems = {k: v for k, v in rules.items() if v.allow_proclitics}
        if proclitic_stems:
            hit = strip_proclitic_prefix(tok, proclitic_stems, allow_leading_he_drop=False)
            if hit is not None:
                pf, stem = hit
                rule = proclitic_stems[stem]
                if not rule.left_ctx_required or any(m in left_ctx for m in rule.left_ctx_required):
                    exp_out = f"{pf}{rule.expanded_he}"
                    if pf and f"(דפוס: {stem})" in exp_out:
                        exp_out = exp_out.replace(f"(דפוס: {stem})", f"(דפוס: {pf}{stem})")
                    return exp_out, False
                return None, True
        return None, False

    def is_suppressed_geresh_token(self, norm_tok: str) -> bool:
        """Return True if `norm_tok` is dynamically suppressed as a non-expansion geresh numeral/letter."""
        tok = norm_quotes(strip_diacritics(norm_tok or "")).strip()
        if not tok:
            return False
        return tok in self.get_active_set("rashei_tevos", "suppressed_geresh_tokens")

    def is_revoked_suppressed_geresh_token(self, norm_tok: str) -> bool:
        """Return True if a human or gold_overrides explicitly revoked suppression of `norm_tok`."""
        from .gold_overrides import lookup_gold_entry

        tok = norm_quotes(strip_diacritics(norm_tok or "")).strip()
        g_ent = lookup_gold_entry("rashei_tevos", "suppressed_geresh_tokens", tok, gold_doc=self.resolve_gold_doc())
        if g_ent is not None:
            return g_ent.action == "revoke"
        ent = self.doc.get("pipelines", {}).get("rashei_tevos", {}).get("suppressed_geresh_tokens", {}).get(tok)
        return isinstance(ent, Mapping) and str(ent.get("status") or "") == "revoked"

    def lookup_rt_context_prior(
        self,
        abbr: str,
        *,
        prev_tok: str = "",
        next_tok: str = "",
        allowed_options: Sequence[str] = (),
    ) -> str | None:
        """Return a promoted/pinned contextual expansion for `abbr` matching `prev_tok` or `next_tok`
        (generalizing dynamically across Hebrew proclitic prefixes without mutating base acronyms)."""
        abbr_norm = norm_quotes(strip_diacritics(abbr or "")).strip()
        if not abbr_norm:
            return None
        prev_c = _strip_edge_punct(prev_tok)
        next_c = _strip_edge_punct(next_tok)
        allowed = set(allowed_options) if allowed_options else None
        emp_rt = self.get_active_payloads("empirical_learners", "contextual_rt_expansions")
        if emp_rt:
            for _k, pay in sorted(emp_rt.items()):
                if str(pay.get("abbr") or "") != abbr_norm:
                    continue
                p_prev = str(pay.get("prev") or "")
                p_next = str(pay.get("next") or "")
                exp_emp = str(pay.get("expanded_he") or "").strip()
                has_lexical_ctx = p_prev not in ("", "^") or p_next not in ("", "$")
                prev_ok = (p_prev in ("", "^") and not prev_c) or (bool(prev_c) and p_prev == prev_c)
                next_ok = (p_next in ("", "$") and not next_c) or (bool(next_c) and p_next == next_c)
                if (
                    exp_emp
                    and has_lexical_ctx
                    and prev_ok
                    and next_ok
                    and is_plausible_rt_expansion(abbr_norm, exp_emp, learning_path=self.path)
                    and (allowed is None or exp_emp in allowed)
                ):
                    return exp_emp

        payloads = self.get_active_payloads("rashei_tevos", "learned_rt_context_priors")
        if not payloads:
            return None

        # Try exact abbr first, then safely stripped proclitic base (with quote-position guard)
        probe_forms: list[tuple[str, str]] = [("", abbr_norm)]
        if abbr_norm.endswith("'"):
            hit_poly = strip_proclitic_prefix(abbr_norm, ("פ'", "פי'", "בר'"), allow_leading_he_drop=False)
            if hit_poly is not None and hit_poly[0]:
                probe_forms.append((hit_poly[0], hit_poly[1]))
        elif '"' in abbr_norm and abbr_norm not in frozenset(
            {
                'ב"ה',
                'כמ"ש',
                'מ"ש',
                'ב"ד',
                'ב"מ',
                'ב"נ',
                'ב"ח',
                'ב"ב',
                'ב"ק',
                'כ"ג',
                'כ"א',
                'כ"ה',
                'ה"ג',
                'ה"ה',
                'ל"ג',
                'ש"ס',
            }
        ):
            q_pos = abbr_norm.find('"')
            probe_forms.extend(
                (abbr_norm[:k], abbr_norm[k:])
                for k in (3, 2, 1)
                if q_pos >= k + 1
                and len(abbr_norm) - k >= 3
                and abbr_norm[k] not in ('"', "'")
                and is_valid_proclitic_prefix(abbr_norm[:k])
            )

        for pf, base_abbr in probe_forms:
            for direction, nbr in (("next", next_c), ("prev", prev_c)):
                if not nbr:
                    continue
                prefix = f"{direction}:{base_abbr}:{nbr}->"
                for k, pay in sorted(payloads.items()):
                    if not k.startswith(prefix):
                        continue
                    exp = str(pay.get("expanded_he") or "").strip()
                    if not exp:
                        continue
                    candidate = f"{pf}{exp}" if pf else exp
                    if allowed is None or candidate in allowed:
                        return candidate
        return None

    def record_external_resolution_feedback(
        self,
        run_id: str,
        outcomes: Sequence[ExternalResolutionFeedback],
    ) -> dict[str, int]:
        """Record verified or rejected external-source citation resolutions into `external_sources`."""
        if run_id and self.has_applied_run("external_sources", run_id):
            return {"recorded": 0, "skipped_already_applied": 1}
        recorded = 0
        for row in outcomes:
            fb = row if isinstance(row, ExternalResolutionFeedback) else ExternalResolutionFeedback.model_validate(row)
            disp_key = _strip_edge_punct(fb.display_ref_he)
            sref = fb.sefaria_ref.strip()
            provider = fb.source_provider.strip()
            accepted = bool(fb.accepted)
            mid = fb.maamar_id.strip()
            if not disp_key or not sref:
                continue
            if accepted and (not _has_balanced_delimiters(disp_key) or _EXCESS_TAV_GEMATRIA_RE.search(disp_key)):
                log.debug("Rejected malformed external display_ref_he %r -> %r", disp_key, sref)
                continue
            self.record_channel_metric(
                "external_sources",
                f"provider:{provider or 'unknown'}",
                outcome="accepted" if accepted else "rejected",
            )
            if accepted:
                payload_obj = LearnedExternalResolution(
                    display_ref_he=disp_key,
                    sefaria_ref=sref,
                    source_provider=provider,
                    category=fb.category.strip(),
                )
                self.record_observation(
                    "external_sources",
                    "learned_external_resolutions",
                    f"{disp_key}=>{sref}",
                    outcome="accept",
                    source_id=mid,
                    run_id=run_id,
                    example=trim_word_boundary(fb.anchor_text or disp_key, 120),
                    payload=payload_obj.model_dump(),
                )
            else:
                self.record_observation(
                    "external_sources",
                    "rejected_external_candidates",
                    f"{disp_key}=>{sref}",
                    outcome="reject",
                    source_id=mid,
                    run_id=run_id,
                    example=trim_word_boundary(fb.anchor_text or disp_key, 120),
                )
            recorded += 1
        if run_id:
            self.mark_run_applied("external_sources", run_id)
        return {"recorded": recorded, "skipped_already_applied": 0}

    def lookup_learned_external_resolution(self, display_ref_he: str) -> LearnedExternalResolution | None:
        """Return promoted/pinned typed `LearnedExternalResolution` matching normalized `display_ref_he`."""
        disp_key = _strip_edge_punct(display_ref_he or "")
        if not disp_key:
            return None
        prefix = f"{disp_key}=>"
        for k, pay in sorted(self.get_active_payloads("external_sources", "learned_external_resolutions").items()):
            if k.startswith(prefix) and isinstance(pay, Mapping):
                return LearnedExternalResolution.model_validate(pay)
        return None

    def record_expounder_feedback(
        self,
        run_id: str,
        outcomes: Sequence[ExpounderFeedback],
    ) -> dict[str, int]:
        """Record post-Canary Stage 2 expounder outcomes into `expounder` buckets."""
        if run_id and self.has_applied_run("expounder", run_id):
            return {"recorded": 0, "skipped_already_applied": 1}
        recorded = 0
        for row in outcomes:
            fb = row if isinstance(row, ExpounderFeedback) else ExpounderFeedback.model_validate(row)
            base_ref = fb.base_ref.strip()
            cand_ref = fb.cand_ref.strip()
            accepted = bool(fb.accepted)
            mid = fb.maamar_id.strip()
            if not base_ref or not cand_ref:
                continue
            obs = "accept" if accepted else "reject"
            self.record_channel_metric("expounder", "expounder_s2", outcome="accepted" if accepted else "rejected")
            self.record_observation(
                "expounder",
                "rejected_expounder_pairs",
                f"{base_ref}=>{cand_ref}",
                outcome=obs,
                source_id=mid,
                run_id=run_id,
                example=trim_word_boundary(fb.angle_label_he or cand_ref, 120),
            )
            self.record_observation(
                "expounder",
                "noisy_expounder_refs",
                cand_ref,
                outcome=obs,
                source_id=mid,
                run_id=run_id,
                example=base_ref,
            )
            recorded += 1
        if run_id:
            self.mark_run_applied("expounder", run_id)
        return {"recorded": recorded, "skipped_already_applied": 0}

    def is_rejected_expounder(self, base_ref: str, cand_ref: str) -> bool:
        """Return True if `(base_ref, cand_ref)` or `cand_ref` is suppressed by active `expounder` rules."""
        b = str(base_ref or "").strip()
        c = str(cand_ref or "").strip()
        if not c:
            return False
        if f"{b}=>{c}" in self.get_active_set("expounder", "rejected_expounder_pairs"):
            return True
        return c in self.get_active_set("expounder", "noisy_expounder_refs")


_LEARNING_STORE_FILE_CACHE: FileBackedCache[AdaptiveLearningStore] = FileBackedCache(AdaptiveLearningStore.load)


def load_learning_store(path: Path | str | None = None) -> AdaptiveLearningStore:
    """Convenience loader for `AdaptiveLearningStore.load(path)`."""
    return AdaptiveLearningStore.load(path)


def get_cached_learning_store(path: Path | str | None = None) -> AdaptiveLearningStore:
    """Return an `mtime_ns`-cached `AdaptiveLearningStore` for read-only callers."""
    target = Path(path) if path is not None else DEFAULT_LEARNING_PATH
    if not target.exists():
        return AdaptiveLearningStore.load(target)
    return _LEARNING_STORE_FILE_CACHE.get(target)


def clear_learning_store_cache() -> None:
    """Clear the in-process `FileBackedCache` for `AdaptiveLearningStore`."""
    _LEARNING_STORE_FILE_CACHE.clear()


def record_typo_run_feedback(
    store: AdaptiveLearningStore,
    run_id: str,
    *,
    candidates: list[dict[str, Any]],
    triage_verdicts: Mapping[str, TypoTriageVerdict | Mapping[str, Any]],
    blind_key_items: list[dict[str, Any]] | None = None,
    blind_verdicts: Mapping[str, TypoBlindVerdict | Mapping[str, Any]] | None = None,
    protected_geresh: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """
    Record Canary-verified Stage 1 + Stage 2 typo run outcomes into `store`.

    Skips Canary decoys unconditionally and is idempotent per `run_id`.
    """
    if store.has_applied_run("typo", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}

    real_blind_by_tid: dict[str, tuple[dict[str, Any], TypoBlindVerdict]] = {}
    b_verdicts = blind_verdicts or {}
    for kit in blind_key_items or []:
        if kit.get("is_canary"):
            continue
        tid_k = str(kit.get("tid") or "")
        bid_k = str(kit.get("bid") or "")
        if tid_k and bid_k and bid_k in b_verdicts:
            bv = coerce_verdict(b_verdicts[bid_k], TypoBlindVerdict, fallback_id=bid_k)
            real_blind_by_tid[tid_k] = (kit, bv)

    counts = {"processed": 0, "promoted": 0, "demoted": 0}
    active_ocr_pairs = store.get_active_set("typo", "learned_ocr_pairs")

    def _track(
        list_name: str,
        key: str,
        *,
        outcome: str,
        source_id: str,
        example: str = "",
        payload: dict[str, Any] | None = None,
        prot: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        prev_st, new_st = store.record_observation(
            "typo",
            list_name,
            key,
            outcome=outcome,
            source_id=source_id,
            run_id=run_id,
            example=example,
            payload=payload,
            protected_keys=prot,
        )
        if prev_st != "promoted" and new_st == "promoted":
            counts["promoted"] += 1
        elif prev_st == "promoted" and new_st == "observing":
            counts["demoted"] += 1

    for cand in candidates:
        tid = str(cand.get("tid") or "")
        if not tid or tid.startswith("canary") or tid not in triage_verdicts:
            continue
        tv = coerce_verdict(triage_verdicts[tid], TypoTriageVerdict, fallback_id=tid, id_field="tid")
        decision = tv.decision
        orig = str(cand.get("original_he") or "").strip()
        if not orig:
            continue
        mid = str(cand.get("maamar_id") or "").strip()
        ctx = trim_word_boundary(str(cand.get("context_raw") or ""), 100)
        chans = list(cand.get("channels") or [])

        final_outcome: str | None = None
        sugg_he = ""
        if decision == "confirmed_typo":
            if tid in real_blind_by_tid:
                kit, bv = real_blind_by_tid[tid]
                if bv.is_accepted:
                    final_outcome = "accepted"
                    sugg_he = (bv.suggested_he or str(kit.get("proposed_he") or "") or tv.suggested_he).strip()
                else:
                    final_outcome = "rejected"
        elif decision == "nikud_only":
            final_outcome = "nikud_only"
        elif decision == "false_positive":
            final_outcome = "rejected"

        if final_outcome is None:
            continue
        counts["processed"] += 1

        for ch in chans:
            store.record_channel_metric("typo", ch, outcome=final_outcome)

        norm_g = orig.replace("\u05f3", "'")
        if norm_g.endswith("'"):
            obs = "reject" if final_outcome == "rejected" else "accept"
            _track("known_good_geresh", norm_g, outcome=obs, source_id=mid, example=ctx, prot=protected_geresh)
            continue

        if "dittography" in chans and len(orig.split()) == 2 and orig.split()[0] == orig.split()[1]:
            dup_w = orig.split()[0]
            obs = "reject" if final_outcome == "rejected" else "accept"
            _track("known_good_reduplications", dup_w, outcome=obs, source_id=mid, example=ctx)
            continue

        nh_hint = (cand.get("signals") or {}).get("nikud_homograph_hint")
        if isinstance(nh_hint, dict) and nh_hint.get("rule"):
            rule_key = f"{nh_hint['rule']}:{orig}"
            if final_outcome == "rejected":
                _track("suppressed_homograph_rules", rule_key, outcome="reject", source_id=mid, example=ctx)
            elif final_outcome == "nikud_only":
                _track("suppressed_homograph_rules", rule_key, outcome="accept", source_id=mid, example=ctx)

        if final_outcome == "nikud_only":
            orig_nk = str(cand.get("orig_nikud") or "").strip()
            sugg_nk = str(
                sugg_he or (nh_hint.get("suggested_nikud") if isinstance(nh_hint, dict) else "") or ""
            ).strip()
            if orig_nk and sugg_nk and orig_nk != sugg_nk and strip_diacritics(orig_nk) == strip_diacritics(sugg_nk):
                record_nikud_repair_feedback(
                    store,
                    repairs=[
                        NikudRepairFeedback(
                            source_id=mid or "typo_blind",
                            bad_pointed=orig_nk,
                            good_pointed=sugg_nk,
                            example=ctx,
                        )
                    ],
                    run_id=f"typo_nikud_repair:{run_id}",
                    pin_user_reports=False,
                )

        orig_cons = strip_diacritics(orig)
        has_quote_mark = any(ch in orig for ch in ('"', "'", "״", "׳"))
        if " " not in orig and len(orig_cons) >= 3 and not has_quote_mark:
            if final_outcome == "rejected" and (
                set(chans) & {"sefaria_berel", "corpus_hapax", "sm_collocation", "mlm_logodds"}
            ):
                _track("known_good_words", orig, outcome="reject", source_id=mid, example=ctx)
                if orig in active_ocr_pairs:
                    _track("learned_ocr_pairs", orig, outcome="reject", source_id=mid, example=ctx)
            elif final_outcome == "accepted":
                _track("known_good_words", orig, outcome="accept", source_id=mid, example=ctx)
                if (
                    sugg_he
                    and " " not in sugg_he
                    and not any(ch in sugg_he for ch in ('"', "'", "״", "׳"))
                    and orig not in store.get_active_set("typo", "known_good_words")
                ):
                    _track(
                        "learned_ocr_pairs",
                        orig,
                        outcome="accept",
                        source_id=mid,
                        example=ctx,
                        payload={"suggested_he": sugg_he},
                    )

    store.mark_run_applied("typo", run_id)
    return {"skipped_already_applied": False, "run_id": run_id, **counts}


_strip_edge_punct = strip_edge_punct


def load_nikud_rule_excluded_stems(
    rules_path: Path | None = None,
    *,
    learning_path: Path | None = None,
) -> set[str]:
    """Load context-dependent homograph stems from `rabbinic_nikud_rules.json` + learned nikud collocations/bigrams."""
    eff_path = (ROOT / "local_db" / "rabbinic_nikud_rules.json") if rules_path is None else Path(rules_path)
    out: set[str] = set()
    if eff_path.exists():
        raw = fast_loads(eff_path.read_bytes())
        if not isinstance(raw, Mapping):
            raise ValueError(f"Invalid rabbinic_nikud_rules.json at {eff_path}: expected JSON object")
        rules = raw.get("rules")
        if not isinstance(rules, list):
            raise ValueError(f"Invalid rabbinic_nikud_rules.json at {eff_path}: missing 'rules' list")
        out = {
            str(r.get("stem") or "").strip()
            for r in rules
            if isinstance(r, Mapping) and str(r.get("stem") or "").strip()
        }
    eff_lp = DEFAULT_LEARNING_PATH if learning_path is None else Path(learning_path)
    if eff_lp.exists():
        store_ex = get_cached_learning_store(eff_lp)
        if not store_ex.degraded:
            for pay in store_ex.get_active_payloads("nikud", "learned_collocation_rules").values():
                st_l = str(pay.get("stem") or "").strip()
                if st_l:
                    out.add(st_l)
            for pay in store_ex.get_active_payloads("nikud", "learned_bigram_overrides").values():
                st_b = str(pay.get("core_cons") or "").strip()
                if st_b:
                    out.add(st_b)
    return out


def sync_contextual_overrides_to_learning(
    overrides_path: Path,
    shards_dir: Path,
    store: AdaptiveLearningStore,
    *,
    run_id: str = "contextual_override_sync",
) -> dict[str, Any]:
    """Promote recurring consonant-locked contextual nikud overrides into transferable bigram rules.

    Reads positional keys (`<maamar_id>:<seg_idx>:<tok_idx>:<cons>`) from `overrides_path`,
    resolves surrounding normalized context stems (`prev_stem`, `core_cons`, `next_stem`) from
    assembled shards in `shards_dir`, and records each valid pattern into `store` under
    `nikud.learned_bigram_overrides`. Patterns seen consistently (>= 2 distinct maamarim,
    >= 95% agreement) auto-promote so future sections receive them without LLM calls.
    """
    if not overrides_path.exists() or not shards_dir.exists():
        return {"processed": 0, "promoted": 0, "skipped_mismatch": 0}
    if store.has_applied_run("nikud", run_id):
        return {"skipped_already_applied": True, "run_id": run_id}

    raw_doc = json.loads(overrides_path.read_text(encoding="utf-8"))
    ctx_map = raw_doc.get("overrides", raw_doc) if isinstance(raw_doc, dict) else {}
    if not isinstance(ctx_map, dict):
        return {"processed": 0, "promoted": 0, "skipped_mismatch": 0}

    # Group override entries by maamar_id
    by_mid: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    for ckey, pointed in ctx_map.items():
        if not isinstance(ckey, str) or not isinstance(pointed, str):
            continue
        parts = ckey.split(":", 3)
        if len(parts) != 4 or not parts[1].isdigit() or not parts[2].isdigit():
            continue
        mid, si_s, ti_s, cons = parts
        by_mid[mid].append((int(si_s), int(ti_s), cons, pointed))

    shards_by_mid: dict[str, dict[str, Any]] = {}
    for sp in sorted(shards_dir.rglob("*.json")):
        try:
            doc = json.loads(sp.read_text(encoding="utf-8"))
            if "maamar_id" in doc:
                shards_by_mid[doc["maamar_id"]] = doc
        except Exception as exc:
            log.debug("Failed reading shard %s: %s", sp, exc)

    # Aggregate bigram observations from contextual overrides using exact edge-punct-stripped neighbor tokens
    bigram_votes: dict[tuple[str, str, str], dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    skipped_mismatch = 0

    for mid, items in sorted(by_mid.items()):
        doc = shards_by_mid.get(mid)
        if not doc:
            continue
        segs = {int(s["seg_index"]): s for s in doc.get("segments", [])}
        for si, ti, _expected_cons, pointed in items:
            seg = segs.get(si)
            if not seg:
                continue
            toks = [m.group(0) for m in re.finditer(r"\S+", seg.get("source_raw", ""))]
            if not (0 <= ti < len(toks)):
                continue
            raw_tok = toks[ti]
            # Verify strict consonant invariance before learning
            if strip_diacritics(pointed) != strip_diacritics(raw_tok):
                skipped_mismatch += 1
                continue
            core_cons = _strip_edge_punct(raw_tok)
            pointed_core = pointed.strip(".,;:?!()[]\"'׳״–—-")
            if not core_cons or len(core_cons) < 2 or strip_diacritics(pointed_core) != core_cons:
                skipped_mismatch += 1
                continue
            ctx_snip = " ".join(toks[max(0, ti - 2) : min(len(toks), ti + 3)])
            if ti + 1 < len(toks):
                nxt_cons = _strip_edge_punct(toks[ti + 1])
                if len(nxt_cons) >= 3 and nxt_cons not in STOPWORDS_HE:
                    bigram_votes[("next", core_cons, nxt_cons)][pointed_core].append((mid, ctx_snip))
            if ti >= 1:
                prv_cons = _strip_edge_punct(toks[ti - 1])
                if len(prv_cons) >= 3 and prv_cons not in STOPWORDS_HE:
                    bigram_votes[("prev", core_cons, prv_cons)][pointed_core].append((mid, ctx_snip))

    # Build corpus-wide bigram evidence across all shards so minority exceptions cannot falsely promote
    corpus_bigram_counts: dict[tuple[str, str, str], dict[str, list[tuple[str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    if bigram_votes:
        wanted_keys = set(bigram_votes.keys())
        for mid, doc in sorted(shards_by_mid.items()):
            for seg in doc.get("segments", []):
                r_toks = [m.group(0) for m in re.finditer(r"\S+", seg.get("source_raw", ""))]
                n_toks = [m.group(0) for m in re.finditer(r"\S+", seg.get("source_nikud", ""))]
                if len(r_toks) != len(n_toks):
                    continue
                r_clean = [_strip_edge_punct(t) for t in r_toks]
                for idx, rc in enumerate(r_clean):
                    if not rc:
                        continue
                    pc = n_toks[idx].strip(".,;:?!()[]\"'׳״–—-")
                    if not pc or strip_diacritics(pc) != rc:
                        continue
                    snip = " ".join(r_toks[max(0, idx - 2) : min(len(r_toks), idx + 3)])
                    if idx + 1 < len(r_clean) and ("next", rc, r_clean[idx + 1]) in wanted_keys:
                        corpus_bigram_counts[("next", rc, r_clean[idx + 1])][pc].append((mid, snip))
                    if idx >= 1 and ("prev", rc, r_clean[idx - 1]) in wanted_keys:
                        corpus_bigram_counts[("prev", rc, r_clean[idx - 1])][pc].append((mid, snip))

    processed = 0
    promoted = 0
    for (direction, core_cons, nbr_cons), pointed_buckets in sorted(bigram_votes.items()):
        best_pointed, best_occ = max(pointed_buckets.items(), key=lambda kv: len({m for m, _ in kv[1]}))
        mids_best = sorted({m for m, _ in best_occ})
        if len(mids_best) < 2:
            continue
        key = f"{direction}:{core_cons}:{nbr_cons}->{best_pointed}"
        # Combine explicit override accepts with corpus-wide observations on identical bigrams
        merged_buckets: dict[str, dict[str, str]] = {}
        for p_form, occs in corpus_bigram_counts.get((direction, core_cons, nbr_cons), {}).items():
            for m_id, snip in occs:
                merged_buckets.setdefault(p_form, {}).setdefault(m_id, snip)
        for p_form, occs in pointed_buckets.items():
            for m_id, snip in occs:
                merged_buckets.setdefault(p_form, {})[m_id] = snip

        accept_mids = sorted(merged_buckets.get(best_pointed, {}).keys())
        for mid_a in accept_mids:
            ex_a = merged_buckets[best_pointed][mid_a]
            prev_st, new_st = store.record_observation(
                "nikud",
                "learned_bigram_overrides",
                key,
                outcome="accept",
                source_id=mid_a,
                run_id=run_id,
                example=ex_a,
                payload={
                    "direction": direction,
                    "core_cons": core_cons,
                    "neighbor_cons": nbr_cons,
                    "target_pointed": best_pointed,
                },
            )
            processed += 1
            if prev_st != "promoted" and new_st == "promoted":
                promoted += 1
        for other_p, other_map in merged_buckets.items():
            if other_p == best_pointed:
                continue
            for mid_r, ex_r in sorted(other_map.items()):
                store.record_observation(
                    "nikud",
                    "learned_bigram_overrides",
                    key,
                    outcome="reject",
                    source_id=mid_r,
                    run_id=run_id,
                    example=ex_r,
                )
                processed += 1

    store.mark_run_applied("nikud", run_id)
    return {"processed": processed, "promoted": promoted, "skipped_mismatch": skipped_mismatch}


def sync_rt_overrides_to_learning(
    overrides_path: Path,
    shards_dir: Path,
    store: AdaptiveLearningStore,
    *,
    run_id: str = "rt_contextual_override_sync",
) -> dict[str, int]:
    """Promote recurring contextual Rashei Tevos overrides into transferable `rashei_tevos` priors."""
    if not overrides_path.exists() or not shards_dir.exists():
        return {"recorded": 0, "promoted": 0, "skipped_already_applied": 0}
    if store.has_applied_run("rashei_tevos", run_id):
        return {"recorded": 0, "promoted": 0, "skipped_already_applied": 1}

    raw_doc = fast_loads(overrides_path.read_bytes())
    ov_map = raw_doc.get("overrides", raw_doc) if isinstance(raw_doc, dict) else {}
    if not isinstance(ov_map, dict):
        return {"recorded": 0, "promoted": 0, "skipped_already_applied": 0}

    by_mid: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    for ckey, expanded in ov_map.items():
        if not isinstance(ckey, str) or not isinstance(expanded, str) or not expanded.strip():
            continue
        parts = ckey.split(":", 3)
        if len(parts) != 4 or not parts[1].isdigit() or not parts[2].isdigit():
            continue
        by_mid[parts[0]].append((int(parts[1]), int(parts[2]), parts[3], expanded.strip()))

    shards_by_mid: dict[str, dict[str, Any]] = {}
    for sp in sorted(shards_dir.rglob("*.json")):
        try:
            doc = fast_loads(sp.read_bytes())
            mid_val = str(doc.get("maamar_id") or "") if isinstance(doc, dict) else ""
            if mid_val and mid_val in by_mid:
                shards_by_mid[mid_val] = doc
        except (OSError, ValueError) as exc:
            log.debug("Failed reading shard %s during RT learning sync: %s", sp, exc)

    from .adaptive_patterns import get_effective_pattern_tokens

    sync_rt_idioms = get_effective_pattern_tokens("classical_rt_idioms", store)
    feedback_items: list[RTContextFeedback] = []
    for mid, items in sorted(by_mid.items()):
        doc = shards_by_mid.get(mid)
        if not doc:
            continue
        segs = {int(s["seg_index"]): str(s.get("source_raw") or "") for s in doc.get("segments") or []}
        for si, cpos, abbr, expanded in items:
            raw = segs.get(si, "")
            if not raw or not (0 <= cpos < len(raw)):
                continue
            if raw[cpos : cpos + len(abbr)] != abbr:
                log.debug("Skipping offset-mismatched RT override %s:%d:%d:%s", mid, si, cpos, abbr)
                continue
            if not is_plausible_rt_expansion(abbr, expanded, active_rt_idioms=sync_rt_idioms):
                log.debug("Skipping implausible RT override %s:%d:%d:%s -> %s", mid, si, cpos, abbr, expanded)
                continue
            left_toks = re.findall(r"\S+", raw[:cpos])
            right_toks = re.findall(r"\S+", raw[cpos + len(abbr) :])
            prev_t = left_toks[-1] if left_toks else ""
            next_t = right_toks[0] if right_toks else ""
            snip = " ".join(left_toks[-2:] + [abbr] + right_toks[:2])
            feedback_items.append(
                RTContextFeedback(
                    maamar_id=mid,
                    abbr=abbr,
                    expanded_he=expanded,
                    prev_tok=prev_t,
                    next_tok=next_t,
                    accepted=True,
                    example=trim_word_boundary(snip, 120),
                )
            )
    return store.record_rt_context_feedback(run_id, feedback_items)


def record_nikud_repair_feedback(
    store: AdaptiveLearningStore,
    *,
    repairs: Sequence[NikudRepairFeedback],
    run_id: str,
    pin_user_reports: bool = True,
) -> dict[str, int]:
    """Feed typed, consonant-locked nikud repairs into `AdaptiveLearningStore` (`nikud` pipeline)."""
    recorded = 0
    pinned = 0
    skipped = 0
    for item in repairs:
        src_id = item.source_id
        should_pin = pin_user_reports if item.pin is None else item.pin
        bad_p = canonicalize_pointed_hebrew_key(item.bad_pointed.strip())
        good_p = canonicalize_pointed_hebrew_key(item.good_pointed.strip())
        if bad_p and good_p:
            cons = strip_diacritics(good_p)
            if not cons or strip_diacritics(bad_p) != cons or bad_p == good_p:
                skipped += 1
                continue
            key = f"{bad_p}=>{good_p}"
            payload = {
                "bad_pointed": bad_p,
                "good_pointed": good_p,
                "core_cons": cons,
                "allow_proclitics": item.allow_proclitics,
            }
            store.record_observation(
                "nikud",
                "learned_malformed_repairs",
                key,
                outcome="accept",
                source_id=src_id,
                run_id=run_id,
                example=item.example or f"{bad_p} -> {good_p}",
                payload=payload,
            )
            if should_pin:
                store.pin("nikud", "learned_malformed_repairs", key, payload=payload)
                pinned += 1
            recorded += 1
            continue

        direction = item.direction
        core_cons = item.core_cons.strip()
        nbr_cons = item.neighbor_cons.strip()
        tgt_p = canonicalize_pointed_hebrew_key(item.target_pointed.strip())
        if direction in ("prev", "next") and core_cons and nbr_cons and tgt_p:
            if strip_diacritics(tgt_p) != core_cons:
                skipped += 1
                continue
            key = f"{direction}:{core_cons}:{nbr_cons}->{tgt_p}"
            payload = {
                "direction": direction,
                "core_cons": core_cons,
                "neighbor_cons": nbr_cons,
                "target_pointed": tgt_p,
                "match_proclitics": item.match_proclitics,
            }
            store.record_observation(
                "nikud",
                "learned_bigram_overrides",
                key,
                outcome="accept",
                source_id=src_id,
                run_id=run_id,
                example=item.example or f"{nbr_cons} | {tgt_p}",
                payload=payload,
            )
            if should_pin:
                store.pin("nikud", "learned_bigram_overrides", key, payload=payload)
                pinned += 1
            recorded += 1
        else:
            skipped += 1
    return {"recorded": recorded, "pinned": pinned, "skipped": skipped}


def mine_corpus_nikud_consensus(
    shards_dir: Path,
    store: AdaptiveLearningStore,
    *,
    excluded_stems: Collection[str],
    run_id: str = "corpus_nikud_consensus",
) -> dict[str, int]:
    """Mine high-dominance non-homograph unigram canonicals and impossible-nikud repairs from corpus shards."""
    if store.has_applied_run("nikud", run_id):
        return {"canon_promoted": 0, "malformed_promoted": 0, "minority_recorded": 0, "skipped_already_applied": 1}

    excl = {strip_diacritics(s) for s in excluded_stems if s}
    form_mids: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    form_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    impossible_seen: dict[str, set[str]] = defaultdict(set)

    for sp in sorted(Path(shards_dir).rglob("*.json")):
        try:
            doc = fast_loads(sp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("Skipping unreadable shard %s during nikud consensus mining: %s", sp, exc)
            continue
        mid = str(doc.get("maamar_id") or sp.stem)
        for seg in doc.get("segments") or []:
            nk = str(seg.get("source_nikud") or "")
            if not nk:
                continue
            toks = [canonicalize_pointed_hebrew_key(t.strip(".,;:?!()[]\"'״׳–—- ")) for t in nk.split()]
            for tok in toks:
                if not tok or '"' in tok or "'" in tok:
                    continue
                cons = strip_diacritics(tok)
                if len(cons) < 2 or not re.fullmatch(r"[א-ת]+", cons):
                    continue
                if tok == cons:
                    continue
                # Only context-free phonological impossibilities may promote context-free repairs
                if is_phonologically_impossible_nikud(tok):
                    impossible_seen[tok].add(mid)
                form_mids[cons][tok].add(mid)
                form_counts[cons][tok] += 1

    canon_promoted = 0
    malformed_promoted = 0
    minority_recorded = 0
    for cons, buckets in sorted(form_counts.items()):
        if cons in excl:
            continue
        total = sum(buckets.values())
        if total < 8:
            continue
        best_form, best_cnt = max(buckets.items(), key=lambda kv: kv[1])
        if is_phonologically_impossible_nikud(best_form):
            continue
        mids = sorted(form_mids[cons][best_form])
        if len(cons) >= 3 and best_cnt / total >= 0.94 and len(mids) >= 4:
            key = f"{cons}=>{best_form}"
            payload = {"core_cons": cons, "target_pointed": best_form, "dominance": round(best_cnt / total, 4)}
            for m_id in mids[:12]:
                prev_st, new_st = store.record_observation(
                    "nikud",
                    "learned_unigram_canonicals",
                    key,
                    outcome="accept",
                    source_id=m_id,
                    run_id=run_id,
                    example=f"{cons} -> {best_form} ({best_cnt}/{total})",
                    payload=payload,
                )
                if prev_st != "promoted" and new_st == "promoted":
                    canon_promoted += 1

        if best_cnt >= 5 and len(mids) >= 3:
            for bad_form, bad_cnt in sorted(buckets.items()):
                if bad_form == best_form or bad_form not in impossible_seen:
                    continue
                m_key = f"{bad_form}=>{best_form}"
                m_pay = {
                    "bad_pointed": bad_form,
                    "good_pointed": best_form,
                    "core_cons": cons,
                    "allow_proclitics": False,
                    "mined_via": "impossible_nikud",
                }
                for b_mid in sorted(impossible_seen[bad_form]):
                    prev_st, new_st = store.record_observation(
                        "nikud",
                        "learned_malformed_repairs",
                        m_key,
                        outcome="accept",
                        source_id=b_mid,
                        run_id=run_id,
                        example=f"{bad_form} -> {best_form} ({bad_cnt}/{total})",
                        payload=m_pay,
                    )
                    if prev_st != "promoted" and new_st == "promoted":
                        malformed_promoted += 1

    store.mark_run_applied("nikud", run_id)
    return {
        "canon_promoted": canon_promoted,
        "malformed_promoted": malformed_promoted,
        "minority_recorded": minority_recorded,
    }


_ARAMAIC_SHORT_POLARITY_SEEDS: frozenset[str] = frozenset(
    {
        "לאו",
        "לית",
        "אל",
        "בל",
        "בלי",
        "בלא",
        "בלתי",
        "אינו",
        "אינה",
        "אינם",
        "אלא",
        "רק",
        "אך",
    }
)
_SPAN_EDGE_STOP_PUNCT_RE = re.compile(r"[.?!:;,\n]")
_HE_WORD_EDGE_RE = re.compile(rf"[\u05D0-\u05EA{DIACRITICS_RE.pattern[1:-1]}\"׳״'-]+")


def _extract_left_edge_preceding_token(text: str, pos: int) -> str:
    """Return the Hebrew token immediately left of `pos` without crossing clause punctuation."""
    i = pos - 1
    while i >= 0 and (text[i].isspace() or text[i] in "«»\"'״׳–—-־()[]"):
        if _SPAN_EDGE_STOP_PUNCT_RE.match(text[i]):
            return ""
        i -= 1
    if i < 0 or _SPAN_EDGE_STOP_PUNCT_RE.match(text[i]):
        return ""
    end = i + 1
    while i >= 0 and not text[i].isspace() and text[i] not in "«»–—-־()[].,;:?!":
        i -= 1
    return text[i + 1 : end]


_DANGLING_FINAL_YOD_VOWEL_RE = re.compile(r"י[\u05bc]*[\u05b1-\u05b3\u05b5-\u05b8\u05bb]$")
_DANGLING_FINAL_CHATAF_RE = re.compile(r"[\u05b1-\u05b3]$")


def _has_dangling_truncation_vowel(pointed: str) -> bool:
    """Return True when `pointed` ends with a truncated geresh-stem vowel (`יִחְיֶ`, `עֲלִיָּ`, `אַרְיֵ`, `עֲשׂוּיָ`)."""
    if not pointed:
        return False
    return bool(_DANGLING_FINAL_YOD_VOWEL_RE.search(pointed) or _DANGLING_FINAL_CHATAF_RE.search(pointed))


def mine_corpus_nikud_and_rt_consensus(
    shard_docs: Sequence[Mapping[str, object]],
    store: AdaptiveLearningStore,
    *,
    run_id: str,
) -> tuple[int, int]:
    """Closed-loop corpus consensus miner for `nikud.learned_unigram_canonicals` and `rashei_tevos.learned_rt_context_priors`.

    1. Nikud canonical consensus: mines `>= 5`-letter non-homographic pointed forms that appear with
       100% agreement (`>= 3` occurrences across `>= 2` distinct maamarim) into `nikud.learned_unigram_canonicals`.
    2. Contextual Rashei Tevos priors: mines polysemous acronym disambiguations (`ג"ע`, `יו"ט`, `ע"כ`, `ע"ה`, `כמ"ש`)
       with their left/right content neighbors across `>= 2` distinct maamarim into `rashei_tevos.learned_rt_context_priors`.
    """
    from .hebrew_text import canonicalize_pointed_hebrew_key, normalize_pointed_hebrew_surface

    pointed_by_cons: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    surface_by_ck_cons: dict[str, str] = {}
    occ_by_cons_pointed: dict[tuple[str, str], int] = defaultdict(int)
    rt_outcomes: list[RTContextFeedback] = []
    poly_tracked_bases = ('ג"ע', 'יו"ט', 'ע"כ', 'ע"ה', 'כמ"ש', 'ס"ה', 'ר"ח', 'ר"ב', 'ת"ת', "ס'")

    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "").strip()
        if not mid:
            continue
        segs_obj = doc.get("segments")
        for seg in segs_obj if isinstance(segs_obj, Sequence) and not isinstance(segs_obj, (str, bytes)) else ():
            if not isinstance(seg, Mapping):
                continue
            nk_text = str(seg.get("source_nikud") or "")
            for raw_tok in nk_text.split():
                core_p = raw_tok.lstrip(".,;:?!()[]{}\"'״׳”’“‘–—-").rstrip('.,;:?!()[]{}"״”–—-')
                if not core_p or '"' in core_p or "'" in core_p or "״" in core_p or "׳" in core_p:
                    continue
                cons = strip_diacritics(core_p)
                if len(cons) < 5 or not re.fullmatch(r"[א-ת]+", cons) or cons == core_p:
                    continue
                surf_p = normalize_pointed_hebrew_surface(core_p)
                canon_p = canonicalize_pointed_hebrew_key(surf_p)
                if strip_diacritics(surf_p) == cons:
                    surface_by_ck_cons.setdefault(canon_p, surf_p)
                    pointed_by_cons[cons][canon_p].add(mid)
                    occ_by_cons_pointed[(cons, canon_p)] += 1

            raw_seg = str(seg.get("source_raw") or "")
            rts_obj = seg.get("rashei_tevos")
            for rt in rts_obj if isinstance(rts_obj, Sequence) and not isinstance(rts_obj, (str, bytes)) else ():
                if not isinstance(rt, Mapping):
                    continue
                abbr_n = norm_quotes(strip_diacritics(str(rt.get("abbr") or ""))).strip()
                exp_h = str(rt.get("expanded_he") or "").strip()
                if strip_proclitic_prefix(abbr_n, poly_tracked_bases, allow_leading_he_drop=False) is None or not exp_h:
                    continue
                cs = int(rt.get("char_start") or 0)
                ce = int(rt.get("char_end") or 0)
                left_toks = re.findall(r"\S+", raw_seg[:cs])
                right_toks = re.findall(r"\S+", raw_seg[ce:])
                rt_outcomes.append(
                    RTContextFeedback(
                        abbr=abbr_n,
                        expanded_he=exp_h,
                        prev_tok=left_toks[-1] if left_toks else "",
                        next_tok=right_toks[0] if right_toks else "",
                        accepted=True,
                        maamar_id=mid,
                        example=trim_word_boundary(raw_seg[max(0, cs - 30) : min(len(raw_seg), ce + 30)], 90),
                    )
                )

    nikud_recorded = 0
    if not (run_id and store.has_applied_run("nikud", f"{run_id}:consensus")):
        for cons, variants in sorted(pointed_by_cons.items()):
            if len(variants) != 1:
                continue
            only_ck, mids = next(iter(variants.items()))
            if len(mids) < 2 or occ_by_cons_pointed[(cons, only_ck)] < 3:
                continue
            only_surf = surface_by_ck_cons.get(only_ck, normalize_pointed_hebrew_surface(only_ck))
            for src_mid in sorted(mids)[:3]:
                store.record_observation(
                    "nikud",
                    "learned_unigram_canonicals",
                    f"{cons}=>{only_surf}",
                    outcome="accept",
                    source_id=src_mid,
                    run_id=f"{run_id}:consensus",
                    example=only_surf,
                    payload={"core_cons": cons, "target_pointed": only_surf},
                )
                nikud_recorded += 1
        if run_id:
            store.mark_run_applied("nikud", f"{run_id}:consensus")

    rt_res = store.record_rt_context_feedback(f"{run_id}:rt_consensus", rt_outcomes) if rt_outcomes else {"recorded": 0}

    # Also mine coordinated dual-authority locus pairs & anaphoric cross-section selfref cues idempotently
    need_coord = not (run_id and store.has_applied_run("core_citation", f"{run_id}:coord_pairs"))
    need_anaph = not (run_id and store.has_applied_run("selfref", f"{run_id}:anaphoric_selfref"))
    if need_coord or need_anaph:
        for doc in shard_docs:
            mid_c = str(doc.get("maamar_id") or "").strip()
            sec_c = str(doc.get("section_id") or "").strip()
            if not mid_c:
                continue
            segs_c = doc.get("segments")
            raw_by_si: dict[int, str] = {}
            for seg_c in segs_c if isinstance(segs_c, Sequence) and not isinstance(segs_c, (str, bytes)) else ():
                if isinstance(seg_c, Mapping):
                    raw_by_si[int(seg_c.get("seg_index") or 0)] = str(seg_c.get("source_raw") or "")
            cits_c = doc.get("citations")
            cit_list = [
                c_it
                for c_it in (cits_c if isinstance(cits_c, Sequence) and not isinstance(cits_c, (str, bytes)) else ())
                if isinstance(c_it, Mapping)
                and c_it.get("source_text_available") is not False
                and c_it.get("sefaria_ref")
            ]
            for i_c in range(len(cit_list) if need_coord else 0):
                c1 = cit_list[i_c]
                si1 = int(c1.get("seg_index") or 0)
                anc1 = c1.get("source_anchor")
                if not isinstance(anc1, Mapping):
                    continue
                cs1, ce1 = int(anc1.get("char_start") or 0), int(anc1.get("char_end") or 0)
                r1 = str(c1.get("sefaria_ref") or "").strip()
                cat1 = str(c1.get("category") or "")
                for j_c in range(i_c + 1, len(cit_list)):
                    c2 = cit_list[j_c]
                    if int(c2.get("seg_index") or 0) != si1:
                        continue
                    r2 = str(c2.get("sefaria_ref") or "").strip()
                    cat2 = str(c2.get("category") or "")
                    if not r2 or r1 == r2 or r1.split(",")[0] == r2.split(",")[0]:
                        continue
                    if "tanach" in (cat1, cat2):
                        continue
                    anc2 = c2.get("source_anchor")
                    if not isinstance(anc2, Mapping):
                        continue
                    cs2, ce2 = int(anc2.get("char_start") or 0), int(anc2.get("char_end") or 0)
                    lo_p, hi_p = min(cs1, cs2), max(ce1, ce2)
                    seg_raw_c = raw_by_si.get(si1, "")
                    between_win = norm_quotes(seg_raw_c[max(0, lo_p - 28) : min(len(seg_raw_c), hi_p + 12)])
                    if abs(cs2 - ce1) <= 45 and re.search(
                        r"\bוב[א-ת\"']+\s+וב[א-ת\"']+|\bב[א-ת\"']+\s+וב[א-ת\"']+", between_win
                    ):
                        store.record_coordinated_authority_pair(
                            r1,
                            r2,
                            cue_pair=trim_word_boundary(between_win, 48),
                            source_id=mid_c,
                            run_id=f"{run_id}:coord_pairs",
                        )

            srefs_c = doc.get("self_refs") if need_anaph else ()
            for sr_it in srefs_c if isinstance(srefs_c, Sequence) and not isinstance(srefs_c, (str, bytes)) else ():
                if not isinstance(sr_it, Mapping):
                    continue
                tgt_mid = str(sr_it.get("target_maamar_id") or "")
                tgt_sec = tgt_mid.rsplit("-", 2)[0] if tgt_mid.count("-") >= 2 else ""
                if not tgt_sec or tgt_sec == sec_c:
                    continue
                anc_sr = sr_it.get("source_anchor")
                if not isinstance(anc_sr, Mapping):
                    continue
                ex_sr = norm_quotes(strip_diacritics(str(anc_sr.get("exact_text") or "")))
                for tok_sr in re.findall(r"[א-ת]{4,8}", ex_sr):
                    if (
                        tok_sr.startswith(("ב", "ל", "וב", "ול"))
                        and tok_sr.endswith("ו")
                        and tok_sr not in ("בעצמו", "לעצמו")
                    ):
                        store.record_anaphoric_section_cue(
                            tok_sr,
                            source_id=mid_c,
                            run_id=f"{run_id}:anaphoric_selfref",
                            example=ex_sr,
                        )
        if run_id and need_coord:
            store.mark_run_applied("core_citation", f"{run_id}:coord_pairs")
        if run_id and need_anaph:
            store.mark_run_applied("selfref", f"{run_id}:anaphoric_selfref")

    return nikud_recorded, int(rt_res.get("recorded", 0))


def mine_authority_grounded_nikud_collocations(
    shard_docs: Sequence[Mapping[str, Any]],
    store: AdaptiveLearningStore,
    *,
    sqlite_path: Path | None = None,
    rules_path: Path | None = None,
    run_id: str = "authority_nikud_collocations",
) -> dict[str, int]:
    """Yarowsky contrastive decision-list miner for `nikud.learned_collocation_rules` and `nikud.learned_malformed_repairs`.

    Identifies empirically polysemous homograph stems (`>= 2` distinct valid pointed forms across
    assembled shards and pointed canonical SQLite witnesses), computes each stem's global majority
    pointing, and promotes consolidated directional content-neighbor collocations ONLY when a
    neighbor contrastively selects a non-default sense (`best_p != default_p`) or disambiguates a
    genuinely balanced homograph (`default_share < 0.78`) across `>= 2` distinct sources at `>= 92%`
    dominance with zero phonological defects.
    """
    import hashlib
    from .hebrew_norm import (
        point_proclitic_prefix,
        repair_impossible_phonological_nikud,
        strip_spurious_leading_dagesh,
    )
    from .hebrew_text import normalize_pointed_hebrew_surface
    from .io import open_readonly_or_empty_sqlite

    if run_id and store.has_applied_run("nikud", run_id):
        return {"collocation_rules_promoted": 0, "neighbors_bound": 0, "malformed_repairs": 0}

    seed_stems: set[str] = set()
    eff_rules = (ROOT / "local_db" / "rabbinic_nikud_rules.json") if rules_path is None else Path(rules_path)
    if eff_rules.exists():
        try:
            rdoc = fast_loads(eff_rules.read_bytes())
            if isinstance(rdoc, Mapping):
                for r in rdoc.get("rules") or ():
                    if isinstance(r, Mapping) and r.get("stem"):
                        seed_stems.add(str(r["stem"]).strip())
        except (OSError, ValueError):
            pass

    form_counts_by_cons: dict[str, Counter[str]] = defaultdict(Counter)
    surface_by_ck: dict[str, str] = {}
    raw_proclitic_obs: list[tuple[str, str, str, str, str]] = []
    ctx_obs: dict[tuple[str, str, str], dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    malformed_pairs: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    from .adaptive_patterns import load_effective_pattern_set_from_disk

    short_fn_bases = load_effective_pattern_set_from_disk("short_function_proclitic_bases_he", learning_path=store.path)
    punct_lead = ".,;:?!()[]{}\"'״׳”’“‘–—-־׀׃ "
    punct_trail_keep_geresh = '.,;:?!()[]{}"״”–—-־׀׃ '
    pausal_cant_re = re.compile(r"[֑-ֽֿ֯׀׃׆]")
    valid_proc_lead_re = re.compile(
        canonicalize_pointed_hebrew_key(r"^(?:בְּ|בְ|בִּ|בַּ|בָּ|בֶּ|וְ|וּ|וַ|וֶ|וָ|כְּ|כְ|כִּ|כַּ|כָּ|כֶּ|לְ|לִ|לַ|לָ|לֶ|מִ|מֵ|שֶׁ|דְּ|דִּ)")
    )
    def_art_lead_re = re.compile(canonicalize_pointed_hebrew_key(r"^ה[ֶַָ]"))

    def _is_content_nbr(w_c: str) -> bool:
        return (
            3 <= len(w_c) <= 10
            and w_c not in STOPWORDS_HE
            and not matches_with_proclitics(w_c, STOPWORDS_HE)
            and strip_proclitic_prefix(
                w_c,
                short_fn_bases,
                allow_leading_he_drop=False,
            )
            is None
        )

    def _canonicalize_initial_bgdkft_dagesh(surf_in: str, cons_in: str, ck_in: str) -> str:
        if len(cons_in) < 3 or cons_in[0] not in "בגדכפת" or valid_proc_lead_re.match(ck_in):
            return surf_in
        idx_m = 1
        while idx_m < len(surf_in) and DIACRITICS_RE.match(surf_in[idx_m]):
            idx_m += 1
        m0 = surf_in[1:idx_m]
        if not m0 or "\u05bc" in m0 or "\u05bf" in m0:
            return surf_in
        return normalize_pointed_hebrew_surface(cons_in[0] + "\u05bc" + m0 + surf_in[idx_m:])

    def _ingest_pointed_tokens(tokens: Sequence[str], src_id: str) -> None:
        cleaned: list[tuple[str, str]] = []
        for raw_t in tokens:
            t_core = pausal_cant_re.sub("", raw_t.lstrip(punct_lead).rstrip(punct_trail_keep_geresh))
            if (
                not t_core
                or '"' in t_core
                or "'" in t_core
                or "״" in t_core
                or "׳" in t_core
                or "’" in t_core
                or "‘" in t_core
            ):
                cleaned.append(("", ""))
                continue
            cons = strip_diacritics(t_core)
            if not (2 <= len(cons) <= 10) or cons == t_core or not re.fullmatch(r"[א-ת]+", cons):
                cleaned.append((cons if re.fullmatch(r"[א-ת]+", cons) else "", ""))
                continue
            surf = normalize_pointed_hebrew_surface(t_core)
            if _has_dangling_truncation_vowel(surf):
                cleaned.append(("", ""))
                continue
            ck0 = canonicalize_pointed_hebrew_key(surf)
            surf = _canonicalize_initial_bgdkft_dagesh(surf, cons, ck0)
            ck = canonicalize_pointed_hebrew_key(surf)
            if strip_diacritics(surf) != cons:
                cleaned.append(("", ""))
                continue
            surface_by_ck.setdefault(ck, surf)
            cleaned.append((cons, surf))

        n_t = len(cleaned)
        for idx_t, (cons, surf) in enumerate(cleaned):
            if not cons or not surf:
                continue
            ck = canonicalize_pointed_hebrew_key(surf)
            nxt_cons = cleaned[idx_t + 1][0] if idx_t + 1 < n_t else ""
            phon_err = is_phonologically_impossible_nikud(surf, nxt_cons)
            if phon_err:
                if not src_id.startswith("sqlite:"):
                    rep_surf = normalize_pointed_hebrew_surface(repair_impossible_phonological_nikud(surf, nxt_cons))
                    rep_ck = canonicalize_pointed_hebrew_key(rep_surf)
                    if (
                        rep_ck != ck
                        and strip_diacritics(rep_surf) == cons
                        and not is_phonologically_impossible_nikud(rep_surf, nxt_cons)
                    ):
                        surface_by_ck.setdefault(rep_ck, rep_surf)
                        malformed_pairs[(surf, rep_surf)].setdefault(src_id, f"{surf} -> {rep_surf} ({phon_err})")
                continue
            prv_c = cleaned[idx_t - 1][0] if idx_t >= 1 else ""
            nx_c = nxt_cons
            if 3 <= len(cons) <= 8 and _is_content_nbr(cons):
                form_counts_by_cons[cons][ck] += 1
                if _is_content_nbr(prv_c):
                    ctx_obs[("prev", cons, prv_c)][ck].setdefault(src_id, f"{prv_c} {surf}")
                if _is_content_nbr(nx_c):
                    ctx_obs[("next", cons, nx_c)][ck].setdefault(src_id, f"{surf} {nx_c}")
            if (
                len(cons) >= 4
                and cons[:1] != "ה"
                and is_valid_proclitic_prefix(cons[:1])
                and valid_proc_lead_re.match(ck)
            ):
                st_c1 = cons[1:]
                if 3 <= len(st_c1) <= 8 and _is_content_nbr(st_c1):
                    p_pos = 1
                    while p_pos < len(surf) and DIACRITICS_RE.match(surf[p_pos]):
                        p_pos += 1
                    st_surf1 = normalize_pointed_hebrew_surface(strip_spurious_leading_dagesh(surf[p_pos:]))
                    st_ck1 = canonicalize_pointed_hebrew_key(st_surf1)
                    if (
                        strip_diacritics(st_surf1) == st_c1
                        and st_surf1 != st_c1
                        and not is_phonologically_impossible_nikud(st_surf1, nx_c)
                        and canonicalize_pointed_hebrew_key(point_proclitic_prefix(cons[:1], st_surf1)) == ck
                    ):
                        surface_by_ck.setdefault(st_ck1, st_surf1)
                        raw_proclitic_obs.append((st_c1, st_ck1, prv_c, nx_c, src_id))

    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "").strip()
        if not mid:
            continue
        segs = doc.get("segments")
        for seg in segs if isinstance(segs, Sequence) and not isinstance(segs, (str, bytes)) else ():
            if isinstance(seg, Mapping):
                nk = str(seg.get("source_nikud") or "")
                if nk:
                    _ingest_pointed_tokens(nk.split(), mid)

    eff_db = (ROOT / "local_db" / "sefaria.sqlite") if sqlite_path is None else Path(sqlite_path)
    if eff_db.is_file():
        try:
            with open_readonly_or_empty_sqlite(eff_db) as conn:
                tbl = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments'").fetchone()
                if tbl:
                    rows_sq = conn.execute(
                        "SELECT sefaria_ref, he_text FROM segments "
                        "WHERE category IN ('tanach', 'siddur', 'mishnah_tosefta', 'bavli', 'midrash_aggadah') "
                        "LIMIT 4500"
                    ).fetchall()
                    for sref_s, he_tx_s in rows_sq:
                        if he_tx_s and DIACRITICS_RE.search(str(he_tx_s)):
                            bk_key = str(sref_s or "").split(",")[0].rsplit(" ", 1)[0].strip() or "sefaria"
                            _ingest_pointed_tokens(str(he_tx_s).split(), f"sqlite:{bk_key}")
        except Exception as exc:
            log.debug("SQLite pointed witness scan skipped during nikud collocation mining: %s", exc)

    # Pool proclitic-stripped observations ONLY when the exact stem vocalization is attested standalone (or stem in seed_stems)
    standalone_forms_by_cons = {c_k: set(cnt_m.keys()) for c_k, cnt_m in form_counts_by_cons.items()}
    for st_c1, st_ck1, prv_c, nx_c, src_id in raw_proclitic_obs:
        if st_ck1 not in standalone_forms_by_cons.get(st_c1, set()):
            continue
        form_counts_by_cons[st_c1][st_ck1] += 1
        if _is_content_nbr(prv_c):
            ctx_obs[("prev", st_c1, prv_c)][st_ck1].setdefault(src_id, f"{prv_c} {st_ck1}")
        if _is_content_nbr(nx_c):
            ctx_obs[("next", st_c1, nx_c)][st_ck1].setdefault(src_id, f"{st_ck1} {nx_c}")

    # Identify genuinely polysemous homograph stems & their global default vocalization
    poly_defaults: dict[str, tuple[str, float]] = {}
    for cons, cnts in form_counts_by_cons.items():
        if len(cnts) < 2 and cons not in seed_stems:
            continue
        tot_c = sum(cnts.values())
        if tot_c < 2:
            continue
        def_p, def_n = cnts.most_common(1)[0]
        # Require either >= 2 minority occurrences or presence in seed_stems so 1-off typos don't make a stem polysemous
        if (tot_c - def_n) < 2 and cons not in seed_stems and len(shard_docs) >= 20:
            continue
        poly_defaults[cons] = (def_p, def_n / tot_c)

    # Group qualifying contrastive neighbors into consolidated rules per (direction, cons, best_p)
    grouped_neighbors: dict[tuple[str, str, str], dict[str, tuple[dict[str, str], dict[str, str]]]] = defaultdict(dict)
    for (direction, cons, nbr_c), form_map in sorted(ctx_obs.items()):
        if cons not in poly_defaults:
            continue
        def_p, def_share = poly_defaults[cons]
        best_p, best_srcs = max(form_map.items(), key=lambda kv: len(kv[1]))
        # Yarowsky contrastive filter: only learn rules for minority/non-default senses or balanced homographs (< 75% default)
        if best_p == def_p and def_share >= 0.75:
            continue
        maamar_srcs = [s for s in best_srcs if not s.startswith("sqlite:")]
        min_srcs = 3 if len(shard_docs) >= 50 else 2
        if len(best_srcs) < min_srcs or len(maamar_srcs) < min(2, len(shard_docs)):
            continue
        total_srcs = sum(len(srcs) for srcs in form_map.values())
        if len(best_srcs) / max(1, total_srcs) < 0.94:
            continue
        rej_srcs: dict[str, str] = {}
        for other_p, o_srcs in form_map.items():
            if other_p != best_p:
                for s_r, ex_r in o_srcs.items():
                    rej_srcs.setdefault(s_r, ex_r)
        grouped_neighbors[(direction, cons, best_p)][nbr_c] = (best_srcs, rej_srcs)

    colloc_promoted = 0
    neighbors_bound = 0
    for (direction, cons, best_p), nbr_dict in sorted(grouped_neighbors.items()):
        nbr_list = sorted(nbr_dict.keys())[:24]
        if not nbr_list:
            continue
        best_surf = surface_by_ck.get(best_p, normalize_pointed_hebrew_surface(best_p))
        p_hash = hashlib.sha1(best_p.encode("utf-8")).hexdigest()[:6]
        rule_id = f"learned_colloc_{direction}_{cons}_{p_hash}"
        if _has_dangling_truncation_vowel(best_surf):
            continue
        has_leading_proc = bool(
            valid_proc_lead_re.match(best_p)
            or (
                cons.startswith("ה")
                and len(cons) >= 4
                and cons[1:] in form_counts_by_cons
                and def_art_lead_re.match(best_p)
            )
        )
        rule_payload: dict[str, object] = {
            "rule_id": rule_id,
            "stem": cons,
            "target_pointed": best_surf,
            "allow_proclitics": not has_leading_proc,
            "skip_if_sefaria_overlay": True,
            ("require_prev" if direction == "prev" else "require_next"): nbr_list,
        }
        all_acc: dict[str, str] = {}
        all_rej: dict[str, str] = {}
        for nb in nbr_list:
            acc_m, rej_m = nbr_dict[nb]
            for s_a, ex_a in acc_m.items():
                all_acc.setdefault(s_a, ex_a)
            for s_r, ex_r in rej_m.items():
                all_rej.setdefault(s_r, ex_r)
        neighbors_bound += len(nbr_list)
        for s_acc, ex_acc in sorted(all_acc.items())[:6]:
            prev_st, new_st = store.record_observation(
                "nikud",
                "learned_collocation_rules",
                rule_id,
                outcome="accept",
                source_id=s_acc,
                run_id=run_id,
                example=ex_acc,
                payload=rule_payload,
            )
            if prev_st != "promoted" and new_st == "promoted":
                colloc_promoted += 1
        for s_rej, ex_rej in sorted(all_rej.items())[:4]:
            store.record_observation(
                "nikud",
                "learned_collocation_rules",
                rule_id,
                outcome="reject",
                source_id=s_rej,
                run_id=run_id,
                example=ex_rej,
            )

    mal_recorded = 0
    for (bad_ck, good_ck), src_map in sorted(malformed_pairs.items()):
        m_key = f"{bad_ck}=>{good_ck}"
        for s_m, ex_m in sorted(src_map.items())[:3]:
            store.record_observation(
                "nikud",
                "learned_malformed_repairs",
                m_key,
                outcome="accept",
                source_id=s_m,
                run_id=run_id,
                example=ex_m,
                payload={"bad_pointed": bad_ck, "good_pointed": good_ck, "mined_via": "authority_phonological"},
            )
            mal_recorded += 1

    if run_id:
        store.mark_run_applied("nikud", run_id)
    return {
        "collocation_rules_promoted": colloc_promoted,
        "neighbors_bound": neighbors_bound,
        "malformed_repairs": mal_recorded,
    }


def mine_corpus_span_edge_particles(
    shards: Sequence[Mapping[str, Any]],
    store: AdaptiveLearningStore,
    *,
    run_id: str = "corpus_span_edge_particles",
) -> int:
    """Mine recurring Hebrew/Aramaic polarity/left-edge particles dropped at `quote_spans` boundaries.

    Inspects the immediately preceding token before each `quote_span` start in `canonical_excerpt_he`;
    when that token is a short function/polarity stem (`2..4` chars) AND matches (proclitic-aware) a token
    in `source_anchor.exact_text` or within 2 words left of `source_anchor.char_start` in `source_raw`,
    records a positive `SpanEdgeFeedback` observation so `AdaptiveLearningStore` auto-promotes recurring
    particles (`min_count=2, min_distinct_sources=2, min_rate=0.85`).
    """
    if run_id and store.has_applied_run("span_alignment", run_id):
        return 0

    # Restrict mining strictly to canonical polarity/negation/restrictive particle roots;
    # never strip proclitics off generic STOPWORDS_HE (avoids broken fragments like 'וא' from 'הוא' or 'נה' from 'הנה').
    eligible_pool = _ARAMAIC_SHORT_POLARITY_SEEDS | BASE_LEFT_EDGE_POLARITY_STEMS
    outcomes: list[SpanEdgeFeedback] = []
    seen_per_maamar: set[tuple[str, str]] = set()

    for doc in shards:
        mid = str(doc.get("maamar_id") or "")
        if not mid:
            continue
        segs_by_idx = {int(s["seg_index"]): str(s.get("source_raw") or "") for s in doc.get("segments") or []}
        for cit in doc.get("citations") or []:
            if cit.get("source_text_available") is False:
                continue
            excerpt = str(cit.get("canonical_excerpt_he") or "")
            qspans = cit.get("quote_spans") or []
            if not excerpt or not qspans:
                continue
            anc = cit.get("source_anchor") or {}
            anc_txt = str(anc.get("exact_text") or "")
            anc_cs = int(anc.get("char_start") or 0)
            seg_raw = segs_by_idx.get(int(cit.get("seg_index") or 0), "")
            left_raw_words = [
                strip_diacritics(m.group(0)).strip(".,;:?!()[]\"'״׳–—-")
                for m in _HE_WORD_EDGE_RE.finditer(seg_raw[: max(0, anc_cs)])
            ][-2:]
            anc_words = [
                strip_diacritics(m.group(0)).strip(".,;:?!()[]\"'״׳–—-") for m in _HE_WORD_EDGE_RE.finditer(anc_txt)
            ]
            evidence_words = [w for w in (left_raw_words + anc_words) if w]
            for sp in qspans:
                if not isinstance(sp, (list, tuple)) or len(sp) < 2:
                    continue
                qs = int(sp[0])
                prev_raw = _extract_left_edge_preceding_token(excerpt, qs)
                if not prev_raw:
                    continue
                prev_clean = norm_quotes(strip_diacritics(prev_raw)).strip(".,;:?!()[]\"'״׳–—-")
                if not prev_clean or not re.fullmatch(r"[א-ת]+", prev_clean):
                    continue
                if prev_clean in eligible_pool:
                    stem = prev_clean
                else:
                    stem = strip_proclitics(prev_clean, max_strip=1, min_stem_len=2)
                if stem not in eligible_pool or (mid, stem) in seen_per_maamar:
                    continue
                if any(matches_with_proclitics(ew, (stem,)) for ew in evidence_words):
                    seen_per_maamar.add((mid, stem))
                    outcomes.append(
                        SpanEdgeFeedback(
                            maamar_id=mid,
                            particle_stem=stem,
                            accepted=True,
                            kind="left_edge_particle",
                            example_context_he=trim_word_boundary(excerpt[max(0, qs - 16) : int(sp[1]) + 10], 80),
                        )
                    )
            anc_ce = int(anc.get("char_end") or 0)
            right_raw_words = [
                strip_diacritics(m.group(0)).strip(".,;:?!()[]\"'״׳–—-")
                for m in _HE_WORD_EDGE_RE.finditer(seg_raw[max(0, anc_ce) : min(len(seg_raw), anc_ce + 28)])
            ][:2]
            right_evidence = [w for w in (anc_words[-2:] + right_raw_words) if w]
            for sp in qspans:
                if not isinstance(sp, (list, tuple)) or len(sp) < 2:
                    continue
                qe = int(sp[1])
                i_r = qe
                while i_r < len(excerpt) and (excerpt[i_r].isspace() or excerpt[i_r] in "«»\"'״׳–—-־()[]"):
                    if _SPAN_EDGE_STOP_PUNCT_RE.match(excerpt[i_r]):
                        i_r = len(excerpt)
                        break
                    i_r += 1
                if i_r >= len(excerpt) or _SPAN_EDGE_STOP_PUNCT_RE.match(excerpt[i_r]):
                    continue
                j_r = i_r
                while j_r < len(excerpt) and not excerpt[j_r].isspace() and excerpt[j_r] not in "«»–—-־()[].,;:?!":
                    j_r += 1
                nxt_clean = norm_quotes(strip_diacritics(excerpt[i_r:j_r])).strip(".,;:?!()[]\"'״׳–—-")
                if (
                    nxt_clean
                    and 2 <= len(nxt_clean) <= 5
                    and re.fullmatch(r"[א-ת]+", nxt_clean)
                    and nxt_clean in BASE_RIGHT_EDGE_PARTICLE_STEMS
                    and (mid, f"R:{nxt_clean}") not in seen_per_maamar
                    and nxt_clean in right_evidence
                ):
                    seen_per_maamar.add((mid, f"R:{nxt_clean}"))
                    outcomes.append(
                        SpanEdgeFeedback(
                            maamar_id=mid,
                            particle_stem=nxt_clean,
                            accepted=True,
                            kind="right_edge_particle",
                            example_context_he=trim_word_boundary(
                                excerpt[max(0, int(sp[0])) : min(len(excerpt), j_r + 10)], 80
                            ),
                        )
                    )

    return store.record_span_alignment_feedback(run_id, outcomes)


def _main() -> int:
    ap = argparse.ArgumentParser(description="Adaptive Learning Store CLI")
    ap.add_argument(
        "--sync-nikud-overrides", action="store_true", help="Sync contextual nikud overrides to bigram rules"
    )
    ap.add_argument(
        "--mine-nikud-consensus",
        action="store_true",
        help="Mine corpus-wide non-homograph unigram canonicals and impossible-nikud repairs",
    )
    ap.add_argument("--learning-path", default=str(DEFAULT_LEARNING_PATH))
    args = ap.parse_args()
    if args.sync_nikud_overrides:
        res = AdaptiveLearningStore.locked_update(
            Path(args.learning_path),
            lambda store: sync_contextual_overrides_to_learning(
                ROOT / "local_db" / "nikud_contextual_overrides.json",
                ROOT / "data" / "maamarim",
                store,
            ),
        )
        print("Synced nikud contextual overrides:", res)
        return 0
    if args.mine_nikud_consensus:
        excl_stems = load_nikud_rule_excluded_stems()
        res = AdaptiveLearningStore.locked_update(
            Path(args.learning_path),
            lambda store: mine_corpus_nikud_consensus(
                ROOT / "data" / "maamarim",
                store,
                excluded_stems=excl_stems,
            ),
        )
        print("Mined corpus nikud consensus:", res)
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(_main())
