"""Command router matching inputs against registered skills."""

from __future__ import annotations

import re
from typing import Any

from safety.logger import log_action
from safety.permissions import PermissionTier
from skills.base import Skill, SkillContext, SkillResult


class Router:
    """Matches text against registered skills."""

    def __init__(self, skills: list[Skill] | None = None) -> None:
        self.skills: list[Skill] = []
        for skill in skills or []:
            self.register(skill)

    def register(self, skill: Skill) -> None:
        """Register a skill with the router, replacing any existing skill of the same name."""
        self.skills = [existing for existing in self.skills if existing.name != skill.name]
        self.skills.append(skill)

    def list_skill_names(self) -> list[str]:
        """Return ordered registered skill names."""
        return [s.name for s in self.skills]

    def route(self, text: str, context: SkillContext) -> SkillResult:
        """Find the first matching skill and execute its handler.

        Args:
            text: Normalized user command input.
            context: Execution context containing memory, speaker, and callbacks.

        Returns:
            SkillResult from the matched skill or a fallback result.
        """
        clean_text = text.strip()
        if not clean_text:
            return SkillResult(
                reply="I didn't catch that.",
                success=False,
                tier=PermissionTier.READ_ONLY,
            )

        for skill in self.skills:
            for pattern in skill.patterns:
                match = pattern.search(clean_text)
                if match:
                    log_action("route_match", {"skill": skill.name, "pattern": pattern.pattern})
                    try:
                        raw_result = skill.handler(match, context)
                        if isinstance(raw_result, SkillResult):
                            return raw_result
                        elif isinstance(raw_result, str):
                            return SkillResult(
                                reply=raw_result,
                                success=True,
                                tier=skill.tier,
                            )
                    except Exception as exc:
                        log_action("skill_error", {"skill": skill.name, "error": str(exc)})
                        return SkillResult(
                            reply=f"Error executing {skill.name}: {exc}",
                            success=False,
                            tier=skill.tier,
                        )

        log_action("route_unmatched", {"text": clean_text})
        return SkillResult(
            reply=f'Sorry, I don\'t know how to do that yet: "{clean_text}"',
            success=False,
            tier=PermissionTier.READ_ONLY,
        )
