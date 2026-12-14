"""Fill the bundled, label-free Excel layout with one complete set of ratings.
Python standard library only. No network or spreadsheet application is needed.
"""
from __future__ import annotations
from pathlib import Path
from zipfile import ZipFile
from datetime import datetime, timedelta, timezone
from collections import Counter
from xml.etree import ElementTree as ET
import hashlib
import json
import math
import os
import re
import tempfile

BASE = Path(__file__).resolve().parent
LAYOUT = BASE / "input" / "layout.xlsx"
LAYOUT_SHA256 = "6e18821d74916ff22c0c32aeff94f67d1a8846fd7c1914bfb08a6354a6c59147"
MAIN = "xl/worksheets/sheet1.xml"
GUIDE = "xl/worksheets/sheet2.xml"
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ET.register_namespace("x", NS)
ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
def tag(k): return "{%s}%s" % (NS, k)
def cells(sheet): return {c.get("r"):c for c in sheet.iter(tag("c"))}
def val(c):
    if c.get("t") == "inlineStr": return "".join(c.find(tag("is")).itertext())
    return c.findtext(tag("v"))

def scalar(v, low, high, optional=()):
    return type(v) is int and low<=v<=high or isinstance(v,str) and v in optional

def printable(v):
    return isinstance(v, str) and bool(v.strip()) and len(v.encode("utf-16-le"))<=65534 and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", v)

def validate_scores(scores):
    keys=set("id target future experience risk confidence note".split())
    out={}
    for s in scores:
        if not isinstance(s,dict) or set(s)!=keys: raise ValueError("评分字段不匹配")
        i=s["id"]
        if i in out or any(not printable(s[k]) for k in ("id","target","note")): raise ValueError("编号重复、空值或非法文本")
        if not (scalar(s["future"],-5,5,("方向不明","信息不足","无关")) and scalar(s["experience"],-5,5,("未表达","信息不足")) and scalar(s["risk"],0,3,("信息不足",)) and scalar(s["confidence"],1,3)):
            raise ValueError(f"{i} 评分超出量表")
        out[i]=s
    if set(out)!={f"S{i:03}" for i in range(1,301)}: raise ValueError("必须齐备 S001 至 S300 才能导出")
    return out

def write(c, value):
    # Data are always literal values, including text beginning with "=".
    if c.find(tag("f")) is not None: raise ValueError("拒绝用数据覆盖公式")
    for child in list(c): c.remove(child)
    if type(value) is int:
        c.set("t","n")
        ET.SubElement(c,tag("v")).text=str(value)
    else:
        if not printable(value): raise ValueError("不合法的 Excel 文本")
        c.set("t","inlineStr")
        e=ET.SubElement(ET.SubElement(c,tag("is")),tag("t"));e.set("{http://www.w3.org/XML/1998/namespace}space","preserve");e.text=value

def cached(c,v):
    if c.find(tag("f")) is None or c.get("t")!="str": raise ValueError("缺少模板公式")
    c.find(tag("v")).text=v

def lines(x,n):
    return sum(max(1,math.ceil(sum(0.62 if ord(ch)<128 else 1 for ch in part)/n)) for part in x.split("\n"))

def export_workbook(packets: list, scores: list, output: Path, model: str, provider: str):
    """Match by ID, preserve frozen text/date/background and write atomically."""
    output=Path(output).resolve()
    if output.suffix.lower()!=".xlsx": raise ValueError("输出扩展名应为 .xlsx")
    if not printable(model) or not printable(provider): raise ValueError("缺少模型或渠道")
    if not LAYOUT.is_file() or hashlib.sha256(LAYOUT.read_bytes()).hexdigest()!=LAYOUT_SHA256:
        raise ValueError("盲评模板缺失或已变动，请恢复 input/layout.xlsx")
    if output==LAYOUT.resolve(): raise ValueError("不可覆盖只读模板")
    sc=validate_scores(scores)
    pk={p["id"]:p for p in packets}
    if set(sc)!=set(pk) or len(packets)!=len(sc): raise ValueError("评分与输入不匹配")
    title="股吧与雪球情绪盲评　"+model
    if output.exists():
        try:
            with ZipFile(output) as prev:
                prevtitle=val(cells(ET.fromstring(prev.read(MAIN)))["A1"])
                if prevtitle!=title: raise ValueError("输出路径已有其他工作簿，请使用新文件名")
        except (KeyError, OSError) as e:
            raise ValueError("无法确认已有输出文件，请更换文件名") from e
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=output.parent,suffix=".xlsx");os.close(fd)
    try:
        with ZipFile(LAYOUT) as zin, ZipFile(tmp,"w") as zout:
            s=ET.fromstring(zin.read(MAIN));g=ET.fromstring(zin.read(GUIDE));cs=cells(s);cg=cells(g)
            rows={row.get("r"):row for row in s.iter(tag("row"))}
            write(cs["A1"],title);write(cg["B8"],model);write(cg["B9"],provider)
            cached(cs["E1"],"三项齐全   300 / 300")
            for i in range(5,305):
                k=val(cs[f"A{i}"]);p=pk[k];a=sc[k]
                for col,prop in [("B","source"),("C","text"),("D","context"),("E","market"),("M","post_id")]:
                    if val(cs[f"{col}{i}"])!=p[prop]: raise ValueError(f"{k}: 输入与模板不符 ({prop})")
                time=datetime.fromisoformat(p["time"]).astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
                if abs(((time-datetime(1899,12,30)).total_seconds()/86400)-float(val(cs[f"L{i}"])))>1e-8: raise ValueError(f"{k} 时间不匹配")
                for col,prop in zip("FGHIJK",("target","future","experience","risk","confidence","note")):write(cs[f"{col}{i}"],a[prop])
                row=rows[str(i)];row.set("ht",str(min(409.5,max(float(row.get("ht","15")),0.75*(max(lines(a["note"],21),lines(a["target"],9))*19+14)))))
                cached(cs[f"O{i}"],"三项齐全")
            changed={MAIN:ET.tostring(s,encoding="utf-8",xml_declaration=True),GUIDE:ET.tostring(g,encoding="utf-8",xml_declaration=True)}
            for info in zin.infolist(): zout.writestr(info,changed.get(info.filename) if info.filename in changed else zin.read(info.filename))
        with ZipFile(tmp) as check:
            if check.testzip() is not None: raise IOError("工作簿校验失败")
            c=cells(ET.fromstring(check.read(MAIN)))
            if val(c["E1"])!="三项齐全   300 / 300": raise IOError("工作簿计数不符")
            for n in range(5,305):
                a=sc[val(c[f"A{n}"])]
                if any(val(c[f"{col}{n}"])!=str(a[prop]) for col,prop in zip("FGHIJK",("target","future","experience","risk","confidence","note"))): raise IOError("工作簿评分校验失败")
        os.replace(tmp,output)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return output

