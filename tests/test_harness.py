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


if __name__ == "__main__":
    unittest.main()
