#!/usr/bin/env python3
"""
Extract all vague/unspecific source attributions across the Shem MiShmuel corpus
(e.g., חכמי האמת, בספרים, בספה"ק, בכתבי האר"י / האריז"ל, המקובלים, המפרשים,
קושית הראשונים/האחרונים) into `local_db/vague_refs_inventory.json`.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import sys

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
from smlib.io import atomic_write_json  # noqa: E402

DATA_DIR = ROOT / "data" / "maamarim"
OUT_PATH = ROOT / "local_db" / "vague_refs_inventory.json"

DANGLING_ENDS = {
    "אמר",
    "ואמר",
    "אמרו",
    "שאמר",
    "לאמר",
    "את",
    "ואת",
    "אל",
    "על",
    "כל",
    "של",
    "כי",
    "אלא",
    "אם",
    "או",
    "לא",
    "ולא",
    "כדי",
    "שלא",
    "מה",
    "מי",
    "הוא",
    "היא",
    "זה",
    "זו",
    "עם",
    "בין",
    "מן",
    "עד",
    "פן",
    "הרי",
    "רבי",
    "ורבי",
    "רב",
    "בן",
    "ש",
    "ד",
    "ב",
    "ל",
    "כ",
    "מ",
    "ה",
    "ו",
    "הי",
    "שהי",
    "והי",
    "ולכך",
    "לכך",
    "וכי",
    "ודוק",
    "עש",
    "וא",
    "וכ",
    "וכו",
    "וגו",
}

VAGUE_CUE_RE = re.compile(
    r"(?:"
    r"בדברי\s+חכמי\s+האמת|לחכמי\s+האמת|בחכמי\s+האמת|חכמי\s+האמת|בעלי\s+האמת|חכמי\s+הקבלה"
    r"|בספרי\s+המקובלים|במקובלים|המקובלים|מקובלים"
    r"|בלקוטי\s+התורה\s+מהאריז[\"״]ל|בליקוטי\s+תורה\s+מהאריז[\"״]ל|בלקוטי\s+תורה\s+מהאריז[\"״]ל"
    r"|בכתבי\s+האר[\"״]י\s+ז[\"״]ל|בכתבי\s+האר[\"״]י|בכתבי\s+האריז[\"״]ל"
    r"|בדברי\s+האריז[\"״]ל|דברי\s+האריז[\"״]ל|בסדור\s+האריז[\"״]ל|בסידור\s+האריז[\"״]ל"
    r"|בהאריז[\"״]ל|מהאריז[\"״]ל|דהאריז[\"״]ל|והאר[\"״]י\s+ז[\"״]ל|והאר[\"״]י|האריז[\"״]ל"
    r"|מבואר\s+בספרים|והקשו\s+בספרים|איתא\s+בספרים|ידוע\s+בספרים|בספרים|הספרים"
    r"|דאיתא\s+בספה[\"״]ק|מבואר\s+בספה[\"״]ק|איתא\s+בספה[\"״]ק|בספה[\"״]ק|ספה[\"״]ק"
    r"|קושית\s+הראשונים|כתבו\s+הראשונים|הסכימו\s+הראשונים|קושית\s+האחרונים"
    r"|דחקו\s+המפרשים|מקשו\s+המפרשים|תמהו\s+המפרשים|כתבו\s+המפרשים|פי[\"׳]\s+המפרשים"
    r"|איתא\s+במפרשים|במפרשים|המפרשים|המפורשים"
    r"|(?:כמשל\s+|בדברי\s+|דברי\s+|כמ[\"״]ש\s+|וכמ[\"״]ש\s+|וכתב\s+|שכתב\s+|איתא\s+|דאיתא\s+|כדאיתא\s+|ב)?"
    r"(?:ה?זוה[\"״]ק|ה?זוהר(?:\s+הקדוש)?|ה?מדרש(?:\s+רבה)?|מדרש\s+תנחומא|ב?מד[\"״]ר|רש[\"״]י|ה?רמב[\"״]ן|ה?רמב[\"״]ם|"
    r"ה?גמרא|ה?ש[\"״]ס|ה?ירושלמי|ה?מהר[\"״]ל|ה?אריז[\"״]ל|ה?אר[\"״]י(?:\s+ז[\"״]ל)?|תוס['׳]|ספורנו|אור\s+החיים|ה?אלשיך|ה?של[\"״]ה)"
    r"\s+(?:במק[\"״׳']א|במקום\s+אחר)"
    r")"
)

LEAD_BACKTRACK_RE = re.compile(
    r"(?:עפ[\"״]י|כמ[\"״]ש|עפי[\"״]מ|ובא\s+הפי[\"׳]|והדבר\s+ידוע|וכי?דוע|כמו\s+ש?כתב[וה]?|"
    r"דאיתא|איתא|וכתב[וה]?|שפירשו|ופירשו|ש?דחקו)\s+$"
)

TRAILING_CUE_RE = re.compile(r"^(?:\s+ז[\"״]ל|\s+עכת?[\"״]ד|\s+עכ[\"״]ל)*\s*(?:[,:\]\)]|אך\b)")

PRE_INTRO_ONLY_RE = re.compile(r"^\s*(?:ו?הדבר\s+ידוע|ו?עוד\s+הדבר\s+ידוע|כידוע)\s*$")

STOP_BREAK_RE = re.compile(
    r"[,;:\]\)]|"
    r"\s+(?:ע\"ש|ע[\"״]ש|עכ[\"״]ד|עכ[\"״]ל|וק\"ל|ודו\"ק|וע\"כ|ולכך|לכך|ולפי|ולפ\"ז|ומעתה|אך|אבל|רק|ולהנ\"ל|ובזה)\b"
)


EXTERNAL_BMAK_RE = re.compile(r"(?:במק[\"״׳']א|במקום\s+אחר)")


def classify_cue_family(cue: str) -> str:
    if EXTERNAL_BMAK_RE.search(cue):
        return "external_work_bmak"
    if any(x in cue for x in ('אר"י', "אר״י", "אריז")):
        return "arizal_lurianic"
    if any(x in cue for x in ("חכמי האמת", "בעלי האמת", "חכמי הקבלה", "מקובלים")):
        return "kabbalah_chachmei_haemet"
    if "ספרים" in cue or 'ספה"ק' in cue or "ספה״ק" in cue:
        return "seforim_general"
    if any(x in cue for x in ("ראשונים", "אחרונים")):
        return "rishonim_acharonim"
    return "mefarshim"


def compute_clause_anchor(raw: str, cue_start: int, cue_end: int) -> tuple[int, int, str]:
    """
    Compute a clean clause-bounded anchor capturing the vague cue and its attributed thesis
    (handling both forward cues like `איתא בספרים ד...` and trailing cues like `...כידוע בכתבי האריז"ל:`).
    """
    cs = cue_start
    ce = cue_end

    # Check if this is a trailing cue right before comma/colon/closing bracket (e.g., "...שהן העיינין כידוע בכתבי האריז\"ל:")
    tail = raw[cue_end:]
    prev_slice = raw[:cue_start]
    m_prev_all = list(re.finditer(r"[,:\[\(\n]", prev_slice))
    prev_seg = prev_slice[m_prev_all[-1].end() :] if m_prev_all else prev_slice[-90:]
    is_trailing = (
        bool(TRAILING_CUE_RE.match(tail))
        and not re.match(r"^\s*[,:]\s*(?:וז[\"״]ל|המחלק|כי\b)", tail)
        and not PRE_INTRO_ONLY_RE.match(prev_seg)
    )

    if is_trailing:
        # Walk backwards to previous comma/colon/open bracket to capture the thesis BEFORE the cue!
        if m_prev_all:
            cs = max(m_prev_all[-1].end(), cue_start - 135)
        else:
            cs = max(0, cue_start - 110)
        m_trail_end = re.match(r"^(?:\s+ז[\"״]ל|\s+עכת?[\"״]ד|\s+עכ[\"״]ל)*", tail)
        ce = cue_end + (m_trail_end.end() if m_trail_end else 0)
    else:
        # Include short preposition before cue (e.g. עפ"י / כידוע / כמו שכתבו / ודחקו)
        prefix_slice = raw[max(0, cs - 22) : cs]
        m_lead = LEAD_BACKTRACK_RE.search(prefix_slice)
        if m_lead:
            cs -= len(m_lead.group(0))

        # Walk forward across the attributed clause
        search_pos = 0
        # Handle "ד"ה ולמה, וז"ל ..." or "המחלק ... כתב ..." parenthetical comma
        m_vzl = re.match(r"^[^,;:\]\)]{0,45},\s*(?:וז[\"״]ל|המחלק[^,]{1,40},)\s*", tail)
        if m_vzl:
            search_pos = m_vzl.end()
        elif re.match(r"^\s*[,:]\s*(?:וז[\"״]ל)?", tail) and tail.lstrip()[:1] in (",", ":"):
            m_comma = re.match(r"^\s*[,:]\s*(?:וז[\"״]ל\s*)?", tail)
            if m_comma:
                search_pos = m_comma.end()

        m_brk = STOP_BREAK_RE.search(tail, search_pos)
        if m_brk:
            pos = m_brk.start()
            if pos < 18:
                m_next = STOP_BREAK_RE.search(tail, m_brk.end())
                if m_next and m_next.start() <= 165:
                    pos = m_next.start()
            ce = cue_end + pos
        else:
            ce = len(raw)

    # Cap max anchor span to ~180 chars cleanly (keep rightmost if trailing, leftmost if forward)
    if ce - cs > 180:
        if is_trailing:
            cs = ce - 165
            sp_pos = raw.find(" ", cs, cue_start)
            if sp_pos != -1:
                cs = sp_pos + 1
        else:
            cut_slice = raw[cs : cs + 180]
            comma_pos = cut_slice.rfind(",")
            if comma_pos >= 55:
                ce = cs + comma_pos
            else:
                sp_pos = cut_slice.rfind(" ")
                if sp_pos > 25:
                    ce = cs + sp_pos

    while ce > cs and raw[ce - 1] in " \t\n,.;:-(":
        ce -= 1
    while ce > cs and raw[cs] in " \t\n,.;:-(":
        cs += 1

    # Strip any trailing dangling word (reporting verbs, bare prepositions, conjunctions)
    while ce > cs:
        toks = raw[cs:ce].split()
        if len(toks) <= 2:
            break
        last_tok = toks[-1]
        last_clean = re.sub(r"[^\u05D0-\u05EA]", "", last_tok)
        prev_clean = re.sub(r"[^\u05D0-\u05EA]", "", toks[-2]) if len(toks) >= 2 else ""
        if last_clean == "מה" and prev_clean in ("כח", "ה"):
            break
        if last_clean in DANGLING_ENDS and last_clean not in ("ש", "ד") and last_tok not in ('ע"ז', 'ג"כ'):
            # Note: allow acronyms except וכו'/וגו'/עכ"ד/ע"ש
            if not any(q in last_tok for q in ('"', "״", "'", "׳")) or last_clean in ("וכו", "וגו"):
                ce = cs + raw[cs:ce].rfind(last_tok)
                while ce > cs and raw[ce - 1] in " \t\n,.;:-":
                    ce -= 1
                continue
        break

    # Align cleanly to whole-token boundaries
    while cs > 0 and raw[cs - 1] not in " \t\n([,\"'":
        cs -= 1
    while ce < len(raw) and raw[ce] not in ' \t\n.,;:!?)]}"':
        ce += 1
    while ce > cs and raw[ce - 1] in " \t\n,.;:-[":
        ce -= 1

    return cs, ce, raw[cs:ce]


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract vague source attributions across Shem MiShmuel shards.")
    ap.add_argument(
        "--run-dir",
        default=None,
        help="Run directory (writes <run-dir>/vague_refs_inventory.json and scopes via deterministic_packets.json / range_plan.json)",
    )
    ap.add_argument(
        "--sections", default=None, help="Optional comma-separated section_id filter (e.g. vayeshev,chanukah)"
    )
    ap.add_argument("--out", default=None, help="Explicit output JSON path override")
    args = ap.parse_args()

    run_dir = Path(args.run_dir) if args.run_dir else None
    out_path = Path(args.out) if args.out else (run_dir / "vague_refs_inventory.json" if run_dir else OUT_PATH)

    target_mids: set[str] | None = None
    target_secs: set[str] | None = None
    if args.sections:
        target_secs = {s.strip().lower() for s in args.sections.split(",") if s.strip()}
    elif run_dir:
        det_p = run_dir / "deterministic_packets.json"
        plan_p = run_dir / "range_plan.json"
        if det_p.exists():
            target_mids = {p["maamar_id"] for p in json.loads(det_p.read_text(encoding="utf-8")) if p.get("maamar_id")}
        elif plan_p.exists():
            target_secs = {
                t["section_id"].lower()
                for t in json.loads(plan_p.read_text(encoding="utf-8")).get("targets", [])
                if t.get("section_id")
            }

    shards = sorted(DATA_DIR.rglob("*.json"))
    scanned_shards = 0
    scanned_mids: list[str] = []
    raw_hits = 0
    already_resolved = []
    items: list[dict[str, Any]] = []
    family_counts = Counter()

    for sf in shards:
        doc = json.loads(sf.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        sec_id = doc["section_id"]
        if target_mids is not None and mid not in target_mids:
            continue
        if target_secs is not None and sec_id.lower() not in target_secs:
            continue
        scanned_shards += 1
        scanned_mids.append(mid)
        resolved_cits = [c for c in doc.get("citations", []) if c.get("attribution_note_he")]
        cits_by_seg: dict[int, list[dict[str, Any]]] = {}
        for c in resolved_cits:
            cits_by_seg.setdefault(c["seg_index"], []).append(c)

        for seg in doc["segments"]:
            s_idx = seg["seg_index"]
            raw = seg["source_raw"]
            seen_spans: list[tuple[int, int]] = []

            for m in VAGUE_CUE_RE.finditer(raw):
                cue_s, cue_e = m.start(), m.end()
                if any(cue_s < se and ss < cue_e for ss, se in seen_spans):
                    continue
                seen_spans.append((cue_s, cue_e))
                raw_hits += 1
                cue_txt = m.group(0)

                cs, ce, exact = compute_clause_anchor(raw, cue_s, cue_e)
                seg_resolved = cits_by_seg.get(s_idx, [])
                matched_existing = next(
                    (
                        f"{c['citation_id']} -> {c['sefaria_ref']}"
                        for c in seg_resolved
                        if c["source_anchor"]["char_start"] <= cue_s and cue_e <= c["source_anchor"]["char_end"]
                    ),
                    None,
                )
                if matched_existing:
                    already_resolved.append(
                        {"maamar_id": mid, "seg_index": s_idx, "cue": cue_txt, "existing": matched_existing}
                    )
                    continue

                fam = classify_cue_family(cue_txt)
                family_counts[fam] += 1
                ctx_s = max(0, min(cs, cue_s) - 45)
                ctx_e = min(len(raw), max(ce + 60, cue_e + 180))
                items.append(
                    {
                        "vague_id": f"vag-{mid}-{s_idx:02d}-{len(items) + 1:03d}",
                        "maamar_id": mid,
                        "section_id": sec_id,
                        "seg_index": s_idx,
                        "shard_path": str(sf.relative_to(ROOT)).replace("\\", "/"),
                        "cue": cue_txt,
                        "cue_family": fam,
                        "cue_char_start": cue_s,
                        "cue_char_end": cue_e,
                        "source_anchor": {
                            "char_start": cs,
                            "char_end": ce,
                            "exact_text": exact,
                        },
                        "context_he": raw[ctx_s:ctx_e],
                        "step_he": seg.get("step_he", ""),
                    }
                )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "total_shards_scanned": scanned_shards,
        "target_maamar_ids": sorted(scanned_mids),
        "raw_cue_matches": raw_hits,
        "already_resolved_count": len(already_resolved),
        "already_resolved": already_resolved,
        "unresolved_vague_count": len(items),
        "counts_by_family": dict(family_counts),
        "items": items,
    }
    atomic_write_json(out_path, payload)
    print(
        f"Scanned {scanned_shards} shards: {raw_hits} vague cues -> {len(already_resolved)} already resolved, {len(items)} to resolve -> {out_path}"
    )
    print("By family:", dict(family_counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
