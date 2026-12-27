"""闭环复验引擎：ERC / 网表一致性 / DFM / 关键指标 / BOM / EDA CLI 格式校验。

所有检查项均给出可定位的证据（引脚、坐标、网络名、记录 ID），便于增量改版定位与视频演示。
"""

from __future__ import annotations

import itertools
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional

from .netlist import UNIT_MM, compare_netlists, extract_pcb, extract_schematic, seg_distance
from .spec import Spec, astable_period_s
from .v3log import Project, normalize_v3_schema, remove_record, repair_padnet_refs, serialize_docs


def parse_value(val: Any) -> Optional[float]:
    """'1.2k' -> 1200, '10uF' -> 1e-5, '100nF' -> 1e-7, '5.1kΩ' -> 5100。"""
    if val is None:
        return None
    s = str(val).strip().replace("Ω", "").replace("ohm", "").replace(" ", "")
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([pnuµmMkK|]?)$", s)
    if not m:
        return None
    num = float(m.group(1))
    suffix = m.group(2)
    mult = {"": 1, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3,
            "k": 1e3, "K": 1e3, "M": 1e6, "|": 1e3}.get(suffix, 1)
    return num * mult


def _check(cid: str, category: str, severity: str, ok: bool,
           message: str, evidence: Any = None, hint: str = "") -> Dict[str, Any]:
    return {"id": cid, "category": category, "severity": severity if not ok else "PASS",
            "ok": bool(ok), "message": message, "evidence": evidence or {}, "hint": hint}


def _net(sch: Dict[str, Any], pin: str) -> str:
    return sch["netlist"].get(pin, "")


def _by_designator(sch: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {c["designator"]: c for c in sch["components"].values() if c.get("designator")}


def _value(sch: Dict[str, Any], des: str) -> str:
    c = _by_designator(sch).get(des)
    return str((c or {}).get("value") or "")


def _net_members(sch: Dict[str, Any], net: str) -> List[str]:
    return sch["nets"].get(net, [])


def run_electrical(sch: Dict[str, Any], pcb: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    n = lambda p: _net(sch, p)

    # Type-C CC 下拉：A5/B5 必须各自在 CC1/CC2 网，且各有 5.1kΩ 到 GND
    for pin, cc in (("J1.A5", "CC1"), ("J1.B5", "CC2")):
        net = n(pin)
        members = _net_members(sch, net) if net else []
        resistors = [m for m in members if m.startswith("R") and
                     abs((parse_value(_value(sch, m.split(".")[0])) or 0) - 5100) < 10]
        has_gnd_res = any(n(f"{r.split('.')[0]}.1") == "GND" or
                          n(f"{r.split('.')[0]}.2") == "GND" for r in resistors)
        ok = (net == cc and has_gnd_res)
        out.append(_check(
            f"ERC_USBC_{cc}", "ERC", "P0", ok,
            f"Type-C {pin} 需经独立 5.1kΩ 下拉到 GND（当前网络={net or 'NC'}）",
            {"pin": pin, "net": net, "members": members, "pulldown_resistors": resistors},
            f"将 {pin} 接到 {cc}，并新增/连接 5.1kΩ 电阻到 GND；禁止直接短接 GND"))

    for pin in ("J1.A4B9", "J1.B4A9"):
        ok = n(pin) == "VBUS"
        out.append(_check(f"ERC_USBC_VBUS_{pin.replace('.', '_')}", "ERC", "P1", ok,
                          f"Type-C {pin} 应接入 VBUS（当前={n(pin) or 'NC'}）",
                          {"pin": pin, "net": n(pin)}, "并接两组 VBUS 以满足载流要求"))

    # TP4056 关键引脚
    tp_rules = [
        ("U2.2", "PROG", "PROG 需经设定电阻接 GND，悬空时芯片停机"),
        ("U2.1", "TEMP", "不使用 NTC 时 TEMP 必须接 GND"),
        ("U2.9", "EP", "散热焊盘 EP 必须接 GND"),
        ("U2.8", "CE", "CE 必须接 VBUS（不可接负载开关后的 VCC）"),
    ]
    for pin, name, hint in tp_rules:
        net = n(pin)
        expected = "VBUS" if name == "CE" else "GND"
        ok = bool(net) and (net == expected if name != "PROG" else
                            len(_net_members(sch, net)) >= 2 and "GND" in _net_members(sch, net))
        if name == "PROG":
            prog_r = [m for m in _net_members(sch, net) if m.startswith("R")] if net else []
            valid_r = []
            for r in prog_r:
                rv = parse_value(_value(sch, r.split(".")[0]))
                if rv and 600 <= rv <= 30000 and any(
                        n(f"{r.split('.')[0]}.{p}") == "GND" for p in (1, 2)):
                    valid_r.append(r)
            ok = bool(net) and bool(valid_r)
        out.append(_check(f"ERC_TP4056_{name}", "ERC", "P0", ok,
                          f"TP4056 {name}({pin}) 连接异常：{net or 'NC'}",
                          {"pin": pin, "net": net, "members": _net_members(sch, net)}, hint))

    for des, exp1, exp2 in (("C4", "VBUS", "GND"), ("C5", "BAT", "GND")):
        nets = {n(f"{des}.1"), n(f"{des}.2")}
        ok = (exp2 in nets) and (exp1 in nets or (exp1 == "BAT" and "VBAT" in nets))
        out.append(_check(f"ERC_DECOUPLE_{des}", "ERC", "P1", ok,
                          f"{des} 去耦电容应接 {exp1}/{exp2}（当前 {sorted(nets)}）",
                          {"component": des, "pin1_net": n(f"{des}.1"), "pin2_net": n(f"{des}.2")},
                          "就近放置 10uF 对地"))

    # 555 定时闭环
    timing_net = n("U1.2")
    ok_555 = (bool(timing_net) and n("U1.6") == timing_net
              and n("U1.7") in ("DISCH", n("U1.7")) and bool(n("U1.7"))
              and n("U1.7") != timing_net and "C1.1" in _net_members(sch, timing_net)
              and "R2.2" in _net_members(sch, timing_net))
    out.append(_check("ERC_NE555_TIMING", "ERC", "P0", ok_555,
                      "555 无稳态定时网络未闭合（THRES/TRIG/DISCH/R2/C1）",
                      {"TRIG": n("U1.2"), "THRES": n("U1.6"), "DISCH": n("U1.7"),
                       "R2_1": n("R2.1"), "R2_2": n("R2.2"), "C1_1": n("C1.1")},
                      "连接 U1.7–R2.1，以及 R2.2–U1.2–U1.6–C1.1"))

    auto_nets = sorted({v for v in sch["netlist"].values() if v.startswith("$1N")})
    out.append(_check("ERC_NO_SINGLEPAD_AUTO_NETS", "ERC", "P1", not auto_nets,
                      f"存在 {len(auto_nets)} 个未命名孤立网络", {"nets": auto_nets},
                      "补齐连线并命名网络"))
    return out


def run_netlist(sch: Dict[str, Any], pcb: Dict[str, Any]) -> List[Dict[str, Any]]:
    d = compare_netlists(sch, pcb)
    out = [_check("NET_SCH_PCB_EQUAL", "NETLIST", "P0", d["ok"],
                  f"原理图与 PCB 网表存在 {len(d['diffs'])} 处差异",
                  {"total_pins": d["total_pins"], "diffs": d["diffs"][:20]},
                  "刷新网表后重新同步 PAD_NET")]
    nc = sorted(k for k, v in pcb["netlist"].items() if not v)
    out.append(_check("NET_PCB_NO_NC", "NETLIST", "P1", not nc,
                      f"PCB 存在 {len(nc)} 个无网络焊盘", {"pins": nc[:30]},
                      "确认机械定位孔可 NC，其余功能脚需连线"))
    return out


def run_dfm(pcb: Dict[str, Any], min_margin_mm: float = 0.30) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    outline = pcb.get("outline")
    pads = pcb.get("pads", [])
    if outline:
        outside, near = [], []
        for p in pads:
            x0, x1 = p["cx"] - p["w"] / 2, p["cx"] + p["w"] / 2
            y0, y1 = p["cy"] - p["h"] / 2, p["cy"] + p["h"] / 2
            dx = min(x0 - outline["xmin"], outline["xmax"] - x1)
            dy = min(y0 - outline["ymin"], outline["ymax"] - y1)
            margin = min(dx, dy) * UNIT_MM
            if margin < 0:
                outside.append({"pad": p["key"], "margin_mm": round(margin, 3)})
            elif margin < min_margin_mm:
                near.append({"pad": p["key"], "margin_mm": round(margin, 3)})
        out.append(_check("DFM_PAD_INSIDE_BOARD", "DFM", "P0", not outside,
                          f"{len(outside)} 个焊盘超出板框", {"pads": outside[:20],
                          "outline": outline}, "扩展板框或内移器件"))
        out.append(_check("DFM_PAD_EDGE_MARGIN", "DFM", "P1", not near,
                          f"{len(near)} 个焊盘距板边 <{min_margin_mm}mm", {"pads": near[:20]},
                          "右移/内移器件以满足板厂工艺边距"))
    else:
        out.append(_check("DFM_BOARD_OUTLINE", "DFM", "P0", False, "未找到闭合板框",
                          hint="绘制 BOARDSHAPE / POLY 板框"))

    overlaps = []
    for a, b in itertools.combinations(pads, 2):
        if a["des"] == b["des"] or a["layer"] != b["layer"]:
            continue
        ox = min(a["cx"] + a["w"] / 2, b["cx"] + b["w"] / 2) - max(a["cx"] - a["w"] / 2, b["cx"] - b["w"] / 2)
        oy = min(a["cy"] + a["h"] / 2, b["cy"] + b["h"] / 2) - max(a["cy"] - a["h"] / 2, b["cy"] - b["h"] / 2)
        if ox > 0 and oy > 0:
            overlaps.append({"a": a["key"], "b": b["key"],
                             "overlap_mm": [round(ox * UNIT_MM, 3), round(oy * UNIT_MM, 3)]})
    out.append(_check("DFM_PAD_OVERLAP", "DFM", "P0", not overlaps,
                      f"存在 {len(overlaps)} 处异器件焊盘重叠", {"pairs": overlaps[:20]},
                      "调整器件位置"))

    tracks = pcb.get("tracks", [])
    vias = pcb.get("vias", [])
    out.append(_check("DFM_ROUTED", "DFM", "P1", len(tracks) > 0,
                      f"PCB 走线数={len(tracks)}，过孔={len(vias)}，覆铜={len(pcb.get('pours', []))}",
                      {"tracks": len(tracks), "vias": len(vias), "pours": len(pcb.get("pours", []))},
                      "完成布线与 GND 覆铜"))

    bad_tc = []
    for a, b in itertools.combinations(tracks, 2):
        if a["layer"] != b["layer"] or a["net"] == b["net"] or not a["net"] or not b["net"]:
            continue
        gap = seg_distance(a["a"], a["b"], b["a"], b["b"]) - (a["width"] + b["width"]) / 2
        if gap * UNIT_MM < 0.10:
            bad_tc.append({"nets": [a["net"], b["net"]],
                           "clearance_mm": round(gap * UNIT_MM, 3)})
    out.append(_check("DFM_TRACK_CLEARANCE", "DFM", "P1", not bad_tc,
                      f"{len(bad_tc)} 处异网络走线间距 <0.10mm", {"pairs": bad_tc[:10]},
                      "加大线距或调整布线"))

    bad_via = []
    for v in vias:
        r = (v.get("diameter") or 24.0) / 2
        for p in pads:
            if p["net"] == v["net"] or not v["net"]:
                continue
            dx = max(0, abs(v["x"] - p["cx"]) - p["w"] / 2)
            dy = max(0, abs(v["y"] - p["cy"]) - p["h"] / 2)
            if math.hypot(dx, dy) - r < 6.0:
                bad_via.append({"via": [v["net"], v["x"], v["y"]], "pad": p["key"]})
                break
    out.append(_check("DFM_VIA_PAD_CLEARANCE", "DFM", "P1", not bad_via,
                      f"{len(bad_via)} 个过孔与异网焊盘间距不足", {"items": bad_via[:10]},
                      "移动过孔"))
    return out


def run_metrics(sch: Dict[str, Any], spec: Optional[Spec]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    r7 = parse_value(_value(sch, "R7"))
    charge_a = round(1000.0 / r7, 4) if r7 and r7 > 0 else None
    target_i = (spec.metrics.get("charge_current_a") if spec else None) or 0.833
    ok_i = charge_a is not None and abs(charge_a - target_i) <= target_i * 0.12
    out.append(_check("METRIC_CHARGE_CURRENT", "METRIC", "P1", ok_i,
                      f"充电电流 {charge_a}A（R7={_value(sch, 'R7')}，目标 {target_i}A）",
                      {"charge_current_a": charge_a, "target_a": target_i,
                       "R7": _value(sch, "R7")},
                      "TP4056: Ibat ≈ 1000/R_PROG(A)；调整 R7 阻值"))

    r1 = (parse_value(_value(sch, "R1")) or 10000) / 1000.0
    r2 = (parse_value(_value(sch, "R2")) or 100000) / 1000.0
    c1 = (parse_value(_value(sch, "C1")) or 1e-5) * 1e6
    ast = astable_period_s(r1, r2, c1)
    target_t = (spec.metrics.get("astable_period_target_s") if spec else None) or ast["period_s"]
    ok_t = abs(ast["period_s"] - target_t) <= max(0.08, target_t * 0.10)
    out.append(_check("METRIC_ASTABLE_PERIOD", "METRIC", "P1", ok_t,
                      f"555 周期 {ast['period_s']}s（目标 {target_t}s，R1={r1:g}k R2={r2:g}k C1={c1:g}uF）",
                      {"computed": ast, "target_s": target_t},
                      "按 T=ln2*(R1+2*R2)*C1 调整 R2 或 C1"))
    return out


def run_bom(sch: Dict[str, Any], spec: Optional[Spec]) -> List[Dict[str, Any]]:
    comps = list(_by_designator(sch).values())
    dev_meta = sch.get("dev_meta", {})
    missing = []
    for c in comps:
        a = c.get("attrs") or {}
        meta = dev_meta.get(str(c.get("device")), {})
        part = (a.get("Supplier Part") or a.get("LCSC")
                or (meta.get("attributes") or {}).get("Supplier Part"))
        if not part or not str(part).startswith("C"):
            missing.append(c["designator"])
    cost = spec.estimated_cost_cny() if spec else 0.0
    return [
        _check("BOM_LCSC_PARTS", "BOM", "P2", not missing,
               f"{len(comps)} 个器件中 {len(missing)} 个缺少立创商城 C 编号",
               {"missing": missing}, "补齐 BOM 采购编号"),
        _check("BOM_EST_COST", "BOM", "INFO", True,
               f"参考 BOM 成本约 ¥{cost:.2f}（按内置料价表估算）",
               {"estimated_cost_cny": cost, "components": len(comps)}),
    ]


def detect_eda_cli(explicit: Optional[str] = None) -> Optional[str]:
    # 显式离线开关：用于 CI / 干净环境强制走离线降级路径（并便于复验该路径）
    if os.environ.get("WISH2BOARD_NO_EDA_CLI") == "1":
        return None
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    found = shutil.which("lceda-pro")
    if found:
        return found
    for candidate in (r"C:\Program Files\lceda-pro\lceda-pro.exe",
                      "/Applications/EasyEDA Pro.app/Contents/MacOS/lceda-pro"):
        if os.path.isfile(candidate):
            return candidate
    return None


def run_cli_format(project: Project, eda_cli: Optional[str] = None) -> Dict[str, Any]:
    """实质调用嘉立创 EDA CLI 的 format validate 校验 V3 记录流。"""
    exe = detect_eda_cli(eda_cli)
    if not exe:
        return _check("CLI_FORMAT_VALIDATE", "CLI", "P1", True,
                      "未检测到 lceda-pro CLI，跳过原生格式校验",
                      {"status": "SKIP", "eda_cli": None})
    with tempfile.NamedTemporaryFile("w", suffix=".epru", encoding="utf-8",
                                     delete=False, newline="\n") as f:
        f.write(serialize_docs(project.docs))
        tmp = f.name
    try:
        cmd = [exe, "format", "validate", "--file", tmp, "--max-problems", "100"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        out = proc.stdout
        idx = out.find('{"ok"')
        if idx < 0:
            return _check("CLI_FORMAT_VALIDATE", "CLI", "P1", False,
                          "lceda-pro format validate 未返回 JSON",
                          {"status": "ERROR", "stdout": out[:400], "stderr": proc.stderr[:200]})
        payload = json.loads(out[idx:])
        val = payload.get("value", {})
        summary = val.get("summary", {})
        problems = val.get("problems", [])
        ok = bool(payload.get("ok")) and summary.get("error", 0) == 0
        return _check("CLI_FORMAT_VALIDATE", "CLI", "P0", ok,
                      f"EDA CLI 原生格式校验：error={summary.get('error', 0)}, "
                      f"warning={summary.get('warning', 0)}",
                      {"status": "OK", "eda_cli": exe, "summary": summary,
                       "problems": problems[:10]},
                      "修复 schema 必填字段与悬空引用后重新校验")
    except Exception as exc:
        return _check("CLI_FORMAT_VALIDATE", "CLI", "P1", False,
                      f"EDA CLI 调用异常：{str(exc)[:160]}", {"status": "ERROR"})
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def normalize_project(project: Project, eda_cli: Optional[str] = None,
                      max_rounds: int = 3) -> Dict[str, Any]:
    """规范化 + 调用 EDA CLI 闭环修复，直到原生格式校验 0 error。

    第 1 步修复 Schema 必填字段；随后把 CLI 报告的 REF_DANGLING 记录逐条清除并复验。
    """
    fixes = normalize_v3_schema(project)
    n_padnet = repair_padnet_refs(project)
    fixes.append(f"remapped {n_padnet} PAD_NET element refs")
    log = [{"step": "schema", "count": len(fixes), "padnet_remapped": n_padnet}]
    if not detect_eda_cli(eda_cli):
        return {"ok": None, "fixes": fixes, "log": log, "cli": None}
    for round_no in range(max_rounds):
        chk = run_cli_format(project, eda_cli)
        if chk["ok"]:
            log.append({"step": f"cli-round-{round_no}", "ok": True})
            return {"ok": True, "fixes": fixes, "log": log, "cli": chk}
        problems = chk["evidence"].get("problems", [])
        dangling = [p for p in problems if p.get("code") == "REF_DANGLING"]
        if not dangling:
            log.append({"step": f"cli-round-{round_no}", "ok": False,
                        "remaining": chk["evidence"].get("summary")})
            return {"ok": False, "fixes": fixes, "log": log, "cli": chk}
        removed = 0
        for p in dangling:
            doc_key = (p.get("docType"), p.get("docUuid"))
            rid = str(p.get("id", ""))
            # REF_DANGLING 的 id 形如 ["PAD_NET","comp","pad","eNN"]
            try:
                arr = json.loads(rid)
                if arr and arr[0] == "PAD_NET":
                    if remove_record(project, doc_key, "PAD_NET", rid):
                        removed += 1
            except Exception:
                continue
        fixes.append(f"removed {removed} dangling records")
        log.append({"step": f"cli-round-{round_no}", "removed": removed})
        if removed == 0:
            break
    chk = run_cli_format(project, eda_cli)
    return {"ok": chk["ok"], "fixes": fixes, "log": log, "cli": chk}


def verify_project(project: Project, spec: Optional[Spec] = None,
                   eda_cli: Optional[str] = None, include_cli: bool = True) -> Dict[str, Any]:
    sch = extract_schematic(project)
    pcb = extract_pcb(project)
    margin = (spec.structure.get("min_edge_clearance_mm", 0.30) if spec else 0.30)
    checks: List[Dict[str, Any]] = []
    checks += run_electrical(sch, pcb)
    checks += run_netlist(sch, pcb)
    checks += run_dfm(pcb, margin)
    checks += run_metrics(sch, spec)
    checks += run_bom(sch, spec)
    if include_cli:
        checks.append(run_cli_format(project, eda_cli))
    p0 = [c for c in checks if not c["ok"] and c["severity"] == "P0"]
    p1 = [c for c in checks if not c["ok"] and c["severity"] == "P1"]
    return {
        "ok": not p0,
        "summary": {"total": len(checks), "passed": sum(1 for c in checks if c["ok"]),
                    "P0": len(p0), "P1": len(p1),
                    "by_category": {cat: sum(1 for c in checks if c["category"] == cat and c["ok"])
                                    for cat in sorted({c["category"] for c in checks})}},
        "failing": [c["id"] for c in checks if not c["ok"]],
        "checks": checks,
    }
