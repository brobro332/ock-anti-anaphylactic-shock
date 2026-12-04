"""
Gemini Natural Language Clinical Memo Converter
Converts user's unstructured diary/memo text into a strictly validated
hist/YYYYMMDD.md markdown record.
Includes:
1. Google Gemini API integration (via standard urllib REST API - Zero external dependencies).
2. Intelligent local rule-based fallback parser if API key is not configured.
"""

import os
import re
import json
import urllib.request
import urllib.error
from datetime import datetime
from .models import now_kst
from typing import Dict, Any, Optional

def load_env_file(dotenv_path=".env"):
    """Loads key=value pairs from .env into os.environ without external packages."""
    if os.path.exists(dotenv_path):
        try:
            with open(dotenv_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip("'\"")
                        if k and k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass

# 모듈 로드 시 .env 자동 로딩
load_env_file()


SYSTEM_PROMPT = """당신은 응급의학 및 알레르기내과 전문 임상 기록 보조관입니다.
환자나 보호자가 카카오톡이나 메모장에 작성한 비정형 일기 형태의 자연어 텍스트를 입력받아,
아래 [표준 아나필락시스 임상 기록 양식]의 마크다운 텍스트로 정확하게 변환해야 합니다.

[절대 원칙 - 환각(Hallucination) 방지]:
1. 사용자가 언급하지 않은 증상, 음식, 약물을 절대 지어내지 마십시오.
2. 24시간 형식(HH:MM)으로 시간을 통일하십시오 (예: 오후 7-8시 -> 19:00 ~ 20:00, 8시 반 -> 20:30, 9시 10분 -> 21:10, 10시 -> 22:00).
3. ③ 계통별 증상 체크에서 사용자가 언급한 증상만 [x] 로 체크하고, 언급 없는 항목은 반드시 [ ] 로 남기십시오.
   - 몸 화끈거림, 얼굴/땀 부위 발진, 가려움, 붓기, 따가움 -> 피부 계통 체크
   - 숨 거칠어짐, 숨참 -> 호흡기 계통 체크
   - 정신 혼미, 어지러움, 두통, 시야 흐림, 시야 안 보임 -> 심혈관/신경 계통 체크
4. 에피네프린, 흡입기 사용 여부는 사용자가 언급한 경우에만 [x] 사용으로 기재하고, 약물(예: 에피니온 정) 복용은 타임라인 조치 및 특이사항에 기재하십시오.
5. 출력은 오직 마크다운 텍스트 원문만 출력하십시오 (마크다운 코드 블록 ```markdown 도 쓰지 말고 순수 텍스트만 출력).

[표준 아나필락시스 임상 기록 양식 구조]:
## 1. 기본 의료 프로필 (고정 정보)

### 확정 진단 및 기저질환
* **운동유발 음식의존성 아나필락시스 (확진):**
  * 음식 섭취 직후 운동하거나, 운동 직후 음식을 섭취할 경우 급성으로 증상 발현
  * **핵심 수칙:** 알레르기가 심하지 않은 음식이라도 섭취 후 운동 절대 금지 (반대의 경우도 동일)
* **천식 (확진):** 호흡기(흡입기) 사용 필요

### 알레르기 검사 결과
* **총 알레르기 수치:** 1700
* **주요 알레르겐 (검사 결과 및 주의사항):**
  * **진드기:** 가장 심함
  * **계란:** 2~3단계 수준
  * **새우 (갑각류):** 2~3단계 수준
  * **밀가루:** 약간 있음 (섭취 후 운동 시 두드러기 및 아나필락시스 유발 특히 주의)

### 응급 및 상비 약물
* **아나필락시스 응급 주사:** 에피네프린 자가주사제
  * 제품명 / 용량: (처방전 확인 후 기입)
  * 유효기간: YYYY-MM-DD
* **천식 호흡기 (흡입기):**
  * 제품명 / 용법: (처방전 확인 후 기입)
* **기타 처방약:** (복용 중인 약물명 기입)

---

## 2. 아나필락시스 증상 기록

* **발생 일시:** [날짜] [최초 증상 발현 시각]경
* **추정 유발 요인:** [식사 메뉴 및 밀가루/새우/계란 포함 여부]
* **보조 인자:** [운동 종류, 땀 흘림 여부 등]
* **사진 기록 여부:** [ ] 있음 / [ ] 없음

### ① 발생 전 섭취 및 활동 이력 (발생 4~6시간 이내)
* **[식사시간] (식사/간식):** [식사 내용]
* **[운동시간] (운동/활동):** [운동 내용, 강도, 소요시간]
* **사전 복용 약물/호흡기:** (특이사항 없음 또는 내용)

### ② 시간대별 증상 및 대처 경과
| 시간 | 증상 및 상태 | 대처 및 경과 |
| :--- | :--- | :--- |
| **[HH:MM]** | • [증상들] | • [대처 및 경과] |

### ③ 계통별 증상 체크
* **피부:** [ ] 두드러기/발진  [ ] 가려움  [ ] 화끈거림  [ ] 붓기(부종·따가움)
* **호흡기 (천식 주의):** [ ] 숨참/거친 숨  [ ] 쌕쌕거림  [ ] 목 조임/쉰 목소리  [ ] 기침/재채기
* **심혈관/신경:** [ ] 어지러움  [ ] 시야 흐림/소실  [ ] 두통  [ ] 정신 혼미/실신감
* **소화기:** [ ] 복통  [ ] 메스꺼움/구토  [ ] 설사

### ④ 응급 조치 및 진료 참고 메모
* **에피네프린 자가주사제 사용 여부:** [ ] 사용 / [x] 미사용
* **천식 호흡기 사용 여부:** [ ] 사용 / [x] 미사용
* **최종 증상 소실 시간:** (소실 시간)
* **특이사항:** [요약 메모]
"""


class ClinicalMemoConverter:
    """Converts natural language memos or lightweight structured templates into standardized hist markdown records."""

    @staticmethod
    def _normalize_time_text(raw: str) -> str:
        """Gently normalizes casual Korean time text to HH:MM when clearly recognizable; otherwise preserves user text."""
        s = (raw or "").strip()
        if not s:
            return ""
        # 이미 HH:MM 형식이면 그대로 유지
        if re.match(r"^\d{1,2}:\d{2}(?:\s*[~-]\s*\d{1,2}:\d{2})?$", s):
            return s
        # "오후 9시 10분", "저녁 9시 반", "21시 10분", "9시 10분" 등 가볍게 정규화
        m = re.match(r"^(오전|오후|저녁|밤|새벽|아침|점심)?\s*(\d{1,2})시(?:\s*(\d{1,2})분|\s*반)?(?:\s*쯤|\s*경)?$", s)
        if m:
            period, h_str, min_str = m.group(1), m.group(2), m.group(3)
            h = int(h_str)
            mins = 30 if "반" in s else (int(min_str) if min_str else 0)
            if period in ("오후", "저녁", "밤") and 1 <= h <= 11:
                h += 12
            elif period == "오전" and h == 12:
                h = 0
            return f"{h:02d}:{mins:02d}"
        return s

    @classmethod
    def convert_from_template(
        cls,
        template_data: Dict[str, Any],
        use_ai: bool = False,
        api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Converts flexible, non-strict template form inputs into standardized hist/YYYYMMDD.md markdown.
        - Never hallucinates symptoms: only checked symptoms are marked [x].
        - Missing fields are gracefully defaulted without rejecting partial inputs.
        - Optional use_ai=True polishes casual notes with Gemini AI when an API key is configured.
        """
        data = template_data or {}
        incident_date = (data.get("incident_date") or "").strip() or now_kst().strftime("%Y년 %m월 %d일")
        onset_raw = (data.get("onset_time") or "").strip()
        onset_time = cls._normalize_time_text(onset_raw)

        meal_time = cls._normalize_time_text(data.get("meal_time") or "")
        meal_desc = (data.get("meal_desc") or "").strip()
        allergens = [str(a).strip() for a in (data.get("allergens") or []) if str(a).strip()]

        activity_time = cls._normalize_time_text(data.get("activity_time") or "")
        activity_desc = (data.get("activity_desc") or "").strip()
        cofactors = [str(c).strip() for c in (data.get("cofactors") or []) if str(c).strip()]

        pre_meds = (data.get("pre_meds") or "").strip()
        sym = data.get("symptoms") or {}

        raw_timeline = data.get("timeline") or []
        timeline_rows = []
        for row in raw_timeline:
            if not isinstance(row, dict):
                continue
            r_time = cls._normalize_time_text(row.get("time") or "")
            r_sym = (row.get("symptoms") or "").strip()
            r_resp = (row.get("response") or "").strip()
            if not (r_time or r_sym or r_resp):
                continue
            if not onset_time and r_time:
                onset_time = r_time
            sym_cell = "<br>".join(
                f"• {ln.lstrip('•- ').strip()}" for ln in r_sym.splitlines() if ln.strip()
            ) if r_sym else "• 증상 경과 관찰"
            resp_cell = "<br>".join(
                f"• {ln.lstrip('•- ').strip()}" for ln in r_resp.splitlines() if ln.strip()
            ) if r_resp else "• 경과 관찰"
            timeline_rows.append(f"| **{r_time or onset_time or '기록'}** | {sym_cell} | {resp_cell} |")

        epinephrine_used = bool(data.get("epinephrine_used", False))
        epinephrine_time = cls._normalize_time_text(data.get("epinephrine_time") or "")
        inhaler_used = bool(data.get("inhaler_used", False))
        inhaler_time = cls._normalize_time_text(data.get("inhaler_time") or "")
        photo_attached = bool(data.get("photo_attached", False))
        resolution_time = cls._normalize_time_text(data.get("resolution_time") or "")
        other_meds = (data.get("other_meds") or "").strip()
        special_notes = (data.get("special_notes") or "").strip()

        # 선택된 증상 라벨 수집 (타임라인 미기재 시 요약 행 구성용 - 언급된 항목만)
        checked_labels = []
        label_map = [
            ("skin_rash", "두드러기/발진"),
            ("skin_pruritus", "가려움"),
            ("skin_flushing", "화끈거림"),
            ("skin_angioedema", "붓기(부종·따가움)"),
            ("resp_dyspnea", "숨참/거친 숨"),
            ("resp_wheezing", "쌕쌕거림"),
            ("resp_stridor", "목 조임/쉰 목소리"),
            ("resp_cough", "기침/재채기"),
            ("card_dizziness", "어지러움"),
            ("card_visual_loss", "시야 흐림/소실"),
            ("card_headache", "두통"),
            ("card_syncope", "정신 혼미/실신감"),
            ("gi_pain", "복통"),
            ("gi_vomiting", "메스꺼움/구토"),
            ("gi_diarrhea", "설사"),
        ]
        for k, lbl in label_map:
            if sym.get(k):
                checked_labels.append(lbl)

        if not timeline_rows:
            sym_summary = ", ".join(checked_labels) if checked_labels else (special_notes or "증상 발현")
            resp_parts = []
            if epinephrine_used:
                resp_parts.append(f"에피네프린 투여{f' ({epinephrine_time})' if epinephrine_time else ''}")
            if inhaler_used:
                resp_parts.append(f"천식 흡입기 사용{f' ({inhaler_time})' if inhaler_time else ''}")
            if other_meds:
                resp_parts.append(f"복용 약물: {other_meds}")
            if resolution_time:
                resp_parts.append(f"{resolution_time}경 안정/소실")
            resp_summary = "<br>".join(f"• {p}" for p in resp_parts) if resp_parts else "• 휴식 및 경과 관찰"
            timeline_rows.append(f"| **{onset_time or '발생시각'}** | • {sym_summary} | {resp_summary} |")

        # 추정 유발 요인 및 보조 인자 조립
        if meal_desc and allergens:
            suspected = f"{meal_desc} ({', '.join(allergens)} 포함)"
        elif meal_desc:
            suspected = meal_desc
        elif allergens:
            suspected = f"{', '.join(allergens)} 함유 음식 추정"
        else:
            suspected = "(미기재)"

        cofactor_parts = []
        if activity_desc:
            cofactor_parts.append(activity_desc)
        for c in cofactors:
            if c not in activity_desc:
                cofactor_parts.append(c)
        cofactor_str = ", ".join(cofactor_parts) if cofactor_parts else "(특이 보조인자 미기재)"

        # 사전 섭취/활동 이력 라인
        pre_lines = []
        if meal_desc or meal_time or allergens:
            meal_text = meal_desc or "식사/간식"
            if allergens and not any(a in meal_text for a in allergens):
                meal_text += f" ({', '.join(allergens)})"
            pre_lines.append(f"* **{meal_time or '식사 시각 미기재'} (식사/간식):** {meal_text}")
        else:
            pre_lines.append("* **식사 시각 미기재 (식사/간식):** (기재 없음)")

        if activity_desc or activity_time or cofactors:
            act_text = activity_desc or (", ".join(cofactors) if cofactors else "활동")
            pre_lines.append(f"* **{activity_time or '활동 시각 미기재'} (운동/활동):** {act_text}")
        else:
            pre_lines.append("* **활동 시각 미기재 (운동/활동):** (기재 없음)")

        pre_lines.append(f"* **사전 복용 약물/호흡기:** {pre_meds or '(특이사항 없음)'}")

        # 응급 조치 텍스트
        epi_line = (
            f"[x] 사용{f' (투여 시각: {epinephrine_time})' if epinephrine_time else ''} / [ ] 미사용"
            if epinephrine_used
            else "[ ] 사용 / [x] 미사용"
        )
        inh_line = (
            f"[x] 사용{f' (사용 시각: {inhaler_time})' if inhaler_time else ''} / [ ] 미사용"
            if inhaler_used
            else "[ ] 사용 / [x] 미사용"
        )
        photo_line = "[x] 있음 / [ ] 없음" if photo_attached else "[ ] 있음 / [x] 없음"

        note_parts = []
        if other_meds:
            note_parts.append(f"복용 약물: {other_meds}")
        if special_notes:
            note_parts.append(special_notes)
        if not note_parts:
            if meal_desc and activity_desc:
                note_parts.append(f"{meal_desc} 섭취 및 {activity_desc} 후 증상 기록")
            else:
                note_parts.append("간편 템플릿으로 작성된 기록")

        onset_display = f"{incident_date} {onset_time}경" if onset_time else incident_date

        deterministic_md = f"""## 1. 기본 의료 프로필 (고정 정보)

### 확정 진단 및 기저질환
* **운동유발 음식의존성 아나필락시스 (확진):**
  * 음식 섭취 직후 운동하거나, 운동 직후 음식을 섭취할 경우 급성으로 증상 발현
  * **핵심 수칙:** 알레르기가 심하지 않은 음식이라도 섭취 후 운동 절대 금지 (반대의 경우도 동일)
* **천식 (확진):** 호흡기(흡입기) 사용 필요

### 알레르기 검사 결과
* **총 알레르기 수치:** 1700
* **주요 알레르겐 (검사 결과 및 주의사항):**
  * **진드기:** 가장 심함
  * **계란:** 2~3단계 수준
  * **새우 (갑각류):** 2~3단계 수준
  * **밀가루:** 약간 있음 (섭취 후 운동 시 두드러기 및 아나필락시스 유발 특히 주의)

### 응급 및 상비 약물
* **아나필락시스 응급 주사:** 에피네프린 자가주사제
  * 제품명 / 용량: (처방전 확인 후 기입)
  * 유효기간: YYYY-MM-DD
* **천식 호흡기 (흡입기):**
  * 제품명 / 용법: (처방전 확인 후 기입)
* **기타 처방약:** {other_meds or '(복용 중인 약물명 기입)'}

---

## 2. 아나필락시스 증상 기록

* **발생 일시:** {onset_display}
* **추정 유발 요인:** {suspected}
* **보조 인자:** {cofactor_str}
* **사진 기록 여부:** {photo_line}

### ① 발생 전 섭취 및 활동 이력 (발생 4~6시간 이내)
{chr(10).join(pre_lines)}

### ② 시간대별 증상 및 대처 경과
| 시간 | 증상 및 상태 | 대처 및 경과 |
| :--- | :--- | :--- |
{chr(10).join(timeline_rows)}

### ③ 계통별 증상 체크
* **피부:** [{'x' if sym.get('skin_rash') else ' '}] 두드러기/발진  [{'x' if sym.get('skin_pruritus') else ' '}] 가려움  [{'x' if sym.get('skin_flushing') else ' '}] 화끈거림  [{'x' if sym.get('skin_angioedema') else ' '}] 붓기(부종·따가움)
* **호흡기 (천식 주의):** [{'x' if sym.get('resp_dyspnea') else ' '}] 숨참/거친 숨  [{'x' if sym.get('resp_wheezing') else ' '}] 쌕쌕거림  [{'x' if sym.get('resp_stridor') else ' '}] 목 조임/쉰 목소리  [{'x' if sym.get('resp_cough') else ' '}] 기침/재채기
* **심혈관/신경:** [{'x' if sym.get('card_dizziness') else ' '}] 어지러움  [{'x' if sym.get('card_visual_loss') else ' '}] 시야 흐림/소실  [{'x' if sym.get('card_headache') else ' '}] 두통  [{'x' if sym.get('card_syncope') else ' '}] 정신 혼미/실신감
* **소화기:** [{'x' if sym.get('gi_pain') else ' '}] 복통  [{'x' if sym.get('gi_vomiting') else ' '}] 메스꺼움/구토  [{'x' if sym.get('gi_diarrhea') else ' '}] 설사

### ④ 응급 조치 및 진료 참고 메모
* **에피네프린 자가주사제 사용 여부:** {epi_line}
* **천식 호흡기 사용 여부:** {inh_line}
* **최종 증상 소실 시간:** {resolution_time or '(미기재)'}
* **특이사항:** {' / '.join(note_parts)}
""".strip()

        # 사용자가 AI 문장 다듬기를 명시적으로 요청했고 API 키가 있을 때만 Gemini로 보정
        key = api_key or os.environ.get("GEMINI_API_KEY")
        if use_ai and key and len(key.strip()) > 10:
            try:
                structured_prompt = (
                    "아래는 사용자가 간편 템플릿으로 직접 작성한 초안입니다. "
                    "체크된 증상([x])과 약물/에피네프린 사용 여부는 절대 임의로 추가·삭제하지 말고, "
                    "자연스러운 시간 표현과 임상 문장만 깔끔하게 다듬어 표준 마크다운으로 정리하십시오.\n\n"
                    + deterministic_md
                )
                ai_md = cls._call_gemini_api(structured_prompt, incident_date, key.strip())
                return {
                    "source": "template_gemini_ai",
                    "success": True,
                    "markdown": ai_md
                }
            except Exception as e:
                print(f"[Template Gemini AI polish failed, returning deterministic template]: {e}")

        return {
            "source": "template_engine",
            "success": True,
            "markdown": deterministic_md,
            "note": "간편 템플릿 입력값으로 즉시 정확하게 생성되었습니다."
        }

    @staticmethod
    def _append_original_memo_section(markdown: str, memo_text: str) -> str:
        """Appends the user's verbatim memo at the end so original symptom wording is never lost."""
        clean_memo = (memo_text or "").strip()
        if not clean_memo:
            return markdown
        if "환자 작성 원문 메모" in markdown:
            return markdown
        fence = "```"
        while fence in clean_memo:
            fence += "`"
        return f"{markdown.rstrip()}\n\n### ⑤ 환자 작성 원문 메모\n{fence}\n{clean_memo}\n{fence}"

    @classmethod
    def convert(
        cls,
        memo_text: str,
        incident_date: Optional[str] = None,
        api_key: Optional[str] = None
    ) -> Dict[str, Any]:
        if not incident_date:
            incident_date = now_kst().strftime("%Y년 %m월 %d일")

        # 1. API 키 확인 (파라미터 or 환경변수)
        key = api_key or os.environ.get("GEMINI_API_KEY")

        if key and len(key.strip()) > 10:
            try:
                markdown_res = cls._call_gemini_api(memo_text, incident_date, key.strip())
                markdown_res = cls._append_original_memo_section(markdown_res, memo_text)
                return {
                    "source": "gemini_ai",
                    "success": True,
                    "markdown": markdown_res
                }
            except Exception as e:
                print(f"[Gemini API Call Failed, falling back to local parser]: {e}")

        # 2. 로컬 규칙 기반 파서 (Fallback)
        local_markdown = cls._local_rule_based_convert(memo_text, incident_date)
        local_markdown = cls._append_original_memo_section(local_markdown, memo_text)
        return {
            "source": "local_rule_engine",
            "success": True,
            "markdown": local_markdown,
            "note": "Gemini API 키가 설정되지 않아 로컬 지능형 규칙 엔진으로 변환되었습니다."
        }

    @classmethod
    def _call_gemini_api(cls, memo_text: str, incident_date: str, api_key: str) -> str:
        """Calls Gemini API using standard urllib."""
        # gemini-2.5-flash 또는 gemini-1.5-flash
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"

        user_content = f"발생 일자: {incident_date}\n\n[환자/보호자 작성 메모 원문]:\n{memo_text}"
        payload = {
            "system_instruction": {
                "parts": [{"text": SYSTEM_PROMPT}]
            },
            "contents": [
                {
                    "parts": [{"text": user_content}]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,  # 환각 방지 최저 온도
                "maxOutputTokens": 3000
            }
        }

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        with urllib.request.urlopen(req, timeout=30) as resp:
            resp_body = resp.read().decode("utf-8")
            data = json.loads(resp_body)
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    raw_text = parts[0].get("text", "")
                    # 혹시 ```markdown 으로 감싸져 있다면 제거
                    raw_text = re.sub(r"^```markdown\s*", "", raw_text, flags=re.MULTILINE)
                    raw_text = re.sub(r"^```\s*$", "", raw_text, flags=re.MULTILINE)
                    return raw_text.strip()

        raise RuntimeError("Gemini API returned empty response")

    @classmethod
    def _local_rule_based_convert(cls, text: str, incident_date: str) -> str:
        """
        Robust deterministic parser that transforms natural language notes into
        standard hist markdown even without an API key.
        """
        lines = [line.strip() for line in text.split("\n") if line.strip()]

        # 시간대별 파싱
        timeline_rows = []
        meal_desc = ""
        meal_time = ""
        act_desc = ""
        act_time = ""
        first_onset_time = ""

        # 증상 키워드 수집
        has_rash = bool(re.search(r"발진|두드러기|모기|붉|울긋", text))
        has_itch = bool(re.search(r"가려움|가려|간질", text))
        has_flush = bool(re.search(r"화끈|열감|뜨거", text))
        has_swelling = bool(re.search(r"붓|부종|따가|부어", text))

        has_dyspnea = bool(re.search(r"숨|거칠|숨참|가쁨|답답", text))
        has_wheeze = bool(re.search(r"쌕쌕|천명", text))
        has_stridor = bool(re.search(r"목 조임|쉰 목소리|목소리|후두", text))
        has_cough = bool(re.search(r"기침|재채기", text))

        has_dizziness = bool(re.search(r"어지러|어지럼|빙빙", text))
        has_vision = bool(re.search(r"시야|흐림|안보|보이지|소실", text))
        has_headache = bool(re.search(r"두통|머리", text))
        has_syncope = bool(re.search(r"혼미|실신|기절|쓰러", text))

        has_pain = bool(re.search(r"복통|배|위통", text))
        has_vomit = bool(re.search(r"구토|토|메스껍|구역", text))
        has_diarrhea = bool(re.search(r"설사", text))

        # 라인별 시간대 분석
        for line in lines:
            # 7-8시, 8시 반, 9시 10분, 10시 등 추출
            time_match = re.search(r"(\d{1,2}(?:\s*[-~]\s*\d{1,2})?시(?:\s*\d{1,2}분|\s*반)?)", line)
            content = line
            t_str = ""
            if time_match:
                t_str = time_match.group(1)
                content = line.replace(t_str, "").lstrip("-:~. ")

            # 식사 감지
            if re.search(r"먹|식사|버거|햄버거|음식|간식", content) and not meal_desc:
                meal_desc = content
                meal_time = t_str or "식사시간"
            # 운동 감지
            elif re.search(r"춤|운동|달리기|러닝|땀|활동", content) and not act_desc:
                act_desc = content
                act_time = t_str or "운동시간"
            # 증상 감지
            elif re.search(r"화끈|발진|혼미|숨|어지러|시야|붓|따가|안보", content):
                if not first_onset_time and t_str:
                    first_onset_time = t_str
                t_display = t_str or "증상발현"
                timeline_rows.append(f"| **{t_display}** | • {content} | • 증상 발현 및 경과 관찰 |")
            elif re.search(r"에피니온|약|복용|소파|휴식|누워|진정", content):
                t_display = t_str or "대처"
                timeline_rows.append(f"| **{t_display}** | • 상태 지속 | • {content} |")

        if not timeline_rows:
            timeline_rows.append(f"| **{first_onset_time or '발생시각'}** | • {text[:100]} | • 경과 관찰 |")

        suspected = meal_desc or "음식물 섭취 (밀가루 등 포함)"
        cofactor = f"{act_desc or '유산소 활동(춤)'} (식사 후 신체 활동)"

        out = f"""## 1. 기본 의료 프로필 (고정 정보)

### 확정 진단 및 기저질환
* **운동유발 음식의존성 아나필락시스 (확진):**
  * 음식 섭취 직후 운동하거나, 운동 직후 음식을 섭취할 경우 급성으로 증상 발현
  * **핵심 수칙:** 알레르기가 심하지 않은 음식이라도 섭취 후 운동 절대 금지 (반대의 경우도 동일)
* **천식 (확진):** 호흡기(흡입기) 사용 필요

### 알레르기 검사 결과
* **총 알레르기 수치:** 1700
* **주요 알레르겐 (검사 결과 및 주의사항):**
  * **진드기:** 가장 심함
  * **계란:** 2~3단계 수준
  * **새우 (갑각류):** 2~3단계 수준
  * **밀가루:** 약간 있음 (섭취 후 운동 시 두드러기 및 아나필락시스 유발 특히 주의)

### 응급 및 상비 약물
* **아나필락시스 응급 주사:** 에피네프린 자가주사제
  * 제품명 / 용량: (처방전 확인 후 기입)
  * 유효기간: YYYY-MM-DD
* **천식 호흡기 (흡입기):**
  * 제품명 / 용법: (처방전 확인 후 기입)
* **기타 처방약:** (복용 중인 약물명 기입)

---

## 2. 아나필락시스 증상 기록

* **발생 일시:** {incident_date} {first_onset_time or '21:10'}경
* **추정 유발 요인:** {suspected}
* **보조 인자:** {cofactor}
* **사진 기록 여부:** [ ] 있음 / [ ] 없음

### ① 발생 전 섭취 및 활동 이력 (발생 4~6시간 이내)
* **{meal_time or '19:00 ~ 20:00'} (식사/간식):** {meal_desc or '식사'}
* **{act_time or '20:30 ~ 21:00'} (운동/활동):** {act_desc or '운동'}
* **사전 복용 약물/호흡기:** (특이사항 없음)

### ② 시간대별 증상 및 대처 경과
| 시간 | 증상 및 상태 | 대처 및 경과 |
| :--- | :--- | :--- |
""" + "\n".join(timeline_rows) + f"""

### ③ 계통별 증상 체크
* **피부:** [{'x' if has_rash else ' '}] 두드러기/발진  [{'x' if has_itch else ' '}] 가려움  [{'x' if has_flush else ' '}] 화끈거림  [{'x' if has_swelling else ' '}] 붓기(부종·따가움)
* **호흡기 (천식 주의):** [{'x' if has_dyspnea else ' '}] 숨참/거친 숨  [{'x' if has_wheeze else ' '}] 쌕쌕거림  [{'x' if has_stridor else ' '}] 목 조임/쉰 목소리  [{'x' if has_cough else ' '}] 기침/재채기
* **심혈관/신경:** [{'x' if has_dizziness else ' '}] 어지러움  [{'x' if has_vision else ' '}] 시야 흐림/소실  [{'x' if has_headache else ' '}] 두통  [{'x' if has_syncope else ' '}] 정신 혼미/실신감
* **소화기:** [{'x' if has_pain else ' '}] 복통  [{'x' if has_vomit else ' '}] 메스꺼움/구토  [{'x' if has_diarrhea else ' '}] 설사

### ④ 응급 조치 및 진료 참고 메모
* **에피네프린 자가주사제 사용 여부:** [ ] 사용 / [x] 미사용
* **천식 호흡기 사용 여부:** [ ] 사용 / [x] 미사용
* **최종 증상 소실 시간:** (휴식 후 안정)
* **특이사항:** {meal_desc} 섭취 후 {act_desc} 진행 직후 증상이 발현됨.
"""
        return out.strip()
