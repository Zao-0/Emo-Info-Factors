"""Diagnostics and same-input comparison; never an extraction input."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter,defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
from jin10_v2_replay import replay
from jin10_day_store import read_json, read_bytes, read_text, exists, mtime, compact
P=ROOT/'data/structured_events/jin10/20260915';S=P/'v2'
def read(p):return read_json(p)
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def pct(n,d):return f'{n}/{d} ({n/d:.1%})' if d else '0/0'
def counts(xs):return dict(Counter(xs).most_common())
def table(rows,columns):return '| '+' | '.join(columns)+' |\n| '+' | '.join(['---']*len(columns))+' |\n'+'\n'.join('| '+' | '.join(str(x).replace('|','/').replace('\n',' ') for x in row)+' |' for row in rows)+'\n'
def distribution(values):
    if not values:return {}
    xs=sorted(values)
    return dict(min=xs[0],median=statistics.median(xs),p95=xs[int((len(xs)-1)*.95)],max=xs[-1])
def dt(s):return datetime.fromisoformat(s.replace('Z','+00:00'))
def metrics(rs):
    es=[e for r in rs for e in r['events']];fs=[f for e in es for f in e['semantic_channels']];ms=[m for e in es for m in e['quantitative_evidence']];ps=[p for e in es for p in e['participants']]
    return dict(records=len(rs),events=len(es),effects=len(fs),events_with_channels=sum(bool(e['semantic_channels']) for e in es),events_without_channels=sum(not e['semantic_channels'] for e in es),events_with_measurements=sum(bool(e['quantitative_evidence']) for e in es),quantitative_without_channels=sum(bool(e['quantitative_evidence']) and not e['semantic_channels'] for e in es),reports=sum(e['action']['verb']=='reports' for e in es),verbs=counts(e['action']['verb'] for e in es),events_per_document=counts(len(r['events']) for r in rs),participant_count=counts(len(e['participants']) for e in es),participant_mean=len(ps)/len(es),participant_resolution=counts(p['resolution_status'] for p in ps),unique_resolved_entities=len({p['entity_id'] for p in ps if 'entity_id' in p}),unique_unresolved_mentions=len({p['mention'] for p in ps if p['resolution_status']=='unresolved'}),families=counts(e['taxonomy']['event_family'] for e in es),types=counts(e['taxonomy']['event_type'] for e in es),subtypes=counts(e['taxonomy']['event_subtype'] for e in es),channels=counts(f['channel_id'] for f in fs),directions=counts(f['economic_direction'] for f in fs),measurement_count=len(ms),measurement_metrics=counts(m['metric'] for m in ms),reported_generic=sum(m['metric'].startswith('reported_') for m in ms),source_generic=sum(m['metric'].startswith('source_') for m in ms),measurement_provenance=counts(m['provenance']['source_type'] for m in ms),measurement_units=counts(m['unit']['code'] for m in ms),coverage=counts(r['extraction_meta']['coverage'] for r in rs),modes=counts(r['extraction_meta']['mode'] for r in rs),lifecycle_stages=counts(e['lifecycle']['stage'] for e in es),known_minus_publication_seconds=distribution([(dt(e['time']['known_from'])-dt(r['document_meta']['published_at'])).total_seconds() for r in rs for e in r['events']]),available_minus_known_seconds=distribution([(dt(e['time']['available_at'])-dt(e['time']['known_from'])).total_seconds() for e in es]))

def main():
    raw=read('input_manifest.json');v1=read('structured_event_20260915.json');v2=read('structured_event_20260915_v2.json');old=metrics(v1);new=metrics(v2)
    es=[e for r in v2 for e in r['events']];doc=read('v2/document_audit.json');pars=read('v2/paragraph_audit.json');gaps=read('v2/ontology_schema_fit_audit.json');qa=read('v2/channel_evaluation_audit.json');quarantine=read('v2/quarantined_candidates.json');actions=read('v2/economic_actions.json');clusters=read('v2/event_clusters.json');digest=read('v2/digest_audit.json');entities=read('v2/entities.json')
    names=sorted({e['canonical_name'] for e in entities},key=len,reverse=True)
    named_audit=[];numeric_audit=[]
    for i,r in enumerate(v2):
        text=raw[i]['raw'].get('body') or raw[i]['raw']['headline'];explicit=[]
        for name in names:
            if len(name)>1 and name in text and not any(name in n for n in explicit):explicit.append(name)
        participants={p['mention'] for e in r['events'] for p in e['participants']}
        named_audit.append(dict(source_index=i,explicit_catalog_mentions=explicit,extracted_participant_mentions=sorted(participants),multiple_named_single_participant=len(explicit)>1 and len(participants)==1,unrepresented_catalog_mentions=sorted(set(explicit)-participants)))
        # Diagnostic mention check, not a material-quantity recall score. Dates,
        # historical background and repeated headlines require human adjudication.
        measurements=[m for e in r['events'] for m in e['quantitative_evidence']]
        for m in re.finditer(r'[-+]?\d[\d,]*(?:\.\d+)?(?:万亿|亿|万)?(?:%|个百分点|美元|港元|亿元|万元|元/股|桶|吨|台|辆|股|人|吉瓦|兆瓦)',text):
            q=m[0];matched=any(q in mm.get('raw_value_text','') for mm in measurements)
            numeric_audit.append(dict(source_index=i,start_char=m.start(),text=q,context=text[max(0,m.start()-24):min(len(text),m.end()+45)],has_typed_raw_match=matched,status='raw_match_not_accuracy_claim' if matched else 'requires_materiality_review'))
    empty=[]
    for e in es:
        if not e['semantic_channels']:
            rows=[x for x in qa if x.get('event_id')==e['event_id']]
            empty.append(dict(event_id=e['event_id'],taxonomy=e['taxonomy'],candidate_channels_considered=[x['channel_id'] for x in rows],rejection_reason={x['channel_id']:x['reason'] for x in rows}))
    exceptions=[x for x in named_audit if x['multiple_named_single_participant']]
    sha=lambda p:hashlib.sha256(read_bytes(p)).hexdigest()
    protected=[workspace_path('FINALIZATION.md', root=ROOT),workspace_path('SCHEMA_DESIGN_NOTES.md', root=ROOT),P/'input_manifest.json',P/'structured_event_20260915.json']
    for folder in ['schemas','registries','ontology/v1','ontology','schema_validation']:protected += [p for p in workspace_path(folder, root=ROOT).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    reproducibility=dict(input_document_count=671,input_sha256=sha(P/'input_manifest.json'),generated_at=v2[0]['extraction_meta']['generated_at'],window={'start_inclusive':'2026-09-14T12:00:00+08:00','end_exclusive':'2026-09-15T12:00:00+08:00'},external_enrichment=False,protected_file_sha256={str(p.relative_to(ROOT)):sha(p) for p in protected if exists(p)},source_code_sha256={p.name:sha(p) for p in list((ROOT/'tools').glob('jin10_v2_*.py'))+[ROOT/'tools/jin10_day_store.py']},output_sha256=sha(P/'structured_event_20260915_v2.json'))
    # Source envelope integrity, including all retained timestamps except the
    # explicitly versioned public known_from/recorded_at changes.
    views=read('v2/raw_public_view.json')
    for row,view in zip(raw,views):
        original=row['raw']
        for key in original:
            if key not in ['record_id','recorded_at','availability','supersedes_record_id']:assert view[key]==original[key],key
        for key in original['availability']:
            if key!='known_from':assert view['availability'][key]==original['availability'][key]
    merged=[c for c in clusters if c['counts']['report_count']>1]
    decisions=counts(x['decision'] for x in qa);gap_counts=counts(x['kind'] for x in gaps)
    doc_kinds=counts(x['disposition']['kind'] for x in doc)
    validation=read('v2/validation_result.json')
    log=read_text('v2/release_validation.log') if exists('v2/release_validation.log') else ''
    passmatch=re.search(r'"tests_passed":\s*(\d+)',log);negmatch=re.search(r'"negative_fixtures_rejected":\s*(\d+)',log)
    gate_inputs=[S/'rc1_bundle.json',P/'structured_event_20260915_v2.json',ROOT/'tests/test_jin10_event_v2.py',ROOT/'tools/jin10_day_store.py']+list((ROOT/'tools').glob('jin10_v2_*.py'))+list((ROOT/'tests').glob('test_jin10*.py'))
    if passmatch and mtime('v2/release_validation.log') < max(mtime(p) for p in gate_inputs):passmatch=None
    release=dict(status='passed' if passmatch else 'pending',tests_passed=int(passmatch[1]) if passmatch else None,negative_fixtures_rejected=int(negmatch[1]) if negmatch else None)
    report=dict(test_only=True,production_ready=False,larger_smoke_test='targeted_review_only_after_gap_adjudication',baseline=old,v2=new,source_documents=671,document_dispositions=doc_kinds,source_local_entity_records=len(entities),quarantined_candidates=len(quarantine),source_documents_with_quarantined_candidates=len({x['source_index'] for x in quarantine}),multiple_catalog_names_only_one_participant=len(exceptions),channel_decisions=decisions,gap_counts=gap_counts,action_identity=counts(a['identity_status'] for a in actions),multi_report_clusters=len(merged),actual_bundle_validation=validation,release_gate=release,paragraph_audit=counts(p['status'] for p in pars),digest_audit=counts(p['status'] for p in digest),numeric_mention_audit=counts(p['status'] for p in numeric_audit),sample_accuracy='Not estimated: no independent fully adjudicated gold set. A-L/PIT are targeted regressions.')
    previous=metrics(read('pre_human_repair/structured_event_20260915_v2.json'))
    curation=read('v2/curation_audit.json');review_context=read('v2/review_context.json')
    report['human_repair']={'before':previous,'after':new,'curation_decisions':counts(x['retention'] for x in curation),'context_decisions':counts(x['kind'] for x in review_context),'all_source_coverage_certified':not new['coverage'].get('partial',0) and not quarantine}
    outstanding=[{'source_index':i,'document_id':r['document_id'],'record_id':r['record_id'],'title':r['document_meta']['title'],'coverage':r['extraction_meta']['coverage'],'reason':doc[i]['coverage_review_reason'],'quarantined_candidates':[x['candidate_id'] for x in quarantine if x['source_index']==i],'representation_gaps':[x['quote'] for x in review_context if x['source_index']==i and x['kind'] in ['representation_gap','unresolved_legal_actor']]} for i,r in enumerate(v2) if r['extraction_meta']['coverage']=='partial' or doc[i]['disposition']['kind'] in ['unresolved_actor','ontology_gap','unrepresented_material_candidate']]
    write(S/'remaining_coverage_review.json',outstanding)
    calibration=read('v2/human_review_calibration.json')
    calibration['application_status']='Applied to the current Structured Event JSON; original user labels retained. Broader sample decisions are separate assistant reviews.'
    calibration['applied_output_sha256']=reproducibility['output_sha256'];calibration['applied_at']=v2[0]['extraction_meta']['generated_at']
    write(S/'human_review_calibration.json',calibration)
    for filename,data in [('quality_metrics',report),('empty_channel_audit',empty),('named_participant_audit',named_audit),('numeric_mention_audit',numeric_audit),('reproducibility_manifest',reproducibility)]:write(S/(filename+'.json'),data)
    pit=[];bundle=read('v2/rc1_bundle.json');ids={v2[i]['document_id'] for i in [54,55,56,119]}
    for local,utc in [('00:00:00','2026-09-14T16:00:00Z'),('00:01:00','2026-09-14T16:01:00Z'),('01:00:00','2026-09-14T17:00:00Z'),('02:00:00','2026-09-14T18:00:00Z')]:
        b=replay(utc,bundle=bundle,document_ids=ids);ee=[e for k,r in b if k=='structured_event' for e in r['events']]
        pit.append(dict(beijing_time='2026-09-15 '+local,cutoff_utc=utc,visible_event_count=len(ee),event_ids=[e['event_id'] for e in ee],contains_moove=any('Moove' in ev['quote'] for e in ee for ev in e['evidence'])))
        write(S/('pit_waymo_'+local.replace(':','')+'.json'),[{'schema':k,'record':r} for k,r in b])
    write(S/'pit_replay_audit.json',pit)
    text=f'''# Structured Event rerun QA — 20260915 v2

第二版从同一批 **671** 条已保存金十原文重新抽取，未用首版 JSON 作为抽取输入，未联网补充事实。时间窗为北京时间 **[2026-09-14 12:00, 2026-09-15 12:00)**；这是保存样本测试，不证明当天 feed 完整。

目录已精简：本文提到的 `v2/*.json` 审计文件是 `support/v2_support.zip` 的成员；原始输入和首版文件在 `support/source_and_baseline.zip`，日志为 `support/release_validation.log`。完整 v2 bundle 可从主文件和归档内依赖表无损重建，不再重复落盘。读取方法见 README。

结论：已修复多项明确语义错误，并通过实际依赖 bundle 校验；**仍是带显式缺口的测试集，不是 gold 数据或生产训练输入**。长文、汇总稿、自然人主体和实物单位仍限制完整性。更大规模测试只建议在先审查本报告遗漏清单后按问题类别小批扩展，暂不建议全量历史生产。

生成时间：`{v2[0]['extraction_meta']['generated_at']}`。输入 SHA-256：`{reproducibility['input_sha256']}`。

## 数量与覆盖

'''+table([
('原始文档 / 最终文档记录',f"671 / {new['records']}"),('原子事件',new['events']),('有 channel 的事件',pct(new['events_with_channels'],new['events'])),('无 channel 的事件',pct(new['events_without_channels'],new['events'])),('有测量的事件',pct(new['events_with_measurements'],new['events'])),('有测量但无 channel',new['quantitative_without_channels']),('verb=reports',pct(new['reports'],new['events'])),('动词种类',len(new['verbs'])),('平均每事件参与者',f"{new['participant_mean']:.2f}"),('coverage_update',pct(new['subtypes'].get('coverage_update',0),new['events'])),('测量总数',new['measurement_count']),('reported_*',pct(new['reported_generic'],new['measurement_count'])),('source_*（额外粗粒度检查）',pct(new['source_generic'],new['measurement_count'])),('source_grounded / enrichment_enabled',new['modes']),('被隔离候选',len(quarantine)),('具名目录>1且仅提取1个参与者的文档',len(exceptions))],['项目','结果'])
    text+='\n一份原文一个最终记录，零事件文档也保留。`no_events` 仅表示 events 数组为空；须结合 `document_audit.json` 的 disposition 和 `exclude_from_gold_negatives`。不能把隔离/未表示候选当作真负例。`complete` 仅用于经过显式全文事实与数量复核的文档；其余有事件但尚未认证全文完整性的文档保守标为 `partial`。`partial` 的缺失码 `not_reported` 是 RC1 粗粒度占位，**不表示这些信息在原文未出现**；实际原因以段落与缺口审计为准。\n\n'
    for title,value in [('文档 coverage',new['coverage']),('文档处理类别',doc_kinds),('每文档事件数',new['events_per_document']),('每事件参与者数',new['participant_count']),('参与者解析状态（出现次数）',new['participant_resolution']),('生命周期阶段',new['lifecycle_stages'])]:text+='### '+title+'\n\n'+table(value.items(),['类别','数量'])+'\n'
    text+=f"参与者去重后：resolved entity ID **{new['unique_resolved_entities']}**，unresolved mention **{new['unique_unresolved_mentions']}**；实体记录 {len(entities)}。解析为经审阅名称/类型的 **source-local identity**，没有证券代码映射、外部主数据确认或未给出的母子公司关系。自然人不伪装 organization。目录匹配的多实体检查是诊断代理指标，不能宣称覆盖所有人名/实体，更不能当作真实 participant recall。\n\n"
    text+='## 分类、通道、方向与测量\n\n'
    for title,value in [('Top families',new['families']),('Top types',new['types']),('Top subtypes',new['subtypes']),('Top channels',new['channels']),('Direction distribution',new['directions']),('Top measurement metrics',new['measurement_metrics']),('Measurement units',new['measurement_units']),('Measurement provenance',new['measurement_provenance'])]:text+='### '+title+'\n\n'+table(list(value.items())[:20],['类别','数量'])+'\n'
    text+='通道正轴、scope 和比较依据保留在 effect/evidence 中；失业率上升对应就业下降，FX 按实际报价单位判断。推断均标为 inferred，值和来源片段标为 observed，差值标为 derived。全部为 source perspective。净债务/净现金流未从毛融资金额自动推断。\n\n'
    text+='### Channel rejection audit\n\n'+table(decisions.items(),['决定','条数'])+'\n'
    text+=f"每个可落库事件均枚举其所有 eligible channels。{len(empty)} 个空通道事件的逐项候选与拒绝原因在 `v2/empty_channel_audit.json`；全部评估见 `channel_evaluation_audit.json`。这证明执行了候选检查，不证明人工判断必然正确。taxonomy eligibility 本身不是发射依据。\n\n"
    text+='## 信息时点与合并\n\n'+table([('known_from − published_at，秒',new['known_minus_publication_seconds']),('available_at − known_from，秒',new['available_minus_known_seconds']),('Economic Action identity',report['action_identity']),('多报告同动作 clusters',len(merged))],['项目','分布/数量'])+'\n'
    text+='`raw_public_view.json` 是单独的公共信息重建版本：原 body/headline/hash/document_id/接收与抓取时间保持不变；新 wrapper ID/known_from/recorded_at 与原版本映射在 `raw_record_mapping.json`。未改写原始 ingestion log，也没有把生成时间伪装为历史时间。事件只引用自身原文；后续资料不回填早期 flash。不同指标保持不同 action，相关发展用 episode 组织。\n\n'
    text+=table([(p['beijing_time'],p['visible_event_count'],p['contains_moove']) for p in pit],['Waymo 公共重放截止点','可见原子事件','包含 Moove 后续细节'])+'\n'
    text+='首条 Waymo 是 00:00:04，故严格 00:00:00 为零；00:01:00 可见两条开城快讯，01:00:00 增加车队存量和未来扩张，02:00:00 纳入 01:51:31 长文。每个非空快照单独闭合并经过 RC1 验证。当天午前的 operational 重放为零，因为实际抓取/结构化处理在后来；不要把公共信息重建误当历史上线回测。\n\n'
    text+='## 未解决内容及使用限制\n\n'+table(gap_counts.items(),['问题类别','条数（同一文可多条）'])+'\n'
    text+=f'''- {len(quarantine)} 个经济候选因没有可支持的 resolved actor 被隔离。具名政治人物和评论者仍保留原文，不用国家代替。隔离详情见 `quarantined_candidates.json`。
- RC1 不支持 barrel/tonne/hour 等部分实物单位；生产 JSON 保留 lossless categorical 原文，数值与真实单位在 `ontology_schema_fit_audit.json`。这些量尚不能直接当成正常 numeric feature。SPR 三项信息保留，但“桶”的数值化仍是契约缺口。
- 长文/digest 仍非完整 gold：段落锚点审计 {report['paragraph_audit']}；digest 条目审计 {report['digest_audit']}。锚点匹配只说明包含候选片段，不等于整个段落覆盖。具体未匹配段落可逐条复核。
- 原文数值片段诊断 {report['numeric_mention_audit']}。未匹配项可能是遗漏、日期/背景或不应抽取的行情；已匹配也不证明经济 metric、正负号、范围、期间必然正确。没有独立 gold 标注，**不报虚假的 0% 幻觉率或 100% 语义准确率**。
- `source_*` 之外仍有按发布主题命名的宽泛统计 metric；明细指标/期间/上下界尚需二次审阅，不能因通用名称减少就认为指标语义已经完备。部分机构统计的 effect entity 是披露机构，真实被测经济范围在 scope；下游不能把该 channel 当作机构自身经营变化。
- taxonomy 缺少提案/请求、政治人事、非控制权二级股份转让、部分人口/货币量指标等精确类型；采用近似容器或隔离，并单列原因。measurement 类生命周期也没有完全贴合的枚举。
- source-local 名称目录并非完整主数据；别名/短名称、报道主体与经济对象仍需人工查核。多实体但参与者不足清单见 `named_participant_audit.json`。

## 校验与复现

实际 v2 bundle：**{validation['status']}**，{validation['records']} records / {validation['schemas']} schemas。原 RC1 schemas/registries/ontology/validators 未修改。

完整发布校验：**{release['status']}**；测试 {release['tests_passed']}，拒绝负例 {release['negative_fixtures_rejected']}。日志见 `support/release_validation.log`。新增回归覆盖 A–L、用户A–F校准、单文记录、宏观比较、entity quarantine、逐通道审计、数量单位和PIT，以及汇总/快讯一致性、机场并行指标、供应损失与库存区分、实际与预估角色。

```powershell
python tools/jin10_v2_assembly.py
python -m schema_validation.validate 2>&1 | Tee-Object -FilePath data/structured_events/jin10/20260915/support/release_validation.log
if ($LASTEXITCODE -ne 0) {{ throw 'RC1 validation failed' }}
python tools/jin10_v2_qa.py
python tools/jin10_v2_replay.py 2026-09-14T17:00:00Z
```

重跑会生成新的实际 available_at 和 record IDs，应保留既有输出版本。固定输入/源代码/产物/契约文件 hashes 在 `reproducibility_manifest.json`。01C 已补充文档合并、逐通道判断、数量边界、PIT、负例隔离与完整性审计规则。
'''
    text+='\n## 人工校准后的实际修复\n\n'+table([(k,previous[k],new[k]) for k in ['events','measurement_count','coverage']],['项目','修复前 v2','当前修复版'])+'\n'
    text+='A/C简要保留，B及重复的特朗普AI支持表态按低信息量剔除；D保留涨价、单位、基期与未确认状态；E拆开复产推进、试制、尚无销售和资金压力，5天4板保留在有时点的背景审计；F拆成高盛三段利率路径与LSEG市场定价。德马回购补齐用途、执行方式、六个月期限及董事会通过日锚点。\n\n'
    text+='另修复人民币中间价表漏半数货币对、人民币金额误识别为人数、区间负号、油价结算漏品种、房价与销量混用、认证结果与取消资格遗漏等。原文和修复前版本保留在历史ZIP。新增 `curation_audit.json`、`review_context.json`、`remaining_coverage_review.json` 均在 `support/v2_support.zip`，不增加主目录散文件。\n\n'
    text+=f"**仍有 {new['coverage'].get('partial',0)} 份 partial，{len(quarantine)} 个隔离候选；不宣称所有671份原文已完成语义覆盖验收。** 汇总稿复核结果为 {counts(x['status'] for x in digest)}，其中带表示缺口的项目仍需处理，不能用‘没有requires_review标签’冒充已完整。\n"
    (P/'STRUCTURED_EVENT_RERUN_QA.md').write_text(text,encoding='utf-8')
    rows=[]
    for title,key in [('原子事件','events'),('有语义通道','events_with_channels'),('有测量事件','events_with_measurements'),('effects 总数','effects'),('verb=reports','reports'),('平均参与者','participant_mean'),('测量数','measurement_count'),('reported_*','reported_generic'),('source_*','source_generic')]:rows.append((title,round(old[key],3) if isinstance(old[key],float) else old[key],round(new[key],3) if isinstance(new[key],float) else new[key]))
    rows.extend([('动词种类',len(old['verbs']),len(new['verbs'])),('coverage_update',old['subtypes'].get('coverage_update',0),new['subtypes'].get('coverage_update',0)),('通道覆盖率',pct(old['events_with_channels'],old['events']),pct(new['events_with_channels'],new['events'])),('测量覆盖率',pct(old['events_with_measurements'],old['events']),pct(new['events_with_measurements'],new['events'])),('记录数',old['records'],new['records'])])
    old_event={e['event_id']:e for r in v1 for e in r['events']};old_docs=read('document_audit.json')
    def before(i):
        ids={eid for d in old_docs if d['source_index']==i for eid in d['event_ids']};ee=[old_event[eid] for eid in ids]
        return f"{len(ee)} event；verbs={','.join(sorted({e['action']['verb'] for e in ee}))}；participants={max([len(e['participants']) for e in ee] or [0])}；effects={sum(len(e['semantic_channels']) for e in ee)}"
    examples=[(166,'FX','美元指数 +0.27% → fx_rate/increase；EUR 同文有 prior，保留 decrease 与实际差值。仅去前值的独立测试才 unknown。'),(45,'SPR','保留约 -360万桶、2.85亿桶、1982年以来最低三项；单位缺口显式披露。'),(54,'Waymo','3份开城报告共享 action，但早期事件/evidence 未被后续车队和 Moove 替换。'),(56,'Waymo 车队','>4000辆存量与全年继续增长拆为当前观测和 expected capacity increase。'),(27,'LATAM','借款动作 + USD 505m principal；不把新增借款当净债务/净流动性提高。'),(28,'加/西/英','保留全部三方；参与者不是只有一个方便的主体。'),(64,'谷歌云/NVIDIA','保留英伟达、RTX PRO 6000 Blackwell GPU及云功能。'),(68,'Anthropic','保留 Claude 产品、贝莱德、Vanguard、嘉信理财和 iCapital。'),(225,'AI narrative','CrowdStrike 的安全警告 → sentiment decrease，不捏造需求增长或热度上升。'),(65,'能源停火','保留 if 条件与 planned/possible；不冒充 ceasefire_agreement。'),(51,'免费碳配额','请求/意愿保留为计划并记录taxonomy缺口，不是rule_adoption。'),(348,'宏观发布','FAI/IP/retail/employment 不再合成一个 mixed；actual/prior/consensus 与 pp 差值分别保留。'),(404,'存储报价','DRAM、NAND 分别用 USD/Gb，30–40% 范围端点保留，来源未确认状态保留。'),(642,'股份回购','此前授权与当天实际执行分开；50万股、603.63万元及成交价格区间分别表达。')]
    diff=f'''# Structured Event rerun diff — same 671 Jin10 documents

基线保留在 `support/source_and_baseline.zip` 中的 `structured_event_20260915.json`，新版本为本目录的 `structured_event_20260915_v2.json`。两版输入均为同一 manifest；没有补采原文，也没有用基线 JSON 给第二版填字段。审计成员位于 `support/v2_support.zip`，读取方式见 README。

## 量化对照（不是准确率）

'''+table(rows,['项目','v1','v2'])+'\n'+f"基线每条事件一条持久记录且存在跨源合并，v2 每原文一条记录并含零事件记录。两版记录数不可当作信息覆盖比较。事件数增减同时受原子拆分、停止覆盖早期状态及隔离不支持主体影响。参与者均值同样不是 recall；catalog 之外漏掉的人名尚未充分统计。\n\n"
    diff+='## 原文级前后例子\n\n'+table([(i,label,before(i),after) for i,label,after in examples],['source_index','案例','v1 实际输出摘要','v2 经济意义变化'])+'\n'
    diff+='## 抽取与组装改变\n\n'
    diff+='抽取从原文重新标注真实动作、量纲和条件；拆分指标、当前事实与未来计划；修复汇总编号切分；扩大明确参与者保留；每一事件枚举全部 eligible channel 并给出发射/拒绝决定。数值增加来自多项实际量的保留，不能据此声称所有新增量都已经独立人工验收。\n\n'
    diff+='组装确定性地产生 ID/hash/action fingerprint；按文档revision聚合 events[]；同动作跨报告关联不覆盖原flash；公共知识时间使用发布时间，实际生成时间保留为 available_at；依赖 bundle 显式包括新的公共 raw wrapper、source-local entities、actions、clusters、episodes。原 ingestion wrapper 和第一版产物保留。\n\n'
    diff+=table([('known−publication 秒',old['known_minus_publication_seconds'],new['known_minus_publication_seconds']),('available−known 秒',old['available_minus_known_seconds'],new['available_minus_known_seconds']),('resolved/unresolved participant出现次数',old['participant_resolution'],new['participant_resolution']),('action状态',counts(a['identity_status'] for a in read('economic_actions.json')),report['action_identity']),('完整bundle验证',read('quality_report.json')['validation'],validation)],['比较项','v1','v2'])+'\n'
    diff+='## 尚未解决与下一步判断\n\n'
    diff+=f"第二版保留更多可直接解释的经济动作、参与方、数量和到达时点；A–L/PIT 的具体修复比计数上升更有意义。但仍有 {len(quarantine)} 个隔离候选、{new['coverage'].get('partial',0)} 份 partial 文档、{len(outstanding)} 份记录列入剩余表示限制清单（包括空事件的契约缺口），以及已知实物单位、自然人类型和taxonomy缺口。已匹配段落也可能未穷尽经济内容。不能称为完整训练集，也不应直接扩展到全量历史。建议先逐项审查 QA 清单，再按最薄弱类别扩展小批 smoke test；不以 schema-valid 代替语义验收。\n\n完整 RC1 gate：{release}；详情、复现命令和审计链接见 `STRUCTURED_EVENT_RERUN_QA.md`。\n"
    diff+='\n## 相对人工校准前 v2\n\n'+table([(k,previous[k],new[k]) for k in ['events','measurement_count','coverage']],['项目','修复前','当前'])+'\n'
    diff+='人工校准已实际应用。D/E/F详细保留；A/C简要保留；B排除并保留源文。德马原文完整，提取期限等遗漏已修复，当前coverage为complete。长文/汇总和主体缺口仍见剩余覆盖清单；这轮改进没有将它们一律改成complete。\n'
    (P/'STRUCTURED_EVENT_RERUN_DIFF.md').write_text(diff,encoding='utf-8')
    compact()
    print(json.dumps({k:report[k] for k in ['source_documents','quarantined_candidates','multi_report_clusters','release_gate']},ensure_ascii=False))

if __name__=='__main__':main()
