from pathlib import Path
import pytest
from barrot_agent.science.audio_adapter import BriefGeneratorAdapter
from barrot_agent.science.audio_quality import novelty_score

BRIEF = Path("tracks/builds/genome-1797827945/brief_resolved.json")


@pytest.mark.skipif(not BRIEF.exists(), reason="sample brief missing")
def test_baseline_vs_mutation_novelty_true(tmp_path):
    adapter = BriefGeneratorAdapter()
    base_wav = adapter.render_from_brief(BRIEF, tmp_path / "base", mutation_key=None)
    mut_wav = adapter.render_from_brief(BRIEF, tmp_path / "mut", mutation_key="bpm_up_10pct")
    assert base_wav.exists() and mut_wav.exists()
    n = novelty_score(base_wav, mut_wav)
    assert n["novelty_ok"] is True, f"expected novelty_ok=True, got {n}"
