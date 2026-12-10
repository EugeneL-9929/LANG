#!/usr/bin/env python3
"""Chinese-to-Japanese sentence practice with OpenAI or DeepSeek grading."""

import argparse
import re
import sqlite3
import sys
from datetime import datetime

from .sentence_ai import SentenceAI, TargetGenerationError, load_config
from .sentence_core import (
    RETRY_SECONDS,
    candidate_pool,
    create_task,
    finish_attempt,
    known_counts,
    next_task,
    replace_unanswered_task,
    save_answer,
    set_target_if_empty,
    task_targets,
)
from .study_agent import grammar_details, open_databases, word_details
from .unclassified import open_unclassified, save_unknown


def target_context(japanese, word_ids, grammar_ids):
    words = []
    grammar = []
    for word_id in word_ids:
        row = japanese.execute(
            "SELECT ID, LEVEL, ITEM, HIRAGANA, CHN FROM WORD WHERE ID = ?", (word_id,)
        ).fetchone()
        words.append({"id": row[0], "level": row[1], "word": row[2],
                      "reading": row[3], "meaning_zh": row[4]})
    for grammar_id in grammar_ids:
        row = japanese.execute(
            "SELECT g.ID, g.LEVEL, g.CHN, p.ITEM FROM GRAMMAR g "
            "JOIN PATTERN p ON p.ID = g.PATTERN_ID WHERE g.ID = ?", (grammar_id,)
        ).fetchone()
        formation = [item[0] for item in japanese.execute(
            "SELECT f.ITEM FROM GRAMMAR_FORMATION gf "
            "JOIN FORMATION f ON f.ID = gf.FORMATION_ID "
            "WHERE gf.GRAMMAR_ID = ? ORDER BY f.ID", (grammar_id,)
        )]
        grammar.append({"id": row[0], "level": row[1], "meaning_zh": row[2],
                        "pattern": row[3], "formation": formation})
    return words, grammar


def word_candidates(japanese, answer, target_ids, limit=90):
    matches = []
    for word_id, level, item, reading, meaning in japanese.execute(
        "SELECT ID, LEVEL, ITEM, HIRAGANA, CHN FROM WORD"
    ):
        score = 0
        if item and item in answer:
            score = 10 + len(item) * 3
        if reading and reading in answer:
            score = max(score, 6 + len(reading) * 2)
        if item and len(item) >= 3 and item[-1] in "るうくぐすつぬぶむ" and item[:-1] in answer:
            score = max(score, 4 + len(item))
        if word_id in target_ids:
            score += 100
        if score:
            matches.append((score, word_id, level, item, reading, meaning))
    matches.sort(key=lambda row: (-row[0], row[1]))
    return [
        {"id": word_id, "level": level, "word": item, "reading": reading,
         "meaning_zh": meaning}
        for _score, word_id, level, item, reading, meaning in matches[:limit]
    ]


def grammar_candidates(japanese, answer, target_ids, limit=70):
    matches = []
    for grammar_id, level, meaning, pattern in japanese.execute(
        "SELECT g.ID, g.LEVEL, g.CHN, p.ITEM FROM GRAMMAR g "
        "JOIN PATTERN p ON p.ID = g.PATTERN_ID"
    ):
        segments = re.findall(r"[一-龯々〆ヵヶぁ-ゟァ-ヿー]+", pattern)
        score = 0
        for segment in segments:
            if segment in answer:
                score = max(score, 10 + len(segment) * 3)
            elif len(segment) >= 3 and segment[-1] in "るうくぐすつぬぶむ" and segment[:-1] in answer:
                score = max(score, 4 + len(segment))
        if grammar_id in target_ids:
            score += 100
        if score:
            matches.append((score, grammar_id, level, meaning, pattern))
    matches.sort(key=lambda row: (-row[0], row[1]))
    return [
        {"id": grammar_id, "level": level, "meaning_zh": meaning, "pattern": pattern}
        for _score, grammar_id, level, meaning, pattern in matches[:limit]
    ]


def show_targets(japanese, study, word_ids, grammar_ids):
    print("指定詞彙：")
    for word_id in word_ids:
        print(f"WORD_ID: {word_id}")
        print(word_details(word_id, japanese, study))
    print("指定文法：")
    for grammar_id in grammar_ids:
        print(f"GRAMMAR_ID: {grammar_id}")
        print(grammar_details(grammar_id, japanese, study))


def generate_checked_pair(ai, japanese, study, original_ids=None, attempts=5):
    """Try a new selection when the current items only make a forced sentence."""
    for attempt in range(attempts):
        if attempt == 0 and original_ids is not None:
            word_ids, grammar_ids = original_ids
            scenario = None
        else:
            pool_words, pool_grammar = candidate_pool(study)
            word_pool, grammar_pool = target_context(japanese, pool_words, pool_grammar)
            try:
                word_ids, grammar_ids, scenario = ai.select_targets(word_pool, grammar_pool)
            except TargetGenerationError:
                continue
        words, grammar = target_context(japanese, word_ids, grammar_ids)
        try:
            chinese, target = ai.generate_task(words, grammar, scenario=scenario)
        except TargetGenerationError:
            continue
        return chinese, target, word_ids, grammar_ids
    raise TargetGenerationError("Cannot form a coherent sentence with the selected items")


def run(provider=None, model=None, status=False):
    japanese, study = open_databases()
    unclassified = None
    try:
        if status:
            word_count, grammar_count = known_counts(study)
            pending = next_task(study)
            print(f"Known words: {word_count}; known grammar: {grammar_count}")
            print(f"Ready or unfinished sentence: {pending if pending is not None else 'none'}")
            return 0

        task_id = next_task(study)
        word_count, grammar_count = known_counts(study)
        if task_id is None and (word_count < 2 or grammar_count < 2):
            print("先學會至少 2 個詞彙和 2 個文法，才能開始造句練習。")
            return 0
        config = load_config(provider=provider, model=model)
        ai = SentenceAI(config)
        unclassified = open_unclassified()
        while True:
            task_id = next_task(study)
            if task_id is None:
                word_count, grammar_count = known_counts(study)
                if word_count < 2 or grammar_count < 2:
                    print("先學會至少 2 個詞彙和 2 個文法，才能開始造句練習。")
                    return 0
                chinese, target, word_ids, grammar_ids = generate_checked_pair(
                    ai, japanese, study
                )
                task_id = create_task(study, chinese, target, word_ids, grammar_ids)

            chinese, answer, correctness, target = study.execute(
                "SELECT CHN, ITEM, CORRECTNESS, TARGET FROM MAKE_SENTENCE WHERE ID = ?", (task_id,)
            ).fetchone()
            target_word_ids, target_grammar_ids = task_targets(study, task_id)
            words, grammar = target_context(japanese, target_word_ids, target_grammar_ids)
            if not target:
                if answer:
                    _, target = ai.generate_task(words, grammar, chinese=chinese)
                    set_target_if_empty(study, task_id, target)
                else:
                    chinese, target, target_word_ids, target_grammar_ids = generate_checked_pair(
                        ai, japanese, study, original_ids=(target_word_ids, target_grammar_ids)
                    )
                    replace_unanswered_task(
                        study, task_id, chinese, target, target_word_ids, target_grammar_ids
                    )
                    words, grammar = target_context(japanese, target_word_ids, target_grammar_ids)
            print(f"中文題目：{chinese}")
            if correctness is None and answer:
                print("接續上次未完成的評改。")
            else:
                while True:
                    try:
                        answer = input("請輸入日文句子（sentencejp.end 退出）：").strip()
                    except (EOFError, KeyboardInterrupt):
                        print()
                        return 0
                    if answer in {"sentencejp.end", "sentence.end"}:
                        return 0
                    if answer:
                        break
                    print("未輸入句子；題目已保留。")
                save_answer(study, task_id, answer)

            candidates_word = word_candidates(japanese, answer, set(target_word_ids))
            candidates_grammar = grammar_candidates(japanese, answer, set(target_grammar_ids))
            grade = ai.grade(
                chinese, answer, {"words": words, "grammar": grammar},
                candidates_word, candidates_grammar,
            )
            saved_words, saved_grammar = save_unknown(
                japanese, unclassified, grade["unclassified_words"],
                grade["unclassified_grammar"],
            )
            finish_attempt(
                study, task_id, grade["correct"], grade["used_word_ids"],
                grade["used_grammar_ids"],
            )
            print("評改：" + ("正確" if grade["correct"] else "需要重練"))
            print("說明：" + grade["feedback_zh"])
            print("期待的日文譯法：" + target)
            if grade["correct"]:
                print("加次數的 WORD_ID：" + (", ".join(map(str, grade["used_word_ids"])) or "無"))
                print("加次數的 GRAMMAR_ID：" + (", ".join(map(str, grade["used_grammar_ids"])) or "無"))
            else:
                attempt_time = study.execute(
                    "SELECT TIME FROM MAKE_SENTENCE WHERE ID = ?", (task_id,)
                ).fetchone()[0]
                retry_at = datetime.fromtimestamp(attempt_time + RETRY_SECONDS).astimezone()
                print("下次可重練：" + retry_at.strftime("%Y-%m-%d %H:%M %Z"))
            for label, items in (("未分類詞彙", saved_words), ("未分類文法", saved_grammar)):
                if items:
                    print(label + "：" + ", ".join(f"#{item_id} {item}" for item_id, item in items))
            show_targets(japanese, study, target_word_ids, target_grammar_ids)
            print()
    finally:
        if unclassified is not None:
            unclassified.close()
        study.close()
        japanese.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sentencejp")
    parser.add_argument("--provider", choices=("openai", "deepseek"))
    parser.add_argument("--model", help="override the model in APIKEY.txt")
    parser.add_argument("--status", action="store_true", help="show practice readiness without using AI")
    args = parser.parse_args(argv)
    try:
        return run(args.provider, args.model, args.status)
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"sentencejp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
