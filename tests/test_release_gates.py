"""Tests for the release gates that replace a manual PyPI approval."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "release_gates.py"

spec = importlib.util.spec_from_file_location("release_gates", SCRIPT)
gates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gates)

REPOSITORY = "owner/sdr-visualizer"
COMMIT = "c" * 40
TAG_OBJECT = "d" * 40
API = "https://api.github.com/repos/owner/sdr-visualizer"


def _tag_answers(**changes):
    answers = {
        f"{API}/git/ref/tags/v1.2.3": {"object": {"type": "tag", "sha": TAG_OBJECT}},
        f"{API}/git/tags/{TAG_OBJECT}": {
            "object": {"sha": COMMIT},
            "verification": {"verified": True, "reason": "valid"},
        },
        f"{API}/compare/{COMMIT}...main": {"status": "ahead"},
    }
    answers.update(changes)
    return answers


def _fetcher(answers):
    calls = []

    def fetch(url, headers):
        calls.append(url)
        value = answers[url]
        if isinstance(value, Exception):
            raise value
        return value

    fetch.calls = calls
    return fetch


def test_tag_gate_accepts_a_verified_annotated_tag_on_main():
    gates.check_tag("v1.2.3", COMMIT, REPOSITORY, _fetcher(_tag_answers()))
    identical = {f"{API}/compare/{COMMIT}...main": {"status": "identical"}}
    gates.check_tag("v1.2.3", COMMIT, REPOSITORY, _fetcher(_tag_answers(**identical)))


@pytest.mark.parametrize(
    "changes,message",
    [
        (
            {f"{API}/git/ref/tags/v1.2.3": {"object": {"type": "commit", "sha": COMMIT}}},
            "not an annotated tag",
        ),
        (
            {
                f"{API}/git/tags/{TAG_OBJECT}": {
                    "object": {"sha": "e" * 40},
                    "verification": {"verified": True},
                }
            },
            "does not point at the tagged commit",
        ),
        (
            {
                f"{API}/git/tags/{TAG_OBJECT}": {
                    "object": {"sha": COMMIT},
                    "verification": {"verified": False, "reason": "unsigned"},
                }
            },
            "signature is not verified",
        ),
        ({f"{API}/compare/{COMMIT}...main": {"status": "diverged"}}, "not on main"),
        ({f"{API}/compare/{COMMIT}...main": {"status": "behind"}}, "not on main"),
    ],
)
def test_tag_gate_rejects_each_unsafe_tag(changes, message):
    with pytest.raises(gates.GateFailure, match=message):
        gates.check_tag("v1.2.3", COMMIT, REPOSITORY, _fetcher(_tag_answers(**changes)))


def test_tag_gate_sends_the_token_only_to_github(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "token-value")
    seen = []

    def fetch(url, headers):
        seen.append((url, headers.get("Authorization")))
        return _tag_answers()[url]

    gates.check_tag("v1.2.3", COMMIT, REPOSITORY, fetch)
    assert all(url.startswith("https://api.github.com/") for url, _ in seen)
    assert {auth for _, auth in seen} == {"Bearer token-value"}


def test_changelog_gate(tmp_path):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "## [Unreleased]\n\n## [1.2.3] - 2026-12-01\n\n- Fix.\n\n"
        "[1.2.3]: https://github.com/o/r/releases/tag/v1.2.3\n",
        encoding="utf-8",
    )
    gates.check_changelog("1.2.3", changelog)
    with pytest.raises(gates.GateFailure, match="no dated section"):
        gates.check_changelog("1.2.4", changelog)
    changelog.write_text("## [1.2.3] - 2026-12-01\n", encoding="utf-8")
    with pytest.raises(gates.GateFailure, match="no link definition"):
        gates.check_changelog("1.2.3", changelog)


def test_repository_changelog_has_the_current_version():
    from sdr_visualizer import __version__

    gates.check_changelog(__version__)


def _dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "packages").mkdir(parents=True)
    files = {"pkg-1.2.3-py3-none-any.whl": b"wheel", "pkg-1.2.3.tar.gz": b"sdist"}
    lines = []
    for name, content in files.items():
        (dist / "packages" / name).write_bytes(content)
        lines.append(f"{hashlib.sha256(content).hexdigest()}  {name}")
    (dist / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    digests = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
    return dist, digests


def _utf8(text):
    value = text.encode()
    return b"\x0c" + bytes([len(value)]) + value


def _certificate(tag="v1.2.3", commit=COMMIT):
    der = b"0x" + _utf8(f"refs/tags/{tag}") + b"0y" + _utf8(commit) + b"0z"
    return base64.b64encode(der).decode()


def _publication_answers(dist, digests, **changes):
    sums = hashlib.sha256((dist / "SHA256SUMS").read_bytes()).hexdigest()
    answers = {
        "https://pypi.org/pypi/sdr-visualizer/1.2.3/json": {
            "urls": [{"filename": n, "digests": {"sha256": d}} for n, d in digests.items()]
        },
        f"{API}/releases/tags/v1.2.3": {
            "assets": [{"name": n, "digest": f"sha256:{d}"} for n, d in digests.items()]
            + [{"name": "SHA256SUMS", "digest": f"sha256:{sums}"}]
        },
    }
    for name in digests:
        answers[f"https://pypi.org/integrity/sdr-visualizer/1.2.3/{name}/provenance"] = {
            "attestation_bundles": [
                {
                    "publisher": {
                        "kind": "GitHub",
                        "repository": REPOSITORY,
                        "workflow": "release.yml",
                        "environment": "pypi",
                    },
                    "attestations": [{"verification_material": {"certificate": _certificate()}}],
                }
            ]
        }
    answers.update(changes)
    return answers


def _check(dist, answers, attempts=1):
    gates.check_publication(
        dist, "1.2.3", REPOSITORY, COMMIT, _fetcher(answers), attempts=attempts, delay=0
    )


def test_publication_gate_accepts_matching_pypi_release_and_provenance(tmp_path):
    dist, digests = _dist(tmp_path)
    _check(dist, _publication_answers(dist, digests))


def test_publication_gate_waits_for_the_pypi_index(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    url = "https://pypi.org/pypi/sdr-visualizer/1.2.3/json"
    found = answers[url]
    seen = []

    def fetch(target, headers):
        if target == url:
            seen.append(target)
            if len(seen) == 1:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return found
        return answers[target]

    gates.check_publication(dist, "1.2.3", REPOSITORY, COMMIT, fetch, attempts=3, delay=0)
    assert len(seen) == 2


def test_publication_gate_rejects_each_mismatch(tmp_path):
    dist, digests = _dist(tmp_path)
    name = next(iter(digests))
    pypi = "https://pypi.org/pypi/sdr-visualizer/1.2.3/json"
    provenance = f"https://pypi.org/integrity/sdr-visualizer/1.2.3/{name}/provenance"
    release = f"{API}/releases/tags/v1.2.3"
    good = _publication_answers(dist, digests)
    cases = {
        "differ from SHA256SUMS": {
            pypi: {
                "urls": [
                    {"filename": n, "digests": {"sha256": "0" * 64 if n == name else d}}
                    for n, d in digests.items()
                ]
            }
        },
        "PyPI listing was not ready": {pypi: urllib.error.URLError("down")},
        "does not name": {
            provenance: {
                "attestation_bundles": [
                    {
                        "publisher": {
                            "kind": "GitHub",
                            "repository": REPOSITORY,
                            "workflow": "release.yml",
                            "environment": "pypi",
                        },
                        "attestations": [
                            {
                                "verification_material": {
                                    "certificate": _certificate(commit="f" * 40)
                                }
                            }
                        ],
                    }
                ]
            }
        },
        "GitHub release was not ready": {release: {"assets": good[release]["assets"][:-1]}},
    }
    for message, change in cases.items():
        with pytest.raises(gates.GateFailure, match=message):
            _check(dist, {**good, **change})


def test_publication_gate_rejects_a_built_file_that_changed(tmp_path):
    dist, digests = _dist(tmp_path)
    (dist / "packages" / next(iter(digests))).write_bytes(b"changed")
    with pytest.raises(gates.GateFailure, match="does not match SHA256SUMS"):
        gates.read_manifest(dist)
    (dist / "SHA256SUMS").write_text("\n", encoding="utf-8")
    with pytest.raises(gates.GateFailure, match="lists no files"):
        gates.read_manifest(dist)


def test_main_reports_pass_and_fail(tmp_path, monkeypatch, capsys):
    assert gates.main(["changelog", "--version", "9.9.9"]) == 1
    assert "FAIL: changelog" in capsys.readouterr().err
    monkeypatch.setattr(gates, "check_tag", lambda *args: None)
    assert gates.main(["tag", "--tag", "v1", "--commit", COMMIT, "--repository", "o/r"]) == 0
    monkeypatch.setattr(gates, "check_publication", lambda *args: None)
    args = ["--dist", str(tmp_path), "--version", "1", "--repository", "o/r", "--commit", "c"]
    assert gates.main(["publication", *args]) == 0
    assert "OK: publication gate passed" in capsys.readouterr().out


def _counting(answers, waits):
    """Answer each URL in *waits* with its first values in turn, then from *answers*."""
    calls = []

    def fetch(url, headers):
        calls.append(url)
        queue = waits.get(url)
        value = queue.pop(0) if queue else answers[url]
        if isinstance(value, Exception):
            raise value
        return value

    fetch.calls = calls
    return fetch


def _run(dist, fetch, attempts=3):
    gates.check_publication(dist, "1.2.3", REPOSITORY, COMMIT, fetch, attempts=attempts, delay=0)


def test_publication_gate_waits_until_every_file_is_listed(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    url = "https://pypi.org/pypi/sdr-visualizer/1.2.3/json"
    partial = {"urls": answers[url]["urls"][:1]}
    fetch = _counting(answers, {url: [partial]})
    _run(dist, fetch)
    assert fetch.calls.count(url) == 2


def test_publication_gate_fails_at_once_on_a_file_that_was_not_built(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    url = "https://pypi.org/pypi/sdr-visualizer/1.2.3/json"
    extra = {"urls": [*answers[url]["urls"], {"filename": "x.whl", "digests": {"sha256": "0"}}]}
    fetch = _counting({**answers, url: extra}, {})
    with pytest.raises(gates.GateFailure, match="not built"):
        _run(dist, fetch, attempts=5)
    assert fetch.calls.count(url) == 1


def test_publication_gate_waits_for_provenance_and_release_digests(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    name = next(iter(digests))
    provenance = f"https://pypi.org/integrity/sdr-visualizer/1.2.3/{name}/provenance"
    release = f"{API}/releases/tags/v1.2.3"
    pending = {"assets": [{**asset, "digest": None} for asset in answers[release]["assets"]]}
    fetch = _counting(
        answers,
        {
            provenance: [urllib.error.HTTPError(provenance, 404, "Not Found", {}, None)],
            release: [urllib.error.HTTPError(release, 404, "Not Found", {}, None), pending],
        },
    )
    _run(dist, fetch)
    assert fetch.calls.count(provenance) == 2
    assert fetch.calls.count(release) == 3


def test_publication_gate_fails_at_once_on_a_release_digest_mismatch(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    release = f"{API}/releases/tags/v1.2.3"
    wrong = {"assets": [{**a, "digest": "sha256:" + "0" * 64} for a in answers[release]["assets"]]}
    fetch = _counting({**answers, release: wrong}, {})
    with pytest.raises(gates.GateFailure, match="differ from the build"):
        _run(dist, fetch, attempts=5)
    assert fetch.calls.count(release) == 1


def test_publication_gate_waits_until_every_release_asset_is_listed(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    release = f"{API}/releases/tags/v1.2.3"
    empty = {"assets": []}
    partial = {"assets": answers[release]["assets"][:-1]}
    fetch = _counting(answers, {release: [empty, partial]})
    _run(dist, fetch)
    assert fetch.calls.count(release) == 3


def test_publication_gate_fails_when_a_release_asset_stays_missing(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    release = f"{API}/releases/tags/v1.2.3"
    partial = {"assets": answers[release]["assets"][:-1]}
    fetch = _counting({**answers, release: partial}, {})
    with pytest.raises(
        gates.GateFailure, match=r"GitHub release was not ready after 3 tries .*SHA256SUMS"
    ):
        _run(dist, fetch)
    assert fetch.calls.count(release) == 3


def test_publication_gate_fails_at_once_on_an_unexpected_release_asset(tmp_path):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    release = f"{API}/releases/tags/v1.2.3"
    extra = {"assets": [*answers[release]["assets"], {"name": "x.whl", "digest": "sha256:0"}]}
    fetch = _counting({**answers, release: extra}, {})
    with pytest.raises(gates.GateFailure, match="not expected"):
        _run(dist, fetch, attempts=5)
    assert fetch.calls.count(release) == 1


@pytest.mark.parametrize(
    "certificate,publisher_change",
    [
        (_certificate(tag="v1.2.30"), {}),
        (_certificate(), {"environment": "other"}),
        (_certificate(), {"workflow": "other.yml"}),
    ],
    ids=["longer-tag", "environment", "workflow"],
)
def test_provenance_must_name_the_exact_tag_and_the_pypi_environment(
    tmp_path, certificate, publisher_change
):
    dist, digests = _dist(tmp_path)
    answers = _publication_answers(dist, digests)
    name = next(iter(digests))
    url = f"https://pypi.org/integrity/sdr-visualizer/1.2.3/{name}/provenance"
    bundle = answers[url]["attestation_bundles"][0]
    bundle["publisher"].update(publisher_change)
    bundle["attestations"][0]["verification_material"]["certificate"] = certificate
    with pytest.raises(gates.GateFailure, match="does not name"):
        _run(dist, _counting(answers, {}), attempts=1)


@pytest.mark.parametrize(
    "tag,commit,repository,message",
    [
        ("v1.2", COMMIT, REPOSITORY, "not a release tag"),
        ("v1.2.3/../x", COMMIT, REPOSITORY, "not a release tag"),
        ("v1.2.3", "abc", REPOSITORY, "no valid SHA"),
        ("v1.2.3", COMMIT, "owner/../other", "not an owner/name repository"),
    ],
)
def test_tag_gate_validates_its_inputs_before_any_request(tag, commit, repository, message):
    fetch = _counting({}, {})
    with pytest.raises(gates.GateFailure, match=message):
        gates.check_tag(tag, commit, repository, fetch, attempts=1, delay=0)
    assert fetch.calls == []


def test_tag_gate_fails_clearly_on_a_ref_without_sha():
    answers = _tag_answers(**{f"{API}/git/ref/tags/v1.2.3": {"object": {"type": "tag"}}})
    with pytest.raises(gates.GateFailure, match="no valid SHA"):
        gates.check_tag("v1.2.3", COMMIT, REPOSITORY, _counting(answers, {}), attempts=1, delay=0)


def test_tag_gate_retries_api_errors_and_fails_at_once_on_a_real_result():
    url = f"{API}/git/ref/tags/v1.2.3"
    error = urllib.error.URLError("down")
    fetch = _counting(_tag_answers(), {url: [error, error]})
    gates.check_tag("v1.2.3", COMMIT, REPOSITORY, fetch, attempts=3, delay=0)
    assert fetch.calls.count(url) == 3
    lightweight = _tag_answers(**{url: {"object": {"type": "commit", "sha": COMMIT}}})
    fetch = _counting(lightweight, {})
    with pytest.raises(gates.GateFailure, match="not an annotated tag"):
        gates.check_tag("v1.2.3", COMMIT, REPOSITORY, fetch, attempts=5, delay=0)
    assert fetch.calls == [url]
    with pytest.raises(gates.GateFailure, match="the tag ref was not ready after 2 tries"):
        gates.check_tag(
            "v1.2.3", COMMIT, REPOSITORY, _counting({}, {url: [error, error]}), attempts=2, delay=0
        )


def test_publication_gate_validates_version_and_commit(tmp_path):
    dist, _ = _dist(tmp_path)
    for version, commit, message in (
        ("1.2", COMMIT, "not a release version"),
        ("1.2.3", "c", "no valid SHA"),
    ):
        with pytest.raises(gates.GateFailure, match=message):
            gates.check_publication(
                dist, version, REPOSITORY, commit, _counting({}, {}), attempts=1
            )
