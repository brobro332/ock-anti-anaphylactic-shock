"""
Medical Reporter Module
Generates A4-ready Clinical Summary Reports for Allergy Specialists:
1. Per-Episode Clinical Report (generate_markdown_report)
2. Longitudinal Multi-Episode Trend Summary Report (generate_longitudinal_report)
Zero emojis; formatted for formal clinical documentation.
"""

from datetime import datetime
from typing import List, Dict, Any, Optional
from .models import Episode, PatientProfile
from .analyzer import CausalAnalyzer


class MedicalReporter:
    """Generates standardized Clinical Summary Reports for Doctor Consultations."""

    @staticmethod
    def _sanitize_table_cell(text: Optional[str], format_symptom_parts: bool = False) -> str:
        """Sanitizes text so Markdown table rows never break across lines or unescaped pipes."""
        if not text:
            return ""
        cleaned = str(text).replace("\r\n", "\n").replace("\r", "\n")
        if format_symptom_parts:
            cleaned = cleaned.replace(" | 조치:", "\n**조치:**\n")
            if cleaned.startswith("증상:"):
                cleaned = "**증상:**\n" + cleaned[len("증상:"):].lstrip()
        cleaned = cleaned.replace("|", "/")
        lines = [line.strip() for line in cleaned.split("\n") if line.strip()]
        return "<br>".join(lines)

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
            f"* **침범 계통 수:** **{len(affected_systems)}개 계통** ({', '.join(affected_systems) if affected_systems else '없음'})",
            f"* **아나필락시스 진단 기준 충족 여부:** {'**충족 (다발 장기 침범)**' if len(affected_systems) >= 2 else '단일 장기 침범'}",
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
        lines.append(f"| **피부/점막** | {', '.join(skin_details) if skin_details else '이상 없음'} | {'심각' if skin_details else '정상'} |")

        # 호흡기
        resp_details = []
        if s.resp_dyspnea: resp_details.append("숨참/거친 숨")
        if s.resp_wheezing: resp_details.append("쌕쌕거림(천명음)")
        if s.resp_stridor: resp_details.append("후두부종/목 조임")
        if s.resp_cough: resp_details.append("기침/재채기")
        lines.append(f"| **호흡기 (천식)** | {', '.join(resp_details) if resp_details else '이상 없음'} | {'기도협착 위험' if resp_details else '정상'} |")

        # 심혈관
        card_details = []
        if s.card_visual_loss: card_details.append("기립 시 시야 소실/흐림")
        if s.card_syncope: card_details.append("정신 혼미/실신감")
        if s.card_dizziness: card_details.append("어지러움")
        if s.card_headache: card_details.append("두통")
        lines.append(f"| **심혈관/신경** | {', '.join(card_details) if card_details else '이상 없음'} | {'급성 저혈압 쇼크 징후' if (s.card_visual_loss or s.card_syncope) else ('주의' if card_details else '정상')} |")

        # 소화기
        gi_details = []
        if s.gi_pain: gi_details.append("복통")
        if s.gi_vomiting: gi_details.append("구토/메스꺼움")
        if s.gi_diarrhea: gi_details.append("설사")
        lines.append(f"| **소화기** | {', '.join(gi_details) if gi_details else '이상 없음'} | {'소화기 증상' if gi_details else '정상'} |")

        lines.extend([
            "",
            "---",
            "",
            f"## 3. 시계열 경과 ({episode.incident_date} 섭취 ~ 운동 ~ 증상)",
            "| 시각 | 구분 | 내용 및 상태 변화 |",
            "| :--- | :--- | :--- |"
        ])

        for ev in episode.timeline:
            safe_time = cls._sanitize_table_cell(ev.time_str)
            safe_desc = cls._sanitize_table_cell(ev.description, format_symptom_parts=True)
            lines.append(f"| **{safe_time}** | {ev.event_type.name} | {safe_desc} |")

        lines.extend([
            "",
            "---",
            "",
            "## 4. 응급 처치 내역 및 이상성 반응 모니터링",
            f"* **에피네프린 자가주사제 사용 여부:** {'[x] 사용 (' + (em.epinephrine_time or '시각 미기재') + ')' if em.epinephrine_used else '[ ] 미사용 (경고: 기립 시 시야 소실 쇼크 징후 발현 시 조기 투여 필요)'}",
            f"* **천식 흡입기 사용 여부:** {'[x] 사용 (' + (em.inhaler_time or '시각 미기재') + ')' if em.inhaler_used else '[ ] 미사용'}",
            f"* **최종 증상 소실 시각:** {em.resolution_time or '미기재'}",
            f"* **이상성 반응(Biphasic) 재발 여부:** {'[x] 재발 관찰됨' if em.biphasic_recurrence else '[ ] 미발생 (발현 후 4~12시간 주의 필요)'}",
            f"* **특이사항:** {episode.special_notes or '없음'}",
            "",
            "---",
            "",
            "## 5. 의료진 상담 및 처방 권고 메모",
            "1. **에피네프린 투여 타이밍 재교육**: 기립 시 시야 소실(저혈압 징후) 및 숨참 발현 즉시 에피네프린 투여 지침 확인.",
            "2. **식후 운동 금지 윈도우 확정**: 현재 4시간 기준으로 관리 중이며, 밀가루/갑각류 섭취 시 5~6시간 확장 필요 여부 상의.",
            "3. **천식 조절 약물(흡입스테로이드 등) 점검**: 아나필락시스 쇼크 시 천식이 복합 발현되어 기도 저항이 극대화되는 리스크 완화 방안 문의."
        ])

        return "\n".join(lines)

    @classmethod
    def generate_longitudinal_report(
        cls,
        episodes: List[Episode],
        profile: PatientProfile,
        condition_logs: Optional[List[Dict[str, Any]]] = None,
        meal_analytics: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Generates a single-page A4 Executive Longitudinal Trend Summary Report
        consolidating ALL episodes, condition logs, and meal allergen exposures
        for busy allergy specialists.
        """
        condition_logs = condition_logs or []
        meal_analytics = meal_analytics or {}
        generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

        total_eps = len(episodes)
        wao_count = sum(1 for e in episodes if e.symptoms.is_anaphylaxis_suspected)
        syncope_count = sum(1 for e in episodes if (e.symptoms.card_visual_loss or e.symptoms.card_syncope))
        epipen_count = sum(1 for e in episodes if e.emergency.epinephrine_used)
        biphasic_count = sum(1 for e in episodes if e.emergency.biphasic_recurrence)

        if episodes:
            ordered = sorted(episodes, key=lambda x: x.id)
            period_str = f"{ordered[0].incident_date} ~ {ordered[-1].incident_date}" if len(ordered) > 1 else ordered[0].incident_date
        else:
            ordered = []
            period_str = "기록 없음"

        analysis = CausalAnalyzer.analyze_episodes(episodes) if episodes else {}

        lines = [
            "# [전문의 진료 제출용] 아나필락시스 및 FDEIA 누적 추이 종합 요약서",
            "",
            f"> **문서 요약 안내 (작성일시: {generated_at}):** 본 문서는 외래 진료 시간 내 신속한 임상 판단을 지원하기 위해 누적된 전체 발생 에피소드({total_eps}건), 일일 컨디션 로그({len(condition_logs)}건), 식단 알레르겐 노출 기록({meal_analytics.get('total_meals', 0)}건)을 A4 1~2매 분량으로 통합 요약한 결정론적 보고서입니다.",
            "",
            "## 1. 환자 기본 프로필 및 누적 핵심 지표",
            f"* **환자 구분:** {profile.name} (ID: {profile.id})",
            f"* **확정 진단:** {profile.primary_diagnosis}",
            f"* **총 IgE 수치:** {profile.total_ige} kU/L (정상 참고치: 100 이하)",
            f"* **확인된 알레르겐:** {', '.join(profile.known_allergens)}",
            f"* **상비 응급약물:** {profile.epipen_name} (유효기간: {profile.epipen_expiry or '미기재'}) / {profile.inhaler_name}",
            f"* **관찰 기간 / 총 발생:** {period_str} / 총 **{total_eps}건** (WAO 아나필락시스 충족 **{wao_count}건**)",
            f"* **중증 저혈압·실신 징후:** **{syncope_count}건** / 에피네프린 투여 **{epipen_count}건** / 이상성 반응 **{biphasic_count}건**",
            f"* **식후 안전시간 관리 기준:** 기본 {profile.safe_post_meal_hours}시간 (고위험 알레르겐 +1.0h, 보조인자 +0.5h)",
            "",
            "---",
            "",
            "## 2. 누적 에피소드 시계열 추이표 (전체 이력)",
        ]

        if not episodes:
            lines.append("등록된 아나필락시스 발생 에피소드가 없습니다.")
        else:
            lines.extend([
                "| 발생일 (시각) | 추정 유발 식단 | 보조 인자(운동 등) | 침범 장기 계통 | 중증도 판정 | 에피네프린 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |"
            ])
            for ep in episodes:
                s = ep.symptoms
                sys_list = []
                if s.skin_affected: sys_list.append("피부")
                if s.resp_affected: sys_list.append("호흡기")
                if s.card_affected: sys_list.append("심혈관")
                if s.gi_affected: sys_list.append("소화기")
                sys_str = ", ".join(sys_list) if sys_list else "없음"

                if s.card_visual_loss or s.card_syncope:
                    sev = "심각 (저혈압 쇼크 징후)"
                elif s.is_anaphylaxis_suspected:
                    sev = "위험 (WAO 기준 충족)"
                else:
                    sev = "주의 (경증/단일계통)"

                epi_str = f"투여 ({ep.emergency.epinephrine_time or '시각미상'})" if ep.emergency.epinephrine_used else "미사용"
                trig = cls._sanitize_table_cell(ep.suspected_triggers or "미기재")
                cof = cls._sanitize_table_cell(ep.cofactors or "미기재")
                lines.append(f"| **{ep.incident_date}** ({ep.onset_time}) | {trig} | {cof} | {sys_str} ({s.affected_organ_count}개) | {sev} | {epi_str} |")

        lines.extend([
            "",
            "---",
            "",
            "## 3. 누적 인과 패턴 및 계통·알레르겐 통계",
        ])

        if episodes and "systemic_involvement" in analysis:
            si = analysis["systemic_involvement"]
            alg_freq = analysis.get("allergen_frequency", {})
            act_freq = analysis.get("activity_frequency", {})
            alg_str = ", ".join([f"{k} {v}회" for k, v in alg_freq.items()]) if alg_freq else "특정 알레르겐 미분류"
            act_str = ", ".join([f"{k} {v}회" for k, v in act_freq.items()]) if act_freq else "운동 활동 기록 없음"

            lines.extend([
                "| 분석 항목 | 누적 통계 결과 | 임상적 해석 |",
                "| :--- | :--- | :--- |",
                f"| **장기 계통 침범률** | 피부 {si['skin_ratio']} / 호흡기 {si['respiratory_ratio']} / 심혈관 {si['cardiovascular_ratio']} / 소화기 {si['gi_ratio']} | {'다발 장기 중증 패턴' if wao_count > 0 else '경증 패턴'} |",
                f"| **의심 유발 알레르겐 빈도** | {alg_str} | FDEIA 주요 기질 확인 |",
                f"| **동반 운동·활동 패턴** | {act_str} | 식후 체온 상승 및 혈류 증가 유발 |",
                f"| **에피네프린 대응률** | {analysis['critical_risk_stats']['epinephrine_usage_rate']} (저혈압 쇼크 징후 {syncope_count}건) | {'조기 투여 교육 시급' if (syncope_count > epipen_count) else '적절 대응'} |"
            ])
        else:
            lines.append("누적 통계 산출을 위한 에피소드 데이터가 부족합니다.")

        # 4. 식단 알레르겐 노출 및 일일 컨디션 추이
        lines.extend([
            "",
            "---",
            "",
            "## 4. 일상 관리 추이 (식단 노출 및 컨디션 트래커 요약)",
        ])

        total_meals = meal_analytics.get("total_meals", 0)
        alg_exposed = meal_analytics.get("allergen_exposed_count", 0)
        alg_counts = meal_analytics.get("allergen_counts", {})
        meal_alg_summary = ", ".join([f"{k} {v}회" for k, v in alg_counts.items()]) if alg_counts else "노출 기록 없음"

        cond_total = len(condition_logs)
        if cond_total > 0:
            ana_warn = sum(1 for c in condition_logs if c.get("anaphylaxis_status") != "NORMAL")
            asthma_warn = sum(1 for c in condition_logs if c.get("asthma_status") != "NORMAL")
            cold_cnt = sum(1 for c in condition_logs if c.get("cold_flu_active"))
            period_cnt = sum(1 for c in condition_logs if c.get("menstruation_active"))
            nsaids_cnt = sum(1 for c in condition_logs if c.get("nsaids_taken"))
            avg_fatigue = sum(int(c.get("fatigue_level", 1)) for c in condition_logs) / cond_total
            cond_summary = (
                f"총 {cond_total}회 기록 | 전조/발작 {ana_warn}회, 천식 증상 {asthma_warn}회 | "
                f"보조인자(감기 {cold_cnt}회, 생리 {period_cnt}회, NSAIDs {nsaids_cnt}회) | 평균 피로도 {avg_fatigue:.1f}/5.0"
            )
            latest_cond = condition_logs[0]
            latest_cond_str = f"{str(latest_cond.get('recorded_at', ''))[:16].replace('T', ' ')} (아나필락시스: {latest_cond.get('anaphylaxis_status')}, 천식: {latest_cond.get('asthma_status')}, 피로도: {latest_cond.get('fatigue_level')})"
        else:
            cond_summary = "저장된 일일 컨디션 기록 없음"
            latest_cond_str = "없음"

        lines.extend([
            f"* **식단 타이머 누적 기록:** 총 {total_meals}건 (고위험 알레르겐 포함 식사 {alg_exposed}건: {meal_alg_summary})",
            f"* **일일 컨디션 누적 추이:** {cond_summary}",
            f"* **최근 컨디션 상태:** {latest_cond_str}",
        ])

        # 5. 동적 전문의 진료 확인 항목
        lines.extend([
            "",
            "---",
            "",
            "## 5. 담당 전문의 진료 시 핵심 확인 사항",
        ])
        q_idx = 1
        if syncope_count > epipen_count:
            lines.append(f"{q_idx}. **에피네프린 자가주사제 투여 기준 재점검**: 저혈압 쇼크 징후(시야 소실/실신감) {syncope_count}건 중 에피네프린 투여 {epipen_count}건으로, 조기 투여 행동 지침 및 처방 수량 확인 필요.")
            q_idx += 1
        lines.append(f"{q_idx}. **식후 운동 제한 시간 적정성 검토**: 현재 기본 {profile.safe_post_meal_hours}시간(알레르겐 +1시간) 적용 중이며, 감작 알레르겐({', '.join(profile.known_allergens)}) 섭취 시 권장 간격 확정 요청.")
        q_idx += 1
        lines.append(f"{q_idx}. **천식 동반 관리 및 예방 약물 조정**: 아나필락시스 발현 시 천식 악화로 인한 기도 협착 위험 최소화를 위한 유지 요법 및 항히스타민제 사전 복용 여부 상의.")

        return "\n".join(lines)
