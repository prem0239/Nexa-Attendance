"""Guided camera poses. These consistency checks cannot prove liveness."""

from src.pipelines.face_matching import ENROLLMENT_POSES as POSES, validate_sample

GUIDANCE = {
    "front": "Look straight at the camera with your head upright.",
    "side": "Turn your face slightly to either side. Keep both eyes visible.",
    "opposite": "Turn slightly to the opposite side from photo 2. Keep both eyes visible.",
}


def check_pose(pose, previous, sample):
    if len(previous) >= len(POSES) or pose != POSES[len(previous)]:
        raise ValueError("Follow the photo steps in order.")
    validate_sample([s.vector for s in previous], sample.vector)
    front = previous[0] if previous else sample
    turn = sample.turn - front.turn
    valid = {
        "front": abs(sample.tilt) < 9 and abs(sample.turn) < 0.14,
        "side": abs(turn) >= 0.11 and abs(sample.tilt) < 12,
    }
    if pose == "opposite":
        if abs(turn) < 0.11:
            raise ValueError(
                "You’re facing the centre. Turn a little farther towards the other shoulder."
            )
        if turn * (previous[1].turn - front.turn) >= 0:
            raise ValueError(
                "That looks like photo 2. Turn past the centre towards the opposite shoulder."
            )
        return
    if not valid[pose]:
        raise ValueError("Retake this photo. " + GUIDANCE[pose])
