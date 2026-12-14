"""Compact, losslessly archived storage for the fixed Jin10 smoke-test day.

Legacy logical paths remain readable. The v2 closed bundle is a view assembled
from the main event file and its dependency tables, not a second stored copy.
"""
from datetime import datetime
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'data/structured_events/jin10/20260915'
SUPPORT=DAY/'support'
BASELINE=SUPPORT/'source_and_baseline.zip'
CURRENT=SUPPORT/'v2_support.zip'
LOG=SUPPORT/'release_validation.log'
DEPENDENCIES=[('raw_news','raw_public_view.json'),('entity','entities.json'),('structured_event',None),('economic_action','economic_actions.json'),('event_cluster','event_clusters.json'),('event_episode','event_episodes.json')]
LEGACY=('document_audit.json economic_actions.json entities_source_local.json event_clusters.json event_episodes.json extraction_candidates.json input_manifest.json merge_audit.json normalized_saved_raw_news.json numeric_audit.json quality_report.json rc1_bundle.json review_queue.json smoke_review_150_documents.json structured_event_20260915.json validation_result.json V2_RESTART_CHECKPOINT.md').split()

def _relative(path):
    p=Path(path)
    if p.is_absolute():return p.resolve().relative_to(DAY.resolve()).as_posix()
    return p.as_posix()

def _location(name):
    return (CURRENT,name[3:]) if name.startswith('v2/') else (BASELINE,name)

def read_bytes(path):
    try:name=_relative(path)
    except ValueError:return Path(path).read_bytes()
    p=DAY/name
    if p.is_file():return p.read_bytes()
    if name=='v2/release_validation.log' and LOG.exists():return LOG.read_bytes()
    if name=='v2/rc1_bundle.json':return (json.dumps(bundle(),ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    archive,entry=_location(name)
    with zipfile.ZipFile(archive) as z:return z.read(entry)

def read_text(path):return read_bytes(path).decode('utf-8-sig')
def read_json(path):return json.loads(read_text(path))
def exists(path):
    try:
        name=_relative(path)
        if (DAY/name).exists():return True
        if name=='v2/release_validation.log':return LOG.exists()
        if name=='v2/rc1_bundle.json':return CURRENT.exists()
        archive,entry=_location(name)
        if not archive.exists():return False
        with zipfile.ZipFile(archive) as z:return entry in z.namelist()
    except ValueError:return Path(path).exists()

def mtime(path):
    try:name=_relative(path)
    except ValueError:return Path(path).stat().st_mtime
    if (DAY/name).is_file():return (DAY/name).stat().st_mtime
    if name=='v2/release_validation.log':return LOG.stat().st_mtime
    if name=='v2/rc1_bundle.json':return max(mtime('structured_event_20260915_v2.json'),*(mtime('v2/'+n) for _,n in DEPENDENCIES if n))
    archive,entry=_location(name)
    with zipfile.ZipFile(archive) as z:return datetime(*z.getinfo(entry).date_time).timestamp()

def bundle():
    return [{'schema':kind,'record':r} for kind,name in DEPENDENCIES for r in read_json('v2/'+name if name else 'structured_event_20260915_v2.json')]

def _safe(path):
    p=Path(path).resolve()
    if not p.is_relative_to(DAY.resolve()) or p==DAY.resolve():raise ValueError('Refusing an operation outside the day directory: '+str(p))
    return p

def _archive(archive,updates,remove=()):
    """Atomically replace a ZIP only after verifying every updated byte stream."""
    archive=_safe(archive);archive.parent.mkdir(parents=True,exist_ok=True);tmp=_safe(archive.with_suffix('.zip.tmp'))
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as out:
        if archive.exists():
            with zipfile.ZipFile(archive) as old:
                for info in old.infolist():
                    if info.filename not in updates and info.filename not in remove:out.writestr(info,old.read(info.filename))
        for name,(data,stamp) in updates.items():
            info=zipfile.ZipInfo(name,datetime.fromtimestamp(stamp).timetuple()[:6]);info.compress_type=zipfile.ZIP_DEFLATED
            out.writestr(info,data,compresslevel=9)
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None
        for name,(data,_) in updates.items():assert z.read(name)==data,name
    tmp.replace(archive)

def write_legacy(name,text):
    """Legacy reruns stay in the baseline archive and cannot overwrite the index."""
    _archive(BASELINE,{name:(text.encode('utf-8'),datetime.now().timestamp())})

def compact():
    """Archive verified copies; unlink only exact files contained in those ZIPs."""
    SUPPORT.mkdir(parents=True,exist_ok=True)
    old=[DAY/name for name in LEGACY if (DAY/name).is_file()]
    if not BASELINE.exists() and (DAY/'README.md').exists():old.append(DAY/'README.md')
    if old:
        _archive(BASELINE,{p.name:(p.read_bytes(),p.stat().st_mtime) for p in old})
        with zipfile.ZipFile(BASELINE) as z:
            for p in old:
                assert z.read(p.name)==p.read_bytes();_safe(p).unlink()
    loose=DAY/'v2';files=list(loose.glob('*')) if loose.exists() else []
    if any(not p.is_file() for p in files):raise ValueError('Unexpected subdirectory in v2 staging area')
    duplicate=loose/'rc1_bundle.json'
    if duplicate.exists():assert read_json(duplicate)==bundle(),'Full bundle differs from canonical dependency reconstruction'
    updates={p.name:(p.read_bytes(),p.stat().st_mtime) for p in files if p.name not in ['rc1_bundle.json','release_validation.log']}
    if updates:_archive(CURRENT,updates,remove=['rc1_bundle.json','release_validation.log'])
    if (loose/'release_validation.log').exists():
        p=loose/'release_validation.log';data=p.read_bytes()
        LOG.write_bytes(data);assert LOG.read_bytes()==data
    if CURRENT.exists():
        with zipfile.ZipFile(CURRENT) as z:
            for p in files:
                if p.name=='rc1_bundle.json':assert read_json(p)==bundle()
                elif p.name=='release_validation.log':assert p.read_bytes()==LOG.read_bytes()
                else:assert p.read_bytes()==z.read(p.name)
                _safe(p).unlink()
    if loose.exists() and not any(loose.iterdir()):_safe(loose).rmdir()

if __name__=='__main__':
    compact()
    print('Compacted; baseline/source bytes preserved; v2 bundle reconstructed from canonical records.')
