# 62 — Vayigash 26-Item Systemic Fixes: Gematria Thousands, Unbalanced Brackets, Quote-Only Parallels, Tanach Commentary Shadow & Rabbinic Nikud Rules

## Summary

Resolves all `7` systemic defect classes surfaced by the 26-item Vayigash user report (`vayigash-5678-01`, `vayigash-5672-03`):

1. **Hebrew Gematria Thousands & Otzaria Parallel Chunk Labels**: Fixes `int_to_hebrew_gematria()` in [hebrew_norm.py](../../scripts/smlib/hebrew_norm.py) to format `1000..9999` with a thousands prefix (`2115 -> ב׳קט״ו`) instead of repeating `ת` indefinitely (`תתתתתקט״ו`), stops emitting `(קטע ...)` chunk labels in [ingest_otzaria_parallels.py](../../scripts/ingest_otzaria_parallels.py) and [external_source_resolver.py](../../scripts/external_source_resolver.py), strips residual `(קטע ...)`/`#N` suffixes at parallel merge time in [parallel_retriever.py](../../scripts/parallel_retriever.py), and extends both [validate_data.py](../../scripts/validate_data.py) and [ingest_user_report.py](../../scripts/ingest_user_report.py) to enforce the check on `parallels` as well as `citations`.
2. **Quote-Only Parallel Rejection**: Adds `is_quote_only_parallel()` in [citation_matcher.py](../../scripts/smlib/citation_matcher.py) and wires it into [parallel_retriever.py](../../scripts/parallel_retriever.py), [ingest_user_report.py](../../scripts/ingest_user_report.py), and [subagent-prompts.md](../../.agents/skills/shem-mishmuel-pipeline/references/subagent-prompts.md) so sources that merely quote an already-cited Midrash or Gemara without adding original insight (such as `Reshit Chokhmah` quoting `Bereshit Rabbah 93:10`) are rejected.
3. **Unbalanced Bracket/Parenthesis Span Clipping**: Hardens `close_citation_spans()` in [citation_matcher.py](../../scripts/smlib/citation_matcher.py) to clip anchors that overshoot past a closing `]` or `)` or swallow an unclosed `[` or `(` (e.g., `לעבד נמכר יוסף ע"י קנאת אחיו] יכשל` -> `לעבד נמכר יוסף ע"י קנאת אחיו`), and adds `unbalanced_bracket_spans` tracking to [ingest_user_report.py](../../scripts/ingest_user_report.py).
4. **Tanach Commentary Shadow Detection**: Extends `score_work_authority_match()` in [citation_scorer.py](../../scripts/smlib/citation_scorer.py) to flag `SUPERCOMMENTARY_OVER_BASE` when a Rishon/Acharon Tanach commentary (`Ibn Ezra on Proverbs 21:2:2`) shadows an uncued direct Tanach quote (`כל דרך איש ישר בעיניו`) that matches the base verse (`Proverbs 21:2`) verbatim.
5. **Generalized Hebrew Phonological Impossibility Guard & Adaptive Nikud Learning**: Replaces word-specific nikud rules with two general mechanisms:
   - Word-agnostic phonological laws via `is_phonologically_impossible_nikud()` in [hebrew_norm.py](../../scripts/smlib/hebrew_norm.py) (word-initial guttural + simple shva `^[אהחע]\u05B0`, post-`שֶׁ` guttural shva `שֶׁהְי`, `מֶה` before any non-guttural, `כַּמֶּה` segol, and garbled patach-before-unpointed-vav), enforced as Structural Guardrail `#6` in [repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py) and monitored by [ingest_user_report.py](../../scripts/ingest_user_report.py).
   - Two new adaptive learning tables under the `"nikud"` pipeline in [adaptive_learning.py](../../scripts/smlib/adaptive_learning.py) (`learned_malformed_repairs` and `learned_unigram_canonicals`), plus `record_nikud_repair_feedback()`, `mine_corpus_nikud_consensus()` (`--mine-nikud-consensus`), and proclitic-aware `learned_bigram_overrides` matching in [repair_nikud_and_homographs.py](../../scripts/repair_nikud_and_homographs.py).

## Details

### Root Causes & Sibling Quantification

Running `ingest_user_report.py --audit-process` and a targeted corpus sweep across all `286` shards revealed that the 26 reported defects clustered into systemic pipeline gaps rather than isolated shard errors:

- **Otzaria `(קטע ...)` chunk leaks on parallels (`12` shards with `תתת...`)**: `validate_data.py` and `ingest_user_report.py` previously checked `(קטע ...)` only on `citations`, allowing `Otzaria:מדרש רבה חומש בראשית#2115` (`מדרש רבה חומש בראשית (קטע תתתתתקט״ו)`) and `11` sibling parallels (up to ten repeated `ת` characters for `#4206`) to pass unnoticed.
- **Unbalanced bracket/parenthesis spans (`42` citations)**: `close_citation_spans()` trimmed trailing stopwords and punctuation but did not stop at unmatched `]`/`[`/`)`/`(` boundaries, allowing inline `[פירש"י ...]` citations to overshoot past `]` into the surrounding Gemara text.
- **Quote-only parallels**: `parallel_retriever.py` checked minimum word count (`>= 3`) and circularity/chronology, but did not verify that a parallel excerpt added original content beyond quoting an already-cited Midrash or Gemara in the same segment.
- **Tanach commentary shadows**: `SUPERCOMMENTARY_OVER_BASE` in `citation_scorer.py` only fired for `TIER_EARLY_ACHARONIM` on Zohar, Midrash Rabbah, and Mishneh Torah, missing Rishon Tanach commentaries (`Ibn Ezra on Proverbs 21:2:2`) shadowing uncued direct Tanach quotes.
- **Rabbinic nikud traps (`80+` corpus hits)**: Defective plural `כחות` (`כְּחַוֹת` -> `כֹּחוֹת`), `מֶה שׁ...` (`מַה`), `כַּמֶּה` (`כַּמָּה`), `מִטָּעַם` (`מִטַּעַם`), `מֵאוּמָה` (`מְאוּמָה`), and garbled vocalizations (`כְּבַּוד`, `מֵעוֹלִם`, `שֶׁהְיוּ`, `חְשָׁךְ`, `מִתֹּנֶת`) lacked declarative guardrails in `local_db/rabbinic_nikud_rules.json`.

### Regression Coverage

All five systemic safeguards are locked by offline unit tests in [test_vayigash_26_systemic_fixes.py](../../tests/python/test_vayigash_26_systemic_fixes.py).
