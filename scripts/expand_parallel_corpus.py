#!/usr/bin/env python3
"""
Parallel Corpus Expander & Full 9-Volume Shem MiShmuel Indexer.

Decouples online fetching (`--fetch`, run with BypassSandbox=true when network is needed)
from deterministic local SQLite indexing (`--index`, run inside the sandbox):

  1. Co-citation backfill: Fetches Sefaria `/api/links/<ref>?with_text=1` for all verified
     corpus citation refs not yet cached in `local_db/sefaria_raw/cocitations/`, filtering
     out modern/English/non-classical entries via `hebrew_ref_resolver.is_non_classical_ref`.
  2. Sparse / missing 7-strata parallel works: Fetches key Parshanut, Maharsha, Machshavah,
     Lomdus, Maharal, and Chassidic works into `local_db/sefaria_raw/parallel_works/`.
  3. Full 9-volume Shem MiShmuel corpus: Fetches all 68 nodes from `NODE_CATALOG` into
     `local_db/sefaria_raw/shem_mishmuel_full/`, splits multi-discourse chapters using
     `maamar_splitter.propose_chapter_splits()`, and indexes cohesive maamar units into
     `shem_mishmuel_corpus` + `shem_mishmuel_corpus_fts`.
  4. Re-classifies `segments.intellectual_stream` across all 9 schema enums, removes any
     historically polluted `Chiddushei Ag*` Gemara fallback rows, and maintains 1:1 FTS5
     uniqueness (no duplicate rows in `segments_fts` or `shem_mishmuel_corpus_fts`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
import functools
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_external_cocitations as bec
import fetch_tanach_and_refs as ftr
import hebrew_ref_resolver as hrr
import maamar_splitter as ms
from smlib import net as smnet
from smlib.schemas import OtzariaTargetPreflightReport
from smlib.catalog import (
    NODE_CATALOG,
    STREAM_PREFIX_RULES,
    classify_stream as _catalog_classify_stream,
)
from smlib.hebrew_norm import norm_cons as _sm_norm_cons
from smlib.hebrew_text import (
    DIACRITICS_RE,
    HTML_TAG_RE,
    clean_he as _sm_clean_he,
)
from smlib.io import (
    atomic_write_json,
    atomic_write_text,
    bump_sqlite_corpus_epoch,
    ensure_external_content_fts_schema,
    ensure_sefaria_indexes,
    is_external_content_fts,
    open_sqlite,
)
from smlib.logging_utils import get_logger
from smlib.works_registry import get_works_registry
from smlib.sefaria_client import verify_title_match

log = get_logger("expand_parallel_corpus")

DB_PATH = ROOT / "local_db" / "sefaria.sqlite"
RAW_DIR = ROOT / "local_db" / "sefaria_raw"
COCITE_DIR = RAW_DIR / "cocitations"
PW_DIR = RAW_DIR / "parallel_works"
PW_IDX_DIR = PW_DIR / "_indexes"
SM_FULL_DIR = RAW_DIR / "shem_mishmuel_full"
DATA_MAAMARIM = ROOT / "data" / "maamarim"

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ShemMiShmuelResearch/2.0; +https://sefaria.org)"}
RATE_LIMITER = smnet.HostRateLimiter()

HTML_RE = HTML_TAG_RE
NIKUD_RE = DIACRITICS_RE
NON_HEB_SPACE_RE = re.compile(r"[^\u05D0-\u05EA\s]+")

# Imported from smlib.catalog: STREAM_LABELS_HE, STREAM_PREFIX_RULES
# Allowed Talmud & Midrash cocitation categories (besides explicit prefixes above)
CURATED_PREFIXES = tuple(rule[0] for rule in STREAM_PREFIX_RULES)

# Target parallel works specs: (slug, candidate_sefaria_titles, section_filter_regex_or_None, max_leaves)
TARGET_PARALLEL_WORKS: list[tuple[str, list[str], str | None, int]] = [
    # Parshanut & Aggadah
    ("haamek_davar_genesis", ["Haamek Davar on Genesis"], r"37|38|39|40|Vayeshev|1|28", 12),
    ("meshech_chokhmah", ["Meshech Chokhmah"], r"Bereshit|Vayetzei|Vayeshev|Miketz|Bo|Beshalach|Yitro", 18),
    ("or_hachaim_genesis", ["Or HaChaim on Genesis"], r"(?:^| )(?:1|15|37|38|39|40)(?::|$|\s)", 14),
    ("kli_yakar_genesis", ["Kli Yakar on Genesis"], r"(?:^| )(?:1|37|38|39|40)(?::|$|\s)", 14),
    ("ramban_genesis", ["Ramban on Genesis"], r"(?:^| )(?:1|15|37|38|39|40|49)(?::|$|\s)", 14),
    ("sforno_genesis", ["Sforno on Genesis"], r"(?:^| )(?:1|15|37|38|39|40)(?::|$|\s)", 14),
    (
        "rabbeinu_bahya_bereshit",
        ["Rabbeinu Bahya, Bereshit", "Rabeinu Bahya, Bereshit"],
        r"Vayeshev|Miketz|Bereshit|Vayishlach",
        14,
    ),
    ("akeidat_yitzchak", ["Akeidat Yitzchak"], None, 24),
    ("panim_yafot", ["Panim Yafot", "Panim Yafot on Torah"], r"Bereshit|Vayeshev|Miketz", 10),
    ("alshich_genesis", ["Torat Moshe on Genesis", "Alshich on Genesis"], r"(?:^| )(?:37|38|39|40)(?::|$|\s)", 12),
    ("iyun_yaakov", ["Iyun Yaakov"], None, 20),
    # Machshavah & Lomdus
    ("derashot_haran", ["Derashot HaRan"], None, 15),
    ("kuzari", ["Kuzari"], None, 12),
    ("mesillat_yesharim", ["Mesillat Yesharim"], None, 30),
    ("nefesh_hachayim", ["Nefesh HaChayim"], None, 25),
    ("derekh_chayim", ["Derekh Chayim"], None, 15),
    ("beer_hagolah_maharal", ["Be'er HaGolah"], None, 15),
    ("tiferet_yisrael", ["Tiferet Yisrael"], None, 35),
    ("gevurot_hashem", ["Gevurot Hashem"], None, 30),
    (
        "sefer_hachinukh",
        ["Sefer HaChinukh"],
        r"\b(?:1|2|16|21|24|25|26|31|32|95|102|116|130|296|311|325|330|419|420|488|545|613)\b",
        30,
    ),
    # Chassidus missing/sparse chapters
    ("noam_elimelech", ["Noam Elimelech"], r"Bereshit|Vayeshev|Miketz|Chayei|Likkut", 16),
    (
        "sefat_emet_gen_chan",
        ["Sefat Emet, Genesis", "Sefat Emet on Torah, Genesis"],
        r"Vayeshev|Miketz|Chanukah|Bereshit",
        20,
    ),
    ("sefat_emet_chanukah", ["Sefat Emet, Chanukah", "Sefat Emet, Festivals, Chanukah"], None, 15),
    ("kedushat_levi", ["Kedushat Levi"], r"Vayeshev|Miketz|Chanukah|Purim|Bereshit", 18),
    ("mei_hashiloach", ["Mei HaShiloach"], r"Vayeshev|Miketz|Chanukah|Bereshit|Shabbat", 18),
    ("peri_tzadik_v_c", ["Peri Tzadik"], r"Vayeshev|Miketz|Chanukah", 18),
    ("bnei_yissaschar_kc", ["Bnei Yissaschar"], r"Kislev|Tevet|Shabbat", 16),
    ("tiferet_shlomo", ["Tiferet Shlomo"], r"Vayeshev|Miketz|Chanukah", 16),
    ("ohev_yisrael", ["Ohev Yisrael"], r"Vayeshev|Miketz|Chanukah", 14),
    ("maor_vashemesh", ["Maor VaShemesh"], r"Vayeshev|Miketz|Chanukah", 14),
    ("degel_machaneh_ephraim", ["Degel Machaneh Ephraim"], r"Vayeshev|Miketz|Chanukah", 14),
    ("torah_or", ["Torah Or"], r"Vayeshev|Miketz|Chanukah|Bereshit", 14),
]

LITURGY_AND_RESCUE_WORKS: list[tuple[str, list[str], str | None, int]] = [
    ("pesach_haggadah", ["Pesach Haggadah"], None, 40),
    ("siddur_ashkenaz", ["Siddur Ashkenaz"], None, 120),
    ("machzor_rosh_hashanah", ["Machzor Rosh Hashanah Ashkenaz", "Machzor Rosh Hashanah"], None, 80),
    ("mekhilta_yishmael", ["Mekhilta d'Rabbi Yishmael", "Mekhilta DeRabbi Yishmael"], None, 90),
    ("sefer_mitzvot_gadol", ["Sefer Mitzvot Gadol"], None, 120),
    ("yosippon", ["Yosippon", "Sefer Yosippon"], None, 80),
    ("tosafot_shabbat", ["Tosafot on Shabbat"], None, 80),
]

LITURGY_AND_RESCUE_DIRECT_REFS: list[str] = [
    "Zohar 1:2b",
    "Zohar 1:59b",
    "Zohar 1:122a",
    "Zohar 1:137b",
    "Zohar 1:171b",
    "Zohar 1:174b",
    "Zohar 1:180a",
    "Zohar 1:235b",
    "Zohar 2:34a",
    "Zohar 2:85a",
    "Zohar 3:46b",
    "Zohar 3:95a",
    "Pesach Haggadah, Maggid",
    "Siddur Ashkenaz, Weekday, Shacharit, Amidah, Thanksgiving, Al HaNissim",
    "Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Ma'oz Tzur",
    "Siddur Ashkenaz, Festivals, Chanukah, Candle Lighting, Hanerot Halalu",
    "Siddur Ashkenaz, Festivals, Hallel",
]

_PRINT_LOCK = threading.Lock()


def safe_print(msg: str) -> None:
    with _PRINT_LOCK:
        print(msg, flush=True)


def safe_name(s: str) -> str:
    h = hashlib.md5(s.encode("utf-8")).hexdigest()[:8]
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_")[:72]
    return f"{slug}_{h}"


def clean_he(text: str) -> str:
    return _sm_clean_he(text)


def norm_cons(text: str) -> str:
    s = _sm_norm_cons(text)
    s = NON_HEB_SPACE_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def make_shingles(cons: str) -> str:
    words = [w for w in cons.split() if len(w) >= 2]
    if len(words) < 4:
        return cons
    return " ".join("_".join(words[i : i + 4]) for i in range(len(words) - 3))


def sefaria_url_for_ref(ref: str) -> str:
    enc = urllib.parse.quote(ref.replace(" ", "_").replace(":", "."))
    return f"https://www.sefaria.org/{enc}"


def classify_stream(sefaria_ref: str, book_he: str = "", category: str = "") -> tuple[str, str, str, str, str]:
    """Return (stream_id, stream_label_he, book_he, author_he, category)."""
    return _catalog_classify_stream(sefaria_ref, book_he, category)


def auth_he_for_cat(cat_l: str) -> str:
    if "midrash" in cat_l:
        return 'חז"ל'
    if "talmud" in cat_l or "bavli" in cat_l:
        return "תלמוד בבלי"
    if "liturgy" in cat_l or "siddur" in cat_l or "machzor" in cat_l:
        return "נוסח התפילה והפיוטים"
    return "ראשונים / קבלה"


def is_curated_cocite_target(target_ref: str, category: str) -> bool:
    if not target_ref or hrr.is_non_classical_ref(target_ref):
        return False
    if target_ref.startswith(CURATED_PREFIXES):
        return True
    cat_l = (category or "").lower()
    if any(k in cat_l for k in ("midrash", "chasid", "kabbal", "halakh", "philosophy", "commentary", "musar")):
        return True
    return False


http_get_json = functools.partial(
    smnet.http_get_status_json,
    headers=HEADERS,
    rate_limiter=RATE_LIMITER,
    not_found_statuses=(),
    sefaria_error_as_404=False,
)


def verify_sefaria_title_match(requested_ref: str, data: dict[str, Any]) -> bool:
    """Prevent Sefaria fallback pollution via shared client title-match guard."""
    return verify_title_match(
        requested_ref,
        str(data.get("ref") or ""),
        str(data.get("indexTitle") or data.get("title") or ""),
    )


def fetch_cocitations_phase(dry_run: bool = False) -> None:
    verified_refs: set[str] = set()
    reg_epc = get_works_registry()
    for p in sorted(DATA_MAAMARIM.rglob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        for c in d.get("citations", []):
            sr = (c.get("sefaria_ref") or "").strip()
            if not sr or c.get("source_text_available") is False:
                continue
            if reg_epc.is_external_ref(sr):
                continue
            verified_refs.add(sr)

    already_db: set[str] = set()
    if DB_PATH.exists():
        with open_sqlite(DB_PATH, readonly=True) as con:
            already_db = {r[0] for r in con.execute("SELECT DISTINCT anchor_ref FROM cocitations")}

    todo: list[str] = []
    for sr in sorted(verified_refs):
        fpath = COCITE_DIR / f"{safe_name(sr)}.json"
        if not fpath.exists() and sr not in already_db:
            todo.append(sr)

    safe_print(
        f"[cocitations] {len(verified_refs)} verified corpus refs ({len(already_db)} in DB) -> {len(todo)} uncached to fetch."
    )
    if dry_run or not todo:
        return
    COCITE_DIR.mkdir(parents=True, exist_ok=True)

    def _worker(sr: str) -> tuple[str, int, int]:
        enc = urllib.parse.quote(sr.replace(" ", "_").replace(":", "."))
        status, data = http_get_json(f"https://www.sefaria.org/api/links/{enc}?with_text=1", retries=2, timeout=22)
        fpath = COCITE_DIR / f"{safe_name(sr)}.json"
        kept: list[dict[str, Any]] = []
        if status == 200 and isinstance(data, list):
            for lk in data:
                tref = (lk.get("ref") or lk.get("sourceRef") or "").strip()
                cat = lk.get("category") or ""
                he = lk.get("he")
                if isinstance(he, list):
                    he = " ".join(clean_he(x) for x in he if x)
                else:
                    he = clean_he(str(he or ""))
                if tref and he and is_curated_cocite_target(tref, cat):
                    ct = lk.get("collectiveTitle") or {}
                    kept.append(
                        {
                            "anchor_ref": sr,
                            "ref": tref,
                            "category": cat,
                            "book_he": (ct.get("he") if isinstance(ct, dict) else "") or "",
                            "he": he,
                        }
                    )
            atomic_write_json(fpath, kept, indent=None)
            return sr, status, len(kept)
        if status in (400, 404):
            atomic_write_json(fpath, [], indent=None)
        return sr, status, 0

    done = 0
    ok_links = 0
    err_cnt = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_worker, sr) for sr in todo]
        for fut in as_completed(futs):
            done += 1
            _sr, st, cnt = fut.result()
            ok_links += cnt
            if st == 0:
                err_cnt += 1
            if done % 100 == 0 or done == len(todo):
                safe_print(
                    f"  [cocitations] {done}/{len(todo)} done (curated links kept: {ok_links}, errors: {err_cnt})"
                )


def extract_index_leaves(node: dict[str, Any], prefix: str = "") -> list[dict[str, str]]:
    titles = node.get("titles", [])
    en_title = (
        node.get("title")
        or node.get("sharedTitle")
        or next((t["text"] for t in titles if t.get("lang") == "en" and t.get("primary")), "")
        or node.get("key")
        or ""
    )
    if en_title == "default":
        full_en = prefix
    elif prefix:
        full_en = f"{prefix}, {en_title}" if en_title else prefix
    else:
        full_en = en_title

    out: list[dict[str, str]] = []
    if "nodes" in node and isinstance(node["nodes"], list):
        for child in node["nodes"]:
            out.extend(extract_index_leaves(child, full_en))
    elif full_en:
        he_title = node.get("heTitle") or next(
            (t["text"] for t in titles if t.get("lang") == "he" and t.get("primary")), ""
        )
        out.append({"ref_prefix": full_en, "he": he_title, "depth": str(node.get("depth") or 1)})
    return out


def _fetch_work_spec_list(
    work_specs: list[tuple[str, list[str], str | None, int]],
    dry_run: bool = False,
) -> None:
    if not dry_run:
        PW_DIR.mkdir(parents=True, exist_ok=True)
        PW_IDX_DIR.mkdir(parents=True, exist_ok=True)
    for slug, cand_titles, sec_re_pat, max_leaves in work_specs:
        wdir = PW_DIR / slug
        existing_jsons = list(wdir.glob("*.json")) if wdir.is_dir() else []
        if existing_jsons:
            safe_print(f"  [work skip cached] {slug} ({len(existing_jsons)} leaf file(s))")
            continue
        if dry_run:
            safe_print(f"  [work dry-run] {slug} ({cand_titles[0]}) max_leaves={max_leaves}")
            continue
        wdir.mkdir(parents=True, exist_ok=True)

        idx_data = None
        chosen_title = ""
        for cand in cand_titles:
            idx_path = PW_IDX_DIR / f"{safe_name(cand)}.json"
            if idx_path.exists():
                idx_data = json.loads(idx_path.read_text(encoding="utf-8"))
                chosen_title = cand
                break
            enc = urllib.parse.quote(cand.replace(" ", "_"))
            st, d = http_get_json(f"https://www.sefaria.org/api/v2/raw/index/{enc}", retries=2, timeout=20)
            if st == 200 and isinstance(d, dict) and not d.get("error"):
                atomic_write_json(idx_path, d, indent=None)
                idx_data = d
                chosen_title = cand
                break

        leaves: list[str] = []
        if idx_data and "schema" in idx_data:
            raw_leaves = extract_index_leaves(idx_data["schema"])
            for lf in raw_leaves:
                rp = lf["ref_prefix"]
                if rp.lower().endswith(("introduction", "cover", "title page")):
                    continue
                if sec_re_pat and not re.search(sec_re_pat, rp, re.IGNORECASE):
                    continue
                leaves.append(rp)
            if len(leaves) == 1 and int(raw_leaves[0]["depth"]) >= 2 and not sec_re_pat:
                leaves = [leaves[0]]
            elif len(leaves) == 1 and int(raw_leaves[0]["depth"]) >= 2 and sec_re_pat:
                nums = re.findall(r"\b\d+\b", sec_re_pat)
                if nums:
                    leaves = [f"{leaves[0]} {n}" for n in nums[:max_leaves]]
        elif chosen_title:
            leaves = [chosen_title]

        if not leaves and cand_titles:
            leaves = [cand_titles[0]]

        leaves = leaves[:max_leaves]
        fetched_cnt = 0
        for lf_ref in leaves:
            fpath = wdir / f"{safe_name(lf_ref)}.json"
            if fpath.exists():
                continue
            enc = urllib.parse.quote(lf_ref.replace(" ", "_").replace(":", "."))
            st, txt_data = http_get_json(
                f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0",
                retries=2,
                timeout=25,
            )
            if (
                st == 200
                and isinstance(txt_data, dict)
                and not txt_data.get("error")
                and verify_sefaria_title_match(lf_ref, txt_data)
            ):
                atomic_write_json(fpath, txt_data, indent=None)
                fetched_cnt += 1
            elif st in (400, 404) or (st == 200 and isinstance(txt_data, dict)):
                atomic_write_json(fpath, {"error": f"status_{st}_or_mismatch", "requested_ref": lf_ref}, indent=None)
            time.sleep(0.15)
        safe_print(
            f"  [work fetched] {slug} ({chosen_title or cand_titles[0]}): {fetched_cnt}/{len(leaves)} leaf files"
        )


def fetch_liturgy_and_rescue_phase(dry_run: bool = False) -> None:
    safe_print(
        f"[liturgy_and_rescue] Fetching {len(LITURGY_AND_RESCUE_WORKS)} Sefaria liturgy/rescue works + "
        f"{len(LITURGY_AND_RESCUE_DIRECT_REFS)} guarded direct rescue refs..."
    )
    _fetch_work_spec_list(LITURGY_AND_RESCUE_WORKS, dry_run=dry_run)
    if dry_run:
        return
    ftr.CITED_REFS_DIR.mkdir(parents=True, exist_ok=True)
    ok_dir = 0
    for sref in LITURGY_AND_RESCUE_DIRECT_REFS:
        cfile = ftr.CITED_REFS_DIR / f"{ftr.safe_slug(sref)}.json"
        if cfile.exists():
            try:
                old_obj = json.loads(cfile.read_text(encoding="utf-8"))
                if old_obj.get("http_status") == 200 and ftr.verify_fetched_ref_matches_requested(
                    sref, old_obj.get("data")
                ):
                    ok_dir += 1
                    continue
            except (OSError, ValueError) as exc:
                log.debug("Ignoring unreadable direct ref cache %s (%s)", cfile, exc)
        resolved_ref, st, data, extras = ftr.resolve_sefaria_ref_with_rescue(sref)
        if st == 200 and ftr.verify_fetched_ref_matches_requested(sref, data):
            atomic_write_json(
                cfile,
                {"requested_ref": sref, "resolved_ref": resolved_ref, "http_status": 200, "data": data},
                indent=None,
            )
            for ex_ref, ex_data in extras:
                ex_f = ftr.CITED_REFS_DIR / f"{ftr.safe_slug(ex_ref)}.json"
                if not ex_f.exists() and ftr.verify_fetched_ref_matches_requested(ex_ref, ex_data):
                    atomic_write_json(ex_f, {"requested_ref": ex_ref, "http_status": 200, "data": ex_data}, indent=None)
            ok_dir += 1
        elif st in (400, 404) or (st == 200 and isinstance(data, dict)):
            atomic_write_json(
                cfile,
                {"requested_ref": sref, "http_status": st, "error_or_mismatch": True},
                indent=None,
            )
    safe_print(
        f"[liturgy_and_rescue] Guarded direct rescue refs verified: {ok_dir}/{len(LITURGY_AND_RESCUE_DIRECT_REFS)}"
    )


def fetch_parallel_works_phase(dry_run: bool = False) -> None:

    # Dynamic Maharsha Tractate works from top 40 cited dapim in data/maamarim
    talmud_dapim_counts: dict[tuple[str, str], int] = {}
    for p in DATA_MAAMARIM.rglob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        for c in d.get("citations", []):
            sr = c.get("sefaria_ref", "")
            if c.get("category") in ("bavli", "talmud") and sr:
                m = re.match(r"^([A-Za-z' ]+?)\s+(\d+[ab])\b", sr)
                if m:
                    key = (m.group(1).strip(), m.group(2))
                    talmud_dapim_counts[key] = talmud_dapim_counts.get(key, 0) + 1

    top_dapim = [k for k, _ in sorted(talmud_dapim_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:40]]
    dynamic_maharsha_refs: list[str] = []
    for tract, daf in top_dapim:
        dynamic_maharsha_refs.append(f"Chidushei Aggadot on {tract} {daf}")
        dynamic_maharsha_refs.append(f"Chidushei Halachot on {tract} {daf}")

    if dry_run:
        safe_print(
            f"[parallel_works] Dry run: {len(TARGET_PARALLEL_WORKS)} catalog work specs + "
            f"{len(dynamic_maharsha_refs)} Maharsha daf targets (top {len(top_dapim)}/{len(talmud_dapim_counts)} cited dapim)."
        )
        return

    PW_DIR.mkdir(parents=True, exist_ok=True)
    PW_IDX_DIR.mkdir(parents=True, exist_ok=True)
    # 1. Fetch work specs via /api/v2/raw/index/<title> + /api/texts/<leaf>
    _fetch_work_spec_list(TARGET_PARALLEL_WORKS, dry_run=dry_run)

    # 2. Fetch Maharsha Chidushei Aggadot & Chidushei Halachot on cited Talmud dapim
    mdir = PW_DIR / "maharsha_cited_dapim"
    mdir.mkdir(parents=True, exist_ok=True)
    todo_maharsha = [r for r in dynamic_maharsha_refs if not (mdir / f"{safe_name(r)}.json").exists()]
    if todo_maharsha:
        safe_print(f"  [maharsha] Fetching {len(todo_maharsha)} cited Talmud daf commentaries...")

        def _m_worker(mref: str) -> int:
            fpath = mdir / f"{safe_name(mref)}.json"
            enc = urllib.parse.quote(mref.replace(" ", "_"))
            st, td = http_get_json(
                f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0", retries=2, timeout=20
            )
            if st == 200 and isinstance(td, dict) and not td.get("error") and verify_sefaria_title_match(mref, td):
                atomic_write_json(fpath, td, indent=None)
                return 1
            if st in (400, 404) or (st == 200 and isinstance(td, dict)):
                atomic_write_json(fpath, {"error": f"status_{st}", "requested_ref": mref}, indent=None)
            return 0

        kept_m = 0
        with ThreadPoolExecutor(max_workers=5) as ex:
            for r in ex.map(_m_worker, todo_maharsha):
                kept_m += r
        safe_print(f"  [maharsha] Saved {kept_m}/{len(todo_maharsha)} daf entries.")


def fetch_shem_mishmuel_phase(dry_run: bool = False) -> None:
    if not dry_run:
        SM_FULL_DIR.mkdir(parents=True, exist_ok=True)
    todo: list[tuple[str, str, str]] = []
    reused = 0
    for node_name, (sec_id, _vol_id, _stype, _ord, _title_he, _aliases) in NODE_CATALOG.items():
        sec_slug = ms.safe_slug(sec_id)
        dest = SM_FULL_DIR / f"{sec_slug}.json"
        if dest.exists():
            continue
        legacy_f = RAW_DIR / f"shem_mishmuel_{sec_slug}_text.json"
        if legacy_f.exists():
            if not dry_run:
                atomic_write_text(dest, legacy_f.read_text(encoding="utf-8"))
            reused += 1
            continue
        todo.append((node_name, sec_id, sec_slug))

    safe_print(
        f"[shem_mishmuel_full] Reused {reused} local nodes; {len(todo)}/{len(NODE_CATALOG)} nodes remaining to fetch."
    )
    if dry_run or not todo:
        return

    def _sm_worker(item: tuple[str, str, str]) -> tuple[str, int]:
        node_name, _sec_id, sec_slug = item
        sref = f"Shem MiShmuel, {node_name}"
        enc = urllib.parse.quote(sref.replace(" ", "_"))
        st, data = http_get_json(
            f"https://www.sefaria.org/api/texts/{enc}?commentary=0&context=0&pad=0",
            retries=2,
            timeout=25,
        )
        if st == 200 and isinstance(data, dict) and not data.get("error"):
            atomic_write_json(SM_FULL_DIR / f"{sec_slug}.json", data, indent=None)
            return node_name, 1
        safe_print(f"  [sm skip] {sref}: status={st} err={data.get('error') if isinstance(data, dict) else st}")
        return node_name, 0

    ok_cnt = 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        for _nn, ok in ex.map(_sm_worker, todo):
            ok_cnt += ok
    safe_print(f"[shem_mishmuel_full] Fetched {ok_cnt}/{len(todo)} missing nodes.")


def flatten_sefaria_he(
    he_obj: Any, base_ref: str, base_he_ref: str = "", path: tuple[int, ...] = ()
) -> list[tuple[str, str, str]]:
    """
    Recursively flatten Sefaria nested `he` lists into `(sefaria_ref, he_ref, text)` tuples.
    Filters out blank strings or short headings (< 8 words).
    """
    if isinstance(he_obj, str):
        txt = clean_he(he_obj)
        if len(txt.split()) < 8:
            return []
        if path:
            if ":" in base_ref:
                sref = f"{base_ref}:{':'.join(str(x) for x in path)}"
            else:
                has_chap_num = bool(re.search(r"\s\d+$", base_ref))
                if has_chap_num:
                    sref = f"{base_ref}:{':'.join(str(x) for x in path)}"
                else:
                    loc = str(path[0]) + (":" + ":".join(str(x) for x in path[1:]) if len(path) > 1 else "")
                    sep = " " if base_ref[-1] != ":" else ""
                    sref = f"{base_ref}{sep}{loc}"
        else:
            sref = base_ref
        he_loc = hrr.format_sec_nums_he(":".join(str(x) for x in path)) if (base_he_ref and path) else ""
        href = f"{base_he_ref} {he_loc}".strip() if he_loc else base_he_ref
        return [(sref, href, txt)]

    if isinstance(he_obj, list):
        out: list[tuple[str, str, str]] = []
        for idx, child in enumerate(he_obj, 1):
            out.extend(flatten_sefaria_he(child, base_ref, base_he_ref, path + (idx,)))
        return out
    return []


def upsert_segment_row(
    con: sqlite3.Connection,
    existing_seg_refs: set[str],
    existing_fts_refs: set[str],
    sefaria_ref: str,
    he_text: str,
    he_ref: str = "",
    book_he_hint: str = "",
    cat_hint: str = "",
) -> int:
    """Insert or update segment row while strictly avoiding duplicate FTS5 entries."""
    if hasattr(hrr, "is_non_classical_ref") and hrr.is_non_classical_ref(sefaria_ref):
        return 0
    cleaned = clean_he(he_text)
    if len(cleaned.split()) < 8:
        return 0
    cons = norm_cons(cleaned)
    wc = len(cons.split())
    if wc < 6:
        return 0

    stream_id, stream_lbl, bk_he, auth_he, cat = classify_stream(sefaria_ref, book_he_hint, cat_hint)
    disp_he = ""
    if hasattr(hrr, "resolve_hebrew_ref"):
        try:
            disp_he = hrr.resolve_hebrew_ref(sefaria_ref, he_ref, allow_book_fallback=True)
        except ValueError:
            bk_clean = (book_he_hint or "").strip()
            if bk_clean and not hrr.ASCII_ALPHA_RE.search(bk_clean):
                _, sec_tail = hrr._split_prefix_and_locator(sefaria_ref)
                tail_he = hrr.format_sec_nums_he(sec_tail) if sec_tail else ""
                cand = f"{bk_clean} {tail_he}".strip()
                if hrr.validate_display_ref_completeness(sefaria_ref, cand) is None:
                    disp_he = cand
        if not disp_he or hrr.validate_display_ref_completeness(sefaria_ref, disp_he) is not None:
            return 0
    else:
        disp_he = he_ref or bk_he
    surl = sefaria_url_for_ref(sefaria_ref)

    inserted = 0
    if sefaria_ref not in existing_seg_refs:
        con.execute(
            """INSERT OR IGNORE INTO segments
               (sefaria_ref, sefaria_url, book_he, author_he, category, intellectual_stream,
                stream_label_he, he_text, he_consonants, word_count, he_ref)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (sefaria_ref, surl, bk_he, auth_he, cat, stream_id, stream_lbl, cleaned, cons, wc, disp_he),
        )
        con.execute(
            "INSERT OR IGNORE INTO seg_he_refs(sefaria_ref, he_ref) VALUES (?, ?)",
            (sefaria_ref, disp_he),
        )
        existing_seg_refs.add(sefaria_ref)
        inserted = 1

    if sefaria_ref not in existing_fts_refs and not is_external_content_fts(con, "segments_fts"):
        shingles = make_shingles(cons)
        con.execute(
            "INSERT INTO segments_fts(sefaria_ref, he_consonants, shingles_4gram) VALUES (?, ?, ?)",
            (sefaria_ref, cons, shingles),
        )
        existing_fts_refs.add(sefaria_ref)
    elif sefaria_ref not in existing_fts_refs and is_external_content_fts(con, "segments_fts"):
        existing_fts_refs.add(sefaria_ref)
    return inserted


def index_all_phase() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Missing SQLite database at {DB_PATH}")
    if ftr.CITED_REFS_DIR.exists():
        ftr.index_cached_cited_refs()
    with open_sqlite(DB_PATH) as con:
        _index_all_with_con(con)


def _index_all_with_con(con: sqlite3.Connection) -> None:
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")

    # 1. Remove polluted Sefaria fallback / blacklisted rows (Steinsaltz, Tikkunei Zohar, Chiddushei Ag*)
    zohar_purged = ftr.purge_polluted_sefaria_rows(con)
    if zohar_purged:
        safe_print(f"[cleanup] Purged {zohar_purged} polluted/blacklisted Sefaria rows.")
    polluted = con.execute(
        "SELECT sefaria_ref FROM segments WHERE sefaria_ref LIKE 'Chiddushei Ag%' AND book_he IN ('שבת', 'נדה')"
    ).fetchall()
    if polluted:
        p_refs = [r[0] for r in polluted]
        p_set = set(p_refs)
        con.execute("DROP TABLE IF EXISTS _polluted_refs")
        con.execute("CREATE TEMP TABLE _polluted_refs(ref TEXT PRIMARY KEY)")
        con.executemany("INSERT OR IGNORE INTO _polluted_refs(ref) VALUES (?)", [(pr,) for pr in p_refs])
        con.execute("DELETE FROM segments WHERE sefaria_ref IN (SELECT ref FROM _polluted_refs)")
        con.execute("DELETE FROM seg_he_refs WHERE sefaria_ref IN (SELECT ref FROM _polluted_refs)")
        if not is_external_content_fts(con, "segments_fts"):
            bad_rowids = [
                (rid,)
                for rid, sr in con.execute("SELECT rowid, sefaria_ref FROM segments_fts").fetchall()
                if sr in p_set
            ]
            if bad_rowids:
                con.executemany("DELETE FROM segments_fts WHERE rowid = ?", bad_rowids)
        con.execute("DROP TABLE IF EXISTS _polluted_refs")
        bump_sqlite_corpus_epoch(con)
        con.commit()
        safe_print(f"[cleanup] Removed {len(p_refs)} polluted Gemara-fallback rows under Chiddushei Ag* refs.")

    existing_seg_refs = {r[0] for r in con.execute("SELECT sefaria_ref FROM segments")}
    existing_fts_refs = (
        set(existing_seg_refs)
        if is_external_content_fts(con, "segments_fts")
        else {r[0] for r in con.execute("SELECT sefaria_ref FROM segments_fts")}
    )

    # 2. Re-classify existing `segments.intellectual_stream` across all 10 schema enums
    reclass_updates: list[tuple[str, str, str]] = []
    for sref, old_stream, old_bk, old_cat in con.execute(
        "SELECT sefaria_ref, intellectual_stream, book_he, category FROM segments"
    ):
        new_stream, new_lbl, _bk, _auth, _cat = classify_stream(sref, old_bk, old_cat)
        if new_stream != old_stream:
            reclass_updates.append((new_stream, new_lbl, sref))
    if reclass_updates:
        con.executemany(
            "UPDATE segments SET intellectual_stream = ?, stream_label_he = ? WHERE sefaria_ref = ?",
            reclass_updates,
        )
        for tbl in ("passage_embeddings", "passage_embeddings_chunks"):
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                con.executemany(
                    f"UPDATE {tbl} SET stream = ? WHERE source_table = 'segments' AND ref_key = ?",
                    [(nst, sref) for nst, _nlbl, sref in reclass_updates],
                )
        safe_print(f"[reclassify] Updated intellectual_stream on {len(reclass_updates)} existing segments.")

    # 3. Index cached cocitations + their target texts
    cocite_inserted = 0
    cocite_segs_added = 0
    if COCITE_DIR.exists():
        for cf in sorted(COCITE_DIR.glob("*.json")):
            try:
                rows = json.loads(cf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.debug("Skipping unreadable cocitation file %s (%s)", cf, exc)
                continue
            if not isinstance(rows, list):
                continue
            for item in rows:
                a_ref = (item.get("anchor_ref") or "").strip()
                t_ref = (item.get("ref") or "").strip()
                cat = (item.get("category") or "Other").strip()
                he = item.get("he") or ""
                if not a_ref or not t_ref:
                    continue
                con.execute(
                    "INSERT OR IGNORE INTO cocitations(anchor_ref, target_ref, category) VALUES (?, ?, ?)",
                    (a_ref, t_ref, cat),
                )
                cocite_inserted += 1
                if he:
                    cocite_segs_added += upsert_segment_row(
                        con,
                        existing_seg_refs,
                        existing_fts_refs,
                        t_ref,
                        he,
                        book_he_hint=item.get("book_he", ""),
                        cat_hint=cat,
                    )
    if reclass_updates or cocite_inserted or cocite_segs_added:
        bump_sqlite_corpus_epoch(con)
    con.commit()
    safe_print(
        f"[cocitations index] Processed {cocite_inserted} link pairs; added {cocite_segs_added} new target segments."
    )

    # 4. Index parallel_works leaf files
    pw_segs_added = 0
    if PW_DIR.exists():
        for pf in sorted(PW_DIR.rglob("*.json")):
            if "_indexes" in pf.parts:
                continue
            try:
                d = json.loads(pf.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.debug("Skipping unreadable parallel_works file %s (%s)", pf, exc)
                continue
            if not isinstance(d, dict) or d.get("error"):
                continue
            base_ref = d.get("ref") or d.get("indexTitle") or ""
            base_he = d.get("heTitle") or ""
            he_data = d.get("he")
            if not base_ref or not he_data:
                continue
            for sref, href, txt in flatten_sefaria_he(he_data, base_ref, base_he):
                pw_segs_added += upsert_segment_row(
                    con, existing_seg_refs, existing_fts_refs, sref, txt, he_ref=href, book_he_hint=base_he
                )
    if pw_segs_added:
        bump_sqlite_corpus_epoch(con)
    con.commit()
    safe_print(f"[parallel_works index] Added {pw_segs_added} new segments.")

    # 5. Build & populate `shem_mishmuel_corpus` + `shem_mishmuel_corpus_fts` across all 68 nodes
    con.execute(
        """CREATE TABLE IF NOT EXISTS shem_mishmuel_corpus (
            unit_ref TEXT PRIMARY KEY,
            section_id TEXT NOT NULL,
            section_title_he TEXT NOT NULL,
            volume_id TEXT NOT NULL,
            chapter INTEGER NOT NULL,
            start_seg INTEGER NOT NULL,
            end_seg INTEGER NOT NULL,
            year_he TEXT NOT NULL,
            year_num INTEGER NOT NULL,
            occasion_he TEXT NOT NULL,
            sefaria_url TEXT NOT NULL,
            he_text TEXT NOT NULL,
            he_consonants TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            he_ref TEXT NOT NULL DEFAULT ''
        )"""
    )
    ensure_external_content_fts_schema(con, rebuild_if_migrated=True)
    sm_fts_managed = is_external_content_fts(con, "shem_mishmuel_corpus_fts")
    existing_sm_refs = {r[0] for r in con.execute("SELECT unit_ref FROM shem_mishmuel_corpus")}
    existing_sm_fts = (
        set(existing_sm_refs)
        if sm_fts_managed
        else {r[0] for r in con.execute("SELECT unit_ref FROM shem_mishmuel_corpus_fts")}
    )

    sm_added = 0
    for node_name, (sec_id, vol_id, sec_type, _ord, title_he, _aliases) in NODE_CATALOG.items():
        sec_slug = ms.safe_slug(sec_id)
        f = SM_FULL_DIR / f"{sec_slug}.json"
        if not f.exists():
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        he_chs = data.get("he") or []
        if he_chs and isinstance(he_chs[0], str):
            he_chs = [he_chs]
        active_year = ('תרע"א', 5671)
        for ch_idx, html_segs in enumerate(he_chs, 1):
            if not isinstance(html_segs, list) or not html_segs:
                continue
            plain_segs = [ms.strip_html(str(s)) for s in html_segs if ms.strip_html(str(s))]
            if not plain_segs:
                continue
            active_year, occ = ms.parse_year_and_occasion(plain_segs[0], active_year, sec_id, sec_type)
            yr_he, yr_num = active_year
            has_hdr, groups = ms.propose_chapter_splits([str(s) for s in html_segs], plain_segs)
            for g_i, (gs, ge) in enumerate(groups, 1):
                seg_idxs = ([1] if (g_i == 1 and has_hdr) else []) + list(range(gs, ge + 1))
                body_texts = [plain_segs[i - 1] for i in seg_idxs if 1 <= i <= len(plain_segs)]
                full_txt = clean_he(" ".join(body_texts))
                cons = norm_cons(full_txt)
                wc = len(cons.split())
                if wc < 12:
                    continue
                is_whole = len(groups) == 1 and seg_idxs[0] == 1 and seg_idxs[-1] == len(plain_segs)
                ch_ref = f"Shem MiShmuel, {node_name} {ch_idx}"
                unit_ref = ms._build_sefaria_range_ref(ch_ref, seg_idxs[0], seg_idxs[-1], is_whole)
                surl = sefaria_url_for_ref(unit_ref)
                disp_he = hrr.resolve_hebrew_ref(unit_ref)
                if unit_ref not in existing_sm_refs:
                    con.execute(
                        """INSERT OR IGNORE INTO shem_mishmuel_corpus
                           (unit_ref, section_id, section_title_he, volume_id, chapter, start_seg, end_seg,
                            year_he, year_num, occasion_he, sefaria_url, he_text, he_consonants, word_count, he_ref)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            unit_ref,
                            sec_id,
                            title_he,
                            vol_id,
                            ch_idx,
                            seg_idxs[0],
                            seg_idxs[-1],
                            yr_he,
                            yr_num,
                            occ["label_he"],
                            surl,
                            full_txt,
                            cons,
                            wc,
                            disp_he,
                        ),
                    )
                    existing_sm_refs.add(unit_ref)
                    sm_added += 1
                else:
                    con.execute(
                        """UPDATE shem_mishmuel_corpus
                           SET year_he = ?, year_num = ?, occasion_he = ?, he_ref = ?
                           WHERE unit_ref = ? AND (year_he != ? OR year_num != ? OR occasion_he != ? OR he_ref != ?)""",
                        (yr_he, yr_num, occ["label_he"], disp_he, unit_ref, yr_he, yr_num, occ["label_he"], disp_he),
                    )
                if unit_ref not in existing_sm_fts and not sm_fts_managed:
                    con.execute(
                        "INSERT INTO shem_mishmuel_corpus_fts(unit_ref, he_consonants, shingles_4gram) VALUES (?, ?, ?)",
                        (unit_ref, cons, make_shingles(cons)),
                    )
                    existing_sm_fts.add(unit_ref)

    if sm_added:
        bump_sqlite_corpus_epoch(con)
    con.commit()
    created_idxs = ensure_sefaria_indexes(con)
    if created_idxs:
        safe_print(f"[indexes] Created SQLite indexes: {', '.join(created_idxs)}")
    ext_coc_stats = bec.build_all(con)
    safe_print(
        f"[external_cocitations] meta={ext_coc_stats['meta_rows']} "
        f"(deduped={ext_coc_stats['deduped_duplicates']}), edges={ext_coc_stats['cocitation_edges']}"
    )
    tot_segs = con.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    tot_fts = con.execute("SELECT COUNT(*) FROM segments_fts").fetchone()[0]
    tot_coc = con.execute("SELECT COUNT(*) FROM cocitations").fetchone()[0]
    tot_sm = con.execute("SELECT COUNT(*) FROM shem_mishmuel_corpus").fetchone()[0]
    safe_print(
        f"[shem_mishmuel_corpus] Added {sm_added} new units (total {tot_sm}).\n"
        f"SQLite summary: segments={tot_segs}, segments_fts={tot_fts}, cocitations={tot_coc}, shem_mishmuel_corpus={tot_sm}"
    )
    check_otzaria_targets_coverage()


def check_otzaria_targets_coverage(
    *,
    db_path: Path | None = None,
    otzaria_dir: Path | None = None,
    dry_run: bool = False,
) -> OtzariaTargetPreflightReport:
    """Verify `works_registry.iter_otzaria_targets()` coverage in `external_segments`, auto-indexing cached files."""
    import urllib.parse

    import external_source_resolver as esr
    import ingest_otzaria_parallels as iop

    eff_db = DB_PATH if db_path is None else db_path
    eff_otz_dir = esr.OTZARIA_DIR if otzaria_dir is None else otzaria_dir
    targets = get_works_registry().iter_otzaria_targets()

    def _load_indexed_otzaria(db_p: Path) -> tuple[set[str], set[str]]:
        works: set[str] = set()
        urls: set[str] = set()
        if not db_p.is_file():
            return works, urls
        with open_sqlite(db_p, readonly=True) as rcon:
            has_tbl = rcon.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_segments'"
            ).fetchone()
            if has_tbl is not None:
                cols = {str(r[1]) for r in rcon.execute("PRAGMA table_info(external_segments)")}
                if "source_url" in cols:
                    for row_w, row_u in rcon.execute(
                        "SELECT DISTINCT work_he, source_url FROM external_segments WHERE provider = 'otzaria'"
                    ):
                        if row_w:
                            works.add(str(row_w).strip())
                        if row_u:
                            u_str = str(row_u).strip()
                            urls.add(u_str)
                            urls.add(urllib.parse.unquote(u_str))
                else:
                    for (row_w,) in rcon.execute(
                        "SELECT DISTINCT work_he FROM external_segments WHERE provider = 'otzaria'"
                    ):
                        if row_w:
                            works.add(str(row_w).strip())
        return works, urls

    def _is_target_indexed(w_ent: Any, repo_path: str, works: set[str], urls: set[str]) -> bool:
        cand_names = {w_ent.sefer_he, *w_ent.aliases_he, *w_ent.external_work_he_aliases}
        if any(nm in works for nm in cand_names if nm):
            return True
        if repo_path and any(repo_path in u for u in urls):
            return True
        return False

    indexed_works, indexed_urls = _load_indexed_otzaria(eff_db)

    cached_cnt = 0
    unindexed_cached = 0
    missing_uncached: list[str] = []
    for w_ent, repo_path in targets:
        cache_fp = eff_otz_dir / f"{esr.safe_slug(repo_path)}.json"
        is_cached = cache_fp.is_file()
        is_indexed = _is_target_indexed(w_ent, repo_path, indexed_works, indexed_urls)
        if is_cached:
            cached_cnt += 1
            if not is_indexed:
                unindexed_cached += 1
        elif not is_indexed:
            missing_uncached.append(repo_path)

    added_segs = 0
    if unindexed_cached > 0 and not dry_run and eff_db.is_file() and eff_db.resolve() == DB_PATH.resolve():
        idx_res = iop.index_gap_works()
        added_segs = int(idx_res.get("added_segments") or 0)
        indexed_works, indexed_urls = _load_indexed_otzaria(eff_db)

    indexed_cnt = sum(1 for w_ent, rp in targets if _is_target_indexed(w_ent, rp, indexed_works, indexed_urls))
    if missing_uncached:
        log.warning(
            "Otzaria preflight: %d/%d registered Otzaria target(s) are neither indexed nor cached on disk "
            "(sample: %s). Run `uv run python scripts/ingest_otzaria_parallels.py --fetch --index` when online.",
            len(missing_uncached),
            len(targets),
            missing_uncached[:3],
        )
    return OtzariaTargetPreflightReport(
        total_targets=len(targets),
        cached_on_disk=cached_cnt,
        indexed_in_sqlite=indexed_cnt,
        auto_indexed_segments=added_segs,
        missing_uncached_repo_paths=tuple(missing_uncached),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Expand parallel Sefaria & 9-volume Shem MiShmuel corpus in SQLite")
    ap.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch uncached Sefaria cocitations, parallel works, and 68 Shem MiShmuel nodes (requires network)",
    )
    ap.add_argument(
        "--index", action="store_true", help="Index cached raw JSONs into local_db/sefaria.sqlite (sandbox-safe)"
    )
    ap.add_argument(
        "--fetch-export", action="store_true", help="Fetch Sefaria-Export GCS works, links*.csv, and topic graphs"
    )
    ap.add_argument(
        "--index-export", action="store_true", help="Index cached Sefaria-Export GCS works/links/topics into SQLite"
    )
    ap.add_argument("--coverage-report", action="store_true", help="Write local_db/corpus_coverage.json")
    ap.add_argument("--dry-run", action="store_true", help="Print fetch plan counts without making network requests")
    ap.add_argument("--only-cocitations", action="store_true")
    ap.add_argument("--only-works", action="store_true")
    ap.add_argument("--only-shem-mishmuel", action="store_true")
    ap.add_argument("--only-liturgy", action="store_true")
    args = ap.parse_args()

    if not any([args.fetch, args.index, args.fetch_export, args.index_export, args.coverage_report]):
        ap.error("Specify --fetch, --index, --fetch-export, --index-export, and/or --coverage-report")

    run_all = not (args.only_cocitations or args.only_works or args.only_shem_mishmuel or args.only_liturgy)
    if args.fetch:
        if run_all or args.only_cocitations:
            fetch_cocitations_phase(dry_run=args.dry_run)
        if run_all or args.only_works:
            fetch_parallel_works_phase(dry_run=args.dry_run)
        if run_all or args.only_shem_mishmuel:
            fetch_shem_mishmuel_phase(dry_run=args.dry_run)
        if run_all or args.only_liturgy:
            fetch_liturgy_and_rescue_phase(dry_run=args.dry_run)

    if args.index and not args.dry_run:
        index_all_phase()

    if args.fetch_export:
        import sefaria_export_ingester as sei

        sei.fetch_export_phase(dry_run=args.dry_run)
    if args.index_export and not args.dry_run:
        import sefaria_export_ingester as sei

        sei.index_export_phase()
    if args.coverage_report and not args.dry_run:
        import sefaria_export_ingester as sei

        sei.write_coverage_report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
