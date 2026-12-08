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
            f"Set {provider.upper()}_API_KEY in {path}; see APIKEY.example.txt"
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
            "max_tokens": 1200,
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

    def generate_chinese(self, words, grammar):
        result = self._ask_json(
            "你是日語造句練習出題者。根據所列詞彙與文法，設計一個自然、具體、可用這些項目翻譯的中文句子。"
            "至少讓兩個詞彙和兩個文法都有合理的使用機會。"
            "不要輸出日文、羅馬字、答案或提示；只回傳 {\"chinese\": \"中文題目\"}。",
            {"words": words, "grammar": grammar},
        )
        chinese = result.get("chinese")
        if not isinstance(chinese, str) or not chinese.strip():
            raise ValueError("AI did not generate a Chinese sentence")
        chinese = chinese.strip()
        if len(chinese) > 200 or re.search(r"[ぁ-ゟ゠-ヿ]", chinese):
            raise ValueError("AI sentence is too long or contains Japanese kana")
        return chinese

    def grade(self, chinese, answer, targets, word_candidates, grammar_candidates):
        result = self._ask_json(
            "你是嚴謹的日語教師。判斷學生的日文是否自然、語法正確且表達中文題意。"
            "即使沒用到預選詞彙或文法，只要日文正確且符合題意也判 correct=true。"
            "從候選表中選出學生實際使用的詞彙及文法 ID，無論它們原本是否已掌握；"
            "不可因某項是預選目標就算作已使用。"
            "學生使用清單外的詞彙或文法時仍可判為正確，但不要為清單外項目編造 ID。"
            "只列出真正用到且語義吻合的項目 ID。"
            "給出你自己期待的自然日文譯法，只在這次評改後顯示。"
            "回傳 JSON: {\"correct\":true,\"feedback_zh\":\"評語\","
            "\"expected_japanese\":\"日文譯法\",\"used_word_ids\":[1],\"used_grammar_ids\":[2]}。",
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
        for key in ("feedback_zh", "expected_japanese"):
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
        return result
