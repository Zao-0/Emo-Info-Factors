import unittest
from entity_graph.context_candidates import observation, hk_rows, candidates, latest_context, regional_context, memberships

class ContextTests(unittest.TestCase):
    def row(self,eid,kind,value,date='2024-01-01T00:00:00Z',**kw):
        return observation(eid,kind,value,date,'2026-10-26T00:00:00Z',[],**kw)

    def test_hk_counter_currency_not_reporting_currency(self):
        s='公司股票简况 股票种类 股票上市交易所 股票简称 股票代码 A股 上交所 长城汽车 601633 H股（港币柜台） 香港联交所 长城汽车 02333 H股（人民币柜台） 香港联交所 长城汽车－R 82333 联系人 财务数据 币种：人民币'
        rows=hk_rows(s)
        self.assertEqual([(r['symbol'],r['currency']) for r in rows],[('02333','HKD'),('82333','CNY')])

    def test_hk_unknown_currency_stays_unknown(self):
        rows=hk_rows('公司股票简况 股票种类 股票代码 A股 上交所 XX 600001 H股 香港联交所 XX 1234 联系人')
        self.assertIsNone(rows[0]['currency'])
        self.assertEqual(hk_rows('股东 H股 香港联交所 XX 1234'),[])

    def test_future_and_operational_excluded(self):
        rows=[self.row('ent_a','principal_activity','锂盐生产销售'),self.row('ent_b','principal_activity','正极材料生产销售',date='2025-01-01T00:00:00Z')]
        self.assertEqual(candidates(rows,'2024-06-01T00:00:00Z'),[])
        self.assertEqual(candidates(rows,'2025-06-01T00:00:00Z',mode='operational_replay'),[])
        c=candidates(rows,'2025-06-01T00:00:00Z')
        self.assertEqual(c[0]['kind'],'possible_upstream');self.assertFalse(c[0]['direct_relationship_confirmed'])

    def test_old_year_correction_not_new_year_replacement(self):
        rows=[self.row('ent_a','principal_activity','old',date='2025-05-01T00:00:00Z',report_year=2022),
              self.row('ent_a','principal_activity','new',date='2025-04-01T00:00:00Z',report_year=2024)]
        self.assertEqual(latest_context(rows,'2025-06-01T00:00:00Z')[0]['value'],'new')

    def test_address_not_government_control(self):
        r=self.row('ent_a','headquarters_address',{'Country':'CN','Region':'CN-ZJ','City':'Hangzhou'})
        x=regional_context([r])[0]
        self.assertIsNone(x['government_relationship_strength']);self.assertIsNone(x['state_ownership_percentage'])
        self.assertFalse(x['government_control_inferred'])

    def test_cells_materials_not_same_activity(self):
        rows=[self.row('ent_a','principal_activity','锂电池电解液生产销售'),self.row('ent_b','principal_activity','汽车整车制造')]
        self.assertFalse(any(c['kind']=='possible_upstream' for c in candidates(rows,'2025-01-01T00:00:00Z')))

    def test_customer_industry_is_not_operating_role(self):
        examples=[('金融POS终端设备的设计、研发、销售，为商业银行提供服务','banking'),
                  ('对集成电路制造行业至关重要的半导体清洗设备的开发制造销售','wafer_fabrication'),
                  ('汽车零部件的研发、生产及销售','vehicle_manufacture'),
                  ('正极材料生产销售，产品主要用于锂电池制造，并主要应用于电动汽车、储能领域','vehicle_manufacture'),
                  ('陶瓷材料研发生产销售，产品应用涵盖新能源汽车、半导体等','vehicle_manufacture'),
                  ('刻蚀设备等太阳能电池片生产设备的研发制造销售','semiconductor_equipment'),
                  ('集成电路封装测试设备的制造销售','chip_packaging')]
        for text,wrong_role in examples:
            with self.subTest(text=text):
                self.assertNotIn(wrong_role,[x['group'] for x in memberships([self.row('ent_a','principal_activity',text)])])

    def test_observed_factory_retains_its_region(self):
        r=self.row('ent_a','important_operating_site',{'country':'US','region':'US-OR','city':'Hillsboro'})
        self.assertEqual(regional_context([r])[0]['region']['Region'],'US-OR')

if __name__=='__main__':unittest.main()
