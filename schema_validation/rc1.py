"""RC1 semantic rules shared by the storage records and canonical registries."""
import json
import math
from functools import lru_cache
from .measurements import validate_measurements
from workspace_paths import resolve_contract_root


@lru_cache(maxsize=4)
def registry(root, name):
    return json.loads((resolve_contract_root(root) / 'registries' / (name+'_v1.json')).read_text(encoding='utf-8'))


def validate_event(event, root):
    from .validate import require, canonical_hash
    channels = {x['channel_id']:x for x in registry(root,'semantic_channels')['entries']}
    mappings = registry(root,'taxonomy_channel_mappings')['entries']
    rules = {x['rule_id']:x for x in registry(root,'taxonomy_channel_mappings')['inference_rules']}
    measurements = event['quantitative_evidence']
    validate_measurements(measurements, require)
    by_id = {m['measurement_id']:m for m in measurements}
    effects = event['semantic_channels']
    require(len({e['effect_id'] for e in effects}) == len(effects), 'duplicate effect ID')
    for effect in effects:
        cid, direction = effect['channel_id'], effect['economic_direction']
        require(cid in channels, 'unknown semantic channel')
        require(direction in channels[cid]['allowed_directions'], 'direction invalid for channel axis')
        require(effect['provenance']['source_type'] != 'derived', 'mathematical derivation belongs to measurement')
        components = effect['components']
        opposite = {'increase','decrease'} <= {c['direction'] for c in components}
        require(not opposite or direction == 'mixed', 'material opposing components require mixed even with stable aggregate')
        basis = {'mixed':'opposing_components', 'unknown':'no_direction_evidence', 'unchanged':'explicit_stability', 'not_applicable':'categorical_transition'}
        require(effect['direction_basis'] in ([basis[direction]] if direction in basis else ['explicit_change','rule_inference']), 'direction basis mismatch')
        if direction == 'mixed':
            require(opposite and len({canonical_hash(c['scope']) for c in components}) > 1, 'mixed needs distinct opposing components')
        if direction == 'unknown': require(effect['direction_evidence_status'] in ['insufficient','conflicting_sources'], 'unknown is not supported direction')
        else: require(effect['direction_evidence_status'] == 'supported', 'direction needs supported evidence')
        subtype, typ = event['taxonomy']['event_subtype'], event['taxonomy']['event_type']
        eligible = any(m['event_type']==typ and subtype in m['event_subtypes'] and m['channel_id']==cid for m in mappings)
        p = effect['provenance']
        if p['source_type']=='inferred':
            rule = p.get('rule_id')
            require(bool(p.get('assumptions')), 'semantic inference needs explicit assumptions')
            matches = [m for m in mappings if m['rule_id']==rule and m['event_type']==typ and subtype in m['event_subtypes'] and m['channel_id']==cid]
            require(bool(matches) or rule in rules and rules[rule]['to_channel']==cid, 'inference mapping mismatch')
            if rule in rules: eligible = True
        require(eligible, 'no eligible subtype-channel mapping')
        if typ=='investigation_action' and cid in ['supplier_risk','customer_risk'] and direction=='increase':
            require(event.get('review_trigger') in ['concrete_allegation','confirmed_violation'], 'routine review cannot imply increased risk')
        participant_ids = {p['entity_id'] for p in event['participants'] if p['resolution_status']=='resolved'}
        if effect['perspective']=='source': require(effect['entity_id'] in participant_ids, 'source effect is not about event participant')
        if event['event_status']['conditional']: require(effect['state']=='conditional', 'conditional event cannot become actual')
        elif event['event_status']['status']=='planned': require(effect['state'] in ['planned','expected'], 'planned event cannot become actual')
        for mr in effect['measurement_refs']:
            require(mr['measurement_id'] in by_id, 'measurement reference missing')
            m=by_id[mr['measurement_id']]
            if mr['role']=='direct':
                require(m['scope']==effect['scope'], 'direct measurement scope mismatch')
                require(m['metric'] in channels[cid]['typical_measurements'], 'measurement axis mismatch')
                if m['value_type'] in ['relative_change','absolute_change'] and direction in ['increase','decrease','unchanged'] and m['measurement']['status']=='present':
                    v=m['measurement']['value']
                    require(direction==('increase' if v>0 else 'decrease' if v<0 else 'unchanged'), 'direction contradicts signed source change')
        if 'unsigned_change' in effect:
            u=effect['unsigned_change']; require({'measurement_id':u['measurement_id'],'role':'direct'} in effect['measurement_refs'], 'magnitude requires direct measurement')
            m=by_id[u['measurement_id']]
            require(m['value_type'] in ['relative_change','absolute_change'] and m['measurement']['status']=='present', 'level is not a change magnitude')
            require(u['value']==abs(m['measurement']['value']), 'magnitude differs from source change')
        if effect['perspective']=='target':
            require(p['source_type']=='inferred' and 'unsigned_change' not in effect and all(r['role']!='direct' for r in effect['measurement_refs']), 'cross-entity magnitude transfer forbidden')


def validate_actions(records):
    from .validate import require, canonical_hash, known, instant
    events = {(r['record_id'],e['event_id']):e for k,r in records if k=='structured_event' for e in r['events']}
    action_list = [r for k,r in records if k=='economic_action']
    actions = {a['economic_action_id']:a for a in action_list}
    require(len(actions)==len(action_list), 'duplicate economic action identity')
    for a in actions.values():
        fingerprint=canonical_hash(a['identity'])
        require(a['identity_fingerprint']==fingerprint and a['economic_action_id']=='act_'+fingerprint[:24], 'action fingerprint mismatch')
        if a['identity_status']=='provisional': require(len(a['events'])==1, 'provisional actions cannot deduplicate reports')
        for pin in a['events']:
            key=(pin['record_id'],pin['event_id']); require(key in events,'action member event missing')
            e=events[key]
            require(e['economic_action_id']==a['economic_action_id'], 'action membership mismatch')
            for role,field in [('subject','actor_entity_ids'),('object','object_entity_ids')]:
                require(sorted(p['entity_id'] for p in e['participants'] if p['role']==role and p['resolution_status']=='resolved')==a['identity'][field], 'independent actor/object merged')
            require(all(e['taxonomy'][x]==a['identity'][x] for x in ['event_type','event_subtype']), 'different action mechanisms merged')
            require(a['identity']['scope_key']==canonical_hash(e['scope']), 'action scope identity mismatch')
            require(instant(e['time']['known_from'])<=instant(known(a)), 'future action member')
    for key,e in events.items():
        require(e['economic_action_id'] in actions, 'event action missing')
        require({'record_id':key[0],'event_id':key[1]} in actions[e['economic_action_id']]['events'], 'event absent from action membership')
    clustered=set()
    for k,r in records:
        if k=='event_cluster':
            aid=r['economic_action_id'];require(aid in actions,'cluster action missing')
            require(aid not in clustered,'duplicate canonical action cluster');clustered.add(aid)
            require({m['action_id'] for m in r['members']}=={aid}, 'same-action cluster has independent actions')
            require({canonical_hash(m['event']) for m in r['members']}=={canonical_hash(e) for e in actions[aid]['events']}, 'cluster must cover exactly one action')
        if k=='event_episode':
            ids=set(r['economic_action_ids']);require(ids<=set(actions), 'episode action missing')
            require(r['independent_action_count']==sum(actions[aid]['identity_status']=='resolved' for aid in ids), 'episode action count mismatch')
            for aid in ids: require(instant(known(actions[aid]))<=instant(known(r)), 'future action in episode')
            for edge in r['transitions']:
                require({edge['from_action_id'],edge['to_action_id']}<=ids and edge['from_action_id']!=edge['to_action_id'], 'invalid episode transition')
                require(instant(edge['known_from'])<=instant(known(r)), 'future episode transition')
                for pin in edge['evidence']:
                    key=(pin['record_id'],pin['event_id']);require(key in events,'episode evidence event missing')
                    require(instant(events[key]['time']['known_from'])<=instant(edge['known_from']), 'future episode evidence')
    require(clustered==set(actions), 'action missing canonical cluster')
    links={r['event_asset_id']:r for k,r in records if k=='event_asset'}
    by_record={r['record_id']:r for k,r in records}
    for key,event in events.items():
        for effect in event['semantic_channels']:
            if effect['perspective']!='target':continue
            require(effect['link_id'] in links,'target effect missing link')
            link=links[effect['link_id']]
            require(link['event']=={'record_id':key[0],'event_id':key[1]} and effect['entity_id']==link['target_entity_id'],'target effect link mismatch')
            mode_key='known_from' if link['decision']['availability_mode']=='public_information_replay' else 'available_at'
            cutoff=instant(link['decision']['decision_cutoff'])
            require(instant(event['time'][mode_key])<cutoff,'future target effect')
            deps=effect['provenance'].get('dependency_record_ids',[])
            require(set(deps)<=set(by_record),'target effect dependency missing')
            from .validate import as_of_time
            for rid in deps:require(as_of_time(by_record[rid],link['decision']['availability_mode'])<cutoff,'future target inference dependency')
            if effect['provenance'].get('rule_id')=='infer_input_price_to_cost':
                candidates=[by_record[rid] for rid in deps if rid in link['support_record_ids'] and 'exposure_kind' in by_record[rid]]
                require(any(x['entity_id']==effect['entity_id'] and x['exposure_kind']=='input_commodity' and x['driver_id']==link.get('driver_id') and x['sensitivity']=='same_direction' for x in candidates),'input-cost inference lacks matching sensitivity exposure')
                require(effect['state']=='conditional','cost pressure inference is conditional')


def validate_link(link, event, snapshots, root):
    from .validate import require, instant, point_start, as_of_time
    method=link['linkage_method']; methods={x['linkage_method']:x for x in registry(root,'linkage_methods')['entries']}
    require(method in methods, 'unknown linkage method')
    require(set(methods[method]['required_snapshots'])<=set(snapshots), 'missing linkage snapshot')
    members={rid:r for collection in snapshots.values() for rid,r in collection.items()}
    require(set(link['support_record_ids'])<=set(members), 'link support outside snapshots')
    cutoff=instant(link['decision']['decision_cutoff'])
    for rid in link['support_record_ids']:
        r=members[rid]
        require(as_of_time(r,link['decision']['availability_mode'])<cutoff,'future linkage support')
        if 'temporal' in r:
            t=r['temporal']
            require(t['valid_from'] is None or point_start(t['valid_from'])<cutoff,'inactive linkage support')
            require(t['valid_to'] is None or cutoff<point_start(t['valid_to']),'expired linkage support')
    entities={e['entity_id']:e for e in snapshots['entity'].values()}
    target=entities[link['target_entity_id']]
    require(target['record_id'] in link['support_record_ids'] and link['decision']['security']['record_id'] in link['support_record_ids'], 'issuer and security evidence must be pinned support')
    roles={'direct_entity':'direct','entity_hierarchy':'direct','profile_exposure':'exposure','macro_exposure':'macro','regulatory_exposure':'regulatory','industry_scope':'industry'}
    if method in roles: require(link['event_role']==roles[method], 'link role mismatch')
    participants={p['entity_id'] for p in event['participants'] if p['resolution_status']=='resolved'}
    if method=='direct_entity': require(link['target_entity_id'] in participants,'direct link needs resolved participant')
    if method=='entity_hierarchy':
        path=link['hierarchy_path']
        require(path[0] in participants and path[-1]==target['entity_id'], 'invalid hierarchy endpoints')
        for a,b in zip(path,path[1:]): require(a in entities and b in entities[a]['parent_entity_ids'], 'hierarchy crosses siblings')
    if method=='relationship_graph':
        relations={x['relationship_type']:x for x in registry(root,'relationship_types')['entries']}
        for edge in link['graph_path']:
            rid=edge['relationship']['record_id'];require(rid in link['support_record_ids'],'graph edge not in support')
            relation=members[rid]
            products=relation['scope'].get('products',[])
            require(not products or set(products)&set(event['scope'].get('products',[])), 'product scope contamination')
        if len(link['graph_path'])==1:
            edge=link['graph_path'][0]; relation=members[edge['relationship']['record_id']]
            rt=relations[relation['relationship_type']]
            if edge['traversal']=='reverse': rt=relations[rt['inverse']]
            require(link['event_role']==rt['source_event_role_for_target'],'graph role contradicts direction')
    if method in ['profile_exposure','macro_exposure','regulatory_exposure']:
        require(link['driver_id'] in event['driver_ids'], 'exposure driver mismatch')
        candidates=[r for rid,r in snapshots.get('exposure',{}).items() if rid in link['support_record_ids'] and r['entity_id']==target['entity_id'] and r['driver_id']==link['driver_id']]
        require(bool(candidates), 'no matching exposure support')
        if method=='macro_exposure': require(any(r['exposure_kind']=='macro' for r in candidates),'macro linkage needs macro exposure')
        if method=='regulatory_exposure': require(any(r['exposure_kind']=='regulatory' and set(r['scope'].get('geographies',[]))&set(event['scope'].get('geographies',[])) for r in candidates),'regulatory jurisdiction mismatch')
    if method=='industry_scope': require(link['industry_id'] in event['industry_ids'] and link['industry_id'] in target['profile'].get('industry',[]),'industry membership mismatch')
