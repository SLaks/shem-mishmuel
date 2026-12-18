# Pipeline Failure & Investigation Log Summary

Total unique logged items: `2759` (`red_flag_pause`: `3`, `retry_required`: `199`, `investigate`: `1955`, `info`: `602`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `917` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `602` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `528` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unresolved_vague_cue` | `191` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `unexpanded_rashei_tevos` | `159` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unmatched_citation_cue` | `125` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `canary_false_accept_rate_exceeded` | `19` | Logged pipeline anomaly. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `fetch_failed` | `3` | Logged pipeline anomaly. |
| `red_flag_pause` | `3` | Stop-the-line pause triggered by systemic error cluster, high failure/rejection rate, or Canary decoy failure. |
| `consonant_invariant_failed` | `1` | Logged pipeline anomaly. |
| `detector_gap` | `1` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |
| `missing_dicta_cache` | `1` | Logged pipeline anomaly. |
| `skipped_items` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5676-03:seg7 (הרמב״ם)`: Unavailable primary source (unres-cit-cue-vaeschanan-5676-03-s07-049): 'כמ"ש הרמב"ם' (הרמב״ם).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5676-03:seg7 (הרמב״ן)`: Unavailable primary source (unres-cit-cue-vaeschanan-5676-03-s07-050): 'והרמב"ן' (הרמב״ן).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5676-03:seg10 (אור החיים על בראשית)`: Unavailable primary source (unres-cit-cue-vaeschanan-5676-03-s10-052): 'האור החיים שכל הבריאה היתה רק לשבעת הימים אלו לא היתה נבראה מחדש היתה חוזרת לאפס המוחלט, אלא שנבראה מחדש' (אור החיים על בראשית).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5676-03:seg10 (תלמוד בבלי פסחים סח)`: Unavailable primary source (unres-cit-cue-vaeschanan-5676-03-s10-053): 'כבש"ס פסחים (ס"ח' (תלמוד בבלי פסחים סח).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-01:seg3 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-01-s03-062): 'בזוה"ק ובוידוי ק"ש שעל המטה בסידור האר"י ז"ל שבביטול ק"ש פוגם בהא האחרונה]' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-01:seg4 (רש״י על בראשית מח כב)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-01-s04-063): 'שפירש"י בחכמתי ותפלתי' (רש״י על בראשית מח כב).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-01:seg7 (מדרש דברים רבה פרשה ב)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-01-s07-064): 'במדרש שתפלה נקראת בעשרה לשונות והעשירי שבכולם הוא תחנונים' (מדרש דברים רבה פרשה ב).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-01:seg16 (תנא דבי אליהו)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-01-s16-067): 'התדב"א שבשבת אדם מתרצה עם בניו וב"ב' (תנא דבי אליהו).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-02:seg3 (פירוש רש״י)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-02-s03-069): 'פירש"י למבקשי חכמה' (פירוש רש״י).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-02:seg8 (זוהר הקדוש חלק ג צג עמוד ב וצד)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-02-s08-073): 'בזוה"ק ח"ג (צ"ג: וצ"ד' (זוהר הקדוש חלק ג צג עמוד ב וצד).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-03:seg2 (רשי על ראש השנה כח עמוד א)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-03-s02-074): 'ופירש"י אלא לעול על צואריהם ניתנו' (רשי על ראש השנה כח עמוד א).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-04:seg1 (זוהר הקדוש פרשת מצורע)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-04-s01-075): 'הזוה"ק במצורע הדופק על הפתח שמושיטין לו מבוקשו לחוץ' (זוהר הקדוש פרשת מצורע).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5677-04:seg1 (פירוש הרמבן על התורה)`: Unavailable primary source (unres-cit-cue-vaeschanan-5677-04-s01-076): 'רמב"ן שמה' (פירוש הרמבן על התורה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5678-02:seg3 (ספר הכוזרי)`: Unavailable primary source (unres-cit-cue-vaeschanan-5678-02-s03-083): 'הכוזרי בטומאת נגעים במאמר ב' סי' ס"ב' (ספר הכוזרי).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5678-02:seg10 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vaeschanan-5678-02-s10-086): 'כבזוה"ק שמדבר שאדם בורח בחיצוניות בא לעומתו בקדושה' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5679-01:seg3 (זוהר הקדוש פרשת נח דף עו)`: Unavailable primary source (unres-cit-cue-vaeschanan-5679-01-s03-087): 'ובזוה"ק (נח ע"ו' (זוהר הקדוש פרשת נח דף עו).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5679-02:seg1 (מדרש)`: Unavailable primary source (unres-cit-cue-vaeschanan-5679-02-s01-089): 'כבמדרש, ורצונם תמיד לבלע ולהשחית' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5679-03:seg2 (מדרש חזל)`: Unavailable primary source (unres-cit-cue-vaeschanan-5679-03-s02-091): 'רשב"א משל לאדם שהביא שתי ספינות וקשרם בהוגנים ובעשתות ובנה עליהם פלטורין כל זמן שהספינות קשורות פלטורין קיימים וכו'' (מדרש חזל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5680-01:seg4 (ליקוטי תורה להאריז״ל, פרשת שופטים)`: Unavailable primary source (unres-cit-cue-vaeschanan-5680-01-s04-092): 'בליקוטי תורה מהאריז"ל בפ' שופטים וז"ל דע כי כל זרעו של הבל כולם נתחייבו מיתה ולכן הרגו קין להבל, ואמנם משה הרג המצרי [שהוא גלגול קין] קודם זמנו להעלותו ע"י שם מ"ב וחטא בזה ונתחייב גלות כמש"ה ושמתי לך מקום אשר ינוס שמה אותיות משה עכ"ל' (ליקוטי תורה להאריז״ל, פרשת שופטים).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5680-01:seg4 (רמב״ם, הלכות מלכים פרק ט הלכה יד)`: Unavailable primary source (unres-cit-cue-vaeschanan-5680-01-s04-093): 'כמ"ש הרמב"ם בפ"ט מה' מלכים הל' י"ד' (רמב״ם, הלכות מלכים פרק ט הלכה יד).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5680-01:seg15 (מדרש)`: Unavailable primary source (unres-cit-cue-vaeschanan-5680-01-s15-097): 'המדרש אליך ולא לאומה"ע' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5680-01:seg17 (רמבן על התורה)`: Unavailable primary source (unres-cit-cue-vaeschanan-5680-01-s17-098): 'הרמב"ן שאפי' מציאות גרועה כעפר לא הי' חושב א"ע' (רמבן על התורה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vaeschanan-5680-01:seg21 (מדרש רבה)`: Unavailable primary source (unres-cit-cue-vaeschanan-5680-01-s21-099): 'המדרש נמי הי' למשה ענין קליטה על הבאר דומה לעיר מקלט' (מדרש רבה).
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 8 similar 'undischarged_tier1_obligation' error(s) matching 'Undischarged Tier <N> obligation: {'<str>': '<str>', '<str>': <N>, '<str>': <N>, '<str>': <N>, '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': ['<str>'], '<str>': '', '<str>': False, '<str>': '<str>'}'
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 6 similar 'undischarged_tier1_obligation' error(s) matching 'Undischarged Tier <N> obligation: {'<str>': '<str>', '<str>': <N>, '<str>': <N>, '<str>': <N>, '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '', '<str>': [], '<str>': '', '<str>': False, '<str>': '<str>'}'
