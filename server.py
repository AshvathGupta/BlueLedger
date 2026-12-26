"""Run the local StudentVUE API with: python server.py"""

import json
import base64
import binascii
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit

from course_history import read_course_history
from dashboard import attach_history, dashboard_data, record_history
from studentvue import AuthenticationError, StudentVue, VueError, load_config
from student_tools import student_area

HOST = "127.0.0.1"
PORT = int(os.environ.get("BLUELEDGER_PORT", "8766"))
ROOT = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    client = None
    session_lock = Lock()
    job_lock = Lock()
    dashboard_job = None
    timeout = 15

    @classmethod
    def start_dashboard_job(cls):
        with cls.job_lock:
            client = cls.client
            if client is None:
                return False
            if cls.dashboard_job and cls.dashboard_job["client"] is client and cls.dashboard_job["state"] == "loading":
                return True
            job = {"client": client, "state": "loading"}
            cls.dashboard_job = job

        def run():
            try:
                with cls.session_lock:
                    if cls.client is not client:
                        raise AuthenticationError("Log in again.")
                    grades = client.grades()
                data = dashboard_data(grades["gradebooks"])
                if getattr(client, "history_key", None):
                    record_history(data, client.history_key)
                    attach_history(data, client.history_key)
                data["gpas"] = getattr(client, "course_history", {}).get("gpas", [])
                result = {"state": "ready", "data": data}
            except VueError as exc:
                result = {"state": "error", "error": str(exc)}
            except Exception:
                result = {"state": "error", "error": "Could not load the gradebooks."}
            with cls.job_lock:
                if cls.dashboard_job is job:
                    job.update(result)

        Thread(target=run, daemon=True).start()
        return True

    def log_message(self, format, *args):
        # Avoid logging request URLs or student information.
        pass

    def send_json(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def send_asset(self, filename, content_type):
        data = (ROOT / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed_request(self):
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if (host not in hosts or (origin is not None and origin != f"http://{host}")
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self.send_json(403, {"error": "Only local requests are allowed."})
            return False
        return True

    def do_GET(self):
        if not self.allowed_request():
            return
        url = urlsplit(self.path)
        if url.path == "/":
            self.send_asset("templates/index.html", "text/html; charset=utf-8")
        elif url.path == "/dashboard.js":
            self.send_asset("dashboard.js", "text/javascript; charset=utf-8")
        elif url.path == "/dashboard.css":
            self.send_asset("dashboard.css", "text/css; charset=utf-8")
        elif url.path == "/health":
            self.send_json(200, {"status": "ok", "logged_in": self.client is not None, "app": "blueledger-v2"})
        elif url.path == "/course-history":
            with self.session_lock:
                if self.client is None:
                    self.send_json(401, {"error": "Sign in to view course history."})
                else:
                    self.send_json(200, self.client.course_history)
        elif url.path in ("/area", "/document"):
            query = parse_qs(url.query)
            area = query.get("name", [""])[0] if url.path == "/area" else "document"
            document_id = query.get("id", [""])[0]
            if (area not in ("attendance", "documents", "mail", "schedule", "student", "document")
                    or (area == "document" and not re.fullmatch(r"[A-Za-z0-9-]{1,80}", document_id))):
                self.send_json(400, {"error": "Invalid student area or document ID."})
                return
            try:
                with self.session_lock:
                    if self.client is None:
                        raise AuthenticationError("Log in first using POST /login.")
                    result = self.client.read_area(area, document_id)
                if area == "document":
                    items = (result.get("studentAttachedDocumentData") or {}).get("documentDatas") or []
                    item = next((x for x in items if x.get("documentGU") == document_id), None)
                    if not item:
                        raise VueError("Document is unavailable.")
                    try:
                        content = base64.b64decode(item.get("base64Code", ""), validate=True)
                    except (ValueError, binascii.Error):
                        raise VueError("Document content is invalid.") from None
                    if not content.startswith(b"%PDF-"):
                        raise VueError("This document is not an available PDF.")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Disposition", 'attachment; filename="student-document.pdf"')
                    self.send_header("Content-Length", str(len(content)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(content)
                else:
                    self.send_json(200, student_area(area, result))
            except AuthenticationError as exc:
                self.send_json(401, {"error": str(exc)})
            except VueError as exc:
                self.send_json(502, {"error": str(exc)})
        elif url.path == "/dashboard-status":
            with self.job_lock:
                job = self.dashboard_job
                if self.client is None or not job or job["client"] is not self.client:
                    result = {"state": "idle"}
                else:
                    result = {key: value for key, value in job.items() if key != "client"}
            self.send_json(200, result)
        elif url.path in ("/grades", "/dashboard-data"):
            query = parse_qs(url.query, keep_blank_values=True)
            if set(query) - {"period"} or ("period" in query and (
                    len(query["period"]) != 1 or not query["period"][0].isdigit())):
                self.send_json(400, {"error": "period must be a reporting-period index."})
                return
            period = query.get("period", [None])[0]
            try:
                with self.session_lock:
                    if self.client is None:
                        self.send_json(401, {"error": "Log in first using POST /login."})
                        return
                    client = self.client
                    grades = client.grades(period)
                if url.path == "/dashboard-data":
                    grades = dashboard_data(grades["gradebooks"])
                self.send_json(200, grades)
            except AuthenticationError as exc:
                with self.session_lock:
                    if type(self).client is client:
                        type(self).client = None
                self.send_json(401, {"error": str(exc)})
            except VueError as exc:
                self.send_json(502, {"error": str(exc)})
        else:
            self.send_json(404, {"error": "Endpoint not found."})

    def do_POST(self):
        if not self.allowed_request():
            return
        if self.path not in ("/login", "/logout", "/dashboard-refresh"):
            self.send_json(404, {"error": "Endpoint not found."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Send application/json with an empty object."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 1024 or json.loads(self.rfile.read(length)) != {}:
                raise ValueError()
        except (ValueError, UnicodeError):
            self.send_json(400, {"error": "Send an empty JSON object. Set credentials in .env."})
            return
        if self.path == "/dashboard-refresh":
            if not self.start_dashboard_job():
                self.send_json(401, {"error": "Log in first using POST /login."})
            else:
                self.send_json(202, {"state": "loading"})
            return
        with self.session_lock:
            type(self).client = None
            with self.job_lock:
                type(self).dashboard_job = None
            if self.path == "/logout":
                self.send_json(200, {"logged_in": False})
                return
            config = load_config()
            try:
                client = StudentVue(config["STUDENTVUE_URL"])
                client.login(config["STUDENTVUE_USERNAME"], config["STUDENTVUE_PASSWORD"])
                client.course_history = read_course_history(client.origin, config["STUDENTVUE_USERNAME"], config["STUDENTVUE_PASSWORD"])
                type(self).client = client
                self.send_json(200, {"logged_in": True})
            except AuthenticationError as exc:
                self.send_json(401, {"error": str(exc)})
            except VueError as exc:
                self.send_json(400, {"error": str(exc)})


if __name__ == "__main__":
    with ThreadingHTTPServer((HOST, PORT), Handler) as server:
        print(f"StudentVUE API listening on http://{HOST}:{PORT}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
