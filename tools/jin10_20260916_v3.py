"""Bounded v3 rerun, based on immutable r4 v2 candidates and the same raw input.

Run: python tools/jin10_20260916_v3.py
Then run the full validator, reports and --compact. Never mutates v2/RC1.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter,defaultdict
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
import hashlib,json,re,sys,zipfile,random

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tools'))
from jin10_20260916_store import DAY,read_json,read_bytes
STAGE=DAY/'v3';SUPPORT=STAGE/'support';MAIN=DAY/'structured_event_20260916_v3.json'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,obj):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
def read_v3(name):
    p=SUPPORT/name
    if p.exists():return json.loads(p.read_text(encoding='utf8'))
    with zipfile.ZipFile(DAY/'support/v3_support.zip') as z:return json.loads(z.read(name))
def contract_hashes():
    # Keep historical logical names even when their physical directories move.
    protected = {}
    for directory in ['schemas','registries','ontology/v1','ontology']:
        source = workspace_path(directory, root=ROOT)
        for path in source.rglob('*'):
            if path.is_file() and '__pycache__' not in path.parts:
                protected[directory + '/' + path.relative_to(source).as_posix()] = sha(path)
    for name in ['FINALIZATION.md','SCHEMA_DESIGN_NOTES.md']:
        protected[name] = sha(workspace_path(name, root=ROOT))
    return protected

FLAGS={
 'explicit_company_action':r'融资|收购|回购|裁员|推出|推出|部署|签署|研发|投产|生产线|量产|订单|新产品|发布Java|注册证书|分红|股息|供应商',
 'explicit_policy_action':r'批准|新规|法案|征税|税率|减税|禁令|暂停出售|停止出售|指导意见|印发|立法|法令|关税|条例|许可|行政指导',
 'explicit_numerical_economic_change':r'(?:上升|下降|增加|减少|增长|同比|环比|前值|预期|产量|库存|金额|融资|亿|万).{0,18}[-+]?\d',
 'explicit_future_plan':r'计划|预计|目标|拟|将于|将.*(?:投入|提供|生产|推出|增加|设立|部署)',
}
PROMO=re.compile(r'点击观看|直播|盯盘神器|期货热点追踪|期货热图|更多交易小工具|欢迎.*订阅')
CALENDAR=re.compile(r'将于十分钟后|今日重点关注的财经数据|【预告|听证会结束')
MARKET=re.compile(r'股价|指数|收盘|开盘|涨停|跌停|港股|A股|美股|涨幅|跌幅|上涨|下跌|盘中|资金.*流|净买|净卖|主力合约|Hibor|shibor|收益率|同业拆息|国债收益率|ETF持仓|持仓量|金条价格|金饰价格|市值|期货|现货|报价')

def gate_audit(records,old,raw,review,docaudit,quarantine,calibration):
    rows=[];qby=defaultdict(list)
    user_decisions={x['source_index']:x for x in calibration['no_events_decisions']}
    for x in quarantine:qby[x['source_index']].append(x)
    oldaudit={x['source_index']:x for x in read_json('v2/document_audit.json')}
    # Random sample frozen before looking at outputs. Judgments made from full text.
    sample=sorted(random.Random(20260916).sample([i for i,r in enumerate(old) if not r['events']],60))
    positive={66,91,94,95,100,215,229,240,247,296,324,355,455,535,538,568,638,688,691,698,704,739,742,754,764,801,804,816,841,891,893,901,957,1002,1005,1039,1120}
    for i,r in enumerate(records):
        q=raw[i].get('body') or raw[i]['headline'];flags={k:bool(re.search(v,q)) for k,v in FLAGS.items()}
        candidates=[{'kind':k,'evidence':re.search(v,q).group(0)} for k,v in FLAGS.items() if flags[k]]
        prior=oldaudit[i]['disposition'];manual=i in review or i in sample or oldaudit[i].get('reviewed_in_correction',False)
        if r['events']:
            reason='retained_economic_event';rejection=None
        elif i in qby:
            reason='other';rejection='存在待审或表示受限候选；RC1主体/分类仍未解决，不能认证为真实无事件。'
            candidates += [{'kind':'quarantined_candidate','actor':x['candidate']['actor'],'subtype':x['candidate']['subtype'],'reason':x['reason']} for x in qby[i]]
        elif prior['kind']=='low_information_excluded' and oldaudit[i].get('reviewed_in_correction',False):reason='insufficient_economic_content';rejection=prior['reason']
        elif CALENDAR.search(q):reason='calendar_only';rejection='只有待公布日程/会议时间或结束提示，未发布指标结果或新措施。'
        elif PROMO.search(q):reason='advertisement';rejection='订阅或直播导流片段；缺乏可独立归因的新事实，保留候选线索供审计，不推断链接全文。'
        elif q.startswith('金十图示') or re.fullmatch(r'[\W_]+',q):reason='administrative_non_economic_text';rejection='图表导航/占位符；所供文字不含可独立提取的经济动作。'
        elif re.search('报告已在金十数据中心更新|表格.*点击查看',q):reason='administrative_non_economic_text';rejection='仅提供数据更新/图表导航，没有可用数值内容。'
        elif i in {61,339,485,797}:reason='insufficient_economic_content';rejection={61:'公司长期计划未给内容或改变，按既往用户校准排除。',339:'仅用复杂和异质描述疫情，拒绝给出峰值判断；没有新的状态或可提取预期。',485:'任期和希望解决问题的政治表态，没有具体经济内容。',797:'赤字影响长债收益率的一般原理，未给新措施或预期变化。'}[i]
        elif MARKET.search(q) and not flags['explicit_company_action'] and not flags['explicit_policy_action'] and not flags['explicit_future_plan']:
            reason='pure_market_quote';rejection='纯股票/债券/指数/资金流/价格板报价，无公司经营或政策新行动；保留原始市场上下文。'
        elif re.search(r'会见|会谈|会议|访华|到访|飞越|计划飞行|抵达|邮寄投票|出生公民权|谴责|反对|表态|政治|外交|报道.*去向',q) and not any(flags.values()):
            reason='administrative_non_economic_text';rejection='会务/一般政治或外交表态，无具体经济措施、合同、运营变化或明确经济预期。'
        else:
            reason='other';rejection='已执行经济内容筛查，但不能据自动规则认证无事件；保留原文与全部命中线索，列入残余召回审查。'
        row=dict(source_index=i,document_id=r['document_id'],structured_record_id=r['record_id'],source_document=r['source_document'],
            headline=raw[i]['headline'],source_text_sha256=raw[i]['content_hash']['value'],known_from=r['availability']['known_from'],available_at=r['availability']['available_at'],
            previous_no_events=not bool(old[i]['events']),no_events=not bool(r['events']),no_event_reason=reason,
            event_candidates_considered=candidates,final_rejection_reason=rejection,economic_content_check_executed=True,
            risk_flags=flags,review_method='source_specific_model_review' if manual else 'explicit_conservative_gate_rules',
            gold_negative=False,residual_review_required=not r['events'] and reason=='other')
        if i in user_decisions:
            decision=user_decisions[i]
            assert not r['events'] and r['document_id']==decision['document_id']
            assert raw[i]['content_hash']['value']==decision['content_hash']
            row.update(no_event_reason=decision['no_event_reason'],
                final_rejection_reason='用户20260922明确校准：'+decision['judgment']+'；按本任务取舍维持no_events。',
                review_method='explicit_user_calibration',residual_review_required=False,
                exclusion_basis='user_task_materiality_judgment',user_label=decision['label'],
                calibration_id=calibration['calibration_id'])
            row['event_candidates_considered'].append(dict(kind='user_reviewed_candidate',evidence=decision['source_text']))
        if i in sample:row['random_sample_label']={'economically_meaningful':i in positive,'reviewer':'current_assistant_full_source_review','sampling_seed':20260916,'frozen_population':'v2_r4_no_events','note':'评估所供文本是否有经济事件；原始no_events样本，非全体文档召回率。'}
        rows.append(row)
    return rows

def build():
    frozen=contract_hashes();v2sha=sha(DAY/'structured_event_20260916_v2.json');sourcesha=hashlib.sha256(read_bytes('input_manifest.json')).hexdigest()
    calibration_path=ROOT/'tools/jin10_20260916_v3_user_calibration.json'
    calibration=json.loads(calibration_path.read_text(encoding='utf8'))
    archive=workspace_path('releases/jin10_20260916_v2_before_v3.zip', root=ROOT)
    if not archive.exists():
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
            for p in DAY.rglob('*'):
                if p.is_file() and p.name!='structured_event_20260916_v3.json' and 'v3' not in p.parts:z.write(p,str(p.relative_to(DAY)))
    old=read_json('structured_event_20260916_v2.json')
    import jin10_20260916_assembly as b
    from jin10_20260916_v3_annotations import apply
    from jin10_20260916_v3_passes import prepare,evaluate,canonical
    from jin10_20260916_v3_residual_review import apply as apply_residual,finish as finish_residual
    a=b.a;s=b.s
    # Start from exactly the released candidate annotations, not new legacy guesses.
    s.C[:]=deepcopy(read_json('v2/extraction_candidates.json'))
    s.GAPS[:]=deepcopy(read_json('v2/ontology_schema_fit_audit.json'))
    s.REVIEWED_COMPLETE={i for i,r in enumerate(old) if r['extraction_meta']['coverage']=='complete'}
    s.DISPOSITIONS={x['source_index']:x['disposition'] for x in read_json('v2/document_audit.json')}
    s.REVIEWED_CATALOG={x['canonical_name']:x['entity_type'] for x in read_json('v2/entities.json')}
    signature=lambda c:(c['source_index'],c['actor'],c['subtype'],c['quote'])
    old_quarantine={signature(x['candidate']):x for x in read_json('v2/quarantined_candidates.json')}
    for c in s.C:
        if signature(c) in old_quarantine:c['_v3_old_quarantine']=deepcopy(old_quarantine[signature(c)])
    apply(s)
    apply_residual(s)
    # Explicit user decision for the frozen current cohort, not a general rule
    # that silently certifies future incomplete extractions.
    s.REVIEWED_COMPLETE.update(x['source_index'] for x in calibration['partial_cohort'])
    b.configure();a.OUT=STAGE;a.SUPPORT=SUPPORT;a.C=s.C
    verb_audit=prepare(a.C,s)
    decisions={id(c):evaluate(c,a,s) for c in a.C}
    original_make=a.make_event;original_measurements=a.make_measurements
    metric_audit=[];semantic=[]
    def measurements(c,eid,evs):
        ms,originals=original_measurements(c,eid,evs)
        for m in ms:
            prior=m['metric'];new=canonical(prior)
            if new!=prior:
                m['metric']=new;m['scope']['description']+='；original_metric='+prior
                metric_audit.append(dict(source_index=c['source_index'],event_id=eid,measurement_id=m['measurement_id'],old_metric=prior,canonical_metric=new,scope=m['scope'],raw_value_text=m.get('raw_value_text'),value=m['measurement'],reason='仅统一明确同义指标；保留原名的期限/角色信息于合法scope.description，比较引用和原数值不变。'))
        return ms,originals
    def event(c):
        if c.get('_v3_old_quarantine') and c['source_index'] not in s.V3_REVIEW:
            row=deepcopy(c['_v3_old_quarantine']);row['prior_candidate_id']=row['candidate_id']
            row['source_document']=a.pin(c['source_index']);row['candidate_id']=a.ident('evt_',a.candidate_key(c))
            row['candidate']={k:deepcopy(v) for k,v in c.items() if k!='_v3_old_quarantine'}
            ev=a.evidence(c['source_index'],c['quote']);evs={ev['evidence_id']:ev}
            row['participants']=a.participant_list(c,evs);row['evidence']=list(evs.values())
            row['reason']='未审旧候选继续隔离；新增目录不得隐式认证。 '+row['reason'];a.QUARANTINE.append(row)
            return None
        e=original_make(c)
        if e:
            checks=decisions[id(c)]
            semantic.append(dict(source_index=c['source_index'],event_id=e['event_id'],taxonomy=e['taxonomy'],source_document=a.pin(c['source_index']),
              candidate_channels_considered=[x['channel_id'] for x in checks],emitted_channels=[f['channel_id'] for f in e['semantic_channels']],
              rejected_channels=[x for x in checks if x['decision']=='reject'],evaluations=checks,
              rejection_reason=None if e['semantic_channels'] else '所有注册候选已检查；无可由该原文支持的effect。' if checks else '该taxonomy没有注册候选映射。',
              completion_pass_executed=True,source_quote=c['quote']))
        return e
    a.make_measurements=measurements;a.make_event=event
    records,actions,clusters,episodes,bundle=a.build()
    for i,r in enumerate(records):
        for e in r['events']:e.pop('event_episode_id',None)
        r['extraction_meta'].update(prompt_version='01C-v3-recall-semantic-completion',extractor_version='jin10-20260916-v3-targeted-rerun')
    for e in a.ENT.values():e['snapshot_version']='jin10-source-local-20260916-v3'
    episodes,residual_audit=finish_residual(a,records,actions,write,SUPPORT)
    bundle=[(kind,r) for kind,rr in [('raw_news',a.RAW),('entity',list(a.ENT.values())),('structured_event',records),('economic_action',actions),('event_cluster',clusters),('event_episode',episodes)] for r in rr]
    result=b.validate_bundle(bundle)
    write(MAIN,records);write(SUPPORT/'entities.json',list(a.ENT.values()));write(SUPPORT/'event_episodes.json',episodes)
    write(SUPPORT/'validation_result.json',result)
    write(SUPPORT/'rc1_bundle.json',[{'schema':k,'record':r} for k,r in bundle])
    # All baseline source annotations kept; production and sidecar IDs are current.
    docaudit=read_v3('document_audit.json')
    by_index={x['source_index']:x for x in docaudit}
    coverage_audit=[];improvements=[]
    for decision in calibration['partial_cohort']:
        i=decision['source_index'];r=records[i]
        assert r['document_id']==decision['document_id'] and a.RAW[i]['content_hash']['value']==decision['content_hash']
        assert r['extraction_meta']['coverage']=='complete'
        reason='用户20260922确认当前新闻/短讯内容完整，将冻结的全部partial改为complete；字段细化情况另行审计。'
        by_index[i].update(coverage='complete',coverage_basis=calibration['coverage_basis'],
            coverage_review_reason=reason,calibration_id=calibration['calibration_id'],
            whole_document_reviewed=decision['prior_review']['whole_document_reviewed'],
            user_confirmed_news_complete=True)
        pin=dict(source_index=i,document_id=r['document_id'],record_id=r['record_id'],
            source_document=r['source_document'],event_ids=[e['event_id'] for e in r['events']],
            source_text_sha256=decision['content_hash'],calibration_id=calibration['calibration_id'])
        coverage_audit.append(dict(**pin,previous_coverage='partial',coverage='complete',basis=reason))
        improvements.append(dict(**pin,headline=a.RAW[i]['headline'],
            review_status='field_level_improvement_review_separate_from_news_completeness',
            prior_review=decision['prior_review'],
            note='保留此前未认证/待细化记录；不是断言每条均有缺失，不再用partial表达。此次仅改覆盖标记，未声称补齐全部数值或原子关系。'))
        if i in s.V3_REVIEW:
            s.V3_REVIEW[i].update(complete=True,review_extent='user_confirmed_news_completeness',
                coverage_reason=reason,calibration_id=calibration['calibration_id'])
    gates=gate_audit(records,old,a.RAW,s.V3_REVIEW,docaudit,a.QUARANTINE,calibration)
    for review in residual_audit:
        i=review['source_index'];g=gates[i]
        g.update(residual_review_required=False,review_method='whole_source_review_under_user_calibration',
            residual_review_id=review['review_id'],review_decision=review['decision'])
        by_index[i].update(whole_document_reviewed=True,coverage_review_reason=review['reason'],residual_review_id=review['review_id'])
        if review['decision']!='restore_event':
            g.update(no_event_reason='duplicate_without_new_information' if review['decision']=='context_only' else 'insufficient_economic_content',
                final_rejection_reason=review['reason'],exclusion_basis='user_guided_task_materiality_judgment')
            g['event_candidates_considered'].append(dict(kind='whole_source_review',evidence=a.body(i),decision=review['decision']))
            by_index[i]['disposition']=dict(kind='reviewed_context_only' if review['decision']=='context_only' else 'reviewed_task_exclusion',reason=review['reason'])
    for decision in calibration['no_events_decisions']:
        i=decision['source_index']
        by_index[i].update(whole_document_reviewed=True,reviewed_by='user',
            coverage_review_reason=gates[i]['final_rejection_reason'],
            disposition=dict(kind='user_scope_exclusion',reason=gates[i]['final_rejection_reason']),
            calibration_id=calibration['calibration_id'])
    write(SUPPORT/'document_audit.json',docaudit)
    write(SUPPORT/'user_calibration.json',calibration)
    write(SUPPORT/'coverage_calibration_audit.json',coverage_audit)
    write(SUPPORT/'extraction_improvement_queue.json',improvements)
    write(SUPPORT/'event_gate_audit.json',gates)
    write(SUPPORT/'no_events_audit.json',[x for x in gates if x['no_events']])
    write(SUPPORT/'semantic_completion_audit.json',semantic)
    write(SUPPORT/'action_normalization_audit.json',verb_audit)
    write(SUPPORT/'metric_canonicalization_audit.json',metric_audit)
    write(SUPPORT/'source_review.json',[dict(source_index=i,**x) for i,x in sorted(s.V3_REVIEW.items())])
    write(SUPPORT/'v2_v3_mapping.json',[dict(source_index=i,document_id=r['document_id'],v2_record_id=old[i]['record_id'],v3_record_id=r['record_id'],v2_event_ids=[e['event_id'] for e in old[i]['events']],v3_event_ids=[e['event_id'] for e in r['events']]) for i,r in enumerate(records)])
    assert frozen==contract_hashes(),'RC1 contracts changed'
    assert v2sha==sha(DAY/'structured_event_20260916_v2.json')
    assert sourcesha==hashlib.sha256(read_bytes('input_manifest.json')).hexdigest()
    write(SUPPORT/'release_provenance.json',dict(v2_sha256=v2sha,v3_sha256=sha(MAIN),input_manifest_sha256=sourcesha,contract_hashes=frozen,
       generated_at=a.NOW,baseline_archive=str(archive.relative_to(ROOT)),documents=len(records),events=sum(len(r['events']) for r in records),schema_contract_unchanged=True,
       user_calibration_id=calibration['calibration_id'],user_calibration_sha256=sha(calibration_path),pre_calibration_archive=calibration['baseline_archive']))
    print(json.dumps({'documents':len(records),'events':sum(len(r['events']) for r in records),'coverage':dict(Counter(r['extraction_meta']['coverage'] for r in records)),'new_reviewed_sources':len(s.V3_REVIEW),'semantic_pass_events':len(semantic),'validation':'passed'},ensure_ascii=False))

def compact():
    # Copy and verify all support bytes before deleting exact staged files.
    files=[p for p in SUPPORT.iterdir() if p.is_file() and p.name!='rc1_bundle.json']
    archive=DAY/'support/v3_support.zip';tmp=archive.with_suffix('.zip.tmp')
    assert read_v3('release_provenance.json')['v3_sha256']==sha(MAIN)
    assert read_v3('validation_summary.json')['passed']
    members={}
    if archive.exists():
        with zipfile.ZipFile(archive) as z:members={n:z.read(n) for n in z.namelist()}
    members.update({p.name:p.read_bytes() for p in files})
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in members.items():z.writestr(name,data)
    with zipfile.ZipFile(tmp) as z:
        assert z.testzip() is None
        for p in files:assert z.read(p.name)==p.read_bytes()
    tmp.replace(archive)
    for p in files:p.unlink()
    duplicate=SUPPORT/'rc1_bundle.json'
    if duplicate.exists():
        expected=[{'schema':kind,'record':r} for kind,name in [('raw_news','raw_public_view.json'),('entity','entities.json'),('structured_event',None),('economic_action','economic_actions.json'),('event_cluster','event_clusters.json'),('event_episode','event_episodes.json')] for r in (json.loads(MAIN.read_text(encoding='utf8')) if name is None else read_v3(name))]
        assert json.loads(duplicate.read_text(encoding='utf8'))==expected;duplicate.unlink()
    SUPPORT.rmdir()
    inherited=STAGE/'structured_event_20260915_v2.json'
    if inherited.exists():inherited.unlink()
    STAGE.rmdir()
    print('v3 support compacted and byte-verified; v2 untouched.')

if __name__=='__main__':
    if '--compact' in sys.argv:compact()
    else:build()
