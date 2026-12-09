# Dependabot review and auto-merge

This repository follows version 1 of the Dependabot standard. A deterministic
script reviews each Dependabot pull request. It does not claim to review the
source code of a release or to give an AI review.

## What merges with no person

Only minor and patch updates of these trusted tools, when the review script
allows it and every required check passed on an up-to-date branch:

`ruff`, `pytest`, `pytest-cov`, `pytest-xdist`, `hypothesis`

Every other update waits for the owner: runtime dependencies, the groups
`release-check` and `browser`, the Workspace SDKs, GitHub Actions and every
major update. Dependabot never proposes `aanalytics2` or `cjapy`, because the
config ignores them. They are exact pins that need new tests first, so the
owner updates them by hand.

## The Dependabot config

`.github/dependabot.yml` has two ecosystems.

| Ecosystem | Day | Wait after a release | Groups | Commit prefix |
|---|---|---|---|---|
| `uv` | Monday | 4 days | `dev-minor-and-patch` (the trusted tools), then `runtime-minor-and-patch` | `build` |
| `github-actions` | Wednesday | 7 days | `actions-minor-and-patch` | `ci` |

A major update is in no group, so it gets its own pull request. Security
updates have no group, so each package gets its own pull request. The config
uses only `default-days` for the wait, and the wait does not apply to security
updates. `scripts/check_workflow_policy.py` checks these values.

## The review script

`scripts/dependabot_review.py` is a copy of the shared script of the standard.
`scripts/dependabot_review.SOURCE.json` records the commit it came from and its
SHA-256. Do not edit the copy. A test compares it with that hash. Both workflows
pass the repository values as arguments: the package name, each trusted tool and
each required check.

The script reads the lockfiles of `main` and of the pull request as data. It
installs nothing from the pull request and runs no code from it. It allows a
merge with no person only when all of these hold:

- Dependabot opened the pull request from a `dependabot/uv/` branch of this
  repository, against `main`.
- Dependabot made every commit. Each commit has the Dependabot author (checked
  by account ID), GitHub as the committer, a verified signature and one parent.
- Only `uv.lock` changes, and its format revision does not.
- Every changed package is a trusted tool and a direct dependency of the `dev`
  group. A package that a runtime dependency or an extra reaches is excluded.
- Every version moves forward within the same major version. Prereleases,
  postreleases and downgrades are excluded. No other package changes.
- Each file has the expected PyPI URL, name and SHA-256 hash, matches the
  release data on PyPI and is not yanked.
- Every new file has been on PyPI for at least 3 days.

When a rule about the kind of update does not hold, the check passes with the
result "manual merge required". The check fails when a file does not match PyPI
or is yanked, or when a lockfile or an API cannot be read. The script does not
approve the pull request.

## The workflows

`dependabot-policy.yml` runs on every pull request to `main` with a read-only
token. It runs the review script from the base commit, never from the branch.
The pull request that first adds the script passes only when a person opened it.

`dependabot-auto-merge.yml` starts on `workflow_run` when a required workflow
completes, only for branches that start with `dependabot/uv/`. It runs the
script of `main` with `--apply`, with `concurrency` on the job. The script
merges with `gh pr merge --squash --match-head-commit`, only when every required
check passed on the current head and the branch is not behind `main`. It uses no
`--auto` and no administrator rights. The owner can run it again for an older
pull request:

```bash
gh workflow run dependabot-auto-merge.yml --ref main -f pr=74
```

## Keeping pull requests up to date

`main` requires an up-to-date branch. When an update is behind, comment
`@dependabot rebase` on it. Do not use "Update branch" or `gh pr update-branch`.
Such a push adds a commit that Dependabot did not make, and the update then
needs the owner.

## Repository settings

- Dependabot alerts and security updates are on.
- The setting that lets GitHub Actions approve pull requests is off.
- Required checks of `main`: `lint`, `test (3.11)`, `test (3.12)`, `test (3.13)`,
  `test (3.14)`, `browser-perf`, `check`, `verify`, `analyze (python, none)`,
  `analyze (javascript-typescript, none)`, `dependency-review`, `actionlint`,
  `lockfile`, `dependabot-policy`. Branches must be up to date, and the rules
  apply to administrators.

The built-in `GITHUB_TOKEN` starts no workflow when it merges a pull request, so
checks run before the merge, never after.

To pause automatic merging, disable `dependabot-auto-merge.yml`. Change the list
of trusted tools only through a reviewed pull request, and keep the config and
both workflows the same.

## Security updates

The owner merges a security update, or closes it with a reason, within these
times after Dependabot opens it.

| Highest severity | Runtime dependency | Development dependency |
|---|---|---|
| Critical | 2 days | 2 days |
| High | 2 days | 7 days |
| Moderate | 7 days | 30 days |
| Low | 30 days | 30 days |

A merge changes only `uv.lock`, so for a runtime dependency the owner also
raises the lowest allowed version in `pyproject.toml` and makes a release.
