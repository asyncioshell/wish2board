"""许愿 → 结构化规格编译器（确定性规则引擎）。

把一句中文产品构想拆解为：功能模块、可量化指标、锁定约束、BOM 与参考成本、结构约束。
可插拔 LLM 适配器（llm.py）产出同一 Spec schema，但安全约束始终由规则层兜底合并。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


# TP4056 参考料价（仅作估算，实际以立创商城当日报价为准）
PRICE_TABLE = {
    "C269736": 0.09,    # 5.1k 0805
    "C25804": 0.05,     # 1.2k / 2k 0805
    "C2971462": 0.42,   # TP4056-42-ESOP8
    "C53084450": 0.06,  # 100nF 0805
    "C14663": 0.13,     # 10uF 0805
    "C90946": 0.03,     # NE555 / ICM7555
    "C269735": 0.09,    # 10k 0805
    "C25804_100k": 0.05,
}

DEFAULT_BOM = [
    {"designator": "U1", "value": "NE555", "part": "C90946", "qty": 1, "function": "无稳态振荡"},
    {"designator": "U2", "value": "TP4056", "part": "C2971462", "qty": 1, "function": "锂电线性充电"},
    {"designator": "J1", "value": "USB Type-C 16P", "part": "C165872", "qty": 1, "function": "供电与充电接口"},
    {"designator": "J2", "value": "电池座 PH2.0", "part": "C124378", "qty": 1, "function": "锂电池连接"},
    {"designator": "R7", "value": "1.2k", "part": "C25804", "qty": 1, "function": "PROG 充电电流设定"},
    {"designator": "R8", "value": "5.1k", "part": "C269736", "qty": 1, "function": "CC1 下拉"},
    {"designator": "R9", "value": "5.1k", "part": "C269736", "qty": 1, "function": "CC2 下拉"},
    {"designator": "R1", "value": "10k", "part": "C25804", "qty": 1, "function": "555 定时"},
    {"designator": "R2", "value": "100k", "part": "C25804", "qty": 1, "function": "555 定时"},
    {"designator": "C1", "value": "10uF", "part": "C14663", "qty": 1, "function": "555 定时电容"},
    {"designator": "C4", "value": "10uF", "part": "C14663", "qty": 1, "function": "VBUS 去耦"},
    {"designator": "C5", "value": "10uF", "part": "C14663", "qty": 1, "function": "BAT 去耦"},
    {"designator": "C3", "value": "100nF", "part": "C53084450", "qty": 1, "function": "VCC 去耦"},
    {"designator": "R5", "value": "1k", "part": "C25804", "qty": 1, "function": "充电红灯限流"},
    {"designator": "R6", "value": "1k", "part": "C25804", "qty": 1, "function": "充满绿灯限流"},
]


@dataclass
class Spec:
    wish: str
    product: str
    source: str = "rule"
    functions: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)
    constraints: List[Dict[str, Any]] = field(default_factory=list)
    bom: List[Dict[str, Any]] = field(default_factory=list)
    structure: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Spec":
        return cls(
            wish=d.get("wish", ""),
            product=d.get("product", ""),
            source=d.get("source", "rule"),
            functions=list(d.get("functions", [])),
            metrics=dict(d.get("metrics", {})),
            constraints=list(d.get("constraints", [])),
            bom=list(d.get("bom", [])),
            structure=dict(d.get("structure", {})),
        )

    def constraint_map(self) -> Dict[str, Any]:
        return {c["id"]: c.get("value") for c in self.constraints}

    def estimated_cost_cny(self) -> float:
        return round(sum(PRICE_TABLE.get(item.get("part", ""), 0.0) * item.get("qty", 1)
                         for item in self.bom), 3)


def _constraint(cid: str, value: Any, reason: str, category: str = "electrical") -> Dict[str, Any]:
    return {"id": cid, "value": value, "reason": reason, "category": category, "locked": True}


def astable_period_s(r1: float, r2: float, c1_uf: float) -> Dict[str, float]:
    """555 无稳态：tH=ln2*(R1+R2)*C, tL=ln2*R2*C。"""
    ln2 = 0.6931471805599453
    th = ln2 * (r1 + r2) * 1e3 * c1_uf * 1e-6
    tl = ln2 * r2 * 1e3 * c1_uf * 1e-6
    return {"t_high_s": round(th, 4), "t_low_s": round(tl, 4), "period_s": round(th + tl, 4),
            "freq_hz": round(1.0 / (th + tl), 4)}


def compile_wish(wish: str, base: Optional[Spec] = None, source: str = "rule") -> Spec:
    """从一句中文构想编译规格；若提供 base，则在原规格上做增量更新。"""
    if base is not None:
        spec = Spec.from_dict(base.to_dict())
        spec.wish = wish
        spec.source = source
    else:
        spec = Spec(wish=wish, product="锂电池供电 555 呼吸灯板", source=source,
                    functions=["USB Type-C 充电", "锂电池充放电接口", "555 呼吸灯"],
                    metrics={}, constraints=[], bom=[d.copy() for d in DEFAULT_BOM],
                    structure={"layers": 2, "min_board_mm": [78.74, 67.31],
                               "process": "SMD", "min_edge_clearance_mm": 0.30})

    cmap = spec.constraint_map()
    w = wish or ""

    # --- 充电电流与 PROG 电阻 ---
    m_cur = re.search(r"(\d+(?:\.\d+)?)\s*(mA|ma|毫安|A|安)", w)
    if m_cur and ("充" in w or "电流" in w or "PROG" in w):
        val = float(m_cur.group(1))
        amps = val / 1000.0 if m_cur.group(2).lower() in ("ma", "毫安") else val
        if 0.05 <= amps <= 1.5:
            spec.metrics["charge_current_a"] = round(amps, 3)
            spec.metrics["prog_resistor_ohm"] = round(1000.0 / amps, 1)
            for item in spec.bom:
                if item["designator"] == "R7":
                    item["value"] = f"{spec.metrics['prog_resistor_ohm'] / 1000:.2f}k".replace(".00k", "k")

    # --- 呼吸周期与 R2/C1 ---
    m_period = re.search(r"(?:周期|呼吸一次|放慢到|每隔|改为|改成)(?:放慢到|放快到|改到|改为|改成|调到|设为|约|到|为)?\s*(\d+(?:\.\d+)?)\s*(s|秒|ms)", w)
    if m_period:
        period = float(m_period.group(1)) / (1000.0 if m_period.group(2) == "ms" else 1.0)
        if 0.2 <= period <= 20.0:
            r1 = 10.0  # kOhm
            c1 = 10.0  # uF
            # T = ln2*(R1+2*R2)*C1  =>  R2 = (T/(ln2*C1) - R1)/2   (kOhm)
            r2 = (period / (0.6931471805599453 * c1 * 1e-3) - r1) / 2.0
            if 1.0 <= r2 <= 500.0:
                spec.metrics["astable_period_target_s"] = period
                spec.metrics["R1_kohm"] = r1
                spec.metrics["R2_kohm"] = round(r2, 1)
                spec.metrics["C1_uF"] = c1
                spec.metrics["astable"] = astable_period_s(r1, r2, c1)
                for item in spec.bom:
                    if item["designator"] == "R2":
                        item["value"] = f"{r2:.1f}k"

    # --- 基础锁定约束（规则层兜底，任何许愿都不可移除）---
    mandatory = [
        _constraint("USBC_CC_PULLDOWN", 5100, "Type-C sink 必须 CC1/CC2 各经 5.1kΩ 独立下拉到 GND，否则 C-to-C 充电器不输出 VBUS"),
        _constraint("USBC_VBUS_BOTH_GROUPS", True, "Type-C 两组 VBUS(A4B9/A9B4) 需并接 VBUS，保证电流能力"),
        _constraint("TP4056_PROG_NET", "R7", "PROG 必须经设定电阻接 GND；悬空时芯片处于停机模式"),
        _constraint("TP4056_TEMP_GND", True, "不使用 NTC 温度检测时 TEMP 直接接 GND"),
        _constraint("TP4056_EP_GND", True, "ESOP8 散热焊盘 EP 必须接 GND 并铺铜散热"),
        _constraint("TP4056_CE_DOMAIN", "VBUS", "CE 需接 VBUS，不能接在负载开关之后，否则断电时无法充电"),
        _constraint("DECOUPLING_VBUS_BAT", 10.0, "VBUS 与 BAT 均需就近 10uF 对地电容", "structure"),
        _constraint("NE555_TIMING_CLOSED", True, "THRES/TRIG/DISCH 与 R1/R2/C1 必须闭合才能振荡"),
        _constraint("SCH_PCB_NETLIST_EQUAL", True, "原理图与 PCB 网表必须 0 差异", "verification"),
        _constraint("PAD_EDGE_CLEARANCE_MM", 0.30, "焊盘距板边 ≥0.30mm", "structure"),
        _constraint("ERC_P0_ZERO", 0, "交付前允许 P0 电气/可制造性违规数为 0", "verification"),
    ]
    for c in mandatory:
        if c["id"] not in cmap:
            spec.constraints.append(c)
        elif c["id"] in ("USBC_CC_PULLDOWN", "TP4056_CE_DOMAIN", "ERC_P0_ZERO"):
            # 安全类约束即使 base 存在也强制保持原锁定值
            for existing in spec.constraints:
                if existing["id"] == c["id"]:
                    existing["value"] = c["value"]
                    existing["locked"] = True

    # 指标类锁定约束（随许愿更新）
    metric_constraints = [
        ("CHARGE_CURRENT_A", spec.metrics.get("charge_current_a", 0.833), "充电电流由 TP4056 PROG 电阻设定"),
        ("ASTABLE_PERIOD_S", spec.metrics.get("astable_period_target_s", 1.45), "555 呼吸周期目标"),
    ]
    for cid, val, reason in metric_constraints:
        found = False
        for existing in spec.constraints:
            if existing["id"] == cid:
                existing["value"] = val
                found = True
                break
        if not found:
            spec.constraints.append(_constraint(cid, val, reason, "metric"))

    spec.metrics.setdefault("charge_current_a", 0.833)
    spec.metrics.setdefault("prog_resistor_ohm", 1200.0)
    spec.metrics.setdefault("astable_period_target_s", 1.45)
    spec.metrics.setdefault("estimated_bom_cost_cny", spec.estimated_cost_cny())
    spec.metrics["estimated_bom_cost_cny"] = spec.estimated_cost_cny()
    return spec
