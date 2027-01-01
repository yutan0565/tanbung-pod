# ADR 0002 — v0 AI 호스트는 Antigravity CLI(`agy`), 로컬 stdio

- 상태: 채택 (2027-01-02)
- 관련: [`docs/design.md`](../design.md) §4.4, §11 · [`docs/agent-handbook.md`](../agent-handbook.md)

## 맥락

여러 AI 호스트가 붙을 수 있는 구조지만, v0에서 실제로 먼저 붙여 검증할 단일 호스트를 정해야 했다. 소유자는 "유료를 쓰더라도 Google 계정 하나로 통일"을 택했고, Gemini CLI는 개인 무료·Google AI Pro 계정을 더 이상 받지 않으며(2026-06-18~) Antigravity CLI가 그 자리를 대신한다. 클라우드 웹 커넥터(ChatGPT/Gemini 앱)·공개 HTTPS 터널·OAuth 2.1은 v0 범위 밖이다.

## 결정

1. **v0 AI 호스트 = Antigravity CLI(`agy`)**, Google 계정 하나로 통일. 무료 주간 한도로 시작 → 부족하면 **Google AI Pro**. 그 외 Claude·ChatGPT 유료 구독은 v0에서 도입하지 않는다.
2. **연결 방식 = 로컬 stdio.** `agy mcp add tanbungpod -- <경로>/tanbungpod-mcp`로 등록. 설정은 `~/.gemini/config/mcp_config.json`(전역) 또는 `<작업폴더>/.agents/mcp_config.json`(워크스페이스).
3. **테넌트 `antigravity-cli`** — 도구 스코프를 부여하고 `enabledTools`/`disabledTools`로 노출을 제한한다(보안 경계는 데몬의 스코프 검사).
4. 도구 schema·데몬 코드는 Antigravity 전용으로 짜지 않는다. `protocol/mcp/tools.v1.json`만 지키면 다른 호스트(Codex CLI·Claude Code 등)는 나중에 같은 stdio 서버를 그대로 붙인다.
5. 작업 워크스페이스는 개인 파일과 분리한 빈 폴더, `trust` 자동 승인 옵션은 켜지 않는다.

## 결과

- v0는 로컬 stdio 하나로 단순하고 안전(네트워크 노출 없음). 원격은 tailnet 전용(조건부, [`ADR 0004`](0004-remote-access-tailscale.md)).
- 회사 태블릿에서 같은 호스트를 쓸 때는 별도 테넌트(`antigravity-cli-corp`)로 분리해 업무 범위만 허용한다([`docs/limits-and-policy.md`](../limits-and-policy.md) §4).
