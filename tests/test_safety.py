"""Unit tests for the safety subsystem: whitelist, permissions, and logging."""

from __future__ import annotations

import json
from pathlib import Path
from safety.logger import log_action
from safety.permissions import PermissionTier, check_app_allowed, requires_confirmation
import config


def test_permission_tiers():
    assert requires_confirmation(PermissionTier.ASK_FIRST) is True
    assert requires_confirmation(PermissionTier.SAFE_ACTION) is False
    assert requires_confirmation(PermissionTier.READ_ONLY) is False


def test_check_app_allowed_whitelisted():
    allowed, exe = check_app_allowed("notepad")
    assert allowed is True
    assert exe == "notepad"


def test_check_app_allowed_alias():
    allowed, exe = check_app_allowed("calculator")
    assert allowed is True
    assert exe == "calc"


def test_check_app_allowed_blocked():
    allowed, exe = check_app_allowed("cmd_malware.exe")
    assert allowed is False


def test_check_app_allowed_custom_whitelist():
    custom = {"my_custom_tool"}
    allowed, exe = check_app_allowed("my_custom_tool", custom_whitelist=custom)
    assert allowed is True
    assert exe == "my_custom_tool"


def test_log_action(tmp_path, monkeypatch):
    test_log = tmp_path / "action_log.jsonl"
    monkeypatch.setattr(config, "LOG_FILE", test_log)

    log_action("test_event", {"param": 123})
    assert test_log.exists()

    content = test_log.read_text(encoding="utf-8").strip()
    entry = json.loads(content)
    assert entry["action"] == "test_event"
    assert entry["details"]["param"] == 123
    assert "timestamp" in entry
