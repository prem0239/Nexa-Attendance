"""Short, server-side classroom scans. Only a teacher can finalize the roll."""

import base64
from collections import Counter
from contextlib import closing
from hashlib import sha256
from io import BytesIO

from PIL import Image

from src.pipelines.face_matching import MAX_DISTANCE, FaceIndex
from src.pipelines.face_pipeline import analyze_class

MAX_FRAMES = 6
_MAX_BYTES = 1024 * 1024
_MAX_SIDE = 1024
_PREFIX = "data:image/jpeg;base64,"
_MAX_ENCODED = ((_MAX_BYTES + 2) // 3) * 4


def _camera_image(data_url):
    """Reject oversized payloads before base64 decoding, then check JPEG headers."""
    if (
        not isinstance(data_url, str)
        or len(data_url) > len(_PREFIX) + _MAX_ENCODED
        or not data_url.startswith(_PREFIX)
    ):
        raise ValueError("Use a JPEG camera frame of at most 1 MiB.")
    encoded = data_url[len(_PREFIX):]
    padding = len(encoded) - len(encoded.rstrip("="))
    if len(encoded) % 4 or padding > 2 or len(encoded) // 4 * 3 - padding > _MAX_BYTES:
        raise ValueError("Use a JPEG camera frame of at most 1 MiB.")
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(raw), formats=["JPEG"]) as image:
            if max(image.size) <= _MAX_SIDE:
                # The camera canvas supplies upright pixels. Ignore EXIF metadata.
                return image.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("Couldn’t read the camera frame. Try another capture.") from None
    raise ValueError("The longest side of a camera frame must be at most 1024 pixels.")


def _votes(findings, enrolled):
    """The shared detector resolves conflicts. Also enforce one clean vote per ID."""
    claims = Counter(f.match.student_id for f in findings)
    votes = set()
    unknown = 0
    for finding in findings:
        match = finding.match
        sid = match.student_id
        if match.status == "unknown":
            unknown += 1
        elif (
            match.status == "matched"
            and not finding.issue
            and sid in enrolled
            and claims[sid] == 1
            and match.distance is not None
            and 0 <= match.distance <= MAX_DISTANCE
        ):
            votes.add(sid)
    return votes, unknown


class LiveScan:
    """Accumulate independent sightings within one teacher's selected roster."""

    def __init__(self, students, checkins=()):
        students = list(students)
        self._names = {int(s["student_id"]): s["name"] for s in students}
        if not self._names or len(self._names) != len(students):
            raise ValueError("Refresh the subject and check its enrollment before scanning.")
        self._index = FaceIndex(students)
        self._enrolled = set(self._index.ids)
        self._invalid = self._index.invalid_ids
        if not self._enrolled:
            raise ValueError("No usable face profiles in this subject. Use manual attendance.")
        self._checked = set(checkins)
        self._seen = set()
        self._sightings = {}
        self._history = []

    def observe(self, data_url: str):
        """Consume one frame. Repeats count toward the limit but never add evidence."""
        if len(self._history) >= MAX_FRAMES:
            raise ValueError("Scan complete. Review the suggestions or start another scan.")
        # PIL's own context manager closes files but leaves pixel buffers intact.
        with closing(_camera_image(data_url)) as image:
            fingerprint = (image.size, sha256(image.tobytes()).digest())
            repeated = fingerprint in self._seen
            findings = []
            if not repeated:
                try:
                    findings = analyze_class(image, self._index)
                except Exception:
                    raise ValueError(
                        "Couldn’t analyse this frame. Retry or use manual attendance."
                    ) from None
        # Commit only successful frames. Do not retain images, boxes or descriptors.
        votes, unknown = _votes(findings, self._enrolled)
        frame = len(self._history) + 1
        previous = self._history[-1]["Total suggestions"] if self._history else 0
        new = 0
        for sid in votes:
            sightings = self._sightings.setdefault(sid, [])
            sightings.append(frame)
            if len(sightings) == 2:
                new += 1
        self._seen.add(fingerprint)
        self._history.append({
            "Frame": frame,
            "Detections": len(findings),
            "Unclear": len(findings) - len(votes) - unknown,
            "Unknown": unknown,
            "New suggestions": new,
            "Total suggestions": previous + new,
            "Unresolved": len(self._names) - previous - new,
            "Repeated frame": repeated,
        })
        if frame == MAX_FRAMES:
            self._index = None
            self._seen.clear()
        return self.stats

    @property
    def history(self):
        return [item.copy() for item in self._history]

    @property
    def stats(self):
        """Aggregate progress only. Never send the roster to the camera component."""
        confirmed = self._history[-1]["Total suggestions"] if self._history else 0
        return {
            "frames": len(self._history),
            "unique": sum(not item["Repeated frame"] for item in self._history),
            "confirmed": confirmed,
            "single": len(self._sightings) - confirmed,
            "unresolved": len(self._names) - confirmed,
            "detections": sum(item["Detections"] for item in self._history),
            "unclear": sum(item["Unclear"] for item in self._history),
            "unknown": sum(item["Unknown"] for item in self._history),
            "roster": len(self._names),
        }

    def rows(self):
        """Build fresh editable suggestions. Neither a miss nor a check-in decides attendance."""
        rows = []
        for sid, name in self._names.items():
            sightings = self._sightings.get(sid, [])
            sources = ["Checked in"] if sid in self._checked else []
            if sid in self._invalid:
                sources.append("Invalid face profile")
            elif sid not in self._enrolled:
                sources.append("No face profile")
            elif len(sightings) >= 2:
                sources.append("Live frames " + ", ".join(map(str, sightings)))
            elif sightings:
                sources.append(f"Only one match in frame {sightings[0]}")
            else:
                sources.append("No confirmed face")
            rows.append({
                "ID": sid,
                "Name": name,
                "Status": "Present" if len(sightings) >= 2 else "Review",
                "Source": " · ".join(sources),
            })
        return rows
