"""Package the validated partial release and test offline loading after extraction.

The package is a consumable record archive, not a claim of completed 02A scope.
Large retained source originals stay in source_cache; their inventory is shipped.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
from .production import BASE,RELEASE,CONTRACT_ROOT,read,write
from schema_validation.validate import ROOT

def main():
    release=BASE/'releases'/RELEASE
    qa=read(release/'qa_report.json')
    assert qa['integration_validation']['status']=='passed' and qa['unit_tests']['status']=='passed'
    entries={}
    for name,sha in read(release/'artifact_hashes.json').items():
        path=release/name
        assert hashlib.sha256(path.read_bytes()).hexdigest()==sha
    for path in release.rglob('*'):
        if path.is_file():entries[path.relative_to(ROOT).as_posix()]=path
    for directory in ('entity_graph','schema_validation'):
        for path in (ROOT/directory).glob('*.py'):entries[path.relative_to(ROOT).as_posix()]=path
    for path in CONTRACT_ROOT.rglob('*.json'):entries[path.relative_to(ROOT).as_posix()]=path
    entries['workspace_paths.py']=ROOT/'workspace_paths.py'
    entries['entity_graph/README.md']=ROOT/'entity_graph/README.md'
    if (release/'record_projection.json').exists():
        parent=read(release/'parent_release.json')
        parent_root=BASE/'releases'/parent['release_id']
        assert hashlib.sha256((parent_root/'records.jsonl').read_bytes()).hexdigest()==parent['records_sha256']
        entries['audit_parent/records.jsonl']=parent_root/'records.jsonl'
        entries['audit_parent/manifest.json']=parent_root/'manifest.json'
    runner=f'''from pathlib import Path
import hashlib,json
from entity_graph.product import GraphProduct
from entity_graph.store import load_bundle,encoded
root=Path(__file__).resolve().parent
release=root/'data/entity_graph_history/2024q1_2026q2/releases/{RELEASE}'
for name,sha in json.loads((release/'artifact_hashes.json').read_text(encoding='utf8')).items():
    assert hashlib.sha256((release/name).read_bytes()).hexdigest()==sha,name
projection=release/'record_projection.json'
if projection.exists():
    parent=json.loads((release/'parent_release.json').read_text(encoding='utf8'))
    original=root/'audit_parent/records.jsonl'
    assert hashlib.sha256(original.read_bytes()).hexdigest()==parent['records_sha256']
    old={{r['record_id']:r for k,r in load_bundle(original) if k!='snapshot'}}
    new={{r['record_id']:r for k,r in load_bundle(release/'records.jsonl') if k!='snapshot'}}
    crosswalk=json.loads(projection.read_text(encoding='utf8'))['rows']
    assert set(old)=={{x['original_record_id'] for x in crosswalk}}
    for row in crosswalk:
        assert hashlib.sha256(encoded(old[row['original_record_id']]).encode()).hexdigest()==row['original_sha256']
        assert hashlib.sha256(encoded(new[row['projected_record_id']]).encode()).hexdigest()==row['projected_sha256']
with GraphProduct(release,allow_incomplete=True,contract_root=root/'contracts/{CONTRACT_ROOT.name}') as p:
    quarters=json.loads((release/'qa_report.json').read_text(encoding='utf8'))['quarterly_coverage']
    for q in quarters:
        assert len(p.snapshot(q['quarter']))==4
        state=p.store.state(known_at=q['knowledge_cutoff'])
        for k in state:assert len(state[k])==q[k],(q['quarter'],k)
    print(json.dumps({{'status':'passed','quarterly_states':len(quarters),'ready_for_03_production':p.manifest['ready_for_03_production']}}))
'''
    archive=BASE/'releases'/(RELEASE+'-partial.zip')
    if archive.exists():raise RuntimeError('Refusing to overwrite packaged release')
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name,path in sorted(entries.items()):z.write(path,name)
        z.writestr('verify_package.py',runner)
        z.writestr('requirements.txt','jsonschema>=4.23,<5\nreferencing>=0.35,<1\ntzdata\n')
        z.writestr('PACKAGE_README.md',f'# {RELEASE} — PARTIAL\n\n02A is incomplete; this archive must not be treated as a fully eligible production universe.\n\nInstall requirements, then run `python verify_package.py`. The loader uses a portable explicit contract path. No network is needed to replay the packaged records.\n\nIncludes admitted records, 40 snapshot manifests and quarter exports, provenance and source hashes, completeness/risk ledgers, compatible contracts and reader code. Where a canonical projection exists, audit_parent contains the immutable original parent bundle so every input record hash can be checked offline against the projection crosswalk. Parent records are audit inputs, not additional admitted current facts. Source originals are retained separately in the workspace source_cache and are not duplicated in this archive; independent source-content revalidation requires those originals.\n')
    verify_parent=BASE/'package_verification';verify_parent.mkdir(exist_ok=True)
    extraction=Path(tempfile.mkdtemp(prefix=RELEASE+'-',dir=verify_parent))
    assert extraction.resolve().is_relative_to(verify_parent.resolve())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert all((extraction/name).resolve().is_relative_to(extraction.resolve()) for name in z.namelist())
        z.extractall(extraction)
    result=subprocess.run([sys.executable,'verify_package.py'],cwd=extraction,env={**os.environ,'PYTHONPATH':str(extraction)},capture_output=True,text=True)
    report={'archive':archive.name,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'bytes':archive.stat().st_size,
            'status':'passed' if result.returncode==0 else 'failed','offline_verification':result.stdout,'error':result.stderr,
            'extracted_copy':str(extraction),'ready_for_03_production':qa['ready_for_03_production'],
            'source_originals_included':False}
    write(BASE/'releases'/(RELEASE+'-package-validation.json'),report)
    print(json.dumps(report),flush=True)
    if result.returncode:raise RuntimeError('Extracted package verification failed')

if __name__=='__main__':main()
