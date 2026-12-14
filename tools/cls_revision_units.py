"""Conservative scalar normalization into units already registered by RC1.

No new vocabulary is installed here. Ambiguous/range/multiple quantities stay
categorical with their existing source-specific unit-gap candidates.
"""
import re,json
from decimal import Decimal

NUMBER=r'(?P<number>[+-]?\d[\d,]*(?:\.\d+)?)'
PREFIX=r'(?P<prefix>约|近|超|超过|不足|至少|不超过|不低于|最多|最低|最高|大于|小于)?'
SCALE=r'(?P<scale>万亿|亿|万|千)?'
SUFFIX=r'(?P<suffix>左右|以上|以下|以上左右|余|多)?'
SCALES={None:Decimal(1),'千':Decimal(1000),'万':Decimal(10000),'亿':Decimal(100000000),'万亿':Decimal(1000000000000)}
POWER={'千瓦':Decimal('.001'),'kW':Decimal('.001'),'KW':Decimal('.001'),'兆瓦':Decimal(1),'MW':Decimal(1),'吉瓦':Decimal(1000),'GW':Decimal(1000)}
CURRENCIES={'人民币':'CNY','元':'CNY','美元':'USD','美金':'USD','欧元':'EUR','港元':'HKD','港币':'HKD','新台币':'TWD'}
DENOMINATORS={'股':'share','吨':'tonne','公斤':'kilogram','千克':'kilogram','盎司':'troy_ounce','桶':'barrel','磅':'pound','瓶':'bottle','平方米':'square_metre','平方公尺':'square_metre','千英热单位':'thousand_btu','百万英热单位':'million_btu','MMBtu':'million_btu'}

def scalar(raw):
    text=raw.strip().replace('，',',')
    rules=[('power',r'(?P<unit>千瓦|kW|KW|兆瓦|MW|吉瓦|GW)'),
           ('price',r'(?P<currency>新台币|美元|美金|欧元|港元|港币|人民币|元)(?:/|每)(?P<denominator>百万英热单位|千英热单位|MMBtu|平方米|平方公尺|公斤|千克|盎司|股|吨|桶|磅|瓶)'),
           ('native_currency',r'(?P<unit>新台币)'),
           ('duration',r'(?P<unit>天|日)'),
           ('vehicle_count',r'(?P<unit>辆)')]
    for kind,tail in rules:
        m=re.fullmatch(PREFIX+NUMBER+SCALE+tail+SUFFIX,text)
        if not m:continue
        d=m.groupdict();number=Decimal(d['number'].replace(',',''));scale=SCALES[d['scale']]
        if kind=='power':factor=scale*POWER[d['unit']];unit={'code':'megawatt'}
        elif kind=='price':factor=scale;unit={'code':'currency_per_unit','currency':CURRENCIES[d['currency']],'denominator':DENOMINATORS[d['denominator']]}
        elif kind=='native_currency':factor=scale;unit={'code':'currency','currency':'TWD'}
        elif kind=='duration':factor=scale
        else:factor=scale;unit={'code':'count'}
        if kind=='duration':unit={'code':'calendar_day'}
        value=number*factor
        if kind=='vehicle_count' and (value<0 or value!=value.to_integral_value()):continue
        value=int(value) if value==value.to_integral_value() else float(value)
        prefix=d.get('prefix');suffix=d.get('suffix')
        qualifier=('approximate' if prefix in ['约','近'] or suffix=='左右' else
            'strict_lower_bound' if prefix in ['超','超过','大于'] or suffix in ['余','多'] else
            'strict_upper_bound' if prefix in ['不足','小于'] else
            'inclusive_lower_bound' if prefix in ['至少','不低于','最低'] or suffix=='以上' else
            'inclusive_upper_bound' if prefix in ['不超过','最多','最高'] or suffix=='以下' else 'exact_as_reported')
        qualifiers=[]
        if prefix in ['约','近'] or suffix in ['左右','以上左右']:qualifiers.append('approximate')
        if prefix in ['超','超过','大于'] or suffix in ['余','多']:qualifiers.append('strict_lower_bound')
        if prefix in ['不足','小于']:qualifiers.append('strict_upper_bound')
        if prefix in ['至少','不低于','最低'] or suffix in ['以上','以上左右']:qualifiers.append('inclusive_lower_bound')
        if prefix in ['不超过','最多','最高'] or suffix=='以下':qualifiers.append('inclusive_upper_bound')
        if not qualifiers:qualifiers=['exact_as_reported']
        qualifier=qualifiers[0] if len(qualifiers)==1 else 'compound_qualified_quantity'
        return {'value':value,'unit':unit,'source_number':str(number),'source_scale':str(scale),
                'normalization_multiplier':str(factor),'source_unit':d.get('unit') or d['currency']+'/'+d['denominator'],
                'qualifier':qualifier,'qualifiers':qualifiers,'eligible_as_exact_numeric_factor':qualifiers==['exact_as_reported'],'raw':raw,'rule':kind}
    return None

def review_key(source_record_id,metric,raw):
    return (source_record_id,metric,raw)

def normalize(annotations,reviews=None):
    reviewed={}
    if reviews is not None:
        for r in reviews:
            key=review_key(r['source_record_id'],r['before']['metric'],r['raw'])
            if key in reviewed:assert reviewed[key]['decision']==r['decision'],'Conflicting unit reviews'
            reviewed[key]=r
    audit=[]
    for a in annotations:
        for event_index,e in enumerate(a['events']):
            for i,m in enumerate(e.get('measurements',[])):
                if m['unit'].get('code')!='category':continue
                n=scalar(m['raw'])
                if n is None:continue
                if any(token in m['metric'] for token in ['drop','decline','reduction','change']) and n['value']>0:
                    # A categorical decline can encode a signed change. Its
                    # unsigned magnitude alone cannot determine signed value.
                    if any(-n['value'] in g.get('numeric_candidates',[]) for g in a.get('unit_gaps',[]) if isinstance(g,dict)):continue
                if n['rule']=='native_currency' and 'price' in m['metric']:
                    if e['subtype']!='target_price_revision':continue
                    n['unit']={'code':'currency_per_unit','currency':'TWD','denominator':'share'}
                    n['denominator_basis']='Equity target-price event; denomination is per share, not an undenominated cash amount.'
                # Rates/clinical schedules can mention a duration as context.
                # Only scalar categorical quantities exactly matching the raw
                # span enter here, never prose totals or product-version text.
                old={k:m[k] for k in ['metric','value','unit','value_type']}
                if reviews is not None:
                    key=review_key(a['source_record_id'],m['metric'],m['raw'])
                    assert key in reviewed,('Missing source-grounded unit migration review',key)
                    decision=reviewed[key]
                    assert decision['before']==old,('Stale unit review',key)
                    assert decision['decision'] in ['accept','reject']
                    if decision['decision']=='reject':continue
                m.update(value=n['value'],unit=n['unit'],value_type='count' if n['unit']['code']=='count' else 'level')
                if n['rule']=='power':m['metric']=re.sub(r'_kw(?=_|$)','_mw',m['metric'])
                audit.append(dict(source_record_id=a['source_record_id'],event_index=event_index,
                    measurement_index=i,metric=m['metric'],before=old,after={k:m[k] for k in old},
                    normalization=n,reason='Exact scalar source quantity normalized into an already registered RC1 unit; no new unit registry or estimated quantity.'))
                if reviews is not None:audit[-1]['semantic_review_reason']=decision['reason']
    return audit
