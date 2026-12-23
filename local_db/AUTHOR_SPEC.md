# Shem MiShmuel Authoring Specification (v2.0 Option C)

Every generated field inside `data/maamarim/` and `local_db/` must adhere strictly to authentic Rabbinic Hebrew style, grounded citations, and token-disciplined marginal pedagogy.

## 1. Strict Language & Typography Rules
- **Pure Rabbinic Hebrew Only**: Never emit English words, Latin characters, transliterations, or markdown formatting (`**`, `#`, `*`) inside `title`, `mavo`, `step_he`, `sub_segments[].step_he`, `glosses_he`, `footnote_he`, `guiding_question_he`, `one_line_note_he`, `topics`, or `themes`.
- **Unpointed Author Fields**: `header_he`, `step_he`, `editorial.sub_segments[].step_he`, `glosses_he[].gloss_he`, `mavo` fields, and `parallels` prose must be completely unpointed (no nikud codepoints `U+0591-U+05C7`). Only `source_nikud`, verbatim quotes, and pointed `diyuk_phrase_he` carry vowel points.
- **No Synthetic Paraphrase Prose**: The Option C architecture removes `biur_he` and `elucidation_woven_he` entirely. The pointed and punctuated primary text of *Shem MiShmuel* stands front and center alongside concise marginal guideposts.

## 2. Per-Paragraph Marginal Glosses (`step_he` & `sub_segments[].step_he`)
Every substantive body segment (`discourse_role != "year_header"`) and every split sub-paragraph in `editorial.sub_segments[]` must carry a crisp marginal summary (`step_he`):
- **Length**: 4 to 12 unpointed Hebrew words (`4-140` characters, strictly shorter and distinct from `source_raw`).
- **Role**: Captures the structural move or core point of that specific paragraph (e.g., `"פתיחת הקושיא מדוע נכתבה פרשת יהודה באמצע מכירת יוסף"`, `"חילוק בין שלימות פרטית להשפעה לכלל"`, `"משל הנפח המראה שבנו כבר השיג את שורש האומנות"`).
- **Distinctness across paragraphs**: Within a multi-paragraph segment, each paragraph's `step_he` must reflect that paragraph's specific turn in the argument rather than repeating the parent segment summary verbatim.

## 3. Surgical Non-Obvious Phrase Glosses (`glosses_he[]`)
For genuinely non-obvious Aramaic/Zohar/Talmud idioms, rare loanwords, technical Kabbalistic/philosophical/lomdic terms, false-friend Hebrew words, or unexplained gematrios/allusions (`0` glosses is the default on straightforward segments; max 2 per segment, 4 by schema):
- **Format**: compact Rashi-style phrase (`phrase_he` = exact verbatim slice of `source_raw`; `gloss_he` = concise 3–15 word unpointed Hebrew explanation).
- **Never Mirror `rashei_tevos` Annotations**: Every acronym/abbreviation (`"`, `״`, and Rabbinic geresh `'`) already receives an automatic `rashei_tevos[]` hover/tap tooltip. NEVER emit a gloss whose phrase is a single or multi-acronym (`עכתדה"ק`, `מאה"כ`, `א"ש`, `ודפח"ח`, `ע"ז ג"ע שפ"ד`, `בחב"ד`, `השט"ח`, `אמה"ח`), NEVER explain an abbreviation using `"ראשי תיבות ..."`, NEVER slice mid-word into a prefixed abbreviation (`סט"א` inside `הסט"א`), and NEVER include a leading/trailing gershayim abbreviation around an Aramaic/Kabbalistic phrase (e.g., gloss `אנן דישראל בהדן`, NOT `כ"ש אנן דישראל בהדן`; gloss `גבולי אלכסון`, NOT `י"ב גבולי אלכסון`).
- **Contextual `rashei_tevos` Disambiguation (`rtbatch`)**: When resolving polysemous abbreviations (`--kind rtbatch`), bind each `expanded_he` strictly to its own `item_id` and `allowed_options` (never shifting rows across adjacent `item_id`s, never emitting `"A / B"` slash guesses or double-prefixed proclitics like `לבעולם הזה` for `לעוה"ז`, and verifying acronym letter-order or 1-/2-letter proclitic gematria plausibility in context).
- **Non-Obvious Terms Only**: Keep `glosses_he` strictly for genuinely opaque terms (`קולמסא דליבא`, `לנוקבא דתהומא רבה`, `מיפקד פקיד`, `קרטבלא`, `פרוזביון`, `פרייזיניג`, `טפסר`, `שרתוע`, `רשימו`, `אור החוזר`, `בגבולין` = outside the Temple, `מצפון` = hidden intent, `תפיסה` = critique).
- **Strictly Skip**: plain or transparent Rabbinic Hebrew phrases, well-known Tanach/Tefillah/Avot/Chazal sayings (`הוי עז כנמר`, `מעלין בקודש`, `להעבירם מחקי רצונך`, `שלך לעולם קיימת`), basic halachic terms, any phrase that *Shem MiShmuel* immediately defines in context (`היינו`, `שהוא`, `כלומר`), and phrases already glossed earlier in the same maamar. Never pad straightforward segments with filler glosses.

## 4. Structural Architecture (`mavo`, `discourse_role`, `kushyos`)
- **`header_he` & `subtitle_he`**: Synthesize the discourse's unifying thesis (never just echo the Torah verse).
- **`mavo` (Route Map)**: State the central textual/conceptual `kushyos`, the `core_yesod` answering them, `intellectual_roots`, optional `halacha_to_chassidus_bridge` when anchored in halacha, and practical `avodah_takeaway_he`.
- **`discourse_role`**: Classify accurately from `year_header`, `opening_quote`, `kushya`, `mashal`, `yesod`, `diyuk`, `development`, `tirutz`, `avodah_application`, `chasima`.

## 5. Multi-Stratum Two-Tier Parallels (`parallels[]`)
Select across all 7 scholarly strata / 9 intellectual streams (`sochatchov_avnei_nezer`, `kotzk_gur_peshischa`, `izhbitz_radzin_lublin`, `classic_chassidus`, `maharal`, `kabbalah_rishonim`, `parshanut_aggadah`, `lomdus_halacha`, `intra_shem_mishmuel`):
- **Tier 1 (`iyun`, bottom study cards, `1-4` per maamar)**: Deep structural, conceptual, *kushya*-answering, or lineage-root comparisons (`guiding_question_he` required; blind gate `conceptual_depth >= 3` and `total >= 7`).
- **Tier 2 (`ayen_od`, inline segment pills, `1-6` per maamar)**: High-signal supplementary angles, halachic definitions (*Avnei Nezer*, *Eglei Tal*, *Sefer HaChinukh*), *Maharsha* hints, or cross-references within *Shem MiShmuel* (`one_line_note_he` required; blind gate `conceptual_depth >= 2` and `total >= 6`).
- **Strict Grounding Rule**: Never fabricate Sefaria refs, book titles, or quotes. Select strictly from pre-grounded candidate items verified in `local_db/sefaria.sqlite`. Every external source retains its verified `source_provider` (`otzaria`, `dicta_library`, `wikisource_he`, `sefaria`), `source_url`, and `source_license`.
- **Year-Based Citations for *Sefat Emet* & *Shem MiShmuel***: When referring to any piece by *Sefat Emet* (`שפת אמת`) or *Shem MiShmuel* (`שם משמואל`) — in `display_ref_he`, `footnote_he`, `guiding_question_he`, `one_line_note_he`, or `self_refs` — ALWAYS cite the Hebrew year from the beginning of the Sefaria section (e.g., `שפת אמת, בראשית, לחנוכה תרנ"ה`, `שם משמואל, חנוכה תרע"ג`), NEVER the Sefaria chapter/segment index (`כ"ה:ו'`, `ט"ו`, `חנוכה יב`).

## 6. Subagent Execution, Validation & Conciseness Discipline
- **3-Turn Execution & Zero Exploration**: Batch workers read ONLY their single assigned input file (`< 44.8 KB`), write ONLY their assigned output JSON file, validate in one command via `python scripts/validate_batch.py --kind <kind> --in <batch> --out <out>`, and send a 1-line confirmation (`"Wrote <out> (<N> items)"`) + `"Done."`. Never inspect `scripts/`, `schema/`, `data/`, or unrelated `local_db/` files or hand-write inline PowerShell Python checks.
- **Concise Blind Claims & Notes**: Keep blind verifier `src_claim_he` / `tgt_claim_he` (`src_claim` / `tgt_claim`) to `8–18` unpointed Hebrew words and rejected-item `notes` to `<= 10` words—sufficient to record independent text comprehension without bloated thinking chains.
