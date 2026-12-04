# 🛡️ OCK Anaphylaxis Sentinel (아나필락시스 센티넬)

> **운동유발 음식의존성 아나필락시스(FDEIA)** 및 **천식(Asthma)** 환자의 생명 안전을 위한  
> **100% 팩트 기반 임상 데이터 적재, 인과관계 분석, 식후 안전 타이머 및 의사용 요약 리포트 시스템**

---

## 📌 1. 핵심 아키텍처 및 특징

1. **DB 소실 방지 (3중 방어 영구 보존 아키텍처 - Local-First 3-Tier)**:
   * **Tier 1 (원본 영구 보존)**: 사람이 메모장으로도 열어볼 수 있는 마크다운 파일 (`hist/YYYYMMDD.md`).
   * **Tier 2 (고속 쿼리 DB)**: ACID 트랜잭션 보장 로컬 SQLite (`data/sentinel.db`).
   * **Tier 3 (100% 재해 복구)**: DB가 날아가도 `python -m src.harness.harness_cli rehydrate` 명령 한 번으로 마크다운 원본에서 1초 만에 완전 복원.
2. **환각(Hallucination) 방지 원칙**:
   * 허황된 AI 추측 진단 배제.
   * 세계알레르기기구(WAO) 2020 기준 및 대한천식알레르기학회 가이드라인에 입각한 **결정론적 규칙(Rule Engine)**으로 4대 장기 계통 침범 판독.
3. **FDEIA 식후 운동 안전 타이머 (기본 4시간, 조절 가능)**:
   * 음식 섭취 후 0~2시간(🔴 DANGER: 절대 운동 금지), 2~4시간(🟡 CAUTION: 유산소/땀흘리기 금지), 4시간 이후(🟢 SAFE: 정상 활동).
   * 밀가루, 갑각류, 계란 등 고위험 알레르겐 또는 감기/생리 등 보조인자 감지 시 안전 버퍼(+1시간) 자동 연장 권고.
4. **다중 질환 실시간 상태 트래커 (Multi-Condition Tracker)**:
   * 아나필락시스(정상/전조/급성발작/이상성관찰), 천식(정상/기침/쌕쌕거림/흡입기사용/호흡곤란), 보조인자(감기·발열, 생리, 피로도, NSAIDs 소염진통제).
5. **전문의(알레르기내과) 외래 진료용 A4 임상 요약 리포트 자동 생성**:
   * 3분 진료 시간에 의사가 한눈에 파악할 수 있는 표준 의무기록 양식 Markdown/HTML 출력.

---

## 📚 2. 기획 및 설계 문서 (docs/)

* [01. 프로젝트 기획서 및 PRD (docs/01_project_charter_and_prd.md)](file:///d:/workspace/ock-anaphylactic-shock/docs/01_project_charter_and_prd.md)
* [02. 기술 아키텍처 및 데이터 모델 설계서 (docs/02_technical_architecture_and_data_model.md)](file:///d:/workspace/ock-anaphylactic-shock/docs/02_technical_architecture_and_data_model.md)
* [03. 임상 가이드라인 및 인과관계 분석 엔진 명세서 (docs/03_clinical_guidelines_and_causal_engine.md)](file:///d:/workspace/ock-anaphylactic-shock/docs/03_clinical_guidelines_and_causal_engine.md)
* [04. 클라우드 및 서버 배포 가이드 (docs/04_deployment_guide.md)](docs/04_deployment_guide.md)
* [05. 아키텍처 현대화 및 PWA 도입 로드맵 (docs/05_architecture_migration_and_pwa_roadmap.md)](docs/05_architecture_migration_and_pwa_roadmap.md)
* [샘플 전문의 임상 요약 보고서 (docs/sample_doctor_report.md)](file:///d:/workspace/ock-anaphylactic-shock/docs/sample_doctor_report.md)

---

## 🚀 3. 사용 방법

### 3.1 로컬 대시보드 웹 실행 (FastAPI + Uvicorn)
의존성 설치 후 바로 실행됩니다:
```bash
pip install -r requirements.txt
python run_dashboard.py 3003
```
브라우저에서 `http://localhost:3003` 접속 시 (API 문서: `http://localhost:3003/api/docs`):
* **식후 안전 시간 카운트다운 타이머** (기본 4시간, 슬라이더 조절)
* **다중 질환 상태 실시간 토글 관리기** (아나필락시스, 천식, 감기/생리/피로)
* **의사용 임상 요약서 원클릭 인쇄/PDF 저장**

---

### 3.2 하네스 CLI (Harness CLI) 활용

#### 1) 에피소드 마크다운 기록 적재 및 검증 (Ingest)
```bash
python -m src.harness.harness_cli ingest hist/20261129.md
```

#### 2) 누적 에피소드 인과관계 및 통계 분석 (Analyze)
```bash
python -m src.harness.harness_cli analyze
```

#### 3) 의사용 A4 임상 요약서 생성 (Report)
```bash
python -m src.harness.harness_cli report --output docs/doctor_report.md
```

#### 4) 100% DB 재해 복구 (Rehydrate)
DB가 실수로 삭제되었을 때 마크다운 파일들로부터 1초 만에 전체 복구:
```bash
python -m src.harness.harness_cli rehydrate --dir hist
```

#### 5) 식후 운동 안전 타이머 확인 (Timer)
```bash
python -m src.harness.harness_cli timer --meal-end 20:00 --safe-hours 4.0
```

---

## 🧪 4. 자동화 테스트 실행
```bash
python -m unittest discover tests
```
