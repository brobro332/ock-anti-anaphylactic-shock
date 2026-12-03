"""
Lightweight Web Server for Anaphylaxis Sentinel
Zero external dependencies! (Standard library only)
Includes:
- Session-based Authentication (HttpOnly SameSite=Lax cookie, 7-day rolling / 30-day max)
- Server-side RBAC enforcement (patient / caregiver / admin)
- CSRF protection (X-Requested-With / Origin check on POST)
- Static asset serving (/static/*) with path traversal protection
- Admin User Approval, Password Reset, and Active Session Revocation APIs
"""

import http.server
import http.cookies
import socketserver
import os
import sys
import json
import mimetypes
import urllib.parse
from datetime import datetime
from typing import Dict, Any, Optional, List

# Windows 콘솔 인코딩 대응
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

from src.harness.gemini_converter import load_env_file, ClinicalMemoConverter
load_env_file()

from src.harness.storage import StorageManager
from src.harness.auth import AuthManager, SESSION_COOKIE_NAME, can_access_mode
from src.harness.models import MultiConditionStatus, AnaphylaxisStatus, AsthmaStatus
from src.harness.reporter import MedicalReporter
from src.harness.parser import HistParser


PORT = int(os.environ.get("PORT", 3003))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", ".."))
HIST_DIR = os.path.join(PROJECT_ROOT, "hist")
DB_PATH = os.path.join(PROJECT_ROOT, "data", "sentinel.db")
BACKUP_DIR = os.path.join(PROJECT_ROOT, "backups")

# 서버 빠른 재시작 시 포트 바인딩 에러 방지
socketserver.TCPServer.allow_reuse_address = True

# MIME 타입 보강
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


class SentinelRequestHandler(http.server.BaseHTTPRequestHandler):
    storage = StorageManager(db_path=DB_PATH, backup_dir=BACKUP_DIR)
    auth = AuthManager(db_path=DB_PATH)
    auth.seed_initial_admin_from_env()

    def _get_client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "").strip()
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def _get_session_token_from_cookie(self) -> Optional[str]:
        cookie_hdr = self.headers.get("Cookie", "")
        if not cookie_hdr:
            return None
        c = http.cookies.SimpleCookie()
        try:
            c.load(cookie_hdr)
        except Exception:
            return None
        if SESSION_COOKIE_NAME in c:
            return c[SESSION_COOKIE_NAME].value
        return None

    def _build_session_cookie_header(self, token: str, max_age: int) -> str:
        parts = [
            f"{SESSION_COOKIE_NAME}={token}",
            "Path=/",
            f"Max-Age={max_age}",
            "HttpOnly",
            "SameSite=Lax",
        ]
        # 리버스 프록시(HTTPS) 환경일 때 Secure 플래그 자동 부여
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            parts.append("Secure")
        return "; ".join(parts)

    def _build_clear_cookie_header(self) -> str:
        return f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"

    def _check_csrf(self) -> bool:
        """Basic CSRF protection for state-changing POST endpoints."""
        if self.headers.get("X-Requested-With") == "SentinelApp":
            return True
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if origin and host:
            parsed = urllib.parse.urlparse(origin)
            if parsed.netloc == host:
                return True
        # Non-browser automated API clients (e.g. unittest/curl without Origin) with JSON content type
        if not origin and "application/json" in self.headers.get("Content-Type", ""):
            return True
        return False

    def _authenticate(self, required_mode: Optional[str] = None, require_admin: bool = False) -> Optional[Dict[str, Any]]:
        """
        Validates session cookie and checks RBAC.
        Returns session user dict on success; otherwise writes 401/403 JSON response and returns None.
        """
        raw_token = self._get_session_token_from_cookie()
        session_user = self.auth.validate_session(raw_token) if raw_token else None
        if not session_user:
            self._send_json_response(
                {"error": "로그인이 필요합니다.", "code": "UNAUTHORIZED"},
                status=401,
                extra_headers={"Set-Cookie": self._build_clear_cookie_header()} if raw_token else None
            )
            return None

        if require_admin and session_user["role"] != "admin":
            self._send_json_response(
                {"error": "관리자(개발자) 권한이 필요합니다.", "code": "FORBIDDEN"},
                status=403
            )
            return None

        if required_mode and not can_access_mode(session_user["role"], required_mode):
            self._send_json_response(
                {"error": "해당 메뉴/기능에 대한 접근 권한이 없습니다.", "code": "FORBIDDEN"},
                status=403
            )
            return None

        # 롤링 쿠키 자동 갱신 헤더 보관
        self._pending_cookie_header = self._build_session_cookie_header(
            raw_token, session_user["cookie_max_age"]
        )
        return session_user

    def _apply_common_headers(self, is_api: bool = False, extra_headers: Optional[Dict[str, str]] = None):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        if is_api:
            self.send_header("Cache-Control", "no-store")
        pending_cookie = getattr(self, "_pending_cookie_header", None)
        if pending_cookie and (not extra_headers or "Set-Cookie" not in extra_headers):
            self.send_header("Set-Cookie", pending_cookie)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)

    def do_HEAD(self):
        self._pending_cookie_header = None
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self._apply_common_headers()
        self.end_headers()

    def do_GET(self):
        self._pending_cookie_header = None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # 1. 공개 정적 리소스
        if path == "/" or path == "/index.html":
            self._serve_file(os.path.join(BASE_DIR, "index.html"), "text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            full_path = os.path.realpath(os.path.join(STATIC_DIR, rel))
            if not full_path.startswith(STATIC_DIR + os.sep) and full_path != STATIC_DIR:
                self.send_error(403, "Forbidden")
                return
            ctype, _ = mimetypes.guess_type(full_path)
            if ctype and (ctype.startswith("text/") or ctype == "application/javascript"):
                ctype = f"{ctype}; charset=utf-8"
            self._serve_file(full_path, ctype or "application/octet-stream")
            return

        # 2. 인증 상태 조회 및 아이디 중복 체크
        if path == "/api/auth/me":
            self._handle_get_auth_me()
            return
        if path == "/api/auth/check-username":
            username = query.get("username", [""])[0]
            self._handle_get_check_username(username)
            return

        # 3. 보호자/환자/어드민 공용 (caregiver mode)
        if path == "/api/report":
            if not self._authenticate(required_mode="caregiver"): return
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_report(ep_id)
        elif path == "/api/report/summary":
            if not self._authenticate(required_mode="caregiver"): return
            self._handle_get_summary_report()
        elif path == "/api/episode/raw":
            if not self._authenticate(required_mode="caregiver"): return
            ep_id = query.get("episode_id", [None])[0]
            self._handle_get_episode_raw(ep_id)
        elif path == "/api/episodes":
            if not self._authenticate(required_mode="caregiver"): return
            self._handle_get_episodes()

        # 4. 환자/어드민 전용 (patient mode)
        elif path == "/api/status":
            if not self._authenticate(required_mode="patient"): return
            self._handle_get_status()
        elif path == "/api/status/history":
            if not self._authenticate(required_mode="patient"): return
            limit = int(query.get("limit", [50])[0])
            self._handle_get_status_history(limit)
        elif path == "/api/timer/active":
            if not self._authenticate(required_mode="patient"): return
            self._handle_get_active_timer()
        elif path == "/api/timer/history":
            if not self._authenticate(required_mode="patient"): return
            limit = int(query.get("limit", [100])[0])
            self._handle_get_timer_history(limit)
        elif path == "/api/meals/analytics":
            if not self._authenticate(required_mode="patient"): return
            self._handle_get_meal_analytics()

        # 5. 개발자/어드민 전용 (developer mode / admin only)
        elif path == "/api/system/verify":
            if not self._authenticate(require_admin=True): return
            self._handle_get_system_verify()
        elif path == "/api/system/backups":
            if not self._authenticate(require_admin=True): return
            self._handle_get_system_backups()
        elif path == "/api/system/backup/export":
            if not self._authenticate(require_admin=True): return
            self._handle_get_export_backup_json()
        elif path == "/api/system/backup/download":
            if not self._authenticate(require_admin=True): return
            fname = query.get("file", [None])[0]
            self._handle_get_download_backup(fname)
        elif path == "/api/admin/users":
            if not self._authenticate(require_admin=True): return
            self._send_json_response({"users": self.auth.list_users()})
        elif path == "/api/admin/sessions":
            user = self._authenticate(require_admin=True)
            if not user: return
            self._send_json_response({"sessions": self.auth.list_active_sessions(current_session_id=user["session_id"])})
        else:
            self.send_error(404, "File Not Found")

    def do_POST(self):
        self._pending_cookie_header = None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if not self._check_csrf():
            self._send_json_response({"error": "잘못된 요청 출처(CSRF 검증 실패)입니다."}, status=403)
            return

        # 1. 공개 인증 API
        if path == "/api/auth/login":
            self._handle_post_login()
            return
        elif path == "/api/auth/register":
            self._handle_post_register()
            return
        elif path == "/api/auth/logout":
            self._handle_post_logout()
            return
        elif path == "/api/auth/change-password":
            user = self._authenticate()
            if not user: return
            self._handle_post_change_password(user)
            return
        elif path == "/api/auth/update-profile":
            user = self._authenticate()
            if not user: return
            self._handle_post_update_profile(user)
            return

        # 2. 환자/어드민 전용 (patient mode)
        if path == "/api/status":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_status()
        elif path == "/api/status/delete":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_delete_status()
        elif path == "/api/timer/active":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_active_timer()
        elif path == "/api/timer/reset":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_reset_timer()
        elif path == "/api/timer/history":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_timer_history()
        elif path == "/api/timer/history/update":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_update_timer_history()
        elif path == "/api/timer/history/delete":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_delete_timer_history()
        elif path == "/api/convert-memo":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_convert_memo()
        elif path == "/api/convert-template":
            if not self._authenticate(required_mode="patient"): return
            self._handle_post_convert_template()

        # 3. 보호자/환자/어드민 (caregiver mode)
        elif path == "/api/rehydrate":
            if not self._authenticate(required_mode="caregiver"): return
            self._handle_post_rehydrate()
        elif path == "/api/save-episode":
            if not self._authenticate(required_mode="caregiver"): return
            self._handle_post_save_episode()

        # 4. 개발자/어드민 전용 (admin only)
        elif path == "/api/system/backup":
            if not self._authenticate(require_admin=True): return
            self._handle_post_create_backup()
        elif path == "/api/system/backup/verify-json":
            if not self._authenticate(require_admin=True): return
            self._handle_post_verify_backup_json()
        elif path == "/api/system/backup/restore-json":
            if not self._authenticate(require_admin=True): return
            self._handle_post_restore_backup_json()
        elif path == "/api/system/backup/restore-snapshot":
            if not self._authenticate(require_admin=True): return
            self._handle_post_restore_snapshot()
        elif path == "/api/admin/users/approve":
            if not self._authenticate(require_admin=True): return
            self._handle_post_admin_approve_user()
        elif path == "/api/admin/users/reject":
            if not self._authenticate(require_admin=True): return
            self._handle_post_admin_reject_user()
        elif path == "/api/admin/users/role":
            if not self._authenticate(require_admin=True): return
            self._handle_post_admin_update_role()
        elif path == "/api/admin/users/status":
            user = self._authenticate(require_admin=True)
            if not user: return
            self._handle_post_admin_update_status(user)
        elif path == "/api/admin/users/reset-password":
            if not self._authenticate(require_admin=True): return
            self._handle_post_admin_reset_password()
        elif path == "/api/admin/sessions/revoke":
            if not self._authenticate(require_admin=True): return
            self._handle_post_admin_revoke_session()
        elif path == "/api/admin/sessions/revoke-user":
            user = self._authenticate(require_admin=True)
            if not user: return
            self._handle_post_admin_revoke_user_sessions(user)
        else:
            self.send_error(404, "Endpoint Not Found")

    def _serve_file(self, filepath: str, content_type: str, download_name: str = None):
        if os.path.exists(filepath) and os.path.isfile(filepath):
            with open(filepath, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self._apply_common_headers()
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_error(404, "File Not Found")

    def _read_json_body(self) -> Dict:
        content_length = int(self.headers.get('Content-Length', 0))
        if content_length == 0:
            return {}
        post_data = self.rfile.read(content_length)
        return json.loads(post_data.decode("utf-8-sig"))

    def _send_json_response(self, data: Any, status: int = 200, extra_headers: Optional[Dict[str, str]] = None):
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self._apply_common_headers(is_api=True, extra_headers=extra_headers)
        self.end_headers()
        self.wfile.write(content)

    def _send_text_response(self, text: str, status: int = 200):
        content = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self._apply_common_headers(is_api=True)
        self.end_headers()
        self.wfile.write(content)

    # ------------------ 인증 핸들러 ------------------
    def _handle_get_auth_me(self):
        raw_token = self._get_session_token_from_cookie()
        session_user = self.auth.validate_session(raw_token) if raw_token else None
        if not session_user:
            self._send_json_response(
                {"authenticated": False},
                extra_headers={"Set-Cookie": self._build_clear_cookie_header()} if raw_token else None
            )
            return
        cookie_hdr = self._build_session_cookie_header(raw_token, session_user["cookie_max_age"])
        self._send_json_response(
            {
                "authenticated": True,
                "user": {
                    "id": session_user["id"],
                    "username": session_user["username"],
                    "display_name": session_user["display_name"],
                    "role": session_user["role"],
                    "allowed_modes": session_user["allowed_modes"],
                    "expires_at": session_user["expires_at"],
                    "absolute_expires_at": session_user["absolute_expires_at"]
                }
            },
            extra_headers={"Set-Cookie": cookie_hdr}
        )

    def _handle_post_login(self):
        try:
            req = self._read_json_body()
            username = req.get("username", "")
            password = req.get("password", "")
            prev_token = self._get_session_token_from_cookie()
            user_dict, raw_token, err, status = self.auth.authenticate_and_create_session(
                username=username,
                password=password,
                ip_address=self._get_client_ip(),
                user_agent=self.headers.get("User-Agent", "")
            )
            if err:
                self._send_json_response({"error": err}, status=status)
                return

            # 같은 브라우저에 남아 있던 이전 세션 쿠키가 있으면 즉시 폐기 (유령 세션 방지)
            if prev_token:
                self.auth.logout_session(prev_token)

            cookie_hdr = self._build_session_cookie_header(raw_token, 7 * 24 * 3600)
            self._send_json_response(
                {"status": "ok", "user": user_dict},
                status=200,
                extra_headers={"Set-Cookie": cookie_hdr}
            )
        except Exception as e:
            self._send_json_response({"error": str(e)}, status=400)

    def _handle_post_register(self):
        try:
            req = self._read_json_body()
            res = self.auth.register_user(
                username=req.get("username", ""),
                password=req.get("password", ""),
                display_name=req.get("display_name", "")
            )
            status = 201 if res.get("ok") else 400
            self._send_json_response(res, status=status)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_logout(self):
        raw_token = self._get_session_token_from_cookie()
        if raw_token:
            self.auth.logout_session(raw_token)
        self._send_json_response(
            {"status": "logged_out"},
            extra_headers={"Set-Cookie": self._build_clear_cookie_header()}
        )

    def _handle_get_check_username(self, username: str):
        raw_token = self._get_session_token_from_cookie()
        session_user = self.auth.validate_session(raw_token, touch=False) if raw_token else None
        curr_uid = session_user["id"] if session_user else None
        res = self.auth.check_username_available(username, current_user_id=curr_uid)
        self._send_json_response(res)

    def _handle_post_update_profile(self, user: Dict[str, Any]):
        try:
            req = self._read_json_body()
            res = self.auth.update_own_profile(
                user_id=user["id"],
                new_username=req.get("username"),
                new_display_name=req.get("display_name")
            )
            status = 200 if res.get("ok") else 400
            self._send_json_response(res, status=status)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_change_password(self, user: Dict[str, Any]):
        try:
            req = self._read_json_body()
            res = self.auth.change_own_password(
                user_id=user["id"],
                current_password=req.get("current_password", ""),
                new_password=req.get("new_password", ""),
                keep_session_id=user["session_id"]
            )
            status = 200 if res.get("ok") else 400
            self._send_json_response(res, status=status)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    # ------------------ 어드민 계정/세션 관리 핸들러 ------------------
    def _handle_post_admin_approve_user(self):
        try:
            req = self._read_json_body()
            res = self.auth.approve_user(int(req.get("user_id", 0)), role=req.get("role", "patient"))
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_reject_user(self):
        try:
            req = self._read_json_body()
            res = self.auth.reject_user(int(req.get("user_id", 0)))
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_update_role(self):
        try:
            req = self._read_json_body()
            res = self.auth.update_user_role(int(req.get("user_id", 0)), req.get("role", "patient"))
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_update_status(self, actor: Dict[str, Any]):
        try:
            req = self._read_json_body()
            res = self.auth.update_user_status(int(req.get("user_id", 0)), req.get("status", "APPROVED"), actor["id"])
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_reset_password(self):
        try:
            req = self._read_json_body()
            new_pw = req.get("new_password")
            if new_pw is not None and str(new_pw).strip() == "":
                new_pw = None
            res = self.auth.admin_reset_password(int(req.get("user_id", 0)), new_password=new_pw)
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_revoke_session(self):
        try:
            req = self._read_json_body()
            ok = self.auth.revoke_session_by_id(int(req.get("session_id", 0)))
            self._send_json_response({"ok": ok})
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

    def _handle_post_admin_revoke_user_sessions(self, actor: Dict[str, Any]):
        try:
            req = self._read_json_body()
            res = self.auth.revoke_all_user_sessions(
                user_id=int(req.get("user_id", 0)),
                suspend_user=bool(req.get("suspend_user", False)),
                actor_user_id=actor["id"]
            )
            self._send_json_response(res, status=200 if res.get("ok") else 400)
        except Exception as e:
            self._send_json_response({"ok": False, "error": str(e)}, status=400)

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
            new_id = self.storage.log_timer_history(
                req.get("meal_time", ""),
                float(req.get("safe_hours", 4.0)),
                req.get("allergen_tags", []),
                meal_type=req.get("meal_type", "식사"),
                meal_desc=req.get("meal_desc", ""),
                zone_recorded=req.get("zone", "DANGER"),
                message=req.get("message", ""),
                cofactor_tags=req.get("cofactor_tags", None)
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
        self._send_json_response(self.storage.get_meal_analytics())

    # ------------------ 자연어 메모 AI 변환 및 저장 핸들러 ------------------
    def _handle_post_convert_memo(self):
        try:
            req = self._read_json_body()
            res = ClinicalMemoConverter.convert(
                req.get("memo_text", ""),
                req.get("incident_date", ""),
                api_key=req.get("gemini_api_key", None)
            )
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
            date_key = req.get("date_key", "")
            if not date_key or len(date_key) != 8 or not date_key.isdigit():
                date_key = datetime.now().strftime("%Y%m%d")

            target_filename = f"{date_key}.md"
            target_path = os.path.join(HIST_DIR, target_filename)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(markdown_content)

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
        self._send_json_response(self.storage.verify_integrity(HIST_DIR))

    def _handle_get_system_backups(self):
        self._send_json_response({"backups": self.storage.list_backups()})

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
            self._apply_common_headers(is_api=True)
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
            self._send_json_response(self.storage.verify_backup_json(req))
        except Exception as e:
            self._send_json_response({"is_valid": False, "errors": [str(e)]}, status=400)

    def _handle_post_restore_backup_json(self):
        try:
            req = self._read_json_body()
            result = self.storage.restore_from_backup_json(req, HIST_DIR)
            self._send_json_response(result, status=200 if result.get("status") == "restored" else 400)
        except Exception as e:
            self._send_json_response({"status": "failed", "error": str(e)}, status=400)

    def _handle_post_restore_snapshot(self):
        try:
            req = self._read_json_body()
            result = self.storage.restore_from_snapshot_file(req.get("filename", ""))
            self._send_json_response(result, status=200 if result.get("status") == "restored" else 400)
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
