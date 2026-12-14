"""Generate the requested six QA reports from actual v2/v3 artifacts."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter,defaultdict
import json,re,math
from jin10_20260916_v3 import ROOT,DAY,MAIN,SUPPORT,read_v3,write
from jin10_20260916_store import read_json
from jin10_20260916_v3_passes import canonical

def table(headers,rows):
    def cell(x):return str(x).replace('|','/').replace('\n',' ')
    return '| '+' | '.join(headers)+' |\n| '+' | '.join('---' for _ in headers)+' |\n'+''.join('| '+' | '.join(cell(x) for x in row)+' |\n' for row in rows)+'\n'
def pct(n,d):return f'{100*n/d:.2f}%' if d else 'n/a'
def generic(metric):return bool(re.match(r'(?:reported_|source_|attributed_digest_assertion|(?:forecast_)?(?:amount|price|percentage|rate_change|physical_quantity|count)_\d+$)',metric))
def describe(records):
    es=[e for r in records for e in r['events']];ms=[m for e in es for m in e['quantitative_evidence']]
    names=Counter(m['metric'] for m in ms);verbs=Counter(e['action']['verb'] for e in es)
    return dict(documents=len(records),events=len(es),no_events=sum(not r['events'] for r in records),
      with_channels=sum(bool(e['semantic_channels']) for e in es),with_measurements=sum(bool(e['quantitative_evidence']) for e in es),
      measurements=len(ms),unique_metrics=len(names),generic_measurements=sum(generic(m['metric']) for m in ms),
      action_verb_diversity=len(verbs),reports_reviewed_development=verbs['reports_reviewed_development'],
      coverage_update=sum(e['taxonomy']['event_subtype']=='coverage_update' for e in es),
      participants=dict(Counter(len(e['participants']) for e in es)),taxonomy=dict(Counter(e['taxonomy']['event_subtype'] for e in es)),
      coverage=dict(Counter(r['extraction_meta']['coverage'] for r in records)))

def main():
    old=read_json('structured_event_20260916_v2.json');new=json.loads(MAIN.read_text(encoding='utf8'))
    before=describe(old);after=describe(new);es=[e for r in new for e in r['events']];ms=[m for e in es for m in e['quantitative_evidence']]
    sem=read_v3('semantic_completion_audit.json');gates=read_v3('event_gate_audit.json');no=[x for x in gates if x['no_events']]
    proof=read_v3('release_provenance.json');gaps=read_v3('ontology_schema_fit_audit.json');reviews=read_v3('source_review.json')
    calibration=read_v3('user_calibration.json')
    residual_review=read_v3('residual_no_events_review.json');dossiers=read_v3('cross_flash_dossiers.json')
    log=(SUPPORT/'release_validation.log').read_text(encoding='utf8') if (SUPPORT/'release_validation.log').exists() else read_v3('validation_summary.json')['log']
    if '\nOK\n' not in log or 'FAILED' in log:raise RuntimeError('Full RC1 gate has not passed')
    tests=next(x for x in log.splitlines() if x.startswith('Ran '))
    validation=f'完整RC1门禁：{tests}，OK。实际v3闭合依赖bundle已通过校验。校验不证明自然语言语义完全正确。\n\n'
    intro='固定1157份金十原始新闻；北京时间窗口 [2026-09-15 12:00, 2026-09-16 12:00)。v2保持冻结，v3为定向优化结果。\n\n'
    intro+='20260922用户校准：原142份partial按新闻/短讯内容完整性改为complete；这不表示所有数值字段或原子关系均已展开。字段改进单独记录于extraction_improvement_queue.json，未修改RC1契约。\n\n'
    intro+=f'随后已逐条复核原125份待审no_events：恢复{sum(x["decision"]=="restore_event" for x in residual_review)}份，其余按用户信息增量尺度排除或仅作上下文；跨快讯拼接为{len(dossiers)}个episode，详见NO_EVENTS_REVIEW.md。\n\n'
    original_sample=[x for x in gates if 'random_sample_label' in x]
    positives=[x for x in original_sample if x['random_sample_label']['economically_meaningful']]
    residual=[x for x in positives if x['no_events']]
    # A second sample was drawn after the first candidate release, before its fixes.
    holdout=[5,29,47,54,72,204,213,239,251,267,375,386,418,453,498,524,554,618,619,642,765,781,825,843,868,880,887,929,983,987,994,1021,1025,1038,1099,1104,1110,1140,1148,1151]
    holdout_fn={239,267,375,418,765,929,1110,1148}
    sample2=[dict(source_index=i,economically_meaningful=i in holdout_fn,was_no_events_at_audit=True,current_no_events=not bool(new[i]['events']),
             reason='存在明确经济/安全/金融测量，已恢复。' if i in holdout_fn else '纯行情、日程、推广或无增量一般表态；原文审阅后维持排除。',
             sample_seed=20260917,sampling_frame='intermediate_v3_392_no_events',reviewer='assistant_full_source_review') for i in holdout]
    write(SUPPORT/'residual_gate_sample.json',sample2)
    categories=Counter(x['no_event_reason'] for x in no)
    flags=Counter(k for x in no for k,v in x['risk_flags'].items() if v)
    text='# Event Gate Recall QA\n\n'+intro+validation
    text+=table(['指标','v2','v3'],[
      ['documents',before['documents'],after['documents']],['documents with events',1157-before['no_events'],1157-after['no_events']],
      ['no_events',before['no_events'],after['no_events']],['no_events ratio',pct(before['no_events'],1157),pct(after['no_events'],1157)]])
    text+='## Gate执行与证据边界\n\n每份文档均执行独立经济内容检查，记录动作/政策/数值/未来计划线索。`no_events_audit.json`逐份保存document_id、headline、no_event_reason、event_candidates_considered、final_rejection_reason、原文哈希与当前输出pin。只有原有人工审阅排除理由可沿用，旧“短口头表态”规则不能作为拒绝理由。\n\n'
    text+=f'此前定点复核及本轮恢复来源合计{len(reviews)}份；另有125份原待审no_events逐条判定记录。当前待复核队列剩余{sum(x["residual_review_required"] for x in no)}份。任务取舍排除不是“原文客观上无经济信息”的证明，不作为普适gold负例；本轮只声称已处理冻结的125份队列，没有把其他早期自动排除也冒充本轮逐条复核。\n\n'
    text+=table(['no-event reason','documents'],categories.most_common())
    text+='## 用户校准 F—J（20260922）\n\n以下五条维持no_events并退出待复核队列。取舍是本任务的用户判断，不代表原文客观上不存在经济信息；尤其J明确含汇率测量。未将该判断扩展为所有非主要货币或所有会议消息均应排除。\n\n'
    text+=table(['样例','source_index','用户判断','处理'],[(x['label'],x['source_index'],x['judgment'],'维持no_events；已校准') for x in calibration['no_events_decisions']])
    text+='## 抽样检查\n\n'
    text+=f'从冻结v2的697份no_events中，用seed=20260916简单随机抽取60份并阅读全文：{len(positives)}/60={pct(len(positives),60)}含应保留事件。这估计的是旧no_events桶内的漏提比例，不是总体召回率。修复后同一组仍遗漏{len(residual)}份；因样本用于修复，不能将该复查结果解释为独立验证准确率。\n\n'
    text+=f'对中间v3剩余392份no_events，另以seed=20260917抽取40份：8/40=20.00%判定应恢复，包括汇率、商品报价、治理任命及风险通报。8份已全部修复。该20%仅衡量抽样时的中间版本；最终v3还没有新的盲测漏提率，不能声称为零或已满足扩大生产验收。两轮标签和各自抽样总体均保存。\n\n'
    text+=table(['样本来源index','原文标题/片段','人工判断','v3事件数'],[(x['source_index'],x['headline'][:100],'保留经济事件' if x['random_sample_label']['economically_meaningful'] else '可排除',len(new[x['source_index']]['events'])) for x in original_sample])
    text+='## 剩余no_events中的风险线索\n\n以下是筛查标记而非确认漏提；未来极值行情、标题词和政策批评也可能命中。\n\n'+table(['线索','documents'],flags.most_common())
    text+=table(['index','reason','headline'],[(x['source_index'],x['no_event_reason'],x['headline'][:130]) for x in no if any(x['risk_flags'].values())])
    (DAY/'EVENT_GATE_QA.md').write_text(text,encoding='utf8')

    channel_counts=Counter(f['channel_id'] for e in es for f in e['semantic_channels']);directions=Counter(f['economic_direction'] for e in es for f in e['semantic_channels'])
    checks=[x for row in sem for x in row['evaluations']];reject=Counter(x['reason'] for x in checks if x['decision']=='reject')
    registry={x['channel_id']:x for x in json.loads((workspace_path('registries/semantic_channels_v1.json', root=ROOT)).read_text(encoding='utf8'))['entries']}
    structural={'organizational_structure','governance_structure','customer_composition','business_model','product_portfolio','strategic_relationship','market_structure'}
    scalar_empty=[x for x in sem if not x['emitted_channels'] and any(c not in structural for c in x['candidate_channels_considered'])]
    text='# Semantic Completion QA\n\n'+intro+validation
    text+=table(['指标','数量'],[['total events',len(es)],['with >=1 channel',after['with_channels']],['zero channels',len(es)-after['with_channels']],['measurement but no channel',sum(bool(e['quantitative_evidence']) and not e['semantic_channels'] for e in es)],['direction-capable candidate but no emitted channel',len(scalar_empty)],['candidate decisions',len(checks)],['skipped events',len(es)-len(sem)]])
    text+='候选通道来自原始RC1 mappings，每个event逐候选检查。QA区分保留源证据标注与v3证据规则；没有将“映射允许”变成自动发射。价格/汇率/库存等明确维度无比较基准时保留unknown；结构变化使用not_applicable；预期效果不写成actual。\n\n'
    text+='`semantic_completion_audit.json`逐事件保存完整候选、发射结果、每个拒绝原因和证据quote。空通道主要包括仅支持narrative_intensity候选的来源观点，而文中未给关注强度变化；研究发布不自动产生情绪改善。\n\n'
    for level in ['event_family','event_type','event_subtype']:
        grouped=defaultdict(list)
        for e in es:grouped[e['taxonomy'][level]].append(e)
        text+='## '+level+'\n\n'+table([level,'events','with channel','coverage'],[(k,len(v),sum(bool(e['semantic_channels']) for e in v),pct(sum(bool(e['semantic_channels']) for e in v),len(v))) for k,v in sorted(grouped.items())])
    text+='## Channels / directions\n\n'+table(['channel','effects'],channel_counts.most_common())+table(['direction','effects'],directions.most_common())
    text+='## Candidate rejection reasons\n\n'+table(['reason','candidate evaluations'],reject.most_common())
    (DAY/'SEMANTIC_COMPLETION_QA.md').write_text(text,encoding='utf8')

    verbs=Counter(e['action']['verb'] for e in es);matrix=Counter((e['taxonomy']['event_subtype'],e['action']['verb']) for e in es)
    text='# Action Verb QA\n\n'+intro+validation
    text+=f'`reports_reviewed_development`：v2 {before["reports_reviewed_development"]}/{before["events"]}（{pct(before["reports_reviewed_development"],before["events"])}），v3 {after["reports_reviewed_development"]}/{after["events"]}（{pct(after["reports_reviewed_development"],after["events"])}）。\n\n'
    text+=table(['verb','events'],verbs.most_common())
    text+='## taxonomy × action verb\n\n'+table(['subtype','verb','events'],[(a,b,n) for (a,b),n in sorted(matrix.items())])
    text+='## 真实动作修复例子\n\n'+table(['index','before','after','subtype','quote'],[(x['source_index'],x['old_verb'],x['new_verb'],x['new_subtype'],x['quote'][:150]) for x in read_v3('action_normalization_audit.json')[:30]])
    residual_generic=[]
    for i,r in enumerate(new):
        for e in r['events']:
            if e['action']['verb']=='reports_reviewed_development' and re.search('裁员|收购|推出|投产|签署|发布|回购',e['action']['description']):residual_generic.append((i,e['event_id'],e['taxonomy']['event_subtype'],e['action']['description'][:200]))
    text+='## 仍需审阅的泛化动作\n\n关键词命中只是候选；其中可能是被否认动作、历史背景、主体不明确或并列摘要，不能统一改成肯定动作。未声称全部fallback消除。\n\n'+table(['index','event_id','subtype','description'],residual_generic)
    (DAY/'ACTION_VERB_QA.md').write_text(text,encoding='utf8')

    metrics=Counter(m['metric'] for m in ms)
    text='# Metric Vocabulary QA\n\n'+intro+validation
    text+=table(['指标','v2','v3'],[['total measurements',before['measurements'],after['measurements']],['unique metric names',before['unique_metrics'],after['unique_metrics']],['generic metric share',pct(before['generic_measurements'],before['measurements']),pct(after['generic_measurements'],after['measurements'])],['single-use metric names',sum(n==1 for n in Counter(m['metric'] for r in old for e in r['events'] for m in e['quantitative_evidence']).values()),sum(n==1 for n in metrics.values())]])
    text+='只合并明确同义词；保留raw_value_text、数值、单位、期间、比较和派生引用。RC1 scope没有tenor键，期限及旧metric中的角色写入合法的scope.description，并保留逐measurement映射。没有添加scope.tenor或新注册词表。\n\n'
    old_metric_names={m['metric'] for r in old for e in r['events'] for m in e['quantitative_evidence']}
    text+=f'固定v2测量集合的词表，经本轮映射由{len(old_metric_names)}个名称收敛为{len({canonical(x) for x in old_metric_names})}个。v3总词表仍增至{after["unique_metrics"]}，因为补回了新的事实类型；不将总词表增长伪报为下降。新增无数值事件也会降低“有measurement事件比例”，没有为美化该比例制造数值。\n\n'
    text+=table(['metric','measurements'],metrics.most_common())
    conversions=Counter((x['old_metric'],x['canonical_metric']) for x in read_v3('metric_canonicalization_audit.json'))
    text+='## 已完成的合并\n\n'+table(['old metric','canonical metric','measurements'],[(x,y,n) for (x,y),n in conversions.items()])
    text+='## 下一轮候选组\n\n'+table(['候选组','建议canonical + scope','限制'],[
      ['不同期限/国家国债收益率','yield_level / yield_change + tenor、region写入scope.description','先区分收益率水平、bp变化和预测，不把不同期限合成同一比较'],
      ['不同商品库存','inventory_level / inventory_change + commodity、期间、actual/prior角色','RC1尚无barrel数值单位，不能伪造count'],
      ['地区销售/产量增长','sales_growth / production_growth + geography/product/period','保留同比环比及存量流量，不仅按后缀批量合并'],
      ['上下界及估计','funding_amount / fleet_size等 + bound/estimate说明','RC1值单元不能无损表示数值不等式；本轮保留类别原文及sidecar']])
    (DAY/'METRIC_VOCAB_QA.md').write_text(text,encoding='utf8')

    narrative=sum(e['taxonomy']['event_subtype']=='coverage_update' for e in es)
    physical=[x for x in gaps if x.get('kind') in ['unsupported_physical_unit','reviewed_quantity_representation']]
    text='# Ontology / Schema Fit Gaps\n\n'+intro+validation
    text+='本轮没有改动RC1 Schema、Ontology、Registry或validator。以下频次明确区分代码标记数和事件数；不是人工认证的全部缺口。\n\n'
    text+=table(['问题与source example','当前最佳表示','不足与未来建议（未实施）','frequency'],[
      ['API库存/产出桶、吨、兆瓦、船舶运量','类别raw measurement；sidecar数值和物理单位','RC1单位登记不足；未来审核是否扩充，禁止count冒充物理单位',len(physical)],
      ['source137车队超372万、day15 Waymo超4000','fleet_size类别值，保留原文界限','需正式数值下界/上界契约；现在不能存为等于', '按quantity审计计数，不另加重复频次'],
      ['source661数据中心部署/试验/成本预期','product_launch / technology_milestone / cost_guidance等已注册subtype','deployment与测试阶段taxonomy粒度可讨论，当前lifecycle保留计划',5],
      ['source108准股权融资','投资动作和可转换条款','没有精确准股权机制subtype，未来可审核',1],
      ['source1068运河通航','factory_opening，scope明确设施为运河','factory名称窄于通用基础设施启用；建议将来审核facility_opening',1],
      ['source1148基金持仓变化','coverage_update + fund_holdings类别原文','不把资产持仓等同公司库存；未来考虑金融持仓测量taxonomy',1],
      ['匿名政策观点/评估/摘要中的真实内容','coverage_update，原发言者可unresolved；媒体仅在有dateline证据时作报道主体','mapping仅给narrative_intensity，观点方向不能因此跨映射冒充政策动作',narrative],
      ['期限/产品维度的metric规范化','canonical metric +合法scope.description','没有scope.tenor字段；现用描述保存，未来结构化扩展需审核',len(read_v3('metric_canonicalization_audit.json'))],
      ['未知主体候选','原文mention及证据在隔离sidecar','RC1 economic_action要求至少一个resolved actor；不能猜ID或虚构媒体主体',len(read_v3('quarantined_candidates.json'))],
      ['source296及568聚合城市/宏观测量','保留测量，拒绝未解析聚合主体的effect；具名城市独立effect','effect要求resolved entity；发布机构不是被测经济总体，需后续主体表示规范',5],
    ])
    text+='## 关于提示词的Waymo样例\n\n“超过4000辆”在20260915 source119，未出现在本日固定输入。作为单独历史回归测试：保存不等式fleet_size，并评估计划扩张的capacity/increase。没有把9月15日上午信息伪装为本日来源。\n\n'
    text+='全部原有和本轮表示缺口在支持归档的ontology_schema_fit_audit.json及source_review.json中保留；上表为本轮关键归纳。\n'
    (DAY/'ONTOLOGY_GAP_REPORT.md').write_text(text,encoding='utf8')

    text='# Structured Event v3 vs v2\n\n'+intro+validation
    pairs=[('documents',1157,1157),('event count',before['events'],after['events']),('no_events count',before['no_events'],after['no_events']),('no_events rate',pct(before['no_events'],1157),pct(after['no_events'],1157)),('semantic-channel coverage',pct(before['with_channels'],before['events']),pct(after['with_channels'],after['events'])),('measurement coverage',pct(before['with_measurements'],before['events']),pct(after['with_measurements'],after['events'])),('measurement count',before['measurements'],after['measurements']),('generic metric share',pct(before['generic_measurements'],before['measurements']),pct(after['generic_measurements'],after['measurements'])),('unique metric count',before['unique_metrics'],after['unique_metrics']),('action verb diversity',before['action_verb_diversity'],after['action_verb_diversity']),('reports_reviewed_development share',pct(before['reports_reviewed_development'],before['events']),pct(after['reports_reviewed_development'],after['events'])),('coverage_update share',pct(before['coverage_update'],before['events']),pct(after['coverage_update'],after['events']))]
    text+=table(['metric','v2','v3'],pairs)
    text+='## 典型before → after\n\n'
    examples={661:'恢复ARKE部署、测试、Astrid计划、成本预期及性能归因；无证券收益判断',1:'摘要内Oracle裁员→workforce/decrease；Anthropic发布→product_portfolio/not_applicable',215:'恢复2027年底NLNG生产线计划→capacity/increase/expected',66:'恢复英央行停止20/30年国债出售计划，非加息决定',296:'跨境收付款拆四类流量，16条币值/期间测量，不作汇率',568:'住宅价格按城市期间拆分，专家触底观点单独保留',388:'总运力+3.61%同时保留内部相反→capacity/mixed',484:'回购金额、股数、比例和价格规范化；拟注销仍非已注销',895:'美元指数+0.23%、99.616及fx_rate/increase完整保留',682:'Java27发布与明确后量子密码学能力提升',1039:'私营AI公司拟融资10亿美元与估值100亿美元分开',999:'恢复103架飞机确认订单，保留波音、大韩航空',108:'恢复EIB准股权核能投资；50MW不是投资金额',91:'非高管研究员离职、加入新机构与个人风险观点分开',1115:'半导体摘要按薪资协议、演示、发布、投资、故障、预期恢复',975:'恢复日本核心机械订单月率及预期前值',375:'两油各自价格与0.5美元变化，不把全部数字放同一商品',1134:'行情报道中的理想增资、自研电池和小米供应商变化分开'}
    text+=table(['source_index','v2 → v3 events','change'],[(i,f'{len(old[i]["events"])} → {len(new[i]["events"])}',note) for i,note in examples.items()])
    text+='## Participant distribution\n\n'+table(['participants/event','v2','v3'],[(k,before['participants'].get(k,0),after['participants'].get(k,0)) for k in sorted(set(before['participants'])|set(after['participants']))])
    text+='## Taxonomy distribution\n\n'+table(['subtype','v2','v3'],[(k,before['taxonomy'].get(k,0),after['taxonomy'].get(k,0)) for k in sorted(set(before['taxonomy'])|set(after['taxonomy']))])
    text+='## 用户覆盖标记校准与验收边界\n\n20260922第一轮校准将142份partial改为complete；当时complete由631增至773，partial为0，未改变事件事实。其后本轮125份no_events队列复核恢复13份、增加15个源事件（含既有126文档中补出的附条件支付承诺），并建立6个跨快讯episode。当前数量见上表及README。此前数值字段、原子关系的细化记录独立保存，不把标签调整计作提取提升。前一组F—J五条仍按当时用户决定排除；本轮A—H中D/F/H保留，其他排除，样例字母不能跨轮混用。\n\n已完成独立event gate、逐事件强制通道检查、动作具体化、选定metric合并、原始事实/participant/时间不退化回归。v3不是gold标签，也未声称全天逐原子事实全部完整。两轮随机抽样都用于修复；125份队列本次采用逐条复核，仍不等于整日数据的独立盲测准确率。\n\n'
    text+=f'known_from保持原文公开发布时间；本次available_at/recorded_at={proof["generated_at"]}。没有回填历史处理时间或新增外部新闻。\n\n'
    text+='v2/v3记录和事件映射：v2_v3_mapping.json；全部QA细目和依赖：support/v3_support.zip；v2发布快照：'+proof['baseline_archive']+'。\n\n'
    text+=f'v2 SHA256 `{proof["v2_sha256"]}`\n\nv3 SHA256 `{proof["v3_sha256"]}`\n\ninput manifest SHA256 `{proof["input_manifest_sha256"]}`\n'
    (DAY/'STRUCTURED_EVENT_V3_DIFF.md').write_text(text,encoding='utf8')
    text='# 待复核 no_events 全队列审查与跨快讯拼接\n\n'+intro+validation
    text+='本轮固定队列为125份。逐条读取所供全文，依据用户对信息增量、股权交易、政策承诺及上下文的标准判定；不因短句、缺少交易金额或未解析人名自动排除。\n\n'
    text+=table(['决策','文档数'],Counter(x['decision'] for x in residual_review).most_common())
    text+='本轮A/B/C/E/G由用户明确忽略；D/F/H恢复。用户关于“放水”的解释作为研究假设保留，源事件仅表达附条件财政提案和推进状态，不生成货币政策宽松或资产价格影响。\n\n'
    for d in dossiers:
        text+='## '+d['title']+'\n\n'+d['summary']+'\n\n'+d['evidence_boundaries']+'\n\n'
        text+='组合内容可用时间：'+d['availability']['known_from']+'；各条快讯仍保留原发布时间。采用related_to表达关联，不把邻近时间机械解释为因果或同一原子动作。\n\n'
        text+=table(['source_index','发布时间UTC','保存的来源片段'],[(x['source_index'],x['known_from'],x['quote']) for x in d['source_fragments']])
    text+='## 全部125条判定\n\n'+table(['source_index','决定','理由'],[(x['source_index'],x['decision'],x['reason']) for x in residual_review])
    text+='支持归档：residual_no_events_review.json、cross_flash_dossiers.json、event_episodes.json。源记录、事件与证据均保留引用；旧快讯没有被破坏性拼成伪造原文。\n'
    (DAY/'NO_EVENTS_REVIEW.md').write_text(text,encoding='utf8')
    write(SUPPORT/'v3_statistics.json',dict(v2=before,v3=after,channels=dict(channel_counts),directions=dict(directions),no_events_reasons=dict(categories),residual_review_count=sum(x['residual_review_required'] for x in no),baseline_sample=dict(n=60,false_negatives=len(positives),repaired=len(positives)-len(residual)),intermediate_sample=dict(n=40,false_negatives=8,current_unfixed=sum(x['economically_meaningful'] and x['current_no_events'] for x in sample2))))
    write(SUPPORT/'validation_summary.json',dict(test_result=tests,passed=True,log=log))
    (DAY/'README.md').write_text(f'''# 金十 20260916 Structured Event

当前版本为 **v3**，使用原有同一批1157份新闻：{after['events']}个事件，{after['no_events']}份no_events。
complete / partial / no_events：{after['coverage'].get('complete',0)} / {after['coverage'].get('partial',0)} / {after['no_events']}。
20260922按用户要求将原142份partial全部改为complete，采用新闻/短讯内容完整性口径。数值字段及关系展开的改进记录独立存放于支持归档的extraction_improvement_queue.json。
前轮F—J五条维持no_events。本轮已处理125份待复核队列，恢复13份，剩余待复核为{sum(x['residual_review_required'] for x in no)}份；另建立6组跨快讯事件拼接，详见NO_EVENTS_REVIEW.md。
v2保留为直接对照；20260915未修改。两轮抽样已用于纠错，最终版本不作为gold数据，未认证大规模生产准入。

| 文件 | 用途 |
| --- | --- |
| [structured_event_20260916_v3.json](structured_event_20260916_v3.json) | 当前主数据 |
| [STRUCTURED_EVENT_V3_DIFF.md](STRUCTURED_EVENT_V3_DIFF.md) | v2/v3统计及18个典型修复 |
| [EVENT_GATE_QA.md](EVENT_GATE_QA.md) | no_events理由、两轮抽样、残余风险线索 |
| [NO_EVENTS_REVIEW.md](NO_EVENTS_REVIEW.md) | 全部125份待审判定及六组跨快讯事件链 |
| [SEMANTIC_COMPLETION_QA.md](SEMANTIC_COMPLETION_QA.md) | 全部事件逐候选通道检查 |
| [ACTION_VERB_QA.md](ACTION_VERB_QA.md) | 动作分布、具体化和残余fallback |
| [METRIC_VOCAB_QA.md](METRIC_VOCAB_QA.md) | 指标规范化及原文信息保留 |
| [ONTOLOGY_GAP_REPORT.md](ONTOLOGY_GAP_REPORT.md) | 现有RC1表示限制，未修改契约 |
| support/v3_support.zip | v3完整依赖、审计、ID映射、原文pin、完整门禁日志 |
| structured_event_20260916_v2.json | 冻结v2对照 |
| STRUCTURED_EVENT_QA.md / support/v2_support.zip | 原有v2报告和支持档案 |
| support/source_input.zip | 两版共用冻结输入 |

重建：`python tools/jin10_20260916_v3.py`；完整校验：`python -m schema_validation.validate`。
本次{tests}，OK。底层完整bundle亦通过。QA明细可用`tools/jin10_20260916_v3.py`中的`read_v3`读取，例如`read_v3('no_events_audit.json')`。

窗口：北京时间 [2026-09-15 12:00, 2026-09-16 12:00)。known_from为公开发布时间；available_at为真实生成时间，没有回填为历史处理时间。
''',encoding='utf8')
    print(json.dumps(dict(v2=before,v3=after),ensure_ascii=False))

if __name__=='__main__':main()
