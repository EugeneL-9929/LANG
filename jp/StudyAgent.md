# 日語學習 Agent：目前實作

在 `jp` 目錄執行 `./wordjp`、`./grammarjp`、`./sentencejp`。這三個入口位於 `jp`，程式實作位於 `jp/agent/`：`study_agent.py` 管理詞彙與文法學習，`sentence_agent.py` 負責造句流程，`sentence_core.py` 管理資料庫規則，`sentence_ai.py` 連接 AI。匯入與遷移工具留在 `jp/notes/`。資料庫與 SQL 檔都位於 `jp/db/`：`Japanese.db` 保存詞彙與文法，`Study.db` 保存學習進度與造句紀錄。從 `jp` 目錄可用 `sqlite3 db/Japanese.db` 或 `sqlite3 db/Study.db` 查詢。`Study.db` 的 `WORD_REF`、`GRAMMAR_REF` 會與 `Japanese.db` 的 ID 核對；SQLite 不支援跨資料庫外鍵。

## WORD

- `./wordjp -n5`（可用 N1–N5）：從該級別 `STUDY_WORD.KNOWN=0` 的詞彙隨機顯示一筆，包括詞語、讀音、中文、詞性、聲調、日中例句。同一個項目在一次執行中只顯示一次。
- 每次顯示，`STUDY_WORD.ROUND += 1`；到 3 次時 `KNOWN=1`。該級別全數已掌握時顯示完成訊息。
- `./wordjp -unknown 詞語`：把所有同名詞語的 `ROUND`、`KNOWN` 歸零；若詞語不存在則提示。
- 互動提示中輸入 `wordjp.end` 退出。

## GRAMMAR

- `./grammarjp -n5`（可用 N1–N5）：從該級別 `STUDY_GRAMMAR.KNOWN=0` 的文法隨機顯示一筆，包括 pattern、中文釋義、對應 formation、日中例句。
- 每次顯示，`STUDY_GRAMMAR.ROUND += 1`；到 3 次時 `KNOWN=1`。該級別全數已掌握時顯示完成訊息。
- `./grammarjp -unknown 123`：以 `GRAMMAR.ID` 把該文法的 `ROUND`、`KNOWN` 歸零。
- 互動提示中輸入 `grammarjp.end` 退出。

## SENTENCE：目前邏輯鏈

1. `./sentencejp` 先接續未評改的題目，再取上次答錯且已滿 7 天的題目，最後才產生新題。`./sentencejp --status` 可在不呼叫 AI 的情況下查看準備狀態。
2. 新題需要至少 **2 個 `KNOWN=1` 詞彙和 2 個 `KNOWN=1` 文法**。從已掌握項目抽取各兩個，`ROUND` 較小者有較高選中機率。數量不足時提示先學習，不呼叫 API。
3. 程式把這些項目的釋義和用法送給選定的 AI。AI 只產生一條適合練習的**中文題目**；畫面上不顯示日文答案或指定項目。題目寫入 `MAKE_SENTENCE.CHN`，預選 ID 暫存於 `SENTENCE_WORD`、`SENTENCE_GRAMMAR`。
4. 你輸入日文句子；輸入 `sentence.end` 可退出並保留未完成題目。日文作答存入 `MAKE_SENTENCE.ITEM`。如果 API 中斷，下次會接續評改。
5. AI 依中文題意、日文自然度與語法正確性評改，並從資料庫候選項目辨認你實際使用的 `WORD.ID`、`GRAMMAR.ID`，**不論它們原本的 `KNOWN` 是 0 還是 1**。沒有用到預選項目，只要譯文正確，也判為正確。
6. **答對：**`MAKE_SENTENCE.CORRECTNESS=1`，`TIME` 記錄當前 Unix 時間；`SENTENCE_WORD`、`SENTENCE_GRAMMAR` 改為實際使用的 ID，只有這些項目的 `ROUND += 1`。若原本 `KNOWN=0` 的項目因此達到 `ROUND >= 3`，同步設為 `KNOWN=1`。畫面顯示評語、實際加次數的 ID，及 AI 期待的日文譯法。
7. **答錯：**`MAKE_SENTENCE.CORRECTNESS=0`，`TIME` 同樣更新；不增加任何項目次數，顯示評語與 AI 期待的譯法。該題至少 7 天後才可再次作答；再次答錯會重新計時。

`MAKE_SENTENCE.CORRECTNESS=NULL` 表示尚未完成評改；`TIME` 是最近一次完成評改的 Unix 時間戳。成功與失敗都會寫入時間。

## AI 設定

`sentencejp` 支援 OpenAI 與 DeepSeek，使用相同的 Chat Completions JSON 介面。把 `../APIKEY.example.txt` 的欄位填到 `../APIKEY.txt`；金鑰只從這個本機檔案讀取，且該檔已加入 `.gitignore`。

```sh
./sentencejp --provider openai
./sentencejp --provider deepseek
./sentencejp --provider deepseek --model deepseek-chat
```

省略 `--provider` 時使用 `APIKEY.txt` 的 `DEFAULT_PROVIDER`，若未設定則用 DeepSeek。出題與評改各有一次 API 呼叫；中文題目、日文作答及相關候選詞彙／文法會送至所選供應商。AI 可能誤判語義或 ID，程式只接受存在於候選清單中的 ID，並在寫入前檢查資料庫外鍵。

## 與原稿相比的變更

| 原稿或舊行為 | 目前行為 |
| --- | --- |
| 題目以預選詞彙、文法為練習目標 | 仍以它們出題，但日文自然且符合中文題意時，未使用預選項目也算答對 |
| 答對時增加預選項目的 `ROUND` | 只增加 AI 辨認為實際使用的資料庫 ID，包含原本 `KNOWN=0` 的項目；若達到 3 次則設為已掌握，成功後句子關聯也改成這些 ID |
| 只說更新時間 | 答對和答錯均更新 `MAKE_SENTENCE.TIME` |
| 沒有明確規定何時顯示答案 | 出題只顯示中文；提交日文並評改後才顯示期待的日文譯法 |
| 答錯 7 天後再翻譯 | 程式以最近失敗時間強制 7 天冷卻，並先處理到期題 |
| 未指定 AI 供應商或金鑰位置 | 可切換 OpenAI／DeepSeek，從 `LANG/APIKEY.txt` 讀取設定 |
