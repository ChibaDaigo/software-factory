#!/usr/bin/env python3
"""Cloud Run receiver for Cloud Billing Budget Pub/Sub alerts.

When gross monthly spend reaches or exceeds BUDGET_CAP_USD (default 30.0,
leaving headroom inside a $40 monthly credit), unlinks the project's billing
account so no billable Cloud Run GPU or other resources can accrue charges.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)


def _get_config() -> tuple[str, float]:
    project_id = os.environ.get("TARGET_PROJECT_ID", "").strip()
    if not project_id:
        raise RuntimeError("TARGET_PROJECT_ID is required")
    cap_raw = os.environ.get("BUDGET_CAP", "4000.0").strip()
    cap = float(cap_raw)
    if cap <= 0:
        raise RuntimeError("BUDGET_CAP must be positive")
    return project_id, cap


def _get_access_token() -> str:
    req = urllib.request.Request(
        METADATA_TOKEN_URL,
        headers={"Metadata-Flavor": "Google"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    token = data.get("access_token", "")
    if not token:
        raise RuntimeError("Failed to obtain metadata access token")
    return str(token)


def _is_billing_enabled(project_id: str, token: str) -> bool:
    url = f"https://cloudbilling.googleapis.com/v1/projects/{project_id}/billingInfo"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        info = json.loads(resp.read().decode("utf-8"))
    return bool(info.get("billingEnabled", False))


def _disable_billing(project_id: str, token: str) -> dict[str, object]:
    url = f"https://cloudbilling.googleapis.com/v1/projects/{project_id}/billingInfo"
    body = json.dumps({"billingAccountName": ""}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def handle_budget_payload(payload: dict[str, object], project_id: str, cap_usd: float) -> dict[str, object]:
    cost_raw = payload.get("costAmount")
    budget_raw = payload.get("budgetAmount")
    if cost_raw is None:
        return {"action": "ignored", "reason": "missing_costAmount"}
    cost_amount = float(cost_raw)
    budget_amount = float(budget_raw) if budget_raw is not None else cap_usd
    effective_cap = min(cap_usd, budget_amount)

    if cost_amount < effective_cap:
        return {
            "action": "noop",
            "costAmount": cost_amount,
            "cap": effective_cap,
        }

    token = _get_access_token()
    if not _is_billing_enabled(project_id, token):
        return {
            "action": "already_disabled",
            "costAmount": cost_amount,
            "cap": effective_cap,
        }

    _disable_billing(project_id, token)
    return {
        "action": "billing_disabled",
        "project": project_id,
        "costAmount": cost_amount,
        "cap": effective_cap,
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            envelope = json.loads(raw.decode("utf-8"))
            msg = envelope.get("message")
            if not isinstance(msg, dict) or "data" not in msg:
                self._send_json(400, {"error": "invalid_pubsub_envelope"})
                return
            decoded = base64.b64decode(msg["data"]).decode("utf-8")
            payload = json.loads(decoded)
            if not isinstance(payload, dict):
                self._send_json(400, {"error": "invalid_budget_payload"})
                return
            project_id, cap_usd = _get_config()
            result = handle_budget_payload(payload, project_id, cap_usd)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            self._send_json(200, result)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": f"bad_request: {type(exc).__name__}"})
        except urllib.error.HTTPError as exc:
            print(json.dumps({"error": "gcp_api_error", "status": exc.code}), flush=True)
            self._send_json(500, {"error": "gcp_api_error", "status": exc.code})
        except Exception as exc:
            print(json.dumps({"error": type(exc).__name__}), flush=True)
            self._send_json(500, {"error": type(exc).__name__})

    def _send_json(self, status: int, body: dict[str, object]) -> None:
        encoded = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), Handler)
    print(json.dumps({"status": "listening", "port": port}), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
