"""Exercise both signed-in dashboards without credentials, a camera or a server."""

import sys
import unittest
from datetime import date
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest


def decision(student, subject, day, status):
    return {
        "timestamp": f"2026-12-{day:02d}T09:30:00+05:30",
        "session_id": f"class-{subject}-{day}",
        "student_id": student,
        "students": {
            "name": {4: "Mira", 5: "Arun"}[student],
            "enrollment_number": f"private-{student}",
        },
        "subject_id": subject,
        "subjects": {
            "teacher_id": 6,
            "name": {22: "Algorithms", 23: "Networks"}[subject],
            "subject_code": f"CS{subject}",
        },
        "is_present": status != "Absent",
        "is_late": status == "Late",
    }


class AssistantUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Restore parent-package attributes as well as sys.modules. Otherwise
        # later test classes can receive a child module bound to our mock DB.
        for name in ("src", "src.components", "src.database", "src.screens"):
            if name in sys.modules:
                cls.enterClassContext(patch.dict(vars(sys.modules[name])))
        cls.enterClassContext(
            patch.dict(
                sys.modules,
                {"src.database.config": Mock(), "src.pipelines.voice_pipeline": Mock()},
            )
        )

    def setUp(self):
        self.rows = [
            decision(4, 22, 1, "Late"),
            decision(4, 22, 2, "Absent"),
            decision(4, 22, 3, "Present"),
            decision(4, 23, 4, "Present"),
        ]
        self.others = [decision(5, 22, day, "Present") for day in (1, 2, 3)]
        self.student_read = self.enterContext(
            patch(
                "src.screens.student_screen.get_student_attendance",
                return_value=self.rows,
            )
        )
        self.teacher_read = self.enterContext(
            patch(
                "src.screens.teacher_screen.get_attendance_for_teacher",
                return_value=self.rows + self.others,
            )
        )
        self.backend = Mock()
        for name in ("src.database.db", "src.database.classroom"):
            self.enterContext(patch.object(import_module(name), "supabase", self.backend))

    def portal(self, role, tab="assistant"):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20)
        app.session_state["login_type"] = role
        app.session_state["user_role"] = role
        app.session_state["is_logged_in"] = True
        app.session_state[f"{role}_data"] = (
            {"student_id": 4, "name": "Mira"}
            if role == "student"
            else {"teacher_id": 6, "name": "Instructor"}
        )
        app.session_state[f"current_{role}_tab"] = tab
        app.run()
        self.assertFalse(app.exception)
        return app

    def click(self, app, label):
        next(item for item in app.button if item.label == label).click().run()
        self.assertFalse(app.exception)

    def ask(self, app, question):
        next(w for w in app.text_input if w.label == "Ask a question").set_value(question)
        next(w for w in app.form_submit_button if w.label == "Ask").click().run()
        self.assertFalse(app.exception)

    def test_student_navigation_scope_and_target(self):
        app = self.portal("student", "reports")
        self.click(app, "Assistant")
        self.student_read.assert_called_with(4)
        self.teacher_read.assert_not_called()
        self.assertNotIn("Student", [w.label for w in app.selectbox])
        self.assertNotIn("Draft reminders", [w.label for w in app.button])
        next(w for w in app.selectbox if w.label == "Subject").set_value(22).run()
        self.ask(app, "How many classes do I need?")
        self.assertIn("Attendance plan", [h.value for h in app.subheader])
        table = app.dataframe[0].value
        self.assertEqual(list(table["Rate"]), ["66.6%"])
        self.assertEqual(list(table["Needed"].astype(str)), ["1"])
        self.assertNotIn("Student", table)
        next(w for w in app.number_input if w.label == "Target (%)").set_value(80).run()
        self.click(app, "How many classes do I need?")
        self.assertEqual(list(app.dataframe[0].value["Needed"].astype(str)), ["2"])
        self.ask(app, "Draft reminders")
        self.assertIn("Teacher tool", [h.value for h in app.subheader])
        self.assertFalse(app.get("code"))
        self.assertFalse(self.backend.mock_calls)

    def test_subject_choices_and_answer_rows_hide_private_join_codes(self):
        for role in ("student", "teacher"):
            with self.subTest(role=role):
                app = self.portal(role)
                subjects = next(w for w in app.selectbox if w.label == "Subject")
                labels = {"Algorithms (#22)", "Networks (#23)"}
                self.assertEqual(set(subjects.options), labels | {"All subjects"})
                table = app.dataframe[0].value
                self.assertEqual(set(table["Subject"]), labels)
                self.assertNotIn("CS22", table.to_csv())
                self.assertNotIn("CS23", table.to_csv())

    def test_question_override_expires_when_default_target_changes(self):
        app = self.portal("teacher")
        self.ask(app, "Who is below 80%?")
        self.assertEqual(list(app.dataframe[0].value["Target"]), ["80%"])
        self.click(app, "Refresh attendance")
        self.assertEqual(list(app.dataframe[0].value["Target"]), ["80%"])
        goal = next(w for w in app.number_input if w.label == "Target (%)")
        goal.set_value(90).run()
        self.assertFalse(app.exception)
        self.assertIn("Attendance overview", [h.value for h in app.subheader])
        self.assertEqual(set(app.dataframe[0].value["Target"]), {"90%"})

    def test_returning_from_reports_does_not_replay_a_private_draft(self):
        app = self.portal("teacher")
        next(w for w in app.selectbox if w.label == "Student").set_value(4).run()
        self.click(app, "Draft reminders")
        self.assertTrue(app.get("code"))
        self.click(app, "Reports")
        self.click(app, "Assistant")
        self.assertIn("Attendance overview", [h.value for h in app.subheader])
        self.assertFalse(app.get("code"))
        self.assertNotIn("Preview draft", [w.label for w in app.selectbox])

    def test_draft_recipient_survives_reorder_but_never_falls_back_to_another(self):
        extra = [decision(5, 22, day, "Absent") for day in (1, 2, 3)]
        self.teacher_read.return_value = self.rows + extra
        app = self.portal("teacher")
        self.click(app, "Draft reminders")
        picker = next(w for w in app.selectbox if w.label == "Preview draft")
        self.assertIsNone(picker.value)
        self.assertFalse(app.get("code"))
        recipient = "Arun (#5) · Algorithms (#22)"
        self.assertIn(recipient, picker.options)
        picker.set_value(recipient).run()
        self.assertFalse(app.exception)
        self.assertIn("Hello Arun", str(app.get("code")[0].proto))

        # Same rolls in a different order can move Arun to a different row.
        self.teacher_read.return_value = extra + self.rows
        self.click(app, "Refresh attendance")
        self.assertIn("Hello Arun", str(app.get("code")[0].proto))

        # Arun now meets the target. Do not auto-open Mira's draft instead.
        self.teacher_read.return_value = self.rows + self.others
        self.click(app, "Refresh attendance")
        picker = next(w for w in app.selectbox if w.label == "Preview draft")
        self.assertIsNone(picker.value)
        self.assertNotIn(recipient, picker.options)
        self.assertFalse(app.get("code"))

    def test_teacher_filter_draft_and_sign_out(self):
        app = self.portal("teacher")
        self.teacher_read.assert_called_with(6, details=True)
        self.student_read.assert_not_called()
        self.click(app, "Who is below target?")
        rows = app.dataframe[0].value
        self.assertEqual(len(rows), 1)
        self.assertIn("Mira", rows.iloc[0]["Student"])
        self.assertNotIn("private-", rows.to_csv())
        self.click(app, "Draft reminders")
        self.assertEqual(len(app.get("code")), 1)
        draft = str(app.get("code")[0].proto)
        self.assertIn("Mira", draft)
        self.assertNotIn("private-", draft)
        self.assertNotIn("CS22", draft)
        self.assertNotIn("(#22)", draft)
        self.assertFalse(any(w.label.startswith("Send") for w in app.button))
        next(w for w in app.selectbox if w.label == "Student").set_value(5).run()
        self.assertFalse(app.exception)
        self.assertIn("Attendance overview", [h.value for h in app.subheader])
        self.assertFalse(app.get("code"))
        self.click(app, "Draft reminders")
        self.assertFalse(app.get("code"))
        self.assertFalse(self.backend.mock_calls)
        # A previous portal's identity must never survive a shared-device sign-out.
        app.session_state["student_data"] = {"student_id": 4, "name": "Mira"}
        app.session_state["assistant-test"] = "private"
        self.click(app, "Sign out")
        self.assertNotIn("assistant-test", app.session_state)
        self.assertNotIn("teacher_data", app.session_state)
        self.assertNotIn("student_data", app.session_state)
        self.assertNotIn("user_role", app.session_state)

    def test_date_filter_recalculates_and_partial_range_hides_download(self):
        app = self.portal("student")
        self.click(app, "Weekly trend")
        start = date(2026, 12, 1)
        app.date_input[0].set_value((start, start)).run()
        self.assertFalse(app.exception)
        self.assertEqual(list(app.dataframe[0].value["Rate"]), ["100%"])
        self.assertEqual(len(app.get("download_button")), 1)
        app.date_input[0].set_value((start,)).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.dataframe)
        self.assertFalse(app.get("download_button"))

    def test_mixed_accounts_are_rejected_before_answering(self):
        self.student_read.return_value = self.rows + self.others
        self.others[0]["subjects"]["teacher_id"] = 7
        for role in ("student", "teacher"):
            with self.subTest(role=role):
                app = self.portal(role)
                self.assertTrue(app.error)
                self.assertFalse(app.text_input)
                self.assertFalse(app.dataframe)
                self.assertFalse(app.get("code"))

    def test_no_history_and_failed_refresh_expose_no_stale_answers(self):
        self.student_read.return_value = []
        empty = self.portal("student")
        self.assertFalse(empty.dataframe)
        self.assertFalse(empty.text_input)
        self.assertFalse(empty.error)
        app = self.portal("teacher")
        self.click(app, "Draft reminders")
        self.assertTrue(app.get("code"))
        self.teacher_read.side_effect = RuntimeError("example private backend detail")
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(app.error)
        self.assertNotIn("private backend", app.error[0].value)
        self.assertFalse(app.get("code"))
        self.assertFalse(app.dataframe)
