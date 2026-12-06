"""
Automated Test Suite for Anaphylaxis Sentinel Harness
Validates parser accuracy, WAO diagnostic logic, storage persistence,
100% rehydration disaster recovery, safety timer zones, and medical reporting.
"""

import unittest
import os
import shutil
from datetime import datetime, timedelta

from src.harness.parser import HistParser
from src.harness.validator import ClinicalValidator
from src.harness.storage import StorageManager
from src.harness.safety_timer import SafetyTimerCalculator, SafetyZone
from src.harness.analyzer import CausalAnalyzer
from src.harness.reporter import MedicalReporter
from src.harness.gemini_converter import ClinicalMemoConverter
from src.harness.auth import AuthManager, can_access_mode


class TestAnaphylaxisHarness(unittest.TestCase):
    def setUp(self):
        self.test_db = "data/test_sentinel.db"
        self.test_backup = "backups/test_backups"
        self.storage = StorageManager(db_path=self.test_db, backup_dir=self.test_backup)

    def tearDown(self):
        # 테스트 완료 후 테스트용 DB 및 백업 폴더 정리
        if os.path.exists(self.test_db):
            os.remove(self.test_db)
        if os.path.exists(self.test_backup):
            shutil.rmtree(self.test_backup)

    def test_parse_and_validate_real_episode(self):
        """실제 20261129_hist 파일 파싱 및 임상 진단 로직 검증"""
        file_path = "hist/20261129.md"
        self.assertTrue(os.path.exists(file_path), "hist/20261129.md 파일이 존재해야 합니다.")

        profile, episode = HistParser.parse_file(file_path)

        # 프로필 검증
        self.assertEqual(profile.total_ige, 1700.0)
        self.assertIn("밀가루", profile.known_allergens)
        self.assertIn("새우(갑각류)", profile.known_allergens)

        # 에피소드 검증
        self.assertIn("2026년 11월 29일", episode.incident_date)
        self.assertEqual(episode.onset_time, "21:10")
        self.assertIn("버거킹", episode.suspected_triggers)
        self.assertIn("춤", episode.cofactors)

        # 증상 검증
        s = episode.symptoms
        self.assertTrue(s.skin_rash)
        self.assertTrue(s.skin_pruritus)
        self.assertTrue(s.resp_dyspnea)
        self.assertTrue(s.card_visual_loss)
        self.assertTrue(s.card_syncope)
        self.assertFalse(s.gi_pain)

        # 계통별 침범 수 검증
        self.assertEqual(s.affected_organ_count, 3, "피부, 호흡기, 심혈관 3개 장기 침범이어야 합니다.")
        self.assertTrue(s.is_anaphylaxis_suspected)

        # 임상 검증기 실행
        val_res = ClinicalValidator.validate_episode(episode, profile)
        self.assertTrue(val_res.is_valid)
        self.assertTrue(val_res.diagnostic_summary["wao_anaphylaxis_criteria_met"])
        self.assertIn("심혈관/신경", val_res.diagnostic_summary["affected_organ_systems"])

        # 치명적 징후(시야 소실) 및 에피네프린 미사용 경고 확인
        alert_texts = " ".join(val_res.clinical_alerts)
        self.assertIn("저혈압 쇼크", alert_texts)
        self.assertIn("에피네프린 자가주사제", alert_texts)

    def test_storage_persistence_and_rehydrate(self):
        """SQLite 저장 및 DB 삭제 후 마크다운 파일로부터 100% 원상 복구 검증"""
        file_path = "hist/20261129.md"
        profile, episode = HistParser.parse_file(file_path)
        self.storage.save_patient_profile(profile)
        self.storage.save_episode(episode)

        # DB에서 읽어오기
        loaded = self.storage.get_episode(episode.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.onset_time, "21:10")
        self.assertEqual(loaded.symptoms.affected_organ_count, 3)

        # DB 손상/삭제 시뮬레이션
        os.remove(self.test_db)
        self.assertFalse(os.path.exists(self.test_db))

        # Rehydrate (재해 복구)
        new_storage = StorageManager(db_path=self.test_db, backup_dir=self.test_backup)
        count = new_storage.rehydrate_from_markdown_directory("hist")
        self.assertGreaterEqual(count, 1)

        # 복구 확인
        rehydrated = new_storage.get_episode(episode.id)
        self.assertIsNotNone(rehydrated)
        self.assertEqual(rehydrated.id, episode.id)

    def test_safety_timer_zones(self):
        """식후 운동 안전 타이머 구간 계산 검증"""
        now = datetime.now()

        # 1. 식사 후 1시간 경과 -> DANGER (0~2시간)
        meal_1h_ago = now - timedelta(hours=1)
        res_danger = SafetyTimerCalculator.calculate_status(meal_1h_ago, now, safe_hours=4.0)
        self.assertEqual(res_danger["current_zone"], SafetyZone.DANGER.name)
        self.assertFalse(res_danger["is_exercise_safe"])

        # 2. 식사 후 3시간 경과 -> CAUTION (2~4시간)
        meal_3h_ago = now - timedelta(hours=3)
        res_caution = SafetyTimerCalculator.calculate_status(meal_3h_ago, now, safe_hours=4.0)
        self.assertEqual(res_caution["current_zone"], SafetyZone.CAUTION.name)
        self.assertFalse(res_caution["is_exercise_safe"])

        # 3. 식사 후 5시간 경과 -> SAFE (4시간 이상)
        meal_5h_ago = now - timedelta(hours=5)
        res_safe = SafetyTimerCalculator.calculate_status(meal_5h_ago, now, safe_hours=4.0)
        self.assertEqual(res_safe["current_zone"], SafetyZone.SAFE.name)
        self.assertTrue(res_safe["is_exercise_safe"])

        # 4. 알레르겐 버퍼 연장 검증 (밀가루 포함 시 +1시간 추가되어 4시간 경과해도 여전히 CAUTION)
        meal_4h_ago = now - timedelta(hours=4.2)
        res_buff = SafetyTimerCalculator.calculate_status(
            meal_4h_ago, now, safe_hours=4.0, allergen_tags=["밀가루"]
        )
        self.assertEqual(res_buff["current_zone"], SafetyZone.CAUTION.name)
        self.assertEqual(res_buff["effective_safe_hours"], 5.0)

    def test_causal_analysis_and_doctor_report(self):
        """인과관계 분석 및 의사용 리포트 생성 검증"""
        file_path = "hist/20261129.md"
        profile, episode = HistParser.parse_file(file_path)

        # 분석기
        analysis = CausalAnalyzer.analyze_episodes([episode])
        self.assertEqual(analysis["total_episodes"], 1)
        self.assertIn("밀가루", analysis["allergen_frequency"])

        # 의사용 리포트 (증상 무축소 + 과장 없는 중립 표현 검증)
        report = MedicalReporter.generate_markdown_report(episode, profile)
        self.assertIn("아나필락시스 및 FDEIA 경과 요약 보고서", report)
        self.assertIn("1700.0", report)
        self.assertIn("기립 시 시야 소실/흐림", report)
        self.assertIn("2개 이상 계통 증상 보고", report)
        self.assertIn("환자의 증상은 축소하지 않고", report)
        self.assertNotIn("기도협착 위험", report)
        self.assertNotIn("처방 권고", report)

    def test_timer_target_time_and_meal_edit(self):
        """목표 완료 시각 계산 및 타이머 등록 후 식단 수정 동기화 검증"""
        now = datetime(2026, 12, 2, 20, 0, 0)
        meal_time = datetime(2026, 12, 2, 19, 0, 0)
        res = SafetyTimerCalculator.calculate_status(meal_time, now, safe_hours=4.0, allergen_tags=["밀가루"])
        self.assertEqual(res["danger_end_time_formatted"], "21:00")
        self.assertEqual(res["target_safe_time_formatted"], "00:00")

        # 활성 타이머 + 이력 등록 후 식단 수정
        self.storage.save_active_timer("19:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="치킨버거")
        hist_id = self.storage.log_timer_history("19:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="치킨버거")
        updated = self.storage.update_timer_history(
            hist_id, meal_type="저녁", meal_desc="버거킹 치킨버거 세트", allergen_tags=["밀가루", "계란"]
        )
        self.assertTrue(updated)
        active = self.storage.get_active_timer()
        self.assertEqual(active["meal_desc"], "버거킹 치킨버거 세트")
        self.assertIn("계란", active["allergen_tags"])

    def test_meal_analytics_and_longitudinal_report(self):
        """타이머 병합 보조인자, 식단 분석 및 의사용 추이 종합 보고서 검증"""
        self.storage.log_timer_history(
            "19:30", 4.0, ["밀가루"], meal_type="저녁", meal_desc="버거킹 치킨버거", cofactor_tags=["감기", "고피로"]
        )
        self.storage.log_timer_history("12:30", 4.0, [], meal_type="점심", meal_desc="된장찌개", cofactor_tags=[])

        sample_md = """## 1. 기본 의료 프로필 (고정 정보)
* **총 알레르기 수치:** 1700
* **주요 알레르겐:** 밀가루, 계란

## 2. 아나필락시스 증상 기록
* **발생 일시:** 2026년 11월 29일 (일) 21:10경
* **추정 유발 요인:** 버거킹 치킨버거 (밀가루)
* **보조 인자:** 식후 춤
* **사진 기록 여부:** [ ] 있음 / [x] 없음

### ③ 계통별 증상 체크
* **피부:** [x] 두드러기/발진
* **호흡기:** [x] 숨참/거친 숨

### ④ 응급 조치 및 진료 참고 메모
* **에피네프린 자가주사제 사용 여부:** [ ] 사용 / [x] 미사용
* **천식 호흡기 사용 여부:** [ ] 사용 / [x] 미사용
"""
        profile, episode = HistParser.parse_content(sample_md, filepath="hist/20261129.md")
        self.storage.save_patient_profile(profile)
        self.storage.save_episode(episode)

        analytics = self.storage.get_meal_analytics()
        self.assertEqual(analytics["total_meals"], 2)
        self.assertEqual(analytics["allergen_counts"]["밀가루"], 1)
        self.assertEqual(analytics["cofactor_exposed_count"], 1)
        self.assertEqual(analytics["cofactor_counts"]["감기"], 1)
        self.assertEqual(analytics["cofactor_counts"]["고피로"], 1)
        self.assertGreaterEqual(len(analytics["correlated_meals"]), 1)

        summary_md = MedicalReporter.generate_longitudinal_report(
            [episode], profile, meal_analytics=analytics
        )
        self.assertIn("누적 추이 종합 요약서", summary_md)
        self.assertIn("누적 에피소드 시계열 추이표", summary_md)
        self.assertIn("일상 관리 추이", summary_md)
        self.assertIn("감기 1회", summary_md)
        self.assertIn("기본 4.0시간 고정", summary_md)

    def test_backup_export_verify_and_integrity(self):
        """무결성 검증, JSON 백업 SHA-256 검증 및 변조 탐지 테스트"""
        profile, episode = HistParser.parse_file("hist/20261129.md")
        self.storage.save_patient_profile(profile)
        self.storage.save_episode(episode)

        verify_res = self.storage.verify_integrity("hist")
        self.assertEqual(verify_res["table_counts"]["episodes"], 1)
        self.assertTrue(any(c["status"] == "PASS" for c in verify_res["checks"]))

        bundle = self.storage.export_full_backup_json("hist")
        v_ok = self.storage.verify_backup_json(bundle)
        self.assertTrue(v_ok["is_valid"])
        self.assertTrue(v_ok["checksum_matched"])

        # 변조 탐지
        bundle["data"]["patient_profile"]["name"] = "변조됨"
        v_tampered = self.storage.verify_backup_json(bundle)
        self.assertFalse(v_tampered["is_valid"])
        self.assertFalse(v_tampered["checksum_matched"])

    def test_timeline_multiline_hyphen_symptoms_do_not_break_report_table(self):
        """시계열 경과 표 셀 내 '-' 목록 및 <br> 줄바꿈이 리포트 표를 깨뜨리지 않는지 검증"""
        sample_md = """## 1. 기본 의료 프로필 (고정 정보)
* **총 알레르기 수치:** 1700
* **주요 알레르겐:** 밀가루, 계란

## 2. 아나필락시스 증상 기록
* **발생 일시:** 2026년 11월 29일 (일) 21:10경
* **추정 유발 요인:** 치킨버거 (밀가루)
* **보조 인자:** 식후 춤
* **사진 기록 여부:** [ ] 있음 / [x] 없음

### ① 발생 전 섭취 및 활동 이력 (발생 4~6시간 이내)
* **19:00 ~ 20:00 (식사/간식):** 치킨버거 세트 (밀가루)

### ② 시간대별 증상 및 대처 경과
| 시간 | 증상 및 상태 | 대처 및 경과 |
| :--- | :--- | :--- |
| **21:30** | - 기존 증상 지속 및 악화<br>- 점점 부어오름(부종) 및 따가움 동반 | - 에피니온 정 1알 복용<br>- 1시간 경과 관찰 |
| **22:00** | - 기립 시 시야가 보이지 않음 | - 소파에 누워 안정 |

### ③ 계통별 증상 체크
* **피부:** [x] 두드러기/발진 [x] 붓기
* **심혈관/신경:** [x] 시야 흐림/소실

### ④ 응급 조치 및 진료 참고 메모
* **에피네프린 자가주사제 사용 여부:** [ ] 사용 / [x] 미사용
* **천식 호흡기 사용 여부:** [ ] 사용 / [x] 미사용
* **최종 증상 소실 시간:** 23:00경
* **특이사항:** 테스트 기록
"""
        profile, episode = HistParser.parse_content(sample_md, filepath="hist/20261129.md")
        report = MedicalReporter.generate_markdown_report(episode, profile)

        # 섹션 3 표 추출 및 모든 행이 단일 라인(| ... |)으로 유지되는지 확인
        sec3 = report.split("## 3. 시계열 경과")[1].split("## 4. 응급 처치")[0]
        table_lines = [ln.strip() for ln in sec3.splitlines() if ln.strip() and ln.strip() != "---"]
        # 첫 줄은 섹션 헤더 잔여(" (2026년 ...)")
        row_lines = table_lines[1:]
        self.assertGreaterEqual(len(row_lines), 4)
        for row in row_lines:
            self.assertTrue(row.startswith("|") and row.endswith("|"), f"깨진 표 행 감지: {row}")

        joined = "\n".join(row_lines)
        self.assertIn("**증상:**<br>- 기존 증상 지속 및 악화<br>- 점점 부어오름(부종) 및 따가움 동반", joined)
        self.assertIn("**조치:**<br>- 에피니온 정 1알 복용<br>- 1시간 경과 관찰", joined)
        self.assertIn("**22:00**", joined)

    def test_timer_db_buffers_fixed_4h_and_legacy_cleanup_migration(self):
        """기본 4.0h 고정, 타이머 병합 보조인자 가산 저장·수정 재계산 및 구 DB condition_status_logs 정리 검증"""
        import sqlite3

        # 1. 다른 safe_hours(예: 2.5)를 넘겨도 기본 4.0h 고정 + 알레르겐 1.0 + 컨디션 0.5 = 5.5
        hist_id = self.storage.log_timer_history(
            "19:00", 2.5, ["밀가루"], meal_type="저녁", meal_desc="치킨버거", cofactor_tags=["감기", "NSAIDs"]
        )
        logs = self.storage.get_timer_history()
        self.assertEqual(logs[0]["safe_hours"], 4.0)
        self.assertEqual(logs[0]["allergen_buffer_hours"], 1.0)
        self.assertEqual(logs[0]["cofactor_buffer_hours"], 0.5)
        self.assertEqual(logs[0]["effective_safe_hours"], 5.5)
        self.assertEqual(logs[0]["cofactor_tags"], ["감기", "NSAIDs"])

        # 2. 이력 수정 시 알레르겐·보조인자 해제 -> 4.0으로 자동 재계산 (safe_hours는 4.0 고정)
        self.storage.update_timer_history(hist_id, safe_hours=6.0, allergen_tags=[], cofactor_tags=[])
        updated_logs = self.storage.get_timer_history()
        self.assertEqual(updated_logs[0]["safe_hours"], 4.0)
        self.assertEqual(updated_logs[0]["allergen_buffer_hours"], 0.0)
        self.assertEqual(updated_logs[0]["cofactor_buffer_hours"], 0.0)
        self.assertEqual(updated_logs[0]["effective_safe_hours"], 4.0)

        # 2-1. 활성 타이머에 보조인자 직접 병합 저장 및 이력 수정 동기화 검증
        self.storage.save_active_timer(
            "20:00", 3.0, ["밀가루"], meal_type="저녁", meal_desc="피자", cofactor_tags=["고피로"]
        )
        h2 = self.storage.log_timer_history(
            "20:00", 3.0, ["밀가루"], meal_type="저녁", meal_desc="피자", cofactor_tags=["고피로"]
        )
        synced_active = self.storage.get_active_timer()
        synced_log = [l for l in self.storage.get_timer_history() if l["id"] == h2][0]
        self.assertEqual(synced_active["safe_hours"], 4.0)
        self.assertEqual(synced_active["effective_safe_hours"], 5.5)
        self.assertEqual(synced_active["cofactor_tags"], ["고피로"])
        self.assertEqual(synced_log["cofactor_buffer_hours"], 0.5)
        self.assertEqual(synced_log["cofactor_tags"], ["고피로"])
        self.assertEqual(synced_log["effective_safe_hours"], 5.5)

        # 2-2. 식단 복합 위험 분석(risk_patterns) 검증
        analytics = self.storage.get_meal_analytics(episodes=[])
        rp = analytics["risk_patterns"]
        self.assertGreaterEqual(rp["compound_risk_count"], 1)
        self.assertGreater(rp["avg_effective_safe_hours"], 4.0)
        self.assertEqual(len(rp["meal_type_risk"]), 4)

        # 3. 기존 서버 DB(구 스키마 + condition_status_logs 존재) 시뮬레이션
        #    -> StorageManager 초기화 시 기존 보조인자 이관 후 condition_status_logs 테이블 자동 삭제(v4)
        legacy_db = "data/test_legacy_sentinel.db"
        if os.path.exists(legacy_db):
            os.remove(legacy_db)
        try:
            conn = sqlite3.connect(legacy_db)
            conn.execute("""
            CREATE TABLE condition_status_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                anaphylaxis_status TEXT NOT NULL,
                asthma_status TEXT NOT NULL,
                cold_flu_active INTEGER DEFAULT 0,
                menstruation_active INTEGER DEFAULT 0,
                fatigue_level INTEGER DEFAULT 1,
                nsaids_taken INTEGER DEFAULT 0,
                notes TEXT
            );
            """)
            conn.execute(
                "INSERT INTO condition_status_logs (recorded_at, anaphylaxis_status, asthma_status, cold_flu_active, fatigue_level) VALUES (?, 'NORMAL', 'NORMAL', 1, 2)",
                (datetime.now().isoformat(),)
            )
            conn.execute("""
            CREATE TABLE timer_history_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meal_time TEXT NOT NULL,
                safe_hours REAL DEFAULT 4.0,
                allergen_tags TEXT,
                meal_type TEXT DEFAULT '식사',
                meal_desc TEXT DEFAULT '',
                zone_recorded TEXT,
                message TEXT,
                recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)
            conn.execute(
                "INSERT INTO timer_history_logs (meal_time, safe_hours, allergen_tags, meal_type, meal_desc) VALUES (?, ?, ?, ?, ?)",
                ("18:30", 4.0, '["밀가루"]', "저녁", "햄버거")
            )
            conn.commit()
            conn.close()

            migrated = StorageManager(db_path=legacy_db, backup_dir=self.test_backup)
            m_logs = migrated.get_timer_history()
            self.assertEqual(len(m_logs), 1)
            self.assertEqual(m_logs[0]["safe_hours"], 4.0)
            self.assertEqual(m_logs[0]["allergen_buffer_hours"], 1.0)
            self.assertEqual(m_logs[0]["cofactor_buffer_hours"], 0.5)
            self.assertEqual(m_logs[0]["cofactor_tags"], ["감기"])
            self.assertEqual(m_logs[0]["effective_safe_hours"], 5.5)

            # v4 마이그레이션으로 condition_status_logs 테이블이 완전히 제거되었는지 확인
            chk_conn = sqlite3.connect(legacy_db)
            tables = [r[0] for r in chk_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            ver = chk_conn.execute("PRAGMA user_version").fetchone()[0]
            chk_conn.close()
            self.assertNotIn("condition_status_logs", tables)
            self.assertGreaterEqual(ver, 4)
        finally:
            if os.path.exists(legacy_db):
                os.remove(legacy_db)

    def test_meal_analytics_14d_trend_menus_and_insights(self):
        """14일 식단 안전 추이, 안전/주의 메뉴 분류 및 맞춤 인사이트 집계 검증"""
        today_str = datetime.now().strftime("%Y-%m-%d")
        self.storage.log_timer_history("08:30", 4.0, ["밀가루"], meal_type="아침", meal_desc="치킨버거", cofactor_tags=["감기"], meal_date=today_str)
        self.storage.log_timer_history("12:30", 4.0, [], meal_type="점심", meal_desc="된장찌개", cofactor_tags=[], meal_date=today_str)
        self.storage.log_timer_history("18:30", 4.0, [], meal_type="저녁", meal_desc="사과와 밥", cofactor_tags=[], meal_date=today_str)

        analytics = self.storage.get_meal_analytics(episodes=[])
        self.assertEqual(len(analytics["daily_trend_14d"]), 14)
        self.assertGreaterEqual(analytics["recorded_days_14d"], 1)
        self.assertEqual(analytics["streak_safe_meals"], 2)
        safe_names = [m["meal_desc"] for m in analytics["safe_menus"]]
        caution_names = [m["meal_desc"] for m in analytics["caution_menus"]]
        self.assertIn("된장찌개", safe_names)
        self.assertIn("치킨버거", caution_names)
        self.assertGreaterEqual(len(analytics["insights"]), 1)

        today_entry = analytics["daily_trend_14d"][-1]
        self.assertEqual(today_entry["total_count"], 3)
        self.assertEqual(today_entry["compound_count"], 1)
        self.assertEqual(today_entry["status"], "danger")

    def test_meal_date_migration_past_logging_and_alcohol_buffers(self):
        """어제 식사 자동 보정 마이그레이션, 과거 식단 단독 기록(활성 타이머 유지), 알코올 별도 +1h 가산 검증"""
        import sqlite3
        from src.harness.models import now_kst

        # 1. SafetyTimerCalculator: 알코올 단독(+1h) 및 밀가루+알코올(+2h) 검증
        now = datetime(2026, 12, 6, 11, 30, 0)
        meal_dt = datetime(2026, 12, 6, 7, 0, 0)
        res_alc_only = SafetyTimerCalculator.calculate_status(meal_dt, now, safe_hours=4.0, allergen_tags=["알코올"])
        self.assertEqual(res_alc_only["allergen_buffer_hours"], 0.0)
        self.assertEqual(res_alc_only["alcohol_buffer_hours"], 1.0)
        self.assertEqual(res_alc_only["effective_safe_hours"], 5.0)

        res_both = SafetyTimerCalculator.calculate_status(
            meal_dt, now, safe_hours=4.0, allergen_tags=["밀가루", "알코올"], has_cofactors=True
        )
        self.assertEqual(res_both["allergen_buffer_hours"], 1.0)
        self.assertEqual(res_both["alcohol_buffer_hours"], 1.0)
        self.assertEqual(res_both["cofactor_buffer_hours"], 0.5)
        self.assertEqual(res_both["effective_safe_hours"], 6.5)

        # 2. 오늘 활성 타이머 유지 + 어제 저녁 과거 식사 단독 기록 + 14일 달력 분리 집계
        today_dt = now_kst().date()
        today_str = today_dt.strftime("%Y-%m-%d")
        yest_str = (today_dt - timedelta(days=1)).strftime("%Y-%m-%d")

        self.storage.save_active_timer("11:00", 4.0, [], meal_type="아침", meal_desc="미역국", meal_date=today_str)
        h_today = self.storage.log_timer_history(
            "11:00", 4.0, [], meal_type="아침", meal_desc="미역국", meal_date=today_str, link_active_timer=True
        )
        # 어제 저녁(밀가루 + 계란 + 알코올 = 4.0 + 1.0 + 1.0 = 6.0h) 과거 단독 기록
        h_yest = self.storage.log_timer_history(
            "22:50", 4.0, ["밀가루", "계란", "알코올"],
            meal_type="저녁", meal_desc="카라이라멘 + 맥주",
            meal_date=yest_str, cofactor_tags=[], link_active_timer=False
        )

        # 활성 타이머는 오늘 아침(미역국) 및 current_history_id=h_today를 그대로 유지해야 함
        act = self.storage.get_active_timer()
        self.assertEqual(act["meal_desc"], "미역국")
        self.assertEqual(act["meal_date"], today_str)
        self.assertEqual(act["current_history_id"], h_today)

        # 반면 활성 타이머(11:00)보다 더 최신 식단(12:35 스콘, 밀가루+계란=5.0h)이 이력에 추가/수정되면 자동 최신화되어야 함
        h_scone = self.storage.log_timer_history(
            "12:35", 4.0, ["밀가루", "계란"],
            meal_type="간식/야식", meal_desc="통아몬드스콘",
            meal_date=today_str, cofactor_tags=[], link_active_timer=False
        )
        act_promoted = self.storage.get_active_timer()
        self.assertEqual(act_promoted["meal_time"], "12:35")
        self.assertEqual(act_promoted["meal_desc"], "통아몬드스콘")
        self.assertEqual(act_promoted["effective_safe_hours"], 5.0)
        self.assertEqual(act_promoted["current_history_id"], h_scone)
        # 이후 검증을 위해 스콘 테스트 행 삭제 후 기존 2건 기준으로 계속 확인
        self.storage.delete_timer_history(h_scone)
        self.storage.save_active_timer("11:00", 4.0, [], meal_type="아침", meal_desc="미역국", meal_date=today_str, current_history_id=h_today)

        # 이력은 실제 식사 일시 내림차순: 오늘 11:00 -> 어제 22:50
        logs = self.storage.get_timer_history()
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["id"], h_today)
        self.assertEqual(logs[1]["id"], h_yest)
        self.assertEqual(logs[1]["meal_date"], yest_str)
        self.assertEqual(logs[1]["allergen_buffer_hours"], 1.0)
        self.assertEqual(logs[1]["alcohol_buffer_hours"], 1.0)
        self.assertEqual(logs[1]["effective_safe_hours"], 6.0)

        # 14일 달력에서 오늘(안전)과 어제(밀가루+알코올 복합위험)가 정확히 분리 집계되어야 함
        analytics = self.storage.get_meal_analytics(episodes=[])
        self.assertEqual(analytics["allergen_counts"]["알코올"], 1)
        self.assertEqual(analytics["streak_safe_meals"], 1)
        self.assertEqual(analytics["risk_patterns"]["compound_risk_count"], 1)
        yest_tile = next(d for d in analytics["daily_trend_14d"] if d["date"] == yest_str)
        today_tile = next(d for d in analytics["daily_trend_14d"] if d["date"] == today_str)
        self.assertEqual(yest_tile["total_count"], 1)
        self.assertEqual(yest_tile["status"], "danger")
        self.assertEqual(today_tile["total_count"], 1)
        self.assertEqual(today_tile["status"], "safe")

        # 3. 기존 DB 마이그레이션 검증: 12-06 11:01에 기록된 22:50 카라이라멘 -> meal_date='2026-12-05' 자동 보정
        mig_db = "data/test_meal_date_mig.db"
        if os.path.exists(mig_db):
            os.remove(mig_db)
        try:
            conn = sqlite3.connect(mig_db)
            conn.execute("""
            CREATE TABLE timer_history_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meal_time TEXT NOT NULL,
                safe_hours REAL DEFAULT 4.0,
                allergen_buffer_hours REAL DEFAULT 0.0,
                cofactor_buffer_hours REAL DEFAULT 0.0,
                cofactor_tags TEXT DEFAULT '[]',
                effective_safe_hours REAL,
                allergen_tags TEXT,
                meal_type TEXT DEFAULT '식사',
                meal_desc TEXT DEFAULT '',
                zone_recorded TEXT,
                message TEXT,
                recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)
            conn.execute(
                "INSERT INTO timer_history_logs (meal_time, safe_hours, allergen_buffer_hours, effective_safe_hours, allergen_tags, meal_type, meal_desc, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("22:50", 4.0, 1.0, 5.0, '["밀가루", "계란"]', "저녁", "카라이라멘", "2026-12-06 11:01:00")
            )
            conn.execute(
                "INSERT INTO timer_history_logs (meal_time, safe_hours, allergen_buffer_hours, effective_safe_hours, allergen_tags, meal_type, meal_desc, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("11:00", 4.0, 0.0, 4.0, '[]', "아침", "미역국", "2026-12-06 11:02:00")
            )
            conn.execute(
                "INSERT INTO timer_history_logs (meal_time, safe_hours, allergen_buffer_hours, effective_safe_hours, allergen_tags, meal_type, meal_desc, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("17:30", 4.0, 0.0, 4.0, '[]', "점심", "오징어 회 & 술 1병", "2026-12-05 14:40:00")
            )
            conn.execute("PRAGMA user_version = 1;")
            conn.commit()
            conn.close()

            migrated = StorageManager(db_path=mig_db, backup_dir=self.test_backup)
            m_logs = migrated.get_timer_history()
            ramen = next(l for l in m_logs if l["meal_desc"] == "카라이라멘")
            soup = next(l for l in m_logs if l["meal_desc"] == "미역국")
            squid = next(l for l in m_logs if l["meal_desc"] == "오징어 회 & 술 1병")
            self.assertEqual(ramen["meal_date"], "2026-12-05")
            self.assertEqual(soup["meal_date"], "2026-12-06")
            self.assertEqual(squid["meal_date"], "2026-12-05")
            self.assertEqual(ramen["alcohol_buffer_hours"], 0.0)

            # 4. v2에서 이미 12-04로 과보정된 행이 v3 마이그레이션으로 12-05로 자동 복원되는지 검증
            conn2 = sqlite3.connect(mig_db)
            conn2.execute("UPDATE timer_history_logs SET meal_date = '2026-12-04' WHERE meal_desc = '오징어 회 & 술 1병'")
            conn2.execute("PRAGMA user_version = 2;")
            conn2.commit()
            conn2.close()

            recovered = StorageManager(db_path=mig_db, backup_dir=self.test_backup)
            r_logs = recovered.get_timer_history()
            squid_rec = next(l for l in r_logs if l["meal_desc"] == "오징어 회 & 술 1병")
            ramen_rec = next(l for l in r_logs if l["meal_desc"] == "카라이라멘")
            self.assertEqual(squid_rec["meal_date"], "2026-12-05")
            self.assertEqual(ramen_rec["meal_date"], "2026-12-05")
        finally:
            if os.path.exists(mig_db):
                os.remove(mig_db)

    def test_template_memo_converter_flexible_and_roundtrip_parse(self):
        """비엄격 간편 템플릿 변환 및 HistParser / ClinicalValidator 라운드트립 검증"""
        # 1. 최소 입력(느슨한 부분 입력)으로도 깨지지 않고 환각 없이 변환
        minimal = ClinicalMemoConverter.convert_from_template({
            "incident_date": "2026년 12월 3일",
            "onset_time": "저녁 9시 반",
            "meal_desc": "파스타",
            "allergens": ["밀가루"],
            "symptoms": {"skin_rash": True, "resp_dyspnea": True}
        }, use_ai=False)
        self.assertTrue(minimal["success"])
        self.assertEqual(minimal["source"], "template_engine")
        self.assertIn("21:30", minimal["markdown"])

        profile, ep = HistParser.parse_content(minimal["markdown"], filepath="hist/20261203.md")
        self.assertEqual(ep.incident_date, "2026년 12월 3일")
        self.assertEqual(ep.onset_time, "21:30")
        self.assertTrue(ep.symptoms.skin_rash)
        self.assertTrue(ep.symptoms.resp_dyspnea)
        self.assertFalse(ep.symptoms.card_visual_loss)
        self.assertFalse(ep.emergency.epinephrine_used)
        self.assertEqual(ep.symptoms.affected_organ_count, 2)

        val = ClinicalValidator.validate_episode(ep, profile)
        self.assertTrue(val.is_valid)
        self.assertTrue(val.diagnostic_summary["wao_anaphylaxis_criteria_met"])

        # 2. 상세 입력(타임라인 + 에피네프린 + 특이사항)
        detailed = ClinicalMemoConverter.convert_from_template({
            "incident_date": "2026년 12월 3일",
            "onset_time": "21:10",
            "meal_time": "19:00 ~ 19:40",
            "meal_desc": "새우볶음밥",
            "allergens": ["새우(갑각류)", "계란"],
            "activity_time": "20:30 ~ 21:00",
            "activity_desc": "춤 연습",
            "cofactors": ["식후 운동/땀"],
            "symptoms": {"skin_rash": True, "card_visual_loss": True},
            "timeline": [
                {"time": "21:10", "symptoms": "얼굴 발진 및 시야 흐림", "response": "에피네프린 투여 및 눕힘"}
            ],
            "epinephrine_used": True,
            "epinephrine_time": "21:15",
            "inhaler_used": False,
            "photo_attached": True,
            "other_meds": "에피니온 1정",
            "resolution_time": "22:30경",
            "special_notes": "응급실 경과 관찰 후 퇴원"
        }, use_ai=False)
        _, ep2 = HistParser.parse_content(detailed["markdown"], filepath="hist/20261203.md")
        self.assertTrue(ep2.emergency.epinephrine_used)
        self.assertEqual(ep2.emergency.epinephrine_time, "21:15")
        self.assertTrue(ep2.photo_attached)
        self.assertIn("응급실 경과 관찰", ep2.special_notes)
        self.assertTrue(any(ev.event_type.name == "INGESTION" for ev in ep2.timeline))
        self.assertTrue(any(ev.event_type.name == "ACTIVITY" for ev in ep2.timeline))

    def test_backup_json_checksum_cross_language_and_legacy_compat(self):
        """JS JSON.parse/stringify 실수-정수 변환(4.0->4) 및 기존 백업 파일 호환 무결성 검증"""
        import json, hashlib
        self.storage.log_timer_history("19:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="치킨버거")
        bundle = self.storage.export_full_backup_json("hist")

        # 1. 신규 백업을 JS처럼 whole-number float -> int 변환 후 검증해도 통과해야 함
        js_roundtripped = json.loads(json.dumps(bundle, ensure_ascii=False))
        js_roundtripped["data"] = StorageManager._normalize_json_numbers(js_roundtripped["data"])
        v_js = StorageManager.verify_backup_json(js_roundtripped)
        self.assertTrue(v_js["is_valid"])
        self.assertTrue(v_js["checksum_matched"])

        # 2. 기존 방식(raw Python float 4.0 포함 해시)으로 생성된 구 백업 파일도 원문 업로드 시 통과해야 함
        legacy_bundle = json.loads(json.dumps(bundle, ensure_ascii=False))
        raw_canonical = json.dumps(legacy_bundle["data"], ensure_ascii=False, sort_keys=True)
        legacy_bundle["checksum_sha256"] = hashlib.sha256(raw_canonical.encode("utf-8")).hexdigest()
        v_legacy = StorageManager.verify_backup_json(legacy_bundle)
        self.assertTrue(v_legacy["is_valid"])
        self.assertTrue(v_legacy["checksum_matched"])

        # 3. 실제 변조 시에는 반드시 실패해야 함
        tampered = json.loads(json.dumps(bundle, ensure_ascii=False))
        tampered["data"]["timer_history_logs"][0]["safe_hours"] = 4.5
        v_bad = StorageManager.verify_backup_json(tampered)
        self.assertFalse(v_bad["is_valid"])
        self.assertFalse(v_bad["checksum_matched"])

    def test_auth_rolling_session_approval_rbac_and_revocation(self):
        """세션 롤링(7일/최대30일), 회원가입 승인, 권한(RBAC), 브루트포스 차단 및 악성 세션 종료 검증"""
        auth = AuthManager(db_path=self.test_db)

        # 1. 어드민 생성
        auth.create_or_reset_admin_cli("brobro332", "brobro332")

        # 2. 회원가입 신청 -> 기본 patient, PENDING (승인 전 로그인 차단)
        reg = auth.register_user("newpatient", "pass1234", "신규환자")
        self.assertTrue(reg["ok"])
        self.assertEqual(reg["role"], "patient")
        self.assertEqual(reg["status"], "PENDING")

        u, tok, err, code = auth.authenticate_and_create_session("newpatient", "pass1234", ip_address="1.2.3.4")
        self.assertIsNone(tok)
        self.assertEqual(code, 403)

        # 3. 어드민 승인 후 로그인 성공 & 롤링 세션(7일 / 최대 30일) 검증
        self.assertTrue(auth.approve_user(reg["user_id"], role="patient")["ok"])
        t0 = datetime(2026, 12, 1, 10, 0, 0)
        u, tok, err, code = auth.authenticate_and_create_session("newpatient", "pass1234", ip_address="1.2.3.4", now=t0)
        self.assertEqual(code, 200)
        self.assertIsNotNone(tok)
        self.assertEqual(u["allowed_modes"], ["patient", "caregiver"])

        # 5일 후 활동 -> 롤링으로 만료가 t0+12일로 연장됨
        t5 = t0 + timedelta(days=5)
        v5 = auth.validate_session(tok, now=t5)
        self.assertIsNotNone(v5)
        self.assertEqual(datetime.fromisoformat(v5["expires_at"]), t0 + timedelta(days=12))

        # 28일 후 활동 -> 7일 더하면 35일이지만 절대 상한(30일)으로 캡핑됨
        for d in (11, 17, 23):
            self.assertIsNotNone(auth.validate_session(tok, now=t0 + timedelta(days=d)))
        v28 = auth.validate_session(tok, now=t0 + timedelta(days=28))
        self.assertIsNotNone(v28)
        self.assertEqual(datetime.fromisoformat(v28["expires_at"]), t0 + timedelta(days=30))

        # 31일 후 -> 절대 상한 초과로 만료됨
        self.assertIsNone(auth.validate_session(tok, now=t0 + timedelta(days=31)))

        # 4. RBAC 권한 경계 검증
        self.assertTrue(can_access_mode("patient", "patient"))
        self.assertTrue(can_access_mode("patient", "caregiver"))
        self.assertFalse(can_access_mode("patient", "developer"))
        self.assertFalse(can_access_mode("caregiver", "patient"))
        self.assertTrue(can_access_mode("caregiver", "caregiver"))
        self.assertFalse(can_access_mode("caregiver", "developer"))
        self.assertTrue(can_access_mode("admin", "developer"))

        # 5. 악성 유저 세션 강제 종료 + 정지 검증
        _, tok2, _, _ = auth.authenticate_and_create_session("newpatient", "pass1234", ip_address="9.9.9.9")
        self.assertIsNotNone(auth.validate_session(tok2))
        kick = auth.revoke_all_user_sessions(reg["user_id"], suspend_user=True)
        self.assertTrue(kick["ok"])
        self.assertIsNone(auth.validate_session(tok2))

        # 6. 어드민 본인 포함 비밀번호 초기화 -> 기존 세션 무효화 및 새 비밀번호 로그인 검증
        _, adm_tok, _, _ = auth.authenticate_and_create_session("brobro332", "brobro332", ip_address="127.0.0.1")
        self.assertIsNotNone(adm_tok)
        adm_id = auth.validate_session(adm_tok)["id"]
        rst = auth.admin_reset_password(adm_id, new_password="newadminpw")
        self.assertTrue(rst["ok"])
        self.assertIsNone(auth.validate_session(adm_tok))
        _, adm_tok2, _, c2 = auth.authenticate_and_create_session("brobro332", "newadminpw", ip_address="127.0.0.1")
        self.assertEqual(c2, 200)
        self.assertIsNotNone(adm_tok2)

        # 7. 브루트포스 5회 실패 시 429 차단 검증
        for _ in range(5):
            _, _, _, c = auth.authenticate_and_create_session("brobro332", "wrongpw", ip_address="5.5.5.5")
            self.assertEqual(c, 401)
        _, _, _, c_locked = auth.authenticate_and_create_session("brobro332", "newadminpw", ip_address="5.5.5.5")
        self.assertEqual(c_locked, 429)

        # 8. 아이디 중복 확인 및 아이디/표시 이름 변경 검증
        chk_dup = auth.check_username_available("NEWPATIENT", current_user_id=adm_id)
        self.assertFalse(chk_dup["available"])
        self.assertEqual(chk_dup["reason"], "DUPLICATE")

        chk_ok = auth.check_username_available("brobro_new", current_user_id=adm_id)
        self.assertTrue(chk_ok["available"])

        upd_dup = auth.update_own_profile(adm_id, new_username="newpatient", new_display_name="진형")
        self.assertFalse(upd_dup["ok"])

        upd_ok = auth.update_own_profile(adm_id, new_username="brobro_new", new_display_name="진형")
        self.assertTrue(upd_ok["ok"])
        self.assertEqual(upd_ok["user"]["username"], "brobro_new")
        self.assertEqual(upd_ok["user"]["display_name"], "진형")

        # 아이디 변경 후에도 기존 세션은 유지되며 새 아이디로 조회됨
        v_after = auth.validate_session(adm_tok2)
        self.assertIsNotNone(v_after)
        self.assertEqual(v_after["username"], "brobro_new")
        self.assertEqual(v_after["display_name"], "진형")


if __name__ == "__main__":
    unittest.main()
