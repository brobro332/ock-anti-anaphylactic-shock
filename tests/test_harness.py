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
from src.harness.models import MultiConditionStatus, AnaphylaxisStatus, AsthmaStatus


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

        # 의사용 리포트
        report = MedicalReporter.generate_markdown_report(episode, profile)
        self.assertIn("아나필락시스 및 FDEIA 경과 요약 보고서", report)
        self.assertIn("1700.0", report)
        self.assertIn("기립 시 시야 소실/흐림", report)
        self.assertIn("충족 (다발 장기 침범)", report)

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

    def test_condition_history_meal_analytics_and_longitudinal_report(self):
        """트래커 저장 내역, 식단 분석 및 의사용 추이 종합 보고서 검증"""
        st = MultiConditionStatus(
            anaphylaxis_status=AnaphylaxisStatus.WARNING,
            asthma_status=AsthmaStatus.COUGH,
            cold_flu_active=True,
            fatigue_level=4,
            notes="가벼운 기침 및 피로"
        )
        self.storage.save_condition_status(st)
        cond_hist = self.storage.get_condition_status_history()
        self.assertEqual(len(cond_hist), 1)
        self.assertEqual(cond_hist[0]["notes"], "가벼운 기침 및 피로")

        self.storage.log_timer_history("19:30", 4.0, ["밀가루"], meal_type="저녁", meal_desc="버거킹 치킨버거")
        self.storage.log_timer_history("12:30", 4.0, [], meal_type="점심", meal_desc="된장찌개")

        profile, episode = HistParser.parse_file("hist/20261129.md")
        self.storage.save_patient_profile(profile)
        self.storage.save_episode(episode)

        analytics = self.storage.get_meal_analytics()
        self.assertEqual(analytics["total_meals"], 2)
        self.assertEqual(analytics["allergen_counts"]["밀가루"], 1)
        self.assertGreaterEqual(len(analytics["correlated_meals"]), 1)

        summary_md = MedicalReporter.generate_longitudinal_report(
            [episode], profile, condition_logs=cond_hist, meal_analytics=analytics
        )
        self.assertIn("누적 추이 종합 요약서", summary_md)
        self.assertIn("누적 에피소드 시계열 추이표", summary_md)
        self.assertIn("일상 관리 추이", summary_md)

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

    def test_timer_db_buffers_and_legacy_migration(self):
        """알레르겐·일일컨디션 가산 시간 DB 저장, 수정 재계산 및 기존 DB 무손실 자동 보정 검증"""
        # 1. 컨디션 트래커 보조인자(감기) 저장 후 타이머 기록 -> 기본 4.0 + 알레르겐 1.0 + 컨디션 0.5 = 5.5
        self.storage.save_condition_status(MultiConditionStatus(cold_flu_active=True, nsaids_taken=True))
        hist_id = self.storage.log_timer_history("19:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="치킨버거")
        logs = self.storage.get_timer_history()
        self.assertEqual(logs[0]["safe_hours"], 4.0)
        self.assertEqual(logs[0]["allergen_buffer_hours"], 1.0)
        self.assertEqual(logs[0]["cofactor_buffer_hours"], 0.5)
        self.assertEqual(logs[0]["effective_safe_hours"], 5.5)
        self.assertEqual(logs[0]["cofactor_tags"], ["감기", "NSAIDs"])

        # 2. 이력 수정 시 알레르겐·보조인자 해제 -> 4.0으로 자동 재계산
        self.storage.update_timer_history(hist_id, allergen_tags=[], cofactor_tags=[])
        updated_logs = self.storage.get_timer_history()
        self.assertEqual(updated_logs[0]["allergen_buffer_hours"], 0.0)
        self.assertEqual(updated_logs[0]["cofactor_buffer_hours"], 0.0)
        self.assertEqual(updated_logs[0]["effective_safe_hours"], 4.0)

        # 2-1. 타이머 실행 중 일일 컨디션(고피로 4단계) 저장 시 활성 타이머 + 연결된 이력 즉시 동기화
        self.storage.save_active_timer("20:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="피자", cofactor_tags=[])
        h2 = self.storage.log_timer_history("20:00", 4.0, ["밀가루"], meal_type="저녁", meal_desc="피자", cofactor_tags=[])
        self.assertEqual(self.storage.get_timer_history()[0]["effective_safe_hours"], 5.0)
        self.storage.save_condition_status(MultiConditionStatus(fatigue_level=4))
        synced_active = self.storage.get_active_timer()
        synced_log = [l for l in self.storage.get_timer_history() if l["id"] == h2][0]
        self.assertEqual(synced_active["effective_safe_hours"], 5.5)
        self.assertEqual(synced_log["cofactor_buffer_hours"], 0.5)
        self.assertEqual(synced_log["cofactor_tags"], ["고피로"])
        self.assertEqual(synced_log["effective_safe_hours"], 5.5)

        # 2-2. 식단 복합 위험 분석(risk_patterns) 검증
        analytics = self.storage.get_meal_analytics(episodes=[])
        rp = analytics["risk_patterns"]
        self.assertGreaterEqual(rp["compound_risk_count"], 1)
        self.assertGreater(rp["avg_effective_safe_hours"], 4.0)
        self.assertEqual(len(rp["meal_type_risk"]), 4)

        # 3. 기존 서버 DB(구 스키마 + 컨디션 기록 존재) 시뮬레이션 -> StorageManager 초기화 시 알레르겐+컨디션 자동 보정
        import sqlite3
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
        finally:
            if os.path.exists(legacy_db):
                os.remove(legacy_db)


if __name__ == "__main__":
    unittest.main()
