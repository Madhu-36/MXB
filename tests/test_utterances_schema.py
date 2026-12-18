"""Schema and integrity validation tests for the tests/utterances.json evaluation dataset."""

from __future__ import annotations

import json
from pathlib import Path

from skills import get_all_tools, load_all_skills


def test_utterances_dataset_exists_and_meets_requirements():
    dataset_path = Path(__file__).resolve().parent / "utterances.json"
    assert dataset_path.exists()

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    assert isinstance(cases, list)
    assert len(cases) >= 30

    load_all_skills()
    registered_tools = set(get_all_tools().keys())

    categories = set()
    ids = set()
    for item in cases:
        assert "id" in item and item["id"] not in ids
        ids.add(item["id"])
        assert item.get("utterance", "").strip()
        assert "category" in item
        categories.add(item["category"])
        assert isinstance(item.get("expected_tools"), list)
        for tool_name in item["expected_tools"]:
            assert tool_name in registered_tools, f"Case {item['id']} references unknown tool {tool_name}"

    for required_cat in ("standard", "sloppy_speech", "stt_error", "pronoun_followup", "correction", "missing_info", "blocked_or_impossible"):
        assert required_cat in categories
