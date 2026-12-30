# Guardrails

This page lists the checks that stop past bugs from coming back, the bug that each check
is for, and what to do when a check fails.

A regression test proves that one bug is fixed. A guard is wider: it states a rule that
holds for all code of a kind, so it also finds the next bug of that kind. Most of the bugs
below came back once or more in another place after the first fix.

## The guards

They run in this order, from the fastest to the slowest.

| Guard | Where | What it stops |
|---|---|---|
| Types | `uv run mypy`, `[tool.mypy]` in `pyproject.toml` | A value from a snapshot that is used before a check of its type. JSON is `object` in the code, and `Any` is not allowed in the modules that read or shape snapshots. |
| Lint | `uv run ruff check`, `[tool.ruff.lint]` in `pyproject.toml` | Functions with one safe owner in this project, e.g., `print`, `subprocess.run`, `signal.signal`. Text files without an encoding. A shell. |
| Pattern rules | `uv run ast-grep scan src`, `lint/rules/` | Patterns that ruff and mypy cannot express, in Python, JavaScript and CSS. Each rule names its bug and has examples in `lint/tests/`. |
| Export contract | `tests/test_export_contract.py` | A value that the exporters write and the report drops. A new exporter version that gives changes in a comparison although nobody edited anything. The snapshots in `tests/contracts/` come from the code of the exporters. |
| Damaged exports | `tests/test_damaged_exports.py` | A crash, broken JSON or Python text such as `None`, for each kind of wrong value at every place of an export. |
| Option matrix | `tests/test_option_matrix.py` | An option that crashes, is ignored, writes over an input or breaks the published schema. The options come from the parsers. |
| Snapshot folders | `tests/test_snapshot_folders.py` | A damaged file or an unusual filename that changes which snapshot is read. |
| Documented limits | `tests/test_documented_limits.py` | Valid work that is refused because two limits do not fit together. |
| Documents | `tests/test_documentation_accuracy.py` | A document that names an option, a limit, a module, a payload field or an error code that the code does not have, or leaves one out. |
| Browser sweep | `tests/test_browser_sweep.py` | Text that is cut off or faint, lost keyboard focus, wrong links, a hidden control edge, in every view, at two widths, in light, dark and print. |
| Workflow policy | `scripts/check_workflow_policy.py` | A job that skips one of these checks. |
| The guards themselves | `tests/test_guardrails.py` | A rule that no longer fires, or a test file that no job runs. |

## When a guard fails

First assume that the guard is right, and fix the code. If the code is right:

- **ruff, mypy or ast-grep**: put the exception on the line, with the name of the rule and
  the reason. An exception without a rule name fails the build.
- **A list in a test**, e.g., `NOT_IN_REPORT` or `NO_EFFECT`: add a line with the reason.
  A line that is no longer needed fails the test, so the lists stay short.
- **`TESTED_THROUGH_GENERATOR_VERSION` changed**: write the contracts again with that
  exporter, and look at what changed. The commands are at the top of
  `scripts/refresh_export_contract.py`.

Do not make a rule weaker for all files because of one line.

## When you fix a bug

1. Write the regression test, as before.
2. Ask which rule was broken, and which guard could have seen it. Prefer them in the order
   of the table: a type, then a lint rule, then a general test.
3. Run the new guard on the code before the fix. It must fail there.
4. Add a row to the list below. If no simple guard exists, write `none` in the row, and
   change the count above the list.

## Known gaps

- **Timing between processes.** A worker that ends at the wrong moment, and a request that
  fails once, have regression tests only. No simple rule finds the next one.
- **Upstream behavior.** The contracts say what the exporters write, and not how their
  command line behaves. The live check in [RELEASING.md](RELEASING.md) covers that.
- **Usage close to a size limit.** The tests of the shortening compare its sizes with the
  real ones, but they know only this one function. No general test makes a report of each
  kind too large.
- **The mouse in the graph.** The browser sweep looks at a graph at rest. Clicks and drags
  have regression tests only.

## The bugs, and the guard for each

This list has the bugs that reached `main` from 0.2.0 to 1.9.1, from the changelog and the
fix commits, and later ones that were added after their fix. The guards find
**127 of the 147**, which is 86%.

A bug counts only when its guard was run on the code just before the fix and reported that
bug. The regression test of the fix does not count. Four rows needed another proof, because
a second bug of the same version hid the first:

- `a3d2587` and the long IDs of `94f3c3d`: the bug was put back into the code of today.
- `aa1c326`: the other bug, `f35b78b`, was taken out of the measurement.
- `162f5ad`: the guard also refuses the code after the fix, because a later release
  replaced the warning with an error.

Read the number with care. The guards were written with this list at hand, so they will
find a smaller part of the bugs that nobody has seen yet. A guard also finds a bug only in
code that it reaches, so a new option, view or export field needs a look at the lists in
the tests.

| Version | Fix | Bug | Guard |
|---|---|---|---|
| 1.11.0 | `ca38890` | A report over its size limit was refused, although shorter project lists fit | none |
| 1.11.0 | `ca38890` | A project without a name stopped a report that was over its limit | none |
| 1.11.0 | `ca38890` | A limitation that looked like the note of a shortened list stopped the report | none |
| 1.11.0 | `ca38890` | A replay cut project names again and did not say so | none |
| 1.11.0 | `f209a48` | A click on a node started the layout of the graph again | none |
| 1.11.0 | `f209a48` | A click on a node was lost when the pointer moved by one pixel | none |
| 1.10.1 | `841d471` | A CJA formula or segment that nobody edited was shown as an edit after an update of the exporter | `export_contract: a_new_exporter_version_alone_is_not_a_change` |
| 1.9.1 | `e64817d` | Control characters in a filename or option reached the terminal | `option_matrix: a_difficult_value_never_breaks_the_catalog_command` |
| 1.9.1 | `9755f9a` | Invisible characters in terminal messages were not shown | `option_matrix: a_difficult_value_never_breaks_the_catalog_command` |
| 1.9.0 | `61e5907` | A time after a space in a filename was not read | `snapshot_folders: a_time_in_a_filename_is_read` |
| 1.9.0 | `61e5907` | AA nested metric named with `metrics/` was an unknown reference | `export_contract: every_component_in_a_tree_is_a_reference` |
| 1.9.0 | `61e5907` | AA attribution of a calculated metric never shown | `export_contract: every_field_of_the_model_is_filled` |
| 1.9.0 | `e3bc9ff` | An export with a failed inventory fetch was refused | `export_contract: a_failed_fetch_is_neither_an_error_nor_an_empty_result` |
| 1.9.0 | `dd2a1bf` | An owner stored as JSON text was shown as raw JSON | `export_contract: text_cells_and_native_cells_give_the_same_report` |
| 1.9.0 | `b839ab3` | An empty field of an owner hid the next one | `export_contract: an_empty_field_of_an_owner_is_a_missing_one` |
| 1.8.1 | `2bb967a` | One network error ended a whole usage collection | none |
| 1.8.1 | `c7876ce` | A full collection above the transfer limit was thrown away | none |
| 1.8.1 | `c7876ce` | The message named the wrong limit | none |
| 1.8.1 | `4656690` | AA segment named by `segment_id` had no link | `export_contract: every_component_in_a_tree_is_a_reference` |
| 1.8.1 | `13071f6` | The graph could not zoom out to show every component | `browser_sweep: the_graph_can_show_every_component_at_once` |
| 1.6.0 | `8998a4a` | A name with odd characters stopped the lineage report | `damaged_exports: an_odd_name_does_not_cost_the_lineage_report` |
| 1.6.0 | `061a411` | A signal left a temporary copy of the output | `option_matrix: a_signal_during_a_write_leaves_one_complete_report` |
| 1.6.0 | `061a411` | Exit code after a stop was the wrong one | `option_matrix: a_signal_during_a_write_leaves_one_complete_report` |
| 1.6.0 | `061a411` | A failed run left files and did not say so | none |
| 1.6.0 | `639abdd` | Long IDs ran out of the page in Anatomy, Trend and Changes | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
| 1.6.0 | `639abdd` | A copied link opened another row than the sender had | `browser_sweep: a_copied_link_shows_what_its_sender_saw` |
| 1.6.0 | `639abdd` | Focus was lost after closing a panel | `browser_sweep: a_fast_reader_sees_what_a_slow_one_sees` |
| 1.6.0 | `8365de8` | CJA attribution of a calculated metric never shown | `export_contract: every_exported_value_reaches_the_report` |
| 1.6.0 | `3d51ff0` | Sequences and most formula functions shown as Unrecognized | `export_contract: every_exported_function_and_reference_is_understood` |
| 1.6.0 | `c19929a` | More than 10,000 matches threw the collection away | `documented_limits: usage_works_with_everything_that_an_export_has` |
| 1.6.0 | `7709b33` | Collected usage was larger than the report allows | `documented_limits: a_full_collection_always_gives_a_report` |
| 1.6.0 | `6ae3108` | An owner that is an object was shown as Python text | `export_contract: no_python_text_is_in_the_report` |
| 1.6.0 | `247ff44` | A derived field was in the graph twice | `browser_sweep: the_graph_draws_each_component_once` |
| 1.6.0 | `bef1931` | A dataset without an ID stopped the lineage report | `damaged_exports: a_dataset_without_an_id_does_not_cost_the_lineage_report` |
| 1.6.0 | `bef1931` | A large discovery file was refused | `documented_limits: a_large_discovery_reaches_the_file_limit_first` |
| 1.6.0 | `b289a9b` | Tags of segments and calculated metrics never shown | `export_contract: every_exported_value_reaches_the_report` |
| 1.5.0 | `64589e8` | A failed write destroyed the older report | `ast-grep: atomic-write` |
| 1.5.0 | `64589e8` | An empty option value was taken as no value | `option_matrix: an_empty_value_is_refused` |
| 1.5.0 | `64589e8` | A bad option was found only after a long live export | `option_matrix: a_refused_option_is_refused_before_the_export` |
| 1.5.0 | `ac240b2` | A stopped live run left the exporter running | `ruff: TID251` |
| 1.5.0 | `0ac4a41` | A child that was still starting was lost on a signal | `ast-grep: popen-held` |
| 1.5.0 | `21194d6` | "NA" as a connection name was read as missing | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.5.0 | `21194d6` | Compact times in filenames were not read | `snapshot_folders: a_time_in_a_filename_is_read` |
| 1.5.0 | `21194d6` | An empty cell was shown as "nan" | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.5.0 | `f414509` | A documented number of projects was refused | `documented_limits: the_most_projects_can_be_matched` |
| 1.5.0 | `f414509` | A default filename from an unusual ID could not be written | none |
| 1.4.2 | `6d35227` | A straight highlighted edge disappeared | `ast-grep: css-no-edge-filter` |
| 1.4.2 | `ed126c7` | A dark report printed dark | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
| 1.4.2 | `ed126c7` | Lists were cut off in print | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
| 1.4.2 | `ed126c7` | The diagram took Ctrl and Cmd shortcuts from the browser | `ast-grep: js-shortcut-modifiers` |
| 1.4.2 | `ed126c7` | Long names scrolled the lineage page sideways | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
| 1.4.2 | `94f3c3d` | Show all lost the focus | `browser_sweep: no_button_loses_the_keyboard` |
| 1.4.2 | `94f3c3d` | A derived row and its field opened the same details | `browser_sweep: every_row_and_link_opens_what_it_names` |
| 1.4.2 | `94f3c3d` | Long IDs were cut off in the details | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
| 1.4.2 | `7cc13e7` | A changed derived field was listed twice in Changes | `export_contract: an_inventory_in_one_export_only_is_not_a_change` |
| 1.4.2 | `0c1a64f` | Operands, exclusions and segment names were dropped from Anatomy | `export_contract: every_exported_value_reaches_the_report` |
| 1.3.4 | `075a316` | A module in the current folder replaced the standard library | `ruff: TID251` |
| 1.3.3 | `a3d2587` | "<" in project names made valid usage too large | `documented_limits: a_full_collection_always_gives_a_report` |
| 1.3.2 | `2c3322d` | Usage was refused for small snapshots | none |
| 1.3.1 | `37338a5` | A derived field and its row counted as two usage components | `documented_limits: usage_works_with_everything_that_an_export_has` |
| 1.2.12 | `8b03cdc` | A worker imported from the current folder | `ruff: TID251` |
| 1.2.12 | `8b03cdc` | NaN in usage evidence failed only at the end | `ast-grep: json-dumps-nan` |
| 1.2.12 | `12f8f90` | A worker undid an ignored signal, e.g., under nohup | `ruff: TID251` |
| 1.2.12 | `a6d118d` | A list as `func` stopped the report | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.12 | `a6d118d` | Definition values shown as Python text | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.12 | `cac75c8` | A decoded definition list had no size limit | `damaged_exports: every_decoded_cell_has_the_limits_of_a_snapshot` |
| 1.2.12 | `cac75c8` | A reference list held "None" | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.12 | `a8cd745` | AA segment name that is not text broke the schema | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.8 | `0e96fd6` | A very large number stopped the run | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.8 | `0e96fd6` | `--at` with an extreme offset stopped the run | `option_matrix: a_difficult_value_never_breaks_the_catalog_command` |
| 1.2.8 | `0e96fd6` | An error message repeated snapshot content | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.8 | `8f50a0b` | Two outputs that differ only in case overwrote each other | `option_matrix: two_outputs_are_never_one_file` |
| 1.2.8 | `27c0c6f` | Tags that are not text were shown as "None" | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.8 | `610fdef` | Duplicate keys in embedded JSON were accepted | `ast-grep: json-loads-unique` |
| 1.2.7 | `8a0dcc6` | Duplicate keys in a snapshot were accepted | `ast-grep: json-loads-unique` |
| 1.2.8 | `6849fec` | An unreadable folder was reported as empty | `ast-grep: no-glob` |
| 1.2.8 | `6ced158` | Standard input was read with the locale, not UTF-8 | `ast-grep: stdin-is-bytes` |
| 1.2.8 | `6ced158` | NaN as a name was shown as "nan" | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.2.8 | `6ced158` | A data view ID that starts with a dash became an option | `option_matrix: an_id_is_never_an_option_of_the_exporter` |
| 1.2.8 | `35edb8e` | A missing output folder was found only after discovery | `option_matrix: a_refused_lineage_option_is_refused_before_the_discovery` |
| 1.2.5 | `344436c` | A worker that ignored a signal was waited for without end | none |
| 1.2.4 | `dc3488c` | The footer of a lineage report still said POC | `guardrails: nothing_that_ships_is_marked_as_unfinished` |
| 1.2.3 | `5f26f56` | Show more lost the focus and closed open details | `browser_sweep: no_button_loses_the_keyboard` |
| 1.2.3 | `2259db0` | A result was lost when the worker ended early | none |
| 1.2.1 | `d99c2c4` | Cleanup failed when the worker had ended | none |
| 1.2.1 | `c3bc8d3` | Lineage refused an exporter version that the catalog accepted | none |
| 1.2.1 | `a77f8b0` | The same again for the next version | none |
| 1.2.8 | `8ce91da` | The SDK check refused the version that the package installs | `guardrails: the_sdk_versions_are_the_same_everywhere` |
| 1.2.10 | `94600cb` | The same again for the next version | `guardrails: the_sdk_versions_are_the_same_everywhere` |
| 1.1.4 | `290d576` | A changed typed reference was missing in Changes and Trend | `export_contract: every_field_of_the_model_is_compared` |
| 1.1.3 | `634929d` | 0 and false in a formula were dropped | `analysis_formula_tree: zero_is_an_operand_of_every_function` |
| 1.1.2 | `994d6bf` | AA typed references were unknown | `export_contract: every_component_in_a_tree_is_a_reference` |
| 1.1.2 | `994d6bf` | A malformed definition stopped the report | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.1.1 | `26c19be` | Short CJA IDs had no links | `export_contract: every_component_in_a_tree_is_a_reference` |
| 1.1.1 | `26c19be` | A link in the details opened the wrong component | none |
| 1.0.8 | `a5fd757` | Text in a color pack was too faint | `browser_sweep: every_color_pack_can_be_read` |
| 1.0.8 | `382ff93` | The same for other roles | `browser_sweep: the_edge_of_every_control_can_be_seen` |
| 1.0.6 | `b44eb68` | An output could overwrite the input snapshot | `option_matrix: no_output_replaces_an_input` |
| 1.0.6 | `0099136` | A live export could run without end | `ruff: TID251` |
| 1.0.6 | `0099136` | A snapshot with two shapes was read as one of them | `export_contract: an_export_of_two_platforms_is_refused` |
| 1.0.6 | `f5e2319` | Decoded tags and references had no size limit | `damaged_exports: every_decoded_cell_has_the_limits_of_a_snapshot` |
| 1.0.5 | `b1eb44f` | Embedded JSON with a huge number or depth stopped the run | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.0.5 | `9fef380` | A lone surrogate stopped the write | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.0.5 | `142173b` | The same in a file of the wrong shape | `damaged_exports: every_decoded_cell_has_the_limits_of_a_snapshot` |
| 1.0.5 | `77bb8ea` | A warning printed raw snapshot text | `ruff: TID251` |
| 1.0.5 | `d2dad33` | A folder without snapshots gave the wrong error | none |
| 1.0.4 | `f35b78b` | Live export read a file that the exporter does not write | `option_matrix: a_live_run_gives_the_report_of_the_saved_file` |
| 1.0.4 | `aa1c326` | Live export did not ask for the inventories | `option_matrix: a_live_run_gives_the_report_of_the_saved_file` |
| 1.0.4 | `3879be6` | Very deep input stopped the run | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.0.4 | `d0e08d7` | `--trend` kept the wrong snapshots at its cap | `snapshot_folders: bad_files_take_no_place_in_the_newest_snapshots` |
| 1.0.4 | `7bc60e9` | References of derived fields were lost | `export_contract: every_component_in_a_tree_is_a_reference` |
| 1.0.4 | `c0c4ac6` | Object keys from a snapshot reached the prototype | `ast-grep: js-null-map` |
| 1.0.3 | `1c0e716` | A capture time that is not text broke the report | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.0.1 | `8bec540` | The capture time was never read from real CJA exports | `export_contract: every_field_of_the_model_is_filled` |
| 1.0.1 | `a5143eb` | A plain value in place of a list stopped the report | `mypy` |
| 1.0.1 | `e77cb35` | Optional values of the wrong type broke the schema | `mypy` |
| 1.0.1 | `7aac830` | The schema refused a trend without times | `option_matrix: the_json_file_follows_its_schema_with_every_option` |
| 1.0.0 | `fe2cc89` | The schema did not have the fields that options add | `option_matrix: the_json_file_follows_its_schema_with_every_option` |
| 1.0.0 | `946d105` | The schema did not have polarity | `export_contract: every_field_of_the_model_fits_the_schema` |
| 1.0.0 | `1e4966e` | The schema required fields that can be missing | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 1.0.0 | `9376a8c` | A filter for derived fields without any derived field | `browser_sweep: each_type_filter_has_something_to_show` |
| 0.6.0 | `86e0ad5` | Tags and references stored as JSON text were dropped | `mypy` |
| 0.5.0 | `4437bde` | `--at` and `--platform` were ignored in some modes | `option_matrix: an_option_that_changes_nothing_says_so` |
| 0.5.0 | `e88170d` | `--trend --at` gave an unclear error | `option_matrix: an_error_names_the_option_that_caused_it` |
| 0.5.0 | `de4bbe1` | One bad snapshot stopped a whole trend | `snapshot_folders: a_bad_file_does_not_change_a_trend` |
| 0.5.0 | `1375f3e` | A trend opened an old snapshot of another data view | `snapshot_folders: a_trend_opens_the_newest_snapshot` |
| 0.5.0 | `9ccf6a3` | A file that is not UTF-8 stopped a trend | `snapshot_folders: a_bad_file_does_not_change_a_trend` |
| 0.5.0 | `162f5ad` | A folder with mixed data views gave no warning | `snapshot_folders: a_trend_never_mixes_two_data_views` |
| 0.3.0 | `a7da7d5` | The normal root of a segment hid the whole tree | `export_contract: every_exported_function_and_reference_is_understood` |
| 0.3.0 | `d44ec52` | NaN in a snapshot made a report that does not load | `ast-grep: json-dumps-nan` |
| 0.3.0 | `9e069b2` | Wrong options ended with exit code 2 | `option_matrix: a_difficult_value_never_breaks_the_catalog_command` |
| 0.3.0 | `9e069b2` | A failed write ended with a stack trace | `option_matrix: a_difficult_value_never_breaks_the_catalog_command` |
| 0.3.0 | `d4b9630` | A null reference list stopped the report | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 0.3.0 | `de30a8d` | AA nesting depth counted JSON levels | `export_contract: the_nesting_depth_of_aa_counts_containers` |
| 0.3.0 | `3d2935f` | AA formula shown as Python text | `export_contract: no_python_text_is_in_the_report` |
| 0.3.0 | `3a7b5d5` | Exporter output was decoded with the locale | `ast-grep: text-needs-encoding` |
| 0.3.0 | `3a7b5d5` | `--at` accepted broken times | `option_matrix: a_time_that_does_not_exist_is_refused` |
| 0.3.0 | `ab4116b` | Safari showed "Invalid Date" | `ast-grep: js-no-date-parse` |
| 0.3.0 | `fc5a711` | A link with no type selected opened with all types | `browser_sweep: a_copied_link_shows_what_its_sender_saw` |
| 0.3.0 | `9514839` | Two components with one ID lost a tree without a warning | `export_contract: a_repeated_record_is_reported` |
| 0.2.0 | `88490ac` | `</script>` in a name could run code in the report | `damaged_exports: a_wrong_value_at_any_path_is_handled` |
| 0.2.0 | `88490ac` | Jinja did not escape text | `ruff: TID251` |
| 0.2.0 | `cfa4d6b` | A wrong value in a link left a control empty | `browser_sweep: a_wrong_link_leaves_no_control_empty` |
| 0.2.0 | `ec9abbd` | An ID such as "constructor" broke the graph | `ast-grep: js-null-map` |
| 0.2.0 | `7cd2455` | An old search timer ran after a newer change | none |
| 0.2.0 | `895036e` | The search in Changes ran on every key | `ast-grep: js-search-waits` |
| 0.2.0 | `796eee3` | The graph was empty | `browser_sweep: no_view_cuts_off_or_fades_its_text` |
