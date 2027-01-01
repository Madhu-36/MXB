"""MXB (Machine eXecutive Brain) – Main Entry Point.

Usage:
    python main.py             # Voice mode with JARVIS-style HUD (Push-to-talk on F9, Esc to quit)
    python main.py --text      # Text interactive loop (no microphone needed)
    python main.py --silent    # Disable spoken voice output
    python main.py --dry-run   # Preview AI plans without executing them
    python main.py --no-hud    # Disable Tkinter HUD window (headless console only)
"""

from __future__ import annotations

import argparse
import collections
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

# Enable line buffering on Windows so stdout is never stuck in block-buffers
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

import config
from core.brain import Brain
from core.conversation import ConversationSession, is_conversation_exit_phrase
from hud.controller import HeadlessHUD, HUDController
from hud.state import HUDState
from memory.store import Memory
from safety.logger import log_action
from voice.tts import Speaker


def text_loop(brain: Brain, hud: HUDController | None = None) -> None:
    """Run interactive text loop."""
    print(f"\n{config.ASSISTANT_NAME} – Text Mode (Type 'quit' or 'exit' to leave)")
    if brain.dry_run:
        print("[DRY-RUN ACTIVE] Plans will be validated and displayed, but not executed.")
    print("Type a command:\n")

    while True:
        try:
            user_input = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue

        if user_input.lower() in ("quit", "exit", "bye"):
            farewell = f"Goodbye, {config.ADDRESS_TERM}." if config.ADDRESS_TERM else "Goodbye!"
            print(f"{config.ASSISTANT_NAME}> {farewell}")
            if hud:
                hud.set_reply(farewell)
                hud.set_state(HUDState.SPEAKING)
            if brain.speaker and hasattr(brain.speaker, "say"):
                brain.speaker.say(farewell)
            break

        try:
            if hud:
                hud.set_transcript(user_input)
                hud.set_state(HUDState.THINKING)

            result = brain.process(user_input)

            # Only print result if brain didn't already display it
            if not result.data.get("already_printed") and not result.reply.startswith("Plan rejected"):
                print(f"{config.ASSISTANT_NAME}> {result.reply}", flush=True)
        except Exception as exc:
            print(f"\n[Execution Error] {exc}")
            traceback.print_exc()
            if brain.speaker and hasattr(brain.speaker, "say"):
                brain.speaker.say(f"Apologies, an error occurred, {config.ADDRESS_TERM}.")


def voice_loop(
    brain: Brain,
    hud: HUDController | None = None,
    is_running: list[bool] | None = None,
    root: Any | None = None,
    active_stream_holder: list[Any] | None = None,
) -> None:
    """Run push-to-talk voice loop with F9 hotkey, automatic follow-up conversation window, and Esc kill switch."""
    try:
        import keyboard as kb
    except ImportError:
        print("ERROR: 'keyboard' library not found. Falling back to text mode.")
        text_loop(brain, hud)
        return

    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        print("ERROR: 'sounddevice' or 'numpy' not found. Falling back to text mode.")
        text_loop(brain, hud)
        return

    try:
        from stt import transcribe
    except ImportError:
        print("ERROR: 'stt' module could not be imported. Falling back to text mode.")
        traceback.print_exc()
        text_loop(brain, hud)
        return

    print(f"\n{config.ASSISTANT_NAME} – Voice Mode", flush=True)
    print(f"Hold [{config.PUSH_TO_TALK_KEY.upper()}] to start or speak when idle.", flush=True)
    print(f"After {config.ASSISTANT_NAME} speaks, follow-up listening stays active for {config.CONVERSATION_WINDOW:.0f}s.", flush=True)
    print(f"Press [{config.TTS_STOP_KEY.upper()}] to stop speech, [{config.KILL_SWITCH_KEY.upper()}] to exit.", flush=True)
    print(f"STT Language: {config.STT_LANGUAGE} | Provider: {config.LLM_PROVIDER}\n", flush=True)

    sample_rate = config.AUDIO_SAMPLE_RATE
    channels = config.AUDIO_CHANNELS
    dtype = config.AUDIO_DTYPE
    device = config.INPUT_DEVICE

    # Rolling pre-buffer configuration
    block_duration = 0.05  # 50 ms blocks
    block_samples = int(sample_rate * block_duration)
    pre_buffer_blocks = int(config.PRE_BUFFER_SECONDS / block_duration)
    pre_buffer: collections.deque[np.ndarray] = collections.deque(maxlen=pre_buffer_blocks)

    try:
        stream = sd.InputStream(
            samplerate=sample_rate,
            channels=channels,
            dtype=dtype,
            device=device,
            blocksize=block_samples,
        )
        stream.start()
        if active_stream_holder is not None:
            active_stream_holder[0] = stream
    except Exception as exc:
        print(f"\n[Microphone Error] Could not initialize input stream: {exc}")
        traceback.print_exc()
        if brain.speaker and hasattr(brain.speaker, "say"):
            brain.speaker.say("Microphone initialization error.")
        print("Falling back to text mode.\n")
        text_loop(brain, hud)
        return

    session = ConversationSession(window_duration=config.CONVERSATION_WINDOW, hud=hud)
    if hud:
        hud.set_state(HUDState.IDLE)

    # Threshold for energy-based voice activity detection during follow-up window
    vad_energy_threshold = 0.02
    silence_limit_sec = 0.9

    try:
        while is_running is None or (is_running and is_running[0]):
            # 1. Global Emergency Kill Switch
            if kb.is_pressed(config.KILL_SWITCH_KEY):
                print(f"\n[Kill Switch] Exiting {config.ASSISTANT_NAME}...", flush=True)
                if brain.speaker and hasattr(brain.speaker, "stop"):
                    brain.speaker.stop()
                if brain.speaker and hasattr(brain.speaker, "say"):
                    brain.speaker.say(f"Goodbye, {config.ADDRESS_TERM}.")
                log_action("kill_switch_pressed")
                session.close()
                if is_running is not None:
                    is_running[0] = False
                if root:
                    try:
                        root.after(0, root.destroy)
                    except Exception:
                        pass
                break

            # 2. Speech interrupt hotkey (F10) & mute mic while MXB speaks
            if kb.is_pressed(config.TTS_STOP_KEY) and brain.speaker and hasattr(brain.speaker, "stop"):
                brain.speaker.stop()
                if hud and hud.snapshot.state == HUDState.SPEAKING:
                    hud.set_state(HUDState.IDLE)

            if brain.speaker and hasattr(brain.speaker, "is_speaking") and brain.speaker.is_speaking:
                if hud and hud.snapshot.state != HUDState.SPEAKING:
                    hud.set_state(HUDState.SPEAKING)
                pre_buffer.clear()
                time.sleep(0.04)
                continue

            # Read a 50ms block from the audio input stream
            data, overflowed = stream.read(block_samples)

            # ---------------------------------------------------------------
            # Mode A: Push-to-Talk (Hold F9)
            # ---------------------------------------------------------------
            if kb.is_pressed(config.PUSH_TO_TALK_KEY):
                session.close()

                if brain.speaker and hasattr(brain.speaker, "stop"):
                    brain.speaker.stop()

                print("🎤 Listening... (hold F9, release when done)")
                if hud:
                    hud.set_state(HUDState.LISTENING)

                press_start = time.time()
                recording_chunks: list[np.ndarray] = list(pre_buffer)
                recording_chunks.append(data.copy())

                while kb.is_pressed(config.PUSH_TO_TALK_KEY):
                    chunk, _ = stream.read(block_samples)
                    recording_chunks.append(chunk.copy())

                press_duration = time.time() - press_start
                if press_duration < config.MIN_UTTERANCE_SECONDS:
                    print("Hold F9 a bit longer")
                    if hud:
                        hud.set_countdown(0.0)
                        hud.set_state(HUDState.IDLE)
                    pre_buffer.clear()
                    continue

                # Post-roll recording to prevent clipping trailing syllables
                post_roll_start = time.time()
                while time.time() - post_roll_start < config.POST_BUFFER_SECONDS:
                    chunk, _ = stream.read(block_samples)
                    recording_chunks.append(chunk.copy())

                pre_buffer.clear()

                if not recording_chunks:
                    continue

                audio_data = np.concatenate(recording_chunks, axis=0).flatten()
                print("Processing speech...")
                if hud:
                    hud.set_state(HUDState.THINKING)

                try:
                    text = transcribe(audio_data, engine=config.STT_ENGINE)
                    if not text:
                        if hud:
                            hud.set_state(HUDState.IDLE)
                        continue

                    if hud:
                        hud.set_transcript(text)

                    # Process utterance through Brain
                    result = brain.process(text)
                    if not result.data.get("already_printed") and not result.reply.startswith("Plan rejected"):
                        print(f"{config.ASSISTANT_NAME}> {result.reply}", flush=True)

                    # After speaking, open follow-up conversation window!
                    session.start(config.CONVERSATION_WINDOW)

                except Exception as err:
                    print(f"\n[Voice Processing Error] {err}")
                    traceback.print_exc()
                    if brain.speaker and hasattr(brain.speaker, "say"):
                        brain.speaker.say(f"Apologies, I encountered an error, {config.ADDRESS_TERM}.")
                    log_action("voice_process_error", {"error": str(err)})
                    if hud:
                        hud.set_state(HUDState.IDLE)
                continue

            # ---------------------------------------------------------------
            # Mode B: Follow-Up Conversation Window (Hands-Free Listening)
            # ---------------------------------------------------------------
            if session.active:
                remaining = session.tick()
                if remaining <= 0.0:
                    continue

                # Calculate RMS audio energy of the incoming block
                rms = float(np.sqrt(np.mean(data**2)))

                if rms > vad_energy_threshold:
                    # Speech detected during follow-up window!
                    print("🎤 Speech detected (follow-up)...")
                    if hud:
                        hud.set_state(HUDState.LISTENING)

                    follow_chunks: list[np.ndarray] = list(pre_buffer)
                    follow_chunks.append(data.copy())

                    silence_start: float | None = None
                    max_follow_speech_sec = 10.0
                    follow_start = time.time()

                    while time.time() - follow_start < max_follow_speech_sec:
                        chunk, _ = stream.read(block_samples)
                        follow_chunks.append(chunk.copy())
                        chunk_rms = float(np.sqrt(np.mean(chunk**2)))

                        if chunk_rms < vad_energy_threshold:
                            if silence_start is None:
                                silence_start = time.time()
                            elif time.time() - silence_start >= silence_limit_sec:
                                # Silence threshold reached, stop recording
                                break
                        else:
                            silence_start = None

                    pre_buffer.clear()
                    if not follow_chunks:
                        continue

                    audio_data = np.concatenate(follow_chunks, axis=0).flatten()
                    print("Processing follow-up...")
                    if hud:
                        hud.set_state(HUDState.THINKING)

                    try:
                        text = transcribe(audio_data, engine=config.STT_ENGINE)
                        if not text:
                            if hud:
                                hud.set_state(HUDState.FOLLOW_UP)
                            continue

                        if hud:
                            hud.set_transcript(text)

                        # Check if user said an exit phrase (e.g. "that's all", "never mind")
                        if is_conversation_exit_phrase(text):
                            ack = f"Understood, {config.ADDRESS_TERM}. Standing by."
                            print(f"{config.ASSISTANT_NAME}> {ack}")
                            session.close()
                            if hud:
                                hud.set_reply(ack)
                                hud.set_state(HUDState.SPEAKING)
                            if brain.speaker and hasattr(brain.speaker, "say"):
                                brain.speaker.say(ack)
                            continue

                        # Execute follow-up command
                        result = brain.process(text)
                        if not result.data.get("already_printed") and not result.reply.startswith("Plan rejected"):
                            print(f"{config.ASSISTANT_NAME}> {result.reply}", flush=True)

                        # Re-arm follow-up window for subsequent turns
                        session.start(config.CONVERSATION_WINDOW)

                    except Exception as err:
                        print(f"\n[Follow-up Error] {err}")
                        traceback.print_exc()
                        session.close()
                        if hud:
                            hud.set_state(HUDState.IDLE)
                else:
                    pre_buffer.append(data.copy())
                    time.sleep(0.01)
                continue

            # ---------------------------------------------------------------
            # Mode C: Idle Standby (Buffering rolling audio)
            # ---------------------------------------------------------------
            pre_buffer.append(data.copy())
            time.sleep(0.01)

    finally:
        if active_stream_holder is not None:
            active_stream_holder[0] = None
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass


AFFIRMATIVE_TERMS = {
    "yes", "yeah", "yep", "sure", "proceed", "go ahead",
    "add it", "do it", "confirm", "okay", "ok", "please do",
    "allow", "approve", "accept", "positive",
}

NEGATIVE_TERMS = {
    "no", "nope", "not", "cancel", "dont", "don't", "do not",
    "stop", "never mind", "nevermind", "abort", "negative",
    "deny", "reject", "decline", "don't do it",
}


def parse_confirmation_response(text: str) -> bool:
    """Parse spoken or text confirmation using negative-first word-boundary matching.

    Returns True only when an affirmative word/phrase is matched on word boundaries
    and NO negative word/phrase is present. Fails closed (False) on ambiguity.
    """
    if not text or not text.strip():
        return False

    normalized = re.sub(r"\s+", " ", text.strip().lower())

    # Check negative phrases/words FIRST on word boundaries to fail closed safely
    for term in NEGATIVE_TERMS:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized):
            return False

    for term in AFFIRMATIVE_TERMS:
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized):
            return True

    return False


def cli_confirm(prompt: str) -> bool:
    """Console fallback confirmation prompt for ASK tier actions."""
    print(f"\n⚠️  CONFIRMATION REQUIRED: {prompt}", flush=True)
    try:
        ans = input("Proceed? [y/N]: ").strip().lower()
        return ans in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def make_confirm_handler(
    is_text: bool,
    hud: HUDController | None = None,
    speaker: Any | None = None,
    active_stream_holder: list[Any] | None = None,
) -> Callable[[str], bool]:
    """Create an intelligent confirmation handler suitable for text or voice mode."""
    if is_text:
        return cli_confirm

    def voice_confirm(prompt: str) -> bool:
        print(f"\n⚠️  VOICE CONFIRMATION REQUIRED: {prompt}", flush=True)

        if hud:
            hud.set_reply(prompt)
            hud.set_state(HUDState.SPEAKING)

        if speaker and hasattr(speaker, "say"):
            speaker.say(config.format_for_speech(prompt))
            time.sleep(0.3)
            # Wait until MXB finishes speaking prompt
            while speaker and hasattr(speaker, "is_speaking") and speaker.is_speaking:
                time.sleep(0.05)

        if hud:
            hud.set_state(HUDState.LISTENING)

        print("🎤 Listening for voice confirmation ('yes' / 'no')...", flush=True)

        try:
            import keyboard as kb
            import numpy as np
            import sounddevice as sd
            from stt import transcribe

            sample_rate = config.AUDIO_SAMPLE_RATE
            block_samples = int(sample_rate * 0.05)
            listen_timeout = 6.0
            vad_threshold = 0.02
            silence_limit = 0.8

            stream = None
            own_stream = False
            if active_stream_holder and active_stream_holder[0]:
                stream = active_stream_holder[0]
            else:
                try:
                    stream = sd.InputStream(
                        samplerate=sample_rate,
                        channels=config.AUDIO_CHANNELS,
                        dtype=config.AUDIO_DTYPE,
                        device=config.INPUT_DEVICE,
                        blocksize=block_samples,
                    )
                    stream.start()
                    own_stream = True
                except Exception:
                    stream = None

            if not stream:
                return False

            chunks: list[np.ndarray] = []
            speech_detected = False
            silence_start: float | None = None
            start_time = time.time()

            try:
                while time.time() - start_time < listen_timeout:
                    if kb.is_pressed(config.KILL_SWITCH_KEY):
                        return False

                    data, _ = stream.read(block_samples)
                    energy = float(np.sqrt(np.mean(data**2)))

                    if kb.is_pressed(config.PUSH_TO_TALK_KEY) or energy > vad_threshold:
                        speech_detected = True
                        chunks.append(data.copy())
                        silence_start = None
                    elif speech_detected:
                        chunks.append(data.copy())
                        if silence_start is None:
                            silence_start = time.time()
                        elif time.time() - silence_start >= silence_limit:
                            break
                    time.sleep(0.01)

                if chunks:
                    audio_arr = np.concatenate(chunks, axis=0).flatten()
                    recognized = transcribe(audio_arr, engine=config.STT_ENGINE).strip().lower()
                    print(f'Voice confirmation captured: "{recognized}"', flush=True)

                    if recognized:
                        return parse_confirmation_response(recognized)

            finally:
                if own_stream and stream:
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        pass

        except Exception as exc:
            print(f"[Voice Confirmation Exception] {exc}", flush=True)

        return False

    return voice_confirm


def check_proactive_habit_offer(
    memory: Memory,
    confirm_handler: Callable[[str], bool] | None = None,
    log_file: Path | None = None,
) -> bool:
    """Offer once at startup to save a detected recurring habit as a macro (opt-in only)."""
    if not getattr(config, "PROACTIVE_HABITS_ENABLED", False) or config.is_quiet_hours():
        return False

    from core.habits import detect_recurring_habit, record_habit_outcome

    suggestion = detect_recurring_habit(memory, log_file=log_file)
    if not suggestion or not confirm_handler:
        return False

    approved = bool(confirm_handler(suggestion.prompt))
    record_habit_outcome(memory, suggestion.signature, accepted=approved)
    if approved:
        steps: list[dict[str, Any]] = []
        for token in suggestion.actions:
            if token.startswith("open_app:"):
                steps.append({"tool": "open_app", "args": {"app_name": token.split(":", 1)[1]}})
            elif token.startswith("open_url:"):
                steps.append({"tool": "open_url", "args": {"url": token.split(":", 1)[1]}})
            elif token == "tell_time":
                steps.append({"tool": "get_datetime", "args": {"query_type": "time"}})
            elif token == "tell_date":
                steps.append({"tool": "get_datetime", "args": {"query_type": "date"}})
            elif token in ("good_morning", "morning_briefing"):
                steps.append({"tool": "morning_briefing", "args": {}})
        if steps:
            macro_name = f"habit_{suggestion.target_hour:02d}h"
            if hasattr(memory, "save_macro"):
                try:
                    memory.save_macro(macro_name, steps)
                except ValueError:
                    return False
            else:
                memory.data.setdefault("macros", {})[macro_name] = steps
                memory.save()
    return approved


def main() -> None:
    """CLI Entry point for MXB."""
    parser = argparse.ArgumentParser(description=f"{config.ASSISTANT_NAME} – Machine eXecutive Brain")
    parser.add_argument("--text", action="store_true", help="Launch interactive text mode (mic not required)")
    parser.add_argument("--silent", action="store_true", help="Disable text-to-speech output")
    parser.add_argument("--dry-run", action="store_true", help="Preview AI plans without executing them")
    parser.add_argument("--no-hud", action="store_true", help="Disable Tkinter HUD window (headless console)")
    args = parser.parse_args()

    print(r"""
  __  ____  ______
 |  \/  \ \/ /  _ \
 | |\/| |\  /| |_) |
 | |  | |/  \|  _ <
 |_|  |_/_/\_\_| \_\
  Machine eXecutive Brain (MXB)
""")

    if args.silent:
        config.SILENT_MODE = True

    speaker: Speaker | None = None
    if not config.SILENT_MODE:
        try:
            speaker = Speaker()
        except Exception as exc:
            print(f"Warning: TTS initialization failed ({exc}). Running silently.")

    # Determine HUD mode
    use_gui_hud = config.HUD_ENABLED and not args.no_hud and not args.text
    hud_ctrl: HUDController

    if use_gui_hud:
        try:
            import tkinter as tk
            from hud.window import HUDWindow
            hud_ctrl = HUDController()
        except Exception as err:
            print(f"[Warning] GUI HUD unavailable ({err}). Running headless.")
            hud_ctrl = HeadlessHUD()
            use_gui_hud = False
    else:
        hud_ctrl = HeadlessHUD()

    if config.SILENT_MODE:
        hud_ctrl.toggle_silent(True)

    active_stream_holder: list[Any] = [None]
    confirm_handler = make_confirm_handler(
        is_text=args.text,
        hud=hud_ctrl,
        speaker=speaker,
        active_stream_holder=active_stream_holder,
    )

    memory = Memory()
    brain = Brain(
        memory=memory,
        speaker=speaker,
        confirm_callback=confirm_handler,
        dry_run=args.dry_run,
        hud=hud_ctrl,
    )

    log_action("session_start", {
        "mode": "text" if args.text else "voice",
        "dry_run": args.dry_run,
        "hud": use_gui_hud,
    })

    if not args.dry_run:
        try:
            from core.scheduler import restore_pending_schedules
            restore_pending_schedules(
                on_fire=lambda msg: speaker.say(msg) if speaker and hasattr(speaker, "say") else None,
            )
        except Exception:
            pass

        if getattr(config, "PROACTIVE_HABITS_ENABLED", False):
            try:
                check_proactive_habit_offer(memory, confirm_handler=confirm_handler)
            except Exception:
                pass

    if args.text:
        text_loop(brain, hud_ctrl)
    elif use_gui_hud:
        # Run HUD on the main thread and voice loop on a background worker thread
        root = tk.Tk()
        hud_window = HUDWindow(root, hud_ctrl)

        is_running = [True]

        def terminate_app():
            is_running[0] = False
            try:
                hud_window.close()
                root.destroy()
            except Exception:
                pass

        root.protocol("WM_DELETE_WINDOW", terminate_app)

        voice_thread = threading.Thread(
            target=voice_loop,
            args=(brain, hud_ctrl, is_running, root, active_stream_holder),
            daemon=True,
            name="MXB-VoiceLoop",
        )
        voice_thread.start()

        try:
            import keyboard as kb
            kb.add_hotkey(
                config.HUD_HOTKEY,
                lambda: root.after(0, hud_window.toggle_visibility),
            )
            if speaker and hasattr(speaker, "stop"):
                kb.add_hotkey(
                    config.TTS_STOP_KEY,
                    lambda: (
                        speaker.stop(),
                        hud_ctrl.set_state(HUDState.IDLE),
                    ),
                )
        except Exception:
            pass

        try:
            root.mainloop()
        except KeyboardInterrupt:
            is_running[0] = False
    else:
        voice_loop(brain, hud_ctrl, is_running=None, root=None, active_stream_holder=active_stream_holder)


if __name__ == "__main__":
    main()
