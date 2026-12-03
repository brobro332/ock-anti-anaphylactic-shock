"""
Harness Parser Module
Parses Markdown clinical records into structured Episode and PatientProfile models.
"""

import re
import os
from typing import Tuple, Optional, List
from .models import (
    PatientProfile,
    Episode,
    TimelineEvent,
    EventType,
    SymptomAssessment,
    EmergencyResponse
)


class HistParser:
    """Parses templates/hist.md and hist/YYYYMMDD[.md] Markdown files."""

    @classmethod
    def parse_file(cls, filepath: str) -> Tuple[PatientProfile, Episode]:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
        return cls.parse_content(content, filepath=filepath)

    @classmethod
    def parse_content(cls, content: str, filepath: Optional[str] = None) -> Tuple[PatientProfile, Episode]:
        # 파일명에서 년월일 id 추출 (예: 20261129.md 또는 20261129 -> 20261129)
        base_id = "unknown_episode"
        if filepath:
            filename = os.path.basename(filepath)
            m = re.match(r"(\d{8})", filename)
            if m:
                base_id = m.group(1)

        profile = cls._parse_profile(content)
        episode = cls._parse_episode(content, episode_id=base_id, filepath=filepath)
        return profile, episode

    @classmethod
    def _parse_profile(cls, content: str) -> PatientProfile:
        profile = PatientProfile()

        # 총 알레르기 수치
        ige_match = re.search(r"총 알레르기 수치:\s*\**(\d+)", content)
        if ige_match:
            profile.total_ige = float(ige_match.group(1))

        # 에피네프린 유효기간
        epipen_exp = re.search(r"유효기간:\s*(\d{4}-\d{2}-\d{2})", content)
        if epipen_exp:
            profile.epipen_expiry = epipen_exp.group(1)

        # 주요 알레르겐
        allergens = []
        if "진드기" in content:
            allergens.append("진드기")
        if "계란" in content:
            allergens.append("계란")
        if "새우" in content or "갑각류" in content:
            allergens.append("새우(갑각류)")
        if "밀가루" in content:
            allergens.append("밀가루")
        if allergens:
            profile.known_allergens = allergens

        return profile

    @classmethod
    def _parse_episode(cls, content: str, episode_id: str, filepath: Optional[str]) -> Episode:
        # 발생 일시
        incident_date = ""
        onset_time = ""
        date_match = re.search(r"발생 일시:\s*(.+?)(?:\n|$)", content)
        if date_match:
            full_date_str = date_match.group(1).strip()
            # 2026년 11월 29일 (일) 21:10경 등 추출
            dm = re.search(r"(\d{4}년\s*\d{1,2}월\s*\d{1,2}일)", full_date_str)
            if dm:
                incident_date = dm.group(1)
            else:
                incident_date = full_date_str
            tm = re.search(r"(\d{1,2}:\d{2})", full_date_str)
            if tm:
                onset_time = tm.group(1)

        # 추정 유발 요인
        suspected_triggers = ""
        trig_match = re.search(r"추정 유발 요인:\s*(.+?)(?:\n|$)", content)
        if trig_match:
            suspected_triggers = trig_match.group(1).replace("**", "").strip()

        # 보조 인자
        cofactors = ""
        cofactor_match = re.search(r"보조 인자:\s*(.+?)(?:\n|$)", content)
        if cofactor_match:
            cofactors = cofactor_match.group(1).replace("**", "").strip()

        # 사진 첨부 여부
        photo_attached = "[x] 있음" in content or "[X] 있음" in content

        # 타임라인 파싱 (1) 사전 섭취 및 활동 이력
        timeline_events: List[TimelineEvent] = []
        hist_section_1 = re.search(r"### ① 발생 전 섭취 및 활동 이력.*?\n(.*?)(?=### ②|$)", content, re.DOTALL)
        if hist_section_1:
            lines = hist_section_1.group(1).strip().split("\n")
            for line in lines:
                line = line.strip()
                if not line.startswith("*"):
                    continue
                # 예: * **19:00 ~ 20:00 (식사/간식):** 내용 또는 * **19:00 ~ 20:00 (식사/간식)**: 내용
                m = re.match(r"\*\s*\*\*(.+?):?\*\*:?\s*(.*)", line)
                if m:
                    time_and_title = m.group(1).rstrip(":").strip()
                    desc = m.group(2).strip()
                    event_type = EventType.OTHER
                    if "식사" in time_and_title or "간식" in time_and_title:
                        event_type = EventType.INGESTION
                    elif "운동" in time_and_title or "활동" in time_and_title:
                        event_type = EventType.ACTIVITY
                    elif "약물" in time_and_title or "호흡기" in time_and_title:
                        event_type = EventType.MEDICATION

                    # 알레르겐 태그 추출
                    allergen_tags = []
                    for alg in ["밀가루", "새우", "계란", "갑각류", "우유", "땅콩"]:
                        if alg in desc:
                            allergen_tags.append(alg)

                    timeline_events.append(
                        TimelineEvent(
                            time_str=time_and_title,
                            event_type=event_type,
                            title=time_and_title,
                            description=desc,
                            allergen_tags=allergen_tags
                        )
                    )

        # 타임라인 파싱 (2) 시간대별 증상 및 대처 경과 테이블
        table_section = re.search(r"### ② 시간대별 증상 및 대처 경과.*?\n(.*?)(?=### ③|$)", content, re.DOTALL)
        if table_section:
            t_lines = table_section.group(1).strip().split("\n")
            for t_line in t_lines:
                t_line = t_line.strip()
                if not t_line.startswith("|"):
                    continue
                if re.match(r"^\|[\s|:-]+\|$", t_line):
                    continue
                raw_parts = [p.strip() for p in t_line.strip("|").split("|")]
                if not raw_parts or raw_parts[0].replace("**", "").strip() == "시간":
                    continue
                if len(raw_parts) >= 2:
                    t_time = raw_parts[0].replace("**", "").strip()
                    symptoms = re.sub(r"<br\s*/?>", "\n", raw_parts[1], flags=re.IGNORECASE).strip()
                    response = re.sub(r"<br\s*/?>", "\n", raw_parts[2], flags=re.IGNORECASE).strip() if len(raw_parts) >= 3 else ""
                    desc = f"증상: {symptoms}"
                    if response:
                        desc += f" | 조치: {response}"
                    timeline_events.append(
                        TimelineEvent(
                            time_str=t_time,
                            event_type=EventType.SYMPTOM,
                            title="증상 발현 및 경과",
                            description=desc
                        )
                    )

        # 계통별 증상 체크박스 파싱
        symptoms = SymptomAssessment()
        symptom_section = re.search(r"### ③ 계통별 증상 체크.*?\n(.*?)(?=### ④|$)", content, re.DOTALL)
        if symptom_section:
            s_text = symptom_section.group(1)
            # 피부
            symptoms.skin_rash = bool(re.search(r"\[[xX]\]\s*(?:두드러기|발진)", s_text))
            symptoms.skin_pruritus = bool(re.search(r"\[[xX]\]\s*가려움", s_text))
            symptoms.skin_flushing = bool(re.search(r"\[[xX]\]\s*화끈거림", s_text))
            symptoms.skin_angioedema = bool(re.search(r"\[[xX]\]\s*붓기", s_text))
            # 호흡기
            symptoms.resp_dyspnea = bool(re.search(r"\[[xX]\]\s*숨참|거친 숨", s_text))
            symptoms.resp_wheezing = bool(re.search(r"\[[xX]\]\s*쌕쌕거림", s_text))
            symptoms.resp_stridor = bool(re.search(r"\[[xX]\]\s*(?:목 조임|쉰 목소리)", s_text))
            symptoms.resp_cough = bool(re.search(r"\[[xX]\]\s*(?:기침|재채기)", s_text))
            # 심혈관/신경
            symptoms.card_dizziness = bool(re.search(r"\[[xX]\]\s*어지러움", s_text))
            symptoms.card_visual_loss = bool(re.search(r"\[[xX]\]\s*(?:시야 흐림|시야 소실)", s_text))
            symptoms.card_headache = bool(re.search(r"\[[xX]\]\s*두통", s_text))
            symptoms.card_syncope = bool(re.search(r"\[[xX]\]\s*(?:정신 혼미|실신감)", s_text))
            # 소화기
            symptoms.gi_pain = bool(re.search(r"\[[xX]\]\s*복통", s_text))
            symptoms.gi_vomiting = bool(re.search(r"\[[xX]\]\s*(?:메스꺼움|구토)", s_text))
            symptoms.gi_diarrhea = bool(re.search(r"\[[xX]\]\s*설사", s_text))

        # 응급 조치 파싱
        emergency = EmergencyResponse()
        em_section = re.search(r"### ④ 응급 조치 및 진료 참고 메모.*?\n(.*?)$", content, re.DOTALL)
        special_notes = ""
        if em_section:
            em_text = em_section.group(1)
            # 에피네프린
            if re.search(r"에피네프린 자가주사제.*?\[[xX]\]\s*사용(?!\s*\(투여 시각:\s*HH:MM\))", em_text):
                emergency.epinephrine_used = True
                ep_tm = re.search(r"투여 시각:\s*(\d{1,2}:\d{2})", em_text)
                if ep_tm:
                    emergency.epinephrine_time = ep_tm.group(1)
            else:
                emergency.epinephrine_used = False

            # 천식 호흡기
            if re.search(r"천식 호흡기.*?\[[xX]\]\s*사용(?!\s*\(사용 시각:\s*HH:MM\))", em_text):
                emergency.inhaler_used = True
                in_tm = re.search(r"사용 시각:\s*(\d{1,2}:\d{2})", em_text)
                if in_tm:
                    emergency.inhaler_time = in_tm.group(1)
            else:
                emergency.inhaler_used = False

            # 이상성 반응
            emergency.biphasic_recurrence = bool(re.search(r"이상성 반응 재발 여부:\s*\[[xX]\]\s*있음", em_text))

            # 소실 시각
            res_tm = re.search(r"최종 증상 소실 시간:\s*([^\n*]+)", em_text)
            if res_tm:
                emergency.resolution_time = res_tm.group(1).strip()

            # 특이사항
            note_match = re.search(r"\*\s*\*{0,2}특이사항:?\*{0,2}:?\s*(.+?)(?:\n|$)", em_text)
            if note_match:
                special_notes = note_match.group(1).strip()

        return Episode(
            id=episode_id,
            incident_date=incident_date,
            onset_time=onset_time,
            suspected_triggers=suspected_triggers,
            cofactors=cofactors,
            photo_attached=photo_attached,
            timeline=timeline_events,
            symptoms=symptoms,
            emergency=emergency,
            special_notes=special_notes,
            raw_markdown_path=filepath
        )
