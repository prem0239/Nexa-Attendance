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
    mouth: float = 0.0  # Separation of the inner lips in eye-distance units.


@dataclass(frozen=True)
class Finding:
    box: tuple[int, int, int, int]
    match: Match
    issue: str = ""


def _scan_view(detector, view, scale, x0, y0, width, height):
    """Report original-image coordinates. Ignore faces clipped by an internal seam."""
    h, w = view.shape[:2]
    if scale != 1:
        view = cv2.resize(
            view,
            (max(1, round(w * scale)), max(1, round(h * scale))),
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR,
        )
    sh, sw = view.shape[:2]
    detector.setInputSize((sw, sh))
    _, faces = detector.detect(cv2.cvtColor(view, cv2.COLOR_RGB2BGR))
    if faces is None:
        return
    for face in faces:
        x, y, fw, fh = face[:4]
        left = max(0, int(x * w / sw))
        top = max(0, int(y * h / sh))
        right = min(w, int((x + fw) * w / sw))
        bottom = min(h, int((y + fh) * h / sh))
        if right <= left or bottom <= top:
            continue
        if (
            (x0 > 0 and left < 3)
            or (y0 > 0 and top < 3)
            or (x0 + w < width and right > w - 3)
            or (y0 + h < height and bottom > h - 3)
        ):
            continue
        yield float(face[-1]), (x0 + left, y0 + top, x0 + right, y0 + bottom)


def _tile_starts(length, size=1024, overlap=160):
    if length <= size:
        return [0]
    steps = int(np.ceil((length - size) / (size - overlap)))
    return [round(n * (length - size) / steps) for n in range(steps + 1)]


def _same_box(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    common = w * h
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return common >= 0.42 * (area_a + area_b - common) or common >= 0.85 * min(
        area_a, area_b
    )


def _merge_views(candidates):
    kept = []
    for _, box in sorted(candidates, reverse=True):
        if not any(_same_box(box, existing) for existing in kept):
            kept.append(box)
    return sorted(kept)


def detect_faces(rgb, *, classroom):
    """Combine the full frame with overlapping close views for distant faces."""
    height, width = rgb.shape[:2]
    if min(width, height) < 48:
        return []
    detector = cv2.FaceDetectorYN.create(str(MODEL), "", (320, 320), 0.80, 0.30)
    scale = min(1.0, (1920 if classroom else 640) / max(height, width))
    candidates = list(_scan_view(detector, rgb, scale, 0, 0, width, height))
    if not classroom:
        # Do not merge separate selfie detections. Multiple faces must fail sign-in.
        return sorted(box for _, box in candidates)

    # read_photo bounds input to 2560 px on the long side (at most 3 x 3 crops).
    if max(height, width) >= 480:
        for y in _tile_starts(height):
            for x in _tile_starts(width):
                tile = rgb[y : y + 1024, x : x + 1024]
                candidates.extend(_scan_view(detector, tile, 1.5, x, y, width, height))
    return _merge_views(candidates)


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
    mouth = np.linalg.norm(points[62] - points[66]) / scale
    return Sample(vector, float(tilt), float(turn), float(nod), float(mouth))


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
    boxes = detect_faces(rgb, classroom=True)
    vectors, issues = [], {}
    for box in boxes:
        try:
            # Always extract from the original pixels, never from the enlarged tile.
            sample = extract_sample(rgb, box, classroom=True)
            vectors.append(sample.vector)
        except ValueError as exc:
            issues[box] = str(exc)
    matches = iter(index.match_many(vectors))
    findings = [
        Finding(box, Match("quality"), issues[box])
        if box in issues
        else Finding(box, next(matches))
        for box in boxes
    ]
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
