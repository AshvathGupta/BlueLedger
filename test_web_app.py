import unittest
from http.cookies import SimpleCookie
from unittest.mock import patch

from cryptography.fernet import Fernet

from app import create_app
from studentvue import AuthenticationError, StudentVue
from web_sessions import MemoryStore, Sessions


class FakeLogin:
    def __init__(self, origin):
        self.origin = origin

    def login(self, username, password):
        if password != "correct":
            raise AuthenticationError("Invalid StudentVUE credentials.")
        self.access_token = "access-" + username
        self.refresh_token = "refresh-" + username
        self.history_key = username


def fake_book(_client, period):
    return {"reportingPeriod": {"index": period or "0", "gradePeriod": "Quarter 1"},
            "reportingPeriods": [{"index": "0"}],
            "courses": [{"courseID": "1", "title": "Math", "period": "1",
                         "marks": [{"markName": "Quarter 1", "calculatedScoreString": "A",
                                    "calculatedScoreRaw": "95"}]}]}


class HostedAppTests(unittest.TestCase):
    def setUp(self):
        gpa_patch = patch("app.read_course_history", return_value={})
        self.gpas = gpa_patch.start()
        self.addCleanup(gpa_patch.stop)
        self.origin = "https://grades.example"
        self.store = MemoryStore()
        self.key = Fernet.generate_key()
        self.config = {"PRODUCTION": True, "APP_ORIGIN": self.origin,
                       "DISTRICT": "https://district.example", "SESSION_KEY": self.key,
                       "REDIS_URL": "", "REDIS_TOKEN": "", "TESTING": True}
        self.app = create_app(self.config, self.store, FakeLogin)
        self.client = self.app.test_client()
        self.headers = {"Origin": self.origin}

    def get(self, path, client=None, **kwargs):
        return (client or self.client).get(path, base_url=self.origin, **kwargs)

    def post(self, path, body, client=None, headers=None):
        return (client or self.client).post(path, base_url=self.origin, json=body,
                                            headers=self.headers if headers is None else headers)

    def login(self, username="alice", client=None, remember=True):
        return self.post("/login", {"username": username, "password": "correct",
                                   "remember": remember}, client)

    def test_login_cookie_and_isolated_sessions(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["Set-Cookie"]
        for flag in ("__Host-blueledger_session=", "Secure", "HttpOnly", "SameSite=Lax", "Path=/", "Max-Age="):
            self.assertIn(flag, cookie)
        self.assertNotIn("correct", cookie)
        self.assertNotIn("access-alice", cookie)
        self.assertNotIn("access-alice", str(self.store.values))
        self.assertTrue(self.get("/health").json["logged_in"])
        other = self.app.test_client()
        self.assertFalse(self.get("/health", other).json["logged_in"])
        self.assertEqual(self.get("/dashboard-periods", other).status_code, 401)
        self.assertEqual(self.login("bob", other).status_code, 200)
        self.assertTrue(self.get("/health", other).json["logged_in"])

    def test_restart_and_logout_revoke_cookie(self):
        response = self.login()
        parsed = SimpleCookie(response.headers["Set-Cookie"])
        cookie = "__Host-blueledger_session=" + parsed["__Host-blueledger_session"].value
        second_app = create_app(self.config, self.store, FakeLogin)
        replay = second_app.test_client(use_cookies=False)
        headers = {"Cookie": cookie}
        self.assertTrue(self.get("/health", replay, headers=headers).json["logged_in"])
        self.assertEqual(self.post("/logout", {}).status_code, 200)
        self.assertFalse(self.get("/health", replay, headers=headers).json["logged_in"])
        self.assertEqual(self.get("/dashboard-data?period=0", replay, headers=headers).status_code, 401)

    def test_csrf_host_validation_and_no_private_files(self):
        body = {"username": "alice", "password": "correct"}
        self.assertEqual(self.post("/login", body, headers={}).status_code, 403)
        self.assertEqual(self.post("/login", body, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.client.get("/", base_url="https://evil.example").status_code, 400)
        for path in ("/.env", "/app.py", "/web_sessions.py", "/.data/grade-history.json"):
            self.assertEqual(self.get(path).status_code, 404)
        self.assertEqual(self.get("/").location, "/login")
        with self.get("/login") as response:
            self.assertIn("no-store", response.headers["Cache-Control"])

    def test_external_links_can_open_sign_in_but_not_apis(self):
        navigation = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                      "Sec-Fetch-Dest": "document"}
        response = self.get("/", headers=navigation)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.location, "/login")
        with self.get("/login", headers=navigation) as page:
            self.assertEqual(page.status_code, 200)
        self.assertEqual(self.get("/health", headers=navigation).status_code, 403)
        iframe = {**navigation, "Sec-Fetch-Dest": "iframe"}
        self.assertEqual(self.get("/login", headers=iframe).status_code, 403)
        self.assertEqual(self.post("/login", {"username": "alice", "password": "correct"},
                                   headers={**navigation, "Origin": self.origin}).status_code, 403)

    def test_invalid_login_and_rate_limit(self):
        body = {"username": "alice", "password": "wrong"}
        for _ in range(8):
            self.assertEqual(self.post("/login", body).status_code, 401)
        self.assertEqual(self.post("/login", body).status_code, 429)
        self.assertFalse(self.get("/health").json["logged_in"])

    def test_gradebooks_and_history(self):
        self.login()
        with patch.object(StudentVue, "_gradebook", fake_book):
            self.assertEqual(self.get("/dashboard-periods").json["periods"], ["0"])
            result = self.get("/dashboard-data?period=0")
            self.assertEqual(result.status_code, 200)
            course = result.json["classes"][0]
            self.assertEqual(course["grades"]["0"]["score"], "95")
            self.assertEqual(list(course["history"]["0"].values()), [95.0])
            self.assertEqual(self.get("/dashboard-data?period=bad").status_code, 400)
            self.assertEqual(self.get("/document?id=../secret").status_code, 400)
            self.assertEqual(self.post("/logout", {}).status_code, 200)
            self.assertFalse(any(":history:" in key for key in self.store.values))

    def test_refresh_is_persisted_and_cannot_resurrect_logout(self):
        response = self.login()
        cookie = SimpleCookie(response.headers["Set-Cookie"])
        sid = cookie["__Host-blueledger_session"].value
        manager = Sessions(self.store, self.key, "https://district.example")
        client = manager.client(sid)
        with patch.object(StudentVue, "_post", return_value={"access_token": "new", "refresh_token": "new-r"}):
            client._refresh()
        self.assertEqual(manager.load(sid)["refresh"], "new-r")
        manager.revoke(sid)
        self.assertFalse(manager.save(sid, client.record))

    def test_production_fails_closed_without_storage_or_key(self):
        app = create_app({**self.config, "SESSION_KEY": "", "REDIS_URL": "", "REDIS_TOKEN": ""})
        response = self.post("/login", {"username": "alice", "password": "correct"}, app.test_client())
        self.assertEqual(response.status_code, 503)

    def test_students_only_see_their_own_reported_gpa(self):
        reported = [{"label": "Cum GPA", "score": "2.750", "date": "11/01/2025"}]
        self.gpas.return_value = {"gpas": reported, "terms": [{"courses": [{"title": "Private course"}]}]}
        self.login()
        self.assertNotIn("2.750", str(self.store.values))
        self.assertNotIn("Private course", str(self.store.values))
        self.assertEqual(self.get("/course-history").json["terms"], self.gpas.return_value["terms"])
        self.gpas.return_value = {}
        other = self.app.test_client()
        self.login("bob", other)
        with patch.object(StudentVue, "_gradebook", fake_book):
            self.assertEqual(self.get("/dashboard-periods").json["gpas"], reported)
            self.assertEqual(self.get("/dashboard-periods", other).json["gpas"], [])
        self.post("/logout", {})
        self.assertEqual(self.get("/dashboard-periods").status_code, 401)
        self.assertEqual(self.get("/course-history").status_code, 401)
        self.assertEqual(self.get("/course-history", other).json["terms"], [])
        self.assertFalse(any(key.endswith(":courses") for key in self.store.values))

    def test_nonpersistent_cookie(self):
        response = self.login(remember=False)
        self.assertNotIn("Max-Age=", response.headers["Set-Cookie"])


if __name__ == "__main__":
    unittest.main()
