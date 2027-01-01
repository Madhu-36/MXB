"""Tkinter-based HUD window with animated orb, live transcript, plan steps, and countdown."""

from __future__ import annotations

import math
import queue
import time
import tkinter as tk
from tkinter import ttk
from typing import Any

import config
from hud.controller import HUDController
from hud.state import (
    HUDEvent,
    HUDEventType,
    HUDState,
    StepStatus,
)

# Dark executive theme colors
COLOR_BG = "#0B0E14"          # Deep cosmic black/navy
COLOR_PANEL = "#151922"       # Subtle panel background
COLOR_BORDER = "#1F2937"      # Slate border
COLOR_TEXT = "#E6EDF3"        # Crisp white text
COLOR_DIM = "#8B949E"         # Muted gray text
COLOR_ACCENT = "#00E5FF"      # Cyan glow
COLOR_SUCCESS = "#00E676"     # Emerald green
COLOR_WARNING = "#FFD600"     # Amber gold
COLOR_ERROR = "#FF5252"       # Coral red
COLOR_SPEAKING = "#7C4DFF"    # Electric violet


def clamp_window_position(
    x: int,
    y: int,
    win_w: int,
    win_h: int,
    screen_w: int,
    screen_h: int,
) -> tuple[int, int]:
    """Clamp dragged window coordinates within visible screen bounds."""
    max_x = max(0, screen_w - win_w)
    max_y = max(0, screen_h - win_h)
    return max(0, min(x, max_x)), max(0, min(y, max_y))


class HUDWindow:
    """Always-on-top, borderless, semi-transparent HUD window operated from the main thread."""

    def __init__(self, root: tk.Tk, controller: HUDController) -> None:
        self.root = root
        self.controller = controller

        # Window geometry and drag tracking
        self.width = config.HUD_WIDTH
        self.height = config.HUD_HEIGHT
        self.compact_height = 110
        self.is_compact = False
        self.is_visible = True
        self.drag_x = 0
        self.drag_y = 0

        # Animation state and timer handles
        self.anim_tick = 0
        self.orb_phase = 0.0
        self._after_events_id: str | None = None
        self._after_orb_id: str | None = None
        self._closed = False
        self._step_rows: list[tk.Frame] = []

        # Setup window properties
        self._setup_window()
        self._build_ui()
        self._bind_events()

        # Start background event consumer and orb animation loops
        self._after_events_id = self.root.after(30, self._process_events)
        self._after_orb_id = self.root.after(40, self._animate_orb)

    def _setup_window(self) -> None:
        """Configure borderless, topmost, semi-transparent window positioning."""
        self.root.overrideredirect(True)
        self.root.wm_attributes("-topmost", True)
        try:
            self.root.wm_attributes("-alpha", config.HUD_ALPHA)
        except Exception:
            pass  # Alpha not supported on some platforms

        # Position in bottom-right corner of screen
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        pos_x = screen_w - self.width - 24
        pos_y = screen_h - self.height - 56
        self.root.geometry(f"{self.width}x{self.height}+{pos_x}+{pos_y}")
        self.root.configure(bg=COLOR_BG)

    def _build_ui(self) -> None:
        """Construct the HUD widget layout."""
        # Main container with subtle border
        self.container = tk.Frame(
            self.root,
            bg=COLOR_BG,
            highlightbackground=COLOR_BORDER,
            highlightthickness=1,
        )
        self.container.pack(fill=tk.BOTH, expand=True)

        # 1. Header Bar (draggable, title, status pill, control buttons)
        self.header = tk.Frame(self.container, bg=COLOR_PANEL, height=32)
        self.header.pack(fill=tk.X, side=tk.TOP)

        self.lbl_title = tk.Label(
            self.header,
            text=f"{config.ASSISTANT_NAME} // CORE",
            font=("Segoe UI", 9, "bold"),
            fg=COLOR_ACCENT,
            bg=COLOR_PANEL,
            anchor="w",
            padx=8,
        )
        self.lbl_title.pack(side=tk.LEFT)

        # Status badge (IDLE, LISTENING, etc.)
        self.lbl_badge = tk.Label(
            self.header,
            text="IDLE",
            font=("Segoe UI", 8, "bold"),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            padx=4,
        )
        self.lbl_badge.pack(side=tk.LEFT)

        # Control buttons (Compact, Silent, Close)
        self.btn_close = tk.Label(
            self.header,
            text="✕",
            font=("Segoe UI", 8),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            cursor="hand2",
            padx=6,
        )
        self.btn_close.pack(side=tk.RIGHT)
        self.btn_close.bind("<Button-1>", lambda e: self.toggle_visibility(False))

        self.btn_compact = tk.Label(
            self.header,
            text="—",
            font=("Segoe UI", 8, "bold"),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            cursor="hand2",
            padx=6,
        )
        self.btn_compact.pack(side=tk.RIGHT)
        self.btn_compact.bind("<Button-1>", lambda e: self.toggle_compact())

        is_silent = self.controller.snapshot.silent_mode or config.SILENT_MODE
        self.controller.snapshot.silent_mode = is_silent
        self.btn_silent = tk.Label(
            self.header,
            text="🔇" if is_silent else "🔊",
            font=("Segoe UI", 9),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            cursor="hand2",
            padx=4,
        )
        self.btn_silent.pack(side=tk.RIGHT)
        self.btn_silent.bind("<Button-1>", lambda e: self.toggle_silent())

        # 2. Orb & Status Row
        self.orb_frame = tk.Frame(self.container, bg=COLOR_BG, height=80)
        self.orb_frame.pack(fill=tk.X, pady=(4, 2))

        # Canvas for animated glowing orb
        self.orb_canvas = tk.Canvas(
            self.orb_frame,
            width=76,
            height=76,
            bg=COLOR_BG,
            highlightthickness=0,
        )
        self.orb_canvas.pack(side=tk.LEFT, padx=(10, 4))

        # Status & Countdown info alongside the orb
        self.orb_info_frame = tk.Frame(self.orb_frame, bg=COLOR_BG)
        self.orb_info_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=4)

        self.lbl_orb_status = tk.Label(
            self.orb_info_frame,
            text="Standby",
            font=("Segoe UI", 11, "bold"),
            fg=COLOR_TEXT,
            bg=COLOR_BG,
            anchor="w",
        )
        self.lbl_orb_status.pack(fill=tk.X, pady=(12, 0))

        self.lbl_countdown = tk.Label(
            self.orb_info_frame,
            text="Hold F9 to speak",
            font=("Segoe UI", 8),
            fg=COLOR_DIM,
            bg=COLOR_BG,
            anchor="w",
        )
        self.lbl_countdown.pack(fill=tk.X)

        # 3. Content Body (Transcript, Plan steps, Reply & Details)
        self.body_frame = tk.Frame(self.container, bg=COLOR_BG)
        self.body_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        # Transcript box ("You said: ...")
        self.transcript_frame = tk.Frame(self.body_frame, bg=COLOR_PANEL, padx=6, pady=4)
        self.transcript_frame.pack(fill=tk.X, pady=(0, 4))

        self.lbl_transcript_tag = tk.Label(
            self.transcript_frame,
            text="USER",
            font=("Segoe UI", 7, "bold"),
            fg=COLOR_ACCENT,
            bg=COLOR_PANEL,
            anchor="w",
        )
        self.lbl_transcript_tag.pack(anchor="w")

        self.lbl_transcript = tk.Label(
            self.transcript_frame,
            text="(No recent utterance)",
            font=("Segoe UI", 8),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            anchor="w",
            justify="left",
            wraplength=self.width - 40,
        )
        self.lbl_transcript.pack(fill=tk.X)

        # Plan Steps Box
        self.plan_frame = tk.Frame(self.body_frame, bg=COLOR_PANEL, padx=6, pady=4)
        self.plan_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        self.lbl_plan_title = tk.Label(
            self.plan_frame,
            text="PLAN",
            font=("Segoe UI", 7, "bold"),
            fg=COLOR_WARNING,
            bg=COLOR_PANEL,
            anchor="w",
        )
        self.lbl_plan_title.pack(anchor="w")

        self.steps_container = tk.Frame(self.plan_frame, bg=COLOR_PANEL)
        self.steps_container.pack(fill=tk.BOTH, expand=True)

        self.lbl_no_plan = tk.Label(
            self.steps_container,
            text="No active plan",
            font=("Segoe UI", 8),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            anchor="w",
        )
        self.lbl_no_plan.pack(anchor="w", pady=2)

        # Reply & Detail Box
        self.reply_frame = tk.Frame(self.body_frame, bg=COLOR_PANEL, padx=6, pady=4)
        self.reply_frame.pack(fill=tk.X)

        self.lbl_reply_tag = tk.Label(
            self.reply_frame,
            text="MXB",
            font=("Segoe UI", 7, "bold"),
            fg=COLOR_ACCENT,
            bg=COLOR_PANEL,
            anchor="w",
        )
        self.lbl_reply_tag.pack(anchor="w")

        self.lbl_reply = tk.Label(
            self.reply_frame,
            text="Standing by.",
            font=("Segoe UI", 8, "italic"),
            fg=COLOR_TEXT,
            bg=COLOR_PANEL,
            anchor="w",
            justify="left",
            wraplength=self.width - 40,
        )
        self.lbl_reply.pack(fill=tk.X)

        # Extended Detail display (e.g. for 'answer' tool)
        self.txt_detail = tk.Text(
            self.reply_frame,
            height=3,
            font=("Consolas", 8),
            bg="#0d1117",
            fg=COLOR_TEXT,
            relief=tk.FLAT,
            wrap=tk.WORD,
            highlightthickness=0,
        )
        # Hidden until detail arrives
        self.txt_detail.pack_forget()

        # 4. Subtle Hotkey & Mode Footer Bar
        quiet_tag = " · QUIET" if config.is_quiet_hours() else ""
        self.lbl_footer = tk.Label(
            self.body_frame,
            text=f"F9 Speak · F10 Mute TTS · F8 Toggle · Esc Quit{quiet_tag}",
            font=("Segoe UI", 7),
            fg=COLOR_DIM,
            bg=COLOR_BG,
            anchor="w",
        )
        self.lbl_footer.pack(fill=tk.X, pady=(4, 0))

    def _bind_events(self) -> None:
        """Bind mouse dragging to window and header."""
        for widget in (self.header, self.lbl_title, self.lbl_badge, self.orb_frame, self.orb_canvas):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)

    def _on_drag_start(self, event: tk.Event) -> None:
        self.drag_x = event.x
        self.drag_y = event.y

    def _on_drag_motion(self, event: tk.Event) -> None:
        deltax = event.x - self.drag_x
        deltay = event.y - self.drag_y
        raw_x = self.root.winfo_x() + deltax
        raw_y = self.root.winfo_y() + deltay
        cur_h = self.compact_height if self.is_compact else self.height
        new_x, new_y = clamp_window_position(
            raw_x,
            raw_y,
            self.width,
            cur_h,
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )
        self.root.geometry(f"+{new_x}+{new_y}")

    def close(self) -> None:
        """Cancel scheduled UI callbacks cleanly on shutdown."""
        self._closed = True
        for job_id in (self._after_events_id, self._after_orb_id):
            if job_id is not None:
                try:
                    self.root.after_cancel(job_id)
                except Exception:
                    pass
        self._after_events_id = None
        self._after_orb_id = None

    # -----------------------------------------------------------------------
    # Toggles & Visibility
    # -----------------------------------------------------------------------

    def toggle_visibility(self, visible: bool | None = None) -> None:
        """Toggle or set HUD window visibility."""
        if self._closed:
            return
        if visible is None:
            self.is_visible = not self.is_visible
        else:
            self.is_visible = bool(visible)

        if self.is_visible:
            self.root.deiconify()
        else:
            self.root.withdraw()
        with self.controller._lock:
            self.controller.snapshot.is_visible = self.is_visible

    def toggle_compact(self, compact: bool | None = None) -> None:
        """Toggle compact mode (shows only header and orb status)."""
        if self._closed:
            return
        if compact is None:
            self.is_compact = not self.is_compact
        else:
            self.is_compact = bool(compact)

        curr_x = self.root.winfo_x()
        curr_y = self.root.winfo_y()

        if self.is_compact:
            self.body_frame.pack_forget()
            self.root.geometry(f"{self.width}x{self.compact_height}+{curr_x}+{curr_y}")
            self.btn_compact.config(text="□")
        else:
            self.body_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))
            self.root.geometry(f"{self.width}x{self.height}+{curr_x}+{curr_y}")
            self.btn_compact.config(text="—")
        with self.controller._lock:
            self.controller.snapshot.compact_mode = self.is_compact

    def toggle_silent(self, silent: bool | None = None) -> None:
        """Toggle silent mode."""
        if self._closed:
            return
        if silent is None:
            curr = self.controller.snapshot.silent_mode
            new_val = not curr
        else:
            new_val = bool(silent)

        with self.controller._lock:
            self.controller.snapshot.silent_mode = new_val
        config.SILENT_MODE = new_val
        self.btn_silent.config(text="🔇" if new_val else "🔊")

    # -----------------------------------------------------------------------
    # Orb Rendering & Smooth Animation Loop
    # -----------------------------------------------------------------------

    def _animate_orb(self) -> None:
        """Draw the pulsing orb on the canvas based on active state."""
        if self._closed:
            return
        self.anim_tick += 1
        self.orb_phase += 0.08
        state = self.controller.snapshot.state

        # Color schemes & pulse rates
        cx, cy = 38, 38
        base_radius = 20.0

        if state == HUDState.IDLE:
            pulse = math.sin(self.orb_phase * 1.0) * 2.0
            primary_color = "#00e5ff"
            glow_color = "#005577"
            inner_color = "#001b26"
        elif state == HUDState.LISTENING:
            pulse = math.sin(self.orb_phase * 2.5) * 5.0
            primary_color = "#00e676"
            glow_color = "#004d20"
            inner_color = "#00240d"
        elif state == HUDState.THINKING:
            pulse = math.sin(self.orb_phase * 3.5) * 3.0
            primary_color = "#ffd600"
            glow_color = "#665400"
            inner_color = "#2b2300"
        elif state == HUDState.SPEAKING:
            pulse = math.sin(self.orb_phase * 4.0) * 6.0
            primary_color = "#7c4dff"
            glow_color = "#3700b3"
            inner_color = "#18004f"
        elif state == HUDState.FOLLOW_UP:
            pulse = math.sin(self.orb_phase * 2.0) * 4.0
            primary_color = "#1de9b6"
            glow_color = "#004d40"
            inner_color = "#00251f"
        else:
            pulse = 0.0
            primary_color = COLOR_DIM
            glow_color = "#21262d"
            inner_color = COLOR_BG

        self.orb_canvas.delete("all")

        r_outer = base_radius + 9 + pulse
        r_mid = base_radius + 4 + (pulse * 0.5)
        r_core = base_radius + (pulse * 0.2)

        # Outer soft glow halo
        self.orb_canvas.create_oval(
            cx - r_outer,
            cy - r_outer,
            cx + r_outer,
            cy + r_outer,
            fill=glow_color,
            outline="",
        )

        # Middle energy ring
        self.orb_canvas.create_oval(
            cx - r_mid,
            cy - r_mid,
            cx + r_mid,
            cy + r_mid,
            fill=inner_color,
            outline=primary_color,
            width=1.5,
        )

        # Inner core orb
        self.orb_canvas.create_oval(
            cx - r_core,
            cy - r_core,
            cx + r_core,
            cy + r_core,
            fill=primary_color,
            outline="",
        )

        # Inner highlight specular dot
        dot_r = max(2.0, r_core * 0.3)
        self.orb_canvas.create_oval(
            cx - (r_core * 0.4) - dot_r,
            cy - (r_core * 0.4) - dot_r,
            cx - (r_core * 0.4) + dot_r,
            cy - (r_core * 0.4) + dot_r,
            fill="#ffffff",
            outline="",
        )

        # Loop every 40 ms (25 FPS)
        if not self._closed:
            self._after_orb_id = self.root.after(40, self._animate_orb)

    # -----------------------------------------------------------------------
    # Event Queue Processor
    # -----------------------------------------------------------------------

    def _process_events(self) -> None:
        """Drain events posted to controller queue and update Tk widgets."""
        if self._closed:
            return
        while not self.controller.event_queue.empty():
            try:
                event = self.controller.event_queue.get_nowait()
                self._handle_event(event)
            except queue.Empty:
                break

        # Re-check in 30 ms
        if not self._closed:
            self._after_events_id = self.root.after(30, self._process_events)

    def _handle_event(self, event: HUDEvent) -> None:
        t = event.event_type
        d = event.data

        if t == HUDEventType.SET_STATE:
            st = d.get("state", HUDState.IDLE)
            self._update_state_display(st)

        elif t == HUDEventType.SET_TRANSCRIPT:
            text = d.get("text", "")
            self.lbl_transcript.config(
                text=f'"{text}"' if text else "(No recent utterance)",
                fg=COLOR_TEXT if text else COLOR_DIM,
            )

        elif t == HUDEventType.SET_PLAN:
            title = d.get("title", "")
            steps = d.get("steps", [])
            self._render_plan(title, steps)

        elif t == HUDEventType.UPDATE_STEP:
            idx = d.get("index", 1)
            status = d.get("status", StepStatus.RUNNING)
            err = d.get("error")
            self._update_step_widget(idx, status, err)

        elif t == HUDEventType.SET_REPLY:
            reply = d.get("reply", "")
            self.lbl_reply.config(text=reply or "Standing by.")

        elif t == HUDEventType.SET_DETAIL:
            detail = d.get("detail", "")
            if detail:
                self.txt_detail.delete("1.0", tk.END)
                self.txt_detail.insert(tk.END, detail)
                self.txt_detail.pack(fill=tk.X, pady=(4, 0))
            else:
                self.txt_detail.pack_forget()

        elif t == HUDEventType.SET_COUNTDOWN:
            secs = float(d.get("seconds", 0.0))
            if secs > 0:
                self.lbl_countdown.config(
                    text=f"Follow-up window: {secs:.1f}s (Esc to exit)",
                    fg=COLOR_ACCENT,
                )
            else:
                if self.controller.snapshot.state == HUDState.IDLE:
                    self.lbl_countdown.config(text="Hold F9 to speak", fg=COLOR_DIM)

        elif t == HUDEventType.TOGGLE_SILENT:
            self.toggle_silent(d.get("silent"))

        elif t == HUDEventType.TOGGLE_COMPACT:
            self.toggle_compact(d.get("compact"))

        elif t == HUDEventType.TOGGLE_VISIBILITY:
            self.toggle_visibility(d.get("visible"))

        elif t == HUDEventType.CLEAR:
            self.lbl_transcript.config(text="(No recent utterance)", fg=COLOR_DIM)
            self.lbl_reply.config(text="Standing by.")
            self.txt_detail.pack_forget()
            self._clear_plan_widgets()

    def _update_state_display(self, state: HUDState) -> None:
        """Update textual badges and labels corresponding to state."""
        names = {
            HUDState.IDLE: ("STANDBY", COLOR_DIM, "Hold F9 to speak"),
            HUDState.LISTENING: ("LISTENING", COLOR_SUCCESS, "Listening to you..."),
            HUDState.THINKING: ("THINKING", COLOR_WARNING, "Formulating plan..."),
            HUDState.SPEAKING: ("SPEAKING", COLOR_SPEAKING, "Speaking reply..."),
            HUDState.FOLLOW_UP: ("FOLLOW-UP", COLOR_ACCENT, "Speak follow-up now..."),
        }
        badge_text, color, status_text = names.get(state, ("IDLE", COLOR_DIM, ""))
        self.lbl_badge.config(text=badge_text, fg=color)
        self.lbl_orb_status.config(text=badge_text.capitalize(), fg=color)
        if state != HUDState.FOLLOW_UP:
            self.lbl_countdown.config(text=status_text, fg=COLOR_DIM)

    def _render_plan(self, title: str, steps: list[str]) -> None:
        """Render plan step widgets."""
        self._clear_plan_widgets()
        if not steps:
            self.lbl_no_plan.pack(anchor="w", pady=2)
            self.lbl_plan_title.config(text="PLAN")
            return

        self._step_total = len(steps)
        self._step_done = 0
        self._plan_title_base = title[:28] if title else "PLAN"
        self.lbl_plan_title.config(
            text=f"PLAN: {self._plan_title_base} (0/{self._step_total})" if title else f"PLAN (0/{self._step_total})"
        )

        self._step_rows = []
        for idx, desc in enumerate(steps):
            step_num = idx + 1
            row = tk.Frame(self.steps_container, bg=COLOR_PANEL)
            row.pack(fill=tk.X, pady=1)
            self._step_rows.append(row)

            lbl_icon = tk.Label(
                row,
                text=f"{step_num}.",
                font=("Consolas", 8, "bold"),
                fg=COLOR_DIM,
                bg=COLOR_PANEL,
                width=3,
                anchor="e",
            )
            lbl_icon.pack(side=tk.LEFT)

            lbl_desc = tk.Label(
                row,
                text=desc,
                font=("Segoe UI", 8),
                fg=COLOR_TEXT,
                bg=COLOR_PANEL,
                anchor="w",
                justify="left",
                wraplength=self.width - 70,
            )
            lbl_desc.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

    def _update_step_widget(self, index: int, status: StepStatus, error: str | None = None) -> None:
        """Update icon/color of a specific step."""
        rows = getattr(self, "_step_rows", [])
        # Note: rows index is index - 1
        row_idx = index - 1
        if 0 <= row_idx < len(rows):
            row = rows[row_idx]
            children = row.winfo_children()
            if len(children) >= 2:
                icon_lbl, desc_lbl = children[0], children[1]
                if status == StepStatus.RUNNING:
                    icon_lbl.config(text="▶", fg=COLOR_WARNING)
                    desc_lbl.config(fg=COLOR_WARNING)
                elif status == StepStatus.OK:
                    icon_lbl.config(text="✓", fg=COLOR_SUCCESS)
                    desc_lbl.config(fg=COLOR_SUCCESS)
                    self._step_done = getattr(self, "_step_done", 0) + 1
                    total = getattr(self, "_step_total", len(rows))
                    base = getattr(self, "_plan_title_base", "PLAN")
                    self.lbl_plan_title.config(text=f"PLAN: {base} ({self._step_done}/{total})")
                elif status == StepStatus.FAILED:
                    icon_lbl.config(text="✗", fg=COLOR_ERROR)
                    err_hint = f" ({error})" if error else ""
                    desc_lbl.config(text=f"{desc_lbl.cget('text')}{err_hint}", fg=COLOR_ERROR)

    def _clear_plan_widgets(self) -> None:
        """Remove all step rows."""
        self._step_rows = []
        for child in self.steps_container.winfo_children():
            child.destroy()
        self.lbl_no_plan = tk.Label(
            self.steps_container,
            text="No active plan",
            font=("Segoe UI", 8),
            fg=COLOR_DIM,
            bg=COLOR_PANEL,
            anchor="w",
        )
