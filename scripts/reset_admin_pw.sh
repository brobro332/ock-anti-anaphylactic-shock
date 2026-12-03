#!/usr/bin/env bash
set -euo pipefail

# Interactive Admin / User Password Reset Script
# (입력한 비밀번호는 화면 및 bash 히스토리에 남지 않습니다.)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

echo "========================================="
echo "[Sentinel] 관리자/계정 비밀번호 재설정 도구"
echo "========================================="
read -rp "대상 아이디 입력 (기본값: brobro332): " TARGET_USER
TARGET_USER="${TARGET_USER:-brobro332}"

python3 -m src.harness.harness_cli reset-password --username "${TARGET_USER}" --create-admin
