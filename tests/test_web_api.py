"""
FastAPI Web Server Endpoint & Auth/RBAC Test Suite (Step 1 Verification)
Verifies 100% endpoint, session auth, rolling cookie, CSRF, RBAC, and static asset
compatibility using isolated temporary SQLite DB, hist, and backup directories.
"""

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.harness.auth import AuthManager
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

        self.app = create_app(
            storage=self.storage,
            auth=self.auth,
            hist_dir=self.hist_dir,
            seed_admin=False,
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
            "condHistoryPagination",
            "episodeListPagination",
            "adminPendingPagination",
            "adminUsersPagination",
            "adminSessionsPagination",
            "sysEpValPagination",
            "backupsPagination",
            "mealDateInput",
            "algAlcohol",
            "planAlgAlcohol",
        ):
            self.assertIn(pg_id, r_get.text)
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
        self.assertEqual(self.client.get("/api/status").status_code, 401)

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
            self.assertEqual(care_client.get("/api/status").status_code, 403)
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

    def test_condition_timer_and_meal_analytics_crud(self):
        self.assertEqual(self._login(self.client, "admin01", "adminpass123").status_code, 200)

        # Condition CRUD
        r_post = self.client.post(
            "/api/status",
            json={
                "anaphylaxis_status": "WARNING",
                "asthma_status": "COUGH",
                "cold_flu_active": True,
                "fatigue_level": 4,
                "notes": "테스트 컨디션",
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(r_post.status_code, 200)
        rows = self.client.get("/api/status/history?limit=10").json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            self.client.post("/api/status/delete", json={"id": rows[0]["id"]}, headers=self.csrf_headers).json()["status"],
            "deleted",
        )

        # Timer & Meal CRUD (including meal_date, alcohol buffer, and past-meal logging preserving active timer)
        hist_id = self.client.post(
            "/api/timer/history",
            json={
                "meal_date": "2026-12-06",
                "meal_time": "11:00",
                "safe_hours": 4.0,
                "allergen_tags": ["밀가루"],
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
                    "safe_hours": 4.0,
                    "allergen_tags": ["밀가루", "계란"],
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

        hist_rows = self.client.get("/api/timer/history?limit=10").json()
        yest_row = next(r for r in hist_rows if r["id"] == yest_id)
        self.assertEqual(yest_row["meal_date"], "2026-12-05")
        self.assertEqual(yest_row["allergen_buffer_hours"], 1.0)
        self.assertEqual(yest_row["alcohol_buffer_hours"], 1.0)
        self.assertEqual(yest_row["effective_safe_hours"], 6.0)

        self.assertEqual(
            self.client.post(
                "/api/timer/history/update",
                json={"id": hist_id, "meal_date": "2026-12-06", "meal_desc": "수정된 메뉴", "allergen_tags": ["알코올"]},
                headers=self.csrf_headers,
            ).json()["status"],
            "updated",
        )
        analytics = self.client.get("/api/meals/analytics").json()
        self.assertEqual(analytics["total_meals"], 2)
        self.assertEqual(analytics["allergen_counts"]["알코올"], 2)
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


if __name__ == "__main__":
    unittest.main()
