# -*- coding: utf-8 -*-
"""用 LLM 对单步分析结果做简短自然语言解释。"""

from typing import Any, Dict, Optional

from . import llm_config


def explain_step(
    user_query: str,
    intent: str,
    params: Dict[str, Any],
    result_preview: str,
    *,
    max_tokens: int = 400,
) -> Optional[str]:
    """
    根据当前意图与结果预览生成 2~4 句中文解释；失败返回 None。
    """
    if not llm_config.is_llm_available():
        return None
    system = (
        "你是数据分析助手。用 2～4 句简体中文解释这一步在做什么、结果要点，"
        "不要编造数字；若预览中无数据则说明无法从结果得出结论。"
    )
    user = (
        f"用户问题：{user_query}\n"
        f"本步意图：{intent}\n"
        f"参数：{params}\n"
        f"结果预览：\n{result_preview[:3500]}"
    )
    try:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        return llm_config.call_chat(messages, temperature=0.2, max_tokens=max_tokens)
    except Exception:
        return None
