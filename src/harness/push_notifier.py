"""
PWA Web Push Notification Engine (VAPID / RFC 8291 & RFC 8292)
- Supports iOS Safari 16.4+ (Home Screen PWA), Android Chrome, and Desktop browsers.
- Restricts timer push notifications strictly to approved 'patient' and 'admin' accounts.
- Auto-generates and persists an EC P-256 VAPID keypair in SQLite if not set in .env.
- Evaluates the active post-meal safety timer and dispatches deduplicated alerts at:
  1) +2.0h Danger Window End (CAUTION transition)
  2) Target Effective Safe Time Reached (SAFE transition)
"""

import base64
import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from .models import now_kst
from .storage import StorageManager

logger = logging.getLogger("sentinel.push")

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush

    WEBPUSH_AVAILABLE = True
except Exception:
    serialization = None
    ec = None
    Vapid = None
    WebPushException = Exception
    webpush = None
    WEBPUSH_AVAILABLE = False


DEFAULT_VAPID_SUBJECT = "mailto:sentinel@datt-prd.xyz"
ELIGIBLE_PUSH_ROLES = ("patient", "admin")


def _extract_uncompressed_public_key_b64(public_key_obj: Any) -> str:
    """Returns 65-byte uncompressed X9.62 EC point as URL-safe Base64 without padding."""
    raw = public_key_obj.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def generate_vapid_keypair() -> Tuple[str, str]:
    """Generates a fresh EC P-256 VAPID keypair: (public_key_b64url, private_key_pem)."""
    if not WEBPUSH_AVAILABLE:
        raise RuntimeError("pywebpush/cryptography 패키지가 설치되어 있지 않습니다.")
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_b64 = _extract_uncompressed_public_key_b64(private_key.public_key())
    return public_b64, private_pem


class PushNotifier:
    """Manages VAPID credentials, subscription delivery, and active timer push checks."""

    def __init__(
        self,
        storage: StorageManager,
        sender_fn: Optional[Callable[..., Any]] = None,
    ):
        self.storage = storage
        self._sender_fn = sender_fn or webpush

    def is_available(self) -> bool:
        return WEBPUSH_AVAILABLE or (self._sender_fn is not None and self._sender_fn is not webpush)

    def _resolve_vapid_credentials(self) -> Optional[Dict[str, Any]]:
        """
        Resolves VAPID credentials in priority order:
        1) .env / environment variables (VAPID_PUBLIC_KEY + VAPID_PRIVATE_KEY)
        2) SQLite persisted push_vapid_config (auto-generated on first use)
        """
        if not WEBPUSH_AVAILABLE:
            return None

        env_pub = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
        env_priv = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
        env_sub = os.environ.get("VAPID_SUBJECT", "").strip() or DEFAULT_VAPID_SUBJECT

        if env_pub and env_priv:
            if "BEGIN " in env_priv:
                vapid_obj = Vapid.from_pem(env_priv.replace("\\n", "\n").encode("utf-8"))
            else:
                vapid_obj = Vapid.from_string(env_priv)
            return {
                "public_key": env_pub,
                "vapid": vapid_obj,
                "subject": env_sub,
            }

        cfg = self.storage.get_push_vapid_config()
        if not cfg:
            pub_b64, priv_pem = generate_vapid_keypair()
            self.storage.save_push_vapid_config(pub_b64, priv_pem, env_sub)
            cfg = {"public_key": pub_b64, "private_key_pem": priv_pem, "subject": env_sub}

        vapid_obj = Vapid.from_pem(cfg["private_key_pem"].encode("utf-8"))
        return {
            "public_key": cfg["public_key"],
            "vapid": vapid_obj,
            "subject": cfg.get("subject") or env_sub,
        }

    def get_public_key(self) -> Optional[str]:
        creds = self._resolve_vapid_credentials()
        return creds["public_key"] if creds else None

    def get_config_summary(self, user_id: int) -> Dict[str, Any]:
        creds = self._resolve_vapid_credentials()
        user_subs = self.storage.list_push_subscriptions(user_id=user_id, allowed_roles=ELIGIBLE_PUSH_ROLES)
        all_subs = self.storage.list_push_subscriptions(allowed_roles=ELIGIBLE_PUSH_ROLES)
        return {
            "enabled": creds is not None,
            "public_key": creds["public_key"] if creds else None,
            "user_subscription_count": len(user_subs),
            "total_eligible_subscriptions": len(all_subs),
            "allowed_roles": list(ELIGIBLE_PUSH_ROLES),
            "reason": None if creds is not None else "서버에 pywebpush 패키지가 설치되어 있지 않습니다.",
        }

    def send_to_subscription(self, sub: Dict[str, Any], payload: Dict[str, Any]) -> Tuple[bool, str]:
        """Dispatches a single Web Push message and auto-prunes expired (404/410) endpoints."""
        creds = self._resolve_vapid_credentials()
        if not creds and self._sender_fn is webpush:
            return False, "pywebpush unavailable"

        subscription_info = {
            "endpoint": sub["endpoint"],
            "keys": {
                "p256dh": sub["keys"]["p256dh"],
                "auth": sub["keys"]["auth"],
            },
        }
        try:
            self._sender_fn(
                subscription_info=subscription_info,
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=creds["vapid"] if creds else "mock-vapid",
                vapid_claims={"sub": creds["subject"] if creds else DEFAULT_VAPID_SUBJECT},
                ttl=3600,
                headers={"Urgency": "high"},
                timeout=10,
            )
            return True, "sent"
        except WebPushException as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code in (404, 410):
                self.storage.delete_push_subscription(sub["endpoint"])
                return False, f"expired_{status_code}_deleted"
            logger.warning("WebPush delivery failed (%s): %s", status_code, exc)
            return False, f"webpush_error_{status_code or 'unknown'}"
        except Exception as exc:
            logger.warning("WebPush unexpected error: %s", exc)
            return False, str(exc)

    def broadcast_to_eligible_devices(
        self,
        payload: Dict[str, Any],
        user_id: Optional[int] = None,
        endpoint_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        subs = self.storage.list_push_subscriptions(user_id=user_id, allowed_roles=ELIGIBLE_PUSH_ROLES)
        if endpoint_filter:
            subs = [s for s in subs if s["endpoint"] == endpoint_filter]

        sent = 0
        failed = 0
        details: List[str] = []
        for sub in subs:
            ok, msg = self.send_to_subscription(sub, payload)
            if ok:
                sent += 1
            else:
                failed += 1
                details.append(msg)
        return {
            "ok": sent > 0 or len(subs) == 0,
            "target_count": len(subs),
            "sent": sent,
            "failed": failed,
            "details": details,
        }

    def send_test_notification(
        self,
        user_id: int,
        endpoint: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {
            "title": "아나필락시스 센티넬 알림 테스트",
            "body": "식후 안전 타이머 백그라운드 푸시 알림이 정상 연결되었습니다. (2시간 극위험 종료 및 목표 완료 시각에 자동 발송)",
            "tag": "sentinel-push-test",
            "url": "/",
            "kind": "test",
        }
        return self.broadcast_to_eligible_devices(payload, user_id=user_id, endpoint_filter=endpoint)

    @staticmethod
    def _parse_active_meal_datetime(active: Dict[str, Any], ref_dt: datetime) -> Optional[datetime]:
        meal_time = active.get("meal_time")
        meal_date = active.get("meal_date")
        hm = StorageManager._parse_hhmm(meal_time)
        if hm is None:
            return None
        resolved_date = StorageManager._resolve_meal_date(meal_time, meal_date, reference_dt=ref_dt)
        try:
            return datetime.strptime(resolved_date, "%Y-%m-%d").replace(
                hour=hm[0], minute=hm[1], second=0, microsecond=0
            )
        except ValueError:
            return None

    def check_and_notify_active_timer(self, now_dt: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Inspects the active post-meal safety timer and sends push alerts once per milestone:
        - Milestone 1: elapsed >= 2.0h (DANGER -> CAUTION)
        - Milestone 2: elapsed >= effective_safe_hours (CAUTION -> SAFE)
        """
        ref = now_dt or now_kst()
        active = self.storage.get_active_timer()
        if not active or not active.get("is_active"):
            return {"event": "none", "sent": 0}

        meal_dt = self._parse_active_meal_datetime(active, ref)
        if meal_dt is None:
            return {"event": "invalid_meal_time", "sent": 0}

        eff_hours = float(active.get("effective_safe_hours") or StorageManager.FIXED_BASE_SAFE_HOURS)
        elapsed_hours = (ref - meal_dt).total_seconds() / 3600.0
        meal_type = active.get("meal_type") or "식사"
        meal_desc = (active.get("meal_desc") or "").strip()
        meal_label = f"[{meal_type}] {meal_desc}" if meal_desc else f"[{meal_type}]"

        # 1) 목표 안전 시간 도달 (SAFE)
        if elapsed_hours >= eff_hours and not active.get("notified_safe_end"):
            self.storage.mark_active_timer_notified(danger_end=True, safe_end=True)
            payload = {
                "title": "식후 안전 시간 완료 (SAFE)",
                "body": f"{meal_label} 후 {eff_hours:.1f}시간이 지났습니다. 이제 정상 활동이 가능합니다.",
                "tag": "sentinel-timer-safe",
                "url": "/",
                "kind": "safe_end",
            }
            res = self.broadcast_to_eligible_devices(payload)
            return {"event": "safe_end", **res}

        # 2) 극위험 2시간 종료 (CAUTION)
        if 2.0 <= elapsed_hours < eff_hours and not active.get("notified_danger_end"):
            self.storage.mark_active_timer_notified(danger_end=True)
            target_dt = meal_dt + timedelta(hours=eff_hours)
            target_str = target_dt.strftime("%H:%M")
            payload = {
                "title": "극위험 구간(2시간) 종료 - 운동 주의",
                "body": f"{meal_label} 소화 초기 2시간이 지났습니다. 목표 안전 시각({target_str}, 총 {eff_hours:.1f}h)까지는 격한 운동을 피해 주세요.",
                "tag": "sentinel-timer-danger-end",
                "url": "/",
                "kind": "danger_end",
            }
            res = self.broadcast_to_eligible_devices(payload)
            return {"event": "danger_end", **res}

        return {"event": "waiting", "elapsed_hours": round(elapsed_hours, 2), "sent": 0}
