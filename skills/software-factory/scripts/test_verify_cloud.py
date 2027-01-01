#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/verify_cloud.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_cloud  # noqa: E402


class VerifyCloudTests(unittest.TestCase):
    def test_runs_commands_collects_proof_artifacts_and_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            video_dir = root / "apps/frontend/test-results/login"
            video_dir.mkdir(parents=True)
            (video_dir / "proof.mp4").write_bytes(b"mp4-stub")

            report = verify_cloud.run_verification(
                root,
                ["echo step1-ok", "echo step2-ok"],
                proof_globs=["apps/frontend/test-results/**/*.mp4"],
            )
            self.assertTrue(report["passed"])
            self.assertEqual(report["steps_executed"], 2)
            self.assertEqual(report["proof_artifacts"], ["apps/frontend/test-results/login/proof.mp4"])

    def test_fail_fast_stops_on_first_failing_command_and_reports_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = verify_cloud.run_verification(
                tmp,
                ["echo ok", "exit 7", "echo should-not-run"],
                fail_fast=True,
            )
            self.assertFalse(report["passed"])
            self.assertEqual(report["steps_executed"], 2)
            self.assertEqual(report["steps_planned"], 3)
            self.assertEqual(report["steps"][1]["exit_code"], 7)

    def test_continue_on_error_runs_remaining_steps_and_still_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = verify_cloud.run_verification(
                tmp,
                ["exit 2", "echo second-ran"],
                fail_fast=False,
            )
            self.assertFalse(report["passed"])
            self.assertEqual(report["steps_executed"], 2)
            self.assertEqual(report["steps"][1]["stdout_tail"], "second-ran")

    def test_ignores_proof_symlinks_pointing_outside_workdir(self):
        with tempfile.TemporaryDirectory() as outer, tempfile.TemporaryDirectory() as tmp:
            outside = Path(outer) / "secret.mp4"
            outside.write_bytes(b"outside")
            root = Path(tmp)
            proof_dir = root / "proofs"
            proof_dir.mkdir()
            (proof_dir / "escape.mp4").symlink_to(outside)
            (proof_dir / "inside.mp4").write_bytes(b"inside")

            found = verify_cloud.find_proof_files(root, ["proofs/**/*.mp4"])
            self.assertEqual(found, ["proofs/inside.mp4"])

    def test_nits_diff_reports_skipped_passed_and_failed_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            skipped = verify_cloud.run_nits_diff(tmp, which_fn=lambda _: None)
            self.assertEqual(skipped["status"], "skipped")
            self.assertTrue(skipped["passed"])

            seen_argv = []

            def fake_runner_fail(argv, **kwargs):
                seen_argv.append(argv)
                if argv[0] == "git":
                    return subprocess.CompletedProcess(argv, 0)
                payload = {"total": 1, "reports": [{"path": "src/a.ts", "findings": [{"rule": "config_fallback", "precision": 0.95}]}]}
                return subprocess.CompletedProcess(argv, 1, stdout=json.dumps(payload), stderr="")

            failed = verify_cloud.run_nits_diff(
                tmp,
                base_ref="origin/develop",
                gate_precision=0.9,
                which_fn=lambda name: "/usr/bin/nits" if name == "nits" else None,
                runner=fake_runner_fail,
            )
            self.assertEqual(failed["status"], "failed")
            self.assertFalse(failed["passed"])
            self.assertEqual(failed["total"], 1)
            self.assertEqual(failed["base_ref"], "origin/develop")
            self.assertIn("--gate", seen_argv[-1])

            def fake_runner_pass(argv, **kwargs):
                if argv[0] == "git":
                    return subprocess.CompletedProcess(argv, 1)
                return subprocess.CompletedProcess(argv, 0, stdout='{"total": 0, "reports": []}', stderr="")

            passed = verify_cloud.run_nits_diff(
                tmp,
                base_ref="origin/missing",
                gate_precision=0.9,
                which_fn=lambda name: "/usr/bin/uvx" if name == "uvx" else None,
                runner=fake_runner_pass,
            )
            self.assertEqual(passed["status"], "passed")
            self.assertTrue(passed["passed"])
            self.assertEqual(passed["base_ref"], "HEAD")

    def test_nits_diff_handles_timeout_and_cli_skip_nits(self):
        with tempfile.TemporaryDirectory() as tmp:
            def timeout_runner(argv, **kwargs):
                if argv[0] == "git":
                    return subprocess.CompletedProcess(argv, 0)
                raise subprocess.TimeoutExpired(argv, 1)

            timed_out = verify_cloud.run_nits_diff(
                tmp,
                base_ref="HEAD",
                timeout_seconds=1,
                which_fn=lambda name: "/usr/bin/nits" if name == "nits" else None,
                runner=timeout_runner,
            )
            self.assertEqual(timed_out["status"], "failed")
            self.assertFalse(timed_out["passed"])
            self.assertEqual(timed_out["exit_code"], 124)

            registry = Path(tmp) / "reg.json"
            registry.write_text(json.dumps({
                "repos": [{
                    "id": "demo",
                    "repo": "example/demo",
                    "verify_commands": ["echo ok"],
                    "nits_review": {"enabled": True, "gate_precision": 0.9, "base_ref": "HEAD"},
                }]
            }), encoding="utf-8")
            out_json = Path(tmp) / "report.json"
            rc = verify_cloud.main(["--registry", str(registry), "--repo-id", "demo", "--workdir", tmp, "--skip-nits", "--output", str(out_json)])
            self.assertEqual(rc, 0)
            saved = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertNotIn("nits_review", saved)

    def test_include_mutation_appends_scoped_mutation_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry = Path(tmp) / "reg.json"
            registry.write_text(json.dumps({
                "repos": [{
                    "id": "demo",
                    "repo": "example/demo",
                    "verify_commands": ["echo base-ok"],
                    "mutation_commands": ["echo mutation-ok"],
                }]
            }), encoding="utf-8")
            out_json = Path(tmp) / "mutation.json"
            rc = verify_cloud.main([
                "--registry", str(registry), "--repo-id", "demo", "--workdir", tmp,
                "--include-mutation", "--skip-nits", "--output", str(out_json),
            ])
            self.assertEqual(rc, 0)
            saved = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(saved["steps_executed"], 2)
            self.assertEqual(saved["steps"][1]["stdout_tail"], "mutation-ok")

    def test_auto_detect_verify_commands_handles_empty_stub_node_rust_and_python_repos(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# New Repo\n", encoding="utf-8")
            self.assertEqual(verify_cloud.detect_verify_commands(root), [])

            (root / "package.json").write_text(
                json.dumps({
                    "name": "docs-repo",
                    "scripts": {"test": 'echo "Error: no test specified" && exit 1'},
                }),
                encoding="utf-8",
            )
            self.assertEqual(verify_cloud.detect_verify_commands(root), [])

            (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (root / "package.json").write_text(
                json.dumps({
                    "name": "app",
                    "scripts": {"lint": "biome ci .", "typecheck": "tsc --noEmit", "test": "vitest run"},
                }),
                encoding="utf-8",
            )
            self.assertEqual(
                verify_cloud.detect_verify_commands(root),
                ["pnpm lint", "pnpm typecheck", "pnpm test"],
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Cargo.toml").write_text('[package]\nname = "ext"\n', encoding="utf-8")
            self.assertEqual(
                verify_cloud.detect_verify_commands(root),
                ["cargo fmt --check", "cargo clippy --all-targets -- -D warnings", "cargo test"],
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "test_sample.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n",
                encoding="utf-8",
            )
            self.assertEqual(
                verify_cloud.detect_verify_commands(root),
                ["python3 -m unittest discover"],
            )
            registry = root / "reg.json"
            registry.write_text(json.dumps({
                "repos": [{
                    "id": "py-auto",
                    "repo": "example/py-auto",
                    "verify_mode": "auto",
                    "verify_commands": [],
                }]
            }), encoding="utf-8")
            out_json = root / "auto_report.json"
            rc = verify_cloud.main([
                "--registry", str(registry), "--repo-id", "py-auto", "--workdir", str(root),
                "--skip-nits", "--output", str(out_json),
            ])
            self.assertEqual(rc, 0)
            saved = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(saved["verify_mode"], "auto")
            self.assertEqual(saved["detected_commands"], ["python3 -m unittest discover"])
            self.assertEqual(saved["steps_executed"], 1)

            bad_pkg_dir = root / "bad-pkg"
            bad_pkg_dir.mkdir()
            (bad_pkg_dir / "package.json").write_text("{not-json", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_cloud.detect_verify_commands(bad_pkg_dir)
            with self.assertRaises(SystemExit):
                verify_cloud.main(["--registry", str(registry), "--repo-id", "py-auto", "--workdir", str(root / "missing-dir"), "--skip-nits"])


if __name__ == "__main__":
    unittest.main()
