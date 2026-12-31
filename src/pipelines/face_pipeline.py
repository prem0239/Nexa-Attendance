"""CPU face detection, quality checks and aligned Dlib descriptors for NexaAttend."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import dlib
import face_recognition_models as models
import numpy as np
from PIL import Image, ImageOps

from src.pipelines.face_matching import Match

MODEL = (
    Path(__file__).resolve().parents[1] / "models" / "face_detection_yunet_2023mar.onnx"
)
MAX_PIXELS = 25_000_000
# Dlib's feature extractor has mutable inference buffers. Serialize shared calls.
_INFERENCE = Lock()


@lru_cache(maxsize=1)
def load_dlib_models():
    return (
        dlib.shape_predictor(models.pose_predictor_model_location()),
        dlib.face_recognition_model_v1(models.face_recognition_model_location()),
    )


def read_photo(upload):
    with Image.open(upload) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("Choose a photo of 25 megapixels or less.")
        # Reduce large JPEGs during decoding and honor phone camera orientation.
        image.draft("RGB", (1920, 1920))
        oriented = ImageOps.exif_transpose(image)
        oriented.thumbnail((2560, 2560))
        return oriented.convert("RGB")


@dataclass(frozen=True)
class Sample:
    vector: np.ndarray
    tilt: float  # Degrees of eye line rotation.
    turn: float  # Signed horizontal nose position in eye-distance units.
    nod: float  # Vertical nose position in eye-distance units.


@dataclass(frozen=True)
class Finding:
    box: tuple[int, int, int, int]
    match: Match
    issue: str = ""


def detect_faces(rgb, *, classroom):
    """Detect on a bounded image and return clipped boxes at original resolution."""
    height, width = rgb.shape[:2]
    if min(width, height) < 48:
        return []
    scale = min(1.0, (1920 if classroom else 640) / max(height, width))
    resized = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # A local detector avoids sharing mutable input sizes across Streamlit sessions.
    detector = cv2.FaceDetectorYN.create(
        str(MODEL), "", (resized.shape[1], resized.shape[0]), 0.80, 0.30
    )
    _, faces = detector.detect(cv2.cvtColor(resized, cv2.COLOR_RGB2BGR))
    if faces is None:
        return []
    boxes = []
    for x, y, w, h in faces[:, :4] / scale:
        box = (
            max(0, int(x)),
            max(0, int(y)),
            min(width, int(x + w)),
            min(height, int(y + h)),
        )
        if box[2] > box[0] and box[3] > box[1]:
            boxes.append(box)
    return sorted(boxes)


def quality_issue(crop, *, classroom):
    if min(crop.shape[:2]) < (48 if classroom else 88):
        return "Face too small. Move closer or take a photo of a smaller group."
    gray = cv2.cvtColor(cv2.resize(crop, (112, 112)), cv2.COLOR_RGB2GRAY)
    if gray.mean() < 40:
        return "Too dark. Face a light source and try again."
    if gray.mean() > 225:
        return "Too bright. Move away from direct light."
    if gray.std() < 12 or cv2.Laplacian(gray, cv2.CV_64F).var() < 32:
        return "Face unclear. Hold still, focus the camera and try again."
    return ""


def extract_sample(rgb, box, *, classroom):
    x, y, right, bottom = box
    issue = quality_issue(rgb[y:bottom, x:right], classroom=classroom)
    if issue:
        raise ValueError(issue)
    if not classroom and (
        x == 0 or y == 0 or right == rgb.shape[1] or bottom == rgb.shape[0]
    ):
        raise ValueError("Center your whole face in the frame and step back slightly.")
    predictor, recognizer = load_dlib_models()
    shape = predictor(rgb, dlib.rectangle(x, y, right - 1, bottom - 1))
    points = np.asarray([(p.x, p.y) for p in shape.parts()])
    left, right_eye = points[36:42].mean(axis=0), points[42:48].mean(axis=0)
    dx, dy = right_eye - left
    scale = np.hypot(dx, dy)
    if scale < 15:
        raise ValueError("Eyes unclear. Look towards the camera and move closer.")
    offset = points[30] - (left + right_eye) / 2
    turn, nod = np.array([[dx, dy], [-dy, dx]]) @ offset / scale**2
    tilt = np.degrees(np.arctan2(dy, dx))
    if abs(turn) > 0.50 or abs(tilt) > 32 or not 0.12 < nod < 1.15:
        raise ValueError(
            "Turn a little closer to the camera and keep both eyes visible."
        )
    with _INFERENCE:
        vector = np.asarray(recognizer.compute_face_descriptor(rgb, shape, 1))
    return Sample(vector, float(tilt), float(turn), float(nod))


def scan_selfie(image):
    rgb = np.ascontiguousarray(image, dtype=np.uint8)
    boxes = detect_faces(rgb, classroom=False)
    if not boxes:
        raise ValueError("No face found. Face the camera in even light and try again.")
    if len(boxes) != 1:
        raise ValueError("Retake the photo with only you in the frame.")
    return extract_sample(rgb, boxes[0], classroom=False)


def analyze_class(image, index):
    """One finding per box, including low quality, unknown and ambiguous faces."""
    rgb = np.ascontiguousarray(image, dtype=np.uint8)
    findings = []
    for box in detect_faces(rgb, classroom=True):
        try:
            sample = extract_sample(rgb, box, classroom=True)
            findings.append(Finding(box, index.match(sample.vector)))
        except ValueError as exc:
            findings.append(Finding(box, Match("quality"), str(exc)))
    # Two different boxes claiming one ID in the same picture are a conflict.
    seen, conflicts = set(), set()
    for finding in findings:
        sid = finding.match.student_id
        if sid is not None:
            if sid in seen:
                conflicts.add(sid)
            seen.add(sid)
    return [
        Finding(f.box, Match("review"), "Two faces matched the same profile.")
        if f.match.student_id in conflicts
        else f
        for f in findings
    ]
