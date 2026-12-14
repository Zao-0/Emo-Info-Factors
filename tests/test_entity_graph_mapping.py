"""Regression mutations against the retained full original holdings table."""
from workspace_paths import workspace_path
import unittest
from copy import deepcopy
import tempfile
from pathlib import Path
from entity_graph.qdii_mapping import parse_table,OUT,read
from entity_graph.mapping_lifecycle import transfer_records,verify_transitions
from entity_graph.store import GraphStore
from schema_validation.validate import ROOT

class MappingTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.original=read(OUT/'qdii_tables.json')

    def test_full_original_reconciles_and_keeps_share_classes(self):
        rows,audit=parse_table(deepcopy(self.original))
        self.assertEqual(audit['holdings_total_cny'],'376331638.47')
        self.assertEqual(len(rows),502)
        alphabet=[r for r in rows if r['rank']==3]
        self.assertEqual({r['symbol'] for r in alphabet},{'GOOG','GOOGL'})
        self.assertEqual(len({r['issuer_name'] for r in alphabet}),1)
        berkshire=next(r for r in rows if r['rank']==8)
        self.assertEqual(berkshire['symbol'],'BRK/B')
        self.assertEqual(berkshire['pages'],[41,42])
        self.assertEqual(berkshire['fair_value_cny'],'6159994.50')

    def test_wrong_currency_header_rejected(self):
        data=deepcopy(self.original);data['currency_tables'][-1][1][1]='人民币'
        with self.assertRaises(AssertionError):parse_table(data)

    def test_missing_security_row_fails_table_closure(self):
        data=deepcopy(self.original);data['rows']=[r for r in data['rows'] if r['cells'][0]!='499']
        with self.assertRaises(AssertionError):parse_table(data)

    def test_one_cent_corruption_rejected(self):
        data=deepcopy(self.original);data['rows'][1]['cells'][7]='29,056,329.67'
        with self.assertRaises(AssertionError):parse_table(data)

    def test_exchange_label_beats_suffix_guess(self):
        data=deepcopy(self.original);data['rows'][1]['cells'][4]='纽约证券交易所'
        with self.assertRaises(ValueError):parse_table(data)

    def test_incorrect_cross_page_continuation_rejected(self):
        data=deepcopy(self.original)
        continuation=next(r for r in data['rows'] if r['page']==42 and r['cells'][0]=='')
        continuation['page']=44
        with self.assertRaises(ValueError):parse_table(data)


class VenueLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.old=read(workspace_path('examples/valid/security_mapping.supplier.json', root=ROOT))
        self.old.update(exchange_mic='XNYS',symbol='OLD.FIXTURE',currency='USD')
        self.old['recorded_at']='2026-09-23T00:00:00Z'
        self.old['temporal']['available_at']=self.old['recorded_at']
        self.old['temporal']['valid_from']=None
        self.proof=deepcopy(self.old['provenance'])
        self.proof['external_sources'][0].update(known_from='2025-12-09T12:00:00Z',retrieved_at='2026-09-23T00:00:00Z')
        self.args=dict(effective_date='2025-12-09',known_from='2025-12-09T12:00:00Z',
                       new_symbol='NEW.FIXTURE',release='fixture-transfer',now='2026-09-23T01:00:00Z')

    def test_transfer_replay_keeps_security_and_preannouncement_history(self):
        expired,new=transfer_records(self.old,self.proof,**self.args)
        report={'admissions':[{'old_symbol':self.old['symbol'],'predecessor_record_id':self.old['record_id'],
            'expiration_record_id':expired['record_id'],'new_mapping_record_id':new['record_id'],
            'known_from':self.args['known_from'],'effective_date':self.args['effective_date']}],'unresolved':[]}
        with tempfile.TemporaryDirectory() as temp:
            store=GraphStore(Path(temp)/'test.sqlite')
            try:
                with store.transaction():
                    for r in (self.old,expired,new):store.append('security_mapping',r)
                checked=verify_transitions(store,report)
                self.assertEqual(checked['bitemporal_boundary_cases'],4)
                self.assertEqual(new['symbol'],'NEW.FIXTURE')
                self.assertEqual(new['security_id'],self.old['security_id'])
            finally:store.close()

    def test_future_evidence_cannot_backdate_transfer_knowledge(self):
        self.args['known_from']='2025-12-08T12:00:00Z'
        with self.assertRaisesRegex(ValueError,'Future source'):transfer_records(self.old,self.proof,**self.args)

    def test_planned_future_date_not_accepted_as_completed(self):
        self.args['effective_date']='2025-12-10'
        with self.assertRaisesRegex(ValueError,'Completion evidence'):transfer_records(self.old,self.proof,**self.args)

if __name__=='__main__':unittest.main()
