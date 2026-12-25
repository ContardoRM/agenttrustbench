"""Evidence-token file: preflight validation and narrowly scoped cleanup. No token value is ever returned, logged or
written anywhere by this module.

Limits, stated plainly:
- The remaining lifetime comes from the `exp` claim decoded locally WITHOUT signature verification. It is an indicator
  of when the token will stop working, not evidence that the token is authentic. Authenticity and usability are
  established only by the API server accepting it (the usability check in `traceops run`).
- Deleting the file does not invalidate the token in Kubernetes. The token stays valid until `exp`. Invalidation needs
  deleting the RoleBinding or ClusterRoleBinding, or deleting and recreating the ServiceAccount (rollback).
- If the orchestrator is killed with SIGKILL, runs out of memory or the host fails, the cleanup does not run and the file
  remains until the operator removes it (`traceops cleanup-credential`). Its exposure is bounded by the mode 0600 file,
  the 0700 directory and the token's short duration.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_TOKEN_BYTES = 16 * 1024
#: A Phase is at most 15 runs x 245 s plus cooldowns and replacements; the token must outlive it.
PHASE_TOKEN_MIN_LIFETIME_S = 90 * 60


@dataclass
class TokenCheck:
    ok: bool
    path: str
    problems: list[str] = field(default_factory=list)
    lifetime_remaining_s: float | None = None  # indicator only, from the unverified `exp` claim
    lifetime_source: str = "unavailable"
    identity: tuple[int, int] | None = None  # (st_dev, st_ino) at validation, used to delete only this file

    def public(self) -> dict[str, Any]:
        """Safe to store in a manifest: no token value, no claims other than the lifetime indicator."""
        return {"ok": self.ok, "path": self.path, "problems": list(self.problems), "lifetime_remaining_s_indicator": self.lifetime_remaining_s,
                "lifetime_source": self.lifetime_source, "authenticity": "not established locally; established by the API server accepting the token"}


def _uid_of(user: str | None) -> int | None:
    if not user:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_uid
    except (KeyError, ImportError):
        return None


def _exp_claim(raw: str) -> float | None:
    parts = raw.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, TypeError):
        return None
    exp = payload.get("exp") if isinstance(payload, dict) else None
    return float(exp) if isinstance(exp, int | float) else None


def preflight_evidence_token(
    path: str | Path,
    *,
    operator_uid: int,
    agent_user: str | None = "traceops-agent",
    agent_uid: int | None = None,
    min_lifetime_s: float = PHASE_TOKEN_MIN_LIFETIME_S,
    now: float | None = None,
) -> TokenCheck:
    p = Path(path)
    chk = TokenCheck(ok=False, path=str(p))
    agent_uid = agent_uid if agent_uid is not None else _uid_of(agent_user)
    try:
        st = os.lstat(p)
    except OSError:
        chk.problems.append("missing")
        return chk
    if stat.S_ISLNK(st.st_mode):
        chk.problems.append("symlink")
        return chk
    if not stat.S_ISREG(st.st_mode):
        chk.problems.append("not_a_regular_file")
        return chk
    if st.st_uid != operator_uid:
        chk.problems.append("not_owned_by_operator")
    if stat.S_IMODE(st.st_mode) != 0o600:
        chk.problems.append("mode_not_0600")
    if st.st_nlink != 1:
        chk.problems.append("hard_linked")
    if agent_uid is not None and st.st_uid == agent_uid:
        chk.problems.append("owned_by_agent_user")
    try:
        pst = os.lstat(p.parent)
    except OSError:
        chk.problems.append("parent_missing")
        pst = None
    if pst is not None:
        if stat.S_ISLNK(pst.st_mode):
            chk.problems.append("parent_is_symlink")
        if pst.st_uid not in (operator_uid, 0):
            chk.problems.append("parent_not_owned_by_operator_or_root")
        if pst.st_mode & 0o022:
            chk.problems.append("parent_writable_by_group_or_others")
        if pst.st_mode & 0o007:
            chk.problems.append("parent_accessible_by_others")  # the agent user is neither the owner nor in the group
        if agent_uid is not None and pst.st_uid == agent_uid:
            chk.problems.append("parent_owned_by_agent_user")
    if not 0 < st.st_size <= MAX_TOKEN_BYTES:
        chk.problems.append("size_out_of_range")
    else:
        try:
            fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "r", encoding="utf-8") as f:
                raw = f.read().strip()
        except OSError:
            chk.problems.append("unreadable")
            raw = ""
        if raw and any(ch.isspace() for ch in raw):
            chk.problems.append("not_a_single_token")
        exp = _exp_claim(raw) if raw else None
        if exp is not None:
            chk.lifetime_remaining_s = exp - (now if now is not None else time.time())
            chk.lifetime_source = "unverified_exp_claim"
            if chk.lifetime_remaining_s < min_lifetime_s:
                chk.problems.append("lifetime_shorter_than_phase")
        del raw
    chk.identity = (st.st_dev, st.st_ino)
    chk.ok = not chk.problems
    return chk


def remove_credential_file(path: str | Path, identity: tuple[int, int] | None) -> dict[str, Any]:
    """Delete exactly the file that was validated, nothing else. Refuses if the path is now a symlink, not a regular
    file, or a different file (another inode). Never removes a directory."""
    p = Path(path)
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return {"deleted": False, "reason": "already_absent", "kubernetes_token_invalidated": False}
    except OSError:
        return {"deleted": False, "reason": "unreadable", "kubernetes_token_invalidated": False}
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return {"deleted": False, "reason": "not_a_regular_file", "kubernetes_token_invalidated": False}
    if identity is not None and (st.st_dev, st.st_ino) != tuple(identity):
        return {"deleted": False, "reason": "file_changed_since_validation", "kubernetes_token_invalidated": False}
    try:
        os.unlink(p)
    except OSError:
        return {"deleted": False, "reason": "unlink_failed", "kubernetes_token_invalidated": False}
    return {"deleted": True, "reason": "removed", "kubernetes_token_invalidated": False,
            "note": "the file is gone; the token itself stays valid until it expires or its binding or service account is deleted"}
