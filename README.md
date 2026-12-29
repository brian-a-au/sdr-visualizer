# sdr-visualizer

[![PyPI](https://img.shields.io/pypi/v/sdr-visualizer)](https://pypi.org/project/sdr-visualizer/)
[![Tests](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/test.yml/badge.svg)](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/test.yml)
[![Lint](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/lint.yml/badge.svg)](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/lint.yml)
[![Version Sync](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/version-sync.yml/badge.svg)](https://github.com/brian-a-au/sdr-visualizer/actions/workflows/version-sync.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Coverage](https://img.shields.io/badge/coverage-99%25-brightgreen.svg)](https://github.com/brian-a-au/sdr-visualizer/tree/main/tests)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/brian-a-au/sdr-visualizer/blob/main/LICENSE)

Static-output visual catalog generator for Adobe Customer Journey Analytics (CJA) and Adobe Analytics (AA) implementations. Consumes JSON snapshots from [`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr) and [`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr) and produces a single self-contained HTML file with:

- A searchable, filterable component catalog (the primary view)
- An interactive force-directed reference graph
- Per-segment anatomy diagrams that make deeply-nested segments legible
- Per-calculated-metric formula trees with click-through to referenced metrics
- Snapshot-to-snapshot Changes and multi-snapshot Trend views

[![Slideshow of the searchable catalog, reference graph, segment and formula anatomy, snapshot changes, trends, and offline HTML reports for AA and CJA](https://raw.githubusercontent.com/brian-a-au/sdr-visualizer/main/docs/screenshot-catalog.gif)](https://raw.githubusercontent.com/brian-a-au/sdr-visualizer/main/docs/screenshot-catalog.png)

28.5-second loop · Actual report excerpts from synthetic AA and CJA snapshots.
Click the animation for a still image.

**Live examples:** [CJA report](https://brian-a-au.github.io/sdr-visualizer/cja-typical.html) · [AA report](https://brian-a-au.github.io/sdr-visualizer/aa-typical.html) · [Changes](https://brian-a-au.github.io/sdr-visualizer/cja-changes.html) · [Trend](https://brian-a-au.github.io/sdr-visualizer/cja-trend.html) · [CJA lineage](https://brian-a-au.github.io/sdr-visualizer/cja-lineage.html)

The output is one HTML file. There is no server, no consumer-side build step,
and no CDN dependency. Its JSON, CSS, JavaScript, and D3 runtime are all
embedded, so it opens in a modern browser with no internet connection and makes
no network requests.

Offline does not mean cleared for distribution. A report can contain
implementation and component names, descriptions, segment and
calculated-metric logic, owners, identifiers, timestamps, and source paths.
Treat it as derived from the source snapshot. Move, email, post, or attach it
only in authorized locations and in accordance with your organization's
confidentiality and data-handling policy.

sdr-visualizer is an independent open source project. It is not affiliated
with, endorsed by, or supported by Adobe. See [Trademarks](#trademarks).

## Scope and limits

A report shows what a snapshot configures. It
does not grade the implementation or confirm that it works. Check the details
against the source implementation before you act on them.

- The report embeds the supported components, not every platform field. Keep the
  original generator snapshot for anything the report does not embed.
- Workspace project references are unverified. An empty result does not mean a
  component is unused.
- The tool is verified on Ubuntu with Python 3.11 through 3.14. It installs on
  Python 3.11 or newer.

## Install

Install from PyPI with uv:

```bash
uv tool install sdr-visualizer
```

Or with pip:

```bash
pip install sdr-visualizer
```

For development, run from a clone:

```bash
git clone https://github.com/brian-a-au/sdr-visualizer
cd sdr-visualizer
uv sync
uv run sdr-visualizer --help
```

## Quickstart with a saved snapshot

Saved snapshots are the simplest and most reproducible input. You do not need
either upstream generator installed to visualize a JSON file you already have.

```bash
# From a snapshot file
sdr-visualizer path/to/snapshot.json

# From a directory of snapshots (uses the most recent)
sdr-visualizer path/to/snapshots/

# Compare against an earlier snapshot: adds a Changes view to the report
sdr-visualizer snapshot_new.json --compare-to snapshot_old.json

# Chart evolution across a directory of snapshots: adds a Trend view
sdr-visualizer ./snapshots/ --trend
```

The output lands at `./visualize-{instance_id}-{timestamp}.html` by default. Open it in a browser. That is the whole experience.

Standard input is also supported when another process already emits a complete
compatible snapshot:

```bash
some-snapshot-command | sdr-visualizer -
```

## Live modes

Both live modes call a separate generator that you install and authenticate
yourself. Follow that project's current setup, then confirm the executable is on
your `PATH`. Either generator may require a newer Python version than
sdr-visualizer's Python 3.11 minimum. The upstream repository is authoritative
for credentials, permissions, and generator compatibility.

Live CJA mode uses the
[`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr) executable:

```bash
sdr-visualizer --dataview dv_prod_web
```

sdr-visualizer runs the generator with JSON output, a temporary output
directory, and `--include-all-inventory`, then selects the generated snapshot.
It removes the temporary source data after the report is built. This is not a
stdin pipeline. CJA's complete inventory comes from a directory of files.

Live AA mode uses the
[`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr) executable:

```bash
sdr-visualizer --rsid prod_us
```

Add `--profile NAME` to either live command to run the generator with a named
credential profile, e.g., `sdr-visualizer --dataview dv_prod_web --profile
client-a`. The generator reads the profile from `~/.cja/orgs` or `~/.aa/orgs`.

sdr-visualizer runs the generator in the folder where you run the command.
Both generators can read a `.env` file from that folder, and such a file can
change the credential that they use. `cja_auto_sdr` 3.14 also looks in the
parent folders. See the generator's own documentation for its lookup order.

sdr-visualizer hides the generator's error output, because it can quote
implementation names and owners. It shows only the generator's credential
notice lines and error lines, on its own stderr. These lines have one of three
forms: `Notice [code]: message`, `notice: message` and `Error [code]: message`.
They hold no implementation names or owners and no part of the secret. Each
line is shown once, with its terminal control characters removed, and at most
20 lines of up to 2,000 characters are shown. An `Error [code]` line tells you
why the generator could not find a complete credential. Every other line stays
hidden, so when a run fails, run the generator directly to see its full output.
If `LOG_FORMAT=json` is set in your environment, `cja_auto_sdr` writes a JSON
log record in place of a notice line or an error line, and sdr-visualizer does
not show it. sdr-visualizer does not change the environment of the generator.

AA live mode reads the generator's JSON snapshot from stdout and embeds the
supported normalized component catalog in the report. Keep the original
generator snapshot when you need platform-specific details that the visualizer
does not embed.

## Optional Workspace project usage

Add project-usage evidence while generating the HTML. Install the independent
extra for your platform with uv, then opt in to collection using an existing
credential source. The CJA and AA extras are independent; use the one that
matches your snapshot:

```bash
uv tool install 'sdr-visualizer[workspace-cja]'
sdr-visualizer snapshots/cja.json --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' \
  --workspace-usage-config ../credentials/adobe.json --output cja.html
```

```bash
uv tool install 'sdr-visualizer[workspace-aa]'
sdr-visualizer snapshots/aa.json --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' --workspace-usage-company example-company \
  --workspace-usage-config ../credentials/adobe.json --output aa.html
```

You can replace `--workspace-usage-config PATH` with `--profile NAME` to use a
profile from `~/.cja/orgs` or `~/.aa/orgs`. The run prints the credential source
and the masked client ID on stderr. See
[Configure credentials and scope](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/WORKSPACE_USAGE.md#configure-credentials-and-scope).

Each command automatically writes HTML and `<html-stem>.workspace-usage.json`.
Existing snapshots and live exporter modes work without exporter changes.
The catalog shows possible project references separately from component
dependencies, with check time and coverage limits. SDK matches remain
unverified candidates. Empty results never mean a component is unused or safe
to delete.
Opening the HTML and replaying the saved usage file need no credentials or
network access. See the
[Workspace usage guide](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/WORKSPACE_USAGE.md)
for collection scopes, offline replay, identity binding, limits, and privacy.

## Useful flags

| Flag | What it does |
|---|---|
| `--output PATH`           | Write HTML somewhere specific. |
| `--json PATH`             | Also emit the embedded payload as a separate JSON file (useful for downstream tooling). |
| `--collect-workspace-usage` | Collect optional Workspace project-usage evidence; see the [Workspace usage guide](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/WORKSPACE_USAGE.md). |
| `--workspace-usage PATH`  | Replay saved Workspace usage evidence with the original snapshot. |
| `--profile NAME`          | Use a named credential profile for the live generator and for Workspace usage collection. |
| `--title TEXT`            | Override the document title. |
| `--color-pack CODE`       | Select `default`, `ADBE`, `OMTR`, or `BLUE` for HTML presentation (case-sensitive). |
| `--exclude-orphans`       | Open the catalog with the References filter on **Has incoming references**, which hides components that nothing depends on. |
| `--max-graph-nodes N`     | Override the 1,000-node graph-rendering threshold. |
| `--platform cja\|aa`      | Override platform auto-detection. |
| `--at TIMESTAMP`          | When path is a directory, pick the snapshot closest to (and not after) this timestamp. |
| `--quiet`                 | Suppress informational stderr output. |

## Color packs

Every report uses one built-in color pack. The exact catalog, in CLI order, is
`default`, `ADBE`, `OMTR`, and `BLUE`; identifiers are case-sensitive. Select a
pack on the command line:

```bash
sdr-visualizer snapshot.json --color-pack ADBE
```

Or pass the same identifier through the Python rendering API:

```python
from sdr_visualizer.core.visualizer import visualize

html = visualize(snapshot, source="snapshot.json", color_pack="BLUE")
```

Color-pack selection changes HTML presentation only. It does not add to or
alter the embedded JSON or a `--json` sidecar. The pack CSS, report data, and
runtime remain embedded in the single offline HTML file.

The named packs are alternative palettes. They are not official brand assets or
claims of affiliation or endorsement, and they contain no company or product
logos. Each pack is checked against the project's declared WCAG text
and essential-graphics contrast pairs. Text labels and other non-color cues
continue to communicate state, and reviewed print colors keep reports legible
when printed.

## What's in the output

Every report has two base top-level views:

1. **Catalog** — a searchable, filterable, sortable table of every component. Click a row to slide out a detail panel with description, properties, references, and anatomy.
2. **Reference graph** — a force-directed view of the components and the edges between them. It opens with **Connected only**; choose **All nodes** to add the components without a connection. Small implementations (under 20 components) use a static radial layout instead. Hover dims unrelated nodes; click opens the same detail panel; drag pins; pan/zoom.

Segment anatomy and calculated-metric anatomy are contextual detail content,
not separate navigation destinations. They open from the Catalog detail panel.
Segment anatomy renders nested containers and references. Calculated-metric
anatomy renders operations, operands, and metric references.

You can restore an exact view from its address. The catalog's filters, sort,
view, and open detail panel are encoded in the URL hash, so within an
authorized report location you can copy the address bar to reload the same
filtered view.

At most one conditional top-level view is added. With `--compare-to`, a
**Changes** view appears, listing components
added, removed, and modified relative to a baseline snapshot, with
field-level before/after detail.

With `--trend` on a snapshot directory, a **Trend** view appears: sparkline
charts of descriptive aggregates (component counts, orphans, undocumented
components, reference edges) across the directory's snapshots, plus a
per-interval change log. The window is capped at the 60 most recent
snapshots.

A trend directory must hold snapshots of a single implementation. If it mixes
CJA and AA snapshots, pass `--platform cja|aa` to select one, or point at a
single-platform directory. Without that, the run stops rather than guess. If it
mixes data views or report suites, the run also stops. `--compare-to` behaves
the same way and refuses both a platform mismatch and an instance mismatch, so
neither view ever diffs unrelated inventories. To compare or chart across
different data views or report suites on purpose, for example staging versus
prod drift, pass `--allow-instance-mismatch`. The run then proceeds with a
warning. Platform mismatches are always rejected. The report shown alongside
the trend is the newest usable snapshot in the directory.

## Performance budget

The output is CI-gated against the budgets in
[`docs/PERFORMANCE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/PERFORMANCE.md).
Build time and HTML size are enforced at every published tier
(100 / 500 / 1,000 / 10,000 components). Browser-measured budgets for initial render and filter/search are
enforced at all four tiers, from 100 components (< 200ms, < 50ms) and 500
components (< 500ms, < 100ms) up to 1,000 (< 1s, < 150ms) and 10,000
(< 2s, < 300ms), plus a 700ms cap on the graph view's main-thread block.
These guarantees cover up to 8,000 reference edges. Denser valid reports use an
explicit graph opt-in and sit outside the published size and latency limits.
Functional browser tests cover Chromium and WebKit. A separate Chromium-only
performance gate measures all four component tiers; this is not a timing
guarantee for every branded browser.

## Troubleshooting

| Symptom | What to do |
|---|---|
| `cja_auto_sdr` or `aa_auto_sdr` is not found | Install the matching upstream generator and make sure its executable is on `PATH`, or use a saved snapshot instead. |
| The generator reports an authentication or access failure | Follow its upstream configuration instructions and verify the account can read the requested data view or report suite. sdr-visualizer does not manage generator credentials. |
| Live generation reaches the 600-second timeout | Run the generator directly to diagnose service or inventory latency, save a completed snapshot, then pass that file to sdr-visualizer. |
| A file is reported as an unknown or ambiguous platform | Pass a known CJA or AA snapshot, or use `--platform cja` / `--platform aa` when the file is valid but detection is ambiguous. |
| A trend run rejects a mixed directory | Separate CJA from AA and different implementation IDs. `--platform` can select one platform; `--allow-instance-mismatch` is only for an intentional cross-instance comparison. |
| A large report withholds the graph | Use the report's explicit graph opt-in after considering the browser cost, or set an intentional `--max-graph-nodes` threshold when generating it. |
| The HTML does not open automatically | sdr-visualizer writes the file but does not launch a browser. Open the reported output path in a current browser. |

Exit `0` means the report was generated. Exit `1` means a runtime failure such
as an output-write error. Exit `3` means the input or invocation was invalid,
including generator failures and timeouts. Exit `2` is not used.

Before sharing a snapshot, JSON sidecar, report, terminal output, or bug
reproduction, redact customer names, component content, IDs, owners, source
paths, credentials, and other organization-sensitive data. Prefer a minimal
synthetic reproduction in a public issue.

## Stability

From 1.0.0, [semantic versioning](https://semver.org) covers the surface below. Anything not listed is internal and may change in any release.

**Catalog CLI (`sdr-visualizer`).** The argument set: the positional `path` (snapshot file, snapshot directory, or `-` for stdin), `--dataview`, `--rsid`, `--platform`, `--at`, `--compare-to`, `--trend`, `--allow-instance-mismatch`, `--output`, `--title`, `--color-pack`, `--exclude-orphans`, `--max-graph-nodes`, `--json`, `--quiet`, `--version`, `--profile`, `--collect-workspace-usage`, `--workspace-usage`, `--workspace-usage-org`, `--workspace-usage-company`, `--workspace-usage-config`, `--workspace-usage-scope`, `--workspace-usage-project`, `--workspace-usage-component`, `--workspace-usage-output`. Removing or repurposing any of these is a major bump; adding flags is a minor one.

**Catalog exit codes.** `0` success, `1` runtime error, `3` invalid input. `2` is never used.

**The catalog data payload.** The JSON embedded in every catalog report and the `--json`
sidecar share one schema, published at
[`docs/payload-schema.json`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/payload-schema.json) (JSON Schema 2020-12)
and validated in CI against every payload shape produced by the bundled
fixtures. Removing or retyping a field is major; adding optional fields is
minor. The `segment_trees` / `formula_trees` node internals are documented in
the schema as loosely specified. Before each release that changes input
handling, and before each full tier release, the maintainer also checks the payload
against fresh generator output and a private set of real snapshots. Those
snapshots contain customer data and are never published. See
[`docs/RELEASING.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASING.md).

**CJA lineage.** `cja-lineage` adds a separate CJA-only command. Its documented
arguments and exit codes are described in the
[lineage guide](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/LINEAGE.md).
Its embedded payload and Python modules are internal and do not extend the
catalog schema or JSON sidecar contract.

**Performance budgets.** The tier table in [`docs/PERFORMANCE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/PERFORMANCE.md) is a guarantee, not a goal: loosening a budget is a breaking change; tightening one is minor.

Warnings (snapshot generator newer than the tested version; reports with more than 10,000 components) are informational and never make a valid snapshot fail.

## Develop

See [AGENTS.md](https://github.com/brian-a-au/sdr-visualizer/blob/main/AGENTS.md) for the canonical contributor and AI-agent guide: Python/uv setup, development commands, validation, architecture, and contribution instructions.

## CJA dataset lineage

See which Adobe Experience Platform (AEP) datasets feed your CJA Connections
and which Data Views use those Connections. The **`cja-lineage`** command is
included when you install `sdr-visualizer`.

Start with a saved dataset discovery JSON file from
`cja_auto_sdr --list-datasets --format json --output -`. This file lists datasets
and their Connections and Data Views; it is different from the component
snapshots used by the catalog command.

Generate a report from your saved file:

```bash
cja-lineage --saved discovery.json --output lineage.html
cja-lineage --help
```

Open `lineage.html` in your browser to search datasets, Connections, and Data
Views, inspect how they connect, and filter datasets by their role in a
Connection. Choose **Draw full topology** to see a diagram of all connections;
large reports show a size warning. The report works offline, and generating it
from a saved file requires no credentials.

To fetch current data from CJA, use `--live` with your `cja_auto_sdr` credentials.
See the [CJA lineage guide](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/LINEAGE.md)
for setup, supported generator versions, report navigation, and troubleshooting.

Dataset lineage supports CJA only. Use the `sdr-visualizer` command to generate
component catalogs for either CJA or Adobe Analytics (AA).

## See also

- [`sdr-grader`](https://github.com/brian-a-au/sdr-grader) — deterministic, rule-based linter for the same input format.
- [`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr) — generates CJA snapshots.
- [`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr) — generates AA snapshots.

## Documentation

- [`AGENTS.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/AGENTS.md) — canonical contributor and coding-agent working guide.

- [`docs/WORKSPACE_USAGE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/WORKSPACE_USAGE.md) — optional AA/CJA collection, generated usage files, offline replay, and evidence limits.

- [`docs/LINEAGE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/LINEAGE.md) — CJA-only lineage generation, navigation, compatibility, and limits.

- [`docs/ARCHITECTURE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/ARCHITECTURE.md) — module layout, one-way data flow, design principles.
- [`docs/ADAPTER_GUIDE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/ADAPTER_GUIDE.md) — how the CJA and AA adapters work, and how to add a new platform.
- [`docs/PERFORMANCE.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/PERFORMANCE.md) — performance budgets and how they're enforced.
- [`docs/EMBEDDED_DATA_FORMAT.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/EMBEDDED_DATA_FORMAT.md) — the JSON payload format embedded in the HTML output.
- [`docs/GUARDRAILS.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/GUARDRAILS.md) — the checks that stop past bugs from coming back, and what to do when one fails.
- [`docs/PRODUCT_CONTRACT.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/PRODUCT_CONTRACT.md) — supported inputs, stable surfaces, limits, and compatibility policy.
- [`docs/RELEASING.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/docs/RELEASING.md) — release tiers, candidate, corpus, repository-control, publication, and announcement gates.

## Community

Contributions are welcome within the project's intentionally narrow scope.
Read [`CONTRIBUTING.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/CONTRIBUTING.md) before opening a pull request. Report
security issues privately as described in [`SECURITY.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/SECURITY.md); do not
put vulnerabilities or customer snapshot data in a public issue. Participation
is governed by the [`CODE_OF_CONDUCT.md`](https://github.com/brian-a-au/sdr-visualizer/blob/main/CODE_OF_CONDUCT.md).

## License

MIT — see [`LICENSE`](https://github.com/brian-a-au/sdr-visualizer/blob/main/LICENSE). The output bundles [D3](https://d3js.org) v7,
vendored under the ISC and BSD-3-Clause licenses; see
[`THIRD_PARTY_LICENSES`](https://github.com/brian-a-au/sdr-visualizer/blob/main/THIRD_PARTY_LICENSES) for the full notice.

## Trademarks

sdr-visualizer is an independent project. It is not affiliated with, endorsed
by, sponsored by, or supported by Adobe Inc. Adobe, Adobe Analytics, and
Customer Journey Analytics are trademarks or registered trademarks of Adobe
Inc. in the United States and other countries. This project uses those names
only to say which products its input comes from. For help with an Adobe
product, contact Adobe. For help with this tool, open an issue in this
repository.
