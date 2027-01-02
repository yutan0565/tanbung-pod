# windows/

집의 항상 켜 둔 Windows PC에서 도는 부분입니다. **v0 1~2단계 구현 완료(2027-01-02).**

## 현재 상태 (2027-01-02)

- 확정 스택: **Python 3.13 + `uv`** · 공식 MCP SDK · `pydantic` · `jsonschema` · SQLite WAL.
- 구현됨(`src/tanbungpod/`):
  - `contracts/`: `protocol/` v1 스키마·YAML 로더, `pydantic` 모델, Draft 2020-12 및 fixture 계약 검증기
  - `policy/`: 10단계 정책 평가기(`x-evaluation-order`), YAML 로더, 슬라이딩 윈도우 레이트 리미터, `protectedApps`/금융 가드, SSRF·도메인 핀닝 검증기, 레시피 스코프 교집합 검증
  - `approvals/`: SQLite WAL 승인 저장소(1회용 SHA-256 토큰·원자적 소비·`argsHash`/`policyVersion`/`recipeVersion`/`targetRef`/`screenHash` 문맥 결박) + PC 로컬 전용 `127.0.0.1` 승인 UI
  - `audit/`: append-only JSONL SHA-256 해시 체인 + SQLite WAL 인덱스(기동 시 자동 백필) + `HMAC-SHA256` `argsHash` + **fail-closed**(`AUDIT_WRITE_FAILED`)
  - `jobs/`: SQLite WAL 작업 큐, `job.schema.json` 전이표 기반 상태 머신, 멱등키(`IDEMPOTENCY_CONFLICT`), 크래시 복구(`INTERRUPTED` 분기), 대기 만료 처리
  - `devicemgr/`: USB ADB 연결 감시·상태 머신(네트워크 ADB 제외), 단조 증가 `lease_epoch` fencing(`LEASE_STALE`/`LEASE_HELD`/`LEASE_EXPIRED`)
  - `daemon/`: 루프백(`127.0.0.1`) 런치 비밀 토큰 IPC, 영속 Pause · Revoke All 킬 스위치, 레포 밖 데이터 경로(`%LOCALAPPDATA%\tanbungpod\`)
  - `cli/`: `tanbungpodctl status|jobs|approvals|policy-status|audit-verify` JSON 출력
  - `mcp/`: 로컬 stdio MCP 게이트웨이(`PolicyEngine`·`ApprovalStore` 연동, 읽기 도구 `status`/`pause_status`/`policy.status`/`approval.status`/`approval.list`/`job_*`/`worker.status`/`lease.status`/`audit.query`/`audit.verify`, 쓰기 도구는 `APP_GUARDED` 차단 및 `PENDING_APPROVAL` 게이트, 승인 결정 도구 미노출)
- 미구현(후속): `browser/` Playwright 워커, `runner/` 레시피 러너, `creds/` Credential Manager 연동, `android/bridge` v0.
- 후속 검토(v0.2+ 선택): 읽기·모니터링 전용 **MCP Apps** 관제탑 패널(`aux_pane`) 연동. 승인 결정(`approve`/`deny`)·정책 수정·Pause 해제는 계속 PC 로컬 UI 전용으로 유지한다.
- v0 호스트는 **Antigravity CLI(`agy`)를 로컬 stdio**로 붙인다(`agy mcp add tanbungpod -- <경로>/tanbungpod-mcp`). 클라우드 웹 커넥터·공개 터널은 v0 범위 밖.
- 원격 접속(조건부): Tailscale Personal로 PC 데몬 포트만 tailnet ACL로 허용([`../docs/ops/remote-tablet.md`](../docs/ops/remote-tablet.md)).
- 구현 시작 순서와 규칙: [`../docs/ops/builder-brief.md`](../docs/ops/builder-brief.md) · [`../docs/agent-handbook.md`](../docs/agent-handbook.md) §6.

## 빠른 시작 (로컬 개발·검증)

```bash
uv sync --python 3.13
uv run pytest -v
uv run tanbungpodctl status
uv run tanbungpodctl policy-status
uv run python -m tanbungpod.mcp
```

## 맡을 역할

PC 데몬은 모든 실행의 오케스트레이터이자 진실의 원본(SSOT)입니다. Windows 서비스로 부팅 시 자동 시작하는 것을 목표로 합니다.

- MCP 게이트웨이(stdio v0): `protocol/mcp/tools.v1.json`의 도구를 노출하고, 정책 판단은 PC 데몬에 맡긴다(얇은 어댑터).
- Antigravity CLI(`agy`) → MCP 도구 → PC 데몬 → Device Bridge → 공기계/주 핸드폰(허용 범위) 흐름의 본체.
- 토스·뱅킹·간편인증 등 금융·인증 앱 가드(`protectedApps`)와 회사 테넌트(`antigravity-cli-corp`) 스코프 축소를 코드로 강제한다.

- **데몬**: 작업 큐(SQLite WAL), 정책 엔진, 승인 게이트 + 로컬 승인 UI, append-only 감사 로그, 자격증명 브로커(Windows Credential Manager/DPAPI), ADB 기기 관리, 브라우저 워커(Playwright/Chromium), 사이트·계정별 락, 스케줄러, 레시피 러너
- **MCP 서버**: 로컬 호스트용 stdio와 `127.0.0.1` Streamable HTTP(+OAuth 2.1, 후속). 도구 스키마는 `protocol/`의 파일을 따릅니다
- **CLI**: `tanbungpodctl` (`status`, `jobs`, `approvals`, `policy-status`, `audit-verify`)

## 현재 구조

```
windows/
├── README.md
├── pyproject.toml        # Python 3.13 + uv
├── src/tanbungpod/
│   ├── contracts/  policy/  approvals/  audit/  jobs/
│   ├── devicemgr/  daemon/  cli/  mcp/
├── tests/                # contracts · policy · approvals · audit · jobs · devicemgr · cli · mcp_stdio
└── packaging/            # (후속) WinSW/NSSM 서비스 스크립트, 설치 스크립트
```

실제 개인 데이터(정책 값, 레시피 인스턴스, 자격증명, 감사 로그, 브라우저 프로필, 화면 캡처)는 레포 밖 `%LOCALAPPDATA%\tanbungpod\`에 둡니다. 레포에는 스키마와 익명 예시만 들어갑니다.
