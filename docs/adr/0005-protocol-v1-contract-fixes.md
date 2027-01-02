# ADR 0005 — 프로토콜 계약 v1 초안 자동 검증 결함 수정

- 상태: 채택 (2027-01-02)
- 관련: [`protocol/`](../../protocol/README.md) · [`ADR 0003`](./0003-protocol-v1-cross-review.md) · [`docs/ops/builder-brief.md`](../ops/builder-brief.md)

## 맥락

`windows/` 1단계 계약 검증기(`contracts/`) 구현 직전, `protocol/` v1 초안(`status: draft`)의 모든 JSON Schema와 예시·fixture를 JSON Schema Draft 2020-12 및 해시 체인 수식으로 자동 검증한 결과 아래 3건의 내부 불일치가 발견됐다. 모두 ADR 0003 반영 과정에서 누락·불일치된 v1 초안 내부 결함이며, 깨지는 변경(필수 필드 삭제·이름 변경)이 아니다.

## 결정

1. **`protocol/policy/policy.schema.json` `$defs.Scope` 보강**
   - `job:write`, `device:lease`를 정규식에 추가해 `protocol/jobs/tenant.schema.json`, `protocol/mcp/tools.v1.json`, `protocol/policy/policy.example.yaml`과 일치시킨다.
2. **`protocol/fixtures/audit_chain_2records.json` `seq=2` 해시 재계산**
   - `protocol/jobs/audit.schema.json`의 `x-hash-chain` 수식(`sha256(prevHash + "\n" + canonical_json(record without hash))`)으로 재계산한 값(`379dde1dc5a1d3e672da9674aa49912ecc1275dcdff0ad3d5520bbed6dc26cfc`)으로 갱신한다(`seq=1`은 기존 값 그대로 일치).
3. **`protocol/device-bridge/v1/outcomes.json` 예시 JSON-RPC 오류 코드 정렬**
   - 예시의 `DEVICE_LOCKED`(-32012 → -32033)와 `OUTCOME_UNKNOWN`(-32021 → -32047)을 `protocol/device-bridge/v1/errors.json` 정의에 맞춘다.

## 결과

- `protocol/fixtures/*.json`, `protocol/policy/policy.example.yaml`, `protocol/recipes/example.read-mail-summary.yaml` 전체가 v1 스키마 및 해시 체인 계약 검증을 0 오류로 통과한다.
- v1 내 비파괴 수정이므로 `v2/` 분기는 만들지 않는다.
