# protocol/

`windows/`와 `android/`가 함께 검증하는 **공통 상호작용 계약**(언어 중립 JSON Schema)을 두는 폴더입니다.
**초안 v1 있음**(2027-01-02, GPT·Gemini 교차 검토 반영 — [`docs/adr/0003-protocol-v1-cross-review.md`](../docs/adr/0003-protocol-v1-cross-review.md)). 구현 코드는 아직 없습니다.

## 구성

```
protocol/
├── README.md                     # 이 파일 — 버전 규칙·호환성·검증
├── device-bridge/v1/
│   ├── methods.json              # 메서드 목록·lease(fencing)·전송
│   ├── schemas.json              # 요청/응답·result 타입 JSON Schema ($defs)
│   ├── outcomes.json             # sent/not_sent/unknown + receipt 계약
│   └── errors.json               # Device Bridge 오류 코드
├── mcp/
│   ├── tools.v1.json             # MCP 도구 목록·입력 스키마·스코프
│   ├── errors.v1.json            # MCP 오류 코드·전송 규칙
│   └── result-contract.md        # 결과 봉투·outcome 규칙
├── jobs/
│   ├── README.md                 # job 상태머신·승인·감사·테넌트 규칙
│   ├── job.schema.json           # job 레코드·전이표·재시도 정책
│   ├── approval.schema.json      # 승인 레코드·1회용 토큰·문맥 결박
│   ├── audit.schema.json         # append-only 감사 레코드·해시 체인
│   └── tenant.schema.json        # 테넌트·세션·토큰(해시만)
├── policy/
│   ├── policy.schema.json        # 정책 YAML의 JSON Schema·평가 순서
│   └── policy.example.yaml       # 익명 예시(금융 가드·회사 테넌트·보호 앱)
├── recipes/
│   ├── recipe.schema.json        # 레시피 스키마
│   └── example.read-mail-summary.yaml   # 익명 예시
└── fixtures/                     # 계약 테스트용 JSON 예시(3개)
    ├── job_waiting_approval.json
    ├── mcp_result_pending_approval.json
    ├── mcp_result_unknown.json
    └── audit_chain_2records.json
```

## 경계별 계약 요약

| 경계 | 프로토콜 | 산출물 |
|---|---|---|
| AI 호스트 ↔ MCP 게이트웨이 | MCP stdio(v0) / Streamable HTTP + OAuth 2.1(후속) | `mcp/tools.v1.json`, `mcp/errors.v1.json`, `mcp/result-contract.md` |
| MCP 게이트웨이 ↔ PC 데몬 | 로컬 루프백 JSON-RPC(런치 비밀 토큰) | `jobs/` |
| PC 데몬 ↔ Android 단말 | ADB + Device Bridge JSON-RPC | `device-bridge/v1/` |
| 정책·레시피 ↔ PC 데몬 | YAML + JSON Schema | `policy/`, `recipes/` |

## 버전·호환성 규칙

- 각 파일은 `$id`에 `urn:tanbungpod:protocol:<영역>:v1` 형식의 URN을 쓰고, `schemaVersion`은 `메이저.마이너.패치`(현재 `1.0.0`), `status`는 `draft`/`stable`을 둔다.
- **같은 v1 안에서 허용**: 설명·제목 수정, 선택(optional) 필드 추가, 오류 코드 추가, 도구 추가(스코프가 명시된 경우), 문서 보강.
- **깨지는 변경**: 필수 필드 변경·삭제, 의미 변경, 스코프 이름 변경, 도구 이름 변경 → **새 폴더 `v2/`** + ADR 1장 + 양쪽(`windows/`·`android/`) 계약 테스트 통과.
- `protocol/`의 변경은 `docs/adr/`에 ADR을 남기고 PR 설명에 어떤 스키마가 바뀌었는지 적는다.
- fixture(`fixtures/`, `policy.example.yaml`, `example.read-mail-summary.yaml`)는 스키마·예시와 함께 갱신한다.
- 스키마 검증: 지금은 Python `json`·`yaml` 파싱으로만 확인한다(구현 시작 시 `jsonschema`/pydantic으로 CI 검증 추가). 예: `python3 -m json.tool protocol/mcp/tools.v1.json > /dev/null`.

## 절대 원칙 (계약에 새겨진 것)

1. **승인 결정 도구는 없다**(`approval.status` 읽기만). 승인은 PC 로컬 승인 UI에서만.
2. **쓰기 도구는 `outcome: sent | not_sent | unknown` + `idempotency_key`** 필수. `unknown`은 재실행 금지.
3. **승인은 문맥에 결박**: `args_hash`(HMAC-SHA256) + `policy_version` + `recipe_version` + `tenant_id` + 대상(+화면 해시). 실행 직전 재검증, 불일치 시 `APPROVAL_CONTEXT_MISMATCH`.
4. **lease fencing**: `lease_epoch` 단조 증가, 오래된 holder의 명령은 `LEASE_STALE`.
5. **감사 fail-closed**: 감사 기록 성공 후에만 쓰기 실행. 인자 원문·입력·화면 원문은 저장하지 않는다(해시·참조만).
6. **기본 거부 + 테넌트 스코프 ∩ 레시피 스코프**. 회사 테넌트는 업무 범위만, 금융·인증은 항상 차단.
7. 레포에는 스키마와 **익명 예시·플레이스홀더**만 둔다. 실제 정책 값·레시피 인스턴스·자격증명·예약 코드는 레포 밖(`%LOCALAPPDATA%\tanbungpod\`)에 둔다.
