#!/usr/bin/env python3
"""Generic multi-repo cloud verification runner producing structured JSON proof and video evidence paths."""
import argparse
import glob
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True


def resolve_root(override=None):
    if override:
        return Path(override).resolve()
    env_root = os.environ.get("AGENT_UTILS_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return Path(__file__).resolve().parents[3]


def load_repo_config(root, repo_id, registry_path=None):
    path = Path(registry_path) if registry_path else root / "templates" / "factory-registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    for entry in registry.get("repos", []):
        if entry.get("id") == repo_id:
            return entry
    raise SystemExit(f"factory-registry.json に repo_id が見つからない: {repo_id}")


def tail_lines(text, max_lines=20, max_chars=2000):
    lines = (text or "").splitlines()
    clipped = "\n".join(lines[-max_lines:])
    if len(clipped) > max_chars:
        clipped = clipped[-max_chars:]
    return clipped


def find_proof_files(workdir, patterns):
    found = []
    base = Path(workdir).resolve()
    for pattern in patterns or []:
        for match in sorted(glob.glob(str(base / pattern), recursive=True)):
            try:
                rel = Path(match).resolve().relative_to(base).as_posix()
            except ValueError:
                continue
            if rel not in found:
                found.append(rel)
    return found


NITS_PINNED_SPEC = "git+https://github.com/jkomyno/nits.git@67c94b9f76054375f37b2df8e624a2f4d48ec0cc"
NPM_DEFAULT_TEST_STUB = 'echo "Error: no test specified" && exit 1'
IGNORED_SUBDIRS = {
    "node_modules",
    "dist",
    "build",
    "target",
    "vendor",
    "docs",
    "images",
    "articles",
    "books",
    "tmp",
    "__pycache__",
}


def _iter_one_level_subdirs(base):
    if not base.is_dir():
        return []
    dirs = []
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if child.name.startswith(".") or child.name in IGNORED_SUBDIRS or child.is_symlink():
            continue
        if child.is_dir():
            dirs.append(child)
    return dirs


def _has_dir_code_manifest(target_dir):
    return (
        (target_dir / "checks" / "run.sh").is_file()
        or (target_dir / "Cargo.toml").is_file()
        or (target_dir / "package.json").is_file()
        or (target_dir / "pyproject.toml").is_file()
        or (target_dir / "pytest.ini").is_file()
        or any(target_dir.glob("test_*.py"))
        or ((target_dir / "tests").is_dir() and any((target_dir / "tests").rglob("test_*.py")))
    )


def has_code_manifest(workdir):
    """Return True if repo root or a safe 1-level child app directory has a recognized code/test manifest."""
    base = Path(workdir).resolve()
    if _has_dir_code_manifest(base):
        return True
    return any(_has_dir_code_manifest(sub) for sub in _iter_one_level_subdirs(base))


def _detect_dir_commands(target_dir, rel_prefix=""):
    commands = []
    quoted_rel = shlex.quote(rel_prefix) if rel_prefix else ""

    def _add(cmd):
        if cmd not in commands:
            commands.append(cmd)

    if (target_dir / "checks" / "run.sh").is_file():
        script_path = shlex.quote(f"{rel_prefix}/checks/run.sh") if rel_prefix else "checks/run.sh"
        _add(f"bash {script_path}")

    if (target_dir / "Cargo.toml").is_file():
        if rel_prefix:
            manifest = shlex.quote(f"{rel_prefix}/Cargo.toml")
            _add(f"cargo fmt --manifest-path {manifest} --check")
            _add(f"cargo clippy --manifest-path {manifest} --all-targets -- -D warnings")
            _add(f"cargo test --manifest-path {manifest}")
        else:
            _add("cargo fmt --check")
            _add("cargo clippy --all-targets -- -D warnings")
            _add("cargo test")

    pkg_json = target_dir / "package.json"
    if pkg_json.is_file():
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            raise ValueError(f"package.json の読込・解析に失敗しました ({pkg_json}): {err}") from err
        if not isinstance(pkg, dict):
            raise ValueError(f"package.json の最上位が JSON オブジェクトではありません: {pkg_json}")
        scripts = pkg.get("scripts")
        if isinstance(scripts, dict):
            if (target_dir / "pnpm-lock.yaml").is_file():
                runner = f"pnpm --dir {quoted_rel}" if quoted_rel else "pnpm"
            elif (target_dir / "yarn.lock").is_file():
                runner = f"yarn --cwd {quoted_rel}" if quoted_rel else "yarn"
            else:
                runner = f"npm --prefix {quoted_rel} run" if quoted_rel else "npm run"
            for script_name in ("lint", "typecheck", "test", "build"):
                val = scripts.get(script_name)
                if not isinstance(val, str) or not val.strip():
                    continue
                if script_name == "test" and val.strip() == NPM_DEFAULT_TEST_STUB:
                    continue
                _add(f"{runner} {script_name}")

    pyproject = target_dir / "pyproject.toml"
    uses_pytest = (target_dir / "pytest.ini").is_file()
    if not uses_pytest and pyproject.is_file():
        try:
            uses_pytest = "[tool.pytest" in pyproject.read_text(encoding="utf-8")
        except OSError:
            uses_pytest = False
    has_py_tests = (
        uses_pytest
        or pyproject.is_file()
        or any(target_dir.glob("test_*.py"))
        or ((target_dir / "tests").is_dir() and any((target_dir / "tests").rglob("test_*.py")))
    )
    if has_py_tests:
        if uses_pytest and shutil.which("pytest"):
            _add(f"pytest {quoted_rel}" if quoted_rel else "pytest")
        else:
            _add(f"python3 -m unittest discover -s {quoted_rel}" if quoted_rel else "python3 -m unittest discover")

    return commands


def detect_verify_commands(workdir):
    """Deterministically detect runnable verification commands from repo root or 1-level app subdirs."""
    base = Path(workdir).resolve()
    commands = _detect_dir_commands(base)
    if commands or _has_dir_code_manifest(base):
        return commands
    for sub in _iter_one_level_subdirs(base):
        for cmd in _detect_dir_commands(sub, rel_prefix=sub.name):
            if cmd not in commands:
                commands.append(cmd)
    return commands


def resolve_nits_argv(which_fn=None):
    lookup = which_fn or shutil.which
    if lookup("nits"):
        return ["nits"]
    if lookup("uvx"):
        return ["uvx", "--from", NITS_PINNED_SPEC, "nits"]
    return None


def ref_exists(workdir, ref, runner=None):
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        ["git", "-C", str(workdir), "rev-parse", "--verify", "--quiet", ref],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    return proc.returncode == 0


def run_nits_diff(workdir, base_ref=None, gate_precision=0.9, timeout_seconds=120, which_fn=None, runner=None):
    base_cmd = resolve_nits_argv(which_fn=which_fn)
    if base_cmd is None:
        return {
            "status": "skipped",
            "passed": True,
            "reason": "nits と uvx のどちらも PATH に無いためスキップ",
            "total": 0,
            "reports": [],
        }

    exec_fn = runner or subprocess.run
    effective_base = base_ref if (base_ref and ref_exists(workdir, base_ref, runner=exec_fn)) else "HEAD"
    argv = [
        *base_cmd,
        "diff",
        "--cwd", str(Path(workdir).resolve()),
        "--base", effective_base,
        "--gate", str(gate_precision),
        "--json",
    ]
    step_start = time.monotonic()
    try:
        proc = exec_fn(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
        )
        rc = proc.returncode
        out = proc.stdout or ""
        err = tail_lines(proc.stderr)
    except subprocess.TimeoutExpired:
        return {
            "status": "failed",
            "passed": False,
            "exit_code": 124,
            "base_ref": effective_base,
            "gate_precision": gate_precision,
            "duration_ms": int((time.monotonic() - step_start) * 1000),
            "stderr_tail": f"Timed out after {timeout_seconds}s",
            "total": 0,
            "reports": [],
        }

    duration_ms = int((time.monotonic() - step_start) * 1000)
    parsed = {}
    try:
        parsed = json.loads(out) if out.strip() else {}
    except json.JSONDecodeError:
        parsed = {}

    passed = rc == 0
    return {
        "status": "passed" if passed else "failed",
        "passed": passed,
        "exit_code": rc,
        "base_ref": effective_base,
        "gate_precision": gate_precision,
        "duration_ms": duration_ms,
        "total": int(parsed.get("total", 0)) if isinstance(parsed, dict) else 0,
        "reports": parsed.get("reports", []) if isinstance(parsed, dict) else [],
        "stderr_tail": err,
    }


def run_verification(workdir, commands, proof_globs=None, timeout_seconds=600, fail_fast=True):
    started = time.monotonic()
    results = []
    all_passed = True

    for command in commands:
        step_start = time.monotonic()
        try:
            proc = subprocess.run(
                ["bash", "-lc", command],
                cwd=str(workdir),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout_seconds,
            )
            rc = proc.returncode
            out = tail_lines(proc.stdout)
            err = tail_lines(proc.stderr)
        except subprocess.TimeoutExpired:
            rc = 124
            out = ""
            err = f"Timed out after {timeout_seconds}s"
        duration_ms = int((time.monotonic() - step_start) * 1000)
        passed = rc == 0
        results.append({
            "command": command,
            "passed": passed,
            "exit_code": rc,
            "duration_ms": duration_ms,
            "stdout_tail": out,
            "stderr_tail": err,
        })
        if not passed:
            all_passed = False
            if fail_fast:
                break

    proof_files = find_proof_files(workdir, proof_globs)
    return {
        "workdir": str(Path(workdir).resolve()),
        "passed": all_passed,
        "total_duration_ms": int((time.monotonic() - started) * 1000),
        "steps_executed": len(results),
        "steps_planned": len(commands),
        "steps": results,
        "proof_artifacts": proof_files,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run registered verification commands for a Factory repo.")
    parser.add_argument("--root", help="agent-utils root override")
    parser.add_argument("--registry", help="Custom factory-registry.json path")
    parser.add_argument("--repo-id", help="Registered repo id from factory-registry.json")
    parser.add_argument("--workdir", required=True, help="Target repository working directory")
    parser.add_argument("--include-ui", action="store_true", help="Also run ui_verify_commands")
    parser.add_argument("--include-e2e-proof", action="store_true", help="Also run e2e_proof_commands with video proof recording")
    parser.add_argument("--include-bombadil", action="store_true", help="Also run bombadil_commands property-based browser exploration")
    parser.add_argument("--include-mutation", action="store_true", help="Also run scoped mutation_commands (e.g. stryker-js on auth/billing)")
    parser.add_argument("--skip-nits", action="store_true", help="Skip local AST diff hygiene review via jkomyno/nits")
    parser.add_argument("--auto-detect", action="store_true", help="Auto-detect verification commands from repo manifests")
    parser.add_argument("--nits-base", help="Override git base ref for nits diff")
    parser.add_argument("--continue-on-error", action="store_true", help="Run all commands even after a failure")
    parser.add_argument("--timeout", type=int, default=600, help="Per-command timeout seconds")
    parser.add_argument("--output", help="Write JSON verification report to path")
    args = parser.parse_args(argv)

    if not args.repo_id:
        raise SystemExit("--repo-id を指定する")
    if not Path(args.workdir).is_dir():
        raise SystemExit(f"workdir が存在しません: {args.workdir}")
    cfg = load_repo_config(resolve_root(args.root), args.repo_id, args.registry)
    explicit_commands = list(cfg.get("verify_commands", []))
    use_auto = bool(args.auto_detect) or (cfg.get("verify_mode") == "auto" and not explicit_commands)
    verify_mode = "auto" if use_auto else "explicit"
    detected_commands = None
    if use_auto:
        try:
            detected_commands = detect_verify_commands(args.workdir)
        except ValueError as err:
            raise SystemExit(str(err)) from err
        commands = list(detected_commands)
    else:
        commands = explicit_commands
    if args.include_ui:
        commands.extend(cfg.get("ui_verify_commands", []))
    if args.include_e2e_proof:
        commands.extend(cfg.get("e2e_proof_commands", []))
    if args.include_bombadil:
        commands.extend(cfg.get("bombadil_commands", []))
    if args.include_mutation:
        commands.extend(cfg.get("mutation_commands", []))

    report = run_verification(
        args.workdir,
        commands,
        proof_globs=cfg.get("proof_globs", []),
        timeout_seconds=args.timeout,
        fail_fast=not args.continue_on_error,
    )
    report["verify_mode"] = verify_mode
    if detected_commands is not None:
        report["detected_commands"] = detected_commands
    nits_cfg = cfg.get("nits_review") or {}
    if not args.skip_nits and nits_cfg.get("enabled"):
        nits_result = run_nits_diff(
            args.workdir,
            base_ref=args.nits_base or nits_cfg.get("base_ref"),
            gate_precision=float(nits_cfg.get("gate_precision", 0.9)),
        )
        report["nits_review"] = nits_result
        if not nits_result.get("passed", True):
            report["passed"] = False
    report["repo_id"] = cfg["id"]
    report["repo"] = cfg["repo"]
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
