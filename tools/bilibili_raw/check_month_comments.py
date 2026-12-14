"""Independently resolve every normalized comment into its API evidence."""
from __future__ import annotations
import argparse
import json,hashlib
from datetime import datetime
from collections import Counter, defaultdict
from pathlib import Path
from .collect_month_comments import P, read, save, now
def verify_pages(folder,a,rows,problems):
    """Check source membership, latest observation and each page chain independently."""
    latest={};timeline=[];threads=defaultdict(list);delta=defaultdict(list)
    def visit(value,at):
        if isinstance(value,list):
            for obj in value:visit(obj,at)
        elif isinstance(value,dict):
            if value.get('rpid'):
                rid=str(value['rpid']);latest[rid]=max(latest.get(rid,''),at)
                visit(value.get('replies'),at)
            else:
                for child in value.values():visit(child,at)
    for p in a['pages']:
        raw=read(folder/'responses'/(p['label']+'.json'))
        d=raw['response']['data'];at=raw['collected_at']
        for key in ('replies','top_replies','top','hots','root'):visit(d.get(key),at)
        visit((d.get('upper') or {}).get('top'),at)
        label=p['label']
        if p['kind'] in ('web_time','web_delta'):
            pos=int(label.rsplit('_',1)[1]);cur=d['cursor']
            off=json.loads(raw.get('parameters',{}).get('pagination_str','{}')).get('offset','')
            item=(pos,off,(cur.get('pagination_reply') or {}).get('next_offset'),bool(cur.get('is_end')))
            if cur.get('mode')!=2:problems.append(('unexpected_timeline_mode',label))
            if p['kind']=='web_time':timeline.append(item)
            else:delta[label.rsplit('_',1)[0]].append(item)
        elif p['kind']=='child':
            page=d['page'];threads[label.rsplit('_',1)[0]].append((page['num'],page['size'],page['count'],len(d.get('replies') or [])))
    for key,chain in [('initial',timeline),*delta.items()]:
        prev='';ended=False
        for i,(num,off,nxt,end) in enumerate(sorted(chain),1):
            if i!=num or off!=prev or ended:problems.append(('cursor_chain',key,num))
            prev=nxt;ended=end
        if key=='initial' and a['roots_exhausted'] and not ended:problems.append(('missing_root_endpoint',key))
    for key,chain in threads.items():
        if sorted(p[0] for p in chain)!=list(range(1,len(chain)+1)):problems.append(('child_page_gap',key))
        n,size,total,k=max(chain)
        if a['replies_exhausted'] and k and n*size<total:problems.append(('child_endpoint_incomplete',key))
    for rid,at in latest.items():
        if rid not in rows:problems.append(('source_id_not_indexed',rid))
        elif rows[rid]!=at:problems.append(('newer_observation_exists',rid))
    for rid in rows.keys()-latest.keys():problems.append(('row_outside_audited_pages',rid))
    return dict(time_pages=len(timeline),child_chains=len(threads),delta_pages=sum(map(len,delta.values())))
def compare_observations(current_likes, old_file):
    previous = {}
    if old_file.is_file():
        with old_file.open(encoding='utf-8') as stream:
            for line in stream:
                old = json.loads(line)
                previous[old['rpid']] = old.get('likes')
    shared = current_likes.keys() & previous.keys()
    changes = Counter()
    for rid in shared:
        new, old = current_likes[rid], previous[rid]
        if not isinstance(new, int) or not isinstance(old, int):
            changes['unavailable_likes'] += 1
        else:
            changes['likes_increased' if new > old else 'likes_decreased' if new < old else 'likes_unchanged'] += 1
    return dict(previous_ids=len(previous), overlapping_ids=len(shared), newly_observed_ids=len(current_likes.keys()-previous.keys()),
                previous_ids_not_returned=sorted(previous.keys()-current_likes.keys()), **changes)

def check(source=P/'comments',inventory=P/'video_inventory_closed.json',cutoff=None,prior_source=None):
    cutoff_time = datetime.fromisoformat(cutoff) if cutoff else None
    if cutoff_time and cutoff_time.utcoffset() is None:
        raise ValueError("cutoff requires timezone offset")
    owners={v['bvid']:str(v['uid']) for v in read(inventory)['items']}
    checks=[];totals=Counter();files=[inventory]
    for audit in sorted(source.glob("BV*/audit.json")):
        a=read(audit);by_file=defaultdict(list);n=Counter();ids=set();problems=[]
        in_scope_likes = {}
        files.extend([audit,audit.parent/'observations.jsonl'])
        files.extend(audit.parent/'responses'/(p['label']+'.json') for p in a['pages'])
        for line in (audit.parent/"observations.jsonl").read_text(encoding="utf-8").splitlines():
            r=json.loads(line)
            if r["rpid"] in ids:problems.append(("duplicate_rpid",r["rpid"]))
            ids.add(r["rpid"]);by_file[r['source']].append(r)
            n['roots' if r['root_id']=='0' else 'children']+=1
            if Path(r['source']).resolve().parent != (audit.parent/'responses').resolve():
                problems.append(('source_outside_current_batch',r['rpid']))
            if cutoff_time:
                if datetime.fromisoformat(r['observed_at']) < cutoff_time:
                    problems.append(('observation_predates_run',r['rpid']))
                if r['published_at_raw'] >= cutoff_time.timestamp():
                    n['published_at_or_after_cutoff'] += 1
                    continue
                n['eligible_roots' if r['root_id']=='0' else 'eligible_children']+=1
            in_scope_likes[r['rpid']] = r.get('likes')
        orphans=[];missing_roots=[]
        for path,rows in by_file.items():
            evidence=read(Path(path))
            for r in rows:
                if r['parent_id'] not in ('0',None) and r['parent_id'] not in ids:orphans.append([r['rpid'],r['parent_id']])
                if r['root_id'] not in ('0',None) and r['root_id'] not in ids:missing_roots.append([r['rpid'],r['root_id']])
                node=evidence
                try:
                    for k in r['source_pointer'].split('/')[1:]:
                        node=node[int(k)] if isinstance(node,list) else node[k]
                    for field,lval,rval in [('rpid',r['rpid'],str(node['rpid'])),('likes',r['likes'],node.get('like')),
                                         ('observed_at',r['observed_at'],evidence['collected_at']),('time',r['published_at_raw'],node['ctime']),
                                         ('published_iso',datetime.fromisoformat(r['published_at']).timestamp(),node['ctime']),
                                         ('nickname',r['nickname'],(node.get('member') or {}).get('uname')),
                                         ('is_uploader',r['is_uploader'],r['author_id']==owners.get(a['bvid'])),
                                         ('text',r['text'],(node.get('content') or {}).get('message','')),
                                         ('mid',r['author_id'],str(node.get('mid') or (node.get('member') or {}).get('mid') or '')),
                                         ('root',r['root_id'],str(node.get('root') or 0)),('parent',r['parent_id'],str(node.get('parent') or 0)),
                                         ('pictures',r['pictures'],(node.get('content') or {}).get('pictures') or []),
                                         ('emotes',r['emotes'],{k:v.get('url') for k,v in ((node.get('content') or {}).get('emote') or {}).items() if isinstance(v,dict)})]:
                        if lval!=rval:problems.append((field,r['rpid']))
                except Exception as exc:problems.append((type(exc).__name__,r['rpid']))
        chain_check=verify_pages(audit.parent,a,{r['rpid']:r['observed_at'] for group in by_file.values() for r in group},problems)
        if (n['roots'],n['children'])!=(a['unique_roots'],a['unique_replies']):problems.append(('audit_count_disagrees','retry if collector was active'))
        totals.update(n);totals['errors']+=len(problems)
        comparison=compare_observations(in_scope_likes,prior_source/a['bvid']/'observations.jsonl') if prior_source else None
        checks.append(dict(bvid=a['bvid'],**n,**chain_check,prior_comparison=comparison,resolved_files=len(by_file),roots_exhausted=a['roots_exhausted'],
                           replies_exhausted=a['replies_exhausted'],reconciled=a['reported_minus_observed']==0,
                           api_minus_observed=a['reported_minus_observed'],delta_check=a.get('delta_check'),
                           first_observed_at=a['first_observed_at'],last_observed_at=a['last_observed_at'],
                           historical_request_errors=len(a['errors']),unresolved_threads=a['remaining_threads'],
                           missing_parent_links=orphans,missing_root_links=missing_roots,source_pointer_problems=problems))
    digestfile=source/'evidence_hashes.jsonl'
    with digestfile.open('w',encoding='utf-8',newline='\n') as dest:
        for path in sorted(set(files)):
            data=path.read_bytes()
            dest.write(json.dumps(dict(path=path.as_posix(),bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))+'\n')
    expected=set(owners)
    found={v['bvid'] for v in checks}
    totals['errors']+=len(expected^found)
    output=dict(verified_at=now(),videos=len(checks),totals=dict(totals),checks=checks,cutoff_exclusive=cutoff,prior_source=str(prior_source) if prior_source else None,inventory_symmetric_difference=sorted(expected^found),
                evidence_hashes=dict(path=digestfile.as_posix(),files=len(set(files)),sha256=hashlib.sha256(digestfile.read_bytes()).hexdigest()))
    save(source/'evidence_verification.json',output)
    print(json.dumps({k:v for k,v in output.items() if k!='checks'}))
    return output
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,default=P/'comments')
    parser.add_argument('--inventory',type=Path,default=P/'video_inventory_closed.json')
    parser.add_argument('--cutoff')
    parser.add_argument('--prior-source',type=Path)
    args=parser.parse_args()
    check(args.source,args.inventory,args.cutoff,args.prior_source)
