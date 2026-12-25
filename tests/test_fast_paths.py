"""The assumptions behind the faster paths of a build.

Each of these paths skips work for ordinary input. The tests hold the point where
an ordinary value ends, so that a skipped check can never hide an error.
"""

from __future__ import annotations

import gc
import subprocess
import sys

import pytest

from sdr_visualizer.adapters import cja_lineage
from sdr_visualizer.cli import lineage as lineage_cli
from sdr_visualizer.cli import main as catalog_cli
from sdr_visualizer.core.collection_pause import cyclic_collection_paused
from sdr_visualizer.core.exceptions import InvalidSnapshotError
from sdr_visualizer.render.document import embedded_json


@pytest.fixture
def collector_state():
    was_enabled = gc.isenabled()
    yield
    (gc.enable if was_enabled else gc.disable)()


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("fails", [True, False])
def test_the_pause_gives_back_the_state_that_it_found(collector_state, enabled, fails):
    (gc.enable if enabled else gc.disable)()
    try:
        with cyclic_collection_paused():
            assert not gc.isenabled()
            if fails:
                raise KeyboardInterrupt
    except KeyboardInterrupt:
        assert fails
    assert gc.isenabled() is enabled


@pytest.mark.parametrize(
    ("module", "arguments", "paused"),
    [
        (catalog_cli, ["snapshot.json"], True),
        (catalog_cli, ["snapshot.json", "--workspace-usage", "usage.json"], True),
        # A long collection and a live run keep the collector.
        (catalog_cli, ["snapshot.json", "--collect-workspace-usage"], False),
        (catalog_cli, ["--dataview", "dv"], False),
        (lineage_cli, ["--saved", "discovery.json"], True),
        (lineage_cli, ["--live", "--binary", "/bin/cja_auto_sdr"], False),
    ],
)
def test_only_an_offline_build_pauses_the_collector(
    collector_state, monkeypatch, tmp_path, module, arguments, paused
):
    gc.enable()
    states = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(module, "_run", lambda *_, **__: states.append(gc.isenabled()) or 0)

    assert module.main(arguments) == 0

    assert states == [not paused]
    assert gc.isenabled()


@pytest.mark.parametrize("module", ["main", "lineage"])
def test_the_command_line_starts_without_the_template_engine(module):
    code = f"import sys, sdr_visualizer.cli.{module}; print('jinja2' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert result.stdout.strip() == "False"


def test_embedded_json_names_a_surrogate_before_any_other_error():
    circular: list = []
    circular.append(circular)

    assert embedded_json({"é": [1, None]}, label="L") == '{"é":[1,null]}'
    for value in ({"a": "\ud800"}, {"\udfff": 1}, [float("nan"), "\ud800"], [{1, 2}, "\ud800"]):
        with pytest.raises(InvalidSnapshotError, match="L contains a Unicode surrogate"):
            embedded_json(value, label="L")
    with pytest.raises(InvalidSnapshotError, match="L contains a circular"):
        embedded_json(circular, label="L")
    with pytest.raises(ValueError, match="JSON compliant"):
        embedded_json([float("nan")], label="L")
    with pytest.raises(TypeError):
        embedded_json([{1, 2}], label="L")


def test_no_printable_character_needs_the_slow_lineage_text_check():
    """``str.isprintable`` stands in for three checks, so it must cover them all."""
    for code in range(sys.maxunicode + 1):
        character = chr(code)
        if character.isprintable():
            assert not 0xD800 <= code <= 0xDFFF
            assert not (code < 32 or 127 <= code <= 159)
            assert character not in cja_lineage.BIDI_CONTROLS
            # The cleanup of names may only change a character that is not printable.
            assert code not in cja_lineage._NAME_CLEANUP


def _view(identity, metadata):
    return {
        "id": identity,
        "name": identity,
        "connection": {"id": "c", "name": "Connection"},
        "datasets": [{"id": "d", "name": "Dataset", "connectionMetadata": metadata}],
    }


def _merged(*metadata):
    views = [_view(f"dv{index}", item) for index, item in enumerate(metadata)]
    topology = cja_lineage.adapt({"dataViews": views, "count": len(views)}, scope_label="Scope")
    (relationship,) = topology.dataset_connections
    return relationship.connection_metadata


def test_repeated_lineage_metadata_keeps_equal_values_of_different_types_apart():
    # 1 == True in Python, but only true is a valid flag. Neither order may let
    # one of them answer for the other.
    flag, number = {"identity": {"identityMap": True}}, {"identity": {"identityMap": 1}}

    assert _merged(number, number).identity.value.identity_map is None
    for views in ((flag, flag), (flag, number), (number, flag, number)):
        assert _merged(*views).identity.value.identity_map.value is True


def test_repeated_lineage_metadata_still_reports_a_conflict_as_unknown():
    first, second = {"role": "event"}, {"role": "lookup"}

    assert _merged(first, first, first).role.value == "event"
    assert _merged(first, first, second, first).role is None
