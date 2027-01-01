#!/usr/bin/env python3
"""tanbungpod 공개 레포 안전 점검 (pre-commit / pre-push 훅용).

공개(public) 저장소에 개인 식별 정보·비밀값·예약 코드가 들어가는 것을 막는다.
걸리면 무엇이 어디서 걸렸는지 "목록만" 출력하고 0이 아닌 코드로 끝난다(값은 출력하지 않음).

사용법:
    python3 scripts/check-public-safety.py            # 자동: staged 있으면 staged, 없으면 추적 중 전체
    python3 scripts/check-public-safety.py --staged   # 스테이징된 파일만
    python3 scripts/check-public-safety.py --all      # 추적 중인 전체 파일
    python3 scripts/check-public-safety.py --history  # 모든 커밋 diff까지

준비(로컬 전용, 커밋 금지):
    .public-safety-deny.txt  (gitignore 됨) 에 실명·핸들·전화·이메일·예약 코드 같은
    "절대 나오면 안 되는 값"을 한 줄에 하나씩 적는다.  # 주석은 '#'.
    형식: <찾을 문자열> [| 설명]   (대소문자 구분 없음)

허용 목록:
    scripts/public-safety-allowlist.txt — 공개하기로 결정해 문서에 남긴 문자열(예: 공개 대화 링크).
    이 파일에 있는 문자열을 포함한 줄은 위반에서 제외한다.

종료 코드: 0 통과 / 1 위반 있음 / 2 설정 오류
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DENY_FILE = os.path.join(ROOT, ".public-safety-deny.txt")
ALLOW_FILE = os.path.join(ROOT, "scripts", "public-safety-allowlist.txt")

# 파일 자체/예시는 검사에서 뺀다(패턴·플레이스홀더가 들어 있으므로)
SKIP_PATHS = {
    "scripts/check-public-safety.py",
    "scripts/public-safety-allowlist.txt",
    ".public-safety-deny.txt",
}

# (이름, 정규식, 설명)
PATTERNS = [
    ("TOKEN_OR_KEY", re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"), "토큰/키/개인키"),
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "JWT"),
    ("KR_MOBILE", re.compile(r"(?<![0-9])01[016789][-. ]?[0-9]{3,4}[-. ]?[0-9]{4}(?![0-9])"), "한국 휴대폰 번호"),
    ("KR_LANDLINE", re.compile(r"(?<![0-9])0[2-6][0-9]?-[0-9]{3,4}-[0-9]{4}(?![0-9])"), "한국 유선 전화번호"),
    ("RRN", re.compile(r"(?<![0-9])[0-9]{6}[- ][1-4][0-9]{6}(?![0-9])"), "주민등록번호 형태"),
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "이메일 주소"),
    ("PRIVATE_CONVO_URL", re.compile(r"(chatgpt\.com/c/[0-9a-f-]{16,}|gemini\.google\.com/app/[0-9a-f]{10,})"), "개인 대화 링크"),
    ("LOCAL_PATH", re.compile(r"(/workspace/|/home/[a-z0-9_-]+/|C:\\\\Users\\\\[^\\]+|(?<![a-z])notes/|scheduled-actions/|handoffs/|memory/history/)"), "로컬·개인 작업 경로"),
    ("BOOKING_LIKE", re.compile(r"(?<![A-Za-z0-9])(?=[A-Z0-9]{10,14}(?![A-Za-z0-9]))(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]{10,14}"), "예약/확인 코드 형태(대문자+숫자 10~14자) — 실제 코드는 .public-safety-deny.txt에도 넣는다"),
]

EMAIL_ALLOW = re.compile(r"@(example\.com|example\.net|example\.org|example\.invalid|users\.noreply\.github\.com)$", re.I)


def run(cmd: list[str]) -> str:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True).stdout


def load_lines(path: str) -> list[str]:
    out = []
    if os.path.exists(path):
        for raw in open(path, encoding="utf-8", errors="replace"):
            line = raw.strip()
            if line and not line.startswith("#"):
                out.append(line)
    return out


def load_deny() -> list[tuple[str, str]]:
    deny = []
    for line in load_lines(DENY_FILE):
        parts = line.split("|", 1)
        lit = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else "deny 목록"
        if lit:
            deny.append((lit, desc))
    return deny


def load_allow() -> list[str]:
    # 형식: <문자열> | <근거>  → 앞의 문자열만 사용
    return [l.split("|", 1)[0].strip() for l in load_lines(ALLOW_FILE) if l.split("|", 1)[0].strip()]


def is_skipped(path: str) -> bool:
    path = path.replace("\\", "/").lstrip("./")
    if path in SKIP_PATHS or path.startswith("scripts/public-safety") or path.startswith(".public-safety"):
        return True
    if ".git/" in path or path.startswith(".git"):
        return True
    binary_ext = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".apk", ".ttf", ".woff", ".woff2")
    return path.lower().endswith(binary_ext)


def scan_text(path: str, text: str, deny, allow) -> list[tuple[str, int, str, str]]:
    """returns list of (file, lineno, kind, desc)"""
    hits = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if any(a in line for a in allow):
            continue
        for name, rx, desc in PATTERNS:
            m = rx.search(line)
            if not m:
                continue
            if name == "EMAIL" and EMAIL_ALLOW.search(m.group(0)):
                continue
            hits.append((path, lineno, name, desc))
        low = line.lower()
        for lit, desc in deny:
            if lit.lower() in low:
                hits.append((path, lineno, "DENY_LIST", desc))
    return hits


def tracked_files() -> list[str]:
    return [p for p in run(["git", "ls-files"]).splitlines() if p and not is_skipped(p)]


def staged_files() -> list[str]:
    return [p for p in run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]).splitlines() if p and not is_skipped(p)]


def scan_working(files: list[str]) -> list[tuple[str, int, str, str]]:
    hits = []
    for f in files:
        fp = os.path.join(ROOT, f)
        if not os.path.exists(fp) or os.path.isdir(fp):
            continue
        try:
            text = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        hits += scan_text(f, text, deny, allow)
    return hits


def scan_history() -> list[tuple[str, int, str, str]]:
    """전체 커밋의 added 라인만 검사."""
    hits = []
    log = subprocess.run(
        ["git", "log", "-p", "--all", "--no-color", "--unified=0", "--format=__COMMIT__%h"],
        cwd=ROOT, capture_output=True, text=True, errors="replace").stdout
    commit = "?"
    path = "?"
    lineno = 0
    for line in log.splitlines():
        if line.startswith("__COMMIT__"):
            commit = line[len("__COMMIT__"):]
            continue
        if line.startswith("+++ b/"):
            path = line[6:]
            continue
        if line.startswith("@@ "):
            m = re.search(r"\+(\d+)", line)
            lineno = int(m.group(1)) if m else 0
            continue
        if line.startswith("+") and not line.startswith("+++"):
            if is_skipped(path):
                lineno += 1
                continue
            text = line[1:]
            if any(a in text for a in allow):
                lineno += 1
                continue
            for name, rx, desc in PATTERNS:
                m = rx.search(text)
                if not m:
                    continue
                if name == "EMAIL" and EMAIL_ALLOW.search(m.group(0)):
                    continue
                hits.append((f"{path}@{commit}", lineno, name, desc))
            low = text.lower()
            for lit, desc in deny:
                if lit.lower() in low:
                    hits.append((f"{path}@{commit}", lineno, "DENY_LIST", desc))
            lineno += 1
    return hits


def main() -> int:
    global deny, allow
    mode = sys.argv[1] if len(sys.argv) > 1 else "--auto"
    deny, allow = load_deny(), load_allow()
    if mode == "--staged":
        files = staged_files()
        hits = scan_working(files)
    elif mode == "--all":
        hits = scan_working(tracked_files())
    elif mode == "--history":
        hits = scan_history()
    elif mode == "--auto":
        files = staged_files()
        hits = scan_working(files) if files else scan_working(tracked_files())
    else:
        print("usage: check-public-safety.py [--auto|--staged|--all|--history]")
        return 2

    if not hits:
        print(f"[public-safety] OK — 위반 0건 (mode={mode})")
        if not os.path.exists(DENY_FILE):
            print("[public-safety] 참고: .public-safety-deny.txt 가 없어 이름·핸들·예약코드 같은 로컬 값 목록은 검사하지 않았습니다(README/docs/ops/repo-safety.md 참고).")
        return 0

    seen = set()
    print(f"[public-safety] 차단: {len(hits)}건 발견 — 커밋/푸시를 멈춥니다. 값은 출력하지 않습니다.")
    for path, lineno, kind, desc in hits:
        key = (path, lineno, kind)
        if key in seen:
            continue
        seen.add(key)
        print(f"  - {path}:{lineno}  [{kind}] {desc}")
    print("[public-safety] 고치려면: 값을 지우거나 플레이스홀더로 바꾼 뒤 다시 시도하세요. 정말 공개해도 되는 문자열이면 scripts/public-safety-allowlist.txt 에 근거와 함께 추가하세요.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
