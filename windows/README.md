# windows/

집의 항상 켜 둔 Windows PC에서 도는 부분입니다. **구현 전** — 아직 코드는 없습니다.

## 현재 상태 (2027-01-02)

- 있는 것: 설계 문서([`../docs/`](../docs/README.md)), 프로토콜 계약 초안 v1([`../protocol/`](../protocol/README.md)) — 이 폴더가 구현할 계약(`protocol/mcp/tools.v1.json`, `protocol/jobs/`, `protocol/policy/`, `protocol/recipes/`).
- 없는 것: 코드. `src/tanbungpod/`·`tests/`·`pyproject.toml` 모두 아직 없다.
- v0 호스트는 **Antigravity CLI(`agy`)를 로컬 stdio**로 붙인다(`agy mcp add tanbungpod -- <경로>/tanbungpod-mcp`). 클라우드 웹 커넥터·공개 터널은 v0 범위 밖.
- 원격 접속(조건부): Tailscale Personal로 PC 데몬 포트만 tailnet ACL로 허용([`../docs/ops/remote-tablet.md`](../docs/ops/remote-tablet.md)).
- 구현 시작 순서와 규칙: [`../docs/agent-handbook.md`](../docs/agent-handbook.md) §6.

## 맡을 역할

PC 데몬은 모든 실행의 오케스트레이터이자 진실의 원본(SSOT)입니다. Windows 서비스로 부팅 시 자동 시작하는 것을 목표로 합니다.

- MCP 게이트웨이(stdio v0): `protocol/mcp/tools.v1.json`의 도구를 노출하고, 정책 판단은 PC 데몬에 맡긴다(얇은 어댑터).
- Antigravity CLI(`agy`) → MCP 도구 → PC 데몬 → Device Bridge → 공기계/주 핸드폰(허용 범위) 흐름의 본체.
- 토스·뱅킹·간편인증 등 금융·인증 앱 가드(`protectedApps`)와 회사 테넌트(`antigravity-cli-corp`) 스코프 축소를 코드로 강제한다.

- **데몬**: 작업 큐(SQLite WAL), 정책 엔진, 승인 게이트 + 로컬 승인 UI, append-only 감사 로그, 자격증명 브로커(Windows Credential Manager/DPAPI), ADB 기기 관리, 브라우저 워커(Playwright/Chromium), 사이트·계정별 락, 스케줄러, 레시피 러너
- **MCP 서버**: 로컬 호스트용 stdio와 `127.0.0.1` Streamable HTTP(+OAuth 2.1). 도구 스키마는 `protocol/`의 파일을 따릅니다
- **CLI**: `tanbungpodctl` (status, jobs, approve, audit 등)

## 예정 구조 (설계서 §10)

```
windows/
├── README.md
├── pyproject.toml        # (제안: Python 3.13 + uv) — 스택은 미해결 결정
├── src/tanbungpod/
│   ├── daemon/ devicemgr/ jobs/ policy/ approvals/ audit/ creds/
│   ├── browser/ mcp/ cli/
├── tests/
└── packaging/            # WinSW/NSSM 서비스 스크립트, 설치 스크립트
```

실제 개인 데이터(정책 값, 레시피 인스턴스, 자격증명, 감사 로그, 브라우저 프로필, 화면 캡처)는 레포 밖 `%LOCALAPPDATA%\tanbungpod\`에 둡니다. 레포에는 스키마와 익명 예시만 들어갑니다.
