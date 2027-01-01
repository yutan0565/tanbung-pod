# Windows PC 세팅 체크리스트

> 설계서 [`../design.md`](../design.md) §8 기반 · 초안 v0.2(2027-01-02) · **코드 미구현이라 지금은 세팅 전 준비 문서**입니다.
> 실제 개인 데이터(정책 값·계정·자격증명)는 레포에 쓰지 말고 `%LOCALAPPDATA%\tanbungpod\`에만 둡니다.

## 8.0 초기화 전 듀얼부팅 정리 → WSL만 사용 (결정 2027-01-02)

> 결정: **듀얼부팅 리눅스는 더 이상 쓰지 않고 WSL만 사용**, 300GB를 포함한 1TB 전체를 윈도우가 사용한다.

- [ ] 리눅스 쪽에 남길 파일을 외장/USB로 백업 (리눅스 파티션은 윈도우 탐색기에서 안 보임)
- [ ] 윈도우 "이 PC 초기화"만 돌리면 리눅스 파티션과 GRUB이 남아 부팅 오류가 남 → **윈도우 설치 USB로 부팅**해 설치 화면에서 **모든 파티션 삭제** → 할당되지 않은 공간으로 만들고 윈도우만 새로 잡는다
- [ ] 윈도우 설치 USB로 부팅해 모든 파티션 삭제 후 **할당되지 않은 1TB 공간에 그대로 설치** → 하나의 `C:`로 잡힌다. 듀얼부팅 자유 공간은 남기지 않는다
- [ ] 리눅스가 필요하면 나중에 **WSL2**로 설치

## 8.1 설치·드라이버

- [ ] UEFI: BIOS 최신, 가상화(VT-x/SVM) 켬, XMP/EXPO, Secure Boot, 부팅 순서 확인
- [ ] Windows 11 설치 → Windows Update(칩셋·GPU·랜·오디오 드라이버). OEM 유틸은 최소만
- [ ] BitLocker 켜기 + 복구키 보관, Windows Hello, 자동 로그인 끄기, Defender·방화벽 기본 유지
- [ ] 전원: 절전/최대 절전 끔, **빠른 시작 끔**, **USB 선택적 절전 모드 해제**(전원 옵션→USB 설정→끄기)
- [ ] Windows Update 활성 시간 설정, 자동 재시작 관리(서비스로 도는 데몬은 재부팅 후 자동 기동)
- [ ] 전원 복구 시 자동 부팅(BIOS "AC Power Loss → Power On") 설정 — 원격 접속 전제

## 8.2 개발 도구

- [ ] Git, GitHub CLI(`gh auth login`), PowerShell 7, Windows Terminal, VS Code/Cursor
- [ ] Python 3.13 + `uv`, Node LTS(fnm/nvm)
- [ ] Android platform-tools(`adb`), `scrcpy`(winget), 필요 시 uiautomator2(Python 패키지)
- [ ] WSL2 설치(듀얼부팅 대신)

## 8.3 공기계(Android) 세팅

→ [`device-setup.md`](device-setup.md) 참고.

## 8.4 데몬 설치·상시화

- [ ] `tanbung-pod` 내려받아 `windows/` 빌드·설치 (구현 후)
- [ ] Windows 서비스 등록(WinSW/NSSM 또는 Task Scheduler "시스템 시작 시", 로그인 없이 실행), 전용 로컬 계정 권장, 로그 폴더 ACL 제한
- [ ] `127.0.0.1` 바인딩 확인, 방화벽 인바운드 규칙 없음 확인
- [ ] `adb` 서버를 데몬이 관리(재시작·재연결 루프), USB 분리/재연결 자동 복구 확인

## 8.5 브라우저·MCP 연결 (로컬)

- [ ] 브라우저 워커: Playwright Chromium 설치, 영구 프로필 `%LOCALAPPDATA%\tanbungpod\browser-profile` 생성
- [ ] 시나리오 사이트(웹 메일 등)는 로컬 뷰어로 **1회 수동 로그인**(캡차·2차 인증 통과)
- [ ] 로컬 MCP 호스트 설정에 stdio 등록: `agy mcp add tanbungpod -- <경로>/tanbungpod-mcp` (또는 `~/.gemini/config/mcp_config.json`)
- [ ] 호스트별 테넌트 스코프 등록 (`antigravity-cli`, 회사 태블릿은 `antigravity-cli-corp`)
- [ ] 스모크 테스트: `tanbungpod.status` → 기기·브라우저 상태 확인
- [ ] 재부팅 후 자동 기동, USB 분리/재연결, 폰 잠금 시 중단·해제 후 재개, 승인 게이트 차단, 감사 로그 기록, Pause 킬 스위치 확인

## 8.6 원격 접속 (집 밖 — 조건부, Tailscale)

> 상세 판단·근거: [`remote-tablet.md`](remote-tablet.md) · 결정 기록 [`../adr/0004-remote-access-tailscale.md`](../adr/0004-remote-access-tailscale.md)

- [ ] (조건부) **Tailscale Personal(무료)** 설치·로그인 — Windows PC만 tailnet에 넣는다. **공기계에는 Tailscale을 설치하지 않는다**(USB ADB 전용 워커).
- [ ] PC에 태그(`tag:tanbungpod`)를 붙여 서버 리소스로 관리. 원격 호출 기기(회사 태블릿 등)는 사용자 기기(User Device)로 둔다.
- [ ] Grants/ACL: `src: [autogroup:member] → dst: [tag:tanbungpod] → ip: [tcp:<데몬 포트>]`만 허용. 그 외 전부 기본 거부. (tailnet 접근 허용과 MCP 권한 허용은 별개 — 데몬의 테넌트 스코프 검사는 그대로 유지)
- [ ] MagicDNS 켜기 → `<pc-name>:<포트>`로 접속. 키 만료: 태블릿은 켜기(기본 180일), PC는 운영 편의상 끄되 장치 목록 정기 점검·분실 시 즉시 폐기·관리자 MFA.
- [ ] Windows 방화벽: tailnet 인터페이스에서 데몬 포트만 인바운드 허용(공인 인터페이스 노출 금지, 라우터 포트포워딩 없음)
- [ ] **Wake-on-LAN은 v1 초기에는 구현하지 않는다** — 절전 끄기 + 전원 복구 자동 부팅으로 대신. PC가 꺼지면 tailnet으로도 깨울 수 없다(WoL은 공유기/별도 상시 장치가 있을 때만 보조 수단).
- [ ] **회사 태블릿 스모크 체크**: [`remote-tablet.md`](remote-tablet.md) §4의 8단계 체크리스트.

## 8.7 사내 Wi-Fi 제약 (기록)

- 사내 Wi-Fi에서 **Antigravity 앱 자체 동작은 확인됨**(2027-01-02). **집 PC 도달은 아직 미확인.**
- 사내 Wi-Fi는 UDP 41641을 막을 수 있다 → Tailscale은 다른 UDP 경로 또는 **DERP(TCP 443)** 릴레이로 폴백(암호화는 유지, 지연·대역폭 저하). 텍스트 프롬프트·상태 조회는 대체로 무난, 화면 캡처·대용량 전송은 느려질 수 있음.
- 443 아웃바운드까지 막히면 Tailscale 단독으로는 불가 → 사내 IT에 허용 확인 → 사내 허용 원격 접속 방식 확인 → (허용 시) Cloudflare Tunnel 같은 HTTPS 경로 검토 → 안 되면 사내 Wi-Fi 대신 개인 테더링/사외망.
  - 참고: Cloudflare Tunnel(`cloudflared`)은 기본 UDP/TCP 7844를 쓰므로 443만 허용·7844 차단이면 보장되지 않는다.
