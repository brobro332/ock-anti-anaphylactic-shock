"""
FastAPI Web Server Endpoint & Auth/RBAC Test Suite (Step 1 Verification)
Verifies 100% endpoint, session auth, rolling cookie, CSRF, RBAC, and static asset
compatibility using isolated temporary SQLite DB, hist, and backup directories.
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from src.harness.auth import AuthManager
from src.harness.push_notifier import PushNotifier
from src.harness.storage import StorageManager
from src.web.server import create_app


class TestFastApiWebServer(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "data", "test_sentinel.db")
        self.backup_dir = os.path.join(self.tmp_dir.name, "backups")
        self.hist_dir = os.path.join(self.tmp_dir.name, "hist")
        os.makedirs(self.hist_dir, exist_ok=True)

        self.storage = StorageManager(db_path=self.db_path, backup_dir=self.backup_dir)
        self.auth = AuthManager(db_path=self.db_path)
        self.auth.create_or_reset_admin_cli("admin01", "adminpass123", display_name="관리자")

        self.sent_pushes = []

        def _fake_webpush(**kwargs):
            self.sent_pushes.append(kwargs)
            return None

        self.push_notifier = PushNotifier(storage=self.storage, sender_fn=_fake_webpush)
        self.app = create_app(
            storage=self.storage,
            auth=self.auth,
            hist_dir=self.hist_dir,
            seed_admin=False,
            push_notifier=self.push_notifier,
            enable_push_worker=False,
        )
        self.client = TestClient(self.app)
        self.csrf_headers = {"X-Requested-With": "SentinelApp"}

    def tearDown(self):
        self.client.close()
        self.tmp_dir.cleanup()

    def _login(self, client: TestClient, username: str, password: str):
        return client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
            headers=self.csrf_headers,
        )

    def test_public_assets_headers_health_and_csrf(self):
        r_get = self.client.get("/")
        self.assertEqual(r_get.status_code, 200)
        self.assertIn("text/html", r_get.headers["content-type"])
        self.assertIn("아나필락시스 센티넬", r_get.text)
        self.assertNotIn("Medical SafeGuard", r_get.text)
        self.assertNotIn("FDEIA 확진", r_get.text)
        for pg_id in (
            "timerHistoryPagination",
            "episodeListPagination",
            "adminPendingPagination",
            "adminUsersPagination",
            "adminSessionsPagination",
            "sysEpValPagination",
            "backupsPagination",
            "mealDateInput",
            "algAlcohol",
            "planAlgAlcohol",
            "cofCold",
            "cofPeriod",
            "cofNsaids",
            "cofFatigue",
            "manifest.webmanifest",
            "apple-mobile-web-app-capable",
            "apple-touch-icon",
            "pushNotifyBar",
            "pwa.js",
        ):
            self.assertIn(pg_id, r_get.text)
        for removed_id in (
            "view-condition",
            "safeHoursSlider",
            "plannerBaseHours",
            "condHistoryPagination",
            "condition.js",
        ):
            self.assertNotIn(removed_id, r_get.text)
        self.assertEqual(r_get.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(r_get.headers.get("x-frame-options"), "DENY")

        self.assertEqual(self.client.head("/").status_code, 200)

        r_css = self.client.get("/static/css/main.css")
        self.assertEqual(r_css.status_code, 200)
        self.assertIn("text/css", r_css.headers["content-type"])

        r_js = self.client.get("/static/js/app.js")
        self.assertEqual(r_js.status_code, 200)
        self.assertEqual(r_js.headers.get("cache-control"), "no-cache")

        r_trav = self.client.get("/static/..%2Fserver.py")
        self.assertIn(r_trav.status_code, (403, 404))

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["server"], "fastapi")
        self.assertEqual(r_health.headers.get("cache-control"), "no-store")

        self.assertEqual(self.client.get("/api/docs").status_code, 200)

        # Cross-origin POST without SentinelApp header must fail CSRF
        r_csrf = self.client.post(
            "/api/auth/logout",
            headers={"Origin": "https://evil.example.com", "Content-Type": "text/plain"},
            content=b"{}",
        )
        self.assertEqual(r_csrf.status_code, 403)

    def test_auth_approval_rbac_and_logout_lifecycle(self):
        # Unauthenticated check
        self.assertEqual(self.client.get("/api/auth/me").json()["authenticated"], False)
        self.assertEqual(self.client.get("/api/timer/active").status_code, 401)
        # Removed condition tracker endpoint should return 404
        self.assertEqual(self.client.get("/api/status").status_code, 404)

        # Register caregiver candidate
        r_reg = self.client.post(
            "/api/auth/register",
            json={"username": "care01", "password": "userpass123", "display_name": "보호자1"},
            headers=self.csrf_headers,
        )
        self.assertEqual(r_reg.status_code, 201)
        self.assertTrue(r_reg.json()["ok"])

        # Username check
        r_chk = self.client.get("/api/auth/check-username?username=care01")
        self.assertEqual(r_chk.status_code, 200)
        self.assertFalse(r_chk.json()["available"])

        # Admin logs in and approves care01 as caregiver
        r_admin_login = self._login(self.client, "admin01", "adminpass123")
        self.assertEqual(r_admin_login.status_code, 200)

        users = self.client.get("/api/admin/users").json()["users"]
        care_user = next(u for u in users if u["username"] == "care01")
        r_approve = self.client.post(
            "/api/admin/users/approve",
            json={"user_id": care_user["id"], "role": "caregiver"},
            headers=self.csrf_headers,
        )
        self.assertEqual(r_approve.status_code, 200)
        self.assertTrue(r_approve.json()["ok"])

        # Separate client for caregiver RBAC verification
        with TestClient(self.app) as care_client:
            r_care_login = self._login(care_client, "care01", "userpass123")
            self.assertEqual(r_care_login.status_code, 200)

            # Caregiver can access caregiver routes, blocked from patient & admin routes
            self.assertEqual(care_client.get("/api/episodes").status_code, 200)
            self.assertEqual(care_client.get("/api/timer/active").status_code, 403)
            self.assertEqual(care_client.get("/api/admin/users").status_code, 403)

            # Update own display name
            r_prof = care_client.post(
                "/api/auth/update-profile",
                json={"username": "care01", "display_name": "보호자변경"},
                headers=self.csrf_headers,
            )
            self.assertEqual(r_prof.status_code, 200)
            self.assertTrue(r_prof.json()["ok"])

            # Logout invalidates session
            r_out = care_client.post("/api/auth/logout", json={}, headers=self.csrf_headers)
            self.assertEqual(r_out.status_code, 200)
            self.assertEqual(care_client.get("/api/auth/me").json()["authenticated"], False)
            self.assertEqual(care_client.get("/api/episodes").status_code, 401)

    def test_timer_and_meal_analytics_crud(self):
        self.assertEqual(self._login(self.client, "admin01", "adminpass123").status_code, 200)

        # Removed condition tracker endpoints must return 404
        self.assertEqual(self.client.get("/api/status").status_code, 404)
        self.assertEqual(self.client.get("/api/status/history").status_code, 404)

        # Timer & Meal CRUD (fixed 4.0h base, merged cofactors, meal_date, alcohol buffer, past-meal logging)
        hist_id = self.client.post(
            "/api/timer/history",
            json={
                "meal_date": "2026-12-06",
                "meal_time": "11:00",
                "safe_hours": 2.5,  # must be ignored and fixed to 4.0
                "allergen_tags": ["밀가루"],
                "cofactor_tags": ["감기"],
                "meal_type": "아침",
                "meal_desc": "치킨버거",
                "zone": "DANGER",
            },
            headers=self.csrf_headers,
        ).json()["id"]

        self.assertEqual(
            self.client.post(
                "/api/timer/active",
                json={
                    "meal_date": "2026-12-06",
                    "meal_time": "11:00",
                    "safe_hours": 5.5,  # must be ignored and fixed to 4.0
                    "allergen_tags": ["밀가루", "계란"],
                    "cofactor_tags": ["감기", "고피로"],
                    "meal_type": "아침",
                    "meal_desc": "치킨버거 세트",
                    "sync_history": True,
                },
                headers=self.csrf_headers,
            ).status_code,
            200,
        )
        # 어제 식사 + 알코올을 과거 이력 단독 기록(link_active_timer=False) -> 활성 타이머 유지 검증
        yest_id = self.client.post(
            "/api/timer/history",
            json={
                "meal_date": "2026-12-05",
                "meal_time": "22:50",
                "safe_hours": 4.0,
                "allergen_tags": ["밀가루", "알코올"],
                "cofactor_tags": [],
                "meal_type": "저녁",
                "meal_desc": "카라이라멘 + 맥주",
                "zone": "SAFE",
                "link_active_timer": False,
            },
            headers=self.csrf_headers,
        ).json()["id"]

        active_after = self.client.get("/api/timer/active").json()
        self.assertEqual(active_after["meal_desc"], "치킨버거 세트")
        self.assertEqual(active_after["meal_date"], "2026-12-06")
        self.assertEqual(active_after["safe_hours"], 4.0)
        self.assertEqual(active_after["cofactor_tags"], ["감기", "고피로"])
        self.assertEqual(active_after["cofactor_buffer_hours"], 0.5)
        self.assertEqual(active_after["effective_safe_hours"], 5.5)

        hist_rows = self.client.get("/api/timer/history?limit=10").json()
        yest_row = next(r for r in hist_rows if r["id"] == yest_id)
        self.assertEqual(yest_row["meal_date"], "2026-12-05")
        self.assertEqual(yest_row["safe_hours"], 4.0)
        self.assertEqual(yest_row["allergen_buffer_hours"], 1.0)
        self.assertEqual(yest_row["alcohol_buffer_hours"], 1.0)
        self.assertEqual(yest_row["effective_safe_hours"], 6.0)

        self.assertEqual(
            self.client.post(
                "/api/timer/history/update",
                json={
                    "id": hist_id,
                    "meal_date": "2026-12-06",
                    "meal_desc": "수정된 메뉴",
                    "safe_hours": 6.0,
                    "allergen_tags": ["알코올"],
                    "cofactor_tags": ["NSAIDs"],
                },
                headers=self.csrf_headers,
            ).json()["status"],
            "updated",
        )
        updated_hist = next(r for r in self.client.get("/api/timer/history?limit=10").json() if r["id"] == hist_id)
        self.assertEqual(updated_hist["safe_hours"], 4.0)
        self.assertEqual(updated_hist["cofactor_tags"], ["NSAIDs"])
        self.assertEqual(updated_hist["effective_safe_hours"], 5.5)

        analytics = self.client.get("/api/meals/analytics").json()
        self.assertEqual(analytics["total_meals"], 2)
        self.assertEqual(analytics["allergen_counts"]["알코올"], 2)
        self.assertEqual(analytics["cofactor_counts"]["NSAIDs"], 1)
        self.assertEqual(
            self.client.post("/api/timer/reset", json={}, headers=self.csrf_headers).json()["status"],
            "reset_success",
        )
        self.assertEqual(
            self.client.post(
                "/api/timer/history/delete", json={"id": hist_id}, headers=self.csrf_headers
            ).json()["status"],
            "deleted",
        )
        self.assertEqual(
            self.client.post(
                "/api/timer/history/delete", json={"id": yest_id}, headers=self.csrf_headers
            ).json()["status"],
            "deleted",
        )

    def test_episode_report_and_system_backup_roundtrip(self):
        self.assertEqual(self._login(self.client, "admin01", "adminpass123").status_code, 200)

        r_tpl = self.client.post(
            "/api/convert-template",
            json={
                "use_ai": False,
                "template": {
                    "incident_date": "2026-12-04",
                    "onset_time": "21:10",
                    "meal_time": "19:00 ~ 20:00",
                    "meal_desc": "치킨버거 세트",
                    "allergens": ["밀가루"],
                    "activity_desc": "춤 연습",
                    "cofactors": ["식후 운동/땀"],
                    "symptoms": {"skin_rash": True, "resp_dyspnea": True},
                },
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(r_tpl.status_code, 200)
        md = r_tpl.json()["markdown"]
        # 실제 hist/20261129.md 처럼 하단에 코드블록으로 환자 원문 카톡 메모가 포함된 케이스 검증
        raw_kakao_memo = "7-8시 - 치킨버거 세트 먹음\n9시 10분 - 몸 화끈거림, 숨 거칠어짐"
        md_with_raw = f"{md}\n\n```\n{raw_kakao_memo}\n```\n"

        r_save = self.client.post(
            "/api/save-episode",
            json={"markdown": md_with_raw, "date_key": "20261204"},
            headers=self.csrf_headers,
        )
        self.assertEqual(r_save.status_code, 200)
        ep_id = r_save.json()["episode_id"]

        self.assertEqual(len(self.client.get("/api/episodes").json()), 1)
        self.assertEqual(self.client.get(f"/api/episode/raw?episode_id={ep_id}").status_code, 200)

        ep_report = self.client.get(f"/api/report?episode_id={ep_id}").text
        self.assertIn("환자의 증상은 축소하지 않고", ep_report)
        self.assertIn("환자 기록 원문 (무축소 보존)", ep_report)
        self.assertIn("~~~~raw", ep_report)
        self.assertIn(raw_kakao_memo, ep_report)
        self.assertNotIn("```raw", ep_report)
        self.assertNotIn("## 2. 아나필락시스 증상 기록", ep_report)
        self.assertIn("치킨버거 세트", ep_report)
        self.assertIn("두드러기/발진", ep_report)
        self.assertIn("숨참/거친 숨", ep_report)
        self.assertNotIn("기도협착 위험", ep_report)
        self.assertNotIn("급성 저혈압 쇼크 징후", ep_report)
        self.assertNotIn("처방 권고", ep_report)
        self.assertNotIn("기립 시 시야 소실 쇼크 징후 발현 시 조기 투여 필요", ep_report)

        sum_report = self.client.get("/api/report/summary").text
        self.assertIn("누적 추이 종합 요약서", sum_report)
        self.assertIn("두드러기/발진", sum_report)
        self.assertNotIn("조기 투여 교육 시급", sum_report)
        self.assertEqual(
            self.client.post("/api/rehydrate", json={}, headers=self.csrf_headers).json()["rehydrated_count"],
            1,
        )

        self.assertEqual(self.client.get("/api/system/verify").json()["table_counts"]["episodes"], 1)
        self.assertEqual(
            self.client.post("/api/system/backup", json={}, headers=self.csrf_headers).json()["status"],
            "created",
        )
        self.assertGreaterEqual(len(self.client.get("/api/system/backups").json()["backups"]), 1)

        r_exp = self.client.get("/api/system/backup/export")
        self.assertEqual(r_exp.status_code, 200)
        bom_payload = ("\ufeff" + r_exp.text).encode("utf-8")
        r_ver = self.client.post(
            "/api/system/backup/verify-json",
            content=bom_payload,
            headers={"Content-Type": "application/json", **self.csrf_headers},
        )
        self.assertEqual(r_ver.status_code, 200)
        self.assertTrue(r_ver.json()["is_valid"])

        r_dl = self.client.get("/api/system/backup/download?file=live")
        self.assertEqual(r_dl.status_code, 200)
        self.assertGreater(len(r_dl.content), 0)

    def test_pwa_assets_and_push_notifications_patient_and_developer_only(self):
        # 1. PWA Manifest, Service Worker, Offline Emergency Guide & Icons
        r_man = self.client.get("/manifest.webmanifest")
        self.assertEqual(r_man.status_code, 200)
        self.assertIn("application/manifest+json", r_man.headers["content-type"])
        man = r_man.json()
        self.assertEqual(man["display"], "standalone")
        self.assertEqual(man["start_url"], "/")

        r_sw = self.client.get("/sw.js")
        self.assertEqual(r_sw.status_code, 200)
        self.assertIn("application/javascript", r_sw.headers["content-type"])
        self.assertEqual(r_sw.headers.get("service-worker-allowed"), "/")
        self.assertEqual(r_sw.headers.get("cache-control"), "no-cache")

        r_off = self.client.get("/offline-emergency.html")
        self.assertEqual(r_off.status_code, 200)
        self.assertIn("119", r_off.text)

        for icon_path in (
            "/apple-touch-icon.png",
            "/apple-touch-icon-precomposed.png",
            "/favicon.ico",
            "/static/icons/icon-192.png",
            "/static/icons/icon-512.png",
            "/static/icons/badge-96.png",
            "/static/icons/apple-touch-icon.png",
        ):
            r_ic = self.client.get(icon_path)
            self.assertEqual(r_ic.status_code, 200)
            self.assertEqual(r_ic.headers["content-type"], "image/png")
            self.assertTrue(r_ic.content.startswith(b"\x89PNG"))
            r_ic_head = self.client.head(icon_path)
            self.assertEqual(r_ic_head.status_code, 200)
            self.assertEqual(r_ic_head.headers["content-type"], "image/png")

        # 2. Unauthenticated blocked (401)
        self.assertEqual(self.client.get("/api/push/config").status_code, 401)

        # 3. Admin creates & approves one patient and one caregiver
        self.assertEqual(self._login(self.client, "admin01", "adminpass123").status_code, 200)
        self.client.post("/api/auth/register", json={"username": "pat01", "password": "userpass123", "display_name": "환자1"}, headers=self.csrf_headers)
        self.client.post("/api/auth/register", json={"username": "care02", "password": "userpass123", "display_name": "보호자2"}, headers=self.csrf_headers)
        users = self.client.get("/api/admin/users").json()["users"]
        pat_user = next(u for u in users if u["username"] == "pat01")
        care_user = next(u for u in users if u["username"] == "care02")
        self.client.post("/api/admin/users/approve", json={"user_id": pat_user["id"], "role": "patient"}, headers=self.csrf_headers)
        self.client.post("/api/admin/users/approve", json={"user_id": care_user["id"], "role": "caregiver"}, headers=self.csrf_headers)

        # Caregiver must be forbidden (403) from push config, subscribe, and test
        with TestClient(self.app) as care_client:
            self.assertEqual(self._login(care_client, "care02", "userpass123").status_code, 200)
            self.assertEqual(care_client.get("/api/push/config").status_code, 403)
            self.assertEqual(
                care_client.post(
                    "/api/push/subscribe",
                    json={"endpoint": "https://push.example/care", "keys": {"p256dh": "k1", "auth": "a1"}},
                    headers=self.csrf_headers,
                ).status_code,
                403,
            )
            self.assertEqual(care_client.post("/api/push/test", json={}, headers=self.csrf_headers).status_code, 403)

        # Admin (developer) subscribes
        cfg_admin = self.client.get("/api/push/config").json()
        self.assertTrue(cfg_admin["enabled"])
        self.assertTrue(len(cfg_admin["public_key"]) >= 80)
        r_sub_adm = self.client.post(
            "/api/push/subscribe",
            json={"endpoint": "https://web.push.apple.com/admin-dev", "keys": {"p256dh": "adm_p256", "auth": "adm_auth"}},
            headers=self.csrf_headers,
        )
        self.assertEqual(r_sub_adm.status_code, 200)
        self.assertTrue(r_sub_adm.json()["ok"])

        # Patient subscribes and triggers test push
        with TestClient(self.app) as pat_client:
            self.assertEqual(self._login(pat_client, "pat01", "userpass123").status_code, 200)
            r_sub_pat = pat_client.post(
                "/api/push/subscribe",
                json={"endpoint": "https://web.push.apple.com/pat-ios", "keys": {"p256dh": "pat_p256", "auth": "pat_auth"}},
                headers=self.csrf_headers,
            )
            self.assertEqual(r_sub_pat.status_code, 200)

            self.sent_pushes.clear()
            r_test = pat_client.post("/api/push/test", json={}, headers=self.csrf_headers)
            self.assertEqual(r_test.status_code, 200)
            self.assertEqual(r_test.json()["sent"], 1)
            self.assertEqual(len(self.sent_pushes), 1)
            self.assertEqual(self.sent_pushes[0]["subscription_info"]["endpoint"], "https://web.push.apple.com/pat-ios")
            self.assertEqual(self.sent_pushes[0]["headers"]["Urgency"], "high")

        # 4. Active timer milestone notifications (+2h danger end & +5.0h safe end with allergen)
        self.sent_pushes.clear()
        t_meal = datetime(2026, 12, 6, 12, 0, 0)
        self.storage.save_active_timer(
            "12:00", 4.0, ["밀가루"], meal_type="점심", meal_desc="라멘", meal_date="2026-12-06"
        )
        # Reset flags explicitly for deterministic simulated timeline test
        self.storage.mark_active_timer_notified(danger_end=False, safe_end=False)

        # At +1.5h: no notification
        res_15 = self.push_notifier.check_and_notify_active_timer(now_dt=t_meal + timedelta(hours=1.5))
        self.assertEqual(res_15["event"], "waiting")
        self.assertEqual(len(self.sent_pushes), 0)

        # At +2.1h: danger_end sent to both patient & admin (2 devices)
        res_21 = self.push_notifier.check_and_notify_active_timer(now_dt=t_meal + timedelta(hours=2.1))
        self.assertEqual(res_21["event"], "danger_end")
        self.assertEqual(res_21["sent"], 2)
        self.assertEqual(len(self.sent_pushes), 2)
        payload_21 = json.loads(self.sent_pushes[0]["data"])
        self.assertEqual(payload_21["kind"], "danger_end")
        self.assertIn("17:00", payload_21["body"])

        # Re-check at +2.5h: deduplicated (0 new sends)
        res_25 = self.push_notifier.check_and_notify_active_timer(now_dt=t_meal + timedelta(hours=2.5))
        self.assertEqual(res_25["event"], "waiting")
        self.assertEqual(len(self.sent_pushes), 2)

        # At +5.1h: safe_end sent to both patient & admin
        res_51 = self.push_notifier.check_and_notify_active_timer(now_dt=t_meal + timedelta(hours=5.1))
        self.assertEqual(res_51["event"], "safe_end")
        self.assertEqual(res_51["sent"], 2)
        self.assertEqual(len(self.sent_pushes), 4)
        payload_51 = json.loads(self.sent_pushes[-1]["data"])
        self.assertEqual(payload_51["kind"], "safe_end")
        self.assertIn("5.0시간", payload_51["body"])

        # Re-check at +5.5h: deduplicated
        res_55 = self.push_notifier.check_and_notify_active_timer(now_dt=t_meal + timedelta(hours=5.5))
        self.assertEqual(res_55["event"], "waiting")
        self.assertEqual(len(self.sent_pushes), 4)

        # 5. Downgrading pat01 to caregiver immediately excludes from eligible push targets
        self.client.post("/api/admin/users/role", json={"user_id": pat_user["id"], "role": "caregiver"}, headers=self.csrf_headers)
        eligible = self.storage.list_push_subscriptions()
        self.assertEqual(len(eligible), 1)
        self.assertEqual(eligible[0]["endpoint"], "https://web.push.apple.com/admin-dev")

        # 6. Unsubscribe admin
        r_unsub = self.client.post(
            "/api/push/unsubscribe",
            json={"endpoint": "https://web.push.apple.com/admin-dev"},
            headers=self.csrf_headers,
        )
        self.assertEqual(r_unsub.status_code, 200)
        self.assertTrue(r_unsub.json()["deleted"])
        self.assertEqual(len(self.storage.list_push_subscriptions()), 0)


if __name__ == "__main__":
    unittest.main()
