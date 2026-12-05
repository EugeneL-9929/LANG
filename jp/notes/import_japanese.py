"""Build Japanese.db from the JLPT vocabulary and grammar CSV files."""

import csv
import os
import re
import shutil
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT.parent / "Japanese.db"
TEMP_DB = ROOT.parent / "Japanese.db.tmp"
MIRROR_DB = ROOT / "Japanese.db"
MIRROR_TEMP_DB = ROOT / "Japanese.db.tmp"
MEANING_NUMBER = re.compile(r"(?<!\d)([1-9]\d*)[.．]")
FORMATION_NUMBER = re.compile(r"（([1-9]\d*)）")
ACCENT_DIGITS = {symbol: number for number, symbol in enumerate("⓪①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳")}


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from csv.DictReader(source)


def numbered_entries(value, number_pattern):
    """Split at explicit numbering, retaining any unnumbered introduction."""
    value = value.strip()
    if not value:
        return []
    matches = list(number_pattern.finditer(value))
    if not matches:
        return [(None, value)]
    parts = []
    prefix = value[: matches[0].start()].strip(" ；;")
    if prefix:
        parts.append((None, prefix))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(value)
        part = value[match.end() : end].strip(" ；;")
        if part:
            parts.append((int(match.group(1)), part))
    return parts


def get_id(connection, table, item, cache):
    key = (table, item)
    if key not in cache:
        connection.execute(f"INSERT OR IGNORE INTO {table} (ITEM) VALUES (?)", (item,))
        cache[key] = connection.execute(
            f"SELECT ID FROM {table} WHERE ITEM = ?", (item,)
        ).fetchone()[0]
    return cache[key]


def build():
    if TEMP_DB.exists() or MIRROR_TEMP_DB.exists():
        raise SystemExit("A temporary database already exists; check before rebuilding")
    connection = sqlite3.connect(TEMP_DB)
    connection.execute("PRAGMA foreign_keys = ON")
    cache = {}
    try:
        connection.executescript((ROOT / "Japanese.sql").read_text(encoding="utf-8"))
        with connection:
            for level in range(1, 6):
                path = ROOT / "vocabulary" / f"N{level}_vocabulary.csv"
                for row in rows(path):
                    if row["level"] != f"N{level}":
                        raise ValueError(f"Wrong level in {path}: {row['level']}")
                    cursor = connection.execute(
                        "INSERT INTO WORD (LEVEL, ITEM, HIRAGANA, CHN) VALUES (?, ?, ?, ?)",
                        (level, row["word"], row["reading"], row["meaning_zh"]),
                    )
                    word_id = cursor.lastrowid
                    for pos in row["pos"].split("/"):
                        type_id = get_id(connection, "TYPE", pos.strip(), cache)
                        connection.execute(
                            "INSERT OR IGNORE INTO WORD_TYPE VALUES (?, ?)", (word_id, type_id)
                        )
                    for symbol in row["accent"].strip():
                        if symbol not in ACCENT_DIGITS:
                            raise ValueError(f"Unknown accent {symbol!r} in {path}: {row['word']}")
                        tone_id = get_id(connection, "TONE", ACCENT_DIGITS[symbol], cache)
                        connection.execute(
                            "INSERT OR IGNORE INTO WORD_TONE VALUES (?, ?)", (word_id, tone_id)
                        )

            for level in range(1, 6):
                path = ROOT / "grammar" / f"N{level}_grammar.csv"
                for row in rows(path):
                    if row["level"] != f"N{level}":
                        raise ValueError(f"Wrong level in {path}: {row['level']}")
                    pattern_id = connection.execute(
                        "INSERT INTO PATTERN (ITEM) VALUES (?)", (row["pattern"].strip(),)
                    ).lastrowid
                    formation_entries = []
                    for number, formation in numbered_entries(row["formation"], FORMATION_NUMBER):
                        connection.execute(
                            "INSERT OR IGNORE INTO FORMATION (ITEM, PATTERN_ID) VALUES (?, ?)",
                            (formation, pattern_id),
                        )
                        formation_id = connection.execute(
                            "SELECT ID FROM FORMATION WHERE ITEM = ? AND PATTERN_ID = ?",
                            (formation, pattern_id),
                        ).fetchone()[0]
                        formation_entries.append((number, formation_id))
                    meaning_entries = numbered_entries(row["meaning_zh"], MEANING_NUMBER)
                    meaning_numbers = [number for number, _ in meaning_entries if number is not None]
                    formation_numbers = [number for number, _ in formation_entries if number is not None]
                    aligned = bool(meaning_numbers) and meaning_numbers == formation_numbers
                    for number, meaning in meaning_entries:
                        grammar_id = connection.execute(
                            "INSERT INTO GRAMMAR (LEVEL, CHN, PATTERN_ID) VALUES (?, ?, ?)",
                            (level, meaning, pattern_id),
                        ).lastrowid
                        linked = (
                            [formation_id for form_number, formation_id in formation_entries if form_number == number]
                            if aligned and number is not None
                            else [formation_id for _, formation_id in formation_entries]
                        )
                        for formation_id in linked:
                            connection.execute(
                                "INSERT OR IGNORE INTO GRAMMAR_FORMATION VALUES (?, ?)",
                                (grammar_id, formation_id),
                            )

        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ValueError(f"Foreign key violations: {violations[:5]}")
        for table in ("WORD", "TYPE", "TONE", "WORD_TYPE", "WORD_TONE", "PATTERN", "FORMATION", "GRAMMAR", "GRAMMAR_FORMATION"):
            count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table}: {count}")
        connection.close()
        shutil.copyfile(TEMP_DB, MIRROR_TEMP_DB)
        os.replace(TEMP_DB, DB)
        os.replace(MIRROR_TEMP_DB, MIRROR_DB)
    except Exception:
        connection.close()
        TEMP_DB.unlink(missing_ok=True)
        MIRROR_TEMP_DB.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    build()
