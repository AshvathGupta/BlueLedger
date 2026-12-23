import unittest

from student_tools import student_area


class StudentToolsTests(unittest.TestCase):
    def test_attendance_selects_period_details(self):
        result = student_area("attendance", {"periodAttendance": {
            "totalTardies": [{"number": 1, "total": 2}],
            "absences": [{"absenceDate": "12/01/2026", "reason": "Tardy",
                          "periods": [{"number": "1", "course": "English", "name": "Tardy"}]}]}})
        self.assertEqual(result["totals"]["Tardies"], 2)
        self.assertEqual(result["entries"][0]["periods"][0]["course"], "English")

    def test_documents_and_schedule(self):
        docs = student_area("documents", {"studentDocuments": {"studentDocumentDatas": [
            {"documentGU": "abc-123", "documentType": "Report Card", "documentComment": "Term 1"}]}})
        self.assertEqual(docs["documents"][0]["id"], "abc-123")
        schedule = student_area("schedule", {"studentClassScheduleForAllTerms": {
            "studentClassScheduleForTerms": [{"thisTermIndexName": "Semester 1", "classLists": [
                {"courseTitle": "English", "period": "1"}]}]}})
        self.assertEqual(schedule["terms"][0]["classes"][0]["name"], "English")

    def test_mail_is_text_and_student_info_excludes_private_fields(self):
        mail = student_area("mail", {"pxpMessagesData": {"synergyMailMessageListingByStudents": [
            {"synergyMailMessageListings": [{"subject": "<b>Update</b>", "content": "Hello &amp; welcome"}]}]}})
        self.assertEqual(mail["messages"][0]["subject"], "Update")
        self.assertEqual(mail["messages"][0]["content"], "Hello & welcome")
        info = student_area("student", {"studentInfoDetailXML": {"formattedName": "Student", "address": "private"}})
        self.assertEqual(info["fields"], {"Name": "Student"})


if __name__ == "__main__":
    unittest.main()
