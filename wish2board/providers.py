"""多模型厂商注册表 — 赛事全球模型接入。

设计原则:
- 同一作品版本 + 同一组测试样例 → 验证不同厂商 → 可复现运行记录
- 每个厂商一条 ProviderConfig：id / name / api_type / base_url / model / auth
- api_type 决定调用哪个底层适配器: openai | anthropic | gemini
- 通过环境变量注入 API Key，不硬编码凭据
- 未配置 Key 的厂商在测试矩阵中自动跳过

接入新厂商: 在 BUILTIN_PROVIDERS 添加一条，或运行时通过 env 覆盖。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .llm import (
    SYSTEM_PROMPT,
    LLMError,
    call_anthropic_messages,
    call_gemini_generate_content,
    call_openai_compatible,
)
from .spec import Spec, compile_wish


# ── Provider config ──────────────────────────────────────────────

@dataclass
class ProviderConfig:
    """单个模型厂商的完整配置。"""
    id: str                       # 短标识符: "dsh", "openai", "claude" ...
    name: str                     # 显示名: "DeepSeek Harness"
    api_type: str                 # "openai" | "anthropic" | "gemini"
    base_url: str                 # API 端点 (不含 /chat/completions 等后缀)
    model: str                    # 默认模型名
    api_key_env: str              # 环境变量名, 运行时读取
    extra_headers: Dict[str, str] = field(default_factory=dict)

    def resolve_key(self) -> Optional[str]:
        """读取环境变量中的 API Key。"""
        return os.environ.get(self.api_key_env)

    @property
    def has_key(self) -> bool:
        return bool(self.resolve_key())


# ── Built-in registry ────────────────────────────────────────────

BUILTIN_PROVIDERS: Dict[str, ProviderConfig] = {
    # ── OpenAI 兼容协议 ──
    "openai": ProviderConfig(
        id="openai", name="OpenAI", api_type="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-4o",
        api_key_env="OPENAI_API_KEY",
    ),
    "dsh": ProviderConfig(
        id="dsh", name="DeepSeek Harness", api_type="openai",
        base_url=os.environ.get("DSH_BASE_URL", "http://127.0.0.1:1693/v1"),
        model="deepseek-v4-pro",
        api_key_env="DSH_API_KEY",
    ),
    "deepseek": ProviderConfig(
        id="deepseek", name="DeepSeek", api_type="openai",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
        api_key_env="DEEPSEEK_API_KEY",
    ),
    "workbuddy": ProviderConfig(
        id="workbuddy", name="WorkBuddy", api_type="openai",
        base_url=os.environ.get("WORKBUDDY_BASE_URL", "https://tokenhub.tencentmaas.com/v1"),
        model="deepseek-v4.1-flash",
        api_key_env="WORKBUDDY_API_KEY",
    ),
    "qoderwork": ProviderConfig(
        id="qoderwork", name="QoderWork", api_type="openai",
        base_url=os.environ.get("QW_BASE_URL", ""),
        model="qw-code",
        api_key_env="QW_API_KEY",
    ),
    "trae": ProviderConfig(
        id="trae", name="Trae", api_type="openai",
        base_url=os.environ.get("TRAE_BASE_URL", ""),
        model="trae-default",
        api_key_env="TRAE_API_KEY",
    ),
    "codex": ProviderConfig(
        id="codex", name="OpenAI Codex CLI", api_type="openai",
        base_url="https://api.openai.com/v1",
        model="codex-cli",
        api_key_env="CODEX_API_KEY",
    ),

    # ── 非 OpenAI 协议 ──
    "claude": ProviderConfig(
        id="claude", name="Claude Code (Anthropic)", api_type="anthropic",
        base_url="https://api.anthropic.com/v1",
        model="claude-sonnet-4-20250514",
        api_key_env="ANTHROPIC_API_KEY",
    ),
    "gemini": ProviderConfig(
        id="gemini", name="Google Antigravity (Gemini)", api_type="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-2.5-flash",
        api_key_env="GEMINI_API_KEY",
    ),

    # ── 嘉立创专用 Agent (12/20 前开放, 占位) ──
    "jlcpcb": ProviderConfig(
        id="jlcpcb", name="嘉立创专用 Agent", api_type="openai",
        base_url=os.environ.get("JLC_AGENT_BASE_URL", ""),
        model="jlc-agent",
        api_key_env="JLC_AGENT_API_KEY",
    ),
}


# ── Registry operations ──────────────────────────────────────────

def get_provider(provider_id: str) -> ProviderConfig:
    """按 id 查找厂商配置, 找不到抛出 KeyError。"""
    cfg = BUILTIN_PROVIDERS.get(provider_id)
    if cfg is None:
        available = ", ".join(BUILTIN_PROVIDERS)
        raise KeyError(f"未知厂商 '{provider_id}'. 可用: {available}")
    return cfg


def list_providers() -> List[ProviderConfig]:
    """列出所有已注册厂商。"""
    return list(BUILTIN_PROVIDERS.values())


def list_configured_providers() -> List[ProviderConfig]:
    """列出所有已配置 API Key 的厂商。"""
    return [p for p in BUILTIN_PROVIDERS.values() if p.has_key]


# ── Unified compile entry ────────────────────────────────────────

# API 适配器分发表
_DISPATCH = {
    "openai":    call_openai_compatible,
    "anthropic": call_anthropic_messages,
    "gemini":    call_gemini_generate_content,
}


def compile_with_provider(
    wish: str,
    provider_id: str,
    *,
    base_spec: Optional[Spec] = None,
    record_path: Optional[str] = None,
    timeout: float = 90.0,
    # 覆盖项 (留空则用 provider 默认值)
    base_url: str = "",
    model: str = "",
    api_key: str = "",
) -> Spec:
    """使用指定厂商编译 wish → Spec.

    流程: 查找 provider → 获取 API Key → 调用对应适配器 →
          规则层解析安全约束 → 叠加模型输出 → 重算安全约束。

    record_path: 写入可复现运行记录 (JSON)
    """
    provider = get_provider(provider_id)

    url  = base_url or provider.base_url
    mdl  = model    or provider.model
    key  = api_key  or provider.resolve_key()

    if not url:
        raise LLMError(f"厂商 '{provider_id}' 未配置 base_url")
    if not key:
        raise LLMError(
            f"厂商 '{provider_id}' 未配置 API Key "
            f"(需要环境变量 {provider.api_key_env})"
        )

    adapter = _DISPATCH.get(provider.api_type)
    if adapter is None:
        raise LLMError(f"不支持的 api_type: {provider.api_type}")

    raw = adapter(wish, url, mdl, key, timeout=timeout)

    # 规则层: 先解析完整安全约束, 再叠加模型指标/器件值, 最后重算
    source = f"{provider.id}:{mdl}"
    spec = compile_wish(wish, base=base_spec, source=source)

    for k, v in (raw.get("metrics") or {}).items():
        spec.metrics[k] = v
    for delta in raw.get("bom_deltas") or []:
        for item in spec.bom:
            if item["designator"] == delta.get("designator") and "value" in delta:
                item["value"] = delta["value"]

    spec = compile_wish(wish, base=spec, source=source)

    # 可复现运行记录
    if record_path:
        record = {
            "provider": provider.id,
            "provider_name": provider.name,
            "model": mdl,
            "base_url": url,
            "wish": wish,
            "model_response": raw,
            "compiled": spec.to_dict(),
            "api_type": provider.api_type,
        }
        os.makedirs(os.path.dirname(record_path) or ".", exist_ok=True)
        with open(record_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)

    return spec