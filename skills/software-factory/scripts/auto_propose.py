#!/usr/bin/env python3
"""Autonomous high-ROI ticket proposer & reversible auto-adopter for Software Factory.

Maximizes autonomous execution while strictly bounding human review burden:
  - Track A (auto_adopt): reversible improvements that touch neither safety
    boundaries nor product direction are auto-ticketed with `agent-ready` so
    the autonomous cycle implements and merges them into `develop` without
    waiting on human confirmation.
  - Track B (needs_human): irreversible / safety-boundary / product-direction
    proposals are filtered by impact and net ROI (impact - burden * 5) and
    capped strictly by `max_open_human_proposals` (default 3) so only the
    highest-leverage proposals ever enter `確認待ち`.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402
import onboard_repo  # noqa: E402

PROPOSAL_KEY_RE = re.compile(r"<!--\s*factory-proposal-key:([a-zA-Z0-9._:-]+)\s*-->")
DEFAULT_POLICY = {
    "min_impact_score": 65,
    "min_net_score": 40,
    "max_open_human_proposals": 3,
    "max_open_auto_proposals": 10,
}


def normalize_proposal_key(candidate):
    raw = str(candidate.get("key") or candidate.get("title") or "").strip().lower()
    if not raw:
        raise ValueError("candidate requires non-empty key or title")
    slug = re.sub(r"[^a-z0-9._:-]+", "-", raw).strip("-")
    if len(slug) <= 48 and slug:
        return slug
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"prop-{digest}"


def score_candidate(candidate):
    impact = int(candidate.get("impact_score", 0))
    burden = max(0, min(10, int(candidate.get("review_burden", 3))))
    net_score = max(0, min(100, impact - burden * 5))
    explicit_prio = str(candidate.get("priority") or "").lower()
    if explicit_prio in build_mise.PRIORITY_RANKS:
        prio = explicit_prio
    elif net_score >= 80:
        prio = "p0"
    elif net_score >= 65:
        prio = "p1"
    elif net_score >= 50:
        prio = "p2"
    else:
        prio = "p3"
    return {
        "impact_score": impact,
        "review_burden": burden,
        "net_score": net_score,
        "priority": prio,
        "priority_rank": build_mise.PRIORITY_RANKS[prio],
    }


def is_auto_adoptable(candidate):
    # Fail closed: require explicit False for both boundary flags before auto-adopting.
    return (
        candidate.get("reversible") is True
        and candidate.get("touches_safety_boundary") is False
        and candidate.get("touches_product_direction") is False
    )


def extract_open_proposal_stats(open_issues):
    existing_keys = set()
    open_human = 0
    open_auto = 0
    for issue in open_issues or []:
        body = str(issue.get("body") or "")
        for m in PROPOSAL_KEY_RE.finditer(body):
            existing_keys.add(m.group(1).lower())
        labels = build_mise.label_names(issue)
        if "agent-proposal" in labels:
            if labels & {"agent-ready", "agent-in-progress", "agent-pr-open"}:
                open_auto += 1
            else:
                open_human += 1
    return existing_keys, open_auto, open_human


def plan_proposals(candidates, open_issues=None, policy=None):
    """Filter, score, deduplicate, and cap candidates into auto_adopt vs needs_human."""
    cfg = {**DEFAULT_POLICY, **(policy or {})}
    min_impact = int(cfg["min_impact_score"])
    min_net = int(cfg["min_net_score"])
    max_human = int(cfg["max_open_human_proposals"])
    max_auto = int(cfg["max_open_auto_proposals"])

    existing_keys, open_auto, open_human = extract_open_proposal_stats(open_issues)
    seen_batch = set()

    auto_pool = []
    human_pool = []
    skipped_duplicate = []
    dropped_low_roi = []

    for raw in candidates or []:
        key = normalize_proposal_key(raw)
        if key in existing_keys or key in seen_batch:
            skipped_duplicate.append({"key": key, "title": raw.get("title", "")})
            continue
        seen_batch.add(key)

        scored = score_candidate(raw)
        if scored["impact_score"] < min_impact or scored["net_score"] < min_net:
            dropped_low_roi.append({
                "key": key,
                "title": raw.get("title", ""),
                "impact_score": scored["impact_score"],
                "net_score": scored["net_score"],
            })
            continue

        item = {
            "key": key,
            "title": str(raw.get("title") or key).strip(),
            "body": str(raw.get("body") or "").strip(),
            **scored,
            "track": "auto_adopt" if is_auto_adoptable(raw) else "needs_human",
        }
        if item["track"] == "auto_adopt":
            item["labels"] = ["agent-proposal", "agent-ready", f"priority:{item['priority']}"]
            auto_pool.append(item)
        else:
            item["labels"] = ["agent-proposal", f"priority:{item['priority']}"]
            human_pool.append(item)

    sort_key = lambda x: (x["priority_rank"], -x["net_score"], -x["impact_score"], x["key"])
    auto_pool.sort(key=sort_key)
    human_pool.sort(key=sort_key)

    auto_budget = max(0, max_auto - open_auto)
    human_budget = max(0, max_human - open_human)

    selected_auto = auto_pool[:auto_budget]
    deferred_auto = auto_pool[auto_budget:]
    selected_human = human_pool[:human_budget]
    deferred_human = human_pool[human_budget:]

    return {
        "policy": cfg,
        "existing_open": {"auto": open_auto, "human": open_human},
        "auto_adopt": selected_auto,
        "needs_human": selected_human,
        "deferred_by_cap": deferred_auto + deferred_human,
        "dropped_low_roi": dropped_low_roi,
        "skipped_duplicate": skipped_duplicate,
    }


def scan_repo_signals(workdir, runner=None):
    """Collect deterministic local improvement candidates (currently high-precision nits)."""
    exec_fn = runner or subprocess.run
    candidates = []
    nits_bin = shutil.which("nits") or (
        str(Path.home() / ".local" / "bin" / "nits")
        if (Path.home() / ".local" / "bin" / "nits").is_file()
        else None
    )
    if nits_bin:
        proc = exec_fn(
            [nits_bin, "check", "--gate", "0.90", "--json", str(Path(workdir).resolve())],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )
        stdout = (proc.stdout or "").strip()
        if stdout.startswith("{"):
            data = json.loads(stdout)
            for rep in data.get("reports") or []:
                findings = rep.get("findings") or []
                if not findings:
                    continue
                rel = str(rep.get("path") or "unknown")
                rules = sorted({str(f.get("rule") or "nits") for f in findings})
                candidates.append({
                    "key": f"nits-{hashlib.sha256(rel.encode('utf-8')).hexdigest()[:10]}",
                    "title": f"[Auto] {Path(rel).name} の高精度静的指摘 ({len(findings)}件) を修正",
                    "body": f"`nits check --gate 0.90` が `{rel}` で検出した規則: {', '.join(rules)}",
                    "impact_score": 82,
                    "review_burden": 1,
                    "reversible": True,
                    "touches_safety_boundary": False,
                    "touches_product_direction": False,
                    "priority": "p1",
                })
    return candidates


def fetch_open_issues_with_body(repo_full_name, runner=None):
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        ["gh", "issue", "list", "--repo", repo_full_name, "--state", "open", "--limit", "100", "--json", "number,title,body,labels"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh issue list 失敗: {proc.stderr.strip()}")
    return json.loads(proc.stdout or "[]")


def apply_proposal_plan(repo_full_name, plan, runner=None):
    exec_fn = runner or subprocess.run
    created = []
    for item in plan["auto_adopt"] + plan["needs_human"]:
        marker = f"<!-- factory-proposal-key:{item['key']} -->"
        header = (
            f"種別: {'自律取り込み (agent-ready)' if item['track'] == 'auto_adopt' else '高効果提案 (本人判断待ち)'}\n"
            f"優先度: {item['priority'].upper()} / 効果スコア: {item['impact_score']} / 純ROI: {item['net_score']}\n\n"
        )
        body = f"{header}{item['body']}\n\n{marker}"
        cmd = [
            "gh", "issue", "create",
            "--repo", repo_full_name,
            "--title", item["title"],
            "--body", body,
        ]
        for lbl in item["labels"]:
            cmd.extend(["--label", lbl])
        proc = exec_fn(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=25)
        if proc.returncode != 0:
            raise RuntimeError(f"自動起票失敗 ({item['key']}): {proc.stderr.strip()}")
        created.append({"key": item["key"], "track": item["track"], "priority": item["priority"], "url": proc.stdout.strip()})
    return created


def run_multi_repo_propose(
    registry,
    workspace_root,
    apply_changes=False,
    scanner=None,
    issues_fetcher=None,
    applier=None,
):
    """Scan all registered repos present under workspace_root, isolating per-repo errors."""
    base_dir = Path(workspace_root).resolve()
    scan_fn = scanner or scan_repo_signals
    fetch_fn = issues_fetcher or fetch_open_issues_with_body
    apply_fn = applier or apply_proposal_plan
    policy = registry.get("auto_propose_policy")

    repos_out = []
    skipped_missing = []
    errors = []
    for cfg in registry.get("repos", []):
        rid = str(cfg.get("id") or "")
        repo_full = str(cfg.get("repo") or "")
        if not onboard_repo.REPO_ID_RE.fullmatch(rid):
            errors.append({"repo_id": rid, "repo": repo_full, "error": f"不正な repo_id です: {rid}"})
            continue
        if not onboard_repo._is_valid_owner_repo(repo_full):
            errors.append({"repo_id": rid, "repo": repo_full, "error": f"不正な repo 指定です: {repo_full}"})
            continue
        workdir = (base_dir / rid).resolve()
        if workdir.parent != base_dir:
            errors.append({"repo_id": rid, "repo": repo_full, "error": "workspace_root 外へのパスは許可されません"})
            continue
        if not workdir.is_dir():
            skipped_missing.append(rid)
            continue
        try:
            candidates = list(scan_fn(workdir))
            open_issues = fetch_fn(repo_full)
            plan = plan_proposals(candidates, open_issues=open_issues, policy=policy)
            created = apply_fn(repo_full, plan) if apply_changes else []
            repos_out.append({
                "repo_id": rid,
                "repo": repo_full,
                "plan": plan,
                "created": created,
            })
        except Exception as err:  # noqa: BLE001
            errors.append({"repo_id": rid, "repo": repo_full, "error": str(err)})

    return {
        "dry_run": not apply_changes,
        "workspace_root": str(base_dir),
        "repos": repos_out,
        "skipped_missing_workdir": skipped_missing,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Filter and auto-propose high-ROI Factory tickets.")
    parser.add_argument("--repo-id", help="Registered Factory repo_id (omit when using --all)")
    parser.add_argument("--all", action="store_true", help="Scan all registered repos present under --workspace-root")
    parser.add_argument("--workspace-root", help="Directory containing <repo_id> clones (required with --all)")
    parser.add_argument("--candidates", help="Optional JSON file of candidate proposals")
    parser.add_argument("--scan-dir", help="Optional local repo directory to scan for deterministic improvement signals")
    parser.add_argument("--apply", action="store_true", help="Create GitHub Issues (defaults to dry-run)")
    parser.add_argument("--root", help="agent-utils root override")
    args = parser.parse_args(argv)

    root = build_mise.resolve_root(args.root)
    registry = build_mise.load_registry(root)

    if args.all:
        if args.repo_id or args.candidates or args.scan_dir:
            raise ValueError("--all は --repo-id / --candidates / --scan-dir と併用できません")
        if not args.workspace_root:
            raise ValueError("--all 使用時は --workspace-root を指定する")
        out = run_multi_repo_propose(registry, args.workspace_root, apply_changes=args.apply)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 1 if (out["errors"] and not out["repos"]) else 0

    if not args.repo_id:
        raise ValueError("--repo-id または --all を指定する")
    repo_cfg = next((r for r in registry.get("repos", []) if r["id"] == args.repo_id), None)
    if repo_cfg is None:
        raise ValueError(f"未登録の repo_id です: {args.repo_id}")

    candidates = []
    if args.candidates:
        candidates.extend(json.loads(Path(args.candidates).read_text(encoding="utf-8")))
    if args.scan_dir:
        candidates.extend(scan_repo_signals(args.scan_dir))

    open_issues = fetch_open_issues_with_body(repo_cfg["repo"])
    plan = plan_proposals(candidates, open_issues=open_issues, policy=registry.get("auto_propose_policy"))
    out = {"repo": repo_cfg["repo"], "dry_run": not args.apply, "plan": plan, "created": []}
    if args.apply:
        out["created"] = apply_proposal_plan(repo_cfg["repo"], plan)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
