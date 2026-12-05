"""Migrate Japanese.db from PATTERN_FORMATION to FORMATION.PATTERN_ID."""

import os
import shutil
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / "Japanese.db"
MIRROR = ROOT / "Japanese.db"
BACKUP = ROOT.parent / "Japanese.db.before_formation.db"
TEMP = ROOT.parent / "Japanese.db.migrate.tmp"
MIRROR_TEMP = ROOT / "Japanese.db.migrate.tmp"


def tables(connection):
    return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def migrate():
    if TEMP.exists() or MIRROR_TEMP.exists():
        raise SystemExit("Temporary migration database already exists")
    old = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    if "PATTERN_FORMATION" not in tables(old):
        old.close()
        raise SystemExit("Source database does not have the old PATTERN_FORMATION table")
    new = sqlite3.connect(TEMP)
    new.execute("PRAGMA foreign_keys = ON")
    try:
        new.executescript((ROOT / "Japanese.sql").read_text(encoding="utf-8"))
        with new:
            for table, columns in (
                ("WORD", "ID, LEVEL, ITEM, HIRAGANA, CHN"),
                ("TYPE", "ID, ITEM"),
                ("TONE", "ID, ITEM"),
                ("WORD_TYPE", "WORD_ID, TYPE_ID"),
                ("WORD_TONE", "WORD_ID, TONE_ID"),
                ("PATTERN", "ID, ITEM"),
                ("GRAMMAR", "ID, LEVEL, CHN, PATTERN_ID"),
            ):
                placeholders = ", ".join("?" for _ in columns.split(", "))
                new.executemany(
                    f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                    old.execute(f"SELECT {columns} FROM {table}"),
                )

            associations = old.execute(
                "SELECT f.ID, f.ITEM, pf.PATTERN_ID "
                "FROM FORMATION f JOIN PATTERN_FORMATION pf ON pf.FORMATION_ID = f.ID "
                "ORDER BY f.ID, pf.PATTERN_ID"
            ).fetchall()
            id_map = {}
            first_association = {}
            for old_id, item, pattern_id in associations:
                first_association.setdefault(old_id, (item, pattern_id))
            for old_id, (item, pattern_id) in first_association.items():
                new.execute(
                    "INSERT INTO FORMATION (ID, ITEM, PATTERN_ID) VALUES (?, ?, ?)",
                    (old_id, item, pattern_id),
                )
                id_map[(old_id, pattern_id)] = old_id
            for old_id, item, pattern_id in associations:
                if (old_id, pattern_id) in id_map:
                    continue
                new_id = new.execute(
                    "INSERT INTO FORMATION (ITEM, PATTERN_ID) VALUES (?, ?)",
                    (item, pattern_id),
                ).lastrowid
                id_map[(old_id, pattern_id)] = new_id

            links = old.execute(
                "SELECT gf.GRAMMAR_ID, g.PATTERN_ID, gf.FORMATION_ID "
                "FROM GRAMMAR_FORMATION gf JOIN GRAMMAR g ON g.ID = gf.GRAMMAR_ID"
            )
            for grammar_id, pattern_id, old_formation_id in links:
                new.execute(
                    "INSERT INTO GRAMMAR_FORMATION (GRAMMAR_ID, FORMATION_ID) VALUES (?, ?)",
                    (grammar_id, id_map[(old_formation_id, pattern_id)]),
                )

        for table in ("WORD", "TYPE", "TONE", "WORD_TYPE", "WORD_TONE", "PATTERN", "GRAMMAR", "GRAMMAR_FORMATION"):
            old_count = old.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            new_count = new.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if old_count != new_count:
                raise ValueError(f"{table}: {old_count} old rows, {new_count} new rows")
        if len(associations) != new.execute("SELECT COUNT(*) FROM FORMATION").fetchone()[0]:
            raise ValueError("Formation association count changed")
        if new.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Integrity check failed")
        if new.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Foreign key check failed")

        old.close()
        new.close()
        shutil.copy2(DB, BACKUP)
        shutil.copyfile(TEMP, MIRROR_TEMP)
        os.replace(MIRROR_TEMP, MIRROR)
        os.replace(TEMP, DB)
        print(f"Migrated {DB} and {MIRROR}; backup: {BACKUP}")
    except Exception:
        old.close()
        new.close()
        TEMP.unlink(missing_ok=True)
        MIRROR_TEMP.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    migrate()
