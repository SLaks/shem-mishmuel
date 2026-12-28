"""Phase 3 deterministic index builders (`biurei_musagim.json` and `era_and_lineage.json`).

Pure `smlib` builders backed by strictly Pydantic-validated curated seed contracts
(`local_db/biurei_musagim_curated.json` and `local_db/era_and_lineage_curated.json`),
`smlib.hebrew_norm` proclitic matching, `smlib.chronology`, and frozen models in
`smlib.schemas`.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .chronology import classify_witness_chronology
from .hebrew_norm import matches_with_proclitics
from .hebrew_text import strip_diacritics, trim_word_boundary
from .io import fetch_existing_refs, open_readonly_or_empty_sqlite, read_json, search_segments_by_prefix
from .schemas import (
    BiureiMusagimCuratedSeed,
    BiureiMusagimDocument,
    BiureiMusagimStats,
    BiurMusagEntry,
    EraAndLineageCuratedSeed,
    EraAndLineageDocument,
    EraAndLineageStats,
    MusagCorpusOccurrence,
    MusagRootSource,
)

__all__ = [
    "DEFAULT_BIUREI_MUSAGIM_CURATED_PATH",
    "DEFAULT_ERA_AND_LINEAGE_CURATED_PATH",
    "build_biurei_musagim_index",
    "build_era_and_lineage_index",
]

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BIUREI_MUSAGIM_CURATED_PATH = ROOT / "local_db" / "biurei_musagim_curated.json"
DEFAULT_ERA_AND_LINEAGE_CURATED_PATH = ROOT / "local_db" / "era_and_lineage_curated.json"
DEFAULT_SQLITE_PATH = ROOT / "local_db" / "sefaria.sqlite"

_HE_WORD_RE = re.compile(r"[\u05D0-\u05EA\"'״׳]+")

# Map dynastic master_id -> specific author/work stems used to count real corpus citations & parallels.
_MASTER_MATCH_TOKENS: dict[str, tuple[str, ...]] = {
    "arizal": (
        "etz chaim",
        "pri etz chaim",
        "sha'ar hakavanot",
        "shaar hakavanot",
        "sha'ar hagilgulim",
        "shaar hagilgulim",
        "sha'ar hapesukim",
        "shaar hapesukim",
        "sha'ar hamitzvot",
        "אריז",
        "עץ חיים",
        "פרי עץ חיים",
        "שער הכוונות",
        "שער הגלגולים",
        "שער הפסוקים",
    ),
    "maharal": (
        "maharal",
        "gur aryeh",
        "gevurot",
        "tiferet yisrael",
        "netzach",
        "ner mitzvah",
        'מהר"ל',
        "מהר״ל",
        "גור אריה",
    ),
    "besht": ("baal shem tov", "keter shem tov", "toldot yaakov yosef", 'בעש"ט', "בעש״ט", "בעל שם טוב"),
    "maggid_mezritch": ("maggid devarav", "or torah", "מגיד ממזריטש", "המגיד ממזריטש"),
    "chozeh_lublin": ("zot zikaron", "divrei emet", "החוזה מלובלין", "זאת זכרון"),
    "yehudi_hakadosh": ("tiferet hayehudi", "היהודי הקדוש", "פשיסחא"),
    "simcha_bunim": ("kol simchah", "ramatayim tzofim", "רבי שמחה בונים", "הרבי ר' בונים"),
    "kotzker_rebbe": (
        "kotzk",
        "emet ve'emunah",
        "ohel torah",
        "קוצק",
        "קאצק",
        "הרבי מקוצק",
        "השרף מקוצק",
    ),
    "chiddushei_harim": ("chiddushei harim", 'חידושי הרי"ם', "חידושי הרי״ם"),
    "mei_hashiloach": ("mei hashiloach", "מי השילוח", "איזביצה"),
    "avnei_nezer": (
        "avnei nezer",
        "eglei tal",
        "ne'ot hadeshe",
        "אבני נזר",
        "אגלי טל",
        'אבי אדמו"ר',
        "אבי אדמו״ר",
        "sochatchov",
    ),
    "sfas_emes": ("sefat emet", "sfas emes", "שפת אמת"),
    "shem_mishmuel": ("shem mishmuel", "שם משמואל"),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean_consonants(text: str) -> str:
    return strip_diacritics(text or "").replace("״", '"').replace("׳", "'").strip()


def _extract_centered_snippet(clean_text: str, pos: int, match_len: int, *, radius: int = 58) -> str:
    """Return a word-boundary-safe Hebrew snippet centered around `[pos, pos + match_len]` in `clean_text`."""
    start = max(0, pos - radius)
    while start > 0 and start < pos and not clean_text[start - 1].isspace():
        start -= 1
    end = min(len(clean_text), pos + match_len + radius)
    while end < len(clean_text) and end > pos + match_len and not clean_text[end].isspace():
        end += 1
    core = clean_text[start:end].strip()
    if len(core) > 155:
        core = trim_word_boundary(core, 155)
    prefix = "… " if start > 0 else ""
    suffix = " …" if end < len(clean_text) else ""
    return f"{prefix}{core}{suffix}"


def _find_musag_match_in_tokens(
    tokens: Sequence[tuple[str, int, int]],
    stems: tuple[str, ...],
) -> tuple[int, int] | None:
    """Locate the first word-boundary, proclitic-aware match in pre-tokenized `(tok, start, end)` spans."""
    if not tokens:
        return None

    # 1. Multi-word phrase stems (proclitic-aware on first token, exact on trailing tokens)
    multi_stems = [s.split() for s in stems if " " in s]
    for parts in multi_stems:
        plen = len(parts)
        if plen < 2 or plen > len(tokens):
            continue
        first_set = frozenset((parts[0],))
        tail_sets = [frozenset((p,)) for p in parts[1:]]
        for idx in range(len(tokens) - plen + 1):
            if not matches_with_proclitics(tokens[idx][0], first_set):
                continue
            if all(matches_with_proclitics(tokens[idx + j][0], tail_sets[j - 1]) for j in range(1, plen)):
                return tokens[idx][1], tokens[idx + plen - 1][2] - tokens[idx][1]

    # 2. Single-word stems matched via proclitic-aware `matches_with_proclitics`
    single_stems = frozenset(s for s in stems if " " not in s and len(s) >= 2)
    if not single_stems:
        return None

    for tok, start, end in tokens:
        if len(tok) < 2:
            continue
        if matches_with_proclitics(tok, single_stems):
            return start, end - start
    return None


def _find_musag_match_in_clean(clean: str, stems: tuple[str, ...]) -> tuple[int, int] | None:
    """Locate the first word-boundary, proclitic-aware match for multi-word or single-word stems in `clean`."""
    if not clean:
        return None
    tokens = [(m.group(0), m.start(), m.end()) for m in _HE_WORD_RE.finditer(clean)]
    return _find_musag_match_in_tokens(tokens, stems)


def build_biurei_musagim_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    curated_path: Path | None = None,
    sqlite_path: Path | None = None,
    generated_at: str | None = None,
    max_occurrences_per_musag: int = 12,
) -> BiureiMusagimDocument:
    """Build `data/indexes/biurei_musagim.json` from validated curated seed, shards, and SQLite verification."""
    ts = generated_at or _now_iso()
    eff_curated = DEFAULT_BIUREI_MUSAGIM_CURATED_PATH if curated_path is None else curated_path
    eff_sqlite = DEFAULT_SQLITE_PATH if sqlite_path is None else sqlite_path

    if not eff_curated.is_file():
        raise FileNotFoundError(f"Missing curated Biurei Musagim seed: {eff_curated}")
    seed = BiureiMusagimCuratedSeed.model_validate(read_json(eff_curated))

    # Batch-verify root source refs against SQLite (exact ref or descendant segment prefix)
    all_root_refs = [rs.sefaria_ref for entry in seed.musagim for rs in entry.root_sources]
    existing_refs: set[str] = set()
    if all_root_refs and eff_sqlite.is_file():
        with open_readonly_or_empty_sqlite(eff_sqlite) as conn:
            if conn is not None:
                has_segments = (
                    conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='segments'").fetchone()
                    is not None
                )
                if has_segments:
                    existing_refs = fetch_existing_refs(conn, "segments", "sefaria_ref", all_root_refs)
                    cur = conn.cursor()
                    for sref in all_root_refs:
                        if sref in existing_refs:
                            continue
                        if search_segments_by_prefix(cur, f"{sref}:", limit=1) or search_segments_by_prefix(
                            cur, f"{sref},", limit=1
                        ):
                            existing_refs.add(sref)

    sorted_shards = sorted(
        shard_docs.values(),
        key=lambda d: (
            str(d.get("section_id") or ""),
            int((d.get("year") or {}).get("numeric") or 0),
            str(d.get("maamar_id") or ""),
        ),
    )

    # Pre-clean & tokenize every non-year_header segment ONCE and build a superset inverted index
    # of proclitic-stripped token suffixes so each of the 54 musagim scans only candidate segments.
    prepared_segs: list[tuple[str, str, str, str, int, str, str, tuple[tuple[str, int, int], ...]]] = []
    postings_by_form: dict[str, list[int]] = defaultdict(list)
    for doc in sorted_shards:
        m_id = str(doc.get("maamar_id") or "")
        sec_id = str(doc.get("section_id") or "")
        yr_obj = doc.get("year") or {}
        yr_he = str(yr_obj.get("hebrew") or yr_obj.get("he") or "")
        yr_num = int(yr_obj.get("numeric") or 0)
        era_b = "pre_wwi" if yr_num <= 5674 else ("wwi" if yr_num <= 5678 else "post_wwi")
        for seg in doc.get("segments") or []:
            if not isinstance(seg, Mapping) or seg.get("discourse_role") == "year_header":
                continue
            clean = _clean_consonants(str(seg.get("source_raw") or ""))
            if not clean:
                continue
            tokens = tuple((m.group(0), m.start(), m.end()) for m in _HE_WORD_RE.finditer(clean))
            if not tokens:
                continue
            p_idx = len(prepared_segs)
            prepared_segs.append(
                (
                    m_id,
                    sec_id,
                    yr_he,
                    era_b,
                    int(seg.get("seg_index") or 1),
                    str(seg.get("step_he") or "").strip(),
                    clean,
                    tokens,
                )
            )
            seg_forms: set[str] = set()
            for tok, _s, _e in tokens:
                tlen = len(tok)
                if tlen < 2:
                    continue
                seg_forms.add(tok)
                max_strip = min(3, tlen - 1)
                for k_st in range(1, max_strip + 1):
                    rest = tok[k_st:]
                    if len(rest) >= 2:
                        seg_forms.add(rest)
                        if tok[k_st - 1] in ("ב", "כ", "ל"):
                            seg_forms.add("ה" + rest)
            for fm in seg_forms:
                postings_by_form[fm].append(p_idx)

    built_entries: list[BiurMusagEntry] = []
    domain_counts: Counter[str] = Counter()
    total_root_sources = 0
    verified_root_sources = 0
    total_corpus_occurrences = 0

    for item in seed.musagim:
        stems = tuple(
            dict.fromkeys(_clean_consonants(s) for s in (item.term_he, *item.aliases_he) if _clean_consonants(s))
        )

        corpus_count = 0
        # Collect first hit per maamar grouped by section_id (cycling eras within each section), then
        # round-robin across sections so late-alphabet sections (pesach, rosh-hashanah, vayikra, yom-kippur)
        # are never starved at 68 volumes.
        candidates_by_sec_era: dict[str, dict[str, list[MusagCorpusOccurrence]]] = defaultdict(
            lambda: defaultdict(list)
        )
        seen_maamar_ids: set[str] = set()

        cand_seg_indices: set[int] = set()
        for st in stems:
            lead = st.split()[0] if " " in st else st
            if lead:
                cand_seg_indices.update(postings_by_form.get(lead, ()))

        for p_idx in sorted(cand_seg_indices):
            m_id, sec_id, yr_he, era_b, seg_index, step_he, clean, tokens = prepared_segs[p_idx]
            hit = _find_musag_match_in_tokens(tokens, stems)
            if hit is None:
                continue
            corpus_count += 1
            if m_id not in seen_maamar_ids:
                seen_maamar_ids.add(m_id)
                pos, mlen = hit
                snippet = _extract_centered_snippet(clean, pos, mlen)
                candidates_by_sec_era[sec_id][era_b].append(
                    MusagCorpusOccurrence(
                        maamar_id=m_id,
                        seg_index=seg_index,
                        year_he=yr_he,
                        section_id=sec_id,
                        snippet_he=snippet,
                        step_he=step_he,
                    )
                )

        # Flatten each section's hits interleaved across historical eras, then round-robin across sections
        per_sec_queues: dict[str, list[MusagCorpusOccurrence]] = {}
        for sec_k in sorted(candidates_by_sec_era.keys()):
            era_map = candidates_by_sec_era[sec_k]
            era_order = [e for e in ("pre_wwi", "wwi", "post_wwi") if era_map.get(e)]
            q: list[MusagCorpusOccurrence] = []
            er_idx = 0
            while era_order:
                next_eras: list[str] = []
                for eb in era_order:
                    elist = era_map[eb]
                    if er_idx < len(elist):
                        q.append(elist[er_idx])
                        if er_idx + 1 < len(elist):
                            next_eras.append(eb)
                era_order = next_eras
                er_idx += 1
            if q:
                per_sec_queues[sec_k] = q

        occs: list[MusagCorpusOccurrence] = []
        sec_keys = sorted(per_sec_queues.keys())
        round_idx = 0
        while len(occs) < max_occurrences_per_musag and sec_keys:
            next_secs: list[str] = []
            for sk in sec_keys:
                slist = per_sec_queues[sk]
                if round_idx < len(slist):
                    occs.append(slist[round_idx])
                    if len(occs) >= max_occurrences_per_musag:
                        break
                    if round_idx + 1 < len(slist):
                        next_secs.append(sk)
            sec_keys = next_secs
            round_idx += 1

        root_models: list[MusagRootSource] = []
        for rs in item.root_sources:
            tier, _ = classify_witness_chronology(rs.sefaria_ref, "")
            is_verified = rs.sefaria_ref in existing_refs
            total_root_sources += 1
            if is_verified:
                verified_root_sources += 1
            root_models.append(
                MusagRootSource(
                    sefaria_ref=rs.sefaria_ref,
                    display_ref_he=rs.display_ref_he,
                    work_he=rs.work_he,
                    work_en=rs.work_en,
                    note_he=rs.note_he,
                    note_en=rs.note_en,
                    verified_in_sqlite=is_verified,
                    chronology_tier=int(tier),
                )
            )

        if item.difficulty is not None:
            difficulty = item.difficulty
        elif item.domain == "kabbalah" and any(rm.chronology_tier in (3, 5) for rm in root_models):
            difficulty = "deep"
        elif item.domain == "lomdus" or len(root_models) >= 3 or not item.analogy_he.strip():
            difficulty = "intermediate"
        else:
            difficulty = "intro"

        entry = BiurMusagEntry(
            musag_id=item.musag_id,
            term_he=item.term_he,
            term_pointed_he=item.term_pointed_he,
            translit_en=item.translit_en,
            title_en=item.title_en,
            domain=item.domain,
            difficulty=difficulty,
            aliases_he=item.aliases_he,
            plain_intuition_he=item.plain_intuition_he,
            plain_intuition_en=item.plain_intuition_en,
            analogy_he=item.analogy_he,
            analogy_en=item.analogy_en,
            sochatchov_angle_he=item.sochatchov_angle_he,
            sochatchov_angle_en=item.sochatchov_angle_en,
            root_sources=tuple(root_models),
            related_musag_ids=item.related_musag_ids,
            corpus_count=corpus_count,
            corpus_occurrences=tuple(occs),
        )
        built_entries.append(entry)
        domain_counts[entry.domain] += 1
        total_corpus_occurrences += corpus_count

    return BiureiMusagimDocument(
        schema_version="1.0.0",
        generated_at=ts,
        stats=BiureiMusagimStats(
            total_musagim=len(built_entries),
            total_root_sources=total_root_sources,
            verified_root_sources=verified_root_sources,
            total_corpus_occurrences=total_corpus_occurrences,
            domains=dict(sorted(domain_counts.items())),
        ),
        musagim=tuple(built_entries),
    )


def _text_matches_master(text: str, master_id: str) -> bool:
    tokens = _MASTER_MATCH_TOKENS.get(master_id)
    if not tokens or not text:
        return False
    low = text.lower()
    return any(tok in low for tok in tokens)


def build_era_and_lineage_index(
    shard_docs: Mapping[str, Mapping[str, Any]],
    *,
    curated_path: Path | None = None,
    generated_at: str | None = None,
) -> EraAndLineageDocument:
    """Build `data/indexes/era_and_lineage.json` with live corpus counts and strict 1932 cutoff validation."""
    ts = generated_at or _now_iso()
    eff_curated = DEFAULT_ERA_AND_LINEAGE_CURATED_PATH if curated_path is None else curated_path
    if not eff_curated.is_file():
        raise FileNotFoundError(f"Missing curated Era & Lineage seed: {eff_curated}")
    seed = EraAndLineageCuratedSeed.model_validate(read_json(eff_curated))

    era_counts: Counter[str] = Counter()
    year_counts: Counter[int] = Counter()
    cit_counts_by_master: Counter[str] = Counter()
    par_counts_by_master: Counter[str] = Counter()
    sample_maamarim_by_master: dict[str, list[str]] = {}

    sorted_shards = sorted(
        shard_docs.values(),
        key=lambda d: (
            int((d.get("year") or {}).get("numeric") or 0),
            str(d.get("section_id") or ""),
            str(d.get("maamar_id") or ""),
        ),
    )

    for doc in sorted_shards:
        m_id = str(doc.get("maamar_id") or "")
        yr_obj = doc.get("year") or {}
        yr_num = int(yr_obj.get("numeric") or 0)
        era_id = str(yr_obj.get("historical_era") or "")
        if era_id:
            era_counts[era_id] += 1
        if yr_num > 0:
            year_counts[yr_num] += 1

        matched_this_maamar: set[str] = set()

        # Real `maamar.schema.json` citations[] fields
        for cit in doc.get("citations") or []:
            if not isinstance(cit, Mapping):
                continue
            anchor = cit.get("source_anchor")
            anchor_exact = str(anchor.get("exact_text") or "") if isinstance(anchor, Mapping) else ""
            hay = " ".join(
                (
                    str(cit.get("sefaria_ref") or ""),
                    str(cit.get("display_ref_he") or ""),
                    str(cit.get("attribution_note_he") or ""),
                    anchor_exact,
                )
            )
            for mid in _MASTER_MATCH_TOKENS:
                if mid == "shem_mishmuel":
                    continue
                if _text_matches_master(hay, mid):
                    cit_counts_by_master[mid] += 1
                    matched_this_maamar.add(mid)

        # Real `maamar.schema.json` parallels[] fields (`sefaria_ref`, `display_ref_he`, nested `target_work`)
        for par in doc.get("parallels") or []:
            if not isinstance(par, Mapping):
                continue
            tw = par.get("target_work")
            tw_parts = (
                (
                    str(tw.get("sefer_he") or ""),
                    str(tw.get("author_he") or ""),
                    str(tw.get("intellectual_stream") or ""),
                    str(tw.get("stream_label_he") or ""),
                    str(tw.get("court_id") or ""),
                )
                if isinstance(tw, Mapping)
                else ()
            )
            hay = " ".join(
                (
                    str(par.get("sefaria_ref") or ""),
                    str(par.get("display_ref_he") or ""),
                    *tw_parts,
                )
            )
            for mid in _MASTER_MATCH_TOKENS:
                if _text_matches_master(hay, mid):
                    par_counts_by_master[mid] += 1
                    matched_this_maamar.add(mid)

        for mid in matched_this_maamar:
            bucket = sample_maamarim_by_master.setdefault(mid, [])
            if len(bucket) < 6 and m_id not in bucket:
                bucket.append(m_id)

    cit_counts_by_master["shem_mishmuel"] = len(sorted_shards)
    sample_maamarim_by_master["shem_mishmuel"] = [
        str(d.get("maamar_id") or "") for d in sorted_shards[:6] if d.get("maamar_id")
    ]

    eras = tuple(e.model_copy(update={"maamar_count": int(era_counts.get(e.era_id, 0))}) for e in seed.eras)
    milestones = tuple(
        ym.model_copy(update={"maamar_count": int(year_counts.get(ym.year_numeric, 0))}) for ym in seed.year_milestones
    )
    masters = tuple(
        ms.model_copy(
            update={
                "corpus_citation_count": int(cit_counts_by_master.get(ms.master_id, 0)),
                "corpus_parallel_count": int(par_counts_by_master.get(ms.master_id, 0)),
                "sample_maamar_ids": tuple(sample_maamarim_by_master.get(ms.master_id, [])),
            }
        )
        for ms in seed.masters
    )

    return EraAndLineageDocument(
        schema_version="1.0.0",
        generated_at=ts,
        copyright_cutoff_year=1932,
        eras=eras,
        year_milestones=milestones,
        masters=masters,
        oral_traditions=seed.oral_traditions,
        stats=EraAndLineageStats(
            total_eras=len(eras),
            total_milestones=len(milestones),
            total_masters=len(masters),
            total_oral_traditions=len(seed.oral_traditions),
            total_maamarim=len(sorted_shards),
        ),
    )
