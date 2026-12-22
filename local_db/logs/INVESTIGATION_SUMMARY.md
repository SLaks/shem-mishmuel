# Pipeline Failure & Investigation Log Summary

Total unique logged items: `3043` (`red_flag_pause`: `7`, `retry_required`: `199`, `investigate`: `2213`, `info`: `624`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `986` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `external_or_unconfirmed_source` | `634` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `girsa_variant_detected` | `624` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `unresolved_vague_cue` | `250` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `unexpanded_rashei_tevos` | `159` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unmatched_citation_cue` | `132` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `canary_false_accept_rate_exceeded` | `36` | Logged pipeline anomaly. |
| `red_flag_pause` | `7` | Stop-the-line pause triggered by systemic error cluster, high failure/rejection rate, or Canary decoy failure. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `fetch_failed` | `3` | Logged pipeline anomaly. |
| `consonant_invariant_failed` | `1` | Logged pipeline anomaly. |
| `detector_gap` | `1` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |
| `missing_dicta_cache` | `1` | Logged pipeline anomaly. |
| `skipped_items` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5677-01:seg13 (רמב"ן על שמות)`: Unavailable primary source (unres-cit-cue-vayechi-5677-01-s13-212): 'הרמב"ן והא"ע שבאותו רגע שהי' המצרים טובעים בים, עדיין הי' ישראל עוברים בים ביבשה, ואותו הים הי' מים לזה ויבשה לזה, וזה הי' עיקר הקישוי שבקריעת י"ס' (רמב"ן על שמות).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5677-01:seg13 (מדרש (שמות רבה))`: Unavailable primary source (unres-cit-cue-vayechi-5677-01-s13-213): 'וכבמדרש שע"ז הי' עיקר הקטרוג מה נשתנו אלו מאלו, או שכולם ינצלו או שכולם יטבעו, ודוגמא' (מדרש (שמות רבה)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5677-01:seg16 (תרגום)`: Unavailable primary source (unres-cit-cue-vayechi-5677-01-s16-216): 'ובתרגום דאוליד יעקב וזן יוסף לעלמין, ששניהם' (תרגום).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5677-02:seg8 (רש"י על פרשת ויחי)`: Unavailable primary source (unres-cit-cue-vayechi-5677-02-s08-227): 'כברש"י בפרשה' (רש"י על פרשת ויחי).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5677-02:seg8 (מדרש)`: Unavailable primary source (unres-cit-cue-vayechi-5677-02-s08-228): 'כבמדרש' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5678-01:seg6 (שמות רבה א׳)`: Unavailable primary source (unres-cit-cue-vayechi-5678-01-s06-239): 'ובמדרש ריש שמות השוון כולם ליעקב שכולם צדיקים כיוצא בו, ועוד שם ואלה הוסיף שבח על השבעים נפש שנאמרו למעלה שכולם הי' צדיקים' (שמות רבה א׳).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5678-01:seg13 (מדרש על בריאת הארץ והשינה)`: Unavailable primary source (unres-cit-cue-vayechi-5678-01-s13-246): 'שבמדרש שהארץ אמרה להקב"ה אין בי כח לזון את בריותיך אמר הקב"ה פלגא עלי דהוא שינה' (מדרש על בריאת הארץ והשינה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5678-02:seg3 (זוהר הקדוש ח"ג ו.)`: Unavailable primary source (unres-cit-cue-vayechi-5678-02-s03-252): 'הזוה"ק ח"ג (ו' (זוהר הקדוש ח"ג ו.).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5678-02:seg4 (רש"י שמואל א כח:טו)`: Unavailable primary source (unres-cit-cue-vayechi-5678-02-s04-253): 'רש"י שמואל א' כ"ח ט"ו' (רש"י שמואל א כח:טו).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5679-01:seg11 (מדרש רבה שמות בא)`: Unavailable primary source (unres-cit-cue-vayechi-5679-01-s11-262): 'המדרש שלהי פרשת בא דיום הראשון של פסח ויום שביעי של פסח שניהם איקרי שבת' (מדרש רבה שמות בא).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5679-01:seg11 (מדרש)`: Unavailable primary source (unres-cit-cue-vayechi-5679-01-s11-264): 'המדרש שיום' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5679-01:seg13 (מדרש)`: Unavailable primary source (unres-cit-cue-vayechi-5679-01-s13-266): 'במדרש שאמרה' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5680-01:seg5 (תרגום)`: Unavailable primary source (unres-cit-cue-vayechi-5680-01-s05-269): 'ובתרגום דאוליד' (תרגום).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-01:seg4 (רמב"ן על בראשית)`: Unavailable primary source (unres-cit-cue-vayechi-5681-01-s04-274): 'כמ"ש הרמב"ן כי גופו הי' צריך זיכוך, וגופו של יעקב לא הי' צריך לכך ונטמן במערת המכפלה ונפשו עלתה ונדבקה עם נפשות אבותיו' (רמב"ן על בראשית).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-02:seg6 (מועד קטן ט ע״ב)`: Unavailable primary source (unres-cit-cue-vayechi-5681-02-s06-281): 'שבש"ס מ"ק (ט:) בהנהו תנאי דשלח להו רשב"י את בנו דלברכוהו וכל הברכות א"ל בלשון שהי' נראה בשטחיות הדברים שהם קללות עד שבא אצל אביו ואמר לא מבעיא דבריכי לא ברכן אבל צעורי צעורן אמר לי' הנך כולי ברכתא נינהו וכו'' (מועד קטן ט ע״ב).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-02:seg8 (זוהר ח״ב כ״ו ע״א)`: Unavailable primary source (unres-cit-cue-vayechi-5681-02-s08-283): 'הזוה"ק ח"ב (כ"ו' (זוהר ח״ב כ״ו ע״א).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-02:seg9 (אבן עזרא)`: Unavailable primary source (unres-cit-cue-vayechi-5681-02-s09-284): 'הא"ע לגודל חכמתו הי' יכול לחיות כשעה חדא ולא יצא נפשו מגודל יראת ה', עכ"ד' (אבן עזרא).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-03:seg2 (רמב"ן)`: Unavailable primary source (unres-cit-cue-vayechi-5681-03-s02-286): 'ונתיישבו שזה שיוסף מרחקם הוא מחמת סיבת הגלות שמאחר שיוסף הוא המושל' (רמב"ן).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5682-01:seg2 (אבי אדמו"ר זצללה"ה)`: Unavailable primary source (unres-cit-cue-vayechi-5682-01-s02-287): 'אבי אדמו"ר זצללה"ה בכל ענין הגלות שהי' עצה עמוקה של אותו צדיק הקבור בחברון' (אבי אדמו"ר זצללה"ה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5682-02:seg6 (מדרש)`: Unavailable primary source (unres-cit-cue-vayechi-5682-02-s06-289): 'עילה אותו' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5683-01:seg2 (נצח ישראל (מהר"ל))`: Unavailable primary source (unres-cit-cue-vayechi-5683-01-s02-291): 'כי בלעדי זה שישראל מפוזרים ברוחם ובדעותיהם לא הי' נחשב גלות כלל' (נצח ישראל (מהר"ל)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5684-01:seg8 (תנא דבי אליהו)`: Unavailable primary source (unres-cit-cue-vayechi-5684-01-s08-298): 'ובתנד"א שהי' בכל י"ז שנים אלו במצרים כמו בעוה"ב' (תנא דבי אליהו).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5684-02:seg2 (מדרש רבה)`: Unavailable primary source (unres-cit-cue-vayechi-5684-02-s02-301): 'במדרש שהי' הדבר משולח עם כל מכה ומכה' (מדרש רבה).
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 32 similar 'undischarged_tier1_obligation' error(s) matching 'Undischarged Tier <N> obligation: {'<str>': '<str>', '<str>': <N>, '<str>': <N>, '<str>': <N>, '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '', '<str>': [], '<str>': '', '<str>': False, '<str>': '<str>'}'
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 5 similar 'undischarged_tier1_obligation' error(s) matching 'Undischarged Tier <N> obligation: {'<str>': '<str>', '<str>': <N>, '<str>': <N>, '<str>': <N>, '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': ['<str>', '<str>', '<str>'], '<str>': '', '<str>': False, '<str>': '<str>'}'
