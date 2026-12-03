"""
Lightweight Web Server for Anaphylaxis Sentinel
Zero external dependencies! (Standard library only)
Endpoints:
- GET  /                                  -> Dashboard HTML
- GET  /api/episodes                      -> List all episodes
- GET  /api/episode/raw                   -> Raw markdown for an episode
- GET  /api/report                        -> Doctor's per-episode clinical summary report
- GET  /api/report/summary                -> Doctor's longitudinal trend summary report (all episodes + tracker + meals)
- POST /api/rehydrate                     -> Re-sync hist directory into DB
- GET  /api/status                        -> Latest condition tracker status
- GET  /api/status/history                -> Condition tracker history logs
- POST /api/status                        -> Save condition tracker status
- POST /api/status/delete                 -> Delete a condition tracker log entry
- GET  /api/timer/active                  -> Get active timer (survives page refresh)
- POST /api/timer/active                  -> Save/update active timer state
- POST /api/timer/reset                   -> Reset screen timer (without modifying DB records)
- GET  /api/timer/history                 -> Get meal/timer execution history
- POST /api/timer/history                 -> Log a meal/timer execution
- POST /api/timer/history/update          -> Update meal/timer fields on existing history record
- POST /api/timer/history/delete          -> Delete a timer history record
- GET  /api/meals/analytics               -> Meal & allergen exposure analytics
- POST /api/convert-memo                  -> Convert natural language diary memo into hist markdown
- POST /api/convert-template              -> Convert lightweight structured template form into hist markdown
- POST /api/save-episode                  -> Save generated markdown to hist/YYYYMMDD.md and ingest to DB
- GET  /api/system/verify                 -> Run DB integrity, hist sync, and WAO clinical validation
- GET  /api/system/backups                -> List backup snapshot files
- POST /api/system/backup                 -> Create a new SQLite snapshot
- GET  /api/system/backup/export          -> Export full checksum-verified JSON backup
- GET  /api/system/backup/download        -> Download SQLite snapshot or live DB
- POST /api/system/backup/verify-json     -> Verify uploaded JSON backup checksum and schema
- POST /api/system/backup/restore-json    -> Restore data from verified JSON backup
- POST /api/system/backup/restore-snapshot -> Restore SQLite DB from snapshot file
"""

import http.server
import socketserver
import os
import sys
import json
import urllib.parse
from datetime import datetime
from typing import Dict, Any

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
HIST_DIR = os.path.join(PROJECT_ROOT, "hist")

# 서버 빠른 재시작 시 포트 바인딩 에러 방지
socketserver.TCPServer.allow_reuse_address = True


class SentinelRequestHandler(http.server.BaseHTTPRequestHandler):
    storage = StorageManager(
        db_path=os.path.join(PROJECT_ROOT, "data", "sentinel.db"),
        backup_dir=os.path.join(PROJECT_ROOT, "backups")
    )

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            self._serve_file(os.path.join(BASE_DIR, "index.html"), "text/html; charset=utf-8")
        elif path == "/api/report":
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_report(ep_id)
        elif path == "/api/report/summary":
            self._handle_get_summary_report()
        elif path == "/api/episode/raw":
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_episode_raw(ep_id)
        elif path == "/api/episodes":
            self._handle_get_episodes()
        elif path == "/api/status":
            self._handle_get_status()
        elif path == "/api/status/history":
            limit = int(query.get("limit", [50])[0])
            self._handle_get_status_history(limit)
        elif path == "/api/timer/active":
            self._handle_get_active_timer()
        elif path == "/api/timer/history":
            limit = int(query.get("limit", [100])[0])
            self._handle_get_timer_history(limit)
        elif path == "/api/meals/analytics":
            self._handle_get_meal_analytics()
        elif path == "/api/system/verify":
            self._handle_get_system_verify()
        elif path == "/api/system/backups":
            self._handle_get_system_backups()
        elif path == "/api/system/backup/export":
            self._handle_get_export_backup_json()
        elif path == "/api/system/backup/download":
            fname = query.get("file", [None])[0]
            self._handle_get_download_backup(fname)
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
        elif path == "/api/status/delete":
            self._handle_post_delete_status()
        elif path == "/api/rehydrate":
            self._handle_post_rehydrate()
        elif path == "/api/timer/active":
            self._handle_post_active_timer()
        elif path == "/api/timer/reset":
            self._handle_post_reset_timer()
        elif path == "/api/timer/history":
            self._handle_post_timer_history()
        elif path == "/api/timer/history/update":
            self._handle_post_update_timer_history()
        elif path == "/api/timer/history/delete":
            self._handle_post_delete_timer_history()
        elif path == "/api/convert-memo":
            self._handle_post_convert_memo()
        elif path == "/api/convert-template":
            self._handle_post_convert_template()
        elif path == "/api/save-episode":
            self._handle_post_save_episode()
        elif path == "/api/system/backup":
            self._handle_post_create_backup()
        elif path == "/api/system/backup/verify-json":
            self._handle_post_verify_backup_json()
        elif path == "/api/system/backup/restore-json":
            self._handle_post_restore_backup_json()
        elif path == "/api/system/backup/restore-snapshot":
            self._handle_post_restore_snapshot()
        else:
            self.send_error(404, "Endpoint Not Found")

    def _serve_file(self, filepath: str, content_type: str, download_name: str = None):
        if os.path.exists(filepath):
            with open(filepath, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_error(404, "File Not Found")

    def _read_json_body(self) -> Dict:
        content_length = int(self.headers.get('Content-Length', 0))
        post_data = self.rfile.read(content_length)
        return json.loads(post_data.decode("utf-8-sig"))

    def _send_json_response(self, data: Any, status: int = 200):
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_text_response(self, text: str, status: int = 200):
        content = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    # ------------------ 에피소드 및 리포트 핸들러 ------------------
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

        self._send_text_response(resp)

    def _handle_get_summary_report(self):
        episodes = self.storage.list_all_episodes()
        profile = self.storage.get_patient_profile()
        condition_logs = self.storage.get_condition_status_history(limit=100)
        meal_analytics = self.storage.get_meal_analytics(episodes=episodes)
        resp = MedicalReporter.generate_longitudinal_report(
            episodes=episodes,
            profile=profile,
            condition_logs=condition_logs,
            meal_analytics=meal_analytics
        )
        self._send_text_response(resp)

    def _handle_get_episode_raw(self, episode_id: str):
        if not episode_id:
            self._send_json_response({"error": "episode_id is required"}, status=400)
            return

        date_key = os.path.basename(episode_id.replace(".md", ""))
        filename = f"{date_key}.md"
        filepath = os.path.join(HIST_DIR, filename)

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
        count = self.storage.rehydrate_from_markdown_directory(HIST_DIR)
        self._send_json_response({"status": "success", "rehydrated_count": count})

    # ------------------ 컨디션 트래커 핸들러 ------------------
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

    def _handle_get_status_history(self, limit: int = 50):
        logs = self.storage.get_condition_status_history(limit=min(limit, 200))
        self._send_json_response(logs)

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
                notes=str(req.get("notes", "")).strip(),
                recorded_at=datetime.now().isoformat()
            )
            self.storage.save_condition_status(status)
            self._send_json_response({"status": "success", "recorded_at": status.recorded_at})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_delete_status(self):
        try:
            req = self._read_json_body()
            log_id = int(req.get("id", 0))
            success = self.storage.delete_condition_status(log_id)
            self._send_json_response({"status": "deleted" if success else "not_found"})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    # ------------------ 타이머 지속성 및 식단 이력 핸들러 ------------------
    def _handle_get_active_timer(self):
        active = self.storage.get_active_timer()
        self._send_json_response(active or {})

    def _handle_post_active_timer(self):
        try:
            req = self._read_json_body()
            meal_time = req.get("meal_time", "20:00")
            safe_hours = float(req.get("safe_hours", 4.0))
            allergen_tags = req.get("allergen_tags", [])
            cofactor_tags = req.get("cofactor_tags", None)
            meal_type = req.get("meal_type", "식사")
            meal_desc = req.get("meal_desc", "")
            sync_history = bool(req.get("sync_history", False))

            self.storage.save_active_timer(
                meal_time, safe_hours, allergen_tags,
                meal_type=meal_type, meal_desc=meal_desc, is_active=True,
                cofactor_tags=cofactor_tags
            )
            if sync_history:
                active = self.storage.get_active_timer()
                if active and active.get("current_history_id"):
                    self.storage.update_timer_history(
                        active["current_history_id"],
                        meal_type=meal_type,
                        meal_desc=meal_desc,
                        meal_time=meal_time,
                        safe_hours=safe_hours,
                        allergen_tags=allergen_tags,
                        cofactor_tags=cofactor_tags
                    )
            self._send_json_response({"status": "success"})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_reset_timer(self):
        self.storage.clear_active_timer()
        self._send_json_response({"status": "reset_success"})

    def _handle_get_timer_history(self, limit: int = 100):
        history = self.storage.get_timer_history(limit=min(limit, 500))
        self._send_json_response(history)

    def _handle_post_timer_history(self):
        try:
            req = self._read_json_body()
            meal_time = req.get("meal_time", "")
            safe_hours = float(req.get("safe_hours", 4.0))
            allergen_tags = req.get("allergen_tags", [])
            cofactor_tags = req.get("cofactor_tags", None)
            meal_type = req.get("meal_type", "식사")
            meal_desc = req.get("meal_desc", "")
            zone = req.get("zone", "DANGER")
            msg = req.get("message", "")
            new_id = self.storage.log_timer_history(
                meal_time, safe_hours, allergen_tags,
                meal_type=meal_type, meal_desc=meal_desc,
                zone_recorded=zone, message=msg,
                cofactor_tags=cofactor_tags
            )
            self._send_json_response({"status": "logged", "id": new_id})
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_update_timer_history(self):
        try:
            req = self._read_json_body()
            history_id = int(req.get("id", 0))
            success = self.storage.update_timer_history(
                history_id=history_id,
                meal_type=req.get("meal_type"),
                meal_desc=req.get("meal_desc"),
                meal_time=req.get("meal_time"),
                safe_hours=req.get("safe_hours"),
                allergen_tags=req.get("allergen_tags"),
                cofactor_tags=req.get("cofactor_tags")
            )
            if success:
                self._send_json_response({"status": "updated", "id": history_id})
            else:
                self._send_json_response({"status": "not_found"}, status=404)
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

    def _handle_get_meal_analytics(self):
        analytics = self.storage.get_meal_analytics()
        self._send_json_response(analytics)

    # ------------------ 자연어 메모 / 간편 템플릿 변환 및 저장 핸들러 ------------------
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

    def _handle_post_convert_template(self):
        try:
            req = self._read_json_body()
            template_data = req.get("template", req)
            use_ai = bool(req.get("use_ai", False))
            gemini_key = req.get("gemini_api_key", None)

            res = ClinicalMemoConverter.convert_from_template(
                template_data, use_ai=use_ai, api_key=gemini_key
            )
            self._send_json_response(res)
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=500)

    def _handle_post_save_episode(self):
        try:
            req = self._read_json_body()
            markdown_content = req.get("markdown", "")
            date_key = req.get("date_key", "")  # e.g., "20261129"

            if not date_key or len(date_key) != 8 or not date_key.isdigit():
                date_key = datetime.now().strftime("%Y%m%d")

            target_filename = f"{date_key}.md"
            target_path = os.path.join(HIST_DIR, target_filename)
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

    # ------------------ 시스템 백업 및 무결성 검증 핸들러 ------------------
    def _handle_get_system_verify(self):
        result = self.storage.verify_integrity(HIST_DIR)
        self._send_json_response(result)

    def _handle_get_system_backups(self):
        backups = self.storage.list_backups()
        self._send_json_response({"backups": backups})

    def _handle_post_create_backup(self):
        try:
            snap_path = self.storage.create_snapshot()
            self._send_json_response({
                "status": "created",
                "filename": os.path.basename(snap_path),
                "size_bytes": os.path.getsize(snap_path) if os.path.exists(snap_path) else 0
            })
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=500)

    def _handle_get_export_backup_json(self):
        try:
            bundle = self.storage.export_full_backup_json(HIST_DIR)
            content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            fname = f"sentinel_backup_{ts}.json"
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=500)

    def _handle_get_download_backup(self, filename: str = None):
        if not filename or filename == "live":
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._serve_file(self.storage.db_path, "application/octet-stream", download_name=f"sentinel_live_{ts}.db")
            return
        safe_name = os.path.basename(filename)
        fpath = os.path.join(self.storage.backup_dir, safe_name)
        self._serve_file(fpath, "application/octet-stream", download_name=safe_name)

    def _handle_post_verify_backup_json(self):
        try:
            req = self._read_json_body()
            result = self.storage.verify_backup_json(req)
            self._send_json_response(result)
        except Exception as e:
            self._send_json_response({"is_valid": False, "errors": [str(e)]}, status=400)

    def _handle_post_restore_backup_json(self):
        try:
            req = self._read_json_body()
            result = self.storage.restore_from_backup_json(req, HIST_DIR)
            status = 200 if result.get("status") == "restored" else 400
            self._send_json_response(result, status=status)
        except Exception as e:
            self._send_json_response({"status": "failed", "error": str(e)}, status=400)

    def _handle_post_restore_snapshot(self):
        try:
            req = self._read_json_body()
            filename = req.get("filename", "")
            result = self.storage.restore_from_snapshot_file(filename)
            status = 200 if result.get("status") == "restored" else 400
            self._send_json_response(result, status=status)
        except Exception as e:
            self._send_json_response({"status": "failed", "error": str(e)}, status=400)


def run_server(port: int = PORT):
    handler = SentinelRequestHandler
    with socketserver.TCPServer(("", port), handler) as httpd:
        print("=======================================================")
        print("[Anaphylaxis Sentinel] Local Dashboard Running")
        print(f"URL: http://localhost:{port}")
        print("Press Ctrl+C to stop.")
        print("=======================================================")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down server.")


if __name__ == "__main__":
    run_server()
