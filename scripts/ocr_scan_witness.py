#!/usr/bin/env python3
"""
Second-Witness Diff, Raw OCR Choice-Lattice & Cropped-Line Visual Evidence (Strategy F).

Stdlib-only at import time (`smlib.hebrew_text`, `smlib.hebrew_norm`, `smlib.io`, `smlib.logging_utils`).
Optional PDF/image/OCR packages (`pypdf`, `pdfplumber`, `fitz`, `PIL`, `pypdfium2`, `tesseract` CLI)
are imported lazily inside helper functions with graceful fallbacks so offline stdlib `.venv`
environments and unit tests execute with zero extra dependencies.

Supported raw OCR formats:
  1. ALTO XML (v2/v3/v4, any XML namespace or unnamespaced `<Page>` / `<String>` / `<ALTERNATIVE>`).
  2. hOCR HTML (`ocrx_word` + `bbox` + `x_wconf`, optional `data-choices` / `ocrx_cinfo`) and
     Tesseract / LSTM JSON character choice lattices (`choices: [[{char, prob}, ...], ...]`).
  3. Google Cloud Vision `DOCUMENT_TEXT_DETECTION` JSON (`fullTextAnnotation` or `responses[]`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import difflib

from smlib.hebrew_norm import norm_quotes
from smlib.hebrew_text import HEBREW_LETTER_RE, clean_he, strip_diacritics
from smlib.io import atomic_replace_file
from smlib.logging_utils import get_logger

log = get_logger("ocr_scan_witness")

_PLAIN_HEB_RE = re.compile(r"^[\u05D0-\u05EA]+$")
_LEAD_TRIM = ".,;:!?()[]{}<>\"'״׳”’“‘-–—/"
_TRAIL_TRIM = '.,;:!?()[]{}<>"״”’“‘-–—/'

_HOCR_BBOX_RE = re.compile(r"\bbbox\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)")
_HOCR_WCONF_RE = re.compile(r"\bx_wconf\s+(\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class OcrCharChoice:
    """Single ranked character hypothesis from an OCR beam/lattice step."""

    char: str
    prob: float


@dataclass(frozen=True)
class OcrWordBox:
    """Normalized OCR word token with page coordinates, confidence, and optional character lattice."""

    text: str
    page_num: int
    bbox: tuple[int, int, int, int] | None = None
    word_conf: float | None = None
    char_choices: tuple[tuple[OcrCharChoice, ...], ...] = ()
    alternatives: tuple[str, ...] = ()


@dataclass(frozen=True)
class OcrWitnessConfig:
    """Thresholds controlling OCR choice-lattice scoring, witness alignment, and line cropping."""

    min_margin: float = 0.35
    min_alt_char_prob: float = 0.15
    low_word_conf: float = 0.80
    min_alt_freq_ratio: float = 5.0
    min_alt_sm_count: int = 10
    min_alt_classical_count: int = 200
    min_window_similarity: float = 0.72
    min_ocr_align_similarity: float = 0.65
    crop_pad_words: int = 5
    crop_pad_px: int = 24


DEFAULT_OCR_CONFIG = OcrWitnessConfig()


def _trim_word_span(raw: str, ws_s: int, ws_e: int) -> tuple[int, int, str]:
    s, e = ws_s, ws_e
    while s < e and raw[s] in _LEAD_TRIM:
        s += 1
    while e > s:
        ch = raw[e - 1]
        if ch in _TRAIL_TRIM:
            e -= 1
        elif ch in ("'", "\u05f3"):
            if e - 2 >= s and HEBREW_LETTER_RE.match(raw[e - 2]):
                break
            e -= 1
        else:
            break
    return s, e, raw[s:e]


def _norm_compare_word(w: str) -> str:
    s = norm_quotes(strip_diacritics(clean_he(w or "")))
    return s.strip(_LEAD_TRIM + _TRAIL_TRIM)


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _parse_page_num_from_filename(path: Path, fallback: int = 1) -> int:
    m = re.search(r"(\d+)(?=\.[^.]+$)", path.name)
    return int(m.group(1)) if m else fallback


def parse_alto_xml(xml_text: str, *, default_page_num: int = 1) -> list[OcrWordBox]:
    """Parse ALTO XML (NLI/LOC v2–v4) safely via lazy `defusedxml` into ordered `OcrWordBox` tokens."""
    try:
        import defusedxml.ElementTree as ET
    except ImportError as exc:
        raise ImportError(
            "ALTO XML parsing requires optional package `defusedxml` (install via `uv add defusedxml`)."
        ) from exc

    root = ET.fromstring(xml_text)
    words: list[OcrWordBox] = []

    def _walk(elem: Any, page_num: int) -> None:
        lname = _xml_local_name(elem.tag)
        if lname == "Page":
            p_raw = elem.attrib.get("PHYSICAL_IMG_NR") or elem.attrib.get("ID")
            p_int = _safe_int(re.sub(r"\D+", "", p_raw)) if p_raw else None
            page_num = p_int if (p_int is not None and p_int > 0) else page_num
        if lname == "String":
            content = (elem.attrib.get("CONTENT") or "").strip()
            if content:
                x = _safe_int(elem.attrib.get("HPOS"))
                y = _safe_int(elem.attrib.get("VPOS"))
                w = _safe_int(elem.attrib.get("WIDTH"))
                h = _safe_int(elem.attrib.get("HEIGHT"))
                bbox: tuple[int, int, int, int] | None = (
                    (x, y, x + max(1, w), y + max(1, h))
                    if (x is not None and y is not None and w is not None and h is not None)
                    else None
                )
                wc = _safe_float(elem.attrib.get("WC"))
                if wc is not None and wc > 1.0:
                    wc = wc / 100.0
                alts: list[str] = []
                for child in elem:
                    if _xml_local_name(child.tag) == "ALTERNATIVE":
                        alt_txt = (child.attrib.get("CONTENT") or child.text or "").strip()
                        if alt_txt and alt_txt != content:
                            alts.append(alt_txt)
                words.append(
                    OcrWordBox(
                        text=content,
                        page_num=page_num,
                        bbox=bbox,
                        word_conf=wc,
                        alternatives=tuple(alts),
                    )
                )
            return
        for child in elem:
            _walk(child, page_num)

    _walk(root, default_page_num)
    return words


def _parse_char_choices_payload(raw_choices: Any) -> tuple[tuple[OcrCharChoice, ...], ...]:
    if not isinstance(raw_choices, list):
        return ()
    out: list[tuple[OcrCharChoice, ...]] = []
    for step in raw_choices:
        if not isinstance(step, list):
            continue
        ranked: list[OcrCharChoice] = []
        for entry in step:
            if isinstance(entry, dict):
                ch = str(entry.get("char") or entry.get("c") or "")
                pr = _safe_float(entry.get("prob") if "prob" in entry else entry.get("p"))
                if ch and pr is not None:
                    ranked.append(OcrCharChoice(char=ch, prob=pr))
            elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                ch = str(entry[0] or "")
                pr = _safe_float(entry[1])
                if ch and pr is not None:
                    ranked.append(OcrCharChoice(char=ch, prob=pr))
        ranked.sort(key=lambda x: -x.prob)
        out.append(tuple(ranked))
    return tuple(out)


def _words_from_choice_json_obj(doc: Any, *, default_page_num: int = 1) -> list[OcrWordBox]:
    items = doc.get("words", []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
    page_default = _safe_int(doc.get("page_num") or doc.get("page")) if isinstance(doc, dict) else None
    pnum = page_default if (page_default is not None and page_default > 0) else default_page_num
    out: list[OcrWordBox] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        txt = str(it.get("text") or "").strip()
        if not txt:
            continue
        wp = _safe_int(it.get("page_num") or it.get("page")) or pnum
        raw_bb = it.get("bbox")
        bbox: tuple[int, int, int, int] | None = None
        if isinstance(raw_bb, (list, tuple)) and len(raw_bb) == 4:
            v0, v1, v2, v3 = (_safe_int(v) for v in raw_bb)
            if v0 is not None and v1 is not None and v2 is not None and v3 is not None:
                bbox = (v0, v1, v2, v3)
        wconf = _safe_float(it.get("conf") if "conf" in it else it.get("word_conf"))
        if wconf is not None and wconf > 1.0:
            wconf = wconf / 100.0
        choices = _parse_char_choices_payload(it.get("choices") or it.get("char_choices"))
        alts = tuple(str(a).strip() for a in (it.get("alternatives") or []) if str(a).strip())
        out.append(
            OcrWordBox(
                text=txt,
                page_num=wp,
                bbox=bbox,
                word_conf=wconf,
                char_choices=choices,
                alternatives=alts,
            )
        )
    return out


def parse_hocr_or_tesseract_choices(content: str, *, default_page_num: int = 1) -> list[OcrWordBox]:
    """Parse either hOCR HTML (`ocrx_word`) via `BeautifulSoup`/`lxml` or Tesseract choice JSON."""
    stripped = (content or "").lstrip()
    if not stripped:
        return []
    if stripped.startswith(("{", "[")):
        doc = json.loads(stripped)
        return _words_from_choice_json_obj(doc, default_page_num=default_page_num)

    try:
        from bs4 import BeautifulSoup, FeatureNotFound
    except ImportError as exc:
        raise ImportError(
            "hOCR parsing requires optional package `beautifulsoup4` (install via `uv add beautifulsoup4`)."
        ) from exc
    try:
        soup = BeautifulSoup(stripped, "lxml")
    except FeatureNotFound:
        log.debug("lxml parser unavailable for hOCR; falling back to stdlib html.parser")
        soup = BeautifulSoup(stripped, "html.parser")
    words: list[OcrWordBox] = []
    fallback_pnum = default_page_num
    mpage = re.search(r"ppageno\s+(\d+)", stripped)
    if mpage:
        fallback_pnum = int(mpage.group(1)) + 1

    for span in soup.select("span.ocrx_word"):
        txt = span.get_text().strip()
        if not txt:
            continue
        pnum = fallback_pnum
        page_el = span.find_parent(class_="ocr_page")
        if page_el is not None:
            pt = str(page_el.get("title") or "")
            mp_local = re.search(r"ppageno\s+(\d+)", pt)
            if mp_local:
                pnum = int(mp_local.group(1)) + 1
        title_str = str(span.get("title") or "")
        bbox: tuple[int, int, int, int] | None = None
        mb = _HOCR_BBOX_RE.search(title_str)
        if mb:
            bbox = (int(mb.group(1)), int(mb.group(2)), int(mb.group(3)), int(mb.group(4)))
        wconf: float | None = None
        mc = _HOCR_WCONF_RE.search(title_str)
        if mc:
            wconf = float(mc.group(1)) / 100.0
        choices_tuple: tuple[tuple[OcrCharChoice, ...], ...] = ()
        raw_choices = span.get("data-choices")
        if isinstance(raw_choices, str) and raw_choices.strip():
            try:
                choices_tuple = _parse_char_choices_payload(json.loads(raw_choices))
            except json.JSONDecodeError:
                choices_tuple = ()
        words.append(
            OcrWordBox(
                text=txt,
                page_num=pnum,
                bbox=bbox,
                word_conf=wconf,
                char_choices=choices_tuple,
            )
        )
    return words


def _vision_bbox(box_dict: dict[str, Any] | None) -> tuple[int, int, int, int] | None:
    if not isinstance(box_dict, dict):
        return None
    verts = box_dict.get("vertices") or box_dict.get("normalizedVertices") or []
    xs = [_safe_int(v.get("x")) for v in verts if isinstance(v, dict)]
    ys = [_safe_int(v.get("y")) for v in verts if isinstance(v, dict)]
    xs_clean = [x for x in xs if x is not None]
    ys_clean = [y for y in ys if y is not None]
    if not xs_clean or not ys_clean:
        return None
    return (min(xs_clean), min(ys_clean), max(xs_clean), max(ys_clean))


def parse_google_vision_json(doc: dict[str, Any], *, start_page: int = 1) -> list[OcrWordBox]:
    """Parse Google Cloud Vision `DOCUMENT_TEXT_DETECTION` JSON into `OcrWordBox` tokens."""
    annotations: list[dict[str, Any]] = []
    if isinstance(doc.get("fullTextAnnotation"), dict):
        annotations.append(doc["fullTextAnnotation"])
    elif isinstance(doc.get("responses"), list):
        annotations.extend(
            resp["fullTextAnnotation"]
            for resp in doc["responses"]
            if isinstance(resp, dict) and isinstance(resp.get("fullTextAnnotation"), dict)
        )
    elif isinstance(doc.get("pages"), list):
        annotations.append(doc)

    words: list[OcrWordBox] = []
    page_counter = start_page
    for ann in annotations:
        for page in ann.get("pages", []):
            cur_page = _safe_int(page.get("pageNumber")) or page_counter
            page_counter += 1
            for block in page.get("blocks", []):
                for para in block.get("paragraphs", []):
                    for word in para.get("words", []):
                        symbols = word.get("symbols", [])
                        if not symbols:
                            continue
                        chars: list[str] = []
                        char_steps: list[tuple[OcrCharChoice, ...]] = []
                        sym_confs: list[float] = []
                        for sym in symbols:
                            stxt = str(sym.get("text") or "")
                            if not stxt:
                                continue
                            chars.append(stxt)
                            sconf = _safe_float(sym.get("confidence"))
                            if sconf is not None:
                                sym_confs.append(sconf)
                            step_choices: list[OcrCharChoice] = []
                            if sconf is not None:
                                step_choices.append(OcrCharChoice(char=stxt, prob=sconf))
                            for alt in sym.get("alternatives") or []:
                                if isinstance(alt, dict) and alt.get("text"):
                                    ap = _safe_float(alt.get("confidence"))
                                    if ap is not None:
                                        step_choices.append(OcrCharChoice(char=str(alt["text"]), prob=ap))
                            step_choices.sort(key=lambda c: -c.prob)
                            char_steps.append(tuple(step_choices))
                        full_w = "".join(chars).strip()
                        if not full_w:
                            continue
                        wconf = _safe_float(word.get("confidence"))
                        if wconf is None and sym_confs:
                            wconf = sum(sym_confs) / len(sym_confs)
                        words.append(
                            OcrWordBox(
                                text=full_w,
                                page_num=cur_page,
                                bbox=_vision_bbox(word.get("boundingBox")),
                                word_conf=wconf,
                                char_choices=tuple(char_steps),
                            )
                        )
    return words


def load_ocr_directory(ocr_dir: Path) -> list[OcrWordBox]:
    """Load and concatenate ALTO XML, hOCR HTML, Tesseract choice JSON, or Google Vision JSON files."""
    if not ocr_dir.is_dir():
        return []
    out: list[OcrWordBox] = []
    for idx, fp in enumerate(sorted(ocr_dir.iterdir()), 1):
        if not fp.is_file():
            continue
        suf = fp.suffix.lower()
        pnum = _parse_page_num_from_filename(fp, fallback=idx)
        try:
            if suf == ".xml":
                out.extend(parse_alto_xml(fp.read_text(encoding="utf-8"), default_page_num=pnum))
            elif suf in (".hocr", ".html", ".htm"):
                out.extend(parse_hocr_or_tesseract_choices(fp.read_text(encoding="utf-8"), default_page_num=pnum))
            elif suf == ".json":
                txt = fp.read_text(encoding="utf-8")
                doc = json.loads(txt)
                if isinstance(doc, dict) and ("fullTextAnnotation" in doc or "responses" in doc or "pages" in doc):
                    out.extend(parse_google_vision_json(doc, start_page=pnum))
                else:
                    out.extend(_words_from_choice_json_obj(doc, default_page_num=pnum))
        except Exception as exc:
            log.warning("Skipping unreadable OCR file %s: %s", fp.name, exc)
    return out


def _flatten_json_text(obj: Any) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        return " ".join(_flatten_json_text(x) for x in obj if x is not None)
    if isinstance(obj, dict):
        for k in ("he", "text", "pages", "segments"):
            if k in obj:
                return _flatten_json_text(obj[k])
    return ""


def extract_witness_text(path: Path) -> str:
    """Extract clean witness text from `.txt`, `.json`, or PDF (via lazy `pypdf`/`pdfplumber`/`fitz`)."""
    suf = path.suffix.lower()
    if suf in (".txt", ".md"):
        return clean_he(path.read_text(encoding="utf-8"))
    if suf == ".json":
        doc = json.loads(path.read_text(encoding="utf-8"))
        return clean_he(_flatten_json_text(doc))
    if suf == ".pdf":
        try:
            import pypdf

            reader = pypdf.PdfReader(str(path))
            return clean_he("\n".join((p.extract_text() or "") for p in reader.pages))
        except ImportError:
            pass
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(path)) as pdf:
                return clean_he("\n".join((p.extract_text() or "") for p in pdf.pages))
        except ImportError:
            pass
        try:
            import fitz  # type: ignore

            with fitz.open(str(path)) as doc:
                return clean_he("\n".join((page.get_text("text") or "") for page in doc))
        except ImportError:
            log.warning("No PDF extraction library installed for witness PDF %s; skipping.", path.name)
            return ""
    return ""


class WitnessIndex:
    """3-gram inverted index over a tokenized second-witness edition for fast segment localization."""

    def __init__(self, raw_words: list[str], *, label: str = "second_witness") -> None:
        self.label = label
        self.raw_words = raw_words
        self.norm_words = [_norm_compare_word(w) for w in raw_words]
        self.trigrams: dict[tuple[str, str, str], list[int]] = defaultdict(list)
        self.bigrams: dict[tuple[str, str], list[int]] = defaultdict(list)
        n = len(self.norm_words)
        for i in range(n - 1):
            w0, w1 = self.norm_words[i], self.norm_words[i + 1]
            if w0 and w1:
                self.bigrams[(w0, w1)].append(i)
            if i + 2 < n:
                w2 = self.norm_words[i + 2]
                if w0 and w1 and w2:
                    self.trigrams[(w0, w1, w2)].append(i)

    @classmethod
    def from_text(cls, text: str, *, label: str = "second_witness") -> WitnessIndex:
        return cls([w for w in (text or "").split() if w], label=label)

    def locate_best_window(self, seg_norm: list[str]) -> tuple[int, int] | None:
        """Return `(win_start, win_end)` in witness word coordinates or `None`."""
        m = len(seg_norm)
        if m == 0 or not self.norm_words:
            return None
        votes: Counter[int] = Counter()
        for q_i in range(max(0, m - 2)):
            tg = (seg_norm[q_i], seg_norm[q_i + 1], seg_norm[q_i + 2]) if q_i + 2 < m else None
            if tg and all(tg) and tg in self.trigrams:
                for hit_pos in self.trigrams[tg][:24]:
                    approx_start = max(0, hit_pos - q_i)
                    votes[approx_start // 4 * 4] += 3
        if not votes:
            for q_i in range(max(0, m - 1)):
                bg = (seg_norm[q_i], seg_norm[q_i + 1])
                if all(bg) and bg in self.bigrams:
                    for hit_pos in self.bigrams[bg][:24]:
                        approx_start = max(0, hit_pos - q_i)
                        votes[approx_start // 4 * 4] += 1
        if not votes:
            return None
        best_s = votes.most_common(1)[0][0]
        pad = max(6, m // 4)
        ws = max(0, best_s - pad)
        we = min(len(self.norm_words), best_s + m + pad)
        return ws, we


def load_witness_directory(witness_dir: Path) -> list[WitnessIndex]:
    """Load all `.txt`, `.json`, and `.pdf` witnesses inside `witness_dir`."""
    if not witness_dir.is_dir():
        return []
    out: list[WitnessIndex] = []
    for fp in sorted(witness_dir.iterdir()):
        if not fp.is_file() or fp.suffix.lower() not in (".txt", ".md", ".json", ".pdf"):
            continue
        try:
            txt = extract_witness_text(fp)
            if txt.strip():
                out.append(WitnessIndex.from_text(txt, label=fp.stem))
        except Exception as exc:
            log.warning("Skipping unreadable witness file %s: %s", fp.name, exc)
    return out


def _word_opcodes(seq_a: list[str], seq_b: list[str]) -> list[tuple[str, int, int, int, int]]:
    try:
        from rapidfuzz.distance import Levenshtein

        return [
            (str(op.tag), int(op.src_start), int(op.src_end), int(op.dest_start), int(op.dest_end))
            for op in Levenshtein.opcodes(seq_a, seq_b)
        ]
    except ImportError:
        return list(difflib.SequenceMatcher(a=seq_a, b=seq_b, autojunk=False).get_opcodes())


def _aligned_window_similarity(opcodes: list[tuple[str, int, int, int, int]], raw_len: int) -> float:
    """Measure similarity over the aligned target span ignoring unaligned leading/trailing window padding."""
    eq_len = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in opcodes if tag == "equal")
    if eq_len == 0 or raw_len <= 0:
        return 0.0
    j_starts = [j1 for tag, _i1, _i2, j1, _j2 in opcodes if tag in ("equal", "replace")]
    j_ends = [j2 for tag, _i1, _i2, _j1, j2 in opcodes if tag in ("equal", "replace")]
    if not j_starts or not j_ends:
        return 0.0
    win_span = max(1, max(j_ends) - min(j_starts))
    return (2.0 * eq_len) / (raw_len + win_span)


def diff_segment_against_witness(
    seg_raw: str,
    witness: WitnessIndex,
    *,
    cfg: OcrWitnessConfig = DEFAULT_OCR_CONFIG,
) -> list[dict[str, Any]]:
    """Compare `seg_raw` against a localized window of `witness` and return 1-2 word consonantal diffs."""
    raw_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", seg_raw or "")]
    if len(raw_spans) < 2:
        return []
    raw_cmp = [_norm_compare_word(t[2]) for t in raw_spans]
    win = witness.locate_best_window(raw_cmp)
    if win is None:
        return []
    ws, we = win
    win_cmp = witness.norm_words[ws:we]
    win_raw = witness.raw_words[ws:we]
    opcodes = _word_opcodes(raw_cmp, win_cmp)
    ratio = _aligned_window_similarity(opcodes, len(raw_cmp))
    if ratio < cfg.min_window_similarity:
        return []

    diffs: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in opcodes:
        if tag != "replace":
            continue
        if (i2 - i1) > 2 or (j2 - j1) > 2 or i1 >= i2 or j1 >= j2:
            continue
        ts, _, _ = _trim_word_span(seg_raw, raw_spans[i1][0], raw_spans[i1][1])
        _, te, _ = _trim_word_span(seg_raw, raw_spans[i2 - 1][0], raw_spans[i2 - 1][1])
        if te <= ts:
            continue
        orig_slice = seg_raw[ts:te]
        wit_slice = " ".join(_norm_compare_word(w) or w for w in win_raw[j1:j2]).strip()
        if not wit_slice:
            continue
        if _norm_compare_word(orig_slice) == _norm_compare_word(wit_slice):
            continue
        diffs.append(
            {
                "char_start": ts,
                "char_end": te,
                "tok_idx": i1,
                "original_he": orig_slice,
                "witness_he": wit_slice,
                "witness_label": witness.label,
                "window_similarity": round(ratio, 4),
            }
        )
    return diffs


class OcrPageIndex:
    """Fast 3-gram/2-gram lookup index over `OcrWordBox` streams for segment-to-page alignment."""

    def __init__(self, ocr_words: list[OcrWordBox]) -> None:
        self.ocr_words = ocr_words
        self.witness_index = WitnessIndex([b.text for b in ocr_words], label="ocr_stream")


def align_ocr_words_to_segment(
    seg_raw: str,
    ocr_index: OcrPageIndex,
    *,
    cfg: OcrWitnessConfig = DEFAULT_OCR_CONFIG,
) -> dict[int, tuple[int, OcrWordBox]]:
    """Align segment token index `tok_idx` -> `(ocr_stream_idx, OcrWordBox)`."""
    raw_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", seg_raw or "")]
    if not raw_spans or not ocr_index.ocr_words:
        return {}
    raw_cmp = [_norm_compare_word(t[2]) for t in raw_spans]
    win = ocr_index.witness_index.locate_best_window(raw_cmp)
    if win is None:
        return {}
    ws, we = win
    win_cmp = ocr_index.witness_index.norm_words[ws:we]
    opcodes = _word_opcodes(raw_cmp, win_cmp)
    if _aligned_window_similarity(opcodes, len(raw_cmp)) < cfg.min_ocr_align_similarity:
        return {}

    mapping: dict[int, tuple[int, OcrWordBox]] = {}
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal" or (tag == "replace" and (i2 - i1) == (j2 - j1)):
            for off in range(i2 - i1):
                g_idx = ws + j1 + off
                mapping[i1 + off] = (g_idx, ocr_index.ocr_words[g_idx])
    return mapping


def _word_freq_score(
    word: str, sm_counts: Counter[str] | dict[str, int], classical_counts: Counter[str] | dict[str, int]
) -> int:
    return int(sm_counts.get(word, 0)) * 12 + int(classical_counts.get(word, 0))


def score_ocr_alternates_for_word(
    orig: str,
    box: OcrWordBox,
    sm_counts: Counter[str] | dict[str, int],
    classical_counts: Counter[str] | dict[str, int],
    *,
    cfg: OcrWitnessConfig = DEFAULT_OCR_CONFIG,
) -> dict[str, Any] | None:
    """Inspect OCR character choice lattice / whole-word alternates for a stronger corpus hypothesis."""
    orig_plain = _norm_compare_word(orig)
    if not _PLAIN_HEB_RE.match(orig_plain):
        return None
    orig_sm = int(sm_counts.get(orig_plain, 0))
    orig_cl = int(classical_counts.get(orig_plain, 0))
    orig_score = _word_freq_score(orig_plain, sm_counts, classical_counts)

    alternates: list[dict[str, Any]] = []
    seen_words: set[str] = set()

    # Align character choices to `orig_plain` (trimming outer punct choices if needed)
    if box.char_choices:
        he_steps = [step for step in box.char_choices if step and HEBREW_LETTER_RE.match(step[0].char)]
        steps_to_use = box.char_choices if len(box.char_choices) == len(orig_plain) else he_steps
        if len(steps_to_use) == len(orig_plain):
            for pos, step in enumerate(steps_to_use):
                if len(step) < 2:
                    continue
                top1, top2 = step[0], step[1]
                margin = top1.prob - top2.prob
                if margin > cfg.min_margin and top2.prob < cfg.min_alt_char_prob:
                    continue
                for alt_choice in step[1:3]:
                    if alt_choice.prob < cfg.min_alt_char_prob and margin > cfg.min_margin:
                        continue
                    alt_ch = strip_diacritics(alt_choice.char)
                    if not alt_ch or not _PLAIN_HEB_RE.match(alt_ch) or len(alt_ch) != 1:
                        continue
                    alt_w = orig_plain[:pos] + alt_ch + orig_plain[pos + 1 :]
                    if alt_w == orig_plain or alt_w in seen_words:
                        continue
                    seen_words.add(alt_w)
                    alt_sm = int(sm_counts.get(alt_w, 0))
                    alt_cl = int(classical_counts.get(alt_w, 0))
                    alternates.append(
                        {
                            "pos": pos,
                            "top1": top1.char,
                            "p1": round(top1.prob, 4),
                            "top2": alt_ch,
                            "p2": round(alt_choice.prob, 4),
                            "alt_word": alt_w,
                            "sm_count": alt_sm,
                            "classical_count": alt_cl,
                        }
                    )

    for raw_alt in box.alternatives:
        alt_w = _norm_compare_word(raw_alt)
        if not alt_w or alt_w == orig_plain or alt_w in seen_words or not _PLAIN_HEB_RE.match(alt_w):
            continue
        seen_words.add(alt_w)
        alternates.append(
            {
                "pos": -1,
                "top1": orig_plain,
                "p1": round(float(box.word_conf or 0.5), 4),
                "top2": alt_w,
                "p2": 0.0,
                "alt_word": alt_w,
                "sm_count": int(sm_counts.get(alt_w, 0)),
                "classical_count": int(classical_counts.get(alt_w, 0)),
            }
        )

    if not alternates and box.word_conf is None and box.bbox is None:
        return None

    alternates.sort(key=lambda a: (-(a["sm_count"] * 12 + a["classical_count"]), -a["p2"], a["alt_word"]))
    best_alt = alternates[0] if alternates else None
    suspicious = False
    if best_alt is not None:
        alt_score = best_alt["sm_count"] * 12 + best_alt["classical_count"]
        strong_corpus = (
            best_alt["sm_count"] >= cfg.min_alt_sm_count or best_alt["classical_count"] >= cfg.min_alt_classical_count
        )
        freq_ratio_ok = alt_score >= cfg.min_alt_freq_ratio * max(1, orig_score)
        low_conf_ok = box.word_conf is not None and box.word_conf < cfg.low_word_conf and alt_score > orig_score
        if (strong_corpus and freq_ratio_ok) or (strong_corpus and low_conf_ok):
            suspicious = True

    return {
        "word_conf": round(float(box.word_conf), 4) if box.word_conf is not None else None,
        "page_num": box.page_num,
        "bbox": list(box.bbox) if box.bbox is not None else None,
        "orig_sm_count": orig_sm,
        "orig_classical_count": orig_cl,
        "best_alt": best_alt["alt_word"] if best_alt else None,
        "alternates": alternates[:3],
        "suspicious": suspicious,
    }


def _find_page_image(page_images_dir: Path, page_num: int) -> Path | None:
    if not page_images_dir.is_dir():
        return None
    stems = (
        f"page_{page_num:04d}",
        f"page_{page_num:03d}",
        f"page_{page_num}",
        f"{page_num:04d}",
        f"{page_num:03d}",
        str(page_num),
    )
    exts = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")
    for stem in stems:
        for ext in exts:
            cand = page_images_dir / f"{stem}{ext}"
            if cand.is_file():
                return cand
    return None


def extract_cropped_line_image(
    ocr_words: list[OcrWordBox],
    ocr_stream_idx: int,
    page_images_dir: Path,
    out_path: Path,
    *,
    cfg: OcrWitnessConfig = DEFAULT_OCR_CONFIG,
) -> Path | None:
    """
    Crop a tight `±crop_pad_words` horizontal strip around `ocr_words[ocr_stream_idx]`
    from its corresponding page image (lazy PIL) and save atomically as PNG.
    """
    if not (0 <= ocr_stream_idx < len(ocr_words)):
        return None
    target = ocr_words[ocr_stream_idx]
    if target.bbox is None:
        return None
    tx0, ty0, tx1, ty1 = target.bbox
    pnum = target.page_num

    # Union bounding boxes of adjacent words on the same horizontal line band
    lx0, ly0, lx1, ly1 = tx0, ty0, tx1, ty1
    lo = max(0, ocr_stream_idx - cfg.crop_pad_words)
    hi = min(len(ocr_words), ocr_stream_idx + cfg.crop_pad_words + 1)
    for k in range(lo, hi):
        cand = ocr_words[k]
        if cand.page_num != pnum or cand.bbox is None:
            continue
        cx0, cy0, cx1, cy1 = cand.bbox
        # Vertical overlap > 0 ensures we stay on the target line
        if min(ty1, cy1) > max(ty0, cy0):
            lx0 = min(lx0, cx0)
            ly0 = min(ly0, cy0)
            lx1 = max(lx1, cx1)
            ly1 = max(ly1, cy1)

    try:
        from PIL import Image
    except ImportError:
        log.warning("Pillow (PIL) is not installed; skipping line crop for %s", out_path.name)
        return None

    img_path = _find_page_image(page_images_dir, pnum)
    if img_path is None:
        return None

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(str(img_path)) as im:
        width, height = im.size
        cx0 = max(0, lx0 - cfg.crop_pad_px)
        cy0 = max(0, ly0 - cfg.crop_pad_px)
        cx1 = min(width, lx1 + cfg.crop_pad_px)
        cy1 = min(height, ly1 + cfg.crop_pad_px)
        if cx1 <= cx0 or cy1 <= cy0:
            return None
        cropped = im.crop((cx0, cy0, cx1, cy1))
        fd, tmp_name = tempfile.mkstemp(prefix=f".{out_path.name}.", suffix=".png", dir=str(out_path.parent))
        os.close(fd)
        try:
            cropped.save(tmp_name, format="PNG")
            atomic_replace_file(tmp_name, out_path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    return out_path


def run_tesseract_choices_on_image(
    image_path: Path,
    *,
    lang: str = "heb",
    page_num: int = 1,
) -> list[OcrWordBox]:
    """Lazily invoke local `tesseract` CLI with hOCR output (`[]` cleanly if unavailable)."""
    exe = shutil.which("tesseract")
    if not exe or not image_path.is_file():
        return []
    with tempfile.TemporaryDirectory() as td:
        out_base = Path(td) / "ocr_out"
        cmd = [
            exe,
            str(image_path),
            str(out_base),
            "-l",
            lang,
            "-c",
            "lstm_choice_mode=2",
            "hocr",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        hocr_p = out_base.with_suffix(".hocr")
        if res.returncode != 0 or not hocr_p.exists():
            return []
        return parse_hocr_or_tesseract_choices(
            hocr_p.read_text(encoding="utf-8", errors="replace"), default_page_num=page_num
        )
