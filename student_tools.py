"""Select the fields used by the local student tools views."""

from html.parser import HTMLParser


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li", "br"):
            self.parts.append("\n")


def plain_text(value):
    if not isinstance(value, str):
        return ""
    parser = TextExtractor()
    parser.feed(value)
    return "".join(parser.parts).strip()


def rows(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def student_area(area, data):
    if area == "attendance":
        book = data.get("periodAttendance") or {}
        totals = {label: sum(int(x.get("total") or 0) for x in rows(book.get(key)))
                  for label, key in (("Excused", "totalExcused"), ("Unexcused", "totalUnexcused"),
                                     ("Tardies", "totalTardies"), ("Activities", "totalActivities"))}
        entries = []
        for x in rows(book.get("absences")):
            periods = [{"course": p.get("course") or p.get("courseName") or "",
                        "reason": p.get("name") or p.get("reason") or "",
                        "period": p.get("number") or p.get("period") or ""}
                       for p in rows(x.get("periods"))]
            entries.append({"date": x.get("absenceDate"), "reason": x.get("reason"),
                            "note": x.get("note"), "periods": periods})
        return {"totals": totals, "entries": entries}
    if area == "documents":
        book = data.get("studentDocuments") or {}
        return {"documents": [{"id": x.get("documentGU"), "type": x.get("documentType"),
                               "date": x.get("documentDate"), "name": x.get("documentComment") or x.get("documentFileName")}
                              for x in rows(book.get("studentDocumentDatas"))]}
    if area == "schedule":
        book = data.get("studentClassScheduleForAllTerms") or data.get("studentClassSchedule") or {}
        terms = []
        for t in rows(book.get("studentClassScheduleForTerms")):
            terms.append({"name": t.get("thisTermIndexName") or t.get("thisTermIndex"),
                          "start": t.get("beginDate"), "end": t.get("endDate"),
                          "classes": [{"period": c.get("period"), "name": c.get("courseTitle"),
                                       "teacher": c.get("teacher"), "room": c.get("roomName")}
                                      for c in rows(t.get("classLists"))]})
        if not terms and book.get("classLists") is not None:
            terms.append({"name": book.get("termIndexName"), "classes": [
                {"period": c.get("period"), "name": c.get("courseTitle"), "teacher": c.get("teacher"),
                 "room": c.get("roomName")} for c in rows(book.get("classLists"))]})
        return {"terms": terms}
    if area == "student":
        info = data.get("studentInfoDetailXML") or data.get("studentInfoXML") or {}
        return {"fields": {label: info.get(key) for label, key in (
            ("Name", "formattedName"), ("School", "currentSchool"), ("Grade", "grade"),
            ("Counselor", "counselorName"), ("Counselor email", "counselorEmail")) if info.get(key)}}
    if area == "mail":
        book = data.get("pxpMessagesData") or {}
        messages = rows(book.get("messageListings"))
        for group in rows(book.get("synergyMailMessageListingByStudents")):
            messages.extend(rows(group.get("synergyMailMessageListings")))
        return {"messages": [{"subject": plain_text(x.get("subjectNoHTML") or x.get("subject")) or "School message",
                              "date": x.get("beginDate"), "sender": plain_text(x.get("from")),
                              "content": plain_text(x.get("content")), "read": x.get("read")}
                             for x in messages]}
    return {}
