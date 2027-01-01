#!/usr/bin/env bash
# tanbungpod: 이 저장소에서 pre-commit / pre-push 훅을 쓰게 설정한다.
#   bash scripts/install-git-hooks.sh
# 되돌리기: git config --unset core.hooksPath
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
chmod +x .githooks/pre-commit .githooks/pre-push scripts/check-public-safety.py 2>/dev/null || true
git config core.hooksPath .githooks
echo "[ok] core.hooksPath = .githooks (pre-commit, pre-push 활성)"
echo "     로컬 전용 비밀값 목록: $ROOT/.public-safety-deny.txt  (없으면 scripts/public-safety-deny.example.txt 참고)"
