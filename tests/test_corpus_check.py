"""Corpus sweep script tests (loaded via importlib; scripts/ is not a package)."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).parent / "fixtures"

spec = importlib.util.spec_from_file_location("corpus_check", REPO / "scripts" / "corpus_check.py")
corpus_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(corpus_check)


def _build_corpus(tmp_path):
    corpus = tmp_path / "corpus"
    (corpus / "org-a").mkdir(parents=True)
    shutil.copy(FIXTURES / "cja_snapshot_clean.json", corpus / "org-a" / "cja.json")
    shutil.copy(FIXTURES / "aa_snapshot_clean.json", corpus / "aa.json")
    return corpus


def test_clean_corpus_sweeps_ok(tmp_path, capsys):
    corpus = _build_corpus(tmp_path)
    rc = corpus_check.sweep(corpus, check_budgets=False)
    assert rc == 0
    out = capsys.readouterr().out
    assert out.count("OK") == 2
    assert "0 failed" in out


def test_recursive_discovery_and_failure_reporting(tmp_path, capsys):
    corpus = _build_corpus(tmp_path)
    (corpus / "org-a" / "broken.json").write_text("{not json", encoding="utf-8")
    nan_snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    nan_snap["calculated_metrics"]["metrics"][0]["complexity_score"] = float("nan")
    (corpus / "nan.json").write_text(json.dumps(nan_snap), encoding="utf-8")
    rc = corpus_check.sweep(corpus, check_budgets=False)
    assert rc == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "broken.json" in out
    assert "nan.json" in out
    assert "2 failed" in out


def test_decoder_failures_do_not_abort_remaining_corpus(tmp_path, capsys):
    corpus = _build_corpus(tmp_path)
    (corpus / "invalid-utf8.json").write_bytes(b"\xff")
    (corpus / "oversized-integer.json").write_text(
        '{"value":' + ("9" * 5_000) + "}",
        encoding="utf-8",
    )

    rc = corpus_check.sweep(corpus, check_budgets=False)

    assert rc == 1
    out = capsys.readouterr().out
    assert "invalid-utf8.json" in out
    assert "oversized-integer.json" in out
    assert "2 ok, 2 failed of 4" in out


def test_missing_schema_validator_is_blocking(tmp_path, monkeypatch, capsys):
    corpus = _build_corpus(tmp_path)
    monkeypatch.setattr(corpus_check, "_VALIDATOR", None)
    monkeypatch.setattr(corpus_check, "_VALIDATOR_ERROR", "jsonschema is unavailable")

    rc = corpus_check.sweep(corpus, check_budgets=False)

    assert rc == 2
    assert "schema validation unavailable" in capsys.readouterr().err


def test_literal_u003c_text_in_snapshot_sweeps_ok(tmp_path):
    # A field whose text literally contains a backslash-u003c sequence (six
    # characters) is embedded in the payload with the backslash doubled. The
    # sweep must parse the embedded payload exactly as the browser does —
    # naively un-escaping the u003c escape via string replacement corrupts
    # the doubled form into an invalid backslash-then-open-angle escape and
    # reports a valid snapshot as a false FAIL.
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    snap = json.loads((FIXTURES / "cja_snapshot_clean.json").read_text(encoding="utf-8"))
    snap["metrics"][0]["description"] = "renders a literal \\u003c escape"
    (corpus / "u003c.json").write_text(json.dumps(snap), encoding="utf-8")
    rc = corpus_check.sweep(corpus, check_budgets=False)
    assert rc == 0


def test_budget_flag_reports_tier(tmp_path, capsys):
    corpus = _build_corpus(tmp_path)
    rc = corpus_check.sweep(corpus, check_budgets=True)
    assert rc == 0
    assert "MB" in capsys.readouterr().out


def test_budget_flag_rejects_graphs_outside_edge_envelope(tmp_path, monkeypatch):
    corpus = _build_corpus(tmp_path)
    snapshot = corpus / "org-a" / "cja.json"
    original = corpus_check.build_payload_with_options

    def dense_payload(implementation):
        payload = original(implementation)
        ids = [component["id"] for component in payload["components"]]
        payload["graph"]["edges"] = [{"source": ids[0], "target": ids[1], "kind": "references"}] * (
            corpus_check.MAX_PERFORMANCE_GRAPH_EDGES + 1
        )
        return payload

    monkeypatch.setattr(corpus_check, "build_payload_with_options", dense_payload)

    reason, _ = corpus_check._check_one(snapshot, check_budgets=True)

    assert reason is not None
    assert "8,001 graph edges exceed" in reason


def test_missing_directory_is_usage_error(tmp_path):
    rc = corpus_check.main([str(tmp_path / "nope")])
    assert rc == 2


@pytest.mark.parametrize(
    "count,budget",
    [
        (100, 500_000),
        (500, 2_000_000),
        (1000, 4_000_000),
        (10_000, 8_000_000),
        (20_000, 16_000_000),
    ],
)
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_corpus_exact_utf8_size_boundary(tmp_path, monkeypatch, count, budget, delta):
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text("{}")
    payload = {"meta": {"component_count": count}, "graph": {"edges": []}}
    monkeypatch.setattr(corpus_check, "build_implementation", lambda *args, **kwargs: None)
    monkeypatch.setattr(corpus_check, "build_payload_with_options", lambda impl: payload)
    monkeypatch.setattr(
        corpus_check,
        "_VALIDATOR",
        type("Validator", (), {"iter_errors": lambda self, embedded: iter(())})(),
    )
    block = '<script id="sdr-data" type="application/json">{}</script>é'
    html = block + "x" * (budget + delta - len(block.encode("utf-8")))
    monkeypatch.setattr(corpus_check, "render_payload", lambda payload: html)
    reason, _ = corpus_check._check_one(snapshot, check_budgets=True)
    assert (reason is not None) == (delta >= 0)
