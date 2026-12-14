import unittest

from tools.scope_news.mapping import ScopeMapper


class FixtureReference:
    def get_entity_records(self):
        return [dict(entity_id=f"issuer:{i}", stock_id=f"stock:{i}", entity_type="listed_company",
                     is_listed=True, canonical_name=name, aliases=[name], valid_from="2025-01-01",
                     valid_to=None, source="fixture", evidence="identity") for i, name in enumerate(("甲公司", "乙公司"))]

    def get_entity_aliases(self):
        return [dict(entity_id="issuer:0", alias="Alpha Co.", valid_from="2025-10-01", valid_to="2026-01-01"),
                *[dict(entity_id=f"issuer:{i}", alias="同名企业", valid_from="2025-01-01", valid_to=None)
                  for i in range(2)]]

    def get_stock_registry(self, day):
        if day < "2025-01-01":
            return []
        return [dict(stock_id=f"stock:{i}", entity_id=f"issuer:{i}", symbol=f"90000{i}.SH",
                     stock_name=name, company_legal_name=None, industry_l1_id="sw:1")
                for i, name in enumerate(("甲公司", "乙公司"))]

    def get_etf_registry(self, day):
        return [dict(etf_id="500001.SH", etf_name="甲公司行业ETF")]

    def get_industries(self, day):
        return [dict(industry_id=f"sw:{i}", industry_name=name, industry_level="industry_l1")
                for i, name in enumerate(("银行", "电子"))]

    def get_industry_etfs(self, industry, day):
        return [dict(etf_id="500001.SH", relation_type="thematic_overlap", evidence_level="derived", evidence="fixture")]

    def get_industry_parent(self, industry, day):
        return None

    def get_etf_industry_exposures(self, etf, day):
        return [dict(industry_id="sw:1", relation_type="candidate", evidence_level="candidate")]


class ScopeMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapper = ScopeMapper(FixtureReference())

    def resolve(self, text, labels, level, *, day="2025-12-31", **kwargs):
        fact = dict(summary=text, spans=[dict(quote=text)], target_labels=labels, level_hint=level, **kwargs)
        return self.mapper.resolve(fact, day)

    def test_two_direct_issuers_and_one_level(self):
        row = self.resolve("甲公司与乙公司成立合资企业", ["甲公司", "乙公司"], "stock")
        self.assertEqual((row["scope_level"], row["scope_targets"]), ("stock", ["stock:0", "stock:1"]))
        self.assertEqual(row["mentioned_entity_ids"], ["issuer:0", "issuer:1"])

    def test_alias_date_and_ambiguity(self):
        self.assertEqual(self.resolve("Alpha Co.扩产", ["Alpha Co."], "stock")["scope_targets"], ["stock:0"])
        for text, day in (("Alpha Co.扩产", "2026-01-01"), ("甲公司上市", "2024-12-31")):
            self.assertIsNone(self.resolve(text, [text[:-2]], "stock", day=day)["scope_level"])
        ambiguous = self.resolve("同名企业与甲公司签约", ["同名企业", "甲公司"], "stock")
        self.assertIsNone(ambiguous["scope_level"])
        self.assertTrue({"stock:0", "stock:1"} <= set(ambiguous["candidates"]))

    def test_unlisted_group_and_no_spurious_ticker(self):
        for name, expected in (("OPENAI", "private:openai_group"), ("Huawei", "group:huawei")):
            row = self.resolve(name + " 宣布研发进展", [name], None)
            self.assertEqual(row["mentioned_entity_ids"], [expected])
            self.assertEqual(row["mentioned_stock_ids"], [])
            self.assertIsNone(row["scope_level"])
        # The source's direct industry-policy targets can span two industries.
        text = "华为介绍支持银行和电子行业的政策"
        row = self.resolve(text, ["银行", "电子"], "industry_l1")
        self.assertEqual(row["scope_targets"], ["sw:0", "sw:1"])

    def test_auxiliary_etf_never_implies_direct_issuer_or_industry(self):
        text = "甲公司行业ETF发生大额净赎回"
        fact = dict(summary=text, spans=[dict(quote=text)], target_labels=[], level_hint=None,
                    etf_roles={"500001.SH": "product_activity"})
        row = self.mapper.resolve(fact, "2025-12-31")
        self.assertIsNone(row["scope_level"])
        self.assertEqual(row["mentioned_stock_ids"], [])
        self.assertEqual(self.mapper.relevant_etfs(fact, row, "2025-12-31")[0]["role"], "product_activity")
        fact.update(level_hint="industry_l1", etf_roles={"500001.SH": "industry_reference"})
        self.assertIsNone(self.mapper.resolve(fact, "2025-12-31")["scope_level"])

    def test_industry_noun_also_registered_as_stock_name(self):
        class SameName(FixtureReference):
            def get_stock_registry(self, day):
                return [dict(stock_id="s", entity_id="e", symbol="900000.SH", stock_name="机器人")]

            def get_industries(self, day):
                return [dict(industry_id="i", industry_name="机器人", industry_level="industry_l3")]

        text = "工业机器人产量增长"
        fact = dict(summary=text, spans=[dict(quote=text)], target_labels=["机器人"], level_hint="industry_l3")
        row = ScopeMapper(SameName()).resolve(fact, "2026-10-30")
        self.assertEqual(row["scope_targets"], ["i"])
        self.assertEqual(row["mentioned_stock_ids"], [])
        self.assertIn("s", row["candidates"])

    def test_domestic_market_requires_economic_evidence(self):
        for text in ("日本央行下调利率", "东北地区投资下降", "全国天气转凉"):
            self.assertIsNone(self.resolve(text, ["中国A股"], "market")["scope_level"])
        row = self.resolve("中国央行宣布全面降准", ["中国A股"], "market")
        self.assertEqual(row["scope_targets"], ["CN_A"])

    def test_ancestor_theme_keeps_nearest_evidence_per_direct_target(self):
        class Tree(FixtureReference):
            def get_industry_parent(self, industry, day):
                if industry in ("机器人", "工控设备"):
                    return dict(industry_id="自动化设备", industry_level="industry_l2")
                return None

            def get_industry_etfs(self, industry, day):
                theme = dict(etf_id="robot_etf", relation_type="thematic_overlap", etf_type="thematic",
                             evidence_level="derived", evidence="index methodology")
                if industry == "工控设备":
                    return [theme]
                if industry == "自动化设备":
                    return [theme, dict(theme, etf_id="broad", etf_type="broad_market"),
                            dict(theme, etf_id="exposure", relation_type="industry_exposure"),
                            dict(theme, etf_id="uncertain", evidence_level="candidate")]
                return []

        mapper = ScopeMapper(Tree())
        row = dict(scope_targets=["机器人", "工控设备"], scope_level="industry_l3", mentioned_etf_ids=[])
        links = mapper.relevant_etfs({}, row, "2025-12-31")
        self.assertEqual([(l["etf_id"], l["target_industry_id"], l["matched_industry_id"], l["match_basis"])
                          for l in links], [("robot_etf", "机器人", "自动化设备", "ancestor_industry"),
                                            ("robot_etf", "工控设备", "工控设备", "direct_industry")])
