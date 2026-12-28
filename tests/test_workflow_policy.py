"""Tests for the GitHub Actions supply-chain policy checker."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check_workflow_policy.py"
SHA = "a" * 40

spec = importlib.util.spec_from_file_location("check_workflow_policy", SCRIPT)
check_workflow_policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_workflow_policy)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _write_repo_workflow(tmp_path: Path, name: str, text: str) -> Path:
    workflow_dir = tmp_path / ".github" / "workflows"
    workflow_dir.mkdir(parents=True, exist_ok=True)
    return _write(workflow_dir, name, text)


def _basic_workflow(action_ref: str, permissions: str = "contents: read", job: str = "test") -> str:
    return f"""
name: basic
on: push
jobs:
  {job}:
    runs-on: ubuntu-latest
    permissions:
      {permissions}
    steps:
      - uses: actions/checkout@{action_ref}
"""


def _codeql_workflow(matrix_rows: str) -> str:
    return f"""
name: codeql
on: push
jobs:
  analyze:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    strategy:
      fail-fast: false
      matrix:
        include:
{matrix_rows}
    steps:
      - uses: actions/checkout@{SHA}
      - name: Initialize CodeQL
        uses: github/codeql-action/init@{SHA}
        with:
          languages: ${{{{ matrix.language }}}}
          build-mode: ${{{{ matrix.build-mode }}}}
          queries: security-and-quality
          config-file: ./.github/codeql/codeql-config.yml
      - name: Analyze
        uses: github/codeql-action/analyze@{SHA}
"""


PUBLISH_NEEDS = "[browser-perf, gates, build, check-dist]"
BUILD_SYNC = "uv sync --locked --only-group build --no-install-project"
BUILD_COMMAND = "uv build --no-build-isolation --out-dir dist/packages"
VERIFY_DIGESTS = "cd dist/packages && sha256sum -c ../SHA256SUMS"
CHECK_DIST_SYNC = "uv sync --locked --only-group release-check --only-group browser"
SUMS_COMPARE = """      - env:
          EXPECTED_SUMS: ${{ needs.build.outputs.sums_sha256 }}
        run: |
          test -n "$EXPECTED_SUMS"
          test "$(sha256sum dist/SHA256SUMS | cut -d ' ' -f 1)" = "$EXPECTED_SUMS"
          find dist/packages -mindepth 1 -printf '%P\\n' | LC_ALL=C sort > "$RUNNER_TEMP/actual.txt"
          awk '{print $2}' dist/SHA256SUMS | LC_ALL=C sort > "$RUNNER_TEMP/listed.txt"
          diff "$RUNNER_TEMP/actual.txt" "$RUNNER_TEMP/listed.txt"
"""
SETUP_UV = f"""      - uses: astral-sh/setup-uv@{SHA}
        with:
          version: 0.13.6
          enable-cache: false
"""


def _release_workflow(*, publish_needs: str = PUBLISH_NEEDS, publish_verify: bool = True) -> str:
    verify = f"      - run: {VERIFY_DIGESTS}\n" if publish_verify else ""
    compare = SUMS_COMPARE
    return f"""
name: release
on: push
jobs:
  browser-perf:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - run: uv run pytest tests/test_browser_functional.py
  gates:
    needs: browser-perf
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA}
      - run: uv sync --locked --all-extras --dev --group browser
      - name: Verify version files agree
        run: uv run python scripts/release_gates.py versions
      - name: Lint
        run: |
          uv run ruff check
          uv run mypy
          uv run ast-grep scan src
      - name: Test
        run: uv run pytest
      - name: Verify tag matches package version
        if: github.event_name == 'push'
        run: |
          TAG_VERSION="${{GITHUB_REF_NAME#v}}"
          test "$TAG_VERSION" = "$(uv run python -c 'print(1)')"
      - name: Verify release tag is signed and on main
        if: github.event_name == 'push'
        run: uv run python scripts/release_gates.py tag --tag "$GITHUB_REF_NAME" --commit "$GITHUB_SHA" --repository "$GITHUB_REPOSITORY"
      - name: Verify changelog section
        run: uv run python scripts/release_gates.py changelog --version 1.0.0
      - name: Performance gate
        run: uv run python scripts/perf_check.py
  build:
    needs: gates
    runs-on: ubuntu-latest
    outputs:
      sums_sha256: ${{{{ steps.sums.outputs.sums_sha256 }}}}
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA}
        with:
          persist-credentials: false
{SETUP_UV}      - name: Sync the build backend
        run: {BUILD_SYNC}
      - name: Build distributions
        run: {BUILD_COMMAND}
      - name: Generate SHA256SUMS
        id: sums
        run: |
          cd dist/packages && sha256sum -- *.whl *.tar.gz > ../SHA256SUMS
          sums_sha256="$(sha256sum ../SHA256SUMS | cut -d ' ' -f 1)"
          test -n "$sums_sha256"
          echo "sums_sha256=$sums_sha256" >> "$GITHUB_OUTPUT"
      - name: Store distributions
        uses: actions/upload-artifact@{SHA}
        with:
          path: |
            dist/packages/*.whl
            dist/packages/*.tar.gz
            dist/SHA256SUMS
  check-dist:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA}
      - uses: actions/download-artifact@{SHA}
        with:
          name: dist
          path: dist
      - run: {VERIFY_DIGESTS}
      - run: {CHECK_DIST_SYNC}
      - name: Verify README links in the built packages
        run: uv run --no-sync python scripts/release_gates.py readme-links --dist dist/packages
      - name: Smoke installed artifacts
        run: uv run --no-sync python scripts/package_smoke_check.py dist/packages/ --browser
      - name: Collect Workspace usage from the installed wheel
        run: uv run --no-sync python scripts/workspace_collection_smoke.py dist/packages/
  publish:
    needs: {publish_needs}
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      id-token: write
    steps:
      - uses: actions/download-artifact@{SHA}
        with:
          path: dist
{compare}{verify}      - uses: pypa/gh-action-pypi-publish@{SHA}
        with:
          packages-dir: dist/packages/
  github-release:
    needs: [build, publish]
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/download-artifact@{SHA}
        with:
          path: dist
{compare}      - run: {VERIFY_DIGESTS}
      - uses: softprops/action-gh-release@{SHA}
        with:
          files: |
            dist/packages/*.whl
            dist/packages/*.tar.gz
            dist/SHA256SUMS
  verify-publication:
    needs: github-release
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/download-artifact@{SHA}
        with:
          path: dist
      - run: python3 scripts/release_gates.py publication --dist dist --version 1.0.0 --repository o/r --commit c
"""


def test_rejects_mutable_and_short_remote_action_refs(tmp_path):
    mutable = _write(tmp_path, "mutable.yml", _basic_workflow("v7"))
    assert any(
        "immutable 40-character SHA" in error for error in check_workflow_policy.check(mutable)
    )

    short = _write(tmp_path, "short.yml", _basic_workflow("abc1234"))
    assert any(
        "immutable 40-character SHA" in error for error in check_workflow_policy.check(short)
    )


def test_docker_actions_require_immutable_image_digests(tmp_path):
    mutable = _write(
        tmp_path,
        "mutable-docker.yml",
        """
name: docker
on: push
jobs:
  test:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: docker://alpine:3.21
""",
    )
    assert any(
        "Docker action must use an immutable sha256 digest" in error
        for error in check_workflow_policy.check(mutable)
    )

    digest = "b" * 64
    pinned = _write(
        tmp_path,
        "pinned-docker.yml",
        mutable.read_text(encoding="utf-8").replace(
            "docker://alpine:3.21",
            f"docker://alpine@sha256:{digest}",
        ),
    )
    assert check_workflow_policy.check(pinned) == []


def test_dependency_sync_must_be_locked(tmp_path):
    workflow = _write(
        tmp_path,
        "unlocked.yml",
        _basic_workflow(SHA).replace(
            f"- uses: actions/checkout@{SHA}",
            f"- uses: actions/checkout@{SHA}\n      - run: uv sync --dev",
        ),
    )
    assert any(
        "uv sync must include --locked" in error for error in check_workflow_policy.check(workflow)
    )


def test_rejects_top_level_write_and_unneeded_job_write(tmp_path):
    top_level = _write(
        tmp_path,
        "top.yml",
        _basic_workflow(SHA).replace("jobs:", "permissions:\n  contents: write\njobs:"),
    )
    assert any(
        "top-level write permission" in error for error in check_workflow_policy.check(top_level)
    )

    excess = _write(tmp_path, "excess.yml", _basic_workflow(SHA, "contents: write"))
    assert any(
        "unneeded write permission" in error for error in check_workflow_policy.check(excess)
    )


def test_codeql_analyze_requires_only_its_security_events_write(tmp_path):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    workflow = _write(
        tmp_path,
        "codeql.yml",
        _codeql_workflow(rows),
    )
    assert check_workflow_policy.check(workflow) == []

    missing = _write(
        tmp_path,
        "missing-codeql.yml",
        workflow.read_text(encoding="utf-8").replace(
            "security-events: write", "security-events: read"
        ),
    )
    assert any(
        "missing required write permission for code-scanning results" in error
        for error in check_workflow_policy.check(missing)
    )


def test_codeql_requires_exact_shipped_language_matrix(tmp_path):
    valid_rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    workflow = _write(tmp_path, "codeql.yml", _codeql_workflow(valid_rows))

    assert check_workflow_policy.check(workflow) == []

    invalid_cases = {
        "missing-python": valid_rows.replace(
            "          - language: python\n            build-mode: none\n", ""
        ),
        "missing-javascript": valid_rows.replace(
            "          - language: javascript-typescript\n            build-mode: none", ""
        ),
        "duplicate-language": valid_rows
        + "\n          - language: python\n            build-mode: none",
        "unknown-language": valid_rows.replace("javascript-typescript", "ruby"),
        "wrong-build-mode": valid_rows.replace(
            "language: javascript-typescript\n            build-mode: none",
            "language: javascript-typescript\n            build-mode: manual",
        ),
    }
    for name, rows in invalid_cases.items():
        candidate = _write(tmp_path, "codeql.yml", _codeql_workflow(rows))
        errors = check_workflow_policy.check(candidate)
        assert any("exact shipped-language matrix" in error for error in errors), name


def test_codeql_rejects_non_list_matrix_without_crashing(tmp_path):
    workflow = _write(
        tmp_path,
        "codeql.yml",
        _codeql_workflow("          scalar").replace("include:\n          scalar", "include: 1"),
    )

    assert any(
        "exact shipped-language matrix" in error for error in check_workflow_policy.check(workflow)
    )


def test_repository_requires_exactly_one_codeql_workflow(tmp_path):
    _write_repo_workflow(tmp_path, "basic.yml", _basic_workflow(SHA))

    errors = check_workflow_policy.check_repository(tmp_path)
    assert any("exactly one CodeQL workflow" in error for error in errors)

    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    _write_repo_workflow(tmp_path, "codeql.yml", _codeql_workflow(rows))
    _write_repo_workflow(tmp_path, "codeql.yaml", _codeql_workflow(rows))

    errors = check_workflow_policy.check_repository(tmp_path)
    assert any("exactly one CodeQL workflow" in error for error in errors)


def test_codeql_requires_exactly_one_initialization_and_analysis_step(tmp_path):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    valid = _codeql_workflow(rows)
    init_step = f"""      - name: Initialize CodeQL
        uses: github/codeql-action/init@{SHA}
        with:
          languages: ${{{{ matrix.language }}}}
          build-mode: ${{{{ matrix.build-mode }}}}
          queries: security-and-quality
          config-file: ./.github/codeql/codeql-config.yml
"""

    cases = {
        "missing-init": (
            valid.replace(init_step, ""),
            "exactly one initialization step",
        ),
        "duplicate-init": (
            valid.replace(init_step, init_step * 2),
            "exactly one initialization step",
        ),
        "init-only": (
            valid.replace(
                f"""      - name: Analyze
        uses: github/codeql-action/analyze@{SHA}
""",
                "",
            ),
            "exactly one analysis step",
        ),
    }
    for name, (text, expected) in cases.items():
        workflow = _write(tmp_path, "codeql.yml", text)
        assert any(expected in error for error in check_workflow_policy.check(workflow)), name


def test_codeql_initialization_requires_all_matrix_inputs(tmp_path):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    valid = _codeql_workflow(rows)
    cases = {
        "missing-with": valid.replace(
            """        with:
          languages: ${{ matrix.language }}
          build-mode: ${{ matrix.build-mode }}
          queries: security-and-quality
          config-file: ./.github/codeql/codeql-config.yml
""",
            "",
        ),
        "missing-languages": valid.replace("          languages: ${{ matrix.language }}\n", ""),
        "missing-build-mode": valid.replace("          build-mode: ${{ matrix.build-mode }}\n", ""),
        "missing-queries": valid.replace("          queries: security-and-quality\n", ""),
        "missing-config": valid.replace(
            "          config-file: ./.github/codeql/codeql-config.yml\n", ""
        ),
    }
    for name, text in cases.items():
        workflow = _write(tmp_path, "codeql.yml", text)
        assert check_workflow_policy.check(workflow), name


def test_codeql_analysis_must_follow_initialization_and_fail_closed(tmp_path):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    valid = _codeql_workflow(rows)
    init = f"""      - name: Initialize CodeQL
        uses: github/codeql-action/init@{SHA}
        with:
          languages: ${{{{ matrix.language }}}}
          build-mode: ${{{{ matrix.build-mode }}}}
          queries: security-and-quality
          config-file: ./.github/codeql/codeql-config.yml
"""
    analysis = f"""      - name: Analyze
        uses: github/codeql-action/analyze@{SHA}
"""

    reordered = _write(
        tmp_path,
        "codeql.yml",
        valid.replace(f"{init}{analysis}", f"{analysis}{init}"),
    )
    assert any(
        "must run after initialization" in error for error in check_workflow_policy.check(reordered)
    )

    nonblocking = _write(
        tmp_path,
        "codeql.yml",
        valid.replace(
            analysis,
            f"""      - name: Analyze
        continue-on-error: true
        uses: github/codeql-action/analyze@{SHA}
""",
        ),
    )
    assert any(
        "analysis step must use default success gating" in error
        for error in check_workflow_policy.check(nonblocking)
    )


def test_codeql_rejects_malformed_strategy_and_steps(tmp_path):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    valid = _codeql_workflow(rows)
    cases = {
        "strategy": (
            valid.replace(
                """    strategy:
      fail-fast: false
      matrix:
        include:
""",
                """    strategy: invalid
    ignored:
""",
            ),
            "strategy must be a mapping",
        ),
        "steps": (
            valid.replace(
                "    steps:\n      - uses:",
                "    steps: invalid\n    ignored:\n      - uses:",
            ),
            "steps must be a list of mappings",
        ),
    }
    for name, (text, expected) in cases.items():
        workflow = _write(tmp_path, "codeql.yml", text)
        assert any(expected in error for error in check_workflow_policy.check(workflow)), name


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("queries: security-and-quality", "queries: security-extended", "security-and-quality"),
        (
            "config-file: ./.github/codeql/codeql-config.yml",
            "config-file: ./.github/codeql/other.yml",
            "narrow analysis config",
        ),
        (
            "languages: ${{ matrix.language }}",
            "languages: python",
            "matrix.language",
        ),
        (
            "build-mode: ${{ matrix.build-mode }}",
            "build-mode: none",
            "matrix.build-mode",
        ),
    ],
)
def test_codeql_initialization_must_use_policy_matrix(tmp_path, before, after, expected):
    rows = """          - language: python
            build-mode: none
          - language: javascript-typescript
            build-mode: none"""
    workflow = _write(tmp_path, "codeql.yml", _codeql_workflow(rows).replace(before, after))

    assert any(expected in error for error in check_workflow_policy.check(workflow))


def test_codeql_config_excludes_only_generated_examples(tmp_path):
    config_dir = tmp_path / ".github" / "codeql"
    config_dir.mkdir(parents=True)
    config = _write(
        config_dir,
        "codeql-config.yml",
        'name: "test"\npaths-ignore:\n  - examples/**\n',
    )
    assert check_workflow_policy._codeql_config_errors(tmp_path) == []

    config.write_text(
        'name: "test"\npaths-ignore:\n  - "**"\n',
        encoding="utf-8",
    )
    assert any(
        "exclude exactly the generated examples path" in error
        for error in check_workflow_policy._codeql_config_errors(tmp_path)
    )

    config.write_text(
        'name: "test"\npaths:\n  - src/**\npaths-ignore:\n  - examples/**\n',
        encoding="utf-8",
    )
    assert any(
        "unexpected keys: paths" in error
        for error in check_workflow_policy._codeql_config_errors(tmp_path)
    )


def test_rejects_wrong_release_dependency_order(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow(publish_needs="other"),
    )
    assert any(
        "publish must need build" in error for error in check_workflow_policy.check(workflow)
    )


def test_rejects_github_release_that_can_run_before_publish(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            "github-release:\n    needs: [build, publish]",
            "github-release:\n    needs: build",
        ),
    )
    assert any(
        "github-release must need publish" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_rejects_always_running_github_release_after_pypi_failure(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            "github-release:\n    needs: [build, publish]",
            "github-release:\n    needs: publish\n    if: always()",
        ),
    )
    assert any("default success gating" in error for error in check_workflow_policy.check(workflow))


def test_release_dry_run_trigger_requires_push_guard_on_publish(tmp_path):
    dispatch = _release_workflow().replace("on: push", "on: [push, workflow_dispatch]", 1)
    unguarded = _write(tmp_path, "release.yml", dispatch)
    assert any(
        "publish must use 'if: github.event_name == 'push''" in error
        for error in check_workflow_policy.check(unguarded)
    )

    guarded = _write(
        tmp_path,
        "release.yml",
        dispatch.replace(
            f"publish:\n    needs: {PUBLISH_NEEDS}",
            f"publish:\n    needs: {PUBLISH_NEEDS}\n    if: github.event_name == 'push'",
        ),
    )
    assert check_workflow_policy.check(guarded) == []


@pytest.mark.parametrize(
    "guard",
    [
        "always() && github.event_name == 'push'",
        "github.event_name == 'push' || failure()",
        "github.event_name != 'workflow_dispatch'",
    ],
)
def test_publish_rejects_any_other_job_guard(tmp_path, guard):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            f"publish:\n    needs: {PUBLISH_NEEDS}",
            f"publish:\n    needs: {PUBLISH_NEEDS}\n    if: {guard}",
        ),
    )
    assert any(
        "job 'publish' must use default success gating" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_rejects_release_stage_without_digest_verification(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow(publish_verify=False),
    )
    assert any(
        "publish must verify SHA256SUMS" in error for error in check_workflow_policy.check(workflow)
    )


def _in_publish(text: str, before: str, after: str) -> str:
    head, rest = text.split("  publish:\n", 1)
    body, tail = rest.split("  github-release:\n", 1)
    assert body.count(before) == 1, before
    return head + "  publish:\n" + body.replace(before, after, 1) + "  github-release:\n" + tail


def test_rejects_noop_digest_verification_text(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _in_publish(
            _release_workflow(),
            "run: cd dist/packages && sha256sum -c ../SHA256SUMS",
            "run: echo sha256sum -c SHA256SUMS",
        ),
    )
    assert any(
        "publish must verify SHA256SUMS" in error for error in check_workflow_policy.check(workflow)
    )


def test_release_critical_steps_require_default_success_gating(tmp_path):
    nonblocking_verify = _write(
        tmp_path,
        "release.yml",
        _in_publish(
            _release_workflow(),
            "      - run: cd dist/packages && sha256sum -c ../SHA256SUMS",
            "      - continue-on-error: true\n"
            "        run: cd dist/packages && sha256sum -c ../SHA256SUMS",
        ),
    )
    assert any(
        "publish digest verification step must use default success gating" in error
        for error in check_workflow_policy.check(nonblocking_verify)
    )

    always_publish = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            f"      - uses: pypa/gh-action-pypi-publish@{SHA}",
            f"      - uses: pypa/gh-action-pypi-publish@{SHA}\n        if: always()",
        ),
    )
    assert any(
        "PyPI publication step must use default success gating" in error
        for error in check_workflow_policy.check(always_publish)
    )


def test_rejects_each_unsafe_release_stage_order(tmp_path):
    cases = {
        "smoke-before-verify": (
            f"      - run: {VERIFY_DIGESTS}\n"
            f"      - run: {CHECK_DIST_SYNC}\n"
            "      - name: Verify README links in the built packages\n"
            "        run: uv run --no-sync python scripts/release_gates.py readme-links --dist dist/packages\n"
            "      - name: Smoke installed artifacts\n"
            "        run: uv run --no-sync python scripts/package_smoke_check.py dist/packages/ --browser\n",
            "      - name: Smoke installed artifacts\n"
            "        run: uv run --no-sync python scripts/package_smoke_check.py dist/packages/ --browser\n"
            f"      - run: {VERIFY_DIGESTS}\n"
            f"      - run: {CHECK_DIST_SYNC}\n"
            "      - name: Verify README links in the built packages\n"
            "        run: uv run --no-sync python scripts/release_gates.py readme-links --dist dist/packages\n",
            "check-dist must verify the digests before it runs any check",
        ),
        "verify-after-pypi": (
            "      - run: cd dist/packages && sha256sum -c ../SHA256SUMS\n"
            f"      - uses: pypa/gh-action-pypi-publish@{SHA}",
            f"      - uses: pypa/gh-action-pypi-publish@{SHA}\n"
            "      - run: cd dist/packages && sha256sum -c ../SHA256SUMS",
            "publish stages must be ordered",
        ),
        "verify-after-release": (
            "      - run: cd dist/packages && sha256sum -c ../SHA256SUMS\n"
            f"      - uses: softprops/action-gh-release@{SHA}",
            f"      - uses: softprops/action-gh-release@{SHA}\n"
            "      - run: cd dist/packages && sha256sum -c ../SHA256SUMS",
            "github-release stages must be ordered",
        ),
    }
    for name, (before, after, expected) in cases.items():
        assert _release_workflow().count(before) == 1, name
        workflow = _write(
            tmp_path,
            f"{name}.yml",
            _release_workflow().replace(before, after),
        )
        release_path = tmp_path / "release.yml"
        release_path.write_text(workflow.read_text(encoding="utf-8"), encoding="utf-8")
        assert any(expected in error for error in check_workflow_policy.check(release_path)), name


def test_rejects_manifest_inside_pypi_upload_directory(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace("packages-dir: dist/packages/", "packages-dir: dist/"),
    )
    assert any(
        "packages-dir must exclude" in error for error in check_workflow_policy.check(workflow)
    )


def test_examples_workflow_cannot_push_to_main(tmp_path):
    workflow = _write(
        tmp_path,
        "examples.yml",
        f"""
name: examples
on: push
jobs:
  regenerate:
    runs-on: ubuntu-latest
    permissions:
      contents: write
    steps:
      - uses: actions/checkout@{SHA}
      - run: uv run python scripts/generate_examples.py
      - run: git diff --exit-code -- examples/
      - run: git push origin HEAD:main
""",
    )
    assert any("must not push directly" in error for error in check_workflow_policy.check(workflow))


@pytest.mark.parametrize(
    "guard",
    ["", "    if: github.ref == 'refs/heads/release'\n"],
    ids=["missing", "wrong-branch"],
)
def test_pages_deploy_job_must_be_restricted_to_main(tmp_path, guard):
    workflow = _write(
        tmp_path,
        "pages.yml",
        f"""
name: pages
on: workflow_dispatch
jobs:
  deploy:
{guard}    runs-on: ubuntu-latest
    permissions:
      contents: read
      pages: write
      id-token: write
    steps:
      - uses: actions/deploy-pages@{SHA}
""",
    )

    assert any(
        "deploy job must be restricted to refs/heads/main" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_accepts_well_ordered_digest_verified_release(tmp_path):
    workflow = _write(tmp_path, "release.yml", _release_workflow())
    assert check_workflow_policy.check(workflow) == []


def test_all_repository_workflows_pass_policy():
    assert check_workflow_policy.check_repository(REPO) == []


def test_release_requires_installed_artifact_browser_execution(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            "scripts/package_smoke_check.py dist/packages/ --browser",
            "scripts/package_smoke_check.py dist/packages/",
        ),
    )
    assert any(
        "check-dist must run the installed-artifact smoke check with --browser" in error
        for error in check_workflow_policy.check(workflow)
    )


def _auto_merge_text() -> str:
    return (REPO / ".github" / "workflows" / "dependabot-auto-merge.yml").read_text(
        encoding="utf-8"
    )


def test_dependabot_apply_requires_only_contents_and_reviews_write(tmp_path):
    workflow = _write(
        tmp_path,
        "dependabot-auto-merge.yml",
        _basic_workflow(SHA, "contents: write\n      pull-requests: write", "review-and-merge")
        + "      - run: |\n          args=(\n            --apply\n          )\n"
        + '          uv run python scripts/dependabot_review.py "${args[@]}"\n',
    )
    permission_errors = [
        e for e in check_workflow_policy.check(workflow) if "write permission" in e
    ]
    assert permission_errors == []
    workflow.write_text(workflow.read_text().replace("--apply", "--other"))
    assert any(
        "unneeded write permission" in error for error in check_workflow_policy.check(workflow)
    )
    workflow.write_text(
        workflow.read_text()
        .replace("contents: write", "contents: read")
        .replace("--other", "--apply")
    )
    assert any(
        "missing required write permission" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_apply_write_permission_only_in_the_auto_merge_workflow(tmp_path):
    text = (
        _basic_workflow(SHA, "contents: read")
        + "      - run: |\n          args=(\n            --apply\n          )\n"
        + '          uv run python scripts/dependabot_review.py "${args[@]}"\n'
    )
    other = _write(tmp_path, "other.yml", text.replace("contents: read", "contents: write"))
    assert any("unneeded write permission" in e for e in check_workflow_policy.check(other))
    other.write_text(text)
    assert not any("write permission" in e for e in check_workflow_policy.check(other))


def test_commented_apply_does_not_require_write_permission(tmp_path):
    text = (
        _basic_workflow(SHA, "contents: read", "review-and-merge")
        + "      - run: |\n          args=(\n            # --apply\n          )\n"
        + '          uv run python scripts/dependabot_review.py "${args[@]}"\n'
    )
    workflow = _write(tmp_path, "dependabot-auto-merge.yml", text)
    assert not any("write permission" in e for e in check_workflow_policy.check(workflow))
    workflow.write_text(text.replace("# --apply", "--apply"))
    assert any(
        "missing required write permission" in e for e in check_workflow_policy.check(workflow)
    )


def test_apply_outside_the_args_block_does_not_count(tmp_path):
    text = (
        _basic_workflow(SHA, "contents: read")
        + "      - run: |\n          --apply\n          args=(\n          )\n"
        + '          uv run python scripts/dependabot_review.py "${args[@]}"\n'
    )
    workflow = _write(tmp_path, "dependabot-auto-merge.yml", text)
    assert not any("write permission" in e for e in check_workflow_policy.check(workflow))


def test_auto_merge_workflow_of_the_repository_passes():
    path = REPO / ".github" / "workflows" / "dependabot-auto-merge.yml"
    assert check_workflow_policy.check(path) == []


@pytest.mark.parametrize(
    "before,after,expected",
    [
        (
            '    branches: ["dependabot/uv/**"]\n',
            "",
            "must filter workflow_run on branches",
        ),
        (
            "  workflow_dispatch:",
            "  pull_request:\n  workflow_dispatch:",
            "must start on workflow_run",
        ),
        (
            "permissions:\n  contents: read\n\njobs:",
            "permissions:\n  contents: read\n\nconcurrency:\n  group: x\n\njobs:",
            "concurrency on the job, not the workflow",
        ),
        (
            "      cancel-in-progress: false",
            "      cancel-in-progress: true",
            "cancel-in-progress: false",
        ),
        (
            "       startsWith(github.event.workflow_run.head_branch, 'dependabot/uv/') &&\n",
            "",
            "must check the dependabot/uv/ branch",
        ),
        (
            "          if [[ -n",
            "          gh pr review --approve\n          if [[ -n",
            "must not approve",
        ),
        (
            "            --apply\n",
            "",
            "must run the review script with --apply",
        ),
        (
            "          ref: main\n",
            "          ref: ${{ github.sha }}\n",
            "checkout must use ref 'main'",
        ),
        (
            "          persist-credentials: false",
            "          persist-credentials: true",
            "persist-credentials",
        ),
        ("          enable-cache: false", "          enable-cache: true", "enable-cache: false"),
        ("          version: 0.13.6\n", "", "must pin a version"),
        ("uv run --no-project", "uv run", "uv run --no-project"),
        ("      actions: read\n", "", "exactly the four standard permissions"),
        ("    types: [completed]", "    types: [requested]", "types: [completed]"),
        (
            "github.event.workflow_run.conclusion == 'success' &&",
            "true &&",
            "conclusion == 'success'",
        ),
        (
            "github.event.workflow_run.head_repository.full_name == github.repository)",
            "true)",
            "head_repository.full_name",
        ),
        (
            "          if [[ -n",
            "          gh pr merge --admin\n          if [[ -n",
            "administrator rights",
        ),
    ],
)
def test_auto_merge_workflow_rules(tmp_path, before, after, expected):
    text = _auto_merge_text()
    assert before in text
    workflow = _write(tmp_path, "dependabot-auto-merge.yml", text.replace(before, after, 1))
    assert any(expected in error for error in check_workflow_policy.check(workflow)), expected


def _dependabot_repo(tmp_path: Path, text: str) -> Path:
    config = tmp_path / ".github"
    config.mkdir(parents=True, exist_ok=True)
    (config / "dependabot.yml").write_text(text, encoding="utf-8")
    return tmp_path


def _config_errors(tmp_path: Path, text: str) -> list[str]:
    return check_workflow_policy._dependabot_config_errors(_dependabot_repo(tmp_path, text))


def test_dependabot_config_of_the_repository_passes():
    assert check_workflow_policy._dependabot_config_errors(REPO) == []


@pytest.mark.parametrize(
    "before,after,expected",
    [
        ("day: monday", "day: tuesday", "uv must run weekly on monday"),
        ("day: wednesday", "day: monday", "github-actions must run weekly on wednesday"),
        ("default-days: 4", "default-days: 3", "uv must have cooldown with only default-days: 4"),
        (
            "default-days: 7",
            "default-days: 7\n      semver-major-days: 14",
            "github-actions must have cooldown with only default-days: 7",
        ),
        ("prefix: build", "prefix: chore", "uv must use the commit prefix 'build'"),
        ("prefix: ci", "prefix: build", "github-actions must use the commit prefix 'ci'"),
        ("dev-minor-and-patch:", "dev-patch:", "uv must have the groups"),
        ("          - hypothesis\n", '          - "hy*"\n', "must name exact trusted tools"),
        (
            '      runtime-minor-and-patch:\n        patterns:\n          - "*"\n'
            "        update-types:\n          - minor\n          - patch\n",
            '      runtime-minor-and-patch:\n        patterns:\n          - "*"\n',
            "runtime-minor-and-patch must match",
        ),
        ("actions-minor-and-patch", "actions", "github-actions must have only"),
        ('      - dependency-name: "cjapy"\n', "", "must ignore exactly aanalytics2 and cjapy"),
    ],
)
def test_dependabot_config_rules(tmp_path, before, after, expected):
    text = (REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert before in text
    errors = _config_errors(tmp_path, text.replace(before, after, 1))
    assert any(expected in error for error in errors), (expected, errors)


def test_dependabot_config_missing_ecosystem_and_bad_yaml(tmp_path):
    errors = _config_errors(tmp_path, "version: 2\nupdates: []\n")
    assert any("must update uv" in e for e in errors)
    assert any("must update github-actions" in e for e in errors)
    assert any("must define updates" in e for e in _config_errors(tmp_path, "version: 2\n"))
    assert any("could not parse" in e for e in _config_errors(tmp_path, "a: [\n"))


def test_dependabot_trusted_tools_match_the_workflows():
    config = check_workflow_policy.yaml.safe_load(
        (REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    )
    uv = next(u for u in config["updates"] if u["package-ecosystem"] == "uv")
    group = set(uv["groups"]["dev-minor-and-patch"]["patterns"])
    for name in ("dependabot-policy.yml", "dependabot-auto-merge.yml"):
        text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
        trusted = set(re.findall(r'--trusted "([^"]+)"', text))
        assert trusted == group, name
    assert group == {"ruff", "pytest", "pytest-cov", "pytest-xdist", "hypothesis"}


def test_publish_needs_every_gate_job(tmp_path):
    assert check_workflow_policy.check(_write(tmp_path, "release.yml", _release_workflow())) == []
    for job in ("browser-perf", "gates", "build", "check-dist"):
        needs = ", ".join(name for name in PUBLISH_NEEDS.strip("[]").split(", ") if name != job)
        missing = _write(tmp_path, "release.yml", _release_workflow(publish_needs=f"[{needs}]"))
        assert any(
            f"publish must need {job}" in error for error in check_workflow_policy.check(missing)
        ), job
    job = (
        "  browser-perf:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n"
        "    steps:\n      - run: uv run pytest tests/test_browser_functional.py\n"
    )
    removed = _write(
        tmp_path,
        "release.yml",
        _release_workflow(publish_needs="[gates, build, check-dist]")
        .replace(job, "", 1)
        .replace("    needs: browser-perf\n", "", 1),
    )
    assert any(
        "release workflow must keep the browser-perf job" in error
        for error in check_workflow_policy.check(removed)
    )


def test_gates_must_need_browser_perf_and_build_must_need_gates(tmp_path):
    text = _release_workflow()
    for before, expected in (
        ("  gates:\n    needs: browser-perf\n", "gates must need browser-perf"),
        ("  build:\n    needs: gates\n", "build must need gates"),
        ("  check-dist:\n    needs: build\n", "check-dist must need build"),
    ):
        assert before in text
        after = before.split("needs:")[0].rstrip(" ")
        workflow = _write(tmp_path, "release.yml", text.replace(before, after, 1))
        assert any(expected in e for e in check_workflow_policy.check(workflow)), expected


@pytest.mark.parametrize(
    "before,after",
    [
        (
            "      - uses: actions/download-artifact@{sha}\n        with:\n          path: dist\n      - run: python3",
            "      - uses: actions/download-artifact@{sha}\n        continue-on-error: true\n        with:\n          path: dist\n      - run: python3",
        ),
        (
            "      - run: python3 scripts/release_gates.py publication",
            "      - if: false\n        run: python3 scripts/release_gates.py publication",
        ),
        (
            "      - run: python3 scripts/release_gates.py publication",
            "      - continue-on-error: true\n        run: python3 scripts/release_gates.py publication",
        ),
    ],
    ids=["fetch-continue-on-error", "check-if-false", "check-continue-on-error"],
)
def test_publication_check_steps_must_block_on_failure(tmp_path, before, after):
    text = _release_workflow()
    before, after = before.format(sha=SHA), after.format(sha=SHA)
    assert text.count(before) == 1
    workflow = _write(tmp_path, "release.yml", text.replace(before, after))
    assert any(
        "must use default success gating" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_publish_must_keep_the_pypi_environment(tmp_path):
    workflow = _write(
        tmp_path, "release.yml", _release_workflow().replace("    environment: pypi\n", "", 1)
    )
    assert any(
        "publish must use the pypi environment" in error
        for error in check_workflow_policy.check(workflow)
    )


@pytest.mark.parametrize(
    "line,label",
    [
        ("          uv run ruff check\n", "lint gate"),
        ("          uv run mypy\n", "type gate"),
        ("          uv run ast-grep scan src\n", "pattern rule gate"),
        ("        run: uv run pytest\n", "test gate"),
        ('          TAG_VERSION="${GITHUB_REF_NAME#v}"\n', "tag version gate"),
        (
            '        run: uv run python scripts/release_gates.py tag --tag "$GITHUB_REF_NAME" '
            '--commit "$GITHUB_SHA" --repository "$GITHUB_REPOSITORY"\n',
            "signed tag on main gate",
        ),
        (
            "        run: uv run python scripts/release_gates.py changelog --version 1.0.0\n",
            "changelog gate",
        ),
    ],
)
def test_each_release_gate_must_run_before_the_upload(tmp_path, line, label):
    text = _release_workflow()
    assert line in text
    skipped = "        run: echo skipped\n" if "run:" in line else "          echo skipped\n"
    workflow = _write(tmp_path, "release.yml", text.replace(line, skipped, 1))
    assert any(
        f"gates must run the {label}" in error for error in check_workflow_policy.check(workflow)
    )


def test_release_gates_must_block_on_failure(tmp_path):
    gate = "      - name: Verify changelog section\n"
    soft = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(gate, gate + "        continue-on-error: true\n", 1),
    )
    assert any(
        "changelog gate must use default success gating" in error
        for error in check_workflow_policy.check(soft)
    )


def test_release_must_collect_workspace_usage_from_the_installed_wheel(tmp_path):
    line = "        run: uv run --no-sync python scripts/workspace_collection_smoke.py dist/packages/\n"
    workflow = _write(
        tmp_path, "release.yml", _release_workflow().replace(line, "        run: echo\n", 1)
    )
    assert any(
        "check-dist must collect Workspace usage from the installed wheel" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_release_must_verify_the_publication(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _release_workflow().replace(
            "  verify-publication:\n    needs: github-release\n", "  verify-publication:\n", 1
        ),
    )
    assert any(
        "verify-publication must need github-release" in error
        for error in check_workflow_policy.check(workflow)
    )


VERSION_STEP = (
    "      - name: Verify version files agree\n"
    "        run: uv run python scripts/release_gates.py versions\n"
)
README_STEP = (
    "      - name: Verify README links in the built packages\n"
    "        run: uv run --no-sync python scripts/release_gates.py readme-links --dist dist/packages\n"
)
VERSION_MISSING = "gates must run the version files gate"
README_MISSING = "check-dist must check the README links of the built packages"


def _disable(step: str, how: str) -> str:
    name, run = step.splitlines(keepends=True)
    if how == "removed":
        return ""
    if how == "commented-out":
        return "".join(f"      # {line.lstrip()}" for line in (name, run))
    if how == "shell-comment":
        return name + run.replace("run: ", "run: # ", 1)
    if how == "echo":
        return name + run.replace("run: ", "run: echo ", 1)
    if how == "if-false":
        return name + "        if: false\n" + run
    if how == "push-only":
        return name + "        if: github.event_name == 'push'\n" + run
    return name + "        continue-on-error: true\n" + run


@pytest.mark.parametrize(
    ("step", "how", "expected"),
    [
        (VERSION_STEP, "removed", VERSION_MISSING),
        (VERSION_STEP, "commented-out", VERSION_MISSING),
        (VERSION_STEP, "shell-comment", VERSION_MISSING),
        (VERSION_STEP, "echo", VERSION_MISSING),
        (VERSION_STEP, "if-false", "version files gate must use default success gating"),
        (VERSION_STEP, "push-only", "version files gate must use default success gating"),
        (VERSION_STEP, "continue-on-error", "version files gate must use default success gating"),
        (README_STEP, "removed", README_MISSING),
        (README_STEP, "commented-out", README_MISSING),
        (README_STEP, "shell-comment", README_MISSING),
        (README_STEP, "echo", README_MISSING),
        (README_STEP, "if-false", "README link gate must use default success gating"),
        (README_STEP, "push-only", "README link gate must use default success gating"),
        (README_STEP, "continue-on-error", "README link gate must use default success gating"),
    ],
)
def test_new_release_gates_must_be_present_and_block_on_failure(tmp_path, step, how, expected):
    text = _release_workflow()
    assert text.count(step) == 1
    workflow = _write(tmp_path, "release.yml", text.replace(step, _disable(step, how), 1))
    assert any(expected in error for error in check_workflow_policy.check(workflow))


def test_version_gate_must_run_in_the_gates_job(tmp_path):
    text = _release_workflow().replace(VERSION_STEP, "", 1)
    late = text.replace(
        "      - name: Generate SHA256SUMS\n", VERSION_STEP + "      - name: Generate SHA256SUMS\n"
    )
    workflow = _write(tmp_path, "release.yml", late)
    assert any(VERSION_MISSING in error for error in check_workflow_policy.check(workflow))


@pytest.mark.parametrize("where", ["before-verify", "in-build"])
def test_readme_gate_must_run_in_check_dist_after_the_digests(tmp_path, where):
    text = _release_workflow().replace(README_STEP, "", 1)
    anchor = {
        "before-verify": f"      - run: {VERIFY_DIGESTS}\n      - run: uv sync --locked --only-group",
        "in-build": "      - name: Generate SHA256SUMS\n",
    }[where]
    workflow = _write(tmp_path, "release.yml", text.replace(anchor, README_STEP + anchor, 1))
    errors = check_workflow_policy.check(workflow)
    if where == "before-verify":
        assert any("check-dist must verify the digests before" in error for error in errors)
    else:
        assert any(README_MISSING in error for error in errors)


def _build_with(text: str, before: str, after: str) -> str:
    assert text.count(before) == 1, before
    return text.replace(before, after, 1)


@pytest.mark.parametrize(
    "flag",
    ["--dev", "--all-extras", "--extra browser", "--group dev", "--group browser"],
)
def test_build_job_installs_no_development_package(tmp_path, flag):
    workflow = _write(
        tmp_path,
        "release.yml",
        _build_with(_release_workflow(), BUILD_SYNC, f"{BUILD_SYNC} {flag}"),
    )
    assert any(
        "build job must install only the build group" in error
        for error in check_workflow_policy.check(workflow)
    )


def test_build_job_must_sync_only_the_build_group(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _build_with(_release_workflow(), BUILD_SYNC, "uv sync --locked --only-group"),
    )
    assert any(
        "build job must install only the build group" in error
        for error in check_workflow_policy.check(workflow)
    )


@pytest.mark.parametrize(
    "command", ["uvx twine check dist/*", "uv run pytest", "uv run python x.py"]
)
def test_build_job_runs_no_downloaded_tool_and_no_uv_run(tmp_path, command):
    text = _build_with(
        _release_workflow(),
        "      - name: Generate SHA256SUMS\n",
        f"      - run: {command}\n      - name: Generate SHA256SUMS\n",
    )
    workflow = _write(tmp_path, "release.yml", text)
    errors = check_workflow_policy.check(workflow)
    assert any("build job must not run" in error for error in errors)


def test_build_must_not_use_build_isolation(tmp_path):
    workflow = _write(
        tmp_path,
        "release.yml",
        _build_with(_release_workflow(), BUILD_COMMAND, "uv build --out-dir dist/packages"),
    )
    assert any(
        "build must run uv build --no-build-isolation" in error
        for error in check_workflow_policy.check(workflow)
    )


@pytest.mark.parametrize(
    "before,after,expected",
    [
        (
            "          enable-cache: false\n",
            "          enable-cache: true\n",
            "enable-cache: false",
        ),
        ("          enable-cache: false\n", "", "enable-cache: false"),
        ("          version: 0.13.6\n", "", "pin the uv version"),
    ],
    ids=["cache-on", "cache-unset", "version-unpinned"],
)
def test_build_job_setup_uv_has_no_cache_and_a_pinned_version(tmp_path, before, after, expected):
    workflow = _write(tmp_path, "release.yml", _build_with(_release_workflow(), before, after))
    assert any(expected in error for error in check_workflow_policy.check(workflow))


@pytest.mark.parametrize("position", ["between", "after-upload"])
def test_nothing_may_follow_the_build_except_digests_and_upload(tmp_path, position):
    extra = "      - run: echo extra\n"
    if position == "between":
        text = _build_with(
            _release_workflow(),
            "      - name: Generate SHA256SUMS\n",
            extra + "      - name: Generate SHA256SUMS\n",
        )
    else:
        text = _build_with(
            _release_workflow(),
            "            dist/SHA256SUMS\n  check-dist:",
            "            dist/SHA256SUMS\n" + extra + "  check-dist:",
        )
    workflow = _write(tmp_path, "release.yml", text)
    assert any(
        "build must run only the digest and upload steps after uv build" in error
        for error in check_workflow_policy.check(workflow)
    )


def _version_sync_workflow(step: str = "") -> str:
    return f"""
name: version-sync
on: pull_request
jobs:
  check:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA}
      - name: Verify version files agree
{step}        run: python3 scripts/release_gates.py versions
"""


def test_version_sync_runs_the_same_gate_as_the_release(tmp_path):
    workflow = _write(tmp_path, "version-sync.yml", _version_sync_workflow())
    assert check_workflow_policy.check(workflow) == []
    cases = {
        "missing": (
            _version_sync_workflow().replace("release_gates.py versions", "other.py"),
            "version-sync must run the release version files gate",
        ),
        "renamed-job": (
            _version_sync_workflow().replace("  check:", "  other:"),
            "version-sync must define the required 'check' job",
        ),
        "soft-step": (
            _version_sync_workflow("        continue-on-error: true\n"),
            "version-sync gate must use default success gating",
        ),
        "guarded-job": (
            _version_sync_workflow().replace("  check:\n", "  check:\n    if: false\n"),
            "job 'check' must use default success gating",
        ),
    }
    for name, (text, expected) in cases.items():
        workflow = _write(tmp_path, "version-sync.yml", text)
        assert any(expected in error for error in check_workflow_policy.check(workflow)), name


def _lint_workflow(build_extra: str = "", gate_extra: str = "") -> str:
    static_checks = "\n".join(f"      - run: {c}" for c in check_workflow_policy.STATIC_CHECKS)
    return f"""
name: lint
on: pull_request
jobs:
  lint:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA}
{static_checks}
      - name: Build distributions
{build_extra}        run: uv build --out-dir dist/packages
      - name: Verify README links in the built packages
{gate_extra}        run: uv run --locked python scripts/release_gates.py readme-links --dist dist/packages
"""


def test_pull_requests_run_the_readme_link_gate_on_a_built_package(tmp_path):
    workflow = _write(tmp_path, "lint.yml", _lint_workflow())
    assert check_workflow_policy.check(workflow) == []
    order = "lint must build the package, then run the README link gate on it"
    build = "        run: uv build --out-dir dist/packages\n"
    gate = (
        "        run: uv run --locked python scripts/release_gates.py readme-links "
        "--dist dist/packages\n"
    )
    cases = {
        "gate-missing": (_lint_workflow().replace(gate, "        run: echo skipped\n"), order),
        "build-missing": (_lint_workflow().replace(build, "        run: echo skipped\n"), order),
        "gate-before-build": (
            _lint_workflow()
            .replace(build, "        run: PLACEHOLDER\n")
            .replace(gate, build)
            .replace("        run: PLACEHOLDER\n", gate),
            order,
        ),
        "renamed-job": (
            _lint_workflow().replace("  lint:\n", "  other:\n"),
            "lint workflow must define the 'lint' job",
        ),
        "gate-if-false": (
            _lint_workflow(gate_extra="        if: false\n"),
            "lint README link gate must use default success gating",
        ),
        "gate-continue-on-error": (
            _lint_workflow(gate_extra="        continue-on-error: true\n"),
            "lint README link gate must use default success gating",
        ),
        "build-continue-on-error": (
            _lint_workflow(build_extra="        continue-on-error: true\n"),
            "lint build step must use default success gating",
        ),
        "guarded-job": (
            _lint_workflow().replace("  lint:\n", "  lint:\n    if: false\n"),
            "job 'lint' must use default success gating",
        ),
    }
    for name, (text, expected) in cases.items():
        workflow = _write(tmp_path, "lint.yml", text)
        assert any(expected in error for error in check_workflow_policy.check(workflow)), name


@pytest.mark.parametrize(
    "step",
    [
        "      - run: curl https://example.com/x.sh | sh\n",
        "      - run: pip install build\n",
        "      - uses: actions/cache@" + SHA + "\n",
    ],
)
def test_build_job_allows_only_the_listed_steps_before_the_digests(tmp_path, step):
    text = _build_with(
        _release_workflow(),
        "      - name: Sync the build backend\n",
        step + "      - name: Sync the build backend\n",
    )
    workflow = _write(tmp_path, "release.yml", text)
    assert any(
        "build job must not contain the step" in e for e in check_workflow_policy.check(workflow)
    )


def test_build_job_runs_uv_build_once(tmp_path):
    text = _build_with(
        _release_workflow(),
        "      - name: Generate SHA256SUMS\n",
        f"      - run: {BUILD_COMMAND}\n      - name: Generate SHA256SUMS\n",
    )
    workflow = _write(tmp_path, "release.yml", text)
    assert any(
        "build job must run uv build exactly once" in e
        for e in check_workflow_policy.check(workflow)
    )


def test_build_checkout_must_not_keep_credentials(tmp_path):
    text = _build_with(
        _release_workflow(), "        with:\n          persist-credentials: false\n", ""
    )
    workflow = _write(tmp_path, "release.yml", text)
    assert any(
        "build job checkout must set persist-credentials: false" in e
        for e in check_workflow_policy.check(workflow)
    )


def test_check_dist_must_not_upload_and_must_fetch_the_dist_artifact(tmp_path):
    upload = f"      - uses: actions/upload-artifact@{SHA}\n        with:\n          path: dist\n"
    text = _build_with(
        _release_workflow(),
        f"      - run: {VERIFY_DIGESTS}\n      - run: uv sync --locked --only-group",
        upload + f"      - run: {VERIFY_DIGESTS}\n      - run: uv sync --locked --only-group",
    )
    assert any(
        "check-dist must not upload an artifact" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )
    other = _build_with(
        _release_workflow(),
        "          name: dist\n          path: dist\n      - run: "
        + VERIFY_DIGESTS
        + "\n      - run: uv sync",
        "          name: other\n          path: dist\n      - run: "
        + VERIFY_DIGESTS
        + "\n      - run: uv sync",
    )
    assert any(
        "check-dist must download the artifact dist into dist" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", other))
    )


def test_build_digests_must_follow_the_build(tmp_path):
    text = _release_workflow()
    start = text.index("      - name: Build distributions\n")
    middle = text.index("      - name: Generate SHA256SUMS\n")
    end = text.index("      - name: Store distributions\n")
    swapped = text[:start] + text[middle:end] + text[start:middle] + text[end:]
    workflow = _write(tmp_path, "release.yml", swapped)
    assert any(
        "build artifact stages must be ordered" in e for e in check_workflow_policy.check(workflow)
    )


def test_build_must_output_the_hash_of_the_sums_file(tmp_path):
    text = _build_with(
        _release_workflow(),
        "      sums_sha256: ${{ steps.sums.outputs.sums_sha256 }}\n",
        "",
    )
    workflow = _write(tmp_path, "release.yml", text)
    assert any("build must output sums_sha256" in e for e in check_workflow_policy.check(workflow))


@pytest.mark.parametrize("job", ["publish", "github-release"])
@pytest.mark.parametrize("how", ["missing", "wrong-env", "after-verify", "soft"])
def test_upload_jobs_compare_the_sums_file_with_the_build_output(tmp_path, job, how):
    text = _release_workflow()
    head, rest = text.split(f"  {job}:\n", 1)
    body, tail = (
        rest.split("  github-release:\n", 1)
        if job == "publish"
        else (rest.split("  verify-publication:\n", 1))
    )
    nxt = "  github-release:\n" if job == "publish" else "  verify-publication:\n"
    assert body.count(SUMS_COMPARE) == 1
    if how == "missing":
        body = body.replace(SUMS_COMPARE, "")
    elif how == "wrong-env":
        body = body.replace("needs.build.outputs.sums_sha256", "needs.build.outputs.other")
    elif how == "after-verify":
        verify = f"      - run: {VERIFY_DIGESTS}\n"
        body = body.replace(SUMS_COMPARE, "").replace(verify, verify + SUMS_COMPARE)
    else:
        body = body.replace(
            SUMS_COMPARE,
            SUMS_COMPARE.replace("      - env:", "      - continue-on-error: true\n        env:"),
        )
    workflow = _write(tmp_path, "release.yml", head + f"  {job}:\n" + body + nxt + tail)
    expected = (
        "must compare SHA256SUMS"
        if how in {"missing", "wrong-env", "after-verify"}
        else "default success gating"
    )
    assert any(expected in e for e in check_workflow_policy.check(workflow)), how


def test_github_release_must_need_build_for_the_output(tmp_path):
    text = _build_with(
        _release_workflow(),
        "github-release:\n    needs: [build, publish]",
        "github-release:\n    needs: publish",
    )
    assert any(
        "github-release must need build" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


@pytest.mark.parametrize(
    "line",
    [
        "uv sync --locked --all-extras --dev --group browser",
        "uv sync --locked --only-group dev --only-group browser",
    ],
)
def test_check_dist_installs_only_the_groups_it_needs(tmp_path, line):
    text = _build_with(_release_workflow(), CHECK_DIST_SYNC, line)
    assert any(
        "check-dist must install only the groups it needs" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


def test_check_dist_uv_run_must_not_sync_again(tmp_path):
    text = _build_with(
        _release_workflow(),
        "uv run --no-sync python scripts/package_smoke_check.py",
        "uv run python scripts/package_smoke_check.py",
    )
    assert any(
        "with --no-sync" in e or "smoke check with --browser" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


@pytest.mark.parametrize("job", ["gates", "check-dist", "build", "browser-perf"])
@pytest.mark.parametrize("extra", ["      id-token: write\n", "      actions: write\n"])
def test_jobs_that_run_repository_code_only_read_contents(tmp_path, job, extra):
    text = _release_workflow()
    head, rest = text.split(f"  {job}:\n", 1)
    rest = rest.replace("      contents: read\n", "      contents: read\n" + extra, 1)
    workflow = _write(tmp_path, "release.yml", head + f"  {job}:\n" + rest)
    assert any(
        f"job {job!r} must have only 'contents: read' permission" in e
        for e in check_workflow_policy.check(workflow)
    )


@pytest.mark.parametrize(
    "line",
    [
        'test -n "$EXPECTED_SUMS"',
        'diff "$RUNNER_TEMP/actual.txt" "$RUNNER_TEMP/listed.txt"',
        "find dist/packages -mindepth 1 -printf '%P\\n' | LC_ALL=C sort > "
        + '"$RUNNER_TEMP/actual.txt"',
    ],
)
@pytest.mark.parametrize("job", ["publish", "github-release"])
def test_sums_comparison_rejects_an_empty_output_and_unlisted_files(tmp_path, job, line):
    text = _release_workflow()
    head, rest = text.split(f"  {job}:\n", 1)
    assert line + "\n" in rest
    rest = rest.replace("          " + line + "\n", "", 1)
    workflow = _write(tmp_path, "release.yml", head + f"  {job}:\n" + rest)
    assert any(f"{job} must compare SHA256SUMS" in e for e in check_workflow_policy.check(workflow))


@pytest.mark.parametrize(
    "command",
    ["uv tool run twine check", "pipx run twine", "pip install build", "uv run --with x y"],
)
def test_no_release_job_downloads_a_tool_by_name(tmp_path, command):
    text = _build_with(
        _release_workflow(),
        "      - run: uv run pytest tests/test_browser_functional.py\n",
        f"      - run: {command}\n",
    )
    assert any(
        "must not download a tool by name" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


def test_only_the_build_job_uploads_an_artifact(tmp_path):
    upload = f"      - uses: actions/upload-artifact@{SHA}\n        with:\n          path: dist\n"
    text = _build_with(
        _release_workflow(),
        "      - run: uv run pytest tests/test_browser_functional.py\n",
        "      - run: uv run pytest tests/test_browser_functional.py\n" + upload,
    )
    assert any(
        "artifact upload is allowed only in build" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


@pytest.mark.parametrize("extra", ["        if: false\n", "        continue-on-error: true\n"])
def test_every_build_step_uses_default_gating(tmp_path, extra):
    text = _build_with(
        _release_workflow(),
        "      - name: Sync the build backend\n",
        "      - name: Sync the build backend\n" + extra,
    )
    assert any(
        "build job step must use default success gating" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


def test_setup_uv_version_must_be_a_string(tmp_path):
    text = _build_with(_release_workflow(), "          version: 0.13.6\n", "          version:\n")
    assert any(
        "pin the uv version" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


def test_check_dist_browser_install_keeps_no_sync(tmp_path):
    text = _build_with(
        _release_workflow(),
        f"      - run: {CHECK_DIST_SYNC}\n",
        f"      - run: {CHECK_DIST_SYNC}\n      - run: scripts/install_browsers.sh\n",
    )
    assert any(
        "install_browsers.sh with --no-sync" in e
        for e in check_workflow_policy.check(_write(tmp_path, "release.yml", text))
    )


def test_build_group_holds_only_the_build_backend():
    import tomllib

    groups = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))[
        "dependency-groups"
    ]
    assert groups["build"] == ["hatchling"]
    assert set(groups["release-check"]) == {"packaging>=24.0", "markdown-it-py>=4.0"}


def _policy_text() -> str:
    return (REPO / ".github" / "workflows" / "dependabot-policy.yml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "before,after,expected",
    [
        (
            "          ref: ${{ github.event.pull_request.base.sha }}",
            "          ref: main",
            "checkout must use ref",
        ),
        (
            "          persist-credentials: false",
            "          persist-credentials: true",
            "persist-credentials",
        ),
        ("          enable-cache: false", "          enable-cache: true", "enable-cache: false"),
        ("uv run --no-project", "uv run", "uv run --no-project"),
    ],
)
def test_policy_workflow_rules(tmp_path, before, after, expected):
    text = _policy_text()
    assert before in text
    workflow = _write(tmp_path, "dependabot-policy.yml", text.replace(before, after, 1))
    assert any(expected in error for error in check_workflow_policy.check(workflow)), expected
    assert (
        check_workflow_policy.check(REPO / ".github" / "workflows" / "dependabot-policy.yml") == []
    )


def test_missing_dependabot_config_fails(tmp_path):
    errors = check_workflow_policy._dependabot_config_errors(tmp_path)
    assert any("must have .github/dependabot.yml" in e for e in errors)


def test_dev_group_allows_no_extra_keys(tmp_path):
    text = (REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    before = "      dev-minor-and-patch:\n"
    assert before in text
    errors = _config_errors(
        tmp_path, text.replace(before, before + "        applies-to: security-updates\n", 1)
    )
    assert any("only patterns and update-types" in e for e in errors)


def test_auto_merge_allows_only_the_one_job(tmp_path):
    text = _auto_merge_text() + (
        "  other:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n"
        "    steps:\n      - run: echo hi\n"
    )
    workflow = _write(tmp_path, "dependabot-auto-merge.yml", text)
    assert any(
        "only the job 'review-and-merge'" in e for e in check_workflow_policy.check(workflow)
    )


def test_second_checkout_in_the_review_job_fails(tmp_path):
    text = _auto_merge_text()
    step = "      - uses: actions/checkout@" + SHA + "\n"
    marker = "      - uses: astral-sh/setup-uv@"
    assert marker in text
    workflow = _write(tmp_path, "dependabot-auto-merge.yml", text.replace(marker, step + marker, 1))
    assert any("one checkout and one setup-uv" in e for e in check_workflow_policy.check(workflow))


def test_ignore_entries_cannot_be_narrowed(tmp_path):
    text = (REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    before = '      - dependency-name: "cjapy"\n'
    errors = _config_errors(
        tmp_path, text.replace(before, before + "        versions: ['1.x']\n", 1)
    )
    assert any("no version limit" in e for e in errors)


def test_repository_needs_both_dependabot_workflows(tmp_path):
    errors = check_workflow_policy.check_repository(tmp_path)
    assert any("must have dependabot-policy.yml" in e for e in errors)
    assert any("must have dependabot-auto-merge.yml" in e for e in errors)


def _shipped(name: str) -> str:
    return (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("command", check_workflow_policy.STATIC_CHECKS)
@pytest.mark.parametrize("change", ["removed", "skipped"])
def test_lint_job_must_run_every_static_check(tmp_path, command, change):
    text = _shipped("lint.yml")
    assert command in text
    if change == "removed":
        text = text.replace(command, "true", 1)
    else:
        text = text.replace(command, f"{command} || true", 1)
    workflow = _write(tmp_path, "lint.yml", text)
    assert any(command in error for error in check_workflow_policy.check(workflow))


def test_pages_artifact_must_have_a_new_name_in_each_attempt(tmp_path):
    text = _shipped("pages.yml")
    assert check_workflow_policy.check(_write(tmp_path, "pages.yml", text)) == []
    for line in ("          name: github-pages-", "          artifact_name: github-pages-"):
        assert line in text
        changed = text.replace(line + "${{ github.run_attempt }}", line + "site", 1)
        workflow = _write(tmp_path, "pages.yml", changed)
        assert any("run_attempt" in error for error in check_workflow_policy.check(workflow))
