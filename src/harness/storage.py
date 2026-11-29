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
from datetime import datetime
from typing import List, Optional, Dict, Any
from .models import (
    Episode,
    PatientProfile,
    TimelineEvent,
    EventType,
    SymptomAssessment,
    EmergencyResponse,
    MultiConditionStatus,
    AnaphylaxisStatus,
    AsthmaStatus
)
from .parser import HistParser


from contextlib import contextmanager

class StorageManager:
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

            # 6. 실시간 다중 질환 상태
            cur.execute("""
            CREATE TABLE IF NOT EXISTS condition_status_logs (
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

            # 7. 현재 활성 타이머 상태 (새로고침 유지용)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS active_timer_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                meal_time TEXT NOT NULL,
                safe_hours REAL DEFAULT 4.0,
                allergen_tags TEXT,
                meal_type TEXT DEFAULT '식사',
                meal_desc TEXT DEFAULT '',
                is_active INTEGER DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 8. 식후 타이머 실행 이력 로그 (과거 식사/타이머 히스토리)
            cur.execute("""
            CREATE TABLE IF NOT EXISTS timer_history_logs (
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

            # 기존 DB 호환용 마이그레이션 (컬럼이 없을 경우 추가)
            for tbl in ["active_timer_state", "timer_history_logs"]:
                for col in [("meal_type", "TEXT DEFAULT '식사'"), ("meal_desc", "TEXT DEFAULT ''")]:
                    try:
                        cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {col[0]} {col[1]};")
                    except sqlite3.OperationalError:
                        pass # 이미 컬럼이 존재함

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

    def save_condition_status(self, status: MultiConditionStatus):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO condition_status_logs
            (recorded_at, anaphylaxis_status, asthma_status, cold_flu_active, menstruation_active, fatigue_level, nsaids_taken, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                status.recorded_at,
                status.anaphylaxis_status.name,
                status.asthma_status.name,
                1 if status.cold_flu_active else 0,
                1 if status.menstruation_active else 0,
                status.fatigue_level,
                1 if status.nsaids_taken else 0,
                status.notes
            ))
            conn.commit()

    def get_latest_condition_status(self) -> MultiConditionStatus:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM condition_status_logs ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            if not row:
                return MultiConditionStatus()
            return MultiConditionStatus(
                recorded_at=row["recorded_at"],
                anaphylaxis_status=AnaphylaxisStatus[row["anaphylaxis_status"]],
                asthma_status=AsthmaStatus[row["asthma_status"]],
                cold_flu_active=bool(row["cold_flu_active"]),
                menstruation_active=bool(row["menstruation_active"]),
                fatigue_level=row["fatigue_level"],
                nsaids_taken=bool(row["nsaids_taken"]),
                notes=row["notes"] or ""
            )

    def create_snapshot(self) -> str:
        """Takes a timestamped snapshot of the current SQLite database."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        snapshot_filename = f"sentinel_snapshot_{timestamp}.db"
        snapshot_path = os.path.join(self.backup_dir, snapshot_filename)
        if os.path.exists(self.db_path):
            shutil.copy2(self.db_path, snapshot_path)
        return snapshot_path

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
            if os.path.isfile(full_path) and not entry.startswith("."):
                try:
                    profile, episode = HistParser.parse_file(full_path)
                    self.save_patient_profile(profile)
                    self.save_episode(episode)
                    count += 1
                except Exception as e:
                    print(f"Error parsing file {full_path}: {e}")
        return count

    # ------------------ 타이머 지속성 및 히스토리 메서드 ------------------
    def save_active_timer(self, meal_time: str, safe_hours: float, allergen_tags: List[str], meal_type: str = "식사", meal_desc: str = "", is_active: bool = True):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT OR REPLACE INTO active_timer_state (id, meal_time, safe_hours, allergen_tags, meal_type, meal_desc, is_active, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, (
                meal_time,
                safe_hours,
                json.dumps(allergen_tags, ensure_ascii=False),
                meal_type,
                meal_desc,
                1 if is_active else 0
            ))
            conn.commit()

    def get_active_timer(self) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM active_timer_state WHERE id = 1")
            row = cur.fetchone()
            if not row or not row["is_active"]:
                return None
            return {
                "meal_time": row["meal_time"],
                "safe_hours": row["safe_hours"],
                "allergen_tags": json.loads(row["allergen_tags"]) if row["allergen_tags"] else [],
                "meal_type": row["meal_type"] if "meal_type" in row.keys() else "식사",
                "meal_desc": row["meal_desc"] if "meal_desc" in row.keys() else "",
                "is_active": bool(row["is_active"]),
                "updated_at": row["updated_at"]
            }

    def clear_active_timer(self):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("UPDATE active_timer_state SET is_active = 0 WHERE id = 1")
            conn.commit()

    def log_timer_history(self, meal_time: str, safe_hours: float, allergen_tags: List[str], meal_type: str = "식사", meal_desc: str = "", zone_recorded: str = "", message: str = ""):
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
            INSERT INTO timer_history_logs (meal_time, safe_hours, allergen_tags, meal_type, meal_desc, zone_recorded, message)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                meal_time,
                safe_hours,
                json.dumps(allergen_tags, ensure_ascii=False),
                meal_type,
                meal_desc,
                zone_recorded,
                message
            ))
            conn.commit()

    def get_timer_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM timer_history_logs ORDER BY id DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
            logs = []
            for r in rows:
                logs.append({
                    "id": r["id"],
                    "meal_time": r["meal_time"],
                    "safe_hours": r["safe_hours"],
                    "allergen_tags": json.loads(r["allergen_tags"]) if r["allergen_tags"] else [],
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
            conn.commit()
            return cur.rowcount > 0
