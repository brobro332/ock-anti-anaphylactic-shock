"""
Safety Timer Module for FDEIA
Calculates exercise restriction windows after meal ingestion based on
patient configuration (default: 4 hours) and cofactor adjustments.
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from enum import Enum
from .models import now_kst


class SafetyZone(Enum):
    DANGER = "DANGER"      # 절대 운동 금지 (유산소, 댄스, 땀 배출 활동 금지)
    CAUTION = "CAUTION"    # 주의 (가벼운 보행만 가능, 심박수 상승 활동 금지)
    SAFE = "SAFE"          # 안전 (소화 완료 후 활동 가능)


class SafetyTimerCalculator:
    """Computes FDEIA exercise restriction windows and real-time status."""

    @staticmethod
    def calculate_status(
        meal_end_time: datetime,
        current_time: Optional[datetime] = None,
        safe_hours: float = 4.0,
        allergen_tags: Optional[List[str]] = None,
        has_cofactors: bool = False
    ) -> Dict[str, Any]:
        if current_time is None:
            current_time = now_kst()

        # 자정 경계 처리: 만약 meal_end_time이 current_time보다 미래라면 어제 식사로 보정
        if meal_end_time > current_time:
            meal_end_time = meal_end_time - timedelta(days=1)

        elapsed_seconds = (current_time - meal_end_time).total_seconds()
        elapsed_hours = max(0.0, elapsed_seconds / 3600.0)

        # 알레르겐, 알코올, 또는 보조인자가 있는 경우 권고 버퍼 시간 추가
        allergen_buffer_hours = 0.0
        alcohol_buffer_hours = 0.0
        cofactor_buffer_hours = 0.0
        allergen_warnings = []
        if allergen_tags:
            high_risk = [a for a in allergen_tags if a in ["밀가루", "새우", "갑각류", "계란"]]
            if high_risk:
                allergen_buffer_hours += 1.0
                allergen_warnings.append(f"고위험 알레르겐({', '.join(high_risk)}) 감지: 안전 시간을 +1시간 연장 권장")
            if any(a in ["알코올", "음주"] for a in allergen_tags):
                alcohol_buffer_hours += 1.0
                allergen_warnings.append("알코올(음주) 섭취 감지: 위장관 투과성 증가로 안전 시간을 별도 +1시간 연장 권장")

        if has_cofactors:
            cofactor_buffer_hours += 0.5
            allergen_warnings.append("보조인자(감기/생리/피로 등) 활성화: 알레르기 임계값 저하 주의")

        recommended_buffer_hours = allergen_buffer_hours + alcohol_buffer_hours + cofactor_buffer_hours
        effective_safe_hours = safe_hours + recommended_buffer_hours
        remaining_seconds = max(0.0, (effective_safe_hours * 3600.0) - elapsed_seconds)
        remaining_hours = remaining_seconds / 3600.0

        # 구역 판정
        # 위험(DANGER): 식후 2시간 이내
        # 주의(CAUTION): 2시간 ~ 설정 안전시간(기본 4시간)
        # 안전(SAFE): 설정 안전시간 이후
        if elapsed_hours < 2.0:
            zone = SafetyZone.DANGER
            message = "[절대 운동 금지] 식사 후 소화 초기입니다. 댄스, 러닝, 땀 배출 활동을 절대 금지합니다."
            color = "#e53e3e"  # Red
        elif elapsed_hours < effective_safe_hours:
            zone = SafetyZone.CAUTION
            message = "[운동 주의 구간] 가벼운 일상 활동만 가능하며, 심박수를 높이거나 땀을 흘리는 유산소 운동은 금지됩니다."
            color = "#dd6b20"  # Orange/Yellow
        else:
            zone = SafetyZone.SAFE
            message = "[안전 구간] 권장 소화 안전 시간이 경과했습니다. 정상적인 활동이 가능합니다."
            color = "#38a169"  # Green

        rem_h = int(remaining_seconds // 3600)
        rem_m = int((remaining_seconds % 3600) // 60)
        rem_s = int(remaining_seconds % 60)

        target_safe_dt = meal_end_time + timedelta(hours=effective_safe_hours)
        danger_end_dt = meal_end_time + timedelta(hours=2.0)

        return {
            "current_zone": zone.name,
            "zone_color": color,
            "message": message,
            "elapsed_hours": round(elapsed_hours, 2),
            "safe_hours_configured": safe_hours,
            "allergen_buffer_hours": allergen_buffer_hours,
            "alcohol_buffer_hours": alcohol_buffer_hours,
            "cofactor_buffer_hours": cofactor_buffer_hours,
            "effective_safe_hours": effective_safe_hours,
            "remaining_seconds": int(remaining_seconds),
            "remaining_formatted": f"{rem_h:02d}:{rem_m:02d}:{rem_s:02d}",
            "target_safe_time": target_safe_dt.isoformat(),
            "target_safe_time_formatted": target_safe_dt.strftime("%H:%M"),
            "danger_end_time_formatted": danger_end_dt.strftime("%H:%M"),
            "is_exercise_safe": (zone == SafetyZone.SAFE),
            "allergen_warnings": allergen_warnings
        }
