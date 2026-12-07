import pytest
from barrot_agent.inbound.transmutation import (
    SPECIALIST_ROLES, get_specialist, shift_specialist, TransmutationError,
)


def test_four_roles_registered():
    assert set(SPECIALIST_ROLES) == {"audio_producer", "xrp_analyst", "hospitality_operator", "security_auditor"}


def test_get_specialist_returns_role():
    r = get_specialist("audio_producer")
    assert r.key == "audio_producer" and "mix" in r.vocabulary


def test_unknown_role_raises():
    with pytest.raises(TransmutationError):
        get_specialist("wizard")


def test_shift_requires_evidence():
    with pytest.raises(TransmutationError):
        shift_specialist(None, "audio_producer", evidence="", reason="test")


def test_shift_requires_reason():
    with pytest.raises(TransmutationError):
        shift_specialist(None, "audio_producer", evidence="user requested audio work", reason="")


def test_shift_returns_record():
    rec = shift_specialist(None, "audio_producer", evidence="user requested a track", reason="audio mission active")
    assert rec["to"]["key"] == "audio_producer"
    assert rec["from"] is None
    assert rec["shift_id"] and rec["timestamp"]


def test_shift_between_roles():
    rec = shift_specialist("xrp_analyst", "audio_producer", evidence="mission rotation", reason="round-robin")
    assert rec["from"]["key"] == "xrp_analyst"
    assert rec["to"]["key"] == "audio_producer"


def test_shift_persists_to_ledger(tmp_path, monkeypatch):
    from pathlib import Path
    ledger_path = tmp_path / "shift_ledger.jsonl"
    import barrot_agent.ingestion.mmi_ledger as ml
    original_init = ml.MMILedger.__init__

    def patched_init(self, path=None):
        original_init(self, path=str(ledger_path))

    monkeypatch.setattr(ml.MMILedger, "__init__", patched_init)
    rec = shift_specialist(None, "security_auditor", evidence="security review requested", reason="audit task")
    assert ledger_path.exists()
    text = ledger_path.read_text(encoding="utf-8")
    assert "SPECIALIST_SHIFT" in text
    assert "security_auditor" in text
    assert rec["shift_id"] in text


def test_current_role_none_initially(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True, exist_ok=True)
    import importlib
    import barrot_agent.inbound.transmutation as tr
    importlib.reload(tr)
    assert tr.current_role() is None


def test_current_role_returns_last(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True, exist_ok=True)
    import importlib
    import barrot_agent.inbound.transmutation as tr
    importlib.reload(tr)
    tr.shift_specialist(None, "audio_producer", evidence="e1", reason="r1")
    tr.shift_specialist("audio_producer", "xrp_analyst", evidence="e2", reason="r2")
    assert tr.current_role() == "xrp_analyst"


def test_current_role_none_initially(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True, exist_ok=True)
    import importlib
    import barrot_agent.inbound.transmutation as tr
    importlib.reload(tr)
    assert tr.current_role() is None


def test_current_role_returns_last(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".barrot" / "mmi").mkdir(parents=True, exist_ok=True)
    import importlib
    import barrot_agent.inbound.transmutation as tr
    importlib.reload(tr)
    tr.shift_specialist(None, "audio_producer", evidence="e1", reason="r1")
    tr.shift_specialist("audio_producer", "xrp_analyst", evidence="e2", reason="r2")
    assert tr.current_role() == "xrp_analyst"
