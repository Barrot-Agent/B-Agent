import numpy as np  # noqa
from barrot_agent.science.audio_quality import write_wav, musicality_score


def _sine(freq, sr=44100, dur=2.0):
    t = np.linspace(0, dur, int(sr * dur), endpoint=False)
    s = np.sin(2 * np.pi * freq * t)
    return np.stack([s, s])


def test_identical_wavs_high_scores(tmp_path):
    wav = tmp_path / "x.wav"
    write_wav(wav, _sine(440), 44100)
    m = musicality_score(wav, wav)
    assert m["harmony_similarity"] > 0.99
    assert m["timbre_similarity"] > 0.9


def test_different_pitch_class_lower_harmony(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    write_wav(a, _sine(440), 44100)
    write_wav(b, _sine(523.25), 44100)
    m = musicality_score(a, b)
    assert m["harmony_similarity"] < 0.9


def test_different_length_structure(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    write_wav(a, _sine(440, dur=2.0), 44100)
    write_wav(b, _sine(440, dur=3.0), 44100)
    m = musicality_score(a, b)
    assert 0.0 <= m["structure_similarity"] <= 1.0
    assert isinstance(m["musicality_score"], float)
