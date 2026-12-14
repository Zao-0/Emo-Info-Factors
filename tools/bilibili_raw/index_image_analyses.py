"""Merge existing direct-analysis references; never reads credentials/network."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .collector import now, write_json


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_index(root, run_id, source_indices):
    root = Path(root).resolve()
    run = root / "runs" / run_id
    manifest = read(run / "capture_manifest.json")
    expected = {}
    for entry in manifest["records"]:
        for images in [entry.get("images", []), entry.get("full_body", {}).get("images", [])]:
            for number, image in enumerate(images, 1):
                position = image.get("position", number)
                key = (entry["id"], position)
                if key in expected and expected[key]["image_sha256"] != image["image_sha256"]:
                    raise ValueError(f"conflicting active images at {key}")
                expected.setdefault(key, image)
    selected = {}
    for source_path in source_indices:
        source = read(source_path)
        for row in source.get("items", source.get("records", [])):
            if row.get("uid") and str(row["uid"]) != manifest["author_uid"]:
                continue
            analysis_path = Path(row["analysis_path"])
            if not analysis_path.is_absolute():
                analysis_path = root / analysis_path
            analysis_path = analysis_path.resolve()
            if not analysis_path.is_relative_to(root):
                raise ValueError("analysis path leaves author root")
            record = read(analysis_path)
            image = record["image_ref"]
            observed = read(root / image["record_path"])
            key = (record["content_id"], observed["position"])
            if key not in expected:
                continue
            wanted = expected[key]
            for field in ("image_sha256", "image_path", "record_path"):
                if image[field] != wanted[field]:
                    raise ValueError(f"analysis refers to a different active image observation: {key} {field}")
            normalized = {"dynamic_id": key[0], "position": key[1], "analysis_path": analysis_path.relative_to(root).as_posix()}
            if key in selected and selected[key] != normalized:
                raise ValueError(f"multiple active analyses need a review decision: {key}")
            selected[key] = normalized
    missing = sorted(set(expected) - set(selected))
    if missing:
        raise ValueError(f"active images have no analysis: {missing}")
    index = {"schema_version": "finml.bilibili_image_analysis_index/0.1.0", "run_id": run_id,
             "created_at": now(), "source_indices": [str(Path(p).resolve()) for p in source_indices],
             "counting_policy": "one association per dynamic ID and source image position; identical pixels across different associations are retained",
             "image_associations": len(selected), "unique_image_sha256": len({x["image_sha256"] for x in expected.values()}),
             "items": [selected[key] for key in expected]}
    write_json(run / "image_analysis_index.json", index)
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--source-index", action="append", default=[])
    args = parser.parse_args()
    result = build_index(args.root, args.run_id, args.source_index)
    print(json.dumps({"image_associations": result["image_associations"], "unique_image_sha256": result["unique_image_sha256"]}))


if __name__ == "__main__":
    main()
