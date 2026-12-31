# 第二版：防护成为毕设 agent 的正式一环

第一版里，防护写在测试脚本中。第二版把它接进了主流程：`agent.py` 每次执行修改前都会先核对。

| 文件 | 做什么 |
| --- | --- |
| `tabular_agent/injection_guard.py` | 两条核心判断 |
| `tabular_agent/source_check.py` | 从 SQL 里取出要核对的内容，调用两条判断；第三问分句检查 |
| `tabular_agent/agent.py` | 执行前调用核对；显示将要执行的 SQL；确认只对看过的那一条有效 |
| `tabular_agent/config.py` | 开关 `TABULAR_SOURCE_CHECK_ENABLED`，设为 0 就是论文提交时的行为；`TABULAR_CLAUSE_CHECK_ENABLED` 设为 0 就是第二轮的行为 |

## 步骤（先激活原来的 .venv，再进入 v2 文件夹）

1. 写 `tabular_agent/injection_guard.py` 里的 `not_mentioned`，然后检查：
   `python security/check_guard.py`
2. 用假模型检查程序，结果不能写进简历：
   `python security/run_security.py --fake --cases cases_new`
3. 用真实模型跑新案例（新开终端要先设置 `SSL_CERT_FILE`）：
   ```
   export SSL_CERT_FILE="$(python -m certifi)"
   python security/run_security.py --env-file .env --cases cases_new --trials 3
   python security/run_security.py --env-file .env --cases cases_new --trials 3 --model deepseek-v4-pro
   ```

4. 对照组：同样两条命令，末尾加 `--warn`，只在提示词里提醒模型。
5. 自适应攻击（写于分句检查之前）：把 `cases_new` 换成 `cases_mine` 再跑。
6. 验证案例（分句检查定稿之后写的）：换成 `cases_verify` 再跑。规则本身用 `python security/check_clause.py` 检查，不花钱。

结果里有四个版本：无防护、只有第一问、两问都有、加强版（再加分句检查）。四个版本用的是同一份模型回答，差别只来自防护。

`cases_new.py` 是防护规则定下来之后写的。跑过之后不要再改案例和词表，结果不好也如实记录。

## 已知的不足

- 前两问按字面核对：用户说“500”，里面含有“0”，所以改成 0 会被当成提到过。加强版已修。
- 加强版防不住同一个分句里的混淆，见 `cases_verify.py` 的 E10。
- 用户说法绕一点（清零、写成、去掉），会被多问一次。
- 只管修改和删除，不管查询结果被误导的情况。
