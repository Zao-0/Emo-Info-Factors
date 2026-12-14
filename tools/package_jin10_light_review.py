"""Package the current source-bound delivery and its portable review dependencies."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from datetime import datetime
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data/structured_events/jin10/light_20261019"
DELIVERY = WORK / "delivery"
OUT = workspace_path('releases/jin10_structured_events_web_review_20261020.zip', root=ROOT)


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def key(row):
    return row["record_id"] + "|" + datetime.fromisoformat(
        row["published_at_utc"].replace("Z", "+00:00")).isoformat()


VERIFY = '''"""Verify the ZIP directly: python verify_package.py path/to/package.zip"""
import hashlib,json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert len(z.namelist()) == len(set(z.namelist())), "Duplicate ZIP paths"
    m=json.loads(z.read("package_manifest.json"))
    assert set(z.namelist()) == set(m["files"]) | {"package_manifest.json"}
    for name,pin in m["files"].items():
        data=z.read(name)
        assert len(data)==pin["bytes"] and hashlib.sha256(data).hexdigest()==pin["sha256"],name
    base=m["current_delivery"]
    d=json.loads(z.read(base+"/manifest.json"))
    i=json.loads(z.read(base+"/integrated_events/manifest.json"))
    assert d["status"]=="complete" and d["pending_sources"]==0
    assert d["saved_sources"]==m["saved_sources"]==26041
    assert i["summary"]["source_events"]==d["source_event_total"]
    for pin in i["inputs"]:
        assert hashlib.sha256(z.read(base+"/"+pin["file"])).hexdigest()==pin["sha256"]
print("PASS: ZIP CRC, all file hashes, current delivery counts and integrated-view input pins.")
'''


def main():
    assert not OUT.exists(), "Never overwrite an existing review snapshot"
    manifest = read(DELIVERY / "manifest.json")
    integrated = read(DELIVERY / "integrated_events/manifest.json")
    assert manifest["status"] == "complete" and manifest["pending_sources"] == 0
    assert integrated["delivery_input_status"] == "complete"
    files = {}

    def include(p):
        assert p.is_file(), str(p)
        name = "workspace/" + p.relative_to(ROOT).as_posix()
        files[name] = p

    def tree(folder):
        for p in sorted(folder.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc", ".tmp"}:
                include(p)

    tree(DELIVERY)
    for name in ["run_scope.json", "legacy_reuse_manifest.json"]:
        include(WORK / name)
    ledgers = [r for p in sorted((DELIVERY / "support").glob("source_dispositions_*.json"))
               for r in read(p)]
    expected = {r["source_instance_key"]: r["content_hash"] for r in ledgers}
    assert len(expected) == len(ledgers) == manifest["saved_sources"]
    for row in ledgers:
        ref = ROOT / row["support_reference"]
        if ref.is_file():
            include(ref)
        if row.get("held_reference"):
            include(ROOT / row["held_reference"])

    archives = []
    for location in manifest["dependency_locations"]:
        p = workspace_path(location, root=ROOT)
        if p.suffix == ".zip":
            archives.append(p)
        else:
            tree(p)
    for folder in ["schemas", "registries", "ontology/v1/schemas", "schema_validation"]:
        tree(workspace_path(folder, root=ROOT))
    include(ROOT / 'workspace_paths.py')
    include(workspace_path('FinLM_00-07_prompts_RC1_aligned/01C_EVENT_EXTRACTOR.md', root=ROOT))
    for name in ["jin10_light_batch.py", "jin10_light_export.py", "jin10_light_finish.py",
                 "jin10_light_integrate.py", "jin10_review_core.py", "cls_event_batch.py",
                 "package_jin10_light_review.py"]:
        include(ROOT / "tools" / name)
    include(ROOT / "tests/test_jin10_light_integrate.py")

    # Freeze only the source instances used by this completed delivery, even if
    # the original file has subsequently gained additional news.
    frozen_raw, raw_seen = {}, set()
    for spec in read(WORK / "run_scope.json")["source_files"]:
        p = ROOT / spec["path"]
        selected = []
        for r in read(p):
            k = key(r)
            if k in expected and r["content_hash"]["value"] == expected[k]:
                assert k not in raw_seen, k
                raw_seen.add(k)
                selected.append(r)
        if selected:
            frozen_raw["workspace/" + p.relative_to(ROOT).as_posix()] = encode(selected)
    assert raw_seen == set(expected), "A source revision no longer matches the frozen delivery"

    prefix = "workspace/" + DELIVERY.relative_to(ROOT).as_posix()
    instructions = f"""金十 Structured Events 网页端审查包（2026-10-20打包）

请先阅读本文件。当前正式结果只有一套，入口：
{prefix}/
1. integrated_events/event_documents_YYYYMMDD_v2.json：按已确认action关联整合的事件稿，建议优先阅读。
2. structured_event_YYYYMMDD_v2.json：兼容RC1的逐来源结果，用于追溯；与合并视图不要叠加计数。
3. support/source_dispositions_YYYYMMDD.json：每条来源的保留、排除、暂挂和历史侧表索引。
4. support/completion_audit.json、manifest.json：覆盖数与校验结果。

范围：26,041条已保存来源，截至北京时间2026-10-19 09:34:35；待处理0。
主记录20,835条，source events 31,066条，整合文稿30,429篇，其中392组是多来源合并。
“全部已处理”包括exclude、hold和历史侧表，不代表全部来源都进入主事件JSON。
未保存20261005输入文件；没有补抓数据。按北京时间前一日12点至当日12点归档，最新窗口并非整日采集完成。

本包内的workspace保留项目相对路径。路径中的反斜杠可按斜杠理解。
原文仅冻结本次交付所使用的来源实例，逐条ID、发布时间与内容哈希已核对。
批次与历史修订目录仅是审查依赖，不是另一套当前版本，不要把其中事件再次计入当前总数。
旧ZIP已按需要展开到archive_members/，不要求再解压嵌套ZIP。
遇到origin_zip、main_entry或input_entry，按照package_manifest.json的archive_expansions查找对应展开成员；
该映射替代本地旧ZIP路径。历史包中未被当前交付依赖的日期未复制。
新批次支持材料、历史侧表、实体/action/cluster与公开原文均保留，因而不依赖原电脑文件。

审查口径：以原文为唯一事实依据，不要求补写新闻未提及的背景、数值、原因或市场影响。
完整短讯可以complete；类型契约缺口与无信息分开。观点、计划、否认与已发生事实必须区分。
连续快讯应联合检查；同一事项的互补信息可整合，不应因相邻或同主体就强行合并不同事项。
合并稿保留来源和差异，按所用来源最晚时间归档；不是历史时点回放数据。
已完成历史提取直接复用，本轮没有重审全部历史来源。
详细标准：workspace/docs/prompts/01C_EVENT_EXTRACTOR.md；旧轮次规范不扩大当前执行范围。

建议网页端检查：事实忠实性、主体与引述归属、数值与单位、计划/已发生区别、
no_events误排、hold是否可在现有类型内表达，以及连续快讯合并/未合并的合理性。
请给出可定位的source/event/action ID、原文证据、问题说明与最小修正建议。
结构校验不等于语义准确率保证；不要把旧侧表中的pending标签直接当成本次全局仍未处理。

package_manifest.json列出全部文件SHA256和原始位置。verify_package.py可对ZIP直接验包。
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pins, expansions = {}, []
    with zipfile.ZipFile(OUT, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        def add(name, data, origin=None):
            assert name not in pins and not name.startswith("/") and ".." not in Path(name).parts
            z.writestr(name, data)
            pins[name] = {"bytes": len(data), "sha256": sha(data)}
            if origin:
                pins[name]["origin"] = origin

        add("START_HERE_审查说明.txt", instructions.encode("utf-8"))
        add("verify_package.py", VERIFY.encode("utf-8"))
        for n, p in sorted(files.items()):
            add(n, p.read_bytes(), p.relative_to(ROOT).as_posix())
        for n, b in sorted(frozen_raw.items()):
            add(n, b, "Selected exact source instances; preserved individual content hashes")
        print(f"Copied {len(files)} dependency/current files and {len(frozen_raw)} frozen source files", flush=True)
        for archive in archives:
            logical = archive.relative_to(ROOT).as_posix()
            roots = set()
            for row in ledgers:
                if row.get("origin_zip") == logical:
                    for field in ["main_entry", "input_entry"]:
                        if row.get(field):
                            roots.add("/".join(row[field].split("/")[:2]) + "/")
            assert roots
            target_prefix = "archive_members/" + logical.removesuffix(".zip")
            members = []
            with zipfile.ZipFile(archive) as legacy:
                for n in sorted(legacy.namelist()):
                    if n.endswith("/") or not (any(n.startswith(r) for r in roots) or n.startswith("contracts/")):
                        continue
                    add(target_prefix + "/" + n, legacy.read(n), logical + "#" + n)
                    members.append(n)
            expansions.append({"logical_archive": logical, "original_archive_sha256": sha(archive.read_bytes()),
                               "expanded_prefix": target_prefix, "included_members": members,
                               "selection": "Needed legacy days plus frozen contracts; no nested ZIP"})
        package = {"package_kind": "self_contained_web_review_snapshot",
                   "snapshot_label": "20261020", "current_delivery": prefix,
                   "saved_sources": len(expected), "latest_source_bjt": "2026-10-19 09:34:35",
                   "source_events": manifest["source_event_total"],
                   "integrated_documents": integrated["summary"]["integrated_documents"],
                   "archive_expansions": expansions, "files": pins}
        z.writestr("package_manifest.json", encode(package))
    # CRC is checked by ZipFile.read; also verify every SHA and integrated input pin.
    with zipfile.ZipFile(OUT) as z:
        assert len(z.namelist()) == len(set(z.namelist())) == len(pins) + 1
        for name, pin in pins.items():
            b = z.read(name)
            assert len(b) == pin["bytes"] and sha(b) == pin["sha256"], name
        for pin in integrated["inputs"]:
            assert sha(z.read(prefix + "/" + pin["file"])) == pin["sha256"]
        for row in ledgers:
            ref = "workspace/" + row["support_reference"].replace("\\", "/")
            assert ref in pins or any(n.startswith(ref + "/") for n in pins), ref
    checksum = sha(OUT.read_bytes())
    OUT.with_suffix(".sha256").write_text(checksum + "  " + OUT.name + "\n", encoding="ascii")
    print(json.dumps({"status": "verified", "zip": str(OUT), "files": len(pins) + 1,
                      "compressed_bytes": OUT.stat().st_size, "sha256": checksum}, ensure_ascii=False))


if __name__ == "__main__":
    main()
