#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/onboard_repo.py."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onboard_repo  # noqa: E402


class OnboardRepoTests(unittest.TestCase):
    def test_build_repo_entry_validates_inputs_and_applies_stack_preset(self):
        entry = onboard_repo.build_repo_entry(
            repo_id="orbit-app",
            name="Orbit",
            repo="example/orbit-app",
            stack="rust",
            cadence="hourly",
            integration_branch="develop",
            production_branch="main",
        )
        self.assertEqual(entry["id"], "orbit-app")
        self.assertEqual(entry["verify_commands"][0], "cargo fmt --check")
        self.assertTrue(entry["automerge_dependabot"]["enabled"])
        self.assertEqual(entry["nits_review"]["base_ref"], "origin/develop")

        with self.assertRaises(ValueError):
            onboard_repo.build_repo_entry("Bad_ID!", "Bad", "example/bad")
        with self.assertRaises(ValueError):
            onboard_repo.build_repo_entry("ok-id", "Ok", "not-owner-repo")

    def test_register_and_scaffold_without_overwriting_existing_docs(self):
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            reg_path = tmp_path / "factory-registry.json"
            reg_path.write_text(json.dumps({"schema_version": 1, "standard_labels": [], "repos": []}), encoding="utf-8")

            entry = onboard_repo.build_repo_entry("demo", "Demo", "example/demo", stack="node-pnpm")
            action = onboard_repo.register_repo_in_registry(reg_path, entry, dry_run=False)
            self.assertEqual(action, "added")

            with self.assertRaises(ValueError):
                onboard_repo.register_repo_in_registry(reg_path, entry, update=False)

            self.assertEqual(onboard_repo.register_repo_in_registry(reg_path, entry, update=True), "updated")

            repo_dir = tmp_path / "demo-repo"
            (repo_dir / "docs").mkdir(parents=True)
            existing_design = repo_dir / "docs" / "DESIGN.md"
            existing_design.write_text("# custom design\n", encoding="utf-8")

            created = onboard_repo.scaffold_repo_docs(root, repo_dir, dry_run=False)
            self.assertEqual(len(created), 3)
            self.assertEqual(existing_design.read_text(encoding="utf-8"), "# custom design\n")
            self.assertTrue((repo_dir / "docs" / "factory" / "project-goals.md").is_file())


if __name__ == "__main__":
    unittest.main()
