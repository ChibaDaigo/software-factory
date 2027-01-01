#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/sync_workspaces.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_workspaces  # noqa: E402


SAMPLE_REGISTRY = {
    "schema_version": 1,
    "repos": [
        {
            "id": "demo-app",
            "name": "Demo App",
            "repo": "example/demo-app",
            "integration_branch": "develop",
            "production_branch": "main",
        },
        {
            "id": "docs-repo",
            "name": "Docs Repo",
            "repo": "example/docs-repo",
            "integration_branch": "main",
            "production_branch": "main",
        },
        {
            "id": "next-app",
            "name": "Next App",
            "repo": "example/next-app",
            "integration_branch": "develop",
            "production_branch": "main",
        },
    ],
}


class SyncWorkspacesTests(unittest.TestCase):
    def test_clones_missing_repos_and_fetches_existing_repos_for_cycle_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repos"
            ws.mkdir()
            existing = ws / "demo-app"
            (existing / ".git").mkdir(parents=True)

            mise = {
                "cycle_orders": [
                    {"repo_id": "demo-app", "repo": "example/demo-app", "number": 260},
                    {"repo_id": "docs-repo", "repo": "example/docs-repo", "number": 5},
                    {"repo_id": "next-app", "repo": "example/next-app", "number": 1},
                ],
                "orders": [],
            }
            calls = []

            def fake_runner(argv, **kwargs):
                calls.append(argv)
                joined = " ".join(argv)
                if argv[:3] == ["gh", "repo", "clone"]:
                    Path(argv[4]).mkdir(parents=True, exist_ok=True)
                    (Path(argv[4]) / ".git").mkdir(exist_ok=True)
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                if "status --porcelain" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                if "rev-parse HEAD" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="deadbeef1234\n", stderr="")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            result = sync_workspaces.sync_target_repos(
                SAMPLE_REGISTRY,
                ws,
                mise=mise,
                runner=fake_runner,
            )
            self.assertEqual(result["errors"], [])
            synced_ids = [r["repo_id"] for r in result["synced"]]
            self.assertEqual(synced_ids, ["demo-app", "docs-repo", "next-app"])
            by_id = {r["repo_id"]: r for r in result["synced"]}
            self.assertEqual(by_id["demo-app"]["action"], "fetched")
            self.assertEqual(by_id["docs-repo"]["action"], "cloned")
            self.assertEqual(by_id["next-app"]["action"], "cloned")
            self.assertTrue(any(c[:4] == ["gh", "repo", "clone", "example/docs-repo"] for c in calls))
            self.assertTrue(any("fetch" in c and "--prune" in c for c in calls))

    def test_isolates_single_repo_failure_and_rejects_invalid_repo_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repos"
            bad_reg = {
                "repos": [
                    {"id": "../escape", "repo": "example/evil", "integration_branch": "main", "production_branch": "main"},
                    {"id": "docs-repo", "repo": "example/docs-repo", "integration_branch": "main", "production_branch": "main"},
                    {"id": "next-app", "repo": "example/next-app", "integration_branch": "develop", "production_branch": "main"},
                ]
            }

            def fake_runner(argv, **kwargs):
                if "example/docs-repo" in argv:
                    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 403")
                if argv[:3] == ["gh", "repo", "clone"]:
                    Path(argv[4]).mkdir(parents=True, exist_ok=True)
                    (Path(argv[4]) / ".git").mkdir(exist_ok=True)
                if "rev-parse HEAD" in " ".join(argv):
                    return subprocess.CompletedProcess(argv, 0, stdout="abc123\n", stderr="")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            result = sync_workspaces.sync_target_repos(bad_reg, ws, sync_all=True, runner=fake_runner)
            self.assertEqual([r["repo_id"] for r in result["synced"]], ["next-app"])
            err_ids = {e["repo_id"] for e in result["errors"]}
            self.assertEqual(err_ids, {"../escape", "docs-repo"})

    def test_detects_dirty_worktree_non_git_dir_and_cli_partial_vs_total_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "repos"
            dirty_repo = ws / "demo-app"
            (dirty_repo / ".git").mkdir(parents=True)
            non_git = ws / "docs-repo"
            non_git.mkdir(parents=True)

            calls = []

            def fake_runner(argv, **kwargs):
                calls.append(argv)
                joined = " ".join(argv)
                if "status --porcelain" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout=" M README.md\n", stderr="")
                if "rev-parse HEAD" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="abc999\n", stderr="")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            res = sync_workspaces.sync_target_repos(
                SAMPLE_REGISTRY, ws, repo_ids=["demo-app", "docs-repo"], runner=fake_runner
            )
            self.assertEqual(len(res["synced"]), 1)
            self.assertTrue(res["synced"][0]["dirty"])
            self.assertFalse(any("reset" in c or "clean" in c for c in calls))
            self.assertEqual([e["repo_id"] for e in res["errors"]], ["docs-repo"])

            reg_path = root / "reg.json"
            reg_path.write_text(json.dumps(SAMPLE_REGISTRY), encoding="utf-8")
            with mock.patch.object(sync_workspaces, "sync_target_repos", return_value={"synced": [{"repo_id": "demo-app"}], "errors": [{"repo_id": "docs-repo"}]}):
                self.assertEqual(sync_workspaces.main(["--registry", str(reg_path), "--workspace-root", str(ws)]), 0)
            with mock.patch.object(sync_workspaces, "sync_target_repos", return_value={"synced": [], "errors": [{"repo_id": "docs-repo"}]}):
                self.assertEqual(sync_workspaces.main(["--registry", str(reg_path), "--workspace-root", str(ws)]), 1)


if __name__ == "__main__":
    unittest.main()
