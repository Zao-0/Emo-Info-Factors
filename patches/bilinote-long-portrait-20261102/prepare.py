"""Prepare and test an optional patch without changing the running source."""
import difflib
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = Path(r'C:\works\BiliNote\backend\app\utils\video_reader.py')
EXPECTED = 'd07ded1de8f147fee3bb6ace854503e40d2bd4a211837c0b22674e084fc3dd0a'
original = SOURCE.read_bytes()
assert hashlib.sha256(original).hexdigest() == EXPECTED
before = ROOT / 'before/video_reader.py'
staged = ROOT / 'staged/video_reader.py'
before.parent.mkdir(exist_ok=True)
staged.parent.mkdir(exist_ok=True)
before.write_bytes(original)
code = original.decode('utf-8').replace('\r\n', '\n')

def replace(old, new):
    global code
    assert code.count(old) == 1, old
    code = code.replace(old, new)

replace('        self.unit_height = unit_height\n',
        '        self.unit_height = unit_height\n'
        '        self.requested_unit_size = (unit_width, unit_height)\n'
        '        self.source_video_size = None\n'
        '        self.preserve_aspect_ratio = False\n')
replace('            duration = float(ffmpeg.probe(self.video_path)["format"]["duration"])\n',
        '            probe = ffmpeg.probe(self.video_path)\n'
        '            duration = float(probe["format"]["duration"])\n'
        '            stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})\n'
        '            width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)\n'
        '            self.source_video_size = [width, height] if width and height else None\n'
        '            self.unit_width, self.unit_height = self.requested_unit_size\n'
        '            self.preserve_aspect_ratio = bool(self.grid_window_seconds and height > width > 0)\n'
        '            if self.preserve_aspect_ratio and self.unit_width > self.unit_height:\n'
        '                self.unit_width, self.unit_height = self.unit_height, self.unit_width\n')
replace('            img = Image.open(path).convert("RGB").resize((self.unit_width, self.unit_height), Image.Resampling.LANCZOS)\n',
        '            img = Image.open(path).convert("RGB")\n'
        '            if self.preserve_aspect_ratio:\n'
        '                scale = min(self.unit_width / img.width, self.unit_height / img.height)\n'
        '                size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))\n'
        '                fitted = img.resize(size, Image.Resampling.LANCZOS)\n'
        '                img = Image.new("RGB", (self.unit_width, self.unit_height), (0, 0, 0))\n'
        '                img.paste(fitted, ((self.unit_width - size[0]) // 2, (self.unit_height - size[1]) // 2))\n'
        '            else:\n'
        '                img = img.resize((self.unit_width, self.unit_height), Image.Resampling.LANCZOS)\n')
replace('                           "unit_size": [self.unit_width, self.unit_height],\n',
        '                           "unit_size": [self.unit_width, self.unit_height],\n'
        '                           "source_video_size": self.source_video_size,\n'
        '                           "aspect_ratio_preserved": self.preserve_aspect_ratio,\n')
staged.write_bytes((code.replace('\n', '\r\n') if b'\r\n' in original else code).encode('utf-8'))
(ROOT / 'long-portrait-preserve-aspect.patch').write_text(''.join(difflib.unified_diff(
    before.read_text(encoding='utf-8').splitlines(keepends=True),
    staged.read_text(encoding='utf-8').splitlines(keepends=True),
    fromfile='a/backend/app/utils/video_reader.py', tofile='b/backend/app/utils/video_reader.py')), encoding='utf-8')
assert SOURCE.read_bytes() == original
record = {'status': 'prepared_not_applied', 'prepared_at': datetime.now(timezone.utc).astimezone().isoformat(),
          'runtime_source_path': str(SOURCE), 'runtime_source_sha256': EXPECTED,
          'staged_sha256': hashlib.sha256(staged.read_bytes()).hexdigest(),
          'scope': 'only opted-in long videos whose probed video dimensions are portrait',
          'behavior': 'swap 960x540 cell to 540x960; fit source image uniformly and center with black bars; unfilled tail cells stay white',
          'pixel_count': {'old_cell': 518400, 'new_cell': 518400, 'two_by_two_grid': 2073600},
          'protected': ['running source unchanged', 'no backend restart', 'no model request', 'no shared grid access']}
(ROOT / 'preparation.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(record))
