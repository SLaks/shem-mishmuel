# Pipeline Failure & Investigation Log Summary

Total unique logged items: `138` (`retry_required`: `0`, `investigate`: `125`, `info`: `13`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `unmatched_citation_cue` | `101` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `rejected_sefaria_autolink` | `23` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `13` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `1` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5675-01:seg13`: Explicit cue 'במדרש' without linked Sefaria citation: "טבע, וע"כ איתא במדרש לעיל הים לא נקרע אלא בזכותו של יוסף, אף דמי סני זכות ה"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5675-02:seg2`: Explicit cue 'במדרש' without linked Sefaria citation: "אע"ה ומ"מ איתא במדרש מה תאנה זו אין בה פסולת אלא העוקץ לבד כך אין בך פסולת "
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5675-02:seg7`: Explicit cue 'בזוה"ק' without linked Sefaria citation: "בזוה"ק כניש כל פמליא דילי' להעביר האי ערלה מקמי ברית דלעילא, "
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5676-01:seg6`: Explicit cue 'כתיב' without linked Sefaria citation: "והנה ביעקב כתיב ויבא יעקב שלם וגו' ובמדרש שהי' שלם בגופו ובממונו ובתלמ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5676-01:seg8`: Explicit cue 'כתיב' without linked Sefaria citation: "רש פ' נשא אילו כתיב ואבדיל עמים מכם לא הי' תקנה לאומה"ע אלא ואבדיל אתכם מן"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5677-01:seg14`: Explicit cue 'כתיב' without linked Sefaria citation: " זרעו מן העולם כתיב ולא יכנף עוד את מוריך, כן בשבת שהוא היפוך עמלק מסלק את"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5678-01:seg22`: Explicit cue 'ברש"י' without linked Sefaria citation: " אדום, וכן הוא ברש"י שאות מ' רומז למדינים וכבר אמרנו במק"א שמדינים הוא קליפ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5678-01:seg24`: Explicit cue 'דכתיב' without linked Sefaria citation: "רכת ה' הוא שבת דכתיב ויברך אלקים את יום השביעי, וזהו צרורא דלעילא דבי' חיי "
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5678-01:seg29`: Explicit cue 'בש"ס' without linked Sefaria citation: "נראה לפרש דהנה בש"ס סוטה תמר זינתה וזימרי זינה, ודקדק כ"ק אבי אדומו"ר זצלל"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg4`: Explicit cue 'בזוה"ק' without linked Sefaria citation: "ונראה דהנה בזוה"ק שיעק"א ע"ה כלול הוה, היינו שהי' בו גם כח אברהם וכח יצח"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg6`: Explicit cue 'בזוה"ק' without linked Sefaria citation: "ל אחר הוה כמ"ש בזוה"ק, ובצרת לבן מימינא שהוא כח מושך לג"ע כידוע, ע"כ בהכרח ה"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg8`: Explicit cue 'בזוה"ק' without linked Sefaria citation: " עוד צירוף אחד בזוה"ק לי ראש, והיינו דצירוף שיר אל הוא מורה רק על התכללות ימ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg9`: Explicit cue 'במדרש' without linked Sefaria citation: ""ד, ומצאתי נמי במדרש ויקהל זהב וכסף ונחושת כנגד אברהם יצחק ויעקב, ונחושת כנ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg11`: Explicit cue 'דכתיב' without linked Sefaria citation: "ה כבר הגדנו מה דכתיב בשבת ויכלו השמים והארץ וגו' שלשון ויכלו הוא מלשון התכל"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg14`: Explicit cue 'במדרש' without linked Sefaria citation: "במדרש פלס ומאזני משפט לה' אמר לו הקב"ה אתה אמרת חשודים בניך "
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg21`: Explicit cue 'במדרש' without linked Sefaria citation: "שם במדרש אמר הקב"ה אתם מכרתם בנה של רחל בעשרים כסף מעות שהם חמש"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg22`: Explicit cue 'כתיב' without linked Sefaria citation: "והנה כתיב וברצונם עקרו שור ופרשנו במקומו שכאן מגלה הכתוב שכל עני"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5679-01:seg24`: Explicit cue 'ברמב"ן' without linked Sefaria citation: "ים עיי"ש, והנה ברמב"ן בפסוק והזכרתני אל פרעה כי ראה אותו פרעה בבית פוטיפר, ו"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5680-01:seg6`: Explicit cue 'בש"ס' without linked Sefaria citation: "רחי והוא כענין בש"ס ביצה נטיעה מקצי רגליהן דקצביא ודבועלי נדות, וזה פגם נפ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5680-01:seg10`: Explicit cue 'במהר"ל' without linked Sefaria citation: "ם הדיבור וידוע במהר"ל שדיבור הוא כולל גוף ונפש שאי אפשר הדיבור אלא מכח שניהם"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5680-01:seg12`: Explicit cue 'כתיב' without linked Sefaria citation: "הם בבנות הארץ, כתיב בן פורת יוסף בן פורת עלי עין בנות צעדה עלי שור כברש"י "
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5681-01:seg4`: Explicit cue 'במדרש' without linked Sefaria citation: "בה לגלות, דהנה במדרש לכו ונמכרנו לישמעאלים אמרו נלך ונתפוס דרכי של עולם כנע"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5683-01:seg4`: Explicit cue 'במדרש' without linked Sefaria citation: "ונראה דהנה במדרש פ' נשא אלו כתיב ואבדיל העמים מכם לא הי' תקנה לאומה"ע א"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5683-01:seg5`: Explicit cue 'במדרש' without linked Sefaria citation: "יותר דרכם כנ"ל במדרש שלא הי' תקנה לאומה"ע, ודרכו יתכן לעוה"ב שלא יהי' עוד מ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayeshev-5683-01:seg10`: Explicit cue 'במדרש' without linked Sefaria citation: "שר הטבחים איתא במדרש מקץ במלכותו של יוסף נולד רשתו של פוטיפרע ועוד במדרש שנ"
