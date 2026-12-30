"""Student portal regression tests. No camera or Supabase credentials required."""

import io
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest


class StudentAccessTest(unittest.TestCase):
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
        from src.pipelines import face_pipeline
        from src.screens import student_screen

        self.known = {"student_id": 1, "name": "Returning student"}
        self.new = {"student_id": 2, "name": "New student"}
        embeddings = [np.zeros(128)]
        self.enterContext(
            patch.object(
                face_pipeline,
                "get_trained_model",
                return_value={"clf": None, "X": embeddings, "y": [1]},
            )
        )
        self.enterContext(
            patch.multiple(
                student_screen,
                get_face_embeddings=Mock(return_value=embeddings),
                get_all_students=Mock(return_value=[self.known]),
                create_student=Mock(return_value=[self.new]),
                get_student_subjects=Mock(return_value=[]),
                get_student_attendance=Mock(return_value=[]),
                train_classifier=Mock(),
            )
        )
        self.create = student_screen.create_student
        self.scan = student_screen.get_face_embeddings
        image = io.BytesIO()
        Image.new("RGB", (4, 4)).save(image, format="JPEG")
        self.photo = ("test.jpg", image.getvalue(), "image/jpeg")
        self.app = AppTest.from_string(
            "from src.screens.student_screen import student_screen\nstudent_screen()"
        ).run()

    def choose(self, mode):
        self.app.segmented_control[0].set_value(mode).run()
        self.assertFalse(self.app.exception)

    def sign_up(self):
        self.choose("Sign up")
        self.app.text_input[0].set_value("  New student  ")
        self.app.camera_input[0].set_value(self.photo)
        self.app.form_submit_button[0].click().run()
        self.assertFalse(self.app.exception)

    def test_choices_before_camera(self):
        self.assertEqual(self.app.segmented_control[0].options, ["Sign in", "Sign up"])
        self.assertFalse(self.app.camera_input)
        self.choose("Sign up")
        self.assertEqual(self.app.text_input[0].label, "Full name")
        self.assertEqual(self.app.form_submit_button[0].label, "Create account")
        self.choose("Sign in")
        self.assertFalse(self.app.text_input)
        self.assertFalse(self.app.audio_input)
        self.assertEqual(len(self.app.camera_input), 1)

    def test_sign_in_existing_student(self):
        self.choose("Sign in")
        self.app.camera_input[0].set_value(self.photo).run()
        self.assertEqual(self.app.session_state["student_data"], self.known)
        self.create.assert_not_called()

    def test_sign_in_unknown_face_never_creates_a_profile(self):
        self.scan.return_value = [np.ones(128)]
        self.choose("Sign in")
        self.app.camera_input[0].set_value(self.photo).run()
        self.assertIn("Sign up", self.app.info[0].value)
        self.assertNotIn("student_data", self.app.session_state)
        self.create.assert_not_called()

    def test_registration_rejects_missing_fields_before_scanning(self):
        self.choose("Sign up")
        self.app.text_input[0].set_value("  ")
        self.app.form_submit_button[0].click().run()
        self.assertIn("name", self.app.warning[0].value)
        self.app.text_input[0].set_value("New student")
        self.app.form_submit_button[0].click().run()
        self.assertIn("photo", self.app.warning[0].value)
        self.scan.assert_not_called()
        self.create.assert_not_called()

    def test_registration_requires_exactly_one_face(self):
        self.scan.return_value = []
        self.sign_up()
        self.assertIn("No face", self.app.warning[0].value)
        self.scan.return_value = [np.ones(128), np.zeros(128)]
        self.app.form_submit_button[0].click().run()
        self.assertIn("only you", self.app.warning[0].value)
        self.create.assert_not_called()

    def test_registration_does_not_log_in_or_duplicate_known_face(self):
        self.sign_up()
        self.assertIn("Sign in", self.app.warning[0].value)
        self.assertNotIn("student_data", self.app.session_state)
        self.create.assert_not_called()

    def test_registration_with_one_new_face_and_no_voice(self):
        self.scan.return_value = [np.ones(128)]
        self.sign_up()
        self.create.assert_called_once_with(
            "New student", face_embedding=[1.0] * 128, voice_embedding=None
        )
        self.scan.assert_called_once()
        self.assertEqual(self.app.session_state["student_data"], self.new)
        self.assertEqual(self.app.session_state["user_role"], "student")
        self.assertTrue(self.app.session_state["is_logged_in"])
