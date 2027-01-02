"""Unit tests for PolicyEngine 10-step evaluation, SSRF guard, and rate limits."""

from __future__ import annotations

from pathlib import Path

import pytest

from tanbungpod.contracts import find_protocol_dir, load_mcp_tools
from tanbungpod.policy import (
    PolicyContext,
    PolicyEngine,
    PolicyLoadError,
    build_default_v0_policy,
    check_url_allowed,
    load_policy_file,
)


def _public_resolver(host: str) -> list[str]:
    if host.endswith("evil-rebind.example.com"):
        return ["169.254.169.254"]
    return ["93.184.216.34"]


def test_load_protocol_policy_example_and_reject_invalid_yaml(tmp_path: Path) -> None:
    example = find_protocol_dir() / "policy" / "policy.example.yaml"
    doc = load_policy_file(example)
    assert doc.revision == 1
    assert doc.defaults.decision == "deny"

    bad = tmp_path / "bad.yaml"
    bad.write_text("apiVersion: wrong/v0\n", encoding="utf-8")
    with pytest.raises(PolicyLoadError):
        load_policy_file(bad)


def test_policy_evaluation_order_pause_revoke_rate_scope_denied_protected_action() -> None:
    example = find_protocol_dir() / "policy" / "policy.example.yaml"
    doc = load_policy_file(example)
    engine = PolicyEngine(doc, url_resolver=_public_resolver)

    # 1) Pause kill-switch overrides everything
    res_pause = engine.evaluate(
        PolicyContext(tenant_id="antigravity-cli", tool_name="tanbungpod.status", required_scopes=["read"]),
        paused=True,
    )
    assert res_pause.code == "SERVER_PAUSED"

    # 2) Unknown tenant -> AUTH_FAILED
    res_unknown = engine.evaluate(
        PolicyContext(tenant_id="ghost-tenant", tool_name="tanbungpod.status", required_scopes=["read"])
    )
    assert res_unknown.code == "AUTH_FAILED"

    # 3) Corp tenant deniedServices -> POLICY_DENIED (mail/finance blocked)
    res_corp_mail = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli-corp",
            tool_name="web.open",
            required_scopes=["web:read"],
            service="example-mail",
            action="read",
        )
    )
    assert res_corp_mail.code == "POLICY_DENIED"

    # 4) Corp tenant attempting device tool -> SCOPE_REQUIRED
    res_corp_dev = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli-corp",
            tool_name="device.read_screen",
            required_scopes=["device:read"],
        )
    )
    assert res_corp_dev.code == "SCOPE_REQUIRED"

    # 5) Protected finance app -> APP_GUARDED (even for home tenant)
    res_bank = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli",
            tool_name="device.read_screen",
            required_scopes=["device:read"],
            package="com.example.bank",
        )
    )
    assert res_bank.code == "APP_GUARDED"

    # 6) Service appGuard -> APP_GUARDED
    res_fin = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli",
            tool_name="device.read_screen",
            required_scopes=["device:read"],
            service="example-finance",
            action="read",
        )
    )
    assert res_fin.code == "APP_GUARDED"

    # 7) Explicit approve rule -> PENDING_APPROVAL
    res_approve = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli",
            tool_name="tanbungpod.job_submit",
            required_scopes=["job:write"],
            category="job",
            service="example-mail",
            action="send_mail",
        )
    )
    assert res_approve.decision == "approve"
    assert res_approve.code == "PENDING_APPROVAL"

    # 8) Unconfigured service/action falls back to defaults.decision = deny
    res_default = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli",
            tool_name="tanbungpod.job_submit",
            required_scopes=["job:write"],
            category="job",
            service="unknown-service",
            action="delete_all",
        )
    )
    assert res_default.decision == "deny"
    assert res_default.code == "POLICY_DENIED"

    # 9) Recipe scope intersection prevents privilege escalation
    res_recipe = engine.evaluate(
        PolicyContext(
            tenant_id="antigravity-cli-corp",
            tool_name="recipe.list",
            required_scopes=["read"],
            recipe_scopes=["web:read", "device:act"],
        )
    )
    assert res_recipe.code == "SCOPE_REQUIRED"

    # 10) Tenant revocation blocks immediately
    engine.revoke_tenant("antigravity-cli")
    res_rev = engine.evaluate(
        PolicyContext(tenant_id="antigravity-cli", tool_name="tanbungpod.status", required_scopes=["read"])
    )
    assert res_rev.code == "TENANT_REVOKED"


def test_rate_limiter_enforces_hourly_cap_before_allowing() -> None:
    doc = build_default_v0_policy()
    doc.tenants["antigravity-cli"].maxCallsPerHour = 2
    engine = PolicyEngine(doc, url_resolver=_public_resolver)
    ctx = PolicyContext(
        tenant_id="antigravity-cli",
        tool_name="tanbungpod.status",
        required_scopes=["read"],
    )

    assert engine.evaluate(ctx, now=1000.0).decision == "allow"
    assert engine.evaluate(ctx, now=1001.0).decision == "allow"
    third = engine.evaluate(ctx, now=1002.0)
    assert third.code == "RATE_LIMITED"
    # After 1 hour window passes, calls are allowed again
    assert engine.evaluate(ctx, now=4605.0).decision == "allow"


def test_ssrf_and_domain_pinning_blocks_internal_metadata_and_unlisted() -> None:
    allow = ["example.com"]
    deny = ["blocked.example.com"]

    ok = check_url_allowed(
        "https://docs.example.com/guide",
        allow_domains=allow,
        deny_domains=deny,
        resolver=_public_resolver,
    )
    assert ok.allowed is True

    # Explicit deny overrides allow
    denied = check_url_allowed(
        "https://blocked.example.com/",
        allow_domains=allow,
        deny_domains=deny,
        resolver=_public_resolver,
    )
    assert denied.allowed is False and denied.code == "DOMAIN_NOT_ALLOWED"

    # Loopback / metadata / private IPs -> SSRF_BLOCKED
    for target in (
        "http://127.0.0.1:8787/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "https://evil-rebind.example.com/",
    ):
        res = check_url_allowed(
            target, allow_domains=allow, deny_domains=deny, resolver=_public_resolver
        )
        assert res.allowed is False and res.code == "SSRF_BLOCKED", target

    # Non-http scheme -> DESTINATION_BLOCKED
    file_res = check_url_allowed(
        "file:///etc/passwd", allow_domains=allow, resolver=_public_resolver
    )
    assert file_res.allowed is False and file_res.code == "DESTINATION_BLOCKED"


def test_visible_tools_hides_disabled_and_unscoped_tools() -> None:
    example = find_protocol_dir() / "policy" / "policy.example.yaml"
    engine = PolicyEngine(load_policy_file(example))
    tools = load_mcp_tools().tools

    corp_visible = {t.name for t in engine.visible_tools("antigravity-cli-corp", tools)}
    assert "tanbungpod.status" in corp_visible
    assert "web.open" in corp_visible
    assert "device.tap" not in corp_visible
    assert "audit.query" not in corp_visible

    home_visible = {t.name for t in engine.visible_tools("antigravity-cli", tools)}
    assert "tanbungpod.status" in home_visible
    assert "device.tap" not in home_visible  # listed in disabledTools in policy.example.yaml
