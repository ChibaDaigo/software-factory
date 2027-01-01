#!/usr/bin/env python3
"""Post a concise, user-focused post-work report comment linked to a PR or Issue."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402

REPORT_MARKER = "<!-- factory-work-report -->"
BLOCKED_MARKER = "<!-- factory-blocked-summary -->"
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
FENCED_CODE_RE = re.compile(r"```.*?```", re.S)
CLOSING_ISSUE_RE = re.compile(
    r"(?<![A-Za-z0-9_/-])\b(?:close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved)\s*:?\s+#(\d+)\b",
    re.I,
)
MAX_FIELD_LEN = 400
MAX_VISUALS = 3
BLOCKED_REMOVE_LABELS = ("agent-in-progress", "agent-pr-open", "agent-ready")
HTTP_403_RE = re.compile(r'(?:HTTP\s*403\b|"status"\s*:\s*"?403\b)', re.I)
PASSING_CONCLUSIONS = ("success", "neutral", "skipped")
DONE_REMOVE_LABELS = ("agent-in-progress", "agent-pr-open", "agent-ready", "agent-blocked", "agent-proposal", "owner-confirmed")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
VIDEO_EXTS = {".webm", ".mp4", ".mov"}
HTML_EXTS = {".html", ".htm"}


def _clean_line(raw):
    if not isinstance(raw, str):
        return ""
    stripped = HTML_COMMENT_RE.sub("", raw).replace("<!--", "").replace("-->", "")
    collapsed = re.sub(r"\s+", " ", stripped).strip()
    return collapsed[:MAX_FIELD_LEN]


def _clean_field(raw):
    if isinstance(raw, (list, tuple)):
        parts = []
        for item in raw:
            cleaned = _clean_line(str(item)) if item is not None else ""
            if cleaned:
                parts.append(cleaned)
        return " / ".join(parts)[:MAX_FIELD_LEN]
    return _clean_line(raw)


def normalize_visual_spec(raw):
    """Parse 'label|url_or_path' or 'url_or_path' into a safe {kind, label, url} dict."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("visual は空でない文字列を指定する")
    if "|" in raw:
        raw_label, raw_target = raw.split("|", 1)
    else:
        raw_label, raw_target = "", raw
    target = raw_target.strip()
    if target.startswith("/"):
        target = Path(target).resolve().as_uri()
    parsed = urllib.parse.urlparse(target)
    if parsed.scheme not in ("https", "http", "file"):
        raise ValueError(f"visual は https / http / file URL または絶対パスのみ許可します: {target}")
    if any(ch.isspace() or ch in ("(", ")") for ch in target):
        raise ValueError(f"visual URL に空白や括弧は含められません: {target}")

    ext = Path(urllib.parse.unquote(parsed.path)).suffix.lower()
    if ext in IMAGE_EXTS:
        kind = "image"
        default_label = "スクリーンショット"
    elif ext in VIDEO_EXTS:
        kind = "video"
        default_label = "動作確認動画"
    elif ext in HTML_EXTS:
        kind = "html"
        default_label = "HTML プレビュー"
    else:
        kind = "link"
        default_label = "プレビュー"
    label = _clean_line(raw_label).replace("[", "").replace("]", "")[:60] or default_label
    return {"kind": kind, "label": label, "url": target}


def format_work_report(
    result,
    verification,
    attention="",
    action="",
    visuals=None,
    changes="",
    rationale="",
    check_points="",
):
    clean_result = _clean_field(result)
    clean_verification = _clean_field(verification)
    if not clean_result:
        raise ValueError("result は空でない文字列を指定する")
    if not clean_verification:
        raise ValueError("verification は空でない文字列を指定する")
    lines = [
        REPORT_MARKER,
        f"結果: {clean_result}",
    ]
    clean_changes = _clean_field(changes)
    if clean_changes:
        lines.append(f"変更内容: {clean_changes}")
    clean_rationale = _clean_field(rationale)
    if clean_rationale:
        lines.append(f"判断理由: {clean_rationale}")
    lines.append(f"検証: {clean_verification}")
    clean_check_points = _clean_field(check_points)
    if clean_check_points:
        lines.append(f"確認ポイント: {clean_check_points}")
    clean_attention = _clean_field(attention)
    if clean_attention:
        lines.append(f"要確認: {clean_attention}")
    clean_action = _clean_field(action)
    if clean_action:
        lines.append(f"次の対応: {clean_action}")
    for raw_v in list(visuals or [])[:MAX_VISUALS]:
        spec = normalize_visual_spec(raw_v)
        prefix = "!" if spec["kind"] == "image" and spec["url"].startswith(("https://", "http://")) else ""
        lines.append(f"見た目: {prefix}[{spec['label']}]({spec['url']})")
    return "\n".join(lines)


def format_blocked_report(why, tried, ask, visuals=None):
    clean_why = _clean_line(why)
    clean_tried = _clean_line(tried)
    clean_ask = _clean_line(ask)
    if not clean_why or not clean_ask:
        raise ValueError("blocked 報告では why（停止理由）と ask（判断事項）を指定する")
    lines = [
        BLOCKED_MARKER,
        f"停止理由: {clean_why}",
    ]
    if clean_tried:
        lines.append(f"試したこと: {clean_tried}")
    lines.append(f"判断事項: {clean_ask}")
    for raw_v in list(visuals or [])[:MAX_VISUALS]:
        spec = normalize_visual_spec(raw_v)
        prefix = "!" if spec["kind"] == "image" and spec["url"].startswith(("https://", "http://")) else ""
        lines.append(f"見た目: {prefix}[{spec['label']}]({spec['url']})")
    return "\n".join(lines)


def _sync_blocked_labels(repo_full_name, number, exec_fn):
    for label in BLOCKED_REMOVE_LABELS:
        encoded = urllib.parse.quote(label, safe="")
        proc = exec_fn(
            ["gh", "api", "-X", "DELETE", f"repos/{repo_full_name}/issues/{number}/labels/{encoded}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0 and "404" not in (proc.stderr or "") and "Label does not exist" not in (proc.stderr or ""):
            raise RuntimeError(f"ラベル解除失敗 ({label}): {proc.stderr.strip()}")
    add_proc = exec_fn(
        ["gh", "api", "-X", "POST", f"repos/{repo_full_name}/issues/{number}/labels", "--input", "-"],
        input=json.dumps({"labels": ["agent-blocked"]}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if add_proc.returncode != 0:
        raise RuntimeError(f"agent-blocked ラベル付与失敗: {add_proc.stderr.strip()}")


def _sync_done_labels(repo_full_name, number, exec_fn):
    for label in DONE_REMOVE_LABELS:
        encoded = urllib.parse.quote(label, safe="")
        proc = exec_fn(
            ["gh", "api", "-X", "DELETE", f"repos/{repo_full_name}/issues/{number}/labels/{encoded}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0 and "404" not in (proc.stderr or "") and "Label does not exist" not in (proc.stderr or ""):
            raise RuntimeError(f"ラベル解除失敗 ({label}): {proc.stderr.strip()}")
    add_proc = exec_fn(
        ["gh", "api", "-X", "POST", f"repos/{repo_full_name}/issues/{number}/labels", "--input", "-"],
        input=json.dumps({"labels": ["agent-done"]}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if add_proc.returncode != 0:
        raise RuntimeError(f"agent-done ラベル付与失敗: {add_proc.stderr.strip()}")


def extract_closing_issues(body, exclude_number=None):
    """Extract same-repo issue numbers referenced by GitHub closing keywords outside code blocks."""
    if not isinstance(body, str) or not body.strip():
        return []
    cleaned = FENCED_CODE_RE.sub("", HTML_COMMENT_RE.sub("", body))
    nums = set()
    for match in CLOSING_ISSUE_RE.finditer(cleaned):
        val = int(match.group(1))
        if val > 0 and val != exclude_number:
            nums.add(val)
    return sorted(nums)


def _fetch_issue_meta(repo_full_name, number, exec_fn):
    proc = exec_fn(
        ["gh", "api", f"repos/{repo_full_name}/issues/{number}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        return {"exists": False, "is_pr": False, "error": (proc.stderr or proc.stdout or "").strip()}
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as err:
        return {"exists": False, "is_pr": False, "error": str(err)}
    if not isinstance(data, dict):
        return {"exists": False, "is_pr": False, "error": "invalid JSON object"}
    return {"exists": True, "is_pr": "pull_request" in data, "state": str(data.get("state") or "")}


def _set_issue_state(repo_full_name, number, state, exec_fn, state_reason=None):
    payload = {"state": state}
    if state_reason:
        payload["state_reason"] = state_reason
    proc = exec_fn(
        ["gh", "api", "-X", "PATCH", f"repos/{repo_full_name}/issues/{number}", "--input", "-"],
        input=json.dumps(payload),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Issue 状態更新失敗 (#{number} -> {state}): {proc.stderr.strip()}")


def post_work_report(
    repo_id,
    number,
    result="",
    verification="",
    attention="",
    action="",
    visuals=None,
    changes="",
    rationale="",
    check_points="",
    mark_blocked=False,
    mark_done=False,
    close_issue=True,
    why="",
    tried="",
    ask="",
    dry_run=False,
    root=None,
    runner=None,
):
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("number は 1 以上の整数を指定する")
    base = build_mise.resolve_root(root)
    registry = build_mise.load_registry(base)
    target = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if target is None:
        raise ValueError(f"未登録の repo_id です: {repo_id}")

    if mark_blocked and mark_done:
        raise ValueError("mark_blocked と mark_done は同時に指定できません")
    if mark_blocked:
        body = format_blocked_report(
            why=why or result,
            tried=tried or verification,
            ask=ask or action or attention,
            visuals=visuals,
        )
    else:
        body = format_work_report(
            result=result,
            verification=verification,
            changes=changes,
            rationale=rationale,
            check_points=check_points,
            attention=attention,
            action=action,
            visuals=visuals,
        )
    if dry_run:
        return {
            "repo": target["repo"],
            "number": number,
            "dry_run": True,
            "marked_blocked": bool(mark_blocked),
            "marked_done": bool(mark_done),
            "closed_issue": False,
            "body": body,
            "url": "",
        }

    exec_fn = runner or subprocess.run
    if mark_done and close_issue:
        meta = _fetch_issue_meta(target["repo"], number, exec_fn)
        if not meta["exists"]:
            raise RuntimeError(f"Issue 確認失敗 (#{number}): {meta.get('error', '')}")
        if meta["is_pr"]:
            raise ValueError(f"PR (#{number}) に対して --mark-done の Issue クローズは実行できません（--keep-open を指定してください）")

    payload = json.dumps({"body": body}, ensure_ascii=False)
    proc = exec_fn(
        ["gh", "api", "-X", "POST", f"repos/{target['repo']}/issues/{number}/comments", "--input", "-"],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"作業報告の投稿に失敗しました: {proc.stderr.strip()}")
    url = ""
    raw_out = (proc.stdout or "").strip()
    if raw_out:
        try:
            url = str(json.loads(raw_out).get("html_url") or "")
        except json.JSONDecodeError:
            url = ""
    closed_issue = False
    if mark_blocked:
        _sync_blocked_labels(target["repo"], number, exec_fn)
    elif mark_done:
        if close_issue:
            _set_issue_state(target["repo"], number, "closed", exec_fn, state_reason="completed")
            closed_issue = True
        _sync_done_labels(target["repo"], number, exec_fn)
    return {
        "repo": target["repo"],
        "number": number,
        "dry_run": False,
        "marked_blocked": bool(mark_blocked),
        "marked_done": bool(mark_done),
        "closed_issue": closed_issue,
        "body": body,
        "url": url,
    }


def verify_handoff(repo_id, number, root=None, runner=None):
    """Fail-closed exit check guaranteeing no session leaves a card unreported or stuck in-progress."""
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("number は 1 以上の整数を指定する")
    base = build_mise.resolve_root(root)
    registry = build_mise.load_registry(base)
    target = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if target is None:
        raise ValueError(f"未登録の repo_id です: {repo_id}")

    exec_fn = runner or subprocess.run
    repo_full = target["repo"]
    item_proc = exec_fn(
        ["gh", "api", f"repos/{repo_full}/issues/{number}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if item_proc.returncode != 0:
        raise RuntimeError(f"PR/Issue 取得失敗: {item_proc.stderr.strip()}")
    item = json.loads(item_proc.stdout or "{}")
    state = str(item.get("state") or "")
    labels = sorted(
        lbl.get("name", "") for lbl in (item.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")
    )

    comments_proc = exec_fn(
        ["gh", "api", f"repos/{repo_full}/issues/{number}/comments?per_page=100"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if comments_proc.returncode != 0:
        raise RuntimeError(f"コメント取得失敗: {comments_proc.stderr.strip()}")
    comments = json.loads(comments_proc.stdout or "[]")
    has_report = any(
        isinstance(c, dict)
        and isinstance(c.get("body"), str)
        and (REPORT_MARKER in c["body"] or BLOCKED_MARKER in c["body"])
        for c in (comments or [])
    )

    problems = []
    if state == "open" and "agent-in-progress" in labels:
        problems.append("agent-in-progress のまま放置されている（PR作成/agent-pr-open・agent-blocked・分割のいずれかへ遷移必須）")
    if not has_report:
        problems.append("作業報告（factory-work-report）または停止要約（factory-blocked-summary）コメントが未投稿")

    return {
        "ok": len(problems) == 0,
        "repo": repo_full,
        "number": number,
        "state": state,
        "labels": labels,
        "has_report": has_report,
        "problems": problems,
    }


def _fetch_ci_checks_for_sha(repo_full, actual_sha, exec_fn):
    """Fetch CI check entries for head SHA, falling back to Actions runs/jobs only on check-runs HTTP 403."""
    checks_proc = exec_fn(
        ["gh", "api", f"repos/{repo_full}/commits/{actual_sha}/check-runs?per_page=100"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if checks_proc.returncode == 0:
        checks_payload = json.loads(checks_proc.stdout or "{}")
        check_runs = checks_payload.get("check_runs") or []
        total_count = int(checks_payload.get("total_count") or len(check_runs))
        if total_count > len(check_runs):
            raise RuntimeError(f"CI チェックが 100 件を超過しているため安全側で中断しました（total_count={total_count}）")
        return check_runs, []

    err_text = f"{checks_proc.stderr or ''}\n{checks_proc.stdout or ''}"
    is_403 = "Resource not accessible by integration" in err_text or bool(HTTP_403_RE.search(err_text))
    if not is_403:
        raise RuntimeError(f"CI チェック取得失敗: {checks_proc.stderr.strip()}")

    runs_proc = exec_fn(
        ["gh", "api", f"repos/{repo_full}/actions/runs?head_sha={actual_sha}&per_page=50"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if runs_proc.returncode != 0:
        raise RuntimeError(f"CI チェック取得失敗 (check-runs 403 後の actions/runs 取得も失敗): {runs_proc.stderr.strip()}")
    runs_payload = json.loads(runs_proc.stdout or "{}")
    workflow_runs = runs_payload.get("workflow_runs") or []
    runs_total = int(runs_payload.get("total_count") or len(workflow_runs))
    if runs_total > len(workflow_runs):
        raise RuntimeError(f"Actions ワークフロー実行が 50 件を超過しているため安全側で中断しました（total_count={runs_total}）")

    latest_runs = {}
    for idx, run in enumerate(workflow_runs):
        wf_key = run.get("workflow_id") or run.get("name") or f"run-{idx}"
        order_key = (int(run.get("id") or 0), int(run.get("run_attempt") or 0), idx)
        prev = latest_runs.get(wf_key)
        if prev is None or order_key >= prev[0]:
            latest_runs[wf_key] = (order_key, run)

    normalized_jobs = []
    workflow_issues = []
    for _, run in latest_runs.values():
        run_id = run.get("id")
        run_name = str(run.get("name") or f"workflow-{run_id}")
        run_status = run.get("status")
        run_concl = run.get("conclusion")
        if run_status != "completed":
            workflow_issues.append(f"{run_name} ({run_status})")
        elif run_concl not in PASSING_CONCLUSIONS:
            workflow_issues.append(f"{run_name} ({run_concl or 'unknown'})")
        if not run_id:
            continue
        jobs_proc = exec_fn(
            ["gh", "api", f"repos/{repo_full}/actions/runs/{run_id}/jobs?per_page=100"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if jobs_proc.returncode != 0:
            raise RuntimeError(f"Actions jobs 取得失敗 (run={run_id}): {jobs_proc.stderr.strip()}")
        jobs_payload = json.loads(jobs_proc.stdout or "{}")
        jobs = jobs_payload.get("jobs") or []
        jobs_total = int(jobs_payload.get("total_count") or len(jobs))
        if jobs_total > len(jobs):
            raise RuntimeError(f"Actions jobs が 100 件を超過しているため安全側で中断しました (run={run_id}, total_count={jobs_total})")
        for job in jobs:
            normalized_jobs.append({
                "id": job.get("id") or 0,
                "name": job.get("name") or "",
                "status": job.get("status"),
                "conclusion": job.get("conclusion"),
                "started_at": job.get("started_at") or "",
                "completed_at": job.get("completed_at") or "",
            })
    return normalized_jobs, workflow_issues


def merge_and_report_develop(
    repo_id,
    number,
    head_sha,
    result,
    verification,
    attention="",
    action="",
    visuals=None,
    changes="",
    rationale="",
    check_points="",
    closes_issues=None,
    dry_run=False,
    root=None,
    runner=None,
):
    """Fail-closed squash-merge into integration_branch (never production/fork/unverified) + post-merge report."""
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("number は 1 以上の整数を指定する")
    expected_sha = (head_sha or "").strip()
    if not expected_sha:
        raise ValueError("head_sha を必須指定する")
    base = build_mise.resolve_root(root)
    registry = build_mise.load_registry(base)
    target = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if target is None:
        raise ValueError(f"未登録の repo_id です: {repo_id}")

    integ_branch = target.get("integration_branch", "develop")
    prod_branch = target.get("production_branch", "main")
    required_checks = list(target.get("thin_ci_checks") or [])
    allow_main = target.get("allow_automerge_main") is True and integ_branch == prod_branch
    if integ_branch == prod_branch and not required_checks:
        raise ValueError(f"{repo_id} には thin_ci_checks が未設定のため自動マージできません")
    confirm_action = action or (
        f"{integ_branch} へ自動マージして完了にしました。"
        "変更内容と確認ポイントをご確認のうえ、問題なければ「確認済みにする」へ、追加修正があればこのまま返信でお知らせください。"
    )
    # Validate report body and visual specs BEFORE calling GitHub merge API
    validated_body = format_work_report(
        result=result,
        verification=verification,
        changes=changes,
        rationale=rationale,
        check_points=check_points,
        attention=attention,
        action=confirm_action,
        visuals=visuals,
    )
    repo_full = target["repo"]
    exec_fn = runner or subprocess.run

    pr_proc = exec_fn(
        ["gh", "api", f"repos/{repo_full}/pulls/{number}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if pr_proc.returncode != 0:
        raise RuntimeError(f"PR 取得失敗: {pr_proc.stderr.strip()}")
    pr = json.loads(pr_proc.stdout or "{}")

    if pr.get("state") not in (None, "", "open"):
        raise ValueError(f"open 以外の PR（state={pr.get('state')}）は自動マージできません")
    if pr.get("draft"):
        raise ValueError("Draft PR は自動マージできません")

    base_ref = ((pr.get("base") or {}).get("ref")) or ""
    actual_sha = ((pr.get("head") or {}).get("sha")) or ""
    head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name") or ""
    base_repo = ((pr.get("base") or {}).get("repo") or {}).get("full_name") or repo_full

    if base_ref == prod_branch and not allow_main:
        raise ValueError(f"本番ブランチ（{prod_branch}）への自動マージは禁止です")
    if base_ref != integ_branch:
        raise ValueError(f"統合ブランチ（{integ_branch}）以外の base ({base_ref}) は自動マージ対象外です")
    if not head_repo or head_repo.lower() != base_repo.lower():
        raise ValueError("fork PR の自動マージは禁止です")
    if actual_sha != expected_sha:
        raise ValueError(f"head SHA が一致しません（期待={expected_sha}, 実際={actual_sha}）")

    check_runs, workflow_issues = _fetch_ci_checks_for_sha(repo_full, actual_sha, exec_fn)
    latest_by_name = {}
    for idx, cr in enumerate(check_runs):
        name = cr.get("name")
        if not name:
            continue
        order_key = (int(cr.get("id") or 0), str(cr.get("completed_at") or cr.get("started_at") or ""), idx)
        prev = latest_by_name.get(name)
        if prev is None or order_key >= prev[0]:
            latest_by_name[name] = (order_key, cr.get("status"), cr.get("conclusion"))

    failed_required = [
        req for req in required_checks
        if (latest_by_name.get(req) is None or latest_by_name[req][1:] != ("completed", "success"))
    ]
    if failed_required:
        raise RuntimeError(f"必須 Thin CI が未通過です: {', '.join(failed_required)}")
    pending_other = [
        name for name, (_, status, _) in latest_by_name.items()
        if status != "completed"
    ]
    if pending_other:
        raise RuntimeError(f"完了していない CI チェックがあります: {', '.join(sorted(pending_other))}")
    failed_other = [
        name for name, (_, status, concl) in latest_by_name.items()
        if status == "completed" and concl not in PASSING_CONCLUSIONS
    ]
    if failed_other:
        raise RuntimeError(f"失敗している CI チェックがあります: {', '.join(sorted(failed_other))}")
    if workflow_issues:
        raise RuntimeError(f"未完了または失敗しているワークフローがあります: {', '.join(sorted(workflow_issues))}")

    linked_issues = set(extract_closing_issues(pr.get("body") or "", exclude_number=number))
    for explicit in closes_issues or []:
        if isinstance(explicit, int) and not isinstance(explicit, bool) and explicit > 0 and explicit != number:
            linked_issues.add(explicit)
    linked_sorted = sorted(linked_issues)

    if dry_run:
        return {
            "repo": repo_full,
            "number": number,
            "merged": False,
            "dry_run": True,
            "sha": actual_sha,
            "closed_issues": linked_sorted,
            "body": validated_body,
        }

    merge_proc = exec_fn(
        ["gh", "api", "-X", "PUT", f"repos/{repo_full}/pulls/{number}/merge", "--input", "-"],
        input=json.dumps({"merge_method": "squash", "sha": actual_sha}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if merge_proc.returncode != 0:
        raise RuntimeError(f"develop 自動マージ失敗: {merge_proc.stderr.strip()}")

    report = post_work_report(
        repo_id=repo_id,
        number=number,
        result=result,
        verification=verification,
        changes=changes,
        rationale=rationale,
        check_points=check_points,
        attention=attention,
        action=confirm_action,
        visuals=visuals,
        dry_run=False,
        root=root,
        runner=exec_fn,
    )
    closed_issues = []
    skipped_issues = []
    for issue_num in linked_sorted:
        meta = _fetch_issue_meta(repo_full, issue_num, exec_fn)
        if not meta["exists"]:
            skipped_issues.append({"number": issue_num, "reason": f"not_found: {meta.get('error', '')}"})
            continue
        if meta["is_pr"]:
            skipped_issues.append({"number": issue_num, "reason": "is_pull_request"})
            continue
        try:
            post_work_report(
                repo_id=repo_id,
                number=issue_num,
                result=f"PR #{number} の {integ_branch} 統合により完了・クローズしました。{result}",
                changes=changes,
                rationale=rationale,
                verification=verification or f"PR #{number} にて検証・必須チェック通過",
                check_points=check_points,
                attention=attention,
                action=confirm_action,
                visuals=visuals,
                mark_done=True,
                close_issue=True,
                dry_run=False,
                root=root,
                runner=exec_fn,
            )
            closed_issues.append(issue_num)
        except Exception as err:  # noqa: BLE001
            skipped_issues.append({"number": issue_num, "reason": str(err)})
    return {
        "repo": repo_full,
        "number": number,
        "merged": True,
        "dry_run": False,
        "sha": actual_sha,
        "closed_issues": closed_issues,
        "skipped_issues": skipped_issues,
        "report_url": report.get("url", ""),
        "body": report.get("body", ""),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Post a concise Software Factory work report or blocked handoff on a PR/Issue.")
    parser.add_argument("--repo-id", required=True, help="Registered repo id in factory-registry.json")
    parser.add_argument("--number", required=True, type=int, help="PR or Issue number")
    parser.add_argument("--verify-handoff", action="store_true", help="Verify card status and report comment exist before ending a session")
    parser.add_argument("--merge-develop", action="store_true", help="Verify Thin CI & safety guards, squash-merge into integration_branch, and post confirmation report")
    parser.add_argument("--head-sha", default="", help="Expected PR head commit SHA (required with --merge-develop)")
    parser.add_argument("--result", default="", help="Clear summary of what was accomplished")
    parser.add_argument("--changes", action="append", default=[], help="Concrete changes and user-visible impact (repeatable)")
    parser.add_argument("--rationale", default="", help="Why this approach or design was chosen")
    parser.add_argument("--verification", default="", help="Verification outcome (tests, nits, review, CI)")
    parser.add_argument("--check-points", action="append", default=[], help="Where/what the owner should inspect to confirm (repeatable)")
    parser.add_argument("--attention", default="", help="Optional risk/caveat the owner should know")
    parser.add_argument("--action", default="", help="Optional decision or manual step needed from the owner")
    parser.add_argument("--mark-blocked", action="store_true", help="Post 3-line blocked summary and move card to agent-blocked")
    parser.add_argument("--mark-done", action="store_true", help="Post completion report, apply agent-done label, close Issue, and stop")
    parser.add_argument("--keep-open", action="store_true", help="With --mark-done, keep the Issue open instead of closing it")
    parser.add_argument("--closes-issue", action="append", type=int, default=[], help="With --merge-develop, explicitly close linked Issue number(s)")
    parser.add_argument("--why", default="", help="Blocked reason (with --mark-blocked)")
    parser.add_argument("--tried", default="", help="What was tried (with --mark-blocked)")
    parser.add_argument("--ask", default="", help="Owner decision needed (with --mark-blocked)")
    parser.add_argument(
        "--visual",
        action="append",
        default=[],
        help="Optional visual artifact 'label|url_or_path' (image/video/HTML; repeatable up to 3)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Format and print without posting to GitHub")
    parser.add_argument("--root", help="agent-utils root override")
    args = parser.parse_args(argv)

    if args.verify_handoff:
        verdict = verify_handoff(repo_id=args.repo_id, number=args.number, root=args.root)
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        return 0 if verdict["ok"] else 1

    if args.merge_develop:
        outcome = merge_and_report_develop(
            repo_id=args.repo_id,
            number=args.number,
            head_sha=args.head_sha,
            result=args.result,
            changes=args.changes,
            rationale=args.rationale,
            verification=args.verification,
            check_points=args.check_points,
            attention=args.attention,
            action=args.action,
            visuals=args.visual,
            closes_issues=args.closes_issue,
            dry_run=args.dry_run,
            root=args.root,
        )
        print(json.dumps(outcome, ensure_ascii=False, indent=2))
        return 0

    outcome = post_work_report(
        repo_id=args.repo_id,
        number=args.number,
        result=args.result,
        changes=args.changes,
        rationale=args.rationale,
        verification=args.verification,
        check_points=args.check_points,
        attention=args.attention,
        action=args.action,
        visuals=args.visual,
        mark_blocked=args.mark_blocked,
        mark_done=args.mark_done,
        close_issue=not args.keep_open,
        why=args.why,
        tried=args.tried,
        ask=args.ask,
        dry_run=args.dry_run,
        root=args.root,
    )
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
