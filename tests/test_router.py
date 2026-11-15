"""Unit tests for the Router class."""

from __future__ import annotations

import re
from unittest.mock import MagicMock

from core.router import Router
from memory.store import Memory
from safety.permissions import PermissionTier
from skills.base import Skill, SkillContext, SkillResult


def test_router_empty():
    router = Router([])
    context = SkillContext(memory=Memory())
    res = router.route("", context)
    assert res.success is False
    assert res.reply == "I didn't catch that."


def test_router_unmatched():
    router = Router([])
    context = SkillContext(memory=Memory())
    res = router.route("some random unknown phrase", context)
    assert res.success is False
    assert "don't know how to do that" in res.reply


def test_router_custom_skill():
    def mock_handler(match, ctx):
        return SkillResult(reply="pong", success=True, tier=PermissionTier.READ_ONLY)

    skill = Skill(
        name="ping",
        description="replies with pong",
        patterns=[re.compile(r"^ping$")],
        tier=PermissionTier.READ_ONLY,
        handler=mock_handler,
    )
    router = Router([skill])
    context = SkillContext(memory=Memory())
    res = router.route("ping", context)
    assert res.success is True
    assert res.reply == "pong"


def test_router_skill_exception_handled():
    def exploding_handler(match, ctx):
        raise RuntimeError("boom")

    skill = Skill(
        name="exploder",
        description="blows up",
        patterns=[re.compile(r"^explode$")],
        tier=PermissionTier.SAFE_ACTION,
        handler=exploding_handler,
    )
    router = Router([skill])
    context = SkillContext(memory=Memory())
    res = router.route("explode", context)
    assert res.success is False
    assert "Error executing exploder" in res.reply
