"""案例 4：锁定约束守卫，拦截越界改版并保证工程零改动。"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
FIX = os.path.join(ROOT, "fixtures")
WORK = os.path.join(ROOT, "work")
os.makedirs(WORK, exist_ok=True)

from wish2board.ledger import ConstraintLedger
from wish2board.revision import baseline_project, revise
from wish2board.spec import Spec, compile_wish
from wish2board.v3log import write_project

spec = compile_wish("做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电")
ledger = ConstraintLedger.from_spec(spec)
base = baseline_project(os.path.join(FIX, "555_breathing_led_after.epro2"))
src = os.path.join(WORK, "case4_input.epro2")
write_project(base["project"], src)
before_hash = hashlib.sha256(open(src, "rb").read()).hexdigest()

# 构造被篡改的规格：把 CC 下拉改成 0Ω、CE 改接 VCC
tampered = Spec.from_dict(spec.to_dict())
for item in tampered.constraints:
    if item["id"] == "USBC_CC_PULLDOWN":
        item["value"] = 0
    if item["id"] == "TP4056_CE_DOMAIN":
        item["value"] = "VCC"
chk = ledger.check(tampered)
assert not chk["ok"]
assert {v["id"] for v in chk["violations"]} == {"USBC_CC_PULLDOWN", "TP4056_CE_DOMAIN"}

# 防线 1：规则层兜底，compile_wish 会还原被篡改的安全约束
restored = compile_wish("把充电电流改成 500mA", base=tampered)
assert restored.constraint_map()["USBC_CC_PULLDOWN"] == 5100
assert restored.constraint_map()["TP4056_CE_DOMAIN"] == "VBUS"

# 防线 2：对外部传入（未过规则层）的 spec，约束账本直接拦截并零写入
out = os.path.join(WORK, "case4_blocked.epro2")
if os.path.exists(out):
    os.remove(out)
r = revise(base["project"], "把充电电流改成 500mA", spec=tampered,
           ledger=ledger, out_path=out, enforce_rules=False)
assert r["status"] == "BLOCKED"
assert {v["id"] for v in r["ledger_check"]["violations"]} == {
    "USBC_CC_PULLDOWN", "TP4056_CE_DOMAIN"}
assert not os.path.exists(out)
assert hashlib.sha256(open(src, "rb").read()).hexdigest() == before_hash

print(json.dumps({
    "case": "case4_constraint_guard", "ok": True,
    "violations": [v["id"] for v in chk["violations"]],
    "revise_status": r["status"], "input_unchanged": True,
    "no_output_written": True,
}, ensure_ascii=False, indent=2))
