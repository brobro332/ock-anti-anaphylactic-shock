"""
Harness Storage Module
3-Tier Local-First Persistence:
- Tier 1: Markdown/JSON files
- Tier 2: SQLite database (data/sentinel.db)
- Tier 3: Time-stamped snapshot backups and 100% Rehydration from markdown files.
"""

import sqlite3
import os
import shutil
import json
import hashlib
from collections import Counter
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from .models import (
    Episode,
    PatientProfile,
    TimelineEvent,
    EventType,
    SymptomAssessment,
    EmergencyResponse,
    now_kst,
)
from .parser import HistParser
from .validator import ClinicalValidator


from contextlib import contextmanager

class StorageManager:
    FIXED_BASE_SAFE_HOURS = 4.0

    def __init__(self, db_path: str = "data/sentinel.db", backup_dir: str = "backups"):
        self.db_path = db_path
        self.backup_dir = backup_dir
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        with self._get_connection() as conn:
            cur = conn.cursor()
            # 1. 환자 프로필
            cur.execute("""
            CREATE TABLE IF NOT EXISTS patient_profile (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                total_ige REAL,
                primary_diagnosis TEXT,
                known_allergens TEXT,
                safe_post_meal_hours REAL DEFAULT 4.0,
                epipen_name TEXT,
                epipen_expiry TEXT,
                inhaler_name TEXT,
                notes TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 2. 에피소드
            cur.execute("""
            CREATE TABLE IF NOT EXISTS episodes (
                id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                incident_date TEXT NOT NULL,
                onset_time TEXT NOT NULL,
                suspected_triggers TEXT,
                cofactors TEXT,
                photo_attached INTEGER DEFAULT 0,
                special_notes TEXT,
                raw_markdown_path TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 3. 타임라인 이벤트
            cur.execute("""
            CREATE TABLE IF NOT EXISTS timeline_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id TEXT NOT NULL,
                time_str TEXT NOT NULL,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                allergen_tags TEXT,
                FOREIGN KEY(episode_id) REFERENCES episodes(id) ON DELETE CASCADE
            );
            """)

            # 4. 증상 체크
            cur.execute("""
            CREATE TABLE IF NOT EXISTS symptom_assessments (
                episode_id TEXT PRIMARY KEY,
                skin_rash INTEGER DEFAULT 0,
                skin_pruritus INTEGER DEFAULT 0,
                skin_flushing INTEGER DEFAULT 0,
                skin_angioedema INTEGER DEFAULT 0,
                resp_dyspnea INTEGER DEFAULT 0,
                resp_wheezing INTEGER DEFAULT 0,
                resp_stridor INTEGER DEFAULT 0,
                resp_cough INTEGER DEFAULT 0,
                card_dizziness INTEGER DEFAULT 0,
                card_visual_loss INTEGER DEFAULT 0,
                card_headache INTEGER DEFAULT 0,
                card_syncope INTEGER DEFAULT 0,
                gi_pain INTEGER DEFAULT 0,
                gi_vomiting INTEGER DEFAULT 0,
                gi_diarrhea INTEGER DEFAULT 0,
                affected_organ_count INTEGER DEFAULT 0,
                FOREIGN KEY(episode_id) REFERENCES episodes(id) ON DELETE CASCADE
            );
            """)

            # 5. 응급 처치
            cur.execute("""
            CREATE TABLE IF NOT EXISTS emergency_responses (
                episode_id TEXT PRIMARY KEY,
                epinephrine_used INTEGER DEFAULT 0,
                epinephrine_time TEXT,
                inhaler_used INTEGER DEFAULT 0,
                inhaler_time TEXT,
                other_meds TEXT,
                resolution_time TEXT,
                biphasic_recurrence INTEGER DEFAULT 0,
                FOREIGN KEY(episode_id) REFERENCES episodes(id) ON DELETE CASCADE
            );
            """)

            # 6. 현재 활성 타이머 상태 (새로고침 유지용)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS active_timer_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                meal_date TEXT,
                meal_time TEXT NOT NULL,
                safe_hours REAL DEFAULT 4.0,
                allergen_buffer_hours REAL DEFAULT 0.0,
                alcohol_buffer_hours REAL DEFAULT 0.0,
                cofactor_buffer_hours REAL DEFAULT 0.0,
                cofactor_tags TEXT DEFAULT '[]',
                effective_safe_hours REAL DEFAULT 4.0,
                allergen_tags TEXT,
                meal_type TEXT DEFAULT '식사',
                meal_desc TEXT DEFAULT '',
                is_active INTEGER DEFAULT 1,
                current_history_id INTEGER,
                notified_danger_end INTEGER DEFAULT 0,
                notified_safe_end INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 7. 식후 타이머 실행 이력 로그 (과거 식사/타이머 히스토리)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS timer_history_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meal_date TEXT,
                meal_time TEXT NOT NULL,
                safe_hours REAL DEFAULT 4.0,
                allergen_buffer_hours REAL DEFAULT 0.0,
                alcohol_buffer_hours REAL DEFAULT 0.0,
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

            # 8. PWA Web Push VAPID 설정 및 기기 구독 테이블
            cur.execute("""
            CREATE TABLE IF NOT EXISTS push_vapid_config (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                public_key TEXT NOT NULL,
                private_key_pem TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT 'mailto:sentinel@datt-prd.xyz',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            cur.execute("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                endpoint TEXT NOT NULL UNIQUE,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                user_agent TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 기존 DB 호환용 마이그레이션 (컬럼이 없을 경우 추가)
            for tbl in ["active_timer_state", "timer_history_logs"]:
                for col in [
                    ("meal_date", "TEXT"),
                    ("meal_type", "TEXT DEFAULT '식사'"),
                    ("meal_desc", "TEXT DEFAULT ''"),
                    ("allergen_buffer_hours", "REAL DEFAULT 0.0"),
                    ("alcohol_buffer_hours", "REAL DEFAULT 0.0"),
                    ("cofactor_buffer_hours", "REAL DEFAULT 0.0"),
                    ("cofactor_tags", "TEXT DEFAULT '[]'"),
                    ("effective_safe_hours", "REAL")
                ]:
                    try:
                        cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {col[0]} {col[1]};")
                    except sqlite3.OperationalError:
                        pass # 이미 컬럼이 존재함
            for col in [
                ("current_history_id", "INTEGER"),
                ("notified_danger_end", "INTEGER DEFAULT 0"),
                ("notified_safe_end", "INTEGER DEFAULT 0"),
            ]:
                try:
                    cur.execute(f"ALTER TABLE active_timer_state ADD COLUMN {col[0]} {col[1]};")
                except sqlite3.OperationalError:
                    pass

            # 기존 행 중 effective_safe_hours 또는 alcohol_buffer_hours가 비어 있는 레코드 자동 보정 (기존 데이터 무손실 유지)
            for tbl in ["active_timer_state", "timer_history_logs"]:
                cur.execute(f"SELECT id, safe_hours, allergen_tags, cofactor_tags FROM {tbl} WHERE effective_safe_hours IS NULL OR alcohol_buffer_hours IS NULL")
                pending_rows = cur.fetchall()
                for pr in pending_rows:
                    p_algs = json.loads(pr["allergen_tags"]) if pr["allergen_tags"] else []
                    p_cofs = json.loads(pr["cofactor_tags"]) if pr["cofactor_tags"] else []
                    alg_buf, alc_buf, cof_buf, eff_hrs = self._compute_timer_buffers(
                        float(pr["safe_hours"] or 4.0), p_algs, p_cofs
                    )
                    cur.execute(
                        f"UPDATE {tbl} SET allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?, effective_safe_hours = ? WHERE id = ?",
                        (alg_buf, alc_buf, cof_buf, eff_hrs, pr["id"])
                    )

            # 기존 행 중 meal_date가 비어 있는 레코드 자동 보정
            # (기록 시각보다 식사 시각이 6시간 이상 늦은 명백한 자정 경계만 전날 식사로 보정: 예 12-06 11:01 기록 + 22:50 식사 -> 12-05)
            cur.execute("SELECT id, meal_time, recorded_at FROM timer_history_logs WHERE meal_date IS NULL OR TRIM(meal_date) = ''")
            pending_date_rows = cur.fetchall()
            for pdr in pending_date_rows:
                rec_dt = self._parse_timestamp(pdr["recorded_at"]) or now_kst()
                inferred_date = self._resolve_meal_date(pdr["meal_time"], None, reference_dt=rec_dt)
                cur.execute("UPDATE timer_history_logs SET meal_date = ? WHERE id = ?", (inferred_date, pdr["id"]))

            cur.execute("SELECT id, meal_time, current_history_id, updated_at FROM active_timer_state WHERE meal_date IS NULL OR TRIM(meal_date) = ''")
            pending_active_dates = cur.fetchall()
            for pad in pending_active_dates:
                inferred_date = None
                if pad["current_history_id"]:
                    cur.execute("SELECT meal_date FROM timer_history_logs WHERE id = ?", (pad["current_history_id"],))
                    linked = cur.fetchone()
                    if linked and linked["meal_date"]:
                        inferred_date = linked["meal_date"]
                if not inferred_date:
                    ref_dt = self._parse_timestamp(pad["updated_at"]) or now_kst()
                    inferred_date = self._resolve_meal_date(pad["meal_time"], None, reference_dt=ref_dt)
                cur.execute("UPDATE active_timer_state SET meal_date = ? WHERE id = ?", (inferred_date, pad["id"]))

            # 1회성 마이그레이션 (user_version < 1): 구 DB에 condition_status_logs가 남아 있으면 보조인자만 타이머 이력에 이관
            cur.execute("PRAGMA user_version;")
            user_ver_row = cur.fetchone()
            user_ver = user_ver_row[0] if user_ver_row else 0
            if user_ver < 1:
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='condition_status_logs'")
                has_cond_table = cur.fetchone() is not None
                cond_rows = cur.execute("SELECT * FROM condition_status_logs ORDER BY id ASC").fetchall() if has_cond_table else []
                if cond_rows:
                    parsed_conds = []
                    for cr in cond_rows:
                        c_dt = self._parse_timestamp(cr["recorded_at"])
                        c_tags = self._extract_cofactor_tags_from_condition(
                            bool(cr["cold_flu_active"]),
                            bool(cr["menstruation_active"]),
                            bool(cr["nsaids_taken"]),
                            int(cr["fatigue_level"] or 1)
                        )
                        parsed_conds.append((c_dt, str(cr["recorded_at"] or "")[:10], c_tags))

                    # 서버 로컬 시간과 SQLite UTC CURRENT_TIMESTAMP 차이 계산
                    utc_offset = datetime.now().astimezone().utcoffset() or timedelta(0)

                    cur.execute("SELECT id, safe_hours, allergen_tags, cofactor_tags, cofactor_buffer_hours, recorded_at FROM timer_history_logs")
                    t_rows = cur.fetchall()
                    for tr in t_rows:
                        existing_cofs = json.loads(tr["cofactor_tags"]) if tr["cofactor_tags"] else []
                        if existing_cofs or float(tr["cofactor_buffer_hours"] or 0.0) > 0:
                            continue
                        raw_rec = str(tr["recorded_at"] or "")
                        t_dt = self._parse_timestamp(raw_rec)
                        if t_dt and "T" not in raw_rec:
                            t_dt = t_dt + utc_offset
                        t_date = t_dt.strftime("%Y-%m-%d") if t_dt else raw_rec[:10]

                        matched_cofs = []
                        if t_dt:
                            prior = [c[2] for c in parsed_conds if c[0] is not None and c[0] <= t_dt]
                            if prior:
                                matched_cofs = prior[-1]
                        if not matched_cofs and t_date:
                            same_day = [c[2] for c in parsed_conds if c[1] == t_date and c[2]]
                            if same_day:
                                matched_cofs = same_day[-1]

                        if matched_cofs:
                            p_algs = json.loads(tr["allergen_tags"]) if tr["allergen_tags"] else []
                            alg_buf, alc_buf, cof_buf, eff_hrs = self._compute_timer_buffers(
                                float(tr["safe_hours"] or 4.0), p_algs, matched_cofs
                            )
                            cur.execute(
                                """UPDATE timer_history_logs
                                   SET allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?, cofactor_tags = ?, effective_safe_hours = ?
                                   WHERE id = ?""",
                                (alg_buf, alc_buf, cof_buf, json.dumps(matched_cofs, ensure_ascii=False), eff_hrs, tr["id"])
                            )

                    # 활성 타이머 및 연결된 최신 이력 동기화
                    latest_cofs = parsed_conds[-1][2]
                    if latest_cofs:
                        cur.execute("SELECT safe_hours, allergen_tags, current_history_id, is_active FROM active_timer_state WHERE id = 1")
                        act = cur.fetchone()
                        if act and act["is_active"]:
                            a_algs = json.loads(act["allergen_tags"]) if act["allergen_tags"] else []
                            alg_buf, alc_buf, cof_buf, eff_hrs = self._compute_timer_buffers(
                                float(act["safe_hours"] or 4.0), a_algs, latest_cofs
                            )
                            cofs_json = json.dumps(latest_cofs, ensure_ascii=False)
                            cur.execute(
                                """UPDATE active_timer_state
                                   SET allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?, cofactor_tags = ?, effective_safe_hours = ?
                                   WHERE id = 1""",
                                (alg_buf, alc_buf, cof_buf, cofs_json, eff_hrs)
                            )
                            if act["current_history_id"]:
                                cur.execute(
                                    """UPDATE timer_history_logs
                                       SET allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?, cofactor_tags = ?, effective_safe_hours = ?
                                       WHERE id = ?""",
                                    (alg_buf, alc_buf, cof_buf, cofs_json, eff_hrs, act["current_history_id"])
                                )
                cur.execute("PRAGMA user_version = 1;")

            if user_ver < 2:
                cur.execute("PRAGMA user_version = 2;")

            # 1회성 보정 (user_version < 3): v2에서 10분~6시간 차이로 전날로 과보정된 행(예: 14:40 기록 + 17:30 수정)을 당일로 복원
            if user_ver < 3:
                cur.execute("SELECT id, meal_date, meal_time, recorded_at FROM timer_history_logs WHERE meal_date IS NOT NULL AND TRIM(meal_date) != ''")
                for rr in cur.fetchall():
                    rec_dt = self._parse_timestamp(rr["recorded_at"])
                    hm = self._parse_hhmm(rr["meal_time"])
                    if not rec_dt or hm is None:
                        continue
                    prev_day_str = (rec_dt - timedelta(days=1)).strftime("%Y-%m-%d")
                    same_day_str = rec_dt.strftime("%Y-%m-%d")
                    same_day_dt = rec_dt.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
                    if rr["meal_date"] == prev_day_str and (rec_dt + timedelta(minutes=10) < same_day_dt <= rec_dt + timedelta(hours=6)):
                        cur.execute("UPDATE timer_history_logs SET meal_date = ? WHERE id = ?", (same_day_str, rr["id"]))
                cur.execute("PRAGMA user_version = 3;")

            # 1회성 정리 (user_version < 4): 일일 컨디션 트래커 폐지에 따른 불필요 테이블 제거 및 활성 타이머 기본 4.0h 고정 보정
            if user_ver < 4:
                cur.execute("DROP TABLE IF EXISTS condition_status_logs;")
                try:
                    cur.execute("DELETE FROM sqlite_sequence WHERE name = 'condition_status_logs';")
                except sqlite3.OperationalError:
                    pass
                cur.execute("SELECT id, safe_hours, allergen_tags, cofactor_tags FROM active_timer_state WHERE id = 1")
                act_row = cur.fetchone()
                if act_row and float(act_row["safe_hours"] or self.FIXED_BASE_SAFE_HOURS) != self.FIXED_BASE_SAFE_HOURS:
                    a_algs = json.loads(act_row["allergen_tags"]) if act_row["allergen_tags"] else []
                    a_cofs = json.loads(act_row["cofactor_tags"]) if act_row["cofactor_tags"] else []
                    alg_buf, alc_buf, cof_buf, eff_hrs = self._compute_timer_buffers(
                        self.FIXED_BASE_SAFE_HOURS, a_algs, a_cofs
                    )
                    cur.execute(
                        """UPDATE active_timer_state
                           SET safe_hours = ?, allergen_buffer_hours = ?, alcohol_buffer_hours = ?,
                               cofactor_buffer_hours = ?, effective_safe_hours = ?
                           WHERE id = 1""",
                        (self.FIXED_BASE_SAFE_HOURS, alg_buf, alc_buf, cof_buf, eff_hrs),
                    )
                cur.execute("PRAGMA user_version = 4;")

            # v5: PWA 푸시 알림 중복 발송 방지 플래그 보정 (이미 경과된 활성 타이머는 중복 알림 미발송 처리)
            if user_ver < 5:
                cur.execute(
                    "SELECT meal_date, meal_time, effective_safe_hours, is_active FROM active_timer_state WHERE id = 1"
                )
                act5 = cur.fetchone()
                if act5 and act5["is_active"]:
                    n_danger, n_safe = self._compute_initial_notification_flags(
                        act5["meal_date"],
                        act5["meal_time"],
                        float(act5["effective_safe_hours"] or self.FIXED_BASE_SAFE_HOURS),
                    )
                    cur.execute(
                        "UPDATE active_timer_state SET notified_danger_end = ?, notified_safe_end = ? WHERE id = 1",
                        (n_danger, n_safe),
                    )
                cur.execute("PRAGMA user_version = 5;")

            conn.commit()

    def save_patient_profile(self, profile: PatientProfile):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT OR REPLACE INTO patient_profile 
            (id, name, total_ige, primary_diagnosis, known_allergens, safe_post_meal_hours, epipen_name, epipen_expiry, inhaler_name, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                profile.id,
                profile.name,
                profile.total_ige,
                profile.primary_diagnosis,
                json.dumps(profile.known_allergens, ensure_ascii=False),
                profile.safe_post_meal_hours,
                profile.epipen_name,
                profile.epipen_expiry,
                profile.inhaler_name,
                profile.notes
            ))
            conn.commit()

    def get_patient_profile(self, patient_id: str = "default_patient") -> PatientProfile:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM patient_profile WHERE id = ?", (patient_id,))
            row = cur.fetchone()
            if not row:
                default_p = PatientProfile(id=patient_id)
                self.save_patient_profile(default_p)
                return default_p

            known_allergens = json.loads(row["known_allergens"]) if row["known_allergens"] else []
            return PatientProfile(
                id=row["id"],
                name=row["name"],
                total_ige=row["total_ige"],
                primary_diagnosis=row["primary_diagnosis"],
                known_allergens=known_allergens,
                safe_post_meal_hours=row["safe_post_meal_hours"],
                epipen_name=row["epipen_name"],
                epipen_expiry=row["epipen_expiry"],
                inhaler_name=row["inhaler_name"],
                notes=row["notes"]
            )

    def save_episode(self, episode: Episode, patient_id: str = "default_patient"):
        with self._get_connection() as conn:
            cur = conn.cursor()
            # 1. episodes 테이블
            cur.execute("""
            INSERT OR REPLACE INTO episodes 
            (id, patient_id, incident_date, onset_time, suspected_triggers, cofactors, photo_attached, special_notes, raw_markdown_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                episode.id,
                patient_id,
                episode.incident_date,
                episode.onset_time,
                episode.suspected_triggers,
                episode.cofactors,
                1 if episode.photo_attached else 0,
                episode.special_notes,
                episode.raw_markdown_path
            ))

            # 2. timeline_events 삭제 후 재삽입
            cur.execute("DELETE FROM timeline_events WHERE episode_id = ?", (episode.id,))
            for ev in episode.timeline:
                cur.execute("""
                INSERT INTO timeline_events 
                (episode_id, time_str, event_type, title, description, allergen_tags)
                VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    episode.id,
                    ev.time_str,
                    ev.event_type.name,
                    ev.title,
                    ev.description,
                    json.dumps(ev.allergen_tags, ensure_ascii=False)
                ))

            # 3. symptom_assessments
            s = episode.symptoms
            cur.execute("""
            INSERT OR REPLACE INTO symptom_assessments
            (episode_id, skin_rash, skin_pruritus, skin_flushing, skin_angioedema,
             resp_dyspnea, resp_wheezing, resp_stridor, resp_cough,
             card_dizziness, card_visual_loss, card_headache, card_syncope,
             gi_pain, gi_vomiting, gi_diarrhea, affected_organ_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                episode.id,
                1 if s.skin_rash else 0,
                1 if s.skin_pruritus else 0,
                1 if s.skin_flushing else 0,
                1 if s.skin_angioedema else 0,
                1 if s.resp_dyspnea else 0,
                1 if s.resp_wheezing else 0,
                1 if s.resp_stridor else 0,
                1 if s.resp_cough else 0,
                1 if s.card_dizziness else 0,
                1 if s.card_visual_loss else 0,
                1 if s.card_headache else 0,
                1 if s.card_syncope else 0,
                1 if s.gi_pain else 0,
                1 if s.gi_vomiting else 0,
                1 if s.gi_diarrhea else 0,
                s.affected_organ_count
            ))

            # 4. emergency_responses
            em = episode.emergency
            cur.execute("""
            INSERT OR REPLACE INTO emergency_responses
            (episode_id, epinephrine_used, epinephrine_time, inhaler_used, inhaler_time, other_meds, resolution_time, biphasic_recurrence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                episode.id,
                1 if em.epinephrine_used else 0,
                em.epinephrine_time,
                1 if em.inhaler_used else 0,
                em.inhaler_time,
                em.other_meds,
                em.resolution_time,
                1 if em.biphasic_recurrence else 0
            ))
            conn.commit()

        # 자동 스냅샷 저장
        self.create_snapshot()

    def get_episode(self, episode_id: str) -> Optional[Episode]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,))
            ep_row = cur.fetchone()
            if not ep_row:
                return None

            # timeline
            cur.execute("SELECT * FROM timeline_events WHERE episode_id = ? ORDER BY id ASC", (episode_id,))
            tl_rows = cur.fetchall()
            timeline = []
            for tr in tl_rows:
                timeline.append(
                    TimelineEvent(
                        time_str=tr["time_str"],
                        event_type=EventType[tr["event_type"]],
                        title=tr["title"],
                        description=tr["description"],
                        allergen_tags=json.loads(tr["allergen_tags"]) if tr["allergen_tags"] else []
                    )
                )

            # symptoms
            cur.execute("SELECT * FROM symptom_assessments WHERE episode_id = ?", (episode_id,))
            sr = cur.fetchone()
            symptoms = SymptomAssessment()
            if sr:
                symptoms.skin_rash = bool(sr["skin_rash"])
                symptoms.skin_pruritus = bool(sr["skin_pruritus"])
                symptoms.skin_flushing = bool(sr["skin_flushing"])
                symptoms.skin_angioedema = bool(sr["skin_angioedema"])
                symptoms.resp_dyspnea = bool(sr["resp_dyspnea"])
                symptoms.resp_wheezing = bool(sr["resp_wheezing"])
                symptoms.resp_stridor = bool(sr["resp_stridor"])
                symptoms.resp_cough = bool(sr["resp_cough"])
                symptoms.card_dizziness = bool(sr["card_dizziness"])
                symptoms.card_visual_loss = bool(sr["card_visual_loss"])
                symptoms.card_headache = bool(sr["card_headache"])
                symptoms.card_syncope = bool(sr["card_syncope"])
                symptoms.gi_pain = bool(sr["gi_pain"])
                symptoms.gi_vomiting = bool(sr["gi_vomiting"])
                symptoms.gi_diarrhea = bool(sr["gi_diarrhea"])

            # emergency
            cur.execute("SELECT * FROM emergency_responses WHERE episode_id = ?", (episode_id,))
            er = cur.fetchone()
            emergency = EmergencyResponse()
            if er:
                emergency.epinephrine_used = bool(er["epinephrine_used"])
                emergency.epinephrine_time = er["epinephrine_time"]
                emergency.inhaler_used = bool(er["inhaler_used"])
                emergency.inhaler_time = er["inhaler_time"]
                emergency.other_meds = er["other_meds"]
                emergency.resolution_time = er["resolution_time"]
                emergency.biphasic_recurrence = bool(er["biphasic_recurrence"])

            return Episode(
                id=ep_row["id"],
                incident_date=ep_row["incident_date"],
                onset_time=ep_row["onset_time"],
                suspected_triggers=ep_row["suspected_triggers"],
                cofactors=ep_row["cofactors"],
                photo_attached=bool(ep_row["photo_attached"]),
                timeline=timeline,
                symptoms=symptoms,
                emergency=emergency,
                special_notes=ep_row["special_notes"],
                raw_markdown_path=ep_row["raw_markdown_path"]
            )

    def list_all_episodes(self) -> List[Episode]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM episodes ORDER BY incident_date DESC, onset_time DESC")
            rows = cur.fetchall()
            return [self.get_episode(r["id"]) for r in rows if r["id"]]

    def create_snapshot(self) -> str:
        """Takes a timestamped snapshot of the current SQLite database."""
        timestamp = now_kst().strftime("%Y%m%d_%H%M%S")
        snapshot_filename = f"sentinel_snapshot_{timestamp}.db"
        snapshot_path = os.path.join(self.backup_dir, snapshot_filename)
        if os.path.exists(self.db_path):
            shutil.copy2(self.db_path, snapshot_path)
        return snapshot_path

    def list_backups(self) -> List[Dict[str, Any]]:
        """Lists snapshot backup files in backup_dir sorted newest first."""
        if not os.path.exists(self.backup_dir):
            return []
        items = []
        for fname in os.listdir(self.backup_dir):
            fpath = os.path.join(self.backup_dir, fname)
            if os.path.isfile(fpath) and (fname.endswith(".db") or fname.endswith(".json")):
                st = os.stat(fpath)
                items.append({
                    "filename": fname,
                    "size_bytes": st.st_size,
                    "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "type": "SQLite DB" if fname.endswith(".db") else "JSON Export"
                })
        items.sort(key=lambda x: x["modified_at"], reverse=True)
        return items

    def rehydrate_from_markdown_directory(self, hist_dir: str = "hist") -> int:
        """
        [100% Disaster Recovery]
        Scans all markdown files in hist_dir, parses them, and hydrates the SQLite database.
        Returns the count of successfully rehydrated episodes.
        """
        if not os.path.exists(hist_dir):
            return 0

        count = 0
        for entry in os.listdir(hist_dir):
            full_path = os.path.join(hist_dir, entry)
            if os.path.isfile(full_path) and not entry.startswith(".") and entry.endswith(".md"):
                try:
                    profile, episode = HistParser.parse_file(full_path)
                    self.save_patient_profile(profile)
                    self.save_episode(episode)
                    count += 1
                except Exception as e:
                    print(f"Error parsing file {full_path}: {e}")
        return count

    # ------------------ 타이머 지속성 및 히스토리 메서드 ------------------
    HIGH_RISK_ALLERGENS = {"밀가루", "새우", "갑각류", "계란"}
    ALCOHOL_TAGS = {"알코올", "음주"}

    @staticmethod
    def _parse_timestamp(ts_str: Optional[str]) -> Optional[datetime]:
        if not ts_str:
            return None
        s = str(ts_str).strip()
        try:
            return datetime.fromisoformat(s.replace("Z", ""))
        except Exception:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(s[:len(fmt) + 2].strip(), fmt)
            except Exception:
                continue
        return None

    @staticmethod
    def _parse_hhmm(time_str: Optional[str]):
        if not time_str:
            return None
        s = str(time_str).strip()
        parts = s.split(":")
        if len(parts) < 2:
            return None
        try:
            h = int(parts[0])
            m = int(parts[1])
            if 0 <= h <= 23 and 0 <= m <= 59:
                return h, m
        except ValueError:
            pass
        return None

    @classmethod
    def _resolve_meal_date(
        cls,
        meal_time: Optional[str],
        meal_date: Optional[str] = None,
        reference_dt: Optional[datetime] = None,
    ) -> str:
        """
        Resolves the meal date (YYYY-MM-DD).
        - If explicit valid YYYY-MM-DD is provided, uses it.
        - Otherwise uses reference_dt (default now_kst()), shifting to previous day only when
          meal_time is more than 6 hours ahead of reference_dt's clock time
          (e.g., recording yesterday's 22:50 dinner at 11:01 the next morning, without
          misclassifying same-day edits like recording at 14:40 and updating meal_time to 17:30).
        """
        if meal_date:
            s = str(meal_date).strip()[:10]
            try:
                datetime.strptime(s, "%Y-%m-%d")
                return s
            except ValueError:
                pass

        ref = reference_dt or now_kst()
        hm = cls._parse_hhmm(meal_time)
        if hm is not None:
            h, m = hm
            same_day_dt = ref.replace(hour=h, minute=m, second=0, microsecond=0)
            if same_day_dt > ref + timedelta(hours=6):
                return (ref - timedelta(days=1)).strftime("%Y-%m-%d")
        return ref.strftime("%Y-%m-%d")

    @staticmethod
    def _extract_cofactor_tags_from_condition(
        cold_flu_active: bool,
        menstruation_active: bool,
        nsaids_taken: bool,
        fatigue_level: int = 1
    ) -> List[str]:
        tags = []
        if cold_flu_active:
            tags.append("감기")
        if menstruation_active:
            tags.append("생리")
        if nsaids_taken:
            tags.append("NSAIDs")
        if int(fatigue_level or 1) >= 4:
            tags.append("고피로")
        return tags

    @classmethod
    def _compute_timer_buffers(
        cls,
        safe_hours: float,
        allergen_tags: Optional[List[str]] = None,
        cofactor_tags: Optional[List[str]] = None
    ):
        """Computes (allergen_buffer_hours, alcohol_buffer_hours, cofactor_buffer_hours, effective_safe_hours)."""
        algs = allergen_tags or []
        cofs = cofactor_tags or []
        alg_buf = 1.0 if any(a in cls.HIGH_RISK_ALLERGENS for a in algs) else 0.0
        alc_buf = 1.0 if any(a in cls.ALCOHOL_TAGS for a in algs) else 0.0
        cof_buf = 0.5 if len(cofs) > 0 else 0.0
        eff = round(float(safe_hours) + alg_buf + alc_buf + cof_buf, 2)
        return alg_buf, alc_buf, cof_buf, eff

    @classmethod
    def _compute_initial_notification_flags(
        cls,
        meal_date: Optional[str],
        meal_time: Optional[str],
        effective_safe_hours: float,
        reference_dt: Optional[datetime] = None,
    ):
        """Returns (notified_danger_end, notified_safe_end) so already-passed milestones do not fire stale pushes."""
        ref = reference_dt or now_kst()
        resolved_date = cls._resolve_meal_date(meal_time, meal_date, reference_dt=ref)
        hm = cls._parse_hhmm(meal_time)
        if hm is None:
            return 0, 0
        try:
            meal_dt = datetime.strptime(resolved_date, "%Y-%m-%d").replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
        except ValueError:
            return 0, 0
        elapsed_hours = (ref - meal_dt).total_seconds() / 3600.0
        n_danger = 1 if elapsed_hours >= 2.0 else 0
        n_safe = 1 if elapsed_hours >= float(effective_safe_hours) else 0
        return n_danger, n_safe

    def save_active_timer(
        self,
        meal_time: str,
        safe_hours: float = 4.0,
        allergen_tags: Optional[List[str]] = None,
        meal_type: str = "식사",
        meal_desc: str = "",
        is_active: bool = True,
        current_history_id: Optional[int] = None,
        cofactor_tags: Optional[List[str]] = None,
        meal_date: Optional[str] = None,
    ):
        fixed_safe_hours = self.FIXED_BASE_SAFE_HOURS
        resolved_algs = list(allergen_tags) if allergen_tags is not None else []
        resolved_cofs = list(cofactor_tags) if cofactor_tags is not None else []
        alg_buf, alc_buf, cof_buf, eff_hours = self._compute_timer_buffers(fixed_safe_hours, resolved_algs, resolved_cofs)
        now_dt = now_kst()
        resolved_date = self._resolve_meal_date(meal_time, meal_date, reference_dt=now_dt)
        n_danger, n_safe = self._compute_initial_notification_flags(
            resolved_date, meal_time, eff_hours, reference_dt=now_dt
        )
        with self._get_connection() as conn:
            cur = conn.cursor()
            if current_history_id is None:
                cur.execute("SELECT current_history_id FROM active_timer_state WHERE id = 1")
                existing = cur.fetchone()
                if existing and "current_history_id" in existing.keys():
                    current_history_id = existing["current_history_id"]
            cur.execute("""
            INSERT OR REPLACE INTO active_timer_state
            (id, meal_date, meal_time, safe_hours, allergen_buffer_hours, alcohol_buffer_hours, cofactor_buffer_hours,
             cofactor_tags, effective_safe_hours, allergen_tags, meal_type, meal_desc, is_active, current_history_id,
             notified_danger_end, notified_safe_end, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                resolved_date,
                meal_time,
                fixed_safe_hours,
                alg_buf,
                alc_buf,
                cof_buf,
                json.dumps(resolved_cofs, ensure_ascii=False),
                eff_hours,
                json.dumps(resolved_algs, ensure_ascii=False),
                meal_type,
                meal_desc,
                1 if is_active else 0,
                current_history_id,
                n_danger,
                n_safe,
            ))
            conn.commit()

    @staticmethod
    def _meal_sort_key(meal_date: Optional[str], meal_time: Optional[str]) -> tuple:
        return (str(meal_date or "").strip()[:10], str(meal_time or "").strip()[:5])

    def _promote_latest_history_if_newer(self, conn: sqlite3.Connection) -> bool:
        """
        If active_timer_state is active (is_active=1) but timer_history_logs contains
        a strictly newer meal (by meal_date, meal_time), promotes that latest meal to
        active_timer_state so the countdown and push notifications stay in sync.
        """
        cur = conn.cursor()
        cur.execute("SELECT * FROM active_timer_state WHERE id = 1")
        act = cur.fetchone()
        if not act or not act["is_active"]:
            return False

        cur.execute("""
            SELECT * FROM timer_history_logs
            ORDER BY COALESCE(NULLIF(TRIM(meal_date), ''), substr(recorded_at, 1, 10)) DESC,
                     meal_time DESC,
                     id DESC
            LIMIT 1
        """)
        latest = cur.fetchone()
        if not latest:
            return False

        act_date = act["meal_date"] or self._resolve_meal_date(
            act["meal_time"], None, reference_dt=self._parse_timestamp(act["updated_at"]) or now_kst()
        )
        lat_date = latest["meal_date"] or self._resolve_meal_date(
            latest["meal_time"], None, reference_dt=self._parse_timestamp(latest["recorded_at"]) or now_kst()
        )

        if self._meal_sort_key(lat_date, latest["meal_time"]) <= self._meal_sort_key(act_date, act["meal_time"]):
            return False

        algs = json.loads(latest["allergen_tags"]) if latest["allergen_tags"] else []
        cofs = json.loads(latest["cofactor_tags"]) if ("cofactor_tags" in latest.keys() and latest["cofactor_tags"]) else []
        alg_buf, alc_buf, cof_buf, eff_hours = self._compute_timer_buffers(
            self.FIXED_BASE_SAFE_HOURS, algs, cofs
        )
        n_danger, n_safe = self._compute_initial_notification_flags(lat_date, latest["meal_time"], eff_hours)
        cur.execute("""
            UPDATE active_timer_state
            SET meal_date = ?, meal_time = ?, safe_hours = ?,
                allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?,
                cofactor_tags = ?, effective_safe_hours = ?, allergen_tags = ?,
                meal_type = ?, meal_desc = ?, current_history_id = ?,
                notified_danger_end = ?, notified_safe_end = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
        """, (
            lat_date,
            latest["meal_time"],
            self.FIXED_BASE_SAFE_HOURS,
            alg_buf,
            alc_buf,
            cof_buf,
            json.dumps(cofs, ensure_ascii=False),
            eff_hours,
            json.dumps(algs, ensure_ascii=False),
            latest["meal_type"] if "meal_type" in latest.keys() else "식사",
            latest["meal_desc"] if "meal_desc" in latest.keys() else "",
            latest["id"],
            n_danger,
            n_safe,
        ))
        return True

    def get_active_timer(self) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            if self._promote_latest_history_if_newer(conn):
                conn.commit()
            cur = conn.cursor()
            cur.execute("SELECT * FROM active_timer_state WHERE id = 1")
            row = cur.fetchone()
            if not row or not row["is_active"]:
                return None
            algs = json.loads(row["allergen_tags"]) if row["allergen_tags"] else []
            cofs = json.loads(row["cofactor_tags"]) if ("cofactor_tags" in row.keys() and row["cofactor_tags"]) else []
            alg_buf, alc_buf, cof_buf, calc_eff = self._compute_timer_buffers(float(row["safe_hours"] or 4.0), algs, cofs)
            raw_date = row["meal_date"] if ("meal_date" in row.keys() and row["meal_date"]) else None
            resolved_date = self._resolve_meal_date(row["meal_time"], raw_date, reference_dt=self._parse_timestamp(row["updated_at"]) or now_kst())
            return {
                "meal_date": resolved_date,
                "meal_time": row["meal_time"],
                "safe_hours": row["safe_hours"],
                "allergen_buffer_hours": row["allergen_buffer_hours"] if ("allergen_buffer_hours" in row.keys() and row["allergen_buffer_hours"] is not None) else alg_buf,
                "alcohol_buffer_hours": row["alcohol_buffer_hours"] if ("alcohol_buffer_hours" in row.keys() and row["alcohol_buffer_hours"] is not None) else alc_buf,
                "cofactor_buffer_hours": row["cofactor_buffer_hours"] if ("cofactor_buffer_hours" in row.keys() and row["cofactor_buffer_hours"] is not None) else cof_buf,
                "cofactor_tags": cofs,
                "effective_safe_hours": row["effective_safe_hours"] if ("effective_safe_hours" in row.keys() and row["effective_safe_hours"] is not None) else calc_eff,
                "allergen_tags": algs,
                "meal_type": row["meal_type"] if "meal_type" in row.keys() else "식사",
                "meal_desc": row["meal_desc"] if "meal_desc" in row.keys() else "",
                "is_active": bool(row["is_active"]),
                "current_history_id": row["current_history_id"] if "current_history_id" in row.keys() else None,
                "notified_danger_end": bool(row["notified_danger_end"]) if "notified_danger_end" in row.keys() else False,
                "notified_safe_end": bool(row["notified_safe_end"]) if "notified_safe_end" in row.keys() else False,
                "updated_at": row["updated_at"]
            }

    def mark_active_timer_notified(
        self,
        danger_end: Optional[bool] = None,
        safe_end: Optional[bool] = None,
    ):
        sets = []
        params = []
        if danger_end is not None:
            sets.append("notified_danger_end = ?")
            params.append(1 if danger_end else 0)
        if safe_end is not None:
            sets.append("notified_safe_end = ?")
            params.append(1 if safe_end else 0)
        if not sets:
            return
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(f"UPDATE active_timer_state SET {', '.join(sets)} WHERE id = 1", params)
            conn.commit()

    def clear_active_timer(self):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "UPDATE active_timer_state SET is_active = 0, current_history_id = NULL, notified_danger_end = 0, notified_safe_end = 0 WHERE id = 1"
            )
            conn.commit()

    def log_timer_history(
        self,
        meal_time: str,
        safe_hours: float = 4.0,
        allergen_tags: Optional[List[str]] = None,
        meal_type: str = "식사",
        meal_desc: str = "",
        zone_recorded: str = "",
        message: str = "",
        cofactor_tags: Optional[List[str]] = None,
        meal_date: Optional[str] = None,
        link_active_timer: bool = True,
    ) -> int:
        fixed_safe_hours = self.FIXED_BASE_SAFE_HOURS
        resolved_algs = list(allergen_tags) if allergen_tags is not None else []
        resolved_cofs = list(cofactor_tags) if cofactor_tags is not None else []
        alg_buf, alc_buf, cof_buf, eff_hours = self._compute_timer_buffers(fixed_safe_hours, resolved_algs, resolved_cofs)
        now_dt = now_kst()
        now_local_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        resolved_date = self._resolve_meal_date(meal_time, meal_date, reference_dt=now_dt)
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO timer_history_logs
            (meal_date, meal_time, safe_hours, allergen_buffer_hours, alcohol_buffer_hours, cofactor_buffer_hours,
             cofactor_tags, effective_safe_hours, allergen_tags, meal_type, meal_desc, zone_recorded, message, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                resolved_date,
                meal_time,
                fixed_safe_hours,
                alg_buf,
                alc_buf,
                cof_buf,
                json.dumps(resolved_cofs, ensure_ascii=False),
                eff_hours,
                json.dumps(resolved_algs, ensure_ascii=False),
                meal_type,
                meal_desc,
                zone_recorded,
                message,
                now_local_str
            ))
            new_id = cur.lastrowid
            if link_active_timer:
                # 활성 타이머에 최신 이력 ID 연결 (과거 식사 단독 기록 시에는 기존 활성 타이머 유지)
                cur.execute("UPDATE active_timer_state SET current_history_id = ? WHERE id = 1", (new_id,))
            self._promote_latest_history_if_newer(conn)
            conn.commit()
            return new_id

    def update_timer_history(
        self,
        history_id: int,
        meal_type: Optional[str] = None,
        meal_desc: Optional[str] = None,
        meal_time: Optional[str] = None,
        safe_hours: Optional[float] = None,
        allergen_tags: Optional[List[str]] = None,
        cofactor_tags: Optional[List[str]] = None,
        meal_date: Optional[str] = None,
    ) -> bool:
        """Updates meal/timer fields on an existing timer_history_logs row and recalculates effective safe hours."""
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM timer_history_logs WHERE id = ?", (history_id,))
            row = cur.fetchone()
            if not row:
                return False

            new_type = meal_type if meal_type is not None else row["meal_type"]
            new_desc = meal_desc if meal_desc is not None else row["meal_desc"]
            new_time = meal_time if meal_time is not None else row["meal_time"]
            existing_date = row["meal_date"] if ("meal_date" in row.keys() and row["meal_date"]) else None
            new_date = self._resolve_meal_date(
                new_time,
                meal_date if meal_date is not None else existing_date,
                reference_dt=self._parse_timestamp(row["recorded_at"]) or now_kst(),
            )
            new_hours = self.FIXED_BASE_SAFE_HOURS

            existing_algs = json.loads(row["allergen_tags"]) if row["allergen_tags"] else []
            new_algs_list = list(allergen_tags) if allergen_tags is not None else existing_algs
            new_tags = json.dumps(new_algs_list, ensure_ascii=False)

            existing_cofs = json.loads(row["cofactor_tags"]) if ("cofactor_tags" in row.keys() and row["cofactor_tags"]) else []
            new_cofs_list = list(cofactor_tags) if cofactor_tags is not None else existing_cofs
            new_cofs_json = json.dumps(new_cofs_list, ensure_ascii=False)

            alg_buf, alc_buf, cof_buf, eff_hours = self._compute_timer_buffers(new_hours, new_algs_list, new_cofs_list)

            cur.execute("""
            UPDATE timer_history_logs
            SET meal_date = ?, meal_type = ?, meal_desc = ?, meal_time = ?, safe_hours = ?,
                allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?,
                cofactor_tags = ?, effective_safe_hours = ?, allergen_tags = ?
            WHERE id = ?
            """, (new_date, new_type, new_desc, new_time, new_hours, alg_buf, alc_buf, cof_buf, new_cofs_json, eff_hours, new_tags, history_id))

            # 현재 활성 타이머가 이 이력과 연결되어 있다면 활성 타이머 상태 및 알림 플래그도 함께 동기화
            n_danger, n_safe = self._compute_initial_notification_flags(new_date, new_time, eff_hours)
            cur.execute("""
            UPDATE active_timer_state
            SET meal_date = ?, meal_type = ?, meal_desc = ?, meal_time = ?, safe_hours = ?,
                allergen_buffer_hours = ?, alcohol_buffer_hours = ?, cofactor_buffer_hours = ?,
                cofactor_tags = ?, effective_safe_hours = ?, allergen_tags = ?,
                notified_danger_end = ?, notified_safe_end = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1 AND current_history_id = ?
            """, (new_date, new_type, new_desc, new_time, new_hours, alg_buf, alc_buf, cof_buf, new_cofs_json, eff_hours, new_tags, n_danger, n_safe, history_id))

            self._promote_latest_history_if_newer(conn)
            conn.commit()
            return True

    def get_timer_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT * FROM timer_history_logs
                ORDER BY COALESCE(NULLIF(TRIM(meal_date), ''), substr(recorded_at, 1, 10)) DESC,
                         meal_time DESC,
                         id DESC
                LIMIT ?
            """, (limit,))
            rows = cur.fetchall()
            logs = []
            for r in rows:
                algs = json.loads(r["allergen_tags"]) if r["allergen_tags"] else []
                cofs = json.loads(r["cofactor_tags"]) if ("cofactor_tags" in r.keys() and r["cofactor_tags"]) else []
                alg_buf, alc_buf, cof_buf, calc_eff = self._compute_timer_buffers(float(r["safe_hours"] or 4.0), algs, cofs)
                raw_date = r["meal_date"] if ("meal_date" in r.keys() and r["meal_date"]) else None
                resolved_date = self._resolve_meal_date(r["meal_time"], raw_date, reference_dt=self._parse_timestamp(r["recorded_at"]) or now_kst())
                logs.append({
                    "id": r["id"],
                    "meal_date": resolved_date,
                    "meal_time": r["meal_time"],
                    "safe_hours": r["safe_hours"],
                    "allergen_buffer_hours": r["allergen_buffer_hours"] if ("allergen_buffer_hours" in r.keys() and r["allergen_buffer_hours"] is not None) else alg_buf,
                    "alcohol_buffer_hours": r["alcohol_buffer_hours"] if ("alcohol_buffer_hours" in r.keys() and r["alcohol_buffer_hours"] is not None) else alc_buf,
                    "cofactor_buffer_hours": r["cofactor_buffer_hours"] if ("cofactor_buffer_hours" in r.keys() and r["cofactor_buffer_hours"] is not None) else cof_buf,
                    "cofactor_tags": cofs,
                    "effective_safe_hours": r["effective_safe_hours"] if ("effective_safe_hours" in r.keys() and r["effective_safe_hours"] is not None) else calc_eff,
                    "allergen_tags": algs,
                    "meal_type": r["meal_type"] if "meal_type" in r.keys() else "식사",
                    "meal_desc": r["meal_desc"] if "meal_desc" in r.keys() else "",
                    "zone_recorded": r["zone_recorded"],
                    "message": r["message"],
                    "recorded_at": r["recorded_at"]
                })
            return logs

    def delete_timer_history(self, history_id: int) -> bool:
        """Deletes a specific timer history log entry."""
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM timer_history_logs WHERE id = ?", (history_id,))
            deleted = cur.rowcount > 0
            cur.execute("UPDATE active_timer_state SET current_history_id = NULL WHERE id = 1 AND current_history_id = ?", (history_id,))
            conn.commit()
            return deleted

    # ------------------ PWA Web Push 설정 및 구독 관리 ------------------
    def get_push_vapid_config(self) -> Optional[Dict[str, str]]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT public_key, private_key_pem, subject FROM push_vapid_config WHERE id = 1")
            row = cur.fetchone()
            if not row:
                return None
            return {
                "public_key": row["public_key"],
                "private_key_pem": row["private_key_pem"],
                "subject": row["subject"],
            }

    def save_push_vapid_config(self, public_key: str, private_key_pem: str, subject: str):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT OR REPLACE INTO push_vapid_config (id, public_key, private_key_pem, subject)
            VALUES (1, ?, ?, ?)
            """, (public_key, private_key_pem, subject))
            conn.commit()

    def upsert_push_subscription(
        self,
        user_id: int,
        endpoint: str,
        p256dh: str,
        auth: str,
        user_agent: str = "",
    ) -> int:
        now_str = now_kst().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, user_agent, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(endpoint) DO UPDATE SET
                user_id = excluded.user_id,
                p256dh = excluded.p256dh,
                auth = excluded.auth,
                user_agent = excluded.user_agent,
                updated_at = excluded.updated_at
            """, (int(user_id), endpoint.strip(), p256dh.strip(), auth.strip(), (user_agent or "")[:255], now_str, now_str))
            cur.execute("SELECT id FROM push_subscriptions WHERE endpoint = ?", (endpoint.strip(),))
            row = cur.fetchone()
            conn.commit()
            return int(row["id"]) if row else 0

    def delete_push_subscription(self, endpoint: str, user_id: Optional[int] = None) -> bool:
        with self._get_connection() as conn:
            cur = conn.cursor()
            if user_id is not None:
                cur.execute(
                    "DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?",
                    (endpoint.strip(), int(user_id)),
                )
            else:
                cur.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint.strip(),))
            conn.commit()
            return cur.rowcount > 0

    def list_push_subscriptions(
        self,
        user_id: Optional[int] = None,
        allowed_roles: tuple = ("patient", "admin"),
    ) -> List[Dict[str, Any]]:
        """Lists active push subscriptions restricted to APPROVED users in allowed_roles (patient + admin)."""
        with self._get_connection() as conn:
            cur = conn.cursor()
            has_users = (
                cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
                is not None
            )
            params: List[Any] = []
            if has_users and allowed_roles:
                role_placeholders = ",".join("?" for _ in allowed_roles)
                sql = f"""
                SELECT ps.id, ps.user_id, ps.endpoint, ps.p256dh, ps.auth, ps.user_agent, ps.updated_at,
                       u.username, u.role
                FROM push_subscriptions ps
                INNER JOIN users u ON u.id = ps.user_id
                WHERE u.status = 'APPROVED' AND u.role IN ({role_placeholders})
                """
                params.extend(allowed_roles)
                if user_id is not None:
                    sql += " AND ps.user_id = ?"
                    params.append(int(user_id))
                sql += " ORDER BY ps.id DESC"
            else:
                sql = "SELECT id, user_id, endpoint, p256dh, auth, user_agent, updated_at FROM push_subscriptions"
                if user_id is not None:
                    sql += " WHERE user_id = ?"
                    params.append(int(user_id))
                sql += " ORDER BY id DESC"

            rows = cur.execute(sql, params).fetchall()
            return [
                {
                    "id": r["id"],
                    "user_id": r["user_id"],
                    "endpoint": r["endpoint"],
                    "keys": {"p256dh": r["p256dh"], "auth": r["auth"]},
                    "user_agent": r["user_agent"] or "",
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]

    # ------------------ 식단 데이터 분석 ------------------
    def get_meal_analytics(self, episodes: Optional[List[Episode]] = None) -> Dict[str, Any]:
        """Analyzes logged meal/timer data and cross-references with episodes."""
        logs = self.get_timer_history(limit=500)
        if episodes is None:
            episodes = self.list_all_episodes()

        meal_type_counts = Counter()
        allergen_counts = Counter()
        cofactor_counts = Counter()
        cofactor_exposed_count = 0
        menu_counts = Counter()
        menu_allergens: Dict[str, List[str]] = {}
        allergen_free_count = 0

        # 에피소드 날짜 집합 (YYYY-MM-DD 및 YYYYMMDD)
        episode_dates = set()
        episode_triggers_text = []
        for ep in episodes:
            if ep.id and len(ep.id) == 8 and ep.id.isdigit():
                episode_dates.add(f"{ep.id[:4]}-{ep.id[4:6]}-{ep.id[6:8]}")
                episode_dates.add(ep.id)
            if ep.suspected_triggers:
                episode_triggers_text.append(ep.suspected_triggers)

        correlated_meals = []
        compound_risk_meals = []
        eff_hours_sum = 0.0
        recent_7d_cutoff = now_kst() - timedelta(days=7)
        recent_7d_total = 0
        recent_7d_allergen = 0
        meal_type_allergen_counts = Counter()
        meal_type_eff_sums: Dict[str, float] = {}

        for l in logs:
            mtype = l.get("meal_type") or "식사"
            meal_type_counts[mtype] += 1

            eff_h = float(l.get("effective_safe_hours") or l.get("safe_hours") or 4.0)
            eff_hours_sum += eff_h
            meal_type_eff_sums[mtype] = meal_type_eff_sums.get(mtype, 0.0) + eff_h

            tags = l.get("allergen_tags") or []
            cof_tags = l.get("cofactor_tags") or []
            has_alg = len(tags) > 0
            has_food_alg = any(t in self.HIGH_RISK_ALLERGENS for t in tags)
            has_alc = any(t in self.ALCOHOL_TAGS for t in tags)
            has_cof = len(cof_tags) > 0 or float(l.get("cofactor_buffer_hours") or 0.0) > 0
            is_compound = (has_food_alg and (has_cof or has_alc)) or (has_alc and has_cof)

            if has_alg:
                meal_type_allergen_counts[mtype] += 1
                for t in tags:
                    allergen_counts[t] += 1
            else:
                allergen_free_count += 1

            if has_cof:
                cofactor_exposed_count += 1
                for ct in cof_tags:
                    cofactor_counts[ct] += 1

            rec_dt = self._parse_timestamp(l.get("recorded_at"))
            meal_date_str = str(l.get("meal_date") or "").strip()[:10]
            if not meal_date_str:
                meal_date_str = rec_dt.strftime("%Y-%m-%d") if rec_dt else str(l.get("recorded_at") or "")[:10]

            meal_dt = self._parse_timestamp(f"{meal_date_str} {l.get('meal_time') or '00:00'}") or rec_dt
            if meal_dt and meal_dt >= recent_7d_cutoff:
                recent_7d_total += 1
                if has_alg:
                    recent_7d_allergen += 1

            desc = (l.get("meal_desc") or "").strip()
            if desc:
                menu_counts[desc] += 1
                if desc not in menu_allergens and tags:
                    menu_allergens[desc] = tags

            if is_compound:
                compound_risk_meals.append({
                    "id": l["id"],
                    "meal_date": meal_date_str,
                    "meal_time": l.get("meal_time") or "",
                    "recorded_at": l["recorded_at"],
                    "meal_type": mtype,
                    "meal_desc": desc or "(메뉴 미기재)",
                    "allergen_tags": tags,
                    "cofactor_tags": cof_tags,
                    "effective_safe_hours": round(eff_h, 1)
                })

            date_match = meal_date_str in episode_dates
            trigger_match = bool(desc) and any(
                (desc in trig or any(tok in trig for tok in desc.split() if len(tok) >= 2))
                for trig in episode_triggers_text
            )
            if date_match or trigger_match:
                correlated_meals.append({
                    "id": l["id"],
                    "meal_date": meal_date_str,
                    "meal_time": l.get("meal_time") or "",
                    "recorded_at": l["recorded_at"],
                    "meal_type": mtype,
                    "meal_desc": desc or "(메뉴 미기재)",
                    "allergen_tags": tags,
                    "reason": "발생 당일 기록" if date_match else "과거 에피소드 추정 유발식 유사"
                })

        frequent_meals = [
            {
                "meal_desc": name,
                "count": cnt,
                "allergen_tags": menu_allergens.get(name, [])
            }
            for name, cnt in menu_counts.most_common(10)
        ]

        meal_type_risk = []
        for mt in ["아침", "점심", "저녁", "간식/야식"]:
            cnt = meal_type_counts.get(mt, 0)
            alg_cnt = meal_type_allergen_counts.get(mt, 0)
            ratio = round((alg_cnt / cnt) * 100) if cnt > 0 else 0
            avg_h = round(meal_type_eff_sums.get(mt, 0.0) / cnt, 1) if cnt > 0 else 0.0
            meal_type_risk.append({
                "meal_type": mt,
                "total_count": cnt,
                "allergen_count": alg_cnt,
                "allergen_ratio": ratio,
                "avg_effective_hours": avg_h
            })

        avg_eff_hours = round(eff_hours_sum / len(logs), 1) if logs else 0.0

        # 최근 14일 일별 식단·알레르겐 노출 추이 계산
        today = now_kst().date()
        weekday_kr = ["월", "화", "수", "목", "금", "토", "일"]
        daily_map: Dict[str, Dict[str, Any]] = {}
        for offset in range(13, -1, -1):
            d = today - timedelta(days=offset)
            d_key = d.strftime("%Y-%m-%d")
            daily_map[d_key] = {
                "date": d_key,
                "label": d.strftime("%m/%d"),
                "weekday": weekday_kr[d.weekday()],
                "is_today": (offset == 0),
                "total_count": 0,
                "allergen_count": 0,
                "compound_count": 0,
                "has_episode": d_key in episode_dates,
                "status": "none",
                "meals": []
            }

        safe_menu_counts = Counter()
        caution_menu_counts = Counter()
        caution_menu_algs: Dict[str, List[str]] = {}

        for l in logs:
            tags = l.get("allergen_tags") or []
            cof_tags = l.get("cofactor_tags") or []
            has_alg = len(tags) > 0
            has_food_alg = any(t in self.HIGH_RISK_ALLERGENS for t in tags)
            has_alc = any(t in self.ALCOHOL_TAGS for t in tags)
            has_cof = len(cof_tags) > 0 or float(l.get("cofactor_buffer_hours") or 0.0) > 0
            is_compound = (has_food_alg and (has_cof or has_alc)) or (has_alc and has_cof)
            desc = (l.get("meal_desc") or "").strip()
            if desc:
                if has_alg:
                    caution_menu_counts[desc] += 1
                    if desc not in caution_menu_algs:
                        caution_menu_algs[desc] = tags
                else:
                    safe_menu_counts[desc] += 1

            rec_dt = self._parse_timestamp(l.get("recorded_at"))
            d_key = str(l.get("meal_date") or "").strip()[:10]
            if not d_key:
                d_key = rec_dt.strftime("%Y-%m-%d") if rec_dt else str(l.get("recorded_at") or "")[:10]
            if d_key in daily_map:
                entry = daily_map[d_key]
                entry["total_count"] += 1
                if has_alg:
                    entry["allergen_count"] += 1
                if is_compound:
                    entry["compound_count"] += 1
                entry["meals"].append({
                    "meal_type": l.get("meal_type") or "식사",
                    "meal_desc": desc or "(메뉴 미기재)",
                    "meal_date": d_key,
                    "meal_time": l.get("meal_time") or "",
                    "allergen_tags": tags,
                    "cofactor_tags": cof_tags,
                    "effective_safe_hours": round(float(l.get("effective_safe_hours") or l.get("safe_hours") or 4.0), 1)
                })

        daily_trend_14d = []
        recorded_days_14d = 0
        safe_days_14d = 0
        for d_key in sorted(daily_map.keys()):
            entry = daily_map[d_key]
            entry["meals"].sort(key=lambda m: m.get("meal_time") or "")
            if entry["total_count"] > 0:
                recorded_days_14d += 1
            if entry["has_episode"] or entry["compound_count"] > 0:
                entry["status"] = "danger"
            elif entry["allergen_count"] > 0:
                entry["status"] = "caution"
            elif entry["total_count"] > 0:
                entry["status"] = "safe"
                safe_days_14d += 1
            else:
                entry["status"] = "none"
            daily_trend_14d.append(entry)

        # 최근 연속 알레르겐 미포함(안전) 식사 수
        streak_safe_meals = 0
        for l in logs:
            if len(l.get("allergen_tags") or []) == 0:
                streak_safe_meals += 1
            else:
                break

        safe_menus = [
            {"meal_desc": name, "count": cnt}
            for name, cnt in safe_menu_counts.most_common(6)
        ]
        caution_menus = [
            {"meal_desc": name, "count": cnt, "allergen_tags": caution_menu_algs.get(name, [])}
            for name, cnt in caution_menu_counts.most_common(6)
        ]

        # 맞춤형 식단 관리 인사이트 생성
        insights = []
        if not logs:
            insights.append("식후 안전 타이머에 식사를 기록하면 최근 14일 안전 추이와 맞춤 식단 인사이트가 자동 분석됩니다.")
        else:
            if len(compound_risk_meals) > 0:
                insights.append(
                    f"알레르겐과 알코올(음주)·컨디션 보조인자가 겹친 복합 위험 식사가 {len(compound_risk_meals)}건 있습니다. 음주나 감기·생리·고피로·진통제 복용일에는 운동 간격을 충분히 확보하세요."
                )
            risky_mts = [m for m in meal_type_risk if m["total_count"] > 0 and m["allergen_count"] > 0]
            if risky_mts:
                top_mt = max(risky_mts, key=lambda x: (x["allergen_ratio"], x["allergen_count"]))
                insights.append(
                    f"'{top_mt['meal_type']}' 시간대의 알레르겐 포함률이 {top_mt['allergen_ratio']}%({top_mt['allergen_count']}/{top_mt['total_count']}회)로 가장 높습니다. 운동 전 {top_mt['meal_type']} 메뉴 선택에 특히 주의하세요."
                )
            if allergen_counts:
                top_alg, top_alg_cnt = allergen_counts.most_common(1)[0]
                if top_alg in self.ALCOHOL_TAGS:
                    insights.append(
                        f"가장 자주 기록된 주의 요인은 '{top_alg}'({top_alg_cnt}회)입니다. 음주는 장관 투과성을 높여 FDEIA 임계값을 낮추므로 음주 후 운동 제한 시간을 반드시 지켜주세요."
                    )
                else:
                    insights.append(
                        f"가장 자주 노출된 주의 알레르겐은 '{top_alg}'({top_alg_cnt}회)입니다. 외식 시 소스·튀김옷·육수 등 숨은 성분을 확인하세요."
                    )
            if streak_safe_meals >= 3:
                insights.append(
                    f"최근 {streak_safe_meals}끼 연속으로 주요 알레르겐 없이 안전하게 식사를 관리 중입니다."
                )

        return {
            "total_meals": len(logs),
            "allergen_free_count": allergen_free_count,
            "allergen_exposed_count": len(logs) - allergen_free_count,
            "cofactor_exposed_count": cofactor_exposed_count,
            "meal_type_counts": dict(meal_type_counts),
            "allergen_counts": dict(allergen_counts),
            "cofactor_counts": dict(cofactor_counts),
            "frequent_meals": frequent_meals,
            "correlated_meals": correlated_meals[:10],
            "daily_trend_14d": daily_trend_14d,
            "recorded_days_14d": recorded_days_14d,
            "safe_days_14d": safe_days_14d,
            "streak_safe_meals": streak_safe_meals,
            "safe_menus": safe_menus,
            "caution_menus": caution_menus,
            "insights": insights[:3],
            "risk_patterns": {
                "avg_effective_safe_hours": avg_eff_hours,
                "compound_risk_count": len(compound_risk_meals),
                "recent_7d_total": recent_7d_total,
                "recent_7d_allergen": recent_7d_allergen,
                "meal_type_risk": meal_type_risk,
                "compound_risk_meals": compound_risk_meals[:5]
            }
        }

    # ------------------ 데이터 무결성 검증 및 JSON 백업/복원 ------------------
    def verify_integrity(self, hist_dir: str = "hist") -> Dict[str, Any]:
        """Runs SQLite integrity check, hist/DB sync check, and clinical validation."""
        checks = []
        overall_ok = True

        # 1. SQLite PRAGMA integrity_check & row counts
        table_counts: Dict[str, int] = {}
        db_integrity = "unknown"
        db_size_bytes = os.path.getsize(self.db_path) if os.path.exists(self.db_path) else 0
        try:
            with self._get_connection() as conn:
                cur = conn.cursor()
                cur.execute("PRAGMA integrity_check;")
                res = cur.fetchone()
                db_integrity = res[0] if res else "error"
                for tbl in [
                    "patient_profile", "episodes", "timeline_events",
                    "symptom_assessments", "emergency_responses",
                    "timer_history_logs", "active_timer_state"
                ]:
                    cur.execute(f"SELECT COUNT(*) FROM {tbl}")
                    table_counts[tbl] = cur.fetchone()[0]
            if db_integrity != "ok":
                overall_ok = False
            checks.append({
                "name": "SQLite 데이터베이스 무결성 (PRAGMA integrity_check)",
                "status": "PASS" if db_integrity == "ok" else "FAIL",
                "detail": f"결과: {db_integrity} (파일 크기: {db_size_bytes:,} bytes)"
            })
        except Exception as e:
            overall_ok = False
            checks.append({
                "name": "SQLite 데이터베이스 무결성",
                "status": "FAIL",
                "detail": str(e)
            })

        # 2. hist/*.md vs DB 동기화 검증
        hist_files = []
        parse_errors = []
        if os.path.exists(hist_dir):
            for entry in sorted(os.listdir(hist_dir)):
                fpath = os.path.join(hist_dir, entry)
                if os.path.isfile(fpath) and not entry.startswith(".") and entry.endswith(".md"):
                    hist_files.append(entry)
                    try:
                        HistParser.parse_file(fpath)
                    except Exception as pe:
                        parse_errors.append(f"{entry}: {pe}")

        episodes = self.list_all_episodes()
        db_ep_ids = {ep.id for ep in episodes}
        hist_ids = {os.path.splitext(f)[0] for f in hist_files}
        unsynced_files = sorted(hist_ids - db_ep_ids)
        orphaned_db = sorted(db_ep_ids - hist_ids)

        if parse_errors or unsynced_files:
            sync_status = "WARN"
            overall_ok = False
        elif orphaned_db:
            sync_status = "WARN"
        else:
            sync_status = "PASS"

        sync_detail_parts = [f"hist 원본 {len(hist_files)}건 / DB 적재 {len(episodes)}건"]
        if unsynced_files:
            sync_detail_parts.append(f"미동기화 파일: {', '.join(unsynced_files)}")
        if orphaned_db:
            sync_detail_parts.append(f"원본 누락 DB ID: {', '.join(orphaned_db)}")
        if parse_errors:
            sync_detail_parts.append(f"파싱 오류: {'; '.join(parse_errors)}")

        checks.append({
            "name": "원본 마크다운(hist/) - SQLite 동기화 상태",
            "status": sync_status,
            "detail": " | ".join(sync_detail_parts)
        })

        # 3. 임상 데이터 검증 (ClinicalValidator)
        profile = self.get_patient_profile()
        episode_validations = []
        clinical_error_count = 0
        clinical_warning_count = 0
        for ep in episodes:
            vres = ClinicalValidator.validate_episode(ep, profile)
            clinical_error_count += len(vres.errors)
            clinical_warning_count += len(vres.warnings)
            episode_validations.append({
                "episode_id": ep.id,
                "incident_date": ep.incident_date,
                "is_valid": vres.is_valid,
                "errors": vres.errors,
                "warnings": vres.warnings,
                "alerts_count": len(vres.clinical_alerts),
                "wao_met": vres.diagnostic_summary.get("wao_anaphylaxis_criteria_met", False)
            })

        if clinical_error_count > 0:
            overall_ok = False
        checks.append({
            "name": "에피소드 임상 데이터 정합성 (WAO 2020 검증)",
            "status": "FAIL" if clinical_error_count > 0 else ("WARN" if clinical_warning_count > 0 else "PASS"),
            "detail": f"총 {len(episodes)}건 검증 완료 (오류 {clinical_error_count}건, 경고 {clinical_warning_count}건)"
        })

        # 4. 백업 현황 및 환경변수 확인
        backups = self.list_backups()
        checks.append({
            "name": "스냅샷 백업 보관 상태",
            "status": "PASS" if len(backups) > 0 else "WARN",
            "detail": f"보관된 백업 {len(backups)}개" + (f" (최신: {backups[0]['modified_at']})" if backups else " (수동 백업 생성 권장)")
        })

        gemini_configured = bool(os.environ.get("GEMINI_API_KEY", "").strip())
        checks.append({
            "name": "Gemini AI API 키 (.env) 연동 상태",
            "status": "PASS" if gemini_configured else "WARN",
            "detail": "환경변수 설정 완료 (키 값은 보안상 미노출)" if gemini_configured else "미설정 (로컬 규칙 엔진으로 대체 동작 중)"
        })

        return {
            "checked_at": now_kst().strftime("%Y-%m-%d %H:%M:%S"),
            "overall_status": "HEALTHY" if overall_ok else "ATTENTION_REQUIRED",
            "db_size_bytes": db_size_bytes,
            "table_counts": table_counts,
            "hist_files": hist_files,
            "unsynced_files": unsynced_files,
            "orphaned_db": orphaned_db,
            "checks": checks,
            "episode_validations": episode_validations
        }

    @classmethod
    def _normalize_json_numbers(cls, obj: Any) -> Any:
        """
        Normalizes whole-number floats (e.g. 4.0 -> 4) recursively so SHA-256
        checksums remain identical across Python and JavaScript JSON serializers.
        """
        if isinstance(obj, dict):
            return {k: cls._normalize_json_numbers(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [cls._normalize_json_numbers(v) for v in obj]
        if isinstance(obj, float) and obj.is_integer():
            return int(obj)
        return obj

    def export_full_backup_json(self, hist_dir: str = "hist") -> Dict[str, Any]:
        """Exports a complete, checksum-verified JSON backup bundle."""
        profile = self.get_patient_profile()
        hist_markdowns: Dict[str, str] = {}
        if os.path.exists(hist_dir):
            for entry in sorted(os.listdir(hist_dir)):
                fpath = os.path.join(hist_dir, entry)
                if os.path.isfile(fpath) and not entry.startswith(".") and entry.endswith(".md"):
                    with open(fpath, "r", encoding="utf-8") as f:
                        hist_markdowns[entry] = f.read()

        data_payload = {
            "patient_profile": {
                "id": profile.id,
                "name": profile.name,
                "total_ige": profile.total_ige,
                "primary_diagnosis": profile.primary_diagnosis,
                "known_allergens": profile.known_allergens,
                "safe_post_meal_hours": profile.safe_post_meal_hours,
                "epipen_name": profile.epipen_name,
                "epipen_expiry": profile.epipen_expiry,
                "inhaler_name": profile.inhaler_name,
                "notes": profile.notes
            },
            "hist_markdowns": hist_markdowns,
            "timer_history_logs": self.get_timer_history(limit=10000),
            "active_timer": self.get_active_timer()
        }

        canonical = json.dumps(self._normalize_json_numbers(data_payload), ensure_ascii=False, sort_keys=True)
        checksum = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        return {
            "schema_version": "1.1",
            "exported_at": now_kst().isoformat(),
            "checksum_sha256": checksum,
            "counts": {
                "hist_markdowns": len(hist_markdowns),
                "timer_history_logs": len(data_payload["timer_history_logs"])
            },
            "data": data_payload
        }

    @classmethod
    def verify_backup_json(cls, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Verifies structure and SHA-256 integrity of an uploaded JSON backup."""
        errors = []
        if not isinstance(payload, dict):
            return {"is_valid": False, "errors": ["유효한 JSON 객체가 아닙니다."]}
        if "data" not in payload or not isinstance(payload["data"], dict):
            errors.append("필수 'data' 필드가 누락되었습니다.")
        if "checksum_sha256" not in payload:
            errors.append("무결성 해시('checksum_sha256')가 누락되었습니다.")

        checksum_matched = False
        if not errors:
            expected = payload.get("checksum_sha256")
            canonical_norm = json.dumps(cls._normalize_json_numbers(payload["data"]), ensure_ascii=False, sort_keys=True)
            computed_norm = hashlib.sha256(canonical_norm.encode("utf-8")).hexdigest()
            canonical_raw = json.dumps(payload["data"], ensure_ascii=False, sort_keys=True)
            computed_raw = hashlib.sha256(canonical_raw.encode("utf-8")).hexdigest()
            checksum_matched = (expected == computed_norm or expected == computed_raw)
            if not checksum_matched:
                errors.append("SHA-256 체크섬 불일치: 파일이 변조되었거나 손상되었습니다.")

        data = payload.get("data", {}) if isinstance(payload.get("data"), dict) else {}
        return {
            "is_valid": len(errors) == 0,
            "checksum_matched": checksum_matched,
            "schema_version": payload.get("schema_version", "unknown"),
            "exported_at": payload.get("exported_at", "unknown"),
            "counts": {
                "hist_markdowns": len(data.get("hist_markdowns", {})),
                "timer_history_logs": len(data.get("timer_history_logs", []))
            },
            "errors": errors
        }

    def restore_from_backup_json(self, payload: Dict[str, Any], hist_dir: str = "hist") -> Dict[str, Any]:
        """Verifies and safely restores data from a JSON backup bundle."""
        verification = self.verify_backup_json(payload)
        if not verification["is_valid"]:
            return {"status": "failed", "verification": verification}

        # 복원 전 자동 안전 스냅샷 생성
        pre_snapshot = self.create_snapshot()
        data = payload["data"]

        # 1. hist 마크다운 파일 복원 및 DB 재적재
        os.makedirs(hist_dir, exist_ok=True)
        restored_md = 0
        for fname, content in data.get("hist_markdowns", {}).items():
            safe_name = os.path.basename(fname)
            if safe_name.endswith(".md") and not safe_name.startswith("."):
                fpath = os.path.join(hist_dir, safe_name)
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(content)
                restored_md += 1

        rehydrated_eps = self.rehydrate_from_markdown_directory(hist_dir)

        # 2. 프로필 복원
        p = data.get("patient_profile")
        if p:
            self.save_patient_profile(PatientProfile(
                id=p.get("id", "default_patient"),
                name=p.get("name", "환자"),
                total_ige=p.get("total_ige"),
                primary_diagnosis=p.get("primary_diagnosis", ""),
                known_allergens=p.get("known_allergens", []),
                safe_post_meal_hours=float(p.get("safe_post_meal_hours", 4.0)),
                epipen_name=p.get("epipen_name", ""),
                epipen_expiry=p.get("epipen_expiry"),
                inhaler_name=p.get("inhaler_name", ""),
                notes=p.get("notes", "")
            ))

        # 3. 타이머/식단 이력 복원
        with self._get_connection() as conn:
            cur = conn.cursor()
            timer_logs = data.get("timer_history_logs", [])
            cur.execute("DELETE FROM timer_history_logs")
            for t in reversed(timer_logs):
                t_safe = self.FIXED_BASE_SAFE_HOURS
                t_algs = t.get("allergen_tags", [])
                t_cofs = t.get("cofactor_tags", [])
                calc_alg_buf, calc_alc_buf, calc_cof_buf, calc_eff = self._compute_timer_buffers(t_safe, t_algs, t_cofs)
                t_rec = t.get("recorded_at", now_kst().isoformat())
                t_meal_date = self._resolve_meal_date(
                    t.get("meal_time", ""),
                    t.get("meal_date"),
                    reference_dt=self._parse_timestamp(t_rec) or now_kst(),
                )
                cur.execute("""
                INSERT INTO timer_history_logs
                (meal_date, meal_time, safe_hours, allergen_buffer_hours, alcohol_buffer_hours, cofactor_buffer_hours,
                 cofactor_tags, effective_safe_hours, allergen_tags, meal_type, meal_desc, zone_recorded, message, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    t_meal_date,
                    t.get("meal_time", ""),
                    t_safe,
                    float(t["allergen_buffer_hours"]) if t.get("allergen_buffer_hours") is not None else calc_alg_buf,
                    float(t["alcohol_buffer_hours"]) if t.get("alcohol_buffer_hours") is not None else calc_alc_buf,
                    float(t["cofactor_buffer_hours"]) if t.get("cofactor_buffer_hours") is not None else calc_cof_buf,
                    json.dumps(t_cofs, ensure_ascii=False),
                    calc_eff,
                    json.dumps(t_algs, ensure_ascii=False),
                    t.get("meal_type", "식사"),
                    t.get("meal_desc", ""),
                    t.get("zone_recorded", ""),
                    t.get("message", ""),
                    t_rec
                ))
            conn.commit()

        return {
            "status": "restored",
            "pre_restore_snapshot": os.path.basename(pre_snapshot),
            "restored_markdown_files": restored_md,
            "rehydrated_episodes": rehydrated_eps,
            "restored_timer_logs": len(data.get("timer_history_logs", []))
        }

    def restore_from_snapshot_file(self, filename: str) -> Dict[str, Any]:
        """Restores SQLite DB from a snapshot file in backup_dir."""
        safe_name = os.path.basename(filename)
        src_path = os.path.join(self.backup_dir, safe_name)
        if not safe_name.endswith(".db") or not os.path.exists(src_path):
            return {"status": "failed", "error": "스냅샷 파일을 찾을 수 없습니다."}

        # 복원 대상 스냅샷 자체의 무결성 사전 검증
        try:
            conn = sqlite3.connect(src_path)
            res = conn.execute("PRAGMA integrity_check;").fetchone()
            conn.close()
            if not res or res[0] != "ok":
                return {"status": "failed", "error": "대상 스냅샷 파일이 손상되어 복원할 수 없습니다."}
        except Exception as e:
            return {"status": "failed", "error": f"스냅샷 검증 오류: {e}"}

        pre_snapshot = self.create_snapshot()
        shutil.copy2(src_path, self.db_path)
        self._init_db()
        return {
            "status": "restored",
            "restored_from": safe_name,
            "pre_restore_snapshot": os.path.basename(pre_snapshot)
        }
