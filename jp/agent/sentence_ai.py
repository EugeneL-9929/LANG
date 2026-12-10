"""OpenAI and DeepSeek JSON chat adapters for sentence practice."""

import json
import re
import urllib.error
import urllib.request
from pathlib import Path


KEY_FILE = Path(__file__).resolve().parents[2] / "APIKEY.txt"
ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/chat/completions",
}
DEFAULT_MODELS = {"openai": "gpt-4o-mini", "deepseek": "deepseek-chat"}


class TargetGenerationError(ValueError):
    """The selected items could not form a coherent checked exercise."""


def load_config(provider=None, path=KEY_FILE, model=None):
    if not path.is_file():
        raise ValueError(f"API key file not found: {path}")
    settings = {}
    raw_keys = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            name, value = line.split("=", 1)
            settings[name.strip().upper()] = value.strip().strip('"\'')
        else:
            raw_keys.append(line)
    provider = (provider or settings.get("DEFAULT_PROVIDER") or "deepseek").lower()
    if provider not in ENDPOINTS:
        raise ValueError("Provider must be 'openai' or 'deepseek'")
    key = settings.get(f"{provider.upper()}_API_KEY")
    if not key and len(raw_keys) == 1:
        key = raw_keys[0]
    if not key:
        raise ValueError(
            f"Set {provider.upper()}_API_KEY in {path}; see APIKEY_example.txt"
        )
    return {
        "provider": provider,
        "api_key": key,
        "model": model or settings.get(f"{provider.upper()}_MODEL") or DEFAULT_MODELS[provider],
        "url": ENDPOINTS[provider],
    }


class SentenceAI:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport or self._http_json

    @staticmethod
    def _http_json(url, key, body):
        request = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise ValueError(f"AI provider returned HTTP {error.code}; check the key and model") from None
        except urllib.error.URLError as error:
            raise ValueError(f"Cannot reach AI provider: {error.reason}") from None

    def _ask_json(self, system, payload):
        body = {
            "model": self.config["model"],
            "messages": [
                {"role": "system", "content": system + " 只輸出 JSON 物件。"},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": 2000,
        }
        for _ in range(2):
            response = self.transport(self.config["url"], self.config["api_key"], body)
            try:
                choice = response["choices"][0]
                if choice.get("finish_reason") not in ("stop", None):
                    raise ValueError("AI response was incomplete")
                content = choice["message"]["content"]
                result = json.loads(content)
                if not isinstance(result, dict):
                    raise ValueError("AI response is not a JSON object")
                return result
            except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValueError):
                continue
        raise ValueError("AI did not return a complete JSON result; try again")

    def select_targets(self, words, grammar):
        """Pick two of each item that belong in one plausible short scene."""
        if len(words) < 2 or len(grammar) < 2:
            raise TargetGenerationError("Need at least two word and grammar candidates")
        result = self._ask_json(
            "你是日語練習題策劃。從候選詞彙與文法中各選 2 個，這四項必須能自然用在同一件"
            "具體事情的一個短句中。兩個詞彙必須直接參與同一個動作或有清楚的關係，"
            "兩個文法都應自然服務於這個動作。不要選只能靠『之後又做另一件事』硬接的無關物品。"
            "如果不能想到一個人會在日常生活中自然說出的完整短句，就不要選那組項目。"
            "例如襪子與筷子若沒有同一個核心事件，不要選在一起。"
            "若整個候選池都無法組成自然短句，回傳空的 ID 陣列，程式會重新抽選候選池。"
            "回傳 JSON：{\"word_ids\":[1,2],\"grammar_ids\":[3,4],"
            "\"scenario_zh\":\"簡短的共同情境\"}。",
            {"words": words, "grammar": grammar},
        )
        word_ids = result.get("word_ids")
        grammar_ids = result.get("grammar_ids")
        scenario = result.get("scenario_zh")
        if (not isinstance(word_ids, list) or len(word_ids) != 2
                or not isinstance(grammar_ids, list) or len(grammar_ids) != 2
                or any(type(item) is not int for item in word_ids + grammar_ids)
                or len(set(word_ids)) != 2 or len(set(grammar_ids)) != 2
                or not set(word_ids) <= {item["id"] for item in words}
                or not set(grammar_ids) <= {item["id"] for item in grammar}
                or not isinstance(scenario, str) or not scenario.strip()
                or len(scenario) > 100):
            raise TargetGenerationError("AI did not select a coherent set of known items")
        return word_ids, grammar_ids, scenario.strip()

    def generate_task(self, words, grammar, chinese=None, scenario=None):
        """Create a hidden target from the selected items, never from a student answer."""
        if len(words) < 2 or len(grammar) < 2:
            raise ValueError("A sentence needs at least two selected words and grammar items")
        fixed_chinese = chinese is not None
        if fixed_chinese:
            chinese = self._valid_chinese(chinese)
        feedback = ""
        for _ in range(3):
            result = self._ask_json(
                "你是日語造句練習出題者。必須在自然的日文參考句中真正使用清單裡每一個詞彙和"
                "每一個文法 ID，且符合各自的中文釋義與接續。不要只提到它們的名字。"
                "整句要有一個清楚、可信的生活情境；人物行為、物品和前後句有合理關聯。"
                "只寫一個短句、一個核心事件，不要對話、不要連續提問，"
                "不用『之後又去……』來連接無關場景。中文不超過 50 字，日文不超過 75 字。"
                "中文題目須準確表達該日文句子的意思。若已提供 fixed_chinese，必須保持原題意，"
                "只產生相符的日文參考句。這個日文答案只供系統保存，答題前不展示給學生。"
                "回傳 JSON：{\"chinese\":\"中文題目\",\"target_japanese\":\"日文參考句\"}。",
                {"words": words, "grammar": grammar, "fixed_chinese": chinese,
                 "shared_scenario": scenario,
                 "previous_feedback": feedback},
            )
            try:
                prompt = chinese if fixed_chinese else self._valid_chinese(result.get("chinese"))
                target = result.get("target_japanese")
                if (not isinstance(target, str) or not target.strip() or len(target) > 75
                        or not re.search(r"[ぁ-ゟ゠-ヿ]", target)):
                    raise ValueError("AI did not generate a Japanese target sentence")
                target = target.strip()
            except ValueError as error:
                feedback = str(error)
                continue
            check = self._ask_json(
                "你是獨立審核者。檢查日文句子是否自然、是否準確表達中文題目，以及是否按給定釋義"
                "和接續真正使用了每一個指定詞彙和文法 ID。還要嚴格檢查情境與對話的邏輯："
                "各個物品和動作應有自然的關聯，不能只是硬把考點串起來。"
                "例如『請收下襪子』『我要拿筷子過去』若缺乏共同情境，應判為不連貫。"
                "若靠『之後』串兩個沒有共同目的的場景，也應判為不連貫。"
                "整句應只有一個核心事件，每個指定項目對這個事件都自然相關。"
                "想像普通人是否會在現實情境中自然說這句話；如果只是為了放入考點而刻意發問，"
                "即使文法正確也應判為不合格。"
                "只計算日文句子實際用到的項目；有任何一項不合格，valid 或 coherent 必須為 false。"
                "回傳 JSON：{\"valid\":true,\"coherent\":true,\"single_scene\":true,"
                "\"coherence_score\":5,\"relevance_score\":5,"
                "\"used_word_ids\":[1],"
                "\"used_grammar_ids\":[2],\"reason\":\"簡短原因\"}。",
                {"chinese": prompt, "target_japanese": target,
                 "words": words, "grammar": grammar},
            )
            used_words = check.get("used_word_ids")
            used_grammar = check.get("used_grammar_ids")
            if (check.get("valid") is True and check.get("coherent") is True
                    and check.get("single_scene") is True
                    and type(check.get("coherence_score")) is int
                    and check["coherence_score"] >= 4
                    and type(check.get("relevance_score")) is int
                    and check["relevance_score"] >= 4
                    and isinstance(used_words, list)
                    and isinstance(used_grammar, list)
                    and all(type(item) is int for item in used_words + used_grammar)
                    and {word["id"] for word in words} <= set(used_words)
                    and {item["id"] for item in grammar} <= set(used_grammar)):
                return prompt, target
            feedback = str(check.get("reason") or "指定項目或中日題意未通過檢查")
        raise TargetGenerationError(
            "AI could not make a coherent target using all selected items; try again"
        )

    @staticmethod
    def _valid_chinese(chinese):
        if not isinstance(chinese, str) or not chinese.strip():
            raise ValueError("AI did not generate a Chinese sentence")
        chinese = chinese.strip()
        if (len(chinese) > 50 or re.search(r"[ぁ-ゟ゠-ヿ]", chinese)
                or any(mark in chinese for mark in "；;「」『』“”\n")
                or len(re.findall(r"[。！？!?]", chinese)) > 1):
            raise ValueError("AI Chinese prompt must be one short sentence without Japanese kana")
        return chinese

    def grade(self, chinese, answer, targets, word_candidates, grammar_candidates):
        result = self._ask_json(
            "你是嚴謹的日語教師。判斷學生的日文是否自然、語法正確且表達中文題意。"
            "即使沒用到預選詞彙或文法，只要日文正確且符合題意也判 correct=true。"
            "從候選表中選出學生實際使用的詞彙及文法 ID，無論它們原本是否已掌握；"
            "不可因某項是預選目標就算作已使用。"
            "學生使用清單外的詞彙或文法時仍可判為正確，但不要為清單外項目編造 ID。"
            "只列出真正用到且語義吻合的項目 ID。"
            "另外找出學生句中確實用到、語言上有效、但沒有對應候選 ID 的詞彙或文法釋義。"
            "同一文法形式若有多個釋義，要先比較候選的釋義；已有吻合的 ID 就不要列入未分類。"
            "詞彙寫原形和讀音，文法寫可辨認的 pattern 與接續；不能確定時用空陣列，"
            "不要把錯字、普通助詞或學生句子中沒有的項目列入。"
            "資料庫會再次排除已存在的項目。未知詞的 types、tones 和未知文法的 formations 可為空陣列；"
            "tones 只能是 0 至 20 的整數。"
            "回傳 JSON: {\"correct\":true,\"feedback_zh\":\"評語\","
            "\"used_word_ids\":[1],\"used_grammar_ids\":[2],"
            "\"unclassified_words\":[{\"item\":\"詞語原形\",\"hiragana\":\"讀音\","
            "\"chn\":\"中文意思\",\"types\":[],\"tones\":[]}],"
            "\"unclassified_grammar\":[{\"pattern\":\"文法形式\",\"chn\":\"中文意思\","
            "\"formations\":[]}]}。",
            {
                "chinese_prompt": chinese,
                "student_japanese": answer,
                "original_targets": targets,
                "word_candidates": word_candidates,
                "grammar_candidates": grammar_candidates,
            },
        )
        if not isinstance(result.get("correct"), bool):
            raise ValueError("AI grade has no boolean correct field")
        for key in ("feedback_zh",):
            if not isinstance(result.get(key), str) or not result[key].strip():
                raise ValueError(f"AI grade has no {key}")
        for key, candidates in (
            ("used_word_ids", word_candidates),
            ("used_grammar_ids", grammar_candidates),
        ):
            values = result.get(key)
            allowed = {candidate["id"] for candidate in candidates}
            if not isinstance(values, list):
                raise ValueError(f"AI returned invalid {key}")
            result[key] = list(dict.fromkeys(
                item_id for item_id in values
                if isinstance(item_id, int) and not isinstance(item_id, bool)
                and item_id in allowed
            ))
        for key in ("unclassified_words", "unclassified_grammar"):
            if not isinstance(result.get(key), list):
                raise ValueError(f"AI returned invalid {key}")
        return result
