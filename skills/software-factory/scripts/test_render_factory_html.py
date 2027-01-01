#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/render_factory_html.py."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_factory_html  # noqa: E402


class RenderFactoryHtmlTests(unittest.TestCase):
    def sample_mise(self):
        return {
            "schema_version": 1,
            "observed_at": "2026-12-31T04:40:00Z",
            "totals": {"queued": 1, "building": 1, "done": 1, "confirmed": 0},
            "repos": [
                {"id": "demo-app", "name": "Demo App", "repo": "example/demo-app", "cadence": "hourly", "integration_branch": "develop", "production_branch": "main", "counts": {"queued": 1, "building": 1, "done": 1, "confirmed": 0}}
            ],
            "orders": [{"priority": 3, "action": "implement_issue", "repo_id": "demo-app", "number": 10, "title": "Sample </script><img onerror=alert(1)>"}],
            "cards": [{"kind": "issue", "repo_id": "demo-app", "repo": "example/demo-app", "number": 10, "id": "I#10", "column": "queued", "title": "Sample </script><img onerror=alert(1)>", "branch": "issue -> develop", "badge": "agent-ready", "badge_tone": "success", "attempts": 0, "is_dependabot": False, "url": "https://example.invalid/example/demo-app/issues/10"}],
            "model_usage": {
                "provider": "Antigravity",
                "plan": "Ultra",
                "status": "ok",
                "signed_in": True,
                "command": "agy usage --json",
                "observed_at": "2026-12-31T04:40:00Z",
                "credits": 100,
                "windows": [{"label": "Gemini Pro (5h)", "remaining_percent": 82, "used_percent": 18, "resets_at": "2h", "tone": "success"}],
                "note": "Quota </script><img onerror=alert(1)>",
            },
            "lifecycle": {
                "available": True,
                "dry_run": True,
                "scanned": 2,
                "active_running": 1,
                "protected": 0,
                "archived": [],
                "deleted": [],
                "skipped_count": 2,
            },
        }

    def test_escapes_script_closing_tags_in_embedded_json(self):
        html = render_factory_html.render_html(self.sample_mise(), mode="generative-ui")
        self.assertIn("tailwindcss.min.js", html)
        self.assertNotIn("</script><img", html)
        self.assertIn("\\u003c/script\\u003e", html)

    def test_light_and_dark_theme_switching_and_header_controls(self):
        html = render_factory_html.render_html(self.sample_mise(), mode="generative-ui")
        self.assertIn('[data-theme="light"]', html)
        self.assertIn('[data-theme="dark"]', html)
        self.assertIn('id="btn-theme"', html)
        self.assertIn('id="hdr-usage-chip"', html)
        self.assertIn('id="hdr-gc-chip"', html)
        self.assertIn('id="btn-toggle-project"', html)
        self.assertIn('id="new-project-name"', html)
        self.assertNotIn('id="mobile-usage-card"', html)
        self.assertNotIn("Claude Code", html)
        self.assertNotIn("Codex", html)

    def test_mcp_app_mode_exposes_all_controls_and_security_guards(self):
        html = render_factory_html.render_html(self.sample_mise(), mode="mcp-app")
        self.assertNotIn("tailwindcss.min.js", html)
        self.assertIn("ui/initialize", html)
        self.assertIn("refresh_factory", html)
        self.assertIn("refresh_usage", html)
        self.assertIn("create_project", html)
        self.assertIn("connect_repo", html)
        self.assertIn("list_available_repos", html)
        self.assertIn('id="tab-proj-connect"', html)
        self.assertIn('id="tab-proj-create"', html)
        self.assertIn('id="connect-repo-input"', html)
        self.assertIn('id="connect-repo-select"', html)
        self.assertIn('id="btn-connect-repo"', html)
        self.assertIn('querySelectorAll(".tab-btn[data-tab]")', html)
        self.assertNotIn('querySelectorAll(".tab-btn")', html)
        self.assertIn("run_lifecycle_gc", html)
        self.assertIn("create_ready_issue", html)
        self.assertIn("set_item_priority", html)
        self.assertIn("issue-priority", html)
        self.assertIn("blocked-box", html)
        self.assertIn("thread-box", html)
        self.assertIn("buildSummaryBox", html)
        self.assertIn("概要・論点", html)
        self.assertIn("方針を返信", html)
        self.assertIn("buildLinkedPills", html)
        self.assertIn("buildLinkedBox", html)
        self.assertIn("連動する PR / Issue", html)
        self.assertIn("card-linked-highlight", html)
        self.assertIn("linked_targets", html)
        self.assertIn("linked_numbers", html)
        self.assertIn("buildThreadBox", html)
        self.assertIn("buildVisualStrip", html)
        self.assertIn("visual-thumb", html)
        self.assertIn("leak-alert-banner", html)
        self.assertIn("map-recent-reports", html)
        self.assertIn('id="status-filters"', html)
        self.assertIn("AI応答待ち", html)
        self.assertIn("置き去り再投入", html)
        self.assertIn("やりとり", html)
        self.assertIn("post_comment", html)
        self.assertIn("確認済みにする", html)
        self.assertIn("再開して作業待ちへ", html)
        self.assertIn("Issueをクローズ", html)
        self.assertIn("追加修正を依頼", html)
        self.assertIn("作業待ち", html)
        self.assertIn("作業中", html)
        self.assertIn("確認済み", html)
        self.assertIn("ui/message", html)
        self.assertIn("if (hostCanMessage) renderAll();", html)
        self.assertIn("会話送信に未対応の画面です", html)
        self.assertIn("active && !prefersReducedMotion()", html)
        self.assertIn("merged-limit-select", html)
        self.assertIn("完了・確認済み表示", html)
        self.assertIn('(col.id === "done" || col.id === "confirmed") ? fullList.slice(0, mergedLimit)', html)
        self.assertIn('renderDonePanel("map-needs-action", mergedLimit)', html)
        self.assertIn('id="issue-body"', html)
        self.assertIn('rows="3"', html)
        self.assertIn("factory-graph-collapsed", html)
        self.assertIn("最優先", html)
        self.assertIn("Asia/Tokyo", html)
        self.assertIn("toast-host", html)
        self.assertIn("cubic-bezier(0.23, 1, 0.32, 1)", html)
        self.assertIn("resolveCardStyle", html)
        self.assertIn("card-tone-error", html)
        self.assertIn("card-tone-teal", html)
        self.assertIn("card-tone-violet", html)
        self.assertIn("card-color-legend", html)
        self.assertNotIn('+ " UTC"', html)
        self.assertLess(html.index('id="detail-drawer"'), html.index('id="kanban-grid"'))
        self.assertLess(html.index('id="issue-bar"'), html.index('id="view-map"'))
        self.assertIn('<section id="issue-bar" class="card"', html)
        self.assertIn('<div id="issue-bar-body" class="stack">', html)
        self.assertIn('id="btn-collapse-issue" type="button" aria-expanded="true"', html)


if __name__ == "__main__":
    unittest.main()
