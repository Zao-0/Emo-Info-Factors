"""High-precision exclusion rules for promotional CLS detail records."""
from __future__ import annotations

import re


PUBLIC_EDUCATION = re.compile(
    r"投教|投资者教育|防非(?:宣传)?|反洗钱|普法|公益宣传|宪法宣传周|"
    r"来！?聊聊ETF|定投大爆料|ETF投资问答|股市新手篇|我是股东|"
    r"作品展播|热线问答|投保制度|适当性管理"
)
BRANDED_AUTHOR = re.compile(
    r"证券|基金|银行|保险|产险|投教|交易所|中证报价|资本市场"
)
EVENT_PROMO = re.compile(
    r"诚邀报名|火热征集|立即报名|报名请扫|案例征集|活动预告|"
    r"(?:论坛|峰会|大会|沙龙).{0,24}(?:报名|定档|招募)|"
    r"(?:大赛|挑战赛).{0,24}(?:报名|战报|收官|开启)"
)
DIRECT_PROMO = re.compile(
    r"添加微信.{0,32}咨询|关注微信公众号【?财联社早知道】?|"
    r"财联社VIP专属打造|扫码.{0,24}(?:报名|申报|领取|获取模板)|"
    r"立即登录.{0,30}APP.{0,20}报名"
, re.I)
BRAND_PR = re.compile(
    r"荣获|斩获|再获权威认可|蝉联|品牌焕新|战略升级|"
    r"彰显专业价值|引领.{0,16}新体验|树立.{0,16}新标杆|"
    r"领跑.{0,16}赛道|财富机遇|获奖|奖项"
)


def classify_promotional(article: dict) -> str | None:
    """Return an exclusion category only when evidence is specific and strong."""
    title = str(article.get("title") or "")
    brief = str(article.get("brief") or "")
    body = str(article.get("content") or "")
    text = "\n".join((title, brief, body))
    author = str((article.get("author") or {}).get("name") or "")
    column = article.get("column") or {}
    contributed = column.get("columnID") == 2

    if DIRECT_PROMO.search(text):
        return "commercial_solicitation"
    if EVENT_PROMO.search(title + "\n" + brief) and re.search(
        r"报名|征集|申报|参与|赛事|论坛|大会", text
    ):
        return "event_or_contest_promotion"
    if contributed and PUBLIC_EDUCATION.search(title + "\n" + brief) and (
        BRANDED_AUTHOR.search(author) or re.search(r"深交所|上交所|北交所", brief)
    ):
        return "public_service_or_investor_education"
    if contributed and BRAND_PR.search(title + "\n" + brief) and (
        BRANDED_AUTHOR.search(author) or not author
    ):
        return "brand_advertorial"
    return None
