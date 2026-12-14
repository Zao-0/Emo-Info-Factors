"""Resolve fact-level economic targets against an injected, dated reference API."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata


LEVELS = ("industry_l1", "industry_l2", "industry_l3")
ENTITIES = Path(__file__).resolve().parents[2] / "config/scope_entities.json"
CN_SERIES = {"中国货币市场", "中国社会消费品零售", "中国固定资产投资", "中国劳动力市场", "中国就业市场"}


def _key(s):
    normalized = unicodedata.normalize("NFKC", str(s)).strip().casefold()
    # Chinese exchange short names can contain alignment spaces. Preserve Latin
    # token boundaries so that "A B" never becomes the unrelated identifier "AB".
    normalized = re.sub(r"(?<=[\u3400-\u9fff])[^\S\r\n]+(?=[\u3400-\u9fff])", "", normalized)
    return re.sub(r"[^\S\r\n]+", " ", normalized)


def _active(row, day):
    return (not row.get("valid_from") or row["valid_from"] <= day) and (
        not row.get("valid_to") or day < row["valid_to"])


def _matcher(keys):
    """Longest literal first; ASCII identifiers may abut Chinese but not other ASCII identifiers."""
    terms = []
    for k in sorted(keys, key=lambda k: (-len(k), k)):
        if len(k) < 2:
            continue
        left = r"(?<![a-z0-9_])" if k[0].isascii() and k[0].isalnum() else ""
        right = r"(?![a-z0-9_])" if k[-1].isascii() and k[-1].isalnum() else ""
        terms.append(left + re.escape(k) + right)
    return re.compile("|".join(terms) or r"(?!)")


def _add(index, label, ident):
    if label and ident:
        index[_key(label)].add(ident)


class ScopeMapper:
    def __init__(self, provider, *, nonmarket_path=ENTITIES):
        self.provider = provider
        extras = json.loads(Path(nonmarket_path).read_text("utf-8"))
        self._records = provider.get_entity_records()
        self._aliases = provider.get_entity_aliases()
        visible = getattr(provider, "known_at", None)
        if not visible or datetime.fromisoformat(extras["observed_at"]) < visible:
            for record in extras["entities"]:
                self._records.append(dict(record, stock_id=None, is_listed=False,
                                          valid_to=None, available_at=extras["observed_at"]))
        self.entity_rows = self._registry()

    def _registry(self):
        """Split names at alias boundaries. Industry IDs carry their own snapshot date."""
        by_entity = defaultdict(list)
        for a in self._aliases:
            by_entity[a["entity_id"]].append(a)
        result = []
        for row in self._records:
            start, end = row.get("valid_from"), row.get("valid_to")
            start_points = {start}
            history = by_entity[row["entity_id"]]
            for a in history:
                for d in (a.get("valid_from"), a.get("valid_to")):
                    if d and (not start or d > start) and (not end or d < end):
                        start_points.add(d)
            bounds = sorted(start_points, key=lambda v: v or "")
            for lo, hi in zip(bounds, bounds[1:] + [end]):
                entry = dict(row, valid_from=lo, valid_to=hi)
                names = set(row.get("aliases") or [])
                names.update(a["alias"] for a in history if _active(a, lo or ""))
                entry["aliases"] = sorted(names)
                stock = self._stocks(lo).get(row["stock_id"], {}) if lo and row.get("stock_id") else {}
                entry.update({k + "_id": stock.get(k + "_id") for k in LEVELS})
                entry["industry_as_of_date"] = lo if any(entry[k + "_id"] for k in LEVELS) else None
                result.append(entry)
        return result

    @lru_cache(maxsize=12)
    def _stocks(self, day):
        return {r["stock_id"]: r for r in self.provider.get_stock_registry(day)}

    @lru_cache(maxsize=12)
    def _lookup(self, day):
        stocks = self._stocks(day)
        issuers, aliases, stock_labels = defaultdict(set), defaultdict(set), defaultdict(set)
        mention_labels = set()
        for sid, stock in stocks.items():
            eid = stock.get("entity_id")
            if eid:
                issuers[eid].add(sid)
            for label in (sid, stock.get("symbol"), (stock.get("symbol") or "").split(".")[0],
                          stock.get("stock_name"), stock.get("company_legal_name")):
                _add(stock_labels, label, sid)
                if label and label != sid:
                    mention_labels.add(_key(label))
        for record in self.entity_rows:
            if not _active(record, day):
                continue
            eid, sid = record["entity_id"], record.get("stock_id")
            if sid and sid not in stocks:
                continue
            for label in [record["canonical_name"], *(record.get("aliases") or [])]:
                _add(aliases, label, eid)
                if label:
                    mention_labels.add(_key(label))
            _add(aliases, eid, eid)
        for a in self._aliases:
            if _active(a, day) and a["entity_id"] in issuers:
                _add(aliases, a["alias"], a["entity_id"])
                mention_labels.add(_key(a["alias"]))
        etfs = defaultdict(set)
        for row in self.provider.get_etf_registry(day):
            for label in (row["etf_id"], row["etf_id"].split(".")[0], row["etf_name"]):
                _add(etfs, label, row["etf_id"])
        industry = defaultdict(set)
        for row in self.provider.get_industries(day):
            for label in (row["industry_id"], row["industry_name"]):
                if label:
                    industry[row["industry_level"], _key(label)].add(row["industry_id"])
        return (issuers, aliases, stock_labels, _matcher(mention_labels), industry, etfs, _matcher(etfs))

    def resolve(self, fact, day):
        day = str(day)[:10]
        issuers, aliases, stock_labels, match, industries, etfs, etf_pattern = self._lookup(day)
        text = _key(" ".join(s["quote"] for s in fact.get("spans", [])))
        labels = list(dict.fromkeys(fact.get("target_labels") or []))
        level = fact.get("level_hint")
        reason = fact.get("reason")
        mentioned, stocks, products, candidates = set(), set(), set(), set()
        for m in etf_pattern.finditer(text):
            rows = etfs[m.group()]
            (products if len(rows) == 1 else candidates).update(rows)
        # ETF-specific names can contain other entity names. The product is
        # retained as a mention but the nested name alone is not issuer evidence.
        clean = etf_pattern.sub(" ", text)
        for m in match.finditer(clean):
            name = m.group()
            eids, sids = aliases.get(name, set()), stock_labels.get(name, set())
            possible = set(sids)
            for eid in eids:
                possible.update(issuers.get(eid, set()))
            common_industry_label = any((lev, name) in industries for lev in LEVELS)
            explicit_stock = level == "stock" and name in {_key(label) for label in labels}
            if common_industry_label and not explicit_stock:
                # "工业机器人产量" uses the industry noun, even though a separate
                # listed issuer is literally named 机器人. Keep the ambiguity.
                candidates.update(eids | possible)
            elif len(eids) > 1 or len(possible) > 1:
                candidates.update(eids | possible)
            else:
                mentioned.update(eids)
                stocks.update(possible)
        targets = set()
        missing = []
        direct_unlisted = set()
        unlisted_ids = {r["entity_id"] for r in self.entity_rows if _active(r, day)
                        and r.get("is_listed") is False
                        and r.get("entity_type") in {"unlisted_company", "company_group", "corporate_group", "enterprise_group"}}
        for label in labels:
            key = _key(label)
            named_entities = aliases.get(key, set())
            if len(named_entities) == 1 and not stock_labels.get(key):
                direct_unlisted.update(named_entities & unlisted_ids)
            if level == "stock":
                entities = aliases.get(key, set())
                options = set(stock_labels.get(key, set()))
                for entity in entities:
                    options.update(issuers.get(entity, set()))
                if len(options) == 1 and len(entities) <= 1:
                    targets.update(options)
                else:
                    missing.append(label)
                    candidates.update(options | entities)
            elif level in LEVELS:
                options = industries.get((level, key), set())
                if len(options) == 1:
                    targets.update(options)
                else:
                    missing.append(label)
                    candidates.update(options)
        if level == "market":
            context = _key(fact.get("summary", "") + " " + text)
            foreign_or_local = re.search(r"(?:英国|日本|美国|沙特|海湾|东部地区|中部地区|西部地区|东北地区)", context)
            domestic = re.search(r"(?:全国|我国|全市场|中国央行|中国人民银行|中国证监会|A股市场|境内资本市场|国家统计局)", context, re.I)
            economic = re.search(r"(?:利率|贷款|降准|流动性|货币|逆回购|监管|政策|消费|投资|就业|失业|GDP|通胀|交易制度|股市|证券市场)", context, re.I)
            if labels == ["中国A股"] and not foreign_or_local and (
                    fact.get("market_series") in CN_SERIES or (domestic and economic)):
                targets.add("CN_A")
            else:
                reason = reason or "缺少中国全市场的直接经济作用依据"
        roles = fact.get("etf_roles") or {}
        raw_etf_labels = set()
        for product, role in roles.items():
            verified = etfs.get(_key(product), set())
            if product not in products:
                ticker = re.escape(product.split(".")[0])
                term = re.compile(rf"[^，。；、：:（）()\n]{{0,25}}?ETF[^，。；、：（）()\n]{{0,12}}[（(]{ticker}(?:\.[A-Z]+)?[）)]", re.I)
                for span in fact.get("spans", []):
                    raw_etf_labels.update(m.group() for m in term.finditer(span["quote"]))
            # Require a dated catalog match and a literal name/code in the source.
            if product in verified and product in products and role == "industry_reference" and not targets and level in LEVELS:
                direct = [r for r in self.provider.get_etf_industry_exposures(product, day)
                          if r["relation_type"] == "tracks_industry_index" and r["evidence_level"] == "verified"]
                ids = {r["industry_id"] for r in direct
                       if r["industry_id"] in industries.get((level, _key(r["industry_id"])), set())}
                if len(ids) == 1 and not labels:
                    targets.update(ids)
                else:
                    candidates.update(ids)
        if missing:
            candidates.update(targets)
            targets.clear()
            reason = "目标缺少唯一的当日参考证据：" + "、".join(missing)
        if level == "stock" and targets:
            stocks.update(targets)
        for sid in stocks:
            eid = self._stocks(day)[sid].get("entity_id")
            if eid:
                mentioned.add(eid)
        if not targets:
            level = None
            reason = reason or ("产品自身事件，无直接行业或股票目标" if "product_activity" in roles.values()
                                else "缺少直接经济对象或参考数据无法消除歧义")
        from .routing import allows_domestic_scope
        if not allows_domestic_scope(fact):
            candidates.update(targets)
            targets.clear()
            level = None
            reason = "明确的境外直接经济对象缺少对境内目标的直接影响依据"
        return dict(scope_level=level, scope_targets=sorted(targets), mentioned_entity_ids=sorted(mentioned),
                    mentioned_stock_ids=sorted(stocks), mentioned_etf_ids=sorted(products),
                    unverified_etf_labels=sorted(raw_etf_labels),
                    direct_unlisted_entity_ids=sorted(direct_unlisted),
                    candidates=sorted(candidates), reason=reason or "经复核的信息对象与对应日期的参考数据匹配",
                    evidence_level="derived" if targets else ("candidate" if candidates else "insufficient"))

    def relevant_etfs(self, fact, resolution, day):
        day = str(day)[:10]
        links = {}
        for product in resolution["mentioned_etf_ids"]:
            role = (fact.get("etf_roles") or {}).get(product, "incidental_mention")
            links[product, "explicit_mention", role, None] = dict(etf_id=product, as_of_date=day,
                relation_type="explicit_mention", evidence_level="verified", role=role, industry_id=None,
                target_industry_id=None, matched_industry_id=None, match_basis="explicit_mention",
                evidence=" | ".join(s["quote"] for s in fact["spans"]))
        if resolution["scope_level"] in LEVELS:
            for iid in resolution["scope_targets"]:
                matched = iid
                visited = set()
                while matched and matched not in visited:
                    visited.add(matched)
                    for r in self.provider.get_industry_etfs(matched, day):
                        if matched != iid and (r["relation_type"] not in ("tracks_industry_index", "thematic_overlap")
                                or r["evidence_level"] not in ("verified", "derived")
                                or r.get("etf_type") not in ("industry", "thematic")):
                            continue
                        key = (r["etf_id"], r["relation_type"], "relevant_etf", iid)
                        # Walk towards the root. The closest matching industry
                        # supplies the reason for this ETF, relation and target.
                        links.setdefault(key, dict(etf_id=r["etf_id"], industry_id=iid, target_industry_id=iid,
                            matched_industry_id=matched, as_of_date=day, relation_type=r["relation_type"],
                            evidence_level=r["evidence_level"], role="relevant_etf", evidence=r["evidence"],
                            match_basis="direct_industry" if matched == iid else "ancestor_industry"))
                    parent = self.provider.get_industry_parent(matched, day)
                    matched = parent["industry_id"] if parent and parent["industry_level"] in LEVELS else None
        return list(links.values())
