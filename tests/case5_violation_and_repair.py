"""案例 5：注入电气异常 → 检出 → 按锁定规格修复 → 闭环复验归零。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FIX = os.path.join(ROOT, "fixtures")
WORK = os.path.join(ROOT, "work")
os.makedirs(WORK, exist_ok=True)

from wish2board.revision import baseline_project, repair
from wish2board.rules import run_cli_format, verify_project
from wish2board.spec import compile_wish
from wish2board.v3log import set_attr_value, write_project

spec = compile_wish("做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电")
base = baseline_project(os.path.join(FIX, "555_breathing_led_after.epro2"))
p = base["project"]
clean = verify_project(p, spec)
assert clean["ok"] and clean["summary"]["P0"] == 0

# 注入：CC 下拉电阻改为 0Ω（等效短接）、PROG 电阻改为 0Ω（过流风险）
set_attr_value(p, "SCH_PAGE", "R8", "Value", "0Ω")
set_attr_value(p, "SCH_PAGE", "R9", "Value", "0Ω")
set_attr_value(p, "SCH_PAGE", "R7", "Value", "0Ω")
faulty = verify_project(p, spec)
assert not faulty["ok"]
assert {"ERC_USBC_CC1", "ERC_USBC_CC2", "ERC_TP4056_PROG"} <= set(faulty["failing"])

out = os.path.join(WORK, "case5_repaired.epro2")
r = repair(p, spec=spec)
assert r["status"] == "OK", r["verify_after"]["failing"]
assert r["verify_after"]["summary"]["P0"] == 0
assert r["normalization"]["ok"] in (True, None)  # 无 EDA CLI 时离线降级
write_project(p, out)
cli = run_cli_format(r["project"])
assert cli["ok"]

print(json.dumps({
    "case": "case5_violation_and_repair", "ok": True,
    "injected_failures": [c for c in faulty["failing"] if c.startswith("ERC_")],
    "repair_ops": len(r["ops"]),
    "after_P0": r["verify_after"]["summary"]["P0"],
    "cli": cli["message"], "out": out,
}, ensure_ascii=False, indent=2))
