"""Negative state guards complement six actual native attempts; these are not matches."""
import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from b09_common import ROOT, atomic, load, exclusive
from c02_experiment import create, verify, resume


class StateGuards(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'experiments', prefix='c02-state-test-')
        self.root = Path(self.temp.name)
        self.config = load(ROOT / 'configs/c02-batch.json')

    def tearDown(self):
        self.temp.cleanup()

    def create(self):
        p = self.root / 'input.json'
        atomic(p, self.config)
        folder = self.root / 'experiment'
        state = create(folder, p)
        return folder, state

    def test_parallel_rejected(self):
        self.config['budget']['maxConcurrentMatches'] = 2
        with self.assertRaisesRegex(ValueError, 'parallel_not_yet_validated'):
            self.create()

    def test_spec_mutation_rejected(self):
        folder, state = self.create()
        p = folder / 'specs/G001.json'
        spec = load(p)
        spec['assignment']['host']['slot'] = 1
        atomic(p, spec)
        with self.assertRaisesRegex(ValueError, 'experiment_spec_changed'):
            verify(folder, state, True)

    def test_half_attempt_preserved(self):
        folder, state = self.create()
        directory = ROOT / state['games'][0]['directory']
        directory.mkdir(parents=True)
        marker = directory / 'partial-original-data.txt'
        marker.write_text('preserve me')
        with self.assertRaisesRegex(RuntimeError, 'no_automatic_retry'):
            resume(folder)
        self.assertEqual(marker.read_text(), 'preserve me')
        self.assertEqual(load(folder / 'experiment.json')['phase'], 'INTERRUPTED_REQUIRES_REVIEW')

    def test_checkpoint_conflict_rejected(self):
        folder, state = self.create()
        state['phase'] = 'FAKE_COMPLETE'
        with self.assertRaisesRegex(ValueError, 'checkpoint_mismatch'):
            verify(folder, state)

    def test_global_serial_slot_rejects_concurrent_manager(self):
        folder, state = self.create()
        with exclusive('c-native-serial-slot'):
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/c02_experiment.py'), 'run', '--dir', str(folder)], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(load(folder / 'experiment.json'), state)


if __name__ == '__main__':
    unittest.main(verbosity=2)
