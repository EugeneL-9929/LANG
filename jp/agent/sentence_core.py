"""Database rules for Japanese sentence practice. AI never writes to SQLite."""

import random
import time


RETRY_SECONDS = 7 * 24 * 60 * 60
WORDS_PER_SENTENCE = 2
GRAMMAR_PER_SENTENCE = 2


def known_counts(study):
    return (
        study.execute("SELECT COUNT(*) FROM STUDY_WORD WHERE KNOWN = 1").fetchone()[0],
        study.execute("SELECT COUNT(*) FROM STUDY_GRAMMAR WHERE KNOWN = 1").fetchone()[0],
    )


def weighted_ids(rows, count, rng=None):
    """Sample distinct IDs; fewer completed rounds means greater weight."""
    rng = rng or random.Random()
    candidates = list(rows)
    if len(candidates) < count:
        raise ValueError(f"Need at least {count} eligible entries")
    chosen = []
    for _ in range(count):
        weights = [1 / max(round_number, 1) for _item_id, round_number in candidates]
        index = rng.choices(range(len(candidates)), weights=weights, k=1)[0]
        chosen.append(candidates.pop(index)[0])
    return chosen


def choose_targets(study, rng=None):
    word_rows = study.execute(
        "SELECT WORD_ID, ROUND FROM STUDY_WORD WHERE KNOWN = 1"
    ).fetchall()
    grammar_rows = study.execute(
        "SELECT GRAMMAR_ID, ROUND FROM STUDY_GRAMMAR WHERE KNOWN = 1"
    ).fetchall()
    if len(word_rows) < WORDS_PER_SENTENCE or len(grammar_rows) < GRAMMAR_PER_SENTENCE:
        raise ValueError("Need at least 2 known words and 2 known grammar items")
    return (
        weighted_ids(word_rows, WORDS_PER_SENTENCE, rng),
        weighted_ids(grammar_rows, GRAMMAR_PER_SENTENCE, rng),
    )


def candidate_pool(study, word_count=50, grammar_count=20, rng=None):
    """Offer weighted known items so the AI can pick a coherent combination."""
    word_rows = study.execute(
        "SELECT WORD_ID, ROUND FROM STUDY_WORD WHERE KNOWN = 1"
    ).fetchall()
    grammar_rows = study.execute(
        "SELECT GRAMMAR_ID, ROUND FROM STUDY_GRAMMAR WHERE KNOWN = 1"
    ).fetchall()
    return (
        weighted_ids(word_rows, min(word_count, len(word_rows)), rng),
        weighted_ids(grammar_rows, min(grammar_count, len(grammar_rows)), rng),
    )


def next_task(study, now=None):
    """Resume an unfinished task, then retry a failed task after seven days."""
    now = int(time.time()) if now is None else int(now)
    row = study.execute(
        "SELECT ID FROM MAKE_SENTENCE WHERE CORRECTNESS IS NULL "
        "ORDER BY ID LIMIT 1"
    ).fetchone()
    if row:
        return row[0]
    row = study.execute(
        "SELECT ID FROM MAKE_SENTENCE "
        "WHERE CORRECTNESS = 0 AND TIME <= ? "
        "ORDER BY TIME, ID LIMIT 1",
        (now - RETRY_SECONDS,),
    ).fetchone()
    return row[0] if row else None


def create_task(study, chinese, target, word_ids, grammar_ids):
    if not chinese.strip():
        raise ValueError("Chinese sentence cannot be empty")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Japanese target cannot be empty")
    if (len(set(word_ids)) < WORDS_PER_SENTENCE or len(set(grammar_ids)) < GRAMMAR_PER_SENTENCE
            or len(word_ids) != len(set(word_ids)) or len(grammar_ids) != len(set(grammar_ids))):
        raise ValueError("A task needs at least 2 distinct words and 2 distinct grammar items")
    for table, column, ids in (
        ("STUDY_WORD", "WORD_ID", word_ids),
        ("STUDY_GRAMMAR", "GRAMMAR_ID", grammar_ids),
    ):
        placeholders = ",".join("?" for _ in ids)
        eligible = study.execute(
            f"SELECT {column} FROM {table} WHERE KNOWN = 1 AND {column} IN ({placeholders})",
            ids,
        ).fetchall()
        if len(eligible) != len(set(ids)):
            raise ValueError("Sentence target is no longer marked known")
    with study:
        sentence_id = study.execute(
            "INSERT INTO MAKE_SENTENCE (TARGET, ITEM, CORRECTNESS, TIME, CHN) "
            "VALUES (?, '', NULL, NULL, ?)",
            (target.strip(), chinese.strip()),
        ).lastrowid
        study.executemany(
            "INSERT INTO SENTENCE_WORD (SENTENCE_ID, WORD_ID) VALUES (?, ?)",
            ((sentence_id, item_id) for item_id in word_ids),
        )
        study.executemany(
            "INSERT INTO SENTENCE_GRAMMAR (SENTENCE_ID, GRAMMAR_ID) VALUES (?, ?)",
            ((sentence_id, item_id) for item_id in grammar_ids),
        )
    return sentence_id


def set_target_if_empty(study, sentence_id, target):
    """Fill a legacy target once without changing a student answer or grade."""
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Japanese target cannot be empty")
    with study:
        result = study.execute(
            "UPDATE MAKE_SENTENCE SET TARGET = ? WHERE ID = ? AND TARGET = ''",
            (target.strip(), sentence_id),
        )
        if result.rowcount != 1:
            raise ValueError("Sentence target is already set or task is missing")


def replace_unanswered_task(study, sentence_id, chinese, target, word_ids, grammar_ids):
    """Replace an old unanswered prompt after validating a coherent new pair."""
    if not chinese.strip() or not target.strip():
        raise ValueError("Sentence prompt and target cannot be empty")
    with study:
        result = study.execute(
            "UPDATE MAKE_SENTENCE SET CHN = ?, TARGET = ? "
            "WHERE ID = ? AND CORRECTNESS IS NULL AND ITEM = '' AND TARGET = ''",
            (chinese.strip(), target.strip(), sentence_id),
        )
        if result.rowcount != 1:
            raise ValueError("Only an unanswered task can receive a new prompt")
        study.execute("DELETE FROM SENTENCE_WORD WHERE SENTENCE_ID = ?", (sentence_id,))
        study.execute("DELETE FROM SENTENCE_GRAMMAR WHERE SENTENCE_ID = ?", (sentence_id,))
        study.executemany(
            "INSERT INTO SENTENCE_WORD (SENTENCE_ID, WORD_ID) VALUES (?, ?)",
            ((sentence_id, item_id) for item_id in word_ids),
        )
        study.executemany(
            "INSERT INTO SENTENCE_GRAMMAR (SENTENCE_ID, GRAMMAR_ID) VALUES (?, ?)",
            ((sentence_id, item_id) for item_id in grammar_ids),
        )


def task_targets(study, sentence_id):
    word_ids = [row[0] for row in study.execute(
        "SELECT WORD_ID FROM SENTENCE_WORD WHERE SENTENCE_ID = ? ORDER BY WORD_ID",
        (sentence_id,),
    )]
    grammar_ids = [row[0] for row in study.execute(
        "SELECT GRAMMAR_ID FROM SENTENCE_GRAMMAR WHERE SENTENCE_ID = ? ORDER BY GRAMMAR_ID",
        (sentence_id,),
    )]
    return word_ids, grammar_ids


def save_answer(study, sentence_id, answer, now=None):
    if not answer.strip():
        raise ValueError("Japanese answer cannot be empty")
    now = int(time.time()) if now is None else int(now)
    task = study.execute(
        "SELECT CORRECTNESS, TIME FROM MAKE_SENTENCE WHERE ID = ?", (sentence_id,)
    ).fetchone()
    if task is None or task[0] == 1:
        raise ValueError("Sentence task is missing or already complete")
    if task[0] == 0 and (task[1] is None or now - task[1] < RETRY_SECONDS):
        raise ValueError("This failed sentence is not due for retry yet")
    with study:
        result = study.execute(
            "UPDATE MAKE_SENTENCE SET ITEM = ?, CORRECTNESS = NULL "
            "WHERE ID = ? AND CORRECTNESS IS NOT 1",
            (answer.strip(), sentence_id),
        )
        if result.rowcount != 1:
            raise ValueError("Sentence task is missing or already complete")


def finish_attempt(study, sentence_id, correct, used_word_ids=(),
                   used_grammar_ids=(), now=None):
    """Grade the student answer without changing the pre-generated target."""
    now = int(time.time()) if now is None else int(now)
    used_word_ids = list(dict.fromkeys(used_word_ids))
    used_grammar_ids = list(dict.fromkeys(used_grammar_ids))
    with study:
        if correct:
            for table, column, ids in (
                ("WORD_REF", "ID", used_word_ids),
                ("GRAMMAR_REF", "ID", used_grammar_ids),
            ):
                if any(not isinstance(item_id, int) or isinstance(item_id, bool) for item_id in ids):
                    raise ValueError("AI returned an invalid database ID")
                if ids:
                    placeholders = ",".join("?" for _ in ids)
                    found = study.execute(
                        f"SELECT COUNT(*) FROM {table} "
                        f"WHERE {column} IN ({placeholders})", ids
                    ).fetchone()[0]
                    if found != len(ids):
                        raise ValueError("AI returned an ID absent from Japanese.db")
        result = study.execute(
            "UPDATE MAKE_SENTENCE SET CORRECTNESS = ?, TIME = ? "
            "WHERE ID = ? AND CORRECTNESS IS NULL AND ITEM <> '' AND TARGET <> ''",
            (int(bool(correct)), now, sentence_id),
        )
        if result.rowcount != 1:
            raise ValueError("Sentence needs an ungraded Japanese answer")
        if correct:
            study.executemany(
                "UPDATE STUDY_WORD SET ROUND = ROUND + 1, "
                "KNOWN = CASE WHEN ROUND + 1 >= 3 THEN 1 ELSE KNOWN END "
                "WHERE WORD_ID = ?",
                ((item_id,) for item_id in used_word_ids),
            )
            study.executemany(
                "UPDATE STUDY_GRAMMAR SET ROUND = ROUND + 1, "
                "KNOWN = CASE WHEN ROUND + 1 >= 3 THEN 1 ELSE KNOWN END "
                "WHERE GRAMMAR_ID = ?",
                ((item_id,) for item_id in used_grammar_ids),
            )
