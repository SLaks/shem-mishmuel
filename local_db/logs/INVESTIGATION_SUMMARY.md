# Pipeline Failure & Investigation Log Summary

Total unique logged items: `2200` (`retry_required`: `199`, `investigate`: `1418`, `info`: `583`)

## Counts by Issue Category

| Issue Type | Count | Description |
| :--- | ---: | :--- |
| `rejected_sefaria_autolink` | `828` | Blind Mashgiach caught and rejected an inaccurate upstream Sefaria link. |
| `girsa_variant_detected` | `583` | Blind Mashgiach confirmed citation with a textual girsa difference vs. Sefaria. |
| `external_or_unconfirmed_source` | `306` | Explicitly named external/print source marked with circle (○) pending full text in local DB. |
| `missing_nakdan_or_unvocalized` | `154` | Segment returned zero/low nikud vowels from Dicta Nakdan and requires vocalization retry. |
| `unmatched_citation_cue` | `109` | Segment contains explicit source cue (כתיב/במדרש/בש"ס/etc.) with no resolved Sefaria citation. |
| `unexpanded_rashei_tevos` | `89` | Non-exempt gershayim acronym in source_raw is missing from rashei_tevos[]. |
| `unresolved_vague_cue` | `75` | Vague attribution (בספרים/חכמי האמת/האריז"ל/המפרשים/המקובלים) without a verified source citation. |
| `blank_or_invalid_authored_field` | `45` | Authoring output had a blank, too-short, fallback-copy, or misaligned field. |
| `rejected_llm_quote` | `7` | Logged pipeline anomaly. |
| `fetch_failed` | `2` | Logged pipeline anomaly. |
| `duplicate_anchor` | `1` | Logged pipeline anomaly. |
| `merge_skips` | `1` | Logged pipeline anomaly. |

## Sample Recent Items for Investigation

- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5680-01:seg11@279`: Non-exempt gershayim acronym 'עיו"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5680-01:seg13@648`: Non-exempt gershayim acronym 'שע"פ' missing from rashei_tevos[].
- **[INVESTIGATE] `unresolved_vague_cue`** on `miketz-5680-02:seg1@170`: Vague cue 'האריז"ל' pending Sefaria resolution: ", והיינו דהנה בהאריז"ל ששלשה שרים הי' לפרעה שר הטבחים שר המשקים שר האופים, שה"
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5680-02:seg1@122`: Non-exempt gershayim acronym 'הי"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5680-03:seg1@381`: Non-exempt gershayim acronym 'עכתו"ד' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5680-03:seg2@1172`: Non-exempt gershayim acronym 'את"ל' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-01:seg3@135`: Non-exempt gershayim acronym 'וע"ש' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-01:seg10@418`: Non-exempt gershayim acronym 'ער"ח' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-01:seg12@1177`: Non-exempt gershayim acronym 'וזוה"ק' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg2@113`: Non-exempt gershayim acronym 'הי"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg2@420`: Non-exempt gershayim acronym 'הי"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg2@586`: Non-exempt gershayim acronym 'הי"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg3@119`: Non-exempt gershayim acronym 'בחוה"מ' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg3@221`: Non-exempt gershayim acronym 'חוה"מ' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg4@48`: Non-exempt gershayim acronym 'הי"ב' missing from rashei_tevos[].
- **[INVESTIGATE] `unexpanded_rashei_tevos`** on `miketz-5681-02:seg5@294`: Non-exempt gershayim acronym 'מחוה"מ' missing from rashei_tevos[].
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5672-05:seg1`: Explicit cue 'במדרש' without linked Sefaria citation: "שמפני זה דקדקו במדרש שמ"ב שנה הי' צריך להיות שנות רעב, ויש לומר עוד דשבע שנ"
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5676-01:seg10`: Explicit cue 'כתיב' without linked Sefaria citation: "ק, וע"כ בהרעות כתיב ונשכח דרגא דאית בי' שכחה, וכמו החרטומים דלא ידעו פתרון"
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5676-01:seg11`: Explicit cue 'כתיב' without linked Sefaria citation: "וע"כ נגד שניהם כתיב ולא זכר שר המשקים את יוסף נגד פגם מדת הזכירה, וישכחהו "
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5676-02:seg1`: Explicit cue 'במדרש' without linked Sefaria citation: " מימות עולם כי במדרש שלמ"ד בתשרי נברא העולם הי' קרבן קין והבל בחנוכה, ובכ"ה"
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5676-02:seg3`: Explicit cue 'בש"ס' without linked Sefaria citation: "ר שלא בא לעולם בש"ס קידושין (ס"ב:) ע"כ אחר ג' חדשים מיום שנברא אור הראשון "
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5679-01:seg10`: Explicit cue 'במהר"ל' without linked Sefaria citation: "ולא קיבל, דהנה במהר"ל דאסתר נקראת ע"ש מדתה שהי' לה כח נעלם גדול מעולם המצפון"
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5680-01:seg8`: Explicit cue 'בזוה"ק' without linked Sefaria citation: "תרון יוסף איתא בזוה"ק דשבע פרות הטובות וכן שבע שבלים הטובות הן מסטרא דקדושה,"
- **[INVESTIGATE] `unmatched_citation_cue`** on `miketz-5681-02:seg4`: Explicit cue 'כתיב' without linked Sefaria citation: "נין השבת שמה"ט כתיב אז ביוסף שמירת השבת ע"כ כולם שתו אף שהם לא ידעו מזה, מ"
- **[INVESTIGATE] `fetch_failed`** on `typo_fetch_sefaria`: Failed live Sefaria fetch for chanukah: status=0 err=URLError: [Errno 11001] getaddrinfo failed
