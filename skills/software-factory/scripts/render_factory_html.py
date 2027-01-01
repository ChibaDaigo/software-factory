#!/usr/bin/env python3
"""Render the graphical multi-repo Software Factory HTML UI (Light/Dark, MCP App & Cloud embed)."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mise  # noqa: E402
import lifecycle_gc  # noqa: E402
import model_usage  # noqa: E402


def _escape_json_for_script(obj):
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(mise, mode="generative-ui", default_tab="auto"):
    """Render standalone HTML.

    mode="generative-ui": Inline Antigravity Cloud/Mobile embed (responsive, 1-tap copy & direct links).
    mode="mcp-app": Self-contained Antigravity MCP App with JSON-RPC 2.0 bridge (zero external CDN).
    """
    is_mcp = mode == "mcp-app"
    initial_data = mise or {
        "schema_version": 1,
        "observed_at": "",
        "totals": {"queued": 0, "building": 0, "done": 0, "confirmed": 0},
        "repos": [],
        "orders": [],
        "cards": [],
        "model_usage": {
            "provider": "Antigravity",
            "plan": "Ultra",
            "status": "empty",
            "signed_in": False,
            "command": "agy usage --json",
            "observed_at": "",
            "credits": None,
            "windows": [],
            "note": "",
        },
        "lifecycle": {
            "available": False,
            "dry_run": True,
            "scanned": 0,
            "active_running": 0,
            "protected": 0,
            "archived": [],
            "deleted": [],
            "skipped_count": 0,
        },
    }
    embedded_json = _escape_json_for_script(initial_data)
    head_extra = (
        '<script src="https://cdn.tailwindcss.com/3.4.17/tailwindcss.min.js"></script>'
        if not is_mcp
        else ""
    )
    refresh_btn_html = (
        '<button class="btn icon-only" id="btn-refresh" type="button" title="盤面を更新" aria-label="盤面を更新"></button>'
        if is_mcp
        else ""
    )
    toggle_issue_btn_html = (
        '<button class="btn" id="btn-toggle-issue" type="button">+ 起票</button>'
        if is_mcp
        else ""
    )
    issue_bar_html = (
        '<section id="issue-bar" class="card" style="margin-bottom:10px;">'
        '<div class="section-head" style="margin-bottom:8px;">'
        '<span class="section-title">新規起票</span>'
        '<div class="row-left">'
        '<span class="muted" id="issue-status"></span>'
        '<button class="btn" id="btn-collapse-issue" type="button" aria-expanded="true">折りたたむ</button>'
        '</div></div>'
        '<div id="issue-bar-body" class="stack">'
        '<div class="row-left">'
        '<select class="select" id="issue-repo" aria-label="対象リポジトリ"></select>'
        '<select class="select" id="issue-priority" aria-label="優先度">'
        '<option value="p0">最優先</option><option value="p1">高</option><option value="p2" selected>中</option><option value="p3">低</option>'
        '</select>'
        '<input class="input" id="issue-title" placeholder="タイトル" style="flex:1;min-width:200px;" />'
        '</div>'
        '<textarea class="input" id="issue-body" rows="3" placeholder="内容・完了条件を入力（Cmd/Ctrl + Enter で起票）" style="width:100%;min-height:78px;resize:vertical;"></textarea>'
        '<div class="row"><span class="muted">Cmd / Ctrl + Enter で起票</span><button class="btn primary" id="btn-create-issue" type="button">起票する</button></div>'
        '</div></section>'
        if is_mcp
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="ja" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Software Factory</title>
  {head_extra}
  <style>
    :root, [data-theme="dark"] {{
      color-scheme: dark;
      --bg: #0c0f16;
      --surface: #131824;
      --surface-2: #1a2132;
      --surface-hover: #212a3f;
      --border: #263147;
      --border-strong: #374766;
      --text: #eef2f8;
      --muted: #93a1b8;
      --primary: #38bdf8;
      --primary-bg: rgba(56, 189, 248, 0.14);
      --indigo: #818cf8;
      --indigo-bg: rgba(129, 140, 248, 0.15);
      --success: #34d399;
      --success-bg: rgba(52, 211, 153, 0.14);
      --warning: #fbbf24;
      --warning-bg: rgba(251, 191, 36, 0.14);
      --error: #f87171;
      --error-bg: rgba(248, 113, 113, 0.15);
      --teal: #2dd4bf;
      --teal-bg: rgba(45, 212, 191, 0.15);
      --violet: #c084fc;
      --violet-bg: rgba(192, 132, 252, 0.15);
      --slate: #94a3b8;
      --slate-bg: rgba(148, 163, 184, 0.15);
      --card-error-bg: rgba(248, 113, 113, 0.11);
      --card-error-hover: rgba(248, 113, 113, 0.18);
      --card-error-border: rgba(248, 113, 113, 0.38);
      --card-warning-bg: rgba(251, 191, 36, 0.11);
      --card-warning-hover: rgba(251, 191, 36, 0.18);
      --card-warning-border: rgba(251, 191, 36, 0.38);
      --card-primary-bg: rgba(56, 189, 248, 0.10);
      --card-primary-hover: rgba(56, 189, 248, 0.17);
      --card-primary-border: rgba(56, 189, 248, 0.34);
      --card-teal-bg: rgba(45, 212, 191, 0.10);
      --card-teal-hover: rgba(45, 212, 191, 0.17);
      --card-teal-border: rgba(45, 212, 191, 0.36);
      --card-violet-bg: rgba(192, 132, 252, 0.11);
      --card-violet-hover: rgba(192, 132, 252, 0.18);
      --card-violet-border: rgba(192, 132, 252, 0.36);
      --card-indigo-bg: rgba(129, 140, 248, 0.11);
      --card-indigo-hover: rgba(129, 140, 248, 0.18);
      --card-indigo-border: rgba(129, 140, 248, 0.36);
      --card-success-bg: rgba(52, 211, 153, 0.10);
      --card-success-hover: rgba(52, 211, 153, 0.16);
      --card-success-border: rgba(52, 211, 153, 0.34);
      --card-slate-bg: rgba(148, 163, 184, 0.09);
      --card-slate-hover: rgba(148, 163, 184, 0.15);
      --card-slate-border: rgba(148, 163, 184, 0.30);
      --svg-bg: #0f1420;
      --svg-card: #161d2d;
      --svg-grid: rgba(148, 163, 184, 0.10);
      --pipe-idle: #2c3852;
      --img-outline: oklch(1 0 0 / 0.1);
      --shadow: 0 1px 0 rgba(255, 255, 255, 0.04) inset, 0 8px 24px rgba(0, 0, 0, 0.30);
      --shadow-card: 0 1px 0 rgba(255, 255, 255, 0.03) inset, 0 2px 8px rgba(0, 0, 0, 0.22);
      --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
      --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);
      --radius: 14px;
      --radius-inner: 10px;
      --font: Inter, system-ui, -apple-system, "Segoe UI", "Noto Sans JP", sans-serif;
    }}
    [data-theme="light"] {{
      color-scheme: light;
      --bg: #f4f6fb;
      --surface: #ffffff;
      --surface-2: #f8fafd;
      --surface-hover: #eef3fa;
      --border: #dce3ef;
      --border-strong: #b9c6db;
      --text: #111827;
      --muted: #5b677d;
      --primary: #0284c7;
      --primary-bg: rgba(2, 132, 199, 0.11);
      --indigo: #4f46e5;
      --indigo-bg: rgba(79, 70, 229, 0.11);
      --success: #059669;
      --success-bg: rgba(5, 150, 105, 0.11);
      --warning: #b45309;
      --warning-bg: rgba(217, 119, 6, 0.12);
      --error: #dc2626;
      --error-bg: rgba(220, 38, 38, 0.11);
      --teal: #0f766e;
      --teal-bg: rgba(13, 148, 136, 0.12);
      --violet: #7e22ce;
      --violet-bg: rgba(147, 51, 234, 0.11);
      --slate: #475569;
      --slate-bg: rgba(100, 116, 139, 0.12);
      --card-error-bg: rgba(220, 38, 38, 0.06);
      --card-error-hover: rgba(220, 38, 38, 0.11);
      --card-error-border: rgba(220, 38, 38, 0.30);
      --card-warning-bg: rgba(217, 119, 6, 0.07);
      --card-warning-hover: rgba(217, 119, 6, 0.12);
      --card-warning-border: rgba(217, 119, 6, 0.34);
      --card-primary-bg: rgba(2, 132, 199, 0.06);
      --card-primary-hover: rgba(2, 132, 199, 0.11);
      --card-primary-border: rgba(2, 132, 199, 0.28);
      --card-teal-bg: rgba(13, 148, 136, 0.06);
      --card-teal-hover: rgba(13, 148, 136, 0.11);
      --card-teal-border: rgba(13, 148, 136, 0.30);
      --card-violet-bg: rgba(147, 51, 234, 0.06);
      --card-violet-hover: rgba(147, 51, 234, 0.11);
      --card-violet-border: rgba(147, 51, 234, 0.30);
      --card-indigo-bg: rgba(79, 70, 229, 0.06);
      --card-indigo-hover: rgba(79, 70, 229, 0.11);
      --card-indigo-border: rgba(79, 70, 229, 0.30);
      --card-success-bg: rgba(5, 150, 105, 0.06);
      --card-success-hover: rgba(5, 150, 105, 0.11);
      --card-success-border: rgba(5, 150, 105, 0.28);
      --card-slate-bg: rgba(100, 116, 139, 0.06);
      --card-slate-hover: rgba(100, 116, 139, 0.10);
      --card-slate-border: rgba(100, 116, 139, 0.28);
      --svg-bg: #f9fbff;
      --svg-card: #ffffff;
      --svg-grid: rgba(71, 85, 105, 0.11);
      --pipe-idle: #cbd5e1;
      --img-outline: oklch(0 0 0 / 0.1);
      --shadow: 0 1px 2px rgba(15, 23, 42, 0.05), 0 8px 22px rgba(15, 23, 42, 0.07);
      --shadow-card: 0 1px 2px rgba(15, 23, 42, 0.04);
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0; padding: 0;
      background: var(--bg); color: var(--text);
      font-family: var(--font); font-size: 13px; line-height: 1.5;
      -webkit-font-smoothing: antialiased;
      transition: background-color 180ms var(--ease-out), color 180ms var(--ease-out);
    }}
    .tabular {{ font-variant-numeric: tabular-nums; }}
    button, select, input, textarea {{ -webkit-tap-highlight-color: transparent; }}
    :focus-visible {{ outline: 2px solid var(--primary); outline-offset: 2px; }}
    .shell {{ max-width: 1220px; margin: 0 auto; padding: 12px 14px 20px; }}

    /* Compact Header */
    .topbar {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 8px; padding: 8px 12px; margin-bottom: 12px;
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 14px; box-shadow: var(--shadow);
    }}
    .top-group {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
    .brand {{ display: inline-flex; align-items: center; gap: 7px; font-weight: 800; font-size: 14px; letter-spacing: -0.01em; }}
    .brand-icon {{
      width: 26px; height: 26px; border-radius: 8px;
      display: inline-flex; align-items: center; justify-content: center;
      background: var(--primary-bg); color: var(--primary);
    }}
    .seg-tabs {{
      display: inline-flex; align-items: center; gap: 2px;
      background: var(--surface-2); border: 1px solid var(--border);
      border-radius: 10px; padding: 2px;
    }}
    .tab-btn {{
      display: inline-flex; align-items: center; gap: 5px;
      border: 0; background: transparent; color: var(--muted);
      padding: 5px 11px; border-radius: 8px; font-size: 12px; font-weight: 600;
      cursor: pointer; transition: background-color 160ms var(--ease-out), color 160ms var(--ease-out), transform 140ms var(--ease-out);
    }}
    .tab-btn:active {{ transform: scale(0.97); }}
    .tab-btn.active {{ background: var(--surface); color: var(--primary); box-shadow: 0 1px 4px rgba(0,0,0,0.14); }}

    /* Header Pills & Icon Buttons */
    .pill {{
      display: inline-flex; align-items: center; gap: 5px;
      padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 700;
      white-space: nowrap; font-variant-numeric: tabular-nums;
    }}
    .tone-primary {{ background: var(--primary-bg); color: var(--primary); }}
    .tone-indigo {{ background: var(--indigo-bg); color: var(--indigo); }}
    .tone-success {{ background: var(--success-bg); color: var(--success); }}
    .tone-warning {{ background: var(--warning-bg); color: var(--warning); }}
    .tone-error {{ background: var(--error-bg); color: var(--error); }}
    .tone-teal {{ background: var(--teal-bg); color: var(--teal); }}
    .tone-violet {{ background: var(--violet-bg); color: var(--violet); }}
    .tone-slate {{ background: var(--slate-bg); color: var(--slate); }}
    .tone-muted {{ background: var(--surface-2); color: var(--muted); border: 1px solid var(--border); }}

    .btn {{
      display: inline-flex; align-items: center; justify-content: center; gap: 5px;
      border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
      padding: 5px 10px; border-radius: 9px; font-size: 12px; font-weight: 600;
      cursor: pointer; white-space: nowrap;
      transition: background-color 150ms var(--ease-out), border-color 150ms var(--ease-out), transform 140ms var(--ease-out), filter 150ms var(--ease-out);
    }}
    .btn:active {{ transform: scale(0.97); }}
    .btn:disabled {{ opacity: 0.55; cursor: not-allowed; }}
    .btn.icon-only {{ padding: 5px 7px; }}
    .btn.primary {{ background: var(--primary); color: #ffffff; border-color: transparent; }}
    .btn.success {{ background: var(--success); color: #052e1e; border-color: transparent; }}
    .btn.active {{ border-color: var(--primary); background: var(--primary-bg); color: var(--primary); }}

    /* Header Mini Quota & GC Widgets */
    .meter-chip {{
      display: inline-flex; align-items: center; gap: 6px;
      padding: 4px 8px; border-radius: 9px;
      background: var(--surface-2); border: 1px solid var(--border);
      font-size: 11px; font-weight: 600; color: var(--text);
      cursor: pointer; font-variant-numeric: tabular-nums;
      transition: border-color 150ms var(--ease-out), transform 140ms var(--ease-out);
    }}
    .meter-chip:active {{ transform: scale(0.97); }}
    .mini-bar {{ width: 38px; height: 6px; border-radius: 999px; background: var(--border); overflow: hidden; }}
    .mini-fill {{ height: 100%; border-radius: 999px; background: var(--success); transition: width 220ms var(--ease-out); }}

    /* Header Slide-down Quick Bar & Drawer Enter Motion */
    @keyframes surfaceIn {{
      from {{ opacity: 0; transform: translateY(-4px) scale(0.985); }}
      to {{ opacity: 1; transform: translateY(0) scale(1); }}
    }}
    .quick-panel, #detail-drawer {{
      overscroll-behavior: contain;
      animation: surfaceIn 180ms var(--ease-out);
    }}
    .quick-panel {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: 10px 12px; margin-bottom: 12px;
      box-shadow: var(--shadow);
    }}
    .row {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }}
    .row-left {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}

    /* Cards & Layout */
    .card {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: 12px;
      box-shadow: var(--shadow);
    }}
    .section-head {{
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
      margin-bottom: 10px;
    }}
    .section-title {{
      display: inline-flex; align-items: center; gap: 7px;
      font-weight: 700; font-size: 13px; color: var(--text);
    }}
    .icon-badge {{
      width: 24px; height: 24px; border-radius: 7px;
      display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    }}
    .muted {{ color: var(--muted); font-size: 11px; }}
    .hidden {{ display: none !important; }}

    /* Topology Stage */
    .topology-card {{
      background: var(--svg-bg); border: 1px solid var(--border);
      border-radius: 14px; padding: 10px 12px 8px; margin-bottom: 12px;
      overflow-x: auto; box-shadow: var(--shadow);
    }}
    @keyframes dashFlow {{ to {{ stroke-dashoffset: -36; }} }}
    @keyframes pulseRing {{ 0%, 100% {{ opacity: 0.22; }} 50% {{ opacity: 0.65; }} }}
    @keyframes burstPop {{ 0% {{ transform: translate(-50%,-50%) scale(0.4); opacity: 1; }} 100% {{ transform: translate(-50%,-50%) scale(2.1); opacity: 0; }} }}
    .pipe-flow {{ stroke-dasharray: 9 9; animation: dashFlow 1.05s linear infinite; }}
    .pipe-idle {{ stroke-dasharray: 4 6; opacity: 0.55; }}
    .pulse-halo {{ animation: pulseRing 2.2s ease-in-out infinite; }}
    .node-hit {{ cursor: pointer; }}
    .node-hit:hover .station-frame {{ filter: brightness(1.08); }}
    .burst-ring {{
      position: fixed; pointer-events: none; width: 32px; height: 32px;
      border-radius: 999px; border: 2px solid var(--success);
      animation: burstPop 0.5s ease-out forwards; z-index: 9999;
    }}
    @media (prefers-reduced-motion: reduce) {{
      .pipe-flow, .pulse-halo, .burst-ring, .quick-panel, #detail-drawer {{ animation: none !important; }}
      .toast, .g-card, .g-card-btn, .chip, .id-link, .btn, .tab-btn, .meter-chip {{ transition: none !important; }}
    }}

    /* Lower Map Grid */
    .split-grid {{ display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 12px; }}
    .stack {{ display: flex; flex-direction: column; gap: 10px; }}

    /* Graphical Item Cards */
    .g-card {{
      position: relative; overflow: hidden;
      background: var(--card-bg, var(--surface-2));
      border: 1px solid var(--card-border, var(--border));
      border-radius: var(--radius-inner); padding: 10px 12px 10px 16px;
      box-shadow: var(--shadow-card);
      transition: border-color 150ms var(--ease-out), background-color 150ms var(--ease-out), transform 140ms var(--ease-out);
    }}
    .g-card::before {{
      content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 5px;
      background: var(--accent-bar, var(--primary));
    }}
    .card-tone-error {{ --accent-bar: var(--error); --card-bg: var(--card-error-bg); --card-bg-hover: var(--card-error-hover); --card-border: var(--card-error-border); }}
    .card-tone-warning {{ --accent-bar: var(--warning); --card-bg: var(--card-warning-bg); --card-bg-hover: var(--card-warning-hover); --card-border: var(--card-warning-border); }}
    .card-tone-primary {{ --accent-bar: var(--primary); --card-bg: var(--card-primary-bg); --card-bg-hover: var(--card-primary-hover); --card-border: var(--card-primary-border); }}
    .card-tone-teal {{ --accent-bar: var(--teal); --card-bg: var(--card-teal-bg); --card-bg-hover: var(--card-teal-hover); --card-border: var(--card-teal-border); }}
    .card-tone-violet {{ --accent-bar: var(--violet); --card-bg: var(--card-violet-bg); --card-bg-hover: var(--card-violet-hover); --card-border: var(--card-violet-border); }}
    .card-tone-indigo {{ --accent-bar: var(--indigo); --card-bg: var(--card-indigo-bg); --card-bg-hover: var(--card-indigo-hover); --card-border: var(--card-indigo-border); }}
    .card-tone-success {{ --accent-bar: var(--success); --card-bg: var(--card-success-bg); --card-bg-hover: var(--card-success-hover); --card-border: var(--card-success-border); }}
    .card-tone-slate {{ --accent-bar: var(--slate); --card-bg: var(--card-slate-bg); --card-bg-hover: var(--card-slate-hover); --card-border: var(--card-slate-border); }}
    .legend-dot {{
      display: inline-block; width: 8px; height: 8px; border-radius: 999px; flex-shrink: 0;
    }}
    .legend-item {{
      display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--muted);
    }}
    .g-card-btn {{
      width: 100%; text-align: left; color: inherit; cursor: pointer;
      display: block; margin-top: 7px;
    }}
    .g-card-btn:active {{ transform: scale(0.99); }}
    .card-linked-highlight {{
      border-color: var(--primary) !important;
      box-shadow: 0 0 0 2px var(--primary-bg), 0 0 0 1px var(--primary) inset;
    }}
    .link-pill {{
      display: inline-flex; align-items: center; gap: 3px;
      padding: 1px 6px; border-radius: 999px; font-size: 10.5px; font-weight: 700;
      border: 1px solid var(--border-strong); background: var(--surface); color: var(--text);
      font-variant-numeric: tabular-nums;
    }}
    .linked-box {{
      margin-top: 8px; padding: 8px 10px; border-radius: 10px;
      background: var(--bg); border: 1px solid var(--border);
      display: flex; flex-direction: column; gap: 6px;
    }}
    .linked-row {{
      display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
      padding: 5px 7px; border-radius: 8px; background: var(--surface); border: 1px solid var(--border);
    }}
    @media (hover: hover) and (pointer: fine) {{
      .tab-btn:hover {{ color: var(--text); }}
      .btn:hover {{ background: var(--surface-hover); border-color: var(--border-strong); }}
      .btn.primary:hover {{ filter: brightness(1.07); }}
      .btn.success:hover {{ filter: brightness(1.06); }}
      .meter-chip:hover {{ border-color: var(--border-strong); }}
      .g-card:hover {{ border-color: var(--accent-bar, var(--border-strong)); background: var(--card-bg-hover, var(--surface-hover)); }}
      .chip:hover {{ color: var(--primary); border-color: var(--primary); background: var(--primary-bg); }}
      .id-link:hover {{ color: var(--primary); border-color: var(--primary); }}
    }}
    .item-title {{ font-weight: 700; font-size: 12.5px; color: var(--text); word-break: break-word; }}
    .meta-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 5px; }}
    .attempt-dots {{ display: inline-flex; align-items: center; gap: 3px; }}
    .dot {{ width: 6px; height: 6px; border-radius: 999px; background: var(--border-strong); }}
    .dot.used {{ background: var(--warning); }}
    .dot.max {{ background: var(--error); }}

    /* Repo Mini Visual Bar */
    .repo-bar {{
      display: flex; height: 6px; width: 100%; border-radius: 999px;
      overflow: hidden; background: var(--border); margin-top: 8px; gap: 1px;
    }}
    .repo-seg {{ height: 100%; }}

    /* Kanban */
    .kanban-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
    .col-card {{
      background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: 10px; min-height: 140px;
    }}
    .col-card.highlight {{ border-color: var(--success); }}

    /* Inputs & Presets */
    .input, .select {{
      border: 1px solid var(--border); background: var(--bg); color: var(--text);
      padding: 6px 9px; border-radius: 8px; font-size: 12px; font-family: inherit;
    }}
    .input:focus, .select:focus {{ outline: 2px solid var(--primary); outline-offset: -1px; }}
    .reply-box {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; align-items: center; }}
    .reply-input {{ flex: 1 1 100%; width: 100%; min-height: 54px; resize: vertical; line-height: 1.5; }}
    .id-link {{
      display: inline-flex; align-items: center; gap: 4px;
      border: 1px solid var(--border); background: var(--surface); color: var(--muted);
      padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; cursor: pointer;
      font-variant-numeric: tabular-nums;
      transition: color 150ms var(--ease-out), border-color 150ms var(--ease-out), transform 140ms var(--ease-out);
    }}
    .id-link:active {{ transform: scale(0.96); }}
    .chip-row {{ display: flex; flex-wrap: wrap; gap: 5px; width: 100%; }}
    .chip {{
      border: 1px solid var(--border); background: var(--surface); color: var(--muted);
      padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; cursor: pointer;
      transition: color 150ms var(--ease-out), border-color 150ms var(--ease-out), background-color 150ms var(--ease-out), transform 140ms var(--ease-out);
    }}
    .chip:active {{ transform: scale(0.96); }}
    .toast-host {{
      position: fixed; right: 16px; bottom: 16px; z-index: 9999;
      display: flex; flex-direction: column; gap: 6px; pointer-events: none;
    }}
    .toast {{
      pointer-events: auto;
      padding: 8px 13px; border-radius: 10px; font-size: 12px; font-weight: 600;
      background: var(--surface); color: var(--text);
      border: 1px solid var(--border-strong); box-shadow: var(--shadow);
      opacity: 0; transform: translateY(10px) scale(0.96);
      transition: opacity 200ms var(--ease-out), transform 220ms var(--ease-out);
    }}
    .toast.show {{ opacity: 1; transform: translateY(0) scale(1); }}
    .toast.toast-success {{ border-color: var(--success); }}
    .toast.toast-error {{ border-color: var(--error); }}
    .blocked-box {{
      margin-top: 8px; padding: 8px 10px; border-radius: 9px;
      background: var(--warning-bg); border: 1px solid var(--border);
      display: flex; flex-direction: column; gap: 4px; font-size: 11.5px;
    }}
    .blocked-row {{ display: flex; gap: 6px; align-items: baseline; }}
    .blocked-key {{ font-weight: 800; color: var(--warning); white-space: nowrap; flex-shrink: 0; }}
    .thread-box {{
      margin-top: 8px; padding: 8px 10px; border-radius: 10px;
      background: var(--surface); border: 1px solid var(--border);
      display: flex; flex-direction: column; gap: 6px;
    }}
    .thread-head {{
      display: flex; align-items: center; justify-content: space-between; gap: 6px;
      font-size: 11px; font-weight: 700; color: var(--muted);
    }}
    .thread-item {{
      padding: 8px 10px; border-radius: 9px; font-size: 11.5px; line-height: 1.55;
      border: 1px solid var(--border); background: var(--surface-2);
      display: flex; flex-direction: column; gap: 5px;
    }}
    .thread-item.thread-report {{ border-left: 3px solid var(--primary); }}
    .thread-item.thread-blocked {{ background: var(--warning-bg); border-left: 3px solid var(--warning); }}
    .thread-item.thread-user {{ margin-left: 14px; border-left: 3px solid var(--indigo); background: var(--indigo-bg); }}
    .thread-meta {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 10.5px; color: var(--muted); }}
    .thread-field {{ display: flex; gap: 8px; align-items: baseline; word-break: break-word; }}
    .thread-field > span:last-child {{ min-width: 0; overflow-wrap: anywhere; }}
    .thread-key {{ font-weight: 800; color: var(--primary); white-space: nowrap; flex-shrink: 0; min-width: 72px; }}
    .thread-item.thread-blocked .thread-key {{ color: var(--warning); }}
    .visual-strip {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 5px; align-items: flex-start; }}
    .visual-card {{
      display: inline-flex; flex-direction: column; gap: 4px;
      padding: 4px; border-radius: 8px; background: var(--surface);
      border: 1px solid var(--border); max-width: 240px;
    }}
    .visual-thumb {{
      display: block; max-width: 228px; max-height: 120px; width: auto; height: auto;
      border-radius: 6px; object-fit: cover; cursor: pointer;
      outline: 1px solid var(--img-outline); outline-offset: -1px;
    }}
    .visual-video {{
      display: block; max-width: 228px; max-height: 130px; border-radius: 6px; background: #000;
    }}

    .usage-list {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px; margin-top: 8px; }}
    .usage-bar-bg {{ height: 7px; border-radius: 999px; background: var(--border); overflow: hidden; margin-top: 5px; }}
    .usage-bar-fill {{ height: 100%; border-radius: 999px; transition: width 0.25s ease; }}

    .empty-state {{
      display: flex; align-items: center; gap: 10px;
      padding: 12px; border-radius: 10px;
      background: var(--success-bg); color: var(--success); font-weight: 600; font-size: 12px;
    }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px;
      background: var(--bg); border: 1px solid var(--border);
      padding: 2px 6px; border-radius: 6px; color: var(--text);
    }}

    @media (max-width: 980px) {{
      .split-grid {{ grid-template-columns: 1fr; }}
      .kanban-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    @media (max-width: 640px) {{
      .shell {{ padding: 8px; }}
      .kanban-grid {{ grid-template-columns: 1fr; }}
      .btn {{ padding: 6px 10px; }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="top-group">
        <span class="brand">
          <span class="brand-icon" id="brand-icon"></span>
          <span>Factory</span>
        </span>
        <span class="pill tone-success" id="needs-pill">稼働中</span>
        <span class="muted" id="observed-at"></span>
        <nav class="seg-tabs" aria-label="表示切替">
          <button class="tab-btn active" data-tab="map" type="button" id="tab-map">パイプライン</button>
          <button class="tab-btn" data-tab="kanban" type="button" id="tab-kanban">カンバン</button>
          <button class="tab-btn" data-tab="mobile" type="button" id="tab-mobile">モバイル</button>
        </nav>
      </div>
      <div class="top-group">
        <button class="meter-chip" id="hdr-usage-chip" type="button" title="Antigravity モデル残量を表示"></button>
        <button class="btn icon-only" id="btn-usage-reload" type="button" title="Antigravity 残量を更新" aria-label="Antigravity 残量を更新"></button>
        <button class="meter-chip" id="hdr-gc-chip" type="button" title="エージェント整理（アーカイブ・削除）"></button>
        <button class="btn primary" id="btn-toggle-project" type="button"></button>
        <button class="btn icon-only" id="btn-theme" type="button" title="ライト・ダーク切替" aria-label="ライト・ダーク切替"></button>
        <button class="btn icon-only" id="btn-sound" type="button" title="効果音 ON/OFF" aria-label="効果音 ON/OFF"></button>
        {refresh_btn_html}
      </div>
    </header>

    <!-- Header Expandable Quick Panels (zero main-section clutter) -->
    <section id="panel-project" class="quick-panel hidden" aria-label="リポジトリ接続・新規作成">
      <div class="row" style="margin-bottom:8px;">
        <div class="row-left">
          <span class="section-title" id="proj-panel-title"></span>
          <div class="seg-tabs" role="tablist" aria-label="リポジトリ追加モード">
            <button class="tab-btn active" id="tab-proj-connect" type="button" role="tab" aria-selected="true">既存を接続</button>
            <button class="tab-btn" id="tab-proj-create" type="button" role="tab" aria-selected="false">新規作成</button>
          </div>
        </div>
        <div class="row-left">
          <span class="muted" id="project-status"></span>
          <button class="btn icon-only" id="btn-close-project" type="button" aria-label="閉じる">✕</button>
        </div>
      </div>
      <div id="pane-proj-connect" class="row-left">
        <select class="select" id="connect-repo-select" aria-label="GitHub 既存リポジトリ候補" style="max-width:240px;">
          <option value="">GitHub から選択（任意）</option>
        </select>
        <button class="btn" id="btn-load-repos" type="button" title="GitHub リポジトリ一覧を取得">一覧読込</button>
        <input class="input" id="connect-repo-input" placeholder="owner/repo または GitHub URL" style="flex:1 1 200px; max-width:280px;" />
        <select class="select" id="connect-repo-stack" aria-label="技術スタック">
          <option value="auto" selected>自動検出（推奨）</option>
          <option value="node-pnpm">Node / pnpm</option>
          <option value="rust">Rust</option>
          <option value="python">Python</option>
          <option value="custom">Custom</option>
        </select>
        <input class="input" id="connect-repo-branch" placeholder="統合ブランチ（空欄=自動）" style="width:165px;" />
        <button class="btn primary" id="btn-connect-repo" type="button">接続する</button>
      </div>
      <div id="pane-proj-create" class="row-left hidden">
        <input class="input" id="new-project-name" placeholder="新規プロジェクト名（例: orbit-app）" style="flex:1 1 200px; max-width:260px;" />
        <select class="select" id="new-project-stack" aria-label="技術スタック">
          <option value="auto" selected>自動検出（推奨）</option>
          <option value="node-pnpm">Node / pnpm</option>
          <option value="rust">Rust</option>
          <option value="python">Python</option>
          <option value="custom">Custom</option>
        </select>
        <button class="btn primary" id="btn-create-project" type="button">1クリック作成</button>
      </div>
    </section>

    <section id="panel-usage" class="quick-panel hidden" aria-label="Antigravity モデル残量詳細"></section>
    <section id="panel-gc" class="quick-panel hidden" aria-label="エージェント整理詳細"></section>
    <section id="leak-alert-banner" class="quick-panel hidden" aria-label="報告・セッション漏れ検知"></section>
    {issue_bar_html}

    <!-- View 1: Pipeline Map -->
    <main id="view-map">
      <section class="topology-card" id="factory-topology"></section>
      <div class="split-grid">
        <div class="stack">
          <section class="card" id="map-needs-action"></section>
          <section class="card" id="map-recent-reports"></section>
        </div>
        <div class="stack">
          <section class="card" id="map-repos-card"></section>
          <section class="card" id="orders-box"></section>
        </div>
      </div>
    </main>

    <!-- View 2: Kanban -->
    <main id="view-kanban" class="hidden">
      <section class="card" style="margin-bottom:10px;">
        <div class="row">
          <div class="row-left" id="repo-filters"></div>
          <div class="row-left">
            <div class="row-left" id="kind-filters"></div>
            <label class="muted" for="merged-limit-select" style="display:inline-flex;align-items:center;gap:4px;">
              完了・確認済み表示
              <select class="select" id="merged-limit-select" style="padding:3px 6px;">
                <option value="3">3件</option>
                <option value="5" selected>5件</option>
                <option value="10">10件</option>
                <option value="20">20件</option>
              </select>
            </label>
            {toggle_issue_btn_html}
          </div>
        </div>
        <div class="row-left" id="status-filters" style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border);"></div>
      </section>
      <section id="detail-drawer" class="card hidden" style="margin-bottom:10px;"></section>
      <section class="kanban-grid" id="kanban-grid"></section>
    </main>

    <!-- View 3: Mobile Compact -->
    <main id="view-mobile" class="hidden">
      <div class="stack">
        <div class="row-left" id="mobile-summary-strip"></div>
        <section id="mobile-drawer" class="card hidden"></section>
        <section class="card" id="mobile-needs-list"></section>
        <section class="card" id="mobile-orders-list"></section>
      </div>
    </main>
  </div>
  <div id="toast-host" class="toast-host" aria-live="polite"></div>

  <script>
    const IS_MCP_APP = {"true" if is_mcp else "false"};
    const DEFAULT_TAB_SETTING = {json.dumps(default_tab)};
    let state = {embedded_json};
    let activeTab = DEFAULT_TAB_SETTING === "auto"
      ? (window.innerWidth <= 640 ? "mobile" : "map")
      : DEFAULT_TAB_SETTING;
    let repoFilter = "all";
    let kindFilter = "all";
    let statusFilter = "all";
    let mergedLimit = 5;
    let graphCollapsed = false;
    try {{ graphCollapsed = window.localStorage.getItem("factory-graph-collapsed") === "1"; }} catch (_) {{}}
    let soundEnabled = true;
    let hostCanMessage = false;
    let audioCtx = null;

    const SVG_NS = "http://www.w3.org/2000/svg";
    const ICONS = {{
      factory: "M3 20V10l5 3V10l5 3V5h8v15H3zm13-11v2m0 4v2m-4-2v2",
      sun: "M12 3v2m0 14v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M3 12h2m14 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8z",
      moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
      soundOn: "M11 5L6 9H2v6h4l5 4V5zm4.5 3.5a5 5 0 0 1 0 7m2.8-9.8a9 9 0 0 1 0 12.6",
      soundOff: "M11 5L6 9H2v6h4l5 4V5zm11 4l-6 6m0-6l6 6",
      refresh: "M21 12a9 9 0 1 1-2.64-6.36L21 8m0-5v5h-5",
      bolt: "M13 2L3 14h8l-1 8l10-12h-8l1-8z",
      plus: "M12 5v14M5 12h14",
      archive: "M3 6h18v4H3V6zm2 4v9h14v-9M10 14h4",
      pr: "M6 5a2 2 0 1 0 0 4a2 2 0 0 0 0-4zm0 4v10m12-4a2 2 0 1 0 0 4a2 2 0 0 0 0-4zm0 0V9a3 3 0 0 0-3-3h-3",
      issue: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18zm0 5v4m0 4h.01",
      bot: "M4 11h16v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8zm8-7v4m-4 7h.01M16 15h.01M8 8h8",
      repo: "M4 5a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5z",
      bell: "M18 8a6 6 0 1 0-12 0c0 7-3 8-3 8h18s-3-1-3-8zm-7.7 12a2 2 0 0 0 3.4 0",
      check: "M20 6L9 17l-5-5",
      send: "M22 2L11 13M22 2l-7 20l-4-9l-9-4l20-7z",
      ext: "M14 4h6v6m0-6L10 14M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
      queue: "M4 6h16M4 12h16M4 18h10",
      shield: "M12 3l8 4v5c0 5-3.5 8-8 9c-4.5-1-8-4-8-9V7l8-4zm-3 9l2 2l4-4",
      code: "M8 7l-5 5l5 5M16 7l5 5l-5 5M14 4l-4 16",
      merge: "M6 5a2 2 0 1 0 0 4a2 2 0 0 0 0-4zm0 4v10M18 15a2 2 0 1 0 0 4a2 2 0 0 0 0-4zm-12-6c0 4 12 2 12 6",
      chat: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
      image: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm4.5 5a1.5 1.5 0 1 0 0-3a1.5 1.5 0 0 0 0 3zM21 16l-5-5l-7 7",
      play: "M6 4l14 8l-14 8V4z"
    }};

    const COLUMNS = [
      {{ id: "queued", label: "作業待ち", sub: "待機", color: "var(--slate)", icon: "queue" }},
      {{ id: "building", label: "作業中", sub: "実装・検証", color: "var(--primary)", icon: "code" }},
      {{ id: "done", label: "完了", sub: "自律完了・停止済", color: "var(--success)", icon: "check", highlight: true }},
      {{ id: "confirmed", label: "確認済み", sub: "アーカイブ", color: "var(--indigo)", icon: "merge" }}
    ];

    const REPLY_PRESETS = [
      ["修正依頼", "ここを修正して再実行してください。"],
      ["見た目調整", "UI の見た目・余白を調整して画像付きで報告してください。"],
      ["別案へ切替", "提示された別のパターンへ切り替えて反映してください。"],
      ["テスト追加", "境界ケースのテストを追加して再検証してください。"]
    ];

    const prefersReducedMotion = () =>
      Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

    const svgEl = (tag, attrs) => {{
      const node = document.createElementNS(SVG_NS, tag);
      Object.entries(attrs || {{}}).forEach(([k, v]) => node.setAttribute(k, String(v)));
      return node;
    }};

    const iconSvg = (name, size = 15, strokeWidth = 1.9) => {{
      const s = svgEl("svg", {{
        width: size, height: size, viewBox: "0 0 24 24",
        fill: "none", stroke: "currentColor",
        "stroke-width": strokeWidth, "stroke-linecap": "round", "stroke-linejoin": "round",
        "aria-hidden": "true"
      }});
      s.appendChild(svgEl("path", {{ d: ICONS[name] || ICONS.issue }}));
      return s;
    }};

    const el = (tag, cls, text) => {{
      const node = document.createElement(tag);
      if (cls) node.className = cls;
      if (text !== undefined) node.textContent = String(text);
      return node;
    }};

    const toneCls = (t) => "pill tone-" + (t || "muted");
    const prioTone = (p) => ({{ p0: "error", p1: "warning", p2: "primary", p3: "muted" }}[(p || "p2").toLowerCase()] || "muted");
    const prioLabel = (p) => ({{ p0: "最優先", p1: "高", p2: "中", p3: "低" }}[(p || "p2").toLowerCase()] || "中");
    const friendlyBadge = (b) => ({{
      "agent-blocked": "再試行待ち",
      "agent-ready": "作業待ち",
      "agent-in-progress": "作業中",
      "agent-pr-open": "検証中",
      "agent-done": "完了",
      "owner-confirmed": "確認済み",
      "AUTO-MERGE-DEVELOP": "自動統合候補",
      "UPDATE-MAJOR": "メジャー更新",
      "Merged": "完了"
    }}[b] || b || "");

    const makeIdLink = (item, useCommentAnchor = false) => {{
      const txt = item.repo_id + " " + item.id;
      if (!isSafeExternalUrl(item.url)) return el("span", "muted", txt);
      const b = el("button", "id-link", txt);
      b.type = "button";
      b.title = "開く";
      b.addEventListener("click", (ev) => {{
        ev.stopPropagation();
        openExternal(useCommentAnchor && !IS_MCP_APP ? item.url + "#issuecomment-new" : item.url);
      }});
      return b;
    }};

    const collectLinkedNumbers = (item) => {{
      const nums = new Set();
      (Array.isArray(item && item.linked_issues) ? item.linked_issues : []).forEach((n) => {{
        if (Number.isInteger(n) && n > 0) nums.add(n);
      }});
      (Array.isArray(item && item.linked_prs) ? item.linked_prs : []).forEach((n) => {{
        if (Number.isInteger(n) && n > 0) nums.add(n);
      }});
      return Array.from(nums).slice(0, 5);
    }};

    const collectConfirmLinkedTargets = (item) => {{
      const list = Array.isArray(item && item.linked_cards) ? item.linked_cards : [];
      return list
        .filter((lc) => lc && lc.on_board && (lc.kind === "pr" || lc.kind === "issue") && Number.isInteger(lc.number) && lc.number > 0)
        .filter((lc) => !(lc.badge && String(lc.badge).includes("本番")))
        .filter((lc) => lc.column === "done")
        .slice(0, 5)
        .map((lc) => ({{ kind: lc.kind, number: lc.number }}));
    }};

    const collectLinkedCardKeys = (item) => {{
      const list = Array.isArray(item && item.linked_cards) ? item.linked_cards : [];
      return list
        .filter((lc) => lc && lc.on_board && lc.id)
        .map((lc) => item.repo_id + ":" + lc.id);
    }};

    let pinnedHighlightKeys = [];

    const highlightLinkedCards = (keys, active) => {{
      const targetSet = new Set(Array.isArray(keys) ? keys : []);
      document.querySelectorAll(".g-card-btn[data-card-key]").forEach((node) => {{
        const match = active && targetSet.has(node.dataset.cardKey);
        node.classList.toggle("card-linked-highlight", match);
      }});
    }};

    const restorePinnedHighlights = () => {{
      highlightLinkedCards(pinnedHighlightKeys, pinnedHighlightKeys.length > 0);
    }};

    const buildLinkedPills = (item) => {{
      const list = Array.isArray(item && item.linked_cards) ? item.linked_cards : [];
      if (list.length === 0) return [];
      const pills = [];
      const first = list[0];
      const badgeTone = first.column === "done" ? "success" : (first.column === "confirmed" ? "indigo" : (first.column === "building" ? "primary" : "muted"));
      const pill = el("span", "link-pill");
      pill.style.borderColor = toneColor(badgeTone);
      pill.style.color = toneColor(badgeTone);
      pill.appendChild(iconSvg(first.kind === "pr" ? "pr" : "issue", 11));
      const label = (first.kind === "pr" ? "PR " + first.id : first.id) + (list.length > 1 ? " +" + (list.length - 1) : "");
      pill.appendChild(el("span", "", label));
      pill.title = list.map((x) => (x.kind === "pr" ? "PR " + x.id : x.id) + (x.title ? " " + x.title : "")).join(" / ");
      pills.push(pill);
      return pills;
    }};

    const buildLinkedBox = (item, drawerTargetId) => {{
      const list = Array.isArray(item && item.linked_cards) ? item.linked_cards : [];
      if (list.length === 0) return null;
      const box = el("div", "linked-box");
      const head = el("div", "thread-head");
      const title = el("span", "row-left");
      title.appendChild(iconSvg(item.kind === "pr" ? "issue" : "pr", 13));
      title.appendChild(el("span", "", "連動する PR / Issue"));
      head.appendChild(title);
      box.appendChild(head);

      list.forEach((lc) => {{
        const row = el("div", "linked-row");
        const left = el("div", "row-left");
        const colTone = lc.column === "done" ? "success" : (lc.column === "confirmed" ? "indigo" : (lc.column === "building" ? "primary" : "slate"));
        left.appendChild(iconSvg(lc.kind === "pr" ? "pr" : "issue", 13));
        left.appendChild(el("span", "pill tone-" + colTone, lc.kind === "pr" ? "PR " + lc.id : lc.id));
        if (lc.badge) left.appendChild(el("span", "pill tone-" + colTone, friendlyBadge(lc.badge)));
        if (lc.title) left.appendChild(el("span", "muted", lc.title));
        row.appendChild(left);

        const actions = el("div", "row-left");
        const matched = lc.on_board
          ? (state.cards || []).find((c) => c.repo_id === item.repo_id && c.kind === lc.kind && c.number === lc.number)
          : null;
        if (matched) {{
          const jumpBtn = el("button", "btn", "開く");
          jumpBtn.type = "button";
          jumpBtn.addEventListener("click", (ev) => {{
            ev.stopPropagation();
            playSound("open");
            if (!drawerTargetId && activeTab === "map") {{
              activeTab = "kanban";
              renderTabs();
            }}
            const targetDrawerId = drawerTargetId || (activeTab === "mobile" ? "mobile-drawer" : "detail-drawer");
            openDrawer(matched, targetDrawerId);
            const drawerNode = document.getElementById(targetDrawerId);
            if (drawerNode && drawerNode.scrollIntoView) {{
              drawerNode.scrollIntoView({{ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "nearest" }});
            }}
          }});
          actions.appendChild(jumpBtn);
        }}
        if (isSafeExternalUrl(lc.url)) {{
          const extBtn = el("button", "btn", "GitHub");
          extBtn.type = "button";
          extBtn.addEventListener("click", (ev) => {{
            ev.stopPropagation();
            openExternal(lc.url);
          }});
          actions.appendChild(extBtn);
        }}
        row.appendChild(actions);
        box.appendChild(row);
      }});
      return box;
    }};

    const buildPriorityPicker = (item) => {{
      const bar = el("div", "row-left");
      bar.style.marginTop = "6px";
      bar.appendChild(el("span", "muted", "優先度"));
      const cur = (item.item_priority || "p2").toLowerCase();
      const status = el("span", "muted", "");
      ["p0", "p1", "p2", "p3"].forEach((code) => {{
        const b = el("button", "chip" + (cur === code ? " active" : ""), prioLabel(code));
        b.type = "button";
        if (cur === code) {{
          b.style.borderColor = toneColor(prioTone(code));
          b.style.color = toneColor(prioTone(code));
          b.style.fontWeight = "800";
        }}
        b.addEventListener("click", async () => {{
          if (IS_MCP_APP) {{
            b.disabled = true;
            status.textContent = "更新中...";
            try {{
              const linkedNums = collectLinkedNumbers(item);
              const res = await rpcRequest("tools/call", {{
                name: "set_item_priority",
                arguments: {{ repo_id: item.repo_id, number: item.number, priority: code, linked_numbers: linkedNums }}
              }});
              if (res && res.isError) {{ status.textContent = extractErrorText(res, "変更失敗"); return; }}
              if (res && res.structuredContent && res.structuredContent.mise) {{
                state = res.structuredContent.mise;
                playSound("success");
                celebrateBurst(b);
                const syncedCnt = (res.structuredContent.synced_numbers || []).length;
                showToast(syncedCnt > 0 ? ("優先度を「" + prioLabel(code) + "」へ変更（連動 " + syncedCnt + " 件同期）") : ("優先度を「" + prioLabel(code) + "」へ変更"), "success");
                renderAll();
              }}
            }} catch (_) {{ status.textContent = "変更失敗"; }}
            finally {{ b.disabled = false; }}
          }} else {{
            copyPromptForChat(item.repo + " #" + item.number + " の優先度を " + prioLabel(code) + "（priority:" + code + "）へ変更して", status, b);
          }}
        }});
        bar.appendChild(b);
      }});
      bar.appendChild(status);
      return bar;
    }};
    const toneColor = (t) => ({{
      primary: "var(--primary)", indigo: "var(--indigo)", success: "var(--success)",
      warning: "var(--warning)", error: "var(--error)", teal: "var(--teal)",
      violet: "var(--violet)", slate: "var(--slate)", muted: "var(--muted)"
    }}[t] || "var(--primary)");

    const VALID_CARD_TONES = ["error", "warning", "primary", "teal", "violet", "indigo", "success", "slate"];

    const LABEL_STYLE_RULES = [
      {{ match: (ls, it) => (it.badge || "").includes("本番") || (it.badge || "").includes("fork"), tone: "warning", tag: "本番・保護" }},
      {{ match: (ls) => ls.some((l) => l === "security" || l.includes("cve") || l.includes("vuln")), tone: "error", tag: "セキュリティ" }},
      {{ match: (ls) => ls.some((l) => l === "bug" || l === "fix" || l === "hotfix" || l.startsWith("type:bug")), tone: "error", tag: "バグ" }},
      {{ match: (ls, it) => (it.item_priority || "").toLowerCase() === "p0" || ls.includes("priority:p0") || ls.includes("urgent") || ls.includes("critical"), tone: "error", tag: "" }},
      {{ match: (ls, it) => Boolean(it.is_dependabot) || ls.some((l) => l === "dependencies" || l === "dependabot" || l.startsWith("deps")), tone: "teal", tag: "依存" }},
      {{ match: (ls) => ls.some((l) => l === "enhancement" || l === "feature" || l === "feat" || l === "agent-proposal" || l.startsWith("type:feat")), tone: "violet", tag: "機能・改善" }},
      {{ match: (ls) => ls.some((l) => l === "documentation" || l === "docs" || l === "chore" || l === "refactor" || l === "ci" || l === "test" || l === "tests"), tone: "slate", tag: "整備・文書" }},
      {{ match: (ls, it) => it.column === "confirmed" || ls.includes("owner-confirmed"), tone: "indigo", tag: "" }},
      {{ match: (ls, it) => it.column === "done" || ls.includes("agent-done"), tone: "success", tag: "" }},
      {{ match: (ls, it) => it.column === "building" || ls.includes("agent-in-progress") || ls.includes("agent-pr-open"), tone: "primary", tag: "" }},
      {{ match: (ls, it) => it.column === "queued" || ls.includes("agent-ready"), tone: "slate", tag: "" }}
    ];

    const resolveCardStyle = (item) => {{
      const labels = Array.isArray(item && item.labels) ? item.labels.map((l) => String(l).toLowerCase()) : [];
      for (const rule of LABEL_STYLE_RULES) {{
        if (rule.match(labels, item || {{}})) {{
          return {{ tone: rule.tone, tag: rule.tag }};
        }}
      }}
      const rawFallback = item && item.badge_tone;
      const fallback = VALID_CARD_TONES.includes(rawFallback) ? rawFallback : "slate";
      return {{ tone: fallback, tag: "" }};
    }};

    const applyCardTone = (node, tone) => {{
      const safe = VALID_CARD_TONES.includes(tone) ? tone : "slate";
      node.classList.add("card-tone-" + safe);
      node.dataset.cardTone = safe;
    }};

    const CARD_COLOR_LEGEND = [
      ["error", "バグ・最優先"],
      ["warning", "本番承認"],
      ["teal", "依存"],
      ["violet", "機能・改善"],
      ["primary", "作業中"],
      ["success", "完了"],
      ["indigo", "確認済み"],
      ["slate", "待機・整備"]
    ];

    // Theme management (Light / Dark)
    const getInitialTheme = () => {{
      try {{
        const saved = window.localStorage.getItem("factory-theme");
        if (saved === "light" || saved === "dark") return saved;
      }} catch (_) {{}}
      if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) return "light";
      return "dark";
    }};

    let currentTheme = getInitialTheme();
    const applyTheme = (theme) => {{
      currentTheme = theme === "light" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", currentTheme);
      try {{ window.localStorage.setItem("factory-theme", currentTheme); }} catch (_) {{}}
      const btn = document.getElementById("btn-theme");
      if (btn) {{
        btn.innerHTML = "";
        btn.appendChild(iconSvg(currentTheme === "dark" ? "sun" : "moon", 15));
        btn.title = currentTheme === "dark" ? "ライトモードへ切替" : "ダークモードへ切替";
      }}
    }};

    const playSound = (kind) => {{
      if (!soundEnabled || prefersReducedMotion()) return;
      try {{
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return;
        if (!audioCtx) audioCtx = new Ctx();
        if (audioCtx.state === "suspended") audioCtx.resume();
        const now = audioCtx.currentTime;
        const seq = kind === "success" ? [523.25, 659.25, 783.99, 1046.5]
          : kind === "alert" ? [440, 587.33]
          : kind === "open" ? [392, 523.25]
          : [520];
        seq.forEach((freq, idx) => {{
          const osc = audioCtx.createOscillator();
          const gain = audioCtx.createGain();
          osc.type = kind === "success" ? "triangle" : "sine";
          osc.frequency.setValueAtTime(freq, now + idx * 0.055);
          gain.gain.setValueAtTime(0.001, now + idx * 0.055);
          gain.gain.exponentialRampToValueAtTime(0.07, now + idx * 0.055 + 0.015);
          gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.055 + 0.16);
          osc.connect(gain); gain.connect(audioCtx.destination);
          osc.start(now + idx * 0.055); osc.stop(now + idx * 0.055 + 0.18);
        }});
      }} catch (_) {{}}
    }};

    const celebrateBurst = (anchor) => {{
      if (prefersReducedMotion() || !anchor || !anchor.getBoundingClientRect) return;
      const r = anchor.getBoundingClientRect();
      const ring = document.createElement("div");
      ring.className = "burst-ring";
      ring.style.left = (r.left + r.width / 2) + "px";
      ring.style.top = (r.top + r.height / 2) + "px";
      document.body.appendChild(ring);
      setTimeout(() => ring.remove(), 550);
    }};

    const isSafeExternalUrl = (raw) => {{
      if (typeof raw !== "string") return false;
      try {{
        const parsed = new URL(raw);
        return parsed.protocol === "https:" || parsed.protocol === "http:";
      }} catch (_) {{ return false; }}
    }};

    const openExternal = (url) => {{
      if (!isSafeExternalUrl(url)) return;
      playSound("open");
      if (IS_MCP_APP) {{
        window.parent.postMessage({{ jsonrpc: "2.0", id: Date.now(), method: "ui/open-link", params: {{ url }} }}, "*");
      }} else {{
        window.open(url, "_blank", "noopener,noreferrer");
      }}
    }};

    const applyCssVars = (vars) => {{
      if (!vars || typeof vars !== "object") return;
      const root = document.documentElement;
      Object.entries(vars).forEach(([k, v]) => {{
        if (typeof k === "string" && k.startsWith("--") && typeof v === "string") {{
          root.style.setProperty(k, v);
        }}
      }});
    }};

    const extractErrorText = (res, fallback) => {{
      const first = res && Array.isArray(res.content) && res.content[0];
      return (first && typeof first.text === "string" && first.text) ? first.text : fallback;
    }};

    const showToast = (msg, tone = "success") => {{
      const host = document.getElementById("toast-host");
      if (!host || !msg) return;
      const t = el("div", "toast toast-" + tone, msg);
      host.appendChild(t);
      requestAnimationFrame(() => t.classList.add("show"));
      setTimeout(() => {{
        t.classList.remove("show");
        setTimeout(() => t.remove(), 220);
      }}, 2400);
    }};

    const formatJst = (iso, withDate = false) => {{
      if (!iso || typeof iso !== "string") return "";
      const dt = new Date(iso);
      if (Number.isNaN(dt.getTime())) return iso.slice(11, 16) + " JST";
      try {{
        const parts = new Intl.DateTimeFormat("ja-JP", {{
          timeZone: "Asia/Tokyo",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false
        }}).formatToParts(dt);
        const get = (type) => (parts.find((p) => p.type === type) || {{ value: "00" }}).value;
        return (withDate ? (get("month") + "/" + get("day") + " ") : "") + get("hour") + ":" + get("minute") + " JST";
      }} catch (_) {{
        const jst = new Date(dt.getTime() + 9 * 60 * 60 * 1000);
        const pad = (n) => String(n).padStart(2, "0");
        return (withDate ? (pad(jst.getUTCMonth() + 1) + "/" + pad(jst.getUTCDate()) + " ") : "") + pad(jst.getUTCHours()) + ":" + pad(jst.getUTCMinutes()) + " JST";
      }}
    }};

    const copyPromptForChat = (text, statusEl, anchor) => {{
      const done = () => {{
        playSound("success");
        celebrateBurst(anchor);
        showToast("コピーしました", "success");
        if (statusEl) statusEl.textContent = "コピー済み（チャットへ貼付）";
      }};
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(text).then(done).catch(() => {{
          if (statusEl) statusEl.textContent = text;
        }});
      }} else if (statusEl) {{
        statusEl.textContent = text;
      }}
    }};

    const makeAttemptDots = (attempts, maxAttempts = 2) => {{
      const wrap = el("span", "attempt-dots");
      wrap.title = "試行 " + (attempts || 0) + " / " + maxAttempts;
      for (let i = 0; i < maxAttempts; i++) {{
        const cls = i < (attempts || 0)
          ? ((attempts || 0) >= maxAttempts ? "dot max" : "dot used")
          : "dot";
        wrap.appendChild(el("span", cls));
      }}
      return wrap;
    }};

    const toggleQuickPanel = (id) => {{
      ["panel-project", "panel-usage", "panel-gc"].forEach((pid) => {{
        const p = document.getElementById(pid);
        if (!p) return;
        if (pid === id) p.classList.toggle("hidden");
        else p.classList.add("hidden");
      }});
    }};

    const renderHeaderWidgets = () => {{
      // Brand & Static Header Icons
      const bi = document.getElementById("brand-icon");
      if (bi && !bi.hasChildNodes()) bi.appendChild(iconSvg("factory", 15));

      const rBtn = document.getElementById("btn-usage-reload");
      if (rBtn && !rBtn.hasChildNodes()) rBtn.appendChild(iconSvg("refresh", 14));

      const pBtn = document.getElementById("btn-toggle-project");
      if (pBtn && !pBtn.hasChildNodes()) {{
        pBtn.appendChild(iconSvg("plus", 14));
        pBtn.appendChild(el("span", "", "リポ追加"));
      }}

      const pt = document.getElementById("proj-panel-title");
      if (pt && !pt.hasChildNodes()) {{
        pt.appendChild(iconSvg("repo", 15));
        pt.appendChild(el("span", "", "リポジトリ接続・追加"));
      }}

      const rf = document.getElementById("btn-refresh");
      if (rf && !rf.hasChildNodes()) rf.appendChild(iconSvg("refresh", 14));

      const sb = document.getElementById("btn-sound");
      if (sb) {{
        sb.innerHTML = "";
        sb.appendChild(iconSvg(soundEnabled ? "soundOn" : "soundOff", 15));
      }}

      // Antigravity-only Quota Header Chip
      const usage = state.model_usage || {{ provider: "Antigravity", windows: [] }};
      const uChip = document.getElementById("hdr-usage-chip");
      if (uChip) {{
        uChip.innerHTML = "";
        const bIcon = el("span", "");
        bIcon.style.color = "var(--primary)";
        bIcon.style.display = "inline-flex";
        bIcon.appendChild(iconSvg("bolt", 13));
        uChip.appendChild(bIcon);

        const wins = usage.windows || [];
        if (wins.length > 0) {{
          const lowest = wins.reduce((a, b) => ((a.remaining_percent ?? 100) <= (b.remaining_percent ?? 100) ? a : b));
          const rem = lowest.remaining_percent ?? (100 - (lowest.used_percent || 0));
          uChip.appendChild(el("span", "", "AGY " + rem + "%"));
          const bar = el("span", "mini-bar");
          const fill = el("span", "mini-fill");
          fill.style.width = Math.max(4, Math.min(100, rem)) + "%";
          fill.style.background = toneColor(lowest.tone || "success");
          bar.appendChild(fill);
          uChip.appendChild(bar);
        }} else {{
          const label = usage.status === "needs_login" ? "AGY 未ログイン" : "AGY 残量";
          uChip.appendChild(el("span", "", label));
        }}
      }}

      // Lifecycle GC Header Chip
      const lc = state.lifecycle || {{}};
      const gChip = document.getElementById("hdr-gc-chip");
      if (gChip) {{
        gChip.innerHTML = "";
        const aIcon = el("span", "");
        aIcon.style.color = "var(--indigo)";
        aIcon.style.display = "inline-flex";
        aIcon.appendChild(iconSvg("archive", 13));
        gChip.appendChild(aIcon);
        const pending = (lc.archived || []).length + (lc.deleted || []).length;
        const txt = lc.available
          ? ("稼働 " + (lc.active_running || 0) + (pending > 0 ? " · 整理 " + pending : ""))
          : "整理";
        gChip.appendChild(el("span", "", txt));
      }}

      renderUsagePanel();
      renderGcPanel();
    }};

    const renderUsagePanel = () => {{
      const panel = document.getElementById("panel-usage");
      if (!panel) return;
      panel.innerHTML = "";
      const u = state.model_usage || {{ provider: "Antigravity", windows: [] }};
      const head = el("div", "row");
      const title = el("span", "section-title");
      title.appendChild(iconSvg("bolt", 15));
      title.appendChild(el("span", "", "Antigravity モデル残量（" + (u.plan || "Ultra") + "）"));
      head.appendChild(title);

      const right = el("div", "row-left");
      if (u.credits !== null && u.credits !== undefined) {{
        right.appendChild(el("span", "pill tone-primary", "Credits " + u.credits));
      }}
      right.appendChild(el("code", "", u.command || "agy usage --json"));
      const close = el("button", "btn icon-only", "✕");
      close.type = "button";
      close.addEventListener("click", () => panel.classList.add("hidden"));
      right.appendChild(close);
      head.appendChild(right);
      panel.appendChild(head);

      const wins = u.windows || [];
      if (wins.length === 0) {{
        const note = el("div", "muted", u.note || "端末で agy login を1回実行後、更新ボタンで取得できます");
        note.style.marginTop = "8px";
        panel.appendChild(note);
        return;
      }}
      const grid = el("div", "usage-list");
      wins.forEach((w) => {{
        const box = el("div", "g-card");
        box.style.setProperty("--accent-bar", toneColor(w.tone));
        const top = el("div", "row");
        top.appendChild(el("span", "item-title", w.label));
        top.appendChild(el("span", toneCls(w.tone), "残 " + w.remaining_percent + "%"));
        box.appendChild(top);
        const bg = el("div", "usage-bar-bg");
        const fill = el("div", "usage-bar-fill");
        fill.style.width = Math.max(3, Math.min(100, w.remaining_percent)) + "%";
        fill.style.background = toneColor(w.tone);
        bg.appendChild(fill);
        box.appendChild(bg);
        if (w.resets_at) {{
          const r = el("div", "muted", "リセット " + w.resets_at);
          r.style.marginTop = "4px";
          box.appendChild(r);
        }}
        grid.appendChild(box);
      }});
      panel.appendChild(grid);
    }};

    const renderGcPanel = () => {{
      const panel = document.getElementById("panel-gc");
      if (!panel) return;
      panel.innerHTML = "";
      const lc = state.lifecycle || {{}};
      const head = el("div", "row");
      const title = el("span", "section-title");
      title.appendChild(iconSvg("archive", 15));
      title.appendChild(el("span", "", "エージェント自動整理（ライフサイクル GC）"));
      head.appendChild(title);

      const right = el("div", "row-left");
      const gcStatus = el("span", "muted", "");
      right.appendChild(gcStatus);

      const runBtn = el("button", "btn primary", "不要エージェントを整理");
      runBtn.type = "button";
      runBtn.addEventListener("click", async () => {{
        if (IS_MCP_APP) {{
          runBtn.disabled = true;
          gcStatus.textContent = "整理中...";
          try {{
            const res = await rpcRequest("tools/call", {{ name: "run_lifecycle_gc", arguments: {{ apply: true, allow_delete: true }} }});
            if (res && res.isError) {{
              gcStatus.textContent = extractErrorText(res, "整理失敗");
              return;
            }}
            if (res && res.structuredContent && res.structuredContent.mise) {{
              state = res.structuredContent.mise;
              playSound("success");
              celebrateBurst(runBtn);
              renderAll();
            }}
          }} catch (_) {{
            gcStatus.textContent = "整理失敗";
          }} finally {{
            runBtn.disabled = false;
          }}
        }} else {{
          copyPromptForChat("Software Factory の lifecycle_gc.py（--apply --allow-delete）を実行して不要なエージェントを整理して", gcStatus, runBtn);
        }}
      }});
      right.appendChild(runBtn);

      const close = el("button", "btn icon-only", "✕");
      close.type = "button";
      close.addEventListener("click", () => panel.classList.add("hidden"));
      right.appendChild(close);
      head.appendChild(right);
      panel.appendChild(head);

      const stats = el("div", "meta-row");
      stats.style.marginTop = "8px";
      stats.appendChild(el("span", "pill tone-primary", "稼働中 " + (lc.active_running || 0)));
      stats.appendChild(el("span", "pill tone-indigo", "保護中 " + (lc.protected || 0)));
      stats.appendChild(el("span", "pill tone-warning", "アーカイブ対象 " + (lc.archived || []).length));
      stats.appendChild(el("span", "pill tone-error", "削除対象(7日超) " + (lc.deleted || []).length));
      stats.appendChild(el("span", "pill tone-success", "置き去り再投入 " + (lc.recovered || []).length));
      stats.appendChild(el("span", "muted", "ルール: 15分超の置き去りは自動で待機へ再投入 / 統合済は即アーカイブ / 7日超アーカイブを削除"));
      panel.appendChild(stats);
    }};

    const buildReplyControls = (item) => {{
      const wrap = el("div", "reply-box");
      const input = el("textarea", "input reply-input");
      input.rows = 2;
      input.placeholder = "返信または指示を入力（Cmd/Ctrl + Enter で送信）";

      const presetRow = el("div", "chip-row");
      REPLY_PRESETS.forEach(([label, text]) => {{
        const chip = el("button", "chip", label);
        chip.type = "button";
        chip.addEventListener("click", () => {{
          input.value = text;
          playSound("click");
          input.focus();
        }});
        presetRow.appendChild(chip);
      }});
      wrap.appendChild(presetRow);
      wrap.appendChild(input);

      const status = el("div", "muted");
      status.style.width = "100%";

      if (IS_MCP_APP) {{
        const sendBtn = el("button", "btn", "");
        sendBtn.type = "button";
        sendBtn.appendChild(iconSvg("send", 13));
        sendBtn.appendChild(el("span", "", "返信"));
        sendBtn.addEventListener("click", async () => {{
          const body = input.value.trim();
          if (!body) {{ status.textContent = "本文を入力してください"; return; }}
          sendBtn.disabled = true;
          status.textContent = "投稿中...";
          try {{
            const res = await rpcRequest("tools/call", {{
              name: "post_comment",
              arguments: {{ repo_id: item.repo_id, number: item.number, body, unblock: false }}
            }});
            if (res && res.isError) {{ status.textContent = extractErrorText(res, "投稿失敗"); return; }}
            if (res && res.structuredContent && res.structuredContent.mise) {{
              state = res.structuredContent.mise;
              input.value = "";
              playSound("success");
              celebrateBurst(sendBtn);
              showToast("返信を投稿しました", "success");
              renderAll();
            }}
          }} catch (_) {{ status.textContent = "投稿失敗"; }}
          finally {{ sendBtn.disabled = false; }}
        }});
        input.addEventListener("keydown", (ev) => {{
          if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {{
            ev.preventDefault();
            sendBtn.click();
          }}
        }});
        wrap.appendChild(sendBtn);

        const isProdGate = item.badge && item.badge.indexOf("本番") !== -1;
        if (item.column === "done" && !isProdGate) {{
          const confirmBtn = el("button", "btn success", "");
          confirmBtn.type = "button";
          confirmBtn.appendChild(iconSvg("check", 13));
          confirmBtn.appendChild(el("span", "", "確認済みにする"));
          confirmBtn.addEventListener("click", async () => {{
            confirmBtn.disabled = true;
            status.textContent = "確認済みへ移動中...";
            try {{
              const linkedTargets = collectConfirmLinkedTargets(item);
              const res = await rpcRequest("tools/call", {{
                name: "update_item_label",
                arguments: {{ repo_id: item.repo_id, kind: item.kind, number: item.number, action: "confirm", linked_targets: linkedTargets }}
              }});
              if (res && res.isError) {{ status.textContent = extractErrorText(res, "更新失敗"); return; }}
              if (res && res.structuredContent && res.structuredContent.mise) {{
                state = res.structuredContent.mise;
                playSound("success");
                celebrateBurst(confirmBtn);
                const syncedCnt = (res.structuredContent.synced_targets || []).length;
                const msg = syncedCnt > 0
                  ? ("確認済みへ移動し連動 " + syncedCnt + " 件も同期しました")
                  : (item.kind === "issue" ? "確認済みにして Issue をクローズしました" : "確認済みへ移動しました");
                showToast(msg, "success");
                renderAll();
              }}
            }} catch (_) {{ status.textContent = "更新失敗"; }}
            finally {{ confirmBtn.disabled = false; }}
          }});
          wrap.appendChild(confirmBtn);
        }}

        if (item.kind === "issue" && item.column === "confirmed") {{
          const reopenBtn = el("button", "btn", "");
          reopenBtn.type = "button";
          reopenBtn.appendChild(iconSvg("refresh", 13));
          reopenBtn.appendChild(el("span", "", "再開して作業待ちへ"));
          reopenBtn.addEventListener("click", async () => {{
            reopenBtn.disabled = true;
            status.textContent = "Issue を再開中...";
            try {{
              const res = await rpcRequest("tools/call", {{
                name: "update_item_label",
                arguments: {{ repo_id: item.repo_id, kind: "issue", number: item.number, action: "reopen" }}
              }});
              if (res && res.isError) {{ status.textContent = extractErrorText(res, "再開失敗"); return; }}
              if (res && res.structuredContent && res.structuredContent.mise) {{
                state = res.structuredContent.mise;
                playSound("success");
                celebrateBurst(reopenBtn);
                showToast("Issue を再開して作業待ちへ戻しました", "success");
                renderAll();
              }}
            }} catch (_) {{ status.textContent = "再開失敗"; }}
            finally {{ reopenBtn.disabled = false; }}
          }});
          wrap.appendChild(reopenBtn);
        }}

        if (item.kind === "issue" && !item.is_closed && (item.column === "queued" || item.column === "building")) {{
          const closeBtn = el("button", "btn", "");
          closeBtn.type = "button";
          closeBtn.appendChild(iconSvg("archive", 13));
          closeBtn.appendChild(el("span", "", "Issueをクローズ"));
          closeBtn.addEventListener("click", async () => {{
            closeBtn.disabled = true;
            status.textContent = "Issue をクローズ中...";
            try {{
              const res = await rpcRequest("tools/call", {{
                name: "update_item_label",
                arguments: {{ repo_id: item.repo_id, kind: "issue", number: item.number, action: "close" }}
              }});
              if (res && res.isError) {{ status.textContent = extractErrorText(res, "クローズ失敗"); return; }}
              if (res && res.structuredContent && res.structuredContent.mise) {{
                state = res.structuredContent.mise;
                playSound("success");
                celebrateBurst(closeBtn);
                showToast("Issue をクローズして確認済みへ移動しました", "success");
                renderAll();
              }}
            }} catch (_) {{ status.textContent = "クローズ失敗"; }}
            finally {{ closeBtn.disabled = false; }}
          }});
          wrap.appendChild(closeBtn);
        }}

        if (!isProdGate) {{
          const isDecisionProposal = item.kind === "issue"
            && item.column === "queued"
            && Array.isArray(item.labels)
            && item.labels.includes("agent-proposal")
            && !item.labels.includes("agent-ready")
            && !item.labels.includes("agent-blocked");
          const handBtn = el("button", "btn primary", "");
          handBtn.type = "button";
          handBtn.appendChild(iconSvg("bolt", 13));
          handBtn.appendChild(el("span", "", isDecisionProposal ? "方針を返信" : "追加修正を依頼"));
          handBtn.addEventListener("click", async () => {{
            const body = input.value.trim();
            if (!body) {{ status.textContent = isDecisionProposal ? "決定した方針を入力してください" : "修正内容を入力してください"; input.focus(); return; }}
            handBtn.disabled = true;
            status.textContent = isDecisionProposal ? "方針を送信して作業待ちへ投入中..." : "作業待ちへ戻しています...";
            try {{
              const res = await rpcRequest("tools/call", {{
                name: "post_comment",
                arguments: {{ repo_id: item.repo_id, kind: item.kind, number: item.number, body, unblock: true, is_merged: Boolean(item.is_merged) }}
              }});
              if (res && res.isError) {{ status.textContent = extractErrorText(res, "依頼失敗"); return; }}
              if (res && res.structuredContent && res.structuredContent.mise) {{
                state = res.structuredContent.mise;
                input.value = "";
                playSound("success");
                celebrateBurst(handBtn);
                showToast(isDecisionProposal ? "方針を返信して実行キューへ投入しました" : "追加修正を作業待ちへ投入しました", "success");
                renderAll();
              }}
            }} catch (_) {{ status.textContent = "依頼失敗"; }}
            finally {{ handBtn.disabled = false; }}
          }});
          wrap.appendChild(handBtn);
        }} else {{
          wrap.appendChild(el("span", "pill tone-warning", "本番はGitHub承認"));
        }}

        if (hostCanMessage) {{
          const chatBtn = el("button", "btn", "チャット送信");
          chatBtn.type = "button";
          chatBtn.addEventListener("click", async () => {{
            const body = input.value.trim() || "状況を確認して進めて";
            const msgText = item.repo + " #" + item.number + " について対応して: " + body;
            try {{
              const res = await rpcRequest("ui/message", {{ role: "user", content: [{{ type: "text", text: msgText }}] }});
              if (res && res.isError) {{
                status.textContent = extractErrorText(res, "会話送信に未対応の画面です");
                return;
              }}
              playSound("success");
              celebrateBurst(chatBtn);
              status.textContent = "会話へ送信しました";
            }} catch (_) {{
              status.textContent = "会話送信に未対応の画面です";
            }}
          }});
          wrap.appendChild(chatBtn);
        }}
      }} else {{
        const isProdGate = item.badge && item.badge.indexOf("本番") !== -1;
        if (item.column === "done" && !isProdGate) {{
          const confirmCopyBtn = el("button", "btn success", "");
          confirmCopyBtn.type = "button";
          confirmCopyBtn.appendChild(iconSvg("check", 13));
          confirmCopyBtn.appendChild(el("span", "", "確認済みにする"));
          confirmCopyBtn.addEventListener("click", () => {{
            copyPromptForChat(item.repo + " #" + item.number + " に owner-confirmed ラベルを付けて確認済みにして", status, confirmCopyBtn);
          }});
          wrap.appendChild(confirmCopyBtn);
        }}
        const copyBtn = el("button", "btn primary", "");
        copyBtn.type = "button";
        copyBtn.appendChild(iconSvg("send", 13));
        copyBtn.appendChild(el("span", "", "追加修正をコピー"));
        copyBtn.addEventListener("click", () => {{
          const body = input.value.trim() || "ここを修正して再実行してください。";
          const prompt = item.repo + " #" + item.number + " へ追加修正を依頼: " + body;
          copyPromptForChat(prompt, status, copyBtn);
        }});
        wrap.appendChild(copyBtn);
      }}

      wrap.appendChild(status);
      return wrap;
    }};

    const renderTopology = () => {{
      const host = document.getElementById("factory-topology");
      host.innerHTML = "";
      const bar = el("div", "row");
      bar.style.marginBottom = graphCollapsed ? "0" : "6px";
      const heading = el("span", "section-title");
      heading.appendChild(iconSvg("factory", 14));
      heading.appendChild(el("span", "", "パイプライン"));
      bar.appendChild(heading);

      const toggleBtn = el("button", "btn", graphCollapsed ? "グラフを表示" : "グラフを折りたたむ");
      toggleBtn.id = "btn-toggle-graph";
      toggleBtn.type = "button";
      toggleBtn.setAttribute("aria-expanded", String(!graphCollapsed));
      toggleBtn.addEventListener("click", () => {{
        graphCollapsed = !graphCollapsed;
        try {{ window.localStorage.setItem("factory-graph-collapsed", graphCollapsed ? "1" : "0"); }} catch (_) {{}}
        playSound("click");
        renderTopology();
      }});
      bar.appendChild(toggleBtn);
      host.appendChild(bar);
      if (graphCollapsed) return;

      const t = state.totals || {{}};
      const cs = getComputedStyle(document.documentElement);
      const cardBg = cs.getPropertyValue("--svg-card").trim() || "#161d2d";
      const gridColor = cs.getPropertyValue("--svg-grid").trim() || "rgba(148,163,184,0.1)";
      const borderCol = cs.getPropertyValue("--border").trim() || "#263147";
      const mutedCol = cs.getPropertyValue("--muted").trim() || "#93a1b8";
      const cPrimary = cs.getPropertyValue("--primary").trim() || "#38bdf8";
      const cIndigo = cs.getPropertyValue("--indigo").trim() || "#818cf8";
      const cSuccess = cs.getPropertyValue("--success").trim() || "#34d399";
      const cWarning = cs.getPropertyValue("--warning").trim() || "#fbbf24";

      const stages = [
        {{ id: "queued", label: "作業待ち", sub: "Queued", count: t.queued || 0, x: 224, color: mutedCol, icon: ICONS.queue }},
        {{ id: "building", label: "作業中", sub: "Building", count: t.building || 0, x: 394, color: cPrimary, icon: ICONS.code }},
        {{ id: "done", label: "完了", sub: "Done", count: t.done || 0, x: 564, color: cSuccess, icon: ICONS.check }},
        {{ id: "confirmed", label: "確認済み", sub: "Confirmed", count: t.confirmed || 0, x: 734, color: cIndigo, icon: ICONS.merge }}
      ];

      const svg = svgEl("svg", {{
        viewBox: "0 0 880 156",
        style: "width:100%; min-width:650px; height:auto; display:block;",
        role: "img",
        "aria-label": "Swarm 稼働パイプライン"
      }});

      const defs = svgEl("defs");
      const pat = svgEl("pattern", {{ id: "dot-grid", width: 20, height: 20, patternUnits: "userSpaceOnUse" }});
      pat.appendChild(svgEl("circle", {{ cx: 2, cy: 2, r: 1.1, fill: gridColor }}));
      defs.appendChild(pat);
      svg.appendChild(defs);
      svg.appendChild(svgEl("rect", {{ x: 0, y: 0, width: 880, height: 156, rx: 10, fill: "url(#dot-grid)" }}));

      const hubX = 68, hubY = 78;
      const nodesX = [hubX, ...stages.map((s) => s.x)];
      for (let i = 0; i < nodesX.length - 1; i++) {{
        const x1 = nodesX[i] + (i === 0 ? 48 : 54);
        const x2 = nodesX[i + 1] - 54;
        const mid = (x1 + x2) / 2;
        const cy = i % 2 === 0 ? hubY - 22 : hubY + 22;
        const d = "M " + x1 + " " + hubY + " Q " + mid + " " + cy + " " + x2 + " " + hubY;
        const stage = stages[i];
        const active = stage.count > 0 || i === 0;
        svg.appendChild(svgEl("path", {{
          d, fill: "none", stroke: active ? stage.color : borderCol,
          "stroke-width": active ? 8 : 3, "stroke-linecap": "round", opacity: active ? 0.14 : 0.35
        }}));
        svg.appendChild(svgEl("path", {{
          d, fill: "none", stroke: active ? stage.color : borderCol,
          "stroke-width": active ? 2.6 : 1.5, "stroke-linecap": "round",
          class: active ? "pipe-flow" : "pipe-idle"
        }}));
        if (active && !prefersReducedMotion()) {{
          [0, 0.8].forEach((delaySec) => {{
            const bead = svgEl("circle", {{ r: 3.8, fill: stage.color }});
            bead.appendChild(svgEl("animateMotion", {{
              dur: (1.55 + i * 0.18) + "s", begin: delaySec + "s", repeatCount: "indefinite", path: d
            }}));
            svg.appendChild(bead);
          }});
        }}
      }}

      // Hub Station (Ultra Cloud)
      svg.appendChild(svgEl("rect", {{ x: hubX - 48, y: hubY - 46, width: 96, height: 92, rx: 14, fill: "none", stroke: cPrimary, "stroke-width": 2, class: "pulse-halo" }}));
      svg.appendChild(svgEl("rect", {{ x: hubX - 46, y: hubY - 44, width: 92, height: 88, rx: 13, fill: cardBg, stroke: cPrimary, "stroke-width": 2 }}));
      const boltWrap = svgEl("g", {{ transform: "translate(" + (hubX - 11) + "," + (hubY - 28) + ") scale(0.92)" }});
      boltWrap.appendChild(svgEl("path", {{ d: ICONS.bolt, fill: cPrimary, "fill-opacity": 0.2, stroke: cPrimary, "stroke-width": 2, "stroke-linejoin": "round" }}));
      svg.appendChild(boltWrap);
      const ht = svgEl("text", {{ x: hubX, y: hubY + 18, "text-anchor": "middle", "font-size": 12, "font-weight": 800, fill: "currentColor" }});
      ht.textContent = "Ultra";
      svg.appendChild(ht);

      // 4 Stage Station Cards
      stages.forEach((s) => {{
        const g = svgEl("g", {{ class: "node-hit" }});
        const isActive = s.count > 0;
        if (isActive) {{
          g.appendChild(svgEl("rect", {{ x: s.x - 54, y: hubY - 47, width: 108, height: 94, rx: 15, fill: "none", stroke: s.color, "stroke-width": 2, class: "pulse-halo" }}));
        }}
        g.appendChild(svgEl("rect", {{
          class: "station-frame",
          x: s.x - 52, y: hubY - 44, width: 104, height: 88, rx: 13,
          fill: cardBg, stroke: isActive ? s.color : borderCol, "stroke-width": isActive ? 2 : 1.3
        }}));
        g.appendChild(svgEl("circle", {{ cx: s.x - 21, cy: hubY - 16, r: 14, fill: isActive ? s.color : borderCol, "fill-opacity": isActive ? 0.16 : 0.22 }}));
        const ic = svgEl("g", {{ transform: "translate(" + (s.x - 30) + "," + (hubY - 25) + ") scale(0.75)" }});
        ic.appendChild(svgEl("path", {{ d: s.icon, fill: "none", stroke: isActive ? s.color : mutedCol, "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round" }}));
        g.appendChild(ic);

        g.appendChild(svgEl("rect", {{ x: s.x + 8, y: hubY - 27, width: 32, height: 22, rx: 11, fill: isActive ? s.color : borderCol, "fill-opacity": isActive ? 0.2 : 0.25 }}));
        const cnt = svgEl("text", {{ x: s.x + 24, y: hubY - 12, "text-anchor": "middle", "font-size": 13, "font-weight": 800, fill: isActive ? s.color : mutedCol }});
        cnt.textContent = String(s.count);
        g.appendChild(cnt);

        const lbl = svgEl("text", {{ x: s.x, y: hubY + 18, "text-anchor": "middle", "font-size": 12.5, "font-weight": 700, fill: "currentColor" }});
        lbl.textContent = s.label;
        g.appendChild(lbl);

        g.addEventListener("click", () => {{
          playSound(s.id === "done" ? "open" : "click");
          statusFilter = s.id;
          activeTab = "kanban";
          renderAll();
        }});
        svg.appendChild(g);
      }});

      host.appendChild(svg);
    }};

    const buildBlockedSummaryBox = (item) => {{
      const bs = item.blocked_summary;
      if (!bs || (!bs.why && !bs.tried && !bs.ask)) return null;
      const box = el("div", "blocked-box");
      [
        ["停止理由", bs.why],
        ["試行結果", bs.tried],
        ["判断事項", bs.ask]
      ].forEach(([label, val]) => {{
        if (!val) return;
        const row = el("div", "blocked-row");
        row.appendChild(el("span", "blocked-key", label));
        row.appendChild(el("span", "", val));
        box.appendChild(row);
      }});
      return box;
    }};

    const formatThreadTime = (iso) => formatJst(iso, true);

    const buildSummaryBox = (item) => {{
      const text = (item && item.summary ? String(item.summary) : "").trim();
      if (!text) return null;
      const box = el("div", "thread-box");
      const head = el("div", "thread-head");
      const title = el("span", "row-left");
      title.appendChild(iconSvg("issue", 13));
      title.appendChild(el("span", "", "概要・論点"));
      head.appendChild(title);
      box.appendChild(head);
      const row = el("div", "thread-item thread-report");
      row.appendChild(el("div", "", text));
      box.appendChild(row);
      return box;
    }};

    const buildThreadBox = (item, maxShown = 5) => {{
      const list = Array.isArray(item.thread) ? item.thread : [];
      if (list.length === 0) return null;
      const shown = list.slice(-maxShown);
      const total = item.thread_count || list.length;
      const box = el("div", "thread-box");

      const head = el("div", "thread-head");
      const title = el("span", "row-left");
      title.appendChild(iconSvg("chat", 13));
      title.appendChild(el("span", "", "やりとり"));
      head.appendChild(title);
      box.appendChild(head);

      shown.forEach((entry) => {{
        const cls = entry.role === "user"
          ? "thread-item thread-user"
          : (entry.kind === "blocked" ? "thread-item thread-blocked" : "thread-item thread-report");
        const row = el("div", cls);
        const meta = el("div", "thread-meta");
        const whoTone = entry.role === "user" ? "indigo" : (entry.kind === "blocked" ? "warning" : "primary");
        meta.appendChild(el("span", toneCls(whoTone), entry.label || (entry.role === "user" ? "自分" : "AI 報告")));
        if (entry.at) meta.appendChild(el("span", "", formatThreadTime(entry.at)));
        row.appendChild(meta);

        if (Array.isArray(entry.fields) && entry.fields.length > 0) {{
          entry.fields.forEach((f) => {{
            const fl = el("div", "thread-field");
            fl.appendChild(el("span", "thread-key", f.key));
            fl.appendChild(el("span", "", f.value));
            row.appendChild(fl);
          }});
        }} else if (entry.text) {{
          row.appendChild(el("div", "", entry.text));
        }}
        if (Array.isArray(entry.visuals) && entry.visuals.length > 0) {{
          row.appendChild(buildVisualStrip(entry.visuals));
        }}
        box.appendChild(row);
      }});
      return box;
    }};

    const buildVisualStrip = (visuals) => {{
      const strip = el("div", "visual-strip");
      visuals.slice(0, 3).forEach((v) => {{
        const url = typeof v.url === "string" ? v.url : "";
        const label = v.label || "プレビュー";
        const isHttp = isSafeExternalUrl(url);
        if (v.kind === "image" && isHttp) {{
          const wrap = el("div", "visual-card");
          const img = document.createElement("img");
          img.className = "visual-thumb";
          img.src = url;
          img.alt = label;
          img.loading = "lazy";
          img.addEventListener("click", () => openExternal(url));
          img.addEventListener("error", () => {{
            img.remove();
            const fb = el("button", "btn", "");
            fb.type = "button";
            fb.appendChild(iconSvg("image", 12));
            fb.appendChild(el("span", "", label));
            fb.addEventListener("click", () => openExternal(url));
            wrap.prepend(fb);
          }});
          wrap.appendChild(img);
          wrap.appendChild(el("span", "muted", label));
          strip.appendChild(wrap);
        }} else if (v.kind === "video" && isHttp) {{
          const wrap = el("div", "visual-card");
          const vid = document.createElement("video");
          vid.className = "visual-video";
          vid.src = url;
          vid.controls = true;
          vid.muted = true;
          vid.playsInline = true;
          vid.preload = "metadata";
          wrap.appendChild(vid);
          const cap = el("div", "row");
          cap.appendChild(el("span", "muted", label));
          const ext = el("button", "chip", "開く");
          ext.type = "button";
          ext.addEventListener("click", () => openExternal(url));
          cap.appendChild(ext);
          wrap.appendChild(cap);
          strip.appendChild(wrap);
        }} else if (isHttp) {{
          const btn = el("button", "btn", "");
          btn.type = "button";
          btn.appendChild(iconSvg(v.kind === "html" ? "ext" : "image", 13));
          btn.appendChild(el("span", "", label));
          btn.addEventListener("click", () => openExternal(url));
          strip.appendChild(btn);
        }} else if (url.startsWith("file://")) {{
          const btn = el("button", "btn", "");
          btn.type = "button";
          const iconName = v.kind === "video" ? "play" : (v.kind === "image" ? "image" : "ext");
          btn.appendChild(iconSvg(iconName, 13));
          btn.appendChild(el("span", "", label));
          const hint = el("span", "muted", "");
          btn.addEventListener("click", () => copyPromptForChat(url, hint, btn));
          strip.appendChild(btn);
          strip.appendChild(hint);
        }}
      }});
      return strip;
    }};

    const buildGraphicalCard = (item, withReply = false) => {{
      const card = el("div", "g-card");
      const style = resolveCardStyle(item);
      applyCardTone(card, style.tone);
      const top = el("div", "row");
      const left = el("div", "row-left");
      const iconName = item.is_dependabot ? "bot" : (item.kind === "pr" ? "pr" : "issue");
      const ib = el("span", "icon-badge tone-" + style.tone);
      ib.appendChild(iconSvg(iconName, 13));
      left.appendChild(ib);
      left.appendChild(el("span", toneCls(prioTone(item.item_priority)), prioLabel(item.item_priority)));
      if (style.tag && style.tag !== "確認待ち") left.appendChild(el("span", toneCls(style.tone), style.tag));
      left.appendChild(makeIdLink(item, true));
      buildLinkedPills(item).forEach((p) => left.appendChild(p));
      if (item.parent_issue) left.appendChild(el("span", "pill tone-indigo", "親 #" + item.parent_issue));
      if (item.awaiting_ai_reply) left.appendChild(el("span", "pill tone-primary", "AI応答待ち"));
      top.appendChild(left);
      const bLabel = friendlyBadge(item.badge);
      if (bLabel && bLabel !== "確認待ち" && bLabel !== style.tag) top.appendChild(el("span", toneCls(style.tone), bLabel));
      card.appendChild(top);

      const title = el("div", "item-title", item.title);
      title.style.marginTop = "6px";
      card.appendChild(title);

      if ((item.attempts || 0) > 0) {{
        const meta = el("div", "meta-row");
        meta.appendChild(makeAttemptDots(item.attempts || 0, 2));
        card.appendChild(meta);
      }}

      if (withReply) {{
        const linkedBox = buildLinkedBox(item);
        if (linkedBox) card.appendChild(linkedBox);
        const summaryBox = buildSummaryBox(item);
        if (summaryBox) card.appendChild(summaryBox);
        const threadBox = buildThreadBox(item, 3);
        const hasBlockedInThread = Array.isArray(item.thread) && item.thread.slice(-3).some((e) => e.kind === "blocked");
        if (!hasBlockedInThread) {{
          const bsBox = buildBlockedSummaryBox(item);
          if (bsBox) card.appendChild(bsBox);
        }}
        if (threadBox) card.appendChild(threadBox);
        card.appendChild(buildPriorityPicker(item));
        card.appendChild(buildReplyControls(item));
      }}
      return card;
    }};

    const renderDonePanel = (containerId, limit) => {{
      const box = document.getElementById(containerId);
      if (!box) return;
      box.innerHTML = "";
      const doneCards = (state.cards || []).filter((c) => c.column === "done");

      const head = el("div", "section-head");
      const title = el("span", "section-title");
      const ib = el("span", "icon-badge tone-success");
      ib.appendChild(iconSvg("check", 14));
      title.appendChild(ib);
      title.appendChild(el("span", "", "完了した作業"));
      head.appendChild(title);
      box.appendChild(head);

      if (doneCards.length === 0) {{
        const empty = el("div", "empty-state");
        empty.appendChild(iconSvg("check", 16));
        empty.appendChild(el("span", "", "未確認の完了カードはありません"));
        box.appendChild(empty);
        return;
      }}

      const stack = el("div", "stack");
      doneCards.slice(0, limit).forEach((item) => stack.appendChild(buildGraphicalCard(item, true)));
      box.appendChild(stack);
      if (doneCards.length > limit) {{
        const more = el("div", "muted", "+他 " + (doneCards.length - limit) + " 件");
        more.style.marginTop = "6px";
        box.appendChild(more);
      }}
    }};

    const renderLeakAlertBanner = () => {{
      const banner = document.getElementById("leak-alert-banner");
      if (!banner) return;
      banner.classList.add("hidden");
    }};

    const renderRecentReportsPanel = () => {{
      const box = document.getElementById("map-recent-reports");
      if (!box) return;
      box.innerHTML = "";
      const withThread = (state.cards || [])
        .filter((c) => Array.isArray(c.thread) && c.thread.length > 0)
        .sort((a, b) => String(b.latest_exchange_at || b.updated_at || "").localeCompare(String(a.latest_exchange_at || a.updated_at || "")));

      const head = el("div", "section-head");
      const title = el("span", "section-title");
      const ib = el("span", "icon-badge tone-primary");
      ib.appendChild(iconSvg("chat", 14));
      title.appendChild(ib);
      title.appendChild(el("span", "", "最近の AI 報告・やりとり"));
      head.appendChild(title);
      box.appendChild(head);

      if (withThread.length === 0) {{
        box.appendChild(el("div", "muted", "報告コメントはまだありません"));
        return;
      }}
      const stack = el("div", "stack");
      withThread.slice(0, 5).forEach((item) => {{
        const c = el("div", "g-card");
        const style = resolveCardStyle(item);
        applyCardTone(c, style.tone);
        const top = el("div", "row");
        const l = el("div", "row-left");
        l.appendChild(makeIdLink(item, false));
        if (style.tag) l.appendChild(el("span", toneCls(style.tone), style.tag));
        if (item.parent_issue) l.appendChild(el("span", "pill tone-indigo", "親 #" + item.parent_issue));
        const bl = friendlyBadge(item.badge);
        if (bl && bl !== style.tag) l.appendChild(el("span", toneCls(style.tone), bl));
        top.appendChild(l);
        c.appendChild(top);
        const tt = el("div", "item-title", item.title);
        tt.style.marginTop = "4px";
        c.appendChild(tt);
        const tb = buildThreadBox(item, 2);
        if (tb) c.appendChild(tb);
        stack.appendChild(c);
      }});
      box.appendChild(stack);
    }};

    const renderMap = () => {{
      renderTopology();
      renderDonePanel("map-needs-action", mergedLimit);
      renderRecentReportsPanel();

      // Graphical Repos Card
      const rBox = document.getElementById("map-repos-card");
      rBox.innerHTML = "";
      const rHead = el("div", "section-head");
      const rTitle = el("span", "section-title");
      const rIb = el("span", "icon-badge tone-primary");
      rIb.appendChild(iconSvg("repo", 14));
      rTitle.appendChild(rIb);
      rTitle.appendChild(el("span", "", "リポジトリ"));
      rHead.appendChild(rTitle);
      rBox.appendChild(rHead);

      const rStack = el("div", "stack");
      (state.repos || []).forEach((r) => {{
        const c = r.counts || {{}};
        const total = Math.max(1, (c.queued || 0) + (c.building || 0) + (c.done || 0));
        const item = el("div", "g-card");
        item.style.setProperty("--accent-bar", (c.building || 0) > 0 ? "var(--primary)" : "var(--success)");
        const top = el("div", "row");
        const left = el("div", "row-left");
        left.appendChild(el("span", "item-title", r.name));
        top.appendChild(left);
        const goBtn = el("button", "btn", "カンバン");
        goBtn.type = "button";
        goBtn.addEventListener("click", () => {{
          playSound("click"); repoFilter = r.id; activeTab = "kanban"; renderAll();
        }});
        top.appendChild(goBtn);
        item.appendChild(top);

        const bar = el("div", "repo-bar");
        [[c.queued || 0, "var(--slate)"], [c.building || 0, "var(--primary)"], [c.done || 0, "var(--success)"]].forEach(([n, col]) => {{
          if (n > 0) {{
            const seg = el("div", "repo-seg");
            seg.style.width = ((n / total) * 100) + "%";
            seg.style.background = col;
            bar.appendChild(seg);
          }}
        }});
        item.appendChild(bar);
        rStack.appendChild(item);
      }});
      rBox.appendChild(rStack);

      // Graphical Priority Queue Card
      const oBox = document.getElementById("orders-box");
      oBox.innerHTML = "";
      const oHead = el("div", "section-head");
      const oTitle = el("span", "section-title");
      const oIb = el("span", "icon-badge tone-indigo");
      oIb.appendChild(iconSvg("queue", 14));
      oTitle.appendChild(oIb);
      oTitle.appendChild(el("span", "", "次の実行キュー"));
      oHead.appendChild(oTitle);
      const orders = (state.cycle_orders && state.cycle_orders.length ? state.cycle_orders : state.orders) || [];
      oBox.appendChild(oHead);

      if (orders.length === 0) {{
        const empty = el("div", "empty-state");
        empty.appendChild(iconSvg("check", 15));
        empty.appendChild(el("span", "", "待機キューなし"));
        oBox.appendChild(empty);
      }} else {{
        const oStack = el("div", "stack");
        orders.slice(0, 5).forEach((o) => {{
          const row = el("div", "g-card");
          const matchedCard = (state.cards || []).find((c) => c.repo_id === o.repo_id && c.number === o.number);
          const cp = o.card_priority || (matchedCard && matchedCard.item_priority) || "p2";
          const pTone = prioTone(cp);
          const style = matchedCard ? resolveCardStyle(matchedCard) : {{ tone: pTone === "muted" ? "slate" : pTone, tag: "" }};
          applyCardTone(row, style.tone);
          const top = el("div", "row");
          const l = el("div", "row-left");
          l.appendChild(el("span", toneCls(pTone), prioLabel(cp)));
          if (style.tag) l.appendChild(el("span", toneCls(style.tone), style.tag));
          l.appendChild(el("span", "pill tone-muted", o.repo_id + " #" + o.number));
          top.appendChild(l);
          top.appendChild(el("span", "muted", o.action));
          row.appendChild(top);
          const tt = el("div", "item-title", o.title);
          tt.style.marginTop = "4px";
          row.appendChild(tt);
          oStack.appendChild(row);
        }});
        oBox.appendChild(oStack);
      }}
    }};

    const renderKanban = () => {{
      const rf = document.getElementById("repo-filters");
      rf.innerHTML = "";
      const allBtn = el("button", "btn" + (repoFilter === "all" ? " active" : ""), "すべて");
      allBtn.type = "button";
      allBtn.addEventListener("click", () => {{ playSound("click"); repoFilter = "all"; renderKanban(); }});
      rf.appendChild(allBtn);
      (state.repos || []).forEach((r) => {{
        const b = el("button", "btn" + (repoFilter === r.id ? " active" : ""), r.name);
        b.type = "button";
        b.addEventListener("click", () => {{ playSound("click"); repoFilter = r.id; renderKanban(); }});
        rf.appendChild(b);
      }});

      const kf = document.getElementById("kind-filters");
      kf.innerHTML = "";
      [["all", "全種"], ["pr", "PR"], ["issue", "Issue"], ["deps", "依存"]].forEach(([val, lbl]) => {{
        const b = el("button", "btn" + (kindFilter === val ? " active" : ""), lbl);
        b.type = "button";
        b.addEventListener("click", () => {{ playSound("click"); kindFilter = val; renderKanban(); }});
        kf.appendChild(b);
      }});

      const sf = document.getElementById("status-filters");
      if (sf) {{
        sf.innerHTML = "";
        sf.appendChild(el("span", "muted", "ステータス"));
        [["all", "すべて"], ...COLUMNS.map((c) => [c.id, c.label])].forEach(([val, lbl]) => {{
          const b = el("button", "btn" + (statusFilter === val ? " active" : ""), lbl);
          b.type = "button";
          b.addEventListener("click", () => {{ playSound("click"); statusFilter = val; renderKanban(); }});
          sf.appendChild(b);
        }});
        const legendWrap = el("div", "row-left");
        legendWrap.id = "card-color-legend";
        legendWrap.style.marginLeft = "auto";
        CARD_COLOR_LEGEND.forEach(([tone, text]) => {{
          const item = el("span", "legend-item");
          const dot = el("span", "legend-dot");
          dot.style.background = toneColor(tone);
          item.appendChild(dot);
          item.appendChild(el("span", "", text));
          legendWrap.appendChild(item);
        }});
        sf.appendChild(legendWrap);
      }}

      const grid = document.getElementById("kanban-grid");
      grid.innerHTML = "";
      const visibleCols = statusFilter === "all" ? COLUMNS : COLUMNS.filter((c) => c.id === statusFilter);
      grid.style.gridTemplateColumns = statusFilter === "all" ? "" : "minmax(0, 1fr)";
      const cards = (state.cards || []).filter((item) => {{
        if (repoFilter !== "all" && item.repo_id !== repoFilter) return false;
        if (kindFilter === "pr" && item.kind !== "pr") return false;
        if (kindFilter === "issue" && item.kind !== "issue") return false;
        if (kindFilter === "deps" && !item.is_dependabot) return false;
        if (statusFilter !== "all" && item.column !== statusFilter) return false;
        return true;
      }});

      visibleCols.forEach((col) => {{
        const fullList = cards.filter((c) => c.column === col.id);
        const list = (col.id === "done" || col.id === "confirmed") ? fullList.slice(0, mergedLimit) : fullList;
        const hiddenCount = fullList.length - list.length;

        const colEl = el("div", "col-card" + (col.highlight ? " highlight" : ""));
        const head = el("div", "section-head");
        const t = el("span", "section-title");
        const ib = el("span", "icon-badge tone-muted");
        ib.style.color = col.color;
        ib.appendChild(iconSvg(col.icon, 14));
        t.appendChild(ib);
        t.appendChild(el("span", "", col.label));
        head.appendChild(t);
        colEl.appendChild(head);

        if (list.length === 0) {{
          colEl.appendChild(el("div", "muted", "なし"));
        }} else {{
          list.forEach((item) => {{
            const btn = el("button", "g-card g-card-btn");
            btn.type = "button";
            const cardKey = item.repo_id + ":" + item.id;
            const linkedKeys = collectLinkedCardKeys(item);
            btn.dataset.cardKey = cardKey;
            const style = resolveCardStyle(item);
            applyCardTone(btn, style.tone);
            const top = el("div", "row");
            const left = el("div", "row-left");
            const icWrap = el("span", "");
            icWrap.style.color = toneColor(style.tone);
            icWrap.style.display = "inline-flex";
            icWrap.appendChild(iconSvg(item.is_dependabot ? "bot" : (item.kind === "pr" ? "pr" : "issue"), 13));
            left.appendChild(icWrap);
            if (col.id !== "confirmed") left.appendChild(el("span", toneCls(prioTone(item.item_priority)), prioLabel(item.item_priority)));
            if (style.tag && style.tag !== col.label) left.appendChild(el("span", toneCls(style.tone), style.tag));
            if (item.parent_issue) left.appendChild(el("span", "pill tone-indigo", "親 #" + item.parent_issue));
            buildLinkedPills(item).forEach((p) => left.appendChild(p));
            left.appendChild(el("span", "muted", item.repo_id + " " + item.id));
            top.appendChild(left);
            const bl = friendlyBadge(item.badge);
            if (bl && bl !== col.label && bl !== style.tag) top.appendChild(el("span", toneCls(style.tone), bl));
            btn.appendChild(top);
            const titleEl = el("div", "item-title", item.title);
            titleEl.style.marginTop = "5px";
            btn.appendChild(titleEl);
            if (linkedKeys.length > 0) {{
              btn.addEventListener("mouseenter", () => highlightLinkedCards([cardKey, ...linkedKeys], true));
              btn.addEventListener("mouseleave", () => restorePinnedHighlights());
            }}
            btn.addEventListener("click", () => {{
              playSound(item.column === "needs_you" ? "alert" : "open");
              openDrawer(item);
              const d = document.getElementById("detail-drawer");
              if (d && d.scrollIntoView) d.scrollIntoView({{ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "nearest" }});
            }});
            colEl.appendChild(btn);
          }});
          if (hiddenCount > 0) {{
            const more = el("div", "muted", "+他 " + hiddenCount + " 件");
            more.style.marginTop = "6px";
            colEl.appendChild(more);
          }}
        }}
        grid.appendChild(colEl);
      }});
      restorePinnedHighlights();
    }};

    const renderMobile = () => {{
      const t = state.totals || {{}};
      const strip = document.getElementById("mobile-summary-strip");
      strip.innerHTML = "";
      [
        ["作業待ち " + (t.queued || 0), "slate"],
        ["作業中 " + (t.building || 0), "primary"],
        ["完了 " + (t.done || 0), "success"],
        ["確認済み " + (t.confirmed || 0), "indigo"]
      ].forEach(([text, tone]) => strip.appendChild(el("span", toneCls(tone), text)));

      renderDonePanel("mobile-needs-list", 4);

      const ordersBox = document.getElementById("mobile-orders-list");
      ordersBox.innerHTML = "";
      const h = el("div", "section-head");
      const ti = el("span", "section-title");
      ti.appendChild(iconSvg("queue", 14));
      ti.appendChild(el("span", "", "次の実行キュー"));
      h.appendChild(ti);
      ordersBox.appendChild(h);
      const orders = (state.cycle_orders && state.cycle_orders.length ? state.cycle_orders : state.orders) || [];
      if (orders.length === 0) {{
        ordersBox.appendChild(el("div", "muted", "待機キューなし"));
      }} else {{
        const stack = el("div", "stack");
        orders.slice(0, 3).forEach((o) => {{
          const c = el("div", "g-card");
          const matchedCard = (state.cards || []).find((x) => x.repo_id === o.repo_id && x.number === o.number);
          const cp = o.card_priority || (matchedCard && matchedCard.item_priority) || "p2";
          const pTone = prioTone(cp);
          const style = matchedCard ? resolveCardStyle(matchedCard) : {{ tone: pTone === "muted" ? "slate" : pTone, tag: "" }};
          applyCardTone(c, style.tone);
          c.appendChild(el("div", "item-title", "[" + prioLabel(cp) + (style.tag ? "・" + style.tag : "") + "] " + o.repo_id + " #" + o.number + " " + o.title));
          stack.appendChild(c);
        }});
        ordersBox.appendChild(stack);
      }}
    }};

    const openDrawer = (item, targetId) => {{
      const d = document.getElementById(targetId || "detail-drawer");
      d.innerHTML = "";
      d.dataset.itemKey = item.repo_id + ":" + item.id;
      d.classList.remove("hidden");
      const style = resolveCardStyle(item);
      d.style.borderLeft = "4px solid " + toneColor(style.tone);
      const top = el("div", "row");
      const left = el("div", "row-left");
      const ib = el("span", "icon-badge tone-" + style.tone);
      ib.appendChild(iconSvg(item.is_dependabot ? "bot" : (item.kind === "pr" ? "pr" : "issue"), 15));
      left.appendChild(ib);
      const meta = el("div");
      meta.appendChild(el("div", "item-title", item.title));
      const subRow = el("div", "row-left");
      subRow.style.marginTop = "3px";
      subRow.appendChild(makeIdLink(item, true));
      if (style.tag) subRow.appendChild(el("span", toneCls(style.tone), style.tag));
      const bl = friendlyBadge(item.badge);
      if (bl && bl !== style.tag) subRow.appendChild(el("span", toneCls(style.tone), bl));
      meta.appendChild(subRow);
      left.appendChild(meta);
      top.appendChild(left);
      const closeBtn = el("button", "btn icon-only", "✕");
      closeBtn.type = "button";
      closeBtn.addEventListener("click", () => {{
        playSound("click");
        d.classList.add("hidden");
        pinnedHighlightKeys = [];
        restorePinnedHighlights();
      }});
      top.appendChild(closeBtn);
      d.appendChild(top);
      const linkedBox = buildLinkedBox(item, targetId || "detail-drawer");
      if (linkedBox) d.appendChild(linkedBox);
      const summaryBox = buildSummaryBox(item);
      if (summaryBox) d.appendChild(summaryBox);
      const threadBox = buildThreadBox(item, 5);
      const hasBlockedInThread = Array.isArray(item.thread) && item.thread.slice(-5).some((e) => e.kind === "blocked");
      if (!hasBlockedInThread) {{
        const bsBox = buildBlockedSummaryBox(item);
        if (bsBox) d.appendChild(bsBox);
      }}
      if (threadBox) d.appendChild(threadBox);
      if (item.column !== "confirmed") d.appendChild(buildPriorityPicker(item));
      d.appendChild(buildReplyControls(item));
      const linkedKeysForDrawer = collectLinkedCardKeys(item);
      pinnedHighlightKeys = linkedKeysForDrawer.length > 0 ? [item.repo_id + ":" + item.id, ...linkedKeysForDrawer] : [];
      restorePinnedHighlights();
    }};

    const renderTabs = () => {{
      document.getElementById("view-mobile").classList.toggle("hidden", activeTab !== "mobile");
      document.getElementById("view-map").classList.toggle("hidden", activeTab !== "map");
      document.getElementById("view-kanban").classList.toggle("hidden", activeTab !== "kanban");
      document.querySelectorAll(".tab-btn[data-tab]").forEach((b) => {{
        b.classList.toggle("active", b.dataset.tab === activeTab);
      }});
    }};

    const renderAll = () => {{
      const totals = state.totals || {{}};
      document.getElementById("observed-at").textContent =
        state.observed_at ? formatJst(state.observed_at, false) : "";
      const doneCnt = totals.done || 0;
      const needsPill = document.getElementById("needs-pill");
      needsPill.textContent = doneCnt > 0 ? "完了 " + doneCnt : "稼働中";
      needsPill.className = doneCnt > 0 ? "pill tone-success" : "pill tone-primary";

      if (IS_MCP_APP) {{
        const sel = document.getElementById("issue-repo");
        if (sel) {{
          const curVal = sel.value;
          sel.innerHTML = "";
          (state.repos || []).forEach((r) => {{
            const opt = document.createElement("option");
            opt.value = r.id;
            opt.textContent = r.name;
            sel.appendChild(opt);
          }});
          if (curVal) sel.value = curVal;
        }}
      }}

      renderHeaderWidgets();
      renderLeakAlertBanner();
      renderMobile();
      renderMap();
      renderKanban();
      renderTabs();

      ["detail-drawer", "mobile-drawer"].forEach((id) => {{
        const d = document.getElementById(id);
        if (d && !d.classList.contains("hidden") && d.dataset.itemKey) {{
          const refreshed = (state.cards || []).find((c) => (c.repo_id + ":" + c.id) === d.dataset.itemKey);
          if (refreshed) openDrawer(refreshed, id);
          else d.classList.add("hidden");
        }}
      }});
    }};

    // Event Wiring
    document.querySelectorAll(".tab-btn[data-tab]").forEach((b) => {{
      b.addEventListener("click", () => {{ playSound("click"); activeTab = b.dataset.tab; renderTabs(); }});
    }});

    document.addEventListener("keydown", (ev) => {{
      if (ev.key === "Escape") {{
        ["detail-drawer", "mobile-drawer", "panel-project", "panel-usage", "panel-gc"].forEach((id) => {{
          const node = document.getElementById(id);
          if (node) node.classList.add("hidden");
        }});
        pinnedHighlightKeys = [];
        restorePinnedHighlights();
      }}
    }});

    document.getElementById("btn-theme").addEventListener("click", () => {{
      playSound("click");
      applyTheme(currentTheme === "dark" ? "light" : "dark");
      renderTopology();
    }});

    document.getElementById("btn-sound").addEventListener("click", () => {{
      soundEnabled = !soundEnabled;
      renderHeaderWidgets();
      if (soundEnabled) playSound("open");
    }});

    document.getElementById("hdr-usage-chip").addEventListener("click", () => {{
      playSound("click"); toggleQuickPanel("panel-usage");
    }});
    document.getElementById("hdr-gc-chip").addEventListener("click", () => {{
      playSound("click"); toggleQuickPanel("panel-gc");
    }});
    let projPanelMode = "connect";
    let availReposLoaded = false;

    const setProjPanelMode = (mode) => {{
      projPanelMode = mode === "create" ? "create" : "connect";
      const isConnect = projPanelMode === "connect";
      const tc = document.getElementById("tab-proj-connect");
      const tn = document.getElementById("tab-proj-create");
      const pc = document.getElementById("pane-proj-connect");
      const pn = document.getElementById("pane-proj-create");
      if (tc) {{ tc.classList.toggle("active", isConnect); tc.setAttribute("aria-selected", String(isConnect)); }}
      if (tn) {{ tn.classList.toggle("active", !isConnect); tn.setAttribute("aria-selected", String(!isConnect)); }}
      if (pc) pc.classList.toggle("hidden", !isConnect);
      if (pn) pn.classList.toggle("hidden", isConnect);
      const st = document.getElementById("project-status");
      if (st) st.textContent = "";
    }};

    const loadAvailableRepos = async () => {{
      const sel = document.getElementById("connect-repo-select");
      const statusEl = document.getElementById("project-status");
      const btn = document.getElementById("btn-load-repos");
      if (!sel) return;
      if (!IS_MCP_APP) {{
        copyPromptForChat("gh repo list で未登録の既存 GitHub リポジトリを確認して Factory へ接続したい", statusEl, btn);
        return;
      }}
      if (btn) btn.disabled = true;
      if (statusEl) statusEl.textContent = "GitHub リポジトリ取得中...";
      try {{
        const res = await rpcRequest("tools/call", {{ name: "list_available_repos", arguments: {{}} }});
        if (res && res.isError) {{
          if (statusEl) statusEl.textContent = extractErrorText(res, "一覧取得失敗");
          return;
        }}
        const repos = (res && res.structuredContent && res.structuredContent.repos) || [];
        sel.innerHTML = "";
        const first = document.createElement("option");
        first.value = "";
        first.textContent = repos.length > 0 ? ("未登録リポジトリ (" + repos.length + "件)") : "未登録リポジトリなし";
        sel.appendChild(first);
        repos.forEach((r) => {{
          const opt = document.createElement("option");
          opt.value = r.full_name;
          opt.textContent = r.full_name + (r.private ? " [private]" : "");
          sel.appendChild(opt);
        }});
        availReposLoaded = true;
        if (statusEl) statusEl.textContent = repos.length + " 件取得";
      }} catch (_) {{
        if (statusEl) statusEl.textContent = "一覧取得失敗";
      }} finally {{
        if (btn) btn.disabled = false;
      }}
    }};

    document.getElementById("tab-proj-connect").addEventListener("click", () => {{
      playSound("click"); setProjPanelMode("connect");
      const inp = document.getElementById("connect-repo-input");
      if (inp) inp.focus();
    }});
    document.getElementById("tab-proj-create").addEventListener("click", () => {{
      playSound("click"); setProjPanelMode("create");
      const inp = document.getElementById("new-project-name");
      if (inp) inp.focus();
    }});
    document.getElementById("btn-load-repos").addEventListener("click", () => {{
      playSound("click"); loadAvailableRepos();
    }});
    document.getElementById("connect-repo-select").addEventListener("change", (ev) => {{
      const val = ev.target.value;
      const inp = document.getElementById("connect-repo-input");
      if (val && inp) inp.value = val;
    }});

    document.getElementById("btn-toggle-project").addEventListener("click", () => {{
      playSound("click"); toggleQuickPanel("panel-project");
      const panel = document.getElementById("panel-project");
      if (panel && !panel.classList.contains("hidden")) {{
        if (projPanelMode === "connect") {{
          if (IS_MCP_APP && !availReposLoaded) loadAvailableRepos();
          const inp = document.getElementById("connect-repo-input");
          if (inp) inp.focus();
        }} else {{
          const inp = document.getElementById("new-project-name");
          if (inp) inp.focus();
        }}
      }}
    }});
    document.getElementById("btn-close-project").addEventListener("click", () => {{
      document.getElementById("panel-project").classList.add("hidden");
    }});

    // Connect Existing GitHub Repository
    document.getElementById("btn-connect-repo").addEventListener("click", async () => {{
      const repoInput = document.getElementById("connect-repo-input");
      const stackSel = document.getElementById("connect-repo-stack");
      const branchInput = document.getElementById("connect-repo-branch");
      const statusEl = document.getElementById("project-status");
      const btn = document.getElementById("btn-connect-repo");
      const rawRepo = (repoInput.value || "").trim();
      if (!rawRepo) {{ statusEl.textContent = "owner/repo または URL を入力してください"; return; }}
      const stack = stackSel ? stackSel.value : "auto";
      const integrationBranch = branchInput ? branchInput.value.trim() : "";

      if (IS_MCP_APP) {{
        btn.disabled = true;
        statusEl.textContent = "既存リポジトリ確認・接続中...";
        try {{
          const args = {{ repo: rawRepo, stack }};
          if (integrationBranch) args.integration_branch = integrationBranch;
          const res = await rpcRequest("tools/call", {{ name: "connect_repo", arguments: args }});
          if (res && res.isError) {{ statusEl.textContent = extractErrorText(res, "接続失敗"); return; }}
          if (res && res.structuredContent && res.structuredContent.mise) {{
            state = res.structuredContent.mise;
            repoInput.value = "";
            if (branchInput) branchInput.value = "";
            availReposLoaded = false;
            playSound("success");
            celebrateBurst(btn);
            const syncSuffix = res.structuredContent.sync_note ? " / " + res.structuredContent.sync_note : "";
            const msg = "接続完了 " + (res.structuredContent.repo || rawRepo) + " (" + (res.structuredContent.integration_branch || "") + ")" + syncSuffix;
            showToast(msg, "success");
            statusEl.textContent = msg;
            renderAll();
          }}
        }} catch (_) {{ statusEl.textContent = "接続失敗"; }}
        finally {{ btn.disabled = false; }}
      }} else {{
        const prompt = "既存リポジトリ " + rawRepo + " (stack=" + stack + (integrationBranch ? ", branch=" + integrationBranch : "") + ") を onboard_repo.py で標準ラベル初期化・Factory登録して";
        copyPromptForChat(prompt, statusEl, btn);
      }}
    }});

    const mergedSel = document.getElementById("merged-limit-select");
    if (mergedSel) {{
      mergedSel.addEventListener("change", () => {{
        const parsed = parseInt(mergedSel.value, 10);
        mergedLimit = Number.isFinite(parsed) && parsed > 0 ? parsed : 5;
        playSound("click");
        renderAll();
      }});
    }}

    // 1-Click Project Onboarding
    document.getElementById("btn-create-project").addEventListener("click", async () => {{
      const nameInput = document.getElementById("new-project-name");
      const stackSel = document.getElementById("new-project-stack");
      const statusEl = document.getElementById("project-status");
      const btn = document.getElementById("btn-create-project");
      const rawName = (nameInput.value || "").trim();
      if (!rawName) {{ statusEl.textContent = "プロジェクト名を入力してください"; return; }}
      const stack = stackSel ? stackSel.value : "auto";

      if (IS_MCP_APP) {{
        btn.disabled = true;
        statusEl.textContent = "GitHub 作成・登録中...";
        try {{
          const res = await rpcRequest("tools/call", {{ name: "create_project", arguments: {{ name: rawName, stack }} }});
          if (res && res.isError) {{ statusEl.textContent = extractErrorText(res, "追加失敗"); return; }}
          if (res && res.structuredContent && res.structuredContent.mise) {{
            state = res.structuredContent.mise;
            nameInput.value = "";
            playSound("success");
            celebrateBurst(btn);
            const syncSuffix = res.structuredContent.sync_note ? " / " + res.structuredContent.sync_note : "";
            const msg = "追加完了 " + (res.structuredContent.repo || rawName) + syncSuffix;
            showToast(msg, "success");
            statusEl.textContent = msg;
            renderAll();
          }}
        }} catch (_) {{ statusEl.textContent = "追加失敗"; }}
        finally {{ btn.disabled = false; }}
      }} else {{
        const slug = rawName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "new-app";
        const prompt = "新規プロジェクト " + rawName + " (" + slug + ", stack=" + stack + ") を onboard_repo.py で GitHub 作成・4ラベル・Factory登録して";
        copyPromptForChat(prompt, statusEl, btn);
      }}
    }});

    // Antigravity Usage Reload
    document.getElementById("btn-usage-reload").addEventListener("click", async () => {{
      const btn = document.getElementById("btn-usage-reload");
      if (IS_MCP_APP) {{
        btn.disabled = true;
        try {{
          const res = await rpcRequest("tools/call", {{ name: "refresh_usage", arguments: {{}} }});
          if (res && !res.isError && res.structuredContent && res.structuredContent.model_usage) {{
            state.model_usage = res.structuredContent.model_usage;
            playSound("success");
            celebrateBurst(btn);
            renderHeaderWidgets();
          }}
        }} catch (_) {{}}
        finally {{ btn.disabled = false; }}
      }} else {{
        const p = document.getElementById("panel-usage");
        if (p) p.classList.remove("hidden");
        copyPromptForChat("agy usage --json で Antigravity モデル残量を更新して Factory 盤面を再表示して", null, btn);
      }}
    }});

    // SEP-1865 MCP Apps JSON-RPC 2.0 Bridge
    let rpcNextId = 1;
    const rpcPending = new Map();
    const rpcRequest = (method, params) => new Promise((resolve, reject) => {{
      const id = rpcNextId++;
      rpcPending.set(id, {{ resolve, reject }});
      window.parent.postMessage({{ jsonrpc: "2.0", id, method, params: params || {{}} }}, "*");
    }});

    if (IS_MCP_APP) {{
      window.addEventListener("message", (event) => {{
        const msg = event.data;
        if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") return;
        if (msg.id !== undefined && rpcPending.has(msg.id)) {{
          const p = rpcPending.get(msg.id);
          rpcPending.delete(msg.id);
          if (msg.error) p.reject(msg.error);
          else p.resolve(msg.result);
          return;
        }}
        if (msg.method === "ui/notifications/tool-result") {{
          const sc = msg.params && msg.params.structuredContent;
          if (sc && sc.repos) {{ state = sc; renderAll(); }}
        }}
        if (msg.method === "ui/notifications/host-context-changed") {{
          const vars = msg.params && msg.params.styles && msg.params.styles.variables;
          applyCssVars(vars);
        }}
      }});

      const initMcp = async () => {{
        try {{
          const res = await rpcRequest("ui/initialize", {{
            appInfo: {{ name: "Software Factory", version: "2.0.0" }},
            appCapabilities: {{}},
            protocolVersion: "2026-01-26"
          }});
          hostCanMessage = Boolean(res && res.hostCapabilities && res.hostCapabilities.message);
          const vars = res && res.hostContext && res.hostContext.styles && res.hostContext.styles.variables;
          applyCssVars(vars);
          if (hostCanMessage) renderAll();
          window.parent.postMessage({{ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {{}} }}, "*");
        }} catch (_) {{}}
      }};

      const refreshBtn = document.getElementById("btn-refresh");
      if (refreshBtn) {{
        refreshBtn.addEventListener("click", async () => {{
          refreshBtn.disabled = true;
          try {{
            const res = await rpcRequest("tools/call", {{ name: "refresh_factory", arguments: {{}} }});
            if (res && !res.isError && res.structuredContent) {{
              state = res.structuredContent;
              playSound("success");
              celebrateBurst(refreshBtn);
              renderAll();
            }}
          }} catch (_) {{}}
          finally {{ refreshBtn.disabled = false; }}
        }});
      }}

      const collapseIssueBtn = document.getElementById("btn-collapse-issue");
      const setIssueComposerOpen = (open) => {{
        const body = document.getElementById("issue-bar-body");
        if (body) body.classList.toggle("hidden", !open);
        if (collapseIssueBtn) {{
          collapseIssueBtn.textContent = open ? "折りたたむ" : "開く";
          collapseIssueBtn.setAttribute("aria-expanded", open ? "true" : "false");
        }}
      }};
      if (collapseIssueBtn) {{
        collapseIssueBtn.addEventListener("click", () => {{
          playSound("click");
          const body = document.getElementById("issue-bar-body");
          setIssueComposerOpen(Boolean(body && body.classList.contains("hidden")));
        }});
      }}

      const toggleIssueBtn = document.getElementById("btn-toggle-issue");
      if (toggleIssueBtn) {{
        toggleIssueBtn.addEventListener("click", () => {{
          playSound("click");
          setIssueComposerOpen(true);
          const bar = document.getElementById("issue-bar");
          if (bar) {{
            bar.classList.remove("hidden");
            if (bar.scrollIntoView) bar.scrollIntoView({{ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "nearest" }});
            const t = document.getElementById("issue-title");
            if (t) t.focus();
          }}
        }});
      }}

      const createBtn = document.getElementById("btn-create-issue");
      if (createBtn) {{
        createBtn.addEventListener("click", async () => {{
          const repoId = document.getElementById("issue-repo").value;
          const prioSel = document.getElementById("issue-priority");
          const priority = prioSel ? prioSel.value : "p2";
          const title = document.getElementById("issue-title").value.trim();
          const bodyEl = document.getElementById("issue-body");
          const body = bodyEl ? bodyEl.value.trim() : "";
          const statusEl = document.getElementById("issue-status");
          if (!title) return;
          statusEl.textContent = "起票中...";
          try {{
            const res = await rpcRequest("tools/call", {{ name: "create_ready_issue", arguments: {{ repo_id: repoId, title, body, priority }} }});
            if (res && res.isError) {{ statusEl.textContent = extractErrorText(res, "起票失敗"); return; }}
            if (res && res.structuredContent && res.structuredContent.mise) {{
              state = res.structuredContent.mise;
              document.getElementById("issue-title").value = "";
              if (bodyEl) bodyEl.value = "";
              playSound("success");
              celebrateBurst(createBtn);
              showToast("起票完了 #" + (res.structuredContent.issue_number || ""), "success");
              statusEl.textContent = "起票完了 #" + (res.structuredContent.issue_number || "");
              renderAll();
            }}
          }} catch (_) {{ statusEl.textContent = "起票失敗"; }}
        }});
        const bodyInput = document.getElementById("issue-body");
        if (bodyInput) {{
          bodyInput.addEventListener("keydown", (ev) => {{
            if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {{
              ev.preventDefault();
              createBtn.click();
            }}
          }});
        }}
      }}

      initMcp();
    }}

    applyTheme(currentTheme);
    renderAll();
  </script>
</body>
</html>
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render Software Factory HTML dashboard from mise.json.")
    parser.add_argument("--input", help="Path to mise.json (omit with --live to fetch via gh CLI)")
    parser.add_argument("--live", action="store_true", help="Fetch live multi-repo mise.json via build_mise.py")
    parser.add_argument("--root", help="agent-utils root override")
    parser.add_argument("--mode", choices=["generative-ui", "mcp-app"], default="generative-ui")
    parser.add_argument("--default-tab", choices=["auto", "mobile", "map", "kanban"], default="auto")
    parser.add_argument("--output", help="Output HTML path (defaults to stdout)")
    args = parser.parse_args(argv)

    if args.live:
        root = build_mise.resolve_root(args.root)
        registry = build_mise.load_registry(root)
        snaps = {cfg["id"]: build_mise.fetch_repo_snapshot(cfg["repo"]) for cfg in registry.get("repos", [])}
        mise = build_mise.build_factory_mise(registry, snaps)
        mise["model_usage"] = model_usage.collect_model_usage(root, refresh=False)
        mise["lifecycle"] = lifecycle_gc.run_gc(mise=mise, dry_run=True)
    elif args.input:
        mise = json.loads(Path(args.input).read_text(encoding="utf-8"))
    else:
        mise = json.loads(sys.stdin.read())

    html = render_html(mise, mode=args.mode, default_tab=args.default_tab)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
    else:
        sys.stdout.write(html)
    return 0


if __name__ == "__main__":
    sys.exit(main())
