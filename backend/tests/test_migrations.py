"""Migration 0011 on a database that has data: up, down, and going back through a backup."""

from __future__ import annotations

import sqlite3

from alembic import command

from ia.core.db import alembic_config


def dump(path) -> dict:
    """Every table with its columns and rows, except Alembic's own."""
    c = sqlite3.connect(path)
    names = [r[0] for r in c.execute("select name from sqlite_master where type = 'table'")]
    out = {}
    for t in names:
        rows = c.execute(f'select * from "{t}"')
        out[t] = ([d[0] for d in rows.description], rows.fetchall())
    assert c.execute("pragma integrity_check").fetchone() == ("ok",)
    assert c.execute("pragma foreign_key_check").fetchall() == []
    c.close()
    return out


def copy(src, dst) -> None:
    a, b = sqlite3.connect(src), sqlite3.connect(dst)
    a.backup(b)
    a.close()
    b.close()


def test_0011_up_down_and_restore_keep_every_row(cfg, tmp_path):
    db, backup, al = cfg.data_dir / "ia.db", tmp_path / "backup.db", alembic_config(cfg)
    command.downgrade(al, "0010")
    c = sqlite3.connect(db)
    c.execute("insert into opportunities (id, dedupe_key, company_name, title, location,"
              " role_family, jd_path, jd_hash, status, first_seen_at, last_seen_at) values"
              " (1, 'k', 'Acme', 'Intern', 'Pune', 'sde', 'x', 'h', 'NEW', '2026-01-01',"
              " '2026-01-01')")  # fmt: skip
    c.commit()
    c.close()
    before = dump(db)
    copy(db, backup)

    command.upgrade(al, "head")
    after = dump(db)
    assert set(after) - set(before) == {
        "applications", "application_answers", "application_events"}  # fmt: skip
    cols, rows = after["opportunities"]
    assert set(cols) - set(before["opportunities"][0]) == {
        "posted_on", "deadline", "deadline_quote", "changed_at", "reposted_at"}  # fmt: skip
    assert dict(zip(cols, rows[0], strict=True))["company_name"] == "Acme"

    command.downgrade(al, "0010")
    assert dump(db) == before

    command.upgrade(al, "head")
    copy(backup, db)
    assert dump(db) == before
