# 공개 레포 안전 규칙 · 푸시 전 자동 점검

이 저장소(`tanbung-pod`)는 **공개(public)** 다. 여기 들어간 것은 누구나 읽고, 커밋 히스토리에도 남는다.

## 1. 규칙

- 공개 레포 문서·코드·예시·커밋 메시지에는 **실사용 값**을 절대 넣지 않는다:
  실명·별칭·전화번호·이메일·집/직장 주소·계정 핸들·예약/주문/확인 코드(`<BOOKING_CODE>`)·계정 번호·토큰/키·구체적 위치·가족 이름.
- 예시는 **플레이스홀더**만: `<BOOKING_CODE>`, `<ORDER_NUMBER>`, `{주문번호}`, `{회신 이메일}`, `user@example.com`, `example.com`.
- 사용자의 실제 데이터(정책 값·레시피 인스턴스·자격증명·감사 로그·메일 내용·예약 코드)는 **비공개 저장소**(비공개 GitHub 백업 등) 또는 노션·로컬 `%LOCALAPPDATA%\tanbungpod\`에만 둔다.
- 개인 대화 링크(ChatGPT·Gemini)는 공개하기로 결정한 것만 `scripts/public-safety-allowlist.txt`에 근거와 함께 등록한 뒤 문서에 남긴다.
- 공개 레포의 커밋 작성자는 GitHub 계정의 noreply 주소를 쓴다.

## 2. 푸시 전 자동 점검

`scripts/check-public-safety.py`가 패턴을 검사해 걸리면 커밋/푸시를 막고 **목록만** 출력한다(값은 출력하지 않음).

검사 항목:
- 토큰/키/개인키(`ghp_…`, `github_pat_…`, `sk-…`, `AIza…`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----`), JWT
- 한국 휴대폰·유선 전화번호, 주민등록번호 형태
- 이메일 주소(`@example.com` 등 예시 도메인과 GitHub noreply는 허용)
- 개인 대화 링크(`chatgpt.com/c/…`, `gemini.google.com/app/…`) — allowlist 제외
- 로컬·개인 작업 경로(`/workspace`, `/home/<user>`, `C:\Users` 아래 경로, `notes`, `scheduled-actions`, `handoffs`, `memory/history`)
- 예약/확인 코드 형태(대문자+숫자 10~14자 — 예: 영숫자 10자리 코드). 순수 알파벳 예약 코드 등은 로컬 deny 목록에 직접 적어 검사한다.
- **로컬 deny 목록**(`.public-safety-deny.txt`, gitignore 됨): 실명·핸들·전화·이메일·지역·직장명·예약 코드 등 실제 값을 한 줄에 하나씩 적는다. 이 파일은 커밋되지 않는다.

### 쓰는 법

```bash
# 1) (처음 한 번) 훅 활성화 — pre-commit(스테이징) + pre-push(전체·히스토리)
bash scripts/install-git-hooks.sh

# 2) (처음 한 번) 로컬 전용 deny 목록 만들기 (커밋되지 않음)
cp scripts/public-safety-deny.example.txt .public-safety-deny.txt
#   → 실제 값으로 채운다. 예:  <예약코드 실제값> | 항공 예약 코드

# 3) 수동 점검
python3 scripts/check-public-safety.py --all       # 추적 중인 전체 파일
python3 scripts/check-public-safety.py --history   # 모든 커밋 diff
```

- 훅은 `git config core.hooksPath .githooks`로 동작한다(설치 스크립트가 설정). 되돌리기: `git config --unset core.hooksPath`.
- 훅을 우회해야 하면 `git commit --no-verify`를 쓰지 말고, 먼저 왜 걸렸는지 확인한다.
- 이미 커밋·푸시된 민감 값이 발견되면: 값을 고치고, 필요하면 `git filter-repo`로 히스토리를 정리한 뒤 force-push하고, 해당 값(토큰·코드)은 폐기·재발급한다.

## 3. 허용 목록

`scripts/public-safety-allowlist.txt` — 공개하기로 결정해 문서에 남긴 문자열(공개 대화 링크 등)을 근거와 함께 한 줄씩. 이 문자열을 포함한 줄은 점검에서 제외된다.
