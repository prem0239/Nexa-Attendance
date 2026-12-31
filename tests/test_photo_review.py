import sys
import unittest
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from streamlit.testing.v1 import AppTest


class TeacherPhotoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(
            patch.dict(
                sys.modules,
                {"src.database.config": Mock(), "src.pipelines.voice_pipeline": Mock()},
            )
        )

    def test_subject_filter_and_server_capped_pages(self):
        from src.database import db

        with patch.object(db, "supabase") as database:
            query = database.table.return_value.select.return_value.eq.return_value
            query.order.return_value.range.return_value.execute.side_effect = [
                SimpleNamespace(data=[{"students": {"student_id": n}}], count=2)
                for n in [1, 2]
            ]
            self.assertEqual(
                db.get_face_roster(123), [{"student_id": 1}, {"student_id": 2}]
            )
            database.table.return_value.select.return_value.eq.assert_called_with(
                "subject_id", 123
            )
            query.order.return_value.range.assert_called_with(1, 500)

    def test_incomplete_roster_stops_analysis(self):
        from src.database import db

        with patch.object(db, "supabase") as database:
            query = database.table.return_value.select.return_value
            query.order.return_value.range.return_value.execute.return_value = (
                SimpleNamespace(data=[], count=1)
            )
            with self.assertRaises(ValueError):
                db.get_face_roster()

    def test_review_dialog_blocks_unconfirmed_save(self):
        teacher_screen = import_module("src.screens.teacher_screen")

        with patch.object(
            teacher_screen,
            "get_face_roster",
            return_value=[{"student_id": 1, "name": "Student", "face_embedding": None}],
        ) as roster:
            app = AppTest.from_string(
                "import streamlit as st\nfrom src.screens.teacher_screen import analyze_photos\nanalyze_photos(42)",
                default_timeout=10,
            )
            app.session_state["attendance_images"] = [Image.new("RGB", (320, 240))]
            app.run()
            self.assertFalse(app.exception)
            roster.assert_called_once_with(42)
            save = next(
                button for button in app.button if button.label == "Save attendance"
            )
            self.assertTrue(save.disabled)

    def test_corrected_attendance_saved_once(self):
        # AppTest imports the fully qualified module after each mock context.
        # A package attribute may still point at the previous test’s module.
        dialog = import_module("src.components.dialog_attendance_results")

        rows = [{"Name": "Student", "ID": 11, "Status": "Review", "Source": "—"}]
        corrected = [dict(rows[0], Status="Present")]
        with (
            patch.object(dialog, "create_attendance") as save,
            patch.object(dialog.st, "data_editor", return_value=corrected),
        ):
            app = AppTest.from_string(
                "import streamlit as st\n"
                "from src.components.dialog_attendance_results import attendance_result_dialog\n"
                "if st.session_state.attendance_images:\n"
                "    attendance_result_dialog(st.session_state.rows, [], 8)"
            )
            app.session_state["attendance_images"] = [Image.new("RGB", (320, 240))]
            app.session_state["rows"] = rows
            app.session_state["teacher_data"] = {"teacher_id": 7}
            app.run()
            button = next(
                button for button in app.button if button.label == "Save attendance"
            )
            self.assertFalse(button.disabled)
            button.click().run()
            self.assertFalse(app.exception)
            save.assert_called_once()
            self.assertEqual(save.call_args.kwargs["teacher_id"], 7)
            self.assertEqual(save.call_args.kwargs["mode"], "single")
            logs = save.call_args.args[0]
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0]["student_id"], 11)
            self.assertEqual(logs[0]["subject_id"], 8)
            self.assertTrue(logs[0]["is_present"])
            self.assertFalse(app.session_state["attendance_images"])
