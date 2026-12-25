"""
기상청 단기예보와 에어코리아 실시간 측정값을 가져온다 (공공데이터포털 data.go.kr).
키가 없거나 호출에 실패하면 시연값(임의의 숫자)을 주고, 출처를 '시연값'으로 적는다.

- 기상청: 현재 기온·습도·바람은 초단기실황, 강수확률·하늘 상태는 단기예보
- 에어코리아: 시도 안 측정소들의 평균
인증키가 로그에 남지 않도록, 요청 주소가 담긴 오류 문구는 기록하지 않는다.
"""

import logging
import math
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import unquote

import requests

from ..config import settings

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))  # 서버 시계는 UTC라 한국 시각을 따로 계산한다
KMA_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0"
AIR_URL = "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getCtprvnRltmMesureDnsty"
SIMULATED = "시연값"

# 기상청 격자 좌표 (각 시청 위치)
GRID = {
    "서울": (60, 127), "부산": (98, 76), "인천": (55, 124), "대구": (89, 91),
    "대전": (67, 100), "광주": (58, 74), "울산": (102, 84), "제주": (53, 38),
}
SKY = {"1": "맑음", "3": "구름 많음", "4": "흐림"}
PRECIPITATION = {"1": "비", "2": "비/눈", "3": "눈", "4": "소나기",
                 "5": "빗방울", "6": "빗방울/눈날림", "7": "눈날림"}
DUST_NAMES = ["좋음", "보통", "나쁨", "매우나쁨"]

# 같은 지역을 잠깐 사이에 다시 물으면 저장해 둔 값을 쓴다 (하루 호출 한도가 있다)
WEATHER_TTL = 10 * 60
DUST_TTL = 30 * 60
_cache: Dict[str, tuple] = {}


class ApiError(Exception):
    """API가 값을 주지 않았다. 문구에는 인증키가 들어가지 않는다."""


def clear_cache() -> None:
    _cache.clear()


def _cached(key: str, ttl: int, fetch: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    saved = _cache.get(key)
    if saved and time.monotonic() - saved[0] < ttl:
        return dict(saved[1])
    value = fetch()
    _cache[key] = (time.monotonic(), value)
    return dict(value)


def _real_key(value: str) -> str:
    """설정된 인증키. 없으면 ''. 'Encoding' 키를 넣어도 되도록 %XX를 풀어 준다."""
    key = (value or "").strip()
    if key in ("", "SIMULATION_MODE"):
        return ""
    return unquote(key) if "%" in key else key


def _request(url: str, params: Dict[str, Any]) -> Any:
    """data.go.kr을 호출해 items를 돌려준다."""
    try:
        res = requests.get(url, params=params, timeout=7)
    except requests.RequestException as error:
        raise ApiError(type(error).__name__) from None
    try:
        body = res.json()["response"]
        header = body["header"]
    except (ValueError, KeyError, TypeError):
        # 인증키 오류 같은 것은 JSON이 아니라 XML로 온다
        reason = re.search(r"<returnAuthMsg>([^<]{1,80})<", res.text) or re.search(r"<errMsg>([^<]{1,80})<", res.text)
        raise ApiError(reason.group(1) if reason else f"HTTP {res.status_code}") from None
    if header.get("resultCode") != "00":
        raise ApiError(str(header.get("resultMsg", "오류"))[:80])
    try:
        return body["body"]["items"]
    except (KeyError, TypeError):
        raise ApiError("내용 없음") from None


def _first_available(operation: str, key: str, region: str, rows: int, times: List[datetime]):
    """최신 발표 시각부터 물어본다. 아직 올라오지 않았으면 그 앞 발표를 쓴다."""
    nx, ny = GRID[region]
    failure = ApiError("내용 없음")
    for base in times:
        try:
            items = _request(f"{KMA_URL}/{operation}", {
                "serviceKey": key, "pageNo": 1, "numOfRows": rows, "dataType": "JSON",
                "base_date": base.strftime("%Y%m%d"), "base_time": base.strftime("%H00"),
                "nx": nx, "ny": ny,
            })
            return base, items["item"]
        except (ApiError, KeyError, TypeError) as error:
            failure = error if isinstance(error, ApiError) else ApiError("내용 없음")
            if "NO_DATA" not in str(failure) and "NODATA" not in str(failure):
                break
    raise failure


def _observation_times(now: datetime) -> List[datetime]:
    """초단기실황은 매시 정각 발표이고, 10분쯤 뒤에 올라온다."""
    latest = (now - timedelta(minutes=10)).replace(minute=0, second=0, microsecond=0)
    return [latest, latest - timedelta(hours=1)]


def _forecast_times(now: datetime) -> List[datetime]:
    """단기예보는 02, 05, 08 … 23시에 발표한다."""
    past = now - timedelta(minutes=15)
    midnight = past.replace(hour=0, minute=0, second=0, microsecond=0)
    latest = midnight + timedelta(hours=past.hour - (past.hour - 2) % 3)
    return [latest, latest - timedelta(hours=3)]


def feels_like(temp: float, humidity: float, wind: float, month: int) -> float:
    """기상청 체감온도 식. 여름(5~9월)은 습도, 겨울은 바람을 반영한다."""
    if 5 <= month <= 9:
        wet = (temp * math.atan(0.151977 * math.sqrt(humidity + 8.313659))
               + math.atan(temp + humidity) - math.atan(humidity - 1.67633)
               + 0.00391838 * humidity ** 1.5 * math.atan(0.023101 * humidity) - 4.686035)
        value = -0.2442 + 0.55399 * wet + 0.45535 * temp - 0.0022 * wet ** 2 + 0.00278 * wet * temp + 3.0
    elif temp <= 10 and wind >= 1.3:
        speed = (wind * 3.6) ** 0.16  # km/h
        value = 13.12 + 0.6215 * temp - 11.37 * speed + 0.3965 * speed * temp
    else:
        value = temp
    return round(value, 1)


def _fetch_weather(key: str, region: str) -> Dict[str, Any]:
    now = datetime.now(KST)
    base, observed = _first_available("getUltraSrtNcst", key, region, 20, _observation_times(now))
    _, forecast = _first_available("getVilageFcst", key, region, 120, _forecast_times(now))
    try:
        values = {item["category"]: item["obsrValue"] for item in observed}
        temp, humidity, wind = float(values["T1H"]), float(values["REH"]), float(values["WSD"])
        if not -90 < temp < 90 or not 0 <= humidity <= 100 or not 0 <= wind < 900:
            raise ApiError("관측값 없음")  # 빠진 값은 -999 같은 숫자로 온다

        # 지금 시각(정각) 이후의 첫 예보
        hours: Dict[str, Dict[str, str]] = {}
        for item in forecast:
            hours.setdefault(item["fcstDate"] + item["fcstTime"], {})[item["category"]] = item["fcstValue"]
        current = now.strftime("%Y%m%d%H00")
        upcoming = [stamp for stamp in sorted(hours) if stamp >= current]
        ahead = hours[upcoming[0] if upcoming else max(hours)]
        rain_prob = int(float(ahead["POP"]))
    except (KeyError, TypeError, ValueError):
        raise ApiError("예상과 다른 응답") from None

    falling = str(values.get("PTY", "0"))
    raining = falling in PRECIPITATION
    return {
        "temperature": round(temp, 1),
        "feels_like": feels_like(temp, humidity, wind, now.month),
        "humidity": int(humidity),
        "rain_prob": rain_prob,
        "wind_speed": round(wind, 1),
        "description": PRECIPITATION[falling] if raining else SKY.get(str(ahead.get("SKY")), "맑음"),
        "raining": raining,
        "source": "기상청",
        "observed_at": f"{base.month}월 {base.day}일 {base.hour}시",
    }


def _average(items: List[Dict[str, Any]], field: str) -> Optional[int]:
    numbers = []
    for item in items:
        try:
            numbers.append(float(item.get(field)))
        except (TypeError, ValueError):
            pass  # 점검 중인 측정소는 '-'
    return round(sum(numbers) / len(numbers)) if numbers else None


def dust_status(pm10: Optional[int], pm25: Optional[int]) -> str:
    """환경부 기준으로 둘 중 나쁜 쪽."""
    grades = [
        sum(value > limit for limit in limits)
        for value, limits in ((pm10, (30, 80, 150)), (pm25, (15, 35, 75)))
        if value is not None
    ]
    return DUST_NAMES[max(grades)]


def _fetch_dust(key: str, region: str) -> Dict[str, Any]:
    items = _request(AIR_URL, {
        "serviceKey": key, "returnType": "json", "numOfRows": 200, "pageNo": 1,
        "sidoName": region, "ver": "1.0",
    })
    if not isinstance(items, list) or not items:
        raise ApiError("내용 없음")
    pm10, pm25 = _average(items, "pm10Value"), _average(items, "pm25Value")
    if pm10 is None and pm25 is None:
        raise ApiError("측정값 없음")
    return {
        "pm10": pm10,
        "pm25": pm25,
        "status": dust_status(pm10, pm25),
        "source": "에어코리아",
        "observed_at": str(items[0].get("dataTime") or ""),
    }


def _sample_weather() -> Dict[str, Any]:
    temp = random.uniform(-5, 30)
    humidity = random.randint(30, 90)
    wind = random.uniform(0.5, 5.0)
    return {
        "temperature": round(temp, 1),
        "feels_like": round(temp - (wind * 0.5) + (humidity * 0.05), 1),
        "humidity": humidity,
        "rain_prob": random.randint(0, 100),
        "wind_speed": round(wind, 1),
        "description": "맑음" if humidity < 70 else "흐림",
        "raining": False,
        "source": SIMULATED,
        "observed_at": "",
    }


def _sample_dust() -> Dict[str, Any]:
    pm10, pm25 = random.randint(10, 150), random.randint(5, 80)
    return {"pm10": pm10, "pm25": pm25, "status": dust_status(pm10, pm25),
            "source": SIMULATED, "observed_at": ""}


class WeatherService:
    @staticmethod
    def get_weather(region: str) -> Dict[str, Any]:
        key = _real_key(settings.WEATHER_API_KEY)
        if not key or region not in GRID:
            return _sample_weather()
        try:
            return _cached(f"weather:{region}", WEATHER_TTL, lambda: _fetch_weather(key, region))
        except ApiError as error:
            logger.warning("기상청 조회 실패(%s): %s", region, error)
            return _sample_weather()

    @staticmethod
    def get_dust(region: str) -> Dict[str, Any]:
        key = _real_key(settings.DUST_API_KEY)
        if not key or region not in GRID:
            return _sample_dust()
        try:
            return _cached(f"dust:{region}", DUST_TTL, lambda: _fetch_dust(key, region))
        except ApiError as error:
            logger.warning("에어코리아 조회 실패(%s): %s", region, error)
            return _sample_dust()
