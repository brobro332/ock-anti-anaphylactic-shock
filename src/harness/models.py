"""
Clinical Data Models for Anaphylaxis Sentinel
Strict dataclasses for patient profiles, episodes, symptoms, and condition tracking.
"""

from dataclasses import dataclass, field
from datetime import date, time, datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from enum import Enum

KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    """Returns current Korea Standard Time (UTC+9) as a naive datetime regardless of server OS timezone."""
    return datetime.now(KST).replace(tzinfo=None)


class SeverityLevel(Enum):
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AnaphylaxisStatus(Enum):
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    ACUTE = "ACUTE"
    BIPHASIC_MONITOR = "BIPHASIC_MONITOR"


class AsthmaStatus(Enum):
    NORMAL = "NORMAL"
    COUGH = "COUGH"
    WHEEZING = "WHEEZING"
    INHALER_USED = "INHALER_USED"
    CRITICAL = "CRITICAL"


class EventType(Enum):
    INGESTION = "INGESTION"
    ACTIVITY = "ACTIVITY"
    SYMPTOM = "SYMPTOM"
    MEDICATION = "MEDICATION"
    OTHER = "OTHER"


@dataclass
class PatientProfile:
    id: str = "default_patient"
    name: str = "환자"
    primary_diagnosis: str = "운동유발 음식의존성 아나필락시스 (확진), 천식 (확진)"
    total_ige: Optional[float] = 1700.0
    known_allergens: List[str] = field(default_factory=lambda: ["진드기", "계란", "새우(갑각류)", "밀가루"])
    safe_post_meal_hours: float = 4.0  # 기본 안전 시간 4시간
    epipen_name: str = "에피네프린 자가주사제"
    epipen_expiry: Optional[str] = None
    inhaler_name: str = "천식 호흡기(흡입기)"
    notes: str = "알레르기가 심하지 않은 음식이라도 섭취 후 운동 절대 금지"


@dataclass
class TimelineEvent:
    time_str: str  # e.g., "19:00 ~ 20:00" or "21:10"
    event_type: EventType
    title: str
    description: str
    duration_minutes: Optional[int] = None
    allergen_tags: List[str] = field(default_factory=list)
    intensity: Optional[str] = None  # "LOW", "MODERATE", "VIGOROUS"


@dataclass
class SymptomAssessment:
    # 피부 증상
    skin_rash: bool = False
    skin_pruritus: bool = False
    skin_flushing: bool = False
    skin_angioedema: bool = False
    # 호흡기 증상
    resp_dyspnea: bool = False  # 숨참/거친 숨
    resp_wheezing: bool = False  # 쌕쌕거림
    resp_stridor: bool = False  # 목 조임/쉰 목소리
    resp_cough: bool = False  # 기침/재채기
    # 심혈관 / 신경계 증상
    card_dizziness: bool = False  # 어지러움
    card_visual_loss: bool = False  # 시야 흐림/소실
    card_headache: bool = False  # 두통
    card_syncope: bool = False  # 정신 혼미/실신감
    # 소화기 증상
    gi_pain: bool = False  # 복통
    gi_vomiting: bool = False  # 메스꺼움/구토
    gi_diarrhea: bool = False  # 설사

    @property
    def skin_affected(self) -> bool:
        return any([self.skin_rash, self.skin_pruritus, self.skin_flushing, self.skin_angioedema])

    @property
    def resp_affected(self) -> bool:
        return any([self.resp_dyspnea, self.resp_wheezing, self.resp_stridor, self.resp_cough])

    @property
    def card_affected(self) -> bool:
        return any([self.card_dizziness, self.card_visual_loss, self.card_headache, self.card_syncope])

    @property
    def gi_affected(self) -> bool:
        return any([self.gi_pain, self.gi_vomiting, self.gi_diarrhea])

    @property
    def affected_organ_count(self) -> int:
        return sum([self.skin_affected, self.resp_affected, self.card_affected, self.gi_affected])

    @property
    def is_anaphylaxis_suspected(self) -> bool:
        """WAO 기준: 2개 이상의 장기 계통 침범 여부"""
        return self.affected_organ_count >= 2


@dataclass
class EmergencyResponse:
    epinephrine_used: bool = False
    epinephrine_time: Optional[str] = None
    inhaler_used: bool = False
    inhaler_time: Optional[str] = None
    other_meds: Optional[str] = None
    resolution_time: Optional[str] = None
    biphasic_recurrence: bool = False
    er_visit: bool = False
    notes: Optional[str] = None


@dataclass
class Episode:
    id: str  # e.g., "20261129"
    incident_date: str
    onset_time: str
    suspected_triggers: str
    cofactors: str
    photo_attached: bool = False
    timeline: List[TimelineEvent] = field(default_factory=list)
    symptoms: SymptomAssessment = field(default_factory=SymptomAssessment)
    emergency: EmergencyResponse = field(default_factory=EmergencyResponse)
    special_notes: str = ""
    raw_markdown_path: Optional[str] = None


@dataclass
class MultiConditionStatus:
    anaphylaxis_status: AnaphylaxisStatus = AnaphylaxisStatus.NORMAL
    asthma_status: AsthmaStatus = AsthmaStatus.NORMAL
    cold_flu_active: bool = False
    menstruation_active: bool = False
    fatigue_level: int = 1  # 1 (Normal) ~ 5 (Severe)
    nsaids_taken: bool = False
    notes: str = ""
    recorded_at: str = field(default_factory=lambda: now_kst().isoformat())
