# -*- coding: utf-8 -*-
"""
智能建议生成模块：结合 LLM 对分析结果生成自然语言总结与优化建议。
对应开题任务书：实现基于分析结果的智能建议生成。
"""

from typing import Optional

from .llm_config import call_chat, is_llm_available, get_api_key_name, get_last_error


SUGGEST_PROMPT = """你是一个企业销售数据分析专家。根据以下销售数据分析结果，请用中文生成结构化报告。

分析结果（含具体数字与表格片段，请逐段引用）：
{result_summary}

请严格按照以下格式输出。
**硬性要求**：至少引用 4 个不同的具体数字（金额、占比%、同比/环比%、行数、月份名+数值等均可）；「主要发现」中至少 1 条需直接复述或概括「全表数值列 sum/mean/max/min」中的数字；禁止仅用「较好」「值得关注」等无数字套话。

示例：
- 正确：「华东地区销售额 265.1 万，占比 38.9%」
- 错误：「华东地区表现较好」（无数字）

## 主要发现
- （2-4条，每条含至少一个数字）
- 

## 优化建议
- （2-4条，每条需点名至少一个地区/产品/月份并关联上述数字）
- 

不要输出 JSON，直接输出上述格式的文本。"""


def _fallback_structured_report(result_summary: str, llm_unavailable: bool = False) -> str:
    """LLM 不可用时的简易结构化报告（从摘要提取关键行）。"""
    header = "（未配置 LLM，以下为基于数据的简易报告）\n\n" if llm_unavailable else ""
    lines = [l.strip() for l in result_summary.split("\n") if l.strip()][:15]
    findings = []
    for line in lines:
        if any(c in line for c in ["地区", "产品", "销售额", "利润", "%", "万"]) and len(line) < 80:
            findings.append(f"- {line}")
    if not findings:
        findings = ["- 请配置 LLM 以获取更详细的智能建议。"]
    return header + "## 主要发现\n" + "\n".join(findings[:4]) + "\n\n## 优化建议\n- 建议结合各地区销售表现调整促销策略\n- 建议关注销售额波动较大的月份\n- 建议优化低表现产品或区域的推广力度"


def generate_suggestions(result_summary: str) -> Optional[str]:
    """
    调用 LLM 根据分析结果生成结构化报告（主要发现 + 优化建议）。
    若 LLM 不可用，返回简易结构化报告。
    """
    if not is_llm_available():
        return _fallback_structured_report(result_summary, llm_unavailable=True)

    prompt = SUGGEST_PROMPT.format(result_summary=result_summary[:4500])
    result = call_chat([{"role": "user", "content": prompt}], temperature=0.3)
    if result:
        return result
    err = get_last_error() or "未知错误"
    return f"LLM 调用失败: {err}\n\n" + _fallback_structured_report(result_summary, llm_unavailable=False)
