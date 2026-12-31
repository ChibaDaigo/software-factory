#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/post_work_report.py."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import post_work_report  # noqa: E402


class PostWorkReportTests(unittest.TestCase):
    def test_formats_concise_report_omitting_empty_optional_fields(self):
        body = post_work_report.format_work_report(
            result="ラベル付与の HTTP 422 を JSON 入力方式へ修正",
            verification="単体 5/5・nits 0 件・リポジトリ検査 38/38 通過",
        )
        self.assertIn("<!-- factory-work-report -->", body)
        self.assertIn("結果: ラベル付与の HTTP 422 を JSON 入力方式へ修正", body)
        self.assertIn("検証: 単体 5/5・nits 0 件・リポジトリ検査 38/38 通過", body)
        self.assertNotIn("要確認:", body)
        self.assertNotIn("次の対応:", body)

    def test_includes_attention_and_action_and_strips_comment_injection(self):
        body = post_work_report.format_work_report(
            result="認証トークンの更新処理を修正 <!-- hidden -->",
            verification="単体・結合テスト通過",
            attention="本番環境での再ログインが1回必要",
            action="MCP サーバーを再読み込みして確認",
        )
        self.assertNotIn("<!-- hidden -->", body)
        self.assertIn("要確認: 本番環境での再ログインが1回必要", body)
        self.assertIn("次の対応: MCP サーバーを再読み込みして確認", body)

    def test_rejects_empty_result_unregistered_repo_and_invalid_number(self):
        with self.assertRaises(ValueError):
            post_work_report.format_work_report(result="   ", verification="ok")
        with self.assertRaises(ValueError):
            post_work_report.post_work_report("unknown-repo", 10, result="done", verification="ok")
        with self.assertRaises(ValueError):
            post_work_report.post_work_report("demo-app", 0, result="done", verification="ok")

    def test_attaches_safe_visual_artifacts_and_rejects_unsafe_schemes(self):
        body = post_work_report.format_work_report(
            result="ライトモードの配色を刷新",
            verification="UI 確認と単体テスト通過",
            visuals=[
                "変更後UI|https://example.invalid/after.png",
                "操作動画|https://example.invalid/demo.webm",
                "HTML比較|/tmp/preview.html",
            ],
        )
        self.assertIn("見た目: ![変更後UI](https://example.invalid/after.png)", body)
        self.assertIn("見た目: [操作動画](https://example.invalid/demo.webm)", body)
        self.assertIn("見た目: [HTML比較](file:///tmp/preview.html)", body)

        with self.assertRaises(ValueError):
            post_work_report.format_work_report(
                result="test", verification="ok", visuals=["xss|javascript:alert(1)"]
            )
        with self.assertRaises(ValueError):
            post_work_report.format_work_report(
                result="test", verification="ok", visuals=["tab|https://example.invalid/a\tb.png"]
            )

    def test_mark_blocked_posts_3line_summary_and_syncs_agent_blocked_label(self):
        calls = []

        def fake_runner(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            return subprocess.CompletedProcess(argv, 0, stdout='{"html_url": "https://example.invalid/c/1"}', stderr="")

        res = post_work_report.post_work_report(
            "demo-app",
            242,
            mark_blocked=True,
            why="次フェーズ前に5項目の仕様確定が必要",
            tried="既存構成と課題3点を整理済み",
            ask="5項目の確定と課題3点の別チケット化可否",
            runner=fake_runner,
        )
        self.assertTrue(res["marked_blocked"])
        self.assertIn("<!-- factory-blocked-summary -->", res["body"])
        self.assertIn("repos/example/demo-app/issues/242/comments", calls[0][0])
        self.assertTrue(any(payload == '{"labels": ["agent-blocked"]}' for _, payload in calls))
        self.assertTrue(any("DELETE" in argv and "agent-pr-open" in " ".join(argv) for argv, _ in calls))

        calls.clear()
        done_res = post_work_report.post_work_report(
            "demo-app",
            243,
            result="調査と提案まとめを完了",
            verification="証跡確認済み",
            mark_done=True,
            runner=fake_runner,
        )
        self.assertTrue(done_res["marked_done"])
        self.assertTrue(done_res["closed_issue"])
        self.assertTrue(any(payload == '{"labels": ["agent-done"]}' for _, payload in calls))
        self.assertTrue(any("DELETE" in argv and "agent-in-progress" in " ".join(argv) for argv, _ in calls))
        self.assertTrue(
            any(
                "PATCH" in argv
                and "repos/example/demo-app/issues/243" in " ".join(argv)
                and '"state": "closed"' in (payload or "")
                for argv, payload in calls
            )
        )

        calls.clear()
        keep_open = post_work_report.post_work_report(
            "demo-app", 244, result="完了だがオープン維持", verification="OK", mark_done=True, close_issue=False, runner=fake_runner
        )
        self.assertFalse(keep_open["closed_issue"])
        self.assertFalse(any("PATCH" in argv for argv, _ in calls))

        def pr_runner(argv, **kwargs):
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"number": 245, "pull_request": {"url": "https://example.invalid/pr/245"}}', stderr=""
            )

        with self.assertRaises(ValueError):
            post_work_report.post_work_report("demo-app", 245, result="完了", verification="OK", mark_done=True, runner=pr_runner)

    def test_verify_handoff_fails_when_in_progress_or_missing_report_and_passes_when_reported(self):
        def bad_runner(argv, **kwargs):
            if "comments" in " ".join(argv):
                return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")
            return subprocess.CompletedProcess(
                argv, 0, stdout=json.dumps({"state": "open", "labels": [{"name": "agent-in-progress"}]}), stderr=""
            )

        bad = post_work_report.verify_handoff("demo-app", 242, runner=bad_runner)
        self.assertFalse(bad["ok"])
        self.assertEqual(len(bad["problems"]), 2)

        def good_runner(argv, **kwargs):
            if "comments" in " ".join(argv):
                return subprocess.CompletedProcess(
                    argv, 0, stdout=json.dumps([{"body": "<!-- factory-blocked-summary -->\n停止理由: 確認待ち"}]), stderr=""
                )
            return subprocess.CompletedProcess(
                argv, 0, stdout=json.dumps({"state": "open", "labels": [{"name": "agent-blocked"}]}), stderr=""
            )

        good = post_work_report.verify_handoff("demo-app", 242, runner=good_runner)
        self.assertTrue(good["ok"])
        self.assertEqual(good["problems"], [])

    def test_merge_and_report_develop_enforces_safety_guards_and_merges_when_ci_passes(self):
        def make_runner(base_ref="develop", head_repo="example/demo-app", sha="abc123", ci_ok=True):
            calls = []

            def runner(argv, **kwargs):
                calls.append((argv, kwargs.get("input")))
                joined = " ".join(argv)
                if "pulls/242/merge" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout='{"merged": true}', stderr="")
                if "pulls/242" in joined:
                    return subprocess.CompletedProcess(
                        argv,
                        0,
                        stdout=json.dumps({
                            "base": {"ref": base_ref, "repo": {"full_name": "example/demo-app"}},
                            "head": {"sha": sha, "repo": {"full_name": head_repo}},
                        }),
                        stderr="",
                    )
                if "check-runs" in joined:
                    checks = [
                        {"name": "Lint / Typecheck", "status": "completed", "conclusion": "success" if ci_ok else "failure"},
                        {"name": "semgrep (SAST)", "status": "completed", "conclusion": "success"},
                        {"name": "gitleaks (secret scan)", "status": "completed", "conclusion": "success"},
                        {"name": "License Check (production dependencies)", "status": "completed", "conclusion": "success"},
                    ]
                    return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"check_runs": checks}), stderr="")
                return subprocess.CompletedProcess(
                    argv, 0, stdout='{"html_url": "https://example.invalid/example/demo-app/pull/242#c1"}', stderr=""
                )

            return calls, runner

        # Production branch must be rejected
        _, prod_runner = make_runner(base_ref="main")
        with self.assertRaises(ValueError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "res", "ver", runner=prod_runner)

        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "templates").mkdir(parents=True)
            (tmp_root / "templates" / "factory-registry.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "repos": [{
                        "id": "main-only",
                        "name": "Main Only",
                        "repo": "example/demo-app",
                        "integration_branch": "main",
                        "production_branch": "main",
                        "thin_ci_checks": ["Lint / Typecheck"],
                    }],
                }),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                post_work_report.merge_and_report_develop(
                    "main-only", 242, "abc123", "res", "ver", root=tmp_root, runner=prod_runner
                )

        # Fork PR must be rejected
        _, fork_runner = make_runner(head_repo="attacker/demo-app")
        with self.assertRaises(ValueError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "res", "ver", runner=fork_runner)

        # Failing Thin CI must be rejected
        _, fail_ci_runner = make_runner(ci_ok=False)
        with self.assertRaises(RuntimeError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "res", "ver", runner=fail_ci_runner)

        # Draft PR and SHA mismatch and invalid report args before merge must all be rejected
        def draft_runner(argv, **kwargs):
            return subprocess.CompletedProcess(
                argv, 0, stdout=json.dumps({"state": "open", "draft": True, "base": {"ref": "develop"}, "head": {"sha": "abc123"}}), stderr=""
            )

        with self.assertRaises(ValueError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "res", "ver", runner=draft_runner)

        bad_calls, bad_arg_runner = make_runner()
        with self.assertRaises(ValueError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "   ", "ver", runner=bad_arg_runner)
        self.assertEqual(bad_calls, [])

        # Duplicate check-run where newer id failed must be rejected even if older id succeeded
        def rerun_fail_runner(argv, **kwargs):
            joined = " ".join(argv)
            if "check-runs" in joined:
                checks = [
                    {"id": 200, "name": "Lint / Typecheck", "status": "completed", "conclusion": "failure"},
                    {"id": 100, "name": "Lint / Typecheck", "status": "completed", "conclusion": "success"},
                    {"id": 101, "name": "semgrep (SAST)", "status": "completed", "conclusion": "success"},
                    {"id": 102, "name": "gitleaks (secret scan)", "status": "completed", "conclusion": "success"},
                    {"id": 103, "name": "License Check (production dependencies)", "status": "completed", "conclusion": "success"},
                ]
                return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"total_count": 5, "check_runs": checks}), stderr="")
            return make_runner()[1](argv, **kwargs)

        with self.assertRaises(RuntimeError):
            post_work_report.merge_and_report_develop("demo-app", 242, "abc123", "res", "ver", runner=rerun_fail_runner)

        def make_linked_runner():
            linked_calls = []

            def runner(argv, **kwargs):
                linked_calls.append((argv, kwargs.get("input")))
                joined = " ".join(argv)
                if "pulls/242/merge" in joined:
                    return subprocess.CompletedProcess(argv, 0, stdout='{"merged": true}', stderr="")
                if "pulls/242" in joined:
                    return subprocess.CompletedProcess(
                        argv,
                        0,
                        stdout=json.dumps({
                            "body": "Summary\nCloses #101\nFixes #102\nResolves #404\nCloses #245\n```md\nCloses #999\n```\nRefs other/repo#55",
                            "base": {"ref": "develop", "repo": {"full_name": "example/demo-app"}},
                            "head": {"sha": "abc123", "repo": {"full_name": "example/demo-app"}},
                        }),
                        stderr="",
                    )
                if "issues/404" in joined and "-X" not in argv:
                    return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 404: Not Found")
                if "issues/245" in joined and "-X" not in argv:
                    return subprocess.CompletedProcess(
                        argv, 0, stdout='{"number": 245, "pull_request": {"url": "https://example.invalid/pr/245"}}', stderr=""
                    )
                if "check-runs" in joined:
                    checks = [
                        {"name": "Lint / Typecheck", "status": "completed", "conclusion": "success"},
                        {"name": "semgrep (SAST)", "status": "completed", "conclusion": "success"},
                        {"name": "gitleaks (secret scan)", "status": "completed", "conclusion": "success"},
                        {"name": "License Check (production dependencies)", "status": "completed", "conclusion": "success"},
                    ]
                    return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"check_runs": checks}), stderr="")
                return subprocess.CompletedProcess(
                    argv, 0, stdout='{"html_url": "https://example.invalid/example/demo-app/issues/101#c1"}', stderr=""
                )

            return linked_calls, runner

        calls, ok_runner = make_linked_runner()
        merged = post_work_report.merge_and_report_develop(
            "demo-app", 242, "abc123", "チュートリアル画面を実装", "全テスト・薄いCI通過", closes_issues=[103], runner=ok_runner
        )
        self.assertTrue(merged["merged"])
        self.assertEqual(merged["closed_issues"], [101, 102, 103])
        self.assertEqual({s["number"] for s in merged["skipped_issues"]}, {245, 404})
        self.assertTrue(any("pulls/242/merge" in " ".join(a) and '"sha": "abc123"' in (i or "") for a, i in calls))
        self.assertTrue(any("issues/242/comments" in " ".join(a) and "自動マージ" in (i or "") for a, i in calls))
        self.assertTrue(any("PATCH" in a and "issues/101" in " ".join(a) and '"state": "closed"' in (i or "") for a, i in calls))

    def test_posts_via_gh_api_input_json_and_supports_dry_run(self):
        calls = []

        def fake_runner(argv, **kwargs):
            calls.append((argv, kwargs.get("input")))
            return subprocess.CompletedProcess(
                argv, 0, stdout='{"html_url": "https://example.invalid/example/demo-app/pull/241#issuecomment-1"}\n', stderr=""
            )

        dry = post_work_report.post_work_report(
            "demo-app", 241, result="ガイド3本を追加", verification="4,177 件通過", dry_run=True, runner=fake_runner
        )
        self.assertTrue(dry["dry_run"])
        self.assertEqual(calls, [])

        posted = post_work_report.post_work_report(
            "demo-app", 241, result="ガイド3本を追加", verification="4,177 件通過", dry_run=False, runner=fake_runner
        )
        self.assertFalse(posted["dry_run"])
        self.assertEqual(len(calls), 1)
        argv, payload = calls[0]
        self.assertIn("repos/example/demo-app/issues/241/comments", argv)
        self.assertIn("--input", argv)
        parsed = json.loads(payload)
        self.assertIn("<!-- factory-work-report -->", parsed["body"])
        self.assertEqual(posted["url"], "https://example.invalid/example/demo-app/pull/241#issuecomment-1")


if __name__ == "__main__":
    unittest.main()
