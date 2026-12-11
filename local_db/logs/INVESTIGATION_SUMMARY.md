# Pipeline Failure & Investigation Log Summary

Total unique logged items: `2395` (`retry_required`: `199`, `investigate`: `1610`, `info`: `586`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `864` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `586` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `311` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unexpanded_rashei_tevos` | `159` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unresolved_vague_cue` | `150` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `unmatched_citation_cue` | `112` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `fetch_failed` | `3` | Logged pipeline anomaly. |
| `consonant_invariant_failed` | `1` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |
| `missing_dicta_cache` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5678-02:seg2@16`: Vague cue 'איתא בספה"ק' pending Sefaria resolution: "נראה לפרש דהנה איתא בספה"ק דכל ענין יוסף שציער את אחיו מתחילה ועד סוף הי' כוונתו "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5678-02:seg3@11`: Vague cue 'איתא בספה"ק' pending Sefaria resolution: "ונראה דהנה איתא בספה"ק שכל ענין השבטים בענין יוסף הי' מחמת שחשבוהו לרודף אותם"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5678-02:seg5@137`: Vague cue 'דכתבו המפרשים' pending Sefaria resolution: "' רוצה עוד מהם דכתבו המפרשים דכל ענין העלילה הי' כדי לבודקם באהבת בנימין ומעתה הלוא"
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-01:seg7@202`: Non-exempt gershayim acronym 'לקב"ה' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-01:seg7@290`: Non-exempt gershayim acronym 'דכנ"י' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg1@246`: Non-exempt gershayim acronym 'למ"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg1@392`: Non-exempt gershayim acronym 'למ"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg1@429`: Non-exempt gershayim acronym 'מלה"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg1@435`: Non-exempt gershayim acronym 'זל"ז' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg2@146`: Non-exempt gershayim acronym 'רשבנ"א' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg4@90`: Non-exempt gershayim acronym 'ממה"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5679-02:seg5@367`: Vague cue 'חכמי האמת' pending Sefaria resolution: " כמו שבא בספרי חכמי האמת בכוונה עשה שלא יהי' אפי' מלאך שמה:"
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg5@97`: Non-exempt gershayim acronym 'מט"ט' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-02:seg5@232`: Non-exempt gershayim acronym 'וב"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5679-03:seg1@537`: Non-exempt gershayim acronym 'מדהשי"ת' missing from rashei_tevos[].
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5679-04:seg2@331`: Vague cue 'כידוע בחכמי האמת' pending Sefaria resolution: " שהי' נצמח מזה כידוע בחכמי האמת מענין יעקב ויוסף, ומ"מ לא השגיח על אבידת כל אלה, והכל "
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayigash-5680-01:seg3 (אגלי טל (רבי אברהם בורנשטיין מסוכטשוב))`: Unavailable primary source (unres-cit-vayigash-5680-01-13): 'אגלי טל' (אגלי טל (רבי אברהם בורנשטיין מסוכטשוב)).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5680-01:seg3@471`: Vague cue 'האריז"ל' pending Sefaria resolution: "דהיינו הך שכתב האריז"ל דעיקר תשובה הוא עסק התורה, ולשון עסק התורה בודאי הפירו"
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5680-01:seg3@329`: Non-exempt gershayim acronym 'הרמ"ח' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5681-01:seg4@713`: Non-exempt gershayim acronym 'זב"ז' missing from rashei_tevos[].
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayigash-5681-02:seg1 (אגלי טל (רבי אברהם בורנשטיין מסוכטשוב))`: Unavailable primary source (unres-cit-vayigash-5681-02-14): 'אגלי טל' (אגלי טל (רבי אברהם בורנשטיין מסוכטשוב)).
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5681-02:seg1@365`: Non-exempt gershayim acronym 'מ"ק' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5681-03:seg1@44`: Non-exempt gershayim acronym 'אמ"צ' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `vayigash-5681-03:seg1@619`: Non-exempt gershayim acronym 'אמ"צ' missing from rashei_tevos[].
- **[INVESTIGATE] `missing_dicta_cache`** on `48_shards`: 48 shard(s) lack local_db/nakdan_ktivmale_cache JSON (first: ['vayigash-5671-01', 'vayigash-5671-02', 'vayigash-5671-03', 'vayigash-5671-04', 'vayigash-5672-01']); Layer 4 morph sieve skipped without Dicta cache.
