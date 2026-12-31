#!/usr/bin/env python3
"""Unit test wrapper verifying skills/software-factory/formal/verify_lifecycle.py."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_lifecycle  # noqa: E402


class FormalLifecycleVerificationTests(unittest.TestCase):
    def test_all_reachable_states_satisfy_invariants_and_broken_variants_fail(self):
        self.assertEqual(verify_lifecycle.main(), 0)


if __name__ == "__main__":
    unittest.main()
