# 日语学习 Agent 使用说明

这套程序有三种练习：背单词、学语法、用日语造句。下面先说明你会看到什么、程序会怎样记录，再解释数据库字段。

## 从哪里开始

在 `jp` 目录运行：

~~~sh
./wordjp -n5
./grammarjp -n5
./sentencejp
./sentencejp --status
~~~

前两个命令分别学习 N5 单词和语法，也支持 N1–N5。`./sentencejp` 是看中文题目、用日语造句。`--status` 只查看进度和待完成的题目，不调用 AI。生成新造句题前，至少要有 2 个已掌握单词和 2 个已掌握语法，否则程序会提示先学习。

## 先看懂几个词

| 名称 | 意思 |
| --- | --- |
| `ID` | 主数据库中一个单词或语法的编号。 |
| `ROUND` | 这个项目累计练习了多少次。达到 3 次时，会标记为已掌握。 |
| `KNOWN=0` / `KNOWN=1` | 尚未掌握 / 已掌握。 |
| `CHN` | 造句题显示给你的中文题目。 |
| `TARGET` | 出题时生成的日语参考句。答题前隐藏；评改 AI 不会生成或改写它。 |
| `ITEM` | 你最近一次输入的日语句子。答对后也保留你的原句。 |
| `CORRECTNESS` | `NULL` 表示尚未评改，`0` 表示答错，`1` 表示答对。 |
| `TIME` | 这道题最近一次完成评改的 Unix 时间戳。 |

## 背单词：`wordjp`

- 运行 `./wordjp -n5` 后，程序随机显示一个 N5 且 `KNOWN=0` 的单词。同一次运行不会重复显示同一个 ID。
- 你会看到单词 ID、词形、读音、中文意思、词性、声调，以及日中例句。
- 每显示一次，该词的 `ROUND` 加 1；达到 3 次后，`KNOWN` 变成 `1`，不再参加普通学习抽选。
- 想重新学习某个词，可以运行 `./wordjp -unknown 词语`。所有同名词的 `ROUND` 和 `KNOWN` 都会归零。
- 在互动中输入 `wordjp.end`、`q` 或 `quit` 可以退出。

## 学语法：`grammarjp`

- 运行 `./grammarjp -n5` 后，程序随机显示一个 N5 且 `KNOWN=0` 的语法。
- 你会看到语法 ID、形式（pattern）、中文意思、接续方式（formation），以及日中例句。
- 每显示一次，该语法的 `ROUND` 加 1；达到 3 次后，`KNOWN` 变成 `1`。
- 想重新学习某个语法，可以运行 `./grammarjp -unknown 123`，其中 `123` 是语法 ID。这会把该语法的 `ROUND` 和 `KNOWN` 归零。
- 在互动中输入 `grammarjp.end`、`q` 或 `quit` 可以退出。

## 造句：`sentencejp`

### 1. 程序怎样出题

程序先找尚未评改的旧题；其次找答错且距离上次评改已满 7 天的旧题。都没有时才生成新题。

新题从 `KNOWN=1` 的项目中选考点。程序最多抽取 50 个单词、20 个语法作为候选；`ROUND` 较小的项目更容易被抽中。AI 再从候选中各选 **2 个不同 ID**，写出简短的中文题目，以及包含这 4 个项目的日语参考句。四个考点必须自然地服务于同一个情境。

程序会再次请 AI 检查：中日题意是否一致、参考句是否真的用了指定项目、情境是否连贯。题目不能靠多段问答或硬接“之后”来凑考点。检查不通过时最多重写 3 次；仍不合格就重选考点，最多尝试 5 组。

出题时，中文存入 `CHN`，日语参考句存入 `TARGET`，指定 ID 存入 `SENTENCE_WORD` 和 `SENTENCE_GRAMMAR`。**答题前只显示中文**，不显示参考句和指定项目。新题的 `ITEM` 起初为空。

### 2. 你怎样作答

输入日语句子后，程序立即把它存入 `ITEM`。输入空白会再次提示同一题；输入 `sentencejp.end` 可以退出，并保留尚未作答的题目。旧命令 `sentence.end` 也能用。如果评改 API 中断，下次运行会接着处理已保存的答案。

### 3. 怎样判断答对

**AI 只根据中文题意和你的日语输入，判断句子是否自然、语法是否正确、意思是否符合题目。**它不会生成或改写 `TARGET`。

预先选出的 2 个单词、2 个语法是**出题目标**，不是必须使用的答案。即使你用了别的表达，只要句子自然、正确、切题，也算答对。

程序会从主数据库的候选项目中识别你实际用了哪些 ID。候选项目可以是 `KNOWN=0`，也可以是 `KNOWN=1`。AI 只能回报本次传给它的候选 ID，程序写入前还会核对本地参照表。AI 还会报告它认为有效、但没有对应候选 ID 的词汇和语法；程序随后按词形与读音、语法 pattern 与中文释义查主库。仍找不到的项目才存入 `Unclassified.db`。**整句答错时，其中有效的项目也可以收录到这个库。**未分类词汇按原形和读音去重，语法按 pattern 和中文释义去重；它们不会增加 `Study.db` 中的练习次数。

例如，题目预选了词 A，你用词 B 写出了正确、自然的句子：这题仍算答对。如果词 B 在本次候选项目中、且 AI 识别出它的主库 ID，程序给词 B 加次数，不给没用到的词 A 加次数。词 B 不在候选项目中时，不会凭空给它加次数；程序仍会检查是否需要把它存入未分类库。

### 4. 评改后会发生什么

| 结果 | 程序记录什么 | 什么时候能再练 |
| --- | --- | --- |
| 答对 | `CORRECTNESS=1`，更新 `TIME`；只有实际使用且匹配到主库 ID 的项目 `ROUND` 加 1。达到 3 次的项目变为 `KNOWN=1`。 | 这题已完成。 |
| 答错 | `CORRECTNESS=0`，更新 `TIME`；单词和语法的 `ROUND` 都不增加。 | 至少 7 天后可以重答；再次答错就重新计算 7 天。 |

两种情况下，`ITEM` 都保留你这次输入的句子，`TARGET` 都保留出题时生成的参考句。重答旧题时，新的输入会替换旧的 `ITEM`。如果旧题的 `TARGET` 为空，程序会根据原中文题目和原指定项目补上参考句，不使用旧 `ITEM`。

评改后，程序显示结果、评语、期待的日语译法、实际加次数的主库 ID 或下次重练时间，以及新增的未分类项目。然后，它会按 `wordjp`／`grammarjp` 的格式展示**这道题原来指定的**单词、语法、ID、释义、接续方式和例句，并继续下一题。输入 `sentencejp.end`、结束输入或遇到错误时才返回终端。

原指定 ID 始终保存在 `SENTENCE_WORD`、`SENTENCE_GRAMMAR`。你实际使用的 ID 只用于这次计数和结果显示，不会覆盖原指定 ID，也不会另写入句子关联表。

## 数据放在哪里

| 文件 | 保存什么 |
| --- | --- |
| `db/Japanese.db`、`db/Japanese.sql` | 单词、语法和主库表结构；`WORD.ID`、`GRAMMAR.ID` 是主库 ID。 |
| `db/Study.db`、`db/Study.sql` | 学习进度、例句、造句题目及关联。 |
| `db/Unclassified.db`、`db/Unclassified.sql` | 句中有效、但主库查不到的词汇和语法；这里的 ID 与主库 ID 分开。 |

`Study.db` 的 `WORD_REF`、`GRAMMAR_REF` 要由程序与 `Japanese.db` 的 ID 核对，因为 SQLite 不支持跨数据库外键。其他学习表再用本地外键连接这两张参照表。

程序文件也在 `jp` 目录：`agent/study_agent.py` 负责单词、语法和进度；`agent/sentence_agent.py`、`agent/sentence_core.py` 负责造句流程；`agent/sentence_ai.py` 负责 AI 出题与评改；`agent/unclassified.py` 负责检查主库和保存未分类项目。`notes/` 放 CSV 导入及数据库迁移工具。

## 设置 AI

按照 `../APIKEY_example.txt` 填写 `../APIKEY.txt`，这里的路径相对于 `jp` 目录。程序运行时读取密钥，不把密钥写入数据库；`APIKEY.txt` 已加入 `.gitignore`。可设置 `DEFAULT_PROVIDER`、`OPENAI_API_KEY`、`OPENAI_MODEL`、`DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL`。

~~~sh
./sentencejp --provider openai
./sentencejp --provider deepseek
./sentencejp --provider deepseek --model deepseek-chat
./sentencejp --status
~~~

不指定 `--provider` 时，使用 `DEFAULT_PROVIDER`；如果也没设置，默认选 DeepSeek。新题的选考点、生成和检查至少各调用一次 API，评改再调用一次；题目不合格会增加调用次数。中文题目、日语作答和相关候选项目会发给所选供应商。`TARGET` 只在出题流程生成，评改流程不会用你的输入改写它。

## 手动把 N5 进度设为已掌握

在 `jp` 目录运行 `sqlite3 db/Study.db`，再输入下面的 SQL。`LEVEL` 在主库 `Japanese.db` 的 `WORD`、`GRAMMAR` 表中，不在 `Study.db` 的进度表中。

~~~sql
ATTACH DATABASE 'db/Japanese.db' AS japanese;

UPDATE STUDY_WORD
SET ROUND = 3, KNOWN = 1
WHERE WORD_ID IN (SELECT ID FROM japanese.WORD WHERE LEVEL = 5);

UPDATE STUDY_GRAMMAR
SET ROUND = 3, KNOWN = 1
WHERE GRAMMAR_ID IN (SELECT ID FROM japanese.GRAMMAR WHERE LEVEL = 5);
~~~

这只修改学习进度，不改表结构。输入 `.quit` 退出 SQLite。

## 已知限制与旧数据

候选搜索、AI 评改、出题检查和词语原形识别都可能漏判。程序检查项目是否已在主库时使用精确文字比对；如果中文释义只是措辞不同，也可能需要人工整理。

旧数据如果曾在答对时覆盖句子关联表，只有当时另存于 `SENTENCE_TARGET_*` 的原指定 ID 能恢复。此前的 13 道题已按“单一情境、短句、指定考点”重选；旧作答的 `ITEM`、`CORRECTNESS`、`TIME` 已重置，重写前的完整数据保存在 `db/Study.db.before_coherent_target_rebuild.bak`。单词和语法的 `ROUND`、`KNOWN` 保持原值。
