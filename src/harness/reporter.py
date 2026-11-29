"""
Medical Reporter Module
Generates A4-ready Clinical Summary Reports for Allergy Specialists.
Outputs in clean GitHub Markdown and self-contained Printable HTML.
"""

from typing import Optional
from .models import Episode, PatientProfile


class MedicalReporter:
    """Generates standardized Clinical Summary for Doctor Consultations."""

    @classmethod
    def generate_markdown_report(cls, episode: Episode, profile: PatientProfile) -> str:
        s = episode.symptoms
        em = episode.emergency

        affected_systems = []
        if s.skin_affected:
            affected_systems.append("피부/점막")
        if s.resp_affected:
            affected_systems.append("호흡기")
        if s.card_affected:
            affected_systems.append("심혈관/신경계")
        if s.gi_affected:
            affected_systems.append("소화기")

        lines = [
            f"# [임상 진료 참고용] {episode.incident_date} 아나필락시스 및 FDEIA 경과 요약 보고서",
            "",
            "> **담당 전문의 참고용:** 본 보고서는 AI의 임의 추측(환각)을 배제하고, 환자가 작성한 발생 당일의 시계열 기록을 세계알레르기기구(WAO) 2020 진단 기준에 따라 정형화한 결정론적 진료 지원용 기록입니다.",
            "",
            "## 1. 환자 기본 의료 프로필",
            f"* **환자 구분:** {profile.name} (고유 ID: {profile.id})",
            f"* **확정 진단:** {profile.primary_diagnosis}",
            f"* **총 IgE 검사 수치:** {profile.total_ige} kU/L (정상 참고치: 100 이하)",
            f"* **확인된 알레르겐:** {', '.join(profile.known_allergens)}",
            f"* **상비 약물:** {profile.epipen_name} (유효기간: {profile.epipen_expiry or '미기재'}), {profile.inhaler_name}",
            f"* **식후 운동 금지 설정:** 기본 {profile.safe_post_meal_hours}시간",
            "",
            "---",
            "",
            f"## 2. 발생 에피소드 상세 ({episode.incident_date})",
            f"* **발생 일시:** {episode.incident_date} {episode.onset_time}경",
            f"* **추정 유발 인자:** {episode.suspected_triggers}",
            f"* **보조 인자(Cofactors):** {episode.cofactors}",
            f"* **사진 기록:** {'[첨부됨]' if episode.photo_attached else '[없음]'}",
            "",
            "### [임상 판정] 침범 장기 계통 평가 (WAO 2020 기준)",
            f"* **침범 계통 수:** **{len(affected_systems)}개 계통** ({', '.join(affected_systems)})",
            f"* **아나필락시스 진단 기준 충족 여부:** {'✅ **충족 (다발 장기 침범)**' if len(affected_systems) >= 2 else '단일 장기 침범'}",
            "",
            "| 장기 계통 | 세부 발현 증상 | 임상적 주의도 |",
            "| :--- | :--- | :--- |",
        ]

        # 피부
        skin_details = []
        if s.skin_rash: skin_details.append("전신 발진")
        if s.skin_pruritus: skin_details.append("가려움")
        if s.skin_flushing: skin_details.append("화끈거림")
        if s.skin_angioedema: skin_details.append("부종 및 따가움")
        lines.append(f"| **피부/점막** | {', '.join(skin_details) if skin_details else '이상 없음'} | {'🔴 심각' if skin_details else '정상'} |")

        # 호흡기
        resp_details = []
        if s.resp_dyspnea: resp_details.append("숨참/거친 숨")
        if s.resp_wheezing: resp_details.append("쌕쌕거림(천명음)")
        if s.resp_stridor: resp_details.append("후두부종/목 조임")
        if s.resp_cough: resp_details.append("기침/재채기")
        lines.append(f"| **호흡기 (천식)** | {', '.join(resp_details) if resp_details else '이상 없음'} | {'🔴 기도협착 위험' if resp_details else '정상'} |")

        # 심혈관
        card_details = []
        if s.card_visual_loss: card_details.append("기립 시 시야 소실/흐림")
        if s.card_syncope: card_details.append("정신 혼미/실신감")
        if s.card_dizziness: card_details.append("어지러움")
        if s.card_headache: card_details.append("두통")
        lines.append(f"| **심혈관/신경** | {', '.join(card_details) if card_details else '이상 없음'} | {'🔴 급성 저혈압 쇼크 징후' if (s.card_visual_loss or s.card_syncope) else ('🟡 주의' if card_details else '정상')} |")

        # 소화기
        gi_details = []
        if s.gi_pain: gi_details.append("복통")
        if s.gi_vomiting: gi_details.append("구토/메스꺼움")
        if s.gi_diarrhea: gi_details.append("설사")
        lines.append(f"| **소화기** | {', '.join(gi_details) if gi_details else '이상 없음'} | {'🟡 소화기 증상' if gi_details else '정상'} |")

        lines.extend([
            "",
            "---",
            "",
            f"## 3. [{episode.incident_date} 당일 시계열 경과] 섭취 ~ 운동 ~ 증상 타임라인",
            "| 시각 | 구분 | 내용 및 상태 변화 |",
            "| :--- | :--- | :--- |"
        ])

        for ev in episode.timeline:
            lines.append(f"| **{ev.time_str}** | {ev.event_type.name} | {ev.description} |")

        lines.extend([
            "",
            "---",
            "",
            "## 4. 응급 처치 내역 및 이상성 반응 모니터링",
            f"* **에피네프린 자가주사제 사용 여부:** {'[x] 사용 (' + (em.epinephrine_time or '') + ')' if em.epinephrine_used else '[ ] 미사용 (⚠️ 기립 시 시야 소실 쇼크 징후 발현 시 조기 투여 필요)'}",
            f"* **천식 흡입기 사용 여부:** {'[x] 사용 (' + (em.inhaler_time or '') + ')' if em.inhaler_used else '[ ] 미사용'}",
            f"* **최종 증상 소실 시각:** {em.resolution_time or '미기재'}",
            f"* **이상성 반응(Biphasic) 재발 여부:** {'[x] 재발 관찰됨' if em.biphasic_recurrence else '[ ] 미발생 (단, 발현 후 4~12시간 주의 필요)'}",
            f"* **특이사항:** {episode.special_notes}",
            "",
            "---",
            "",
            "## 5. 의료진 상담 및 처방 권고 메모 (진료 시 질문 리스트)",
            "1. **에피네프린 투여 타이밍 재교육**: 기립 시 시야 소실(저혈압 징후) 및 숨참 발현 즉시 에피네프린 투여 지침 확인.",
            "2. **식후 운동 금지 윈도우 확정**: 현재 4시간 기준으로 관리 중이며, 밀가루/갑각류 섭취 시 5~6시간 확장 필요 여부 상의.",
            "3. **천식 조절 약물(흡입스테로이드 등) 점검**: 아나필락시스 쇼크 시 천식이 복합 발현되어 기도 저항이 극대화되는 리스크 완화 방안 문의."
        ])

        return "\n".join(lines)
