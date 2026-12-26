import unittest
from unittest.mock import patch

from transcript import match_transcript


def sample_page():
    items = [(51, 615, "Course Title"), (51, 595, "Yr:"), (132, 595, "S1"), (190, 595, "09"),
             (37, 585, "PS"), (55, 585, "Math"), (158, 584.7, "B+"), (175, 585, "10.00"),
             (55, 575, "AP in title only"), (158, 575, "A"), (178, 575, "5.00"),
             (37, 565, "AP"), (55, 565, "Future course"), (178, 565, "0.00"),
             (73, 217, "Regular"), (109, 217, "WGT"), (100, 246, "Advanced Placement"),
             (190, 246, "Post-Secondary"), (300, 246, "International Baccalaureate")]
    for i, mark in enumerate("ABCD"):
        y = 210 - 7.2 * i
        items.extend([(42, y, mark), (89, y, f"{4-i}.0"), (115, y, f"{5-i}.0")])
    return items


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.items = sample_page()
        self.courses = [
            {"level": "High School", "title": "Math", "earned": "10", "mark": "B+"},
            {"level": "High School", "title": "AP in title only", "earned": "5", "mark": "A"}]
        self.history = {"terms": [{"grade": "09", "name": "S1", "courses": self.courses}],
                        "gpas": [{"label": "Cum GPA", "score": "3.333"},
                                 {"label": "Weighted GPA - Ranked", "score": "4.000"}]}

    def read(self):
        with patch("transcript.PdfReader") as reader, patch("transcript._positions", return_value=self.items):
            reader.return_value.pages = [object()]
            match_transcript(b"%PDF-sample", self.history)

    def test_program_column_and_both_gpas_match(self):
        self.read()
        self.assertTrue(self.history.get("transcriptMatched"))
        self.assertEqual(self.courses[0]["weightCode"], "PS")
        self.assertNotIn("weightCode", self.courses[1])

    def test_no_partial_results_if_either_gpa_differs(self):
        for score in self.history["gpas"]:
            old = score["score"]
            score["score"] = "3.750"
            self.read()
            self.assertNotIn("transcriptMatched", self.history)
            self.assertNotIn("weightCode", self.courses[0])
            score["score"] = old

    def test_different_term_and_incomplete_scale_are_rejected(self):
        self.history["terms"][0]["name"] = "S2"
        self.read()
        self.assertNotIn("transcriptMatched", self.history)
        self.history["terms"][0]["name"] = "S1"
        self.items.pop()
        self.read()
        self.assertNotIn("transcriptMatched", self.history)
