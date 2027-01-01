# android/

USB에 상시 연결한 초기화 **공기계 Android** 쪽 부분입니다. **구현 전** — 아직 코드는 없습니다.

## 현재 상태 (2027-01-02)

- 있는 것: 프로토콜 계약 초안 v1([`../protocol/device-bridge/v1/`](../protocol/device-bridge/v1/methods.json)) — 이 폴더의 브리지·APK가 구현할 계약.
- 없는 것: 코드(`bridge/`, `agent-app/` 미구현).
- **v0 범위**: 공기계 USB 직결 ADB + `uiautomator2` + `scrcpy`만(APK 없이). 오래된 `lease_epoch` 명령은 `LEASE_STALE`로 거절.
- **주 핸드폰 무선 제어는 v1 이후 권장**: 무선 ADB(`adb tcpip`)는 기본 비활성, 켤 때만 tailnet 내부에서만 허용·사용 후 즉시 끔. 또는 폰에서 시작하는 동반 앱 경로·사람 인계. 금융 앱·본인 인증은 항상 차단.
- 세팅 체크리스트: [`../docs/ops/device-setup.md`](../docs/ops/device-setup.md)

## 맡을 역할

실제 단말에서 앱 실행, 화면 상태 읽기, 입력, 알림 조회, 파일 전송을 합니다. **로직·정책·비밀값은 두지 않습니다.** PC 데몬이 제어하는 실행 장치(워커)입니다.

- **v0 — 순수 ADB 브리지(문서 + 스크립트)**: `adb` + `uiautomator2`(접근성 트리) + `scrcpy`(화면 미러·입력). APK 없이 시작.
- **v1 — (선택) 에이전트 APK**: AccessibilityService, NotificationListenerService, Foreground Service. PC와 로컬 포트(`adb forward`/`adb reverse`)로만 통신하며 PC 없이는 아무 것도 하지 않습니다.

Device Bridge 계약(`protocol/device-bridge/v1/`)의 `device.status`, `screen.tree`, `screen.capture`, `input.*`, `app.*`, `notification.*`, `files.*`, `clipboard.*`를 구현 대상으로 합니다. 쓰기 동작은 `sent | not_sent | unknown` 결과 계약을 따르고, `unknown`은 재실행하지 않고 사람 확인으로 넘깁니다.

## 예정 구조 (설계서 §10)

```
android/
├── README.md
├── bridge/        # v0: ADB + uiautomator2 + scrcpy 래퍼 (Device Bridge v1 구현)
├── agent-app/     # v1(선택): 접근성·알림 에이전트 APK 소스
└── docs/          # 기기 호환성·제약(FLAG_SECURE, 보안 키보드), 트러블슈팅
```

네트워크 ADB(`adb tcpip`)는 쓰지 않고, 루팅하지 않으며, 메인폰은 사용하지 않습니다.
