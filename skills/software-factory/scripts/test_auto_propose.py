#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/auto_propose.py."""
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_propose  # noqa: E402


class AutoProposeTests(unittest.TestCase):
    def test_routes_reversible_to_auto_adopt_and_strictly_caps_human_burden(self):
        candidates = [
            {
                "key": "fix-hydration",
                "title": "Fix /discover hydration mismatch",
                "body": "Bombadil caught hydration mismatch",
                "impact_score": 92,
                "review_burden": 1,
                "reversible": True,
                "touches_safety_boundary": False,
                "touches_product_direction": False,
            },
            {
                "key": "noisy-nit",
                "title": "Tiny cosmetic tweak",
                "body": "Minor polish",
                "impact_score": 30,
                "review_burden": 4,
                "reversible": False,
                "touches_product_direction": True,
            },
            {
                "key": "dup-open",
                "title": "Already open proposal",
                "body": "Duplicate",
                "impact_score": 95,
                "review_burden": 1,
                "reversible": True,
            },
            {
                "key": "human-high-1",
                "title": "New pricing tier experiment",
                "body": "High ROI product decision",
                "impact_score": 90,
                "review_burden": 2,
                "reversible": False,
                "touches_product_direction": True,
            },
            {
                "key": "human-high-2",
                "title": "Add OAuth provider",
                "body": "Touches auth boundary",
                "impact_score": 85,
                "review_burden": 3,
                "reversible": True,
                "touches_safety_boundary": True,
            },
            {
                "key": "human-mid-3",
                "title": "Secondary redesign",
                "body": "Lower ROI than top 2",
                "impact_score": 70,
                "review_burden": 4,
                "reversible": False,
                "touches_product_direction": True,
            },
        ]
        open_issues = [
            {
                "number": 10,
                "labels": [{"name": "agent-proposal"}],
                "body": "Existing human proposal\n<!-- factory-proposal-key:already-waiting -->",
            },
            {
                "number": 11,
                "labels": [{"name": "agent-proposal"}, {"name": "agent-ready"}],
                "body": "Existing auto\n<!-- factory-proposal-key:dup-open -->",
            },
        ]
        plan = auto_propose.plan_proposals(
            candidates,
            open_issues=open_issues,
            policy={"min_impact_score": 65, "min_net_score": 40, "max_open_human_proposals": 3, "max_open_auto_proposals": 10},
        )
        # Auto-adopt gets reversible high-ROI item with agent-ready + p0 (net=87)
        self.assertEqual([x["key"] for x in plan["auto_adopt"]], ["fix-hydration"])
        self.assertIn("agent-ready", plan["auto_adopt"][0]["labels"])
        self.assertEqual(plan["auto_adopt"][0]["priority"], "p0")

        # Existing open human = 1, max = 3 -> budget = 2 -> only top 2 ROI human proposals pass, 3rd deferred
        self.assertEqual([x["key"] for x in plan["needs_human"]], ["human-high-1", "human-high-2"])
        self.assertNotIn("agent-ready", plan["needs_human"][0]["labels"])
        self.assertEqual([x["key"] for x in plan["deferred_by_cap"]], ["human-mid-3"])
        self.assertEqual([x["key"] for x in plan["dropped_low_roi"]], ["noisy-nit"])
        self.assertEqual([x["key"] for x in plan["skipped_duplicate"]], ["dup-open"])

        # Missing safety/direction flags must fail closed into needs_human, never auto_adopt
        self.assertFalse(auto_propose.is_auto_adoptable({"reversible": True}))

    def test_apply_proposal_plan_adds_marker_and_labels(self):
        calls = []

        def fake_runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, stdout="https://example.invalid/example/demo-app/issues/500\n", stderr="")

        plan = {
            "auto_adopt": [
                {
                    "key": "fix-1",
                    "title": "Fix bug",
                    "body": "Details",
                    "track": "auto_adopt",
                    "priority": "p1",
                    "impact_score": 85,
                    "net_score": 80,
                    "labels": ["agent-proposal", "agent-ready", "priority:p1"],
                }
            ],
            "needs_human": [],
        }
        created = auto_propose.apply_proposal_plan("example/demo-app", plan, runner=fake_runner)
        self.assertEqual(len(created), 1)
        joined = " ".join(calls[0])
        self.assertIn("<!-- factory-proposal-key:fix-1 -->", joined)
        self.assertIn("agent-ready", calls[0])
        self.assertIn("priority:p1", calls[0])

    def test_scan_all_registered_repos_validates_ids_and_isolates_errors(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "repos"
            (ws / "demo-app").mkdir(parents=True)
            (ws / "docs-repo").mkdir(parents=True)
            registry = {
                "repos": [
                    {"id": "../escape", "repo": "example/escape"},
                    {"id": "demo-app", "repo": "example/demo-app"},
                    {"id": "docs-repo", "repo": "example/docs-repo"},
                    {"id": "next-app", "repo": "example/next-app"},
                ]
            }

            res = auto_propose.run_multi_repo_propose(
                registry,
                ws,
                apply_changes=False,
                scanner=lambda _: [],
                issues_fetcher=lambda r: (_ for _ in ()).throw(RuntimeError("api fail")) if r == "example/demo-app" else [],
            )
            self.assertEqual([r["repo_id"] for r in res["repos"]], ["docs-repo"])
            self.assertEqual(res["skipped_missing_workdir"], ["next-app"])
            self.assertEqual({e["repo_id"] for e in res["errors"]}, {"../escape", "demo-app"})


if __name__ == "__main__":
    unittest.main()
