"""Tests for the release gates that replace a manual PyPI approval."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import re
import tarfile
import urllib.error
import zipfile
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


def _catalog_example(version):
    return (
        f'<script>{{"meta":{{"visualizer_version":"{version}"}}}}</script>\n'
        f"<footer><span>Generated by sdr-visualizer {version}</span></footer>\n"
    )


def _lineage_example(version):
    return f"<footer>\n    <span>Generated by sdr-visualizer {version}</span>\n</footer>\n"


def _version_tree(tmp_path, version="1.2.3", **overrides):
    """Write a minimal tree holding every version file; *overrides* set one file's text."""
    files = {
        "pyproject.toml": f'[project]\nname = "sdr-visualizer"\nversion = "{version}"\n',
        "src/sdr_visualizer/__init__.py": f'"""Package."""\n\n__version__ = "{version}"\n',
        "uv.lock": (
            f'[[package]]\nname = "other"\nversion = "0.1.0"\n\n'
            f'[[package]]\nname = "sdr-visualizer"\nversion = "{version}"\n'
        ),
        "known-differences.json": f'{{"tool": "sdr-visualizer", "tool_version": "{version}"}}\n',
        "examples/cja-typical.html": _catalog_example(version),
        "examples/aa-typical.html": _catalog_example(version),
        "examples/cja-lineage.html": _lineage_example(version),
    }
    files.update(overrides)
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_versions_gate_checks_every_version_in_every_example_of_this_repository():
    versions = gates.read_versions()
    assert gates.check_versions() == versions["pyproject.toml"]
    examples = sorted(path.name for path in (REPO / "examples").glob("*.html"))
    assert examples, "the repository has HTML examples"
    expected = {
        "pyproject.toml",
        "src/sdr_visualizer/__init__.py",
        "uv.lock",
        "known-differences.json",
        *(f"examples/{name} footer" for name in examples),
    }
    assert expected <= set(versions)
    for name in ("cja-typical.html", "aa-typical.html"):
        assert f"examples/{name} visualizer_version #1" in versions
    assert "examples/cja-lineage.html footer" in versions


def test_versions_gate_accepts_files_that_agree(tmp_path):
    assert gates.check_versions(_version_tree(tmp_path)) == "1.2.3"


@pytest.mark.parametrize(
    "name,text,place",
    [
        ("src/sdr_visualizer/__init__.py", None, "src/sdr_visualizer/__init__.py"),
        ("uv.lock", None, "uv.lock"),
        ("known-differences.json", None, "known-differences.json"),
        ("examples/cja-lineage.html", None, "examples/cja-lineage.html footer"),
        (
            "examples/cja-typical.html",
            _catalog_example("1.2.3").replace("visualizer 1.2.3", "visualizer 1.2.4"),
            "examples/cja-typical.html footer",
        ),
        (
            "examples/aa-typical.html",
            _catalog_example("1.2.3").replace('"1.2.3"', '"1.2.4"'),
            "examples/aa-typical.html visualizer_version #1",
        ),
        (
            "examples/new-view.html",
            _lineage_example("1.2.4"),
            "examples/new-view.html footer",
        ),
    ],
)
def test_versions_gate_names_each_place_that_drifts(tmp_path, name, text, place):
    if text is None:
        text = (_version_tree(tmp_path / "drifted", version="1.2.4") / name).read_text(
            encoding="utf-8"
        )
    root = _version_tree(tmp_path / "root", **{name: text})
    with pytest.raises(gates.GateFailure, match=rf"{re.escape(place)}=1\.2\.4"):
        gates.check_versions(root)


@pytest.mark.parametrize(
    "name,text,message",
    [
        ("pyproject.toml", '[project]\nname = "x"\n', "no version found in pyproject.toml"),
        ("pyproject.toml", "[project\n", "could not be parsed"),
        ("known-differences.json", '{"tool": "x"}', "no version found in known-differences.json"),
        ("known-differences.json", "[1]", "no version found in known-differences.json"),
        ("known-differences.json", "{", "could not be parsed"),
        ("src/sdr_visualizer/__init__.py", "VERSION = 1\n", "expected one __version__, found 0"),
        ("uv.lock", '[[package]]\nname = "other"\n', "expected one sdr-visualizer package entry"),
        (
            "examples/aa-typical.html",
            '<script>{"meta":{"visualizer_version":"1.2.3"}}</script>',
            "examples/aa-typical.html: expected one 'Generated by sdr-visualizer <version>' "
            "footer, found 0",
        ),
        (
            "examples/new-view.html",
            "<footer>sdr-visualizer v1.2.3</footer>",
            "examples/new-view.html: expected one 'Generated by sdr-visualizer <version>' "
            "footer, found 0",
        ),
        (
            "examples/cja-lineage.html",
            _lineage_example("1.2.3") * 2,
            "examples/cja-lineage.html: expected one 'Generated by sdr-visualizer <version>' "
            "footer, found 2",
        ),
    ],
)
def test_versions_gate_fails_when_a_version_cannot_be_read(tmp_path, name, text, message):
    with pytest.raises(gates.GateFailure, match=re.escape(message)):
        gates.check_versions(_version_tree(tmp_path, **{name: text}))


def test_versions_gate_checks_every_payload_version_in_an_example(tmp_path):
    text = _catalog_example("1.2.3") + '<script>{"visualizer_version": "1.2.4"}</script>'
    root = _version_tree(tmp_path, **{"examples/cja-typical.html": text})
    with pytest.raises(gates.GateFailure, match=r"cja-typical\.html visualizer_version #2=1\.2\.4"):
        gates.check_versions(root)


def test_versions_gate_fails_without_examples_or_with_a_missing_file(tmp_path):
    root = _version_tree(tmp_path / "none")
    for path in (root / "examples").glob("*.html"):
        path.unlink()
    with pytest.raises(gates.GateFailure, match="examples/ holds no HTML example"):
        gates.check_versions(root)
    root = _version_tree(tmp_path / "missing")
    (root / "known-differences.json").unlink()
    with pytest.raises(OSError):
        gates.check_versions(root)


def test_versions_command_reports_drift(monkeypatch, capsys, tmp_path):
    assert gates.main(["versions"]) == 0
    assert "version files agree on" in capsys.readouterr().out
    monkeypatch.setattr(gates, "REPO", _version_tree(tmp_path, **{"uv.lock": "nothing"}))
    monkeypatch.setattr(gates.check_versions, "__defaults__", (gates.REPO,))
    monkeypatch.setattr(gates.read_versions, "__defaults__", (gates.REPO,))
    assert gates.main(["versions"]) == 1
    assert "FAIL: versions:" in capsys.readouterr().err


def _metadata(description, content_type="text/markdown"):
    header = "Metadata-Version: 2.4\nName: sdr-visualizer\nVersion: 1.2.3\n"
    if content_type:
        header += f"Description-Content-Type: {content_type}\n"
    return (header + "\n" + description).encode("utf-8")


def _built(tmp_path, description, *, sdist_description=None, content_type="text/markdown"):
    dist = tmp_path / "packages"
    dist.mkdir(parents=True, exist_ok=True)
    wheel_data = (
        description if isinstance(description, bytes) else _metadata(description, content_type)
    )
    with zipfile.ZipFile(dist / "sdr_visualizer-1.2.3-py3-none-any.whl", "w") as wheel:
        wheel.writestr("sdr_visualizer/__init__.py", "")
        wheel.writestr("sdr_visualizer-1.2.3.dist-info/METADATA", wheel_data)
    data = wheel_data if sdist_description is None else _metadata(sdist_description, content_type)
    with tarfile.open(dist / "sdr_visualizer-1.2.3.tar.gz", "w:gz") as sdist:
        for name, payload in (
            ("sdr_visualizer-1.2.3/README.md", b"[x](docs/X.md)"),
            ("sdr_visualizer-1.2.3/PKG-INFO", data),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            sdist.addfile(info, io.BytesIO(payload))
    return dist


PORTABLE = """# sdr-visualizer

![Report](https://raw.githubusercontent.com/o/r/main/docs/shot.png)
See [the guide](https://github.com/o/r/blob/main/docs/GUIDE.md "title") and [usage](#usage).
Also [plain http](http://example.com/x), [mail](mailto:team@example.com) and [ref][ref].

[ref]: https://example.com/page

<a href="https://example.com/x"><img src="https://example.com/i.png" alt=""></a>
Text with `[code](docs/IN_CODE.md)` inline.

| Column | Link |
|---|---|
| one | [table](https://example.com/t) |

```markdown
[fenced](docs/FENCED.md)
```

~~~~
<img src="fenced.png">
~~~~
"""


def test_readme_gate_accepts_absolute_link_targets_and_anchors(tmp_path):
    paths = gates.check_readme_links(_built(tmp_path, PORTABLE))
    assert [path.name for path in paths] == [
        "sdr_visualizer-1.2.3-py3-none-any.whl",
        "sdr_visualizer-1.2.3.tar.gz",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "```\n``` not a closing fence\n[in code](docs/A.md)\n```\n",
        "````\n```\n[in code](docs/A.md)\n````\n",
        "Paragraph.\n\n    [indented code](docs/A.md)\n    ![img](docs/a.png)\n",
        "Code `that spans\n[two lines](docs/A.md)` here.\n",
        "An escaped \\[text](docs/A.md) link.\n",
        "A definition no text uses.\n\n[unused]: docs/A.md\n",
        "<!-- [comment](docs/A.md) -->\n",
    ],
    ids=[
        "closing-fence-with-text",
        "shorter-fence-inside-longer",
        "indented-code",
        "multiline-code-span",
        "escaped-bracket",
        "unused-definition",
        "html-comment",
    ],
)
def test_readme_gate_reads_markdown_as_commonmark(tmp_path, text):
    assert gates.unportable_targets(text) == []
    gates.check_readme_links(_built(tmp_path, PORTABLE + "\n" + text))


def test_readme_gate_finds_links_after_a_code_block_closes(tmp_path):
    text = "```\n``` still code\n```\n\nSee [the guide](docs/GUIDE.md).\n"
    assert gates.unportable_targets(text) == [(5, "docs/GUIDE.md")]


def test_readme_gate_reads_a_backtick_line_with_a_backtick_info_string_as_prose():
    text = "``` info `with` backtick [link](docs/A.md)\n\n[after](docs/B.md)\n"
    assert gates.unportable_targets(text) == [(1, "docs/A.md"), (3, "docs/B.md")]


BASE = PORTABLE.count("\n") + 2


@pytest.mark.parametrize(
    "text,line,target",
    [
        ("See [the guide](docs/GUIDE.md).", BASE, "docs/GUIDE.md"),
        ("See [the guide](./docs/GUIDE.md#part).", BASE, "./docs/GUIDE.md#part"),
        ("See [up](../README.md).", BASE, "../README.md"),
        ("See [root](/docs/GUIDE.md).", BASE, "/docs/GUIDE.md"),
        ("See [angle](<docs/A B.md>).", BASE, "docs/A%20B.md"),
        ("See [empty]().", BASE, ""),
        ("![shot](docs/shot.png)", BASE, "docs/shot.png"),
        ("See [the guide][g].\n\n[g]: docs/GUIDE.md", BASE, "docs/GUIDE.md"),
        ('<img src="docs/shot.png">', BASE, "docs/shot.png"),
        ('<a href="LICENSE">license</a>', BASE, "LICENSE"),
        ('Inline <img src="docs/shot.png"/> image.', BASE, "docs/shot.png"),
        ("See [scheme only](https:docs/GUIDE.md).", BASE, "https:docs/GUIDE.md"),
        ("See [no host](http:///x).", BASE, "http:///x"),
        ("See [host relative](//example.com/x).", BASE, "//example.com/x"),
        ("See [ftp](ftp://example.com/x).", BASE, "ftp://example.com/x"),
        ("Mail [nobody](mailto:).", BASE, "mailto:"),
    ],
)
def test_readme_gate_rejects_each_target_pypi_cannot_resolve(tmp_path, text, line, target):
    dist = _built(tmp_path, PORTABLE + "\n" + text + "\n")
    with pytest.raises(gates.GateFailure, match="do not work on PyPI") as failure:
        gates.check_readme_links(dist)
    message = str(failure.value)
    assert f"py3-none-any.whl line {line}: {target!r}" in message
    assert f"tar.gz line {line}: {target!r}" in message


def test_readme_gate_reads_the_source_package_on_its_own(tmp_path):
    dist = _built(tmp_path, PORTABLE, sdist_description="[x](docs/X.md)")
    with pytest.raises(gates.GateFailure, match=r"tar\.gz line 1: 'docs/X\.md'") as failure:
        gates.check_readme_links(dist)
    assert ".whl" not in str(failure.value)


def test_readme_gate_keeps_non_ascii_text_in_its_messages(tmp_path):
    readme = "# Café Übersicht\n\nSee [the naïve guide](docs/Café.md) — 日本語.\n"
    dist = _built(tmp_path, readme)
    wheel = dist / "sdr_visualizer-1.2.3-py3-none-any.whl"
    assert gates.read_long_description(wheel) == readme
    with pytest.raises(gates.GateFailure) as failure:
        gates.check_readme_links(dist)
    assert "docs/Caf%C3%A9.md" in str(failure.value)
    assert "\udcc3" not in str(failure.value)
    assert gates.unportable_targets(readme) == [(3, "docs/Caf%C3%A9.md")]


def test_readme_gate_fails_clearly_on_metadata_that_is_not_utf8(tmp_path):
    data = _metadata("# x\n").replace(b"# x", b"# caf\xe9")
    with pytest.raises(gates.GateFailure, match="metadata is not UTF-8"):
        gates.check_readme_links(_built(tmp_path, data))


def test_readme_gate_needs_exactly_one_wheel_and_one_source_package(tmp_path):
    dist = _built(tmp_path, PORTABLE)
    (dist / "sdr_visualizer-1.2.3.tar.gz").unlink()
    with pytest.raises(gates.GateFailure, match="found 1 and 0"):
        gates.check_readme_links(dist)
    with pytest.raises(gates.GateFailure, match="found 0 and 0"):
        gates.check_readme_links(tmp_path / "empty")


@pytest.mark.parametrize(
    "content_type,description,message",
    [
        ("text/x-rst", PORTABLE, "is not text/markdown"),
        ("", PORTABLE, "is not text/markdown"),
        ("text/markdown; charset=UTF-8", "  \n", "long description is missing"),
    ],
)
def test_readme_gate_needs_a_markdown_long_description(
    tmp_path, content_type, description, message
):
    dist = _built(tmp_path, description, content_type=content_type)
    with pytest.raises(gates.GateFailure, match=message):
        gates.check_readme_links(dist)


def test_readme_gate_fails_on_unreadable_packages(tmp_path):
    dist = _built(tmp_path, PORTABLE)
    wheel = dist / "sdr_visualizer-1.2.3-py3-none-any.whl"
    wheel.write_bytes(b"not a zip")
    with pytest.raises(gates.GateFailure, match="could not be read"):
        gates.check_readme_links(dist)

    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("sdr_visualizer/__init__.py", "")
    with pytest.raises(gates.GateFailure, match="expected one METADATA, found 0"):
        gates.check_readme_links(dist)

    dist = _built(tmp_path / "second", PORTABLE)
    sdist = dist / "sdr_visualizer-1.2.3.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        info = tarfile.TarInfo("sdr_visualizer-1.2.3/nested/PKG-INFO")
        info.size = 0
        archive.addfile(info, io.BytesIO(b""))
    with pytest.raises(gates.GateFailure, match="expected one PKG-INFO, found 0"):
        gates.check_readme_links(dist)


def test_readme_gate_passes_on_this_repository_readme(tmp_path):
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert gates.unportable_targets(readme) == []
    gates.check_readme_links(_built(tmp_path, readme))


def test_readme_links_command(tmp_path, capsys):
    assert gates.main(["readme-links", "--dist", str(_built(tmp_path, PORTABLE))]) == 0
    assert "every README link and image is portable" in capsys.readouterr().out
    bad = _built(tmp_path / "bad", "[x](docs/X.md)")
    assert gates.main(["readme-links", "--dist", str(bad)]) == 1
    assert "FAIL: readme-links:" in capsys.readouterr().err


def test_readme_gate_strips_whitespace_around_html_url_attributes(tmp_path):
    text = '<a href=" #usage ">usage</a> <img src="\n https://example.com/i.png\t">\n'
    assert gates.unportable_targets(text) == []
    gates.check_readme_links(_built(tmp_path, PORTABLE + "\n" + text))
    assert gates.unportable_targets('<a href=" docs/A.md ">a</a>\n') == [(1, "docs/A.md")]


@pytest.mark.parametrize("content_type", ["Text/Markdown", "TEXT/MARKDOWN; charset=UTF-8"])
def test_readme_gate_compares_the_content_type_in_any_case(tmp_path, content_type):
    gates.check_readme_links(_built(tmp_path, PORTABLE, content_type=content_type))
