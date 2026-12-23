import json
import socket
import tempfile
import threading
import time
import unittest
from http.server import HTTPServer, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

import server
from dashboard import attach_history, dashboard_data, mark_details, record_history


def book(index, label, courses):
    return {
        "reportingPeriod": {"index": str(index), "gradePeriod": label},
        "courses": courses,
    }


class DashboardTests(unittest.TestCase):
    def test_weighted_details_and_history_are_local(self):
        details = mark_details({
            "gradeCalculationSummary": [
                {"type": "Exams", "weight": "60%", "points": "80", "pointsPossible": "100"},
                {"type": "TOTAL", "weight": "100%"},
            ],
            "assignments": [{"measure": "Practice exam", "type": "Exams",
                             "dueDate": "10/12/2026", "scoreCalValue": "8",
                             "scoreMaxValue": "10", "displayScore": "8 out of 10"}],
        })
        self.assertEqual(details["categories"][0]["weight"], 60)
        self.assertEqual(len(details["categories"]), 1)
        self.assertEqual(details["assignments"][0]["date"], "2026-10-12")
        data = {"classes": [{"id": "course", "grades": {"1": {"grade": "B", "score": "80"}}}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "history.json"
            record_history(data, "account-a", path)
            self.assertTrue(attach_history(data, "account-a", path)["classes"][0]["history"]["1"])
            self.assertEqual(attach_history(data, "account-b", path)["classes"][0]["history"], {})

    def test_background_refresh_keeps_status_responsive(self):
        release = threading.Event()

        class SlowClient:
            def grades(self):
                release.wait(5)
                return {"gradebooks": [book(0, "Quarter 1", [])]}

        with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            port = httpd.server_address[1]
            with patch.object(server, "PORT", port), patch.object(server.Handler, "client", SlowClient()), \
                    patch.object(server.Handler, "dashboard_job", None):
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    request = Request(base + "/dashboard-refresh", data=b"{}",
                                      headers={"Content-Type": "application/json"}, method="POST")
                    with urlopen(request, timeout=2) as response:
                        self.assertEqual(response.status, 202)
                    with urlopen(base + "/dashboard-status", timeout=2) as response:
                        self.assertEqual(json.load(response)["state"], "loading")
                    release.set()
                    deadline = time.monotonic() + 3
                    while time.monotonic() < deadline:
                        with urlopen(base + "/dashboard-status", timeout=2) as response:
                            result = json.load(response)
                        if result["state"] == "ready":
                            break
                        time.sleep(0.02)
                    self.assertEqual(result["state"], "ready")
                finally:
                    release.set()
                    httpd.shutdown()
                    thread.join()

    def test_idle_browser_connection_does_not_block_page(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            port = httpd.server_address[1]
            with patch.object(server, "PORT", port):
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    with socket.create_connection(("127.0.0.1", port)):
                        with urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
                            self.assertEqual(response.status, 200)
                finally:
                    httpd.shutdown()
                    thread.join()

    def test_groups_courses_and_keeps_missing_grades_empty(self):
        course = {"courseID": "123", "title": "Math", "period": "1",
                  "marks": [{"markName": "Quarter 1", "calculatedScoreString": "A",
                             "calculatedScoreRaw": "95.2"}]}
        semester = {**course, "marks": [{"markName": "Semester 1",
                                         "calculatedScoreString": "B", "calculatedScoreRaw": "88"}]}
        other_section = {**course, "period": "2"}
        result = dashboard_data([
            book(0, "Quarter 1", [course, other_section]),
            book(1, "Quarter 2", []),
            book(4, "Semester 1", [semester]),
        ])
        self.assertEqual(len(result["classes"]), 2)
        self.assertEqual(result["classes"][0]["grades"]["0"], {"grade": "A", "score": "95.2"})
        self.assertEqual(result["classes"][0]["grades"]["4"]["grade"], "B")
        self.assertNotIn("1", result["classes"][0]["grades"])

    def test_page_and_data_endpoint(self):
        class FakeClient:
            def grades(self, period=None):
                return {"gradebooks": [book(0, "Quarter 1", [])]}

        with HTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            port = httpd.server_address[1]
            with patch.object(server, "PORT", port), patch.object(server.Handler, "client", FakeClient()):
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    with urlopen(base + "/") as response:
                        self.assertIn(b"BlueLedger", response.read())
                    with urlopen(base + "/dashboard.js") as response:
                        self.assertIn(b"loadDashboard", response.read())
                    with urlopen(base + "/dashboard.css") as response:
                        self.assertIn(b"color-scheme: dark", response.read())
                    with urlopen(base + "/dashboard-data") as response:
                        self.assertEqual(json.load(response)["periods"][0]["label"], "Quarter 1")
                finally:
                    httpd.shutdown()
                    thread.join()
