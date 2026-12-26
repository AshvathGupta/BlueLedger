import base64
import json
import threading
import unittest
from http.server import HTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server
from studentvue import AuthenticationError, StudentVue, VueError, validate_origin


class ClientTests(unittest.TestCase):
    def test_origin_validation(self):
        self.assertEqual(validate_origin("https://portal.example.org/"), "https://portal.example.org")
        for url in ("", "http://portal.example.org", "https://user@portal.example.org",
                    "https://portal.example.org/login", "https://portal.example.org?x=1"):
            with self.subTest(url=url), self.assertRaises(VueError):
                validate_origin(url)

    def test_login_and_all_periods(self):
        client = StudentVue("https://portal.example.org")
        periods = [{"index": "0"}, {"index": "1"}]

        def upstream(method, payload, authorization):
            if method == "AttemptLogin":
                self.assertEqual(authorization, "Basic " + base64.b64encode(b"user:pass").decode())
                return {"access_token": "test-token", "refresh_token": "test-refresh"}
            self.assertEqual(authorization, "Bearer test-token")
            fields = json.loads(payload["arguments"]["request"])
            return {"error": None, "data": {"traditionalGradebook": {
                "reportingPeriods": periods, "reportingPeriod": {"index": fields["reportPeriod"]},
                "courses": [],
            }}}

        with patch.object(client, "_post", side_effect=upstream):
            client.login("user", "pass")
            books = client.grades()["gradebooks"]
        self.assertEqual([book["reportingPeriod"]["index"] for book in books], ["0", "1"])

    def test_rejected_login_and_missing_session(self):
        client = StudentVue("https://portal.example.org")
        with patch.object(client, "_post", return_value={"error": {"code": "401"}}):
            with self.assertRaises(AuthenticationError):
                client.login("user", "pass")
        with self.assertRaises(AuthenticationError):
            client.grades()

    def test_network_errors_do_not_report_bad_credentials(self):
        import socket
        import ssl
        from urllib.error import URLError
        client = StudentVue("https://portal.example.org")
        cases = [(socket.gaierror(), "DNS"), (ssl.SSLError(), "TLS"),
                 (TimeoutError(), "timed out"), (ConnectionResetError(), "reset")]
        for reason, message in cases:
            with self.subTest(message=message):
                with patch.object(client.opener, "open", side_effect=URLError(reason)):
                    with self.assertRaisesRegex(VueError, message):
                        client.login("test-user", "test-password")

    def test_refresh_then_retry(self):
        client = StudentVue("https://portal.example.org")
        client.access_token, client.refresh_token = "old", "refresh"
        with patch.object(client, "_post", side_effect=[
            AuthenticationError("expired"), {"access_token": "new", "refresh_token": "new-refresh"},
            {"data": {"traditionalGradebook": {"courses": []}}},
        ]) as upstream:
            client.grades("0")
        self.assertEqual([call.args[0] for call in upstream.call_args_list],
                         ["Gradebook", "RefreshToken", "Gradebook"])
        self.assertEqual(upstream.call_args_list[-1].args[2], "Bearer new")


class LocalApiTests(unittest.TestCase):
    def test_health_and_login_required(self):
        with HTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            port = httpd.server_address[1]
            with patch.object(server, "PORT", port):
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    with urlopen(base + "/health") as response:
                        self.assertEqual(json.load(response), {"status": "ok", "logged_in": False, "app": "blueledger-v2"})
                    with self.assertRaises(HTTPError) as error:
                        urlopen(base + "/grades")
                    self.assertEqual(error.exception.code, 401)
                    error.exception.close()
                    request = Request(base + "/health", headers={"Origin": "https://evil.example"})
                    with self.assertRaises(HTTPError) as error:
                        urlopen(request)
                    self.assertEqual(error.exception.code, 403)
                    error.exception.close()
                finally:
                    httpd.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
