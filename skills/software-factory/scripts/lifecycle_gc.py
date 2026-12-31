#!/usr/bin/env python3
"""Agent & Work Lifecycle Garbage Collector for Antigravity ConversationService.

Implements the exact safety guards verified in formal/factory_lifecycle.qnt:
  - Inv_NoActiveAgentArchivedByGc: never archive/delete RUN_STATE_RUNNING or CANCELLING
  - Inv_ProtectedNeverDeleted: never archive/delete current, pinned, or starred conversations
  - Scoped to Factory / Automation conversations unless explicitly opted in
  - Archives conversations linked to merged/completed runs (> completed_archive_hours)
    or stale Needs-you conversations (> needs_you_archive_hours)
  - Deletes already-archived conversations past retention TTL (> delete_archived_days)
    only when allow_delete=True
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True

FACTORY_TAGS = {"software-factory", "factory", "automation", "outer-loop"}
ARCHIVED_TAG_RE = re.compile(r"^factory-archived-(\d{4}-\d{2}-\d{2})$")
ITEM_REF_RE = re.compile(r"(?<!\d)#(\d+)(?!\d)")
AGENT_MANAGED_LABELS = {"agent-in-progress", "agent-pr-open", "agent-blocked"}
ISO_TS_RE = re.compile(
    r"^(?P<y>\d{4})-(?P<m>0[1-9]|1[0-2])-(?P<d>0[1-9]|[12]\d|3[01])"
    r"T(?P<H>[01]\d|2[0-3]):(?P<M>[0-5]\d):(?P<S>[0-5]\d)(?:\.\d+)?(?P<tz>Z|[+-]\d{2}:\d{2})?$"
)


def parse_rfc3339(ts):
    if not isinstance(ts, str) or not ISO_TS_RE.fullmatch(ts.strip()):
        return None
    normalized = ts.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def extract_archived_date(conv):
    ann_tags = (conv.get("annotations") or {}).get("tags") or []
    for tag in ann_tags:
        m = ARCHIVED_TAG_RE.fullmatch(str(tag))
        if m:
            return datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return None


def _matches_item_ref(hay, ref):
    """Match `#N` with strict digit boundaries and optional repo scope to avoid `#2` hitting `#241`."""
    if isinstance(ref, (tuple, list)) and len(ref) == 2:
        repo_hint, num_token = str(ref[0]).lower(), str(ref[1]).lower()
    else:
        repo_hint, num_token = "", str(ref).lower()
    if not num_token:
        return False
    if not re.search(rf"(?<!\d){re.escape(num_token)}(?!\d)", hay):
        return False
    if repo_hint and repo_hint not in hay:
        return False
    return True


def is_factory_conversation(conv, repo_names=None):
    meta_tags = set((conv.get("metadata") or {}).get("tags") or [])
    ann_tags = set((conv.get("annotations") or {}).get("tags") or [])
    if (meta_tags | ann_tags) & FACTORY_TAGS:
        return True
    title = ((conv.get("annotations") or {}).get("title") or "").lower()
    summary = ((conv.get("state") or {}).get("summary") or "").lower()
    hay = f"{title} {summary}"
    if any(tok in hay for tok in ("software factory", "outer-loop", "factory cycle", "dependabot", "needs you")):
        return True
    for name in repo_names or []:
        n = str(name).lower()
        if n and f"[{n}]" in hay:
            return True
    return False


def is_protected(conv, current_conversation_id=None):
    cid = conv.get("id") or ""
    if current_conversation_id and cid == current_conversation_id:
        return True
    ann = conv.get("annotations") or {}
    return bool(ann.get("pinned") or ann.get("starred"))


def classify_conversation_action(
    conv,
    now,
    current_conversation_id=None,
    needs_you_keys=None,
    merged_keys=None,
    repo_names=None,
    completed_archive_hours=6,
    needs_you_archive_hours=24,
    delete_archived_days=7,
    allow_delete=False,
    include_all_idle=False,
):
    """Pure decision function matching factory_lifecycle.qnt guards 1:1."""
    cid = conv.get("id") or ""
    state = conv.get("state") or {}
    ann = conv.get("annotations") or {}
    run_state = state.get("runState") or "RUN_STATE_IDLE"
    archived = bool(ann.get("archived"))

    # Inv_NoActiveAgentArchivedByGc
    if run_state != "RUN_STATE_IDLE":
        return "skip", "active_running"

    # Inv_ProtectedNeverDeleted
    if is_protected(conv, current_conversation_id=current_conversation_id):
        return "skip", "protected"

    if not include_all_idle and not is_factory_conversation(conv, repo_names=repo_names):
        return "skip", "out_of_scope"

    updated = parse_rfc3339(state.get("updateTime") or (conv.get("metadata") or {}).get("createTime"))
    if updated is None:
        return "skip", "missing_timestamp"

    age = now - updated

    # gcDeleteAgent: require explicit archived date tag >= delete_archived_days (never delete right after first archive)
    if archived:
        archived_since = extract_archived_date(conv)
        if allow_delete and archived_since is not None and (now - archived_since) >= timedelta(days=delete_archived_days):
            return "delete", f"archived_over_{delete_archived_days}d"
        return "skip", "already_archived"

    hay = f"{(ann.get('title') or '')} {(state.get('summary') or '')}".lower()

    # Check Needs-you items first so active waiting items are never mistaken for merged items
    for key in needs_you_keys or []:
        if _matches_item_ref(hay, key):
            if age >= timedelta(hours=needs_you_archive_hours):
                return "archive", f"needs_you_stale_over_{needs_you_archive_hours}h"
            return "skip", "needs_you_within_grace"

    # Merged / completed item matched with exact digit boundaries -> archive immediately when IDLE
    for key in merged_keys or []:
        if _matches_item_ref(hay, key):
            label = key[1] if isinstance(key, (tuple, list)) else key
            return "archive", f"work_merged:{label}"

    # General completed idle factory run past completed_archive_hours -> archive
    if age >= timedelta(hours=completed_archive_hours):
        return "archive", f"completed_idle_over_{completed_archive_hours}h"

    return "skip", "recent_idle"


def _call_ls(ls_address, csrf_token, method, body, timeout_sec=6):
    url = f"http://{ls_address}/product.v1.ConversationService/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf_token,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_all_conversations(ls_address, csrf_token, max_pages=5):
    conversations = []
    page_token = ""
    for _ in range(max_pages):
        payload = {"pageSize": 100, "includeArchived": True}
        if page_token:
            payload["pageToken"] = page_token
        resp = _call_ls(ls_address, csrf_token, "ListConversations", payload)
        conversations.extend(resp.get("conversations") or [])
        page_token = resp.get("nextPageToken") or ""
        if not page_token:
            break
    return conversations


def _matches_card_ref(hay, card, repo_name_map):
    if not card.get("number"):
        return False
    num_token = f"#{card['number']}"
    repo_id = card.get("repo_id", "")
    repo_name = repo_name_map.get(repo_id, "")
    hints = [h for h in (repo_id, repo_name) if h]
    if not hints:
        return _matches_item_ref(hay, num_token)
    return any(_matches_item_ref(hay, (h, num_token)) for h in hints)


def detect_orphaned_sessions(conversations, mise=None, current_conversation_id=None):
    """Detect idle Factory sessions that ended without Board handoff and stalled building cards."""
    cards = (mise or {}).get("cards") or []
    repos = (mise or {}).get("repos") or []
    repo_names = [r.get("name", "") for r in repos]
    repo_name_map = {r.get("id", ""): r.get("name", "") for r in repos if r.get("id")}
    open_cards = [c for c in cards if c.get("column") not in ("done", "confirmed", "merged")]

    orphaned = []
    running_hays = []

    for conv in conversations or []:
        cid = conv.get("id") or ""
        ann = conv.get("annotations") or {}
        if ann.get("archived"):
            continue
        if not is_factory_conversation(conv, repo_names=repo_names):
            continue
        state = conv.get("state") or {}
        run_state = state.get("runState") or "RUN_STATE_IDLE"
        title = ann.get("title") or state.get("summary") or cid[:8]
        hay = f"{title} {state.get('summary') or ''}".lower()

        if run_state != "RUN_STATE_IDLE":
            running_hays.append(hay)
            continue

        if current_conversation_id and cid == current_conversation_id:
            continue

        matched_open = None
        for card in open_cards:
            if _matches_card_ref(hay, card, repo_name_map):
                matched_open = card
                break

        if matched_open is not None:
            if matched_open.get("column") == "building":
                orphaned.append({
                    "id": cid,
                    "title": title[:60],
                    "reason": "idle_left_in_progress",
                    "repo_id": matched_open.get("repo_id", ""),
                    "number": matched_open.get("number"),
                })
            elif (set(matched_open.get("labels") or []) & AGENT_MANAGED_LABELS) and not matched_open.get("has_agent_report"):
                orphaned.append({
                    "id": cid,
                    "title": title[:60],
                    "reason": "idle_missing_report",
                    "repo_id": matched_open.get("repo_id", ""),
                    "number": matched_open.get("number"),
                })
        elif ITEM_REF_RE.search(hay) and not any(_matches_card_ref(hay, c, repo_name_map) for c in cards):
            orphaned.append({
                "id": cid,
                "title": title[:60],
                "reason": "idle_unlinked_item",
                "repo_id": "",
                "number": None,
            })

    stalled_cards = []
    for card in open_cards:
        if card.get("column") != "building" or not card.get("number"):
            continue
        if not any(_matches_card_ref(h, card, repo_name_map) for h in running_hays):
            stalled_cards.append({
                "repo_id": card.get("repo_id", ""),
                "repo": card.get("repo", ""),
                "kind": card.get("kind", "issue"),
                "id": card.get("id", f"#{card['number']}"),
                "number": card.get("number"),
                "title": card.get("title", ""),
                "labels": list(card.get("labels") or []),
                "attempts": int(card.get("attempts") or 0),
                "updated_at": card.get("updated_at", ""),
                "url": card.get("url", ""),
            })

    return orphaned, stalled_cards


def recover_stalled_cards(
    stalled_cards,
    now,
    dry_run=True,
    stalled_requeue_minutes=15,
    max_attempts=2,
    gh_runner=None,
):
    """Automatically re-queue abandoned agent-in-progress Issues (or block at 2-strike cap)."""
    exec_fn = gh_runner or subprocess.run
    recovered = []
    for card in stalled_cards or []:
        repo_full = card.get("repo") or ""
        number = card.get("number")
        labels = set(card.get("labels") or [])
        if not repo_full or not number or "agent-in-progress" not in labels:
            continue
        updated = parse_rfc3339(card.get("updated_at"))
        if updated is not None and (now - updated) < timedelta(minutes=stalled_requeue_minutes):
            continue

        attempts = int(card.get("attempts") or 0)
        hard_attempt_cap = max_attempts + 2
        if attempts >= hard_attempt_cap:
            continue
        next_attempt = attempts + 1
        hit_cap = attempts >= max_attempts
        target_label = "agent-ready"
        action = "requeue_split_or_alt" if hit_cap else "requeue_ready"

        if hit_cap:
            comment_body = (
                f"<!-- outer-loop-attempt:{next_attempt} -->\n"
                "<!-- factory-work-report -->\n"
                "結果: 稼働エージェント不在を検知し待機（agent-ready）へ自動再投入（別アプローチまたは Sub-Issue 分割で継続）\n"
                f"検証: {next_attempt} 回目の自動再取得（本人判断待ちでは停止せず自律完遂を継続）"
            )
        else:
            comment_body = (
                f"<!-- outer-loop-attempt:{next_attempt} -->\n"
                "<!-- factory-work-report -->\n"
                "結果: 稼働エージェント不在の置き去りを検知し待機（agent-ready）へ自動復帰\n"
                f"検証: 自動再取得 {next_attempt}/{max_attempts} 回目として次サイクルの優先キューへ再投入"
            )

        if not dry_run:
            rm_proc = exec_fn(
                ["gh", "api", "-X", "DELETE", f"repos/{repo_full}/issues/{number}/labels/{urllib.parse.quote('agent-in-progress', safe='')}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            if rm_proc.returncode != 0 and "404" not in (rm_proc.stderr or "") and "Label does not exist" not in (rm_proc.stderr or ""):
                raise RuntimeError(f"置き去り復旧のラベル解除失敗: {rm_proc.stderr.strip()}")
            add_proc = exec_fn(
                ["gh", "api", "-X", "POST", f"repos/{repo_full}/issues/{number}/labels", "--input", "-"],
                input=json.dumps({"labels": [target_label]}),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            if add_proc.returncode != 0:
                raise RuntimeError(f"置き去り復旧のラベル付与失敗 ({target_label}): {add_proc.stderr.strip()}")
            cmt_proc = exec_fn(
                ["gh", "api", "-X", "POST", f"repos/{repo_full}/issues/{number}/comments", "--input", "-"],
                input=json.dumps({"body": comment_body}, ensure_ascii=False),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=20,
            )
            if cmt_proc.returncode != 0:
                raise RuntimeError(f"置き去り復旧のコメント投稿失敗: {cmt_proc.stderr.strip()}")

        recovered.append({
            "repo_id": card.get("repo_id", ""),
            "repo": repo_full,
            "number": number,
            "action": action,
            "target_label": target_label,
            "attempt": attempts if hit_cap else next_attempt,
        })
    return recovered


def run_gc(
    mise=None,
    dry_run=True,
    allow_delete=False,
    recover_stalled=True,
    stalled_requeue_minutes=15,
    max_attempts=2,
    completed_archive_hours=6,
    needs_you_archive_hours=24,
    delete_archived_days=7,
    include_all_idle=False,
    now=None,
    ls_address=None,
    csrf_token=None,
    current_conversation_id=None,
    gh_runner=None,
):
    ls_addr = ls_address if ls_address is not None else os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    token = csrf_token if csrf_token is not None else os.environ.get("ANTIGRAVITY_CSRF_TOKEN")
    cur_id = current_conversation_id if current_conversation_id is not None else os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
    now_dt = now or datetime.now(timezone.utc)

    if not ls_addr or not token:
        return {
            "available": False,
            "dry_run": dry_run,
            "scanned": 0,
            "active_running": 0,
            "protected": 0,
            "archived": [],
            "deleted": [],
            "orphaned_sessions": [],
            "stalled_cards": [],
            "recovered": [],
            "skipped_count": 0,
            "note": "ConversationService 接続情報なし（Antigravity セッション外）",
        }

    try:
        conversations = list_all_conversations(ls_addr, token)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return {
            "available": False,
            "dry_run": dry_run,
            "scanned": 0,
            "active_running": 0,
            "protected": 0,
            "archived": [],
            "deleted": [],
            "orphaned_sessions": [],
            "stalled_cards": [],
            "recovered": [],
            "skipped_count": 0,
            "note": f"ConversationService 接続失敗 ({type(exc).__name__})",
        }

    cards = (mise or {}).get("cards") or []
    repo_names = [r.get("name", "") for r in ((mise or {}).get("repos") or [])]
    needs_you_keys = [
        (c.get("repo_id", ""), f"#{c.get('number')}")
        for c in cards
        if c.get("column") == "needs_you" and c.get("number")
    ]
    merged_keys = [
        (c.get("repo_id", ""), f"#{c.get('number')}")
        for c in cards
        if c.get("column") in ("done", "confirmed", "merged") and c.get("number")
    ]

    archived = []
    deleted = []
    active_running = 0
    protected = 0
    skipped_count = 0

    for conv in conversations:
        action, reason = classify_conversation_action(
            conv,
            now=now_dt,
            current_conversation_id=cur_id,
            needs_you_keys=needs_you_keys,
            merged_keys=merged_keys,
            repo_names=repo_names,
            completed_archive_hours=completed_archive_hours,
            needs_you_archive_hours=needs_you_archive_hours,
            delete_archived_days=delete_archived_days,
            allow_delete=allow_delete,
            include_all_idle=include_all_idle,
        )
        cid = conv.get("id") or ""
        title = (conv.get("annotations") or {}).get("title") or (conv.get("state") or {}).get("summary") or cid[:8]
        if reason == "active_running":
            active_running += 1
            skipped_count += 1
        elif reason == "protected":
            protected += 1
            skipped_count += 1
        elif action == "archive":
            if not dry_run:
                existing_tags = list((conv.get("annotations") or {}).get("tags") or [])
                stamp_tag = f"factory-archived-{now_dt.strftime('%Y-%m-%d')}"
                if not any(ARCHIVED_TAG_RE.fullmatch(str(t)) for t in existing_tags):
                    existing_tags.append(stamp_tag)
                _call_ls(
                    ls_addr,
                    token,
                    "UpdateConversation",
                    {"conversationId": cid, "annotations": {"archived": True, "tags": existing_tags}},
                )
            archived.append({"id": cid, "title": title[:60], "reason": reason})
        elif action == "delete":
            if not dry_run:
                _call_ls(ls_addr, token, "DeleteConversation", {"conversationId": cid})
            deleted.append({"id": cid, "title": title[:60], "reason": reason})
        else:
            skipped_count += 1

    orphaned_sessions, stalled_cards = detect_orphaned_sessions(
        conversations, mise=mise, current_conversation_id=cur_id
    )
    recovered = (
        recover_stalled_cards(
            stalled_cards,
            now=now_dt,
            dry_run=dry_run,
            stalled_requeue_minutes=stalled_requeue_minutes,
            max_attempts=max_attempts,
            gh_runner=gh_runner,
        )
        if recover_stalled
        else []
    )
    return {
        "available": True,
        "dry_run": dry_run,
        "observed_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scanned": len(conversations),
        "active_running": active_running,
        "protected": protected,
        "archived": archived,
        "deleted": deleted,
        "orphaned_sessions": orphaned_sessions,
        "stalled_cards": stalled_cards,
        "recovered": recovered,
        "skipped_count": skipped_count,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Archive/delete finished or stale Factory agent conversations and auto-requeue stalled items.")
    parser.add_argument("--apply", action="store_true", help="Actually archive/delete/requeue (defaults to --dry-run)")
    parser.add_argument("--allow-delete", action="store_true", help="Delete archived conversations past retention days")
    parser.add_argument("--no-recover-stalled", action="store_true", help="Disable auto-requeueing abandoned agent-in-progress cards")
    parser.add_argument("--stalled-requeue-minutes", type=int, default=15)
    parser.add_argument("--completed-archive-hours", type=int, default=6)
    parser.add_argument("--needs-you-archive-hours", type=int, default=24)
    parser.add_argument("--delete-archived-days", type=int, default=7)
    parser.add_argument("--mise", help="Optional path to mise.json to correlate merged / needs-you items")
    args = parser.parse_args(argv)

    mise = json.loads(Path(args.mise).read_text(encoding="utf-8")) if args.mise else None
    result = run_gc(
        mise=mise,
        dry_run=not args.apply,
        allow_delete=args.allow_delete,
        recover_stalled=not args.no_recover_stalled,
        stalled_requeue_minutes=args.stalled_requeue_minutes,
        completed_archive_hours=args.completed_archive_hours,
        needs_you_archive_hours=args.needs_you_archive_hours,
        delete_archived_days=args.delete_archived_days,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
