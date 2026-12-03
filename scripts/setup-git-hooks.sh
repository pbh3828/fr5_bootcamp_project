#!/usr/bin/env bash
# 클론 후 1번만 실행: 버전 관리되는 .githooks/ 를 Git 훅 경로로 등록한다.

set -euo pipefail

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

chmod +x .githooks/*
git config core.hooksPath .githooks

echo "✔ Git 훅 활성화 완료 (core.hooksPath=.githooks)"
echo "확인: git config core.hooksPath"
