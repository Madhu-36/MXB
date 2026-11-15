"""State definitions, data models, and event protocols for the MXB HUD."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class HUDState(str, Enum):
    """Visual states for the HUD and animated orb."""

    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    FOLLOW_UP = "follow_up"


class StepStatus(str, Enum):
    """Execution status of an individual plan step."""

    PENDING = "pending"
    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"


@dataclass
class PlanStepView:
    """View model for a plan step rendered in the HUD."""

    index: int
    description: str
    status: StepStatus = StepStatus.PENDING
    error: str | None = None


@dataclass
class HUDStateSnapshot:
    """Snapshot of complete HUD state at a given moment."""

    state: HUDState = HUDState.IDLE
    transcript: str = ""
    plan_title: str = ""
    steps: list[PlanStepView] = field(default_factory=list)
    reply: str = ""
    detail: str = ""
    countdown_seconds: float = 0.0
    silent_mode: bool = False
    compact_mode: bool = False
    is_visible: bool = True


# ---------------------------------------------------------------------------
# Event Types for Thread-Safe HUD Updates
# ---------------------------------------------------------------------------


class HUDEventType(str, Enum):
    SET_STATE = "set_state"
    SET_TRANSCRIPT = "set_transcript"
    SET_PLAN = "set_plan"
    UPDATE_STEP = "update_step"
    SET_REPLY = "set_reply"
    SET_DETAIL = "set_detail"
    SET_COUNTDOWN = "set_countdown"
    TOGGLE_SILENT = "toggle_silent"
    TOGGLE_COMPACT = "toggle_compact"
    TOGGLE_VISIBILITY = "toggle_visibility"
    CLEAR = "clear"


@dataclass
class HUDEvent:
    """Event message dispatched from worker threads to the HUD main thread."""

    event_type: HUDEventType
    data: dict[str, Any] = field(default_factory=dict)
