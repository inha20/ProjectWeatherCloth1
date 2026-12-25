# 🧥 미세미세 (Smart Clothing Recommender) v2.0

> 날씨, 미세먼지, 개인 건강 상태를 종합 분석하여 최적의 옷차림을 제안하는 **전문가급 AI 의류 추천 시스템**입니다.

![App Preview](https://via.placeholder.com/1200x600/0d1117/e6edf3?text=Weather+Cloth+v2.0+Dashboard+Preview)

## 🔗 바로 써보기

**https://inha20.github.io/ProjectWeatherCloth1/**

이메일로 계정을 만들고 로그인하면 사용할 수 있습니다. 접속이 없으면 서버가 꺼지므로, 위 주소는 대기 화면에서 서버를 깨운 뒤(보통 30초) 앱으로 넘겨 줍니다. 학생 크레딧으로 운영해서 예고 없이 중단될 수 있습니다.

## 🌦️ 실제 날씨·미세먼지 연결

인증키를 넣으면 기상청의 실황·단기예보와 에어코리아의 시도별 측정값을 보여 줍니다. 키가 없거나 호출이 실패하면 임의의 숫자를 만들고, 화면에 **시연값**이라고 표시합니다.

1. [공공데이터포털](https://www.data.go.kr)에서 두 API의 '활용신청'을 합니다.
   - [기상청_단기예보 조회서비스](https://www.data.go.kr/data/15084084/openapi.do)
   - [한국환경공단_에어코리아_대기오염정보](https://www.data.go.kr/data/15073861/openapi.do)
2. Azure에 배포한 앱에는 Azure Cloud Shell(Bash)에서 아래를 실행해 키를 등록합니다. 입력한 키는 화면에 보이지 않고 저장소에 남지 않습니다.
   ```bash
   curl -fsSL https://raw.githubusercontent.com/inha20/ProjectWeatherCloth1/main/deploy/set-data-keys.sh -o set-keys.sh && bash set-keys.sh
   ```
3. 내 컴퓨터에서 실행할 때는 `.env` 파일에 `WEATHER_API_KEY`, `DUST_API_KEY`를 적습니다. `.env`는 커밋하지 않습니다.

## 🌟 주요 특징 (Core Features)

- **전문적인 Client-Server 아키텍처**: FastAPI 백엔드와 Streamlit 프론트엔드를 분리하여 실제 서비스 환경을 구현했습니다.
- **점수 기반 추천 엔진 (Score-based Engine)**: 단순 `if-else`를 넘어, 의류별 보온 지수(CLO)와 기상 변수(온도, 습도, 풍속 등)를 조합한 정밀 알고리즘을 사용합니다.
- **개인화 보정 시스템**: 사용자의 추위/더위 민감도 및 과거 피드백을 학습하여 추천 결과를 개인화합니다.
- **실무급 데이터 관리**: SQLAlchemy ORM을 사용하여 PostgreSQL/SQLite를 모두 지원하는 견고한 데이터 레이어를 구축했습니다.

## 🏗️ 시스템 아키텍처 (Architecture)

```mermaid
graph TD
    A[Streamlit Frontend] -->|REST API| B[FastAPI Backend]
    B --> C[Weather Service]
    B --> D[Recommendation Service]
    B --> E[User Service]
    C -->|Fetch| F[Public Data API]
    E -->|ORM| G[Database (SQLAlchemy)]
    D -->|Logic| H[Score-based Algorithm]
```

## 🚀 시작하기 (Getting Started)

### 방법 1: 원클릭 설치 및 실행 (Windows)
1. `install.bat` 실행 (가상환경 및 패키지 설치)
2. `run.bat` 실행 (Backend & Frontend 자동 시작)

### 방법 2: 수동 실행
1. `pip install -r requirements.txt`
2. `uvicorn backend.app:app --port 8000` (백엔드 실행)
3. `streamlit run frontend/app.py` (프론트엔드 실행)

## 📂 파일 구조 (Directory Structure)

- `backend/`: FastAPI 기반의 서버 사이드 로직
  - `services/`: 날씨 수집 및 추천 엔진 핵심 알고리즘
- `frontend/`: Streamlit 기반의 인터랙티브 웹 대시보드
- `install.bat` / `run.bat`: 자동화 스크립트
- `MANUAL.md`: 상세 기능 가이드
- `INTERVIEW.md`: 기술 면접 대비 질문 및 답변

---
Designed with professional standards for portfolio excellence.

## 컨테이너·쿠버네티스 배포

### Docker Compose
```bash
export POSTGRES_PASSWORD=<영문·숫자 비밀번호>
docker compose up -d --build
```
접속: http://localhost:8501

### Kubernetes (minikube) + Argo CD
> **이미지 공개 설정:** ghcr.io에 처음 게시한 패키지는 기본이 비공개라서 그대로 두면 Pod가 `ImagePullBackOff`가 됩니다.
> GitHub 프로필 → Packages → `weathercloth` → Package settings → Change visibility → **Public** 으로 바꾼 뒤 배포하세요.

```bash
kubectl create namespace weathercloth
kubectl create secret generic weathercloth-secret -n weathercloth --from-literal=POSTGRES_PASSWORD=<영문·숫자 비밀번호>
kubectl apply -f argocd-application.yaml   # Argo CD 설치 후
```
Argo CD 없이 올리려면 `kubectl apply -n weathercloth -f k8s/`.

새 버전 배포: PR 머지 → Actions가 `ghcr.io/inha20/weathercloth:<커밋 해시>` 게시 → `k8s/`의 이미지 태그를 바꾸는 PR 머지 → Argo CD 반영.

### Azure Container Apps
위의 앱은 이 방법으로 배포했습니다. [Azure Cloud Shell](https://shell.azure.com)(Bash)에서 실행합니다.

```bash
export FIREBASE_PROJECT_WEATHER=<프로젝트 ID> FIREBASE_KEY_WEATHER=<웹 API 키>
export FIREBASE_PROJECT_EBS=<프로젝트 ID> FIREBASE_KEY_EBS=<웹 API 키>
curl -fsSL https://raw.githubusercontent.com/inha20/ProjectWeatherCloth1/main/deploy/azure-containerapps.sh -o deploy.sh
bash deploy.sh
```
- [ProjectEbsMathVideo](https://github.com/inha20/ProjectEbsMathVideo), [ProjectExpressionReport](https://github.com/inha20/ProjectExpressionReport)까지 세 앱을 함께 배포합니다.
- 다시 실행하면 같은 자원을 갱신합니다. `FIREBASE_*`를 생략하면 기존 설정을 유지합니다.
- 앱은 접속이 없으면 0개로 줄어들고, PostgreSQL(B1ms)은 계속 켜져 있습니다.
- 그만 쓸 때는 `az group delete -n devops-rg`로 지웁니다. **DB 데이터까지 모두 삭제됩니다.**

## 오라클 DB · Firebase 로그인 (선택)

설정하지 않으면 위의 방식 그대로 동작합니다. **아래 값은 저장소에 커밋하지 마세요.**

### 오라클 Autonomous Database
콘솔에서 DB를 만들고 앱 전용 사용자를 만든 뒤(`ADMIN` 계정은 쓰지 않기), TLS 접속 문자열을 사용합니다.

```bash
kubectl create secret generic oracle-secret -n weathercloth \
  --from-literal=ORACLE_DSN='<TLS 접속 문자열>' \
  --from-literal=ORACLE_USER='<사용자>' \
  --from-literal=ORACLE_PASSWORD='<비밀번호>'
```
지갑(mTLS)을 쓰려면 지갑 폴더를 마운트하고 `ORACLE_WALLET_DIR`, `ORACLE_WALLET_PASSWORD`를 추가합니다.

### 용량 차단
앱 사용자의 테이블·인덱스 사용량이 `DB_QUOTA_GB`(기본 20)의 `DB_BLOCK_PERCENT`(기본 90)% 이상이면 503으로 접속을 막습니다.
- 60초마다 확인하며, 상태 확인 주소는 막지 않습니다.
- PostgreSQL에서도 동작하며, 이때는 데이터베이스 전체 크기를 셉니다.
- 오라클에서는 DB 전체가 아니라 이 사용자의 사용량입니다. 두 앱이 DB 하나를 나눠 쓰면 한도를 나눠 설정하세요.
- 요금을 막는 기능은 아닙니다.

### Firebase 로그인
Firebase 콘솔에서 Authentication의 **이메일/비밀번호**를 켠 뒤 설정합니다.

```bash
kubectl create configmap firebase-config -n weathercloth \
  --from-literal=FIREBASE_PROJECT_ID='<프로젝트 ID>' \
  --from-literal=FIREBASE_WEB_API_KEY='<웹 API 키>'
```
외부에 공개할 때는 HTTPS를 먼저 적용하세요.

설정을 바꾼 뒤에는 `kubectl rollout restart deploy -n weathercloth`를 실행합니다.
