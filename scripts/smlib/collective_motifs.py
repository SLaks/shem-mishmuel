"""Shared Collective Motif Clustering, Adaptive Cue Compilation & Option C Dual-Layer Builders.

Pure Python stdlib (beyond sibling `scripts/` reference modules). Consolidates:
  1. Prefix-free adaptive vague-attribution cue compilation (`compile_vague_cue_pattern`)
     backed by `AdaptiveLearningStore` (`vague.learned_collective_cues` / `suppressed_collective_cues`),
     plus organic cue discovery (`discover_candidate_collective_cues`).
  2. Grammar-driven cue multiplicity (`singular` vs. `collective_plural`).
  3. Base-locus extraction + proclitic-stripped content-stem motif signatures & cross-year
     clustering (`compute_motif_signature`, `cluster_vague_items_into_motifs`).
  4. Cross-provider passage deduplication (`sefaria > jewishbooks > otzaria > wikisource_he > dicta_library`),
     intra-work multi-locus folding (`also_in_refs[]`), post-1926 exclusion, and deterministic
     inter-witness lineage hinting (`deduplicate_and_fold_candidates`, `detect_lineage_hints`).
  5. Option C dual-layer index & persistent registry builders:
     - `data/indexes/collective_motifs.json` (`build_collective_motifs_index`)
     - `local_db/collective_motif_registry.json` (`build_collective_motif_registry`)
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

from .adaptive_learning import AdaptiveLearningStore
from .adaptive_patterns import compile_adaptive_regex, load_compiled_adaptive_regex_from_disk
from .catalog import SECTION_META_BY_ID
from .chronology import classify_witness_chronology
from .hebrew_norm import (
    STOPWORDS_HE,
    expand_search_abbreviations,
    norm_quotes,
    norm_search_text,
    skeleton_word_clean,
    strip_proclitics,
)
from .hebrew_text import strip_diacritics, trim_word_boundary
from .io import atomic_write_json, open_sqlite
from .logging_utils import get_logger
from .work_matcher import canonical_work_key
from .works_registry import get_works_registry

__all__ = [
    "DEFAULT_REGISTRY_PATH",
    "DEFAULT_MOTIFS_INDEX_PATH",
    "PROVIDER_PRECEDENCE",
    "VALID_RELATIONS",
    "EXTERNAL_BMAK_RE",
    "get_external_bmak_regex",
    "compile_vague_cue_pattern",
    "discover_candidate_collective_cues",
    "classify_cue_family",
    "classify_cue_multiplicity",
    "target_candidate_count",
    "normalize_base_locus",
    "extract_base_locus_ref",
    "motif_content_stems",
    "compute_motif_signature",
    "load_motif_registry",
    "match_item_to_registry",
    "cluster_vague_items_into_motifs",
    "extract_provider_from_ref",
    "canonicalize_source_url",
    "is_eligible_classical_witness",
    "deduplicate_and_fold_candidates",
    "detect_lineage_hints",
    "is_interrogative_cue",
    "question_window_boost",
    "build_collective_motif_registry",
    "build_collective_motifs_index",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "collective_motif_registry.json"
DEFAULT_MOTIFS_INDEX_PATH = ROOT / "data" / "indexes" / "collective_motifs.json"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

LOG = get_logger("smlib.collective_motifs")

PROVIDER_PRECEDENCE: dict[str, int] = get_works_registry().get_provider_precedence()

VALID_RELATIONS: frozenset[str] = frozenset({"originator", "independent", "echoes_earlier", "same_lineage"})

EXTERNAL_BMAK_RE = re.compile(
    r"(?:במק[\"״׳']א|במ[\"״׳']א|במקו[\"״׳']א|במקומו|במקום\s+אחר|במקומות\s+אחרים|בכמה\s+מקומות|בדוכתא\s+אחריתא|בדוכתי\s+אחריני)"
)


def get_external_bmak_regex(*, learning_path: Path | None = None) -> re.Pattern[str]:
    """Compile adaptive `bmak_locus_cues_he` regex dynamically from seed + `AdaptiveLearningStore`."""
    return load_compiled_adaptive_regex_from_disk("bmak_locus_cues_he", learning_path=learning_path)


# Prefix-free cue building blocks (proclitics added automatically at compile time).
_PROCLITIC_PREFIX_RX = r"(?:[ושדכבלמה]{1,2})?"

_ATTRIBUTION_VERBS_PREFIX_FREE: tuple[str, ...] = (
    r"הקש[וה]",
    r"מקש[יהו]ם?",
    r"יש\s+מקשים",
    r"יש\s+להקשות",
    r"תמה[וה]",
    r"דחק[וה]",
    r"נתקש[וה]",
    r"עמד[וה]",
    r"קושי[י]?ת",
    r"מבואר",
    r"איתא",
    r"ידוע",
    r"כתוב",
    r"הובא",
    r"נמצא",
    r"כתב[וה]",
    r"פירש[וה]",
    r"פי[\"״׳']?",
    r"אמר[וה]",
    r"הביא[וה]",
    r"הסכימ[וה]",
    r"חקר[וה]",
)

_COLLECTIVE_NOUNS_PREFIX_FREE: tuple[str, ...] = (
    r"ספרים(?:\s+הקדושים)?",
    r"ספה[\"״]ק",
    r"מדרש\s+ובזוה[\"״]ק",
    r"זוה[\"״]ק\s+וב?מדרש",
    r"מפ[ו]?רשים(?:\s+זצללה[\"״]ה|\s+ז[\"״]ל)?",
    r"ראשונים(?:\s+ז[\"״]ל)?",
    r"אחרונים(?:\s+ז[\"״]ל)?",
    r"פוסקים(?:\s+ז[\"״]ל)?",
    r"קדמונים(?:\s+ז[\"״]ל)?",
    r"חכמי\s+האמת",
    r"בעלי\s+האמת",
    r"חכמי\s+הקבלה",
    r"מקובלים",
)

# Standalone collective / Lurianic nouns that may appear without a leading verb.
_STANDALONE_COLLECTIVE_PREFIX_FREE: tuple[str, ...] = (
    r"חכמי\s+האמת",
    r"בעלי\s+האמת",
    r"חכמי\s+הקבלה",
    r"ספרי\s+המקובלים",
    r"מקובלים",
    r"לקוטי\s+התורה\s+מהאריז[\"״]ל",
    r"ליקוטי\s+תורה\s+מהאריז[\"״]ל",
    r"לקוטי\s+תורה\s+מהאריז[\"״]ל",
    r"כתבי\s+האר[\"״]י(?:\s+ז[\"״]ל)?",
    r"כתבי\s+האריז[\"״]ל",
    r"דברי\s+האריז[\"״]ל",
    r"סידור\s+האריז[\"״]ל",
    r"סדור\s+האריז[\"״]ל",
    r"אריז[\"״]ל",
    r"אר[\"״]י(?:\s+ז[\"״]ל)?",
    r"ספרים(?:\s+הקדושים)?",
    r"ספה[\"״]ק",
    r"מפ[ו]?רשים",
    r"קושית\s+הראשונים",
    r"קושית\s+האחרונים",
    r"הסכימו\s+הראשונים",
)

_EXTERNAL_BMAK_WORKS_PREFIX_FREE: tuple[str, ...] = (
    r"זוה[\"״]ק",
    r"זוהר(?:\s+הקדוש)?",
    r"מדרש(?:\s+רבה)?",
    r"מדרש\s+תנחומא",
    r"מד[\"״]ר",
    r"רש[\"״]י",
    r"רמב[\"״]ן",
    r"רמב[\"״]ם",
    r"גמרא",
    r"ש[\"״]ס",
    r"ירושלמי",
    r"מהר[\"״]ל",
    r"אריז[\"״]ל",
    r"אר[\"״]י(?:\s+ז[\"״]ל)?",
    r"תוס['׳]",
    r"ספורנו",
    r"אור\s+החיים",
    r"אלשיך",
    r"של[\"״]ה",
)

# Tokens ignored when computing semantic motif stems (generic attribution/interrogative scaffolding)
_MOTIF_GENERIC_STEMS: frozenset[str] = frozenset(
    {
        "ספר",
        "ספרם",
        "ספהק",
        "מפרש",
        "מפרשם",
        "מפרשמ",
        "ראשונ",
        "ראשנ",
        "אחרונ",
        "אחרנ",
        "פוסק",
        "פסק",
        "מקובל",
        "מקבל",
        "חכמ",
        "אמת",
        "קבל",
        "איתא",
        "דאיתא",
        "כדאיתא",
        "אית",
        "מבאר",
        "מבואר",
        "כידוע",
        "ידוע",
        "יד",
        "כתב",
        "כתבו",
        "שכתב",
        "הקש",
        "הקשו",
        "מקש",
        "מקשמ",
        "קש",
        "תמה",
        "תמהו",
        "דחק",
        "דחקו",
        "נתקש",
        "פרש",
        "פירש",
        "הסכימ",
        "אמר",
        "באר",
        "ביאר",
        "זל",
        "זצללהה",
        "זצלה",
        "הארי",
        "ארי",
        "אריזל",
        "דבר",
        "למה",
        "מדוע",
        "אמאי",
        "היאך",
        "איך",
        "הלא",
        "הלוא",
        "כבר",
        "הנה",
        "אכן",
        "ודאי",
        "ענין",
        "טעם",
        "במקא",
        "במקום",
        "אחר",
    }
)

_DISCOVERY_RX = re.compile(
    rf"(?<!\w)(?:{_PROCLITIC_PREFIX_RX}(?:הקש[וה]|מקש[יהו]ם?|תמה[וה]|דחק[וה]|נתקש[וה]|איתא|מבואר|כתבו|פירשו|הסכימו)\s+"
    r"(?:כל\s+)?(?:ה?[א-ת]{3,14}(?:\s+ז[\"״]ל|\s+זצללה[\"״]ה)?))"
)

_INTERROGATIVE_CUE_STEMS: frozenset[str] = frozenset(
    {"הקש", "מקש", "תמה", "דחק", "נתקש", "קוש", "קשי", "מדוע", "למה", "אמאי"}
)

_TRANSLIT_TABLE: dict[str, str] = {
    "א": "a",
    "ב": "b",
    "ג": "g",
    "ד": "d",
    "ה": "h",
    "ו": "v",
    "ז": "z",
    "ח": "ch",
    "ט": "t",
    "י": "y",
    "כ": "k",
    "ך": "k",
    "ל": "l",
    "מ": "m",
    "ם": "m",
    "נ": "n",
    "ן": "n",
    "ס": "s",
    "ע": "a",
    "פ": "p",
    "ף": "p",
    "צ": "tz",
    "ץ": "tz",
    "ק": "k",
    "ר": "r",
    "ש": "sh",
    "ת": "t",
}


def _to_ascii_slug(text: str, max_len: int = 34) -> str:
    raw = strip_diacritics(text or "").strip().lower()
    out: list[str] = []
    for ch in raw:
        if "a" <= ch <= "z" or "0" <= ch <= "9":
            out.append(ch)
        elif ch in _TRANSLIT_TABLE:
            out.append(_TRANSLIT_TABLE[ch])
        else:
            out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-")
    return slug[:max_len].strip("-") or "motif"


def _quote_tolerant_phrase_regex(phrase: str) -> str:
    """Convert a Hebrew phrase into a proclitic-tolerant, quote-tolerant regex fragment."""
    clean = strip_diacritics(norm_quotes(phrase or "")).strip()
    if not clean:
        return ""
    tokens = clean.split()
    parts: list[str] = []
    for idx, tok in enumerate(tokens):
        esc = re.escape(tok).replace('"', r'["״]').replace("'", r"['׳]")
        if idx == 0:
            parts.append(rf"{_PROCLITIC_PREFIX_RX}{esc}")
        else:
            parts.append(esc)
    return r"\s+".join(parts)


def compile_vague_cue_pattern(store: AdaptiveLearningStore) -> re.Pattern[str]:
    """Compile the collective/vague attribution regex dynamically with adaptive learning hooks."""
    suppressed = {
        strip_diacritics(norm_quotes(x)).strip() for x in store.get_active_set("vague", "suppressed_collective_cues")
    }
    learned = {
        strip_diacritics(norm_quotes(x)).strip() for x in store.get_active_set("vague", "learned_collective_cues")
    }

    def _keep_unsuppressed(items: Sequence[str]) -> list[str]:
        return [it for it in items if strip_diacritics(norm_quotes(it)).strip() not in suppressed]

    verbs_list = _keep_unsuppressed(_ATTRIBUTION_VERBS_PREFIX_FREE)
    nouns_list = _keep_unsuppressed(_COLLECTIVE_NOUNS_PREFIX_FREE)
    standalone_list = _keep_unsuppressed(_STANDALONE_COLLECTIVE_PREFIX_FREE)
    bmak_list = _keep_unsuppressed(_EXTERNAL_BMAK_WORKS_PREFIX_FREE)

    # Order longest patterns first so regex alternation captures full verb+noun phrases.
    branches: list[str] = []
    if bmak_list:
        bmak_works_alt = "|".join(bmak_list)
        branches.append(
            rf"(?:{_PROCLITIC_PREFIX_RX}(?:כמשל|בדברי|דברי|כמ[\"״]ש|כתבו?|שכתבו?|איתא|דאיתא|כדאיתא)\s+)?{_PROCLITIC_PREFIX_RX}(?:{bmak_works_alt})\s+(?:{compile_adaptive_regex('bmak_locus_cues_he', store).pattern})"
        )
    if verbs_list and nouns_list:
        verbs_alt = "|".join(verbs_list)
        nouns_alt = "|".join(nouns_list)
        branches.append(
            rf"{_PROCLITIC_PREFIX_RX}(?:{verbs_alt})\s+(?:{_PROCLITIC_PREFIX_RX}כל\s+)?{_PROCLITIC_PREFIX_RX}(?:{nouns_alt})"
        )
        branches.append(
            rf"{_PROCLITIC_PREFIX_RX}(?:כל\s+)?{_PROCLITIC_PREFIX_RX}(?:{nouns_alt})\s+{_PROCLITIC_PREFIX_RX}(?:{verbs_alt})"
        )
    if standalone_list:
        standalone_alt = "|".join(standalone_list)
        branches.append(rf"{_PROCLITIC_PREFIX_RX}(?:{standalone_alt})")

    for extra_phrase in sorted(learned, key=len, reverse=True):
        if extra_phrase and extra_phrase not in suppressed:
            frag = _quote_tolerant_phrase_regex(extra_phrase)
            if frag:
                branches.insert(0, frag)

    if not branches:
        return re.compile(r"(?!x)x")
    full_pat = r"(?<![\u05D0-\u05EA])(?:" + "|".join(branches) + r")(?![\u05D0-\u05EA])"
    return re.compile(full_pat)


def discover_candidate_collective_cues(
    shard_docs: Iterable[Mapping[str, Any]],
    *,
    store: AdaptiveLearningStore,
    min_count: int = 2,
) -> list[dict[str, Any]]:
    """Scan segments organically for recurring attribution-verb + collective/honorific phrases."""
    counts: Counter[str] = Counter()
    distinct_shards: dict[str, set[str]] = defaultdict(set)
    base_rx = compile_vague_cue_pattern(store)

    for doc in shard_docs:
        mid = str(doc.get("maamar_id") or "")
        for seg in doc.get("segments") or []:
            raw = str(seg.get("source_raw") or "")
            for m in _DISCOVERY_RX.finditer(raw):
                cand = strip_diacritics(norm_quotes(m.group(0))).strip()
                if not cand or base_rx.fullmatch(cand):
                    continue
                counts[cand] += 1
                if mid:
                    distinct_shards[cand].add(mid)

    out: list[dict[str, Any]] = []
    for phrase, cnt in counts.most_common():
        if cnt >= min_count:
            out.append(
                {
                    "phrase": phrase,
                    "count": cnt,
                    "distinct_shards": sorted(distinct_shards[phrase]),
                }
            )
    return out


def classify_cue_family(cue: str) -> str:
    """Classify a vague/collective attribution cue into its canonical family."""
    c_norm = strip_diacritics(norm_quotes(cue or ""))
    if get_external_bmak_regex().search(c_norm):
        return "external_work_bmak"
    if any(x in c_norm for x in ('אר"י', "אריז")):
        return "arizal_lurianic"
    if any(x in c_norm for x in ("חכמי האמת", "בעלי האמת", "חכמי הקבלה", "מקובלים")):
        return "kabbalah_chachmei_haemet"
    if "ספרים" in c_norm or 'ספה"ק' in c_norm:
        return "seforim_general"
    if any(x in c_norm for x in ("ראשונים", "אחרונים")):
        return "rishonim_acharonim"
    return "mefarshim"


def classify_cue_multiplicity(cue: str, cue_family: str | None = None) -> str:
    """Return 'collective_plural' for multi-source cues vs 'singular' for targeted cues."""
    fam = cue_family or classify_cue_family(cue)
    if fam in ("arizal_lurianic", "external_work_bmak"):
        return "singular"
    c_norm = strip_diacritics(norm_quotes(cue or ""))
    plural_markers = (
        "ספרים",
        'ספה"ק',
        "מפרשים",
        "מפורשים",
        "ראשונים",
        "אחרונים",
        "פוסקים",
        "קדמונים",
        "מקובלים",
        "חכמי האמת",
        "בעלי האמת",
        "חכמי הקבלה",
        "הקשו",
        "מקשו",
        "מקשים",
        "תמהו",
        "דחקו",
        "נתקשו",
        "הסכימו",
        "כתבו",
        "פירשו",
    )
    if any(m in c_norm for m in plural_markers):
        return "collective_plural"
    return "singular"


def target_candidate_count(multiplicity: str) -> int:
    """Return shortlist diversity size (`10` for collective_plural, `5` for singular)."""
    return 10 if multiplicity == "collective_plural" else 5


def normalize_base_locus(sefaria_ref: str) -> str:
    """Normalize a specific locus ref into a shareable base locus key (e.g. 'Shabbat 21b:10' -> 'Shabbat 21b')."""
    sref = (sefaria_ref or "").strip()
    if not sref:
        return ""
    if get_works_registry().is_external_ref(sref):
        return ""
    # Talmud daf: "Shabbat 21b:10" -> "Shabbat 21b"
    m_daf = re.match(r"^([A-Za-z'\s]+?\s+\d+[ab])(?::\d+(?:-\d+)?)?$", sref)
    if m_daf:
        return m_daf.group(1).strip()
    # Tanakh / Midrash verse or section: keep book + chapter:verse or book + chapter
    m_sec = re.match(r"^(.+?\s+\d+:\d+)(?::\d+.*)?$", sref)
    if m_sec:
        return m_sec.group(1).strip()
    return sref


def extract_base_locus_ref(
    doc: Mapping[str, Any],
    seg_index: int,
    cue_start: int,
    cue_end: int,
) -> tuple[str, str]:
    """Find the nearest explicit non-vague citation in `seg_index` within +-260 chars."""
    best_dist = 10_000
    best_ref = ""
    best_he = ""
    for cit in doc.get("citations") or []:
        if int(cit.get("seg_index") or 0) != seg_index:
            continue
        cid = str(cit.get("citation_id") or "")
        if cid.startswith("cit-vag-") or cit.get("attribution_note_he"):
            continue
        sref = str(cit.get("sefaria_ref") or "").strip()
        if not sref or get_works_registry().is_external_ref(sref):
            continue
        anc = cit.get("source_anchor") or {}
        cs = int(anc.get("char_start") or 0)
        ce = int(anc.get("char_end") or 0)
        if ce <= cue_start:
            dist = cue_start - ce
        elif cs >= cue_end:
            dist = cs - cue_end + 40  # slight preference for immediately preceding locus
        else:
            dist = 0
        if dist <= 260 and dist < best_dist:
            base = normalize_base_locus(sref)
            if base:
                best_dist = dist
                best_ref = base
                best_he = str(cit.get("display_ref_he") or "").strip()
    return best_ref, best_he


def motif_content_stems(text: str, cue: str = "") -> list[str]:
    """Extract proclitic-stripped, vav/yod-skeletonized content stems for a motif anchor."""
    raw = strip_diacritics(norm_quotes(text or ""))
    cue_clean = strip_diacritics(norm_quotes(cue or ""))
    if cue_clean and cue_clean in raw:
        raw = raw.replace(cue_clean, " ")
    norm = norm_search_text(expand_search_abbreviations(raw))
    stems: list[str] = []
    seen: set[str] = set()
    for tok in norm.split():
        if len(tok) < 2 or tok in STOPWORDS_HE:
            continue
        st = strip_proclitics(tok, max_strip=2, min_stem_len=3)
        sk = skeleton_word_clean(st) or st
        if len(sk) < 2 or sk in _MOTIF_GENERIC_STEMS:
            continue
        if sk not in seen:
            seen.add(sk)
            stems.append(sk)
    return stems


def compute_motif_signature(
    exact_text: str,
    cue: str,
    *,
    base_locus_ref: str = "",
) -> tuple[str, str, list[str]]:
    """Return `(motif_id, motif_signature, ordered_stems)` for an anchor + cue + optional base locus."""
    stems = motif_content_stems(exact_text, cue)
    top_stems = sorted(stems)[:6]
    base = normalize_base_locus(base_locus_ref)
    sig_seed = f"{base.lower()}|{'_'.join(top_stems)}" if base else "|".join(top_stems)
    if not sig_seed.strip("|"):
        sig_seed = trim_word_boundary(strip_diacritics(norm_quotes(exact_text or cue)).strip(), 80)
    digest = hashlib.sha1(sig_seed.encode("utf-8")).hexdigest()[:6]
    base_slug = _to_ascii_slug(base, 18) if base else _to_ascii_slug(" ".join(stems[:2]), 18)
    stem_slug = _to_ascii_slug(" ".join(stems[:2]), 16) if base else _to_ascii_slug(" ".join(stems[2:4]), 14)
    parts = ["motif", base_slug]
    if stem_slug and stem_slug != base_slug:
        parts.append(stem_slug)
    parts.append(digest)
    motif_id = re.sub(r"-+", "-", "-".join(p for p in parts if p)).strip("-")
    if not motif_id.startswith("motif-"):
        motif_id = f"motif-{motif_id}"
    return motif_id, sig_seed, stems


def load_motif_registry(path: Path | None = None) -> dict[str, Any]:
    """Load `local_db/collective_motif_registry.json` safely, flagging `_degraded=True` on parse/read failure."""
    target = path or DEFAULT_REGISTRY_PATH
    if not target.exists():
        return {"schema_version": "1.0.0", "motifs": {}}
    try:
        from .io import fast_loads

        doc = fast_loads(target.read_bytes())
        if isinstance(doc, dict) and isinstance(doc.get("motifs"), dict):
            return doc
        LOG.warning("Invalid motif registry shape at %s; marking degraded.", target)
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        LOG.warning("Failed to parse %s (%s); marking motif registry degraded.", target, exc)
    return {"schema_version": "1.0.0", "motifs": {}, "_degraded": True}


def _stems_match(stems_a: set[str], stems_b: set[str], same_locus: bool) -> bool:
    if not stems_a or not stems_b:
        return False
    shared = stems_a & stems_b
    union = stems_a | stems_b
    jacc = len(shared) / max(1, len(union))
    if same_locus:
        return len(shared) >= 2 and (jacc >= 0.30 or len(shared) >= 3)
    containment = len(shared) / max(1, min(len(stems_a), len(stems_b)))
    return (len(shared) >= 4 and containment >= 0.50) or (len(shared) >= 3 and (jacc >= 0.38 or containment >= 0.60))


def match_item_to_registry(
    item: Mapping[str, Any],
    registry_doc: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Return matching verified registry entry if `item` belongs to an existing canonical motif."""
    motifs = (registry_doc or {}).get("motifs") or {}
    if not isinstance(motifs, dict) or not motifs:
        return None
    base = normalize_base_locus(str(item.get("base_locus_ref") or ""))
    stems = set(
        item.get("motif_stems")
        or motif_content_stems(
            str((item.get("source_anchor") or {}).get("exact_text") or ""), str(item.get("cue") or "")
        )
    )
    sig = str(item.get("motif_signature") or "")
    for mid, ent in motifs.items():
        if not isinstance(ent, dict):
            continue
        if sig and ent.get("motif_signature") == sig:
            return {"motif_id": mid, **ent}
    best: dict[str, Any] | None = None
    best_score = 0.0
    for mid, ent in motifs.items():
        if not isinstance(ent, dict):
            continue
        ent_base = normalize_base_locus(str(ent.get("base_locus_ref") or ""))
        same_locus = bool(base and ent_base and base == ent_base)
        ent_stems = set(ent.get("motif_stems") or [])
        if not _stems_match(stems, ent_stems, same_locus):
            continue
        jacc = len(stems & ent_stems) / max(1, len(stems | ent_stems))
        if jacc > best_score:
            best_score = jacc
            best = {"motif_id": mid, **ent}
    return best


def cluster_vague_items_into_motifs(
    items: list[dict[str, Any]],
    *,
    registry_doc: Mapping[str, Any],
) -> dict[str, list[str]]:
    """Assign `cue_multiplicity`, `motif_signature`, `motif_id`, and `registry_hit` in-place.

    Returns `{motif_id: [vague_id, ...]}` grouping items that share a canonical motif.
    """
    groups: dict[str, list[str]] = defaultdict(list)
    cluster_meta: list[tuple[str, str, set[str]]] = []  # (motif_id, base_locus, stems)

    for it in items:
        cue = str(it.get("cue") or "")
        fam = str(it.get("cue_family") or classify_cue_family(cue))
        mult = str(it.get("cue_multiplicity") or classify_cue_multiplicity(cue, fam))
        it["cue_family"] = fam
        it["cue_multiplicity"] = mult

        anc = str((it.get("source_anchor") or {}).get("exact_text") or "")
        base = normalize_base_locus(str(it.get("base_locus_ref") or ""))
        it["base_locus_ref"] = base
        mid_default, sig, stems = compute_motif_signature(anc, cue, base_locus_ref=base)
        stems_set = set(stems)
        it["motif_stems"] = stems

        reg_hit = match_item_to_registry(it, registry_doc)
        if reg_hit:
            chosen_mid = str(reg_hit["motif_id"])
            it["motif_id"] = chosen_mid
            it["motif_signature"] = str(reg_hit.get("motif_signature") or sig)
            it["registry_hit"] = True
            it["registry_witnesses"] = reg_hit.get("witnesses") or []
            groups[chosen_mid].append(str(it["vague_id"]))
            if not any(m == chosen_mid for m, _, _ in cluster_meta):
                cluster_meta.append(
                    (
                        chosen_mid,
                        base or str(reg_hit.get("base_locus_ref") or ""),
                        stems_set | set(reg_hit.get("motif_stems") or []),
                    )
                )
            continue

        it["registry_hit"] = False
        matched_mid = ""
        for cmid, cbase, cstems in cluster_meta:
            same_locus = bool(base and cbase and base == cbase)
            if _stems_match(stems_set, cstems, same_locus):
                matched_mid = cmid
                break

        if not matched_mid:
            matched_mid = mid_default
            cluster_meta.append((matched_mid, base, stems_set))

        it["motif_id"] = matched_mid
        it["motif_signature"] = sig
        groups[matched_mid].append(str(it["vague_id"]))

    return dict(groups)


def extract_provider_from_ref(ref_str: str) -> str:
    """Determine canonical source_provider enum from a ref prefix (SSOT via `WorksRegistry`)."""
    s = (ref_str or "").strip()
    if s.lower().startswith("external:"):
        return "curated_print"
    return get_works_registry().extract_provider_from_ref(s) or "sefaria"


def canonicalize_source_url(ref_str: str, provider: str = "", existing_url: str = "") -> str:
    """Return a clean non-empty HTTP URL when known, or Sefaria URL for Sefaria refs."""
    if existing_url and existing_url.startswith(("http://", "https://")):
        return existing_url
    prov = provider or extract_provider_from_ref(ref_str)
    if prov == "sefaria" and ref_str and ":" not in ref_str.split(" ")[0]:
        return f"https://www.sefaria.org/{ref_str.strip().replace(' ', '_').replace(':', '.')}"
    return ""


def is_eligible_classical_witness(
    ref_str: str,
    *,
    work_he: str = "",
    category: str = "",
    cutoff_year: int = 1926,
) -> tuple[bool, int | None]:
    """Return `(eligible, era_year)` excluding Shem MiShmuel and post-1926/copyrighted works."""
    sref = (ref_str or "").strip()
    if not sref or sref.startswith("Shem MiShmuel") or "שם משמואל" in (work_he or ""):
        return False, 1926
    reg = get_works_registry()
    src_tbl = "external_segments" if reg.is_external_ref(sref) else "segments"
    if reg.is_post_1926_or_copyrighted(sref, work_he, source_table=src_tbl, cutoff_year=cutoff_year):
        return False, None
    tier, era_yr = classify_witness_chronology(sref, category)
    if era_yr is not None and era_yr > cutoff_year:
        return False, era_yr
    ent = reg.lookup_any(src_tbl, sref, work_he=work_he)
    if ent is not None and era_yr is None:
        era_yr = ent.author_death_year or ent.published_year
        if era_yr is not None and era_yr > cutoff_year:
            return False, era_yr
    _ = tier
    return True, era_yr


def _text_4grams(text: str) -> set[str]:
    clean = re.sub(r"[^\u05D0-\u05EA\s]", " ", strip_diacritics(norm_quotes(text or "")))
    toks = [t for t in clean.split() if len(t) >= 2]
    if len(toks) < 4:
        return set(toks)
    return {" ".join(toks[i : i + 4]) for i in range(len(toks) - 3)}


def _passage_similar(txt_a: str, txt_b: str, threshold: float = 0.65) -> bool:
    ga = _text_4grams(txt_a)
    gb = _text_4grams(txt_b)
    if not ga or not gb:
        return False
    inter = len(ga & gb)
    min_sz = min(len(ga), len(gb))
    return (inter / max(1, min_sz)) >= threshold


def deduplicate_and_fold_candidates(
    candidates: list[dict[str, Any]],
    *,
    max_candidates: int = 10,
) -> list[dict[str, Any]]:
    """Collapse cross-provider duplicate passages and fold same-work loci into `also_in_refs[]`."""
    # Sort by provider precedence first among nearly tied scores, otherwise preserve score descending
    ordered = sorted(
        candidates,
        key=lambda c: (
            -float(c.get("score") or 0.0),
            PROVIDER_PRECEDENCE.get(
                str(c.get("source_provider") or extract_provider_from_ref(str(c.get("sefaria_ref") or ""))), 50
            ),
            str(c.get("sefaria_ref") or ""),
        ),
    )

    kept: list[dict[str, Any]] = []
    kept_by_work: dict[str, dict[str, Any]] = {}

    for cand in ordered:
        sref = str(cand.get("sefaria_ref") or "").strip()
        if not sref:
            continue
        prov = str(cand.get("source_provider") or extract_provider_from_ref(sref))
        work_he = str(cand.get("work_he") or cand.get("he_ref") or "").split(",")[0].strip()
        eligible, era_yr = is_eligible_classical_witness(
            sref,
            work_he=work_he,
            category=str(cand.get("category") or ""),
        )
        if not eligible:
            continue

        cand_copy = dict(cand)
        cand_copy["source_provider"] = prov
        if era_yr is not None and cand_copy.get("era_year") is None:
            cand_copy["era_year"] = era_yr
        wkey = canonical_work_key(sref if prov == "sefaria" else (work_he or sref), provider=prov)
        cand_copy["work_key"] = wkey

        txt = str(cand_copy.get("full_he") or cand_copy.get("centered_excerpt_he") or "")

        # 1. Cross-provider identical passage dedup (always prefer canonical Sefaria > JewishBooks > Otzaria > ...)
        dup_merged = False
        for idx, ex in enumerate(kept):
            ex_txt = str(ex.get("full_he") or ex.get("centered_excerpt_he") or "")
            if (
                ex.get("sefaria_ref") == sref
                or (ex.get("work_key") == wkey and _passage_similar(txt, ex_txt, 0.65))
                or _passage_similar(txt, ex_txt, 0.78)
            ):
                ex_prec = PROVIDER_PRECEDENCE.get(str(ex.get("source_provider") or "unavailable"), 99)
                cur_prec = PROVIDER_PRECEDENCE.get(prov, 99)
                if cur_prec < ex_prec:
                    cand_copy.setdefault("also_in_refs", list(ex.get("also_in_refs") or []))
                    if ex["sefaria_ref"] != sref and ex["sefaria_ref"] not in cand_copy["also_in_refs"]:
                        cand_copy["also_in_refs"].append(ex["sefaria_ref"])
                    kept[idx] = cand_copy
                    kept_by_work[wkey] = cand_copy
                else:
                    also = ex.setdefault("also_in_refs", [])
                    if sref != ex["sefaria_ref"] and sref not in also:
                        also.append(sref)
                dup_merged = True
                break
        if dup_merged:
            continue

        # 2. Intra-work multi-locus folding (at most 1 primary shortlist slot per canonical work)
        if wkey in kept_by_work:
            owner = kept_by_work[wkey]
            also = owner.setdefault("also_in_refs", [])
            if sref != owner["sefaria_ref"] and sref not in also:
                also.append(sref)
            continue

        kept.append(cand_copy)
        kept_by_work[wkey] = cand_copy
        if len(kept) >= max_candidates * 2:
            # Keep collecting a few more for cross-provider upgrades, then slice at end
            pass

    return kept[:max_candidates]


def detect_lineage_hints(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Annotate candidates deterministically when one passage cites an earlier work or collective phrase."""
    # Build lookup of Hebrew work names among candidates
    work_names: list[tuple[str, str, int]] = []
    for c in candidates:
        sref = str(c.get("sefaria_ref") or "")
        yr = int(c.get("era_year") or 9999)
        wh = strip_diacritics(norm_quotes(str(c.get("work_he") or str(c.get("he_ref") or "").split(",")[0]))).strip()
        if wh and len(wh) >= 4:
            work_names.append((sref, wh, yr))

    collective_markers = ("המפרשים", "המפורשים", "הפוסקים", "מקשים", "מקשין", "תמהו", "הקשו")
    for c in candidates:
        txt = strip_diacritics(norm_quotes(str(c.get("full_he") or c.get("centered_excerpt_he") or "")))
        sref = str(c.get("sefaria_ref") or "")
        yr = int(c.get("era_year") or 9999)
        hints: list[str] = []
        cites_refs: list[str] = []
        for other_ref, other_wh, other_yr in work_names:
            if other_ref == sref or other_yr > yr:
                continue
            # Match bare title or after ס' / בספר / ב...
            if other_wh in txt:
                cites_refs.append(other_ref)
                hints.append(f"cites:{other_ref}")
        if any(m in txt for m in collective_markers):
            hints.append("confirms_collective")
        if hints:
            c["lineage_hints"] = hints
        if cites_refs:
            c["cites_earlier_refs"] = cites_refs
    return candidates


def _make_witness_summary(w: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "sefaria_ref": str(w["sefaria_ref"]),
        "display_ref_he": str(w["display_ref_he"]),
        "relation_to_primary": str(w.get("relation_to_primary") or "independent"),
    }
    if w.get("era_year") is not None:
        out["era_year"] = int(w["era_year"])
    if w.get("stream"):
        out["stream"] = str(w["stream"])
    prov = str(w.get("source_provider") or extract_provider_from_ref(out["sefaria_ref"]))
    if prov:
        out["source_provider"] = prov
    s_url = str(w.get("source_url") or "")
    if s_url.startswith(("http://", "https://")):
        out["source_url"] = s_url
    sef_url = str(w.get("sefaria_url") or "")
    if sef_url.startswith("https://www.sefaria.org/"):
        out["sefaria_url"] = sef_url
    if w.get("note_he"):
        out["note_he"] = str(w["note_he"])
    if w.get("also_in_refs"):
        out["also_in_refs"] = [str(r) for r in w["also_in_refs"] if str(r).strip()]
    return out


def is_interrogative_cue(cue: str, anchor_text: str = "") -> bool:
    """True when the collective attribution introduces a kushya/question."""
    combined = strip_diacritics(norm_quotes(f"{cue} {anchor_text}"))
    return any(tok in combined for tok in ("הקש", "מקש", "תמה", "דחק", "נתקש", "קושי", "קשי", "מדוע", "למה", "אמאי"))


def question_window_boost(
    cand_text: str,
    anchor_stems: set[str],
    *,
    is_kushya: bool,
    window_chars: int = 200,
) -> float:
    """Compute a soft positive ranking boost when a candidate asks the same question nearby (never drops)."""
    if not is_kushya or not cand_text or not anchor_stems:
        return 0.0
    clean = strip_diacritics(norm_quotes(cand_text))
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", clean)]
    q_markers = (
        "למה",
        "מדוע",
        "אמאי",
        "קשה",
        "הקשו",
        "מקשים",
        "מקשין",
        "תמוה",
        "תימא",
        "לכאורה",
        'צ"ע',
        "צריך עיון",
        "מפני מה",
        "מה טעם",
    )
    best_boost = 0.0
    for i in range(len(words)):
        chunk = " ".join(w[0] for w in words[i : i + 10])
        if not (set(motif_content_stems(chunk)) & anchor_stems):
            continue
        pos = words[i][1]
        win = clean[max(0, pos - window_chars) : min(len(clean), pos + window_chars)]
        if not any(q in win for q in q_markers):
            continue
        win_stems = set(motif_content_stems(win))
        shared_non_generic = len(win_stems & anchor_stems)
        if shared_non_generic >= 1:
            cov = shared_non_generic / max(1, len(anchor_stems))
            best_boost = max(best_boost, round(24.0 * cov, 2))
    return best_boost


def build_collective_motif_registry(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    existing_registry_path: Path | None = None,
    out_path: Path | None = None,
    write: bool = False,
) -> dict[str, Any]:
    """Refresh `local_db/collective_motif_registry.json` from verified shards for 0-token reuse."""
    eff_existing = DEFAULT_REGISTRY_PATH if existing_registry_path is None else existing_registry_path
    eff_out = DEFAULT_REGISTRY_PATH if out_path is None else out_path
    existing = load_motif_registry(eff_existing)
    motifs: dict[str, dict[str, Any]] = dict(existing.get("motifs") or {})

    for mid, doc in sorted(shard_docs.items()):
        segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments") or []}
        for cit in doc.get("citations") or []:
            motif_id = str(cit.get("motif_id") or "").strip()
            if not motif_id:
                continue
            if (cit.get("verification") or {}).get("status") == "unconfirmed_marked_circle":
                continue
            s_idx = int(cit.get("seg_index") or 0)
            seg = segs_by_idx.get(s_idx, {})
            anc = cit.get("source_anchor") or {}
            exact_text = str(anc.get("exact_text") or "")
            cue_start = int(anc.get("char_start") or 0)
            cue_end = int(anc.get("char_end") or 0)
            base_ref, base_he = extract_base_locus_ref(doc, s_idx, cue_start, cue_end)
            _, sig, stems = compute_motif_signature(exact_text, "", base_locus_ref=base_ref)

            witnesses: list[dict[str, Any]] = [
                {
                    "sefaria_ref": str(cit.get("sefaria_ref") or ""),
                    "display_ref_he": str(cit.get("display_ref_he") or ""),
                    "relation_to_primary": "originator",
                    "is_primary": True,
                    "source_provider": str(
                        cit.get("source_provider") or extract_provider_from_ref(str(cit.get("sefaria_ref") or ""))
                    ),
                    "source_url": str(cit.get("source_url") or ""),
                    "sefaria_url": str(cit.get("sefaria_url") or ""),
                    "note_he": str(cit.get("attribution_note_he") or ""),
                }
            ]
            witnesses.extend(
                {
                    "sefaria_ref": str(cw["sefaria_ref"]),
                    "display_ref_he": str(cw["display_ref_he"]),
                    "era_year": cw.get("era_year"),
                    "stream": cw.get("stream"),
                    "relation_to_primary": str(cw.get("relation_to_primary") or "independent"),
                    "is_primary": False,
                    "source_provider": str(
                        cw.get("source_provider") or extract_provider_from_ref(str(cw["sefaria_ref"]))
                    ),
                    "source_url": str(cw.get("source_url") or ""),
                    "sefaria_url": str(cw.get("sefaria_url") or ""),
                    "note_he": str(cw.get("note_he") or ""),
                    "also_in_refs": list(cw.get("also_in_refs") or []),
                }
                for cw in (cit.get("collective_witnesses") or [])
            )

            existing_ent = motifs.get(motif_id) or {}
            occ_mids = sorted(set(existing_ent.get("maamar_ids") or []) | {mid})
            motifs[motif_id] = {
                "motif_id": motif_id,
                "motif_signature": existing_ent.get("motif_signature") or sig,
                "base_locus_ref": base_ref or existing_ent.get("base_locus_ref") or "",
                "base_locus_he": base_he or existing_ent.get("base_locus_he") or "",
                "motif_stems": sorted(set(existing_ent.get("motif_stems") or []) | set(stems)),
                "title_he": existing_ent.get("title_he")
                or trim_word_boundary(strip_diacritics(exact_text), 110)
                or str(seg.get("step_he") or ""),
                "primary_sefaria_ref": str(cit.get("sefaria_ref") or ""),
                "primary_display_ref_he": str(cit.get("display_ref_he") or ""),
                "attribution_note_he": str(cit.get("attribution_note_he") or ""),
                "witnesses": [_make_witness_summary(w) for w in witnesses[1:]],
                "maamar_ids": occ_mids,
            }

    payload = {
        "schema_version": "1.0.0",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "motifs": dict(sorted(motifs.items())),
    }
    if write and eff_out is not None:
        if existing.get("_degraded") and Path(eff_existing).resolve() == Path(eff_out).resolve():
            raise RuntimeError(
                f"Refusing to overwrite degraded collective_motif_registry at {eff_out}; inspect/restore corrupt JSON first."
            )
        atomic_write_json(eff_out, payload, indent=2)
    return payload


def _lookup_sqlite_excerpt(cur: sqlite3.Cursor | None, ref_str: str) -> tuple[str, str, int | None, str]:
    """Return `(he_text, work_he, era_year, stream)` from SQLite for a Sefaria or external ref."""
    if cur is None or not ref_str:
        return "", "", None, ""
    if get_works_registry().is_external_ref(ref_str):
        row = cur.execute(
            "SELECT he_text, work_he, category FROM external_segments WHERE ext_ref = ?",
            (ref_str,),
        ).fetchone()
        if row:
            _, yr = classify_witness_chronology(ref_str, row[2] or "")
            return strip_diacritics(str(row[0] or "")), str(row[1] or ""), yr, str(row[2] or "")
        return "", "", None, ""
    row = cur.execute(
        "SELECT he_text, book_he, era_year, intellectual_stream, category FROM segments WHERE sefaria_ref = ?",
        (ref_str,),
    ).fetchone()
    if row:
        yr = int(row[2]) if row[2] is not None else classify_witness_chronology(ref_str, row[4] or "")[1]
        return strip_diacritics(str(row[0] or "")), str(row[1] or ""), yr, str(row[3] or row[4] or "")
    return "", "", None, ""


def _center_witness_excerpt(raw_he: str, query_text: str, max_len: int = 440) -> str:
    clean = strip_diacritics(raw_he or "").strip()
    if len(clean) <= max_len:
        return clean
    stems = set(motif_content_stems(query_text))
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", clean)]
    if not words:
        return clean[:max_len]
    win = 32
    # Precompute matched query stems per word once in O(W) instead of re-running regexes per 32-word window
    word_hits = [frozenset(motif_content_stems(w[0])) & stems for w in words]
    active: Counter[str] = Counter()
    init_end = min(len(words), win)
    for k in range(init_end):
        for st in word_hits[k]:
            active[st] += 1
    best_i = 0
    best_hits = len(active)
    for i in range(1, max(1, len(words) - 6)):
        for st in word_hits[i - 1]:
            active[st] -= 1
            if active[st] <= 0:
                del active[st]
        add_idx = i + win - 1
        if add_idx < len(words):
            for st in word_hits[add_idx]:
                active[st] += 1
        hits = len(active)
        if hits > best_hits:
            best_hits = hits
            best_i = i
    start = words[max(0, best_i - 4)][1]
    end = min(len(clean), start + max_len)
    if end < len(clean):
        sp = clean.rfind(" ", start + 120, end)
        if sp > start + 120:
            end = sp
    pre = "..." if start > 0 else ""
    suf = "..." if end < len(clean) else ""
    return f"{pre}{clean[start:end]}{suf}"


def build_collective_motifs_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    store: AdaptiveLearningStore,
    sqlite_path: Path | None = None,
    registry_path: Path | None = None,
    out_path: Path | None = None,
    write: bool = False,
) -> dict[str, Any]:
    """Build Option C `data/indexes/collective_motifs.json` from all shards with `motif_id` citations."""
    eff_sqlite = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path
    eff_registry = DEFAULT_REGISTRY_PATH if registry_path is None else registry_path
    eff_out = DEFAULT_MOTIFS_INDEX_PATH if out_path is None else out_path
    prev_witness_by_ref: dict[tuple[str, str], dict[str, Any]] = {}
    if eff_out is not None and eff_out.exists():
        try:
            prev_doc = json.loads(eff_out.read_text(encoding="utf-8"))
            for pm in prev_doc.get("motifs") or []:
                pmid = str(pm.get("motif_id") or "")
                for pw in pm.get("witnesses") or []:
                    pref = str(pw.get("sefaria_ref") or "").strip()
                    if pmid and pref and pw.get("canonical_excerpt_he"):
                        prev_witness_by_ref[(pmid, pref)] = pw
                        prev_witness_by_ref.setdefault(("*", pref), pw)
        except (OSError, json.JSONDecodeError):
            pass
    reg_doc = load_motif_registry(eff_registry)
    reg_motifs = reg_doc.get("motifs") or {}
    cue_pattern = compile_vague_cue_pattern(store)

    # Lazy-import citation_highlighter to reuse precomputed quote spans cleanly.
    scripts_dir = str(ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import citation_highlighter as ch

    motif_buckets: dict[str, dict[str, Any]] = {}
    for mid, doc in sorted(shard_docs.items()):
        sec_id = str(doc.get("section_id") or "")
        sec_title_he = str(SECTION_META_BY_ID.get(sec_id, {}).get("title_he") or sec_id)
        yr_obj = doc.get("year") or {}
        yr_he = str(yr_obj.get("hebrew") or "")
        yr_num = int(yr_obj.get("numeric") or 5670)
        hdr_he = str((doc.get("title") or {}).get("header_he") or mid)
        segs_by_idx = {int(s["seg_index"]): s for s in doc.get("segments") or []}

        for cit in doc.get("citations") or []:
            motif_id = str(cit.get("motif_id") or "").strip()
            if not motif_id:
                continue
            s_idx = int(cit.get("seg_index") or 0)
            anc = cit.get("source_anchor") or {}
            exact_text = str(anc.get("exact_text") or "")
            cs = int(anc.get("char_start") or 0)
            ce = int(anc.get("char_end") or 0)
            base_ref, base_he = extract_base_locus_ref(doc, s_idx, cs, ce)

            bucket: dict[str, Any] | None = motif_buckets.get(motif_id)
            if bucket is None:
                reg_ent = reg_motifs.get(motif_id) or {}
                cue_fam = classify_cue_family(exact_text)
                bucket = {
                    "motif_id": motif_id,
                    "title_he": str(
                        reg_ent.get("title_he")
                        or trim_word_boundary(strip_diacritics(exact_text), 110)
                        or (segs_by_idx.get(s_idx) or {}).get("step_he")
                        or motif_id
                    ),
                    "cue_family": cue_fam,
                    "base_locus_ref": base_ref or str(reg_ent.get("base_locus_ref") or ""),
                    "base_locus_he": base_he or str(reg_ent.get("base_locus_he") or ""),
                    "primary_cit": cit,
                    "witnesses_raw": list(cit.get("collective_witnesses") or []),
                    "occurrences": [],
                }
                motif_buckets[motif_id] = bucket

            # Extract concise cue phrase from the anchor
            cue_m = cue_pattern.search(strip_diacritics(exact_text))
            cue_he = cue_m.group(0) if cue_m else trim_word_boundary(strip_diacritics(exact_text), 40)

            occs_list: list[dict[str, Any]] = bucket["occurrences"]
            occs_list.append(
                {
                    "maamar_id": mid,
                    "section_id": sec_id,
                    "section_title_he": sec_title_he,
                    "year_he": yr_he,
                    "year_numeric": yr_num,
                    "maamar_header_he": hdr_he,
                    "seg_index": s_idx,
                    "citation_id": str(cit.get("citation_id") or ""),
                    "cue_he": cue_he,
                    "anchor_exact_he": exact_text,
                }
            )

    sql_ctx = open_sqlite(eff_sqlite, readonly=True) if (eff_sqlite and eff_sqlite.exists()) else nullcontext(None)
    motifs_out: list[dict[str, Any]] = []
    total_witnesses = 0
    total_occurrences = 0
    multi_occ = 0

    with sql_ctx as conn:
        cur = conn.cursor() if conn is not None else None
        for motif_id, bkt in sorted(motif_buckets.items()):
            pcit = bkt["primary_cit"]
            query_anchor = bkt["occurrences"][0]["anchor_exact_he"] if bkt["occurrences"] else bkt["title_he"]
            witness_entries: list[dict[str, Any]] = []
            seen_refs: set[str] = set()

            p_ref = str(pcit.get("sefaria_ref") or "").strip()
            if p_ref:
                seen_refs.add(p_ref)
                _, p_work_he, p_yr, p_stream = _lookup_sqlite_excerpt(cur, p_ref)
                if not p_work_he:
                    p_work_he = str(pcit.get("display_ref_he") or p_ref).split(",")[0].strip()
                p_entry: dict[str, Any] = {
                    "sefaria_ref": p_ref,
                    "display_ref_he": str(pcit.get("display_ref_he") or p_ref),
                    "work_he": p_work_he or p_ref,
                    "relation_to_primary": "originator",
                    "is_primary": True,
                    "note_he": str(pcit.get("attribution_note_he") or ""),
                    "source_provider": str(pcit.get("source_provider") or extract_provider_from_ref(p_ref)),
                    "canonical_excerpt_he": str(pcit.get("canonical_excerpt_he") or ""),
                }
                if p_yr is not None:
                    p_entry["era_year"] = int(p_yr)
                if p_stream:
                    p_entry["stream"] = p_stream
                for opt_k in (
                    "source_url",
                    "sefaria_url",
                    "source_license",
                    "source_license_url",
                    "source_version_title",
                ):
                    if pcit.get(opt_k):
                        p_entry[opt_k] = pcit[opt_k]
                if pcit.get("quote_spans"):
                    p_entry["quote_spans"] = pcit["quote_spans"]
                witness_entries.append(p_entry)

            for cw in bkt["witnesses_raw"]:
                w_ref = str(cw.get("sefaria_ref") or "").strip()
                if not w_ref or w_ref in seen_refs:
                    continue
                seen_refs.add(w_ref)
                raw_txt, w_work_he, w_yr, w_stream = _lookup_sqlite_excerpt(cur, w_ref)
                prev_w = prev_witness_by_ref.get((motif_id, w_ref)) or prev_witness_by_ref.get(("*", w_ref)) or {}
                disp_he = str(cw.get("display_ref_he") or w_ref)
                if not w_work_he:
                    w_work_he = str(prev_w.get("work_he") or disp_he.split(",")[0].strip() or w_ref)
                excerpt_he = (
                    _center_witness_excerpt(raw_txt, query_anchor, 460)
                    if raw_txt
                    else str(cw.get("canonical_excerpt_he") or prev_w.get("canonical_excerpt_he") or "")
                )
                prov = str(
                    cw.get("source_provider") or prev_w.get("source_provider") or extract_provider_from_ref(w_ref)
                )

                w_entry: dict[str, Any] = {
                    "sefaria_ref": w_ref,
                    "display_ref_he": disp_he,
                    "work_he": w_work_he,
                    "relation_to_primary": str(cw.get("relation_to_primary") or "independent"),
                    "is_primary": False,
                    "note_he": str(cw.get("note_he") or ""),
                    "source_provider": prov,
                    "canonical_excerpt_he": excerpt_he,
                }
                era_final = cw.get("era_year") if cw.get("era_year") is not None else w_yr
                if era_final is not None:
                    w_entry["era_year"] = int(era_final)
                stream_final = cw.get("stream") or w_stream
                if stream_final:
                    w_entry["stream"] = str(stream_final)
                s_url = str(cw.get("source_url") or "")
                if s_url.startswith(("http://", "https://")):
                    w_entry["source_url"] = s_url
                sef_url = str(cw.get("sefaria_url") or "")
                if sef_url.startswith("https://www.sefaria.org/"):
                    w_entry["sefaria_url"] = sef_url
                elif prov == "sefaria":
                    w_entry["sefaria_url"] = canonicalize_source_url(w_ref, "sefaria")
                if cw.get("also_in_refs"):
                    w_entry["also_in_refs"] = [str(r) for r in cw["also_in_refs"] if str(r).strip()]
                if excerpt_he:
                    spans = ch.find_quoted_spans(query_anchor, excerpt_he)
                    if spans:
                        w_entry["quote_spans"] = [list(sp) for sp in spans[:3] if 0 <= sp[0] < sp[1] <= len(excerpt_he)]
                        if not w_entry["quote_spans"]:
                            w_entry.pop("quote_spans", None)
                witness_entries.append(w_entry)

            # Sort witnesses: primary or originator first, then chronologically by era_year
            witness_entries.sort(
                key=lambda w: (
                    0 if w["is_primary"] else 1,
                    int(w.get("era_year") or 9999),
                    str(w["display_ref_he"]),
                )
            )
            occs_sorted = sorted(
                bkt["occurrences"],
                key=lambda o: (int(o["year_numeric"]), str(o["section_id"]), str(o["maamar_id"]), int(o["seg_index"])),
            )
            entry_out: dict[str, Any] = {
                "motif_id": motif_id,
                "title_he": bkt["title_he"],
                "cue_family": bkt["cue_family"],
                "witnesses": witness_entries,
                "occurrences": occs_sorted,
            }
            if bkt["base_locus_ref"]:
                entry_out["base_locus_ref"] = bkt["base_locus_ref"]
            if bkt["base_locus_he"]:
                entry_out["base_locus_he"] = bkt["base_locus_he"]

            motifs_out.append(entry_out)
            total_witnesses += len(witness_entries)
            total_occurrences += len(occs_sorted)
            if len(occs_sorted) > 1:
                multi_occ += 1

    motifs_out.sort(key=lambda m: (-len(m["occurrences"]), -len(m["witnesses"]), m["motif_id"]))
    index_doc = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": {
            "total_motifs": len(motifs_out),
            "multi_occurrence_motifs": multi_occ,
            "total_occurrences": total_occurrences,
            "total_witnesses": total_witnesses,
        },
        "motifs": motifs_out,
    }
    if write and eff_out is not None:
        atomic_write_json(eff_out, index_doc, indent=2)
    return index_doc
