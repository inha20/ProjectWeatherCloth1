#!/usr/bin/env bash
# 기상청·에어코리아 인증키를 배포된 옷차림 앱에 등록한다. Azure Cloud Shell(Bash)에서 실행한다.
# 키는 화면에 보이지 않게 입력받고, 두 API를 한 번씩 불러 본 뒤 통과한 키만 Azure의 비밀 값으로 저장한다.
# 키는 공공데이터포털(data.go.kr)에서 아래 두 API의 '활용신청'을 마친 '일반 인증키'다(Encoding·Decoding 모두 가능).
#   기상청_단기예보 조회서비스 / 한국환경공단_에어코리아_대기오염정보
set -euo pipefail
export AZURE_CORE_ONLY_SHOW_ERRORS=true

RG=devops-rg
APP=weather-backend

# 앱이 없으면 키를 묻기 전에 멈춘다
az containerapp show -g $RG -n $APP -o none

read -r -s -p "기상청 인증키를 붙여 넣고 Enter: " KMA_KEY; echo
read -r -s -p "에어코리아 인증키 (기상청과 같으면 그냥 Enter): " AIR_KEY; echo
# 붙여 넣을 때 섞여 들어온 공백과 줄바꿈은 뺀다
KMA_KEY=$(printf '%s' "$KMA_KEY" | tr -d '[:space:]')
AIR_KEY=$(printf '%s' "$AIR_KEY" | tr -d '[:space:]')
AIR_KEY=${AIR_KEY:-$KMA_KEY}
if [ -z "$KMA_KEY" ]; then
  echo "키가 입력되지 않았습니다." >&2
  exit 1
fi

echo "== 키 확인 중"
# 통과한 API의 이름만 표준출력으로 받는다. 키가 들어간 주소는 어디에도 출력하지 않는다
passed=$(KMA_KEY="$KMA_KEY" AIR_KEY="$AIR_KEY" python3 -I - <<'PY'
import json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

# 실황은 매시 10분이 지나야 나오므로 한 시간 전 것을 물어본다
past = datetime.now(timezone(timedelta(hours=9))) - timedelta(hours=1)
APIS = [
    ("kma", "기상청", "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst",
     {"dataType": "JSON", "numOfRows": 10, "pageNo": 1, "base_date": past.strftime("%Y%m%d"),
      "base_time": past.strftime("%H00"), "nx": 60, "ny": 127}),
    ("air", "에어코리아", "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getCtprvnRltmMesureDnsty",
     {"returnType": "json", "numOfRows": 1, "pageNo": 1, "sidoName": "서울", "ver": "1.0"}),
]
for code, name, url, params in APIS:
    key = urllib.parse.unquote(os.environ[code.upper() + "_KEY"])
    query = urllib.parse.urlencode({"serviceKey": key, **params})
    status = 200
    try:
        with urllib.request.urlopen(f"{url}?{query}", timeout=20) as res:
            text = res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        print(f"   {name}: 연결하지 못했습니다 ({type(e).__name__})", file=sys.stderr)
        continue
    try:
        header = json.loads(text)["response"]["header"]
        ok, reason = header["resultCode"] == "00", header.get("resultMsg", "")
    except (ValueError, KeyError, TypeError):
        found = re.search(r"<returnAuthMsg>([^<]*)<", text) or re.search(r"<errMsg>([^<]*)<", text)
        ok, reason = False, found.group(1) if found else f"HTTP {status}"
    print(f"   {name}: {'정상' if ok else '실패 - ' + reason}", file=sys.stderr)
    if ok:
        print(code)
PY
)

secrets=()
settings=()
marks=()
for code in $passed; do
  case $code in
    kma) secrets+=("kma-key=$KMA_KEY"); settings+=("WEATHER_API_KEY=secretref:kma-key"); marks+=("'자료: 기상청'") ;;
    air) secrets+=("airkorea-key=$AIR_KEY"); settings+=("DUST_API_KEY=secretref:airkorea-key"); marks+=("'자료: 에어코리아'") ;;
  esac
done
if [ ${#secrets[@]} -eq 0 ]; then
  echo "아무것도 저장하지 않았습니다. 공공데이터포털에서 두 API의 활용신청이 승인됐는지 확인해 주세요." >&2
  echo "승인 직후에는 키가 반영되기까지 시간이 걸릴 수 있습니다." >&2
  exit 1
fi

echo "== Azure에 저장"
az containerapp secret set -g $RG -n $APP --secrets "${secrets[@]}" -o none
# 새 리비전을 만들어야 바뀐 비밀 값을 읽는다
az containerapp update -g $RG -n $APP --set-env-vars "${settings[@]}" --revision-suffix "k$(date +%s)" -o none
echo "저장했습니다. 옷차림 앱에서 '실시간 추천 받기'를 눌러 ${marks[*]} 표시가 보이는지 확인하세요."
if [ ${#marks[@]} -lt 2 ]; then
  echo "실패한 쪽은 활용신청을 확인한 뒤 이 스크립트를 다시 실행하면 됩니다."
fi
