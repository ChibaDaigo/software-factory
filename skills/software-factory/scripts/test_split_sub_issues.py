#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/split_sub_issues.py."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import split_sub_issues  # noqa: E402


class SplitSubIssuesTests(unittest.TestCase):
    def test_rejects_missing_reason_single_child_and_over_five_children(self):
        with self.assertRaises(ValueError):
            split_sub_issues.split_into_sub_issues("demo-app", 240, "", ["A", "B"], dry_run=True)
        with self.assertRaises(ValueError):
            split_sub_issues.split_into_sub_issues("demo-app", 240, "大型", ["OnlyOne"], dry_run=True)
        with self.assertRaises(ValueError):
            split_sub_issues.split_into_sub_issues("demo-app", 240, "大型", ["1", "2", "3", "4", "5", "6"], dry_run=True)
        with self.assertRaises(ValueError):
            split_sub_issues.split_into_sub_issues("unknown", 240, "大型", ["A", "B"], dry_run=True)

    def test_creates_linked_sub_issues_clears_parent_labels_and_posts_parent_report(self):
        calls = []
        seq = {"n": 300, "id": 9000}

        def fake_runner(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            joined = " ".join(argv)
            if "POST repos/example/demo-app/issues --input -" in joined:
                seq["n"] += 1
                seq["id"] += 1
                return subprocess.CompletedProcess(
                    argv,
                    0,
                    stdout=json.dumps({
                        "number": seq["n"],
                        "id": seq["id"],
                        "html_url": f"https://example.invalid/example/demo-app/issues/{seq['n']}",
                    }),
                    stderr="",
                )
            if "sub_issues" in joined:
                return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")
            if "DELETE" in joined:
                return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"html_url": "https://example.invalid/example/demo-app/issues/240#comment-1"}', stderr=""
            )

        res = split_sub_issues.split_into_sub_issues(
            "demo-app",
            240,
            "DB移行・API・UIの3層にまたがり単一セッション完結が困難",
            ["DBスキーマと移行を追加", "APIとフロントUIを実装"],
            priority="p1",
            runner=fake_runner,
        )
        self.assertEqual([c["number"] for c in res["created"]], [301, 302])
        self.assertTrue(all(c["native_linked"] for c in res["created"]))
        self.assertIn("<!-- factory-parent-issue:240 -->", calls[0][1])
        self.assertIn('"priority:p1"', calls[0][1])
        self.assertTrue(any("issues/240/sub_issues" in " ".join(argv) for argv, _ in calls))
        self.assertTrue(any("DELETE" in argv and "agent-ready" in " ".join(argv) for argv, _ in calls))
        self.assertTrue(any("<!-- factory-work-report -->" in (inp or "") and "#301・#302" in (inp or "") for _, inp in calls))


if __name__ == "__main__":
    unittest.main()
