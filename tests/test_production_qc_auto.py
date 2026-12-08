import wave
import pytest
from barrot_agent.creative.production_qc import analyze_wav

def test_analyze_wav_peak_dbfs(tmp_path):
    wav_path = tmp_path / "test.wav"
    # Create 1 second of silence at 44.1kHz
    sample_rate = 44100
    duration_sec = 1
    num_frames = sample_rate * duration_sec
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        # write silent frames
        wf.writeframes(b'\x00\x00' * num_frames)
    result = analyze_wav(str(wav_path))
    assert 'peak_dbfs' in result
