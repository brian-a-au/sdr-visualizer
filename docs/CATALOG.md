# Catalog guide

This guide holds the details of the `sdr-visualizer` command that the
[README](../README.md) leaves out. The `cja-lineage` command has its own
[guide](LINEAGE.md), and so does [Workspace usage](WORKSPACE_USAGE.md).

## Live modes

Live CJA mode uses the
[`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr) executable.
sdr-visualizer runs it with JSON output, a temporary output directory, and
`--include-all-inventory`, then selects the generated snapshot. It removes the
temporary source data after the report is built. This is not a stdin pipeline.
CJA's complete inventory comes from a directory of files.

Live AA mode uses the
[`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr) executable. It reads
the generator's JSON snapshot from stdout and embeds the supported normalized
component catalog in the report. Keep the original generator snapshot when you
need platform-specific details that the visualizer does not embed.

### Credentials

`--profile NAME` runs the generator with a named credential profile, e.g.,
`sdr-visualizer --dataview dv_prod_web --profile client-a`. The generator reads
the profile from `~/.cja/orgs` or `~/.aa/orgs`.

sdr-visualizer runs the generator in the folder where you run the command.
Both generators can read a `.env` file from that folder, and such a file can
change the credential that they use. `cja_auto_sdr` 3.14 also looks in the
parent folders. See the generator's own documentation for its lookup order.

### Messages of the generator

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

## Report views

**Catalog.** The table has every component. Click a row to open a detail panel
with its description, properties, references, and anatomy. Segment anatomy and
calculated-metric anatomy are contextual detail content, not separate navigation
destinations. Segment anatomy shows nested containers and references.
Calculated-metric anatomy shows operations, operands, and metric references.

**Reference graph.** This is a force-directed view of the components and the edges
between them. Implementations with fewer than 20 components use a static radial
layout instead. Hover over a node to dim the unrelated ones, click it to open its
details, and drag it to pin it. You can also pan and zoom.

**Changes.** With `--compare-to`, this view lists the components that were added,
removed, and modified relative to a baseline snapshot. It shows each changed field
before and after. When two versions of `cja_auto_sdr` word the same formula
differently, or count the levels of the same segment differently, that is not a
change.

**Trend.** With `--trend` on a snapshot directory, this view has charts of
component counts, components with no incoming references, components with no
description, and reference edges. It also has a change log for each interval. The
window is capped at the 60 most recent snapshots. The catalog shown alongside the
trend is the newest usable snapshot in the directory.

The address of the report holds the catalog's filters, sort, view, and open detail
panel. Within an authorized report location, you can copy the address to reload
the same view.

## Rules for comparisons and trends

`--compare-to` and `--trend` never compare unrelated inventories without your
request:

- A trend directory must hold snapshots of a single implementation. If it mixes
  CJA and AA snapshots, pass `--platform cja|aa` to select one, or use a directory
  with one platform. Without that, the run stops.
- If the snapshots are from different data views or report suites, the run also
  stops. To compare them on purpose, e.g., staging with production, pass
  `--allow-instance-mismatch`. The run then proceeds with a warning.
- A comparison of a CJA snapshot with an AA snapshot is always rejected.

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

A color pack changes HTML presentation only. It does not alter the embedded JSON
or a `--json` file, and the report stays one offline HTML file.

The named packs are alternative palettes. They are not official brand assets or
claims of affiliation or endorsement, and they contain no company or product
logos. Each pack is checked against the project's declared WCAG text and
essential-graphics contrast pairs. Text labels and other non-color cues continue
to communicate state, and reviewed print colors keep reports legible when printed.
