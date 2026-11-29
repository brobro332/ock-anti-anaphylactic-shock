# 아나필락시스 센티넬(Sentinel) 클라우드 및 서버 배포 가이드

> **핵심 답변:**  
> **"네, 맞습니다! 우리가 만든 프로젝트 폴더를 서버에 그대로 복사하고 `python run_dashboard.py 3003`만 실행하면, 외부에서 `http://서버공인IP:3003`으로 접속하여 웹 화면과 모든 백엔드 API(타이머, 일자별 리포트, AI 자동 변환 등)를 완벽하게 사용할 수 있습니다."**

---

## 1. 별도 설치 없이 바로 구동되는 이유 (Zero-Dependency)

1. **외부 패키지(pip install) 의존성 0%**:
   - `FastAPI`, `Flask`, `Django`, `npm`, `node_modules` 등 복잡한 프레임워크를 전혀 쓰지 않고, 파이썬 표준 내장 모듈(`http.server`, `socketserver`, `sqlite3`, `urllib`, `json`)만으로 제작되었습니다.
   - 따라서 서버에 **Python 3.8 이상**만 깔려 있으면 `pip install` 과정조차 필요 없습니다.
2. **독립형 로컬 데이터베이스 (SQLite3)**:
   - 별도의 MySQL, PostgreSQL, Docker 컨테이너를 올릴 필요 없이 `data/sentinel.db` 단일 파일로 동작합니다.
   - `hist/*.md` 마크다운 원본 파일이 서버 로컬에 함께 보존되므로 백업 및 이전도 폴더 복사 한 번으로 끝납니다.
3. **모든 네트워크 인터페이스 바인딩 (`0.0.0.0`)**:
   - 서버 내부 소켓이 `""`(INADDR_ANY)로 바인딩되어 있어, 로컬(`localhost`)뿐만 아니라 외부 공인 IP, 사설 IP, 도메인 연결을 모두 자동으로 수신합니다.

---

## 2. 서버 배포 4단계 초간단 실전 절차

### [1단계] 프로젝트 파일 서버에 복사
AWS EC2, Lightsail, 오라클 클라우드, 카페24, Vultr 등의 리눅스/윈도우 서버에 폴더를 업로드합니다.
```bash
# 로컬 PC에서 서버로 SCP 전송 예시 (또는 Git clone)
scp -r ock-anaphylactic-shock user@<서버_공인_IP>:/home/user/
```

### [2단계] `.env` 환경변수 확인
서버의 프로젝트 루트 폴더에 `.env` 파일이 있는지 확인하고, 필요 시 Gemini API 키를 입력합니다.
```ini
# .env
GEMINI_API_KEY=AIzaSy...실제_발급받은_키...
PORT=3003
```

### [3단계] 서버 클라우드 방화벽(Security Group) 포트 3003 개방 ⭐️ (필수)
외부에서 접속이 안 되는 경우의 99%는 이 단계 때문입니다.
1. **클라우드 콘솔 (AWS, 오라클, NCP 등)**:
   - `보안 그룹 (Security Group)` → `인바운드 규칙 (Inbound Rules)` 이동
   - 규칙 추가:
     - **유형:** 사용자 지정 TCP
     - **포트 범위:** `3003`
     - **소스:** `0.0.0.0/0` (전체 허용) 또는 `특정 IP` (보안상 권장)
2. **리눅스 OS 방화벽 (Ubuntu UFW 기준)**:
   ```bash
   sudo ufw allow 3003/tcp
   sudo ufw reload
   ```

### [4단계] 서버 실행
```bash
# 1) 일반 실행 (테스트용)
python3 run_dashboard.py 3003

# 2) 백그라운드 무중단 실행 (SSH 창을 닫아도 계속 실행되도록)
nohup python3 run_dashboard.py 3003 > sentinel.log 2>&1 &
```

이제 스마트폰이나 여자친구분 폰 브라우저에서 `http://<서버_공인_IP>:3003` 을 입력하면 즉시 접속됩니다.

---

## 3. 백그라운드 데몬 등록 (systemd 서비스 권장)

서버가 재부팅되어도 자동으로 프로그램이 켜지도록 리눅스 `systemd` 서비스로 등록하는 방법입니다.

### 서비스 파일 생성: `/etc/systemd/system/sentinel.service`
```ini
[Unit]
Description=Anaphylaxis Sentinel Medical Dashboard
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/ock-anaphylactic-shock
ExecStart=/usr/bin/python3 /home/ubuntu/ock-anaphylactic-shock/run_dashboard.py 3003
Restart=always
RestartSec=5
EnvironmentFile=/home/ubuntu/ock-anaphylactic-shock/.env

[Install]
WantedBy=multi-user.target
```

### 서비스 활성화 및 시작
```bash
sudo systemctl daemon-reload
sudo systemctl enable sentinel
sudo systemctl start sentinel

# 상태 확인
sudo systemctl status sentinel
```

---

## 4. 실사용을 위한 의료 데이터 보안 권고 (중요)

본 프로그램은 여자친구분의 **중증 알레르기/천식 기록, 상비약, 발작 이력** 등 민감한 개인 의료 정보가 담겨 있습니다.  
공인 IP에 `HTTP(평문)`로 그대로 열어둘 경우, 누구나 URL만 알면 접근할 수 있고 공용 와이파이 등에서 패킷 감청 위험이 있습니다.

### 권장 방안 A: 접근 IP 제한 (가장 간편하고 강력)
- 클라우드 방화벽(보안그룹) 인바운드 규칙에서 `0.0.0.0/0`(전체) 대신:
  - 본인 집 IP, 여자친구분 집 IP 등 **허용된 IP만 등록**하여 외부 침입을 원천 차단합니다.

### 권장 방안 B: Nginx 리버스 프록시 + 무료 SSL (HTTPS) + 비밀번호 잠금
도메인을 연결하여 안전한 `https://` 환경과 기본 암호를 거는 표준 설정입니다.

1. **Nginx 및 Certbot 설치**:
   ```bash
   sudo apt update
   sudo apt install nginx certbot python3-certbot-nginx apache2-utils -y
   ```
2. **웹 접속 비밀번호 생성 (Basic Auth)**:
   ```bash
   # ID: sentinel, 비밀번호는 입력한 값으로 암호화 저장됨
   sudo htpasswd -c /etc/nginx/.htpasswd sentinel
   ```
3. **Nginx 설정 (`/etc/nginx/sites-available/sentinel`)**:
   ```nginx
   server {
       server_name sentinel.yourdomain.com; # 보유한 도메인

       location / {
           auth_basic "Sentinel Medical Dashboard - Authorized Access Only";
           auth_basic_user_file /etc/nginx/.htpasswd;

           proxy_pass http://127.0.0.1:3003;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
       }
   }
   ```
4. **HTTPS SSL 인증서 자동 발급**:
   ```bash
   sudo certbot --nginx -d sentinel.yourdomain.com
   ```
이렇게 구성하면 `https://sentinel.yourdomain.com`으로 스마트폰에서 안심하고 홈 화면 바로가기(PWA처럼)를 추가하여 사용할 수 있습니다.
