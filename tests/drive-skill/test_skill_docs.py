"""The skill's instructions must match the layout: no zones, no .RULES.md."""

import re

import pytest
from conftest import SKILL

DOCS = [SKILL / "SKILL.md", SKILL / "references" / "raw-api-access.md"]


def test_rules_files_are_gone():
    assert list(SKILL.rglob(".RULES.md")) == []


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_docs_name_no_zones_or_rules_file(doc):
    text = doc.read_text()
    for gone in ("--zone", ".RULES.md", "bootstrap", "init-project", "prune"):
        assert gone not in text, gone
    assert not re.search(r"\bzones?\b", text.replace("drive-zone-map", ""))


def test_skill_states_the_layout():
    assert "hermes-artifacts/<project>/<files>" in DOCS[0].read_text()
