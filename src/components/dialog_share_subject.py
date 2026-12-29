import io

import segno
import streamlit as st


@st.dialog("Share subject")
def share_subject_dialog(subject_name, subject_code):
    app_domain = "nexaattend-main.streamlit.app"
    join_url = f"https://{app_domain}/?join_code={subject_code}"
    qr = segno.make(join_url)
    out = io.BytesIO()
    qr.save(out, kind="png", scale=10, border=4)

    st.text(subject_name)
    st.write("Students can scan the QR code, open the link or enter the subject code.")
    with st.container(horizontal_alignment="center"):
        st.image(out.getvalue(), width=205)

    st.caption("Subject code")
    st.code(subject_code, language="text")
    st.caption("Invitation link")
    st.code(join_url, language="text", wrap_lines=True)
