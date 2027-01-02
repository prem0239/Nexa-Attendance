import io
import json
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from src.pipelines import face_pipeline as fp
from src.pipelines.face_capture import check_pose
from src.pipelines.face_matching import FaceIndex, descriptor, enrollment_profile
from src.pipelines.photo_attendance import confirmed_logs, prepare_review


def vector(x=0):
    v = np.zeros(128)
    v[0], v[1] = 1, x
    return v


def student(sid=1, x=0):
    return {
        "student_id": sid,
        "name": f"Test {sid}",
        "face_embedding": vector(x).tolist(),
    }


class MatchingTest(unittest.TestCase):
    def test_legacy_and_serialized_vectors(self):
        row = student()
        row["face_embedding"] = json.dumps(row["face_embedding"])
        self.assertEqual(FaceIndex([row]).match(vector(0.23)).student_id, 1)

    def test_empty_index_and_voice_only(self):
        index = FaceIndex([{"student_id": 2, "face_embedding": None}])
        self.assertEqual(index.match(vector()).status, "unknown")
        self.assertFalse(index.invalid_ids)

    def test_malformed_profile_never_participates(self):
        for bad in (
            [0] * 128,
            [1],
            "not json",
            [[1] * 128],
            [np.nan] * 128,
            [np.inf] * 128,
        ):
            with self.subTest(value=type(bad)):
                index = FaceIndex([dict(student(), face_embedding=bad)])
                self.assertEqual(index.invalid_ids, {1})
                self.assertIsNone(index.match(vector()).student_id)
                with self.assertRaises(ValueError):
                    descriptor(bad)

    def test_nearly_equal_and_exact_ties_are_unassigned(self):
        index = FaceIndex([student(), student(2, 0.40)])
        for q in [0.18, 0.20, 0.21]:
            result = index.match(vector(q))
            self.assertEqual(result.status, "review")
            self.assertIsNone(result.student_id)
        self.assertEqual(index.match(vector(0.05)).student_id, 1)
        self.assertEqual(index.match(vector(0.36)).student_id, 2)

    def test_borderline_and_outlier(self):
        index = FaceIndex([student()])
        self.assertEqual(index.match(vector(0.49)).status, "review")
        self.assertEqual(index.match(vector(0.85)).status, "unknown")

    def test_distinct_ids_only(self):
        self.assertEqual(
            FaceIndex([student(), student()]).match(vector()).student_id, 1
        )
        self.assertEqual(FaceIndex([student(), student(1, 0.5)]).invalid_ids, {1})

    def test_enrollment_no_duplicates_or_different_people(self):
        valid = [vector(x) for x in (0, 0.1, 0.2)]
        self.assertTrue(
            np.allclose(enrollment_profile(valid, FaceIndex([])), vector(0.1))
        )
        for invalid in (
            valid[:-1], valid + [vector(0.25)], valid[:2] + [vector(0)],
            valid[:2] + [vector(1)],
        ):
            with self.assertRaises(ValueError):
                enrollment_profile(invalid, FaceIndex([]))
        with self.assertRaises(ValueError):
            enrollment_profile(valid, FaceIndex([student(3, 0.73)]))

    def test_turn_has_to_change_sides(self):
        first = fp.Sample(vector(), 0, 0, 0.5)
        second = fp.Sample(vector(0.06), 0, 0.2, 0.5)
        with self.assertRaises(ValueError):
            check_pose(
                "opposite", [first, second], fp.Sample(vector(0.1), 0, 0.18, 0.5)
            )
        check_pose("opposite", [first, second], fp.Sample(vector(0.1), 0, -0.2, 0.5))


class PhotoTest(unittest.TestCase):
    def test_quality_checks(self):
        for size, brightness, expected in [
            (32, 120, "small"),
            (120, 10, "dark"),
            (125, 245, "bright"),
            (128, 130, "unclear"),
        ]:
            crop = np.full((size, size, 3), brightness, np.uint8)
            self.assertIn(expected, fp.quality_issue(crop, classroom=False))

    def test_exif_rotation(self):
        data = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (90, 180)).save(data, format="JPEG", exif=exif)
        self.assertEqual(fp.read_photo(data).size, (180, 90))

    def test_real_detector_blank_and_multiple_face_guard(self):
        photo = Image.new("RGB", (320, 240))
        with self.assertRaisesRegex(ValueError, "No face"):
            fp.scan_selfie(photo)
        with patch.object(
            fp, "detect_faces", return_value=[(0, 0, 90, 90), (100, 50, 190, 140)]
        ):
            with self.assertRaisesRegex(ValueError, "only you"):
                fp.scan_selfie(photo)

    def test_two_boxes_same_profile_both_need_review(self):
        boxes = [(0, 0, 90, 90), (100, 50, 190, 140)]
        with (
            patch.object(fp, "detect_faces", return_value=boxes),
            patch.object(
                fp, "extract_sample", return_value=fp.Sample(vector(), 0, 0, 0.55)
            ),
        ):
            found = fp.analyze_class(
                Image.new("RGB", (200, 200)), FaceIndex([student()])
            )
        self.assertEqual([f.match.status for f in found], ["review", "review"])

    def test_review_across_photos_one_log_per_student(self):
        photos = [Image.new("RGB", (250, 180))] * 2
        roster = [student(), student(), student(2, 2)]
        with (
            patch.object(
                fp,
                "detect_faces",
                return_value=[(5, 10, 105, 110), (130, 10, 210, 100)],
            ),
            patch.object(
                fp,
                "extract_sample",
                side_effect=[
                    fp.Sample(vector(), 0, 0, 0.5),
                    fp.Sample(vector(1), 0, 0, 0.5),
                    fp.Sample(vector(0.1), 0, 0, 0.5),
                    ValueError("Face too small"),
                ],
            ),
        ):
            rows, previews = prepare_review(roster, photos)
        self.assertEqual([r["Status"] for r in rows], ["Present", "Review"])
        self.assertIn("Photo 2", rows[0]["Source"])
        self.assertIn("Unknown", previews[0][1][0])
        self.assertIn("small", previews[1][1][0])
        with self.assertRaises(ValueError):
            confirmed_logs(rows, rows, 5)
        edited = [dict(rows[0], Status="Absent"), dict(rows[1], Status="Present")]
        logs = confirmed_logs(rows, edited, 5)
        self.assertEqual(
            [(r["student_id"], r["subject_id"], r["is_present"]) for r in logs],
            [(1, 5, False), (2, 5, True)],
        )
        edited[1]["ID"] = 999
        with self.assertRaises(ValueError):
            confirmed_logs(rows, edited, 5)

    def test_no_faces_does_not_propose_mass_absence(self):
        rows, previews = prepare_review([student()], [Image.new("RGB", (160, 160))])
        self.assertEqual(rows[0]["Status"], "Review")
        self.assertIn("No faces", previews[0][1][0])


class ClassroomDetectionTest(unittest.TestCase):
    def test_merge_overlapping_views_separate_neighbors(self):
        left = (30, 20, 100, 110)
        right = (86, 20, 156, 110)
        self.assertEqual(
            fp._merge_views(
                [
                    (0.90, (34, 18, 103, 110)),
                    (0.91, left),
                    (0.89, (37, 23, 98, 107)),
                    (0.88, right),
                ]
            ),
            [left, right],
        )

    def test_close_view_offsets_and_internal_edge_clipping(self):
        from unittest.mock import Mock

        detector = Mock()
        detector.detect.return_value = (
            1,
            np.array([[0, 15, 75, 75, 0.90], [15, 30, 75, 90, 0.95]]),
        )
        tile = np.zeros((200, 300, 3), np.uint8)
        detections = list(fp._scan_view(detector, tile, 1.5, 400, 100, 1200, 600))
        self.assertEqual(detections, [(0.95, (410, 120, 460, 180))])
        detector.setInputSize.assert_called_once_with((450, 300))

    def test_large_picture_gets_second_pass_selfie_does_not(self):
        rgb = np.zeros((1080, 1920, 3), np.uint8)
        with patch.object(fp, "_scan_view", return_value=[]) as scan:
            fp.detect_faces(rgb, classroom=False)
            self.assertEqual(scan.call_count, 1)
            scan.reset_mock()
            fp.detect_faces(rgb, classroom=True)
            self.assertEqual(scan.call_count, 7)
            self.assertEqual(scan.call_args.args[2], 1.5)
        self.assertEqual(len(fp._tile_starts(2560)), 3)

    def test_batch_matches_same_as_single_and_handles_empty_roster(self):
        queries = [vector(x) for x in (0.01, 0.20, 0.80, 2.0)] * 10
        for roster in (
            [],
            [student(), student(2, 0.4)],
            [student(i + 1, i * 0.2) for i in range(350)],
        ):
            index = FaceIndex(roster)
            self.assertEqual(
                index.match_many(queries), [index.match(q) for q in queries]
            )

    def test_only_matched_photos_suggest_present(self):
        from src.pipelines.face_matching import Match

        face = fp.Finding((20, 20, 120, 120), Match("matched", 1, 0.2))
        with patch("src.pipelines.photo_attendance.analyze_class", return_value=[face]):
            rows, _ = prepare_review(
                [student(), student(2, 1)], [Image.new("RGB", (160, 160))], [1, 2, 999]
            )
        self.assertEqual(len(rows), 2)
        self.assertIn("Checked in", rows[0]["Source"])
        self.assertIn("Photo 1", rows[0]["Source"])
        self.assertEqual([r["Status"] for r in rows], ["Present", "Review"])
        self.assertIn("Checked in", rows[1]["Source"])

    def test_no_duplicate_decisions(self):
        row = {"ID": 12, "Status": "Present"}
        with self.assertRaises(ValueError):
            confirmed_logs([row, row], [row, row], 22)
