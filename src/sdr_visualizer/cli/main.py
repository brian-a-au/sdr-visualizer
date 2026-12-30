"""CLI entry point.

Wires all four input modes:
  Mode 1: file path
  Mode 2: snapshot directory (latest, or `--at TIMESTAMP`)
  Mode 3: shell out to cja_auto_sdr (`--dataview ID`) or aa_auto_sdr (`--rsid ID`)
  Mode 4: stdin (path argument is `-`)
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdr_visualizer import __version__
from sdr_visualizer.adapters import aa as aa_adapter
from sdr_visualizer.adapters import cja as cja_adapter
from sdr_visualizer.analysis.diff import diff_implementations
from sdr_visualizer.analysis.trend import Trend, TrendBuilder
from sdr_visualizer.cli.exit_codes import (
    INPUT_VALIDATION_ERROR,
    RUNTIME_ERROR,
    SUCCESS,
)
from sdr_visualizer.cli.output_safety import paths_alias
from sdr_visualizer.core.collection_pause import cyclic_collection_paused
from sdr_visualizer.core.exceptions import (
    InvalidSnapshotError,
    UnknownPlatformError,
)
from sdr_visualizer.core.interrupts import interrupt_on_termination
from sdr_visualizer.core.models import Implementation
from sdr_visualizer.core.terminal import say
from sdr_visualizer.core.visualizer import build_implementation
from sdr_visualizer.input.loader import STDIN_TOKEN, list_snapshot_candidates, load_snapshot
from sdr_visualizer.input.series import list_snapshot_series
from sdr_visualizer.input.shell_out import shell_aa, shell_cja
from sdr_visualizer.render.color_packs import COLOR_PACK_CODES
from sdr_visualizer.render.data_payload import Payload
from sdr_visualizer.render.renderer import build_payload_with_options, render_payload

# Q4 (1.0.0): above the largest published tier the report is still valid, but its
# speed and size have no guarantee
# (simplified rendering; the graph view already needs --max-graph-nodes
# opt-in past 1,000 nodes). Warn — never refuse — on valid input.
EXTREME_SIZE_WARNING = 20_000
_FILENAME_TOKEN_MAX_LENGTH = 80
_WINDOWS_RESERVED_NAMES = {
    "aux",
    "clock$",
    "com1",
    "com2",
    "com3",
    "com4",
    "com5",
    "com6",
    "com7",
    "com8",
    "com9",
    "con",
    "lpt1",
    "lpt2",
    "lpt3",
    "lpt4",
    "lpt5",
    "lpt6",
    "lpt7",
    "lpt8",
    "lpt9",
    "nul",
    "prn",
}
_UNSAFE_FILENAME_RUN = re.compile(r"[^A-Za-z0-9._-]+")


_STDIN_BASELINE_ERROR = "--compare-to does not accept stdin ('-'); pass a file or directory"


class _ArgumentParser(argparse.ArgumentParser):  # noqa: TID251
    """Remap argparse's exit 2 to the public 0/1/3 CLI contract."""

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)  # noqa: TID251
        say(f"{self.prog}: error: {message}")
        raise SystemExit(INPUT_VALIDATION_ERROR)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not _exactly_one_input_source(args):
        parser.error(
            "provide exactly one of: snapshot path/directory/'-', --dataview ID, or --rsid ID"
        )
    for option in ("at", "compare_to", "dataview", "json", "output", "rsid"):
        # An unset shell variable arrives as an empty value.
        if getattr(args, option) == "":
            parser.error(f"--{option.replace('_', '-')} needs a value; it is empty")
    if args.title is not None and not _encodable(args.title):
        parser.error("--title contains characters that are not valid Unicode text")
    if args.trend and args.compare_to:
        parser.error("--trend and --compare-to are mutually exclusive")
    if args.trend and (args.dataview or args.rsid):
        parser.error("--trend applies only to snapshot directories")
    if args.profile is not None:
        from sdr_visualizer.usage.credential_source import PROFILE_NAME_RULE, valid_profile_name

        # The name is checked before any path is built or any child is started.
        if not valid_profile_name(args.profile):
            parser.error("--profile is not valid: " + PROFILE_NAME_RULE)
        if not (args.dataview or args.rsid or args.collect_workspace_usage):
            parser.error("--profile requires --dataview, --rsid or --collect-workspace-usage")
        if args.workspace_usage_config is not None:
            parser.error("--profile and --workspace-usage-config cannot be used together")
    if (args.dataview or args.rsid) and args.platform:
        # Mode 3 already fixes the platform (--dataview -> CJA, --rsid -> AA);
        # honoring --platform here could force a mismatched adapter. Ignore it
        # with a warning, mirroring how --at is handled for these modes.
        say(
            "sdr-visualizer: --platform does not apply to --dataview / --rsid "
            "(the mode selects the platform); ignoring",
        )
        args.platform = None

    usage_enabled = args.collect_workspace_usage or args.workspace_usage is not None
    live = bool(args.dataview or args.rsid)
    if not usage_enabled and not live:
        with cyclic_collection_paused():
            return _run(args, usage_enabled=False, live=False)
    replay = not live and not args.collect_workspace_usage
    # A signal can arrive at any moment of a long run, also while it writes.
    with interrupt_on_termination(), cyclic_collection_paused() if replay else nullcontext():
        try:
            return _run(args, usage_enabled=usage_enabled, live=live)
        except KeyboardInterrupt:
            say(
                "sdr-visualizer: interrupted while writing; a file that was already "
                "replaced is complete",
            )
            return RUNTIME_ERROR


def _run(args: argparse.Namespace, *, usage_enabled: bool, live: bool) -> int:
    usage = None
    usage_output_path = None

    def report(kind: str, text: str) -> None:
        if kind == "info" and args.quiet:
            return
        prefix = "" if kind == "info" else f"{kind}: "
        say(f"sdr-visualizer: {prefix}{text}")

    if live and not usage_enabled:
        for value in (args.output, args.json):
            problem = _why_not_writable(Path(value)) if value else None
            if problem:
                # The same exit code as a failed write, but before the export.
                say(
                    f"sdr-visualizer: could not write {value}: {problem}",
                )
                return RUNTIME_ERROR
    try:
        if usage_enabled or any(
            getattr(args, name) is not None
            for name in (
                "workspace_usage_config",
                "workspace_usage_scope",
                "workspace_usage_project",
                "workspace_usage_component",
                "workspace_usage_output",
            )
        ):
            from sdr_visualizer.cli import workspace_usage as usage_cli

            usage_cli.validate_options(args)
            known_outputs = []
            for role, value in (
                ("HTML output", args.output),
                ("JSON output", args.json),
                ("Workspace usage output", args.workspace_usage_output),
            ):
                if value is not None:
                    known_outputs.append((role, Path(value)))
            if args.collect_workspace_usage and args.output and args.workspace_usage_output is None:
                explicit_html = Path(args.output)
                known_outputs.append(
                    (
                        "Workspace usage output",
                        explicit_html.with_name(explicit_html.stem + ".workspace-usage.json"),
                    )
                )
            usage_cli.validate_destinations(known_outputs, _protected_input_paths(args), args)
        _validate_workspace_replay_options(args)
        if args.workspace_usage is not None:
            from sdr_visualizer.input.workspace_usage import load_workspace_usage

            usage = load_workspace_usage(args.workspace_usage)
        baseline = _check_before_live_export(args) if live else None
        trend = None
        if args.trend:
            impl, trend, contributing_impls = _load_trend(args)
        else:
            snapshot, source = _load(args)
            impl = build_implementation(
                snapshot,
                source=source,
                platform=args.platform,
            )
            if args.compare_to:
                _require_every_kind(impl, source=source)
                baseline = baseline or _read_baseline(args)
                _check_baseline(args, baseline, impl)
            contributing_impls = [impl, *([baseline] if baseline is not None else [])]
        output_path = _resolve_output_path(args.output, impl.instance_id)
        json_output_path = Path(args.json) if args.json else None
        if usage_enabled:
            outputs = [("HTML output", output_path)]
            if json_output_path is not None:
                outputs.append(("JSON output", json_output_path))
            if args.collect_workspace_usage:
                usage_output_path = (
                    Path(args.workspace_usage_output)
                    if args.workspace_usage_output is not None
                    else output_path.with_name(output_path.stem + ".workspace-usage.json")
                )
                outputs.append(("Workspace usage output", usage_output_path))
            from sdr_visualizer.cli import workspace_usage as usage_cli

            usage_cli.validate_destinations(outputs, _protected_input_paths(args), args)
        if args.collect_workspace_usage:
            from sdr_visualizer.cli import workspace_usage as usage_cli
            from sdr_visualizer.usage.collector import collect_workspace_usage

            bound = collect_workspace_usage(
                impl,
                config_path=args.workspace_usage_config,
                profile=args.profile,
                report=report,
                **usage_cli.collection_options(args),
            )
            impl.supplementary_data["workspace_usage"] = bound
            usage = bound.evidence
            if usage["collection"].get("failure"):
                # The failure is a fixed category and the count is a number, so
                # neither can hold terminal control text.
                attempts = usage["collection"].get("retrieval", {}).get("request_attempts", 0)
                say(
                    "sdr-visualizer: warning: Workspace lookup failed "
                    f"({usage['collection']['failure']}, {attempts} requests); "
                    "retaining available evidence",
                )
        elif usage is not None:
            from sdr_visualizer.core.workspace_usage import bind_workspace_usage

            bound = bind_workspace_usage(
                usage,
                impl,
                organization_context=args.workspace_usage_org,
                company_context=args.workspace_usage_company,
            )
            impl.supplementary_data["workspace_usage"] = bound
            # A supplied file can list a project twice, or in another order.
            usage = bound.evidence
        _emit_compatibility_warnings(contributing_impls)
        if impl.not_fetched:
            say(
                f"sdr-visualizer: warning: {_failed_fetch(impl)}, so the report does not show them",
            )
        payload = build_payload_with_options(
            impl,
            exclude_orphans=args.exclude_orphans,
            max_graph_nodes=args.max_graph_nodes,
        )
        if baseline is not None:
            payload["changes"] = diff_implementations(baseline, impl)
            payload["meta"]["compared_to"] = payload["changes"]["baseline"]
        if trend is not None:
            payload["trend"] = trend
        count = payload["meta"]["component_count"]
        if isinstance(count, int) and count > EXTREME_SIZE_WARNING:
            say(
                f"sdr-visualizer: warning: {count:,} components — the report is "
                "valid but degrades at this size; the graph view stays behind its "
                "opt-in (--max-graph-nodes)",
            )
        if usage is not None:
            usage, html, json_text = _render_with_usage(args, impl, payload, usage, report)
        else:
            html, json_text = _render_outputs(args, payload)
        _validate_output_destinations(
            output_path,
            json_output_path,
            _protected_input_paths(args),
        )
    except (InvalidSnapshotError, UnknownPlatformError) as exc:
        say(f"sdr-visualizer: {exc}")
        if usage_output_path is not None and usage is not None:
            return _keep_evidence_after_size_refusal(exc, usage, usage_output_path)
        return INPUT_VALIDATION_ERROR
    except KeyboardInterrupt:
        if not usage_enabled and not live:
            raise
        what = "Workspace generation" if usage_enabled else "live export"
        say(f"sdr-visualizer: {what} interrupted; no artifacts written")
        return RUNTIME_ERROR
    except Exception as exc:
        say(f"sdr-visualizer: unexpected error: {exc}")
        return RUNTIME_ERROR

    if usage_enabled:
        from sdr_visualizer.cli import workspace_usage as usage_cli

        artifacts = [(output_path, html, False)]
        if json_output_path is not None and json_text is not None:
            artifacts.append((json_output_path, json_text, False))
        if usage_output_path is not None:
            artifacts.append((usage_output_path, _evidence_text(usage), True))
        try:
            usage_cli.write_artifacts(artifacts)
        except KeyboardInterrupt:
            say("sdr-visualizer: Workspace artifact writing interrupted")
            return RUNTIME_ERROR
        except OSError as exc:
            say(f"sdr-visualizer: {exc}")
            return RUNTIME_ERROR
        if not args.quiet:
            for path, _, _ in artifacts:
                say(f"sdr-visualizer: wrote {path}")
        return SUCCESS

    from sdr_visualizer.cli.workspace_usage import write_report

    try:
        write_report(output_path, html)
    except OSError as exc:
        say(f"sdr-visualizer: could not write {output_path}: {exc}")
        return RUNTIME_ERROR
    if not args.quiet:
        say(f"sdr-visualizer: wrote {output_path}")

    if args.json:
        if json_text is None:
            try:
                json_text = json.dumps(payload, indent=2, allow_nan=False)
            except ValueError:
                say(
                    "sdr-visualizer: payload contains NaN or Infinity; cannot write --json",
                )
                return INPUT_VALIDATION_ERROR
        try:
            write_report(json_output_path, json_text)
        except OSError as exc:
            say(f"sdr-visualizer: could not write {args.json}: {exc}")
            return RUNTIME_ERROR
        if not args.quiet:
            say(f"sdr-visualizer: wrote {args.json}")

    return SUCCESS


def _render_outputs(args: argparse.Namespace, payload: Payload) -> tuple[str, str | None]:
    """Return the HTML, and the full report JSON when a report with usage needs it."""
    html = render_payload(payload, title=args.title, color_pack=args.color_pack)
    if not args.json or "workspace_usage" not in payload:
        return html, None
    from sdr_visualizer.render.workspace_usage import check_artifact_size

    try:
        json_text = json.dumps(payload, indent=2, allow_nan=False)
    except ValueError as exc:
        raise InvalidSnapshotError("payload contains NaN or Infinity; cannot write --json") from exc
    check_artifact_size(payload, json_text, kind="json")
    return html, json_text


def _render_with_usage(
    args: argparse.Namespace,
    impl: Implementation,
    payload: Payload,
    usage: dict[str, Any],
    report: Callable[[str, str], None],
) -> tuple[dict[str, Any], str, str | None]:
    """Render a report with usage. Shorten the project lists if it is too large.

    The limit of a report depends on its size tier, its title and its comparison
    data, so only the finished report shows how much has to go. A replay can have
    less room than the run that collected the usage, so it does the same.
    """
    from sdr_visualizer.core.workspace_usage import bind_workspace_usage
    from sdr_visualizer.render.workspace_usage import (
        ReportSizeError,
        project_usage,
        usage_size,
    )
    from sdr_visualizer.usage.fit import NAMES_LIMITATION, shorten_project_lists

    context = {
        "organization_context": args.workspace_usage_org,
        "company_context": args.workspace_usage_company,
    }
    generated_at = payload["meta"]["generated_at"]
    # The most bytes that the usage data may have in each file that was too large.
    room: dict[str, int] = {}
    fitted, shortened = usage, 0
    # The HTML and the JSON have separate limits, so each can ask for one round. The
    # second one starts again with all the usage, and keeps both limits.
    while True:
        try:
            html, json_text = _render_outputs(args, payload)
        except ReportSizeError as error:
            if error.kind in room:
                raise
            room[error.kind] = usage_size(payload["workspace_usage"], error.kind) - error.excess
            fitted, shortened = shorten_project_lists(
                usage, impl, generated_at=generated_at, room=room, **context
            )
            if fitted is usage:
                raise
            bound = bind_workspace_usage(fitted, impl, **context)
            impl.supplementary_data["workspace_usage"] = bound
            payload["workspace_usage"] = project_usage(impl, generated_at)
            continue
        if shortened:
            report(
                "warning",
                f"the report was over its size limit; {shortened:,} project lists are shortened "
                "to fit, and each one states its full count",
            )
        if _project_names(fitted) - _project_names(usage):
            report("warning", NAMES_LIMITATION)
        return fitted, html, json_text


def _project_names(usage: dict[str, Any]) -> set[tuple[str, str | None]]:
    # With the ID, because a cut name can be the same as the name of another project.
    return {
        (project["id"], project["name"])
        for record in usage["results"]
        for project in record["projects"]
    }


def _evidence_text(usage: object) -> str:
    # Binding already held this envelope to the 2 MiB replay input cap in a
    # wider JSON spelling, so the compact file can be replayed.
    return json.dumps(usage, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"


def _keep_evidence_after_size_refusal(
    exc: Exception, usage: object, usage_output_path: Path
) -> int:
    """Save collected evidence when only the finished HTML or JSON is over its limit.

    The evidence passed its own checks and its destination was verified before
    collection, so a collection that took minutes is not lost. No report is
    written. The exit code stays 3 when the evidence is saved. It is 1 when the
    write fails or is interrupted, as for any other failed artifact write.
    """
    from sdr_visualizer.cli import workspace_usage as usage_cli
    from sdr_visualizer.render.workspace_usage import ReportSizeError

    if not isinstance(exc, ReportSizeError):
        return INPUT_VALIDATION_ERROR
    try:
        usage_cli.write_artifacts([(usage_output_path, _evidence_text(usage), True)])
    except KeyboardInterrupt:
        say("sdr-visualizer: Workspace artifact writing interrupted")
        return RUNTIME_ERROR
    except OSError as error:
        say(f"sdr-visualizer: {error}")
        return RUNTIME_ERROR
    say(
        f"sdr-visualizer: kept the collected Workspace usage in {usage_output_path}; "
        "no report was written",
    )
    return INPUT_VALIDATION_ERROR


def _validate_workspace_replay_options(args: argparse.Namespace) -> None:
    """Reject replay-mode errors and directory pollution before selecting snapshots."""
    if args.collect_workspace_usage:
        return
    if args.workspace_usage is None:
        if args.workspace_usage_org is not None or args.workspace_usage_company is not None:
            raise InvalidSnapshotError("Workspace usage context requires --workspace-usage")
        return
    if not args.workspace_usage_org:
        raise InvalidSnapshotError("--workspace-usage requires --workspace-usage-org")
    if args.dataview or args.rsid:
        raise InvalidSnapshotError("Workspace usage replay requires the original offline snapshot")
    if args.workspace_usage == STDIN_TOKEN:
        raise InvalidSnapshotError("--workspace-usage requires a regular JSON file, not stdin")
    usage = Path(args.workspace_usage)
    for raw_path in (args.path, args.compare_to):
        if not raw_path or raw_path == STDIN_TOKEN:
            continue
        directory = Path(raw_path)
        if not os.path.isdir(directory):
            continue
        try:
            contained = usage.absolute().is_relative_to(
                directory.absolute()
            ) or usage.resolve().is_relative_to(directory.resolve())
        except (OSError, RuntimeError) as exc:
            raise InvalidSnapshotError("could not verify Workspace usage input identity") from exc
        if contained:
            raise InvalidSnapshotError("Workspace usage input must be outside snapshot directories")
        for candidate in list_snapshot_candidates(directory):
            if _paths_alias(usage, candidate):
                raise InvalidSnapshotError("Workspace usage input aliases a snapshot candidate")


def _exactly_one_input_source(args: argparse.Namespace) -> bool:
    sources = [bool(args.path), bool(args.dataview), bool(args.rsid)]
    return sum(sources) == 1


def _protected_input_paths(args: argparse.Namespace) -> list[tuple[str, Path]]:
    """Collect every filesystem input that output writes must preserve."""
    protected: list[tuple[str, Path]] = []
    for role, raw_path in (
        ("primary input", args.path),
        ("baseline input", args.compare_to),
    ):
        if not raw_path or raw_path == STDIN_TOKEN:
            continue
        path = Path(raw_path)
        if os.path.isdir(path):
            protected.extend((role, candidate) for candidate in list_snapshot_candidates(path))
        else:
            protected.append((role, path))
    if args.workspace_usage is not None:
        protected.append(("Workspace usage input", Path(args.workspace_usage)))
    if args.profile is not None:
        from sdr_visualizer.usage.credential_source import PROFILE_FOLDERS, profile_path

        # The run reads one of these files, or the generator does. Both are
        # protected, because the platform may not be known yet.
        for platform in PROFILE_FOLDERS:
            try:
                protected.append(("credential profile", profile_path(args.profile, platform)))
            except RuntimeError:
                # No home folder is known, so no profile path can be built.
                break
    return protected


def _validate_output_destinations(
    html_output: Path,
    json_output: Path | None,
    protected_inputs: list[tuple[str, Path]],
) -> None:
    """Reject output aliases before either destination is written."""
    outputs = [("HTML output", html_output)]
    if json_output is not None:
        if _paths_alias(html_output, json_output):
            raise InvalidSnapshotError("HTML output aliases JSON output; choose distinct paths")
        outputs.append(("JSON output", json_output))

    for output_role, output_path in outputs:
        for input_role, input_path in protected_inputs:
            if _paths_alias(output_path, input_path):
                raise InvalidSnapshotError(
                    f"{output_role} aliases {input_role}; choose distinct paths"
                )


def _paths_alias(left: Path, right: Path) -> bool:
    """Map the neutral identity result to the public CLI's existing error contract."""
    alias = paths_alias(left, right)
    if alias is None:
        raise InvalidSnapshotError("could not verify output destination identity")
    return alias


def _failed_fetch(impl: Implementation) -> str:
    names = " and the ".join(name.replace("_", " ") for name in impl.not_fetched)
    return f"cja_auto_sdr could not fetch the {names}"


def _require_every_kind(impl: Implementation, *, source: str = "") -> None:
    """Refuse a snapshot whose missing components would look added or removed."""
    if impl.not_fetched:
        prefix = f"{source}: " if source else ""
        raise InvalidSnapshotError(
            f"{prefix}{_failed_fetch(impl)}, "
            "so a comparison would show them as added or removed; export the snapshot again"
        )


def _emit_compatibility_warnings(implementations: list[Implementation]) -> None:
    """Warn once per accepted platform/version pair in caller-provided order."""
    seen: set[tuple[str, str]] = set()
    for implementation in implementations:
        key = (implementation.platform, implementation.adapter_version)
        if key in seen:
            continue
        seen.add(key)
        adapter = cja_adapter if implementation.platform == "cja" else aa_adapter
        warning = adapter.generator_version_warning(implementation.adapter_version)
        if warning:
            say(
                f"sdr-visualizer: warning: {warning}",
            )


def _encodable(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _why_not_writable(path: Path) -> str | None:
    """Say why no file can be written there, as far as that is known before the write."""
    try:
        if os.path.isdir(path):
            return "it is a folder"
        if not os.path.isdir(path.parent):
            return "its folder does not exist"
        path.lstat()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "it is not a valid filename"
    return None


def _check_before_live_export(args: argparse.Namespace) -> Implementation | None:
    """Report option errors before a live export, which can take minutes.

    Return the baseline, because only a complete read shows that it can be used."""
    baseline = _read_baseline(args) if args.compare_to is not None else None
    json_output = Path(args.json) if args.json else None
    if args.output:
        _validate_output_destinations(Path(args.output), json_output, _protected_input_paths(args))
    return baseline


def _load(args: argparse.Namespace) -> tuple[dict[str, object], str]:
    if args.dataview or args.rsid:
        if args.at:
            _report_unused_at(args)
        shell, identifier, tool = (
            (shell_cja, args.dataview, "cja_auto_sdr")
            if args.dataview
            else (shell_aa, args.rsid, "aa_auto_sdr")
        )
        if args.profile is None:
            return shell(identifier)
        # The generator reads the profile itself. Only its name is passed on.
        if not args.quiet:
            say(
                f"sdr-visualizer: {tool} credential source: profile {args.profile}",
            )
        return shell(identifier, profile=args.profile)
    if args.at is not None and not os.path.isdir(args.path):
        _report_unused_at(args)
        return load_snapshot(args.path)
    return load_snapshot(args.path, at=args.at)


def _report_unused_at(args: argparse.Namespace) -> None:
    baseline_directory = args.compare_to and os.path.isdir(args.compare_to)
    say(
        "sdr-visualizer: --at applies only to snapshot directories; "
        + ("using it only for --compare-to" if baseline_directory else "ignoring"),
    )


def _read_baseline(args: argparse.Namespace) -> Implementation:
    """Load the --compare-to baseline.

    Raised InvalidSnapshotError maps to exit 3 in main()'s except clause."""
    if args.compare_to == STDIN_TOKEN:
        raise InvalidSnapshotError(_STDIN_BASELINE_ERROR)
    # --at resolves a baseline *directory* the same way it resolves the primary
    # directory (to the snapshot at or before the target); a file baseline
    # ignores it without a spurious "ignoring" warning.
    compare_at = args.at if os.path.isdir(args.compare_to) else None
    snapshot, source = load_snapshot(args.compare_to, at=compare_at)
    baseline = build_implementation(snapshot, source=source, platform=args.platform)
    _require_every_kind(baseline, source=source)
    return baseline


def _check_baseline(
    args: argparse.Namespace, baseline: Implementation, impl: Implementation
) -> None:
    """Refuse a baseline of another platform or instance."""
    if baseline.platform != impl.platform:
        raise InvalidSnapshotError(
            f"--compare-to platform mismatch: baseline is {baseline.platform}, "
            f"primary snapshot is {impl.platform}"
        )
    if baseline.instance_id != impl.instance_id:
        if not args.allow_instance_mismatch:
            raise InvalidSnapshotError(
                "--compare-to instance mismatch: baseline is "
                f"{baseline.instance_id}, primary snapshot is "
                f"{impl.instance_id}; compare snapshots of the same "
                "data view / report suite (or pass --allow-instance-mismatch)"
            )
        say(
            "sdr-visualizer: warning: comparing different instances "
            f"({baseline.instance_id} vs "
            f"{impl.instance_id}); --allow-instance-mismatch set",
        )


def _load_trend(args: argparse.Namespace) -> tuple[Implementation, Trend, list[Implementation]]:
    """Load, adapt, and validate a single-implementation --trend series.

    Returns the newest implementation, trend payload, and accepted series. The
    older members of the series keep their identity only, not their components.
    Raised InvalidSnapshotError maps to exit 3 in main()'s except clause."""

    builder = TrendBuilder()
    newest: Implementation | None = None

    def select_implementation(
        snapshot: dict[str, object],
        source: str,
    ) -> Implementation | None:
        nonlocal newest
        try:
            impl = build_implementation(snapshot, source=source, platform=args.platform)
            _require_every_kind(impl)
        except (InvalidSnapshotError, UnknownPlatformError, ValueError, TypeError) as exc:
            # Broad on purpose: any snapshot the adapter cannot turn into a valid
            # Implementation — a bad platform, or a scalar-coercion failure such
            # as a non-numeric nesting_depth surfacing as ValueError/TypeError —
            # is a skippable unusable snapshot, not a reason to abort the whole
            # trend. The stderr warning keeps a genuine adapter regression visible.
            say(f"sdr-visualizer: warning: skipping {source}: {exc}")
            return None
        if newest is None:
            newest = impl
        elif impl.platform != newest.platform:
            # The series is refused below, so there is nothing to compare.
            return _identity_only(impl)
        builder.add_older(impl)
        return impl if impl is newest else _identity_only(impl)

    impls, capped = list_snapshot_series(
        args.path,
        at=args.at,
        transform=select_implementation,
    )
    # A trend must be a single implementation: one platform and one data
    # view / report suite. Both dimensions are refused when mixed, the same
    # way --compare-to refuses a mismatch, rather than diffing unrelated
    # inventories. Platform is declarable, so its message points at
    # --platform; instance has no flag, so the fix is a cleaner directory.
    # (With --platform set, non-matching snapshots fail to adapt above and
    # never reach here.)
    platforms = sorted({i.platform for i in impls})
    if len(platforms) > 1:
        raise InvalidSnapshotError(
            f"--trend directory mixes platforms ({', '.join(platforms)}); "
            "pass --platform cja|aa to select one, or use a single-platform directory"
        )
    instances = sorted({i.instance_id for i in impls})
    if len(instances) > 1:
        visible_instances = ", ".join(instances)
        if not args.allow_instance_mismatch:
            raise InvalidSnapshotError(
                "--trend directory mixes data views / report suites "
                f"({visible_instances}); use snapshots of a single implementation "
                "(or pass --allow-instance-mismatch)"
            )
        say(
            "sdr-visualizer: warning: --trend directory mixes data views / report "
            f"suites ({visible_instances}); --allow-instance-mismatch set",
        )
    # A snapshot past the cap was compared before the series ended, so count it out.
    return impls[-1], builder.build(capped=capped, count=len(impls)), impls


def _identity_only(impl: Implementation) -> Implementation:
    """Drop the components and the source data of an older trend snapshot."""
    return dataclasses.replace(
        impl,
        metrics=[],
        dimensions=[],
        derived_fields=[],
        segments=[],
        calculated_metrics=[],
        raw={},
    )


def _build_parser() -> argparse.ArgumentParser:  # noqa: TID251
    p = _ArgumentParser(
        prog="sdr-visualizer",
        description="Generate a visual catalog of an Adobe CJA / AA implementation.",
    )
    p.add_argument(
        "path",
        nargs="?",
        help=(
            "Snapshot file path, snapshot directory, or '-' for stdin. "
            "Mutually exclusive with --dataview / --rsid."
        ),
    )
    p.add_argument(
        "--dataview",
        help="Mode 3 (CJA): shell out to cja_auto_sdr against this Data View ID.",
    )
    p.add_argument(
        "--rsid",
        help="Mode 3 (AA): shell out to aa_auto_sdr against this Report Suite ID.",
    )
    p.add_argument(
        "--platform",
        choices=["cja", "aa"],
        help="Override platform auto-detection.",
    )
    p.add_argument(
        "--at",
        help=(
            "For a directory (the path or a --compare-to baseline), pick the snapshot "
            "closest to (and not after) this timestamp."
        ),
    )
    p.add_argument(
        "--compare-to",
        help=(
            "Baseline snapshot to compare against: a file, or a directory "
            "(resolves to its latest snapshot). Adds a Changes view to the report."
        ),
    )
    p.add_argument(
        "--trend",
        action="store_true",
        help=(
            "When path is a snapshot directory, chart aggregates and per-interval "
            "changes across its snapshots (adds a Trend view)."
        ),
    )
    p.add_argument(
        "--allow-instance-mismatch",
        action="store_true",
        help=(
            "Permit --compare-to / --trend to span different data views or report "
            "suites (an instance mismatch otherwise exits 3). The diff or trend then "
            "spans unrelated inventories; a warning is printed. Platform mismatches "
            "are always rejected."
        ),
    )
    p.add_argument(
        "--output",
        help="HTML output path. Default: ./visualize-{instance_id}-{timestamp}.html",
    )
    usage_modes = p.add_mutually_exclusive_group()
    usage_modes.add_argument(
        "--collect-workspace-usage",
        action="store_true",
        help="Collect optional Workspace usage using the selected platform SDK and save evidence.",
    )
    usage_modes.add_argument(
        "--workspace-usage",
        metavar="PATH",
        help="Replay saved Workspace usage evidence with the original snapshot.",
    )
    p.add_argument(
        "--workspace-usage-org",
        metavar="ORG_ID",
        help="Assert the organization of the snapshot and Workspace evidence.",
    )
    p.add_argument(
        "--workspace-usage-company",
        metavar="COMPANY_ID",
        help="Assert the Analytics company for AA Workspace evidence only.",
    )
    p.add_argument(
        "--workspace-usage-config",
        metavar="PATH",
        help=(
            "Collection credentials file. Without it or --profile, collection uses "
            "the complete environment quartet."
        ),
    )
    p.add_argument(
        "--profile",
        metavar="NAME",
        help=(
            "Named credential profile in ~/.cja/orgs (CJA) or ~/.aa/orgs (AA). "
            "It is passed to the generator for --dataview / --rsid and is read for "
            "--collect-workspace-usage. It cannot be used with --workspace-usage-config."
        ),
    )
    p.add_argument(
        "--workspace-usage-scope",
        choices=("all", "owned", "shared"),
        help="Project index scope for collection (default: all).",
    )
    p.add_argument(
        "--workspace-usage-project",
        action="append",
        metavar="ID",
        help="Collect an explicit project ID; repeat as needed, exclusive with scope.",
    )
    p.add_argument(
        "--workspace-usage-component",
        action="append",
        metavar="TYPE=ID",
        help="Check an exact catalog identity; repeat to restrict collection scope.",
    )
    p.add_argument(
        "--workspace-usage-output",
        metavar="PATH",
        help="Collected evidence output (default: <html-stem>.workspace-usage.json).",
    )
    p.add_argument("--title", help="Override the document title.")
    p.add_argument(
        "--color-pack",
        choices=COLOR_PACK_CODES,
        default="default",
        help="Built-in color pack for HTML output (default: %(default)s).",
    )
    p.add_argument(
        "--exclude-orphans",
        action="store_true",
        help="Default the catalog's References filter to 'Has incoming references', so orphans are hidden.",
    )
    p.add_argument(
        "--max-graph-nodes",
        type=_non_negative_int,
        help="Override the graph-rendering threshold (default 1000).",
    )
    p.add_argument(
        "--json",
        help="Also emit the embedded data payload as a separate JSON file at this path.",
    )
    p.add_argument("--quiet", action="store_true", help="Suppress informational stderr output.")
    p.add_argument("--version", action="version", version=f"sdr-visualizer {__version__}")
    return p


def _resolve_output_path(explicit: str | None, instance_id: str) -> Path:
    if explicit:
        return Path(explicit)
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")
    safe_instance = _safe_filename_token(instance_id)
    return Path(f"./visualize-{safe_instance}-{timestamp}.html")


def _non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return parsed


def _safe_filename_token(value: str) -> str:
    """Return a portable, bounded token with a digest when normalization loses data."""
    original = str(value)
    normalized = _UNSAFE_FILENAME_RUN.sub("-", original).strip("._-")
    transformed = normalized != original
    if not normalized:
        normalized = "instance"
        transformed = True
    if normalized.split(".", 1)[0].lower() in _WINDOWS_RESERVED_NAMES:
        normalized = f"instance-{normalized}"
        transformed = True

    digest = hashlib.sha256(original.encode("utf-8", errors="surrogatepass")).hexdigest()[:8]
    if len(normalized) > _FILENAME_TOKEN_MAX_LENGTH:
        transformed = True
    if transformed:
        prefix_length = _FILENAME_TOKEN_MAX_LENGTH - len(digest) - 1
        normalized = normalized[:prefix_length].rstrip("._-") or "instance"
        return f"{normalized}-{digest}"
    return normalized


__all__ = ["main", "STDIN_TOKEN"]
