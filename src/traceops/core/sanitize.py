"""Sanitizer: redaction and truncation applied before any telemetry or report export.

Policy: allowlist first (tools only return allowlisted fields), then pattern redaction, then truncation.
The sanitizer counts redactions but never keeps the redacted values.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"
_NOT_MARKER = r"(?!\[REDACTED\])"

# Patterns are applied in order. Each replaces only the sensitive part and keeps context such as the key name.
_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("dsn", re.compile(r"https?://[A-Za-z0-9]{16,}(?::[A-Za-z0-9]*)?@[A-Za-z0-9.-]+(?::\d+)?/\d+"), REDACTED),
    (
        "authorization",
        re.compile(r"(?i)(\bauthorization\s*[:=]\s*)(?:(?:bearer|basic|token)\s+)?" + _NOT_MARKER + r"[^\s,;\"']+"),
        r"\1" + REDACTED,
    ),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer " + REDACTED),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    ("api_key", re.compile(r"\b(?:sk|rk|pk|rq|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}"), REDACTED),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), REDACTED),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), REDACTED),
    (
        "kv_secret",
        re.compile(
            r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key|access[_-]?key)\s*[:=]\s*)"
            + _NOT_MARKER
            + r"[^\s,;\"']{4,}"
        ),
        r"\1" + REDACTED,
    ),
]

# Three or more consecutive KEY=VALUE lines in upper case look like an environment dump.
_ENV_DUMP = re.compile(r"(?m)(?:^[A-Z][A-Z0-9_]{2,}=[^\n]*(?:\n|$)){3,}")

# A key is sensitive when it contains one of these words as a whole word part. Counters such as "input_tokens" or
# "max_output_tokens_per_call" are not credentials and must survive.
_SENSITIVE_KEY = re.compile(
    r"(?i)(?<![a-z])(passwords?|passwd|secrets?|token|api[_-]?keys?|apikey|authorization|dsn|credentials?|private[_-]?key|cookies?)(?![a-z])"
)
_ENV_KEYS = {"env", "environ", "environment", "envvars", "env_vars"}

# Narrow, schema-aware exception (SMOKE-FINDING-002). These exact keys are known smoke-gate flags whose name contains the
# word "token" but whose value is a boolean. The value is kept ONLY when it really is a bool. Any other type under the
# same key (string, number, mapping, list) goes through the normal credential rule and is redacted. There is no
# exemption by word, and nothing nested below these keys is exempt.
_TYPED_BOOLEAN_KEYS = frozenset({"token_usage_on_every_call"})

_MAX_DEPTH = 12
_TRUNC_RESERVE = 48


class Sanitizer:
    """Stateful only through the redaction counter. `sanitize` is idempotent on its own output."""

    def __init__(self, max_len: int = 2000) -> None:
        self.max_len = max(max_len, 64)
        self.redactions = 0

    # -- strings -----------------------------------------------------------------------------
    def _redact_str(self, s: str) -> str:
        def env_sub(_m: re.Match[str]) -> str:
            self.redactions += 1
            return REDACTED + "\n"

        s = _ENV_DUMP.sub(env_sub, s)
        for _name, pattern, repl in _PATTERNS:
            s, n = pattern.subn(repl, s)
            self.redactions += n
        return s

    def sanitize_str(self, s: str) -> str:
        s = self._redact_str(s)
        if len(s) > self.max_len:
            keep = self.max_len - _TRUNC_RESERVE
            s = s[:keep] + f"…[truncated {len(s) - keep} chars]"
        return s

    # -- structures --------------------------------------------------------------------------
    def sanitize(self, value: Any, _depth: int = 0) -> Any:
        if _depth > _MAX_DEPTH:
            return REDACTED
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, str):
            return self.sanitize_str(value)
        if isinstance(value, bytes | bytearray):
            return f"[{len(value)} bytes]"
        if isinstance(value, Mapping):
            return self._sanitize_mapping(value, _depth)
        if isinstance(value, list | tuple | set | frozenset):
            return [self.sanitize(v, _depth + 1) for v in value]
        return self.sanitize_str(str(value))

    def _sanitize_mapping(self, m: Mapping[Any, Any], depth: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        is_secret_object = m.get("kind") == "Secret"
        for k, v in m.items():
            key = str(k)
            if (is_secret_object and key in ("data", "stringData")) or key.lower() in _ENV_KEYS:
                if v != REDACTED:
                    self.redactions += 1
                out[key] = REDACTED
            elif key in _TYPED_BOOLEAN_KEYS and isinstance(v, bool):
                out[key] = v
            elif _SENSITIVE_KEY.search(key):
                if v != REDACTED and v is not None:
                    self.redactions += 1
                out[key] = REDACTED if v is not None else None
            else:
                out[key] = self.sanitize(v, depth + 1)
        return out


def allowlist(obj: Mapping[str, Any] | None, fields: tuple[str, ...]) -> dict[str, Any]:
    """Keep only the named top-level fields. Missing fields are omitted, never defaulted."""
    if not obj:
        return {}
    return {f: obj[f] for f in fields if f in obj}
