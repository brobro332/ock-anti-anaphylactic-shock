"""
Lightweight Web Server for Anaphylaxis Sentinel
Zero external dependencies! (Standard library only)
Endpoints:
- GET  /                           -> Dashboard HTML
- GET  /api/episodes               -> List all episodes
- GET  /api/report                 -> Doctor's summary report for episode
- POST /api/rehydrate              -> Re-sync hist directory into DB
- GET  /api/status                 -> Latest condition tracker status
- POST /api/status                 -> Save condition tracker status
- GET  /api/timer/active           -> Get active timer (survives page refresh)
- POST /api/timer/active           -> Save active timer state
- POST /api/timer/reset            -> Reset screen timer (without modifying DB records)
- GET  /api/timer/history          -> Get meal/timer execution history
- POST /api/timer/history          -> Log a meal/timer execution
- POST /api/convert-memo           -> Convert natural language diary memo into hist markdown (Gemini or Fallback)
- POST /api/save-episode           -> Save generated markdown to hist/YYYYMMDD.md and ingest to DB
"""

import http.server
import socketserver
import os
import sys
import json
import urllib.parse
from datetime import datetime
from typing import Dict, Any, List, Optional

# Windows 콘솔 인코딩 대응
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

from src.harness.storage import StorageManager
from src.harness.models import MultiConditionStatus, AnaphylaxisStatus, AsthmaStatus
from src.harness.reporter import MedicalReporter
from src.harness.parser import HistParser
from src.harness.gemini_converter import ClinicalMemoConverter


PORT = int(os.environ.get("PORT", 3003))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", ".."))

# 서버 빠른 재시작 시 포트 바인딩 에러 방지
socketserver.TCPServer.allow_reuse_address = True


class SentinelRequestHandler(http.server.BaseHTTPRequestHandler):
    storage = StorageManager()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self._serve_file(os.path.join(BASE_DIR, "index.html"), "text/html; charset=utf-8")
        elif path == "/api/report":
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_report(ep_id)
        elif path == "/api/episode/raw":
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_episode_raw(ep_id)
        elif path == "/api/episodes":
            self._handle_get_episodes()
        elif path == "/api/status":
            self._handle_get_status()
        elif path == "/api/timer/active":
            self._handle_get_active_timer()
        elif path == "/api/timer/history":
            self._handle_get_timer_history()
        elif path.startswith("/docs/"):
            rel_path = path.lstrip("/")
            full_path = os.path.join(PROJECT_ROOT, rel_path)
            self._serve_file(full_path, "text/plain; charset=utf-8")
        else:
            self.send_error(404, "File Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/status":
            self._handle_post_status()
        elif path == "/api/rehydrate":
            self._handle_post_rehydrate()
        elif path == "/api/timer/active":
            self._handle_post_active_timer()
        elif path == "/api/timer/reset":
            self._handle_post_reset_timer()
        elif path == "/api/timer/history":
            self._handle_post_timer_history()
        elif path == "/api/timer/history/delete":
            self._handle_post_delete_timer_history()
        elif path == "/api/convert-memo":
            self._handle_post_convert_memo()
        elif path == "/api/save-episode":
            self._handle_post_save_episode()
        else:
            self.send_error(404, "Endpoint Not Found")

    def _serve_file(self, filepath: str, content_type: str):
        if os.path.exists(filepath):
            with open(filepath, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_error(404, "File Not Found")

    def _read_json_body(self) -> Dict:
        content_length = int(self.headers.get('Content-Length', 0))
        post_data = self.rfile.read(content_length)
        return json.loads(post_data.decode("utf-8"))

    def _send_json_response(self, data: Any, status: int = 200):
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _handle_get_episodes(self):
        episodes = self.storage.list_all_episodes()
        data = []
        for ep in episodes:
            data.append({
                "id": ep.id,
                "incident_date": ep.incident_date,
                "onset_time": ep.onset_time,
                "suspected_triggers": ep.suspected_triggers,
                "cofactors": ep.cofactors,
                "affected_organ_count": ep.symptoms.affected_organ_count,
                "is_anaphylaxis_suspected": ep.symptoms.is_anaphylaxis_suspected,
                "epinephrine_used": ep.emergency.epinephrine_used,
                "raw_markdown_path": ep.raw_markdown_path
            })
        self._send_json_response(data)

    def _handle_get_report(self, episode_id: str = None):
        episodes = self.storage.list_all_episodes()
        if not episodes:
            resp = "# 아직 등록된 에피소드가 없습니다."
        else:
            target_ep = episodes[0]
            if episode_id:
                found = [e for e in episodes if e.id == episode_id]
                if found:
                    target_ep = found[0]

            profile = self.storage.get_patient_profile()
            resp = MedicalReporter.generate_markdown_report(target_ep, profile)

        content = resp.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _handle_get_episode_raw(self, episode_id: str):
        if not episode_id:
            self._send_json_response({"error": "episode_id is required"}, status=400)
            return

        date_key = episode_id.replace(".md", "")
        filename = f"{date_key}.md"
        filepath = os.path.join(PROJECT_ROOT, "hist", filename)

        if not os.path.exists(filepath):
            episodes = self.storage.list_all_episodes()
            found = [e for e in episodes if e.id == date_key or e.id == episode_id]
            if found and found[0].raw_markdown_path and os.path.exists(found[0].raw_markdown_path):
                filepath = found[0].raw_markdown_path

        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            self._send_json_response({
                "episode_id": date_key,
                "filename": os.path.basename(filepath),
                "markdown": content
            })
        else:
            self._send_json_response({"error": f"File not found: {filename}"}, status=404)

    def _handle_post_rehydrate(self):
        count = self.storage.rehydrate_from_markdown_directory("hist")
        self._send_json_response({"status": "success", "rehydrated_count": count})

    def _handle_get_status(self):
        cond = self.storage.get_latest_condition_status()
        self._send_json_response({
            "recorded_at": cond.recorded_at,
            "anaphylaxis_status": cond.anaphylaxis_status.name,
            "asthma_status": cond.asthma_status.name,
            "cold_flu_active": cond.cold_flu_active,
            "menstruation_active": cond.menstruation_active,
            "fatigue_level": cond.fatigue_level,
            "nsaids_taken": cond.nsaids_taken,
            "notes": cond.notes
        })

    def _handle_post_status(self):
        try:
            req = self._read_json_body()
            status = MultiConditionStatus(
                anaphylaxis_status=AnaphylaxisStatus[req.get("anaphylaxis_status", "NORMAL")],
                asthma_status=AsthmaStatus[req.get("asthma_status", "NORMAL")],
                cold_flu_active=bool(req.get("cold_flu_active", False)),
                menstruation_active=bool(req.get("menstruation_active", False)),
                fatigue_level=int(req.get("fatigue_level", 1)),
                nsaids_taken=bool(req.get("nsaids_taken", False)),
                notes=req.get("notes", ""),
                recorded_at=datetime.now().isoformat()
            )
            self.storage.save_condition_status(status)
            self._send_json_response({"status": "success", "recorded_at": status.recorded_at})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    # ------------------ 타이머 지속성 및 이력 핸들러 ------------------
    def _handle_get_active_timer(self):
        active = self.storage.get_active_timer()
        self._send_json_response(active or {})

    def _handle_post_active_timer(self):
        try:
            req = self._read_json_body()
            meal_time = req.get("meal_time", "20:00")
            safe_hours = float(req.get("safe_hours", 4.0))
            allergen_tags = req.get("allergen_tags", [])
            meal_type = req.get("meal_type", "식사")
            meal_desc = req.get("meal_desc", "")
            self.storage.save_active_timer(meal_time, safe_hours, allergen_tags, meal_type=meal_type, meal_desc=meal_desc, is_active=True)
            self._send_json_response({"status": "success"})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_reset_timer(self):
        self.storage.clear_active_timer()
        self._send_json_response({"status": "reset_success"})

    def _handle_get_timer_history(self):
        history = self.storage.get_timer_history(limit=25)
        self._send_json_response(history)

    def _handle_post_timer_history(self):
        try:
            req = self._read_json_body()
            meal_time = req.get("meal_time", "")
            safe_hours = float(req.get("safe_hours", 4.0))
            allergen_tags = req.get("allergen_tags", [])
            meal_type = req.get("meal_type", "식사")
            meal_desc = req.get("meal_desc", "")
            zone = req.get("zone", "DANGER")
            msg = req.get("message", "")
            self.storage.log_timer_history(meal_time, safe_hours, allergen_tags, meal_type=meal_type, meal_desc=meal_desc, zone_recorded=zone, message=msg)
            self._send_json_response({"status": "logged"})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_delete_timer_history(self):
        try:
            req = self._read_json_body()
            history_id = int(req.get("id", 0))
            success = self.storage.delete_timer_history(history_id)
            self._send_json_response({"status": "deleted" if success else "not_found"})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    # ------------------ 자연어 메모 AI 변환 및 저장 핸들러 ------------------
    def _handle_post_convert_memo(self):
        try:
            req = self._read_json_body()
            memo_text = req.get("memo_text", "")
            incident_date = req.get("incident_date", "")
            gemini_key = req.get("gemini_api_key", None)

            res = ClinicalMemoConverter.convert(memo_text, incident_date, api_key=gemini_key)
            self._send_json_response(res)
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=500)

    def _handle_post_save_episode(self):
        try:
            req = self._read_json_body()
            markdown_content = req.get("markdown", "")
            date_key = req.get("date_key", "")  # e.g., "20261129"

            if not date_key or len(date_key) != 8:
                date_key = datetime.now().strftime("%Y%m%d")

            target_filename = f"{date_key}.md"
            target_path = os.path.join(PROJECT_ROOT, "hist", target_filename)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)

            with open(target_path, "w", encoding="utf-8") as f:
                f.write(markdown_content)

            # 파싱 및 DB 즉시 적재
            profile, episode = HistParser.parse_content(markdown_content, filepath=target_path)
            self.storage.save_patient_profile(profile)
            self.storage.save_episode(episode)

            self._send_json_response({
                "status": "success",
                "saved_file": f"hist/{target_filename}",
                "episode_id": episode.id
            })
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=500)


def run_server(port: int = PORT):
    handler = SentinelRequestHandler
    with socketserver.TCPServer(("", port), handler) as httpd:
        print(f"=======================================================")
        print(f"🛡️ Anaphylaxis Sentinel Local Dashboard Running")
        print(f"🌐 URL: http://localhost:{port}")
        print(f"Press Ctrl+C to stop.")
        print(f"=======================================================")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server.")


if __name__ == "__main__":
    run_server()
