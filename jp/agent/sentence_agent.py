#!/usr/bin/env python3
"""Chinese-to-Japanese sentence practice with OpenAI or DeepSeek grading."""

import argparse
import re
import sys
from datetime import datetime

from .sentence_ai import SentenceAI, load_config
from .sentence_core import (
    RETRY_SECONDS,
    choose_targets,
    create_task,
    finish_attempt,
    known_counts,
    next_task,
    save_answer,
    task_targets,
)
from .study_agent import open_databases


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


def run(provider=None, model=None, status=False):
    japanese, study = open_databases()
    try:
        word_count, grammar_count = known_counts(study)
        if status:
            pending = next_task(study)
            print(f"Known words: {word_count}; known grammar: {grammar_count}")
            print(f"Ready or unfinished sentence: {pending if pending is not None else 'none'}")
            return 0

        task_id = next_task(study)
        if task_id is None and (word_count < 2 or grammar_count < 2):
            print("先學會至少 2 個詞彙和 2 個文法，才能開始造句練習。")
            return 0
        config = load_config(provider=provider, model=model)
        ai = SentenceAI(config)
        if task_id is None:
            word_ids, grammar_ids = choose_targets(study)
            words, grammar = target_context(japanese, word_ids, grammar_ids)
            chinese = ai.generate_chinese(words, grammar)
            task_id = create_task(study, chinese, word_ids, grammar_ids)

        chinese, answer, correctness = study.execute(
            "SELECT CHN, ITEM, CORRECTNESS FROM MAKE_SENTENCE WHERE ID = ?", (task_id,)
        ).fetchone()
        print(f"中文題目：{chinese}")
        if correctness is None and answer:
            print("接續上次未完成的評改。")
        else:
            try:
                answer = input("請輸入日文句子（sentence.end 退出）：").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if answer == "sentence.end":
                return 0
            if not answer:
                print("未輸入句子，題目已保留。")
                return 0
            save_answer(study, task_id, answer)

        target_word_ids, target_grammar_ids = task_targets(study, task_id)
        words, grammar = target_context(japanese, target_word_ids, target_grammar_ids)
        candidates_word = word_candidates(japanese, answer, set(target_word_ids))
        candidates_grammar = grammar_candidates(japanese, answer, set(target_grammar_ids))
        grade = ai.grade(
            chinese, answer, {"words": words, "grammar": grammar},
            candidates_word, candidates_grammar,
        )
        finish_attempt(
            study, task_id, grade["correct"], grade["used_word_ids"],
            grade["used_grammar_ids"],
        )
        print("評改：" + ("正確" if grade["correct"] else "需要重練"))
        print("說明：" + grade["feedback_zh"])
        print("期待的日文譯法：" + grade["expected_japanese"])
        if grade["correct"]:
            print("加次數的 WORD_ID：" + (", ".join(map(str, grade["used_word_ids"])) or "無"))
            print("加次數的 GRAMMAR_ID：" + (", ".join(map(str, grade["used_grammar_ids"])) or "無"))
        else:
            attempt_time = study.execute(
                "SELECT TIME FROM MAKE_SENTENCE WHERE ID = ?", (task_id,)
            ).fetchone()[0]
            retry_at = datetime.fromtimestamp(attempt_time + RETRY_SECONDS).astimezone()
            print("下次可重練：" + retry_at.strftime("%Y-%m-%d %H:%M %Z"))
        return 0
    finally:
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
    except (OSError, ValueError) as error:
        print(f"sentencejp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
