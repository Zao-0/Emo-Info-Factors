"""Reconcile text-to-scope mappings with their original evidence and as-of memberships."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.emotions import AUTHOR, ID, MARKET, STOCK, clean_text
from tools.info_factor_demo.reference import Reference
from tools.info_factor_demo.scope_policy import OUTPUT as ACTIVE_MONTH, SUBGROUP_BOUNDARIES
from tools.scope_news.processor import effective_session, stamp
from workspace_paths import PROJECT_ROOT


MONTH = ACTIVE_MONTH.as_posix()
OUT = "data/info_scope_audit/20261125"
NOW = "2026-11-25T23:59:59+08:00"
LEVELS = {"行业": "ths_industry", "地域": "region", "概念": "board"}


def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@lru_cache(maxsize=8)
def indexed(path):
    rows = read(path)
    return {r["document_id"]: r for r in rows}


@lru_cache(maxsize=6)
def social(path):
    return read(path)


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def original(root, doc, path, span, field="body"):
    raw = indexed(root / path)[doc]
    body = raw[field]
    quote = span["quote"]
    start, end = span["start"], span["end"]
    sha = digest(body)
    check(body[start:end] == quote and sha == (span.get("body_sha256") or span["content_hash"]),
          f"Evidence mismatch: {doc} {start}:{end}")
    return dict(document_id=doc, source=path, field=field, start=start, end=end, quote=quote,
                sha256=sha, available_at=raw.get("first_received_at") or raw["recorded_at"])


class Audit:
    def __init__(self, root):
        self.root = Path(root)
        self.month = self.root / MONTH
        self.manifest = read(self.month / "manifest.json")
        self.structured = (self.root / "data/scope_mapping/news/releases" / self.manifest["formal_news_release"])
        self.docs = {r["news_id"]: r for r in pq.read_table(self.structured / "news_records.parquet").to_pylist()}
        self.stock = {r["stock_id"]: r for r in pq.read_table(self.month / "stock_master.parquet").to_pylist()}
        self.days = defaultdict(dict)
        for r in pq.read_table(self.month / "stock_days.parquet").to_pylist():
            self.days[r["day"]][r["stock_id"]] = r
        self.calendar = read(self.root / "config/calendars/xshg-2019-2026.json")["sessions"]
        self.facts, self.links, self.issues = [], [], []
        self.excluded = Counter()
        self.ref = Reference(self.manifest["start"], self.manifest["end"], self.root, include_etfs=False)

    def add(self, layer, uid, docids, summary, targets, relation, evidence, available, derived,
            day=None, note=None, prior=None, measurement=None):
        assert evidence
        key = f"{layer}/{uid}"
        day = day or effective_session(available, self.calendar)
        latest = max((stamp(e["available_at"]) for e in evidence), default=stamp(available))
        self.facts.append(dict(key=key, layer=layer, unit_id=uid, document_ids=sorted(set(docids)),
            summary=summary, relation=relation, targets_json=dump(targets), evidence_json=dump(evidence),
            raw_available_at=stamp(available).isoformat(), latest_quote_available_at=latest.isoformat(),
            mapping_known_at=derived, membership_day=day, note=note,
            supersedes=prior, measurement=measurement))
        return key

    def link(self, key, sid, role, day, mode, source, available=None, version=None, scope=None):
        s = self.stock.get(sid)
        check(s, f"Unknown stock {sid} in {key}")
        self.links.append(dict(key=key, stock_id=sid, symbol=s["symbol"], stock_name=s["stock_name"],
            role=role, membership_day=day, membership_mode=mode, membership_source=source,
            membership_available_at=available, membership_version=version, context_scope=scope))

    def formal_spans(self, spans):
        evidence = []
        for span in spans:
            doc = self.docs[span["news_id"]]
            e = original(self.root, doc["news_id"], doc["source_file"], span)
            if "ETF" not in span["quote"].upper():
                evidence.append(e)
        return evidence

    def formal(self):
        targets = defaultdict(set)
        for t in pq.read_table(self.structured / "news_unit_targets.parquet").to_pylist():
            targets[t["unit_id"]].add(t["target_id"])
        for tab in ("news_units", "news_unresolved"):
            for r in pq.read_table(self.structured / (tab + ".parquet")).to_pylist():
                uid = r["unit_id"]
                check(set(r["scope_targets"]) == targets[uid], f"Target-table mismatch: {uid}")
                ev = self.formal_spans(r["evidence_spans"])
                if "ETF" in r["unit_summary"].upper() or not ev:
                    self.excluded["formal_etf_or_no_independent_evidence"] += 1
                    continue
                level = r["scope_level"]
                ts = [{"level": level, "id": ident} for ident in r["scope_targets"]]
                role = "direct" if ts else r["route_status"].lower()
                if uid in SUBGROUP_BOUNDARIES:
                    role = "restricted_subgroup"
                    self.issues.append(dict(key="formal/"+uid,reason="jurisdiction_or_subpopulation",
                                            target=SUBGROUP_BOUNDARIES[uid]))
                key = self.add("formal", uid, [e["document_id"] for e in ev], r["unit_summary"], ts,
                    role, ev, r["available_at"],
                    r["derived_available_at"], r["effective_trade_date"], r["route_reason"],
                    r["supersedes_unit_id"])
                if level == "stock":
                    for item in ts:
                        sid = item["id"]
                        issuer = self.stock[sid]
                        pub = stamp(r["published_at"]).date().isoformat()
                        check(issuer["list_date"] <= pub <= (issuer["delist_date"] or "9999"),
                              f"Issuer outside listed dates: {uid}")
                        self.link(key, sid, "direct_stock", r["effective_trade_date"], "published_mapping",
                                  self.manifest["formal_news_release"], r["derived_available_at"])
                if r["unit_summary"].startswith(("中信证券测算10月末银行理财规模", "11月13日早盘银行板块走强")):
                    role = "quoted_analyst_source" if r["unit_summary"].startswith("中信证券") else "price_mention"
                    for sid in r["mentioned_stock_ids"]:
                        name = self.stock[sid]["stock_name"]
                        check(any(name in e["quote"] for e in ev), f"Unconfirmed example mention: {sid}")
                        self.link(key, sid, role, r["effective_trade_date"], "text_only", ev[0]["source"],
                                  r["derived_available_at"])

    def review(self):
        folder = self.root / "reports/scope_board_review_20261123"
        ledger = read(folder / "scope_review_51.json")
        receipt = read(folder / "核验清单.json")["reviewed_at"]
        day = effective_session(receipt, self.calendar)
        for r in ledger["rows"]:
            ev = self.formal_spans(r["evidence"])
            if not ev or "ETF" in r["fact"].upper():
                self.excluded["review_etf_or_no_independent_evidence"] += 1
                continue
            ts = [dict(level=t["level"].lower(), id=t["id"]) for t in r["direct"]]
            proxies = [dict(level=LEVELS.get(k.split("/")[0], "unresolved_taxonomy"), id=k,
                            role="research_lookup") for k in r["boards"]]
            uid = r["unit_id"]
            key = self.add("review_1123", uid, [e["document_id"] for e in ev], r["fact"], ts + proxies,
                           "review_decision", ev, r["first_seen_at"], receipt, day, r["status"]+"；"+r["reason"])
            for t in ts:
                if t["level"] == "stock":
                    self.link(key,t["id"],"reviewed_direct_stock",day,"review_ledger","scope_review_51.json",receipt)
            for t in proxies:
                if t["level"] == "unresolved_taxonomy":
                    self.issues.append(dict(key=key, reason="no_admitted_taxonomy_members", target=t["id"]))
                    continue
                self.scope_links(key, day, t["level"], t["id"], "review_board_lookup")

    def scope_links(self, key, day, level, sid, role):
        for mode in ("reconstructed", "strict"):
            meta = self.ref.membership_evidence(day, level, sid, mode)
            members = self.ref.members(day, level, sid, mode)
            if not members:
                self.issues.append(dict(key=key, reason=mode+":"+meta["basis"], target=sid))
            for stock in sorted(members):
                self.link(key,stock,role,day,mode,meta["source"],meta["available_at"],meta["source_version"],sid)

    def supplements(self):
        for r in pq.read_table(self.month / "news_unit_lineage.parquet").to_pylist():
            if r["origin"] != "supplement":
                continue
            ev = []
            sid, = r["scope_targets"]
            stock = self.stock[sid]
            for s in json.loads(r["evidence_json"]):
                e = original(self.root, s["news_id"], s["source"], s)
                ident = s["identity"]
                if ident.get("news_id"):
                    binding = indexed(self.root / ident["source"])[ident["news_id"]]
                    check(ident["quote"] in binding["body"] and stock["symbol"] in ident["quote"],
                          f"Binding evidence: {r['unit_id']}")
                else:
                    check(stock["symbol"] == ident["symbol"] and stock["stock_name"] == ident["name"],
                          f"Identity evidence: {r['unit_id']}")
                check(stamp(ident["available_at"]) <= stamp(r["available_at"]) and
                      stamp(e["available_at"]) <= stamp(r["available_at"]), f"Late source {r['unit_id']}")
                e["stock_binding"] = ident
                ev.append(e)
            key = self.add("issuer_supplement",r["unit_id"],[e["document_id"] for e in ev],
                           ev[0]["quote"],[dict(level="stock",id=sid)],"direct",ev,r["available_at"],
                           self.manifest["built_at"],r["trade_date"],"公告主体、原文引文和带时点的证券身份绑定。")
            self.link(key,sid,"direct_stock",r["trade_date"],"reconstructed",ev[0]["source"],r["available_at"])

    def emotions(self):
        config=read(self.root/"config/info_factor_demo_emo.json")
        annotations = {a["id"]: a for a in config["reviewed_posts"]}
        kol = {a["source"]: a for a in config["kol_annotations"]}
        for r in pq.read_table(self.month / "emotion_evidence.parquet").to_pylist():
            source = r["source_path"]
            d=social(self.root/source)
            doc = r["document_id"]
            if r["platform"]=="bilibili":
                path = (self.root/source).with_name("original.txt")
                text = path.read_text("utf8")
                quote_source = str(path.relative_to(self.root)).replace(chr(92), "/")
                check(str(d["metadata"]["author_uid"]) == r["author_id"] and doc.endswith(d["content_id"]),
                      f"KOL identity {doc}")
                target_quote = kol[source]["scope_evidence"]
            else:
                raw = d["payload"]["data"][r["row_index"]]
                ep = d["endpoint"]
                ident = str(raw[ID[ep]])
                check(str(raw[AUTHOR[ep]]) == r["author_id"] and doc.endswith(":"+ident), f"Post identity {doc}")
                title, body = [clean_text(str(raw.get(k) or "")) for k in ("title","content")]
                text = body if not title or title in body else title+"。"+body
                quote_source = source
                if r["method"] == "explicit_expression_v1":
                    matched = STOCK.search(text) if r["slot"] == "SELF" else MARKET.search(text)
                    check(matched is not None, f"Missing explicit target {doc}")
                    target_quote = matched[0]
                    if r["slot"]=="SELF":
                        check(self.stock[r["target_id"]]["symbol"] == f"{matched[2]}.{matched[1].upper()}",
                              f"Mismatched explicit target {doc}")
                else:
                    a=annotations[ident]
                    target_quote=a["target_quote"]
                    if r["slot"] == "SELF":
                        check(self.stock[r["target_id"]]["symbol"]==a["symbol"], f"Reviewed post target {doc}")
            check(r["evidence"] in text and target_quote in text, f"Quote/target absent: {doc}")
            check(effective_session(r["input_available_at"],self.calendar)==r["day"], f"Wrong opinion date {doc}")
            ev=[dict(document_id=doc,source=quote_source,row_index=r["row_index"],quote=r["evidence"],
                     target_quote=target_quote,available_at=r["raw_available_at"],author=r["author_id"])]
            level="stock" if r["slot"]=="SELF" else "market"
            uid="/".join(v for v in (doc,r["metric"],r["thesis_id"]) if v)
            key=self.add("opinion",uid,[doc],r["evidence"],[dict(level=level,id=r["target_id"])],
                         "expressed_stance_scope",ev,r["input_available_at"],self.manifest["built_at"],
                         r["day"],r["method"],measurement=r["metric"])
            if level=="stock":
                self.link(key,r["target_id"],"direct_opinion_target",r["day"],"reconstructed",source,r["input_available_at"])

    def shared(self):
        for r in pq.read_table(self.month/"shared_scope_observations.parquet").to_pylist():
            if r["lookup_type"]=="etf":
                self.excluded["shared_etf"]+=1
                continue
            ev=[]
            for e in json.loads(r["evidence_json"]):
                ev.append(original(self.root,e["document_id"],e["raw_path"],e))
            level, sid = r["lookup_type"],r["lookup_id"]
            cash = level=="index"
            key=self.add("index_example" if cash else "shared",ev[0]["document_id"] if cash else r["observation_id"],
                         [e["document_id"] for e in ev],ev[0]["quote"],
                         [dict(level=r["native_scope"],id=r["native_target_id"]),
                          dict(level=level,id=sid,role="research_lookup")],
                         "index_market_observation" if cash else "native_scope",ev,
                         r["first_evidence_available_at"],self.manifest["built_at"],r["trade_date"],r["lookup_basis"],
                         measurement=r["metric"])
            self.scope_links(key,r["trade_date"],level,sid,
                             "publisher_index_context" if cash else "same_name_board_lookup")
            if cash:
                day=r["trade_date"]
                publisher = pq.read_table(self.month/"member_facts.parquet",
                    filters=[("scope_id","=",sid),("valid_from","=",day)]).to_pylist()
                for member in publisher:
                    if member["stock_id"] not in self.days[day]:
                        self.issues.append(dict(key=key,reason="published_member_outside_stock_universe",
                                                target=member["symbol"]))
        # Negative control: a contract's quote identifies its underlying but
        # makes no direct assertion about the spot index or its constituents.
        f="data/raw_news/cls/tele_20261119.json"
        negative=indexed(self.root/f)["doc_cls_detail_2538590"]
        text=negative["body"]
        check("中证500指数期货连续主力合约日内跌1%" in text, "Derivative control changed")
        self.issues.append(dict(key=negative["document_id"], reason="index_futures_not_spot_members",
                                target=f+"#"+text))

    def write(self,out):
        out.mkdir(parents=True,exist_ok=True)
        check(len(self.facts)==len({r["key"] for r in self.facts}),"Duplicate mapping keys")
        pq.write_table(pa.Table.from_pylist(self.facts),out/"mapping_facts.parquet",compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.links),out/"mapping_stock_links.parquet",compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.issues),out/"mapping_exceptions.parquet",compression="zstd")
        report=dict(formal_release=self.manifest["formal_news_release"],monthly_release=MONTH,
            primary_documents=len({d for r in self.facts for d in r["document_ids"]}),
            records_by_layer=dict(Counter(r["layer"] for r in self.facts)),
            links_by_role=dict(Counter(r["role"] for r in self.links)), exclusions=dict(self.excluded),
            exception_reasons=dict(Counter(r["reason"] for r in self.issues)),
            boundary="Each row traces the retained measurement or review decision. Evidence and bindings were checked against raw files. No population-level accuracy estimate.",
            availability="raw_available_at dates the input; mapping_known_at dates the published derivation. Strict queries require both plus visible quotes.",
            membership="Projection joins use the membership_day recorded per row. Query-mode market and SW membership use the same business day and available stock-day interval; review basket members are retrieval candidates. Never combine review decisions with previously released facts as independent events.")
        (out/"mapping_audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),"utf8")
        examples = [
            ("formal/unit_33cc8f45c56fd88e996ea794", "金杯汽车公告的经济主体为控股子公司；正式归属上市集团。宁德时代是项目交易对方。"),
            ("formal/unit_5108485f65284e9b123cdcbc", "银行板块为行业行情范围，江苏银行、南京银行两家出现在创新高行情描述。"),
            ("formal/unit_2ee756d14b9f50a36944e427", "测算对象是银行理财规模。中信证券是测算来源。"),
            ("formal/unit_10e672344d41475f7df1080f", SUBGROUP_BOUNDARIES["unit_10e672344d41475f7df1080f"]),
            ("review_1123/unit_014acc390510ad8c1f3c0867", "券商研判脑机接口产业前景，板块成分只提供研究候选。"),
            ("index_example/doc_cls_detail_2537550", "计量对象为科创50现货指数，所用成员是决策日编制方名单。"),
            ("opinion/eastmoney_guba:posts:1793423884/RETAIL_STANCE", "作者用交易所和代码标签点名东山精密并明确表达看跌。"),
        ]
        issuer = next(f for f in self.facts if f["layer"]=="issuer_supplement" and "山金国际" in f["summary"])
        examples.append((issuer["key"], "公告直接报告上市公司利润，同比下降方向具有带时点的名称—代码绑定。"))
        rows={f["key"]:f for f in self.facts}
        verified=[]
        for key,comment in examples:
            f=rows[key]
            related=[l for l in self.links if l["key"]==key]
            verified.append(dict(key=key, raw_documents=f["document_ids"], checked_quote=json.loads(f["evidence_json"])[0],
                recorded_targets=json.loads(f["targets_json"]), review=comment, role=f["relation"],
                counts_by_role_mode=dict(Counter(l["role"]+"/"+l["membership_mode"] for l in related)),
                exemplar_symbols=sorted({l["symbol"] for l in related})[:5]))
        (out/"mapping_case_checks.json").write_text(json.dumps(verified,ensure_ascii=False,indent=2),"utf8")
        return report


def build(root=PROJECT_ROOT, out=None):
    a=Audit(root)
    for stage in (a.formal,a.review,a.supplements,a.emotions,a.shared):
        stage()
    return a.write(Path(out) if out else Path(root)/OUT)


def query(*, document=None, unit=None, symbol=None, relation=None, as_of=NOW,
          mode="strict", root=PROJECT_ROOT, directory=None):
    if mode not in {"reconstructed","strict"}:
        raise ValueError("Unknown replay mode")
    root=Path(root)
    folder=Path(directory) if directory else root/OUT
    at=stamp(as_of)
    matches=[]
    by_key=defaultdict(list)
    filters=[("symbol","=",symbol.upper())] if symbol else None
    for link in pq.read_table(folder/"mapping_stock_links.parquet",filters=filters).to_pylist():
        if link["membership_mode"] in {"strict","reconstructed"} and link["role"] in {
                "review_board_lookup","same_name_board_lookup","publisher_index_context"}:
            if link["membership_mode"]!=mode:
                continue
        if mode=="strict" and link["membership_available_at"] and stamp(link["membership_available_at"])>=at:
            continue
        by_key[link["key"]].append(link)
    stockdays={}
    if symbol:
        stockdays={r["day"]:r for r in pq.read_table(root/MONTH/"stock_days.parquet",filters=filters).to_pylist()}
    facts=pq.read_table(folder/"mapping_facts.parquet").to_pylist()
    def visible(r):
        if max(stamp(r["raw_available_at"]),stamp(r["latest_quote_available_at"]))>=at or r["membership_day"]>at.date().isoformat():
            return False
        if mode=="strict" or r["layer"]=="review_1123":
            return bool(r["mapping_known_at"] and stamp(r["mapping_known_at"])<at)
        return True
    replaced={f["supersedes"] for f in facts if visible(f) and f["supersedes"]}
    for r in facts:
        if not visible(r) or (r["layer"]=="formal" and r["unit_id"] in replaced):
            continue
        if document and document not in r["document_ids"] or unit and r["unit_id"]!=unit:
            continue
        links=by_key[r["key"]]
        stock=stockdays.get(r["membership_day"])
        if stock and r["relation"]!="restricted_subgroup":
            for target in json.loads(r["targets_json"]):
                level=target["level"]
                if target.get("role")=="research_lookup":
                    continue
                if level=="market" and target["id"]=="CN_A":
                    applicable=mode!="strict" or stamp(stock["stock_available_at"])<stamp(r["membership_day"]+"T12:00:00+08:00")
                elif level in {"industry_l1","industry_l2","industry_l3"}:
                    applicable=stock.get(level+"_id")==target["id"] and (mode!="strict" or stock["reference_mode"]=="strict_input")
                else:
                    continue
                if applicable:
                    links=links+[dict(key=r["key"],stock_id=stock["stock_id"],symbol=stock["symbol"],
                        role="market_context" if level=="market" else "sw_industry_context",
                        membership_day=r["membership_day"],context_scope=target["id"],membership_mode=mode)]
        if relation:
            links=[l for l in links if l["role"]==relation]
        if (symbol or relation) and not links:
            continue
        matches.append(dict(r,replay_mode=mode,stock_links=links))
    return matches


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("build","query"))
    for arg in ("document","unit","symbol","relation"):
        p.add_argument("--"+arg)
    p.add_argument("--as-of",default=NOW)
    p.add_argument("--mode",choices=("reconstructed","strict"),default="strict")
    args=vars(p.parse_args())
    print(json.dumps(build() if args.pop("action")=="build" else query(**args),ensure_ascii=False,indent=2))
