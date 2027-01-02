"""Contract tests validating protocol/ v1 schemas, examples, and fixtures."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tanbungpod.contracts import (
    GENESIS_PREV_HASH,
    AuditRecord,
    DeviceBridgeReceipt,
    DeviceBridgeWriteResult,
    JobRecord,
    McpResultEnvelope,
    PolicyDocument,
    RecipeDocument,
    compute_audit_hash,
    find_protocol_dir,
    load_device_bridge_errors,
    load_device_bridge_methods,
    load_job_transitions,
    load_json_schema,
    load_mcp_error_codes,
    load_mcp_tools,
    load_yaml_document,
    validate_against_schema,
    verify_audit_records,
)


def test_all_protocol_json_schemas_are_valid_draft_2020_12() -> None:
    proto = find_protocol_dir()
    checked = 0
    for path in sorted(proto.rglob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if "$schema" in doc:
            Draft202012Validator.check_schema(doc)
            checked += 1
    assert checked >= 10


def test_fixture_job_waiting_approval() -> None:
    fixture = load_json_schema("fixtures/job_waiting_approval.json")
    validate_against_schema(fixture, "jobs/job.schema.json", def_name="Job")
    job = JobRecord.model_validate(fixture)
    assert job.id == "job_7d1c0f2a"
    assert job.state == "WAITING_APPROVAL"
    assert job.pendingApprovalId == "apr_7c2e91a0"


def test_fixture_mcp_result_pending_approval() -> None:
    fixture = load_json_schema("fixtures/mcp_result_pending_approval.json")
    envelope = McpResultEnvelope.model_validate(fixture)
    assert envelope.request_status == "accepted"
    assert envelope.ok is True
    assert envelope.outcome == "not_sent"
    assert envelope.code == "PENDING_APPROVAL"
    assert envelope.request_retryable is False
    assert envelope.retry_policy == "none"


def test_fixture_mcp_result_unknown() -> None:
    fixture = load_json_schema("fixtures/mcp_result_unknown.json")
    envelope = McpResultEnvelope.model_validate(fixture)
    assert envelope.outcome == "unknown"
    assert envelope.code == "OUTCOME_UNKNOWN"
    assert envelope.job_state == "WAITING_HUMAN_CONFIRM"
    assert envelope.request_retryable is False
    assert envelope.job_retryable is False
    assert envelope.retry_policy == "manual"


def test_fixture_audit_chain_2records_schema_and_hashes() -> None:
    fixture = load_json_schema("fixtures/audit_chain_2records.json")
    records = fixture["records"]
    assert len(records) == 2
    for rec in records:
        validate_against_schema(rec, "jobs/audit.schema.json", def_name="AuditRecord")
        AuditRecord.model_validate(rec)

    assert records[0]["prevHash"] == GENESIS_PREV_HASH
    assert verify_audit_records(records) == []

    tampered = deepcopy(records)
    tampered[1]["durationMs"] = 999
    assert verify_audit_records(tampered) == [2]


def test_policy_example_yaml_matches_schema_and_model() -> None:
    policy_raw = load_yaml_document("policy/policy.example.yaml")
    validate_against_schema(policy_raw, "policy/policy.schema.json")
    policy = PolicyDocument.model_validate(policy_raw)
    assert policy.defaults.decision == "deny"
    assert "antigravity-cli" in policy.tenants
    assert "antigravity-cli-corp" in policy.tenants
    assert policy.audit is not None and policy.audit.storeArgs is False


def test_recipe_example_yaml_matches_schema_and_model() -> None:
    recipe_raw = load_yaml_document("recipes/example.read-mail-summary.yaml")
    validate_against_schema(recipe_raw, "recipes/recipe.schema.json")
    recipe = RecipeDocument.model_validate(recipe_raw)
    assert recipe.id == "example-read-mail-summary"
    assert len(recipe.steps) == 5


def test_mcp_tools_catalog_has_no_forbidden_approval_decision_tools() -> None:
    catalog = load_mcp_tools()
    names = {tool.name for tool in catalog.tools}
    assert "tanbungpod.status" in names
    assert "approval.status" in names
    # Approval decisions are strictly local PC UI only (never an MCP tool)
    for forbidden in (
        "approval.decide",
        "approval.approve",
        "approval.deny",
        "device.unlock",
        "policy.write",
        "shell",
        "eval",
    ):
        assert forbidden not in names


def test_device_bridge_methods_refs_and_outcomes_match_schemas() -> None:
    methods = load_device_bridge_methods()
    schemas_doc = load_json_schema("device-bridge/v1/schemas.json")
    defs = set(schemas_doc["$defs"].keys())
    assert len(methods) >= 15
    for name, spec in methods.items():
        for key in ("params", "result"):
            ref = spec[key]["$ref"]
            def_name = ref.split("#/$defs/")[1]
            assert def_name in defs, f"{name}.{key} missing ref {ref}"

    errors = load_device_bridge_errors()
    outcomes_doc = load_json_schema("device-bridge/v1/outcomes.json")
    for outcome_key in ("not_sent", "unknown"):
        sample_err = outcomes_doc["outcomes"][outcome_key]["result"]["error"]
        err_code = sample_err["data"]["code"]
        assert sample_err["code"] == errors[err_code]["jsonrpc"]


def test_job_transitions_table_invariants() -> None:
    transitions = load_job_transitions()
    assert transitions["COMPLETED"] == []
    assert transitions["FAILED"] == []
    assert transitions["CANCELLED"] == []
    # WAITING_HUMAN_CONFIRM must never transition directly to RETRYABLE
    assert "RETRYABLE" not in transitions["WAITING_HUMAN_CONFIRM"]


def test_mcp_envelope_rejects_unknown_error_code_and_retryable_unknown() -> None:
    codes = load_mcp_error_codes()
    assert "PENDING_APPROVAL" in codes
    assert "AUDIT_WRITE_FAILED" in codes

    with pytest.raises(ValidationError):
        McpResultEnvelope(
            request_status="rejected",
            ok=False,
            code="NOT_A_REAL_CONTRACT_CODE",
        )

    with pytest.raises(ValidationError):
        McpResultEnvelope(
            request_status="accepted",
            ok=True,
            outcome="unknown",
            code="OUTCOME_UNKNOWN",
            request_retryable=True,
            retry_policy="manual",
        )


def test_device_bridge_write_result_invariants() -> None:
    now = datetime.now(timezone.utc)
    sent = DeviceBridgeWriteResult(
        ok=True,
        outcome="sent",
        receipt=DeviceBridgeReceipt(idempotencyKey="idem_12345678", recordedAt=now),
    )
    assert sent.ok is True

    with pytest.raises(ValidationError):
        DeviceBridgeWriteResult(ok=True, outcome="sent", receipt=None)

    with pytest.raises(ValidationError):
        DeviceBridgeWriteResult(
            ok=False,
            outcome="unknown",
            receipt=DeviceBridgeReceipt(idempotencyKey="idem_12345678", recordedAt=now),
        )


def test_compute_audit_hash_matches_spec() -> None:
    fixture = load_json_schema("fixtures/audit_chain_2records.json")
    rec1 = fixture["records"][0]
    assert compute_audit_hash(rec1, GENESIS_PREV_HASH) == rec1["hash"]


def test_policy_and_tenant_reject_unknown_or_duplicate_scopes() -> None:
    policy_raw = load_yaml_document("policy/policy.example.yaml")

    bad_scope = deepcopy(policy_raw)
    bad_scope["tenants"]["antigravity-cli"]["scopes"].append("admin:all")
    with pytest.raises(ValidationError):
        PolicyDocument.model_validate(bad_scope)

    dup_scope = deepcopy(policy_raw)
    dup_scope["tenants"]["antigravity-cli"]["scopes"].append("read")
    with pytest.raises(ValidationError):
        PolicyDocument.model_validate(dup_scope)

