# 원격 접속 · 회사 태블릿 텍스트 우선 시나리오

> 대상: 회사에서 **태블릿 + 키보드**로 글 프롬프트를 쳐서 집 PC의 tanbungpod에 지시하는 경우.
> 근거: GPT·Gemini 교차 검토(2027-01-02, [`../adr/0004-remote-access-tailscale.md`](../adr/0004-remote-access-tailscale.md)) + Tailscale 공식 가격표 확인. 초안 v0.2. **연결은 아직 실측 전(미확인).**

## 1. 시나리오 (텍스트 우선)

- 환경: **음성 없음, 카메라 없음**. 짧게 타이핑한 한 줄 지시.
- 흐름: 태블릿(Antigravity 앱/CLI, 회사 테넌트 `antigravity-cli-corp`) → (tailnet) → 집 PC 데몬 MCP → 작업 큐(job) → 진행 상황은 **짧은 텍스트 응답·상태 한 줄** → 승인 필요 시 **태블릿 브라우저로 열 수 있는 로컬 승인 페이지/링크 카드**(PC가 `127.0.0.1` 승인 페이지를 tailnet으로만 노출) → 사람 인계가 필요한 화면은 **텍스트 설명 + 스크린샷 이미지**로 전달(카메라 불가 전제).
- **회사 세션에서 허용하는 범위**: 회사 업무·일반 조회·코딩 보조만. 금융·본인 인증·개인 메일·사적 계정은 도구 목록에도 뜨지 않고 기본 거부(`docs/limits-and-policy.md` §3·§4). 이유: 회사 네트워크 세션을 거쳐 개인 정보가 나가지 않게.

## 2. 확인된 사실 vs 미확인

| 항목 | 상태 |
|---|---|
| 사내 Wi-Fi에서 Antigravity 앱 자체 동작 | ✅ 확인됨(2027-01-02) |
| 사내 Wi-Fi → 집 PC 도달(tailnet/MCP) | ⬜ **미확인** — §4 스모크 체크로 확인 필요 |
| 사내 Wi-Fi의 UDP 41641 차단 여부 | ⬜ 미확인 |
| 사내 Wi-Fi의 TCP 443 아웃바운드 허용 여부 | ⬜ 미확인 |
| 태블릿에 이미 VPN 앱이 켜져 있는지 | ⬜ 미확인 (안드로이드 VPN 슬롯은 1개) |

## 3. Tailscale 검토 결과 (교차 검토 요지)

**결론: 조건부 권장** — 공기계는 tailnet에서 빼고 **PC 데몬만 ACL로 잠근 Tailscale Personal**을 기본으로. 사내 Wi-Fi에서 DERP/TLS 검사·443 차단이 확인되면 사외망(개인 테더링) 전환 또는 Cloudflare Tunnel 계열 폴백을 별도 경로로 둔다.

### (a) 무료 플랜(Personal) 실제 한도 — 공식 가격표 확인(2027-01)

| 항목 | Personal 한도 |
|---|---|
| 사용자 | 최대 6명 |
| 사용자 소유 기기(User Devices) | 무제한 |
| Tagged resources | 기본 50개(+1개당 월 $1) |
| ACL Groups | 최대 3개 |
| Subnet router · Exit node | 지원(모든 플랜) |
| MagicDNS · ACL/Grants | 지원 |
| Ephemeral resources | 월 1,000분 |

→ 이 구성은 **PC 1대 + 태블릿 1대 = 2대**뿐이라 한도는 여유. 서브넷 라우터·Exit node 기능은 쓸 수 있지만 이 구성에는 필요 없고, **공기계에 켜지 않는다**.

### (b) 라이선스

- Personal은 **비상업적 개인 사용**용(개인 홈랩·집 서버 원격 접속·개인 개발 프로젝트 OK). 유료 서비스 제공·사업체 업무 인프라·수익 창출 상업 운영은 부적합.
- 회사 태블릿·사내 Wi-Fi에서 "회사 업무"에 쓰는 것은 약관·사내 정책 양쪽에서 회색지대 → **개인 접속과 회사 업무의 경계를 분리**하고, 사내 IT 정책이 허용하는 범위에서만 쓴다.

### (c) 한국 가정 네트워크(NAT/CGNAT)에서의 동작

- 홀펀칭이 되면 직접 WireGuard 연결, 실패하면 **DERP(TCP 443)** 릴레이로 폴백(종단 간 암호화는 유지).
- UDP 41641 차단이 곧 DERP는 아니다 — 다른 UDP 경로로 직접 연결될 수 있다. DERP·제어 서버 통신이 허용돼야 한다.
- DERP 체감: **텍스트 프롬프트·상태 조회·짧은 명령은 대체로 무난**, 화면 캡처 전송은 느려질 수 있고, 고해상도 스트리밍·대용량 파일 전송은 비권장.

### (d) 안드로이드 VPN 슬롯

- Android `VpnService`는 동시에 1개 앱만 점유 → 다른 VPN 앱과 동시 사용 불가.
- **공기계에는 VPN 앱(Tailscale 포함)을 두지 않는다**(USB ADB 전용 워커). 원격 접속이 필요한 기기(태블릿)만 Tailscale.
- 태블릿에 회사 VPN이 이미 켜져 있으면 Tailscale 추가 가능 여부 별도 확인.

### (e) PC가 꺼져 있을 때

- 데몬이 PC에 상주하므로 PC가 꺼지면 허브 자체가 죽는다. Tailscale은 꺼진 PC를 직접 깨우지 못한다.
- **v1 초기에는 Wake-on-LAN을 구현하지 않는다**: 절전 끄기 + 전원 복구 시 자동 부팅 + 데몬 자동 시작으로 대신. WoL은 공유기 WoL 전송 또는 별도 상시 장치가 있을 때만 보조 수단.

### (f) 보안 — tailnet 구성

- 구성: **PC = Tagged Resource(`tag:tanbungpod`)**, 태블릿 = 사용자 기기(User Device), **공기계 = tailnet 미참여**.
- Grants(신규 문법) 예시(개념):
  ```json
  { "grants": [ { "src": ["autogroup:member"], "dst": ["tag:tanbungpod"], "ip": ["tcp:<데몬포트>"] } ] }
  ```
  출발지 조건은 소유자 기기로 좁히고, 그 외 전부 기본 거부. 태그는 사용자 기기(태블릿)에는 붙이지 않는다.
- **tailnet 접근 허용 ≠ MCP 권한 허용**: 데몬의 테넌트 스코프 검사·승인·감사는 그대로 유지. 회사 세션은 `antigravity-cli-corp` 테넌트(업무 범위만).
- 키 만료: 태블릿은 켜기(기본 180일), PC는 운영 편의상 끄되 장치 목록 정기 점검·분실/침해 시 즉시 폐기·관리자 계정 MFA.
- MagicDNS 권장 → `<pc-name>:<포트>`(예: `tanbungpod:8765`는 개념 예시)로 접속. 공개 Funnel·포트포워딩은 쓰지 않는다.

### (g) 대안 비교(한 줄씩)

| 방식 | 장점 | 단점 |
|---|---|---|
| Tailscale | NAT 관통·DERP 폴백·무료 Personal·Grants ACL·MagicDNS | 사내 Wi-Fi 정책에 영향(차단 가능) |
| ZeroTier | 가상 LAN·NAT 대응 | 무료 Personal 10대·1개 네트워크 제한, 정책 성숙도 |
| Cloudflare Tunnel | 포트 개방 없이 공개, Access 인증 | `cloudflared`가 기본 UDP/TCP **7844** 사용 — 443만 허용·7844 차단이면 보장 안 됨. 사설망 VPN과 동작이 다름 |
| SSH 포트포워딩 | 단순·추가 SaaS 없음 | 공인 IP·포트 개방·브루트포스/키 관리 부담 |
| 직접 WireGuard | 성능·자체 운영 | NAT/CGNAT 홀펀칭·릴레이·키/ACL 자동화를 직접 부담 |

## 4. 사내 Wi-Fi 제약과 1회 스모크 체크

**사내 Wi-Fi 제약(문서화)**
- 사내 Wi-Fi에서 나가는 포트가 막혀 있을 수 있다. **UDP 41641 차단 시 → Tailscale은 다른 UDP 또는 DERP 443/HTTPS로 폴백**(속도 저하 감수).
- **443 아웃바운드까지 막히면** Tailscale 단독으로는 불가 → ① 사내 IT에 허용 여부 확인 → ② 사내가 허용하는 원격 접속 방식 확인 → ③ (허용 시) Cloudflare Tunnel 같은 HTTPS 경로 검토(7844 필요) → ④ 안 되면 사내 Wi-Fi 대신 개인 테더링/사외망.
- 사내 TLS 검사(SSL Inspection) 프록시가 있으면 DERP도 끊길 수 있다.
- **확인됨**: 사내 Wi-Fi에서 Antigravity 앱 자체 동작. **미확인**: 집 PC 도달.

**스모크 체크리스트 (1회, 태블릿에서 순서대로)**

1. 집 PC: Tailscale 로그인·연결 확인(`tailscale status`), PC에 `tag:tanbungpod` 부여, 데몬 실행·`127.0.0.1` 바인딩.
2. 태블릿: Tailscale 설치·같은 tailnet 계정 로그인 → `tailscale status`에 집 PC가 보이는지. (태블릿에 다른 VPN이 켜져 있으면 먼저 끄기)
3. 태블릿(사내 Wi-Fi): `tailscale ping <pc-name>` → `direct`인지 `via DERP`인지 기록. 응답 없으면 4로.
4. TCP 도달 확인: 태블릿에서 데몬 포트 접속(`nc`/브라우저 등) → 연결 성공 여부. 실패 시 아래 "실패 시 점검 순서".
5. MCP 인증: 회사 테넌트(`antigravity-cli-corp`) 토큰/세션으로 연결.
6. `tanbungpod.status` 호출 → 허브·기기 상태 1줄 응답 확인.
7. 정책 확인: 회사 테넌트 도구 목록에 `device:*`·`web:act`·금융/인증/개인 메일 도구가 **없는지** 확인. 승인 필요한 요청이 오면 태블릿 브라우저로 승인 페이지가 열리는지(링크 카드) 확인.
8. 집 PC 재부팅 후: 자동 부팅·데몬 자동 시작·태블릿 재접속 확인.

**실패 시 점검 순서**
1. 태블릿 Tailscale 연결 상태(로그인·VPN 슬롯 충돌) → `tailscale status`.
2. `tailscale ping` 결과 확인: `via DERP`면 릴레이는 통하지만 느린 것(DERP 443 허용됨). 아예 실패면 3.
3. 사내 Wi-Fi에서 UDP 41641·TCP 443 아웃바운드가 막혔는지 사내 IT/방화벽 정책 확인(사내 TLS 검사 프록시 여부 포함).
4. PC 쪽: Windows 방화벽에 tailnet 인터페이스 데몬 포트 인바운드 허용이 있는지, 데몬이 실행 중인지, PC가 절전/종료 상태가 아닌지.
5. Grants/ACL: `src → dst tag:tanbungpod, tcp:<포트>` 규칙이 있는지(기본 거부).
6. 모두 막히면 대안 경로: 사내 IT 허용 확인 후 Cloudflare Tunnel(7844) 또는 개인 테더링/사외망으로 태블릿 접속.
