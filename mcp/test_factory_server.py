#!/usr/bin/env python3
"""Unit tests for antigravity/mcp/factory_server.py."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_server  # noqa: E402

FAKE_USAGE = {
    "provider": "Antigravity",
    "plan": "Ultra",
    "status": "ok",
    "signed_in": True,
    "command": "agy usage --json",
    "observed_at": "2026-12-31T08:00:00Z",
    "credits": 0,
    "windows": [{"label": "Gemini Pro (5h)", "remaining_percent": 90, "used_percent": 10, "resets_at": "3h", "tone": "success"}],
    "note": "",
}
FAKE_GC = {
    "available": True,
    "dry_run": True,
    "scanned": 1,
    "active_running": 1,
    "protected": 0,
    "archived": [],
    "deleted": [],
    "skipped_count": 1,
}


def fake_fetcher(repo_full_name):
    return {
        "open_prs": [
            {
                "number": 237,
                "title": "Thin CI",
                "baseRefName": "develop",
                "headRefName": "feature/thin-ci",
                "isDraft": False,
                "isCrossRepository": False,
                "labels": [],
            }
        ] if repo_full_name == "example/demo-app" else [],
        "open_issues": [],
        "merged_prs": [],
    }


class FactoryServerTests(unittest.TestCase):
    def setUp(self):
        self._p_usage = mock.patch.object(factory_server.model_usage, "collect_model_usage", return_value=FAKE_USAGE)
        self._p_gc = mock.patch.object(factory_server.lifecycle_gc, "run_gc", return_value=FAKE_GC)
        self._p_usage.start()
        self._p_gc.start()

    def tearDown(self):
        self._p_usage.stop()
        self._p_gc.stop()

    def test_initialize_tools_and_resources_expose_antigravity_entrypoints(self):
        init = factory_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIn("resources", init["result"]["capabilities"])

        tools = factory_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        tool_names = {t["name"] for t in tools}
        self.assertEqual(
            tool_names,
            {
                "open_factory",
                "refresh_factory",
                "refresh_usage",
                "create_project",
                "connect_repo",
                "list_available_repos",
                "run_lifecycle_gc",
                "create_ready_issue",
                "set_item_priority",
                "post_comment",
                "update_item_label",
            },
        )

        open_tool = next(t for t in tools if t["name"] == "open_factory")
        self.assertEqual(open_tool["_meta"]["ui"]["resourceUri"], factory_server.APP_URI)
        entrypoints = open_tool["_meta"]["com.google.antigravity/ui"]["entrypoints"]
        self.assertEqual({e["type"] for e in entrypoints}, {"aux_pane", "global"})

        res = factory_server.handle_message({
            "jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": factory_server.APP_URI},
        })
        item = res["result"]["contents"][0]
        self.assertEqual(item["mimeType"], "text/html;profile=mcp-app")
        self.assertIn("ui/initialize", item["text"])

    def test_open_factory_returns_structured_multi_repo_mise(self):
        resp = factory_server.handle_message(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "open_factory", "arguments": {}}},
            fetcher=fake_fetcher,
        )
        sc = resp["result"]["structuredContent"]
        self.assertIn("demo-app", [r["id"] for r in sc["repos"]])
        self.assertEqual(sc["totals"]["done"], 0)
        self.assertEqual(sc["totals"]["building"], 1)
        self.assertIn("model_usage", sc)
        self.assertEqual(sc["model_usage"]["provider"], "Antigravity")
        self.assertIn("lifecycle", sc)

        usage_resp = factory_server.handle_message(
            {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "refresh_usage", "arguments": {}}},
        )
        self.assertFalse(usage_resp["result"].get("isError", False))
        self.assertEqual(usage_resp["result"]["structuredContent"]["model_usage"]["provider"], "Antigravity")

        gc_resp = factory_server.handle_message(
            {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "run_lifecycle_gc", "arguments": {"apply": False}}},
            fetcher=fake_fetcher,
        )
        self.assertFalse(gc_resp["result"].get("isError", False))
        self.assertIn("lifecycle", gc_resp["result"]["structuredContent"])

    def test_create_ready_issue_rejects_unregistered_repo_and_allows_registered_repo(self):
        rejected = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "create_ready_issue", "arguments": {"repo_id": "unknown", "title": "test"}},
            },
            fetcher=fake_fetcher,
        )
        self.assertTrue(rejected["result"]["isError"])

        seen = []

        def fake_runner(argv, **kwargs):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout="https://example.invalid/example/demo-app/issues/999\n", stderr="")

        ok = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "create_ready_issue", "arguments": {"repo_id": "demo-app", "title": "Add test"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(ok["result"].get("isError", False))
        self.assertEqual(ok["result"]["structuredContent"]["issue_number"], "999")
        self.assertIn("example/demo-app", seen[0])
        self.assertIn("agent-ready", seen[0])

        bad_title = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                "params": {"name": "create_ready_issue", "arguments": {"repo_id": "demo-app", "title": 123}},
            },
            fetcher=fake_fetcher,
        )
        self.assertTrue(bad_title["result"]["isError"])

    def test_post_comment_and_update_label_validate_inputs_and_use_rest_api(self):
        calls = []

        def fake_runner(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        resp = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 8, "method": "tools/call",
                "params": {"name": "post_comment", "arguments": {"repo_id": "demo-app", "kind": "pr", "number": 238, "body": "LGTM! 続けて", "unblock": True}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(resp["result"].get("isError", False))
        self.assertEqual(len(calls), 5)
        self.assertIn("repos/example/demo-app/issues/238/comments", calls[0][0])
        self.assertIn("repos/example/demo-app/issues/238/labels/agent-blocked", calls[1][0])
        self.assertIn("repos/example/demo-app/issues/238/labels/owner-confirmed", calls[2][0])
        self.assertIn("repos/example/demo-app/issues/238/labels/agent-done", calls[3][0])
        self.assertIn("--input", calls[4][0])
        self.assertEqual(calls[4][1], '{"labels": ["agent-pr-open"]}')
        self.assertEqual(resp["result"]["structuredContent"]["handed_label"], "agent-pr-open")

        calls.clear()
        confirm_resp = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 18, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "kind": "issue", "number": 238, "action": "confirm"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(confirm_resp["result"].get("isError", False))
        self.assertTrue(any(payload == '{"labels": ["owner-confirmed"]}' for _, payload in calls))
        self.assertTrue(
            any("PATCH" in argv and "repos/example/demo-app/issues/238" in " ".join(argv) and '"state": "closed"' in (payload or "") for argv, payload in calls)
        )

        calls.clear()
        reopen_resp = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 182, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "kind": "issue", "number": 238, "action": "reopen"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(reopen_resp["result"].get("isError", False))
        self.assertTrue(any("PATCH" in argv and '"state": "open"' in (payload or "") for argv, payload in calls))

        close_pr_err = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 184, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "kind": "pr", "number": 239, "action": "close"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertTrue(close_pr_err["result"]["isError"])

        reopen_pr_err = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 187, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "kind": "pr", "number": 239, "action": "reopen"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertTrue(reopen_pr_err["result"]["isError"])

        calls.clear()
        ready_resp = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "number": 55, "action": "ready"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(ready_resp["result"].get("isError", False))
        self.assertEqual(len(calls), 2)
        self.assertIn("DELETE", calls[0][0])
        self.assertEqual(calls[1][1], '{"labels": ["agent-ready"]}')

        for bad_args in (
            {"repo_id": "unknown", "number": 1, "body": "hi"},
            {"repo_id": "demo-app", "number": 0, "body": "hi"},
            {"repo_id": "demo-app", "number": True, "body": "hi"},
            {"repo_id": "demo-app", "number": 1, "body": "   "},
        ):
            err = factory_server.handle_message(
                {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "post_comment", "arguments": bad_args}},
                fetcher=fake_fetcher,
            )
            self.assertTrue(err["result"]["isError"])

        bad_action = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 11, "method": "tools/call",
                "params": {"name": "update_item_label", "arguments": {"repo_id": "demo-app", "number": 1, "action": "merge_main"}},
            },
            fetcher=fake_fetcher,
        )
        self.assertTrue(bad_action["result"]["isError"])

        calls.clear()
        prio_resp = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 16, "method": "tools/call",
                "params": {"name": "set_item_priority", "arguments": {"repo_id": "demo-app", "number": 241, "priority": "p0"}},
            },
            fetcher=fake_fetcher,
            issue_runner=fake_runner,
        )
        self.assertFalse(prio_resp["result"].get("isError", False))
        self.assertEqual(prio_resp["result"]["structuredContent"]["priority"], "p0")
        self.assertTrue(any(payload == '{"labels": ["priority:p0"]}' for _, payload in calls))

        bad_prio = factory_server.handle_message(
            {
                "jsonrpc": "2.0", "id": 17, "method": "tools/call",
                "params": {"name": "set_item_priority", "arguments": {"repo_id": "demo-app", "number": 241, "priority": "p9"}},
            },
            fetcher=fake_fetcher,
        )
        self.assertTrue(bad_prio["result"]["isError"])

    def test_create_project_from_name_registers_and_validates(self):
        import json
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "templates").mkdir(parents=True)
            shutil.copyfile(
                factory_server.ROOT / "templates" / "factory-registry.json",
                tmp_root / "templates" / "factory-registry.json",
            )
            calls = []

            def fake_runner(argv, **kwargs):
                calls.append((argv, kwargs.get("input")))
                joined = " ".join(argv)
                if "api user --jq .login" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="example\n", stderr="")
                if "ref/heads/main" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="deadbeef\n", stderr="")
                if "user/repos" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout='{"default_branch":"main"}\n', stderr="")
                return subprocess.CompletedProcess(argv, 0, stdout="{}\n", stderr="")

            ok = factory_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 14,
                    "method": "tools/call",
                    "params": {"name": "create_project", "arguments": {"name": "Orbit App"}},
                },
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertFalse(ok["result"].get("isError", False))
            self.assertEqual(ok["result"]["structuredContent"]["id"], "orbit-app")
            self.assertEqual(ok["result"]["structuredContent"]["repo"], "example/orbit-app")
            self.assertFalse(any("--add-readme" in " ".join(a) for a, _ in calls))
            self.assertTrue(any("user/repos" in " ".join(a) and '"auto_init": true' in (inp or "") for a, inp in calls))
            self.assertTrue(any("refs/heads/develop" in " ".join(a) for a, _ in calls))
            reg = json.loads((tmp_root / "templates" / "factory-registry.json").read_text(encoding="utf-8"))
            self.assertIn("orbit-app", [r["id"] for r in reg["repos"]])

            dup = factory_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 15,
                    "method": "tools/call",
                    "params": {"name": "create_project", "arguments": {"name": "Orbit App"}},
                },
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertTrue(dup["result"]["isError"])

    def test_list_available_repos_and_connect_existing_repo(self):
        import json
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "templates").mkdir(parents=True)
            shutil.copyfile(
                factory_server.ROOT / "templates" / "factory-registry.json",
                tmp_root / "templates" / "factory-registry.json",
            )
            calls = []

            def fake_runner(argv, **kwargs):
                calls.append((argv, kwargs.get("input")))
                joined = " ".join(argv)
                if "user/repos?" in joined:
                    return subprocess.CompletedProcess(
                        argv,
                        0,
                        stdout=json.dumps([
                            {"full_name": "example/demo-app", "name": "demo-app", "default_branch": "main", "private": True, "archived": False},
                            {"full_name": "example/existing-tool", "name": "existing-tool", "default_branch": "main", "private": False, "archived": False},
                            {"full_name": "example/old-archived", "name": "old-archived", "default_branch": "main", "private": True, "archived": True},
                        ]),
                        stderr="",
                    )
                if "repos/example/existing-tool/branches/develop" in joined:
                    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404")
                if "repos/example/existing-tool" in joined and "label" not in joined:
                    return subprocess.CompletedProcess(
                        argv,
                        0,
                        stdout=json.dumps({"full_name": "example/existing-tool", "name": "existing-tool", "default_branch": "main", "private": False}),
                        stderr="",
                    )
                if "repos/example/missing-repo" in joined:
                    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404: Not Found")
                return subprocess.CompletedProcess(argv, 0, stdout="{}\n", stderr="")

            listed = factory_server.handle_message(
                {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "list_available_repos", "arguments": {}}},
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertFalse(listed["result"].get("isError", False))
            avail = listed["result"]["structuredContent"]["repos"]
            self.assertEqual([r["full_name"] for r in avail], ["example/existing-tool"])

            connected = factory_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 21,
                    "method": "tools/call",
                    "params": {
                        "name": "connect_repo",
                        "arguments": {"repo": "https://github.com/example/existing-tool", "stack": "python"},
                    },
                },
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertFalse(connected["result"].get("isError", False))
            sc = connected["result"]["structuredContent"]
            self.assertEqual(sc["id"], "existing-tool")
            self.assertEqual(sc["repo"], "example/existing-tool")
            self.assertEqual(sc["integration_branch"], "main")
            self.assertEqual(sc["production_branch"], "main")
            self.assertFalse(any("-X POST user/repos" in " ".join(a) for a, _ in calls))
            self.assertFalse(any("gh label" in " ".join(a) for a, _ in calls))
            self.assertTrue(
                any(
                    "gh api -X POST repos/example/existing-tool/labels" in " ".join(a)
                    and '"name": "agent-ready"' in (inp or "")
                    for a, inp in calls
                )
            )

            dup = factory_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 22,
                    "method": "tools/call",
                    "params": {"name": "connect_repo", "arguments": {"repo": "EXAMPLE/existing-tool"}},
                },
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertTrue(dup["result"]["isError"])

            missing = factory_server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 23,
                    "method": "tools/call",
                    "params": {"name": "connect_repo", "arguments": {"repo": "example/missing-repo"}},
                },
                fetcher=fake_fetcher,
                issue_runner=fake_runner,
                root=tmp_root,
            )
            self.assertTrue(missing["result"]["isError"])

    def test_sync_registry_to_git_commits_only_registry_and_handles_rebase_conflict(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            reg_path = root / "templates" / "factory-registry.json"
            reg_path.parent.mkdir(parents=True)
            reg_path.write_text("{}\n", encoding="utf-8")

            calls = []

            def clean_runner(argv, **kwargs):
                calls.append(argv)
                joined = " ".join(argv)
                if "rev-parse --abbrev-ref HEAD" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="main\n", stderr="")
                if "diff --cached --name-only" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            ok = factory_server.sync_registry_to_git(root, reg_path, "example/docs-repo", runner=clean_runner)
            self.assertTrue(ok["registry_synced"])
            self.assertTrue(any("push" in c and "origin" in c and "main" in c for c in calls))

            rebase_calls = []

            def rebase_fail_runner(argv, **kw):
                rebase_calls.append(argv)
                joined = " ".join(argv)
                if "rev-parse --abbrev-ref HEAD" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="main\n", stderr="")
                if "diff --cached --name-only" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
                if "pull" in argv and "--rebase" in argv:
                    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="CONFLICT")
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

            rf = factory_server.sync_registry_to_git(root, reg_path, "example/docs-repo", runner=rebase_fail_runner)
            self.assertFalse(rf["registry_synced"])
            self.assertTrue(any("rebase" in c and "--abort" in c for c in rebase_calls))

    def test_confirm_and_priority_cascade_to_linked_targets_with_validation(self):
        calls = []

        def ok_runner(argv, **kw):
            calls.append((argv, kw.get("input")))
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        res = factory_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 91,
                "method": "tools/call",
                "params": {
                    "name": "update_item_label",
                    "arguments": {
                        "repo_id": "demo-app",
                        "kind": "pr",
                        "number": 260,
                        "action": "confirm",
                        "linked_targets": [{"kind": "issue", "number": 255}, {"kind": "pr", "number": 260}],
                    },
                },
            },
            fetcher=fake_fetcher,
            issue_runner=ok_runner,
        )
        self.assertFalse(res["result"].get("isError", False))
        self.assertEqual(res["result"]["structuredContent"]["synced_targets"], [{"kind": "issue", "number": 255}])

        bad = factory_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 92,
                "method": "tools/call",
                "params": {
                    "name": "set_item_priority",
                    "arguments": {"repo_id": "demo-app", "number": 255, "priority": "p1", "linked_numbers": False},
                },
            },
            fetcher=fake_fetcher,
            issue_runner=ok_runner,
        )
        self.assertTrue(bad["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
