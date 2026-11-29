# Pipeline Failure & Investigation Log Summary

Total unique logged items: `220` (`retry_required`: `0`, `investigate`: `191`, `info`: `29`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `unmatched_citation_cue` | `101` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `unresolved_vague_cue` | `43` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `rejected_sefaria_autolink` | `36` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `29` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `11` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5683-01:seg4@155`: Vague cue 'בספה"ק' pending Sefaria resolution: "רום, והנה איתא בספה"ק כי להחכמה אלקית זוכין לפי מסת בטילו להשי"ת והוא בעיניו"
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5683-04:seg2@684`: Vague cue 'האריז"ל' pending Sefaria resolution: "יפוך לה"ר כמ"ש האריז"ל שלהודות לך שאנו אומרים בברכת ק"ש הכוונה על עסק התורה, "
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5683-05:seg3@326`: Vague cue 'חכמי האמת' pending Sefaria resolution: "אל כידוע בדברי חכמי האמת והנה ידוע שכמו בכלל כן בכל אדם בפרט כי האדם עולם קטן ו"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5671-01:seg11@199`: Vague cue 'בספה"ק' pending Sefaria resolution: "נין דהנה מבואר בספה"ק שבאמת נדמה לו שהשבטים חטאו בשלשה דברים האלו והי' נראה "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5671-01:seg11@760`: Vague cue 'בספה"ק' pending Sefaria resolution: "וכעין מה דאיתא בספה"ק דיא"צ הוא שהבר מינן עולה בכל שנה במעלה יותר גבוה ומה ש"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5672-01:seg4@0`: Vague cue 'והאר"י ז"ל' pending Sefaria resolution: "והאר"י ז"ל הקשה דא"כ אם לא חטאו ישראל ולא הי' כלל גלות איך הי' על"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5672-01:seg5@1395`: Vague cue 'איתא בספרים' pending Sefaria resolution: "ל בדוגמא אחת, ואיתא בספרים שכל נשמת הצדיקים הם גרים בעוה"ז, ובמדרש איכה בת גלים ב"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5672-01:seg11@640`: Vague cue 'איתא בספרים' pending Sefaria resolution: "מפרשיסחא, דהנה איתא בספרים מה בין אברהם אע"ה לבין צדיקים שקדמוהו שצדיקים שקדמוהו "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5673-01:seg2@393`: Vague cue 'המפורשים' pending Sefaria resolution: "אלו, ואף שכתבו המפורשים שרק ליוסף נדמה לו ככה אבל לא הי' כן באמת, אבל לקדושים "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5673-01:seg3@522`: Vague cue 'איתא בספרים' pending Sefaria resolution: "ז ושופך דמום, ואיתא בספרים שהוא כמו ע"ז ג"ע שפ"ד רח"ל, ובאמת ענין אחד לשניהם, וכב"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5673-01:seg18@82`: Vague cue 'המפורשים' pending Sefaria resolution: "שכמה וכמה תתרו המפורשים לפרש מה חטאו בזה, עד שי"א שלא הי' חטא כלל, ועכ"פ חטא כ"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5674-01:seg4 (ליקוטי תורה להאריז"ל)`: Marked with ○ circle: 'בלקוטי התורה מהאריז"ל שענין מיתה הוא שכחות הטומאה באין באדם עד שהנשמה הקדושה אינה יכולה לסבול ומסתלקת' (ליקוטי תורה להאריז"ל).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5674-01:seg12@295`: Vague cue 'איתא בספרים' pending Sefaria resolution: "לשה דברים כמו שאיתא בספרים ועליו הי' מוטל להיישירם באשר הוא הי' צדיק יסוד עולם, ו"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-01:seg11@136`: Vague cue 'המפרשים' pending Sefaria resolution: "ם פסים פם ים, והמפרשים דחקו לפרש למה תלה קריעת ים סוף בשביל המכירה, כי אפי' א"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-03:seg6@288`: Vague cue 'קושית הראשונים' pending Sefaria resolution: " ובזה יש ליישב קושית הראשונים הלוא אברהם קיים כל התורה עד שלא נתנה ולמה לא קיים מצות"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-03:seg9@475`: Vague cue 'המפרשים' pending Sefaria resolution: "ב איטימום ופי' המפרשים כעומד מוכן להשלים חפצם, והנה זה הענין בעצמו הי' באברהם"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5676-01:seg13@305`: Vague cue 'בספה"ק' pending Sefaria resolution: "נו עפי"מ דאיתא בספה"ק בהפרש שבין אאע"ה לצדיקים הקודמים שהצדיקים הקודמים הסתפ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5677-01:seg11@118`: Vague cue 'במפרשים' pending Sefaria resolution: " עפ"י מה שאיתא במפרשים שחכם יודע את הנעלם ורואה את הנולד, אף שעדיין הוא דבר ש"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5678-01:seg27 (ליקוטי תורה להאריז"ל)`: Marked with ○ circle: 'בלקוטי התורה מהאריז"ל כי בעל ואשירה הם זו"נ דקליפה כי בעל הוא דכורא ואשירה נוקבא' (ליקוטי תורה להאריז"ל).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5678-01:seg9@188`: Vague cue 'חכמי האמת' pending Sefaria resolution: "ם עפי"מ שפירשו חכמי האמת עץ החיים עץ שנטוע במקום חיים, וידוע דכל מירוק הוא בדבר"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5678-01:seg13@30`: Vague cue 'חכמי האמת' pending Sefaria resolution: "וד יותר עפימ"ש חכמי האמת שנשמת יצחק נתעבר ביוסף ונוטריקון שם יצחק קץ חי מדתו של"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5679-01:seg8@310`: Vague cue 'במקובלים' pending Sefaria resolution: "ית הכתר כמבואר במקובלים] ונקרא בריח התיכון המבריח מקצה אל הקצה, אבל עוד לא זכה"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5679-01:seg19@311`: Vague cue 'איתא בספרים' pending Sefaria resolution: "ר נצחוני בני, ואיתא בספרים גדולה מזה שבשעה שכתב הרמב"ם שהאומר שהקב"ה יש לו ח"ו גו"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5681-01:seg8 (שלחן ערוך האר"י (הלכות תפילין))`: Marked with ○ circle: 'ובכתבי האריז"ל שאבל לא יניח תפילין דר"ת מטעם שחסר לו מוחין דאבא' (שלחן ערוך האר"י (הלכות תפילין)).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5681-01:seg2@843`: Vague cue 'המפרשים' pending Sefaria resolution: "דברים כבר כתבו המפרשים שלא הי' חטא מ"מ לקדושי עליון אלו גם זה נחשב לפגם שלא ק"
