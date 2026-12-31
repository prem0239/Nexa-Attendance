from html import escape

import streamlit as st

from src.analytics import percentage


def subject_card(subject, attendance=None):
    """Render the details above each subject's native action button."""
    name = escape(str(subject["name"]))
    code = escape(str(subject["subject_code"]))
    section = escape(str(subject["section"]))
    if attendance is None:
        details = (
            '<div class="subject-stats">'
            f"<span><b>{subject['total_students']}</b> Students</span>"
            f"<span><b>{subject['total_classes']}</b> Classes</span></div>"
        )
    elif attendance["total"]:
        attended, total = attendance["attended"], attendance["total"]
        percent = percentage(attended, total)
        details = (
            '<div class="subject-stats">'
            f"<span>Attended <b>{attended} of {total}</b> classes</span>"
            f"<b>{percent}</b></div>"
            f'<progress aria-label="Attendance" value="{attended}" max="{total}"></progress>'
        )
    else:
        details = "<p>No attendance recorded yet.</p>"

    st.html(
        f'<div class="subject"><div class="subject-meta">'
        f"<strong>{code}</strong>Section {section}</div>"
        f"<h3>{name}</h3>{details}</div>"
    )
