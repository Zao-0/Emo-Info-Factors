"""Offline reconstruction of saved BiliNote model input, never a wire capture."""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def reconstruct(notes_root, bilinote_root):
    notes_root, bilinote_root = Path(notes_root).resolve(), Path(bilinote_root).resolve()
    out = notes_root / "model_request_inspection"
    out.mkdir(parents=True, exist_ok=True)
    # No client is constructed, no API Key/Cookie is loaded, and summarize is never called.
    os.environ["NOTE_OUTPUT_DIR"] = str(out)
    sys.path.insert(0, str(bilinote_root / "backend"))
    from app.gpt.universal_gpt import UniversalGPT
    from app.gpt.request_chunker import RequestChunker

    evidence_root = notes_root / "supplement-3b461e9c06bf" / "visual_evidence"
    evidence = read(evidence_root / "evidence.json")
    images, references = [], []
    for item in evidence["direct_evidence"]["archived_grids"]:
        path = evidence_root / item["filename"]
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != item["sha256"]:
            raise ValueError("Archived visual evidence hash mismatch")
        images.append("data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii"))
        references.append({"path": str(path), "sha256": digest, "bytes": len(raw)})
    manifest = {"schema_version": "finml.bilinote_request_reconstruction/0.1.0",
                "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
                "classification": "offline_reconstruction_not_captured_request",
                "network_calls": 0, "credentials_loaded": False,
                "limitations": ["No historical outgoing HTTP body was recorded.",
                                "Temperature 0.7 is the code default; a provider-specific retry may omit it.",
                                "Initial-stage grid files were overwritten by the later task. Only its text is reconstructed; supplemental images are not substituted.",
                                "These are reconstructed SDK arguments, not a byte-identical HTTP body or provider receipt."],
                "stages": [], "source_hashes": []}
    for item in evidence["software_sources"]:
        path = Path(item["path"])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest["source_hashes"].append({"path": str(path), "sha256": digest,
                                           "matches_prior_audit": digest == item["sha256"]})
    for stage_name in ("initial", "supplement-3b461e9c06bf"):
        request = read(notes_root / stage_name / "request.json")
        result = read(notes_root / stage_name / "result.json")
        stage_out = out / stage_name
        stage_out.mkdir(exist_ok=True)
        gpt = UniversalGPT(client=None, model=request["model_name"])
        segments = gpt.ensure_segments_type(result["transcript"]["segments"])
        meta = result["audio_meta"]
        kwargs = {"title": meta["title"], "tags": meta.get("raw_info", {}).get("tags", []),
                  "_format": request.get("format"), "style": request.get("style"), "extras": request.get("extras")}
        text_message = gpt.create_messages(segments, video_img_urls=[], **kwargs)
        prompt = text_message[0]["content"]
        (stage_out / "prompt.txt").write_text(prompt, encoding="utf-8")
        stage_report = {"stage": stage_name, "task_id": request["task_id"], "model": request["model_name"],
                        "text_characters": len(prompt), "transcript_segments": len(segments),
                        "prompt_path": str(stage_out / "prompt.txt"), "image_count": None,
                        "historical_full_request_available": False}
        if stage_name == "initial":
            write(stage_out / "text_component_only.json", {"model": gpt.model, "messages": text_message,
                                                           "temperature": gpt.temperature})
            stage_report["image_status"] = "historical_images_not_available; text_component_only_is_not_the_original_full_request"
        else:
            chunker = RequestChunker(lambda segs, urls, **kw: gpt.create_messages(segs, video_img_urls=urls, **kw),
                                     evidence["offline_request_construction"]["max_request_bytes"], gpt._estimate_messages_bytes)
            chunks = chunker.chunk(segments, images, **kwargs)
            stage_report["image_count"] = len(images)
            stage_report["chunks"] = []
            for number, chunk in enumerate(chunks, 1):
                messages = gpt.create_messages(chunk.segments, video_img_urls=chunk.image_urls, **kwargs)
                payload = {"model": gpt.model, "messages": messages, "temperature": gpt.temperature}
                filename = f"chunk_{number:02d}.reconstructed.json"
                write(stage_out / filename, payload)
                preview = copy.deepcopy(payload)
                for content in preview["messages"][0]["content"]:
                    if content["type"] == "image_url":
                        source = references[images.index(content["image_url"]["url"])]
                        content["image_url"]["url"] = "[BASE64_REPLACED_WITH_LOCAL_REFERENCE] " + source["path"]
                write(stage_out / f"chunk_{number:02d}.readable.json", preview)
                stage_report["chunks"].append({"file": filename, "images": len(chunk.image_urls),
                                                "segments": len(chunk.segments),
                                                "message_bytes": gpt._estimate_messages_bytes(messages)})
            write(stage_out / "image_manifest.json", references)
        manifest["stages"].append(stage_report)
    write(out / "manifest.json", manifest)
    text = """# BiliNote模型请求内容查看

这是从本地存档与BiliNote当前源码离线重建的模型输入，不是过去请求的抓包记录。没有再次调用模型、读取API Key或更新模型设置。

## 可以直接查看的内容

- [初次解析完整文字提示词](initial/prompt.txt)
- [补充解析完整文字提示词](supplement-3b461e9c06bf/prompt.txt)
- [补充请求可读JSON：图片Base64换成本地路径](supplement-3b461e9c06bf/chunk_01.readable.json)
- [补充请求完整重建JSON：含63张拼图Base64](supplement-3b461e9c06bf/chunk_01.reconstructed.json)
- [图片路径与哈希](supplement-3b461e9c06bf/image_manifest.json)
- [重建方法、代码哈希与限制](manifest.json)

初稿与补充稿各有796段带时间戳的字幕/转写。补充请求由一个user消息组成，content数组中第一项是提示词文本，其后是63张image_url图片；没有单独system消息。默认调用参数为model、messages、temperature=0.7。若平台不支持该temperature，本地代码可能删除它后重试，因此不能把重建参数当成实际发送收据。

提示词包含通用笔记指令、视频标题、标签、全部时间戳转写、原片跳转要求、精简风格和备注。补充阶段再次发送视频材料并附具体问题，没有自动附带整份初稿；备注中引用了初稿的若干问题片段。

这条路径没有直接把原始MP4或音频送入笔记模型。图片是每6秒抽帧后拼成的2×2网格，每张网格带时间标记。API Key属于认证头，不在这里展示；B站Cookie用于本地下载/取字幕，不是生成提示词的一部分。

初稿当时的拼图被后续任务覆盖，故只重建初稿文字部分，未拿补充拼图冒充初稿。若要从下一次开始精确审计每次调用，需要在发送前保存request body，发送后保存request ID、usage、错误与重试记录；当前服务尚未启用该日志。
"""
    (out / "README.md").write_text(text, encoding="utf-8")
    print(json.dumps({"output": str(out), "network_calls": 0, "stages": manifest["stages"]}, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--notes-root", default="data/raw_kol/bilibili/322005137/videos/BV1Y7xi6oEYA/notes")
    p.add_argument("--bilinote-root", default=r"C:\works\BiliNote")
    args = p.parse_args()
    reconstruct(args.notes_root, args.bilinote_root)
