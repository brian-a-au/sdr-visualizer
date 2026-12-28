"""Optional evidence projection and output budgets, independent of graph analysis."""

from __future__ import annotations

import json

from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.workspace_usage import (
    MAX_PAYLOAD_BYTES,
    BoundWorkspaceUsage,
    bind_workspace_usage,
)

# The renderer writes each "<" of the embedded JSON as the six-byte escape
# "\u003c" (render/renderer.py). The usage cap counts that character as one byte.
ESCAPE_EXTRA_BYTES = len("\\u003c") - 1


class ReportSizeError(InvalidSnapshotError):
    """A finished HTML or JSON report is over its limit; the usage evidence is valid."""

    # How many bytes have to go. Set where the size is checked.
    excess = 0


def project_usage(implementation, generated_at):
    bound = implementation.supplementary_data["workspace_usage"]
    if not isinstance(bound, BoundWorkspaceUsage):
        raise InvalidSnapshotError("Workspace usage reserved data must be validated evidence")
    evidence = bound.evidence
    target = evidence["target"]
    # An Implementation is mutable: recheck its current identity before projecting.
    current = bind_workspace_usage(
        evidence,
        implementation,
        organization_context=target["ims_org_id"],
        company_context=target.get("global_company_id"),
    )
    return current.project(generated_at)


def check_artifact_size(payload, text, *, kind):
    """Apply optional-usage limits without changing legacy report acceptance."""
    if "workspace_usage" not in payload:
        return
    usage_text = json.dumps(payload["workspace_usage"], ensure_ascii=False, allow_nan=False)
    usage_size = len(usage_text.encode("utf-8"))
    if usage_size > MAX_PAYLOAD_BYTES:
        _oversize("normalized usage", usage_size, MAX_PAYLOAD_BYTES)
    limit = 16_000_000
    exclusive = False
    if kind == "html":
        count = payload["meta"]["component_count"]
        if count <= 2000 and len(payload["graph"]["edges"]) <= 8000:
            limit = next(
                cap
                for size, cap in (
                    (100, 2_000_000),
                    (500, 2_000_000),
                    (1000, 4_000_000),
                    (2000, 8_000_000),
                )
                if count <= size
            )
            if "changes" in payload or "trend" in payload:
                limit += 500_000
            exclusive = True
    size = len(text.encode("utf-8"))
    if kind == "html":
        # Count the usage text as its own cap does, so that "<" characters in
        # project names or IDs cannot push usage within its cap over this limit.
        # Snapshot text is still counted as written.
        size -= ESCAPE_EXTRA_BYTES * usage_text.count("<")
    if size > limit or (exclusive and size == limit):
        _oversize(kind, size, limit, ReportSizeError)


def _oversize(kind, size, limit, error=InvalidSnapshotError):
    failure = error(
        f"Workspace usage {kind} is {size:,} bytes; limit {limit:,}. "
        "Choose a narrower component/project scope or omit optional usage."
    )
    if isinstance(failure, ReportSizeError):
        failure.excess = size - limit + 1
    raise failure
