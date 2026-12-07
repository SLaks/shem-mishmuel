"""Canonical Works Registry loader (`local_db/works_registry.json`).

Pure Python stdlib. Single source of truth binding Sefaria reference prefixes and exact
external provider paths/work names to:
  - 10 top-level `intellectual_stream` enums (including `mussar_machshavah`)
  - 11 Chassidic `court_id` lineages (`sochatchov`, `kotzk`, `peshischa`, `gur`, `izbica`,
    `radzin`, `lublin_kozhnitz`, `besht_maggid`, `chabad`, `breslov`, `galicia_hungary`)
  - Chronology (`author_death_year`, `published_year`), `license_class`,
    `reliability` (`primary` | `oral_tradition` | `circular`), and `register` (`he` | `aramaic` | `halachic`).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .hebrew_norm import norm_quotes, skeleton_vav_yod
from .hebrew_text import strip_diacritics

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY_PATH = ROOT / "local_db" / "works_registry.json"

COURT_LABELS_HE: dict[str, str] = {
    "sochatchov": "סוכטשוב",
    "kotzk": "קוצק",
    "peshischa": "פשיסחא",
    "gur": "גור",
    "izbica": "איזביצא",
    "radzin": "ראדזין",
    "lublin_kozhnitz": "לובלין וקוזניץ",
    "besht_maggid": "הבעש״ט והמגיד",
    "chabad": "חב״ד",
    "breslov": "ברסלב",
    "galicia_hungary": "גליציה והונגריה",
}

COURT_LABELS_EN: dict[str, str] = {
    "sochatchov": "Sochatchov",
    "kotzk": "Kotzk",
    "peshischa": "Peshischa",
    "gur": "Gur",
    "izbica": "Izbica",
    "radzin": "Radzin",
    "lublin_kozhnitz": "Lublin & Kozhnitz",
    "besht_maggid": "Besht & Maggid",
    "chabad": "Chabad",
    "breslov": "Breslov",
    "galicia_hungary": "Galicia & Hungary",
}

_PUNCT_NORM_RE = re.compile(r"[\"'״׳()\[\],.:;\-/\\#]+")


def _norm_title_key(text: str) -> str:
    s = strip_diacritics(norm_quotes(text or "")).replace('"', "").replace("'", "")
    s = _PUNCT_NORM_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _alias_in_title(alias_norm: str, title_norm: str) -> bool:
    if not alias_norm or not title_norm:
        return False
    if alias_norm == title_norm:
        return True
    if f" {alias_norm} " in f" {title_norm} ":
        return True
    return False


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

    def is_circular(self) -> bool:
        return self.reliability == "circular"


class WorksRegistry:
    """Indexed lookup wrapper over `local_db/works_registry.json`."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.schema_version: str = str(doc.get("schema_version") or "1.0.0")
        self.streams: dict[str, dict[str, Any]] = dict(doc.get("streams") or {})
        self.courts: dict[str, dict[str, Any]] = dict(doc.get("courts") or {})
        self.stream_labels_he: dict[str, str] = {
            sid: str(meta.get("label_he") or sid) for sid, meta in self.streams.items()
        }
        works_raw = doc.get("works") or []
        entries: list[WorkEntry] = []
        for w in works_raw:
            bindings: list[tuple[str, str, str]] = []
            for b in w.get("provider_bindings") or []:
                if isinstance(b, dict):
                    bindings.append((
                        str(b.get("provider") or "").strip().lower(),
                        str(b.get("sefaria_index") or "").strip(),
                        str(b.get("repo_path") or "").strip(),
                    ))
            entries.append(
                WorkEntry(
                    work_id=str(w["work_id"]),
                    sefer_he=str(w["sefer_he"]),
                    author_he=str(w.get("author_he") or ""),
                    intellectual_stream=str(w["intellectual_stream"]),
                    court_id=(str(w["court_id"]) if w.get("court_id") else None),
                    category=str(w.get("category") or "rishonim"),
                    author_death_year=(int(w["author_death_year"]) if w.get("author_death_year") is not None else None),
                    published_year=(int(w["published_year"]) if w.get("published_year") is not None else None),
                    license_class=str(w.get("license_class") or "public_domain"),
                    reliability=str(w.get("reliability") or "primary"),
                    register=str(w.get("register") or "he"),
                    sefaria_prefixes=tuple(str(p) for p in (w.get("sefaria_prefixes") or []) if p),
                    provider_bindings=tuple(bindings),
                    external_work_he_aliases=tuple(str(a) for a in (w.get("external_work_he_aliases") or []) if a),
                    min_words_embed=int(w.get("min_words_embed") or 20),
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
            for p in w.sefaria_prefixes:
                pref_pairs.append((p, w))
            for prov, s_idx, r_path in w.provider_bindings:
                if prov and r_path:
                    self._by_repo_path[(prov, r_path.strip())] = w
                if prov and s_idx:
                    self._by_sef_index[(prov, s_idx.lower())] = w
            for al in w.external_work_he_aliases:
                nk = _norm_title_key(al)
                if nk:
                    alias_pairs.append((nk, w))
                    sk = skeleton_vav_yod(nk)
                    if sk and len(sk) >= 4:
                        alias_skel_pairs.append((sk, w))

        pref_pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
        alias_pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
        alias_skel_pairs.sort(key=lambda kv: len(kv[0]), reverse=True)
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

    def lookup_sefaria(self, sefaria_ref: str, book_he: str = "") -> WorkEntry | None:
        sref = (sefaria_ref or "").strip()
        if sref:
            for pref, ent in self._prefixes_by_char.get(sref[0], ()):
                if sref.startswith(pref):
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
        prov_l = (provider or "").strip().lower()
        rp = (repo_path or "").strip()
        if rp and (prov_l, rp) in self._by_repo_path:
            return self._by_repo_path[(prov_l, rp)]

        # Check exact repo_path match by basename when ref_key carries prefix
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

        # Prevent homonyms when a specific exact alias exists for the work_he/rk_title
        nk_work = _norm_title_key(work_he or rk_title)
        if nk_work:
            # Explicit anti-homonym exclusion for Otzaria Siddur/Yehuda Halevi poems/Shut Pri HaAretz
            if "סידור תורת אמת" in (work_he or "") or "גן הבשמים" in (work_he or "") or "יהודה הלוי" in (work_he or ""):
                return None
            if "שולחן ערוך" in (work_he or "") and "באר הגולה" in (work_he or ""):
                return self.by_id.get("beer_hagolah_halacha")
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
            prov = "otzaria"
            if ":" in (ref_key or ""):
                pfx = ref_key.split(":", 1)[0].strip().lower()
                prov = {"dicta": "dicta_library", "wikisource": "wikisource_he"}.get(pfx, pfx)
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
