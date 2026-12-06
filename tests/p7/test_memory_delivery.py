import hashlib
from pathlib import Path
import tempfile
import unittest
from reliops.memory.verified import assigned_memory, validate_pairing


class MemoryDelivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.assignments = []
        for target in ('one', 'two'):
            for relation, text in (('applicable', 'Historical case α.\n'), ('look_alike', 'Historical case β.\n')):
                path = Path(self.temp.name) / (target + relation)
                path.write_bytes(text.encode())
                self.assignments.append({'target_id': target, 'relation': relation, 'causal_review_passed': True,
                    'rationale': 'Private causal reasoning, never delivered.',
                    'memory': {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}})

    def test_exact_bytes_without_assignment_metadata(self):
        pairing = validate_pairing(self.assignments, ['one', 'two'])
        self.assertEqual(pairing['one']['C+'], pairing['one']['D+'])
        self.assertEqual(pairing['two']['C-'], pairing['two']['D-'])
        for condition in ('A', 'B'):
            self.assertEqual(assigned_memory(self.assignments, 'one', condition), b'')
        for condition in ('C+', 'D+'):
            self.assertEqual(assigned_memory(self.assignments, 'one', condition), 'Historical case α.\n'.encode())

    def test_changed_ambiguous_unreviewed_sources_fail(self):
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            assigned_memory(self.assignments + [self.assignments[0]], 'one', 'C+')
        self.assignments[0]['causal_review_passed'] = False
        with self.assertRaisesRegex(ValueError, 'causal review'):
            assigned_memory(self.assignments, 'one', 'C+')
        self.assignments[0]['causal_review_passed'] = True
        Path(self.assignments[0]['memory']['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            assigned_memory(self.assignments, 'one', 'D+')


if __name__ == '__main__':
    unittest.main()
