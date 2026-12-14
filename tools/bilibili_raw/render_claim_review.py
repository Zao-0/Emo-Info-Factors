"""Check local source references and render completed Codex claim reviews."""
from __future__ import annotations

import argparse
from collections import Counter
import math
from pathlib import Path

from .video_notes import BVID, read_json, write_atomic


ROOT = Path(__file__).resolve().parents[2]
DECISIONS = {
    "keep": "保留",
    "keep_partial": "部分保留",
    "escalate": "待复核",
    "unresolved": "存疑",
}


def render(path: Path) -> tuple[str, Counter]:
    review = read_json(path)
    bvid = review["bvid"]
    if not BVID.fullmatch(bvid) or path.stem != bvid:
        raise ValueError(f"Review filename and BV identifier must match: {path}")
    sources = [(ROOT / item).resolve() for item in review["sources"]]
    for source in sources:
        if not source.is_file():
            raise FileNotFoundError(source)
    transcript = next((p for p in sources if p.name == "transcript.json"), None)
    if transcript is None:
        raise ValueError(f"{bvid}: missing transcript")
    if any(BVID.fullmatch(part) and part != bvid for source in sources for part in source.parts):
        raise ValueError(f"{bvid}: source references a different video")
    video_dir = next((p for p in transcript.parents if p.name == bvid), None)
    if video_dir is None:
        raise ValueError(f"{bvid}: transcript outside the video archive")
    transcript_data = read_json(transcript)
    if transcript_data.get("raw", {}).get("bvid", bvid) != bvid:
        raise ValueError(f"{bvid}: transcript identifier mismatch")
    records = sorted(video_dir.glob("content/*/record.json"))
    if not records or not transcript_data["segments"]:
        raise ValueError(f"{bvid}: missing video metadata or subtitle segments")
    metadata = [read_json(record)["metadata"] for record in records]
    duration = max(item["duration_seconds"] for item in metadata)

    claims = review["claims"]
    if not claims:
        raise ValueError(f"{bvid}: no review entries")
    counts = Counter()
    sections = {key: [] for key in ("观点与依据", "第三方观点", "背景与归属说明", "待复核和存疑项")}
    for i, claim in enumerate(claims, 1):
        for field in ("speaker", "target", "stance", "statement", "qwen", "deepseek", "reason"):
            if not isinstance(claim[field], str) or not claim[field].strip():
                raise ValueError(f"{bvid} #{i}: missing {field}")
        start, end = claim["start_s"], claim["end_s"]
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= duration):
            raise ValueError(f"{bvid} #{i}: invalid evidence interval {start}..{end}")
        decision = claim["decision"]
        counts[decision] += 1
        label = DECISIONS[decision]
        seconds = int(start)
        time_label = f"{seconds // 60:02d}:{seconds % 60:02d}"
        link = f"https://www.bilibili.com/video/{bvid}/?t={seconds}"
        line = (f"- [{time_label}]({link}) **{claim['target']}** · {claim['speaker']}。"
                f"{claim['statement']}")
        if decision != "keep":
            line += f" （{label}。{claim['reason']}）"
        section = {"context": "背景与归属说明", "third_party_claims": "第三方观点"}.get(
            claim.get("section"), "观点与依据")
        if decision in ("escalate", "unresolved"):
            section = "待复核和存疑项"
        sections[section].append((start, line))

    lines = [f"# {metadata[0]['author_nickname']} · {metadata[0]['title']}", "",
             f"核验模型 `{review['reviewer']}`（{review['reasoning_effort']}）。"
             f"共 {len(claims)} 条。[逐条对齐、判断理由与本地来源]({path.name})"]
    for title, rows in sections.items():
        if rows:
            lines += ["", f"## {title}", ""] + [line for _, line in sorted(rows)]
    if review["limitations"]:
        lines += ["", "## 来源与核验范围", ""] + [f"- {item}" for item in review["limitations"]]
    return "\n".join(lines) + "\n", counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviews", type=Path, nargs="+", help="Review JSON paths")
    parser.add_argument("--write", action="store_true", help="Save a separate BV*.review.md per input")
    args = parser.parse_args()
    for path in args.reviews:
        markdown, counts = render(path)
        if args.write:
            write_atomic(path.with_suffix(".review.md"), markdown.encode("utf-8"))
        print(path.stem, dict(counts))


if __name__ == "__main__":
    main()
