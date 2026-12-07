import pytest
from barrot_agent.rsi.budget import Budget, BudgetExhausted


def test_charge_within_limits():
    b = Budget(max_tokens=100, max_compute_units=10, max_seconds=60)
    b.charge_tokens(50)
    b.charge_compute(5)
    assert b.tokens_used == 50
    assert b.compute_units_used == 5
    assert b.remaining()["tokens"] == 50


def test_token_exhaustion_raises():
    b = Budget(max_tokens=10)
    b.charge_tokens(5)
    with pytest.raises(BudgetExhausted, match="token budget"):
        b.charge_tokens(10)


def test_compute_exhaustion_raises():
    b = Budget(max_compute_units=3)
    with pytest.raises(BudgetExhausted, match="compute budget"):
        b.charge_compute(5)


def test_negative_charge_rejected():
    b = Budget()
    with pytest.raises(ValueError):
        b.charge_tokens(-1)
    with pytest.raises(ValueError):
        b.charge_compute(-1)


def test_time_check():
    b = Budget(max_seconds=0.0)
    # 0 seconds elapsed is borderline; wait a hair
    import time; time.sleep(0.01)
    with pytest.raises(BudgetExhausted, match="time budget"):
        b.check_time()


def test_remaining_never_negative():
    b = Budget(max_tokens=10, max_compute_units=2)
    b.charge_tokens(10)
    b.charge_compute(2)
    rem = b.remaining()
    assert rem["tokens"] == 0
    assert rem["compute_units"] == 0
