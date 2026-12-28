"""真实执行 Wish2Board 演示命令序列并保存逐字输出（不编造画面）。

输出: work/demo_transcript.json —— 由 build_demo_video.py 渲染成 MP4。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCENES = [
    {
        "id": "compile",
        "chapter": "01 / 许愿编译",
        "title": "一句话许愿 → 规格与约束",
        "narration": "输入一句硬件构想，编译器拆出功能指标、器件选型与成本约束",
        "cmd": ["python", "-m", "wish2board", "compile", "--wish",
                "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电",
                "--out", "work/spec.json"],
        "display": 'python -m wish2board compile --wish "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电" --out work/spec.json',
        "max_lines": 26,
        "hold": 2.6,
    },
    {
        "id": "ledger",
        "chapter": "02 / 约束账本",
        "title": "锁定不可变约束",
        "narration": "生成 SHA-256 约束账本，后续改版只能在此边界内增量变更",
        "cmd": ["python", "-m", "wish2board", "ledger", "--spec", "work/spec.json",
                "--lock-out", "work/constraints.json"],
        "display": "python -m wish2board ledger --spec work/spec.json --lock-out work/constraints.json",
        "max_lines": 24,
        "hold": 2.4,
    },
    {
        "id": "inspect",
        "chapter": "03 / 初版诊断",
        "title": "解析原始工程数据",
        "narration": "直接解析 V3 .epro2 日志，还原原理图与 PCB 的几何网表",
        "cmd": ["python", "-m", "wish2board", "inspect", "--project",
                "fixtures/555_breathing_led_before.epro2", "--out", "work/before_inspect.json"],
        "display": "python -m wish2board inspect --project fixtures/555_breathing_led_before.epro2 --out work/before_inspect.json",
        "max_lines": 24,
        "hold": 2.4,
    },
    {
        "id": "verify_before",
        "chapter": "04 / 问题定位",
        "title": "初版 ERC / DFM 检出 P0",
        "narration": "初版工程检出 9 项 P0：CC 直连地、VBUS 缺下拉、PROG 悬空、焊盘超板框等",
        "cmd": ["python", "-m", "wish2board", "verify", "--project",
                "fixtures/555_breathing_led_before.epro2", "--spec", "work/spec.json",
                "--no-cli", "--report", "work/before_report.json"],
        "display": "python -m wish2board verify --project fixtures/555_breathing_led_before.epro2 --spec work/spec.json --no-cli --report work/before_report.json",
        "max_lines": 28,
        "hold": 3.0,
    },
    {
        "id": "normalize",
        "chapter": "05 / 规范化",
        "title": "补齐 V3 Schema 与字段",
        "narration": "规范化修复 DOCHEAD / ATTR / PREFERENCE 等结构问题，保留工程可编辑性",
        "cmd": ["python", "-m", "wish2board", "normalize", "--project",
                "fixtures/555_breathing_led_after.epro2", "--out", "work/baseline.epro2"],
        "display": "python -m wish2board normalize --project fixtures/555_breathing_led_after.epro2 --out work/baseline.epro2",
        "max_lines": 22,
        "hold": 2.4,
    },
    {
        "id": "verify_after",
        "chapter": "06 / 闭环复验",
        "title": "P0 归零 · 网表 0 差异",
        "narration": "复验 ERC / DFM / 网表一致性：P0 归零、77 引脚 0 差异；2 项 P1 如实保留",
        "cmd": ["python", "-m", "wish2board", "verify", "--project", "work/baseline.epro2",
                "--spec", "work/spec.json", "--report", "work/baseline_report.json"],
        "display": "python -m wish2board verify --project work/baseline.epro2 --spec work/spec.json --report work/baseline_report.json",
        "max_lines": 28,
        "hold": 3.0,
    },
    {
        "id": "cli_check",
        "chapter": "07 / 原生 CLI",
        "title": "嘉立创 EDA 原生格式校验",
        "narration": "调用本机 lceda-pro format validate：error=0，仅 3 条非致命 warning",
        "cmd": ["python", "-m", "wish2board", "cli-check", "--project", "work/baseline.epro2"],
        "display": "python -m wish2board cli-check --project work/baseline.epro2",
        "max_lines": 18,
        "hold": 2.8,
    },
    {
        "id": "export",
        "chapter": "08 / 制造导出",
        "title": "BOM · 网表 · 贴片坐标",
        "narration": "导出可交付的 BOM、网表、CPL 与 verify_report",
        "cmd": ["python", "-m", "wish2board", "export", "--project", "work/baseline.epro2",
                "--spec", "work/spec.json", "--out-dir", "work/manufacturing"],
        "display": "python -m wish2board export --project work/baseline.epro2 --spec work/spec.json --out-dir work/manufacturing",
        "max_lines": 22,
        "hold": 2.6,
    },
    {
        "id": "case3",
        "chapter": "09 / 增量改版",
        "title": "追加需求：500 mA + 2 秒",
        "narration": "在原工程上追加两项需求，只改 R7 / R2 两条 ATTR，锁定约束不动",
        "cmd": ["python", "tests/case3_incremental_revision.py"],
        "display": "python tests/case3_incremental_revision.py",
        "max_lines": 28,
        "hold": 3.0,
    },
    {
        "id": "case4",
        "chapter": "10 / 约束守卫",
        "title": "越界诉求零写入",
        "narration": "触碰锁定约束时显式 BLOCKED，原工程零写入",
        "cmd": ["python", "tests/case4_constraint_guard.py"],
        "display": "python tests/case4_constraint_guard.py",
        "max_lines": 22,
        "hold": 2.6,
    },
    {
        "id": "case5",
        "chapter": "11 / 故障与修复",
        "title": "注入 0Ω 故障 → 自动修复",
        "narration": "注入违规阻值后检出 P0，repair 修复后归零",
        "cmd": ["python", "tests/case5_violation_and_repair.py"],
        "display": "python tests/case5_violation_and_repair.py",
        "max_lines": 26,
        "hold": 2.8,
    },
    {
        "id": "suite",
        "chapter": "12 / 自动化验收",
        "title": "全量测试与 CI 同口径",
        "narration": "一键运行全部可复现案例，与 GitHub Actions 同口径",
        "cmd": ["python", "-m", "wish2board", "test"],
        "display": "python -m wish2board test",
        "max_lines": 30,
        "hold": 3.2,
    },
]


def main() -> int:
    env = os.environ.copy()
    env["WISH2BOARD_NO_EDA_CLI"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    # 离线演示口径：不依赖任何厂商 API Key，case6 如实 SKIP
    for k in list(env):
        if k.endswith("_API_KEY"):
            env.pop(k, None)

    transcript = {"cwd": str(ROOT), "scenes": []}
    for s in SCENES:
        t0 = time.monotonic()
        # 原生 CLI 场景需要真实探测 lceda-pro，不能设离线降级开关
        scene_env = env.copy()
        if s["id"] == "cli_check":
            scene_env.pop("WISH2BOARD_NO_EDA_CLI", None)
        p = subprocess.run(s["cmd"], cwd=str(ROOT), env=scene_env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=180)
        elapsed = round(time.monotonic() - t0, 2)
        raw = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
        lines = [ln.rstrip() for ln in raw.splitlines()]
        item = dict(s)
        item.pop("cmd")
        item["exit_code"] = p.returncode
        item["elapsed"] = elapsed
        item["output"] = lines
        transcript["scenes"].append(item)
        print(f"[{s['id']}] exit={p.returncode} lines={len(lines)} {elapsed}s", flush=True)

    out = ROOT / "work" / "demo_transcript.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"WROTE {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
