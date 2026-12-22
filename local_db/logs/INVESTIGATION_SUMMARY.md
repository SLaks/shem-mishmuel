# Pipeline Failure & Investigation Log Summary

Total unique logged items: `2951` (`red_flag_pause`: `5`, `retry_required`: `199`, `investigate`: `2131`, `info`: `616`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `968` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `616` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `570` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `unresolved_vague_cue` | `250` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `unexpanded_rashei_tevos` | `159` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unmatched_citation_cue` | `132` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `canary_false_accept_rate_exceeded` | `36` | Logged pipeline anomaly. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `red_flag_pause` | `5` | Stop-the-line pause triggered by systemic error cluster, high failure/rejection rate, or Canary decoy failure. |
| `fetch_failed` | `3` | Logged pipeline anomaly. |
| `consonant_invariant_failed` | `1` | Logged pipeline anomaly. |
| `detector_gap` | `1` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |
| `missing_dicta_cache` | `1` | Logged pipeline anomaly. |
| `skipped_items` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5678-02:seg4 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5678-02-19): 'אבי אדומו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5679-01:seg4 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5679-01-29): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5679-01:seg8 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5679-01-30): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5679-01:seg2@140`: Vague cue 'המפרשים' pending Sefaria resolution: "כפלים נדחקו בו המפרשים, ועי' מת"כ, וכבר פרשנו בכמה אנפי, ומ"מ אין בהמ"ד בלי ח"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5679-01:seg8@775`: Vague cue 'ובכתבי האר"י ז"ל' pending Sefaria resolution: "חה על הים וגו' ובכתבי האר"י ז"ל שקריעת ים סוף הי' השגות גדולות ממקום גבוה מאד, והדברים"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayechi-5679-01:seg13`: Explicit cue 'במדרש' without linked Sefaria citation: " הגשמיות דאיתא במדרש שאמרה הארץ להקב"ה אין בי כח לזון את בריותיך, והשיבה הק"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5680-01:seg2 (כתבי האר"י (ליקוטי תורה להאריז"ל))`: Unavailable primary source (unres-b100ac4a6d): 'האריז"ל בפסוק כי לא על הלחם לבדו יחי' האדם כי על כל מוצא פי ה' יחי' האדם' (כתבי האר"י (ליקוטי תורה להאריז"ל)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5680-01:seg8 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5680-01-20): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5680-01:seg8@274`: Vague cue 'ובהאריז"ל' pending Sefaria resolution: " לנו ושבת שמה, ובהאריז"ל שמאכל של שבת אינו מגשם וזה מתייחס ביותר ליעקב, ועוד זא"
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayechi-5681-01:seg5`: Explicit cue 'הזוה"ק' without linked Sefaria citation: "מעתה מיושב קו' הזוה"ק שע"כ כתיב ישראל מעלה העליונה וימי לשון רבים משום דעל י"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5681-02:seg5 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5681-02-22): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5681-02:seg3@989`: Vague cue 'מפורשים' pending Sefaria resolution: "ם ענינים שאינם מפורשים בתורה כיחודים וכדומה, וכמו שהגיד כ"ק זקיני האדמו"ר הגד"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5681-02:seg4@187`: Vague cue 'מפורשים' pending Sefaria resolution: "חודים שהם בלתי מפורשים בתורה שהי' צריכין שמירה יתירה עוד יותר, ע"כ נקראים מסט"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5681-02:seg6@628`: Vague cue 'והמפרשים' pending Sefaria resolution: "כתא נינהו וכו' והמפרשים נתנו טעם למה לא אמרו בפירוש בלשון ברכה, ובעניותן נראה "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5681-02:seg8@182`: Vague cue 'האריז"ל' pending Sefaria resolution: "ות, וכידוע מ"ש האריז"ל בפסוק כי גר יהי' זרעך שכל הגלות נסתעף מפגם הזרע, וידוע"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5681-02:seg8@428`: Vague cue 'האריז"ל' pending Sefaria resolution: "תלוי בזה וכמ"ש האריז"ל:"
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5682-01:seg2 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5682-01-04): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `external_or_unconfirmed_source`** on `vayechi-5682-02:seg6 (אבני נזר (מסורת בית אבא))`: Unavailable primary source (unres-cit-vayechi-5682-02-08): 'אבי אדמו"ר' (אבני נזר (מסורת בית אבא)).
- **[INVESTIGATE] `unmatched_citation_cue`** on `vayechi-5683-01:seg5`: Explicit cue 'המדרש' without linked Sefaria citation: "ומעתה דברי המדרש בהירים שאמרו לי' חד בעית לך לעבדא שבשביל זה יהי' כולם "
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayechi-5684-01:seg7@74`: Vague cue 'ומפרשים' pending Sefaria resolution: "משה כותב בדמע, ומפרשים פרשוהו שבכל התורה הי' מניח הפסק כמלא אות קטנה בין תיבה"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5673-05:seg1@258`: Vague cue 'דברי האריז"ל' pending Sefaria resolution: "נראה לפרש עפ"י דברי האריז"ל בלקוטי התורה, ששלשה שרים תחת יד פרעה, שר המשקים, ושר ה"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5678-02:seg5@257`: Vague cue 'בדברי האריז"ל' pending Sefaria resolution: " לפרש מה שאיתא בדברי האריז"ל ללבוש שבת ד' בגדי לבן, שהענין הוא כמו יוסף כתונת הפסים"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayeshev-5678-03:seg2@283`: Vague cue 'איתא בספה"ק' pending Sefaria resolution: ", אך נראה דהנה איתא בספה"ק שחשדוהו למתגאה ומתנשא למלוך עליהם, וע"כ חלם לו חלום כז"
- **[INVESTIGATE] `unresolved_vague_cue`** on `vayigash-5674-03:seg2@41`: Vague cue 'שהאר"י ז"ל' pending Sefaria resolution: "י"ב חלות בשבת, שהאר"י ז"ל יסד בזמירות יגלה לן טעמי דבתריסר נהמי דאינון את בשמי' "
- **[RED_FLAG_PAUSE] `red_flag_pause`** on `post-merge`: 62 similar 'undischarged_tier1_obligation' error(s) matching 'Undischarged Tier <N> obligation: {'<str>': '<str>', '<str>': <N>, '<str>': <N>, '<str>': <N>, '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': '<str>', '<str>': ['<str>'], '<str>': '', '<str>': False, '<str>': '<str>'}'
