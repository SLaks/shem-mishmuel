#!/usr/bin/env python3
"""
Resolves arbitrary Shem MiShmuel range specifications (English or Hebrew Parshiyos,
Chumash volumes, Moadim, Arba Parshiyos / Special Shabbatot, chapter slices, and
optional Hebrew year ranges) into a deterministic `range_plan.json`.

Usage examples:
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Miketz, Vayigash" --run-id miketz-vayigash
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Arba Parshiyos" --run-id arba-parshiyos
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "Passover:1-8" --years 5675-5678 --run-id pesach-wwi
  python .agents/skills/shem-mishmuel-pipeline/scripts/resolve_range.py --range "volume:shemos" --run-id vol-shemos
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
INDEX_CACHE = ROOT / "local_db" / "sefaria_raw" / "shem_mishmuel_index.json"

# Complete 68-node catalog of Sefaria's `Shem MiShmuel` schema:
# Sefaria key -> (section_id, volume_id, section_type, order_in_vol, title_he, aliases)
NODE_CATALOG: dict[str, tuple[str, str, str, int, str, list[str]]] = {
    "Introduction": ("introduction", "bereishis", "parsha", 0, "הקדמה", ["הקדמה", "intro"]),
    # Bereishis
    "Bereshit": ("bereishis", "bereishis", "parsha", 1, "פרשת בראשית", ["בראשית", "bereishis", "bereishit"]),
    "Noach": ("noach", "bereishis", "parsha", 2, "פרשת נח", ["נח"]),
    "Lech Lecha": ("lech-lecha", "bereishis", "parsha", 3, "פרשת לך לך", ["לך לך", "lech lecha"]),
    "Vayera": ("vayera", "bereishis", "parsha", 4, "פרשת וירא", ["וירא"]),
    "Chayei Sara": ("chayei-sara", "bereishis", "parsha", 5, "פרשת חיי שרה", ["חיי שרה", "chayei sarah"]),
    "Toldot": ("toldos", "bereishis", "parsha", 6, "פרשת תולדות", ["תולדות", "toldos"]),
    "Vayetzei": ("vayetzei", "bereishis", "parsha", 7, "פרשת ויצא", ["ויצא"]),
    "Vayishlach": ("vayishlach", "bereishis", "parsha", 8, "פרשת וישלח", ["וישלח"]),
    "Vayeshev": ("vayeshev", "bereishis", "parsha", 9, "פרשת וישב", ["וישב"]),
    "Miketz": ("miketz", "bereishis", "parsha", 10, "פרשת מקץ", ["מקץ"]),
    "Vayigash": ("vayigash", "bereishis", "parsha", 11, "פרשת ויגש", ["ויגש"]),
    "Vayechi": ("vayechi", "bereishis", "parsha", 12, "פרשת ויחי", ["ויחי"]),
    # Shemos
    "Shemot": ("shemos", "shemos", "parsha", 1, "פרשת שמות", ["שמות", "shemos"]),
    "Vaera": ("vaera", "shemos", "parsha", 2, "פרשת וארא", ["וארא"]),
    "Bo": ("bo", "shemos", "parsha", 3, "פרשת בא", ["בא"]),
    "Beshalach": ("beshalach", "shemos", "parsha", 4, "פרשת בשלח", ["בשלח"]),
    "Yitro": ("yisro", "shemos", "parsha", 5, "פרשת יתרו", ["יתרו", "yisro"]),
    "Mishpatim": ("mishpatim", "shemos", "parsha", 6, "פרשת משפטים", ["משפטים"]),
    "Terumah": ("terumah", "shemos", "parsha", 7, "פרשת תרומה", ["תרומה"]),
    "Tetzaveh": ("tetzaveh", "shemos", "parsha", 8, "פרשת תצוה", ["תצוה", "תצווה"]),
    "Ki Tisa": ("ki-sisa", "shemos", "parsha", 9, "פרשת כי תשא", ["כי תשא", "ki sisa"]),
    "Vayakhel": ("vayakhel", "shemos", "parsha", 10, "פרשת ויקהל", ["ויקהל"]),
    "Pekudei": ("pekudei", "shemos", "parsha", 11, "פרשת פקודי", ["פקודי"]),
    # Vayikra
    "Vayikra": ("vayikra", "vayikra", "parsha", 1, "פרשת ויקרא", ["ויקרא"]),
    "Tzav": ("tzav", "vayikra", "parsha", 2, "פרשת צו", ["צו"]),
    "Shmini": ("shemini", "vayikra", "parsha", 3, "פרשת שמיני", ["שמיני", "shemini"]),
    "Tazria": ("tazria", "vayikra", "parsha", 4, "פרשת תזריע", ["תזריע"]),
    "Metzora": ("metzora", "vayikra", "parsha", 5, "פרשת מצורע", ["מצורע"]),
    "Achrei Mot": ("acharei-mos", "vayikra", "parsha", 6, "פרשת אחרי מות", ["אחרי מות", "acharei mos", "acharei"]),
    "Kedoshim": ("kedoshim", "vayikra", "parsha", 7, "פרשת קדושים", ["קדושים"]),
    "Emor": ("emor", "vayikra", "parsha", 8, "פרשת אמור", ["אמור"]),
    "Behar": ("behar", "vayikra", "parsha", 9, "פרשת בהר", ["בהר"]),
    "Bechukotai": ("bechukosai", "vayikra", "parsha", 10, "פרשת בחוקותי", ["בחוקותי", "בחקתי", "bechukosai"]),
    # Bamidbar
    "Bamidbar": ("bamidbar", "bamidbar", "parsha", 1, "פרשת במדבר", ["במדבר"]),
    "Nasso": ("nasso", "bamidbar", "parsha", 2, "פרשת נשא", ["נשא", "naso"]),
    "Beha'alotcha": ("behaalotecha", "bamidbar", "parsha", 3, "פרשת בהעלותך", ["בהעלותך", "behaalotecha", "behaalotcha"]),
    "Sh'lach": ("shelach", "bamidbar", "parsha", 4, "פרשת שלח", ["שלח", "shelach", "shlach"]),
    "Korach": ("korach", "bamidbar", "parsha", 5, "פרשת קרח", ["קרח"]),
    "Chukat": ("chukas", "bamidbar", "parsha", 6, "פרשת חקת", ["חקת", "חוקת", "chukas"]),
    "Balak": ("balak", "bamidbar", "parsha", 7, "פרשת בלק", ["בלק"]),
    "Pinchas": ("pinchas", "bamidbar", "parsha", 8, "פרשת פינחס", ["פינחס", "פנחס"]),
    "Matot": ("matos", "bamidbar", "parsha", 9, "פרשת מטות", ["מטות", "matos"]),
    "Masei": ("masei", "bamidbar", "parsha", 10, "פרשת מסעי", ["מסעי"]),
    # Devarim
    "Devarim": ("devarim", "devarim", "parsha", 1, "פרשת דברים", ["דברים"]),
    "Vaetchanan": ("vaeschanan", "devarim", "parsha", 2, "פרשת ואתחנן", ["ואתחנן", "vaeschanan"]),
    "Eikev": ("eikev", "devarim", "parsha", 3, "פרשת עקב", ["עקב"]),
    "Re'eh": ("reeh", "devarim", "parsha", 4, "פרשת ראה", ["ראה", "reeh"]),
    "Shoftim": ("shoftim", "devarim", "parsha", 5, "פרשת שופטים", ["שופטים"]),
    "Ki Teitzei": ("ki-seitzei", "devarim", "parsha", 6, "פרשת כי תצא", ["כי תצא", "ki seitzei"]),
    "Ki Tavo": ("ki-savo", "devarim", "parsha", 7, "פרשת כי תבוא", ["כי תבוא", "כי תבא", "ki savo"]),
    "Nitzavim": ("nitzavim", "devarim", "parsha", 8, "פרשת נצבים", ["נצבים"]),
    "Vayeilech": ("vayeilech", "devarim", "parsha", 9, "פרשת וילך", ["וילך"]),
    "Ha'Azinu": ("haazinu", "devarim", "parsha", 10, "פרשת האזינו", ["האזינו", "haazinu"]),
    "V'Zot HaBerachah": ("vezos-haberachah", "devarim", "parsha", 11, "פרשת וזאת הברכה", ["וזאת הברכה", "vzot haberachah"]),
    "Addenda": ("likutim", "devarim", "parsha", 12, "ליקוטים", ["ליקוטים", "likutim"]),
    # Moadim
    "Erev Rosh Hashanah": ("erev-rosh-hashanah", "moadim", "chag", 1, "ערב ראש השנה (זכור ברית)", ["זכור ברית", "ערב ראש השנה"]),
    "Rosh Hashanah": ("rosh-hashanah", "moadim", "chag", 2, "ראש השנה", ["ראש השנה", "ר\"ה"]),
    "Shabbat Shuva": ("shabbat-shuvah", "moadim", "shabbat_meyuchedet", 3, "שבת שובה", ["שבת תשובה", "שבת שובה", "shabbos shuvah"]),
    "Yom Kippur": ("yom-kippur", "moadim", "chag", 4, "יום הכיפורים", ["יום כיפורים", "יום הכיפורים", "יוה\"כ"]),
    "Sukkot": ("sukkot", "moadim", "chag", 5, "חג הסוכות", ["סוכות", "succos", "sukkos"]),
    "Shabbat Chol HaMoed Sukkot": ("shabbat-chol-hamoed-sukkot", "moadim", "chag", 6, "שבת חול המועד סוכות", ["שבת חול המועד סוכות"]),
    "Hoshana Rabba": ("hoshana-rabbah", "moadim", "chag", 7, "הושענא רבה", ["הושענא רבה", "hoshana rabbah"]),
    "Shemini Atzeret and Simchat Torah": ("shemini-atzeret", "moadim", "chag", 8, "שמיני עצרת ושמחת תורה", ["שמיני עצרת", "שמחת תורה", "shemini atzeret"]),
    "Chanukah": ("chanukah", "moadim", "chag", 9, "חנוכה", ["חנוכה", "hanukkah"]),
    "Purim": ("purim", "moadim", "chag", 10, "פורים", ["פורים"]),
    "Passover": ("pesach", "moadim", "chag", 11, "פסח והגדה", ["פסח", "pesach", "haggadah"]),
    "Shavuot": ("shavuot", "moadim", "chag", 12, "חג השבועות", ["שבועות", "shavuos"]),
}

# Virtual liturgical slices embedded inside Torah Parshiyos in Piotrków / Sefaria
VIRTUAL_SLICES: dict[str, dict[str, Any]] = {
    "arba-parshiyos": {
        "aliases": ["arba parshiyos", "arba parshiot", "ארבע פרשיות", "ד' פרשיות", "ד פרשיות"],
        "host_nodes": ["Mishpatim", "Terumah", "Tetzaveh", "Ki Tisa", "Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*(?:שקלים|זכור|פרה|החודש)",
        "occasion_tag": "arba_parshiyos",
    },
    "shekalim": {
        "aliases": ["shekalim", "parshas shekalim", "שקלים", "פרשת שקלים"],
        "host_nodes": ["Mishpatim", "Terumah", "Vayakhel", "Pekudei"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*שקלים",
        "occasion_tag": "parshas_shekalim",
    },
    "zachor": {
        "aliases": ["zachor", "parshas zachor", "זכור", "פרשת זכור"],
        "host_nodes": ["Terumah", "Tetzaveh", "Vayikra", "Purim"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*זכור",
        "occasion_tag": "parshas_zachor",
    },
    "parah": {
        "aliases": ["parah", "parshas parah", "פרה", "פרשת פרה"],
        "host_nodes": ["Ki Tisa", "Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*פרה",
        "occasion_tag": "parshas_parah",
    },
    "hachodesh": {
        "aliases": ["hachodesh", "parshas hachodesh", "החודש", "פרשת החודש"],
        "host_nodes": ["Vayakhel", "Pekudei", "Vayikra", "Tzav"],
        "header_regex": r"(?:פרשת|שבת|פ'|לפ')\s*החודש",
        "occasion_tag": "parshas_hachodesh",
    },
    "shabbat-hagadol": {
        "aliases": ["shabbat hagadol", "shabbos hagadol", "שבת הגדול"],
        "host_nodes": ["Tzav", "Metzora", "Achrei Mot", "Passover"],
        "header_regex": r"שבת\s*הגדול",
        "occasion_tag": "shabbat_hagadol",
    },
    "shabbat-chazon": {
        "aliases": ["shabbat chazon", "shabbos chazon", "שבת חזון"],
        "host_nodes": ["Devarim"],
        "header_regex": r"שבת\s*חזון",
        "occasion_tag": "shabbat_chazon",
    },
    "shabbat-nachamu": {
        "aliases": ["shabbat nachamu", "shabbos nachamu", "שבת נחמו"],
        "host_nodes": ["Vaetchanan"],
        "header_regex": r"שבת\s*נחמו",
        "occasion_tag": "shabbat_nachamu",
    },
}


def norm_token(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"^(parshas|parashat|parsha|פרשת|מועדי|חג ה|חג)\s+", "", s)
    return re.sub(r"[\s_\-׳״'\"]+", " ", s).strip()


def match_sefaria_node(token: str) -> str | None:
    nt = norm_token(token)
    for sef_key, (sec_id, _vol, _stype, _ord, title_he, aliases) in NODE_CATALOG.items():
        candidates = [sef_key, sec_id, title_he] + aliases
        if any(norm_token(c) == nt for c in candidates):
            return sef_key
    return None


def parse_years(years_str: str | None) -> tuple[int, int] | None:
    if not years_str:
        return None
    m = re.match(r"^\s*(\d{4})\s*(?:-\s*(\d{4}))?\s*$", years_str)
    if not m:
        raise ValueError(f"Expected numeric Hebrew year or range like 5671-5678, got {years_str!r}")
    y1 = int(m.group(1))
    y2 = int(m.group(2) or y1)
    return (min(y1, y2), max(y1, y2))


def resolve_spec(range_spec: str, year_bounds: tuple[int, int] | None) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, Any, Any, Any]] = set()

    for raw_part in [p.strip() for p in range_spec.split(",") if p.strip()]:
        # 1. Volume-level selector: volume:bereishis, volume:moadim, etc.
        if raw_part.lower().startswith("volume:"):
            vol_target = raw_part.split(":", 1)[1].strip().lower()
            matched = [
                k for k, v in NODE_CATALOG.items() if v[1] == vol_target
            ]
            if not matched:
                raise ValueError(f"Unknown volume '{vol_target}'. Valid: bereishis, shemos, vayikra, bamidbar, devarim, moadim")
            for k in matched:
                sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[k]
                sig = (k, None, None, None)
                if sig not in seen_keys:
                    seen_keys.add(sig)
                    targets.append(
                        {
                            "sefaria_node": k,
                            "sefaria_book_ref": f"Shem MiShmuel, {k}",
                            "section_id": sec_id,
                            "volume_id": vol_id,
                            "section_type": stype,
                            "order": ord_v,
                            "title_he": title_he,
                            "chapter_start": None,
                            "chapter_end": None,
                            "header_filter_regex": None,
                            "virtual_occasion_tag": None,
                            "year_min": year_bounds[0] if year_bounds else None,
                            "year_max": year_bounds[1] if year_bounds else None,
                        }
                    )
            continue

        # 2. Virtual liturgical selector (Arba Parshiyos, Shekalim, Zachor, Parah, HaChodesh, etc.)
        nt_full = norm_token(raw_part)
        matched_virtual = None
        for v_slug, v_cfg in VIRTUAL_SLICES.items():
            if nt_full == norm_token(v_slug) or any(nt_full == norm_token(a) for a in v_cfg["aliases"]):
                matched_virtual = (v_slug, v_cfg)
                break
        if matched_virtual:
            v_slug, v_cfg = matched_virtual
            for k in v_cfg["host_nodes"]:
                sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[k]
                sig = (k, None, None, v_cfg["header_regex"])
                if sig not in seen_keys:
                    seen_keys.add(sig)
                    targets.append(
                        {
                            "sefaria_node": k,
                            "sefaria_book_ref": f"Shem MiShmuel, {k}",
                            "section_id": sec_id,
                            "volume_id": vol_id,
                            "section_type": "arba_parshiyos" if "parshas_" in v_cfg["occasion_tag"] or v_slug == "arba-parshiyos" else stype,
                            "order": ord_v,
                            "title_he": title_he,
                            "chapter_start": None,
                            "chapter_end": None,
                            "header_filter_regex": v_cfg["header_regex"],
                            "virtual_occasion_tag": v_cfg["occasion_tag"],
                            "year_min": year_bounds[0] if year_bounds else None,
                            "year_max": year_bounds[1] if year_bounds else None,
                        }
                    )
            continue

        # 3. Node selector with optional `:start-end` chapter slice (e.g. "Bereshit:1-5")
        ch_start = None
        ch_end = None
        node_part = raw_part
        if ":" in raw_part:
            node_part, ch_part = raw_part.split(":", 1)
            m_ch = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", ch_part)
            if not m_ch:
                raise ValueError(f"Invalid chapter range '{ch_part}' in '{raw_part}'")
            ch_start = int(m_ch.group(1))
            ch_end = int(m_ch.group(2) or ch_start)

        sef_key = match_sefaria_node(node_part)
        if not sef_key:
            raise ValueError(
                f"Could not resolve range token {raw_part!r} against Sefaria Shem MiShmuel catalog."
            )
        sec_id, vol_id, stype, ord_v, title_he, _ = NODE_CATALOG[sef_key]
        sig = (sef_key, ch_start, ch_end, None)
        if sig not in seen_keys:
            seen_keys.add(sig)
            targets.append(
                {
                    "sefaria_node": sef_key,
                    "sefaria_book_ref": f"Shem MiShmuel, {sef_key}",
                    "section_id": sec_id,
                    "volume_id": vol_id,
                    "section_type": stype,
                    "order": ord_v,
                    "title_he": title_he,
                    "chapter_start": ch_start,
                    "chapter_end": ch_end,
                    "header_filter_regex": None,
                    "virtual_occasion_tag": None,
                    "year_min": year_bounds[0] if year_bounds else None,
                    "year_max": year_bounds[1] if year_bounds else None,
                }
            )

    return targets


def main() -> int:
    ap = argparse.ArgumentParser(description="Resolve arbitrary Shem MiShmuel range into range_plan.json")
    ap.add_argument("--range", required=True, help="Section name(s), volume:<id>, virtual slice, or Node:start-end")
    ap.add_argument("--years", default=None, help="Optional numeric Hebrew year filter, e.g. 5671-5678")
    ap.add_argument("--run-id", default=None, help="Run directory slug under local_db/runs/<run_id>")
    args = ap.parse_args()

    year_bounds = parse_years(args.years)
    targets = resolve_spec(args.range, year_bounds)

    slug = args.run_id or re.sub(r"[^a-z0-9]+", "-", args.range.lower()).strip("-") or "custom-range"
    run_dir = ROOT / "local_db" / "runs" / slug
    run_dir.mkdir(parents=True, exist_ok=True)

    plan = {
        "run_id": slug,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requested_range": args.range,
        "requested_years": list(year_bounds) if year_bounds else None,
        "index_cache_present": INDEX_CACHE.exists(),
        "targets": targets,
    }
    out_path = run_dir / "range_plan.json"
    out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Resolved {len(targets)} Sefaria node target(s) -> {out_path}")
    for t in targets:
        ch_lbl = f" [ch {t['chapter_start']}-{t['chapter_end']}]" if t["chapter_start"] else ""
        vf_lbl = f" [filter: {t['virtual_occasion_tag']}]" if t["virtual_occasion_tag"] else ""
        yr_lbl = f" [years: {t['year_min']}-{t['year_max']}]" if t["year_min"] else ""
        print(f"  - {t['sefaria_book_ref']} ({t['title_he']}, vol={t['volume_id']}){ch_lbl}{vf_lbl}{yr_lbl}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
