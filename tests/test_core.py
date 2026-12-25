"""Core: Observed invariant (P7), Sanitizer (P22 canaries, P24 truncation, P25 counter), usage and cost (P23)."""

from __future__ import annotations

import json
import string

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from traceops.core.sanitize import REDACTED, Sanitizer, allowlist
from traceops.core.types import Availability, Observed
from traceops.core.usage import UsageRecord, usage_span_attributes

pytestmark = pytest.mark.synthetic

ALNUM = string.ascii_letters + string.digits

# ---- Observed (Property 7) ----------------------------------------------------------------------------------


@given(st.sampled_from(list(Availability)), st.one_of(st.none(), st.integers()))
def test_observed_value_present_only_when_it_carries_a_value(av, val):
    carries = av in (Availability.AVAILABLE, Availability.CONFIGURED)
    try:
        o = Observed(av, val)
    except ValueError:
        assert (carries and val is None) or (not carries and val is not None)
    else:
        assert (carries and o.value is not None) or (not carries and o.value is None)


def test_unavailable_is_never_zero():
    o = Observed.unavailable()
    assert o.value is None and o.availability == Availability.UNAVAILABLE


# ---- Sanitizer: canary secrets never survive (Property 22 / 24 in design numbering: no secret reaches any export) ----

noise = st.text(alphabet=string.ascii_letters + " .,-", max_size=30)
key_body = st.text(alphabet=ALNUM, min_size=24, max_size=40)
token_body = st.text(alphabet=ALNUM + "._-", min_size=20, max_size=40).map(lambda s: "Zq9" + s)
hexs = st.text(alphabet="0123456789abcdef", min_size=32, max_size=32)


def _wrap(n1: str, canary: str, n2: str) -> str:
    return f"{n1} {canary} {n2}"


@settings(max_examples=150)
@given(noise, key_body, noise)
def test_api_keys_are_redacted(n1, body, n2):
    assume(body not in n1 and body not in n2)
    s = Sanitizer()
    out = s.sanitize_str(_wrap(n1, "sk-" + body, n2))
    assert body not in out and s.redactions >= 1


@settings(max_examples=150)
@given(noise, token_body, noise)
def test_bearer_tokens_and_authorization_headers_are_redacted(n1, tok, n2):
    assume(tok not in n1 and tok not in n2)
    for text in (f"Bearer {tok}", f"Authorization: Bearer {tok}", f"authorization={tok}"):
        out = Sanitizer().sanitize_str(_wrap(n1, text, n2))
        assert tok not in out


@settings(max_examples=100)
@given(noise, hexs, noise)
def test_dsn_is_redacted(n1, h, n2):
    assume(h not in n1 and h not in n2)
    out = Sanitizer().sanitize_str(_wrap(n1, f"https://{h}@o123.ingest.sentry.io/456", n2))
    assert h not in out


@settings(max_examples=100)
@given(noise, st.text(alphabet=string.ascii_lowercase, min_size=3, max_size=10), noise)
def test_emails_are_redacted(n1, local, n2):
    assume(f"{local}@example.com" not in n1 + n2)
    out = Sanitizer().sanitize_str(_wrap(n1, f"{local}@example.com", n2))
    assert f"{local}@example.com" not in out


@settings(max_examples=100)
@given(st.lists(st.text(alphabet=ALNUM, min_size=8, max_size=20), min_size=3, max_size=6, unique=True))
def test_environment_dumps_are_redacted(values):
    dump = "\n".join(f"VAR_{i}={v}" for i, v in enumerate(values))
    out = Sanitizer().sanitize_str("env follows\n" + dump)
    assert all(v not in out for v in values)


@settings(max_examples=100)
@given(st.text(alphabet=ALNUM, min_size=12, max_size=30), st.sampled_from(["password", "token", "api_key", "secret"]))
def test_key_value_secrets_and_sensitive_keys_are_redacted(secret, key):
    s = Sanitizer()
    assert secret not in s.sanitize_str(f"{key}={secret}")
    out = s.sanitize({"headers": {key: secret}, "ok": "visible"})
    assert secret not in json.dumps(out) and out["ok"] == "visible"


def test_kubernetes_secret_data_is_redacted():
    obj = {"kind": "Secret", "metadata": {"name": "x"}, "data": {"k": "c2VjcmV0LXZhbHVl"}, "stringData": {"a": "plain-secret-value"}}
    s = Sanitizer()
    out = s.sanitize(obj)
    assert "c2VjcmV0LXZhbHVl" not in json.dumps(out) and "plain-secret-value" not in json.dumps(out)
    assert s.redactions == 2


# ---- truncation and counter (Properties 25 and 26 in the design numbering) ---------------------------------------


@settings(max_examples=150)
@given(st.text(max_size=3000), st.integers(min_value=64, max_value=600))
def test_truncation_is_bounded_and_idempotent(text, max_len):
    s = Sanitizer(max_len=max_len)
    once = s.sanitize_str(text)
    assert len(once) <= max_len
    assert Sanitizer(max_len=max_len).sanitize_str(once) == once


@settings(max_examples=100)
@given(st.lists(key_body, min_size=0, max_size=6, unique=True))
def test_redaction_counter_is_exact_and_value_free(bodies):
    text = " ; ".join("sk-" + b for b in bodies) + " plain words"
    s = Sanitizer()
    out = s.sanitize_str(text)
    assert s.redactions == len(bodies)
    assert all(b not in out for b in bodies)
    # a second pass finds nothing new
    s2 = Sanitizer()
    assert s2.sanitize_str(out) == out and s2.redactions == 0


def test_allowlist_keeps_only_named_fields_and_never_defaults():
    assert allowlist({"a": 1, "b": 2, "secret": "x"}, ("a", "missing")) == {"a": 1}
    assert allowlist(None, ("a",)) == {}


def test_redaction_marker_is_not_matched_again():
    s = Sanitizer()
    first = s.sanitize_str("token=abcdefghij1234 and Authorization: Bearer abcdefghij1234")
    assert REDACTED in first and Sanitizer().sanitize_str(first) == first


# ---- usage and cost normalization (Property 23) --------------------------------------------------------------

tok = st.one_of(st.none(), st.integers(min_value=0, max_value=10**6), st.integers(max_value=-1), st.floats(allow_nan=True), st.booleans(), st.text(max_size=3))
cost = st.one_of(st.none(), st.floats(min_value=0, max_value=10, allow_nan=False), st.floats(max_value=-0.0001, allow_nan=False), st.booleans(), st.text(max_size=3))


def _valid_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


@settings(max_examples=300)
@given(tok, tok, tok, cost)
def test_usage_is_never_fabricated(p, c, t, usage_cost):
    u = UsageRecord.from_gateway({"prompt_tokens": p, "completion_tokens": c, "total_tokens": t, "cost": usage_cost})
    assert u.input_tokens.is_available == _valid_int(p)
    assert u.output_tokens.is_available == _valid_int(c)
    if u.input_tokens.is_available:
        assert u.input_tokens.value == p
    if _valid_int(t):
        assert u.total_tokens.value == t and u.total_tokens_source == "reported"
    elif _valid_int(p) and _valid_int(c):
        assert u.total_tokens.value == p + c and u.total_tokens_source == "derived"
    else:
        assert not u.total_tokens.is_available and u.total_tokens_source == "none"
    ok_cost = isinstance(usage_cost, int | float) and not isinstance(usage_cost, bool) and usage_cost >= 0
    assert u.gateway_reported_cost_usd.is_available == ok_cost
    assert u.cost_available == ok_cost
    assert u.sentry_estimated_cost_usd.availability == Availability.UNAVAILABLE


@settings(max_examples=200)
@given(tok, tok, tok, cost)
def test_span_attribute_mapping_never_emits_cost_attributes_or_zeros(p, c, t, usage_cost):
    u = UsageRecord.from_gateway({"prompt_tokens": p, "completion_tokens": c, "total_tokens": t, "cost": usage_cost})
    attrs = usage_span_attributes(u)
    assert not any(k.startswith("gen_ai.cost") for k in attrs)
    assert ("gen_ai.usage.input_tokens" in attrs) == u.input_tokens.is_available
    assert ("traceops.gateway_reported_cost_usd" in attrs) == u.gateway_reported_cost_usd.is_available
    assert attrs["traceops.cost_available"] == u.cost_available


def test_missing_usage_is_unavailable_not_zero():
    u = UsageRecord.from_gateway(None)
    assert not u.input_tokens.is_available and u.input_tokens.value is None
    assert not u.cost_available and u.cost_source == "unavailable"
    d = u.to_dict()
    assert UsageRecord.from_dict(d) == u
