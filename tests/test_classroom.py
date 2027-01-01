"""Exercise the Streamlit controls and real PostgREST client without a network."""

import json
import sys
import unittest
from unittest.mock import Mock, patch

import httpx
from postgrest import SyncPostgrestClient
from streamlit.testing.v1 import AppTest

TOKEN = "a2599e40-6903-4f38-abf5-ab27f35bf9c0"
SUBJECT = {
    "name": "Computing",
    "subject_id": 22,
    "subject_code": "CS1",
    "section": "A",
    "total_students": 2,
}


class ClassroomTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(
            patch.dict(
                sys.modules,
                {
                    "src.database.config": Mock(),
                    "src.pipelines.voice_pipeline": Mock(),
                },
            )
        )

    def setUp(self):
        from src.database import classroom
        from src.screens import student_screen, teacher_screen

        self.db = classroom
        self.session = None
        self.calls = []
        self.result = "saved"
        client = self.enterContext(
            httpx.Client(transport=httpx.MockTransport(self.request))
        )
        self.enterContext(
            patch.object(
                classroom,
                "supabase",
                SyncPostgrestClient("https://example.test/", http_client=client),
            )
        )
        self.enterContext(
            patch.multiple(
                teacher_screen,
                get_teacher_subjects=Mock(return_value=[SUBJECT]),
                get_face_roster=Mock(
                    return_value=[
                        {"student_id": 4, "name": "A"},
                        {"student_id": 5, "name": "B"},
                    ]
                ),
            )
        )
        self.enterContext(
            patch.multiple(
                student_screen,
                get_student_subjects=Mock(return_value=[{"subjects": SUBJECT}]),
                get_student_attendance=Mock(return_value=[]),
            )
        )

    def request(self, request):
        name = request.url.path.removeprefix("/rpc/classroom_")
        params = json.loads(request.content)
        self.calls.append((name, params))
        if name == "review":
            return httpx.Response(200, json={"session": self.session})
        if name == "qr":
            if not self.session or params["p_session"] != TOKEN:
                return httpx.Response(200, json={"open": False})
            return httpx.Response(
                200, json={"open": True, "seconds": 30, "code": TOKEN}
            )
        if name in ("start", "start_verified"):
            self.session = {
                "verified": name == "start_verified",
                "radius_m": params.get("p_radius"),
                "open": True,
                "id": TOKEN,
                "checkins": [],
                "opened_at": "2026-12-31T05:00:00+00:00",
                "closes_at": "2026-12-31T05:10:00+00:00",
            }
            return httpx.Response(200, json="started")
        if name == "student":
            items = []
            if self.session:
                items.append(
                    {
                        **self.session,
                        "subject_id": 22,
                        "submitted": params["p_student"] in self.session["checkins"],
                    }
                )
            return httpx.Response(200, json={"sessions": items})
        if name in ("checkin", "checkin_verified"):
            self.session["checkins"].append(params["p_student"])
            return httpx.Response(200, json="submitted")
        if name == "close":
            self.session["open"] = False
            if params["p_cancel"]:
                self.session = None
                return httpx.Response(200, json="cancelled")
            return httpx.Response(200, json="closed_ok")
        if name == "save":
            return httpx.Response(200, json=self.result)
        raise AssertionError(request.url.path)

    def dashboard(self, role):
        app = AppTest.from_string(
            f"from src.screens.{role}_screen import {role}_dashboard\n{role}_dashboard()",
            default_timeout=15,
        )
        app.session_state[f"{role}_data"] = {
            f"{role}_id": 4 if role == "student" else 6,
            "name": "Demo",
        }
        app.run()
        self.assertFalse(app.exception)
        return app

    def button(self, app, label):
        return next(b for b in app.button if b.label == label)

    def click(self, app, label):
        self.button(app, label).click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)

    def test_connection_check_does_not_query_any_user(self):
        app = AppTest.from_string(
            "from src.components.header import portal_guide\nportal_guide()",
            default_timeout=15,
        ).run()
        self.click(app, "Check connection")
        self.assertIn("connected", app.success[0].value)
        self.assertEqual(
            self.calls,
            [
                ("review", {"p_teacher": None, "p_subject": None}),
                ("student", {"p_student": None}),
                ("qr", {"p_teacher": None, "p_session": None}),
            ],
        )

    def test_voice_retry_clears_previous_roll_and_blocks_failed_analysis(self):
        from importlib import import_module

        voice = import_module("src.components.dialog_voice_attendance")
        db = Mock()
        query = db.table.return_value.select.return_value.eq.return_value
        query.execute.return_value.data = [
            {"students": {"student_id": 4, "name": "A", "voice_embedding": [1]}},
            {"students": {"student_id": 5, "name": "B", "voice_embedding": None}},
        ]
        analyze = Mock(side_effect=[{4: 0.95}, None])
        with patch.multiple(voice, supabase=db, precess_bulk_audio=analyze):
            app = AppTest.from_string(
                "from src.components.dialog_voice_attendance import voice_attendance_dialog\n"
                "voice_attendance_dialog(22)"
            ).run()
            app.audio_input[0].set_value(("first.wav", b"first", "audio/wav")).run()
            self.click(app, "Analyze audio")
            self.assertEqual(list(app.dataframe[0].value.Status), ["Present", "Review"])
            self.assertTrue(self.button(app, "Save attendance").disabled)
            app.audio_input[0].set_value(("next.wav", b"second", "audio/wav")).run()
            self.assertFalse(app.dataframe)
            self.button(app, "Analyze audio").click().run()
            self.assertFalse(app.exception)
            self.assertIn("No attendance was saved", app.error[0].value)
            self.assertNotIn("Save attendance", [b.label for b in app.button])
            self.assertFalse(any(name == "save" for name, _ in self.calls))

    def test_two_portals_start_checkin_close_and_review(self):
        student = self.dashboard("student")
        self.assertNotIn("Mark present", [b.label for b in student.button])
        teacher = self.dashboard("teacher")
        teacher.toggle[0].set_value(False).run()
        self.click(teacher, "Start session")
        self.assertIn(
            ("start", {"p_subject": 22, "p_teacher": 6, "p_minutes": 10}), self.calls
        )
        self.assertTrue(self.button(teacher, "Review check-ins").disabled)
        self.assertNotIn("Record voices", [b.label for b in teacher.button])
        self.click(student, "Refresh sessions")
        self.assertTrue(any("10:40 AM IST" in c.value for c in student.caption))
        self.click(student, "Mark present")
        self.assertIn(("checkin", {"p_student": 4, "p_session": TOKEN}), self.calls)
        self.assertNotIn("Mark present", [b.label for b in student.button])
        self.assertIn("Waiting", student.success[0].value)
        self.click(teacher, "Refresh")
        self.assertTrue(any("1 of 2" in h.value for h in teacher.subheader))
        self.click(teacher, "Close check-in")
        self.assertFalse(self.button(teacher, "Review check-ins").disabled)
        self.click(teacher, "Review check-ins")
        self.assertTrue(self.button(teacher, "Save attendance").disabled)
        table = teacher.dataframe[0].value
        self.assertEqual(list(table.Status), ["Review", "Review"])
        self.assertEqual(list(table.Source), ["Checked in", "Manual review"])
        self.assertFalse(any(name == "save" for name, _ in self.calls))

    def test_closed_or_cancelled_never_offers_checkin(self):
        self.db.start_session(6, 22, 10)
        self.db.close_session(6, TOKEN)
        student = self.dashboard("student")
        self.assertTrue(any("Check-in closed" in c.value for c in student.caption))
        self.assertNotIn("Mark present", [b.label for b in student.button])
        self.db.close_session(6, TOKEN, cancel=True)
        self.click(student, "Refresh sessions")
        self.assertNotIn("Mark present", [b.label for b in student.button])

    def test_manual_save_only_sends_trusted_ids_and_boolean_decisions(self):
        from src.components import dialog_attendance_results as dialog

        rows = [{"Name": "A", "ID": 4, "Status": "Review", "Source": "Checked in"}]
        with patch.object(
            dialog.st, "data_editor", return_value=[dict(rows[0], Status="Present")]
        ):
            app = AppTest.from_string(
                "import streamlit as st\n"
                "from src.components.dialog_attendance_results import review_editor\n"
                "review_editor(st.session_state.rows,22,st.session_state.token,mode='timed')"
            )
            app.session_state["teacher_data"] = {"teacher_id": 6}
            app.session_state["token"] = TOKEN
            app.session_state["rows"] = rows
            app.run()
            self.click(app, "Save attendance")
        self.assertEqual(
            self.calls,
            [
                (
                    "save",
                    {
                        "p_teacher": 6,
                        "p_subject": 22,
                        "p_session": TOKEN,
                        "p_mode": "timed",
                        "p_revision": None,
                        "p_decisions": [{"student_id": 4, "is_present": True}],
                    },
                )
            ],
        )

    def test_record_edit_uses_original_roll_and_version(self):
        from src.screens import teacher_screen

        record = {
            "timestamp": "2026-12-31T04:00:00+00:00",
            "subjects": SUBJECT,
            "subject_id": 22,
            "student_id": 5,
            "session_id": TOKEN,
            "is_present": True,
        }
        row = {
            "student_id": 5,
            "students": {"name": "Former student"},
            "is_present": True,
            "attendance_sessions": {"revision": 2},
        }
        with patch.multiple(
            teacher_screen,
            get_attendance_for_teacher=Mock(return_value=[record]),
            get_saved_roll=Mock(return_value=[row]),
        ):
            app = self.dashboard("teacher")
            self.click(app, "Records")
            self.click(app, "Correct attendance")
            self.assertIn("Former student", list(app.dataframe[-1].value.Name))
            teacher_screen.get_saved_roll.assert_called_once_with(6, 22, TOKEN)
        self.result = "stale"
        with self.assertRaisesRegex(self.db.ClassroomError, "updated"):
            self.db.create_attendance(
                [record], teacher_id=6, session_id=TOKEN, mode="edit", revision=2
            )
        self.assertEqual(self.calls[-1][1]["p_revision"], 2)

    def test_missing_and_mixed_subjects_fail_before_write(self):
        for logs in [[], [{"subject_id": 1}, {"subject_id": 2}]]:
            with self.assertRaises(self.db.ClassroomError):
                self.db.create_attendance(
                    logs, teacher_id=6, session_id=TOKEN, mode="single"
                )
        self.assertFalse(self.calls)

    def test_verified_session_motion_before_qr_and_one_submission(self):
        from src.components import verification

        teacher = self.dashboard("teacher")
        self.assertTrue(teacher.toggle[0].value)
        self.assertFalse(teacher.toggle[1].value)
        self.click(teacher, "Start session")
        self.assertTrue(self.session["verified"])
        self.assertIsNone(self.session["radius_m"])
        self.assertIn(("qr", {"p_teacher": 6, "p_session": TOKEN}), self.calls)
        self.assertTrue(any("30 seconds" in c.value for c in teacher.caption))
        student = self.dashboard("student")
        with (
            patch.object(verification, "capture", return_value=None) as camera,
            patch.object(verification, "verify_motion") as face,
            patch.object(verification, "get_face_roster", return_value=[]) as roster,
        ):
            self.click(student, "Mark present")
            self.assertEqual(camera.call_args.args[0], "motion")
            self.assertFalse(self.session["checkins"])
            self.assertNotIn("frames", student.session_state["class_check"])
            student.session_state["class_check"]["until"] -= 8
            camera.side_effect = [{"frames": ["a", "b", "c", "d"]}, None]
            student.run()
            self.assertFalse(student.exception)
            self.assertEqual(camera.call_args.args[0], "qr")
            self.assertFalse(self.session["checkins"])
            face.assert_called_once()
            self.assertEqual(face.call_args.args[2], 4)
            roster.assert_called_once_with(22)
            camera.side_effect = [{"code": "NEXA3:" + TOKEN.replace("-", "").upper()}]
            student.run()
            self.assertFalse(student.exception)
        self.assertNotIn("class_check", student.session_state)
        self.assertEqual(self.session["checkins"], [4])
        self.assertIn(
            (
                "checkin_verified",
                {
                    "p_student": 4,
                    "p_session": TOKEN,
                    "p_code": TOKEN,
                    "p_accuracy": None,
                    "p_lat": None,
                    "p_lon": None,
                },
            ),
            self.calls,
        )
        self.assertIn("Waiting", student.success[0].value)

    def test_verified_failure_stays_at_camera_and_expiry_clears(self):
        from src.components import verification

        self.db.start_verified(6, 22, 10)
        student = self.dashboard("student")
        with (
            patch.object(verification, "capture", side_effect=[{"frames": []}, None]),
            patch.object(verification, "get_face_roster", return_value=[]),
        ):
            self.click(student, "Mark present")
            self.assertEqual(student.session_state["class_check"]["stage"], "motion")
            self.assertEqual(student.session_state["class_check"]["attempt"], 1)
            student.session_state["class_check"]["until"] = -1
            student.run()
        self.assertNotIn("class_check", student.session_state)
        self.assertFalse(self.session["checkins"])

    def test_geofence_cannot_start_without_location(self):
        from src.components import classroom

        teacher = self.dashboard("teacher")
        with patch.object(classroom, "capture", return_value=None) as gps:
            teacher.toggle[1].set_value(True).run()
            self.assertNotIn("Start session", [btn.label for btn in teacher.button])
            self.assertIsNone(self.session)
            gps.return_value = {
                "location": {"accuracy": 2, "age": 3, "lat": 22, "lon": 72}
            }
            teacher.run()
        self.assertFalse(teacher.exception)
        self.assertEqual(self.session["radius_m"], 100)
        self.assertIn(
            (
                "start_verified",
                {
                    "p_teacher": 6,
                    "p_subject": 22,
                    "p_minutes": 10,
                    "p_radius": 100,
                    "p_lat": 22,
                    "p_lon": 72,
                    "p_accuracy": 2,
                },
            ),
            self.calls,
        )

    def test_unmounted_or_closed_session_clears_pending_face_check(self):
        self.db.start_verified(6, 22, 10)
        student = self.dashboard("student")
        self.click(student, "Mark present")
        self.assertIn("class_check", student.session_state)
        self.session["open"] = False
        student.run()
        self.assertFalse(student.exception)
        self.assertNotIn("class_check", student.session_state)
        self.assertFalse(self.session["checkins"])
