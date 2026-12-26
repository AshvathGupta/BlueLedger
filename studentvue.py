"""Small read-only client for the StudentVUE mobile JSON API."""

import base64
import hashlib
import json
import os
import socket
import ssl
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class VueError(Exception):
    """An error safe to return to the local caller."""


class AuthenticationError(VueError):
    pass


def load_config(path=Path(__file__).with_name(".env")):
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
    keys = ("STUDENTVUE_URL", "STUDENTVUE_USERNAME", "STUDENTVUE_PASSWORD")
    return {key: os.environ.get(key, values.get(key, "")) for key in keys}


def validate_origin(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise VueError("Set STUDENTVUE_URL to a valid HTTPS district portal origin.") from None
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.path not in ("", "/")
            or parts.query or parts.fragment or port not in (None, 443)):
        raise VueError("Set STUDENTVUE_URL to an HTTPS origin, such as https://district.edupoint.com.")
    return f"https://{parts.netloc}"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class StudentVue:
    def __init__(self, origin):
        self.origin = validate_origin(origin)
        self.access_token = None
        self.refresh_token = None
        self.history_key = None
        self.opener = build_opener(NoRedirect())

    def _post(self, method, payload, authorization):
        request = Request(
            f"{self.origin}/api/v1/mobile/PXPWebServices/{method}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "ksoap",
                "AppNameOSAndVersion": "StudentVUE|Android|1.9.16",
                "Authorization": authorization,
            },
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=25) as response:
                raw = response.read(20_000_001)
            if len(raw) > 20_000_000:
                raise VueError("StudentVUE response exceeded the size limit.")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except HTTPError as exc:
            exc.close()
            if exc.code in (401, 403):
                raise AuthenticationError("StudentVUE rejected the login or session.") from None
            raise VueError(f"District returned HTTP {exc.code}. Check the portal URL and district API support.") from None
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, socket.gaierror):
                detail = "DNS lookup failed. Check the configured district URL."
            elif isinstance(reason, ssl.SSLError):
                detail = "TLS connection failed. Check the district URL or contact its support."
            elif isinstance(reason, TimeoutError):
                detail = "The connection timed out. Try again later."
            elif isinstance(reason, (ConnectionResetError, ConnectionAbortedError)):
                detail = "The connection was reset. Check the district URL and hosted access."
            else:
                detail = "Check the district URL and connection."
            raise VueError("Could not reach the district portal. " + detail) from None
        except (ValueError, UnicodeError):
            raise VueError("District did not return the expected StudentVUE JSON response.") from None

    @staticmethod
    def _payload(fields):
        return {"arguments": {"request": json.dumps(fields, separators=(",", ":"))}}

    def login(self, username, password):
        self.access_token = None
        self.refresh_token = None
        if not username or not password:
            raise VueError("Set STUDENTVUE_USERNAME and STUDENTVUE_PASSWORD in .env.")
        encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        result = self._post("AttemptLogin", self._payload({
            "userID": None, "password": None, "userType": "Student"
        }), f"Basic {encoded}")
        self._set_tokens(result)
        self.history_key = hashlib.sha256(f"{self.origin}\0{username}".encode()).hexdigest()

    def _set_tokens(self, result):
        if result.get("error") or not isinstance(result.get("access_token"), str) or not result["access_token"]:
            error = result.get("error")
            if isinstance(error, dict):
                message = str(error.get("message", "")).lower()
                if "password" in message and ("user name" in message or "username" in message):
                    raise AuthenticationError(
                        "StudentVUE rejected the username/password. Verify them at your district's StudentVUE website."
                    )
            raise AuthenticationError("StudentVUE login failed. Check credentials and district URL. SSO-only accounts may require browser sign-in.")
        self.access_token = result["access_token"]
        self.refresh_token = result.get("refresh_token")

    def _refresh(self):
        if not self.refresh_token:
            raise AuthenticationError("Session expired. Log in again.")
        self._set_tokens(self._post("RefreshToken", {}, f"Bearer {self.refresh_token}"))

    def read_area(self, area, document_id=None):
        """Read a supported student area using the current session."""
        methods = {
            "attendance": ("GetStudentAttendanceList", {"childIntID": 0}),
            "documents": ("GetStudentDocuments", {"childIntID": 0, "languageCode": "en"}),
            "mail": ("GetPXPContentMessage", {"childIntID": 0}),
            "schedule": ("StudentClassList", {"childIntID": 0, "loadAllTerms": True,
                "conSchOrgYearGU": "", "conSchTermIndex": "-1", "termIndex": "-1"}),
            "student": ("GetStudentInfoData", {"childIntID": 0}),
            "document": ("GetStudentDocumentContent", {"childIntID": 0, "documentGU": document_id}),
        }
        if area not in methods:
            raise VueError("Unknown student area.")
        method, fields = methods[area]
        if area == "document" and not document_id:
            raise VueError("A document ID is required.")
        if not self.access_token:
            raise AuthenticationError("Log in first using POST /login.")
        try:
            result = self._post(method, self._payload(fields), f"Bearer {self.access_token}")
        except AuthenticationError:
            self._refresh()
            result = self._post(method, self._payload(fields), f"Bearer {self.access_token}")
        if result.get("error") or not isinstance(result.get("data"), dict):
            raise VueError("StudentVUE does not currently provide this information for your school.")
        return result["data"]

    def _gradebook(self, period):
        if not self.access_token:
            raise AuthenticationError("Log in first using POST /login.")
        payload = self._payload({
            "reportPeriod": period, "concurrentSchOrgYearGU": "",
            "childIntID": 0, "languageCode": "en",
        })
        try:
            result = self._post("Gradebook", payload, f"Bearer {self.access_token}")
        except AuthenticationError:
            self._refresh()
            result = self._post("Gradebook", payload, f"Bearer {self.access_token}")
        if result.get("error"):
            raise VueError("StudentVUE could not return the gradebook. It may be unavailable for this school.")
        data = result.get("data")
        if not isinstance(data, dict):
            raise VueError("StudentVUE returned an unexpected gradebook response.")
        book = data.get("traditionalGradebook") or data.get("standardsGradebook")
        if not isinstance(book, dict):
            raise VueError("StudentVUE returned no gradebook.")
        if book.get("errorMessage"):
            raise VueError("StudentVUE reported that the gradebook is unavailable.")
        return book

    def grades(self, period=None):
        if period is not None:
            return {"gradebooks": [self._gradebook(period)]}
        current = self._gradebook("")
        periods = current.get("reportingPeriods") or []
        books = []
        seen = set()
        for item in periods:
            index = item.get("index") if isinstance(item, dict) else None
            if index is not None and str(index) not in seen:
                seen.add(str(index))
                books.append(self._gradebook(str(index)))
        return {"gradebooks": books or [current]}
