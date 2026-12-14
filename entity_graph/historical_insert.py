"""Insert newly recovered public evidence in a fresh, audited release.

Previously published bytes never change. Affected revision chains are rebuilt
using actual processing timestamps, preserving each old fact's knowledge and
economic times. The crosswalk accounts for every parent fact exactly once.
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
from .store import IDENTITY,encoded,record_id,utc_now

def insert(records,additions,release):
    groups=defaultdict(list);affected=set()
    for kind,r in records:groups[(kind,r[IDENTITY[kind]])].append((False,r))
    for kind,r in additions:
        group=(kind,r[IDENTITY[kind]]);affected.add(group);groups[group].append((True,r))
    output=[];crosswalk=[];added=[]
    for group,versions in sorted(groups.items()):
        kind,sid=group
        versions.sort(key=lambda x:(x[1]['temporal']['known_from'],x[0],x[1]['recorded_at'],x[1]['record_id']))
        previous=None
        for is_new,old in versions:
            r=deepcopy(old)
            if group in affected:
                r.pop('supersedes_record_id',None)
                if previous:r['supersedes_record_id']=previous
                r['recorded_at']=utc_now();r['temporal']['available_at']=r['recorded_at']
                if kind!='exposure':r['snapshot_version']=release
                r['record_id']=record_id(kind,r)
            previous=r['record_id'];output.append((kind,r))
            if is_new:added.append({'input_record_id':old['record_id'],'record_id':r['record_id'],'kind':kind,'stable_id':sid})
            else:crosswalk.append({'kind':kind,'original_record_id':old['record_id'],'projected_record_id':r['record_id'],
                'original_sha256':hashlib.sha256(encoded(old).encode()).hexdigest(),
                'projected_sha256':hashlib.sha256(encoded(r).encode()).hexdigest(),
                'original_stable_id':sid,'projected_stable_id':sid,
                'original_known_from':old['temporal']['known_from'],'projected_known_from':r['temporal']['known_from'],
                'identity_dependencies':[],'reasons':['relinearized_after_recovered_historical_evidence'] if group in affected else []})
    return output,crosswalk,added
