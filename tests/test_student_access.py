"""Exercise the Streamlit student workflow without a live camera or database."""

import io
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

from src.pipelines.face_pipeline import Sample


def sample(x, tilt=0, turn=0, nod=0.5):
    vector = np.zeros(128)
    vector[:2] = [1, x]
    return Sample(vector, tilt, turn, nod)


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
        from src.screens import student_screen

        self.known = {"student_id": 1, "name": "Returning student"}
        self.new = {"student_id": 2, "name": "New student"}
        self.roster = [{**self.known, "face_embedding": sample(0).vector.tolist()}]
        self.scan = Mock(return_value=sample(0))
        self.create = Mock(return_value=[self.new])
        self.enterContext(
            patch.multiple(
                student_screen,
                scan_selfie=self.scan,
                get_face_roster=Mock(return_value=self.roster),
                create_student=self.create,
                get_student_subjects=Mock(return_value=[]),
                get_student_attendance=Mock(return_value=[]),
            )
        )
        image = io.BytesIO()
        Image.new("RGB", (4, 4)).save(image, format="JPEG")
        self.photo = ("test.jpg", image.getvalue(), "image/jpeg")
        self.app = AppTest.from_string(
            "from src.screens.student_screen import student_screen\nstudent_screen()",
            default_timeout=10,
        ).run()

    def choose(self, mode):
        self.app.segmented_control[0].set_value(mode).run()
        self.assertFalse(self.app.exception)
        if mode == "Sign up":
            self.app.text_input[0].set_value("  New student  ").run()

    def submit(self, frame=None):
        if frame is not None:
            self.scan.return_value = frame
        self.app.camera_input[0].set_value(self.photo)
        if self.app.form_submit_button:
            self.app.form_submit_button[0].click().run()
        else:
            self.app.run()
        self.assertFalse(self.app.exception)

    def click(self, label):
        next(btn for btn in self.app.button if btn.label == label).click().run()
        self.assertFalse(self.app.exception)

    def test_choices_before_camera(self):
        self.assertEqual(self.app.segmented_control[0].options, ["Sign in", "Sign up"])
        self.assertFalse(self.app.camera_input)
        self.choose("Sign up")
        self.assertEqual(self.app.text_input[0].label, "Full name")
        self.assertFalse(self.app.form_submit_button)
        self.assertFalse(self.app.file_uploader)
        self.assertFalse(self.app.radio)
        self.choose("Sign in")
        self.assertFalse(self.app.text_input)
        self.assertFalse(self.app.audio_input)
        self.assertEqual(len(self.app.camera_input), 1)

    def test_sign_in_existing_student(self):
        self.choose("Sign in")
        self.submit()
        self.scan.assert_called_once()
        self.assertFalse(self.app.camera_input)
        self.assertEqual(self.app.session_state["student_data"], self.known)
        self.assertNotIn("face_steps", self.app.session_state)
        self.create.assert_not_called()

    def test_sign_in_unknown_face_never_creates_a_profile(self):
        self.choose("Sign in")
        self.submit(sample(1))
        self.assertIn("Sign up", self.app.warning[0].value)
        self.assertNotIn("student_data", self.app.session_state)
        self.create.assert_not_called()

    def test_registration_rejects_missing_fields_before_scanning(self):
        self.choose("Sign up")
        self.app.text_input[0].set_value("  ").run()
        self.assertFalse(self.app.form_submit_button)
        self.submit()
        self.assertIn("name", self.app.warning[0].value)
        self.scan.assert_not_called()
        self.create.assert_not_called()

    def test_registration_requires_exactly_one_face(self):
        self.scan.side_effect = [ValueError("No face"), ValueError("only you")]
        self.choose("Sign up")
        self.submit()
        self.assertIn("No face", self.app.warning[0].value)
        self.submit()
        self.assertIn("only you", self.app.warning[0].value)
        self.create.assert_not_called()

    def test_registration_does_not_log_in_or_duplicate_known_face(self):
        self.choose("Sign up")
        self.submit()
        self.assertIn("Sign in", self.app.warning[0].value)
        self.assertNotIn("student_data", self.app.session_state)
        self.create.assert_not_called()

    def test_registration_three_poses_no_voice(self):
        self.choose("Sign up")
        for frame in [
            sample(1),
            sample(1.05, turn=0.2),
            sample(0.95, turn=-0.2),
        ]:
            self.submit(frame)
            self.create.assert_not_called()
        self.assert_ready_to_create()
        self.assertEqual(len(self.app.audio_input), 1)
        self.assertFalse(self.app.camera_input)
        self.create.assert_not_called()
        self.app.form_submit_button[0].click().run()
        self.assertFalse(self.app.exception)
        self.create.assert_called_once_with(
            "New student",
            face_embedding=sample(1).vector.tolist(),
            voice_embedding=None,
        )
        self.assertEqual(self.app.session_state["student_data"], self.new)
        self.assertEqual(self.app.session_state["user_role"], "student")
        self.assertTrue(self.app.session_state["is_logged_in"])

    def test_voice_error_keeps_photos_until_student_removes_recording(self):
        from src.screens import student_screen

        self.choose("Sign up")
        for frame in (
            sample(1), sample(1.05, turn=0.2), sample(0.95, turn=-0.2),
        ):
            self.submit(frame)
        with patch.object(student_screen, "get_voice_embedding", return_value=None) as embed:
            self.app.audio_input[0].set_value(("try.wav", b"RIFF", "audio/wav"))
            self.app.form_submit_button[0].click().run()
            self.assertFalse(self.app.exception)
            embed.assert_called_once_with(b"RIFF")
            self.create.assert_not_called()
            self.assertIn("remove it", self.app.warning[0].value)
            self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 3)
            self.app.audio_input[0].set_value(None)
            self.app.form_submit_button[0].click().run()
            self.assertFalse(self.app.exception)
            self.create.assert_called_once()
            self.assertIsNone(self.create.call_args.kwargs["voice_embedding"])
            self.assertEqual(self.scan.call_count, 3)

    def test_rejects_ambiguous_login_and_signup(self):
        self.roster.append({**self.new, "face_embedding": sample(0.3).vector})
        for mode in ("Sign in", "Sign up"):
            self.choose(mode)
            self.submit(sample(0.14))
            self.assertTrue(self.app.warning)
            self.assertNotIn("student_data", self.app.session_state)
        self.create.assert_not_called()

    def test_single_photo_requires_front_view_and_clear_match(self):
        self.choose("Sign in")
        self.assertFalse(self.app.file_uploader)
        for frame in [sample(0, tilt=17), sample(0, turn=0.25), sample(0.5)]:
            self.submit(frame)
            self.assertTrue(self.app.warning)
            self.assertIsNone(self.app.camera_input[0].value)
            self.assertNotIn("student_data", self.app.session_state)
        self.submit(sample(0.05))
        self.assertEqual(self.app.session_state["student_data"], self.known)

    def test_expired_registration_and_switching_modes_clear_progress(self):
        self.choose("Sign up")
        self.submit(sample(1))
        self.app.session_state["face_steps"]["expires"] = -1
        self.app.run()
        self.assertFalse(self.app.session_state["face_steps"]["samples"])
        self.submit(sample(1))
        self.choose("Sign in")
        self.assertFalse(self.app.session_state["face_steps"]["samples"])
        self.assertNotIn("student_data", self.app.session_state)
        self.submit(sample(0.1))
        self.assertEqual(self.app.session_state["student_data"], self.known)

    def test_one_photo_rejects_multiple_faces_and_retries(self):
        self.choose("Sign in")
        self.scan.side_effect = [ValueError("only you"), sample(0.03)]
        self.submit()
        self.assertIn("only you", self.app.warning[0].value)
        self.assertNotIn("student_data", self.app.session_state)
        self.submit()
        self.assertEqual(self.app.session_state["student_data"], self.known)

    def test_registration_rechecks_all_samples_against_fresh_roster(self):
        self.choose("Sign up")
        for frame in [
            sample(1),
            sample(1.05, turn=0.2),
            sample(0.95, turn=-0.2),
        ]:
            self.submit(frame)
        self.roster.append({**self.new, "face_embedding": sample(1.58).vector})
        self.app.form_submit_button[0].click().run()
        self.create.assert_not_called()
        self.assertIn("existing profile", self.app.warning[0].value)

    def assert_ready_to_create(self):
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.camera_input)
        self.assertFalse(self.app.file_uploader)
        self.assertFalse(self.app.radio)
        self.assertEqual(self.app.form_submit_button[0].label, "Create account")
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 3)
        self.create.assert_not_called()

    def test_two_uploads_in_a_row_keep_the_source_but_require_new_files(self):
        self.choose("Sign up")
        self.submit(sample(1))
        self.app.radio[0].set_value("Upload photo").run()
        old_key = self.app.file_uploader[0].key
        self.scan.return_value = sample(1.05, turn=-0.2)
        self.app.file_uploader[0].set_value(self.photo).run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.camera_input)
        self.assertEqual(self.app.radio[0].value, "Upload photo")
        self.assertNotEqual(self.app.file_uploader[0].key, old_key)
        self.assertEqual(self.scan.call_count, 2)
        self.assertFalse(self.app.form_submit_button)
        self.scan.return_value = sample(0.95, turn=0.2)
        self.app.file_uploader[0].set_value(self.photo).run()
        self.assert_ready_to_create()
        self.app.form_submit_button[0].click().run()
        self.assertFalse(self.app.exception)
        self.create.assert_called_once()
        self.assertEqual(self.app.session_state["student_data"], self.new)

    def test_old_four_photo_session_uses_the_first_three_views(self):
        self.reach_third_photo()
        self.app.session_state["face_steps"]["samples"].extend(
            [sample(0.95, turn=-0.2), sample(1.1, nod=0.4)]
        )
        self.app.run()
        self.assert_ready_to_create()
        self.app.form_submit_button[0].click().run()
        self.assertFalse(self.app.exception)
        self.create.assert_called_once_with(
            "New student", face_embedding=sample(1).vector.tolist(), voice_embedding=None
        )

    def reach_third_photo(self):
        self.choose("Sign up")
        self.submit(sample(1))
        self.submit(sample(1.05, turn=0.2))
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 2)
        self.assertIn("photo 2", self.app.camera_input[0].label)

    def test_third_camera_restart_keeps_first_two_and_resumes(self):
        self.reach_third_photo()
        key = self.app.camera_input[0].key
        self.click("Restart camera")
        self.assertNotEqual(self.app.camera_input[0].key, key)
        self.assertEqual(self.scan.call_count, 2)
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 2)
        self.submit(sample(0.95, turn=-0.2))
        self.assert_ready_to_create()
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 3)

    def test_third_wrong_side_and_center_clear_photo_without_reset(self):
        self.reach_third_photo()
        for frame, hint in [
            (sample(1.1, turn=0.19), "opposite"),
            (sample(1.09), "farther"),
        ]:
            key = self.app.camera_input[0].key
            self.submit(frame)
            self.assertIn(hint, self.app.warning[0].value)
            self.assertNotEqual(self.app.camera_input[0].key, key)
            self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 2)
            self.assertIsNone(self.app.camera_input[0].value)
        self.submit(sample(0.95, turn=-0.20))
        self.assertFalse(self.app.warning)
        self.assert_ready_to_create()

    def test_upload_third_photo_validates_person_and_finishes_registration(self):
        self.reach_third_photo()
        self.app.radio[0].set_value("Upload photo").run()
        self.assertFalse(self.app.camera_input)
        self.assertEqual(len(self.app.file_uploader), 1)
        self.scan.return_value = sample(2, turn=-0.20)
        self.app.file_uploader[0].set_value(self.photo).run()
        self.assertIn("agree", self.app.warning[0].value)
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 2)
        self.scan.return_value = sample(0.95, turn=-0.20)
        self.app.file_uploader[0].set_value(self.photo).run()
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.file_uploader)
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 3)
        self.assert_ready_to_create()
        self.create.assert_not_called()
        self.app.form_submit_button[0].click().run()
        self.assertFalse(self.app.exception)
        self.create.assert_called_once()
        self.assertEqual(self.app.session_state["student_data"], self.new)

    def test_back_one_pose_and_retry_from_other_side(self):
        self.reach_third_photo()
        self.click("Retake previous photo")
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 1)
        self.submit(sample(0.95, turn=-0.20))
        self.submit(sample(1.05, turn=0.20))
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 3)
        self.click("Start over")
        self.assertFalse(self.app.session_state["face_steps"]["samples"])
        self.create.assert_not_called()

    def test_invalid_file_on_third_photo_keeps_camera_available(self):
        self.reach_third_photo()
        self.app.radio[0].set_value("Upload photo").run()
        self.app.file_uploader[0].set_value(
            ("invalid.jpg", b"broken", "image/jpeg")
        ).run()
        self.assertIn("readable", self.app.warning[0].value)
        self.app.radio[0].set_value("Camera").run()
        self.assertTrue(self.app.camera_input)
        self.assertEqual(len(self.app.session_state["face_steps"]["samples"]), 2)
        self.assertEqual(self.scan.call_count, 2)
