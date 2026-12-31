"""Shared Rabbinic Hebrew orthographic aligner, geresh-stem expander, and lexicon helper."""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Any

from smlib import hebrew_text as ht
from smlib.blind import gate
from smlib.hebrew_norm import expand_proclitic_stem_map, strip_proclitic_prefix

HEBREW_LETTER_RE = ht.HEBREW_LETTER_RE
# Legacy class (deletes maqaf/paseq/sof-pasuq/nun-hafukha). Kept only as a public name for
# backward compatibility; `strip_nikud` no longer uses it (see smlib.hebrew_text docstring).
ALL_DIACRITICS_RE = ht.LEGACY_NIKUD_RE
# Nikud + cantillation marks that attach to the preceding base letter (excludes U+05BE/05C0/05C3/05C6).
COMBINING_MARK_RE = ht.DIACRITICS_RE
# Single source of truth for Dicta Nakdan load-balancer endpoints (tried in order).
DICTA_ENDPOINTS: tuple[str, ...] = (
    "https://nakdan-u1-0.loadbalancer.dicta.org.il/api",
    "https://nakdan-5-3.loadbalancer.dicta.org.il/api",
    "https://nakdan-4-0.loadbalancer.dicta.org.il/api",
)
MAQAF_SEP_RE = re.compile(r"[\u05BE\u05C0\u05C3]")
CANTILLATION_AND_META_RE = re.compile(r"[\u0591-\u05AF\u05BD\u05BE\u05BF\u05C0\u05C3-\u05C6]")
VOWEL_ONLY_RE = re.compile(r"[\u05B0-\u05BB\u05C7]")
ANY_NIKUD_RE = re.compile(r"[\u05B0-\u05BC\u05C1\u05C2\u05C7]")
CHOLAM_OR_KUBUTZ_RE = re.compile(r"[\u05B9\u05BA\u05C7\u05BB]")
CHIRIK_TZERE_SEGOL_RE = re.compile(r"[\u05B4\u05B5\u05B6]")

GERESH_CHARS = ("'", "\u05f3")
GERSHAYIM_CHARS = ('"', "\u05f4")
PUNCT_TRIM = ".,;:!?()[]{}\"\u05f4'\u05f3\u201d\u201c\u05be\u2013\u2014-"

# Strictly prefix-free canonical geresh stems & Divine Names that stay unpointed (proclitics matched dynamically).
SKIP_GERESH_EXACT: set[str] = {
    "ה'",
    "ד'",
    "אד'",
    "אדנ'",
    "הוי'",
    "אהי'",
    "כו'",
    "וגו'",
    "וג'",
    "פ'",
    "ס'",
    "סי'",
    "מס'",
    "גמ'",
    "פר'",
    "דאו'",
    "חו'",
    "הל'",
    "נא'",
    "שכ'",
    "עי'",
    "קו'",
    "נזיר'",
    "מדר'",
    "תוס'",
    "פי'",
    "א'",
    "ב'",
    "ג'",
    "ז'",
    "ח'",
    "ט'",
    "ע'",
    "נ'",
    "מ'",
    "ק'",
    "ר'",
    "הכ'",
    "פרחי'",
    "אפו'",
    "בחו'",
}
_SKIP_GERESH_MULTI_LETTER_STEMS: frozenset[str] = frozenset(
    s for s in SKIP_GERESH_EXACT if len(HEBREW_LETTER_RE.findall(s)) >= 2
)

# Strictly prefix-free vocalizable geresh stems (proclitics 0-3 letters preserved dynamically via smlib.hebrew_norm).
EXPLICIT_GERESH_EXPANSIONS: dict[str, str] = {
    "אפי'": "אפילו",
    "בחי'": "בחינת",
    "הו'": "הוא",
    "אבו'": "אבוא",
    "יהי'": "יהיה",
    "תהי'": "תהיה",
}


strip_nikud = ht.strip_diacritics


def clean_dicta_option(opt: str) -> str:
    """Remove Dicta pipe markers and non-nikud cantillation/meteg marks."""
    return CANTILLATION_AND_META_RE.sub("", opt.replace("|", ""))


def clean_sefaria_for_alignment(text: str) -> str:
    """Normalize Masoretic maqaf/paseq/sof-pasuq into spaces BEFORE stripping cantillation."""
    spaced = MAQAF_SEP_RE.sub(" ", text or "")
    cleaned = CANTILLATION_AND_META_RE.sub("", spaced.replace("|", ""))
    return re.sub(r"\s+", " ", cleaned).strip()


def normalize_geresh(tok: str) -> str:
    return tok.replace("\u05f3", "'").replace("\u05f4", '"')


def has_vowel(s: str) -> bool:
    return bool(VOWEL_ONLY_RE.search(s) or "\u05d5\u05bc" in s)


def cluster_hebrew(text: str) -> list[tuple[str, str]]:
    """Split text into [(base_char, combining_nikud_str), ...].

    Only true combining marks (nikud, cantillation, meteg, rafe, shin/sin dots) attach to the
    previous base. Maqaf (U+05BE), paseq (U+05C0), sof pasuq (U+05C3) and nun hafukha (U+05C6)
    are standalone base clusters. A leading orphan mark (no preceding base) is dropped.
    """
    clusters: list[tuple[str, str]] = []
    for ch in text:
        if COMBINING_MARK_RE.match(ch):
            if clusters:
                base, marks = clusters[-1]
                clusters[-1] = (base, marks + ch)
        else:
            clusters.append((ch, ""))
    return clusters


def should_skip_token_nikud(raw_token: str) -> bool:
    """Return True if token is punctuation, numeral, acronym (\"), folio ref, or bibliographic geresh."""
    if re.match(r"^\([א-ת]{1,3}[.:]\)[,;:]?$", raw_token.strip()):
        return True
    core = raw_token.lstrip(PUNCT_TRIM).rstrip('.,;:!?()[]{}"\u05f4\u201d\u201c\u05be\u2013\u2014-')
    lets = HEBREW_LETTER_RE.findall(core)
    if len(lets) < 2:
        return True
    if any(q in core for q in GERSHAYIM_CHARS):
        # Rashei tevos or gematria years with internal quotes remain unpointed
        return True
    norm_core = normalize_geresh(core)
    if norm_core in SKIP_GERESH_EXACT or (
        norm_core.endswith("'")
        and norm_core not in {"הי'", "בי'", "לי'", "חי'"}
        and strip_proclitic_prefix(norm_core, _SKIP_GERESH_MULTI_LETTER_STEMS, allow_leading_he_drop=False) is not None
    ):
        return True
    # Single proclitic + 1-letter gematria (e.g., לג', שז', מד') except common stem words הי', בי', לי', חי'
    if len(lets) == 2 and norm_core.endswith("'"):
        if norm_core not in {"הי'", "בי'", "לי'", "חי'"}:
            return True
    return False


def expand_geresh_for_hint(raw_token: str) -> tuple[str, bool]:
    """
    If raw_token is a vocalizable geresh-truncated Rabbinic word, expand it for better
    Nakdan context and return (expanded_token_with_outer_punct, True).
    """
    if should_skip_token_nikud(raw_token):
        return raw_token, False
    m = re.match(r"^([^א-ת\u05B0-\u05C7]*)(.+?)([^א-ת'\u05F3\u05B0-\u05C7]*)$", raw_token)
    if not m:
        return raw_token, False
    lead, mid, trail = m.groups()
    norm_mid = normalize_geresh(mid)
    if not norm_mid.endswith("'"):
        return raw_token, False
    exp_geresh = expand_proclitic_stem_map(norm_mid, EXPLICIT_GERESH_EXPANSIONS)
    if exp_geresh is not None:
        return f"{lead}{exp_geresh}{trail}", True
    stem = norm_mid[:-1]
    if len(HEBREW_LETTER_RE.findall(stem)) >= 2 and stem.endswith("י"):
        return f"{lead}{stem}ה{trail}", True
    if len(HEBREW_LETTER_RE.findall(stem)) >= 3:
        return f"{lead}{stem}{trail}", True
    return raw_token, False


def retruncate_pointed_geresh(raw_token: str, pointed_expanded: str) -> str | None:
    """
    Slice pointed_expanded back onto the exact consonants of raw_token before the geresh (').
    Preserves trailing geresh and guarantees strip_nikud(out) == strip_nikud(raw_token).
    """
    r_clusters = cluster_hebrew(raw_token)
    p_clusters = cluster_hebrew(clean_dicta_option(pointed_expanded))

    # Locate the geresh token index inside r_clusters
    geresh_pos = None
    for idx in range(len(r_clusters) - 1, -1, -1):
        if r_clusters[idx][0] in GERESH_CHARS:
            geresh_pos = idx
            break
    if geresh_pos is None:
        return project_nikud_onto_raw(raw_token, pointed_expanded)

    raw_prefix_chars = [c for c, _ in r_clusters[:geresh_pos]]
    raw_suffix_str = "".join(c + mk for c, mk in r_clusters[geresh_pos:])
    if not raw_prefix_chars:
        return None

    prefix_raw_str = "".join(c + mk for c, mk in r_clusters[:geresh_pos])
    # First align prefix_raw_str directly against full p_clusters prefix of matching Hebrew length
    n_heb = len([c for c in raw_prefix_chars if HEBREW_LETTER_RE.match(c)])
    p_pref_clusters: list[tuple[str, str]] = []
    seen_heb = 0
    for pc, pm in p_clusters:
        p_pref_clusters.append((pc, pm))
        if HEBREW_LETTER_RE.match(pc):
            seen_heb += 1
            if seen_heb == n_heb:
                break
    pointed_pref_candidate = "".join(c + mk for c, mk in p_pref_clusters)
    proj_pref = project_nikud_onto_raw(prefix_raw_str, pointed_pref_candidate)
    if proj_pref is None:
        # Also try full pointed string projected against stem+extra-vowel via trimmed DP
        proj_pref = _project_prefix_allowing_extra_suffix(prefix_raw_str, p_clusters)
    if proj_pref is None or not has_vowel(proj_pref):
        return None
    combined = proj_pref + raw_suffix_str
    if strip_nikud(combined) != strip_nikud(raw_token):
        return None
    if not matches_printer_vowels(raw_token, combined):
        return None
    return combined


def _project_prefix_allowing_extra_suffix(prefix_raw_str: str, p_clusters: list[tuple[str, str]]) -> str | None:
    """Try projecting prefix_raw_str against prefixes of p_clusters that account for expanded suffix letters."""
    max_k = min(len(p_clusters), len(prefix_raw_str) + 4)
    for k in range(max_k, 0, -1):
        cand = "".join(c + mk for c, mk in p_clusters[:k])
        res = project_nikud_onto_raw(prefix_raw_str, cand)
        if res is not None:
            return res
    return None


def matches_printer_vowels(raw_token: str, candidate: str) -> bool:
    """
    If raw_token contains explicit Piotrkow printer vowels (e.g. בהֵלך, יָעֵל), require
    candidate to preserve every specified mark on the corresponding base character.
    """
    r_cl = cluster_hebrew(raw_token)
    c_cl = cluster_hebrew(candidate)
    if len(r_cl) != len(c_cl):
        return False
    for (rc, rm), (cc, cm) in zip(r_cl, c_cl, strict=True):
        if rc != cc:
            return False
        if rm:
            for mark in rm:
                if mark not in cm:
                    return False
    return True


def _strip_cholam_kubutz(marks: str) -> tuple[str, str | None]:
    removed: str | None = None
    kept: list[str] = []
    for ch in marks:
        if ch in ("\u05b9", "\u05ba", "\u05c7", "\u05bb") and removed is None:
            removed = ch
        else:
            kept.append(ch)
    return "".join(kept), removed


def _strip_chirik_from_patach(marks: str) -> tuple[str, bool]:
    if "\u05b7" in marks and "\u05b4" in marks:
        return marks.replace("\u05b4", "", 1), True
    return marks, False


def _merge_vav_marks(m1: str, m2: str) -> str:
    # Combine two pointed clusters belonging to a doubled consonantal וו/יי onto one consonant
    all_m = []
    for ch in m1 + m2:
        if ch not in all_m:
            all_m.append(ch)
    return "".join(all_m)


def _sanitize_double_vowels(clusters: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """
    Remove illegal multiple vowel marks on a single Hebrew consonant while preserving
    legitimate non-vowel diacritics (dagesh/dechiq such as רֹּאשׁ, shin/sin dots).
    Also repairs dual -ayim spellings like מִירוּשָׁלִָים -> מִירוּשָׁלַיִם.
    """
    out = list(clusters)
    n = len(out)
    for i in range(n):
        c, marks = out[i]
        if not HEBREW_LETTER_RE.match(c) or not marks:
            continue
        vowels = VOWEL_ONLY_RE.findall(marks)
        if len(vowels) < 2:
            continue
        non_vowels = VOWEL_ONLY_RE.sub("", marks)
        # Dual -ayim pattern: kamatz/patach + chirik before bare yod (e.g. לִָים -> לַיִם)
        if ("\u05b8" in vowels or "\u05b7" in vowels) and "\u05b4" in vowels:
            if i + 1 < n and out[i + 1][0] == "י" and not VOWEL_ONLY_RE.search(out[i + 1][1]):
                out[i] = (c, non_vowels + "\u05b7")
                out[i + 1] = ("י", out[i + 1][1] + "\u05b4")
                continue
        non_shva = [v for v in vowels if v != "\u05b0"]
        chosen_v = non_shva[0] if non_shva else vowels[0]
        out[i] = (c, non_vowels + chosen_v)
    return out


def project_nikud_onto_raw(raw_token: str, pointed_token: str) -> str | None:
    """
    Transfer nikud marks from pointed_token onto raw_token without mutating a single consonant.
    Handles plene vav/yod omissions in Tiberian vocalization as well as doubled vav/yod
    hints (e.g. שלווה -> שַׁלְוָה, עוול -> עָוֶל, פנויים -> פְּנוּיִם).
    """
    cleaned_pointed = clean_dicta_option(pointed_token)
    r_cl = cluster_hebrew(raw_token)
    p_cl = cluster_hebrew(cleaned_pointed)
    n, m = len(r_cl), len(p_cl)
    if n == 0 or m == 0:
        return None

    r_chars = [c for c, _ in r_cl]
    # Fast exact path
    if r_chars == [c for c, _ in p_cl]:
        exact_cl = _sanitize_double_vowels(
            [(rc, pm if pm else rm) for (rc, rm), (_, pm) in zip(r_cl, p_cl, strict=True)]
        )
        cand = "".join(rc + mk for rc, mk in exact_cl)
        if has_vowel(cand) and strip_nikud(cand) == strip_nikud(raw_token) and matches_printer_vowels(raw_token, cand):
            return cand

    # DP over (i in r_cl, j in p_cl) storing (best_cost, emitted_list_of_(char, marks))
    INF = 1e9
    dp: list[list[float]] = [[INF] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple[int, int, str, Any] | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0

    for i in range(n + 1):
        for j in range(m + 1):
            cost = dp[i][j]
            if cost >= INF:
                continue

            # 1. Exact character match
            if i < n and j < m and r_chars[i] == p_cl[j][0]:
                if cost < dp[i + 1][j + 1]:
                    dp[i + 1][j + 1] = cost
                    back[i + 1][j + 1] = (i, j, "exact", p_cl[j][1])

            # 2. Skip outer/non-Hebrew punctuation in raw (cost 0.5)
            if i < n and not HEBREW_LETTER_RE.match(r_chars[i]):
                c2 = cost + 0.5
                if c2 < dp[i + 1][j]:
                    dp[i + 1][j] = c2
                    back[i + 1][j] = (i, j, "keep_raw_punct", r_cl[i][1])

            # 3. Skip non-Hebrew punctuation in pointed (cost 0.5)
            if j < m and not HEBREW_LETTER_RE.match(p_cl[j][0]):
                c2 = cost + 0.5
                if c2 < dp[i][j + 1]:
                    dp[i][j + 1] = c2
                    back[i][j + 1] = (i, j, "drop_p_punct", None)

            # 4. Raw has plene 'ו' omitted in defective pointed token
            if i < n and r_chars[i] == "ו" and i > 0 and j > 0:
                prev_pm = p_cl[j - 1][1]
                if r_chars[i - 1] == "ו" and p_cl[j - 1][0] == "ו":
                    c2 = cost + 0.25
                    if c2 < dp[i + 1][j]:
                        dp[i + 1][j] = c2
                        back[i + 1][j] = (i, j, "plene_vav", None)
                elif CHOLAM_OR_KUBUTZ_RE.search(prev_pm) or "\u05b8" in prev_pm or "\u05bc" in prev_pm:
                    c2 = cost + 0.3
                    if c2 < dp[i + 1][j]:
                        dp[i + 1][j] = c2
                        back[i + 1][j] = (i, j, "plene_vav", None)

            # 5. Raw has plene 'י' omitted in defective pointed token (or doubled 'יי' after matched 'י')
            if i < n and r_chars[i] == "י" and i > 0 and j > 0:
                prev_pm = p_cl[j - 1][1]
                if r_chars[i - 1] == "י" and p_cl[j - 1][0] == "י":
                    c2 = cost + 0.25
                    if c2 < dp[i + 1][j]:
                        dp[i + 1][j] = c2
                        back[i + 1][j] = (i, j, "plene_yod", None)
                elif (
                    CHIRIK_TZERE_SEGOL_RE.search(prev_pm)
                    or ("\u05b7" in prev_pm and "\u05b4" in prev_pm)
                    or ("\u05b8" in prev_pm and i + 1 < n and r_chars[i + 1] == "ו")
                ):
                    c2 = cost + 0.3
                    if c2 < dp[i + 1][j]:
                        dp[i + 1][j] = c2
                        back[i + 1][j] = (i, j, "plene_yod", None)

            # 6. Pointed has doubled 'וו' or 'יי' (from modern spelling hint) vs single 'ו'/'י' in raw
            if (
                i < n
                and j + 1 < m
                and r_chars[i] in ("ו", "י")
                and p_cl[j][0] == r_chars[i]
                and p_cl[j + 1][0] == r_chars[i]
            ):
                c2 = cost + 0.25
                if c2 < dp[i + 1][j + 2]:
                    dp[i + 1][j + 2] = c2
                    back[i + 1][j + 2] = (i, j, "collapse_double", (p_cl[j][1], p_cl[j + 1][1]))

            # 7. Pointed has plene 'ו' where raw was defective (e.g. חורבנו -> חׇרְבָּנוֹ)
            if j < m and p_cl[j][0] == "ו" and i > 0 and CHOLAM_OR_KUBUTZ_RE.search(p_cl[j][1]):
                c2 = cost + 0.4
                if c2 < dp[i][j + 1]:
                    dp[i][j + 1] = c2
                    back[i][j + 1] = (i, j, "collapse_defective_vav", p_cl[j][1])

            # 8. Pointed has bare mater lectionis 'י' where raw was defective
            if j < m and p_cl[j][0] == "י" and not VOWEL_ONLY_RE.search(p_cl[j][1]) and i > 0:
                c2 = cost + 0.45
                if c2 < dp[i][j + 1]:
                    dp[i][j + 1] = c2
                    back[i][j + 1] = (i, j, "drop_extra_yod", None)

    if dp[n][m] >= INF:
        return None

    # Reconstruct steps in forward order
    steps: list[tuple[int, str, Any]] = []
    ci, cj = n, m
    while ci > 0 or cj > 0:
        b = back[ci][cj]
        if b is None:
            gate(
                False,
                "nikud_aligner",
                "dp_backpointer_missing",
                "Missing DP backpointer on reachable state",
            )
            raise RuntimeError("Missing DP backpointer on reachable state")
        pi, pj, op, payload = b
        steps.append((pi, op, payload))
        ci, cj = pi, pj
    steps.reverse()

    out_clusters: list[tuple[str, str]] = []
    for r_idx, op, payload in steps:
        if op == "exact" or op == "keep_raw_punct":
            out_clusters.append((r_chars[r_idx], payload))
        elif op in ("drop_p_punct", "drop_extra_yod"):
            continue
        elif op == "collapse_double":
            m1, m2 = payload
            if "\u05bb" in m1 or "\u05bb" in m2:
                out_clusters.append((r_chars[r_idx], "\u05bc"))
            elif "\u05b9" in m1 or "\u05b9" in m2:
                out_clusters.append((r_chars[r_idx], "\u05b9"))
            else:
                out_clusters.append(
                    (r_chars[r_idx], _merge_vav_marks(m1.replace("\u05bc", ""), m2.replace("\u05bc", "")) or m2 or m1)
                )
        elif op == "plene_vav":
            if not out_clusters:
                return None
            prev_c, prev_m = out_clusters[-1]
            if prev_c == "ו":
                # Doubled וו in raw where pointed had 1 ו (rare): bare 'ו' before pointed 'ו'
                out_clusters.append(("ו", ""))
                continue
            new_prev_m, rem = _strip_cholam_kubutz(prev_m)
            if rem in ("\u05b9", "\u05ba", "\u05c7"):
                out_clusters[-1] = (prev_c, new_prev_m)
                out_clusters.append(("ו", "\u05b9"))
            elif rem == "\u05bb":
                out_clusters[-1] = (prev_c, new_prev_m)
                out_clusters.append(("ו", "\u05bc"))
            elif "\u05b8" in prev_m:
                # Defective kamatz-katan (`כָּל`) paired with plene 'ו' -> promote to cholam male (`כּוֹל`)
                out_clusters[-1] = (prev_c, prev_m.replace("\u05b8", ""))
                out_clusters.append(("ו", "\u05b9"))
            elif "\u05bc" in prev_m:
                # Consonant with existing dagesh followed by quiescent ו: keep bare ו if valid
                out_clusters.append(("ו", ""))
            else:
                return None
        elif op == "plene_yod":
            if not out_clusters:
                return None
            prev_c, prev_m = out_clusters[-1]
            if prev_c == "י":
                # Raw has doubled 'יי' (e.g., היינו -> הַיְנוּ, דיין -> דַּיָּן, or Piotrkow nisba הגשמיי <- הַגַּשְׁמִי)
                if ("\u05bc" in prev_m and VOWEL_ONLY_RE.search(prev_m)) or (
                    CHIRIK_TZERE_SEGOL_RE.search(prev_m)
                    or "\u05b0" in prev_m
                    or "\u05b7" in prev_m
                    or "\u05b8" in prev_m
                ):
                    out_clusters.append(("י", ""))
                elif prev_m == "" and len(out_clusters) >= 2 and "\u05b4" in out_clusters[-2][1]:
                    # Piotrkow philosophical `-יי` nisba (`גשמיי`/`מעשיי`/`סגוליי` <- `-ִי` -> `-ִיִּי`)
                    out_clusters[-1] = ("י", "\u05bc\u05b4")
                    out_clusters.append(("י", ""))
                else:
                    return None
            elif "\u05b7" in prev_m and "\u05b4" in prev_m:
                # Dual -ayim pattern like יְרוּשָׁלִַם -> יְרוּשָׁלַיִם
                new_prev_m, _ = _strip_chirik_from_patach(prev_m)
                out_clusters[-1] = (prev_c, new_prev_m)
                out_clusters.append(("י", "\u05b4"))
            elif CHIRIK_TZERE_SEGOL_RE.search(prev_m) or "\u05b8" in prev_m:
                out_clusters.append(("י", ""))
            elif prev_m == "" and len(out_clusters) >= 2:
                return None
            else:
                # Allow quiescent yod after shva/kamatz only for well-known forms like כְּלֵי / עֲלֵי, otherwise fail
                return None
        elif op == "collapse_defective_vav":
            if not out_clusters:
                return None
            prev_c, prev_m = out_clusters[-1]
            if "\u05bc" in payload and "\u05b9" not in payload:
                out_clusters[-1] = (prev_c, prev_m + "\u05bb")
            elif "\u05b9" in payload:
                # Closed unstressed or open cholam: place cholam/qamatz-qatan on preceding consonant
                clean_pm = re.sub(r"[\u05B9\u05BA\u05C7\u05BB]", "", prev_m)
                out_clusters[-1] = (prev_c, clean_pm + "\u05c7" if "ח" in prev_c else clean_pm + "\u05b9")
            else:
                return None

    out_clusters = _sanitize_double_vowels(out_clusters)
    cand = "".join(c + mk for c, mk in out_clusters)
    if not has_vowel(cand):
        return None
    if strip_nikud(cand) != strip_nikud(raw_token):
        return None
    if not matches_printer_vowels(raw_token, cand):
        return None
    return cand


def _vocalize_single_proclitic(proclitic: str, stem_clusters: list[tuple[str, str]]) -> str | None:
    """Vocalize a single Hebrew proclitic (ש/ו/ל/ב/כ/מ/ה/ד) before pointed stem clusters."""
    if not stem_clusters:
        return None
    fc, fm = stem_clusters[0]
    first_has_shva = "\u05b0" in fm
    if proclitic == "ש":
        if "\u05bc" not in fm and fc not in ("א", "ה", "ח", "ע", "ר"):
            stem_clusters[0] = (fc, "\u05bc" + fm)
        return "שׁ\u05b6"
    if proclitic == "ו":
        if fc == "י" and first_has_shva:
            stem_clusters[0] = (fc, fm.replace("\u05b0", ""))
            return "ו\u05b4"
        if fc in ("ב", "ו", "מ", "פ") or first_has_shva or ("\u05b0" in fm):
            return "ו\u05bc"
        return "ו\u05b0"
    if proclitic in ("ב", "ל", "כ"):
        base = f"{proclitic}\u05bc" if proclitic in ("ב", "כ") else proclitic
        if first_has_shva:
            return base + "\u05b4"
        return base + "\u05b0"
    if proclitic == "מ":
        if fc in ("א", "ה", "ח", "ע", "ר"):
            return "מ\u05b5"
        if "\u05bc" not in fm:
            stem_clusters[0] = (fc, "\u05bc" + fm)
        return "מ\u05b4"
    if proclitic == "ה":
        if fc in ("א", "ה", "ח", "ע", "ר"):
            return "ה\u05b8"
        if "\u05bc" not in fm:
            stem_clusters[0] = (fc, "\u05bc" + fm)
        return "ה\u05b7"
    if proclitic == "ד":
        if first_has_shva:
            if fc in ("ב", "ג", "ד", "כ", "פ", "ת") and "\u05bc" in fm:
                stem_clusters[0] = (fc, fm.replace("\u05bc", ""))
            return "דּ\u05b4"
        return "דּ\u05b0"
    return None


def project_proclitic_root_nikud(raw_token: str, pointed_stem: str) -> str | None:
    """
    When raw_token has one leading proclitic (ש/ו/ל/ב/כ/מ/ה/ד) absent from pointed_stem
    (e.g. שהפירו + הֵפֵרוּ -> שֶׁהֵפֵירוּ, ששתל + שָׁתַל -> שֶׁשָּׁתַל), project nikud onto the stem
    and prepend grammatical nikud on the proclitic while keeping exact consonants.
    """
    m = re.match(r"^([^א-ת\u05B0-\u05C7]*)(.+?)([^א-ת'\u05F3\u05B0-\u05C7]*)$", raw_token)
    if not m:
        return None
    lead, core, trail = m.groups()
    core_cons = strip_nikud(core)
    if len(core_cons) < 4 or core_cons[0] not in "שולבכמהד":
        return None

    m_p = re.match(r"^([^א-ת\u05B0-\u05C7]*)(.+?)([^א-ת'\u05F3\u05B0-\u05C7]*)$", clean_dicta_option(pointed_stem))
    p_core = m_p.group(2) if m_p else clean_dicta_option(pointed_stem)

    # First cluster of `core` is the proclitic (preserving any printer nikud check at end)
    core_cl = cluster_hebrew(core)
    if len(core_cl) < 4:
        return None
    proclitic_char = core_cl[0][0]
    sub_raw = "".join(c + mk for c, mk in core_cl[1:])
    proj_sub = project_nikud_onto_raw(sub_raw, p_core)
    if proj_sub is None:
        return None

    stem_cl = cluster_hebrew(proj_sub)
    p_vocal = _vocalize_single_proclitic(proclitic_char, stem_cl)
    if not p_vocal:
        return None
    out = f"{lead}{p_vocal}{''.join(c + mk for c, mk in stem_cl)}{trail}"
    if strip_nikud(out) != strip_nikud(raw_token) or not matches_printer_vowels(raw_token, out):
        return None
    return out


def load_overrides(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_ov = dict(data.get("word_overrides", {})) if isinstance(data, dict) else {}
    for k, v in raw_ov.items():
        if ht.strip_diacritics(str(k)) != ht.strip_diacritics(str(v)):
            raise ValueError(f"Consonant-lock violation in {path}: strip_diacritics({k!r}) != strip_diacritics({v!r})")
    return raw_ov


def prepare_dicta_hint(raw_text: str) -> tuple[str, list[tuple[int, int, str, str, bool]]]:
    """Expand vocalizable geresh stems while tracking exact raw character spans for Dicta submission."""
    raw_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", raw_text)]
    pieces: list[str] = []
    recs: list[tuple[int, int, str, str, bool]] = []
    cur = 0
    for rs, re_end, rtok in raw_spans:
        pieces.append(raw_text[cur:rs])
        cur = re_end
        htok, is_g = expand_geresh_for_hint(rtok)
        pieces.append(htok)
        recs.append((rs, re_end, rtok, htok, is_g))
    pieces.append(raw_text[cur:])
    return "".join(pieces), recs


def apply_dicta_response_to_raw(
    raw_text: str,
    recs: list[tuple[int, int, str, str, bool]],
    tokens: list[Any],
    overrides: dict[str, str],
) -> str:
    """Group Dicta response tokens by whitespace and project vowels safely onto exact raw_text consonants."""
    groups: list[list[dict[str, Any]]] = []
    cur_g: list[dict[str, Any]] = []
    for tok in tokens:
        if not isinstance(tok, dict):
            continue
        w = tok.get("word", "")
        if not w:
            continue
        if any(ch.isspace() for ch in w):
            for part in re.split(r"(\s+)", w):
                if not part:
                    continue
                if part.isspace():
                    if cur_g:
                        groups.append(cur_g)
                        cur_g = []
                else:
                    cur_g.append({**tok, "word": part})
        else:
            cur_g.append(tok)
    if cur_g:
        groups.append(cur_g)

    r_strs = [strip_nikud(r[3]) for r in recs]
    g_strs = [strip_nikud("".join(it.get("word", "") for it in g)) for g in groups]

    aligned_groups: list[list[dict[str, Any]]] = [[] for _ in recs]
    if g_strs == r_strs:
        aligned_groups = groups
    else:
        sm = difflib.SequenceMatcher(None, r_strs, g_strs, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag in ("equal", "replace") and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    aligned_groups[i1 + k] = groups[j1 + k]

    out_pieces: list[str] = []
    pos = 0
    for (rs, re_end, rtok, _, is_g), span_items in zip(recs, aligned_groups, strict=True):
        out_pieces.append(raw_text[pos:rs])
        pos = re_end
        if should_skip_token_nikud(rtok):
            out_pieces.append(rtok)
            continue
        opt_idxs = [k for k, it in enumerate(span_items) if not it.get("sep") and it.get("options")]
        chosen = None
        if len(opt_idxs) == 1:
            ki = opt_idxs[0]
            for raw_o in span_items[ki]["options"][:4]:
                o_str = raw_o[0] if isinstance(raw_o, list) else raw_o
                cand = "".join(
                    clean_dicta_option(str(o_str)) if k == ki else it.get("word", "") for k, it in enumerate(span_items)
                )
                proj = retruncate_pointed_geresh(rtok, cand) if is_g else project_nikud_onto_raw(rtok, cand)
                if proj:
                    chosen = proj
                    break
        if chosen is None:
            core = strip_nikud(rtok).strip(PUNCT_TRIM)
            if core in overrides:
                chosen = project_nikud_onto_raw(rtok, rtok.replace(core, overrides[core], 1))
        out_pieces.append(chosen or rtok)
    out_pieces.append(raw_text[pos:])
    cand = "".join(out_pieces)
    return cand if strip_nikud(cand) == strip_nikud(raw_text) else raw_text


def _check(cond: bool, msg: Any = "") -> None:
    if not cond:
        raise AssertionError(str(msg))


def _run_self_test() -> int:
    tests = [
        ("רוגזו", "רׇגְזוֹ", "רוֹגְזוֹ"),
        ("חנוכה", "חֲנֻכָּה", "חֲנוּכָּה"),
        ("שמתוקן", "שֶׁמְּתֻקָּן", "שֶׁמְּתוּקָּן"),
        ("ביקש", "בִּקֵּשׁ", "בִּיקֵּשׁ"),
        ("ירושלים", "יְרוּשָׁלִַם", "יְרוּשָׁלַיִם"),
        ("שלוה", "שַׁלְוָוה", "שַׁלְוָה"),
        ("שלוה,", "שַׁלְוָה", "שַׁלְוָה,"),
        ("עול", "עָוֶול", "עָוֶל"),
        ("פנוים", "פְּנוּיִים", "פְּנוּיִם"),
        ("בהֵלך", "בְּהֵלֶךְ", "בְּהֵלֶךְ"),
        ('"שטיינא"', '"שְׁטֵיינָא"', '"שְׁטֵיינָא"'),
        ("לעומת", "לְעֻמַּת", "לְעוּמַּת"),
        ("הוא", "הוּא", "הוּא"),
        ("לעסוק", "לַעֲסֹק", "לַעֲסוֹק"),
        ("והיינו", "וְ|הַיְנוּ", "וְהַיְינוּ"),
        ("ועכשיו", "וְעַכְשָׁו", "וְעַכְשָׁיו"),
    ]
    for raw, pointed, expected in tests:
        got = project_nikud_onto_raw(raw, pointed)
        _check(got == expected, f"Mismatch for ({raw!r}, {pointed!r}): got {got!r}, want {expected!r}")
    _check(should_skip_token_nikud("(יח:)") is True, "should_skip_token_nikud")

    # Printer vowel guard must reject wrong homograph option
    _check(project_nikud_onto_raw("בהֵלך", "בִּהֶלְךָ") is None, "printer vowel guard 1")
    _check(project_nikud_onto_raw("לעֵד,", "לְעַד,") is None, "printer vowel guard 2")

    # Geresh expand & retruncate tests
    _check(expand_geresh_for_hint("בחי'") == ("בחינת", True), "expand בחי'")
    _check(expand_geresh_for_hint("אפי'") == ("אפילו", True), "expand אפי'")
    _check(expand_geresh_for_hint("הי'") == ("היה", True), "expand הי'")
    _check(expand_geresh_for_hint("ה'") == ("ה'", False), "expand ה'")
    _check(expand_geresh_for_hint("הפי'") == ("הפי'", False), "expand הפי'")
    _check(retruncate_pointed_geresh("בחי'", "בְּחִינַת") == "בְּחִי'", "retruncate בחי'")
    _check(retruncate_pointed_geresh("אפי'", "אֲפִילּוּ") == "אֲפִי'", "retruncate אפי'")
    _check(retruncate_pointed_geresh("הי'", "הָיָה") == "הָיָ'", "retruncate הי'")
    _check(retruncate_pointed_geresh("שיהי'", "שֶׁיִּהְיֶה") == "שֶׁיִּהְיֶ'", "retruncate שיהי'")
    _check(retruncate_pointed_geresh("ראי'", "רְאָיָה") == "רְאָיָ'", "retruncate ראי'")

    # Maqaf separation, dual -ayim sanitization, Masoretic dechiq preservation, proclitic root projection
    _check(clean_sefaria_for_alignment("אֶת־דִּבָּתָם רָעָה").split() == ["אֶת", "דִּבָּתָם", "רָעָה"], "clean_sefaria maqaf")
    _check(project_nikud_onto_raw("מירושלים", "מִירוּשָׁלִָם") == "מִירוּשָׁלַיִם", "yerushalayim 1")
    _check(project_nikud_onto_raw("מירושלים", "מִירוּשָׁלִָים") == "מִירוּשָׁלַיִם", "yerushalayim 2")
    _check(project_nikud_onto_raw("ראש", "רֹּאשׁ") == "רֹּאשׁ", "rosh dechiq")
    _check(project_proclitic_root_nikud("שהפירו", "הֵפֵרוּ") == "שֶׁהֵפֵירוּ", "proclitic שהפירו")
    _check(project_proclitic_root_nikud("ששתל", "שָׁתַל") == "שֶׁשָּׁתַל", "proclitic ששתל")
    _check(project_proclitic_root_nikud("ונפזר", "נְפַזֵּר") == "וּנְפַזֵּר", "proclitic ונפזר")
    print("nikud_aligner self-test PASSED (all assertions green).")
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_self_test())
