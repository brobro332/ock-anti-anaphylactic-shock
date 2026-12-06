"""
Medical Reporter Module
Generates A4-ready Clinical Reference Reports for Allergy Specialists:
1. Per-Episode Clinical Report (generate_markdown_report)
2. Longitudinal Multi-Episode Trend Summary Report (generate_longitudinal_report)

Core Clinical Reporting Principle:
- "환자의 증상은 축소하지 않고, AI·시스템의 의학적 해석은 과장하지 않는다."
  (Never reduce/truncate patient-reported symptoms; never exaggerate automated medical interpretation.)
- Preserve original patient records verbatim when available, and frame automated counts/classifications
  strictly as reference data for the attending specialist.
"""

import os
import re
from datetime import datetime
from typing import List, Dict, Any, Optional
from .models import Episode, PatientProfile, now_kst
from .analyzer import CausalAnalyzer


class MedicalReporter:
    """Generates standardized, fact-based Clinical Reference Reports for Doctor Consultations."""

    REPORT_PRINCIPLE_NOTICE = (
        "본 보고서는 **\"환자의 증상은 축소하지 않고, AI·시스템의 의학적 해석은 과장하지 않는다\"**는 원칙에 따라 "
        "환자가 기록한 원문과 시계열 경과를 최대한 그대로 보존하고 사실 중심으로 정리한 진료 참고 자료입니다. "
        "자동 집계·계통 분류는 참고용이며, 최종 의학적 진단 및 처방은 담당 전문의의 판단에 따릅니다."
    )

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

    @staticmethod
    def _collect_symptom_details(episode: Episode) -> Dict[str, List[str]]:
        """Collects all reported symptoms per organ system without compression."""
        s = episode.symptoms
        skin = []
        if s.skin_rash:
            skin.append("두드러기/발진")
        if s.skin_pruritus:
            skin.append("가려움")
        if s.skin_flushing:
            skin.append("화끈거림")
        if s.skin_angioedema:
            skin.append("붓기(부종·따가움)")

        resp = []
        if s.resp_dyspnea:
            resp.append("숨참/거친 숨")
        if s.resp_wheezing:
            resp.append("쌕쌕거림(천명음)")
        if s.resp_stridor:
            resp.append("목 조임/쉰 목소리")
        if s.resp_cough:
            resp.append("기침/재채기")

        card = []
        if s.card_visual_loss:
            card.append("기립 시 시야 소실/흐림")
        if s.card_syncope:
            card.append("정신 혼미/실신감")
        if s.card_dizziness:
            card.append("어지러움")
        if s.card_headache:
            card.append("두통")

        gi = []
        if s.gi_pain:
            gi.append("복통")
        if s.gi_vomiting:
            gi.append("메스꺼움/구토")
        if s.gi_diarrhea:
            gi.append("설사")

        return {
            "피부/점막": skin,
            "호흡기": resp,
            "심혈관/신경": card,
            "소화기": gi,
        }

    @classmethod
    def _format_all_symptoms_inline(cls, episode: Episode) -> str:
        """Formats all reported symptoms for an episode without omitting any item."""
        grouped = cls._collect_symptom_details(episode)
        parts = []
        for sys_name, items in grouped.items():
            if items:
                parts.append(f"**{sys_name}:** {', '.join(items)}")
        if parts:
            return "<br>".join(parts)
        return "체크된 세부 증상 없음 (타임라인/원문 참고)"

    @staticmethod
    def _extract_patient_raw_excerpt(episode: Episode) -> Optional[str]:
        """
        Extracts the patient's verbatim original free-text memo from hist/YYYYMMDD.md
        without duplicating the already-rendered structured sections (## 2. ①~④).
        """
        raw_path = episode.raw_markdown_path
        if not raw_path or not os.path.isfile(raw_path):
            return None
        try:
            with open(raw_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
        except Exception:
            return None
        if not content:
            return None

        idx = content.find("## 2.")
        body = content[idx:].strip() if idx != -1 else content

        # 1) 명시적 원문 섹션(### ⑤ 환자 작성 원문 메모 등) 우선 추출
        sec_match = re.search(
            r"###\s*(?:⑤\s*)?(?:환자\s*작성\s*)?원[문본](?:\s*메모)?[^\n]*\n(.*)$",
            body,
            flags=re.DOTALL,
        )
        if sec_match:
            sec_body = sec_match.group(1).strip()
            fence_in_sec = re.search(r"(`{3,}|~{3,})[^\n]*\n(.*?)\n\1", sec_body, flags=re.DOTALL)
            extracted = fence_in_sec.group(2).strip() if fence_in_sec else sec_body
            if extracted:
                return extracted

        # 2) 파일 내 코드 블록(``` ... ```)으로 보존된 환자 원문 카톡/일기 메모 추출
        fenced_blocks = re.findall(r"(`{3,}|~{3,})[^\n]*\n(.*?)\n\1", body, flags=re.DOTALL)
        cleaned_blocks = [blk.strip() for _, blk in fenced_blocks if blk.strip()]
        if cleaned_blocks:
            return "\n\n".join(cleaned_blocks)

        return None

    @staticmethod
    def _wrap_raw_fence(text: str) -> List[str]:
        """Wraps verbatim raw text in a tilde fence guaranteed not to collide with content."""
        fence_len = 4
        while ("~" * fence_len) in text:
            fence_len += 1
        fence = "~" * fence_len
        return [f"{fence}raw", text, fence]

    @classmethod
    def generate_markdown_report(cls, episode: Episode, profile: PatientProfile) -> str:
        s = episode.symptoms
        em = episode.emergency
        grouped = cls._collect_symptom_details(episode)

        affected_systems = [name for name, items in grouped.items() if items]
        if len(affected_systems) >= 2:
            wao_ref_text = f"**2개 이상 계통 증상 보고 ({len(affected_systems)}개 계통)** — WAO 2020 참고 기준 해당 (전문의 평가 필요)"
        elif len(affected_systems) == 1:
            wao_ref_text = f"단일 계통 증상 보고 ({affected_systems[0]})"
        else:
            wao_ref_text = "체크된 계통 증상 없음 (시계열/원문 기록 참고)"

        lines = [
            f"# [임상 진료 참고용] {episode.incident_date} 아나필락시스 및 FDEIA 경과 요약 보고서",
            "",
            f"> **담당 전문의 참고용:** {cls.REPORT_PRINCIPLE_NOTICE}",
            "",
            "## 1. 환자 기본 의료 프로필",
            f"* **환자 구분:** {profile.name} (고유 ID: {profile.id})",
            f"* **기존 진단 이력:** {profile.primary_diagnosis}",
            f"* **총 IgE 검사 수치:** {profile.total_ige} kU/L (정상 참고치: 100 이하)",
            f"* **확인된 알레르겐:** {', '.join(profile.known_allergens)}",
            f"* **보유 상비 약물:** {profile.epipen_name} (유효기간: {profile.epipen_expiry or '미기재'}), {profile.inhaler_name}",
            f"* **식후 운동 제한 설정:** 기본 {profile.safe_post_meal_hours}시간",
            "",
            "---",
            "",
            f"## 2. 발생 에피소드 상세 ({episode.incident_date})",
            f"* **발생 일시:** {episode.incident_date} {episode.onset_time}경",
            f"* **환자 추정 유발 요인:** {episode.suspected_triggers or '미기재'}",
            f"* **동반 활동·보조 인자:** {episode.cofactors or '미기재'}",
            f"* **사진 기록:** {'[첨부됨]' if episode.photo_attached else '[없음]'}",
            f"* **보고 계통 수:** **{len(affected_systems)}개 계통** ({', '.join(affected_systems) if affected_systems else '없음'})",
            f"* **계통 분포 참고 (WAO 2020):** {wao_ref_text}",
            "",
            "| 장기 계통 | 환자 보고 증상 (무축소) | 기록 상태 |",
            "| :--- | :--- | :--- |",
        ]

        skin_details = grouped["피부/점막"]
        lines.append(
            f"| **피부/점막** | {', '.join(skin_details) if skin_details else '보고된 증상 없음'} | "
            f"{'증상 보고됨' if skin_details else '미보고'} |"
        )

        resp_details = grouped["호흡기"]
        lines.append(
            f"| **호흡기 (천식 포함)** | {', '.join(resp_details) if resp_details else '보고된 증상 없음'} | "
            f"{'증상 보고됨' if resp_details else '미보고'} |"
        )

        card_details = grouped["심혈관/신경"]
        if s.card_visual_loss or s.card_syncope:
            card_status = "주의 관찰 필요 (시야 이상·실신감 보고)"
        elif card_details:
            card_status = "증상 보고됨"
        else:
            card_status = "미보고"
        lines.append(
            f"| **심혈관/신경** | {', '.join(card_details) if card_details else '보고된 증상 없음'} | {card_status} |"
        )

        gi_details = grouped["소화기"]
        lines.append(
            f"| **소화기** | {', '.join(gi_details) if gi_details else '보고된 증상 없음'} | "
            f"{'증상 보고됨' if gi_details else '미보고'} |"
        )

        lines.extend([
            "",
            "---",
            "",
            f"## 3. 시계열 경과 ({episode.incident_date} 섭취 ~ 활동 ~ 증상 원문 기반)",
            "| 시각 | 구분 | 내용 및 상태 변화 |",
            "| :--- | :--- | :--- |",
        ])

        if episode.timeline:
            for ev in episode.timeline:
                safe_time = cls._sanitize_table_cell(ev.time_str)
                safe_desc = cls._sanitize_table_cell(ev.description, format_symptom_parts=True)
                lines.append(f"| **{safe_time}** | {ev.event_type.name} | {safe_desc} |")
        else:
            lines.append("| 미기재 | - | 구조화된 타임라인 행 없음 (아래 환자 기록 원문 참고) |")

        lines.extend([
            "",
            "---",
            "",
            "## 4. 응급 처치 및 경과 기록 (사실 기반)",
            f"* **에피네프린 자가주사제 사용 여부:** {'[x] 사용 (' + (em.epinephrine_time or '시각 미기재') + ')' if em.epinephrine_used else '[ ] 미사용'}",
            f"* **천식 흡입기 사용 여부:** {'[x] 사용 (' + (em.inhaler_time or '시각 미기재') + ')' if em.inhaler_used else '[ ] 미사용'}",
            f"* **최종 증상 소실 시각:** {em.resolution_time or '미기재'}",
            f"* **이상성 반응(2차 증상) 재발 보고:** {'[x] 재발 보고됨' if em.biphasic_recurrence else '[ ] 미보고'}",
            f"* **환자 특이사항 메모:** {episode.special_notes or '없음'}",
        ])

        raw_excerpt = cls._extract_patient_raw_excerpt(episode)
        next_sec = 5
        if raw_excerpt:
            lines.extend([
                "",
                "---",
                "",
                f"## {next_sec}. 환자 기록 원문 (무축소 보존)",
                *cls._wrap_raw_fence(raw_excerpt),
            ])
            next_sec += 1

        lines.extend([
            "",
            "---",
            "",
            f"## {next_sec}. 진료 시 확인 요청 사항 (환자·보호자 메모)",
        ])
        q_idx = 1
        if (s.card_visual_loss or s.card_syncope or s.resp_dyspnea or s.resp_wheezing) and not em.epinephrine_used:
            lines.append(
                f"{q_idx}. **에피네프린 자가주사제 투여 기준 확인**: 당시 보고된 증상 양상에서 자가주사제 투여가 필요한 시점과 행동 기준 확인 요청."
            )
            q_idx += 1
        lines.append(
            f"{q_idx}. **식후 운동 제한 간격 확인**: 현재 기본 {profile.safe_post_meal_hours}시간 기준으로 관리 중이며, 의심 식단 섭취 시 적정 제한 시간 확인 요청."
        )
        q_idx += 1
        lines.append(
            f"{q_idx}. **기저 질환(천식 등) 및 상비약 점검**: 현재 보유 약물의 사용 시점과 증상 발현 시 대처 순서 확인 요청."
        )

        return "\n".join(lines)

    @classmethod
    def generate_longitudinal_report(
        cls,
        episodes: List[Episode],
        profile: PatientProfile,
        condition_logs: Optional[List[Dict[str, Any]]] = None,
        meal_analytics: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Generates a concise, non-exaggerated Longitudinal Trend Summary Report
        consolidating ALL episodes (with full symptom lists), condition logs, and meal exposures.
        """
        condition_logs = condition_logs or []
        meal_analytics = meal_analytics or {}
        generated_at = now_kst().strftime("%Y-%m-%d %H:%M")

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
            "# [전문의 진료 참고용] 아나필락시스 및 FDEIA 누적 추이 종합 요약서",
            "",
            f"> **문서 작성 원칙 (작성일시: {generated_at}):** {cls.REPORT_PRINCIPLE_NOTICE} "
            f"(집계 대상: 에피소드 {total_eps}건, 일일 컨디션 로그 {len(condition_logs)}건, 식단 기록 {meal_analytics.get('total_meals', 0)}건)",
            "",
            "## 1. 환자 기본 프로필 및 누적 기록 요약",
            f"* **환자 구분:** {profile.name} (ID: {profile.id})",
            f"* **기존 진단 이력:** {profile.primary_diagnosis}",
            f"* **총 IgE 수치:** {profile.total_ige} kU/L (정상 참고치: 100 이하)",
            f"* **확인된 알레르겐:** {', '.join(profile.known_allergens)}",
            f"* **보유 상비 약물:** {profile.epipen_name} (유효기간: {profile.epipen_expiry or '미기재'}) / {profile.inhaler_name}",
            f"* **관찰 기간 / 총 기록:** {period_str} / 총 **{total_eps}건** (2개 이상 계통 보고 **{wao_count}건**)",
            f"* **시야 이상·실신감 보고:** **{syncope_count}건** / 에피네프린 투여 **{epipen_count}건** / 2차 증상 재발 보고 **{biphasic_count}건**",
            f"* **식후 안전시간 관리 설정:** 기본 {profile.safe_post_meal_hours}시간 (고위험 알레르겐 +1.0h, 알코올 +1.0h, 보조인자 +0.5h)",
            "",
            "---",
            "",
            "## 2. 누적 에피소드 시계열 추이표 (증상 무축소 전체 이력)",
        ]

        if not episodes:
            lines.append("등록된 아나필락시스 발생 에피소드가 없습니다.")
        else:
            lines.extend([
                "| 발생일 (시각) | 추정 유발 식단 | 동반 활동·보조 인자 | 환자 보고 증상 전체 (무축소) | 계통 분류 (참고) | 에피네프린 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ])
            for ep in episodes:
                s = ep.symptoms
                full_symptoms = cls._format_all_symptoms_inline(ep)

                if s.card_visual_loss or s.card_syncope:
                    ref_cls = f"{s.affected_organ_count}개 계통 · 시야/실신감 보고"
                elif s.is_anaphylaxis_suspected:
                    ref_cls = f"2개 이상 계통 ({s.affected_organ_count}계통, WAO 참고)"
                elif s.affected_organ_count == 1:
                    ref_cls = "단일 계통 보고"
                else:
                    ref_cls = "원문 참고"

                epi_str = f"투여 ({ep.emergency.epinephrine_time or '시각미상'})" if ep.emergency.epinephrine_used else "미사용"
                trig = cls._sanitize_table_cell(ep.suspected_triggers or "미기재")
                cof = cls._sanitize_table_cell(ep.cofactors or "미기재")
                lines.append(
                    f"| **{ep.incident_date}** ({ep.onset_time}) | {trig} | {cof} | {full_symptoms} | {ref_cls} | {epi_str} |"
                )

        lines.extend([
            "",
            "---",
            "",
            "## 3. 누적 기록 통계 (단순 빈도 집계)",
        ])

        if episodes and "systemic_involvement" in analysis:
            si = analysis["systemic_involvement"]
            alg_freq = analysis.get("allergen_frequency", {})
            act_freq = analysis.get("activity_frequency", {})
            alg_str = ", ".join([f"{k} {v}회" for k, v in alg_freq.items()]) if alg_freq else "특정 알레르겐 미분류"
            act_str = ", ".join([f"{k} {v}회" for k, v in act_freq.items()]) if act_freq else "운동 활동 기록 없음"

            lines.extend([
                "| 집계 항목 | 누적 통계 결과 | 참고 사항 |",
                "| :--- | :--- | :--- |",
                f"| **장기 계통별 보고 비율** | 피부 {si['skin_ratio']} / 호흡기 {si['respiratory_ratio']} / 심혈관 {si['cardiovascular_ratio']} / 소화기 {si['gi_ratio']} | 2개 이상 계통 보고 {wao_count}/{total_eps}건 |",
                f"| **추정 유발 알레르겐 빈도** | {alg_str} | 환자 기록 기반 단순 키워드 빈도 |",
                f"| **동반 활동·운동 빈도** | {act_str} | 식후 동반 활동 기록 집계 |",
                f"| **에피네프린 투여 이력** | {analysis['critical_risk_stats']['epinephrine_usage_rate']} (시야 이상·실신감 보고 {syncope_count}건) | 투여 기준 전문의 상담 참고 |",
            ])
        else:
            lines.append("누적 통계 산출을 위한 에피소드 데이터가 부족합니다.")

        # 4. 식단 알레르겐 노출 및 일일 컨디션 추이
        lines.extend([
            "",
            "---",
            "",
            "## 4. 일상 관리 추이 (식단 기록 및 컨디션 트래커 요약)",
        ])

        total_meals = meal_analytics.get("total_meals", 0)
        alg_exposed = meal_analytics.get("allergen_exposed_count", 0)
        alg_counts = meal_analytics.get("allergen_counts", {})
        meal_alg_summary = ", ".join([f"{k} {v}회" for k, v in alg_counts.items()]) if alg_counts else "노출 기록 없음"

        cond_total = len(condition_logs)
        recent_memos = []
        if cond_total > 0:
            ana_warn = sum(1 for c in condition_logs if c.get("anaphylaxis_status") != "NORMAL")
            asthma_warn = sum(1 for c in condition_logs if c.get("asthma_status") != "NORMAL")
            cold_cnt = sum(1 for c in condition_logs if c.get("cold_flu_active"))
            period_cnt = sum(1 for c in condition_logs if c.get("menstruation_active"))
            nsaids_cnt = sum(1 for c in condition_logs if c.get("nsaids_taken"))
            avg_fatigue = sum(int(c.get("fatigue_level", 1)) for c in condition_logs) / cond_total
            cond_summary = (
                f"총 {cond_total}회 기록 | 전조/발작 보고 {ana_warn}회, 천식 증상 보고 {asthma_warn}회 | "
                f"보조인자(감기 {cold_cnt}회, 생리 {period_cnt}회, NSAIDs {nsaids_cnt}회) | 평균 피로도 {avg_fatigue:.1f}/5.0"
            )
            latest_cond = condition_logs[0]
            latest_cond_str = (
                f"{str(latest_cond.get('recorded_at', ''))[:16].replace('T', ' ')} "
                f"(아나필락시스: {latest_cond.get('anaphylaxis_status')}, 천식: {latest_cond.get('asthma_status')}, 피로도: {latest_cond.get('fatigue_level')})"
            )
            for c in condition_logs:
                note_txt = str(c.get("notes") or "").strip()
                if note_txt:
                    dt_lbl = str(c.get("recorded_at", ""))[:16].replace("T", " ")
                    recent_memos.append(f"[{dt_lbl}] {note_txt}")
                if len(recent_memos) >= 5:
                    break
        else:
            cond_summary = "저장된 일일 컨디션 기록 없음"
            latest_cond_str = "없음"

        lines.extend([
            f"* **식단 타이머 누적 기록:** 총 {total_meals}건 (주의 알레르겐 포함 식사 {alg_exposed}건: {meal_alg_summary})",
            f"* **일일 컨디션 누적 추이:** {cond_summary}",
            f"* **최근 컨디션 상태:** {latest_cond_str}",
        ])
        if recent_memos:
            lines.append(f"* **최근 환자 컨디션 메모 원문 (최대 5건):** {' / '.join(recent_memos)}")

        # 5. 진료 시 확인 요청 사항
        lines.extend([
            "",
            "---",
            "",
            "## 5. 담당 전문의 진료 시 확인 요청 사항 (환자·보호자 메모)",
        ])
        q_idx = 1
        if syncope_count > epipen_count:
            lines.append(
                f"{q_idx}. **에피네프린 자가주사제 투여 기준 확인**: 시야 이상·실신감 보고 {syncope_count}건 중 투여 {epipen_count}건으로, 어떤 증상 시점에 투여해야 하는지 기준 및 처방 수량 확인 요청."
            )
            q_idx += 1
        lines.append(
            f"{q_idx}. **식후 운동 제한 간격 확인**: 현재 기본 {profile.safe_post_meal_hours}시간(알레르겐 +1시간) 기준으로 관리 중이며, 감작 알레르겐({', '.join(profile.known_allergens)}) 섭취 시 적정 간격 확인 요청."
        )
        q_idx += 1
        lines.append(
            f"{q_idx}. **천식 동반 관리 및 상비약 점검**: 천식 유지 요법과 증상 발생 시 흡입기·항히스타민제·에피네프린 사용 순서 확인 요청."
        )

        return "\n".join(lines)
