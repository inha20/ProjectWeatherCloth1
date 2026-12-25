#!/usr/bin/env bash
# 세 앱을 Azure Container Apps에 배포한다. Azure Cloud Shell(Bash)에서 실행.
# 접속이 없으면 컨테이너가 0개로 줄어든다. 다시 실행하면 같은 자원을 갱신한다.
# DB 비밀번호와 JWT 키는 실행할 때 새로 만들며 화면에 출력하지 않는다.
# 선택: FIREBASE_PROJECT_WEATHER, FIREBASE_KEY_WEATHER, FIREBASE_PROJECT_EBS, FIREBASE_KEY_EBS
# 선택: PG_LOCS="malaysiawest ..." 로 DB를 만들어 볼 지역 순서를 바꿀 수 있다.
set -euo pipefail
export AZURE_CORE_ONLY_SHOW_ERRORS=true  # az의 안내용 WARNING은 숨기고 오류만 보여준다

RG=devops-rg
LOC=koreacentral
ENV_NAME=devops-env
TAG=${TAG:-latest}
OWNER=inha20
SUB=$(az account show --query id -o tsv)
PG_PREFIX=devops-pg-$(printf '%s' "$SUB" | sha256sum | cut -c1-8)

echo "== 1/6 이미지 공개 여부 확인"
for img in weathercloth ebsmathvideo expressionreport; do
  token=$(curl -fsS "https://ghcr.io/token?scope=repository:$OWNER/$img:pull" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p' || true)
  if ! curl -fsS -o /dev/null -H "Authorization: Bearer $token" \
      -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json" \
      "https://ghcr.io/v2/$OWNER/$img/manifests/$TAG"; then
    echo "ghcr.io/$OWNER/$img:$TAG 를 받을 수 없습니다. GitHub의 Packages에서 $img 를 Public으로 바꿔 주세요." >&2
    exit 1
  fi
done

echo "== 2/6 리소스 공급자와 확장 준비"
az extension add --name containerapp --upgrade --only-show-errors
for p in Microsoft.App Microsoft.DBforPostgreSQL; do
  echo "   $p 등록 중 (몇 분 동안 멈춘 것처럼 보일 수 있음)"
  az provider register -n "$p" --wait
done
az group create -n $RG -l $LOC -o none

echo "== 3/6 PostgreSQL (B1ms, 32GB, 몇 분 걸림)"
PGPASS="Pg1$(openssl rand -hex 16)"
pg_state() { az postgres flexible-server show -g $RG -n "$PG" --query state -o tsv 2>/dev/null; }
# 삭제 중이 아닌 서버가 이미 있으면 그대로 쓴다
PG=$(az postgres flexible-server list -g $RG --query "[?state!='Dropping'].name | [0]" -o tsv)
if [ -n "$PG" ]; then
  # 앞선 실행이 중간에 끊겼으면 서버가 아직 만들어지는 중일 수 있다
  state=$(pg_state) || state=unknown
  if [ "$state" = Stopped ]; then az postgres flexible-server start -g $RG -n "$PG" -o none; fi
  for _ in $(seq 80); do
    state=$(pg_state) || state=unknown
    [ "$state" = Ready ] && break
    echo "   서버 상태: $state (Ready가 될 때까지 기다림)"
    sleep 15
  done
  az postgres flexible-server update -g $RG -n "$PG" --admin-password "$PGPASS" -o none
else
  # 구독과 지역에 따라 B1ms를 만들 수 없는 곳이 있어, 차례로 시도한다
  for loc in ${PG_LOCS:-koreacentral malaysiawest indonesiacentral indiasouthcentral uaenorth}; do
    PG=$PG_PREFIX-$loc
    echo "   $loc 에 생성 시도"
    if err=$(az postgres flexible-server create -g $RG -n "$PG" -l "$loc" --version 16 \
      --tier Burstable --sku-name Standard_B1ms --storage-size 32 --storage-auto-grow Disabled \
      --admin-user appadmin --admin-password "$PGPASS" --public-access 0.0.0.0 --yes -o none 2>&1); then
      break
    fi
    PG=
    # 지역 제한이 아닌 오류면 다른 지역을 시도하지 않고 멈춘다
    if ! grep -qE 'SkuNotAvailable|LocationIsOfferRestricted|not supported in this region|restricted' <<<"$err"; then
      printf '%s\n' "$err" >&2
      exit 1
    fi
    echo "   $loc 에서는 만들 수 없음"
  done
  if [ -z "$PG" ]; then
    echo "시도한 모든 지역에서 DB를 만들 수 없습니다: $err" >&2
    exit 1
  fi
fi
echo "   DB 서버: $PG"
# 생성 도중 끊기면 방화벽 규칙이 빠질 수 있어 항상 만든다. 0.0.0.0은 Azure 안에서 오는 연결만 허용한다.
az postgres flexible-server firewall-rule create -g $RG --server-name "$PG" --name allow-azure \
  --start-ip-address 0.0.0.0 --end-ip-address 0.0.0.0 -o none
for db in weather ebsmath; do
  az postgres flexible-server db create -g $RG --server-name "$PG" --name "$db" -o none
done
url() { echo "postgresql+psycopg2://appadmin:$PGPASS@$PG.postgres.database.azure.com:5432/$1?sslmode=require"; }

echo "== 4/6 Container Apps 환경"
env_get() { az containerapp env show -g $RG -n $ENV_NAME --query "properties.$1" -o tsv; }
# 모드를 지정하지 않으면 Express 환경이 만들어질 수 있는데, Express는 앱끼리의 http 연결을 지원하지 않는다
if az containerapp env show -g $RG -n $ENV_NAME -o none 2>/dev/null; then
  if [ "$(env_get environmentMode)" = Express ]; then
    echo "   Express 환경을 일반 환경으로 전환"
    az containerapp env update -g $RG -n $ENV_NAME --environment-mode WorkloadProfiles -o none
  fi
else
  az containerapp env create -g $RG -n $ENV_NAME -l $LOC --environment-mode WorkloadProfiles --logs-destination none -o none
fi
ready=
for _ in $(seq 80); do
  if [ "$(env_get provisioningState)" = Succeeded ] && [ "$(env_get environmentMode)" = WorkloadProfiles ]; then
    ready=1
    break
  fi
  echo "   환경이 준비될 때까지 기다림"
  sleep 15
done
if [ -z "$ready" ]; then
  echo "Container Apps 환경이 준비되지 않았습니다. 잠시 뒤 다시 실행해 주세요." >&2
  exit 1
fi

# 환경 전환 직후처럼 앞선 작업이 남아 있으면 앱을 수정할 수 없다. 그 오류일 때만 다시 시도한다
retry_busy() {
  local err
  for _ in $(seq 40); do
    err=$("$@" 2>&1) && return 0
    grep -q OperationInProgress <<<"$err" || break
    echo "   앞선 작업이 끝나길 기다림"
    sleep 15
  done
  printf '%s\n' "$err" >&2
  return 1
}

# app 이름 이미지 ingress 포트 cpu 메모리 [추가 인자...]
app() {
  local name=$1 image=ghcr.io/$OWNER/$2:$TAG ingress=$3 port=$4 cpu=$5 mem=$6
  shift 6
  echo "   $name"
  retry_busy az containerapp create -g $RG -n "$name" --environment $ENV_NAME --image "$image" \
    --ingress "$ingress" --target-port "$port" --cpu "$cpu" --memory "$mem" \
    --min-replicas 0 --max-replicas 1 --revision-suffix "r$(date +%s)" "$@" -o none
}

# FIREBASE_* 변수 없이 다시 실행해도 지금 앱의 설정을 유지한다. 빈 값으로 덮으면 로그인이 꺼진다
app_env() { az containerapp show -g $RG -n "$1" --query "properties.template.containers[0].env[?name=='$2'].value | [0]" -o tsv 2>/dev/null || true; }
FIREBASE_PROJECT_WEATHER=${FIREBASE_PROJECT_WEATHER:-$(app_env weather-backend FIREBASE_PROJECT_ID)}
FIREBASE_KEY_WEATHER=${FIREBASE_KEY_WEATHER:-$(app_env weather-web FIREBASE_WEB_API_KEY)}
FIREBASE_PROJECT_EBS=${FIREBASE_PROJECT_EBS:-$(app_env ebs-web FIREBASE_PROJECT_ID)}
FIREBASE_KEY_EBS=${FIREBASE_KEY_EBS:-$(app_env ebs-web FIREBASE_WEB_API_KEY)}

echo "== 5/6 앱 배포"
# 옷차림: 백엔드는 내부 전용
# deploy/set-data-keys.sh 로 넣은 날씨 키는 다시 배포해도 남긴다. 값은 화면에 출력하지 않는다
secret_value() { az containerapp secret show -g $RG -n "$1" --secret-name "$2" --query value -o tsv 2>/dev/null || true; }
weather_secrets=("dburl=$(url weather)")
weather_env=(DATABASE_URL=secretref:dburl DB_QUOTA_GB=32 "FIREBASE_PROJECT_ID=${FIREBASE_PROJECT_WEATHER:-}")
kma=$(secret_value weather-backend kma-key)
air=$(secret_value weather-backend airkorea-key)
if [ -n "$kma" ]; then weather_secrets+=("kma-key=$kma"); weather_env+=(WEATHER_API_KEY=secretref:kma-key); fi
if [ -n "$air" ]; then weather_secrets+=("airkorea-key=$air"); weather_env+=(DUST_API_KEY=secretref:airkorea-key); fi
app weather-backend weathercloth internal 8000 0.25 0.5Gi \
  --secrets "${weather_secrets[@]}" --env-vars "${weather_env[@]}"
retry_busy az containerapp ingress enable -g $RG -n weather-backend --type internal --target-port 8000 --allow-insecure -o none
app weather-web weathercloth external 8501 0.5 1Gi \
  --command streamlit --args run frontend/app.py \
  --env-vars API_BASE_URL=http://weather-backend STREAMLIT_SERVER_PORT=8501 \
  STREAMLIT_SERVER_ADDRESS=0.0.0.0 STREAMLIT_SERVER_HEADLESS=true "FIREBASE_WEB_API_KEY=${FIREBASE_KEY_WEATHER:-}"
# 수학 영상
app ebs-web ebsmathvideo external 8000 0.5 1Gi \
  --secrets "dburl=$(url ebsmath)" "jwt=$(openssl rand -hex 32)" \
  --env-vars DATABASE_URL=secretref:dburl JWT_SECRET_KEY=secretref:jwt DEBUG=false DB_QUOTA_GB=32 \
  "FIREBASE_PROJECT_ID=${FIREBASE_PROJECT_EBS:-}" "FIREBASE_WEB_API_KEY=${FIREBASE_KEY_EBS:-}"
# 표현 분석
app expression-web expressionreport external 8501 0.5 1Gi

echo "== 6/6 주소"
for name in weather-web ebs-web expression-web; do
  echo "https://$(az containerapp show -g $RG -n $name --query properties.configuration.ingress.fqdn -o tsv)"
done
