"""Opt-in usage argument validation and staged offline artifact persistence."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from sdr_visualizer.cli.output_safety import path_within, paths_alias
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.core.interrupts import finish_first
from sdr_visualizer.input.loader import STDIN_TOKEN, list_snapshot_candidates


def alias(left, right):
    result = paths_alias(left, right)
    if result is None:
        raise InvalidSnapshotError("could not verify Workspace file identity")
    return result


def outside_snapshot_directories(path, args, role):
    for raw in (args.path, args.compare_to):
        if not raw or raw == STDIN_TOKEN:
            continue
        directory = Path(raw)
        if not os.path.isdir(directory):
            continue
        try:
            contained = path_within(path, directory)
        except (OSError, RuntimeError) as exc:
            raise InvalidSnapshotError("could not verify Workspace file identity") from exc
        if contained or any(alias(path, p) for p in list_snapshot_candidates(directory)):
            raise InvalidSnapshotError(f"{role} must be outside snapshot directories")


def validate_options(args):
    """Read file metadata only; credentials remain private to the API child."""
    collect_only = (
        args.workspace_usage_config,
        args.workspace_usage_scope,
        args.workspace_usage_project,
        args.workspace_usage_component,
        args.workspace_usage_output,
    )
    if not args.collect_workspace_usage:
        if any(value is not None for value in collect_only):
            raise InvalidSnapshotError(
                "Workspace collection options require --collect-workspace-usage"
            )
        return
    from sdr_visualizer.usage.normalize import identifier, validate_components

    if not identifier(args.workspace_usage_org):
        raise InvalidSnapshotError("--collect-workspace-usage requires --workspace-usage-org")
    platform = "cja" if args.dataview else "aa" if args.rsid else args.platform
    if args.workspace_usage_company is not None and not identifier(args.workspace_usage_company):
        raise InvalidSnapshotError("Invalid Workspace company context")
    if platform == "aa" and args.workspace_usage_company is None:
        raise InvalidSnapshotError("AA collection requires --workspace-usage-company")
    if platform == "cja" and args.workspace_usage_company is not None:
        raise InvalidSnapshotError("CJA collection does not accept --workspace-usage-company")
    if args.workspace_usage_project is not None:
        if args.workspace_usage_scope is not None:
            raise InvalidSnapshotError("Workspace project IDs and scope are mutually exclusive")
        projects = args.workspace_usage_project
        if (
            len(projects) > 10000
            or len(set(projects)) != len(projects)
            or any(not identifier(p) for p in projects)
        ):
            raise InvalidSnapshotError("Invalid explicit Workspace project scope")
    if args.workspace_usage_component is not None:
        components = []
        for value in args.workspace_usage_component:
            kind, separator, identity = value.partition("=")
            if not separator:
                raise InvalidSnapshotError("Workspace components require TYPE=ID")
            components.append({"type": kind, "id": identity})
        # Use the CJA superset until adaptation establishes the actual platform.
        args.workspace_usage_component = validate_components(platform or "cja", components)
    if args.workspace_usage_config is not None:
        config = Path(args.workspace_usage_config)
        try:
            info = config.stat()
        except OSError as exc:
            raise InvalidSnapshotError("Workspace config requires a regular file") from exc
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise InvalidSnapshotError("Workspace config requires a regular file of at most 64 KiB")
        outside_snapshot_directories(config, args, "Workspace config")
        for raw in (args.path, args.compare_to, args.workspace_usage):
            if raw and raw != STDIN_TOKEN and not os.path.isdir(raw) and alias(config, Path(raw)):
                raise InvalidSnapshotError("Workspace config aliases an input")
    if args.workspace_usage_output is not None:
        outside_snapshot_directories(
            Path(args.workspace_usage_output), args, "Workspace usage output"
        )
    if platform:
        validate_dependencies(platform)


def validate_dependencies(platform):
    import importlib.metadata

    from sdr_visualizer.usage.normalize import SDK_VERSIONS

    name, expected = SDK_VERSIONS[platform]
    try:
        version = importlib.metadata.version(name)
        importlib.metadata.version("requests")
    except importlib.metadata.PackageNotFoundError:
        raise InvalidSnapshotError(
            "Install the selected Workspace SDK extra before collection"
        ) from None
    if version != expected:
        raise InvalidSnapshotError("Workspace collection requires the pinned selected SDK version")


def collection_options(args):
    return {
        "organization_context": args.workspace_usage_org,
        "company_context": args.workspace_usage_company,
        "components": args.workspace_usage_component,
        "scope": args.workspace_usage_scope or "all",
        "project_ids": args.workspace_usage_project,
    }


def validate_destinations(outputs, protected, args):
    """Check every known destination before exporter/API work, without writes."""
    if args.workspace_usage_config is not None:
        protected = [*protected, ("Workspace config", Path(args.workspace_usage_config))]
    for index, (role, path) in enumerate(outputs):
        if role == "Workspace usage output":
            outside_snapshot_directories(path, args, role)
        for other_role, other in [*protected, *outputs[:index]]:
            if alias(path, other):
                raise InvalidSnapshotError(f"{role} aliases {other_role}; choose distinct paths")
        if not os.path.isdir(path.parent) or os.path.isdir(path):
            raise InvalidSnapshotError(
                f"{role} requires a file destination in an existing directory"
            )


def _creation_mode(destination):
    """Observe normal file creation permissions without changing process umask."""
    # The empty probe contains no report data; its private parent prevents access
    # even when the process umask permits public reads. Use the destination's
    # filesystem so inherited creation permissions apply there too.
    with (
        tempfile.TemporaryDirectory(dir=destination.parent, prefix=".sdr-mode-") as directory,
        (Path(directory) / "probe").open("x", encoding="utf-8") as probe,
    ):
        return stat.S_IMODE(os.fstat(probe.fileno()).st_mode)


def write_artifacts(artifacts):
    """Stage all UTF-8 files before replacing any final destination.

    A replacement failure can leave earlier complete files installed. Temporary
    files are always removed, also when a signal arrives, and callers print
    success only after this returns.
    """
    with finish_first():
        _write_artifacts(artifacts)


def _write_artifacts(artifacts):
    staged = []
    current = None
    try:
        for current, text, private in artifacts:
            if current.is_symlink():
                # Update the file that the link names, and keep the link.
                current = current.resolve()
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=current.parent,
                prefix=f".{current.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
                staged.append((temporary, current))
                if not private:
                    mode = (
                        stat.S_IMODE(current.stat().st_mode)
                        if os.path.exists(current)
                        else _creation_mode(current)
                    )
                    os.chmod(temporary, mode)
                handle.write(text)
        for temporary, current in staged:
            os.replace(temporary, current)
    except OSError as exc:
        raise OSError(f"could not write {current}: {exc}") from exc
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)


def write_report(path, text):
    """Replace ``path`` with the complete text, or leave the old file unchanged.

    A device or pipe such as /dev/stdout cannot be replaced, and a file can be
    writable in a directory that is not. Those are written directly.
    """
    data = text.encode("utf-8")
    target = path.resolve() if path.is_symlink() else path
    replaceable = not os.path.exists(target) or (
        os.path.isfile(target) and os.access(target, os.W_OK)
    )
    if not replaceable or not os.access(target.parent, os.W_OK):
        path.write_bytes(data)
        return
    try:
        write_artifacts([(path, text, False)])
    except OSError as exc:
        # The caller names the path itself.
        raise (exc.__cause__ or exc) from None
