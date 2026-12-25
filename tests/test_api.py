import os
import tempfile
import unittest

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "test.db")

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import app  # noqa: E402


class ApiTest(unittest.TestCase):
    def test_signup_and_recommend(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/").status_code, 200)
            user = {"user_id": "u1", "name": "tester", "region": "서울"}
            self.assertEqual(client.post("/users/", json=user).status_code, 200)
            self.assertEqual(client.post("/users/", json=user).status_code, 400)
            self.assertEqual(client.get("/users/u1").json()["name"], "tester")
            for _ in range(50):  # 날씨가 난수라 여러 번 확인
                res = client.get("/recommend/u1")
                self.assertEqual(res.status_code, 200)
                self.assertIn("top", res.json()["recommendation"])

    def test_empty_name_rejected(self):
        with TestClient(app) as client:
            res = client.post("/users/", json={"user_id": "empty", "name": ""})
            self.assertEqual(res.status_code, 422)

    def test_unknown_user(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/users/none").status_code, 404)


if __name__ == "__main__":
    unittest.main()
