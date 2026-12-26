"""从 V3 工程记录还原原理图网表、PCB 网表与几何对象。

坐标单位为 mil/100（1 单位 = 0.0254 mm，即 1/1000 inch）。
"""

from __future__ import annotations

import collections
import json
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .v3log import Doc, Project

UNIT_MM = 0.0254


class UF:
    def __init__(self) -> None:
        self.p: Dict[Any, Any] = {}

    def find(self, x: Any) -> Any:
        if x not in self.p:
            self.p[x] = x
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: Any, b: Any) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def kxy(x: float, y: float) -> Tuple[float, float]:
    return (round(float(x), 3), round(float(y), 3))


def point_on_segment(pt: Tuple[float, float], seg: Tuple[float, float, float, float], tol: float = 0.35) -> bool:
    x, y = pt
    x1, y1, x2, y2 = seg
    if abs(x1 - x2) < 1e-6:
        return abs(x - x1) <= tol and min(y1, y2) - tol <= y <= max(y1, y2) + tol
    if abs(y1 - y2) < 1e-6:
        return abs(y - y1) <= tol and min(x1, x2) - tol <= x <= max(x1, x2) + tol
    dx, dy = x2 - x1, y2 - y1
    t = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)
    if not (-tol <= t <= 1 + tol):
        return False
    return abs((x - x1) * dy - (y - y1) * dx) / math.hypot(dx, dy) <= tol


def seg_distance(a: Tuple[float, float], b: Tuple[float, float],
                 c: Tuple[float, float], d: Tuple[float, float]) -> float:
    """两线段最小距离（用于 DFM 走线间距校验）。"""
    def ps(p: Tuple[float, float], u: Tuple[float, float], v: Tuple[float, float]) -> float:
        ux, uy = u[0] - p[0], u[1] - p[1]
        vx, vy = v[0] - u[0], v[1] - u[1]
        L2 = vx * vx + vy * vy
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, (ux * vx + uy * vy) / L2))
        return math.hypot(ux + t * vx, uy + t * vy)

    if _segments_intersect(a, b, c, d):
        return 0.0
    return min(ps(a, c, d), ps(b, c, d), ps(c, a, b), ps(d, a, b))


def _ccw(a, b, c):
    return (c[1] - a[1]) * (b[0] - a[0]) > (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(a, b, c, d):
    return _ccw(a, c, d) != _ccw(b, c, d) and _ccw(a, b, c) != _ccw(a, b, d)


def derive_value(attrs: Dict[str, Any], device_meta: Optional[Dict[str, Any]] = None) -> str:
    """尽力从 ATTR.Value / 器件规格描述 / 型号标题推导元件值。"""
    v = attrs.get("Value")
    if v is not None and str(v).strip():
        return str(v).strip()
    meta = device_meta or {}
    da = meta.get("attributes") or {}
    desc = str(da.get("LCSC Part Name") or "")
    title = str(meta.get("title") or "")
    # 电阻：5.1kΩ / 1.2K
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kKMm])?\s*(?:Ω|ohm)", desc, re.I)
    if m:
        suf = m.group(2) or ""
        return f"{m.group(1)}{suf.upper() if suf == 'K' else suf}Ω"
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kKMm])\s*(?:5%|1%|Ω|R)", title)
    if m:
        return f"{m.group(1)}{m.group(2).upper()}Ω"
    # 电容：10uF / 100nF
    m = re.search(r"(\d+(?:\.\d+)?)\s*(uF|µF|nF|pF)", desc, re.I)
    if m:
        return f"{m.group(1)}{m.group(2).replace('µ', 'u')}"
    # MLCC 三位数编码：104K=100nF, 106M=10uF, 103K=10nF
    m = re.search(r"(\d{3})[KZM]", title)
    if m:
        digits = m.group(1)
        val = int(digits[:2]) * (10 ** int(digits[2]))
        return f"{val / 1e9:g}nF" if val < 1e6 else f"{val / 1e6:g}uF"
    return str(attrs.get("Name") or "")


def pin_info(project: Project, symbol_id: str) -> List[Dict[str, Any]]:
    doc = project.by_key(f"SYMBOL/{symbol_id}")
    if doc is None:
        return []
    a = doc.attrs_by_parent()
    out = []
    for (t, rid), (_, v) in doc.records.items():
        if t != "PIN":
            continue
        pa = a.get(rid, {})
        out.append({"x": v.get("x", 0), "y": v.get("y", 0), "length": v.get("length"),
                    "rotation": v.get("rotation"), "number": str(pa.get("Pin Number", "")),
                    "name": pa.get("Pin Name", ""), "id": rid})
    return out


def extract_schematic(project: Project) -> Dict[str, Any]:
    """几何连通性还原原理图网表。"""
    sch = project.primary("SCH_PAGE")
    if sch is None:
        return {"components": {}, "pins": {}, "netlist": {}, "nets": {}, "wires": []}
    dev_meta = {k[1]: (v.get("META", "META") or {})
                for k, v in project.docs.items() if k[0] == "DEVICE"}
    attrs = sch.attrs_by_parent()
    comps: Dict[str, Dict[str, Any]] = {}
    for rid, v in sch.find("COMPONENT"):
        a = attrs.get(rid, {})
        dev = a.get("Device")
        comps[rid] = {"id": rid, "x": v.get("x", 0), "y": v.get("y", 0),
                      "rotation": v.get("rotation", 0), "isMirror": v.get("isMirror"),
                      "designator": a.get("Designator"),
                      "value": derive_value(a, dev_meta.get(str(dev))),
                      "symbol": a.get("Symbol"), "device": dev,
                      "footprint": a.get("Footprint"), "attrs": a}

    lines: Dict[str, List[Tuple[float, float, float, float]]] = collections.defaultdict(list)
    net_names: Dict[str, str] = {}
    for (t, rid), (_, v) in sch.records.items():
        if t == "LINE":
            gid = str(v.get("lineGroup", ""))
            lines[gid].append((float(v["startX"]), float(v["startY"]), float(v["endX"]), float(v["endY"])))
        elif t == "ATTR" and v.get("key") == "NET":
            net_names[str(v.get("parentId", ""))] = str(v.get("value", ""))

    pins_abs = []
    for c in comps.values():
        if not c["designator"]:
            continue
        for p in pin_info(project, str(c["symbol"] or "")):
            pt = kxy(c["x"] + p["x"], c["y"] + p["y"])
            pins_abs.append((pt, c, p))

    all_segs = [(gid, seg) for gid, segs in lines.items() for seg in segs]
    endpts: Set[Tuple[float, float]] = set()
    for _, seg in all_segs:
        endpts.add(kxy(seg[0], seg[1]))
        endpts.add(kxy(seg[2], seg[3]))

    uf = UF()
    for pt, _, _ in pins_abs:
        uf.find(pt)
    for pt in endpts:
        uf.find(pt)
    for _, seg in all_segs:
        a, b = kxy(seg[0], seg[1]), kxy(seg[2], seg[3])
        uf.union(a, b)
        for ep in endpts:
            if point_on_segment(ep, seg):
                uf.union(a, ep)
        for pt, _, _ in pins_abs:
            if point_on_segment(pt, seg):
                uf.union(a, pt)

    label_pts: Dict[str, Set[Tuple[float, float]]] = collections.defaultdict(set)
    for (t, _), (_, v) in sch.records.items():
        if t == "ATTR" and v.get("key") == "NET":
            gid = str(v.get("parentId", ""))
            lx, ly = float(v.get("x", 0)), float(v.get("y", 0))
            eps = set()
            for seg in lines.get(gid, []):
                eps.add(kxy(seg[0], seg[1]))
                eps.add(kxy(seg[2], seg[3]))
            best = min(eps, key=lambda q: (q[0] - lx) ** 2 + (q[1] - ly) ** 2) if eps else kxy(lx, ly)
            label_pts[str(v["value"])].add(best)

    root_names: Dict[Any, Set[str]] = collections.defaultdict(set)
    for name, pts in label_pts.items():
        for pt in pts:
            root_names[uf.find(pt)].add(name)

    netlist: Dict[str, str] = {}
    pin_map: Dict[str, Dict[str, Any]] = {}
    nets: Dict[str, List[str]] = collections.defaultdict(list)
    for pt, c, p in pins_abs:
        key = f"{c['designator']}.{p['number']}"
        root = uf.find(pt)
        names = sorted(root_names.get(root, set()))
        if names:
            net = names[0]
        else:
            members = [q[1]["designator"] + "." + q[2]["number"] for q in pins_abs if uf.find(q[0]) == root]
            net = "" if len(members) <= 1 else "$AUTO_" + str(abs(hash(root)) % 100000)
        netlist[key] = net
        nets[net].append(key)
        pin_map[key] = {"designator": c["designator"], "pin": p["number"], "name": p["name"],
                        "point": list(pt), "x": c["x"] + p["x"], "y": c["y"] + p["y"],
                        "component": c["id"], "symbol": c["symbol"], "value": c["value"]}

    return {"components": comps, "pins": pin_map, "netlist": netlist,
            "nets": dict(nets), "wires": all_segs, "line_groups": dict(lines),
            "net_names": net_names, "dev_meta": dev_meta, "doc": sch}


def extract_pcb(project: Project) -> Dict[str, Any]:
    pcb = project.primary("PCB")
    fps = {k[1]: v for k, v in project.docs.items() if k[0] == "FOOTPRINT"}
    devs = {k[1]: (v.get("META", "META") or {}).get("title", "")
            for k, v in project.docs.items() if k[0] == "DEVICE"}
    if pcb is None:
        return {}
    attrs = pcb.attrs_by_parent()
    padnets: Dict[Tuple[str, Any], str] = {}
    for rid, v in pcb.find("PAD_NET"):
        try:
            arr = json.loads(rid) if rid.startswith("[") else None
        except Exception:
            arr = None
        # 常见两种形态：id 为 JSON 数组 [type, compId, padNum, ...]，或字符串 "cmp|pad"
        if isinstance(arr, list) and len(arr) >= 3:
            padnets[(str(arr[1]), arr[2])] = str(v.get("padNet", ""))
        elif "|" in rid:
            parts = rid.split("|")
            padnets[(parts[0], parts[1])] = str(v.get("padNet", ""))
        elif isinstance(v, dict) and "pad" in v:
            padnets[(str(v.get("component", "")), v.get("pad"))] = str(v.get("padNet", ""))

    comps: Dict[str, Dict[str, Any]] = {}
    for cid, v in pcb.find("COMPONENT"):
        a = attrs.get(cid, {})
        comps[cid] = {"id": cid, "x": v.get("x", 0), "y": v.get("y", 0),
                      "angle": v.get("angle", 0), "layer": v.get("layerId"),
                      "designator": a.get("Designator"), "footprint": a.get("Footprint"),
                      "device": a.get("Device"), "title": devs.get(a.get("Device"), ""),
                      "attrs": a}

    pads: List[Dict[str, Any]] = []
    for c in comps.values():
        fr = fps.get(str(c["footprint"]))
        if fr is None:
            continue
        for (t, _), (_, v) in fr.records.items():
            if t != "PAD":
                continue
            num = v.get("num")
            dp = v.get("defaultPad", {}) or {}
            w, h = dp.get("width", 0) or 0, dp.get("height", 0) or 0
            rel = v.get("relativeAngle", 0) or 0
            if rel % 180 == 90:
                w, h = h, w
            cx = c["x"] + v.get("centerX", 0)
            cy = c["y"] + v.get("centerY", 0)
            key = f"{c['designator']}.{num}"
            pads.append({"key": key, "des": c["designator"], "num": num, "cx": cx, "cy": cy,
                         "w": w, "h": h, "layer": v.get("layerId"),
                         "net": padnets.get((c["id"], num), ""),
                         "through": str(v.get("padType", "")).lower().find("thru") >= 0 or v.get("hole") is not None,
                         "shape": dp.get("padType"), "hole": v.get("hole"),
                         "part": c["title"], "footprint": c["footprint"]})

    tracks, vias, pours = [], [], []
    for (t, _), (_, v) in pcb.records.items():
        if t == "LINE" and all(k in v for k in ("startX", "startY", "endX", "endY")):
            tracks.append({"net": str(v.get("netName", "")), "layer": v.get("layerId"),
                           "width": v.get("width", 0),
                           "a": (v["startX"], v["startY"]), "b": (v["endX"], v["endY"])})
        elif t == "VIA":
            vias.append({"net": str(v.get("netName", "")), "x": v.get("centerX", 0),
                         "y": v.get("centerY", 0), "diameter": v.get("diameter", 0)})
        elif t in ("POUR", "FILL", "ZONE"):
            pours.append({"type": t, "net": str(v.get("netName", ""))})

    outline = _board_outline(pcb)
    nets: Dict[str, List[str]] = collections.defaultdict(list)
    netlist: Dict[str, str] = {}
    for p in pads:
        netlist[p["key"]] = p["net"]
        if p["net"]:
            nets[p["net"]].append(p["key"])

    return {"components": comps, "pads": pads, "netlist": netlist, "nets": dict(nets),
            "padnets": padnets, "tracks": tracks, "vias": vias, "pours": pours,
            "outline": outline, "doc": pcb}


def _board_outline(pcb: Doc) -> Optional[Dict[str, float]]:
    """解析矩形板框（POLY path 或 BOARDSHAPE 线段），返回 xmin/xmax/ymin/ymax（设计单位）。"""
    for (t, _), (_, v) in pcb.records.items():
        if t == "POLY" and isinstance(v, dict) and isinstance(v.get("path"), list):
            nums = [float(x) for x in v["path"] if isinstance(x, (int, float))]
            if len(nums) >= 8:
                xs, ys = nums[0::2], nums[1::2]
                return {"xmin": min(xs), "xmax": max(xs), "ymin": min(ys), "ymax": max(ys),
                        "source": "POLY"}
    # 退化：从所有 LINE 的包围盒推断
    segs = [(v["startX"], v["startY"], v["endX"], v["endY"])
            for _, v in pcb.find("LINE")
            if all(k in v for k in ("startX", "startY", "endX", "endY"))]
    if segs:
        xs = [c for s in segs for c in (s[0], s[2])]
        ys = [c for s in segs for c in (s[1], s[3])]
        return {"xmin": min(xs), "xmax": max(xs), "ymin": min(ys), "ymax": max(ys),
                "source": "LINE_BBOX"}
    return None


def compare_netlists(sch: Dict[str, Any], pcb: Dict[str, Any]) -> Dict[str, Any]:
    a = sch.get("netlist", {})
    b = pcb.get("netlist", {})
    keys = sorted(set(a) | set(b))
    diffs = [{"pin": k, "sch": a.get(k, "<missing>"), "pcb": b.get(k, "<missing>")}
             for k in keys if a.get(k, "") != b.get(k, "")]
    return {"total_pins": len(keys), "diffs": diffs, "ok": not diffs}
