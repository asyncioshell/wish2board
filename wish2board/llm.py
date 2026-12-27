"""可选 LLM 适配器：OpenAI 兼容 Chat Completions → 同一 Spec schema。

工具生态赛道不强制接模型；未配置 API Key 时 compile_wish 走本地确定性规则。
接入模型时，安全类锁定约束仍由规则层合并兜底，避免模型输出遗漏关键硬件约束。
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict, Optional

from .spec import Spec, compile_wish

SYSTEM_PROMPT = """你是硬件规格编译器。把用户的中文产品构想转换为严格 JSON，不要输出 Markdown 或解释。
字段：
{"product": str, "functions": [str], "metrics": {str: number|str}, "bom_deltas": [{"designator": str, "value": str}]}
只输出可量化、可核验的指标与器件值，不要虚构立创商城编号。
"""


class LLMError(RuntimeError):
    pass


def call_openai_compatible(wish: str, base_url: str, model: str,
                           api_key: str, timeout: float = 90.0) -> Dict[str, Any]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": wish},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    text = body["choices"][0]["message"]["content"].strip()
    if text.startswith("```"):
        text = "\n".join(line for line in text.splitlines() if not line.startswith("```")).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"模型输出非合法 JSON: {str(exc)[:160]}") from exc


def call_anthropic_messages(wish: str, base_url: str, model: str,
                            api_key: str, timeout: float = 30.0) -> Dict[str, Any]:
    """Anthropic Messages API 适配器。

    POST {base_url}/messages
    Headers: x-api-key, anthropic-version: 2023-06-01
    """
    url = base_url.rstrip("/") + "/messages"
    payload = {
        "model": model,
        "max_tokens": 1024,
        "temperature": 0,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": wish}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    text = body["content"][0]["text"].strip()
    if text.startswith("```"):
        text = "\n".join(line for line in text.splitlines() if not line.startswith("```")).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"模型输出非合法 JSON: {str(exc)[:160]}") from exc


def call_gemini_generate_content(wish: str, base_url: str, model: str,
                                  api_key: str, timeout: float = 30.0) -> Dict[str, Any]:
    """Google Gemini API 适配器 (generateContent)。

    POST {base_url}/models/{model}:generateContent?key={api_key}
    """
    url = f"{base_url.rstrip('/')}/models/{model}:generateContent?key={api_key}"
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": wish}]}],
        "generationConfig": {"temperature": 0},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
    if text.startswith("```"):
        text = "\n".join(line for line in text.splitlines() if not line.startswith("```")).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"模型输出非合法 JSON: {str(exc)[:160]}") from exc


def compile_with_llm(wish: str, base_url: str, model: str,
                     api_key: Optional[str] = None, base_spec: Optional[Spec] = None,
                     record_path: Optional[str] = None) -> Spec:
    key = api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("WISH2BOARD_LLM_KEY")
    if not key:
        raise LLMError("未配置 API Key（OPENAI_API_KEY / WISH2BOARD_LLM_KEY）")
    raw = call_openai_compatible(wish, base_url, model, key)
    # 规则层先解析出完整安全约束与指标，再把模型给出的指标/器件值叠加，最后重算安全约束
    spec = compile_wish(wish, base=base_spec, source=f"llm:{model}")
    for k, v in (raw.get("metrics") or {}).items():
        spec.metrics[k] = v
    for delta in raw.get("bom_deltas") or []:
        for item in spec.bom:
            if item["designator"] == delta.get("designator") and "value" in delta:
                item["value"] = delta["value"]
    spec = compile_wish(wish, base=spec, source=f"llm:{model}")
    if record_path:
        with open(record_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"source": f"llm:{model}", "base_url": base_url, "wish": wish,
                       "model_response": raw, "compiled": spec.to_dict()},
                      f, ensure_ascii=False, indent=2)
    return spec
