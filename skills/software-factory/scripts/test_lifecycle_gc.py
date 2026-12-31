#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/lifecycle_gc.py."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lifecycle_gc  # noqa: E402


class LifecycleGcTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=timezone.utc)

    def make_conv(self, cid, hours_ago=10, run_state="RUN_STATE_IDLE", archived=False, pinned=False, starred=False, tags=None, title="Software Factory cycle"):
        ts = (self.now - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "id": cid,
            "metadata": {"createTime": ts, "tags": tags if tags is not None else ["automation"]},
            "annotations": {"title": title, "archived": archived, "pinned": pinned, "starred": starred, "tags": []},
            "state": {"summary": title, "runState": run_state, "updateTime": ts},
        }

    def test_never_archives_running_or_protected_conversations(self):
        running = self.make_conv("c-run", hours_ago=100, run_state="RUN_STATE_RUNNING")
        self.assertEqual(lifecycle_gc.classify_conversation_action(running, self.now)[0], "skip")

        pinned = self.make_conv("c-pin", hours_ago=200, archived=True, pinned=True)
        self.assertEqual(lifecycle_gc.classify_conversation_action(pinned, self.now, allow_delete=True)[0], "skip")

        current = self.make_conv("c-cur", hours_ago=100)
        self.assertEqual(lifecycle_gc.classify_conversation_action(current, self.now, current_conversation_id="c-cur")[0], "skip")

    def test_archives_merged_immediately_and_stale_needs_you_after_ttl(self):
        merged = self.make_conv("c-m", hours_ago=0.1, title="Software Factory demo-app PR #241")
        act, reason = lifecycle_gc.classify_conversation_action(merged, self.now, merged_keys=[("demo-app", "#241")])
        self.assertEqual(act, "archive")
        self.assertIn("work_merged", reason)

        # Ensure `#2` merged does NOT collide with `#241` or another repo's `#2`
        pr241 = self.make_conv("c-241", hours_ago=0.1, title="Software Factory demo-app PR #241")
        self.assertEqual(lifecycle_gc.classify_conversation_action(pr241, self.now, merged_keys=[("demo-app", "#2")])[0], "skip")
        other_repo = self.make_conv("c-other", hours_ago=0.1, title="Software Factory orbit PR #2")
        self.assertEqual(lifecycle_gc.classify_conversation_action(other_repo, self.now, merged_keys=[("demo-app", "#2")])[0], "skip")

        fresh_needs = self.make_conv("c-n1", hours_ago=10, title="Software Factory demo-app PR #99")
        self.assertEqual(lifecycle_gc.classify_conversation_action(fresh_needs, self.now, needs_you_keys=[("demo-app", "#99")])[0], "skip")

        stale_needs = self.make_conv("c-n2", hours_ago=30, title="Software Factory demo-app PR #99")
        act2, reason2 = lifecycle_gc.classify_conversation_action(stale_needs, self.now, needs_you_keys=[("demo-app", "#99")])
        self.assertEqual(act2, "archive")
        self.assertIn("needs_you_stale", reason2)

    def test_deletes_archived_only_when_allowed_and_past_archived_tag_retention(self):
        old_untagged = self.make_conv("c-untagged", hours_ago=24 * 10, archived=True)
        self.assertEqual(lifecycle_gc.classify_conversation_action(old_untagged, self.now, allow_delete=True)[0], "skip")

        old_arch = self.make_conv("c-old", hours_ago=24 * 10, archived=True)
        old_arch["annotations"]["tags"] = ["factory-archived-2026-12-20"]
        self.assertEqual(lifecycle_gc.classify_conversation_action(old_arch, self.now, allow_delete=False)[0], "skip")
        act, _ = lifecycle_gc.classify_conversation_action(old_arch, self.now, allow_delete=True, delete_archived_days=7)
        self.assertEqual(act, "delete")

    def test_skips_unrelated_non_factory_conversations_including_independent_word(self):
        personal = self.make_conv("c-p", hours_ago=100, tags=[], title="Independent research notes")
        act, reason = lifecycle_gc.classify_conversation_action(personal, self.now)
        self.assertEqual((act, reason), ("skip", "out_of_scope"))

    def test_detects_orphaned_idle_sessions_and_stalled_building_cards(self):
        mise = {
            "repos": [{"id": "demo-app", "name": "Demo App"}],
            "cards": [
                {
                    "repo_id": "demo-app",
                    "id": "I#40",
                    "number": 40,
                    "column": "building",
                    "title": "Stuck building issue",
                    "labels": ["agent-in-progress"],
                    "has_agent_report": False,
                },
                {
                    "repo_id": "demo-app",
                    "id": "#41",
                    "number": 41,
                    "column": "proving",
                    "title": "Unreported PR",
                    "labels": ["agent-pr-open"],
                    "has_agent_report": False,
                },
            ],
        }
        convs = [
            self.make_conv("c-stuck", hours_ago=1, title="Software Factory demo-app #40"),
            self.make_conv("c-unrep", hours_ago=1, title="Software Factory demo-app #41"),
            self.make_conv("c-unlinked", hours_ago=1, title="Software Factory demo-app #999"),
            self.make_conv("c-generic", hours_ago=1, title="Software Factory cycle"),
        ]
        orphaned, stalled = lifecycle_gc.detect_orphaned_sessions(convs, mise=mise)
        self.assertEqual({o["reason"] for o in orphaned}, {"idle_left_in_progress", "idle_missing_report", "idle_unlinked_item"})
        self.assertEqual([s["number"] for s in stalled], [40])

    def test_auto_recovers_stalled_in_progress_cards_and_blocks_at_attempt_cap(self):
        calls = []

        def fake_gh(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

        old_ts = (self.now - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        fresh_ts = (self.now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        stalled_cards = [
            {
                "repo_id": "demo-app",
                "repo": "example/demo-app",
                "number": 40,
                "labels": ["agent-in-progress"],
                "attempts": 0,
                "updated_at": old_ts,
            },
            {
                "repo_id": "demo-app",
                "repo": "example/demo-app",
                "number": 42,
                "labels": ["agent-in-progress"],
                "attempts": 2,
                "updated_at": old_ts,
            },
            {
                "repo_id": "demo-app",
                "repo": "example/demo-app",
                "number": 43,
                "labels": ["agent-in-progress"],
                "attempts": 0,
                "updated_at": fresh_ts,
            },
        ]
        recovered = lifecycle_gc.recover_stalled_cards(
            stalled_cards, now=self.now, dry_run=False, stalled_requeue_minutes=15, max_attempts=2, gh_runner=fake_gh
        )
        self.assertEqual([(r["number"], r["target_label"], r["action"]) for r in recovered], [
            (40, "agent-ready", "requeue_ready"),
            (42, "agent-ready", "requeue_split_or_alt"),
        ])
        self.assertTrue(any(inp == '{"labels": ["agent-ready"]}' for _, inp in calls))
        self.assertFalse(any(inp == '{"labels": ["agent-blocked"]}' for _, inp in calls))
        self.assertTrue(any("outer-loop-attempt:1" in (inp or "") for _, inp in calls))
        self.assertTrue(any("outer-loop-attempt:3" in (inp or "") for _, inp in calls))


if __name__ == "__main__":
    unittest.main()
