# 기술 아키텍처 및 데이터 모델 설계서

* **시스템명:** OCK Anaphylaxis Sentinel Architecture
* **버전:** v1.0.0
* **작성 일자:** 2026년 11월 30일

---

## 1. 아키텍처 개요 및 3중 영구 보존 전략 (Local-First 3-Tier Persistence)

의료 데이터, 특히 생명이 달린 아나필락시스 이력 데이터에서 가장 중요한 원칙은 **"어떤 시스템 오류, 포맷, 컨테이너 장애에도 데이터는 절대 소실되지 않아야 한다"**입니다.

### 1.1 데이터 보존 3중 방어망

```
[ Tier 1: Human-Readable Markdown/JSON ]  <--- Source of Truth (영구 보존 원본)
  • hist/YYYYMMDD.md
  • 사람이 메모장으로 열 수 있고, 인쇄 및 Git/클라우드 동기화 가능
       │
       ▼ (Parser & Ingestion Harness)
[ Tier 2: Indexed SQLite Database ]       <--- Query & Analytics Engine (고속 연산)
  • data/sentinel.db (ACID 트랜잭션, 단일 파일 로컬 DB)
  • 타임라인 인덱싱, 계통별 집계, 상관관계 통계
       │
       ▼ (Automated Backup & Rehydrate)
[ Tier 3: Time-stamped Snapshot Archive ] <--- Disaster Recovery (재해 복구)
  • backups/snapshot_YYYYMMDD_HHMMSS.sql
  • 언제든 "harness rehydrate" 명령으로 Tier 1에서 DB 100% 재구축 가능
```

### 1.2 왜 도커보다 로컬 기반이 안전한가?
1. **도커 볼륨 유실 위험 배제**: 비전문가 환경이나 긴급한 의료 현장에서 `docker-compose down -v` 실수나 바인드 마운트 경로 오류로 인한 DB 증발을 원천 차단합니다.
2. **비상시 즉각 열람**: 병원 응급실이나 외래 진료실에서 노트북/태블릿/스마트폰으로 마크다운 파일을 바로 열어 의사에게 보여줄 수 있습니다.
3. **가벼움과 독립성**: 파이썬 표준 라이브러리(SQLite3, Dataclasses, json) 중심 설계로 외부 무거운 종속성 없이 어디서든 즉시 실행됩니다.

---

## 2. 임상 데이터 모델 및 스키마 설계

### 2.1 논리적 엔티티 관계도 (ERD)

```
┌─────────────────────────┐
│     PatientProfile      │
│ ─────────────────────── │
│ * id (PK)               │
│ * name                  │
│ * total_ige             │
│ * primary_diagnosis     │
│ * safe_post_meal_hours  │ (기본 4시간)
└───────────┬─────────────┘
            │ 1:N
            ▼
┌─────────────────────────┐        ┌─────────────────────────┐
│         Episode         │ 1:N    │     TimelineEvent       │
│ ─────────────────────── │───────>│ ─────────────────────── │
│ * id (PK)               │        │ * id (PK)               │
│ * patient_id (FK)       │        │ * episode_id (FK)       │
│ * incident_date         │        │ * timestamp             │
│ * onset_time            │        │ * event_type            │ (MEAL/ACTIVITY/SYMPTOM/DRUG)
│ * suspected_triggers    │        │ * description           │
│ * cofactors             │        │ * details_json          │
│ * resolution_time       │        └─────────────────────────┘
│ * biphasic_recurrence   │
└───────────┬─────────────┘
            │ 1:1
            ▼
┌─────────────────────────┐        ┌─────────────────────────┐
│    SymptomAssessment    │        │    EmergencyResponse    │
│ ─────────────────────── │        │ ─────────────────────── │
│ * episode_id (PK, FK)   │        │ * episode_id (PK, FK)   │
│ * skin_urticaria (BOOL) │        │ * epinephrine_used      │ (BOOL)
│ * skin_angioedema (BOOL)│        │ * epinephrine_time      │
│ * resp_dyspnea (BOOL)   │        │ * inhaler_used          │ (BOOL)
│ * resp_wheezing (BOOL)  │        │ * inhaler_time          │
│ * card_presyncope (BOOL)│        │ * er_visit (BOOL)       │
│ * gi_abdominal (BOOL)   │        │ * notes                 │
└─────────────────────────┘        └─────────────────────────┘
```

### 2.2 SQLite 물리 DDL 명세

```sql
-- 1. 환자 기본 프로필 (고정 임상 정보)
CREATE TABLE IF NOT EXISTS patient_profile (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    total_ige REAL,
    primary_diagnosis TEXT,
    known_allergens TEXT, -- JSON Array: ["진드기", "새우", "계란", "밀가루"]
    safe_post_meal_hours REAL DEFAULT 4.0, -- 식후 운동 안전 기준 시간 (기본 4.0시간)
    epipen_name TEXT,
    epipen_expiry DATE,
    inhaler_name TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. 아나필락시스 발생 에피소드
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    incident_date DATE NOT NULL,
    onset_time TIME NOT NULL,
    suspected_triggers TEXT,
    cofactors TEXT,
    photo_attached BOOLEAN DEFAULT 0,
    resolution_time TIME,
    biphasic_recurrence BOOLEAN DEFAULT 0,
    special_notes TEXT,
    raw_markdown_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(patient_id) REFERENCES patient_profile(id)
);

-- 3. 통합 타임라인 이벤트 (식사, 운동, 증상, 투약 시계열)
CREATE TABLE IF NOT EXISTS timeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL,
    event_time TIME NOT NULL,
    event_type TEXT NOT NULL, -- 'INGESTION', 'ACTIVITY', 'SYMPTOM', 'MEDICATION'
    title TEXT NOT NULL,
    details TEXT,
    duration_minutes INTEGER,
    allergen_tags TEXT, -- JSON Array: ["밀가루", "닭고기"]
    intensity TEXT,     -- 'LOW', 'MODERATE', 'VIGOROUS'
    FOREIGN KEY(episode_id) REFERENCES episodes(id)
);

-- 4. 계통별 증상 체크 (WHO/WAO 아나필락시스 4대 장기 침범 판독용)
CREATE TABLE IF NOT EXISTS symptom_assessments (
    episode_id TEXT PRIMARY KEY,
    skin_rash BOOLEAN DEFAULT 0,
    skin_pruritus BOOLEAN DEFAULT 0,
    skin_flushing BOOLEAN DEFAULT 0,
    skin_angioedema BOOLEAN DEFAULT 0,
    resp_dyspnea BOOLEAN DEFAULT 0,
    resp_wheezing BOOLEAN DEFAULT 0,
    resp_stridor BOOLEAN DEFAULT 0,
    resp_cough BOOLEAN DEFAULT 0,
    card_dizziness BOOLEAN DEFAULT 0,
    card_visual_loss BOOLEAN DEFAULT 0,
    card_headache BOOLEAN DEFAULT 0,
    card_syncope BOOLEAN DEFAULT 0,
    gi_pain BOOLEAN DEFAULT 0,
    gi_vomiting BOOLEAN DEFAULT 0,
    gi_diarrhea BOOLEAN DEFAULT 0,
    organ_systems_affected INTEGER DEFAULT 0, -- 침범 장기 계통 수 (>=2 일 때 아나필락시스 확정 기준)
    FOREIGN KEY(episode_id) REFERENCES episodes(id)
);

-- 5. 응급 처치 및 약물 반응
CREATE TABLE IF NOT EXISTS emergency_responses (
    episode_id TEXT PRIMARY KEY,
    epinephrine_used BOOLEAN DEFAULT 0,
    epinephrine_time TIME,
    inhaler_used BOOLEAN DEFAULT 0,
    inhaler_time TIME,
    antihistamine_used BOOLEAN DEFAULT 0,
    antihistamine_name TEXT,
    emergency_call_119 BOOLEAN DEFAULT 0,
    er_visit BOOLEAN DEFAULT 0,
    outcome_summary TEXT,
    FOREIGN KEY(episode_id) REFERENCES episodes(id)
);

-- 6. 실시간 다중 질환 상태 스냅샷 (현재 상태 모니터링)
CREATE TABLE IF NOT EXISTS condition_status_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    anaphylaxis_status TEXT NOT NULL, -- 'NORMAL', 'WARNING', 'ACUTE', 'BIPHASIC_MONITOR'
    asthma_status TEXT NOT NULL,       -- 'NORMAL', 'COUGH', 'WHEEZING', 'INHALER_USED', 'CRITICAL'
    cold_flu_active BOOLEAN DEFAULT 0, -- 감기/독감
    menstruation_active BOOLEAN DEFAULT 0, -- 생리 주기
    fatigue_level INTEGER DEFAULT 1,   -- 1(보통) ~ 5(극심)
    nsaids_taken BOOLEAN DEFAULT 0,    -- 진통소염제 복용
    notes TEXT
);
```

---

## 3. 하네스(Harness) 파이프라인 아키텍처

하네스는 시스템의 핵심 두뇌 역할을 수행하며, 다음 컴포넌트로 구성됩니다:

```
[ Markdown File / GUI Input ]
           │
           ▼
┌─────────────────────────────────┐
│     Harness Parser              │ --> 정규식 & 섹션 기반 마크다운 구조화
└────────────────┬────────────────┘
                 │
                 ▼
┌─────────────────────────────────┐
│     Harness Validator           │ --> 시간 논리 체크, 필수 항목 검증, 침범 계통 수 계산
└────────────────┬────────────────┘
                 │
                 ▼
┌─────────────────────────────────┐
│     Harness Storage             │ --> SQLite 트랜잭션 기록 & JSON/DB 스냅샷 보존
└────────────────┬────────────────┘
                 │
        ┌────────┴────────┐
        ▼                 ▼
┌──────────────┐   ┌──────────────┐
│ Causal       │   │ Medical      │
│ Analyzer     │   │ Reporter     │
└──────────────┘   └──────────────┘
  (통계/패턴 분석)     (의사용 A4 리포트)
```

### 3.1 컴포넌트별 책임
1. **`parser.py`**:
   - `templates/hist.md` 양식의 구조화되지 않은 텍스트를 파싱하여 엄격한 `Episode` 데이터 객체로 변환.
   - 날짜, 섭취 음식, 활동 강도, 시간대별 테이블, 체크박스(`[x]`) 상태 정확하게 추출.
2. **`validator.py`**:
   - **시간 역전 검증**: 식사 시작 $\le$ 식사 종료 $\le$ 운동 시작 $\le$ 증상 발현 시각 검증.
   - **임상 중증도 판독**: 피부/호흡기/심혈관/소화기 중 몇 개 계통이 침범되었는지 계산 ($\ge 2$ 계통 침범 시 아나필락시스 플래그 활성화).
   - **응급 결측치 알림**: 심혈관 시야 상실(쇼크 징후)이 발생했는데 에피네프린이 미사용된 경우 주의 플래그 표기.
3. **`storage.py`**:
   - SQLite DB 연결 관리, 트랜잭션 보장, 스냅샷 생성.
   - **Rehydrate 기능**: `hist/` 폴더 내 모든 마크다운 파일을 일괄 재파싱하여 빈 DB에서도 단 몇 초 만에 완전 복원.
4. **`analyzer.py`**:
   - FDEIA 유발 간격($\Delta t = \text{운동시작시각} - \text{식사종료시각}$) 통계 도출.
   - 알레르겐별 발생 빈도 및 보조인자 결합 패턴 분석.
5. **`safety_timer.py`**:
   - 식사 시각과 환자 설정 안전 시간(기본 4시간)을 기준으로 현재 시각의 안전/주의/위험 상태 및 잔여 카운트다운 계산.
6. **`reporter.py`**:
   - 전문의가 선호하는 표준 의학 양식(의무기록 요약)의 Markdown 및 HTML/A4 인쇄 포맷 출력.

---

## 4. UI 및 사용자 인터페이스 설계

### 4.1 FDEIA 식후 안전 타이머 UI
* **대시보드 상단 고정 컴포넌트**:
  * 식사 시작/종료 시각 입력 버튼 (예: "방금 식사 완료").
  * 원형 게이지 / 프로그레스 바:
    * 0~2시간: 🔴 **DANGER (절대 운동 금지)**
    * 2~4시간: 🟡 **CAUTION (격렬한 운동 금지, 가벼운 일상 활동만 가능)**
    * 4시간+: 🟢 **SAFE (소화 완료)**
  * 안전 시간 기준 슬라이더 (2시간 ~ 6시간 조절 가능, 기본값 4시간).
  * 음식에 밀가루/갑각류/계란 태그 시: "⚠️ 위험 알레르겐 감지: 안전 시간을 5시간으로 연장할 것을 권장합니다" 배너 출력.

### 4.2 다중 질환 실시간 상태 관리 UI
* **토글 버튼 그룹**:
  * **아나필락시스**: [정상] / [전조증상(가려움)] / [급성발작] / [회복관찰]
  * **천식**: [정상] / [기침] / [쌕쌕거림] / [흡입기사용] / [위험]
  * **보조인자 (Cofactors)**:
    * [감기/발열 ON/OFF]
    * [생리 기간 ON/OFF]
    * [수면부족/피로 슬라이더 1~5]
    * [NSAIDs 진통제 복용 ON/OFF]
* 클릭 시 로컬 DB에 타임스탬프와 함께 즉시 저장되어 향후 인과관계 분석의 핵심 변수로 활용.
