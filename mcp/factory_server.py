#!/usr/bin/env python3
"""Zero-dependency Antigravity MCP App stdio server for multi-repo Software Factory (0 servers, 0 secrets)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True

ROOT = Path(os.environ.get("AGENT_UTILS_ROOT") or Path(__file__).resolve().parents[1]).resolve()
FACTORY_SCRIPTS = ROOT / "skills" / "software-factory" / "scripts"
if str(FACTORY_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(FACTORY_SCRIPTS))

import build_mise  # noqa: E402
import lifecycle_gc  # noqa: E402
import model_usage  # noqa: E402
import onboard_repo  # noqa: E402
import render_factory_html  # noqa: E402

APP_URI = "ui://software-factory/app.html"
SERVER_INFO = {"name": "agent-utils-factory", "version": "1.5.0"}
PROTOCOL_VERSION = "2025-03-26"
VALID_LABEL_ACTIONS = {"unblock", "ready", "block", "confirm", "reopen", "close"}


def list_tools():
    return [
        {
            "name": "open_factory",
            "title": "Software Factory",
            "description": "Open the multi-repo Software Factory Map, animated pipeline, and 4-column Kanban (作業待ち・作業中・完了・確認済み) across registered repositories.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_id": {"type": "string", "description": "Optional repo id filter"}
                },
            },
            "_meta": {
                "ui": {"resourceUri": APP_URI},
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {"type": "aux_pane", "title": "Factory"},
                        {"type": "global", "title": "Factory"},
                    ]
                },
            },
        },
        {
            "name": "refresh_factory",
            "title": "Refresh Factory State",
            "description": "App-only live refresh of multi-repo mise.json via gh CLI.",
            "inputSchema": {
                "type": "object",
                "properties": {"repo_id": {"type": "string"}},
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "refresh_usage",
            "title": "Refresh Antigravity Quota",
            "description": "App-only tool to refresh Antigravity model quota via `agy usage --json`.",
            "inputSchema": {"type": "object", "properties": {}},
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "create_project",
            "title": "Create & Onboard New Project",
            "description": "App-only 1-click tool to create a private GitHub repository with develop branch, 4 standard Factory labels, and register it into factory-registry.json using only a project name.",
            "inputSchema": {
                "type": "object",
                "required": ["name"],
                "properties": {
                    "name": {"type": "string", "description": "Project display name (ASCII letters/digits used for repo slug)"},
                    "stack": {"type": "string", "enum": ["auto", "node-pnpm", "rust", "python", "custom"]},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "list_available_repos",
            "title": "List Available GitHub Repositories",
            "description": "App-only tool to list accessible non-archived GitHub repositories not yet registered in factory-registry.json.",
            "inputSchema": {"type": "object", "properties": {}},
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "connect_repo",
            "title": "Connect Existing GitHub Repository",
            "description": "App-only tool to connect an existing GitHub repository (owner/repo, GitHub URL, or short name) into Software Factory, initializing standard labels and registering it in factory-registry.json without modifying branches or code.",
            "inputSchema": {
                "type": "object",
                "required": ["repo"],
                "properties": {
                    "repo": {"type": "string", "description": "Existing GitHub repository (owner/repo, GitHub URL, or short name)"},
                    "name": {"type": "string", "description": "Optional display name"},
                    "stack": {"type": "string", "enum": ["auto", "node-pnpm", "rust", "python", "custom"]},
                    "integration_branch": {"type": "string", "description": "Optional integration branch (empty = auto-detect develop or default branch)"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "run_lifecycle_gc",
            "title": "Run Agent Lifecycle GC",
            "description": "App-only tool to archive finished/merged or stale Needs-you Factory agent conversations (and optionally delete archived conversations past retention TTL).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "apply": {"type": "boolean"},
                    "allow_delete": {"type": "boolean"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "create_ready_issue",
            "title": "Create agent-ready Issue",
            "description": "App-only tool to create an agent-ready GitHub Issue in a registered Factory repo.",
            "inputSchema": {
                "type": "object",
                "required": ["repo_id", "title"],
                "properties": {
                    "repo_id": {"type": "string"},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "priority": {"type": "string", "enum": ["p0", "p1", "p2", "p3"]},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "set_item_priority",
            "title": "Set Card Priority (P0-P3)",
            "description": "App-only tool to set priority:p0..p3 label on a PR or Issue (and optionally its linked PR/Issue numbers) so higher-priority items execute first.",
            "inputSchema": {
                "type": "object",
                "required": ["repo_id", "number", "priority"],
                "properties": {
                    "repo_id": {"type": "string"},
                    "number": {"type": "integer", "minimum": 1},
                    "priority": {"type": "string", "enum": ["p0", "p1", "p2", "p3"]},
                    "linked_numbers": {
                        "type": "array",
                        "maxItems": 5,
                        "items": {"type": "integer", "minimum": 1},
                    },
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "post_comment",
            "title": "Reply to PR or Issue",
            "description": "App-only tool to post a reply comment to a PR or Issue in a registered Factory repo, optionally handing it back to the AI queue.",
            "inputSchema": {
                "type": "object",
                "required": ["repo_id", "number", "body"],
                "properties": {
                    "repo_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["pr", "issue"]},
                    "number": {"type": "integer", "minimum": 1},
                    "body": {"type": "string"},
                    "unblock": {"type": "boolean"},
                    "is_merged": {"type": "boolean"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "update_item_label",
            "title": "Update Factory State Label",
            "description": "App-only tool to toggle Factory workflow labels and sync GitHub Issue open/closed state (confirm / close / reopen / ready / unblock / block) in a registered Factory repo, optionally cascading confirm to linked PRs/Issues.",
            "inputSchema": {
                "type": "object",
                "required": ["repo_id", "number", "action"],
                "properties": {
                    "repo_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["pr", "issue"]},
                    "number": {"type": "integer", "minimum": 1},
                    "action": {"type": "string", "enum": ["confirm", "close", "reopen", "unblock", "ready", "block"]},
                    "linked_targets": {
                        "type": "array",
                        "maxItems": 5,
                        "items": {
                            "type": "object",
                            "required": ["kind", "number"],
                            "properties": {
                                "kind": {"type": "string", "enum": ["pr", "issue"]},
                                "number": {"type": "integer", "minimum": 1},
                            },
                        },
                    },
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
    ]


def list_resources():
    return [
        {
            "uri": APP_URI,
            "name": "Software Factory UI",
            "description": "Multi-repo Factory Map, animated fluid pipeline, and 5-column Kanban UI",
            "mimeType": "text/html;profile=mcp-app",
            "_meta": {"ui": {"prefersBorder": False}},
        }
    ]


def resolve_registered_repo(repo_id, root=None):
    base = Path(root).resolve() if root else ROOT
    registry = build_mise.load_registry(base)
    target = next((r for r in registry.get("repos", []) if r.get("id") == repo_id), None)
    if target is None:
        raise ValueError(f"未登録の repo_id です: {repo_id}")
    return target


def validate_item_number(number):
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError("number は 1 以上の整数を指定する")
    return number


def fetch_mise(repo_id=None, fetcher=None, root=None, refresh_usage_flag=False, usage_runner=None):
    base = Path(root).resolve() if root else ROOT
    registry = build_mise.load_registry(base)
    fetch_fn = fetcher or build_mise.fetch_repo_snapshot
    snapshots = {}
    for cfg in registry.get("repos", []):
        if repo_id and cfg["id"] != repo_id:
            continue
        snapshots[cfg["id"]] = fetch_fn(cfg["repo"])
    mise = build_mise.build_factory_mise(registry, snapshots)
    mise["model_usage"] = model_usage.collect_model_usage(base, refresh=refresh_usage_flag)
    mise["lifecycle"] = lifecycle_gc.run_gc(mise=mise, dry_run=True)
    return mise


def ensure_standard_labels(repo_full_name, labels, exec_fn):
    """Idempotently create or update standard Factory labels via GitHub REST API (compatible with all gh versions)."""
    for lbl in labels or []:
        name = str(lbl.get("name") or "").strip()
        if not name:
            continue
        color = str(lbl.get("color") or "ededed").lstrip("#")
        description = str(lbl.get("description") or "")
        create_payload = json.dumps({"name": name, "color": color, "description": description}, ensure_ascii=False)
        proc = exec_fn(
            ["gh", "api", "-X", "POST", f"repos/{repo_full_name}/labels", "--input", "-"],
            input=create_payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0:
            continue
        err_text = f"{proc.stderr or ''}\n{proc.stdout or ''}"
        if "already_exists" in err_text or "422" in err_text:
            encoded = urllib.parse.quote(name, safe="")
            patch_payload = json.dumps({"color": color, "description": description}, ensure_ascii=False)
            patch_proc = exec_fn(
                ["gh", "api", "-X", "PATCH", f"repos/{repo_full_name}/labels/{encoded}", "--input", "-"],
                input=patch_payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            if patch_proc.returncode == 0:
                continue
            raise RuntimeError(f"標準ラベル更新失敗 ({name}): {(patch_proc.stderr or '').strip()}")
        raise RuntimeError(f"標準ラベル初期化失敗 ({name}): {err_text.strip()}")


def assert_is_issue(repo_full_name, number, exec_fn):
    """Fail closed unless GitHub confirms #number is an Issue (not a Pull Request)."""
    proc = exec_fn(
        ["gh", "api", f"repos/{repo_full_name}/issues/{number}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Issue 確認失敗 (#{number}): {(proc.stderr or proc.stdout or '').strip()}")
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as err:
        raise RuntimeError(f"Issue 情報の解析に失敗しました (#{number}): {err}") from err
    if not isinstance(data, dict) or "pull_request" in data:
        raise ValueError(f"#{number} は PR のため Issue 状態変更の対象外です")


def set_issue_state(repo_full_name, number, state, exec_fn, state_reason=None):
    """Verify #number is an Issue and sync its GitHub open/closed state via REST API."""
    assert_is_issue(repo_full_name, number, exec_fn)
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
        raise RuntimeError(f"Issue 状態更新失敗 (#{number} -> {state}): {(proc.stderr or '').strip()}")


def sync_registry_to_git(base, registry_path, repo_full_name, runner=None):
    """Best-effort safe commit+push of ONLY templates/factory-registry.json on main so Cloud Automations see it."""
    base_dir = Path(base).resolve()
    reg_file = Path(registry_path).resolve()
    if not (base_dir / ".git").exists():
        return {"registry_synced": False, "sync_note": "git リポジトリ外のためローカル更新のみ"}
    try:
        rel_path = reg_file.relative_to(base_dir).as_posix()
    except ValueError:
        return {"registry_synced": False, "sync_note": "レジストリがリポジトリ外のためローカル更新のみ"}
    exec_fn = runner or subprocess.run
    git_env = None if runner is not None else {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def _run_git(argv, timeout=30):
        kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True, "timeout": timeout}
        if git_env is not None:
            kwargs["env"] = git_env
        return exec_fn(argv, **kwargs)

    try:
        branch_proc = _run_git(["git", "-C", str(base_dir), "rev-parse", "--abbrev-ref", "HEAD"], timeout=15)
        if branch_proc.returncode != 0 or (branch_proc.stdout or "").strip() != "main":
            return {"registry_synced": False, "sync_note": "main ブランチ以外のため手動 push が必要"}

        staged_proc = _run_git(["git", "-C", str(base_dir), "diff", "--cached", "--name-only"], timeout=15)
        if staged_proc.returncode != 0:
            return {"registry_synced": False, "sync_note": "git インデックス確認失敗のため手動 push が必要"}
        other_staged = [ln.strip() for ln in (staged_proc.stdout or "").splitlines() if ln.strip() and ln.strip() != rel_path]
        if other_staged:
            return {"registry_synced": False, "sync_note": "他のステージ済み変更があるため手動 push が必要"}

        add_proc = _run_git(["git", "-C", str(base_dir), "add", "--", rel_path], timeout=15)
        if add_proc.returncode != 0:
            return {"registry_synced": False, "sync_note": f"git add 失敗: {(add_proc.stderr or '').strip()}"}

        commit_msg = f"Factoryレジストリへ{repo_full_name}を登録する"
        commit_proc = _run_git(["git", "-C", str(base_dir), "commit", "-m", commit_msg, "--", rel_path], timeout=30)
        if commit_proc.returncode != 0:
            _run_git(["git", "-C", str(base_dir), "reset", "HEAD", "--", rel_path], timeout=15)
            return {"registry_synced": False, "sync_note": f"git commit 失敗: {(commit_proc.stderr or commit_proc.stdout or '').strip()}"}

        pull_proc = _run_git(["git", "-C", str(base_dir), "pull", "--rebase", "origin", "main"], timeout=60)
        if pull_proc.returncode != 0:
            _run_git(["git", "-C", str(base_dir), "rebase", "--abort"], timeout=15)
            return {"registry_synced": False, "sync_note": f"origin/main 取り込み失敗（ローカルはコミット済）: {(pull_proc.stderr or '').strip()}"}

        push_proc = _run_git(["git", "-C", str(base_dir), "push", "origin", "main"], timeout=120)
        if push_proc.returncode != 0:
            return {"registry_synced": False, "sync_note": f"git push 失敗（ローカルはコミット済）: {(push_proc.stderr or push_proc.stdout or '').strip()}"}
    except (subprocess.TimeoutExpired, OSError) as err:
        return {"registry_synced": False, "sync_note": f"git 同期中断（手動 push で反映可能）: {err}"}

    return {"registry_synced": True, "sync_note": "origin/main へ同期済み（次回クラウド定期実行から自動反映）"}


def create_project_from_name(name, stack="auto", root=None, runner=None, sync_remote=True):
    """Create a private GitHub repo + develop branch + standard labels and register in factory-registry.json."""
    base = Path(root).resolve() if root else ROOT
    registry_path = base / "templates" / "factory-registry.json"
    registry = build_mise.load_registry(base, registry_path=registry_path)
    slug = onboard_repo.slugify_project_name(name)
    display_name = name.strip()
    owner = onboard_repo.default_owner_from_registry(registry)
    exec_fn = runner or subprocess.run
    if not owner:
        login_proc = exec_fn(
            ["gh", "api", "user", "--jq", ".login"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        if login_proc.returncode != 0 or not login_proc.stdout.strip():
            raise RuntimeError("GitHub オーナー名を取得できませんでした")
        owner = login_proc.stdout.strip()

    full_repo = f"{owner}/{slug}"
    entry = onboard_repo.build_repo_entry(
        repo_id=slug,
        name=display_name,
        repo=full_repo,
        stack=stack or "auto",
        cadence="hourly",
        integration_branch="develop",
        production_branch="main",
    )
    # Fail fast before mutating remote GitHub state
    onboard_repo.register_repo_in_registry(registry_path, entry, update=False, dry_run=True)

    onboard_repo.create_github_repo(
        full_repo,
        visibility="private",
        integration_branch="develop",
        dry_run=False,
        runner=exec_fn,
    )

    ensure_standard_labels(full_repo, registry.get("standard_labels") or [], exec_fn)

    onboard_repo.register_repo_in_registry(registry_path, entry, update=False, dry_run=False)
    sync_info = (
        sync_registry_to_git(base, registry_path, full_repo, runner=exec_fn)
        if sync_remote
        else {"registry_synced": False, "sync_note": ""}
    )
    return {
        "id": slug,
        "name": display_name,
        "repo": full_repo,
        "url": f"https://github.com/{full_repo}",
        **sync_info,
    }


def list_available_github_repos(root=None, runner=None):
    """List accessible non-archived GitHub repos not yet registered in factory-registry.json."""
    base = Path(root).resolve() if root else ROOT
    registry_path = base / "templates" / "factory-registry.json"
    registry = build_mise.load_registry(base, registry_path=registry_path)
    registered = {str(r.get("repo") or "").lower() for r in (registry.get("repos") or [])}
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        ["gh", "api", "user/repos?sort=pushed&per_page=50&affiliation=owner,collaborator,organization_member"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"GitHub リポジトリ一覧の取得に失敗しました: {proc.stderr.strip()}")
    raw_items = json.loads(proc.stdout or "[]")
    available = []
    for item in raw_items:
        if not isinstance(item, dict) or item.get("archived"):
            continue
        full_name = str(item.get("full_name") or "")
        if not full_name or full_name.lower() in registered:
            continue
        available.append({
            "full_name": full_name,
            "name": str(item.get("name") or full_name.split("/", 1)[-1]),
            "default_branch": str(item.get("default_branch") or "main"),
            "private": bool(item.get("private", False)),
        })
    return available


def connect_existing_repo(repo, name="", stack="auto", integration_branch="", root=None, runner=None, sync_remote=True):
    """Verify an existing GitHub repo, ensure standard Factory labels, and register in factory-registry.json."""
    base = Path(root).resolve() if root else ROOT
    registry_path = base / "templates" / "factory-registry.json"
    registry = build_mise.load_registry(base, registry_path=registry_path)
    exec_fn = runner or subprocess.run

    default_owner = onboard_repo.default_owner_from_registry(registry)
    if not default_owner and isinstance(repo, str) and "/" not in repo.strip() and not repo.strip().startswith(("http://", "https://")):
        login_proc = exec_fn(
            ["gh", "api", "user", "--jq", ".login"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        if login_proc.returncode == 0:
            default_owner = login_proc.stdout.strip()

    parsed_repo = onboard_repo.parse_repo_spec(repo, default_owner=default_owner)
    existing_repos = registry.get("repos") or []
    existing_repo_set = {str(r.get("repo") or "").lower() for r in existing_repos}
    existing_id_set = {str(r.get("id") or "") for r in existing_repos}
    if parsed_repo.lower() in existing_repo_set:
        raise ValueError(f"すでに登録済みのリポジトリです: {parsed_repo}")

    info = onboard_repo.inspect_github_repo(
        parsed_repo,
        integration_branch=(integration_branch or "").strip(),
        runner=exec_fn,
    )
    canonical_repo = info["repo"]
    if canonical_repo.lower() in existing_repo_set:
        raise ValueError(f"すでに登録済みのリポジトリです: {canonical_repo}")

    owner_part, repo_name_part = canonical_repo.split("/", 1)
    slug = onboard_repo.slugify_project_name(repo_name_part)
    if slug in existing_id_set:
        base_slug = onboard_repo.slugify_project_name(f"{owner_part}-{repo_name_part}")
        slug = base_slug
        suffix = 2
        while slug in existing_id_set:
            tail = f"-{suffix}"
            slug = f"{base_slug[: 32 - len(tail)].rstrip('-')}{tail}"
            suffix += 1

    display_name = (name or "").strip() or info["name"]
    entry = onboard_repo.build_repo_entry(
        repo_id=slug,
        name=display_name,
        repo=canonical_repo,
        stack=stack or "auto",
        cadence="hourly",
        integration_branch=info["integration_branch"],
        production_branch=info["production_branch"],
    )
    onboard_repo.register_repo_in_registry(registry_path, entry, update=False, dry_run=True)

    ensure_standard_labels(canonical_repo, registry.get("standard_labels") or [], exec_fn)

    onboard_repo.register_repo_in_registry(registry_path, entry, update=False, dry_run=False)
    sync_info = (
        sync_registry_to_git(base, registry_path, canonical_repo, runner=exec_fn)
        if sync_remote
        else {"registry_synced": False, "sync_note": ""}
    )
    return {
        "id": slug,
        "name": display_name,
        "repo": canonical_repo,
        "integration_branch": info["integration_branch"],
        "production_branch": info["production_branch"],
        "url": f"https://github.com/{canonical_repo}",
        **sync_info,
    }


def summarize_mise(mise):
    totals = mise.get("totals", {})
    repos = ", ".join(r["id"] for r in mise.get("repos", []))
    return (
        f"Software Factory ({repos}): queued={totals.get('queued', 0)}, "
        f"building={totals.get('building', 0)}, done={totals.get('done', 0)}, "
        f"confirmed={totals.get('confirmed', 0)}"
    )


def create_issue_in_registered_repo(repo_id, title, body="", priority="p2", root=None, runner=None):
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Issue タイトルは空でない文字列を指定する")
    if body is not None and not isinstance(body, str):
        raise ValueError("Issue 本文は文字列を指定する")
    prio = str(priority or "p2").lower()
    if prio not in build_mise.PRIORITY_RANKS:
        raise ValueError(f"priority は p0〜p3 を指定する: {priority}")
    clean_title = title.strip()
    target = resolve_registered_repo(repo_id, root=root)
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        [
            "gh", "issue", "create",
            "--repo", target["repo"],
            "--title", clean_title,
            "--body", body or "Software Factory UI から起票した agent-ready チケット。",
            "--label", "agent-ready",
            "--label", f"priority:{prio}",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh issue create 失敗: {proc.stderr.strip()}")
    url = proc.stdout.strip()
    number = url.rstrip("/").rsplit("/", 1)[-1] if "/" in url else ""
    return {"repo": target["repo"], "url": url, "issue_number": number, "priority": prio}


MAX_LINKED_CASCADE = 5


def _normalize_linked_numbers(raw, self_num):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("linked_numbers は整数の配列を指定する")
    out = []
    seen = {self_num}
    for item in raw:
        num = validate_item_number(item)
        if num in seen:
            continue
        seen.add(num)
        out.append(num)
        if len(out) >= MAX_LINKED_CASCADE:
            break
    return out


def _normalize_linked_targets(raw, self_num):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("linked_targets は {kind, number} の配列を指定する")
    out = []
    seen = {self_num}
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("linked_targets の要素はオブジェクトを指定する")
        kind = entry.get("kind")
        if kind not in ("pr", "issue"):
            raise ValueError("linked_targets.kind は pr または issue を指定する")
        num = validate_item_number(entry.get("number"))
        if num in seen:
            continue
        seen.add(num)
        out.append({"kind": kind, "number": num})
        if len(out) >= MAX_LINKED_CASCADE:
            break
    return out


def set_priority_in_registered_repo(repo_id, number, priority, linked_numbers=None, root=None, runner=None):
    item_num = validate_item_number(number)
    prio = str(priority or "").lower()
    if prio not in build_mise.PRIORITY_RANKS:
        raise ValueError(f"priority は p0〜p3 を指定する: {priority}")
    synced_nums = _normalize_linked_numbers(linked_numbers, item_num)
    target = resolve_registered_repo(repo_id, root=root)
    exec_fn = runner or subprocess.run
    for target_num in [item_num, *synced_nums]:
        for other in ("p0", "p1", "p2", "p3"):
            if other != prio:
                remove_label_if_present(target["repo"], target_num, f"priority:{other}", exec_fn)
        add_label(target["repo"], target_num, f"priority:{prio}", exec_fn)
    return {"repo": target["repo"], "number": item_num, "priority": prio, "synced_numbers": synced_nums}


def remove_label_if_present(repo_full_name, number, label_name, exec_fn):
    encoded = urllib.parse.quote(label_name, safe="")
    proc = exec_fn(
        ["gh", "api", "-X", "DELETE", f"repos/{repo_full_name}/issues/{number}/labels/{encoded}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0 and "404" not in (proc.stderr or "") and "Label does not exist" not in (proc.stderr or ""):
        raise RuntimeError(f"ラベル解除失敗 ({label_name}): {proc.stderr.strip()}")


def add_label(repo_full_name, number, label_name, exec_fn):
    payload = json.dumps({"labels": [label_name]})
    proc = exec_fn(
        ["gh", "api", "-X", "POST", f"repos/{repo_full_name}/issues/{number}/labels", "--input", "-"],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ラベル付与失敗 ({label_name}): {proc.stderr.strip()}")


def post_comment_in_registered_repo(repo_id, number, body, unblock=False, kind=None, is_merged=False, root=None, runner=None):
    item_num = validate_item_number(number)
    if not isinstance(body, str) or not body.strip():
        raise ValueError("コメント本文は空でない文字列を指定する")
    if kind is not None and kind not in ("pr", "issue"):
        raise ValueError("kind は pr または issue を指定する")
    target = resolve_registered_repo(repo_id, root=root)
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        [
            "gh", "api", "-X", "POST",
            f"repos/{target['repo']}/issues/{item_num}/comments",
            "-f", f"body={body.strip()}",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"コメント投稿失敗: {proc.stderr.strip()}")
    handed_label = None
    if unblock:
        if kind == "issue":
            set_issue_state(target["repo"], item_num, "open", exec_fn, state_reason="reopened")
        remove_label_if_present(target["repo"], item_num, "agent-blocked", exec_fn)
        remove_label_if_present(target["repo"], item_num, "owner-confirmed", exec_fn)
        remove_label_if_present(target["repo"], item_num, "agent-done", exec_fn)
        if kind == "pr" and not is_merged:
            add_label(target["repo"], item_num, "agent-pr-open", exec_fn)
            handed_label = "agent-pr-open"
        elif kind == "issue":
            add_label(target["repo"], item_num, "agent-ready", exec_fn)
            handed_label = "agent-ready"
    return {"repo": target["repo"], "number": item_num, "unblocked": bool(unblock), "handed_label": handed_label}


def update_label_in_registered_repo(repo_id, number, action, kind=None, linked_targets=None, root=None, runner=None):
    item_num = validate_item_number(number)
    if action not in VALID_LABEL_ACTIONS:
        raise ValueError(f"未対応の action です: {action}")
    if kind is not None and kind not in ("pr", "issue"):
        raise ValueError("kind は pr または issue を指定する")
    cascade_targets = _normalize_linked_targets(linked_targets, item_num) if action == "confirm" else []
    target = resolve_registered_repo(repo_id, root=root)
    exec_fn = runner or subprocess.run
    issue_state = None
    synced_targets = []
    if action == "unblock":
        remove_label_if_present(target["repo"], item_num, "agent-blocked", exec_fn)
    elif action == "ready":
        remove_label_if_present(target["repo"], item_num, "agent-blocked", exec_fn)
        add_label(target["repo"], item_num, "agent-ready", exec_fn)
    elif action == "block":
        add_label(target["repo"], item_num, "agent-blocked", exec_fn)
    elif action == "confirm":
        if kind == "issue":
            set_issue_state(target["repo"], item_num, "closed", exec_fn, state_reason="completed")
            issue_state = "closed"
        remove_label_if_present(target["repo"], item_num, "agent-done", exec_fn)
        remove_label_if_present(target["repo"], item_num, "agent-blocked", exec_fn)
        add_label(target["repo"], item_num, "owner-confirmed", exec_fn)
        for linked in cascade_targets:
            lnum = linked["number"]
            if linked["kind"] == "issue":
                set_issue_state(target["repo"], lnum, "closed", exec_fn, state_reason="completed")
            remove_label_if_present(target["repo"], lnum, "agent-done", exec_fn)
            remove_label_if_present(target["repo"], lnum, "agent-blocked", exec_fn)
            add_label(target["repo"], lnum, "owner-confirmed", exec_fn)
            synced_targets.append(linked)
    elif action == "close":
        if kind != "issue":
            raise ValueError("close は Issue のみ対象です")
        set_issue_state(target["repo"], item_num, "closed", exec_fn, state_reason="completed")
        issue_state = "closed"
        for lbl in ("agent-in-progress", "agent-pr-open", "agent-ready", "agent-blocked", "agent-done", "agent-proposal"):
            remove_label_if_present(target["repo"], item_num, lbl, exec_fn)
        add_label(target["repo"], item_num, "owner-confirmed", exec_fn)
    elif action == "reopen":
        if kind == "pr":
            raise ValueError("reopen は Issue のみ対象です")
        if kind == "issue":
            set_issue_state(target["repo"], item_num, "open", exec_fn, state_reason="reopened")
            issue_state = "open"
        remove_label_if_present(target["repo"], item_num, "owner-confirmed", exec_fn)
        remove_label_if_present(target["repo"], item_num, "agent-done", exec_fn)
        remove_label_if_present(target["repo"], item_num, "agent-blocked", exec_fn)
        add_label(target["repo"], item_num, "agent-ready", exec_fn)
    return {
        "repo": target["repo"],
        "number": item_num,
        "action": action,
        "issue_state": issue_state,
        "synced_targets": synced_targets,
    }


def handle_message(msg, fetcher=None, issue_runner=None, root=None):
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                "serverInfo": SERVER_INFO,
                "capabilities": {"tools": {}, "resources": {}},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": list_tools()}}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"resources": list_resources()}}

    if method == "resources/read":
        uri = params.get("uri")
        if uri != APP_URI:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": f"Unknown resource: {uri}"}}
        html = render_factory_html.render_html(None, mode="mcp-app")
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "contents": [
                    {
                        "uri": APP_URI,
                        "mimeType": "text/html;profile=mcp-app",
                        "text": html,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        }

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            if name in ("open_factory", "refresh_factory"):
                mise = fetch_mise(
                    repo_id=arguments.get("repo_id"),
                    fetcher=fetcher,
                    root=root,
                    refresh_usage_flag=(name == "refresh_factory"),
                    usage_runner=issue_runner,
                )
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": summarize_mise(mise)}],
                        "structuredContent": mise,
                    },
                }
            if name == "refresh_usage":
                usage = model_usage.collect_model_usage(Path(root).resolve() if root else ROOT, refresh=True)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": "Antigravity usage refreshed"}],
                        "structuredContent": {"model_usage": usage},
                    },
                }
            if name == "create_project":
                created_proj = create_project_from_name(
                    arguments.get("name"),
                    stack=arguments.get("stack") or "auto",
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Created & onboarded {created_proj['repo']}"}],
                        "structuredContent": {**created_proj, "mise": mise},
                    },
                }
            if name == "list_available_repos":
                repos = list_available_github_repos(root=root, runner=issue_runner)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Found {len(repos)} available repositories"}],
                        "structuredContent": {"repos": repos},
                    },
                }
            if name == "connect_repo":
                connected = connect_existing_repo(
                    arguments.get("repo"),
                    name=arguments.get("name") or "",
                    stack=arguments.get("stack") or "auto",
                    integration_branch=arguments.get("integration_branch") or "",
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Connected existing repo {connected['repo']}"}],
                        "structuredContent": {**connected, "mise": mise},
                    },
                }
            if name == "run_lifecycle_gc":
                mise = fetch_mise(fetcher=fetcher, root=root)
                gc_result = lifecycle_gc.run_gc(
                    mise=mise,
                    dry_run=not bool(arguments.get("apply", False)),
                    allow_delete=bool(arguments.get("allow_delete", False)),
                )
                mise["lifecycle"] = gc_result
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Lifecycle GC: archived={len(gc_result['archived'])}, deleted={len(gc_result['deleted'])}"}],
                        "structuredContent": {"lifecycle": gc_result, "mise": mise},
                    },
                }
            if name == "create_ready_issue":
                created = create_issue_in_registered_repo(
                    arguments.get("repo_id"),
                    arguments.get("title"),
                    arguments.get("body", ""),
                    priority=arguments.get("priority", "p2"),
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Created {created['url']}"}],
                        "structuredContent": {**created, "mise": mise},
                    },
                }
            if name == "set_item_priority":
                updated = set_priority_in_registered_repo(
                    arguments.get("repo_id"),
                    arguments.get("number"),
                    arguments.get("priority"),
                    linked_numbers=arguments.get("linked_numbers"),
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Set {updated['repo']}#{updated['number']} to {updated['priority'].upper()}"}],
                        "structuredContent": {**updated, "mise": mise},
                    },
                }
            if name == "post_comment":
                posted = post_comment_in_registered_repo(
                    arguments.get("repo_id"),
                    arguments.get("number"),
                    arguments.get("body"),
                    unblock=bool(arguments.get("unblock", False)),
                    kind=arguments.get("kind"),
                    is_merged=bool(arguments.get("is_merged", False)),
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Commented on {posted['repo']}#{posted['number']}"}],
                        "structuredContent": {**posted, "mise": mise},
                    },
                }
            if name == "update_item_label":
                updated = update_label_in_registered_repo(
                    arguments.get("repo_id"),
                    arguments.get("number"),
                    arguments.get("action"),
                    kind=arguments.get("kind"),
                    linked_targets=arguments.get("linked_targets"),
                    root=root,
                    runner=issue_runner,
                )
                mise = fetch_mise(fetcher=fetcher, root=root)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Updated {updated['repo']}#{updated['number']} ({updated['action']})"}],
                        "structuredContent": {**updated, "mise": mise},
                    },
                }
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
        except Exception as err:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": str(err)}],
                },
            }

    if msg_id is not None:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return None


def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict):
            continue
        resp = handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
