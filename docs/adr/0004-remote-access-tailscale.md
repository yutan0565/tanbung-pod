# ADR 0004 — 원격 접속: Tailscale 조건부 채택 · 회사 태블릿 텍스트 우선 시나리오

- 상태: 조건부 채택 (2027-01-02) — 사내 Wi-Fi에서 **집 PC 도달은 미확인**, 스모크 체크 후 확정
- 관련: [`docs/ops/remote-tablet.md`](../ops/remote-tablet.md) · [`docs/ops/windows-setup.md`](../ops/windows-setup.md) §8.6 · [`docs/design.md`](../design.md) §2.3

## 맥락

소유자는 회사에서 **태블릿 + 키보드**로 글 프롬프트를 쳐서 집 PC의 tanbungpod에 지시한다(음성·카메라 불가). 태블릿은 사내 Wi-Fi에 있고, 사내 Wi-Fi에서 Antigravity 앱 자체 동작은 확인됐지만 집 PC 도달은 미확인이다. 원격 접속 후보로 Tailscale을 제안했고, 그 제약을 혼자 판단하지 말고 GPT·Gemini에 같은 익명 질문으로 교차 검토를 받았다(무료 플랜 한도·라이선스·한국 NAT/DERP·안드로이드 VPN 슬롯·PC 꺼짐/WoL·보안/ACL·대안 비교 + 사내 Wi-Fi UDP 차단/443 폴백 전제).

- ChatGPT 대화: <https://chatgpt.com/c/6b37c823-7ff4-83ec-974f-74768809b322> (같은 대화의 후속 질문)
- Gemini 대화: <https://gemini.google.com/app/7a088a3cd263d2c8> (같은 대화의 후속 질문)

## 결정

1. **조건부 권장: Tailscale Personal(무료)** — PC 1대 + 원격 기기(태블릿) 1대만 tailnet에 넣는다. **공기계는 tailnet 미참여**(USB ADB 전용 워커; 안드로이드 VPN 슬롯은 1개뿐).
2. PC는 `tag:tanbungpod` Tagged Resource, 태블릿은 사용자 기기(User Device). Grants/ACL은 `src(소유자 기기) → dst tag:tanbungpod → tcp:<데몬포트>`만 허용, 기본 거부. MagicDNS 사용.
3. **tailnet 접근 허용과 MCP 권한은 별개** — 데몬의 테넌트 스코프·승인·감사 유지. 회사 태블릿은 별도 테넌트(`antigravity-cli-corp`)로 업무 범위만 허용(금융·인증·개인 메일 도구는 목록에도 없음).
4. **v1 초기에는 Wake-on-LAN을 구현하지 않는다** — 절전 끄기 + 전원 복구 시 자동 부팅 + 데몬 자동 시작. PC가 꺼지면 tailnet으로도 깨울 수 없다.
5. 사내 Wi-Fi 제약: UDP 41641 차단 시 다른 UDP 또는 DERP(443/HTTPS) 폴백(지연·대역폭 저하 감수). 443까지 막히면 Tailscale 단독 불가 → 사내 IT 허용 확인 → 사내 허용 원격 접속 방식 확인 → (허용 시) Cloudflare Tunnel(기본 UDP/TCP 7844) 검토 → 안 되면 개인 테더링/사외망.
6. **첫 단계는 돈·시간을 더 쓰기 전에 스모크 체크**: PC·태블릿 Tailscale 연결 → 회사 Wi-Fi에서 `tailscale ping`(direct vs via DERP 기록) → 데몬 TCP 포트 접근 → 테넌트 인증 → `tanbungpod.status` → 정책 확인 → 재부팅 복구. 절차는 `docs/ops/remote-tablet.md` §4.

## 확인된 무료 플랜 한도 (Tailscale 공식 가격표, 2027-01)

| 항목 | Personal |
|---|---|
| 사용자 | 최대 6명 |
| 사용자 소유 기기 | 무제한 |
| Tagged resources | 기본 50개(+$1/월/개) |
| ACL Groups | 최대 3개 |
| Subnet router · Exit node | 지원 |
| MagicDNS · ACL/Grants | 지원 |
| 라이선스 | 비상업적 개인 사용(Personal) |

## 대안 비교 요지

- **ZeroTier**: 조건부(무료 10대·1네트워크 제한, 정책 성숙도).
- **Cloudflare Tunnel**: 조건부(HTTP 서비스·브라우저 기반 접근에 적합; 7844 통신 필요, 사설망 VPN과 동작 방식 다름).
- **SSH 포트포워딩 / 직접 WireGuard**: 비권장(공인 IP·포트 개방·키/ACL 관리 부담).
