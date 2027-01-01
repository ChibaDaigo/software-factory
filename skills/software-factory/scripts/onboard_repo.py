#!/usr/bin/env python3
"""Onboard a new GitHub repository into Software Factory in one command."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402

REPO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SINGLE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")


def _is_valid_owner_repo(repo):
    if not isinstance(repo, str) or not OWNER_REPO_RE.fullmatch(repo):
        return False
    owner_part, name_part = repo.split("/", 1)
    return (
        owner_part not in (".", "..")
        and name_part not in (".", "..")
        and not owner_part.startswith("-")
        and not name_part.startswith("-")
        and bool(SINGLE_SEGMENT_RE.fullmatch(owner_part))
        and bool(SINGLE_SEGMENT_RE.fullmatch(name_part))
    )


def _is_valid_branch(branch):
    if not isinstance(branch, str) or not BRANCH_RE.fullmatch(branch):
        return False
    if ".." in branch or "//" in branch or branch.startswith(("/", "-")) or branch.endswith("/"):
        return False
    return True


def parse_repo_spec(raw, default_owner=""):
    """Normalize 'owner/repo', GitHub URL, or short repo name into a validated 'owner/repo'."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("リポジトリ名または GitHub URL を入力してください")
    text = raw.strip()
    if text.lower().startswith(("https://", "http://")):
        parsed = urllib.parse.urlparse(text)
        host = (parsed.hostname or "").lower()
        if host not in ("github.com", "www.github.com"):
            raise ValueError("GitHub の URL（https://github.com/owner/repo）を指定してください")
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) < 2:
            raise ValueError("GitHub URL に owner/repo が含まれていません")
        owner = parts[0]
        repo_name = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
        candidate = f"{owner}/{repo_name}"
    elif "/" in text:
        parts = text.strip("/").split("/")
        if len(parts) != 2:
            raise ValueError("owner/repo 形式で指定してください（例: ChibaDaigo/my-app）")
        owner = parts[0]
        repo_name = parts[1][:-4] if parts[1].endswith(".git") else parts[1]
        candidate = f"{owner}/{repo_name}"
    else:
        owner = (default_owner or "").strip()
        if not owner:
            raise ValueError("owner/repo 形式で指定してください（例: ChibaDaigo/my-app）")
        repo_name = text[:-4] if text.endswith(".git") else text
        candidate = f"{owner}/{repo_name}"

    if not _is_valid_owner_repo(candidate):
        raise ValueError(f"不正なリポジトリ指定です: {raw!r}（owner/repo 形式で指定してください）")
    return candidate


def inspect_github_repo(repo, integration_branch="", runner=None):
    """Verify an existing GitHub repository via gh API and detect default/integration branches."""
    if not _is_valid_owner_repo(repo):
        raise ValueError(f"invalid repo: {repo!r} (expected owner/repo)")
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        ["gh", "api", f"repos/{repo}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"既存リポジトリを取得できませんでした ({repo}): {proc.stderr.strip()}")
    try:
        data = json.loads(proc.stdout or "")
    except json.JSONDecodeError as err:
        raise RuntimeError(f"リポジトリ情報の解析に失敗しました ({repo}): {err}") from err
    if not isinstance(data, dict) or not data.get("full_name"):
        raise RuntimeError(f"リポジトリ情報が不正です ({repo})")
    if data.get("archived"):
        raise ValueError(f"アーカイブ済みのリポジトリは接続できません: {data.get('full_name')}")
    full_name = str(data["full_name"])
    repo_name = str(data.get("name") or full_name.split("/", 1)[1])
    default_branch = str(data.get("default_branch") or "main")
    if not _is_valid_owner_repo(full_name) or not _is_valid_branch(default_branch):
        raise RuntimeError(f"リポジトリ情報の検証に失敗しました: {full_name}")

    requested_integ = (integration_branch or "").strip()
    if requested_integ:
        if not _is_valid_branch(requested_integ):
            raise ValueError(f"不正なブランチ名です: {requested_integ!r}")
        encoded = urllib.parse.quote(requested_integ, safe="")
        br_proc = exec_fn(
            ["gh", "api", f"repos/{full_name}/branches/{encoded}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        if br_proc.returncode != 0:
            raise RuntimeError(
                f"指定された統合ブランチ '{requested_integ}' が {full_name} に存在しません: {br_proc.stderr.strip()}"
            )
        resolved_integ = requested_integ
        has_integ = requested_integ != default_branch
    else:
        dev_proc = exec_fn(
            ["gh", "api", f"repos/{full_name}/branches/develop"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=15,
        )
        if dev_proc.returncode == 0:
            resolved_integ = "develop"
            has_integ = True
        else:
            resolved_integ = default_branch
            has_integ = False

    return {
        "repo": full_name,
        "name": repo_name,
        "production_branch": default_branch,
        "integration_branch": resolved_integ,
        "has_integration_branch": has_integ,
        "private": bool(data.get("private", False)),
    }


def slugify_project_name(name):
    """Derive a safe lowercase ASCII slug from a user-provided project name."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("プロジェクト名を入力してください")
    raw = name.strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:32].rstrip("-")
    if not slug or not REPO_ID_RE.fullmatch(slug):
        raise ValueError("プロジェクト名には英数字を含めてください（例: my-app, Orbit）")
    return slug


def default_owner_from_registry(registry):
    for item in registry.get("repos") or []:
        repo = item.get("repo") or ""
        if "/" in repo:
            return repo.split("/", 1)[0]
    return ""

STACK_PRESETS = {
    "auto": {
        "thin_ci_checks": [],
        "verify_commands": [],
        "ui_verify_commands": [],
        "proof_globs": [],
        "verify_mode": "auto",
    },
    "node-pnpm": {
        "thin_ci_checks": ["Lint / Typecheck", "gitleaks (secret scan)"],
        "verify_commands": ["pnpm lint", "pnpm typecheck", "pnpm test"],
        "ui_verify_commands": [],
        "proof_globs": ["test-results/**/*.webm", "playwright-report/**/*.webm"],
    },
    "rust": {
        "thin_ci_checks": ["Cargo Check & Clippy", "gitleaks (secret scan)"],
        "verify_commands": ["cargo fmt --check", "cargo clippy --all-targets -- -D warnings", "cargo test"],
        "ui_verify_commands": [],
        "proof_globs": [],
    },
    "python": {
        "thin_ci_checks": ["Lint & Test", "gitleaks (secret scan)"],
        "verify_commands": ["python3 -m unittest discover"],
        "ui_verify_commands": [],
        "proof_globs": [],
    },
    "custom": {
        "thin_ci_checks": ["gitleaks (secret scan)"],
        "verify_commands": [],
        "ui_verify_commands": [],
        "proof_globs": [],
    },
}


def build_repo_entry(
    repo_id,
    name,
    repo,
    stack="node-pnpm",
    cadence="hourly",
    integration_branch="develop",
    production_branch="main",
    automerge_dependabot=None,
):
    if not REPO_ID_RE.fullmatch(repo_id):
        raise ValueError(f"invalid --id: {repo_id!r} (lowercase alphanumeric and hyphens only)")
    if not _is_valid_owner_repo(repo):
        raise ValueError(f"invalid --repo: {repo!r} (expected owner/repo)")
    if not _is_valid_branch(integration_branch) or not _is_valid_branch(production_branch):
        raise ValueError("invalid branch name")
    if stack not in STACK_PRESETS:
        raise ValueError(f"unsupported stack: {stack!r}")

    preset = STACK_PRESETS[stack]
    if automerge_dependabot is None:
        automerge_dependabot = integration_branch != production_branch

    schedule = "CRON_TZ=Asia/Tokyo 0 * * * *" if cadence == "hourly" else "CRON_TZ=Asia/Tokyo 0 9 * * *"
    entry = {
        "id": repo_id,
        "name": name or repo_id,
        "repo": repo,
        "cadence": cadence,
        "schedule": schedule,
        "integration_branch": integration_branch,
        "production_branch": production_branch,
        "runbook": "docs/factory/project-goals.md",
        "max_attempts": 2,
        "automerge_dependabot": {
            "enabled": bool(automerge_dependabot),
            "base_branch": integration_branch,
            "allow_patch": bool(automerge_dependabot),
            "allow_minor_from_major": 1 if automerge_dependabot else None,
        },
        "nits_review": {
            "enabled": True,
            "gate_precision": 0.9,
            "base_ref": f"origin/{integration_branch}",
        },
        "thin_ci_checks": list(preset["thin_ci_checks"]),
        "verify_commands": list(preset["verify_commands"]),
        "ui_verify_commands": list(preset["ui_verify_commands"]),
        "decision_guides_template": "templates/factory-decision-guides/",
        "proof_globs": list(preset["proof_globs"]),
    }
    if preset.get("verify_mode"):
        entry["verify_mode"] = preset["verify_mode"]
    return entry


def register_repo_in_registry(registry_path, entry, update=False, dry_run=False):
    path = Path(registry_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    repos = data.get("repos") or []
    existing_idx = None
    target_repo_lower = entry["repo"].lower()
    for idx, item in enumerate(repos):
        if item.get("id") == entry["id"] or str(item.get("repo") or "").lower() == target_repo_lower:
            existing_idx = idx
            break

    if existing_idx is not None:
        if not update:
            raise ValueError(f"repository already registered: {entry['id']} / {entry['repo']} (pass --update to replace)")
        repos[existing_idx] = entry
        action = "updated"
    else:
        repos.append(entry)
        action = "added"

    data["repos"] = repos
    if not dry_run:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return action


def scaffold_repo_docs(root, target_dir, dry_run=False):
    target = Path(target_dir).resolve()
    if not target.is_dir():
        raise ValueError(f"scaffold target directory does not exist: {target}")

    copies = []
    guides_src = Path(root) / "templates" / "factory-decision-guides"
    if guides_src.is_dir():
        for src in sorted(guides_src.glob("*.md")):
            dst = target / "docs" / "factory" / src.name
            if not dst.exists():
                copies.append((src, dst))

    design_src = Path(root) / "templates" / "DESIGN.md"
    if design_src.is_file():
        dst = target / "docs" / "DESIGN.md"
        if not dst.exists():
            copies.append((design_src, dst))

    created = []
    for src, dst in copies:
        created.append(str(dst))
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    return created


def create_github_repo(repo, visibility="private", integration_branch="develop", dry_run=False, runner=None):
    if visibility not in {"private", "public"}:
        raise ValueError(f"invalid visibility: {visibility!r}")
    if not OWNER_REPO_RE.fullmatch(repo):
        raise ValueError(f"invalid repo: {repo!r} (expected owner/repo)")
    if dry_run:
        return {"created": False, "dry_run": True, "repo": repo, "visibility": visibility}
    exec_fn = runner or subprocess.run
    owner, repo_name = repo.split("/", 1)
    login_proc = exec_fn(
        ["gh", "api", "user", "--jq", ".login"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=15,
    )
    login = login_proc.stdout.strip() if login_proc.returncode == 0 else ""
    endpoint = "user/repos" if (not login or owner.lower() == login.lower()) else f"orgs/{owner}/repos"
    payload = json.dumps({"name": repo_name, "private": visibility == "private", "auto_init": True})
    create_proc = exec_fn(
        ["gh", "api", "-X", "POST", endpoint, "--input", "-"],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
    )
    if create_proc.returncode != 0:
        raise RuntimeError(f"GitHub リポジトリ作成失敗: {create_proc.stderr.strip()}")
    created_data = json.loads(create_proc.stdout or "{}") if (create_proc.stdout or "").strip().startswith("{") else {}
    default_branch = created_data.get("default_branch") or "main"
    if integration_branch != default_branch:
        sha_proc = exec_fn(
            ["gh", "api", f"repos/{repo}/git/ref/heads/{default_branch}", "--jq", ".object.sha"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if sha_proc.returncode != 0 or not sha_proc.stdout.strip():
            raise RuntimeError(f"{default_branch} ブランチ SHA 取得失敗: {sha_proc.stderr.strip()}")
        dev_proc = exec_fn(
            [
                "gh",
                "api",
                "--method",
                "POST",
                f"repos/{repo}/git/refs",
                "-f",
                f"ref=refs/heads/{integration_branch}",
                "-f",
                f"sha={sha_proc.stdout.strip()}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if dev_proc.returncode != 0:
            raise RuntimeError(f"{integration_branch} ブランチ作成失敗: {dev_proc.stderr.strip()}")
    return {"created": True, "repo": repo, "visibility": visibility, "integration_branch": integration_branch}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Onboard a new GitHub repository into Software Factory.")
    parser.add_argument("--id", required=True, help="Short slug id (e.g. my-app)")
    parser.add_argument("--name", help="Display name (defaults to --id)")
    parser.add_argument("--repo", required=True, help="GitHub owner/repo (e.g. ChibaDaigo/my-app)")
    parser.add_argument("--stack", choices=sorted(STACK_PRESETS.keys()), default="node-pnpm")
    parser.add_argument("--cadence", choices=["hourly", "daily"], default="hourly")
    parser.add_argument("--integration-branch", default="develop")
    parser.add_argument("--production-branch", default="main")
    parser.add_argument("--no-automerge-deps", action="store_true", help="Disable Dependabot auto-merge")
    parser.add_argument("--update", action="store_true", help="Replace existing registry entry if present")
    parser.add_argument("--create-github-repo", action="store_true", help="Create the GitHub repo via gh CLI first")
    parser.add_argument("--visibility", choices=["private", "public"], default="private")
    parser.add_argument("--init-labels", action="store_true", help="Create the 4 standard Factory labels on GitHub")
    parser.add_argument("--scaffold-dir", help="Local clone path to copy docs/factory/* and docs/DESIGN.md templates into")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing files or calling GitHub")
    parser.add_argument("--root", help="agent-utils root override")
    parser.add_argument("--registry", help="Registry JSON path override")
    args = parser.parse_args(argv)

    root = build_mise.resolve_root(args.root)
    registry_path = Path(args.registry) if args.registry else root / "templates" / "factory-registry.json"

    automerge = False if args.no_automerge_deps else None
    entry = build_repo_entry(
        repo_id=args.id,
        name=args.name or args.id,
        repo=args.repo,
        stack=args.stack,
        cadence=args.cadence,
        integration_branch=args.integration_branch,
        production_branch=args.production_branch,
        automerge_dependabot=automerge,
    )

    result = {"entry": entry, "dry_run": args.dry_run}

    # Validate registry collision before mutating remote GitHub state.
    register_repo_in_registry(registry_path, entry, update=args.update, dry_run=True)

    if args.create_github_repo:
        result["github_repo"] = create_github_repo(
            args.repo,
            visibility=args.visibility,
            integration_branch=args.integration_branch,
            dry_run=args.dry_run,
        )

    result["registry_action"] = register_repo_in_registry(
        registry_path, entry, update=args.update, dry_run=args.dry_run
    )

    if args.init_labels:
        if args.dry_run:
            result["labels"] = "dry_run_skip"
        else:
            registry = build_mise.load_registry(root, registry_path=registry_path)
            build_mise.init_labels(args.repo, registry)
            result["labels"] = "initialized"

    if args.scaffold_dir:
        result["scaffolded_files"] = scaffold_repo_docs(root, args.scaffold_dir, dry_run=args.dry_run)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
