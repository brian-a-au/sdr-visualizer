# Releasing

Every release falls into exactly one of three tiers: the patch tier, the minor
tier or the full tier. The
tier sets which checks and which record the release needs. The owner releases
this project alone, so the rules below are written for one person. The release
workflow and its automated gates are the same in every tier.

## Release tiers

### Tier test

Answer these questions in order. The first answer "yes" gives the tier. If you
are not sure of an answer, take the higher tier.

1. Is it a major version, or does it change or loosen a published contract,
   budget, limit, schema or exit code? Does it change which credential the tool
   uses, or make a broader public claim? If yes, it is in the **full tier**.
   Published means stated in `README.md`, `docs/PRODUCT_CONTRACT.md`,
   `docs/PERFORMANCE.md`, `docs/WORKSPACE_USAGE.md`, `docs/LINEAGE.md`, a
   published schema, or the `--help` text.
2. Does it add a feature or a new output, or does any
   [minor trigger](#minor-triggers) apply to its changes? If yes, it is in the
   **minor tier**.
3. Otherwise it is in the **patch tier**. A patch tier release is a fix, a docs
   change or an addition that breaks nothing and that no minor trigger touches.

The tier is not set by the version number, and it does not set the version
number. A fix can be a minor tier release and still have a patch version,
e.g., 1.3.4. The record names the tier. This checklist writes "patch tier",
"minor tier" and "full tier" for the tiers, and "patch version", "minor
version" and "major version" for the parts of the version number. In the full
tier rules below, which are older than the tiers, "patch release" means a
release with a new patch version.

`docs/PRODUCT_CONTRACT.md` says that loosening a published performance budget
is a breaking change. Such a release is in the full tier. If the owner still
ships it in a lower tier, the record names the conflict and the owner's
decision, as the rule on setting rules aside below says.

### What each tier needs

| Need | Patch tier | Minor tier | Full tier |
|---|---|---|---|
| Every job and step of `release.yml` passes, including "Collect Workspace usage from the installed wheel" | yes | yes | yes |
| Required pull request checks pass on the merged `main` commit that is tagged | yes | yes | yes |
| Changelog, version files and lock agree | yes | yes | yes |
| Owner's go for the exact commit, before the tag | yes | yes | as the candidate GO and the tag authorization |
| PyPI and GitHub release digests match `SHA256SUMS` after publication | yes | yes | yes, within the full public verification |
| Link to the record of the previous release | yes | yes | yes |
| Check for each minor trigger that applies, and the list of triggers that applied | no | yes | covered by the full rules |
| Fresh generator snapshots, the private corpus run and the upstream freshness check | no | when the input trigger applies | yes |
| Sibling parity review | no | when the shared code trigger applies | yes |
| Live check by the owner | no | when the Adobe trigger applies | yes |
| Runtime dependency export and audit | no | when the dependencies trigger applies | yes |
| README sharing review | no | when the sharing trigger applies | yes |
| Package page, project URL and Pages checks after publication | no | when the public pages trigger applies | yes |
| Filled evidence matrix R1 to R37, the local verification list, the settings inspection and the artifact retention record | no | no | yes |
| Three separate decisions with their own times | no | no | yes |
| Announcement | separate decision | separate decision | separate decision |
| Record template | [patch record](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_RECORD_PATCH.md) | [minor record](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_RECORD_MINOR.md) | [release evidence template](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_EVIDENCE_TEMPLATE.md) |
| When the record is due | It may be finished after the publication checks. It must exist before any announcement and before the next release is tagged. | The go and the trigger results are posted before the tag. The publication checks are added before any announcement. | As the full tier rules say. |

The [requirement evidence matrix](#requirement-evidence-matrix) shows for each
row R1 to R37 which tier needs it and when.

### Rules for every tier

- **Automated gates.** The release workflow runs every job and step in every
  tier, in the same order. No tier skips, weakens or reorders a job or a step.
  This includes the installed artifact smoke check and the step "Collect
  Workspace usage from the installed wheel".
- **The tag publishes.** The owner's go for the exact commit comes before the
  tag. The owner pushes the tag. An agent may carry out the release steps, the
  tag push included, only when the owner asks for that version in the
  session. An unattended run, e.g., a scheduled job, never publishes.
  Pushing the signed, annotated tag `vX.Y.Z` on the merge commit of the
  release pull request starts `release.yml`, and the workflow uploads to PyPI
  with no further approval. No person approves the `pypi` environment. These
  gates in the workflow take the place of an approval, and the upload job
  needs all of them:
  - the version files agree: `pyproject.toml`, `src/sdr_visualizer/__init__.py`,
    `uv.lock`, the `tool_version` of `known-differences.json` and every
    version that each HTML file under `examples/` states. Each example must
    have one "Generated by sdr-visualizer" footer, and the check also reads
    each `visualizer_version` in its embedded payload. An example whose
    version the check cannot find fails it. This is the same check as the
    `version-sync` pull request check, and it runs on a tag push and on a dry
    run;
  - the tag equals `v` plus the package version;
  - the tag is an annotated tag whose signature GitHub verifies, it points at
    the tagged commit, and that commit is on `main`;
  - `CHANGELOG.md` has a dated section and a link for the version;
  - the lint, the tests with coverage, the browser suites and the performance
    gates pass on the tagged commit;
  - the package is built once, and the uploaded files are the built files,
    checked against `SHA256SUMS`;
  - the long description in the built wheel and source package has no
    relative link and no relative image, because PyPI shows the text with no
    repository base URL. Each target must be an `https://`, `http://` or
    `mailto:` URL, or an in-page anchor. A path, a `//host` target and any
    other scheme fail. The check reads the text as CommonMark, so code blocks
    and code spans hold no link. It reads the built files only and fetches no
    URL, so an outage of a linked site cannot stop a release. The `lint` pull
    request check builds the package and runs this same check, so a README
    that it rejects is found before any tag;
  - the installed artifact smoke check and the installed Workspace collection
    pass.

  After the upload, the job `verify-publication` checks that PyPI and the
  GitHub release hold exactly the built files, that the release holds
  `SHA256SUMS`, and that PyPI holds a provenance attestation for each file
  that names this repository, `release.yml`, the tag and the commit.
- **Controls.** Branch protection, required checks, CodeQL, Dependabot alerts,
  secret scanning, push protection, the two tag rulesets and the `pypi`
  environment, which allows only release tags, stay on for every release. The
  full tier also inspects and records them.
- **One person.** The owner is the only reviewer. Where the rules name several
  roles, one person may hold all of them. The record says this once.
- **Setting a rule aside.** If a rule of the tier is not met, the record names
  the rule and says why. No rule is set aside without a word in the record.
- **Contract conflicts.** A release that would loosen a published budget or
  contract is in the full tier, or its record names the conflict and the
  owner's decision.
- **Record.** Each release has one record, posted as a comment on its release
  pull request. The record of the previous release must exist before the next
  release is tagged, and each record links the one before it. If the previous
  record is missing, write it first and say that it was written late.
- **Times.** The record gives the UTC time of the owner's go and the time it
  was posted. A record or decision posted after the event it covers says so.
- **Publication checks.** Every record holds the digest check after
  publication.
- **Announcement.** An announcement is a separate decision in every tier. A
  green pull request, a tag or a publication is not an announcement decision.
- **Recovery.** The recovery rules in
  [Publication and recovery](#publication-and-recovery) hold in every tier.
  Never move a tag, rebuild a published version or republish a version.

## Patch tier

A patch tier release needs the items below and nothing else.

1. Merge the release pull request. Its release commit bumps the version files
   and moves the changelog entries, as `AGENTS.md` says. The required checks,
   `version-sync` and `examples` must pass on the merged `main` commit.
2. Check that the record of the previous release exists.
3. The owner gives the go for the exact merged commit and version. The go comes
   before the tag.
4. Push the signed, annotated tag. The tag starts `release.yml` and publishes
   with no further approval. All of its jobs must pass: `browser-perf`,
   `gates`, `build`, `check-dist`, `publish`, `github-release` and
   `verify-publication`. The `gates` job runs the release gates, the lint, the
   tests with coverage and the performance gate. The `build` job installs only
   the build backend and builds the files. The `check-dist` job verifies their
   digests, then runs the README link check of the built packages, the
   installed artifact smoke check and the installed Workspace collection for
   each extra. If a gate fails, nothing is uploaded to PyPI.
5. After publication, check that the PyPI digests, the GitHub release asset
   digests and the `SHA256SUMS` asset agree:

   ```bash
   curl -s https://pypi.org/pypi/sdr-visualizer/X.Y.Z/json \
     | python3 -c 'import json,sys; [print(u["digests"]["sha256"], u["filename"]) for u in json.load(sys.stdin)["urls"]]' \
     | sort
   gh release view vX.Y.Z --json assets --jq '.assets[] | "\(.digest) \(.name)"'
   gh release download vX.Y.Z --pattern SHA256SUMS --output - | sort
   ```

6. Post the record from the
   [patch record template](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_RECORD_PATCH.md)
   on the release pull request.

A patch tier release needs no fresh generator snapshots, no private corpus run, no
sibling review, no live check, no settings inspection and no separate role
sign-off. Its announcement, if any, is a separate decision.

## Minor tier

A minor tier release needs every item of the patch tier. It also needs the check of
each minor trigger that applies to its changes. Compare the changed paths
against the base release, e.g., `git diff --name-only vA.B.C HEAD`, and list
which triggers applied and which did not.

### Minor triggers

| Trigger | It applies when the release changes | Check | Matrix rows |
|---|---|---|---|
| Input | `adapters/`, `input/`, `core/models.py`, `core/structure_limits.py`, or a generator version marker | Fresh snapshots from the current released generators and the private corpus run, as in [Upstream compatibility and private corpus](#upstream-compatibility-and-private-corpus), and the upstream freshness check | R6, R17, R37 |
| Shared code | a shared runtime path or `render/color_packs.py`, as listed in [Sibling parity](#sibling-parity) | The sibling parity review and the comparator for adapters or for color packs | R18, R37 |
| Adobe | code that calls Adobe or runs a live generator: `usage/`, `input/shell_out.py`, the live modes of the CLI, or `cja-lineage --live` | A live check by the owner of each changed path, e.g., a fresh live CJA Workspace collection | R1 |
| Dependencies | the runtime dependencies or the pins of an extra in `pyproject.toml` | The runtime dependency export and audit in [Local verification](#local-verification) | R14 |
| Sharing | the README sharing guidance, or a new output that can hold customer data | The README sharing review | R16 |
| Public pages | `README.md`, the project metadata other than the version, the Pages workflow or the landing page | After publication, the package page, project URL and Pages checks in [Publication and recovery](#publication-and-recovery) | R34, R35 |

The release commit alone sets off no trigger. It changes the version in
`pyproject.toml`, `src/sdr_visualizer/__init__.py`, `uv.lock` and
`known-differences.json`, the changelog headings, and the version embedded in
the examples. A change to `uv.lock` alone does not set off the dependencies
trigger, because the lock is not shipped. A changelog entry alone sets off no
trigger.

The owner posts the minor record, from the
[minor record template](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_RECORD_MINOR.md),
on the release pull request before the tag. It holds the trigger list, the
result of each check and the owner's go. The publication checks are added to
it before any announcement.

## Full tier

A full tier release needs every rule in this section. These are the rules that
applied to every release before the tiers, and they are not changed. Use the
[release evidence template](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_EVIDENCE_TEMPLATE.md)
for the record.

This checklist separates reversible release-candidate work from irreversible
publication. A candidate is not ready for a public announcement merely because
its pull request and CI are green.

### Readiness states

- **Not ready:** any required check or external control is missing, failed, or
  unverified.
- **Release-candidate ready:** one exact commit satisfies all pre-publication
  gates below, with privacy-safe evidence recorded in its release pull request.
- **Announcement ready:** a separately authorized tag has published that exact
  candidate to PyPI, the GitHub release was created afterward from the same
  verified artifacts, and the record includes both results.

Do not create or move a release tag, publish a package, create a GitHub release,
or announce the project as part of candidate preparation. Those actions need
explicit maintainer authorization after candidate review.

### Candidate identity

Record these first and repeat them in the release pull request:

```text
Candidate version (current candidate version):
Candidate commit SHA:
Visualizer PR:
Sibling sdr-grader PR:
Sibling sdr-grader commit:
Date:
Operator:
```

If the candidate commit changes, rerun affected checks and update the record.
Do not combine results from different candidate SHAs.
The candidate must be one merged `main` SHA. Freeze `main` at that commit
through tag authorization; any intervening merge is a stop condition and the
resulting SHA must be qualified from the beginning.

Before qualification begins, assign and record these roles with UTC
timestamps:

```text
Candidate approver:
Tag operator / authorization:
Release monitor:
Corpus operator:
Corpus privacy reviewer:
Announcement approver:
```

One person may fill multiple roles. In a solo release the record says once
that the owner holds every role. The release pull request must still preserve
three separately timestamped decisions with durable release-PR permalinks:

1. candidate GO after the complete pre-publication matrix and security cutoff;
2. tag authorization after the exact candidate and absent public version are
   confirmed. Pushing the tag publishes to PyPI with no further approval, so
   this is also the publication decision. The release gates of the workflow
   check the version files, the tag, the changelog, the tests, the build, the
   README links of the built packages, the smoke checks and the digests
   before the upload; and
3. public-verification evidence plus announcement GO after publication,
   provenance, install, digest, Pages, and URL checks pass.

Candidate GO does not authorize the tag, and publication does not authorize an
announcement. The records of releases up to 1.3.4 hold a separate approval of
the `pypi` environment as their decision 3. That act no longer exists. Ignored
local plans and release-evidence files are supplemental, not authoritative;
the durable record is the release PR and its linked workflow/settings/public
evidence. The GitHub release must link that evidence index.

### Local verification

Run from a clean checkout of the candidate:

```bash
uv lock --check
uv sync --locked --all-extras --dev --group browser
uv run playwright install chromium webkit
uv run ruff check
uv run ruff format --check
uv run mypy
uv run ast-grep test --skip-snapshot-tests
uv run ast-grep scan src
uv run python scripts/check_markdown_links.py
uv run python scripts/check_workflow_policy.py
uv run python scripts/check_color_pack_parity.py \
  --visualizer-sha <candidate-commit-sha> \
  --grader-root ../sdr-grader --grader-sha <linked-grader-commit-sha>
uv run pytest tests/test_structure_limits.py tests/test_adapters_cja.py \
  tests/test_adapters_aa.py tests/test_cli.py tests/test_analysis_trend.py \
  tests/test_renderer.py -q
uv run pytest --ignore=tests/test_browser_functional.py --ignore=tests/test_lineage_browser.py \
  --ignore=tests/test_browser_sweep.py \
  --cov=sdr_visualizer --cov-branch --cov-report=term-missing \
  --cov-report=json --cov-fail-under=99

uv run python scripts/generate_large_fixture.py \
  --scale 0.083 --output tests/fixtures/cja_snapshot_small.json
uv run python scripts/generate_large_fixture.py \
  --scale 0.417 --output tests/fixtures/cja_snapshot_medium.json
uv run python scripts/generate_large_fixture.py
uv run python scripts/generate_aa_large_fixture.py
uv run python scripts/generate_large_fixture.py \
  --scale 1.67 --output tests/fixtures/cja_snapshot_xl.json
uv run pytest tests/test_browser_functional.py tests/test_lineage_browser.py tests/test_browser_sweep.py -v
uv run python scripts/perf_lineage_poc.py
uv run python scripts/perf_browser_check.py
uv run python scripts/perf_check.py
```

Regenerate examples twice and confirm both passes produce no diff:

```bash
uv run python scripts/generate_examples.py
git diff --exit-code -- examples
uv run python scripts/generate_examples.py
git diff --exit-code -- examples
```

Build from a tree without generated performance fixtures, then smoke each
artifact in its own clean environment outside the checkout:

```bash
uv build --out-dir dist/packages
uv run python scripts/package_smoke_check.py dist/packages/ --browser
uv run python scripts/workspace_collection_smoke.py dist/packages/
(cd dist/packages && sha256sum *.whl *.tar.gz)
```

The Workspace collection check installs the wheel into a fresh environment
once for each optional extra in `pyproject.toml` and once with all extras.
Installing the extras downloads their packages from PyPI. Each environment then
runs `sdr-visualizer --collect-workspace-usage` from the installed wheel for
each platform that its extras support. A stub module in that environment
answers with synthetic Adobe data and blocks every network connection in the
CLI and in both workers. Before any collection, a probe checks that the stub
blocks a connection. The probe aims only at a documentation address and a
reserved `.invalid` name, so it reaches no real host even without the stub. The
probe and the collection also run under `sandbox-exec` on macOS or
`unshare --net` on Linux, with all network access denied, when that tool works
on the machine. The check fails when a collection
makes no request, reports a failed lookup, does not match the synthetic
project, or tries to open a connection. It is not a live Adobe check. Record
its output for each install set.

The `--browser` smoke gate executes catalog, Trend, and lineage reports generated
by each independently installed distribution in both Chromium and WebKit before
temporary environments are removed. It requires both engines, checks offline
operation and navigation, and fails on browser errors or subresource requests.
Browser tooling stays in the development environment.

Automated browser accessibility and keyboard checks in both browser suites are
required release evidence. Manual assistive-technology testing, including
VoiceOver or another screen reader, is optional and does not block release.
Automated results do not certify accessibility or actual screen-reader use.

Record the wheel and source-distribution filenames and SHA-256 digests. Inspect
their metadata and confirm Jinja2 is the only base direct runtime dependency,
required public documents are in the source distribution, and ignored specs,
plans, generated fixtures, caches, and repository metadata are absent.
Verify the independent `workspace-cja` and `workspace-aa` extras retain their
characterized SDK pins and are not required by base/offline installs. The usage
schema and [Workspace guide](WORKSPACE_USAGE.md) must be in the sdist. Run the
fake-HTTP/actual-SDK collection tests independently for both platforms; these
are not fresh live Adobe qualification. Review optional-extra dependency exports
before publication. Fresh, explicitly authorized CJA Workspace collection remains
required for release qualification. Live AA Workspace access or collection is
optional and does not block release; retain the AA fake-HTTP/actual-SDK tests and
saved-evidence replay checks. This exception does not remove fresh AA catalog
qualification below or alter collection authorization and privacy requirements.
Never run live collection as an unannounced test or read a maintainer's credential
sources.
Extract the wheel and source distribution long descriptions and confirm their
repository-owned links are absolute, map to tracked content, and match the
source README. The release workflow already fails on a relative link or image
in them; this check also covers where each link points. Inspect built metadata for the expected Homepage, Documentation,
Repository, Changelog, and Issues project URLs. This built-artifact check is
required even when source-level documentation tests pass.
The focused input-boundary run above must cover decoder-limit failures,
surrogate-containing string values and mapping keys, surrogates materialized by
embedded JSON decoding, direct rendering, default output naming, diagnostics,
and corrupt trend-member skipping.

Export and audit the runtime-only dependency set:

```bash
uv export --locked --no-dev --no-emit-project --no-header \
  --format requirements-txt \
  --output-file /tmp/sdr-visualizer-runtime-requirements.txt
uvx --python 3.12 pip-audit --disable-pip --no-deps \
  -r /tmp/sdr-visualizer-runtime-requirements.txt
```

The audit must report no known vulnerabilities. Record the `pip-audit`
version, vulnerability database date if reported, exact exported dependency
set, and result. Release license signoff covers the project `LICENSE` and the
vendored D3 notices (ISC and BSD-3-Clause) in
[`THIRD_PARTY_LICENSES`](../THIRD_PARTY_LICENSES), including their presence in
shipped artifacts. No separate resolved or optional Python dependency license
review or license-owner approval is a release gate. This signoff scope does not
change third-party license obligations.

### Upstream compatibility and private corpus

Bundled fixtures prove deterministic behavior; they do not prove current
production compatibility. Before marking a candidate ready:

1. Generate one new production-representative snapshot with the current
   released `cja_auto_sdr`, using the same complete-inventory mode requested by
   `sdr-visualizer --dataview`.
2. Generate one new production-representative snapshot with the current
   released `aa_auto_sdr`.
3. The assigned corpus operator puts those samples together with the full
   historical private snapshot corpus in a developer-controlled private
   directory with restricted permissions and no external telemetry.
4. Run:

   ```bash
   uv run python scripts/corpus_check.py /private/corpus --check-budgets
   ```

5. Exercise file, directory, stdin, and live mode where applicable, plus a
   representative comparison and trend.

Do not commit snapshots, paths, instance IDs, customer names, owners, component
names, formulas, or other customer data. The corpus operator inspects logs and
temporary outputs, removes scratch material, and proves before and after the
run that no snapshot, manifest, local path, identifier, or corpus-derived file
is tracked or packaged. The privacy reviewer approves only this aggregate
public record:

```text
Candidate SHA:
CJA generator version / snapshot count / command modes / result:
AA generator version / snapshot count / command modes / result:
Historical counts by platform and generator version:
Maximum observed structure nodes and depth:
Maximum observed component count and output size:
Failures or warnings, described without identifiers:
```

Advance `TESTED_THROUGH_GENERATOR_VERSION` only to generator versions actually
exercised by this run. Then write the export contracts again with that exporter, as
`scripts/refresh_export_contract.py` describes, and read what changed in
`tests/contracts/`. If the corpus contradicts a structure or performance
limit, the candidate is not ready; fix or recalibrate the limit with tests and
rerun the complete gate.

### Sibling parity

Review changes to `core/models.py`, `adapters/`,
`input/{loader,detect,shell_out}.py`, and `render/color_packs.py` against
`sdr-grader`.

- Mirror shared defensive behavior in a linked sibling pull request.
- Document and test intentional project-specific differences.
- Record the sibling commit, pull-request URL, test result, and merge status.
- Require the sibling change to be green and merged in the same release cycle.
- Confirm the sibling patch changes no grader version metadata, CodeQL
  language set, package publication, GitHub release, or announcement surface.

Missing access or an unreviewed sibling change blocks release; it does not turn
parity into an optional follow-up.

A candidate whose changes to shared runtime paths are limited to
`TESTED_THROUGH_GENERATOR_VERSION` values in the catalog adapters still requires
full sibling review. Record the visualizer base and candidate SHAs, the sibling
full SHA, complete candidate changed paths, exact adapter diff, and each project's
marker values. Prove that the shared-path delta changes only those constant
values, and compare the warning and version-parser helpers at those SHAs. Retain
the documented intentional differences. Fresh exact-version snapshots, the full
historical private corpus, supported catalog modes, and literal target/next-patch
warning tests must pass for the visualizer candidate.

Marker values are project-specific qualification evidence. Do not copy them to
the sibling without that project's own qualification. When the review establishes
that no shared implementation change needs mirroring, record **full review — no
sibling code change required**; a new sibling PR and merge are not required for
this limited case. This is not diff-backed N/A. Any other shared-runtime change
follows the linked green, merged sibling requirement above. Color-pack comparator
requirements remain unchanged.

For `adapters/` and `core/models.py`, run the adapter comparator on the candidate
and the linked grader commit, with the private corpus:

```bash
uv run python scripts/check_adapter_parity.py \
  --visualizer-sha <candidate-commit-sha> \
  --grader-root ../sdr-grader --grader-sha <linked-grader-commit-sha> \
  --private tests/fixtures/private
```

It reads both adapters at the full commit SHAs, never the working trees. A new
difference, a crash of an adapter or different copies of the
[shared parity cases](ADAPTER_GUIDE.md#shared-parity-cases) block the release. Record
the exit code and the totals. For real snapshots it prints totals only, so its
output is safe to post.

For `render/color_packs.py`, both repositories must export the same shared
contract snapshot: `catalog` (`default`, `ADBE`, `OMTR`, `BLUE` in
that order), ordered `source_swatches` for all four entries, and ordered
`required_roles`, `text_contrast_pairs`, and `non_text_contrast_pairs`. Derived
role values are intentionally excluded. Record the linked sibling PR and
commit, then run:

```bash
uv run python scripts/check_color_pack_parity.py \
  --visualizer-sha <candidate-commit-sha> \
  --grader-root ../sdr-grader --grader-sha <linked-grader-commit-sha>
```

The command reads only `git show` blobs at the supplied full commit SHAs; it
does not import either package or inspect working-tree files. Any field drift,
missing/non-Git sibling checkout, bad or missing commit, missing export, or
malformed contract is release-blocking. The linked sibling change and a
passing comparator must be from the same release cycle.

When the candidate changes none of the listed shared runtime paths, sibling
parity may be recorded as a **diff-backed N/A**. The record must include the
base and candidate SHAs, the complete changed-path output, and a reviewer
confirmation that no shared runtime surface changed. A documentation-only
label or commit message is not sufficient evidence. Any shared-path change
requires full sibling review; marker-only review may use the limited disposition
above.

### GitHub and community controls

Inspect repository settings immediately before the go/no-go decision and record
the result:

- `main` requires pull requests and the expected test/lint checks, including
  `test (3.11)`, `test (3.12)`, `test (3.13)`, `test (3.14)`, and
  `browser-perf`;
- the candidate has successful `analyze (python, none)` and
  `analyze (javascript-typescript, none)` CodeQL checks, and `main` requires
  both emitted contexts before tag authorization;
- force pushes and branch deletion are blocked;
- administrator and bypass behavior is explicitly chosen;
- Dependabot alerts and security updates are enabled;
- secret scanning and push protection are enabled where supported;
- code scanning is enabled where supported, or its compensating control and
  owner are recorded, and no applicable open Python or JavaScript/TypeScript
  alert remains;
- the PyPI environment has the intended trusted-publisher protection, allows
  only release tags and has no required reviewer;
- the ruleset "Protect release tags" blocks deleting, force pushing and
  updating a `v*` tag, and it has no bypass;
- the ruleset "Restrict release tag creation to owner" lets only the owner's
  account create a `v*` tag;
- Pages uses the intended workflow/source and the repository homepage points to
  the live project site;
- the community profile recognizes the license, Code of Conduct, contribution
  guide, security policy, issue templates, and pull-request template; and
- the tracked security and community documents resolve from their advertised
  public links and do not direct vulnerabilities into public issues.

Inspect the emitted hosted check names and branch-protection/ruleset required
contexts; editing the workflow does not update repository settings. Retain the
established required contexts and add `test (3.13)` and `test (3.14)` through the authorized
hosted-control workflow. Record the settings inspection and exact-SHA run links.
Each Python matrix lane must pass its runtime-version assertion, non-browser
coverage gate, and Python performance gate. The test and release browser jobs,
and the release build/test job, must assert Python 3.12 before accepting their
evidence; browser jobs must pass Chromium and WebKit checks. `UV_PYTHON` binds
both dependency synchronization and execution in each of these jobs. Missing,
skipped, or mismatched-interpreter lanes do not qualify as compatibility
evidence. Expanding Python CI does not advance generator tested-through markers
or replace fresh-generator and private-corpus qualification.

Unsupported account or plan features must be named with a compensating control
and owner. An unexplained disabled control is a blocker.

Record a UTC hosted-security cutoff with candidate GO. At that cutoff all
required controls and the zero-applicable-alert condition must pass. After
candidate GO, only the four reopen classes below can reverse GO unless evidence
for the exact candidate SHA is shown to be invalid; a newly surfaced
non-critical item is backlog.

### Requirement evidence matrix

The column "Needed in" maps each row to the tiers. "Every tier (workflow)" means
that tests or gates in the required pull request checks and in `release.yml`
cover the row. The green runs meet the row in the patch and minor tiers, with no
separate evidence line. A row marked "minor when" is needed in a minor tier release
only when that [minor trigger](#minor-triggers) applies. The full tier needs
every row with durable evidence, as below.

Start from the tracked [release evidence template](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASE_EVIDENCE_TEMPLATE.md),
copy it into the release pull request, and replace every `pending` with durable
evidence tied to the candidate SHA. The template is a copy source; this
checklist remains authoritative.

| Requirement | Required evidence | Needed in | Result |
|---|---|---|---|
| R1 complete live CJA inventory | exact argv test + fresh live CJA run | every tier (workflow) for the argv test; minor when the Adobe trigger applies, and full, for the live run | pending |
| R2 nullable compare timestamps | schema/CLI tests | every tier (workflow) | pending |
| R3 derived reference integrity | adapter/graph/payload tests | every tier (workflow) | pending |
| R4 selection-first trend cap | mixed-platform and corrupt-series tests | every tier (workflow) | pending |
| R5 UTC cutoff behavior | multi-time-zone tests | every tier (workflow) | pending |
| R6 hostile structure budgets | boundary/CLI/corpus tests | every tier (workflow) for the tests; minor when the input trigger applies, and full, for the corpus | pending |
| R7 safe identifiers/diagnostics | filename and terminal-control tests | every tier (workflow) | pending |
| R8 graph threshold validation | CLI tests | every tier (workflow) | pending |
| R9 bounded Changes/Trend DOM | functional + high-churn browser gate | every tier (workflow) | pending |
| R10 user-visible timing | cold/warm layout-inclusive browser gate | every tier (workflow) | pending |
| R11 immutable action pins | workflow-policy check | every tier (workflow) | pending |
| R12 PyPI-before-GitHub ordering | workflow-policy check + authorized tag run | every tier: the policy test runs in the workflow, and the record names the tag run | pending |
| R13 installed artifacts | wheel/sdist smoke + installed Workspace collection for each extra and all extras + digests | every tier: the workflow runs the smoke checks, and the record holds the digest check | pending |
| R14 minimal runtime dependencies | metadata/export/audit and project/D3 notice evidence | every tier (workflow) for the base dependency check; minor when the dependencies trigger applies, and full, for the export and audit | pending |
| R15 shipped, consistent docs | Markdown links + source-distribution check | every tier (workflow) | pending |
| R16 safe sharing guidance | README review | minor when the sharing trigger applies; full | pending |
| R17 current compatibility | privacy-safe fresh/corpus record | minor when the input trigger applies; full | pending |
| R18 sibling parity | full sibling review; linked green merged sibling PR/commit unless the marker-only disposition applies; shared-contract comparator when color packs change | minor when the shared code trigger applies; full | pending |
| R19 protected/monitored `main` | settings/API inspection | full; the controls stay on in every tier | pending |
| R20 complete community surface | community profile + advertised public-link resolution | full | pending |
| R21 one traced candidate | this matrix + final go/no-go | every tier: the record names one commit, its tag and its run; full for this matrix | pending |
| R22 decoder resource containment | focused adapter/CLI regressions | every tier (workflow) | pending |
| R23 Unicode-scalar input boundary | structure/adapter/render/trend regressions | every tier (workflow) | pending |
| R24 all shipped languages scanned | two successful CodeQL contexts + required-check inspection | every tier (workflow) for both CodeQL contexts; full for the required-check inspection | pending |
| R25 complete browser tier matrix | required 100/500/1,000/10,000 tier gate + missing-fixture tests | every tier (workflow) | pending |
| R26 output/input collision safety | lexical/symlink/hard-link/directory-candidate regressions | every tier (workflow) | pending |
| R27 unambiguous platform detection | hybrid direct/override/compare/trend tests | every tier (workflow) | pending |
| R28 bounded live generators | exact 600-second CJA/AA timeout and cleanup tests | every tier (workflow) | pending |
| R29 documented `derived_kind` | guide/schema/payload agreement tests | every tier (workflow) | pending |
| R30 all-input compatibility warnings | comparison/trend ordering, dedup, and exclusion tests | every tier (workflow) | pending |
| R31 decoded list structure budgets | exact decoded tag/reference depth and node boundary tests | every tier (workflow) | pending |
| R32 non-drifting test status | live workflow badge and fixed-count absence test | every tier (workflow) | pending |
| R33 one frozen announcement candidate | exact-SHA matrix, three decisions, public verification, and reopen rule | full; the announcement is a separate decision in every tier | pending |
| R34 portable built/public package metadata | wheel and source distribution long descriptions, Warehouse-rendered long description, and project URLs | minor when the public pages trigger applies; full | pending |
| R35 Pages content and provenance | required landing links, examples track current `main` disclosure, Pages deployment SHA, and the version of every example | minor when the public pages trigger applies; full | pending |
| R36 synchronized current release identity | project/module/lock/changelog/example version checks derived from the current candidate version | every tier (workflow) | pending |
| R37 reusable patch-release policy | generic release-language regression, upstream-freshness check, and diff-backed sibling-parity applicability | every tier (workflow) for the language test; minor when the input trigger applies, for the freshness part, and when the shared code trigger applies, for the sibling part; full | pending |

#### Documentation-patch evidence map

The current documentation patch uses P1-P15 to map its implementation contract
onto the durable release rows above. This table records scope; it does not
renumber or replace R1-R37.

| Patch requirement | Durable release evidence |
|---|---|
| P1 README link portability | R15 and R34 |
| P2 saved versus live generator onboarding | R1, R17, and R28 |
| P3 navigation model accuracy | R15 plus functional browser evidence |
| P4 performance-tier and browser scope | R10 and R25 |
| P5 end-user troubleshooting and safe sharing | R16 and R28 |
| P6 Catalog versus Changes display bounds | R9 and R15 |
| P7 platform-extension seams and payload boundary | R15 and payload-schema evidence |
| P8 illustrative embedded examples and stable kinds | R15 and R29 |
| P9 changelog and contributor convention | R15 and R36 |
| P10 package and Pages discovery | R34 and R35 |
| P11 conduct-reporting route | Excluded from this patch by maintainer scope; no route is changed or claimed as new evidence. |
| P12 drift-prevention checks | R15 and R34-R37 |
| P13 one synchronized candidate | R13 and R36 |
| P14 generic reusable release rubric | R21 and R34-R37 |
| P15 pending announcement until public verification | R33 and R37 |

Also account explicitly for the original 14 validated findings:

| Finding | Requirement | Result |
|---|---|---|
| Privileged workflows used mutable action tags | R11 | pending |
| GitHub release preceded PyPI success | R12 | pending |
| Timestamp-less compare violated payload schema | R2 | pending |
| Derived-field references missed graph edges | R3 | pending |
| Live CJA omitted optional inventories | R1 | pending |
| Changes and Trend eagerly rendered unbounded rows | R9 | pending |
| Filter timing ended before layout work | R10 | pending |
| Public docs linked to an ignored private spec | R15 | pending |
| PyYAML/Pydantic were unjustified runtime dependencies | R14 | pending |
| Hostile instance IDs reached filenames/terminal output | R7 | pending |
| Negative `--max-graph-nodes` succeeded | R8 | pending |
| Filesystem time used host-local cutoff semantics | R5 | pending |
| Trend capped before platform selection | R4 | pending |
| Deep accepted structures escaped invalid-input handling | R6 | pending |
| Embedded JSON decoder limits escaped invalid-input handling | R22 | pending |
| Surrogate code points crashed output and serialization paths | R23 | pending |
| CodeQL omitted shipped browser JavaScript | R24 | pending |

### Publication and recovery

Before tagging, prove the candidate version is absent from remote tags, GitHub
releases, and PyPI. Record the exact candidate SHA and confirm the annotated
tag will dereference to that SHA. Any conflicting public state is a stop
condition.

Immediately before tag authorization, run an **upstream-freshness** check for
the current released CJA and AA generators. Reconfirm installation guidance,
authentication/configuration prerequisites, interpreter constraints, reported
versions, and one live generation path against the frozen candidate. Any drift
from candidate evidence stops publication and requires complete
requalification; it is not patched into the release after tagging.

Before tagging, a maintainer may dispatch `release.yml` manually on the
candidate commit (`gh workflow run release.yml --ref <branch>`) as a dry run.
It runs the browser and performance gates, the version files gate, the
changelog gate, the build, the README link gate and the installed-artifact
smoke run, and it skips the tag gates, PyPI publication,
the GitHub release, and the publication check. A dry run's `dist` artifact is not the authoritative release artifact;
only the tag-triggered run produces that.

After the candidate is approved, a separate explicit tag authorization starts
the release workflow, and the workflow publishes with no further approval.
Record the workflow run ID and attempt, event, tag, `headSha`, job
conclusions, retained artifact ID, artifact expiry, distribution filenames,
and authoritative `SHA256SUMS`. Verify that:

1. browser/performance gates pass;
2. the release gates pass: version files, tag version, signed tag on `main`,
   and changelog;
3. one build job creates the wheel and source distribution with no
   development package installed, and a later job checks their digests, checks
   the README links in their long descriptions, and smoke-tests them;
4. the digest manifest covers exactly those distributions;
5. PyPI trusted publishing succeeds;
6. only then does the GitHub release job verify the same digests and attach the
   same artifacts plus the manifest; and
7. the `verify-publication` job passes.

Add the tag, workflow-run URL, PyPI project/version URL, GitHub release URL,
artifact digests, and installation smoke result to the evidence record.
Verify PyPI provenance identifies this repository, `release.yml`, the
authorized tag ref, and the exact candidate SHA. Fresh `--no-cache-dir`
installs on Python 3.11 and 3.12 must render outside the checkout. Download the
PyPI and GitHub distributions again, compare them with the retained manifest,
and confirm the GitHub `SHA256SUMS` asset matches that manifest byte-for-byte.
Inspect the Warehouse-rendered long description and every published project
URL, not only the source README and local metadata. Record the Pages deployment
SHA, verify the landing's current-`main` disclosure and destinations, and
confirm every deployed example shows the expected visualizer version. If Pages
deploys again before announcement GO, repeat those checks against the newer
deployment SHA.

The authoritative workflow artifact must remain available throughout a
90-day recovery window. Before tagging, inspect the repository retention setting
and workflow retention request; if either cannot support that window, stop and
repair the recovery path before tagging. The artifact does not exist at this
stage, so its actual expiry cannot yet be verified.

The build job asks for 90 days of artifact retention. No approval waits between
the build and the upload, so the actual expiry is checked after the run. Record
the workflow creation time, artifact creation time, policy-window start and its
basis, actual artifact expiry, and recovery deadline. Verify that the actual
expiry covers the full recorded 90-day window; if it falls short, repair the
recovery path before the next release. Retain the same artifact and manifest
under the recovery rules below.

In the [1.2.3 publication record](https://github.com/brian-a-au/sdr-visualizer/pull/89),
the inspected artifact expired 90 days after workflow creation, rather than
90 days after artifact creation. That is an observation about that release,
not a guarantee about GitHub retention behavior or a universal policy-window
anchor. Record and inspect these timestamps for every release.

If only `verify-publication` fails, the release is published. The job already
waits a bounded time for the PyPI index, the PyPI provenance and the GitHub
release assets, and a real mismatch fails it at once. Read its log first, then
inventory the public files against the retained manifest. A mismatch is a
public digest defect, handled as in the table below. If the log shows only that
PyPI, the provenance or the GitHub API was not ready in time, rerun only that
job. This recovery has not yet been used in a real release.

Every retry records its run ID, attempt, artifact ID, and manifest. Evidence
from different artifact sets may never be combined.

| Public state | Permitted recovery | Stop condition |
|---|---|---|
| Tag exists; no authoritative workflow artifact | A transient retry may create the first authoritative set only when tag/SHA are unchanged and no code or artifact defect exists. | Moved/reused tag, changed SHA, or a defect requiring rebuilt content. |
| Authoritative artifact exists; PyPI has zero files | Retry only downstream publication from that retained artifact and manifest. | Rebuild, changed artifact identity, or mixed evidence. |
| PyPI has a partial file set | Stop routine release and inventory public filenames and digests. Only separately authorized incident recovery may upload a missing byte-identical retained file. | Any existing or missing-file mismatch requires forward recovery. |
| PyPI is complete; GitHub release or assets are absent/partial | Inventory existing assets, then retry only from the retained artifact and manifest. | Existing assets are neither absent nor byte-identical, or retained artifacts are missing/expired. |
| Public digest, provenance, install, or content defect | Block announcement, preserve evidence, and obtain separate incident authorization before any yank or deletion. Correct only in a forward patch. | Any attempt to overwrite assets, move the tag, or silently replace the published version. |
| Only URL propagation is incomplete | The release monitor retries until the recorded deadline without changing artifacts. | The deadline passes: announcement is NO-GO/rescheduled, not rebuilt or republished. |

The public announcement is a final, separate go/no-go. It remains blocked until
every applicable matrix row is passing, both publication links and the live
Pages/homepage URLs resolve, public provenance and digests pass, and the
announcement approver records a UTC-timestamped go decision.

### Post-matrix stop and reopen rule

After every applicable matrix row passes for the frozen candidate, do not start
another unconstrained repository-readiness audit for this announcement. New
information reopens GO only when it identifies:

1. a critical security vulnerability;
2. data loss on a normal supported path;
3. broken installation or publication; or
4. a regression introduced by the current patch release.

This rule does not waive a matrix row or invalid exact-SHA evidence. All other
new findings and improvements enter the post-announcement backlog without
moving the launch bar.
