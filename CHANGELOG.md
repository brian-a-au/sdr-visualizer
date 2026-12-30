# Changelog

All notable changes to `sdr-visualizer` will be documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.11.0] - 2026-12-30

### Changed

- The published speed and size targets now cover reports of up to 20,000 components
  and 8,000 reference edges: a build under 12 seconds, a file under 16 MB, a first
  display under 2 seconds and a search under 300 ms. The targets for smaller reports
  stay the same.
- The warning about a very large report now starts above 20,000 components, not at
  10,001.
- A graph of more than 5,000 nodes appears sooner. The report now shows the
  components first and arranges them after that, so you see more of the movement. The
  final layout is the same.

### Fixed

- The Workspace usage guide now says that the extra 500,000 bytes for a comparison or
  a trend do not apply to a report with usage above 2,000 components or 8,000 edges.
- A click on a node of the graph no longer starts the layout again. At 20,000 nodes
  it kept the page busy for more than 5 seconds. A drag still starts it.
- A click on a node of the graph now opens its details also when the pointer moves up
  to 4 pixels during the click. Before, one pixel was enough to lose the click.
- A report with Workspace usage that is over its size limit is no longer refused in
  these cases, where shorter project lists or names make it fit:
  - only the `--json` file is over its limit;
  - the HTML and the `--json` file are both over their limits;
  - many components have very short project lists.
- The project lists of such a report keep more projects, e.g., two for each component
  where one was left. Before, the run estimated the size, and the estimate did not
  fit the `--json` file, which is indented and writes `é` as `\u00e9`. The run now
  counts the exact size of each length, and measures the version that it uses.
- A run that is over its limit no longer stops with an error when a project has no
  name, or when a supplied usage file has a limitation that only looks like the note
  of a shortened list.
- A replay that cuts long project names in its report now prints the warning also when
  the supplied usage file already had cut names.

## [1.10.1] - 2026-12-29

### Changed

- The README is shorter, and the CJA lineage command comes right after the first
  report. The details of the live modes, the report views and the color packs are in
  the new [catalog guide](docs/CATALOG.md).
- Workspace usage collection now uses `cjapy` 0.3.2.post1 and `aanalytics2`
  0.5.7.post1. You can install its extras in the same environment as `cja_auto_sdr`
  3.19.1 and `aa_auto_sdr` 1.29.2, which need these versions or newer ones. Saved usage
  files still open. The `workspace-aa` extra now installs about half as many packages.
- The newest tested exporter versions are now `cja_auto_sdr` 3.19.1 and `aa_auto_sdr`
  1.29.2, for snapshots and for `cja-lineage --live`.

### Fixed

- The Changes and Trend views no longer show a CJA calculated metric as modified when
  only the wording of its formula differs. `cja_auto_sdr` 3.19.1 words some formulas
  differently, e.g., `Multiplication of metrics` is now `revenue / orders x 100`. A
  comparison with an older snapshot showed each of them as an edit.
- The same views no longer show a CJA segment as modified when only its nesting depth
  differs and its definition is the same. Since 3.19.0, `cja_auto_sdr` counts one level
  more in some segments, e.g., in one with a date range.
- The documents now agree with the code again. The main corrections are:
  - The lineage guide says that `--binary` refuses a symbolic link, which is what
    `uv tool install` puts on your `PATH`, and how to find the program file.
  - The README names the References filter as the report does, and says that the
    graph opens with the connected components only.
  - The list of stable options in the README has the Workspace usage options, which
    the product contract already covered.
  - The payload page shows `data_type`, `attribution_model` and `allocation` with
    values that a report can hold.

## [1.10.0] - 2026-12-29

### Added

- The project site now also has examples of the
  [Changes view](https://brian-a-au.github.io/sdr-visualizer/cja-changes.html),
  the [Trend view](https://brian-a-au.github.io/sdr-visualizer/cja-trend.html) and the
  [CJA lineage report](https://brian-a-au.github.io/sdr-visualizer/cja-lineage.html),
  so you can try them in the browser without installing the tool.

### Changed

- An empty value for `--at`, `--dataview` or `--rsid`, e.g., from a shell variable that
  is not set, now stops the run with exit code 3. Before, the option was ignored, and
  the run could use another snapshot than the one you asked for.

### Fixed

- A live run now checks the output paths and the `--compare-to` file before it starts
  the exporter. Before, it found a folder in place of a file, or a baseline that it
  could not read, only after the export, and the exported data was lost.
- A snapshot path or `--compare-to` path that is too long for the system, or in a
  folder that you cannot open, now gives the usual "not found" message and exit code 3.
  On Python 3.11 to 3.13 it ended with "unexpected error" and exit code 1.
- An ID, name, type, owner, tool version or classification name that is a list, an
  object, `true` or NaN is now a missing value, as in sdr-grader. Before, the report
  showed it as Python text, e.g., `{'x': 1}`. A name then falls back to the ID. A
  snapshot in which a component or the data view or report suite has no other ID is now
  refused with exit code 3.
- Saved Workspace usage can now be replayed with options that leave less room in the
  report, e.g., without the `--compare-to` of the collection. The replay shortens the
  project lists in its report and prints a warning, as a collection does. Before, it
  stopped with exit code 3. The saved file is not changed.
- A collection for up to 2,000 components is no longer refused when the project names
  are very long. The report then shows shortened names, and says so.
- Anatomy now shows a plain number in a formula as that number. Before, it showed
  "Unrecognized".
- The lineage command now refuses a discovery file that has the same key twice in one
  object, as the catalog command does. Before, it used the last one without a message.
- A printed catalog now keeps its Owner column and shows whole descriptions.
- The "0" in the Used by column and the coverage text of a dark lineage report are now
  easier to read.

## [1.9.1] - 2026-12-25

### Changed

- Large reports now build faster. On synthetic files, a 43 MB CJA lineage discovery
  builds about 4 times as fast and with less memory, a `--trend` over snapshots of
  10,000 components about 1.5 times as fast, and a `--compare-to` at that size about
  1.4 times as fast. A small report gains little, because the start of Python takes
  most of its time. The report data, messages, limits and exit codes stay the same.
- The catalog table keeps the rows that still match when a filter changes. A search
  that changes few of the rows on screen now takes about 10 ms of browser work, and
  it took about 100 ms before.
- The graph of a large report settles sooner, e.g., in about half the time for 1,000
  nodes and 7,900 edges. The final layout stays the same.
- The motion of a lineage diagram stops while the diagram is out of view, so the page
  no longer keeps the browser busy while you read the details below it.
- The newest tested exporter versions are now `cja_auto_sdr` 3.18.0 and `aa_auto_sdr`
  1.29.1, for snapshots and for `cja-lineage --live`.

### Fixed

- Messages on the terminal now show a control character in a filename or an option as
  its escape, e.g., `\u001B`. Before, such a name could change the colors of the
  terminal or add a line that looks like a message of the tool. Data view IDs were
  already shown this way. A character that nobody can see, e.g., a mark that turns the
  direction of the text, is shown the same way. Reports and exit codes stay the same.

## [1.9.0] - 2026-12-23

This release says what a CJA export could not fetch, and it corrects owner names,
AA calculated metrics and the choice of a snapshot in a folder. The published
payload schema has one new optional field, `meta.not_fetched`. No limit and no
credential changes.

- **`--compare-to` and `--trend` can now refuse or skip an export that they read
  before.** This happens only when `cja_auto_sdr` could not fetch the metrics or the
  dimensions.
- **A folder can now give another snapshot** when filenames have a time after a space.

### Fixed

- A time that follows the date after a space in a filename, e.g.,
  `snapshot_2026-04-25 18-30-00.json`, now counts. Before, the time was dropped with
  no message, so a folder with several snapshots of one day could give the wrong
  one, and a trend could show them in the wrong order.
- An AA calculated metric that names another one as `metrics/<id>` is now linked to
  it in the graph, in "Used by" and in its details. `aa_auto_sdr` keeps the ID as the
  formula has it, with or without `metrics/`.
- An AA calculated metric now shows the attribution model that its formula holds as
  `allocation-model`, as a CJA one does.
- A CJA export in which `cja_auto_sdr` could not fetch the segments, the calculated
  metrics or the derived fields now opens. Before, the run stopped with "segment
  record is missing 'segment_id'".
- When `cja_auto_sdr` could not fetch a kind of component, the report and a warning
  now say so, and the payload has it in `meta.not_fetched`. `--compare-to` refuses
  such an export and `--trend` skips it, with the reason. Before, an export without
  its metrics or dimensions, which `--allow-partial` can write, showed all of them
  as removed.
- The owner of a CJA metric or dimension now shows as a name when the export holds
  the owner object as text, which `cja_auto_sdr` does unless it runs with
  `--json-typed`. Before, the report showed that text, e.g.,
  `{"id": 7, "name": "A. Person"}`.
- An owner object with a name such as "N/A" or "null" now shows its next filled
  field, e.g., the email address, as `cja_auto_sdr` does. Before, the report showed
  "N/A" as the owner.

## [1.8.1] - 2026-12-23

This release fixes Workspace usage collection, AA segment links and the zoom of
the reference graph, and makes a collection and a trend faster. No limit, schema,
exit code or credential changes.

### Changed

- A Workspace usage collection is faster. It keeps one connection to Adobe open
  in place of a new one for each request, and it checks each project definition
  fewer times. In a synthetic test with 1,000 projects, the checks took 8 seconds
  of processor time in place of 59.
- The check of a snapshot's structure is faster. A trend of 60 synthetic snapshots
  with 10,000 components takes 10% to 16% less time. The limits are the same.

### Fixed

- A Workspace usage collection sends a request once more after a dropped
  connection or a timeout. Before, one such error while it listed the projects
  lost every project that was not listed yet.
- A Workspace usage collection with close to 64 MiB of project definitions is no
  longer discarded. Before, the matching could reject the full set together with
  the list of components, and the run stopped with exit code 3.
- A Workspace usage collection that leaves out projects now prints a warning. It
  names the limit of 1,000 projects or the limit on the size of the definitions.
  Before, an account with more than 1,000 projects got no message on the terminal.
- The limits in the report name the right reason. One project that Adobe does not
  show no longer adds "index traversal was incomplete", and a full collection no
  longer says that it was interrupted.
- An AA calculated metric or segment that names a segment by `segment_id` is now
  linked to it in the graph, in "Used by" and in its details. Before, only
  Anatomy had the link, and the segment could show "Used by 0". When such a part
  also has a name, `segment_id` is now the ID in Anatomy too.
- The reference graph of a large report can now be zoomed out until every
  component is in view. Before, the zoom stopped too early above about 1,000
  components, and with 10,000 components a third of the connected ones were
  always outside the view. Far out, the symbols and the lines now stay large
  enough to see.

## [1.8.0] - 2026-12-22

This release raises published limits: the projects that a Workspace usage
collection reads, the size of a snapshot, and the number of components that the
speed and size targets cover. Every snapshot and usage file that 1.7.1 accepts is
still accepted. Exit codes keep their meaning, and color packs and credentials do
not change.

### Changed

- Workspace usage collection reads up to 1,000 projects. Before, it stopped at 200
  and left out the rest. The other limits of a collection went up with it: 600
  seconds, 1,280 requests and 160 MiB for the requests to Adobe, and 120 seconds
  for the matching. The published JSON schemas have the new maximum counts. A
  usage file with more than 200 projects or 256 requests cannot be replayed with
  1.7.1 or earlier.
- A collection prints a line before it starts, which says how long it can take.
- A snapshot may hold up to 1,000,000 JSON values. Before, a file with more than
  250,000 was rejected. sdr-grader has the same limit. The limits on nesting and
  on each segment and formula are the same as before.
- `--trend` needs much less memory and is faster, because it no longer keeps every
  snapshot. A trend of 60 synthetic snapshots with 6,600 components used 132 MB in
  place of 1,240 MB. The report is the same.
- The published speed and size targets now cover reports of up to 10,000
  components. Before, they stopped at 2,000. The numbers are the same: a build
  under 12 seconds, a file under 8 MB, a first display under 2 seconds and a
  search under 300 ms. For a trend above 2,000 components, the size target covers
  up to 100,000 changed component IDs.
- The warning about a very large report now starts above 10,000 components, not at
  5,000.

## [1.7.1] - 2026-12-22

### Changed

- Tested with `cja_auto_sdr` 3.17.0. A CJA snapshot now states the version of the
  exporter that made it, so version 1.7.0 prints a "newer than tested" warning for
  a snapshot from 3.17.0. This version does not.

## [1.7.0] - 2026-12-22

### Changed

- A CJA calculated metric that counts the distinct values of a dimension is now
  linked to that dimension in the graph, in "Used by" and in its details. This
  needs a snapshot from `cja_auto_sdr` 3.16.0 or later.
- Tested with `cja_auto_sdr` 3.16.0 and `aa_auto_sdr` 1.28.0, so these versions do
  not print the "newer than tested" warning.

## [1.6.0] - 2026-12-21

This release raises one published limit, for lineage files, and adds one optional
list to the embedded data. Exit codes keep their meaning, and color packs and
credentials do not change.

### Changed

- Every catalog report is about 213,000 bytes smaller, because it holds only the
  parts of D3 that the graph uses. A report with 100 components is about half its
  former size. The graph works as before.
- Segments and calculated metrics now show their tags, and you can search for
  them. Before, the Tags column was empty for both. Changes and Trend report an
  edit to these tags. The embedded data and `--json` have the new optional list
  `tags` for the two types.
- `cja-lineage` accepts discovery files with up to 3,000,000 JSON values. Before,
  a file stopped at 250,000 values, which a real file can reach at about 10 MB.
  The 64 MiB file limit is unchanged.

### Fixed

- One data view, Connection or dataset name with a tab, a line break or a text
  direction mark no longer rejects the whole lineage file. The report shows the
  name without these characters. A Connection without a name now keeps its
  datasets instead of rejecting the file.
- A signal during the write no longer leaves a hidden temporary copy of the report
  next to it. A live run or a Workspace usage run that is stopped after the export
  now also returns exit code 1.
- The warning about duplicate component IDs shows control characters as text, so
  an ID cannot change the terminal display.
- With a snapshot file, `--at` and a `--compare-to` folder, the message now says
  that `--at` is used for the baseline. Before, it said that it was ignored.
- Long IDs now also wrap in Anatomy, Trend and Changes. Before, the details of a
  calculated metric could scroll sideways, and Trend was too wide for a phone.
- A link that you copy from the Metric or Dimension row of a CJA derived field now
  opens that row, not the derived-field entry with the same ID.
- Closing the details returns to the row that opened them, also when the row was
  opened while a search was still running.
- Choosing a Connection role in the lineage report keeps the zoom, the position
  and a paused animation.
- A CJA calculated metric now shows its attribution model, container and lookback
  window, in its details and next to each metric in Anatomy. Before, Attribution
  and Allocation were always empty for a snapshot from `cja_auto_sdr`. Changes
  and Trend now report an edit to these settings.
- Anatomy now shows sequential segments step by step, and every function of a
  calculated metric with its metrics and settings, e.g., `if` or a running total.
  Before, these parts showed only "Unrecognized", and their components were
  missing. A distinct count now names its dimension.
- A Workspace usage collection with more than 10,000 matches, or with more data
  than the usage file or the report can hold, is no longer discarded. The longest
  project lists are shortened to fit, each shortened component states its full
  count, and the run prints a warning.
- Workspace usage matching checks more components before its time limit. It no
  longer searches every project for a component that the project does not name.
  In a test with 2,000 components and 200 projects, it used 1.5 seconds of
  processor time instead of 10.8.
- An owner that the export holds as an object now shows as the owner's name. Before,
  the catalog showed the object as Python text.
- The graph draws a CJA derived field once. Before, the field's Metric or
  Dimension row was a second node, always without connections. The node count and
  the limit for drawing the graph no longer count it twice.
- One dataset without an ID, which `cja_auto_sdr` writes as `N/A`, no longer
  rejects the whole lineage file. The report leaves that dataset out and says
  that some dataset details are unavailable.

## [1.5.0] - 2026-12-21

This release raises one published limit and changes one list in the embedded
data, both for Workspace usage. Exit codes keep their meaning, and color packs and
credentials do not change.

### Changed

- Workspace usage now works for catalogs of up to 2,000 components. Before, a
  collection for every component failed at about 950 components, because the
  usage data in the report was limited to 1,048,576 bytes. That limit is now
  3,145,728 bytes. The limits on the usage file and on the report are unchanged.
- The `workspace_usage.display` list in the embedded data and `--json` output
  holds only the components that the collection requested. A component without a
  row was not included. The report shows the same text for it as before.
- Tested with `cja_auto_sdr` 3.15.1 and `aa_auto_sdr` 1.27.1, so these versions no
  longer print the "newer than tested" warning.

### Fixed

- A failed write no longer damages an existing report. The HTML and `--json`
  files are now replaced only when the new content is complete, and a `--title`
  that is not valid Unicode text is rejected with exit code 3.
- An empty value for `--output`, `--json` or `--compare-to`, such as an unset
  shell variable, is now an error instead of being ignored.
- With `--dataview` or `--rsid`, a missing baseline, a missing output folder or
  clashing output paths are reported before the live export starts.
- Runs with Workspace usage keep a symlinked output and update the file it
  names. Workspace usage replay no longer needs a flag that Windows lacks.
- Stopping a live run with SIGTERM, SIGHUP or Ctrl-C now also stops the exporter
  it started and removes the temporary snapshot, for `sdr-visualizer` and
  `cja-lineage --live`. The exit code is 1 and nothing is written.
- An exporter log line that is not valid UTF-8 no longer rejects a good snapshot.
- `cja-lineage` accepts a Connection named "NA". Before, that name was read as a
  missing value and the whole file was rejected.
- Directory mode and `--at` read filename times without separators, such as
  `T091400`. Between files with the same time, the last name wins, as in
  `--trend`.
- Empty owner, data type and data view name cells no longer show as "nan".
- Workspace usage collection no longer discards everything when about 200
  ordinary projects together hold more than 250,000 JSON values. That limit
  holds for each API response, as documented.
- Collection stops asking for projects when Adobe keeps limiting the rate, and
  waits before its one retry. Before, it could send up to 226 more requests.
- Component IDs with characters such as `(` or `.` are matched as plain text.
- One project with an unusable name no longer stops the project index.

## [1.4.2] - 2026-12-21

No exit code, payload shape, color pack or credential changes in this release.

### Fixed

- In the CJA lineage report, choosing a Connection role no longer hides the
  matching relationships that are drawn as straight lines. The highlight now
  uses line weight and opacity instead of a glow, which also made zoom and pan
  in the full topology take seconds in WebKit.
- A CJA lineage report in dark mode now prints dark text on a light page, and
  the printed page includes every Connection card and list row that the report
  shows, instead of cutting them off at the scroll area.
- While the lineage diagram has focus, the browser's own shortcuts work again,
  such as Cmd or Ctrl with `+`, `-` or `0`, and Alt with the left arrow key.
- Long names without spaces no longer make the lineage report scroll sideways on
  narrow screens.
- The catalog's detail panel now starts each component at its name, instead of
  at the scroll position of the component before it.
- The Metric or Dimension row of a CJA derived field now opens its own details,
  instead of the derived-field entry that has the same ID.
- "Show all" in the catalog moves keyboard focus to the first added row, and
  switching between views starts the new view at its top.
- Changes headings count every matching change, not only the rows on screen.
- Long IDs wrap in the detail panel.
- Changes and Trend no longer report CJA derived fields as removed when only one
  of the snapshots includes the derived-field inventory. An edit to the Metric or
  Dimension row of a derived field is now reported.
- Anatomy shows an `exclude` segment container as an exclusion, where it was
  shown as an include. It also keeps the metric of functions such as `median`,
  and names every segment inside a formula.

## [1.4.1] - 2026-12-20

No exit code, payload, color pack or credential changes in this release.

### Changed

- The HTML report works better from the keyboard. Sortable catalog headers
  are buttons and the sorted one carries `aria-sort`. Each component name is a
  button that opens the detail panel, which takes focus on open and returns it
  on close. The panel is a modal dialog: while it is open the page behind it
  is `inert`, and when it is closed focus leaves the panel before the panel
  becomes hidden and `inert`. The type filter chips can now be
  reached with Tab; before, their checkboxes were hidden with `display: none`.
  The active view button carries `aria-current="page"`.
- On screens 720px wide or less, catalog rows show as stacked cards with the
  sortable headers kept as a sort bar, and nothing scrolls sideways. The search
  fields, the Changes summary and the Changes rows stack instead of squeezing,
  the "Showing 1000 of N rows" note stays centered,
  and the header and footer drop their dot separators. Long unbroken names and
  IDs wrap. These rules apply to screens only, so printing keeps the full
  table. In print, only the active sort arrow shows, and the reference note
  panel uses the print border color.
- Report layout polish: the tab bar and footer rules line up with the content
  column, header cells such as "Used by" keep the shared header style, every
  sortable header shows a sort indicator, the count strip shows the type dots,
  empty Tags cells show a dash, counts use tabular numerals, and the note on
  reference counts sits in a light panel. Payload, colors and color packs are
  unchanged.
- The repository now follows version 1 of the Dependabot standard. The `uv`
  updates run on Monday with a wait of 4 days, in the groups
  `dev-minor-and-patch` (`ruff`, `pytest`, `pytest-cov`, `pytest-xdist`,
  `hypothesis`) and `runtime-minor-and-patch`. GitHub Actions updates run on
  Wednesday with a wait of 7 days, in `actions-minor-and-patch`. The commit
  prefixes are `build` and `ci`. The review script is now the shared copy, and
  it merges a trusted tool with no person for minor and patch updates, while a
  test checks its hash. The auto-merge workflow runs only for `dependabot/uv/`
  branches and sets `concurrency` on the job. `check_workflow_policy.py` and
  `docs/DEPENDABOT_AUTOMATION.md` describe the new rules.
- The release workflow now builds the package in a job that installs no
  development package. The new `gates` job runs the version, tag and changelog
  gates, the lint, the tests with coverage and the performance gate. The
  `build` job installs only the new `build` group of `uv.lock`, which holds
  `hatchling`, runs `uv build --no-build-isolation`, writes `SHA256SUMS` and
  uploads the files. It does not use the `setup-uv` cache. A new `check-dist`
  job verifies the digests and then runs the README link check, the installed
  artifact smoke check and the Workspace collection check. `publish` needs
  `browser-perf`, `gates`, `build` and `check-dist`. The built wheel and source
  package hold the same files as before. The `build` job gives the hash of
  `SHA256SUMS` as an output, and `publish` and `github-release` compare the file
  they download with it before they check the digests. They fail when the
  output is empty or when `dist/packages` holds a file that `SHA256SUMS` does not
  list. Every job except these two has only `contents: read`. `check-dist` installs
  only the new `release-check` group and the `browser` group, not the `dev`
  group. `check_workflow_policy.py` enforces these rules.

## [1.4.0] - 2026-12-08

This release matches sdr-grader 1.9.0. No exit code changes in this release.
The credential lookup chooses the same source and the same values as before.

### Added

- Two new release gates run in the `build` job of `release.yml` before the
  upload, on a tag push and on a dry run. The first, `release_gates.py
  versions`, runs before the build. It checks that `pyproject.toml`,
  `src/sdr_visualizer/__init__.py`, `uv.lock`, the `tool_version` of
  `known-differences.json` and every version that each HTML file under
  `examples/` states all hold the same version. In an example it reads the
  "Generated by sdr-visualizer" footer, which each example must have, and
  each `visualizer_version` in the embedded payload. A new example is covered
  with no code change. The `version-sync` pull request check now runs this
  same gate, so it also covers `known-differences.json` and the examples,
  which it did not check before. The second, `release_gates.py
  readme-links`, runs on the built wheel and source package. It fails when
  their long description has a relative link or a relative image, because
  PyPI shows that text with no repository base URL. Each target must be an
  `https://`, `http://` or `mailto:` URL, or an in-page anchor. It reads the
  text as CommonMark with `markdown-it-py`, now in the `dev` group, so code
  blocks, code spans and escaped brackets hold no link. The check fetches no
  URL. The `lint` pull request check builds the package and runs this same
  check. The workflow policy check fails when either gate is missing, is out
  of order, or does not block on failure. `docs/RELEASING.md` lists both
  gates. The README needed no change. Nothing that a user of the tool sees
  changes.

### Changed

- The tested-through generator markers move to `cja_auto_sdr` 3.15.0 and
  `aa_auto_sdr` 1.27.0, as in sdr-grader #218. Before this change, every
  `--rsid` run with the current `aa_auto_sdr` printed a warning that the
  generator was newer than the tested version. The `cja-lineage --live`
  marker also moves to `cja_auto_sdr` 3.15.0, after a read-only live lineage
  run with the released 3.15.0.
- Given a diff snapshot that `aa_auto_sdr` or `cja_auto_sdr` writes with
  `--snapshot`, sdr-visualizer now says what the file is and names the SDR JSON
  file that the generator writes with `--format json`. Before this change it
  said only that it could not detect the platform, or with `--platform` it
  failed on a missing key. It reads only top-level keys and echoes no value
  from the file. This mirrors sdr-grader #208.
- The AA adapter now marks each component that Adobe ships, and that a
  customer cannot rename, with `platform_specific["aa_builtin"]`, as
  sdr-grader #207 does. A numbered custom slot such as `evar12`, `prop4`,
  `entryprop4`, `evar12instances` or `event3` is not built in. The key is
  adapter working data and does not change a report.
- The message for a failed generator run and the warning for too many lines
  now use sdr-grader's wording (#215): "The error output of {tool} is hidden,
  except its notice and error lines" and "{tool} printed more notice and error
  lines; N not shown".
- In the `--dataview` and `--rsid` modes, sdr-visualizer now shows the
  generator's credential notice lines and error lines on its own stderr, on
  success, on failure and on timeout. The lines it shows have one of three
  forms: `Notice [code]: message`, `notice: message` and `Error [code]:
  message`. `code` holds lower case letters, digits and underscores. Every
  other line of the generator's stderr stays hidden, because it can quote
  implementation names and owners. The Adobe credentials standard keeps every
  part of the secret out of these lines. Each line is shown once, its terminal
  control characters are removed, a line is cut at 2,000 characters, and at
  most 20 lines are shown. Before this change, a run whose credential lookup
  failed said only that the generator exited with an error. The message for a
  failed run now says that the notice lines and error lines are shown. With
  `LOG_FORMAT=json` in the environment, `cja_auto_sdr` writes a JSON log record
  in place of the line, and sdr-visualizer does not show it.
- The signed release tag now publishes the release with no manual approval of
  the `pypi` environment. The owner's go comes before the tag. New gates in
  `release.yml` run before the upload: the tag must be an annotated tag whose
  signature GitHub verifies, it must point at a commit on `main`, and
  `CHANGELOG.md` must have a section for the version. The upload job now needs
  the browser and performance job as well as the build job. A new job,
  `verify-publication`, checks after the upload that PyPI and the GitHub
  release hold exactly the built files, and that PyPI holds a provenance
  attestation for each file. The build asks for 90 days of artifact
  retention. `docs/RELEASING.md` and the record templates no longer ask for an
  approval of the `pypi` environment, and the full tier now has three
  decisions in place of four. Nothing that a user of the tool sees changes.
- `docs/RELEASING.md` and `AGENTS.md` now say who may push the release tag. The
  owner pushes it. An agent may carry out the release steps, the tag push
  included, only when the owner asks for that version in the session. An
  unattended run never publishes. `docs/RELEASING.md` also names the two tag
  rulesets. "Protect release tags" blocks deleting, force pushing and updating
  a `v*` tag and has no bypass. "Restrict release tag creation to owner" lets
  only the owner's account create a `v*` tag.

## [1.3.4] - 2026-11-30

No exit code changes in this release. The credential lookup chooses the same
source and the same values as before.

### Added

- A release check, `scripts/workspace_collection_smoke.py`, installs the built
  wheel into a fresh environment once for each optional extra and once with
  all extras. Each environment runs a Workspace usage collection from the
  installed wheel against a local stub of Adobe. The stub blocks every network
  connection, so no request leaves the machine. The check fails when a
  collection makes no request or reports a failed lookup. The release workflow
  runs it after the installed-artifact smoke check, and `docs/RELEASING.md`
  lists it. The 1.3.3 release check rendered a fixture only, so it could not
  find the fault below.

### Changed

- The warning for a failed Workspace lookup now names the failure category
  and the number of requests, e.g., `Workspace lookup failed
  (collection_error, 0 requests); retaining available evidence`. A count of 0
  means that no request was made. The run still exits 0 and writes the
  evidence, as before.
- The copied cases of the Adobe credentials standard now come from commit
  `ba04324`. Only the codes file changed. It adds four notice codes that this
  tool does not print. The output of the tool does not change.

### Notes

- Releases 1.3.2 and 1.3.3 loosened a published size budget, although each
  had only a new patch version. `docs/PRODUCT_CONTRACT.md` says that
  loosening a published performance budget is a breaking change. The two
  changes are these:
  - 1.3.2 raised the limit for a report with Workspace usage for a snapshot of
    100 components or fewer from 500,000 to 2,000,000 bytes. With a comparison
    or trend, that limit went from 1,000,000 to 2,500,000 bytes.
  - 1.3.3 counts each `<` in the usage data as one byte in the HTML size
    check, while the file writes it as six bytes. A written file can
    therefore be up to 5,242,880 bytes over its limit.

  Both changes only let more reports through, and neither refuses a report
  that passed before. The entries for 1.3.2 and 1.3.3 below are left as
  released.
- The 1.3.0 entry says that a collection run prints the notice
  `profile_variable_not_used` when `AA_PROFILE` or `CJA_PROFILE` is set. That
  is not exact. The run checks only the variable of its own platform. That is
  `CJA_PROFILE` for a CJA run and `AA_PROFILE` for an AA run, as the Workspace
  usage guide says. Only that variable could change the credential in a later
  release. The behavior does not change, and a test now covers it.
- `known-differences.json` now says in its L2.4 entry that a bad credential
  file gives no `file_unreadable` code. This covers a `--workspace-usage-config`
  file that does not exist, is not valid JSON or does not hold one JSON object,
  and a profile file that is not valid JSON or does not hold one JSON object.
  The run stops with exit 3, as before, but the error has no code and does not
  name the file. Rule L2.4 asks every command that looks up a credential to
  report this code. No release is planned for it.
- `docs/RELEASING.md` now sorts each release into one of three tiers: the
  patch tier, the minor tier or the full tier. The version number does not set
  the tier. A short test at the top of the checklist gives the tier, and a
  table shows what each tier needs. The full tier keeps every rule that
  applied to every release before. A patch tier release needs the release
  workflow, the digest check after publication and a short record. A minor
  tier release also needs the checks whose triggers its changes touch. A
  release that loosens a published budget or contract is in the full tier, or
  its record names the conflict. Each release has a record, and the record of
  the previous release must exist before the next tag. New record templates
  for the patch and minor tiers are in `docs/`. The tiers do not change the
  release workflow.

### Fixed

- `--collect-workspace-usage` now works when the `workspace-aa` extra is
  installed. `aanalytics2` 0.5.6 installs the old PyPI package `pathlib` 1.0.1
  as a file named `pathlib.py` in site-packages. The collection worker put
  site-packages before the standard library, so it loaded that file in place
  of the standard `pathlib` and stopped at once. The run made no request,
  printed "Workspace lookup failed" and wrote empty evidence. This happened
  with any installed copy that had the AA extra, for a CJA or an AA
  collection. Both workers now start with the standard library first on their
  import path, then the package folder, then site-packages. The worker still
  gets only the fixed list of environment variables, still has no home folder
  and still never loads a module from the working folder.

## [1.3.3] - 2026-11-30

### Changed

- When `--collect-workspace-usage` has collected usage and the finished HTML
  or JSON report is then over its size limit, the run now writes the usage
  sidecar and prints its path. Before, it wrote no file, so a collection that
  took minutes was lost. The run still stops with exit 3 and writes no report.
  If the write of the sidecar fails, the run stops with exit 1. A sidecar from
  a live run with `--dataview` or `--rsid` cannot be replayed, as before,
  because the raw snapshot is not saved.
  A replay with `--workspace-usage` that is over the limit writes no file, as
  before. A run whose normalized usage is over its own 1,048,576-byte cap also
  writes no file, as before.

### Fixed

- A report with Workspace usage is no longer refused for its size because
  project names or IDs hold many `<` characters. The HTML writes each `<` as
  the six-byte escape `\u003c`, while the 1,048,576-byte usage cap counts it as
  one byte. Usage that was within its cap could therefore put the HTML over
  its limit, and the run stopped with exit 3. The HTML size check now counts
  each `<` in the usage data as one byte, as the cap does. The limits
  themselves do not change, and a `<` in the snapshot's own text is counted as
  written, as before. The escape adds five bytes for each `<` in the usage
  data, so the written file can be up to 5,242,880 bytes over its limit. No
  report that passed before is refused now.

## [1.3.2] - 2026-11-29

### Added

- A test sends a repeated component ID that holds a newline and an escape
  character through the Workspace usage refusal message. It checks that the
  message shows each control character as a visible escape.

### Changed

- The `tool_version` in `known-differences.json` now names the current
  release. A test checks that it matches the version in `pyproject.toml`, and
  the release steps in `AGENTS.md` now list it with the other files that the
  release commit updates.

### Fixed

- A report with Workspace usage for a snapshot of 100 components or fewer may
  now be up to 2,000,000 bytes, the same limit as for a snapshot of up to 500
  components. The limit was 500,000 bytes. With a comparison or trend, the
  limit is now 2,500,000 bytes. It was 1,000,000 bytes. Every report holds the
  D3 library and the report JavaScript, and these two files alone use about
  346,000 bytes. A small data view with real usage evidence could therefore go
  over the old limit, and the run stopped with exit 3 and wrote no file. This
  change only lets more reports through. No report that passed before is
  refused now. With ordinary project names, a small report whose usage is at
  its 1,048,576-byte cap now fits. The report writes each `<` as a six-byte
  escape, so project names or IDs with many `<` characters can still go over.
  The limits for larger snapshots do not change. Nothing changes for a report
  without usage. Its published budget stays at 500,000 bytes, and the tool
  does not refuse it for its size. A report with usage that is over its limit
  still stops with exit 3 and writes no file.

## [1.3.1] - 2026-11-29

### Fixed

- `--collect-workspace-usage` now works on a CJA snapshot that holds a derived
  field. `cja_auto_sdr` writes each derived field twice, as a metric or
  dimension row and as a derived field entry with the same ID. Before this,
  the run stopped with exit 3 and the message "Unknown or ambiguous Workspace
  component identity". Now the two entries count as one component. The tool
  asks about the ID once, and the report shows the same usage on both entries.
  `--workspace-usage-component TYPE=ID` accepts such a component under either
  type. The saved evidence format does not change, and evidence from 1.3.0
  still loads.
- Any other repeated component ID still stops collection with exit 3. The
  message now names the first three repeated IDs with their types and points
  to `--workspace-usage-component TYPE=ID`.
- The warning "duplicate component ids in snapshot" no longer names a derived
  field and the metric or dimension row that shares its ID. It still names
  every other repeated ID.

### Changed

- The Workspace usage guide now says that every collected result has the
  status `partial` by design, and that `collection.retrieval.status` and the
  limitations show how complete the project traversal was. It also says that
  the HTML size limit comes from the snapshot and not from the usage scope,
  and that a report over the limit writes no file.

## [1.3.0] - 2026-11-29

### Added

- `--profile NAME` uses a named credential profile. In the `--dataview` and
  `--rsid` modes the name is passed to the generator, and the run prints one
  line on stderr that names the profile. `--quiet` hides the line. With
  `--collect-workspace-usage` the profile is read from `~/.cja/orgs/NAME` for
  a CJA run and from `~/.aa/orgs/NAME` for an AA run. The main process reads
  the profile and gives the values to the collection worker in its
  environment, so the worker still has no home directory.
- When a generator fails in the `--dataview` or `--rsid` mode, the error now
  names the command that tests a profile, e.g.,
  `cja_auto_sdr --profile-test NAME`.
- A profile name is checked before any path is built. It holds letters,
  digits, dots, underscores and hyphens, starts with a letter or a digit, and
  has 64 characters or fewer.
- A profile file may hold `sandbox`, which the generators write. It is
  accepted and ignored. A file given with `--workspace-usage-config` keeps its
  strict key list.
- A collection run now prints one line on stderr that names the credential
  source and the masked client ID, e.g., `abcd****wxyz`. No part of the secret
  is shown. `--quiet` hides the line.
- A collection run prints one warning when the config file or the profile file
  can be read by the group or by other users.
- When `AA_PROFILE` or `CJA_PROFILE` is set and you gave no credential option,
  a collection run prints the notice `profile_variable_not_used`. The variable
  is still not read, and the run uses the same credential as before.
- An output path that names the profile file of `--profile NAME` stops the
  run with exit 3, and the file is not changed. This covers `--output`,
  `--json` and `--workspace-usage-output`.
- A profile file that cannot be read, e.g., in a folder that you may not
  search, stops the run with exit 3.
- `known-differences.json` lists the rules of the Adobe credentials standard
  v1 that this tool does not meet yet. The shared cases of the standard now
  run in the test suite. The file lists the missing config check command and
  the missing live test command as differences. The cases are the final
  revision of version 1 of the standard, from 2026-11-29. The file lists rule
  L3.4, which is about values in `.env`, as a rule that does not apply, because
  the tool reads no `.env` file. Two differences are marked as decisions of the
  tool, so no release will remove them. The tool does not read `.env` for
  Workspace usage, and it has no default config file. The output of the tool
  does not change.

### Changed

- The lookup order for Workspace usage is now `--workspace-usage-config`, then
  `--profile`, then the `ORG_ID`, `CLIENT_ID`, `SECRET` and `SCOPES`
  environment variables. A run that worked before uses the same credential as
  before. `--profile` and `--workspace-usage-config` together stop the run with
  exit 3. `.env` is not read.
- `--p` is no longer a short form of `--platform`, because it now also fits
  `--profile`. Write `--pl` or the full name.
- The tool now names `cja_auto_sdr` 3.14.0 and `aa_auto_sdr` 1.26.0 as the
  newest tested generator versions, for both catalog snapshots and live
  lineage. Snapshots from these versions no longer print the "newer than
  tested" warning, and `cja-lineage --live` with `cja_auto_sdr` 3.14.0 no
  longer warns. A review of the generator changelogs and source code found
  no change to the snapshot format or to the fields that this tool reads.
- Both generators now always read a `.env` file. `cja_auto_sdr` 3.14.0 looks
  in the folder where you run the command and in its parent folders, and
  `aa_auto_sdr` 1.26.0 looks in the folder where you run the command. The
  `--dataview` and `--rsid` modes and `cja-lineage --live` run the generator
  in that folder, so such a file can change the credential that the generator
  uses. The README and the lineage guide now say this. The Workspace usage
  lookup of this tool still does not read `.env`.

## [1.2.12] - 2026-11-27

### Fixed

- Workspace collection workers no longer import modules from the current
  directory. They now start in Python safe-path mode (`-P`). Before this, a
  file such as `json.py` in the directory where you ran the command could run
  inside the worker that holds API credentials.
- Stopping a Workspace collection with SIGTERM or SIGHUP now stops its workers
  and writes nothing, the same as Ctrl-C, and returns exit 1. A signal that
  was already ignored, such as SIGHUP under `nohup`, stays ignored. Each worker also
  ends itself shortly after its deadline if the parent was killed before it
  could clean up. Before this, a terminated run could leave a worker making
  authenticated API calls for up to three minutes.
- A snapshot that cannot be fingerprinted, for example one containing NaN, is
  now rejected with exit 3 before Workspace collection uses credentials or the
  network. Before this, it was rejected only after the full collection had run.
- A segment or calculated-metric definition whose `func` is a list or object no
  longer crashes the run with exit 1. The node now shows as an unknown node,
  like any other unrecognized shape.
- Segment and formula trees no longer carry lists, objects, or numbers from a
  malformed definition as identifiers, labels, or contexts. Before this, those
  values could appear as Python repr text in the anatomy view, and anatomy
  links could resolve them outside the typed resolver.
- `cja-lineage` now rejects a `--scope-label` that contains a bidirectional
  control character as an argument error (exit 2), before discovery runs.
  Before this, discovery ran first, including live discovery, and the run then
  failed with a misleading invalid-structure error (exit 3).
- A CJA `definition_json` that decodes to a list or scalar is now held to the
  same depth-100 and 10,000-node limits as any other definition. Before this,
  only decoded objects were checked.
- AA calculated-metric definitions are now limit-checked as a whole, not only
  their `formula`. An AA segment `definition` that is not an object is now
  treated as empty everywhere. Before this, its depth and container types
  were still reported from the unchecked value.
- An AA snapshot whose `dimensions` or `metrics` is present but not a list, such
  as `{}` or `""`, is now invalid input (exit 3). Before this, a falsy value was
  accepted as an empty list.
- CJA reference lists keep only non-empty strings. Null, objects, and numbers
  no longer become reference IDs such as `"None"`. CJA attribution, allocation,
  formula summaries, and container contexts that are not strings are now
  omitted instead of shown as Python repr text. AA segment container contexts
  and calculated-metric formula functions now follow the same rule. These
  match the sdr-grader copies of the same helpers.
- An AA segment reference whose `name` is not a string now falls back to its
  `id`, as the segment anatomy view already did. Before this, the reference was
  dropped from the graph while anatomy still linked to it.

### Changed

- The `workspace-cja` extra now pins `cjapy==0.3.2`, and Workspace collection records that version. cjapy 0.3.2 no longer installs the archived `pathlib2` backport. The CJA matching code that sdr-visualizer uses is the same as in 0.3.1.
- The credential-free CJA matcher now also denies cjapy's new `getSegments` method, beside the deprecated `getFilters`.

## [1.2.11] - 2026-11-13

### Changed

- Update the optional AA Workspace SDK to `aanalytics2==0.5.6` and align its
  collection version guard with the package pin. The upstream changes cover
  the scheduler endpoints, project metadata fields, the knowledge graph, and
  the MCP server. Collection does not use any of them.
- Lock `opentelemetry-api` 1.45.2, which closes a moderate security advisory.
  It reaches this project only through the AA Workspace SDK.
- Maintainer tooling only: update the locked versions of `playwright`
  (1.65.0), `ruff` (0.17.4), and `hypothesis` (6.170.15).

## [1.2.10] - 2026-11-12

### Changed

- Raise the newest tested generator versions to `cja_auto_sdr` 3.13.11 and
  `aa_auto_sdr` 1.25.0, for both catalog snapshots and live lineage. Snapshots
  from these versions no longer print the "newer than tested" warning. Both
  versions passed a fresh live qualification run and the full private snapshot
  check.
- Maintainer tooling only: stop each CI browser install after 5 minutes and
  try once more, so a stalled download fails in about 10 minutes instead of
  holding the job until its 20-minute timeout.

## [1.2.9] - 2026-11-12

### Changed

- State in the README and on the project site that sdr-visualizer is not
  affiliated with Adobe, and add a trademark notice.
- Replace the README's "public preview" label with a plain "Scope and limits"
  section, and mark the package as production/stable on PyPI. The 1.x semantic
  versioning promise is unchanged.
- Remove the 1.1.2 adapter review record from `docs/`. Its evidence stays in
  pull request #41.
- Leave the maintainer-only Dependabot and release evidence documents out of
  the source distribution.
- Maintainer tooling only: add a version-sync check and README badge, warm up
  the browser before the first timed report in the performance gate, and
  update the pytest and hypothesis development dependencies.

## [1.2.8] - 2026-10-31

### Fixed

- Treat a number too large to convert, such as a 400-digit
  `complexity_score` or an infinite segment `nesting_depth`, as invalid input
  (exit 3) instead of an unexpected error (exit 1). `--trend` skips such a
  snapshot with a warning instead of stopping.
- Treat an `--at` value that its UTC offset pushes outside the supported date
  range, and standard input that is not UTF-8, as invalid input (exit 3)
  instead of an unexpected error. The stdin change matches sdr-grader.
- Skip a `*.json` entry whose file metadata cannot be read, such as a broken
  symlink, when a directory is ordered by modification time. It no longer
  stops the run, and it is still protected from being overwritten by an output.
- Stop error messages from repeating snapshot content. A record without an ID
  is now reported by its list and position, such as `CJA metrics[3]`, instead
  of by printing the whole record. Number errors name the value's type, not
  the value. A failed live run reports the generator's exit status but no
  longer prints its error output. These match sdr-grader.
- Leave out an AA calculated metric's `attribution` or `allocation` when it is
  not a string, so the embedded payload and `--json` sidecar match
  `docs/payload-schema.json`.
- Reject an HTML and `--json` destination pair whose names differ only in
  letter case or Unicode normalization, in the same directory. On a
  case-insensitive filesystem, such as the macOS default, the JSON used to
  replace the report. A Workspace usage output or config path that reaches a
  snapshot directory through a different letter case is now also rejected.
- Print "Workspace artifact writing interrupted" when Ctrl-C stops usage file
  writing; the message was empty.
- Drop null, number, boolean and empty-string values from a component's tags
  instead of turning them into tags such as `"None"` or `"7"`. Tag objects
  still contribute their `name`, or else their `id`. This matches sdr-grader.
- Reject a definition, tag list or reference list whose embedded JSON repeats
  a key within one object, as invalid input (exit 3), instead of keeping the
  last value. Snapshot files already reject this. This matches sdr-grader.
- Report a snapshot directory that cannot be read as an input error. Before,
  it looked like an empty directory. This matches sdr-grader.
- Decode standard input as UTF-8 whatever the terminal's locale encoding is.
  This matches sdr-grader.
- Reject an empty `--dataview` or `--rsid` ID, or one that starts with `-`,
  before running the generator (exit 3). The generator would read such a value
  as an option. This matches sdr-grader.
- Detect an AA snapshot from the same `report_suite` key the AA adapter reads.
  This matches sdr-grader.
- Treat a NaN or infinite component, derived field, calculated metric or
  segment name, a component type, or an AA report suite name as missing,
  instead of showing "nan". Spreadsheet-based exports write NaN for an empty
  cell. This matches sdr-grader.
- `cja-lineage` now checks that the output's parent directory exists before
  reading discovery input, and exits 3 as LINEAGE.md documents. It used to
  exit 1 after discovery had already run.

### Changed

- Advance the AA tested-through generator marker to `aa_auto_sdr` 1.24.6.
  Snapshots that declare that version no longer print a newer-than-tested
  warning. The CJA marker stays at `cja_auto_sdr` 3.13.6, the current release.
- Build reports faster. The check for invalid Unicode in snapshot text now
  uses the same compiled pattern as sdr-grader. Median build time is 39% to
  46% lower across the synthetic performance tiers. Output is byte-identical.
- Maintainer tooling only: Dependabot auto-merge now also covers `pytest-xdist`
  patch updates and `hypothesis` minor and patch updates. Every automatically
  merged release must be at least 3 days old on PyPI, and Dependabot waits 3
  days before opening `uv` update PRs.
- Maintainer tooling only: `uv.lock` now uses lockfile revision 5, which is the
  format Dependabot writes, so Dependabot lockfile PRs no longer fail the
  policy's settings check. No package versions changed.
- Maintainer tooling only: make tests independent of pytest 9.2.0 internals
  and of machine load. One test no longer fakes `os.fstat` for the whole
  process, two collection tests no longer depend on interpreter startup time,
  and browser tests wait for results instead of sleeping.

## [1.2.7] - 2026-10-30

### Changed

- Advance the catalog tested-through generator markers to `cja_auto_sdr`
  3.13.6 and `aa_auto_sdr` 1.24.5. Snapshots that declare those versions no
  longer print a newer-than-tested warning.
- Accept any `cja_auto_sdr` release at 3.11.8 or newer for live `cja-lineage`
  discovery, instead of an exact list of versions. A version newer than 3.13.6,
  the newest version exercised for this release, still runs and prints a
  warning. Pre-release, local, or decorated version strings, other tools, and
  versions older than 3.11.8 still fail closed before credentials are used.
  Live output keeps the same shape validation as saved discovery.
- Reject a snapshot whose JSON repeats a key within one object, instead of
  silently keeping the last value. This applies to snapshot files, stdin, live
  generator output, comparison baselines, and trend members, and matches
  sdr-grader. The error does not echo the key. A trend member with a repeated
  key is skipped with a warning.
- Verify Python 3.13 in CI and list Python 3.11 through 3.14 in the package
  classifiers. The installation requirement is still Python 3.11 or newer.
- Maintainer tooling only: CI pins uv 0.13.6, matching sdr-grader, so CI and
  contributors resolve the lockfile with the same uv.
- Update the optional AA Workspace SDK to `aanalytics2==0.5.5.post3` and align
  its collection version guard with the package pin. The upstream change is
  limited to the knowledge graph module, which collection does not use.
- Speed up CI. Tests run in parallel with `pytest-xdist`, coverage is measured
  once on Python 3.14, superseded pull request runs are cancelled, and every
  job has a timeout. The `version-sync` check now runs inside the `lint`
  workflow, and Pages publishes the committed examples.
- Allow a manual `release.yml` dry run that runs every release gate and the
  build but skips the tag-version check, PyPI publication, and the GitHub
  release. The workflow policy now requires that guard on `publish` whenever
  the release workflow has a trigger other than a tag push.

## [1.2.6] - 2026-10-27

### Changed

- Advance the catalog tested-through generator markers to `cja_auto_sdr`
  3.13.2 and `aa_auto_sdr` 1.24.1. Snapshots that declare those versions no
  longer print a newer-than-tested warning. Later versions are still accepted
  with a compatibility warning. The separate lineage allowlist is unchanged.

## [1.2.5] - 2026-10-17

### Fixed

- Kill a Workspace worker directly when it rejects process-group cleanup and
  stays running, then report the original cleanup error, so collection no
  longer waits on a worker that ignored the group signal.
- Fail the Python performance gate when any published tier fixture is missing,
  warn when a report reaches 90% of its size budget, and treat a Workspace
  interaction of exactly 100 ms as over budget, matching the published limit.

### Changed

- Document CJA catalog generator-version provenance, correct adapter
  tested-through marker guidance, and remove obsolete lineage POC/private
  module descriptions.

## [1.2.4] - 2026-10-17

### Changed

- Advance the catalog tested-through generator markers to `cja_auto_sdr`
  3.12.12 and `aa_auto_sdr` 1.21.24. Snapshots declaring those versions no
  longer raise a newer-than-tested warning; later versions remain accepted
  with a compatibility warning. The separate lineage allowlist is unchanged.
- Clarify release retention-setting versus artifact-expiry checks and the
  marker-only sibling review disposition.

### Fixed

- Label the lineage report footer “CJA lineage” instead of “Private CJA lineage POC”.

## [1.2.3] - 2026-10-16

### Fixed

- Enforce the published performance budgets with decimal UTF-8 byte limits
  and strict build, render, and filter timing boundaries in verification tools.
- Preserve keyboard focus when paging Changes and Trend, and keep expanded
  comparison details open as additional changes appear.
- Preserve completed and partial Workspace SDK matches when process-group
  signaling races with worker exit. Cleanup still fails if the worker does not
  exit within the existing bounded wait.

### Changed

- Make live AA Workspace collection and manual assistive-technology testing
  optional release evidence, retain automated accessibility and keyboard checks,
  and scope release license signoff to project and vendored D3 notices.
- Update the optional AA Workspace SDK to `aanalytics2==0.5.5.post2` and align
  its collection version guard with the package pin.
- Automatically review and merge verified, lockfile-only patch updates to
  Ruff, pytest, and pytest-cov after all protected CI gates pass. Keep other
  dependency changes on the manual-review path.
- Replace the README catalog screenshot with a feature slideshow covering search,
  references, anatomy, comparisons, trends, and offline reports across AA and CJA.
- Add canonical `AGENTS.md` contributor guidance and ship it in the source
  distribution.

## [1.2.2] - 2026-09-21

### Changed

- Advance the tested-through generator markers to `cja_auto_sdr` 3.12.4 and
  `aa_auto_sdr` 1.21.15. Both were qualified with a fresh production snapshot
  and the full historical private corpus, so snapshots from those versions no
  longer raise a newer-than-tested warning.
- Carry the streamlined README into the published package so the PyPI project
  description matches the repository.

## [1.2.1] - 2026-09-21

### Fixed

- Handle a Workspace worker exit race during process-group cleanup on macOS.
  A rejected signal is accepted only after the child exits within the existing
  two-second wait; a still-running child retains the original error.
- Accept the exactly qualified `cja_auto_sdr` 3.12.2 and 3.12.4 executables for
  CJA lineage discovery. Other unqualified versions continue to fail closed
  before live acquisition.

### Changed

- Correct README and Workspace onboarding guidance for saved snapshots, live
  collection, authentication, supported output, and safe sharing.
- Add a reusable release-evidence template for exact-candidate qualification,
  publication authorization, public verification, and announcement decisions.
- Document the repository's current maintainer review model and preserve required
  checks and pre-release settings inspection.

## [1.2.0] - 2026-09-12

### Added

- Optional Workspace project-usage collection through independent AA and CJA
  SDK integrations. One command generates HTML and a retained usage JSON file;
  existing snapshots and exporter workflows require no format changes.
- Validated offline evidence replay with exact snapshot/environment binding,
  separate check timestamps, explicit coverage and failure states, and bounded
  project lists in the catalog side panel. SDK results remain unverified
  candidates; empty results never mean unused or safe to delete.
- Separate optional SDK extras and bounded credential/process/transport handling.
  Report viewing and saved-file replay remain offline. Component references,
  Used by counts, graphs, comparisons, trends, and grading policy are unchanged.

## [1.1.7] - 2026-09-12

### Changed

- Clarify that missing inventory targets remain unverified in outgoing-reference
  details and Anatomy. Preserve ambiguity wording, navigation, graph connectivity,
  counts, and comparison/trend payloads.

## [1.1.6] - 2026-09-11

### Changed

- Extract the catalog Trend interval controller into an embedded helper while
  preserving offline reports, URL restoration, and lazy 100-ID batches.
- Extract lineage role and count preparation into an embedded helper while
  preserving dataset–Connection metadata, overview ordering, and navigation.

## [1.1.5] - 2026-09-08

### Changed

- Pin semantic regression coverage for normalized reference scopes, typed
  transitions, duplicate declarations, and CJA anatomy/dependency boundaries.
- Test Python 3.14 alongside 3.11 and 3.12, and verify the selected interpreter
  before Python, browser, and release-build checks run.
- Make the internal validated segment-subtree parser interface explicit while
  preserving formula filter output and full-definition resource limits.
- Close out the historical 1.1.2 adapter audit with its later release evidence.

## [1.1.4] - 2026-09-07

### Fixed

- Detect declared reference-type changes in segments and calculated metrics even
  when reference text stays the same. Changes shows the affected scopes and exact
  added or removed source IDs, and Trend lists each modified component once.

## [1.1.3] - 2026-09-07

### Fixed

- Preserve zero and other falsy constants in segment-scoped formula anatomy,
  instead of displaying an unrecognized expression or a fallback operand.

## [1.1.2] - 2026-09-07

### Fixed

- Preserve AA typed component references, named calculated-metric operands,
  and outer filter context. Formula summaries, anatomy, Changes, and Trend
  retain operand and filter changes without treating predicate literals as IDs.
- Retain the empty fallback for malformed AA definitions before extracting
  formula context or references.
- Resolve established CJA dimension/variable namespace aliases consistently in
  graph edges, counts, and anatomy links while preserving original IDs and
  complete paths. Missing targets and namespace collisions stay unresolved.

### Changed

- Move the companion CJA dataset lineage introduction below the main catalog
  and development sections in the README.

## [1.1.1] - 2026-09-07

### Fixed

- Fixed reference graph undercounts caused by shortened CJA reference IDs.
  Exact matches take precedence; type-scoped, unique upstream-style aliases
  resolve within each snapshot. Ambiguous and missing references remain
  unresolved, and repeated references do not inflate counts.
- Aligned detail links with resolved graph edges, separated unresolved outgoing
  references, and clarified Uses / Used by labels and direct-dependency counts.
  Zero incoming references is no longer labeled Orphaned; graph connectivity
  still includes components with outgoing edges only.

### Changed

- Clarified the CJA dataset lineage introduction and saved-file instructions,
  and removed outdated 1.1.0 candidate notices from the README and lineage guide.

## [1.1.0] - 2026-09-07

### Added

- CJA-only `cja-lineage` command, installed with `sdr-visualizer`, for saved or
  explicit live dataset discovery and self-contained offline lineage reports.
- Searchable datasets, Connections, and Data Views; Connection role coverage,
  inline inspectors, relationship-scoped metadata, and bounded topology views.
- Initial-overview theme controls, keyboard return navigation, reduced motion,
  and synthetic lineage examples, browser tests, and performance qualification.

### Changed

- Shared output identity checks protect both commands while preserving the
  existing CJA/AA catalog command's interface and write behavior.

The catalog payload/schema contract is unchanged.

## [1.0.8] - 2026-08-09

Maintainer-approved presentation-only patch release paired with
`sdr-grader` 1.2.3. Snapshot, payload, and sidecar JSON contracts are unchanged.

### Added

- Built-in `default`, `ADBE`, `OMTR`, and `BLUE` color packs are now documented
  for CLI and Python API use, including accessibility, offline, print, and
  non-affiliation boundaries.
- Release qualification now compares the shared color-pack catalog, source
  swatches, required role names, and text/non-text accessibility pairs against
  `sdr-grader`; drift or a malformed sibling contract blocks release.

### Fixed

- Color-pack contrast checks now cover rendered status text, control boundaries,
  graph controls, and renderer-specific operator text; default missing-content
  text uses the accessible severity role and trend SVG strokes reject markup.
- The sibling color-pack comparator now reads explicitly supplied visualizer and
  grader commit blobs, so uncommitted worktree edits cannot qualify release
  parity.

## [1.0.7] - 2026-08-03

### Changed

- Public documentation now distinguishes saved and live input, explains
  browser/display limits in plain language, and keeps repository links usable
  in the PyPI long description.
- Platform-extension and embedded-payload guidance now identifies its actual
  downstream seams and stable boundaries.
- Package metadata and the Pages landing now expose clear documentation,
  changelog, support, security, installation, and example routes, with Pages
  identified as current-`main` content rather than release availability.
- Release qualification now checks built and Warehouse-rendered documentation,
  public project URLs, Pages provenance, synchronized examples, upstream
  freshness, and diff-backed sibling-parity applicability.

## [1.0.6] - 2026-08-01

### Added

- Real-browser performance checks now require exact 100-, 500-, 1,000-, and
  2,000-component tier fixtures and fail closed when any declared input is
  missing.
- Release qualification now freezes one merged candidate SHA, records four
  separately authorized decisions, and defines bounded recovery for partial
  publication plus a four-class rule for reopening announcement readiness.

### Changed

- Compatibility warnings now inspect every accepted comparison and trend
  implementation, deduplicated by platform and generator version.
- The embedded payload guide now documents the existing optional
  `derived_kind` field, and the README relies on live workflow status instead
  of a drifting fixed test-count badge.

### Fixed

- HTML and JSON destinations can no longer overwrite explicit snapshots or
  any candidate in primary, baseline, or trend directories, including aliases
  through symlinks, symlinked parents, and hard links.
- Dual CJA/AA snapshot shapes now require an explicit platform, live generator
  calls stop after 600 seconds, and decoded tag/reference structures enforce
  the documented depth and node budgets before fallback or coercion.

## [1.0.5] - 2026-07-31

### Added

- CodeQL now analyzes the shipped browser JavaScript as well as Python, and
  repository policy tests enforce that exact two-language matrix.
- Release qualification records the exact candidate SHA, both emitted CodeQL
  contexts, source-only grader parity, authoritative tag-run artifact identity,
  decision roles, and immutable-version recovery rules.

### Changed

- The shared CJA and AA adapter contract now distinguishes ordinary malformed
  optional embedded JSON, which retains its empty fallback, from decoder
  resource-limit failures, which are controlled invalid input. The same
  behavior is mirrored to `sdr-grader` without coupling its release.
- Snapshot-controlled strings and mapping keys must contain Unicode scalar
  values. Trend mode skips invalid members; single-file, direct-render, and
  default-output paths fail safely without creating artifacts.

### Fixed

- Extremely large integers or excessive nesting in embedded definition, tag,
  and reference JSON can no longer escape the invalid-input boundary as raw
  `ValueError` or `RecursionError`.
- Escaped surrogate code points can no longer crash default filename hashing,
  terminal diagnostics, or JSON serialization.

## [1.0.4] - 2026-07-29

### Added

- Public release, product, security, contribution, conduct, and support
  contracts now make community-release readiness explicit and reviewable.
- Release gates now verify immutable workflow pins, installed wheel and sdist
  behavior, runtime dependencies and licenses, Markdown links, payload/schema
  drift, hostile structure budgets, browser behavior, and artifact contents.
- CodeQL, dependency review, protected deployment environments, release-tag
  immutability, and the complete community profile are part of the release
  contract.

### Changed

- The release workflow builds distributions once, verifies a digest manifest,
  publishes to PyPI through a protected environment, and creates the GitHub
  release afterward from those same artifacts.
- Jinja2 is now the only direct runtime dependency; development-only schema
  and YAML tooling no longer ships with the package.
- Changes and Trend render bounded initial result sets, graph work is rejected
  before unsafe structure recursion, and timing gates include browser layout
  work.
- Live CJA input now supports the current generator's output-directory
  contract while preserving AA's stdout contract.
- Tested-through compatibility markers now reflect fresh live validation with
  `cja_auto_sdr` 3.11.7 and `aa_auto_sdr` 1.21.10 plus the full historical
  private corpus.

### Fixed

- Live CJA generation consumes exactly one size-bounded JSON artifact from an
  isolated temporary directory and cleans it on success or failure. The same
  contract is mirrored by
  [sdr-grader PR #29](https://github.com/brian-a-au/sdr-grader/pull/29),
  merged as `4510622e9de846ce42d1dbd001936d97dc42ce79`.
- Comparison timestamps, derived-field references, UTC trend cutoffs,
  selection-first trend caps, hostile identifiers and diagnostics, graph-limit
  validation, and accepted-structure boundaries now remain consistent across
  CLI, payload, browser, and package paths.
- Default-branch CodeQL findings in browser lifecycle and self-contained-report
  tests are resolved without suppressing analysis.

## [1.0.3] - 2026-07-19

### Added

- Behavior-focused tests now cover module entry, CLI and input failures,
  formula and segment trees, render options, trend charts, and malformed AA/CJA
  adapter records.

### Changed

- The complete non-browser Python suite now enforces at least 99% aggregate
  line-and-branch coverage on Python 3.11 and 3.12 and repeats the same gate
  before a release build. Browser and performance gates remain independent.

### Fixed

- Malformed non-string AA/CJA capture timestamps are now treated as missing
  instead of leaking invalid values into the rendered payload schema.

## [1.0.2] - 2026-07-18

### Added

- Boundary tests pin the contract warnings: Q4's exact 5,000-component
  edge and its once-per-run firing under `--compare-to` / `--trend`, plus
  Q5's tuple-length version comparisons.
- Browser tests pin the derived-metric filter path and the client-rendered
  no-description chip, catalog marker, and detail-panel state.

### Changed

- The changes view's filter input is debounced by 120 ms, matching the
  catalog search; it previously rerendered on every keystroke.
- `version-sync` CI failures now name the extraction or version-drift
  problem instead of ending with a raw regex traceback.

### Fixed

- `_version_tuple`'s unreachable `TypeError` handler was removed in both
  adapters and mirrored to sdr-grader with the deferred parity documentation
  follow-ups ([sdr-grader PR #21](https://github.com/brian-a-au/sdr-grader/pull/21)).
- Speculative rationales were removed from scalar-coercion docstrings while
  preserving their defensive behavior.

## [1.0.1] - 2026-07-18

### Fixed

- The CJA adapter now reads the timestamp key real `cja_auto_sdr`
  exports actually carry (`Generated Date & timestamp and timezone`) —
  previously ~93% of real CJA reports rendered with no snapshot
  timestamp. Verified against the private corpus: 100/100 real CJA
  snapshots now carry one.
- A calculated metric whose formula `args` is a scalar no longer
  crashes report rendering with a bare `TypeError` (fuzz-found; the
  formula tree degrades to an operation with no arguments, matching its
  never-raise design).
- Wrong-typed optional scalars (`owner`, `created_at` / `modified_at`,
  a derived field's output type) are coerced at the adapter layer —
  stringified, or dropped when a timestamp is not a string — instead of
  flowing into the payload as non-strings the published schema rejects
  and the client renders wrongly. All adapter fixes in this release are
  mirrored to sdr-grader in the same cycle
  (https://github.com/brian-a-au/sdr-grader/pull/20).
- The payload schema wrongly required `trend.snapshots[].taken_at` to
  be a string; shipped 1.0.0 behavior emits null for a timestamp-less
  snapshot. Widened to nullable — a correction to match reality, not a
  contract change.

### Added

- The fuzz suite's render-path property now validates every accepted
  payload against `docs/payload-schema.json`, catching schema-vs-reality
  drift as a class instead of one review finding at a time. It earned
  its keep immediately: the formula-tree crash and the wrong-typed
  scalar passthroughs above were all surfaced by this gate.

## [1.0.0] - 2026-07-17

1.0.0 is a promise more than a feature release: the CLI surface, exit
codes, data payload, and performance budgets are now covered by semantic
versioning, and the release was validated against a real corpus of 108
production `cja_auto_sdr` / `aa_auto_sdr` snapshots (0 failures, size
budgets and payload-schema validation included).

### Added

- `docs/payload-schema.json` (JSON Schema 2020-12): the schema shared by
  the embedded payload and the `--json` sidecar. Validated in CI against
  every payload shape the fixtures can produce, and by
  `scripts/corpus_check.py` against real snapshots, so it cannot drift
  from reality.
- Derived fields now carry their declared functional kind: real
  `cja_auto_sdr` records mark each derived field as a Dimension or
  Metric, and the payload's optional `derived_kind` surfaces it. The
  catalog's Dimension / Metric filters also match derived fields of that
  kind, and the type column reads "Derived dimension" / "Derived
  metric". Declared only — never inferred.
- Build warning at 5,000+ components: the report still
  builds; the warning states the size and that the graph view stays
  behind its `--max-graph-nodes` opt-in.
- Generator-version compatibility warning: warns — never
  refuses — when a snapshot's generator is newer than the newest version
  this release was tested against (CJA 3.5.17, AA 1.18.0; per-adapter
  constants in the vendored layer, mirrored to sdr-grader).
- Standalone `lint` and `version-sync` workflows (backing the new README
  badge row, which now mirrors the cja_auto_sdr / aa_auto_sdr set).

### Changed

- The repository went public on 2026-07-17: the examples site is live on
  GitHub Pages, `pages.yml` deploys on pushes to main again, and the
  README regained its catalog screenshot (as an absolute URL, so it
  renders on the PyPI page too) and live-example links.
- The README states the stability contract: covered CLI argument set,
  exit codes 0/1/3, the payload schema, and the performance-budget
  guarantee. Template structure, CSS selectors, and module internals stay
  explicitly uncovered.

### Fixed

- Reports without derived fields (every AA report, and CJA views that
  have none) no longer offer a "Derived field" type filter chip in the
  catalog and graph views.

### Notes

- The earlier open-design list was resolved: shareable URL state and the
  small-graph layout shipped in 0.3.0; Adobe UI links and Open Graph
  metadata were rejected; size and generator-version warnings shipped here.
- The accessibility pass is deliberately the first 1.x item, not a 1.0.0
  blocker.

## [0.6.0] - 2026-07-17

### Added

- Property-based fuzz suite (`tests/test_adapter_fuzz.py`, ported from
  sdr-grader and extended): random and mutated-fixture inputs must produce
  a valid report or `InvalidSnapshotError` — never a bare crash — through
  the adapters AND the render path, including the NaN/Infinity payload
  class.
- Browser functional tests now run on webkit as well as Chromium in CI;
  performance budgets remain Chromium-only by design.
- `scripts/corpus_check.py`: sweep a private directory tree of real
  snapshots through the full build, asserting adapter acceptance, payload
  serializability, embedded-payload parseability, and (optionally) the
  published size budget per tier. A clean corpus sweep becomes the 1.0.0 gate;
  swept clean ahead of this release over the local real corpus
  (108 snapshots, budget checks included).
- Contributor hygiene: `CONTRIBUTING.md`, PR and issue templates, and
  `SECURITY.md` with private reporting via GitHub security advisories.
- The example reports can be published via GitHub Pages (`pages.yml`;
  deploys are manual until Pages is enabled for the repo). The README's
  catalog screenshot and live-example links are held back until the site
  is live — the README is also the PyPI page, where they cannot resolve
  yet; `docs/screenshot-catalog.png` ships in the repo meanwhile.
- Dependabot keeps the SHA-pinned GitHub Actions and the Python
  dependencies current (weekly, grouped into one PR per ecosystem).

### Changed

- Releases now publish to PyPI via trusted publishing (OIDC, `pypi`
  environment) as a hard step — a publish failure fails the release.
  Release assets no longer include the stray `default.gitignore` file.
- README install instructions point at PyPI again (0.6.0 is the first
  published release); installing from the repo remains the development
  path.
- CI pins `astral-sh/setup-uv` by commit SHA at v8.3.2 (previously the
  mutable `v3` tag) and sets `prune-cache: false`, so cached pre-built
  wheels are no longer stripped and re-downloaded from PyPI on every
  run. The release build job now uses the cache too.

### Fixed

- The AA and CJA adapters no longer crash with a bare `TypeError`/`ValueError`
  on a malformed optional field (found by the new fuzz suite). A truthy
  non-list `tags` or `*_references` value degrades to an empty list; a
  present-but-unconvertible `nesting_depth` or `complexity_score` now raises
  `InvalidSnapshotError` (so a single snapshot exits 3 and the trend loader
  skips such a snapshot) instead of a bare exception. These files are
  vendored from sdr-grader, which already carried equivalent type guards —
  the visualizer had drifted behind, and nothing is owed to the sibling repo.
- The sdist is now built from an explicit file allowlist
  (`[tool.hatch.build.targets.sdist]`). Hatchling's default includes every
  non-gitignored file in the project directory — tracked or not — which
  swept local tool state (a Claude Code lock file, the Hypothesis example
  cache) and repo-meta content (the example HTML pages, the README
  screenshot, `uv.lock`, `CLAUDE.md`) into the tarball. The wheel was
  always restricted to `src/sdr_visualizer` and is unaffected, and no sdist
  was ever published (PyPI publishing starts with 0.6.0). `.claude/` and
  `.hypothesis/` are gitignored as a second layer of defense.

## [0.5.0] - 2026-07-12

### Added

- **Trend mode.** `--trend` on a snapshot directory adds a Trend view:
  server-rendered sparkline charts of descriptive aggregates (total and
  per-type component counts, orphans, components without a description,
  reference edge count) across the directory's snapshots, plus a change log
  with one expandable row per adjacent snapshot pair (added / removed /
  modified component ids, computed with the 0.4.0 diff engine). The window
  honors `--at` as its end and is capped at the 60 most recent parseable
  snapshots with a build warning. Unparseable snapshots and snapshots with an
  unconvertible scalar field are skipped with warnings. A directory that mixes
  platforms exits 3 unless `--platform cja|aa` selects one, and a directory
  that mixes data views / report suites exits 3, so unrelated inventories are
  never diffed (mirroring `--compare-to`, which refuses both). Fewer than 2
  usable snapshots exits 3, as does combining `--trend` with `--compare-to`,
  `--dataview`, `--rsid`, a file path, or stdin.
- **`--allow-instance-mismatch`.** Opt-in flag that lets `--compare-to` and
  `--trend` span different data views / report suites on purpose (for example
  staging versus prod drift); the run proceeds with a warning instead of
  exiting 3. Platform mismatches are always rejected.

### Changed

- **`--compare-to` now refuses an instance mismatch.** Comparing snapshots
  from different data views / report suites exits 3 instead of warning and
  proceeding (0.4.0 behavior), matching `--trend`; both views require a single
  implementation so the diff never spans unrelated inventories. Pass
  `--allow-instance-mismatch` to restore the cross-instance comparison on
  demand.

### Fixed

- **Cross-command flag consistency.** `--at` now resolves a `--compare-to`
  baseline directory the same way it resolves the primary directory (it was
  silently ignored for the baseline, which always used the latest snapshot).
  A directory mixing timestamped and un-timestamped snapshots now warns about
  the dropped un-timestamped files in single-snapshot and `--compare-to`
  selection, matching `--trend`. `--platform` combined with `--dataview` /
  `--rsid` is ignored with a warning instead of forcing a mismatched adapter.

## [0.4.0] - 2026-07-11

### Added

- **Comparative view.** `--compare-to BASELINE` (a snapshot file, or a
  directory that resolves to its latest snapshot) adds a Changes view to the
  report: components added, removed, and modified against the baseline, with
  field-level before/after detail. The diff is computed at build time and
  embedded as the payload's `changes` section — the baseline snapshot itself
  is never embedded, so the report grows only with the size of the diff.
  A platform mismatch between the two snapshots exits 3; differing instance
  ids warn but proceed.

## [0.3.0] - 2026-07-11

### Changed

- **Graph view warm-up no longer freezes on huge graphs.** The synchronous
  warm-up that pre-settles the force simulation now runs until near-settled
  or a 150 ms budget elapses, whichever comes first (it ran a fixed 60–120
  ticks before — ~0.8 s blocked at 2,000 nodes, ~2.2 s at 5,000). Graphs
  that can't settle in budget finish asynchronously, one tick per frame.
  The simulation also uses a coarser Barnes-Hut theta and faster alpha
  decay (~30% cheaper ticks) above 1,000 nodes — the interactive ceiling —
  or above a lower `--max-graph-nodes` opt-in threshold, whichever is
  smaller.
- **Graph hover/filter repaints coalesced to one pass per frame.** Filter
  state is recomputed only when a filter input changes; hover and filter
  paints apply all node/link classes in a single pass per selection and are
  batched through `requestAnimationFrame`. Sweeping the pointer across a
  5,000-node graph previously cost up to ~3.6 ms per mouseover/mouseout
  event in full selection walks. The graph search box is now debounced
  (120 ms), matching the catalog search. The hover/filter contract is now
  explicit: hover fading wins while active, search-match highlights persist
  through hover (now honored visually too — the fade previously dimmed the
  highlight ring), and any filter or search change cancels an active hover
  and repaints on the next frame. (Also fixes a pre-existing bug where a
  hovered node's edge highlights could linger after mouseout.)

### Added

- `THIRD_PARTY_LICENSES` with the D3 v7.9.0 ISC license notice — D3 is
  redistributed in the repo, in built packages (wheel `dist-info/licenses/`,
  sdist), and inlined into every generated report. `pyproject.toml` now uses
  the SPDX `license` string + `license-files` so both files ship in
  distributions.
- **Shareable URL state.** Catalog search, type/description/references/modified
  filters, sort, the active view, and the open detail panel are reflected in
  `location.hash` — copy the URL to share a filtered view ("every undocumented
  metric"). Restored on load.
- **Radial layout for small graphs.** Implementations with fewer than 20
  components skip the force simulation and place nodes evenly on a circle —
  force-directed layouts look chaotic at that size. Drag and reset still work.
- CI browser gate now also asserts entering the graph view blocks the main
  thread < 700 ms (`scripts/perf_browser_check.py`) — script time plus a
  forced style/layout flush of the inserted SVG — timing the worst-case
  "Render anyway" path on both large fixtures (and failing if that path
  stops being exercised); plus browser-level functional tests for hover
  neighbor-highlighting, graph search fade/highlight, and filter-cancels-
  hover behavior.
- Perf gate now enforces the published 100- and 500-component tiers (build
  time + HTML size) via generated small fixtures, and the browser gate
  covers the AA path and asserts per-tier budgets (1,000-component budgets
  on the large fixtures, 2,000-component on XL).

### Fixed

- Canonical Adobe segment roots (`{"func": "segment", "container": {...}}`)
  parse into a full anatomy tree instead of collapsing to one empty
  segment reference.
- Snapshots containing `NaN`/`Infinity` exit 3 with a clear message instead
  of emitting a report whose payload the browser cannot parse (exit 0).
- Usage errors exit 3, not argparse's default 2 (the public CLI contract
  reserves 0/1/3), and
  unwritable `--output`/`--json` paths exit 1 with a clean message instead
  of a traceback.
- AA segment `nesting_depth` counts container nesting; it previously
  reported raw JSON depth (a single-container segment claimed depth 4).
- Explicit JSON `null` reference keys in CJA snapshots parse as empty
  instead of crashing.
- `--at` accepts full ISO-8601 (offsets, fractional seconds) and warns when
  passed with non-directory input modes, where it never applied.
- Date cells display the timestamp's date prefix — Safari showed raw
  strings and Chrome could drift a day against the modified filter.
- A shared URL with every type filter unchecked restores as unchecked.
- AA calc-metric formula summaries render nested formulas readably instead
  of leaking Python dict syntax; classifications without a name or id no
  longer add blank tag chips.
- Duplicate component ids in a snapshot print a build warning (anatomy
  trees for duplicated ids are last-writer-wins).
- Shell-out output decodes as UTF-8 regardless of host locale.

### Security

- The embedded JSON payload now escapes `<` as the JSON unicode escape `\u003c` (transparent to `JSON.parse`). Previously a snapshot
  field containing `</script>` (e.g. a hostile component description) could
  terminate the data block and inject live markup into the generated HTML.
- Jinja autoescaping now applies to all templates (`autoescape=True`).
  `select_autoescape(["html"])` never matched `index.html.j2` (final
  extension `.j2`, not `.html`), so template-interpolated values — the
  document title and instance name — rendered unescaped: a hostile Data
  View name could inject live markup into the page. Same class of stored
  XSS as the payload escape above; both shipped in the same fix pass.

## [0.2.0] - 2026-06-10

Performance and scaling release. The embedded payload contract changed (see
Removed) — per the stability policy this bumps the leftmost non-zero version.

### Added

- `modified_ts` (epoch ms) on every catalog entry — the client sorts and
  date-windows without constructing `Date` objects in hot paths.
- Browser-side performance gate (`scripts/perf_browser_check.py`, Playwright):
  initial render + filter latency budgets now enforced in CI alongside the
  existing build-time/size gate.
- 2,000-component budget tier gated in CI via a generated XL fixture
  (`scripts/generate_large_fixture.py --scale 1.67`).
- Catalog row cap: above 1,000 matching rows the table truncates with a
  "Showing 1,000 of N · Show all" escape hatch.
- Graph label culling (graphs over 200 nodes label only the top-60 in-degree nodes by default; all labels
  past 1.4× zoom or on hover) and warm-started force simulation (near-settled
  first paint).

### Changed

- Client builds the search index and sort keys in one pass at load; row HTML
  is cached per entry; the master list stays pre-sorted; search input is
  debounced (120 ms). Net: filter latency stays flat into the thousands of
  components.
- Graph hover/filter passes use precomputed neighbor counts.

### Removed (breaking, embedded payload + `--json` shape)

- `catalog_index` — the client builds its own search blob at load.
- `graph.nodes`, `graph.in_degree`, `graph.out_degree` — derivable from
  catalog entries; only `graph.edges` ships.
- `platform_specific` on component entries — never consumed by the client;
  consult the original snapshot for platform extras.
- Null/empty fields on entries (sparse encoding) — consumers must treat a
  missing key as null/empty.

Net payload reduction: ~40% at the 1,200-component tier.

## [0.1.0] - 2026-05-09

First releasable cut of the original catalog, graph, and anatomy scope. Surface
(CLI flags, `--json` payload shape, exit codes, embedded payload schema) is
documented but not yet hardened against real-world implementations — expect
changes between 0.x releases as feedback comes in.

### Added

- **Catalog view (primary).** Searchable, filterable, sortable table of every component (metric / dimension / derived field / segment / calculated metric). Click a row to slide out a detail panel with description, properties, references, and anatomy.
- **Reference graph view.** D3 force-directed layout with per-type color coding, in-degree-proportional node sizing, hover-to-highlight neighbors, drag-to-pin, pan + zoom, and graceful degradation above the 1,000-node threshold (configurable via `--max-graph-nodes`).
- **Segment anatomy.** Reached from a segment's detail panel. Renders the segment definition tree as nested containers with subtle alpha-stacked shading per nesting depth, color-coded AND/OR/NOT operators, and clickable inline references to other segments.
- **Calculated-metric anatomy.** Reached from a calc metric's detail panel. Renders the formula as a tree of operations and operands; metric refs are clickable.
- **CJA + AA adapters.** Originated in `sdr-grader` v1.0. Handle missing-description normalization, segment depth + container-context extraction, calc-metric formula parsing across both shapes (CJA `col1`/`col2`, AA `args`), classifications-as-tags for AA.
- **Four input modes.** File path, snapshot directory (with `--at TIMESTAMP`), shell-out to `cja_auto_sdr` / `aa_auto_sdr`, stdin.
- **CLI flags.** `--platform`, `--output`, `--json`, `--title`, `--exclude-orphans`, `--max-graph-nodes`, `--at`, `--quiet`, `--version`. Exit codes 0 / 1 / 3.
- **Single-file output.** All CSS, JS (vanilla + D3 v7), and JSON payload inlined. No fetches, no CDNs, no external resources.
- **Performance gate.** `scripts/perf_check.py` enforces the published budgets (build time + HTML size) for both CJA and AA at the 1,000-component class. Wired into CI.
- **Documentation.** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md), [`docs/ADAPTER_GUIDE.md`](docs/ADAPTER_GUIDE.md), [`docs/EMBEDDED_DATA_FORMAT.md`](docs/EMBEDDED_DATA_FORMAT.md).

### Stability

The following surfaces are intended to be SemVer-stable from 0.1 onwards (breaking changes will bump the leftmost non-zero version):

- CLI flag names and behavior
- Exit codes
- The embedded JSON payload's documented top-level keys (per `docs/EMBEDDED_DATA_FORMAT.md`)
- The `--json` output shape

The following are explicitly internal and may change without notice:

- Template HTML structure / class names / IDs
- CSS selectors
- Module layout under `sdr_visualizer.*` (use the CLI or import from `sdr_visualizer.core.visualizer` only)

### Known limitations

- Not yet validated against real customer `cja_auto_sdr` / `aa_auto_sdr` output beyond the vendored grader fixtures. *(Since resolved: validated against real cja_auto_sdr / aa_auto_sdr output.)*
- No browser-side performance gate yet (Python build time + HTML size are gated; client-side render and filter latency aren't). *(Resolved in 0.2.0 by scripts/perf_browser_check.py.)*
- The PyPI publish step in `release.yml` is `continue-on-error: true` until trusted-publisher is configured at pypi.org. *(Resolved in 0.6.0: publishing moved to a hard, gated publish job — a failure fails the release.)*

### Deferred to later releases

- Comparative view, two snapshots side-by-side (v0.2) *(Shipped in 0.4.0.)*
- Trend mode against a directory of snapshots (v0.3) *(Shipping in 0.5.0.)*
- Workspace project visualization (v0.4)
- Schema map view (v0.5)

[Unreleased]: https://github.com/brian-a-au/sdr-visualizer/compare/v1.11.0...HEAD
[1.11.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.11.0
[1.10.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.10.1
[1.10.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.10.0
[1.9.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.9.1
[1.9.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.9.0
[1.8.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.8.1
[1.8.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.8.0
[1.7.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.7.1
[1.7.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.7.0
[1.6.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.6.0
[1.5.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.5.0
[1.4.2]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.4.2
[1.4.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.4.1
[1.4.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.4.0
[1.3.4]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.3.4
[1.3.3]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.3.3
[1.3.2]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.3.2
[1.3.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.3.1
[1.3.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.3.0
[1.2.12]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.12
[1.2.11]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.11
[1.2.10]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.10
[1.2.9]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.9
[1.2.8]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.8
[1.2.7]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.7
[1.2.6]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.6
[1.2.5]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.5
[1.2.4]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.4
[1.2.3]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.3
[1.2.2]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.2
[1.2.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.1
[1.2.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.2.0
[1.1.7]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.7
[1.1.6]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.6
[1.1.5]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.5
[1.1.4]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.4
[1.1.3]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.3
[1.1.2]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.2
[1.1.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.1
[1.1.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.1.0
[1.0.8]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.8
[1.0.7]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.7
[1.0.6]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.6
[1.0.5]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.5
[1.0.4]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.4
[1.0.3]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.3
[1.0.2]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.2
[1.0.1]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.1
[1.0.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v1.0.0
[0.6.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.6.0
[0.5.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.5.0
[0.4.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.4.0
[0.3.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.3.0
[0.2.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.2.0
[0.1.0]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v0.1.0
