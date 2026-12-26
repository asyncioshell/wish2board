"""案例 1：一句许愿 → 结构化规格、约束账本与成本估算。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from wish2board.ledger import ConstraintLedger
from wish2board.spec import Spec, compile_wish

WISH = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电"

spec = compile_wish(WISH)
c = spec.constraint_map()
assert spec.product and len(spec.functions) >= 3
assert c["USBC_CC_PULLDOWN"] == 5100
assert c["TP4056_CE_DOMAIN"] == "VBUS"
assert c["NE555_TIMING_CLOSED"] is True
assert 0 < spec.estimated_cost_cny() < 20
assert "BOM" not in {x["category"] for x in spec.constraints}

ledger = ConstraintLedger.from_spec(spec)
assert len(ledger.fingerprint()) == 64

# 篡改一个安全约束，账本必须拦截
tampered = Spec.from_dict(spec.to_dict())
for item in tampered.constraints:
    if item["id"] == "USBC_CC_PULLDOWN":
        item["value"] = 0
res = ledger.check(tampered)
assert not res["ok"] and any(v["id"] == "USBC_CC_PULLDOWN" for v in res["violations"])

print(json.dumps({
    "case": "case1_wish_to_spec", "ok": True,
    "product": spec.product, "functions": spec.functions,
    "constraints": len(spec.constraints), "bom_items": len(spec.bom),
    "estimated_cost_cny": spec.estimated_cost_cny(),
    "ledger_fingerprint": ledger.fingerprint()[:16],
    "tamper_blocked": True,
}, ensure_ascii=False, indent=2))
