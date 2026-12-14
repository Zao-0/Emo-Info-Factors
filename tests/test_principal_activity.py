import unittest
from entity_graph.business_notes import principal_notes
from entity_graph.principal_activity_admit import statement_rejection,document_identity

class PrincipalActivityTests(unittest.TestCase):
    name='示例科技股份有限公司'

    def notes(self,text):
        pages=['']*21+['三、公司基本情况'+self.name+'（以下简称本公司）。'+text+'四、财务报表编制基础']
        return [s for b in principal_notes(pages,self.name) for s in b['statements']]

    def test_consolidated_activity_retains_collective_subject(self):
        rows=self.notes('本公司及其子公司（以下合称本集团）主要从事电子器件的生产及销售。')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['reporting_scope'],'issuer_and_subsidiaries')

    def test_issuer_without_explicit_boundary_remains_unspecified(self):
        rows=self.notes('本公司属电子行业。主要经营活动为电子器件的研发、生产及销售。')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['reporting_scope'],'issuer_reported_scope_unspecified')

    def test_named_company_suffix_is_never_stripped(self):
        self.assertFalse(self.notes('另外，示例苏州分公司主要从事电子器件生产和销售。'))

    def test_permitted_business_and_prospective_activity_are_not_revenue(self):
        self.assertFalse(self.notes('本公司经营范围为：电子器件生产和销售。'))
        self.assertIsNotNone(statement_rejection({'activity':'电子器件的销售（具体内容以许可证为准）'}))
        self.assertIsNotNone(statement_rejection({'activity':'电子器件生产和销售，同时布局电池业务'}))

    def test_group_without_definition_is_not_assumed_to_be_issuer_group(self):
        self.assertFalse(self.notes('本集团主要从事电子器件的生产和销售。'))

    def test_regional_and_historical_split_descriptions_not_activities(self):
        self.assertFalse(self.notes('公司主要经营区域在上海，提供港口服务。'))
        self.assertIsNotNone(statement_rejection({'activity':'电子器件生产和销售，新设公司主要经营软件；分立后资本不变'}))

    def test_document_join_requires_exact_issuer_and_security(self):
        p=[self.name+'2022年年度报告 股票代码：600001']
        self.assertTrue(document_identity(p,self.name,'600001'))
        self.assertFalse(document_identity(p,self.name,'600002'))
        self.assertFalse(document_identity(p,'其他公司','600001'))

    def test_truncated_statement_and_outside_note_not_admitted(self):
        self.assertFalse(self.notes('本公司主要从事电子器件生产和销售及。'))
        p=['']*21+[self.name+'（本公司）。本公司主要从事电子器件生产和销售。']
        self.assertFalse(principal_notes(p,self.name))

if __name__=='__main__':unittest.main()
