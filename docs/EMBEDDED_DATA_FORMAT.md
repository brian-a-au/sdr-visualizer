# Embedded data format

Every catalog HTML output contains a JSON payload in `<script id="sdr-data" type="application/json">…</script>`. Client-side JS reads it on load to drive every view; downstream tooling can also consume it directly via `--json PATH`.

The payload is a stable contract: external tooling can rely on the keys
documented below. Internal, undocumented keys may change without notice. See
[`PRODUCT_CONTRACT.md`](PRODUCT_CONTRACT.md#stable-public-surfaces) for the
versioning boundary and confidentiality warning.

The separate CJA-only `cja-lineage` report embeds `sdr-lineage-data` instead.
That payload is internal and is not covered by this catalog schema or its
`--json` sidecar contract. See [LINEAGE.md](LINEAGE.md).

## Top-level shape

```jsonc
{
  "meta":              { ... },
  "components":        [ ... ],     // metrics + dimensions + derived fields
  "segments":          [ ... ],
  "calculated_metrics": [ ... ],
  "graph":             { "edges": [...] },
  "segment_trees":     { "<id>": SegmentTreeNode },
  "formula_trees":     { "<id>": FormulaTreeNode },
  "changes":           { ... },     // only with --compare-to
  "trend":             { ... },     // only with --trend
  "workspace_usage":   { ... }      // only with collection or supplied evidence
}
```

> **Sparse encoding (0.2.0+):** fields whose value is `null`, `""`, `[]`, or `{}` are omitted from entries. Consumers must treat a missing key as that empty value. Numeric zeros (`in_degree`, `complexity_score`) are always present.

## `workspace_usage`

This optional version 1 branch contains `schema_version`, `evidence`, `binding`,
`generated_at`, `summary`, and `display`. `evidence` is the exact logical envelope
saved to the generated usage file. The input schema and semantics are documented
in [WORKSPACE_USAGE.md](WORKSPACE_USAGE.md) and
[workspace-usage-schema.json](workspace-usage-schema.json); the complete embedded
shape is in [payload-schema.json](payload-schema.json). Empty lists and nullable
values in this branch are retained rather than sparse-omitted.

`binding` records `snapshot: "matched"` and
`organization_context: "operator_asserted"`, plus AA-only
`company_context: "operator_asserted"`. These are not authentication claims.
`generated_at` equals `meta.generated_at`. `summary` separates `requested`,
`attempted`, `complete`, `partial`, and `failed` component counts. Typed `display`
rows carry state, reason, timing quality, and age at generation. There is one row
for each requested component, in catalog order. A catalog component without a row
was not included in the collection. Before 1.5.0, such a component had a row with
the state `not_checked` and the reason `component_not_included`. Attempted rows
include `result_index` and `project_count`; projects live only in
`evidence.results[result_index].projects`, avoiding duplication.

States are `references_found`, `no_references_found`, `not_checked`, `partial`,
and `failed`; the scoped no-reference state never means unused. SDK matches
remain partial/unverified candidates. Timing warnings do not remove positives.
Each report retains its evidence; reopening performs no refresh. Comparison and
trend retain their existing meanings, with evidence for the primary/newest
catalog only. Graph and component counts exclude Workspace projects.

## `meta`

```jsonc
{
  "instance_id":           "dv_prod_web",
  "instance_name":         "Production Web Analytics",
  "platform":              "cja" | "aa",
  "snapshot_taken_at":     "2026-04-25 09:14:00" | null,
  "snapshot_source":       "/path/to/snapshot.json" | "stdin" | "shell-out:cja_auto_sdr dv_x",
  "adapter_version":       "<generator-version>",
  "visualizer_version":    "<visualizer-version>",
  "generated_at":          "2026-04-25T09:14:00Z",
  "component_count":       487,
  "exclude_orphans_default": false,
  "max_graph_nodes":       1000,       // only present when --max-graph-nodes was passed
  "not_fetched":           ["segments"], // only present when cja_auto_sdr could not fetch something
  "compared_to": {                     // only present with --compare-to
    "source": "/path/to/baseline.json",
    "taken_at": "2026-04-20 09:14:00" | null,
    "instance_id": "dv_prod_web"
  }
}
```

## `components` (one entry per metric / dimension / derived field)

```jsonc
{
  "id":              "metrics/cm_metric_001",
  "type":            "metric" | "dimension" | "derived_field",
  "name":            "Sessions",
  "description":     "Distinct sessions in the period.",          // omitted when absent
  "data_type":       "double",                                   // as exported; omitted when absent
  "derived_kind":   "dimension" | "metric",                      // omitted when absent
  "polarity":        "positive" | "negative" | "neutral",        // omitted when absent
  "tags":            ["custom", "approved"],
  "owner":           "a.user@example.com",                       // omitted when absent
  "created_at":      "2025-09-01T00:00:00Z",                    // omitted when absent
  "modified_at":     "2026-04-25T09:14:00Z",                    // omitted when absent
  "modified_ts":     1777108440000,                              // epoch ms; omitted when absent
  "in_degree":       8,                                          // how many things reference this
  "out_degree":      0
}
```

`derived_kind` appears only for CJA derived fields whose source record
explicitly declares a functional kind. Its allowed values are `dimension` and
`metric`. It is omitted for undeclared or legacy derived fields, and it is
omitted from every non-derived component. Consumers must not infer a kind when
the field is absent.

*`platform_specific` was removed in 0.2.0 — consult the original snapshot for platform extras.*

## `segments`

```jsonc
{
  "id":               "segments/seg_qualified_lead_v3",
  "type":             "segment",
  "name":             "Qualified Lead v3",
  "description":      "Leads who completed evaluation step.",
  "nesting_depth":    8,
  "container_types":  ["event", "session", "person"],   // CJA; ["hits","visits","visitors"] for AA
  "references":       ["variables/evar1", "metrics/cm_metric_001"],
  "tags":             ["checkout"],                              // omitted when absent
  "owner":            "a.user@example.com",                      // omitted when absent
  "created_at":       "...",
  "modified_at":      "...",
  "modified_ts":      1777108440000,                              // epoch ms; omitted when absent
  "in_degree":        2,
  "out_degree":       2
}
```

## `calculated_metrics`

```jsonc
{
  "id":                 "calculatedMetrics/cm_revenue_per_visit",
  "type":               "calculated_metric",
  "name":               "Revenue per Visit",
  "description":        "...",
  "formula_text":       "Revenue / Visits",
  "attribution_model":  "lastTouch",                             // omitted when absent
  "allocation":         "visitors, 30 day lookback",             // omitted when absent
  "complexity_score":   42.0,
  "references":         ["metrics/revenue", "metrics/visits"],
  "tags":               ["finance"],                             // omitted when absent
  "owner":              "...",
  "created_at":         "...",
  "modified_at":        "...",
  "modified_ts":        1777108440000,                            // epoch ms; omitted when absent
  "in_degree":          0,
  "out_degree":         2
}
```

`attribution_model` and `allocation` come from the formula. `allocation` holds the
container and the lookback window of the model. Each metric in a formula can have its
own model, so the two fields can hold several values, separated by `; `.
Anatomy shows the model next to its metric.

## `graph`

```jsonc
{
  "edges":  [ { "source": "<id>", "target": "<id>", "kind": "references" }, ... ]
}
```

Edges are directed (source → target), deduplicated by source/target pair, and
only emitted when the target resolves within this snapshot. Exact IDs take
precedence within the declared reference type. CJA also resolves the established
`dimensions/` ↔ `variables/` alias using the entire suffix path and an exported
dimension target; metric namespaces remain distinct. An AA formula can name another
calculated metric with or without `metrics/`, and both spellings resolve. For CJA, a shortened reference
may resolve to a unique inventory ID of that type: the part after the last
slash, or after the last dot when the ID contains no slash. Untyped references
require uniqueness across all component types. Legacy derived fields without a
declared dimension/metric kind remain eligible for exact references, but not
for typed shortened matches. Matching is case-sensitive;
a missing full path is never reduced to a suffix to force a match. Alias targets
whose full ID is shared by incompatible component types are ambiguous because
graph/detail identity is ID-only. Existing exact duplicate-ID behavior is
unchanged. The duplicate-ID warning skips a derived field whose ID equals the ID
of one metric or dimension row, because `cja_auto_sdr` writes every derived
field that way. It still names every other repeated ID.

CJA derived-field `component_references` also contribute edges. Segment and
calculated-metric `references` arrays retain the adapter-normalized source IDs,
which may be shortened or unresolved. Detail links use `graph.edges`, so links
and degree counts agree. `in_degree` (Used by) counts distinct direct sources;
`out_degree` (Uses) counts distinct resolved direct targets. Neither includes
Workspace project usage or indirect dependencies.

The optional, sparse `graph.unresolved` array describes references excluded
from edges and counts, including derived-field references:

```json
{"source": "segment/example", "reference": "url", "reference_type": "dimension", "reason": "ambiguous"}
```

`reason` is `ambiguous` or `missing` (no matching target in the relevant type).
`reference_type` is omitted for untyped references. Repeated source/reference/
type triples produce one diagnostic. No candidate links are invented.
Graph nodes remain derivable from catalog entries; degrees live on each entry.
Inventory absence leaves availability unverified; it does not establish that a
reference is valid, deleted, or project-only. Outgoing details and Anatomy
explain this uncertainty for missing references. Ambiguous references retain
their separate ambiguity wording. These display explanations do not change
resolution, catalog links, graph connectivity, counts, comparison, or trend data.


## `changes`

Present only with `--compare-to`. The baseline reference accepts a missing
snapshot timestamp, represented as `null` in both `changes.baseline.taken_at`
and `meta.compared_to.taken_at`:

```jsonc
{
  "baseline": {
    "source": "/path/to/baseline.json",
    "taken_at": null,
    "instance_id": "dv_prod_web"
  },
  "added": [],
  "removed": [],
  "modified": []
}
```

`added` and `removed` entries contain `id`, `type`, and `name`. A `modified`
entry also contains `fields`. Scalar changes use `{field, old, new}` records;
list-valued changes use `{field, added, removed}` records. A component whose type
changed and whose ID did not is in `removed` with the old type and in `added` with
the new one.

A CJA derived field that also has a metric or dimension row with the same ID is
one component here. It is added or removed once, as a `derived_field`. A
derived-field inventory that only one snapshot includes is not a change. An edit
that both entries share is listed once; other edits are listed under the type of
the entry that changed.
For segments and calculated metrics, changes in declared reference scope use
fields such as `reference_types.dimension` and `reference_types.metric`:

```json
[
  {"field": "reference_types.dimension", "added": [], "removed": ["url"]},
  {"field": "reference_types.metric", "added": ["url"], "removed": []}
]
```

Scope is carried by `field`; list values preserve exact source IDs, rather than
resolved graph destinations such as `variables/url` or `metrics/url`. Component
`references` arrays retain their existing string-list representation. Ordinary
flat `references` changes are still emitted when their membership changes.
Scope comparison uses sets, so reordering, duplicates, and empty scope entries
do not create changes.

Typed scopes are compared only when both matched components have available
normalized type metadata: a nonempty mapping, even if all its lists are empty.
The default empty mapping means metadata is unavailable. Historical components
or pairs with metadata on only one side use flat-reference comparison alone;
missing types are not inferred. No new required payload key is introduced.
Adapter-produced scope maps follow the same normalized rule; missing raw snapshot
keys are not a separate comparison signal.
Historical scalar and list change records remain valid and render as before.

The metadata interpretation raised in [PR #44](https://github.com/brian-a-au/sdr-visualizer/pull/44)
is retained as this normalized-model contract, not classified as a confirmed
defect. For example, a CJA segment with omitted reference keys and one with
explicit empty arrays both normalize to
`{"dimension": [], "metric": [], "segment": []}`. Adding a declared dimension
reference to either produces both flat and typed additions; reversing the pair
produces both removals. A manually constructed legacy model with
`reference_types={}` instead uses flat comparison alone when paired with a typed
model. Raw-key presence does not change these outcomes.

Raw definitions remain outside comparison: changing a CJA definition while
keeping its compared fields (including an exported formula summary) unchanged
does not create a Changes or Trend modification. For two fields, the definition
decides if they are compared. `cja_auto_sdr` makes the formula summary of a
calculated metric and the nesting depth of a segment from the definition, and its
versions do that differently. So a different summary or depth is not a change when
both CJA snapshots have the same definition. CJA declared reference arrays
also remain authoritative for graph dependencies. When a definition names a
different target, anatomy can link that target while the graph reports the
declared reference as unresolved. These views describe different supplied facts;
the adapter does not infer or reconcile missing declarations from definitions.

Only the baseline reference and change summaries are embedded; the full
baseline snapshot is not.

## `trend`

Present only with `--trend`. Snapshots are ordered oldest to newest and capped
at the 60 newest usable selected snapshots. `capped` is true only when a 61st
usable selected snapshot exists.

```jsonc
{
  "capped": false,
  "snapshots": [
    {
      "source": "/path/to/snapshot.json",
      "taken_at": "2026-04-25 09:14:00" | null,
      "aggregates": {
        "total": 487,
        "metrics": 120,
        "dimensions": 210,
        "derived_fields": 12,
        "segments": 80,
        "calculated_metrics": 65,
        "orphans": 44,
        "no_description": 31,
        "edges": 506
      }
    }
  ],
  "intervals": [
    {
      "from": "2026-04-24 09:14:00",
      "to": "2026-04-25 09:14:00",
      "from_source": "snapshot-2026-04-24.json",
      "to_source": "snapshot-2026-04-25.json",
      "added": ["metrics/new_metric"],
      "removed": [],
      "modified": ["segments/changed_segment"]
    }
  ]
}
```

`from` and `to` hold the capture times of the two snapshots. For a snapshot without a
capture time, they hold its `source`. Each interval is a diff of adjacent snapshots. Its three change arrays contain
component IDs only; the browser materializes those IDs lazily when the interval
is expanded.

## Search index

Removed in 0.2.0. The client builds a lowercased per-entry search blob
(`id + name + description + formula_text + tags`) in one pass at load —
shipping it doubled the textual payload.

## `segment_trees`

Each segment's parsed definition. The tree examples below are illustrative:
fields within a node may evolve, while the documented node `kind` values are stable.
Consumers should branch on `kind` and tolerate additional fields.

Node `kind`s:

```jsonc
// container — a nesting box scoped to a context
{ "kind": "container", "context": "event", "child": Node }

// logical — and / or / not / without, or sequence with its steps in order
{ "kind": "logical", "op": "and", "children": [Node, ...] }

// criterion — a leaf comparison
{
  "kind": "criterion",
  "op": "streq" | "eq" | "gt" | "...",
  "target_id": "variables/evar1" | null,
  "target_label": "variables/evar1",
  "value": "match" | 42 | null,
  "refs": ["variables/evar1"],
  "summary": "variables/evar1 equals 'match'"
}

// segment_ref — inline reference to another segment
{ "kind": "segment_ref", "segment_id": "segments/seg_x" }

// unknown — fallback for shapes the parser doesn't recognize yet
{ "kind": "unknown", "func": "exotic-op", "raw_keys": ["foo", "bar"] }
```

## `formula_trees`

Each calculated metric's parsed formula. As above, the tree examples below are
illustrative and the documented node `kind` values are stable. Node `kind`s:

```jsonc
// operation — divide / multiply / subtract / add / sum / if / cumul / ...
// `arg_names` and `options` are present only when the function has them
{ "kind": "operation", "op": "divide", "args": [Node, Node] }
{ "kind": "operation", "op": "cumul", "args": [Node], "options": { "n": 0 } }

// metric_ref — leaf metric reference
// `attribution` is present only when the formula sets a model for this metric
{ "kind": "metric_ref", "metric_id": "metrics/revenue", "label": "metrics/revenue",
  "attribution": "lastTouch (visitors, 30 day lookback)" }

// constant — numeric or string literal
{ "kind": "constant", "value": 100 }

// segment_scope — formula scoped to a segment
{ "kind": "segment_scope", "segment_id": "segments/seg_x", "child": Node }

// segment_ref — a saved segment reference operand
{ "kind": "segment_ref", "segment_id": "segments/seg_x" }

// filtered_formula — formula with saved or inline segment filters
{ "kind": "filtered_formula", "child": Node, "filters": [SegmentTreeNode, ...] }

// unknown — fallback
{ "kind": "unknown", "func": "exotic-op", "raw_keys": ["..."] }
```

In both tree types, identifiers, labels, `context`, and `func` are always strings
or `null`. When a malformed definition puts a list, object, number, or boolean in
one of those places, the node keeps its shape but carries an empty identifier, the
default label (`attribute`, `metric`, or `unspecified`), or `null`; a non-string
`func` produces an `unknown` node with `func: null`.

Anatomy keeps the original reference IDs and labels. Its render metadata carries
resolved inventory destinations (or missing/ambiguous status) from the same typed
resolver as the graph; the browser does not invent its own namespace aliases.

## Stability

- The keys documented above are stable. Renaming or removing them is a breaking change that bumps the leftmost non-zero version (the major version once 1.0+).
- Adding new keys is non-breaking — consumers should ignore unknown keys.
- The exact shape of `unknown` tree nodes is intentionally loose; consumers should use them defensively.
- 0.2.0 removed `catalog_index`, `graph.nodes`, `graph.in_degree`, `graph.out_degree`, and `platform_specific`, and introduced sparse encoding — a breaking change per the policy above (leftmost non-zero version bumped).
- The embedded `sdr-data` block escapes `<` as the JSON unicode escape `\u003c` (transparent to `JSON.parse`); the `--json PATH` output is plain unescaped JSON — byte-level comparisons between the two will differ.
