"""Guided camera poses. These consistency checks cannot prove liveness."""

from src.pipelines.face_matching import validate_sample

POSES = ("front", "side", "opposite", "up", "down")
GUIDANCE = {
    "front": "Look straight at the camera with your head upright.",
    "side": "Turn your face slightly to either side. Keep both eyes visible.",
    "opposite": "Turn the other way from photo 2. If you turned left, now turn right.",
    "up": "Face forward and raise your chin a little.",
    "down": "Face forward and lower your chin a little.",
    "tilt": "Tilt your head toward either shoulder by about 15 degrees.",
}


def check_pose(pose, previous, sample):
    validate_sample([s.vector for s in previous], sample.vector)
    front = previous[0] if previous else sample
    turn = sample.turn - front.turn
    valid = {
        "front": abs(sample.tilt) < 9 and abs(sample.turn) < 0.14,
        "tilt": abs(sample.tilt) >= 12 and abs(sample.tilt - front.tilt) >= 10,
        "side": abs(turn) >= 0.11 and abs(sample.tilt) < 12,
        "up": sample.nod < front.nod - 0.04 and abs(turn) < 0.17,
        "down": sample.nod > front.nod + 0.04 and abs(turn) < 0.17,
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
