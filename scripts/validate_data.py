#!/usr/bin/env python3
"""
Deterministic Schema & Domain-Invariant Validator for Shem MiShmuel Data (Hebrew Edition).

Enforces:
  1. JSON Schema conformance across all 7 `.schema.json` specifications.
  2. Consonant Invariance: `strip_nikud(source_nikud) == source_raw`.
  3. Per-Paragraph Marginal Glosses & Surgical Phrase Glosses (`step_he`,
     `editorial.sub_segments[].step_he`, `glosses_he[]`), forbidding legacy `biur_he`.
  4. Exact Character Offsets for every `rashei_tevos` and `citations` anchor.
  5. Cross-File Referential Integrity across `toc.json` (including `chronological_years`
     and `special_occasions_index` for Arba Parshiyos / Shabbatot / Chanukah days),
     `topics.json`, `sources.json` (canonical ordering), `themes.json`, and
     context-isolated `audits`.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import gloss_filter as gf
import merge_extracted_citations as mec
import nikud_aligner as na
import rashei_tevos_resolver as rtr
import hebrew_ref_resolver as hrr
import unresolved_sources_store as uss
from smlib.audits_store import INDEX_FILENAME as AUDITS_INDEX_FILENAME, load_audits_doc
from smlib.citation_scorer import check_status_lattice
from smlib.editorial_sync import verify_segment_editorial_parity
from smlib.hebrew_norm import STOPWORDS_HE
from smlib.hebrew_text import DIACRITICS_RE, strip_diacritics
from smlib.adaptive_learning import is_plausible_rt_expansion
from smlib.adaptive_patterns import load_effective_pattern_tuple_from_disk
from smlib.io import ensure_utf8_stdio, fast_loads
from smlib.schemas import (
    BiureiMusagimDocument,
    BlueprintMatchesDocument,
    ConcordanceTermsDocument,
    CrossYearMatrixDocument,
    EraAndLineageDocument,
    GraphSectionDetailsShard,
    GraphTopologyDocument,
    KushyaIndexDocument,
    SourcesManifestDocument,
    SugyaDossiersDocument,
)
from smlib.works_registry import get_works_registry

SCHEMA_DIR = ROOT / "schema"
DATA_DIR = ROOT / "data"

NIKUD_RE = DIACRITICS_RE
TRAILING_META_Q_RE = re.compile(r'(?:^|[\s(\[\-–—])(?:עכ["״]ל|עכ["״]ד|וכו[\'׳]?|וגו[\'׳]?|עי["״]?ש)$')
AUTO_BOILERPLATE_GIRSA_RE = re.compile(r"^במאמר מודגש הדיוק המילולי .* ואילו בנוסח .* הסטנדרטי")


def has_leading_intro_quote(text: str) -> bool:
    """Return True if `text` starts with a citation introducer before an opening quote mark."""
    toks = (text or "").lstrip().split()
    return bool(toks) and mec.is_leading_intro_token(toks[0])


CORRUPT_RT_PREFIXES: tuple[str, ...] = load_effective_pattern_tuple_from_disk("corrupt_rt_prefixes")
HOMOGRAPH_TRAP_PATTERNS = [
    ("שֶׁלָּוָה", "Wrong homograph שֶׁלָּוָה ('who borrowed') instead of שַׁלְוָה"),
    ("בְּשֶׁלָּוָה", "Wrong homograph בְּשֶׁלָּוָה instead of בְּשַׁלְוָה"),
    ("הַוֶּרֶד", "Wrong homograph הַוֶּרֶד ('the rose') instead of הוּרַד"),
    ("מָה עוֹל מָצְאוּ", "Wrong homograph מָה עוֹל מָצְאוּ instead of מֶה עָוֶל מָצְאוּ"),
]


def _load_declarative_homograph_traps(rules_path: Path | None = None) -> tuple[tuple[str, str], ...]:
    """Merge hardcoded baseline traps with declarative `homograph_traps` / `forbidden_pointed` entries."""
    traps: list[tuple[str, str]] = list(HOMOGRAPH_TRAP_PATTERNS)
    seen = {pat for pat, _ in traps}
    eff_path = ROOT / "local_db" / "rabbinic_nikud_rules.json" if rules_path is None else rules_path
    if not eff_path.exists():
        return tuple(traps)
    doc = fast_loads(eff_path.read_bytes())
    if not isinstance(doc, dict):
        return tuple(traps)
    for item in doc.get("homograph_traps") or []:
        if isinstance(item, dict):
            pat = str(item.get("pattern") or item.get("pointed") or "").strip()
            msg = str(item.get("message") or f"Wrong homograph {pat}").strip()
            if pat and pat not in seen:
                seen.add(pat)
                traps.append((pat, msg))
    for rule in doc.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        rid = str(rule.get("rule_id") or "nikud_rule")
        for fp in rule.get("forbidden_pointed") or []:
            pat = str(fp).strip()
            if pat and pat not in seen:
                seen.add(pat)
                traps.append((pat, f"Forbidden pointed form ({rid}): {pat}"))
    return tuple(traps)


SUPPORTED_SCHEMA_KEYWORDS = frozenset(
    {
        "$defs",
        "$id",
        "$ref",
        "$schema",
        "additionalProperties",
        "const",
        "description",
        "enum",
        "items",
        "maxItems",
        "maximum",
        "minItems",
        "minLength",
        "minimum",
        "pattern",
        "properties",
        "required",
        "title",
        "type",
    }
)
SUPPORTED_SCHEMA_TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean"})
_REF_META_KEYS = frozenset({"$ref", "description", "title"})


strip_nikud = strip_diacritics


def _validate_excerpt_spans(
    spans: Any,
    excerpt_text: str,
    loc: str,
    field_name: str,
    errs: ValidationErrorList,
) -> None:
    if not excerpt_text or any(ord(ch) > 0xFFFF for ch in excerpt_text):
        errs.add(loc, f"{field_name} targets empty or non-BMP excerpt")
        return
    if not isinstance(spans, list):
        errs.add(loc, f"{field_name} must be a list of [start, end] spans")
        return
    prev_end = 0
    ex_len = len(excerpt_text)
    for idx, pair in enumerate(spans):
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not isinstance(pair[0], int)
            or isinstance(pair[0], bool)
            or not isinstance(pair[1], int)
            or isinstance(pair[1], bool)
        ):
            errs.add(loc, f"{field_name}[{idx}] must be [int, int]")
            return
        s, e = pair
        if not (0 <= s < e <= ex_len):
            errs.add(loc, f"{field_name}[{idx}]=[{s}:{e}] out of bounds for excerpt len {ex_len}")
            continue
        if s < prev_end:
            errs.add(loc, f"{field_name}[{idx}]=[{s}:{e}] overlaps prior span end {prev_end}")
        if not excerpt_text[s:e].strip():
            errs.add(loc, f"{field_name}[{idx}]=[{s}:{e}] slices empty/whitespace text")
        prev_end = e


class ValidationErrorList:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def add(self, loc: str, msg: str) -> None:
        self.errors.append(f"[{loc}] {msg}")


_FORMAT_CHECKER = FormatChecker()
_VALIDATOR_CACHE: dict[int, tuple[dict[str, Any], Any]] = {}
_STRICT_CHECKED_IDS: set[int] = set()


def _check_strict_schema_dialect(
    schema: Any, root_schema: dict[str, Any], path: str, visiting: set[int] | None = None
) -> None:
    if not isinstance(schema, dict):
        raise ValueError(f"[{path}] Schema node must be a dict, got {type(schema).__name__}")

    if visiting is None:
        visiting = set()
    sid = id(schema)
    if sid in _STRICT_CHECKED_IDS or sid in visiting:
        return
    visiting.add(sid)

    unknown_kws = set(schema.keys()) - SUPPORTED_SCHEMA_KEYWORDS
    if unknown_kws:
        raise ValueError(f"[{path}] Unsupported JSON Schema keyword(s): {sorted(unknown_kws)}")

    if "$ref" in schema:
        sibling_constraints = set(schema.keys()) - _REF_META_KEYS
        if sibling_constraints:
            raise ValueError(
                f"[{path}] Unsupported sibling constraint keyword(s) alongside '$ref': {sorted(sibling_constraints)}"
            )
        ref = schema["$ref"]
        if isinstance(ref, str) and ref.startswith("#/") and isinstance(root_schema, dict):
            target: Any = root_schema
            try:
                for part in ref[2:].split("/"):
                    target = target[part]
                _check_strict_schema_dialect(target, root_schema, path, visiting)
            except (KeyError, TypeError):
                pass
        return

    expected_type = schema.get("type")
    if expected_type is not None:
        if not isinstance(expected_type, str) or expected_type not in SUPPORTED_SCHEMA_TYPES:
            raise ValueError(f"[{path}] Unsupported JSON Schema 'type': {expected_type!r}")

    if expected_type == "object":
        for k, sub in schema.get("properties", {}).items():
            _check_strict_schema_dialect(sub, root_schema, f"{path}.{k}", visiting)
        addl = schema.get("additionalProperties", True)
        if not isinstance(addl, (bool, dict)):
            raise ValueError(f"[{path}] Unsupported additionalProperties type: {type(addl).__name__}")
        if isinstance(addl, dict):
            _check_strict_schema_dialect(addl, root_schema, f"{path}.*", visiting)
    elif expected_type == "array":
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            _check_strict_schema_dialect(item_schema, root_schema, f"{path}[]", visiting)
        elif item_schema is not None:
            raise ValueError(f"[{path}] Unsupported 'items' schema type: {type(item_schema).__name__}")

    _STRICT_CHECKED_IDS.add(sid)


def _format_jsonschema_path(base_path: str, rel_path: Any) -> str:
    out = base_path
    for part in rel_path:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}"
    return out


def validate_against_schema(
    instance: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any],
    path: str,
    errs: ValidationErrorList,
) -> None:
    _check_strict_schema_dialect(schema, root_schema, path)

    if schema is root_schema:
        cached = _VALIDATOR_CACHE.get(id(root_schema))
        if cached is not None and cached[0] is root_schema:
            validator = cached[1]
        else:
            validator = Draft202012Validator(root_schema, format_checker=_FORMAT_CHECKER)
            _VALIDATOR_CACHE[id(root_schema)] = (root_schema, validator)
    else:
        subschema = dict(schema)
        if isinstance(root_schema, dict) and "$defs" in root_schema and "$defs" not in subschema:
            subschema["$defs"] = root_schema["$defs"]
        validator = Draft202012Validator(subschema, format_checker=_FORMAT_CHECKER)

    for err in sorted(validator.iter_errors(instance), key=lambda e: [str(p) for p in e.absolute_path]):
        errs.add(_format_jsonschema_path(path, err.absolute_path), err.message)


def load_json(path: Path) -> Any:
    return fast_loads(path.read_bytes())


def validate_graph_integrity(
    graph_doc: dict[str, Any],
    maamarim_by_id: dict[str, dict[str, Any]],
    all_citations_by_id: dict[str, Any],
    all_parallels_by_id: dict[str, Any],
    errs: ValidationErrorList,
) -> None:
    """Validate cross-references and shard year parity across all 5 Beit Midrash Graph layers."""

    def _check_graph_year(loc: str, g_mid: str, occ_yh: str, occ_yn: int | None = None) -> None:
        shard = maamarim_by_id.get(g_mid)
        if not shard:
            return
        yr = shard.get("year") or {}
        exp_yh = str(yr.get("hebrew") or "")
        exp_yn = int(yr.get("numeric") or 0)
        if occ_yh != exp_yh:
            errs.add(loc, f"year_he mismatch for {g_mid}: graph={occ_yh!r} vs shard={exp_yh!r}")
        if occ_yn is not None and int(occ_yn or 0) != exp_yn:
            errs.add(loc, f"year_num mismatch for {g_mid}: graph={occ_yn!r} vs shard={exp_yn!r}")

    for ksh in graph_doc.get("kushya_matrix", []):
        kloc = f"graph.kushya({ksh.get('kushya_id')})"
        for occ in ksh.get("occurrences", []):
            if occ["maamar_id"] not in maamarim_by_id:
                errs.add(kloc, f"Unknown maamar_id {occ['maamar_id']}")
            else:
                _check_graph_year(kloc, occ["maamar_id"], occ.get("year_he", ""), occ.get("year_num"))
    for msh in graph_doc.get("mashal_index", []):
        mloc = f"graph.mashal({msh.get('mashal_id')})"
        for occ in msh.get("occurrences", []):
            if occ["maamar_id"] not in maamarim_by_id:
                errs.add(mloc, f"Unknown maamar_id {occ['maamar_id']}")
            else:
                _check_graph_year(mloc, occ["maamar_id"], occ.get("year_he", ""))
    for trd in graph_doc.get("lineage_triads", []):
        tloc = f"graph.triad({trd.get('triad_id')})"
        if trd["maamar_id"] not in maamarim_by_id:
            errs.add(tloc, f"Unknown maamar_id {trd['maamar_id']}")
        else:
            _check_graph_year(tloc, trd["maamar_id"], trd.get("year_he", ""))
        for node in trd.get("root_nodes", []) + trd.get("avnei_nezer_nodes", []):
            if node.get("parallel_id") and node["parallel_id"] not in all_parallels_by_id:
                errs.add(tloc, f"Unknown parallel_id {node['parallel_id']}")
    for rpb in graph_doc.get("rare_pair_bridges", []):
        rloc = f"graph.rare_pair({rpb.get('bridge_id')})"
        for occ in rpb.get("maamar_occurrences", []):
            if occ["maamar_id"] not in maamarim_by_id:
                errs.add(rloc, f"Unknown maamar_id {occ['maamar_id']}")
            else:
                _check_graph_year(rloc, occ["maamar_id"], occ.get("year_he", ""))
    for hlb in graph_doc.get("halacha_bridge_graph", []):
        hloc = f"graph.halacha({hlb.get('bridge_id')})"
        for occ in hlb.get("occurrences", []):
            if occ["maamar_id"] not in maamarim_by_id:
                errs.add(hloc, f"Unknown maamar_id {occ['maamar_id']}")
            else:
                _check_graph_year(hloc, occ["maamar_id"], occ.get("year_he", ""))
            if occ.get("citation_id") and occ["citation_id"] not in all_citations_by_id:
                errs.add(hloc, f"Unknown citation_id {occ['citation_id']}")
            if occ.get("parallel_id") and occ["parallel_id"] not in all_parallels_by_id:
                errs.add(hloc, f"Unknown parallel_id {occ['parallel_id']}")
    for bae in graph_doc.get("beit_abba_echoes", []):
        bloc = f"graph.beit_abba_echo({bae.get('cluster_id')})"
        for occ in bae.get("occurrences", []):
            mid_b = occ.get("maamar_id")
            if mid_b not in maamarim_by_id:
                errs.add(bloc, f"Unknown maamar_id {mid_b}")
            else:
                _check_graph_year(bloc, mid_b, occ.get("year_he", ""))


def validate_sharded_indexes(
    *,
    manifest: dict[str, Any],
    schemas: dict[str, dict[str, Any]],
    sources_doc: dict[str, Any],
    maamarim_by_id: dict[str, dict[str, Any]],
    errs: ValidationErrorList,
    root_dir: Path,
    data_dir: Path,
) -> None:
    """Validate sharded reverse-source, kushya, graph-topology, graph-detail, and concordance indexes."""
    import gzip
    import json
    from pydantic import ValidationError

    eps = manifest.get("entrypoints") or {}
    indexes_dir = data_dir / "indexes"

    # 1. Sharded sources_manifest.json + sources/<corpus_id>.json
    src_man_rel = eps.get("sources_manifest")
    src_man_path = (root_dir / src_man_rel) if src_man_rel else (indexes_dir / "sources_manifest.json")
    if src_man_rel and not src_man_path.is_file():
        errs.add("manifest.entrypoints", f"Missing sources_manifest file: {src_man_path}")
    elif src_man_path.is_file():
        src_man_raw = load_json(src_man_path)
        if "sources_manifest" in schemas:
            validate_against_schema(
                src_man_raw,
                schemas["sources_manifest"],
                schemas["sources_manifest"],
                "sources_manifest",
                errs,
            )
        try:
            src_man = SourcesManifestDocument.model_validate(src_man_raw)
        except ValidationError as exc:
            errs.add("sources_manifest", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            src_man = None
        if src_man is not None:
            exp_corpora = [c for c in (sources_doc.get("corpora") or []) if c.get("books")]
            if len(src_man.corpora) != len(exp_corpora):
                errs.add(
                    "sources_manifest",
                    f"Corpora count {len(src_man.corpora)} != sources.json corpora count {len(exp_corpora)}",
                )
            seen_cat_files: set[Path] = set()
            sum_books = 0
            sum_loci = 0
            sum_apps = 0
            for cat in src_man.corpora:
                cat_path = root_dir / cat.shard_path
                if not cat_path.is_file():
                    errs.add(f"sources_manifest.{cat.corpus_id}", f"Missing category shard: {cat.shard_path}")
                    continue
                seen_cat_files.add(cat_path.resolve())
                cat_doc = load_json(cat_path)
                validate_against_schema(
                    cat_doc,
                    schemas["sources"],
                    schemas["sources"],
                    f"sources_shard({cat.corpus_id})",
                    errs,
                )
                cat_corpora = cat_doc.get("corpora") or []
                if len(cat_corpora) != 1 or cat_corpora[0].get("corpus_id") != cat.corpus_id:
                    errs.add(
                        f"sources_shard({cat.corpus_id})",
                        "Sharded source file must contain exactly 1 matching corpus object",
                    )
                else:
                    c_books = cat_corpora[0].get("books") or []
                    c_loci = sum(len(b.get("loci") or []) for b in c_books)
                    c_apps = sum(len(loc.get("appearances") or []) for b in c_books for loc in (b.get("loci") or []))
                    if (len(c_books), c_loci, c_apps) != (cat.book_count, cat.locus_count, cat.appearance_count):
                        errs.add(
                            f"sources_shard({cat.corpus_id})",
                            f"Count mismatch shard=({len(c_books)},{c_loci},{c_apps}) vs manifest=({cat.book_count},{cat.locus_count},{cat.appearance_count})",
                        )
                sum_books += cat.book_count
                sum_loci += cat.locus_count
                sum_apps += cat.appearance_count
            if (sum_books, sum_loci, sum_apps) != (src_man.total_books, src_man.total_loci, src_man.total_appearances):
                errs.add("sources_manifest", "Manifest totals do not match sum of category counts")
            src_shards_dir = indexes_dir / "sources"
            if src_shards_dir.is_dir():
                for sp in sorted(src_shards_dir.glob("*.json")):
                    if sp.resolve() not in seen_cat_files:
                        errs.add("indexes.sources", f"Orphan source category shard: {sp.name}")

    # 2. Precomputed kushya_index.json
    kush_rel = eps.get("kushya_index")
    kush_path = (root_dir / kush_rel) if kush_rel else (indexes_dir / "kushya_index.json")
    if kush_rel and not kush_path.is_file():
        errs.add("manifest.entrypoints", f"Missing kushya_index file: {kush_path}")
    elif kush_path.is_file():
        kush_raw = load_json(kush_path)
        if "kushya_index" in schemas:
            validate_against_schema(
                kush_raw,
                schemas["kushya_index"],
                schemas["kushya_index"],
                "kushya_index",
                errs,
            )
        try:
            kush_doc = KushyaIndexDocument.model_validate(kush_raw)
        except ValidationError as exc:
            errs.add("kushya_index", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            kush_doc = None
        if kush_doc is not None:
            exp_disc = sum(int(m.get("discourse_kushya_count") or 0) for m in maamarim_by_id.values())
            exp_par = sum(int(m.get("parallel_iyun_count") or 0) for m in maamarim_by_id.values())
            if kush_doc.stats.discourse_kushya_count != exp_disc:
                errs.add(
                    "kushya_index",
                    f"discourse_kushya_count={kush_doc.stats.discourse_kushya_count} != shards={exp_disc}",
                )
            if kush_doc.stats.parallel_iyun_count != exp_par:
                errs.add(
                    "kushya_index",
                    f"parallel_iyun_count={kush_doc.stats.parallel_iyun_count} != shards={exp_par}",
                )
            if kush_doc.stats.total_questions != len(kush_doc.questions):
                errs.add("kushya_index", "stats.total_questions != len(questions)")
            for q_ent in kush_doc.questions:
                m_meta = maamarim_by_id.get(q_ent.maamar_id)
                if m_meta is None:
                    errs.add("kushya_index", f"Unknown maamar_id {q_ent.maamar_id!r}")
                    continue
                yr = m_meta.get("year") or {}
                if q_ent.year_he != str(yr.get("hebrew") or "") or q_ent.year_num != int(yr.get("numeric") or 0):
                    errs.add("kushya_index", f"Year mismatch on {q_ent.item_id}")

    # 3. Compact graph_topology.json + sharded graph_details/<section_id>.json
    topo_rel = eps.get("graph_topology")
    topo_path = (root_dir / topo_rel) if topo_rel else (indexes_dir / "graph_topology.json")
    if topo_rel and not topo_path.is_file():
        errs.add("manifest.entrypoints", f"Missing graph_topology file: {topo_path}")
    elif topo_path.is_file():
        topo_bytes = topo_path.read_bytes()
        topo_gz_len = len(gzip.compress(topo_bytes))
        if topo_gz_len >= 350 * 1024:
            errs.add(
                "graph_topology",
                f"Gzipped graph_topology.json ({topo_gz_len} bytes) exceeds 350 KB ceiling ({350 * 1024} bytes)",
            )
        topo_raw = fast_loads(topo_bytes)
        if "graph_topology" in schemas:
            validate_against_schema(
                topo_raw,
                schemas["graph_topology"],
                schemas["graph_topology"],
                "graph_topology",
                errs,
            )
        try:
            topo_doc = GraphTopologyDocument.model_validate(topo_raw)
        except ValidationError as exc:
            errs.add("graph_topology", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            topo_doc = None
        if topo_doc is not None:
            if topo_doc.total_maamarim != len(maamarim_by_id):
                errs.add(
                    "graph_topology",
                    f"total_maamarim={topo_doc.total_maamarim} != ToC maamarim={len(maamarim_by_id)}",
                )
            seen_topo_mids: set[str] = set()
            for node in topo_doc.nodes:
                if node.kind == "Maamar":
                    if not node.id.startswith("maamar:"):
                        errs.add("graph_topology", f"Invalid Maamar node id {node.id!r}")
                        continue
                    mid = node.id.split(":", 1)[1]
                    seen_topo_mids.add(mid)
                    m_meta = maamarim_by_id.get(mid)
                    if m_meta is None:
                        errs.add("graph_topology", f"Unknown Maamar node {mid!r}")
                    else:
                        exp_yr = int((m_meta.get("year") or {}).get("numeric") or 0)
                        if exp_yr > 0 and node.year != exp_yr:
                            errs.add("graph_topology", f"Maamar node {mid!r} year={node.year} != {exp_yr}")
                        if node.section_id != m_meta.get("section_id"):
                            errs.add(
                                "graph_topology",
                                f"Maamar node {mid!r} section_id={node.section_id!r} != {m_meta.get('section_id')!r}",
                            )
            if seen_topo_mids != set(maamarim_by_id.keys()):
                errs.add("graph_topology", "Maamar node set does not match corpus shards")

            exp_sections = sorted(
                {str(m.get("section_id") or "") for m in maamarim_by_id.values() if m.get("section_id")}
            )
            if list(topo_doc.detail_sections) != exp_sections:
                errs.add(
                    "graph_topology",
                    f"detail_sections={list(topo_doc.detail_sections)} != expected {exp_sections}",
                )
            details_dir = indexes_dir / "graph_details"
            seen_detail_files: set[Path] = set()
            for sec_id in topo_doc.detail_sections:
                det_p = details_dir / f"{sec_id}.json"
                if not det_p.is_file():
                    errs.add("graph_details", f"Missing section detail shard: {det_p}")
                    continue
                seen_detail_files.add(det_p.resolve())
                det_raw = load_json(det_p)
                if "graph_details_shard" in schemas:
                    validate_against_schema(
                        det_raw,
                        schemas["graph_details_shard"],
                        schemas["graph_details_shard"],
                        f"graph_details({sec_id})",
                        errs,
                    )
                try:
                    det_doc = GraphSectionDetailsShard.model_validate(det_raw)
                except ValidationError as exc:
                    errs.add(f"graph_details({sec_id})", f"Pydantic schema error: {exc.errors()[0]['msg']}")
                    continue
                exp_sec_mids = {m_id for m_id, meta in maamarim_by_id.items() if meta.get("section_id") == sec_id}
                card_mids = {c.maamar_id for c in det_doc.maamar_cards}
                if card_mids != exp_sec_mids:
                    errs.add(
                        f"graph_details({sec_id})",
                        f"maamar_cards parity mismatch: {len(card_mids)} vs expected {len(exp_sec_mids)}",
                    )
            if details_dir.is_dir():
                for dp in sorted(details_dir.glob("*.json")):
                    if dp.resolve() not in seen_detail_files:
                        errs.add("graph_details", f"Orphan graph_details shard: {dp.name}")

    # 4. Offline self-concordance index concordance_terms.json
    conc_rel = eps.get("concordance_terms")
    conc_path = (root_dir / conc_rel) if conc_rel else (indexes_dir / "concordance_terms.json")
    if conc_rel and not conc_path.is_file():
        errs.add("manifest.entrypoints", f"Missing concordance_terms file: {conc_path}")
    elif conc_path.is_file():
        conc_raw = load_json(conc_path)
        if "concordance_terms" in schemas:
            validate_against_schema(
                conc_raw,
                schemas["concordance_terms"],
                schemas["concordance_terms"],
                "concordance_terms",
                errs,
            )
        try:
            conc_doc = ConcordanceTermsDocument.model_validate(conc_raw)
        except ValidationError as exc:
            errs.add("concordance_terms", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            conc_doc = None
        if conc_doc is not None:
            if conc_doc.stats.maamarim_indexed != len(maamarim_by_id) or len(conc_doc.maamarim) != len(maamarim_by_id):
                errs.add("concordance_terms", "Maamar table count does not match ToC maamarim")
            if conc_doc.stats.term_count != len(conc_doc.terms):
                errs.add("concordance_terms", "stats.term_count != len(terms)")
            for m_ent in conc_doc.maamarim:
                m_meta = maamarim_by_id.get(m_ent.maamar_id)
                if m_meta is None:
                    errs.add("concordance_terms", f"Unknown maamar_id {m_ent.maamar_id!r}")
                    continue
                if m_ent.section_id != m_meta.get("section_id"):
                    errs.add("concordance_terms", f"Section mismatch on {m_ent.maamar_id!r}")
            for stem, t_ent in conc_doc.terms.items():
                if NIKUD_RE.search(stem) or stem in STOPWORDS_HE:
                    errs.add("concordance_terms", f"Invalid pointed or stopword stem {stem!r}")
                for occ in t_ent.occurrences:
                    m_id = conc_doc.maamarim[occ.maamar_idx].maamar_id
                    max_seg = int((maamarim_by_id.get(m_id) or {}).get("segment_count") or 0)
                    if max_seg > 0 and occ.seg_index > max_seg:
                        errs.add(
                            "concordance_terms",
                            f"Stem {stem!r} occurrence seg_index={occ.seg_index} exceeds {m_id} segment_count={max_seg}",
                        )

    # 5. Cross-Year Chronological Evolution Matrix (`data/indexes/cross_year_matrix.json`)
    cy_rel = eps.get("cross_year_matrix")
    cy_path = (root_dir / cy_rel) if cy_rel else (indexes_dir / "cross_year_matrix.json")
    if cy_rel and not cy_path.is_file():
        errs.add("manifest.entrypoints", f"Missing cross_year_matrix file: {cy_path}")
    elif cy_path.is_file():
        cy_raw = load_json(cy_path)
        if "cross_year_matrix" in schemas:
            validate_against_schema(
                cy_raw,
                schemas["cross_year_matrix"],
                schemas["cross_year_matrix"],
                "cross_year_matrix",
                errs,
            )
        try:
            cy_doc = CrossYearMatrixDocument.model_validate(cy_raw)
        except ValidationError as exc:
            errs.add("cross_year_matrix", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            cy_doc = None
        if cy_doc is not None:
            if cy_doc.stats.total_maamarim != len(maamarim_by_id):
                errs.add(
                    "cross_year_matrix",
                    f"total_maamarim={cy_doc.stats.total_maamarim} != ToC maamarim={len(maamarim_by_id)}",
                )
            for grp in cy_doc.groups:
                for row in grp.rows:
                    m_meta = maamarim_by_id.get(row.maamar_id)
                    if m_meta is None:
                        errs.add(f"cross_year_matrix.{grp.group_id}", f"Unknown maamar_id {row.maamar_id!r}")
                        continue
                    exp_yr = int((m_meta.get("year") or {}).get("numeric") or 0)
                    if exp_yr > 0 and row.year_num != exp_yr:
                        errs.add(
                            f"cross_year_matrix.{grp.group_id}",
                            f"Row {row.maamar_id!r} year_num={row.year_num} != {exp_yr}",
                        )
                    if row.section_id != m_meta.get("section_id"):
                        errs.add(
                            f"cross_year_matrix.{grp.group_id}",
                            f"Row {row.maamar_id!r} section_id={row.section_id!r} != {m_meta.get('section_id')!r}",
                        )

    # 6. Biurei Musagim Concept Primers (`data/indexes/biurei_musagim.json`)
    bm_rel = eps.get("biurei_musagim")
    bm_path = (root_dir / bm_rel) if bm_rel else (indexes_dir / "biurei_musagim.json")
    if bm_rel and not bm_path.is_file():
        errs.add("manifest.entrypoints", f"Missing biurei_musagim file: {bm_path}")
    elif bm_path.is_file():
        bm_raw = load_json(bm_path)
        if "biurei_musagim" in schemas:
            validate_against_schema(
                bm_raw,
                schemas["biurei_musagim"],
                schemas["biurei_musagim"],
                "biurei_musagim",
                errs,
            )
        try:
            bm_doc = BiureiMusagimDocument.model_validate(bm_raw)
        except ValidationError as exc:
            errs.add("biurei_musagim", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            bm_doc = None
        if bm_doc is not None:
            if bm_doc.stats.total_musagim != len(bm_doc.musagim):
                errs.add("biurei_musagim", "stats.total_musagim != len(musagim)")
            if bm_doc.stats.total_root_sources != sum(len(m.root_sources) for m in bm_doc.musagim):
                errs.add("biurei_musagim", "stats.total_root_sources mismatch")
            if bm_doc.stats.total_corpus_occurrences != sum(m.corpus_count for m in bm_doc.musagim):
                errs.add("biurei_musagim", "stats.total_corpus_occurrences mismatch")
            seen_mids: set[str] = set()
            for entry in bm_doc.musagim:
                if entry.musag_id in seen_mids:
                    errs.add("biurei_musagim", f"Duplicate musag_id {entry.musag_id!r}")
                seen_mids.add(entry.musag_id)
                for occ in entry.corpus_occurrences:
                    if occ.maamar_id not in maamarim_by_id:
                        errs.add(f"biurei_musagim.{entry.musag_id}", f"Unknown maamar_id {occ.maamar_id!r}")

    # 7. Historical Eras, Dynastic Lineage & Pre-1932 Oral Traditions (`data/indexes/era_and_lineage.json`)
    el_rel = eps.get("era_and_lineage")
    el_path = (root_dir / el_rel) if el_rel else (indexes_dir / "era_and_lineage.json")
    if el_rel and not el_path.is_file():
        errs.add("manifest.entrypoints", f"Missing era_and_lineage file: {el_path}")
    elif el_path.is_file():
        el_raw = load_json(el_path)
        if "era_and_lineage" in schemas:
            validate_against_schema(
                el_raw,
                schemas["era_and_lineage"],
                schemas["era_and_lineage"],
                "era_and_lineage",
                errs,
            )
        try:
            el_doc = EraAndLineageDocument.model_validate(el_raw)
        except ValidationError as exc:
            errs.add("era_and_lineage", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            el_doc = None
        if el_doc is not None:
            if el_doc.copyright_cutoff_year != 1932:
                errs.add("era_and_lineage", f"copyright_cutoff_year={el_doc.copyright_cutoff_year} != 1932")
            if el_doc.stats.total_eras != len(el_doc.eras):
                errs.add("era_and_lineage", "stats.total_eras != len(eras)")
            if el_doc.stats.total_masters != len(el_doc.masters):
                errs.add("era_and_lineage", "stats.total_masters != len(masters)")
            if el_doc.stats.total_oral_traditions != len(el_doc.oral_traditions):
                errs.add("era_and_lineage", "stats.total_oral_traditions != len(oral_traditions)")
            if el_doc.stats.total_maamarim != len(maamarim_by_id):
                errs.add("era_and_lineage", "stats.total_maamarim != ToC maamarim")
            master_ids = {m.master_id for m in el_doc.masters}
            for note in el_doc.oral_traditions:
                if note.printed_year_ce > 1932 or note.reliability != "oral_tradition":
                    errs.add(
                        f"era_and_lineage.{note.note_id}", "Oral tradition violates 1932 cutoff or reliability gate"
                    )
                if note.master_id not in master_ids:
                    errs.add(f"era_and_lineage.{note.note_id}", f"Unknown master_id {note.master_id!r}")
            for master in el_doc.masters:
                for mid in master.sample_maamar_ids:
                    if mid not in maamarim_by_id:
                        errs.add(f"era_and_lineage.{master.master_id}", f"Unknown sample_maamar_id {mid!r}")

    # 8. Cross-Maamar Sugya Dossiers (`data/indexes/sugya_dossiers.json`)
    sd_rel = eps.get("sugya_dossiers")
    sd_path = (root_dir / sd_rel) if sd_rel else (indexes_dir / "sugya_dossiers.json")
    if sd_rel and not sd_path.is_file():
        errs.add("manifest.entrypoints", f"Missing sugya_dossiers file: {sd_path}")
    elif sd_path.is_file():
        sd_raw = load_json(sd_path)
        if "sugya_dossiers" in schemas:
            validate_against_schema(
                sd_raw, schemas["sugya_dossiers"], schemas["sugya_dossiers"], "sugya_dossiers", errs
            )
        try:
            sd_doc = SugyaDossiersDocument.model_validate(sd_raw)
        except ValidationError as exc:
            errs.add("sugya_dossiers", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            sd_doc = None
        if sd_doc is not None:
            if sd_doc.stats.dossier_count != len(sd_doc.dossiers):
                errs.add("sugya_dossiers", "stats.dossier_count != len(dossiers)")
            for dos in sd_doc.dossiers:
                if dos.primary_maamar_id not in maamarim_by_id:
                    errs.add(f"sugya_dossiers.{dos.dossier_id}", f"Unknown primary_maamar_id {dos.primary_maamar_id!r}")
                for occ in dos.occurrences:
                    if occ.maamar_id not in maamarim_by_id:
                        errs.add(f"sugya_dossiers.{dos.dossier_id}", f"Unknown occurrence maamar_id {occ.maamar_id!r}")

    # 9. Whole-Piece Blueprint Isomorphism Matches (`data/indexes/blueprint_matches.json`)
    bpm_rel = eps.get("blueprint_matches")
    bpm_path = (root_dir / bpm_rel) if bpm_rel else (indexes_dir / "blueprint_matches.json")
    if bpm_rel and not bpm_path.is_file():
        errs.add("manifest.entrypoints", f"Missing blueprint_matches file: {bpm_path}")
    elif bpm_path.is_file():
        bpm_raw = load_json(bpm_path)
        if "blueprint_matches" in schemas:
            validate_against_schema(
                bpm_raw, schemas["blueprint_matches"], schemas["blueprint_matches"], "blueprint_matches", errs
            )
        try:
            bpm_doc = BlueprintMatchesDocument.model_validate(bpm_raw)
        except ValidationError as exc:
            errs.add("blueprint_matches", f"Pydantic schema error: {exc.errors()[0]['msg']}")
            bpm_doc = None
        if bpm_doc is not None:
            if bpm_doc.stats.pair_count != len(bpm_doc.matches):
                errs.add("blueprint_matches", "stats.pair_count != len(matches)")
            for mp in bpm_doc.matches:
                if mp.source_maamar_id not in maamarim_by_id:
                    errs.add("blueprint_matches", f"Unknown source_maamar_id {mp.source_maamar_id!r}")
                if mp.target_kind == "shem_mishmuel_maamar" and mp.target_maamar_id not in maamarim_by_id:
                    errs.add("blueprint_matches", f"Unknown target_maamar_id {mp.target_maamar_id!r}")
    _ = json  # keep stdlib import active if extended


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Validate Shem MiShmuel data schemas, invariants & referential integrity")
    ap.add_argument(
        "--report", action="store_true", help="Run non-fatal corpus health telemetry report after validation"
    )
    # Retained strictly for legacy data/ backlog compatibility in CI (ci.yml);
    # per-run strictness is enforced unconditionally in verify_stage_outputs.py --stage post-merge.
    ap.add_argument(
        "--strict-editorial",
        action="store_true",
        help="Fail on editorial punct_edits/sub_segments parity violations across checked shards",
    )
    ap.add_argument(
        "--strict-status-lattice",
        action="store_true",
        help="Fail when verified_exact citations carry severe action_flags without blind re-verification",
    )
    args = ap.parse_args(argv)
    editorial_warnings: list[str] = []
    lattice_warnings: list[str] = []
    lattice_baseline_path = ROOT / "local_db" / "status_lattice_baseline.json"
    enforce_lattice_ratchet = DATA_DIR.resolve() == (ROOT / "data").resolve() and lattice_baseline_path.is_file()
    status_lattice_baseline: dict[str, set[str]] = {}
    if enforce_lattice_ratchet:
        lat_doc = load_json(lattice_baseline_path)
        if isinstance(lat_doc, dict) and isinstance(lat_doc.get("entries"), dict):
            status_lattice_baseline = {
                str(k): {str(x) for x in v} for k, v in lat_doc["entries"].items() if isinstance(v, list)
            }
    errs = ValidationErrorList()

    schemas = {
        "manifest": load_json(SCHEMA_DIR / "manifest.schema.json"),
        "toc": load_json(SCHEMA_DIR / "toc.schema.json"),
        "maamar": load_json(SCHEMA_DIR / "maamar.schema.json"),
        "topics": load_json(SCHEMA_DIR / "topic-index.schema.json"),
        "sources": load_json(SCHEMA_DIR / "source-index.schema.json"),
        "themes": load_json(SCHEMA_DIR / "themes.schema.json"),
        "audits": load_json(SCHEMA_DIR / "verification-audit.schema.json"),
        "unresolved_sources": load_json(SCHEMA_DIR / "unresolved-sources.schema.json"),
    }
    graph_schema_path = SCHEMA_DIR / "graph.schema.json"
    if graph_schema_path.exists():
        schemas["graph"] = load_json(graph_schema_path)
    collective_schema_path = SCHEMA_DIR / "collective-motifs.schema.json"
    if collective_schema_path.exists():
        schemas["collective_motifs"] = load_json(collective_schema_path)
    for opt_key, opt_filename in (
        ("graph_topology", "graph-topology.schema.json"),
        ("graph_details_shard", "graph-details-shard.schema.json"),
        ("kushya_index", "kushya-index.schema.json"),
        ("sources_manifest", "sources-manifest.schema.json"),
        ("concordance_terms", "concordance-terms.schema.json"),
        ("cross_year_matrix", "cross-year-matrix.schema.json"),
        ("biurei_musagim", "biurei-musagim.schema.json"),
        ("era_and_lineage", "era-and-lineage.schema.json"),
        ("gold_overrides", "gold-overrides.schema.json"),
        ("sugya_dossiers", "sugya-dossiers.schema.json"),
        ("blueprint_matches", "blueprint-matches.schema.json"),
    ):
        opt_p = SCHEMA_DIR / opt_filename
        if opt_p.exists():
            schemas[opt_key] = load_json(opt_p)

    works_reg = get_works_registry()
    manifest = load_json(DATA_DIR / "manifest.json")
    toc = load_json(DATA_DIR / "toc.json")
    topics = load_json(DATA_DIR / "indexes" / "topics.json")
    sources = load_json(DATA_DIR / "indexes" / "sources.json")
    themes = load_json(DATA_DIR / "themes.json")
    audits_dir = DATA_DIR / "audits"
    audits_index_path = audits_dir / AUDITS_INDEX_FILENAME
    unres_rel = manifest.get("entrypoints", {}).get("unresolved_sources", "data/unresolved_sources.json")
    unres_path = ROOT / unres_rel
    unresolved_doc: dict[str, Any] = {"entries": [], "summary": {}}
    if not unres_path.exists():
        errs.add("manifest.entrypoints", f"Missing unresolved_sources file: {unres_path}")
    else:
        unresolved_doc = load_json(unres_path)
        validate_against_schema(
            unresolved_doc, schemas["unresolved_sources"], schemas["unresolved_sources"], "unresolved_sources", errs
        )

    gold_overrides_path = DATA_DIR / "gold_overrides.json"
    if gold_overrides_path.is_file() and "gold_overrides" in schemas:
        gold_doc = load_json(gold_overrides_path)
        validate_against_schema(gold_doc, schemas["gold_overrides"], schemas["gold_overrides"], "gold_overrides", errs)
        active_rt_idioms = set(load_effective_pattern_tuple_from_disk("classical_rt_idioms"))
        for g_cid, g_ent in (gold_doc.get("entries") or {}).items():
            if not isinstance(g_ent, dict):
                continue
            if g_ent.get("category") == "rashei_tevos" and g_ent.get("action") == "pin":
                g_pay = g_ent.get("payload") or {}
                abbr_g = str(g_pay.get("abbr") or "")
                exp_g = str(g_pay.get("expanded_he") or "")
                if (
                    abbr_g
                    and exp_g
                    and not is_plausible_rt_expansion(abbr_g, exp_g, active_rt_idioms=frozenset(active_rt_idioms))
                ):
                    errs.add(f"gold_overrides({g_cid})", f"Implausible gold RT expansion {abbr_g!r} -> {exp_g!r}")
    from smlib.pipeline_manifest import PIPELINE_STAGES as _DAG_STAGES

    import ast as _ast

    for _st_spec in _DAG_STAGES:
        _ep_p = ROOT / _st_spec.entrypoint
        if not _ep_p.is_file():
            continue
        _ep_tree = _ast.parse(_ep_p.read_text(encoding="utf-8"), filename=str(_ep_p))
        _calls_gold_writer = any(
            (isinstance(_n, _ast.Name) and _n.id == "write_gold_overrides_manual")
            or (isinstance(_n, _ast.Attribute) and _n.attr == "write_gold_overrides_manual")
            for _n in _ast.walk(_ep_tree)
        )
        if _calls_gold_writer:
            errs.add(
                f"gold_overrides_immutability({_st_spec.stage_id})",
                f"PIPELINE_STAGES script {_st_spec.entrypoint} is forbidden from mutating gold_overrides.json",
            )
    validate_against_schema(manifest, schemas["manifest"], schemas["manifest"], "manifest", errs)
    src_licenses = manifest.get("provenance", {}).get("source_licenses")
    if not isinstance(src_licenses, list) or not src_licenses:
        errs.add("manifest.provenance", "Missing non-empty provenance.source_licenses array")
    validate_against_schema(toc, schemas["toc"], schemas["toc"], "toc", errs)
    validate_against_schema(topics, schemas["topics"], schemas["topics"], "topics", errs)
    validate_against_schema(sources, schemas["sources"], schemas["sources"], "sources", errs)
    validate_against_schema(themes, schemas["themes"], schemas["themes"], "themes", errs)
    all_audits_list: list[dict[str, Any]] = []
    if audits_index_path.exists():
        aud_idx_doc = load_json(audits_index_path)
        shard_audit_sum = 0
        for rel_file in aud_idx_doc.get("files") or []:
            shard_p = ROOT / rel_file
            if not shard_p.exists():
                errs.add("audits.index", f"Missing sharded audit file: {rel_file}")
                continue
            sub_aud = load_json(shard_p)
            validate_against_schema(sub_aud, schemas["audits"], schemas["audits"], f"audits({rel_file})", errs)
            shard_audits = sub_aud.get("audits") or []
            shard_audit_sum += len(shard_audits)
            all_audits_list.extend(shard_audits)
        if int(aud_idx_doc.get("total_audits") or 0) != shard_audit_sum:
            errs.add(
                "audits.index",
                f"total_audits={aud_idx_doc.get('total_audits')} != shard sum {shard_audit_sum}",
            )
    else:
        audits_doc = load_audits_doc(audits_dir, manifest=manifest, root=ROOT)
        validate_against_schema(audits_doc, schemas["audits"], schemas["audits"], "audits", errs)
        all_audits_list = list(audits_doc.get("audits") or [])

    graph_doc: dict[str, Any] | None = None
    graph_rel = manifest.get("entrypoints", {}).get("beit_midrash_graph")
    if graph_rel:
        graph_path = ROOT / graph_rel
        if not graph_path.exists():
            errs.add("manifest.entrypoints", f"Missing beit_midrash_graph file: {graph_path}")
        else:
            graph_doc = load_json(graph_path)
    elif (DATA_DIR / "indexes" / "graph.json").exists():
        graph_doc = load_json(DATA_DIR / "indexes" / "graph.json")
    if graph_doc is not None and "graph" in schemas:
        validate_against_schema(graph_doc, schemas["graph"], schemas["graph"], "graph", errs)

    gp_rel = manifest.get("entrypoints", {}).get("beit_midrash_graph_pillars")
    gp_manifest_path = (ROOT / gp_rel) if gp_rel else (DATA_DIR / "indexes" / "graph_pillars" / "manifest.json")
    if gp_rel and not gp_manifest_path.exists():
        errs.add("manifest.entrypoints", f"Missing beit_midrash_graph_pillars file: {gp_manifest_path}")
    elif gp_manifest_path.exists():
        gp_manifest = load_json(gp_manifest_path)
        pillars_map = gp_manifest.get("pillars")
        if not isinstance(pillars_map, dict):
            errs.add("graph_pillars", "manifest.json missing pillars object")
        else:
            req_pillar_keys: dict[str, tuple[str, ...]] = {
                "bridges": ("halacha_bridge_graph", "rare_pair_bridges"),
                "meshalim": ("mashal_index",),
                "lineage": ("lineage_triads",),
                "expounders": ("citation_expounder_graph",),
                "echoes": ("beit_abba_echoes",),
            }
            for req_p, payload_keys in req_pillar_keys.items():
                p_ent = pillars_map.get(req_p)
                if not isinstance(p_ent, dict) or not p_ent.get("path"):
                    errs.add("graph_pillars", f"manifest.json missing pillar '{req_p}'")
                    continue
                p_file = ROOT / str(p_ent["path"])
                if not p_file.exists():
                    errs.add("graph_pillars", f"Missing graph pillar shard: {p_file}")
                else:
                    p_doc = load_json(p_file)
                    if p_doc.get("pillar") != req_p:
                        errs.add("graph_pillars", f"{p_file.name} pillar={p_doc.get('pillar')!r} != {req_p!r}")
                    total_items = 0
                    for pk in payload_keys:
                        if not isinstance(p_doc.get(pk), list):
                            errs.add("graph_pillars", f"{p_file.name} missing list key '{pk}'")
                        else:
                            total_items += len(p_doc[pk])
                    if isinstance(p_ent.get("count"), int) and int(p_ent["count"]) != total_items:
                        errs.add(
                            "graph_pillars",
                            f"{p_file.name} count mismatch: manifest={p_ent['count']} != actual={total_items}",
                        )

    collective_motifs_doc: dict[str, Any] | None = None
    cm_rel = manifest.get("entrypoints", {}).get("collective_motifs")
    if cm_rel:
        cm_path = ROOT / cm_rel
        if not cm_path.exists():
            errs.add("manifest.entrypoints", f"Missing collective_motifs file: {cm_path}")
        else:
            collective_motifs_doc = load_json(cm_path)
    elif (DATA_DIR / "indexes" / "collective_motifs.json").exists():
        collective_motifs_doc = load_json(DATA_DIR / "indexes" / "collective_motifs.json")
    if collective_motifs_doc is not None and "collective_motifs" in schemas:
        validate_against_schema(
            collective_motifs_doc,
            schemas["collective_motifs"],
            schemas["collective_motifs"],
            "collective_motifs",
            errs,
        )

    audits_by_id: dict[str, dict[str, Any]] = {}
    for a in all_audits_list:
        aid_k = a["audit_id"]
        if aid_k in audits_by_id:
            errs.add(f"audits({aid_k})", f"Duplicate audit_id '{aid_k}'")
        audits_by_id[aid_k] = a
    themes_by_id: dict[str, dict[str, Any]] = {}
    for t in themes.get("themes", []):
        tid_k = t["theme_id"]
        if tid_k in themes_by_id:
            errs.add(f"themes({tid_k})", f"Duplicate theme_id '{tid_k}'")
        themes_by_id[tid_k] = t
    unresolved_by_id = {
        e["unresolved_id"]: e
        for e in unresolved_doc.get("entries", [])
        if isinstance(e, dict) and e.get("unresolved_id")
    }
    expected_unresolved_ids: set[str] = set()

    from collections import Counter
    from smlib.structural_crf import check_crf_role_collapse, check_structural_crf_distribution_health

    maamarim_by_id: dict[str, dict[str, Any]] = {}
    crf_role_counts: Counter[str] = Counter()
    all_citations_by_id: dict[str, tuple[str, dict[str, Any]]] = {}
    all_parallels_by_id: dict[str, tuple[str, dict[str, Any]]] = {}
    corpus_voc_tokens = 0
    corpus_pointed_tokens = 0
    total_rt_entries = 0
    total_typo_entries = 0
    total_self_refs = 0
    total_extra_excerpts = 0
    total_delayed_target_mids: list[tuple[str, str, str]] = []

    expected_shard_paths: set[Path] = set()
    total_sections_count = 0
    total_segments_count = 0
    declarative_traps = _load_declarative_homograph_traps()
    for vol in toc.get("volumes", []):
        for sec in vol.get("sections", []):
            total_sections_count += 1
            for yr in sec.get("years", []):
                for entry in yr.get("maamarim", []):
                    mid = entry["maamar_id"]
                    shard_path = ROOT / entry["shard_path"]
                    if not shard_path.exists():
                        errs.add(f"toc:{mid}", f"Shard file missing: {shard_path}")
                        continue
                    expected_shard_paths.add(shard_path.resolve())
                    if mid in maamarim_by_id:
                        errs.add(f"toc:{mid}", f"Duplicate maamar_id '{mid}' in ToC")
                    maamar = load_json(shard_path)
                    maamarim_by_id[mid] = maamar
                    total_segments_count += len(maamar.get("segments", []))
                    validate_against_schema(maamar, schemas["maamar"], schemas["maamar"], f"maamar({mid})", errs)

                    if maamar["maamar_id"] != mid:
                        errs.add(f"maamar({mid})", "maamar_id mismatch with ToC")
                    if maamar["title"]["header_he"] != entry["header_he"]:
                        errs.add(f"maamar({mid})", "header_he mismatch with ToC")
                    if not maamar["title"]["header_he"].strip() or NIKUD_RE.search(maamar["title"]["header_he"]):
                        errs.add(f"maamar({mid})", "header_he is blank or contains forbidden nikud")

                    # Non-blank Mavo & Opening Anchor book-sync checks
                    oa = maamar["mavo"]["opening_anchor"]
                    if (
                        not maamar["mavo"]["summary_he"].strip()
                        or not maamar["mavo"]["core_yesod"]["statement_he"].strip()
                        or not maamar["mavo"]["avodah_takeaway_he"].strip()
                    ):
                        errs.add(
                            f"maamar({mid}).mavo", "Blank summary_he, core_yesod.statement_he, or avodah_takeaway_he"
                        )
                    oa_disp_norm = oa["display_ref_he"].replace("״", '"')
                    if oa["sefaria_ref"].startswith("Rashi on ") and 'רש"י' not in oa_disp_norm:
                        errs.add(
                            f"maamar({mid}).opening_anchor",
                            f"sefaria_ref '{oa['sefaria_ref']}' does not match display_ref_he '{oa['display_ref_he']}'",
                        )
                    if oa["sefaria_ref"].startswith("Ramban on ") and 'רמב"ן' not in oa_disp_norm:
                        errs.add(
                            f"maamar({mid}).opening_anchor",
                            f"sefaria_ref '{oa['sefaria_ref']}' does not match display_ref_he '{oa['display_ref_he']}'",
                        )
                    oa_err = hrr.validate_display_ref_completeness(oa["sefaria_ref"], oa["display_ref_he"])
                    if oa_err:
                        errs.add(f"maamar({mid}).opening_anchor", oa_err)
                    br = maamar["mavo"]["core_yesod"].get("halacha_to_chassidus_bridge")
                    if br and br.get("source_ref_he"):
                        if hrr.ASCII_ALPHA_RE.search(br["source_ref_he"]) or hrr.DOUBLE_SPACE_RE.search(
                            br["source_ref_he"]
                        ):
                            errs.add(
                                f"maamar({mid}).mavo.bridge",
                                f"Invalid Hebrew characters/spacing in source_ref_he '{br['source_ref_he']}'",
                            )

                    shard_themes = [tm["theme_id"] for tm in maamar["theme_memberships"]]
                    if sorted(shard_themes) != sorted(entry["theme_ids"]):
                        errs.add(
                            f"maamar({mid})",
                            f"theme_ids mismatch: shard={shard_themes} vs toc={entry['theme_ids']}",
                        )
                    for tid in shard_themes:
                        if tid not in themes_by_id:
                            errs.add(f"maamar({mid})", f"Unknown theme_id '{tid}'")

                    segs_by_idx: dict[int, dict[str, Any]] = {}
                    shard_cits_by_seg: dict[int, list[dict[str, Any]]] = {}
                    for _c in maamar.get("citations") or []:
                        shard_cits_by_seg.setdefault(int(_c.get("seg_index") or 0), []).append(_c)
                    shard_srefs_by_seg: dict[int, list[dict[str, Any]]] = {}
                    for _sr in maamar.get("self_refs") or []:
                        shard_srefs_by_seg.setdefault(int(_sr.get("seg_index") or 0), []).append(_sr)
                    shard_voc_tokens = 0
                    shard_pointed_tokens = 0
                    kushya_ids = {k["kushya_id"] for k in maamar["mavo"]["kushyos"]}
                    seen_gl_keys: set[str] = set()
                    for seg in maamar["segments"]:
                        sidx = seg["seg_index"]
                        segs_by_idx[sidx] = seg
                        raw = seg["source_raw"]
                        if not raw.strip():
                            errs.add(f"maamar({mid}).seg[{sidx}]", "Blank source_raw")
                        if "biur_he" in seg or "elucidation_woven_he" in seg:
                            errs.add(
                                f"maamar({mid}).seg[{sidx}]", "Forbidden legacy biur_he or elucidation_woven_he present"
                            )
                        is_yr_hdr = seg["discourse_role"] == "year_header" and len(raw.strip()) < 45
                        if not is_yr_hdr:
                            step_he = (seg.get("step_he") or "").strip()
                            if (
                                len(step_he) < 4
                                or len(step_he) > 140
                                or not any("\u05d0" <= ch <= "\u05ea" for ch in step_he)
                            ):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}]", f"Missing or invalid marginal step_he ({step_he!r})"
                                )
                            elif NIKUD_RE.search(step_he) or hrr.ASCII_ALPHA_RE.search(step_he):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}]", f"step_he must be unpointed Hebrew ({step_he!r})"
                                )
                            elif step_he == raw.strip():
                                errs.add(f"maamar({mid}).seg[{sidx}]", "step_he silently copied source_raw")
                        prev_gl_end = 0
                        for gl_i, gl in enumerate(seg.get("glosses_he", [])):
                            gs, ge = gl["char_start"], gl["char_end"]
                            if gs < prev_gl_end or ge <= gs or ge > len(raw):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].gloss[{gl_i}]",
                                    f"Invalid/overlapping gloss range [{gs}:{ge}]",
                                )
                            prev_gl_end = max(prev_gl_end, ge)
                            if raw[gs:ge] != gl["phrase_he"]:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].gloss[{gl_i}]",
                                    f"Gloss slice [{gs}:{ge}]='{raw[gs:ge]}' != '{gl['phrase_he']}'",
                                )
                            g_txt = (gl.get("gloss_he") or "").strip()
                            if (
                                len(g_txt) < 3
                                or not any("\u05d0" <= ch <= "\u05ea" for ch in g_txt)
                                or hrr.ASCII_ALPHA_RE.search(g_txt)
                            ):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].gloss[{gl_i}]", f"Invalid Hebrew gloss_he '{g_txt}'"
                                )
                            else:
                                gl_reasons = gf.check_gloss_quality(
                                    raw, gs, ge, gl["phrase_he"], g_txt, seg.get("rashei_tevos", [])
                                )
                                if gl_reasons:
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].gloss[{gl_i}]",
                                        f"Gloss violates anti-RT-mirror guardrail ({', '.join(gl_reasons)}): {gl['phrase_he']!r}",
                                    )
                            pkey = gf.normalize_gloss_phrase_key(gl["phrase_he"])
                            if pkey and pkey in seen_gl_keys:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].gloss[{gl_i}]",
                                    f"Duplicate gloss phrase in maamar: {gl['phrase_he']!r}",
                                )
                            elif pkey:
                                seen_gl_keys.add(pkey)
                        unpointed = strip_nikud(seg["source_nikud"])
                        if unpointed != strip_nikud(raw):
                            errs.add(
                                f"maamar({mid}).seg[{sidx}]",
                                f"Nikud consonant drift!\n  raw:       {raw[:80]}\n  unpointed: {unpointed[:80]}",
                            )
                        else:
                            for rtok, ntok in zip(raw.split(), seg["source_nikud"].split(), strict=False):
                                if not na.should_skip_token_nikud(rtok):
                                    shard_voc_tokens += 1
                                    corpus_voc_tokens += 1
                                    if na.has_vowel(ntok):
                                        shard_pointed_tokens += 1
                                        corpus_pointed_tokens += 1
                                    if na.strip_nikud(rtok).strip(na.PUNCT_TRIM) == "רוגזו" and not na.has_vowel(ntok):
                                        errs.add(f"maamar({mid}).seg[{sidx}]", f"Unpointed רוגזו detected: '{ntok}'")

                        for trap_pat, trap_msg in declarative_traps:
                            if trap_pat in seg["source_nikud"]:
                                errs.add(f"maamar({mid}).seg[{sidx}]", trap_msg)
                        if "חוֹשֵׂךְ" in seg["source_nikud"] and (
                            "בְּנוֹ" not in seg["source_nikud"] and "שִׁבְטוֹ" not in seg["source_nikud"]
                        ):
                            errs.add(
                                f"maamar({mid}).seg[{sidx}]", "Wrong homograph חוֹשֵׂךְ ('who withholds') instead of חוֹשֶׁךְ"
                            )
                        new_meta = set(na.CANTILLATION_AND_META_RE.findall(seg["source_nikud"])) - set(
                            na.CANTILLATION_AND_META_RE.findall(raw)
                        )
                        if new_meta:
                            codes = ", ".join(f"U+{ord(ch):04X}" for ch in sorted(new_meta))
                            errs.add(
                                f"maamar({mid}).seg[{sidx}]",
                                f"Stray cantillation/meta mark(s) in source_nikud: {codes}",
                            )
                        # Reject illegal double vowel marks on a single Hebrew consonant (preserves Masoretic dechiq dagesh)
                        for bchar, cmarks in na.cluster_hebrew(seg["source_nikud"]):
                            if na.HEBREW_LETTER_RE.match(bchar) and len(na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}]",
                                    f"Multiple vowel marks on single consonant {bchar + cmarks!r}",
                                )

                        prev_rt_end = 0
                        rt_span_set: set[tuple[int, int]] = set()
                        for rt in seg["rashei_tevos"]:
                            total_rt_entries += 1
                            rs, re_pos = rt["char_start"], rt["char_end"]
                            if rs < prev_rt_end or re_pos <= rs or re_pos > len(raw):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                    f"Overlapping, unsorted, or out-of-bounds rashei_tevos range [{rs}:{re_pos}] after {prev_rt_end}",
                                )
                            prev_rt_end = max(prev_rt_end, re_pos)
                            rt_span_set.add((rs, re_pos))
                            sliced = raw[rs:re_pos]
                            if sliced != rt["abbr"]:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                    f"Offset [{rs}:{re_pos}] sliced '{sliced}', expected '{rt['abbr']}'",
                                )
                            exp_he = (rt.get("expanded_he") or "").strip()
                            if not exp_he or not any("\u05d0" <= ch <= "\u05ea" for ch in exp_he):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                    f"Blank or non-Hebrew expanded_he: '{exp_he}'",
                                )
                            if " / " in exp_he:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                    f"Unresolved dual-meaning slash in expanded_he: '{exp_he}'",
                                )
                            for bad_pf in load_effective_pattern_tuple_from_disk("corrupt_rt_prefixes"):
                                if bad_pf in exp_he:
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                        f"Corrupt prefix expansion '{bad_pf}' in '{exp_he}'",
                                    )
                            if exp_he and not is_plausible_rt_expansion(rt["abbr"], exp_he):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                    f"Implausible/offset-shifted rashei_tevos expansion '{rt['abbr']}' -> '{exp_he}'",
                                )
                            ntok_rt = rtr.normalize_tok(rt["abbr"])
                            if '"' in ntok_rt:
                                ex_flag, ex_reason = rtr.is_exempt_gershayim_token(raw, rs, re_pos, ntok_rt)
                                if ex_flag:
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].rt({rt['abbr']})",
                                        f"Exempt {ex_reason} token wrongly expanded as '{exp_he}'",
                                    )

                        # 100% acronym & mandatory geresh completeness check
                        for m_rt in rtr.GERSHAYIM_RE.finditer(raw):
                            rs, re_pos = m_rt.start(), m_rt.end()
                            ntok_rt = rtr.normalize_tok(m_rt.group(0))
                            ex_flag, _ = rtr.is_exempt_gershayim_token(raw, rs, re_pos, ntok_rt)
                            if not ex_flag and (rs, re_pos) not in rt_span_set:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({m_rt.group(0)})",
                                    f"Missing rashei_tevos expansion for non-exempt acronym '{m_rt.group(0)}' at [{rs}:{re_pos}]",
                                )
                        for m_gr in rtr.GERESH_RE.finditer(raw):
                            rs, re_pos = m_gr.start(), m_gr.end()
                            ntok_rt = rtr.normalize_tok(m_gr.group(0))
                            if (
                                ntok_rt in rtr.GERESH_UNAMBIGUOUS
                                and not rtr.is_suppressed_geresh(ntok_rt)
                                and (rs, re_pos) not in rt_span_set
                            ):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].rt({m_gr.group(0)})",
                                    f"Missing mandatory geresh expansion '{m_gr.group(0)}' at [{rs}:{re_pos}]",
                                )

                        prev_tp_end = 0
                        typo_span_set: list[tuple[int, int]] = []
                        for tp_i, tp in enumerate(seg.get("typos", [])):
                            total_typo_entries += 1
                            ts, te = tp["char_start"], tp["char_end"]
                            if ts < prev_tp_end or te <= ts or te > len(raw):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                    f"Invalid or overlapping typo range [{ts}:{te}] after {prev_tp_end}",
                                )
                            prev_tp_end = max(prev_tp_end, te)
                            typo_span_set.append((ts, te))
                            if raw[ts:te] != tp["original_he"]:
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                    f"Typo slice [{ts}:{te}]='{raw[ts:te]}' != '{tp['original_he']}'",
                                )
                            sugg_he = (tp.get("suggested_he") or "").strip()
                            orig_he = (tp.get("original_he") or "").strip()
                            if (
                                not sugg_he
                                or not any("\u05d0" <= ch <= "\u05ea" for ch in sugg_he)
                                or NIKUD_RE.search(sugg_he)
                                or hrr.ASCII_ALPHA_RE.search(sugg_he)
                            ):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                    f"suggested_he must be unpointed Rabbinic Hebrew ({sugg_he!r})",
                                )
                            elif strip_nikud(sugg_he) == strip_nikud(orig_he):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                    f"Typo suggested_he {sugg_he!r} has identical consonants to original_he {orig_he!r}",
                                )
                            note_he = (tp.get("note_he") or "").strip()
                            if (
                                len(note_he) < 4
                                or len(note_he) > 200
                                or not any("\u05d0" <= ch <= "\u05ea" for ch in note_he)
                                or NIKUD_RE.search(note_he)
                                or hrr.ASCII_ALPHA_RE.search(note_he)
                            ):
                                errs.add(
                                    f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                    f"note_he must be 4..200 chars of unpointed Rabbinic Hebrew ({note_he!r})",
                                )
                            sugg_nk = tp.get("suggested_nikud")
                            if sugg_nk is not None:
                                if strip_nikud(sugg_nk) != strip_nikud(tp["suggested_he"]):
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                        f"suggested_nikud {sugg_nk!r} drifted from suggested_he {tp['suggested_he']!r}",
                                    )
                                new_tp_meta = set(na.CANTILLATION_AND_META_RE.findall(sugg_nk)) - set(
                                    na.CANTILLATION_AND_META_RE.findall(tp["suggested_he"])
                                )
                                if new_tp_meta:
                                    codes = ", ".join(f"U+{ord(ch):04X}" for ch in sorted(new_tp_meta))
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                        f"Stray cantillation/meta mark(s) in suggested_nikud: {codes}",
                                    )
                                for bchar, cmarks in na.cluster_hebrew(sugg_nk):
                                    if na.HEBREW_LETTER_RE.match(bchar) and len(na.VOWEL_ONLY_RE.findall(cmarks)) > 1:
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].typo[{tp_i}]",
                                            f"Multiple vowel marks on single consonant {bchar + cmarks!r} in suggested_nikud",
                                        )

                        # Editorial sub-segment splits and glosses (no legacy woven biur)
                        for rk in seg.get("resolves_kushya_ids", []):
                            if rk not in kushya_ids:
                                errs.add(f"maamar({mid}).seg[{sidx}]", f"Unknown kushya_id '{rk}'")

                        editorial = seg.get("editorial")
                        if editorial:
                            prev_ed_end = -1
                            for pe in editorial.get("punct_edits", []):
                                rp = pe["raw_pos"]
                                rlen = pe["replace_len"]
                                ptxt = pe["text"]
                                if rp < 0 or rp + rlen > len(raw):
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].editorial",
                                        f"Out-of-bounds punct_edit [{rp}+{rlen}]",
                                    )
                                if rp < prev_ed_end:
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].editorial",
                                        f"Unsorted/overlapping punct_edit at {rp} < {prev_ed_end}",
                                    )
                                prev_ed_end = rp + rlen
                                if NIKUD_RE.search(ptxt) or re.search(r"[\u05D0-\u05EA\"']", ptxt):
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].editorial",
                                        f"Forbidden Hebrew letter/nikud/ASCII quote in punct_edit {ptxt!r}",
                                    )
                                if ptxt == "“" and rlen == 0:
                                    pre_slice = raw[max(0, rp - 12) : rp].rstrip(".,;: ")
                                    if TRAILING_META_Q_RE.search(pre_slice):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Closing quote at {rp} placed after trailing meta token in {pre_slice!r}",
                                        )
                                if ptxt == "”" and rlen == 0:
                                    post_slice = raw[rp : min(len(raw), rp + 28)].lstrip()
                                    if has_leading_intro_quote(post_slice):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Opening quote at {rp} swallows citation introducer in {post_slice!r}",
                                        )
                                if (
                                    rlen == 0
                                    and ptxt in ("”", "“", "’", "‘")
                                    and 0 < rp < len(raw)
                                    and re.match(r"[\u05D0-\u05EA]", raw[rp - 1])
                                    and re.match(r"[\u05D0-\u05EA]", raw[rp])
                                ):
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].editorial",
                                        f"Mid-word quote {ptxt!r} inserted at raw_pos={rp}",
                                    )
                                for rs, re_pos in rt_span_set:
                                    if not (rp + rlen <= rs or rp >= re_pos):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"punct_edit [{rp}:{rp + rlen}] collides with rt span [{rs}:{re_pos}]",
                                        )
                                if rlen > 0:
                                    for ts, te in typo_span_set:
                                        if not (rp + rlen <= ts or rp >= te):
                                            errs.add(
                                                f"maamar({mid}).seg[{sidx}].editorial",
                                                f"punct_edit [{rp}:{rp + rlen}] collides with typo span [{ts}:{te}]",
                                            )
                            subs = editorial.get("sub_segments", [])
                            if subs:
                                prev_end = 0
                                for sb_i, sub in enumerate(subs, 1):
                                    if sub["sub_index"] != sb_i:
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Non-sequential sub_index {sub['sub_index']}",
                                        )
                                    if "biur_he" in sub:
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Forbidden legacy biur_he in sub_segment {sb_i}",
                                        )
                                    rs_b, re_b = sub["raw_start"], sub["raw_end"]
                                    if rs_b < prev_end or re_b <= rs_b or re_b > len(raw):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Invalid sub_segment range [{rs_b}:{re_b}]",
                                        )
                                    sub_step = (sub.get("step_he") or "").strip()
                                    if (
                                        len(sub_step) < 4
                                        or len(sub_step) > 140
                                        or not any("\u05d0" <= ch <= "\u05ea" for ch in sub_step)
                                    ):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Missing or invalid sub_segment {sb_i} step_he ({sub_step!r})",
                                        )
                                    elif NIKUD_RE.search(sub_step) or hrr.ASCII_ALPHA_RE.search(sub_step):
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"sub_segment {sb_i} step_he must be unpointed Hebrew ({sub_step!r})",
                                        )
                                    elif sub_step == raw[rs_b:re_b].strip():
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"sub_segment {sb_i} step_he copied raw slice",
                                        )
                                    gap = raw[prev_end:rs_b]
                                    if gap.strip() != "":
                                        errs.add(
                                            f"maamar({mid}).seg[{sidx}].editorial",
                                            f"Non-whitespace text dropped between sub_segments at {prev_end}:{rs_b}: {gap!r}",
                                        )
                                    prev_end = re_b
                                if raw[prev_end:].strip() != "":
                                    errs.add(
                                        f"maamar({mid}).seg[{sidx}].editorial",
                                        f"Trailing text outside last sub_segment: {raw[prev_end:]!r}",
                                    )

                        parity_issues = verify_segment_editorial_parity(
                            seg,
                            shard_cits_by_seg.get(sidx, []),
                            shard_srefs_by_seg.get(sidx, []),
                        )
                        for p_msg in parity_issues:
                            if args.strict_editorial:
                                errs.add(f"maamar({mid}).seg[{sidx}].editorial_parity", p_msg)
                            else:
                                editorial_warnings.append(f"maamar({mid}).seg[{sidx}]: {p_msg}")

                        # Check Laminar span invariant (zero partial crossing overlaps) and concept dedup
                        seg_c_list = shard_cits_by_seg.get(sidx, [])
                        seen_concepts: set[str] = set()
                        for ci_idx, ci_a in enumerate(seg_c_list):
                            sa_a = ci_a.get("source_anchor") or {}
                            a_cs, a_ce = int(sa_a.get("char_start") or 0), int(sa_a.get("char_end") or 0)
                            if ci_a.get("citation_mode") == "implicit_allusion":
                                c_key = f"{ci_a.get('sefaria_ref') or ''}|{sa_a.get('exact_text') or ''}"
                                if ci_a.get("extra_anchors") or c_key in seen_concepts:
                                    msg_cdup = f"Duplicate or multi-anchor concept citation {ci_a.get('citation_id')} in seg {sidx}"
                                    if args.strict_editorial:
                                        errs.add(f"maamar({mid}).seg[{sidx}].concept_dedup", msg_cdup)
                                    else:
                                        editorial_warnings.append(f"maamar({mid}).seg[{sidx}]: {msg_cdup}")
                                seen_concepts.add(c_key)
                            for ci_b in seg_c_list[ci_idx + 1 :]:
                                sa_b = ci_b.get("source_anchor") or {}
                                b_cs, b_ce = int(sa_b.get("char_start") or 0), int(sa_b.get("char_end") or 0)
                                if (a_cs < b_cs < a_ce < b_ce) or (b_cs < a_cs < b_ce < a_ce):
                                    msg_ov = (
                                        f"Partial crossing overlap between {ci_a.get('citation_id')} [{a_cs}:{a_ce}] "
                                        f"and {ci_b.get('citation_id')} [{b_cs}:{b_ce}]"
                                    )
                                    if args.strict_editorial:
                                        errs.add(f"maamar({mid}).seg[{sidx}].laminar_span", msg_ov)
                                    else:
                                        editorial_warnings.append(f"maamar({mid}).seg[{sidx}]: {msg_ov}")

                    kush_by_id = {k["kushya_id"]: k for k in maamar["mavo"]["kushyos"] if k.get("kushya_id")}
                    for k_obj in maamar["mavo"]["kushyos"]:
                        kid = k_obj["kushya_id"]
                        for r_sidx in k_obj.get("resolved_in_segs") or []:
                            r_seg = segs_by_idx.get(r_sidx)
                            if r_seg is not None and kid not in (r_seg.get("resolves_kushya_ids") or []):
                                errs.add(
                                    f"maamar({mid}).seg[{r_sidx}]",
                                    f"mavo.kushyos[{kid}] declares resolved_in_segs={k_obj.get('resolved_in_segs')}, "
                                    f"but segment resolves_kushya_ids={r_seg.get('resolves_kushya_ids') or []}",
                                )
                    for seg_obj in maamar["segments"]:
                        s_i = seg_obj["seg_index"]
                        for kid in seg_obj.get("resolves_kushya_ids") or []:
                            k_obj = kush_by_id.get(kid)
                            if k_obj is not None and s_i not in (k_obj.get("resolved_in_segs") or []):
                                errs.add(
                                    f"maamar({mid}).mavo.kushyos[{kid}]",
                                    f"seg[{s_i}] declares resolves_kushya_ids={seg_obj.get('resolves_kushya_ids')}, "
                                    f"but kushya resolved_in_segs={k_obj.get('resolved_in_segs') or []}",
                                )

                    seen_norm_seg_refs: set[tuple[int, str]] = set()
                    for cit in maamar["citations"]:
                        cid = cit["citation_id"]
                        if cid in all_citations_by_id:
                            errs.add(f"maamar({mid}).cit({cid})", f"Duplicate citation_id '{cid}'")
                        all_citations_by_id[cid] = (mid, cit)
                        norm_ref_k = (int(cit["seg_index"]), re.sub(r"\s+(\d+)$", r":\1", cit["sefaria_ref"].strip()))
                        if norm_ref_k in seen_norm_seg_refs:
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"Duplicate normalized ref {norm_ref_k[1]!r} in seg {norm_ref_k[0]}",
                            )
                        seen_norm_seg_refs.add(norm_ref_k)
                        gv_note = (cit.get("diyuk_check") or {}).get("girsa_variant_note_he") or ""
                        if gv_note and AUTO_BOILERPLATE_GIRSA_RE.match(gv_note):
                            errs.add(
                                f"maamar({mid}).cit({cid})", "Auto-generated boilerplate girsa_variant_note_he present"
                            )
                        if uss.is_placeholder_excerpt(cit.get("canonical_excerpt_he")):
                            errs.add(f"maamar({mid}).cit({cid})", "Forbidden placeholder text in canonical_excerpt_he")
                        if uss.is_forbidden_url(cit.get("sefaria_url")):
                            errs.add(
                                f"maamar({mid}).cit({cid})", f"Forbidden generic Sefaria URL '{cit.get('sefaria_url')}'"
                            )
                        if re.search(r"#\d+$", cit.get("display_ref_he") or ""):
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"Raw Otzaria chunk ID leaked into display_ref_he '{cit['display_ref_he']}'",
                            )
                        if re.search(r"\(קטע\s+[^)]+\)", cit.get("display_ref_he") or ""):
                            msg_chunk = (
                                f"Raw chunk label '(קטע ...)' leaked into display_ref_he '{cit['display_ref_he']}'"
                            )
                            if args.strict_editorial:
                                errs.add(f"maamar({mid}).cit({cid})", msg_chunk)
                            else:
                                editorial_warnings.append(f"maamar({mid}).cit({cid}): {msg_chunk}")
                        if (
                            cit.get("category") == "bavli"
                            and hrr.normalize_bavli_amud_ref(cit["sefaria_ref"]) != cit["sefaria_ref"].strip()
                        ):
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"1-indexed Bavli amud ref '{cit['sefaria_ref']}' must use canonical <daf>[ab] notation",
                            )
                        if (cit.get("verification") or {}).get("status") == "verified_girsa_variant" and cit.get(
                            "citation_mode"
                        ) in ("paraphrase", "implicit_allusion"):
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"verified_girsa_variant disallowed on citation_mode={cit.get('citation_mode')!r}",
                            )
                        acc_scores = (cit.get("verification") or {}).get("accuracy_scores")
                        if not isinstance(acc_scores, dict) or not acc_scores:
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                "Citation missing verification.accuracy_scores",
                            )
                        elif "POST_1926_ANACHRONISM" in (acc_scores.get("action_flags") or []):
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"Forbidden POST_1926_ANACHRONISM citation '{cit['sefaria_ref']}'",
                            )

                        is_unavail = (
                            cit.get("source_text_available") is False
                            or cit["verification"]["status"] == "unconfirmed_marked_circle"
                            or cit.get("source_provider") == "unavailable"
                        )
                        if is_unavail:
                            if cit.get("source_text_available") is not False:
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    "Unavailable citation must set source_text_available=false",
                                )
                            if cit.get("source_provider") != "unavailable":
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    "Unavailable citation must set source_provider='unavailable'",
                                )
                            if (cit.get("canonical_excerpt_he") or "") != "":
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    "Unavailable citation must leave canonical_excerpt_he empty",
                                )
                            if (cit.get("sefaria_url") or "") != "":
                                errs.add(
                                    f"maamar({mid}).cit({cid})", "Unavailable citation must leave sefaria_url empty"
                                )
                            if "quote_spans" in cit:
                                errs.add(f"maamar({mid}).cit({cid})", "Unavailable citation must not carry quote_spans")
                            if "diyuk_span" in (cit.get("diyuk_check") or {}):
                                errs.add(f"maamar({mid}).cit({cid})", "Unavailable citation must not carry diyuk_span")
                            for a_i, ea in enumerate(cit.get("extra_anchors") or [], 1):
                                if "quote_spans" in ea:
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"Unavailable citation extra_anchors[{a_i}] must not carry quote_spans",
                                    )
                            uid = cit.get("unresolved_source_id") or ""
                            if not uid:
                                errs.add(
                                    f"maamar({mid}).cit({cid})", "Unavailable citation missing unresolved_source_id"
                                )
                            elif uid not in unresolved_by_id:
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"unresolved_source_id '{uid}' missing from unresolved_sources.json",
                                )
                            else:
                                expected_unresolved_ids.add(uid)
                                u_ent = unresolved_by_id[uid]
                                if (
                                    u_ent["citation_id"] != cid
                                    or u_ent["maamar_id"] != mid
                                    or u_ent["seg_index"] != cit["seg_index"]
                                    or u_ent["source_anchor"] != cit["source_anchor"]
                                ):
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"Unresolved entry '{uid}' metadata mismatch with citation",
                                    )
                        else:
                            if not (cit.get("canonical_excerpt_he") or "").strip():
                                errs.add(
                                    f"maamar({mid}).cit({cid})", "Available citation has empty canonical_excerpt_he"
                                )
                            if "unresolved_source_id" in cit:
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    "Available citation must not carry unresolved_source_id",
                                )
                            prov = cit.get("source_provider", "sefaria")
                            if prov == "sefaria" and not (cit.get("sefaria_url") or "").startswith(
                                "https://www.sefaria.org/"
                            ):
                                errs.add(f"maamar({mid}).cit({cid})", "Sefaria citation missing valid sefaria_url")
                            if prov != "sefaria" and not (cit.get("source_url") or cit.get("sefaria_url")):
                                errs.add(
                                    f"maamar({mid}).cit({cid})", f"Non-Sefaria citation ({prov}) missing source_url"
                                )
                            if not (cit.get("source_license") or "").strip():
                                errs.add(
                                    f"maamar({mid}).cit({cid})", "Available citation missing non-empty source_license"
                                )
                            if "quote_spans" in cit:
                                _validate_excerpt_spans(
                                    cit["quote_spans"],
                                    cit.get("canonical_excerpt_he") or "",
                                    f"maamar({mid}).cit({cid})",
                                    "quote_spans",
                                    errs,
                                )
                            dc_span = (cit.get("diyuk_check") or {}).get("diyuk_span")
                            if dc_span is not None:
                                _validate_excerpt_spans(
                                    [dc_span],
                                    cit.get("canonical_excerpt_he") or "",
                                    f"maamar({mid}).cit({cid})",
                                    "diyuk_check.diyuk_span",
                                    errs,
                                )
                                if isinstance(dc_span, list) and len(dc_span) == 2:
                                    ds_v, de_v = int(dc_span[0]), int(dc_span[1])
                                    for qs_pair in cit.get("quote_spans") or []:
                                        if isinstance(qs_pair, list) and len(qs_pair) == 2:
                                            qs_v, qe_v = int(qs_pair[0]), int(qs_pair[1])
                                            if (qs_v < ds_v < qe_v < de_v) or (ds_v < qs_v < de_v < qe_v):
                                                errs.add(
                                                    f"maamar({mid}).cit({cid})",
                                                    f"Crossing overlap between quote_spans [{qs_v}:{qe_v}] and diyuk_span [{ds_v}:{de_v}]",
                                                )
                            for ea_i, ea_item in enumerate(cit.get("extra_anchors") or [], 1):
                                if "quote_spans" in ea_item:
                                    _validate_excerpt_spans(
                                        ea_item["quote_spans"],
                                        ea_item.get("excerpt_he") or cit.get("canonical_excerpt_he") or "",
                                        f"maamar({mid}).cit({cid})",
                                        f"extra_anchors[{ea_i}].quote_spans",
                                        errs,
                                    )

                        cit_err = hrr.validate_display_ref_completeness(cit["sefaria_ref"], cit["display_ref_he"])
                        if cit_err:
                            errs.add(f"maamar({mid}).cit({cid})", cit_err)
                        if "Rabbah" in cit["sefaria_ref"] and cit["category"] == "tanach":
                            errs.add(
                                f"maamar({mid}).cit({cid})",
                                f"Midrash '{cit['sefaria_ref']}' misclassified as category='tanach'",
                            )
                        seg = segs_by_idx.get(cit["seg_index"])
                        if not seg:
                            errs.add(f"maamar({mid}).cit({cid})", "Invalid seg_index")
                            continue
                        anc = cit["source_anchor"]
                        all_anchors = [anc] + list(cit.get("extra_anchors") or [])
                        seg_subs = (seg.get("editorial") or {}).get("sub_segments", [])
                        sorted_anchors = sorted(all_anchors, key=lambda a: (a["char_start"], a["char_end"]))
                        prev_end = -1
                        for a_idx, cur_anc in enumerate(sorted_anchors):
                            cs_a, ce_a = cur_anc["char_start"], cur_anc["char_end"]
                            if cur_anc.get("excerpt_he"):
                                total_extra_excerpts += 1
                                if uss.is_placeholder_excerpt(cur_anc["excerpt_he"]):
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"Forbidden placeholder in Anchor[{a_idx}].excerpt_he",
                                    )
                            if cs_a < 0 or ce_a <= cs_a or ce_a > len(seg["source_raw"]):
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Anchor[{a_idx}] [{cs_a}:{ce_a}] out of bounds for len {len(seg['source_raw'])}",
                                )
                                continue
                            sliced = seg["source_raw"][cs_a:ce_a]
                            if sliced != cur_anc["exact_text"]:
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Anchor[{a_idx}] [{cs_a}:{ce_a}]='{sliced}' != '{cur_anc['exact_text']}'",
                                )
                            # Reject mid-word Hebrew slicing (e.g. 'תבעל' inside 'שתבעל')
                            if (
                                cs_a > 0
                                and re.match(r"[\u05D0-\u05EA]", seg["source_raw"][cs_a - 1])
                                and sliced
                                and re.match(r"[\u05D0-\u05EA]", sliced[0])
                            ) or (
                                ce_a < len(seg["source_raw"])
                                and re.match(r"[\u05D0-\u05EA]", seg["source_raw"][ce_a])
                                and sliced
                                and re.match(r"[\u05D0-\u05EA]", sliced[-1])
                            ):
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Anchor[{a_idx}] [{cs_a}:{ce_a}] slices mid-word in '{sliced}'",
                                )
                            if cs_a < prev_end:
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Overlapping anchors inside extra_anchors at [{cs_a}:{ce_a}]",
                                )
                            prev_end = max(prev_end, ce_a)
                            if seg_subs and not any(
                                sb["raw_start"] <= cs_a and ce_a <= sb["raw_end"] for sb in seg_subs
                            ):
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Citation anchor [{cs_a}:{ce_a}] crosses sub_segment boundary!",
                                )
                        for chain_field in ("cited_via", "chain_children"):
                            for c_node in cit.get(chain_field) or []:
                                n_avail = bool(c_node.get("source_text_available", True))
                                n_prov = c_node.get("source_provider")
                                if not n_avail and n_prov not in (None, "unavailable"):
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"{chain_field} unavailable node has provider '{n_prov}'",
                                    )
                                if n_avail and n_prov == "unavailable":
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"{chain_field} available node cannot have provider 'unavailable'",
                                    )
                        aid = cit["verification"]["audit_id"]
                        if aid not in audits_by_id:
                            errs.add(f"maamar({mid}).cit({cid})", f"Missing audit record '{aid}'")
                        else:
                            verdict = audits_by_id[aid]["verdict"]
                            if cit["verification"]["status"] == "unconfirmed_marked_circle":
                                if verdict != "marked_unconfirmed":
                                    errs.add(f"maamar({mid}).cit({cid})", f"Unconfirmed citation has verdict {verdict}")
                            elif not verdict.startswith("accepted"):
                                errs.add(f"maamar({mid}).cit({cid})", f"Audit '{aid}' not accepted ({verdict})")
                            elif (
                                not audits_by_id[aid]
                                .get("context_isolation_guarantee", {})
                                .get("target_text_fetched_from_local_db")
                            ):
                                errs.add(
                                    f"maamar({mid}).cit({cid})",
                                    f"Accepted audit '{aid}' has target_text_fetched_from_local_db=false",
                                )
                        lattice_issues = check_status_lattice(cit, audits_by_id)
                        allowed_lat = status_lattice_baseline.get(f"{mid}::{cid}")
                        for l_msg in lattice_issues:
                            if args.strict_status_lattice or (
                                enforce_lattice_ratchet and (allowed_lat is None or l_msg not in allowed_lat)
                            ):
                                errs.add(f"maamar({mid}).cit({cid}).status_lattice", l_msg)
                            else:
                                lattice_warnings.append(f"maamar({mid}).cit({cid}): {l_msg}")

                    # Validate inline author self_refs
                    sr_prev_by_seg: dict[int, int] = {}
                    for sr in maamar.get("self_refs") or []:
                        total_self_refs += 1
                        srid = sr["self_ref_id"]
                        sri = sr["seg_index"]
                        seg = segs_by_idx.get(sri)
                        if not seg:
                            errs.add(f"maamar({mid}).self_ref({srid})", f"Invalid seg_index {sri}")
                            continue
                        anc = sr["source_anchor"]
                        cs_s, ce_s = anc["char_start"], anc["char_end"]
                        if cs_s < sr_prev_by_seg.get(sri, 0):
                            errs.add(
                                f"maamar({mid}).self_ref({srid})",
                                f"Overlapping self_ref span [{cs_s}:{ce_s}] in seg {sri}",
                            )
                        sr_prev_by_seg[sri] = max(sr_prev_by_seg.get(sri, 0), ce_s)
                        sliced_sr = seg["source_raw"][cs_s:ce_s]
                        if sliced_sr != anc["exact_text"]:
                            errs.add(
                                f"maamar({mid}).self_ref({srid})",
                                f"Self-ref anchor [{cs_s}:{ce_s}]='{sliced_sr}' != '{anc['exact_text']}'",
                            )
                        seg_subs = (seg.get("editorial") or {}).get("sub_segments", [])
                        if seg_subs and not any(sb["raw_start"] <= cs_s and ce_s <= sb["raw_end"] for sb in seg_subs):
                            errs.add(
                                f"maamar({mid}).self_ref({srid})",
                                f"Self-ref anchor [{cs_s}:{ce_s}] crosses sub_segment boundary",
                            )
                        if sr.get("target_maamar_id"):
                            total_delayed_target_mids.append((mid, srid, sr["target_maamar_id"]))
                        sr_unit_ref = (sr.get("target_unit_ref") or "").strip()
                        sr_disp = (sr.get("display_ref_he") or "").strip()
                        if (
                            sr_unit_ref
                            and sr_disp
                            and sr.get("cue_kind") != "same_maamar"
                            and not sr_disp.startswith("לעיל במאמר זה")
                        ):
                            sr_err = hrr.validate_display_ref_completeness(sr_unit_ref, sr_disp)
                            if sr_err:
                                errs.add(f"maamar({mid}).self_ref({srid})", sr_err)

                    shard_cit_ids = {c["citation_id"] for c in maamar["citations"]}
                    for cit in maamar["citations"]:
                        cid = cit["citation_id"]
                        for chain_field in ("cited_via", "chain_children"):
                            for c_node in cit.get(chain_field) or []:
                                target_cid = c_node.get("citation_id")
                                if target_cid and target_cid not in shard_cit_ids:
                                    errs.add(
                                        f"maamar({mid}).cit({cid})",
                                        f"{chain_field} references missing citation_id '{target_cid}'",
                                    )

                    maamar_yr_num = int((maamar.get("year") or {}).get("numeric") or 0)
                    maamar_year_ce = (maamar_yr_num - 3760) if maamar_yr_num > 4000 else None
                    for par in maamar["parallels"]:
                        pid = par["parallel_id"]
                        if pid in all_parallels_by_id:
                            errs.add(f"maamar({mid}).par({pid})", f"Duplicate parallel_id '{pid}'")
                        all_parallels_by_id[pid] = (mid, par)
                        tier = par.get("tier")
                        if tier not in ("iyun", "ayen_od"):
                            errs.add(f"maamar({mid}).par({pid})", f"Invalid or missing parallel tier {tier!r}")
                        if not par["footnote_he"].strip():
                            errs.add(f"maamar({mid}).par({pid})", "Blank footnote_he")
                        if tier == "iyun" and not (par.get("guiding_question_he") or "").strip():
                            errs.add(f"maamar({mid}).par({pid})", "Tier 1 (iyun) parallel missing guiding_question_he")
                        if tier == "ayen_od" and not (par.get("one_line_note_he") or "").strip():
                            errs.add(f"maamar({mid}).par({pid})", "Tier 2 (ayen_od) parallel missing one_line_note_he")
                        bs = par.get("verification", {}).get("blind_scores", {})
                        cd_sc = bs.get("conceptual_depth", 0)
                        tot_sc = bs.get("total", 0)
                        if tier == "iyun" and (cd_sc < 3 or tot_sc < 7):
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                f"Tier 1 scores ({cd_sc}/5, {tot_sc}/10) below >=3 & >=7 gate",
                            )
                        elif tier == "ayen_od" and (cd_sc < 2 or tot_sc < 6):
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                f"Tier 2 scores ({cd_sc}/5, {tot_sc}/10) below >=2 & >=6 gate",
                            )
                        p_prov = par.get("source_provider", "sefaria")
                        if p_prov == "sefaria" and not (par.get("sefaria_url") or "").startswith(
                            "https://www.sefaria.org/"
                        ):
                            errs.add(f"maamar({mid}).par({pid})", "Sefaria parallel missing valid sefaria_url")
                        if p_prov != "sefaria" and not (par.get("source_url") or "").startswith(
                            ("http://", "https://")
                        ):
                            errs.add(
                                f"maamar({mid}).par({pid})", f"External parallel ({p_prov}) missing valid source_url"
                            )
                        if not (par.get("source_license") or "").strip():
                            errs.add(f"maamar({mid}).par({pid})", "Parallel footnote missing non-empty source_license")
                        par_err = hrr.validate_display_ref_completeness(par["sefaria_ref"], par["display_ref_he"])
                        if par_err:
                            errs.add(f"maamar({mid}).par({pid})", par_err)
                        if re.search(r"#\d+$", par.get("display_ref_he") or ""):
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                f"Raw Otzaria chunk ID leaked into display_ref_he '{par['display_ref_he']}'",
                            )
                        if re.search(r"\(קטע\s+[^)]+\)", par.get("display_ref_he") or ""):
                            msg_pchunk = (
                                f"Raw chunk label '(קטע ...)' leaked into parallel display_ref_he "
                                f"'{par['display_ref_he']}'"
                            )
                            if args.strict_editorial:
                                errs.add(f"maamar({mid}).par({pid})", msg_pchunk)
                            else:
                                editorial_warnings.append(f"maamar({mid}).par({pid}): {msg_pchunk}")
                        if "Volume II" in par["sefaria_ref"] and "חלק א׳" in par["display_ref_he"]:
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                f"Volume II mislabeled as חלק א׳ in '{par['display_ref_he']}'",
                            )
                        p_sref = par.get("sefaria_ref") or ""
                        p_src_tbl = (
                            "shem_mishmuel_corpus"
                            if p_sref.startswith("Shem MiShmuel")
                            else ("segments" if p_prov == "sefaria" else "external_segments")
                        )
                        w_ent_gate = works_reg.lookup_any(p_src_tbl, p_sref)
                        is_segregated_downstream = (
                            par.get("stratum") == "downstream_reception"
                            and (par.get("target_work") or {}).get("reliability") == "downstream_reception"
                            and par.get("relationship_type") != "lineage_root"
                            and (w_ent_gate is None or w_ent_gate.license_class != "copyrighted")
                        )
                        if works_reg.is_circular(p_sref, source_table=p_src_tbl) or (
                            not is_segregated_downstream
                            and works_reg.is_post_1926_or_copyrighted(p_sref, source_table=p_src_tbl)
                        ):
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                f"Disallowed circular or post-1926/copyrighted source '{p_sref}'",
                            )
                        target_words = [w for w in (par.get("target_excerpt_he") or "").split() if w]
                        if len(target_words) < 3:
                            errs.add(
                                f"maamar({mid}).par({pid})",
                                "Link-only parallel rejected: target_excerpt_he has fewer than 3 words",
                            )
                        w_ent = works_reg.lookup_any(p_src_tbl, p_sref)
                        if par.get("relationship_type") == "lineage_root":
                            par_rel_field = (par.get("target_work") or {}).get("reliability")
                            if par_rel_field == "oral_tradition" or (
                                w_ent is not None and w_ent.reliability == "oral_tradition"
                            ):
                                errs.add(
                                    f"maamar({mid}).par({pid})",
                                    "Oral anthology source cannot hold lineage_root relationship",
                                )
                            if (
                                w_ent is not None
                                and w_ent.author_death_year is not None
                                and maamar_year_ce is not None
                                and w_ent.author_death_year >= maamar_year_ce
                            ):
                                errs.add(
                                    f"maamar({mid}).par({pid})",
                                    f"Chronology violation on lineage_root: author_death_year={w_ent.author_death_year} >= maamar_year_ce={maamar_year_ce}",
                                )
                        seg = segs_by_idx.get(par["seg_index"])
                        if not seg:
                            errs.add(f"maamar({mid}).par({pid})", "Invalid seg_index")
                            continue
                        aid = par["verification"]["audit_id"]
                        if aid not in audits_by_id:
                            errs.add(f"maamar({mid}).par({pid})", f"Missing audit record '{aid}'")
                        elif audits_by_id[aid]["verdict"] != "accepted":
                            errs.add(f"maamar({mid}).par({pid})", f"Audit '{aid}' not accepted")

                    if shard_voc_tokens >= 20 and (shard_pointed_tokens / shard_voc_tokens) < 0.97:
                        errs.add(
                            f"maamar({mid}).nikud",
                            f"Vocalization ratio {shard_pointed_tokens}/{shard_voc_tokens} ({shard_pointed_tokens / shard_voc_tokens:.2%}) < 97.0%",
                        )
                    for crf_shard_err in check_structural_crf_distribution_health({mid: maamar}):
                        errs.add("structural_crf", crf_shard_err)
                    for _seg_crf in maamar.get("segments") or ():
                        if isinstance(_seg_crf, dict):
                            for _mv_crf in _seg_crf.get("blueprint_moves") or ():
                                if isinstance(_mv_crf, dict) and _mv_crf.get("stage"):
                                    crf_role_counts[str(_mv_crf["stage"])] += 1

                    # Replace full shard dict with lightweight metadata needed by downstream index/graph checks.
                    maamarim_by_id[mid] = {
                        "maamar_id": mid,
                        "section_id": str(maamar.get("section_id") or ""),
                        "year": maamar.get("year") or {},
                        "segment_count": len(maamar.get("segments") or []),
                        "discourse_kushya_count": sum(
                            1
                            for k in ((maamar.get("mavo") or {}).get("kushyos") or [])
                            if str(k.get("question_he") or "").strip() and str(k.get("kushya_id") or "").strip()
                        ),
                        "parallel_iyun_count": sum(
                            1
                            for p in (maamar.get("parallels") or [])
                            if str(p.get("guiding_question_he") or "").strip()
                            and str(p.get("parallel_id") or "").strip()
                        ),
                    }

    # Validate chronological_years and special_occasions_index foreign keys
    for cy in toc.get("chronological_years", []):
        for mid in cy["maamar_ids"]:
            if mid not in maamarim_by_id:
                errs.add(f"toc.chronological_years({cy['year_he']})", f"Unknown maamar_id '{mid}'")
    for bucket in toc.get("special_occasions_index", []):
        for mid in bucket["maamar_ids"]:
            if mid not in maamarim_by_id:
                errs.add(f"toc.special_occasions({bucket['bucket_id']})", f"Unknown maamar_id '{mid}'")

    # Validate Reverse Source Index ordering & completeness
    indexed_refs: set[str] = set()
    prev_corpus_order = 0
    for corp in sources.get("corpora", []):
        if corp["order"] <= prev_corpus_order:
            errs.add(f"sources.{corp['corpus_id']}", "Corpora not in strictly ascending order")
        if hrr.ASCII_ALPHA_RE.search(corp["title_he"]) or hrr.DOUBLE_SPACE_RE.search(corp["title_he"]):
            errs.add(f"sources.{corp['corpus_id']}", f"Invalid Hebrew corpus title_he '{corp['title_he']}'")
        prev_corpus_order = corp["order"]
        if corp["corpus_id"] == "tanach":
            tanach_loci_total = sum(len(b.get("loci", [])) for b in corp["books"])
            if tanach_loci_total >= 50 and len(corp["books"]) < 10:
                errs.add(
                    "sources.tanach",
                    f"Tanach books collapsed to {len(corp['books'])} book(s) across {tanach_loci_total} loci",
                )
        prev_book_order = 0
        for bk in corp["books"]:
            bslug = str(bk.get("book_slug") or "")
            if bslug.lower() in ("none", "null", "") or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", bslug):
                errs.add(f"sources.{bslug or 'empty'}", f"Invalid book_slug '{bslug}'")
            if bk["canonical_order"] <= prev_book_order:
                errs.add(f"sources.{bk['book_slug']}", "Books not in strictly ascending canonical_order")
            if (
                hrr.ASCII_ALPHA_RE.search(bk["title_he"])
                or hrr.DOUBLE_SPACE_RE.search(bk["title_he"])
                or "[" in bk["title_he"]
                or "]" in bk["title_he"]
            ):
                errs.add(f"sources.{bk['book_slug']}", f"Invalid Hebrew book title_he '{bk['title_he']}'")
            prev_book_order = bk["canonical_order"]
            prev_sort_key = ""
            seen_canon_loci: set[str] = set()
            for loc in bk["loci"]:
                canon_sref = hrr.canonicalize_locus_ref(loc["sefaria_ref"])
                if canon_sref in seen_canon_loci:
                    errs.add(f"sources.{loc['sefaria_ref']}", f"Duplicate spelling-variant locus '{canon_sref}'")
                seen_canon_loci.add(canon_sref)
                if loc["sort_key"] < prev_sort_key:
                    errs.add(f"sources.{loc['sefaria_ref']}", "Loci not sorted by sort_key")
                loc_err = hrr.validate_display_ref_completeness(loc["sefaria_ref"], loc["display_ref_he"])
                if loc_err:
                    errs.add(f"sources.{loc['sefaria_ref']}", loc_err)
                prev_sort_key = loc["sort_key"]
                for app in loc["appearances"]:
                    indexed_refs.add(app["ref_id"])
                    if app["maamar_id"] not in maamarim_by_id:
                        errs.add(f"sources.{loc['sefaria_ref']}", f"Unknown maamar_id {app['maamar_id']}")

    for cid, (_, cit) in all_citations_by_id.items():
        cit_unavail = (
            cit.get("source_text_available") is False
            or cit["verification"]["status"] == "unconfirmed_marked_circle"
            or cit.get("source_provider") == "unavailable"
        )
        if not cit_unavail and cid not in indexed_refs:
            errs.add("sources.json", f"Citation '{cid}' missing from reverse source index")
    for pid, (mid, par) in all_parallels_by_id.items():
        t_mid = par.get("target_maamar_id")
        if t_mid and t_mid not in maamarim_by_id:
            errs.add(f"maamar({mid}).par({pid})", f"Unknown target_maamar_id '{t_mid}'")
        if pid not in indexed_refs:
            errs.add("sources.json", f"Parallel '{pid}' missing from reverse source index")

    orphan_unres = sorted(set(unresolved_by_id) - expected_unresolved_ids)
    if orphan_unres:
        errs.add(
            "unresolved_sources.json",
            f"Orphan unresolved_sources entries not referenced by any shard: {orphan_unres[:10]}",
        )
    if unresolved_doc.get("summary", {}).get("total_unresolved_citations") != len(unresolved_doc.get("entries", [])):
        errs.add("unresolved_sources.json", "summary.total_unresolved_citations does not match len(entries)")

    for top in topics.get("topics", []):
        for occ in top["occurrences"]:
            if occ["maamar_id"] not in maamarim_by_id:
                errs.add(f"topics.{top['topic_id']}", f"Unknown maamar_id {occ['maamar_id']}")
            if occ["audit_id"] not in audits_by_id:
                errs.add(f"topics.{top['topic_id']}", f"Missing audit_id {occ['audit_id']}")

    from smlib.theme_generalizer import AUTO_THEME_SLUG_RE

    for crf_err in check_crf_role_collapse(crf_role_counts):
        errs.add("structural_crf", crf_err)

    enforce_sem_slugs = tuple(int(x) for x in str(themes.get("schema_version") or "1.0.0").split(".")[:2]) >= (1, 1)
    theme_ids_set = {str(t.get("theme_id") or "") for t in themes.get("themes", [])}
    for thm in themes.get("themes", []):
        tid_v = str(thm["theme_id"])
        if enforce_sem_slugs and AUTO_THEME_SLUG_RE.match(tid_v):
            errs.add(f"themes.{tid_v}", f"Forbidden auto-theme numeric slug '{tid_v}' in schema >= 1.1.0")
        for cw_id in thm.get("contrasts_with") or []:
            if cw_id not in theme_ids_set or cw_id == tid_v:
                errs.add(f"themes.{tid_v}", f"Invalid contrasts_with theme_id '{cw_id}'")
        if thm["verification"]["audit_id"] not in audits_by_id:
            errs.add(f"themes.{tid_v}", "Missing theme audit_id")
        for step in thm["study_pathway"]:
            if step["maamar_id"] not in maamarim_by_id:
                errs.add(f"themes.{tid_v}", f"maamar_id '{step['maamar_id']}' missing")

    if graph_doc is not None:
        validate_graph_integrity(graph_doc, maamarim_by_id, all_citations_by_id, all_parallels_by_id, errs)

    # Validate sharded Phase 1 indexes (sources_manifest + sources/*, kushya_index, graph_topology + graph_details/*, concordance_terms)
    validate_sharded_indexes(
        manifest=manifest,
        schemas=schemas,
        sources_doc=sources,
        maamarim_by_id=maamarim_by_id,
        errs=errs,
        root_dir=ROOT,
        data_dir=DATA_DIR,
    )

    # Collective motif Option C parity & cross-year consistency validation
    shard_motif_cits: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for cid, (mid, cit) in all_citations_by_id.items():
        m_id = str(cit.get("motif_id") or "").strip()
        if m_id:
            shard_motif_cits.setdefault(m_id, []).append((mid, cit))
        for cw_i, cw in enumerate(cit.get("collective_witnesses") or [], 1):
            if cw.get("sefaria_ref") == cit.get("sefaria_ref"):
                errs.add(
                    f"maamar({mid}).cit({cid})",
                    f"collective_witnesses[{cw_i}] duplicates primary sefaria_ref {cw.get('sefaria_ref')!r}",
                )

    for m_id, entries in sorted(shard_motif_cits.items()):
        sig_set = {
            (
                str(c.get("sefaria_ref") or ""),
                tuple(sorted(str(w.get("sefaria_ref") or "") for w in (c.get("collective_witnesses") or []))),
            )
            for _, c in entries
        }
        if len(sig_set) > 1:
            errs.add(
                f"collective_motif({m_id})",
                f"Cross-year inconsistency across {len(entries)} citations sharing motif_id: {sorted(sig_set)[:3]}",
            )

    if collective_motifs_doc is not None:
        cm_by_id = {m["motif_id"]: m for m in collective_motifs_doc.get("motifs", []) if isinstance(m, dict)}
        missing_cm = sorted(set(shard_motif_cits) - set(cm_by_id))
        extra_cm = sorted(set(cm_by_id) - set(shard_motif_cits))
        if missing_cm:
            errs.add("collective_motifs.json", f"Motif(s) in shards missing from index: {missing_cm[:5]}")
        if extra_cm:
            errs.add("collective_motifs.json", f"Orphan motif(s) in index not in any shard: {extra_cm[:5]}")
        for m_id, m_ent in cm_by_id.items():
            for wi, w in enumerate(m_ent.get("witnesses") or [], 1):
                ex_he = str(w.get("canonical_excerpt_he") or "")
                for sp_i, sp in enumerate(w.get("quote_spans") or [], 1):
                    if len(sp) != 2 or not (0 <= sp[0] < sp[1] <= len(ex_he)):
                        errs.add(
                            f"collective_motifs({m_id}).witness[{wi}]",
                            f"Out-of-bounds quote_spans[{sp_i}]={sp} for len={len(ex_he)}",
                        )
            occ_keys = {(o["maamar_id"], o["citation_id"]) for o in m_ent.get("occurrences", [])}
            exp_occ_keys = {(mid, c["citation_id"]) for mid, c in shard_motif_cits.get(m_id, [])}
            if occ_keys != exp_occ_keys:
                errs.add(
                    f"collective_motifs({m_id})",
                    f"occurrences parity mismatch: index={len(occ_keys)} vs shards={len(exp_occ_keys)}",
                )
    elif shard_motif_cits:
        errs.add(
            "collective_motifs.json",
            "Shards contain motif_id citations but data/indexes/collective_motifs.json is missing",
        )

    for mid, srid, t_mid in total_delayed_target_mids:
        if t_mid not in maamarim_by_id:
            errs.add(f"maamar({mid}).self_ref({srid})", f"Unknown target_maamar_id '{t_mid}'")

    maamarim_dir = DATA_DIR / "maamarim"
    if maamarim_dir.exists():
        for sp in sorted(maamarim_dir.rglob("*.json")):
            if sp.resolve() not in expected_shard_paths:
                errs.add("data.maamarim", f"Orphan shard not referenced in ToC: {sp.relative_to(ROOT).as_posix()}")

    ver_sum = manifest.get("verification_summary") or {}
    actual_tier1 = sum(1 for _, p in all_parallels_by_id.values() if p.get("tier") == "iyun")
    actual_tier2 = sum(1 for _, p in all_parallels_by_id.values() if p.get("tier") == "ayen_od")
    summary_checks = [
        ("total_sections", total_sections_count),
        ("total_maamarim", len(maamarim_by_id)),
        ("total_segments", total_segments_count),
        ("parallels_verified_blind_agent", len(all_parallels_by_id)),
        ("parallels_tier1_iyun", actual_tier1),
        ("parallels_tier2_ayen_od", actual_tier2),
        ("themes_verified_blind_agent", len(themes_by_id)),
    ]
    for sum_k, actual_v in summary_checks:
        if sum_k in ver_sum and ver_sum[sum_k] != actual_v:
            errs.add("manifest.verification_summary", f"{sum_k}={ver_sum[sum_k]} != actual {actual_v}")

    if corpus_voc_tokens > 0 and (corpus_pointed_tokens / corpus_voc_tokens) < 0.97:
        errs.add(
            "corpus.nikud",
            f"Corpus vocalization ratio {corpus_pointed_tokens}/{corpus_voc_tokens} ({corpus_pointed_tokens / corpus_voc_tokens:.2%}) < 97.0%",
        )

    from smlib.scale_budgets import (
        evaluate_scale_budgets,
        format_exceeded_budget_error,
        format_warn_budget_notice,
    )

    scale_report = evaluate_scale_budgets(repo_root=ROOT, include_build_outputs=True)
    for b_chunk in scale_report.bundled_corpus_chunks_in_dist_assets:
        errs.add(
            "scale_budget(dist_assets_corpus_json)",
            f"Corpus JSON payload bundled into Rollup JS chunk dist/assets/{b_chunk}; "
            "remove import.meta.glob('/data/...') and serve static JSON from dist/data/.",
        )
    eps_map = manifest.get("entrypoints") or {}
    declared_ep_paths = {str(v) for v in eps_map.values() if isinstance(v, str)}
    for ex_res in scale_report.exceeded:
        if ex_res.measured_value == 0:
            is_declared = ex_res.subject_path in declared_ep_paths or (
                ex_res.budget_id == "sources_category_shard_raw_ceiling" and "sources_shard_pattern" in eps_map
            )
            if not is_declared:
                continue
        errs.add(f"scale_budget({ex_res.budget_id})", format_exceeded_budget_error(ex_res))

    if errs.errors:
        print(f"VALIDATION FAILED ({len(errs.errors)} error(s)):")
        for e in errs.errors[:40]:
            print("  -", e)
        if len(errs.errors) > 40:
            print(f"  ... and {len(errs.errors) - 40} more errors.")
        return 1

    print("ALL CHECKS PASSED!")
    print(f"  Schemas validated:        {len(schemas)}")
    print(f"  Maamar shards validated:  {len(maamarim_by_id)}")
    print(f"  Citations verified:       {len(all_citations_by_id)}")
    print(f"  Chassidic parallels:      {len(all_parallels_by_id)}")
    print(f"  Reverse source entries:   {len(indexed_refs)}")
    print(f"  Audit records checked:    {len(audits_by_id)}")
    print(f"  Rashei Tevos verified:    {total_rt_entries}")
    print(f"  Marked print typos:       {total_typo_entries}")
    print(f"  Extra-anchor excerpts:    {total_extra_excerpts}")
    print(f"  Self-references verified: {total_self_refs}")
    print(
        f"  Vocalizable coverage:     {corpus_pointed_tokens}/{corpus_voc_tokens} ({corpus_pointed_tokens / max(1, corpus_voc_tokens):.2%})"
    )
    if editorial_warnings:
        print(f"  Editorial parity warns:   {len(editorial_warnings)} (pass --strict-editorial to fail)")
    if lattice_warnings:
        print(f"  Status lattice warns:     {len(lattice_warnings)} (pass --strict-status-lattice to fail)")
    if scale_report.warnings:
        print(f"  Scale budget warnings:    {len(scale_report.warnings)}")
        for w_res in scale_report.warnings:
            print(f"    - {format_warn_budget_notice(w_res)}")
    if args.report:
        import audit_corpus_health as ach

        rep = ach.run_corpus_health_audit(write=True)
        ach.print_health_summary(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
