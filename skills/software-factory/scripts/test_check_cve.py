#!/usr/bin/env python3
"""Unit tests for skills/software-factory/scripts/check_cve.py."""
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_cve  # noqa: E402


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class CheckCveTests(unittest.TestCase):
    def test_parses_dependabot_title_and_returns_safe_when_official_sources_clean(self):
        parsed = check_cve.parse_dependabot_bump("Bump pnpm/action-setup from 6.0.10 to 6.1.1")
        self.assertEqual(parsed, {"package": "pnpm/action-setup", "from_version": "6.0.10", "to_version": "6.1.1"})

        def ok_osv(req, timeout=15):
            return _FakeResponse(b'{"vulns": []}')

        def ok_gh(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

        res = check_cve.check_package_cves("actions", "pnpm/action-setup", "6.1.1", osv_opener=ok_osv, gh_runner=ok_gh)
        self.assertTrue(res["safe"])
        self.assertEqual(res["advisory_count"], 0)
        self.assertEqual(res["sources_checked"], ["osv.dev", "github-advisories"])

    def test_blocks_version_when_cve_found_in_osv_or_ghsa(self):
        def vuln_osv(req, timeout=15):
            payload = {
                "vulns": [
                    {
                        "id": "GHSA-xxxx-yyyy-zzzz",
                        "aliases": ["CVE-2026-99999"],
                        "summary": "Prototype pollution",
                        "affected": [{"ranges": [{"events": [{"introduced": "0"}, {"fixed": "2.1.0"}]}]}],
                    }
                ]
            }
            return _FakeResponse(json.dumps(payload).encode("utf-8"))

        def ok_gh(argv, **kwargs):
            gh_payload = [
                {
                    "ghsa_id": "GHSA-xxxx-yyyy-zzzz",
                    "cve_id": "CVE-2026-99999",
                    "severity": "high",
                    "summary": "Duplicate advisory in GHSA",
                    "vulnerabilities": [{"first_patched_version": "2.1.0"}],
                },
                {
                    "ghsa_id": "GHSA-aaaa-bbbb-cccc",
                    "cve_id": "CVE-2026-88888",
                    "severity": "medium",
                    "summary": "GHSA only advisory",
                    "vulnerabilities": [{"first_patched_version": "2.2.0"}],
                },
            ]
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(gh_payload), stderr="")

        res = check_cve.check_package_cves("npm", "demo-pkg", "2.0.5", osv_opener=vuln_osv, gh_runner=ok_gh)
        self.assertFalse(res["safe"])
        self.assertEqual(res["advisory_count"], 2)
        ids = {a["id"]: a["fixed_versions"] for a in res["advisories"]}
        self.assertEqual(ids, {"CVE-2026-99999": ["2.1.0"], "CVE-2026-88888": ["2.2.0"]})

    def test_fails_closed_when_all_official_advisory_sources_fail(self):
        def fail_osv(req, timeout=15):
            raise urllib.error.URLError("offline")

        def fail_gh(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="network error")

        res = check_cve.check_package_cves("npm", "zod", "4.6.7", osv_opener=fail_osv, gh_runner=fail_gh)
        self.assertFalse(res["safe"])
        self.assertEqual(res["sources_checked"], [])
        self.assertEqual(len(res["errors"]), 2)


if __name__ == "__main__":
    unittest.main()
