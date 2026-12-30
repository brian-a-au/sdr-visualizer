# Product contract

This document is the tracked public contract for `sdr-visualizer`. It defines
what the project promises, what it deliberately does not promise, and which
surfaces require semantic-versioning discipline.

The catalog contract below applies to the `sdr-visualizer` command. Starting with
1.1.0, the package also installs the CJA-only `cja-lineage` command. Its separate
input, command, exit-code, platform, and compatibility boundaries are documented
in [LINEAGE.md](LINEAGE.md). It does not extend the catalog JSON schema.

## Purpose and scope

`sdr-visualizer` turns Adobe Customer Journey Analytics (CJA) and Adobe
Analytics (AA) SDR snapshots into a self-contained HTML catalog. The report
describes an implementation through a searchable catalog, reference graph,
segment and calculated-metric anatomy, snapshot comparison, and time-series
trend views.

The visualizer is descriptive, not evaluative. It does not grade an
implementation, prescribe changes, host reports, authenticate viewers, or send
snapshot data to an external service. Evaluation belongs in
[`sdr-grader`](https://github.com/brian-a-au/sdr-grader).

## Input contract

Exactly one input source is required:

- a JSON snapshot file;
- a directory of JSON snapshots;
- standard input (`-`);
- live CJA inventory through `--dataview`; or
- live AA inventory through `--rsid`.

CJA and AA auto-detection is based on independent top-level snapshot-shape
signals. A snapshot matching both platforms is invalid unless
`--platform cja|aa` explicitly selects one; the same flag can select one
platform from a mixed trend directory. Live mode fixes the platform itself and
bounds each upstream generator invocation at 600 seconds. A timeout is invalid
input and produces no report artifact.

A directory normally selects its newest timestamped snapshot. `--at` selects
the newest snapshot at or before an ISO-8601 cutoff using UTC-consistent
comparison. In a directory that mixes timestamped and untimestamped filenames,
the untimestamped files are skipped with a warning; when no filenames carry a
timestamp, filesystem modification time is used. Ordinary directory mode
loads the one selected file and reports it as invalid if it is corrupt.
`--trend` instead scans past corrupt or unusable candidates with warnings until
it fills the selected-platform window.

`--compare-to` requires the same platform and, by default, the same data view
or report suite. `--trend` likewise requires one platform and one
implementation. `--allow-instance-mismatch` opts into a cross-instance compare
or trend with a warning; a platform mismatch is always rejected.

Both need every kind of component that `cja_auto_sdr` tried to fetch.
`--compare-to` refuses an export with a failed fetch, and `--trend` skips it,
because the missing components would look added or removed.

Trend selection keeps at most the 60 newest usable snapshots after platform
selection. The report records that it was capped only when a 61st usable
selected snapshot exists.

## Output and confidentiality

Optional Workspace usage is specified in [WORKSPACE_USAGE.md](WORKSPACE_USAGE.md)
and [workspace-usage-schema.json](workspace-usage-schema.json). Collection is an
explicit Python-side API opt-in, independently supported through pinned AA and
CJA SDK extras. It creates the usage file automatically; supplied-file replay
and report viewing require no SDKs, credentials, or network access. Existing
snapshots remain valid without exporter changes. The organization/company
assertion, exact platform/instance identity, and digest bind evidence to its
original snapshot. SDK matches remain unverified candidates, and successful
collection does not imply visibility into every project.

Workspace project evidence is separate from component-reference lists, counts,
graph edges, comparison, and trend semantics. Empty results never establish
non-use or deletion safety. Check time is separate from snapshot/report time;
the 24-hour age notice supports daily review and is not a freshness guarantee.

The primary output is one HTML file with JSON, CSS, JavaScript, and vendored D3
embedded in it. It makes no network requests and needs no report server, CDN,
or client-side build step. `--json PATH` can also write the same logical
payload as a JSON sidecar.

With usage enabled, every intended artifact is serialized and size-checked
before staging sibling temporary files and replacing destinations. Staging
failure preserves final outputs; a replacement failure may leave earlier
internally complete files installed and returns 1 without success messages.
Config and usage inputs are protected against output aliasing. Usage outputs
and config files must stay outside snapshot directories. A recorded lookup
failure is valid evidence: successful report persistence returns 0 with a warning.
A run with usage shortens its project lists, and long project names when that is
not enough, when the finished HTML or JSON report is over its size limit. The
report states each shortening, and a supplied usage file is never changed. When
this cannot bring the report under the limit, the run returns 3 and writes no
report. A collection run still writes the collected usage
sidecar so that the collection is not lost. This sidecar is the one artifact that
is written after a failed size check. If its write fails, the run returns 1.

Before the first write, the visualizer verifies that the HTML and optional JSON
destinations do not alias one another or any filesystem snapshot input. For a
primary, baseline, or trend directory, every `*.json` candidate is protected,
including corrupt, skipped, retained, and capped-out members. The check covers
resolved paths, symlinks, symlinked parents, existing hard links, and new
names in one directory that differ only in letter case or Unicode
normalization (which a case-insensitive filesystem stores as one file); a
collision is invalid input and leaves source bytes unchanged. With
`--profile NAME`, the profile files `~/.aa/orgs/NAME/config.json` and
`~/.cja/orgs/NAME/config.json` are protected in the same way.

Offline is a transport property, not a confidentiality classification.
Generated reports can contain implementation names, component names and
descriptions, segment and calculated-metric logic, owners, identifiers,
timestamps, and source paths. Treat each report as derived from its source
snapshot. Share, email, post, or attach it only in locations and with people
allowed by the applicable organizational data-handling policy.

Workspace evidence additionally contains project names/IDs, organization/company
context, and collection limitations. It excludes raw project definitions,
owners, credentials, raw responses, and raw SDK exception messages. Collection
sends requested environment/project identities to Adobe; it does not upload
snapshot or component definitions.

## Stable public surfaces

For releases at or above 1.0.0, semantic versioning covers:

- the documented CLI arguments and their meanings;
- exit codes `0` (success), `1` (runtime failure), and `3` (invalid input);
- the documented embedded/sidecar payload in
  [`EMBEDDED_DATA_FORMAT.md`](EMBEDDED_DATA_FORMAT.md) and
  [`payload-schema.json`](payload-schema.json); and
- the budgets in [`PERFORMANCE.md`](PERFORMANCE.md).

The optional version 1 Workspace input envelope and embedded `workspace_usage`
branch are additive public surfaces. Old payloads omit the branch. Unlike sparse
catalog entries, its explicit empty lists, nulls, statuses, and coverage fields
are retained. Strict input schema and identity validation are required.

The built-in color-pack catalog is exactly `default`, `ADBE`, `OMTR`, and
`BLUE`, in that order, and the identifiers are case-sensitive. The CLI accepts
them through `--color-pack`; Python callers pass the same value as
`visualize(..., color_pack="ADBE")`. A pack changes HTML presentation only.
The embedded JSON and `--json` sidecar are unchanged by the selection.

Pack names identify palette-inspired alternatives only. They are not official
brand assets, affiliations, or endorsements, and no pack includes a company or
product logo. The reviewed semantic roles cover declared WCAG text and
essential-graphics contrast pairs, retain text and other non-color cues, and
include print-specific colors. All pack CSS remains embedded for offline use.

Removing or repurposing a documented argument, removing or retyping a payload
field, or loosening a published performance budget is a breaking change.
Adding an optional argument or payload field is normally additive. Consumers
must ignore unknown payload keys and treat documented sparse fields as absent
empty values.

Templates, CSS class names, internal Python modules, JavaScript helper names,
warning wording, and undocumented payload details are internal unless another
public document explicitly says otherwise.

## Integrity and resource bounds

Snapshots are untrusted input. Before recursive processing, the visualizer
enforces these implementation limits:

| Limit | Current bound |
|---|---:|
| Native snapshot or decoded embedded value nesting depth | 100 |
| Native snapshot scalar/container nodes | 1,000,000 |
| Each segment/formula definition or decoded tag/reference value | 10,000 nodes |

Limit violations are invalid input and produce exit `3` without an output
artifact. Default filenames sanitize instance identifiers to prevent path and
terminal-control injection. `--max-graph-nodes` accepts zero or a positive
integer; negative values are invalid.

All snapshot-controlled string values and mapping keys must contain Unicode
scalar values; isolated UTF-16 surrogate code points are invalid input.
Optional definitions, tags, and references may arrive as JSON-encoded strings.
Ordinary malformed JSON in those optional fields keeps the documented empty
fallback. Successfully decoded definition, tag, and reference fields receive the same
depth-100 and 10,000-node embedded-structure validation before shape fallback
or coercion; decoder resource-limit failures and structure-limit violations
are invalid input. Values decoded from embedded JSON are checked again because
escaped surrogates first materialize at that boundary.

A JSON object that repeats a member name is invalid input, even when the
repeated values are identical. This applies to snapshot files, stdin, live
generator output, comparison baselines, and trend members. The error does not
echo the key or its values. A trend member with a repeated key is skipped with
a warning, like any other unreadable member.

The graph includes directed edges only when both source and target exist.
CJA-derived-field component references are normalized and contribute to those
edges and degree counts. Dangling references do not create graph edges.
A derived field that the export also lists as a metric or dimension is one node.

Browser rendering is also bounded:

- Catalog search and filters inspect the complete catalog, but only the first
  1,000 matching rows render initially; “Show all” renders every matching row;
- the graph requires explicit opt-in above 1,000 nodes (or the configured
  `--max-graph-nodes` value) and above 8,000 reference edges;
- Changes filters the complete comparison, materializes rows in batches of 250,
  and lets no more than 1,000 matching changes render; users refine the search
  to reach matches outside that hard display window;
- Trend emits at most 59 interval summaries for its 60 snapshots; and
- Trend creates changed-ID chips only when an interval is expanded, in batches
  of 100 per change kind.

Workspace project lists render lazily in pages of 50, retaining all accepted
projects in the payload. Usage-specific file, project, subprocess, and output
caps are documented in [WORKSPACE_USAGE.md](WORKSPACE_USAGE.md#bounds-persistence-and-privacy).
These new rejection limits apply only when usage is enabled. They do not loosen
the existing report budgets or change no-usage acceptance. The usage limit differs
from the matching report budget in two places. At the 100-component tier, HTML with
usage must be smaller than 2,000,000 bytes, while the budget for a report without
usage stays at 500,000 bytes. Above 2,000 components or 8,000 edges, HTML with usage
may have up to 16,000,000 bytes, and a comparison or a trend does not raise that.
[PERFORMANCE.md](PERFORMANCE.md#published-performance-budgets)
gives the reason. The HTML size check for a report with usage counts each `<`
in the usage data as one byte, as the usage cap does, although the file holds
it as a six-byte escape. The written file can therefore be up to 15,728,640
bytes over its limit.

These are display bounds, not data-loss rules: filtering and progressive
disclosure continue to operate on the complete embedded data.

## Compatibility policy

The adapters warn, but do not reject, when a snapshot declares a generator
version newer than the adapter's tested-through marker. Warnings inspect every
accepted contributing implementation: primary then comparison baseline, or
trend members oldest to newest. A platform/version pair warns once; skipped,
unusable, and capped-out members do not warn. The current markers are:

| Platform | Warning threshold |
|---|---:|
| CJA (`cja_auto_sdr`) | 3.19.1 |
| AA (`aa_auto_sdr`) | 1.29.2 |

A marker is evidence of exercised compatibility, not a promise about every
possible snapshot produced by that version. It may advance only after a
fresh, production-representative snapshot from that exact upstream version and
the maintainer's private set of real historical snapshots pass the release
checks in
[`RELEASING.md`](RELEASING.md). Bundled fixtures and CI do not replace that
evidence.

Shared defensive model, adapter, input, and color-pack source behavior is
maintained in the same release cycle as `sdr-grader`. Color-pack parity covers
the ordered catalog, every pack's ordered source swatches, and the ordered
required semantic-role names plus the ordered text and non-text accessibility
pairs; derived role values remain project-local. The release-blocking comparator is documented in
[`RELEASING.md`](RELEASING.md#sibling-parity). Intentional differences are
documented in [`ADAPTER_GUIDE.md`](ADAPTER_GUIDE.md).

The comparator accepts only explicit full candidate SHAs for both repositories
and reads each registry from the corresponding committed Git blob. Working-tree
contents are never parity evidence.

## Release boundary

A green pull request is a release candidate, not an announcement. Publication
requires a separately authorized tag; the release workflow must publish the
verified wheel and source distribution to PyPI before creating the GitHub
release. Candidate qualification includes CodeQL analysis of both shipped
languages: Python and JavaScript/TypeScript. Public announcement remains
blocked until the post-publication evidence that the release's tier asks for in
[`RELEASING.md`](RELEASING.md) is complete. A release that loosens a published
budget or contract is in the full tier of that checklist.
