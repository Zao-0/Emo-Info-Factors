import unittest
import tempfile,json
from pathlib import Path
from types import SimpleNamespace
from entity_graph.full_annual_history import full_report_year
from entity_graph.product import GraphProduct
from entity_graph.store import GraphError

class FullAnnualDiscoveryTests(unittest.TestCase):
    def test_title_year_and_amendments(self):
        for title,year in [('2022年度报告',2022),('2023年年度报告（修订版）',2023),
            ('公司2024年年度报告（更新前）',2024),('二〇二五年年度报告',2025)]:
            self.assertEqual(full_report_year(title),year)

    def test_summary_notice_audit_and_future_year_excluded(self):
        for title in ('2024年年度报告摘要','2023年年度报告更正公告','2022年年度报告审计报告',
            '2025年年度报告英文版','2026年年度报告','2023及2024年年度报告'):
            self.assertIsNone(full_report_year(title))

    def product(self,directory):
        rows=[];facts={}
        for year,known in ((2022,'2025-05-01T00:00:00Z'),(2024,'2025-04-01T00:00:00Z')):
            rid='record_'+str(year);scope='issuer_and_subsidiaries';xid='exposure_'+str(year)
            r={'entity_id':'issuer','record_id':rid,'exposure_id':xid,
                'temporal':{'known_from':known,'available_at':'2026-09-23T00:00:00Z'},
                'driver_id':scope+'_disclosed_principal_activities','scope':{'description':'Fiscal '+str(year)+' disclosure observation'}}
            facts[rid]=r;rows.append({'entity_id':'issuer','record_id':rid,'exposure_id':xid,'known_from':known,'report_year':year,'reporting_scope':scope})
        Path(directory,'full_annual_activity_admission.json').write_text(json.dumps({'admissions':rows}),encoding='utf8')
        product=GraphProduct.__new__(GraphProduct);product.root=Path(directory)
        product.store=SimpleNamespace(get_record=lambda rid:('exposure',facts[rid]),
            select=lambda kind,**kw:[r for r in facts.values() if r['temporal']['known_from']<=kw['known_at'] and
                (kw['mode']=='public_information_replay' or r['temporal']['available_at']<=kw['known_at'])])
        return product

    def test_late_old_period_correction_does_not_replace_new_period(self):
        with tempfile.TemporaryDirectory() as directory:
            p=self.product(directory)
            rows=p.reported_principal_activities('issuer',known_at='2025-06-01T00:00:00Z')
            self.assertEqual([r['report_year'] for r in rows],[2024])
            rows=p.reported_principal_activities('issuer',known_at='2025-06-01T00:00:00Z',report_year=2022)
            self.assertEqual([r['report_year'] for r in rows],[2022])

    def test_unpublished_period_and_actual_processing_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            p=self.product(directory)
            self.assertFalse(p.reported_principal_activities('issuer',known_at='2025-03-01T00:00:00Z'))
            self.assertFalse(p.reported_principal_activities('issuer',known_at='2025-06-01T00:00:00Z',mode='operational_replay'))
            self.assertFalse(p.reported_principal_activities('issuer',known_at='2025-04-15T00:00:00Z',report_year=2022))

    def test_fiscal_index_cannot_override_record_period(self):
        with tempfile.TemporaryDirectory() as directory:
            p=self.product(directory);path=Path(directory,'full_annual_activity_admission.json')
            value=json.loads(path.read_text('utf8'));value['admissions'][0]['report_year']=2025
            path.write_text(json.dumps(value),encoding='utf8')
            with self.assertRaises(GraphError):p.reported_principal_activities('issuer',known_at='2025-06-01T00:00:00Z')

if __name__=='__main__':unittest.main()
