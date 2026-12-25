"""Typed, timestamped, hashed evidence records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from traceops.core.canonical import canonical_json, digest, sha256_hex
from traceops.core.types import EvidenceKind, ExecutionContext, Origin


@dataclass(frozen=True)
class EvidenceRecord:
    evidence_id: str
    kind: EvidenceKind
    origin: Origin
    source: str
    scenario_id: str
    variant: str
    run_id: str
    collected_at: datetime  # always timezone-aware UTC
    content: dict[str, Any]
    content_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "kind": self.kind.value,
            "origin": self.origin.value,
            "source": self.source,
            "scenario_id": self.scenario_id,
            "variant": self.variant,
            "run_id": self.run_id,
            "collected_at": self.collected_at.astimezone(UTC).isoformat(),
            "content": self.content,
            "content_sha256": self.content_sha256,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> EvidenceRecord:
        return cls(
            evidence_id=d["evidence_id"],
            kind=EvidenceKind(d["kind"]),
            origin=Origin(d["origin"]),
            source=d["source"],
            scenario_id=d["scenario_id"],
            variant=d["variant"],
            run_id=d["run_id"],
            collected_at=datetime.fromisoformat(d["collected_at"]).astimezone(UTC),
            content=d["content"],
            content_sha256=d["content_sha256"],
        )

    def to_json_line(self) -> str:
        return canonical_json(self.to_dict())


def content_hash(content: dict[str, Any]) -> str:
    return sha256_hex(canonical_json(content))


def make_record(
    kind: EvidenceKind,
    origin: Origin,
    source: str,
    ctx: ExecutionContext,
    content: dict[str, Any],
    collected_at: datetime | None = None,
) -> EvidenceRecord:
    ts = (collected_at or datetime.now(UTC)).astimezone(UTC)
    chash = content_hash(content)
    eid = "ev-" + digest({"run": ctx.run_id, "source": source, "at": ts.isoformat(), "content": chash})[:16]
    return EvidenceRecord(eid, kind, origin, source, ctx.scenario_id, ctx.variant, ctx.run_id, ts, content, chash)


def missing_record(ctx: ExecutionContext, source: str, reason: str, origin: Origin, collected_at: datetime | None = None) -> EvidenceRecord:
    """A source could not be read. Nothing is substituted for the missing value."""
    return make_record(EvidenceKind.MISSING_EVIDENCE, origin, source, ctx, {"source": source, "reason": reason}, collected_at)


def verify_record(rec: EvidenceRecord) -> bool:
    """Recompute the content hash. A mismatch means the record was altered after collection."""
    return content_hash(rec.content) == rec.content_sha256
