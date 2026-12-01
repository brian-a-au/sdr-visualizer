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


def check_tag(tag: str, commit: str, repository: str, fetch: Fetch = fetch_json) -> None:
    """Fail unless *tag* is a verified annotated tag on *commit*, and *commit* is on main."""
    headers = _github_headers()
    ref = fetch(f"{GITHUB_API}/repos/{repository}/git/ref/tags/{tag}", headers)
    target = ref.get("object", {}) if isinstance(ref, dict) else {}
    if target.get("type") != "tag":
        raise GateFailure(f"{tag} is not an annotated tag")
    tag_object = fetch(f"{GITHUB_API}/repos/{repository}/git/tags/{target.get('sha')}", headers)
    if not isinstance(tag_object, dict):
        raise GateFailure(f"{tag} tag object could not be read")
    if tag_object.get("object", {}).get("sha") != commit:
        raise GateFailure(f"{tag} does not point at the tagged commit {commit}")
    if tag_object.get("verification", {}).get("verified") is not True:
        reason = tag_object.get("verification", {}).get("reason")
        raise GateFailure(f"{tag} signature is not verified by GitHub (reason: {reason})")
    compare = fetch(f"{GITHUB_API}/repos/{repository}/compare/{commit}...main", headers)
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


def _pypi_files(version: str, fetch: Fetch, attempts: int, delay: float) -> dict[str, str]:
    last = None
    for attempt in range(attempts):
        try:
            data = fetch(f"{PYPI}/pypi/{PROJECT}/{version}/json", {})
            files = {item["filename"]: item["digests"]["sha256"] for item in data["urls"]}
            if files:
                return files
        except (urllib.error.URLError, KeyError, TypeError, ValueError) as exc:
            last = exc
        if attempt + 1 < attempts:
            time.sleep(delay)
    raise GateFailure(f"PyPI does not list {PROJECT} {version} ({last})")


def _provenance(name: str, version: str, repository: str, commit: str, fetch: Fetch) -> None:
    data = fetch(
        f"{PYPI}/integrity/{PROJECT}/{version}/{name}/provenance",
        {"Accept": "application/vnd.pypi.integrity.v1+json"},
    )
    bundles = data.get("attestation_bundles", []) if isinstance(data, dict) else []
    for bundle in bundles:
        publisher = bundle.get("publisher", {})
        if (
            publisher.get("kind") != "GitHub"
            or publisher.get("repository") != repository
            or publisher.get("workflow") != WORKFLOW
        ):
            continue
        for attestation in bundle.get("attestations", []):
            certificate = base64.b64decode(
                attestation.get("verification_material", {}).get("certificate", "")
            )
            if f"refs/tags/v{version}".encode() in certificate and commit.encode() in certificate:
                return
    raise GateFailure(
        f"PyPI has no provenance for {name} from {repository} {WORKFLOW} at v{version}"
    )


def check_publication(
    dist: Path,
    version: str,
    repository: str,
    commit: str,
    fetch: Fetch = fetch_json,
    *,
    attempts: int = 10,
    delay: float = 30,
) -> None:
    """Fail unless PyPI and the GitHub release hold exactly the built files."""
    manifest = read_manifest(dist)
    pypi = _pypi_files(version, fetch, attempts, delay)
    if pypi != manifest:
        raise GateFailure(f"PyPI files {sorted(pypi.items())} differ from SHA256SUMS")
    for name in manifest:
        _provenance(name, version, repository, commit, fetch)
    release = fetch(f"{GITHUB_API}/repos/{repository}/releases/tags/v{version}", _github_headers())
    assets = {
        asset["name"]: str(asset.get("digest", "")).removeprefix("sha256:")
        for asset in (release.get("assets", []) if isinstance(release, dict) else [])
    }
    sums = hashlib.sha256((dist / "SHA256SUMS").read_bytes()).hexdigest()
    if assets != {**manifest, "SHA256SUMS": sums}:
        raise GateFailure(f"GitHub release assets {sorted(assets.items())} differ from the build")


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
