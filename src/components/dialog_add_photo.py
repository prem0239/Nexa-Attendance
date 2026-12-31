import streamlit as st
from PIL import Image

from src.pipelines.face_pipeline import read_photo


def add_images(files):
    try:
        photos = [read_photo(file) for file in files]
    except (OSError, Image.DecompressionBombError, ValueError):
        st.warning("Use readable JPG or PNG photos of 25 megapixels or less.")
        return
    st.session_state.attendance_images.extend(photos)
    st.session_state.photo_widget_gen += 1
    st.rerun()


@st.dialog("Add class photos")
def add_photos_dialog():
    st.write("Include everyone in the frame. You can add more than one photo.")
    st.session_state.setdefault("photo_widget_gen", 0)
    generation = st.session_state.photo_widget_gen
    source = st.radio(
        "Photo source",
        ["camera", "upload"],
        format_func={"camera": "Camera", "upload": "Upload photos"}.get,
        horizontal=True,
        label_visibility="collapsed",
        key="photo_tab",
    )

    if source == "camera":
        photo = st.camera_input(
            "Class photo", label_visibility="collapsed", key=f"dialog_cam_{generation}"
        )
        if photo:
            add_images([photo])
    else:
        uploaded_files = st.file_uploader(
            "Choose JPG or PNG photos",
            type=["jpg", "png", "jpeg"],
            accept_multiple_files=True,
            key=f"dialog_upload_{generation}",
        )
        if uploaded_files:
            add_images(uploaded_files)

    images = st.session_state.attendance_images
    if images:
        st.caption(f"Photos added so far · {len(images)}")
        gallery = st.columns(4)
        for i, image in enumerate(images):
            gallery[i % 4].image(image, width="stretch")

    if st.button("Done", type="primary", width="stretch"):
        st.rerun()
