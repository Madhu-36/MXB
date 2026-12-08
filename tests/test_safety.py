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


def test_legacy_write_note_rejects_traversal_and_reserved_names(tmp_path, monkeypatch):
    """Ensure legacy write_note skill validates paths and rejects traversal / reserved names."""
    import re
    from memory.store import Memory
    from skills.base import SkillContext
    from skills.notes import write_note

    monkeypatch.setattr(config, "DEFAULT_SAVE_DIR", tmp_path)
    mem = Memory(filepath=tmp_path / "mem.json")
    ctx = SkillContext(memory=mem)

    pattern = re.compile(
        r"(?:write|create|save)\s+(?:a\s+)?(?:note|file)\s+(?:called|named|as)\s+"
        r"(.+?)\s+(?:in\s+(.+?)\s+)?(?:with|containing|that says|saying)\s+(.+)",
        re.IGNORECASE,
    )

    m_trav = pattern.search("write note called ../../Windows/evil.txt with pwned")
    res_trav = write_note(m_trav, ctx)
    assert res_trav.success is False
    assert "safely" in res_trav.reply.lower()

    m_res = pattern.search("write note called CON with hello")
    res_con = write_note(m_res, ctx)
    assert res_con.success is False
    assert "reserved" in res_con.reply.lower()


def test_launch_executable_rejects_shell_injection_and_uses_no_shell():
    """Verify launch_executable rejects shell metacharacters and disables shell=True."""
    from unittest.mock import patch, MagicMock
    import pytest
    from safety.app_finder import launch_executable

    with pytest.raises(ValueError, match="unsafe executable"):
        launch_executable("notepad.exe & calc.exe")

    with pytest.raises(ValueError, match="cannot be empty"):
        launch_executable("   ")

    mock_proc = MagicMock()
    with patch("subprocess.Popen", return_value=mock_proc) as mock_popen, \
         patch("shutil.which", return_value=r"C:\Program Files\App\app.exe"):
        launch_executable(r"C:\Program Files\App\app.exe")
        args, kwargs = mock_popen.call_args
        assert args[0] == [r"C:\Program Files\App\app.exe"]
        assert kwargs.get("shell") is False
