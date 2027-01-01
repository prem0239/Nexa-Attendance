from uuid import uuid4

import streamlit as st
from src.database.config import supabase

from src.components.dialog_attendance_results import review_editor
from src.pipelines.voice_pipeline import precess_bulk_audio


def _reset_recording():
    st.session_state.pop("voice_attendance_results", None)


@st.dialog("Voice attendance", width="large")
def voice_attendance_dialog(selected_subject_id):
    st.write(
        "Ask students to say “I’m present” one at a time, with a short pause between voices. Only students with a voice sample can be recognized."
    )

    audio_data = st.audio_input("Record roll call", on_change=_reset_recording)
    if not audio_data:
        _reset_recording()

    if st.button(
        "Analyze audio", width="stretch", type="primary", disabled=not audio_data
    ):
        _reset_recording()
        with st.spinner("Checking voices…"):
            enrolled_res = (
                supabase.table("subject_students")
                .select("student_id, students(student_id,name,voice_embedding)")
                .eq("subject_id", selected_subject_id)
                .execute()
            )
            enrolled_students = enrolled_res.data

            if not enrolled_students:
                st.warning("No students are enrolled in this subject yet.")
                return
            candidates_dict = {
                s["students"]["student_id"]: s["students"]["voice_embedding"]
                for s in enrolled_students
                if s["students"].get("voice_embedding")
            }

            if not candidates_dict:
                st.error(
                    "None of the enrolled students have added a voice sample. Use class photos instead."
                )

                return

            detected_scores = precess_bulk_audio(audio_data.getvalue(), candidates_dict)
            if detected_scores is None:
                st.error(
                    "Couldn’t process the roll call. Record it again or use another "
                    "attendance method. No attendance was saved."
                )
                return
            results = []
            for node in enrolled_students:
                student = node["students"]
                score = detected_scores.get(student["student_id"], 0.0)
                results.append(
                    {
                        "Name": student["name"],
                        "ID": student["student_id"],
                        "Source": f"Voice {score:.2f}"
                        if score > 0
                        else "No voice match",
                        "Status": "Present" if score > 0 else "Review",
                    }
                )
            st.session_state.voice_attendance_results = (
                results,
                selected_subject_id,
                str(uuid4()),
            )
    if st.session_state.get("voice_attendance_results"):
        rows, subject_id, token = st.session_state.voice_attendance_results
        if subject_id == selected_subject_id:
            st.write("Check voice matches and set each remaining status before saving.")
            review_editor(rows, subject_id, token)
