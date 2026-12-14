from types import SimpleNamespace
import re

import pytest

from tools.info_factor_demo.review_emotion import Review
from tools.info_factor_demo.review_news_scopes import bare_move_allowed


@pytest.mark.parametrize("platform,label,expected", [
    ("xueqiu", "白酒", {"行业/881273", "概念/885525"}),
    ("xueqiu", "白酒板块", {"行业/881273"}),
    ("eastmoney_guba", "白酒概念", {"概念/885525"}),
    ("eastmoney_guba", "机器人", {"300024.SZ"}),
    ("xueqiu", "机器人", {"行业/示例", "概念/示例"}),
])
def test_social_scope_name_depends_on_platform_and_explicit_suffix(platform, label, expected):
    day = "2026-11-02"
    review = Review.__new__(Review)
    review.single_scope = True
    review.audit = {}
    review.accepted = {}
    review.shared_names = {day: {
        "白酒": {"行业": {"行业/881273"}, "概念": {"概念/885525"}},
        "机器人": {"行业": {"行业/示例"}, "概念": {"概念/示例"}},
    }}
    targets = SimpleNamespace(stock_labels={"机器人": {"300024.SZ"}})
    clause = "看好" + label
    initial = [("STANCE", 1., clause, ("unqualified_theme", "待判", "裸主题词", label))]
    rows = review.resolve(initial, clause, targets, platform + ":posts:example", "", 0, day)
    assert {r[3][1] for r in rows} == expected
    assert {r[1] for r in rows} == {1.}


def test_issuer_is_not_a_generic_industry_from_a_provider_concept_suffix():
    day = "2026-11-02"
    review = Review.__new__(Review)
    review.single_scope, review.audit, review.accepted = True, {}, {}
    review.shared_names = {day: {"宁德时代": {"概念": {"概念/885789"}}}}
    targets = SimpleNamespace(stock_labels={"宁德时代": {"300750.SZ"}})
    existing = [("STANCE", -1., "看空宁德时代", ("self", "300750.SZ", "原文证券代码", "宁德时代"))]
    assert review.resolve(existing, "看空宁德时代", targets, "xueqiu:posts:example", "", 0, day) == existing
    uncertain = [("STANCE", -1., "看空宁德时代", ("unqualified_theme", "待判", "裸主题词", "宁德时代"))]
    guba = review.resolve(uncertain, "看空宁德时代", targets, "eastmoney_guba:posts:example", "", 0, day)
    assert {r[3][1] for r in guba} == {"300750.SZ"}


@pytest.mark.parametrize("text,allowed", [
    ("A股午盘，机器人走强。", True),
    ("A股午盘，机器人走强，证券简称机器人（300024.SZ）。", False),
])
def test_financial_news_generic_robot_depends_on_local_issuer_evidence(text, allowed):
    pattern = re.compile(r"(?P<name>机器人)(?P<move>走强)")
    targets = SimpleNamespace(names={"机器人": {"300024.SZ"}})
    assert bare_move_allowed({"headline": text}, text, pattern.search(text), targets, allow_homonym=True) == allowed
