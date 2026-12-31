#!/usr/bin/env python3
"""Collect Antigravity model quota usage via the official `agy usage --json` CLI."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True

JST = timezone(timedelta(hours=9))
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
TEXT_ROW_RE = re.compile(
    r"(?P<label>[A-Za-z0-9 ._/+()-]{2,40}?)\s+(?P<pct>\d{1,3})%\s*(?P<rest>.*)"
)


def _format_reset_time(raw):
    text = str(raw or "").strip()
    if not text:
        return ""
    if ISO_UTC_RE.fullmatch(text):
        dt = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(JST)
        return dt.strftime("%m/%d %H:%M JST")
    return text[:32]


def find_agy_binary(override=None):
    if override:
        p = Path(override)
        return str(p) if p.is_file() else None
    found = shutil.which("agy")
    if found:
        return found
    candidates = [
        Path.home() / ".local" / "bin" / "agy",
        Path("/usr/local/bin/agy"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _tone_from_remaining(remaining_pct):
    if remaining_pct <= 15:
        return "error"
    if remaining_pct <= 35:
        return "warning"
    return "success"


NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _clamp_pct(val):
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        n = float(val)
    elif isinstance(val, str) and NUM_RE.fullmatch(val.strip()):
        n = float(val.strip())
    else:
        return None
    if 0.0 < n < 1.0:
        n *= 100.0
    return max(0, min(100, int(round(n))))


def parse_agy_usage_json(payload):
    """Normalize `agy usage --json` payloads (including `command.data.groups[].buckets[]`)."""
    if not isinstance(payload, dict):
        return {"plan": "Ultra", "credits": None, "windows": []}

    cmd_data = (payload.get("command") or {}).get("data") if isinstance(payload.get("command"), dict) else None
    source = cmd_data if isinstance(cmd_data, dict) else payload

    plan = (
        source.get("plan")
        or source.get("planName")
        or source.get("tier")
        or payload.get("plan")
        or "Ultra"
    )
    if isinstance(plan, dict):
        plan = plan.get("name") or plan.get("tier") or "Ultra"

    credits = None
    for container in (source, payload):
        for ckey in ("credits", "modelCredits", "aiCredits"):
            if container.get(ckey) is not None:
                credits = container.get(ckey)
                break
        if credits is not None:
            break
    if isinstance(credits, dict):
        if credits.get("remaining") is not None:
            credits = credits.get("remaining")
        elif credits.get("balance") is not None:
            credits = credits.get("balance")
        else:
            credits = None

    windows = []

    # Primary official agy 1.6+ schema: command.data.groups[].buckets[]
    groups = source.get("groups")
    if isinstance(groups, list) and groups and isinstance(groups[0], dict) and isinstance(groups[0].get("buckets"), list):
        for grp in groups:
            if not isinstance(grp, dict):
                continue
            gname = str(grp.get("name") or "Model").replace(" Models", "").replace(" models", "")
            for bucket in grp.get("buckets") or []:
                if not isinstance(bucket, dict):
                    continue
                frac = bucket.get("remaining_fraction")
                if isinstance(frac, (int, float)) and not isinstance(frac, bool):
                    rem = max(0, min(100, int(round(float(frac) * 100.0))))
                else:
                    rem = _clamp_pct(bucket.get("remainingPercent") if bucket.get("remainingPercent") is not None else bucket.get("remaining"))
                if rem is None:
                    continue
                win = str(bucket.get("window") or bucket.get("name") or "").strip()
                label = f"{gname} ({win})" if win else gname
                windows.append(
                    {
                        "label": label,
                        "remaining_percent": rem,
                        "used_percent": 100 - rem,
                        "resets_at": _format_reset_time(bucket.get("reset_time") or bucket.get("resetsAt")),
                        "tone": _tone_from_remaining(rem),
                    }
                )
        return {"plan": str(plan), "credits": credits, "windows": windows}

    raw_items = None
    for key in ("quotas", "limits", "windows", "models", "modelQuotas", "groups", "items"):
        val = source.get(key)
        if isinstance(val, list):
            raw_items = val
            break
    if raw_items is None:
        raw_items = []

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        label = (
            item.get("label")
            or item.get("group")
            or item.get("modelGroup")
            or item.get("model")
            or item.get("name")
            or "Model"
        )
        window_name = item.get("window") or item.get("period") or item.get("limitType")
        full_label = f"{label} ({window_name})" if window_name and window_name not in str(label) else str(label)

        rem = _clamp_pct(
            item.get("remainingPercent")
            if item.get("remainingPercent") is not None
            else item.get("remaining_percent")
            if item.get("remaining_percent") is not None
            else item.get("remaining")
        )
        used = _clamp_pct(
            item.get("usedPercent")
            if item.get("usedPercent") is not None
            else item.get("used_percent")
            if item.get("used_percent") is not None
            else item.get("utilization")
        )
        if rem is None and used is not None:
            rem = 100 - used
        elif used is None and rem is not None:
            used = 100 - rem
        if rem is None:
            continue

        resets_at = _format_reset_time(
            item.get("resetsAt")
            or item.get("resets_at")
            or item.get("reset_time")
            or item.get("resetTime")
            or item.get("resetIn")
            or ""
        )
        windows.append(
            {
                "label": full_label,
                "remaining_percent": rem,
                "used_percent": used,
                "resets_at": resets_at,
                "tone": _tone_from_remaining(rem),
            }
        )

    return {"plan": str(plan), "credits": credits, "windows": windows}


def parse_agy_usage_text(text):
    """Fallback parser if `agy usage` emits tabular plain text."""
    windows = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith(("model", "---", "plan")):
            continue
        m = TEXT_ROW_RE.search(line)
        if not m:
            continue
        pct = _clamp_pct(m.group("pct"))
        if pct is None:
            continue
        rest = m.group("rest").strip()
        is_used = "used" in line.lower() or "使用" in line
        rem = (100 - pct) if is_used else pct
        used = pct if is_used else (100 - pct)
        windows.append(
            {
                "label": m.group("label").strip(),
                "remaining_percent": rem,
                "used_percent": used,
                "resets_at": rest[:32],
                "tone": _tone_from_remaining(rem),
            }
        )
    return {"plan": "Antigravity", "credits": None, "windows": windows}


def collect_model_usage(root=None, refresh=False, agy_bin=None, timeout_sec=6):
    """Collect Antigravity-only model quota via `agy usage --json`."""
    _ = (root, refresh)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    binary = find_agy_binary(agy_bin)
    if not binary:
        return {
            "provider": "Antigravity",
            "plan": "Ultra",
            "status": "cli_missing",
            "signed_in": False,
            "command": "agy usage --json",
            "observed_at": now_iso,
            "credits": None,
            "windows": [],
            "note": "agy CLI 未導入（install.sh で ~/.local/bin/agy を導入後に自動取得）",
        }

    try:
        proc = subprocess.run(
            [binary, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "provider": "Antigravity",
            "plan": "Ultra",
            "status": "error",
            "signed_in": False,
            "command": "agy usage --json",
            "observed_at": now_iso,
            "credits": None,
            "windows": [],
            "note": f"agy usage 取得エラー ({type(exc).__name__})",
        }

    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        needs_login = "sign in" in combined.lower() or "login" in combined.lower()
        return {
            "provider": "Antigravity",
            "plan": "Ultra",
            "status": "needs_login" if needs_login else "error",
            "signed_in": False,
            "command": "agy usage --json",
            "observed_at": now_iso,
            "credits": None,
            "windows": [],
            "note": "端末で `agy login` を 1 回実行すると Antigravity 残量を自動表示します"
            if needs_login
            else (combined.splitlines()[0][:120] if combined else f"agy usage 終了コード {proc.returncode}"),
        }

    stdout = (proc.stdout or "").strip()
    parsed = None
    if stdout.startswith("{") or stdout.startswith("["):
        try:
            raw_json = json.loads(stdout)
            if isinstance(raw_json, list):
                raw_json = {"quotas": raw_json}
            parsed = parse_agy_usage_json(raw_json)
        except json.JSONDecodeError:
            parsed = None

    if parsed is None:
        parsed = parse_agy_usage_text(stdout)

    return {
        "provider": "Antigravity",
        "plan": parsed["plan"],
        "status": "ok" if parsed["windows"] else "empty",
        "signed_in": True,
        "command": "agy usage --json",
        "observed_at": now_iso,
        "credits": parsed["credits"],
        "windows": parsed["windows"],
        "note": "" if parsed["windows"] else "枠データなし（プランまたは出力形式を確認）",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect Antigravity model quota via `agy usage --json`.")
    parser.add_argument("--refresh", action="store_true", help="Accepted for CLI compatibility")
    parser.add_argument("--agy-bin", help="Override path to agy binary")
    args = parser.parse_args(argv)
    print(json.dumps(collect_model_usage(refresh=args.refresh, agy_bin=args.agy_bin), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
