"""Whole-cohort source review under the user's 20260922 materiality calibration.

Decisions are source-specific annotations, not keyword-driven global exclusions.
Cross-flash context is a timed episode/dossier; source assertions stay pinned.
"""
import json
from pathlib import Path

POLICY=json.loads(Path(__file__).with_name('jin10_20260916_v3_residual_cohort.json').read_text(encoding='utf8'))
KEEP={190,332,392,414,415,417,442,480,531,575,744,746,958}
USER_IGNORES={465:'A',225:'B',461:'C',246:'E',1003:'G'}
REASONS='''
81|银行股涨跌列表，无新增经营事实；按用户对常规市场状态的尺度忽略。
106|东欧债券配置综述，未给具名机构交易、资金量或新的政策事件；区域风险泛述。
130|IPO年度筹资进度与历史比较，没有明确新增发行交易；按市场背景忽略。
134|对袭击的一般谴责，没有新增事实或应对措施。
136|韩元短线贬值幅度，没有新驱动或政策措施；本次按常规行情忽略。
160|常规成交额及缩量播报，按用户G融资余额样例忽略。
176|成交额、成交量与个股排名，无新增公司动作；常规市场统计。
177|重刊基础研究讲话和一般组织原则，无新的资金、项目或实施安排。
186|会议宣言及全球AI规则呼吁，无具体新规则或执行行动。
192|访华日程，没有协议或经济成果。
225|用户明确忽略B：需求主张及成本比较缺少足够信息增量。
243|仅会议日程；与332联合查看，实质领土控制信息保留在332，日程不另立事件。
246|用户明确忽略E：未经确认的专机传闻及谈判猜测。
263|外交访问日程，无谈判结果或经济措施。
288|汇率盘中回吐信息，没有额外政策或经营变化；本次按报价背景忽略。
326|对欧盟处理俄罗斯资产的指责，没有可确认的新资产处置方案或结果。
389|愿合理妥协的一般表态；与392联读，具体不停止战斗的立场另行保留。
390|宣传性统计对方宣称胜利的次数，没有新的军事或经济行动。
403|尚未确定的贸易会谈日程；与404合读仍无协议条款或实质进展。
404|拟讨论贸易协议的方向，与403合读仍只是未定会谈。
406|建立沟通渠道的笼统往来，未确认具体协商结果。
416|与414、415、417共同读取；主观风险评价保留在事件拼接上下文，不另立重复事件。
420|一般航行自由主张，无通航恢复或措施。
421|呼吁停止相互攻击，无已达成停火或执行行动。
422|反对黑海冲突蔓延的一般表态；未给新增损失或措施。
425|称已加大努力但没有内容，无法提取具体安全行动。
426|听证会预告及条件化市场推演；实际支票提案消息另行保留。
453|欧洲色彩的外交修辞，没有经济增量。
460|经济表现良好的一般评价，类比用户对机构积极表态的排除。
461|用户明确忽略C：应对价格欺诈的意向未给实质措施。
463|继续既定措施，未识别新措施或变化。
464|选举后继续改革的政治表态，无具体改革内容。
465|用户明确忽略A：私人信贷担忧已过的安抚性观点。
467|AI安全辩论健康的一般评价，无新增公司动作。
469|评论导流及提问，没有独立明确的新事实。
475|外长通话、担忧及呼吁和平，无协议或措施。
482|执政联盟修辞，没有经济措施。
500|与533合读仍为规则讨论日程，无新规则；类比用户排除白宫AI会议。
502|赞扬已有私营部门保障措施，无新的措施细节。
515|论坛及一般全球治理倡议，无资金项目或实施变化。
519|警务交流、情报合作和未来备忘录意向；未涉及具体商业资产或市场措施，本任务按低相关性忽略。
533|技术简报与规则讨论安排，不代表出台规则；与500合读后忽略。
550|地区问题电话讨论；与552合读无实质结果。
551|减轻燃料负担、寻找资金的一般意向，无方案。
552|与550重复的通话议题，无缓和协议或行动。
554|尚不知提案内容，不构成提案撤销或新决定。
555|必须迅速决策的空泛表态。
561|重申航行自由，无通航状态或措施变化。
574|税制改革促进生产力的一般论述；具体加速折旧政策已在573报道。
590|要求关注价格稳定的一般原则，不是具体利率预测或决定。
595|重申交通设施是攻击目标，与596、598联读未增加明确新行动。
596|重提五月警告及风险提醒，没有新行动或受损资产。
598|指责忽视旅行警告，没有新增经济或安全事件。
600|船舶市场强劲的笼统经营评价，类比用户排除摩根大通强劲交易表态。
603|重要伙伴的外交修辞，无具体合作变化。
606|计划内例行飞行及伴飞，无新增冲突损失或航运限制。
620|对既有裁决的政治批评和未量化论证的成本宣称，未宣布新措施。
624|农产品评论导流与问句，未提供独立新增供应事实。
635|质疑AI企业监管诉求，无监管决定或实施变化。
666|政党竞选资金转移，未涉及资本市场融资或经济政策；任务相关性低。
667|听证会被抗议打断，无政策决定或实质经济结果。
672|工业超级周期的宣传性宏观表态，无具体指标或计划。
674|终结威胁的政治修辞，无新的军事行动信息。
676|针对活动人士的间谍软件通报；没有商业系统中断、金融损失或新监管措施，本任务按低经济相关性忽略。
677|称看到了他国声明，未提供声明内容。
678|称会谈良好，未提供协议或措施。
681|美债市场表现最好的宣传性评价，不代表新增操作结果。
690|对媒体的政治警告，无经济措施。
692|大型银行网络韧性的一般正面评价，无具体测试或风险变化。
694|关注小银行AI安全，无新事故或监管要求。
712|AI风险谈话，仅接触事实；与720及已排除915合读无新增措施。
717|不能暂停AI的一般立场，沿用此前用户对支持性表态的尺度。
719|保持AI竞争优势的一般立场，无具体行动。
720|与用户已排除的915属于同一白宫AI会议预告，不重复保留。
721|保持国债市场稳健的一般承诺，无实际操作。
730|美元信誉与政策确定性的自我评价；无可核验资金流数字、具名买家或新增措施。
731|峰会日程，没有经济协议结果。
741|抵押贷款保险意见，未形成规则或具体产品变化。
749|兼顾AI创新和安全的一般原则。
752|总统工作时间与地点，非经济事件。
757|战略产业斗争的宣传性表述，无具体项目措施。
772|不免除AI责任的立场建议；与773合读无新法案或决定。
773|与772同一责任立场，无新责任制度实施。
778|日元走强有利于出口的一般机制说明，不是新政策或出口统计。
781|日元与出售美资产的条件性解释，没有实际出售或停止出售行动。
789|既有黑海风险说明和海事组织会谈，没有新增袭击明细或措施。
790|要求海上走廊安全的一般主张，没有实际通航变化。
793|拥有必要工具的笼统表态，工具未说明。
809|军事领导人会晤，无具体决定或新行动披露。
824|重申海峡自由承诺，无新措施。
832|核计划和平用途的既有立场，无谈判让步或新核活动。
835|取消访问改留柏林，无经济措施或明确政策原因。
846|讨论援助合作和欢迎访问，没有援助金额、承诺或交付。
855|遵守选举裁决的表态，任务经济相关性低。
859|降低AI风险的一般主张，无措施。
865|私人庆祝活动资金争议回应，无公司或经济政策新事实。
868|有新信息但未披露内容，不能据此构造事件。
887|对沙特的政治喊话，无新攻击或协议事实。
897|认真对待AI安全的一般原则，无新增公司行动。
931|首次会面日程，尚无经济结果。
961|安全训练模型的原则性声明，无具体安排。
968|红线及必要措施的军事警告，未说明新的行动或限制。
971|外交访问日程，无协议或经济结果。
991|对塞内加尔进展的一般积极评价，无具体评估修订或项目。
1003|用户明确忽略G：常规小幅融资余额变化。
1069|选举裁决争议标题，无具体资本市场信息。
1074|零售金条报价表，非公司定价战略或重大行业变化。
1078|期金盘中点位播报，无新增驱动；按常规行情忽略。
1080|股指盘中涨跌，非新增经济行动。
1090|吸引点击的军事成本标题，未提供可核验完整统计或新增采购行动。
1121|股指与个股涨幅，无新增经营事实。
1125|议长访华日程，无经济成果。
'''
DROP={int(x.split('|',1)[0]):x.split('|',1)[1] for x in REASONS.strip().splitlines()}
assert set(DROP).isdisjoint(KEEP)
assert set(DROP)|KEEP=={x['source_index'] for x in POLICY['cohort']}

# Exact local clauses are assembled into dossiers without backdating later facts.
GROUPS=[
 ('丹麦俄舰照明弹事件：险情、抗议与北约磋商立场',[51,414,415,416,417,418],
  '俄舰向丹麦直升机发射照明弹，后续披露无事先警告且距离仅几米；丹麦提出外交抗议，并表示无计划寻求北约第四或第五条磋商。',
  '51称周四，418称14日，时间表述不一致；不擅自统一事发日期。416主观风险评估作为上下文，不另算新事件。'),
 ('5000美元选举红利：条件承诺、审查、资金抵消与授权',[126,713,742,744,746,769,800],
  '提案以共和党继续控制国会两院为条件，面向成年公民每人5000美元。后续披露财政部审查、财长确认意向、推进资金抵消及可能需要国会授权；未批准或发放。',
  '用户提出内阁希望放水的解读，保留为研究假设。原文直接支持财政转移支付意向，不证明美联储降息、扩表或货币宽松。财长不增加赤字的说法是其主张，资金方案未披露。'),
 ('一汽广汽股权合作及启明信息不参与声明',[190,534],
  '190声称一汽将成为广汽第二大股东；534提到双方签署意向协议，并明确启明信息未参与、合作不涉及该公司。',
  '不把广汽拟购一汽丰田股权的164当作同一方向的股权交易；534不能独立证实第二大股东地位已经落地。'),
 ('加拿大机场经营权与资产所有权',[575,578],
  '575称政府将保留相关土地和资产所有权；578披露通过长期特许经营吸引私人投资运营四大机场。',
  '议题相近且时间接近，但575未明确指称机场；只作可能相关的上下文拼接，不将机场对象写回575的源事件。'),
 ('俄乌降级意向及谈判期间继续战斗',[324,389,392,406,480],
  '能源停火意向、条件性降级表态与俄方谈判期间不停止战斗的声明并存。',
  '不是全面停火已达成；389、406的一般外交措辞仅作上下文。'),
 ('曼德海峡紧急会议及岛屿控制',[243,332],
  '243仅预告会议；332进一步披露胡塞武装控制梅云岛及红海沿岸部分地区，不能只按会议日程排除整篇。',
  '约12%为战事前贸易份额背景，不推断当前实际受阻贸易量。'),
]

def apply(s):
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    new=s.V3_HELPER
    for i,reason in DROP.items():exclude(i,reason)
    specs=[
      (190,'一汽','acquisition','plans_equity_stake','P','来源称一汽将成为广汽第二大股东；无比例金额，未宣称交易完成'),
      (332,'胡塞武装','coverage_update','reports_strategic_island_control','R','报道胡塞武装控制梅云岛等地；会议及战前贸易占比为背景'),
      (392,'俄罗斯','coverage_update','states_no_fighting_pause_during_talks','R','外长表明谈判期间不会停止战斗，不等于宣布谈判失败'),
      (414,'丹麦','coverage_update','reports_absence_of_prior_warning','R','同一俄舰照明弹险情的新增细节：无事先警告或无线电联系'),
      (415,'丹麦','coverage_update','reports_flare_near_miss_distance','R','同一险情的距离细节：仅几米，无精确距离'),
      (417,'丹麦','coverage_update','states_no_nato_consultation_plan','R','本次事件无计划寻求北约第四或第五条磋商，非退出北约承诺'),
      (442,'中国人民银行','policy_assessment','proposes_data_center_water_measures','R','研究局局长建议计量披露、节水、水价及绿色金融；建议不是已生效规则'),
      (480,'乌克兰','coverage_update','states_conditional_deescalation_readiness','R','准备降级但要求伙伴确保俄方对关键基础设施降级措施的诚意及长期可靠性'),
      (531,'意大利','coverage_update','attributes_downed_drone_origin','R','已击落无人机；来自俄罗斯仅为意大利部长的可能性判断'),
      (575,'加拿大','coverage_update','retains_asset_ownership','P','承诺保留相关土地和资产所有权；本快讯未明确所指资产'),
      (744,'美国','spending_program','reaffirms_payment_proposal_intent','P','财长确认总统5000美元支票意图；不代表已拨款发放'),
      (746,'美国','coverage_update','signals_conditional_legislative_coordination','R','若明确需要国会授权将与议长会面；同场完整报道800确认支票提案语境'),
      (958,'金十数据','coverage_update','reports_ai_distillation_allegation','R','报道美国机构公告中的AI蒸馏指控及防御建议；不确认指控真实性'),
    ]
    for i,actor,sub,verb,mode,note in specs:
        c=new(i,actor,sub,verb,mode,note,complete=True)
        if i==190:
            s.REVIEWED_CATALOG['广汽']='organization';c['participants'].append(('广汽','object'))
            c['certainty']='uncertain';cat(c,'shareholder_rank','第二大股东')
        if i==332:
            cat(c,'controlled_location','梅云岛');m(c,'historical_trade_share',12,'12%','percent',label='本月战事前经由曼德海峡的全球贸易占比，非受阻比例')
        if i==415:cat(c,'near_miss_distance','几米')
        if i==531:c['certainty']='uncertain'
        if i==744:m(c,'proposed_payment_amount',5000,'5000美元','currency',currency='USD',label='提案支票金额，非已发放')
        if i==746:c['condition']='如果明确需要国会授权'
        if i==480:c['condition']='合作伙伴须确保俄方降级措施的诚意、长期性和可靠性'
        if i==958:
            for name in ['美国国家安全局','网络安全与基础设施安全局','联邦调查局']:
                s.REVIEWED_CATALOG[name]='government';c['participants'].append((name,'related'))
            c['certainty']='uncertain'
            new(i,'人民日报','coverage_update','rejects_ai_distillation_allegation','R','人民日报钟声否认美方AI蒸馏指控并批评技术问题政治化',complete=True)
    # Keep the pre-existing macro-view event; add only the literal payment clause.
    q=next(p.strip() for p in s.body(126).split('\n') if '若共和党' in p and '5000美元' in p)
    c=add(126,'spending_program','美国','proposes_conditional_payment',q,
          scope='若共和党中期选举保住国会控制权，向每位成年美国公民发放5000美元；尚属承诺',
          etype='region',status='planned',certainty='possible',stage='preannouncement',
          condition='共和党在中期选举中保住国会控制权')
    m(c,'proposed_payment_amount',5000,'5000美元','currency',currency='USD',label='每位成年公民的附条件提案金额')
    cat(c,'estimated_fiscal_cost_lower_bound','超过1万亿美元')
    s.REVIEWED_COMPLETE.add(126)

def finish(a,records,actions,write,support):
    action_map={x['economic_action_id']:x for x in actions}
    episodes=[];dossiers=[]
    for title,indices,summary,caveat in GROUPS:
        members=[];context=[]
        for i in indices:
            # The long macro source has an unrelated existing narrative event.
            es=[e for e in records[i]['events'] if i!=126 or e['action']['verb']=='proposes_conditional_payment']
            members += [(i,e) for e in es]
            q=a.body(i)
            if i==126:q=next(p.strip() for p in q.split('\n') if '若共和党' in p and '5000美元' in p)
            context.append(dict(source_index=i,document=a.pin(i),known_from=a.RAW[i]['published_at_utc'],quote=q))
        ids=sorted({e['economic_action_id'] for _,e in members})
        known=max([x['known_from'] for x in context]+[action_map[x]['availability']['known_from'] for x in ids])
        ep=a.base('event_episode',title);ep.update(event_episode_id=a.ident('epi_',['20260916-reviewed-cross-flash',title]),
            title=title,economic_action_ids=ids,independent_action_count=sum(action_map[x]['identity_status']=='resolved' for x in ids),
            transitions=[],availability=dict(known_from=known,available_at=a.NOW))
        # Relatedness is supported; temporal proximity alone does not prove causality.
        ordered=sorted(members,key=lambda x:(x[1]['time']['known_from'],x[0]))
        for (pi,prev),(i,e) in zip(ordered,ordered[1:]):
            if prev['economic_action_id']==e['economic_action_id']:continue
            ep['transitions'].append(dict(from_action_id=prev['economic_action_id'],to_action_id=e['economic_action_id'],relation='related_to',known_from=known,
                evidence=[dict(record_id=records[j]['record_id'],event_id=x['event_id']) for j,x in [(pi,prev),(i,e)]]))
        episodes.append(ep)
        for _,e in members:e['event_episode_id']=ep['event_episode_id']
        dossiers.append(dict(event_episode_id=ep['event_episode_id'],title=title,summary=summary,evidence_boundaries=caveat,
            source_indices=indices,availability=ep['availability'],source_fragments=context,
            atomic_events=[dict(source_index=i,record_id=records[i]['record_id'],event_id=e['event_id'],economic_action_id=e['economic_action_id']) for i,e in members]))
    audits=[]
    for item in POLICY['cohort']:
        i=item['source_index'];r=records[i]
        assert r['document_id']==item['document_id'] and a.RAW[i]['content_hash']['value']==item['content_hash']
        assert bool(r['events'])==(i in KEEP)
        linked=[d['event_episode_id'] for d in dossiers if i in d['source_indices']]
        audits.append(dict(**item,record_id=r['record_id'],event_ids=[e['event_id'] for e in r['events']],
            review_id=POLICY['review_id'],whole_source_read=True,decision='restore_event' if i in KEEP else 'context_only' if i==416 else 'exclude',
            reason=DROP[i] if i in DROP else '全文及相关快讯复核后保留具体动作、状态或有信息增量的立场；见事件和拼接证据。',
            reviewer='explicit_user' if i in USER_IGNORES or i in {190,417,744} else 'assistant_applying_user_calibration',
            episode_ids=linked,neighbor_source_indices=list(range(max(0,i-2),min(len(records),i+3))),
            neighbor_review_note='附近索引供追溯；只对拼接档案中列出的相关原文作联合语义判断，不假称每个邻居均已人工认证。'))
    write(support/'residual_no_events_review.json',audits)
    write(support/'cross_flash_dossiers.json',dossiers)
    write(support/'residual_review_policy.json',POLICY)
    return episodes,audits
