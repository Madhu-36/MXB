"""Thread-safe controller and event dispatcher for the MXB HUD."""

from __future__ import annotations

import copy
import queue
import threading
from typing import Any, Callable

from hud.state import (
    HUDEvent,
    HUDEventType,
    HUDState,
    HUDStateSnapshot,
    PlanStepView,
    StepStatus,
)


class HUDController:
    """Thread-safe controller that accepts updates from worker threads and maintains
    a synchronized snapshot of the HUD state while queuing events for the UI thread.
    """

    def __init__(self, on_event_queued: Callable[[], None] | None = None) -> None:
        self.event_queue: queue.Queue[HUDEvent] = queue.Queue()
        self.snapshot = HUDStateSnapshot()
        self._lock = threading.Lock()
        self._on_event_queued = on_event_queued

    def get_snapshot(self) -> HUDStateSnapshot:
        """Return a thread-safe shallow copy of the current HUD snapshot."""
        with self._lock:
            return copy.deepcopy(self.snapshot)

    def _post(self, event_type: HUDEventType, **kwargs: Any) -> None:
        """Internal helper to update the local snapshot and post to event queue."""
        event = HUDEvent(event_type=event_type, data=kwargs)

        # Atomically update snapshot and enqueue event so order cannot diverge under races
        with self._lock:
            self._apply_to_snapshot(event)
            self.event_queue.put(event)

        if self._on_event_queued:
            try:
                self._on_event_queued()
            except Exception:
                pass

    def _apply_to_snapshot(self, event: HUDEvent) -> None:
        d = event.data
        t = event.event_type

        if t == HUDEventType.SET_STATE:
            self.snapshot.state = d.get("state", HUDState.IDLE)
        elif t == HUDEventType.SET_TRANSCRIPT:
            self.snapshot.transcript = d.get("text", "")
        elif t == HUDEventType.SET_PLAN:
            self.snapshot.plan_title = d.get("title", "")
            raw_steps = d.get("steps", [])
            self.snapshot.steps = [
                PlanStepView(index=i + 1, description=desc, status=StepStatus.PENDING)
                for i, desc in enumerate(raw_steps)
            ]
        elif t == HUDEventType.UPDATE_STEP:
            idx = d.get("index", 1)
            status = d.get("status", StepStatus.RUNNING)
            err = d.get("error")
            for step in self.snapshot.steps:
                if step.index == idx:
                    step.status = status
                    step.error = err
                    break
        elif t == HUDEventType.SET_REPLY:
            self.snapshot.reply = d.get("reply", "")
        elif t == HUDEventType.SET_DETAIL:
            self.snapshot.detail = d.get("detail", "")
        elif t == HUDEventType.SET_COUNTDOWN:
            try:
                secs = float(d.get("seconds", 0.0))
            except (TypeError, ValueError):
                secs = 0.0
            self.snapshot.countdown_seconds = secs if secs > 0.0 else 0.0
        elif t == HUDEventType.TOGGLE_SILENT:
            if "silent" in d:
                self.snapshot.silent_mode = bool(d["silent"])
            else:
                self.snapshot.silent_mode = not self.snapshot.silent_mode
        elif t == HUDEventType.TOGGLE_COMPACT:
            if "compact" in d:
                self.snapshot.compact_mode = bool(d["compact"])
            else:
                self.snapshot.compact_mode = not self.snapshot.compact_mode
        elif t == HUDEventType.TOGGLE_VISIBILITY:
            if "visible" in d:
                self.snapshot.is_visible = bool(d["visible"])
            else:
                self.snapshot.is_visible = not self.snapshot.is_visible
        elif t == HUDEventType.CLEAR:
            self.snapshot.transcript = ""
            self.snapshot.plan_title = ""
            self.snapshot.steps = []
            self.snapshot.reply = ""
            self.snapshot.detail = ""
            self.snapshot.countdown_seconds = 0.0

    # -----------------------------------------------------------------------
    # Public Controller API
    # -----------------------------------------------------------------------

    def set_state(self, state: HUDState) -> None:
        """Set visual orb and assistant state (idle, listening, thinking, speaking, follow_up)."""
        self._post(HUDEventType.SET_STATE, state=state)

    def set_transcript(self, text: str) -> None:
        """Display recognized speech transcript."""
        self._post(HUDEventType.SET_TRANSCRIPT, text=text)

    def set_plan(self, title: str, step_descriptions: list[str]) -> None:
        """Present a newly validated plan with numbered plain-language steps."""
        self._post(HUDEventType.SET_PLAN, title=title, steps=step_descriptions)

    def update_step(self, index: int, status: StepStatus, error: str | None = None) -> None:
        """Update execution progress of a specific plan step."""
        self._post(HUDEventType.UPDATE_STEP, index=index, status=status, error=error)

    def set_reply(self, reply: str) -> None:
        """Set MXB's concise spoken reply text."""
        self._post(HUDEventType.SET_REPLY, reply=reply)

    def set_detail(self, detail: str) -> None:
        """Set extended technical or structured detail for HUD display."""
        self._post(HUDEventType.SET_DETAIL, detail=detail)

    def set_countdown(self, seconds: float) -> None:
        """Update active conversation window countdown timer in seconds."""
        try:
            clamped = max(0.0, float(seconds))
        except (TypeError, ValueError):
            clamped = 0.0
        self._post(HUDEventType.SET_COUNTDOWN, seconds=clamped)

    def toggle_silent(self, silent: bool | None = None) -> None:
        """Toggle or explicitly set silent mode atomically across snapshot and queued event."""
        with self._lock:
            target = (not self.snapshot.silent_mode) if silent is None else bool(silent)
        self._post(HUDEventType.TOGGLE_SILENT, silent=target)

    def toggle_compact(self, compact: bool | None = None) -> None:
        """Toggle or explicitly set compact mode atomically across snapshot and queued event."""
        with self._lock:
            target = (not self.snapshot.compact_mode) if compact is None else bool(compact)
        self._post(HUDEventType.TOGGLE_COMPACT, compact=target)

    def toggle_visibility(self, visible: bool | None = None) -> None:
        """Toggle HUD window show/hide atomically across snapshot and queued event."""
        with self._lock:
            target = (not self.snapshot.is_visible) if visible is None else bool(visible)
        self._post(HUDEventType.TOGGLE_VISIBILITY, visible=target)

    def clear(self) -> None:
        """Clear transcripts, plan steps, and reply fields back to idle presentation."""
        self._post(HUDEventType.CLEAR)


class HeadlessHUD(HUDController):
    """Drop-in headless controller for unit testing and text-only CLI runs.
    Consumes events without needing a Tk window.
    """

    def process_all_events(self) -> int:
        """Drain and count all queued events."""
        count = 0
        while not self.event_queue.empty():
            try:
                self.event_queue.get_nowait()
                count += 1
            except queue.Empty:
                break
        return count
