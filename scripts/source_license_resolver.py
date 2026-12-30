#!/usr/bin/env python3
"""
Authoritative Zero-Network Source License & Edition Resolver.

Resolves `source_license`, `source_license_url`, `source_version_title`, and
`source_version_url` for all available citations, parallels, `sources.json` loci,
and `manifest.json` provenance summaries across:
  - Sefaria (`local_db/sefaria_raw/` cited_refs, corpus, and tanach)
  - Hebrew Wikisource (`CC BY-SA 4.0 / Public Domain`)
  - Dicta Library (`CC BY-SA 4.0` + catalog edition metadata from `dicta_books.json`)
  - Otzaria Library (path-aware upstream attribution: Dicta / NLI / Wikisource / Sefaria / CC BY-NC-SA 4.0)
  - Curated Print / HebrewBooks / AlHaTorah overrides
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any

from smlib.io import atomic_write_json
from smlib.logging_utils import get_logger

log = get_logger("source_license_resolver")

ROOT = Path(__file__).resolve().parent.parent
LOCAL_DB = ROOT / "local_db"
SEFARIA_RAW_DIR = LOCAL_DB / "sefaria_raw"
_DEFAULT_SEFARIA_RAW_DIR = SEFARIA_RAW_DIR
TANACH_DIR = SEFARIA_RAW_DIR / "tanach"
_DEFAULT_TANACH_DIR = TANACH_DIR
LICENSE_CACHE_PATH = LOCAL_DB / "license_index_cache.json"
EXT_DIR = LOCAL_DB / "external_sources"
DICTA_CATALOG_PATH = EXT_DIR / "catalogs" / "dicta_books.json"
OTZARIA_DIR = EXT_DIR / "otzaria_texts"
DICTA_DIR = EXT_DIR / "dicta_texts"

HTTP_URL_RE = re.compile(r"^https?://\S+$")

LICENSE_URL_MAP: dict[str, str] = {
    "Public Domain": "https://creativecommons.org/publicdomain/mark/1.0/",
    "CC0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "CC-BY": "https://creativecommons.org/licenses/by/4.0/",
    "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "CC-BY-SA": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC BY-SA 4.0 / Public Domain": "https://creativecommons.org/licenses/by-sa/4.0/",
    "CC-BY-NC": "https://creativecommons.org/licenses/by-nc/4.0/",
    "CC BY-NC 4.0": "https://creativecommons.org/licenses/by-nc/4.0/",
    "CC-BY-NC-SA": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "CC BY-NC-SA 4.0": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "See Sefaria Source Edition": "https://www.sefaria.org/terms",
    "Sefaria Open License": "https://www.sefaria.org/terms",
    "Otzaria Open Library (Source Licenses / CC BY-NC-SA 4.0)": "https://github.com/Otzaria/otzaria-library",
    "JewishBooks Personal / Non-Commercial Study": "https://wiki.jewishbooks.org.il/mediawiki/wiki/%D7%90%D7%95%D7%A6%D7%A8:%D7%90%D7%95%D7%93%D7%95%D7%AA",
    "AlHaTorah / See Source Edition": "https://alhatorah.org/",
    "ChabadLibrary / Non-Commercial Study": "https://chabadlibrary.org.il/",
    "Daat Educational Library": "https://www.daat.ac.il/",
    "Public Domain (Project Ben-Yehuda)": "https://benyehuda.org/",
    "Open Siddur / CC BY-SA 4.0 / Public Domain": "https://opensiddur.org/",
    "Tashma Open Torah Library": "https://tashma.co.il/",
}

SEFARIA_BOOK_ALIASES: dict[str, str] = {
    "Bereishit Rabbah": "Bereshit Rabbah",
    "Eichah Rabbah": "Eikhah Rabbah",
    "Vayikra Rabbah": "Vayikra Rabbah",
    "Bamidbar Rabbah": "Bamidbar Rabbah",
    "Devarim Rabbah": "Devarim Rabbah",
    "Shemot Rabbah": "Shemot Rabbah",
    "Berachot": "Berakhot",
    "Pesachim": "Pesachim",
    "Shabbat": "Shabbat",
    "Tractate Soferim": "Masekhet Soferim",
}

TANACH_MASORAH_META: dict[str, str] = {
    "source_license": "CC-BY-SA",
    "source_license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "source_version_title": "Miqra according to the Masorah",
    "source_version_url": (
        "https://he.wikisource.org/wiki/"
        "%D7%9E%D7%A9%D7%AA%D7%9E%D7%A9:Dovi/"
        "%D7%9E%D7%A7%D7%A8%D7%90_%D7%A2%D7%9C_%D7%A4%D7%99_%D7%94%D7%9E%D7%A1%D7%95%D7%A8%D7%94"
    ),
}

PROVIDER_CATALOG_META: dict[str, dict[str, str]] = {
    "sefaria": {
        "name_he": "ספריא (Sefaria)",
        "name_en": "Sefaria Digital Library",
        "license_summary_he": "טקסטי המקור (לרבות ספר 'שם משמואל' דפוס ראשון פיוטרקוב בנחלת הכלל) והמובאות מסופקים לפי רישיון כל מהדורה בספריא (Public Domain, CC0, CC-BY, CC-BY-SA, CC-BY-NC).",
        "license_summary_en": "Base corpus (Shem MiShmuel first Piotrkow print, Public Domain) and cited texts retain each Sefaria source edition's open license (Public Domain, CC0, CC-BY, CC-BY-SA, CC-BY-NC).",
        "license_url": "https://www.sefaria.org/terms",
        "attribution_url": "https://www.sefaria.org/",
    },
    "wikisource_he": {
        "name_he": "ויקיטקסט העברי (Hebrew Wikisource)",
        "name_en": "Hebrew Wikisource",
        "license_summary_he": "תוכני המקור העתיקים והקלאסיים מצויים בנחלת הכלל (Public Domain); התמלול, העריכה והתבניות של קהילת ויקיטקסט כפופים לרישיון CC BY-SA 4.0.",
        "license_summary_en": "Classical source texts are in the Public Domain; community transcriptions, formatting, and templates on Hebrew Wikisource are licensed under CC BY-SA 4.0.",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "attribution_url": "https://he.wikisource.org/",
    },
    "jewishbooks": {
        "name_he": "אוצר הספרים היהודי השיתופי (JewishBooks)",
        "name_en": "JewishBooks Wiki (Otzar HaSefarim)",
        "license_summary_he": "טקסטים מאתר אוצר הספרים היהודי השיתופי (wiki.jewishbooks.org.il): ספרי מקור קלאסיים ונחלת הכלל, בכפוף לתנאי השימוש של האתר (שימוש אישי ולא-מסחרי).",
        "license_summary_en": "Texts from the Cooperative Jewish Books Treasury (wiki.jewishbooks.org.il), subject to the site's terms of use (personal, non-commercial study).",
        "license_url": "https://wiki.jewishbooks.org.il/mediawiki/wiki/%D7%90%D7%95%D7%A6%D7%A8:%D7%90%D7%95%D7%93%D7%95%D7%AA",
        "attribution_url": "https://wiki.jewishbooks.org.il/",
    },
    "dicta_library": {
        "name_he": "ספריית דיקטה (Dicta Library)",
        "name_en": "Dicta: Israel Center for Text Analysis Library",
        "license_summary_he": "טקסטים מספריית דיקטה (Dicta-Library-Download) משוחררים תחת רישיון CC BY-SA 4.0 עם ייחוס למהדורת הדפוס ההיסטורית.",
        "license_summary_en": "Texts from Dicta-Library-Download are released under Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0) with attribution to the digitized historical print edition.",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "attribution_url": "https://library.dicta.org.il/",
    },
    "otzaria": {
        "name_he": "מאגר אוצריא (Otzaria Library)",
        "name_en": "Otzaria Open Jewish Library",
        "license_summary_he": "טקסטים ממאגר אוצריא (otzaria-library) משמרים את רישיון המקור הממיר (Dicta CC BY-SA 4.0, הספרייה הלאומית Public Domain, או CC BY-NC-SA 4.0).",
        "license_summary_en": "Texts sourced via Otzaria preserve their upstream origin license (Dicta CC BY-SA 4.0, National Library of Israel Public Domain, Wikisource CC BY-SA 4.0, or CC BY-NC-SA 4.0).",
        "license_url": "https://github.com/Otzaria/otzaria-library",
        "attribution_url": "https://github.com/Otzaria/otzaria-library",
    },
    "curated_print": {
        "name_he": "מהדורות דפוס קלאסיות ומחקריות",
        "name_en": "Curated Classical Print Editions",
        "license_summary_he": "מובאות מדפוסים קלאסיים ונחלת הכלל שצורפו והושוו ידנית דרך קובץ העקיפות המאומת.",
        "license_summary_en": "Passages verified manually from Public Domain / historical print editions via curated local overrides.",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "attribution_url": "https://www.hebrewbooks.org/",
    },
    "hebrewbooks": {
        "name_he": "היברובוקס (HebrewBooks)",
        "name_en": "HebrewBooks.org",
        "license_summary_he": "דפוסי ספרים היסטוריים בנחלת הכלל / עיון לא-מסחרי מאתר HebrewBooks.",
        "license_summary_en": "Historical digitized Torah print editions hosted on HebrewBooks (Public Domain / non-commercial study).",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "attribution_url": "https://www.hebrewbooks.org/",
    },
    "alhatorah": {
        "name_he": "על התורה (AlHaTorah)",
        "name_en": "AlHaTorah Digital Library",
        "license_summary_he": "טקסטים ומהדורות מוקפדות מאתר על התורה כפופים לתנאי השימוש של AlHaTorah.",
        "license_summary_en": "Critical editions sourced from AlHaTorah subject to AlHaTorah terms of use.",
        "license_url": "https://alhatorah.org/",
        "attribution_url": "https://alhatorah.org/",
    },
    "chabadlibrary": {
        "name_he": 'ספריית חב"ד (ChabadLibrary)',
        "name_en": "ChabadLibrary Digital Texts",
        "license_summary_he": 'טקסטים מוקלדים מספרי חסידות קלאסיים באתר ספריית חב"ד (נחלת הכלל / עיון לא-מסחרי).',
        "license_summary_en": "Typed classical Hasidic print editions from ChabadLibrary (Public Domain / non-commercial Torah study).",
        "license_url": "https://chabadlibrary.org.il/",
        "attribution_url": "https://chabadlibrary.org.il/",
    },
    "daat": {
        "name_he": "אתר דעת (מכללת הרצוג)",
        "name_en": "Daat Digital Library (Herzog College)",
        "license_summary_he": "טקסטים קלאסיים ונחלת הכלל מאתר דעת ללימודי יהדות ורוח (מכללת הרצוג), לשימוש לימודי ולא-מסחרי.",
        "license_summary_en": "Classical Jewish texts hosted by Daat (Herzog College) for educational and non-commercial study.",
        "license_url": "https://www.daat.ac.il/",
        "attribution_url": "https://www.daat.ac.il/",
    },
    "benyehuda": {
        "name_he": "פרויקט בן-יהודה",
        "name_en": "Project Ben-Yehuda",
        "license_summary_he": "מהדורות דיגיטליות של ספרות עברית קלאסית וכתבי ימי הביניים בנחלת הכלל מתוך פרויקט בן-יהודה.",
        "license_summary_en": "Public-domain classical Hebrew texts digitized and proofread by Project Ben-Yehuda.",
        "license_url": "https://benyehuda.org/",
        "attribution_url": "https://benyehuda.org/",
    },
    "opensiddur": {
        "name_he": "פרויקט הסידור הפתוח (Open Siddur)",
        "name_en": "The Open Siddur Project",
        "license_summary_he": "טקסטים ליטורגיים ופיוטים קלאסיים (Public Domain / CC0 / CC BY-SA 4.0) ממאגר Open Siddur.",
        "license_summary_en": "Classical liturgical texts and piyyutim transcribed by the Open Siddur Project (Public Domain / CC BY-SA 4.0).",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "attribution_url": "https://opensiddur.org/",
    },
    "tashma": {
        "name_he": "תא שמע (Tashma)",
        "name_en": "Tashma Open Torah Library",
        "license_summary_he": "ספרי קודש ומפרשים במאגר הפתוח של תא שמע (CC BY-NC-SA / מקור).",
        "license_summary_en": "Classical Torah texts hosted in the Tashma open digital library.",
        "license_url": "https://tashma.co.il/",
        "attribution_url": "https://tashma.co.il/",
    },
}


def _clean_url(val: Any) -> str:
    s = str(val or "").strip()
    return s if HTTP_URL_RE.match(s) else ""


def _normalize_license_name(raw_lic: Any) -> str:
    s = str(raw_lic or "").strip()
    if not s or s.lower() == "unknown":
        return "See Sefaria Source Edition"
    return s


def license_url_for(license_name: str, fallback: str = "https://www.sefaria.org/terms") -> str:
    if license_name in LICENSE_URL_MAP:
        return LICENSE_URL_MAP[license_name]
    low = license_name.lower()
    if "by-nc-sa" in low:
        return "https://creativecommons.org/licenses/by-nc-sa/4.0/"
    if "by-nc" in low:
        return "https://creativecommons.org/licenses/by-nc/4.0/"
    if "by-sa" in low:
        return "https://creativecommons.org/licenses/by-sa/4.0/"
    if "cc-by" in low or "cc by" in low:
        return "https://creativecommons.org/licenses/by/4.0/"
    if "cc0" in low:
        return "https://creativecommons.org/publicdomain/zero/1.0/"
    if "public domain" in low:
        return "https://creativecommons.org/publicdomain/mark/1.0/"
    return fallback


class SourceLicenseResolver:
    """Offline resolver for citation, parallel, and manifest provenance licenses."""

    def __init__(self) -> None:
        self.sef_by_ref: dict[str, dict[str, str]] = {}
        self.sef_by_book: dict[str, dict[str, str]] = {}
        self.dicta_by_title: dict[str, dict[str, Any]] = {}
        self.dicta_by_slug: dict[str, dict[str, Any]] = {}
        self.otzaria_by_title: dict[str, dict[str, str]] = {}
        self._load_sefaria_raw()
        self._sorted_books: list[str] = sorted(self.sef_by_book, key=len, reverse=True)
        self._load_external_catalogs()

    @classmethod
    def empty(cls) -> SourceLicenseResolver:
        inst = cls.__new__(cls)
        inst.sef_by_ref = {}
        inst.sef_by_book = {}
        inst.dicta_by_title = {}
        inst.dicta_by_slug = {}
        inst.otzaria_by_title = {}
        inst._sorted_books = []
        return inst

    @staticmethod
    def _scandir_manifest_digest(dirs: tuple[Path, ...]) -> str:
        entries: list[str] = []
        for base in dirs:
            if not base.exists():
                continue
            for p in sorted(base.rglob("*.json")):
                try:
                    st = p.stat()
                    entries.append(f"{p.relative_to(base)}:{st.st_size}:{st.st_mtime_ns}")
                except OSError:
                    continue
        return hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()

    def _load_sefaria_raw(self) -> None:
        use_default_cache = (
            SEFARIA_RAW_DIR.resolve() == _DEFAULT_SEFARIA_RAW_DIR.resolve()
            and TANACH_DIR.resolve() == _DEFAULT_TANACH_DIR.resolve()
        )
        manifest_digest = ""
        if use_default_cache:
            manifest_digest = self._scandir_manifest_digest((SEFARIA_RAW_DIR, TANACH_DIR))
            if LICENSE_CACHE_PATH.exists():
                try:
                    cached = json.loads(LICENSE_CACHE_PATH.read_text(encoding="utf-8"))
                    if (
                        isinstance(cached, dict)
                        and cached.get("schema_version") == 1
                        and cached.get("manifest_digest") == manifest_digest
                    ):
                        self.sef_by_book.update(cached.get("sef_by_book") or {})
                        self.sef_by_ref.update(cached.get("sef_by_ref") or {})
                        return
                except (OSError, json.JSONDecodeError, ValueError) as exc:
                    log.debug("Failed reading %s (%s); rebuilding.", LICENSE_CACHE_PATH, exc)

        if TANACH_DIR.exists():
            for p in sorted(TANACH_DIR.glob("*.json")):
                bk = p.stem.replace("_", " ").strip()
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("book"):
                        bk = str(data["book"]).strip()
                except (OSError, json.JSONDecodeError, ValueError) as exc:
                    log.debug("Unreadable tanach metadata %s: %s", p, exc)
                self.sef_by_book[bk] = dict(TANACH_MASORAH_META)

        if not SEFARIA_RAW_DIR.exists():
            return

        for p in sorted(SEFARIA_RAW_DIR.rglob("*.json")):
            if TANACH_DIR in p.parents or p.name.startswith("index_"):
                continue
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.debug("Skipping unreadable Sefaria cache %s (%s)", p, exc)
                continue
            if not isinstance(obj, dict):
                continue
            d = obj.get("data") if isinstance(obj.get("data"), dict) else obj
            if not isinstance(d, dict):
                continue
            raw_lic = d.get("heLicense") or d.get("license")
            ver_title = str(d.get("heVersionTitle") or "").strip()
            ver_url = _clean_url(d.get("heVersionSource"))
            if not raw_lic and not ver_title:
                continue
            lic = _normalize_license_name(raw_lic)
            meta: dict[str, str] = {
                "source_license": lic,
                "source_license_url": license_url_for(lic),
            }
            if ver_title:
                meta["source_version_title"] = ver_title
            if ver_url:
                meta["source_version_url"] = ver_url

            for key in (
                d.get("ref"),
                d.get("sectionRef"),
                obj.get("requested_ref") if isinstance(obj, dict) else None,
            ):
                k = str(key or "").strip()
                if k:
                    prev = self.sef_by_ref.get(k)
                    if not prev or (
                        prev.get("source_license") == "See Sefaria Source Edition"
                        and meta["source_license"] != "See Sefaria Source Edition"
                    ):
                        self.sef_by_ref[k] = meta

            for bk_key in (d.get("indexTitle"), d.get("book")):
                b = str(bk_key or "").strip()
                if b:
                    prev_b = self.sef_by_book.get(b)
                    if not prev_b or (
                        prev_b.get("source_license") == "See Sefaria Source Edition"
                        and meta["source_license"] != "See Sefaria Source Edition"
                    ):
                        self.sef_by_book[b] = meta

        if use_default_cache and manifest_digest:
            try:
                atomic_write_json(
                    LICENSE_CACHE_PATH,
                    {
                        "schema_version": 1,
                        "manifest_digest": manifest_digest,
                        "sef_by_book": self.sef_by_book,
                        "sef_by_ref": self.sef_by_ref,
                    },
                    indent=None,
                )
            except OSError as exc:
                log.debug("Failed writing %s: %s", LICENSE_CACHE_PATH, exc)

    def _load_external_catalogs(self) -> None:
        if DICTA_CATALOG_PATH.exists():
            try:
                rows = json.loads(DICTA_CATALOG_PATH.read_text(encoding="utf-8"))
                if isinstance(rows, dict):
                    rows = rows.get("books") or []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    title = str(row.get("displayName") or row.get("title") or "").strip()
                    if title:
                        self.dicta_by_title[title] = row
            except (OSError, ValueError):
                pass

        if DICTA_DIR.exists():
            for df in sorted(DICTA_DIR.glob("*.json")):
                try:
                    doc = json.loads(df.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    log.debug("Skipping unreadable Dicta file %s (%s)", df, exc)
                    continue
                t = str(doc.get("title") or "").strip()
                if t and doc.get("url"):
                    self.dicta_by_slug[t] = doc

        otz_cat_path = EXT_DIR / "catalogs" / "otzaria_catalog.json"
        if otz_cat_path.exists():
            try:
                rows = json.loads(otz_cat_path.read_text(encoding="utf-8"))
                if isinstance(rows, list):
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        t = str(row.get("title") or "").strip()
                        p_rel = str(row.get("path") or "").strip()
                        owner = str(row.get("owner") or "Otzaria")
                        branch = str(row.get("branch") or "main")
                        if t and p_rel:
                            self.otzaria_by_title.setdefault(
                                t,
                                {
                                    "path": p_rel,
                                    "url": f"https://github.com/{owner}/otzaria-library/blob/{branch}/{urllib.parse.quote(p_rel)}",
                                },
                            )
            except (OSError, ValueError):
                pass

        if OTZARIA_DIR.exists():
            for of in sorted(OTZARIA_DIR.glob("*.json")):
                try:
                    doc = json.loads(of.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    log.debug("Skipping unreadable Otzaria file %s (%s)", of, exc)
                    continue
                t = str(doc.get("title") or "").strip()
                if t:
                    self.otzaria_by_title[t] = {
                        "path": str(doc.get("path") or ""),
                        "url": _clean_url(doc.get("url")),
                    }

    def _finalize_sefaria_meta(self, meta: dict[str, str], sefaria_ref: str, sefaria_url: str) -> dict[str, str]:
        from smlib.sefaria_client import sefaria_web_url

        out = dict(meta)
        vurl = _clean_url(sefaria_url)
        if vurl and "sefaria.org/" in vurl:
            vurl = sefaria_web_url(vurl) or vurl
        elif not vurl and sefaria_ref:
            vurl = sefaria_web_url(sefaria_ref)
        cur_vurl = _clean_url(out.get("source_version_url"))
        if cur_vurl and "sefaria.org/" in cur_vurl:
            out["source_version_url"] = sefaria_web_url(cur_vurl) or cur_vurl
        elif vurl and (not cur_vurl or "nli.org.il" in cur_vurl):
            out["source_version_url"] = vurl
        if out.get("source_license") == "See Sefaria Source Edition" and vurl:
            out["source_license_url"] = vurl
        return out

    def _lookup_sefaria(self, sefaria_ref: str, sefaria_url: str = "") -> dict[str, str]:
        sref = (sefaria_ref or "").strip()
        candidates = [sref]
        if ":" in sref:
            candidates.append(sref.rsplit(":", 1)[0])
        if "Chiddushei " in sref:
            candidates.append(sref.replace("Chiddushei ", "Chidushei "))
        elif "Chidushei " in sref:
            candidates.append(sref.replace("Chidushei ", "Chiddushei "))
        for c in candidates:
            if c in self.sef_by_ref:
                return self._finalize_sefaria_meta(self.sef_by_ref[c], sref, sefaria_url)

        # Try alias expansion before prefix scan
        search_refs = [sref]
        for alias, canon in SEFARIA_BOOK_ALIASES.items():
            if sref == alias or sref.startswith((alias + " ", alias + ",")):
                search_refs.append(canon + sref[len(alias) :])

        for sr in search_refs:
            for b in self._sorted_books:
                if sr == b or sr.startswith((b + " ", b + ",")):
                    return self._finalize_sefaria_meta(self.sef_by_book[b], sref, sefaria_url)

        base_out: dict[str, str] = {
            "source_license": "See Sefaria Source Edition",
            "source_license_url": "https://www.sefaria.org/terms",
            "source_version_title": "Sefaria Digital Library",
        }
        return self._finalize_sefaria_meta(base_out, sref, sefaria_url)

    def resolve(
        self,
        provider: str,
        sefaria_ref: str = "",
        source_url: str = "",
        sefaria_url: str = "",
        extra_meta: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Return `{source_license, source_license_url, source_version_title?, source_version_url?}`."""
        prov = (provider or "sefaria").strip()
        if prov == "unavailable":
            return {}

        extra = extra_meta or {}
        if extra.get("source_license"):
            lic = str(extra["source_license"]).strip()
            res: dict[str, str] = {
                "source_license": lic,
                "source_license_url": _clean_url(extra.get("source_license_url")) or license_url_for(lic),
            }
            if extra.get("source_version_title"):
                res["source_version_title"] = str(extra["source_version_title"]).strip()
            vurl = _clean_url(extra.get("source_version_url") or source_url or sefaria_url)
            if vurl:
                res["source_version_url"] = vurl
            return res

        if prov == "sefaria":
            return self._lookup_sefaria(sefaria_ref, sefaria_url or source_url)

        if prov == "wikisource_he":
            res = {
                "source_license": "CC BY-SA 4.0 / Public Domain",
                "source_license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "source_version_title": "Hebrew Wikisource (ויקיטקסט העברי)",
            }
            vurl = _clean_url(source_url) or "https://he.wikisource.org/"
            res["source_version_url"] = vurl
            return res

        if prov == "jewishbooks":
            return {
                "source_license": "JewishBooks Personal / Non-Commercial Study",
                "source_license_url": "https://wiki.jewishbooks.org.il/mediawiki/wiki/%D7%90%D7%95%D7%A6%D7%A8:%D7%90%D7%95%D7%93%D7%95%D7%AA",
                "source_version_title": "אוצר הספרים היהודי השיתופי (wiki.jewishbooks.org.il)",
                "source_version_url": _clean_url(source_url) or "https://wiki.jewishbooks.org.il/",
            }

        if prov == "dicta_library":
            raw_after = re.sub(r"#\d+$", "", (sefaria_ref or "").split(":", 1)[-1].strip()).strip()
            raw_title = raw_after.split(",")[0].strip()
            meta = self.dicta_by_title.get(raw_title) or self.dicta_by_slug.get(raw_title)
            if not meta:
                for cand_t in sorted(set(self.dicta_by_title) | set(self.dicta_by_slug), key=len, reverse=True):
                    if raw_after == cand_t or raw_after.startswith((cand_t + " ", cand_t + ",")):
                        meta = self.dicta_by_title.get(cand_t) or self.dicta_by_slug.get(cand_t)
                        break
            meta = meta or {}
            parts = ["Dicta Library (ספריית דיקטה)"]
            if meta.get("displayName"):
                parts = [str(meta["displayName"]).strip()]
                if meta.get("printLocation"):
                    parts.append(str(meta["printLocation"]).strip())
                if meta.get("printYear"):
                    parts.append(str(meta["printYear"]).strip())
                parts.append("Dicta Library (ספריית דיקטה)")
            elif meta.get("title"):
                parts = [str(meta["title"]).strip(), "Dicta Library (ספריית דיקטה)"]
            res = {
                "source_license": "CC BY-SA 4.0",
                "source_license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "source_version_title": " · ".join(parts),
                "source_version_url": _clean_url(source_url)
                or _clean_url(meta.get("url"))
                or "https://library.dicta.org.il/",
            }
            return res

        if prov == "otzaria":
            raw_after = (sefaria_ref or "").split(":", 1)[-1].split("#", 1)[0].strip()
            raw_title = raw_after.split(",")[0].strip()
            ometa = self.otzaria_by_title.get(raw_title)
            if not ometa:
                for cand_t in sorted(self.otzaria_by_title, key=len, reverse=True):
                    if raw_after == cand_t or raw_after.startswith((cand_t + " ", cand_t + ",")):
                        ometa = self.otzaria_by_title[cand_t]
                        break
            ometa = ometa or {}
            opath = ometa.get("path", "")
            if opath.startswith("DictaToOtzaria/"):
                lic = "CC BY-SA 4.0"
                ver = "Otzaria Library (via Dicta Library)"
            elif opath.startswith("National-LibraryToOtzaria/"):
                lic = "Public Domain"
                ver = "Otzaria Library (via National Library of Israel)"
            elif opath.startswith("wikiJewishBooksToOtzaria/"):
                lic = "JewishBooks Personal / Non-Commercial Study"
                ver = "Otzaria Library (via JewishBooks)"
            elif opath.startswith("wikisourceToOtzaria/"):
                lic = "CC BY-SA 4.0 / Public Domain"
                ver = "Otzaria Library (via Hebrew Wikisource)"
            elif opath.startswith("Ben-YehudaToOtzaria/"):
                lic = "Public Domain (Project Ben-Yehuda)"
                ver = "Otzaria Library (via Project Ben-Yehuda)"
            elif opath.startswith("ToratEmetToOtzaria/"):
                lic = "Public Domain"
                ver = "Otzaria Library (via Torat Emet)"
            elif opath.startswith("SefariaToOtzaria/"):
                lic = "See Sefaria Source Edition"
                ver = "Otzaria Library (via Sefaria)"
            else:
                lic = "Otzaria Open Library (Source Licenses / CC BY-NC-SA 4.0)"
                ver = "Otzaria Open Jewish Library"
            return {
                "source_license": lic,
                "source_license_url": license_url_for(lic, "https://github.com/Otzaria/otzaria-library"),
                "source_version_title": ver,
                "source_version_url": _clean_url(source_url)
                or ometa.get("url")
                or "https://github.com/Otzaria/otzaria-library",
            }

        if prov in ("curated_print", "hebrewbooks"):
            res = {
                "source_license": "Public Domain",
                "source_license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "source_version_title": "HebrewBooks Digitized Print"
                if prov == "hebrewbooks"
                else "Classical Print Edition",
            }
            vurl = _clean_url(source_url)
            if vurl:
                res["source_version_url"] = vurl
            return res

        if prov == "alhatorah":
            return {
                "source_license": "AlHaTorah / See Source Edition",
                "source_license_url": "https://alhatorah.org/",
                "source_version_title": "AlHaTorah Digital Edition",
                "source_version_url": _clean_url(source_url) or "https://alhatorah.org/",
            }

        if prov == "chabadlibrary":
            return {
                "source_license": "ChabadLibrary / Non-Commercial Study",
                "source_license_url": "https://chabadlibrary.org.il/",
                "source_version_title": 'ChabadLibrary Digital Edition (ספריית חב"ד)',
                "source_version_url": _clean_url(source_url) or "https://chabadlibrary.org.il/",
            }

        if prov == "daat":
            return {
                "source_license": "Daat Educational Library",
                "source_license_url": "https://www.daat.ac.il/",
                "source_version_title": "Daat Digital Library (אתר דעת)",
                "source_version_url": _clean_url(source_url) or "https://www.daat.ac.il/",
            }

        if prov == "benyehuda":
            return {
                "source_license": "Public Domain (Project Ben-Yehuda)",
                "source_license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                "source_version_title": "Project Ben-Yehuda (פרויקט בן-יהודה)",
                "source_version_url": _clean_url(source_url) or "https://benyehuda.org/",
            }

        if prov == "opensiddur":
            return {
                "source_license": "CC BY-SA 4.0 / Public Domain",
                "source_license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "source_version_title": "The Open Siddur Project",
                "source_version_url": _clean_url(source_url) or "https://opensiddur.org/",
            }

        if prov == "tashma":
            return {
                "source_license": "Tashma Open Torah Library",
                "source_license_url": "https://tashma.co.il/",
                "source_version_title": "Tashma Digital Library (תא שמע)",
                "source_version_url": _clean_url(source_url) or "https://tashma.co.il/",
            }

        return {
            "source_license": "See Source Edition",
            "source_license_url": _clean_url(source_url) or "https://www.sefaria.org/terms",
        }


def _apply_license_fields(obj: dict[str, Any], lic_info: dict[str, str]) -> bool:
    changed = False
    target_keys = ("source_license", "source_license_url", "source_version_title", "source_version_url")
    for k in target_keys:
        val = lic_info.get(k)
        if val:
            if obj.get(k) != val:
                obj[k] = val
                changed = True
        elif k in obj:
            del obj[k]
            changed = True
    return changed


def _reconcile_item_provider_and_urls(obj: dict[str, object]) -> tuple[str, bool]:
    """Ensure `source_provider` and `source_url`/`sefaria_url` agree with authoritative `sefaria_ref`."""
    changed = False
    sref = str(obj.get("sefaria_ref") or "").strip()
    prov = str(obj.get("source_provider") or "sefaria").strip() or "sefaria"
    prefix_map = (
        ("Otzaria:", "otzaria"),
        ("JewishBooks:", "jewishbooks"),
        ("Wikisource:", "wikisource_he"),
        ("Dicta:", "dicta_library"),
    )
    inferred_prov = ""
    for pfx, target_p in prefix_map:
        if sref.startswith(pfx):
            inferred_prov = target_p
            break
    if inferred_prov and prov != inferred_prov:
        prov = inferred_prov
        obj["source_provider"] = prov
        changed = True
    elif not inferred_prov and not sref.startswith("External:") and obj.get("source_provider") != prov:
        obj["source_provider"] = prov
        changed = True

    surl = str(obj.get("source_url") or "").strip()
    sef_url = str(obj.get("sefaria_url") or "").strip()
    if prov == "sefaria":
        if surl and "sefaria.org" not in surl:
            obj.pop("source_url", None)
            surl = ""
            changed = True
        if sef_url and "sefaria.org" not in sef_url and sref and not sref.startswith("External:"):
            obj["sefaria_url"] = f"https://www.sefaria.org/{sref.replace(' ', '_').replace(':', '.')}"
            changed = True
    elif sef_url and "sefaria.org" not in sef_url:
        if not surl:
            obj["source_url"] = sef_url
        obj.pop("sefaria_url", None)
        changed = True
    return prov, changed


def enrich_shard_licenses(
    shard_doc: dict[str, Any],
    resolver: SourceLicenseResolver,
) -> bool:
    """Populate/normalize license & version metadata across all citations and parallels in a maamar shard."""
    res = resolver
    changed = False

    for cit in shard_doc.get("citations", []):
        is_unavail = (
            cit.get("source_text_available") is False
            or cit.get("source_provider") == "unavailable"
            or cit.get("verification", {}).get("status") == "unconfirmed_marked_circle"
        )
        if is_unavail:
            if cit.get("source_url"):
                cit.pop("source_url", None)
                changed = True
            changed |= _apply_license_fields(cit, {})
            continue
        prov, prov_ch = _reconcile_item_provider_and_urls(cit)
        changed |= prov_ch
        lic_info = res.resolve(
            prov,
            sefaria_ref=str(cit.get("sefaria_ref") or ""),
            source_url=str(cit.get("source_url") or ""),
            sefaria_url=str(cit.get("sefaria_url") or ""),
            extra_meta=cit if cit.get("source_license") and prov != "sefaria" else None,
        )
        changed |= _apply_license_fields(cit, lic_info)

    for par in shard_doc.get("parallels", []):
        prov, prov_ch = _reconcile_item_provider_and_urls(par)
        changed |= prov_ch
        lic_info = res.resolve(
            prov,
            sefaria_ref=str(par.get("sefaria_ref") or ""),
            source_url=str(par.get("source_url") or ""),
            sefaria_url=str(par.get("sefaria_url") or ""),
            extra_meta=par if par.get("source_license") and prov != "sefaria" else None,
        )
        changed |= _apply_license_fields(par, lic_info)

    return changed


def build_manifest_source_licenses(
    shard_docs: dict[str, dict[str, Any]] | list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate active source providers and license counts across the entire corpus for `manifest.json`."""
    docs = list(shard_docs.values()) if isinstance(shard_docs, dict) else list(shard_docs)
    counts_by_prov: Counter[str] = Counter()
    breakdown_by_prov: dict[str, Counter[str]] = {}

    def _rec(prov: str, lic: str) -> None:
        counts_by_prov[prov] += 1
        breakdown_by_prov.setdefault(prov, Counter())[lic] += 1

    for doc in docs:
        for cit in doc.get("citations", []):
            is_unavail = (
                cit.get("source_text_available") is False
                or cit.get("source_provider") == "unavailable"
                or cit.get("verification", {}).get("status") == "unconfirmed_marked_circle"
            )
            if is_unavail:
                continue
            prov = str(cit.get("source_provider") or "sefaria")
            lic = str(cit.get("source_license") or "See Sefaria Source Edition")
            _rec(prov, lic)
        for par in doc.get("parallels", []):
            prov = str(par.get("source_provider") or "sefaria")
            lic = str(par.get("source_license") or "See Sefaria Source Edition")
            _rec(prov, lic)

    provider_order = [
        "sefaria",
        "wikisource_he",
        "jewishbooks",
        "dicta_library",
        "otzaria",
        "opensiddur",
        "benyehuda",
        "chabadlibrary",
        "daat",
        "tashma",
        "hebrewbooks",
        "alhatorah",
        "curated_print",
    ]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pid in provider_order + sorted(set(counts_by_prov) - set(provider_order)):
        if pid in seen:
            continue
        seen.add(pid)
        cnt = counts_by_prov.get(pid, 0)
        if cnt == 0 and pid != "sefaria":
            continue
        meta = PROVIDER_CATALOG_META.get(
            pid,
            {
                "name_he": pid,
                "name_en": pid,
                "license_summary_he": f"מובאות ממאגר {pid}.",
                "license_summary_en": f"Passages attributed to provider {pid}.",
                "license_url": "https://www.sefaria.org/terms",
                "attribution_url": "https://www.sefaria.org/",
            },
        )
        out.append(
            {
                "provider_id": pid,
                "name_he": meta["name_he"],
                "name_en": meta["name_en"],
                "license_summary_he": meta["license_summary_he"],
                "license_summary_en": meta["license_summary_en"],
                "license_url": meta["license_url"],
                "attribution_url": meta["attribution_url"],
                "item_count": cnt,
                "license_breakdown": dict(sorted(breakdown_by_prov.get(pid, Counter()).items())),
            }
        )
    return out
