from html import escape
from pathlib import Path

import streamlit as st

UI_DIR = Path(__file__).parent
MARK = UI_DIR / "mark.svg"


def style_base_layout():
    st.html(UI_DIR / "theme.css")


def auth_heading(title, description):
    st.image(UI_DIR / "portals.webp", width="stretch")
    st.html(
        f'<div class="auth-heading"><h1>{escape(title)}</h1>'
        f"<p>{escape(description)}</p></div>"
    )


def dashboard_heading(role, name):
    st.html(
        f'<div class="dashboard-heading"><span>{escape(role)} portal</span>'
        f"<h1>Welcome, {escape(str(name))}</h1></div>"
    )


def empty_state(title, description):
    st.html(
        f'<div class="empty-state"><h3>{escape(title)}</h3>'
        f"<p>{escape(description)}</p></div>"
    )
