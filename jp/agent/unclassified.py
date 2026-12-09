"""Store valid sentence items that are absent from the Japanese reference DB."""

import sqlite3
from pathlib import Path


DB_DIR = Path(__file__).resolve().parent.parent / "db"
DATABASE = DB_DIR / "Unclassified.db"
SCHEMA = DB_DIR / "Unclassified.sql"
REQUIRED_TABLES = {
    "WORD", "TYPE", "TONE", "WORD_TYPE", "WORD_TONE",
    "PATTERN", "FORMATION", "GRAMMAR", "GRAMMAR_FORMATION",
}


def open_unclassified(path=DATABASE, schema=SCHEMA):
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        if not tables:
            connection.executescript(schema.read_text(encoding="utf-8"))
        elif not REQUIRED_TABLES <= tables:
            raise ValueError(f"Unclassified database has missing tables: {path}")
        return connection
    except Exception:
        connection.close()
        raise


def _text(value, field, required=True):
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ValueError(f"AI returned invalid {field}")
    value = value.strip()
    if required and not value:
        raise ValueError(f"AI returned empty {field}")
    if len(value) > 300:
        raise ValueError(f"AI returned overly long {field}")
    return value or None


def _strings(value, field):
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError(f"AI returned invalid {field}")
    return list(dict.fromkeys(_text(item, field) for item in value))


def save_unknown(japanese, unclassified, words, grammar):
    """Deduplicate AI-proposed items; reject ones already present in Japanese.db."""
    if not isinstance(words, list) or not isinstance(grammar, list):
        raise ValueError("AI returned invalid unclassified items")
    if len(words) > 30 or len(grammar) > 30:
        raise ValueError("AI returned too many unclassified items")
    saved_words = []
    saved_grammar = []
    with unclassified:
        for entry in words:
            if not isinstance(entry, dict):
                raise ValueError("AI returned invalid unclassified word")
            item = _text(entry.get("item"), "word item")
            reading = _text(entry.get("hiragana"), "word hiragana", required=False)
            meaning = _text(entry.get("chn"), "word Chinese meaning", required=False)
            types = _strings(entry.get("types", []), "word types")
            tones = entry.get("tones", [])
            if (not isinstance(tones, list) or len(tones) > 20
                    or any(type(tone) is not int or not 0 <= tone <= 20 for tone in tones)):
                raise ValueError("AI returned invalid word tones")
            if japanese.execute(
                "SELECT 1 FROM WORD WHERE ITEM = ? "
                "AND (? IS NULL OR COALESCE(HIRAGANA, '') = ?) LIMIT 1",
                (item, reading, reading),
            ).fetchone():
                continue
            row = unclassified.execute(
                "SELECT ID FROM WORD WHERE ITEM = ? AND COALESCE(HIRAGANA, '') = ? LIMIT 1",
                (item, reading or ""),
            ).fetchone()
            if row:
                word_id = row[0]
            else:
                word_id = unclassified.execute(
                    "INSERT INTO WORD (ITEM, HIRAGANA, CHN) VALUES (?, ?, ?)",
                    (item, reading, meaning),
                ).lastrowid
            for kind in types:
                unclassified.execute("INSERT OR IGNORE INTO TYPE (ITEM) VALUES (?)", (kind,))
                type_id = unclassified.execute(
                    "SELECT ID FROM TYPE WHERE ITEM = ?", (kind,)
                ).fetchone()[0]
                unclassified.execute(
                    "INSERT OR IGNORE INTO WORD_TYPE (WORD_ID, TYPE_ID) VALUES (?, ?)",
                    (word_id, type_id),
                )
            for tone in set(tones):
                unclassified.execute("INSERT OR IGNORE INTO TONE (ITEM) VALUES (?)", (tone,))
                tone_id = unclassified.execute(
                    "SELECT ID FROM TONE WHERE ITEM = ?", (tone,)
                ).fetchone()[0]
                unclassified.execute(
                    "INSERT OR IGNORE INTO WORD_TONE (WORD_ID, TONE_ID) VALUES (?, ?)",
                    (word_id, tone_id),
                )
            if (word_id, item) not in saved_words:
                saved_words.append((word_id, item))

        for entry in grammar:
            if not isinstance(entry, dict):
                raise ValueError("AI returned invalid unclassified grammar")
            pattern = _text(entry.get("pattern"), "grammar pattern")
            meaning = _text(entry.get("chn"), "grammar Chinese meaning")
            formations = _strings(entry.get("formations", []), "grammar formations")
            if japanese.execute(
                "SELECT 1 FROM GRAMMAR g JOIN PATTERN p ON p.ID = g.PATTERN_ID "
                "WHERE p.ITEM = ? AND g.CHN = ? LIMIT 1",
                (pattern, meaning),
            ).fetchone():
                continue
            row = unclassified.execute(
                "SELECT ID FROM PATTERN WHERE ITEM = ? LIMIT 1", (pattern,)
            ).fetchone()
            if row:
                pattern_id = row[0]
            else:
                pattern_id = unclassified.execute(
                    "INSERT INTO PATTERN (ITEM) VALUES (?)", (pattern,)
                ).lastrowid
            row = unclassified.execute(
                "SELECT ID FROM GRAMMAR WHERE PATTERN_ID = ? AND CHN = ? LIMIT 1",
                (pattern_id, meaning),
            ).fetchone()
            if row:
                grammar_id = row[0]
            else:
                grammar_id = unclassified.execute(
                    "INSERT INTO GRAMMAR (CHN, PATTERN_ID) VALUES (?, ?)",
                    (meaning, pattern_id),
                ).lastrowid
            for formation in formations:
                unclassified.execute(
                    "INSERT OR IGNORE INTO FORMATION (ITEM, PATTERN_ID) VALUES (?, ?)",
                    (formation, pattern_id),
                )
                formation_id = unclassified.execute(
                    "SELECT ID FROM FORMATION WHERE ITEM = ? AND PATTERN_ID = ?",
                    (formation, pattern_id),
                ).fetchone()[0]
                unclassified.execute(
                    "INSERT OR IGNORE INTO GRAMMAR_FORMATION (GRAMMAR_ID, FORMATION_ID) VALUES (?, ?)",
                    (grammar_id, formation_id),
                )
            if (grammar_id, pattern) not in saved_grammar:
                saved_grammar.append((grammar_id, pattern))
    return saved_words, saved_grammar
