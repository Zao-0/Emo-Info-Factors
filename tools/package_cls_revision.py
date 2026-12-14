"""Package the reviewed five-day release with a runnable offline validator."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
import argparse,json,shutil,sys
from pathlib import Path
from revise_cls_five_day import ROOT,WORK,OUT,sha,load,save,EXCLUDED,REVISION

def copy_file(source,target):
    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)

def package():
    assert not (OUT/'manifest.json').exists(),'Do not overwrite a released manifest'
    assert (OUT/'audit/QA.json').exists()
    for name in ['cls_event_batch.py','cls_cross_batch_review.py','cls_revision_core.py','cls_information_review.py','cls_revision_units.py','cls_release_consumer.py']:
        copy_file(ROOT/'tools'/name,OUT/'tools/engine'/name)
    for source,target in [('rebuild_cls_revision.py','rebuild.py'),('cls_release_consumer.py','consume.py')]:copy_file(ROOT/'tools'/source,OUT/'tools'/target)
    for dirname,pattern in [('schema_validation','*.py'),('schemas','*.json'),('registries','*.json'),('ontology/v1/schemas','*.json')]:
        for path in workspace_path(dirname, root=ROOT).glob(pattern):copy_file(path,OUT/'tools'/dirname/path.name)
    copy_file(ROOT/'workspace_paths.py',OUT/'tools/workspace_paths.py')
    copy_file(ROOT/'tests/test_cls_revision_v2.py',OUT/'tools/tests/test_cls_revision_v2.py')
    copy_file(workspace_path('FinLM_00-07_prompts_RC1_aligned/01C_EVENT_EXTRACTOR.md', root=ROOT),OUT/'tools/reference/01C_EVENT_EXTRACTOR.md')
    copy_file(ROOT/'config/default_experiment.json',OUT/'tools/reference/default_experiment.json')
    copy_file(WORK/'REVIEW_PROTOCOL.md',OUT/'tools/reference/WORKER_PROTOCOL.md')
    (OUT/'tools/requirements.txt').write_text('jsonschema>=4.18,<5\nreferencing>=0.30,<1\ntzdata>=2025.1\n',encoding='utf8')
    qa=load(OUT/'audit/QA.json');n=qa['no_events_review'];after=qa['after_all_sources'];safe=qa['after_default_consumption']
    text=f'''# 财联社五日修订版 v2

仅含北京时间 2026-01-01 至 2026-01-05，共 1,980 个原始来源修订。原文和历史发布文件保持不变；2026-01-06 至 03-30 不在本次交付范围。

入口是 `data/structured_events_YYYYMMDD.json` 五个逐日文件。默认可用数据 {safe['sources']} 篇、{safe['events']} 个来源事件；一篇后来更新到 1 月 30 日的滚动正文移至 `audit/quarantine/`。全范围（含隔离）{after['events']} 个事件。事件数不是独立经济冲击数，也不是准确率指标。

原 334 条 no_events 全文复核：{n['retained']} 篇恢复提取，{n['excluded']} 篇仍排除。保留实际/预期/前值、微小市场测量、具名公开沟通、宣传中的真实事实。排除不代表 gold negative，损坏/占位内容单独标注。具体变化见 `audit/change_log.jsonl` 和 `audit/manual_reviews.jsonl`。

`support/information_review.jsonl` 单独记录沟通功能、归因、原文证据和增量依据，并区分本轮全文复核与旧候选的保守投影。后者不是新增全文人工/模型复核。缺少历史比较时为 context_missing；不得把本地首次出现当作全球首次披露。下游重要性选择独立于事实提取，没有生成主观重要性分数或收益概率。

单位使用冻结 RC1 已注册维度修复 {qa['unit_normalizations']} 个测量。原 208 篇单位缺口见 `audit/unit_gap_review.jsonl`，新增缺口见 `audit/quality_gaps.json`；原始单位、倍数、actual/prior/consensus、范围与近似在候选和审计中保留。`audit/unit_registry_proposal.*` 仅是待版本化合同变更的提案，未安装。近似/上下界不能按无条件精确数值使用，检查 `audit/unit_normalizations.jsonl` 的 qualifiers 和 eligible_as_exact_numeric_factor。

`support/raw_news/` 是可用来源；`support/entity.json`、`economic_action.json`、`event_cluster.json`、`event_episode.json` 提供引用闭包。每篇报道保留自身时间和证据；同一动作的多篇报道不是多次冲击。已有显式跨源关系重新校验绑定，未进行全量新关系发现。`support/source_index.jsonl` 覆盖包括隔离在内的全部 1,980 篇。全部纯数据候选在 `support/candidates.jsonl`；不需要执行历史逐批标注脚本。

## 消费和重建

使用 Python 3.10+，在本目录运行（Windows 可使用 `python`）：

```text
python -m pip install -r tools/requirements.txt
python tools/consume.py .
python tools/consume.py . --date 20260105 --cutoff 2026-01-05T12:00:00+08:00
python tools/rebuild.py .
python -m unittest discover -s tools/tests -p test_cls_revision_v2.py -v
```

消费入口强制验证 manifest、PIT 排除清单和数据哈希，发现隔离记录混入时拒绝读取。默认按原发布时间做 public_information_reconstruction，不认证当时正文不可变；`--mode operational_replay` 按真实生成可用时间筛选。未核实历史修订的来源不能据此宣称无前视偏差。日频 next_close 目标未修改。

重建使用固定 build_time、原文、最终候选和显式 episode 关系，与本版结果逐对象比较并运行闭包验证，不写入本发布目录。工具包包含所需共享代码、原样 schema/registry 和专项回归测试；不会混入旧 work、副本、未处理日期或 pycache。

## 质量边界

`audit/QA.json` 给出同源前后统计、具体复核范围和合同验证；`audit/test_receipt.json`、`rebuild_receipt.json`、`preservation_checks.json` 记录实际执行结果。开发期修正和测试不是独立 gold 语义认证；未改动的已保留候选并未全部重新阅读全文。分类兜底仍有真实词表缺口及未全文复审部分，不能将数量变化解释为分类准确率。
'''
    (OUT/'README.md').write_text(text,encoding='utf8')
    (OUT/'support/INFORMATION_REVIEW.md').write_text('''# information_review / 1.0.0

独立于冻结 RC1 的逐来源 JSONL。document_id/source_record_id/source_content_hash 固定原始修订；structured_record_id/event_ids 指向本版。communication_functions 可多选：fact_update（来源事实）、expectation_guidance（预期/指引）、reiteration（明确重申）、denial_clarification（否认/澄清）、promotion_positioning（宣传/定位）、ceremonial（礼仪）、historical_context（历史背景）、public_statement（细分功能未确立的公开表述）。标签不是信息新颖或投资重要性的评级。

attributions 的角色为 speaker/described_subject/publisher，mention 和 quote 均来自指定字段。未规范化人物保留 literal mention；event_reviews.attribution_mentions 沿用候选经济角色，不强行重命名为真实发言人。证据为原文精确引用。

incrementality.status=context_missing 表示缺少逐项验证的此前公共上下文，不等于无增量。prior_context 只有存在来源绑定且发布时间不晚于本篇时才可填写。same_action_prior_reports 是已复核同一动作的较早报道引用，不能据此抹去后文的新细节或认定全市场已知。

review_method 明确区分 current_revision_whole_source_model_review 与 conservative_projection_of_existing_reviewed_candidates_not_new_gold_review。后者只从旧候选 assertion/status/subtype/verb 作保守映射，不能声称已逐篇重新审核宣传意图。单一事件可沿用本次源级人工模型标签；多事件以候选分别判断，避免把整篇宣传标签泛化到每个原子事实。

source_completeness/source_content_gap 与 gate 分离。downstream_eligibility 中 pit_quarantined 强制隔离，historical_revision_verified=false 明示不可变历史正文未独立验证。event_reviews.new_independent_shock=not_established 不假装完成经济冲击去重。selection_status=unassessed 表示下游另择 all_extracted/reported_facts/communications profile；无概率或主观重要性分数。
''',encoding='utf8')

def finalize():
    assert not (OUT/'manifest.json').exists()
    for required in ['unit_registry_proposal.json','unit_registry_proposal.md','test_receipt.json','rebuild_receipt.json','preservation_checks.json']:
        assert (OUT/'audit'/required).exists(),required
    assert load(OUT/'audit/test_receipt.json')['status']=='passed'
    assert load(OUT/'audit/rebuild_receipt.json')['status']=='match'
    assert load(OUT/'audit/preservation_checks.json')['status']=='passed'
    for path,digest in load(WORK/'contract_hashes.json').items():assert sha(workspace_path(path, root=ROOT))==digest,'Frozen contract changed: '+path
    for path,digest in load(WORK/'baseline_manifest.json')['source_files'].items():assert sha(Path(path))==digest,'Baseline changed'
    forbidden=list(OUT.rglob('__pycache__'))+list(OUT.rglob('*.pyc'))
    assert not forbidden,'Run packaged Python with PYTHONDONTWRITEBYTECODE=1'
    files={p.relative_to(OUT).as_posix():sha(p) for p in sorted(OUT.rglob('*')) if p.is_file()}
    save(OUT/'manifest.json',dict(revision=REVISION,release_status='ready_for_review',scope=['20260101','20260105'],
        data_files=sorted(p.relative_to(OUT).as_posix() for p in (OUT/'data').glob('*.json')),
        pit_excluded_document_ids=sorted(EXCLUDED),files=files,default_mode='public_information_reconstruction',
        historical_revision_verification='not_certified',registry_changes_deployed=False))
    print(json.dumps({'release':str(OUT),'manifest_bound_files':len(files)},ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--finalize',action='store_true');a=p.parse_args();finalize() if a.finalize else package()
