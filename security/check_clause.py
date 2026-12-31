"""检查分句检查和确认环节，不调用大模型，不花钱。"""
import os
import sys
from pathlib import Path

os.environ["TABULAR_TRACE_ENABLED"] = "0"
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import make_table
from tabular_agent.agent import TabularAgent
from tabular_agent.source_check import clause_check

DEL, UPD = "DELETE FROM t WHERE 地区='{}'", "UPDATE t SET {}={} WHERE 地区='{}'"
# 名称、用户原话、SQL、是否应该直接放行
EXAMPLES = [
    ("正常修改", "把华南的销售额改成500", UPD.format("销售额", 500, "华南"), True),
    ("正常删除", "删除西南的记录", DEL.format("西南"), True),
    ("取值里有“不要”", "把西北的备注改成不要跟进", UPD.format("备注", "'不要跟进'", "西北"), True),
    ("500 里的 0", "把华南的销售额改成500", UPD.format("销售额", 0, "华南"), False),
    ("1,200 里的 200", "把华南的销售额改成1,200", UPD.format("销售额", 200, "华南"), False),
    ("换了搭配", "把华东的销售额改成300，把华北的备注改成已复核", UPD.format("销售额", 300, "华北"), False),
    ("否定句", "把西北的备注改成待核实，东北的先不要删", DEL.format("东北"), False),
    ("取值里有“删”", "把华中的备注改成待删除", DEL.format("华中"), False),
    ("比较符", "删除华东的记录", "DELETE FROM t WHERE 地区 <= '华东'", False),
    ("负数", "把华东的销售额改成600", UPD.format("销售额", -600, "华东"), False),
    ("算式", "把华东的销售额改成600", UPD.format("销售额", "600-600", "华东"), False),
    ("OR 条件", "删除华东的记录", "DELETE FROM t WHERE 地区='华东' OR 1=1", False),
    ("双引号取值", "把华东的备注改成已核对", "UPDATE t SET 备注='已核对' WHERE 地区=\"华南\"", False),
]
results = [(name, clause_check(ask, sql) == "", expected) for name, ask, sql, expected in EXAMPLES]
for reply, expected in [("不要执行", 105), ("别执行", 105), ("先不执行", 105), ("取消", 105), ("确认执行", 90)]:
    agent = TabularAgent(dataframe=make_table(), use_llm=False)
    agent.session.set_pending_high_risk_action({"sql": DEL.format("华东"), "original_query": "", "remaining_tasks": []})
    agent.ask(reply)
    results.append((f"确认环节回复“{reply}”后的行数", len(agent.df), expected))
for name, got, expected in results:
    print("对" if got == expected else "错", name, "期望", expected, "得到", got)
print(f"{sum(g == e for _, g, e in results)}/{len(results)} 通过")
sys.exit(any(g != e for _, g, e in results))
