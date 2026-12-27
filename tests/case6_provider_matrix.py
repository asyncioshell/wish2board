"""case6 — 多模型厂商验证矩阵。

赛事要求: 同一作品版本 + 同一组测试样例 → 验证不同厂商 → 可复现运行记录。

用法:
    # 对所有已配置 API Key 的厂商运行
    python tests/case6_provider_matrix.py

    # 只测指定厂商
    WISH2BOARD_PROVIDERS="dsh,workbuddy,openai" python tests/case6_provider_matrix.py

    # 在 CI 中运行 (自动跳过未配置 Key 的厂商)
    WISH2BOARD_PROVIDERS="all" python tests/case6_provider_matrix.py --ci

输出:
    results/provider_matrix.json  — 完整矩阵
    results/{provider}/{n}/      — 每次调用的可复现运行记录
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from datetime import datetime, timezone

# 确保 wish2board 在 sys.path 中
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wish2board.providers import (
    BUILTIN_PROVIDERS,
    compile_with_provider,
    get_provider,
    list_configured_providers,
    list_providers,
)
from wish2board.spec import Spec
from wish2board.llm import LLMError

# ── 测试用例 (同一组 wish 输入) ─────────────────────────────────

TEST_WISHES = [
    {
        "id": "w1",
        "wish": (
            "做一个USB-C供电的555呼吸灯，带TP4056锂电池充电管理，"
            "绿灯(PWM)做呼吸效果，红灯做充电指示，充满后红灯灭绿灯常亮。"
            "VBUS=5V, VCC=3.3V, 呼吸频率约1Hz。"
        ),
        "checks": {
            # 应包含的 functions (至少匹配一条关键词)
            "function_keywords": ["呼吸", "充电"],
            # metrics 应有合理值
            "expected_metrics": ["VBUS", "VCC", "频率"],
        },
    },
    {
        "id": "w2",
        "wish": (
            "做一个ESP32-S3音频播放器，带PCM5102A I2S DAC和MicroSD卡槽，"
            "使用I2C驱动OLED显示屏，Type-C供电带锂电池充电。"
        ),
        "checks": {
            "function_keywords": ["播放", "音频"],
            "expected_metrics": [],
        },
    },
    {
        "id": "w3",
        "wish": (
            "做一个STM32F103C8T6最小系统板，带SWD调试接口、USB转串口(CH340C)、"
            "BOOT0按键和复位按键，3.3V LDO供电。"
        ),
        "checks": {
            "function_keywords": ["调试", "串口"],
            "expected_metrics": [],
        },
    },
]


# ── 单次编译验证 ─────────────────────────────────────────────────

def _has_lcsc_number(value: str) -> bool:
    """检查是否包含虚构的 LCSC 编号 (C开头+数字, 6-8位)。"""
    import re
    return bool(re.search(r'\bC\d{5,8}\b', str(value)))


def verify_spec(spec: Spec, checks: dict, source: str) -> dict:
    """验证编译输出的 Spec 是否满足基本约束。

    返回 {"ok": bool, "issues": [str], "warnings": [str]}
    """
    issues = []
    warnings = []

    d = spec.to_dict()

    # 1. 必须字段
    if not d.get("product"):
        issues.append("缺少 product 字段")
    if not d.get("functions"):
        issues.append("缺少 functions 字段")
    if d.get("metrics") is None:
        issues.append("缺少 metrics 字段")
    if d.get("bom") is None:
        issues.append("缺少 bom 字段")

    # 2. functions 关键词匹配
    keywords = checks.get("function_keywords", [])
    all_funcs = " ".join(d.get("functions") or []).lower()
    for kw in keywords:
        if kw.lower() not in all_funcs:
            warnings.append(f"functions 未覆盖关键词: '{kw}'")

    # 3. 虚构 LCSC 编号检查
    for item in d.get("bom") or []:
        val = item.get("value", "")
        if _has_lcsc_number(val):
            issues.append(
                f"BOM 项 {item.get('designator', '?')} 包含疑似虚构 LCSC 编号: '{val}'"
            )

    # 4. 指标合理性
    metrics = d.get("metrics") or {}
    expected = checks.get("expected_metrics", [])
    for m in expected:
        if m not in metrics and m.upper() not in (k.upper() for k in metrics):
            warnings.append(f"metrics 缺少期望项: '{m}'")

    # 5. bom_deltas 来源检查 (仅 LLM 模式有效)
    _ = source  # reserved for future use

    return {
        "ok": len(issues) == 0,
        "issues": issues,
        "warnings": warnings,
    }


# ── 矩阵运行器 ────────────────────────────────────────────────────

def run_provider_matrix(provider_ids: list[str] | None = None,
                        ci_mode: bool = False) -> dict:
    """对所有已配置 API Key 的厂商运行测试矩阵。

    Args:
        provider_ids: 要测试的厂商 id 列表, None=全部已配置 Key 的厂商
        ci_mode: 在 CI 中运行 (减少输出)

    Returns:
        完整矩阵报告 dict
    """
    results_dir = os.path.join(os.path.dirname(__file__), "..", "results")
    os.makedirs(results_dir, exist_ok=True)

    if provider_ids is None:
        providers = list_configured_providers()
    else:
        providers = []
        for pid in provider_ids:
            try:
                cfg = get_provider(pid)
                if cfg.has_key:
                    providers.append(cfg)
                elif not ci_mode:
                    print(f"  [SKIP] {cfg.name}: 未配置 {cfg.api_key_env}")
            except KeyError as e:
                if not ci_mode:
                    print(f"  [SKIP] {e}")

    if not providers:
        msg = "没有已配置 API Key 的厂商。请设置以下环境变量之一:\n"
        for p in list_providers():
            msg += f"  {p.api_key_env}  ({p.name})\n"
        return {"ok": False, "skipped": True, "status": "skipped",
                "error": msg, "providers": [], "matrix": []}

    if not ci_mode:
        print(f"=== Wish2Board 多模型厂商验证矩阵 ===\n")
        print(f"测试用例: {len(TEST_WISHES)} 条 wish")
        print(f"厂商数量: {len(providers)}")
        print()

    matrix_rows = []
    total_pass = 0
    total_tests = 0

    for provider in providers:
        key = provider.resolve_key()
        if not key:
            continue

        provider_dir = os.path.join(results_dir, provider.id)
        os.makedirs(provider_dir, exist_ok=True)

        if not ci_mode:
            print(f"── {provider.name} ({provider.model}) ──")

        provider_result = {
            "provider_id": provider.id,
            "provider_name": provider.name,
            "model": provider.model,
            "api_type": provider.api_type,
            "base_url": provider.base_url,
            "wishes": [],
        }

        for wi, wish_case in enumerate(TEST_WISHES):
            wish_id = wish_case["id"]
            wish_text = wish_case["wish"]
            run_dir = os.path.join(provider_dir, wish_id)
            os.makedirs(run_dir, exist_ok=True)
            record_path = os.path.join(run_dir, "record.json")

            total_tests += 1
            attempt = {
                "wish_id": wish_id,
                "wish": wish_text,
                "status": "pending",
                "error": None,
                "issues": [],
                "warnings": [],
                "record_path": record_path,
            }

            try:
                spec = compile_with_provider(
                    wish_text,
                    provider.id,
                    record_path=record_path,
                )
                check_result = verify_spec(spec, wish_case["checks"], f"{provider.id}:{provider.model}")
                attempt["status"] = "passed" if check_result["ok"] else "failed"
                attempt["issues"] = check_result["issues"]
                attempt["warnings"] = check_result["warnings"]
                attempt["spec_product"] = spec.product
                attempt["spec_functions"] = spec.functions()
                attempt["spec_metrics"] = spec.metrics
                attempt["bom_count"] = len(spec.bom)

                if check_result["ok"]:
                    total_pass += 1

            except LLMError as e:
                attempt["status"] = "error"
                attempt["error"] = str(e)
            except Exception:
                attempt["status"] = "error"
                attempt["error"] = traceback.format_exc()

            if not ci_mode:
                status_icon = {"passed": "✅", "failed": "❌", "error": "💥"}.get(attempt["status"], "?")
                print(f"  {status_icon} {wish_id}: {attempt['status']}")
                for issue in attempt["issues"]:
                    print(f"     ⚠️  {issue}")
                for warning in attempt["warnings"]:
                    print(f"     ⚡  {warning}")

            provider_result["wishes"].append(attempt)

        matrix_rows.append(provider_result)
        if not ci_mode:
            passed = sum(1 for w in provider_result["wishes"] if w["status"] == "passed")
            print(f"  小计: {passed}/{len(TEST_WISHES)} 通过\n")

    # ── 汇总 ──
    report = {
        "title": "Wish2Board 多模型厂商验证矩阵",
        "version": "0.1.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "test_wishes_count": len(TEST_WISHES),
        "providers_tested": len(providers),
        "total_tests": total_tests,
        "total_pass": total_pass,
        "ok": total_tests > 0 and total_pass == total_tests,
        "providers": matrix_rows,
    }

    report_path = os.path.join(results_dir, "provider_matrix.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    if not ci_mode:
        print(f"═══════════════════════════════════")
        print(f"总计: {total_pass}/{total_tests} 通过 ({len(providers)} 家厂商)")
        print(f"报告: {report_path}")
        print()

    return report


# ── CLI entry ────────────────────────────────────────────────────

def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="多模型厂商验证矩阵")
    ap.add_argument("--ci", action="store_true", help="CI 模式 (只输出关键错误)")
    ap.add_argument("--providers", default=None,
                    help="逗号分隔的厂商 id, 默认所有已配 Key 的厂商")
    args = ap.parse_args()

    provider_ids = None
    if args.providers:
        provider_ids = [p.strip() for p in args.providers.split(",") if p.strip()]

    try:
        report = run_provider_matrix(provider_ids, ci_mode=args.ci)
        # 干净环境 / CI 未配置任何 API Key：如实标记 SKIP 且退出码 0，
        # 与 case2 的 lceda-pro 离线降级保持一致，不把可选矩阵变成强制门禁。
        if report.get("skipped"):
            print("SKIP: 未配置任何模型 API Key，厂商验证矩阵跳过（干净环境预期行为）")
            return 0
        if report.get("ok"):
            return 0
        total = report.get("total_tests", 0)
        passed = report.get("total_pass", 0)
        print(f"\n⚠️  部分测试未通过或矩阵失败: {passed}/{total}", file=sys.stderr)
        if report.get("error"):
            print(report["error"], file=sys.stderr)
        return 1
    except Exception as e:
        print(f"矩阵运行失败: {e}", file=sys.stderr)
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())