import difflib
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
SOURCE = Path(r'C:\works\BiliNote\backend\app\utils\video_reader.py')
TEST = Path(r'C:\works\BiliNote\backend\tests\test_video_reader_long.py')
before = ROOT / 'before/video_reader.py'
after = ROOT / 'after/video_reader.py'
shutil.copy2(SOURCE, after)
shutil.copy2(TEST, ROOT / 'after/test_video_reader_long.py')
patch = ''.join(difflib.unified_diff(
    before.read_text(encoding='utf-8').splitlines(keepends=True),
    after.read_text(encoding='utf-8').splitlines(keepends=True),
    fromfile='a/backend/app/utils/video_reader.py',
    tofile='b/backend/app/utils/video_reader.py'))
(ROOT / 'video-reader-long.patch').write_text(patch, encoding='utf-8')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
tests = [json.loads((ROOT / name).read_text(encoding='utf-8'))
         for name in ['long_reader_tests_final.json', 'dedupe_regression_test.json']]
assert all(test['exit_code'] == 0 for test in tests)
audit = {
    'status': 'applied_on_disk_pending_parent_backend_restart',
    'recorded_at': datetime.now(timezone.utc).astimezone().isoformat(),
    'runtime_file': str(SOURCE), 'before_sha256': sha(before), 'after_sha256': sha(after),
    'test_file': str(TEST), 'test_file_sha256': sha(TEST),
    'patch_path': str(ROOT / 'video-reader-long.patch'),
    'scope': ['whole-duration fixed-interval sampling without implicit 1000-frame truncation',
              'explicit insufficient frame cap and missing samples fail before model submission',
              'unbounded total-minute parsing and labels',
              'incomplete final grid retained with existing white padding',
              'optional grid_window_seconds prevents long gaps after deduplication from mixing distant windows',
              'grid_time_ranges and grid_manifest.json align exactly with returned image order'],
    'offline_test_results': {'new_regressions': 10, 'existing_adjacent_dedupe_regression': 1,
                             'passed': 11, 'failed': 0},
    'test_constraints': ['no model or cloud call', 'no media download',
                         'ffmpeg extraction mocked; real Pillow grid assembly and JSON manifest tested'],
    'service_restarted_by_this_agent': False,
    'protected_scope': ['Cookie and API settings untouched', 'transcriber config untouched',
                        'database untouched', 'existing transcript and note inputs untouched',
                        'universal_gpt.py and note.py owned by parent and not modified by this agent'],
}
(ROOT / 'application_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'status': audit['status'], 'before_sha256': sha(before),
                  'after_sha256': sha(after), 'passed': 11, 'audit': str(ROOT / 'application_audit.json')}))
