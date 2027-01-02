"""Pydantic v2 contract models mirroring protocol/ v1 JSON Schemas."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

JobState = Literal[
    "QUEUED",
    "RUNNING",
    "WAITING_APPROVAL",
    "WAITING_HUMAN_CONFIRM",
    "WAITING_HANDOFF",
    "RETRYABLE",
    "INTERRUPTED",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]

TerminalState = Literal["COMPLETED", "FAILED", "CANCELLED"]
Outcome = Literal["sent", "not_sent", "unknown"]
AuditOutcome = Literal["sent", "not_sent", "unknown", "read", "denied", "error"]
ApprovalStatus = Literal["PENDING", "APPROVED", "DENIED", "EXPIRED"]
RetryPolicy = Literal["none", "safe", "manual"]
PolicyDecision = Literal[
    "allow", "approve", "deny", "human_only", "human_handoff", "allow_once"
]
AppGuardMode = Literal["block_all_tools", "human_only", "read_only"]

HEX64_PATTERN = r"^[a-f0-9]{64}$"
SCOPE_PATTERN = (
    r"^(read|job:write|device:lease|device:read|device:act|"
    r"web:read|web:act|audit:read|recipe:[a-z0-9][a-z0-9._-]*)$"
)
_SCOPE_RE = re.compile(SCOPE_PATTERN)


def _validate_scopes(scopes: list[str] | None) -> list[str] | None:
    if scopes is None:
        return None
    if len(set(scopes)) != len(scopes):
        raise ValueError("scopes must not contain duplicates")
    for scope in scopes:
        if not _SCOPE_RE.match(scope):
            raise ValueError(f"invalid scope '{scope}'")
    return scopes


class StrictModel(BaseModel):
    """Base contract model forbidding unknown fields."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --- protocol/jobs ---


class Checkpoint(StrictModel):
    stepIndex: int = Field(ge=0)
    stepId: str | None = Field(default=None, max_length=64)
    stateRef: str | None = Field(default=None, max_length=200)
    updatedAt: datetime


class JobError(StrictModel):
    code: str = Field(max_length=64)
    message: str | None = Field(default=None, max_length=300)
    retryable: bool
    atStepIndex: int | None = Field(default=None, ge=0)


class JobRecord(StrictModel):
    id: str = Field(pattern=r"^job_[a-z0-9]{8,32}$")
    tenantId: str = Field(max_length=64)
    sessionId: str = Field(max_length=64)
    recipe: str = Field(max_length=128)
    recipeVersion: str | None = Field(default=None, max_length=32)
    paramsHash: str | None = Field(default=None, max_length=64)
    state: JobState
    stateReason: str | None = Field(default=None, max_length=300)
    idempotencyKey: str = Field(min_length=8, max_length=128)
    attempts: int = Field(ge=0)
    maxAttempts: int = Field(default=3, ge=1, le=10)
    checkpoint: Checkpoint | None = None
    pendingApprovalId: str | None = Field(default=None, max_length=64)
    relatedJobId: str | None = Field(default=None, max_length=64)
    leaseEpoch: int | None = Field(default=None, ge=0)
    ok: bool | None = None
    outcome: Outcome | None = None
    result: dict[str, Any] | None = None
    error: JobError | None = None
    nextAttemptAt: datetime | None = None
    expiresAt: datetime | None = None
    createdAt: datetime
    updatedAt: datetime


class ApprovalRecord(StrictModel):
    id: str = Field(pattern=r"^apr_[a-z0-9]{8,32}$")
    jobId: str = Field(max_length=64)
    tenantId: str = Field(max_length=64)
    sessionId: str | None = Field(default=None, max_length=64)
    stepIndex: int | None = Field(default=None, ge=0)
    action: str = Field(max_length=64)
    target: str = Field(max_length=200)
    argsHash: str = Field(pattern=HEX64_PATTERN)
    policyVersion: int | None = Field(default=None, ge=1)
    recipeVersion: str | None = Field(default=None, max_length=32)
    targetRef: str | None = Field(default=None, max_length=200)
    summary: str = Field(max_length=500)
    risk: Literal["normal", "sensitive"] = "normal"
    status: ApprovalStatus
    decidedBy: Literal["owner_local_ui"] | None = None
    decidedAt: datetime | None = None
    tokenHash: str | None = Field(default=None, pattern=HEX64_PATTERN)
    tokenUsedAt: datetime | None = None
    singleUse: Literal[True] = True
    createdAt: datetime
    expiresAt: datetime


class ApprovalDecisionRequest(StrictModel):
    approvalId: str
    decision: Literal["approve", "deny"]
    reason: str | None = Field(default=None, max_length=200)


class AuditRecord(StrictModel):
    seq: int = Field(ge=1)
    ts: datetime
    tenantId: str = Field(max_length=64)
    sessionId: str | None = Field(default=None, max_length=64)
    jobId: str | None = Field(default=None, max_length=64)
    tool: str = Field(max_length=64)
    argsHash: str = Field(pattern=HEX64_PATTERN)
    approvalId: str | None = Field(default=None, max_length=64)
    outcome: AuditOutcome
    durationMs: int | None = Field(default=None, ge=0)
    screenRef: str | None = Field(default=None, max_length=200)
    prevHash: str = Field(pattern=HEX64_PATTERN)
    hash: str = Field(pattern=HEX64_PATTERN)


class TenantRecord(StrictModel):
    id: str = Field(max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    name: str = Field(max_length=80)
    hostApp: str = Field(max_length=80)
    scopes: list[str]
    enabledTools: list[str] | None = None
    disabledTools: list[str] | None = None
    deniedServices: list[str] | None = None
    createdAt: datetime
    revokedAt: datetime | None = None

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, value: list[str]) -> list[str]:
        return _validate_scopes(value) or []


class SessionRecord(StrictModel):
    id: str = Field(pattern=r"^ses_[a-z0-9]{8,32}$")
    tenantId: str = Field(max_length=64)
    hostApp: str = Field(max_length=80)
    startedAt: datetime
    lastSeenAt: datetime
    endedAt: datetime | None = None


class TenantTokenRecord(StrictModel):
    tenantId: str = Field(max_length=64)
    tokenHash: str = Field(pattern=HEX64_PATTERN)
    createdAt: datetime
    lastUsedAt: datetime | None = None
    revokedAt: datetime | None = None


# --- protocol/mcp ---


class McpErrorSpec(StrictModel):
    code: str
    category: Literal["policy", "state", "input", "outcome", "protocol"]
    jsonrpc: int
    retryable: bool
    http: int
    meaning: str
    agentAction: str


class McpToolSpec(StrictModel):
    name: str
    title: str
    kind: Literal["read", "write", "job"]
    scopes: list[str]
    description: str
    inputSchema: dict[str, Any]


class McpToolsCatalog(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    schemaVersion: str
    status: str
    tools: list[McpToolSpec]


class McpResultEnvelope(StrictModel):
    """Common MCP tool result envelope (protocol/mcp/result-contract.md §1)."""

    request_status: Literal["accepted", "rejected"]
    ok: bool
    outcome: Outcome | None = None
    code: str | None = None
    job_id: str | None = None
    job_state: JobState | None = None
    approval_id: str | None = None
    hint: str | None = None
    request_retryable: bool = False
    job_retryable: bool = False
    retry_policy: RetryPolicy = "none"
    data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_invariants(self) -> "McpResultEnvelope":
        if self.request_status == "accepted" and not self.ok:
            raise ValueError("request_status='accepted' requires ok=True")
        if self.request_status == "rejected" and self.ok:
            raise ValueError("request_status='rejected' requires ok=False")
        if self.outcome == "unknown":
            if self.request_retryable or self.job_retryable:
                raise ValueError(
                    "outcome='unknown' must never be retryable "
                    "(request_retryable=False, job_retryable=False)"
                )
            if self.retry_policy != "manual":
                raise ValueError("outcome='unknown' requires retry_policy='manual'")
        if self.code is not None:
            from tanbungpod.contracts.loader import load_mcp_error_codes

            known_codes = load_mcp_error_codes()
            if self.code not in known_codes:
                raise ValueError(
                    f"unknown MCP error code '{self.code}' (not in errors.v1.json)"
                )
        return self


# --- protocol/policy ---


class ActionRule(StrictModel):
    decision: PolicyDecision
    note: str | None = Field(default=None, max_length=300)
    maxPerHour: int | None = Field(default=None, ge=1, le=1000)
    requiresScopes: list[str] | None = None

    @field_validator("requiresScopes")
    @classmethod
    def _check_requires_scopes(cls, value: list[str] | None) -> list[str] | None:
        return _validate_scopes(value)


class AppGuard(StrictModel):
    mode: AppGuardMode
    note: str | None = Field(default=None, max_length=300)


class ServiceRule(StrictModel):
    actions: dict[str, ActionRule] | None = None
    appGuard: AppGuard | None = None
    onBlock: Literal["stop_report_no_retry", "human_handoff"] | None = None
    domains: list[str] | None = None
    maxAttemptsPerDay: int | None = Field(default=None, ge=1, le=1000)


class ProtectedApp(StrictModel):
    package: str = Field(max_length=200)
    label: str | None = Field(default=None, max_length=80)
    mode: AppGuardMode
    note: str | None = Field(default=None, max_length=300)


class TenantPolicy(StrictModel):
    scopes: list[str] = Field(min_length=1)
    enabledTools: list[str] | None = None
    disabledTools: list[str] | None = None
    deniedServices: list[str] | None = None
    maxCallsPerHour: int | None = Field(default=None, ge=1, le=10000)
    note: str | None = Field(default=None, max_length=300)

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, value: list[str]) -> list[str]:
        return _validate_scopes(value) or []


class PolicyDefaults(StrictModel):
    decision: Literal["deny", "approve"]
    maxRetries: int = Field(default=3, ge=0, le=10)
    approvalTtlSeconds: int = Field(default=300, ge=30, le=600)
    retryBackoffSeconds: list[int] = Field(default_factory=lambda: [2, 8, 30])


class PolicyDomains(StrictModel):
    allow: list[str] | None = None
    deny: list[str] | None = None


class PolicyRateLimits(StrictModel):
    maxCallsPerHourGlobal: int | None = Field(default=None, ge=1, le=100000)
    maxWebNavigationsPerHour: int | None = Field(default=None, ge=1, le=100000)
    maxDeviceActionsPerHour: int | None = Field(default=None, ge=1, le=100000)


class PolicyAuditConfig(StrictModel):
    screenCaptureTtlDays: int = Field(default=7, ge=0, le=30)
    storeArgs: Literal[False] = False


class PolicyDocument(StrictModel):
    apiVersion: Literal["tanbungpod.policy/v1"]
    revision: int | None = Field(default=None, ge=1)
    defaults: PolicyDefaults
    services: dict[str, ServiceRule] | None = None
    protectedApps: list[ProtectedApp] | None = None
    tenants: dict[str, TenantPolicy]
    domains: PolicyDomains | None = None
    rateLimits: PolicyRateLimits | None = None
    audit: PolicyAuditConfig | None = None


# --- protocol/recipes ---


class RecipeStep(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    kind: Literal["tool", "handoff", "finish"]
    tool: str | None = Field(default=None, max_length=64)
    args: dict[str, Any] | None = None
    prompt: str | None = Field(default=None, max_length=300)
    saveAs: str | None = Field(default=None, max_length=40)
    expect: str | None = Field(default=None, max_length=200)
    onFailure: Literal["fail", "retry", "human_handoff"] = "fail"
    when: str | None = Field(default=None, max_length=200)
    idempotent: bool = True

    @model_validator(mode="after")
    def _check_kind_requirements(self) -> "RecipeStep":
        if self.kind == "tool" and not self.tool:
            raise ValueError("step with kind='tool' requires 'tool'")
        if self.kind == "handoff" and not self.prompt:
            raise ValueError("step with kind='handoff' requires 'prompt'")
        return self


class RecipeLimits(StrictModel):
    maxDurationSeconds: int = Field(default=300, ge=10, le=3600)
    maxSteps: int | None = Field(default=None, ge=1, le=30)


class RecipeDocument(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$", max_length=128)
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    title: str = Field(max_length=120)
    description: str | None = Field(default=None, max_length=600)
    requiresScopes: list[str] | None = None
    params: dict[str, Any] | None = None
    limits: RecipeLimits | None = None
    steps: list[RecipeStep] = Field(min_length=1, max_length=30)


# --- protocol/device-bridge/v1 ---


class Lease(StrictModel):
    holder: str | None = Field(default=None, max_length=128)
    epoch: int = Field(ge=1)
    expiresAt: datetime
    ttlSeconds: int | None = Field(default=None, ge=1, le=300)


class DeviceScreenInfo(StrictModel):
    width: int | None = None
    height: int | None = None
    rotation: Literal[0, 1, 2, 3] | None = None


class DeviceStatus(StrictModel):
    connected: bool
    locked: bool
    screenOn: bool | None = None
    androidVersion: str | None = Field(default=None, max_length=16)
    sdkInt: int | None = Field(default=None, ge=21)
    screen: DeviceScreenInfo | None = None
    foregroundPackage: str | None = Field(default=None, max_length=200)
    captureBlocked: bool | None = None
    bridgeVersion: str
    protocolVersion: str | None = None
    lease: Lease | None = None


class DeviceBridgeErrorData(StrictModel):
    code: str
    retryable: bool | None = None
    detail: str | None = Field(default=None, max_length=300)


class DeviceBridgeError(StrictModel):
    code: int
    message: str = Field(max_length=300)
    data: DeviceBridgeErrorData | None = None


class DeviceBridgeReceipt(StrictModel):
    idempotencyKey: str
    recordedAt: datetime
    screenHashBefore: str | None = None
    screenHashAfter: str | None = None
    detail: str | None = Field(default=None, max_length=300)


class DeviceBridgeWriteResult(StrictModel):
    ok: bool
    outcome: Outcome
    receipt: DeviceBridgeReceipt | None = None
    error: DeviceBridgeError | None = None

    @model_validator(mode="after")
    def _check_outcome_invariants(self) -> "DeviceBridgeWriteResult":
        if self.outcome == "sent":
            if not self.ok or self.receipt is None:
                raise ValueError("outcome='sent' requires ok=True and non-null receipt")
        elif self.outcome == "not_sent":
            if self.ok:
                raise ValueError("outcome='not_sent' requires ok=False")
        elif self.outcome == "unknown":
            if self.ok or self.receipt is not None:
                raise ValueError("outcome='unknown' requires ok=False and receipt=None")
        return self
