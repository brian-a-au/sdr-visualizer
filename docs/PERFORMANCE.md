# Performance

This page answers two related questions:

1. How large can an implementation be while `sdr-visualizer` still promises
   responsive output?
2. What does the report do when an implementation grows beyond the comfortable
   range?

The short answer is: reports through 10,000 components and 8,000 reference edges
are inside the published performance envelope. Larger reports are still valid,
but become best-effort and use display safeguards to avoid eagerly building an
unbounded browser DOM.

A **component** is one catalog entry: a metric, dimension, derived field,
segment, or calculated metric. A **reference edge** is one directed relationship
between two components that both exist in the implementation.

## Published performance budgets

These budgets are part of the stable
[`PRODUCT_CONTRACT.md`](PRODUCT_CONTRACT.md#stable-public-surfaces). The
visualizer must hit all four targets for the applicable tier:

| Implementation size | Build time | HTML output size | Initial render time | Filter/search latency |
|---------------------|------------|------------------|---------------------|----------------------|
| 100 components      | < 1 s      | < 500 KB         | < 200 ms            | < 50 ms              |
| 500 components      | < 3 s      | < 2 MB           | < 500 ms            | < 100 ms             |
| 1,000 components    | < 6 s      | < 4 MB           | < 1 s               | < 150 ms             |
| 10,000 components   | < 12 s     | < 8 MB           | < 2 s               | < 300 ms             |

All table boundaries are strict: a measurement equal to its limit fails.
HTML size is measured in UTF-8 bytes using decimal units (1 KB = 1,000 bytes;
1 MB = 1,000,000 bytes), so the four limits are 500,000, 2,000,000,
4,000,000, and 8,000,000 bytes. The comparison/trend allowance is 500,000
bytes, applied once.

The size of a trend also depends on how much changes between the snapshots,
because the report lists the ID of every added, removed and modified component.
Above 2,000 components, the size target of a trend covers up to 100,000 of these
IDs over all intervals. A trend with more is valid, but its file can be larger
than the target. In the most extreme synthetic case, 60 snapshots of 10,000
components that share no component, the file was 42 MB.

A report with optional [Workspace usage](WORKSPACE_USAGE.md) has one different
size limit. At the 100-component tier, its HTML limit is 2,000,000 bytes
instead of 500,000, the same as the 500-component tier. Every report holds the
parts of D3 that the graph uses and the report JavaScript, and these two files
alone use about 138,000 bytes. A synthetic 100-component report with 1,021,368
bytes of usage is about 1,208,000 bytes, so it fits. The normalized usage may be up to 3,145,728 bytes,
which leaves room for a result for each of 2,000 requested components. At the
two small tiers, a report reaches its HTML limit before that cap.
A report with usage and more than 2,000 components has a limit of 16,000,000 bytes.
The other limits are the same with or without usage. The build time and
browser targets in the table do not change.

The HTML writes each `<` as the six-byte escape `\u003c`, and the cap on the
normalized usage counts that character as one byte. The size check for a
report with usage therefore counts each `<` in the usage data as one byte too.
Project names or IDs with many `<` characters therefore do not put a report over
its HTML limit. The written file can then be larger than its
limit. The escape adds five bytes for each `<` in the usage data, which is at
most 15,728,640 bytes, so the written file is never more than that over its
limit. In a synthetic 100-component report the escape added 4,921,350 bytes.
The written file was about 6,165,000 bytes, which is 4,165,000 bytes over its
2,000,000-byte limit, and it was counted as about 1,244,000 bytes. That file rendered
in 79 ms in a local Chromium run, against the 200 ms target. This local
measurement is not a CI gate. A `<` in the snapshot's own text is counted as
written, as before.

In plain terms:

- **Build time** is how long Python takes to adapt the snapshot, analyze it,
  and generate the self-contained HTML report.
- **HTML output size** is the size of that one report file, including its data,
  CSS, JavaScript, and vendored D3 runtime.
- **Initial render time** is how long a real Chromium browser takes to open the
  file and show the catalog.
- **Filter/search latency** is the delay users feel after changing a catalog
  filter or search query.

The guarantees cover reports with at most 8,000 reference edges. A report above
that edge envelope remains valid, but graph rendering requires explicit opt-in
and the published size and latency budgets do not apply. The release corpus gate
reports an edge-envelope violation so maintainers can compare this boundary with
current production data before publishing.

## How to read the size boundaries

The thresholds describe different levels of support; they are not all hard
input limits.

| Report shape | What is promised | What the user sees |
|---|---|---|
| Up to 1,000 components and 8,000 edges | The applicable performance tier | At the default setting, the graph can initialize automatically. |
| 1,001–10,000 components and up to 8,000 edges | The 10,000-component performance tier | The catalog remains covered; the graph asks for explicit “Render anyway” confirmation by default. |
| More than 10,000 components | Valid output, without published speed or file-size guarantees | The CLI prints a warning. Bounded and lazy rendering still protect the initial view, and graph rendering remains opt-in by default. |
| More than 8,000 edges at any component count | Valid output, outside the published envelope | The graph asks for explicit confirmation before creating its SVG nodes and edges. |

There is no fixed component count at which an otherwise valid snapshot is
rejected. Hard input rejection is instead based on JSON structure: maximum
depth 100, maximum 1,000,000 nodes in a snapshot, and maximum 10,000 nodes in each
decoded segment definition, formula, tag value, or reference value. Crossing a
hard structure limit is invalid input, exits with code 3, and produces no report.
See [Integrity and resource bounds](PRODUCT_CONTRACT.md#integrity-and-resource-bounds).

This distinction matters: 1,000 is the default graph opt-in threshold, 10,000 is
the largest published performance tier, and the structural budgets are the hard
accept/reject limits.

## What happens when a view reaches its display limit

Optional [Workspace usage](WORKSPACE_USAGE.md) adds bounded evidence. Supplemented
HTML must fit the smallest containing tier (decimal UTF-8 byte limits: 2,000,000;
2,000,000; 4,000,000; 8,000,000), plus the existing 500,000-byte comparison/trend
allowance once. These limits hold up to 100, 500, 1,000 and 2,000 components. The
100-component limit differs from the table above, as described there. Above 2,000
components or 8,000 edges, supplemented HTML is capped at 16,000,000 bytes. The
speed targets hold up to 10,000 components and 8,000 edges, with or without usage.
Full JSON output with usage is capped at 16,000,000 bytes, and its normalized
usage branch at 3,145,728 bytes. The HTML size is counted as described under
[Published performance budgets](#published-performance-budgets), with each `<`
in the usage data as one byte. A report over its limit gets shorter project
lists, and shorter project names when that is not enough, and it says so. It is
refused only when it still does not fit. A supplied usage file over its own
limits is refused, and a report without usage has no hard size limit.

The local build budget includes usage validation and rendering. Optional network
collection has separate 600-second API and 120-second SDK-process deadlines,
plus bounded cleanup; the existing live exporter has its own 600-second limit.
These collection limits are not added browser latency or Adobe completeness
guarantees. Workspace project rows appear only on detail open, 50 per page.
The browser gate targets under 100 ms for first open and page replacement at
10,000 project occurrences, measuring script work plus forced layout. This is
an engineering responsiveness target, not an activity or freshness measure.

Display limits reduce browser work; they do not remove entries from the
embedded payload.

- **Catalog:** search and filters inspect the complete catalog, but only the
  first 1,000 matching rows render initially. A “Show all” action is available;
  choosing it may make a very large table slower.
- **Reference graph:** above 1,000 nodes by default, above a lower configured
  `--max-graph-nodes` value, or above 8,000 edges, the view shows a “Render
  anyway” placeholder. The flag changes the node threshold only; it does not
  remove the edge safeguard. After opt-in, the graph creates SVG for the full
  graph.
- **Large graph layout:** above 1,000 nodes, the force simulation trades some
  layout precision for cheaper ticks and faster settling. Above 200 nodes, only
  the 60 highest-in-degree labels show until the user zooms in or hovers.
- **Changes:** the complete comparison is filtered in memory, but rows appear
  in batches of 250 and no more than 1,000 matching changes render. Users refine
  the search to reach matches outside that display window.
- **Trend:** at most the 60 newest usable snapshots are retained, which yields
  at most 59 interval summaries. Older usable history is omitted with a warning.
  Changed component IDs appear only after an interval is opened, in batches of
  100 per added, removed, or modified group.
- **Anatomy:** the browser creates a segment or calculated-metric anatomy DOM
  when its detail panel opens. Structure validation bounds each decoded
  definition, but anatomy nodes are not separately paginated; an unusually
  large valid definition can still make that one detail panel expensive.

The catalog, Changes, and Trend views continue operating on the complete data
despite their presentation bounds. The graph opt-in is also a pause, not a data
truncation rule.

## What the performance evidence covers

The public budgets are the promise. The automated fixtures are repeatable,
representative evidence for that promise rather than an exhaustive sample of
every possible snapshot.

The fixtures cover ordinary and deeply nested segments, calculated metrics,
sparse graphs, a graph near the 8,000-edge boundary, a high-churn comparison,
and a 60-snapshot trend. Very long text fields or many individually large but
valid anatomy definitions can increase file size and memory use even when the
component count is unchanged. If a valid report inside the published component
and edge envelope misses a budget, that is a performance regression; outside
the envelope, the report is best-effort.

Input loading is not streaming: a snapshot is read and parsed in memory before
adaptation. The structural node limits are therefore not the same thing as a
file-byte or memory limit. In a local check, a synthetic snapshot with 881,000
nodes and 29,760 components needed about 250 MB. A trend compares two snapshots
at a time and does not keep the others in memory. A trend of 60 such snapshots
needed about 500 MB and one minute.

## How the budgets are enforced

Two CI gates cover all four budget columns.

### Python build and output gate

`scripts/perf_check.py` measures build time and HTML size at all four tiers:

- generated 100- and 500-component fixtures exercise the small tiers;
- bundled CJA (1,200 components) and AA (~900 components) fixtures exercise the
  1,000-component budget;
- a generated 2,004-component fixture and a generated 9,996-component snapshot
  with 7,944 edges exercise the 10,000-component budget;
- a comparison of two 9,996-component snapshots that share no component, and a
  trend of six of them with 99,960 changed IDs, get the same budget plus the size
  allowance;
- a deterministic graph case stays just inside the 8,000-edge envelope;
- a comparison runs the large CJA fixture against a mutated baseline, with a
  build budget of 1.5 times the 1,000-component tier and 0.5 MB of additional
  size allowance;
- a six-snapshot trend allows one second of build time per snapshot and 0.5 MB
  of additional size; and
- each of the five tier fixtures runs again with synthetic Workspace usage of
  10,000 projects. The gate compares the written file size with the usage
  HTML limit of its tier, without the `<` count described above. In the
  100-component case, each project name ends with 19 `<` characters, so the
  written file is about 1,860,000 bytes, close to 2,000,000 bytes. One more run
  requests 2,000 components at once and brings the usage close to its cap.

Build time is the median of three runs.

### Browser responsiveness gate

`scripts/perf_browser_check.py` opens generated reports in headless Chromium
through Playwright. It measures initial render time, cold and warm catalog
filtering, and the main-thread pause when the graph initializes. Every report
embeds the same JavaScript, so the browser compiles it once and reuses it. The
gate opens the first report once without timing it, so that one-time compile is
not charged only to whichever report happens to be measured first.

The browser gate exercises all declared size tiers and enforces a 700 ms graph
initialization cap, including a deterministic graph of roughly 1,000 nodes and
8,000 edges and one of 9,996 nodes and 7,944 edges. It also proves that:

- a high-churn comparison creates no Changes rows before the view is opened and
  materializes at most 250 rows per batch; and
- a 60-snapshot high-churn trend creates no interval summaries or changed-ID
  chips eagerly, emits at most 59 summaries when opened, and keeps the first
  expanded interval ID-bounded.

Run the browser gate locally with:

```bash
uv sync --group browser
uv run playwright install chromium
uv run python scripts/perf_browser_check.py
```

CI runs `perf_check.py` after `pytest` in the test job. On a pull request, the browser
gate runs in the `browser (chromium)` job after the browser functional tests, while
`browser (webkit)` runs the same tests on WebKit. The required check `browser-perf`
passes only when both jobs pass. The release workflow does all of this in one
`browser-perf` job. A regression
that exceeds any budget fails the build. `perf_check.py` fails when any tier
fixture is missing and prints a non-failing warning when an HTML size reaches
90% of its budget.

## What we measure

One representative Python-side run looks like this:

```text
[CJA-100] build time: 0.00s   (budget 1.0s, median of 3)
[CJA-100] HTML size : 0.23MB  (budget 0.5MB)
[CJA-500] build time: 0.01s   (budget 3.0s, median of 3)
[CJA-500] HTML size : 0.37MB  (budget 2MB)
[CJA] build time: 0.04s   (budget 6.0s, median of 3)
[CJA] HTML size : 0.61MB  (budget 4MB)
[AA] build time: 0.05s   (budget 6.0s, median of 3)
[AA] HTML size : 0.50MB  (budget 4MB)
[CJA-dense] build time: 0.19s   (budget 6.0s, median of 3)
[CJA-dense] HTML size : 1.22MB  (budget 4MB)
[CJA-compare] build time: 0.05s   (budget 9.0s, median of 3)
[CJA-compare] HTML size : 0.62MB  (budget 4.5MB)
[CJA-trend] build time: 0.18s   (budget 6.0s, median of 3, 6 snapshots)
[CJA-trend] HTML size : 0.62MB  (budget 4.5MB)
[CJA-XL] build time: 0.08s   (budget 12.0s, median of 3)
[CJA-XL] HTML size : 0.89MB  (budget 8MB)
[cja_snapshot_small-usage] build time: 0.44s   (budget 1.0s, median of 3)
[cja_snapshot_small-usage] HTML size : 1.86MB  (budget 2MB)
warning: [cja_snapshot_small-usage] HTML size at 92% of budget
[cja_snapshot_medium-usage] build time: 0.43s   (budget 3.0s, median of 3)
[cja_snapshot_medium-usage] HTML size : 0.86MB  (budget 2MB)
[cja_snapshot_large-usage] build time: 0.53s   (budget 6.0s, median of 3)
[cja_snapshot_large-usage] HTML size : 1.10MB  (budget 4MB)
[aa_snapshot_large-usage] build time: 0.50s   (budget 6.0s, median of 3)
[aa_snapshot_large-usage] HTML size : 0.99MB  (budget 4MB)
[cja_snapshot_xl-usage] build time: 0.37s   (budget 12.0s, median of 3)
[cja_snapshot_xl-usage] HTML size : 1.38MB  (budget 8MB)
[CJA-usage-repeated] build time: 0.29s   (budget 6.0s, median of 3)
[CJA-usage-repeated] HTML size : 1.41MB  (budget 4MB)
[CJA-XL-usage-every-component] build time: 0.58s   (budget 12.0s, median of 3)
[CJA-XL-usage-every-component] HTML size : 3.57MB  (budget 8MB)
OK: all budgets met
```

Exact timings vary by machine; the budgets, rather than the sample numbers, are
the contract. The bundled CJA fixture deliberately carries 1,200 components and
is measured against the 1,000-component budget. That gives CI early warning
before regressions approach the upper 10,000-component tier.

## Where the speed comes from

- **Python prepares browser-ready data.** Reference edges, in/out degree,
  anatomy trees, comparison fields, trend aggregates, and sortable timestamps
  are computed before the HTML is written. The browser does not repeat that
  analysis.
- **The browser indexes once.** At load, it prepares lowercase search text and
  sort keys in one pass. It caches each row's HTML and only sorts again when the
  sort choice changes. Normal search input therefore needs one filtered pass
  over already-prepared strings.
- **The DOM stays bounded.** Catalog rows, Changes rows, Trend intervals, and
  changed-ID chips use caps, lazy initialization, or batches so opening the
  report does not create every possible element at once.
- **The payload avoids duplicates.** Empty fields are omitted, while graph node
  and degree data are derived from catalog entries rather than shipped twice.
  This keeps the embedded JSON smaller and faster to parse.
- **Graph work starts only when requested.** D3 initializes on first entry to
  the graph view. Its synchronous warm-up stops when the layout is nearly
  settled or after 150 ms, then unfinished work continues asynchronously, one
  tick per animation frame. After a slow frame it runs the ticks it missed before
  it paints, except during a drag. The order of the ticks and the final layout stay
  the same.
- **Large graphs spend less on precision.** Above 1,000 nodes, the simulation
  uses a coarser Barnes-Hut approximation and faster alpha decay. Labels are
  also limited until zoom or hover.
- **Painting is coalesced by frame.** Graph hover and filter changes update
  visibility in one pass and schedule painting through `requestAnimationFrame`,
  avoiding a full repaint for every rapid pointer event.

These choices favor a fast catalog-first experience while still making richer
views available on demand.
