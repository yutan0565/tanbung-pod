# ADR 0003 — 프로토콜 계약 v1 초안: GPT·Gemini 교차 검토와 반영

- 상태: 채택 (2027-01-02) — v1 초안은 **리뷰 반영본**이며 아직 draft
- 관련: [`protocol/`](../../protocol/README.md) · [`docs/security-model.md`](../security-model.md)

## 맥락

프로토콜 계약(MCP 도구 스키마·결과 봉투·job 상태머신·승인·감사·정책 스키마·Device Bridge)을 확정 전에, 같은 익명 프롬프트로 ChatGPT와 Gemini에 교차 검토를 받았다. 질문 골자: ① 도구·스코프·결과계약·상태머신·승인·감사·정책 스키마의 구멍(빠진 상태·전이, 경쟁조건, 재시도 시 중복 실행, 재개 문제) ② 보안 위험(승인 우회·권한 상승·프롬프트 인젝션·감사 회피·토큰·혼동 공격) ③ 빠진 오류 케이스·도구 ④ 지금 바로 고칠 것 TOP 5. 개인정보·계정정보 없음.

- ChatGPT 대화: <https://chatgpt.com/c/6b37c823-7ff4-83ec-974f-74768809b322> — 제목 "프로토콜 검토"
- Gemini 대화: <https://gemini.google.com/app/7a088a3cd263d2c8> — 제목 "AI 허브 프로토콜 검토 - Google Gemini"

## 공통점 (둘 다 지적)

1. **`INTERRUPTED`(크래시·재부팅) 뒤 무조건 `RETRYABLE` 재개는 위험.** 입력 주입 직후 크래시면 이미 실행됐을 수 있다 → 주입 전후 "실행 경계" 증거를 남기고 불분명하면 `WAITING_HUMAN_CONFIRM`으로.
2. **`unknown`은 자동 재실행 금지**를 계약의 정답으로 못 박아야 한다.
3. **승인 원자성·결속 강화**: 승인 후 인자·정책·레시피가 바뀌면 무효. `args_hash`만으로 부족 → `policy_version`·`recipe_version`·`tenant_id`·대상(패키지/도메인)·화면 해시까지 결박, 토큰 소비와 실행권 획득을 한 트랜잭션으로 1회.
4. **lease fencing token**: 이전 holder의 늦은 명령을 막기 위해 단조 증가 `lease_epoch`를 모든 실행 명령에 포함.
5. **감사 fail-closed**: 감사 기록을 확보하지 못하면 쓰기 작업을 실행하지 않는다.
6. **감사 `args_hash`는 솔트/HMAC**: 전화번호·짧은 답장·URL 등 저엔트로피 값은 비솔트 해시로 사전공격 가능 → HMAC-SHA256. 화면 해시도 노출 제한.
7. **권한 상승 차단**: 레시피가 요구하는 스코프는 테넌트 스코프와 교집합만 허용(confused deputy 방지). 테넌트는 요청 값이 아니라 인증 세션에서 서버가 결정.
8. **웹 SSRF**: `web.open`에 허용 도메인 핀닝·내부망/루프백/메타데이터 IP 차단·리다이렉트 재검증.
9. **위험한 Device Bridge API**: `files.push/pull` 샌드박스·경로 정규화·심볼릭 링크 차단, `clipboard.*`는 기본 비활성, `notification.reply`는 발송 승인, `screen.capture` TTL, `app.launch`는 허용 목록.
10. **빠진 오류 코드**: `LEASE_STALE`, `SCREEN_CHANGED`, `APP_NOT_FOREGROUND`, `APP_CRASHED`, `ADB_DISCONNECTED`, `DEVICE_RECONNECTED`, `JOB_EXPIRED`, `JOB_ALREADY_RUNNING`, `JOB_STATE_CONFLICT`, `APPROVAL_HASH_MISMATCH`, `APPROVAL_ALREADY_USED`, `APPROVAL_CONTEXT_MISMATCH`, `POLICY_VERSION_CHANGED`, `RECIPE_DISABLED`, `RECIPE_HASH_MISMATCH`, `RECIPE_NOT_FOUND`, `AUTH_FAILED`, `SESSION_EXPIRED`, `AUDIT_WRITE_FAILED`/`AUDIT_UNAVAILABLE`, `WORKER_TIMEOUT`, `WORKER_PROTOCOL_ERROR`, `DESTINATION_BLOCKED`/`SSRF_BLOCKED`/`DOMAIN_NOT_ALLOWED`, `HANDOFF_TIMEOUT`, `HUMAN_CONFIRM_TIMEOUT`, `CONCURRENT_JOB_LIMIT`.
11. **빠진 도구**: `tanbungpod.job_list`, `tanbungpod.job_result`, `tanbungpod.pause_status`, `policy.status`, `recipe.describe`, `audit.verify`, `worker.status`, `device.swipe`, `device.wait`, `lease.status`, `web.close`, (선택) `approval.list`, `recipe.inspect`/`dry_run` — 모두 조회·정리용. 승인 결정·정책 쓰기는 계속 로컬 UI에만.
12. **결과 봉투의 `retryable` 의미 충돌**: 쓰기 도구는 `retryable=false`인데 job은 내부 재시도 3회 → **`request_retryable`(같은 MCP 요청 재제출 가능?)과 `job_retryable`(데몬 내부 재시도 가능?)** 분리. `PENDING_APPROVAL`은 "접수는 성공, 부작용은 not_sent" 이므로 **`request_status`(accepted|rejected)와 `side_effect`(sent|not_sent|unknown)** 를 분리.
13. `WAITING_HANDOFF`에서 복귀는 인계 완료를 검증한 뒤에만. `WAITING_*` 상태의 만료 전이를 명시.
14. **동시성**: job 단위 잠금, 테넌트별 실행 제한, 동일 기기 단일 writer, 중복 제출의 원자적 등록.

## 갈린 점 / 채택 판단

| 논점 | ChatGPT | Gemini | 채택 |
|---|---|---|---|
| 감사 fail-closed 코드명 | `AUDIT_WRITE_FAILED` | `AUDIT_UNAVAILABLE` | 둘 다 별칭으로 두고 기본 `AUDIT_WRITE_FAILED` |
| 승인 불일치 코드 | `APPROVAL_HASH_MISMATCH`+`POLICY_VERSION_CHANGED` | `APPROVAL_CONTEXT_MISMATCH` | `APPROVAL_CONTEXT_MISMATCH`(대표) + 세부 코드 유지 |
| 웹 차단 코드 | `DESTINATION_BLOCKED` | `SSRF_BLOCKED`, `DOMAIN_NOT_ALLOWED` | 셋 다 정의(의미 구분) |
| `job_cancel` 스코프 | (지적 없음) | `read`에 있는 건 오배치 → 쓰기 스코프 `job:write`로 | **채택**: `job_cancel`은 `job:write` 스코프로 이동 |
| rate limit 위치 | (지적 없음) | 승인 게이트 뒤라 부하 유발 → 앞당기기 | **채택**: Pause·테넌트 검증 직후로 이동 |
| `WAITING_HUMAN_CONFIRM`의 "실행됨" 확인 | `CONFIRMED_EXECUTED → COMPLETED` | receipt/unknown 잠금 확인 후 재개 | **채택**: `WAITING_HUMAN_CONFIRM → COMPLETED`(소유자가 실행됨 확인) 전이 추가, "미실행"은 새 job(새 키)으로 만들고 `relatedJobId`로 연결 |
| 화면 해시 전달 | `expectedScreenHash` TOCTOU → lease 안 직렬화 | MCP `device:act`에 `expected_screen_hash` 규격 누락 | **채택**: `device.tap/type/swipe`에 `expected_screen_hash` 명시, lease 안에서 비교+주입 |
| lease TTL vs 승인 TTL 불일치 | fencing token | 승인(최대 600초) > lease(최대 300초)라 승인 직후 `LEASE_EXPIRED` 연쇄 | **채택**: 실행 직전 lease 재획득(승인 대기 중 lease를 잡지 않음) 규칙 명시 |

## 반영한 파일

- `protocol/mcp/tools.v1.json` — 도구 추가(`job_list`, `job_result`, `pause_status`, `policy.status`, `recipe.describe`, `audit.verify`, `worker.status`, `device.swipe`, `device.wait`, `lease.status`, `web.close`), `job_cancel` 스코프 `job:write`, `device.*`에 `expected_screen_hash`, `web.open`에 SSRF 규칙.
- `protocol/mcp/errors.v1.json` — 위 오류 코드 추가.
- `protocol/mcp/result-contract.md` — 봉투 확장(`request_status`, `job_state`, `side_effect`, `retry_policy`, `request_retryable`, `job_retryable`), `PENDING_APPROVAL` 의미 분리.
- `protocol/jobs/README.md`·`job.schema.json` — 상태 전이(INTERRUPTED 분기, WAITING_HUMAN_CONFIRM→COMPLETED, 만료 전이), `relatedJobId`·`leaseEpoch` 필드, 재시도 규칙(부작용 전 실패만).
- `protocol/jobs/approval.schema.json` — `policyVersion`, `recipeVersion`, `targetRef`, 원자적 single-use 소비.
- `protocol/jobs/audit.schema.json` — `args_hash`는 HMAC-SHA256, fail-closed, `audit.verify`.
- `protocol/jobs/tenant.schema.json` — `job:write` 스코프, 테넌트는 세션에서 결정.
- `protocol/device-bridge/v1/` — `lease_epoch` fencing, `LEASE_STALE`, 추가 오류 코드.
- `protocol/policy/policy.schema.json`·`policy.example.yaml` — 평가 순서(rate limit 앞당김), `deniedServices`(회사 테넌트), 금융 앱 가드.
- `docs/security-model.md` — 위 완화 반영.

## 남은 것(구현 시 확인)

- `stateRef`의 참조 무결성·TTL·재연결 무효화 규칙 → 구현 문서(`docs/ops/`)에서 확정.
- `allow_once`의 유효 범위는 `tenant + recipe + action + target + job` 단위로 정의(채택).
- 해시·토큰 상수(HMAC 솔트 보관 위치)는 구현 ADR로.
