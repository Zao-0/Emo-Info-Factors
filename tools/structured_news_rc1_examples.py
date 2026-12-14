"""Two source-reviewed RC1 examples from the post-v8 news replay."""
import json

from schema_validation.validate import validate_bundle
from tools.cls_event_batch import Assembly, save
from workspace_paths import PROJECT_ROOT


SOURCE = PROJECT_ROOT / 'data/raw_news/cls'
OUT = PROJECT_ROOT / 'data/info_scope_audit/structured_20261126_20261127/news/rc1_examples'


class ReviewedExamples(Assembly):
    entity_snapshot_version = 'cls-source-local-20261130-examples'
    prompt_version = 'source-reviewed-rc1-20261130'
    extractor_version = 'cls-reviewed-examples-v1'


def metric(name, text, value, unit, value_type='level', currency=None):
    u = {'code': unit}
    if currency:
        u['currency'] = currency
    return dict(metric=name, raw=text, value=value, unit=u, value_type=value_type)


def reject(channel, reason):
    return dict(channel_id=channel, decision='reject', reason=reason)


SAMPLES = [
    ('tele_20261125.json','rec_cls_detail_2544077_4f0e26570fca',
     '4f0e26570fcaa53cbd0b5078b058dd6956a77521e9d38cec6ad2c20fcc9e59c6',dict(
         subtype='debt_issuance', verb='complete_bond_auction',
         summary='国家开发银行在上海清算所的第一期金融债券（第八次增发）完成招标。',
         quote='国家开发银行2026年在上海清算所第一期金融债券(第八次增发)已招标结束，中标收益率1.3324%，全场倍数3.05，边际倍数2.67。',
         participants=[dict(role='subject', mention='国家开发银行',entity_type='organization')],
         assertion='fact',status='completed',certainty='confirmed',stage='implementation',
         measurements=[metric('winning_yield','中标收益率1.3324%',1.3324,'percent'),
                       metric('bid_to_cover','全场倍数3.05',3.05,'ratio','ratio'),
                       metric('marginal_bid_ratio','边际倍数2.67',2.67,'ratio','ratio')],
         channel_decisions=[dict(channel_id='debt',decision='emit',entity='国家开发银行',direction='unknown',state='actual',
                                 reason='债券增发招标已结束。原文没有净债务变动或偿还的比较值。'),
                            reject('liquidity','未披露资金到账、用途或流动性变化。'),
                            reject('equity_share_count','公告仅涉及金融债。')])),
    ('tele_20261126.json','rec_cls_detail_2545546_27521e15c213',
     '27521e15c213bdbd624bb98c4cbe4cf48e3d936cc7920036ab9c96dcff6ebba3',dict(
         subtype='order_contract',verb='receive_bid_award',
         summary='华康洁净收到越南某电子洁净项目中标通知书，正式合同尚未签署。',
         quote='公司近日参与越南某电子洁净相关项目投标，于11月25日收到《中标通知书》，确认为中标供应商。中标金额为1117.05万美元，约合7494.07万元人民币，占公司2025年度经审计营收的3.28%。项目尚未签署正式合同，存在不确定性。',
         participants=[dict(role='subject',mention='华康洁净',entity_type='listed_company')],
         assertion='fact',status='reported',certainty='confirmed',stage='formal_announcement',
         measurements=[metric('winning_bid_amount','1117.05万美元',11170500,'currency',currency='USD'),
                       metric('equivalent_winning_bid_amount','约合7494.07万元人民币',74940700,'currency',currency='CNY'),
                       metric('bid_share_of_prior_annual_revenue','占公司2025年度经审计营收的3.28%',3.28,'percent','share')],
         channel_decisions=[dict(channel_id='demand',decision='emit',entity='华康洁净',direction='unknown',state='actual',
                                 reason='具名项目已中标，原文未发布可比较的订单总量、签约或收入确认。'),
                            reject('revenue','收入仅作为历史参照分母，项目尚未签约。')]))
]


def main():
    raw, decisions = [], []
    for filename, rid, digest, event in SAMPLES:
        row = next(x for x in json.loads((SOURCE/filename).read_bytes()) if x['record_id']==rid)
        assert row['content_hash']['value'] == digest
        raw.append(row)
        decisions.append(dict(source_record_id=rid,content_hash=digest,whole_source_read=True,
                              decision='retain',reason=event['summary'],events=[event],
                              review_meta={'model':'Codex','model_version':'interactive-source-review'}))
    assembly = ReviewedExamples(raw)
    events = [assembly.record(r,d) for r,d in zip(raw,decisions)]
    assembly.finalize_actions(events)
    bundle = dict(raw_news=raw,structured_event=events,entity=list(assembly.entities.values()),
                  economic_action=assembly.actions,event_cluster=assembly.clusters)
    receipt = validate_bundle([(kind,r) for kind,rows in bundle.items() for r in rows])
    for kind, rows in bundle.items():
        save(OUT/(kind+'.json'),rows)
    save(OUT/'source_review.json',decisions)
    save(OUT/'validation.json',dict(**receipt,record_counts={k:len(v) for k,v in bundle.items()},
        scope='Two source-reviewed examples. Public date defines the research window; extraction availability is recorded separately.'))
    print(receipt)


if __name__=='__main__':
    main()
