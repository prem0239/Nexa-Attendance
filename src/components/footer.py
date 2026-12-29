from datetime import date

import streamlit as st


def footer():
    st.html(
        f'<div class="site-footer"><span>© {date.today().year} NexaAttend</span>'
        "<span>Built by <strong>Prem Bhoi</strong></span></div>"
    )
