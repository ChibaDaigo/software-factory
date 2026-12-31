#!/usr/bin/env python3
"""Unit tests for Antigravity-only skills/software-factory/scripts/model_usage.py."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_usage  # noqa: E402


class ModelUsageTests(unittest.TestCase):
    def test_parses_structured_agy_usage_json(self):
        sample = {
            "plan": "Google AI Ultra",
            "credits": 1200,
            "quotas": [
                {"modelGroup": "Gemini Pro", "window": "5h", "remainingPercent": 82, "resetsAt": "2h 15m"},
                {"modelGroup": "Gemini Flash", "window": "weekly", "usedPercent": 72, "resetsAt": "3d"},
            ],
        }
        parsed = model_usage.parse_agy_usage_json(sample)
        self.assertEqual(parsed["plan"], "Google AI Ultra")
        self.assertEqual(parsed["credits"], 1200)
        self.assertEqual(len(parsed["windows"]), 2)
        self.assertEqual(parsed["windows"][0]["remaining_percent"], 82)
        self.assertEqual(parsed["windows"][0]["used_percent"], 18)
        self.assertEqual(parsed["windows"][0]["tone"], "success")
        self.assertEqual(parsed["windows"][1]["remaining_percent"], 28)
        self.assertEqual(parsed["windows"][1]["tone"], "warning")

    def test_parses_official_agy_command_data_groups_buckets(self):
        sample = {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.5715, "reset_time": "2027-01-04T00:10:57Z"},
                                {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.8153, "reset_time": "2026-12-31T12:03:53Z"},
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {"id": "3p-5h", "window": "5h", "remaining_fraction": 1.0, "reset_time": ""},
                            ],
                        },
                    ]
                },
            },
        }
        parsed = model_usage.parse_agy_usage_json(sample)
        self.assertEqual(len(parsed["windows"]), 3)
        self.assertEqual(parsed["windows"][0]["label"], "Gemini (weekly)")
        self.assertEqual(parsed["windows"][0]["remaining_percent"], 57)
        self.assertEqual(parsed["windows"][0]["resets_at"], "01/04 09:10 JST")
        self.assertEqual(parsed["windows"][2]["remaining_percent"], 100)

    def test_collect_reports_needs_login_honestly(self):
        fake_proc = mock.Mock(returncode=1, stdout="", stderr="Error: Please sign in to view account usage.")
        with mock.patch.object(model_usage, "find_agy_binary", return_value="/fake/agy"), mock.patch.object(
            model_usage.subprocess, "run", return_value=fake_proc
        ):
            data = model_usage.collect_model_usage()
        self.assertEqual(data["provider"], "Antigravity")
        self.assertEqual(data["status"], "needs_login")
        self.assertFalse(data["signed_in"])
        self.assertIn("agy login", data["note"])

    def test_collect_handles_missing_cli(self):
        with mock.patch.object(model_usage, "find_agy_binary", return_value=None):
            data = model_usage.collect_model_usage()
        self.assertEqual(data["status"], "cli_missing")
        self.assertEqual(data["windows"], [])


if __name__ == "__main__":
    unittest.main()
