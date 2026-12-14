"""Package a bounded RC1 runtime snapshot without rewriting frozen contracts.

This is an explicit build command, never part of ordinary validation. It uses a
source allowlist and a unique output name; secrets, raw data, operational config,
and existing release metadata are not copied or overwritten.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import uuid
import zipfile

from workspace_paths import PROJECT_ROOT, CONTRACT_ROOT, workspace_path
from .validate import Ontology
from .build import VERSION
from schema_validation.validate import load_examples, validate_bundle, SchemaSuite, ContractError

CORE_TESTS = ('test_schema_contracts.py', 'test_ontology.py', 'test_rc1_finalization.py', 'test_workspace_paths.py')
AUTHORING_TOOLS = ('build_schema_assets.py', 'build_schema_examples.py', 'align_schema_examples.py', 'schema_rc1.py', '_workspace.py')


def payload_files(project=PROJECT_ROOT):
    """Explicitly permitted files; no recursive project/config/data inclusion."""
    project = Path(project)
    files = set()
    for package in ('ontology', 'schema_validation'):
        files.update((project / package).glob('*.py'))
    for folder in ('schemas', 'registries', 'examples', 'ontology/v1/schemas', 'ontology/v1/registries', 'ontology/v1/examples'):
        files.update(workspace_path(folder, root=project).rglob('*.json'))
    files.update(project / 'tests' / name for name in CORE_TESTS)
    files.update(project / 'tools' / name for name in AUTHORING_TOOLS)
    files.update(project / name for name in ('workspace_paths.py', 'requirements-schema.txt', 'config/default_experiment.json'))
    files.update(workspace_path(name, root=project) for name in ('FINALIZATION.md', 'SCHEMA_DESIGN_NOTES.md', 'releases/pre_rc1_contracts.zip'))
    missing = [str(p) for p in files if not p.is_file()]
    if missing:
        raise FileNotFoundError('Release source files missing: ' + ', '.join(missing))
    for path in files:
        if not path.resolve().is_relative_to(project.resolve()):
            raise ValueError('Release source is outside project')
        if path.name.casefold() == 'cnopendataapi.txt' or 'cnopendata' in path.parts:
            raise ValueError('Credential/runtime source is not allowed in RC1 package')
    return sorted(files)


def core_suite(project=PROJECT_ROOT):
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in CORE_TESTS:
        suite.addTests(loader.discover(str(Path(project) / 'tests'), pattern=name))
    return suite


def release():
    suite = SchemaSuite()
    records, calendars = load_examples()
    storage = validate_bundle(records, calendars, suite)
    fixtures = json.loads((CONTRACT_ROOT / 'examples/manifest.json').read_text(encoding='utf-8'))
    if not fixtures['invalid']:
        raise RuntimeError('Negative fixtures are required')
    for fixture in fixtures['invalid']:
        record = json.loads((CONTRACT_ROOT / 'examples' / fixture['path']).read_text(encoding='utf-8'))
        try:
            suite.validate(fixture['schema'], record)
            suite.semantic(fixture['schema'], record)
        except ContractError:
            continue
        raise RuntimeError('Invalid fixture accepted: ' + fixture['path'])
    result = unittest.TextTestRunner(verbosity=1).run(core_suite())
    if not result.wasSuccessful():
        raise SystemExit('Release blocked by core regression failures')
    ontology = Ontology()
    cases = [ontology.validate(json.loads(p.read_text(encoding='utf-8'))) for p in sorted((ontology.root / 'examples').glob('*.json'))]
    files = payload_files()
    payload = {p.relative_to(PROJECT_ROOT).as_posix(): p.read_bytes() for p in files}
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    release_id = 'FinLM_v' + VERSION + '-layout-' + timestamp + '-' + uuid.uuid4().hex[:8]
    directory = workspace_path('releases')
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / (release_id + '.zip')
    manifest = {
        'schema_version': VERSION, 'release_id': release_id,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'scope': 'RC1 schemas, registries, validators, synthetic fixtures and core tests only',
        'frozen_contracts_modified': False, 'source_layout': 'consolidated',
        'core_tests_passed': result.testsRun, 'storage': storage,
        'ontology_bundles': len(cases), 'negative_fixtures_rejected': len(fixtures['invalid']),
        'files': {name: hashlib.sha256(blob).hexdigest() for name, blob in sorted(payload.items())},
    }
    scratch = (directory / ('.validation-' + uuid.uuid4().hex)).resolve()
    if not scratch.is_relative_to(directory.resolve()):
        raise RuntimeError('Invalid release validation directory')
    scratch.mkdir()
    try:
        for name, blob in payload.items():
            path = (scratch / name).resolve()
            if not path.is_relative_to(scratch):
                raise RuntimeError('Unsafe release member')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
        checked = subprocess.run([sys.executable, '-m', 'schema_validation.validate'], cwd=scratch,
                                 capture_output=True, text=True, encoding='utf-8', errors='replace')
        if checked.returncode:
            raise RuntimeError('Standalone core validation failed:\n' + checked.stdout + checked.stderr)
    finally:
        if not scratch.is_relative_to(directory.resolve()) or not scratch.name.startswith('.validation-'):
            raise RuntimeError('Refusing unsafe scratch cleanup')
        shutil.rmtree(scratch)
    manifest['standalone_validation'] = 'passed'
    payload['release_manifest.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    payload['RELEASE.md'] = ('# RC1 runtime snapshot\n\n' + release_id + '\n\n'
                            'Core synthetic validation passed. Frozen contracts and historical release metadata were not rewritten.\n'
                            'No raw data, API credentials or operational collector settings are included.\n').encode('utf-8')
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as target:
        for name, blob in sorted(payload.items()):
            target.writestr(name, blob)
    with zipfile.ZipFile(archive) as target:
        if target.testzip() is not None:
            raise RuntimeError('Archive CRC check failed')
        for name, digest in manifest['files'].items():
            if hashlib.sha256(target.read(name)).hexdigest() != digest:
                raise RuntimeError('Archive hash mismatch: ' + name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with archive.with_suffix('.zip.sha256').open('x', encoding='ascii') as output:
        output.write(digest + '  ' + archive.name + '\n')
    print(json.dumps({'archive': str(archive), 'core_tests_passed': result.testsRun, 'standalone': 'passed', 'sha256': digest}, indent=2))


if __name__ == '__main__':
    release()
