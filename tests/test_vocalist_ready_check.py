from barrot_agent.creative.production_qc import vocalist_ready_check


def _clean():
    return {"peak_dbfs": -1.0, "true_peak_dbtp": -1.0, "clipping_count": 0,
            "phase_correlation": 0.7, "rms_dbfs": -14.0, "dc_offset": 0.001,
            "duration_seconds": 80.0, "stem_peak_dbfs": {"kick": -6.0, "bass": -8.0}}


def test_clean_ready():
    r, b = vocalist_ready_check(_clean())
    assert r is True and b == []


def test_mono_rejected():
    q = _clean(); q["phase_correlation"] = 0.99
    r, b = vocalist_ready_check(q)
    assert not r and any("phase" in x for x in b)


def test_clipping_rejected():
    q = _clean(); q["clipping_count"] = 5
    r, b = vocalist_ready_check(q)
    assert not r and any("clipping" in x for x in b)


def test_quiet_rejected():
    q = _clean(); q["rms_dbfs"] = -21.08
    r, b = vocalist_ready_check(q)
    assert not r and any("RMS" in x for x in b)


def test_inaudible_stem():
    q = _clean(); q["stem_peak_dbfs"] = {"kick": -70.0}
    r, b = vocalist_ready_check(q)
    assert not r and any("kick" in x for x in b)
