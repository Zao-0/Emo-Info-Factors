"""Source-only numerical patch; reads frozen delivery, never updates it.

The whitelist and anchored grammar intentionally leave complex releases alone.
Run from repository root; output is a separate consumption-layer patch.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[1]
DELIVERY = ROOT / 'data/structured_events/jin10/light_20261019/delivery'
OUTPUT = ROOT / 'data/structured_events/jin10/revised_20261020/patches/numeric_entities.json'
SPECIAL = {
    'doc_jin10_20261014203006520800': 'cpi',
    'doc_jin10_20261015172518831800': 'tiandiyuan',
    'doc_jin10_20261011162206735800': 'focusmedia',
    'doc_jin10_20260923130100802800': 'pmi',
}

# Explicitly reviewed metric labels. A label alone never triggers extraction:
# the entire source body must also match GRAMMAR and every unit must agree.
METRICS = set('''12个月贸易帐
ADP就业人数周度变动
CPI年率
CPI年率初值
CPI年率终值
CPI月率
CPI月率初值
CPI月率终值
GDP季率
GDP年率
GDP月率
Halifax季调后房价指数年率
Halifax季调后房价指数月率
Ivey季调后PMI
Ivey未季调PMI
L货币供应年率
L货币供应月率
M0货币供应年率
M1货币供应年率
M2货币供应年率
PPI年率
PPI月率
Rightmove平均房屋要价指数年率
Rightmove平均房屋要价指数月率
U6失业率
三个月GDP月率
买进外国债券
买进外国股票
产能利用率
今年迄今新增人民币贷款
今年迄今社会融资规模增量
以美元计算出口年率
以美元计算贸易帐
以美元计算进口年率
全职就业人口
全职就业人数
兼职就业人口
兼职就业人数
出口
出口年率
出口总额
出口物价指数年率
出口物价指数月率
初请失业金人数
初请失业金人数四周均值
制造业产出年率
制造业产出月率
制造业产能利用率
制造业库存月率
制造业库存装船比
制造业新订单月率
制造业未完成订单月率
制造业装船月率
加班工资年率
劳动现金收入年率
同步指标月率初值
商业库存月率
国内企业商品物价指数年率
国内企业商品物价指数月率
外资买进日债
外资买进日股
央行黄金和外汇储备
失业人数变化
失业人数月率
失业率
季调后CPI月率
季调后出口月率
季调后制造业就业人口
季调后制造业订单月率
季调后商品贸易帐
季调后失业率
季调后对欧盟贸易帐
季调后就业参与率
季调后工业产出年率
季调后工业产出月率
季调后政府部门就业人口
季调后核心CPI月率
季调后经常账
季调后贸易帐
季调后进口月率
季调后银行贷款年率
季调后除信托外银行贷款年率
季调后零售销售月率
季调后非农就业人口
季调后非欧盟贸易帐
实际收入月率
对欧盟贸易帐
就业人口
就业人数
就业参与率
工业产出年率
工业产出年率终值
工业产出月率
工业产出月率终值
工作日调整后制造业订单年率
工作日调整后工业产出年率
工厂订单月率
平均每小时工资年率
平均每小时工资月率
库存月率终值
建筑业PMI
建筑业产出年率
建筑业产出月率
成屋销售月率
所有家庭支出年率
所有家庭支出月率
扣除国防的工厂订单月率
扣除运输的工厂订单月率
批发库存月率终值
批发物价指数年率
批发物价指数月率
批发销售月率
政府预算
新屋开工
服务业PMI初值
服务业PMI终值
服务业指数年率
服务业指数月率
未季调CPI年率
未季调二手车和卡车通胀年率
未季调住房通胀年率
未季调失业率
未季调工业产出年率
未季调新车通胀年率
未季调核心CPI年率
未季调经常帐
未季调能源通胀年率
未季调贸易帐
未季调食品通胀年率
核心CPI年率初值
核心CPI年率终值
核心CPI月率初值
核心CPI月率终值
核心PPI年率
核心PPI月率
核心机械订单年率
核心机械订单月率
核心零售销售
核心零售销售月率
消费信贷
生产者/进口物价指数年率
生产者/进口物价指数月率
私人非农就业人数
红皮书商业零售销售年率
纽约联储1年通胀预期
经常帐
续请失业金人数
综合PMI终值
耐用品订单月率终值
营建许可月率
设备利用指数月率
调和CPI年率终值
调和CPI月率终值
货币供应M2月率
贸易帐
进口
进口年率
进口总额
进口物价指数年率
进口物价指数月率
零售销售
零售销售对照小组
零售销售年率
零售销售月率
零售销售量年率
零售销售额年率
领先指标月率初值
食品价格指数年率
食品价格指数月率'''.splitlines())
NUMBER = r'[-+]?\d+(?:\.\d+)?'
UNIT = r'(?:亿纽元|亿英镑|亿加元|亿日元|亿欧元|亿美元|万亿韩元|万亿美元|万亿元|亿元|万人|万户|%)?'
PLACE = r'中国香港|中国台湾|欧元区|西班牙|意大利|新西兰|新加坡|加拿大|澳大利亚|俄罗斯|美国|中国|德国|法国|英国|瑞士|越南|印度|日本|韩国'
GRAMMAR = re.compile(
    rf'^(?P<place>{PLACE})(?P<period>至\d+月\d+日当周|\d+月|第[一二三四]季度)'
    rf'(?P<metric>[^\s，。]+)\s+(?P<actual>{NUMBER})(?P<actual_unit>{UNIT})，'
    rf'(?:(?P<consensus_text>预期(?P<consensus>{NUMBER})(?P<consensus_unit>{UNIT}))，)?'
    rf'(?P<prior_text>前值(?:由(?P<prior_old>{NUMBER})(?P<prior_old_unit>{UNIT})修正为(?P<revised>{NUMBER})(?P<revised_unit>{UNIT})|(?P<prior>{NUMBER})(?P<prior_unit>{UNIT})))。$'
)


def body_evidence(event):
    body = [x for x in event.get('evidence', []) if x.get('locator', {}).get('reference') == 'body']
    return max(body or event.get('evidence', []), key=lambda x: len(x.get('quote', '')), default={})


def num(value):
    value = Decimal(str(value))
    return int(value) if value == value.to_integral_value() else float(value)


def measurement(metric, value, unit, period, role, raw_text, change_basis=None):
    obj = dict(metric=metric, value=num(value), unit=unit, period=period, role=role, raw_text=raw_text)
    if change_basis:
        obj['change_basis'] = change_basis
    return obj


def parse_release(event, quote):
    m = GRAMMAR.fullmatch(quote)
    if not m:
        return None, 'not_whitelisted_single_sentence_grammar'
    d = m.groupdict()
    if d['metric'] not in METRICS:
        return None, 'metric_not_whitelisted'
    unit = d['actual_unit']
    if not unit:
        if d['metric'] in {'Ivey季调后PMI', 'Ivey未季调PMI', '建筑业PMI', '服务业PMI初值', '服务业PMI终值', '综合PMI终值'}:
            unit = '指数点'
        else:
            return None, 'unit_not_explicit_or_unambiguous'
    for key in ['consensus', 'prior_old', 'revised', 'prior']:
        if d[key] is not None:
            observed = d[key + '_unit']
            if observed and observed != unit:
                return None, 'unit_mismatch'
            if not observed and unit != '指数点':
                return None, 'reference_unit_omitted'
    metric = d['place'] + d['metric']
    period = d['period']
    if d['metric'].startswith('今年迄今'):
        period += '今年迄今'
    basis = '同比' if '年率' in d['metric'] else ('环比' if '月率' in d['metric'] or '季率' in d['metric'] else None)
    actual_text = d['actual'] + d['actual_unit']
    ms = [measurement(metric, d['actual'], unit, period, 'actual', actual_text, basis)]
    comparisons = []
    delta_unit = '百分点' if unit == '%' else unit
    if d['consensus'] is not None:
        ms.append(measurement(metric, d['consensus'], unit, period, 'reported_consensus', d['consensus_text'], basis))
        comparisons.append(dict(metric=metric, actual=num(d['actual']), reference=num(d['consensus']), reference_role='reported_consensus', delta=num(Decimal(d['actual']) - Decimal(d['consensus'])), unit=delta_unit, derived=True, basis='同一原文实际值减报道预期；报道预期未做历史时点认证'))
    prior_period = '前值对应期间（原文未明示）'
    if d['revised'] is not None:
        ms.extend([
            measurement(metric, d['prior_old'], unit, prior_period, 'prior', '前值由' + d['prior_old'] + d['prior_old_unit'], basis),
            measurement(metric, d['revised'], unit, prior_period, 'revised_prior', '修正为' + d['revised'] + d['revised_unit'], basis),
        ])
        effective_prior, prior_role = d['revised'], 'revised_prior'
    else:
        ms.append(measurement(metric, d['prior'], unit, prior_period, 'prior', d['prior_text'], basis))
        effective_prior, prior_role = d['prior'], 'prior'
    comparisons.append(dict(metric=metric, actual=num(d['actual']), reference=num(effective_prior), reference_role=prior_role, delta=num(Decimal(d['actual']) - Decimal(effective_prior)), unit=delta_unit, derived=True, basis='同一原文实际值减有效前值；如有修正采用修正后前值，差额非同比或环比增速'))
    return dict(event_id=event['event_id'], source_document_id=body_evidence(event)['document']['document_id'], description=quote, measurements=ms, comparisons=comparisons, reason='完整单句实际/报道预期/前值格式的最小数字结构化；保留原单位、期间及前值修正，比较仅为明确标记的算术差'), None


def main():
    events = {}
    file_hashes = {}
    queue = []
    for path in sorted(DELIVERY.glob('structured_event_*.json')):
        file_hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        for record in json.loads(path.read_text('utf-8')):
            for event in record.get('events', []):
                events[event['event_id']] = event
                doc = record['document_id']
                if event.get('taxonomy', {}).get('event_type') == 'macro_release' and event.get('time', {}).get('known_from', '') >= '2026-10-02':
                    queue.append(event)
    selected = {body_evidence(e).get('document', {}).get('document_id'): e for e in events.values() if body_evidence(e).get('document', {}).get('document_id') in SPECIAL}
    assert set(selected) == set(SPECIAL), (selected.keys(), SPECIAL.keys())
    needed = defaultdict(set)
    for event in queue + list(selected.values()):
        ev = body_evidence(event)
        doc = ev['document']['document_id']
        document_day = doc[10:18]
        if re.fullmatch(r'20\d{6}', document_day):
            needed[document_day].add(doc)
        # News document IDs are short IDs, not timestamps. Never read a short
        # numeric ID as a calendar date; use the event's explicit timestamp.
        known_day = event.get('time', {}).get('known_from', '')[:10].replace('-', '')
        if re.fullmatch(r'20\d{6}', known_day):
            needed[known_day].add(doc)
    raw = defaultdict(list)
    for day, docs in needed.items():
        for channel in ('flash', 'news'):
            path = ROOT / f'data/raw_news/jin10/{channel}_{day}.json'
            if not path.exists():
                continue
            for record in json.loads(path.read_text('utf-8')):
                if record.get('document_id') in docs:
                    raw[record['document_id']].append(record)

    def check_source(event):
        ev = body_evidence(event)
        if ev.get('locator', {}).get('reference') != 'body':
            return 'no_body_evidence'
        doc = ev['document']['document_id']
        matches = [r for r in raw[doc] if hashlib.sha256(r.get('body', '').encode()).hexdigest() == ev.get('content_sha256')]
        if not matches:
            return 'source_hash_not_found_in_raw'
        if not any(r.get('body') == ev.get('quote') for r in matches):
            return 'event_quote_is_not_complete_source_body'
        return None

    patches = {}
    skips = []
    notes = []
    for event in queue:
        ev = body_evidence(event)
        problem = check_source(event)
        if not problem:
            patch, problem = parse_release(event, ev['quote'])
        if problem:
            skips.append(dict(event_id=event['event_id'], source_document_id=ev.get('document', {}).get('document_id'), reason=problem))
        else:
            patches[event['event_id']] = patch

    for doc, kind in SPECIAL.items():
        event = selected[doc]
        assert check_source(event) is None, (doc, check_source(event))
        ev, quote = body_evidence(event), body_evidence(event)['quote']
        if kind in {'cpi', 'pmi'}:
            patch, problem = parse_release(event, quote)
            assert problem is None, (doc, problem)
            expected = [Decimal('2.6'), Decimal('2.5'), Decimal('2.4')] if kind == 'cpi' else [Decimal('55.8'), Decimal('54.4'), Decimal('54.1')]
            assert [Decimal(str(x['value'])) for x in patch['measurements']] == expected
            expected_deltas = [Decimal('.1'), Decimal('.2')] if kind == 'cpi' else [Decimal('1.4'), Decimal('1.7')]
            assert [Decimal(str(x['delta'])) for x in patch['comparisons']] == expected_deltas
            patch['reason'] = '审查报告指定样例已人工逐项核对原文：实际值、报道预期、前值及其算术差；不认证报道预期的历史可得性'
        elif kind == 'tiandiyuan':
            patch = dict(event_id=event['event_id'], source_document_id=doc,
                description='天地源：2026年第三季度合同销售面积5.24万平方米，同比下降13.67%；合同销售金额7.26亿元，同比下降17.00%。2026年1—9月合同销售面积17.71万平方米，同比下降6.49%；合同销售金额23.8亿元，同比下降22.84%；新开工面积13.68万平方米，竣工面积9.15万平方米。', measurements=[], comparisons=[],
                reason='恢复被压缩遗漏的同比口径及各组数字期间；新开工和竣工均属于2026年1—9月，不反推未披露的上年水平')
            values = [
                ('合同销售面积','5.24','万平方米','2026年第三季度','合同销售面积5.24万平方米',None),
                ('合同销售面积同比增速','-13.67','%','2026年第三季度','同比下降13.67%','同比'),
                ('合同销售金额','7.26','亿元','2026年第三季度','合同销售金额7.26亿元',None),
                ('合同销售金额同比增速','-17','%','2026年第三季度','同比下降17.00%','同比'),
                ('合同销售面积','17.71','万平方米','2026年1-9月','合同销售面积17.71万平方米',None),
                ('合同销售面积同比增速','-6.49','%','2026年1-9月','同比下降6.49%','同比'),
                ('合同销售金额','23.8','亿元','2026年1-9月','合同销售金额23.8亿元',None),
                ('合同销售金额同比增速','-22.84','%','2026年1-9月','同比下降22.84%','同比'),
                ('新开工面积','13.68','万平方米','2026年1-9月','新开工面积13.68万平方米',None),
                ('竣工面积','9.15','万平方米','2026年1-9月','竣工面积9.15万平方米',None),
            ]
            for metric, value, unit, period, text, basis in values:
                assert text in quote
                patch['measurements'].append(measurement('天地源'+metric, value, unit, period, 'actual', text, basis))
        else:
            patch = dict(event_id=event['event_id'], source_document_id=doc,
                description='分众传媒拟以发行股份及支付现金方式收购成都新潮传媒集团股份有限公司股权，收到国家市场监督管理总局附加限制性条件批准经营者集中的反垄断审查决定。义务包括继续履行现有客户合同并保持服务水平、年度实际成交价不得超过生效前24个月对应城市价格、公平无歧视服务、放弃点位独家条款权利且新签续签不得约定独家及自动续约条款、完善反垄断合规制度等；限制性条件5年期满后可申请解除。交易尚需深交所审核、证监会同意注册等审批，存在不确定性。',
                participants=[
                    dict(mention='分众传媒', role='subject', resolution_status='unresolved'),
                    dict(mention='成都新潮传媒集团股份有限公司', role='acquisition_target', resolution_status='unresolved'),
                    dict(mention='国家市场监督管理总局', role='approving_regulator', resolution_status='unresolved'),
                    dict(mention='深交所', role='pending_review_regulator', resolution_status='unresolved'),
                    dict(mention='证监会', role='pending_registration_regulator', resolution_status='unresolved'),
                ], measurements=[], comparisons=[],
                reason='补齐收购标的及有条件批准机构，并区分尚待审核/注册的机构；未查询外部实体库，名称按原文保留为unresolved；不把有条件反垄断批准写成交易完成')
            for participant in patch['participants']:
                assert participant['mention'] in quote
        patches[event['event_id']] = patch
        notes.append(dict(source_document_id=doc, event_id=event['event_id'], source_body_sha256=ev['content_sha256'], raw_body_verified=True, manually_reviewed=True, source_quote=quote))

    assert len(patches) == len({p['event_id'] for p in patches.values()})
    for patch in patches.values():
        for comparison in patch['comparisons']:
            assert Decimal(str(comparison['delta'])) == Decimal(str(comparison['actual'])) - Decimal(str(comparison['reference']))
            assert comparison['derived'] is True
        assert patch['source_document_id'] == body_evidence(events[patch['event_id']])['document']['document_id']
    for path in DELIVERY.glob('structured_event_*.json'):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == file_hashes[path.name]
    queue_ids = {e['event_id'] for e in queue}
    automatic_ids = set(patches) & queue_ids
    # A manually processed special sample may also have been counted as skipped
    # by the single-sentence queue. Remove only if its manual patch is present.
    skips = [x for x in skips if x['event_id'] not in automatic_ids]
    assert len(automatic_ids) + len(skips) == len(queue)
    output = dict(
        event_patches=sorted(patches.values(), key=lambda x: (x['source_document_id'], x['event_id'])),
        source_notes=notes + [dict(policy='仅来源正文、完整全句和指标白名单；报道预期不等于事前认证共识；前值期间未明示时不推断。百分比值之差以百分点表示，其他差额保留原量纲。未涉及taxonomy、semantic_channels、外部数据或冻结文件改写。')],
        coverage=dict(
            source='data/structured_events/jin10/light_20261019/delivery/structured_event_*.json',
            cutoff='event.time.known_from >= 2026-10-02T00:00:00; no upper date beyond supplied delivery',
            queue_definition='main delivery macro_release events; only complete raw-body single-sentence actual/[reported_consensus]/prior releases admitted',
            macro_release_events_examined=len(queue), macro_release_events_patched=len(automatic_ids),
            macro_release_events_skipped=len(skips), skip_reason_counts=dict(Counter(x['reason'] for x in skips)),
            skipped=skips, special_documents_requested=list(SPECIAL), special_documents_patched=list(SPECIAL),
            total_event_patches=len(patches), measurement_count=sum(len(x['measurements']) for x in patches.values()), comparison_count=sum(len(x['comparisons']) for x in patches.values()),
            whitelist_metric_count=len(METRICS), manual_key_sample_count=4, frozen_delivery_unchanged_verified=True,
            validation='passed: complete raw body/hash match for every patch; unique event IDs and document binding; exact Decimal arithmetic; four manual sample assertions; queue coverage identity',
        ),
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n', 'utf-8')
    print(json.dumps({k:v for k,v in output['coverage'].items() if k!='skipped'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
