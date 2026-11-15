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
