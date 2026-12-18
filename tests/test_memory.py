"""Unit tests for the memory subsystem."""

from __future__ import annotations

import json
from pathlib import Path
from memory.store import Memory


def test_memory_defaults(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    assert mem.data["corrections"] == {}
    assert mem.data["favourite_folders"] == {}
    assert mem.data["app_aliases"] == {}


def test_memory_aliases(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)

    mem.set_app_alias("browser", "chrome.exe")
    assert mem.get_app_alias("browser") == "chrome.exe"
    assert mem.get_app_alias("BROWSER") == "chrome.exe"

    # Reload from disk to verify persistence
    mem_loaded = Memory(filepath=mem_file)
    assert mem_loaded.get_app_alias("browser") == "chrome.exe"


def test_memory_folders(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)

    mem.set_favourite_folder("work", "C:/Projects/Work")
    assert mem.get_favourite_folder("work") == "C:/Projects/Work"
    assert mem.get_favourite_folder("WORK") == "C:/Projects/Work"


def test_memory_corrections(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)

    mem.set_correction("open no pad", "open notepad")
    assert mem.get_correction("open no pad") == "open notepad"
    assert mem.get_correction("OPEN NO PAD") == "open notepad"


def test_memory_persists_facts_and_macros(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    mem.data["facts"]["dog"] = "Bruno"
    mem.data["macros"]["morning"] = [{"tool": "get_datetime", "args": {"query_type": "date"}}]
    mem.save()

    # Reload into a brand new Memory instance
    reloaded = Memory(filepath=mem_file)
    assert reloaded.data["facts"]["dog"] == "Bruno"
    assert reloaded.data["macros"]["morning"] == [{"tool": "get_datetime", "args": {"query_type": "date"}}]
    # No leftover temp file after atomic replace
    assert not mem_file.with_name(f".{mem_file.name}.tmp").exists()


def test_memory_blocks_secrets_and_enforces_caps(tmp_path, monkeypatch):
    import pytest
    from memory.store import MAX_FACTS_COUNT, is_sensitive_secret

    mem = Memory(filepath=tmp_path / "memory.json")

    with pytest.raises(ValueError, match="secrets"):
        mem.set_fact("my password", "hunter2")

    with pytest.raises(ValueError, match="secrets"):
        mem.set_fact("token", "sk-ant-api03-secretvalue123456")

    monkeypatch.setenv("MXB_API_KEY", "super_live_secret_token_99")
    assert is_sensitive_secret("note", "key is super_live_secret_token_99") is True

    # Verify cap enforcement
    for i in range(MAX_FACTS_COUNT + 15):
        mem.set_fact(f"fact_{i}", f"val_{i}")
    assert len(mem.data["facts"]) == MAX_FACTS_COUNT
    assert "fact_0" not in mem.data["facts"]
    assert f"fact_{MAX_FACTS_COUNT + 14}" in mem.data["facts"]
