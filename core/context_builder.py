"""Context builder for the MXB LLM Planner.

Constructs minimal, privacy-conscious contextual payload sent with each
planner request (date/time, active window title, last 6 turns, last 5 actions,
whitelisted apps, and relevant user memories).
"""

from __future__ import annotations

import datetime
from typing import Any

import config
from core.conversation import extract_referents_from_actions
from core.window_control import get_foreground_window_process_name, get_foreground_window_title
from memory.store import Memory
from skills import get_tool_schemas, load_all_skills


def build_planner_context(
    memory: Memory,
    conversation_history: list[dict[str, str]] | None = None,
    recent_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Assemble minimal context sent to the LLM planner.

    Args:
        memory: Persistent Memory instance.
        conversation_history: Recent conversational turns (capped to last 6).
        recent_actions: Recent executed action records (capped to last 5).

    Returns:
        Structured context dictionary.
    """
    load_all_skills()

    now = datetime.datetime.now()
    active_window = get_foreground_window_title()
    active_process = get_foreground_window_process_name()

    # Cap history to last 6 turns
    turns = (conversation_history or [])[-6:]

    # Cap actions to last 5
    actions = (recent_actions or [])[-5:]

    # Whitelist apps
    whitelist = sorted(list(config.APP_WHITELIST.union(memory.get_app_whitelist())))

    # Relevant memories (preferences and facts, max 10)
    facts = memory.data.get("facts", {})
    corrections = memory.data.get("corrections", {})
    fav_folders = memory.data.get("favourite_folders", {})

    memories_summary = {
        "favourite_folders": fav_folders,
        "known_facts": dict(list(facts.items())[:10]),
        "user_corrections": dict(list(corrections.items())[:5]),
    }

    referents = extract_referents_from_actions(actions)

    user_name = memory.get_user_name() if hasattr(memory, "get_user_name") else config.USER_NAME
    address_term = memory.get_address_term() if hasattr(memory, "get_address_term") else config.ADDRESS_TERM

    return {
        "current_datetime": now.strftime("%Y-%m-%d %H:%M:%S (%A)"),
        "active_window": active_window or "Unknown",
        "active_process": active_process or "Unknown",
        "user_name": user_name,
        "address_term": address_term,
        "recent_conversation": turns,
        "recent_actions": actions,
        "recent_referents": referents,
        "app_whitelist": whitelist,
        "user_preferences": memories_summary,
        "available_tools": get_tool_schemas(),
    }
