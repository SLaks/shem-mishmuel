#!/usr/bin/env python3
"""
Cue-Partitioned Citation Zone Matcher & Span Finder for Shem MiShmuel.

Partitions each source segment into non-overlapping citation zones bounded by explicit
locus/commentator cues (Rashi, Ramban, Rambam + Hilchot, Midrash, Bavli, Yerushalmi,
Zohar, Maharal, Poskim, Tanach) and discourse transitions (kushya/tirutz markers),
preventing cross-wired anchors (Clause A jumping into Clause B's zone) and inner
hijacks (e.g. Bereishit Rabbah hijacking an identically worded phrase inside Rashi).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import functools
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hebrew_ref_resolver as hrr
import rashei_tevos_resolver as rtr
from smlib import chronology as chron
from smlib import citation_matcher as cm
from smlib import hebrew_norm as hn
from smlib import hebrew_text as ht
from smlib.adaptive_learning import DEFAULT_LEARNING_PATH, AdaptiveLearningStore
from smlib.io import get_segments_schema_meta
from smlib.logging_utils import get_logger
from smlib.schemas import CitationZone, ZoneCompatibilityOutcome, ZoneRule, ZoneToken
from smlib.watchdog import ProgressWatchdog
from smlib.work_matcher import derive_hilchot_keyword_map
from smlib.works_registry import get_works_registry
import hebrew_ref_data as hrd

log = get_logger("citation_zone_matcher")
_REG = get_works_registry()

# Legacy "narrow" class kept byte-identical: unlike smlib.hebrew_text.DIACRITICS_RE it also deletes
# U+05C6 (nun hafukha) via the \u05C4-\u05C7 range. strip_nikud()/norm_cons() feed persisted
# sqlite/index keys, so their output must not drift.
NIKUD_RE = re.compile(r"[\u0591-\u05BD\u05BF\u05C1\u05C2\u05C4-\u05C7]")
NON_HEB_RE = re.compile(r"[^\u05D0-\u05EA\s]")
TRAILING_PUNCT_RE = re.compile(r"[,.;:?!\-–—]+$")

DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "authority_cues_registry.json"

CLASSICAL_CAT_PRIORITY: dict[str, int] = {
    c.citation_category: c.priority for c in sorted(_REG.corpora.values(), key=lambda x: x.priority)
}

_HILCHOT_HE_WORDS: set[str] = set()
for _h_title in hrd.MISHNEH_TORAH_HILCHOT_HE.values():
    _clean_h = ht.strip_diacritics(_h_title)
    for _pref_h in ('רמב"ם, הלכות ', "הלכות "):
        if _clean_h.startswith(_pref_h):
            _body_h = _clean_h[len(_pref_h) :].strip()
            if _body_h:
                _HILCHOT_HE_WORDS.add(_body_h.split()[0])
_HILCHOT_HE_WORDS.update({"מלאכים", "תפלה"})
_RAMBAM_HILCHOT_NAMES_ALT = "|".join(re.escape(w) for w in sorted(_HILCHOT_HE_WORDS, key=len, reverse=True))
_RAMBAM_LOCUS_RE = re.compile(
    rf"(?:^|\s)(?:ה'|הל'|מהל'|בהל'|ובהל'|הלכות|מהלכות|בהלכות)\s+(?:{_RAMBAM_HILCHOT_NAMES_ALT})"
)

BASE_DISCOURSE_BREAK_PHRASES: tuple[str, ...] = (
    "ויש לתמוה",
    "ואינו מובן",
    "ויש להבין",
    "ויש לפרש",
    "ונראה לפרש",
    "ונראה לומר",
    "עוד יש לדקדק",
    "ובזה יובן",
    "יש לדקדק",
    "והנה",
)

STOPWORDS_HE: set[str] = set(hn.STOPWORDS_HE)

HILCHOT_ENGLISH_KEYWORDS: list[tuple[tuple[str, ...], tuple[str, ...]]] = derive_hilchot_keyword_map()


class ZoneRegistry:
    """Registry- and adaptive-learning-backed citation-zone rules (`local_db/authority_cues_registry.json`)."""

    def __init__(
        self,
        *,
        rules: dict[str, ZoneRule],
        learned_compat: dict[str, frozenset[str]],
        rejected_pairs: frozenset[tuple[str, str]],
        discourse_breaks: tuple[str, ...],
    ) -> None:
        self.rules = rules
        self.ordered_rules: tuple[ZoneRule, ...] = tuple(
            sorted(
                rules.values(),
                key=lambda r: (
                    1 if r.merge_into_zones else 0,
                    -int(r.is_explicit),
                    -max((len(c) for c in r.cues), default=0),
                    r.zone_id,
                ),
            )
        )
        self.learned_compat = learned_compat
        self.rejected_pairs = rejected_pairs
        self._discourse_breaks = discourse_breaks
        self._explicit_ids = frozenset(zid for zid, r in rules.items() if r.is_explicit)

    @classmethod
    def load(
        cls,
        registry_path: Path | None = None,
        learning_path: Path | None = None,
    ) -> ZoneRegistry:
        reg_p = Path(registry_path) if registry_path is not None else DEFAULT_REGISTRY_PATH
        grouped: dict[str, dict[str, Any]] = {}
        doc_breaks: list[str] = list(BASE_DISCOURSE_BREAK_PHRASES)

        if reg_p.is_file():
            doc = json.loads(reg_p.read_text(encoding="utf-8"))
            for dbp in doc.get("discourse_breaks") or []:
                s = str(dbp).strip()
                if s and s not in doc_breaks:
                    doc_breaks.append(s)
            for ent in doc.get("authorities") or []:
                zr = ent.get("zone_rule")
                if not isinstance(zr, dict):
                    continue
                zid = str(zr.get("zone_id") or "").strip()
                if not zid:
                    continue
                bucket = grouped.setdefault(
                    zid,
                    {
                        "zone_id": zid,
                        "cues": set(),
                        "allowed_sefaria_prefixes": [],
                        "allowed_categories": set(),
                        "allow_embedded_tanach": bool(zr.get("allow_embedded_tanach", True)),
                        "allow_unrestricted": bool(zr.get("allow_unrestricted", False)),
                        "is_explicit": bool(zr.get("is_explicit", False)),
                        "enforce_hilchot_specificity": bool(zr.get("enforce_hilchot_specificity", False)),
                        "merge_window": int(zr.get("merge_window", 3)),
                        "merge_into_zones": [],
                        "authority_id": str(ent.get("authority_id") or ""),
                    },
                )
                for cue in list(ent.get("aliases_he") or []) + list(zr.get("extra_cues") or []):
                    cs = str(cue).strip()
                    if cs:
                        bucket["cues"].add(cs)
                for pref in zr.get("allowed_sefaria_prefixes") or []:
                    ps = str(pref)
                    if ps and ps not in bucket["allowed_sefaria_prefixes"]:
                        bucket["allowed_sefaria_prefixes"].append(ps)
                for cat in zr.get("allowed_categories") or []:
                    cs = str(cat).strip()
                    if cs:
                        bucket["allowed_categories"].add(cs)
                for mz in zr.get("merge_into_zones") or []:
                    ms = str(mz).strip()
                    if ms and ms not in bucket["merge_into_zones"]:
                        bucket["merge_into_zones"].append(ms)
                bucket["allow_embedded_tanach"] = bucket["allow_embedded_tanach"] and bool(
                    zr.get("allow_embedded_tanach", True)
                )
                bucket["allow_unrestricted"] = bucket["allow_unrestricted"] or bool(zr.get("allow_unrestricted", False))
                bucket["is_explicit"] = bucket["is_explicit"] or bool(zr.get("is_explicit", False))
                bucket["enforce_hilchot_specificity"] = bucket["enforce_hilchot_specificity"] or bool(
                    zr.get("enforce_hilchot_specificity", False)
                )
                bucket["merge_window"] = max(bucket["merge_window"], int(zr.get("merge_window", 3)))

        eff_lp = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
        learned_compat: dict[str, set[str]] = {}
        rejected_pairs: set[tuple[str, str]] = set()
        if eff_lp.is_file():
            store = AdaptiveLearningStore.load(eff_lp)
            for zid, cues in store.get_learned_zone_cues().items():
                if zid in grouped:
                    grouped[zid]["cues"].update(cues)
            for zid, cats in store.get_learned_zone_compat().items():
                learned_compat[zid] = set(cats)
            rejected_pairs = store.get_rejected_zone_pairs()
            for brk in sorted(store.get_learned_discourse_breaks()):
                if brk and brk not in doc_breaks:
                    doc_breaks.append(brk)

        rules = {
            zid: ZoneRule(
                zone_id=b["zone_id"],
                cues=frozenset(b["cues"]),
                allowed_sefaria_prefixes=tuple(b["allowed_sefaria_prefixes"]),
                allowed_categories=frozenset(b["allowed_categories"]),
                allow_embedded_tanach=b["allow_embedded_tanach"],
                allow_unrestricted=b["allow_unrestricted"],
                is_explicit=b["is_explicit"],
                enforce_hilchot_specificity=b["enforce_hilchot_specificity"],
                merge_window=b["merge_window"],
                merge_into_zones=tuple(b["merge_into_zones"]),
                authority_id=b["authority_id"],
            )
            for zid, b in grouped.items()
        }
        return cls(
            rules=rules,
            learned_compat={k: frozenset(v) for k, v in learned_compat.items()},
            rejected_pairs=frozenset(rejected_pairs),
            discourse_breaks=tuple(doc_breaks),
        )

    def explicit_zone_ids(self) -> frozenset[str]:
        return self._explicit_ids

    def discourse_break_phrases(self) -> tuple[str, ...]:
        return self._discourse_breaks

    def get_rule(self, zone_id: str) -> ZoneRule | None:
        return self.rules.get(zone_id)

    def classify_token(self, qtok: str, bare: str) -> ZoneRule | None:
        for rule in self.ordered_rules:
            if not rule.cues:
                continue
            if qtok in rule.cues or bare in rule.cues:
                return rule
            # Merge-bridge cues (e.g. `א"ר`) match exact/learned stems rather than arbitrary proclitics
            if not rule.merge_into_zones and hn.strip_proclitic_prefix(qtok, rule.cues, allow_leading_he_drop=True):
                return rule
        return None

    def is_compatible(self, zone: CitationZone | Mapping[str, Any], sref: str, overlap: float = 0.0) -> bool:
        z_kind = zone["cue_kind"] if isinstance(zone, Mapping) else zone.cue_kind
        rule = self.get_rule(z_kind)
        if rule is None:
            return True
        cat = hrr.citation_category_for_ref(sref)
        prefix_ok = bool(rule.allowed_sefaria_prefixes) and sref.startswith(rule.allowed_sefaria_prefixes)

        if (z_kind, cat) in self.rejected_pairs and not prefix_ok:
            return False

        if rule.allow_unrestricted:
            return True

        if rule.enforce_hilchot_specificity and prefix_ok:
            raw_locus = (zone.get("locus_text") if isinstance(zone, Mapping) else zone.locus_text) or ""
            locus = strip_nikud(raw_locus).replace("״", '"').replace("׳", "'")
            for heb_kws, en_subs in HILCHOT_ENGLISH_KEYWORDS:
                if any(k in locus for k in heb_kws):
                    return any(es in sref for es in en_subs)
            return True

        cat_ok = cat in rule.allowed_categories or cat in self.learned_compat.get(z_kind, frozenset())
        if prefix_ok or cat_ok:
            return True

        return bool(rule.allow_embedded_tanach and cat == "tanach" and overlap >= 0.85)


_ZONE_REGISTRY_CACHE: dict[tuple[str, int, str, int], ZoneRegistry] = {}


def clear_zone_registry_cache() -> None:
    """Clear cached `ZoneRegistry` instances (e.g., after learning store or registry updates in tests)."""
    _ZONE_REGISTRY_CACHE.clear()


def get_zone_registry(
    registry_path: Path | None = None,
    learning_path: Path | None = None,
) -> ZoneRegistry:
    """Return cached `ZoneRegistry` backed by `authority_cues_registry.json` and `AdaptiveLearningStore`."""
    rp = Path(registry_path) if registry_path is not None else DEFAULT_REGISTRY_PATH
    lp = Path(learning_path) if learning_path is not None else DEFAULT_LEARNING_PATH
    if not rp.is_absolute():
        rp = rp.resolve()
    if not lp.is_absolute():
        lp = lp.resolve()
    r_mtime = rp.stat().st_mtime_ns if rp.is_file() else -1
    l_mtime = lp.stat().st_mtime_ns if lp.is_file() else -1
    key = (str(rp), r_mtime, str(lp), l_mtime)
    cached = _ZONE_REGISTRY_CACHE.get(key)
    if cached is not None:
        return cached
    loaded = ZoneRegistry.load(registry_path=rp, learning_path=lp)
    _ZONE_REGISTRY_CACHE[key] = loaded
    return loaded


strip_nikud = functools.partial(ht.strip_diacritics, strip_nun_hafukha=True)


def norm_cons(text: str) -> str:
    """Search key built on `smlib.hebrew_norm.norm_cons` with non-Hebrew punctuation collapsed."""
    return re.sub(r"\s+", " ", NON_HEB_RE.sub(" ", hn.norm_cons(text))).strip()


def expand_aramaic_abbrs(text: str) -> str:
    return hn.expand_search_abbreviations(text, include_aramaic=True)


def skeleton_vav_yod(text: str) -> str:
    return hn.skeleton_vav_yod(text)


def aramaic_stem_norm(word: str) -> str:
    return hn.aramaic_stem_norm(word)


def aramaic_skeleton(text: str) -> str:
    return hn.aramaic_skeleton(text)


def tokenize_raw(source_raw: str) -> list[ZoneToken]:
    toks: list[ZoneToken] = []
    for idx, m in enumerate(re.finditer(r"\S+", source_raw)):
        w_raw = m.group(0)
        toks.append(
            ZoneToken(
                w=idx,
                raw=w_raw,
                cs=m.start(),
                ce=m.end(),
                cons=norm_cons(w_raw),
            )
        )
    return toks


def _norm_cue_token(raw_tok: str) -> str:
    t = strip_nikud(raw_tok).replace("״", '"').replace("׳", "'")
    return t.strip(".,;:?!()[]\"'").replace('""', '"')


def _norm_cue_with_quotes(raw_tok: str) -> str:
    t = strip_nikud(raw_tok).replace("״", '"').replace("׳", "'")
    return t.strip(".,;:?!()[]")


def classify_cue_at(tokens: Sequence[ZoneToken | Mapping[str, Any]], idx: int) -> str | None:
    raw_t = tokens[idx]["raw"]
    qtok = _norm_cue_with_quotes(raw_t)
    bare = qtok.strip("'\"")
    reg = get_zone_registry()
    # Multi-word Rambam locus: "ה' מלכים" / "ה' מלאכים" / "הלכות תשובה" / "סוף ה' מלאכים"
    if hn.matches_with_proclitics(qtok, {"ה'", "סוף", "הל'", "הלכות"}):
        win = " ".join(_norm_cue_with_quotes(t["raw"]) for t in tokens[idx : min(len(tokens), idx + 3)])
        if _RAMBAM_LOCUS_RE.search(win) and reg.get_rule("rambam") is not None:
            return "rambam"
    if qtok == "ה'" and idx > 0 and _norm_cue_with_quotes(tokens[idx - 1]["raw"]) in {"ובסוף", "בסוף"}:
        # handled at "ובסוף"
        return None
    rule = reg.classify_token(qtok, bare)
    return rule.zone_id if rule is not None else None


def _classify_ner_span_kind(span: Mapping[str, Any]) -> str | None:
    """Map a high-confidence `berel-linker-ner` `Cit` span into a `ZoneRegistry` zone kind."""
    if str(span.get("label") or "") != "Cit" or float(span.get("score") or 0.0) < 0.75:
        return None
    probe = f"{span.get('work_he') or ''} {span.get('surface_he') or ''}".strip()
    if not probe:
        return None
    reg = get_zone_registry()
    for tok_raw in probe.split():
        qtok = _norm_cue_with_quotes(tok_raw)
        bare = qtok.strip("'\"")
        rule = reg.classify_token(qtok, bare)
        if rule is not None:
            return rule.zone_id
    return None


def partition_citation_zones(
    source_raw: str,
    tokens: Sequence[ZoneToken | Mapping[str, Any]] | None = None,
    *,
    ner_spans: list[dict[str, Any]] | None = None,
) -> list[CitationZone]:
    """
    Partition a segment into non-overlapping citation zones bounded by explicit source
    introducers and discourse commentary transitions.
    """
    if tokens is None:
        tokens = tokenize_raw(source_raw)
    if not tokens:
        return []

    reg = get_zone_registry()
    discourse_breaks = reg.discourse_break_phrases()
    n = len(tokens)
    boundaries: list[tuple[int, str, str, str]] = [(0, "opening", "", "")]

    ner_by_tok: dict[int, str] = {}
    if ner_spans:
        for nsp in ner_spans:
            n_kind = _classify_ner_span_kind(nsp)
            if not n_kind:
                continue
            ncs = int(nsp.get("char_start") or 0)
            nce = int(nsp.get("char_end") or 0)
            for ti, tok in enumerate(tokens):
                if not (tok["ce"] <= ncs or tok["cs"] >= nce):
                    ner_by_tok.setdefault(ti, n_kind)
                    break

    for i in range(n):
        prev_raw = tokens[i - 1]["raw"] if i > 0 else ""
        has_prev_punct = i == 0 or prev_raw.endswith((",", ".", ";", ":"))

        # Check discourse transitions first (end previous citation zone)
        if has_prev_punct and i > 0:
            win_str = " ".join(tokens[k]["cons"] for k in range(i, min(n, i + 3)))
            if any(win_str.startswith(dp) for dp in discourse_breaks):
                if boundaries[-1][0] != i:
                    boundaries.append((i, "discourse", win_str, ""))
                continue

        ckind = classify_cue_at(tokens, i) or ner_by_tok.get(i)
        if ckind is None:
            continue

        crule = reg.get_rule(ckind)
        auth_id = crule.authority_id if crule is not None else ""
        w_lim = crule.merge_window if crule is not None else 3
        last_w, last_kind, _, _ = boundaries[-1]
        if (
            crule is not None
            and crule.merge_into_zones
            and last_kind in crule.merge_into_zones
            and (i - last_w) <= w_lim
        ):
            continue
        if ckind == last_kind and (i - last_w) <= w_lim and not has_prev_punct:
            continue

        boundaries.append((i, ckind, tokens[i]["raw"], auth_id))

    zones: list[CitationZone] = []
    for idx, (sw, kind, cue_tok, auth_id) in enumerate(boundaries):
        ew = (boundaries[idx + 1][0] - 1) if idx + 1 < len(boundaries) else (n - 1)
        if ew < sw:
            continue
        locus_slice = " ".join(t["raw"] for t in tokens[sw : min(n, sw + 7)])
        zones.append(
            CitationZone(
                z_idx=idx,
                start_w=sw,
                end_w=ew,
                cs=tokens[sw]["cs"],
                ce=tokens[ew]["ce"],
                cue_kind=kind,
                cue_tok=cue_tok,
                locus_text=locus_slice,
                authority_id=auth_id,
            )
        )
    return zones


def compatible_zone_for_ref(zone: CitationZone | Mapping[str, Any], sref: str, overlap: float = 0.0) -> bool:
    """
    Check whether a candidate Sefaria reference is allowed to anchor inside a given cue zone.
    Prevents cross-wiring across clauses and hijacking inside another commentator's quote.
    """
    return get_zone_registry().is_compatible(zone, sref, overlap=overlap)


def classify_text_zone(text: str) -> tuple[str, str] | None:
    """Return `(zone_id, cue_tok)` for the first recognized zone cue in `text`, or `None`."""
    toks = tokenize_raw(text)
    for i, tok in enumerate(toks):
        zid = classify_cue_at(toks, i)
        if zid:
            return zid, tok.raw
    return None


def make_zone_outcome(
    *,
    cue_or_text: str,
    sefaria_ref: str,
    accepted: bool,
    maamar_id: str = "",
    zone_id_hint: str = "",
) -> ZoneCompatibilityOutcome | None:
    """Build a `ZoneCompatibilityOutcome` if `zone_id_hint` or `cue_or_text` resolves to a registered zone."""
    sref = str(sefaria_ref or "").strip()
    if not sref:
        return None
    det = classify_text_zone(cue_or_text)
    zid = str(zone_id_hint or "").strip() or (det[0] if det else "")
    if not zid:
        return None
    cue_words = str(cue_or_text or "").strip().split()
    cue_tok = det[1] if det else (cue_words[0] if len(cue_words) == 1 else "")
    return ZoneCompatibilityOutcome(
        zone_id=zid,
        cue_tok=cue_tok,
        sefaria_ref=sref,
        category=hrr.citation_category_for_ref(sref),
        accepted=bool(accepted),
        maamar_id=str(maamar_id or ""),
    )


def _strip_edge_tokens(tokens: Sequence[ZoneToken | Mapping[str, Any]], w_start: int, w_end: int) -> tuple[int, int]:
    """Ensure clean start/end token trimming without empty punctuation or whitespace."""
    while w_start < w_end and not tokens[w_start]["cons"] and tokens[w_start]["raw"] not in ('"', "'"):
        w_start += 1
    while w_end > w_start and not tokens[w_end]["cons"] and not tokens[w_end]["raw"].startswith(("וכו", "וגו")):
        w_end -= 1
    return w_start, w_end


def trim_char_span(source_raw: str, cs: int, ce: int) -> tuple[int, int, str]:
    while cs < ce and source_raw[cs].isspace():
        cs += 1
    while ce > cs and source_raw[ce - 1].isspace():
        ce -= 1
    # Trim trailing sentence punctuation while keeping geresh/gershayim/quotes intact
    while ce > cs and source_raw[ce - 1] in ",.;:?!":
        ce -= 1
    return cs, ce, source_raw[cs:ce]


_STOPWORDS_SKEL = hn.STOPWORDS_SKEL


def _word_overlap_core(q_str: str, t_str: str, stop_words: set[str] | frozenset[str]) -> float:
    return cm._word_overlap_core(q_str, t_str, stop_words)


_ARAMAIC_STOPWORDS_SKEL = hn.ARAMAIC_STOPWORDS_SKEL


def asymmetric_word_overlap(phrase_text: str, target_he: str) -> float:
    return cm.asymmetric_word_overlap(phrase_text, target_he)


def find_zone_constrained_anchor(
    source_raw: str,
    target_he: str,
    sref: str,
    zones: Sequence[CitationZone | Mapping[str, Any]] | None = None,
    tokens: Sequence[ZoneToken | Mapping[str, Any]] | None = None,
) -> tuple[int, int, str, float] | None:
    """
    Find the best matching word span inside zones compatible with `sref`.
    Expands windows up to the full matching clause instead of capping at 6-8 words.
    """
    if tokens is None:
        tokens = tokenize_raw(source_raw)
    if not tokens:
        return None
    if zones is None:
        zones = partition_citation_zones(source_raw, tokens)

    reg = get_zone_registry()
    target_words = set(w for w in norm_cons(target_he).split() if len(w) >= 2)
    t_cons_str = norm_cons(target_he)
    if not target_words:
        return None

    best_score = 0.0
    best_tok_range: tuple[int, int] | None = None

    for z in zones:
        # First check zone compatibility optimistically at 0.90 if tanach, else exact category check
        cat = hrr.citation_category_for_ref(sref)
        prelim_ok = compatible_zone_for_ref(z, sref, overlap=0.90 if cat == "tanach" else 0.0)
        if not prelim_ok:
            continue
        direct_zone_ok = compatible_zone_for_ref(z, sref, overlap=0.0)

        z_sw, z_ew = z["start_w"], z["end_w"]
        z_len = z_ew - z_sw + 1
        max_win = min(32, z_len)
        for win in range(3, max_win + 1):
            for wi in range(z_sw, z_ew - win + 2):
                wj = wi + win - 1
                sub_toks = tokens[wi : wj + 1]
                w_list = [w for t in sub_toks if t["cons"] for w in t["cons"].split() if len(w) >= 2]
                if not w_list:
                    continue
                w_set = set(w_list)
                inter = len(w_set & target_words)
                if inter < 2:
                    continue
                # Precision-first span score + bonus for exact contiguous substring match
                prec = inter / len(w_list)
                sub_cons = " ".join(t["cons"] for t in sub_toks if t["cons"])
                exact_bonus = 0.25 if sub_cons in t_cons_str else 0.0
                # Prefer longer matching quote when precision holds >= 0.72
                len_bonus = min(0.18, 0.008 * inter) if prec >= 0.70 else 0.0
                score = prec * 0.78 + exact_bonus + len_bonus
                # Enforce TRUE lexical overlap gate for embedded Tanach inside commentator zones (avoid inflated bonus bypass)
                if not direct_zone_ok:
                    sub_raw = source_raw[sub_toks[0]["cs"] : sub_toks[-1]["ce"]]
                    lex_ov = asymmetric_word_overlap(sub_raw, target_he)
                    if not compatible_zone_for_ref(z, sref, overlap=lex_ov):
                        continue
                # Slightly prefer zones whose cue matches an active registry rule explicitly
                if reg.get_rule(z["cue_kind"]) is not None:
                    score += 0.04
                if score > best_score:
                    best_score = score
                    best_tok_range = (wi, wj)

    if not best_tok_range:
        return None

    wi, wj = best_tok_range

    # Expand boundary by 1 token if proclitic/inflectional edge word (`משהרס ... נבנית`) matches target_words
    def _edge_tok_matches(tok_raw: str) -> bool:
        c_str = norm_cons(tok_raw)
        ws = [w for w in c_str.split() if len(w) >= 2]
        for w in ws:
            if w in target_words:
                return True
            if hn.strip_proclitic_prefix(w, target_words, allow_leading_he_drop=True) is not None:
                return True
            if len(w) >= 4 and any(tw.startswith(w[:3]) for tw in target_words if len(tw) >= 4):
                return True
        return False

    if wi > 0 and _edge_tok_matches(tokens[wi - 1]["raw"]):
        # Only extend backward within same zone/sentence
        if not any(ch in tokens[wi - 1]["raw"] for ch in (".", "?", ";")):
            wi -= 1
    if wj + 1 < len(tokens) and _edge_tok_matches(tokens[wj + 1]["raw"]):
        if not any(ch in tokens[wj]["raw"] for ch in (".", "?", ";")):
            wj += 1
    # Extend trailing "וכו'" / "וגו'" if immediately following the matched quote in the same zone
    if wj + 1 < len(tokens):
        nxt_raw = tokens[wj + 1]["raw"].strip(",.;:")
        if nxt_raw in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
            wj += 1

    cs, ce, ex = trim_char_span(source_raw, tokens[wi]["cs"], tokens[wj]["ce"])
    m_cc = re.match(r"^([^,]{1,24}),\s*(?:ו?ע\"כ|ולכן|לכן|לכך|אך|אבל)\s+(.+)$", ex)
    if m_cc and not _edge_tok_matches(m_cc.group(1)):
        cs += m_cc.start(2)
        ex = source_raw[cs:ce]
    return cs, ce, ex, round(min(1.0, best_score), 3)


def resolve_coarse_tanach_ref(
    conn: sqlite3.Connection | sqlite3.Cursor,
    sref: str,
    anchor_text: str,
    *,
    min_overlap: float = 0.55,
) -> tuple[str, str, str, float] | None:
    """Resolve a chapter/parsha Tanach container ref (`Genesis 44`, `Genesis 41:1-44:17`)
    down to the best-scoring single verse row in SQLite `segments`.
    """
    if not cm.is_coarse_tanach_ref(sref):
        return None
    bounds = cm.parse_coarse_tanach_bounds(sref)
    if bounds is None or not (anchor_text or "").strip():
        return None
    book_en, ch1, v1, ch2, v2 = bounds
    if (ch2 - ch1) > 20:
        ch2 = ch1 + 20

    best: tuple[float, str, str, str] | None = None
    for ch in range(ch1, ch2 + 1):
        try:
            rows = conn.execute(
                """
                SELECT sefaria_ref,
                       COALESCE(NULLIF(he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = segments.sefaria_ref)),
                       he_text
                FROM segments
                WHERE sefaria_ref LIKE ? AND sefaria_ref NOT LIKE '%-%' AND category = 'tanach'
                """,
                (f"{book_en} {ch}:%",),
            ).fetchall()
        except sqlite3.Error as exc:
            log.debug("resolve_coarse_tanach_ref query failed for %s ch %d: %s", book_en, ch, exc)
            continue
        for rsref, rhref, rhe in rows:
            if not rhe:
                continue
            vb = cm.parse_coarse_tanach_bounds(rsref)
            if vb is None or vb[1] != ch or vb[2] != vb[4]:
                continue
            v_num = vb[2]
            if ch == ch1 and v_num < v1:
                continue
            if ch == ch2 and v_num > v2:
                continue
            ov = asymmetric_word_overlap(anchor_text, rhe)
            if best is None or ov > best[0]:
                best = (ov, rsref, rhref or "", rhe)

    if best is None or best[0] < min_overlap:
        return None
    return best[1], best[2], best[3], round(best[0], 3)


_PAREN_SOURCE_HINT_RE = re.compile(r"\(([^()]{3,45})\)")
_BIDIR_CLAUSE_BREAK_CONS: frozenset[str] = frozenset(
    {"היינו", "הינו", "לכן", "לכך", "עכ", "ע״כ", "כלומר", "פירוש", "רוצה", "לומר"}
)


def _norm_token_set(text: str) -> set[str]:
    cleaned = norm_cons(rtr.expand_unambiguous_acronyms_for_search(text or ""))
    out: set[str] = set()
    for tok in cleaned.split():
        if len(tok) < 2:
            continue
        out.add(tok)
        st = hn.strip_proclitics(tok, max_strip=1, min_stem_len=2)
        if st:
            out.add(st)
    return out


def extend_candidate_span_bidirectional(
    source_raw: str,
    tokens: Sequence[ZoneToken | Mapping[str, Any]],
    w0: int,
    w1: int,
    target_he_text: str,
    *,
    z_sw: int,
    z_ew: int,
) -> tuple[int, int]:
    """Greedily extend `(w0, w1)` leftward and rightward inside zone bounds against `target_he_text`."""
    tgt_stems = _norm_token_set(target_he_text)
    if not tgt_stems:
        return w0, w1

    def _tok_matches(tok_raw: str) -> bool:
        cons = norm_cons(rtr.expand_unambiguous_acronyms_for_search(tok_raw))
        if not cons:
            return False
        if hn.matches_with_proclitics(cons, _BIDIR_CLAUSE_BREAK_CONS) and cons not in tgt_stems:
            return False
        tok_stems = set(_norm_token_set(tok_raw))
        for s in list(tok_stems):
            if len(s) >= 4 and s.endswith(("ות", "ים")):
                tok_stems.add(s[:-2])
            elif len(s) >= 3 and s.endswith("ה"):
                tok_stems.add(s[:-1])
        if tok_stems & tgt_stems:
            return True
        return any(len(s) >= 3 and any(s in ts or ts in s for ts in tgt_stems if len(ts) >= 3) for s in tok_stems)

    # Extend right up to 1 skipped stopword/quote-gap
    cur_r = w1
    while cur_r + 1 <= z_ew:
        nxt_raw = str(tokens[cur_r + 1]["raw"])
        nxt_cons = norm_cons(nxt_raw)
        if hn.matches_with_proclitics(nxt_cons, _BIDIR_CLAUSE_BREAK_CONS):
            break
        if _tok_matches(nxt_raw):
            cur_r += 1
            continue
        if (nxt_cons in STOPWORDS_HE or nxt_cons in ("וגו", "וכו", "את", "אל", "על")) and cur_r + 2 <= z_ew:
            if _tok_matches(str(tokens[cur_r + 2]["raw"])):
                cur_r += 2
                continue
        break

    # Extend left up to 1 skipped stopword/quote-gap (never consume explicit attribution cues)
    cur_l = w0
    while cur_l - 1 >= z_sw:
        prv_raw = str(tokens[cur_l - 1]["raw"])
        prv_cons = norm_cons(prv_raw)
        if prv_cons in ("כתיב", "דכתיב", "שנאמר", "זשה", "אמרו", "במדרש", "במדרת"):
            break
        if _tok_matches(prv_raw):
            cur_l -= 1
            continue
        if (prv_cons in STOPWORDS_HE or prv_cons in ("את", "אל", "על")) and cur_l - 2 >= z_sw:
            prv2_raw = str(tokens[cur_l - 2]["raw"])
            if norm_cons(prv2_raw) not in ("כתיב", "דכתיב", "שנאמר") and _tok_matches(prv2_raw):
                cur_l -= 2
                continue
        break

    return _strip_edge_tokens(tokens, cur_l, cur_r)


def _stem_variants(stem: str) -> set[str]:
    """Return morphological suffix variants (`-ות/-ים/-ה/-ו`) of a normalized skeleton stem."""
    out = {stem}
    if len(stem) >= 4 and stem.endswith(("ות", "ים")):
        out.add(hn.skeleton_word_clean(stem[:-2]))
    if len(stem) >= 3 and stem.endswith(("ה", "ו")):
        out.add(hn.skeleton_word_clean(stem[:-1]))
    return out


@functools.lru_cache(maxsize=2048)
def _proclitic_target_toks_cached(target_he: str) -> tuple[tuple[str, ...], dict[str, frozenset[str]]]:
    t_toks = tuple(
        hn.skeleton_word_clean(hn.strip_proclitics(w, max_strip=2, min_stem_len=3))
        for w in norm_cons(rtr.expand_unambiguous_acronyms_for_search((target_he or "").replace("\u05be", " "))).split()
        if len(w) >= 2
    )
    tw_variants_map = {tw: frozenset(_stem_variants(tw)) for tw in set(t_toks)}
    return t_toks, tw_variants_map


def _proclitic_stem_overlap(phrase_text: str, target_he: str) -> float:
    """Sliding-window localized overlap allowing proclitics, vav/yod plene, and plural/fem suffixes."""
    p_toks = [
        hn.skeleton_word_clean(hn.strip_proclitics(w, max_strip=2, min_stem_len=3))
        for w in norm_cons(
            rtr.expand_unambiguous_acronyms_for_search((phrase_text or "").replace("\u05be", " "))
        ).split()
        if len(w) >= 2 and w not in STOPWORDS_HE and w not in ("וכו", "וגו")
    ]
    if len(p_toks) < 3:
        return 0.0
    t_toks, tw_variants_map = _proclitic_target_toks_cached(target_he or "")
    if not t_toks:
        return 0.0

    win_len = max(20, 3 * len(p_toks))
    if len(t_toks) <= win_len:
        win_starts = [0]
    else:
        step = max(1, win_len // 4)
        win_starts = list(range(0, len(t_toks) - win_len + 1, step))
        tail_start = len(t_toks) - win_len
        if win_starts[-1] != tail_start:
            win_starts.append(tail_start)

    p_variants = [(pw, _stem_variants(pw)) for pw in p_toks]
    best_hits = 0
    for ws in win_starts:
        w_set = set(t_toks[ws : ws + win_len])
        w_variants: set[str] = set()
        for tw in w_set:
            w_variants.update(tw_variants_map[tw])
        hits = sum(
            1
            for pw, pvars in p_variants
            if (pvars & w_variants)
            or (
                len(pw) >= 4
                and any(
                    len(tw) >= 4 and abs(len(pw) - len(tw)) <= 2 and (tw.startswith(pw[:4]) or pw.startswith(tw[:4]))
                    for tw in w_set
                )
            )
        )
        if hits > best_hits:
            best_hits = hits
            if best_hits == len(p_toks):
                break
    return best_hits / len(p_toks)


@functools.lru_cache(maxsize=1)
def _named_work_prefix_index() -> dict[str, tuple[str, ...]]:
    """Build Hebrew alias -> Sefaria prefix tuple from `WorksRegistry` for classical (Tier <= 4) works."""
    idx: dict[str, list[str]] = {}
    skip_generic = frozenset({"ספר", "מדרש", "גמרא", "תלמוד", "תורה", "זוהר", "פירוש"})
    for w in _REG.works:
        if w.chronology_tier is None or w.chronology_tier > chron.TIER_RISHONIM or not w.sefaria_prefixes:
            continue
        names = [w.sefer_he, *w.aliases_he]
        for nm in names:
            k = (nm or "").strip()
            if len(k) < 2 or k in skip_generic:
                continue
            bucket = idx.setdefault(k, [])
            for pref in w.sefaria_prefixes:
                if pref not in bucket:
                    bucket.append(pref)
    return {k: tuple(v) for k, v in idx.items()}


def _detect_named_work_prefixes(local_context_he: str) -> tuple[str, ...]:
    """Detect explicitly named classical work Sefaria prefixes in `local_context_he`."""
    ctx = (local_context_he or "").strip()
    if not ctx:
        return ()
    idx = _named_work_prefix_index()
    # Prefer longest multi-word alias first, then proclitic-aware token match
    for multi in sorted((k for k in idx if " " in k), key=len, reverse=True):
        if multi in ctx:
            return idx[multi]
    single_keys = {k for k in idx if " " not in k}
    for raw_tok in ctx.split():
        tok_no_outer = raw_tok.strip(",.;:()[]?!")
        if tok_no_outer in idx:
            return idx[tok_no_outer]
        hit = hn.strip_proclitic_prefix(tok_no_outer, single_keys)
        if hit is not None:
            return idx[hit[1]]
        cleaned = raw_tok.strip(",.;:()[]?!\"'״׳")
        if cleaned in idx:
            return idx[cleaned]
    return ()


def trace_primary_ancestor_from_late_hits(
    conn: sqlite3.Connection | sqlite3.Cursor,
    phrase_raw: str,
    late_he_text: str,
    *,
    local_context_he: str = "",
    phase2_cache: dict[tuple[str, str], tuple[str, str, str, str, float] | None] | None = None,
    phase2_fts_cache: dict[str, list[tuple[Any, ...]]] | None = None,
) -> tuple[str, str, str, str, float] | None:
    """When FTS hits a Tier >= 4 secondary work, trace parenthetical refs or Tier 1-4 FTS rows."""
    clean_phrase = re.sub(r"\b(?:וכו|וגו)['\"״׳]*", " ", (phrase_raw or "").replace("\u05be", " "))
    raw_qw = [
        w
        for w in norm_cons(rtr.expand_unambiguous_acronyms_for_search(clean_phrase)).split()
        if len(w) >= 2 and w not in STOPWORDS_HE and w not in ("וכו", "וגו")
    ]
    q_words = [
        w
        for idx_q, w in enumerate(raw_qw)
        if not (idx_q < 2 and w in {"אלא", "שהרי", "וזה", "דאיתא", "אמרו", "זל", "לפיכך"})
    ]
    if len(q_words) < 2:
        q_words = raw_qw
    if len(q_words) < 2:
        return None

    cols, has_seg_he_refs, _ = get_segments_schema_meta(conn.connection if isinstance(conn, sqlite3.Cursor) else conn)
    has_tier = "chronology_tier" in cols
    he_ref_expr = (
        "COALESCE(NULLIF(s.he_ref, ''), (SELECT he_ref FROM seg_he_refs WHERE sefaria_ref = s.sefaria_ref))"
        if has_seg_he_refs
        else "s.he_ref"
    )

    # 1. Check parenthetical classical citation hints embedded in the late witness text
    for m_par in _PAREN_SOURCE_HINT_RE.finditer(late_he_text or ""):
        hint = m_par.group(1).strip()
        if len(hint) < 3:
            continue
        cand_sref = hrr.parse_hebrew_classical_ref(hint)
        if cand_sref:
            try:
                row = conn.execute(
                    f"SELECT s.sefaria_ref, {he_ref_expr}, s.category, s.he_text FROM segments s WHERE s.sefaria_ref=?",
                    (cand_sref,),
                ).fetchone()
            except sqlite3.Error:
                row = None
            if row and row[3]:
                ov = asymmetric_word_overlap(phrase_raw, row[3])
                if ov >= 0.72:
                    canon_cat = hrr.citation_category_for_ref(row[0], row[2])
                    t_tier, _ = chron.classify_witness_chronology(row[0], row[2] or canon_cat)
                    if t_tier <= chron.TIER_RISHONIM:
                        return row[0], str(row[1] or ""), canon_cat, str(row[3]), ov

    # 2. Query Tier 1-4 rows directly with core content terms (+ middle/tail & proclitic-stripped fallbacks).
    # Phase 2 depends only on (clean_phrase, local_context_he, liturgical_hint), NOT on which late witness matched!
    ctx_all = f"{late_he_text} {local_context_he}"
    liturgical_hint = any(
        cue in ctx_all for cue in ("אומרים", "במנחה", "בשחרית", "בערבית", "במוסף", "בסדור", "בסידור", "תפלה", "תפלות")
    )
    p2_key = (norm_cons(clean_phrase), f"{local_context_he}|L{int(liturgical_hint)}")
    if phase2_cache is not None and p2_key in phase2_cache:
        return phase2_cache[p2_key]
    queries_to_try: list[str] = [f"NEAR({' '.join(chr(34) + w + chr(34) for w in q_words[:4])}, 10)"]
    stripped_all = [hn.strip_proclitics(w, max_strip=1, min_stem_len=3) for w in q_words]
    if stripped_all[:4] != q_words[:4]:
        queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in stripped_all[:4])}, 12)")
    if len(q_words) >= 3:
        # Subsets handle MT defective vs. Ashkenazi plene (`ומחוקק` vs `ומחקק`, `יחדיו` vs `יחדו`, `הקדים`+`רחמים`)
        for drop_idx in range(min(4, len(q_words))):
            sub_w = [w for idx_w, w in enumerate(q_words[:4]) if idx_w != drop_idx]
            if len(sub_w) >= 2:
                queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in sub_w[:3])}, 12)")
        sub_s = [w for w in stripped_all[1:4] if len(w) >= 3]
        if len(sub_s) >= 2:
            queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in sub_s)}, 12)")
        if len(q_words) >= 4:
            queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in q_words[1:3])}, 8)")
    if len(q_words) >= 5:
        mid_w = [w for w in q_words[1:-1] if len(w) >= 3]
        if len(mid_w) >= 3:
            queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in mid_w[:3])}, 12)")
        tail_w = [w for w in q_words[-4:] if len(w) >= 3][:3]
        if len(tail_w) >= 2:
            queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in tail_w)}, 12)")
        stripped_core = [stripped_all[1], stripped_all[len(q_words) // 2], stripped_all[-1]]
        if len(stripped_core) >= 2:
            queries_to_try.append(f"NEAR({' '.join(chr(34) + w + chr(34) for w in stripped_core)}, 14)")

    named_prefs = _detect_named_work_prefixes(local_context_he)

    wc_cond = "AND s.word_count <= 2500" if "word_count" in cols else ""
    tier_cond = f"AND COALESCE(s.chronology_tier, 6) <= {chron.TIER_RISHONIM}" if has_tier else ""
    rows: list[tuple[Any, ...]] = []
    seen_rs: set[str] = set()
    if named_prefs:
        named_queries = list(queries_to_try)
        for p_idx in range(len(q_words) - 1):
            pair_q = f'NEAR("{q_words[p_idx]}" "{q_words[p_idx + 1]}", 18)'
            if pair_q not in named_queries:
                named_queries.append(pair_q)
            sp_q = f'NEAR("{stripped_all[p_idx]}" "{stripped_all[p_idx + 1]}", 18)'
            if sp_q not in named_queries:
                named_queries.append(sp_q)
        for p_pref in named_prefs[:3]:
            p_like = f"{p_pref}%"
            for nq in named_queries:
                try:
                    hits_named = conn.execute(
                        f"""
                        SELECT s.sefaria_ref, {he_ref_expr}, s.category, s.he_text
                        FROM segments_fts f
                        JOIN segments s ON s.rowid = f.rowid
                        WHERE f.he_consonants MATCH ? {wc_cond}
                          AND s.sefaria_ref LIKE ?
                          {tier_cond}
                        LIMIT 16
                        """,
                        (nq, p_like),
                    ).fetchall()
                    for r_hit in hits_named:
                        if r_hit[0] not in seen_rs:
                            seen_rs.add(r_hit[0])
                            rows.append(r_hit)
                except sqlite3.Error:
                    continue

    for nq in queries_to_try:
        if phase2_fts_cache is not None and nq in phase2_fts_cache:
            hits_nq = phase2_fts_cache[nq]
        else:
            try:
                hits_nq = conn.execute(
                    f"""
                    SELECT s.sefaria_ref, {he_ref_expr}, s.category, s.he_text
                    FROM segments_fts f
                    JOIN segments s ON s.rowid = f.rowid
                    WHERE f.he_consonants MATCH ? {wc_cond}
                      AND s.category != 'shem_mishmuel'
                      AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
                      {tier_cond}
                    LIMIT 20
                    """,
                    (nq,),
                ).fetchall()
                if phase2_fts_cache is not None:
                    phase2_fts_cache[nq] = hits_nq
            except sqlite3.Error:
                continue
        for r_hit in hits_nq:
            if r_hit[0] not in seen_rs:
                seen_rs.add(r_hit[0])
                rows.append(r_hit)
        if len(rows) >= 12 and not liturgical_hint and not named_prefs:
            break

    best: tuple[tuple[int, float, int, int, int, int, int], tuple[str, str, str, str, float]] | None = None
    for rs, rhs, rcat, rhe in rows:
        if not rhe or hrr.is_non_classical_ref(rs):
            continue
        canon_cat = hrr.citation_category_for_ref(rs, rcat)
        tier, era_y = chron.classify_witness_chronology(rs, rcat or canon_cat)
        if era_y is not None and era_y > 1926:
            continue
        if tier > chron.TIER_RISHONIM:
            continue
        is_named_work = 1 if (named_prefs and any(str(rs).startswith(p) for p in named_prefs)) else 0
        ov = asymmetric_word_overlap(clean_phrase, rhe)
        stem_ov = _proclitic_stem_overlap(clean_phrase, rhe) if (ov >= 0.45 or is_named_work) else 0.0
        eff_ov = max(ov, stem_ov)
        min_ov = 0.60 if is_named_work else 0.72
        if eff_ov < min_ov:
            continue
        is_siddur = (
            1
            if (liturgical_hint and (str(rcat) == "siddur" or str(rs).startswith(("Siddur Ashkenaz", "Siddur Sefard"))))
            else 0
        )
        norm_cat = _REG.normalize_citation_category(canon_cat)
        skey = (
            is_named_work,
            round(eff_ov, 1),
            is_siddur,
            -tier,
            -(era_y if era_y is not None else 1900),
            -CLASSICAL_CAT_PRIORITY.get(norm_cat, 50),
            -len(rhe),
        )
        if best is None or skey > best[0]:
            best = (skey, (rs, str(rhs or ""), canon_cat, str(rhe), eff_ov))
    res_p2 = best[1] if best else None
    if phase2_cache is not None:
        phase2_cache[p2_key] = res_p2
    return res_p2


def scan_fts_candidates_in_segment(
    conn: sqlite3.Connection,
    source_raw: str,
    zones: Sequence[CitationZone | Mapping[str, Any]],
    tokens: Sequence[ZoneToken | Mapping[str, Any]],
    *,
    max_segment_seconds: float | None = 12.0,
    fts_cache: dict[str, list[tuple[str, str, str, str]]] | None = None,
    near_distance: int = 12,
    learning_path: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Deterministically scan each zone with 4-word FTS5 queries against `local_db/sefaria.sqlite`
    (containing full 39-book Tanach + Bavli + Midrash + Zohar + Rishonim), returning
    merged word-span candidates `w: [start_w, end_w]`.

    If `fts_cache` is passed across segments, callers must scope it to a single read-only
    SQLite connection/snapshot so cached FTS results remain consistent.
    """
    wd = ProgressWatchdog(
        "scan_fts_segment",
        total=len(zones),
        heartbeat_s=30.0,
        warn_item_s=10.0,
        max_item_s=max_segment_seconds,
        logger=log,
    )
    wd.start_item(f"segment_{len(tokens)}toks")
    candidates_by_zone_ref: dict[tuple[int, str], dict[str, Any]] = {}
    cols, _has_seg_he_refs, _has_fts = get_segments_schema_meta(conn)
    has_word_count = "word_count" in cols
    has_tier = "chronology_tier" in cols
    wc_clause = "AND s.word_count <= 2500" if has_word_count else ""
    if has_tier:
        fts_sql_primary = f"""
            SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
            FROM segments_fts f
            JOIN segments s ON s.rowid = f.rowid
            WHERE f.he_consonants MATCH ? {wc_clause}
              AND COALESCE(s.chronology_tier, 6) <= 4
              AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
            LIMIT 24
        """
        fts_sql_secondary = f"""
            SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
            FROM segments_fts f
            JOIN segments s ON s.rowid = f.rowid
            WHERE f.he_consonants MATCH ? {wc_clause}
              AND COALESCE(s.chronology_tier, 6) >= 5
              AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
            LIMIT 12
        """
        fts_queries = (fts_sql_primary, fts_sql_secondary)
    else:
        fts_sql_single = f"""
            SELECT s.sefaria_ref, s.he_ref, s.category, s.he_text
            FROM segments_fts f
            JOIN segments s ON s.rowid = f.rowid
            WHERE f.he_consonants MATCH ? {wc_clause}
              AND s.category != 'shem_mishmuel' AND s.sefaria_ref NOT LIKE 'Shem MiShmuel%'
            LIMIT 24
        """
        fts_queries = (fts_sql_single,)
    if fts_cache is None:
        fts_cache = {}
    elif len(fts_cache) > 50_000:
        fts_cache.clear()

    from smlib.adaptive_learning import get_cached_learning_store

    cocite_store = get_cached_learning_store(learning_path)
    zone_reg = get_zone_registry(learning_path=learning_path)
    matched_seg_refs: set[str] = set()
    cocite_partners: set[str] = set()
    coord_partners: set[str] = set()
    ref_meta_cache: dict[tuple[str, str], tuple[str, int, int | None]] = {}
    ancestor_cache: dict[tuple[str, str], tuple[str, str, str, str, float] | None] = {}
    ancestor_phase2_cache: dict[tuple[str, str], tuple[str, str, str, str, float] | None] = {}
    ancestor_p2_fts_cache: dict[str, list[tuple[Any, ...]]] = {}
    coarse_tanach_cache: dict[tuple[str, str], tuple[str, str, str, float] | None] = {}
    for z in zones:
        if wd.check_item_deadline():
            break
        z_sw, z_ew = z["start_w"], z["end_w"]
        step = 2 if z.get("cue_kind") in ("opening", "discourse") else 1
        prev_fts_q = ""
        # Collect content tokens in zone
        for i in range(z_sw, z_ew + 1, step):
            if wd.check_item_deadline():
                break
            # Build 4-word expanded window starting at token i
            win_end = min(z_ew, i + 5)
            phrase_raw = source_raw[tokens[i]["cs"] : tokens[win_end]["ce"]]
            exp_cons = norm_cons(rtr.expand_unambiguous_acronyms_for_search(phrase_raw))
            q_words = [w for w in exp_cons.split() if len(w) >= 2 and w not in {"וגו", "וכו", "כתיב", "דכתיב", "שנאמר"}]
            if len(q_words) < 3:
                continue
            # Require >= 2 non-stopword words so common particles don't explode FTS
            sig_words = [w for w in q_words if w not in STOPWORDS_HE]
            if len(sig_words) < 2:
                continue

            fts_terms = sig_words[:4] if len(sig_words) >= 3 else q_words[:4]
            quoted_terms = " ".join(f'"{w}"' for w in fts_terms)
            fts_q = (
                f"NEAR({quoted_terms}, {int(near_distance)})"
                if near_distance > 0 and len(fts_terms) >= 2
                else quoted_terms
            )
            if fts_q == prev_fts_q:
                continue
            prev_fts_q = fts_q
            rows = fts_cache.get(fts_q)
            if rows is None:
                collected: list[tuple[str, str, str, str]] = []
                seen_refs: set[str] = set()
                try:
                    for sql_q in fts_queries:
                        for row_hit in conn.execute(sql_q, (fts_q,)).fetchall():
                            if row_hit[0] not in seen_refs:
                                seen_refs.add(row_hit[0])
                                collected.append(row_hit)
                    fts_cache[fts_q] = collected
                    rows = collected
                except sqlite3.Error as e:
                    # Malformed FTS5 MATCH expression or transient error: treat as "no hits" without poisoning cache.
                    log.debug("FTS query failed (%s) for %r", e, fts_q)
                    rows = []

            if not rows:
                continue

            best_hit = None
            best_key = (0.0, -99)
            best_primary_ov = 0.0
            for r_sref, r_he_ref, r_cat, r_he in rows:
                if not r_he or len(r_he) > 20000:
                    continue
                if r_cat == "shem_mishmuel" or str(r_sref).startswith("Shem MiShmuel"):
                    continue
                if hrr.is_non_classical_ref(r_sref):
                    continue
                meta_key = (r_sref, r_cat)
                meta_hit = ref_meta_cache.get(meta_key)
                if meta_hit is None:
                    c_cat = hrr.citation_category_for_ref(r_sref, r_cat)
                    c_tier, c_era = chron.classify_witness_chronology(r_sref, r_cat or c_cat)
                    meta_hit = (c_cat, c_tier, c_era)
                    ref_meta_cache[meta_key] = meta_hit
                canon_cat, tier, era_year = meta_hit
                if era_year is not None and era_year > 1926:
                    continue
                eff_sref, eff_he_ref, eff_he = r_sref, r_he_ref, r_he
                raw_ov = asymmetric_word_overlap(phrase_raw, eff_he)
                # Fast-reject low-overlap hits BEFORE expensive inner-loop SQL ancestor/coarse-Tanach queries
                if raw_ov < 0.60 and not (canon_cat == "tanach" and cm.is_coarse_tanach_ref(eff_sref)):
                    continue
                # Inverse quotation genealogy: if hit is Tier >= 4, check if a Tier 1-3 primary source owns the phrase.
                # Skip only when a zone-compatible Tier <= 4 primary witness in this same batch already matched >= 0.85!
                if tier >= chron.TIER_EARLY_ACHARONIM:
                    if best_primary_ov >= 0.85:
                        continue
                    anc_key = (exp_cons, r_sref)
                    if anc_key not in ancestor_cache:
                        ancestor_cache[anc_key] = trace_primary_ancestor_from_late_hits(
                            conn,
                            phrase_raw,
                            str(r_he),
                            phase2_cache=ancestor_phase2_cache,
                            phase2_fts_cache=ancestor_p2_fts_cache,
                        )
                    anc_hit = ancestor_cache[anc_key]
                    if anc_hit is not None:
                        eff_sref, eff_he_ref, canon_cat, eff_he, _anc_ov = anc_hit
                        tier, _ = chron.classify_witness_chronology(eff_sref, canon_cat)
                if z["cue_kind"] in ("opening", "discourse") and (
                    canon_cat == "acharonim_chassidus" or tier >= chron.TIER_LATE_ACHARONIM
                ):
                    continue
                if not zone_reg.is_compatible(z, eff_sref, overlap=0.90 if canon_cat == "tanach" else 0.0):
                    continue
                if canon_cat == "tanach" and cm.is_coarse_tanach_ref(eff_sref):
                    ct_key = (exp_cons, eff_sref)
                    if ct_key not in coarse_tanach_cache:
                        coarse_tanach_cache[ct_key] = resolve_coarse_tanach_ref(conn, eff_sref, phrase_raw)
                    resolved = coarse_tanach_cache[ct_key]
                    if resolved is not None:
                        eff_sref, eff_he_ref, eff_he, _ov_r = resolved
                    elif len(eff_he.split()) > 120:
                        continue
                ov = raw_ov if eff_he is r_he else asymmetric_word_overlap(phrase_raw, eff_he)
                if not zone_reg.is_compatible(z, eff_sref, overlap=ov):
                    continue
                # Strict threshold: >= 0.72 for Tanach/Bavli/Rashi/Midrash, or >= 0.80 in discourse zone
                min_thr = 0.72 if z["cue_kind"] not in ("opening", "discourse") else 0.78
                if ov < min_thr:
                    continue
                if tier < chron.TIER_EARLY_ACHARONIM and ov > best_primary_ov:
                    best_primary_ov = ov
                norm_cat = _REG.normalize_citation_category(canon_cat)
                cocite_boost = (
                    0.06
                    if (coord_partners and eff_sref in coord_partners)
                    else (0.03 if (cocite_partners and eff_sref in cocite_partners) else 0.0)
                )
                skey = (ov + cocite_boost, -CLASSICAL_CAT_PRIORITY.get(norm_cat, 50))
                if skey > best_key:
                    best_key = skey
                    best_hit = (eff_sref, eff_he_ref, canon_cat, eff_he, ov)

            if best_hit:
                eff_sref, eff_he_ref, canon_cat, eff_he, ov = best_hit
                if eff_sref not in matched_seg_refs:
                    matched_seg_refs.add(eff_sref)
                    cocite_partners = cocite_store.get_cocitation_partners(matched_seg_refs)
                    coord_partners = cocite_store.get_coordinated_pair_partners(matched_seg_refs)
                k = (z["z_idx"], eff_sref)
                if k not in candidates_by_zone_ref:
                    candidates_by_zone_ref[k] = {
                        "z_idx": z["z_idx"],
                        "z_sw": z_sw,
                        "z_ew": z_ew,
                        "w_start": i,
                        "w_end": win_end,
                        "sefaria_ref": eff_sref,
                        "category": canon_cat,
                        "overlap": ov,
                        "full_he_text": eff_he,
                        "he_text": ht.trim_word_boundary(eff_he, 320),
                    }
                else:
                    cur = candidates_by_zone_ref[k]
                    if i <= cur["w_end"] + 4:
                        cur["w_end"] = max(cur["w_end"], win_end)
                        cur["overlap"] = max(cur["overlap"], ov)

    out: list[dict[str, Any]] = []
    for item in candidates_by_zone_ref.values():
        w0, w1 = extend_candidate_span_bidirectional(
            source_raw,
            tokens,
            item["w_start"],
            item["w_end"],
            str(item.get("full_he_text") or item.get("he_text") or ""),
            z_sw=int(item.get("z_sw", 0)),
            z_ew=int(item.get("z_ew", max(0, len(tokens) - 1))),
        )
        if w1 < len(tokens) - 1:
            nxt = tokens[w1 + 1]["raw"].strip(",.;:")
            if nxt in ("וכו'", "וכו׳", "וגו'", "וגו׳"):
                w1 += 1
        cs, ce, ex = trim_char_span(source_raw, tokens[w0]["cs"], tokens[w1]["ce"])
        full_wit = str(item.get("full_he_text") or item.get("he_text") or "")
        z_min_cs = int(tokens[max(0, min(len(tokens) - 1, int(item.get("z_sw", 0))))]["cs"]) if tokens else 0
        z_max_ce = (
            int(tokens[max(0, min(len(tokens) - 1, int(item.get("z_ew", len(tokens) - 1))))]["ce"])
            if tokens
            else len(source_raw)
        )
        if full_wit:
            ref_cs, ref_ce = cm.refine_matched_span_edges(
                source_raw,
                cs,
                ce,
                full_wit,
                min_cs=z_min_cs,
                limit_ce=z_max_ce,
                learning_path=learning_path,
            )
            if (ref_cs, ref_ce) != (cs, ce):
                cs, ce, ex = trim_char_span(source_raw, ref_cs, ref_ce)
        if len(cm.extract_content_words(ex)) < 3:
            continue
        out.append(
            {
                "w": [w0, w1],
                "cs": cs,
                "ce": ce,
                "exact_text": ex,
                "sefaria_ref": item["sefaria_ref"],
                "category": item["category"],
                "overlap": round(item["overlap"], 3),
                "he_excerpt": item["he_text"],
            }
        )
    out.sort(key=lambda x: (x["w"][0], x["w"][1], x["sefaria_ref"]))
    return out


_ANAPHORA_SHAM_WORK_MAP: tuple[tuple[tuple[str, ...], str], ...] = (
    (('מ"ר', 'מד"ר', "מדרש", "במדרש", 'המ"ר'), "midrash_aggadah"),
    (('זוה"ק', "זוהר", "בזוהר"), "zohar_kabbalah"),
    (('רש"י', 'פירש"י', 'ברש"י'), "rishonim"),
    (("גמ'", "גמרא", 'ש"ס'), "bavli"),
)
_CONFUSABLE_PAIRS: dict[str, tuple[str, ...]] = {
    "ב": ("כ",),
    "כ": ("ב",),
    "ד": ("ר",),
    "ר": ("ד",),
    "ו": ("י",),
    "י": ("ו", "א"),
    "א": ("י",),
    "ח": ("ת", "ה"),
    "ת": ("ח",),
    "ה": ("ח",),
    "ע": ("צ",),
    "צ": ("ע",),
}


def resolve_intra_maamar_anaphora(
    seg_index: int,
    cue_text: str,
    prior_citations: Sequence[Mapping[str, Any]],
) -> str | None:
    """Resolve anaphoric cues (`במ"ר שם`, `המ"ר`, `בזוה"ק שם`, `ברש"י שם`) to the most recent matching work prefix."""
    c_nq = hn.norm_quotes(cue_text or "").strip()
    if not c_nq:
        return None
    is_anaphoric = ("שם" in c_nq) or ('הנ"ל' in c_nq) or ('המ"ר' in c_nq)
    if not is_anaphoric:
        return None
    target_cat = ""
    for triggers, cat_name in _ANAPHORA_SHAM_WORK_MAP:
        if any(tr in c_nq for tr in triggers):
            target_cat = cat_name
            break
    if not target_cat:
        return None

    ordered = sorted(
        (c for c in prior_citations if int(c.get("seg_index") or 0) <= seg_index),
        key=lambda c: (-int(c.get("seg_index") or 0), -int((c.get("source_anchor") or {}).get("char_start") or 0)),
    )
    for cit in ordered:
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not sref or sref.startswith("External:"):
            continue
        if str(cit.get("category") or "") == target_cat:
            if "," in sref:
                return sref.split(",", 1)[0].strip()
            m = re.match(r"^([A-Za-z\s']+?)(?:\s+\d|$)", sref)
            return m.group(1).strip() if m else sref
    return None


def expand_anchor_rt_shadow(text: str) -> str:
    """Expand common Rabbinic acronyms (`פא"פ`, `ב"נ`, `או"א`, etc.) as a read-only retrieval shadow query."""
    raw = text or ""
    if not raw or ('"' not in raw and "״" not in raw and "'" not in raw and "׳" not in raw):
        return raw
    try:
        spans = rtr.extract_rashei_tevos(raw, contextual_overrides={})
    except (ValueError, KeyError):
        return raw
    if not spans:
        return raw
    out_parts: list[str] = []
    cursor = 0
    for sp in sorted(spans, key=lambda s: int(s.get("char_start") or 0)):
        cs = int(sp.get("char_start") or 0)
        ce = int(sp.get("char_end") or 0)
        exp = str(sp.get("expanded_he") or "").strip()
        if cs < cursor or ce <= cs or not exp:
            continue
        out_parts.append(raw[cursor:cs])
        out_parts.append(exp)
        cursor = ce
    out_parts.append(raw[cursor:])
    return "".join(out_parts)


def generate_cue_typo_shadows(token: str) -> list[str]:
    """Generate non-mutating single-character Rabbinic OCR/print confusable shadows (`רשב"א`↔`רשב"י`, `עירוכין`↔`עירובין`)."""
    clean = hn.norm_quotes(ht.strip_diacritics(token or "")).strip(".,;:?!()[]–—- ")
    if len(clean) < 3 or len(clean) > 14:
        return []
    shadows: list[str] = []
    seen: set[str] = {clean}
    for idx, ch in enumerate(clean):
        repls = _CONFUSABLE_PAIRS.get(ch)
        if not repls:
            continue
        for rc in repls:
            cand = clean[:idx] + rc + clean[idx + 1 :]
            if cand not in seen:
                seen.add(cand)
                shadows.append(cand)
    return shadows
