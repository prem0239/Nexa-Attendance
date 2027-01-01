"""Exercise live scan scope and handoff independent of a camera or database."""

import sys
from importlib import import_module
from unittest import TestCase
from unittest.mock import Mock, patch


class Session(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


class ScanControllerTest(TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("src", "src.components", "src.database", "src.screens"):
            if name in sys.modules:
                cls.enterClassContext(patch.dict(vars(sys.modules[name])))
        cls.enterClassContext(patch.dict(sys.modules, {"src.database.config": Mock()}))
        cls.live = import_module("src.components.live_classroom")

    def setUp(self):
        self.ui = self.enterContext(patch.object(self.live, "st"))
        self.state = self.ui.session_state = Session(
            is_logged_in=True, teacher_data={"teacher_id": 7}, user_role="teacher",
            review_context=(22, None), current_teacher_tab="take_attendance",
        )
        self.get_roster = self.enterContext(patch.object(self.live, "get_face_roster"))
        self.scan_class = self.enterContext(patch.object(self.live, "LiveScan"))
        self.scan = self.scan_class.return_value
        self.scan.stats = dict(frames=0)
        self.dialog = self.enterContext(patch.object(self.live, "_dialog"))

    def test_camera_requires_teacher_own_context_and_closed_checkin(self):
        self.live._start(7, 23, None)
        self.live._start(8, 22, None)
        self.state.review_context = (22, "timed")
        self.live._start(7, 22, {"id": "timed", "open": True})
        self.state.user_role = "student"
        self.live._start(7, 22, {"id": "timed", "open": False})
        self.get_roster.assert_not_called()
        self.dialog.assert_not_called()

    def test_timed_review_keeps_save_id_and_removes_recognition_state(self):
        self.state.review_context = (22, "timed")
        self.live._start(7, 22, {"id": "timed", "open": False, "checkins": [2]})
        self.scan_class.assert_called_once_with(self.get_roster.return_value, [2])
        task = self.state.live_scan
        self.live._review(task["token"])
        self.assertNotIn("rows", task)
        self.scan.stats["frames"] = 1
        self.live._review(task["token"])
        self.assertIs(task["rows"], self.scan.rows.return_value)
        self.assertEqual(task["save_id"], "timed")
        self.assertNotIn("scan", task)
        self.live._sample(task["token"])
        self.scan.observe.assert_not_called()

    def test_event_order_replay_and_change_of_subject(self):
        self.live._start(7, 22, None)
        token = self.state.live_scan["token"]
        value = {"token": token, "image": "fixture", "sequence": 1}
        self.state[f"scan-{token}"] = {"sample": value}
        self.live._sample("prior-scan")
        for seq in (None, 0, True, 2, "1"):
            value["sequence"] = seq
            self.live._sample(token)
        value["sequence"] = 1
        value["token"] = "prior-scan"
        self.live._sample(token)
        self.scan.observe.assert_not_called()
        value["token"] = token
        self.live._sample(token)
        self.scan.stats["frames"] = 1
        self.live._sample(token)
        self.state.review_context = (23, None)
        value["sequence"] = 2
        self.live._sample(token)
        self.scan.observe.assert_called_once_with("fixture")
        self.assertNotIn("live_scan", self.state)

    def test_bad_frame_freezes_capture_without_exposing_payload(self):
        self.live._start(7, 22, None)
        task = self.state.live_scan
        token = task["token"]
        value = {"token": token, "sequence": 1, "image": "fixture"}
        self.scan.observe.side_effect = ValueError("private data")
        self.state[f"scan-{token}"] = {"sample": value}
        self.live._sample(token)
        self.assertTrue(task["error"])
        self.assertNotIn("private", task["error"])
        self.live._sample(token)
        self.scan.observe.assert_called_once()
        task["until"] = 0
        self.assertIsNone(self.live._active(token))
        self.assertNotIn("live_scan", self.state)
