"""Exercise the sentence CLI without calling an AI provider or changing user data."""

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import sentence_agent
from agent.sentence_ai import SentenceAI
from agent.sentence_core import RETRY_SECONDS, create_task, finish_attempt, save_answer
from agent.study_agent import open_databases
from agent.unclassified import open_unclassified, save_unknown


DB_DIR = Path(__file__).resolve().parents[1] / "db"


class SentenceFlowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.japanese_path = folder / "Japanese.db"
        self.study_path = folder / "Study.db"
        self.unclassified_path = folder / "Unclassified.db"
        japanese = sqlite3.connect(self.japanese_path)
        japanese.executescript((DB_DIR / "Japanese.sql").read_text(encoding="utf-8"))
        with japanese:
            japanese.executemany(
                "INSERT INTO WORD (ID, LEVEL, ITEM, HIRAGANA, CHN) VALUES (?, 5, ?, ?, ?)",
                ((1, "語一", "ごいち", "詞一"), (2, "語二", "ごに", "詞二"),
                 (3, "別語", "べつご", "別的詞")),
            )
            japanese.executemany(
                "INSERT INTO PATTERN (ID, ITEM) VALUES (?, ?)",
                ((1, "〜文法一"), (2, "〜文法二"), (3, "〜てもいい")),
            )
            japanese.executemany(
                "INSERT INTO GRAMMAR (ID, LEVEL, CHN, PATTERN_ID) VALUES (?, 5, ?, ?)",
                ((1, "文法一", 1), (2, "文法二", 2), (3, "可以", 3)),
            )
        japanese.close()
        japanese, study = open_databases(self.study_path, self.japanese_path)
        with study:
            study.execute("UPDATE STUDY_WORD SET ROUND=3, KNOWN=1 WHERE WORD_ID IN (1,2)")
            study.execute("UPDATE STUDY_GRAMMAR SET ROUND=3, KNOWN=1 WHERE GRAMMAR_ID IN (1,2)")
            study.execute("UPDATE STUDY_WORD SET ROUND=2 WHERE WORD_ID=3")
            study.execute("UPDATE STUDY_GRAMMAR SET ROUND=2 WHERE GRAMMAR_ID=3")
        japanese.close()
        study.close()

    def test_loop_keeps_targets_and_saves_unknown_items_once(self):
        class FakeAI:
            generated = 0
            graded = 0

            def __init__(self, _config):
                pass

            def generate_chinese(self, _words, _grammar):
                self.__class__.generated += 1
                return f"中文題目{self.generated}"

            def grade(self, _chinese, _answer, _targets, _words, _grammar):
                self.__class__.graded += 1
                return {
                    "correct": self.graded == 1,
                    "feedback_zh": "評語",
                    "expected_japanese": "自然な訳。",
                    "used_word_ids": [3] if self.graded == 1 else [],
                    "used_grammar_ids": [3] if self.graded == 1 else [],
                    "unclassified_words": [
                        {"item": "新語", "hiragana": "しんご", "chn": "新詞",
                         "types": ["名"], "tones": [0]},
                        {"item": "語一", "hiragana": "ごいち", "chn": "詞一",
                         "types": [], "tones": []},
                    ],
                    "unclassified_grammar": [
                        {"pattern": "〜新文法", "chn": "新文法", "formations": ["動詞+新文法"]},
                        {"pattern": "〜文法一", "chn": "文法一", "formations": []},
                    ],
                }

        answers = iter(("別語を使ってもいい。新語。", "二番目の答え。", "sentencejp.end"))
        output = io.StringIO()
        with (
            patch.object(sentence_agent, "open_databases", side_effect=lambda: open_databases(
                self.study_path, self.japanese_path)),
            patch.object(sentence_agent, "open_unclassified", side_effect=lambda: open_unclassified(
                self.unclassified_path)),
            patch.object(sentence_agent, "load_config", return_value={}),
            patch.object(sentence_agent, "SentenceAI", FakeAI),
            patch("builtins.input", side_effect=lambda _prompt: next(answers)),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(sentence_agent.run(), 0)

        self.assertEqual((FakeAI.generated, FakeAI.graded), (3, 2))
        transcript = output.getvalue()
        self.assertEqual(transcript.count("評改："), 2)
        self.assertIn("指定詞彙：\nWORD_ID: 1\nWORD #1", transcript)
        self.assertIn("指定文法：\nGRAMMAR_ID: 1\nGRAMMAR #1", transcript)
        self.assertIn("未分類詞彙：#1 新語", transcript)
        self.assertIn("未分類文法：#1 〜新文法", transcript)
        self.assertIn("中文題目：中文題目3", transcript)

        study = sqlite3.connect(self.study_path)
        try:
            self.assertEqual(study.execute(
                "SELECT CORRECTNESS, TARGET, ITEM FROM MAKE_SENTENCE ORDER BY ID"
            ).fetchall(), [
                (1, "自然な訳。", "別語を使ってもいい。新語。"),
                (0, "自然な訳。", "二番目の答え。"),
                (None, "", ""),
            ])
            self.assertEqual(study.execute(
                "SELECT WORD_ID FROM SENTENCE_WORD WHERE SENTENCE_ID=1 ORDER BY WORD_ID"
            ).fetchall(), [(1,), (2,)])
            self.assertEqual(study.execute(
                "SELECT GRAMMAR_ID FROM SENTENCE_GRAMMAR WHERE SENTENCE_ID=1 ORDER BY GRAMMAR_ID"
            ).fetchall(), [(1,), (2,)])
            self.assertEqual(study.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'SENTENCE_TARGET_%'"
            ).fetchone()[0], 0)
            self.assertEqual(study.execute(
                "SELECT ROUND, KNOWN FROM STUDY_WORD WHERE WORD_ID=3"
            ).fetchone(), (3, 1))
            self.assertEqual(study.execute(
                "SELECT ROUND, KNOWN FROM STUDY_GRAMMAR WHERE GRAMMAR_ID=3"
            ).fetchone(), (3, 1))
            self.assertEqual(study.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            study.close()

        unclassified = sqlite3.connect(self.unclassified_path)
        try:
            for table in ("WORD", "TYPE", "TONE", "WORD_TYPE", "WORD_TONE",
                          "PATTERN", "FORMATION", "GRAMMAR", "GRAMMAR_FORMATION"):
                self.assertEqual(unclassified.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0], 1, table)
            self.assertEqual(unclassified.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            unclassified.close()

    def test_unclassified_rejects_invalid_item_without_partial_write(self):
        japanese = sqlite3.connect(self.japanese_path)
        unclassified = open_unclassified(self.unclassified_path)
        try:
            with self.assertRaises(ValueError):
                save_unknown(japanese, unclassified, [
                    {"item": "新語", "types": [], "tones": []},
                    {"item": "壞詞", "types": [], "tones": ["bad"]},
                ], [])
            self.assertEqual(unclassified.execute("SELECT COUNT(*) FROM WORD").fetchone()[0], 0)
        finally:
            unclassified.close()
            japanese.close()

    def test_migrates_old_target_tables_and_adds_expected_answer_column(self):
        legacy_path = self.study_path.parent / "legacy.db"
        schema = (DB_DIR / "Study.sql").read_text(encoding="utf-8")
        schema = schema.replace(
            "    CHN TEXT,\n    TARGET TEXT NOT NULL DEFAULT ''\n", "    CHN TEXT\n"
        )
        legacy = sqlite3.connect(legacy_path)
        legacy.executescript(schema)
        with legacy:
            legacy.execute("CREATE TABLE SENTENCE_TARGET_WORD (SENTENCE_ID INTEGER, WORD_ID INTEGER)")
            legacy.execute("CREATE TABLE SENTENCE_TARGET_GRAMMAR (SENTENCE_ID INTEGER, GRAMMAR_ID INTEGER)")
            legacy.executemany("INSERT INTO WORD_REF VALUES (?)", ((1,), (2,), (3,)))
            legacy.executemany("INSERT INTO GRAMMAR_REF VALUES (?)", ((1,), (2,), (3,)))
            legacy.execute(
                "INSERT INTO MAKE_SENTENCE (ID, ITEM, CORRECTNESS, TIME, CHN) "
                "VALUES (1, '舊答案', 1, 100, '中文')"
            )
            legacy.execute("INSERT INTO SENTENCE_WORD VALUES (1, 3)")
            legacy.execute("INSERT INTO SENTENCE_GRAMMAR VALUES (1, 3)")
            legacy.executemany(
                "INSERT INTO SENTENCE_TARGET_WORD VALUES (1, ?)", ((1,), (2,))
            )
            legacy.executemany(
                "INSERT INTO SENTENCE_TARGET_GRAMMAR VALUES (1, ?)", ((1,), (2,))
            )
        legacy.close()
        japanese, study = open_databases(legacy_path, self.japanese_path)
        try:
            self.assertEqual(study.execute(
                "SELECT ITEM, TARGET FROM MAKE_SENTENCE WHERE ID=1"
            ).fetchone(), ("舊答案", ""))
            self.assertEqual(study.execute(
                "SELECT WORD_ID FROM SENTENCE_WORD WHERE SENTENCE_ID=1 ORDER BY WORD_ID"
            ).fetchall(), [(1,), (2,)])
            self.assertEqual(study.execute(
                "SELECT GRAMMAR_ID FROM SENTENCE_GRAMMAR WHERE SENTENCE_ID=1 ORDER BY GRAMMAR_ID"
            ).fetchall(), [(1,), (2,)])
            self.assertEqual(study.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'SENTENCE_TARGET_%'"
            ).fetchone()[0], 0)
            self.assertEqual(study.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            study.close()
            japanese.close()

    def test_retry_keeps_wrong_input_then_replaces_correct_input(self):
        japanese, study = open_databases(self.study_path, self.japanese_path)
        try:
            sentence_id = create_task(study, "中文題目", [1, 2], [1, 2])
            save_answer(study, sentence_id, "不正確な文。", now=1000)
            finish_attempt(study, sentence_id, False, "期待する文。", now=1000)
            self.assertEqual(study.execute(
                "SELECT ITEM, TARGET, CORRECTNESS FROM MAKE_SENTENCE WHERE ID=?",
                (sentence_id,),
            ).fetchone(), ("不正確な文。", "期待する文。", 0))

            save_answer(study, sentence_id, "別の正しい文。", now=1000 + RETRY_SECONDS)
            self.assertEqual(study.execute(
                "SELECT ITEM, TARGET, CORRECTNESS FROM MAKE_SENTENCE WHERE ID=?",
                (sentence_id,),
            ).fetchone(), ("別の正しい文。", "期待する文。", None))
            finish_attempt(
                study, sentence_id, True, "期待する別の文。", [3], [3],
                now=1000 + RETRY_SECONDS,
            )
            self.assertEqual(study.execute(
                "SELECT ITEM, TARGET, CORRECTNESS FROM MAKE_SENTENCE WHERE ID=?",
                (sentence_id,),
            ).fetchone(), ("別の正しい文。", "期待する文。", 1))
            self.assertEqual(study.execute(
                "SELECT WORD_ID FROM SENTENCE_WORD WHERE SENTENCE_ID=? ORDER BY WORD_ID",
                (sentence_id,),
            ).fetchall(), [(1,), (2,)])
            self.assertEqual(study.execute(
                "SELECT GRAMMAR_ID FROM SENTENCE_GRAMMAR WHERE SENTENCE_ID=? ORDER BY GRAMMAR_ID",
                (sentence_id,),
            ).fetchall(), [(1,), (2,)])
        finally:
            study.close()
            japanese.close()

    def test_ai_result_keeps_unknown_items_and_filters_unlisted_ids(self):
        response = {
            "correct": True,
            "feedback_zh": "正確",
            "expected_japanese": "自然な文。",
            "used_word_ids": [3, 999],
            "used_grammar_ids": [3],
            "unclassified_words": [{"item": "新語", "hiragana": "しんご", "chn": "新詞",
                                    "types": [], "tones": []}],
            "unclassified_grammar": [{"pattern": "〜新文法", "chn": "新文法",
                                      "formations": []}],
        }
        ai = SentenceAI(
            {"model": "test", "url": "test", "api_key": "test"},
            transport=lambda _url, _key, _body: {
                "choices": [{"finish_reason": "stop", "message": {
                    "content": json.dumps(response, ensure_ascii=False)
                }}]
            },
        )
        grade = ai.grade("中文", "日本語", {}, [{"id": 3}], [{"id": 3}])
        self.assertEqual(grade["used_word_ids"], [3])
        self.assertEqual(grade["unclassified_words"][0]["item"], "新語")
        self.assertEqual(grade["unclassified_grammar"][0]["pattern"], "〜新文法")

    def test_new_reading_and_grammar_meaning_are_separate_items(self):
        japanese = sqlite3.connect(self.japanese_path)
        unclassified = open_unclassified(self.unclassified_path)
        try:
            words, grammar = save_unknown(
                japanese, unclassified,
                [{"item": "語一", "hiragana": "別の読み", "chn": "別義",
                  "types": [], "tones": []}],
                [{"pattern": "〜文法一", "chn": "主庫にない別の意味", "formations": []}],
            )
            self.assertEqual(len(words), 1)
            self.assertEqual(len(grammar), 1)
            self.assertEqual(unclassified.execute("SELECT COUNT(*) FROM WORD").fetchone()[0], 1)
            self.assertEqual(unclassified.execute("SELECT COUNT(*) FROM GRAMMAR").fetchone()[0], 1)
        finally:
            unclassified.close()
            japanese.close()


if __name__ == "__main__":
    unittest.main()
