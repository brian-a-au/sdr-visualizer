"""The review script is a copy of the shared script of the Dependabot standard."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def test_review_script_matches_the_standard():
    source = json.loads((SCRIPTS / "dependabot_review.SOURCE.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256((SCRIPTS / "dependabot_review.py").read_bytes()).hexdigest()
    assert digest == source["sha256"]
