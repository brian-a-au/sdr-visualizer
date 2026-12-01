"""Release gates that the tag-triggered release workflow runs.

The tag is the release decision: no person approves the upload. These gates
stand in for that approval.

    versions     Before the build. The version in ``pyproject.toml``, in
                 ``__init__.py``, in ``uv.lock``, the ``tool_version`` of
                 ``known-differences.json`` and every version stated in each
                 HTML file under ``examples/`` are the same. The ``version-sync`` pull
                 request check runs this same gate.
    tag          Before the upload. The pushed tag is an annotated tag whose
                 signature GitHub verifies, it points at the tagged commit, and
                 that commit is on ``main``.
    changelog    Before the upload. ``CHANGELOG.md`` has a dated section and a
                 link definition for the version.
    readme-links After the build and before the upload. The long description
                 in the built wheel and source package has no relative link and
                 no relative image. PyPI shows that text with no repository
                 base URL, so each target must be an ``https://``, ``http://``
                 or ``mailto:`` URL, or an in-page anchor. No URL is fetched.
    publication  After the upload. PyPI and the GitHub release hold exactly the
                 built files of ``SHA256SUMS``, the release also holds
                 ``SHA256SUMS``, and PyPI holds a provenance attestation for each
                 file that names this repository, ``release.yml``, the tag and
                 the commit.

The versions, changelog and readme-links gates read local files only. The tag
and publication gates read only public GitHub and PyPI endpoints. No secret is
needed; a ``GH_TOKEN`` in the environment only raises the GitHub rate limit.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from email import policy
from email.parser import Parser
from html.parser import HTMLParser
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


# Each generated example states the version in its footer, and a catalog
# example also states it in its embedded payload.
EXAMPLE_FOOTER = re.compile(r"Generated by sdr-visualizer ([^\s<]+)")
EXAMPLE_PAYLOAD = re.compile(r'"visualizer_version":\s*"([^"]*)"')


def _one_match(pattern: str, path: Path, what: str) -> str:
    matches = re.findall(pattern, path.read_text(encoding="utf-8"))
    if len(matches) != 1:
        raise GateFailure(f"{path.name}: expected one {what}, found {len(matches)}")
    return matches[0]


def _example_versions(root: Path) -> dict[str, str]:
    """Return every version stated in every HTML file under ``examples/``."""
    paths = sorted((root / "examples").glob("*.html"))
    if not paths:
        raise GateFailure("examples/ holds no HTML example")
    versions = {}
    for path in paths:
        name = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        footers = EXAMPLE_FOOTER.findall(text)
        if len(footers) != 1:
            raise GateFailure(
                f"{name}: expected one 'Generated by sdr-visualizer <version>' footer, "
                f"found {len(footers)}"
            )
        versions[f"{name} footer"] = footers[0]
        for number, version in enumerate(EXAMPLE_PAYLOAD.findall(text), start=1):
            versions[f"{name} visualizer_version #{number}"] = version
    return versions


def read_versions(root: Path = REPO) -> dict[str, str]:
    """Return {place: version} for every place that must hold the package version."""
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        known = json.loads((root / "known-differences.json").read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
        raise GateFailure(f"a version file could not be parsed ({exc})") from exc
    versions = {
        "pyproject.toml": project.get("project", {}).get("version"),
        "src/sdr_visualizer/__init__.py": _one_match(
            r'(?m)^__version__ = "([^"]+)"$',
            root / "src" / "sdr_visualizer" / "__init__.py",
            "__version__",
        ),
        "uv.lock": _one_match(
            r'(?m)^name = "sdr-visualizer"\nversion = "([^"]+)"$',
            root / "uv.lock",
            "sdr-visualizer package entry",
        ),
        "known-differences.json": known.get("tool_version") if isinstance(known, dict) else None,
        **_example_versions(root),
    }
    missing = sorted(name for name, version in versions.items() if not isinstance(version, str))
    if missing:
        raise GateFailure(f"no version found in {', '.join(missing)}")
    return versions


def check_versions(root: Path = REPO) -> str:
    """Fail unless every version file holds the same version, and return it."""
    versions = read_versions(root)
    package = versions["pyproject.toml"]
    drift = [f"{name}={version}" for name, version in versions.items() if version != package]
    if drift:
        raise GateFailure(f"version files differ from pyproject.toml={package}: {', '.join(drift)}")
    return package


# PyPI renders a target with one of these schemes as a working link.
LINK_SCHEMES = {"https", "http", "mailto"}


def _is_portable_target(target: str) -> bool:
    """Return True for an in-page anchor or an absolute URL that PyPI links."""
    if target.startswith("#"):
        return True
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme not in LINK_SCHEMES:
        return False
    return bool(parsed.path) if parsed.scheme == "mailto" else bool(parsed.netloc)


class _HTMLTargets(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.targets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A browser strips leading and trailing ASCII whitespace from a URL attribute.
        self.targets.extend(
            (value or "").strip(" \t\n\f\r") for name, value in attrs if name in {"href", "src"}
        )

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def _html_targets(html: str) -> list[str]:
    parser = _HTMLTargets()
    parser.feed(html)
    parser.close()
    return parser.targets


def unportable_targets(markdown: str) -> list[tuple[int, str]]:
    """Return (line, target) for each link or image target PyPI cannot resolve.

    markdown-it-py parses the text as CommonMark, as PyPI does, so code blocks,
    code spans and escaped brackets hold no link. Raw HTML is read for ``href``
    and ``src``. It is imported here so that the other gates need only the
    standard library.
    """
    from markdown_it import MarkdownIt

    targets: list[tuple[int, str]] = []
    line = 1

    def walk(tokens) -> None:
        nonlocal line
        for token in tokens:
            if token.map:
                line = token.map[0] + 1
            if token.type == "link_open":
                targets.append((line, str(token.attrGet("href") or "")))
            elif token.type == "image":
                targets.append((line, str(token.attrGet("src") or "")))
            elif token.type in {"html_block", "html_inline"}:
                targets.extend((line, target) for target in _html_targets(token.content))
            if token.children:
                walk(token.children)

    walk(MarkdownIt("commonmark").enable("table").enable("strikethrough").parse(markdown))
    return sorted((number, target) for number, target in targets if not _is_portable_target(target))


def _long_description(data: bytes, source: str) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GateFailure(f"{source}: metadata is not UTF-8 ({exc})") from exc
    message = Parser(policy=policy.default).parsestr(text)
    content_type = str(message.get("Description-Content-Type", "")).split(";")[0].strip().lower()
    if content_type != "text/markdown":
        raise GateFailure(f"{source}: long description is not text/markdown")
    description = message.get_payload()
    if not isinstance(description, str) or not description.strip():
        raise GateFailure(f"{source}: long description is missing")
    return description


def read_long_description(path: Path) -> str:
    """Return the long description in the metadata of one wheel or source package."""
    if path.name.endswith(".whl"):
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            if len(names) != 1:
                raise GateFailure(f"{path.name}: expected one METADATA, found {len(names)}")
            return _long_description(archive.read(names[0]), path.name)
    with tarfile.open(path, mode="r:gz") as archive:
        members = [
            member
            for member in archive.getmembers()
            if member.isfile() and re.fullmatch(r"[^/]+/PKG-INFO", member.name)
        ]
        if len(members) != 1:
            raise GateFailure(f"{path.name}: expected one PKG-INFO, found {len(members)}")
        return _long_description(archive.extractfile(members[0]).read(), path.name)


def check_readme_links(dist: Path) -> list[Path]:
    """Fail unless the built wheel and source package carry only portable README links."""
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise GateFailure(
            f"expected one wheel and one source package in {dist}, "
            f"found {len(wheels)} and {len(sdists)}"
        )
    problems = []
    for path in (*wheels, *sdists):
        try:
            description = read_long_description(path)
        except (tarfile.TarError, zipfile.BadZipFile) as exc:
            raise GateFailure(f"{path.name}: package could not be read ({exc})") from exc
        problems.extend(
            f"{path.name} line {number}: {target!r}"
            for number, target in unportable_targets(description)
        )
    if problems:
        raise GateFailure(
            "the long description has links that do not work on PyPI; use an https://, "
            "http:// or mailto: URL, or an in-page anchor: " + "; ".join(problems)
        )
    return [*wheels, *sdists]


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
    commands.add_parser("versions")
    readme_links = commands.add_parser("readme-links")
    readme_links.add_argument("--dist", type=Path, required=True)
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
        if args.command == "versions":
            print(f"version files agree on {check_versions()}")
        elif args.command == "readme-links":
            for path in check_readme_links(args.dist):
                print(f"{path.name}: every README link and image is portable")
        elif args.command == "tag":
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
