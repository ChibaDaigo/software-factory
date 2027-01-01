#!/usr/bin/env python3
"""Generate a CyberAgent-style 1-page Weekly Software Factory Summary across all registered repos."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import build_mise  # noqa: E402


ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")


def parse_iso_utc(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not ISO_UTC_RE.fullmatch(text):
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def fetch_weekly_snapshot(repo_full_name, limit=50):
    open_prs = build_mise.run_gh_json([
        "pr", "list", "--repo", repo_full_name, "--state", "open", "--limit", "30",
        "--json", "number,title,baseRefName,headRefName,commits,labels,isDraft,isCrossRepository,author,comments,updatedAt,url",
    ])
    open_issues = build_mise.run_gh_json([
        "issue", "list", "--repo", repo_full_name, "--state", "open", "--limit", "30",
        "--json", "number,title,labels,comments,updatedAt,url",
    ])
    merged_prs = build_mise.run_gh_json([
        "pr", "list", "--repo", repo_full_name, "--state", "merged", "--limit", str(limit),
        "--json", "number,title,baseRefName,headRefName,labels,author,mergedAt,url",
    ])
    return {"open_prs": open_prs, "open_issues": open_issues, "merged_prs": merged_prs}


def build_weekly_summary(registry, snapshots, days=7, now_utc=None):
    now = now_utc or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    mise = build_mise.build_factory_mise(registry, snapshots, observed_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"))

    repo_rows = []
    total_merged_window = 0
    total_deps_merged = 0
    total_feature_merged = 0

    for cfg in registry.get("repos", []):
        snap = snapshots.get(cfg["id"])
        if snap is None:
            continue
        merged_in_window = []
        deps_count = 0
        feature_count = 0
        for pr in snap.get("merged_prs", []):
            merged_at = parse_iso_utc(pr.get("mergedAt"))
            if merged_at is None or merged_at < cutoff:
                continue
            is_dep = build_mise.is_dependabot_pr(pr)
            if is_dep:
                deps_count += 1
            else:
                feature_count += 1
            merged_in_window.append({
                "number": pr["number"],
                "title": pr.get("title", ""),
                "base": pr.get("baseRefName", ""),
                "is_dependabot": is_dep,
                "merged_at": pr.get("mergedAt", ""),
                "url": pr.get("url", ""),
            })
        total_merged_window += len(merged_in_window)
        total_deps_merged += deps_count
        total_feature_merged += feature_count

        repo_mise = next((r for r in mise["repos"] if r["id"] == cfg["id"]), {})
        counts = repo_mise.get("counts", {})
        repo_rows.append({
            "id": cfg["id"],
            "name": cfg["name"],
            "repo": cfg["repo"],
            "merged_window_total": len(merged_in_window),
            "merged_dependabot": deps_count,
            "merged_feature": feature_count,
            "queued": counts.get("queued", 0),
            "building": counts.get("building", 0),
            "done": counts.get("done", 0),
            "confirmed": counts.get("confirmed", 0),
            "merged_items": merged_in_window,
        })

    done_cards = [
        c for c in mise["cards"]
        if c["column"] == "done"
        and (
            not c.get("is_merged")
            or (parse_iso_utc(c.get("updated_at")) is not None and parse_iso_utc(c.get("updated_at")) >= cutoff)
        )
    ]

    return {
        "schema_version": 1,
        "window_days": days,
        "period_start": cutoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "period_end": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totals": {
            "merged_window_total": total_merged_window,
            "merged_dependabot": total_deps_merged,
            "merged_feature": total_feature_merged,
            "queued": mise["totals"]["queued"],
            "building": mise["totals"]["building"],
            "done": len(done_cards),
            "confirmed": mise["totals"]["confirmed"],
        },
        "repos": repo_rows,
        "done_items": done_cards,
        "next_orders": mise["orders"][:5],
    }


def render_markdown(summary):
    t = summary["totals"]
    lines = [
        f"# 週次 Software Factory サマリー（直近 {summary['window_days']} 日間）",
        "",
        f"対象期間 {summary['period_start']} 〜 {summary['period_end']}。",
        f"マージ合計 {t['merged_window_total']} 件（依存更新 {t['merged_dependabot']} 件・機能/運用 {t['merged_feature']} 件）、作業待ち {t['queued']} 件、作業中 {t['building']} 件、完了 {t['done']} 件、確認済み {t['confirmed']} 件。",
        "",
        "## リポジトリ別内訳",
        "",
        "| リポジトリ | 週次マージ | 依存 | 機能・運用 | 作業待ち | 作業中 | 完了 | 確認済み |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in summary["repos"]:
        lines.append(
            f"| {r['name']} (`{r['repo']}`) | {r['merged_window_total']} | {r['merged_dependabot']} | {r['merged_feature']} | {r['queued']} | {r['building']} | {r['done']} | {r['confirmed']} |"
        )
    lines.extend(["", "## 完了した作業（自律停止済み・未確認）", ""])
    if not summary["done_items"]:
        lines.append("未確認の完了項目はありません。")
    else:
        for item in summary["done_items"]:
            lines.append(f"- `{item['repo_id']} {item['id']}` [{item['badge']}] {item['title']}")
    lines.extend(["", "## 次の自動実行キュー（上位 5 件）", ""])
    if not summary["next_orders"]:
        lines.append("待機中の自動実行キューはありません。")
    else:
        for order in summary["next_orders"]:
            lines.append(f"- P{order['priority']} `{order['action']}` `{order['repo_id']} #{order['number']}` {order['title']}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build a 1-page Weekly Software Factory Summary.")
    parser.add_argument("--root", help="agent-utils root override")
    parser.add_argument("--registry", help="Custom factory-registry.json path")
    parser.add_argument("--days", type=int, default=7, help="Lookback window in days (default: 7)")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    parser.add_argument("--output", help="Write summary to file path")
    args = parser.parse_args(argv)

    root = build_mise.resolve_root(args.root)
    registry = build_mise.load_registry(root, args.registry)
    snapshots = {}
    repo_errors = []
    for cfg in registry.get("repos", []):
        try:
            snapshots[cfg["id"]] = fetch_weekly_snapshot(cfg["repo"])
        except Exception as err:  # noqa: BLE001
            repo_errors.append({"repo_id": cfg["id"], "repo": cfg["repo"], "error": str(err)})
    summary = build_weekly_summary(registry, snapshots, days=args.days)
    summary["repo_errors"] = repo_errors

    rendered = json.dumps(summary, ensure_ascii=False, indent=2) + "\n" if args.json else render_markdown(summary)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 1 if (registry.get("repos") and not snapshots) else 0


if __name__ == "__main__":
    sys.exit(main())
