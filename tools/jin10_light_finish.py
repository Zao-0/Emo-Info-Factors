"""Finalize the indexed light-edit delivery after complete source accounting."""
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'data/structured_events/jin10/light_20261019'
OUT = WORK / 'delivery'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    manifest = read(OUT / 'manifest.json')
    assert manifest['status'] == 'complete' and manifest['pending_sources'] == 0
    assert manifest['record_schema_validation'] == 'passed'
    instances, record_ids = set(), set()
    decisions, bases, coverage = Counter(), Counter(), Counter()
    files, event_count = [], 0
    for window in manifest['windows']:
        day = window['delivery_window']
        path = OUT / f'structured_event_{day}_v2.json'
        records = read(path)
        ledger = read(OUT / 'support' / f'source_dispositions_{day}.json')
        assert len(records) == window['main_sources']
        assert len(ledger) == window['saved_sources']
        for row in ledger:
            key = row['source_instance_key']
            assert key not in instances and row['decision'] != 'pending'
            instances.add(key)
            decisions[row['decision']] += 1
            bases[row.get('review_basis', 'unspecified')] += 1
            reference = row['support_reference']
            assert (ROOT / reference).exists(), reference
        for record in records:
            assert record['record_id'] not in record_ids
            record_ids.add(record['record_id'])
            event_count += len(record['events'])
            coverage[str(record.get('extraction_status', record.get('coverage', 'see_record')))] += 1
        files.append({'file': path.name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                      'main_sources': len(records), 'source_events': sum(len(r['events']) for r in records)})
    assert len(instances) == manifest['saved_sources'] == manifest['accounted_sources']
    assert len(record_ids) == manifest['records_checked']
    assert event_count == manifest['source_event_total']
    for reference in manifest['dependency_locations']:
        assert (ROOT / reference).exists(), reference
    completed = datetime.now(timezone.utc).isoformat()
    audit = {'status': 'passed', 'completed_at': completed, 'saved_sources': len(instances),
             'pending_sources': 0, 'main_sources': len(record_ids), 'source_events': event_count,
             'source_decisions': dict(decisions), 'review_bases': dict(bases), 'files': files,
             'scope': 'Exact source accounting, duplicate IDs, schema checks and dependency-path existence; no new semantic certification.'}
    integrated_path = OUT / 'integrated_events/manifest.json'
    integrated = read(integrated_path) if integrated_path.exists() else None
    if integrated and integrated.get('delivery_input_status') == 'complete':
        assert integrated['delivery_pending_sources'] == 0
        assert integrated['summary']['source_events'] == event_count
        expected = {item['file']: item['sha256'] for item in files}
        assert {item['file']: item['sha256'] for item in integrated['inputs']} == expected
        audit['integrated_reading_view'] = integrated['summary']
    write(OUT / 'support' / 'completion_audit.json', audit)
    scope = read(WORK / 'run_scope.json')
    scope.update(status='complete', completed_at=completed, pending_sources=0,
                 canonical_delivery='data/structured_events/jin10/light_20261019/delivery',
                 completion_audit='data/structured_events/jin10/light_20261019/delivery/support/completion_audit.json')
    write(WORK / 'run_scope.json', scope)
    text = f'''金十 Structured Events v2 — 原文忠实的轻量编辑

本目录是本轮统一交付入口。使用 structured_event_YYYYMMDD_v2.json；日期子目录和 batches 是工作分片，不是另一套 v1 交付。

按事项阅读时优先使用 integrated_events/event_documents_YYYYMMDD_v2.json。它将已有确认关联的多条快讯整理为一篇事件稿，保留每条来源、状态和数值差异；未确认的关联不自动合并。该合并阅读视图有独立view_schema，不冒充RC1原始来源文档。需要兼容原RC1流程时仍使用本目录的structured_event文件；两者是同一批事实的不同视图，不应叠加计数。

本地已保存来源 {len(instances):,} 条，全部已有处理记录，待处理 0 条；主 JSON {len(record_ids):,} 条来源记录、{event_count:,} 条 source event。来源记录可包含多个事件；同一事项在多条快讯中的表述保留出处，通过已确认的 action/cluster 关联，不应把 source event 数当作独立经济事件数。

最新保存原文截至北京时间 2026-10-19 09:34:35。没有联网补抓、外部事实补充或缺失数据填充。未保存 20261005 输入文件；这不代表当天无新闻。日文件沿用北京时间前一日12:00至当日12:00窗口，20261019只覆盖已保存内容，不表示当天全量采集完成。由于窗口跨日，交付文件日期与原始文件日期可以不同。

已经完成的历史版本按来源ID、发布时间和内容哈希复用；本轮没有重新语义审查全部历史记录。新处理部分采用轻量原文阅读，保留引述归属、计划和条件，不推演额外市场影响。01C已记录本轮覆盖口径。

support/source_dispositions_YYYYMMDD.json列出每个来源的处理和出处。retain为已提取，exclude为本轮排除，hold为原文保留但现有类型/实体契约或保存文本不足以表达，prior_sidecar为复用历史侧表。hold及prior_sidecar不等于no_events，也不应解释为所有信息均已进入主JSON。候选原文和原因可沿held_reference/support_reference查阅。

这是工作区内的索引交付：主JSON为独立可读数据，完整实体、原文、action/cluster和历史侧表依赖仍位于manifest.json列出的目录或旧发布包中。单独复制本目录不构成完整依赖包。原始数据和旧发布均保留。

校验范围：来源覆盖、内容哈希、重复记录、主JSON结构、批次闭合依赖及支持文件存在性。它不等于独立人工准确率认证。汇总与文件哈希见support/completion_audit.json。
'''
    (OUT / 'README.txt').write_text(text, encoding='utf-8')
    print(json.dumps({k: audit[k] for k in ['status', 'saved_sources', 'pending_sources', 'main_sources', 'source_events', 'source_decisions', 'review_bases']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
