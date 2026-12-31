#!/usr/bin/env python3
"""Check official CVE / GHSA advisories (OSV.dev + GitHub Advisory DB) for a package version.

Zero external dependencies, zero extra secrets, fail-closed on lookup failure or known advisories.
"""
import argparse
import http.client
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True

OSV_API_URL = "https://api.osv.dev/v1/query"

OSV_ECOSYSTEM_MAP = {
    "npm": "npm",
    "node": "npm",
    "pnpm": "npm",
    "github-actions": "GitHub Actions",
    "github actions": "GitHub Actions",
    "actions": "GitHub Actions",
    "pypi": "PyPI",
    "python": "PyPI",
    "pip": "PyPI",
    "crates.io": "crates.io",
    "cargo": "crates.io",
    "rust": "crates.io",
    "go": "Go",
    "golang": "Go",
}

GHSA_ECOSYSTEM_MAP = {
    "npm": "npm",
    "GitHub Actions": "actions",
    "PyPI": "pip",
    "crates.io": "rust",
    "Go": "go",
}

BUMP_TITLE_RE = re.compile(
    r"bump\s+(?:the\s+\S+\s+group\s+with\s+)?([^\s]+)\s+from\s+v?([0-9A-Za-z._-]+)\s+to\s+v?([0-9A-Za-z._-]+)",
    re.I,
)


def normalize_ecosystem(raw):
    key = (raw or "").strip().lower()
    if key not in OSV_ECOSYSTEM_MAP:
        raise ValueError(f"未対応の ecosystem です: {raw}（対応: npm, actions, pypi, cargo, go）")
    return OSV_ECOSYSTEM_MAP[key]


def parse_dependabot_bump(title):
    match = BUMP_TITLE_RE.search(title or "")
    if not match:
        return None
    return {"package": match.group(1), "from_version": match.group(2), "to_version": match.group(3)}


def _extract_osv_fixed_versions(vuln):
    fixed = []
    for aff in vuln.get("affected") or []:
        for rng in aff.get("ranges") or []:
            for ev in rng.get("events") or []:
                val = ev.get("fixed")
                if val and val not in fixed:
                    fixed.append(str(val))
    return fixed


def query_osv(ecosystem, package, version, timeout=15, opener=None):
    payload = json.dumps({
        "version": version,
        "package": {"name": package, "ecosystem": ecosystem},
    }).encode("utf-8")
    req = urllib.request.Request(
        OSV_API_URL,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "agent-utils-factory-cve-check"},
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    advisories = []
    for vuln in data.get("vulns") or []:
        aliases = [str(a) for a in (vuln.get("aliases") or [])]
        cve = next((a for a in aliases if a.startswith("CVE-")), "")
        vid = cve or str(vuln.get("id") or "")
        advisories.append({
            "source": "osv",
            "id": vid,
            "ghsa_id": str(vuln.get("id") or ""),
            "aliases": aliases,
            "summary": str(vuln.get("summary") or vuln.get("details") or "")[:180],
            "fixed_versions": _extract_osv_fixed_versions(vuln),
        })
    return advisories


def query_ghsa(ecosystem, package, version, timeout=15, runner=None):
    gh_eco = GHSA_ECOSYSTEM_MAP.get(ecosystem)
    if not gh_eco:
        return []
    affects = f"{package}@{version}"
    qs = urllib.parse.urlencode({"ecosystem": gh_eco, "affects": affects, "per_page": 20})
    exec_fn = runner or subprocess.run
    proc = exec_fn(
        ["gh", "api", f"/advisories?{qs}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"GitHub Advisory API 失敗: {proc.stderr.strip()}")
    items = json.loads(proc.stdout or "[]")
    advisories = []
    for adv in items or []:
        fixed = []
        for vuln in adv.get("vulnerabilities") or []:
            fpv = vuln.get("first_patched_version")
            if fpv and str(fpv) not in fixed:
                fixed.append(str(fpv))
        advisories.append({
            "source": "ghsa",
            "id": str(adv.get("cve_id") or adv.get("ghsa_id") or ""),
            "ghsa_id": str(adv.get("ghsa_id") or ""),
            "severity": str(adv.get("severity") or ""),
            "summary": str(adv.get("summary") or "")[:180],
            "fixed_versions": fixed,
        })
    return advisories


def check_package_cves(ecosystem, package, version, osv_opener=None, gh_runner=None):
    eco = normalize_ecosystem(ecosystem)
    pkg = (package or "").strip()
    ver = (version or "").strip().lstrip("vV")
    if not pkg or not ver:
        raise ValueError("package と version は空でない文字列を指定する")

    sources_checked = []
    errors = []
    combined = {}

    try:
        for adv in query_osv(eco, pkg, ver, opener=osv_opener):
            key = adv["id"] or adv["ghsa_id"]
            combined[key] = adv
        sources_checked.append("osv.dev")
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError) as err:
        errors.append(f"osv.dev: {err}")

    try:
        for adv in query_ghsa(eco, pkg, ver, runner=gh_runner):
            key = adv["id"] or adv["ghsa_id"]
            if key not in combined:
                combined[key] = adv
        sources_checked.append("github-advisories")
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError, RuntimeError) as err:
        errors.append(f"github-advisories: {err}")

    advisories = list(combined.values())
    # Fail-closed: safe only when at least one official source succeeded and zero advisories affect this version.
    safe = bool(sources_checked) and len(advisories) == 0
    return {
        "safe": safe,
        "ecosystem": eco,
        "package": pkg,
        "version": ver,
        "advisory_count": len(advisories),
        "advisories": advisories,
        "sources_checked": sources_checked,
        "errors": errors,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify a dependency version against official OSV.dev and GitHub Advisory DB.")
    parser.add_argument("--ecosystem", required=True, help="Ecosystem: npm, actions, pypi, cargo, go")
    parser.add_argument("--package", help="Package name (e.g. zod or pnpm/action-setup)")
    parser.add_argument("--version", help="Target version (e.g. 6.1.1)")
    parser.add_argument("--dependabot-title", help="Optional Dependabot PR title to parse package and target version")
    args = parser.parse_args(argv)

    pkg = args.package
    ver = args.version
    if args.dependabot_title and (not pkg or not ver):
        parsed = parse_dependabot_bump(args.dependabot_title)
        if not parsed:
            print(json.dumps({"safe": False, "errors": ["Dependabot タイトルからパッケージとバージョンを抽出できませんでした"]}, ensure_ascii=False))
            return 2
        pkg = pkg or parsed["package"]
        ver = ver or parsed["to_version"]

    result = check_package_cves(args.ecosystem, pkg, ver)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["safe"] else 1


if __name__ == "__main__":
    sys.exit(main())
