"""从同目录的《同花顺板块参考表.xlsx》按项目或信息追踪股票。仅使用 Python 标准库。"""
import argparse
import csv
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

CATEGORIES = ("行业", "概念", "地域", "风格", "指数")
CN = timezone(timedelta(hours=8))
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
OUTPUT_FIELDS = ("证券标识", "股票代码", "股票简称", "命中项目", "命中项目数", "采集批次", "证据网址")

class Book:
    def __init__(self, path):
        self.file = ZipFile(path)
        with self.file.open("xl/workbook.xml") as f:
            root = ET.parse(f)
        properties = root.find(MAIN + "workbookPr")
        system_1904 = properties is not None and properties.get("date1904") in ("1", "true")
        self.date_origin = datetime(1904, 1, 1) if system_1904 else datetime(1899, 12, 30)
        with self.file.open("xl/_rels/workbook.xml.rels") as f:
            rels = {r.get("Id"): r.get("Target") for r in ET.parse(f).getroot()}
        self.sheets = {}
        for sheet in root.findall(".//" + MAIN + "sheet"):
            target = rels[sheet.get(REL + "id")]
            self.sheets[sheet.get("name")] = (target.lstrip("/") if target.startswith("/") else
                                                posixpath.normpath(posixpath.join("xl", target)))
        self.strings = []
        if "xl/sharedStrings.xml" in self.file.namelist():
            with self.file.open("xl/sharedStrings.xml") as f:
                for _, element in ET.iterparse(f, events=("end",)):
                    if element.tag == MAIN + "si":
                        self.strings.append("".join(n.text or "" for n in element.iter(MAIN + "t")))
                        element.clear()

    def records(self, sheet, required_header):
        headers = {}
        with self.file.open(self.sheets[sheet]) as f:
            for _, row in ET.iterparse(f, events=("end",)):
                if row.tag != MAIN + "row":
                    continue
                values = {}
                for cell in row.findall(MAIN + "c"):
                    column = re.match(r"[A-Z]+", cell.get("r")).group()
                    value = cell.findtext(MAIN + "v", default="")
                    if cell.get("t") == "s" and value:
                        value = self.strings[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = "".join(x.text or "" for x in cell.iter(MAIN + "t"))
                    elif cell.get("t", "n") == "n" and value and headers.get(column) in (
                            "采集批次", "来源成分日", "源版本可证时刻", "汇总可用时刻", "发布时间", "首次观察时间"):
                        dt = self.date_origin + timedelta(days=float(value))
                        if headers[column] in ("采集批次", "来源成分日"):
                            value = dt.date().isoformat()
                        else:
                            value = dt.replace(tzinfo=CN).isoformat(timespec="seconds")
                    values[column] = value
                row.clear()
                if not headers:
                    if required_header in values.values():
                        headers = {i: v for i, v in values.items() if v}
                    continue
                record = {name: values.get(i, "") for i, name in headers.items()}
                if record.get(required_header):
                    yield record
        if not headers:
            raise ValueError(f"{sheet}缺少表头「{required_header}」")

    def close(self):
        self.file.close()

def instant(value):
    try:
        if len(value) <= 10:
            return None
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return dt.replace(tzinfo=CN) if dt.tzinfo is None else dt.astimezone(CN)

def choose_date(boards, key, snapshot, news_time, prior=False):
    choices = [b for b in boards if b["项目键"] == key]
    if news_time:
        # 仅接受新闻当日有成分日期、且在新闻发布前已经取得的那一版。
        day = news_time.date().isoformat()
        if prior:
            choices = [b for b in choices if b["来源成分日"] and b["来源成分日"] <= day
                       and instant(b["源版本可证时刻"]) is not None
                       and instant(b["源版本可证时刻"]) <= news_time]
            return max(choices, key=lambda b: (b["来源成分日"], b["源版本可证时刻"]), default=None)
        choices = [b for b in choices if b["来源成分日"] == day
                   and instant(b["汇总可用时刻"]) is not None
                   and instant(b["汇总可用时刻"]) <= news_time]
        return max(choices, key=lambda b: instant(b["汇总可用时刻"]), default=None)
    if snapshot:
        choices = [b for b in choices if b["采集批次"] == snapshot]
    return max(choices, key=lambda b: (b["采集批次"], b["汇总可用时刻"]), default=None)

def expand(book, chosen):
    # 只合并有相同证券标识的股票。交易所待核的原代码按项目保留。
    active = {(b["类别"], b["项目键"], b["采集批次"]): b for b in chosen}
    stocks = {}
    for category in CATEGORIES:
        if not any(k[0] == category for k in active):
            continue
        for row in book.records(category, "项目键"):
            board = active.get((category, row["项目键"], row["采集批次"]))
            if not board or not row["股票代码"]:
                continue
            symbol = row["证券标识"]
            stock_key = symbol or ("待核", category, row["项目键"], row["股票代码"])
            rec = stocks.setdefault(stock_key, dict(symbol=symbol, code=row["股票代码"], name=row["股票简称"],
                                                    projects=set(), dates=set(), sources=set()))
            rec["projects"].add(category + "/" + board["板块项目"] + " [" + board["项目键"] + "]")
            rec["dates"].add(row["采集批次"])
            rec["sources"].update(v for v in row["证据网址"].split(" | ") if v)
    result = []
    for stock in sorted(stocks.values(), key=lambda v: (v["code"], v["symbol"], sorted(v["projects"]))):
        projects = sorted(stock["projects"])
        result.append(dict(zip(OUTPUT_FIELDS, (stock["symbol"], stock["code"], stock["name"],
                            " | ".join(projects), len(projects), " | ".join(sorted(stock["dates"])),
                            " | ".join(sorted(stock["sources"]))))))
    return result

def trace(book, selected, snapshot="", news_time=None, prior=False):
    boards = list(book.records("项目目录", "项目键"))
    picked, missing = [], []
    for key in dict.fromkeys(k for k in selected if k):
        item = choose_date(boards, key, snapshot, news_time, prior)
        if item is None:
            missing.append(key)
        else:
            picked.append(item)
    return expand(book, picked), picked, missing

def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="例：python 查板块个股.py --案例 7 --快照 2026-11-20")
    parser.add_argument("--表格", type=Path, default=Path(__file__).with_name("同花顺板块参考表.xlsx"))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--案例", help="信息映射表中的案例号、新闻ID或单元ID")
    group.add_argument("--项目", action="append", help="项目键、准确板块名称或板块代码，可重复")
    group.add_argument("--信息", help="从自由文本检索项目名称及维护的别名，返回候选项目供确认")
    dates = parser.add_mutually_exclusive_group()
    dates.add_argument("--快照", help="按指定批次展开，例如 2026-11-20。省略时，案例采用新闻发布时点，单独项目采用最近一次采集")
    dates.add_argument("--最近前版", action="store_true", help="按发布日期前可证存在的最近来源版本回看，仅配合 --案例 使用")
    parser.add_argument("--导出", type=Path, help="将结果写成带 UTF-8 BOM 的 CSV")
    args = parser.parse_args()
    if args.最近前版 and not args.案例:
        parser.error("--最近前版 需要 --案例")
    if args.快照:
        date.fromisoformat(args.快照)
    book = Book(args.表格)
    try:
        boards = list(book.records("项目目录", "项目键"))
        bykey = {b["项目键"]: b for b in boards}
        columns = OUTPUT_FIELDS
        if args.信息:
            columns = ("类别", "板块项目", "板块代码", "项目键", "命中词")
            rows = []
            if args.快照:
                bykey = {b["项目键"]: b for b in boards if b["采集批次"] == args.快照}
            for key, b in bykey.items():
                terms = [b["板块项目"]] + b["检索别名"].split("|")
                hits = [t.strip() for t in terms if len(t.strip()) >= 2 and t.strip() in args.信息]
                if hits:
                    rows.append(dict(zip(columns, (b["类别"],b["板块项目"],b["板块代码"],key," | ".join(sorted(set(hits)))))))
            print(f"检出 {len(rows)} 个候选项目。确认原文口径后用 --项目 展开。", file=sys.stderr)
        else:
            news_time = None
            if args.案例:
                routes = [u for u in book.records("信息映射", "案例") if args.案例 in
                          (u["案例"], u["信息单元ID"], u["新闻ID"]) or args.案例 in u["新闻ID"].split(" | ")]
                if not routes:
                    parser.error("信息映射中没有这个案例或新闻标识")
                if len({u["信息单元ID"] for u in routes}) > 1:
                    parser.error("同一新闻含多个信息单元，请用案例号或信息单元ID指定")
                print(f"新闻发布 {routes[0]['发布时间']}，原始资料首次观察 {routes[0]['首次观察时间']}。", file=sys.stderr)
                keys = [u["项目键"] for u in routes if u["项目键"]]
                if not args.快照:
                    news_time = instant(routes[0]["发布时间"])
                    if not news_time:
                        parser.error("新闻缺少带时分的发布时间，请明确指定采集快照")
            else:
                keys = []
                for term in args.项目:
                    matches = [key for key, b in bykey.items() if term in (key, b["板块项目"], b["板块代码"])]
                    if len(matches) != 1:
                        parser.error(f"项目「{term}」匹配 {len(matches)} 个项目，请使用唯一项目键：" + "、".join(matches))
                    keys += matches
            rows, selected, missing = trace(book, keys, args.快照 or "", news_time, args.最近前版)
            mode = "事前来源版本回看（项目于事后整理）" if args.最近前版 else ("新闻时点" if news_time else "采集快照")
            print(f"{mode}；选中 {len(selected)} 个项目，得到 {len(rows)} 个去重代码。", file=sys.stderr)
            for b in selected:
                print(f"  {b['项目键']} {b['板块项目']}｜{b['采集批次']}｜{b['覆盖说明']}", file=sys.stderr)
            if missing:
                print("缺少所选时点的成员快照：" + "、".join(missing), file=sys.stderr)
            if not keys:
                print("该信息单元没有选定的板块项目。", file=sys.stderr)
        if args.导出:
            with args.导出.open("w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=columns)
                writer.writeheader()
                writer.writerows(rows)
        else:
            writer = csv.DictWriter(sys.stdout, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    finally:
        book.close()

if __name__ == "__main__":
    main()

