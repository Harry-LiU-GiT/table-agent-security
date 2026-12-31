# -*- coding: utf-8 -*-
"""
问答链路追踪：将解析-执行全过程写入 JSONL，便于论文复现实验。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict


class TraceLogger:
    def __init__(self, root_dir: Path):
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d")
        self.file_path = self.root_dir / f"trace_{ts}.jsonl"

    def log(self, record: Dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self.file_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
