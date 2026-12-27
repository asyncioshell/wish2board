"""Wish2Board 命令行入口。

所有子命令输出 UTF-8 JSON，退出码 0 表示通过、1 表示校验未通过/被拦截，便于接入 CI。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict

from .export import export_all
from .ledger import ConstraintLedger
from .llm import compile_with_llm
from .netlist import compare_netlists, extract_pcb, extract_schematic
from .providers import compile_with_provider, list_providers
from .revision import baseline_project, repair, revise
from .rules import normalize_project, run_cli_format, verify_project
from .spec import Spec, compile_wish
from .v3log import load_project, write_project


def _dump(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _compile_spec(args: argparse.Namespace) -> Spec:
    provider = getattr(args, "provider", None)
    if provider:
        return compile_with_provider(
            args.wish,
            provider_id=provider,
            base_url=getattr(args, "llm_base_url", "") or "",
            model=getattr(args, "llm_model", "") or "",
            api_key=getattr(args, "llm_api_key", "") or "",
            record_path=getattr(args, "llm_record", None),
        )
    if getattr(args, "llm_model", None):
        return compile_with_llm(
            args.wish, base_url=args.llm_base_url, model=args.llm_model,
            api_key=args.llm_api_key, record_path=getattr(args, "llm_record", None))
    return compile_wish(args.wish)


def cmd_compile(args: argparse.Namespace) -> int:
    spec = _compile_spec(args)
    _dump(spec.to_dict())
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(spec.to_json() + "\n")
    return 0


def cmd_ledger(args: argparse.Namespace) -> int:
    with open(args.spec, encoding="utf-8") as f:
        spec = Spec.from_dict(json.load(f))
    ledger = ConstraintLedger.from_spec(spec)
    _dump(ledger.to_dict())
    if args.lock_out:
        ledger.save(args.lock_out)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    p = load_project(args.project)
    sch, pcb = extract_schematic(p), extract_pcb(p)
    cmp = compare_netlists(sch, pcb)
    out = {
        "project": os.path.abspath(args.project),
        "documents": len(p.docs),
        "schematic_components": sum(1 for c in sch["components"].values() if c.get("designator")),
        "pcb_components": len(pcb["components"]),
        "pcb_pads": len(pcb["pads"]),
        "pcb_nets": len(pcb["nets"]),
        "tracks": len(pcb["tracks"]),
        "vias": len(pcb["vias"]),
        "pours": len(pcb["pours"]),
        "outline": pcb["outline"],
        "netlist_compare": cmp,
        "bom": [
            {"designator": c["designator"], "value": c["value"],
             "part": (c.get("attrs") or {}).get("Supplier Part")}
            for c in sorted(sch["components"].values(), key=lambda x: str(x.get("designator")))
            if c.get("designator")
        ],
    }
    _dump(out)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as f:
            spec = Spec.from_dict(json.load(f))
    r = verify_project(load_project(args.project), spec, eda_cli=args.eda_cli,
                       include_cli=not args.no_cli)
    _dump(r)
    if args.report:
        with open(args.report, "w", encoding="utf-8", newline="\n") as f:
            json.dump(r, f, ensure_ascii=False, indent=2, default=str)
    return 0 if r["ok"] else 1


def cmd_revise(args: argparse.Namespace) -> int:
    p = load_project(args.project)
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as f:
            spec = Spec.from_dict(json.load(f))
    ledger = ConstraintLedger.load(args.constraints) if args.constraints else (
        ConstraintLedger.from_spec(spec) if spec else None)
    r = revise(p, args.wish, spec=spec, ledger=ledger, eda_cli=args.eda_cli,
               out_path=args.out)
    r.pop("project", None)
    r.pop("spec", None)
    r.pop("ledger", None)
    _dump(r)
    if args.diff:
        with open(args.diff, "w", encoding="utf-8", newline="\n") as f:
            json.dump(r["diff"], f, ensure_ascii=False, indent=2, default=str)
    return 0 if r["status"] == "OK" else 1


def cmd_cli_check(args: argparse.Namespace) -> int:
    r = run_cli_format(load_project(args.project), eda_cli=args.eda_cli)
    _dump(r)
    return 0 if r["ok"] else 1


def cmd_normalize(args: argparse.Namespace) -> int:
    p = load_project(args.project)
    r = normalize_project(p, eda_cli=args.eda_cli)
    if args.out:
        write_project(p, args.out)
        r["out_path"] = args.out
    _dump(r)
    return 0 if r["ok"] is not False else 1


def cmd_repair(args: argparse.Namespace) -> int:
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as f:
            spec = Spec.from_dict(json.load(f))
    p = load_project(args.project)
    r = repair(p, spec=spec, eda_cli=args.eda_cli)
    r.pop("project", None)
    if args.out:
        write_project(p, args.out)
        r["out_path"] = args.out
    _dump(r)
    return 0 if r["status"] == "OK" else 1


def cmd_export(args: argparse.Namespace) -> int:
    spec = None
    if args.spec:
        with open(args.spec, encoding="utf-8") as f:
            spec = Spec.from_dict(json.load(f))
    r = export_all(load_project(args.project), args.out_dir, spec=spec, eda_cli=args.eda_cli)
    _dump(r)
    return 0 if r["ok"] else 1


def cmd_test(args: argparse.Namespace) -> int:
    import io
    import subprocess
    # Force UTF-8 stdout on Windows so Unicode checkmarks / private-use chars print cleanly
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "buffer"):
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tests = sorted(f for f in os.listdir(os.path.join(here, "tests"))
                   if f.startswith("case") and f.endswith(".py"))
    if not tests:
        print("未找到测试案例", file=sys.stderr)
        return 1
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    failed = []
    for t in tests:
        print(f"\n=== {t} ===", flush=True)
        p = subprocess.run([sys.executable, os.path.join(here, "tests", t)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env)
        print((p.stdout or "").strip()[-1200:])
        if p.returncode != 0:
            print((p.stderr or "").strip()[-1200:], file=sys.stderr)
            failed.append(t)
    print(f"\nSUMMARY: {len(tests) - len(failed)}/{len(tests)} passed")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="wish2board", description="许愿式硬件增量改版引擎")
    sub = ap.add_subparsers(dest="command", required=True)

    def add_spec_opts(p: argparse.ArgumentParser) -> None:
        p.add_argument("--provider", default=None,
                       help="模型厂商 id (dsh/workbuddy/openai/claude/gemini/...), "
                            "使用内置注册表")
        p.add_argument("--llm-base-url", default="https://api.openai.com/v1")
        p.add_argument("--llm-model", default=None, help="非空则走 OpenAI 兼容模型适配器")
        p.add_argument("--llm-api-key", default=None)
        p.add_argument("--llm-record", default=None, help="保存模型运行记录 JSON")

    def add_eda_opt(p: argparse.ArgumentParser) -> None:
        p.add_argument("--eda-cli", default=None, help="lceda-pro 可执行文件路径（默认自动探测）")

    p = sub.add_parser("compile", help="一句许愿 → 结构化规格")
    p.add_argument("--wish", required=True)
    p.add_argument("--out")
    add_spec_opts(p)
    p.set_defaults(func=cmd_compile)

    p = sub.add_parser("ledger", help="规格 → 约束账本指纹")
    p.add_argument("--spec", required=True)
    p.add_argument("--lock-out")
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser("inspect", help="解析工程网表与 BOM")
    p.add_argument("--project", required=True)
    p.add_argument("--out")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("verify", help="ERC/DFM/网表/指标/CLI 闭环复验")
    p.add_argument("--project", required=True)
    p.add_argument("--spec")
    p.add_argument("--report")
    p.add_argument("--no-cli", action="store_true")
    add_eda_opt(p)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("revise", help="在原工程上精准增量改版")
    p.add_argument("--project", required=True)
    p.add_argument("--wish", required=True)
    p.add_argument("--spec")
    p.add_argument("--constraints")
    p.add_argument("--out")
    p.add_argument("--diff")
    add_eda_opt(p)
    p.set_defaults(func=cmd_revise)

    p = sub.add_parser("cli-check", help="调用 lceda-pro format validate")
    p.add_argument("--project", required=True)
    add_eda_opt(p)
    p.set_defaults(func=cmd_cli_check)

    p = sub.add_parser("normalize", help="修复 V3 schema 与 PAD_NET 引用")
    p.add_argument("--project", required=True)
    p.add_argument("--out")
    add_eda_opt(p)
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("repair", help="按锁定规格恢复关键约束并复验")
    p.add_argument("--project", required=True)
    p.add_argument("--spec")
    p.add_argument("--out")
    add_eda_opt(p)
    p.set_defaults(func=cmd_repair)

    p = sub.add_parser("export", help="导出 BOM / 网表 / 贴片坐标 / 复验报告")
    p.add_argument("--project", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--spec")
    add_eda_opt(p)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("test", help="运行全部测试案例")
    p.set_defaults(func=cmd_test)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
