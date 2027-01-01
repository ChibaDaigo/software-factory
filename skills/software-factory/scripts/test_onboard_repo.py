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

        auto_entry = onboard_repo.build_repo_entry(
            repo_id="auto-app",
            name="Auto App",
            repo="example/auto-app",
            stack="auto",
        )
        self.assertEqual(auto_entry["verify_mode"], "auto")
        self.assertEqual(auto_entry["verify_commands"], [])
        self.assertEqual(auto_entry["thin_ci_checks"], [])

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

    def test_parse_repo_spec_accepts_owner_repo_url_and_short_name(self):
        self.assertEqual(onboard_repo.parse_repo_spec("example/my-app"), "example/my-app")
        self.assertEqual(
            onboard_repo.parse_repo_spec("https://github.com/example/my-app.git/"),
            "example/my-app",
        )
        self.assertEqual(
            onboard_repo.parse_repo_spec("HTTPS://github.com/example/my-app?tab=1#readme"),
            "example/my-app",
        )
        self.assertEqual(
            onboard_repo.parse_repo_spec("https://github.com/example/my-app/pulls"),
            "example/my-app",
        )
        self.assertEqual(
            onboard_repo.parse_repo_spec("my-app", default_owner="example"),
            "example/my-app",
        )
        with self.assertRaises(ValueError):
            onboard_repo.parse_repo_spec("my-app", default_owner="")
        for bad in ("", "   ", "https://example.com/a/b", "a/b/c", "../evil", "example/日本語"):
            with self.assertRaises(ValueError):
                onboard_repo.parse_repo_spec(bad, default_owner="example")

    def test_inspect_github_repo_detects_develop_or_falls_back_to_default_branch(self):
        import subprocess

        def runner_with_develop(argv, **kwargs):
            joined = " ".join(argv)
            if "branches/develop" in joined or "branches/release%2Fv1" in joined:
                return subprocess.CompletedProcess(argv, 0, stdout='{"name":"develop"}\n', stderr="")
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"full_name":"example/legacy-app","name":"legacy-app","default_branch":"main","private":true,"archived":false}\n', stderr=""
            )

        info_dev = onboard_repo.inspect_github_repo("example/legacy-app", runner=runner_with_develop)
        self.assertEqual(info_dev["repo"], "example/legacy-app")
        self.assertEqual(info_dev["production_branch"], "main")
        self.assertEqual(info_dev["integration_branch"], "develop")
        self.assertTrue(info_dev["has_integration_branch"])

        info_slash = onboard_repo.inspect_github_repo(
            "example/legacy-app", integration_branch="release/v1", runner=runner_with_develop
        )
        self.assertEqual(info_slash["integration_branch"], "release/v1")

        with self.assertRaises(ValueError):
            onboard_repo.inspect_github_repo("../evil", runner=runner_with_develop)
        with self.assertRaises(ValueError):
            onboard_repo.inspect_github_repo("example/legacy-app", integration_branch="../pulls", runner=runner_with_develop)

        def runner_main_only(argv, **kwargs):
            joined = " ".join(argv)
            if "branches/develop" in joined:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404: Branch not found")
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"full_name":"example/main-only","name":"main-only","default_branch":"main","private":false}\n', stderr=""
            )

        info_main = onboard_repo.inspect_github_repo("example/main-only", runner=runner_main_only)
        self.assertEqual(info_main["production_branch"], "main")
        self.assertEqual(info_main["integration_branch"], "main")

        with self.assertRaises(RuntimeError):
            onboard_repo.inspect_github_repo("example/main-only", integration_branch="develop", runner=runner_main_only)

        def runner_archived(argv, **kwargs):
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"full_name":"example/old","name":"old","default_branch":"main","archived":true}\n', stderr=""
            )

        with self.assertRaises(ValueError):
            onboard_repo.inspect_github_repo("example/old", runner=runner_archived)

        def runner_empty_json(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, stdout="{}\n", stderr="")

        with self.assertRaises(RuntimeError):
            onboard_repo.inspect_github_repo("example/empty", runner=runner_empty_json)

        def runner_404(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404: Not Found")

        with self.assertRaises(RuntimeError):
            onboard_repo.inspect_github_repo("example/missing", runner=runner_404)

    def test_register_repo_rejects_case_insensitive_repo_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg_path = Path(tmp) / "factory-registry.json"
            reg_path.write_text(json.dumps({"schema_version": 1, "standard_labels": [], "repos": []}), encoding="utf-8")
            e1 = onboard_repo.build_repo_entry("demo", "Demo", "Example/Demo")
            onboard_repo.register_repo_in_registry(reg_path, e1, dry_run=False)
            e2 = onboard_repo.build_repo_entry("demo-2", "Demo 2", "example/demo")
            with self.assertRaises(ValueError):
                onboard_repo.register_repo_in_registry(reg_path, e2, update=False)


if __name__ == "__main__":
    unittest.main()
