#!/usr/bin/env bash
set -euo pipefail

# Anaphylaxis Sentinel Ubuntu Deploy Script
# Usage: ./deploy.sh [port]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${1:-3003}"
LOG_FILE="$SCRIPT_DIR/sentinel.log"

echo "========================================="
echo "[Sentinel Deploy] 시작 (포트: ${PORT})"
echo "========================================="

# 1. 최신 코드 반영
echo "[1/4] git pull origin main..."
git pull origin main

# 2. .env 점검
if [ ! -f ".env" ]; then
  echo "[경고] .env 파일이 없습니다. .env.example을 참고하여 .env를 생성해 주세요."
  echo "       최초 관리자 계정을 만들려면 .env에 INIT_ADMIN_USERNAME / INIT_ADMIN_PASSWORD를 설정하거나"
  echo "       ./scripts/reset_admin_pw.sh 를 실행하세요."
fi

# 3. 기존 프로세스 종료
echo "[2/4] 기존 run_dashboard.py 프로세스 확인 및 종료..."
if pgrep -f "run_dashboard.py" > /dev/null 2>&1; then
  pkill -f "run_dashboard.py" || true
  sleep 1
fi

# 4. 백그라운드 실행
echo "[3/4] 대시보드 서버 시작 (nohup python3 run_dashboard.py ${PORT})..."
nohup python3 run_dashboard.py "${PORT}" > "${LOG_FILE}" 2>&1 &
NEW_PID=$!
sleep 1

# 5. 헬스 체크
echo "[4/4] 서버 기동 확인 (PID: ${NEW_PID})..."
if kill -0 "${NEW_PID}" 2>/dev/null; then
  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${PORT}/" || echo "000")
  echo "[완료] 서버 정상 기동됨 (PID: ${NEW_PID}, HTTP: ${HTTP_CODE})"
  echo "로그 확인: tail -f ${LOG_FILE}"
else
  echo "[실패] 서버 프로세스가 종료되었습니다. 로그를 확인하세요:"
  tail -n 30 "${LOG_FILE}" || true
  exit 1
fi
