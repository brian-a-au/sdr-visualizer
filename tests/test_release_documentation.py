"""Durable launch-documentation and release-rubric regressions."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from conftest import extract_payload

from sdr_visualizer import __version__

REPO = Path(__file__).resolve().parent.parent


def test_readme_keeps_live_test_badge_without_fixed_numeric_count():
    readme = (REPO / "README.md").read_text(encoding="utf-8")

    assert "actions/workflows/test.yml/badge.svg" in readme
    assert not re.search(r"shields\.io/badge/tests-[0-9]", readme)


def test_readme_distinguishes_saved_and_live_input_contracts():
    readme = (REPO / "README.md").read_text(encoding="utf-8")

    for phrase in (
        "Saved snapshots",
        "Live CJA",
        "Live AA",
        "authentication",
        "PATH",
        "generator may require a newer Python version",
    ):
        assert phrase in readme
    assert "docs/CATALOG.md#live-modes" in readme
    catalog = (REPO / "docs" / "CATALOG.md").read_text(encoding="utf-8")
    assert "--include-all-inventory" in catalog
    for text in (readme, catalog):
        assert "cja_auto_sdr dv_prod_web --format json --output - | sdr-visualizer -" not in text


def test_catalog_guide_scopes_aa_live_mode_to_the_normalized_catalog():
    catalog = (REPO / "docs" / "CATALOG.md").read_text(encoding="utf-8")
    live_modes = catalog.split("## Live modes", 1)[1].split("### Credentials", 1)[0]
    live_aa = " ".join(live_modes.split("Live AA mode uses", 1)[1].split())

    assert "reads the generator's JSON snapshot from stdout" in live_aa
    assert "supported normalized component catalog" in live_aa
    assert "Keep the original generator snapshot" in live_aa
    assert "platform-specific details that the visualizer does not embed" in live_aa
    assert "complete inventory" not in live_aa


def test_navigation_and_browser_evidence_are_described_precisely():
    for name, phrases in (
        ("README.md", ("two base top-level views", "one conditional top-level view")),
        ("docs/CATALOG.md", ("contextual detail content, not separate navigation",)),
        ("docs/PERFORMANCE.md", ("Chromium and WebKit", "Chromium-only")),
    ):
        text = " ".join((REPO / name).read_text(encoding="utf-8").split())
        for phrase in phrases:
            assert phrase in text, (name, phrase)


def test_readme_troubleshooting_covers_public_failure_modes_and_safe_sharing():
    readme = (REPO / "README.md").read_text(encoding="utf-8")

    for phrase in (
        "## Troubleshooting",
        "not found",
        "authentication or access",
        "600-second timeout",
        "unknown or ambiguous",
        "mixed directory",
        "Exit `0`",
        "Exit `1`",
        "Exit `3`",
        "graph opt-in",
        "does not open automatically",
        "redact",
    ):
        assert phrase in readme


def test_catalog_and_changes_display_limits_remain_distinct():
    product = (REPO / "docs" / "PRODUCT_CONTRACT.md").read_text(encoding="utf-8")
    performance = (REPO / "docs" / "PERFORMANCE.md").read_text(encoding="utf-8")

    for document in (product, performance):
        normalized = " ".join(document.split())
        assert "first 1,000 matching rows render initially" in normalized
        assert "Show all" in normalized
        assert "no more than 1,000 matching changes render" in normalized
        assert "refine" in normalized


def test_adapter_guide_lists_every_platform_extension_seam_and_payload_boundary():
    guide = (REPO / "docs" / "ADAPTER_GUIDE.md").read_text(encoding="utf-8")

    for phrase in (
        "core/models.py",
        "input/detect.py",
        "core/visualizer.py",
        "cli/main.py",
        "docs/payload-schema.json",
        "render/data_payload.py",
        "render/static/visualizer.js",
        "tests/fixtures/",
        "tests/test_adapters_<name>.py",
        "platform_specific is not embedded",
        "CJA component mappings",
    ):
        assert phrase in guide
    assert "The downstream layers need no changes" not in guide


def test_adapter_guide_json_examples_are_strict_json():
    guide = (REPO / "docs" / "ADAPTER_GUIDE.md").read_text(encoding="utf-8")
    examples = re.findall(r"```json\n(.*?)\n```", guide, flags=re.DOTALL)

    assert examples
    for example in examples:
        json.loads(example)


def test_embedded_format_uses_placeholders_and_marks_tree_shapes_illustrative():
    guide = (REPO / "docs" / "EMBEDDED_DATA_FORMAT.md").read_text(encoding="utf-8")
    normalized = " ".join(guide.split())

    assert '"adapter_version":       "<generator-version>"' in guide
    assert '"visualizer_version":    "<visualizer-version>"' in guide
    assert "tree examples below are illustrative" in normalized
    assert "node `kind` values are stable" in normalized
    assert '"visualizer_version":    "0.2.0"' not in guide


def test_changelog_uses_unreleased_to_release_convention_and_complete_links():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    contributing = (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
    guidance = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    normalized_guidance = " ".join(guidance.split())

    assert "[AGENTS.md](AGENTS.md)" in contributing

    assert "## [Unreleased]" in changelog
    assert "## [1.0.5] - 2026-07-31" in changelog
    assert "## [1.0.6] - 2026-08-01" in changelog
    assert (
        f"[{version}]: https://github.com/brian-a-au/sdr-visualizer/releases/tag/v{version}"
        in changelog
    )
    assert (
        f"[Unreleased]: https://github.com/brian-a-au/sdr-visualizer/compare/v{version}...HEAD"
        in changelog
    )
    assert "Keep changes under `Unreleased`" in normalized_guidance
    assert "rename `Unreleased` to the version and release date" in normalized_guidance
    assert "add a fresh empty `Unreleased` section" in normalized_guidance


def test_project_urls_expose_public_discovery_routes():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))

    assert project["project"]["urls"] == {
        "Homepage": "https://brian-a-au.github.io/sdr-visualizer/",
        "Documentation": "https://github.com/brian-a-au/sdr-visualizer#documentation",
        "Repository": "https://github.com/brian-a-au/sdr-visualizer",
        "Changelog": "https://github.com/brian-a-au/sdr-visualizer/blob/main/CHANGELOG.md",
        "Issues": "https://github.com/brian-a-au/sdr-visualizer/issues",
    }


def test_pages_landing_exposes_install_examples_and_authoritative_routes():
    pages = (REPO / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    normalized = " ".join(pages.split())

    for phrase in (
        "uv tool install sdr-visualizer",
        "https://pypi.org/project/sdr-visualizer/",
        "https://github.com/brian-a-au/sdr-visualizer#documentation",
        "https://github.com/brian-a-au/sdr-visualizer",
        "https://github.com/brian-a-au/sdr-visualizer/blob/main/CHANGELOG.md",
        "https://github.com/brian-a-au/sdr-visualizer/issues",
        "https://github.com/brian-a-au/sdr-visualizer/blob/main/SECURITY.md",
        'href="cja-typical.html"',
        'href="aa-typical.html"',
        "current <code>main</code>",
        "may be ahead of the latest PyPI release",
        "PyPI is the authority for released versions",
    ):
        assert phrase in normalized


def test_pages_publishes_and_links_every_committed_example():
    pages = (REPO / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    examples = {path.name for path in (REPO / "examples").glob("*.html")}

    assert re.search(r"^\s*cp examples/\*\.html _site/$", pages, re.M)
    assert examples
    for name in examples:
        assert f'href="{name}"' in pages
        assert f"(https://brian-a-au.github.io/sdr-visualizer/{name})" in readme


def test_pages_landing_has_a_link_preview_and_an_icon():
    pages = (REPO / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    image = (REPO / "docs" / "screenshot-catalog.png").read_bytes()
    width, height = (int.from_bytes(image[start : start + 4], "big") for start in (16, 20))

    assert "cp docs/screenshot-catalog.png _site/preview.png" in pages
    assert 'content="https://brian-a-au.github.io/sdr-visualizer/preview.png"' in pages
    assert f'property="og:image:width" content="{width}"' in pages
    assert f'property="og:image:height" content="{height}"' in pages
    assert "cat > _site/icon.svg" in pages
    assert 'rel="icon" type="image/svg+xml" href="icon.svg"' in pages


def test_derived_kind_public_documentation_matches_sparse_contract():
    document = (REPO / "docs" / "EMBEDDED_DATA_FORMAT.md").read_text(encoding="utf-8")

    assert '"derived_kind":   "dimension" | "metric"' in document
    assert "only for CJA derived fields" in document
    assert "omitted for undeclared or legacy derived fields" in document
    assert "omitted from every non-derived component" in document


TIERS = ("Patch", "Minor", "Full")
TIER_TEMPLATES = {
    "Patch": "RELEASE_RECORD_PATCH.md",
    "Minor": "RELEASE_RECORD_MINOR.md",
    "Full": "RELEASE_EVIDENCE_TEMPLATE.md",
}
TIER_NEEDS = (
    "Every job and step of `release.yml` passes",
    "Required pull request checks pass",
    "Changelog, version files and lock agree",
    "Owner's go for the exact commit, before the tag",
    "PyPI and GitHub release digests match `SHA256SUMS` after publication",
    "Link to the record of the previous release",
    "Check for each minor trigger that applies",
    "Fresh generator snapshots, the private corpus run and the upstream freshness check",
    "Sibling parity review",
    "Live check by the owner",
    "Runtime dependency export and audit",
    "README sharing review",
    "Package page, project URL and Pages checks after publication",
    "Filled evidence matrix R1 to R37",
    "Three separate decisions with their own times",
    "Announcement",
    "Record template",
    "When the record is due",
)
MINOR_TRIGGERS = ("Input", "Shared code", "Adobe", "Dependencies", "Sharing", "Public pages")


def _releasing():
    return (REPO / "docs" / "RELEASING.md").read_text(encoding="utf-8")


def _section(text, heading):
    """Return one level-2 section, from its heading to the next level-2 heading."""
    assert len(re.findall(rf"^## {re.escape(heading)}$", text, flags=re.MULTILINE)) == 1
    body = text.split(f"\n## {heading}\n", 1)[1]
    return re.split(r"^## ", body, maxsplit=1, flags=re.MULTILINE)[0]


def _table_rows(text, first_header):
    lines = text.split(f"| {first_header} |", 1)[1].splitlines()[2:]
    rows = []
    for line in lines:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return rows


def test_release_tiers_are_three_in_order_with_a_tier_test():
    releasing = _releasing()
    headings = re.findall(r"^## (.+)$", releasing, flags=re.MULTILINE)
    assert headings == ["Release tiers", "Patch tier", "Minor tier", "Full tier"]
    tiers = _section(releasing, "Release tiers")
    for heading in ("### Tier test", "### What each tier needs", "### Rules for every tier"):
        assert heading in tiers
    test = tiers.split("### Tier test", 1)[1].split("### What each tier needs", 1)[0]
    for phrase in ("**full tier**", "**minor tier**", "**patch tier**", "take the higher tier"):
        assert phrase in test
    for phrase in (
        "The tier is not set by the version number, and it does not set the version\nnumber.",
        "The record names the tier.",
    ):
        assert phrase in tiers, phrase


def test_tier_table_is_complete_and_names_each_record_template():
    tiers = _section(_releasing(), "Release tiers")
    header = tiers.split("| Need |", 1)[1].splitlines()[0]
    assert [cell.strip() for cell in header.strip().strip("|").split("|")] == [
        f"{tier} tier" for tier in TIERS
    ]
    rows = _table_rows(tiers, "Need")
    assert [row[0] for row in rows] == [
        next(row[0] for row in rows if row[0].startswith(need)) for need in TIER_NEEDS
    ]
    assert len(rows) == len(TIER_NEEDS)
    for row in rows:
        assert len(row) == 4 and all(row), row
    templates = next(row for row in rows if row[0] == "Record template")
    for cell, tier in zip(templates[1:], TIERS, strict=True):
        assert TIER_TEMPLATES[tier] in cell


def test_each_tier_section_names_its_record_template_and_the_template_exists():
    releasing = _releasing()
    for tier in TIERS:
        name = TIER_TEMPLATES[tier]
        assert name in _section(releasing, f"{tier} tier")
        assert (REPO / "docs" / name).is_file()


def test_patch_record_holds_the_ten_required_lines():
    template = (REPO / "docs" / "RELEASE_RECORD_PATCH.md").read_text(encoding="utf-8")
    block = template.split("```text\n", 1)[1].split("```", 1)[0].splitlines()
    assert len(block) == 10
    for field in (
        "Tier: patch tier",
        "the version number does not set the tier",
        "Commit:",
        "Tag:",
        "Release workflow run:",
        "Digest check:",
        "Owner's go:",
        "Previous release record:",
        "Set aside:",
        "Record posted:",
        "announcement:",
    ):
        assert any(field in line for line in block), field


def test_minor_record_lists_every_trigger_of_the_checklist():
    minor = _section(_releasing(), "Minor tier")
    triggers = [row[0] for row in _table_rows(minor, "Trigger")]
    assert triggers == list(MINOR_TRIGGERS)
    template = (REPO / "docs" / "RELEASE_RECORD_MINOR.md").read_text(encoding="utf-8")
    for trigger in triggers:
        assert f"- {trigger}: applied or did not apply" in template
    for field in (
        "Tier: minor tier",
        "the version number does not set the tier",
        "Owner's go:",
        "Previous release record:",
        "Set aside:",
        "Digest check:",
    ):
        assert field in template


def test_full_record_template_names_the_tier_and_the_solo_owner():
    template = (REPO / "docs" / "RELEASE_EVIDENCE_TEMPLATE.md").read_text(encoding="utf-8")
    assert "| Tier (full tier; not set by the version number) | pending |" in template
    assert "| One person holds every role (yes, or the names) | pending |" in template


def _trigger_rows():
    minor = _section(_releasing(), "Minor tier")
    return {
        row[0].lower(): set(re.findall(r"R\d+", row[3])) for row in _table_rows(minor, "Trigger")
    }


def test_minor_triggers_and_matrix_rows_agree_both_ways():
    """A matrix row that names a trigger is listed under that trigger, and the reverse."""
    full = _section(_releasing(), "Full tier")
    named = {trigger: set() for trigger in _trigger_rows()}
    for line in re.findall(r"^\| R\d+ .*$", full, flags=re.MULTILINE):
        number = re.match(r"\| (R\d+) ", line).group(1)
        needed = line.strip().strip("|").split(" | ")[2]
        for trigger in re.findall(r"the ([a-zA-Z ]+?) trigger", needed):
            assert trigger.lower() in named, (number, trigger)
            named[trigger.lower()].add(number)
    assert named == _trigger_rows()


def test_tier_table_minor_column_agrees_with_the_triggers():
    """Each trigger has one row in the tier table, and no item is named twice."""
    rows = _table_rows(_section(_releasing(), "Release tiers"), "Need")
    minor_cells = [row[2].lower() for row in rows]
    for trigger in _trigger_rows():
        assert minor_cells.count(f"when the {trigger} trigger applies") == 1, trigger
    for cell in minor_cells:
        for trigger in re.findall(r"the ([a-zA-Z ]+?) trigger applies", cell):
            assert trigger.lower() in _trigger_rows(), cell
    for item in (
        "private corpus",
        "upstream freshness",
        "Pages",
        "Sibling parity",
        "audit",
        "README sharing",
        "settings inspection",
        "artifact retention",
    ):
        assert sum(item in row[0] for row in rows) == 1, item


def test_release_commit_alone_sets_off_no_trigger():
    minor = _section(_releasing(), "Minor tier")
    assert "the project metadata other than the version" in minor
    assert "The release commit alone sets off no trigger." in minor
    assert "A change to `uv.lock` alone does not set off the dependencies" in minor


def test_docs_that_restate_the_release_rules_name_the_tiers():
    agents = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    contributing = (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "re-inspect repository settings and record evidence before each release" not in agents
    assert "A full tier\nrelease also re-inspects the repository settings" in agents
    for text in (agents, contributing):
        assert "version number" in " ".join(text.split())


def test_rules_for_every_tier_keep_gates_records_and_announcement():
    tiers = _section(_releasing(), "Release tiers")
    for phrase in (
        "No tier skips, weakens or reorders a job or a step",
        "Collect\n  Workspace usage from the installed wheel",
        "one person may hold all of them",
        "No rule is set aside without a word in the record",
        "its record names the conflict and the\n  owner's decision",
        "before the next\n  release is tagged",
        "Every record holds the digest check after\n  publication",
        "An announcement is a separate decision in every tier",
        "stay on for every release",
    ):
        assert phrase in tiers, phrase
    contract = (REPO / "docs" / "PRODUCT_CONTRACT.md").read_text(encoding="utf-8")
    assert "loosening a published performance budget is a breaking change" in contract
    workflow = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "name: Collect Workspace usage from the installed wheel" in workflow


def test_release_matrix_has_one_row_for_each_closure_requirement():
    """The full tier keeps every requirement row, and each row names its tiers."""
    full = _section(_releasing(), "Full tier")
    for number in range(1, 38):
        rows = re.findall(rf"^\| R{number} .*$", full, flags=re.MULTILINE)
        assert len(rows) == 1, number
        needed = rows[0].strip().strip("|").split(" | ")[2]
        assert needed.startswith(("every tier", "minor when", "full")), rows[0]
    template = (REPO / "docs" / "RELEASE_EVIDENCE_TEMPLATE.md").read_text(encoding="utf-8")
    names = re.findall(r"^\| (R\d+ [^|]+) \|", full, flags=re.MULTILINE)
    assert re.findall(r"^\| (R\d+ [^|]+) \| pending \|$", template, flags=re.MULTILINE) == names


def test_the_checklist_names_sections_that_the_template_has():
    """The checklist keeps the rules and sends the reader to the template for the forms."""
    template = (REPO / "docs" / "RELEASE_EVIDENCE_TEMPLATE.md").read_text(encoding="utf-8")
    for name in (
        "Candidate identity",
        "Assigned roles",
        "Fresh and historical corpus aggregate",
        "Authoritative artifact and retention",
        "Historical findings",
    ):
        assert f'"{name}"' in _releasing(), name
        assert f"\n## {name}\n" in template, name


def test_release_rubric_freezes_durable_record_and_four_reopen_classes():
    full = _section(_releasing(), "Full tier")

    for phrase in (
        "critical security vulnerability",
        "data loss on a normal supported path",
        "broken installation or publication",
        "regression introduced by the current patch release",
        "supplemental, not authoritative",
        "durable release-PR permalinks",
        "candidate GO after the complete pre-publication matrix",
        "tag authorization after the exact candidate",
        "this is also the publication decision",
        "public-verification evidence plus announcement GO",
    ):
        assert phrase in full, phrase
    assert "v1.0.6 closure patch" not in _releasing()


def test_release_rubric_covers_public_surfaces_generically():
    full = _section(_releasing(), "Full tier")

    for phrase in (
        "current candidate version",
        "wheel and source distribution long descriptions",
        "Warehouse-rendered long description",
        "project URLs",
        "Pages deployment SHA",
        "examples track current `main`",
        "diff-backed N/A",
        "upstream-freshness",
    ):
        assert phrase in full


def test_current_metadata_lock_and_changelog_are_synchronized():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    lock = (REPO / "uv.lock").read_text(encoding="utf-8")
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    version = project["project"]["version"]

    assert __version__ == version
    assert f'name = "sdr-visualizer"\nversion = "{version}"' in lock
    assert re.search(rf"^## \[{re.escape(version)}] - \d{{4}}-\d{{2}}-\d{{2}}$", changelog, re.M)


def test_generated_examples_embed_the_current_project_version():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    version = project["project"]["version"]

    for name in ("cja-typical.html", "aa-typical.html", "cja-changes.html", "cja-trend.html"):
        html = (REPO / "examples" / name).read_text(encoding="utf-8")
        assert extract_payload(html)["meta"]["visualizer_version"] == version, name


def test_readme_performance_section_names_the_published_limits():
    text = (REPO / "README.md").read_text(encoding="utf-8")
    section = " ".join(text.split("## Performance budget", 1)[1].split("\n## ", 1)[0].split())
    performance = " ".join((REPO / "docs/PERFORMANCE.md").read_text(encoding="utf-8").split())
    assert "up to 10,000 components and 8,000 reference edges" in section
    assert "through 10,000 components and 8,000 reference edges" in performance
    assert "docs/PERFORMANCE.md" in section


def test_the_tag_publishes_and_no_document_asks_for_an_approval():
    """No person approves the upload; the docs name the gates that replace it."""
    releasing = _releasing()
    tiers = _section(releasing, "Release tiers")
    for phrase in (
        "the workflow uploads to PyPI\n  with no further approval",
        "No person approves the `pypi` environment",
        "the upload job\n  needs all of them",
        "`verify-publication`",
    ):
        assert phrase in tiers, phrase
    patch = _section(releasing, "Patch tier")
    assert "publishes\n   with no further approval" in patch
    documents = [
        releasing,
        (REPO / "AGENTS.md").read_text(encoding="utf-8"),
        (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8"),
        *((REPO / "docs" / name).read_text(encoding="utf-8") for name in TIER_TEMPLATES.values()),
    ]
    for text in documents:
        flat = " ".join(text.split())
        for phrase in (
            "owner approves the `pypi` environment",
            "PyPI environment reviewer",
            "PyPI publication approval",
            "PyPI environment approval",
            "Grant the protected PyPI environment",
        ):
            assert phrase not in flat, phrase
    full = _section(releasing, "Full tier")
    assert "three separately timestamped decisions" in full
    assert "four separately timestamped decisions" not in full
