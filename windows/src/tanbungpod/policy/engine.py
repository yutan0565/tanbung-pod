"""10-step PolicyEngine following protocol/policy/policy.schema.json x-evaluation-order."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Literal

from pydantic import BaseModel, Field

from tanbungpod.contracts import McpToolSpec, PolicyDecision, PolicyDocument
from tanbungpod.policy.network import HostResolver, check_url_allowed


class PolicyContext(BaseModel):
    tenant_id: str
    tool_name: str
    required_scopes: list[str] = Field(default_factory=list)
    category: Literal["read", "write", "job"] = "read"
    service: str | None = None
    action: str | None = None
    package: str | None = None
    url: str | None = None
    recipe_scopes: list[str] | None = None
    is_web_navigation: bool = False
    is_device_action: bool = False


class PolicyEvaluation(BaseModel):
    decision: PolicyDecision
    code: str | None = None
    policy_version: int = 1
    reason: str = ""


class SlidingWindowRateLimiter:
    """Thread-safe sliding window rate limiter (default 1-hour window)."""

    def __init__(self, window_seconds: float = 3600.0) -> None:
        self._window = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self._window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check_and_record(
        self, checks: list[tuple[str, int]], *, now: float | None = None
    ) -> str | None:
        """Atomically verify all (bucket_key, limit) pairs; record only if all pass.

        Returns the first exceeded bucket_key, or None if within limits.
        """
        ts = time.monotonic() if now is None else now
        with self._lock:
            for key, limit in checks:
                bucket = self._buckets.setdefault(key, deque())
                self._prune(bucket, ts)
                if len(bucket) >= limit:
                    return key
            for key, _limit in checks:
                self._buckets[key].append(ts)
            return None


class PolicyEngine:
    """Code-enforced policy engine implementing x-evaluation-order (deny by default)."""

    def __init__(
        self,
        policy: PolicyDocument,
        *,
        revoked_tenants: set[str] | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        url_resolver: HostResolver | None = None,
    ) -> None:
        self._policy = policy
        self._revoked: set[str] = set(revoked_tenants or set())
        self._rate_limiter = rate_limiter or SlidingWindowRateLimiter()
        self._url_resolver = url_resolver
        self._lock = threading.Lock()

    @property
    def policy(self) -> PolicyDocument:
        return self._policy

    @property
    def revision(self) -> int:
        return self._policy.revision or 1

    def revoke_tenant(self, tenant_id: str) -> None:
        with self._lock:
            self._revoked.add(tenant_id)

    def revoke_all(self) -> None:
        with self._lock:
            self._revoked.update(self._policy.tenants.keys())

    def is_revoked(self, tenant_id: str) -> bool:
        with self._lock:
            return tenant_id in self._revoked

    def visible_tools(
        self, tenant_id: str, catalog_tools: list[McpToolSpec]
    ) -> list[McpToolSpec]:
        """Filter tools/list for a tenant (UX aid; real boundary is evaluate())."""
        if self.is_revoked(tenant_id):
            return []
        tenant = self._policy.tenants.get(tenant_id)
        if tenant is None:
            return []
        tenant_scopes = set(tenant.scopes)
        enabled = set(tenant.enabledTools) if tenant.enabledTools is not None else None
        disabled = set(tenant.disabledTools or [])

        visible: list[McpToolSpec] = []
        for tool in catalog_tools:
            if tool.name in disabled:
                continue
            if enabled is not None and tool.name not in enabled:
                continue
            # Dynamic placeholder scopes (e.g. "<레시피...>", "recipe:<name>") are checked at call time
            static_scopes = {
                s for s in tool.scopes if not s.startswith("<") and "<" not in s
            }
            if not static_scopes.issubset(tenant_scopes):
                continue
            visible.append(tool)
        return visible

    def summary_for_tenant(self, tenant_id: str) -> dict[str, Any]:
        """Non-sensitive policy status summary for `policy.status` MCP tool."""
        tenant = self._policy.tenants.get(tenant_id)
        return {
            "api_version": self._policy.apiVersion,
            "revision": self.revision,
            "default_decision": self._policy.defaults.decision,
            "approval_ttl_seconds": self._policy.defaults.approvalTtlSeconds,
            "protected_apps_count": len(self._policy.protectedApps or []),
            "tenant_id": tenant_id,
            "tenant_revoked": self.is_revoked(tenant_id),
            "tenant_scopes": list(tenant.scopes) if tenant is not None else [],
        }

    def evaluate(
        self,
        ctx: PolicyContext,
        *,
        paused: bool = False,
        now: float | None = None,
    ) -> PolicyEvaluation:
        """Evaluate request following protocol/policy/policy.schema.json x-evaluation-order."""
        rev = self.revision

        # 1) Pause kill-switch -> SERVER_PAUSED
        if paused:
            return PolicyEvaluation(
                decision="deny",
                code="SERVER_PAUSED",
                policy_version=rev,
                reason="hub is paused by owner (kill switch)",
            )

        # 2) Tenant existence & revocation -> TENANT_REVOKED / AUTH_FAILED
        if self.is_revoked(ctx.tenant_id):
            return PolicyEvaluation(
                decision="deny",
                code="TENANT_REVOKED",
                policy_version=rev,
                reason=f"tenant '{ctx.tenant_id}' has been revoked",
            )
        tenant = self._policy.tenants.get(ctx.tenant_id)
        if tenant is None:
            return PolicyEvaluation(
                decision="deny",
                code="AUTH_FAILED",
                policy_version=rev,
                reason=f"unknown tenant '{ctx.tenant_id}'",
            )

        # 3) Rate limits (before queuing or logging pressure) -> RATE_LIMITED
        rate_checks: list[tuple[str, int]] = []
        rl = self._policy.rateLimits
        if rl is not None:
            if rl.maxCallsPerHourGlobal is not None:
                rate_checks.append(("global:calls", rl.maxCallsPerHourGlobal))
            if ctx.is_web_navigation and rl.maxWebNavigationsPerHour is not None:
                rate_checks.append(("global:web_nav", rl.maxWebNavigationsPerHour))
            if ctx.is_device_action and rl.maxDeviceActionsPerHour is not None:
                rate_checks.append(("global:device_act", rl.maxDeviceActionsPerHour))
        if tenant.maxCallsPerHour is not None:
            rate_checks.append((f"tenant:{ctx.tenant_id}", tenant.maxCallsPerHour))

        service_rule = (
            (self._policy.services or {}).get(ctx.service) if ctx.service else None
        )
        action_rule = (
            (service_rule.actions or {}).get(ctx.action)
            if service_rule is not None and ctx.action
            else None
        )
        if action_rule is not None and action_rule.maxPerHour is not None:
            rate_checks.append(
                (f"action:{ctx.service}:{ctx.action}", action_rule.maxPerHour)
            )

        if rate_checks:
            exceeded = self._rate_limiter.check_and_record(rate_checks, now=now)
            if exceeded is not None:
                return PolicyEvaluation(
                    decision="deny",
                    code="RATE_LIMITED",
                    policy_version=rev,
                    reason=f"rate limit exceeded ({exceeded})",
                )

        # 4) Tool scope & tenant enabled/disabled tools -> SCOPE_REQUIRED
        tenant_scopes = set(tenant.scopes)
        if tenant.disabledTools and ctx.tool_name in tenant.disabledTools:
            return PolicyEvaluation(
                decision="deny",
                code="SCOPE_REQUIRED",
                policy_version=rev,
                reason=f"tool '{ctx.tool_name}' disabled for tenant '{ctx.tenant_id}'",
            )
        if tenant.enabledTools is not None and ctx.tool_name not in tenant.enabledTools:
            return PolicyEvaluation(
                decision="deny",
                code="SCOPE_REQUIRED",
                policy_version=rev,
                reason=f"tool '{ctx.tool_name}' not enabled for tenant '{ctx.tenant_id}'",
            )
        missing_scopes = [s for s in ctx.required_scopes if s not in tenant_scopes]
        if missing_scopes:
            return PolicyEvaluation(
                decision="deny",
                code="SCOPE_REQUIRED",
                policy_version=rev,
                reason=f"missing scopes: {', '.join(missing_scopes)}",
            )

        # 5) Tenant deniedServices -> POLICY_DENIED
        if ctx.service and tenant.deniedServices and ctx.service in tenant.deniedServices:
            return PolicyEvaluation(
                decision="deny",
                code="POLICY_DENIED",
                policy_version=rev,
                reason=f"service '{ctx.service}' denied for tenant '{ctx.tenant_id}'",
            )

        # 6) protectedApps & service appGuard (finance/identity always blocked first)
        if ctx.package and self._policy.protectedApps:
            for app in self._policy.protectedApps:
                if app.package == ctx.package:
                    if app.mode == "block_all_tools":
                        return PolicyEvaluation(
                            decision="deny",
                            code="APP_GUARDED",
                            policy_version=rev,
                            reason=f"protected app '{ctx.package}' blocks all tools",
                        )
                    if app.mode == "human_only":
                        return PolicyEvaluation(
                            decision="human_only",
                            code="APP_GUARDED",
                            policy_version=rev,
                            reason=f"protected app '{ctx.package}' is human_only",
                        )
                    if app.mode == "read_only" and ctx.category != "read":
                        return PolicyEvaluation(
                            decision="deny",
                            code="APP_GUARDED",
                            policy_version=rev,
                            reason=f"protected app '{ctx.package}' is read_only",
                        )

        if service_rule is not None and service_rule.appGuard is not None:
            mode = service_rule.appGuard.mode
            if mode == "block_all_tools":
                return PolicyEvaluation(
                    decision="deny",
                    code="APP_GUARDED",
                    policy_version=rev,
                    reason=f"service '{ctx.service}' appGuard=block_all_tools",
                )
            if mode == "human_only":
                return PolicyEvaluation(
                    decision="human_only",
                    code="APP_GUARDED",
                    policy_version=rev,
                    reason=f"service '{ctx.service}' appGuard=human_only",
                )
            if mode == "read_only" and ctx.category != "read":
                return PolicyEvaluation(
                    decision="deny",
                    code="APP_GUARDED",
                    policy_version=rev,
                    reason=f"service '{ctx.service}' appGuard=read_only",
                )

        # 6b) Web URL SSRF + domain pinning (when url is provided)
        if ctx.url is not None:
            allow_domains: list[str] = []
            if service_rule is not None and service_rule.domains:
                allow_domains.extend(service_rule.domains)
            if self._policy.domains and self._policy.domains.allow:
                allow_domains.extend(self._policy.domains.allow)
            deny_domains = list(self._policy.domains.deny or []) if self._policy.domains else []
            url_res = check_url_allowed(
                ctx.url,
                allow_domains=allow_domains,
                deny_domains=deny_domains,
                resolver=self._url_resolver,
            )
            if not url_res.allowed:
                return PolicyEvaluation(
                    decision="deny",
                    code=url_res.code or "DESTINATION_BLOCKED",
                    policy_version=rev,
                    reason=url_res.reason or "URL blocked by policy",
                )

        # 7) Recipe scope intersection (tenant scopes ∩ recipe requiresScopes)
        if ctx.recipe_scopes is not None:
            missing_recipe = [s for s in ctx.recipe_scopes if s not in tenant_scopes]
            if missing_recipe:
                return PolicyEvaluation(
                    decision="deny",
                    code="SCOPE_REQUIRED",
                    policy_version=rev,
                    reason=f"recipe requires scopes outside tenant: {', '.join(missing_recipe)}",
                )

        # 8) Service action rule
        if action_rule is not None:
            if action_rule.requiresScopes:
                missing_act = [
                    s for s in action_rule.requiresScopes if s not in tenant_scopes
                ]
                if missing_act:
                    return PolicyEvaluation(
                        decision="deny",
                        code="SCOPE_REQUIRED",
                        policy_version=rev,
                        reason=f"action requires scopes: {', '.join(missing_act)}",
                    )
            return self._decision_to_eval(
                action_rule.decision, rev, f"service rule {ctx.service}.{ctx.action}"
            )

        # 9) Fallback: read tools without service override are allowed after scope check;
        #    write/job actions without explicit rule fall back to defaults.decision (deny).
        if ctx.category == "read" and ctx.service is None and ctx.action is None:
            return PolicyEvaluation(
                decision="allow",
                code=None,
                policy_version=rev,
                reason="read tool permitted by tenant scope",
            )

        return self._decision_to_eval(
            self._policy.defaults.decision,
            rev,
            f"default policy decision ({self._policy.defaults.decision})",
        )

    @staticmethod
    def _decision_to_eval(
        decision: PolicyDecision, revision: int, reason: str
    ) -> PolicyEvaluation:
        if decision == "allow":
            return PolicyEvaluation(
                decision="allow", code=None, policy_version=revision, reason=reason
            )
        if decision in ("approve", "allow_once"):
            return PolicyEvaluation(
                decision=decision,
                code="PENDING_APPROVAL",
                policy_version=revision,
                reason=reason,
            )
        if decision in ("human_only", "human_handoff"):
            return PolicyEvaluation(
                decision=decision,
                code="HUMAN_HANDOFF_REQUIRED",
                policy_version=revision,
                reason=reason,
            )
        return PolicyEvaluation(
            decision="deny",
            code="POLICY_DENIED",
            policy_version=revision,
            reason=reason,
        )
