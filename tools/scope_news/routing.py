"""Route directly supported economic objects within the domestic equity universe."""
import re
import unicodedata


_FOREIGN = re.compile(
    r"美国|英国|日本|沙特|海湾(?:国家|地区)?|欧洲|欧盟|泰国|越南|印度|俄罗斯|德国|澳大利亚|"
    r"加拿大|韩国|法国|意大利|巴西|墨西哥|新加坡|以色列|伊朗|中东|美联储|美股|日股|"
    r"阿根廷|新西兰|马来西亚|印度尼西亚|印尼|菲律宾|柬埔寨|孟加拉国|巴基斯坦|"
    r"挪威|芬兰|丹麦|瑞典|瑞士|荷兰|比利时|爱尔兰|西班牙|葡萄牙|土耳其|南非|"
    r"美债|英债|欧洲央行|OPEC|GCC|全球|海外"
)
_DOMESTIC = re.compile(r"中国(?:境内|大陆|企业|市场|银行业|央行|人民银行|海关|证监会)|我国|境内A股|A股市场|国家统计局")
_CHINA_CHANNEL = re.compile(
    r"(?:对华|对中国|向中国|从中国)(?:出口|进口|供货|交付|投资|销售|采购|征收|加征|实施)|"
    r"中国.{0,8}(?:进口商|出口商|企业|客户)(?:将|已经|须|需|获得|收到|支付|采购)|原产于中国|对华反倾销"
)
_SOURCE = re.compile(r"(?:据|援引)(?:美国|英国|日本|德国|海外)(?:媒体|通讯社|报纸|记者)(?:报道|消息)?")
_PURE_PRICE = re.compile(r"(?:指数|板块|股价|期价|价格|金价|油价|汇率).{0,12}(?:上涨|下跌|涨幅|跌幅|收涨|收跌|报收|走高|走低)")
_GLOBAL_COMPARATIVE = re.compile(r"全球(?=首(?:个|次|例|款|台|创)|第一(?:个|次|例|款|台))")
_ISSUER_METRIC = r"(?:营收|营业收入|收入|毛利率|净利润|营业利润|净利率)"
_OWN_METRIC_CONTEXT = (
    r"(?:(?:的|在|业务|地区|境外|海外|全球|国内|境内|合并|20\d{2}年|"
    r"上半年|下半年|全年|前[一二三四1-4]季度|第[一二三四1-4]季度)|"
    + _FOREIGN.pattern + r")*"
)


def _text(value):
    return unicodedata.normalize("NFKC", value or "").strip()


def _quotes(fact):
    return " ".join(_text(s.get("quote")) for s in fact.get("spans", ())
                    if s.get("relation", "primary") not in {"partial_support", "identity_only", "incidental_mention"})


def _issuer_operating_metric(fact, labels, claim, cited):
    """A firm's overseas revenue remains its own metric, including pronoun quotes."""
    if fact.get("level_hint") != "stock" or len(labels) != 1 or not labels[0]:
        return False
    label = re.escape(labels[0])
    numeric_metric = _ISSUER_METRIC + r"\s*(?:为|达|达到|实现)?\s*[-+]?\d"
    summary = re.match(label + _OWN_METRIC_CONTEXT + numeric_metric, claim)
    # Require an ownership phrase in the evidence. A company's comment on a
    # foreign industry's revenue does not satisfy this pattern.
    evidence = re.search(r"(?:^|[,，。;；\s])(?:" + label + r"|本公司|公司|其)"
                         + _OWN_METRIC_CONTEXT + numeric_metric, cited)
    return bool(summary and evidence)


def _foreign_scope(fact):
    """A foreign speaker/market mention alone says nothing about the direct object."""
    labels = [_text(x) for x in fact.get("target_labels", ())]
    quoted = _GLOBAL_COMPARATIVE.sub("", _SOURCE.sub("", _quotes(fact)))
    claim = _GLOBAL_COMPARATIVE.sub("", _SOURCE.sub("", _text(fact.get("summary"))))
    cited = quoted or claim
    if _CHINA_CHANNEL.search(cited):
        return "mixed"  # A domestic object still needs positive support from the mapper.
    if any(_FOREIGN.search(label) for label in labels):
        return "foreign"
    if _issuer_operating_metric(fact, labels, claim, cited):
        return "domestic_candidate"
    # A verified stock may act abroad. Preserve an explicitly attributed issuer
    # action, while a foreign indicator and an incidental issuer remain separate.
    if fact.get("level_hint") == "stock" and any(
        label and re.search(re.escape(label) + r"(?:[（(][^）)]{1,14}[）)])?[\s，,:：]*(?:宣布|披露|表示|发布|签署|拟|在|与|获得|收到|将|完成|投资|向|于)", cited)
        for label in labels
    ):
        return "domestic_candidate"
    if _FOREIGN.search(cited):
        if _DOMESTIC.search(cited):
            return "mixed" if _DOMESTIC.search(claim) and not _FOREIGN.search(claim) else "uncertain"
        return "foreign" if _FOREIGN.search(claim) or not claim else "uncertain"
    return "unspecified"


def allows_domestic_scope(fact):
    return _foreign_scope(fact) not in {"foreign", "uncertain"}


def classify_route(fact, resolution):
    jurisdiction = _foreign_scope(fact)
    roles = (fact.get("etf_roles") or {}).values()
    if jurisdiction == "foreign":
        return dict(route_status="OUT_OF_UNIVERSE", route_reason="原文的直接对象是海外或全球主体，缺少中国境内直接对象证据")
    if jurisdiction == "uncertain":
        return dict(route_status="NEEDS_REVIEW", route_reason="跨境上下文未明确指向境内直接对象，需核对所指市场")
    if "product_activity" in roles and ("industry_reference" not in roles or not resolution.get("scope_targets")):
        return dict(route_status="MARKET_OBSERVATION", route_reason="ETF 产品自身交易、资金或产品事项，记作市场观察")
    if resolution.get("scope_level") and resolution.get("scope_targets"):
        return dict(route_status="MAPPED", route_reason=resolution.get("reason") or "已获得直接对象的有效参考证据")
    if resolution.get("direct_unlisted_entity_ids"):
        return dict(route_status="OUT_OF_UNIVERSE", route_reason="直接对象是经核实的未上市企业，未取得可直接定位到境内行业或证券的证据")
    if _PURE_PRICE.search(_text(fact.get("summary"))) and not fact.get("level_hint") and not resolution.get("candidates"):
        return dict(route_status="MARKET_OBSERVATION", route_reason="价格或交易观察具有信息量，尚无可归属的经济主体")
    return dict(route_status="NEEDS_REVIEW", route_reason=resolution.get("reason") or fact.get("reason") or "直接对象或范围尚未核实")


def classify_record(record, facts):
    """One document can contain facts with different routes. Fact routes stay intact."""
    routes = {f.get("route_status") for f in facts} - {None}
    if routes:
        for status in ("MAPPED", "NEEDS_REVIEW", "MARKET_OBSERVATION", "OUT_OF_UNIVERSE"):
            if status in routes:
                return dict(route_status=status, route_reason="所含事实的路由：" + "、".join(sorted(routes)))
    reason = record.get("extraction_review_reason")
    if not facts and record.get("boring") and reason:
        return dict(route_status="BORING", route_reason=reason)
    return dict(route_status="NEEDS_REVIEW", route_reason=reason or "尚无可核对的经济断言或已审核无信息原因")
