"""CI-only Streamlit entry point. Bind to loopback and run in a fresh process."""

import os
import runpy
import sys
from pathlib import Path
from types import ModuleType

import streamlit as st
from PIL import Image

if st.get_option("server.address") not in ("127.0.0.1", "localhost"):
    raise RuntimeError("The isolated browser fixture requires a loopback server.")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Install before any app imports. No credentials, Supabase client, or voice model.
config = ModuleType("src.database.config")
config.supabase = None
sys.modules[config.__name__] = config
audio = ModuleType("src.pipelines.voice_pipeline")
audio.get_voice_embedding = audio.precess_bulk_audio = None
sys.modules[audio.__name__] = audio


def subjects(teacher_id):
    assert teacher_id == 6
    return [{
        "teacher_id": 6, "subject_id": 22, "name": "Practice class",
        "subject_code": "TEST22", "section": "A", "total_students": 2,
        "total_classes": 0,
    }]


def roster(subject_id, *, include_faces=True):
    assert subject_id == 22
    people = [{"student_id": 4, "name": "Mira"}, {"student_id": 5, "name": "Arun"}]
    if include_faces:
        people[0]["face_embedding"] = [1.0, 0.0] + [0.0] * 126
        people[1]["face_embedding"] = [0.0, 1.0] + [0.0] * 126
    return people


def no_session(teacher_id, subject_id):
    assert (teacher_id, subject_id) == (6, 22)
    return None


def synthetic_findings(image, index):
    # Leave capture, JPEG decoding, duplicate checks, voting and review intact.
    # Only replace detection and extraction on the browser's artificial video.
    assert isinstance(image, Image.Image) and image.mode == "RGB"
    assert min(image.size) >= 160 and max(image.size) <= 1024
    assert set(index.ids) == {4, 5}
    frame = st.session_state.get("_fixture_frames", 0) + 1
    st.session_state["_fixture_frames"] = frame
    match = index.match([0.8] + [0.0] * 127)
    assert match.status == "matched" and match.student_id == 4
    found = [Finding((10, 10, 68, 72), match)]
    if frame % 2 == 0:
        unknown = index.match([0.0, 0.0, 1.0] + [0.0] * 125)
        assert unknown.status == "unknown"
        found.append(Finding((88, 10, 150, 72), unknown))
    return found


if os.environ.get("NEXA_PUBLIC_PREVIEW") != "1":
    from src.database import classroom, db
    from src.pipelines import live_classroom
    from src.pipelines.face_pipeline import Finding

    db.get_teacher_subjects = subjects
    db.get_face_roster = roster
    classroom.current_session = no_session
    live_classroom.analyze_class = synthetic_findings
    if "_fixture_teacher" not in st.session_state:
        st.session_state.update(
            _fixture_teacher=True, login_type="teacher", user_role="teacher",
            is_logged_in=True, teacher_data={"teacher_id": 6, "name": "Test teacher"},
            current_teacher_tab="take_attendance",
        )

runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
