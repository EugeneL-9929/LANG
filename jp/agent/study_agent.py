#!/usr/bin/env python3
"""Interactive word and grammar study commands for Japanese.db."""

import argparse
import random
import sqlite3
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DB_DIR = ROOT / "db"
JAPANESE_DB = DB_DIR / "Japanese.db"
STUDY_DB = DB_DIR / "Study.db"
STUDY_SCHEMA = DB_DIR / "Study.sql"


def level_number(value):
    text = value.upper().removeprefix("N")
    if text not in {"1", "2", "3", "4", "5"}:
        raise argparse.ArgumentTypeError("level must be 1–5 or N1–N5")
    return int(text)


def open_databases(study_path=STUDY_DB, japanese_path=JAPANESE_DB):
    if not japanese_path.is_file():
        raise FileNotFoundError(f"Japanese database not found: {japanese_path}")
    japanese = sqlite3.connect(f"file:{japanese_path}?mode=ro", uri=True)
    study = None
    try:
        study = sqlite3.connect(study_path)
        study.execute("PRAGMA foreign_keys = ON")
        study.executescript(STUDY_SCHEMA.read_text(encoding="utf-8"))
        for table, reference in (("STUDY_WORD", "WORD_REF"), ("STUDY_GRAMMAR", "GRAMMAR_REF")):
            targets = {row[2] for row in study.execute(f"PRAGMA foreign_key_list({table})")}
            if reference not in targets:
                raise ValueError(f"{table} needs migration; run python3 notes/update_study_db.py")
        word_ids = {row[0] for row in japanese.execute("SELECT ID FROM WORD")}
        grammar_ids = {row[0] for row in japanese.execute("SELECT ID FROM GRAMMAR")}
        with study:
            study.executemany(
                "INSERT OR IGNORE INTO WORD_REF (ID) VALUES (?)",
                ((item_id,) for item_id in word_ids),
            )
            study.executemany(
                "INSERT OR IGNORE INTO GRAMMAR_REF (ID) VALUES (?)",
                ((item_id,) for item_id in grammar_ids),
            )
            stale_words = {row[0] for row in study.execute("SELECT ID FROM WORD_REF")} - word_ids
            stale_grammar = {row[0] for row in study.execute("SELECT ID FROM GRAMMAR_REF")} - grammar_ids
            if stale_words or stale_grammar:
                raise ValueError("Study.db has IDs missing from Japanese.db; check the databases")
            study.executemany(
                "INSERT OR IGNORE INTO STUDY_WORD (WORD_ID) VALUES (?)",
                ((item_id,) for item_id in word_ids),
            )
            study.executemany(
                "INSERT OR IGNORE INTO STUDY_GRAMMAR (GRAMMAR_ID) VALUES (?)",
                ((item_id,) for item_id in grammar_ids),
            )
            columns = {row[1] for row in study.execute("PRAGMA table_info(MAKE_SENTENCE)")}
            if "TARGET" not in columns:
                study.execute("ALTER TABLE MAKE_SENTENCE ADD COLUMN TARGET TEXT NOT NULL DEFAULT ''")
            # Recover prompt links from the temporary target tables before
            # removing them. Earlier completed rows without such links cannot
            # have their original targets reconstructed.
            existing = {row[0] for row in study.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )}
            for target, link, column in (
                ("SENTENCE_TARGET_WORD", "SENTENCE_WORD", "WORD_ID"),
                ("SENTENCE_TARGET_GRAMMAR", "SENTENCE_GRAMMAR", "GRAMMAR_ID"),
            ):
                if target in existing:
                    study.execute(
                        f"DELETE FROM {link} WHERE SENTENCE_ID IN "
                        f"(SELECT DISTINCT SENTENCE_ID FROM {target})"
                    )
                    study.execute(
                        f"INSERT INTO {link} (SENTENCE_ID, {column}) "
                        f"SELECT SENTENCE_ID, {column} FROM {target}"
                    )
                    study.execute(f"DROP TABLE {target}")
        return japanese, study
    except Exception:
        if study is not None:
            study.close()
        japanese.close()
        raise


def study_table(kind):
    return ("STUDY_WORD", "WORD_ID", "WORD") if kind == "word" else (
        "STUDY_GRAMMAR", "GRAMMAR_ID", "GRAMMAR"
    )


def available_ids(kind, level, japanese, study, shown):
    table, id_column, source = study_table(kind)
    all_ids = [row[0] for row in japanese.execute(
        f"SELECT ID FROM {source} WHERE LEVEL = ?", (level,)
    )]
    known = {row[0] for row in study.execute(
        f"SELECT {id_column} FROM {table} WHERE KNOWN = 1"
    )}
    return [item_id for item_id in all_ids if item_id not in known and item_id not in shown]


def record_view(kind, item_id, study):
    table, id_column, _ = study_table(kind)
    with study:
        study.execute(
            f"INSERT INTO {table} ({id_column}, ROUND, KNOWN) VALUES (?, 1, 0) "
            f"ON CONFLICT({id_column}) DO UPDATE SET "
            "ROUND = ROUND + 1, "
            "KNOWN = CASE WHEN ROUND + 1 >= 3 THEN 1 ELSE 0 END",
            (item_id,),
        )
    return study.execute(
        f"SELECT ROUND, KNOWN FROM {table} WHERE {id_column} = ?", (item_id,)
    ).fetchone()


def mark_unknown(kind, item_id, study):
    table, id_column, _ = study_table(kind)
    with study:
        study.execute(
            f"INSERT INTO {table} ({id_column}, ROUND, KNOWN) VALUES (?, 0, 0) "
            f"ON CONFLICT({id_column}) DO UPDATE SET ROUND = 0, KNOWN = 0",
            (item_id,),
        )


def word_details(item_id, japanese, study):
    word = japanese.execute(
        "SELECT ID, LEVEL, ITEM, HIRAGANA, CHN FROM WORD WHERE ID = ?", (item_id,)
    ).fetchone()
    types = [row[0] for row in japanese.execute(
        "SELECT t.ITEM FROM WORD_TYPE wt JOIN TYPE t ON t.ID = wt.TYPE_ID "
        "WHERE wt.WORD_ID = ? ORDER BY t.ID", (item_id,)
    )]
    tones = [str(row[0]) for row in japanese.execute(
        "SELECT t.ITEM FROM WORD_TONE wt JOIN TONE t ON t.ID = wt.TONE_ID "
        "WHERE wt.WORD_ID = ? ORDER BY t.ITEM", (item_id,)
    )]
    examples = list(study.execute(
        "SELECT ITEM, CHN FROM EXAMPLE_WORD WHERE WORD_ID = ? ORDER BY ID", (item_id,)
    ))
    example_lines = "\n".join(
        f"    {number}. {ja}\n       中文: {zh or '—'}"
        for number, (ja, zh) in enumerate(examples, 1)
    ) or "    —"
    return (
        f"WORD #{word[0]} · N{word[1]}\n"
        f"  Word: {word[2]}\n"
        f"  Reading: {word[3] or '—'}\n"
        f"  Meaning: {word[4] or '—'}\n"
        f"  Type: {', '.join(types) or '—'}\n"
        f"  Tone: {', '.join(tones) or '—'}\n"
        f"  Examples:\n{example_lines}"
    )


def grammar_details(item_id, japanese, study):
    grammar = japanese.execute(
        "SELECT g.ID, g.LEVEL, g.CHN, p.ITEM FROM GRAMMAR g "
        "JOIN PATTERN p ON p.ID = g.PATTERN_ID WHERE g.ID = ?", (item_id,)
    ).fetchone()
    formations = [row[0] for row in japanese.execute(
        "SELECT f.ITEM FROM GRAMMAR_FORMATION gf "
        "JOIN FORMATION f ON f.ID = gf.FORMATION_ID "
        "WHERE gf.GRAMMAR_ID = ? ORDER BY f.ID", (item_id,)
    )]
    examples = list(study.execute(
        "SELECT ITEM, CHN FROM EXAMPLE_GRAMMAR "
        "WHERE GRAMMAR_ID = ? ORDER BY ID", (item_id,)
    ))
    example_lines = "\n".join(
        f"    {number}. {ja}\n       中文: {zh or '—'}"
        for number, (ja, zh) in enumerate(examples, 1)
    ) or "    —"
    formation_lines = "\n".join(f"    {number}. {item}" for number, item in enumerate(formations, 1)) or "    —"
    return (
        f"GRAMMAR #{grammar[0]} · N{grammar[1]}\n"
        f"  Pattern: {grammar[3]}\n"
        f"  Meaning: {grammar[2]}\n"
        f"  Formation:\n{formation_lines}\n"
        f"  Examples:\n{example_lines}"
    )


def reset_by_argument(kind, value, japanese, study):
    if kind == "word":
        matches = japanese.execute(
            "SELECT ID FROM WORD WHERE ITEM = ? ORDER BY ID", (value,)
        ).fetchall()
        if not matches:
            print(f"{value} NOT EXIST")
            return 1
        for (item_id,) in matches:
            mark_unknown(kind, item_id, study)
            print(f"{value} with WORD_ID {item_id}: MARK UNKNOWN")
        return 0

    try:
        item_id = int(value)
    except ValueError:
        print("Grammar ID must be an integer", file=sys.stderr)
        return 2
    match = japanese.execute(
        "SELECT g.ID, p.ITEM FROM GRAMMAR g "
        "JOIN PATTERN p ON p.ID = g.PATTERN_ID WHERE g.ID = ?", (item_id,)
    ).fetchone()
    if not match:
        print(f"Grammar ID {item_id} NOT EXIST")
        return 1
    mark_unknown(kind, item_id, study)
    print(f"{match[1]} with GRAMMAR_ID {item_id}: MARK UNKNOWN")
    return 0


def interactive(kind, level, japanese, study):
    shown = set()
    end_command = f"{kind}jp.end"
    while True:
        choices = available_ids(kind, level, japanese, study, shown)
        if not choices:
            remaining = available_ids(kind, level, japanese, study, set())
            if remaining:
                print(f"No more unseen {kind} entries in N{level} this session.")
            else:
                print(f"YOU KNOW ALL {kind.upper()} IN LEVEL N{level}!")
            return 0
        item_id = random.choice(choices)
        details = word_details if kind == "word" else grammar_details
        print("\n" + details(item_id, japanese, study))
        round_number, known = record_view(kind, item_id, study)
        print(f"  Study round: {round_number} · {'known' if known else 'unknown'}")
        shown.add(item_id)
        try:
            command = input(f"Enter = next; {end_command} = quit > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if command in {end_command, "quit", "q"}:
            return 0
        if command:
            print(f"Unknown command: {command}")


def main(kind, argv=None):
    parser = argparse.ArgumentParser(prog=f"{kind}jp")
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("-n", metavar="LEVEL", type=level_number, help="study N1–N5")
    commands.add_argument(
        "-unknown",
        metavar="WORD" if kind == "word" else "ID",
        help="reset a word" if kind == "word" else "reset a grammar ID",
    )
    args = parser.parse_args(argv)
    try:
        japanese, study = open_databases()
        try:
            if args.unknown is not None:
                return reset_by_argument(kind, args.unknown, japanese, study)
            return interactive(kind, args.n, japanese, study)
        finally:
            study.close()
            japanese.close()
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"{kind}jp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit("Run ./wordjp or ./grammarjp")
