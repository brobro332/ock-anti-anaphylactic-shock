# 아키텍처 현대화 및 PWA 도입 로드맵

* **시스템명:** OCK Anaphylaxis Sentinel
* **작성 일자:** 2026년 12월 4일
* **현재 상태:** **1단계 완료** (인증·RBAC·정적 모듈 분리 기반 위에 FastAPI + Uvicorn 백엔드 전환 완료, 2·3단계 설계 및 로드맵 확정)

---

## 1. 전환 배경 및 핵심 원칙

최신 `main` 기준으로 백엔드에는 **롤링 세션 인증(7일/최대 30일)·승인제 회원가입·RBAC·CSRF 방어**가 도입되었고, 프론트엔드도 `src/web/static/{css,js}`로 파일 분리가 완료되었습니다. 다만 모바일 실사용과 추후 **PWA(홈 화면 설치·오프라인 응급 열람·식후 타이머 푸시 알림)** 도입을 고려하면 다음 구조적 개선이 필요합니다.

1. **웹서버 동시성 및 확장성**: 기존 `socketserver.TCPServer`는 단일 스레드 블로킹 구조여서 Gemini 변환·백업 요청 시 다른 API가 지연되며, Web Push(VAPID)·정적 캐시 헤더·비동기 워커 확장이 어렵습니다. *(→ 1단계에서 FastAPI + Uvicorn으로 해소)*
2. **바닐라 DOM 기반 프론트엔드 한계**: 파일이 분리되었더라도 전역 함수·수동 `innerHTML` 갱신 구조에서는 상태 동기화(타이머↔컨디션↔식단↔계정), 오프라인 캐시 무효화(파일 해시 번들링), PWA Service Worker 통합 관리 비용이 계속 증가합니다. *(→ 2단계에서 해소)*
3. **보존해야 할 핵심 자산**: `src/harness/`의 **Local-First 3중 영구 보존(Markdown + SQLite + Snapshot)**, **WAO 2020 결정론적 규칙 엔진**, **롤링 세션 인증·RBAC(`src/harness/auth.py`)** 는 그대로 유지하고 웹 레이어만 현대화합니다.

### 전체 3단계 로드맵

```mermaid
flowchart LR
    S1["1단계 (완료)<br/>FastAPI + Uvicorn 백엔드 전환<br/>(인증·RBAC·CSRF 100% 유지)"] --> S2["2단계 (예정)<br/>Vite + React + Tailwind<br/>프론트엔드 SPA 전환"]
    S2 --> S3["3단계 (예정)<br/>HTTPS + PWA 오프라인 캐싱<br/>+ 식후 타이머 Web Push 알림"]
```

| 단계 | 핵심 목표 | 배포 형태 | 상태 |
| :--- | :--- | :--- | :--- |
| **1단계** | `http.server` → `FastAPI + Uvicorn` 교체 (인증·RBAC·CSRF·API 100% 하위 호환) | 단일 Python 프로세스 + SQLite | **완료** |
| **2단계** | `src/web/static/*` 바닐라 JS → `Vite + React(TS) + Tailwind + vite-plugin-pwa` 전환 | FastAPI가 `frontend/dist` 정적 서빙 (단일 프로세스 유지) | 예정 |
| **3단계** | HTTPS 연결, PWA 설치, 오프라인 응급 가이드/동기화, Web Push(2h/4h 알림) | HTTPS 리버스 프록시(Nginx/Cloudflare Tunnel) + FastAPI | 예정 |

---

## 2. 1단계 완료 내역 (FastAPI + Uvicorn 전환)

### 2.1 변경된 파일
* `requirements.txt`: 최소 의존성 선언 (`fastapi`, `uvicorn`, `httpx`)
* `src/web/server.py`:
  * `create_app(storage, auth, hist_dir, seed_admin)` 팩토리 패턴 도입
  * 기존 **인증·승인제 회원가입·RBAC(환자/보호자/관리자)·7일 롤링 쿠키 자동 연장·CSRF 방어·보안 헤더·`/static/*` 정적 서빙** 100% 유지
  * 동기 엔드포인트의 Starlette 워커 스레드풀 실행으로 동시 요청 블로킹 해소
  * `GET /api/health` 헬스체크 및 `GET /api/docs` OpenAPI Swagger UI 추가
  * `SENTINEL_CORS_ORIGINS` 환경변수 지원 (2단계 Vite 개발 서버 연동 대비)
* `src/harness/storage.py`: `delete_timer_history` 삭제 결과 판정 버그 수정 (`DELETE` 직후 `rowcount` 기록)
* `tests/test_web_api.py`: 임시 DB/디렉토리 기반 FastAPI + 인증/RBAC/CSRF/백업 통합 테스트 4개 스위트 추가

### 2.2 실행 및 배포 시 주의사항
```bash
# 1. 최초 1회 의존성 설치 (로컬 & Ubuntu 서버 동일)
pip install -r requirements.txt
# Ubuntu 24.04 등 외부 패키지 제한 환경에서는 venv 권장:
# python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 2. 대시보드 실행 (기존 명령·start_dashboard.bat·deploy.sh 그대로 호환)
python run_dashboard.py 3003

# 또는 개발용 핫리로드 실행
python -m uvicorn src.web.server:app --host 0.0.0.0 --port 3003 --reload

# 3. API & 인증/RBAC 통합 테스트 실행
python -m unittest tests/test_web_api.py -v
```
* 대시보드: `http://localhost:3003`
* 헬스체크: `http://localhost:3003/api/health`
* Swagger API 문서: `http://localhost:3003/api/docs`

---

## 3. 2단계 설계: 프론트엔드 프레임워크 전환 (예정)

### 3.1 권장 기술 스택
* **빌드 도구**: `Vite` (빠른 개발 서버, 파일 해시 번들링으로 PWA 캐시 무효화 자동화)
* **UI 프레임워크**: `React + TypeScript` *(Vue 3 또는 Svelte 5로 대체해도 아키텍처 동일)*
* **스타일링**: `Tailwind CSS` (모바일 `100dvh` 앱 셸·반응형·응급 고대비 UI 일관성 확보)
* **서버 상태 관리**: `@tanstack/react-query` (타이머·컨디션·식단·계정 간 캐시 무효화 및 `401` 세션 만료 자동 처리)
* **PWA 플러그인**: `vite-plugin-pwa` (Workbox 기반 Service Worker 및 `manifest.webmanifest` 자동 생성)

### 3.2 목표 디렉토리 구조
```text
ock-anti-anaphylactic-shock/
├── src/
│   ├── harness/              # 기존 3중 보존 + auth.py + WAO 엔진 (변경 없음)
│   └── web/
│       └── server.py         # FastAPI API + frontend/dist 정적 서빙
├── frontend/                 # [신규] Vite + React + TS 프로젝트
│   ├── public/
│   │   └── icons/            # PWA 앱 아이콘 (192x192, 512x512, maskable)
│   ├── src/
│   │   ├── app/              # AppShell(100dvh 고정 헤더/푸터), AuthGate, RBAC 라우터
│   │   ├── shared/
│   │   │   ├── api/          # Typed API 클라이언트 (X-Requested-With, credentials, 401 처리)
│   │   │   └── ui/           # Card, Badge, Chip, Modal, Toast 공통 컴포넌트
│   │   └── features/
│   │       ├── auth/         # 로그인, 회원가입 신청, 내 계정 설정 모달
│   │       ├── timer/        # 식후 안전 타이머 + 인라인 식단 수정 + 최근 이력
│   │       ├── meals/        # 안심 식사 요약, 운동 전 식사시간 계산기, 14일 달력, 상세 통계
│   │       ├── condition/    # 다중 질환 트래커 + 저장 내역
│   │       ├── emergency/    # 119 브리핑, 에피네프린/체위/흡입기 가이드 (오프라인 최우선)
│   │       ├── memo/         # 간편 템플릿 + 자유 자연어 카톡 AI 기록기
│   │       ├── report/       # 의사용 A4 보고서 뷰어/인쇄 + 마크다운 직접 편집
│   │       ├── admin/        # 계정 승인·권한·활성 세션 원격 해제
│   │       └── system/       # 무결성 검증, 스냅샷/JSON 백업 및 복원
│   ├── vite.config.ts        # /api 프록시 + vite-plugin-pwa 설정
│   └── package.json
└── docs/
```

### 3.3 단일 프로세스 배포 유지 전략
프론트엔드를 분리하더라도 **운영 시 Node.js 서버를 별도로 띄우지 않습니다.**
1. 개발 시: `vite` (`localhost:5173`)가 `/api/*`를 FastAPI (`localhost:3003`)로 프록시.
2. 배포 시: `npm run build` 결과물(`frontend/dist/`)을 FastAPI가 직접 서빙:
   * `/assets/*` → `StaticFiles` 마운트 (`Cache-Control: public, max-age=31536000, immutable`)
   * `/manifest.webmanifest`, `/sw.js` → 루트 서빙 (`Cache-Control: no-cache`)
   * 그 외 프론트 라우트 → `frontend/dist/index.html` 반환 (SPA fallback)
3. 운영 구성은 기존과 동일하게 **Python 프로세스 1개 + SQLite 파일 1개**로 유지됩니다.

### 3.4 점진적 화면 이관 순서 (권장)
* **Phase 2A (기반 + 핵심 환자 화면)**: `AuthGate` + `AppShell` + `타이머` + `응급 가이드`
* **Phase 2B (일상 관리)**: `식단 분석 & 사전 플래너` + `일일 컨디션 트래커`
* **Phase 2C (기록·보호자·관리자)**: `카톡 메모 AI 기록기` + `의사용 A4 보고서/인쇄` + `계정/세션 관리` + `백업/무결성 검증` → 완료 시 기존 `src/web/static/*` 정리

---

## 4. 3단계 설계: HTTPS · PWA · Web Push 알림 (예정)

### 4.1 HTTPS 연결 방안 (PWA 설치·Push 필수 조건)
PWA 설치 및 Service Worker, Web Push는 **`https://` 환경이 필수**입니다. (이미 세션 쿠키에 `X-Forwarded-Proto: https` 감지 시 `Secure` 플래그 자동 부여가 구현되어 있습니다.)

| 방안 | 장점 | 적합한 상황 |
| :--- | :--- | :--- |
| **Cloudflare Tunnel (`cloudflared`)** | 포트 개방 불필요, 자동 HTTPS, 추가 보안 레이어 가능 | 가정용 PC·미니PC·소형 VPS에서 가장 간편 |
| **Nginx + Certbot (Let's Encrypt)** | 표준 리버스 프록시, `X-Forwarded-Proto` 및 정밀 헤더 제어 | 고정 공인 IP가 있는 클라우드 VPS (`04_deployment_guide.md` 연계) |
| **Tailscale + Tailscale Serve** | 외부 인터넷 노출 0%, 가족 기기 전용 사설 VPN + 자동 HTTPS | 완전 비공개 가족 전용 운영 시 |

### 4.2 PWA Manifest 및 캐싱 전략
* **Manifest 핵심 설정**:
  * `display: "standalone"`, `orientation: "portrait"`
  * `theme_color: "#ffffff"`, `background_color: "#f4f6f9"`
  * iOS 대응 메타 태그: `apple-mobile-web-app-capable`, `apple-touch-icon`, `viewport-fit=cover`
* **Workbox Service Worker 캐싱 정책**:
  * **App Shell (JS/CSS/아이콘)**: Precache → 오프라인 즉시 실행
  * **응급 가이드 (`emergency`)**: 정적 번들 포함 → 지하철·응급실 음영 지역에서도 100% 열람 보장
  * **읽기 API (`/api/timer/active`, `/api/status`, `/api/meals/analytics`)**: `NetworkFirst` (인증된 세션의 최신 상태 우선, 오프라인 시 제한적 폴백)
  * **업데이트 정책**: `registerType: "prompt"` — 새 버전 배포 시 하단 토스트로 즉시 업데이트 유도

### 4.3 식후 타이머 Web Push 알림 (VAPID)
FDEIA 환자에게 가장 실용적인 PWA 기능은 **브라우저를 닫아도 울리는 식후 안전 시간 알림**입니다.
* **백엔드 추가 요소**:
  * 패키지: `pywebpush` (VAPID 공개키/비밀키는 `.env` 관리)
  * SQLite 테이블: `push_subscriptions (id, user_id, endpoint, p256dh, auth, created_at)`
  * API 추가 (로그인 세션 인증 필수):
    * `GET /api/push/vapid-public-key`
    * `POST /api/push/subscribe` / `POST /api/push/unsubscribe`
  * 경량 백그라운드 워커(FastAPI `lifespan` asyncio 태스크): 활성 타이머를 30초 주기로 점검해 아래 시점에 1회 푸시 발송:
    1. **+2시간 극위험 구간 종료 시점**: `"극위험 구간(2시간)이 지났습니다. 아직 격한 운동은 주의하세요."`
    2. **목표 안전 시각(+4h / 알레르겐 +1h / 보조인자 +0.5h) 도달 시점**: `"식후 안전 시간이 완료되었습니다. 정상 활동 가능합니다."`
* **iOS 참고**: iOS Safari(16.4+)에서는 **홈 화면에 추가된 PWA**에서만 Web Push 구독이 가능하므로 앱 내 설치 안내 배너를 함께 제공합니다.

---

## 5. 다음 단계 착수 전 체크리스트

- [ ] **운영 서버(Ubuntu) 의존성 반영**: `deploy.sh` 실행 전 서버 Python(또는 `.venv`)에 `pip install -r requirements.txt` 적용
- [ ] **도메인 / HTTPS 방식 결정**: Cloudflare Tunnel vs Nginx+Certbot vs Tailscale 선택
- [ ] **프론트엔드 프레임워크 확정**: React(TS) vs Vue vs Svelte 선택
- [ ] **Node.js(LTS) 환경 확인**: 2단계 `frontend/` 빌드용 (`node -v`, `npm -v`)
- [ ] **PWA 아이콘 에셋 준비**: 192×192 / 512×512 PNG 아이콘
- [ ] **알림 대상 정책 결정**: 환자 기기 단독 알림 vs 보호자 기기 동시 알림
