"""Release gates that the tag-triggered release workflow runs.

The tag is the release decision: no person approves the upload. These gates
stand in for that approval.

    tag          Before the upload. The pushed tag is an annotated tag whose
                 signature GitHub verifies, it points at the tagged commit, and
                 that commit is on ``main``.
    changelog    Before the upload. ``CHANGELOG.md`` has a dated section and a
                 link definition for the version.
    publication  After the upload. PyPI and the GitHub release hold exactly the
                 built files of ``SHA256SUMS``, the release also holds
                 ``SHA256SUMS``, and PyPI holds a provenance attestation for each
                 file that names this repository, ``release.yml``, the tag and
                 the commit.

Only public GitHub and PyPI endpoints are read. No secret is needed; a
``GH_TOKEN`` in the environment only raises the GitHub rate limit.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PROJECT = "sdr-visualizer"
WORKFLOW = "release.yml"
GITHUB_API = "https://api.github.com"
PYPI = "https://pypi.org"

Fetch = Callable[[str, dict[str, str]], object]


class GateFailure(RuntimeError):
    """A release gate did not pass."""


def fetch_json(url: str, headers: dict[str, str]) -> object:
    """Return the decoded JSON of one GET request."""
    request = urllib.request.Request(url, headers={"User-Agent": "release-gates", **headers})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (fixed https hosts)
        return json.loads(response.read().decode("utf-8"))


def _github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


TAG_PATTERN = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
REPOSITORY_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
# Bounded waits for answers that can lag behind a push or an upload.
TAG_ATTEMPTS, TAG_DELAY = 5, 10
PUBLICATION_ATTEMPTS, PUBLICATION_DELAY = 10, 30


class NotReady(Exception):
    """An answer is not there yet. The caller asks again, a bounded number of times."""


def _segment(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def _retry(read: Callable[[], object], what: str, attempts: int, delay: float) -> object:
    """Return read() once it is ready. A GateFailure from read() fails at once."""
    last = None
    for attempt in range(attempts):
        try:
            return read()
        except (NotReady, urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
            last = exc
        if attempt + 1 < attempts:
            time.sleep(delay)
    raise GateFailure(f"{what} was not ready after {attempts} tries ({last})")


def _repository(value: str) -> str:
    if not REPOSITORY_PATTERN.fullmatch(value) or ".." in value:
        raise GateFailure(f"{value!r} is not an owner/name repository")
    return value


def _sha(value: object, what: str) -> str:
    if not isinstance(value, str) or not SHA_PATTERN.fullmatch(value):
        raise GateFailure(f"{what} has no valid SHA (got {value!r})")
    return value


def check_tag(
    tag: str,
    commit: str,
    repository: str,
    fetch: Fetch = fetch_json,
    *,
    attempts: int = TAG_ATTEMPTS,
    delay: float = TAG_DELAY,
) -> None:
    """Fail unless *tag* is a verified annotated tag on *commit*, and *commit* is on main."""
    if not TAG_PATTERN.fullmatch(tag):
        raise GateFailure(f"{tag!r} is not a release tag vX.Y.Z")
    _sha(commit, "the tagged commit")
    _repository(repository)
    headers = _github_headers()
    api = f"{GITHUB_API}/repos/{repository}"
    ref = _retry(
        lambda: fetch(f"{api}/git/ref/tags/{_segment(tag)}", headers),
        "the tag ref",
        attempts,
        delay,
    )
    target = ref.get("object", {}) if isinstance(ref, dict) else {}
    if target.get("type") != "tag":
        raise GateFailure(f"{tag} is not an annotated tag")
    tag_sha = _sha(target.get("sha"), f"the {tag} ref")
    tag_object = _retry(
        lambda: fetch(f"{api}/git/tags/{tag_sha}", headers), "the tag object", attempts, delay
    )
    if not isinstance(tag_object, dict):
        raise GateFailure(f"{tag} tag object could not be read")
    if tag_object.get("object", {}).get("sha") != commit:
        raise GateFailure(f"{tag} does not point at the tagged commit {commit}")
    if tag_object.get("verification", {}).get("verified") is not True:
        reason = tag_object.get("verification", {}).get("reason")
        raise GateFailure(f"{tag} signature is not verified by GitHub (reason: {reason})")
    compare = _retry(
        lambda: fetch(f"{api}/compare/{commit}...main", headers),
        "the main compare",
        attempts,
        delay,
    )
    status = compare.get("status") if isinstance(compare, dict) else None
    if status not in {"identical", "ahead"}:
        raise GateFailure(f"tagged commit {commit} is not on main (compare status: {status})")


def check_changelog(version: str, changelog: Path = REPO / "CHANGELOG.md") -> None:
    """Fail unless the changelog has a dated section and a link for *version*."""
    text = changelog.read_text(encoding="utf-8")
    escaped = re.escape(version)
    if not re.search(rf"^## \[{escaped}\] - \d{{4}}-\d{{2}}-\d{{2}}$", text, re.MULTILINE):
        raise GateFailure(f"CHANGELOG.md has no dated section for {version}")
    if not re.search(rf"^\[{escaped}\]: \S+/releases/tag/v{escaped}$", text, re.MULTILINE):
        raise GateFailure(f"CHANGELOG.md has no link definition for {version}")


def read_manifest(dist: Path) -> dict[str, str]:
    """Return {filename: sha256} from SHA256SUMS after checking each built file."""
    manifest = {}
    for line in (dist / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        name = name.lstrip("*")
        actual = hashlib.sha256((dist / "packages" / name).read_bytes()).hexdigest()
        if actual != digest:
            raise GateFailure(f"built file {name} does not match SHA256SUMS")
        manifest[name] = digest
    if not manifest:
        raise GateFailure("SHA256SUMS lists no files")
    return manifest


def _pypi_files(version: str, names: set[str], fetch: Fetch) -> dict[str, str]:
    data = fetch(f"{PYPI}/pypi/{PROJECT}/{_segment(version)}/json", {})
    files = {item["filename"]: item["digests"]["sha256"] for item in data["urls"]}
    if set(files) - names:
        raise GateFailure(f"PyPI lists files that were not built: {sorted(set(files) - names)}")
    if set(files) != names:
        raise NotReady(f"PyPI lists {len(files)} of {len(names)} files")
    return files


def _certificate_holds(certificate: bytes, text: str) -> bool:
    """Match *text* as one whole DER UTF8String, so v1.3.4 does not match v1.3.40."""
    value = text.encode()
    return len(value) < 128 and b"\x0c" + bytes([len(value)]) + value in certificate


def _provenance(name: str, version: str, repository: str, commit: str, fetch: Fetch) -> None:
    data = fetch(
        f"{PYPI}/integrity/{PROJECT}/{_segment(version)}/{_segment(name)}/provenance",
        {"Accept": "application/vnd.pypi.integrity.v1+json"},
    )
    bundles = data.get("attestation_bundles") if isinstance(data, dict) else None
    if not bundles:
        raise NotReady(f"PyPI has no provenance for {name} yet")
    for bundle in bundles:
        publisher = bundle.get("publisher", {})
        if (
            publisher.get("kind") != "GitHub"
            or publisher.get("repository") != repository
            or publisher.get("workflow") != WORKFLOW
            or publisher.get("environment") != "pypi"
        ):
            continue
        for attestation in bundle.get("attestations", []):
            certificate = base64.b64decode(
                attestation.get("verification_material", {}).get("certificate", "")
            )
            if _certificate_holds(certificate, f"refs/tags/v{version}") and _certificate_holds(
                certificate, commit
            ):
                return
    raise GateFailure(
        f"PyPI provenance for {name} does not name {repository} {WORKFLOW}, "
        f"environment pypi, v{version} and {commit}"
    )


def _release_assets(
    repository: str, version: str, expected: dict[str, str], fetch: Fetch
) -> dict[str, str]:
    """Return {name: sha256} once the release lists every expected asset with its digest."""
    release = fetch(
        f"{GITHUB_API}/repos/{repository}/releases/tags/{_segment('v' + version)}",
        _github_headers(),
    )
    unexpected = {asset["name"] for asset in release["assets"]} - set(expected)
    if unexpected:
        raise GateFailure(
            f"GitHub release lists assets that were not expected: {sorted(unexpected)}"
        )
    assets = {}
    for asset in release["assets"]:
        digest = asset.get("digest")
        if not isinstance(digest, str) or not digest.startswith("sha256:"):
            raise NotReady(f"release asset {asset['name']} has no digest yet")
        assets[asset["name"]] = digest.removeprefix("sha256:")
        if assets[asset["name"]] != expected[asset["name"]]:
            raise GateFailure(
                f"GitHub release asset digests differ from the build: {asset['name']}"
            )
    missing = set(expected) - set(assets)
    if missing:
        raise NotReady(f"GitHub release lacks {sorted(missing)}")
    return assets


def check_publication(
    dist: Path,
    version: str,
    repository: str,
    commit: str,
    fetch: Fetch = fetch_json,
    *,
    attempts: int = PUBLICATION_ATTEMPTS,
    delay: float = PUBLICATION_DELAY,
) -> None:
    """Fail unless PyPI and the GitHub release hold exactly the built files."""
    if not TAG_PATTERN.fullmatch(f"v{version}"):
        raise GateFailure(f"{version!r} is not a release version X.Y.Z")
    _sha(commit, "the tagged commit")
    _repository(repository)
    manifest = read_manifest(dist)
    pypi = _retry(
        lambda: _pypi_files(version, set(manifest), fetch), "the PyPI listing", attempts, delay
    )
    if pypi != manifest:
        raise GateFailure(f"PyPI files {sorted(pypi.items())} differ from SHA256SUMS")
    for name in manifest:
        _retry(
            lambda name=name: _provenance(name, version, repository, commit, fetch),
            f"the provenance of {name}",
            attempts,
            delay,
        )
    sums = hashlib.sha256((dist / "SHA256SUMS").read_bytes()).hexdigest()
    expected = {**manifest, "SHA256SUMS": sums}
    _retry(
        lambda: _release_assets(repository, version, expected, fetch),
        "the GitHub release",
        attempts,
        delay,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    tag = commands.add_parser("tag")
    tag.add_argument("--tag", required=True)
    tag.add_argument("--commit", required=True)
    tag.add_argument("--repository", required=True)
    changelog = commands.add_parser("changelog")
    changelog.add_argument("--version", required=True)
    publication = commands.add_parser("publication")
    publication.add_argument("--dist", type=Path, required=True)
    publication.add_argument("--version", required=True)
    publication.add_argument("--repository", required=True)
    publication.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "tag":
            check_tag(args.tag, args.commit, args.repository)
        elif args.command == "changelog":
            check_changelog(args.version)
        else:
            check_publication(args.dist, args.version, args.repository, args.commit)
    except (GateFailure, urllib.error.URLError, OSError, ValueError) as exc:
        print(f"FAIL: {args.command}: {exc}", file=sys.stderr)
        return 1
    print(f"OK: {args.command} gate passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
