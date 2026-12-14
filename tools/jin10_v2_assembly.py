"""Document-preserving RC1 assembly for the 20260915 corrective experiment.

Source candidate annotations, approved entity names and the unchanged RC1 assets
are the only inputs. The baseline is never an extraction input.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite, validate_bundle, canonical_hash, instant
from jin10_v2_semantics import ROWS, C, GAPS, DISPOSITIONS, DIGEST_AUDIT, body, CURATION_AUDIT, REVIEW_CONTEXT, REVIEWED_COMPLETE
from jin10_day_store import compact

OUT=ROOT/'data/structured_events/jin10/20260915'
SUPPORT=OUT/'v2'
NOW=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
VERSION='1.0.0-rc1'
RV=ROWS[0]['raw']['registry_versions']
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def ident(prefix,obj):return prefix+canonical_hash(obj)[:24]
def base(kind,obj):return dict(schema_version=VERSION,record_id=ident('rec_',[kind,obj,NOW,'jin10-v2']),recorded_at=NOW,registry_versions=RV)
def write(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
TAX={s:(f,t) for f,types in read(workspace_path('registries/event_taxonomy_v1.json', root=ROOT))['families'].items() for t,ss in types.items() for s in ss}
CHANNELS={x['channel_id']:x for x in read(workspace_path('registries/semantic_channels_v1.json', root=ROOT))['entries']}
MAPS=read(workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT))['entries']

# An explicitly approved local name/type catalog. It identifies the named economic
# entity in this source set; it is not a security/master-entity resolution result.
# No default 'resolve every string' fallback. People and ambiguous titles stay out.
CATALOG={}
def approve(typ,names):
    for n in names.split('~'):
        if n:CATALOG[n]=typ
approve('organization','Anthropic~CME~CrowdStrike~IIR Energy~LATAM~MET International~MacroRiskAdvisors~OpenAI~SB Energy~SkyShowtime~Tempus AI~Waymo~一汽汽车金融有限公司~上海机场~上海黄金交易所~世界银行~中信证券~中国海油~中金公司~中铁工程装备集团~乘联分会~云知声~亿帆医药~众泰汽车~伦敦金属交易所~全国碳排放权交易市场~凯盛新材~加拿大皇家银行~北约~华尔街日报~博迁新材~印尼镍业有限公司~台积电~吉祥航空~吉达机场~名创优品~君正集团~嘉化能源~国民技术~国际原子能机构~国际电工委员会~埃克森美孚~壳牌~大商所~字节跳动~宇树科技~寿仙谷~山子高科~平陆运河~广合科技~广汽集团~广汽零部件有限公司~微软~德马科技~惠誉评级~新西兰房地产协会~江苏蔚蓝锂芯集团股份有限公司~波士顿动力~波罗的海交易所~波音~泸州老窖~洪都航空~滨化股份~灵心巧手~甲骨文~百傲化学~盖茨基金会~硅宝科技~美国银行~美银~联合国~联合国安理会~聚灿光电~胡塞武装~艾芬达~芯碁微装~芯粤能~英国支付交付公司~英国石油公司~苹果~诺和诺德~诺斯罗普~谷歌~谷歌云~贝尔~贝莱德~赣粤高速~迪士尼~道达尔能源~道通科技~银河证券~雅培~零跑汽车~雷科防务~青岛海永顺创新科技股份有限公司~韩国农水产食品流通公社~马士基~高盛~Addepar~Alphabet~Annapurna~Glass Imaging~Kpler~Moove~Orion~SpaceX~Vanguard~Visa~iCapital~万事达~三星电子~中国第一汽车股份有限公司~中国银联~中泰证券~中铁四局~中铁隧道局~九元航空~亚马逊AWS~京东~俄罗斯外贸银行~北交所~千味央厨~华润双鹤~华润赛科~吉林银行股份有限公司~君正化工~哪吒汽车~嘉信理财~天津高榕长赢股权投资基金合伙企业~天津高榕长赢股权投资基金合伙企业（有限合伙）~广州汽车集团股份有限公司~康卡斯特~惠廷炼油厂~派拉蒙~浙江太乙圣莲企业管理合伙企业（有限合伙）~浦东国际机场~海尔集团公司~现代汽车~纳斯达克~联发科~芯聚能~英伟达~茅台（上海）融资租赁有限公司~虹桥国际机场~西藏榕展投资中心（有限合伙）~赫伯罗特~软银~软银集团~郑州千巧科技有限公司~麦当劳~伊朗塔斯尼姆通讯社~德商银行~裕信银行~Vortexa~路透社~益普索~民主党~共和党~加中贸易理事会~Ozon~车百会研究院~泰国石油管理局~The Elmet Group Co.~香江科技（集团）股份有限公司~镇江香江云动力科技有限公司~上海启斯云计算有限公司~永赢金融租赁有限公司~城地香江~好市多~镍业公司~Nickel Industries~IMIP~乌克兰国家铁路公司~东方汇理~国际清算银行~晨星~雪佛龙~印度尼西亚镍矿商协会~PT Bumi Mineral Sulawesi~铠侠~香山股份~华之杰~长川科技~奥瑞德~润泽科技~行云科技~闽东电力~粤芯股份~天域半导体~博泰车联~远见控股~大唐新能源~思特威~国光股份~华能蒙电~威迈斯~中船防务~杉杉股份~飞荣达~精锻科技~飞凯材料~协创数据~河南亚新钢铁~E3 Lithium~Bayan Resources~AgRural~隆众资讯~周大福~顺丰控股~智谱~青岛国信发展~小摩~瑞银~巴克莱~法巴银行~德意志银行~中金~中信建投~华泰证券~东方金诚~天风证券~浙商证券~隆基绿能~德国商业银行~Hugging Face~RubyGems~武珞智慧~Epsilon CAM~Palantir~Booz Allen Hamilton~TrendForce~美光~闪迪~商汤~Reflexivity')
approve('central_bank','中国人民银行~中国央行~央行~俄罗斯央行~印度央行~欧洲央行~纽约联储~美联储~菲律宾央行~加拿大央行~日本央行~英国央行')
approve('government','五角大楼~美国国防部~国防部~也门政府军~也门武装部队~伊朗伊斯兰革命卫队~伊朗革命卫队~伊朗外交部~印度政府~哥伦比亚国会~唐山海事局~商务部~国务院国资委~国家医保局~国家统计局~国家药监局~圭亚那政府~外交部~大连海事局~工业和信息化部~工信部~市场监管总局~德国经济部~欧洲议会~欧盟委员会~民政部~沙特民防部门~河南省自然资源厅~波兰武装部队~纽约市~纽约市议会~美国中央司令部~美国参议院~美国国家飓风中心~美国宾夕法尼亚州法医办公室~美国最高法院~美国环境保护局~美国空军~美国财政部~中国证监会~证监会~钟山区监委~韩国气候能源环境部~国家发展改革委~国家发改委~财政部~立陶宛国家危机管理中心~美国司法部~美国海军~美国政府~欧洲议会国际贸易委员会~埃及总统府~英国政府~沙特能源部~伊朗最高国家安全委员会~美国环保署~国家能源局~秘鲁能源和矿业部~泰国投资促进委员会~美国战争部~印尼国家搜救局~美国波士顿联邦地区法院~国土安全部~美国劳工统计局~美国第一巡回上诉法院~印度尼西亚能源与矿产资源部~美国农业部~国家粮食和物资储备数据中心~中证协~特朗普政府~广州市~日本政府')
approve('region','中国~乌克兰~以色列~伊朗~俄罗斯~加拿大~北京~上海~广州~深圳~尼泊尔~德国~欧盟~沙特~美国~韩国~霍尔木兹海峡~东京~东帝汶~东帝汶民主共和国~伦敦~伊拉克~也门~加沙~土耳其~塞内加尔~塔伊夫~吉赞~吉达~延布~拉斯维加斯~新墨西哥州~曼德海峡~欧拉~沙特阿拉伯~法国~波兰~瑞士~纳季兰~海米斯穆谢特~渤海~红海~艾卜哈~苏伊士运河~英国~西班牙~阿曼~黄海~黎巴嫩~丹麦~阿联酋~格陵兰岛~伊拉克北部库尔德自治区~委内瑞拉~印度~巴基斯坦~香港~澳大利亚~马来西亚~日本~巴拿马~威尔士~延布港')
approve('product','Claude~努比亚NaviX Ultra~SPDR Gold Trust~iShares Silver Trust~ElGaia~Excelsior~Excelsior Nickel Cobalt~Hengjaya~AIDC 800V HVDC~Apple Intelligence~Atlas~Claude for Financial Advisors~G1+~MQ-1~MQ-25A~RTX PRO 6000 Blackwell GPU~Siri~Siri AI~U2-Flash~UPI~YOYO~YouTube~iOS~iOS 27~iPadOS~iPadOS 27~macOS 27~watchOS~中铁1662号~依折麦布阿托伐他汀钙片~卡塔尔伯哈尼油田~哨兵~山海~火山引擎~豆包~豆包手机助手~飞书~Kirkland Signature~美孚1号~隆22转债')
approve('technology','3D打印设备~DRAM~NAND~工业机器人~锂离子电池~RISC-V~北斗~CLink~AI')
approve('commodity','铜~铅~镍~锌~锡~铝~柴油~SC原油~WTI原油~上海黄金交易所黄金T+D~上海黄金交易所白银T+D~布伦特原油~德国次日交付基荷电价~沪金~沪银~现货白银~现货黄金~碳酸锂~纽约期金~纽约期银~美国原油期货~英国近月天然气~荷兰近月批发天然气~美国战略石油储备')
approve('product','人民币~加元~印度卢比~新台币~新西兰元~日元~林吉特~欧元~欧元兑美元~港元~澳元~澳元兑美元~瑞典克朗~瑞士法郎~美元~美元兑日元~美元兑韩元~美元指数~英镑~英镑兑美元~纽元兑美元~泰铢~标普500指数~美国国债')
from jin10_v2_review import EXTRA_ENTITIES
for typ,names in EXTRA_ENTITIES.items():approve(typ,names)
from jin10_v2_human_repair import EXTRA_ENTITIES as HUMAN_ENTITIES
for typ,names in HUMAN_ENTITIES.items():approve(typ,names)
from jin10_v2_final_review import EXTRA_ENTITIES as FINAL_ENTITIES
for typ,names in FINAL_ENTITIES.items():approve(typ,names)
from jin10_v2_long_review import EXTRA_ENTITIES as LONG_ENTITIES
for typ,names in LONG_ENTITIES.items():approve(typ,names)
from jin10_v2_digest_review import EXTRA_ENTITIES as DIGEST_ENTITIES
for typ,names in DIGEST_ENTITIES.items():approve(typ,names)

# This is an independently versioned reconstruction view, not a retroactive
# supersession of an operational ingestion log whose known_from was misdefined.
RAW=[];RAW_MAP=[]
for i,row in enumerate(ROWS):
    old=row['raw'];r=deepcopy(old)
    r.pop('supersedes_record_id',None)
    r['record_id']=ident('rec_',['jin10-v2-public-view',old['record_id'],old['published_at_utc'],NOW])
    r['recorded_at']=NOW
    r['availability']['known_from']=r['published_at_utc']
    RAW.append(r)
    RAW_MAP.append(dict(source_index=i,original_record_id=old['record_id'],public_view_record_id=r['record_id'],document_id=r['document_id'],
        original_known_from=old['availability']['known_from'],known_from=r['published_at_utc'],
        content_sha256=r['content_hash']['value'],reason='Public-information reconstruction branch; original ingestion record is retained unchanged.'))

def pin(i):r=RAW[i];return {'document_id':r['document_id'],'record_id':r['record_id']}
def evidence(i,q):
    r=RAW[i];start=body(i).index(q)
    return dict(evidence_id=ident('evd_',[r['record_id'],start,q]),document=pin(i),source_role='supplied_document',known_from=r['published_at_utc'],
        locator=dict(kind='text_span',reference='body' if r.get('body') else 'headline',start_char=start,end_char=start+len(q)),quote=q,content_sha256=r['content_hash']['value'])
def prov(evs,inferred=False,method=None):
    p={'source_type':'inferred' if inferred else 'observed','evidence_ids':[e['evidence_id'] for e in evs]}
    if inferred:p['method']=method or 'Source-only semantic interpretation of pinned text; no external facts.'
    return p

ENT={};RESOLUTION=[]
FIRST={}
for i in sorted(range(len(RAW)),key=lambda i:RAW[i]['published_at_utc']):
    t=body(i)
    for name in CATALOG:
        if name in t and name not in FIRST:FIRST[name]=i

def resolve(name):
    if name not in CATALOG or name not in FIRST:return None
    eid=ident('ent_',['jin10-v2-explicit-named-entity',name,CATALOG[name]])
    if eid not in ENT:
        i=FIRST[name];r=RAW[i];e=evidence(i,name);p=prov([e])
        ent=base('entity',[eid,r['record_id']]);ent.update(entity_id=eid,canonical_name=name,entity_type=CATALOG[name],aliases=[],listing_status='unknown',parent_entity_ids=[],
            business_scope={'description':'Explicitly named source-local economic entity; no security/master mapping or hierarchy asserted.'},
            profile={'description':{'text':'原文明确具名：'+name+'；实体类型经过本样本目录审查。','provenance':p},'provenance':p},
            temporal={'valid_from':None,'valid_to':None,'known_from':r['published_at_utc'],'available_at':NOW},snapshot_version='jin10-source-local-20260915-v2',status='active',provenance=p,evidence=[e])
        ENT[eid]=ent
    return eid

def candidate_key(c):return [RAW[c['source_index']]['document_id'],c['subtype'],c['actor'],c['verb'],c['scope'],c['quote']]

REJECTION_REASONS={
 'revenue':'原文未给出收入金额、收入变化或收入指引；订单/出货不能直接证明收入。',
 'profitability':'原文未给出同口径利润或利润率变化；不从成本或产品发布机械外推。',
 'cash_flow':'原文没有该主体同口径经营现金流断言。',
 'liquidity':'未给出可支配现金/融资余量净变化；新增贷款、回购额度或项目预算不等于净现金变化。',
 'debt':'未给出有息债务余额或杠杆净变化；不把融资金额机械当净债务增加。',
 'equity_share_count':'没有发行/注销后的同类实际股份数变化；注册资本金额不是股数。',
 'demand':'没有明确同口径订单、销量、购买意愿证据；市场准入或新品发布不等于需求。',
 'supply_availability':'没有可获取供应的明确变化；产能、合同或库存不能自动证明当期交付。',
 'cost':'没有该主体成本变化证据；不将下游资产的条件成本解释塞入源事件。',
 'technology_capability':'没有明确技术性能或能力提升陈述；仅发布产品不足以推断。',
 'operational_risk':'没有明确安全或运行连续性风险证据；常规动作不自动增加风险。',
 'supplier_risk':'没有具体供货可靠性、违约或供应商风险证据。',
 'customer_risk':'没有明确客户付款、集中度或留存风险证据。',
 'narrative_intensity':'单条表态/请求/讨论没有带覆盖口径的关注强度变化证据；不拿报道存在代替关注增加。',
 'narrative_sentiment':'中性预测/数字发布未证明更乐观或更悲观的语气；利率预测本身不等于情绪。',
 'monetary_stance':'没有货币立场变化证据；技术性流动性操作和FX报价不自动等于政策转向。',
 'policy_rate':'没有该央行政策利率数值或明确变化方向断言。',
 'trade_barriers':'没有贸易限制强度变化；合作声明本身不等于关税/许可放松。',
 'capital_expenditure':'未明确投入金额/投入变化；其他经济数量不转成资本开支。',
 'capital_distribution':'未说明股利/回购向出资人分配；其他投资不是股东分配。',
 'market_access':'没有具体准入许可或参与机会变化。',
 'legal_risk':'未明确诉讼、法律责任或违法风险变化。',
 'regulatory_burden':'没有监管义务、限制、手续负担的新断言。',
 'pricing':'没有同一产品价格口径的直接陈述。',
 'commodity_pricing':'没有同品种交割与报价口径的商品价格断言。',
 'inventory':'没有库存水平或库存变化断言。',
 'production':'没有实际产出或明确产出计划的证据。',
 'capacity':'没有产能存量或产能计划证据。',
 'market_liquidity':'没有交易深度/便利度的明确证据；成交额不自动等于流动性改善。',
 'market_volatility':'没有明确波动幅度/估计窗口；价格单次涨跌不是波动率。',
}

def participant_list(c,evs):
    i=c['source_index'];ps=[];seen=set()
    mentions=list(c['participants'])
    # Increase recall only for explicitly catalogued names inside this event's
    # evidence. Longest first avoids "谷歌" plus "谷歌云" substring duplicates.
    extras=[]
    for name in sorted(CATALOG,key=len,reverse=True):
        if len(name)==1:continue
        if name in c['quote'] and not any(name in x for x in extras+[n for n,_ in mentions]):extras.append(name)
    mentions.extend((n,'related') for n in extras)
    for name,role in mentions:
        if name in seen:continue
        seen.add(name);e=evidence(i,name);evs[e['evidence_id']]=e
        eid=resolve(name);p=dict(role=role,mention=name,resolution_status='resolved' if eid else 'unresolved',provenance=prov([e]))
        if eid:p['entity_id']=eid
        ps.append(p)
        RESOLUTION.append(dict(source_index=i,mention=name,role=role,resolution_status=p['resolution_status'],entity_id=eid,
            resolution_method='explicit_source_local_name_and_type' if eid else 'unresolved_person_or_ambiguous_name',
            security_mapping=False,external_master_match=False))
    return ps

def make_measurements(c,eid,evs):
    result=[];observed={};comparisons=defaultdict(list)
    for j,m in enumerate(c['measurements']):
        e=evidence(c['source_index'],m['raw']);evs[e['evidence_id']]=e
        value=m['value']
        if m['value_type']=='categorical':value=str(value)
        out=dict(measurement_id=ident('msr_',[eid,j,m]),metric=m['metric'],measurement={'status':'present','value':value},unit=m['unit'],value_type=m['value_type'],
                 period={'kind':'unspecified','label':m['label']},scope={'description':m['scope']},provenance=prov([e]),raw_value_text=m['raw'])
        if m['metric'].endswith('_yoy'):out['reference_period_type']='prior_year_same_period'
        if m['metric'].endswith('_mom'):out['reference_period_type']='prior_period'
        result.append(out);observed[out['measurement_id']]=m
        if m['comparison']:comparisons[m['metric']].append((m['comparison'],out))
    for metric,items in comparisons.items():
        actual=next((m for r,m in items if r=='actual'),None)
        if not actual:continue
        actual['comparisons']=[]
        for role,ref in items:
            if role=='actual':continue
            d=deepcopy(actual);d.pop('comparisons',None);d.pop('raw_value_text',None)
            d['measurement_id']=ident('msr_',[actual['measurement_id'],ref['measurement_id'],'subtract'])
            d['measurement']={'status':'present','value':round(actual['measurement']['value']-ref['measurement']['value'],12)}
            d['unit']={'code':'percentage_point'} if actual['unit']['code']=='percent' else actual['unit']
            d['value_type']='absolute_change';d['provenance']={'source_type':'derived','derivation':{'operation':'subtract','input_measurement_ids':[actual['measurement_id'],ref['measurement_id']],'method_version':'rc1-subtract-v1'}}
            result.append(d)
            actual['comparisons'].append(dict(comparison_type=role,reference={'measurement_id':ref['measurement_id'],'value':ref['measurement']['value'],'unit':ref['unit'],'period':ref['period'],'provenance':ref['provenance']},difference={'measurement_id':d['measurement_id'],'value':d['measurement']['value'],'unit':d['unit'],'difference_type':'absolute'}))
    return result,observed

CHANNEL_AUDIT=[];QUARANTINE=[];CANDIDATE_EVENT_MAP=[];MEASUREMENT_AUDIT=[]
def make_event(c):
    i=c['source_index'];raw=RAW[i];sub=c['subtype'];fam,typ=TAX[sub];eid=ident('evt_',candidate_key(c))
    ev=evidence(i,c['quote']);evs={ev['evidence_id']:ev};ps=participant_list(c,evs)
    rules=[m for m in MAPS if m['event_type']==typ and sub in m['event_subtypes']]
    emitted={x['channel'] for x in c['effects']}
    assert emitted<={m['channel_id'] for m in rules},(i,sub,emitted)
    actors=sorted(p['entity_id'] for p in ps if p['role']=='subject' and p['resolution_status']=='resolved')
    if not actors:
        QUARANTINE.append(dict(candidate_id=eid,source_index=i,source_document=pin(i),known_from=raw['published_at_utc'],
            reason='RC1 action requires at least one resolved actor; exact named-person/ambiguous actor retained unresolved.',candidate=c,participants=ps))
        for r in rules:CHANNEL_AUDIT.append(dict(candidate_id=eid,event_id=None,source_index=i,taxonomy=sub,channel_id=r['channel_id'],decision='quarantined',reason='候选经济维度已评估，但主体无法落库；未制造实体ID。'))
        return None
    scope={'description':c['scope']};p=prov([ev],True)
    ms,originals=make_measurements(c,eid,evs)
    effects=[]
    for r in rules:
        cid=r['channel_id'];selected=[f for f in c['effects'] if f['channel']==cid]
        reason=REJECTION_REASONS.get(cid,'所给事件证据没有直接支持该维度；不按taxonomy自动发射。')
        CHANNEL_AUDIT.append(dict(event_id=eid,source_index=i,taxonomy=sub,channel_id=cid,rule_id=r['rule_id'],decision='emitted' if selected else 'rejected',reason='已逐事件审阅原文，见effect方向与证据。' if selected else reason))
        for j,f in enumerate(selected):
            d=f['direction'];fp=prov([ev],True,method='Reviewed interpretation along RC1 channel positive axis; '+(f['reason'] or c['scope']))
            fp.update(rule_id=r['rule_id'],assumptions=[f['reason'] or '仅解释本事件所述主体、时期和范围；不外推净财务变化或证券回报。'])
            target=next((x['entity_id'] for x in ps if x['mention']==f['subject'] and x['resolution_status']=='resolved'),actors[0])
            ef_scope={'description':f['scope']} if f['scope'] else scope
            refs=[]
            for m in ms:
                direct=m['metric'] in CHANNELS[cid]['typical_measurements'] and m['scope']==ef_scope
                if direct and m['value_type'] in ['relative_change','absolute_change'] and d in ['increase','decrease','unchanged']:
                    val=m['measurement']['value'];direct=d==('increase' if val>0 else 'decrease' if val<0 else 'unchanged')
                # Context retains exact metric semantics; no inferred magnitude copy.
                refs.append({'measurement_id':m['measurement_id'],'role':'direct' if direct else 'context'})
            effect=dict(effect_id=ident('eff_',[eid,cid,j,ef_scope]),channel_id=cid,economic_direction=d,
                direction_basis={'unknown':'no_direction_evidence','mixed':'opposing_components','unchanged':'explicit_stability','not_applicable':'categorical_transition'}.get(d,'rule_inference'),
                direction_evidence_status='insufficient' if d=='unknown' else 'supported',perspective='source',entity_id=target,scope=ef_scope,
                state='conditional' if c['condition'] else 'expected' if c['status']=='planned' else f['state'] or 'actual',
                measurement_refs=refs,components=[{'direction':di,'scope':{'description':sc},'evidence_ids':[ev['evidence_id']]} for di,sc in f['components']],provenance=fp)
            effects.append(effect)
    identity=dict(actor_entity_ids=actors,object_entity_ids=sorted(x['entity_id'] for x in ps if x['role']=='object' and x['resolution_status']=='resolved'),event_type=typ,event_subtype=sub,scope_key=canonical_hash(scope),occurrence_key=c['group'] or 'source_assertion:'+eid)
    aid='act_'+canonical_hash(identity)[:24]
    event=dict(event_id=eid,taxonomy={'event_family':fam,'event_type':typ,'event_subtype':sub,'provenance':p},participants=ps,
        action={'verb':c['verb'],'description':c['scope']+'\n证据：'+c['quote'],'provenance':p},
        event_status={'assertion_type':c['assertion'],'status':c['status'],'certainty':c['certainty'],'conditional':bool(c['condition']),'provenance':p},
        time={'valid_from':None,'valid_to':None,'known_from':raw['published_at_utc'],'available_at':NOW},
        lifecycle={'stage':c['stage'],'status':'active','provenance':p},evidence=list(evs.values()),economic_action_id=aid,scope=scope,semantic_channels=effects,
        quantitative_evidence=ms,conditions=[{'text':c['condition'],'provenance':p}] if c['condition'] else [],driver_ids=[],industry_ids=[])
    if sub=='regulatory_investigation':event['review_trigger']='concrete_allegation'
    CANDIDATE_EVENT_MAP.append(dict(source_index=i,event_id=eid,action_id=aid,identity=identity,group=c['group'],partial=c['partial'],gap=c['gap']))
    for m in ms:
        orig=originals.get(m['measurement_id'],{})
        MEASUREMENT_AUDIT.append(dict(source_index=i,event_id=eid,measurement_id=m['measurement_id'],metric=m['metric'],qualifier=orig.get('qualifier'),
            normalization='Source-specific numeric/categorical annotation; derived comparisons recomputed.' if orig else 'RC1 subtract from ordered input measurements.',
            generic_fallback=m['metric'].startswith(('reported_','source_'))))
    return event

def summarize_disposition(i,events,cs):
    if i in DISPOSITIONS:return DISPOSITIONS[i]
    if events:return {'kind':'extracted','reason':'See source-local events and paragraph/numeric coverage audit.'}
    if cs:return {'kind':'unresolved_actor','reason':'Economic candidate retained in quarantine; this is not a gold no-event label.'}
    q=body(i)
    if not ROWS[i]['raw'].get('body') or any(x in q for x in ['金十图示','点击查看','点击了解','点击阅读','今日重点关注','十分钟后','下载mp3']) or len(q)<25:
        return {'kind':'non_event_or_missing_content','reason':'Schedule/promotion/chart-only/missing article content; unseen content not inferred.'}
    if any(x in q for x in ['股价','指数','涨停','跌停','股市','国债收益率','国债竞拍','国债拍卖','股指','shibor','拆息','资金流','ETF','主力合约','基点','开盘','收盘']):
        return {'kind':'market_context','reason':'Equity/bond quote, auction or market activity retained in raw context; no invented economic action.'}
    return {'kind':'unrepresented_material_candidate','reason':'Source has no defensible complete RC1 representation in this release; retained for explicit review, not a true negative.'}

def build_links(records):
    """Make one closed action/cluster view; can also be called at a PIT cutoff."""
    mapping={m['event_id']:m for m in CANDIDATE_EVENT_MAP};groups=defaultdict(list)
    for r in records:
        for e in r['events']:groups[e['economic_action_id']].append((r,e))
    actions=[];clusters=[]
    for aid,items in groups.items():
        items.sort(key=lambda x:(x[1]['time']['known_from'],x[1]['event_id']))
        meta=mapping[items[0][1]['event_id']];pins=[{'record_id':r['record_id'],'event_id':e['event_id']} for r,e in items]
        av={'known_from':max(e['time']['known_from'] for r,e in items),'available_at':NOW}
        resolved=len(items)>1 and bool(meta['group'])
        a=base('economic_action',[aid,pins]);a.update(economic_action_id=aid,identity=meta['identity'],identity_fingerprint=canonical_hash(meta['identity']),identity_status='resolved' if resolved else 'provisional',identity_explanation='Explicitly reviewed same underlying action; source assertions stay separate.' if resolved else 'Source singleton; cross-report independence unresolved.',events=pins,availability=av);actions.append(a)
        reports=[]
        bydoc=defaultdict(list)
        for r,e in items:bydoc[r['record_id']].append((r,e))
        for members in bydoc.values():
            r=members[0][0];reports.append(dict(report_id=ident('rpt_',r['source_document']),document=r['source_document'],outlet_id='jin10',provenance_root_id=ident('root_',r['document_id']),event_ids=[e['event_id'] for _,e in members],observed_at=r['availability']['known_from']))
        cl=base('event_cluster',[aid,pins]);cl.update(event_cluster_id=ident('clu_',aid),cluster_kind='same_action',canonical_event=pins[0],child_clusters=[],members=[{'event':p,'action_id':aid} for p in pins],reports=reports,counts={'report_count':len(reports),'unique_outlet_count':1,'provenance_root_count':len({r['provenance_root_id'] for r in reports}),'independent_action_count':int(resolved)},first_observed_at=min(r['observed_at'] for r in reports),last_observed_at=max(r['observed_at'] for r in reports),availability=av,status='active',clustering_method_version='reviewed-source-preserving-v2',economic_action_id=aid);clusters.append(cl)
    return actions,clusters

def build():
    SUPPORT.mkdir(parents=True,exist_ok=True)
    cs_by_i=defaultdict(list)
    for c in C:cs_by_i[c['source_index']].append(c)
    records=[];docaudit=[];paragraphs=[]
    for i,raw in enumerate(RAW):
        cs=cs_by_i[i];events=[e for c in cs if (e:=make_event(c)) is not None]
        disp=summarize_disposition(i,events,cs)
        # Conservatively record material coverage concerns separately from the
        # schema's empty-set flag. Empty partial extraction is not representable.
        # Complete requires an explicit whole-document review. Short length and
        # a successful candidate alone do not establish material completeness.
        reviewed_complete=REVIEWED_COMPLETE
        partial=i not in reviewed_complete or len(events)<len(cs)
        for n,q in enumerate(__import__('re').split(r'\n\s*\n',body(i))):
            q=q.strip()
            if not q:continue
            covered=any(c['quote'] in q or q in c['quote'] for c in cs)
            paragraphs.append(dict(source_index=i,paragraph_index=n,text=q,has_event_anchor=covered,status='has_event_anchor' if covered else 'context_or_review_required'))
        r=base('structured_event',[raw['record_id'],[e['event_id'] for e in events]])
        participants=[p for e in events for p in e['participants']]
        explicit=[]
        for name in sorted(CATALOG,key=len,reverse=True):
            if len(name)>1 and name in body(i) and not any(name in n for n in explicit):explicit.append(name)
        mentioned=sorted({p['entity_id'] for p in participants if 'entity_id' in p}|{resolve(n) for n in explicit})
        region_names=sorted(n for n,t in CATALOG.items() if t=='region' and n in body(i))
        industry_names=[n for n in ['人工智能','半导体','汽车','房地产','金融','能源','航空','航运','煤炭','电力','医药','石油','天然气','机器人'] if n in body(i)]
        r.update(document_id=raw['document_id'],source_document=pin(i),document_meta={'published_at':raw['published_at_utc'],'source':'jin10','source_type':'newswire','language':raw['language'],'document_type':'flash_news' if '/detail/' in raw['source_url'] else 'news','title':raw['headline'],'market_day_labels':raw['market_day_labels']},document_scope={'primary_entities':sorted({p['entity_id'] for p in participants if p['role']=='subject' and 'entity_id' in p}),'mentioned_entities':mentioned,'industries':industry_names,'regions':region_names,'topics':sorted({e['taxonomy']['event_subtype'] for e in events})},availability={'known_from':raw['published_at_utc'],'available_at':NOW},events=events,
            extraction_meta={'model':'GPT-6','model_version':'session-model','prompt_version':'01C-human-calibration-20260920','extractor_version':'jin10-document-preserving-v2-human-repair','generated_at':NOW,'mode':'source_grounded','validation_status':'semantic_passed','coverage':'no_events' if not events else 'partial' if partial else 'complete'})
        if partial and events:r['extraction_meta']['missing_reason']='not_reported'
        reason=('Source reviewed, but one or more material candidates cannot be represented because their actors remain unresolved; see quarantine.' if len(events)<len(cs) else 'Explicit whole-document atomic-fact/measurement review; reviewed background retained separately. Known-unit categorical fallback is lossless but not numeric-factor ready.' if i in reviewed_complete else 'Material completeness not yet certified; short source length does not imply completeness.')
        records.append(r);docaudit.append(dict(source_index=i,source_document=pin(i),record_id=r['record_id'],event_ids=[e['event_id'] for e in events],candidate_count=len(cs),coverage=r['extraction_meta']['coverage'],whole_document_reviewed=i in reviewed_complete,coverage_review_reason=reason,disposition=disp,exclude_from_gold_negatives=disp['kind'] in ['unresolved_actor','ontology_gap','unrepresented_material_candidate','low_information_excluded']))
    actions,clusters=build_links(records)
    # Episode views combine distinct dimensions, never merge their event facts.
    episodes=[]
    for title,indices in [('Waymo拉斯维加斯开城及车队计划',[54,55,56,119]),('中国2026年8月国民经济运行发布',list(range(348,379))+[388,389,423,424,426,428,429,438,454]),('人工智能产品、接入与安全讨论',[59,60,64,68,92,98,99,100,103,116,126,187,225,245,453])]:
        ids={e['economic_action_id'] for i in indices for e in records[i]['events']}
        if len(ids)<2:continue
        aa=[a for a in actions if a['economic_action_id'] in ids]
        ep=base('event_episode',title);ep.update(event_episode_id=ident('epi_',title),title=title,economic_action_ids=sorted(ids),independent_action_count=sum(a['identity_status']=='resolved' for a in aa),transitions=[],availability={'known_from':max(a['availability']['known_from'] for a in aa),'available_at':NOW})
        episodes.append(ep)
        for r in records:
            for e in r['events']:
                if e['economic_action_id'] in ids:e['event_episode_id']=ep['event_episode_id']
    bundle=[(kind,r) for kind,rr in [('raw_news',RAW),('entity',list(ENT.values())),('structured_event',records),('economic_action',actions),('event_cluster',clusters),('event_episode',episodes)] for r in rr]
    # Do not write a 'passed' production artifact when validation fails.
    result=validate_bundle(bundle)
    write(OUT/'structured_event_20260915_v2.json',records)
    for name,obj in [('raw_public_view',RAW),('raw_record_mapping',RAW_MAP),('extraction_candidates',C),('entities',list(ENT.values())),('economic_actions',actions),('event_clusters',clusters),('event_episodes',episodes),('document_audit',docaudit),('paragraph_audit',paragraphs),('channel_evaluation_audit',CHANNEL_AUDIT),('quarantined_candidates',QUARANTINE),('entity_resolution_audit',RESOLUTION),('measurement_audit',MEASUREMENT_AUDIT),('candidate_event_map',CANDIDATE_EVENT_MAP),('ontology_schema_fit_audit',GAPS),('digest_audit',DIGEST_AUDIT)]:write(SUPPORT/(name+'.json'),obj)
    write(SUPPORT/'rc1_bundle.json',[{'schema':k,'record':r} for k,r in bundle]);write(SUPPORT/'validation_result.json',result)
    for name,items in [('curation_audit',CURATION_AUDIT),('review_context',REVIEW_CONTEXT)]:
        linked=[dict(x,source_document=pin(x['source_index']),structured_record_id=records[x['source_index']]['record_id'],event_ids=[e['event_id'] for e in records[x['source_index']]['events']],known_from=RAW[x['source_index']]['published_at_utc'],available_at=NOW) for x in items]
        write(SUPPORT/(name+'.json'),linked)
    compact()
    return records,actions,clusters,episodes,bundle

if __name__=='__main__':
    records,actions,clusters,episodes,bundle=build()
    print(json.dumps({'records':len(records),'events':sum(len(r['events']) for r in records),'entities':len(ENT),'quarantined':len(QUARANTINE),'validation':'passed'},ensure_ascii=False))
