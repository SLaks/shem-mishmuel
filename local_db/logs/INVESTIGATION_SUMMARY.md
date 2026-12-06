# Pipeline Failure & Investigation Log Summary

Total unique logged items: `1889` (`retry_required`: `45`, `investigate`: `1263`, `info`: `581`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `803` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `581` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `301` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unmatched_citation_cue` | `101` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `unresolved_vague_cue` | `58` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5672-01:seg7 (כתבי האר"י)`: Unavailable primary source (unres-cit-cue-vayeshev-5672-01-s07-098): 'האר"י אלמלא חטאו ישראל' (כתבי האר"י).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5673-01:seg2 (מהר"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5673-01-s02-102): 'בענינים העקרים אין לומר שהי' שום דבר מקרה' (מהר"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5674-01:seg4 (מדרש אגדה)`: Unavailable primary source (unres-cit-cue-vayeshev-5674-01-s04-107): 'שהי' שם כתוב מונח בפיו והי' מכריז ואומר אנכי ולא יהי' לך' (מדרש אגדה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5674-01:seg11 (מהר"ל מפראג)`: Unavailable primary source (unres-cit-cue-vayeshev-5674-01-s11-108): 'שיש בו כח כל השלש רגלים יחד' (מהר"ל מפראג).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5674-04:seg1 (מדרש חז"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5674-04-s01-110): 'שבמדרש' (מדרש חז"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5675-01:seg6 (מדרש בראשית רבה, פרשת ויחי)`: Unavailable primary source (unres-cit-cue-vayeshev-5675-01-s06-114): 'במדרש פ' ויחי שיוסף בערך השבטים הוא כערך הראש להגוף' (מדרש בראשית רבה, פרשת ויחי).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5675-04:seg1 (מדרש בראשית רבה)`: Unavailable primary source (unres-cit-cue-vayeshev-5675-04-s01-115): 'המדרש, שהתפלל אאע"ה אחר העקידה אל תגרשני עוד' (מדרש בראשית רבה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5675-05:seg2 (מהר"ל, נצח ישראל)`: Unavailable primary source (unres-cit-cue-vayeshev-5675-05-s02-116): 'מהר"ל שע"ז ג"ע ושפ"ד הוא פגם גוף ונפש ושכל, ע"ז בשכל, ג"ע בגוף, שפ"ד בנפש' (מהר"ל, נצח ישראל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5675-06:seg1 (מהר"ל, תפארת ישראל)`: Unavailable primary source (unres-cit-cue-vayeshev-5675-06-s01-118): 'וכמ"ש מהר"ל שבחנו את טבעם והבינו שכבד מהם הדבר, אבל ישראל שכל חיותם למעלה מהטבע אמרו נעשה ונשמע' (מהר"ל, תפארת ישראל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5675-09:seg1 (רמב"ן על התורה)`: Unavailable primary source (unres-cit-cue-vayeshev-5675-09-s01-122): 'כמ"ש הרמב"ן' (רמב"ן על התורה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5676-02:seg2 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vayeshev-5676-02-s02-123): 'ובזוה"ק שבת אותו בזה וקרי לי' בשביל זה דא עבדא מהימנא' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5677-01:seg9 (תלמוד בבלי)`: Unavailable primary source (unres-cit-cue-vayeshev-5677-01-s09-127): 'כבש"ס שם' (תלמוד בבלי).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5677-02:seg1 (מהר"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5677-02-s01-128): 'דנביאת התורה שהיא נצחית נתנבא בלשון זה שמורה על נצחית, ושאר נביאות שהי' לשעתן בלבד נתנבא בלשון כה כשאר נביאים שהי' נביאתן לשעתן בלבד' (מהר"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5679-01:seg5 (ספרי מהר"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5679-01-s05-135): 'כמ"ש המהר"ל, בבל לע"ז, כמפורש בכתוב מענין צלמו של נבוכדנצר, מדי לג"ע כמפורש בסעודת אחשורוש וממעשה ושתי' (ספרי מהר"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5679-01:seg5 (מדרש אסתר רבה)`: Unavailable primary source (unres-cit-cue-vayeshev-5679-01-s05-136): 'ובמדרש שהי' הכוונה להמשיכם לזנות' (מדרש אסתר רבה).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5679-01:seg5 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vayeshev-5679-01-s05-138): 'שאיתא בזוה"ק שמחמת שנכנסים בו כחות הטומאה, אין הנשמה יכולה לסבול ומסתלקת' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5679-01:seg8 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vayeshev-5679-01-s08-140): 'בזוה"ק לי ראש' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5679-01:seg9 (שמות רבה, ויקהל)`: Unavailable primary source (unres-cit-cue-vayeshev-5679-01-s09-141): 'במדרש ויקהל זהב וכסף ונחושת כנגד אברהם יצחק ויעקב' (שמות רבה, ויקהל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5680-01:seg6 (זוהר הקדוש, מדרש הנעלם)`: Unavailable primary source (unres-cit-cue-vayeshev-5680-01-s06-146): 'בזוה"ק (קל"ח:) במדרש הנעלם' (זוהר הקדוש, מדרש הנעלם).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5680-01:seg6 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vayeshev-5680-01-s06-147): 'זוה"ק שכמו ג"ע בעולם הגדול כן הלב באדם שהוא עולם הקטן, והעינים הם פתחי הלב נקראים שערי ג"ע' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5680-01:seg10 (מדרש)`: Unavailable primary source (unres-cit-cue-vayeshev-5680-01-s10-149): 'כבמדרש' (מדרש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5680-01:seg10 (מהר"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5680-01-s10-150): 'במהר"ל שדיבור הוא כולל גוף ונפש שאי אפשר הדיבור אלא מכח שניהם וכמ"ש ויפח באפיו נשמת חיים ויהי האדם לנפש חי' ומתרגם לרוח ממללא' (מהר"ל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5680-01:seg13 (זוהר הקדוש)`: Unavailable primary source (unres-cit-cue-vayeshev-5680-01-s13-152): 'דבזוה"ק דשבת הוא תיקון על חטא מכירת יוסף' (זוהר הקדוש).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5681-01:seg2 (מדרש תנחומא, וישב)`: Unavailable primary source (unres-cit-cue-vayeshev-5681-01-s02-153): 'המדרש דכל ענין מכירת יוסף הי' תחבולה מהשי"ת למען יתגלגל מזה גלות מצרים' (מדרש תנחומא, וישב).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5683-01:seg5 (מדרש חז"ל)`: Unavailable primary source (unres-cit-cue-vayeshev-5683-01-s05-156): 'במדרש שלא הי' תקנה לאומה"ע' (מדרש חז"ל).
