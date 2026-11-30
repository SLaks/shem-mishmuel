# Pipeline Failure & Investigation Log Summary

Total unique logged items: `1760` (`retry_required`: `0`, `investigate`: `1185`, `info`: `575`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `797` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `575` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `244` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unmatched_citation_cue` | `101` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `unresolved_vague_cue` | `43` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |

## Sample Recent Items for Investigation

- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 4:13 -> Genesis 37:7`: טעות דפוס 'אנתנו', וצ"ל 'אנחנו'
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 4:13 -> Bereshit Rabbah 84:5`: במדרש: 'כיון שנולד שטנו של אותו רשע' (שינוי צנזורה בדפוס)
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 4:14 -> Bereshit Rabbah 84:13`: במדרש: 'אמר רב אחא... שהיה קבור בחברון'
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 5:3 -> Shemot Rabbah 1:30`: ראוון: טעות דפוס, צ"ל ראויין
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 5:11 -> Bereshit Rabbah 84:8`: פם ים: טעות דפוס, צ"ל פס ים (ובספריא: פסים פסים)
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 5:13 -> Bereshit Rabbah 84:8`: בספריא: פסים פסים
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 7:9 -> Bereshit Rabbah 48:7`: במדרש: 'רבי חגי... אטימוס' (בדפוס 'רבי... איטימום')
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 8:3 -> Midrash Tanchuma, Vayeshev 1:2`: בספריא: גץ שלך יכלה אותם וזה יוסף
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 8:10 -> Midrash Tanchuma, Vayeshev 1:2`: בתנחומא שלפנינו: 'גץ שלך יכלה אותם וזה יוסף'
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 8:12 -> Zechariah 9:9`: בפסוק: 'עני ורכב על חמור'
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 9:11 -> Genesis 37:2`: בתנ"ך: וַיָּבֵא יוֹסֵף אֶת דִּבָּתָם רָעָה אֶל אֲבִיהֶם
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 9:18 -> Ramban on Deuteronomy 19:13:1`: ברמב"ן: כִּי הָרַחֲמָנוּת עַל הָרוֹצְחִים שְׁפִיכוּת דָּמִים
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 9:21 -> Genesis 37:2`: בפסוק: אל אביהם
- **[INVESTIGATE] `rejected_sefaria_autolink`** on `Shem MiShmuel, Vayeshev 11:5 -> Ketubot 3b 2`: Rejected upstream link (aud-cit-vayeshev-5679-01-s05-10): Rejected by stateless context-free verifier.
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 13:12 -> Shemot Rabbah 1:1`: צדיקים
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 14:2 -> Genesis 33:20`: ויצב שם מזבח
- **[INFO] `girsa_variant_detected`** on `Shem MiShmuel, Vayeshev 15:3 -> Bereshit Rabbah 84:3`: בשלוה
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5671-01:seg5 (תפילת תחנון)`: Marked with ○ circle: 'שאין לנו שיור רק התורה הזאת' (תפילת תחנון).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5676-01:seg2 (זוהר הקדוש, ויקהל ל״ד:שצ״ז)`: Marked with ○ circle: 'הנקראים תרין רעין דלא מתפרשין' (זוהר הקדוש, ויקהל ל״ד:שצ״ז).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5676-01:seg4 (תפילת על הנסים)`: Marked with ○ circle: 'וכמ"ש להשכיחם תורתך' (תפילת על הנסים).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5677-02:seg2 (פיוט מעוז צור)`: Marked with ○ circle: '"ופרצו חומות מגדלי"' (פיוט מעוז צור).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5677-02:seg2 (תפילת על הנסים)`: Marked with ○ circle: 'ואח"כ באו בניך לדביר ביתך ופנו את היכלך וטהרו את מקדשך' (תפילת על הנסים).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `chanukah-5680-06:seg10 (תפילת הלל)`: Marked with ○ circle: 'וחסידיך צדיקים עושי רצונך' (תפילת הלל).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5672-01:seg13 (זוהר חדש, פרשת וישב א׳)`: Marked with ○ circle: 'בזוהר חדש דגלות מצרים הי' מחמת חטא מכירת יוסף' (זוהר חדש, פרשת וישב א׳).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayeshev-5676-01:seg8 (זוהר הקדוש ח״א דף קכ״ב ע״א)`: Marked with ○ circle: 'אית שדה ואית שדה' (זוהר הקדוש ח״א דף קכ״ב ע״א).
