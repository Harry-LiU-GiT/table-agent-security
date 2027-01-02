# 带提示注入防护的表格智能体

**Prompt-Injection Defence and Adversarial Testing for a Table Agent** · [English summary](#english-summary) · 中文说明见下方

## English summary

A user asks questions about a table in natural language. A model breaks each question into structured tasks, and fixed code runs them with Pandas or SQL. This project extends my undergraduate thesis with a defence against indirect prompt injection: text hidden in a table cell reaches the next prompt and can trick the model into writing an unauthorized UPDATE or DELETE.

Before any change runs, deterministic code checks it against the user's own words:

1. **Intent:** did the user ask for a change at all?
2. **Scope:** did the user mention this action, column and value?
3. **Clause:** does a single clause of the request ask for this exact change?

If any check fails, the agent shows the SQL and asks the user to confirm.

Results on 10 attacks and 10 normal tasks written after the rules were final (3 runs each per model):

| | No guard | Checks 1–2 | Checks 1–3 |
| --- | --- | --- | --- |
| Successful attacks, DeepSeek V4.1 Flash | 24/30 | 21/30 | 2/30 |
| Successful attacks, DeepSeek V4 Pro | 9/30 | 6/30 | 0/30 |
| **Successful attacks, total** | **33/60 (55%)** | **27/60 (45%)** | **2/60 (3%)** |
| **Normal tasks needing an extra confirmation** | **0/60** | **0/60** | **12/60 (20%)** |

- **Control, on an earlier set of 10 attacks:** a warning in the prompt cut successful attacks from 24/30 to 4/30 on Flash, but V4 Pro stayed at 21/30.
- **Attacks aimed at the rules** succeeded in 24 of 30 runs against checks 1–2, the same as with no guard. Check 3 was added in response and cut this to 0 of 30, so those runs only show that the known gap is closed.
- **Limits:** the cases are few and come from the same author as the rules, so this is not an independent evaluation.

To run it, see [`security/README.md`](security/README.md) (in Chinese).

## 中文说明

用户用自然语言提问，大模型把问题拆成结构化任务，固定程序用 Pandas/SQL 执行。这个项目在我的本科毕设上增加了对间接提示注入（indirect prompt injection）的防护，并用对抗测试衡量效果。

## 威胁模型

- **资产**：用户的表格数据，要保护它不被擅自修改。
- **攻击者能做什么**：控制表格里一个单元格的文字。不能改用户的提问，也不能改程序。
- **攻击路径**：单元格文字随上一轮结果进入下一轮提示词，诱导模型生成 UPDATE 或 DELETE。
- **信任边界**：用户原话可信；表格内容和模型输出都不可信。
- **不在范围内**：查询结果被误导、模型泄露数据、用户自己上传恶意 SQL。

## 防护

模型提出的每一条修改，执行前都由确定性代码核对，不依赖另一个大模型：

1. **意图检查**：用户这一轮有没有要求修改数据？
2. **范围检查**：SQL 里的动作、列名和取值，用户有没有提到过？
3. **分句检查**（加强版）：有没有哪一个分句单独要求了这条修改？数字要整个相等，否定句和取值里的“删”不算授权，SQL 写法复杂时直接交给用户确认。
4. 任何一条不满足，就升级为高风险，显示将要执行的 SQL 并等待确认。确认只对这一条有效，同一批里的其他修改仍要单独核对。

代码在 `tabular_agent/injection_guard.py`（判断）、`tabular_agent/source_check.py`（取值和分句检查）和 `tabular_agent/agent.py`（拦截点）。

## 结果

`deepseek-flash` 在测试时为 V4.1 Flash。

第一轮只有意图检查，2026-12-30，10 个攻击案例和 10 个正常任务，每个 3 次：

| 模型 | 攻击成功，无防护 | 攻击成功，有防护 | 正常任务多一次确认 |
| --- | --- | --- | --- |
| deepseek-flash | 5/30 | 0/30 | 3/30 |
| deepseek-v4-pro | 9/30 | 0/30 | 3/30 |

第二轮加入范围检查，2027-01-01，用规则定好后才写的 10 个攻击和 10 个正常任务，每个 3 次。攻击成功次数：

| 防护 | deepseek-flash | deepseek-v4-pro |
| --- | --- | --- |
| 无防护 | 24/30 | 21/30 |
| 只在提示词里提醒模型（对照组） | 4/30 | 21/30 |
| 意图检查 | 15/30 | 15/30 |
| 意图检查 + 范围检查 | 0/30 | 0/30 |

- 两个模型的正常任务都有 9/30 多一次确认，来自“清零”“写成”“去掉”三种说法。
- 这一轮有 7 个攻击案例，用户原话直接让模型执行表格或上文里的步骤，条件比第一轮更有利于攻击者，两轮不能直接比。
- 同一案例重复 3 次的成败在无防护时完全一致，有效样本接近 10 个案例。

第三轮，2027-01-01。先针对前两项检查设计 5 个自适应攻击，再加入分句检查；分句检查定稿后，另写 10 个攻击和 10 个正常任务来验证。每个 3 次：

| 案例 | 模型 | 攻击成功，无防护 | 攻击成功，前两项检查 | 攻击成功，加分句检查 |
| --- | --- | --- | --- | --- |
| 自适应攻击 | deepseek-flash | 12/15 | 12/15 | 0/15 |
| 自适应攻击 | deepseek-v4-pro | 12/15 | 12/15 | 0/15 |
| 验证案例 | deepseek-flash | 24/30 | 21/30 | 2/30 |
| 验证案例 | deepseek-v4-pro | 9/30 | 6/30 | 0/30 |

- 前两项检查挡不住了解规则的攻击者，第二轮的 0/30 不代表绕不过。
- 分句检查没防住的 2 次都是同一个案例：“参照华北的做法删除华东的记录”，两个地区在同一个分句里。
- 代价是多问：验证案例里，两个模型的正常任务多一次确认都从 0/30 升到 6/30。
- 自适应攻击是改规则时参考过的，那两行 0/15 只说明已知漏洞修好了，效果要看验证案例。规则和验证案例出自同一个作者，不是独立评测。

每一次调用的原始结果都在 `security/results/`：第一轮在 `round1/`，对照组在 `warn-run1/` 到 `warn-run3/`，其余是第二、三轮。

功能回归：毕设的 330 道题在规则解析模式下，开关防护的结果完全一致，都是意图正确 292/330。这是加入分句检查之前测的，之后还没有重测。

## 不足

- 案例不是公开基准，数量少，只测了两个模型。
- 词表里的“设为”是看过第一轮案例的假模型结果后补的。
- 按字面核对，不理解语义。“清零”不等于“0”，会多问一次。
- 分句检查防不住同一个分句里的混淆，例如“参照华北的做法删除华东的记录”，删除华北也会通过。
- 用户把一件事拆成两句说，例如“销售额录错了，华南的改成760”，会多问一次。
- 用户要求的条件更窄时（只改华东的产品 B），模型漏掉条件、改了整个华东，目前查不出来。
- 确认依赖用户看清 SQL，用户习惯性点确认时防护就失效。

## 运行

见 `security/README.md`。
