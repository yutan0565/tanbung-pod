# windows/

집의 항상 켜 둔 Windows PC에서 도는 부분입니다. **구현 전** — 아직 코드는 없습니다.

## 맡을 역할

PC 데몬은 모든 실행의 오케스트레이터이자 진실의 원본(SSOT)입니다. Windows 서비스로 부팅 시 자동 시작하는 것을 목표로 합니다.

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
