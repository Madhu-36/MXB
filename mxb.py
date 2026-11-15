#!/usr/bin/env python3
"""MXB (Machine eXecutive Brain) – Backward Compatibility Facade & Entry Point.

Allows running `python mxb.py [--text] [--silent]` while delegating to the modular package.
Also maintains backwards-compatible functions and attributes for older scripts and tests.
"""

from __future__ import annotations

import json
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

import config
from core.brain import Brain
from memory.store import Memory
from safety import logger
from skills import load_all_skills
from skills.base import SKILL_REGISTRY
from voice.stt import transcribe_audio
from voice.tts import Speaker
from main import main, text_loop, voice_loop

# Backward compatibility attributes & aliases
DEFAULT_SAVE_DIR = config.DEFAULT_SAVE_DIR
LOG_FILE = config.LOG_FILE
MEMORY_FILE = config.MEMORY_FILE
SKILLS = SKILL_REGISTRY


def log_action(action: str, details: dict[str, Any] | None = None) -> None:
    """Backward-compatible log_action honoring monkeypatched mxb.LOG_FILE."""
    logger.log_action(action, details, log_file=LOG_FILE)


def load_memory() -> dict[str, Any]:
    """Backward-compatible memory loader."""
    mem = Memory(filepath=MEMORY_FILE)
    return mem.data


def save_memory(data: dict[str, Any]) -> None:
    """Backward-compatible memory saver."""
    mem = Memory(filepath=MEMORY_FILE)
    mem.data = data
    mem.save()


# Ensure skills are registered
load_all_skills()

# Cached brain for legacy routing
_shared_brain: Brain | None = None


def route_command(text: str) -> str:
    """Backward-compatible router function returning response string."""
    global _shared_brain
    if _shared_brain is None:
        _shared_brain = Brain()
    # Update config pointers in case tests monkeypatched them
    config.DEFAULT_SAVE_DIR = DEFAULT_SAVE_DIR
    config.LOG_FILE = LOG_FILE
    config.MEMORY_FILE = MEMORY_FILE
    result = _shared_brain.process(text)
    return result.reply


if __name__ == "__main__":
    main()
