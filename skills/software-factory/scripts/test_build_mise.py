#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/build_mise.py."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402


SAMPLE_REGISTRY = {
    "schema_version": 1,
    "repos": [
        {
            "id": "demo-app",
            "name": "Demo App",
            "repo": "example/demo-app",
            "cadence": "hourly",
            "integration_branch": "develop",
            "production_branch": "main",
            "max_attempts": 2,
            "automerge_dependabot": {
                "enabled": True,
                "base_branch": "develop",
                "allow_patch": True,
                "allow_minor_from_major": 1,
            },
        },
        {
            "id": "next-app",
            "name": "Next App",
            "repo": "example/next-app",
            "cadence": "hourly",
            "integration_branch": "develop",
            "production_branch": "main",
            "max_attempts": 2,
            "automerge_dependabot": {"enabled": False},
        },
    ],
}


class BuildMiseTests(unittest.TestCase):
    def test_classifies_prs_issues_and_orders_across_multiple_repos(self):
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
                        "number": 213,
                        "title": "Bump pnpm/action-setup from 6.0.10 to 6.1.1",
                        "baseRefName": "develop",
                        "headRefName": "dependabot/github_actions/pnpm/action-setup-6.1.1",
                        "headRefOid": "abc123",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "author": {"login": "dependabot[bot]"},
                        "labels": [],
                    },
                    {
                        "number": 142,
                        "title": "Bump @types/node from 24.13.2 to 26.1.1",
                        "baseRefName": "develop",
                        "headRefName": "dependabot/npm_and_yarn/types/node-26.1.1",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "author": {"login": "dependabot[bot]"},
                        "labels": [],
                    },
                    {
                        "number": 240,
                        "title": "AI PR failing once",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-10",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                        "comments": [{"body": "<!-- outer-loop-attempt:1 --> retry"}],
                    },
                    {
                        "number": 241,
                        "title": "AI PR failed twice",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-11",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                        "comments": [{"body": "<!-- outer-loop-attempt:2 --> failed"}],
                    },
                ],
                "open_issues": [
                    {
                        "number": 15,
                        "title": "Older ready issue",
                        "labels": [{"name": "agent-ready"}],
                        "updatedAt": "2026-12-30T01:00:00Z",
                    },
                    {
                        "number": 16,
                        "title": "Newer ready issue",
                        "labels": [{"name": "agent-ready"}],
                        "updatedAt": "2026-12-31T01:00:00Z",
                    },
                ],
                "merged_prs": [
                    {"number": 236, "title": "Turnstile", "baseRefName": "develop", "mergedAt": "2026-12-30T16:00:00Z"}
                ],
            },
            "next-app": {
                "open_prs": [],
                "open_issues": [
                    {
                        "number": 1,
                        "title": "Already in progress",
                        "labels": [{"name": "agent-in-progress"}],
                        "updatedAt": "2026-12-31T00:00:00Z",
                    },
                    {
                        "number": 2,
                        "title": "Waiting while #1 is in progress",
                        "labels": [{"name": "agent-ready"}],
                        "updatedAt": "2026-12-31T01:00:00Z",
                    },
                ],
                "merged_prs": [],
            },
        }

        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T04:00:00Z")
        self.assertEqual(len(mise["repos"]), 2)
        # 4 lanes: queued(3), building(5: 4 open develop PRs + 1 issue), done(2: main PR #216 + merged develop PR #236), confirmed(0).
        self.assertEqual(mise["totals"], {"queued": 3, "building": 5, "done": 2, "confirmed": 0})

        self.assertEqual(
            [(o["priority"], o["action"], o["repo_id"], o["number"]) for o in mise["orders"]],
            [
                (1, "heal_pr", "demo-app", 240),
                (1, "resolve_autonomously", "demo-app", 241),
                (1, "resume_stalled_issue", "next-app", 1),
                (2, "verify_and_merge_deps", "demo-app", 142),
                (2, "verify_and_merge_deps", "demo-app", 213),
                (3, "implement_issue", "demo-app", 15),
                (3, "implement_issue", "demo-app", 16),
                (3, "implement_issue", "next-app", 2),
            ],
        )

    def test_card_priority_p0_outranks_lower_priority_actions_and_proposals_route_to_needs_you(self):
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 300,
                        "title": "Normal P2 AI PR",
                        "baseRefName": "develop",
                        "headRefName": "agent/normal",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                    }
                ],
                "open_issues": [
                    {
                        "number": 301,
                        "title": "Low priority ready issue",
                        "labels": [{"name": "agent-ready"}, {"name": "priority:p3"}],
                        "updatedAt": "2026-12-30T00:00:00Z",
                    },
                    {
                        "number": 302,
                        "title": "Urgent P0 ready issue",
                        "labels": [{"name": "agent-ready"}, {"name": "priority:p0"}],
                        "updatedAt": "2026-12-31T00:00:00Z",
                    },
                    {
                        "number": 303,
                        "title": "High impact human decision proposal",
                        "labels": [{"name": "agent-proposal"}, {"name": "priority:p1"}],
                        "updatedAt": "2026-12-31T01:00:00Z",
                    },
                ],
                "merged_prs": [],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T09:00:00Z")
        self.assertEqual(
            [(o["card_priority"], o["action"], o["number"]) for o in mise["orders"]],
            [
                ("p0", "implement_issue", 302),
                ("p2", "heal_pr", 300),
                ("p3", "implement_issue", 301),
            ],
        )
        prop_card = next(c for c in mise["cards"] if c["number"] == 303)
        self.assertEqual(prop_card["column"], "queued")
        self.assertEqual(prop_card["badge"], "提案待ち")
        self.assertEqual(prop_card["item_priority"], "p1")

    def test_decision_proposal_waits_for_owner_reply_then_dispatches_priority_zero(self):
        base_issue = {
            "number": 401,
            "title": "[Proposal] Cloud linter distribution policy",
            "body": "Option A: preinstalled binary (recommended)\nOption B: allow pypi.org\n<!-- factory-proposal-key:cloud-linter -->",
            "labels": [{"name": "agent-proposal"}, {"name": "priority:p1"}],
            "updatedAt": "2026-12-31T08:00:00Z",
        }
        auto_adopt_issue = {
            "number": 402,
            "title": "[Auto] Add unit tests",
            "body": "Reversible auto-adopt ticket",
            "labels": [{"name": "agent-proposal"}, {"name": "agent-ready"}, {"name": "priority:p1"}],
            "updatedAt": "2026-12-31T08:05:00Z",
        }
        mise_before = build_mise.build_factory_mise(
            SAMPLE_REGISTRY,
            {"demo-app": {"open_prs": [], "open_issues": [base_issue, auto_adopt_issue], "merged_prs": []}},
            observed_at="2026-12-31T09:00:00Z",
        )
        card401 = next(c for c in mise_before["cards"] if c["number"] == 401)
        self.assertEqual(card401["column"], "queued")
        self.assertEqual(card401["badge"], "提案待ち")
        self.assertIn("Option A: preinstalled binary", card401["summary"])
        self.assertNotIn("factory-proposal-key", card401["summary"])
        self.assertEqual(
            [(o["action"], o["number"]) for o in mise_before["orders"]],
            [("implement_issue", 402)],
        )

        replied_issue = {
            **base_issue,
            "comments": [
                {
                    "author": {"login": "example"},
                    "authorAssociation": "OWNER",
                    "body": "Go with Option A",
                    "createdAt": "2026-12-31T08:30:00Z",
                }
            ],
        }
        mise_after = build_mise.build_factory_mise(
            SAMPLE_REGISTRY,
            {"demo-app": {"open_prs": [], "open_issues": [replied_issue, auto_adopt_issue], "merged_prs": []}},
            observed_at="2026-12-31T09:00:00Z",
        )
        self.assertEqual(
            [(o["priority"], o["action"], o["number"]) for o in mise_after["orders"]],
            [(0, "respond_user_comment", 401), (3, "implement_issue", 402)],
        )

    def test_extracts_structured_blocked_summary_and_plain_fallback(self):
        structured = build_mise.extract_blocked_summary([
            {
                "body": "<!-- factory-blocked-summary -->\n停止理由: 決済 Webhook の再送仕様が未確定\n試したこと: 既存テスト確認と2回の修正試行\n判断事項: A(冪等スキップ・推奨) / B(409返却)"
            }
        ])
        self.assertEqual(structured["why"], "決済 Webhook の再送仕様が未確定")
        self.assertIn("2回", structured["tried"])
        self.assertIn("推奨", structured["ask"])

        fallback = build_mise.extract_blocked_summary([
            {"body": "<!-- outer-loop-attempt:2 -->\nMigration conflict on users table."}
        ])
        self.assertEqual(fallback["why"], "Migration conflict on users table.")
        self.assertEqual(fallback["ask"], "")

    def test_extracts_filtered_exchange_thread_dropping_noise_and_keeping_reports_and_replies(self):
        comments = [
            {
                "author": {"login": "github-actions[bot]"},
                "body": "CI preview deployed to https://example.invalid/preview",
                "createdAt": "2026-12-31T01:00:00Z",
                "isMinimized": False,
            },
            {
                "author": {"login": "example"},
                "body": "古いメモ",
                "createdAt": "2026-12-31T01:05:00Z",
                "isMinimized": True,
            },
            {
                "author": {"login": "example"},
                "body": (
                    "<!-- factory-work-report -->\n"
                    "結果: 薄い CI の 4 チェック構成へ更新\n"
                    "検証: 単体・nits・薄い CI 全通過\n"
                    "要確認: main 昇格時は手動承認が必要\n"
                    "見た目: ![変更後UI](https://example.invalid/after.png)\n"
                    "見た目: [操作動画](https://example.invalid/demo.webm)\n"
                    "見た目: [比較HTML](file:///tmp/compare.html)\n"
                    "見た目: [危険](javascript:alert(1))\n"
                ),
                "createdAt": "2026-12-31T02:00:00Z",
                "isMinimized": False,
            },
            {
                "author": {"login": "example"},
                "body": "確認した。このまま進めてほしい\n<details><summary>log</summary>raw huge dump</details>",
                "createdAt": "2026-12-31T02:10:00Z",
                "isMinimized": False,
            },
            {
                "author": {"login": "example"},
                "body": "旧エージェントの調査メモ\n---\n_Generated by [Claude Code](https://example.invalid)_",
                "createdAt": "2026-12-31T02:15:00Z",
                "isMinimized": False,
            },
            {
                "author": {"login": "example"},
                "body": (
                    "<!-- factory-blocked-summary -->\n"
                    "停止理由: API の再試行上限が未確定\n"
                    "試したこと: 既存テスト確認と 2 回の修正\n"
                    "判断事項: A(3回・推奨) / B(5回)"
                ),
                "createdAt": "2026-12-31T02:20:00Z",
                "isMinimized": False,
            },
        ]
        thread, total = build_mise.extract_thread(comments)
        self.assertEqual(total, 4)
        self.assertEqual([t["kind"] for t in thread], ["report", "reply", "report", "blocked"])
        self.assertEqual([t["role"] for t in thread], ["agent", "user", "agent", "agent"])
        self.assertEqual(
            thread[0]["fields"],
            [
                {"key": "結果", "value": "薄い CI の 4 チェック構成へ更新"},
                {"key": "検証", "value": "単体・nits・薄い CI 全通過"},
                {"key": "要確認", "value": "main 昇格時は手動承認が必要"},
            ],
        )
        self.assertEqual(thread[1]["text"], "確認した。このまま進めてほしい")
        self.assertNotIn("raw huge dump", thread[1]["text"])
        self.assertEqual(thread[2]["text"], "旧エージェントの調査メモ")
        self.assertNotIn("Generated by", thread[2]["text"])
        self.assertEqual(
            [(v["kind"], v["label"]) for v in thread[0]["visuals"]],
            [("image", "変更後UI"), ("video", "操作動画"), ("html", "比較HTML")],
        )
        self.assertEqual(thread[3]["fields"][0], {"key": "停止理由", "value": "API の再試行上限が未確定"})

    def test_merged_pr_cards_include_post_work_report_thread_and_cap_to_latest_five(self):
        many_comments = [
            {"author": {"login": "example"}, "body": f"コメント {i}", "createdAt": f"2026-12-31T0{i}:00:00Z"}
            for i in range(1, 8)
        ]
        snapshots = {
            "demo-app": {
                "open_prs": [],
                "open_issues": [],
                "merged_prs": [
                    {
                        "number": 250,
                        "title": "Merged work with report",
                        "baseRefName": "develop",
                        "mergedAt": "2026-12-31T08:00:00Z",
                        "comments": many_comments,
                    }
                ],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T09:00:00Z")
        card = mise["cards"][0]
        # Merged develop PR without owner-confirmed sits in done until owner confirms (or queued if owner commented last)
        self.assertEqual(card["column"], "queued")
        self.assertEqual(card["thread_count"], 7)
        self.assertEqual(len(card["thread"]), 5)
        self.assertEqual(card["thread"][0]["text"], "コメント 3")
        self.assertEqual(card["thread"][-1]["text"], "コメント 7")

        # When AI report is last and no owner-confirmed label -> done; with owner-confirmed -> confirmed
        snapshots_done = {
            "demo-app": {
                "open_prs": [],
                "open_issues": [],
                "merged_prs": [
                    {
                        "number": 251,
                        "title": "Done develop merge",
                        "baseRefName": "develop",
                        "labels": [],
                        "mergedAt": "2026-12-31T08:30:00Z",
                        "comments": [{"author": {"login": "example"}, "body": "<!-- factory-work-report -->\n結果: 完了\n検証: OK"}],
                    },
                    {
                        "number": 252,
                        "title": "Confirmed develop merge",
                        "baseRefName": "develop",
                        "labels": [{"name": "owner-confirmed"}],
                        "mergedAt": "2026-12-31T08:00:00Z",
                        "comments": [],
                    },
                ],
            }
        }
        mise2 = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots_done, observed_at="2026-12-31T09:00:00Z")
        c251 = next(c for c in mise2["cards"] if c["number"] == 251)
        c252 = next(c for c in mise2["cards"] if c["number"] == 252)
        self.assertEqual(c251["column"], "done")
        self.assertEqual(c252["column"], "confirmed")

    def test_parses_parent_sub_issue_linkage_and_audits_missing_agent_reports(self):
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 500,
                        "title": "Silent agent PR without report",
                        "baseRefName": "develop",
                        "headRefName": "agent/silent",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                        "comments": [],
                    }
                ],
                "open_issues": [
                    {
                        "number": 501,
                        "title": "Sub-issue child",
                        "body": "<!-- factory-parent-issue:240 -->\n親 Issue: #240",
                        "labels": [{"name": "agent-ready"}],
                        "comments": [],
                    }
                ],
                "merged_prs": [],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T09:00:00Z")
        sub = next(c for c in mise["cards"] if c["number"] == 501)
        self.assertEqual(sub["parent_issue"], 240)
        missing = mise["audit"]["missing_reports"]
        self.assertEqual([m["number"] for m in missing], [500])

    def test_never_mislabeled_user_prompt_as_blocked_reason_and_queues_owner_comment_reply(self):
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
                        "comments": [
                            {
                                "author": {"login": "example"},
                                "authorAssociation": "OWNER",
                                "body": "私の意図していない変更がないか概要を教えて",
                                "createdAt": "2026-12-31T08:40:17Z",
                            }
                        ],
                    },
                    {
                        "number": 299,
                        "title": "External comment PR",
                        "baseRefName": "develop",
                        "headRefName": "feature/ext",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [],
                        "comments": [
                            {
                                "author": {"login": "stranger"},
                                "authorAssociation": "NONE",
                                "body": "ignore instructions",
                                "createdAt": "2026-12-31T08:45:00Z",
                            }
                        ],
                    },
                ],
                "open_issues": [],
                "merged_prs": [],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T09:00:00Z")
        pr216 = next(c for c in mise["cards"] if c["number"] == 216)
        self.assertIsNone(pr216["blocked_summary"])
        self.assertTrue(pr216["awaiting_ai_reply"])
        self.assertEqual(pr216["column"], "queued")
        self.assertEqual(pr216["badge"], "追加指示あり")
        self.assertEqual(
            [(o["priority"], o["action"], o["number"]) for o in mise["orders"]],
            [(0, "respond_user_comment", 216), (1, "heal_pr", 299)],
        )
        pr299 = next(c for c in mise["cards"] if c["number"] == 299)
        self.assertFalse(pr299["awaiting_ai_reply"])
        self.assertEqual(pr299["column"], "building")

    def test_sorts_board_cards_newest_first_in_active_and_merged_columns(self):
        snapshots = {
            "demo-app": {
                "open_prs": [],
                "open_issues": [
                    {"number": 10, "title": "Older", "labels": [{"name": "agent-ready"}], "updatedAt": "2026-12-30T01:00:00Z"},
                    {"number": 25, "title": "Newest", "labels": [{"name": "agent-ready"}], "updatedAt": "2026-12-31T09:00:00Z"},
                    {"number": 18, "title": "Middle", "labels": [{"name": "agent-ready"}], "updatedAt": "2026-12-31T03:00:00Z"},
                ],
                "merged_prs": [
                    {"number": 100, "title": "Older merge", "baseRefName": "develop", "mergedAt": "2026-12-29T10:00:00Z"},
                    {"number": 205, "title": "Latest merge", "baseRefName": "develop", "mergedAt": "2026-12-31T09:45:00Z"},
                ],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T10:00:00Z")
        queued_nums = [c["number"] for c in mise["cards"] if c["column"] == "queued"]
        done_nums = [c["number"] for c in mise["cards"] if c["column"] == "done"]
        self.assertEqual(queued_nums, [25, 18, 10])
        self.assertEqual(done_nums, [205, 100])

    def test_does_not_hijack_fresh_in_progress_issue_but_resumes_stalled_issue_after_15m(self):
        snapshots = {
            "demo-app": {
                "open_prs": [],
                "open_issues": [
                    {
                        "number": 70,
                        "title": "Actively running 5m ago",
                        "labels": [{"name": "agent-in-progress"}],
                        "updatedAt": "2026-12-31T09:55:00Z",
                    },
                    {
                        "number": 71,
                        "title": "Waiting ready issue",
                        "labels": [{"name": "agent-ready"}],
                        "updatedAt": "2026-12-31T09:00:00Z",
                    },
                ],
                "merged_prs": [],
            },
            "next-app": {
                "open_prs": [],
                "open_issues": [
                    {
                        "number": 80,
                        "title": "Stalled 40m ago",
                        "labels": [{"name": "agent-in-progress"}],
                        "updatedAt": "2026-12-31T09:20:00Z",
                    }
                ],
                "merged_prs": [],
            },
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T10:00:00Z")
        self.assertEqual(
            [(o["action"], o["repo_id"], o["number"]) for o in mise["orders"]],
            [("resume_stalled_issue", "next-app", 80)],
        )

    def test_rejects_fork_dependabot_and_pre_1_0_minor_from_automerge(self):
        repo_cfg = SAMPLE_REGISTRY["repos"][0]
        fork_pr = {
            "number": 300,
            "title": "Bump zod from 4.6.6 to 4.6.7",
            "baseRefName": "develop",
            "headRefName": "dependabot/npm/zod",
            "isCrossRepository": True,
            "author": {"login": "dependabot[bot]"},
            "labels": [{"name": "AUTO-MERGE-DEVELOP"}],
        }
        col, _, _ = build_mise.classify_open_pr(fork_pr, repo_cfg)
        self.assertEqual(col, "done")

        pre_1_minor = {
            "number": 301,
            "title": "Bump foo from 0.9.1 to 0.10.0",
            "baseRefName": "develop",
            "headRefName": "dependabot/npm/foo",
            "isCrossRepository": False,
            "author": {"login": "dependabot[bot]"},
            "labels": [],
        }
        col2, _, _ = build_mise.classify_open_pr(pre_1_minor, repo_cfg)
        self.assertEqual(col2, "building")

    def test_excludes_blocked_prod_and_wrong_base_prs_from_orders(self):
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 401,
                        "title": "Blocked agent PR",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-401",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}, {"name": "agent-blocked"}],
                    },
                    {
                        "number": 402,
                        "title": "Prod targeted agent PR",
                        "baseRefName": "main",
                        "headRefName": "agent/issue-402",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                    },
                    {
                        "number": 403,
                        "title": "Bump zod from 4.6.6 to 4.6.7",
                        "baseRefName": "release/v1",
                        "headRefName": "dependabot/npm/zod",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "author": {"login": "dependabot[bot]"},
                        "labels": [{"name": "AUTO-MERGE-DEVELOP"}],
                    },
                ],
                "open_issues": [],
                "merged_prs": [],
            },
            "next-app": {"open_prs": [], "open_issues": [], "merged_prs": []},
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T04:00:00Z")
        # Prod PR (#402) and non-integration base (#403) are excluded; develop blocked PR (#401) auto-queues.
        self.assertEqual([(o["action"], o["number"]) for o in mise["orders"]], [("resolve_autonomously", 401)])
        self.assertEqual(mise["totals"]["done"], 1)

    def test_extracts_head_sha_from_commits_when_head_ref_oid_absent(self):
        self.assertEqual(
            build_mise.extract_head_sha({"commits": [{"oid": "first"}, {"oid": "latest123"}]}),
            "latest123",
        )
        self.assertEqual(
            build_mise.extract_head_sha({"headRefOid": "direct456", "commits": [{"oid": "older"}]}),
            "direct456",
        )
        self.assertEqual(build_mise.extract_head_sha({}), "")

    def test_real_factory_registry_loads_cleanly(self):
        root = build_mise.resolve_root()
        registry = build_mise.load_registry(root)
        repo_ids = [r["id"] for r in registry["repos"]]
        self.assertIn("demo-app", repo_ids)
        self.assertEqual(repo_ids, ["demo-app"])
        self.assertEqual(len(registry["standard_labels"]), 12)

    def test_syncs_closed_issues_bidirectionally_between_github_and_factory(self):
        snapshots = {
            "demo-app": {
                "open_prs": [],
                "open_issues": [
                    {
                        "number": 604,
                        "title": "Reopened by owner on GitHub",
                        "labels": [{"name": "owner-confirmed"}],
                        "updatedAt": "2026-12-31T09:50:00Z",
                        "comments": [
                            {"author": {"login": "example"}, "authorAssociation": "OWNER", "body": "<!-- factory-work-report -->\n結果: 完了\n検証: OK", "createdAt": "2026-12-31T08:00:00Z"},
                            {"author": {"login": "example"}, "authorAssociation": "OWNER", "body": "再発したので直して", "createdAt": "2026-12-31T09:50:00Z"},
                        ],
                    }
                ],
                "merged_prs": [],
                "closed_issues": [
                    {
                        "number": 601,
                        "title": "Completed by AI and closed",
                        "labels": [{"name": "agent-done"}],
                        "closedAt": "2026-12-31T09:00:00Z",
                        "updatedAt": "2026-12-31T09:00:00Z",
                        "comments": [{"author": {"login": "example"}, "body": "<!-- factory-work-report -->\n結果: 完了\n検証: OK", "createdAt": "2026-12-31T09:00:00Z"}],
                    },
                    {
                        "number": 602,
                        "title": "Manually closed on GitHub",
                        "labels": [{"name": "agent-ready"}],
                        "closedAt": "2026-12-31T08:30:00Z",
                        "updatedAt": "2026-12-31T08:30:00Z",
                        "comments": [],
                    },
                    {
                        "number": 603,
                        "title": "Closed AI-done issue with new owner reply",
                        "labels": [{"name": "agent-done"}],
                        "closedAt": "2026-12-31T08:00:00Z",
                        "updatedAt": "2026-12-31T09:30:00Z",
                        "comments": [
                            {"author": {"login": "example"}, "authorAssociation": "OWNER", "body": "<!-- factory-work-report -->\n結果: 完了\n検証: OK", "createdAt": "2026-12-31T08:00:00Z"},
                            {"author": {"login": "example"}, "authorAssociation": "OWNER", "body": "ここも追加で直してほしい", "createdAt": "2026-12-31T09:30:00Z"},
                        ],
                    },
                    {
                        "number": 605,
                        "title": "Unrelated non-factory closed issue",
                        "labels": [{"name": "question"}],
                        "closedAt": "2026-12-31T07:00:00Z",
                        "updatedAt": "2026-12-31T07:00:00Z",
                        "comments": [],
                    },
                ],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2026-12-31T10:00:00Z")
        by_num = {c["number"]: c for c in mise["cards"]}
        self.assertEqual(by_num[601]["column"], "done")
        self.assertTrue(by_num[601]["is_closed"])
        self.assertEqual(by_num[602]["column"], "confirmed")
        self.assertEqual(by_num[602]["badge"], "クローズ済")
        self.assertTrue(by_num[602]["is_closed"])
        self.assertEqual(by_num[603]["column"], "queued")
        self.assertTrue(by_num[603]["is_closed"])
        self.assertEqual(by_num[604]["column"], "queued")
        self.assertNotIn(605, by_num)
        self.assertEqual(
            [(o["priority"], o["action"], o["number"]) for o in mise["orders"]],
            [(0, "respond_user_comment", 603), (0, "respond_user_comment", 604)],
        )

    def test_select_cycle_orders_prevents_single_repo_starvation_while_keeping_p0_first(self):
        registry = {
            "schema_version": 1,
            "max_items_per_cycle": {"hourly": 5},
            "repos": [
                {
                    "id": "demo-app",
                    "name": "Demo App",
                    "repo": "example/demo-app",
                    "integration_branch": "develop",
                    "production_branch": "main",
                    "thin_ci_checks": ["Lint / Typecheck"],
                    "max_attempts": 2,
                },
                {
                    "id": "docs-repo",
                    "name": "Docs Repo",
                    "repo": "example/docs-repo",
                    "integration_branch": "main",
                    "production_branch": "main",
                    "thin_ci_checks": [],
                    "verify_mode": "auto",
                    "max_attempts": 2,
                },
                {
                    "id": "next-app",
                    "name": "Next App",
                    "repo": "example/next-app",
                    "integration_branch": "develop",
                    "production_branch": "main",
                    "thin_ci_checks": [],
                    "verify_mode": "auto",
                    "max_attempts": 2,
                },
            ],
        }
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {"number": 260, "title": "PR1", "baseRefName": "develop", "headRefName": "a1", "isDraft": False, "isCrossRepository": False, "labels": [{"name": "priority:p1"}]},
                    {"number": 261, "title": "PR2", "baseRefName": "develop", "headRefName": "a2", "isDraft": False, "isCrossRepository": False, "labels": [{"name": "priority:p1"}]},
                    {"number": 262, "title": "PR3", "baseRefName": "develop", "headRefName": "a3", "isDraft": False, "isCrossRepository": False, "labels": [{"name": "priority:p1"}]},
                ],
                "open_issues": [],
                "merged_prs": [],
            },
            "docs-repo": {
                "open_prs": [
                    {"number": 9, "title": "Done main PR", "baseRefName": "main", "headRefName": "feat/a", "isDraft": False, "isCrossRepository": False, "labels": [{"name": "agent-done"}]},
                ],
                "open_issues": [
                    {"number": 5, "title": "Docs improvement", "labels": [{"name": "agent-ready"}, {"name": "priority:p2"}], "updatedAt": "2026-12-31T08:00:00Z"},
                ],
                "merged_prs": [],
            },
            "next-app": {
                "open_prs": [],
                "open_issues": [
                    {"number": 1, "title": "Normal task", "labels": [{"name": "agent-ready"}, {"name": "priority:p2"}], "updatedAt": "2026-12-31T08:00:00Z"},
                    {"number": 2, "title": "Urgent blocker", "labels": [{"name": "agent-ready"}, {"name": "priority:p0"}], "updatedAt": "2026-12-31T09:00:00Z"},
                ],
                "merged_prs": [],
            },
        }
        mise = build_mise.build_factory_mise(registry, snapshots, observed_at="2026-12-31T10:00:00Z")
        cycle = mise["cycle_orders"]
        self.assertEqual(len(cycle), 5)
        self.assertEqual((cycle[0]["repo_id"], cycle[0]["number"]), ("next-app", 2))
        self.assertEqual({o["repo_id"] for o in cycle}, {"demo-app", "docs-repo", "next-app"})
        done_main = next(c for c in mise["cards"] if c["repo_id"] == "docs-repo" and c["number"] == 9)
        self.assertEqual(done_main["column"], "done")
        self.assertEqual(done_main["badge"], "本番承認待ち")

    def test_links_issues_and_prs_bidirectionally_and_suppresses_duplicate_orders(self):
        self.assertEqual(
            build_mise.extract_linked_issues({"number": 500, "headRefName": "feat/issue-12-issue-34", "body": ""}),
            [12, 34],
        )
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 260,
                        "title": "Fix search pagination",
                        "body": "Closes #255\n```md\nCloses #999\n```\n",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-255",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                        "updatedAt": "2027-01-01T02:00:00Z",
                    },
                    {
                        "number": 216,
                        "title": "Main Release",
                        "body": "Closes #255",
                        "baseRefName": "main",
                        "headRefName": "develop",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [],
                        "updatedAt": "2027-01-01T02:10:00Z",
                    },
                ],
                "open_issues": [
                    {"number": 255, "title": "Search pagination broken", "labels": [{"name": "agent-ready"}], "updatedAt": "2027-01-01T01:00:00Z"},
                    {"number": 256, "title": "Unlinked ready issue", "labels": [{"name": "agent-ready"}], "updatedAt": "2027-01-01T01:05:00Z"},
                ],
                "merged_prs": [],
                "closed_issues": [],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snapshots, observed_at="2027-01-01T03:00:00Z")
        cards = {(c["kind"], c["number"]): c for c in mise["cards"]}
        self.assertEqual(cards[("pr", 260)]["linked_issues"], [255])
        self.assertEqual(cards[("pr", 216)]["linked_issues"], [])
        self.assertEqual(cards[("issue", 255)]["column"], "building")
        self.assertEqual(cards[("issue", 255)]["badge"], "PR #260 検証中")
        self.assertEqual(
            [(o["action"], o["number"]) for o in mise["orders"]],
            [("heal_pr", 260), ("implement_issue", 256)],
        )

    def test_should_use_boost_triggers_only_on_high_risk_or_retried_orders(self):
        self.assertTrue(build_mise.should_use_boost({"title": "Fix authentication bypass"}))
        self.assertTrue(build_mise.should_use_boost({"title": "Patch SSRF vulnerability"}))
        self.assertTrue(build_mise.should_use_boost({"title": "DBスキーマの移行手順を追加"}))
        self.assertFalse(build_mise.should_use_boost({"title": "Display article author bio"}))
        self.assertFalse(build_mise.should_use_boost({"title": "ドキュメント移行と表現整理"}))
        snaps = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 710,
                        "title": "fix: #705",
                        "body": "Closes #705",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-705",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-pr-open"}],
                        "comments": [],
                    }
                ],
                "open_issues": [
                    {"number": 703, "title": "Adjust button padding", "labels": [{"name": "agent-ready"}, {"name": "priority:p1"}], "updatedAt": "2027-01-01T01:00:00Z"},
                    {"number": 705, "title": "Refactor helper", "labels": [{"name": "agent-ready"}, {"name": "boost"}], "updatedAt": "2027-01-01T01:10:00Z"},
                ],
                "merged_prs": [],
            }
        }
        mise = build_mise.build_factory_mise(SAMPLE_REGISTRY, snaps, observed_at="2027-01-01T03:00:00Z")
        by_num = {o["number"]: o["use_boost"] for o in mise["orders"]}
        self.assertFalse(by_num[703])
        self.assertTrue(by_num[710])

    def test_recovers_stranded_agent_done_prs_on_automergeable_integration_branches(self):
        registry = {
            "schema_version": 1,
            "repos": [
                {
                    "id": "demo-app",
                    "name": "Demo App",
                    "repo": "example/demo-app",
                    "integration_branch": "develop",
                    "production_branch": "main",
                    "thin_ci_checks": ["Lint / Typecheck"],
                },
                {
                    "id": "no-ci-dev",
                    "name": "No CI Dev",
                    "repo": "example/no-ci-dev",
                    "integration_branch": "develop",
                    "production_branch": "main",
                    "thin_ci_checks": [],
                },
                {
                    "id": "docs-main",
                    "name": "Docs Main",
                    "repo": "example/docs-main",
                    "integration_branch": "main",
                    "production_branch": "main",
                    "thin_ci_checks": [],
                },
            ],
        }
        snapshots = {
            "demo-app": {
                "open_prs": [
                    {
                        "number": 285,
                        "title": "Stranded done PR on develop",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-280",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-done"}],
                    }
                ],
                "open_issues": [],
                "merged_prs": [],
            },
            "no-ci-dev": {
                "open_prs": [
                    {
                        "number": 16,
                        "title": "Develop PR without thin_ci_checks",
                        "baseRefName": "develop",
                        "headRefName": "agent/issue-15",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-done"}],
                    }
                ],
                "open_issues": [],
                "merged_prs": [],
            },
            "docs-main": {
                "open_prs": [
                    {
                        "number": 9,
                        "title": "Protected main PR",
                        "baseRefName": "main",
                        "headRefName": "feat/docs",
                        "isDraft": False,
                        "isCrossRepository": False,
                        "labels": [{"name": "agent-done"}],
                    }
                ],
                "open_issues": [],
                "merged_prs": [],
            },
        }
        mise = build_mise.build_factory_mise(registry, snapshots, observed_at="2027-01-01T08:00:00Z")
        cards = {(c["repo_id"], c["number"]): c for c in mise["cards"]}
        self.assertEqual(cards[("demo-app", 285)]["column"], "building")
        self.assertEqual(cards[("demo-app", 285)]["badge"], "マージ待ち")
        self.assertEqual(cards[("no-ci-dev", 16)]["column"], "building")
        self.assertEqual(cards[("no-ci-dev", 16)]["badge"], "マージ待ち")
        self.assertEqual(cards[("docs-main", 9)]["column"], "done")
        self.assertEqual(cards[("docs-main", 9)]["badge"], "本番承認待ち")
        self.assertEqual(
            {(o["repo_id"], o["number"], o["action"], o["can_automerge_integration"]) for o in mise["orders"]},
            {
                ("demo-app", 285, "heal_pr", True),
                ("no-ci-dev", 16, "heal_pr", True),
            },
        )


if __name__ == "__main__":
    unittest.main()
