"""Synthetic attendance decisions, in-memory workbooks and both Streamlit portals."""

import csv
import sys
import unittest
from datetime import date
from io import BytesIO, StringIO
from unittest.mock import Mock, patch

import httpx
from openpyxl import load_workbook
from postgrest import SyncPostgrestClient
from streamlit.testing.v1 import AppTest

from src.analytics import (
    counts,
    history,
    percentage,
    periods,
    plan,
    saved_entries,
    subject_totals,
    summaries,
)
from src.report_files import ROSTER_COLUMNS, csv_bytes, pdf_bytes, read_roster, workbook

STUDENT = {"name": "Asha", "student_id": 4}
TEACHER = {"name": "Teacher", "teacher_id": 6}
COURSE = {
    "name": "Algorithms",
    "subject_id": 22,
    "teacher_id": 6,
    "section": "A",
    "subject_code": "CS1",
    "total_classes": 2,
    "total_students": 2,
}
OTHER = {**COURSE, "name": "Database", "subject_id": 24, "subject_code": "CS2"}
PROFILE = {"enrollment_number": "001", "semester": 6, "department": "Data Science"}


def record(sid, session, time, status, subject=COURSE):
    return {
        "subject_id": subject["subject_id"],
        "subjects": subject,
        "student_id": sid,
        "students": {
            "name": "Asha" if sid == 4 else "Dev",
            "enrollment_number": f"00{sid}",
        },
        "session_id": session,
        "timestamp": time,
        "is_present": status != "Absent",
        "is_late": status == "Late",
    }


ROWS = [
    record(4, "one", "2026-12-27T19:00:00+00:00", "Late"),
    record(4, "two", "2026-12-28T05:00:00+00:00", "Absent"),
    record(4, None, "2027-01-03T19:00:00+00:00", "Present", OTHER),
    record(5, "one", "2026-12-27T19:00:00+00:00", "Present"),
    record(5, "two", "2026-12-28T05:00:00+00:00", "Present"),
]


class AnalyticsTest(unittest.TestCase):
    def test_calculator_minimum_and_allowance(self):
        self.assertEqual(plan(28, 40, 75).needed, 8)
        self.assertEqual(plan(36, 40, 75).allowed, 8)
        self.assertEqual(plan(0, 0, 100).needed, 1)
        self.assertIsNone(plan(39, 40, 100).needed)
        self.assertEqual(plan(40, 40, 100).allowed, 0)
        self.assertEqual(percentage(7499, 10000), "74.9%")
        self.assertEqual(percentage(0, 0), "—")
        for total in range(1, 31):
            for count in range(total + 1):
                for target in (1, 35, 66, 75, 80, 85, 99, 100):
                    result = plan(count, total, target)
                    if result.meets:
                        n = result.allowed
                        self.assertGreaterEqual(count * 100, (total + n) * target)
                        self.assertLess(count * 100, (total + n + 1) * target)
                    elif result.needed is not None:
                        n = result.needed
                        self.assertGreaterEqual((count + n) * 100, (total + n) * target)
                        self.assertLess((count + n - 1) * 100, (total + n - 1) * target)
                    else:
                        self.assertEqual(target, 100)
        for invalid in [(3, 2, 75), (-1, 2, 75), (1, 2, 0), (1, 2, 101)]:
            with self.assertRaises(ValueError):
                plan(*invalid)

    def test_local_dates_week_month_and_multiple_classes(self):
        from src.components.reports import calendar_html

        items = saved_entries(ROWS[:3], student=STUDENT)
        self.assertEqual(
            counts(items),
            {"Classes": 3, "Attended": 2, "Late": 1, "Absent": 1, "Rate": "66.6%"},
        )
        self.assertEqual(
            [e["Period"] for e in periods(items, "Weekly")],
            ["2026-12-28", "2027-01-04"],
        )
        self.assertEqual(periods(items, "Monthly")[1]["Period"], "2027-01-01")
        self.assertEqual(periods(items, "Daily")[0]["Classes"], 2)
        self.assertIn("A L", calendar_html(items, date(2026, 12, 1)))
        self.assertEqual(history(items, False)[-1]["Time"], "00:30:00")
        self.assertNotIn("Student", history(items, False)[0])
        self.assertNotIn("Enrollment", summaries(items, 75, False)[0])
        self.assertEqual(summaries(items, 75, False)[0]["Needed"], 2)

    def test_individual_shortage_and_pending_or_legacy_rows(self):
        rows = ROWS + [dict(ROWS[0], timestamp=None), dict(ROWS[1], is_present=None)]
        items = saved_entries(rows, teacher_id=6)
        self.assertEqual(len(items), 5)
        self.assertEqual(counts(items)["Rate"], "80%")
        result = summaries(items, 75, True)
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0]["Enrollment"], "004")
        self.assertEqual([r["Needed"] for r in result], [2, 0, 0])
        self.assertEqual(summaries(items, 100, True)[0]["Needed"], "Unreachable")
        self.assertEqual(history(items, True)[0]["Status"], "Present")
        # Two different classes can have identical timestamps.
        self.assertEqual(
            len(
                saved_entries(
                    [ROWS[0], dict(ROWS[0], session_id="other")], student=STUDENT
                )
            ),
            2,
        )

    def test_class_counts_are_not_multiplied_by_students(self):
        items = saved_entries(ROWS, teacher_id=6)
        summary = subject_totals(items)[0]
        self.assertEqual(
            (
                summary["Students"],
                summary["Classes"],
                summary["Records"],
                summary["Rate"],
            ),
            (2, 2, 4, "75%"),
        )
        self.assertEqual(periods(items, "Daily")[0]["Classes"], 2)
        self.assertEqual(periods(items, "Daily")[0]["Records"], 4)

    def test_scope_and_duplicate_guard(self):
        with self.assertRaises(ValueError):
            saved_entries(ROWS, student=STUDENT)
        with self.assertRaises(ValueError):
            saved_entries(ROWS, teacher_id=7)
        with self.assertRaises(ValueError):
            saved_entries(ROWS[:1] * 2, teacher_id=6)
        with self.assertRaises(ValueError):
            saved_entries(ROWS)

    def test_late_is_a_teacher_decision(self):
        from src.pipelines.photo_attendance import confirmed_logs

        row = dict(ID=7, Status="Review")
        self.assertEqual(
            confirmed_logs([row], [dict(row, Status="Late")], 11),
            [dict(student_id=7, subject_id=11, is_present=True, is_late=True)],
        )


class FileTest(unittest.TestCase):
    def test_literal_data_in_downloads(self):
        items = [
            {"Name": " =1+1", "Enrollment number": "0003", "Count": 4},
            {"Name": "કિરણ", "Enrollment number": "@unsafe", "Count": 0},
        ]
        csv_rows = list(csv.DictReader(StringIO(csv_bytes(items).decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0]["Name"], "'=1+1")
        self.assertEqual(csv_rows[1]["Name"], "કિરણ")
        self.assertEqual(csv_rows[1]["Enrollment number"], "'@unsafe")
        excel = workbook([("List", list(items[0]), items), ("Other", ["Name"], items)])
        book = load_workbook(BytesIO(excel))
        self.assertEqual(book.sheetnames, ["List", "Other"])
        self.assertEqual(book.active["A2"].data_type, "s")
        self.assertEqual(book.active["B2"].value, "0003")
        self.assertEqual(book.active["C2"].value, 4)
        self.assertEqual(book.active.freeze_panes, "A2")

    def test_pdf_register_and_summary_can_paginate(self):
        items = saved_entries(ROWS, teacher_id=6)
        for rows in [
            summaries(items, 75, True),
            history(items, True),
            periods(items, "Weekly"),
        ]:
            pdf = pdf_bytes(
                rows * 30,
                "Attendance · Summary",
                "Student · Example",
                "1 Dec 2026 - 31 Jan 2027",
                75,
            )
            self.assertTrue(pdf.startswith(b"%PDF"))
            self.assertGreater(pdf.count(b"/Type /Page"), 2)
            self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))

    def test_roster_preserves_zeros_and_rejects_entire_bad_batch(self):
        def file(rows):
            return workbook(
                [
                    (
                        "Roster",
                        ROSTER_COLUMNS,
                        [dict(zip(ROSTER_COLUMNS, r)) for r in rows],
                    )
                ]
            )

        self.assertEqual(
            read_roster(file([("Demo", "004a")]))[0]["Enrollment number"], "004A"
        )
        for rows in (
            [],
            [("A", "aa"), ("B", "AA")],
            [("abc", 123)],
            [("A", "@hi")],
            [("", "001")],
            [(str(i), str(i)) for i in range(301)],
        ):
            with self.assertRaises(ValueError):
                read_roster(file(rows))
        book = load_workbook(BytesIO(file([("Name", "001")])))
        book.active["A2"] = "=6+3"
        stream = BytesIO()
        book.save(stream)
        for payload in (stream.getvalue(), b"invalid", b"x" * 1048577):
            with self.assertRaises(ValueError):
                read_roster(payload)


class ReportsUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(
            patch.dict(
                sys.modules,
                {"src.database.config": Mock(), "src.pipelines.voice_pipeline": Mock()},
            )
        )

    def setUp(self):
        from src.database import db
        from src.screens import student_screen, teacher_screen

        from src import report_options

        self.enterContext(patch.object(report_options, "EXTENDED", True))
        self.db = db
        self.teacher = teacher_screen
        self.student = student_screen
        self.enterContext(
            patch.multiple(
                student_screen,
                get_student_attendance=Mock(return_value=ROWS[:3]),
                get_student_subjects=Mock(return_value=[{"subjects": COURSE}]),
                student_sessions=Mock(return_value={}),
            )
        )
        self.enterContext(
            patch.multiple(
                teacher_screen,
                get_attendance_for_teacher=Mock(return_value=ROWS),
                get_teacher_subjects=Mock(return_value=[COURSE]),
            )
        )

    def portal(self, role, tab):
        app = AppTest.from_string(
            f"from src.screens.{role}_screen import {role}_dashboard\n{role}_dashboard()",
            default_timeout=18,
        )
        app.session_state[f"{role}_data"] = STUDENT if role == "student" else TEACHER
        app.session_state[f"current_{role}_tab"] = tab
        app.run()
        self.assertFalse(app.exception)
        return app

    def click(self, app, label):
        next(b for b in app.button if b.label == label).click().run()
        self.assertFalse(app.exception)

    def test_student_reports_filters_and_switch_tabs(self):
        app = self.portal("student", "subjects")
        self.click(app, "Reports")
        self.assertEqual(len(app.get("download_button")), 3)
        self.assertEqual(len(app.dataframe[0].value), 2)
        self.assertNotIn("Student", app.dataframe[0].value)
        self.assertTrue(any("calendar" in s.value.lower() for s in app.subheader))
        app.radio[0].set_value("Monthly").run()
        app.selectbox(key="report-subject").set_value(22).run()
        self.assertFalse(app.exception)
        self.assertEqual(list(app.dataframe[0].value["Rate"]), ["50%"])
        app.number_input(key="report-target").set_value(100).run()
        self.assertEqual(list(app.dataframe[0].value["Needed"]), ["Unreachable"])
        self.click(app, "Calculator")
        self.assertTrue(any("next **1 class" in s.value for s in app.info))
        app.selectbox(key="plan-subject").set_value(22).run()
        self.assertTrue(any("next **2 classes" in s.value for s in app.info))

    def test_teacher_reports_search_shortage_and_date(self):
        app = self.portal("teacher", "reports")
        self.teacher.get_attendance_for_teacher.assert_called_with(6, details=True)
        self.assertEqual(len(app.dataframe[0].value), 3)
        menu = lambda label: next(w for w in app.selectbox if w.label == label)
        menu("Report").set_value("Shortage list").run()
        self.assertEqual(list(app.dataframe[0].value["Student"]), ["Asha (#4)"])
        menu("Student").set_value(5).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.get("download_button"))
        menu("Report").set_value("Class history").run()
        self.assertEqual(set(app.dataframe[0].value["Student"]), {"Dev (#5)"})
        app.date_input[0].set_value((date(2026, 12, 28),)).run()
        self.assertFalse(app.get("download_button"))
        app.date_input[0].set_value((date(2026, 12, 28), date(2026, 12, 28))).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe[0].value), 2)
        self.click(app, "Refresh reports")
        self.assertFalse(app.error)

    def test_single_day_and_empty_history(self):
        self.teacher.get_attendance_for_teacher.return_value = ROWS[:1]
        app = self.portal("teacher", "reports")
        self.assertEqual(len(app.dataframe[0].value), 1)
        self.student.get_student_attendance.return_value = []
        app = self.portal("student", "reports")
        self.assertFalse(app.get("download_button"))
        self.click(app, "Calculator")
        self.assertTrue(any("first class" in x.value for x in app.info))

    def test_public_calculator_40_and_28(self):
        app = AppTest.from_string(
            "from src.screens.home_screen import home_screen\nhome_screen()",
            default_timeout=15,
        ).run()
        self.click(app, "Attendance calculator")
        inputs = {n.label: n for n in app.number_input}
        inputs["Classes held"].set_value(40)
        inputs["Classes attended"].set_value(28)
        app.run()
        self.assertFalse(app.exception)
        self.assertIn("8 classes", app.info[0].value)
        next(n for n in app.number_input if n.label == "Classes attended").set_value(
            41
        ).run()
        self.assertIn("exceed", app.warning[0].value)

    @patch("src.report_options.EXTENDED", False)
    def test_standard_database_dashboards(self):
        student = self.portal("student", "subjects")
        self.assertNotIn("Profile", [b.label for b in student.button])
        self.click(student, "Reports")
        self.assertNotIn("Late", student.dataframe[0].value.columns)
        self.assertEqual(len(student.get("download_button")), 3)
        self.click(student, "Calculator")
        self.assertTrue(any("next **1 class" in s.value for s in student.info))
        teacher = self.portal("teacher", "manage_subjects")
        self.assertNotIn("Register from Excel", [b.label for b in teacher.button])
        self.click(teacher, "Reports")
        self.assertNotIn("Enrollment", teacher.dataframe[0].value.columns)
        self.assertEqual(len(teacher.get("download_button")), 3)

    @patch("src.report_options.EXTENDED", False)
    def test_standard_database_fields(self):
        columns = []

        def handle(request):
            fields = request.url.params["select"]
            columns.append(fields)
            self.assertNotIn("is_late", fields)
            self.assertNotIn("enrollment_number", fields)
            self.assertNotIn("embedding", fields)
            self.assertNotIn("*", fields)
            return httpx.Response(200, json=[], headers={"content-range": "*/0"})

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(handle)))
        with patch.object(
            self.db,
            "supabase",
            SyncPostgrestClient("https://example.test/", http_client=client),
        ):
            self.assertTrue(self.db.reports_available())
            self.assertEqual(self.db.get_student_attendance(4), [])
            self.assertEqual(self.db.get_attendance_for_teacher(6, details=True), [])
            self.assertEqual(self.db.get_saved_roll(6, 22, "session"), [])
        self.assertEqual(len(columns), 4)
        self.assertIn("students(name)", columns[2])

    def test_account_scope_and_profile(self):
        with (
            patch.object(self.db, "get_profile", return_value=PROFILE) as read,
            patch.object(self.db, "save_profile", return_value=True) as save,
        ):
            app = self.portal("student", "profile")
            read.assert_called_once_with(4)
            app.text_input[0].set_value(" 0a7 ")
            app.form_submit_button[0].click().run()
            self.assertFalse(app.exception)
            save.assert_called_once_with(4, "0A7", 6, "Data Science")
        self.student.get_student_attendance.return_value = ROWS
        app = self.portal("student", "reports")
        self.assertTrue(app.error)
        self.assertFalse(app.get("download_button"))

    def test_bulk_template_and_invitation(self):
        app = self.portal("teacher", "manage_subjects")
        self.click(app, "Register from Excel")
        sheet = workbook(
            [("Roster", ROSTER_COLUMNS, [{"Name": "Demo", "Enrollment number": "003"}])]
        )
        app.file_uploader[0].set_value(
            (
                "test.xlsx",
                sheet,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        ).run()
        with patch.object(
            self.db,
            "invite_students",
            return_value={"003": {"code": "abc", "expires_at": "2027-01-11T12:00:00Z"}},
        ) as add:
            self.click(app, "Create registration codes")
            add.assert_called_once_with(6, 22, ["003"])
            self.assertEqual(len(app.get("download_button")), 2)

    def test_private_invite_requires_match_and_cannot_fall_back_to_normal_join(self):
        from src.components import dialog_enroll

        code = "d0a77089-8c97-4559-80d7-b86e4e57f1bb"
        with (
            patch.object(dialog_enroll, "check_invitation", return_value=COURSE),
            patch.object(
                dialog_enroll, "accept_registration", return_value="invalid"
            ) as accept,
            patch.object(dialog_enroll, "join_subject") as join,
        ):
            app = AppTest.from_string(
                "from src.components.dialog_enroll import enroll_dialog\nenroll_dialog()"
            )
            app.session_state["student_data"] = STUDENT
            app.run()
            app.text_input[0].set_value("CS1")
            app.text_input[1].set_value(code)
            app.form_submit_button[0].click().run()
            self.assertFalse(app.exception)
            accept.assert_called_once_with(4, 22, code)
            join.assert_not_called()
            self.assertTrue(app.warning)

    def test_connection_probe_uses_no_real_log(self):
        def handle(request):
            self.assertEqual(request.url.params["id"], "is.null")
            self.assertIn("is_late", request.url.params["select"])
            self.assertEqual(request.method, "GET")
            return httpx.Response(200, json=[])

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(handle)))
        with patch.object(
            self.db,
            "supabase",
            SyncPostgrestClient("https://example.test/", http_client=client),
        ):
            self.assertTrue(self.db.reports_available())

    def test_request_filters_pagination_and_data_minimization(self):
        calls = []

        def handle(request):
            params = request.url.params
            calls.append(params)
            if request.method == "PATCH":
                return httpx.Response(200, json=[{"student_id": 4}])
            offset = int(params.get("offset", "0"))
            return httpx.Response(
                200,
                json=[{"id": offset + 1}],
                headers={"content-range": f"{offset}-{offset}/2"},
            )

        client = self.enterContext(httpx.Client(transport=httpx.MockTransport(handle)))
        with patch.object(
            self.db,
            "supabase",
            SyncPostgrestClient("https://example.test/", http_client=client),
        ):
            self.assertEqual(len(self.db.get_student_attendance(4)), 2)
            self.assertEqual(calls[-1]["student_id"], "eq.4")
            self.assertNotIn("students(", calls[-1]["select"])
            self.assertEqual(
                len(self.db.get_attendance_for_teacher(6, details=True)), 2
            )
            self.assertEqual(calls[-1]["subjects.teacher_id"], "eq.6")
            self.assertIn("subjects!inner", calls[-1]["select"])
            self.assertIn("is_late", calls[-1]["select"])
            self.assertTrue(self.db.save_profile(4, "ABC", 5, None))
            self.assertEqual(calls[-1]["student_id"], "eq.4")
            self.assertEqual(calls[-1]["select"], "student_id")
            self.assertFalse(
                any("embedding" in p["select"] or "*" in p["select"] for p in calls)
            )
