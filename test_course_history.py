import json
import unittest
from unittest.mock import patch
from io import BytesIO

from course_history import read_course_history, parse_terms, calculation_rows, GpaSummary, DistrictRedirects, _transcript_url


class CourseHistoryTests(unittest.TestCase):
    def test_only_named_transcript_report_is_used(self):
        summary = GpaSummary()
        guid = "11111111-1111-1111-1111-111111111111"
        button = f'<button data-action="PrintReport" data-report-gu="{guid}">'
        summary.feed(button + "Report Card</button>Unofficial High School Transcript")
        self.assertIsNone(summary.transcript)
        summary.feed(button + "<span>Unofficial High School Transcript</span></button>")
        self.assertEqual(summary.transcript, guid)

    def test_report_is_bound_to_selected_student_and_host(self):
        origin = "https://pvue.psdschools.org"
        path = "/PXP_ShowDocument.aspx?AGU=&docToken=example"
        def target(url, agu="0"):
            return _transcript_url(origin, agu, json.dumps({"d": {"Data": {"DownloadURL": url}}}))
        self.assertEqual(target(path), origin + path)
        self.assertIsNone(target(path, "student2"))
        self.assertIsNone(target(path + "&AGU=student2"))
        self.assertIsNone(target("https://example.org" + path))
        self.assertIsNone(target(path.replace("ShowDocument", "Other")))
        self.assertIsNone(target(path.replace("example", "")))

    def test_only_labeled_scores_and_dates_are_preserved(self):
        summary = GpaSummary()
        summary.feed("""
            <div class="gpa"><h3>Cum GPA</h3><div class="gpa-score">3.000</div>
            <div class="gpa-rank">99</div><div class="gpa-date-row">
            <span class="gpa-date">01/02/2025</span></div></div>
            <div class="gpa"><h3>Weighted GPA - Ranked</h3><div class="gpa-score">3.271</div></div>
            <div class="gpa"><h3>Unavailable GPA</h3><div class="gpa-score">N/A</div></div>
            <div class="gpa"><h3>Non-GPA</h3><div class="gpa-rank">3.200</div></div>
        """)
        self.assertEqual(summary.results, [
            {"label": "Cum GPA", "score": "3.000", "date": "01/02/2025"},
            {"label": "Weighted GPA - Ranked", "score": "3.271"}])

    def test_login_form_never_posts_to_another_host(self):
        origin = "https://district.example"
        self.assertFalse(DistrictRedirects(origin).allowed("http://district.example/insecure"))
        doc = BytesIO(b"""<form action="https://other.example/PXP2_Login_Student.aspx">
          <input name="__VIEWSTATE"><input name="__EVENTVALIDATION">
          <input name="ctl00$MainContent$username"><input name="ctl00$MainContent$password"></form>""")
        doc.url = origin + "/PXP2_Login_Student.aspx"
        with patch("course_history.build_opener") as opener:
            opener.return_value.open.return_value = doc
            self.assertEqual(read_course_history(origin, "example", "fake")["gpas"], [])
            self.assertEqual(opener.return_value.open.call_count, 1)

    def test_course_history_unavailable(self):
        with patch("course_history.build_opener") as opener:
            opener.return_value.open.side_effect = TimeoutError()
            self.assertEqual(read_course_history("https://district.example", "example", "fake")["terms"], [])

    def test_all_terms_kept_with_no_private_fields(self):
        import json
        course = {"CourseTitle": "AP Art", "CourseID": "ABC", "Mark": "A",
                  "CreditsAttempted": 5, "CreditsCompleted": 0, "private": "never"}
        records = [{"Grade": "10", "Terms": [
            {"Year": "2025", "TermName": name, "Courses": [course]} for name in ["S1", "S2"]]}]
        result = parse_terms("PXP.CourseHistory = " + json.dumps(records) + "; otherScript()")
        self.assertEqual([term["name"] for term in result], ["S1", "S2"])
        self.assertEqual(result[0]["courses"][0]["earned"], "0")
        self.assertNotIn("never", str(result))
        self.assertEqual(parse_terms("PXP.CourseHistory = [bad;"), [])

    def test_calculation_inclusion_is_distinct_from_bonus(self):
        import json
        data = {"IncludedRows": [{"CourseTitle": "Math", "GPABonus": 0},
                                 {"CourseTitle": "AP Art", "GPABonus": "1.0", "CreditWeight": 5}]}
        actual = calculation_rows(json.dumps({"d": {"Data": data}}))
        self.assertEqual([r["bonus"] for r in actual], ["0", "1.0"])
        self.assertEqual(actual[1]["creditWeight"], "5")
        self.assertEqual(calculation_rows('{"d":{"Data":{"NoCoursesLoaded":true}}}'), [])

    def test_selected_student_and_optional_calculation_failure(self):
        origin = "https://district.example"
        form = b"""<form action="/PXP2_Login_Student.aspx">
          <input name="__VIEWSTATE"><input name="__EVENTVALIDATION">
          <input name="ctl00$MainContent$username"><input name="ctl00$MainContent$password"></form>"""
        landing = b'<a href="PXP2_CourseHistory.aspx?AGU=0">Course History</a>'
        page = b"""<div class="gpa"><h3>Cum GPA</h3><span class="gpa-score">3.00</span>
            <button class="gpa-calc-icon" data-runguid="11111111-1111-1111-1111-111111111111"></button></div>
            <script>PXP.CourseHistory = [{"Terms":[{"Courses":[{"CourseTitle":"Biology"}]}]}];</script>"""
        def reply(body, path):
            stream = BytesIO(body)
            stream.url = origin + path
            return stream
        with patch("course_history.build_opener") as opener:
            api = opener.return_value.open
            api.side_effect = [reply(form, "/PXP2_Login_Student.aspx"), reply(landing, "/"),
                               reply(page, "/PXP2_CourseHistory.aspx?AGU=0"), TimeoutError()]
            result = read_course_history(origin, "example", "fake")
            self.assertEqual(api.call_args_list[2].args[0], origin + "/PXP2_CourseHistory.aspx?AGU=0")
            self.assertEqual(result["terms"][0]["courses"][0]["title"], "Biology")
            self.assertEqual(result["gpas"][0]["score"], "3.00")
            self.assertEqual(result["calculations"], [])
