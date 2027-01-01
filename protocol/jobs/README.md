# protocol/jobs — job 상태머신 · 승인 · 감사 · 테넌트 (초안 v1, 교차 검토 반영)

PC 데몬(L2)이 소유하는 작업 상태·승인·감사·테넌트 레코드의 계약이다. 스키마 파일은 같은 폴더에 있다.
2027-01-02 GPT·Gemini 교차 검토([`docs/adr/0003-protocol-v1-cross-review.md`](../../docs/adr/0003-protocol-v1-cross-review.md)) 반영본.

| 파일 | 내용 |
|---|---|
| `job.schema.json` | job 레코드·상태 열거형·전이표(`x-transitions`)·전이 규칙(`x-transition-rules`)·재시도 규칙 |
| `approval.schema.json` | 승인 레코드·1회용 승인 토큰·문맥 결박 |
| `audit.schema.json` | append-only 감사 로그 레코드와 해시 체인 규칙 |
| `tenant.schema.json` | 테넌트·세션·토큰(해시만 저장) |

## 1. job 상태

```
                 ┌─────────┐
        제출 ───▶ │ QUEUED  │ ── 취소 ─────────────────────────────▶ CANCELLED
                 └────┬────┘
                      │ 워커가 집음
                      ▼
                 ┌─────────┐   단계 성공   ┌───────────┐
            ┌───▶│ RUNNING │ ────────────▶ │ COMPLETED │  (모든 단계 끝)
            │    └────┬────┘               └───────────┘
            │         │ 승인 필요
            │         ├──────────────▶ WAITING_APPROVAL ── 승인(PC 로컬 UI) ──▶ RUNNING
            │         │                        └ 거절/만료 ──▶ FAILED
            │         │ 결과 불확실(unknown)
            │         ├──────────────▶ WAITING_HUMAN_CONFIRM ─┬─ 소유자 "실행됨" 확인 ─▶ COMPLETED(또는 RUNNING 계속)
            │         │                                        ├─ "미실행" 확인 ─▶ 새 job 생성(새 키, relatedJobId)
            │         │                                        └─ 확인 불가/시간 초과 ─▶ FAILED
            │         │ 사람 필요(캡차·2차 인증·보안 입력)
            │         ├──────────────▶ WAITING_HANDOFF ── 인계 완료 검증 ──▶ RUNNING
            │         │ 일시적 오류(부작용 전 실패 확인)
            │         └──────────────▶ RETRYABLE ── 백오프 후 ──▶ RUNNING
            │                                    └ 재시도 소진 ──▶ FAILED
            │         │ 영구 오류
            │         └──────────────▶ FAILED
            │
            └── (승인 후 실행 계속)

  재부팅·크래시 복구: RUNNING 이던 job은 기동 시 INTERRUPTED 로 표시
  → 마지막 단계가 "부작용 전 실패"임이 확인되면 RETRYABLE(같은 체크포인트·같은 멱등키)
  → 쓰기 주입 후였거나 실행 경계가 불분명하면 WAITING_HUMAN_CONFIRM (자동 재개 금지)
  → 소유자가 재개/실패/취소를 선택
```

### 상태 정의

| 상태 | 뜻 | 종료 상태? |
|---|---|---|
| `QUEUED` | 제출됨, 실행 전 | 아니오 |
| `RUNNING` | 워커가 단계를 실행 중 | 아니오 |
| `WAITING_APPROVAL` | 승인 게이트에서 대기. **PC 로컬 승인 UI**에서만 결정 | 아니오 |
| `WAITING_HUMAN_CONFIRM` | 쓰기 동작 결과가 `unknown`. 소유자가 실제 화면을 확인해야 함. **재실행 금지** | 아니오 |
| `WAITING_HANDOFF` | 캡차·Cloudflare 챌린지·2차 인증·보안 입력 등 사람 인계 대기 | 아니오 |
| `RETRYABLE` | 일시적 오류(부작용 전 실패 확인)로 백오프 대기 | 아니오 |
| `INTERRUPTED` | 데몬 재시작·크래시로 중단됨. 분기 규칙에 따라 재개 | 아니오 |
| `COMPLETED` | 모든 단계 성공(또는 unknown 단계를 소유자가 "실행됨"으로 확인) | 예 |
| `FAILED` | 영구 오류·승인 거절/만료·재시도 소진·사람 확인 결과 미실행·시간 초과 | 예 |
| `CANCELLED` | 취소됨(이미 일어난 외부 부작용은 되돌리지 않음) | 예 |

### 전이 규칙 (요약, 전체는 `job.schema.json`의 `x-transition-rules`)

- 정식 전이표에 없는 전이는 거부한다(`JOB_STATE_CONFLICT`).
- `WAITING_APPROVAL → RUNNING`: 승인 토큰을 DB 트랜잭션으로 **원자적 1회 소비**하고, 실행 직전 `args_hash`·`policy_version`·`recipe_version`·`tenant_id`·대상·화면 해시를 재검증한다. 불일치 → `APPROVAL_CONTEXT_MISMATCH`/`APPROVAL_HASH_MISMATCH`/`POLICY_VERSION_CHANGED`(승인 무효, fail-closed).
- **승인 대기 중에는 기기 lease를 잡지 않는다.** 승인 후 실행 직전에 lease를 새로 획득한다(승인 TTL이 더 길어도 `LEASE_EXPIRED` 연쇄 없음).
- `WAITING_HUMAN_CONFIRM → COMPLETED`: 소유자가 "실행됨"을 확인(남은 단계가 있으면 RUNNING으로 이어 감).
- `WAITING_HUMAN_CONFIRM → RETRYABLE`은 **없다**: "미실행" 확인 시 기존 job을 재활용하지 않고 **새 job(새 idempotency_key)** 을 만들고 `relatedJobId`로 연결한다.
- `WAITING_HANDOFF → RUNNING`은 인계 완료를 데몬이 검증한 뒤에만(예: 스냅샷에 챌린지가 사라짐).
- `INTERRUPTED`: 마지막 단계가 부작용 전 실패임이 증거로 확인되면 `RETRYABLE`, 아니면 `WAITING_HUMAN_CONFIRM`.
- `RETRYABLE`은 `retryable=true` 오류이고 **부작용(주입·전송) 전 실패가 확인된 경우에만**. `unknown`은 절대 자동 재시도하지 않는다.
- 재시도 기본: 최대 3회, 백오프 2s → 8s → 30s(±20% 지터). 같은 단계·같은 멱등키로 재시도.
- `WAITING_*` 상태도 `expiresAt`이 지나면 `FAILED`로 마감한다(`APPROVAL_EXPIRED`/`HANDOFF_TIMEOUT`/`HUMAN_CONFIRM_TIMEOUT`). 만료된 job(`JOB_EXPIRED`)은 재개하지 않는다.
- 동시성: job 단위 잠금, 테넌트별·기기별 동시 실행 한도(`CONCURRENT_JOB_LIMIT`), 동일 기기 단일 writer, 중복 제출의 원자적 등록.
- job의 `tenant_id`를 바꿀 수 없다. 다른 테넌트는 자기 job만 조회·취소·결과 조회할 수 있다.
- `stateRef`(단계 간 넘기는 참조)는 원문 데이터가 아니라 짧은 참조 ID만. 기기 재연결(`DEVICE_RECONNECTED`)·TTL 만료·새 lease에서 무효가 될 수 있다.

## 2. 승인 (approval)

- 승인은 **MCP 도구가 아니다**. 소유자가 PC의 트레이/`127.0.0.1` 승인 UI에서만 결정한다(P2).
- 승인 토큰: 1회용, 짧은 만료(기본 300초, 최대 600초), `args_hash` + `policy_version` + `recipe_version` + `tenant_id` + `target_ref`에 결박. `token_hash`·`token_used_at`만 저장.
- 레코드에는 `summary`(사람이 읽을 요약 — 인자 원문·비밀값 금지)와 `action`·`target`·`args_hash`가 남는다.
- 상태: `PENDING → APPROVED | DENIED | EXPIRED`. 승인 후 사용되면 `token_used_at`이 찍힌다. 이미 쓰인 토큰은 `APPROVAL_ALREADY_USED`.
- 승인 대기 중 다른 테넌트의 **읽기** 작업은 계속 진행된다(화면 lease·사이트 락이 잡혀 있지 않은 한).

## 3. 감사 (audit)

- append-only JSONL(한 줄 한 레코드) + SQLite 인덱스. 각 레코드는 `prev_hash`와 `hash`로 해시 체인을 이룬다.
- 레코드 필드: `seq, ts, tenant_id, session_id, job_id, tool, args_hash, approval_id, outcome, duration_ms, screen_ref, prev_hash, hash`.
- **인자 원문·입력 텍스트·화면 원문은 저장하지 않는다**(해시·참조만). `screen_ref`는 캡처 참조(7일 TTL) 또는 null.
- `args_hash = HMAC-SHA256(데몬 비밀 솔트, canonical_json(args))` — 저엔트로피 인자(전화번호·짧은 답장·URL)의 사전공격 방지.
- `hash = sha256(prev_hash + "\n" + canonical_json(record_without_hash))`. `canonical_json`은 키 정렬·공백 없는 UTF-8 JSON.
- **fail-closed**: 쓰기 작업은 레코드 append·flush(체인 연결) 뒤에만 실행한다. 기록 실패 → `AUDIT_WRITE_FAILED`(별칭 `AUDIT_UNAVAILABLE`)로 거부. 외부 앵커(별도 백업)에 마지막 seq/hash를 주기 기록.
- `audit.query`는 자기 테넌트 레코드만(다른 테넌트 것의 존재도 노출하지 않음), `audit.verify`는 체인 무결성만 확인.

## 4. 테넌트·세션

- 테넌트는 MCP 클라이언트 등록 단위다(v0: `antigravity-cli` 개인 홈. 회사 태블릿: `antigravity-cli-corp`).
- 테넌트 id·스코프는 **인증된 세션에서 서버가 결정**한다(요청의 `tenant_id`를 믿지 않음).
- 테넌트 토큰은 **SHA-256 해시만** 저장한다. 원문 토큰은 발급 시 1회만 보여 준다.
- 세션은 호스트 프로세스의 연결 1회마다 새로 만든다. `last_seen_at`은 감사·디버그용.
- `revoked_at`이 있으면 그 테넌트의 모든 호출이 `TENANT_REVOKED`로 거부된다(Revoke All).
- 스코프: `read`, `job:write`, `device:lease`, `device:read`, `device:act`, `web:read`, `web:act`, `audit:read`, `recipe:<name>`. 레시피 실행은 테넌트 스코프 ∩ 레시피 `requiresScopes`.
