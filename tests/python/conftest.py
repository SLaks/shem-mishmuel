"""Session-level pytest isolation guards for tracked local_db artifacts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import sys

import pytest

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from _isolation import (
    find_mutated_local_db_files,
    install_issues_log_isolation,
    snapshot_local_db,
)

install_issues_log_isolation()


@pytest.fixture(scope="session", autouse=True)
def _guard_tracked_local_db_immutability() -> Iterator[None]:
    """Fail loudly if any test mutates tracked registries, learning files, or SQLite DBs in repo local_db/."""
    before = snapshot_local_db()
    yield
    mutated = find_mutated_local_db_files(before)
    if mutated:
        pytest.fail("Test session mutated tracked local_db files instead of using tmp_path: " + ", ".join(mutated))


@pytest.fixture
def seeded_sefaria_db(tmp_path: Path) -> Path:
    """Create a hermetic temp SQLite DB matching production `sefaria.sqlite` DDL + synthetic `sqlite_stat1`."""
    from smlib.io import _EMPTY_SQLITE_DDL, ensure_sefaria_indexes, open_sqlite

    db_path = tmp_path / "sefaria_hermetic.sqlite"
    with open_sqlite(db_path, wal=False) as conn:
        conn.executescript(_EMPTY_SQLITE_DDL)
        rows = [
            (
                "Genesis 1:1",
                "https://www.sefaria.org/Genesis.1.1",
                "בראשית",
                "תורה",
                "tanach",
                "tanach",
                "תנ״ך",
                "בְּרֵאשִׁית בָּרָא אֱלֹהִים אֵת הַשָּׁמַיִם וְאֵת הָאָרֶץ",
                "בראשית ברא אלהים את השמים ואת הארץ",
                7,
                "בראשית א׳:א׳",
                1,
                -1300,
            ),
            (
                "Genesis 10:1",
                "https://www.sefaria.org/Genesis.10.1",
                "בראשית",
                "תורה",
                "tanach",
                "tanach",
                "תנ״ך",
                "וְאֵלֶּה תּוֹלְדֹת בְּנֵי נֹחַ",
                "ואלה תולדת בני נח",
                4,
                "בראשית י׳:א׳",
                1,
                -1300,
            ),
            (
                "Shabbat 22a:1",
                "https://www.sefaria.org/Shabbat.22a.1",
                "שבת",
                "תלמוד בבלי",
                "talmud",
                "talmud",
                "תלמוד",
                "תנו רבנן נר חנוכה מצוה להניחה על פתח ביתו מבחוץ",
                "תנו רבנן נר חנוכה מצוה להניחה על פתח ביתו מבחוץ",
                10,
                "שבת כ״ב ע״א",
                2,
                500,
            ),
            (
                "Shabbat 220a:1",
                "https://www.sefaria.org/Shabbat.220a.1",
                "שבת",
                "תלמוד בבלי",
                "talmud",
                "talmud",
                "תלמוד",
                "טקסט אחר לבדיקה",
                "טקסט אחר לבדיקה",
                3,
                "שבת ר״ך ע״א",
                2,
                500,
            ),
        ]
        conn.executemany(
            "INSERT INTO segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.executemany(
            "INSERT INTO seg_he_refs (sefaria_ref, he_ref) VALUES (?, ?)",
            [(r[0], r[10]) for r in rows],
        )
        conn.execute("INSERT INTO segments_fts(segments_fts) VALUES('rebuild')")
        ensure_sefaria_indexes(conn)
        conn.execute("ANALYZE")
        conn.commit()
    return db_path
