# 日語學習 Agent

## 檔案與啟動方式

在 `jp` 目錄執行 `./wordjp`、`./grammarjp`、`./sentencejp`。三個命令的 Python 實作在 `agent/`；資料庫和 SQL 檔在 `db/`；CSV 匯入與資料庫遷移工具在 `notes/`。

| 檔案 | 用途 |
| --- | --- |
| `db/Japanese.db`、`db/Japanese.sql` | 詞彙、文法及其表結構；`WORD.ID` 和 `GRAMMAR.ID` 是項目 ID |
| `db/Study.db`、`db/Study.sql` | 學習進度、例句、造句題目及關聯 |
| `db/Unclassified.db`、`db/Unclassified.sql` | 造句中辨認到、但主庫沒有的詞彙和文法 |
| `agent/study_agent.py` | 詞彙和文法學習、進度更新、資料庫初始化 |
| `agent/sentence_agent.py`、`agent/sentence_core.py` | 造句互動流程和資料庫規則 |
| `agent/sentence_ai.py` | OpenAI／DeepSeek 出題與評改 |
| `agent/unclassified.py` | 核對主庫並保存未分類項目 |

SQLite 不支援跨資料庫外鍵。`Study.db` 的 `WORD_REF`、`GRAMMAR_REF` 由程式與 `Japanese.db` 的 ID 核對，其他學習表再以本地外鍵連到這兩張參照表。

## WORD：目前已實作

- `./wordjp -n5` 可學習 N1–N5 的詞彙。每次隨機顯示該級別一筆 `KNOWN=0` 詞彙，包含 `WORD_ID`、詞語、讀音、中文釋義、詞性、聲調及日中例句；同一次執行不重複顯示同一筆。
- 每次顯示後，`STUDY_WORD.ROUND += 1`；達到 3 次時設 `KNOWN=1`。已掌握的項目不再進入一般學習抽選。
- `./wordjp -unknown 詞語` 把所有同名詞彙的 `ROUND`、`KNOWN` 歸零。互動時輸入 `wordjp.end`、`q` 或 `quit` 可退出。

## GRAMMAR：目前已實作

- `./grammarjp -n5` 可學習 N1–N5 的文法。每次隨機顯示該級別一筆 `KNOWN=0` 文法，包含 `GRAMMAR_ID`、pattern、中文釋義、對應 formation 及日中例句。
- 每次顯示後，`STUDY_GRAMMAR.ROUND += 1`；達到 3 次時設 `KNOWN=1`。
- `./grammarjp -unknown 123` 以 `GRAMMAR_ID` 歸零該文法的進度。互動時輸入 `grammarjp.end`、`q` 或 `quit` 可退出。

## SENTENCE：目前已實作的邏輯鏈

1. `./sentencejp` 優先接續 `CORRECTNESS=NULL` 的未評改題目，其次取答錯且距上次評改已滿 7 天的題目；沒有可接續題目時才生成新題。`./sentencejp --status` 顯示已掌握項目數和可接續題目，不呼叫 AI。
2. 新題先從 `KNOWN=1` 的項目加權抽取候選池（最多 50 個詞彙、20 個文法），`ROUND` 較小者較容易進入候選池；兩類各不足 2 筆便提示先學習。AI 再從候選池各選 **2 個不同 ID**，要求四個考點都能自然服務於同一件事。這些 ID 是出題目標，不等於最終得分項目。
3. AI 在出題時根據指定詞彙與文法，同時產生一條簡短的中文題目和使用**所有指定項目**的日文參考句。程式另請 AI 核對中日題意、實際使用的指定 ID、情境連貫及考點與情境的關聯；只接受單一情境的短句，不接受靠多段問答或「之後」硬接的場景。核對不通過時最多重寫 3 次，仍不合格便重新抽選考點，最多嘗試 5 組。中文存入 `MAKE_SENTENCE.CHN`，日文參考句立刻存入 `MAKE_SENTENCE.TARGET`，原指定 ID 存入 `SENTENCE_WORD`、`SENTENCE_GRAMMAR`。答題前畫面只顯示中文，不顯示 `TARGET` 或指定項目；新題的 `ITEM` 起初是空字串。
4. 使用者輸入日文，立即存入 `MAKE_SENTENCE.ITEM`。輸入 `sentencejp.end` 可退出並保留尚未作答的題目；舊命令 `sentence.end` 仍可使用。評改 API 中斷時，下次會接續已有的答案。空白輸入會再次提示同一題。
5. 評改 AI 只根據中文題意和你的日文輸入判斷自然度及語法正確性，**不產生、不改寫 `TARGET`**。即使沒有用到預選項目，只要句子自然、正確且符合題意，也判為正確。程式從主資料庫的候選詞彙和文法中辨認實際使用的 ID；候選項目可以是 `KNOWN=0` 或 `KNOWN=1`。AI 也回報它認為有效、但沒有對應候選 ID 的項目；程式再按主庫的詞形與讀音、文法 pattern 與中文釋義核對，把仍找不到的項目存入 `Unclassified.db`。答錯時也可收錄句中有效的項目。
6. 答對時設 `CORRECTNESS=1` 並更新 `TIME`；`ITEM` 保留使用者這次答對的輸入，出題時保存的 `TARGET` 不變。只有實際使用且能對應主庫 ID 的項目 `ROUND += 1`；若更新後達 `ROUND >= 3`，`KNOWN=1`。實際使用的 ID 只用於本次計數與結果顯示，不寫入句子關聯表；未分類項目也不更新 `Study.db` 的次數。
7. 答錯時設 `CORRECTNESS=0` 並更新 `TIME`；`ITEM` 保留使用者這次的不正確輸入，不增加詞彙或文法次數。該題至少 7 天後才可重答；再答錯便重新計時。重新作答時，`ITEM` 改存新輸入，`TARGET` 仍保持出題時的答案。若舊題的 `TARGET` 為空，程式會先依原中文題目與指定項目補產生，不使用舊的 `ITEM`。
8. 每題評改後顯示結果、評語、期待的日文譯法、實際加次數的主庫 ID 或下次重練時間、收錄到未分類庫的項目，接著以 `wordjp`／`grammarjp` 的格式列出**該題原指定**的詞彙、文法、ID、釋義、接續及例句。之後立即選下一題；直到輸入 `sentencejp.end`、結束輸入或發生錯誤才返回終端。

`MAKE_SENTENCE.CORRECTNESS` 的 `NULL`、`0`、`1` 分別表示未完成評改、答錯、答對；`TIME` 是最近一次完成評改的 Unix 時間戳。主庫 ID 只能從傳入的候選清單回報，並在寫入前核對本地參照表。未分類項目按詞語原形與讀音、或文法 pattern 與中文釋義去重。候選搜尋、AI 評改、出題驗證及原形辨認仍可能漏判；主庫的存在檢查使用精確文字比對，中文釋義若只是措辭不同也可能需要人工整理。舊資料若曾在答對時覆蓋句子關聯表，只有當時另存於 `SENTENCE_TARGET_*` 的原指定 ID 能恢復。

## AI 設定

把 `../APIKEY_example.txt` 的欄位填入 `../APIKEY.txt`（路徑相對於 `jp`）。`APIKEY.txt` 已加入 `.gitignore`；程式在執行時讀取它，不把金鑰寫入資料庫。可用 `DEFAULT_PROVIDER`、`OPENAI_API_KEY`、`OPENAI_MODEL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` 設定供應商與模型。

```sh
./sentencejp --provider openai
./sentencejp --provider deepseek
./sentencejp --provider deepseek --model deepseek-chat
./sentencejp --status
```

省略 `--provider` 時使用 `DEFAULT_PROVIDER`，未設定則選 DeepSeek。新題選考點、生成和核對至少各呼叫一次 API，評改再呼叫一次；不合格時會增加出題呼叫。中文題目、日文作答及相關候選項目會送往所選供應商。日文 `TARGET` 只由出題流程產生，評改流程不會取得你的輸入來修改它。

## 手動查詢與批量設定進度

從 `jp` 目錄開啟 `sqlite3 db/Study.db`。`LEVEL` 在 `Japanese.db` 的 `WORD`、`GRAMMAR` 表，不在 `Study.db` 的 `STUDY_WORD`、`STUDY_GRAMMAR` 表。要把 N5 的詞彙和文法設為已掌握，可在 SQLite 中輸入：

```sql
ATTACH DATABASE 'db/Japanese.db' AS japanese;

UPDATE STUDY_WORD
SET ROUND = 3, KNOWN = 1
WHERE WORD_ID IN (SELECT ID FROM japanese.WORD WHERE LEVEL = 5);

UPDATE STUDY_GRAMMAR
SET ROUND = 3, KNOWN = 1
WHERE GRAMMAR_ID IN (SELECT ID FROM japanese.GRAMMAR WHERE LEVEL = 5);
```

這是手動修改進度的命令，不會改表結構。使用 `.quit` 退出 SQLite。

## 本次新增的功能

- 評改後展示該題原指定的詞彙和文法；`SENTENCE_WORD`、`SENTENCE_GRAMMAR` 始終保存原指定 ID。實際使用的主庫 ID 只在本次答對時計數並顯示，不另存句子關聯。
- `MAKE_SENTENCE.TARGET` 保存出題時根據指定項目生成的隱藏日文答案；`ITEM` 保存使用者最新一次輸入，答對也不改成 AI 的答案。
- 依 `Unclassified.sql` 建立 `Unclassified.db`，收錄主庫以外且 AI 能辨認的有效詞彙與文法，避免重複寫入。此庫的 ID 與 `Japanese.db` 的 ID 是不同命名空間。
- 一次啟動可連續完成多題；輸入 `sentencejp.end` 停止並保留當前未作答題目。
- 原有 13 道題已依「同一情境、短句、指定考點」重新選題，舊作答的 `ITEM`、`CORRECTNESS`、`TIME` 已按你的選擇重置。重寫前的完整資料保存在 `db/Study.db.before_coherent_target_rebuild.bak`；詞彙與文法的 `ROUND`、`KNOWN` 保持原值。

## 與最初方案相比

| 原方案 | 目前已實作或新增要求 |
| --- | --- |
| 只增加預選項目的次數 | 答對時只增加實際使用的主庫 ID，包括原本 `KNOWN=0` 的項目 |
| 只有指定詞彙、文法才算答對 | 符合中文題意且自然正確的其他譯法也算答對 |
| 題目可能展示日文參考句 | 答題前只展示中文；評改後才展示期待譯法 |
| 只說更新時間 | 答對、答錯均更新 `MAKE_SENTENCE.TIME` |
| 單題完成即退出 | 評改後繼續下一題，直到 `sentencejp.end` |
| 未處理主庫外項目 | 有效且主庫精確比對不到的項目寫入 `Unclassified.db` |
