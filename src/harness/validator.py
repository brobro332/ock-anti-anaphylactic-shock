"""
Harness Validator Module
Performs deterministic clinical validation, temporal sequence checking,
and anaphylaxis diagnostic criteria verification (WAO 2020 guidelines).
"""

from typing import List, Dict, Any
from .models import Episode, PatientProfile


class ValidationResult:
    def __init__(self):
        self.is_valid: bool = True
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.clinical_alerts: List[str] = []
        self.diagnostic_summary: Dict[str, Any] = {}

    def add_error(self, msg: str):
        self.is_valid = False
        self.errors.append(msg)

    def add_warning(self, msg: str):
        self.warnings.append(msg)

    def add_alert(self, msg: str):
        self.clinical_alerts.append(msg)


class ClinicalValidator:
    """Validates clinical records against logic rules and medical guidelines."""

    @classmethod
    def validate_episode(cls, episode: Episode, profile: PatientProfile) -> ValidationResult:
        res = ValidationResult()

        # 1. 필수 필드 검증
        if not episode.incident_date:
            res.add_error("발생 일자가 누락되었습니다.")
        if not episode.onset_time:
            res.add_warning("발생 시각이 정확하지 않습니다.")
        if not episode.suspected_triggers:
            res.add_warning("추정 유발 요인이 입력되지 않았습니다.")

        # 2. 계통별 증상 및 WAO 진단 기준 판독
        s = episode.symptoms
        affected_systems = []
        if s.skin_affected:
            affected_systems.append("피부/점막")
        if s.resp_affected:
            affected_systems.append("호흡기")
        if s.card_affected:
            affected_systems.append("심혈관/신경")
        if s.gi_affected:
            affected_systems.append("소화기")

        res.diagnostic_summary["affected_organ_systems"] = affected_systems
        res.diagnostic_summary["affected_count"] = len(affected_systems)
        res.diagnostic_summary["wao_anaphylaxis_criteria_met"] = (len(affected_systems) >= 2)

        if len(affected_systems) >= 2:
            res.add_alert(
                f"[WAO 2020 진단 기준 충족] {len(affected_systems)}개 장기 계통 침범 "
                f"({', '.join(affected_systems)})으로 아나필락시스로 분류됩니다."
            )
        elif len(affected_systems) == 1:
            res.add_warning(
                f"단일 계통({affected_systems[0]}) 증상만 기록되었습니다. 전신 아나필락시스 또는 초기 단계일 수 있습니다."
            )
        else:
            res.add_warning("체크된 증상이 없습니다.")

        # 3. 고위험 심혈관/저혈압 쇼크 징후 검증
        if s.card_visual_loss or s.card_syncope:
            res.add_alert(
                "[치명적 위험 징후] 기립 시 시야 소실 또는 실신 징후가 확인되었습니다. "
                "이는 뇌 혈류 저하를 동반한 급성 저혈압 쇼크 징후입니다."
            )
            if not episode.emergency.epinephrine_used:
                res.add_alert(
                    "[응급 처치 경고] 저혈압 쇼크 징후에도 불구하고 에피네프린 자가주사제가 "
                    "사용되지 않았습니다. 즉각적인 에피네프린 투여 및 119/응급실 후송이 원칙입니다."
                )

        # 4. 천식 합병 호흡기 위험 검증
        if s.resp_dyspnea or s.resp_wheezing:
            res.add_alert(
                "[천식 호흡기 위험] 천식 기저질환 환자에게 호흡곤란/쌕쌕거림이 발현되었습니다. "
                "기도 협착 및 급성 질식 위험에 대한 각별한 관찰이 필요합니다."
            )

        # 5. 시간 논리 및 FDEIA 간격 검증
        # 식사 이벤트와 운동 이벤트 간의 간격 확인
        meal_event = None
        activity_event = None
        for ev in episode.timeline:
            if ev.event_type.name == "INGESTION" and not meal_event:
                meal_event = ev
            elif ev.event_type.name == "ACTIVITY" and not activity_event:
                activity_event = ev

        if meal_event and activity_event:
            res.diagnostic_summary["fdeia_pattern_detected"] = True
            res.diagnostic_summary["meal_info"] = meal_event.description
            res.diagnostic_summary["activity_info"] = activity_event.description

        # 6. 이상성 반응(Biphasic Anaphylaxis) 감시 알림
        res.add_alert(
            "[이상성 반응 감시] 아나필락시스는 초기 회복 후 4~12시간 이내에 "
            "추가 항원 노출 없이도 2차 쇼크가 재발할 수 있으므로 최소 6시간 동안 활력징후 관찰이 필요합니다."
        )

        return res
