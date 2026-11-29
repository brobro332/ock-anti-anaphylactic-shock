@echo off
chcp 65001 > nul
title 아나필락시스 센티넬 로컬 대시보드

echo =======================================================
echo 🛡️ 아나필락시스 센티넬 대시보드를 실행합니다...
echo 🌐 주소: http://localhost:3003
echo =======================================================

start http://localhost:3003
python run_dashboard.py 3003

pause
