#!/usr/bin/env python3
"""Split an extra-large Issue into sub-Issues ONLY when single-session completion is infeasible."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402
import post_work_report  # noqa: E402

PARENT_MARKER_FMT = "<!-- factory-parent-issue:{parent_number} -->"
MIN_SUB_ISSUES = 2
MAX_SUB_ISSUES = 5


def split_into_sub_issues(
    repo_id,
    parent_number,
    reason,
    sub_titles,
    priority="p2",
    dry_run=False,
    root=None,
    runner=None,
):
    if isinstance(parent_number, bool) or not isinstance(parent_number, int) or parent_number < 1:
        raise ValueError("parent_number は 1 以上の整数を指定する")
    clean_reason = post_work_report._clean_line(reason)
    if not clean_reason:
        raise ValueError("1セッションで完了が極めて難しい理由（--reason）を必須指定する")
    cleaned_titles = [post_work_report._clean_line(t) for t in (sub_titles or []) if post_work_report._clean_line(t)]
    if len(cleaned_titles) < MIN_SUB_ISSUES or len(cleaned_titles) > MAX_SUB_ISSUES:
        raise ValueError(f"sub-issue は {MIN_SUB_ISSUES}〜{MAX_SUB_ISSUES} 件で指定する（現在: {len(cleaned_titles)} 件）")
    prio = str(priority or "p2").lower()
    if prio not in build_mise.PRIORITY_RANKS:
        raise ValueError(f"priority は p0〜p3 を指定する: {priority}")

    base = build_mise.resolve_root(root)
    registry = build_mise.load_registry(base)
    target = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if target is None:
        raise ValueError(f"未登録の repo_id です: {repo_id}")

    repo_full = target["repo"]
    marker = PARENT_MARKER_FMT.format(parent_number=parent_number)
    planned = [
        {
            "title": t,
            "labels": ["agent-ready", f"priority:{prio}"],
            "body": f"{marker}\n親 Issue: #{parent_number}\n分割理由: {clean_reason}",
        }
        for t in cleaned_titles
    ]
    if dry_run:
        return {
            "repo": repo_full,
            "parent_number": parent_number,
            "dry_run": True,
            "reason": clean_reason,
            "created": planned,
        }

    exec_fn = runner or subprocess.run
    created = []
    for item in planned:
        create_proc = exec_fn(
            ["gh", "api", "-X", "POST", f"repos/{repo_full}/issues", "--input", "-"],
            input=json.dumps(item, ensure_ascii=False),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
        )
        if create_proc.returncode != 0:
            raise RuntimeError(f"Sub-Issue 作成失敗: {create_proc.stderr.strip()}")
        data = json.loads(create_proc.stdout or "{}")
        child_num = data.get("number")
        child_id = data.get("id")
        native_linked = False
        if isinstance(child_id, int) and child_id > 0:
            link_proc = exec_fn(
                ["gh", "api", "-X", "POST", f"repos/{repo_full}/issues/{parent_number}/sub_issues", "--input", "-"],
                input=json.dumps({"sub_issue_id": child_id}),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            native_linked = link_proc.returncode == 0
        created.append({
            "number": child_num,
            "id": child_id,
            "title": item["title"],
            "url": data.get("html_url", ""),
            "native_linked": native_linked,
        })

    # Remove parent from active/queued labels so the Factory executes child sub-Issues instead.
    for lbl in ("agent-ready", "agent-in-progress"):
        encoded = urllib.parse.quote(lbl, safe="")
        rm_proc = exec_fn(
            ["gh", "api", "-X", "DELETE", f"repos/{repo_full}/issues/{parent_number}/labels/{encoded}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if rm_proc.returncode != 0 and "404" not in (rm_proc.stderr or "") and "Label does not exist" not in (rm_proc.stderr or ""):
            raise RuntimeError(f"親 Issue ラベル解除失敗 ({lbl}): {rm_proc.stderr.strip()}")

    refs = "・".join(f"#{c['number']}" for c in created if c.get("number"))
    report = post_work_report.post_work_report(
        repo_id=repo_id,
        number=parent_number,
        result=f"大型案件のため Sub-Issue {refs}（計{len(created)}件）へ分割",
        verification=f"着手前スコープ確認で単一セッション完結不可と判定（{clean_reason}）",
        root=root,
        runner=exec_fn,
    )
    return {
        "repo": repo_full,
        "parent_number": parent_number,
        "dry_run": False,
        "reason": clean_reason,
        "created": created,
        "parent_report_url": report.get("url", ""),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Split an extra-large Factory Issue into 2-5 sub-Issues before coding.")
    parser.add_argument("--repo-id", required=True, help="Registered repo id in factory-registry.json")
    parser.add_argument("--parent", required=True, type=int, help="Parent Issue number")
    parser.add_argument("--reason", required=True, help="Why single-session completion is infeasible")
    parser.add_argument("--sub-title", action="append", required=True, help="Sub-Issue title (specify 2 to 5 times)")
    parser.add_argument("--priority", default="p2", choices=["p0", "p1", "p2", "p3"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", help="software-factory root override")
    args = parser.parse_args(argv)

    res = split_into_sub_issues(
        repo_id=args.repo_id,
        parent_number=args.parent,
        reason=args.reason,
        sub_titles=args.sub_title,
        priority=args.priority,
        dry_run=args.dry_run,
        root=args.root,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
