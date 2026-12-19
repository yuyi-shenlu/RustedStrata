"""Registry dependency-tamper and conservative statistical-gate checks (no game fixtures)."""
import json
import tempfile
import unittest
from pathlib import Path
from b09_common import ROOT, atomic, load
from c03_registry import register, validate
from c03_regression import wilson, compare


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'tmp', prefix='c03-check-')
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'main.py').write_text('import json\nprint(json.dumps({}))\n')
        (self.source / 'parameters.json').write_text('{"attackThreshold": 3}')

    def tearDown(self):
        for p in self.root.rglob('*'):
            if p.is_file():
                p.chmod(0o666)
        self.tmp.cleanup()

    def reg(self):
        return register('test-agent', 'v1', self.source, 'main.py', registry=self.root / 'registry')

    def test_full_bundle_and_runtime(self):
        d = validate(self.reg())
        self.assertIn('parameters.json', d['dependenciesSHA256'])
        self.assertGreater(len(d['runtime']['filesSHA256']), 10)

    def test_config_tamper_rejected(self):
        p = self.reg() / 'bundle/parameters.json'
        p.chmod(0o666)
        p.write_text('{"attackThreshold": 9}')
        with self.assertRaisesRegex(ValueError, 'frozen_bundle_changed'):
            validate(p.parents[1])

    def test_added_file_rejected(self):
        p = self.reg()
        (p / 'bundle/stale.py').write_text('print("stale")')
        with self.assertRaisesRegex(ValueError, 'frozen_bundle_changed'):
            validate(p)

    def test_missing_file_rejected(self):
        p = self.reg()
        target = p / 'bundle/parameters.json'
        target.chmod(0o666)
        target.unlink()
        with self.assertRaisesRegex(ValueError, 'frozen_bundle_changed'):
            validate(p)

    def test_manifest_tamper_rejected(self):
        p = self.reg()
        d = load(p / 'version.json')
        d['version'] = 'silent-replacement'
        atomic(p / 'version.json', d)
        with self.assertRaisesRegex(ValueError, 'version_manifest_changed'):
            validate(p)

    def test_duplicate_version_denied(self):
        self.reg()
        with self.assertRaises(FileExistsError):
            self.reg()

    def test_undeclared_dependency_denied(self):
        (self.source / 'main.py').write_text('import nonexistent_strategy_library\n')
        with self.assertRaisesRegex(ValueError, 'vendor_or_declare_import_dependencies'):
            self.reg()

    def test_small_sample_not_strong(self):
        self.assertLess(wilson(2, 2)[0], .5)
        self.assertIsNone(wilson(0, 0))
        self.assertLess(wilson(4, 6)[0], .5)

    def test_real_budget_games_not_draws_or_wins(self):
        result = compare(ROOT / 'experiments/c02-smoke-20261026-r1', 'reference-a')
        self.assertEqual(result['naturalGames'], 0)
        self.assertEqual(result['incompleteFraction'], 1)
        self.assertEqual(result['decision'], 'REJECT_PROMOTION_KEEP_BASELINE')


if __name__ == '__main__':
    unittest.main(verbosity=2)
