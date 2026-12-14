"""Source-bound channel guards and targeted corrections; never rewrites RC1.

The regular expressions only screen existing event scopes for conservative
effect suppression. They do not extract new events, resolve issuers, or certify
the remainder of a legacy event. Manually read cases are explicitly enumerated.
"""
from __future__ import annotations
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DELIVERY = ROOT / 'data/structured_events/jin10/light_20261019/delivery'
RAW = ROOT / 'data/raw_news/jin10'
OUT = ROOT / 'data/structured_events/jin10/revised_20261020/patches/legacy_axes.json'
REPORT = workspace_path('Web_GPT_REVIEW/审查报告20261020.md', root=ROOT)

NAMED = {
    'doc_jin10_20260921060139523800',
    'doc_jin10_20260923130109194800',
    'doc_jin10_20260917130436111800',
    'doc_jin10_20260916150132965800',
}
READ_REPRESENTATIVES = NAMED | {
    'doc_jin10_20260918232501626800',
    'doc_jin10_20260921092048521800',
    'doc_jin10_20260921143121534800',
    'doc_jin10_20260922113118138800',
    'doc_jin10_20260916150736494800',
    'doc_jin10_20260921091953291800',
    'doc_jin10_20260922140016668800',
    'doc_jin10_20260921163614136800',
    'doc_jin10_20260923101851840800',
    'doc_jin10_20260921104026260800',
    'doc_jin10_20260915200143378800',
    'doc_jin10_20260917032125630800',
    'doc_jin10_20260916140204097800',
    'doc_jin10_20260916150226857800',
    'doc_jin10_230564',
    'doc_jin10_20260921092553676800',
    'doc_jin10_20260921093300811800',
    'doc_jin10_20260921143932571800',
    'doc_jin10_20260924094607435800',
    'doc_jin10_20260921180811185800',
    'doc_jin10_230799',
    'doc_jin10_20260923134840157800',
}
# These two original scopes explicitly describe Jin10's own charts. Keeping the
# publisher as reporting subject is defensible; no economic-issuer approval is
# inferred. Neither receives a patch or an automatic error flag.
REVIEWED_PUBLISHER_REPORTS = {
    'evt_3adaf81b10bc3f6f42428e00', 'evt_1755d749a5a70e5b4bb5aefe',
}
# Read negative control: S&P Global is the reporter of freight prices here.
REVIEWED_NON_SECURITY_PRICING = {'evt_3659091c6265ff3b3a51d83f'}

SECURITY_SCOPE = re.compile(
    r'股价|股指期货|恒生|恒指|标普500|纳斯达克|道琼斯|KOSPI|日经225|A50|国债收益率|国债期货|元/股'
)
SECURITY_SOURCE = re.compile(
    r'股|国债|恒生|恒指|标普500|纳斯达克|纳指|道指|道琼斯|KOSPI|日经|A50|\.O|\.N|\.HK'
)
WIDE_SECURITY_SCREEN = re.compile(
    r'股价|股指期货|涨停|跌停|标普|纳斯达克|道琼斯|恒生|恒指|KOSPI|日经|指数期货|A50|国债收益率|国债期货|元/股'
)
TURNOVER_SCOPE = re.compile(r'成交额|成交量|成交金额')
DIRECT_LIQUIDITY_EVIDENCE = re.compile(r'买卖价差|订单簿|买盘深度|卖盘深度|市场深度|挂单深度|价格冲击|流动性枯竭')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_raw():
    result = {}
    for path in sorted(RAW.glob('*.json')):
        rows = read(path)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get('document_id') and row.get('content_hash'):
                result.setdefault(row['document_id'], {})[row['content_hash']['value']] = (row, path)
    return result


def bound_source(raw, document_id, event):
    """Require an exact saved body hash and a genuine source text-span quote."""
    for proof in event.get('evidence', []):
        if proof.get('document', {}).get('document_id') != document_id:
            continue
        hit = raw.get(document_id, {}).get(proof.get('content_sha256'))
        if not hit:
            continue
        row, path = hit
        body = row.get('body') or ''
        if hashlib.sha256(body.encode('utf-8')).hexdigest() != proof['content_sha256']:
            continue
        loc = proof.get('locator', {})
        field = loc.get('reference')
        text = row.get(field) if field in ('body', 'headline', 'publisher') else None
        if isinstance(text, str) and text[loc.get('start_char', -1):loc.get('end_char', -1)] == proof.get('quote'):
            if field == 'body':
                return row, path
    return None


def unresolved(mention):
    return {'mention': mention, 'role': 'subject', 'resolution_status': 'unresolved'}


def manual_patch(document_id, event, row):
    eid = event['event_id']
    base = {
        'event_id': eid, 'source_document_id': document_id,
        'representation': 'market_observation_untyped',
        'review_method': 'manual_targeted',
    }
    if document_id.endswith('20260921060139523800'):
        return base | {
            'description': '美股三大股指期货周一开盘微涨。',
            'participants': [unresolved('美股三大股指期货')],
            'exclude_semantic_channel_ids': ['pricing'],
            'reason': '逐字核对原文：这是股指期货行情，不是企业产品或服务售价；原文没有具名指数或幅度，不补。原有实体ID无可靠证券主数据绑定，保留提及为unresolved。',
        }
    if document_id.endswith('20260923130109194800'):
        descriptions = {
            'evt_63193e0e1718943901a7a63a': '会稽山股价午后跳水跌逾4%。',
            'evt_761722eab8d8161cad67ccf4': '会稽山股价早盘一度封板涨停。',
        }
        return base | {
            'description': descriptions[eid], 'participants': [unresolved('会稽山')],
            'exclude_semantic_channel_ids': ['pricing'],
            'reason': '逐字核对原文：午后跌逾4%与早盘一度涨停是两个时段的证券行情，不是酒类产品定价；保留逾、一度等边界，不把4%当作精确跌幅。不沿用未可靠绑定的实体ID。',
        }
    if document_id.endswith('20260917130436111800'):
        subjects = {
            'evt_06cc733302a6d1be23cff5d2': ('华东数控', '华东数控股价直线涨停。'),
            'evt_0b33e66c5e2badba87a06207': ('华中数控', '华中数控股价冲高。'),
            'evt_cb534a28b203b807a6a90dcf': ('科德数控', '科德数控股价冲高。'),
        }
        mention, description = subjects[eid]
        assert mention in row['body']
        return base | {
            'description': description, 'participants': [unresolved(mention)],
            'exclude_semantic_channel_ids': [],
            'reason': '逐字核对A股工业母机行情：被描述对象是具名公司的股票，金十是消息发布者，不能作为这三个行情事件的经济主体。原文未给股票代码，不补证券ID。',
        }
    if document_id.endswith('20260916150132965800'):
        return base | {
            'description': '2026年9月16日，沪深两市全天成交额18391.22亿元，较上一日增加2264.05亿元。沪市成交额8711.41亿元，前日7639.83亿元；成交量4.59亿手，前日4.41亿手。深市成交额9679.81亿元，前日8487.34亿元；成交量5.31亿手，与前日持平。宁德时代、中际旭创、新易盛、寒武纪、中国巨石成交额分别为239.8、214.71、159.06、149.67、127.76亿元。',
            'participants': [unresolved('沪深两市')],
            'exclude_semantic_channel_ids': ['market_liquidity'],
            'reason': '逐字核对原文：成交额及成交量衡量交易活动，不能直接证成买卖价差、深度等市场流动性改善。抑制market_liquidity，不删除原始数值证据或把成交增加改成资金净流入。',
        }
    raise AssertionError(document_id)


def main():
    raw = load_raw()
    files = sorted(DELIVERY.glob('structured_event_*.json'))
    hashes = {str(p.relative_to(ROOT)).replace('\\', '/'): sha(p) for p in files}
    events = []
    for path in files:
        for record in read(path):
            events.extend((record['document_id'], event) for event in record['events'])
    assert len({e['event_id'] for _, e in events}) == len(events)
    patches, risks, counts = {}, {}, Counter()
    source_controls = []
    for document_id in sorted(READ_REPRESENTATIVES):
        variants = raw.get(document_id, {})
        assert len(variants) == 1, (document_id, 'missing/ambiguous reviewed source')
        digest, (row, path) = next(iter(variants.items()))
        assert hashlib.sha256((row.get('body') or '').encode('utf-8')).hexdigest() == digest
        source_controls.append({
            'source_document_id': document_id, 'source_path': str(path.relative_to(ROOT)).replace('\\', '/'),
            'content_sha256': digest, 'whole_saved_source_read': True,
            'purpose': 'named_case' if document_id in NAMED else 'targeted_rule_representative_or_negative_control',
        })

    def risk(document_id, event, code, reason, handling):
        key = event['event_id']
        if key not in risks:
            risks[key] = {'event_id': key, 'source_document_id': document_id, 'reason': f'{code}: {reason}', 'handling': handling}
        else:
            risks[key]['reason'] += f'; {code}: {reason}'
            risks[key]['handling'] += '; ' + handling

    for document_id, event in events:
        eid = event['event_id']
        description = event['action']['description']
        channels = {x['channel_id'] for x in event.get('semantic_channels', [])}
        source = bound_source(raw, document_id, event)
        publisher = any(p['role'] == 'subject' and p['mention'] == '金十数据' for p in event['participants'])
        if publisher:
            counts['publisher_subject_events'] += 1
        if document_id in NAMED:
            assert source, (document_id, eid, 'named source must bind')
            patches[eid] = manual_patch(document_id, event, source[0])
            counts['named_manual_events'] += 1
            continue
        if eid == 'evt_e423b39b88da9f846c2379b4':
            assert source and document_id == 'doc_jin10_230799'
            patches[eid] = {
                'event_id': eid, 'source_document_id': document_id,
                'description': '富国银行投资研究院全球投资策略主管Paul Christopher预计标普500指数今年目标区间为7800至8000点；他认为美国经济能承受较高利率和通胀，并不认为收益率曲线会完全趋平或倒挂。',
                'participants': [unresolved('富国银行投资研究院'), {'mention': 'Paul Christopher', 'role': 'speaker', 'resolution_status': 'unresolved'}],
                'exclude_semantic_channel_ids': ['pricing'], 'representation': 'source_statement',
                'review_method': 'manual_targeted',
                'reason': '通读原文核准：这是机构策略师对证券指数的目标与观点，不是经营产品定价，也不是已发生的指数上涨。',
            }
            continue
        if publisher and eid not in REVIEWED_PUBLISHER_REPORTS:
            counts['publisher_subject_legacy_unreviewed'] += 1
            risk(document_id, event, 'legacy_unreviewed',
                 '发布者为subject；未逐条重审是合法报道署名还是错代经济对象，不判定全部错误。',
                 'preserve_source_and_reporting_attribution; require_subject_review_before_economic_entity_linkage')

        suppress = set()
        reasons = []
        if 'pricing' in channels:
            counts['pricing_effect_events_screened'] += 1
            clear_scope = (event['taxonomy']['event_subtype'] == 'price_measurement'
                           and SECURITY_SCOPE.search(description) and '标普全球' not in description)
            # Narrow extra guard: a short native A-share/HK/US equity bulletin
            # explicitly locates the limit-up/down scope in the equity market.
            short_equity = (source and len(source[0].get('body') or '') <= 300
                            and re.match(r'^(?:A股|港股|美股)', source[0].get('body') or '')
                            and re.search(r'涨停|跌停', description)
                            and event['taxonomy']['event_subtype'] == 'price_measurement')
            if (clear_scope or short_equity) and source and SECURITY_SOURCE.search(source[0]['body']):
                suppress.add('pricing')
                reasons.append('已有事件范围明确为证券报价、指数、债券收益率或证券涨跌停；只禁用产品/服务pricing效果，不批准该旧事件的其余语义。')
                counts['pricing_axis_suppressions_mechanical'] += 1
            elif WIDE_SECURITY_SCREEN.search(description) and eid not in REVIEWED_NON_SECURITY_PRICING:
                counts['pricing_context_risk_only'] += 1
                risk(document_id, event, 'pricing_context_legacy_unreviewed',
                     '宽筛命中证券或指数语境；当前保守规则未确认事件范围与原文绑定，不视为已确认错误。',
                     'preserve_original; targeted_scope_review_required; no_semantic_approval')

        if 'market_liquidity' in channels:
            counts['market_liquidity_effect_events_screened'] += 1
            turnover = TURNOVER_SCOPE.search(description) or any('turnover' in m.get('metric', '') for m in event.get('quantitative_evidence', []))
            support = '\n'.join(q['quote'] for q in event.get('evidence', []) if q.get('locator', {}).get('reference') == 'body')
            if turnover and source and not DIRECT_LIQUIDITY_EVIDENCE.search(support):
                suppress.add('market_liquidity')
                reasons.append('事件只以成交额、成交量、换手或持仓活跃度为该轴依据；这些观察不直接证成价差或深度等market_liquidity变化。保留原数值与来源。')
                counts['turnover_axis_suppressions_mechanical'] += 1
            else:
                counts['market_liquidity_risk_only'] += 1
                risk(document_id, event, 'market_liquidity_basis_legacy_unreviewed',
                     '其他资金流、融资余额或混合证据尚未逐项判断是否能支持该轴；未一律判错或抑制。',
                     'preserve_original; review_effect_basis_before_factor_use')
        if suppress:
            patches[eid] = {
                'event_id': eid, 'source_document_id': document_id,
                'exclude_semantic_channel_ids': sorted(suppress),
                'representation': ('source_statement' if event['event_status']['assertion_type'] != 'fact' or event['event_status']['status'] == 'planned' else 'market_observation_untyped'),
                'review_method': 'mechanical_axis_suppression', 'reason': ' '.join(reasons),
            }
            risk(document_id, event, 'axis_suppressed_legacy_unreviewed',
                 '仅已知误用效果被禁用；原文保留，主体、状态、数字与其余旧分类没有获得逐条人工批准。',
                 'apply_only_listed_channel_guards_and_representation; retain_legacy_unreviewed')

    assert counts['named_manual_events'] == 7
    assert NAMED == {p['source_document_id'] for p in patches.values() if p['source_document_id'] in NAMED}
    for patch in patches.values():
        assert patch['review_method'] in ('manual_targeted', 'mechanical_axis_suppression')
        original = next(e for doc, e in events if e['event_id'] == patch['event_id'])
        assert set(patch['exclude_semantic_channel_ids']) <= {x['channel_id'] for x in original['semantic_channels']}
        assert not any(p.get('entity_id') for p in patch.get('participants', []))
    assert all(sha(ROOT / name) == digest for name, digest in hashes.items())
    coverage = {
        'scope': 'Targeted legacy subject/economic-axis patch overlay; frozen RC1 and delivery are unchanged.',
        'source_only': True, 'external_enrichment': False,
        'input_event_count': len(events), 'input_delivery_file_count': len(files),
        'input_delivery_sha256': hashes, 'review_report_sha256': sha(REPORT),
        'counts': dict(sorted(counts.items())),
        'patch_events': len(patches), 'risk_queue_events': len(risks),
        'manual_targeted_patch_events': sum(p['review_method'] == 'manual_targeted' for p in patches.values()),
        'mechanical_axis_suppression_events': sum(p['review_method'] == 'mechanical_axis_suppression' for p in patches.values()),
        'source_read_controls': source_controls,
        'publisher_reporting_attribution_retained_after_targeted_read': sorted(REVIEWED_PUBLISHER_REPORTS),
        'non_security_pricing_control_retained': sorted(REVIEWED_NON_SECURITY_PRICING),
        'entity_resolution_policy': 'No reliable external issuer/security binding was present in the manually corrected cases; mentions remain unresolved, with no invented IDs.',
        'mechanical_guard_policy': 'Existing event scope plus exact saved-source evidence binding only. No new events, no remapping to a replacement factor, no whole-event approval.',
        'limits': 'All publisher-subject events are screened, not individually rereviewed. The 26 explicitly listed saved sources were read. Other mechanically guarded events have only axis-specific checks. Nonmatching records are not certified correct. The queue is not an error-rate estimate.',
        'consumer_contract': 'Apply event_patches by event_id+source_document_id; remove only exclude_semantic_channel_ids. Keep original taxonomy/effects in audit. market_observation_untyped/source_statement must not feed product-pricing or liquidity factors through original type fallback. Preserve legacy_unreviewed for mechanical patches and unresolved queue items.',
        'original_delivery_hashes_unchanged': True,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({'event_patches': sorted(patches.values(), key=lambda p: p['event_id']),
                               'risk_queue': sorted(risks.values(), key=lambda p: p['event_id']),
                               'coverage': coverage}, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({k: coverage[k] for k in ('patch_events', 'risk_queue_events', 'manual_targeted_patch_events', 'mechanical_axis_suppression_events', 'counts')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
