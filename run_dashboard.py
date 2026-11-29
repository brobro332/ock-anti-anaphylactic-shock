"""
Run Anaphylaxis Sentinel Dashboard
Execute: python run_dashboard.py [port]
Example: python run_dashboard.py 3003
"""

import sys
import os

# .env 파일 로드
from src.harness.gemini_converter import load_env_file
load_env_file()

from src.web.server import run_server

if __name__ == "__main__":
    # 포트 우선순위: CLI 인자 > 환경변수(PORT) > 기본값(3003)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", 3003))
    run_server(port)
