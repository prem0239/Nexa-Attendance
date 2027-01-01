"""Check recording failure paths without a microphone or a student database."""

import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np


class VoiceProcessingTest(unittest.TestCase):
    def setUp(self):
        # Isolate heavy model dependencies from other Streamlit test modules.
        self.audio, self.models = Mock(), Mock()
        ui = Mock()
        ui.cache_resource = lambda fn: fn
        path = Path(__file__).resolve().parents[1] / "src/pipelines/voice_pipeline.py"
        spec = spec_from_file_location("isolated_voice", path)
        self.voice = module_from_spec(spec)
        with patch.dict(sys.modules, {
            "resemblyzer": self.models, "librosa": self.audio, "streamlit": ui,
        }):
            spec.loader.exec_module(self.voice)
        signal = np.ones(16000, dtype=np.float32)
        self.audio.load.return_value = signal, 16000
        self.audio.effects.split.return_value = [(0, 16000)]
        self.models.preprocess_wav.return_value = signal
        self.sample = np.array([1.0] + [0.0] * 255)
        self.encoder = self.models.VoiceEncoder.return_value
        self.encoder.embed_utterance.return_value = self.sample
        self.roster = {7: self.sample.tolist()}

    def test_loading_failure_does_not_generate_review_results(self):
        self.models.VoiceEncoder.side_effect = RuntimeError("model unavailable")
        self.assertIsNone(self.voice.get_voice_embedding(b"clip"))
        self.assertIsNone(self.voice.precess_bulk_audio(b"clip", self.roster))

    def test_empty_silent_and_nonfinite_samples_are_not_profiles(self):
        for value in (np.zeros(16000), np.array([]), np.array([np.nan])):
            self.audio.load.return_value = value, 16000
            self.assertIsNone(self.voice.get_voice_embedding(b"clip"))
            self.assertIsNone(self.voice.precess_bulk_audio(b"clip", self.roster))
        self.encoder.embed_utterance.assert_not_called()

    def test_discard_invalid_model_results(self):
        for value in (np.ones(128), np.zeros(256), np.full(256, np.nan)):
            self.encoder.embed_utterance.return_value = value
            self.assertIsNone(self.voice.get_voice_embedding(b"clip"))
            self.assertIsNone(self.voice.precess_bulk_audio(b"clip", self.roster))

    def test_recognized_speech_and_no_match_are_distinct_from_failure(self):
        self.assertEqual(self.voice.get_voice_embedding(b"clip"), self.roster[7])
        self.assertEqual(self.voice.precess_bulk_audio(b"clip", self.roster), {7: 1.0})
        self.encoder.embed_utterance.return_value = np.roll(self.sample, 1)
        self.assertEqual(self.voice.precess_bulk_audio(b"clip", self.roster), {})
