"""嘉立创 EDA V3 工程日志（.epru / .epro2 内记录流）解析与序列化。

V3 设计文件是 append-only 的 `outer||inner|` 记录流，多个 DOCHEAD 段落顺序拼接：
    {"type":"...","ticket":N,"id":"..."}||{...}|
ticket 递增表示较新的写入；inner 为空表示删除。
本模块负责解析为「按文档聚合的最新记录视图」，并提供确定性序列化与最小逻辑 diff。
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple


@dataclass
class Doc:
    doc_type: str
    uuid: str
    head: Dict[str, Any]
    records: "collections.OrderedDict[Tuple[str, str], Tuple[int, Any]]" = field(
        default_factory=collections.OrderedDict
    )
    deleted: set = field(default_factory=set)

    @property
    def key(self) -> Tuple[str, str]:
        return (self.doc_type, self.uuid)

    def get(self, rec_type: str, rid: str) -> Optional[Any]:
        item = self.records.get((rec_type, str(rid)))
        return item[1] if item else None

    def find(self, rec_type: str) -> List[Tuple[str, Any]]:
        return [(rid, val) for (t, rid), (_, val) in self.records.items() if t == rec_type]

    def attrs_by_parent(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = collections.defaultdict(dict)
        for (t, _), (_, v) in self.records.items():
            if t == "ATTR" and isinstance(v, dict):
                out[str(v.get("parentId", ""))][str(v.get("key", ""))] = v.get("value")
        return out


@dataclass
class Project:
    path: str
    docs: "collections.OrderedDict[Tuple[str, str], Doc]"
    archive_entries: List[Tuple[str, bytes]] = field(default_factory=list)

    def by_key(self, key: str) -> Optional[Doc]:
        if "/" in key:
            dt, uuid = key.split("/", 1)
            return self.docs.get((dt, uuid))
        matches = [d for (dt, _), d in self.docs.items() if dt == key]
        return matches[0] if matches else None

    def primary(self, doc_type: str) -> Optional[Doc]:
        """同一工程可能含空的 Board1/Schematic1/PCB1，取记录最多的活跃文档。"""
        candidates = [d for (dt, _), d in self.docs.items() if dt == doc_type]
        if not candidates:
            return None
        return max(candidates, key=lambda d: len(d.records))

    def max_ticket(self) -> int:
        mx = 0
        for d in self.docs.values():
            mx = max(mx, int(d.head.get("ticket", 0) or 0))
            for _, (t, _) in d.records.items():
                mx = max(mx, int(t or 0))
        return mx

    def logical_digest(self) -> str:
        """全部已解析逻辑记录的稳定摘要（不含 ticket，便于证明增量改版未触碰其余记录）。"""
        h = hashlib.sha256()
        for (dt, du), d in self.docs.items():
            h.update(f"{dt}/{du}\n".encode("utf-8"))
            for (t, rid), (_, val) in d.records.items():
                line = json.dumps([t, rid, val], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                h.update(line.encode("utf-8"))
                h.update(b"\n")
        return h.hexdigest()


def parse_epru_text(text: str) -> "collections.OrderedDict[Tuple[str, str], Doc]":
    docs: "collections.OrderedDict[Tuple[str, str], Doc]" = collections.OrderedDict()
    cur: Optional[Doc] = None
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if not line:
            continue
        if "||" not in line:
            raise ValueError(f"非法 V3 记录行（缺少 || 分隔）: {line[:120]}")
        outer_s, inner_s = line.split("||", 1)
        outer = json.loads(outer_s.rstrip("|"))
        inner = json.loads(inner_s.rstrip("|")) if inner_s.rstrip("|") else ""
        if outer.get("type") == "DOCHEAD":
            key = (inner.get("docType"), inner.get("uuid"))
            cur = Doc(doc_type=key[0], uuid=key[1], head=inner)
            docs[key] = cur
            continue
        if cur is None:
            continue
        t = str(outer.get("type"))
        raw_id = outer.get("id", t)
        rid = (json.dumps(raw_id, ensure_ascii=False, separators=(",", ":"))
               if isinstance(raw_id, (list, dict)) else str(raw_id))
        ticket = int(outer.get("ticket", 0) or 0)
        rec_key = (t, rid)
        prev = cur.records.get(rec_key)
        if inner == "" or (isinstance(inner, dict) and inner.get("isDelete")):
            cur.deleted.add(rec_key)
            cur.records.pop(rec_key, None)
        elif prev is None or ticket >= prev[0]:
            cur.records[rec_key] = (ticket, inner)
    return docs


def serialize_docs(docs: "collections.OrderedDict[Tuple[str, str], Doc]") -> str:
    """确定性序列化。DOCHEAD ticket 取文档内最大 ticket，保持 append-only 语义。"""
    lines: List[str] = []
    for key, doc in docs.items():
        max_t = max([int(doc.head.get("ticket", 0) or 0)] + [t for t, _ in doc.records.values()])
        head = dict(doc.head)
        head["ticket"] = max_t
        lines.append(json.dumps({"type": "DOCHEAD", "ticket": max_t},
                                ensure_ascii=False, separators=(",", ":")) + "||" +
                     json.dumps(head, ensure_ascii=False, separators=(",", ":")) + "|")
        for (t, rid), (ticket, val) in doc.records.items():
            outer = {"type": t, "ticket": ticket, "id": rid}
            lines.append(json.dumps(outer, ensure_ascii=False, separators=(",", ":")) + "||" +
                         json.dumps(val, ensure_ascii=False, separators=(",", ":")) + "|")
    return "\n".join(lines) + "\n"


def load_project(path: str) -> Project:
    path = os.path.abspath(path)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            entries = [(i.filename, z.read(i.filename)) for i in z.infolist() if not i.is_dir()]
        eprus = [n for n, _ in entries if n.lower().endswith(".epru")]
        if not eprus:
            raise ValueError(f"{path} 中未找到 .epru 设计记录流")
        name = eprus[0]
        text = dict(entries)[name].decode("utf-8")
        return Project(path=path, docs=parse_epru_text(text), archive_entries=entries)
    with open(path, encoding="utf-8") as f:
        return Project(path=path, docs=parse_epru_text(f.read()))


def write_project(project: Project, out_path: str) -> str:
    """输出 .epru 文本或 .epro2 压缩包（保留原归档内其它文件）。"""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    text = serialize_docs(project.docs)
    if out_path.lower().endswith(".epro2"):
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            original = {n: data for n, data in project.archive_entries}
            epru_names = [n for n in original if n.lower().endswith(".epru")]
            for n, data in project.archive_entries:
                if n.lower().endswith(".epru"):
                    continue
                z.writestr(n, data)
            target = epru_names[0] if epru_names else "design.epru"
            z.writestr(target, text.encode("utf-8"))
    else:
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return out_path


def normalize_v3_schema(project: Project) -> List[str]:
    """补齐新版 V3 Schema 必填字段，返回改动摘要（不改变任何电气/布局信息）。

    修复三类常见历史/脚本生成缺陷：
    - ATTR 缺少 align（改用 align:null，移除 vAlign/hAlign）
    - PREFERENCE 缺少 preferenceConfig
    - PRIMITIVE 缺少 display
    """
    fixes: List[str] = []
    for (dt, du), doc in project.docs.items():
        for (t, rid), (ticket, val) in list(doc.records.items()):
            if not isinstance(val, dict):
                continue
            changed = False
            if t == "ATTR":
                if "align" not in val:
                    val["align"] = None
                    val.pop("vAlign", None)
                    val.pop("hAlign", None)
                    changed = True
            elif t == "PREFERENCE":
                if "preferenceConfig" not in val:
                    val["preferenceConfig"] = {}
                    changed = True
            elif t == "PRIMITIVE":
                if "display" not in val:
                    val["display"] = True
                    changed = True
            if changed:
                doc.records[(t, rid)] = (ticket + 1, val)
                fixes.append(f"{dt}/{du}:{t}::{rid}")
    return fixes


def repair_padnet_refs(project: Project) -> int:
    """按 COMPONENT.pinSwapInfo 与 FOOTPRINT.PAD 顺序重映射 PAD_NET 元素 ID。

    V3 中 PAD_NET 的第 4 个元素必须是该器件实例在 pinSwapInfo 中登记的焊盘元素号；
    脚本重建工程时容易把它误写成连续编号，导致 EDA CLI 报 REF_DANGLING。
    """
    pcb = project.primary("PCB")
    if pcb is None:
        return 0
    fps = {k[1]: v for k, v in project.docs.items() if k[0] == "FOOTPRINT"}
    attrs = pcb.attrs_by_parent()
    fixed = 0
    for cid, comp in pcb.find("COMPONENT"):
        swap = comp.get("pinSwapInfo") or {}
        ids = sorted(int(k.rsplit("e", 1)[1]) for k in swap if k.startswith(cid + "e")
                     and k.rsplit("e", 1)[1].isdigit())
        fp_id = str(attrs.get(cid, {}).get("Footprint", ""))
        fr = fps.get(fp_id)
        if not ids or fr is None:
            continue
        pads = [v.get("num") for _, v in fr.find("PAD")]
        mapping = {num: f"e{ids[i]}" for i, num in enumerate(pads) if i < len(ids)}
        for (t, rid), (ticket, val) in list(pcb.records.items()):
            if t != "PAD_NET":
                continue
            try:
                arr = json.loads(rid)
            except Exception:
                continue
            if not (isinstance(arr, list) and len(arr) >= 3 and arr[1] == cid):
                continue
            want = mapping.get(arr[2])
            if want and (len(arr) < 4 or arr[3] != want):
                new_arr = list(arr[:3]) + [want]
                new_rid = json.dumps(new_arr, ensure_ascii=False, separators=(",", ":"))
                pcb.records.pop((t, rid), None)
                pcb.records[(t, new_rid)] = (ticket, val)
                fixed += 1
    return fixed


def remove_record(project: Project, doc_key: Tuple[str, str], rec_type: str, rid: str) -> bool:
    doc = project.docs.get(doc_key)
    if doc is None:
        return False
    return doc.records.pop((rec_type, str(rid)), None) is not None


def diff_projects(before: Project, after: Project) -> Dict[str, List[Dict[str, Any]]]:
    """逻辑记录级最小 diff：新增 / 删除 / 修改，忽略 ticket 变化。"""
    def flatten(p: Project) -> Dict[Tuple[str, str, str], Any]:
        out = {}
        for (dt, du), doc in p.docs.items():
            for (t, rid), (_, val) in doc.records.items():
                out[(dt, du, f"{t}::{rid}")] = val
        return out

    a, b = flatten(before), flatten(after)
    added = [{"doc": k[0], "uuid": k[1], "key": k[2], "value": b[k]} for k in b.keys() - a.keys()]
    removed = [{"doc": k[0], "uuid": k[1], "key": k[2], "value": a[k]} for k in a.keys() - b.keys()]
    changed = [{"doc": k[0], "uuid": k[1], "key": k[2], "before": a[k], "after": b[k]}
               for k in a.keys() & b.keys() if a[k] != b[k]]
    return {"added": added, "removed": removed, "changed": changed}


def set_attr_value(project: Project, doc_type: str, designator: str, key: str,
                   value: Any, scope: str = "ALL") -> List[Dict[str, Any]]:
    """修改某个位号的属性值（默认同步 SCH_PAGE 与 PCB），返回逐条改动记录。"""
    if scope == "ALL":
        docs = [d for (dt, _), d in project.docs.items() if dt in ("SCH_PAGE", "PCB")]
    elif scope == "PRIMARY":
        d = project.primary(doc_type)
        docs = [d] if d else []
    else:
        d = project.primary(scope)
        docs = [d] if d else []
    changes: List[Dict[str, Any]] = []
    for doc in docs:
        attrs = doc.attrs_by_parent()
        matches = [(cid, a) for cid, a in attrs.items()
                   if a.get("Designator") == designator and key in a]
        if not matches:
            continue
        cid = matches[0][0]
        rec_key = None
        for (t, rid), (_, val) in doc.records.items():
            if t == "ATTR" and isinstance(val, dict) and val.get("parentId") == cid and val.get("key") == key:
                rec_key = (t, rid)
                break
        if rec_key is None:
            continue
        ticket = project.max_ticket() + 1
        old = dict(doc.records[rec_key][1])
        new = dict(old)
        new["value"] = value
        doc.records[rec_key] = (ticket, new)
        changes.append({"doc": f"{doc.doc_type}/{doc.uuid}", "record": f"{rec_key[0]}::{rec_key[1]}",
                        "designator": designator, "key": key,
                        "before": old.get("value"), "after": value, "ticket": ticket})
    if not changes:
        raise ValueError(f"未找到 {designator}.{key} 的 ATTR 记录")
    return changes
