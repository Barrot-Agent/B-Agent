import pytest

np = pytest.importorskip("numpy")
from barrot_agent.creative.mix_master import mix_and_master

def test_mix_and_master_no_nans():
    # mix_and_master expects 1D (n,) or 2D (n, channels) arrays.
    # 44100 samples at 44.1kHz = 1 second of audio.
    silent_stems = {
        "kick": np.zeros(44100, dtype=np.float32),
        "snare": np.zeros(44100, dtype=np.float32),
        "bass": np.zeros(44100, dtype=np.float32)
    }
    
    final_mix, report = mix_and_master(silent_stems, sr=44100)
    
    assert isinstance(final_mix, np.ndarray), "Final mix should be an ndarray"
    assert not np.isnan(final_mix).any(), "Final mix contains NaN values"
    assert final_mix.shape == (44100, 2), f"Unexpected shape: {final_mix.shape}"
