# Architecture

`sdr-visualizer` follows a one-way, static-output data flow:

```text
file / directory / stdin / live generator
      ↓  input/{loader,series,shell_out}.py
parsed snapshot(s) + source labels
      ↓  input/detect.py + adapters/{cja,aa}.py
core/models.py::Implementation
      ↓  analysis/{references,segment_tree,formula_tree,diff,trend}.py
denormalized analysis structures
      ↓  render/data_payload.py + render/trend_charts.py
schema-valid JSON payload + precomputed SVG chart paths
      ↓  render/renderer.py + Jinja templates + embedded static assets
one self-contained HTML report
```

The CLI orchestrates the optional branches:

- ordinary input adapts one snapshot;
- `--compare-to` adapts a baseline and passes both implementations through
  `analysis/diff.py`; and
- `--trend` uses `input/series.py` to select up to 60 usable snapshots before
  `analysis/trend.py` builds aggregates and interval changes.

After primary adaptation, `--collect-workspace-usage` optionally runs a bounded
API acquisition process through `usage/{collector,aa_api,cja_api,auth,transport}.py`.
Separate AA/CJA SDK matchers inspect sanitized project definitions in a second,
credential-free process. `--workspace-usage` instead loads saved evidence through
`input/workspace_usage.py`. Both paths bind the strict normalized contract in
`core/workspace_usage.py`; `render/workspace_usage.py` rechecks binding, projects
display states, and enforces artifact budgets. Projects never enter reference,
graph, diff, or trend analysis. Only the primary/newest catalog gets evidence.

`cli/workspace_usage.py` validates collection options and destinations and stages
feature artifacts before replacement. Collection automatically writes a compact
usage envelope alongside HTML; full `--json` output remains the report payload.
The public `usage.collect_workspace_usage` accepts a parsed snapshot and returns
evidence. `visualize` remains a pure offline renderer with optional supplied
evidence. SDK imports/authentication are absent from ordinary generation/replay.
See [WORKSPACE_USAGE.md](WORKSPACE_USAGE.md) for the process, identity, transport,
and confidentiality boundaries. Existing exporter subprocess behavior is unchanged.

No browser view reads a snapshot or Python model directly. The renderer accepts
the denormalized payload, and the browser reads only the embedded JSON. This
boundary is enforced by renderer and payload tests.

## Module map

```text
src/sdr_visualizer/
├── cli/
│   ├── main.py                    # arguments, mode orchestration, safe output, exits
│   ├── exit_codes.py              # public 0 / 1 / 3 contract
│   ├── workspace_usage.py         # Workspace usage options and staged output files
│   ├── lineage.py                 # the separate cja-lineage command
│   ├── lineage_output.py          # checked, complete-or-nothing write of the lineage report
│   └── output_safety.py           # checks that an output is not also an input
├── core/
│   ├── models.py                  # normalized Implementation and component models
│   ├── visualizer.py              # detect/adapt and ordinary visualization entry points
│   ├── structure_limits.py        # iterative hostile-input depth/node budgets
│   ├── collection_pause.py        # no garbage-collector passes in an offline build
│   ├── interrupts.py              # termination signals stop the run and its child process
│   ├── terminal.py                # control characters shown as text in messages
│   ├── attribution.py             # attribution model of a calculated metric
│   ├── workspace_usage.py         # contract and binding of Workspace usage
│   ├── lineage.py                 # normalized CJA lineage model
│   └── exceptions.py
├── input/
│   ├── loader.py                  # file, directory, stdin, and cutoff selection
│   ├── series.py                  # usable-snapshot trend selection and 60-window cap
│   ├── detect.py                  # CJA/AA top-level shape detection
│   ├── shell_out.py               # live cja_auto_sdr / aa_auto_sdr execution
│   ├── json_io.py                 # rejects a JSON object with a repeated key
│   ├── workspace_usage.py         # saved Workspace usage file
│   └── lineage_discovery.py       # saved or live CJA lineage discovery
├── adapters/
│   ├── base.py                    # adapter protocol
│   ├── cja.py                     # CJA snapshot → Implementation
│   ├── aa.py                      # AA snapshot → Implementation
│   ├── owners.py                  # owner cell → display text
│   └── cja_lineage.py             # lineage discovery → lineage model
├── analysis/
│   ├── references.py              # graph edges and in/out degrees
│   ├── segment_tree.py            # bounded segment anatomy tree
│   ├── formula_tree.py            # bounded calculated-metric formula tree
│   ├── diff.py                    # typed, field-level snapshot comparison
│   ├── trend.py                   # aggregate series and interval changes
│   └── lineage_layout.py          # positions in the lineage diagram
├── usage/
│   ├── collector.py               # collection process, its limits, and the result
│   ├── credential_source.py       # choice and description of the credential source
│   ├── auth.py                    # credential values and SDK authentication
│   ├── transport.py               # bounded requests to Adobe
│   ├── aa_api.py                  # AA identity checks
│   ├── cja_api.py                 # CJA identity checks
│   ├── normalize.py               # the parts of a project that the matching may see
│   ├── sdk_worker.py              # matching process without credentials or network
│   ├── aa_sdk.py                  # AA matcher
│   ├── cja_sdk.py                 # CJA matcher
│   └── fit.py                     # shortens project lists and names to fit the limits
└── render/
    ├── data_payload.py            # sparse public payload
    ├── trend_charts.py            # precomputed trend SVG geometry
    ├── color_packs.py             # immutable semantic HTML color registry
    ├── document.py                # JSON guard and templates of both HTML reports
    ├── renderer.py                # self-contained catalog HTML
    ├── workspace_usage.py         # Workspace usage display states and size limits
    ├── lineage_payload.py         # lineage payload
    ├── lineage_renderer.py        # self-contained lineage HTML
    ├── templates/
    │   ├── index.html.j2
    │   ├── catalog.html.j2
    │   ├── graph.html.j2
    │   ├── changes.html.j2
    │   ├── trend.html.j2
    │   └── cja_lineage.html.j2    # the whole lineage report
    └── static/
        ├── visualizer.css
        ├── visualizer.js          # parent controller, other views, and URL state
        ├── visualizer_trend.js    # lazy Trend interval controller factory
        ├── d3.min.js              # the vendored parts of D3 v7 that the graph uses
        ├── cja_lineage.css
        ├── cja_lineage.js         # lineage lists, details, and controls
        ├── cja_lineage_graph.js   # lineage diagram
        └── cja_lineage_roles.js   # Connection role selection
```

## Design principles

1. **Static output, dynamic interaction.** Python builds one HTML file with
   embedded JSON, CSS, and JavaScript. The report makes no fetches and needs no
   application server.

2. **Precompute analysis, bound presentation.** Python computes graph degrees,
   anatomy trees, comparison fields, trend aggregates, and chart geometry.
   Browser views filter complete data but materialize bounded DOM batches.

3. **Vanilla JavaScript, with D3 only for the graph.** There is no frontend
   framework or client build pipeline.

4. **Performance is a contract.** Both Python build/output budgets and
   browser-measured render/filter/graph budgets are gated as documented in
   [`PERFORMANCE.md`](PERFORMANCE.md).

5. **Descriptions, not judgments.** The visualizer renders what exists. Grades,
   findings, and recommendations belong in
   [`sdr-grader`](https://github.com/brian-a-au/sdr-grader).

6. **Snapshots are untrusted.** Public adaptation and direct tree-analysis
   boundaries enforce the limits in
   [`PRODUCT_CONTRACT.md`](PRODUCT_CONTRACT.md#integrity-and-resource-bounds).
   Payload JSON rejects non-finite numbers, filenames are sanitized, and
   terminal control bytes are rendered visibly.

7. **Color is presentation-only.** `render/color_packs.py` resolves one
   immutable pack per render and serializes semantic CSS roles. Selection does
   not enter the embedded payload, so HTML and JSON contracts stay separated.
   Labels and other non-color cues remain authoritative.

## Vendoring relationship with sdr-grader

The normalized model, adapters, and parts of the input layer originated in
`sdr-grader` rather than a shared Python package. The duplication lets each
small tool install and evolve independently. Shared defensive behavior must be
evaluated and mirrored in the same release cycle, while intentional
visualizer-only differences stay documented and tested in
[`ADAPTER_GUIDE.md`](ADAPTER_GUIDE.md#vendoring-parity-with-sdr-grader).
Both projects run the same [adapter cases](ADAPTER_GUIDE.md#shared-parity-cases), and
`scripts/check_adapter_parity.py` compares the two adapters before a release.

`render/color_packs.py` is also a shared runtime path. Its
`color_pack_contract_snapshot()` exposes only the ordered catalog, ordered
source swatches for every catalog entry, ordered required-role names, and the
ordered text/non-text accessibility pairs. It deliberately excludes derived
role values so each project can render its own presentation while sharing the
source and accessibility-gate contract. Release qualification loads both
registry blobs from explicit visualizer and grader commit SHAs with no package
dependency or working-tree read, then compares those fields using
`scripts/check_color_pack_parity.py`.

If a third tool creates sustained demand for the same layer, reconsider a
shared package then; do not introduce one merely to eliminate modest,
deliberately reviewed duplication.

## Embedded browser helpers

`d3.min.js` holds only the D3 functions that the graph uses, at the module
versions of D3 7.9.0. To use another one, add it to `scripts/d3_subset/entry.mjs`
and run `scripts/d3_subset/build.sh`, which needs Node.js. The lock file there
pins every module, so the build gives the same file each time. Users and CI do
not need Node.js, because the built file is committed.

The catalog embeds D3, `visualizer_trend.js`, then `visualizer.js` in deterministic
script order. Like the lineage graph helper, Trend exposes a factory with explicit
context dependencies; it requires no module loader, fetch, or consumer build step.
`SdrVisualizerTrend.create` receives the payload, Trend view/log containers, and
shared date-formatting and escaping functions. Creating the helper does not build
interval DOM or register listeners. Its `init` method owns one-time initialization,
the 59-interval cap, expansion listeners, and 100-ID batches per change kind.
The parent retains URL restoration, view activation, and overall navigation.
Changes, graph, catalog search, and their state remain in the parent controller.
The payload and server-rendered Trend charts are unchanged.

## Adding a new view

1. Add a partial under `render/templates/` for the view scaffold.
2. Include it from `render/templates/index.html.j2`.
3. Add the view button and URL-state behavior in `render/static/visualizer.js`.
4. Initialize expensive work only on first entry and define an objective DOM
   bound before adding data-dependent markup.
5. Add styling to `render/static/visualizer.css`.
6. Put any new denormalization in `render/data_payload.py` or a focused render
   helper rather than re-analyzing raw definitions in JavaScript.
7. Add payload/schema, renderer, browser-functional, and browser-performance
   coverage proportional to the new path.

## Adding or changing an input platform

Follow [`ADAPTER_GUIDE.md`](ADAPTER_GUIDE.md#adding-a-new-platform), preserve
the stable surfaces in [`PRODUCT_CONTRACT.md`](PRODUCT_CONTRACT.md), and
complete the current-generator and sibling-parity evidence in
[`RELEASING.md`](RELEASING.md) before changing public compatibility claims.

## CJA lineage command

The package also installs `cja-lineage` (CJA only). Its independent pipeline is
`cli/lineage.py` → `input/lineage_discovery.py` → `adapters/cja_lineage.py` →
`core/lineage.py` → `analysis/lineage_layout.py` → `render/lineage_payload.py` →
`render/lineage_renderer.py`. It consumes dataset discovery, not component snapshots.
The resulting HTML embeds its own internal payload and precomputed geometry.

Dataset metadata is attached to dataset–Connection relationships, never a global
dataset property. The browser starts with a bounded Connection overview and creates
SVG only after explicit selection or full-topology opt-in. Saved/live acquisition
and owner-only atomic output enforce independent trust boundaries; only neutral
output identity checks are shared with the catalog CLI. See [LINEAGE.md](LINEAGE.md).

The lineage report embeds `cja_lineage_graph.js`, then `cja_lineage_roles.js`,
then its parent `cja_lineage.js` controller. The role factory receives explicit
maps, role order, and property/edge lookup dependencies. It returns role lookup,
ordered entries, and the prepared count/membership index. It reads the existing
embedded-payload maps; it does not infer additional relationships or analyze raw
discovery snapshots.
Role labels and counts remain scoped to each dataset–Connection relationship, so
a shared dataset can have different roles in different Connections. Missing,
reported-null, reported-empty, known, and custom roles retain their distinct states.
The helper owns no DOM, selection, navigation, camera, focus, or rendering behavior;
the parent keeps those responsibilities and owns graph-factory activation.
