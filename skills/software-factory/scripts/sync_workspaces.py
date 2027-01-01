#!/usr/bin/env python3
"""Clone or fetch local workspaces for all Factory repositories needed in the current cycle."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402
import onboard_repo  # noqa: E402


def _resolve_target_repo_ids(registry, mise=None, repo_ids=None, sync_all=False, all_orders=False):
    if repo_ids:
        seen = []
        for rid in repo_ids:
            if rid not in seen:
                seen.append(rid)
        return seen
    if sync_all or mise is None:
        return [str(cfg.get("id") or "") for cfg in (registry.get("repos") or [])]
    source_orders = mise.get("orders") if all_orders else (mise.get("cycle_orders") or mise.get("orders") or [])
    seen = []
    for order in source_orders or []:
        rid = str(order.get("repo_id") or "")
        if rid and rid not in seen:
            seen.append(rid)
    return seen


def sync_target_repos(
    registry,
    workspace_root,
    mise=None,
    repo_ids=None,
    sync_all=False,
    all_orders=False,
    runner=None,
):
    """Ensure local git clones exist and have fresh origin refs for all targeted repos."""
    exec_fn = runner or subprocess.run
    base_dir = Path(workspace_root).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    by_id = {str(cfg.get("id") or ""): cfg for cfg in (registry.get("repos") or [])}
    targets = _resolve_target_repo_ids(
        registry, mise=mise, repo_ids=repo_ids, sync_all=sync_all, all_orders=all_orders
    )

    synced = []
    errors = []
    for rid in targets:
        cfg = by_id.get(rid)
        if cfg is None:
            errors.append({"repo_id": rid, "repo": "", "error": f"未登録の repo_id です: {rid}"})
            continue
        repo_full = str(cfg.get("repo") or "")
        integ_branch = str(cfg.get("integration_branch") or "develop")
        prod_branch = str(cfg.get("production_branch") or "main")
        if not onboard_repo.REPO_ID_RE.fullmatch(rid):
            errors.append({"repo_id": rid, "repo": repo_full, "error": f"不正な repo_id です: {rid}"})
            continue
        if not onboard_repo._is_valid_owner_repo(repo_full):
            errors.append({"repo_id": rid, "repo": repo_full, "error": f"不正な repo 指定です: {repo_full}"})
            continue
        if not onboard_repo._is_valid_branch(integ_branch):
            errors.append({"repo_id": rid, "repo": repo_full, "error": f"不正な integration_branch です: {integ_branch}"})
            continue

        dest = (base_dir / rid).resolve()
        if dest.parent != base_dir:
            errors.append({"repo_id": rid, "repo": repo_full, "error": "workspace_root 外へのパスは許可されません"})
            continue

        try:
            if (dest / ".git").exists():
                fetch_proc = exec_fn(
                    ["git", "-C", str(dest), "fetch", "--prune", "origin"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=90,
                )
                if fetch_proc.returncode != 0:
                    raise RuntimeError(f"git fetch 失敗: {(fetch_proc.stderr or fetch_proc.stdout or '').strip()}")
                status_proc = exec_fn(
                    ["git", "-C", str(dest), "status", "--porcelain"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=20,
                )
                dirty = bool((status_proc.stdout or "").strip())
                action = "fetched"
            elif dest.exists():
                raise RuntimeError(f"既存ディレクトリが git リポジトリではありません: {dest}")
            else:
                clone_proc = exec_fn(
                    ["gh", "repo", "clone", repo_full, str(dest)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=180,
                )
                if clone_proc.returncode != 0:
                    raise RuntimeError(f"gh repo clone 失敗: {(clone_proc.stderr or clone_proc.stdout or '').strip()}")
                dirty = False
                action = "cloned"

            head_proc = exec_fn(
                ["git", "-C", str(dest), "rev-parse", "HEAD"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15,
            )
            head_sha = (head_proc.stdout or "").strip() if head_proc.returncode == 0 else ""
            synced.append({
                "repo_id": rid,
                "repo": repo_full,
                "path": str(dest),
                "action": action,
                "dirty": dirty,
                "integration_branch": integ_branch,
                "production_branch": prod_branch,
                "head_sha": head_sha,
            })
        except Exception as err:  # noqa: BLE001
            errors.append({"repo_id": rid, "repo": repo_full, "error": str(err)})

    return {
        "workspace_root": str(base_dir),
        "synced": synced,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Clone/fetch local workspaces for active Software Factory repos.")
    parser.add_argument("--workspace-root", required=True, help="Directory under which <repo_id> clones live")
    parser.add_argument("--mise", help="Path to mise.json produced by build_mise.py")
    parser.add_argument("--repo-id", action="append", default=[], help="Specific repo_id(s) to sync")
    parser.add_argument("--all", action="store_true", help="Sync all repos registered in factory-registry.json")
    parser.add_argument("--all-orders", action="store_true", help="Sync repos from full mise.orders instead of mise.cycle_orders")
    parser.add_argument("--root", help="agent-utils root override")
    parser.add_argument("--registry", help="Custom factory-registry.json path")
    args = parser.parse_args(argv)

    root = build_mise.resolve_root(args.root)
    registry = build_mise.load_registry(root, args.registry)
    mise = json.loads(Path(args.mise).read_text(encoding="utf-8")) if args.mise else None
    result = sync_target_repos(
        registry,
        args.workspace_root,
        mise=mise,
        repo_ids=args.repo_id or None,
        sync_all=args.all,
        all_orders=args.all_orders,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if (result["errors"] and not result["synced"]) else 0


if __name__ == "__main__":
    sys.exit(main())
