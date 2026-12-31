"""Canonical Works Registry loader (`local_db/works_registry.json`).

Level-2 foundation module (pure Python stdlib + `smlib.hebrew_text`,
`smlib.hebrew_norm`, and `smlib.io` only). Single source of truth for:
  - 11 `corpora` (`tanach` .. `shem_mishmuel`) and citation `category` enum mapping
  - 10 top-level `intellectual_stream` enums (including `mussar_machshavah`)
  - 11 Chassidic `court_id` lineages
  - 14 `providers` (`sefaria`, `otzaria`, `wikisource_he`, `dicta_library`, ...)
  - 150+ canonical `authors` with Hebrew/English names, years, and abbreviations
  - 300+ individual `works` binding Sefaria prefixes, external aliases, provider bindings,
    chronology tiers, license classes, registers, and authority cues
  - `non_classical_blacklist`, `homonym_guards`, `work_abbreviations`, and `structural_books`
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
import sys
from typing import Any, ClassVar

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smlib.hebrew_norm import (
    DOUBLE_PROCLITICS,
    SINGLE_PROCLITICS,
    TRIPLE_PROCLITICS,
    norm_quotes,
    skeleton_vav_yod,
    strip_proclitic_prefix,
)
from smlib.hebrew_text import strip_diacritics
from smlib.io import atomic_write_json, get_sqlite_corpus_epoch
from smlib.logging_utils import get_logger

log = get_logger("smlib.works_registry")

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "works_registry.json"
DEFAULT_WEB_LEXICON_PATH = ROOT / "web" / "matching-lexicon.json"

_PUNCT_NORM_RE = re.compile(r"[\"'״׳()\[\],.:;\-/\\#]+")
_BOUNDARY_CHARS = frozenset((" ", ",", ":", ".", "-", "(", ")", ";", "/"))
SHORT_CHRONOLOGY_ONLY_PREFIXES = frozenset(("Sha'ar ", "Shaar "))
_SHORT_CHRONOLOGY_ONLY_PREFIXES = SHORT_CHRONOLOGY_ONLY_PREFIXES
_AMBIGUOUS_TITLE_CACHE: dict[tuple[int, str, int], dict[str, list[dict[str, Any]]]] = {}


def _norm_title_key(text: str) -> str:
    s = strip_diacritics(norm_quotes(text or "")).replace('"', "").replace("'", "")
    s = _PUNCT_NORM_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _alias_in_title(alias_norm: str, title_norm: str) -> bool:
    if not alias_norm or not title_norm:
        return False
    if alias_norm == title_norm:
        return True
    return f" {alias_norm} " in f" {title_norm} "


_OROT_BOUNDARY_RE = re.compile(r"(?<![a-z])orot(?![a-z])")


def is_boundary_prefix_match(text: str, prefix: str) -> bool:
    if not text or not prefix or not text.startswith(prefix):
        return False
    if prefix[-1] in (" ", ",", ":"):
        return True
    if len(text) == len(prefix):
        return True
    return text[len(prefix)] in _BOUNDARY_CHARS


_is_boundary_match = is_boundary_prefix_match


@dataclass(frozen=True)
class CorpusMeta:
    corpus_id: str
    citation_category: str
    title_he: str
    title_en: str
    category_he: str
    category_en: str
    order: int
    priority: int
    default_chronology_tier: int


@dataclass(frozen=True)
class ProviderMeta:
    provider_id: str
    ref_prefix: str
    prefix_aliases: tuple[str, ...]
    label_he: str
    label_en: str
    precedence: int
    external_resolution_rank: int
    is_external: bool
    in_external_ref_prefixes: bool
    in_source_index_enum: bool
    in_maamar_parallel_enum: bool
    in_maamar_citation_enum: bool


@dataclass(frozen=True)
class AuthorEntry:
    author_id: str
    canonical_he: str
    canonical_en: str
    death_year: int | None
    era_tier: int | None
    court_id: str | None
    aliases_he: tuple[str, ...]
    abbreviations_he: tuple[str, ...]


@dataclass(frozen=True)
class HomonymGuards:
    reject_external_substrings: tuple[str, ...] = ()
    conditional_redirects: tuple[tuple[tuple[str, ...], str], ...] = ()
    generic_author_placeholders: frozenset[str] = frozenset()
    oral_family_works: frozenset[str] = frozenset()
    noisy_external_excludes: tuple[str, ...] = ()
    generic_work_metadata: dict[str, tuple[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkEntry:
    work_id: str
    sefer_he: str
    author_he: str
    intellectual_stream: str
    court_id: str | None
    category: str
    author_death_year: int | None
    published_year: int | None
    license_class: str
    reliability: str
    register: str
    sefaria_prefixes: tuple[str, ...]
    provider_bindings: tuple[tuple[str, str, str], ...]  # (provider, sefaria_index, repo_path)
    external_work_he_aliases: tuple[str, ...]
    min_words_embed: int
    sefer_en: str = ""
    author_id: str = ""
    author_en: str = ""
    corpus_id: str = ""
    book_slug: str = ""
    canonical_order: int = 20
    chronology_tier: int | None = None
    is_supercommentary_of: str | None = None
    is_secondary_anthology: bool = False
    is_halachic: bool = False
    is_multi_volume: bool = False
    is_umbrella: bool = False
    include_in_chassidic_catalog: bool = False
    aliases_he: tuple[str, ...] = ()
    aliases_en: tuple[str, ...] = ()
    authority_cue_id: str = ""
    authority_cue_prefixes: tuple[str, ...] = ()
    display_ref_en_base: str = ""
    oral_tradition_author_he: str = ""
    in_web_sefer_aliases: bool = False
    web_sefer_order: int | None = None
    web_canonical_he: str = ""
    web_aliases: tuple[str, ...] = ()

    def is_post_1926_or_copyrighted(self, cutoff_year: int = 1926) -> bool:
        if self.license_class == "copyrighted":
            return True
        if self.author_death_year is None and self.published_year is None:
            return False
        years = [y for y in (self.published_year, self.author_death_year) if y is not None]
        # Public-domain pre-1926 publications (e.g., Mishnah Berurah 1907, Torah Temimah 1902)
        # remain permitted unless explicitly copyrighted, while works both published and written
        # post-1926 (e.g., Derekh HaMelekh, Esh Kodesh, Ohr LaYesharim, Sichot Avodat Levi) are excluded.
        return min(years) > cutoff_year

    def effective_era_year(self, cutoff_year: int = 1926) -> int | None:
        if self.published_year is not None and self.published_year <= cutoff_year:
            if self.author_death_year is None or self.author_death_year > cutoff_year:
                return self.published_year
        return self.author_death_year if self.author_death_year is not None else self.published_year

    def is_circular(self) -> bool:
        return self.reliability == "circular"


def _default_corpora_raw() -> dict[str, dict[str, Any]]:
    return {
        "tanach": {
            "citation_category": "tanach",
            "title_he": 'תנ"ך',
            "title_en": "Tanach",
            "category_he": 'תנ"ך',
            "category_en": "Tanach",
            "order": 1,
            "priority": 0,
            "default_chronology_tier": 1,
        },
        "bavli": {
            "citation_category": "bavli",
            "title_he": "תלמוד בבלי",
            "title_en": "Talmud Bavli",
            "category_he": "תלמוד בבלי",
            "category_en": "Talmud Bavli",
            "order": 2,
            "priority": 1,
            "default_chronology_tier": 2,
        },
        "yerushalmi": {
            "citation_category": "yerushalmi",
            "title_he": "תלמוד ירושלמי",
            "title_en": "Talmud Yerushalmi",
            "category_he": "תלמוד ירושלמי",
            "category_en": "Talmud Yerushalmi",
            "order": 3,
            "priority": 2,
            "default_chronology_tier": 2,
        },
        "mishnah_tosefta": {
            "citation_category": "mishnah_tosefta",
            "title_he": "משנה ותוספתא",
            "title_en": "Mishnah & Tosefta",
            "category_he": "משנה ותוספתא",
            "category_en": "Mishnah & Tosefta",
            "order": 4,
            "priority": 3,
            "default_chronology_tier": 2,
        },
        "midrash_aggadah": {
            "citation_category": "midrash_aggadah",
            "title_he": 'מדרשי חז"ל',
            "title_en": "Midrash Chazal",
            "category_he": "מדרש ואגדה",
            "category_en": "Midrash Aggadah",
            "order": 5,
            "priority": 4,
            "default_chronology_tier": 2,
        },
        "midrash_halacha": {
            "citation_category": "midrash_halacha",
            "title_he": "מדרשי הלכה",
            "title_en": "Halachic Midrash",
            "category_he": "מדרש הלכה",
            "category_en": "Midrash Halacha",
            "order": 6,
            "priority": 5,
            "default_chronology_tier": 2,
        },
        "zohar_kabbalah": {
            "citation_category": "zohar_kabbalah",
            "title_he": "זוהר וקבלה",
            "title_en": "Zohar & Kabbalah",
            "category_he": "זוהר וקבלה",
            "category_en": "Zohar & Kabbalah",
            "order": 7,
            "priority": 6,
            "default_chronology_tier": 3,
        },
        "rishonim": {
            "citation_category": "rishonim",
            "title_he": "ראשונים ופוסקים",
            "title_en": "Rishonim & Poskim",
            "category_he": "ראשונים",
            "category_en": "Rishonim",
            "order": 8,
            "priority": 7,
            "default_chronology_tier": 4,
        },
        "maharal": {
            "citation_category": "maharal",
            "title_he": 'ספרי המהר"ל מפראג',
            "title_en": "Maharal of Prague",
            "category_he": 'ספרי מהר"ל',
            "category_en": "Maharal",
            "order": 9,
            "priority": 8,
            "default_chronology_tier": 5,
        },
        "chassidus_acharonim": {
            "citation_category": "acharonim_chassidus",
            "title_he": "ספרי החסידות והאחרונים",
            "title_en": "Chassidus & Acharonim",
            "category_he": "אחרונים וחסידות",
            "category_en": "Acharonim & Chassidus",
            "order": 10,
            "priority": 9,
            "default_chronology_tier": 6,
        },
        "liturgy": {
            "citation_category": "liturgy",
            "title_he": "סידור ופיוט",
            "title_en": "Liturgy & Piyyut",
            "category_he": "סידור ופיוט",
            "category_en": "Liturgy & Piyyut",
            "order": 11,
            "priority": 10,
            "default_chronology_tier": 2,
        },
        "shem_mishmuel": {
            "citation_category": "shem_mishmuel",
            "title_he": "שם משמואל (מקבילות פנימיות)",
            "title_en": "Shem MiShmuel (Internal Parallels)",
            "category_he": "שם משמואל",
            "category_en": "Shem MiShmuel",
            "order": 12,
            "priority": 11,
            "default_chronology_tier": 7,
        },
    }


def _default_homonym_guards_raw() -> dict[str, Any]:
    return {
        "reject_external_substrings": ["סידור תורת אמת", "גן הבשמים", "יהודה הלוי"],
        "conditional_redirects": [{"must_contain_all": ["שולחן ערוך", "באר הגולה"], "work_id": "beer_hagolah_halacha"}],
        "generic_author_placeholders": [],
        "oral_family_works": [],
        "noisy_external_excludes": [],
        "generic_work_metadata": {},
    }


class WorksRegistry:
    """Indexed lookup and canonical taxonomy projection wrapper over `local_db/works_registry.json`."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.schema_version: str = str(doc.get("schema_version") or "1.0.0")
        self.streams: dict[str, dict[str, Any]] = dict(doc.get("streams") or {})
        self.courts: dict[str, dict[str, Any]] = dict(doc.get("courts") or {})
        self.stream_labels_he: dict[str, str] = {
            sid: str(meta.get("label_he") or sid) for sid, meta in self.streams.items()
        }

        corpora_raw = doc.get("corpora") or _default_corpora_raw()
        self.corpora: dict[str, CorpusMeta] = {
            cid: CorpusMeta(
                corpus_id=cid,
                citation_category=str(m.get("citation_category") or cid),
                title_he=str(m.get("title_he") or cid),
                title_en=str(m.get("title_en") or cid),
                category_he=str(m.get("category_he") or m.get("title_he") or cid),
                category_en=str(m.get("category_en") or m.get("title_en") or cid),
                order=int(m.get("order") or 99),
                priority=int(m["priority"]) if m.get("priority") is not None else 99,
                default_chronology_tier=int(m.get("default_chronology_tier") or 6),
            )
            for cid, m in corpora_raw.items()
        }
        self._citation_cat_to_corpus: dict[str, str] = {}
        for cid, cm in self.corpora.items():
            self._citation_cat_to_corpus.setdefault(cm.citation_category, cid)

        providers_raw = doc.get("providers") or {}
        self.providers: dict[str, ProviderMeta] = {
            pid: ProviderMeta(
                provider_id=pid,
                ref_prefix=str(p.get("ref_prefix") or ""),
                prefix_aliases=tuple(str(x) for x in (p.get("prefix_aliases") or []) if x),
                label_he=str(p.get("label_he") or pid),
                label_en=str(p.get("label_en") or pid),
                precedence=int(p["precedence"]) if p.get("precedence") is not None else 99,
                external_resolution_rank=(
                    int(p["external_resolution_rank"]) if p.get("external_resolution_rank") is not None else 99
                ),
                is_external=bool(p.get("is_external", pid not in ("sefaria", "unavailable"))),
                in_external_ref_prefixes=bool(p.get("in_external_ref_prefixes", False)),
                in_source_index_enum=bool(p.get("in_source_index_enum", False)),
                in_maamar_parallel_enum=bool(p.get("in_maamar_parallel_enum", False)),
                in_maamar_citation_enum=bool(p.get("in_maamar_citation_enum", False)),
            )
            for pid, p in providers_raw.items()
        }

        authors_raw = doc.get("authors") or {}
        self.authors: dict[str, AuthorEntry] = {
            aid: AuthorEntry(
                author_id=aid,
                canonical_he=str(a.get("canonical_he") or aid),
                canonical_en=str(a.get("canonical_en") or aid),
                death_year=(int(a["death_year"]) if a.get("death_year") is not None else None),
                era_tier=(int(a["era_tier"]) if a.get("era_tier") is not None else None),
                court_id=(str(a["court_id"]) if a.get("court_id") else None),
                aliases_he=tuple(str(x) for x in (a.get("aliases_he") or []) if x),
                abbreviations_he=tuple(str(x) for x in (a.get("abbreviations_he") or []) if x),
            )
            for aid, a in authors_raw.items()
        }
        self._author_era_cues: tuple[tuple[str, int, frozenset[str]], ...] = tuple(
            (
                aid,
                a.death_year,
                frozenset(
                    cq
                    for c in (a.canonical_he, *a.aliases_he, *a.abbreviations_he)
                    if len(cq := norm_quotes(c or "").strip()) >= 3
                ),
            )
            for aid, a in self.authors.items()
            if a.death_year is not None
        )
        cue_ranked: dict[str, tuple[int, str, int]] = {}
        for rank_i, (aid, death_yr, cue_set) in enumerate(self._author_era_cues):
            for cq in cue_set:
                if cq not in cue_ranked:
                    cue_ranked[cq] = (rank_i, aid, death_yr)
        self._cue_to_ranked_author: dict[str, tuple[int, str, int]] = cue_ranked
        self._all_author_cue_set: frozenset[str] = frozenset(cue_ranked.keys())
        self._ari_cue_set: frozenset[str] = frozenset(
            norm_quotes(c).strip() for c in ('האר"י', 'האריז"ל', 'אריז"ל', 'רח"ו', "כתבי הארי")
        )

        self.non_classical_blacklist: tuple[str, ...] = tuple(
            str(x).lower() for x in (doc.get("non_classical_blacklist") or []) if str(x).strip()
        )
        self._blacklist_set: frozenset[str] = frozenset(self.non_classical_blacklist)

        hg_raw = doc.get("homonym_guards") or _default_homonym_guards_raw()
        cond_redirects = tuple(
            (tuple(str(s) for s in (r.get("must_contain_all") or [])), str(r.get("work_id") or ""))
            for r in (hg_raw.get("conditional_redirects") or [])
            if isinstance(r, dict) and r.get("work_id")
        )
        gwm_raw = hg_raw.get("generic_work_metadata") or {}
        generic_work_meta = {
            str(k): (str(v[0]), str(v[1])) for k, v in gwm_raw.items() if isinstance(v, (list, tuple)) and len(v) >= 2
        }
        self.homonym_guards = HomonymGuards(
            reject_external_substrings=tuple(str(x) for x in (hg_raw.get("reject_external_substrings") or []) if x),
            conditional_redirects=cond_redirects,
            generic_author_placeholders=frozenset(
                str(x) for x in (hg_raw.get("generic_author_placeholders") or []) if x
            ),
            oral_family_works=frozenset(str(x) for x in (hg_raw.get("oral_family_works") or []) if x),
            noisy_external_excludes=tuple(str(x) for x in (hg_raw.get("noisy_external_excludes") or []) if x),
            generic_work_metadata=generic_work_meta,
        )

        self.work_abbreviations: dict[str, dict[str, str]] = {
            str(k): {str(sk): str(sv) for sk, sv in v.items()}
            for k, v in (doc.get("work_abbreviations") or {}).items()
            if isinstance(v, dict)
        }

        sb_raw = doc.get("structural_books") or {}
        self.structural_books: dict[str, list[dict[str, Any]]] = {
            "tanach_books": list(sb_raw.get("tanach_books") or []),
            "bavli_tractates": list(sb_raw.get("bavli_tractates") or []),
            "compound_commentators": list(sb_raw.get("compound_commentators") or []),
        }

        works_raw = doc.get("works") or []
        entries: list[WorkEntry] = []
        for w in works_raw:
            bindings: list[tuple[str, str, str]] = [
                (
                    str(b.get("provider") or "").strip().lower(),
                    str(b.get("sefaria_index") or "").strip(),
                    str(b.get("repo_path") or "").strip(),
                )
                for b in (w.get("provider_bindings") or [])
                if isinstance(b, dict)
            ]
            aid = str(w.get("author_id") or "")
            author_obj = self.authors.get(aid)
            raw_corpus = str(w.get("corpus_id") or "")
            raw_cat = str(w.get("category") or "")
            corpus_id = self.normalize_corpus_id(raw_corpus or raw_cat or "rishonim")
            category = self.normalize_citation_category(raw_cat or corpus_id)
            author_he = str(w.get("author_he") or (author_obj.canonical_he if author_obj else ""))
            author_en = str(w.get("author_en") or (author_obj.canonical_en if author_obj else ""))
            death_year = (
                int(w["author_death_year"])
                if w.get("author_death_year") is not None
                else (author_obj.death_year if author_obj else None)
            )
            pub_year = int(w["published_year"]) if w.get("published_year") is not None else None
            chron_tier = (
                int(w["chronology_tier"])
                if w.get("chronology_tier") is not None
                else (author_obj.era_tier if author_obj else None)
            )
            entries.append(
                WorkEntry(
                    work_id=str(w["work_id"]),
                    sefer_he=str(w["sefer_he"]),
                    author_he=author_he,
                    intellectual_stream=str(w["intellectual_stream"]),
                    court_id=(str(w["court_id"]) if w.get("court_id") else None),
                    category=category,
                    author_death_year=death_year,
                    published_year=pub_year,
                    license_class=str(w.get("license_class") or "public_domain"),
                    reliability=str(w.get("reliability") or "primary"),
                    register=str(w.get("register") or "he"),
                    sefaria_prefixes=tuple(str(p) for p in (w.get("sefaria_prefixes") or []) if p),
                    provider_bindings=tuple(bindings),
                    external_work_he_aliases=tuple(str(a) for a in (w.get("external_work_he_aliases") or []) if a),
                    min_words_embed=int(w.get("min_words_embed") or 20),
                    sefer_en=str(w.get("sefer_en") or ""),
                    author_id=aid,
                    author_en=author_en,
                    corpus_id=corpus_id,
                    book_slug=str(w.get("book_slug") or str(w["work_id"]).replace("_", "-")),
                    canonical_order=int(w["canonical_order"]) if w.get("canonical_order") is not None else 20,
                    chronology_tier=chron_tier,
                    is_supercommentary_of=(str(w["is_supercommentary_of"]) if w.get("is_supercommentary_of") else None),
                    is_secondary_anthology=bool(w.get("is_secondary_anthology", False)),
                    is_halachic=bool(w.get("is_halachic", False)),
                    is_multi_volume=bool(w.get("is_multi_volume", False)),
                    is_umbrella=bool(w.get("is_umbrella", False)),
                    include_in_chassidic_catalog=bool(w.get("include_in_chassidic_catalog", False)),
                    aliases_he=tuple(str(a) for a in (w.get("aliases_he") or []) if a),
                    aliases_en=tuple(str(a) for a in (w.get("aliases_en") or []) if a),
                    authority_cue_id=str(w.get("authority_cue_id") or ""),
                    authority_cue_prefixes=tuple(str(p) for p in (w.get("authority_cue_prefixes") or []) if p),
                    display_ref_en_base=str(w.get("display_ref_en_base") or ""),
                    oral_tradition_author_he=str(w.get("oral_tradition_author_he") or ""),
                    in_web_sefer_aliases=bool(w.get("in_web_sefer_aliases", False)),
                    web_sefer_order=(int(w["web_sefer_order"]) if w.get("web_sefer_order") is not None else None),
                    web_canonical_he=str(w.get("web_canonical_he") or ""),
                    web_aliases=tuple(str(a) for a in (w.get("web_aliases") or []) if a),
                )
            )
        self.works: tuple[WorkEntry, ...] = tuple(entries)
        self.by_id: dict[str, WorkEntry] = {w.work_id: w for w in self.works}

        pref_pairs: list[tuple[str, WorkEntry]] = []
        self._by_repo_path: dict[tuple[str, str], WorkEntry] = {}
        self._by_sef_index: dict[tuple[str, str], WorkEntry] = {}
        alias_pairs: list[tuple[str, WorkEntry]] = []
        alias_skel_pairs: list[tuple[str, WorkEntry]] = []

        for w in self.works:
            pref_pairs.extend((p, w) for p in w.sefaria_prefixes)
            for prov, s_idx, r_path in w.provider_bindings:
                if prov and r_path:
                    self._by_repo_path[(prov, r_path.strip())] = w
                if prov and s_idx:
                    self._by_sef_index[(prov, s_idx.lower())] = w
            seen_he_al: set[str] = set()
            for al in (*w.external_work_he_aliases, *w.aliases_he):
                if al in seen_he_al:
                    continue
                seen_he_al.add(al)
                nk = _norm_title_key(al)
                if nk:
                    alias_pairs.append((nk, w))
                    sk = skeleton_vav_yod(nk)
                    if sk and len(sk) >= 4:
                        alias_skel_pairs.append((sk, w))

        # Longest prefix first; non-umbrella works beat umbrella entries on ties.
        pref_pairs.sort(key=lambda kv: (-len(kv[0]), 1 if kv[1].is_umbrella else 0, kv[0]))
        alias_pairs.sort(key=lambda kv: (-len(kv[0]), 1 if kv[1].is_umbrella else 0, kv[0]))
        alias_skel_pairs.sort(key=lambda kv: (-len(kv[0]), 1 if kv[1].is_umbrella else 0, kv[0]))
        self._sorted_sefaria_prefixes: tuple[tuple[str, WorkEntry], ...] = tuple(pref_pairs)
        self._sorted_he_aliases: tuple[tuple[str, WorkEntry], ...] = tuple(alias_pairs)
        self._sorted_he_alias_skels: tuple[tuple[str, WorkEntry], ...] = tuple(alias_skel_pairs)
        prefixes_by_char: dict[str, list[tuple[str, WorkEntry]]] = {}
        for p, w in pref_pairs:
            if p:
                prefixes_by_char.setdefault(p[0], []).append((p, w))
        self._prefixes_by_char: dict[str, tuple[tuple[str, WorkEntry], ...]] = {
            ch: tuple(lst) for ch, lst in prefixes_by_char.items()
        }
        self._book_he_cache: dict[str, WorkEntry | None] = {}

        # Precompute external prefix lookup maps
        self._ext_ref_prefixes: tuple[str, ...] = tuple(
            dict.fromkeys(
                [
                    *[
                        alias
                        for pm in self.providers.values()
                        if pm.in_external_ref_prefixes
                        for alias in pm.prefix_aliases
                        if alias[:1].isupper()
                    ],
                    *[pm.ref_prefix for pm in self.providers.values() if pm.in_external_ref_prefixes and pm.ref_prefix],
                ]
            )
        )
        all_ext: list[str] = []
        pfx_map: dict[str, str] = {}
        for pid, pm in sorted(self.providers.items(), key=lambda kv: kv[1].precedence):
            if pm.is_external:
                if pm.ref_prefix:
                    all_ext.append(pm.ref_prefix)
                    pfx_map[pm.ref_prefix.lower()] = pid
                for pa in pm.prefix_aliases:
                    all_ext.append(pa)
                    pfx_map[pa.lower()] = pid
        # Order longest prefix first for stripping
        self._all_external_prefixes_sorted: tuple[str, ...] = tuple(
            sorted(dict.fromkeys(all_ext), key=len, reverse=True)
        )
        self._provider_prefix_map: dict[str, str] = pfx_map

    # ------------------------------------------------------------------
    # Normalization & taxonomy projections
    # ------------------------------------------------------------------

    def normalize_corpus_id(self, corpus_id: str) -> str:
        raw = (corpus_id or "").strip()
        if raw in self.corpora:
            return raw
        if raw in self._citation_cat_to_corpus:
            return self._citation_cat_to_corpus[raw]
        low = raw.lower()
        if low in (
            "liturgy",
            "piyyut",
            "piyut",
            "tefillah",
            "siddur",
            "machzor",
            "haggadah",
            "selichot",
            "selichos",
            "kinot",
            "zemirot",
            "zemiros",
            "yotzrot",
        ):
            return "liturgy" if "liturgy" in self.corpora else "rishonim"
        return raw

    def normalize_citation_category(self, category: str) -> str:
        raw = (category or "").strip()
        if raw in self._citation_cat_to_corpus:
            return raw
        if raw in self.corpora:
            return self.corpora[raw].citation_category
        low = raw.lower()
        if low in (
            "liturgy",
            "piyyut",
            "piyut",
            "tefillah",
            "siddur",
            "machzor",
            "haggadah",
            "selichot",
            "selichos",
            "kinot",
            "zemirot",
            "zemiros",
            "yotzrot",
        ):
            return "liturgy" if "liturgy" in self.corpora else "rishonim"
        return raw

    def get_corpus_meta(self) -> dict[str, tuple[str, int]]:
        ordered = sorted(self.corpora.values(), key=lambda c: c.order)
        return {c.corpus_id: (c.title_he, c.order) for c in ordered}

    def get_stream_labels_he(self) -> dict[str, str]:
        ordered = sorted(self.streams.items(), key=lambda kv: int(kv[1].get("order") or 99))
        return {sid: str(meta.get("label_he") or sid) for sid, meta in ordered}

    def get_stream_labels_en(self) -> dict[str, str]:
        ordered = sorted(self.streams.items(), key=lambda kv: int(kv[1].get("order") or 99))
        return {sid: str(meta.get("label_en") or sid) for sid, meta in ordered}

    def get_bucket_for_stream(self) -> dict[str, str]:
        return {sid: str(meta.get("bucket") or "B") for sid, meta in self.streams.items() if meta.get("bucket")}

    def get_court_labels_he(self) -> dict[str, str]:
        return {cid: str(meta.get("label_he") or cid) for cid, meta in self.courts.items()}

    def get_court_labels_en(self) -> dict[str, str]:
        return {cid: str(meta.get("label_en") or cid) for cid, meta in self.courts.items()}

    def get_external_ref_prefixes(self, *, include_all: bool = False) -> tuple[str, ...]:
        if include_all:
            return self._all_external_prefixes_sorted
        if self._ext_ref_prefixes:
            return self._ext_ref_prefixes
        return (
            "External:",
            "JewishBooks:",
            "Otzaria:",
            "Wikisource:",
            "Dicta:",
            "ChabadLibrary:",
            "Daat:",
            "BenYehuda:",
            "OpenSiddur:",
            "Tashma:",
            "HebrewBooks:",
            "Curated:",
        )

    def get_valid_providers(self, scope: str = "all") -> tuple[str, ...]:
        ordered = sorted(self.providers.values(), key=lambda p: p.precedence)
        if scope == "source_index":
            return tuple(p.provider_id for p in ordered if p.in_source_index_enum)
        if scope == "maamar_parallel":
            return tuple(p.provider_id for p in ordered if p.in_maamar_parallel_enum)
        if scope == "maamar_citation":
            return tuple(p.provider_id for p in ordered if p.in_maamar_citation_enum)
        return tuple(p.provider_id for p in ordered if p.provider_id != "unavailable")

    def get_provider_precedence(self) -> dict[str, int]:
        return {pid: p.precedence for pid, p in sorted(self.providers.items(), key=lambda kv: kv[1].precedence)}

    def get_provider_resolution_ranks(self) -> dict[str, int]:
        return {
            pid: p.external_resolution_rank
            for pid, p in sorted(self.providers.items(), key=lambda kv: kv[1].external_resolution_rank)
            if p.is_external
        }

    def get_provider_prefix_map(self) -> dict[str, str]:
        return {
            pid: pm.ref_prefix
            for pid, pm in sorted(self.providers.items(), key=lambda kv: kv[1].precedence)
            if pid != "unavailable"
        }

    def is_secondary_anthology_ref(self, ref: str) -> bool:
        """Return True when `ref` belongs to a medieval/modern midrashic anthology (e.g. Midrash Lekach Tov, Yalkut Shimoni, Otzar Midrashim)."""
        s = (ref or "").strip()
        if not s or self.is_external_ref(s):
            return False
        ent = self.lookup_sefaria(s)
        return bool(ent is not None and ent.is_secondary_anthology)

    def is_supercommentary_ref(self, ref: str) -> str | None:
        """Return `is_supercommentary_of` target corpus/work when `ref` is a registered supercommentary, else None."""
        s = (ref or "").strip()
        if not s or self.is_external_ref(s):
            return None
        ent = self.lookup_sefaria(s)
        return ent.is_supercommentary_of if ent is not None else None

    def is_external_ref(self, ref: str) -> bool:
        s = (ref or "").strip()
        if not s:
            return False
        s_low = s.lower()
        return any(s_low.startswith(pfx.lower()) for pfx in self._all_external_prefixes_sorted)

    def strip_external_ref_prefix(self, ref: str) -> str:
        s = (ref or "").strip()
        s_low = s.lower()
        for pfx in self._all_external_prefixes_sorted:
            if s_low.startswith(pfx.lower()):
                return s[len(pfx) :].strip()
        return s

    def extract_provider_from_ref(self, ref: str) -> str | None:
        s = (ref or "").strip().lower()
        for pfx in self._all_external_prefixes_sorted:
            if s.startswith(pfx.lower()):
                return self._provider_prefix_map.get(pfx.lower(), "otzaria")
        return None

    PROVIDER_ID_ALIASES: ClassVar[dict[str, str]] = {
        "dicta": "dicta_library",
        "wikisource": "wikisource_he",
        "external": "otzaria",
        "curated": "curated_print",
    }

    REF_PREFIX_PROVIDERS: tuple[tuple[str, str], ...] = (
        ("chabadlibrary:", "chabadlibrary"),
        ("jewishbooks:", "jewishbooks"),
        ("hebrewbooks:", "hebrewbooks"),
        ("wikisource:", "wikisource_he"),
        ("opensiddur:", "opensiddur"),
        ("alhatorah:", "alhatorah"),
        ("benyehuda:", "benyehuda"),
        ("external:", "otzaria"),
        ("otzaria:", "otzaria"),
        ("curated:", "curated_print"),
        ("tashma:", "tashma"),
        ("dicta:", "dicta_library"),
        ("daat:", "daat"),
    )

    PROVIDER_HOST_PATTERNS: tuple[tuple[str, str], ...] = (
        ("sefaria.org", "sefaria"),
        ("wikisource.org", "wikisource_he"),
        ("dicta.org.il", "dicta_library"),
        ("jewishbooks.org.il", "jewishbooks"),
        ("otzaria.org", "otzaria"),
        ("tashma.jewishoffice.co.il", "tashma"),
        ("alhatorah.org", "alhatorah"),
        ("hebrewbooks.org", "hebrewbooks"),
        ("chabadlibrary.org", "chabadlibrary"),
        ("daat.ac.il", "daat"),
        ("benyehuda.org", "benyehuda"),
        ("opensiddur.org", "opensiddur"),
    )

    PROVIDER_GITHUB_PATH_PREFIXES: tuple[tuple[str, str], ...] = (
        ("/sivan22/otzaria", "otzaria"),
        ("/otzaria/otzaria-library", "otzaria"),
    )

    def normalize_provider_id(self, provider: str) -> str:
        raw = (provider or "").strip().lower()
        return self.PROVIDER_ID_ALIASES.get(raw, raw)

    def infer_source_provider_from_url(
        self,
        provider: str | None = None,
        url: str | None = None,
    ) -> str:
        """Resolve canonical `provider_id` from an explicit provider tag and/or external URL/ref via hostname matching.

        Matches `web/src/i18n/strings.ts:inferSourceProviderFromUrl` 1-to-1 across all 14 providers.
        """
        explicit = self.normalize_provider_id(provider or "")
        if explicit and explicit not in ("sefaria", "unavailable"):
            return explicit
        u = (url or "").strip().lower()
        if u:
            for pfx, pid in self.REF_PREFIX_PROVIDERS:
                if u.startswith(pfx):
                    return pid
            if u.startswith(("http://", "https://")):
                parsed = urllib.parse.urlparse(u)
                host = (parsed.hostname or "").lower()
                path_low = (parsed.path or "").lower()
                for dom, pid in self.PROVIDER_HOST_PATTERNS:
                    if host == dom or host.endswith(f".{dom}"):
                        return pid
                if host in ("github.com", "raw.githubusercontent.com"):
                    for gh_pfx, gh_pid in self.PROVIDER_GITHUB_PATH_PREFIXES:
                        if gh_pfx in path_low:
                            return gh_pid
                if "tashma" in host:
                    return "tashma"
                if "otzaria" in host:
                    return "otzaria"
            else:
                for dom, pid in self.PROVIDER_HOST_PATTERNS:
                    if dom in u:
                        return pid
                for gh_pfx, gh_pid in self.PROVIDER_GITHUB_PATH_PREFIXES:
                    if gh_pfx.lstrip("/") in u:
                        return gh_pid
                if u.startswith("otzaria/"):
                    return "otzaria"
        return explicit or "sefaria"

    def get_non_classical_blacklist(self) -> tuple[str, ...]:
        return self.non_classical_blacklist

    def is_non_classical_text(self, title_or_ref: str) -> bool:
        low = (title_or_ref or "").strip().lower()
        if not low:
            return False
        for pat in self.non_classical_blacklist:
            if pat == "orot":
                if _OROT_BOUNDARY_RE.search(low):
                    return True
            elif pat in low:
                return True
        return False

    def get_generic_author_placeholders(self) -> frozenset[str]:
        return self.homonym_guards.generic_author_placeholders

    def check_external_homonym_guard(self, work_he: str, ref_title: str = "") -> tuple[str, WorkEntry | None]:
        raw = f"{work_he or ''} {ref_title or ''}".strip()
        if not raw:
            return ("ok", None)
        for sub in self.homonym_guards.reject_external_substrings:
            if sub in raw:
                return ("reject", None)
        for tokens, wid in self.homonym_guards.conditional_redirects:
            if tokens and all(tok in raw for tok in tokens):
                return ("redirect", self.by_id.get(wid))
        return ("ok", None)

    def is_oral_family_work(self, work_he: str) -> bool:
        s = (work_he or "").strip()
        if not s:
            return False
        if s in self.homonym_guards.oral_family_works:
            return True
        return any(s.startswith(w) or w in s for w in self.homonym_guards.oral_family_works)

    def _is_active_classical_work(self, w: WorkEntry) -> bool:
        if w.is_post_1926_or_copyrighted():
            return False
        if self.is_non_classical_text(w.sefer_en) or self.is_non_classical_text(w.sefer_he):
            return False
        return True

    def is_active_classical_work(self, w: WorkEntry) -> bool:
        return self._is_active_classical_work(w)

    @staticmethod
    def _clean_structural_book_fields(row: Mapping[str, Any]) -> tuple[str, str, str, int]:
        key = str(row["key"]).strip()
        raw_slug = row.get("slug")
        slug_str = str(raw_slug).strip() if raw_slug is not None else ""
        if not slug_str or slug_str.lower() in ("none", "null"):
            slug_str = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") or "source"
        raw_he = row["he"]
        if isinstance(raw_he, (list, tuple)):
            he_str = str(raw_he[0]).strip() if raw_he else key
            ord_fallback = (
                int(raw_he[1])
                if len(raw_he) > 1 and isinstance(raw_he[1], int) and not isinstance(raw_he[1], bool)
                else 0
            )
        else:
            he_str = str(raw_he).strip()
            ord_fallback = 0
        raw_order = row.get("order")
        order = int(raw_order) if raw_order is not None and not isinstance(raw_order, bool) else ord_fallback
        return key, slug_str, he_str, order

    def get_book_order_meta(self) -> dict[str, tuple[str, str, str, int]]:
        out: dict[str, tuple[str, str, str, int]] = {}
        for row in self.structural_books.get("tanach_books", ()):
            key, slug_s, he_s, order_i = self._clean_structural_book_fields(row)
            out[key] = ("tanach", slug_s, he_s, order_i)
        for row in self.structural_books.get("bavli_tractates", ()):
            key, slug_s, he_s, order_i = self._clean_structural_book_fields(row)
            out[key] = ("bavli", slug_s, he_s, order_i)
        for row in self.structural_books.get("compound_commentators", ()):
            key, slug_s, he_s, order_i = self._clean_structural_book_fields(row)
            out[key] = (
                str(row["corpus_id"]),
                slug_s,
                he_s,
                order_i,
            )
        for w in self.works:
            if w.corpus_id in ("tanach", "bavli") or w.is_umbrella or not self._is_active_classical_work(w):
                continue
            for pref in w.sefaria_prefixes:
                if pref in _SHORT_CHRONOLOGY_ONLY_PREFIXES:
                    continue
                if pref not in out:
                    out[pref] = (w.corpus_id, w.book_slug, w.sefer_he, w.canonical_order)
        return out

    def get_canonical_book_order(self) -> dict[str, tuple[str, str, int]]:
        return {k: (corp, he, order) for k, (corp, _slug, he, order) in self.get_book_order_meta().items()}

    def get_external_he_book_meta(self) -> list[tuple[str, tuple[str, str, str, int]]]:
        pairs: dict[str, tuple[str, str, str, int]] = {}
        for w in self.works:
            if w.is_umbrella or not self._is_active_classical_work(w):
                continue
            meta = (w.corpus_id, w.book_slug, w.sefer_he, w.canonical_order)
            for al in w.external_work_he_aliases:
                if al and al not in pairs:
                    pairs[al] = meta
        return sorted(pairs.items(), key=lambda kv: len(kv[0]), reverse=True)

    def get_stream_prefix_rules(self) -> list[tuple[str, str, str, str, str]]:
        rules: list[tuple[str, str, str, str, str]] = []
        seen_prefs: set[str] = set()
        for pref, w in self._sorted_sefaria_prefixes:
            if pref in _SHORT_CHRONOLOGY_ONLY_PREFIXES or w.is_umbrella or not self._is_active_classical_work(w):
                continue
            if pref in seen_prefs:
                continue
            seen_prefs.add(pref)
            rules.append((pref, w.intellectual_stream, w.sefer_he, w.author_he, w.category))
        return rules

    def get_chassidic_maharal_catalog(self) -> dict[str, tuple[str, str, str, str]]:
        cat: dict[str, tuple[str, str, str, str]] = {}
        for w in self.works:
            if not w.include_in_chassidic_catalog or not self._is_active_classical_work(w):
                continue
            stream_lbl = self.stream_labels_he.get(w.intellectual_stream, w.intellectual_stream)
            val = (w.sefer_he, w.author_he, w.intellectual_stream, stream_lbl)
            for pref in w.sefaria_prefixes:
                if pref in _SHORT_CHRONOLOGY_ONLY_PREFIXES:
                    continue
                clean_pref = pref.rstrip(",").strip()
                if clean_pref and clean_pref not in cat:
                    cat[clean_pref] = val
        return cat

    def get_book_meta(self) -> dict[str, tuple[str, str, str, str, str]]:
        stream_by_cat = self.get_chassidic_maharal_catalog()
        meta: dict[str, tuple[str, str, str, str, str]] = {}
        pref_to_work: dict[str, WorkEntry] = {}
        for w in self.works:
            if w.include_in_chassidic_catalog and self._is_active_classical_work(w):
                for p in w.sefaria_prefixes:
                    cp = p.rstrip(",").strip()
                    if cp:
                        pref_to_work.setdefault(cp, w)
        for prefix, (sefer_he, author_he, stream, stream_lbl) in stream_by_cat.items():
            w_match = pref_to_work.get(prefix)
            cat_val = w_match.corpus_id if w_match else ("maharal" if stream == "maharal" else "chassidus_acharonim")
            meta[prefix] = (sefer_he, author_he, cat_val, stream, stream_lbl)
        for wid, key_pref in (("zohar", "Zohar"), ("ramban", "Ramban"), ("or_hachaim", "Or HaChaim")):
            w = self.by_id.get(wid)
            if w and key_pref not in meta:
                stream_lbl = self.stream_labels_he.get(w.intellectual_stream, w.intellectual_stream)
                meta[key_pref] = (w.sefer_he, w.author_he, w.corpus_id, w.intellectual_stream, stream_lbl)
        return meta

    def get_chronology_prefix_overrides(self) -> list[tuple[str, int, int | None]]:
        rows: dict[str, tuple[int, int | None]] = {}
        for pref, w in self._sorted_sefaria_prefixes:
            if w.is_umbrella or w.chronology_tier is None:
                continue
            if pref not in rows:
                rows[pref] = (w.chronology_tier, w.effective_era_year())
        ordered = sorted(rows.items(), key=lambda kv: (-len(kv[0]), kv[0]))
        return [(p, t, d) for p, (t, d) in ordered]

    def get_known_work_metadata(self) -> dict[str, tuple[str, str]]:
        meta: dict[str, tuple[str, str]] = dict(self.homonym_guards.generic_work_metadata)
        for w in self.works:
            if w.is_umbrella:
                continue
            val = (w.oral_tradition_author_he or w.author_he, w.display_ref_en_base or w.sefer_en or w.work_id)
            if w.sefer_he and w.sefer_he not in meta:
                meta[w.sefer_he] = val
            for al in w.external_work_he_aliases:
                if al and al not in meta:
                    meta[al] = val
        return meta

    def get_authority_cue_seeds(self) -> dict[str, tuple[str, list[str], list[str]]]:
        seeds: dict[str, tuple[str, list[str], list[str]]] = {}
        for w in self.works:
            if not w.authority_cue_id or not self._is_active_classical_work(w):
                continue
            cid = w.authority_cue_id
            aliases = list(dict.fromkeys([*w.external_work_he_aliases, *w.aliases_he]))
            prefs = list(w.authority_cue_prefixes)
            if cid in seeds:
                prev_cat, prev_al, prev_prefs = seeds[cid]
                merged_al = list(dict.fromkeys([*prev_al, *aliases]))
                merged_pr = list(dict.fromkeys([*prev_prefs, *prefs]))
                seeds[cid] = (prev_cat, merged_al, merged_pr)
            else:
                seeds[cid] = (w.category, aliases, prefs)
        return seeds

    def get_work_acronym_set(self) -> set[str]:
        return set(self.work_abbreviations.keys())

    def get_halachic_work_ids(self) -> set[str]:
        return {w.work_id for w in self.works if w.is_halachic or w.register == "halachic"}

    def get_multi_volume_work_keys(self) -> set[str]:
        keys: set[str] = set()
        for w in self.works:
            if w.is_multi_volume:
                keys.add(w.work_id)
                keys.update(p.rstrip(" ,:") for p in w.sefaria_prefixes)
        return keys

    # ------------------------------------------------------------------
    # Web projection & synchronization
    # ------------------------------------------------------------------

    def export_web_taxonomy(self) -> dict[str, Any]:
        corpora_ordered = sorted(self.corpora.values(), key=lambda c: c.order)
        streams_ordered = sorted(self.streams.items(), key=lambda kv: int(kv[1].get("order") or 99))
        providers_ordered = sorted(self.providers.values(), key=lambda p: p.precedence)
        author_labels_en: dict[str, str] = {}
        for a in self.authors.values():
            author_labels_en[a.canonical_he] = a.canonical_en
            for al in a.aliases_he:
                author_labels_en.setdefault(al, a.canonical_en)
        return {
            "corpora": {
                c.corpus_id: {
                    "citation_category": c.citation_category,
                    "title_he": c.title_he,
                    "title_en": c.title_en,
                    "category_he": c.category_he,
                    "category_en": c.category_en,
                    "order": c.order,
                }
                for c in corpora_ordered
            },
            "corpus_labels_he": {c.corpus_id: c.title_he for c in corpora_ordered},
            "corpus_labels_en": {c.corpus_id: c.title_en for c in corpora_ordered if c.corpus_id != "shem_mishmuel"},
            "category_labels": {
                c.citation_category: {"he": c.category_he, "en": c.category_en}
                for c in corpora_ordered
                if c.corpus_id != "shem_mishmuel"
            },
            "streams": {sid: meta for sid, meta in streams_ordered},
            "stream_labels_he": {sid: str(meta.get("label_he") or sid) for sid, meta in streams_ordered},
            "stream_labels_en": {sid: str(meta.get("label_en") or sid) for sid, meta in streams_ordered},
            "courts": dict(self.courts),
            "court_labels_he": self.get_court_labels_he(),
            "court_labels_en": self.get_court_labels_en(),
            "providers": {
                p.provider_id: {
                    "ref_prefix": p.ref_prefix,
                    "label_he": p.label_he,
                    "label_en": p.label_en,
                    "precedence": p.precedence,
                }
                for p in providers_ordered
            },
            "provider_labels": {p.provider_id: {"he": p.label_he, "en": p.label_en} for p in providers_ordered},
            "author_labels_en": author_labels_en,
            "external_ref_prefixes": list(self.get_external_ref_prefixes()),
            "provider_id_aliases": dict(self.PROVIDER_ID_ALIASES),
            "ref_prefix_providers": [[k, v] for k, v in self.REF_PREFIX_PROVIDERS],
            "provider_host_patterns": [[k, v] for k, v in self.PROVIDER_HOST_PATTERNS],
            "provider_github_path_prefixes": [[k, v] for k, v in self.PROVIDER_GITHUB_PATH_PREFIXES],
        }

    def export_web_sefer_aliases(self) -> list[dict[str, Any]]:
        featured = [w for w in self.works if w.in_web_sefer_aliases]
        featured.sort(
            key=lambda w: (w.web_sefer_order if w.web_sefer_order is not None else 9999, w.canonical_order, w.work_id)
        )
        out: list[dict[str, Any]] = []
        for w in featured:
            aliases = list(w.web_aliases) if w.web_aliases else list(dict.fromkeys([*w.aliases_he, *w.aliases_en]))
            out.append(
                {
                    "work_key": w.work_id,
                    "canonical_he": w.web_canonical_he or w.sefer_he,
                    "corpus_id": w.corpus_id,
                    "book_slug": w.book_slug,
                    "order": w.canonical_order,
                    "aliases": aliases,
                }
            )
        return out

    def sync_web_lexicon(
        self,
        lexicon_path: Path | os.PathLike[str] | None = None,
        *,
        check_only: bool = False,
    ) -> bool:
        target = Path(lexicon_path) if lexicon_path is not None else DEFAULT_WEB_LEXICON_PATH
        raw_text = target.read_text(encoding="utf-8")
        dup_keys: list[str] = []

        def _detect_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            d: dict[str, Any] = {}
            for k, v in pairs:
                if k in d:
                    dup_keys.append(k)
                d[k] = v
            return d

        lex = json.loads(raw_text, object_pairs_hook=_detect_dups)
        piot = dict(lex.get("piotrkow_contractions") or {})
        piot.setdefault("ברי'", "בריה")
        piot.setdefault("דכתי'", "דכתיב")
        lex["piotrkow_contractions"] = piot
        search_abbr = dict(lex.get("search_abbreviations") or {})
        if search_abbr.get('מהר"י') == "רבי יעקב":
            search_abbr['מהר"י'] = "מורנו הרב יצחק"
        lex["search_abbreviations"] = search_abbr
        lex["proclitics"] = {
            "single": sorted(SINGLE_PROCLITICS),
            "double": sorted(DOUBLE_PROCLITICS),
            "triple": sorted(TRIPLE_PROCLITICS),
        }
        lex["taxonomy"] = self.export_web_taxonomy()
        lex["sefer_aliases"] = self.export_web_sefer_aliases()

        expected_text = json.dumps(lex, ensure_ascii=False, indent=2)
        if check_only:
            return not dup_keys and raw_text.rstrip("\n") == expected_text
        if raw_text.rstrip("\n") != expected_text or dup_keys:
            atomic_write_json(target, lex, indent=2)
        return True

    # ------------------------------------------------------------------
    # Reference lookup methods
    # ------------------------------------------------------------------

    def lookup_sefaria(self, sefaria_ref: str, book_he: str = "") -> WorkEntry | None:
        # Preserve trailing spaces on prefixes like "Rashi on " so partial index names match.
        sref = (sefaria_ref or "").lstrip()
        if sref:
            for pref, ent in self._prefixes_by_char.get(sref[0], ()):
                if _is_boundary_match(sref, pref):
                    return ent
        if book_he:
            if book_he in self._book_he_cache:
                return self._book_he_cache[book_he]
            nk = _norm_title_key(book_he)
            matched: WorkEntry | None = None
            for al, ent in self._sorted_he_aliases:
                if _alias_in_title(al, nk):
                    matched = ent
                    break
            if matched is None and nk:
                nk_sk = skeleton_vav_yod(nk)
                if nk_sk:
                    for al_sk, ent in self._sorted_he_alias_skels:
                        if _alias_in_title(al_sk, nk_sk):
                            matched = ent
                            break
            self._book_he_cache[book_he] = matched
            return matched
        return None

    def lookup_external(
        self,
        provider: str,
        ref_key: str = "",
        work_he: str = "",
        repo_path: str = "",
    ) -> WorkEntry | None:
        prov_l = self.normalize_provider_id(provider)
        rp = (repo_path or "").strip()
        if rp and (prov_l, rp) in self._by_repo_path:
            return self._by_repo_path[(prov_l, rp)]

        rk_clean = (ref_key or "").strip()
        if ":" in rk_clean and "#" in rk_clean:
            rk_title = rk_clean.split(":", 1)[1].rsplit("#", 1)[0].strip()
        elif ":" in rk_clean:
            rk_title = rk_clean.split(":", 1)[1].strip()
        else:
            rk_title = rk_clean

        if prov_l == "sefaria" and rk_title:
            idx_base = rk_title.split(",", 1)[0].strip().lower()
            if (prov_l, idx_base) in self._by_sef_index:
                return self._by_sef_index[(prov_l, idx_base)]
            ent = self.lookup_sefaria(rk_title, work_he)
            if ent is not None:
                return ent

        guard_status, guard_ent = self.check_external_homonym_guard(work_he, rk_title)
        if guard_status == "reject":
            return None
        if guard_status == "redirect" and guard_ent is not None:
            return guard_ent

        nk_work = _norm_title_key(work_he or rk_title)
        if nk_work:
            for al, ent in self._sorted_he_aliases:
                if _alias_in_title(al, nk_work):
                    return ent
            nk_sk = skeleton_vav_yod(nk_work)
            if nk_sk:
                for al_sk, ent in self._sorted_he_alias_skels:
                    if _alias_in_title(al_sk, nk_sk):
                        return ent
        return None

    def lookup_any(
        self,
        source_table: str,
        ref_key: str,
        work_he: str = "",
        repo_path: str = "",
    ) -> WorkEntry | None:
        if source_table == "shem_mishmuel_corpus":
            return self.by_id.get("shem_mishmuel")
        if source_table == "external_segments":
            prov = self.extract_provider_from_ref(ref_key) or "otzaria"
            if prov == "otzaria" and ":" in (ref_key or ""):
                pfx = ref_key.split(":", 1)[0].strip().lower()
                prov = self.normalize_provider_id(pfx)
            return self.lookup_external(prov, ref_key, work_he=work_he, repo_path=repo_path)
        return self.lookup_sefaria(ref_key, book_he=work_he)

    def get_court_id(
        self,
        source_table: str,
        ref_key: str,
        work_he: str = "",
        repo_path: str = "",
    ) -> str | None:
        ent = self.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
        return ent.court_id if ent else None

    def get_register(
        self,
        source_table: str,
        ref_key: str,
        work_he: str = "",
        category: str = "",
        repo_path: str = "",
    ) -> str:
        ent = self.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
        if ent:
            return ent.register
        cat_l = (category or "").lower()
        if any(k in cat_l for k in ("bavli", "yerushalmi", "talmud", "zohar")):
            return "aramaic"
        if any(k in cat_l for k in ("halakh", "halach")):
            return "halachic"
        return "he"

    def get_reliability(
        self,
        source_table: str,
        ref_key: str,
        work_he: str = "",
        repo_path: str = "",
    ) -> str:
        ent = self.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
        return ent.reliability if ent else "primary"

    def is_post_1926_or_copyrighted(
        self,
        ref_key: str,
        work_he: str = "",
        *,
        source_table: str = "segments",
        repo_path: str = "",
        cutoff_year: int = 1926,
    ) -> bool:
        ent = self.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
        if ent is None:
            return False
        return ent.is_post_1926_or_copyrighted(cutoff_year=cutoff_year)

    def is_circular(
        self,
        ref_key: str,
        work_he: str = "",
        *,
        source_table: str = "segments",
        repo_path: str = "",
    ) -> bool:
        ent = self.lookup_any(source_table, ref_key, work_he=work_he, repo_path=repo_path)
        return ent.is_circular() if ent else False

    def iter_otzaria_targets(self) -> list[tuple[WorkEntry, str]]:
        out: list[tuple[WorkEntry, str]] = []
        for w in self.works:
            if w.is_circular() or w.is_post_1926_or_copyrighted():
                continue
            for prov, _sidx, rpath in w.provider_bindings:
                if prov == "otzaria" and rpath:
                    out.append((w, rpath))
        return out

    def detect_ambiguous_work_names(self, *, sqlite_cur: Any) -> dict[str, list[dict[str, Any]]]:
        """Automatically detect every Hebrew/English work title shared by >= 2 distinct works/authors."""
        cache_key: tuple[int, str, int] | None = None
        if sqlite_cur is not None:
            db_file = next(
                (
                    str(row[2] or "")
                    for row in sqlite_cur.execute("PRAGMA database_list").fetchall()
                    if row[1] == "main"
                ),
                "",
            )
            if db_file:
                epoch = get_sqlite_corpus_epoch(sqlite_cur.connection)
                cache_key = (id(self), str(Path(db_file).resolve()), epoch)
                if cache_key in _AMBIGUOUS_TITLE_CACHE:
                    return _AMBIGUOUS_TITLE_CACHE[cache_key]

        by_norm: dict[str, dict[str, dict[str, Any]]] = {}

        def _reg_cand(raw_title: str, ident: str, display_he: str, era_year: int | None, cat: str, stream: str) -> None:
            nk = _norm_title_key(raw_title)
            if not nk or len(nk) < 3:
                return
            by_norm.setdefault(nk, {})[ident] = {
                "work_id": ident,
                "sefer_he": display_he or raw_title,
                "era_year": era_year,
                "category": cat,
                "stream": stream,
            }

        for w in self.works:
            if w.is_umbrella:
                continue
            yr = w.author_death_year if w.author_death_year is not None else w.published_year
            for title in (w.sefer_he, *w.aliases_he, *w.external_work_he_aliases):
                base = re.sub(r"\s*\([^)]*\)\s*", " ", str(title or "")).strip()
                _reg_cand(base, w.work_id, w.sefer_he, yr, w.category, w.intellectual_stream)

        sqlite_ok = True
        if sqlite_cur is not None:
            try:
                rows = sqlite_cur.execute(
                    "SELECT DISTINCT book_he, author_he, category, MIN(era_year) FROM segments WHERE book_he != '' GROUP BY book_he, author_he"
                ).fetchall()
                for bk_he, auth_he, cat, min_yr in rows:
                    base = re.sub(r"\s*\([^)]*\)\s*", " ", str(bk_he or "")).strip()
                    ident = f"sql::{base}::{auth_he or ''}"
                    nk = _norm_title_key(base)
                    existing = by_norm.get(nk, {})
                    # Only treat as a separate SQLite author if no registry work shares the same author/era
                    same_era = any(
                        e.get("era_year") is not None
                        and min_yr is not None
                        and abs(int(e["era_year"]) - int(min_yr)) <= 40
                        for e in existing.values()
                    )
                    if not same_era:
                        _reg_cand(base, ident, str(bk_he), min_yr, str(cat or ""), "")
            except sqlite3.Error as exc:
                sqlite_ok = False
                if "no such table" in str(exc).lower():
                    log.debug("SQLite ambiguous-title scan skipped: %s", exc)
                else:
                    log.warning("SQLite ambiguous-title scan failed (skipping cache write): %s", exc)

        res = {k: list(v.values()) for k, v in sorted(by_norm.items()) if len(v) >= 2}
        if cache_key is not None and sqlite_ok:
            if len(_AMBIGUOUS_TITLE_CACHE) > 64:
                _AMBIGUOUS_TITLE_CACHE.clear()
            _AMBIGUOUS_TITLE_CACHE[cache_key] = res
        return res

    def disambiguate_ambiguous_work(
        self,
        title_or_ref: str,
        surrounding_window_he: str,
        *,
        store: Any,
        sqlite_cur: Any,
    ) -> dict[str, Any]:
        """Verify whether `title_or_ref` matches the author/era cues in `surrounding_window_he`."""
        sref = (title_or_ref or "").strip()
        win = (surrounding_window_he or "").strip()
        win_nq = norm_quotes(win)
        ent = self.lookup_sefaria(sref) if sref else None
        amb_map = self.detect_ambiguous_work_names(sqlite_cur=sqlite_cur)

        # Tokenize window once into cleaned contiguous 1..4-word slices paired with preceding token
        win_toks = [tok for raw in win_nq.split() if (tok := raw.strip(".,;:?!()[]"))]
        n_toks = len(win_toks)
        win_slices: list[tuple[int, str]] = [
            (idx, " ".join(win_toks[idx : idx + wlen]))
            for idx in range(n_toks)
            for wlen in (1, 2, 3, 4)
            if idx + wlen <= n_toks
        ]

        def _cues_in_window(cues: frozenset[str] | list[str] | tuple[str, ...], *, reject_narrative_al: bool) -> bool:
            cue_set = (
                cues
                if isinstance(cues, frozenset)
                else frozenset(cq for c in cues if len(cq := norm_quotes(c or "").strip()) >= 3)
            )
            if not cue_set:
                return False
            for idx, sl in win_slices:
                if strip_proclitic_prefix(sl, cue_set) is not None:
                    if reject_narrative_al and idx > 0 and win_toks[idx - 1] == "על":
                        continue
                    return True
            return False

        norm_title = _norm_title_key(ent.sefer_he if ent is not None else sref)
        is_ambig = norm_title in amb_map or any(k in norm_title for k in amb_map)
        if ent is None:
            return {
                "is_ambiguous": is_ambig,
                "compatible": True,
                "preferred_work_id": None,
                "reason": "ok",
            }

        # Self-match fast path: when the citation's own work or author is explicitly named, allow it
        own_cues: list[str] = [ent.sefer_he, *ent.aliases_he, *ent.external_work_he_aliases]
        for abbr, meta in self.work_abbreviations.items():
            if isinstance(meta, Mapping) and (
                meta.get("work_id") == ent.work_id or (bool(ent.author_id) and meta.get("author_id") == ent.author_id)
            ):
                own_cues.append(abbr)
        if ent.author_id in self.authors:
            own_au = self.authors[ent.author_id]
            own_cues.extend([own_au.canonical_he, *own_au.aliases_he, *own_au.abbreviations_he])
        if _cues_in_window(own_cues, reject_narrative_al=False):
            return {
                "is_ambiguous": is_ambig,
                "compatible": True,
                "preferred_work_id": ent.work_id,
                "reason": "ok",
            }

        ent_tier = (
            ent.chronology_tier
            if ent.chronology_tier is not None
            else (self.corpora[ent.corpus_id].default_chronology_tier if ent.corpus_id in self.corpora else 6)
        )
        reject_narr_al = ent_tier <= 2

        from .adaptive_patterns import load_effective_pattern_set_from_disk as _load_ari_guards

        _amora_pre = _load_ari_guards("amora_ari_pre_cues_he")
        _has_unambig_ari = any(k in win_nq for k in ('אריז"ל', 'האר"י', 'האריז"ל', "כתבי הארי"))
        _is_amora_ari = False
        if not _has_unambig_ari and _amora_pre:
            for _i_t, _wt in enumerate(win_toks):
                if _wt == 'אר"י' and _i_t > 0:
                    _prev_wt = win_toks[_i_t - 1]
                    if (
                        _prev_wt in _amora_pre
                        or _prev_wt.endswith("'")
                        or strip_proclitic_prefix(_prev_wt, _amora_pre) is not None
                    ):
                        _is_amora_ari = True
                        break

        # Single-pass O(slices) author/era cue lookup across all pre-indexed registry authors
        cue_max_year: int | None = None
        cue_id = ""
        cue_stream = ""
        best_hit: tuple[int, str, int] | None = None
        if self._all_author_cue_set:
            for idx, sl in win_slices:
                if reject_narr_al and idx > 0 and win_toks[idx - 1] == "על":
                    continue
                m_cue = strip_proclitic_prefix(sl, self._all_author_cue_set)
                if m_cue is not None:
                    if _is_amora_ari and m_cue[1] == 'אר"י':
                        continue
                    cand_au = self._cue_to_ranked_author.get(m_cue[1])
                    if cand_au is not None and (best_hit is None or cand_au[0] < best_hit[0]):
                        best_hit = cand_au
                        if best_hit[0] == 0:
                            break
        if best_hit is not None:
            _, cue_id, cue_max_year = best_hit
        if not _is_amora_ari and _cues_in_window(self._ari_cue_set, reject_narrative_al=False):
            cue_max_year = 1620
            cue_id = "vital_ari"
            cue_stream = "kabbalah_rishonim"

        # Consult adaptive homonymous_title_priors first
        if store is not None and cue_id and norm_title:
            prior = store.get_homonymous_title_prior(norm_title, cue_id)
            if isinstance(prior, dict):
                blocked = set(prior.get("blocked_work_ids") or [])
                pref_id = str(prior.get("preferred_work_id") or "")
                if ent is not None and ent.work_id in blocked:
                    return {
                        "is_ambiguous": True,
                        "compatible": False,
                        "preferred_work_id": pref_id or None,
                        "reason": f"homonymous_prior_blocked:{cue_id}",
                    }

        if ent is not None and cue_max_year is not None:
            ent_yr = ent.author_death_year if ent.author_death_year is not None else ent.published_year
            if ent_yr is not None and ent_yr > cue_max_year + 30:
                cands = amb_map.get(norm_title, [])
                earlier = [
                    c for c in cands if c.get("era_year") is not None and int(c["era_year"]) <= cue_max_year + 30
                ]
                pref = earlier[0]["work_id"] if earlier else None
                return {
                    "is_ambiguous": True,
                    "compatible": False,
                    "preferred_work_id": pref,
                    "reason": f"era_mismatch:{ent.work_id}({ent_yr})>{cue_id}({cue_max_year})",
                }
            if cue_stream and ent.intellectual_stream != cue_stream and is_ambig:
                return {
                    "is_ambiguous": True,
                    "compatible": False,
                    "preferred_work_id": None,
                    "reason": f"stream_mismatch:{ent.intellectual_stream}!={cue_stream}",
                }

        return {
            "is_ambiguous": is_ambig,
            "compatible": True,
            "preferred_work_id": ent.work_id if ent is not None else None,
            "reason": "ok",
        }


def load_works_registry(path: str | os.PathLike[str] | None = None) -> WorksRegistry:
    p = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
    if not p.exists():
        return WorksRegistry({"streams": {}, "courts": {}, "works": []})
    return WorksRegistry(json.loads(p.read_text(encoding="utf-8")))


@lru_cache(maxsize=4)
def _cached_registry(resolved_path: str) -> WorksRegistry:
    return load_works_registry(resolved_path)


_DEFAULT_REGISTRY: WorksRegistry | None = None


def clear_works_registry_cache() -> None:
    global _DEFAULT_REGISTRY
    _DEFAULT_REGISTRY = None
    _cached_registry.cache_clear()


def get_works_registry(path: str | os.PathLike[str] | None = None) -> WorksRegistry:
    global _DEFAULT_REGISTRY
    if path is None:
        if _DEFAULT_REGISTRY is None:
            _DEFAULT_REGISTRY = load_works_registry(DEFAULT_REGISTRY_PATH)
        return _DEFAULT_REGISTRY
    p = str(Path(path).resolve())
    return _cached_registry(p)


COURT_LABELS_HE: dict[str, str] = get_works_registry().get_court_labels_he()
COURT_LABELS_EN: dict[str, str] = get_works_registry().get_court_labels_en()


def infer_source_provider_from_url(provider: str | None = None, url: str | None = None) -> str:
    """Module-level convenience wrapper for `WorksRegistry.infer_source_provider_from_url`."""
    return get_works_registry().infer_source_provider_from_url(provider, url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Canonical Works Registry CLI")
    parser.add_argument(
        "--sync-web", action="store_true", help="Project taxonomy and sefer_aliases into web/matching-lexicon.json"
    )
    parser.add_argument(
        "--check-web", action="store_true", help="Verify web/matching-lexicon.json matches registry projection"
    )
    parser.add_argument("--lexicon", type=Path, default=DEFAULT_WEB_LEXICON_PATH)
    args = parser.parse_args(argv)
    reg = get_works_registry()
    if args.check_web:
        ok = reg.sync_web_lexicon(args.lexicon, check_only=True)
        print("web/matching-lexicon.json is in sync." if ok else "web/matching-lexicon.json is OUT OF SYNC.")
        return 0 if ok else 1
    if args.sync_web:
        reg.sync_web_lexicon(args.lexicon, check_only=False)
        print(f"Synced {args.lexicon} from {DEFAULT_REGISTRY_PATH}.")
        return 0
    print(
        f"WorksRegistry v{reg.schema_version}: {len(reg.works)} works, {len(reg.authors)} authors, {len(reg.providers)} providers."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
