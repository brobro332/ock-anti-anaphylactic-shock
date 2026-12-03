"""
Session-Based Authentication & Role-Based Access Control (RBAC) Module
Zero external dependencies (Python Standard Library only).
Security features:
- PBKDF2-HMAC-SHA256 (260,000 iterations) with per-user 16-byte random salt
- Constant-time digest comparison (hmac.compare_digest)
- SHA-256 hashed session tokens stored in SQLite (raw token only in HttpOnly cookie)
- Rolling 7-day session expiration capped at 30-day absolute lifetime
- Brute-force login rate limiting (5 failures / 15 min)
- Admin approval workflow for signups (PENDING -> APPROVED / REJECTED / SUSPENDED)
- Active session listing and instant revocation for malicious users
"""

import os
import re
import sqlite3
import hashlib
import hmac
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List, Tuple


KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """Returns current Korean Standard Time (UTC+9) as naive datetime for consistent SQLite storage."""
    return datetime.now(KST).replace(tzinfo=None)


SESSION_COOKIE_NAME = "sentinel_sid"
SESSION_ROLLING_DAYS = 7
SESSION_ABSOLUTE_DAYS = 30
PBKDF2_ITERATIONS = 260_000
LOGIN_MAX_FAILURES = 5
LOGIN_LOCKOUT_MINUTES = 15

VALID_ROLES = ("patient", "caregiver", "admin")
VALID_STATUSES = ("PENDING", "APPROVED", "REJECTED", "SUSPENDED")

ROLE_ALLOWED_MODES = {
    "patient": ["patient", "caregiver"],
    "caregiver": ["caregiver"],
    "admin": ["patient", "caregiver", "developer"],
}


def hash_password(password: str) -> str:
    """Hashes a plaintext password with PBKDF2-HMAC-SHA256 and random salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of password against PBKDF2 hash string."""
    try:
        algo, iter_str, salt_hex, dk_hex = stored_hash.split("$")
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        computed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(computed, expected)
    except Exception:
        return False


def hash_session_token(raw_token: str) -> str:
    """Hashes raw session token with SHA-256 before storing/looking up in DB."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def allowed_modes_for_role(role: str) -> List[str]:
    return list(ROLE_ALLOWED_MODES.get(role, []))


def can_access_mode(role: str, mode: str) -> bool:
    return mode in ROLE_ALLOWED_MODES.get(role, [])


class AuthManager:
    """Manages users, approval workflow, rolling sessions, RBAC, and rate limiting."""

    def __init__(self, db_path: str = "data/sentinel.db"):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._init_tables()

    @contextmanager
    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
        finally:
            conn.close()

    def _init_tables(self):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'patient',
                status TEXT NOT NULL DEFAULT 'PENDING',
                created_at TEXT NOT NULL,
                approved_at TEXT,
                last_login_at TEXT
            );
            """)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_hash TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                absolute_expires_at TEXT NOT NULL,
                ip_address TEXT,
                user_agent TEXT,
                is_revoked INTEGER DEFAULT 0,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                attempt_key TEXT NOT NULL,
                attempted_at TEXT NOT NULL
            );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON sessions(token_hash);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_login_attempts_key ON login_attempts(attempt_key);")
            conn.commit()

    # ------------------ 초기 어드민 시딩 (.env 기반) ------------------
    def seed_initial_admin_from_env(self) -> Optional[str]:
        """
        Creates initial admin account from INIT_ADMIN_USERNAME / INIT_ADMIN_PASSWORD
        ONLY when no admin account exists in the database.
        """
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'")
            if cur.fetchone()[0] > 0:
                return None

        username = os.environ.get("INIT_ADMIN_USERNAME", "").strip()
        password = os.environ.get("INIT_ADMIN_PASSWORD", "").strip()
        if not username or not password:
            return None

        now_iso = now_kst().isoformat()
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT OR IGNORE INTO users
            (username, display_name, password_hash, role, status, created_at, approved_at)
            VALUES (?, ?, ?, 'admin', 'APPROVED', ?, ?)
            """, (username, "관리자", hash_password(password), now_iso, now_iso))
            conn.commit()
        return username

    def create_or_reset_admin_cli(self, username: str, password: str, display_name: str = "관리자") -> Dict[str, Any]:
        """CLI helper to create an admin or reset password & revoke sessions."""
        username = username.strip()
        if not username or len(password) < 4:
            raise ValueError("아이디와 비밀번호(4자 이상)를 정확히 입력해 주세요.")
        now_iso = now_kst().isoformat()
        pw_hash = hash_password(password)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))
            row = cur.fetchone()
            if row:
                uid = row["id"]
                cur.execute(
                    "UPDATE users SET password_hash = ?, status = 'APPROVED', role = 'admin' WHERE id = ?",
                    (pw_hash, uid)
                )
                cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (uid,))
                conn.commit()
                return {"action": "reset", "username": username, "user_id": uid}
            else:
                cur.execute("""
                INSERT INTO users (username, display_name, password_hash, role, status, created_at, approved_at)
                VALUES (?, ?, ?, 'admin', 'APPROVED', ?, ?)
                """, (username, display_name, pw_hash, now_iso, now_iso))
                uid = cur.lastrowid
                conn.commit()
                return {"action": "created", "username": username, "user_id": uid}

    def reset_password_by_username_cli(self, username: str, new_password: str) -> bool:
        """CLI helper to reset any user's password and invalidate all their sessions."""
        username = username.strip()
        if len(new_password) < 4:
            raise ValueError("새 비밀번호는 4자 이상이어야 합니다.")
        pw_hash = hash_password(new_password)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))
            row = cur.fetchone()
            if not row:
                return False
            uid = row["id"]
            cur.execute("UPDATE users SET password_hash = ? WHERE id = ?", (pw_hash, uid))
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (uid,))
            conn.commit()
            return True

    # ------------------ 브루트포스 방어 (Rate Limiting) ------------------
    def _is_rate_limited(self, ip_address: str, username: str, now: Optional[datetime] = None) -> bool:
        now = now or now_kst()
        cutoff = (now - timedelta(minutes=LOGIN_LOCKOUT_MINUTES)).isoformat()
        user_key = f"u:{ip_address}:{username.lower()}"
        ip_key = f"ip:{ip_address}"
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
            cur.execute("SELECT COUNT(*) FROM login_attempts WHERE attempt_key = ?", (user_key,))
            u_cnt = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM login_attempts WHERE attempt_key = ?", (ip_key,))
            ip_cnt = cur.fetchone()[0]
            conn.commit()
        return u_cnt >= LOGIN_MAX_FAILURES or ip_cnt >= (LOGIN_MAX_FAILURES * 3)

    def _record_login_failure(self, ip_address: str, username: str, now: Optional[datetime] = None):
        now_iso = (now or now_kst()).isoformat()
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("INSERT INTO login_attempts (attempt_key, attempted_at) VALUES (?, ?)", (f"u:{ip_address}:{username.lower()}", now_iso))
            cur.execute("INSERT INTO login_attempts (attempt_key, attempted_at) VALUES (?, ?)", (f"ip:{ip_address}", now_iso))
            conn.commit()

    def _clear_login_failures(self, ip_address: str, username: str):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM login_attempts WHERE attempt_key = ?", (f"u:{ip_address}:{username.lower()}",))
            conn.commit()

    # ------------------ 회원가입 (기본 role='patient', status='PENDING') ------------------
    def register_user(self, username: str, password: str, display_name: str = "") -> Dict[str, Any]:
        username = (username or "").strip()
        display_name = (display_name or "").strip() or username
        if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
            return {"ok": False, "error": "아이디는 영문, 숫자, _, ., - 조합 3~32자여야 합니다."}
        if not password or len(password) < 6:
            return {"ok": False, "error": "비밀번호는 최소 6자 이상 입력해 주세요."}

        now_iso = now_kst().isoformat()
        pw_hash = hash_password(password)
        try:
            with self._get_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,))
                if cur.fetchone():
                    return {"ok": False, "error": "이미 사용 중인 아이디입니다."}
                cur.execute("""
                INSERT INTO users (username, display_name, password_hash, role, status, created_at)
                VALUES (?, ?, ?, 'patient', 'PENDING', ?)
                """, (username, display_name, pw_hash, now_iso))
                uid = cur.lastrowid
                conn.commit()
            return {
                "ok": True,
                "user_id": uid,
                "username": username,
                "role": "patient",
                "status": "PENDING",
                "message": "회원가입 신청이 접수되었습니다. 관리자 승인 후 로그인할 수 있습니다."
            }
        except sqlite3.IntegrityError:
            return {"ok": False, "error": "이미 사용 중인 아이디입니다."}

    # ------------------ 로그인 및 롤링 세션 발급 ------------------
    def authenticate_and_create_session(
        self,
        username: str,
        password: str,
        ip_address: str = "",
        user_agent: str = "",
        now: Optional[datetime] = None
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[str], int]:
        """
        Returns (user_dict, raw_token, error_message, http_status).
        """
        now = now or now_kst()
        username = (username or "").strip()
        if not username or not password:
            return None, None, "아이디와 비밀번호를 입력해 주세요.", 400

        if self._is_rate_limited(ip_address, username, now=now):
            return None, None, f"로그인 시도가 너무 많습니다. {LOGIN_LOCKOUT_MINUTES}분 후 다시 시도해 주세요.", 429

        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE username = ?", (username,))
            user = cur.fetchone()

        if not user or not verify_password(password, user["password_hash"]):
            self._record_login_failure(ip_address, username, now=now)
            return None, None, "아이디 또는 비밀번호가 일치하지 않습니다.", 401

        if user["status"] == "PENDING":
            return None, None, "관리자 승인 대기 중인 계정입니다. 승인 후 로그인해 주세요.", 403
        if user["status"] == "REJECTED":
            return None, None, "가입 신청이 거절된 계정입니다.", 403
        if user["status"] == "SUSPENDED":
            return None, None, "정지된 계정입니다. 관리자에게 문의해 주세요.", 403

        self._clear_login_failures(ip_address, username)

        raw_token = secrets.token_urlsafe(32)
        tok_hash = hash_session_token(raw_token)
        expires_dt = now + timedelta(days=SESSION_ROLLING_DAYS)
        abs_expires_dt = now + timedelta(days=SESSION_ABSOLUTE_DAYS)

        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO sessions
            (token_hash, user_id, created_at, last_seen_at, expires_at, absolute_expires_at, ip_address, user_agent, is_revoked)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """, (
                tok_hash,
                user["id"],
                now.isoformat(),
                now.isoformat(),
                expires_dt.isoformat(),
                abs_expires_dt.isoformat(),
                (ip_address or "")[:64],
                (user_agent or "")[:200]
            ))
            cur.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now.isoformat(), user["id"]))
            conn.commit()

        user_dict = {
            "id": user["id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
            "status": user["status"],
            "allowed_modes": allowed_modes_for_role(user["role"]),
            "expires_at": expires_dt.isoformat(),
            "absolute_expires_at": abs_expires_dt.isoformat()
        }
        return user_dict, raw_token, None, 200

    # ------------------ 세션 검증 및 7일 롤링 연장 (최대 30일) ------------------
    def validate_session(
        self,
        raw_token: str,
        now: Optional[datetime] = None,
        touch: bool = True
    ) -> Optional[Dict[str, Any]]:
        if not raw_token:
            return None
        now = now or now_kst()
        tok_hash = hash_session_token(raw_token)

        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            SELECT s.id AS session_id, s.created_at, s.last_seen_at, s.expires_at,
                   s.absolute_expires_at, s.is_revoked, s.ip_address, s.user_agent,
                   u.id AS user_id, u.username, u.display_name, u.role, u.status
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """, (tok_hash,))
            row = cur.fetchone()
            if not row:
                return None

            if row["is_revoked"] or row["status"] != "APPROVED":
                return None

            expires_dt = datetime.fromisoformat(row["expires_at"])
            abs_dt = datetime.fromisoformat(row["absolute_expires_at"])
            if now >= expires_dt or now >= abs_dt:
                return None

            # 롤링 연장: min(now + 7일, absolute_expires_at)
            new_expires_dt = min(now + timedelta(days=SESSION_ROLLING_DAYS), abs_dt)
            remaining_seconds = max(0, int((new_expires_dt - now).total_seconds()))

            if touch:
                cur.execute("""
                UPDATE sessions
                SET last_seen_at = ?, expires_at = ?
                WHERE id = ?
                """, (now.isoformat(), new_expires_dt.isoformat(), row["session_id"]))
                conn.commit()

            return {
                "session_id": row["session_id"],
                "id": row["user_id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "role": row["role"],
                "status": row["status"],
                "allowed_modes": allowed_modes_for_role(row["role"]),
                "expires_at": new_expires_dt.isoformat(),
                "absolute_expires_at": abs_dt.isoformat(),
                "cookie_max_age": remaining_seconds
            }

    def logout_session(self, raw_token: str) -> bool:
        if not raw_token:
            return False
        tok_hash = hash_session_token(raw_token)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE token_hash = ?", (tok_hash,))
            conn.commit()
            return cur.rowcount > 0

    def change_own_password(self, user_id: int, current_password: str, new_password: str, keep_session_id: Optional[int] = None) -> Dict[str, Any]:
        if not new_password or len(new_password) < 6:
            return {"ok": False, "error": "새 비밀번호는 6자 이상이어야 합니다."}
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                return {"ok": False, "error": "현재 비밀번호가 일치하지 않습니다."}
            cur.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user_id))
            if keep_session_id:
                cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ? AND id != ?", (user_id, keep_session_id))
            else:
                cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
        return {"ok": True}

    def check_username_available(self, username: str, current_user_id: Optional[int] = None) -> Dict[str, Any]:
        """Checks username format and case-insensitive uniqueness."""
        username = (username or "").strip()
        if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
            return {
                "available": False,
                "reason": "INVALID_FORMAT",
                "message": "아이디는 영문, 숫자, _, ., - 조합 3~32자여야 합니다."
            }
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, username FROM users WHERE LOWER(username) = LOWER(?)", (username,))
            row = cur.fetchone()
            if row:
                if current_user_id is not None and row["id"] == current_user_id:
                    return {
                        "available": False,
                        "reason": "SAME_AS_CURRENT",
                        "message": "현재 사용 중인 아이디입니다."
                    }
                return {
                    "available": False,
                    "reason": "DUPLICATE",
                    "message": "이미 사용 중인 아이디입니다."
                }
        return {
            "available": True,
            "reason": "OK",
            "message": "사용 가능한 아이디입니다."
        }

    def update_own_profile(
        self,
        user_id: int,
        new_username: Optional[str] = None,
        new_display_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """Updates logged-in user's username and/or display_name safely with uniqueness check."""
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id, username, display_name, role, status FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row:
                return {"ok": False, "error": "계정을 찾을 수 없습니다."}

            target_username = row["username"]
            target_display_name = row["display_name"]

            if new_username is not None:
                candidate = new_username.strip()
                if candidate and candidate != row["username"]:
                    if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", candidate):
                        return {"ok": False, "error": "아이디는 영문, 숫자, _, ., - 조합 3~32자여야 합니다."}
                    cur.execute(
                        "SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND id != ?",
                        (candidate, user_id)
                    )
                    if cur.fetchone():
                        return {"ok": False, "error": "이미 사용 중인 아이디입니다."}
                    target_username = candidate

            if new_display_name is not None:
                cleaned_name = new_display_name.strip()
                if len(cleaned_name) > 30:
                    return {"ok": False, "error": "표시 이름은 30자 이내로 입력해 주세요."}
                target_display_name = cleaned_name or target_username

            try:
                cur.execute(
                    "UPDATE users SET username = ?, display_name = ? WHERE id = ?",
                    (target_username, target_display_name, user_id)
                )
                conn.commit()
            except sqlite3.IntegrityError:
                return {"ok": False, "error": "이미 사용 중인 아이디입니다."}

            return {
                "ok": True,
                "user": {
                    "id": user_id,
                    "username": target_username,
                    "display_name": target_display_name,
                    "role": row["role"],
                    "allowed_modes": allowed_modes_for_role(row["role"])
                }
            }

    # ------------------ 어드민 전용: 계정 & 세션 관리 ------------------
    def list_users(self) -> List[Dict[str, Any]]:
        now_iso = now_kst().isoformat()
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            SELECT u.id, u.username, u.display_name, u.role, u.status,
                   u.created_at, u.approved_at, u.last_login_at,
                   (SELECT COUNT(*) FROM sessions s
                    WHERE s.user_id = u.id AND s.is_revoked = 0
                      AND s.expires_at > ? AND s.absolute_expires_at > ?) AS active_sessions
            FROM users u
            ORDER BY CASE u.status WHEN 'PENDING' THEN 0 WHEN 'APPROVED' THEN 1 WHEN 'SUSPENDED' THEN 2 ELSE 3 END, u.id ASC
            """, (now_iso, now_iso))
            return [dict(r) for r in cur.fetchall()]

    def approve_user(self, user_id: int, role: str = "patient") -> Dict[str, Any]:
        if role not in VALID_ROLES:
            return {"ok": False, "error": "유효하지 않은 권한입니다."}
        now_iso = now_kst().isoformat()
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE users SET status = 'APPROVED', role = ?, approved_at = ? WHERE id = ?",
                (role, now_iso, user_id)
            )
            conn.commit()
            if cur.rowcount == 0:
                return {"ok": False, "error": "계정을 찾을 수 없습니다."}
        return {"ok": True}

    def reject_user(self, user_id: int) -> Dict[str, Any]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE users SET status = 'REJECTED' WHERE id = ? AND role != 'admin'", (user_id,))
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
            if cur.rowcount == 0:
                return {"ok": False, "error": "거절할 수 없는 계정입니다."}
        return {"ok": True}

    def _count_active_admins(self, conn) -> int:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'APPROVED'")
        return cur.fetchone()[0]

    def update_user_role(self, user_id: int, new_role: str) -> Dict[str, Any]:
        if new_role not in VALID_ROLES:
            return {"ok": False, "error": "유효하지 않은 권한입니다."}
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT role, status FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row:
                return {"ok": False, "error": "계정을 찾을 수 없습니다."}
            if row["role"] == "admin" and new_role != "admin" and self._count_active_admins(conn) <= 1:
                return {"ok": False, "error": "최소 1명의 활성 관리자 계정이 유지되어야 합니다."}
            cur.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, user_id))
            conn.commit()
        return {"ok": True}

    def update_user_status(self, user_id: int, new_status: str, actor_user_id: int) -> Dict[str, Any]:
        if new_status not in VALID_STATUSES:
            return {"ok": False, "error": "유효하지 않은 상태입니다."}
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT role, status FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row:
                return {"ok": False, "error": "계정을 찾을 수 없습니다."}
            if user_id == actor_user_id and new_status != "APPROVED":
                return {"ok": False, "error": "현재 로그인한 본인 계정은 정지할 수 없습니다."}
            if row["role"] == "admin" and new_status != "APPROVED" and self._count_active_admins(conn) <= 1:
                return {"ok": False, "error": "마지막 활성 관리자 계정은 정지할 수 없습니다."}

            cur.execute("UPDATE users SET status = ? WHERE id = ?", (new_status, user_id))
            if new_status != "APPROVED":
                cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
        return {"ok": True}

    def admin_reset_password(self, user_id: int, new_password: Optional[str] = None) -> Dict[str, Any]:
        """Resets password for any user (including admin self) and revokes all their sessions."""
        if new_password is not None:
            new_password = new_password.strip()
            if len(new_password) < 6:
                return {"ok": False, "error": "초기화 비밀번호는 6자 이상이어야 합니다."}
        else:
            new_password = secrets.token_urlsafe(9)

        pw_hash = hash_password(new_password)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT username FROM users WHERE id = ?", (user_id,))
            row = cur.fetchone()
            if not row:
                return {"ok": False, "error": "계정을 찾을 수 없습니다."}
            cur.execute("UPDATE users SET password_hash = ? WHERE id = ?", (pw_hash, user_id))
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
            return {"ok": True, "username": row["username"], "temp_password": new_password}

    def list_active_sessions(self, current_session_id: Optional[int] = None) -> List[Dict[str, Any]]:
        now_iso = now_kst().isoformat()
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            SELECT s.id, s.user_id, u.username, u.display_name, u.role, u.status,
                   s.created_at, s.last_seen_at, s.expires_at, s.absolute_expires_at,
                   s.ip_address, s.user_agent
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.is_revoked = 0 AND s.expires_at > ? AND s.absolute_expires_at > ?
            ORDER BY s.last_seen_at DESC
            """, (now_iso, now_iso))
            rows = []
            for r in cur.fetchall():
                d = dict(r)
                d["is_current"] = (r["id"] == current_session_id)
                rows.append(d)
            return rows

    def revoke_session_by_id(self, session_id: int) -> bool:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def revoke_all_user_sessions(self, user_id: int, suspend_user: bool = False, actor_user_id: Optional[int] = None) -> Dict[str, Any]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            if suspend_user:
                if actor_user_id is not None and user_id == actor_user_id:
                    return {"ok": False, "error": "본인 계정은 정지할 수 없습니다."}
                cur.execute("SELECT role FROM users WHERE id = ?", (user_id,))
                row = cur.fetchone()
                if not row:
                    return {"ok": False, "error": "계정을 찾을 수 없습니다."}
                if row["role"] == "admin" and self._count_active_admins(conn) <= 1:
                    return {"ok": False, "error": "마지막 활성 관리자는 정지할 수 없습니다."}
                cur.execute("UPDATE users SET status = 'SUSPENDED' WHERE id = ?", (user_id,))
            cur.execute("UPDATE sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
            revoked_count = cur.rowcount
            conn.commit()
        return {"ok": True, "revoked_count": revoked_count, "suspended": suspend_user}
