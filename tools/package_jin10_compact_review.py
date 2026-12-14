"""Package the validated compact view, without duplicating frozen RC1 archives."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data/structured_events/jin10/revised_20261020"
OUT = WORK / "delivery"
TARGET = workspace_path('releases/jin10_structured_events_revised_20261020.zip', root=ROOT)

VERIFY = r'''"""Run inside the extracted package with Python standard library only."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent
manifest = json.loads((root / "PACKAGE_MANIFEST.json").read_text(encoding="utf-8"))
expected = set(manifest["files"]) | {"PACKAGE_MANIFEST.json"}
actual = {p.relative_to(root).as_posix() for p in root.rglob("*")
          if p.is_file() and "__pycache__" not in p.parts}
assert expected == actual, {"missing": sorted(expected - actual), "extra": sorted(actual - expected)}
for name, pin in manifest["files"].items():
    blob = (root / name).read_bytes()
    assert len(blob) == pin["bytes"], name
    assert hashlib.sha256(blob).hexdigest() == pin["sha256"], name
    if name.endswith(".json"):
        json.loads(blob)
    elif name.endswith(".jsonl"):
        for line in blob.splitlines():
            json.loads(line)
print(json.dumps({"status": "passed", "files_verified": len(manifest["files"]),
                  "scope": "package integrity and JSON parsing, not semantic certification"}))
'''

README = """2026-10-20 金十定向修订 — 轻量审查包

请先读 delivery/README.txt，再按 delivery/FORMAT.txt 读取 events 和候选入口。
delivery/manifest.json 与 delivery/audit/validation.json 记录本轮范围和检查。
review/审查报告20261020.md 是本次修订依据；patches/ 是三项定向补丁。
standards/01C_EVENT_EXTRACTOR.md 包含本轮补充口径。

本包包含全部 26,041 条保存的来源文本和修订后的消费视图，
不重复放入冻结 RC1、旧版本依赖包或工作分片。
原 RC1 归档仍在 workspace 的 light_20261019/delivery，
先前 jin10_structured_events_web_review_20261020.zip 也保持不变。
本包足以审阅本次消费视图与原文，但不是完整 RC1 依赖闭包包。
tools/ 中的组装/修订/验证工具用于追溯；重新组装需要原工作区的基准数据和依赖。
包内独立完整性检查：解压后运行 python verify_package.py。
它检查文件清单、字节数、SHA-256 和 JSON 可解析性，不认证全量语义。

不要将本包的事件稿与旧版本逐来源 events 叠加当独立训练样本。
未解决候选和 legacy_unreviewed 必须纳入消费决策。
"""


def main():
    state = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    assert state["status"] == "validated"
    assert not TARGET.exists(), f"Refusing to overwrite existing review archive: {TARGET}"
    payloads = {}
    for folder, prefix in [(OUT, "delivery"), (WORK / "patches", "patches")]:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                payloads[f"{prefix}/{path.relative_to(folder).as_posix()}"] = path.read_bytes()
    for relative, name in [
        ("Web_GPT_REVIEW/审查报告20261020.md", "review/审查报告20261020.md"),
        ("FinLM_00-07_prompts_RC1_aligned/01C_EVENT_EXTRACTOR.md", "standards/01C_EVENT_EXTRACTOR.md"),
    ]:
        payloads[name] = workspace_path(relative, root=ROOT).read_bytes()
    for name in ["jin10_compact_revision.py", "validate_jin10_compact_revision.py",
                 "build_jin10_numeric_patch_20261020.py", "jin10_legacy_axes_patch_20261020.py",
                 "package_jin10_compact_review.py"]:
        payloads["tools/" + name] = (ROOT / "tools" / name).read_bytes()
    payloads["README.txt"] = README.encode("utf-8")
    payloads["verify_package.py"] = VERIFY.encode("utf-8")
    inventory = {
        name: {"bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        for name, blob in sorted(payloads.items())
    }
    package = {
        "revision": "2026-10-20", "purpose": "compact_view_source_review",
        "full_rc1_dependency_bundle": False, "file_count_without_manifest": len(inventory),
        "files": inventory,
    }
    payloads["PACKAGE_MANIFEST.json"] = (json.dumps(package, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(TARGET, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, blob in payloads.items():
            archive.writestr(name, blob)
    with zipfile.ZipFile(TARGET) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == set(payloads)
        for name, pin in inventory.items():
            blob = archive.read(name)
            assert len(blob) == pin["bytes"]
            assert hashlib.sha256(blob).hexdigest() == pin["sha256"]
    fingerprint = hashlib.sha256(TARGET.read_bytes()).hexdigest()
    TARGET.with_suffix(".zip.sha256").write_text(f"{fingerprint}  {TARGET.name}\n", encoding="ascii")
    print(json.dumps({"path": str(TARGET), "bytes": TARGET.stat().st_size,
                      "files": len(payloads), "uncompressed_bytes": sum(map(len, payloads.values())),
                      "sha256": fingerprint, "zip_crc_and_manifest_hashes": "passed"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
