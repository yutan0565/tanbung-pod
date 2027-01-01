# tanbungpod

**집 PC와 안드로이드 공기계를 연결해, 어떤 AI 비서 호스트든 MCP로 붙여 쓸 수 있게 하는 개인 AI 허브.**

> 상태: **설계 초안 v0.1 · 코드 미구현** (2027-01-02)
> 지금 이 저장소에는 설계 문서와 폴더 자리표시만 있습니다. 실행 코드는 아직 없습니다.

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

자세한 내용은 설계 문서를 보세요.

## 저장소 구성

| 폴더 | 역할 | 현재 |
|---|---|---|
| [`windows/`](windows/README.md) | 집 Windows PC 쪽 — 데몬(오케스트레이터), MCP 서버, 정책 엔진, 승인 UI, 브라우저 워커 | 구현 전 |
| [`android/`](android/README.md) | 초기화한 안드로이드 공기계 쪽 — ADB 브리지, (선택) 에이전트 앱 | 구현 전 |
| [`protocol/`](protocol/README.md) | 공통 상호작용 계약 — MCP 도구 스키마, Device Bridge, job·approval·audit, 정책·레시피 스키마 | 구현 전 |
| [`docs/`](docs/README.md) | 설계 문서·핸드북·운영 문서 | 설계 초안 있음 |

각 폴더의 `README.md`에 그 폴더가 맡을 역할이 짧게 정리되어 있습니다.

## 문서

- **[`docs/design.md`](docs/design.md)** — tanbungpod 설계서 (초안 v0.1, 검토용). 목표와 비목표, 계층 아키텍처(L1~L4), 보안·권한 모델, 정직한 한계, 운영, 세팅 체크리스트, 마일스톤, 미해결 결정, 참고 자료를 담고 있습니다.
- 앞으로 추가될 문서: `docs/architecture.md`, `docs/security-model.md`, `docs/limits-and-policy.md`, `docs/agent-handbook.md`, `docs/ops/*`, `docs/adr/*` (설계서 §10의 계획).

## 미해결 결정

설계서 §11에 아직 정해지지 않은 결정이 있습니다.

- **스택**: Windows 데몬 Python 3.13 + uv (제안) vs Go/Rust, Android는 ADB + uiautomator2/scrcpy만 (제안) vs 에이전트 APK 동반
- **클라우드 AI 호스트 연결 방식**: v0 로컬 stdio만 → tailnet 전용 → 공개 HTTPS 터널 + OAuth 2.1 중 어디까지

레포 공개 범위는 **공개(public)**, 라이선스는 **MIT**로 정했습니다.

## 라이선스

[MIT](LICENSE) © tanbungpod contributors
