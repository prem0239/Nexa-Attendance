"""Server-side attendance operations. Actor IDs come from the signed-in session."""

from src.database.config import supabase


class ClassroomError(Exception):
    """An expected session or roster change which the user can resolve."""

    def __init__(self, message, code=None):
        self.code = code
        super().__init__(message)


_ERRORS = {
    "qr": "This QR code expired or belongs to another class. Scan the current one.",
    "verification": "This session needs a face check and QR. Refresh your sessions.",
    "location": "A precise location reading is required. Please try again.",
    "outside": "You appear to be outside the class area. Check your location or ask the teacher to review you.",
    "duration": "Choose a check-in window between 1 and 180 minutes.",
    "denied": "You don’t have access to this class. Refresh your subjects.",
    "empty": "Enroll at least one student before starting a session.",
    "pending": "This subject already has an unfinished session. Refresh and review it first.",
    "closed": "Check-in has closed. Ask your teacher to verify your attendance.",
    "open": "Close check-in before saving this class.",
    "unavailable": "This session is no longer available. Refresh the page.",
    "invalid": "The attendance list is incomplete. Open the review again.",
    "roster": "Enrollment changed. Open the review again to check the updated roster.",
    "stale": "Someone updated this record. Reopen it before making corrections.",
}


def _command(name, params, expected):
    result = supabase.rpc(name, params).execute().data
    if result not in expected:
        raise ClassroomError(
            _ERRORS.get(result, "Couldn’t confirm the change. Refresh and try again."),
            result,
        )
    return result


def classroom_available():
    """Check both attendance functions with null IDs, never a real user's data."""
    teacher = (
        supabase.rpc("classroom_review", {"p_teacher": None, "p_subject": None})
        .execute()
        .data
    )
    student = supabase.rpc("classroom_student", {"p_student": None}).execute().data
    display = (
        supabase.rpc("classroom_qr", {"p_teacher": None, "p_session": None})
        .execute()
        .data
    )
    return (
        teacher == {"session": None}
        and student == {"sessions": []}
        and display == {"open": False}
    )


def start_session(teacher_id, subject_id, minutes):
    return _command(
        "classroom_start",
        {
            "p_teacher": teacher_id,
            "p_subject": subject_id,
            "p_minutes": minutes,
        },
        ("started",),
    )


def current_session(teacher_id, subject_id):
    params = {"p_teacher": teacher_id, "p_subject": subject_id}
    session = supabase.rpc("classroom_review", params).execute().data["session"]
    if session and not session["open"] and not session.get("closed_at"):
        # Serialize expiry with the last in-flight check-in, then reload its result.
        close_session(teacher_id, session["id"])
        session = supabase.rpc("classroom_review", params).execute().data["session"]
    return session


def student_sessions(student_id):
    payload = (
        supabase.rpc("classroom_student", {"p_student": student_id}).execute().data
    )
    return {item["subject_id"]: item for item in payload["sessions"]}


def submit_checkin(student_id, session_id):
    return _command(
        "classroom_checkin",
        {
            "p_student": student_id,
            "p_session": session_id,
        },
        ("submitted", "already"),
    )


def close_session(teacher_id, session_id, *, cancel=False):
    return _command(
        "classroom_close",
        {
            "p_teacher": teacher_id,
            "p_session": session_id,
            "p_cancel": cancel,
        },
        ("cancelled",) if cancel else ("closed_ok",),
    )


def create_attendance(logs, *, teacher_id, session_id, mode, revision=None):
    if not logs or any(log["subject_id"] != logs[0]["subject_id"] for log in logs):
        raise ClassroomError(_ERRORS["invalid"])
    decisions = [
        {
            "student_id": log["student_id"],
            "is_present": log["is_present"],
            **({"is_late": True} if log.get("is_late") else {}),
        }
        for log in logs
    ]
    return _command(
        "classroom_save",
        {
            "p_teacher": teacher_id,
            "p_subject": logs[0]["subject_id"],
            "p_session": session_id,
            "p_mode": mode,
            "p_decisions": decisions,
            "p_revision": revision,
        },
        ("saved", "saved_before", "corrected"),
    )


def _location_params(location):
    return location or {"p_lat": None, "p_lon": None, "p_accuracy": None}


def start_verified(teacher_id, subject_id, minutes, radius=None, location=None):
    return _command(
        "classroom_start_verified",
        {
            "p_teacher": teacher_id,
            "p_subject": subject_id,
            "p_minutes": minutes,
            "p_radius": radius,
            **_location_params(location),
        },
        ("started",),
    )


def display_code(teacher_id, session_id):
    return (
        supabase.rpc(
            "classroom_qr",
            {
                "p_teacher": teacher_id,
                "p_session": session_id,
            },
        )
        .execute()
        .data
    )


def submit_verified(student_id, session_id, code, location):
    return _command(
        "classroom_checkin_verified",
        {
            "p_student": student_id,
            "p_session": session_id,
            "p_code": code,
            **_location_params(location),
        },
        ("submitted", "already"),
    )
