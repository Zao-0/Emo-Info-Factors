"""Apply the approved reader-only portrait patch; never restart the service."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROJECT = Path(r'C:\works\BiliNote')
BACKEND = PROJECT / 'backend'
PYTHON = PROJECT / '.venv/Scripts/python.exe'

def now():
    return datetime.now(timezone.utc).astimezone().isoformat()

def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

preparation = json.loads((HERE / 'preparation.json').read_text(encoding='utf-8'))
source = Path(preparation['runtime_source_path'])
staged = HERE / 'staged/video_reader.py'
assert sha(source) == preparation['runtime_source_sha256'], 'Running source changed since reviewed preparation'
assert sha(staged) == preparation['staged_sha256'], 'Staged source changed since reviewed preparation'
assert sha(HERE / 'before/video_reader.py') == preparation['runtime_source_sha256']
assert not (HERE / 'application.json').exists(), 'Application already audited; do not reapply blindly'

protected_paths = sorted(path for path in (BACKEND / 'note_results').rglob('*') if path.is_file())
protected_paths.extend([BACKEND / 'config/downloader.json', BACKEND / 'config/transcriber.json', PROJECT / '.env'])
protected_paths.extend(path for path in [BACKEND / 'bili_note.db', BACKEND / 'vector_db/chroma.sqlite3'] if path.is_file())
protected_before = {str(path): sha(path) for path in protected_paths}
save(HERE / 'protected_before.json', {'recorded_at': now(), 'protected_files_before': protected_before})
record = {'status': 'applying', 'started_at': now(), 'source_files': [{
    'source_path': str(source), 'before_sha256': preparation['runtime_source_sha256'],
    'applied_sha256': preparation['staged_sha256']}],
    'protected_files_before': protected_before, 'protected_file_count': len(protected_before),
    'protected_files_unchanged': None, 'model_requests': 0, 'service_restarted': False,
    'scope': 'reader-only opted-in long portrait aspect preservation', 'tests': []}
save(HERE / 'application.json', record)

temporary = source.with_name(source.name + '.portrait.tmp')
assert not temporary.exists()
temporary.write_bytes(staged.read_bytes())
assert sha(temporary) == preparation['staged_sha256']
os.replace(temporary, source)
after = HERE / 'after/video_reader.py'
after.parent.mkdir(exist_ok=True)
after.write_bytes(source.read_bytes())

test_commands = [
    ('portrait_actual_source', [str(PYTHON), '-B', '-X', 'utf8', str(HERE / 'test_staged_portrait.py'), '--applied'], 5),
    ('long_reader_actual_source', [str(PYTHON), '-B', '-X', 'utf8', str(BACKEND / 'tests/test_video_reader_long.py')], 10),
    ('adjacent_dedupe_regression', [str(PYTHON), '-B', '-X', 'utf8', str(BACKEND / 'tests/test_video_reader_dedupe.py')], 1),
]
for name, command, count in test_commands:
    result = subprocess.run(command, cwd=BACKEND, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    log = HERE / (name + '.log')
    log.write_text(result.stdout + '\n' + result.stderr, encoding='utf-8')
    record['tests'].append({'name': name, 'command': command, 'test_count': count,
                            'exit_code': result.returncode, 'log': str(log)})

protected_after = {path: sha(path) for path in protected_before}
record['changed_protected_paths'] = [path for path, before in protected_before.items() if before != protected_after[path]]
record['protected_files_unchanged'] = not record['changed_protected_paths']
record['source_hashes_match'] = sha(source) == preparation['staged_sha256']
record['test_count'] = sum(test['test_count'] for test in record['tests'])
record['test_exit_code'] = 0 if all(test['exit_code'] == 0 for test in record['tests']) else 1
record['finished_at'] = now()
record['status'] = 'applied_tests_passed' if record['test_exit_code'] == 0 and record['protected_files_unchanged'] and record['source_hashes_match'] else 'applied_verification_failed'
save(HERE / 'protected_after_application.json', {'recorded_at': now(), 'protected_files_after': protected_after})
save(HERE / 'application.json', record)
print(json.dumps({'status': record['status'], 'tests': record['test_count'], 'test_exit_code': record['test_exit_code'],
                  'protected_files': len(protected_before), 'protected_files_unchanged': record['protected_files_unchanged'],
                  'applied_sha256': sha(source), 'service_restarted': False}))
raise SystemExit(0 if record['status'] == 'applied_tests_passed' else 1)
