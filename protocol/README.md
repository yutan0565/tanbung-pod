# protocol/

`windows/`와 `android/`가 함께 검증하는 **공통 상호작용 계약**(언어 중립 JSON Schema)을 두는 폴더입니다. **구현 전** — 아직 스키마 파일은 없습니다.

## 맡을 역할

어느 한쪽 소유가 아니라 공통 계약입니다. `windows/` 코드와 `android/` 브리지·APK가 같은 버전의 스키마를 로드해 검증합니다. 스키마를 바꿀 때는 `v2` 폴더 추가 + ADR 1장 + 양쪽 테스트 통과가 규칙입니다.

## 예정 구조 (설계서 §10)

```
protocol/
├── README.md
├── device-bridge/v1/   # Device Bridge: methods, schemas, outcomes, errors
├── mcp/                # tools.v1.json, errors.v1.json, result-contract.md
├── jobs/               # job 상태머신, approval 토큰, audit 레코드, tenant·session
├── policy/             # policy.schema.json + 예시(익명)
├── recipes/            # 레시피 스키마 + 예시(익명)
└── fixtures/           # 계약 테스트용 JSON 예시
```

경계별 계약 요약:

| 경계 | 프로토콜 | 산출물 |
|---|---|---|
| AI 호스트 ↔ MCP 게이트웨이 | MCP stdio / Streamable HTTP + OAuth 2.1 | `protocol/mcp/tools.v1.json`, `errors.v1.json` |
| MCP 게이트웨이 ↔ PC 데몬 | 로컬 루프백 JSON-RPC | `protocol/jobs/` |
| PC 데몬 ↔ Android 단말 | ADB + Device Bridge JSON-RPC | `protocol/device-bridge/v1/` |
| 정책·레시피 ↔ PC 데몬 | YAML + JSON Schema | `protocol/policy/`, `protocol/recipes/` |

레포에는 스키마와 익명 예시만 둡니다. 실제 정책 값·레시피 인스턴스·자격증명은 레포 밖에 둡니다.
