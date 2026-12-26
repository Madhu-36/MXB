"""Microphone test utility for MXB.

Lists input devices, records 5 seconds of audio at 16000 Hz float32 mono,
displays a live audio level meter, and tests the transcription pipeline.
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from typing import Sequence
import numpy as np

import config
from stt import level, prepare, transcribe

MIN_TEST_DURATION_SEC = 0.5
MAX_TEST_DURATION_SEC = 30.0


def list_audio_devices() -> None:
    """List available audio input devices."""
    import sounddevice as sd

    devices = sd.query_devices()
    default_input = sd.default.device[0]

    print("\n--- Audio Input Devices ---")
    input_found = False
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) > 0:
            input_found = True
            is_default = " [DEFAULT]" if idx == default_input else ""
            print(f"  [{idx}] {dev['name']} ({dev['max_input_channels']} in){is_default}")

    if not input_found:
        print("  No audio input devices found!")
    print("---------------------------\n")


def record_and_test(duration: float = 5.0, device: int | str | None = None) -> None:
    """Record audio for `duration` seconds while printing a level meter, then transcribe."""
    import sounddevice as sd

    sample_rate = config.AUDIO_SAMPLE_RATE
    channels = config.AUDIO_CHANNELS
    raw_device = config.INPUT_DEVICE if device is None else device
    selected_device = config.parse_input_device(raw_device)

    print(f"Preparing to record {duration:.1f}s from device: {selected_device if selected_device is not None else 'Default'}")
    print("Speak clearly into your microphone now...\n")

    recorded_chunks: list[np.ndarray] = []
    chunk_size = int(sample_rate * 0.1)  # 100ms chunks for live level meter

    start_time = time.time()
    try:
        with sd.InputStream(
            samplerate=sample_rate,
            channels=channels,
            dtype="float32",
            device=selected_device,
        ) as stream:
            while time.time() - start_time < duration:
                chunk, overflowed = stream.read(chunk_size)
                recorded_chunks.append(chunk.copy())
                elapsed = time.time() - start_time
                rms = level(chunk)

                # Draw 20-segment visual level meter
                bars = int(min(rms * 50, 20))
                meter = "█" * bars + "░" * (20 - bars)
                sys.stdout.write(f"\r[{elapsed:4.1f}s / {duration:4.1f}s] Level: [{meter}] (rms: {rms:.3f})")
                sys.stdout.flush()

        sys.stdout.write("\n\nRecording complete!\n")
    except Exception as exc:
        print(f"\n[Microphone Error] Could not record audio: {exc}")
        traceback.print_exc()
        return

    if not recorded_chunks:
        print("No audio captured.")
        return

    full_audio = np.concatenate(recorded_chunks, axis=0).flatten()
    print(f"Captured {len(full_audio)} samples ({len(full_audio) / sample_rate:.2f}s).")
    print(f"Max peak amplitude: {np.max(np.abs(full_audio)):.4f}")

    print("\nTranscribing recorded audio with stt.transcribe()...")
    result = transcribe(full_audio, engine=config.STT_ENGINE)

    print("\n--- Result ---")
    if result:
        print(f"SUCCESS: Transcribed text: \"{result}\"")
    else:
        print("NOTE: No words recognised. Check mic volume or internet connection (for Google STT).")
    print("--------------\n")


def _parse_duration(value: str) -> float:
    """Validate recording test duration in seconds."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid duration {value!r}") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("Duration must be greater than 0 seconds.")
    return max(MIN_TEST_DURATION_SEC, min(parsed, MAX_TEST_DURATION_SEC))


def _parse_device_arg(value: str) -> int | str | None:
    """Parse CLI --device value using config.parse_input_device."""
    try:
        return config.parse_input_device(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for mic_test diagnostic utility."""
    parser = argparse.ArgumentParser(description="MXB Microphone & STT Diagnostic Test")
    parser.add_argument("--list", action="store_true", help="List available input devices and exit")
    parser.add_argument(
        "--duration",
        type=_parse_duration,
        default=5.0,
        help="Recording duration in seconds (0.5 to 30.0, default: 5.0)",
    )
    parser.add_argument(
        "--device",
        type=_parse_device_arg,
        default=None,
        help="Input device index or substring name (defaults to config.INPUT_DEVICE)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    print("=" * 50)
    print("MXB Microphone & STT Diagnostic Test")
    print("=" * 50)

    try:
        list_audio_devices()
        if args.list:
            return
        record_and_test(duration=args.duration, device=args.device)
    except Exception as exc:
        print(f"\nFatal error in mic_test: {exc}")
        traceback.print_exc()


if __name__ == "__main__":
    main()
