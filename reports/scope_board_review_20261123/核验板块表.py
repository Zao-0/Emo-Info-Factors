"""验证同花顺板块参考表的目录、证据和五张成员表。使用 Python 标准库，可在手工更新 Excel 后重跑。"""
import argparse
import importlib.util
import json
import re
from collections import Counter,defaultdict
from pathlib import Path
from zipfile import ZipFile

def main():
    base=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--表格",type=Path,default=base/"同花顺板块参考表.xlsx")
    parser.add_argument("--输出",type=Path,help="将核验结果另存为 JSON")
    args=parser.parse_args()
    spec=importlib.util.spec_from_file_location("board_query",base/"查板块个股.py")
    query=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(query)
    book=query.Book(args.表格)
    errors=[]
    def check(ok,note):
        if not ok:errors.append(note)
    by_key={}
    counts=Counter()
    distinct=defaultdict(set)
    coverage=[]
    try:
        for b in book.records("项目目录","项目键"):
            k=b["类别"],b["项目键"],b["采集批次"]
            check(k not in by_key,f"目录主键重复 {k}")
            check(k[0] in query.CATEGORIES,f"未知类别 {k}")
            check(re.fullmatch(r"\d{4}-\d{2}-\d{2}",k[2]),f"缺少 ISO 批次 {k}")
            check(b["目录或成员来源"],f"目录无来源 {k}")
            by_key[k]=b
        for cat in query.CATEGORIES:
            pairs=set()
            empty=Counter()
            touched=set()
            for row in book.records(cat,"项目键"):
                key,dt,raw=row["项目键"],row["采集批次"],row["股票代码"]
                k=cat,key,dt
                touched.add(k)
                check(k in by_key,f"孤立成员 {k}")
                if not raw:
                    empty[k]+=1
                    continue
                symbol=row["证券标识"]
                rid=(k,symbol or raw)
                check(rid not in pairs,f"成员重复 {rid}")
                pairs.add(rid)
                check(re.fullmatch(r"[0-9]{6}",raw),f"个股代码格式异常 {k} {raw}")
                check(not symbol or symbol.split(".")[0]==raw,f"交易场所标识与代码不一致 {k} {raw} {symbol}")
                check(row["证据网址"],f"缺成员来源 {k} {raw}")
                counts[k]+=1
                if symbol:distinct[(cat,dt)].add(symbol)
            for k,b in by_key.items():
                if k[0]!=cat:continue
                check(k in touched,f"子表缺项目 {k}")
                check(int(b["具名代码数"])==counts[k],f"项目数目不一致 {k} {b['具名代码数']} {counts[k]}")
                check(empty[k]==int(counts[k]==0),f"缺成分占位行或多余空行 {k}")
            for dt in sorted({k[2] for k in by_key if k[0]==cat}):
                group=[k for k in by_key if k[0]==cat and k[2]==dt]
                coverage.append(dict(类别=cat,批次=dt,项目数=len(group),有成员项目数=sum(counts[k]>0 for k in group),
                                     成员关系数=sum(counts[k] for k in group),不同证券标识数=len(distinct[(cat,dt)])))
        catalog={k[1] for k in by_key}
        units={}
        for r in book.records("信息映射","案例"):
            k=r["项目键"]
            check(not k or k in catalog,f"信息引用未登记项目 {k}")
            ident=r["信息单元ID"]
            val=(r["信息内容"],r["直接作用范围"],r["发布时间"])
            check(ident not in units or units[ident]==val,f"同一单元的内容或范围不同 {ident}")
            units[ident]=val
        with ZipFile(args.表格) as z:
            check(z.testzip() is None,"工作簿压缩包 CRC 异常")
    finally:
        book.close()
    result=dict(通过=not errors,工作表数=len(book.sheets),项目版本数=len(by_key),不同项目键数=len(catalog),成员关系数=sum(counts.values()),案例单元数=len(units),分项统计=coverage,问题=errors)
    out=json.dumps(result,ensure_ascii=False,indent=2)
    if args.输出:args.输出.write_text(out,encoding="utf-8")
    print(out)
    if errors:raise SystemExit(1)
if __name__=="__main__":
    main()

