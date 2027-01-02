# Software Factory

Zero-server, zero-secret multi-repository autonomous development loop and visual control plane built for Google Antigravity, GitHub (`gh` CLI), and Quint formal verification.

## Architecture Overview (全体像)

All state lives in GitHub (Issues, PRs, labels, comments, and CI check runs). No self-hosted backend, no database, and no extra API tokens or secrets are required.

```mermaid
flowchart LR
  subgraph Control["Control Plane (Human + UI)"]
    UI["Antigravity MCP App / Inline HTML UI\n(Kanban, Pipeline, Issue Composer, 1-Click Confirm)"]
    AUTO["Cloud Automations\n(Execution Loop / Daily Inspection / Self-Evolve)"]
  end

  subgraph Hub["Single Source of Truth (GitHub)"]
    ISS["Issues & Labels\n(agent-ready / agent-proposal / agent-done / owner-confirmed)"]
    PRS["Pull Requests & Thin CI\n(Closes #N <-> Issue Sync)"]
  end

  subgraph Loop["Autonomous Cycle (Zero-Server Python Scripts)"]
    MISE["build_mise.py\nFair Multi-Repo Queue + Issue<->PR Sync"]
    SYNC["sync_workspaces.py\nClone / Fetch Active Repos"]
    VER["verify_cloud.py + nits + check_cve.py\nAuto-Detect Tests, AST Diff Gate, OSV/GHSA"]
    REP["post_work_report.py\nSquash Merge (develop) + Report + Visual Proof"]
    PROP["auto_propose.py\n5-Source Inspection (Track A Auto / Track B Proposal)"]
    GC["lifecycle_gc.py\nStalled Recovery + Session Archive/GC"]
  end

  UI <-->|"gh CLI (Zero Secrets)"| ISS
  UI <-->|"gh CLI (Zero Secrets)"| PRS
  AUTO --> MISE
  ISS <--> MISE
  PRS <--> MISE
  MISE --> SYNC --> VER --> REP
  REP -->|"Auto-Merge (develop) / Mark Done"| PRS
  REP -->|"Auto-Close / Work Report"| ISS
  AUTO --> PROP -->|"Track A (agent-ready) / Track B (agent-proposal)"| ISS
  REP --> GC
```

### How the 4-Lane Lifecycle & Issue↔PR Sync Work

1. Queued (`作業待ち`): `agent-ready` Issues (including Track A reversible auto-proposals) wait in priority order (`p0` → `p3`) with multi-repo fairness so no single repository starves others. Track B human-decision proposals (`agent-proposal` without `agent-ready`) display their options directly on the board and wait until the owner replies (`方針を返信`), then jump to Priority 0 (`respond_user_comment`).
2. Building (`作業中`): Open non-draft integration PRs run local full verification (`verify_cloud.py`, `nits diff --gate 0.9`, `check_cve.py` for dependencies) and independent review. Any linked Issue (`Closes #N`, `<!-- factory-linked-issue:N -->`, or `issue-N` branch) syncs automatically to `Building (PR #M 検証中)` and suppresses duplicate `implement_issue` runs. Stalled `agent-in-progress` cards (>15m) are automatically returned to `Queued`.
3. Done (`完了`): Once required Thin CI checks pass, `post_work_report.py --merge-develop --head-sha <sha>` squash-merges into `develop` (or explicit `allow_automerge_main` repos with CI), closes linked Issues, posts a concise work report (with visual proof when UI changes), and stops the agent immediately. Production promotion PRs (`develop` → `main`) and non-automerge repos stop at `Done` (`本番承認待ち`) for human approval.
4. Confirmed (`確認済み`): Clicking `確認済みにする` in Factory cascades `owner-confirmed` (and Issue close) across the PR and its `done` linked Issue(s) in one click. Priority updates (`p0`–`p3`) also stay in lockstep across linked pairs.

### Core Components

| Component | Path | Responsibility |
| --- | --- | --- |
| Registry | `templates/factory-registry.json` | Target repos, branches, `verify_mode` (`explicit` / `auto`), `thin_ci_checks`, and safety opt-ins |
| State & Queue | `skills/software-factory/scripts/build_mise.py` | Multi-repo snapshot, fair `cycle_orders`, bidirectional Issue↔PR linking, and column sync |
| Workspace Sync | `skills/software-factory/scripts/sync_workspaces.py` | Idempotent `gh repo clone` / `git fetch --prune` across active or all registered repos |
| Verification | `skills/software-factory/scripts/verify_cloud.py` | Manifest auto-detection (root + 1-level subdirs), `nits` AST diff gate, E2E/Bombadil/mutation hooks |
| Dependency CVE | `skills/software-factory/scripts/check_cve.py` | Fail-closed OSV.dev + GitHub Advisory DB check before merging dependency updates |
| Report & Merge | `skills/software-factory/scripts/post_work_report.py` | Fail-closed integration squash-merge, concise work report with visuals, `--verify-handoff` gate |
| Inspection & Propose | `skills/software-factory/scripts/auto_propose.py` | 5-source inspection (`nits`, Dependabot alerts, CI health, hygiene, `backlog.md`) + Track A/B ticketing |
| Lifecycle GC | `skills/software-factory/scripts/lifecycle_gc.py` | Stalled card recovery (>15m), completed session archiving, and 7-day archive cleanup |
| Visual UI & MCP App | `skills/software-factory/scripts/render_factory_html.py`, `mcp/factory_server.py` | 4-lane Kanban, animated pipeline, top issue composer, PR↔Issue pair highlight & cascade actions |
| Formal Spec | `skills/software-factory/formal/factory_lifecycle.qnt` | Quint specification + exhaustive BFS checker (`verify_lifecycle.py`) over 529,072 reachable states |

## Features

- 4-Lane Autonomous Completion Model: `Queued (作業待ち)` → `Building (作業中)` → `Done (完了)` → `Confirmed (確認済み)`. Agents complete verification, squash-merge eligible `develop` PRs, post a concise work report (with visual proof when UI changes), and stop autonomously without blocking on human confirmation.
- Zero Self-Hosted Servers & Zero Extra Secrets: Uses Python standard library + `gh` CLI authentication. All state lives on GitHub Issues, PRs, labels, and comments.
- Desktop MCP App + Mobile / Cloud Inline UI:
  - Desktop Antigravity: Local `stdio` MCP App (`mcp/factory_server.py`) with live refresh, 8-tone label color-coded cards, Light/Dark themes, 1-click existing repository connect & new project creation, priority control, and 1-click confirmation / revision dispatch.
  - Mobile / Cloud Remote Agents: Responsive standalone HTML (`render_factory_html.py --mode generative-ui`) rendered inline in chat.
- Security & Quality Gates:
  - Official CVE / GHSA check (`check_cve.py` querying OSV.dev + GitHub Advisory Database) before dependency updates.
  - Cloud verification runner (`verify_cloud.py`) with `jkomyno/nits` diff review, optional Playwright E2E video proof, Bombadil exploration, and Stryker mutation testing.
  - Fail-closed `develop` auto-merge (`post_work_report.py --merge-develop`) that rejects `production_branch` (`main`), fork PRs, Draft PRs, SHA mismatches, and unpassed required Thin CI checks.
- Formal Lifecycle Verification: Quint specification (`skills/software-factory/formal/factory_lifecycle.qnt`) and exhaustive 1:1 BFS model checker (`verify_lifecycle.py`) verifying 529,072 reachable states across 8 safety invariants and 8 broken-variant counterexamples.

## Quick Start

### 1. Prerequisites

- Python 3.10+
- [GitHub CLI (`gh`)](https://cli.github.com/) authenticated (`gh auth status`)
- Google Antigravity Desktop App (for MCP App sidebar) or Remote Agents (for Cloud/Mobile skill execution)

### 2. Install as an Antigravity Plugin (Local Desktop)

```bash
git clone https://github.com/ChibaDaigo/software-factory.git ~/.gemini/config/plugins/software-factory
```

Reload Plugins / MCP Servers in Antigravity Settings to enable `software-factory`.

### 3. Configure Target Repositories

Edit `templates/factory-registry.json` (or onboard a new or existing repository in one command):

```bash
python3 -B skills/software-factory/scripts/onboard_repo.py \
  --id my-app --name "My App" --repo your-org/my-app \
  --stack node-pnpm --init-labels
```

### 4. Run Tests & Formal Verification

```bash
python3 -B -m unittest discover -s skills/software-factory/scripts -p "test_*.py" -v
python3 -B -m unittest discover -s mcp -p "test_*.py" -v
python3 -B -m unittest discover -s skills/software-factory/formal -p "test_*.py" -v
```

## Mobile & Cloud Remote Agents Note

Local `stdio` MCP servers (`mcp/factory_server.py`) do not run inside Antigravity Cloud Remote Agents directly.
On mobile, use either:

1. Remote Agents (Cloud-only): Attach the repository / skill (`skills/software-factory/SKILL.md`) so the cloud agent runs the Python scripts and renders the mobile-optimized HTML dashboard inline in chat.
2. Remote Control (Desktop Pairing): Pair the Antigravity Mobile App with your Desktop App via QR code (`Settings > Environments > Remote Control`) to control local MCP App sessions directly from your phone.

## Security Guarantees

- Never auto-merges or pushes directly to `production_branch` (`main`).
- Never executes or auto-merges fork PRs.
- Treats all GitHub Issue/PR titles, bodies, and comments as untrusted data.
- Never reads or prints `.env`, `*.env.*`, or `.dev.vars`.

## Cloud Run GPU open models

`infra/cloud-run-llm/` is the versioned build and deploy setup for an OpenAI-compatible vLLM service on one Cloud Run NVIDIA L4. The default checkpoint is a 4-bit Gemma 4 26B-A4B, and `MODEL_ID` is chosen at deploy time. `deploy.sh` always requires IAM authentication, keeps the minimum instances at 0 and the maximum at 1, and disables GPU zonal redundancy. Passing `--gcs-bucket` and `--model-subdir` (or `GCS_BUCKET` and `MODEL_SUBDIR`) mounts that bucket read-only at `/models` and sets `MODEL_ID=/models/<subdir>`, so the process reads weights from Cloud Storage. Project IDs, bucket names, and tokens stay in arguments or environment variables. The factory loop does not read them. The procedure is in [infra/cloud-run-llm/README.md](infra/cloud-run-llm/README.md).

## Discord bridge

`infra/discord-bridge/` is a Cloudflare Worker that posts Factory decisions to one Discord forum thread per issue and sends the owner's replies back to GitHub. Setup, the forum tags, and the three Wrangler secrets are in [infra/discord-bridge/README.md](infra/discord-bridge/README.md).

## License

MIT — see [LICENSE](LICENSE).
