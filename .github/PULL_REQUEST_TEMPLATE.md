## Summary

<!-- What does this PR do, in 1-3 sentences? -->

## Type of change

- [ ] Bug fix
- [ ] Feature (agreed in an issue first for anything non-trivial)
- [ ] Docs / examples / CI
- [ ] Other (describe)

## Invariant check

Non-negotiable per [AGENTS.md](../AGENTS.md). Confirm:

- [ ] No browser network fetches, CDNs, or new JS dependencies introduced; optional Python Workspace collection follows its documented boundaries
- [ ] No JS framework; D3 stays confined to the graph view
- [ ] Output stays descriptive — no grades, scores, or judgments
- [ ] Perf budgets respected (`scripts/perf_check.py` / `perf_browser_check.py` green if plausibly affected)
- [ ] Vendored files (`adapters/*`, `input/{loader,detect,shell_out}.py`) untouched — or the sdr-grader parity plan is stated below
- [ ] No customer snapshots, identifiers, names, owners, formulas, source paths, or other private corpus data added

## Tests

- [ ] `uv run pytest` passes locally (browser tests running, not skipped)
- [ ] The non-browser Python suite passes with at least 99% combined line-and-branch coverage
- [ ] `uv run ruff check`, `uv run ruff format --check`, `uv run mypy` and `uv run ast-grep scan src` pass
- [ ] A bug fix has a general guard, and a row in [docs/GUARDRAILS.md](../docs/GUARDRAILS.md)
- [ ] `uv run python scripts/check_markdown_links.py` and `scripts/check_workflow_policy.py` pass

## Notes for the reviewer

<!-- Anything non-obvious: a subtle invariant relied on, a fixture that
needed updating, a follow-up you intend to file. -->
