#!/usr/bin/env python3
"""
Clean User-Facing Term Glosses (`segments[].glosses_he`) & Refresh Fixed Rashei Tevos
Across Existing Corpus Shards (`data/maamarim/**/*.json`).

Actions performed:
  1. Re-extracts `rashei_tevos` using the updated `rashei_tevos_resolver.py` +
     `local_db/rashei_tevos_contextual_overrides.json`.
  2. Trims the 4 RT-padded Aramaic/Kabbalistic glosses so `phrase_he` targets ONLY
     the genuinely non-obvious sub-phrase without overlapping any `rashei_tevos` span.
  3. Drops all glosses violating `gloss_filter.check_gloss_quality()` (pure RT mirrors,
     RT-echoing glosses, mid-word RT slices, gershayim-RT-edge spans, or explicit
     "ראשי תיבות" abbreviation explanations) plus intra-maamar duplicates.
  4. Drops all curated obvious / plain-Hebrew / universally known / text-self-explained
     glosses so `glosses_he` explains ONLY genuinely non-obvious terms.

Usage:
  python scripts/clean_corpus_glosses.py --dry-run
  python scripts/clean_corpus_glosses.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import gloss_filter as gf
import rashei_tevos_resolver as rtr
from smlib.blind import gate
from smlib.io import ensure_utf8_stdio

DATA_DIR = ROOT / "data"
SHARDS_DIR = DATA_DIR / "maamarim"
MANIFEST_PATH = DATA_DIR / "manifest.json"

TRIMS: dict[tuple[str, int, str], tuple[str, str]] = {
    ("chanukah-5680-08", 9, 'כ"ש אנן דישראל בהדן'): (
        "אנן דישראל בהדן",
        "אנו שישראל עמנו ובזכותם אנו שולטים",
    ),
    ("vayeshev-5671-04", 1, 'ש"מ לדידי קיימא שעתא'): (
        "לדידי קיימא שעתא",
        "עבורי עומדת השעה וההזדמנות למצוה",
    ),
    ("vayeshev-5675-08", 5, 'נולד ביה"ש לימהלי\' ממ"נ'): (
        "לימהלי'",
        "שנמול אותו (לשון ארמית)",
    ),
    ("vayeshev-5677-02", 3, 'י"ב גבולי אלכסון'): (
        "גבולי אלכסון",
        "מושג קבלי מספר יצירה: שנים עשר קצוות המרחב הכוללים את הבריאה",
    ),
}

CURATED_OBVIOUS_DROPS: set[tuple[str, int, str]] = {
    ("chanukah-5671-03", 1, "הוא רשות"),
    ("chanukah-5671-05", 1, "שמאל דוחה"),
    ("chanukah-5671-05", 1, "מקו הימין"),
    ("chanukah-5671-06", 1, "להסיר המסכים"),
    ("chanukah-5672-03", 4, "למעלה מכל הפכים"),
    ("chanukah-5672-04", 4, "קאי לפניו ולאחריו"),
    ("chanukah-5672-04", 5, "דלא שכיח"),
    ("chanukah-5672-05", 3, "תמים דעות"),
    ("chanukah-5672-07", 2, "שבכלל דבריו דבריכם"),
    ("chanukah-5672-07", 3, "איש שעיר"),
    ("chanukah-5672-07", 5, "הלעיטני נא"),
    ("chanukah-5672-08", 3, "תעלומות חכמה"),
    ("chanukah-5672-08", 3, "מאין תמצא"),
    ("chanukah-5673-01", 2, "שתוק כך עלה במחשבה לפני"),
    ("chanukah-5673-01", 2, "ישראל עלו במחשבה"),
    ("chanukah-5673-01", 4, "תוכו רצוף אהבה"),
    ("chanukah-5673-01", 4, "ונטמתם בם"),
    ("chanukah-5673-02", 2, "גחלת הישראל"),
    ("chanukah-5673-02", 3, "מלך זקן וכסיל"),
    ("chanukah-5673-06", 2, "סר צלם מעליהם"),
    ("chanukah-5674-03", 2, "ונטמתם בם"),
    ("chanukah-5674-04", 5, "קדשים קלים"),
    ("chanukah-5674-04", 6, "שמא יטה"),
    ("chanukah-5674-04", 7, "אש היסודי"),
    ("chanukah-5674-05", 2, "סיבוב הגלגלים"),
    ("chanukah-5674-09", 2, "את כל הפכים"),
    ("chanukah-5674-09", 2, "משמרת למשמרת"),
    ("chanukah-5676-05", 2, "צדיק יסוד עולם"),
    ("chanukah-5676-05", 2, "ומר אמר חדא ומר אמר חדא ולא פליגי"),
    ("chanukah-5677-04", 4, "למרקו ולצחצחו"),
    ("chanukah-5677-05", 1, "פושטת צורה ולובשת צורה"),
    ("chanukah-5677-07", 2, "הדלקה עושה מצוה"),
    ("chanukah-5677-07", 3, "לבושי האדם"),
    ("chanukah-5678-01", 2, "דמפרסים ניסא"),
    ("chanukah-5678-05", 5, "מחייבי המציאות"),
    ("chanukah-5679-04", 4, "קליפה רעה"),
    ("chanukah-5679-07", 4, "מוח החכמה"),
    ("chanukah-5680-04", 4, "קליפת שכחה"),
    ("chanukah-5680-04", 8, "עוטה אור כשלמה"),
    ("chanukah-5680-06", 3, "מלך זקן וכסיל"),
    ("chanukah-5680-06", 4, "עון רבה"),
    ("chanukah-5680-07", 6, "רמה קרני"),
    ("chanukah-5680-10", 4, "פושט טלפיו"),
    ("chanukah-5680-10", 4, "שמאל דוחה"),
    ("chanukah-5681-01", 2, "רגלי תרתי משמע"),
    ("chanukah-5681-02", 3, "פלא עליון"),
    ("chanukah-5681-02", 4, "מעלין בקודש"),
    ("chanukah-5681-03", 2, "שתוק כך עלה במחשבה לפני"),
    ("chanukah-5681-03", 2, "אין מעבירין על האוכלין"),
    ("chanukah-5681-03", 3, "רביעית דם"),
    ("chanukah-5681-07", 2, "לפני ולפנים"),
    ("chanukah-5681-09", 1, "לשון ביקור"),
    ("chanukah-5681-09", 2, "מצות אנשים מלומדה"),
    ("chanukah-5681-09", 3, "ונקוטתם בפניכם"),
    ("chanukah-5681-10", 3, "חטאו בגלגל העין"),
    ("chanukah-5681-11", 3, "תקופת תמוז"),
    ("chanukah-5681-11", 4, "בהיר הוא בשחקים"),
    ("chanukah-5681-13", 1, "הכלב והגדי שקפצו מראש הגג"),
    ("chanukah-5683-01", 2, "נפשי כגמול עלי אמו"),
    ("chanukah-5683-01", 3, "מהות החסיד"),
    ("chanukah-5683-01", 5, "הוי עז כנמר"),
    ("chanukah-5683-03", 2, "כמה לך בשרי"),
    ("chanukah-5683-05", 2, "דרך ביאתך"),
    ("chanukah-5683-05", 3, "העלות לשורשו"),
    ("chanukah-5683-05", 3, "האדם עולם קטן"),
    ("chanukah-5683-06", 2, "ראש לאבות נזיקין"),
    ("chanukah-5683-06", 5, "שומר הברית"),
    ("chanukah-5683-07", 2, "לא ללמד על עצמו יצא אלא ללמד על הכלל כולו"),
    ("chanukah-5684-01", 3, "קבל עם"),
    ("chanukah-5684-02", 2, "נפשי יצאה בדברו"),
    ("chanukah-5684-02", 6, "שלך לעולם קיימת"),
    ("chanukah-5684-02", 7, "להארה למעלה מהשכל"),
    ("chanukah-5684-03", 1, "דקאי על מלחמת החשמונאים"),
    ("chanukah-5684-03", 2, "אש בלי להבה"),
    ("chanukah-5684-03", 3, "מקדשין עצמן במותר להם"),
    ("chanukah-5684-03", 4, "כי אם זכרתני אתך"),
    ("chanukah-5684-03", 5, "קשת גבורים חתים"),
    ("chanukah-5684-03", 5, "חצר, היכל, בית"),
    ("chanukah-5684-03", 6, "נושאים פנים בתורה"),
    ("chanukah-5684-03", 6, "עד כזית עד כביצה"),
    ("chanukah-5684-03", 7, "תנו ימים כנגד ימים"),
    ("chanukah-5684-03", 8, "להעבירם מחקי רצונך"),
    ("chanukah-5684-03", 9, "בחרבי ובקשתי"),
    ("chanukah-5684-03", 9, "צדיק יסוד עולם"),
    ("vayeshev-5671-03", 1, "מדת יסוד"),
    ("vayeshev-5671-05", 1, "לסמוך הכר להכר"),
    ("vayeshev-5671-06", 1, "נמתקה האהבה בשורשה"),
    ("vayeshev-5672-01", 7, "קבע תחומין"),
    ("vayeshev-5672-01", 7, "שתי שלחנות"),
    ("vayeshev-5672-03", 1, "נוגעין בדבר"),
    ("vayeshev-5672-05", 1, "לסמוך ירידה לירידה"),
    ("vayeshev-5673-01", 4, "האלקים אנה לידו"),
    ("vayeshev-5673-01", 5, "שמץ ונדנוד חטא"),
    ("vayeshev-5673-01", 6, "נורא עלילה"),
    ("vayeshev-5673-01", 7, "מר אמר חדא ומר אמר חדא ולא פליגי"),
    ("vayeshev-5673-04", 1, "הגעלה וליבון"),
    ("vayeshev-5675-03", 1, "רביעית דם"),
    ("vayeshev-5675-08", 4, "ערלות שלא בזמנה"),
    ("vayeshev-5675-10", 1, "עומר לגלגולת"),
    ("vayeshev-5675-11", 1, "הג-מל"),
    ("vayeshev-5675-11", 1, "ויום השלישי דשכם"),
    ("vayeshev-5676-01", 6, "המגולגלין"),
    ("vayeshev-5677-01", 5, "קני וקניזי וקדמוני"),
    ("vayeshev-5677-01", 9, "לבו חלל בקרבי"),
    ("vayeshev-5677-01", 11, "מקנה דבר שלא בא לעולם"),
    ("vayeshev-5677-01", 13, "לטובתינו נשברה רגל פרתינו"),
    ("vayeshev-5677-02", 2, "יסוד עולם"),
    ("vayeshev-5677-02", 5, "פרי מהירות חרטה"),
    ("vayeshev-5677-02", 6, "שאור שבעיסה"),
    ("vayeshev-5678-01", 7, "קרוץ מחומר"),
    ("vayeshev-5678-01", 11, "פועל יכול לחזור בו אפי' בחצי היום"),
    ("vayeshev-5678-01", 12, "צדיק יסוד עולם"),
    ("vayeshev-5678-01", 13, "דאית דין ואית דיין"),
    ("vayeshev-5678-01", 18, "גזירת תשלומין"),
    ("vayeshev-5678-02", 3, "קליפת אדום"),
    ("vayeshev-5678-03", 2, "שלום דקליפה"),
    ("vayeshev-5678-03", 3, "גרם מיתה"),
    ("vayeshev-5678-04", 2, "עבירה לשמה"),
    ("vayeshev-5678-04", 3, "עירוב הכוונה"),
    ("vayeshev-5679-01", 4, "כלול הוה"),
    ("vayeshev-5679-01", 5, "הממוצע בן גוף לנפש"),
    ("vayeshev-5679-02", 2, "טביעת עין הרוחני"),
    ("vayeshev-5679-03", 2, "אנה לידו"),
    ("vayeshev-5679-07", 1, "מגרה בך את הדוב"),
    ("vayeshev-5679-07", 2, "מגופה של שררה"),
    ("vayeshev-5679-07", 2, "סיפוק בידו"),
    ("vayeshev-5680-01", 3, "האלקים אנה לידו"),
    ("vayeshev-5680-01", 4, "צדיק יסוד עולם"),
    ("vayeshev-5680-01", 6, "אנשי צורה ושכליים"),
    ("vayeshev-5680-01", 7, "מדת צדיק"),
    ("vayeshev-5680-01", 8, "יישירם"),
    ("vayeshev-5680-01", 10, "לרוח ממללא"),
    ("vayeshev-5681-01", 4, "גדר האדם"),
    ("vayeshev-5681-01", 5, "הגדול לפי גדלו והקטן לפי קטנו"),
    ("vayeshev-5681-01", 10, "מעולם היחוד"),
    ("vayeshev-5683-01", 6, "יעקב שלימא"),
    ("vayeshev-5683-02", 2, "אין הראש בכלל הפשט שכבר הותז בשחיטה"),
}


def run_cleanup(*, apply: bool) -> int:
    ensure_utf8_stdio()
    overrides = rtr.load_contextual_overrides()
    shard_paths = sorted(SHARDS_DIR.rglob("*.json"))

    before_glosses = 0
    after_glosses = 0
    segs_with_glosses_before = 0
    segs_with_glosses_after = 0
    shards_modified = 0
    rt_spans_updated = 0
    trimmed = 0
    dropped_rt_guardrail = 0
    dropped_curated_obvious = 0
    dropped_duplicate = 0
    remaining_rt_overlaps: list[tuple[str, int, str, list[str]]] = []

    seen_trims: set[tuple[str, int, str]] = set()
    seen_curated: set[tuple[str, int, str]] = set()
    pending_writes: list[tuple[Path, dict[str, Any]]] = []

    for sp in shard_paths:
        doc = json.loads(sp.read_text(encoding="utf-8"))
        mid = doc["maamar_id"]
        shard_changed = False
        seen_gl_keys: set[str] = set()

        for seg in doc.get("segments", []):
            sidx = int(seg["seg_index"])
            raw = seg["source_raw"]

            old_rts = seg.get("rashei_tevos", [])
            new_rts = rtr.extract_rashei_tevos(raw, maamar_id=mid, seg_index=sidx, contextual_overrides=overrides)
            if new_rts != old_rts:
                old_by_span = {(r["char_start"], r["char_end"], r["abbr"]): r["expanded_he"] for r in old_rts}
                new_by_span = {(r["char_start"], r["char_end"], r["abbr"]): r["expanded_he"] for r in new_rts}
                all_keys = set(old_by_span) | set(new_by_span)
                rt_spans_updated += sum(1 for k in all_keys if old_by_span.get(k) != new_by_span.get(k))
                seg["rashei_tevos"] = new_rts
                shard_changed = True

            old_glosses = seg.get("glosses_he") or []
            before_glosses += len(old_glosses)
            if old_glosses:
                segs_with_glosses_before += 1

            new_glosses: list[dict[str, Any]] = []
            for gl in old_glosses:
                gs = int(gl["char_start"])
                ge = int(gl["char_end"])
                ph = str(gl["phrase_he"])
                gtxt = str(gl["gloss_he"])
                key = (mid, sidx, ph)

                if key in TRIMS:
                    seen_trims.add(key)
                    new_ph, new_gtxt = TRIMS[key]
                    win_lo = max(0, gs - 2)
                    win_hi = min(len(raw), ge + 2)
                    rel_pos = raw[win_lo:win_hi].find(new_ph)
                    gate(
                        rel_pos >= 0,
                        "clean_corpus_glosses",
                        "trim_target_missing",
                        f"Trim target {new_ph!r} not found in {mid} s{sidx} [{win_lo}:{win_hi}]",
                    )
                    gs = win_lo + rel_pos
                    ge = gs + len(new_ph)
                    gate(
                        raw[gs:ge] == new_ph,
                        "clean_corpus_glosses",
                        "trim_slice_mismatch",
                        f"Trim slice mismatch in {mid} s{sidx}: {raw[gs:ge]!r} != {new_ph!r}",
                    )
                    ph = new_ph
                    gtxt = new_gtxt
                    trimmed += 1
                    shard_changed = True
                elif key in CURATED_OBVIOUS_DROPS:
                    seen_curated.add(key)
                    dropped_curated_obvious += 1
                    shard_changed = True
                    continue

                reasons = gf.check_gloss_quality(raw, gs, ge, ph, gtxt, new_rts)
                if reasons:
                    dropped_rt_guardrail += 1
                    shard_changed = True
                    continue

                pkey = gf.normalize_gloss_phrase_key(ph)
                if pkey and pkey in seen_gl_keys:
                    dropped_duplicate += 1
                    shard_changed = True
                    continue
                if pkey:
                    seen_gl_keys.add(pkey)

                new_glosses.append(
                    {
                        "char_start": gs,
                        "char_end": ge,
                        "phrase_he": ph,
                        "gloss_he": gtxt,
                    }
                )
                ov_rts = [rt["abbr"] for rt in new_rts if max(gs, rt["char_start"]) < min(ge, rt["char_end"])]
                if ov_rts:
                    remaining_rt_overlaps.append((mid, sidx, ph, ov_rts))

            if new_glosses != old_glosses:
                shard_changed = True
            if new_glosses:
                seg["glosses_he"] = new_glosses
                after_glosses += len(new_glosses)
                segs_with_glosses_after += 1
            else:
                if "glosses_he" in seg:
                    seg.pop("glosses_he", None)
                    shard_changed = True

        if shard_changed:
            shards_modified += 1
            pending_writes.append((sp, doc))

    missing_trims = set(TRIMS) - seen_trims
    missing_curated = CURATED_OBVIOUS_DROPS - seen_curated
    if missing_trims or missing_curated:
        msg = f"Expected cleanup targets missing/unmatched: trims={sorted(missing_trims)}, curated={sorted(missing_curated)[:10]}"
        print(f"ERROR: {msg}")
        return 1

    if apply and pending_writes:
        from smlib.io import atomic_write_json

        if (DATA_DIR / "indexes").is_dir() and MANIFEST_PATH.exists():
            from smlib.audits_store import load_audits_doc
            from smlib.corpus_commit import rebuild_and_commit_corpus_indexes

            all_shard_docs = {str(d.get("maamar_id") or sp.stem): d for sp, d in pending_writes}
            for sp in shard_paths:
                if sp.stem not in all_shard_docs:
                    d_other = json.loads(sp.read_text(encoding="utf-8"))
                    all_shard_docs[str(d_other.get("maamar_id") or sp.stem)] = d_other
            audits_dir = DATA_DIR / "audits"
            audits_doc = load_audits_doc(audits_dir, manifest={}, root=ROOT) if audits_dir.exists() else {}
            rebuild_and_commit_corpus_indexes(
                data_dir=DATA_DIR,
                shard_docs=all_shard_docs,
                audits_doc=audits_doc,
                sqlite_path=ROOT / "local_db" / "sefaria.sqlite",
                changed_shard_writes=pending_writes,
                stage="clean_corpus_glosses",
            )
        else:
            for sp, doc in pending_writes:
                atomic_write_json(sp, doc)
            if MANIFEST_PATH.exists():
                mdoc = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
                mdoc["generated_at"] = datetime.now(timezone.utc).isoformat()
                atomic_write_json(MANIFEST_PATH, mdoc)

    mode_lbl = "APPLIED" if apply else "DRY-RUN"
    print(f"=== clean_corpus_glosses ({mode_lbl}) ===")
    print(f"  shards_scanned:           {len(shard_paths)}")
    print(f"  shards_modified:          {shards_modified}")
    print(f"  rt_spans_updated:         {rt_spans_updated}")
    print(f"  before_glosses:           {before_glosses}")
    print(f"  after_glosses:            {after_glosses}")
    print(f"  segs_with_glosses_before: {segs_with_glosses_before}")
    print(f"  segs_with_glosses_after:  {segs_with_glosses_after}")
    print(f"  trimmed:                  {trimmed}")
    print(f"  dropped_rt_guardrail:     {dropped_rt_guardrail}")
    print(f"  dropped_curated_obvious:  {dropped_curated_obvious}")
    print(f"  dropped_duplicate:        {dropped_duplicate}")
    print(f"  remaining_rt_overlaps:    {len(remaining_rt_overlaps)} -> {remaining_rt_overlaps}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Clean corpus glosses_he and refresh fixed rashei_tevos.")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--dry-run", action="store_true", help="Report exact changes without writing files")
    grp.add_argument("--apply", action="store_true", help="Write cleaned shards and refresh manifest timestamp")
    args = ap.parse_args()
    return run_cleanup(apply=bool(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
