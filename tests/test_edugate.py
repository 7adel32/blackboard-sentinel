import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import check_edugate
import cli


TIMETABLE_HTML = """
<html><body>
<form id="myForm" action="/ut/ui/student/student_schedule/index/studentScheduleIndex.faces">
  <input type="hidden" name="javax.faces.ViewState" value="vs1" />
  <table>
    <tr><td>Semester :</td><td>First Semester 2026/2027</td><td>Status :</td><td>Active</td></tr>
    <tr><td>Student ID :</td><td>400000001</td><td>Faculty :</td><td>Computing</td></tr>
    <tr><td>Student Name :</td><td>Test Student</td><td>Major name :</td><td>Artificial Intelligence</td></tr>
  </table>
  <table id="myForm:dataTbl">
    <thead>
      <tr>
        <th>Course Code</th><th>Course Name</th><th>Activity</th><th>Section</th>
        <th>Credit Hours</th><th>Day and Time</th><th>registration Date</th><th></th>
      </tr>
    </thead>
    <tbody>
      <tr class="ROW1">
        <td><center>CSC 601</center></td>
        <td><table><tr><td><span>Fundamentals of AI</span></td></tr></table></td>
        <td>Lecture</td>
        <td>231</td>
        <td>3</td>
        <td><table><tr><td>1</td><td>05:00 PM - 07:30 PM</td></tr></table></td>
        <td></td>
        <td>
          <a href="#" onclick="showToolTip(event,'0');return false;">Details
            <input type="hidden" name="myForm:dataTbl:0:instructor" value="Dr. Emad Alharbi" />
            <input type="hidden" name="myForm:dataTbl:0:section" value=" 1 3 @t 05:00 PM - 07:30 PM @r 1-4-1-17 @n 4 @t 09:00 AM - 10:30 AM @r Lab-2" />
          </a>
        </td>
      </tr>
    </tbody>
  </table>
  <table>
    <tr><td>Total Credit Hours :</td><td>12</td></tr>
    <tr><td>Student Remain Hours :</td><td>34</td></tr>
    <tr><td>Advisor :</td><td>Dr. Advisor</td></tr>
  </table>
</form>
</body></html>
"""

FINAL_EXAMS_HTML = """
<html><body>
<form id="j_id_id228" action="/ut/ui/student/final_exams/index/finalExamsIndex.faces">
  <table>
    <tr><td>Semester :</td><td>First Semester 2026/2027</td></tr>
  </table>
  <table>
    <thead>
      <tr>
        <th>Course Code</th><th>Course Name</th><th>Section</th>
        <th>Exam Date</th><th>Exam Day</th><th>Session</th><th>Time</th><th>Campus</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td>605 CSC</td><td>Advanced AI Programming</td><td>1</td>
        <td>11-07-1448</td><td>Sunday</td><td>d</td><td>16:30 - 18:30</td><td>Postgraduate - Male</td>
      </tr>
    </tbody>
  </table>
</form>
</body></html>
"""

COURSES_RESULTS_HTML = """
<html><body>
<form id="form1" action="/ut/ui/student/courses_results/index/coursesResultsIndex.faces">
  <select name="form1:termSel">
    <option value="481" selected="selected">First Semester 2026/2027</option>
    <option value="475">Summer Semester 2025/2026</option>
  </select>
  <table><tr><td>* The course's mark will not be displayed until the student fills out the Course evaluation form.</td></tr></table>
  <table>
    <thead><tr><th>Course Code</th><th>Course Name</th><th>Grade</th><th>Mark</th></tr></thead>
    <tbody>
      <tr><td>CSC 601</td><td>Fundamentals of AI</td><td>A+</td><td>98</td></tr>
      <tr><td>CSC 602</td><td>Computational Mathematics</td><td></td><td></td></tr>
    </tbody>
  </table>
</form>
</body></html>
"""

TRANSCRIPT_HTML = """
<html><body>
<form id="myForm" action="/ut/ui/student/student_transcript/index/studentTranscriptAllIndex.faces">
  <div><span>General Status</span><span>: Graduated</span></div>
  <table><tr><td>First Semester 2025/2026 (471)</td></tr></table>
  <table><tr><td>Major name : Computer Science</td><td>Plan Type : Major Plan</td><td>Probation Count : 0</td></tr></table>
  <table>
    <tr><th>Course Code</th><th>Course Name</th><th>Credit Hours</th><th>Mark</th><th>Grade</th></tr>
    <tr><td>CSC 1401</td><td>Artificial Intelligence</td><td>4</td><td>90</td><td>A</td></tr>
  </table>
  <table>
    <tr><th></th><th>Registered Hours</th><th>Passed Hours</th><th>Graded</th><th>Points</th><th>GPA</th></tr>
    <tr><td>Semester</td><td>16</td><td>16</td><td>16</td><td>78.25</td><td>4.89</td></tr>
    <tr><td>Cumulative</td><td>133</td><td>133</td><td>133</td><td>606.94</td><td>4.78</td></tr>
  </table>
  <table><tr><td>Second Semester 2024/2025 (462)</td></tr></table>
  <table><tr><td>Major name : Computer Science</td><td>Plan Type : Major Plan</td><td>Probation Count : 0</td></tr></table>
  <table>
    <tr><th>Course Code</th><th>Course Name</th><th>Credit Hours</th><th>Mark</th><th>Grade</th></tr>
    <tr><td>CIT 1305</td><td>Database Systems</td><td>4</td><td>98</td><td>A+</td></tr>
  </table>
  <table>
    <tr><th></th><th>Registered Hours</th><th>Passed Hours</th><th>Graded</th><th>Points</th><th>GPA</th></tr>
    <tr><td>Semester</td><td>19</td><td>19</td><td>19</td><td>94.25</td><td>4.96</td></tr>
    <tr><td>Cumulative</td><td>116</td><td>116</td><td>116</td><td>525.69</td><td>4.78</td></tr>
  </table>
</form>
</body></html>
"""

CALENDAR_HTML = """
<html><body>
<form id="j_id_id53" action="/ut/ui/guest/academic_calendar/index/academicCalendarIndex.faces">
  <select name="j_id_id53:select1">
    <option value="2">Bachelor</option>
    <option value="7" selected="selected">Master's</option>
  </select>
  <select name="j_id_id53:select2">
    <option value="481" selected="selected">First Semester 2026/2027</option>
  </select>
  <table><tr><td>Header</td></tr></table>
  <table><tr><td>Filter</td></tr></table>
  <table>
    <tr><td>Event</td><td>Start Date</td><td>End Date</td><td>???GST_CAL_STATUS???</td></tr>
    <tr><td>Gregorian Date</td><td>Hijrah Date</td><td>Gregorian Date</td><td>Hijrah Date</td></tr>
    <tr><td>Registration and Withdrawal</td></tr>
    <tr><td>Altering Timetable and Groups</td></tr>
    <tr><td>Entering Grades</td></tr>
  </table>
  <table><tr><td>06/08/2026</td></tr><tr><td>19/04/2026</td></tr><tr><td>21/12/2026</td></tr></table>
  <table><tr><td>23/02/1448</td></tr><tr><td>2/11/1447</td></tr><tr><td>12/07/1448</td></tr></table>
  <table><tr><td>06/09/2026</td></tr><tr><td>30/08/2026</td></tr><tr><td>04/01/2027</td></tr></table>
  <table><tr><td>24/03/1448</td></tr><tr><td>17/03/1448</td></tr><tr><td>26/07/1448</td></tr></table>
  <table><tr><td>???GST_CAL_STATUS_END???</td></tr><tr><td>???GST_CAL_STATUS_NOW???</td></tr><tr><td>???GST_CAL_STATUS_SOON???</td></tr></table>
</form>
</body></html>
"""


class TestEduGateParsers(unittest.TestCase):
    def test_parse_timetable_with_nested_tables_and_multi_slots(self):
        tt = check_edugate.parse_timetable(TIMETABLE_HTML)
        self.assertTrue(tt["available"])
        self.assertEqual(tt["semester"], "First Semester 2026/2027")
        self.assertEqual(tt["total_credit_hours"], 12)
        self.assertEqual(tt["remaining_hours"], 34)
        self.assertEqual(tt["advisor"], "Dr. Advisor")
        self.assertEqual(len(tt["courses"]), 1)
        c = tt["courses"][0]
        self.assertEqual(c["course_code"], "CSC 601")
        self.assertEqual(c["course_name"], "Fundamentals of AI")
        self.assertEqual(c["instructor"], "Dr. Emad Alharbi")
        self.assertEqual(len(c["slots"]), 2)
        self.assertEqual(c["slots"][0]["days"], ["Sunday", "Tuesday"])
        self.assertEqual(c["slots"][0]["start_time_24h"], "17:00")
        self.assertEqual(c["slots"][0]["end_time_24h"], "19:30")
        self.assertEqual(c["slots"][0]["room"], "1-4-1-17")
        self.assertEqual(c["slots"][1]["days"], ["Wednesday"])
        self.assertEqual(c["slots"][1]["start_time_24h"], "09:00")

    def test_parse_final_exams(self):
        ex = check_edugate.parse_final_exams(FINAL_EXAMS_HTML)
        self.assertTrue(ex["available"])
        self.assertEqual(len(ex["exams"]), 1)
        item = ex["exams"][0]
        self.assertEqual(item["course_code"], "605 CSC")
        self.assertEqual(item["exam_date_hijri"], "1448-07-11")
        self.assertEqual(item["start_time_24h"], "16:30")
        self.assertEqual(item["end_time_24h"], "18:30")
        self.assertEqual(item["campus"], "Postgraduate - Male")

    def test_parse_courses_results(self):
        res = check_edugate.parse_courses_results(COURSES_RESULTS_HTML)
        self.assertTrue(res["available"])
        self.assertEqual(res["term_code"], "481")
        self.assertEqual(len(res["available_terms"]), 2)
        self.assertIn("evaluation", res["notice"].lower())
        self.assertEqual(res["courses"][0]["grade"], "A+")
        self.assertEqual(res["courses"][0]["mark"], 98)
        self.assertIsNone(res["courses"][1]["grade"])

    def test_parse_transcript_multi_term(self):
        tr = check_edugate.parse_transcript(TRANSCRIPT_HTML)
        self.assertTrue(tr["available"])
        self.assertEqual(tr["general_status"], "Graduated")
        self.assertEqual(tr["terms_count"], 2)
        self.assertEqual(tr["latest_term"]["term_code"], "471")
        self.assertEqual(tr["latest_term"]["semester_summary"]["gpa"], 4.89)
        self.assertEqual(tr["latest_term"]["cumulative_summary"]["gpa"], 4.78)
        self.assertEqual(tr["terms"][1]["term_code"], "462")

    def test_parse_academic_calendar(self):
        cal = check_edugate.parse_academic_calendar(CALENDAR_HTML)
        self.assertTrue(cal["available"])
        self.assertEqual(cal["degree"], "Master's")
        self.assertEqual(cal["term_code"], "481")
        self.assertEqual(len(cal["all_events"]), 3)
        self.assertEqual(cal["all_events"][0]["start_date"], "2026-08-06")
        self.assertEqual(cal["all_events"][0]["end_date"], "2026-09-06")
        self.assertEqual(cal["all_events"][0]["status"], "ended")
        self.assertEqual(cal["all_events"][1]["status"], "active")
        self.assertEqual(cal["all_events"][2]["status"], "upcoming")
        self.assertEqual(len(cal["add_drop_events"]), 2)

    def test_parse_drop_add_page_ignores_volatile_viewstate_and_detects_real_change(self):
        closed_html_1 = """
        <html><body>
        <form id="myForm" action="/ut/ui/student/homeIndex.faces;jsessionid=AAA111">
          <input type="hidden" name="javax.faces.ViewState" value="1111111" />
          <table><tr><td>please contact your Deanship of Admission and Registration.</td></tr></table>
        </form></body></html>
        """
        closed_html_2 = """
        <html><body>
        <form id="myForm" action="/ut/ui/student/homeIndex.faces;jsessionid=BBB222">
          <input type="hidden" name="javax.faces.ViewState" value="9999999" />
          <table><tr><td>please contact your Deanship of Admission and Registration.</td></tr></table>
        </form></body></html>
        """
        open_html = """
        <html><body>
        <form id="myForm" action="/ut/ui/student/online_registration/index/onlineRegistrationIndex.faces">
          <input type="hidden" name="javax.faces.ViewState" value="3333333" />
          <table><tr><td>Add Course — Available Sections</td></tr></table>
        </form></body></html>
        """
        p1 = check_edugate.parse_drop_add_page("https://myut.ut.edu.sa/ut/ui/student/homeIndex.faces;jsessionid=AAA111", closed_html_1)
        p2 = check_edugate.parse_drop_add_page("https://myut.ut.edu.sa/ut/ui/student/homeIndex.faces;jsessionid=BBB222", closed_html_2)
        p3 = check_edugate.parse_drop_add_page("https://myut.ut.edu.sa/ut/ui/student/online_registration/index/onlineRegistrationIndex.faces", open_html)

        self.assertFalse(p1["is_open"])
        self.assertEqual(p1["content_hash"], p2["content_hash"])
        self.assertTrue(p3["is_open"])
        self.assertNotEqual(p1["content_hash"], p3["content_hash"])


class TestEduGateResilienceAndDiff(unittest.TestCase):
    def test_blank_white_page_retries_and_preserves_cache_on_failure(self):
        blank_resp = mock.MagicMock()
        blank_resp.geturl.return_value = "https://myut.ut.edu.sa/ut/init"
        blank_resp.read.return_value = b"<html><body>   </body></html>"

        fake_opener = mock.MagicMock()
        fake_opener.open.return_value = blank_resp

        with mock.patch("urllib.request.build_opener", return_value=fake_opener), \
             mock.patch("check_edugate.time.sleep"):
            client = check_edugate.EduGateClient("https://myut.ut.edu.sa", "400000001", "secret", retries=2)
            with self.assertRaises(check_edugate.EduGateTransientError):
                client.login()
            self.assertEqual(fake_opener.open.call_count, 2)

    def test_diff_engine_ignores_disappearing_pages_and_alerts_on_updates(self):
        prev = {
            "final_grades": {
                "available": True,
                "courses": [{"course_code": "CSC 601", "course_name": "AI", "grade": None, "mark": None}],
                "gpa": {"semester": 0, "cumulative": 0},
            },
            "final_exams": {"available": True, "exams": [{"course_code": "601 CSC", "section": "1", "exam_date_raw": "14-07-1448", "exam_day": "Wednesday", "session": "d", "time_raw": "16:30 - 18:30", "campus": "PG"}]},
            "timetable": {"available": True, "courses": [{"course_code": "CSC 601", "course_name": "AI", "section": "231", "instructor": "Dr. A", "slots": []}]},
            "drop_add_page": {"menu_available": True, "is_open": False, "page_path": "/ut/ui/student/homeIndex.faces", "messages": ["closed"], "content_hash": "abc"},
            "academic_calendar": {"available": True, "add_drop_events": [{"event": "Registration and Withdrawal", "start_date": "2026-08-06", "end_date": "2026-09-06", "status": "upcoming"}]},
            "announcements": {"available": True, "items": []},
        }
        # Disappearing pages (final_exams & timetable unavailable) must NOT produce false removal alerts
        curr_disappeared = {
            "final_grades": {
                "available": True,
                "courses": [{"course_code": "CSC 601", "course_name": "AI", "grade": "A+", "mark": 98}],
                "gpa": {"semester": 5.0, "cumulative": 5.0},
            },
            "final_exams": {"available": False, "exams": []},
            "timetable": {"available": False, "courses": []},
            "drop_add_page": {"menu_available": True, "is_open": True, "page_path": "/ut/ui/student/online_registration/index/onlineRegistrationIndex.faces", "messages": ["Add Course"], "content_hash": "xyz"},
            "academic_calendar": {"available": True, "add_drop_events": [{"event": "Registration and Withdrawal", "start_date": "2026-08-06", "end_date": "2026-09-06", "status": "active"}]},
            "announcements": {"available": True, "items": [{"id": "a1", "title": "Academic Calendar 1448", "body": "Calendar posted", "links": ["https://example.com/cal.pdf"], "images": ["https://myut.ut.edu.sa/ut/temp/cal.jpg"]}]},
        }

        # Initial seed returns no alerts
        self.assertEqual(check_edugate.diff_edugate_states({}, prev), [])

        alerts = check_edugate.diff_edugate_states(prev, curr_disappeared)
        types = {a["type"] for a in alerts}
        self.assertIn("final_grades", types)
        self.assertIn("gpa_updated", types)
        self.assertIn("drop_add_page_changed", types)
        self.assertIn("academic_calendar_add_drop", types)
        self.assertIn("announcements", types)
        self.assertNotIn("final_exams_changed", types)
        self.assertNotIn("timetable_changed", types)

        formatted = check_edugate.format_alerts_text(alerts)
        self.assertIn("CSC 601", formatted)
        self.assertIn("Drop-Add Courses Page Changed (OPEN)", formatted)
        self.assertIn("Academic Calendar 1448", formatted)

    def test_cli_cached_json_commands(self):
        sample_state = {
            "schema_version": 1,
            "portal_url": "https://myut.ut.edu.sa",
            "lang": "en",
            "updated_at": "2026-12-07T07:00:00Z",
            "timetable": check_edugate.parse_timetable(TIMETABLE_HTML),
            "final_exams": check_edugate.parse_final_exams(FINAL_EXAMS_HTML),
            "final_grades": check_edugate.parse_courses_results(COURSES_RESULTS_HTML),
            "transcript": check_edugate.parse_transcript(TRANSCRIPT_HTML),
            "academic_calendar": check_edugate.parse_academic_calendar(CALENDAR_HTML),
            "drop_add_page": {"menu_available": True, "is_open": False, "page_path": "/ut/ui/student/homeIndex.faces", "messages": ["closed"], "content_hash": "abc"},
            "announcements": {"available": True, "items": [{"id": "1", "title": "Notice", "body": "Body", "links": [], "images": []}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "edugate_state.json")
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(sample_state, f)
            with mock.patch.object(check_edugate, "STATE_FILE", state_path), \
                 mock.patch.object(check_edugate, "init_config"):
                for subcmd in ("timetable", "exams", "final-grades", "transcript", "calendar", "edugate-announcements"):
                    from io import StringIO
                    buf = StringIO()
                    with mock.patch("sys.stdout", buf):
                        rc = cli.main([subcmd, "--cached", "--json"])
                    self.assertEqual(rc, 0)
                    parsed = json.loads(buf.getvalue())
                    self.assertIsInstance(parsed, dict)


if __name__ == "__main__":
    unittest.main()
