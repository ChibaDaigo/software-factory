# Software Factory

Zero-server, zero-secret multi-repository autonomous development loop and visual control plane built for Google Antigravity, GitHub (`gh` CLI), and Quint formal verification.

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

## License

MIT — see [LICENSE](LICENSE).
