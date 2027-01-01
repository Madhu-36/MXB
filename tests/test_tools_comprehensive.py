"""Comprehensive unit and verification tests for all individual modular tools in skills/.

Covers execution, argument schemas, verify functions, edge cases, error handling,
and dry-run behavior for all 24 registered tools.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import config
from memory.store import Memory
from skills import get_all_tools, load_all_skills
from skills.base import RiskTier, ToolExecutionContext, ToolResult
from skills.tool_get_datetime import get_datetime
from skills.tool_write_file import write_file, verify_write_file
from skills.tool_read_file import read_file
from skills.tool_list_dir import list_dir
from skills.tool_delete_file import delete_file, verify_delete
from skills.tool_move_or_rename_file import move_or_rename_file, verify_move
from skills.tool_open_app import open_app, verify_open_app
from skills.tool_open_url import open_url
from skills.tool_type_text import type_text
from skills.tool_press_keys import press_keys
from skills.tool_focus_window import focus_window
from skills.tool_get_active_window import get_active_window
from skills.tool_clipboard_set import clipboard_set
from skills.tool_clipboard_get import clipboard_get
from skills.tool_set_timer import set_timer
from skills.tool_set_reminder import set_reminder
from skills.tool_remember import remember
from skills.tool_forget import forget
from skills.tool_save_macro import save_macro
from skills.tool_run_macro import run_macro
from skills.tool_ask_user import ask_user
from skills.tool_answer import answer
from skills.tool_set_address_term import set_address_term


@pytest.fixture
def memory(tmp_path):
    mem_file = tmp_path / "memory.json"
    mem = Memory(filepath=mem_file)
    mem.data.setdefault("favourite_folders", {})["tmp"] = str(tmp_path)
    return mem


@pytest.fixture
def context(memory):
    mock_speaker = MagicMock()
    return ToolExecutionContext(memory=memory, speaker=mock_speaker)


# ---------------------------------------------------------------------------
# 1. Datetime Tool Tests
# ---------------------------------------------------------------------------

def test_tool_get_datetime_date(context):
    res = get_datetime({"query_type": "date"}, context)
    assert res.success is True
    assert "Today is" in res.message


def test_tool_get_datetime_time(context):
    res = get_datetime({"query_type": "time"}, context)
    assert res.success is True
    assert "Current time is" in res.message


def test_tool_get_datetime_day(context):
    res = get_datetime({"query_type": "day"}, context)
    assert res.success is True
    assert "Today is" in res.message


def test_tool_get_datetime_tomorrow(context):
    res = get_datetime({"query_type": "tomorrow"}, context)
    assert res.success is True
    assert "Tomorrow is" in res.message


@pytest.mark.parametrize("day_name", ["friday", "monday", "wednesday", "sunday"])
def test_tool_get_datetime_relative_weekdays(context, day_name):
    res = get_datetime({"query_type": "relative", "relative_day": day_name}, context)
    assert res.success is True
    assert f"Next {day_name.capitalize()} is" in res.message


# ---------------------------------------------------------------------------
# 2. File Operations (Write, Read, List, Delete, Move)
# ---------------------------------------------------------------------------

def test_tool_write_file_new_and_verify(context, tmp_path):
    target = tmp_path / "test_file.txt"
    res = write_file({"filepath": str(target), "content": "Hello world!"}, context)
    assert res.success is True
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "Hello world!"
    assert verify_write_file({"filepath": str(target)}, res, context) is True


def test_tool_write_file_nested_directory(context, tmp_path):
    nested_target = tmp_path / "sub" / "folder" / "deep.txt"
    res = write_file({"filepath": str(nested_target), "content": "Nested deep"}, context)
    assert res.success is True
    assert nested_target.exists()
    assert nested_target.read_text(encoding="utf-8") == "Nested deep"


def test_tool_write_file_dry_run(context, tmp_path):
    target = tmp_path / "should_not_exist.txt"
    context.dry_run = True
    res = write_file({"filepath": str(target), "content": "Dry run data"}, context)
    assert res.success is True
    assert not target.exists()
    assert verify_write_file({"filepath": str(target)}, res, context) is True


def test_tool_write_file_outside_allowed_roots(context):
    bad_target = r"C:\Windows\System32\malicious.txt"
    res = write_file({"filepath": bad_target, "content": "Bad"}, context)
    assert res.success is False
    assert "outside allowed" in res.error.lower()


def test_tool_write_file_overwrite_denied(context, tmp_path):
    target = tmp_path / "existing.txt"
    target.write_text("Original content", encoding="utf-8")

    # Confirm callback returns False (denied)
    context.confirm_callback = lambda prompt: False
    res = write_file({"filepath": str(target), "content": "New content"}, context)
    assert res.success is False
    assert "denied" in res.error.lower() or "overwrite" in res.error.lower()
    assert target.read_text(encoding="utf-8") == "Original content"


def test_tool_write_file_overwrite_approved(context, tmp_path):
    target = tmp_path / "existing.txt"
    target.write_text("Original content", encoding="utf-8")

    # Confirm callback returns True (approved)
    context.confirm_callback = lambda prompt: True
    res = write_file({"filepath": str(target), "content": "Overwritten content"}, context)
    assert res.success is True
    assert target.read_text(encoding="utf-8") == "Overwritten content"
    assert verify_write_file({"filepath": str(target), "content": "Overwritten content"}, res, context) is True


def test_tool_write_file_verify_fails_on_denied_overwrite_and_bad_types(context, tmp_path):
    target = tmp_path / "locked.txt"
    target.write_text("Keep intact", encoding="utf-8")

    context.confirm_callback = lambda prompt: False
    res_denied = write_file({"filepath": str(target), "content": "Replaced"}, context)
    assert res_denied.success is False
    # Regression guard: verify_write_file must return False when write_file failed even though file exists on disk
    assert verify_write_file({"filepath": str(target), "content": "Replaced"}, res_denied, context) is False

    bad_content = write_file({"filepath": str(target), "content": 12345}, context)
    assert bad_content.success is False
    assert "string" in bad_content.error.lower()

    bad_path = write_file({"filepath": "   ", "content": "ok"}, context)
    assert bad_path.success is False
    assert "path" in bad_path.error.lower()


def test_tool_read_file_existing(context, tmp_path):
    target = tmp_path / "read_target.txt"
    target.write_text("Sample read contents", encoding="utf-8")

    res = read_file({"filepath": str(target)}, context)
    assert res.success is True
    assert res.output == "Sample read contents"


def test_tool_read_file_truncation(context, tmp_path):
    target = tmp_path / "long_file.txt"
    target.write_text("A" * 500, encoding="utf-8")

    res = read_file({"filepath": str(target), "max_chars": 100}, context)
    assert res.success is True
    assert len(res.output) == 100
    assert "Truncated to 100 chars" in res.message


def test_tool_read_file_not_found(context, tmp_path):
    target = tmp_path / "non_existent.txt"
    res = read_file({"filepath": str(target)}, context)
    assert res.success is False
    assert "not found" in res.error.lower() or "does not exist" in res.message.lower()


def test_tool_read_file_is_directory(context, tmp_path):
    sub_dir = tmp_path / "sub_dir"
    sub_dir.mkdir()
    res = read_file({"filepath": str(sub_dir)}, context)
    assert res.success is False
    assert "not a file" in res.error.lower()


def test_tool_read_file_outside_allowed_roots(context):
    res = read_file({"filepath": r"C:\Windows\win.ini"}, context)
    assert res.success is False
    assert "outside allowed" in res.error.lower()


def test_tool_read_file_clamps_max_chars_and_rejects_invalid_type(context, tmp_path):
    target = tmp_path / "clamp_test.txt"
    target.write_text("B" * 25000, encoding="utf-8")

    bad = read_file({"filepath": str(target), "max_chars": "not-a-number"}, context)
    assert bad.success is False
    assert "max_chars" in bad.error.lower()

    bad_bool = read_file({"filepath": str(target), "max_chars": True}, context)
    assert bad_bool.success is False

    clamped_low = read_file({"filepath": str(target), "max_chars": 0}, context)
    assert clamped_low.success is True
    assert len(clamped_low.output) == 1

    clamped_high = read_file({"filepath": str(target), "max_chars": 999999}, context)
    assert clamped_high.success is True
    assert len(clamped_high.output) == 20000
    assert "Truncated to 20000 chars" in clamped_high.message


def test_tool_read_file_rejects_binary_nul_file(context, tmp_path):
    binary_file = tmp_path / "blob.bin"
    binary_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

    res = read_file({"filepath": str(binary_file)}, context)
    assert res.success is False
    assert "binary" in res.error.lower()


def test_tool_list_dir_existing(context, tmp_path):
    (tmp_path / "file1.txt").write_text("1")
    (tmp_path / "file2.txt").write_text("2")
    (tmp_path / "sub_folder").mkdir()

    res = list_dir({"dirpath": str(tmp_path)}, context)
    assert res.success is True
    assert any("file1.txt" in entry for entry in res.output)
    assert any("file2.txt" in entry for entry in res.output)
    assert any("sub_folder" in entry for entry in res.output)


def test_tool_list_dir_empty(context, tmp_path):
    empty_dir = tmp_path / "empty_folder"
    empty_dir.mkdir()

    res = list_dir({"dirpath": str(empty_dir)}, context)
    assert res.success is True
    assert res.output == []
    assert "0 items" in res.message


def test_tool_list_dir_not_found(context, tmp_path):
    missing_dir = tmp_path / "missing_folder"
    res = list_dir({"dirpath": str(missing_dir)}, context)
    assert res.success is False
    assert "does not exist" in res.error.lower() or "not found" in res.message.lower()


def test_tool_list_dir_outside_allowed_roots(context):
    res = list_dir({"dirpath": r"C:\Windows\System32"}, context)
    assert res.success is False
    assert "outside allowed" in res.error.lower()


def test_tool_list_dir_defaults_to_default_save_dir_and_sorts(context, tmp_path, monkeypatch):
    import config

    monkeypatch.setattr(config, "DEFAULT_SAVE_DIR", tmp_path)
    monkeypatch.setattr(config, "ALLOWED_ROOTS", list(config.ALLOWED_ROOTS) + [tmp_path])
    context.memory.data["favourite_folders"] = {}

    (tmp_path / "zebra.txt").write_text("z")
    (tmp_path / "alpha.txt").write_text("a")
    (tmp_path / "BetaDir").mkdir()

    res = list_dir({}, context)
    assert res.success is True
    assert res.output == ["[DIR] BetaDir", "[FILE] alpha.txt", "[FILE] zebra.txt"]


def test_tool_list_dir_caps_display_with_more_notice(context, tmp_path):
    for i in range(35):
        (tmp_path / f"item_{i:02d}.txt").write_text("x")

    res = list_dir({"dirpath": str(tmp_path)}, context)
    assert res.success is True
    assert len(res.output) == 35
    assert "35 items" in res.message
    assert "...and 5 more items." in res.message


def test_tool_list_dir_permission_error(context, tmp_path):
    with patch("pathlib.Path.iterdir", side_effect=PermissionError("locked")):
        res = list_dir({"dirpath": str(tmp_path)}, context)
        assert res.success is False
        assert "permission denied" in res.error.lower()


def test_tool_delete_file_success(context, tmp_path):
    target = tmp_path / "to_delete.txt"
    target.write_text("garbage")

    def mock_recycle(path):
        p = Path(path)
        if p.exists():
            p.unlink()
        return True

    with patch("skills.tool_delete_file._send_to_recycle_bin", side_effect=mock_recycle):
        res = delete_file({"filepath": str(target)}, context)
        assert res.success is True
        assert verify_delete({"filepath": str(target)}, res, context) is True
        assert not target.exists()


def test_tool_delete_file_dry_run(context, tmp_path):
    target = tmp_path / "keep_me.txt"
    target.write_text("keep")
    context.dry_run = True

    res = delete_file({"filepath": str(target)}, context)
    assert res.success is True
    assert target.exists()
    assert verify_delete({"filepath": str(target)}, res, context) is True


def test_tool_delete_file_not_found(context, tmp_path):
    missing = tmp_path / "never_existed.txt"
    res = delete_file({"filepath": str(missing)}, context)
    assert res.success is False
    assert "not found" in res.error.lower()
    assert verify_delete({"filepath": str(missing)}, res, context) is False


def test_tool_delete_file_refuses_directory(context, tmp_path):
    folder = tmp_path / "important_folder"
    folder.mkdir()
    (folder / "keep.txt").write_text("do not wipe", encoding="utf-8")

    with patch("skills.tool_delete_file._send_to_recycle_bin") as mock_recycle:
        res = delete_file({"filepath": str(folder)}, context)
        assert res.success is False
        assert "directory" in res.error.lower()
        assert folder.exists()
        assert (folder / "keep.txt").exists()
        mock_recycle.assert_not_called()
        assert verify_delete({"filepath": str(folder)}, res, context) is False


def test_tool_move_or_rename_file_rename(context, tmp_path):
    src = tmp_path / "original_name.txt"
    dst = tmp_path / "renamed_name.txt"
    src.write_text("Moving content")

    res = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res.success is True
    assert not src.exists()
    assert dst.exists()
    assert dst.read_text() == "Moving content"
    assert verify_move({"destination_path": str(dst)}, res, context) is True


def test_tool_move_or_rename_file_move_to_subdir(context, tmp_path):
    src = tmp_path / "item.txt"
    dst = tmp_path / "archive" / "item.txt"
    src.write_text("Archived content")

    res = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res.success is True
    assert not src.exists()
    assert dst.exists()


def test_tool_move_or_rename_file_source_missing(context, tmp_path):
    src = tmp_path / "non_existent_source.txt"
    dst = tmp_path / "destination.txt"

    res = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res.success is False
    assert "source file not found" in res.error.lower()


def test_tool_move_or_rename_file_dry_run(context, tmp_path):
    src = tmp_path / "source_file.txt"
    dst = tmp_path / "target_file.txt"
    src.write_text("Content")
    context.dry_run = True

    res = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res.success is True
    assert src.exists()
    assert not dst.exists()
    assert verify_move({"destination_path": str(dst)}, res, context) is True


def test_tool_move_or_rename_file_blocks_overwrite_without_confirm_and_self_move(context, tmp_path):
    src = tmp_path / "src.txt"
    dst = tmp_path / "existing_dst.txt"
    src.write_text("source")
    dst.write_text("important dest")

    # Self move rejected
    res_self = move_or_rename_file({"source_path": str(src), "destination_path": str(src)}, context)
    assert res_self.success is False
    assert "identical" in res_self.error.lower()

    # Overwrite without confirm_callback fails closed
    res_no_confirm = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res_no_confirm.success is False
    assert dst.read_text() == "important dest"

    # Overwrite with denied confirm_callback keeps original files
    context.confirm_callback = lambda p: False
    res_denied = move_or_rename_file({"source_path": str(src), "destination_path": str(dst)}, context)
    assert res_denied.success is False
    assert src.exists()
    assert dst.read_text() == "important dest"


# ---------------------------------------------------------------------------
# 3. Application & URL Tools
# ---------------------------------------------------------------------------

def test_tool_open_app_whitelisted(context):
    mock_proc = MagicMock()
    mock_proc.pid = 9999
    with patch("subprocess.Popen", return_value=mock_proc) as mock_popen, \
         patch("skills.tool_open_app.find_app_path", return_value=r"C:\Windows\notepad.exe"):
        res = open_app({"app_name": "notepad"}, context)
        assert res.success is True
        mock_popen.assert_called_once()
        assert verify_open_app({"app_name": "notepad"}, res, context) is True


def test_tool_open_app_alias(context):
    mock_proc = MagicMock()
    mock_proc.pid = 9998
    context.memory.set_app_alias("calc", "calc.exe")
    with patch("subprocess.Popen", return_value=mock_proc) as mock_popen, \
         patch("skills.tool_open_app.find_app_path", return_value=r"C:\Windows\System32\calc.exe"):
        res = open_app({"app_name": "calc"}, context)
        assert res.success is True
        mock_popen.assert_called_once()


def test_tool_open_app_missing(context):
    # App is whitelisted (e.g. notepad) but cannot be found on disk
    with patch("skills.tool_open_app.find_app_path", return_value=None), \
         patch("skills.tool_open_app.check_app_allowed", return_value=(True, "notepad")):
        res = open_app({"app_name": "notepad"}, context)
        # Should attempt or return error
        assert "notepad" in res.message or not res.success


def test_tool_open_app_unapproved_denied(context):
    context.confirm_callback = lambda p: False
    res = open_app({"app_name": "unknown_app.exe"}, context)
    assert res.success is False
    assert "unapproved" in res.error.lower()


def test_tool_open_app_unapproved_approved(context):
    mock_proc = MagicMock()
    mock_proc.pid = 9997
    context.confirm_callback = lambda p: True
    with patch("subprocess.Popen", return_value=mock_proc), \
         patch("skills.tool_open_app.find_app_path", return_value=r"C:\Custom\unknown_app.exe"):
        res = open_app({"app_name": "unknown_app.exe"}, context)
        assert res.success is True
        assert context.memory.is_app_whitelisted("unknown_app.exe")


def test_tool_open_app_dry_run(context):
    context.dry_run = True
    with patch("subprocess.Popen") as mock_popen:
        res = open_app({"app_name": "notepad"}, context)
        assert res.success is True
        assert "[Dry-Run]" in res.message
        mock_popen.assert_not_called()
        assert verify_open_app({"app_name": "notepad"}, res, context) is True


def test_tool_open_url_valid_https(context):
    with patch("webbrowser.open") as mock_wb:
        res = open_url({"url": "https://github.com/Madhu-36/MXB"}, context)
        assert res.success is True
        mock_wb.assert_called_once_with("https://github.com/Madhu-36/MXB")


def test_tool_open_url_valid_http(context):
    with patch("webbrowser.open") as mock_wb:
        res = open_url({"url": "http://example.com"}, context)
        assert res.success is True
        mock_wb.assert_called_once_with("http://example.com")


@pytest.mark.parametrize("bad_url", [
    "javascript:alert(1)",
    "file:///C:/Windows/System32/calc.exe",
    "data:text/html,<h1>Hack</h1>",
    "powershell.exe -Command dir",
    "ftp://example.com/file",
])
def test_tool_open_url_rejects_unsafe_schemes(context, bad_url):
    with patch("webbrowser.open") as mock_wb:
        res = open_url({"url": bad_url}, context)
        assert res.success is False
        assert "restriction" in res.error.lower() or "only http" in res.error.lower()
        mock_wb.assert_not_called()


def test_tool_open_url_dry_run(context):
    context.dry_run = True
    with patch("webbrowser.open") as mock_wb:
        res = open_url({"url": "https://google.com"}, context)
        assert res.success is True
        assert "[Dry-Run]" in res.message
        mock_wb.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Keyboard & Window Automation Tools
# ---------------------------------------------------------------------------

def test_tool_type_text_focus_matched(context):
    with patch("skills.tool_type_text.type_safely_into_foreground", return_value=(True, "Typed 12 chars")):
        res = type_text({"text": "Hello world!", "expected_app": "notepad"}, context)
        assert res.success is True
        assert "Typed 12 chars" in res.message


def test_tool_type_text_focus_mismatched(context):
    with patch("skills.tool_type_text.type_safely_into_foreground", return_value=(False, "Focus changed to Chrome")):
        res = type_text({"text": "Hello world!", "expected_app": "notepad"}, context)
        assert res.success is False
        assert "Focus changed" in res.error


def test_tool_type_text_missing_expected_app(context):
    res = type_text({"text": "Hello world!", "expected_app": ""}, context)
    assert res.success is False
    assert "must be specified" in res.error.lower()


def test_tool_type_text_dry_run(context):
    context.dry_run = True
    res = type_text({"text": "Hello world!", "expected_app": "notepad"}, context)
    assert res.success is True
    assert "[Dry-Run]" in res.message


def test_tool_press_keys_safe_allowlist(context):
    with patch("keyboard.send") as mock_send:
        res = press_keys({"keys": "ctrl+s"}, context)
        assert res.success is True
        mock_send.assert_called_once_with("ctrl+s")


def test_tool_press_keys_non_standard_confirmation_denied(context):
    context.confirm_callback = lambda p: False
    res = press_keys({"keys": "alt+f4"}, context)
    assert res.success is False
    assert "rejected" in res.error.lower() or "declined" in res.message.lower()


def test_tool_press_keys_non_standard_confirmation_approved(context):
    context.confirm_callback = lambda p: True
    with patch("keyboard.send") as mock_send:
        res = press_keys({"keys": "alt+f4"}, context)
        assert res.success is True
        mock_send.assert_called_once_with("alt+f4")


def test_tool_press_keys_dry_run(context):
    context.dry_run = True
    with patch("keyboard.send") as mock_send:
        res = press_keys({"keys": "ctrl+c"}, context)
        assert res.success is True
        assert "[Dry-Run]" in res.message
        mock_send.assert_not_called()


def test_open_app_and_press_keys_reject_unsafe_or_malformed_inputs(context):
    for bad_app in ("notepad & calc", "app;rm -rf", "notepad\nwhoami", "../evil.exe", "a" * 150):
        res = open_app({"app_name": bad_app}, context)
        assert res.success is False
        assert "unsafe" in res.error.lower()

    for bad_keys in ("   ", "ctrl+alt+del+shift+extra+x", "ctrl+s;whoami", "ctrl+" + ("a" * 50)):
        res_k = press_keys({"keys": bad_keys}, context)
        assert res_k.success is False


def test_tool_focus_window_found(context):
    with patch("skills.tool_focus_window.find_windows_matching", return_value=[12345]), \
         patch("skills.tool_focus_window.bring_window_to_front", return_value=True):
        res = focus_window({"window_title": "Notepad"}, context)
        assert res.success is True
        assert "Brought 'Notepad' window to foreground" in res.message


def test_tool_focus_window_not_found(context):
    with patch("skills.tool_focus_window.find_windows_matching", return_value=[]):
        res = focus_window({"window_title": "NonExistentWindow12345"}, context)
        assert res.success is False
        assert "not found" in res.error.lower()


def test_focus_window_ranks_exact_and_app_titles_first_and_verifies(context):
    from skills.tool_focus_window import verify_focus_window
    import core.window_control as wc

    # Verify blank/failed results never pass verify_focus_window
    failed = focus_window({"window_title": "   "}, context)
    assert failed.success is False
    assert verify_focus_window({"window_title": "   "}, failed, context) is False

    # Verify ranking logic prefers suffix/exact over incidental substring
    assert wc._window_match_rank("Notepad", "notepad") == 0
    assert wc._window_match_rank("Untitled - Notepad", "notepad") == 1
    assert wc._window_match_rank("Notepad docs in Chrome", "notepad") == 2
    assert wc._window_match_rank("my_notepad_backup.py - Code", "notepad") == 3
    assert wc.find_windows_matching("   ") == []


def test_tool_get_active_window(context):
    with patch("skills.tool_get_active_window.get_foreground_window_title", return_value="Untitled - Notepad"), \
         patch("skills.tool_get_active_window.get_foreground_window_process_name", return_value="notepad.exe"):
        res = get_active_window({}, context)
        assert res.success is True
        assert res.output["title"] == "Untitled - Notepad"
        assert res.output["process_name"] == "notepad.exe"
        assert "Untitled - Notepad" in res.message
        assert "notepad.exe" in res.message


# ---------------------------------------------------------------------------
# 5. Clipboard Tools
# ---------------------------------------------------------------------------

def test_tool_clipboard_set_and_get(context):
    with patch("skills.tool_clipboard_set.set_clipboard_text", return_value=True) as mock_set, \
         patch("skills.tool_clipboard_get.get_clipboard_text", return_value="Sample clipboard string") as mock_get:
        
        set_res = clipboard_set({"text": "Sample clipboard string"}, context)
        assert set_res.success is True
        mock_set.assert_called_once_with("Sample clipboard string")

        get_res = clipboard_get({}, context)
        assert get_res.success is True
        assert get_res.output == "Sample clipboard string"


def test_tool_clipboard_get_empty(context):
    with patch("skills.tool_clipboard_get.get_clipboard_text", return_value=""):
        res = clipboard_get({}, context)
        assert res.success is True
        assert "is empty" in res.message


def test_tool_clipboard_set_dry_run(context):
    context.dry_run = True
    with patch("skills.tool_clipboard_set.set_clipboard_text") as mock_set:
        res = clipboard_set({"text": "Hello"}, context)
        assert res.success is True
        assert "[Dry-Run]" in res.message
        mock_set.assert_not_called()


def test_clipboard_retries_transient_lock_and_frees_on_failure():
    import core.clipboard as cb

    mock_user32 = MagicMock()
    mock_kernel32 = MagicMock()
    # First 2 OpenClipboard attempts fail, 3rd succeeds
    mock_user32.OpenClipboard.side_effect = [0, 0, 1]
    mock_kernel32.GlobalAlloc.return_value = 999
    mock_kernel32.GlobalLock.return_value = 0x1000
    # Simulate SetClipboardData failure -> GlobalFree MUST be called
    mock_user32.SetClipboardData.return_value = 0

    with patch.object(cb, "_USER32", mock_user32), \
         patch.object(cb, "_KERNEL32", mock_kernel32), \
         patch("core.clipboard.ctypes.memmove"), \
         patch("core.clipboard._sleep") as mock_sleep:
        ok = cb.set_clipboard_text("hello")
        assert ok is False
        assert mock_user32.OpenClipboard.call_count == 3
        assert mock_sleep.call_count == 2
        mock_kernel32.GlobalFree.assert_called_once_with(999)
        mock_user32.CloseClipboard.assert_called_once()


def test_clipboard_rejects_oversized_text():
    import core.clipboard as cb

    assert cb.set_clipboard_text("A" * (cb.MAX_CLIPBOARD_CHARS + 1)) is False


# ---------------------------------------------------------------------------
# 6. Timer, Reminder & Memory Tools
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("duration,unit", [
    (15, "second"),
    (5, "minute"),
    (2, "hour"),
])
def test_tool_set_timer_units(context, duration, unit):
    with patch("threading.Thread") as mock_thread:
        res = set_timer({"duration": duration, "unit": unit}, context)
        assert res.success is True
        assert f"{duration} {unit}" in res.message
        mock_thread.return_value.start.assert_called_once()


def test_tool_set_reminder(context):
    with patch("threading.Thread") as mock_thread:
        res = set_reminder({"message": "Call the doctor", "minutes": 10}, context)
        assert res.success is True
        assert "10 minutes" in res.message
        assert res.data["event_id"]
        assert res.data["seconds"] == 600
        mock_thread.return_value.start.assert_called_once()


def test_tool_set_timer_and_reminder_reject_bool_and_non_finite(context):
    with patch("threading.Thread") as mock_thread:
        assert set_timer({"duration": True, "unit": "minute"}, context).success is False
        assert set_reminder({"message": "Ping", "minutes": True}, context).success is False
        assert set_reminder({"message": "Ping", "minutes": float("nan")}, context).success is False
        assert set_reminder({"message": "Ping", "minutes": float("inf")}, context).success is False

        half_min = set_reminder({"message": "Half", "minutes": 0.5}, context)
        assert half_min.success is True
        assert "0.5 minutes" in half_min.message
        assert half_min.data["seconds"] == 30
        mock_thread.return_value.start.assert_called_once()


def test_tool_remember_and_forget(context):
    rem_res = remember({"key": "favorite color", "value": "blue", "category": "fact"}, context)
    assert rem_res.success is True
    assert context.memory.data.get("facts", {}).get("favorite color") == "blue"

    # Verify persistence
    forget_res = forget({"key": "favorite color"}, context)
    assert forget_res.success is True
    assert "favorite color" not in context.memory.data.get("facts", {})


def test_tool_remember_correction(context):
    res = remember({"key": "note pad", "value": "notepad", "category": "correction"}, context)
    assert res.success is True
    assert context.memory.get_correction("note pad") == "notepad"


def test_tool_forget_non_existent(context):
    res = forget({"key": "random_ghost_key_never_set"}, context)
    assert res.success is True
    assert "no memory found" in res.message.lower()


def test_tool_forget_empty_and_invalid_scope(context):
    empty_res = forget({"key": "   "}, context)
    assert empty_res.success is False
    assert "empty" in empty_res.error.lower()

    bad_scope = forget({"key": "anything", "scope": "invalid_bucket"}, context)
    assert bad_scope.success is False
    assert "invalid scope" in bad_scope.error.lower()


def test_tool_forget_macros_folders_and_apps_by_scope(context):
    save_macro({"name": "Standup", "steps": [{"tool": "get_datetime", "args": {}}]}, context)
    context.memory.set_favourite_folder("notes", r"C:\Temp\Notes")
    context.memory.add_to_app_whitelist("chrome")
    context.memory.set_fact("chrome", "preferred browser")

    # Scoped removal must only delete from the targeted bucket
    res_app = forget({"key": "chrome", "scope": "app"}, context)
    assert res_app.success is True
    assert "chrome" not in context.memory.get_app_whitelist()
    assert context.memory.data["facts"]["chrome"] == "preferred browser"

    res_macro = forget({"key": "standup", "scope": "macro"}, context)
    assert res_macro.success is True
    assert "standup" not in context.memory.data["macros"]

    res_folder = forget({"key": "notes", "scope": "folder"}, context)
    assert res_folder.success is True
    assert "notes" not in context.memory.data["favourite_folders"]

    # Default scope="all" clears remaining fact
    res_all = forget({"key": "chrome"}, context)
    assert res_all.success is True
    assert "chrome" not in context.memory.data["facts"]


def test_legacy_forget_skill_routes_to_forget(context):
    import re
    from skills.base import SkillContext
    from skills.tool_forget import handle_forget_skill

    context.memory.set_fact("coffee", "black")
    m = re.match(r"^(?:please\s+)?forget(?:\s+(?:that|about))?\s+(.+)$", "forget about coffee.", re.I)
    assert m is not None
    sctx = SkillContext(memory=context.memory)
    sres = handle_forget_skill(m, sctx)
    assert sres.success is True
    assert "forgot 'coffee'" in sres.reply.lower()
    assert "coffee" not in context.memory.data["facts"]


def test_tool_save_and_run_macro(context):
    macro_steps = [
        {"tool": "open_app", "args": {"app_name": "notepad"}},
        {"tool": "type_text", "args": {"expected_app": "notepad", "text": "Draft"}},
    ]
    save_res = save_macro({"name": "draft_note", "steps": macro_steps}, context)
    assert save_res.success is True
    assert "draft_note" in context.memory.data.get("macros", {})

    mock_proc = MagicMock()
    mock_proc.pid = 4242
    with patch("subprocess.Popen", return_value=mock_proc), \
         patch("skills.tool_open_app.find_app_path", return_value="notepad.exe"), \
         patch("skills.tool_type_text.type_safely_into_foreground", return_value=(True, "Typed")), \
         patch("skills.tool_type_text.get_foreground_window_title", return_value="Untitled - Notepad"):
        run_res = run_macro({"name": "draft_note"}, context)
        assert run_res.success is True
        assert len(run_res.output) == 2


def test_tool_save_macro_rejects_blocked_and_recursive_steps(context):
    res_blocked = save_macro(
        {"name": "evil", "steps": [{"tool": "powershell", "args": {"cmd": "whoami"}}]},
        context,
    )
    assert res_blocked.success is False
    assert "BLOCKED" in res_blocked.error

    res_recursive = save_macro(
        {"name": "loop", "steps": [{"tool": "run_macro", "args": {"name": "loop"}}]},
        context,
    )
    assert res_recursive.success is False
    assert "run_macro" in res_recursive.error


def test_tool_run_macro_revalidates_tampered_memory_steps(context):
    # Simulate tampered macro directly written to memory.json bypassing save_macro
    context.memory.data.setdefault("macros", {})["tampered"] = [
        {"tool": "write_file", "args": {"filepath": r"C:\Windows\System32\evil.txt", "content": "x"}}
    ]
    run_res = run_macro({"name": "tampered"}, context)
    assert run_res.success is False
    assert "outside allowed" in run_res.error.lower()


def test_tool_run_macro_not_found(context):
    res = run_macro({"name": "non_existent_macro"}, context)
    assert res.success is False
    assert "not found" in res.error.lower()


def test_tool_save_macro_empty_validation(context):
    res_no_name = save_macro({"name": "", "steps": [{"tool": "a", "args": {}}]}, context)
    assert res_no_name.success is False

    res_no_steps = save_macro({"name": "empty_steps", "steps": []}, context)
    assert res_no_steps.success is False


# ---------------------------------------------------------------------------
# 7. Conversational Tools: Ask User, Answer, Address Term
# ---------------------------------------------------------------------------

def test_tool_ask_user(context):
    res = ask_user({"question": "Would you like to save this file?"}, context)
    assert res.success is True
    assert res.message == "Would you like to save this file?"


def test_tool_answer_short_and_detail(context):
    res = answer({
        "text": "Water boils at 100 degrees Celsius.",
        "detail": "At standard atmospheric pressure (1 atm or 101.3 kPa), the boiling point of pure water is 100 °C (212 °F).",
    }, context)
    assert res.success is True
    assert res.message == "Water boils at 100 degrees Celsius."
    assert res.data["detail"] == "At standard atmospheric pressure (1 atm or 101.3 kPa), the boiling point of pure water is 100 °C (212 °F)."


def test_tool_set_address_term_valid(context):
    context.confirm_callback = lambda prompt: True
    res = set_address_term({"address_term": "Sam"}, context)
    assert res.success is True
    assert context.memory.get_address_term() == "Sam"


def test_tool_set_address_term_disallowed_phrase(context):
    res = set_address_term({"address_term": "a cab"}, context)
    assert res.success is False
    assert "invalid" in res.error.lower()


def test_tool_recall_memories_summary_and_topic_filter(context):
    from skills.tool_recall_memories import recall_memories
    from core.brain import Brain

    context.memory.set_fact("dog", "Bruno")
    context.memory.add_to_app_whitelist("spotify")

    res_all = recall_memories({}, context)
    assert res_all.success is True
    assert "1 facts" in res_all.message
    assert "dog: Bruno" in res_all.data.get("detail", "")
    assert "spotify" in res_all.data.get("detail", "")

    res_topic = recall_memories({"topic": "dog"}, context)
    assert res_topic.success is True
    assert "Bruno" in res_topic.message

    # Verify legacy router supports 'what do you remember?'
    brain = Brain(memory=context.memory)
    brain._llm_fallback_announced = True
    res_brain = brain.process("what do you remember?")
    assert res_brain.success is True
    assert "1 facts" in res_brain.reply


def test_tool_system_status_all_and_specific_metrics(context):
    from skills.tool_system_status import system_status
    from core.brain import Brain

    res_all = system_status({"metric": "all"}, context)
    assert res_all.success is True
    assert "RAM" in res_all.message
    assert "Uptime:" in res_all.data.get("detail", "")

    assert system_status({"metric": "memory"}, context).success is True
    assert system_status({"metric": "disk"}, context).success is True
    assert system_status({"metric": "battery"}, context).success is True

    brain = Brain(memory=context.memory)
    brain._llm_fallback_announced = True
    res_legacy = brain.process("battery status")
    assert res_legacy.success is True
    assert "battery" in res_legacy.reply.lower()


def test_read_only_tools_validation_and_unavailable_metrics(context):
    from skills.tool_system_status import system_status
    from skills.tool_get_datetime import get_datetime

    bad_metric = system_status({"metric": "gpu"}, context)
    assert bad_metric.success is False
    assert "unsupported metric" in bad_metric.error.lower()

    # Graceful handling if Windows memory/disk metrics return None
    with patch("skills.tool_system_status.get_memory_status", return_value={"percent_used": None, "available_gb": None, "total_gb": None}), \
         patch("skills.tool_system_status.get_disk_status", return_value={"free_gb": None, "total_gb": None, "path": "C:\\"}):
        mem_res = system_status({"metric": "memory"}, context)
        assert mem_res.success is True
        assert "unavailable" in mem_res.message.lower()
        assert "none" not in mem_res.message.lower()

        disk_res = system_status({"metric": "disk"}, context)
        assert disk_res.success is True
        assert "unavailable" in disk_res.message.lower()
        assert "none" not in disk_res.message.lower()

    # Blank answer/ask_user fail safely; None query_type falls back cleanly to date
    context.dry_run = True
    assert answer({"text": "   "}, context).success is False
    assert ask_user({"question": None}, context).success is False
    assert get_datetime({"query_type": None}, context).success is True
    ans_dry = answer({"text": "42"}, context)
    assert ans_dry.success is True and ans_dry.data.get("dry_run") is True


def test_tool_remember_bounds_category_and_legacy_route(context):
    from core.brain import Brain

    # Invalid category / oversized / non-string
    assert remember({"key": 123, "value": "x"}, context).success is False
    assert remember({"key": "k", "value": "v", "category": "secret_vault"}, context).success is False
    assert remember({"key": "x" * 200, "value": "v"}, context).success is False
    assert remember({"key": "k", "value": "v" * 600}, context).success is False

    # Legacy route saves facts and still enforces secret block
    brain = Brain(memory=context.memory)
    brain._llm_fallback_announced = True
    ok = brain.process("remember that my dog is Bruno.")
    assert ok.success is True
    assert context.memory.get_fact("my dog") == "Bruno"

    blocked = brain.process("remember that my password is hunter2")
    assert blocked.success is False
    assert "my password" not in context.memory.data.get("facts", {})
