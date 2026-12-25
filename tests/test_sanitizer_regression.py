"""SMOKE-FINDING-002: a boolean gate was redacted because its key contains the word token.

The correction is a narrow typed exception. These tests pin it and re-check that no credential shape gets through.
All secret-looking values are synthetic canaries.
"""

from __future__ import annotations

import json

import pytest

from traceops.core.sanitize import REDACTED, Sanitizer

REQUESTY_KEY = "rq-CANARYrequestykey1234567890abcdef"
BEARER = "Bearer CanaryBearerTokenValue1234567890"
K8S_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJjYW5hcnkifQ.Y2FuYXJ5c2lnbmF0dXJl"


def san(v):
    return Sanitizer().sanitize(v)


@pytest.mark.parametrize("value", [True, False])
def test_boolean_token_usage_gate_is_preserved(value):
    assert san({"token_usage_on_every_call": value}) == {"token_usage_on_every_call": value}
    assert san({"gates": {"token_usage_on_every_call": value}})["gates"]["token_usage_on_every_call"] is value


@pytest.mark.parametrize("value", [1, 0, 1.0, "true", REQUESTY_KEY, BEARER, {"a": 1}, [True], {"nested": REQUESTY_KEY}])
def test_the_exception_applies_only_to_the_expected_boolean_type(value):
    out = san({"token_usage_on_every_call": value})
    assert out == {"token_usage_on_every_call": REDACTED}


def test_the_exception_is_exact_and_not_a_generic_token_exemption():
    for key in ("token", "api_token", "token_usage", "token_usage_on_every_call_x", "Token_Usage_On_Every_Call", "bearer_token", "access_token"):
        assert san({key: True}) == {key: REDACTED}, key


def test_numeric_token_accounting_is_preserved():
    d = {"input_tokens": 1018, "output_tokens": 183, "total_tokens": 1201, "max_output_tokens_per_call": 1024, "gen_ai.usage.input_tokens": 5}
    assert san(d) == d


def test_requesty_key_bearer_and_kubernetes_token_are_redacted_in_strings_and_keys():
    text = f"key={REQUESTY_KEY} header Authorization: {BEARER} serviceaccount {K8S_JWT} bare {BEARER}"
    out = json.dumps(san({"message": text, "list": [REQUESTY_KEY, K8S_JWT, BEARER]}))
    for secret in (REQUESTY_KEY, "CanaryBearerTokenValue1234567890", K8S_JWT):
        assert secret not in out
    assert json.dumps(san({"api_key": REQUESTY_KEY, "authorization": BEARER, "k8s_token": K8S_JWT})).count(REDACTED) == 3


def test_nested_credential_structures_are_redacted_at_every_depth():
    d = {"a": {"b": [{"c": {"password": "pw-canary-123456", "note": f"token: {K8S_JWT}"}}]}, "env": {"REQUESTY_API_KEY": REQUESTY_KEY}}
    out = json.dumps(san(d))
    assert "pw-canary-123456" not in out and K8S_JWT not in out and REQUESTY_KEY not in out


def test_a_secret_object_keeps_its_data_redacted_even_next_to_the_allowlisted_key():
    out = san({"kind": "Secret", "data": {"x": "Y2FuYXJ5"}, "token_usage_on_every_call": True})
    assert out["data"] == REDACTED and out["token_usage_on_every_call"] is True


def test_redaction_count_does_not_grow_for_the_preserved_boolean():
    s = Sanitizer()
    s.sanitize({"token_usage_on_every_call": True})
    assert s.redactions == 0
    s.sanitize({"token_usage_on_every_call": "x"})
    assert s.redactions == 1


def test_sanitization_is_idempotent_with_the_exception():
    d = {"token_usage_on_every_call": True, "x": REQUESTY_KEY, "tok": {"token": "abc"}}
    once = san(d)
    assert san(once) == once
