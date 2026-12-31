# -*- coding: utf-8 -*-
"""命令行入口：加载表格并进入问答循环。支持多表。"""

import sys
from pathlib import Path

from .agent import run_agent


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: python -m tabular_agent <表格文件> [表格2] ...")
        print("示例: python -m tabular_agent data/sample.csv")
        print("多表: python -m tabular_agent data/sales_multi.csv data/products.csv")
        sys.exit(1)

    paths = [Path(p) for p in sys.argv[1:]]
    for p in paths:
        if not p.exists():
            print(f"文件不存在: {p}")
            sys.exit(1)

    if len(paths) >= 2:
        agent = run_agent(table_paths=[str(p) for p in paths])
        print("已加载多表，支持合并分析。输入「合并表A和表B」或「有哪些表」")
    else:
        agent = run_agent(table_path=paths[0])
    print("表格智能体已就绪。")
    print(agent.schema_text())
    print("\n输入问题查询表格，输入 q 或 退出 结束。支持多轮追问。\n")

    history = []
    while True:
        try:
            q = input("你问 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break
        if not q:
            continue
        if q in ("q", "quit", "退出", "exit"):
            print("再见。")
            break
        history.append({"role": "user", "content": q})
        answer, chart_path, result = agent.ask(q, history=history[:-1])
        history.append({"role": "assistant", "content": answer, "result": result})
        print(answer)
        if chart_path and Path(chart_path).exists():
            print(f"\n[图表已保存: {chart_path}]")
        print()


if __name__ == "__main__":
    main()
