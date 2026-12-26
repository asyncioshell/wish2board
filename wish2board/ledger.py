"""约束账本：为已锁定设计约束生成指纹，并在增量改版时阻止静默回退。"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List

from .spec import Spec


@dataclass
class ConstraintLedger:
    constraints: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    spec_fingerprint: str = ""

    @classmethod
    def from_spec(cls, spec: Spec) -> "ConstraintLedger":
        cs = {c["id"]: dict(c) for c in spec.constraints if c.get("locked", True)}
        return cls(constraints=cs, spec_fingerprint=cls.fingerprint_of(cs))

    @staticmethod
    def fingerprint_of(constraints: Dict[str, Dict[str, Any]]) -> str:
        canonical = json.dumps(constraints, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def fingerprint(self) -> str:
        return self.fingerprint_of(self.constraints)

    def to_dict(self) -> Dict[str, Any]:
        return {"constraints": self.constraints, "fingerprint": self.fingerprint(),
                "spec_fingerprint": self.spec_fingerprint}

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ConstraintLedger":
        cs = d.get("constraints", {})
        return cls(constraints=cs, spec_fingerprint=d.get("spec_fingerprint", ""))

    @classmethod
    def load(cls, path: str) -> "ConstraintLedger":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    def save(self, path: str) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.to_json() + "\n")
        return path

    def check(self, spec: Spec) -> Dict[str, Any]:
        """核对新规格是否保留全部锁定约束；安全类硬约束不可变更，指标类允许受控更新。"""
        immutable = {"USBC_CC_PULLDOWN", "USBC_VBUS_BOTH_GROUPS", "TP4056_PROG_NET",
                     "TP4056_TEMP_GND", "TP4056_EP_GND", "TP4056_CE_DOMAIN",
                     "DECOUPLING_VBUS_BAT", "NE555_TIMING_CLOSED",
                     "SCH_PCB_NETLIST_EQUAL", "PAD_EDGE_CLEARANCE_MM", "ERC_P0_ZERO"}
        new_map = spec.constraint_map()
        violations: List[Dict[str, Any]] = []
        changed: List[Dict[str, Any]] = []
        for cid, c in self.constraints.items():
            old_val = c.get("value")
            new_val = new_map.get(cid, "<removed>")
            if new_val != old_val:
                changed.append({"id": cid, "before": old_val, "after": new_val,
                                "immutable": cid in immutable})
                if cid in immutable or c.get("category") == "safety":
                    violations.append({"id": cid, "before": old_val, "after": new_val,
                                       "reason": f"锁定约束 {cid} 不可变更：{c.get('reason', '')}"})
        return {"ok": not violations, "violations": violations,
                "changed": changed, "fingerprint_before": self.fingerprint(),
                "fingerprint_after": self.fingerprint_of(
                    {c["id"]: dict(c) for c in spec.constraints if c.get("locked", True)})}

    def merge(self, spec: Spec) -> "ConstraintLedger":
        """将受控更新后的规格重新固化为新账本（硬约束保持不变）。"""
        cs = {c["id"]: dict(c) for c in spec.constraints if c.get("locked", True)}
        for cid, old in self.constraints.items():
            if cid in ("USBC_CC_PULLDOWN", "USBC_VBUS_BOTH_GROUPS", "TP4056_PROG_NET",
                       "TP4056_TEMP_GND", "TP4056_EP_GND", "TP4056_CE_DOMAIN",
                       "DECOUPLING_VBUS_BAT", "NE555_TIMING_CLOSED",
                       "SCH_PCB_NETLIST_EQUAL", "PAD_EDGE_CLEARANCE_MM", "ERC_P0_ZERO"):
                cs[cid] = dict(old)
        return ConstraintLedger(constraints=cs, spec_fingerprint=self.spec_fingerprint)
