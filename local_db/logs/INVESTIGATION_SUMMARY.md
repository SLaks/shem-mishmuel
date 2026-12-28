# Pipeline Failure & Investigation Log Summary

Total unique logged items: `3298` (`red_flag_pause`: `13`, `retry_required`: `199`, `investigate`: `2401`, `info`: `685`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `1038` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `external_or_unconfirmed_source` | `737` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `girsa_variant_detected` | `685` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `unresolved_vague_cue` | `276` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `unexpanded_rashei_tevos` | `159` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unmatched_citation_cue` | `138` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `canary_false_accept_rate_exceeded` | `36` | Logged pipeline anomaly. |
| `red_flag_pause` | `13` | Stop-the-line pause triggered by systemic error cluster, high failure/rejection rate, or Canary decoy failure. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `fetch_failed` | `3` | Logged pipeline anomaly. |
| `consonant_invariant_failed` | `1` | Logged pipeline anomaly. |
| `detector_gap` | `1` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |
| `missing_citation_audits` | `1` | Logged pipeline anomaly. |
| `missing_dicta_cache` | `1` | Logged pipeline anomaly. |
| `skipped_items` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `rejected_sefaria_autolink`** on `Shem MiShmuel, Shemot 13:4-6:1 -> Arakhin 14a:18`: Rejected upstream link (aud-cit-canary-cue-shemos-5682-02-s01-072): Negative Canary Decoy correctly rejected.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 5:1-13:7 -> Megillah 31b:4-5`: Accepted by stateless context-free verifier.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 8:1-17:7 -> Rashi on Exodus 18:10:1-2`: Accepted by stateless context-free verifier.
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5673-01:seg3 (מדרש אגדה)`: Unavailable primary source (unres-cit-cue-shemos-5673-01-s03-012): 'כבמדרש שאין לך מלאכה קשה כמלאכת הטיט' (מדרש אגדה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5674-02:seg1 (בעל הטורים, שמות א:א)`: Unavailable primary source (unres-cit-cue-shemos-5674-02-s01-029): 'בבעה"ט בני ישראל הבאים מצרימה ס"ת מילה, את יעקב איש ס"ת שבת, להורות שבשביל שתי מצות אלה נגאלו' (בעל הטורים, שמות א:א).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5674-03:seg1 (תלמוד בבלי, כריתות ה ע"ב)`: Unavailable primary source (unres-cit-cue-shemos-5674-03-s01-030): 'כבש"ס כריתות' (תלמוד בבלי, כריתות ה ע"ב).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5675-01:seg3 (שמות רבה מ"ח)`: Unavailable primary source (unres-cit-cue-shemos-5675-01-s03-034): 'במדרש לקמן פ' מ"ח הנזכר בסמוך מפרש קרא הנ"ל מונה מספר לכוכבים לכולם שמות יקרא דקאי על המלאכים' (שמות רבה מ"ח).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5675-03:seg1 (הרמב"ן)`: Unavailable primary source (unres-cit-cue-shemos-5675-03-s01-037): 'הרמב"ן הד' מאות שנה סיימו מקודם שלשים שנה, והשלשים שנה הי' מה שנתוסף עליהם בחטאם' (הרמב"ן).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5676-01:seg5 (שמות רבה)`: Unavailable primary source (unres-cit-cue-shemos-5676-01-s05-041): 'שהם בעצמם הפרו מצות מילה' (שמות רבה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5676-05:seg1 (שמות רבה)`: Unavailable primary source (unres-cit-cue-shemos-5676-05-s01-048): 'במדרש בפסוק שלח נא ביד תשלח משמע דאם הי' שולח מלאך להוציאם הי' מרוצה' (שמות רבה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5677-01:seg5 (רש"י על שמות א:א)`: Unavailable primary source (unres-cit-cue-shemos-5677-01-s05-056): 'ורש"י מיירי מהריצוי של כלל ישראל שמקביל לזה השבעים נפש ע"כ מביא קרא דישעי' לכולם בשם יקרא' (רש"י על שמות א:א).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5677-01:seg7 (רש"י שמואל א ט:יז)`: Unavailable primary source (unres-cit-cue-shemos-5677-01-s07-061): 'כברש"י בפסוק זה יעצור בעמי' (רש"י שמואל א ט:יז).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5678-01:seg2 (מדרש חז"ל)`: Unavailable primary source (unres-cit-cue-shemos-5678-01-s02-067): 'כבמדרש שנקרא זה בירור עסקיו' (מדרש חז"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5683-01:seg3 (מדרש רבה)`: Unavailable primary source (unres-cit-cue-shemos-5683-01-s03-073): 'המדרש הנ"ל שהיו קשים כנגד או"ה כחיות אבל אצל הקב"ה היו כיונה תמה' (מדרש רבה).
- **[INVESTIGATE] `rejected_sefaria_autolink`** on `Shem MiShmuel, Shemot 4:19-21:1 -> Avodah Zarah 18b:8`: Rejected upstream link (aud-cit-canary-cue-shemos-5673-05-s01-014): Negative Canary Decoy correctly rejected.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 5:1-13:7 -> Megillah 31b:4-5`: Accepted by stateless context-free verifier.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 8:1-17:15 -> Sha'ar HaKavanot, Sermons on Sabbath Night Kiddush 1:2:15`: Accepted by stateless context-free verifier.
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5671-02:seg1 (שמות רבה)`: Unavailable primary source (unres-cit-cue-shemos-5671-02-s01-004): 'ובשמות רבה שכל זמן שאחד מיורדי מצרים הי' קיים לא הי' שעבוד בישראל' (שמות רבה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5671-03:seg1 (כתבי מהר"ל)`: Unavailable primary source (unres-cit-cue-shemos-5671-03-s01-007): 'שהמהר"ל כתב שמעלת הבכורה היא שא"צ לאחיו שהרי הי' בעולם טרם צאת אחיו להעולם, ולכך יוסף הצדיק שהי' במצרים יחידי ולא הי' צריך סיוע מאחיו לכן לו ניתנה מעלת הבכורה עכתדה"ק' (כתבי מהר"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5674-04:seg1 (כתבי האר"י)`: Unavailable primary source (unres-cit-cue-shemos-5674-04-s01-026): 'אר"י ומשם עתידין ליגאל' (כתבי האר"י).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `shemos-5678-01:seg8 (ליקוטי תורה, פרשת בראשית)`: Unavailable primary source (unres-cit-cue-shemos-5678-01-s08-054): 'בליקוטי התורה בראשית שמאחר שהשי"ת אמר כי ביום אכלך ממנו שוב הי' מוכרח לאכול' (ליקוטי תורה, פרשת בראשית).
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 5:1-13:7 -> Megillah 31b:4`: המקור במגילה ל״א ע״ב ולא בע״א, והמשך עגלה משולשת בסמוך.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Shemot 8:1-17:7 -> Rashi on Exodus 18:10:1`: ברש״י כתוב אומה קשה, ופירוש מלך קשה מופיע בדיבור הסמוך.
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 12 similar 'importable_unresolved_already_in_sqlite_needs_recheck' error(s) matching 'Unresolved work '<str>' classified as already_in_sqlite_needs_recheck (<N> non-oral citation(s)); run Step 6C fetch/apply.'
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 12 similar 'importable_unresolved_already_in_sqlite_needs_recheck' error(s) matching 'Unresolved work '<str>' classified as already_in_sqlite_needs_recheck (<N> non-oral citation(s)); run Step 6C fetch/apply.'
