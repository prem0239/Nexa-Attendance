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


import numpy as np
from src.screens import student_screen as student
from src.pipelines.face_pipeline import Sample

# Leave the actual widget, image decoder, pose checks and final form intact.
def fake_detect(image):
    assert isinstance(image, Image.Image) and image.mode == "RGB"
    assert image.width > 0
    i = len(st.session_state.face_steps["samples"])
    assert i < 3
    return Sample(np.array([1., (0., .05, -.05)[i]] + [0.] * 126),
                  0, (0., .2, -.2)[i], .5)

def create(name, *, face_embedding, voice_embedding):
    assert name == "Camera Test" and voice_embedding is None
    assert np.allclose(face_embedding, [1.] + [0.] * 127)
    assert not st.session_state.get("saved")
    st.session_state.saved = True
    return [{"name": name, "student_id": 31}]

student.scan_selfie = fake_detect
student.create_student = create
student.get_face_roster = lambda: []
student.get_student_subjects = lambda sid: []
student.get_student_attendance = lambda sid: []
runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
