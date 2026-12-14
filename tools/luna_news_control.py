"""Local Luna dispatch/status helper. Scheduling belongs to the Codex heartbeat.

Only the worker reads websites. This helper never fetches URLs or polls in a loop.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.luna-news'
CONFIG = ROOT / 'config/luna_news_round.json'
RESULT_SCHEMA = ROOT / 'config/luna_news_result.schema.json'


def now():
    return datetime.now(timezone.utc)


def stamp(value=None):
    return (value or now()).isoformat().replace('+00:00', 'Z')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, path)


def process_alive(pid):
    if not pid:
        return False
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def classify(meta, events, result, alive):
    # A running process, CLI success and completion of the assigned round differ.
    if meta.get('exit_code') is not None:
        if meta['exit_code'] != 0:
            return 'failed'
        if not any(e.get('type') == 'turn.completed' for e in events):
            return 'incomplete'
        outcome = result.get('outcome') if isinstance(result, dict) else None
        return outcome if outcome in ('completed', 'partial', 'blocked') else 'incomplete'
    if not alive:
        return 'interrupted'
    if any(e.get('type') == 'turn.failed' for e in events):
        return 'failed'
    progressed = any(e.get('type') in ('item.started', 'item.completed', 'turn.completed') for e in events)
    return 'running_with_observed_activity' if progressed else 'starting_or_unverified'


def snapshot(run_dir):
    meta = read(run_dir / 'run.json')
    events = []
    event_path = run_dir / 'events.jsonl'
    # Only inspect a bounded tail. A partially written final line is expected.
    if event_path.exists():
        with event_path.open('rb') as stream:
            stream.seek(max(0, event_path.stat().st_size - 262144))
            for line in stream.read().decode('utf-8', errors='replace').splitlines():
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        events.append(event)
                except json.JSONDecodeError:
                    pass
    result_path = run_dir / 'result.json'
    try:
        result = read(result_path) if result_path.exists() else None
    except (ValueError, OSError):
        result = None
    alive = process_alive(meta.get('worker_pid')) or process_alive(meta.get('runner_pid'))
    status = classify(meta, events, result, alive)
    last_activity = stamp(datetime.fromtimestamp(event_path.stat().st_mtime, timezone.utc)) if event_path.exists() else None
    return {
        'run_id': meta['run_id'], 'mode': meta['mode'], 'model': meta['model'],
        'reasoning_effort': meta['reasoning_effort'], 'status': status,
        'process_alive': alive, 'exit_code': meta.get('exit_code'),
        'started_at': meta['started_at'], 'first_check_at': meta['first_check_at'],
        'last_event_at': last_activity, 'last_event_type': events[-1].get('type') if events else None,
        'result': result, 'run_directory': str(run_dir),
        'note': 'Observed activity does not prove productive collection; compare checkpoints and logs at each scheduled check.',
    }


def start(mode, instruction_file):
    config = read(CONFIG)
    if config['model'] != 'gpt-5.6-luna' or config['reasoning_effort'] != 'medium':
        raise ValueError('This controller requires gpt-5.6-luna / medium.')
    codex = shutil.which('codex')
    if not codex:
        raise RuntimeError('codex executable not found on PATH')
    profile = Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))) / 'finml-luna.config.toml'
    if not profile.is_file():
        raise RuntimeError(f'Missing profile: {profile}')
    if mode == 'collect':
        if config.get('execution_backend') == 'native_subagent':
            raise ValueError('Production collection uses the native Luna subagent; follow LUNA_NEWS_SETUP.md. CLI browser preflight was blocked on this host.')
        for key in ('round_start', 'round_end', 'calendar_artifact', 'calendar_version'):
            if not config.get(key):
                raise ValueError(f'Collection requires config.{key}; configuration preflight is still available.')
        if config.get('phase') != 'collect' or instruction_file is None:
            raise ValueError('Collection requires phase=collect and a bounded instruction file.')
        start_day = datetime.strptime(config['round_start'], '%Y-%m-%d').date()
        end_day = datetime.strptime(config['round_end'], '%Y-%m-%d').date()
        if not (datetime.fromisoformat(config['historical_start']).date() <= start_day <= end_day <= datetime.fromisoformat(config['historical_end']).date()):
            raise ValueError('Round dates must be ordered and inside the frozen interval.')
        if not (ROOT / config['calendar_artifact']).is_file():
            raise ValueError('Calendar artifact does not exist.')
    STATE.mkdir(exist_ok=True)
    lock = STATE / 'dispatch.lock'
    with lock.open('x', encoding='utf-8') as handle:
        handle.write(str(os.getpid()))
    try:
        active_path = STATE / 'active.json'
        if active_path.exists():
            active = read(active_path)
            old = snapshot(Path(active['run_directory']))
            if old['process_alive']:
                raise RuntimeError('A Luna round is already running; inspect status instead of redispatching.')
        run_id = now().strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
        run_dir = STATE / 'runs' / run_id
        run_dir.mkdir(parents=True)
        prompt = (
            'You are the FinML Luna worker. Use gpt-5.6-luna with medium reasoning. '
            'Read config/luna_news_round.json and FinLM_00-07_prompts_RC1_aligned/01A_LUNA_WORKER.md, '
            'then follow the required local references. Do not spawn agents. '
            f'This assignment mode is {mode}. '
        )
        if mode == 'preflight':
            prompt += (
                'Perform only a bounded configuration preflight. Verify project file reads and browser capability. '
                'If a browser tool is available, initialize it following its own documentation and open only '
                'https://www.cls.cn/ to verify rendered-page access; do not search for or open/save news articles. '
                'Do not install software or change project files. Do not invoke another model. '
                'Report whether the configured Chinese-source scope, A-share calendar requirement, noon window, '
                'raw-schema preservation and browser pacing instructions are consistent. '
                'Missing collection dates/calendar data are expected at configuration stage; disclose them. '
                'If browser initialization fails, report blocked with the actual error and stop. '
                'Return the required structured result, in Chinese, and finish.'
            )
        if instruction_file:
            prompt += '\n\nBounded round instructions:\n' + Path(instruction_file).read_text(encoding='utf-8-sig')
        (run_dir / 'instruction.txt').write_text(prompt, encoding='utf-8')
        write(run_dir / 'config_snapshot.json', config)
        launched = now()
        meta = {
            'run_id': run_id, 'mode': mode, 'model': config['model'],
            'reasoning_effort': config['reasoning_effort'], 'started_at': stamp(launched),
            'first_check_at': stamp(launched + timedelta(seconds=120)),
            'check_interval_seconds': 3600, 'exit_code': None, 'runner_pid': None,
            'worker_pid': None, 'codex_executable': codex,
        }
        write(run_dir / 'run.json', meta)
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
        with (run_dir / 'runner.log').open('ab') as log:
            runner = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), '_run', str(run_dir)],
                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=flags, start_new_session=(os.name != 'nt'),
            )
        # Runner owns run.json after launch; avoid racing its status writes.
        write(active_path, {'run_id': run_id, 'run_directory': str(run_dir), 'runner_pid': runner.pid})
        return {'run_id': run_id, 'run_directory': str(run_dir), 'runner_pid': runner.pid,
                'first_check_at': meta['first_check_at'], 'monitor': 'Enable this task heartbeat for the first check after 120 seconds; then change its interval to 60 minutes.'}
    finally:
        lock.unlink(missing_ok=True)


def run_worker(run_dir):
    meta = read(run_dir / 'run.json')
    meta['runner_pid'] = os.getpid()
    write(run_dir / 'run.json', meta)
    args = [meta['codex_executable'], '-p', 'finml-luna', 'exec',
            '-m', 'gpt-5.6-luna', '-c', 'model_reasoning_effort="medium"',
            '--skip-git-repo-check', '-C', str(ROOT), '--json', '--color', 'never',
            '--output-schema', str(RESULT_SCHEMA), '-o', str(run_dir / 'result.json'), '-']
    try:
        with (run_dir / 'instruction.txt').open('rb') as prompt, (run_dir / 'events.jsonl').open('wb') as events, (run_dir / 'stderr.log').open('wb') as errors:
            worker = subprocess.Popen(args, cwd=str(ROOT), stdin=prompt, stdout=events, stderr=errors,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            meta['worker_pid'] = worker.pid
            write(run_dir / 'run.json', meta)
            meta['exit_code'] = worker.wait()
    except Exception as exc:
        meta['exit_code'] = -1
        meta['runner_error'] = str(exc)
    meta['ended_at'] = stamp()
    write(run_dir / 'run.json', meta)


def main():
    # Codex's Windows tool transport consumes UTF-8, independent of console codepage.
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    launch = sub.add_parser('start')
    launch.add_argument('--mode', choices=['preflight', 'collect'], default='preflight')
    launch.add_argument('--instruction-file', type=Path)
    inspect = sub.add_parser('status')
    inspect.add_argument('--run-directory', type=Path)
    worker = sub.add_parser('_run', help=argparse.SUPPRESS)
    worker.add_argument('run_directory', type=Path)
    args = parser.parse_args()
    if args.command == '_run':
        run_worker(args.run_directory)
        return
    if args.command == 'start':
        result = start(args.mode, args.instruction_file)
    else:
        run_dir = args.run_directory
        if run_dir is None:
            if not (STATE / 'active.json').exists():
                print(json.dumps({'status': 'not_started'}))
                return
            run_dir = Path(read(STATE / 'active.json')['run_directory'])
        result = snapshot(run_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'status': 'controller_error', 'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)
