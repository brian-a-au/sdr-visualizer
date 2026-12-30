# Workspace project usage

Workspace usage answers one question about a catalog: which accessible
Workspace projects reference its components? The evidence appears in a
separate **Workspace project usage** section of the report. It does not change
the catalog's component dependencies or the Uses / Used by views.

There are three ways to use it:

| Goal | Workflow | Network and credentials |
|---|---|---|
| Check usage for a saved catalog | Collect while reading an AA or CJA snapshot | Required during collection |
| Check usage for a live catalog | Add collection to a live AA or CJA command | Required for the exporter and collection |
| Open evidence that was already collected | Replay the usage JSON with its original snapshot | Not required |

## Collect usage from a saved snapshot

Install the independent extra that matches the snapshot. Use `uv` to install
the command-line tool:

```bash
uv tool install 'sdr-visualizer[workspace-cja]'
```

```bash
uv tool install 'sdr-visualizer[workspace-aa]'
```

Then collect usage for a CJA snapshot or an AA snapshot:

```bash
sdr-visualizer snapshots/cja.json --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' \
  --workspace-usage-config ../credentials/adobe.json \
  --output reports/cja.html
```

```bash
sdr-visualizer snapshots/aa.json --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' \
  --workspace-usage-company example-company \
  --workspace-usage-config ../credentials/adobe.json \
  --output reports/aa.html
```

Create the output directory first. Each command writes the HTML and a sidecar
usage file: `reports/cja.workspace-usage.json` or
`reports/aa.workspace-usage.json`. Use `--workspace-usage-output PATH` to put
the sidecar somewhere else. `--json PATH` still writes the complete report
payload, including usage. The sidecar contains the same logical evidence that
is embedded in the report; no notebook, raw findings file, or manual
normalization is required.

Collection also works with directory input, `--at`, stdin, comparison, and
trend. Only the primary catalog is augmented; a trend augments its newest
selected snapshot.

## Collect usage during live inventory

Add `--collect-workspace-usage` to the existing live CJA or AA command:

```bash
# CJA
sdr-visualizer --dataview example-dataview --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' \
  --workspace-usage-config ../credentials/adobe.json --output reports/cja.html

# AA
sdr-visualizer --rsid example-suite --collect-workspace-usage \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' --workspace-usage-company example-company \
  --workspace-usage-config ../credentials/adobe.json --output reports/aa.html
```

Live inventory still invokes `cja_auto_sdr` or `aa_auto_sdr` with its existing
configuration and 600-second timeout. The visualizer collects usage after the
exporter finishes; it does not pass usage options to the exporter. The one
shared option is `--profile NAME`, which goes to the exporter and is also read
for usage collection. No exporter
change or new snapshot format is required.

The usage sidecar from a live run is bound to the exporter's original
in-memory snapshot. The raw snapshot is not saved as a separate output, so
replay requires that exact original snapshot. A later export cannot be used.

## Replay saved usage evidence

Use the original snapshot together with its matching usage sidecar:

```bash
# CJA
sdr-visualizer snapshots/cja.json \
  --workspace-usage reports/cja.workspace-usage.json \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' --output reports/cja-replay.html

# AA
sdr-visualizer snapshots/aa.json \
  --workspace-usage reports/aa.workspace-usage.json \
  --workspace-usage-org 'EXAMPLE@AdobeOrg' --workspace-usage-company example-company \
  --output reports/aa-replay.html
```

Replay needs no Workspace SDK extra, credentials, or network access. It creates
no usage sidecar and cannot be combined with collection or live inventory. Use
the original snapshot, including all of its otherwise unused fields. Identity
or digest mismatches reject the whole usage input instead of rebinding it.
Keep usage JSON outside snapshot directories so future snapshot selection does
not mistake it for inventory.

## Read usage in the report

Open the generated HTML and find **Workspace project usage**. The section shows
project names and IDs, when the check ran, the requested scope, component
attempts, collection and result completion, permission visibility, the evidence
source, and known limits. Project names and IDs are plain text; this version
does not create project links. Lists retain all accepted projects and show 50
rows per page.

The section is separate from Uses / Used by. An exact project reference is
evidence that the project used that component in the checked scope; it does not
add an edge to the catalog's component dependency graph.

| Evidence condition | Display state |
|---|---|
| No evidence, component outside the requested scope, or missing result in a partial collection | Not checked; no fabricated zero-reference conclusion. |
| Missing result in a failed collection, or failed record without projects | Lookup failed; no conclusion available. |
| Nonempty unverified SDK results | Possible project references; exact component and environment match unverified. |
| Exact positive evidence with complete collection and record, without limitations | Project references found. Timing warnings remain independent. |
| Exact positives with partial/failed collection or record, or limitations | Project references found; results are partial. Positives remain visible. |
| Exact empty result, complete collection and record, no limitations, valid check time | No project references found within the checked scope. |
| Other attempted empty results | Partial or unverified lookup; no conclusion available. |

When retrieval metadata is supplied, completed positive and empty states also
require complete retrieval without retrieval limitations. Partial or failed
retrieval keeps exact positives visible as partial and empty results inconclusive.
Retrieval limitations appear on the display row of each requested component,
including missing results. A component that was not requested has no display row,
and its details say that it was not included. Saved evidence without retrieval metadata remains supported.

An empty result never establishes “unused” or “safe to delete.” An exact
project reference establishes an observed dependency, not recent project
activity. Unverified candidates do not establish that exact dependency.

## Configure credentials and scope

Collection looks for the credential in this order and uses the first source it
finds:

1. `--workspace-usage-config PATH`, an explicit config file.
2. `--profile NAME`, a named profile.
3. The complete environment quartet `ORG_ID`, `CLIENT_ID`, `SECRET`, `SCOPES`.

The four fields always come from one source. Partial sources are never merged,
and the visualizer does not search for a default config file. It does not read
`.env`. You cannot use `--profile` and `--workspace-usage-config` together; the
run stops with exit 3.

### Use a named profile

`--profile NAME` reads `~/.cja/orgs/NAME/config.json` for a CJA run and
`~/.aa/orgs/NAME/config.json` for an AA run. These are the profiles that
`cja_auto_sdr` and `aa_auto_sdr` create, so you can use one profile for the
generator and for usage collection:

```bash
sdr-visualizer --dataview example-dataview --profile example-profile \
  --collect-workspace-usage --workspace-usage-org 'EXAMPLE@AdobeOrg' \
  --output reports/cja.html
```

In the `--dataview` and `--rsid` modes the same `--profile NAME` is passed to
the generator, which reads the profile itself. A profile name holds letters,
digits, dots, underscores and hyphens. It starts with a letter or a digit and
has 64 characters or fewer. The name is checked before any path is built. A
profile that does not exist, or that lacks one of the four fields, stops the
run with exit 3. A profile file that cannot be read also stops the run with
exit 3. The visualizer does not fall back to the environment. An output path
that names the profile file stops the run with exit 3, and the file is not
changed.

The main process reads the profile and gives the four values to the collection
worker in the worker's environment. The worker still has no home directory, and
no credential value is ever placed in a command line.

`AA_PROFILE` and `CJA_PROFILE` are not read for usage collection in this
release. When the variable for the run's platform is set and you gave neither
option, the run prints the notice `profile_variable_not_used` on stderr and uses
the environment quartet as before. A later major release will use that profile
first. Pass `--profile` to use it now.

### What the run reports

A collection run prints one line on stderr that names the credential source,
e.g., `sdr-visualizer: Workspace credential source: profile example-profile
(/home/you/.cja/orgs/example-profile/config.json), client ID abcd****wxyz,
secret ****`. The client ID shows its first 4 and last 4 characters. A client
ID of 8 characters or fewer shows as `****`. No part of the secret is ever
shown. `--quiet` hides this line.

When the config file or the profile file can be read by the group or by other
users, the run prints one warning. Run `chmod 600` on the file to remove it.
This check is skipped on Windows.

### File keys

Supported config keys are `org_id`, `client_id`, `secret`, and `scopes`. Scopes
accept a nonempty comma-separated string or list of strings. The legacy
`tech_id` key is ignored; other unknown keys are rejected. A profile file may
also hold `sandbox`, which the generators write. It is accepted in a profile and
ignored. Endpoint overrides,
key-file loading, logging destinations, and executable configuration are not
accepted. Credential values and raw SDK diagnostics are never embedded or logged.
Keep config outside snapshot directories. Do not commit credentials.

The expected organization is required for both platforms. AA additionally
requires the explicit global company ID; CJA forbids that option. Credentials
must match the expected organization. Collection checks the exact CJA data view,
or the exact AA organization/company membership and report suite. Virtual AA
suite identity is retained. These checks do not authenticate the history of a
legacy snapshot: its organization/company context remains an author assertion.

By default, collection requests `includeType=all` and checks all catalog
components, up to 2,000. Narrow the question when necessary by adding options
to a collection command:

```bash
# Add these options to a collection command:
--workspace-usage-scope owned
--workspace-usage-component 'metric=metrics/pageviews'
--workspace-usage-component 'segment=example-segment'
```

`--workspace-usage-scope` accepts `all`, `owned`, or `shared`; owned omits
`includeType`, and shared requests it explicitly. Alternatively, repeat
`--workspace-usage-project ID` to fetch specific projects without an index scan.
Explicit project IDs and an explicit scope option are mutually exclusive.
There is no fallback from all to owned after an access failure.

Component selectors use exact `TYPE=ID`, splitting only the first `=`.
Types are `metric`, `dimension`, `derived_field`, `segment`, and
`calculated_metric`. Unknown, duplicate, or ambiguous raw IDs reject before
collection. Aliases are not inferred. Catalogs above 2,000 entries require a
bounded selection; an empty catalog cannot request collection.

### Derived fields that share an ID

`cja_auto_sdr` writes each derived field twice. It is a row in the metrics or
dimensions list, and it is also an entry in the derived field list with the
same ID. Collection treats these two entries as one component. It asks about
the ID once, and the report shows the same usage on both entries. You can
select such a component with either type, e.g.,
`--workspace-usage-component 'derived_field=variables/example'`. The run then
requests both entries, and each entry counts toward the 2,000 limit.

Any other repeated ID stops the run with exit 3 before collection. This covers
an ID that a metric and a dimension share, and an ID that repeats within one
type. The message names the first three repeated IDs with their types. Use
`--workspace-usage-component TYPE=ID` to choose components whose IDs do not
repeat. Saved evidence follows the same rule. It must request both entries of
a derived field together and give them the same result.

## Collection behavior and limits

Collection uses `cjapy==0.3.2.post1` for CJA and `aanalytics2==0.5.7.post1` for AA.
Each SDK's `findComponentsUsage` runs locally against sanitized fetched project
definitions in a separate, credential-free process. Characterized helpers can
miss structures or return false positives. **All SDK results remain unverified
candidates**, even when API traversal completes. Neither integration promises
visibility into every Workspace project or parity of matching behavior.

Because the SDK match is unverified, every result that collection writes has
the status `partial` by design. A result whose lookup failed has the status
`failed`. The collection status is `partial`, or `failed` when there are no
results and no fetched projects. It is never `complete`. To see how complete
the project traversal was, read `collection.retrieval.status` and the
limitations. `collection.retrieval.status` is `complete` only when the run
recorded no retrieval limitation, e.g., when every discovered project was
fetched. The retrieval limitations are also copied into
`collection.limitations`.

Permission visibility is `limited` or `unknown`, never “all projects.” A
successful traversal describes only the declared scope accessible to the
collecting principal. Requested components, actual result records, retrieval
completion, and known collection/permission limits are separate facts. A
completed empty project inventory produces attempted partial/unverified empty
records, not a claim of non-use. Partial collection with no records must carry
the limitation `No results were collected`.

“Usage checked at” is separate from snapshot time and report-generation time.
The collector uses the earliest response receipt among the inspected project
definitions; a completed empty inventory uses its last successful index receipt.
It never substitutes project modification time. Saved timestamps are not refreshed
when generating or opening a report.

Missing or empty timestamps display “Not supplied”; invalid bounded strings
display a timing warning. Timestamps require an explicit UTC offset and seconds.
Any time after report generation is marked future/unverified. Evidence older
than 24 hours at generation receives an age notice: this supports the daily
investigation workflow, not an Adobe freshness guarantee. Exactly 24 hours does
not trigger the notice. There is no “fresh” badge or automatic expiry. Bad timing
does not erase positives; missing, invalid, or future timing prevents an exact
empty result from becoming the scoped no-reference state.

Python callers can explicitly collect with
`sdr_visualizer.usage.collect_workspace_usage(parsed_snapshot, organization_context=...,
company_context=..., config_path=...)`, which returns a JSON-ready evidence mapping.
Pass that mapping to `visualize(..., workspace_usage=evidence,
organization_context=..., company_context=...)` for pure offline rendering.
Importing or calling ordinary `visualize` does not enable collection.

## Normalized input contract

The [version 1 JSON Schema](workspace-usage-schema.json) documents the accepted
envelope. It is **not** the raw component-ID-keyed `findComponentsUsage` response.
Raw filters/calculated-metric branches are not report evidence, and raw findings
alone do not supply measured timestamps, identity binding, or coverage metadata.

Required top-level fields are `schema_version: 1`, `target`, `collection`,
`requested_components`, and `results`. A result has a typed `component`, `status`,
`checked_at` (string or null), `match_basis`, `projects`, and `limitations`.
Each project has an exact `id` and `name` (string or null). `match_basis` is
`exact_component_id` for independently established assertions, or
`unverified_lookup` for candidates. Optional `failure` values are
`permission_denied`, `collection_error`, `unsupported`, and `unknown`.

CJA targets contain `platform`, `ims_org_id`, `data_view_id`, and `snapshot_digest`.
AA targets replace `data_view_id` with `global_company_id` and `rsid`. Cross-platform
fields are rejected. The digest uses `algorithm: "sdr-python-json-sha256-v1"` and
a lowercase SHA-256 `value` over the original parsed snapshot:

```python
hashlib.sha256(
    json.dumps(
        snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")
).hexdigest()
```

Collection requires `status`, `project_scope`, `permission_visibility`, and
`limitations`. Scope is `{"kind":"accessible_projects"}` or
`{"kind":"explicit_projects","project_ids":["synthetic-project"]}`.
Complete collection requires one complete record per requested component.
Partial collection may omit records. Failure is distinct from completion.
Optional `source` identifies SDK candidates and version; optional `retrieval`
records the interval, requested visibility, request/page/detail counters, status,
and limits. These are measured by collection, not inferred from raw findings.

These synthetic result fragments illustrate the distinction:

```json
{"component":{"type":"metric","id":"synthetic-metric"},"status":"partial",
 "checked_at":"2026-09-12T12:00:00Z","match_basis":"unverified_lookup",
 "projects":[{"id":"synthetic-project","name":"Example analysis"}],
 "limitations":["Exact component and environment matching is unverified"]}
```

```json
{"component":{"type":"metric","id":"synthetic-metric"},"status":"complete",
 "checked_at":"2026-09-12T12:00:00Z","match_basis":"exact_component_id",
 "projects":[],"limitations":[]}
```

The second fragment requires independently justified exact matching and complete
declared scope; it is not produced by the current SDK collector. Complete
synthetic envelopes for [CJA](../tests/fixtures/workspace_usage_cja_all_types.json)
and [AA](../tests/fixtures/workspace_usage_aa_all_types.json) accompany the tests.
Runtime validation additionally checks binding and cross-record consistency.
Duplicate result records reject; identical duplicate project entries normalize
deterministically, while conflicting names for one project ID reject globally.
Explicit-scope results must refer only to that scope. Unknown schema keys reject.

## Bounds, persistence, and privacy

| Boundary | Limit |
|---|---|
| Usage file | Regular UTF-8 JSON, 2,097,152 bytes, depth 20, 100,000 nodes |
| Requested components / result records | 2,000 each |
| Distinct projects / occurrences before deduplication | 10,000 each |
| IDs / project names / timestamp strings | 512 / 256 / 64 characters |
| Limitations | 20 per list, 256 characters each |
| Embedded normalized usage branch | 3,145,728 UTF-8 serialized bytes |
| Config | Regular UTF-8 JSON, 64 KiB, depth 10, 1,000 nodes |
| Credential values | 16 KiB each, 64 KiB total |
| API response / total transfer | 2 MiB / 160 MiB; depth 100, 250,000 nodes per response |
| API work | 600 seconds, 1,280 attempts, 20 index pages of 50, 1,000 project details |
| Fetched project definitions, after unneeded fields are removed | 64 MiB |
| Local SDK matching | Separate 120-second process deadline |

A collection can find more matches than these limits hold, e.g., 100 components
in 200 projects each. It then keeps every component and shortens the longest
project lists to one common length, in project ID order. Each shortened component
states how many projects matched, and the run prints a warning. The same happens
when the finished HTML or full report JSON is over its own limit. The sidecar
holds the same shortened lists as the report, so you can replay it.

When one project for each component is already too much, e.g., 2,000 components
that each match a project with a very long name, the run also cuts long project
names to 80, 40 or 20 characters. The project IDs stay whole, the report says
that names are cut, and the run prints a warning.

A replay shortens the lists and names in its report in the same way when its
options leave less room than the collection had, e.g., without `--compare-to`.
It does not change the supplied file. A supplied usage file that is itself over
a limit of the table still rejects.

When the checked scope holds more than 1,000 projects, or their definitions are
larger than 64 MiB, the run reads only a part of them. It then prints a warning,
and the report names the limit. Use `--workspace-usage-project ID` to choose the
projects.

A component whose ID appears in no fetched project has no match, so the SDK does
not search for it. This leaves the time limit for the other components.

JSON duplicate keys, nonfinite values, invalid UTF-8/Unicode, BOMs, special files,
and over-limit inputs reject. IDs cannot contain control characters. Project
names/IDs and limitation text are escaped; supplied navigation URLs are not accepted.
Collection uses fixed Adobe HTTPS routes, encoded IDs, TLS verification, no
redirects, 5/15-second connect/read timeouts, and bounded explicit GET retries.
A request is sent once more after a dropped connection, a timeout or a server error.
A rate-limited request is retried once, after `Retry-After` when that is at most
five seconds, or after two seconds when Adobe names no time. If the project
request is still limited, collection stops there and keeps earlier projects.
Authentication attempts count toward the limits. Pagination is not an atomic
point-in-time project snapshot. Partial traversal retains usable earlier projects.

These are engineering limits for optional report generation, not Adobe service
limits or completeness guarantees. Collection may take up to 720 seconds plus
process cleanup. The time depends mostly on the number of projects, because each
one needs a request. In one live CJA run, about 570 projects took a minute and a
half. The run prints a line before it starts. This time is counted separately
from exporter time and the local
[build/render budgets](PERFORMANCE.md). With usage enabled, HTML must fit the
limit for its size, plus the comparison/trend allowance where it applies. The limits are
2,000,000 bytes up to 500 components, 4,000,000 up to 1,000, and 8,000,000 up
to 2,000. A report must be smaller than these limits. Above 2,000 components or 8,000
reference edges, it may have up to 16,000,000 bytes, that size included. The comparison/trend allowance adds 500,000 bytes to the limits up
to 2,000 components, not to the limit of 16,000,000. The 100-component
tier uses the same 2,000,000-byte limit as the 500-component tier, which is
larger than the 500,000-byte budget for a report without usage. The usage cap
has room for a result for each of the 2,000 components that a run may request.
A small report reaches its HTML limit first: a 100-component report has room for about 1,800,000 bytes of usage. The HTML
writes each `<` as a six-byte
escape, while the usage cap counts it as one byte. The HTML size check counts
each `<` in the usage data as one byte too, so names or IDs with many `<`
characters do not put a report over its limit. The escape adds five bytes for
each such `<`, so the written file can be up to 15,728,640 bytes over the
limit. Full report JSON has
the same 16,000,000-byte cap. A supplied usage file over its own limits rejects without
truncation and asks for a narrower scope. No-usage acceptance behavior is unchanged.

The HTML limit comes from the number of components and reference edges in the
snapshot, not from the usage scope. A narrower usage scope makes the evidence
smaller, but it does not change the limit. A snapshot whose own report is
large for its tier can still put a report with usage over the limit.

A run with usage first shortens its project lists to fit these limits. When the
HTML or the full report JSON is still over its limit, the run stops with exit 3
and writes no report. If the run collected usage with
`--collect-workspace-usage`, it still writes the usage sidecar, and it prints
the path of that file. The collection is then not lost. If that write fails,
the run stops with exit 1.

The kept sidecar has two limits:

- The same snapshot and the same options give the same refusal on replay with
  `--workspace-usage`. A replay fits only when the report is smaller for
  another reason, e.g., a shorter `--title`. Removing `--compare-to` or
  `--trend` removes the comparison data. Up to 2,000 components and 8,000 edges, it
  also removes the 500,000-byte allowance, so there it helps only when that data is
  larger than the allowance.
- A sidecar from a live run with `--dataview` or `--rsid` cannot be replayed,
  because the raw snapshot is not saved. You can still read the evidence in
  the file.

To make the usage itself smaller, collect again with a narrower component or
project scope. A replay that cannot fit its limit writes no file. When the
normalized usage is over its own 3,145,728-byte cap, the run writes no file at
all, because that sidecar could never be replayed.

All intended feature artifacts are serialized and checked before writing. The
one exception is the usage sidecar that is kept after a report size refusal,
as described above.
Sibling temporary files are staged before final replacement. New HTML and full
report JSON use normal umask-derived file creation permissions; replacements
preserve their existing destination permissions. Standalone usage JSON uses
owner-only permissions where supported, including when replacing an existing
file. Staging failure preserves existing outputs. A replacement failure can
leave earlier complete files replaced; it returns exit 1, names the affected
artifact, and cleans remaining temporary files.
Collection interruption terminates workers and writes no new final artifacts.
Ctrl-C, SIGTERM, and SIGHUP all count as interruption and return exit 1. A
signal that was already ignored when the command started, such as SIGHUP under
`nohup`, stays ignored. Each
worker also ends itself shortly after its deadline if its parent was killed
before cleanup could run. Workers start in Python safe-path mode, so modules in
the current directory are never imported. Their import path holds the standard
library first, then the package folder, then site-packages, so an installed
module never replaces a standard library module. A snapshot that cannot be
fingerprinted, for example one containing NaN, returns 3 before credentials or
network access are used.
Input/schema/identity errors return 3. Recorded API failures return 0 with a
warning if the truthful failure evidence and report were successfully written.

Reports and usage files contain project names/IDs, organization/company context,
and free-text limitations. Share them only with recipients authorized to see
that metadata. Offline operation is not access control. Raw project definitions,
owner fields, credentials, API responses, usage-file paths, and raw exception
messages are omitted. Runtime calls send environment/project identities to Adobe;
they do not upload snapshot or component definitions.

Existing component-reference lists, Used by counts, graph edges, navigation,
comparison, and trends keep their meaning. Workspace evidence stays with each
report; usage-specific history/diffs, project graph nodes, grading, deletion,
and activity measurement are outside this feature. `sdr-grader` supplementary
input compatibility is a future consumer consideration: no grader changes,
penalties, orphan-rule activation, or unresolved-reference policy changes occur.

Local tests use fake HTTP with each actual pinned SDK separately. The
[release checklist](RELEASING.md) says when a release also needs a live
collection. Universal permission coverage, exact-match promotion, reliable
project links, broader SDK versions, and exporter/grader enrichment remain
separate work.
