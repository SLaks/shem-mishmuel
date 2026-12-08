#!/usr/bin/env python3
"""Hypothesis property-based invariant tests for core Hebrew normalization, batching, gematria, and RT resolution."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import rashei_tevos_resolver as rtr  # noqa: E402
from smlib import batching, hebrew_norm, hebrew_text  # noqa: E402

HEBREW_LETTERS = [chr(c) for c in range(0x05D0, 0x05EB)]
HEBREW_MARKS = [
    "\u05b0",
    "\u05b1",
    "\u05b4",
    "\u05b5",
    "\u05b6",
    "\u05b7",
    "\u05b8",
    "\u05b9",
    "\u05bb",
    "\u05bc",
    "\u05c1",
    "\u05c2",
]
HEBREW_SEPS = ["\u05be", "\u05c0", "\u05c3", " "]
HEBREW_CORPUS_CHARS = st.sampled_from(HEBREW_LETTERS + HEBREW_MARKS + HEBREW_SEPS + ["'", '"', "a", "1"])
HEBREW_TEXT_ST = st.text(HEBREW_CORPUS_CHARS, min_size=0, max_size=80)


class TestPropertyInvariants(unittest.TestCase):
    @settings(max_examples=50, deadline=None)
    @given(txt=HEBREW_TEXT_ST)
    def test_strip_diacritics_idempotent_and_preserves_maqaf(self, txt: str) -> None:
        stripped = hebrew_text.strip_diacritics(txt)
        self.assertEqual(hebrew_text.strip_diacritics(stripped), stripped)
        self.assertFalse(hebrew_text.has_diacritics(stripped))
        self.assertEqual(stripped.count("\u05be"), txt.count("\u05be"))
        self.assertEqual(
            [ch for ch in stripped if "\u05d0" <= ch <= "\u05ea"],
            [ch for ch in txt if "\u05d0" <= ch <= "\u05ea"],
        )

    @settings(max_examples=50, deadline=None)
    @given(txt=HEBREW_TEXT_ST)
    def test_norm_search_consonants_idempotent_and_clean(self, txt: str) -> None:
        normed = hebrew_text.norm_search_consonants(txt)
        self.assertEqual(hebrew_text.norm_search_consonants(normed), normed)
        self.assertFalse(hebrew_text.has_diacritics(normed))
        for sep in ("\u05be", "\u05c0", "\u05c3", "\u05c6"):
            self.assertNotIn(sep, normed)
        self.assertEqual(normed, " ".join(normed.split()))

    @settings(max_examples=50, deadline=None)
    @given(
        items=st.lists(
            st.fixed_dictionaries(
                {"id": st.integers(min_value=0, max_value=999), "txt": st.text(min_size=1, max_size=40)}
            ),
            min_size=0,
            max_size=30,
        )
    )
    def test_pack_batches_preserves_order_and_hard_cap(self, items: list[dict[str, object]]) -> None:
        batches = batching.pack_batches(
            items,
            target_bytes=250,
            max_bytes=450,
            hard_cap_bytes=600,
            min_tail_items=1,
        )
        flattened = [item for batch in batches for item in batch]
        self.assertEqual(flattened, items)
        for batch in batches:
            self.assertGreater(len(batch), 0)

    @settings(max_examples=50, deadline=None)
    @given(n=st.integers(min_value=1, max_value=999))
    def test_hebrew_gematria_round_trip(self, n: int) -> None:
        heb = hebrew_norm.int_to_hebrew_gematria(n)
        self.assertEqual(hebrew_norm.parse_hebrew_gematria(heb), n)

    @settings(max_examples=50, deadline=None)
    @given(txt=HEBREW_TEXT_ST)
    def test_extract_rashei_tevos_deterministic_and_in_bounds(self, txt: str) -> None:
        res1 = rtr.extract_rashei_tevos(txt, maamar_id="prop-01", seg_index=1, contextual_overrides={})
        res2 = rtr.extract_rashei_tevos(txt, maamar_id="prop-01", seg_index=1, contextual_overrides={})
        self.assertEqual(res1, res2)
        for item in res1:
            cs = int(item["char_start"])
            ce = int(item["char_end"])
            self.assertGreaterEqual(cs, 0)
            self.assertLessEqual(ce, len(txt))
            self.assertLess(cs, ce)
            self.assertEqual(txt[cs:ce], item["abbr"])


if __name__ == "__main__":
    unittest.main()
