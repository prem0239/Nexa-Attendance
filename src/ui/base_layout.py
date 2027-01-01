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


def dashboard_nav(role, sections):
    key = f"current_{role}_tab"
    active = st.session_state.setdefault(key, next(iter(sections)))
    with st.container(key=f"{role}-nav"):
        for column, (tab, (label, icon)) in zip(
            st.columns(len(sections)), sections.items()
        ):
            if column.button(
                label,
                icon=f":material/{icon}:",
                width="stretch",
                type="primary" if active == tab else "tertiary",
            ):
                if active == "assistant" and tab != active:
                    for field in list(st.session_state):
                        if field.startswith(f"assistant-{role}-"):
                            st.session_state.pop(field, None)
                st.session_state[key] = tab
                st.rerun()
    return active
