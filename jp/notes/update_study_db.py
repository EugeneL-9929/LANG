"""Migrate Study.db and import Japanese CSV example sentences."""

import csv
import os
import sqlite3
from pathlib import Path

from grammar_example_mapping import SENSE_INDEX_BY_PATTERN


ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "db"
JAPANESE_DB = DB_DIR / "Japanese.db"
STUDY_DB = DB_DIR / "Study.db"
SCHEMA = DB_DIR / "Study.sql"
TEMP = DB_DIR / "Study.db.update.tmp"
BACKUP = DB_DIR / "Study.db.before_sense_mapping.bak"


def csv_rows(folder, suffix):
    for level in range(1, 6):
        path = ROOT / folder / f"N{level}_{suffix}.csv"
        with path.open(encoding="utf-8-sig", newline="") as source:
            yield from csv.DictReader(source)


def copy_existing(old, new, table, columns):
    existing = {row[1] for row in old.execute(f"PRAGMA table_info({table})")}
    if not existing:
        return
    select = ", ".join(
        column if column in existing else "''" if column == "TARGET" else "NULL"
        for column in columns
    )
    fields = ", ".join(columns)
    placeholders = ", ".join("?" for _ in columns)
    new.executemany(
        f"INSERT INTO {table} ({fields}) VALUES ({placeholders})",
        old.execute(f"SELECT {select} FROM {table}"),
    )


def update():
    if TEMP.exists():
        raise SystemExit(f"Temporary database already exists: {TEMP}")
    if not STUDY_DB.exists() or not JAPANESE_DB.exists():
        raise SystemExit("Study.db and Japanese.db must both exist")

    old = sqlite3.connect(f"file:{STUDY_DB}?mode=ro", uri=True)
    japanese = sqlite3.connect(f"file:{JAPANESE_DB}?mode=ro", uri=True)
    new = sqlite3.connect(TEMP)
    new.execute("PRAGMA foreign_keys = ON")
    try:
        old_example_columns = {row[1] for row in old.execute("PRAGMA table_info(EXAMPLE_WORD)")}
        if "SOURCE_NO" not in old_example_columns and old.execute(
            "SELECT COUNT(*) FROM EXAMPLE_WORD"
        ).fetchone()[0]:
            raise ValueError("Study.db already uses the current example schema; refusing to duplicate examples")
        if not BACKUP.exists():
            backup = sqlite3.connect(BACKUP)
            try:
                old.backup(backup)
            finally:
                backup.close()

        new.executescript(SCHEMA.read_text(encoding="utf-8"))
        word_rows = list(csv_rows("vocabulary", "vocabulary"))
        words = japanese.execute(
            "SELECT ID, LEVEL, ITEM, HIRAGANA, CHN FROM WORD ORDER BY ID"
        ).fetchall()
        if len(word_rows) != len(words):
            raise ValueError("Vocabulary CSV and WORD row counts differ")
        for source, target in zip(word_rows, words):
            if (int(source["level"][1:]), source["word"], source["reading"], source["meaning_zh"]) != target[1:]:
                raise ValueError(f"Vocabulary ID mismatch at WORD.ID={target[0]}")

        grammar_rows = list(csv_rows("grammar", "grammar"))
        patterns = japanese.execute("SELECT ID, ITEM FROM PATTERN ORDER BY ID").fetchall()
        if len(grammar_rows) != len(patterns):
            raise ValueError("Grammar CSV and PATTERN row counts differ")
        grammar_by_pattern = {}
        for pattern_id, level, grammar_id in japanese.execute(
            "SELECT PATTERN_ID, LEVEL, ID FROM GRAMMAR ORDER BY ID"
        ):
            grammar_by_pattern.setdefault(pattern_id, []).append((level, grammar_id))
        for source, (pattern_id, pattern) in zip(grammar_rows, patterns):
            if source["pattern"] != pattern:
                raise ValueError(f"Grammar pattern mismatch at PATTERN.ID={pattern_id}")
            if not grammar_by_pattern.get(pattern_id) or any(
                level != int(source["level"][1:]) for level, _ in grammar_by_pattern[pattern_id]
            ):
                raise ValueError(f"Grammar level mismatch at PATTERN.ID={pattern_id}")

        with new:
            new.executemany("INSERT INTO WORD_REF (ID) VALUES (?)", ((row[0],) for row in words))
            new.executemany(
                "INSERT INTO GRAMMAR_REF (ID) VALUES (?)",
                japanese.execute("SELECT ID FROM GRAMMAR ORDER BY ID"),
            )
            for table, columns in (
                ("STUDY_WORD", ("ID", "WORD_ID", "ROUND", "KNOWN")),
                ("STUDY_GRAMMAR", ("ID", "GRAMMAR_ID", "ROUND", "KNOWN")),
                ("MAKE_SENTENCE", ("ID", "TARGET", "ITEM", "CORRECTNESS", "TIME", "CHN")),
                ("SENTENCE_WORD", ("SENTENCE_ID", "WORD_ID")),
                ("SENTENCE_GRAMMAR", ("SENTENCE_ID", "GRAMMAR_ID")),
            ):
                copy_existing(old, new, table, columns)

            # Keep examples entered by the user; replace the previously generated
            # source examples, whose SOURCE_NO was set by the old importer.
            for table, key in (("EXAMPLE_WORD", "WORD_ID"), ("EXAMPLE_GRAMMAR", "GRAMMAR_ID")):
                columns = {row[1] for row in old.execute(f"PRAGMA table_info({table})")}
                condition = "WHERE SOURCE_NO IS NULL" if "SOURCE_NO" in columns else ""
                new.executemany(
                    f"INSERT INTO {table} (ID, {key}, ITEM, CHN) VALUES (?, ?, ?, ?)",
                    old.execute(f"SELECT ID, {key}, ITEM, CHN FROM {table} {condition}"),
                )

            new.executemany(
                "INSERT OR IGNORE INTO STUDY_WORD (WORD_ID) VALUES (?)",
                ((row[0],) for row in words),
            )
            new.executemany(
                "INSERT OR IGNORE INTO STUDY_GRAMMAR (GRAMMAR_ID) VALUES (?)",
                japanese.execute("SELECT ID FROM GRAMMAR ORDER BY ID"),
            )
            for source, (word_id, *_rest) in zip(word_rows, words):
                if source["ex1_ja"].strip():
                    new.execute(
                        "INSERT INTO EXAMPLE_WORD (WORD_ID, ITEM, CHN) VALUES (?, ?, ?)",
                        (word_id, source["ex1_ja"].strip(), source["ex1_zh"].strip()),
                    )
            multi_pattern_ids = {pid for pid, meanings in grammar_by_pattern.items() if len(meanings) > 1}
            if set(SENSE_INDEX_BY_PATTERN) != multi_pattern_ids:
                raise ValueError("Reviewed grammar mapping does not cover every multi-meaning pattern")
            for source, (pattern_id, _pattern) in zip(grammar_rows, patterns):
                meanings = grammar_by_pattern[pattern_id]
                examples = [number for number in range(1, 5) if source[f"ex{number}_ja"].strip()]
                chosen = SENSE_INDEX_BY_PATTERN.get(pattern_id, [1] * len(examples))
                if len(chosen) != len(examples) or any(index < 1 or index > len(meanings) for index in chosen):
                    raise ValueError(f"Invalid example mapping for PATTERN.ID={pattern_id}")
                for number, index in zip(examples, chosen):
                    grammar_id = meanings[index - 1][1]
                    new.execute(
                        "INSERT INTO EXAMPLE_GRAMMAR (GRAMMAR_ID, ITEM, CHN) VALUES (?, ?, ?)",
                        (grammar_id, source[f"ex{number}_ja"].strip(), source[f"ex{number}_zh"].strip()),
                    )

        for table in ("STUDY_WORD", "STUDY_GRAMMAR", "MAKE_SENTENCE", "SENTENCE_WORD", "SENTENCE_GRAMMAR"):
            old_columns = [row[1] for row in old.execute(f"PRAGMA table_info({table})")]
            old_rows = old.execute(f"SELECT {', '.join(old_columns)} FROM {table} ORDER BY 1").fetchall()
            new_rows = new.execute(f"SELECT {', '.join(old_columns)} FROM {table} ORDER BY 1").fetchall()
            if table in ("STUDY_WORD", "STUDY_GRAMMAR"):
                if not set(old_rows).issubset(set(new_rows)):
                    raise ValueError(f"Existing {table} progress changed")
            elif old_rows != new_rows:
                raise ValueError(f"Existing {table} rows changed")
        if new.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        violations = new.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign key violations: {violations[:5]}")

        counts = {table: new.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in ("WORD_REF", "GRAMMAR_REF", "STUDY_WORD", "STUDY_GRAMMAR", "EXAMPLE_WORD", "EXAMPLE_GRAMMAR")}
        old.close()
        japanese.close()
        new.close()
        os.replace(TEMP, STUDY_DB)
        print(counts)
        print(f"Backup: {BACKUP}")
    except Exception:
        old.close()
        japanese.close()
        new.close()
        TEMP.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    update()
