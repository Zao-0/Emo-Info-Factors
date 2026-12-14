import re
from typing import List, Tuple


def extract_screenshot_timestamps(markdown: str) -> List[Tuple[str, int]]:
    timestamp = r"(?:\d+:)?\d+:[0-5]\d"
    pattern = rf"(\*?Screenshot-(?:\[({timestamp})\]|({timestamp})(?![\d:])))"
    results: List[Tuple[str, int]] = []
    for match in re.finditer(pattern, markdown):
        label = match.group(2) or match.group(3)
        total_seconds = 0
        for part in label.split(':'):
            total_seconds = total_seconds * 60 + int(part)
        results.append((match.group(1), total_seconds))
    return results
