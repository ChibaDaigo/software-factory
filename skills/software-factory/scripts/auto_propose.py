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
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402
import onboard_repo  # noqa: E402
import verify_cloud  # noqa: E402

PROPOSAL_KEY_RE = re.compile(r"<!--\s*factory-proposal-key:([a-zA-Z0-9._:-]+)\s*-->")
UNCHECKED_BACKLOG_RE = re.compile(r"^\s*[-*]\s+\[\s\]\s+(.+)$")
HIGH_PRIO_BACKLOG_RE = re.compile(r"(?:\b(?:BL-\d+|P0|P1)\b|最優先|高優先)", re.I)
SAFETY_BOUNDARY_RE = re.compile(
    r"(?:\b(?:auth|oauth|stripe|payment|billing|webhook|secret|token|migration|schema|prod|production|main)\b|本番|決済|認証|認可|暗号|権限|削除|漏洩)",
    re.I,
)
NITS_LOW_SIGNAL_RULES = {"narrator_comment", "deep_nesting"}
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


def extract_open_proposal_stats(issues):
    """Extract proposal keys across open+closed issues (preventing re-creation) and count open caps."""
    existing_keys = set()
    open_human = 0
    open_auto = 0
    for issue in issues or []:
        body = str(issue.get("body") or "")
        for m in PROPOSAL_KEY_RE.finditer(body):
            existing_keys.add(m.group(1).lower())
        state = str(issue.get("state") or "OPEN").upper()
        if state != "OPEN":
            continue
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
    dropped_incomplete = []

    for raw in candidates or []:
        key = normalize_proposal_key(raw)
        if key in existing_keys or key in seen_batch:
            skipped_duplicate.append({"key": key, "title": raw.get("title", "")})
            continue
        seen_batch.add(key)

        body_text = str(raw.get("body") or "").strip()
        if not body_text:
            dropped_incomplete.append({"key": key, "title": raw.get("title", ""), "reason": "empty_body"})
            continue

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
            "body": body_text,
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
        "dropped_incomplete": dropped_incomplete,
        "skipped_duplicate": skipped_duplicate,
    }


def _slug_short(text, max_len=36):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    if slug and len(slug) <= max_len:
        return slug
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:10]


def _relativize_repo_path(raw_path, base_dir):
    text = str(raw_path or "").strip()
    if not text:
        return "unknown"
    p = Path(text)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(base_dir).as_posix()
        except ValueError:
            return p.name
    return p.as_posix().lstrip("./") or "unknown"


def _inspect_nits(base_dir, exec_fn, which_fn=None, max_items=5):
    nits_argv = verify_cloud.resolve_nits_argv(which_fn=which_fn)
    if nits_argv is None and which_fn is None:
        local_nits = Path.home() / ".local" / "bin" / "nits"
        if local_nits.is_file():
            nits_argv = [str(local_nits)]
    if nits_argv is None:
        return [], {"name": "nits", "status": "skipped", "findings_count": 0, "detail": "nits/uvx 未導入"}

    candidates = []
    try:
        proc = exec_fn(
            [*nits_argv, "check", "--min-precision", "0.90", "--gate", "0.90", "--json", str(base_dir)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=90,
        )
        stdout = (proc.stdout or "").strip()
        if stdout.startswith("{"):
            data = json.loads(stdout)
            ranked = []
            for rep in data.get("reports") or []:
                raw_findings = rep.get("findings") or []
                high_signal = [
                    f for f in raw_findings
                    if isinstance(f, dict) and str(f.get("rule") or "") not in NITS_LOW_SIGNAL_RULES
                ]
                if not high_signal:
                    continue
                rel = _relativize_repo_path(rep.get("path"), base_dir)
                rules = sorted({str(f.get("rule") or "nits") for f in high_signal})
                lines = sorted({int(f["line"]) for f in high_signal if isinstance(f.get("line"), int)})
                loc_str = ", ".join(f"L{ln}" for ln in lines[:5])
                loc_suffix = f" ({loc_str})" if loc_str else ""
                ranked.append((
                    -len(high_signal),
                    rel,
                    {
                        "key": f"nits-{hashlib.sha256(rel.encode('utf-8')).hexdigest()[:10]}",
                        "title": f"[Auto] {Path(rel).name} の高精度静的指摘 ({len(high_signal)}件) を修正",
                        "body": f"`nits check --min-precision 0.90` が `{rel}`{loc_suffix} で検出した規則: {', '.join(rules)}",
                        "impact_score": 82,
                        "review_burden": 1,
                        "reversible": True,
                        "touches_safety_boundary": False,
                        "touches_product_direction": False,
                        "priority": "p1",
                    },
                ))
            ranked.sort(key=lambda item: (item[0], item[1]))
            candidates = [item[2] for item in ranked[:max_items]]
        elif proc.returncode != 0:
            return [], {"name": "nits", "status": "error", "findings_count": 0, "detail": (proc.stderr or stdout)[:160]}
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as err:
        return [], {"name": "nits", "status": "error", "findings_count": 0, "detail": str(err)[:160]}

    return candidates, {"name": "nits", "status": "ok", "findings_count": len(candidates), "detail": ""}


def _inspect_dependabot_alerts(repo_full_name, exec_fn):
    if not repo_full_name or not onboard_repo._is_valid_owner_repo(repo_full_name):
        return [], {"name": "dependabot_alerts", "status": "skipped", "findings_count": 0, "detail": "repo 未指定"}
    try:
        proc = exec_fn(
            ["gh", "api", f"repos/{repo_full_name}/dependabot/alerts?state=open&per_page=30"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
        )
    except (subprocess.TimeoutExpired, OSError) as err:
        return [], {"name": "dependabot_alerts", "status": "error", "findings_count": 0, "detail": str(err)[:160]}

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or "").strip()
        if any(code in err_text for code in ("403", "404", "Dependabot alerts are disabled")):
            return [], {"name": "dependabot_alerts", "status": "unavailable", "findings_count": 0, "detail": "Dependabot alerts 無効または権限なし"}
        return [], {"name": "dependabot_alerts", "status": "error", "findings_count": 0, "detail": err_text[:160]}

    try:
        alerts = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as err:
        return [], {"name": "dependabot_alerts", "status": "error", "findings_count": 0, "detail": str(err)[:160]}
    if not isinstance(alerts, list):
        return [], {"name": "dependabot_alerts", "status": "error", "findings_count": 0, "detail": "unexpected JSON shape"}

    candidates = []
    lower_sev_count = 0
    for alert in alerts:
        if not isinstance(alert, dict) or str(alert.get("state") or "open").lower() != "open":
            continue
        advisory = alert.get("security_advisory") or {}
        dep = (alert.get("dependency") or {}).get("package") or {}
        severity = str(advisory.get("severity") or "").lower()
        if severity not in ("critical", "high"):
            lower_sev_count += 1
            continue
        pkg_name = str(dep.get("name") or "unknown")
        eco = str(dep.get("ecosystem") or "pkg").lower()
        ghsa = str(advisory.get("ghsa_id") or f"alert-{alert.get('number', 0)}").lower()
        summary = str(advisory.get("summary") or "既知の脆弱性")[:160]
        url = str(alert.get("html_url") or "")
        is_crit = severity == "critical"
        candidates.append({
            "key": f"dependabot-{_slug_short(eco, 12)}-{_slug_short(pkg_name, 16)}-{_slug_short(ghsa, 24)}",
            "title": f"[Auto] 依存パッケージ {pkg_name} の {severity.upper()} 脆弱性 ({ghsa.upper()}) を解消",
            "body": (
                f"GitHub Dependabot Alert により `{eco}/{pkg_name}` で `{severity}` 脆弱性が検出された。\n"
                f"概要: {summary}\n"
                f"参照: {url or repo_full_name}\n"
                "対応: `check_cve.py` で安全な修正版を確認し更新・全検証を通過させる。"
            ),
            "impact_score": 92 if is_crit else 86,
            "review_burden": 2,
            "reversible": True,
            "touches_safety_boundary": False,
            "touches_product_direction": False,
            "priority": "p0" if is_crit else "p1",
        })
        if len(candidates) >= 5:
            break

    detail = f"critical/high={len(candidates)}, medium/low={lower_sev_count}"
    return candidates, {"name": "dependabot_alerts", "status": "ok", "findings_count": len(candidates), "detail": detail}


def _inspect_ci_health(repo_full_name, repo_cfg, exec_fn):
    if not repo_full_name or not onboard_repo._is_valid_owner_repo(repo_full_name):
        return [], {"name": "ci_health", "status": "skipped", "findings_count": 0, "detail": "repo 未指定"}
    integ = str((repo_cfg or {}).get("integration_branch") or "develop")
    encoded_branch = urllib.parse.quote(integ, safe="")
    try:
        proc = exec_fn(
            ["gh", "api", f"repos/{repo_full_name}/actions/runs?branch={encoded_branch}&per_page=10"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
        )
    except (subprocess.TimeoutExpired, OSError) as err:
        return [], {"name": "ci_health", "status": "error", "findings_count": 0, "detail": str(err)[:160]}

    if proc.returncode != 0:
        return [], {"name": "ci_health", "status": "error", "findings_count": 0, "detail": (proc.stderr or "")[:160]}

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as err:
        return [], {"name": "ci_health", "status": "error", "findings_count": 0, "detail": str(err)[:160]}

    if not isinstance(payload, dict):
        return [], {"name": "ci_health", "status": "error", "findings_count": 0, "detail": "unexpected JSON shape"}
    runs = payload.get("workflow_runs") or []
    latest_by_wf = {}
    for run in runs:
        if not isinstance(run, dict):
            continue
        if str(run.get("status") or "").lower() != "completed":
            continue
        wf_name = str(run.get("name") or "").strip()
        if wf_name and wf_name not in latest_by_wf:
            latest_by_wf[wf_name] = run

    candidates = []
    for wf_name, run in latest_by_wf.items():
        concl = str(run.get("conclusion") or "").lower()
        if concl not in ("failure", "timed_out"):
            continue
        url = str(run.get("html_url") or "")
        run_id = run.get("id")
        run_suffix = f"-{run_id}" if isinstance(run_id, int) and not isinstance(run_id, bool) else ""
        candidates.append({
            "key": f"ci-failure-{_slug_short(wf_name, 20)}{run_suffix}",
            "title": f"[Auto] {integ} ブランチの失敗 CI（{wf_name}）を修復する",
            "body": (
                f"`{repo_full_name}` の `{integ}` ブランチで最新ワークフロー `{wf_name}` が `{concl}` で失敗している。\n"
                f"実行ログ: {url or repo_full_name}\n"
                "対応: 失敗原因を特定し最小修正＋全検証通過後に統合する。"
            ),
            "impact_score": 88,
            "review_burden": 1,
            "reversible": True,
            "touches_safety_boundary": False,
            "touches_product_direction": False,
            "priority": "p1",
        })
    return candidates, {"name": "ci_health", "status": "ok", "findings_count": len(candidates), "detail": f"checked={len(latest_by_wf)}"}


def _inspect_repo_hygiene(base_dir, repo_cfg=None):
    candidates = []
    has_code = verify_cloud.has_code_manifest(base_dir)
    if not has_code:
        return [], {"name": "repo_hygiene", "status": "ok", "findings_count": 0, "detail": "docs_or_empty_repo"}

    wf_dir = base_dir / ".github" / "workflows"
    has_workflows = wf_dir.is_dir() and (any(wf_dir.glob("*.yml")) or any(wf_dir.glob("*.yaml")))
    if not has_workflows:
        candidates.append({
            "key": "hygiene-add-thin-ci",
            "title": "[Auto] 薄い決定論 CI（.github/workflows/ci.yml）を追加して自動検証を有効化する",
            "body": (
                f"`{base_dir.name}` にはコードマニフェストが存在するが `.github/workflows/*.yml` が未整備のため、"
                "Thin CI ゲートと develop 自動マージ条件を満たせていない。\n"
                "対応: 最小の Lint/Test + gitleaks ワークフローを追加し検証を通過させる。"
            ),
            "impact_score": 78,
            "review_burden": 2,
            "reversible": True,
            "touches_safety_boundary": False,
            "touches_product_direction": False,
            "priority": "p1",
        })

    try:
        detected = verify_cloud.detect_verify_commands(base_dir)
    except ValueError as err:
        candidates.append({
            "key": "hygiene-fix-package-json",
            "title": "[Auto] 破損した package.json を修復する",
            "body": f"検証コマンド自動検出時にマニフェスト解析失敗を検出した: {err}",
            "impact_score": 90,
            "review_burden": 1,
            "reversible": True,
            "touches_safety_boundary": False,
            "touches_product_direction": False,
            "priority": "p0",
        })
        return candidates, {"name": "repo_hygiene", "status": "error", "findings_count": len(candidates), "detail": str(err)[:160]}

    explicit_verify = list((repo_cfg or {}).get("verify_commands") or [])
    all_verify_cmds = detected + explicit_verify
    has_test_cmd = any(
        any(tok in cmd for tok in (" test", "test:", "vitest", "jest", "unittest", "pytest", "checks/run.sh"))
        for cmd in all_verify_cmds
    )
    if not has_test_cmd:
        candidates.append({
            "key": "hygiene-add-automated-tests",
            "title": "[Auto] 実行可能な自動テストコマンドを整備して verify_cloud の検証網を有効化する",
            "body": (
                f"`{base_dir.name}` の自動検出結果（{detected or '[]'}）にテスト実行コマンドが含まれていない。\n"
                "対応: コア振る舞いの最小単体テストと実行スクリプトを追加し `verify_cloud.py` で通過を確認する。"
            ),
            "impact_score": 76,
            "review_burden": 2,
            "reversible": True,
            "touches_safety_boundary": False,
            "touches_product_direction": False,
            "priority": "p2",
        })
    return candidates, {"name": "repo_hygiene", "status": "ok", "findings_count": len(candidates), "detail": f"detected_cmds={len(detected)}"}


def _inspect_backlog_md(base_dir, max_items=5):
    candidates = []
    scanned_files = []
    for rel in ("backlog.md", "docs/backlog.md"):
        path = base_dir / rel
        if not path.is_file() or path.is_symlink():
            continue
        try:
            if path.resolve().parent not in (base_dir, base_dir / "docs"):
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        scanned_files.append(rel)
        for lineno, line in enumerate(lines, start=1):
            m = UNCHECKED_BACKLOG_RE.match(line)
            if not m:
                continue
            text = re.sub(r"\s+", " ", m.group(1)).strip()
            if not HIGH_PRIO_BACKLOG_RE.search(text):
                continue
            touches_safety = bool(SAFETY_BOUNDARY_RE.search(text))
            is_p0 = bool(re.search(r"\bP0\b|最優先", text, re.I))
            prefix = "[Proposal]" if touches_safety else "[Auto]"
            candidates.append({
                "key": f"backlog-{hashlib.sha256(f'{rel}:{text}'.encode('utf-8')).hexdigest()[:10]}",
                "title": f"{prefix} {text[:90]}",
                "body": (
                    f"`{rel}:{lineno}` の未完了高優先バックログ項目。\n"
                    f"原文: {text}\n"
                    "対応: 対象コードと既存テストを実測確認したうえで最小実装と検証を行う。"
                ),
                "impact_score": 86 if is_p0 else 78,
                "review_burden": 3 if touches_safety else 1,
                "reversible": not touches_safety,
                "touches_safety_boundary": touches_safety,
                "touches_product_direction": False,
                "priority": "p0" if is_p0 else "p1",
            })
            if len(candidates) >= max_items:
                break
        if len(candidates) >= max_items:
            break

    status = "ok" if scanned_files else "skipped"
    detail = f"files={','.join(scanned_files)}" if scanned_files else "backlog.md なし"
    return candidates, {"name": "backlog_md", "status": status, "findings_count": len(candidates), "detail": detail}


def inspect_repo(workdir, repo_full_name="", repo_cfg=None, runner=None, which_fn=None):
    """Run multi-source deterministic inspection (nits, Dependabot alerts, CI health, hygiene, backlog.md)."""
    exec_fn = runner or subprocess.run
    base_dir = Path(workdir).resolve()
    candidates = []
    sources = []

    for cands, meta in (
        _inspect_nits(base_dir, exec_fn, which_fn=which_fn),
        _inspect_dependabot_alerts(repo_full_name, exec_fn),
        _inspect_ci_health(repo_full_name, repo_cfg, exec_fn),
        _inspect_repo_hygiene(base_dir, repo_cfg=repo_cfg),
        _inspect_backlog_md(base_dir),
    ):
        candidates.extend(cands)
        sources.append(meta)

    return {"candidates": candidates, "sources": sources}


def scan_repo_signals(workdir, repo_full_name="", repo_cfg=None, runner=None, which_fn=None):
    """Collect deterministic local & GitHub improvement candidates across all inspection sources."""
    return inspect_repo(
        workdir,
        repo_full_name=repo_full_name,
        repo_cfg=repo_cfg,
        runner=runner,
        which_fn=which_fn,
    )["candidates"]


def fetch_open_issues_with_body(repo_full_name, runner=None):
    """Fetch open (100) and recently closed (100) issues separately so open caps are never truncated."""
    exec_fn = runner or subprocess.run
    merged = []
    seen_numbers = set()
    for state in ("open", "closed"):
        proc = exec_fn(
            [
                "gh", "issue", "list",
                "--repo", repo_full_name,
                "--state", state,
                "--limit", "100",
                "--json", "number,state,title,body,labels",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=25,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"gh issue list ({state}) 失敗: {proc.stderr.strip()}")
        items = json.loads(proc.stdout or "[]")
        for item in items or []:
            num = item.get("number") if isinstance(item, dict) else None
            if num is not None and num in seen_numbers:
                continue
            if num is not None:
                seen_numbers.add(num)
            if isinstance(item, dict) and not item.get("state"):
                item = {**item, "state": state.upper()}
            merged.append(item)
    return merged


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
            if scanner is not None:
                candidates = list(scanner(workdir))
                inspection_meta = {"sources": [{"name": "custom_scanner", "status": "ok", "findings_count": len(candidates), "detail": ""}], "candidates_found": len(candidates)}
            else:
                inspected = inspect_repo(workdir, repo_full_name=repo_full, repo_cfg=cfg)
                candidates = list(inspected["candidates"])
                inspection_meta = {"sources": inspected["sources"], "candidates_found": len(candidates)}
            open_issues = fetch_fn(repo_full)
            plan = plan_proposals(candidates, open_issues=open_issues, policy=policy)
            created = apply_fn(repo_full, plan) if apply_changes else []
            repos_out.append({
                "repo_id": rid,
                "repo": repo_full,
                "inspection": inspection_meta,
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
    inspection_meta = None
    if args.candidates:
        candidates.extend(json.loads(Path(args.candidates).read_text(encoding="utf-8")))
    if args.scan_dir:
        inspected = inspect_repo(args.scan_dir, repo_full_name=repo_cfg["repo"], repo_cfg=repo_cfg)
        candidates.extend(inspected["candidates"])
        inspection_meta = {"sources": inspected["sources"], "candidates_found": len(inspected["candidates"])}

    open_issues = fetch_open_issues_with_body(repo_cfg["repo"])
    plan = plan_proposals(candidates, open_issues=open_issues, policy=registry.get("auto_propose_policy"))
    out = {
        "repo": repo_cfg["repo"],
        "dry_run": not args.apply,
        "inspection": inspection_meta,
        "plan": plan,
        "created": [],
    }
    if args.apply:
        out["created"] = apply_proposal_plan(repo_cfg["repo"], plan)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
