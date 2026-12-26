"""制造配套数据导出：BOM CSV、网表 CSV、贴片坐标 CPL CSV 与复验报告。

Gerber / 钻孔 / 拼板等光绘文件由嘉立创 EDA 客户端原生导出；本模块导出可直接核对与
导入的表格化制造数据，便于 CI 校验与 BOM 成本复核。
"""

from __future__ import annotations

import csv
import json
import os
from typing import Any, Dict, List

from .netlist import UNIT_MM, extract_pcb, extract_schematic
from .rules import verify_project
from .spec import PRICE_TABLE, Spec
from .v3log import Project


def _write_csv(path: str, header: List[str], rows: List[List[Any]]) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def export_bom_csv(sch: Dict[str, Any], spec: Spec, path: str) -> str:
    by_des = {c["designator"]: c for c in sch["components"].values() if c.get("designator")}
    spec_bom = {b["designator"]: b for b in spec.bom}
    rows = []
    for des in sorted(by_des):
        c = by_des[des]
        a = c.get("attrs") or {}
        da = (sch.get("dev_meta", {}).get(str(c.get("device")), {}).get("attributes") or {})
        part = a.get("Supplier Part") or da.get("Supplier Part") or ""
        price = PRICE_TABLE.get(str(part), "")
        rows.append([des, c["value"], part, 1, spec_bom.get(des, {}).get("function", ""), price])
    return _write_csv(path, ["Designator", "Value", "LCSC Part", "Qty", "Function", "RefPriceCNY"], rows)


def export_netlist_csv(sch: Dict[str, Any], pcb: Dict[str, Any], path: str) -> str:
    keys = sorted(set(sch["netlist"]) | set(pcb["netlist"]))
    rows = [[k, sch["netlist"].get(k, ""), pcb["netlist"].get(k, "")]
            for k in keys]
    return _write_csv(path, ["Pin", "SCH_Net", "PCB_Net"], rows)


def export_cpl_csv(pcb: Dict[str, Any], path: str) -> str:
    """贴片坐标表（原点/旋转按工程坐标换算为 mm；插件孔位同样列出便于核对）。"""
    rows = []
    for cid, c in sorted(pcb["components"].items(), key=lambda kv: str(kv[1].get("designator"))):
        des = c.get("designator")
        if not des:
            continue
        pads = [p for p in pcb["pads"] if p["des"] == des]
        if not pads:
            continue
        cx = (min(p["cx"] for p in pads) + max(p["cx"] for p in pads)) / 2
        cy = (min(p["cy"] for p in pads) + max(p["cy"] for p in pads)) / 2
        smd = all(not p["through"] for p in pads)
        rows.append([des, round((cx - pcb["outline"]["xmin"]) * UNIT_MM, 3) if pcb.get("outline") else round(cx * UNIT_MM, 3),
                     round((pcb["outline"]["ymax"] - cy) * UNIT_MM, 3) if pcb.get("outline") else round(cy * UNIT_MM, 3),
                     "TOP" if (c.get("layer") or 1) == 1 else "BOTTOM",
                     c.get("angle", 0), "SMD" if smd else "TH"])
    return _write_csv(path, ["Designator", "X_mm", "Y_mm", "Layer", "Rotation", "Type"], rows)


def export_all(project: Project, out_dir: str, spec: Spec | None = None,
               eda_cli: str | None = None) -> Dict[str, Any]:
    sch = extract_schematic(project)
    pcb = extract_pcb(project)
    spec = spec or Spec(wish="", product="")
    os.makedirs(out_dir, exist_ok=True)
    files = {
        "bom_csv": export_bom_csv(sch, spec, os.path.join(out_dir, "BOM.csv")),
        "netlist_csv": export_netlist_csv(sch, pcb, os.path.join(out_dir, "netlist.csv")),
        "cpl_csv": export_cpl_csv(pcb, os.path.join(out_dir, "CPL.csv")),
    }
    report = verify_project(project, spec, eda_cli=eda_cli)
    with open(os.path.join(out_dir, "verify_report.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    files["verify_report"] = os.path.join(out_dir, "verify_report.json")
    return {"ok": report["ok"], "files": files, "summary": report["summary"]}
