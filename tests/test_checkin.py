"""Fictional motion samples and real QR encode/decode checks."""

import base64
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

import numpy as np
from PIL import Image, ImageOps

from src.pipelines import checkin
from src.pipelines.face_pipeline import Sample


def frame(image):
    data = BytesIO()
    image.convert("RGB").save(data, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode()


def view(turn=0, mouth=0.025, position=0):
    vec = np.zeros(128)
    vec[:2] = [1, position]
    return Sample(vec, 0, turn, 0.5, mouth)


class CheckinTest(TestCase):
    def verify(self, samples, steps=("center", "left", "open", "center"), student_id=4):
        roster = [
            {"student_id": 4, "face_embedding": view().vector},
            {"student_id": 6, "face_embedding": view(position=1.1).vector},
        ]
        with (
            patch.object(checkin, "camera_frame"),
            patch.object(checkin, "scan_selfie", side_effect=samples),
        ):
            checkin.verify_motion(["A", "B", "C", "D"], steps, student_id, roster)

    def test_two_directions_and_both_orders(self):
        self.verify([view(), view(0.2), view(mouth=0.2), view()])
        self.verify(
            [view(), view(mouth=0.18), view(-0.18), view()],
            ("center", "open", "right", "center"),
        )

    def test_rejects_static_frames_and_wrong_action(self):
        for samples in [
            [view()] * 4,
            [view(), view(-0.2), view(mouth=0.2), view()],
            [view(), view(0.2), view(), view()],
            [view(), view(0.2), view(mouth=0.2), view(mouth=0.22)],
        ]:
            with self.assertRaises(ValueError):
                self.verify(samples)
        with self.assertRaises(ValueError):
            checkin.verify_motion(["A", "B", "C", "A"], checkin.challenge(), 4, [])

    def test_rejects_changed_or_wrong_identity(self):
        with self.assertRaises(ValueError):
            self.verify([view(), view(0.2), view(mouth=0.2, position=1.1), view()])
        with self.assertRaises(ValueError):
            self.verify([view(), view(0.2), view(mouth=0.2), view()], student_id=6)
        with self.assertRaises(ValueError):
            self.verify([view(), view(0.2), view(mouth=0.2), view()], student_id=3)

    def test_scan_real_qr_and_mirrored_view(self):
        # Printed patterns that previously failed on clean JPEG frames.
        for token in (
            UUID("0bfcf90c-b295-42cd-8ba0-cfeaa9a505de"),
            UUID("a686c9c7-ea43-4f57-bc07-1fa232607014"),
            UUID("db7fe13c-ae54-4b7f-9cd6-7bf09e81ef6a"),
            uuid4(),
        ):
            im = Image.open(BytesIO(checkin.make_qr(str(token))))
            for image in [im, ImageOps.mirror(im), im.rotate(90)]:
                self.assertEqual(checkin.read_code({"frame": frame(image)}), str(token))
        self.assertEqual(
            checkin.read_code({"code": "NEXA3:" + token.hex.upper()}), str(token)
        )

    def test_rejects_subject_invites_and_bad_images(self):
        for bad in (
            None,
            {"code": "https://example.test/?join_code=CS1"},
            {"code": "NEXA3:TEXT"},
            {"frame": "data:image/jpeg;base64,!!"},
            {"frame": frame(Image.new("RGB", (240, 240)))},
            {"frame": "data:image/jpeg;base64," + "A" * 1000001},
        ):
            with self.assertRaises(ValueError):
                checkin.read_code(bad)

    def test_location_precision_and_freshness(self):
        fix = {"lat": 22.1, "lon": 72.1, "accuracy": 30, "age": 0.5}
        self.assertEqual(
            checkin.location_fix(fix, 50),
            {"p_lat": 22.1, "p_lon": 72.1, "p_accuracy": 30},
        )
        for bad in [
            None,
            {},
            dict(fix, age=61),
            dict(fix, accuracy=70),
            dict(fix, lon=-200),
            dict(fix, lat=float("nan")),
            dict(fix, accuracy=-1),
            dict(fix, lat=True),
        ]:
            with self.assertRaises(ValueError):
                checkin.location_fix(bad, 50)
