"""增量改版引擎：在原工程上执行最小属性/网络修改，锁定约束守卫 + 闭环复验。

设计原则：
- 不重建工程、不重排布局、不触碰走线与过孔；
- 所有操作以「约束账本」为前置闸门，任何触碰锁定安全约束的请求直接 BLOCKED；
- 改版前后各跑一次完整复验，输出逻辑记录级最小 diff 与受影响指标对照。
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from .ledger import ConstraintLedger
from .rules import normalize_project, verify_project
from .spec import Spec, compile_wish
from .v3log import Project, diff_projects, load_project, set_attr_value, write_project


def _fmt_resistor(ohm: float) -> str:
    if ohm >= 1000:
        s = f"{ohm / 1000:g}"
        return s + "kΩ"
    return f"{ohm:g}Ω"


def _target_values(spec: Spec) -> Dict[str, str]:
    out: Dict[str, str] = {}
    rprog = spec.metrics.get("prog_resistor_ohm")
    if rprog:
        out["R7"] = _fmt_resistor(float(rprog))
    r2 = spec.metrics.get("R2_kohm")
    if r2:
        out["R2"] = f"{float(r2):g}kΩ"
    # 安全约束要求的固定值（用于 repair）
    out.setdefault("R8", "5.1kΩ")
    out.setdefault("R9", "5.1kΩ")
    return out


def apply_value_plan(project: Project, values: Dict[str, str]) -> List[Dict[str, Any]]:
    """仅修改指定位号的 Value 属性（SCH_PAGE + PCB），返回操作清单。"""
    ops: List[Dict[str, Any]] = []
    for des, val in values.items():
        ops.extend(set_attr_value(project, "SCH_PAGE", des, "Value", val, scope="ALL"))
    return ops


def revise(project: Project, wish: str, spec: Optional[Spec] = None,
           ledger: Optional[ConstraintLedger] = None,
           eda_cli: Optional[str] = None,
           out_path: Optional[str] = None,
           enforce_rules: bool = True) -> Dict[str, Any]:
    """对原工程做增量改版；返回完整可审计结果。

    enforce_rules=True 时由规则层兜底恢复安全约束；False 用于校验外部（如模型）传入的
    未经规则层过滤的 spec，此时约束账本负责拦截任何越界改动。
    """
    before = copy.deepcopy(project)
    spec = spec or compile_wish("做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电")
    new_spec = compile_wish(wish, base=spec) if enforce_rules else Spec.from_dict(spec.to_dict())
    check = ledger.check(new_spec) if ledger else {"ok": True, "violations": [], "changed": []}
    if not check["ok"]:
        return {"status": "BLOCKED", "reason": "触碰已锁定设计约束", "ledger_check": check,
                "diff": {"added": [], "removed": [], "changed": []}, "ops": [],
                "verify_before": None, "verify_after": None, "project": project}

    verify_before = verify_project(before, spec, eda_cli=eda_cli)
    # 只改受本次诉求影响的阻值属性
    new_vals = _target_values(new_spec)
    old_vals = _target_values(spec)
    changed_vals = {k: v for k, v in new_vals.items() if old_vals.get(k) != v}
    ops = apply_value_plan(project, changed_vals) if changed_vals else []
    if not ops:
        # 诉求未匹配到任何可操作的器件/参数 → 显式拒绝，避免静默成功误导用户
        return {"status": "UNSUPPORTED",
                "reason": "当前诉求未匹配到任何可增量改版的器件参数（支持：充电电流 → R7，呼吸周期 → R2）",
                "wish": wish, "ops": [], "diff": {"added": [], "removed": [], "changed": []},
                "spec_before": spec.to_dict(), "spec_after": new_spec.to_dict(),
                "ledger_check": check, "ledger_fingerprint_before": ledger.fingerprint() if ledger else "",
                "project": project}
    verify_after = verify_project(project, new_spec, eda_cli=eda_cli)
    d = diff_projects(before, project)
    result = {
        "status": "OK" if verify_after["ok"] else "FAILED_VERIFY",
        "wish": wish,
        "ops": ops,
        "diff": d,
        "spec_before": spec.to_dict(),
        "spec_after": new_spec.to_dict(),
        "ledger_check": check,
        "ledger_fingerprint_before": ledger.fingerprint() if ledger else "",
        "ledger_fingerprint_after": (ledger.merge(new_spec).fingerprint() if ledger else ""),
        "verify_before": verify_before,
        "verify_after": verify_after,
        "project": project,
        "spec": new_spec,
        "ledger": ledger.merge(new_spec) if ledger else ConstraintLedger.from_spec(new_spec),
        "bom_action_required": [
            {"designator": k, "new_value": v,
             "note": "阻值/容值已更新，采购前需在立创商城按新值重新匹配 C 编号并替换 DEVICE 库引用"}
            for k, v in changed_vals.items()
        ],
    }
    if out_path:
        write_project(project, out_path)
        result["out_path"] = out_path
    return result


def repair(project: Project, spec: Optional[Spec] = None,
           eda_cli: Optional[str] = None, normalize: bool = True) -> Dict[str, Any]:
    """异常闭环：按锁定规格恢复关键器件值 + 规范化 V3 字段/PAD_NET 引用 + 复验。"""
    before = copy.deepcopy(project)
    spec = spec or compile_wish("做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电")
    verify_before = verify_project(before, spec, eda_cli=eda_cli)
    ops = apply_value_plan(project, _target_values(spec))
    norm = normalize_project(project, eda_cli=eda_cli) if normalize else None
    verify_after = verify_project(project, spec, eda_cli=eda_cli)
    return {
        "status": "OK" if verify_after["ok"] else "FAILED_VERIFY",
        "ops": ops,
        "normalization": norm,
        "diff": diff_projects(before, project),
        "verify_before": verify_before,
        "verify_after": verify_after,
        "project": project,
    }


def baseline_project(path: str, eda_cli: Optional[str] = None) -> Dict[str, Any]:
    """从真实工程加载并规范化到可用于增量改版的洁净基线。"""
    p = load_project(path)
    norm = normalize_project(p, eda_cli=eda_cli)
    return {"project": p, "normalization": norm}
