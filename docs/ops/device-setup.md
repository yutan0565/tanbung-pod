# 안드로이드 공기계 세팅 체크리스트

> 설계서 [`../design.md`](../design.md) §8.3 · 초안 v0.2(2027-01-02) · **코드 미구현이라 지금은 세팅 전 준비 문서**입니다.

## 1. 공기계(개발·자동화용) — v0 범위

- [ ] **공장 초기화**. 메인폰·주 사용 계정 금지. 전용 Google 계정만(가능하면).
- [ ] 금융 앱·본인 인증 앱은 설치하지 않는다. (설치하더라도 `protectedApps`로 전면 차단)
- [ ] 개발자 옵션 → **USB 디버깅** 켬 (**네트워크 ADB `adb tcpip`는 쓰지 않음**)
- [ ] USB 케이블은 데이터 되는 품질 좋은 것, PC 메인보드 포트에 직결(허브 지양)
- [ ] PC에 USB 드라이버 설치(제조사 드라이버 또는 Google USB Driver/WinUSB) → `adb devices`에서 `unauthorized`면 폰에서 RSA 승인 → `device` 확인
- [ ] (v1 선택) 에이전트 APK: Android 13+면 앱 정보→제한된 설정 허용 → 접근성 서비스·알림 접근 허용 → 배터리 최적화 예외
- [ ] 화면 잠금 PIN 설정(PIN 자동 입력 금지 정책), 잠금화면 단축키 끔, 자동 회전 끔(세로 고정)
- [ ] 충전 관리: **충전 80% 제한**(지원 기기: Pixel "80% 제한", 삼성 "배터리 보호" 등) → 상시 충전 배터리 스웰링 완화
- [ ] 불필요한 자동 업데이트·알림 끔(OS 보안 업데이트는 유지하되 시점 통제)
- [ ] **Tailscale 등 VPN 앱은 설치하지 않는다** — 공기계는 PC의 USB ADB 워커. 안드로이드는 VPN을 한 번에 하나만 허용하므로 다른 VPN과 충돌하기도 한다.

## 2. 브리지 v0 (ADB + uiautomator2 + scrcpy)

- [ ] `adb devices` → `device` 상태 확인(heartbeat 2초 감시는 PC `devicemgr`이 담당)
- [ ] `uiautomator2` 초기화(`python -m uiautomator2 init`) → 접근성 트리 덤프 확인
- [ ] `scrcpy` 화면 미러·입력 동작 확인(사람 인계 뷰어 기반)
- [ ] Device Bridge 계약(`protocol/device-bridge/v1/`) 순서대로 구현·검증: `device.status` → `lease.acquire` → `screen.tree` → `screen.capture` → `input.tap` → `outcome` 확인
- [ ] 잠금 상태에서 `DEVICE_LOCKED`, `FLAG_SECURE` 화면에서 `CAPTURE_BLOCKED`, 비밀번호 입력란에서 `SECURE_INPUT_BLOCKED`가 `not_sent`로 오는지 확인
- [ ] USB를 뽑았다 꽂았을 때 10초 내 재연결·상태 복구(`DEVICE_RECONNECTED` 후 컨텍스트 무효) 확인

## 3. 알림·파일 등 (정책 허용 범위 안에서만)

- [ ] 알림 접근 권한 허용(NotificationListenerService, v1 APK) 또는 `dumpsys notification` 경로 확인
- [ ] 파일 전송은 허용 디렉터리(예: `/sdcard/Download/tanbungpod/`)만. 심볼릭 링크·경로 탈출 차단 테스트
- [ ] `clipboard.get/set`은 기본 비활성. 켜더라도 보호 앱에서는 차단

## 4. 하지 않는 것

- 메인폰 사용, 루팅, `adb tcpip`(네트워크 ADB) 노출, 금융 앱 자동 조작, 잠금 해제·PIN 자동 입력, 화면 캡처 우회.

## 5. 주 핸드폰을 (선택적으로) 제어할 때 — v1 이후

주 핸드폰은 기본 대상이 아닙니다. 소유자가 명시적으로 등록한 "허용 기기"일 때만 아래 중 하나로 연결합니다. 정책 기본값은 `deny`.

| 방법 | 설명 | 한계·주의 |
|---|---|---|
| 무선 ADB (`adb tcpip`) | **기본 비활성**. 켤 때만 **tailnet 내부에서만** 허용(공인 노출 금지). 사용 후 즉시 끔 | 같은 네트워크의 다른 기기가 접근 가능, 강한 권한 |
| 동반 앱(companion app) 경로 | 폰에서 접속을 시작해 PC와 tailnet/로컬 포트로 연결(PC가 밖에서 먼저 찾아가는 포트를 열지 않음) | 앱 설치·권한 필요(구현은 v1 이후) |
| 사람 인계(Take Control) | 연결이 어려우면 폰 화면을 사람이 직접 조작 | 자동화 아님 |

- 허용 범위 예시: 알림 읽기·요약, 알림 인라인 답장(매 건 승인), 파일 전송(허용 디렉터리), 화면 캡처(마스킹), 앱 실행(허용 목록).
- 항상 차단: 금융 앱(토스·뱅킹·카드)·본인 인증(간편인증·정부24 인증·OTP)·결제·송금·계정 변경·잠금 해제/PIN.
- 탐지되면(접근성 자동화·ADB 입력 차단, `FLAG_SECURE`) 사람 인계로 전환.
