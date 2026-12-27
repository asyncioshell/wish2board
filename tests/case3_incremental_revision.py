"""案例 3：追加需求增量改版，证明最小 diff 与锁定约束保留。"""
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
from wish2board.rules import run_cli_format
from wish2board.spec import compile_wish
from wish2board.v3log import load_project, write_project

WISH0 = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电"
WISH1 = "把充电电流改成 500mA，呼吸周期放慢到 2 秒"

spec = compile_wish(WISH0)
ledger = ConstraintLedger.from_spec(spec)
base = baseline_project(os.path.join(FIX, "555_breathing_led_after.epro2"))
# 无 lceda-pro 的干净环境（如 GitHub Actions）下 normalize_project 返回 ok=None，
# 表示跳过原生 CLI 复验、仍完成 V3 Schema 与 PAD_NET 规范化，属预期离线降级
assert base["normalization"]["ok"] in (True, None)
base_path = os.path.join(WORK, "case3_baseline.epro2")
write_project(base["project"], base_path)

# 捕获未涉及文档的逻辑摘要
def doc_digest(p, key):
    import hashlib
    d = p.by_key(key)
    h = hashlib.sha256()
    for (t, rid), (_, val) in d.records.items():
        h.update(json.dumps([t, rid, val], ensure_ascii=False, sort_keys=True,
                            separators=(",", ":")).encode("utf-8"))
    return h.hexdigest()

untouched = ["PCB/760c89b8e60868d0", "FOOTPRINT/8b16beb9ddd65a14",
             "SYMBOL/28eb9b835ce0969a"]
before_digests = {k: doc_digest(base["project"], k) for k in untouched}

out_path = os.path.join(WORK, "case3_revised.epro2")
r = revise(base["project"], WISH1, spec=spec, ledger=ledger, out_path=out_path)
assert r["status"] == "OK", r["verify_after"]["failing"]
assert len(r["diff"]["changed"]) == 2 and not r["diff"]["added"] and not r["diff"]["removed"]
assert r["verify_after"]["ok"] and r["verify_after"]["summary"]["P0"] == 0
assert abs(r["spec_after"]["metrics"]["charge_current_a"] - 0.5) < 1e-6
assert abs(r["spec_after"]["metrics"]["astable"]["period_s"] - 2.0) < 0.02
assert r["ledger_check"]["ok"]
assert all(v["id"] in ("CHARGE_CURRENT_A", "ASTABLE_PERIOD_S") for v in r["ledger_check"]["changed"])

after_project = load_project(out_path)
for k in untouched:
    assert doc_digest(after_project, k) == before_digests[k], k
cli = run_cli_format(after_project)
assert cli["ok"]

print(json.dumps({
    "case": "case3_incremental_revision", "ok": True,
    "changed_records": len(r["diff"]["changed"]),
    "added": 0, "removed": 0,
    "ops": [{"des": o["designator"], "after": o["after"]} for o in r["ops"]],
    "charge_current_a": r["spec_after"]["metrics"]["charge_current_a"],
    "period_s": r["spec_after"]["metrics"]["astable"]["period_s"],
    "untouched_docs_verified": untouched,
    "ledger_changes": [v["id"] for v in r["ledger_check"]["changed"]],
    "cli": cli["message"], "out": out_path,
}, ensure_ascii=False, indent=2))
