"""Layout compatibility tests, without network calls or rebuilding contracts."""
import json
import ast
from pathlib import Path
import shutil
import os
import subprocess
import sys
import tempfile
import unittest

from workspace_paths import PROJECT_ROOT, CONTRACT_ROOT, resolve_contract_root, workspace_path
from schema_validation.validate import SchemaSuite, load_examples


class WorkspacePathsTests(unittest.TestCase):
    def test_moved_wrappers_read_existing_sibling_without_executing_collectors(self):
        scripts = PROJECT_ROOT / 'tools/scripts'
        if not scripts.is_dir():
            self.skipTest('Historical collector wrappers not included in bounded RC1 snapshot')
        for date in ('20261025', '20261026', '20261027'):
            path = scripts / ('build_jin10_' + date + '_am.py')
            tree = ast.parse(path.read_text(encoding='utf-8-sig'))
            reads = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                     and isinstance(n.func, ast.Attribute) and n.func.attr == 'read_text']
            self.assertEqual(len(reads), 1, path.name)
            target_expression = reads[0].func.value
            self.assertIsInstance(target_expression, ast.Call)
            self.assertEqual(target_expression.func.attr, 'with_name')
            self.assertEqual(target_expression.args[0].value, 'build_jin10_pm.py')
            # Only the pure Path expression is evaluated. No wrapper, exec,
            # file reader or collector code is imported or run.
            target = eval(compile(ast.Expression(target_expression), str(path), 'eval'),
                          {'__builtins__': {}, '_BootstrapPath': Path, '__file__': str(path)})
            self.assertEqual(target, scripts / 'build_jin10_pm.py')
            self.assertTrue(target.is_file())
            ast.parse(target.read_text(encoding='utf-8-sig'))

    def test_repository_and_contract_root_resolve_same_schema(self):
        repository = SchemaSuite(PROJECT_ROOT)
        explicit = SchemaSuite(CONTRACT_ROOT)
        self.assertEqual(repository.schemas, explicit.schemas)
        self.assertEqual(repository.root, CONTRACT_ROOT)
        self.assertEqual(workspace_path('schemas'), CONTRACT_ROOT / 'schemas')
        self.assertEqual(workspace_path('config/default_experiment.json'), PROJECT_ROOT / 'config/default_experiment.json')

    def test_old_unpacked_contract_is_not_redirected(self):
        with tempfile.TemporaryDirectory(prefix='finlm-old-contract-') as directory:
            root = Path(directory)
            for name in ('schemas', 'registries', 'ontology/v1/schemas', 'examples'):
                shutil.copytree(CONTRACT_ROOT / name, root / name)
            self.assertEqual(resolve_contract_root(root), root)
            self.assertEqual(workspace_path('schemas', root=root), root / 'schemas')
            suite = SchemaSuite(root)
            records, _ = load_examples(root)
            for name, record in records:
                suite.validate(name, record)

    def test_explicit_official_contract_keeps_its_versions(self):
        root = PROJECT_ROOT / 'contracts/1.0.0-rc1-official.2'
        if not root.is_dir():
            self.skipTest('Optional historical official-source contract not shipped in base snapshot')
        suite = SchemaSuite(root)
        self.assertEqual(suite.root, root)
        self.assertIn('1.0.0-rc1-official.2', suite.sources)
        self.assertNotEqual(suite.schemas['raw_news']['$id'], SchemaSuite().schemas['raw_news']['$id'])

    def test_moved_archives_and_docs_exist(self):
        for name in ('releases/pre_rc1_contracts.zip', 'FINALIZATION.md', 'SCHEMA_DESIGN_NOTES.md'):
            self.assertTrue(workspace_path(name).is_file(), name)
        with self.assertRaises(FileNotFoundError):
            resolve_contract_root(PROJECT_ROOT / 'nonexistent-contract')

    def test_release_allowlist_excludes_credentials_and_runtime(self):
        from ontology.release import payload_files
        files = {p.relative_to(PROJECT_ROOT).as_posix() for p in payload_files()}
        self.assertIn('workspace_paths.py', files)
        self.assertIn('contracts/rc1/schemas/raw_news.schema.json', files)
        self.assertNotIn('cnOpenDataAPI.txt', files)
        self.assertFalse(any(p.startswith('data/') or '/cnopendata/' in p for p in files))
        self.assertEqual({p for p in files if p.startswith('config/')}, {'config/default_experiment.json'})

    def test_allowlisted_payload_imports_without_source_checkout(self):
        from ontology.release import payload_files
        with tempfile.TemporaryDirectory(prefix='finlm-portable-layout-') as directory:
            target = Path(directory)
            for source in payload_files():
                destination = target / source.relative_to(PROJECT_ROOT)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
            script = ('from pathlib import Path; from schema_validation.validate import SchemaSuite; '
                      'from ontology.validate import Ontology; from workspace_paths import PROJECT_ROOT; '
                      'assert PROJECT_ROOT == Path.cwd(); assert len(SchemaSuite().schemas) == 16; '
                      'assert len(Ontology().schemas) > 0; print("portable_ok")')
            result = subprocess.run([sys.executable, '-c', script], cwd=target,
                                    env={**os.environ, 'PYTHONPATH': ''}, capture_output=True,
                                    text=True, encoding='utf-8', errors='replace')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), 'portable_ok')


if __name__ == '__main__':
    unittest.main()
