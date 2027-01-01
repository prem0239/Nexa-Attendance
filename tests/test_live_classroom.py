"""Synthetic JPEGs and mocked face findings. No device, database or real student data."""

import base64
import json
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from src.pipelines import face_pipeline, live_classroom as live
from src.pipelines.face_matching import MAX_DISTANCE, Match
from src.pipelines.face_pipeline import Finding
from src.pipelines.photo_attendance import confirmed_logs


def student(sid, embedding):
    return {"student_id": sid, "name": f"Learner {sid}", "face_embedding": embedding}


ROSTER = [
    student(4, [0.1] * 128),
    student(7, [0.2] * 128),
    student(9, None),
    student(10, [0.2]),
]
PREFIX = "data:image/jpeg;base64,"


def frame(color="blue", *, size=(96, 64), kind="JPEG", comment=False):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format=kind)
    raw = buffer.getvalue()
    if comment:
        # A JPEG comment changes encoded bytes, leaving decoded pixels identical.
        raw = raw[:2] + b"\xff\xfe\x00\x06test" + raw[2:]
    return PREFIX + base64.b64encode(raw).decode("ascii")


def hit(sid, score=0.21, issue=""):
    return Finding((4, 4, 59, 59), Match("matched", sid, score), issue)


class LiveIndexTest(unittest.TestCase):
    def test_real_matcher_rejects_duplicate_claims_and_near_ties(self):
        # Drive the actual classroom matcher with synthetic vectors only.
        scan = live.LiveScan([student(4, [0.1] * 128), student(7, [0.14] * 128)])
        box = (0, 0, 48, 48)
        first = SimpleNamespace(vector=[0.1] * 128)
        midway = SimpleNamespace(vector=[0.12] * 128)
        with (
            patch.object(face_pipeline, "detect_faces", side_effect=[
                [box, (48, 0, 96, 48)], [box], [box], [box],
            ]),
            patch.object(face_pipeline, "extract_sample", side_effect=[
                first, first, midway, first, first,
            ]),
        ):
            scan.observe(frame("red"))
            scan.observe(frame("blue"))
            self.assertEqual(scan.stats["unclear"], 3)
            self.assertEqual(scan.stats["single"], 0)
            self.assertEqual(scan.observe(frame("green"))["single"], 1)
            self.assertEqual(scan.observe(frame("white"))["confirmed"], 1)
        self.assertEqual([r["Status"] for r in scan.rows()], ["Present", "Review"])


class LiveScanTest(unittest.TestCase):
    def setUp(self):
        self.scan = live.LiveScan(ROSTER, checkins=[4, 9])
        self.analyze = self.enterContext(patch.object(live, "analyze_class", return_value=[]))

    def test_two_distinct_votes_and_teacher_decision_required(self):
        self.assertEqual(self.scan.stats, {
            "frames": 0, "unique": 0, "confirmed": 0, "single": 0,
            "unresolved": 4, "detections": 0, "unclear": 0, "unknown": 0, "roster": 4,
        })
        self.analyze.side_effect = [[hit(4)], [hit(4, MAX_DISTANCE), hit(7)], [hit(4)]]
        self.assertEqual(self.scan.observe(frame())["single"], 1)
        first = self.scan.rows()
        self.assertTrue(all(row["Status"] == "Review" for row in first))
        self.assertIn("Checked in", first[0]["Source"])
        self.assertIn("one match", first[0]["Source"])
        self.scan.observe(frame("red"))
        self.scan.observe(frame("white"))
        rows = self.scan.rows()
        self.assertEqual([r["Status"] for r in rows], ["Present", "Review", "Review", "Review"])
        self.assertIn("1, 2, 3", rows[0]["Source"])
        self.assertIn("No face profile", rows[2]["Source"])
        self.assertIn("Invalid face profile", rows[3]["Source"])
        self.assertEqual([item["New suggestions"] for item in self.scan.history], [0, 1, 0])
        self.assertEqual(self.scan.stats["single"], 1)
        self.assertEqual(self.scan.stats["unresolved"], 3)
        with self.assertRaises(ValueError):
            confirmed_logs(rows, rows, 22)
        edited = [dict(row, Status="Late") for row in rows]
        self.assertEqual(len(confirmed_logs(rows, edited, 22)), 4)
        self.assertEqual(self.scan.rows(), rows)

    def test_exact_pixels_cannot_vote_twice_even_with_metadata_or_intervening_frame(self):
        self.analyze.side_effect = [[hit(4)], [], [hit(4)]]
        first, repeated = frame(), frame(comment=True)
        self.assertNotEqual(first, repeated)
        self.scan.observe(first)
        self.scan.observe(frame("green"))
        result = self.scan.observe(repeated)
        self.assertEqual(self.analyze.call_count, 2)
        self.assertEqual(result["frames"], 3)
        self.assertEqual(result["unique"], 2)
        self.assertEqual(result["detections"], 1)
        self.assertEqual(result["confirmed"], 0)
        self.assertTrue(self.scan.history[-1]["Repeated frame"])
        self.assertEqual(self.scan.history[-1]["Detections"], 0)
        self.assertEqual(self.scan.observe(frame("red"))["confirmed"], 1)

    def test_conflict_out_of_roster_weak_and_ambiguous_boxes_are_not_votes(self):
        self.analyze.return_value = [
            hit(4), hit(4), hit(7, MAX_DISTANCE + 0.01), hit(123), hit(9), hit(10),
            Finding((0, 0, 50, 50), Match("review", distance=0.30)),
            Finding((0, 0, 50, 50), Match("unknown")),
            Finding((0, 0, 50, 50), Match("quality"), "Too dark"),
        ]
        self.scan.observe(frame("red"))
        self.scan.observe(frame("green"))
        self.assertEqual(self.scan.stats, {
            "frames": 2, "unique": 2, "confirmed": 0, "single": 0,
            "unresolved": 4, "detections": 18, "unclear": 16, "unknown": 2, "roster": 4,
        })
        self.assertTrue(all(r["Status"] == "Review" for r in self.scan.rows()))

    def test_roster_requires_unique_ids_and_at_least_one_valid_profile(self):
        for students in ([], ROSTER[:1] * 2):
            with self.assertRaises(ValueError):
                live.LiveScan(students)
        with self.assertRaisesRegex(ValueError, "No usable face profiles"):
            live.LiveScan(ROSTER[2:])

    def test_malformed_wrong_format_and_wrong_dimensions_are_rejected_atomically(self):
        for url in (
            None, 42, "text", PREFIX, PREFIX + "not/base64!", frame()[:-12],
            frame(kind="PNG"), frame().replace("image/jpeg", "image/png"),
            frame(size=(1025, 64)), frame(size=(64, 1025)),
        ):
            with self.assertRaises(ValueError):
                self.scan.observe(url)
        self.analyze.assert_not_called()
        self.assertEqual(self.scan.history, [])
        self.scan.observe(frame(size=(1024, 80)))
        self.assertEqual(self.scan.stats["frames"], 1)

    def test_oversized_payload_rejected_before_decode_or_pixel_conversion(self):
        # One byte over the decoded limit still has the same encoded length.
        length = ((1024 * 1024 + 2) // 3) * 4
        with patch.object(live.base64, "b64decode") as decode:
            for encoded in ("A" * (length - 1) + "=", "A" * (length + 4)):
                with self.assertRaises(ValueError):
                    self.scan.observe(PREFIX + encoded)
            decode.assert_not_called()
        oversize = frame(size=(1025, 100))
        with patch.object(Image.Image, "convert") as convert:
            with self.assertRaises(ValueError):
                self.scan.observe(oversize)
            convert.assert_not_called()

    def test_failed_detection_does_not_consume_a_vote_or_leak_internals(self):
        self.analyze.side_effect = [[hit(4)], RuntimeError("private implementation details"), [hit(4)]]
        self.scan.observe(frame())
        before = self.scan.stats
        with self.assertRaises(ValueError) as failure:
            self.scan.observe(frame("red"))
        self.assertNotIn("private", str(failure.exception))
        self.assertEqual(self.scan.stats, before)
        self.assertEqual(self.scan.observe(frame("red"))["confirmed"], 1)
        with self.assertRaises(ValueError):
            self.analyze.call_args.args[0].getpixel((0, 0))

    def test_six_frame_cap_includes_replays_and_exports_are_aggregate_only(self):
        self.analyze.return_value = [hit(4)]
        self.assertEqual(live.MAX_FRAMES, 6)
        for _ in range(live.MAX_FRAMES):
            self.scan.observe(frame())
        self.assertEqual(self.analyze.call_count, 1)
        self.assertEqual(self.scan.stats["unique"], 1)
        self.assertEqual(self.scan.stats["confirmed"], 0)
        summary = json.dumps([self.scan.stats, self.scan.history])
        for field in ("Learner", "embedding", "data:image", "Name", "ID"):
            self.assertNotIn(field, summary)
        self.scan.history.clear()
        self.scan.stats["frames"] = 0
        self.scan.rows()[0]["Status"] = "Present"
        with self.assertRaisesRegex(ValueError, "Scan complete"):
            self.scan.observe(frame("red"))
        self.assertEqual(self.scan.rows()[0]["Status"], "Review")
        self.assertEqual(self.scan.stats["frames"], 6)
