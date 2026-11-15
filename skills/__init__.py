"""Auto-discovery and registration for MXB skills and tools.

Any Python module placed inside this directory (skills/) that uses
@register_skill or @register_tool will be imported and registered automatically.
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from typing import List

from skills.base import (
    RiskTier,
    Skill,
    SkillContext,
    SkillResult,
    Tool,
    ToolExecutionContext,
    ToolResult,
    get_all_skills,
    get_all_tools,
    get_tool_schemas,
    register_skill,
    register_tool,
)


def load_all_skills() -> list[Skill]:
    """Scan and import all skill and tool modules in this package."""
    package_dir = Path(__file__).resolve().parent

    for _, module_name, is_pkg in pkgutil.iter_modules([str(package_dir)]):
        if is_pkg or module_name in ("__init__", "base"):
            continue
        full_module_name = f"skills.{module_name}"
        try:
            importlib.import_module(full_module_name)
        except Exception as exc:
            print(f"[SKILL LOAD ERROR] Failed to load {full_module_name}: {exc}")

    return get_all_skills()


__all__ = [
    "RiskTier",
    "Tool",
    "ToolResult",
    "ToolExecutionContext",
    "register_tool",
    "get_all_tools",
    "get_tool_schemas",
    "Skill",
    "SkillContext",
    "SkillResult",
    "register_skill",
    "load_all_skills",
    "get_all_skills",
]
