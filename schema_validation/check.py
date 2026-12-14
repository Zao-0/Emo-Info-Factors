"""Release gate: positive fixtures, negative fixtures, cross-record and adversarial tests."""
from workspace_paths import workspace_path
import json
from pathlib import Path
import unittest
from .validate import ROOT, SchemaSuite, ContractError, load_examples, validate_bundle


def main():
    suite=SchemaSuite(); records, calendars=load_examples()
    report=validate_bundle(records,calendars,suite)
    manifest=json.loads((workspace_path('examples/manifest.json', root=ROOT)).read_text(encoding='utf-8'))
    for item in manifest['invalid']:
        record=json.loads((workspace_path('examples', root=ROOT)/item['path']).read_text(encoding='utf-8'))
        try:
            suite.validate(item['schema'],record);suite.semantic(item['schema'],record)
        except ContractError:continue
        raise ContractError('Invalid fixture unexpectedly accepted: '+item['path'])
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover(str(ROOT/'tests')))
    if not result.wasSuccessful():raise SystemExit(1)
    print(json.dumps({**report,'negative_fixtures_rejected':len(manifest['invalid']),'tests_passed':result.testsRun,'version':'1.0.0-rc1'},indent=2))


if __name__=='__main__':main()
