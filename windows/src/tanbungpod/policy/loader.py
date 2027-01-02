"""YAML policy loader validated against protocol/policy/policy.schema.json."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from tanbungpod.contracts import PolicyDocument, validate_against_schema


class PolicyLoadError(RuntimeError):
    """Raised when policy YAML cannot be parsed or fails schema validation (fail-closed)."""

    code = "POLICY_DENIED"


def load_policy_file(
    path: Path, *, protocol_dir: Path | None = None
) -> PolicyDocument:
    """Load and validate a YAML policy file against protocol/policy/policy.schema.json."""
    target = Path(path)
    try:
        raw_text = target.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (OSError, yaml.YAMLError) as exc:
        raise PolicyLoadError(f"failed to read policy YAML '{target}': {exc}") from exc

    if not isinstance(data, dict):
        raise PolicyLoadError(f"policy YAML must be a mapping: '{target}'")

    try:
        validate_against_schema(
            data, "policy/policy.schema.json", protocol_dir=protocol_dir
        )
        return PolicyDocument.model_validate(data)
    except Exception as exc:
        raise PolicyLoadError(f"policy schema validation failed: {exc}") from exc


def build_default_v0_policy() -> PolicyDocument:
    """Return a deny-by-default v0 baseline policy when no local policy.yaml exists yet."""
    raw: dict[str, Any] = {
        "apiVersion": "tanbungpod.policy/v1",
        "revision": 1,
        "defaults": {
            "decision": "deny",
            "maxRetries": 3,
            "approvalTtlSeconds": 300,
            "retryBackoffSeconds": [2, 8, 30],
        },
        "services": {
            "v0-device-write": {
                "actions": {
                    "act": {"decision": "approve", "note": "v0 device writes always require owner approval"},
                }
            },
            "v0-web-write": {
                "actions": {
                    "act": {"decision": "approve", "note": "v0 web writes always require owner approval"},
                }
            },
            "example-finance": {
                "appGuard": {
                    "mode": "block_all_tools",
                    "note": "finance apps are never read or automated",
                },
                "actions": {
                    "login": {"decision": "human_only"},
                    "read": {"decision": "deny"},
                    "pay": {"decision": "deny"},
                },
            },
            "example-identity": {
                "actions": {
                    "authenticate": {"decision": "human_only"},
                },
                "onBlock": "human_handoff",
            },
        },
        "protectedApps": [
            {
                "package": "com.example.bank",
                "label": "Example Bank App",
                "mode": "block_all_tools",
            },
            {
                "package": "com.example.finance",
                "label": "Example Finance App",
                "mode": "block_all_tools",
            },
            {
                "package": "com.example.authenticator",
                "label": "Example Authenticator App",
                "mode": "human_only",
            },
        ],
        "tenants": {
            "antigravity-cli": {
                "scopes": [
                    "read",
                    "job:write",
                    "device:lease",
                    "device:read",
                    "device:act",
                    "web:read",
                    "web:act",
                    "audit:read",
                ],
                "maxCallsPerHour": 120,
                "note": "v0 local home host",
            },
            "antigravity-cli-corp": {
                "scopes": ["read", "web:read"],
                "deniedServices": [
                    "example-mail",
                    "example-messenger",
                    "example-finance",
                    "example-identity",
                    "example-market",
                    "v0-device-write",
                    "v0-web-write",
                ],
                "maxCallsPerHour": 60,
                "note": "corp tablet host: read + web:read only",
            },
        },
        "domains": {
            "allow": ["example.com"],
            "deny": ["blocked.example.net"],
        },
        "rateLimits": {
            "maxCallsPerHourGlobal": 300,
            "maxWebNavigationsPerHour": 60,
            "maxDeviceActionsPerHour": 60,
        },
        "audit": {
            "screenCaptureTtlDays": 7,
            "storeArgs": False,
        },
    }
    return PolicyDocument.model_validate(raw)


def load_policy_for_data_dir(
    data_dir: Path, *, protocol_dir: Path | None = None
) -> PolicyDocument:
    """Load `<data_dir>/policy/policy.yaml` if present, else return v0 deny-by-default baseline."""
    candidate = Path(data_dir) / "policy" / "policy.yaml"
    if candidate.exists():
        return load_policy_file(candidate, protocol_dir=protocol_dir)
    return build_default_v0_policy()
