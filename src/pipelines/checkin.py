"""Validate a prompted camera sequence and extract the rotating class code."""

import base64
import binascii
import io
import math
import re
import secrets
from uuid import UUID

import numpy as np
import segno
import zxingcpp
from PIL import Image, ImageOps

from src.pipelines.face_matching import MAX_DISTANCE, FaceIndex
from src.pipelines.face_pipeline import scan_selfie

ACTIONS = {
    "center": "Look straight ahead with lips together",
    "left": "Turn slightly to your left",
    "right": "Turn slightly to your right",
    "open": "Face forward and open your mouth",
}
CODE_PATTERN = re.compile(r"NEXA3:([0-9A-F]{32})")
FACE_WINDOW = 90
SCAN_WINDOW = 90


def challenge():
    steps = [secrets.choice(("left", "right")), "open"]
    if secrets.randbelow(2):
        steps.reverse()
    return ("center", *steps, "center")


def camera_frame(value):
    if (
        not isinstance(value, str)
        or len(value) > 1_000_000
        or not value.startswith("data:image/jpeg;base64,")
    ):
        raise ValueError("Use a fresh camera capture.")
    try:
        raw = base64.b64decode(value.split(",", 1)[1], validate=True)
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            if image.width * image.height > 1_440_000:
                raise ValueError("Camera resolution is too high.")
            return ImageOps.exif_transpose(image).convert("RGB")
    except (binascii.Error, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Couldn’t read the camera. Please try again.") from exc


def verify_motion(frames, steps, student_id, roster):
    """Reject ambiguous faces, static media, wrong actions and identity changes."""
    if (
        not isinstance(frames, list)
        or len(frames) != 4
        or not all(isinstance(frame, str) for frame in frames)
        or len(set(frames)) != 4
    ):
        raise ValueError("Keep the camera live and follow all four prompts.")
    index = FaceIndex(roster)
    if student_id not in index.ids or index.invalid_ids:
        raise ValueError(
            "Couldn’t verify the class profiles. Ask the teacher to review you."
        )
    samples = [scan_selfie(camera_frame(value)) for value in frames]
    vectors = np.array([s.vector for s in samples])
    if any(
        m.student_id != student_id or m.status != "matched"
        for m in index.match_many(vectors)
    ):
        raise ValueError(
            "Face check was uncertain. Use even light and keep only yourself in view."
        )
    if np.linalg.norm(vectors[:, None, :] - vectors, axis=2).max() > MAX_DISTANCE:
        raise ValueError(
            "The camera views don’t agree. Keep your face in view throughout."
        )
    start, end = samples[0], samples[-1]
    if any(
        abs(f.turn) > 0.16 or abs(f.tilt) > 13 or f.mouth > 0.095 for f in (start, end)
    ):
        raise ValueError("Start and finish facing forward with your lips together.")
    center = (start.turn + end.turn) / 2
    for action, sample in zip(steps[1:3], samples[1:3]):
        if action == "open":
            if (
                abs(sample.turn) > 0.18
                or sample.mouth < 0.12
                or sample.mouth - max(start.mouth, end.mouth) < 0.08
            ):
                raise ValueError(
                    "Open your mouth a little wider when prompted, then close it."
                )
        else:
            # The preview is mirrored, but the original camera pixels are unmirrored.
            direction = 1 if action == "left" else -1
            if (sample.turn - center) * direction < 0.12 or abs(sample.tilt) > 17:
                raise ValueError(
                    "Turn your head slightly in the requested direction. Keep both eyes visible."
                )


def make_qr(code):
    stream = io.BytesIO()
    segno.make_qr("NEXA3:" + UUID(code).hex.upper(), error="m").save(
        stream, kind="png", scale=10, border=4
    )
    return stream.getvalue()


def read_code(payload):
    if not isinstance(payload, dict):
        raise ValueError("Scan the attendance QR on your teacher’s screen.")
    text = payload.get("code")
    if "frame" in payload:
        image = camera_frame(payload["frame"])
        # ZXing handles rotated and mirrored QR modules in the camera fallback.
        # Only the class token format below may be passed to the database.
        try:
            symbol = zxingcpp.read_barcode(image, formats=zxingcpp.BarcodeFormat.QRCode)
            text = symbol.bytes.decode("ascii") if symbol else ""
        except (RuntimeError, ValueError):
            text = ""
    match = CODE_PATTERN.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise ValueError(
            "Center the attendance QR in the camera. A subject invitation cannot check you in."
        )
    return str(UUID(hex=match[1]))


def location_fix(value, radius):
    """Require a usable, recent browser reading. Reject malformed client values."""
    if isinstance(value, dict):
        lat, lon, accuracy, age = (
            value.get(k) for k in ("lat", "lon", "accuracy", "age")
        )
        if (
            all(
                type(v) in (int, float) and -1e9 < v < 1e9 and math.isfinite(v)
                for v in (lat, lon, accuracy, age)
            )
            and -90 <= lat <= 90
            and -180 <= lon <= 180
            and 0 <= age <= 30
            and 0 < accuracy <= min(radius, 100)
        ):
            return {"p_lat": lat, "p_lon": lon, "p_accuracy": accuracy}
    raise ValueError(
        "Location is too imprecise. Enable precise location and try again."
    )
