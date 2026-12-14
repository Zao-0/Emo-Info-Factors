"""Regenerate the ten editorial examples for the publication-time demo from their archived originals."""
import argparse
import csv
import json
from pathlib import Path

import pandas as pd

from tools.info_factor_demo.emotions import ID, STAMP, clean_text, stamp
from workspace_paths import PROJECT_ROOT


OUTPUT = "对象人工复核10例.csv"
PARENT_OF_R09 = Path("data/raw_retail/cnopendata/sentiment-20261104-posts/queries/posts-s0108-p0001/"
                     "responses/0000-23142b27d868d5bd621cc4b154f6b1b6d712d44d34c063f61b25c55eebce855f.json")
# Each ID and verbatim passage identifies the same example even if daily aggregation changes.
CASES = [
    ("R01", "doc_cls_detail_2520129", "白酒板块逆势拉升",
     "早盘白酒板块逆势拉升，迎驾贡酒涨停，古井贡酒涨超9%，泸州老窖、皇台酒业、口子窖、今世缘等跟涨。",
     "同花顺当日有白酒行业19只、白酒概念48只。泛称“板块”和点名个股应各落在哪一层？",
     "A 同花顺白酒行业（881273）｜B 白酒概念（885525）｜C 文中点名个股分别记录涨幅"),
    ("R02", "doc_jin10_20261106093421431800", "BC电池概念持续走强",
     "A股BC电池概念持续走强，中来股份涨超7%，协鑫集成涨超4%，福斯特、天合光能等跟涨。",
     "当日有两个同名概念。文中四股全在52只的名单中，均不在8只的名单中。能否用举例股判别？",
     "A 同花顺BC电池（886053，52只）｜B 客户端同名概念（ths-local:AD4B，8只）｜C 只记点名股"),
    ("R03", "doc_jin10_20261103092629771800", None,
     "10月份，中国物流业景气指数为51.2%，环比回落0.3个百分点，持续保持扩张。",
     "中国物流与采购联合会发布行业景气调查。经济统计是否也作为A股物流企业共同接收的行业新闻？",
     "A 仅记中国物流业景气统计｜B 传给同花顺物流行业（881152）｜C 同时记统计对象和行业对象"),
    ("R04", "doc_cls_detail_2524570", "端侧AI概念震荡走高",
     "端侧AI概念盘中震荡走高，龙迅股份、乐鑫科技涨超10%，泰凌微、敏芯股份、中科蓝讯、博通集成等跟涨。",
     "当日客户端名为“端侧AI芯片”（21只），后来的目录名为“端侧AI”。新闻中的宽口径能否采用当日较窄名单？",
     "A 端侧AI芯片（ths-local:ABDB）｜B 只保留端侧AI主题｜C 单记点名股（如龙迅股份688486.SH、乐鑫科技688018.SH）"),
    ("R05", "doc_jin10_20261111212625191800", None,
     "曦选创智近期完成5亿元人民币天使轮融资。本轮融资由纪源资本、经纬创投联合领投。曦选创智成立于2026年5月，是由国产GPU“四小龙”之一沐曦股份与“人形机器人第一股”优必选(09880.HK)共同发起成立。",
     "融资的是曦选创智。原文给出了共同发起人身份。允许据此传给A股发起方，还是需要持股或并表证据？",
     "A 仅记曦选创智融资｜B 沐曦股份（688802.SH）记关联企业融资｜C 补查持股或控制关系后再定"),
    ("R06", "doc_jin10_20261108192820569800", None,
     "中信建投对行业前景保持乐观，看好AI发展带来的算力需求，维持对北美算力和国产AI算力产业链的长期看好。",
     "研报点名北美、国产两条链。是否分开记录？哪一条能传给A股算力板块？中信建投在这里是什么角色？",
     "A 分记北美算力、国产算力主题｜B 国内部分传给东数西算(算力)概念（885957）｜C 中信建投（601066.SH）作为观点来源或个股对象，请注明"),
    ("R07", "eastmoney_guba:posts:1789545895", "c9bd2151cc6ccd4f3a36ed44bb832b99",
     "$昊志机电(SZ300503)$低开就是送钱，看好机器人",
     "发布于昊志机电吧。“低开就是送钱”和“看好机器人”是否分句？后一句是股票简称、行业还是主题？",
     "A 昊志机电（300503.SZ）｜B 个股机器人（300024.SZ）｜C 机器人行业（884218）｜D 机器人概念（885517）"),
    ("R08", "eastmoney_guba:replies:9972299563", "6f4ae40a1072acf4a11cc1f25c2c4a59",
     "不然大A不可能这么走，我一直看多铜，铜也是最强的有色，这次不一样了。",
     "股吧代码为 fshfecu_6。看多商品“铜”能否作为铜股共同收到的情绪？",
     "A 仅商品铜｜B 铜行业（884054）｜C 金属铜概念（885973）"),
    ("R09", "eastmoney_guba:replies:9972870466", "a010cb73217f8aaf5e599787f863f6b1",
     "也看好亨通的海缆板块，特别是现在紧张的美伊局势",
     "中天科技吧主帖比较中天和亨通。回复点名“亨通的海缆板块”。股票吧、公司简称和业务线各起什么作用？",
     "A 亨通光电（600487.SH）的海缆业务｜B 海缆产业主题｜C 中天科技（600522.SH）｜D 仅保留“亨通海缆业务”，待公司身份核实"),
    ("R10", "xueqiu:xueqiu_posts:415095077", "3e2976a23cc601d2c5c7029d8d51c0c7",
     "看好物理AI，所有进监管的票，只有凡拓数创活着。",
     "雪球页面股票字段是凡拓数创。前半句明确看好主题，后半句对个股作描述。哪些对象应记正向情绪？",
     "A 物理AI概念（ths-local:A5F7）｜B 凡拓数创（301313.SZ）｜C 两句各自标注主题与个股，并分别判定情绪"),
]


def build(stage):
    stage = Path(stage)
    documents = pd.read_parquet(stage / "monthly_news_documents.parquet").set_index("document_id")
    news = pd.read_parquet(stage / "monthly_news_observations.parquet").explode("document_ids")
    social = pd.read_parquet(stage / "monthly_emotion_evidence.parquet").set_index("evidence_id")
    indicators = pd.read_parquet(stage / "monthly_emotion_observations.parquet").explode("evidence_ids")
    if not documents.index.is_unique or not social.index.is_unique:
        raise ValueError("Review source IDs must be unique")
    rows = []
    for case_id, document_id, claim_or_evidence, quote, question, options in CASES:
        evidence_id = ""
        parent_ref = ""
        if document_id.startswith("doc_"):
            doc = documents.loc[document_id]
            source = {"cls": "财联社", "jin10": "金十"}[doc.source]
            published, path, index = doc.published_at, doc.file, int(doc.source_row)
            record = json.loads((PROJECT_ROOT / path).read_bytes())[index]
            if record["document_id"] != document_id or pd.Timestamp(published) != pd.Timestamp(record["published_at_utc"]):
                raise ValueError(f"News version mismatch for {case_id}")
            text = record["body"]
            obs = news[news.document_ids.eq(document_id)]
            if claim_or_evidence is None:
                status = doc.status
                if not obs.empty or status != "scope_language_without_unique_admitted_predicate":
                    raise ValueError(f"New observation exists for {case_id}")
            else:
                obs = obs[obs.claim.eq(claim_or_evidence)]
                if len(obs) != 1 or obs.iloc[0].mapped_stock_count != 0:
                    raise ValueError(f"Expected one unresolved claim for {case_id}")
                status = obs.iloc[0].status
        else:
            evidence_id = claim_or_evidence
            e = social.loc[evidence_id]
            if e.document_id != document_id:
                raise ValueError(f"Social evidence mismatch for {case_id}")
            source = {"eastmoney_guba": "股吧", "xueqiu": "雪球"}[e.platform]
            published, path, index = e.published_at, e.source_path, int(e.row_index)
            payload = json.loads((PROJECT_ROOT / path).read_bytes())
            record = payload["payload"]["data"][index]
            endpoint = payload["endpoint"]
            raw_id = f"{e.platform}:{endpoint}:{record[ID[endpoint]]}"
            if raw_id != document_id or stamp(record[STAMP[endpoint]]) != pd.Timestamp(published):
                raise ValueError(f"Social source row mismatch for {case_id}")
            if case_id == "R09":
                parent = json.loads((PROJECT_ROOT / PARENT_OF_R09).read_bytes())["payload"]["data"][86]
                if (parent["post_id"] != record["post_id"] or parent["bar_name"] != "中天科技吧"
                        or "国内海缆前二（中天、亨通）" not in parent["content"]):
                    raise ValueError("Parent post context mismatch for R09")
                parent_ref = f"{PARENT_OF_R09.as_posix()}#86"
            text = clean_text(record["content"])
            obs = indicators[indicators.evidence_ids.eq(evidence_id)]
            if obs.empty or obs.recipient_count.ne(0).any():
                raise ValueError(f"Expected unresolved social target for {case_id}")
            status = "|".join(sorted(set(obs.status)))
        if quote not in text:
            raise ValueError(f"Original row does not contain the quoted passage for {case_id}")
        rows.append({
            "编号": case_id, "来源": source, "发布时间（北京时间）": published, "原文节选": quote,
            "判断焦点与上下文": question, "可选对象或处理（可多选、自定义或不下发）": options,
            "你的判断": "", "可复用规则或例外": "", "原文ID": document_id,
            "情绪证据ID": evidence_id, "本期观测ID": "|".join(sorted(set(obs.observation_id))),
            "系统当前状态": status, "原件路径": path, "原件行号（从0起）": index,
            "补充上下文原件（路径#行号从0起）": parent_ref,
        })
    dest = stage / OUTPUT
    if dest.exists():
        with dest.open(encoding="utf-8-sig", newline="") as old:
            if any(row["你的判断"] or row["可复用规则或例外"] for row in csv.DictReader(old)):
                raise FileExistsError(f"Review decisions already entered in {dest}")
    with dest.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    print(build(parser.parse_args().stage))
