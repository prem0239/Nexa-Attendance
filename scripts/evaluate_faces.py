"""Offline single-photo comparison. See docs/face-pipeline.md for layout and limits."""

import argparse
import hashlib
from pathlib import Path

import dlib
import numpy as np

from src.pipelines.face_matching import MAX_DISTANCE, MIN_GAP, FaceIndex
from src.pipelines.face_pipeline import load_dlib_models, read_photo, scan_selfie


def pictures(folder):
    return sorted(
        p for p in folder.rglob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )


def evaluate(root, sweep=False):
    old_detector = dlib.get_frontal_face_detector()
    predictor, recognizer = load_dlib_models()
    seen = set()

    def unique_image(path):
        photo = read_photo(path)
        digest = hashlib.sha256(photo.tobytes()).digest()
        if digest in seen:
            raise ValueError("Duplicate images found. Use independent captures.")
        seen.add(digest)
        return photo

    def legacy(photo):
        rgb = np.asarray(photo)
        boxes = old_detector(rgb, 1)
        if len(boxes) != 1:
            raise ValueError("Expected one face")
        return np.asarray(
            recognizer.compute_face_descriptor(rgb, predictor(rgb, boxes[0]), 1)
        )

    # Use identical legacy enrollment profiles for both systems.
    roster = []
    ids = {}
    for path in pictures(root / "enroll"):
        if path.stem in ids:
            raise ValueError("Use one unique reference per ID.")
        photo = unique_image(path)
        try:
            vector = legacy(photo)
        except ValueError as exc:
            raise ValueError(
                "Legacy enrollment requires one detectable face per reference."
            ) from exc
        ids[path.stem] = len(ids) + 1
        roster.append(dict(student_id=ids[path.stem], face_embedding=vector))
    index = FaceIndex(roster)
    known, unknown = pictures(root / "known"), pictures(root / "unknown")
    if not ids or not known or not unknown:
        raise ValueError("Provide enrollment, known and unknown images.")
    if any(path.parent.name not in ids for path in known):
        raise ValueError(
            "Every known folder must have a corresponding enrollment image."
        )

    old, new = [], []
    for path in known + unknown:
        expected = (
            ids[path.parent.name] if path.is_relative_to(root / "known") else None
        )
        photo = unique_image(path)
        for outcomes, extract in [
            (old, legacy),
            (new, lambda p: scan_selfie(p).vector),
        ]:
            try:
                nearest = index.nearest(extract(photo))
            except ValueError:
                nearest = (None, np.inf, np.inf)
            outcomes.append((expected, *nearest))

    def report(title, outcomes, cutoff, margin):
        correct = wrong = false_accepts = unavailable = 0
        for expected, sid, distance, gap in outcomes:
            if sid is None:
                unavailable += 1
            elif distance <= cutoff and gap >= margin:
                if expected is None:
                    false_accepts += 1
                elif sid == expected:
                    correct += 1
                else:
                    wrong += 1
        print(
            f"{title} d<={cutoff:.3f} gap>={margin:.3f} | "
            f"known correct {correct}/{len(known)}, wrong ID {wrong}/{len(known)}, "
            f"unknown accepted {false_accepts}/{len(unknown)}, "
            f"no usable scan {unavailable}/{len(outcomes)}"
        )

    report("Legacy", old, 0.55, 0)
    report("Current", new, MAX_DISTANCE, MIN_GAP)
    if sweep:
        for cutoff in (0.40, 0.43, 0.46, 0.49, 0.52):
            for margin in (0.04, 0.065, 0.09):
                report("Candidate", new, cutoff, margin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="Compare calibration thresholds without changing the app.",
    )
    args = parser.parse_args()
    try:
        evaluate(args.root, args.sweep)
    except ValueError as error:
        parser.error(str(error))
