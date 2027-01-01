# tanbungpod 아키텍처

> 설계서 [`design.md`](design.md) §3을 구현 계약 관점으로 풀어쓴 문서입니다. 초안 v0.2 기준(2027-01-02). **코드 미구현.**

## 1. 계층 한눈에

```
AI 호스트 (교체 가능: Antigravity CLI v0 · 나중에 Codex/Claude 등)
   │  MCP (stdio v0 · Streamable HTTP+OAuth는 후속)
   ▼
L3  MCP 게이트웨이 (얇은 어댑터: 스키마 버전·테넌트 식별·요청 변환·결과 계약)
   │  로컬 루프백 JSON-RPC (런치 비밀 토큰)
   ▼
L2  PC 데몬 (Windows 서비스 · 오케스트레이터 · SSOT)
   │  Job Queue(SQLite WAL) · Policy Engine · Approval Gate + 로컬 승인 UI
   │  Audit Log(append-only, hash-chain) · Credential Broker(DPAPI)
   │  Device Manager(ADB 감시·재연결) · Browser Worker(Playwright/Chromium)
   │  Locks(사이트·계정·기기 lease) · Scheduler · Recipe Runner
   │
   ├──▶ L1 안드로이드 공기계 (ADB + uiautomator2/scrcpy 브리지, 후속 에이전트 APK)
   └──▶ Windows 실행 환경 (Chromium 영구 프로필, 파일, CLI)

L4  프로필·정책 계층 (벤더 중립 YAML·JSON Schema·레시피·에이전트 핸드북)
```

## 2. L1 — 안드로이드 단말 계층 (`android/`)

- 실기기에서 앱 실행·화면 상태 읽기·입력·알림 조회·파일 전송을 합니다. **로직·정책·비밀값은 두지 않습니다.**
- v0: `adb` + `uiautomator2`(접근성 트리) + `scrcpy`(화면 미러·입력) 래퍼. APK 없이 시작.
- v1(선택): AccessibilityService / NotificationListenerService / Foreground Service를 가진 에이전트 APK. PC와 로컬 포트로만 통신하고 PC 없이는 아무 것도 하지 않습니다.
- 계약: [`protocol/device-bridge/v1/`](../protocol/device-bridge/v1/methods.json)
  - 메서드: `device.status`, `lease.*`, `screen.tree`, `screen.capture`, `input.tap/swipe/type/key/back`, `app.launch/list`, `notification.list/action/reply`, `files.push/pull`, `clipboard.get/set`
  - 쓰기 결과: `sent | not_sent | unknown` + `receipt`
  - **lease(fencing)**: 화면은 하나뿐입니다. PC 데몬이 holder·TTL·단조 증가 `lease_epoch`를 잡고, 모든 실행 명령에 epoch를 실어 보냅니다. 오래된 holder의 명령은 브리지가 거부합니다(`LEASE_STALE`).
  - `expectedScreenHash`로 주입 직전 화면이 바뀌었으면 실행하지 않습니다(`SCREEN_CHANGED`).

## 3. L2 — PC 데몬 계층 (`windows/`)

| 모듈 | 책임 |
|---|---|
| `devicemgr` | ADB 연결 감시(heartbeat 2초), USB 분리/재연결, `adb devices` 상태 머신, 잠금 감지, lease 발급 |
| `jobs` | SQLite(WAL) 작업 큐·상태 머신·체크포인트·멱등키·재시도 정책. 상태·전이는 [`protocol/jobs/`](../protocol/jobs/README.md) |
| `policy` | YAML 정책 로드·검증(`protocol/policy/policy.schema.json`), 테넌트 스코프·서비스별 규칙 판정, 기본 거부 |
| `approvals` | `PENDING_APPROVAL` 생성, **로컬 승인 UI**(트레이 + `127.0.0.1` 페이지), 1회용·만료 서명 토큰, 승인 시 `args_hash`·`policy_version`·`recipe_version` 결박 |
| `audit` | append-only JSONL(hash-chain) + SQLite 인덱스. **fail-closed**: 감사 기록을 확보하지 못하면 쓰기 작업을 실행하지 않음 |
| `creds` | Windows Credential Manager/DPAPI 래퍼. 실행 시점에만 단기 주입, 로그·응답 마스킹 |
| `browser` | Playwright(Chromium) 영구 프로필 1개, 로컬 뷰어로 사람 인계, 민감 화면 마스킹, 테넌트별 페이지 접근 제한 |
| `locks` | 사이트·계정 단위 뮤텍스(예: `mail:account1`) + 기기 lease. 동일 기기 단일 writer |
| `mcp-host` | MCP 서버: v0 stdio 하나. 후속으로 `127.0.0.1:8787` Streamable HTTP + OAuth 2.1 |
| `runner` | 레시피(YAML 단계) 실행, `job_submit/job_status` 비동기 핸들 |
| `ops` | Pause/Revoke(킬 스위치), 상태 페이지, 로그 로테이션, 자동 업데이트 확인 |

- 로컬 IPC는 런치마다 새로 만드는 비밀 토큰으로 봉인된 루프백(`127.0.0.1`) 또는 명명된 파이프. 외부 바인딩 없음.
- 스택(제안 채택, 구현 시작 시 확정): Python 3.13 + `uv`, 공식 MCP SDK, `pydantic`, SQLite WAL, Playwright, uiautomator2. 서비스 래핑은 WinSW/NSSM 또는 Task Scheduler.

## 4. L3 — MCP 계층 (`windows/src/.../mcp`, `protocol/mcp/`)

- 벤더 호스트가 붙는 얇은 어댑터. 도구 스키마·설명·결과 계약만 노출하고 정책 판단은 하지 않습니다(호출을 PC 데몬 API로 넘김).
- 도구 목록·입력 스키마: [`protocol/mcp/tools.v1.json`](../protocol/mcp/tools.v1.json)
- 오류 코드: [`protocol/mcp/errors.v1.json`](../protocol/mcp/errors.v1.json)
- 결과 계약: [`protocol/mcp/result-contract.md`](../protocol/mcp/result-contract.md)
- 전송·인증(v0는 로컬 stdio만):

| 고객 | 전송 | 인증 |
|---|---|---|
| 로컬 호스트 (v0: Antigravity CLI) | stdio | 없음(OS 사용자 경계) + 실행 시 ENV 토큰 |
| 로컬 다중 클라이언트(후속) | Streamable HTTP `127.0.0.1:8787` | OAuth 2.1(PKCE) + 테넌트 스코프 |
| 클라우드 웹 호스트(후속, 범위 밖) | 공개 HTTPS 터널 | OAuth 2.1 필수 |
| 원격(집 밖) 접속 | tailnet 전용(조건부, §7) | tailnet ACL + 테넌트 토큰 |

- **테넌트 = MCP 클라이언트 등록 단위**. 테넌트는 인증된 세션에서 서버가 결정하며 요청 인자의 `tenant_id`를 신뢰하지 않습니다.
- 호스트가 바뀌어도 `protocol/mcp/tools.v1.json`만 지키면 됩니다. 깨지는 변경은 `protocol/*/v2/` 폴더 + ADR + 양쪽 테스트.

## 5. L4 — 프로필·정책 계층

- "소유자의 의도와 규칙"을 벤더 중립 파일로 보관. 실제 개인 정책은 **레포 밖** `%LOCALAPPDATA%\tanbungpod\policy\policy.yaml`.
- 스키마: [`protocol/policy/policy.schema.json`](../protocol/policy/policy.schema.json), 익명 예시: [`protocol/policy/policy.example.yaml`](../protocol/policy/policy.example.yaml)
- 레시피: [`protocol/recipes/recipe.schema.json`](../protocol/recipes/recipe.schema.json) + 예시
- `docs/agent-handbook.md` — 어떤 AI 호스트든 붙이면 먼저 읽는 설명서.
- 계정·자격증명은 참조 이름만(`cred://mail-main`) → 값은 Windows Credential Manager.

### 정책 평가 순서

```
1) Pause(킬 스위치) 확인                      → SERVER_PAUSED
2) 테넌트 존재·revoked 확인                    → TENANT_REVOKED
3) 도구 스코프 검사(테넌트 scopes)             → SCOPE_REQUIRED
4) protectedApps · 서비스 appGuard            → POLICY_DENIED / HUMAN_HANDOFF
5) 서비스 actions[동작] 규칙                   → allow / approve / deny / human_only / human_handoff / allow_once
6) 규칙 없음                                  → defaults.decision (기본 deny)
7) rateLimits 확인                            → RATE_LIMITED
8) 승인 대상이면 승인 게이트                   → PENDING_APPROVAL → 로컬 UI 결정 → 같은 args_hash로 실행
```

- `human_only`: 자동화 전면 금지(사람만).
- `human_handoff`: AI가 사람에게 넘기고, 인계 완료를 **검증한 뒤** 같은 세션으로 재개.
- `allow_once`: 한 번의 실행(tenant + recipe + action + target + job 단위)만 허용. 다시 하려면 새 승인.
- 레시피가 요구하는 스코프(`requiresScopes`)는 테넌트 스코프와 **교집합**으로만 실행됩니다(권한 상승 방지).

## 6. 데이터 모델

```
tenant(id, name, host_app, scopes[], created_at, revoked_at)
session(id, tenant_id, host_app, started_at, last_seen_at)
job(id, tenant_id, session_id, recipe, recipe_version, params_hash, state, idempotency_key, checkpoint, attempts, created_at, updated_at, expires_at, ...)
job_state: QUEUED → RUNNING → WAITING_APPROVAL → ... → COMPLETED / FAILED / CANCELLED
approval(id, job_id, tenant_id, action, target, args_hash, policy_version, recipe_version, status, decided_by, decided_at, expires_at, token_hash, token_used_at)
audit(seq, ts, tenant_id, session_id, job_id, tool, args_hash, approval_id, outcome, duration_ms, screen_ref, prev_hash, hash)
```

- 스키마 파일: [`protocol/jobs/job.schema.json`](../protocol/jobs/job.schema.json), `approval.schema.json`, `audit.schema.json`, `tenant.schema.json`.
- **해시**: `args_hash`는 저엔트로피 인자(전화번호·짧은 답장·URL 등)의 사전공격을 막기 위해 데몬 비밀 솔트의 **HMAC-SHA256**을 씁니다. 감사 `hash` 체인은 `sha256(prev_hash + "\n" + canonical_json(record))`.
- 감사 로그에는 인자 원문·입력 텍스트·화면 원문을 저장하지 않습니다(해시·참조만). 화면 캡처는 기본 7일 TTL, 민감 화면은 마스킹·미보관.
- 실제 개인 데이터는 레포 밖 `%LOCALAPPDATA%\tanbungpod\`(또는 `C:\ProgramData\tanbungpod\`).

## 7. 인터페이스 계약 요약

| 경계 | 프로토콜 | 산출물 |
|---|---|---|
| AI 호스트 ↔ L3 | MCP stdio(v0) / Streamable HTTP + OAuth 2.1(후속) | `protocol/mcp/tools.v1.json`, `errors.v1.json`, `result-contract.md` |
| L3 ↔ L2 | 로컬 루프백 JSON-RPC(런치 비밀 토큰) | `protocol/jobs/` |
| L2 ↔ L1 | ADB + Device Bridge JSON-RPC | `protocol/device-bridge/v1/` |
| L4 ↔ L2 | YAML + JSON Schema | `protocol/policy/`, `protocol/recipes/` |

### 원격 접속 (조건부 — Tailscale)

- 집 밖(예: 회사 태블릿)에서 집 PC 데몬에 닿는 경로는 **tailnet 전용**을 우선 검토합니다. 라우터 포트포워딩·공개 바인딩은 하지 않습니다.
- 사내 Wi-Fi는 UDP 41641을 막을 수 있어 Tailscale이 DERP(443/HTTPS) 릴레이로 폴백될 수 있습니다(지연·속도 저하 감수). 443 아웃바운드까지 막히면 Cloudflare Tunnel 같은 HTTPS 경로가 대안입니다. 자세한 판단·미확인 사항은 [`ops/remote-tablet.md`](ops/remote-tablet.md)와 설계서 §2.3.
- 1차 확인: 사내 Wi-Fi의 Antigravity 앱 자체 동작은 확인됐지만 **집 PC 도달은 미확인**. `ops/remote-tablet.md`의 스모크 체크로 확인합니다.

## 8. 결정 기록(ADR)

- [`adr/0001-pc-centric-single-repo.md`](adr/0001-pc-centric-single-repo.md) — PC 중심(SSOT)·단일 레포·공기계=워커
- [`adr/0002-v0-host-antigravity-cli.md`](adr/0002-v0-host-antigravity-cli.md) — v0 AI 호스트는 Antigravity CLI, 로컬 stdio
- [`adr/0003-protocol-v1-cross-review.md`](adr/0003-protocol-v1-cross-review.md) — 프로토콜 v1 초안 GPT·Gemini 교차 검토와 반영
- [`adr/0004-remote-access-tailscale.md`](adr/0004-remote-access-tailscale.md) — 원격 접속(Tailscale 조건부)·회사 태블릿 시나리오
