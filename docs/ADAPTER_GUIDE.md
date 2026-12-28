# Adapter guide

Adapters take a parsed JSON snapshot from one of the upstream SDR generators and produce a normalized `Implementation` (see `core/models.py`). Most analysis and rendering code operates against that normalized model. Adding a platform still requires updating every dispatch, public-contract, payload, UI, and test seam listed below.

This document covers the two adapters shipped in v0.1 and what to do if you want to add a third.

## CJA (`adapters/cja.py`)

Reads the JSON output of [`cja_auto_sdr`](https://github.com/brian-a-au/cja_auto_sdr).

**Top-level shape it expects:**

```json
{
  "metadata": {
    "Data View ID": "...",
    "Data View Name": "...",
    "Generation Timestamp": "...",
    "Tool Version": "..."
  },
  "metrics": [{"id": "metrics/orders", "name": "Orders"}],
  "dimensions": [{"id": "variables/page", "name": "Page"}],
  "calculated_metrics": {"metrics": []},
  "segments": {"segments": []},
  "derived_fields": {"fields": []}
}
```

`calculated_metrics` and `segments` also accept bare lists.

**What it does:**

- Maps `Data View ID` to `Implementation.instance_id`.
- `cja_auto_sdr` writes a literal `"-"` for missing descriptions; the adapter normalizes those to `None` so the catalog's "Missing description" filter works.
- Calc metric `definition_json` is a JSON-encoded string in the upstream output; the adapter parses it into a dict so `analysis/formula_tree.py` can walk it.
- Segment `container_types` is computed by walking the definition tree and collecting distinct `func: "container"` `context` values (in CJA: `event` / `session` / `person`).
- Calc metrics ship `metric_references` and `segment_references` arrays, and in newer `cja_auto_sdr` versions also `dimension_references`; the adapter merges these and de-dupes.
- Attribution comes from the `allocation-model` on each metric of the formula, in CJA and, when the record has no attribution field, in AA. The model name drops its `allocation-` prefix, and `allocation` holds the container and the lookback window. Distinct values are joined with `; `. Mirrored in the grader's `_extract_attribution`.
- Derived fields appear only in CJA — there's no AA equivalent.

### CJA generator version provenance

The adapter reads `metadata["Tool Version"]` or `metadata["tool_version"]`
when declared; otherwise `adapter_version` is `unknown` and no
newer-than-tested warning is possible. The example above illustrates accepted
version metadata, not a field guaranteed by the exporter.

Public source inspection at `cja_auto_sdr` **v3.12.12**, commit
`73c3f60e531358d339828abbbb94bbb0afb69b0b`, confirms that its
[catalog metadata builder](https://github.com/brian-a-au/cja_auto_sdr/blob/73c3f60e531358d339828abbbb94bbb0afb69b0b/src/cja_auto_sdr/generator.py#L1160-L1308)
omits the generator version. The
[JSON payload builder](https://github.com/brian-a-au/cja_auto_sdr/blob/73c3f60e531358d339828abbbb94bbb0afb69b0b/src/cja_auto_sdr/output/sdr/__init__.py#L507-L575)
passes that metadata through without adding a version. There is no additional
catalog field for the adapter to read in this version.

The separate
[run summary](https://github.com/brian-a-au/cja_auto_sdr/blob/73c3f60e531358d339828abbbb94bbb0afb69b0b/src/cja_auto_sdr/generator.py#L2516-L2530)
and
[diff snapshot format](https://github.com/brian-a-au/cja_auto_sdr/blob/73c3f60e531358d339828abbbb94bbb0afb69b0b/src/cja_auto_sdr/diff/models.py#L300-L375)
record `tool_version`, but those are different artifacts. sdr-visualizer does
not read a diff snapshot. Given one from either generator, it stops before the
platform is chosen, with or without `--platform`, and names the SDR JSON file
that the generator writes with `--format json`. It reads only top-level keys
and echoes no value from the file. This mirrors sdr-grader #208. The catalog adapter
does not join external provenance or infer a version from the locally installed
exporter, timestamps, or inventory schema versions. Existing undeclared catalog
snapshots remain `unknown`; exporter-side version metadata would be needed to
make their generator version available at export time.

The tested-through marker comes from recorded validation with an exact upstream
version and the historical compatibility corpus, as required by the
[compatibility policy](PRODUCT_CONTRACT.md#compatibility-policy). Taking the
highest version string found in fixtures or old snapshots is insufficient.

### CJA component mappings

| CJA input | Normalized collection | Embedded type |
|---|---|---|
| `metrics` | `Implementation.metrics` | `metric` |
| `dimensions` | `Implementation.dimensions` | `dimension` |
| `derived_fields.fields` | `Implementation.derived_fields` | `derived_field` |
| `segments.segments` | `Implementation.segments` | `segment` |
| `calculated_metrics.metrics` | `Implementation.calculated_metrics` | `calculated_metric` |

Derived-field `component_references` are normalized into reference edges when
the target exists. A declared CJA derived-field kind may become the optional
embedded `derived_kind`; other adapter-only details stay internal.

## AA (`adapters/aa.py`)

Reads the JSON output of [`aa_auto_sdr`](https://github.com/brian-a-au/aa_auto_sdr).

**Top-level shape it expects:**

```json
{
  "report_suite": {"rsid": "...", "name": "..."},
  "tool_version": "...",
  "captured_at":  "...",
  "dimensions": [{"id": "variables/evar1", "name": "Site Section"}],
  "metrics": [{"id": "metrics/event1", "name": "Orders"}],
  "calculated_metrics": [],
  "segments": [],
  "classifications": [],
  "virtual_report_suites": []
}
```

**Vocabulary mapping:**

| AA term | Normalized model |
|---|---|
| Report suite ID (`rsid`) | `Implementation.instance_id` |
| eVars | `dimensions` (with `platform_specific.allocation` / `expiration`) |
| Props | `dimensions` (with prop-specific flags in `platform_specific`) |
| Events | `metrics` |
| Classifications | tags on the parent dimension |
| Container contexts | `hits` / `visits` / `visitors` (rather than CJA's `event` / `session` / `person`) |

**Notes:**

- Every AA component gets `platform_specific["aa_builtin"]`. It is `False` for a
  numbered custom slot (`evarN`, `evarNinstances`, `propN`, `entrypropN`,
  `exitpropN`, `listvariableN` with its entry and exit forms, `eventN`, `hierN`)
  and `True` for every other ID, which Adobe ships and a customer cannot
  rename. The key and its pattern mirror sdr-grader #207, so both tools build
  the same normalized model. A key of that name in the snapshot is replaced.
- AA has no derived-field equivalent; `Implementation.derived_fields` is always `[]` for AA snapshots.
- AA segment definitions can mix containers under different contexts. The adapter walks the full definition tree to compute `nesting_depth` and the distinct set of `container_types`.
- AA calc-metric formulas support both legacy `args: [...]` and Adobe's named
  `col1` / `col2` / `col` operands. Typed `metric/name`, `event/name`,
  `attr/name`, and saved `segment-ref/id` nodes retain their original IDs.
  A `segment` node names a segment by `segment_id`, or else by `name` or `id`.
  Predicate `str`, `list`, and `glob` values are literals, not references.
- Named operands and outer formula filter context survive normalization.
  Readable formula summaries include that context, so AA formula/filter changes
  reach Changes and Trend. Saved and inline filters appear in formula anatomy.

## Adding a new platform

The visualizer currently accepts one platform per snapshot. Supporting another
analytics tool is a cross-cutting feature, not just a new adapter:

1. Extend the platform type and normalized fields in `core/models.py`, then add
   `adapters/<name>.py` with `adapt(snapshot, *, source) -> Implementation`.
2. Add unambiguous shape recognition in `input/detect.py` and adapter dispatch
   in `core/visualizer.py`.
3. Add the public `--platform` choice and relevant live-mode or compatibility
   warning routing in `cli/main.py`.
4. Review `docs/payload-schema.json` and `render/data_payload.py`. Normalized
   fields intended for consumers need an explicit schema and payload mapping.
   `Component.platform_specific` is adapter-working data:
   **platform_specific is not embedded** in reports or `--json` output. Keep
   unsupported platform extras in the original snapshot rather than promising
   them to payload consumers.
5. Review labels, filters, and platform-specific assumptions in
   `render/static/visualizer.js` and the surrounding report UI. Generic code
   may need no edit, but that conclusion must come from an exercised review.
6. Add clean, messy, invalid, ambiguous-detection, CLI, schema/payload, and
   browser fixtures under `tests/fixtures/`. Mirror the adapter coverage in
   `tests/test_adapters_<name>.py` and extend detection, CLI, payload-schema,
   and browser tests.

Use the existing model where it describes the new platform accurately. Do not
put a consumer-facing concept only in `platform_specific`, because that field
is deliberately omitted at the payload boundary.

The fixtures may diverge from sdr-grader's over time — the visualizer wants more component variety to exercise rendering; the grader wants more rule-triggering edge cases — but shared defensive behavior follows the parity policy in [`PRODUCT_CONTRACT.md`](PRODUCT_CONTRACT.md#compatibility-policy).

## Vendoring parity with sdr-grader

`adapters/{cja,aa}.py` originated in [`sdr-grader`](https://github.com/brian-a-au/sdr-grader). They are **not** byte-identical copies, and shouldn't be assumed to be — but the *defensive coercion* of untrusted snapshot fields is a shared class that must stay in sync. When you touch it, mirror the change to the sibling in the same cycle and record the evidence required by [`RELEASING.md`](RELEASING.md#sibling-parity).

**Shared, behavior-identical (keep in sync):**

- `input.loader.list_snapshot_candidates` — owns sorted `*.json` directory
  discovery for both ordinary directory selection and trend enumeration. It
  returns every candidate before later timestamp, parseability, platform, or
  window-cap filtering (including an empty list for an empty directory) and
  maps discovery failures to `InvalidSnapshotError`.
  The grader mirrors this loader primitive even though it has no trend mode.
  The grader also drops non-regular files here. The visualizer keeps them,
  because a dangling symlink or `*.json` directory must stay a protected output
  candidate; mtime-based selection skips a candidate whose metadata cannot be
  read, with a warning (1.2.8).
- Record diagnostics — a malformed or ID-less record is reported by collection
  and index (`CJA metrics[3]`, `AA segments[0]`) through `_record_context`,
  never by echoing record content. Mirrored from sdr-grader `011b3d2` in 1.2.8.
- `input.shell_out` failure messages — a nonzero generator exit reports the
  tool and exit status only; generator stderr is not echoed (sdr-grader
  `011b3d2`), except its credential notice lines and error lines. Those lines
  are printed once each on success, failure and timeout, cleaned of terminal
  control characters, and limited to 20 lines of 2,000 characters. The notice
  forms `Notice [code]: `, `notice: ` and `Error [code]: ` mirror
  sdr-grader's `_pass_child_notices` (sdr-grader #215), and so does the
  failure hint that names `--profile-test`. An empty or dash-leading `--dataview` / `--rsid` ID is rejected
  before the generator starts, because it would be read as an option
  (sdr-grader `90a9b3f`). `shell_cja` and `shell_aa` take a `profile` name,
  check it against the profile name rule and pass it to the generator as
  `--profile`, and a nonzero exit names the generator's `--profile-test`
  command (sdr-grader pull request 186). The grader's capture byte limits and
  process-group cleanup are not yet mirrored.
- `input.loader` stdin — stdin bytes are decoded as UTF-8 whatever the locale
  encoding, and undecodable stdin is invalid input ("stdin is not valid UTF-8"),
  mirrored from sdr-grader `2b18cd1` and `82c742e` in 1.2.8.
- `input.detect` — AA detection reads `report_suite` whenever that key is
  present, the same key choice as the AA adapter (sdr-grader `5736d46`).
- `_present` — component, derived-field, calculated-metric and segment names
  and component types (plus the AA report suite name) treat a non-finite float
  as missing, because pandas writes NaN for an empty cell (sdr-grader `7cf980b`).
- `_parse_tag_list` / `_parse_ref_list` — parse `tags` and reference fields
  that `cja_auto_sdr` ships as JSON-encoded list strings (`'["a"]'`) while
  tolerating native lists. Ordinary JSON syntax failures drop to `[]`;
  decoder resource failures raise `InvalidSnapshotError`. Every successful
  decode is limited to depth 100 and 10,000 nodes before shape fallback or
  coercion; this decoded-structure guard is part of the required sibling
  parity behavior. A tag list keeps non-empty strings and the `name` (or else
  `id`) of tag objects. Null, numbers, booleans and empty strings are dropped,
  so they never count a component as tagged.
- Snapshot structure validation rejects surrogate code points in string values
  and mapping keys before normalization. Embedded definition, tag, and
  reference helpers repeat that Unicode-scalar check after decoding, when
  escaped surrogates first materialize.
- `input/json_io.py` (`unique_object`, `DuplicateJSONKeyError`) — snapshot
  files, stdin, and generator output reject a JSON object that repeats a member
  name, mirrored from sdr-grader #127 (`c8e7316`). The helper body is
  identical; only the module docstring differs. The embedded JSON in
  definitions, tag lists and reference lists uses the same hook and raises
  "<label> JSON contains duplicate object keys" (sdr-grader #156).
- `_optional_list` (AA) — an absent/null optional section is `[]`, but a present non-list value raises `InvalidSnapshotError` (a malformed export, not an empty one). CJA gets the same guarantee through `_section_records`.
- `generator_version_warning` / `_version_tuple` / `TESTED_THROUGH_GENERATOR_VERSION` — the Q5 version-compat warning mechanism (1.0.0). The helper bodies are behavior-identical; the constant's *value* is per-platform and per-release by design (the newest generator version that release was validated against). A new value also needs new files in `tests/contracts/`; see `scripts/refresh_export_contract.py`.
- `_optional_timestamp` — guards `created_at`/`modified_at`: keeps the value only if it's already a non-empty string, else `None`, so `_compact` drops a non-string timestamp (an epoch int, say) instead of leaking it into the payload. Present in both `cja.py` and `aa.py` here, and mirrored into the grader's copies of both adapters — a non-string timestamp is *missing*, not a value worth coercing to a numeric string.
- `_optional_str` (CJA only) — guards `owner` and the derived-field `data_type` at the CJA record builders that previously passed them straight through unguarded (`str(x) if x else None`, the same pattern the metric/dimension `data_type` path already used). No grader-side mirror needed for `owner`: the grader's `_normalize_owner` (governance helper, see below) already returns text or `None`, so grader `owner` needs no additional guard. AA needs no `_optional_str` mirror either: its three `owner_id` builder sites and its one `data_type` site were already cast (`str(x) if x else None`) before this cycle.

- Definition limits and string-only values — mirrored with
  [sdr-grader #179](https://github.com/brian-a-au/sdr-grader/pull/179):
  - `_parse_definition_json` (CJA) limits every decoded `definition_json` value
    to depth 100 and 10,000 nodes before the object-shape fallback, so a decoded
    list or scalar cannot skip the definition budget. The budget runs before the
    unbounded surrogate check of decoded text, as it does for tags and refs. A
    small non-object still becomes `{}`.
  - AA definitions are limited wherever they are walked. A calculated-metric
    `definition` is checked as a whole, not only its `formula`, because
    reference extraction walks all of it. A segment `definition` that is not an
    object is treated as `{}` before it is validated, walked, or stored.
  - `_parse_ref_list` (CJA) keeps only non-empty strings. Null, objects,
    numbers, and booleans are dropped instead of becoming IDs such as `"None"`.
  - `_extract_attribution`, the calculated-metric formula summary, and segment
    container contexts (CJA) keep only non-empty strings. Any other JSON value
    is treated as missing instead of being stringified into a Python repr.
  - AA segment container contexts and calculated-metric `func` values keep
    only non-empty strings. A formula with a non-string `func` renders as an
    empty summary, and a nested one as `?`.
- `_ensure_list` (AA) — absent or null `dimensions` / `metrics` is `[]`, but
  any present non-list value is invalid input, including falsy ones such as
  `{}`, `""`, `0`, or `false`. The grader also rejects an absent or null
  required list; the visualizer has not adopted that stricter rule.

**Not yet reviewed:** sdr-grader #63 (`9687fcc`) moved the grader's CJA
reference reading to `_inventory_ref_list`, which merges definition references
with exporter inventory fields and splits comma-separated tabular strings. The
visualizer still reads references through `_parse_ref_list` and its typed
`reference_types`. Whether to adopt #63 is an open reference-correctness
question, not a defensive-coercion fix.

**Different on purpose since sdr-grader #261 (`20d09fe`):** both AA adapters
read the segment that a `segment` node names by `segment_id`, as `aa_auto_sdr`
does, and accept `id` when it is missing. The visualizer also reads `name`,
between the two. The grader does not, because a label that is read as an ID would
be scored as a broken reference.

**Reviewed for 1.2.8 and not mirrored:** sdr-grader 1.7.0 also changed these
shared paths. Each is a deliberate project difference, not a missed defensive
fix:

- `49ed033` computes CJA segment `nesting_depth` from the definition's
  containers so a grading threshold means the same on both platforms. The
  visualizer describes the exported value, so it keeps `cja_auto_sdr`'s
  `nesting_depth`.
- `f63704a` adds a grader warning for a degraded AA `fetch_status`. It is a new
  diagnostic tied to grading findings, not input hardening.
- `0ceb788` and the earlier `19c9e94` accept a UTF-8 BOM. The visualizer still
  rejects a BOM on file and stdin input alike; accepting it would widen input
  acceptance and is left to a feature release.
- `2bed8a1` raises the grader's snapshot node budget to 1,000,000. The
  visualizer has the same budget since 1.8.0. Each one is a published limit of
  its own project, so a change in one does not change the other.

**Grader-only (do not port — evaluative, not descriptive):** the grader carries logic that exists only to serve its grading rules — governance signals (`_governance_approved`, `_governance_shared_to_count`, `_normalize_owner`, `_aa_governance_signals`) and inline-echo de-duplication (`_echoes_derived_field`, which drops a metric/dimension that merely re-declares a derived field so rule SCH-001 doesn't false-fire on the duplicate name). The visualizer describes rather than grades: it keeps such echoes, so it never adopts these helpers. It does not warn about an echo, which is one derived field and the one metric or dimension row with the same ID. It warns on every other duplicate component id (last-writer-wins for anatomy).

**Nested AA calculated metrics:** a formula can name another calculated metric with or
without `metrics/`, and `aa_auto_sdr` keeps the ID as the formula has it. Both tools
resolve the two spellings: the visualizer in `analysis/references.py`, the grader in
`reference_aliases` of its AA adapter. An exported ID always wins.

**Filename times:** both loaders read a time that follows the date after a space, with
the same `_CLOCK_AFTER_SPACE_RE`. Change it in both.

**Terminal messages:** both tools write the same characters as an escape: every
character that Python calls unprintable, except a space of any kind. The visualizer
does it in `core/terminal.py`, the grader in `cli/terminal.py`. The form of the escape
differs, e.g., `\u001B` here and `\x1b` there.

**Owner names:** `adapters/owners.py` shows the name inside an owner object, with
the field order that `cja_auto_sdr` uses. Like the exporter, it skips a blank field
and a text such as "N/A" or "null", and tries the next field. In a CJA snapshot the
object can also be JSON text, because `cja_auto_sdr` writes it so unless it runs
with `--json-typed`. Text that is not one readable object is shown as it is: an
owner is no reason to reject a snapshot. The grader reads a CJA owner object in
both forms and in the same order through its own `_normalize_owner`, but there a
placeholder such as "Unknown User" and a bare number are no owner.

**Visualizer-only numeric coercion — intentional divergence, do NOT reconcile to the grader:** `_as_float` / `_as_int` are the visualizer's variant of the grader's tolerant `_safe_float` / `_safe_int`. Two deltas, both driven by visualizer-only features:

1. A present-but-unconvertible numeric **raises** `InvalidSnapshotError` (the grader defaults). Trend mode relies on the raise to *skip* a malformed snapshot rather than chart a fabricated value; a single snapshot exits 3. This includes values that overflow the conversion, such as a 400-digit integer or an infinite `nesting_depth` (1.2.8). The message names the value's type, not the value.
2. `NaN` / `Infinity` **pass through** to the renderer's `allow_nan=False` guard, which rejects the whole report (audit H2). The grader coerces them to a default. A visualizer report that embeds `NaN` cannot boot in a browser, so rejecting loudly beats substituting `0.0`.

These deltas are pinned by `test_nan_snapshot_exits_3`, `test_nan_in_snapshot_raises_invalid_snapshot_error`, and the trend bad-scalar skip test — a sync that "fixes" the divergence will fail them.

**AA calculated-metric attribution — intentional divergence:** the visualizer
keeps `attribution`/`attribution_model` and `allocation` only when they are
strings and otherwise omits them, so the payload matches its published schema
(1.2.8). The grader rejects a non-string attribution or allocation as invalid
input (sdr-grader #156).

**Visualizer-only output protection — do not port to the grader:** before its
first write, the visualizer compares both HTML and optional JSON destinations
with every explicit snapshot and every directory candidate. Resolved paths and
existing-file identity catch lexical aliases, symlinks, symlinked parents, and
hard links. The grader does not produce these report artifacts, so only the
shared candidate-listing primitive belongs in its parity surface.

**Visualizer-only tags on segments and calculated metrics:** the model field
`tags` on these two types holds the exported tags, read with the shared
`_parse_tag_list`, so the catalog can show and search them. The grader keeps
tags only on components, because its tag rules grade only those.

**Visualizer-only reference type metadata — intentional divergence:** CJA and AA
segments and calculated metrics retain typed references in the optional internal
`reference_types` model field, in addition to the flattened `references` list.
CJA preserves the declared reference arrays; AA extracts types from AST slots.
This graph/anatomy metadata distinguishes dimension, metric, and segment IDs;
the grader does not build this graph.
The `_parse_ref_list` implementation and its defensive validation are unchanged.
The reference graph regression tests cover native/encoded arrays, collisions,
and legacy untyped model callers. The graph-specific metadata does not require
a matching grader model field.

### Shared parity cases

`tests/parity_cases/adapter-cases.json` holds made-up snapshots with the links and
the main fields that both adapters must read from them. The original is in this
repository, and `sdr-grader` has a copy with a recorded hash. Each project runs the
cases in its normal tests, through its own `tests/parity_observer.py`.

- The answers follow the source of the exporters and the rules on this page. Do not
  copy them from what an adapter prints, or a mistake that both adapters make stays
  hidden.
- Where a tool differs, `differs` gives its answer and the reason. The reason says
  if the difference is on purpose or a known gap.
- When you change what an adapter reads, or an exporter writes a new shape, add or
  change a case here first. Then copy the folder to `sdr-grader` in the linked pull
  request.

`scripts/check_adapter_parity.py` compares both adapters at two exact commits. It
uses damaged copies of the cases, so it also finds differences that nobody wrote a
case for:

```bash
uv run python scripts/check_adapter_parity.py \
  --visualizer-sha <commit-sha> \
  --grader-root ../sdr-grader --grader-sha <grader-commit-sha>
```

It fails on any difference that no entry of `KNOWN_CAUSES` in the script explains.
Before you add an entry, decide which tool is right, and add a case with the reason.
An entry must take out only its own cause, because the run cannot see another
difference in the part that it takes out.
`--private <folder>` adds real snapshots and prints totals only. Formula text, the
order of lists and fields that only one tool has are not compared.

### Reference correctness parity (1.1.2)

The AA typed-reference extraction and formula-context preservation follow the
semantics already merged in [sdr-grader #60](https://github.com/brian-a-au/sdr-grader/pull/60)
(commit `366b0834301c69b5a69a493a8bd77328710188bf`, version 1.2.7).
Shared tag/reference-list coercion, optional-list validation, numeric coercion,
resource limits, inventory handling, and output protection are unchanged.
A shared malformed calculated-metric definition guard is mirrored in
[sdr-grader #62](https://github.com/brian-a-au/sdr-grader/pull/62); non-object
definitions retain the prior empty fallback before context/reference extraction.
The visualizer uses readable named-operand summaries rather than the grader's
JSON summaries, and retains typed metadata for descriptive graph resolution.

CJA graph and anatomy resolution share an exact-first inventory index. The
established `dimensions/` ↔ `variables/` alias preserves the complete suffix
path and only targets exported dimensions (including dimension derived fields).
Legacy derived fields without a declared kind can resolve full namespace aliases
for untyped references; they do not authorize typed alias matching.
The existing unique, type-scoped upstream short-ID fallback remains supported.
Metric namespaces are never aliases of dimension namespaces; absent or ambiguous
targets stay unresolved. Original IDs stay in references and anatomy labels;
only graph endpoints and link destinations use resolved inventory IDs.

Unlike the grader, the visualizer never treats an omitted built-in as an
available node. Raw segment definitions remain outside snapshot comparison,
and CJA comparison still uses exported formula summaries and reference arrays;
this patch does not claim semantic equivalence checking for arbitrary ASTs.
The 1.1.2 review evidence is recorded in
[PR #41](https://github.com/brian-a-au/sdr-visualizer/pull/41).
