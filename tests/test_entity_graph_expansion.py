import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from entity_graph.cninfo_parse import parse as parse_report, risk_names
from entity_graph.sources import SourceCache
from entity_graph.production import BASE,read
from entity_graph.shareholders import extract
from entity_graph.announcement_titles import report_year_from_title
from entity_graph.release import ownership_cycles,legal_name_audit_key

def parse(row,item,pages):
    return parse_report(row,item,['2023年年度报告摘要\n'+pages[0],*pages[1:]])


class ExpansionTests(unittest.TestCase):
    def row(self):
        return {'source_key':'example','announcementId':'123','adjunctUrl':'finalpage/2024-04-01/123.PDF','report_year':2023}

    def item(self,code='600001',name='示例股份'):
        return {'entity_id':'ent_example','seed':{'symbol':code,'name':name}}

    def test_symbol_alone_cannot_merge_forwarded_subsidiary_report(self):
        r=parse(self.row(),self.item('601318','中国平安'),['平安银行股份有限公司\n证券代码 000001\n平安银行\n本报告附件关联 601318'])
        self.assertEqual(r['identity_admission'],'unresolved')
        self.assertIn('dated_issuer_short_name_not_corroborated_on_front_pages',r['unresolved_reasons'])

    def test_index_title_cannot_override_original_document_kind(self):
        r=parse_report(self.row(),self.item(),['2023年年度报告\n示例股份有限公司\n600001'])
        self.assertIn('document_is_not_the_indexed_annual_summary',r['unresolved_reasons'])

    def test_current_catalog_short_name_is_not_historical_risk_evidence(self):
        row=self.row();row['secName']='*ST示例'
        r=parse(row,self.item(),['示例股份有限公司\n证券代码：600001\n证券简称：示例股份'])
        self.assertEqual(r['identity_admission'],'supported')
        self.assertEqual(r['risk_warning_names'],[])

    def test_risk_short_name_stops_at_pdf_line_boundary(self):
        self.assertEqual(risk_names(['公司代码：600079 公司简称：ST 人福\n人福医药集团股份公司\n2025年年度报告摘要']),['ST人福'])

    def test_official_limited_company_name_does_not_require_mainland_share_form(self):
        r=parse(self.row(),self.item('600941','中国移动'),['中国移动有限公司\n公司简称：中国移动\n股票代码：600941'])
        self.assertEqual(r['legal_name'],'中国移动有限公司')
        self.assertEqual(r['identity_admission'],'supported')

    def test_two_character_issuer_legal_name(self):
        r=parse(self.row(),self.item('000938','紫光股份'),['紫光股份有限公司 2023年度报告摘要\n证券代码000938'])
        self.assertEqual(r['legal_name'],'紫光股份有限公司')

    def test_adjacent_ah_security_table_cells_keep_numeric_boundaries(self):
        r=parse(self.row(),self.item('600028','中国石化'),['中国石油化工股份有限公司\n股票简称 中国石化\n股票代码 600028 00386'])
        self.assertEqual(r['identity_admission'],'supported')

    def test_industry_extraction_does_not_swallow_next_clause(self):
        r=parse(self.row(),self.item(),['示例股份有限公司\n600001\n公司所属行业为“M74专业技术服务业”，根据其他文件，公司所属行业另行判断。'])
        self.assertEqual(r['industry'],['M74专业技术服务业'])

    def test_actual_supplier_page_bottom_rows_and_no_numeric_weights(self):
        path=BASE/'expansion_20260923/apple_suppliers_parsed.json'
        if not path.exists():self.skipTest('Retained source artifact unavailable')
        rows=read(path);names={r['name'] for r in rows}
        self.assertEqual(len(rows),187);self.assertEqual(len(names),187)
        self.assertIn('China Circuit Technology (Shantou) Corporation',names)
        self.assertIn('Sunny Optical Technology Co., Ltd.',names)
        self.assertTrue(all('weight' not in r and 'ownership' not in r for r in rows))

    def test_cache_key_cannot_substitute_another_source_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);body=b'public data';(root/'x.body').write_bytes(body)
            (root/'x.receipt.json').write_text(json.dumps({'url':'https://example.test/one','file':'x.body','sha256':hashlib.sha256(body).hexdigest()}))
            with self.assertRaisesRegex(ValueError,'URL mismatch'):
                SourceCache(root).fetch('https://example.test/two',key='x')

    def test_post_cache_checks_request_body_not_only_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);body=b'{}';(root/'x.body').write_bytes(body)
            (root/'x.receipt.json').write_text(json.dumps({'url':'https://example.test/search','request_sha256':hashlib.sha256(b'page=1').hexdigest(),'sha256':hashlib.sha256(body).hexdigest()}))
            with self.assertRaisesRegex(ValueError,'identity/hash mismatch'):
                SourceCache(root).post_form('https://example.test/search',{'page':2},key='x')

    def test_shareholder_table_excludes_nominees_persons_funds_and_preferred(self):
        table='前10名股东持股情况 股东名称 股东性质 持股比例 持股数量 持有有限售条件的股份数量 股份状态 数量\n'
        table+='甲方集团有限公司 国有法人 51.20% 5,120,000 0\n'
        table+='香港中央结算有限公司 境外法人 4.20% 420,000 0\n'
        table+='某银行股份有限公司－股票基金 其他 3.10% 310,000\n'
        table+='王某 境内自然人 2.0% 200,000\n上述股东关联关系的说明\n'
        rows=extract([table]);self.assertEqual([(r['holder_name'],r['share_percent']) for r in rows],[('甲方集团有限公司',51.2)])
        self.assertEqual(extract([table.replace('前10名股东','前10名优先股股东')]),[])
        self.assertNotIn('share_count',rows[0])

    def test_shareholder_wrong_column_order_is_unresolved(self):
        table='前10名股东持股情况 股东名称 持股数量 持股比例 股东性质 股份状态 数量\n甲方集团有限公司 100,000 10.0% 国有法人'
        self.assertEqual(extract([table]),[])

    def test_conflicting_repeated_holder_percentage_is_not_guessed(self):
        header='前10名股东持股情况 股东名称股东性质持股比例持股数量 持有有限售股份数量 股份状态数量'
        self.assertEqual(extract([header+'甲方集团有限公司国有法人51.0%100',header+'甲方集团有限公司国有法人52.0%110']),[])

    def test_official_title_variants_preserve_report_year(self):
        for title in ('2022年年度报告_摘要','2022年年度报告（摘要）','2022年度报告摘要','二零二二年度业绩公告（年度报告摘要）'):
            self.assertEqual(report_year_from_title(title),2022)
        self.assertIsNone(report_year_from_title('2022年年度报告摘要更正公告'))
        self.assertIsNone(report_year_from_title('2023年关于2022年年度报告摘要的说明'))

    def test_subsidiary_activity_not_promoted_to_issuer_profile(self):
        r=parse(self.row(),self.item(),['示例股份有限公司\n600001\n子公司主要从事医药销售。子公司所属行业为医药制造业。'])
        self.assertEqual(r['reported_activities'],[]);self.assertEqual(r['industry'],[])

    def test_cross_holdings_flagged_without_supply_edges_becoming_ownership(self):
        rows=[{'source_entity_id':a,'target_entity_id':b,'relationship_type':t} for a,b,t in [('a','b','owned_by'),('b','a','owned_by'),('b','c','supplier_of'),('c','b','owned_by')]]
        self.assertEqual(ownership_cycles(rows),[['a','b']])

    def test_identity_audit_preserves_japanese_and_accented_name_letters(self):
        self.assertNotEqual(legal_name_audit_key('ソニー株式会社'),legal_name_audit_key('トヨタ株式会社'))
        self.assertIn('é',legal_name_audit_key('Société SA'))

if __name__=='__main__':unittest.main()
