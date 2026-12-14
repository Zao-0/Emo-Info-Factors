"""Closed, hash-verified data product loader for 03 consumers."""
import hashlib
import json
import tempfile
from pathlib import Path
from .production import read,CONTRACT_ROOT
from .store import GraphStore,GraphError,load_bundle,CORE_KINDS


class GraphProduct:
    def __init__(self,directory,*,allow_incomplete=False,contract_root=None):
        self.root=Path(directory);self.manifest=read(self.root/'manifest.json')
        if 'completeness_gate' in self.manifest:
            from .completeness import evaluate_gate
            gate=read(self.root/self.manifest['completeness_gate'])
            computed=evaluate_gate(gate['checks'])
            if self.manifest['ready_for_03_production']!=computed['ready_for_03_production'] or gate['status']!=computed['status']:
                raise GraphError('02A completeness gate disagrees with manifest or underlying checks')
        if not self.manifest['ready_for_03_production'] and not allow_incomplete:
            raise GraphError('02A completeness gate failed; read qa_report.json. Set allow_incomplete=True only for explicit partial-data inspection.')
        bundle=self.root/self.manifest['records']
        if hashlib.sha256(bundle.read_bytes()).hexdigest()!=self.manifest['records_sha256']:
            raise GraphError('Frozen bundle digest mismatch')
        self.tmp=tempfile.TemporaryDirectory(prefix='finlm-02a-')
        selected_contract=contract_root or self.manifest.get('contract_root') or CONTRACT_ROOT
        self.store=GraphStore(Path(self.tmp.name)/'graph.sqlite',selected_contract)
        with self.store.transaction():
            for kind,r in load_bundle(bundle):self.store.append(kind,r)
        if 'completeness_gate' in self.manifest:
            try:
                from .completeness import verify_completion_evidence
                universe=read(self.root/self.manifest['universe'])['entities']
                core_ids={r['entity_id'] for r in universe}
                if len(core_ids)!=len(universe):raise ValueError('Duplicate core IDs in universe')
                population=gate['checks']['core_population']
                if population.get('actual')!=len(core_ids) or population.get('required')!=1500 or population['status']!=('PASS' if len(core_ids)==1500 else 'FAIL'):
                    raise ValueError('Core population gate differs from universe')
                cutoffs={};pairs=set();snapshot_count=0
                for _,snapshot in self.store.records('snapshot'):
                    q=snapshot['quarter'];cutoff=snapshot['knowledge_cutoff']
                    if q in cutoffs and cutoffs[q]!=cutoff:raise ValueError('Inconsistent snapshot quarter cutoffs')
                    cutoffs[q]=cutoff;snapshot_count+=1;pairs.add((q,snapshot['kind']))
                expected_pairs={(q,k) for q in cutoffs for k in CORE_KINDS}
                snapshot_gate=gate['checks']['quarter_snapshots'];complete_snapshots=snapshot_count==40 and len(cutoffs)==10 and pairs==expected_pairs
                if snapshot_gate.get('actual')!=snapshot_count or snapshot_gate.get('required')!=40 or snapshot_gate['status']!=('PASS' if complete_snapshots else 'FAIL'):
                    raise ValueError('Snapshot completeness gate differs from actual manifests')
                path=self.root/'closed_scope_reviews.json'
                reviews=read(path) if path.exists() else []
                with (self.root/self.manifest['completeness_ledger']).open(encoding='utf8') as stream:
                    self.completeness_evidence_validation=verify_completion_evidence(core_ids,cutoffs,
                        {r['record_id']:r for _,r in self.store.records()},reviews,
                        (json.loads(line) for line in stream if line.strip()),gate['checks'])
            except Exception as exc:
                self.store.close();self.tmp.cleanup()
                raise GraphError('Completeness evidence verification failed: '+str(exc)) from exc

    def snapshot(self,quarter):
        snapshots=[r for _,r in self.store.records('snapshot') if r.get('quarter')==quarter and r['mode']=='quarterly_historical']
        if len(snapshots)!=4:raise GraphError('Missing or ambiguous quarter snapshot set')
        return {r['kind']:{'snapshot_id':r['snapshot_id'],'record_id':r['record_id']} for r in snapshots}

    def support(self,entity_id,*,known_at,valid_at=None,mode='public_information_replay'):
        state=self.store.state(known_at=known_at,valid_at=valid_at,mode=mode)
        out={k:[] for k in CORE_KINDS}
        for k,rows in state.items():
            for r in rows:
                if r.get('entity_id')==entity_id or (k=='relationship' and entity_id in (r['source_entity_id'],r['target_entity_id'])):
                    out[k].append(r)
        return out

    def eligibility(self,entity_id,*,known_at,valid_at=None,mode='public_information_replay'):
        from .eligibility import risk_state
        path=self.root/'eligibility_evidence.json'
        rows=read(path)['events'] if path.exists() else []
        return risk_state([r for r in rows if r['entity_id']==entity_id],known_at,valid_at,mode)

    def reported_principal_activities(self,entity_id,*,known_at,report_year=None,valid_at=None,mode='public_information_replay'):
        """Return visible full-annual activity observations for a fiscal period.

        With no report_year, select the latest visible fiscal period, not the
        most recently published correction of any older period. Results retain
        the stated reporting boundary; they do not certify continuous operation.
        Coverage is limited to the full-annual admission ledgers in this release.
        """
        if report_year is not None and (type(report_year) is not int or not 2022<=report_year<=2025):
            raise GraphError('report_year must be 2022–2025 or None')
        visible={r['record_id']:r for r in self.store.select('exposure',known_at=known_at,valid_at=valid_at,mode=mode)}
        result=[]
        for name in ('principal_activity_admission.json','full_annual_activity_admission.json'):
            path=self.root/name
            for row in read(path)['admissions'] if path.exists() else []:
                if row['entity_id']!=entity_id:continue
                stored=self.store.get_record(row['record_id'])
                if not stored or stored[0]!='exposure':raise GraphError('Principal-activity proof is not an admitted exposure')
                fact=stored[1];year=row['report_year']
                if (fact['entity_id']!=entity_id or fact['exposure_id']!=row['exposure_id'] or
                    fact['temporal']['known_from']!=row['known_from'] or
                    fact['driver_id']!=row['reporting_scope']+'_disclosed_principal_activities' or
                    ('Fiscal '+str(year)+' ') not in fact['scope']['description']):
                    raise GraphError('Principal-activity index disagrees with its admitted proof')
                if row['record_id'] not in visible:continue
                if report_year is not None and year!=report_year:continue
                result.append({'entity_id':entity_id,'report_year':year,'reporting_scope':row['reporting_scope'],'record':fact})
        if result and report_year is None:
            latest=max(row['report_year'] for row in result);result=[row for row in result if row['report_year']==latest]
        return result

    def resolve_entity_id(self,entity_id,*,known_at,mode='public_information_replay'):
        """Resolve a historical alias only when its reviewed proof is visible.

        This is identity normalization, not a corporate acquisition/merger. A
        pre-proof alias can be inspected in the immutable parent release; it
        must not expose the later canonical join in the current projection.
        """
        from schema_validation.validate import instant
        if mode not in ('public_information_replay','operational_replay'):
            raise GraphError('Invalid availability mode')
        path=self.root/'canonical_identity_resolutions.json'
        for row in read(path) if path.exists() else []:
            boundary=row['identity_known_from'] if mode=='public_information_replay' else row['available_at']
            if row['alias_entity_id']==entity_id and instant(boundary)<=instant(known_at):
                return row['canonical_entity_id']
        return entity_id

    def registered_identity(self,identifier,*,authority,known_at,mode='public_information_replay'):
        """Return source-attested legal-ID associations visible at the cutoff.

        authority is LEI or the registration-authority namespace (e.g. RA000092).
        Results describe identity evidence, not present registry/listing status.
        Ambiguous associations are returned together; none is chosen by name.
        """
        from schema_validation.validate import instant
        if mode not in ('public_information_replay','operational_replay'):raise GraphError('Invalid availability mode')
        if not hasattr(self,'_registered_identity_index'):
            path=self.root/'registered_identity_anchors.json';index={}
            for anchor in read(path) if path.exists() else []:
                for key in [('LEI',anchor['lei']),tuple(anchor['registration_key'])]:index.setdefault(key,[]).append(anchor)
            self._registered_identity_index=index
        matches=[]
        for anchor in self._registered_identity_index.get((authority,identifier),[]):
            stored=self.store.get_record(anchor['record_id'])
            if not stored or stored[0]!='entity':raise GraphError('Registered identity proof missing from admitted facts')
            record=stored[1];temporal=record['temporal']
            if record['entity_id']!=anchor['entity_id'] or temporal['known_from']!=anchor['identity_known_from'] or temporal['available_at']!=anchor['available_at']:
                raise GraphError('Registered identity index disagrees with admitted proof')
            if ('LEI '+anchor['lei']) not in record['profile']['description']['text'] or '/'+anchor['registration_key'][1] not in record['profile']['description']['text']:
                raise GraphError('Registered identifier is not asserted by the cited profile')
            boundary=temporal['known_from'] if mode=='public_information_replay' else max(temporal['known_from'],temporal['available_at'])
            if instant(boundary)>instant(known_at):continue
            matches.append({'entity_id':anchor['entity_id'],'record_id':record['record_id'],
                'known_from':temporal['known_from'],'available_at':temporal['available_at'],
                'meaning':'Source-attested historical legal identity association; no current registry or listing-status inference.'})
        return matches

    def close(self):self.store.close();self.tmp.cleanup()

    def __enter__(self):return self
    def __exit__(self,*args):self.close()
