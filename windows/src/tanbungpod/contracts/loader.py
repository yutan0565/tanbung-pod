"""Protocol v1 JSON Schema / YAML loaders, validators, and hash-chain helpers."""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker

from tanbungpod.contracts.models import McpErrorSpec, McpToolsCatalog

GENESIS_PREV_HASH = "0" * 64


def find_protocol_dir(start: Path | None = None) -> Path:
    """Locate the repository's protocol/ directory."""
    env_override = os.environ.get("TANBUNGPOD_PROTOCOL_DIR")
    if env_override:
        candidate = Path(env_override).expanduser().resolve()
        if candidate.is_dir():
            return candidate
        raise FileNotFoundError(f"TANBUNGPOD_PROTOCOL_DIR not found: {candidate}")

    roots: list[Path] = []
    if start is not None:
        roots.append(start.resolve())
    roots.append(Path(__file__).resolve())
    roots.append(Path.cwd().resolve())

    for root in roots:
        for parent in (root, *root.parents):
            proto = parent / "protocol"
            if proto.is_dir() and (proto / "mcp" / "tools.v1.json").is_file():
                return proto

    raise FileNotFoundError("Could not locate tanbungpod protocol/ directory")


def load_json_schema(rel_path: str, protocol_dir: Path | None = None) -> dict[str, Any]:
    """Load a JSON file relative to protocol/."""
    base = protocol_dir or find_protocol_dir()
    path = base / rel_path
    return json.loads(path.read_text(encoding="utf-8"))


def load_yaml_document(
    rel_path: str, protocol_dir: Path | None = None
) -> dict[str, Any]:
    """Load a YAML file relative to protocol/."""
    base = protocol_dir or find_protocol_dir()
    path = base / rel_path
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected mapping in YAML document: {path}")
    return data


def validate_against_schema(
    instance: Any,
    schema_rel_path: str,
    *,
    def_name: str | None = None,
    protocol_dir: Path | None = None,
) -> None:
    """Validate an instance against a Draft 2020-12 JSON Schema in protocol/."""
    schema = load_json_schema(schema_rel_path, protocol_dir=protocol_dir)
    if def_name is not None:
        target_schema: dict[str, Any] = {
            "$schema": schema.get(
                "$schema", "https://json-schema.org/draft/2020-12/schema"
            ),
            "$defs": schema.get("$defs", {}),
            "$ref": f"#/$defs/{def_name}",
        }
    else:
        target_schema = schema

    Draft202012Validator.check_schema(target_schema)
    validator = Draft202012Validator(target_schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    if errors:
        details = "; ".join(
            f"{list(err.path)}: {err.message}" for err in errors
        )
        raise ValueError(
            f"Schema validation failed for {schema_rel_path}"
            f"{f'#/$defs/{def_name}' if def_name else ''}: {details}"
        )


def load_job_transitions(protocol_dir: Path | None = None) -> dict[str, list[str]]:
    """Return the canonical job state transition table from job.schema.json."""
    schema = load_json_schema("jobs/job.schema.json", protocol_dir=protocol_dir)
    transitions = schema.get("x-transitions")
    if not isinstance(transitions, dict):
        raise ValueError("job.schema.json missing x-transitions")
    return {str(k): list(v) for k, v in transitions.items()}


@lru_cache(maxsize=4)
def _load_mcp_error_codes_cached(protocol_dir_str: str) -> dict[str, McpErrorSpec]:
    doc = load_json_schema("mcp/errors.v1.json", protocol_dir=Path(protocol_dir_str))
    return {
        item["code"]: McpErrorSpec.model_validate(item) for item in doc["codes"]
    }


def load_mcp_error_codes(
    protocol_dir: Path | None = None,
) -> dict[str, McpErrorSpec]:
    """Return all MCP error specifications keyed by string code."""
    base = (protocol_dir or find_protocol_dir()).resolve()
    return dict(_load_mcp_error_codes_cached(str(base)))


def load_mcp_tools(protocol_dir: Path | None = None) -> McpToolsCatalog:
    """Load the MCP v1 tools catalog."""
    doc = load_json_schema("mcp/tools.v1.json", protocol_dir=protocol_dir)
    return McpToolsCatalog.model_validate(doc)


def load_device_bridge_errors(
    protocol_dir: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Return Device Bridge v1 error definitions keyed by string code."""
    doc = load_json_schema("device-bridge/v1/errors.json", protocol_dir=protocol_dir)
    return {item["code"]: item for item in doc["codes"]}


def load_device_bridge_methods(
    protocol_dir: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Return Device Bridge v1 method definitions keyed by method name."""
    doc = load_json_schema("device-bridge/v1/methods.json", protocol_dir=protocol_dir)
    return {item["name"]: item for item in doc["methods"]}


def canonical_json(obj: Any) -> str:
    """Canonical JSON per protocol/jobs/audit.schema.json x-hash-chain."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_audit_hash(record_without_hash: dict[str, Any], prev_hash: str) -> str:
    """Compute sha256(prevHash + '\\n' + canonical_json(record without hash))."""
    body = {k: v for k, v in record_without_hash.items() if k != "hash"}
    payload = f"{prev_hash}\n{canonical_json(body)}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verify_audit_records(
    records: list[dict[str, Any]],
    *,
    expected_prev_hash: str = GENESIS_PREV_HASH,
    expected_start_seq: int = 1,
) -> list[int]:
    """Verify sequence continuity, prevHash linking, and SHA-256 hashes.

    Returns a sorted list of mismatched seq values (empty if chain is valid).
    """
    mismatched: list[int] = []
    prev_hash = expected_prev_hash
    expected_seq = expected_start_seq

    for idx, rec in enumerate(records):
        seq = rec.get("seq")
        reported_seq = seq if isinstance(seq, int) else (expected_start_seq + idx)
        if seq != expected_seq or rec.get("prevHash") != prev_hash:
            mismatched.append(reported_seq)
        else:
            expected_hash = compute_audit_hash(rec, prev_hash)
            if rec.get("hash") != expected_hash:
                mismatched.append(reported_seq)
        prev_hash = str(rec.get("hash", ""))
        expected_seq += 1

    return mismatched
