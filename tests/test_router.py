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


def test_router_deduplicates_skill_names_and_lists_names():
    def first_handler(match, ctx):
        return SkillResult(reply="first")

    def second_handler(match, ctx):
        return SkillResult(reply="second")

    s1 = Skill("dup_skill", "first", [re.compile(r"^ping$")], PermissionTier.READ_ONLY, first_handler)
    s2 = Skill("dup_skill", "second", [re.compile(r"^ping$")], PermissionTier.READ_ONLY, second_handler)

    router = Router([s1, s2])
    assert router.list_skill_names() == ["dup_skill"]
    res = router.route("ping", SkillContext(memory=Memory()))
    assert res.success is True
    assert res.reply == "second"


def test_register_skill_rejects_empty_or_invalid_patterns_and_safely_reads_groups():
    import pytest
    from skills.base import register_skill, safe_match_group

    with pytest.raises(ValueError, match="empty"):
        register_skill("", name="bad_empty")(lambda m, c: "x")

    with pytest.raises(ValueError, match="Invalid regex"):
        register_skill("[unclosed", name="bad_regex")(lambda m, c: "x")

    match = re.match(r"^(hello)(?:\s+(world))?$", "hello")
    assert match is not None
    assert safe_match_group(match, 1) == "hello"
    assert safe_match_group(match, 2, default="default_val") == "default_val"
    assert safe_match_group(match, 99, default="fallback") == "fallback"
