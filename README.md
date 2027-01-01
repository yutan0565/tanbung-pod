# tanbungpod

**집 PC와 안드로이드 공기계를 연결해, 어떤 AI 비서 호스트든 MCP로 붙여 쓸 수 있게 하는 개인 AI 허브.**

> 상태: **설계 초안 v0.2 · 프로토콜 계약 v1 초안 · 코드 미구현** (2027-01-02)
> 지금 이 저장소에는 설계 문서, 프로토콜 계약(JSON Schema·예시·fixture), 폴더 자리표시가 있습니다. 실행 코드는 아직 없습니다.

---

## 무엇인가

- 집에 항상 켜 둔 **Windows PC를 "몸"**(오케스트레이터·진실의 원본)으로,
- USB에 상시 연결한 초기화 **공기계 Android를 "손"**(화면·입력·알림)으로 두고,
- ChatGPT · Gemini · Claude · Codex · 자체 LLM 등 **어떤 AI 호스트든 MCP로 붙였다 뗄 수 있는** 개인 AI 허브.

핵심 원칙은 이렇습니다.

1. **AI 벤더는 교체 가능한 클라이언트**다. 벤더가 바뀌어도 도구 스키마·작업 이력·자격증명·정책은 남는다.
2. **PC 데몬이 작업 기록·자격증명·정책의 원본(SSOT)** 이다. Android는 독립 에이전트가 아니라 PC가 제어하는 실행 장치다.
3. **MCP는 도구 인터페이스이지 보안 경계가 아니다.** 결제·발송·계정 변경은 PC 정책 엔진과 사람 승인이 결정한다.
4. **정직한 선**: 사이트 정책·자동화 탐지·캡차·에뮬레이터 차단은 우회하지 않는다. 사람이 필요한 순간은 **사람 인계(Take Control)** 로 넘긴다.
5. **금융 앱·본인 인증은 에이전트가 읽거나 조작하지 않는다.** 인증은 소유자가 메인폰에서 직접 한다. 회사 세션(테넌트)에는 업무 범위만 허용한다.

자세한 내용은 설계 문서를 보세요.

## 저장소 구성

| 폴더 | 역할 | 현재 |
|---|---|---|
| [`windows/`](windows/README.md) | 집 Windows PC 쪽 — 데몬(오케스트레이터), MCP 서버, 정책 엔진, 승인 UI, 브라우저 워커 | 구현 전 |
| [`android/`](android/README.md) | 초기화한 안드로이드 공기계 쪽 — ADB 브리지, (선택) 에이전트 앱 | 구현 전 |
| [`protocol/`](protocol/README.md) | **공통 상호작용 계약** — MCP 도구 스키마, Device Bridge v1, job·approval·audit·tenant, 정책·레시피 스키마, fixture | **초안 v1 있음** |
| [`docs/`](docs/README.md) | 설계 문서·핸드북·운영 문서·ADR | **설계 초안 v0.2 있음** |
| [`scripts/`](docs/ops/repo-safety.md) | 공개 레포 안전 점검(`check-public-safety.py`), 훅 설치 | 있음 |
| [`.githooks/`](docs/ops/repo-safety.md) | pre-commit / pre-push 훅(개인정보·비밀값 차단) | 있음 |

## 문서

- **[`docs/design.md`](docs/design.md)** — tanbungpod 설계서 (초안 v0.2, 검토용). 목표·비목표, 계층 아키텍처(L1~L4), 보안·권한, 정직한 한계, 운영, 세팅 체크리스트, 마일스톤, 결정 현황, 참고 자료 + 공개 문서 보충(§13: 회사 태블릿 텍스트 우선 시나리오, PC→폰 제어, 연락 채널, 금융 가드, 공개 레포 안전).
- [`docs/architecture.md`](docs/architecture.md) — L1~L4, 데이터 모델, 인터페이스
- [`docs/security-model.md`](docs/security-model.md) — 경계·권한·승인·감사·위험·완화
- [`docs/limits-and-policy.md`](docs/limits-and-policy.md) — 정직한 한계, ToS 선, 금융·인증 가드, 테넌트별 스코프
- [`docs/agent-handbook.md`](docs/agent-handbook.md) — **어떤 AI 호스트든 붙으면 먼저 읽는 문서**
- [`docs/email-templates.md`](docs/email-templates.md) — 연락 채널 원칙(전화는 허용 시만, 메일 우선) + 한국어·일본어·영어 문의 메일 템플릿
- [`docs/ops/windows-setup.md`](docs/ops/windows-setup.md) · [`device-setup.md`](docs/ops/device-setup.md) · [`remote-tablet.md`](docs/ops/remote-tablet.md) · [`repo-safety.md`](docs/ops/repo-safety.md)
- [`docs/adr/`](docs/adr/) — 결정 기록: [0001 PC 중심·단일 레포](docs/adr/0001-pc-centric-single-repo.md) · [0002 v0 호스트 Antigravity CLI](docs/adr/0002-v0-host-antigravity-cli.md) · [0003 프로토콜 v1 교차 검토](docs/adr/0003-protocol-v1-cross-review.md) · [0004 원격 접속·회사 태블릿](docs/adr/0004-remote-access-tailscale.md)

### 프로토콜 계약 (`protocol/`)

- [`protocol/mcp/tools.v1.json`](protocol/mcp/tools.v1.json) · [`errors.v1.json`](protocol/mcp/errors.v1.json) · [`result-contract.md`](protocol/mcp/result-contract.md)
- [`protocol/device-bridge/v1/`](protocol/device-bridge/v1/methods.json) — `methods.json` · `schemas.json` · `outcomes.json` · `errors.json`
- [`protocol/jobs/`](protocol/jobs/README.md) — `job.schema.json` · `approval.schema.json` · `audit.schema.json` · `tenant.schema.json`
- [`protocol/policy/`](protocol/policy/policy.example.yaml) — `policy.schema.json` + 익명 예시
- [`protocol/recipes/`](protocol/recipes/recipe.schema.json) — `recipe.schema.json` + 익명 예시
- [`protocol/fixtures/`](protocol/fixtures/) — 계약 테스트용 JSON 예시

## 정해진 것 · 남은 결정

**정해진 것 (2027-01-02)**

- **레포 공개 범위**: 공개(public), 라이선스 **MIT**
- **v0 AI 호스트**: **Antigravity CLI(`agy`)** — Google 계정 하나로 통일(무료 주간 한도 → 부족 시 Google AI Pro)
- **호스트 연결 범위 (v0)**: 로컬 stdio만 (클라우드 웹 커넥터·공개 HTTPS 터널·OAuth 2.1은 후속 옵션)
- **스택 (제안 채택, 구현 시작 시 확정)**: Windows 데몬 Python 3.13 + uv, Android 1단계 ADB + uiautomator2/scrcpy만 (APK 없이)
- **금융·본인 인증**: 에이전트가 읽거나 조작하지 않음. 인증은 소유자가 메인폰에서 직접. 회사 세션은 업무 범위만
- **원격 접속**: Tailscale Personal 조건부(공기계는 tailnet 제외, PC만 ACL). 사내 Wi-Fi에서 집 PC 도달은 **미확인** — 스모크 체크 후 확정
- **듀얼부팅 리눅스는 쓰지 않고 WSL만**, 1TB 전체를 윈도우로

**남은 결정 (구현 들어갈 때)**: 스택을 그대로 갈지, `windows/`와 `android/` 중 어느 쪽에 먼저 코드를 쓸지 (설계 기본값: `windows/`). 자세한 내용은 설계서 §11을 보세요.

## 공개 레포 안전 점검

이 저장소는 공개(public)입니다. 실사용 값(실명·전화·이메일·주소·핸들·예약 코드·토큰/키 등)을 절대 넣지 않습니다.

```bash
bash scripts/install-git-hooks.sh                  # pre-commit·pre-push 훅 활성화
cp scripts/public-safety-deny.example.txt .public-safety-deny.txt   # 로컬 전용 deny 목록(커밋 안 됨)
python3 scripts/check-public-safety.py --all       # 수동 점검
```

훅/스크립트가 패턴(토큰·전화·주민번호·이메일·개인 대화 링크·로컬 경로·예약 코드 형태·로컬 deny 목록)을 검사해 걸리면 커밋·푸시를 막고 목록만 출력합니다. 자세한 규칙·사용법: [`docs/ops/repo-safety.md`](docs/ops/repo-safety.md)

## 라이선스

[MIT](LICENSE) © tanbungpod contributors
