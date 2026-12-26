"""Read course records and district-reported GPA summaries on StudentVUE's Course History page."""

import json
import re
import time
from html.parser import HTMLParser
from http.client import HTTPException
from http.cookiejar import CookieJar
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPCookieProcessor, Request, build_opener

from studentvue import validate_origin
from transcript import match_transcript


LOGIN = "/PXP2_Login_Student.aspx"
HISTORY = "/PXP2_CourseHistory.aspx"


class DistrictRedirects(HTTPRedirectHandler):
    """Keep web cookies, form submissions and redirects on the configured HTTPS origin."""

    def __init__(self, origin):
        self.origin = origin

    def allowed(self, url):
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc.lower() == urlsplit(self.origin).netloc.lower()

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allowed(newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class LoginForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}
        self.inputs = set()
        self.in_form = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.in_form = True
            self.action = attrs.get("action") or ""
        if tag == "input" and self.in_form:
            name = attrs.get("name", "")
            self.inputs.add(name)
            if name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION",
                        "ctl00$MainContent$Submit1"):
                self.fields[name] = attrs.get("value") or ""

    def handle_endtag(self, tag):
        if tag == "form":
            self.in_form = False


class GpaSummary(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self.runs = {}
        self.transcript = None
        self.report = None
        self.depth = 0
        self.current = {}
        self.field = None

    def handle_starttag(self, tag, attrs):
        if tag == "button":
            button = dict(attrs)
            if button.get("data-action") == "PrintReport":
                self.report = button.get("data-report-gu")
        classes = (dict(attrs).get("class") or "").split()
        if tag == "div":
            if not self.depth and "gpa" in classes:
                self.current = {}
                self.depth = 1
            elif self.depth:
                self.depth += 1
        if not self.depth:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.field = "label"
        elif "gpa-calc-icon" in classes:
            self.current["run"] = dict(attrs).get("data-runguid") or ""
        elif "gpa-score" in classes:
            self.field = "score"
        elif "gpa-date" in classes:
            self.field = "date"

    def handle_data(self, value):
        if (value.strip() == "Unofficial High School Transcript" and self.report
                and re.fullmatch(r"[a-fA-F0-9-]{36}", self.report)):
            self.transcript = self.report
        if self.field and value.strip():
            self.current[self.field] = self.current.get(self.field, "") + value.strip()

    def handle_endtag(self, tag):
        if tag == "button":
            self.report = None
        if not self.depth:
            return
        if tag in ("span", "div", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.field = None
        if tag != "div":
            return
        self.depth -= 1
        if self.depth:
            return
        label = self.current.get("label", "")
        score = self.current.get("score", "")
        if (len(label) <= 80 and re.search(r"\bGPA\b", label, re.I)
                and re.fullmatch(r"\d{1,2}(?:\.\d{1,6})?", score)):
            item = {"label": label, "score": score}
            date = self.current.get("date", "")
            if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", date):
                item["date"] = date
            if item not in self.results:
                self.results.append(item)
                run = self.current.get("run", "")
                if re.fullmatch(r"[0-9a-fA-F-]{36}", run):
                    self.runs[label] = run


def _text(obj, key):
    value = obj.get(key)
    return str(value).strip()[:240] if type(value) in (str, int, float) else ""


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def parse_terms(html):
    """Read the page's JSON array as data, without running any portal scripts."""
    match = re.search(r"\bPXP\.CourseHistory\s*=\s*(?=\[)", html)
    if not match:
        return []
    try:
        groups, _ = json.JSONDecoder().raw_decode(html, match.end())
    except (ValueError, RecursionError):
        return []
    terms = []
    for group in _rows(groups):
        for term in _rows(group.get("Terms")):
            courses = []
            for course in _rows(term.get("Courses")):
                title = _text(course, "CourseTitle")
                if not title:
                    continue
                courses.append({"title": title, "id": _text(course, "CourseID"),
                                "mark": _text(course, "Mark"), "level": _text(course, "CHSType"),
                                "attempted": _text(course, "CreditsAttempted"),
                                "earned": _text(course, "CreditsCompleted")})
            if courses:
                terms.append({"year": _text(term, "Year"), "grade": _text(group, "Grade"),
                              "name": _text(term, "TermName"), "school": _text(term, "SchoolName"),
                              "order": _text(term, "TermOrder"), "courses": courses})
    return terms


def calculation_rows(raw):
    result = json.loads(raw)
    response = result.get("d") if isinstance(result, dict) else None
    if not isinstance(response, dict) or response.get("Error"):
        return []
    data = response.get("Data")
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict) or data.get("NoCoursesLoaded") is True:
        return []
    fields = {"title": "CourseTitle", "term": "TermCode", "mark": "Mark",
              "bonus": "GPABonus", "creditWeight": "CreditWeight",
              "points": "GradePtsQualityPts", "markPoints": "MarkPtValue"}
    return [{k: _text(row, v) for k, v in fields.items()}
            for row in _rows(data.get("IncludedRows")) if _text(row, "CourseTitle")]


def _transcript_url(origin, agu, raw):
    response = json.loads(raw)["d"]
    if response.get("Error"):
        return None
    data = response["Data"]
    if isinstance(data, str):
        data = json.loads(data)
    target = urljoin(origin + HISTORY, data["DownloadURL"])
    parts = urlsplit(target)
    params = parse_qs(parts.query, keep_blank_values=True)
    # Student accounts select self as AGU=0. The report link encodes self as AGU=.
    selected = params.get("AGU") == [agu] or (agu == "0" and params.get("AGU") == [""])
    if (DistrictRedirects(origin).allowed(target) and parts.path == "/PXP_ShowDocument.aspx"
            and selected and len(params.get("docToken", [])) == 1 and params["docToken"][0]):
        return target
    return None


def read_course_history(origin, username, password):
    """Sign in once on the same district portal. Discard cookies and HTML after the read."""
    origin = validate_origin(origin)
    redirects = DistrictRedirects(origin)
    opener = build_opener(redirects, HTTPCookieProcessor(CookieJar()))
    deadline = time.monotonic() + 20
    result = {"gpas": [], "terms": [], "calculations": []}

    def read(url, body=None, *, binary=False):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        with opener.open(url, data=body, timeout=min(remaining, 7)) as response:
            raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise ValueError()
            return response.url, raw if binary else raw.decode("utf-8", "replace")

    try:
        url, html = read(origin + LOGIN)
        form = LoginForm()
        form.feed(html)
        if form.action is None or not {"ctl00$MainContent$username", "ctl00$MainContent$password",
                                        "__VIEWSTATE", "__EVENTVALIDATION"} <= form.inputs:
            return result
        target = urljoin(url, form.action)
        if not redirects.allowed(target) or urlsplit(target).path != LOGIN:
            return result
        form.fields.update({"ctl00$MainContent$username": username, "ctl00$MainContent$password": password})
        _, landing = read(target, urlencode(form.fields).encode())
        if HISTORY[1:] not in landing:
            return result
        # Follow only the selected student's Course History link, never a caller-supplied ID.
        link = re.search(r"PXP2_CourseHistory\.aspx\?AGU=([a-zA-Z0-9-]{1,64})\b", landing)
        agu = link.group(1) if link else ""
        history_url = origin + HISTORY + ("?" + urlencode({"AGU": agu}) if agu else "")
        url, html = read(history_url)
        if urlsplit(url).path != HISTORY:
            return result
        summary = GpaSummary()
        summary.feed(html)
        summary.close()
        result["gpas"] = summary.results
        result["terms"] = parse_terms(html)
        if not agu:
            return result

        def portal_call(method, payload):
            req = Request(origin + "/Service/PXP2Communication.asmx/" + method,
                          data=json.dumps(payload).encode(), headers={
                              "Content-Type": "application/json; charset=utf-8", "AGU": agu,
                              "Referer": url, "Origin": origin, "X-Requested-With": "XMLHttpRequest"})
            return read(req)[1]

        for label, run in list(summary.runs.items())[:4]:
            try:
                payload = {"agu": agu, "schoolYearGPATypeRunGU": run}
                rows = calculation_rows(portal_call("GetGPACalculationData", payload))
                if rows:
                    result["calculations"].append({"label": label, "rows": rows})
            except (OSError, HTTPException, ValueError, RecursionError):
                continue
        if (summary.transcript and result["terms"] and result["gpas"]
                and urlsplit(origin).hostname in {"pvue.psdschools.org", "svue.psdschools.org"}
                and not any(re.search(r"\bweighted\b", g["label"], re.I) for g in result["calculations"])):
            try:
                raw = portal_call("GetReportURL", {"reportArgs": {"AGU": agu, "ReportGU": summary.transcript}})
                target = _transcript_url(origin, agu, raw)
                if target:
                    _, pdf = read(target, binary=True)
                    match_transcript(pdf, result)
            except Exception:
                # A failed or unsupported PDF must not block sign-in. Never log the document URL.
                pass
        return result
    except (OSError, HTTPException, ValueError, UnicodeError, AssertionError):
        # Course History can be disabled independently of mobile gradebook access.
        return result
