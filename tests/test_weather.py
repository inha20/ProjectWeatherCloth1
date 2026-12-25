"""기상청·에어코리아 연동 검사. 진짜 API는 부르지 않는다."""

import logging
import unittest
from datetime import datetime
from unittest import mock

import requests

from tests.test_api import app  # noqa: F401  테스트용 DB 설정을 함께 사용
from backend.services import weather_service as ws
from backend.services.recommendation_service import RecommendationService

KEY = "abc+def/ghi=="
NOW = datetime(2026, 12, 25, 14, 40, tzinfo=ws.KST)


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


class Reply:
    def __init__(self, data=None, text="", status_code=200):
        self._data, self.text, self.status_code = data, text, status_code

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


def ok(items):
    return Reply({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL_SERVICE"}, "body": {"items": items}}})


NO_DATA = Reply({"response": {"header": {"resultCode": "03", "resultMsg": "NO_DATA"}}})
NOT_REGISTERED = Reply(text="<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
                            "<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></cmmMsgHeader>")


def observed(**values):
    return ok({"item": [{"category": k, "obsrValue": v} for k, v in values.items()]})


def forecast(*hours):
    return ok({"item": [{"fcstDate": "20261225", "fcstTime": time, "category": k, "fcstValue": v}
                        for time, values in hours for k, v in values.items()]})


def fake_api(calls, ncst=None, fcst=None, air=None):
    def get(url, params, timeout):
        calls.append((url.rsplit("/", 1)[-1], params))
        if url.endswith("getUltraSrtNcst"):
            return ncst or observed(T1H="3.0", REH="50", WSD="2.0", PTY="0")
        if url.endswith("getVilageFcst"):
            return fcst or forecast(("1400", {"POP": "10", "SKY": "4"}), ("1500", {"POP": "60", "SKY": "3"}))
        return air or ok([{"pm10Value": "40", "pm25Value": "20", "dataTime": "2026-12-25 14:00"},
                          {"pm10Value": "-", "pm25Value": "30", "dataTime": "2026-12-25 14:00"}])
    return get


class WeatherServiceTest(unittest.TestCase):
    def setUp(self):
        ws.clear_cache()
        self.calls = []
        patches = [
            mock.patch.object(ws.settings, "WEATHER_API_KEY", "abc%2Bdef%2Fghi%3D%3D"),
            mock.patch.object(ws.settings, "DUST_API_KEY", KEY),
            mock.patch.object(ws, "datetime", FixedClock),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def api(self, **replies):
        return mock.patch.object(ws.requests, "get", side_effect=fake_api(self.calls, **replies))

    def test_real_values(self):
        with self.api():
            weather = ws.WeatherService.get_weather("서울")
            dust = ws.WeatherService.get_dust("서울")
        self.assertEqual(weather["source"], "기상청")
        self.assertEqual((weather["temperature"], weather["humidity"], weather["wind_speed"]), (3.0, 50, 2.0))
        self.assertLess(weather["feels_like"], 3.0)  # 겨울 바람
        self.assertEqual((weather["rain_prob"], weather["description"]), (10, "흐림"))  # 14시 예보
        self.assertEqual(weather["observed_at"], "12월 25일 14시")
        self.assertEqual((dust["source"], dust["pm10"], dust["pm25"], dust["status"]), ("에어코리아", 40, 25, "보통"))

        ncst, fcst, air = (params for _, params in self.calls)
        self.assertEqual((ncst["base_date"], ncst["base_time"], ncst["nx"], ncst["ny"]), ("20261225", "1400", 60, 127))
        self.assertEqual(fcst["base_time"], "1400")
        self.assertEqual(ncst["serviceKey"], KEY)  # Encoding 키를 풀어서 보낸다
        self.assertEqual((air["sidoName"], air["serviceKey"]), ("서울", KEY))

    def test_cache(self):
        with self.api():
            first = ws.WeatherService.get_weather("부산")
            second = ws.WeatherService.get_weather("부산")
        self.assertEqual(first, second)
        self.assertEqual(len(self.calls), 2)

    def test_uses_previous_announcement_when_new_one_is_missing(self):
        replies = iter([NO_DATA, observed(T1H="1", REH="40", WSD="0.5", PTY="3")])

        def get(url, params, timeout):
            self.calls.append((url.rsplit("/", 1)[-1], params))
            return next(replies) if url.endswith("getUltraSrtNcst") else forecast(("1500", {"POP": "80", "SKY": "4"}))

        with mock.patch.object(ws.requests, "get", side_effect=get):
            weather = ws.WeatherService.get_weather("제주")
        self.assertEqual([p["base_time"] for name, p in self.calls if name == "getUltraSrtNcst"], ["1400", "1300"])
        self.assertEqual((weather["source"], weather["description"], weather["raining"]), ("기상청", "눈", True))

    def test_announcement_times(self):
        times = lambda h, m: datetime(2026, 12, 25, h, m, tzinfo=ws.KST)
        self.assertEqual(ws._forecast_times(times(1, 0))[0], datetime(2026, 12, 24, 23, tzinfo=ws.KST))
        self.assertEqual(ws._forecast_times(times(2, 14))[0], datetime(2026, 12, 24, 23, tzinfo=ws.KST))
        self.assertEqual(ws._forecast_times(times(2, 15))[0], times(2, 0))
        self.assertEqual(ws._forecast_times(times(13, 0))[0], times(11, 0))
        self.assertEqual(ws._observation_times(times(14, 9))[0], times(13, 0))
        self.assertEqual(ws._observation_times(times(14, 10))[0], times(14, 0))

    def test_without_key_gives_labelled_samples(self):
        with mock.patch.object(ws.settings, "WEATHER_API_KEY", "SIMULATION_MODE"), \
             mock.patch.object(ws.settings, "DUST_API_KEY", ""), self.api():
            self.assertEqual(ws.WeatherService.get_weather("서울")["source"], "시연값")
            self.assertEqual(ws.WeatherService.get_dust("서울")["source"], "시연값")
        self.assertEqual(self.calls, [])

    def test_bad_key_falls_back_without_logging_it(self):
        with self.api(ncst=NOT_REGISTERED, air=NOT_REGISTERED), self.assertLogs(ws.logger, logging.WARNING) as log:
            self.assertEqual(ws.WeatherService.get_weather("서울")["source"], "시연값")
            self.assertEqual(ws.WeatherService.get_dust("서울")["source"], "시연값")
        text = "\n".join(log.output)
        self.assertIn("SERVICE_KEY_IS_NOT_REGISTERED_ERROR", text)
        self.assertNotIn(KEY, text)

    def test_network_error_does_not_log_the_address(self):
        error = requests.ConnectionError(f"https://apis.data.go.kr/?serviceKey={KEY}")
        with mock.patch.object(ws.requests, "get", side_effect=error), \
             self.assertLogs(ws.logger, logging.WARNING) as log:
            self.assertEqual(ws.WeatherService.get_weather("대전")["source"], "시연값")
        self.assertNotIn(KEY, "\n".join(log.output))

    def test_missing_observation_is_not_used(self):
        with self.api(ncst=observed(T1H="-999", REH="-999", WSD="-999", PTY="0")), \
             self.assertLogs(ws.logger, logging.WARNING):
            self.assertEqual(ws.WeatherService.get_weather("광주")["source"], "시연값")

    def test_dust_status_takes_the_worse_one(self):
        self.assertEqual(ws.dust_status(20, 10), "좋음")
        self.assertEqual(ws.dust_status(90, 10), "나쁨")
        self.assertEqual(ws.dust_status(20, 80), "매우나쁨")
        self.assertEqual(ws.dust_status(None, 16), "보통")


class RecommendationTest(unittest.TestCase):
    def outfit(self, temp, **kwargs):
        return RecommendationService.get_recommendation(temp=temp, humidity=50, rain=0, **kwargs)

    def test_picks_the_closest_clothes(self):
        self.assertEqual(self.outfit(17).top, "긴팔티")
        self.assertEqual(self.outfit(10).bottom, "청바지")
        self.assertEqual(self.outfit(-12).outer, "롱패딩")
        self.assertEqual((self.outfit(28).top, self.outfit(28).bottom, self.outfit(28).outer), ("반팔티", "반바지", None))

    def test_dust_adds_a_mask(self):
        self.assertIn("마스크", self.outfit(10, dust_status="나쁨").accessories)
        self.assertNotIn("마스크", self.outfit(10, dust_status="보통").accessories)

    def test_sensitivity(self):
        self.assertGreater(self.outfit(5, sensitivity=5).warmth_score, self.outfit(5, sensitivity=1).warmth_score)
        self.assertGreater(self.outfit(24, heat_sensitivity=1).warmth_score,
                           self.outfit(24, heat_sensitivity=5).warmth_score)


if __name__ == "__main__":
    unittest.main()
