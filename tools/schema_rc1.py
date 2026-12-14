"""Canonical RC1 storage extensions; authoring uses the ontology registry source."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from copy import deepcopy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.0.0-rc1'


def apply():
    from build_schema_assets import obj, arr, enum, ref, cond, contract, save, S, CODE, N, UTC, I
    def read(name): return json.loads((workspace_path('schemas', root=ROOT) / (name + '.schema.json')).read_text(encoding='utf-8'))
    common = read('common'); d = common['$defs']
    d['measurement_id'] = {'type': 'string', 'pattern': '^msr_[a-z0-9][a-z0-9_-]{2,95}$'}
    d['derivation'] = obj({'operation': enum('subtract', 'relative_change'), 'input_measurement_ids': arr(ref('measurement_id'), 2, True),
        'method_version': S}, description='Ordered inputs [actual, reference]. subtract: actual-reference; relative_change: (actual/reference-1)*100. No semantic inference.')
    d['derivation']['properties']['input_measurement_ids']['maxItems'] = 2
    p = d['provenance']; p['properties']['source_type']['enum'].append('derived')
    p['properties']['derivation'] = ref('derivation')
    p['properties'].update({'rule_id': CODE, 'assumptions': arr(S), 'dependency_record_ids': arr(ref('record_id'), unique=True)})
    p['allOf'].append(cond('source_type', 'derived', {'required': ['derivation'], 'not': {'required': ['method']}}, {'not': {'required': ['derivation']}}))
    # Comparisons use the same provenance dialect as their surrounding measurement.
    d['comparison'] = obj({'comparison_type': enum('prior_period', 'prior_year_same_period', 'previous_quarter', 'consensus', 'company_guidance', 'analyst_estimate', 'policy_target', 'explicit_other_reference'),
        'reference': obj({'measurement_id': ref('measurement_id'), 'value': N, 'unit': ref('unit'), 'period': ref('period'), 'provenance': ref('provenance')}, ['value', 'unit', 'period', 'provenance']),
        'difference': obj({'measurement_id': ref('measurement_id'), 'value': N, 'unit': ref('unit'), 'difference_type': enum('absolute', 'relative')})}, ['comparison_type', 'reference'])
    d['value_cell']['properties']['value'] = {'type': ['number', 'string']}
    m = d['measurement']; m['properties'].update({'measurement_id': ref('measurement_id'), 'comparisons': arr(ref('comparison'))})
    m['required'].append('measurement_id'); m['properties']['value_type']['enum'].append('categorical')
    m['properties']['reference_period_type'] = enum('prior_period', 'prior_year_same_period', 'previous_quarter', 'explicit_other_reference')
    m['allOf'] = [cond('value_type', 'categorical', {'properties': {'measurement': {'properties': {'value': S}}, 'unit': {'properties': {'code': {'const': 'category'}}}}},
        {'properties': {'measurement': {'properties': {'value': N}}}})]
    # Feature/return cells remain numeric; categorical values are measurement-only.
    d['numeric_cell'] = deepcopy(d['value_cell']); d['numeric_cell']['properties']['value'] = N
    horizon = {'type': 'integer', 'minimum': 1, 'maximum': 20}
    d['target']['properties']['horizons'] = arr(horizon, 1, True)
    d['registry_versions']['properties'].update({k: {'const': VERSION} for k in ['semantic_channels', 'economic_directions', 'relationship_types', 'linkage_methods', 'taxonomy_channel_mappings']})
    d['registry_versions']['required'] = list(d['registry_versions']['properties'])
    for key in d['registry_versions']['properties']: d['registry_versions']['properties'][key] = {'const': VERSION}
    d['snapshots']['properties']['exposure'] = ref('snapshot_ref')
    d['snapshots']['required'].remove('relationship')
    save('schemas/common.schema.json', common)

    ontology = json.loads((workspace_path('ontology/v1/schemas/ontology_bundle.schema.json', root=ROOT)).read_text(encoding='utf-8'))
    od = ontology['$defs']
    # Root effects retain storage provenance and scope but share the ontology semantics.
    effect = deepcopy(od['effect'])
    def rewire(value):
        if isinstance(value, dict):
            for k, v in list(value.items()):
                if k == '$ref' and v.startswith('ontology_bundle.schema.json#/$defs/'):
                    value[k] = 'common.schema.json#/$defs/' + v.rsplit('/', 1)[1]
                else: rewire(v)
        elif isinstance(value, list):
            for v in value: rewire(v)
    rewire(effect)
    effect['properties']['provenance'] = ref('provenance')
    for key in ['record_id', 'known_from', 'available_at', 'event_id']:
        effect['properties'].pop(key); effect['required'].remove(key)
    # Inline IDs absent from old common definitions.
    effect['properties']['effect_id'] = od['effect']['properties']['effect_id']
    effect['properties']['link_id'] = ref('event_asset_id')
    event = read('structured_event'); e = event['$defs']['event']
    e['properties']['economic_action_id'] = ref('action_id')
    e['properties']['scope'] = ref('scope')
    e['properties']['review_trigger'] = enum('routine_policy', 'concrete_allegation', 'confirmed_violation', 'remediation', 'resolution')
    e['properties']['driver_ids'] = arr(S, unique=True); e['properties']['industry_ids'] = arr(CODE, unique=True)
    e['properties']['semantic_channels'] = arr(effect)
    e['required'] += ['economic_action_id', 'scope', 'semantic_channels', 'quantitative_evidence', 'driver_ids', 'industry_ids']
    e['properties']['taxonomy']['required'].append('event_subtype')
    save('schemas/structured_event.schema.json', event)

    identity = deepcopy(od['action_identity'])  # only inline scalar IDs, no refs
    contract('economic_action', {'economic_action_id': ref('action_id'), 'registry_versions': ref('registry_versions'),
        'identity': identity, 'identity_fingerprint': ref('sha256'), 'identity_status': enum('resolved', 'provisional'), 'identity_explanation': S,
        'events': arr(ref('event_ref'), 1, True), 'availability': ref('availability')})
    contract('event_episode', {'event_episode_id': ref('event_episode_id'), 'registry_versions': ref('registry_versions'), 'title': S,
        'economic_action_ids': arr(ref('action_id'), 1, True), 'independent_action_count': I,
        'transitions': arr(obj({'from_action_id': ref('action_id'), 'to_action_id': ref('action_id'),
            'relation': enum('responds_to', 'decides_after', 'implements', 'revises', 'cancels', 'resolves', 'related_to'),
            'known_from': UTC, 'evidence': arr(ref('event_ref'), 1, True)})), 'availability': ref('availability')})
    cluster = read('event_cluster'); cluster['properties']['cluster_kind'] = {'const': 'same_action'}
    cluster['properties']['economic_action_id'] = ref('action_id'); cluster['required'].append('economic_action_id')
    cluster['properties']['counts']['properties']['independent_action_count'] = {'type':'integer','minimum':0,'maximum':1}
    save('schemas/event_cluster.schema.json', cluster)
    exposure = {k: deepcopy(v) for k,v in od['exposure']['properties'].items() if k not in ['record_id','known_from','available_at','valid_from','valid_to','provenance','scope']}
    exposure.update({'scope': ref('scope'), 'temporal': ref('temporal'), 'provenance': ref('provenance'), 'evidence': arr(ref('evidence')), 'registry_versions': ref('registry_versions')})
    contract('exposure', exposure)
    snap = read('snapshot'); snap['properties']['kind']['enum'].append('exposure'); save('schemas/snapshot.schema.json', snap)
    link = read('event_asset'); lp = link['properties']
    lp['linkage_method'] = lp.pop('link_type'); link['required'].remove('link_type'); link['required'].append('linkage_method')
    lp['event_role'] = CODE
    lp['hierarchy_path'] = arr(ref('entity_id'), 2, True)
    lp['driver_id'] = S; lp['industry_id'] = CODE
    lp['support_record_ids'] = arr(ref('record_id'), 1, True); link['required'].append('support_record_ids')
    for key in ['graph_path', 'graph_distance', 'max_graph_distance']: link['required'].remove(key)
    link['allOf'] = [
        {'if': {'required': ['max_graph_distance'], 'properties': {'max_graph_distance': {'minimum': 2}}}, 'then': {'required': ['graph_depth_override_reason']}},
        cond('linkage_method', 'relationship_graph', {'required': ['graph_path','graph_distance','max_graph_distance'], 'properties': {'graph_path': {'minItems': 1}, 'snapshots':{'required':['relationship']}}},
            {'not': {'anyOf': [{'required': [k]} for k in ['graph_path','graph_distance','max_graph_distance']]}}),
        cond('linkage_method','entity_hierarchy', {'required':['hierarchy_path']}, {'not':{'required':['hierarchy_path']}}),
        {'if': {'properties': {'linkage_method': {'enum':['profile_exposure','macro_exposure','regulatory_exposure']}}}, 'then': {'required':['driver_id'], 'properties':{'snapshots':{'required':['exposure']}}}},
        cond('linkage_method','industry_scope',{'required':['industry_id']})]
    save('schemas/event_asset.schema.json', link)
    for name in ['impact_output', 'quant_dataset']:
        schema = read(name)
        def horizons(node):
            if isinstance(node, dict):
                if '$ref' in node and node['$ref'] == 'common.schema.json#/$defs/value_cell': node['$ref'] = 'common.schema.json#/$defs/numeric_cell'
                if 'horizon_sessions' in node.get('properties', {}) and 'const' not in node['properties']['horizon_sessions']: node['properties']['horizon_sessions'] = horizon
                if node.get('type') == 'array' and 'horizon_sessions' in node.get('items',{}).get('properties',{}):
                    node['allOf'] = [{'contains': {'type':'object','properties':{'horizon_sessions':{'const':h}},'required':['horizon_sessions']},'minContains':0,'maxContains':1} for h in range(1,21)]
                for v in node.values(): horizons(v)
            elif isinstance(node,list):
                for v in node: horizons(v)
        horizons(schema)
        if name == 'quant_dataset': schema['$defs']['row']['properties']['labels']['minItems'] = 1
        save('schemas/'+name+'.schema.json',schema)
    save('config/default_experiment.json', {'config_version':VERSION, 'horizons':[1,3,5], 'offset_unit':'trading_session', 'entry_offset':1, 'base_formula':'close[t+1+h]/close[t+1]-1'})
