import hashlib,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from entity_graph.sources import SourceCache
from entity_graph.contract import CONTRACT_ROOT,VERSION
from entity_graph.release import contract_check,first_decision
from entity_graph.store import GraphStore
from tests.test_entity_graph_history import entity
from schema_validation.validate import SchemaSuite,ContractError
from entity_graph.field_history import scoped_events,apply_changes,PREFIX


class Response(io.BytesIO):
    status=206
    def __init__(self,body,start,total,fail=False):
        super().__init__(body);self.fail=fail
        self.headers={'Content-Range':f'bytes {start}-{total-1}/{total}','Content-Type':'application/zip','ETag':'fixed-archive-version'}
    def geturl(self):return 'https://example.test/archive'
    def read(self,n=-1):
        if self.fail and self.tell():raise OSError('Interrupted connection')
        return super().read(n)


class ProductionTests(unittest.TestCase):
    def test_field_history_rejects_future_and_prescope_rows(self):
        rows=[{'id':str(i),'attributes':{'date':d}} for i,d in enumerate(['2023-12-31T00:00:00Z','2024-01-01T00:00:00Z','2026-06-30T00:00:00Z','2026-07-01T00:00:00Z'])]
        self.assertEqual([x['id'] for x in scoped_events(rows)],['1','2'])

    def test_field_history_cannot_overwrite_mismatched_baseline(self):
        state={'Entity.LegalName':'Historical legal name'}
        e={'id':'event1','attributes':{'field':PREFIX+'LegalName','valueOld':'Incorrect old value','valueNew':'Future legal name'}}
        accepted,rejected=apply_changes(state,[e])
        self.assertEqual(accepted,[]);self.assertEqual(rejected,[e])
        self.assertEqual(state['Entity.LegalName'],'Historical legal name')

    def test_lei_registration_status_is_not_entity_or_exchange_status(self):
        state={'Entity.EntityStatus':'ACTIVE'}
        e={'id':'event1','attributes':{'field':PREFIX.replace('lei:Entity/','lei:Registration/')+'RegistrationStatus','valueOld':'ISSUED','valueNew':'LAPSED'}}
        self.assertEqual(apply_changes(state,[e]),([],[]))
        self.assertEqual(state,{'Entity.EntityStatus':'ACTIVE'})

    def test_source_resume_does_not_admit_truncation(self):
        with tempfile.TemporaryDirectory() as d:
            cache=SourceCache(d);a=b'a'*(1024*1024);b=b'b'*(1024*1024)
            first=Response(a+b,0,len(a+b),fail=True)
            with patch('entity_graph.sources.urlopen',return_value=first):
                with self.assertRaises(OSError):cache.fetch('https://goldencopy.gleif.org/lei2/test',key='test')
            self.assertFalse((Path(d)/'test.receipt.json').exists())
            self.assertEqual((Path(d)/'test.partial').stat().st_size,len(a))
            def resume(request,**kwargs):
                self.assertTrue(request.headers['Range'].startswith(f'bytes={len(a)}-'))
                return Response(b,len(a),len(a+b))
            with patch('entity_graph.sources.urlopen',side_effect=resume):r,body=cache.fetch('https://goldencopy.gleif.org/lei2/test',key='test')
            self.assertEqual(body,a+b)
            self.assertEqual(r['sha256'],hashlib.sha256(a+b).hexdigest())
            self.assertFalse((Path(d)/'test.partial').exists())

    def test_original_contract_files_unchanged(self):
        self.assertEqual(contract_check()['status'],'passed')

    def test_official_source_only_accepted_by_compatible_contract(self):
        r=entity()
        for p in [r['provenance'],r['profile']['provenance'],r['profile']['description']['provenance']]:p['external_sources'][0]['source_id']='gleif'
        with self.assertRaises(ContractError):SchemaSuite().semantic('entity',r)
        r['registry_versions']['sources']=VERSION
        s=SchemaSuite(CONTRACT_ROOT);s.validate('entity',r);s.semantic('entity',r)

    def test_new_source_profile_does_not_allow_new_relationship_semantics(self):
        r=entity();r['registry_versions']['sources']=VERSION;r['entity_type']='person'
        with self.assertRaises(ContractError):SchemaSuite(CONTRACT_ROOT).semantic('entity',r)

    def test_market_calendar_not_weekday_guess(self):
        time,rows=first_decision('2024Q4')
        cn=next(r for r in rows if r['calendar_id']=='XSHG')
        us=next(r for r in rows if r['calendar_id']=='XNYS')
        self.assertEqual(cn['first_decision_date'],'2024-10-08')
        self.assertEqual(us['first_decision_date'],'2024-10-01')
        self.assertEqual(time,min(r['first_decision_cutoff'] for r in rows))


if __name__=='__main__':unittest.main()
