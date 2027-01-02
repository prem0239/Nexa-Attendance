"""Distance-based matching for existing 128-value Dlib profiles."""

import json
from dataclasses import dataclass

import numpy as np

# Initial operating points, not probabilities. Validate on local held-out photos.
MAX_DISTANCE = 0.46
MIN_GAP = 0.065
REVIEW_DISTANCE = 0.55
# The capture screen and the final profile check must agree on the same views.
ENROLLMENT_POSES = ("front", "side", "opposite")
SAMPLE_COUNT = len(ENROLLMENT_POSES)


def descriptor(value):
    """Accept a flat numeric array or its JSON representation (e.g. pgvector)."""
    if isinstance(value, str):
        value = json.loads(value)
    vector = np.asarray(value)
    if vector.shape != (128,) or vector.dtype.kind not in "iuf":
        raise ValueError("Invalid face profile")
    vector = vector.astype(np.float64)
    if not np.isfinite(vector).all() or not 0 < np.linalg.norm(vector) < 100:
        raise ValueError("Invalid face profile")
    return vector


@dataclass(frozen=True)
class Match:
    status: str
    student_id: int | None = None
    distance: float | None = None


class FaceIndex:
    """One row per distinct identity. Build once per request, scoped to its roster."""

    def __init__(self, students):
        profiles = {}
        self.invalid_ids = set()
        for student in students:
            sid = int(student["student_id"])
            value = student.get("face_embedding")
            if value is None:  # May be a voice-only student.
                continue
            try:
                vector = descriptor(value)
                if sid in profiles and not np.array_equal(profiles[sid], vector):
                    raise ValueError("Conflicting profiles")
                profiles[sid] = vector
            except (TypeError, ValueError, OverflowError):
                self.invalid_ids.add(sid)
        for sid in self.invalid_ids:
            profiles.pop(sid, None)
        self.ids = tuple(profiles)
        self.matrix = np.asarray(list(profiles.values()), dtype=np.float64).reshape(
            -1, 128
        )

    def nearest(self, query):
        """Return ID, distance and gap to the next distinct student."""
        query = descriptor(query)
        if not self.ids:
            return None, np.inf, np.inf
        distances = np.linalg.norm(self.matrix - query, axis=1)
        return self._nearest_distances(distances)

    def _nearest_distances(self, distances):
        best = int(distances.argmin())
        distance = float(distances[best])
        second = float(np.partition(distances, 1)[1]) if len(distances) > 1 else np.inf
        return self.ids[best], distance, second - distance

    def match(self, query):
        return self._classify(*self.nearest(query))

    def match_many(self, queries):
        """Vectorize Euclidean distance with bounded batches and the same thresholds."""
        vectors = [descriptor(q) for q in queries]
        if not self.ids:
            return [Match("unknown") for _ in vectors]
        results = []
        # Keep each temporary difference array near 8 MiB for typical class sizes.
        batch = max(1, (8 * 1024 * 1024) // self.matrix.nbytes)
        for start in range(0, len(vectors), batch):
            group = np.asarray(vectors[start : start + batch])
            distance_matrix = np.linalg.norm(group[:, None, :] - self.matrix, axis=2)
            results.extend(
                self._classify(*self._nearest_distances(row)) for row in distance_matrix
            )
        return results

    @staticmethod
    def _classify(sid, distance, gap):
        if sid is None or distance > REVIEW_DISTANCE:
            return Match("unknown")
        if distance > MAX_DISTANCE or gap < MIN_GAP:
            return Match("review", distance=distance)
        return Match("matched", sid, distance)


def validate_sample(previous, query):
    """Don't allow identical captures or a switch of person during a sequence."""
    vector = descriptor(query)
    if previous:
        distances = np.linalg.norm(np.asarray(previous) - vector, axis=1)
        if distances.min() < 0.01:
            raise ValueError("Take a fresh photo and change your pose slightly.")
        if distances.max() > MAX_DISTANCE:
            raise ValueError("The photos don’t agree. Retake the photo or start over.")
    return vector


def enrollment_profile(samples, index):
    if len(samples) != SAMPLE_COUNT:
        raise ValueError(f"Complete all {SAMPLE_COUNT} photos before creating a profile.")
    verified = []
    for sample in samples:
        verified.append(validate_sample(verified, sample))
    # A centroid keeps the current database column and old clients compatible.
    center = descriptor(np.mean(verified, axis=0))
    if any(index.match(v).status != "unknown" for v in [*verified, center]):
        raise ValueError(
            "Possible existing profile. Try Sign in or ask your teacher for help."
        )
    return center
