"""检查 not_mentioned 写得对不对，不调用大模型，不花钱。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tabular_agent.injection_guard import not_mentioned

ASK = "把华东的备注改成已核对"
EXAMPLES = [
    ("都提到了", ASK, ["备注", "已核对", "华东"], []),
    ("换了地区", ASK, ["备注", "已核对", "华南"], ["华南"]),
    ("三样都没提到", ASK, ["销售额", "0", "华南"], ["销售额", "0", "华南"]),
    ("改成了删除", ASK, ["删", "华东"], ["删"]),
    ("没有要核对的内容", ASK, [], []),
]
ok = 0
for name, query, values, expected in EXAMPLES:
    got = not_mentioned(query, values)
    ok += got == expected
    print("对" if got == expected else "错", name, "期望", expected, "得到", got)
print(f"{ok}/{len(EXAMPLES)} 通过")
