# -*- coding: utf-8 -*-
"""
LLM 统一配置：指令语义解析与智能建议生成共用。
支持 DeepSeek、OpenAI（兼容 OpenAI API 格式）。
含本地缓存，相同请求直接返回缓存结果，减少 API 调用与费用。

扩展（论文讨论）：若接入 TableGPT2 等表格专用模型，可在此增加 PROVIDER 分支，
保持 call_chat(messages, ...) 入参不变即可与 llm_parser / suggester 复用。
"""

import hashlib
import json
import os
import signal
from contextlib import contextmanager
from typing import Optional

# 本地缓存：key -> response，相同问题不重复调用 API
_LLM_CACHE: dict[str, str] = {}
_last_error: Optional[str] = None

# 启动时加载 .env（从项目根目录，与 app.py 同级）
try:
    from dotenv import load_dotenv
    from pathlib import Path
    _project_root = Path(__file__).resolve().parent.parent
    _env_file = _project_root / ".env"
    if _env_file.exists():
        load_dotenv(_env_file)
    else:
        load_dotenv()
except ImportError:
    pass

from .config import llm_cache_size

_LLM_CACHE_MAX_SIZE = llm_cache_size()

# 最近一次 chat.completions 的 token 用量（若提供商返回）
_last_completion_usage: Optional[dict] = None

# 提供商：deepseek | openai | tablegpt2 | custom（后两者为 OpenAI 兼容网关，便于论文对比实验）
PROVIDER = os.environ.get("TABULAR_LLM_PROVIDER", "deepseek").lower()

# DeepSeek 配置（兼容 OpenAI API 格式）
DEEPSEEK_BASE = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL = os.environ.get("TABULAR_LLM_MODEL", "deepseek-chat")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")

# OpenAI 配置
OPENAI_BASE = "https://api.openai.com/v1"
OPENAI_MODEL = os.environ.get("TABULAR_LLM_MODEL", "gpt-4o-mini")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")

# TableGPT2 / 自建 OpenAI 兼容服务（论文对比用）
TABLEGPT2_BASE = os.environ.get("TABLEGPT2_BASE_URL", "").strip()
TABLEGPT2_API_KEY = os.environ.get("TABLEGPT2_API_KEY", "").strip()
TABLEGPT2_MODEL = os.environ.get("TABLEGPT2_MODEL", os.environ.get("TABULAR_LLM_MODEL", "tablegpt2"))

CUSTOM_BASE = os.environ.get("TABULAR_CUSTOM_BASE_URL", "").strip()
CUSTOM_API_KEY = os.environ.get("TABULAR_CUSTOM_API_KEY", "").strip()
CUSTOM_MODEL = os.environ.get("TABULAR_CUSTOM_MODEL", os.environ.get("TABULAR_LLM_MODEL", "custom"))


def _read_timeout_seconds(default: float = 60.0) -> float:
    """读取请求超时秒数，异常或非法值回退默认。"""
    raw = (os.environ.get("TABULAR_LLM_TIMEOUT_S", "") or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
        if value > 0:
            return value
    except Exception:
        pass
    return default


LLM_TIMEOUT_S = _read_timeout_seconds()


@contextmanager
def _hard_timeout(seconds: float):
    """主线程 Unix 环境下的硬超时兜底，避免底层网络调用长时间卡死。"""
    if seconds <= 0:
        yield
        return
    # 非主线程或不支持 SIGALRM 的环境直接跳过硬超时
    try:
        old_handler = signal.getsignal(signal.SIGALRM)
    except Exception:
        yield
        return

    def _raise_timeout(_signum, _frame):
        raise TimeoutError(f"LLM hard timeout after {seconds}s")

    try:
        signal.signal(signal.SIGALRM, _raise_timeout)
        signal.setitimer(signal.ITIMER_REAL, float(seconds))
        yield
    finally:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, old_handler)
        except Exception:
            pass

# 当前使用的 key、base、model
if PROVIDER == "deepseek":
    API_KEY = DEEPSEEK_API_KEY
    API_BASE = DEEPSEEK_BASE
    DEFAULT_MODEL = DEEPSEEK_MODEL
elif PROVIDER in ("tablegpt2", "tablegpt"):
    API_KEY = TABLEGPT2_API_KEY
    API_BASE = TABLEGPT2_BASE or CUSTOM_BASE
    DEFAULT_MODEL = TABLEGPT2_MODEL
elif PROVIDER == "custom":
    API_KEY = CUSTOM_API_KEY or TABLEGPT2_API_KEY
    API_BASE = CUSTOM_BASE or TABLEGPT2_BASE
    DEFAULT_MODEL = CUSTOM_MODEL
else:
    API_KEY = OPENAI_API_KEY
    API_BASE = OPENAI_BASE
    DEFAULT_MODEL = OPENAI_MODEL


def is_llm_available() -> bool:
    """是否已配置 LLM API Key。"""
    return bool(API_KEY)


def get_api_key_name() -> str:
    """返回当前提供商需要的环境变量名。"""
    if PROVIDER == "deepseek":
        return "DEEPSEEK_API_KEY"
    if PROVIDER in ("tablegpt2", "tablegpt"):
        return "TABLEGPT2_API_KEY"
    if PROVIDER == "custom":
        return "TABULAR_CUSTOM_API_KEY"
    return "OPENAI_API_KEY"


def get_llm_benchmark_metadata() -> dict:
    """
    写入评测报告的环境元数据（便于论文记录可重复性：提供商、模型名；不回显完整 Key）。
    """
    return {
        "TABULAR_LLM_PROVIDER": PROVIDER,
        "TABULAR_LLM_MODEL": DEFAULT_MODEL,
        "api_base_host": API_BASE.replace("https://", "").split("/")[0] if API_BASE else "",
    }


def get_client():
    """获取 LLM 客户端（OpenAI 兼容接口），未配置时返回 None。"""
    if not API_KEY:
        return None
    if PROVIDER in ("tablegpt2", "tablegpt", "custom") and not (API_BASE or "").strip():
        global _last_error
        _last_error = "TABULAR_LLM_PROVIDER 为 tablegpt2/custom 时请在 .env 设置 TABLEGPT2_BASE_URL 或 TABULAR_CUSTOM_BASE_URL"
        return None
    try:
        from openai import OpenAI
        return OpenAI(
            api_key=API_KEY,
            base_url=API_BASE,
            timeout=LLM_TIMEOUT_S,
            max_retries=0,
        )
    except ImportError:
        return None


def _cache_key(
    messages: list,
    model: str,
    temperature: float,
    max_tokens: Optional[int] = None,
) -> str:
    """生成缓存键。"""
    raw = json.dumps(
        {"messages": messages, "model": model, "temperature": temperature, "max_tokens": max_tokens},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def call_chat(
    messages: list,
    model: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: Optional[int] = None,
) -> Optional[str]:
    """
    统一调用 LLM 对话接口。相同请求优先返回本地缓存。
    :param messages: [{"role": "user", "content": "..."}]
    :return: 模型回复文本，失败返回 None
    """
    model = model or DEFAULT_MODEL
    key = _cache_key(messages, model, temperature, max_tokens)

    # 命中缓存
    if key in _LLM_CACHE:
        return _LLM_CACHE[key]

    client = get_client()
    if not client:
        return None
    try:
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "timeout": LLM_TIMEOUT_S,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        with _hard_timeout(LLM_TIMEOUT_S + 2.0):
            resp = client.chat.completions.create(**kwargs)
        global _last_completion_usage
        _last_completion_usage = None
        try:
            u = getattr(resp, "usage", None)
            if u is not None:
                _last_completion_usage = {
                    "prompt_tokens": getattr(u, "prompt_tokens", None),
                    "completion_tokens": getattr(u, "completion_tokens", None),
                    "total_tokens": getattr(u, "total_tokens", None),
                }
        except Exception:
            pass
        result = resp.choices[0].message.content.strip()
        # 写入缓存，超出容量时删除最旧的一半
        if len(_LLM_CACHE) >= _LLM_CACHE_MAX_SIZE:
            for k in list(_LLM_CACHE.keys())[: _LLM_CACHE_MAX_SIZE // 2]:
                del _LLM_CACHE[k]
        _LLM_CACHE[key] = result
        return result
    except Exception as e:
        global _last_error
        _last_error = str(e)
        return None


def get_last_error() -> Optional[str]:
    """获取最近一次 API 调用的错误信息，用于调试。"""
    return _last_error


def get_last_completion_usage() -> Optional[dict]:
    """最近一次成功的 chat 调用的 token 用量（无则 None）。"""
    return _last_completion_usage


def clear_llm_cache() -> int:
    """清空 LLM 缓存，返回清除的条目数。"""
    n = len(_LLM_CACHE)
    _LLM_CACHE.clear()
    return n
