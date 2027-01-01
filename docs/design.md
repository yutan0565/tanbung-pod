# tanbungpod 설계서 (초안 v0.2)

> 작성: 2027-01-02 · v0.2 갱신: 2027-01-02 (확정 결정 반영, §4.4·§8.0·§10·§11) · 초안 작성: AI 비서 탄붕이 · 상태: **검토용 초안**
> 프로젝트 이름: **tanbungpod**(탄붕 팟) · 레포: **`tanbung-pod`** 단일 레포(`windows/` · `android/` · `protocol/`) · 공개 범위: **공개(public)** · 라이선스: **MIT** (2027-01-02 결정)
> **v0 AI 호스트: Antigravity CLI(`agy`) — Google 계정 하나로 통일** (2027-01-02 결정, §4.4)
> 이 문서는 조사·설계 문서다. PC 세팅/설치와 코드 구현은 아직 하지 않았고, 레포는 2027-01-02 공개로 생성되었다.

---

## 0. 한눈에 보기 (TL;DR)

- **무엇**: 집의 항상 켜 둔 Windows PC를 "몸"으로, USB에 상시 연결한 초기화 공기계 Android를 "손"으로 두고, ChatGPT·Gemini·Claude·Codex·자체 LLM 등 **어떤 AI 호스트든 MCP로 붙였다 뗄 수 있는 개인 AI 허브**.
- **핵심 원칙**: ① AI 벤더는 교체 가능한 클라이언트 ② **PC 데몬이 작업 기록·자격증명·정책의 원본(SSOT)** ③ Android는 독립 에이전트가 아니라 PC가 제어하는 실행 장치 ④ MCP는 도구 인터페이스이지 보안 경계가 아님 ⑤ 결제·발송·계정 변경은 **PC 정책 엔진 + 사람 승인**이 결정.
- **계층**: 안드로이드 단말 계층 → PC 데몬 계층 → MCP 계층 → 프로필·정책 계층(자세한 내용은 §3).
- **벤더가 바뀌어도 남는 것**: `protocol/`의 도구 스키마, SQLite 작업 이력·append-only 감사 로그, Windows Credential Manager의 자격증명, 정책·레시피, 공기계·PC 실행 환경 그 자체.
- **개방성**: 탄붕이 같은 특정 AI 비서 전용이 아니다. 도구 스키마는 `tanbung-pod` 레포가 소유하고, 여러 AI 호스트가 동시에 또는 번갈아 붙을 수 있게 호스트(테넌트)별 세션·권한을 분리하고 감사 로그에 "어느 호스트가 한 작업인지" 남긴다(§4).
- **정직한 선**: 사이트 정책·자동화 탐지·캡차·에뮬레이터 차단은 우회하지 않는다. 사람이 필요한 순간은 **사람 인계(Take Control)** 로 넘긴다(§6).

---

## 1. 1페이지 요약

### 1.1 목표
1. **벤더 교체 내성**: 1년 뒤 AI 비서를 다른 것으로 바꿔도 자격증명·작업 기록·도구 스키마·정책이 그대로 남아 사용성이 유지된다.
2. **자기 회선·자기 PC 기반**: 클라우드 VM IP 차단(네이버 등)·금융 앱 전용·공공기관 대기열 같은 "집 사람 환경"에서만 되는 작업을 집 PC와 실제 단말로 처리한다.
3. **모바일 전용 앱 처리**: WSA는 2025-03-05 지원 종료, 에뮬레이터는 토스 등이 차단(사용자 경험) → **실제 공기계**를 USB ADB로 상시 물린다.
4. **안전한 자동화**: 결제·발송·계정 변경·삭제는 코드 레벨 정책으로 막고 사람 승인 후에만 실행한다. 모든 호출은 감사 로그에 남는다.
5. **직접 개발·공개 가능한 구조**: 누군가의 포크가 아니라 자기 설계. 기존 오소스는 **개념·도구만 참고**하고 코드는 직접 작성. 나중에 공개 릴리즈를 염두에 둔 깔끔한 단일 레포.

### 1.2 비목표 (이번 범위에서 하지 않음)
- 클라우드 상시 서버/VPS 운영, 멀티유저 서비스, SaaS화.
- 캡차 자동 풀이, 지문/UA 위장, Cloudflare·WAF 우회, 에뮬레이터 탐지 회피.
- 메인폰 사용(공기계만 사용), 루팅, ADB TCP(네트워크) 디버깅 노출.
- 메신저·금융 앱의 무인 자동 거래/자동 발송.
- 모든 사이트를 "다 뚫는" 범용 봇 (막히면 사람 인계·미확인으로 보고).
- 음성 비서 기능 자체의 구현(향후 PC 데몬 위 모듈로 확장 여지만 남김).

### 1.3 핵심 원칙 (설계 불변식)
| # | 원칙 | 강제 위치 |
|---|---|---|
| P1 | AI 호스트는 실행자가 아니라 **요청자**다 | PC 데몬 Policy Engine이 모든 도구 호출 재검증 |
| P2 | 승인 결정은 AI 호스트 밖(PC 로컬 UI)에서만 | MCP에 승인 도구를 노출하지 않음(`approval.status` 읽기만) |
| P3 | 기본 거부(Deny by default), 최소 권한 스코프 | 테넌트 등록 시 스코프 부여, 도구별 스코프 검사 |
| P4 | 비밀값은 프롬프트·로그·레포에 절대 넣지 않는다 | Windows Credential Manager/DPAPI, 로그 마스킹 |
| P5 | 정확히 한 번(Exactly-once)을 가정하지 않는다 | 멱등키, `sent/not_sent/unknown` 결과 계약, 불확실 시 사람 확인 |
| P6 | 모든 입력·화면·페이지 내용은 **신뢰하지 않는 데이터** | 프롬프트 인젝션 방어: 내용 속 지시를 따르지 않음, 도구 결과는 데이터로 처리 |
| P7 | 도구 스키마는 벤더 중립이며 레포가 소유 | `protocol/mcp/tools.v1.json` 버전 관리 |

---

## 2. 충족할 사용자 시나리오와 계층 매핑

| 시나리오 | 실제 막힘 | 주 처리 계층 | 보조 계층 | 사람 개입 지점 |
|---|---|---|---|---|
| **(a) 네이버 메일·페이 로그인 캡차·보안확인** | 로그인 캡차, VM/클라우드 IP 차단 | **PC 브라우저 워커**(집 회선의 실제 Chromium, 영구 프로필) | 프로필·정책(로그인 수단·계정 고정) | 캡차·2차 인증·기기 확인은 **사람 인계 뷰어**에서 소유자가 직접. 로그인 세션은 영구 프로필에 남아 이후 자동 읽기·요약 가능 |
| **(b) 토스 같은 모바일 전용 앱 조회** | 웹 없음, 에뮬레이터 차단 | **안드로이드 단말 계층**(공기계의 실제 앱) | PC 데몬(작업 큐·감사) | 조회는 정책에 따라 읽기 허용 범위만. **송금·결제·인증은 전부 사람** (정책상 자동 차단). 보안 키보드·`FLAG_SECURE`로 화면 캡처가 막히면 수동 확인으로 전환(§6) |
| **(c) 카카오톡** | 모바일 앱 전용 | **안드로이드 단말 계층**(접근성 트리·알림) | PC 데몬(승인 게이트) | 알림·메시지 **읽기/요약**은 허용 범위 내 자동. **발송은 매 건 승인**(수신자·본문 고정 후 1회용 승인 토큰) 또는 사람 인계 |
| **(d) 무신사 후기 Cloudflare** | Cloudflare 챌린지 | **PC 브라우저 워커** | 안드로이드 단말(모바일 브라우저 대체 경로), 사람 인계 | 챌린지가 자동 통과하지 않으면 우회하지 않고 **사람 인계**(로컬 뷰어에서 직접 통과) → 통과 후 같은 세션으로 계속 |
| **(e) 쿠팡 접속 차단** | 봇 차단(알려진 벽) | **PC 브라우저 워커**(평범한 접속만 시도) | 정책: 반복 시도 금지·차단 시 중단 보고 | 우회·스텔스 플러그인 금지. 차단되면 **사람**이 직접 열거나, 소유자가 원할 때만 공기계 앱으로 대체 경로 검토 |
| **(f) 공공기관 대기열** | 대기열은 사람에게도 정상 | **PC 브라우저 워커**(세션 유지·주기 확인) | PC 데몬(알림), 사람 인계 | 순서가 되면 소유자에게 알리고, 인증·입력이 필요한 단계는 사람이 직접 |

> 각 시나리오 공통: 모든 단계는 PC 데몬의 **job**으로 기록되고, 어느 AI 호스트(테넌트)가 요청했는지 감사 로그에 남는다.

---

## 3. 계층 아키텍처

### 3.1 전체 그림

```
┌──────────────────────────────────────────────────────────────────────┐
│  AI 호스트 (교체 가능)                                                 │
│  ChatGPT(데스크톱/웹) · Gemini · Claude · Codex CLI · 자체 LLM · 다른 AI │
│  stdio(로컬 프로세스) 또는 localhost Streamable HTTP / HTTPS+OAuth     │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ MCP (JSON-RPC, JSON Schema)
┌───────────────────────────────▼──────────────────────────────────────┐
│  L3  MCP 게이트웨이 (얇은 어댑터)                                       │
│  도구 스키마 버전 관리 · 테넌트 식별(scope 매핑) · 요청 변환 · 결과 계약        │
└───────────────────────────────┬──────────────────────────────────────┘
┌───────────────────────────────▼──────────────────────────────────────┐
│  L2  PC 데몬 (오케스트레이터 · SSOT)  — Windows 서비스                  │
│  Job Queue(SQLite WAL) · Policy Engine · Approval Gate + 로컬 승인 UI   │
│  Audit Log(append-only, hash-chain) · Credential Broker(DPAPI)         │
│  Device Manager(ADB 감시·재연결) · Browser Worker(Playwright/Chromium)   │
│  Locks(사이트·계정별 직렬화) · Scheduler · Recipe Runner                 │
└───────────────┬──────────────────────────────────┬───────────────────┘
                │ HTTP/JSON-RPC over adb forward   │ Playwright/CDP (로컬)
┌───────────────▼──────────────┐     ┌─────────────▼───────────────────┐
│ L1  Android 단말 계층(공기계)   │     │  Windows 실행 환경(집 회선)       │
│ ADB + uiautomator2 / scrcpy   │     │  Chromium 영구 프로필 · 파일 · CLI │
│ (+선택) 에이전트 APK           │     └─────────────────────────────────┘
│ 접근성 트리 · 알림 · 입력        │
└──────────────────────────────┘
                ▲
┌───────────────┴──────────────────────────────────────────────────────┐
│  L4  프로필·정책 계층 (벤더 중립 자산)                                    │
│  정책 YAML(서비스별 허용/승인 규칙) · 테넌트 스코프 · 레시피 · 계정 참조       │
│  자격증명 "참조"만(값은 Windows Credential Manager) · 에이전트 핸드북          │
└──────────────────────────────────────────────────────────────────────┘
```

### 3.2 L1. 안드로이드 단말 계층 (`android/`)
- **역할**: 실제 단말에서 앱 실행, 화면 상태 읽기, 입력, 알림 조회·버튼, 파일 전송. **로직·정책·비밀값 없음**.
- **구성(2단계로 발전)**:
  1. **v0 — 순수 ADB 브리지(문서+스크립트)**: `adb` + `uiautomator2`(접근성 XML 덤프) + `scrcpy`(화면 미러·입력). APK 없이 시작. PC가 `adb forward tcp:…` / USB 직결로 조작.
  2. **v1 — (선택) 에이전트 APK**: AccessibilityService(빠른 노드 조회·이벤트), NotificationListenerService(알림·인라인 답장), Foreground Service. PC 데몬과 `adb reverse`/`adb forward` 로컬 포트로 JSON-RPC. PC 없이는 아무 것도 하지 않음.
- **인터페이스(Device Bridge v1, `protocol/device-bridge/`)**: `device.status`, `screen.tree`, `screen.capture(crop/zoom/grid)`, `input.tap/swipe/type/key/back`, `app.launch/list`, `notification.list/action/reply`, `files.push/pull`, `clipboard.get/set`.
  - **결과 계약**: 쓰기 동작은 `outcome: sent | not_sent | unknown` + `receipt`. `unknown`(응답 유실)은 재실행 금지 → 사람 확인.
  - **임대(lease)**: 화면 조작은 한 번에 한 작업만(물리 화면은 하나뿐). 다른 테넌트는 대기.
  - **보호 앱 가드**: 정책에 지정된 앱(토스 등)은 읽기 도구조차 차단하거나 사람 인계만 허용.
- **대체 가능성**: ADB 래퍼 구현을 `scrcpy-mcp`, `uiautomator2`, DroidPod APK 등으로 바꿔도 PC 쪽은 Device Bridge 계약만 알면 된다. 반대로 폰을 못 쓰게 되면 같은 계약을 다른 기기/에뮬레이터(가능한 경우)로 대체.
- **참고(DroidPod 방식과의 차이)**: DroidPod v1.4.0은 폰 **안에** Go HTTP/MCP 서버와 Tailscale을 심어 PC 없이 동작한다. 우리는 폰을 **PC에 종속된 워커**로 두어 SSOT를 PC에 유지한다(두 AI 교차 논의도 이 방향을 권했다, §12).

### 3.3 L2. PC 데몬 계층 (`windows/`)
- **역할**: 모든 실행의 오케스트레이터이자 진실의 원본. Windows 서비스로 부팅 시 자동 시작(로그인 세션 불필요).
- **컴포넌트**:
  | 모듈 | 책임 |
  |---|---|
  | `devicemgr` | ADB 연결 감시(heartbeat 2초), USB 분리/재연결 루프, `adb devices` 상태 머신, 폰 잠금 감지 |
  | `jobs` | SQLite(WAL) 기반 작업 큐·상태 머신·체크포인트·멱등키·재시도 정책 |
  | `policy` | YAML 정책 로드·검증(JSON Schema), 테넌트 스코프·서비스별 규칙 판정, 기본 거부 |
  | `approvals` | `PENDING_APPROVAL` 생성, **로컬 승인 UI**(트레이 앱 + `127.0.0.1` 페이지), 1회용·만료 서명 토큰 발급, 승인 시 args_hash 고정 |
  | `audit` | append-only JSONL(hash-chain) + SQLite 인덱스. `tenant_id, session_id, job_id, tool, args_hash, approval_id, outcome, duration, ts` |
  | `creds` | Windows Credential Manager/DPAPI 래퍼. 실행 시점에만 단기 주입, 로그·응답 마스킹 |
  | `browser` | Playwright(Chromium) 영구 프로필 1개, 로컬 뷰어로 사람 인계, 민감 화면 마스킹, 테넌트별 페이지 접근 제한 |
  | `locks` | 사이트·계정 단위 뮤텍스(예: `naver:account1`)로 세션 충돌 방지 |
  | `mcp-host` | MCP 서버 2종 전송: **stdio**(로컬 호스트용) / **Streamable HTTP 127.0.0.1:8787** + OAuth 2.1(원격·다중 호스트용) |
  | `runner` | 레시피(YAML 단계) 실행, `job_submit/job_status` 비동기 핸들 |
  | `ops` | Pause/Revoke(킬 스위치), 상태 페이지, 로그 로테이션, 자동 업데이트 확인 |
- **인터페이스**: 로컬 IPC는 런치마다 새로 만드는 비밀 토큰으로 봉인된 루프백(127.0.0.1) 또는 명명된 파이프. 외부 바인딩 없음.
- **스택 제안(결정 필요)**: Python 3.13 + `uv`, 공식 MCP SDK, `pydantic`(스키마 검증), SQLite WAL, Playwright, uiautomator2. 서비스 래핑은 WinSW/NSSM 또는 Task Scheduler. (Go 단일 바이너리는 나중 옵션)
- **대체 가능성**: 브라우저 워커는 다른 엔진(Edge/Chrome 채널)으로, MCP 호스트 부분은 다른 SDK로 교체 가능. **jobs/audit/creds/policy 인터페이스는 바뀌지 않게** 버전 관리.

### 3.4 L3. MCP 계층 (`windows/src/.../mcp` + `protocol/mcp/`)
- **역할**: 벤더 호스트가 붙는 **얇은 어댑터**. 도구 스키마·설명·결과 계약만 노출하고 정책 판단은 하지 않는다(호출을 PC 데몬 API로 넘김).
- **전송·인증** (MCP 스펙 2026-07-28 기준, Authorization은 HTTP 전송에만 적용·OAuth 2.1, CIMD 우선·DCR은 deprecated):
  | 고객 | 전송 | 인증 |
  |---|---|---|
  | 로컬 호스트(Codex CLI, Claude Desktop/Code, Cursor 등) | stdio (프로세스로 실행) | 없음(OS 사용자 경계) + 실행 시 ENV 토큰 |
  | 로컬 데몬에 붙는 여러 로컬 클라이언트 | Streamable HTTP `127.0.0.1:8787` | OAuth 2.1(PKCE, CIMD/DCR) + 테넌트 스코프, 또는 테넌트별 Bearer |
  | 클라우드 웹 호스트(ChatGPT 웹 커넥터, Gemini Connected Apps 등) | 공개 HTTPS 엔드포인트 또는 보안 터널 | **OAuth 2.1 필수**(ChatGPT는 공개 HTTPS 또는 Secure MCP Tunnel, 로컬 서버 직접 연결 불가) |
  | 원격(집 밖) 접속 | **Tailscale tailnet 전용** 우선 | tailnet ACL + OAuth |
- **벤더 가용성 현실(2027-01 확인, 변동 가능)**: ChatGPT 웹의 커스텀 MCP 서버는 공개 HTTPS 또는 Secure MCP Tunnel이 필요하고 OAuth/CIMD/DCR을 지원. Gemini 앱의 커스텀 앱(MCP)은 안내상 "미국·영어·개인 Google 계정·기록 켜짐" 조건이라 **국내 계정에서는 아직 못 쓸 수 있음**(Gemini CLI 등 로컬 도구는 stdio로 가능). 그래서 v0는 **로컬 stdio 호스트 우선**, 클라우드 커넥터는 터널+OAuth로 후속.
- **도구 스키마 v1(초안, `protocol/mcp/tools.v1.json`)** — 거친(granular)한 원시 도구 나열 대신 **의도 단위 + 비동기 job**:
  | 도구 | 종류 | 스코프 | 설명 |
  |---|---|---|---|
  | `tanbungpod.status` | 읽기 | `read` | 허브·기기·연결·일시정지 상태 |
  | `tanbungpod.job_submit` / `job_status` / `job_cancel` | 작업 | 스코프별 | 레시피·복합 작업 비동기 제출/조회/취소 |
  | `device.read_screen` / `device.screenshot` / `device.apps` / `device.notifications` | 읽기 | `device:read` | 화면 트리·캡처(민감 마스킹)·앱 목록·알림 요약 |
  | `device.tap` / `device.type` / `device.key` / `device.back` / `device.open_app` / `device.reply_notification` | 쓰기 | `device:act` (+승인 정책) | 입력·앱 실행. 정책상 승인 대상이면 `PENDING_APPROVAL` 반환 |
  | `web.open` / `web.snapshot` / `web.act` | 읽기/쓰기 | `web:read`, `web:act` | PC 브라우저 워커 조작 |
  | `approval.status` | 읽기 | `read` | 대기 중 승인 상태 조회 (**승인 결정 도구는 없음** — PC 로컬 UI에서만) |
  | `audit.query` | 읽기 | `audit:read` | 자기 테넌트의 감사 기록 조회 |
  | `recipe.list` / `recipe.run` | 작업 | `recipe:<name>` | 저장된 벤더 중립 레시피 실행 |
- **결과 계약**: 모든 쓰기 도구는 `{ok, outcome: sent|not_sent|unknown, job_id, hint}`. `unknown`은 재시도 금지.
- **대체 가능성**: 호스트가 바뀌어도 스키마 파일과 버전은 그대로. `protocol/mcp/tools.v2.json`처럼 버전을 올려 구·신 호스트를 동시에 수용.

### 3.5 L4. 프로필·정책 계층 (`protocol/policy/`, `docs/agent-handbook.md`)
- **역할**: "소유자의 의도와 규칙"을 벤더 중립 파일로 보관. 어떤 AI가 붙어도 같은 규칙으로 동작.
- **내용**:
  - `policy/policy.yaml`(개인용, 레포 밖 `%LOCALAPPDATA%\tanbungpod\policy\`): 서비스별 규칙 예:
    ```yaml
    services:
      naver:   { login: human_only, read: allow, send_mail: approve, pay: deny }
      kakao:   { read_notifications: allow, send_message: approve }
      toss:    { app_guard: block_all_tools, note: "조회도 사람 확인 후 수동" }
      musinsa: { read: allow, review_write: approve, cloudflare: human_handoff }
      coupang: { read: allow_once, on_block: stop_report_no_retry }
      gov24:   { queue_wait: allow, submit: approve }
    tenants:
      chatgpt: { scopes: [read, web:read] }
      claude:  { scopes: [read, device:read, web:read] }
      gemini:  { scopes: [read, web:read] }
      local-cli: { scopes: [read, device:read, device:act, web:read, web:act, audit:read] }
    ```
    (값은 예시. 실제 값·계정 정보는 레포에 넣지 않음)
  - `protocol/policy/policy.schema.json` — 정책 스키마.
  - `protocol/recipes/*.schema.json` + 레포 밖 실제 레시피(시나리오별 단계).
  - `docs/agent-handbook.md` — **어떤 AI든 붙이면 먼저 읽는 설명서**(허용 행위, 승인 규칙, 결과 계약, 금지 사항, 도구 사용 예).
  - 계정·자격증명은 **참조 이름만**(`cred://naver-main`) → 값은 Windows Credential Manager.

### 3.6 핵심 데이터 모델 (초안)
```
tenant(id, name, scopes[], created_at, revoked_at)
session(id, tenant_id, host_app, started_at, last_seen_at)
job(id, tenant_id, session_id, recipe, state, idempotency_key, checkpoint, created_at, updated_at)
job_state: QUEUED → RUNNING → WAITING_APPROVAL → COMPLETED
                              ↘ RETRYABLE → RUNNING / FAILED / CANCELLED / INTERRUPTED(재부팅 등)
approval(id, job_id, action, target, args_hash, status[PENDING/APPROVED/DENIED/EXPIRED], decided_by, decided_at, expires_at, token_hash)
audit(seq, ts, tenant_id, session_id, job_id, tool, args_hash, approval_id, outcome, duration_ms, screen_ref, prev_hash, hash)
```
- 감사 로그는 **인자 원문·화면·입력 텍스트를 저장하지 않는다**(해시·참조만). 화면 캡처는 기본 7일 TTL, 민감 화면은 마스킹/미보관.

### 3.7 인터페이스 계약 요약
| 경계 | 프로토콜 | 산출물 |
|---|---|---|
| AI 호스트 ↔ L3 | MCP stdio / Streamable HTTP + OAuth 2.1 | `protocol/mcp/tools.v1.json`, `protocol/mcp/errors.v1.json` |
| L3 ↔ L2 | 로컬 루프백 JSON-RPC(런치 비밀 토큰) | `protocol/jobs/` (job·approval·audit 스키마) |
| L2 ↔ L1 | ADB + Device Bridge JSON-RPC | `protocol/device-bridge/v1/` |
| L4 ↔ L2 | YAML + JSON Schema | `protocol/policy/`, `protocol/recipes/` |

---

## 4. 벤더 교체 내성과 개방성

### 4.1 AI 비서를 바꿔도 남는 것
| 남는 자산 | 위치 | 왜 남는가 |
|---|---|---|
| 도구 스키마·계약 | `tanbung-pod` 레포 `protocol/` | MCP 표준 JSON Schema, 특정 벤더 전용 기능 미사용 |
| 작업 이력·상태 | PC의 `state.db`(SQLite) | 벤더 대화가 아니라 PC가 소유 |
| 감사 로그 | PC의 `audit/*.jsonl`(hash-chain) | append-only, 벤더 무관 |
| 자격증명 | Windows Credential Manager/DPAPI | 벤더에 넘기지 않고 실행 시점에만 주입 |
| 정책·레시피·프로필 | PC 로컬 `policy/` + 레포의 스키마 | 벤더 중립 YAML |
| 실행 기반 | Windows PC + 공기계 + 영구 브라우저 프로필 | 회선·단말·로그인 세션 그대로 |
| 설명서 | `docs/agent-handbook.md` | 새 AI가 읽으면 바로 같은 규칙으로 일함 |

### 4.2 한 벤더에만 있는 기능을 박지 않는 원칙
- 벤더 메모리(대화 기억)·커스텀 GPT·벤더 전용 커넥터·벤더 특화 "computer use"에 **의존하지 않는다**. 도구는 MCP 표준 도구/리소스/샘플링 최소 부분집합만 사용.
- 벤더가 준 출력은 파일/JSON으로 PC에 남기고, 다음 벤더가 그 파일을 읽는다.
- 호스트별 차이는 L3 어댑터 안에서 흡수(스키마 버전·능력 협상). 데몬·정책·감사는 호스트를 모른다.

### 4.3 여러 AI 호스트 동시·교대 사용 (기존 자산과의 개방성)
- **테넌트 = MCP 클라이언트 등록 단위**(chatgpt, gemini, claude, codex, local-cli, 나중에 다른 AI 비서 등). 테넌트마다 `tenant_id`·스코프·토큰을 따로 발급.
- **동시 사용**: 읽기 작업은 병렬 허용. 화면 조작(공기계 lease)·사이트 세션은 단위별 락으로 직렬화. 한 테넌트가 승인 대기 중이어도 다른 테넌트의 **읽기**는 진행 가능.
- **교대 사용**: 작업은 job_id로 남아 어느 호스트가 이어받아도 `job_status`로 재개. "어느 호스트가 지난 작업을 했는지" 감사 로그로 추적(`tenant_id`, `session_id`).
- **개방성**: 설계는 탄붕이 전용이 아니다. 도구 스키마는 `tanbung-pod` 레포가 소유하고 MCP로 노출하므로, ChatGPT·Gemini·Claude·자체 LLM·다른 AI 비서가 같은 도구를 각자 권한 범위에서 사용한다. 호스트별 권한은 L4 정책의 `tenants`에서 조정.

### 4.4 v0 AI 호스트 확정: Antigravity CLI(`agy`) — 2027-01-02 결정
소유자가 “유료를 쓰더라도 구글 계정 하나로 통일”을 택해, v0의 단일 AI 호스트를 **Antigravity CLI**로 정한다(참고: Gemini CLI는 2026-06-18부터 개인 무료·Google AI Pro 계정을 더 이상 받지 않고, 그 자리를 Antigravity CLI가 대신한다. Gemini CLI는 회사 Code Assist 라이센스·유료 API 키 전용).

- **계정·요금**: Google 계정 하나. 무료 주간 한도로 시작 → 부족해지면 **Google AI Pro** (그 외 Claude·ChatGPT 유료 구독은 v0에서 도입하지 않음).
- **연결 방식**: 로컬 **stdio**. 데몬의 MCP 서버를 `agy mcp add`로 등록한다. 설정 파일은 `~/.gemini/config/mcp_config.json`(전역) 또는 `<작업폴더>/.agents/mcp_config.json`(워크스페이스)이고, 가상 예시:
  `agy mcp add tanbungpod -- <경로>/tanbungpod-mcp` (또는 `mcp_config.json`의 `mcpServers.tanbungpod.command`·`args`·`env` 대입).
- **권한 매핑**: 테넌트(`tenant_id: antigravity-cli`)에 v0 도구 스코프를 준다. `enabledTools`/`disabledTools` 로 화염원을 같은 제한으로 잘라 둔다. 쓰기 도구(`device.tap`, `web.submit` 등)는 도구 목록에는 보여도 실행 시 데몬 정책·승인 게이트에서 막힌다(MCP 도구 목록 ≠ 보안 경계, §5).
- **주의**: Antigravity 쪽 도구 자체도 로컬 파일·셸을 다룰 수 있는 만큼, 작업 워크스페이스를 개인 파일과 분리한 빈 폴더로 두고, `trust` 자동 승인 옵션은 켜지 않는다. Antigravity에 추가로 붙이는 MCP 서버는 별도 로컬 기록에 남긴다.
- **교체 문**: `protocol/mcp/tools.v1.json`만 지키면 다른 호스트(Codex CLI·Claude Code 등)는 나중에 같은 stdio 서버를 그대로 붙이면 된다. 도구 schema나 데몬 코드는 Antigravity 전용으로 짜지 않는다.

---

## 5. 보안·권한

### 5.1 경계와 격리
- **공기계**: 반드시 공장 초기화한 여분 단말. 메인폰·주 사용 계정 금지. 전용 Google 계정(가능하면)만. 기기에 장기 API 키·비밀번호 저장 금지. 필요 시 앱별 최소 권한.
- **네트워크**: MCP·제어 포트는 `127.0.0.1` 바인딩만. `adb tcpip`(네트워크 ADB) 끔. 라우터 포트포워딩 없음. Windows 방화벽 인바운드 규칙 없음. 원격은 Tailscale tailnet 전용 우선, 공개 Funnel은 클라우드 커넥터가 꼭 필요할 때만(OAuth 2.1 + 허용 스코프 + Pause/Revoke).
- **USB 디버깅 = 강력 권한**: PC 자체 접근 통제(BitLocker, Windows Hello, 자동 로그인 금지)가 곧 폰 보안. PC를 떠날 땐 화면 잠금.
- **세션·테넌트 격리**: 테넌트별 토큰(해시만 저장)·스코프·감사 태깅. 브라우저는 쿠키 공유 위험을 인지(아래 5.4)하고, 호스트에게 `page.evaluate`/CDP 같은 원시 실행을 기본 노출하지 않는다(PC 브라우저 워커의 상위 도구만 노출).

### 5.2 자격증명 분리
| 자격증명 | 저장 위치 | AI 호스트가 보는가 |
|---|---|---|
| 사이트 로그인(네이버 등) | 브라우저 영구 프로필 + (필요 시) Credential Manager | ❌ (사람이 1회 로그인, 세션만 유지) |
| 뱅킹/결제/금융 앱 | 저장하지 않음. **항상 사람이 직접** | ❌ |
| Android 잠금 PIN/패턴 | 사람만 입력(정책상 자동 입력 금지) | ❌ |
| MCP 클라이언트 토큰 | Credential Manager(SHA-256 해시 저장) | ❌ |
| 레시피·정책 | YAML(개인용은 레포 밖) | 스키마만 |

### 5.3 사람 확인이 필수인 행위 (기본 거부 → 승인)
- 💸 **결제·송금·구매 확정·예약 확정** — 절대 자동 실행 금지, PC 로컬 UI에서 금액·대상·수단 고정 후 승인.
- ✉️ **메시지·메일·댓글·후기 발송/게시** — 매 건 승인(수신자·본문 고정).
- 🔐 **계정 변경** — 비밀번호, 전화번호, 이메일, 2차 인증, 연결된 기기/세션, 권한 변경.
- 🗑️ **삭제·취소·환불·구독 해지**.
- 📤 **외부로 파일 전송·업로드**.
- 🚪 **새 테넌트 등록·스코프 확대·토큰 발급**.
- 🧾 **법적 효력 있는 제출**(정부24 신청, 세금·보험 청구 제출 등) — 초안·입력까지만 자동, 제출은 승인.
- 승인 토큰: 1회용, 짧은 만료(예: 5분), `args_hash`에 묶여 승인 후 요청 변경 불가. 승인 UI는 AI 호스트 화면이 아니라 **PC의 독립 창/트레이**에서만.

### 5.4 남아 있는 위험과 완화
| 위험 | 완화 |
|---|---|
| 프롬프트 인젝션(화면·페이지 내용이 AI에게 지시) | 도구 결과는 데이터로 취급, 처리 규칙은 `agent-handbook.md`; 정책 엔진은 AI 판단과 무관하게 코드로 차단 |
| 브라우저 쿠키 공유(여러 호스트가 한 프로필 사용 시) | 호스트에 쿠키·CDP 직접 접근 미노출, 상위 도구만; 민감 사이트는 테넌트 스코프로 차단; 사이트별 락 |
| 감사 로그에 민감 정보 | 인자 원문·입력·화면 미저장(args_hash·참조만), 로그 마스킹 |
| ADB로 PIN 입력 가능 | 정책상 잠금 해제·PIN 입력 도구 차단, 잠금 상태면 사람 인계 |
| 클라우드 커넥터용 공개 노출 | 기본 꺼둠, 켤 때 OAuth 2.1+CIMD/DCR, 최소 스코프, Pause/Revoke, 사용 후 즉시 닫기 |

### 5.5 감사·킬 스위치
- 감사: append-only JSONL(해시 체인으로 변조 탐지) + `audit.query`(테넌트 자기 것만).
- 킬 스위치: 트레이 **Pause**(모든 MCP·도구 503, 재부팅 후에도 유지), **Revoke All**(토큰·세션 폐기), 전역 단축키(선택), 물리적 USB 분리.
- 사고 대응: Pause → 감사 로그에서 해당 테넌트·job 확인 → 해당 사이트 세션 로그아웃 → 토큰 로테이션.

---

## 6. 정직한 한계

1. **ToS와 자동화 탐지는 우회하지 않는다.** 집 회선·실제 단말을 쓰는 것과 사이트 정책을 어기는 것은 다르다. 사이트가 자동화를 금지하거나 탐지하면 우리는 **평범한 접근만** 시도하고, 막히면 사람 인계·중단 보고를 한다. 스텔스 플러그인, UA/지문 위장, 캡차 자동 풀이, 대량 요청·반복 새로고침은 하지 않는다.
2. **캡차·Cloudflare 챌린지는 사람이 필요할 수 있다.** 자동 통과를 시도하지 않는다(시도해도 계정·IP 차단 위험). `human_handoff`가 정상 경로다.
3. **에뮬레이터 차단은 우회 불가.** WSA는 2025-03-05 지원 종료(공식). 블루스택·녹스 등 에뮬레이터는 토스가 차단한다(사용자 경험, 독립 검증은 안 함). 그래서 **실제 공기계**가 필요하다. 단, 실제 단말이라도 앱이 접근성 자동화·ADB 입력을 탐지할 수 있다(특히 금융 앱). 탐지되면 그 작업은 **사람 수동**으로 떨어진다.
4. **일부 앱은 화면 캡처 자체가 막힌다.** 금융 앱의 `FLAG_SECURE`·보안 키보드 때문에 스크린샷이 검게 나오거나 `type` 입력이 안 될 수 있다. 이 경우 조회·입력도 사람 인계로 전환한다(토스는 이 가능성이 높다고 보고 설계: `app_guard`).
5. **UI 자동화는 깨지기 쉽다.** 앱 업데이트·화면 회전·팝업·광고·언어 변경으로 선택자가 깨진다. scrcpy는 미러링 도구이지 자동화 프레임워크가 아니다 → 접근성 트리 기반 상태 확인 + 실패 시 사람 인계, 무한 재시도 금지.
6. **Cloudflare·봇 차단은 "평범한 브라우저"로도 막힐 수 있다.** 쿠팡처럼 알려진 벽은 시도 횟수를 제한하고 차단 시 바로 보고한다.
7. **클라우드 AI 웹 호스트의 MCP 연결은 제약이 있다.** ChatGPT 웹 커스텀 MCP는 공개 HTTPS 또는 Secure MCP Tunnel 필요, Gemini 앱 커스텀 앱은 지역·언어 제한(미국·영어) 가능. 로컬 앱(Codex/Claude 등)은 stdio로 바로 붙는다. 벤더 정책은 수시로 바뀐다.
8. **Windows 상시 켜기 비용·소음·배터리.** 공기계 상시 충전은 배터리 스웰링 위험 → 충전 80% 제한 등으로 완화(기기별 지원). PC 전기료·Windows 업데이트 재부팅은 별도 관리.
9. **무인 비밀번호 입력 불가.** 폰 잠금 PIN/2차 인증은 사람만 한다. 무인 24시간 완전 자동은 목표가 아니다.
10. **ADB 보안.** USB 디버깅이 켜진 폰은 PC에 연결된 누구나 조작 가능 → 물리 보안·BitLocker가 전제.

---

## 7. 운영·유지보수

- **주간 업데이트 점검(예약 작업)**: 매주 일요일 19:00에 자동 실행(로컬 예약 작업). 지난 7일 새 소식만 —
  ① 참고 오소스 릴리즈·변경(droidpod, scrcpy, MCP 스펙·서버, playwright-mcp, uiautomator2, appium, tailscale, cloudflared)
  ② GitHub 새 레포·트렌딩 ③ Windows·ADB·MCP 생태계 변화 ④ 네이버·카카오·토스 등 차단·정책 변화 ⑤ YouTube(드로이드팟·MCP·AI 에이전트) 이번 주 새 영상의 설명란·자막 ⑥ 지난주 실제로 막힌 작업이 허브로 해결되는지
  → 결과는 주간 점검 노트에 주차별로 쌓고, 이 설계서와 `tanbung-pod` 레포에 반영할 개선 항목을 목록으로 보고. 바뀐 게 없으면 `[silent]`.
- **GPT·Gemini 협업 채널(계속)**: 일회성 논의가 아니라 상시 채널. 설계가 갈리는 새 사안이 나오면 주간 점검 때 ChatGPT·Gemini에 같은 질문을 익명으로 던져(개인정보·계정정보 없이) 공통점·차이·경고를 정리하고 **대화 요지를 주간 점검 노트와 이 문서에 누적**한다. 1차 논의 요지는 §12.3.
- **문서·버전 관리**: `protocol/` 스키마 변경은 ADR(`docs/adr/`) 1장과 버전 상승. `docs/agent-handbook.md`는 새 AI 호스트가 붙을 때마다 최신 유지. 설계서의 "미해결 결정"이 정해지면 이 문서를 갱신.
- **비밀값·개인정보 원칙**: 레포·문서·감사 로그에 비밀번호·토큰·계좌·카드·인증번호 금지. 예시 데이터는 익명.

---

## 8. Windows PC 공장 초기화 직후 세팅 체크리스트

> 전제: 디스크를 리눅스 듀얼부팅(예: 300GB)과 윈도우(예: 700GB)로 나눠 쓰며, 공장 초기화 뒤 새로 세팅하는 상황. **Windows 먼저 설치 → 나머지.** (설치 전 백업: BitLocker 복구키, 라이선스, 브라우저 로그인·비밀번호는 비밀번호 관리자로, 레포는 GitHub에 푸시돼 있는지 확인)

### 8.0 초기화 전 듀얼부팅(리눅스 300GB + 윈도우 700GB) 정리
- [ ] 리눅스 쪽에 남길 파일을 외장/USB로 백업 (리눅스 파티션은 윈도우 탐색기에서 안 보임)
- [ ] 윈도우 "이 PC 초기화"만 돌리면 리눅스 파티션과 GRUB이 남아 부팅 오류가 잼 → **윈도우 설치 USB로 부팅**해 설치 화면에서 **모든 파티션 삭제** → 할당되지 않은 공간으로 만들고 윈도우만 새로 잡는다
- [ ] 리눅스를 나중에 다시 쓸 거면 300GB는 **할당되지 않은 공간(미할당)으로 남겨 두기** (윈도우 먼저 → 리눅스·GRUB 나중에). 안 쓸 거면 한 파티션으로 합치기
- **결정(2027-01-02)**: 듀얼부팅 리눅스는 더 이상 쓰지 않고 **WSL만 사용**, 300GB를 포함한 1TB 전체를 윈도우가 사용한다 → 윈도우 설치 USB로 부팅해 모든 파티션 삭제한 뒤 할당되지 않은 1TB 공간에 그대로 설치하면 하나의 C:로 잡힌다. 듀얼부팅 자유 공간은 남기지 않는다.

### 8.1 설치·드라이버
- [ ] UEFI: BIOS 최신, 가상화(VT-x/SVM) 켬, XMP/EXPO, Secure Boot, 부팅 순서 확인
- [ ] Windows 11 설치 → Windows Update(칩셋·GPU·랜·오디오 드라이버). OEM 유틸은 최소만
- [ ] 300GB 듀얼부팅 공간: 디스크 관리에서 미할당으로 남겨 두고 리눅스는 나중에 설치(GRUB 기본 부팅 Windows)
- [ ] BitLocker 켜기 + 복구키 보관, Windows Hello, 자동 로그인 끄기, Defender·방화벽 기본 유지
- [ ] 전원: 절전/최대 절전 끔, **빠른 시작 끔**, **USB 선택적 절전 모드 해제**(전원 옵션→USB 설정→끄기)
- [ ] Windows Update 활성 시간 설정, 자동 재시작 관리(서비스로 도는 데몬은 재부팅 후 자동 기동)

### 8.2 개발 도구
- [ ] Git, GitHub CLI(`gh auth login`), PowerShell 7, Windows Terminal, VS Code/Cursor
- [ ] Python 3.13 + `uv`, Node LTS(fnm/nvm)
- [ ] Android platform-tools(`adb`), `scrcpy`(winget), 필요 시 uiautomator2(Python 패키지)
- [ ] WSL2 필요 여부 결정(듀얼부팅 리눅스가 있으면 WSL 생략 가능)

### 8.3 공기계(Android) 세팅 — 공장 초기화 직후
- [ ] 공장 초기화, 전용 Google 계정만(가능하면), 메인 계정·금융 앱은 최소한으로(정책에 따라)
- [ ] 개발자 옵션 → **USB 디버깅** 켬 (네트워크 ADB `adb tcpip`는 쓰지 않음)
- [ ] USB 케이블은 데이터 되는 품질 좋은 것으로, PC 메인보드 포트에 직결(허브 지양)
- [ ] PC에 USB 드라이버 설치(제조사 드라이버 또는 Google USB Driver/WinUSB) → `adb devices`에서 `unauthorized`면 폰에서 RSA 승인 → `device` 확인
- [ ] (선택) 에이전트 APK: Android 13+면 앱 정보→제한된 설정 허용 → 접근성 서비스·알림 접근 허용 → 배터리 최적화 예외
- [ ] 화면 잠금 PIN 설정(PIN 자동 입력 금지 정책), 잠금화면 단축기 끔, 자동 회전 끔(세로 고정)
- [ ] 충전 관리: **충전 80% 제한**(지원 기기: Pixel "80% 제한", 삼성 "배터리 보호" 등 기기별 메뉴) → 상시 충전 배터리 보호
- [ ] 불필요한 자동 업데이트·알림 끔(OS 보안 업데이트는 유지하되 시점 통제)

### 8.4 데몬 설치·상시화
- [ ] `tanbung-pod` 내려받아 `windows/` 빌드·설치
- [ ] Windows 서비스 등록(WinSW/NSSM 또는 Task Scheduler "시스템 시작 시", 로그인 없이 실행), 전용 로컬 계정 권장, 로그 폴더 ACL 제한
- [ ] `127.0.0.1` 바인딩 확인, 방화벽 인바운드 규칙 없음 확인
- [ ] `adb` 서버를 데몬이 관리(재시작·재연결 루프), USB 분리/재연결 자동 복구 확인

### 8.5 원격·브라우저·MCP 연결
- [ ] (원격 필요 시) Tailscale 설치·로그인, **tailnet 전용** 정책, 노드 키 만료 정책 확인. Funnel은 클라우드 커넥터가 꼭 필요할 때만 켜고 OAuth 필수
- [ ] 브라우저 워커: Playwright Chromium 설치, 영구 프로필 `%LOCALAPPDATA%\tanbungpod\browser-profile` 생성
- [ ] 시나리오 사이트(네이버 등)는 로컬 뷰어로 **1회 수동 로그인**(캡차·2차 인증 통과)
- [ ] 로컬 MCP 호스트 설정에 stdio 등록(예: Codex/Claude/Cursor의 MCP 설정 파일), 호스트별 테넌트 스코프 등록
- [ ] (후속) 클라우드 호스트: HTTPS 엔드포인트+OAuth 2.1 등록(가능한 호스트만)
- [ ] 스모크 테스트: `tanbungpod.status` → 기기·브라우저 상태 확인
- [ ] 재부팅 후 자동 기동, USB 분리/재연결, 폰 잠금 시 중단·해제 후 재개, 승인 게이트 차단, 감사 로그 기록, Pause 킬 스위치 확인

---

## 9. 마일스톤 (1~4주)과 완료 판정 기준

| 주 | 목표 | 산출물 | 완료 판정 기준 (Acceptance) |
|---|---|---|---|
| **1주** | 기반: 계약·데몬·ADB | `protocol/device-bridge/v1`, `windows/` 스켈레톤, `devicemgr`, 읽기 도구(`device.read_screen`, `device.screenshot`, `device.apps`, `device.notifications`), 감사 JSONL, CLI | ① Windows 서비스로 부팅 시 자동 시작 ② USB 분리 후 10초 내 재연결·상태 복구 ③ CLI로 화면 트리·캡처 성공 ④ 감사 로그에 호출·결과 기록 ⑤ AI 호스트 없이 동작 |
| **2주** | MCP·작업 큐 | `mcp-host`(stdio + localhost Streamable HTTP/OAuth), 테넌트 등록·스코프, `jobs` 상태 머신·체크포인트·멱등키, 쓰기 도구(승인 없이 차단 상태), PC 브라우저 워커 읽기(`web.open/snapshot`) | ① 로컬 호스트(Codex/Claude 등)가 `tanbungpod.status`·`device.read_screen`·`web.snapshot` 성공 ② `device.tap`은 승인 필요 오류 반환 ③ 데몬 재시작 시 job 체크포인트 복원 ④ 테넌트별 노출 도구 다름 |
| **3주** | 정책·승인·감사 | Policy Engine(YAML+Schema), Approval Gate, **로컬 승인 UI**(트레이+127.0.0.1 페이지), 1회용 서명 토큰, 사이트·계정 락, 민감 화면 마스킹, hash-chain 감사, `audit.query` | ① 결제·발송 시도가 `PENDING_APPROVAL`로 멈추고 PC UI에서만 승인 ② 승인 후에만 실행, 승인자·시각·args_hash 기록 ③ 다른 테넌트·직접 HTTP 우회 모두 거부 ④ 금융·OTP 화면 마스킹 확인 |
| **4주** | 복구·시나리오 e2e | 멱등 재개·`unknown` 사람 확인, Pause/Revoke 킬 스위치, 로컬 인계 뷰어(브라우저 화면+필요시 scrcpy 미러), 레시피 2~3개, `docs/ops/windows-setup.md`·`device-setup.md`·`agent-handbook.md` | ① e2e 1개 성공: 예) 네이버 메일 요약 — 자동 읽기 → 캡차는 수동 인계 → 재개 → 요약 ② 장시간 작업 중 PC 재부팅 → `INTERRUPTED` 표시·멱등 재개 질문 ③ Pause 시 모든 MCP 거부, 해제 후 정상 ④ 레포 문서만으로 새 Windows에서 재현 가능 |
| (5주+) | 확장 | 클라우드 커넥터(OAuth+터널), 에이전트 APK 고도화, 다중 호스트 동시 세션 테스트, 자격증명 로테이션, 음성·알림 모듈 | 별도 계획 |

- 각 주 첫날 30분: 이전 주 완료 판정 체크 → 이번 주 범위 자른다. 완료 판정을 못 넘기면 다음 주로 넘기지 않고 원인 제거.

---

## 10. 레포 구성 — 단일 레포 `tanbung-pod`

소유자 결정(2027-01-02): 두 레포로 나누지 않고 **한 레포 `tanbung-pod`** 안에서 `windows/`와 `android/` 폴더로 나누고, 각 폴더에 문서·설명서를 둔다. **레포는 공개(public), 라이선스 MIT**로 결정됐다(2027-01-02). 공개용 문서는 개인 식별 정보를 빼고 올린다.

```
tanbung-pod/
├── README.md                 # 루트: 한 줄 소개, 아키텍처 그림(요약), repo map, 5분 quickstart, 상태(초안/개발 중)
├── LICENSE                   # 공개 시 라이선스(미정, MIT 제안)
├── .gitignore                # 비밀값·로컬 state·브라우저 프로필·화면 캡처 제외
├── docs/
│   ├── architecture.md       # L1~L4, 데이터 모델, 인터페이스 (이 설계서 §3 기반)
│   ├── security-model.md     # 경계·권한·승인·감사·위험(§5)
│   ├── limits-and-policy.md  # 정직한 한계, ToS 선(§6)
│   ├── agent-handbook.md     # 어떤 AI 호스트든 붙으면 먼저 읽는 사용 설명서
│   ├── ops/
│   │   ├── windows-setup.md  # 공장 초기화 직후 세팅 체크리스트(§8)
│   │   ├── device-setup.md   # 공기계 세팅·ADB 승인·배터리 관리
│   │   └── troubleshooting.md
│   └── adr/
│       └── 0001-pc-centric-single-repo.md   # 결정 기록(PC 중심, 단일 레포, 공기계=워커)
├── protocol/                 # ★ 공통 계약(언어 중립). windows/와 android/가 같은 파일을 검증
│   ├── README.md             # 스키마 버전 규칙, 호환성 정책
│   ├── device-bridge/v1/     # Device Bridge: methods, schemas, outcomes, errors
│   ├── mcp/                  # tools.v1.json, errors.v1.json, result-contract.md
│   ├── jobs/                 # job 상태머신, approval 토큰, audit 레코드, tenant·session
│   ├── policy/               # policy.schema.json + 예시(익명)
│   ├── recipes/              # 레시피 스키마 + 예시(익명)
│   └── fixtures/             # 계약 테스트용 JSON 예시
├── windows/                  # PC 데몬·MCP 서버·정책 엔진·승인 UI·브라우저 워커
│   ├── README.md             # 설치·실행·서비스 등록·개발 방법
│   ├── pyproject.toml        # (제안: Python 3.13 + uv)
│   ├── src/tanbungpod/
│   │   ├── daemon/           # 서비스 엔트리, IPC, 상태 페이지
│   │   ├── devicemgr/        # ADB 감시·재연결·lease
│   │   ├── jobs/  policy/  approvals/  audit/  creds/
│   │   ├── browser/          # Playwright 워커·인계 뷰어·마스킹
│   │   ├── mcp/              # stdio·localhost HTTP 서버, OAuth, tenant
│   │   └── cli/              # tanbungpodctl (status, jobs, approve, audit…)
│   ├── tests/
│   └── packaging/            # WinSW/NSSM 서비스 스크립트, 설치 스크립트
├── android/                  # 공기계 에이전트·ADB 브리지
│   ├── README.md             # 공기계 세팅부터 브리지 실행까지
│   ├── bridge/               # v0: ADB+uiautomator2+scrcpy 래퍼(Device Bridge v1 구현)
│   ├── agent-app/            # v1(선택): 접근성·알림 에이전트 APK 소스
│   └── docs/                 # 기기 호환성·제약(FLAG_SECURE, 보안 키보드), 트러블슈팅
├── scripts/                  # 부트스트랩, 개발 실행, 계약 검증
└── .github/workflows/        # CI: protocol 스키마 검증, 테스트, 린트
```

- **`protocol/`은 어느 한쪽 소유가 아니라 공통 계약**이다. `windows/` 코드는 이 JSON Schema를 로드해 런타임 검증(예: pydantic 모델은 schema에서 생성·검증), `android/`의 브리지·APK도 같은 버전 파일을 검증. 스키마 변경은 `v2` 폴더 추가 + ADR + 양쪽 테스트 통과가 규칙.
- 실제 개인 데이터(정책 값, 레시피 인스턴스, 자격증명, 감사 로그, 브라우저 프로필, 화면 캡처)는 **레포 밖** `%LOCALAPPDATA%\tanbungpod\`(또는 `C:\ProgramData\tanbungpod\`)에 둔다. 레포에는 스키마·익명 예시만.
- 공개 릴리즈를 염두에 두고 README·docs를 처음부터 영어 병기 가능하게 쓰되, 우선은 한국어로 작성(소유자 검토 후).

---

## 11. 결정된 것 · 남은 결정 · 확인 필요

### 결정됨 (2027-01-02)
1. **레포 공개 범위**: **공개(public)**, 라이선스 **MIT**. 공개 문서에는 개인 식별 정보를 넣지 않고, 비밀값·개인 정책·자격증명·감사 로그는 레포 밖(`%LOCALAPPDATA%\tanbungpod\`).
2. **v0 AI 호스트**: **Antigravity CLI(`agy`)** — 구글 계정 하나로 통일한다. 유료를 쓰더라도 Google AI Pro 계정 하나만 쓴다(Claude·ChatGPT 등 다른 유료 구독은 v0에서 쓰지 않는다). 시작은 무료 주간 한도, 부족해지면 Google AI Pro. `agy mcp add`로 로컬 stdio MCP 서버를 붙인다(§4.4).
3. **호스트 연결 범위(v0)**: **로컬 stdio만**. 클라우드 웹 커넥터(ChatGPT/Gemini 앱)·공개 HTTPS 터널·OAuth 2.1은 v0 범위 밖, 후속 옵션으로만 남긴다.
4. **스택(제안 채택, 구현 시작 시 확정)**: Windows 데몬 **Python 3.13 + uv**(공식 MCP SDK·Playwright·uiautomator2), Android 1단계 **ADB+uiautomator2/scrcpy만**(APK 없이).

### 남은 결정 (구현 들어갈 때)
- 스택을 그대로 갈지 (Python + ADB/uiautomator2 vs Go/Rust, 에이전트 APK 동반 여부).
- Windows와 Android 중 어느 폴더에 먼저 코드를 쓸지 (설계 기본값: `windows/` 1주차 스프린트부터).

### 확인 필요 (결정 아님, 기기·환경 사실)
- 공기계 모델·Android 버전(미확인), 기기의 충전 80% 제한 메뉴 지원 여부.
- Windows PC 사양·USB 포트 수·상시 켜기 전력/소음.
- 토스 등 금융 앱이 접근성 자동화·ADB 입력·화면 캡처를 실제로 어디까지 막는지(직접 검증 필요).
- 클라우드 호스트별 MCP 커스텀 커넥터의 국내 계정 가용성(변동 가능).

---

## 12. 참고 자료

### 12.1 참고 저장소 비교 (2027-01-02 기준, GitHub API로 라이선스·스타·릴리즈 확인)

| 저장소 | 무엇 | 라이선스 | 스타 | 가져올 아이디어 | 버리거나 하지 않을 것 |
|---|---|---|---|---|---|
| [`HyunSeob/droidpod`](https://github.com/HyunSeob/droidpod) | 공기계 안에 Go MCP 서버+내장 Tailscale을 심은 원격 MCP (v1.4.0, 2027-01-01; Android 9+, APK ~200MB) | MIT | 1,249 | ① `sent/not_sent/unknown` 결과 계약 ② 화면 lease(한 번에 한 클라이언트) ③ `request_control` 사람 인계 링크 ④ Pause/Revoke·Recent activity 필드 설계 ⑤ protected app 가드 ⑥ Browser Space(클라이언트별 탭 분리) ⑦ `contract/`에 스키마·계약 테스트를 두는 방식 ⑧ checked TypeScript `run` 스크립트 아이디어 | 폰 내부 MCP 서버를 **주 구조**로 삼지 않음(PC가 SSOT), 단일 full-access 그랜트(테넌트별 스코프로 대체), 공개 Funnel 기본 노출, 모든 Space가 쿠키 공유하는 단일 프로필, 내장 Chromium(Cefrium, LGPL)의 무게·복잡도, PIN 자동 입력 불가를 전제로 한 흐름 |
| [`Genymobile/scrcpy`](https://github.com/Genymobile/scrcpy) | Android 화면 미러·제어 (v5.2, 2026-12-22; Android 5.0+/API 21+) | Apache-2.0 | 159,901 | 화면 미러·입력·사람 인계 뷰어의 기반(scrcpy-server). 성숙·경량 | MCP·정책·승인 기능 없음(직접 레이어 필요). PC GUI 미러 창을 상시 켜둘 필요 없음 |
| [`JuanCF/scrcpy-mcp`](https://github.com/JuanCF/scrcpy-mcp) | ADB+scrcpy MCP 서버(44 도구, stdio, Node 24+) | MIT | 167 | scrcpy 우선 입력(10~50배 빠름)·ADB 폴백, 이미지를 AI에 직접 반환 | 44개 원시 도구 나열(우리는 의도 단위·정책 게이트), 승인·감사·테넌트 없음, stdio 전용 |
| [`openatx/uiautomator2`](https://github.com/openatx/uiautomator2) | Python UIAutomator2 래퍼 | MIT | 8,629 | L1 브리지 v0 구현(접근성 트리·선택자·입력) | 단독으로는 정책·복구 없음. 기기 내 instrumentation 의존 |
| [`appium/appium`](https://github.com/appium/appium) | W3C WebDriver 모바일 자동화 | Apache-2.0 | 22,403 | 회귀 테스트·선택자 개념 참고 | 무겁고 서버·드라이버 생태계 큼 — v0에는 미도입 |
| [`DeviceFarmer/stf`](https://github.com/DeviceFarmer/stf) | 브라우저 기반 다중 기기 제어 | Apache-2.0 | 4,773 | 다중 기기·웹 뷰어 개념 참고 | 규모·스택(오래된 Node/Android) 과함 — 미도입 |
| [`modelcontextprotocol/servers`](https://github.com/modelcontextprotocol/servers) | MCP 레퍼런스 서버 | Apache-2.0(신규 기여)+MIT(기존) | 93,354 | 도구·리소스 설계 모범, 에러 처리 참고 | 런타임 의존 안 함 |
| [`microsoft/playwright-mcp`](https://github.com/microsoft/playwright-mcp) | Playwright 기반 브라우저 MCP | Apache-2.0 | 41,736 | 접근성 스냅샷 기반 `snapshot/act` 패턴 → 우리 `web.snapshot/web.act` 설계에 차용 | 호스트에 원시 브라우저(쿠키·evaluate)를 그대로 주는 방식 — 우리는 워커 뒤로 숨김 |
| [`CursorTouch/Windows-MCP`](https://github.com/CursorTouch/Windows-MCP) | Windows 데스크톱 제어 MCP | MIT | 13,392 | **데스크톱 소유권 게이트·유휴 타임아웃·정책 등급(relaxed/balanced/strict)** 아이디어 → 공기계 lease·승인 정책에 차용 | v0에서 PC 데스크톱 자체 제어는 범위 밖(PowerShell 도구는 위험) |
| [`wonderwhy-er/DesktopCommanderMCP`](https://github.com/wonderwhy-er/DesktopCommanderMCP) | 터미널·파일 시스템 MCP | MIT | 10,748 | 파일 도구 설계 참고 | 권한이 넓어 v0 미도입 |
| [`tailscale/tailscale`](https://github.com/tailscale/tailscale) | WireGuard 기반 사설망 | BSD-3-Clause | 42,202 | 원격 접속은 **tailnet 전용** 우선 | Funnel(공개 노출)은 베타·TLS 종료 노드 필요·대역 제한·CT 로그에 호스트명 노출 → 필요할 때만 |
| [`cloudflare/cloudflared`](https://github.com/cloudflare/cloudflared) | Cloudflare Tunnel 클라이언트 | Apache-2.0 | 17,173 | 터널 대안(도메인 있으면 named tunnel) | 별도 도메인·계정 필요, quick tunnel은 임시 URL |
| [`punkpeye/awesome-mcp-servers`](https://github.com/punkpeye/awesome-mcp-servers) | MCP 서버 목록 | MIT | 99,806 | 주간 점검 때 새 서버 탐색용 카탈로그 | — |

> 라이선스 요약: 우리가 참고하는 오소스는 MIT/Apache-2.0/BSD-3-Clause. **개념만 참고하고 코드를 복사하면 라이선스 고지 의무**가 생기므로(특히 Apache-2.0은 NOTICE), v0는 개념 차용 + 직접 구현으로 간다.

### 12.2 DroidPod v1.4.0 구조 (2027-01-01 릴리즈, MIT, Java+Go)

- **구성**: `android-app/`(패키지 `me.hyunseob.droidpod`: `PhoneAccessibilityService` 화면 트리·입력·캡처, `NotificationBridgeService` 알림·인라인 답장·웹훅, `BrowserRpc` 관리 브라우저, `BrowserActivity` 로컬 뷰어) + `tsfunnel/`(Go: `tsnet`+Tailscale Funnel+ACME, OAuth 서버, MCP 서버, 웹훅) → APK에 `libtsfunnel.so`로 정적 링크. 앱↔서버 루프백 18787(RPC)/18788(제어)을 **실행마다 새 비밀**로 봉인. 루트 `contract/`(mcp-tools.json, mcp-inputs, events, tool-actions), `docs/`, `references/`, `plans/`, `scripts/`.
- **MCP 도구 9개**: `run`(체크된 TypeScript 본문 + target phone/browser/both 또는 저장 스크립트), `help`, `screenshot`, `status`, `scripts`(list/get/save/delete), `request_control`, `release`, `files`, `update`. 스크립트 API: `phone.*`(read/readText/wait/apps/notifications/click/clipboard/type/scroll/drag/pinch/key/back/globalAction/openApp/openUrl/notificationAction/replyNotification/readList), `browser.*`(Space 생성·목록·선택), `page.*`(goto/snapshot/click/type/press/scroll/wait/resize/back/reload/close/upload/paste/evaluate/cdp), `files.*`.
- **페어링·인증**: 폰에서 Tailscale 로그인(MagicDNS+HTTPS) → 폰 hostname이 MCP URL. OAuth 2.0 Authorization Code+PKCE S256 또는 Device Flow, 동적 클라이언트 등록, **6자리 페어링 코드는 폰의 HTTPS 동의 페이지에서만 입력**(5회 실패 시 30초 잠금, 2배씩 최대 15분). 토큰은 SHA-256 해시로 폰에 저장, access 30일·refresh 90일 비활성. 그랜트는 `droidpod` **하나(전체 권한)**다.
- **Take Control**: 신뢰하는 브라우저에서 `/take`(패스키/페어링 코드, 30일 세션) → 폰·Browser Space를 사람이 조작. 5분 입력 없으면 폰은 홈 복귀 시도(Android 확인 필요). 사람 조작 중에는 해당 대상에 대해 에이전트 호출 차단. 새 탭에서 비밀번호·코드 입력 권장(기존 탭 스크립트가 입력을 볼 수 있음).
- **Browser Spaces**: 관리 브라우저(Cefrium, LGPL-3.0-or-later, CEF/Chromium)에서 클라이언트별 탭 목록 분리·동시 실행. **모든 Space(개인 포함)가 한 Chromium 프로필/쿠키 공유**, 에이전트는 `page.evaluate`·`page.cdp`로 쿠키·비번 필드 접근 가능(문서에 명시된 트레이드오프). Personal Space는 소유자 전용.
- **보안 기능**: Pause(재부팅 후에도 유지, MCP 503), Revoke All(등록·토큰·패스키·뷰어 세션 폐기), Recent activity(폰에서만, 인자·화면·입력 내용 제외, 클라이언트·도구·시간·결과만), Sensitive App Guard(보호 앱 목록), notification webhook, protected_ui(에이전트가 DroidPod 화면 못 봄), 스크립트 VM(Goja, 파일·네트워크·프로세스·타이머 없음, TypeScript 사전 검사).
- **한계**: Android 9+ 필요, **PIN·패턴·비밀번호 입력 불가**, wake·스크린샷 지원 기기 편차, APK ~200MB, Tailscale 계정 필요, 공개 Funnel 시 CT 로그에 호스트명 노출.

### 12.3 ChatGPT · Gemini 교차 논의 (2027-01-02, 동일 익명 프롬프트)
- ChatGPT·Gemini 각각에 같은 익명 프롬프트를 던져 교차 검토를 받았다(대화 링크는 비공개 보관).
- 질문 골자(개인정보·계정정보 없음): 항상 켜 둔 Windows PC + USB ADB 공기계 + 여러 벤더 MCP 호스트가 붙였다 떼는 개인 AI 허브의 레이어 분리·인증·권한·테넌트 분리·감사 로그·실패 복구·함정·4주 MVP·보안 필수 3가지.
- **공통점(둘 다)**: ① 폰 안에 MCP를 직접 심지 말고 **PC 데몬을 SSOT·오케스트레이터**로, 폰은 워커(adb/scrcpy/접근성) ② MCP는 얇은 교체 계층 ③ stdio로 시작→localhost Streamable HTTP로 확장 ④ 기본 거부 + **코드 레벨 정책 엔진** + 독립 승인 UI + 1회용·만료 승인 토큰 ⑤ tenant_id 전면 태깅·append-only 감사 로그 ⑥ Windows Credential Manager/DPAPI ⑦ 멱등키·불확실 결과 자동 재실행 금지 ⑧ 캡차는 사람 핸드오프 ⑨ 비추천: 무인증 LAN HTTP, 프롬프트 기반 승인, 자격증명의 AI 세션 종속.
- **차이**: ChatGPT는 **작업 상태 머신**과 "Exactly-once 가정 금지", "MCP를 보안 경계로 착각 금지"를 강조. Gemini는 `args_hash`·`screenshot_ref` 구체 스키마, `job_submit→job_status` 비동기 핸들, 민감 화면 마스킹·명령 화이트리스트·비상정지를 추가하고, "폰 내부 MCP 노출 비추천"을 명시.
- **경고**: 둘 다 "모바일 UI 자동화를 API처럼 취급하지 말 것(scrcpy는 미러링 도구)", "캡차/WAF 자동 우회 집착 금지"를 꼽았다 → 이 설계서 §6 정직한 한계와 그대로 합치. 이 교차 논의는 주간 점검 때 필요하면 다시 돌린다(§7).

### 12.4 참고한 공식 사실 (2027-01-02 확인)
- Windows Subsystem for Android: 2025-03-05부터 Microsoft Store에서 제공 종료 (Microsoft Learn).
- scrcpy v5.2(2026-12-22), Android 5.0(API 21)+ 필요 (GitHub).
- MCP 스펙 2026-07-28: HTTP 전송 Authorization은 OAuth 2.1 기반, CIMD 우선·DCR deprecated, RFC 9728/8707/9207 준수 (modelcontextprotocol.io).
- ChatGPT 커스텀 MCP 서버: 공개 HTTPS 엔드포인트 또는 Secure MCP Tunnel, OAuth/CIMD/DCR 지원, 로컬 서버 직접 연결 불가 (OpenAI Learn/Help).
- Gemini 앱 커스텀 Connected Apps(MCP): 미국·18세 이상·영어·개인 Google 계정·기록 켜짐 조건, 공개 HTTPS Streamable HTTP (Google 지원/개발자 문서, 2026-10 기준 — 변동 가능).
- Tailscale Funnel: 베타, MagicDNS+HTTPS 필요, 포트 443/8443/10000만, TLS 전용, 대역 제한 (Tailscale Docs).

---

## 13. 공개 문서 보충 — 시나리오·정책 (2027-01-02)

### 13.1 회사 태블릿 텍스트 우선 시나리오 · 원격 접근

> 상세: [`ops/remote-tablet.md`](ops/remote-tablet.md) · 결정: [`adr/0004-remote-access-tailscale.md`](adr/0004-remote-access-tailscale.md)

- **환경**: 회사에서 **태블릿 + 키보드**로 짧게 타이핑한 한 줄 지시. **음성 없음, 카메라 없음.** 통화하듯 말로 지시할 수 없다.
- **흐름**: 태블릿(Antigravity 앱/CLI, 회사 테넌트 `antigravity-cli-corp`) → (tailnet) → 집 PC 데몬 MCP → 작업 큐(job). 진행 상황은 **짧은 텍스트 응답·상태 한 줄**. 승인이 필요하면 **태블릿 브라우저로 열 수 있는 로컬 승인 페이지(링크 카드)** 로 소유자가 결정한다(승인 결정은 MCP 도구로 못 한다). 사람 인계가 필요한 화면은 **텍스트 설명 + 스크린샷 이미지**로 전달한다(카메라 불가 전제).
- **회사 세션 범위**: 회사 업무·일반 조회·코딩 보조만. 금융·본인 인증·개인 메일·사적 계정은 도구 목록에도 뜨지 않고 기본 거부(§13.4).
- **사내 Wi-Fi 제약**: 사내 Wi-Fi에서 나가는 포트가 막혀 있을 수 있다. **UDP 41641 차단 시 Tailscale은 다른 UDP 또는 DERP(443/HTTPS)로 폴백**(암호화 유지, 지연·대역폭 저하 감수 — 텍스트 위주는 무난, 화면 캡처는 느려질 수 있음). **443 아웃바운드까지 막히면** Tailscale 단독 불가 → 사내 IT에 허용 여부 확인 → 사내가 허용하는 원격 접속 방식 확인 → (허용 시) Cloudflare Tunnel 같은 HTTPS 경로 검토(기본 UDP/TCP 7844 사용) → 안 되면 개인 테더링/사외망.
- **확인됨 vs 미확인**: 사내 Wi-Fi에서 **Antigravity 앱 자체 동작은 확인됨**. 사내 Wi-Fi에서 **집 PC 도달은 아직 미확인** — `ops/remote-tablet.md` §4의 1회 스모크 체크(tailnet 연결 → `tailscale ping` direct/via DERP 기록 → 데몬 TCP 포트 → 테넌트 인증 → `tanbungpod.status` → 정책 확인 → 재부팅 복구)로 확인한다.
- **원격 접속 = 조건부 권장 Tailscale Personal**: 공기계는 tailnet에서 빼고 **PC 데몬만 ACL로 잠근다**(`tag:tanbungpod`, Grants `src(소유자 기기) → dst tag:tanbungpod → tcp:<데몬포트>`). 공기계는 USB ADB 전용 워커(안드로이드 VPN 슬롯은 1개). PC가 꺼지면 tailnet으로도 깨울 수 없어 v1 초기엔 WoL 없이 절전 끄기 + 전원 복구 자동 부팅으로 간다.

### 13.2 PC(Antigravity CLI 호스트) → 안드로이드 폰 제어 방향 (사용자 시나리오)

Antigravity가 PC에서 `agy`로 지시하면, PC 데몬이 **L1 Device Bridge**(ADB + uiautomator2 + scrcpy)를 MCP 도구로 노출해 폰을 제어한다.

```
agy (Antigravity CLI, PC)  ── MCP(stdio) ──▶  PC 데몬(L2)  ── ADB + Device Bridge v1 ──▶  Android 기기(L1)
   device.read_screen / device.screenshot / device.apps / device.notifications
   device.tap / device.swipe / device.type / device.key / device.back / device.open_app / device.reply_notification
   device.wait / lease.status          (§MCP tools.v1.json)
   [정책 엔진·승인 게이트·lease(fencing)·감사]                [screen.tree/capture, input.*, app.launch/list, notification.*, files.*]
```

| 대상 | 연결 방식 | 시점 | 위험·규칙 |
|---|---|---|---|
| **공기계(개발·자동화용)** | USB 직결 ADB, 상시 연결 | **v0 범위** | 위험 낮음. 전용 계정·공장 초기화, `adb tcpip` 안 씀, Tailscale 미설치 |
| **사용자의 주 핸드폰** | ① 무선 ADB(`adb tcpip`) — **기본 비활성**, 켤 때만 **tailnet 내부에서만** 허용(공인 노출·포트포워딩 금지), 사용 후 즉시 끔 ② 폰에서 시작하는 접속(폰의 Antigravity 앱/동반 앱 → PC, PC가 밖에서 먼저 여는 포트 없음) ③ 사람 인계(Take Control) | **v1 이후 권장** (v0는 공기계 USB만) | 위험 높음 → 정책 기본값 `deny`. 같은 네트워크의 다른 기기가 접근 가능, 앱이 접근성 자동화·ADB 입력을 탐지할 수 있음, `FLAG_SECURE`·보안 키보드로 캡처·입력 불가 → 사람 인계 |

- **주 핸드폰 허용 범위 예시**: 알림 읽기·요약, 알림 인라인 답장(매 건 승인), 파일 전송(허용 디렉터리만), 화면 캡처(마스킹), 앱 실행(허용 목록).
- **항상 차단**: 금융 앱(토스·뱅킹·카드)·본인 인증(간편인증·정부24 인증·OTP)·결제·송금·계정 변경·잠금 해제/PIN 입력 → `protectedApps`(`block_all_tools`) + 사람 인계. 금융 앱은 읽기조차 하지 않는다.
- **이 시나리오의 v0 범위**: 공기계 USB 제어까지. 주 핸드폰 무선 제어는 v1 이후(정책·동반 앱 구현 포함).

### 13.3 연락 채널 원칙 — 전화·메일 (사용자 정책)

- **전화는 소유자가 그 건에 대해 허용할 때만** 한다. 기본은 전화하지 않는다(재고 확인 등은 소유자가 직접).
- **기본은 이메일 또는 웹 문의 폼.** 응답이 느려도 괜찮다는 것이 소유자의 판단이다.
- **메일 발송은 소유자 확인 후에만.** 받는 곳의 국가 언어로 쓴다: 한국 매장·고객센터=한국어, 일본=일본어(경어체), 영어권=영어. 외국어 메일은 소유자용 한국어 요약 동봉.
- 작성 원칙·언어별 주의점·템플릿·금지 사항: [`email-templates.md`](email-templates.md)

### 13.4 금융·본인 인증 불변식 · 출처(테넌트)별 스코프 축소 (정책 결정 2027-01-02)

- **금융 앱·본인 인증(토스, 뱅킹, 간편인증, 정부24 인증, OTP 등)은 에이전트가 읽거나 조작하지 않는다.** 인증은 소유자가 **메인폰에서 직접** 한다. 회사(테넌트)에 금융·인증 정보가 넘어가지 않게 하려는 목적도 있다.
  - `protectedApps`: `mode: block_all_tools`(금융 앱) / `human_only`(인증 앱). 서비스 규칙: `login/authenticate: human_only`, `pay: deny`, `read: deny`.
- **출처(테넌트) 기반 스코프 축소**: 회사 태블릿·사내 네트워크 세션(`antigravity-cli-corp`)에는 **업무 범위만 허용**한다. 개인 금융·인증·메일·사적 계정 관련 도구는 **목록에도 뜨지 않거나**(`enabledTools` 화이트리스트) 기본 거부(`deniedServices`).

| 테넌트 | 예 | 허용 스코프 | 노출 금지(목록에서 숨김) |
|---|---|---|---|
| 개인 홈 호스트 | `antigravity-cli` (집 PC·local stdio) | `read`, `job:write`, `device:lease`, `device:read`, `web:read` (+ 소유자 승인 시 `device:act`, `web:act`, `audit:read`) | — |
| 회사 태블릿 호스트 | `antigravity-cli-corp` (사내 Wi-Fi) | `read`, `web:read`만 | `device:*`, `web:act`, `audit:read`, 금융·인증·개인 메일 서비스, `recipe:*` |

- 자세한 정책 예시: `protocol/policy/policy.example.yaml`, 설명: [`limits-and-policy.md`](limits-and-policy.md) §3·§4.

### 13.5 공개 레포 안전 규칙 (2027-01-02)

- 이 레포는 **공개(public)** 다. 실사용 값(실명·전화·이메일·주소·핸들·**예약 코드**·주문번호·계정 번호·토큰/키·구체적 위치·가족 이름)을 문서·예시·커밋 메시지·히스토리에 절대 넣지 않는다. 예시는 플레이스홀더(`<BOOKING_CODE>`, `<ORDER_NUMBER>`, `user@example.com`)만.
- 사용자의 실제 데이터는 비공개 저장소(비공개 GitHub 백업 등)·비공개 문서·로컬 `%LOCALAPPDATA%\tanbungpod\`에만 둔다.
- **푸시 전 자동 점검**: `scripts/check-public-safety.py`(pre-commit/pre-push 훅 `.githooks/`)가 토큰/키·전화·주민번호·이메일·개인 대화 링크·로컬 경로·예약 코드 형태·로컬 deny 목록을 검사해 걸리면 커밋/푸시를 막고 목록만 출력한다. 사용법: [`ops/repo-safety.md`](ops/repo-safety.md).
