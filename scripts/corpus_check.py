"""Corpus sweep (0.6.0; the 1.0.0 release gate runs this over the real corpus).

Point it at a directory tree of real cja_auto_sdr / aa_auto_sdr snapshots;
every *.json under it is built through the full production pipeline
in-process. Per snapshot it asserts:

  - the adapter accepts it (platform auto-detected),
  - the payload survives json.dumps(allow_nan=False),
  - the rendered HTML's embedded payload extracts and parses back,
  - the embedded payload validates against docs/payload-schema.json,
  - with --check-budgets: the HTML size fits the published tier for the
    snapshot's component count (no budget above the 10,000 tier — output
    there is valid but degraded by design).

One line per snapshot, failure summary at the end. Local tool by design:
the corpus is private and stays off GitHub; this is NOT a CI job.

Run via:

    uv run python scripts/corpus_check.py ~/corpora/sdr-snapshots --check-budgets
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from sdr_visualizer.core.exceptions import InvalidSnapshotError, UnknownPlatformError  # noqa: E402
from sdr_visualizer.core.structure_limits import measure_structure  # noqa: E402
from sdr_visualizer.core.visualizer import build_implementation  # noqa: E402
from sdr_visualizer.render.renderer import build_payload_with_options, render_payload  # noqa: E402

try:
    from jsonschema import Draft202012Validator
except ImportError as exc:
    Draft202012Validator = None
    _VALIDATOR_ERROR = f"jsonschema is unavailable: {exc}"
else:
    _VALIDATOR_ERROR = None

_SCHEMA_PATH = REPO / "docs" / "payload-schema.json"
if Draft202012Validator is None:
    _VALIDATOR = None
else:
    try:
        _VALIDATOR = Draft202012Validator(json.loads(_SCHEMA_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        _VALIDATOR = None
        _VALIDATOR_ERROR = f"could not load {_SCHEMA_PATH}: {exc}"

_SDR_DATA_RE = re.compile(
    r'<script id="sdr-data" type="application/json">(?P<json>.*?)</script>',
    re.DOTALL,
)

# Published size budgets by component-count tier (decimal UTF-8 bytes). Above 10,000 the output
# is valid but degraded by design — no budget is asserted.
_TIERS = ((100, 500_000), (500, 2_000_000), (1000, 4_000_000), (10_000, 8_000_000))
MAX_PERFORMANCE_GRAPH_EDGES = 8_000


def _tier_budget_bytes(component_count: int) -> int | None:
    for ceiling, budget in _TIERS:
        if component_count <= ceiling:
            return budget
    return None


def _check_one(path: Path, *, check_budgets: bool) -> tuple[str | None, str]:
    """Return (failure_reason, ok_detail). Exactly one of the two is set."""
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        return f"unreadable or invalid JSON: {exc}", ""
    structure_nodes, structure_depth = measure_structure(snapshot)
    try:
        impl = build_implementation(snapshot, source=str(path))
        payload = build_payload_with_options(impl)
    except (InvalidSnapshotError, UnknownPlatformError) as exc:
        return f"rejected by pipeline: {exc}", ""
    except Exception as exc:  # noqa: BLE001 — a crash IS the finding
        return f"crashed: {type(exc).__name__}: {exc}", ""
    try:
        json.dumps(payload, allow_nan=False)
    except ValueError as exc:
        # Invalid input, not a tool crash: bare NaN/Infinity in the
        # snapshot (the audit-H2 class).
        return f"payload not JSON-serializable (NaN/Infinity in snapshot): {exc}", ""
    try:
        html = render_payload(payload)
    except (InvalidSnapshotError, UnknownPlatformError) as exc:
        return f"rejected by pipeline: {exc}", ""
    except Exception as exc:  # noqa: BLE001
        return f"crashed: {type(exc).__name__}: {exc}", ""
    match = _SDR_DATA_RE.search(html)
    if match is None:
        return "embedded payload block not found in rendered HTML", ""
    try:
        embedded = json.loads(match.group("json"))
    except json.JSONDecodeError as exc:
        return f"embedded payload does not parse: {exc}", ""
    if _VALIDATOR is None:
        return f"schema validation unavailable: {_VALIDATOR_ERROR or 'unknown error'}", ""
    error = next(iter(_VALIDATOR.iter_errors(embedded)), None)
    if error is not None:
        return (
            f"payload violates docs/payload-schema.json at {error.json_path}: {error.message}",
            "",
        )
    size_bytes = len(html.encode("utf-8"))
    size_mb = size_bytes / 1_000_000
    count = payload["meta"]["component_count"]
    if check_budgets:
        edge_count = len(payload["graph"]["edges"])
        if edge_count > MAX_PERFORMANCE_GRAPH_EDGES:
            return (
                f"{edge_count:,} graph edges exceed the supported performance "
                f"envelope of {MAX_PERFORMANCE_GRAPH_EDGES:,}",
                "",
            )
        budget = _tier_budget_bytes(count)
        if budget is not None and size_bytes >= budget:
            return (
                f"{size_mb:.2f}MB exceeds the {budget / 1_000_000:g}MB budget for {count} components",
                "",
            )
        return (
            None,
            f"  ({size_mb:.2f}MB, {count} components, "
            f"{structure_nodes:,} nodes, depth {structure_depth})",
        )
    return None, f"  ({structure_nodes:,} nodes, depth {structure_depth})"


def sweep(corpus: Path, *, check_budgets: bool) -> int:
    if _VALIDATOR is None:
        print(
            f"FAIL: schema validation unavailable: {_VALIDATOR_ERROR or 'unknown error'}",
            file=sys.stderr,
        )
        return 2
    snapshots = sorted(p for p in corpus.rglob("*.json") if p.is_file())
    if not snapshots:
        print(f"no .json snapshots found under {corpus}", file=sys.stderr)
        return 2
    failed: list[tuple[Path, str]] = []
    for path in snapshots:
        reason, ok_detail = _check_one(path, check_budgets=check_budgets)
        rel = path.relative_to(corpus)
        if reason is None:
            print(f"OK   {rel}{ok_detail}")
        else:
            failed.append((path, reason))
            print(f"FAIL {rel}: {reason}")
    print(f"\n{len(snapshots) - len(failed)} ok, {len(failed)} failed of {len(snapshots)}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sweep a snapshot corpus through the build.")
    parser.add_argument("corpus", help="Directory tree of *.json snapshots")
    parser.add_argument(
        "--check-budgets",
        action="store_true",
        help="Also assert the published size budget for each snapshot's tier",
    )
    args = parser.parse_args(argv)
    corpus = Path(args.corpus)
    if not corpus.is_dir():
        print(f"not a directory: {corpus}", file=sys.stderr)
        return 2
    return sweep(corpus, check_budgets=args.check_budgets)


if __name__ == "__main__":
    raise SystemExit(main())
