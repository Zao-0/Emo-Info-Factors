from tools.scope_news.routing import allows_domestic_scope, classify_record, classify_route


def routed_fact(text, labels=(), level=None, **kwargs):
    return dict(summary=text, target_labels=list(labels), level_hint=level, spans=[{"quote": text}], **kwargs)


def test_foreign_indicator_and_china_channel_have_distinct_routes():
    china_bank = dict(scope_level="industry_l1", scope_targets=["sw:2021:480000"])
    foreign = routed_fact("美国银行业贷款增长。", ["银行"], "industry_l1")
    assert not allows_domestic_scope(foreign)
    assert classify_route(foreign, china_bank)["route_status"] == "OUT_OF_UNIVERSE"
    # The source's nationality and the direct economic object are independent.
    for statement in ["据美国媒体报道，我国银行业贷款增长。", "美国对中国出口计算芯片实施许可证限制。"]:
        fact = routed_fact(statement, ["银行"] if "银行" in statement else ["半导体"], "industry_l1")
        assert allows_domestic_scope(fact)
    unknown = routed_fact("美国银行业贷款增长，中国市场也受到关注。", ["银行"], "industry_l1")
    assert classify_route(unknown, china_bank)["route_status"] == "NEEDS_REVIEW"


def test_etf_and_unlisted_routes_depend_on_direct_object():
    fact = routed_fact("机器人ETF获得资金净流入。", etf_roles={"159530.SZ": "product_activity"})
    assert classify_route(fact, {})["route_status"] == "MARKET_OBSERVATION"
    fact = routed_fact("华为发布企业自身的产品进度。", ["华为"])
    assert classify_route(fact, {"direct_unlisted_entity_ids": ["org:huawei"]})["route_status"] == "OUT_OF_UNIVERSE"
    assert classify_route(fact, {"mentioned_entity_ids": ["org:huawei"]})["route_status"] == "NEEDS_REVIEW"
    assert classify_route(fact, {"scope_level": "industry_l2", "scope_targets": ["evidence-backed-industry"]})["route_status"] == "MAPPED"


def test_document_disposition_preserves_facts_and_requires_a_boring_reason():
    incomplete = {"boring": True}
    assert classify_record(incomplete, [])["route_status"] == "NEEDS_REVIEW"
    reviewed = {**incomplete, "extraction_review_reason": "只有栏目入口提示"}
    assert classify_record(reviewed, [])["route_status"] == "BORING"
    assert classify_record(reviewed, [{"route_status": "NEEDS_REVIEW"}])["route_status"] == "NEEDS_REVIEW"


def test_issuer_overseas_operating_metric_with_pronoun_quote_remains_stock_scope():
    fact = routed_fact("炬芯科技2025年境外营收3.89亿元，同比增长44.13%，毛利率45.74%。",
                       ["炬芯科技"], "stock")
    fact["spans"] = [{"quote": "同期，其在境外营收3.89亿元，同比增长44.13%；毛利率45.74%，海外市场潜力持续释放。"}]
    resolved = {"scope_level": "stock", "scope_targets": ["stk_29f044437c3f3af1eee67069"]}
    assert allows_domestic_scope(fact)
    assert classify_route(fact, resolved)["route_status"] == "MAPPED"
    # An incidental issuer and a foreign industry remain distinct objects.
    unrelated = routed_fact("美国银行业营收3.89亿元，炬芯科技评论市场潜力。", ["炬芯科技"], "stock")
    assert not allows_domestic_scope(unrelated)
    assert classify_route(unrelated, resolved)["route_status"] == "OUT_OF_UNIVERSE"


def test_global_first_is_comparative_not_global_market_scope():
    for comparative in ("全球首个", "全球第一个"):
        fact = routed_fact("国家药监局发布我国" + comparative + "脑机接口医疗器械标准。",
                           ["脑机接口医疗器械"], "industry_l3")
        assert allows_domestic_scope(fact)
        assert classify_route(fact, {"reason": "缺少唯一行业节点"}) == {
            "route_status": "NEEDS_REVIEW", "route_reason": "缺少唯一行业节点"}
    global_market = routed_fact("全球脑机接口市场规模预计增长。", ["全球脑机接口市场"], "industry_l3")
    assert not allows_domestic_scope(global_market)
