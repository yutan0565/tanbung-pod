# docs/

tanbungpod의 설계 문서·핸드북·운영 문서·결정 기록(ADR)을 두는 폴더입니다. 초안 v0.2(2027-01-02) — **코드 미구현.**

| 문서 | 내용 | 상태 |
|---|---|---|
| [`design.md`](design.md) | 설계서 초안 v0.2 — 목표, 계층 아키텍처, 보안·권한, 한계, 운영, 세팅, 마일스톤, 결정 현황, 참고 자료 + §13 공개 문서 보충(회사 태블릿 시나리오, PC→폰 제어, 연락 채널, 금융 가드, 공개 레포 안전) | 있음 |
| [`architecture.md`](architecture.md) | L1~L4, 데이터 모델, 인터페이스 (설계서 §3) | 있음 |
| [`security-model.md`](security-model.md) | 경계·권한·승인·감사·위험·완화 (설계서 §5) | 있음 |
| [`limits-and-policy.md`](limits-and-policy.md) | 정직한 한계, ToS 선, 금융·인증 가드, 테넌트별 스코프 축소 (설계서 §6) | 있음 |
| [`agent-handbook.md`](agent-handbook.md) | 어떤 AI 호스트든 붙으면 먼저 읽는 사용 설명서 + 모든 AI가 지킬 공통 원칙 | 있음 |
| [`email-templates.md`](email-templates.md) | 연락 채널 원칙(전화는 허용 시만, 메일 우선), 문의 메일 작성 원칙, 한국어·일본어·영어 템플릿 | 있음 |
| [`ops/windows-setup.md`](ops/windows-setup.md) | Windows PC 세팅 체크리스트(§8.0 WSL 결정·§8.6 원격 접속·§8.7 사내 Wi-Fi) | 있음 |
| [`ops/device-setup.md`](ops/device-setup.md) | 공기계 세팅, 주 핸드폰 제어 시 주의 | 있음 |
| [`ops/remote-tablet.md`](ops/remote-tablet.md) | 원격 접속(Tailscale 조건부)·회사 태블릿 텍스트 우선 시나리오·스모크 체크 | 있음 |
| [`ops/repo-safety.md`](ops/repo-safety.md) | 공개 레포 안전 규칙·푸시 전 자동 점검(`scripts/check-public-safety.py`) | 있음 |
| [`adr/0001-pc-centric-single-repo.md`](adr/0001-pc-centric-single-repo.md) | PC 중심(SSOT)·단일 레포·공기계=워커 | 채택 |
| [`adr/0002-v0-host-antigravity-cli.md`](adr/0002-v0-host-antigravity-cli.md) | v0 AI 호스트 Antigravity CLI·로컬 stdio | 채택 |
| [`adr/0003-protocol-v1-cross-review.md`](adr/0003-protocol-v1-cross-review.md) | 프로토콜 v1 초안 GPT·Gemini 교차 검토와 반영 | 채택 |
| [`adr/0004-remote-access-tailscale.md`](adr/0004-remote-access-tailscale.md) | 원격 접속 Tailscale 조건부·회사 태블릿 시나리오 | 조건부 |

문서는 한국어로 작성하고, 공개 릴리즈를 염두에 두고 영어 병기 가능하게 쓸 수 있습니다. 설계서의 미해결 결정이 정해지면 `design.md`를 갱신합니다.
공개 문서에는 실사용 값(실명·연락처·예약 코드 등)을 쓰지 않습니다([`ops/repo-safety.md`](ops/repo-safety.md)).
