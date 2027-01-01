"""Process opt-in voice samples and suggest matches for teacher review."""

import io

import librosa
import numpy as np
from resemblyzer import VoiceEncoder, preprocess_wav
import streamlit as st


@st.cache_resource
def load_voice_encoder():
    return VoiceEncoder()


def _speech_vector(encoder, audio):
    if not audio.size or not np.isfinite(audio).all() or not np.any(audio):
        return None
    speech = preprocess_wav(audio)
    if not speech.size or not np.isfinite(speech).all():
        return None
    vector = np.asarray(encoder.embed_utterance(speech))
    if vector.shape != (256,) or not np.isfinite(vector).all() or not np.any(vector):
        return None
    return vector


def get_voice_embedding(audio_bytes):
    try:
        audio, _ = librosa.load(io.BytesIO(audio_bytes), sr=16000)
        vector = _speech_vector(load_voice_encoder(), audio)
        return vector.tolist() if vector is not None else None
    except Exception:
        # The registration form keeps the five accepted photos available for retry.
        return None


def identify_speaker(new_embedding, candidates_dict, threshold=0.65):
    if new_embedding is None or not candidates_dict:
        return None, 0.0

    best_sid = None
    best_score = -1.0
    for sid, stored_embedding in candidates_dict.items():
        if stored_embedding:
            similarity = np.dot(new_embedding, stored_embedding)
            if similarity > best_score:
                best_score = similarity
                best_sid = sid
    if best_score >= threshold:
        return best_sid, best_score
    return None, best_score


def precess_bulk_audio(audio_bytes, candidates_dict, threshold=0.65):
    """Return None for an unusable recording, or a possibly empty match map."""
    try:
        audio, sr = librosa.load(io.BytesIO(audio_bytes), sr=16000)
        segments = librosa.effects.split(audio, top_db=30)
        encoder = load_voice_encoder()
        heard_speech = False
        identified_results = {}
        for start, end in segments:
            if end - start < sr * 0.5:
                continue
            embedding = _speech_vector(encoder, audio[start:end])
            if embedding is None:
                continue
            heard_speech = True
            sid, score = identify_speaker(embedding, candidates_dict, threshold)
            if sid is not None and score > identified_results.get(sid, -1):
                identified_results[sid] = score
        return identified_results if heard_speech else None
    except Exception:
        return None
