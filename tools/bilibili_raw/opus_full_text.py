"""Preserve ordinary authenticated Opus HTML and its full paragraph source.

The feed summary remains the primary original observation. This module adds a
separate source revision and exact paragraph/node structure; it does not rewrite
or infer text, and refuses to claim completeness behind a preview/paywall.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from .collector import ApiClient, SourceError, now, write_json
from .storage import RawKolStore


def parse_opus_html(html: bytes, cid: str, uid: str):
    document = html.decode("utf-8")
    marker = "__INITIAL_STATE__="
    if marker not in document:
        raise SourceError("opus_initial_state_missing")
    state, _ = json.JSONDecoder().raw_decode(document.split(marker, 1)[1])
    detail = state["detail"]
    if str(state.get("id")) != cid or str(detail.get("id_str")) != cid or str(detail["basic"].get("uid")) != uid:
        raise SourceError("opus_source_identity_mismatch")
    modules = detail["modules"]
    blocked = bool(state.get("isPreview")) or any(m.get("module_blocked") or m.get("module_paywall") for m in modules)
    paragraphs, pictures, unknown, text_paragraphs = [], [], [], []
    seen_urls = set()
    title = None
    def add_pictures(values):
        for picture in values:
            url = picture.get("url")
            if url and url not in seen_urls:
                seen_urls.add(url)
                pictures.append(picture)
    for module in modules:
        if module.get("module_title"):
            title = module["module_title"].get("text")
        top = module.get("module_top") or {}
        add_pictures(((top.get("display") or {}).get("album") or {}).get("pics") or [])
        paragraphs.extend((module.get("module_content") or {}).get("paragraphs") or [])
    if not paragraphs:
        raise SourceError("opus_content_paragraphs_missing")
    for index, paragraph in enumerate(paragraphs):
        if paragraph.get("text") is not None:
            words = []
            for node in paragraph["text"].get("nodes") or []:
                if node.get("type") == "TEXT_NODE_TYPE_WORD" and isinstance((node.get("word") or {}).get("words"), str):
                    words.append(node["word"]["words"])
                elif node.get("type") == "TEXT_NODE_TYPE_RICH" and isinstance((node.get("rich") or {}).get("text"), str):
                    words.append(node["rich"]["text"])
                else:
                    unknown.append({"paragraph": index, "node_type": node.get("type")})
            text_paragraphs.append("".join(words))
        elif paragraph.get("pic") is not None:
            add_pictures(paragraph["pic"].get("pics") or [])
        elif paragraph.get("line") is not None:
            # The separator is represented by an empty text paragraph; its exact
            # appearance is retained in both the HTML and paragraph JSON.
            text_paragraphs.append("")
        else:
            unknown.append({"paragraph": index, "para_type": paragraph.get("para_type")})
    completeness = "access_restricted" if blocked else ("partial" if unknown else "full_page_paragraphs_observed")
    return {"state": state, "detail": detail, "title": title, "paragraphs": paragraphs,
            "text": "\n".join(text_paragraphs), "pictures": pictures,
            "completeness": completeness, "unsupported_elements": unknown}


def fetch_page(api, cid):
    path = api.run_dir / "responses" / f"opus_{cid}.html"
    meta_path = path.with_suffix(".http.json")
    url = f"https://www.bilibili.com/opus/{cid}"
    if path.exists() and meta_path.exists():
        envelope = json.loads(meta_path.read_text(encoding="utf-8"))
        if envelope["url"] != url:
            raise SourceError("opus_cached_url_mismatch")
        content = path.read_bytes()
    else:
        response = api._session().get(url, timeout=30, allow_redirects=False)
        content = response.content
        envelope = {"url": url, "collected_at": now(), "http_status": response.status_code}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        write_json(meta_path, envelope)
    if envelope["http_status"] != 200:
        raise SourceError(f"opus_http_{envelope['http_status']}")
    return content, envelope


def supplement(api, store, entry):
    cid, uid = entry["id"], entry["metadata"]["author_uid"]
    content, envelope = fetch_page(api, cid)
    parsed = parse_opus_html(content, cid, uid)
    html_path = store.save_raw_bytes("dynamic", cid, content, extension=".html")
    metadata = copy.deepcopy(entry["metadata"])
    metadata.update(title=parsed["title"] or metadata["title"], source_type="opus_page_initial_state",
                    content_completeness=parsed["completeness"], source_has_more=None,
                    source_images=parsed["pictures"], original_summary_record=entry["content"]["record_path"],
                    source_html_path=html_path, source_html_sha256=hashlib.sha256(content).hexdigest(),
                    plain_text_projection="Literal word nodes and rich-node display text in paragraph order, joined by LF; original links, exact formatting and image placement remain in HTML and paragraph JSON",
                    unsupported_elements=parsed["unsupported_elements"])
    saved = store.save_content("dynamic", cid, metadata, parsed["detail"], parsed["text"], envelope["collected_at"])
    result = {"content": saved, "metadata": metadata, "http_source": envelope,
              "paragraph_count": len(parsed["paragraphs"]), "images": [], "issues": []}
    for position, picture in enumerate(parsed["pictures"], 1):
        try:
            image, observed = api.image(picture["url"])
            extension = Path(urlsplit(picture["url"]).path).suffix.lower()
            if extension not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}:
                raise SourceError("opus_image_extension_unknown")
            ref = store.save_image("dynamic", cid, picture["url"], image, observed, position, extension=extension, metadata=picture)
            result["images"].append({**ref, "position": position})
        except Exception as exc:
            result["issues"].append({"stage": "image", "position": position, "error_type": type(exc).__name__})
    return result


def enrich(root, run_id, cookie_config):
    root = Path(root).resolve()
    run = root / "runs" / run_id
    path = run / "capture_manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    store = RawKolStore(root)
    api = ApiClient(cookie_config, run, manifest["author_uid"])
    old_bytes = path.read_bytes()
    store._put(Path("runs") / run_id / "manifest_history" / (hashlib.sha256(old_bytes).hexdigest() + ".json"), old_bytes)
    for entry in manifest["records"]:
        if (entry.get("full_body", {}).get("metadata", {}).get("content_completeness") == "full_page_paragraphs_observed") or not entry["metadata"].get("source_has_more"):
            continue
        try:
            if entry.get("full_body"):
                entry.setdefault("full_body_history", []).append(entry["full_body"])
            entry["full_body"] = supplement(api, store, entry)
            if entry["full_body"]["metadata"]["content_completeness"] == "full_page_paragraphs_observed":
                entry["capture_issues"] = [x for x in entry.get("capture_issues", []) if x.get("stage") != "full_text"]
            entry["capture_state"] = "partial" if entry.get("capture_issues") or entry["full_body"]["issues"] else "complete"
            print(json.dumps({"id": entry["id"], "full_body": entry["full_body"]["metadata"]["content_completeness"],
                              "paragraphs": entry["full_body"]["paragraph_count"], "images": len(entry["full_body"]["images"]),
                              "unsupported": entry["full_body"]["metadata"]["unsupported_elements"]}, ensure_ascii=False), flush=True)
        except Exception as exc:
            entry.setdefault("capture_issues", []).append({"stage": "opus_full_body", "error_type": type(exc).__name__, "detail": str(exc)[:180]})
        write_json(path, manifest)
    manifest["full_body_enriched_at"] = now()
    manifest["counts"]["full_bodies"] = sum(bool(x.get("full_body")) for x in manifest["records"])
    manifest["counts"]["full_body_image_refs"] = sum(len(x.get("full_body", {}).get("images", [])) for x in manifest["records"])
    manifest["counts"]["unique_image_files"] = len({img["image_path"] for x in manifest["records"] for img in x.get("images", []) + x.get("full_body", {}).get("images", [])})
    write_json(path, manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--cookie-config", default=r"C:\works\BiliNote\backend\config\downloader.json")
    args = parser.parse_args()
    enrich(args.root, args.run_id, args.cookie_config)


if __name__ == "__main__":
    main()
