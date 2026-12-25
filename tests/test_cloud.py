import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from tests.test_api import app  # 테스트용 DB 설정을 함께 사용
from backend.database import quota_guard


class QuotaTest(unittest.TestCase):
    def test_blocks_when_db_is_full(self):
        with TestClient(app) as client, mock.patch.object(quota_guard, "blocked", return_value=True):
            self.assertEqual(client.get("/users/u1").status_code, 503)
            self.assertEqual(client.get("/").status_code, 200)

    def test_threshold(self):
        with mock.patch.object(quota_guard.engine.dialect, "name", "oracle"):
            for used, expected in ((0.89, False), (0.90, True)):
                quota_guard._next = 0
                with mock.patch.object(quota_guard, "used_bytes", return_value=int(quota_guard.quota * used) + 1):
                    self.assertEqual(quota_guard.blocked(), expected)
        quota_guard._next, quota_guard._blocked = 0, False


@unittest.skipUnless(os.getenv("ORACLE_DSN"), "오라클에서만 실행")
class OracleTest(unittest.TestCase):
    def test_usage_query_and_korean_length(self):
        with TestClient(app) as client:
            user = {"user_id": "kr", "name": "가" * 100, "region": "서울"}
            self.assertEqual(client.post("/users/", json=user).status_code, 200)
            self.assertGreater(quota_guard.used_bytes(), 0)


class LoginTest(unittest.TestCase):
    def test_token_required_and_only_own_account(self):
        with mock.patch.dict("os.environ", {"FIREBASE_PROJECT_ID": "demo"}), \
             mock.patch("backend.app.verify_firebase_token", return_value="me"), TestClient(app) as client:
            headers = {"Authorization": "Bearer t"}
            self.assertEqual(client.get("/users/me").status_code, 401)
            self.assertEqual(client.get("/users/other", headers=headers).status_code, 403)
            self.assertEqual(client.post("/users/", json={"user_id": "me", "name": "n"}, headers=headers).status_code, 200)
            self.assertEqual(client.get("/recommend/me", headers=headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()
