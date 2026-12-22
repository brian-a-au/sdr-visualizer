"""Synthetic resource-boundary cases used by both performance gates."""

import importlib.util
import json
from pathlib import Path

import pytest

from sdr_visualizer.adapters.cja import adapt
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.render.renderer import build_payload_with_options, render

REPO = Path(__file__).resolve().parent.parent


def helper():
    spec = importlib.util.spec_from_file_location(
        "workspace_usage_fixture", REPO / "scripts/workspace_usage_fixture.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def snapshot(scale):
    spec = importlib.util.spec_from_file_location(
        "generate_large_fixture", REPO / "scripts/generate_large_fixture.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_snapshot(scale=scale)


def test_near_input_cap_preserves_ten_thousand_projects():
    case = helper()
    impl = adapt(snapshot(0.417))
    encoded = case.usage_json(impl, project_count=10_000, pad_input=True)
    assert len(encoded) == 2 * 1024 * 1024
    case.attach_usage(impl, encoded)
    payload = build_payload_with_options(impl)
    assert len(payload["workspace_usage"]["evidence"]["results"][0]["projects"]) == 10_000
    assert len(render(impl).encode()) < 2_000_000


def test_many_components_retain_repeated_project_occurrences():
    case = helper()
    impl = adapt(snapshot(1))
    case.attach_usage(impl, case.usage_json(impl, project_count=20, component_count=500))
    evidence = build_payload_with_options(impl)["workspace_usage"]["evidence"]
    assert len(evidence["results"]) == 500
    assert sum(len(row["projects"]) for row in evidence["results"]) == 10_000
    assert len(render(impl).encode()) < 4_000_000


def test_small_snapshot_over_its_limit_rejects_without_truncation():
    case = helper()
    impl = adapt(snapshot(0.083))
    # Ordinary names give about 1 MB of usage. The long title then pushes
    # the HTML over the 2,000,000-byte limit.
    case.attach_usage(impl, case.usage_json(impl, project_count=10_000, name_suffix="x" * 49))
    with pytest.raises(InvalidSnapshotError, match=r"usage html .* limit 2,000,000\. .*narrower"):
        render(impl, title="x" * 600_000)
    assert (
        len(impl.supplementary_data["workspace_usage"].evidence["results"][0]["projects"]) == 10_000
    )


def test_less_than_signs_in_usage_names_do_not_change_the_counted_size():
    """Two reports differ only in "x" or "<" in each name. Both fit the limit."""
    case = helper()
    written = {}
    for mark in ("x", "<"):
        impl = adapt(snapshot(0.083))
        case.attach_usage(impl, case.usage_json(impl, project_count=10_000, name_suffix=mark * 20))
        written[mark] = len(render(impl).encode())
    assert written["x"] < 2_000_000 < written["<"]
    # Each of the 200,000 "<" characters takes five more bytes in the HTML.
    assert written["<"] - written["x"] == 5 * 20 * 10_000


@pytest.mark.parametrize("mark", ["x", "<"])
def test_real_renderer_counts_both_kinds_of_name_the_same_at_the_limit(mark):
    """What the size check takes off equals what the renderer's escape adds."""
    case = helper()
    impl = adapt(snapshot(0.083))
    case.attach_usage(impl, case.usage_json(impl, project_count=10_000, name_suffix=mark * 20))
    escape_bytes = 5 * 20 * 10_000 if mark == "<" else 0

    def counted(title):
        return len(render(impl, title=title).encode()) - escape_bytes

    # The page holds the title more than once. Find the bytes that one character adds.
    title = "t" * 400_000
    step = counted(title + "t") - counted(title)
    more = (1_999_999 - counted(title)) // step
    fits = title + "t" * more
    assert 2_000_000 - step <= counted(fits) < 2_000_000
    refused = f"is {counted(fits) + step:,} bytes; limit 2,000,000\\."
    with pytest.raises(InvalidSnapshotError, match=refused):
        render(impl, title=fits + "t")


def test_small_snapshot_with_the_most_less_than_signs_in_usage_fits():
    from conftest import extract_payload

    case = helper()
    impl = adapt(snapshot(0.083))
    # 256-character names and 512-character IDs, the longest that are accepted.
    projects = [{"id": "<" * 507 + f"{index:05d}", "name": "<" * 256} for index in range(1290)]
    evidence = json.loads(case.usage_json(impl, project_count=1))
    evidence["results"][0]["projects"] = projects
    case.attach_usage(impl, json.dumps(evidence).encode())
    usage = build_payload_with_options(impl)["workspace_usage"]
    assert len(json.dumps(usage, ensure_ascii=False).encode()) >= 1_000_000
    html = render(impl)
    assert len(html.encode()) > 6_000_000
    kept = extract_payload(html)["workspace_usage"]["evidence"]["results"][0]["projects"]
    assert kept == projects


def test_small_snapshot_with_a_megabyte_of_usage_fits():
    case = helper()
    impl = adapt(snapshot(0.083))
    case.attach_usage(impl, case.usage_json(impl, project_count=10_000, name_suffix="x" * 49))
    usage = build_payload_with_options(impl)["workspace_usage"]
    assert len(json.dumps(usage, ensure_ascii=False).encode()) >= 1_000_000
    assert len(render(impl).encode()) < 2_000_000


def test_supplemented_boundary_fixtures_still_exercise_the_intended_caps():
    case = helper()
    small = adapt(snapshot(0.083))
    case.attach_usage(small, case.usage_json(small, project_count=10_000, name_suffix="<" * 15))
    assert 1_800_000 <= len(render(small).encode()) < 2_000_000

    xl = adapt(snapshot(1.67))
    case.attach_usage(xl, case.every_component_json(xl))
    usage = build_payload_with_options(xl)["workspace_usage"]
    assert len(usage["display"]) == 2_000
    normalized_size = len(json.dumps(usage, ensure_ascii=False).encode())
    assert 2_800_000 <= normalized_size <= 3 * 1024 * 1024
    assert len(render(xl).encode()) < 8_000_000
