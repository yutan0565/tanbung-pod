# 구현 착수 브리프 (v0) — 코드 쓰는 에이전트용

> 2027-01-02 · 대상: 집 Windows PC에서 이 레포를 처음 여는 **AI 코딩 에이전트**(v0 예: Antigravity CLI `agy`, 무료 Gemini CLI).
> 목적: 설계 문서와 프로토콜 계약만 있는 지금 상태에서 **첫 코드를 어떤 순서로 어떻게 쓸지**를 이 문서 하나로 끝낸다. 앞선 결정을 다시 묻지 말고 여기 적힌 대로 시작한다.

## 0. 지금 상태와 정해진 것 (2027-01-02 확정 — 되묻지 않는다)

- 레포: 공개(public) · MIT. **코드 미구현** — `windows/`·`android/`에는 README만 있다.
- **스택**: Windows 데몬 **Python 3.13 + `uv`** · 공식 MCP SDK · `pydantic` · SQLite WAL · Playwright(후속) · `uiautomator2`(후속).
- **먼저 쓰는 곳**: **`windows/`** (PC 데몬이 작업 큐·정책·승인·감사의 진실의 원본이라, 안드로이드 브리지는 그 다음이다).
- **v0 호스트 연결**: 로컬 **stdio MCP만**. 클라우드 웹 커넥터·공개 HTTPS 터널·OAuth 2.1은 v0 범위 밖.
- **안드로이드 v0**: USB ADB + `uiautomator2` + `scrcpy`만. **APK 없음**.
- **금융·본인 인증 앱은 읽지도 조작하지도 않는다.** 인증은 소유자가 메인폰에서 직접 한다.
- 개인 데이터(정책 값·레시피 인스턴스·자격증명·감사 로그·브라우저 프로필·화면 캡처)는 **레포 밖** `%LOCALAPPDATA%\tanbungpod\`에만 둔다. 레포에는 스키마와 익명 예시만.

## 1. 시작하기 전에 읽을 것 (순서대로)

1. [`../README.md`](../../README.md) → [`../design.md`](../design.md) §3(계층)·§5(보안)·§6(한계)·§10(구조)·§11(결정 현황)
2. [`../architecture.md`](../architecture.md) — 모듈 책임·인터페이스
3. [`../agent-handbook.md`](../agent-handbook.md) — §5 도구 사용 규칙, **§6 첫 작업 순서**, §7 하지 않는 것, §9 공통 원칙
4. [`../../protocol/README.md`](../../protocol/README.md) — `mcp/tools.v1.json` · `jobs/` · `policy/` · `recipes/` · `device-bridge/v1/` · `fixtures/`
5. [`../security-model.md`](../security-model.md) · [`../limits-and-policy.md`](../limits-and-policy.md)

문서와 코드가 어긋나면 **문서가 계약**이다. 문서가 틀렸다고 판단되면 코드로 덮지 말고 ADR에 적고 소유자에게 확인한다.

## 2. 첫 목표 — 1주차 중 PC에서 끝낼 수 있는 것

목표는 "돌아가는 최소 세로 조각"이다. 아래 4개가 순서다. **앞 단계 테스트가 통과하지 못하면 다음으로 넘어가지 않는다.**

1. **계약 검증기** — `protocol/`의 JSON Schema를 `pydantic` 모델로 로드·검증하는 로더와, `protocol/fixtures/*.json`을 돌리는 계약 테스트. 스키마가 깨지면 여기서 멈춘다.
2. **`jobs` + `audit`** — SQLite(WAL) 기반 작업 큐·상태 머신·체크포인트·`idempotency_key`, append-only JSONL 해시 체인 감사(**fail-closed**: 감사 기록을 확보하지 못하면 쓰기 작업 실행 안 함). 정책·실행 없이 테스트 가능해야 한다.
3. **`windows/` 스켈레톤 + 데몬 + CLI** — Windows 서비스로 뜰 수 있는 데몬 뼈대, `devicemgr`(ADB 연결 감시·재연결·상태 머신), `tanbungpodctl status|jobs`.
4. **`mcp-host` stdio** — `tanbungpod.status` 같은 읽기 도구부터 노출. 쓰기 도구는 **승인 없이는 차단**(`PENDING_APPROVAL`)으로만 존재.

`android/bridge` v0·`policy` 평가기·승인 UI·`browser` 워커·레시피 러너는 그다음이다(핸드북 §6 표 그대로).

## 3. 만들 것 (경로 규칙)

```
windows/
├── pyproject.toml            # Python 3.13, uv, 의존성 최소
├── src/tanbungpod/
│   ├── contracts/            # protocol 스키마 로더·검증
│   ├── jobs/  audit/  policy/  approvals/
│   ├── daemon/  mcp/  cli/
│   └── __init__.py
├── tests/                    # fixtures 기반 계약 테스트 · jobs/audit 단위 테스트
└── packaging/                # (후속) WinSW/NSSM 서비스 스크립트
```

- 모듈 경계는 `architecture.md` §3의 이름을 쓴다(`devicemgr`, `jobs`, `policy`, `approvals`, `audit`, `creds`, `browser`, `locks`, `mcp-host`, `runner`, `ops`).
- 결과 봉투·오류 코드는 [`protocol/mcp/result-contract.md`](../../protocol/mcp/result-contract.md)와 `errors.v1.json` 그대로. 새 코드 값 임의 추가 금지.
- 쓰기 결과는 항상 `sent | not_sent | unknown`. `unknown`은 재시도 금지.
- 로컬 IPC는 루프백(`127.0.0.1`)에 런치마다 새로 만드는 비밀 토큰. **외부 바인딩 없음.**

## 4. 완료 판정 (첫 PR)

- `uv sync` 후 `uv run pytest`가 통과한다(계약 fixture 테스트 포함).
- `uv run tanbungpodctl status`가 JSON을 띄운다.
- `uv run python -m tanbungpod.mcp`가 stdio로 MCP 핸드셰이크되고 `tanbungpod.status`를 응답한다.
- 레포에 실명·이메일·전화·주소·토큰·예약 코드가 없다. `python3 scripts/check-public-safety.py --all` 통과.
- 커밋은 작게, 메시지는 `feat:`/`fix:`/`docs:`/`test:` 접두어.
- 아직된 결정은 `docs/adr/`에 ADR 1장(번호 이어서).

## 5. 하지 말 것

- `protocol/` 스키마 바꾸기 (바꿔어야 하면 `v2/` 폴더 + ADR + 양쪽 테스트 통과).
- 승인 결정 도구(`approval.decide` 류) 만들기 — 승인은 PC 로컬 UI에서 소유자만 한다.
- 잠금 해제·PIN·비밀번호·OTP 입력, 브라우저 쿠키·CDP 직접 접근, PC 셸·파일시스템 도구.
- 클라우드 웹 커넥터·공개 터널·OAuth 서버 (v0 범위 밖).
- 실제 개인정보를 예시·테스트·커밋 메시지에 넣기.

## 6. 모르는 것 (지어내지 말고 소유자에게 묻기)

- Windows PC 사양·USB 포트 수·상시 켜기 전력/소음
- 초기화할 안드로이드 공기계 모델·Android 버전·충전 80% 제한 메뉴 지원
- 토스 등 금융 앱이 ADB 입력·접근성 자동화·화면 캡처를 어디까지 막는지(실측 필요)

확인 전까지는 해당 기능을 "가정" 밑에 두지 말고 **기능 토글로 분리**해 두거나, 조건 없이 도는 부분부터 완성한다.
