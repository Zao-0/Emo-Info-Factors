"""Refresh the compact day index and examples from the validated current output."""
from collections import Counter
import json
import zipfile
from jin10_day_store import DAY, BASELINE, read_json, _archive

def main():
    rs=read_json('structured_event_20260915_v2.json')
    qa=read_json('v2/quality_metrics.json');da=read_json('v2/document_audit.json')
    quarantined=read_json('v2/quarantined_candidates.json')
    assert qa['release_gate']['status']=='passed','Run the current release gate and QA first.'
    old=(DAY/'REVIEW_EXAMPLES.md').read_text(encoding='utf-8')
    with zipfile.ZipFile(BASELINE) as z:archived=set(z.namelist())
    updates={}
    for name in ['README.md','REVIEW_EXAMPLES.md']:
        path=DAY/name;entry='pre_human_repair/'+name
        if entry not in archived:updates[entry]=(path.read_bytes(),path.stat().st_mtime)
    if updates:_archive(BASELINE,updates)
    cov=Counter(r['extraction_meta']['coverage'] for r in rs)
    count=sum(len(r['events']) for r in rs)
    md=f'''# 金十 20260915 Structured Event 测试结果

最新数据：`structured_event_20260915_v2.json`，**{len(rs)} 份原文记录、{count} 个原子事件**。已按用户A–F校准修复，固定原文未修改、未联网补事实。北京时间范围为 **[2026-09-14 12:00, 2026-09-15 12:00)**。

| 文件 | 用途 |
| --- | --- |
| [structured_event_20260915_v2.json](structured_event_20260915_v2.json) | 唯一当前主数据 |
| [STRUCTURED_EVENT_RERUN_QA.md](STRUCTURED_EVENT_RERUN_QA.md) | 当前覆盖、校验和契约限制 |
| [STRUCTURED_EVENT_RERUN_DIFF.md](STRUCTURED_EVENT_RERUN_DIFF.md) | 与首版、人工校准前v2的差异 |
| [REVIEW_EXAMPLES.md](REVIEW_EXAMPLES.md) | 更新后的案例及用户A–F判断 |
| [support/v2_support.zip](support/v2_support.zip) | 当前依赖、候选、逐项审计和PIT回放 |
| [support/source_and_baseline.zip](support/source_and_baseline.zip) | 固定输入、首版及人工修复前v2，供追溯 |
| [support/release_validation.log](support/release_validation.log) | 最新完整发布校验 |

目录共8个文件：本层5个阅读/数据文件，support内2个ZIP和1份日志。没有第二份当前JSON或重复落盘的完整bundle。历史版属于追溯材料，与当前数据分开归档。

当前覆盖为 **{cov['complete']} complete、{cov['partial']} partial、{cov['no_events']} no_events**；另有 **{len(quarantined)} 个隔离候选**。complete表示在本测试规则下复核了应保留内容，背景和低信息量内容另有理由；它不是独立gold准确率。partial须查看剩余清单，不能理解为原文缺失。no_events仅表示数组为空，不直接作为负例。

RC1实体类型不支持自然人，部分候选主体未具名，故不能全部纳入主事件。桶、吨、月等未登记单位保留原文类别值及数值侧表，不冒充count。**本单日测试不证明当天feed完整，也未修改RC1契约来消除隔离。**

同一公告、相同指标的重复报道关联到同一economic_action_id；每份原文保留自己的证据与到达时间。不同指标和前后进展分开，相关事件可在episode中组织，后文不回填早期快讯。

完整校验通过：**{qa['release_gate']['tests_passed']} 个测试、{qa['release_gate']['negative_fixtures_rejected']} 个负例拒绝**；实际依赖bundle {qa['actual_bundle_validation']['records']}条记录验证通过。生成时间 `{rs[0]['extraction_meta']['generated_at']}`，属于事后公共信息重建；available_at保留真实处理时间。

## 读取归档

ZIP可直接浏览；脚本无需解压：

```python
import sys
sys.path.insert(0, 'tools')
from jin10_day_store import read_json
events = read_json('structured_event_20260915_v2.json')
quarantine = read_json('v2/quarantined_candidates.json')
remaining = read_json('v2/remaining_coverage_review.json')
context = read_json('v2/review_context.json')
inputs = read_json('input_manifest.json')
bundle = read_json('v2/rc1_bundle.json')  # 按需无损组合
```

当前人工校准记录为`human_review_calibration.json`；抽取判断为`curation_audit.json`，背景/排除/源内冲突为`review_context.json`。都在当前ZIP内。重跑脚本会自动归档临时审计文件。
'''
    (DAY/'README.md').write_text(md,encoding='utf-8')
    def excerpt(i):
        r=rs[i]
        return dict(source_index=i,document_id=r['document_id'],coverage=r['extraction_meta']['coverage'],whole_document_reviewed=da[i]['whole_document_reviewed'],events=[dict(event_id=e['event_id'],action=e['action']['verb'],status=e['event_status']['status'],scope=e['scope']['description'],measurements=[dict(metric=m['metric'],value=m['measurement']['value'],unit=m['unit']) for m in e['quantitative_evidence']]) for e in r['events']])
    dump=lambda x:'```json\n'+json.dumps(x,ensure_ascii=False,indent=2)+'\n```\n'
    q=next(x for x in quarantined if x['source_index']==196)
    examples='''# 当前修复结果与人工校准样例

以下JSON为当前产物字段摘录，供阅读，不是可单独验证的RC1完整记录。

## 原先两条例子的处理结果

特朗普泛泛支持AI（source_index=26）已按用户判断改为低信息量排除，保留原文和理由；不再作为“重要信息因实体限制而隔离”的例子。德马回购（630）原文完整，期限、起算日、用途和方式已补齐，现为complete。六个月保留为日历月，没有擅自换算成180天。

'''+dump(excerpt(630))+'''
## 当前仍隔离的一个例子

source_index=196：存在法院裁决这一实质动作，但短讯只写“美国法官”，没有具名法院，不能凭其他新闻补出法院ID。

'''+dump(dict(source_index=q['source_index'],source_document=q['source_document'],known_from=q['known_from'],candidate_id=q['candidate_id'],actor=q['candidate']['actor'],quote=q['candidate']['quote'],reason=q['reason']))+'''
## 已阅但仍为partial的一个例子

source_index=254：俄乌能源停火报道。可表示的条件意愿、谈判进展及能源数据已经保留；特朗普“已同意”说法和泽连斯基的个人判断仍因主体契约限制隔离。不能将其合成“双方已经正式停火”。

'''+dump(dict(source_index=254,document_id=rs[254]['document_id'],coverage=rs[254]['extraction_meta']['coverage'],whole_document_reviewed=da[254]['whole_document_reviewed'],reason=da[254]['coverage_review_reason'],events=[dict(action=e['action']['verb'],scope=e['scope']['description']) for e in rs[254]['events']],quarantined=[dict(actor=x['candidate']['actor'],quote=x['candidate']['quote']) for x in quarantined if x['source_index']==254]))+'''
## 用户A–F判断（保留评审原意）

'''
    tail=old[old.index('### A.'):]
    tail=tail.replace('这是用户评审记录，尚未重跑或过滤主事件 JSON；01C已吸收这些原则。当前判断仅覆盖这些样例，不能把六个案例直接推广成全样本已验证的分类规则。','用户A–F判断已应用到当前主JSON，01C也已吸收这些原则。其他文档的复核属于后续抽取判断，不能伪称用户已经逐条确认。')
    (DAY/'REVIEW_EXAMPLES.md').write_text(examples+tail,encoding='utf-8')
    print(json.dumps(dict(events=count,coverage=cov,quarantined=len(quarantined),files=len(list(DAY.rglob('*.*')))),ensure_ascii=False))

if __name__=='__main__':main()
