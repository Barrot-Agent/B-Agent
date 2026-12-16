"""The GPT Actions port must not be a second, unauthenticated GitHub token.

These tests exercise the pure boundary functions in `barrot_agent.gpt_api_auth`
plus static ordering guarantees in `barrot_agent.gpt_api`. No sockets, no keys,
no network.
"""

from __future__ import annotations

import inspect
import json

import pytest

from barrot_agent import gpt_api
from barrot_agent.config import AppConfig
from barrot_agent.gpt_api_auth import (
    MAX_BODY_BYTES,
    SlidingWindowLimiter,
    check_auth,
    parse_body,
    presented_key,
    tls_context,
)

KEY = "test-key-not-a-real-secret"


# --- authentication -----------------------------------------------------------


def test_unset_key_fails_closed_with_503():
    result = check_auth({"Authorization": "Bearer anything"}, None)
    assert result.ok is False
    assert result.status == 503


def test_empty_key_is_treated_as_unset():
    result = check_auth({}, "")
    assert result.ok is False
    assert result.status == 503


def test_missing_header_is_401():
    result = check_auth({}, KEY)
    assert result.ok is False
    assert result.status == 401


def test_bearer_key_is_accepted():
    result = check_auth({"Authorization": f"Bearer {KEY}"}, KEY)
    assert result.ok is True
    assert result.status == 200
    assert result.scheme == "bearer"


def test_x_api_key_header_is_accepted():
    result = check_auth({"X-API-Key": KEY}, KEY)
    assert result.ok is True
    assert result.scheme == "x-api-key"


def test_lowercase_header_names_are_accepted():
    assert check_auth({"authorization": f"Bearer {KEY}"}, KEY).ok is True
    assert check_auth({"x-api-key": KEY}, KEY).ok is True


def test_wrong_key_is_401_and_the_reason_does_not_echo_it():
    result = check_auth({"Authorization": "Bearer wrong"}, KEY)
    assert result.ok is False
    assert result.status == 401
    assert "wrong" not in result.reason


def test_unsupported_scheme_is_401():
    assert check_auth({"Authorization": "Basic dXNlcjpwYXNz"}, KEY).ok is False


def test_presented_key_prefers_bearer():
    key, scheme = presented_key(
        {"Authorization": f"Bearer {KEY}", "X-API-Key": "other"}
    )
    assert (key, scheme) == (KEY, "bearer")


# --- body validation ----------------------------------------------------------

PAYLOAD = json.dumps({"title": "x"}).encode()


def test_valid_json_object_passes():
    result = parse_body(PAYLOAD, "application/json")
    assert result.status == 200
    assert result.body == {"title": "x"}


def test_missing_content_type_is_tolerated_when_body_is_empty():
    assert parse_body(b"", "").status == 200


def test_wrong_content_type_is_415():
    result = parse_body(PAYLOAD, "text/plain")
    assert result.status == 415


def test_oversized_body_is_413():
    result = parse_body(b"{" + b"a" * (MAX_BODY_BYTES + 1) + b"}", "application/json")
    assert result.status == 413


def test_invalid_json_is_400_not_a_traceback():
    result = parse_body(b"{not json", "application/json")
    assert result.status == 400
    assert result.body is None


def test_non_object_json_is_400():
    assert parse_body(b"[1,2,3]", "application/json").status == 400
    assert parse_body(b'"text"', "application/json").status == 400


def test_invalid_utf8_is_400():
    assert parse_body(b"\xff\xfe", "application/json").status == 400


# --- rate limiting ------------------------------------------------------------


def test_limiter_allows_up_to_the_limit_then_refuses():
    limiter = SlidingWindowLimiter(limit=3, window_s=60)
    for moment in (0.0, 1.0, 2.0):
        allowed, retry = limiter.allow("1.2.3.4", now=moment)
        assert allowed is True
        assert retry == 0.0
    allowed, retry = limiter.allow("1.2.3.4", now=3.0)
    assert allowed is False
    assert retry == pytest.approx(57.0)


def test_limiter_is_per_client():
    limiter = SlidingWindowLimiter(limit=1, window_s=60)
    assert limiter.allow("a", now=0.0)[0] is True
    assert limiter.allow("a", now=1.0)[0] is False
    assert limiter.allow("b", now=1.0)[0] is True


def test_limiter_forgets_after_the_window():
    limiter = SlidingWindowLimiter(limit=1, window_s=10)
    assert limiter.allow("a", now=0.0)[0] is True
    assert limiter.allow("a", now=5.0)[0] is False
    assert limiter.allow("a", now=10.1)[0] is True


# --- TLS ----------------------------------------------------------------------


def test_no_certificate_means_no_tls_context():
    assert tls_context(None, None) is None


def test_half_a_certificate_is_a_configuration_error():
    with pytest.raises(ValueError):
        tls_context("cert.pem", None)
    with pytest.raises(ValueError):
        tls_context(None, "key.pem")


# --- schema + ordering --------------------------------------------------------


def test_schema_advertises_bearer_auth_only_when_configured():
    without = gpt_api._openapi_schema(auth_required=False)
    with_auth = gpt_api._openapi_schema(auth_required=True)
    assert "security" not in without
    assert with_auth["security"] == [{"bearerAuth": []}]
    assert with_auth["components"]["securitySchemes"]["bearerAuth"]["scheme"] == "bearer"
    post = with_auth["paths"]["/issues"]["post"]["responses"]
    assert "401" in post and "429" in post and "503" in post


def test_schema_copy_does_not_mutate_the_base():
    before = json.dumps(gpt_api._OPENAPI_SCHEMA, sort_keys=True)
    gpt_api._openapi_schema(auth_required=True)
    assert json.dumps(gpt_api._OPENAPI_SCHEMA, sort_keys=True) == before


def test_post_ordering_is_auth_then_body_then_gate_then_github():
    source = inspect.getsource(gpt_api._build_app)
    body = source.split("def do_POST", 1)[1]
    assert body.index("_authorise") < body.index("_read_raw_body")
    assert body.index("_read_raw_body") < body.index("parse_body")
    assert body.index("parse_body") < body.index("handle_post")


def test_no_data_route_runs_before_auth():
    source = inspect.getsource(gpt_api._build_app)
    get = source.split("def do_GET", 1)[1].split("def do_POST", 1)[0]
    # Public paths return before auth; every other route is behind it.
    assert get.index('"/health"') < get.index("_authorise")
    assert get.index('"/openapi.json"') < get.index("_authorise")
    first_route_after_auth = get.index("/issues")
    assert get.index("_authorise") < first_route_after_auth


def test_config_maps_the_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("GPT_ACTIONS_API_KEY", KEY)
    monkeypatch.setenv("GPT_API_RATE_LIMIT", "7")
    cfg = AppConfig()
    assert cfg.gpt_actions_api_key == KEY
    assert cfg.gpt_api_rate_limit == 7
