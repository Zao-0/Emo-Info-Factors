"""PIT command line. Queries never silently select the current profile."""
import argparse,json
from .production import WORK,CONTRACT_ROOT
from .store import GraphStore


def main():
    p=argparse.ArgumentParser(description='02A point-in-time lookup and replay')
    p.add_argument('--db',default=str(WORK/'graph.sqlite'))
    p.add_argument('--contract',default=str(CONTRACT_ROOT))
    p.add_argument('--mode',choices=['public_information_replay','operational_replay'],default='public_information_replay')
    s=p.add_subparsers(dest='command',required=True)
    for cmd in ('lookup','neighbors','replay'):
        q=s.add_parser(cmd);q.add_argument('--known-at',required=True);q.add_argument('--valid-at')
        if cmd!='replay':q.add_argument('--entity-id',required=True)
        if cmd=='neighbors':q.add_argument('--max-hops',type=int,choices=[1,2],default=1)
    q=s.add_parser('record');q.add_argument('record_id')
    q=s.add_parser('snapshots');q.add_argument('--quarter')
    a=p.parse_args();store=GraphStore(a.db,a.contract,readonly=True)
    if a.command=='record':result=store.get_record(a.record_id)
    elif a.command=='snapshots':result=[r for _,r in store.records('snapshot') if not a.quarter or r.get('quarter')==a.quarter]
    else:
        kwargs={'known_at':a.known_at,'valid_at':a.valid_at or a.known_at,'mode':a.mode}
        if a.command=='lookup':result=store.get_entity(a.entity_id,**kwargs)
        elif a.command=='neighbors':result=store.neighbors(a.entity_id,max_hops=a.max_hops,**kwargs)
        else:result=store.state(**kwargs)
    print(json.dumps(result,ensure_ascii=False,indent=2));store.close()


if __name__=='__main__':main()
