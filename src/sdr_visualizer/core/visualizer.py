"""Top-level orchestrator: input -> adapter -> render -> HTML.

Used by the CLI and by `scripts/generate_examples.py` so they go through a
single code path. Pure function: same inputs -> same output (the only
nondeterminism is `meta.generated_at`, which renderer callers can post-
process out for golden tests if needed).
"""

from __future__ import annotations

from sdr_visualizer.adapters.aa import adapt as aa_adapt
from sdr_visualizer.adapters.cja import adapt as cja_adapt
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.models import Implementation
from sdr_visualizer.input.detect import detect_platform, diff_snapshot_tool
from sdr_visualizer.render.renderer import render


def visualize(
    snapshot: dict[str, object],
    *,
    source: str = "<unknown>",
    platform: str | None = None,
    title: str | None = None,
    color_pack: str = "default",
    workspace_usage: dict[str, object] | None = None,
    organization_context: str | None = None,
    company_context: str | None = None,
) -> str:
    """Adapt a parsed snapshot and return the rendered HTML string."""
    if workspace_usage is None:
        if organization_context is not None or company_context is not None:
            raise InvalidSnapshotError("Workspace usage context requires usage evidence")
    elif not organization_context:
        raise InvalidSnapshotError("Workspace usage requires organization context")
    impl = build_implementation(snapshot, source=source, platform=platform)
    if workspace_usage is not None and organization_context:
        from sdr_visualizer.core.workspace_usage import bind_workspace_usage

        impl.supplementary_data["workspace_usage"] = bind_workspace_usage(
            workspace_usage,
            impl,
            organization_context=organization_context,
            company_context=company_context,
        )
    return render(impl, title=title, color_pack=color_pack)


def build_implementation(
    snapshot: dict[str, object],
    *,
    source: str = "<unknown>",
    platform: str | None = None,
) -> Implementation:
    tool = diff_snapshot_tool(snapshot)
    if tool is not None:
        # Checked before the platform is resolved, so --platform gives the same
        # message. The file's own values are not echoed.
        raise InvalidSnapshotError(
            f"this file is an {tool} diff snapshot (written with --snapshot), which "
            "sdr-visualizer does not read; use the SDR JSON file that "
            f"{tool} writes with --format json"
        )
    if platform is None:
        platform = detect_platform(snapshot)
    if platform == "cja":
        return cja_adapt(snapshot, source=source)
    if platform == "aa":
        return aa_adapt(snapshot, source=source)
    raise InvalidSnapshotError(f"unknown platform {platform!r}; expected 'cja' or 'aa'")
