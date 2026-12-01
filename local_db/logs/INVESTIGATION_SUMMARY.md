# Pipeline Failure & Investigation Log Summary

Total unique logged items: `1820` (`retry_required`: `45`, `investigate`: `1200`, `info`: `575`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `797` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `575` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `244` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unmatched_citation_cue` | `101` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `unresolved_vague_cue` | `58` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |

## Sample Recent Items for Investigation

- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5678-04`: invalid_role_seg_1, missing_topics
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-01`: invalid_role_seg_2, invalid_role_seg_13, missing_topics
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-02`: invalid_role_seg_1, missing_topics
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-03`: invalid_role_seg_1, missing_topics
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-04`: invalid_role_seg_1, missing_topics
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-05`: invalid_role_seg_1
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-06`: invalid_role_seg_1
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5679-07`: invalid_role_seg_1
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5683-01`: invalid_role_seg_2, invalid_role_seg_7
- **[RETRY_REQUIRED] `blank_or_invalid_authored_field`** on `vayeshev-5683-03`: invalid_role_seg_1, invalid_role_seg_2
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5672-07:seg4@73`: Vague cue 'ידוע בספרים' pending Sefaria resolution: "קו של עשו [וזה ידוע בספרים דכבד וטחול הם עשו וישמעאל] אך הוא נברא לשמש להלב והיינ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5673-08:seg1@162`: Vague cue 'איתא בספרים' pending Sefaria resolution: "ף בה דברים, כי איתא בספרים שלעתיד ישחט הקב"ה את שר של עשו שהוא ס"ם, ושני אותיות ה"
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5680-03:seg1@850`: Vague cue 'האריז"ל' pending Sefaria resolution: "תירה כידוע מ"ש האריז"ל ביוחנן כה"ג ששימש בכהונה גדולה שמונים שנה ואח"כ נעשה צ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5680-04:seg4@1117`: Vague cue 'האריז"ל' pending Sefaria resolution: "נין מצרים שכתב האריז"ל שהי' בהם קליפת שכחה שבעוד המכה משמשת בהם נכנעו ותיכף כ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `chanukah-5680-08:seg8@701`: Vague cue 'האריז"ל' pending Sefaria resolution: "[וידועין בכתבי האריז"ל שחדשים אלו הם בעיינין] ופוגמין את המוח ואת הלב, אך באש"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5671-08:seg1@199`: Vague cue 'בספה"ק' pending Sefaria resolution: "נין דהנה מבואר בספה"ק שבאמת נדמה לו שהשבטים חטאו בשלשה דברים האלו והי' נראה "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5671-08:seg1@760`: Vague cue 'בספה"ק' pending Sefaria resolution: "וכעין מה דאיתא בספה"ק דיא"צ הוא שהבר מינן עולה בכל שנה במעלה יותר גבוה ומה ש"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5672-04:seg1@640`: Vague cue 'איתא בספרים' pending Sefaria resolution: "מפרשיסחא, דהנה איתא בספרים מה בין אברהם אע"ה לבין צדיקים שקדמוהו שצדיקים שקדמוהו "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5673-04:seg3@82`: Vague cue 'המפורשים' pending Sefaria resolution: "שכמה וכמה תתרו המפורשים לפרש מה חטאו בזה, עד שי"א שלא הי' חטא כלל, ועכ"פ חטא כ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5674-02:seg1@295`: Vague cue 'איתא בספרים' pending Sefaria resolution: "לשה דברים כמו שאיתא בספרים ועליו הי' מוטל להיישירם באשר הוא הי' צדיק יסוד עולם, ו"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-03:seg1@136`: Vague cue 'המפרשים' pending Sefaria resolution: "ם פסים פם ים, והמפרשים דחקו לפרש למה תלה קריעת ים סוף בשביל המכירה, כי אפי' א"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-08:seg6@288`: Vague cue 'קושית הראשונים' pending Sefaria resolution: " ובזה יש ליישב קושית הראשונים הלוא אברהם קיים כל התורה עד שלא נתנה ולמה לא קיים מצות"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5675-09:seg2@475`: Vague cue 'המפרשים' pending Sefaria resolution: "ב איטימום ופי' המפרשים כעומד מוכן להשלים חפצם, והנה זה הענין בעצמו הי' באברהם"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5676-02:seg3@305`: Vague cue 'בספה"ק' pending Sefaria resolution: "נו עפי"מ דאיתא בספה"ק בהפרש שבין אאע"ה לצדיקים הקודמים שהצדיקים הקודמים הסתפ"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5679-05:seg1@311`: Vague cue 'איתא בספרים' pending Sefaria resolution: "ר נצחוני בני, ואיתא בספרים גדולה מזה שבשעה שכתב הרמב"ם שהאומר שהקב"ה יש לו ח"ו גו"
