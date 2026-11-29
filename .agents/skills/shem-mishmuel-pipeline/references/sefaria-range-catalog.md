# Sefaria *Shem MiShmuel* Node Catalog & Range Resolution Rules

Sefaria's *Shem MiShmuel* index (`Sefer Shem Mishmuel, Piotrkow, 1927-1934`, Public Domain) exposes **68 schema nodes** (`Introduction` at `depth=1`, and 67 Parsha/Moed/Addenda nodes at `depth=2` where address is `<Node>, <Chapter>:<Segment>`).

## 1. Canonical Volume & Node Mapping

| `volume_id` | Category | Sefaria Node Keys (in Canonical Order) |
| :--- | :--- | :--- |
| `hanhagos_mavo` | `torah` | `Introduction` (`הקדמה`) |
| `bereishis` | `torah` | `Bereshit`, `Noach`, `Lech Lecha`, `Vayera`, `Chayei Sara`, `Toldot`, `Vayetzei`, `Vayishlach`, `Vayeshev`, `Miketz`, `Vayigash`, `Vayechi` |
| `shemos` | `torah` | `Shemot`, `Vaera`, `Bo`, `Beshalach`, `Yitro`, `Mishpatim`, `Terumah`, `Tetzaveh`, `Ki Tisa`, `Vayakhel`, `Pekudei` |
| `vayikra` | `torah` | `Vayikra`, `Tzav`, `Shmini`, `Tazria`, `Metzora`, `Achrei Mot`, `Kedoshim`, `Emor`, `Behar`, `Bechukotai` |
| `bamidbar` | `torah` | `Bamidbar`, `Nasso`, `Beha'alotcha`, `Sh'lach`, `Korach`, `Chukat`, `Balak`, `Pinchas`, `Matot`, `Masei` |
| `devarim` | `torah` | `Devarim`, `Vaetchanan`, `Eikev`, `Re'eh`, `Shoftim`, `Ki Teitzei`, `Ki Tavo`, `Nitzavim`, `Vayeilech`, `Ha'Azinu`, `V'Zot HaBerachah`, `Addenda` (`ליקוטים`) |
| `moadim` | `moadim` | `Erev Rosh Hashanah` (`זכור ברית`), `Rosh Hashanah`, `Shabbat Shuva`, `Yom Kippur`, `Sukkot`, `Shabbat Chol HaMoed Sukkot`, `Hoshana Rabba`, `Shemini Atzeret and Simchat Torah`, `Chanukah`, `Purim`, `Passover`, `Shavuot` |

## 2. Embedded *Arba Parshiyos* & Special Shabbatot in Piotrków / Sefaria

Unlike standalone holidays (`Chanukah`, `Purim`, `Passover`, `Shavuot`), **Arba Parshiyos** and special Shabbatot are printed **inside** the host Torah Parshiyos in Piotrków *Shem MiShmuel* (and therefore in Sefaria):

| Virtual Range Alias | Host Sefaria Nodes Scanned | Segment-1 / Header Detection Regex | `special_occasions_index` Bucket |
| :--- | :--- | :--- | :--- |
| `shekalim` / `שקלים` | `Mishpatim`, `Terumah`, `Vayakhel`, `Pekudei` | `(פרשת\|שבת\|פ')\s*שקלים` | `arba_parshiyos_index` (`arba_parshiyos`) |
| `zachor` / `זכור` | `Terumah`, `Tetzaveh`, `Vayikra`, `Purim` | `(פרשת\|שבת\|פ')\s*זכור` | `arba_parshiyos_index` (`arba_parshiyos`) |
| `parah` / `פרה` | `Ki Tisa`, `Vayakhel`, `Pekudei`, `Vayikra`, `Tzav` | `(פרשת\|שבת\|פ')\s*פרה` | `arba_parshiyos_index` (`arba_parshiyos`) |
| `hachodesh` / `החודש` | `Vayakhel`, `Pekudei`, `Vayikra`, `Tzav` | `(פרשת\|שבת\|פ')\s*החודש` | `arba_parshiyos_index` (`arba_parshiyos`) |
| `arba-parshiyos` / `ארבע פרשיות` | Union of all 4 above (`Mishpatim`..`Tzav`) | `(פרשת\|שבת\|פ')\s*(שקלים\|זכור\|פרה\|החודש)` | `arba_parshiyos_index` (`arba_parshiyos`) |
| `shabbat-hagadol` / `שבת הגדול` | `Tzav`, `Metzora`, `Achrei Mot`, `Passover` | `שבת\s*הגדול` | `shabbat_hagadol` (`shabbatot_meyuchadot`) |
| `shabbat-chazon` / `שבת חזון` | `Devarim` | `שבת\s*חזון` | `shabbat_chazon_nachamu` (`shabbatot_meyuchadot`) |
| `shabbat-nachamu` / `שבת נחמו` | `Vaetchanan` | `שבת\s*נחמו` | `shabbat_chazon_nachamu` (`shabbatot_meyuchadot`) |

## 3. Supported `--range` Syntax Examples in `resolve_range.py`

- Single section (English or Hebrew): `--range "Miketz"`, `--range "מקץ"`, `--range "Pesach"`, `--range "פסח"`
- Comma-separated list: `--range "Miketz, Vayigash, Vayechi"`
- Chapter slice within a node: `--range "Bereshit:1-6"` or `--range "Passover:1-12"`
- Whole Chumash or Moadim: `--range "volume:bereishis"`, `--range "volume:moadim"`
- Virtual liturgical slice: `--range "Arba Parshiyos"`, `--range "Shekalim"`, `--range "Zachor"`
- Combined with year filter: `--range "Passover" --years 5675-5678`
