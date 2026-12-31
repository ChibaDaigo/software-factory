#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/weekly_summary.py."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import weekly_summary  # noqa: E402


SAMPLE_REGISTRY = {
    "schema_version": 1,
    "repos": [
        {
            "id": "demo-app",
            "name": "Demo App",
            "repo": "example/demo-app",
            "integration_branch": "develop",
            "production_branch": "main",
            "max_attempts": 2,
            "automerge_dependabot": {"enabled": True, "allow_patch": True, "allow_minor_from_major": 1},
        }
    ],
}


class WeeklySummaryTests(unittest.TestCase):
    def test_filters_by_window_and_splits_dependabot_vs_feature_merges(self):
        now = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 216,
                        "title": "Main Release",
                        "baseRefName": "main",
                        "headRefName": "develop",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [],
                    },
                    {
                        "number": 250,
                        "title": "Stuck AI PR",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-1",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-blocked"}],
                    },
                ],
                "open_issues": [
                    {"number": 55, "title": "Next ready ticket", "labels": [{"name": "agent-ready"}], "updatedAt": "2026-12-30T00:00:00Z"}
                ],
                "merged_prs": [
                    {
                        "number": 237,
                        "title": "Thin CI",
                        "baseRefName": "develop",
                        "headRefName": "feature/thin-ci",
                        "author": {"login": "example"},
                        "mergedAt": "2026-12-31T06:00:00Z",
                        "url": "https://example.invalid/pull/237",
                    },
                    {
                        "number": 238,
                        "title": "Bump zod from 4.6.6 to 4.6.7",
                        "baseRefName": "develop",
                        "headRefName": "dependabot/npm/zod",
                        "author": {"login": "dependabot[bot]"},
                        "mergedAt": "2026-12-28T06:00:00Z",
                        "url": "https://example.invalid/pull/238",
                    },
                    {
                        "number": 200,
                        "title": "Old PR outside 7d window",
                        "baseRefName": "develop",
                        "headRefName": "feature/old",
                        "author": {"login": "example"},
                        "mergedAt": "2026-12-10T00:00:00Z",
                        "url": "https://example.invalid/pull/200",
                    },
                ],
            }
        }

        summary = weekly_summary.build_weekly_summary(SAMPLE_REGISTRY, snapshots, days=7, now_utc=now)
        self.assertEqual(summary["totals"]["merged_window_total"], 2)
        self.assertEqual(summary["totals"]["merged_dependabot"], 1)
        self.assertEqual(summary["totals"]["merged_feature"], 1)
        self.assertEqual(summary["totals"]["done"], 3)
        self.assertEqual(summary["totals"]["building"], 1)
        self.assertEqual(summary["totals"]["queued"], 1)

        md = weekly_summary.render_markdown(summary)
        self.assertIn("週次 Software Factory サマリー", md)
        self.assertIn("Main Release", md)
        self.assertNotIn("Old PR outside 7d window", md)


if __name__ == "__main__":
    unittest.main()
