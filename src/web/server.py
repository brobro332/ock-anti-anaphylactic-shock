"""
FastAPI Web Server for Anaphylaxis Sentinel (Step 1 Migration)
Replaces single-threaded stdlib http.server with FastAPI + Uvicorn while preserving 100% compatibility:
- Session-based Authentication (HttpOnly SameSite=Lax cookie, 7-day rolling / 30-day max)
- Server-side RBAC enforcement (patient / caregiver / admin)
- CSRF protection (X-Requested-With / Origin check on POST)
- Security headers (X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Cache-Control)
- Static asset serving (/static/*) with path traversal protection
- Admin User Approval, Password Reset, and Active Session Revocation APIs
- Existing Clinical Dashboard, Timer, Condition Tracker, AI Memo, Report & Backup APIs
"""

import asyncio
import json
import logging
import mimetypes
import os
import sys
import urllib.parse
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, Optional

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

# Windows 콘솔 인코딩 대응
if sys.stdout.encoding != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from src.harness.gemini_converter import ClinicalMemoConverter, load_env_file

load_env_file()

from src.harness.auth import SESSION_COOKIE_NAME, AuthManager, can_access_mode
from src.harness.models import now_kst
from src.harness.parser import HistParser
from src.harness.push_notifier import PushNotifier
from src.harness.reporter import MedicalReporter
from src.harness.storage import StorageManager

logger = logging.getLogger("sentinel.server")


PORT = int(os.environ.get("PORT", 3003))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.realpath(os.path.join(BASE_DIR, "static"))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", ".."))
HIST_DIR = os.path.join(PROJECT_ROOT, "hist")
DB_PATH = os.path.join(PROJECT_ROOT, "data", "sentinel.db")
BACKUP_DIR = os.path.join(PROJECT_ROOT, "backups")

# MIME 타입 보강
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/png", ".png")
mimetypes.add_type("application/manifest+json", ".webmanifest")


class _AuthError(Exception):
    def __init__(self, status_code: int, payload: Dict[str, Any], clear_cookie: bool = False):
        self.status_code = status_code
        self.payload = payload
        self.clear_cookie = clear_cookie


def _get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _build_session_cookie_header(request: Request, token: str, max_age: int) -> str:
    parts = [
        f"{SESSION_COOKIE_NAME}={token}",
        "Path=/",
        f"Max-Age={max_age}",
        "HttpOnly",
        "SameSite=Lax",
    ]
    if request.headers.get("x-forwarded-proto", "").lower() == "https" or request.url.scheme == "https":
        parts.append("Secure")
    return "; ".join(parts)


def _build_clear_cookie_header() -> str:
    return f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"


def _check_csrf(request: Request) -> bool:
    """Basic CSRF protection for state-changing POST endpoints."""
    if request.headers.get("x-requested-with") == "SentinelApp":
        return True
    origin = request.headers.get("origin", "")
    host = request.headers.get("host", "")
    if origin and host:
        parsed = urllib.parse.urlparse(origin)
        if parsed.netloc == host:
            return True
    if not origin and "application/json" in request.headers.get("content-type", ""):
        return True
    return False


async def _read_json_body(request: Request) -> Dict[str, Any]:
    """UTF-8 BOM(utf-8-sig)을 허용하는 JSON 바디 파서."""
    raw = await request.body()
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON body must be an object")
    return data


async def _read_raw_body_bytes(request: Request) -> bytes:
    return await request.body()


def create_app(
    storage: Optional[StorageManager] = None,
    auth: Optional[AuthManager] = None,
    hist_dir: Optional[str] = None,
    seed_admin: bool = True,
    push_notifier: Optional[PushNotifier] = None,
    enable_push_worker: bool = True,
) -> FastAPI:
    """FastAPI 앱 팩토리 (테스트 격리 및 PWA/Web Push 백그라운드 워커 대응)."""
    store = storage or StorageManager(db_path=DB_PATH, backup_dir=BACKUP_DIR)
    auth_mgr = auth or AuthManager(db_path=store.db_path)
    if seed_admin:
        auth_mgr.seed_initial_admin_from_env()
    resolved_hist_dir = hist_dir or HIST_DIR
    notifier = push_notifier or PushNotifier(storage=store)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        worker_task = None
        if enable_push_worker:
            async def _push_timer_loop():
                while True:
                    try:
                        await asyncio.to_thread(notifier.check_and_notify_active_timer)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        logger.warning("Push timer worker iteration error: %s", exc)
                    await asyncio.sleep(30)

            worker_task = asyncio.create_task(_push_timer_loop())
        try:
            yield
        finally:
            if worker_task is not None:
                worker_task.cancel()
                try:
                    await worker_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Anaphylaxis Sentinel API",
        version="1.3.0",
        description="FDEIA & Asthma clinical tracking, RBAC auth, PWA push alerts, and reporting server",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.push_notifier = notifier

    # 추후 2단계 Vite 개발 서버 연동 시 환경변수로 CORS 허용 가능
    cors_origins_env = os.environ.get("SENTINEL_CORS_ORIGINS", "").strip()
    if cors_origins_env:
        origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.exception_handler(_AuthError)
    async def auth_error_handler(_request: Request, exc: _AuthError):
        headers = {"Set-Cookie": _build_clear_cookie_header()} if exc.clear_cookie else None
        return JSONResponse(exc.payload, status_code=exc.status_code, headers=headers)

    @app.middleware("http")
    async def security_csrf_and_cookie_middleware(request: Request, call_next):
        request.state.pending_cookie_header = None
        is_api = request.url.path.startswith("/api/")

        if request.method == "POST" and is_api and not _check_csrf(request):
            response = JSONResponse(
                {"error": "잘못된 요청 출처(CSRF 검증 실패)입니다."},
                status_code=403,
            )
        else:
            response = await call_next(request)

        # 공통 보안 헤더
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if is_api:
            response.headers.setdefault("Cache-Control", "no-store")

        # 롤링 세션 쿠키 자동 갱신 (응답에 명시적 Set-Cookie가 없을 때만)
        pending_cookie = getattr(request.state, "pending_cookie_header", None)
        if pending_cookie and "set-cookie" not in {k.lower() for k in response.headers.keys()}:
            response.headers.append("Set-Cookie", pending_cookie)

        return response

    def require_auth(required_mode: Optional[str] = None, require_admin: bool = False):
        def _dependency(request: Request) -> Dict[str, Any]:
            raw_token = request.cookies.get(SESSION_COOKIE_NAME)
            session_user = auth_mgr.validate_session(raw_token) if raw_token else None
            if not session_user:
                raise _AuthError(
                    401,
                    {"error": "로그인이 필요합니다.", "code": "UNAUTHORIZED"},
                    clear_cookie=bool(raw_token),
                )
            if require_admin and session_user["role"] != "admin":
                raise _AuthError(
                    403,
                    {"error": "관리자(개발자) 권한이 필요합니다.", "code": "FORBIDDEN"},
                )
            if required_mode and not can_access_mode(session_user["role"], required_mode):
                raise _AuthError(
                    403,
                    {"error": "해당 메뉴/기능에 대한 접근 권한이 없습니다.", "code": "FORBIDDEN"},
                )
            request.state.pending_cookie_header = _build_session_cookie_header(
                request, raw_token, session_user["cookie_max_age"]
            )
            return session_user

        return _dependency

    auth_any = Depends(require_auth())
    auth_patient = Depends(require_auth(required_mode="patient"))
    auth_caregiver = Depends(require_auth(required_mode="caregiver"))
    auth_admin = Depends(require_auth(require_admin=True))

    # ------------------ 1. 공개 정적 리소스 & 헬스체크 ------------------
    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_dashboard():
        index_path = os.path.join(BASE_DIR, "index.html")
        if not os.path.isfile(index_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            index_path,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route("/manifest.webmanifest", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_manifest():
        manifest_path = os.path.join(STATIC_DIR, "manifest.webmanifest")
        if not os.path.isfile(manifest_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            manifest_path,
            media_type="application/manifest+json; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_service_worker():
        sw_path = os.path.join(STATIC_DIR, "sw.js")
        if not os.path.isfile(sw_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            sw_path,
            media_type="application/javascript; charset=utf-8",
            headers={
                "Cache-Control": "no-cache",
                "Service-Worker-Allowed": "/",
            },
        )

    @app.api_route("/offline-emergency.html", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_offline_emergency():
        em_path = os.path.join(STATIC_DIR, "offline-emergency.html")
        if not os.path.isfile(em_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            em_path,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/apple-touch-icon-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/apple-touch-icon-180x180.png", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/apple-touch-icon-180x180-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_apple_touch_icon():
        icon_path = os.path.join(STATIC_DIR, "icons", "apple-touch-icon.png")
        if not os.path.isfile(icon_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            icon_path,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_favicon():
        icon_path = os.path.join(STATIC_DIR, "icons", "icon-192.png")
        if not os.path.isfile(icon_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(
            icon_path,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.api_route("/static/{asset_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def serve_static_asset(asset_path: str):
        full_path = os.path.realpath(os.path.join(STATIC_DIR, asset_path))
        if not full_path.startswith(STATIC_DIR + os.sep) and full_path != STATIC_DIR:
            raise HTTPException(status_code=403, detail="Forbidden")
        if not os.path.isfile(full_path):
            raise HTTPException(status_code=404, detail="File Not Found")
        ctype, _ = mimetypes.guess_type(full_path)
        if ctype and (ctype.startswith("text/") or ctype == "application/javascript"):
            ctype = f"{ctype}; charset=utf-8"
        return FileResponse(
            full_path,
            media_type=ctype or "application/octet-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/health")
    def health_check():
        return {
            "status": "ok",
            "server": "fastapi",
            "timestamp": now_kst().isoformat(),
        }

    # ------------------ 2. 인증 핸들러 ------------------
    @app.get("/api/auth/me")
    def get_auth_me(request: Request):
        raw_token = request.cookies.get(SESSION_COOKIE_NAME)
        session_user = auth_mgr.validate_session(raw_token) if raw_token else None
        if not session_user:
            headers = {"Set-Cookie": _build_clear_cookie_header()} if raw_token else None
            return JSONResponse({"authenticated": False}, headers=headers)
        cookie_hdr = _build_session_cookie_header(request, raw_token, session_user["cookie_max_age"])
        return JSONResponse(
            {
                "authenticated": True,
                "user": {
                    "id": session_user["id"],
                    "username": session_user["username"],
                    "display_name": session_user["display_name"],
                    "role": session_user["role"],
                    "allowed_modes": session_user["allowed_modes"],
                    "expires_at": session_user["expires_at"],
                    "absolute_expires_at": session_user["absolute_expires_at"],
                },
            },
            headers={"Set-Cookie": cookie_hdr},
        )

    @app.get("/api/auth/check-username")
    def get_check_username(request: Request, username: str = Query(default="")):
        raw_token = request.cookies.get(SESSION_COOKIE_NAME)
        session_user = auth_mgr.validate_session(raw_token, touch=False) if raw_token else None
        curr_uid = session_user["id"] if session_user else None
        return auth_mgr.check_username_available(username, current_user_id=curr_uid)

    @app.post("/api/auth/login")
    def post_login(request: Request, req: Dict[str, Any] = Depends(_read_json_body)):
        try:
            username = req.get("username", "")
            password = req.get("password", "")
            prev_token = request.cookies.get(SESSION_COOKIE_NAME)
            user_dict, raw_token, err, status = auth_mgr.authenticate_and_create_session(
                username=username,
                password=password,
                ip_address=_get_client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
            )
            if err:
                return JSONResponse({"error": err}, status_code=status)

            # 같은 브라우저에 남아 있던 이전 세션 쿠키가 있으면 즉시 폐기 (유령 세션 방지)
            if prev_token:
                auth_mgr.logout_session(prev_token)

            cookie_hdr = _build_session_cookie_header(request, raw_token, 7 * 24 * 3600)
            return JSONResponse(
                {"status": "ok", "user": user_dict},
                status_code=200,
                headers={"Set-Cookie": cookie_hdr},
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/auth/register")
    def post_register(req: Dict[str, Any] = Depends(_read_json_body)):
        try:
            res = auth_mgr.register_user(
                username=req.get("username", ""),
                password=req.get("password", ""),
                display_name=req.get("display_name", ""),
            )
            return JSONResponse(res, status_code=201 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/auth/logout")
    def post_logout(request: Request):
        raw_token = request.cookies.get(SESSION_COOKIE_NAME)
        if raw_token:
            auth_mgr.logout_session(raw_token)
        return JSONResponse(
            {"status": "logged_out"},
            headers={"Set-Cookie": _build_clear_cookie_header()},
        )

    @app.post("/api/auth/change-password")
    def post_change_password(
        user: Dict[str, Any] = auth_any,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.change_own_password(
                user_id=user["id"],
                current_password=req.get("current_password", ""),
                new_password=req.get("new_password", ""),
                keep_session_id=user["session_id"],
            )
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/auth/update-profile")
    def post_update_profile(
        user: Dict[str, Any] = auth_any,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.update_own_profile(
                user_id=user["id"],
                new_username=req.get("username"),
                new_display_name=req.get("display_name"),
            )
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    # ------------------ 3. 어드민 계정/세션 관리 핸들러 ------------------
    @app.get("/api/admin/users")
    def get_admin_users(_admin: Dict[str, Any] = auth_admin):
        return {"users": auth_mgr.list_users()}

    @app.get("/api/admin/sessions")
    def get_admin_sessions(admin_user: Dict[str, Any] = auth_admin):
        return {"sessions": auth_mgr.list_active_sessions(current_session_id=admin_user["session_id"])}

    @app.post("/api/admin/users/approve")
    def post_admin_approve_user(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.approve_user(int(req.get("user_id", 0)), role=req.get("role", "patient"))
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/users/reject")
    def post_admin_reject_user(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.reject_user(int(req.get("user_id", 0)))
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/users/role")
    def post_admin_update_role(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.update_user_role(int(req.get("user_id", 0)), req.get("role", "patient"))
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/users/status")
    def post_admin_update_status(
        actor: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.update_user_status(
                int(req.get("user_id", 0)),
                req.get("status", "APPROVED"),
                actor["id"],
            )
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/users/reset-password")
    def post_admin_reset_password(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            new_pw = req.get("new_password")
            if new_pw is not None and str(new_pw).strip() == "":
                new_pw = None
            res = auth_mgr.admin_reset_password(int(req.get("user_id", 0)), new_password=new_pw)
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/sessions/revoke")
    def post_admin_revoke_session(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            ok = auth_mgr.revoke_session_by_id(int(req.get("session_id", 0)))
            return {"ok": ok}
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/admin/sessions/revoke-user")
    def post_admin_revoke_user_sessions(
        actor: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            res = auth_mgr.revoke_all_user_sessions(
                user_id=int(req.get("user_id", 0)),
                suspend_user=bool(req.get("suspend_user", False)),
                actor_user_id=actor["id"],
            )
            return JSONResponse(res, status_code=200 if res.get("ok") else 400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    # ------------------ 4. 에피소드 및 리포트 핸들러 (caregiver mode) ------------------
    @app.get("/api/episodes")
    def get_episodes(_user: Dict[str, Any] = auth_caregiver):
        episodes = store.list_all_episodes()
        return [
            {
                "id": ep.id,
                "incident_date": ep.incident_date,
                "onset_time": ep.onset_time,
                "suspected_triggers": ep.suspected_triggers,
                "cofactors": ep.cofactors,
                "affected_organ_count": ep.symptoms.affected_organ_count,
                "is_anaphylaxis_suspected": ep.symptoms.is_anaphylaxis_suspected,
                "epinephrine_used": ep.emergency.epinephrine_used,
                "raw_markdown_path": ep.raw_markdown_path,
            }
            for ep in episodes
        ]

    @app.get("/api/report", response_class=PlainTextResponse)
    def get_report(
        _user: Dict[str, Any] = auth_caregiver,
        episode_id: Optional[str] = Query(default=None),
    ):
        episodes = store.list_all_episodes()
        if not episodes:
            return PlainTextResponse("# 아직 등록된 에피소드가 없습니다.", media_type="text/plain; charset=utf-8")

        target_ep = episodes[0]
        if episode_id:
            found = [e for e in episodes if e.id == episode_id]
            if found:
                target_ep = found[0]

        profile = store.get_patient_profile()
        resp = MedicalReporter.generate_markdown_report(target_ep, profile)
        return PlainTextResponse(resp, media_type="text/plain; charset=utf-8")

    @app.get("/api/report/summary", response_class=PlainTextResponse)
    def get_summary_report(_user: Dict[str, Any] = auth_caregiver):
        episodes = store.list_all_episodes()
        profile = store.get_patient_profile()
        meal_analytics = store.get_meal_analytics(episodes=episodes)
        resp = MedicalReporter.generate_longitudinal_report(
            episodes=episodes,
            profile=profile,
            meal_analytics=meal_analytics,
        )
        return PlainTextResponse(resp, media_type="text/plain; charset=utf-8")

    @app.get("/api/episode/raw")
    def get_episode_raw(
        _user: Dict[str, Any] = auth_caregiver,
        episode_id: Optional[str] = Query(default=None),
    ):
        if not episode_id:
            return JSONResponse({"error": "episode_id is required"}, status_code=400)

        date_key = os.path.basename(episode_id.replace(".md", ""))
        filename = f"{date_key}.md"
        filepath = os.path.join(resolved_hist_dir, filename)

        if not os.path.exists(filepath):
            episodes = store.list_all_episodes()
            found = [e for e in episodes if e.id == date_key or e.id == episode_id]
            if found and found[0].raw_markdown_path and os.path.exists(found[0].raw_markdown_path):
                filepath = found[0].raw_markdown_path

        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            return {
                "episode_id": date_key,
                "filename": os.path.basename(filepath),
                "markdown": content,
            }
        return JSONResponse({"error": f"File not found: {filename}"}, status_code=404)

    @app.post("/api/rehydrate")
    def post_rehydrate(_user: Dict[str, Any] = auth_caregiver):
        count = store.rehydrate_from_markdown_directory(resolved_hist_dir)
        return {"status": "success", "rehydrated_count": count}

    @app.post("/api/save-episode")
    def post_save_episode(
        _user: Dict[str, Any] = auth_caregiver,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            markdown_content = req.get("markdown", "")
            date_key = req.get("date_key", "")
            if not date_key or len(date_key) != 8 or not date_key.isdigit():
                date_key = now_kst().strftime("%Y%m%d")

            target_filename = f"{date_key}.md"
            target_path = os.path.join(resolved_hist_dir, target_filename)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(markdown_content)

            profile, episode = HistParser.parse_content(markdown_content, filepath=target_path)
            store.save_patient_profile(profile)
            store.save_episode(episode)
            return {
                "status": "success",
                "saved_file": f"hist/{target_filename}",
                "episode_id": episode.id,
            }
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    # ------------------ 5. 타이머 / 식단 / AI 메모 (patient mode) ------------------
    @app.get("/api/timer/active")
    def get_active_timer(_user: Dict[str, Any] = auth_patient):
        return store.get_active_timer() or {}

    @app.post("/api/timer/active")
    def post_active_timer(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            meal_date = req.get("meal_date", None)
            meal_time = req.get("meal_time", "20:00")
            safe_hours = StorageManager.FIXED_BASE_SAFE_HOURS
            allergen_tags = req.get("allergen_tags", [])
            cofactor_tags = req.get("cofactor_tags", [])
            meal_type = req.get("meal_type", "식사")
            meal_desc = req.get("meal_desc", "")
            sync_history = bool(req.get("sync_history", False))

            store.save_active_timer(
                meal_time,
                safe_hours,
                allergen_tags,
                meal_type=meal_type,
                meal_desc=meal_desc,
                is_active=True,
                cofactor_tags=cofactor_tags,
                meal_date=meal_date,
            )
            if sync_history:
                active = store.get_active_timer()
                if active and active.get("current_history_id"):
                    store.update_timer_history(
                        active["current_history_id"],
                        meal_type=meal_type,
                        meal_desc=meal_desc,
                        meal_date=meal_date,
                        meal_time=meal_time,
                        safe_hours=safe_hours,
                        allergen_tags=allergen_tags,
                        cofactor_tags=cofactor_tags,
                    )
            return {"status": "success"}
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/timer/reset")
    def post_reset_timer(_user: Dict[str, Any] = auth_patient):
        store.clear_active_timer()
        return {"status": "reset_success"}

    @app.get("/api/timer/history")
    def get_timer_history(
        _user: Dict[str, Any] = auth_patient,
        limit: int = Query(default=100),
    ):
        return store.get_timer_history(limit=max(1, min(limit, 1000)))

    @app.post("/api/timer/history")
    def post_timer_history(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            new_id = store.log_timer_history(
                req.get("meal_time", ""),
                StorageManager.FIXED_BASE_SAFE_HOURS,
                req.get("allergen_tags", []),
                meal_type=req.get("meal_type", "식사"),
                meal_desc=req.get("meal_desc", ""),
                zone_recorded=req.get("zone", "DANGER"),
                message=req.get("message", ""),
                cofactor_tags=req.get("cofactor_tags", []),
                meal_date=req.get("meal_date", None),
                link_active_timer=bool(req.get("link_active_timer", True)),
            )
            return {"status": "logged", "id": new_id}
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/timer/history/update")
    def post_update_timer_history(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            history_id = int(req.get("id", 0))
            success = store.update_timer_history(
                history_id=history_id,
                meal_type=req.get("meal_type"),
                meal_desc=req.get("meal_desc"),
                meal_date=req.get("meal_date"),
                meal_time=req.get("meal_time"),
                safe_hours=StorageManager.FIXED_BASE_SAFE_HOURS,
                allergen_tags=req.get("allergen_tags"),
                cofactor_tags=req.get("cofactor_tags"),
            )
            if success:
                return {"status": "updated", "id": history_id}
            return JSONResponse({"status": "not_found"}, status_code=404)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/timer/history/delete")
    def post_delete_timer_history(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            history_id = int(req.get("id", 0))
            success = store.delete_timer_history(history_id)
            return {"status": "deleted" if success else "not_found"}
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.get("/api/meals/analytics")
    def get_meal_analytics(_user: Dict[str, Any] = auth_patient):
        return store.get_meal_analytics()

    # ------------------ 5-1. PWA Web Push 알림 (환자 + 개발자 전용) ------------------
    @app.get("/api/push/config")
    def get_push_config(user: Dict[str, Any] = auth_patient):
        return notifier.get_config_summary(user_id=user["id"])

    @app.post("/api/push/subscribe")
    def post_push_subscribe(
        request: Request,
        user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        endpoint = str(req.get("endpoint") or "").strip()
        keys = req.get("keys") if isinstance(req.get("keys"), dict) else {}
        p256dh = str(keys.get("p256dh") or "").strip()
        auth_key = str(keys.get("auth") or "").strip()
        if not endpoint or not endpoint.startswith("https://") or not p256dh or not auth_key:
            return JSONResponse({"ok": False, "error": "유효한 푸시 구독 정보(endpoint/keys)가 필요합니다."}, status_code=400)

        sub_id = store.upsert_push_subscription(
            user_id=user["id"],
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth_key,
            user_agent=request.headers.get("user-agent", ""),
        )
        return {"ok": True, "id": sub_id}

    @app.post("/api/push/unsubscribe")
    def post_push_unsubscribe(
        user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        endpoint = str(req.get("endpoint") or "").strip()
        if not endpoint:
            return JSONResponse({"ok": False, "error": "endpoint가 필요합니다."}, status_code=400)
        deleted = store.delete_push_subscription(endpoint=endpoint, user_id=user["id"])
        return {"ok": True, "deleted": deleted}

    @app.post("/api/push/test")
    def post_push_test(
        user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        endpoint = str(req.get("endpoint") or "").strip() or None
        res = notifier.send_test_notification(user_id=user["id"], endpoint=endpoint)
        if res.get("target_count", 0) == 0:
            return JSONResponse({"ok": False, "sent": 0, "error": "이 계정에 등록된 푸시 알림 기기가 없습니다."}, status_code=400)
        return JSONResponse(res, status_code=200 if res.get("sent", 0) > 0 else 502)

    @app.post("/api/convert-memo")
    def post_convert_memo(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            return ClinicalMemoConverter.convert(
                req.get("memo_text", ""),
                req.get("incident_date", ""),
                api_key=req.get("gemini_api_key", None),
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    @app.post("/api/convert-template")
    def post_convert_template(
        _user: Dict[str, Any] = auth_patient,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            template_data = req.get("template", req)
            use_ai = bool(req.get("use_ai", False))
            gemini_key = req.get("gemini_api_key", None)
            return ClinicalMemoConverter.convert_from_template(
                template_data, use_ai=use_ai, api_key=gemini_key
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    # ------------------ 6. 시스템 백업 및 무결성 검증 핸들러 (admin only) ------------------
    @app.get("/api/system/verify")
    def get_system_verify(_admin: Dict[str, Any] = auth_admin):
        return store.verify_integrity(resolved_hist_dir)

    @app.get("/api/system/backups")
    def get_system_backups(_admin: Dict[str, Any] = auth_admin):
        return {"backups": store.list_backups()}

    @app.post("/api/system/backup")
    def post_create_backup(_admin: Dict[str, Any] = auth_admin):
        try:
            snap_path = store.create_snapshot()
            return {
                "status": "created",
                "filename": os.path.basename(snap_path),
                "size_bytes": os.path.getsize(snap_path) if os.path.exists(snap_path) else 0,
            }
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    @app.get("/api/system/backup/export")
    def get_export_backup_json(_admin: Dict[str, Any] = auth_admin):
        try:
            bundle = store.export_full_backup_json(resolved_hist_dir)
            content = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
            ts = now_kst().strftime("%Y%m%d_%H%M%S")
            fname = f"sentinel_backup_{ts}.json"
            return Response(
                content=content,
                media_type="application/json; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=500)

    @app.get("/api/system/backup/download")
    def get_download_backup(
        _admin: Dict[str, Any] = auth_admin,
        file: Optional[str] = Query(default=None),
    ):
        if not file or file == "live":
            if not os.path.isfile(store.db_path):
                raise HTTPException(status_code=404, detail="File Not Found")
            ts = now_kst().strftime("%Y%m%d_%H%M%S")
            return FileResponse(
                store.db_path,
                media_type="application/octet-stream",
                filename=f"sentinel_live_{ts}.db",
            )
        safe_name = os.path.basename(file)
        fpath = os.path.join(store.backup_dir, safe_name)
        if not os.path.isfile(fpath):
            raise HTTPException(status_code=404, detail="File Not Found")
        return FileResponse(fpath, media_type="application/octet-stream", filename=safe_name)

    @app.post("/api/system/backup/verify-json")
    def post_verify_backup_json(
        _admin: Dict[str, Any] = auth_admin,
        raw: bytes = Depends(_read_raw_body_bytes),
    ):
        try:
            req = json.loads(raw.decode("utf-8-sig"))
            return store.verify_backup_json(req)
        except Exception as exc:
            return JSONResponse({"is_valid": False, "errors": [str(exc)]}, status_code=400)

    @app.post("/api/system/backup/restore-json")
    def post_restore_backup_json(
        _admin: Dict[str, Any] = auth_admin,
        raw: bytes = Depends(_read_raw_body_bytes),
    ):
        try:
            req = json.loads(raw.decode("utf-8-sig"))
            result = store.restore_from_backup_json(req, resolved_hist_dir)
            return JSONResponse(result, status_code=200 if result.get("status") == "restored" else 400)
        except Exception as exc:
            return JSONResponse({"status": "failed", "error": str(exc)}, status_code=400)

    @app.post("/api/system/backup/restore-snapshot")
    def post_restore_snapshot(
        _admin: Dict[str, Any] = auth_admin,
        req: Dict[str, Any] = Depends(_read_json_body),
    ):
        try:
            result = store.restore_from_snapshot_file(req.get("filename", ""))
            return JSONResponse(result, status_code=200 if result.get("status") == "restored" else 400)
        except Exception as exc:
            return JSONResponse({"status": "failed", "error": str(exc)}, status_code=400)

    return app


app = create_app()


def run_server(port: int = PORT, host: str = "0.0.0.0"):
    print("=======================================================")
    print("[Anaphylaxis Sentinel] FastAPI Dashboard Running")
    print(f"URL:      http://localhost:{port}")
    print(f"API Docs: http://localhost:{port}/api/docs")
    print("Press Ctrl+C to stop.")
    print("=======================================================")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run_server()
