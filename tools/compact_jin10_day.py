"""One-time directory cleanup with before/after evidence and two review examples."""
import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from jin10_day_store import DAY, CURRENT, BASELINE, LOG, compact, read_json, read_bytes, _archive

def main():
    files=[p for p in DAY.rglob('*') if p.is_file()]
    original_size=sum(p.stat().st_size for p in files)
    main_path=DAY/'structured_event_20260915_v2.json'
    main_hash=hashlib.sha256(main_path.read_bytes()).hexdigest()
    original_bundle=read_json('v2/rc1_bundle.json')
    raw=read_json('input_manifest.json');records=read_json('structured_event_20260915_v2.json')
    quarantine=next(x for x in read_json('v2/quarantined_candidates.json') if x['source_index']==26)
    audit=read_json('v2/document_audit.json')[630];r=records[630];event=r['events'][0]
    baseline_names=['input_manifest.json','structured_event_20260915.json','rc1_bundle.json']
    preserved={name:hashlib.sha256(read_bytes(name)).hexdigest() for name in baseline_names}
    compact()
    assert original_bundle==read_json('v2/rc1_bundle.json')
    assert main_hash==hashlib.sha256(main_path.read_bytes()).hexdigest()
    for name,digest in preserved.items():assert hashlib.sha256(read_bytes(name)).hexdigest()==digest
    def local(i):return datetime.fromisoformat(raw[i]['raw']['published_at_utc'].replace('Z','+00:00')).astimezone(ZoneInfo('Asia/Shanghai')).isoformat()
    qsnippet={'source_index':26,'document_id':quarantine['source_document']['document_id'],'candidate_id':quarantine['candidate_id'],'actor':quarantine['candidate']['actor'],'action_verb':quarantine['candidate']['verb'],'subject_resolution_status':'unresolved','event_status':quarantine['candidate']['status'],'reason':quarantine['reason']}
    psnippet={'source_index':630,'document_id':r['document_id'],'event_id':event['event_id'],'coverage':r['extraction_meta']['coverage'],'whole_document_reviewed':audit['whole_document_reviewed'],'event_subtype':event['taxonomy']['event_subtype'],'action_verb':event['action']['verb'],'status':event['event_status']['status'],'measurements':[{'metric':m['metric'],'value':m['measurement']['value'],'unit':m['unit'],'raw_value_text':m.get('raw_value_text')} for m in event['quantitative_evidence']]}
    examples=f'''# 隔离候选与未确认完整覆盖：各一条

以下从既有 v2 结果中选取，未重新抽取或修改事件。JSON 是便于阅读的字段摘录，不是独立 RC1 完整记录。

## 1. 隔离候选：特朗普就 AI 发展表态

- source_index：26；发布时间（北京时间）：{local(26)}。
- 原文 document_id：`{quarantine['source_document']['document_id']}`。

> {raw[26]['raw'].get('body') or raw[26]['raw']['headline']}

```json
{json.dumps(qsnippet,ensure_ascii=False,indent=2)}
```

原文主语是自然人“特朗普”。当前 RC1 实体类型没有 person，而 Economic Action 又要求至少一名已解析主体。因此候选保留在隔离审计，没有进入这篇文档的最终 events[]，也没有把“特朗普”替换成“美国”来凑齐必填字段。这是当前契约和实现的适配问题，不表示原文没有经济信息，也不能作为无事件负例。

完整候选位于 `support/v2_support.zip` → `quarantined_candidates.json`，按 source_index=26 查找。

## 2. 未确认完整覆盖：德马科技拟回购股份

- source_index：630；发布时间（北京时间）：{local(630)}。
- 原文 document_id：`{r['document_id']}`。

> {raw[630]['raw'].get('body') or raw[630]['raw']['headline']}

```json
{json.dumps(psnippet,ensure_ascii=False,indent=2)}
```

已经提取“拟回购”，并保留计划状态、3000万—6000万元预算范围、23.23元/股价格上限。它已进入最终 JSON。

标为 partial 的直接原因是 **尚未完成全文完整性验收**，不是 schema 校验失败。这条还有一个可见的完善点：原文“董事会审议通过之日起6个月内”的期限仍在证据文本里，但没有单独结构化为期限/时间约束。

444 份 partial 文档是“未确认完整覆盖”的总数，不能解释为已经逐篇确认都有遗漏。完整文档记录在主 JSON 中；对应审计在 `support/v2_support.zip` → `document_audit.json`，按 source_index=630 查找。
'''
    (DAY/'REVIEW_EXAMPLES.md').write_text(examples,encoding='utf-8')
    receipt={'operation':'lossless archive and duplicate v2 bundle removal','before_files':len(files),'before_bytes':original_size,'main_json_sha256_unchanged':main_hash,'baseline_source_sha256_unchanged':preserved,'reconstructed_bundle_record_count':len(original_bundle),'reconstructed_bundle_equal':True,'removed_duplicate':'v2/rc1_bundle.json','archive_members_verified_before_unlink':True}
    _archive(CURRENT,{'compaction_audit.json':((json.dumps(receipt,ensure_ascii=False,indent=2)+'\n').encode(),datetime.now().timestamp())})
    after=[p for p in DAY.rglob('*') if p.is_file()]
    # README is the final remaining visible document, created below.
    readme=f'''# 金十 20260915 Structured Event 测试结果

默认查看 `structured_event_20260915_v2.json`：671 条文档记录、735 个原子事件。这里只保留最新主数据和阅读材料；第一版与审计材料已压缩归档。

| 文件 | 用途 |
| --- | --- |
| [structured_event_20260915_v2.json](structured_event_20260915_v2.json) | 最新事件数据 |
| [STRUCTURED_EVENT_RERUN_QA.md](STRUCTURED_EVENT_RERUN_QA.md) | 质量统计、校验和未解决问题 |
| [STRUCTURED_EVENT_RERUN_DIFF.md](STRUCTURED_EVENT_RERUN_DIFF.md) | 与第一版的具体差异 |
| [REVIEW_EXAMPLES.md](REVIEW_EXAMPLES.md) | 一条隔离候选与一条 partial 文档，附原文和 JSON 摘录 |
| [support/v2_support.zip](support/v2_support.zip) | v2 实体/action/cluster/raw 依赖表、候选、审计、PIT 样例及精简操作审计 |
| [support/source_and_baseline.zip](support/source_and_baseline.zip) | 固定原始输入、第一版及其审计、旧 README/暂停检查点 |
| [support/release_validation.log](support/release_validation.log) | 最近一次完整发布校验日志 |

主 JSON 内容没有变化。归档前逐文件验证副本；原始输入和第一版保留原字节。重复的 `v2/rc1_bundle.json` 已移除，它等于主 JSON 加归档中的依赖表，已验证重建后的 3321 条记录与原集合完全相同。首版 bundle 在历史归档内保留，便于复核旧结果。

原目录有 {len(files)} 个文件，约 {original_size/1024/1024:.2f} MiB。精简后日常只需阅读本层 5 个文件；support 内 2 个 ZIP 和 1 份日志。完整精简验证记录在 `v2_support.zip/compaction_audit.json`。

## 读取归档与完整 bundle

ZIP 可直接浏览。脚本/测试也支持旧逻辑路径，无需解压回原目录：

```python
import sys
sys.path.insert(0, 'tools')
from jin10_day_store import read_json

records = read_json('structured_event_20260915_v2.json')
quarantined = read_json('v2/quarantined_candidates.json')
document_audit = read_json('v2/document_audit.json')
raw = read_json('input_manifest.json')
full_bundle = read_json('v2/rc1_bundle.json')  # 按需组合，无冗余落盘
```

后续运行 v2 assembler/QA 会自动重新归档临时审计文件；旧版生成脚本写入历史归档，不覆盖最新目录索引。不要把 ZIP 解压到主目录后长期保留重复副本。

## 数据边界

14 份 complete、444 份 partial、213 份 no_events；另有49个隔离候选。partial 是完整性未验收，并非每份都已确认漏提；no_events 需结合审计区分真正无事件与主体/契约缺口。本数据仍是单日测试版本。
'''
    (DAY/'README.md').write_text(readme,encoding='utf-8')
    after=[p for p in DAY.rglob('*') if p.is_file()]
    print(json.dumps({'before_files':len(files),'after_files':len(after),'before_MiB':round(original_size/2**20,2),'after_MiB':round(sum(p.stat().st_size for p in after)/2**20,2),'main_unchanged':True,'bundle_reconstruction_equal':True},ensure_ascii=False))

if __name__=='__main__':main()
