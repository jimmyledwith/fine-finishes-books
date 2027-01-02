"""Fine Finishes Books' own migrations over SlowBooks Pro 2.33.6's.

A 2.33.6 company file (d94b7c2e1755) upgrades with every row as it was, and
so does one the first Fine Finishes Books build (on 2.33.2) made, which has
jobs under jobs and items under items but not what 2.33.3 to 2.33.6 added.
Every name and amount here is made up.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.test_migration_chain_770 import _schema

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "d94b7c2e1755"  # 2.33.6's head
OLD_BASE = "f17c4b9e2a60"  # 2.33.2's head
OLD_OURS = "e2c5a8d1f930"  # the first Fine Finishes Books build's head
OURS_2_33_6 = "f6d1a9c3b724"
HEAD = "a9d3e7c15f48"  # an item's estimating rate

# what the first build's two migrations did to a file
FIRST_BUILD = """
ALTER TABLE jobs ADD COLUMN parent_job_id INTEGER REFERENCES jobs (id);
CREATE INDEX ix_jobs_parent_job_id ON jobs (parent_job_id);
ALTER TABLE items ADD COLUMN parent_item_id INTEGER REFERENCES items (id);
CREATE INDEX ix_items_parent_item_id ON items (parent_item_id);
UPDATE alembic_version SET version_num = 'e2c5a8d1f930';
"""


def _cfg(db: Path) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["database_url"] = "sqlite:///" + db.as_posix()
    return cfg


def _insert(conn, table: str, **values) -> None:
    """One row; a column that needs a value and was given none gets a plain
    one of its type."""
    row = dict(values)
    for _, name, kind, notnull, default, pk in conn.execute(
        f'PRAGMA table_info("{table}")'
    ):
        if notnull and default is None and not pk and name not in row:
            kind = kind.upper()
            if "DATE" in kind:
                row[name] = "2026-01-15"
            elif "CHAR" in kind or "TEXT" in kind:
                row[name] = "x"
            else:
                row[name] = 0
    names = ", ".join(f'"{n}"' for n in row)
    marks = ", ".join("?" for _ in row)
    conn.execute(
        f'INSERT INTO "{table}" ({names}) VALUES ({marks})', list(row.values())
    )


def _fill(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        _insert(conn, "customers", id=901, name="Sample Client", is_active=1)
        for job_id, name in ((901, "100 Sample St"), (902, "200 Sample St")):
            _insert(conn, "jobs", id=job_id, customer_id=901, name=name, is_active=1)
        for item_id, name in ((901, "Sample Walls"), (902, "Sample Trim")):
            _insert(
                conn, "items", id=item_id, name=name, item_type="SERVICE", rate=12.34
            )
        _insert(conn, "benefit_codes", id=901, code="401K", name="x", category="pretax")
        _insert(conn, "api_tokens", id=901, label="old", token_hash="h", role="admin")


def _rows(db: Path) -> dict:
    """{table: (columns, its rows in order)}"""
    with closing(sqlite3.connect(db)) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' AND name <> 'alembic_version'"
            )
        ]
        out = {}
        for table in tables:
            cur = conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid')
            out[table] = ([d[0] for d in cur.description], cur.fetchall())
        return out


def _kept(before: dict, after: dict) -> None:
    """Every table, column and row that was there still is, unchanged."""
    for table, (columns, rows) in before.items():
        now, now_rows = after[table]
        at = [now.index(c) for c in columns]
        assert [tuple(r[i] for i in at) for r in now_rows] == rows, table


def _sound(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (HEAD,)
        ]


def test_ours_come_after_2_33_6():
    script = ScriptDirectory.from_config(_cfg(Path("unused.db")))
    assert script.get_heads() == [HEAD]
    assert script.get_revision(HEAD).down_revision == OURS_2_33_6
    assert script.get_revision(OURS_2_33_6).down_revision == OLD_OURS
    assert script.get_revision(OLD_OURS).down_revision == "d7b3f0a9c254"
    assert script.get_revision("d7b3f0a9c254").down_revision == UPSTREAM


def test_a_2_33_6_file_upgrades_with_every_row_as_it_was(tmp_path):
    db = tmp_path / "books.db"
    cfg = _cfg(db)
    command.upgrade(cfg, UPSTREAM)
    _fill(db)
    before = _rows(db)
    assert "parent_job_id" not in before["jobs"][0]
    command.upgrade(cfg, "head")
    _sound(db)
    after = _rows(db)
    _kept(before, after)
    for table, parent in (("jobs", "parent_job_id"), ("items", "parent_item_id")):
        columns, rows = after[table]
        assert len(rows) >= 2
        assert {r[columns.index(parent)] for r in rows} == {None}
    # someone's own choice on the benefit code is not filled in again
    columns, rows = after["benefit_codes"]
    code = next(r for r in rows if r[0] == 901)
    assert code[columns.index("w2_box12_employee")] is None


def test_a_file_from_the_first_build_gets_what_2_33_6_added(tmp_path):
    fresh = tmp_path / "fresh.db"
    command.upgrade(_cfg(fresh), "head")

    db = tmp_path / "books.db"
    cfg = _cfg(db)
    command.upgrade(cfg, OLD_BASE)
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript(FIRST_BUILD)
    _fill(db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE jobs SET parent_job_id = 901 WHERE id = 902")
        conn.execute("UPDATE items SET parent_item_id = 901 WHERE id = 902")
    before = _rows(db)
    assert "allow_tax_forms" not in before["api_tokens"][0]
    command.upgrade(cfg, "head")
    _sound(db)
    _kept(before, _rows(db))
    assert _schema(db) == _schema(fresh)
    # 2.33.6's own fill-in ran too: a 401(k)'s box 12 code
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute(
            "SELECT w2_box12_employee FROM benefit_codes WHERE id = 901"
        ).fetchone() == ("D",)
