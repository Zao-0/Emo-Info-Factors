"""Compact, lossless storage helpers for the fixed 20260916 Jin10 release."""
from datetime import datetime
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'data/structured_events/jin10/20260916'
SUPPORT=DAY/'support';SOURCE=SUPPORT/'source_input.zip';CURRENT=SUPPORT/'v2_support.zip'
MAIN=DAY/'structured_event_20260916_v2.json';LOG=SUPPORT/'release_validation.log'
DEPENDENCIES=[('raw_news','raw_public_view.json'),('entity','entities.json'),('structured_event',None),
              ('economic_action','economic_actions.json'),('event_cluster','event_clusters.json'),
              ('event_episode','event_episodes.json')]

def read_bytes(name):
    p=Path(name)
    if p.is_absolute() and p.is_file():return p.read_bytes()
    direct=DAY/p
    if direct.is_file():return direct.read_bytes()
    key=p.as_posix()
    if key=='v2/rc1_bundle.json':return (json.dumps(bundle(),ensure_ascii=False,indent=2)+'\n').encode()
    archive,entry=(CURRENT,key[3:]) if key.startswith('v2/') else (SOURCE,key)
    with zipfile.ZipFile(archive) as z:return z.read(entry)
def read_json(name):return json.loads(read_bytes(name).decode('utf-8-sig'))
def bundle():
    return [{'schema':kind,'record':r} for kind,name in DEPENDENCIES
            for r in read_json('v2/'+name if name else MAIN.name)]
def _zip(path,files):
    tmp=path.with_suffix('.zip.tmp');path.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for entry,p in files:z.write(p,entry)
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None
        for entry,p in files:assert z.read(entry)==p.read_bytes()
    tmp.replace(path)
def compact():
    manifest=DAY/'input_manifest.json';stage=DAY/'v2'
    if manifest.exists():
        _zip(SOURCE,[('input_manifest.json',manifest)]);manifest.unlink()
    files=[p for p in stage.iterdir() if p.is_file() and p.name not in {'rc1_bundle.json','release_validation.log'}]
    if files:
        _zip(CURRENT,[(p.name,p) for p in files])
        for p in files:p.unlink()
    duplicate=stage/'rc1_bundle.json'
    if duplicate.exists():
        assert json.loads(duplicate.read_text(encoding='utf8'))==bundle();duplicate.unlink()
    staged_log=stage/'release_validation.log'
    if staged_log.exists():LOG.write_bytes(staged_log.read_bytes());staged_log.unlink()
    if stage.exists() and not any(stage.iterdir()):stage.rmdir()

if __name__=='__main__':compact();print('Compacted 20260916 release inputs and support files.')
