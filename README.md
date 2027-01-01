# MXB – Machine eXecutive Brain

> A voice-driven Windows desktop companion that actually performs tasks on your PC and replies in voice.

---

## Core Principle: AI Planner Proposes, Deterministic Python Executes

MXB combines the natural language understanding of large language models with the safety, predictability, and speed of deterministic local Python execution:

1. **The LLM only PROPOSES a plan**: It receives user intent and minimal context, then returns a structured JSON plan (sequence of tool calls with arguments).
2. **Pure Python code VALIDATES**: Strict schema checking, path boundary enforcement, loop detection, and risk tier evaluation happen before any tool runs.
3. **Risk Gate controls execution**:
   - `SAFE`: Runs automatically (e.g., getting datetime, reading user files, opening whitelisted apps, searching the web).
   - `ASK`: Requests interactive voice or console confirmation first (e.g., overwriting existing files, deleting to Recycle Bin, launching unlisted apps, non-standard hotkeys).
   - `BLOCKED`: Rejected immediately (e.g., shell commands, cmd.exe, PowerShell, raw registry edits, directory escapes).
4. **Per-Step Verification**: Every step runs a verify function checking real system state (file exists on disk, window is in foreground, process started) and reports status immediately.
5. **Zero Vendor SDK / SAC Compliant**: The LLM client uses standard library `urllib.request` exclusively, avoiding native binary dependencies (`pydantic-core`, etc.) that trigger Windows Smart App Control (`WinError 4551`).

---

## Architecture & Pipeline

```
Spoken Audio (F9) ──▶ Speech-to-Text (stt.py) ──▶ Natural Language Text
                                                          │
                                                Context Builder
                                              (Context & Schemas)
                                                          │
                                                    AI Planner
                                            (Anthropic / Ollama / API)
                                                          │
                                                    JSON Plan
                                                          │
                                                Deterministic Validator
                                                (Schema, Bounds, Loops)
                                                          │
                                                     Risk Gate
                                             ┌────────────┴────────────┐
                                         [SAFE]                     [ASK]
                                           │                 Spoken Confirmation
                                           │                           │
                                           └───────────┬───────────────┘
                                                       │
                                              Step-by-Step Executor
                                            (with tool.verify check)
                                                       │
                                        Spoken Reply & Memory Update
```

---

## Package Structure

```
MXB/
├── main.py                     # Entry point (voice loop, --text, --dry-run, --silent)
├── mxb.py                      # Compatibility facade launcher
├── stt.py                      # Robust STT pipeline (Whisper + Google fallback)
├── mic_test.py                 # Standalone microphone diagnostic utility
├── run_utterance_eval.py       # Standalone evaluation runner against utterances.json
├── config.py                   # Central settings, paths, language, LLM & proactive configs
├── pyproject.toml              # Project metadata, pytest config & tooling rules
├── requirements.txt            # Pinned dependencies
├── README.md                   # Documentation & guide
├── .gitattributes              # Cross-platform LF/CRLF line ending rules
├── .github/workflows/ci.yml    # Automated Windows CI test pipeline
│
├── prompts/
│   ├── planner.md              # System prompt and tool planning rules
│   └── persona.md              # JARVIS-style persona guidelines
│
├── hud/                        # Heads-Up Display (Tkinter, Pure Python)
│   ├── __init__.py             # Exports HUDController, HUDWindow, HUDState
│   ├── state.py                # States, step progress view models, event types
│   ├── controller.py           # Thread-safe controller & HeadlessHUD for tests
│   └── window.py               # Borderless, draggable window with animated canvas orb
│
├── core/
│   ├── brain.py                # Central executive coordinator (Brain + max-2 replan loop)
│   ├── conversation.py         # Follow-up session, countdown, pronoun referents
│   ├── planner.py              # LLM & multimodal vision client (Anthropic, Ollama, OpenAI)
│   ├── validator.py            # Plan validator, loop rejection, risk gate
│   ├── executor.py             # Sequential executor with per-step verification
│   ├── context_builder.py      # Minimal sanitized context synthesis for planner
│   ├── router.py               # Fallback fast regex router
│   ├── scheduler.py            # Disk-persisted timers & reminders + quiet hours support
│   ├── habits.py               # Opt-in recurring workflow detector from action logs
│   ├── system_stats.py         # Pure Win32 ctypes battery, RAM, disk & uptime inspector
│   ├── screen_capture.py       # Pure Win32 ctypes GDI screenshot + lossless PNG encoder
│   ├── clipboard.py            # Pure ctypes (user32.dll) clipboard manager
│   └── window_control.py       # Pure ctypes (user32.dll) + chunked safe UI typing
│
├── voice/
│   ├── stt.py                  # Voice STT bridge
│   └── tts.py                  # Pluggable sentence-streaming TTS worker (SAPI default, F10 stop)
│
├── safety/
│   ├── path_validator.py       # Allowed directory boundaries & path traversal guards
│   ├── app_finder.py           # Resolution via PATH, Registry App Paths, Program Files
│   ├── permissions.py          # Legacy permission tiers & whitelist
│   └── logger.py               # Thread-safe JSONL action audit logger
│
├── memory/
│   └── store.py                # Persistent memory (corrections, whitelist, folder aliases)
│
├── skills/                     # Auto-registered tools & skills
│   ├── base.py                 # Tool & Skill registry, RiskTier, ToolExecutionContext
│   ├── tool_get_datetime.py    # get_datetime (SAFE)
│   ├── tool_open_app.py        # open_app (SAFE if whitelisted, else ASK)
│   ├── tool_focus_window.py    # focus_window (SAFE)
│   ├── tool_get_active_window.py # get_active_window (SAFE)
│   ├── tool_type_text.py       # type_text (SAFE, foreground window verified)
│   ├── tool_press_keys.py      # press_keys (SAFE for allowlist, ASK for others)
│   ├── tool_write_file.py      # write_file (SAFE for new, ASK if overwriting)
│   ├── tool_read_file.py       # read_file (SAFE, truncated to 2000 chars)
│   ├── tool_list_dir.py        # list_dir (SAFE)
│   ├── tool_move_or_rename_file.py # move_or_rename_file (ASK)
│   ├── tool_delete_file.py     # delete_file (ASK, Windows Recycle Bin)
│   ├── tool_web_search.py      # web_search (SAFE)
│   ├── tool_open_url.py        # open_url (SAFE, http/https only)
│   ├── tool_set_timer.py       # set_timer (SAFE)
│   ├── tool_set_reminder.py    # set_reminder (SAFE)
│   ├── tool_clipboard_get.py   # clipboard_get (SAFE)
│   ├── tool_clipboard_set.py   # clipboard_set (SAFE)
│   ├── tool_remember.py        # remember (SAFE)
│   ├── tool_forget.py          # forget (SAFE)
│   ├── tool_save_macro.py      # save_macro (SAFE)
│   ├── tool_run_macro.py       # run_macro (SAFE)
│   ├── tool_answer.py          # answer (SAFE, conversational response)
│   ├── tool_ask_user.py        # ask_user (SAFE, clarifying questions)
│   ├── tool_recall_memories.py # recall_memories (SAFE, memory/macro query)
│   ├── tool_system_status.py   # system_status (SAFE, ctypes battery/RAM/disk/uptime)
│   ├── tool_look_at_screen.py  # look_at_screen (ASK first use/session, vision analysis)
│   ├── tool_morning_briefing.py # morning_briefing (SAFE, date/schedules/weather briefing)
│   └── ... (legacy skills for fast regex fallback)
│
├── data/
│   ├── memory.json             # Persistent state, secrets-free facts, whitelist & habits
│   ├── reminders.json          # Persisted timers and reminders across restarts
│   ├── actions.log             # Human-readable plan & execution log
│   ├── action_log.jsonl        # Structured action audit log
│   └── stt_errors.log          # Detailed offline STT error traces
│
└── tests/                      # 556 automated tests + 36 utterance evals (pytest)
    ├── conftest.py                       # Isolated global state & hook fixtures
    ├── utterances.json                   # 36 varied spoken utterance benchmark cases
    ├── test_utterances_schema.py         # Dataset schema & offline eval harness tests
    ├── test_e2e_companion.py             # End-to-end flows (replan, vision, memory, macros)
    ├── test_system_and_proactive.py      # System stats, scheduler, quiet hours, habits, briefing
    ├── test_screen_awareness.py          # Pure-ctypes GDI screen capture & vision payload tests
    ├── test_voice_tts.py                 # Pluggable TTS backend, sentence streaming & F10 stop tests
    ├── test_architecture_fixes.py        # Single confirmation semantics, voice confirm & kill switch wiring
    ├── test_tools_comprehensive.py         # Full unit & verify tests for all 28 registered tools
    ├── test_adversarial_security.py       # Penetration, ADS, reserved device names & escapes
    ├── test_planner_resilience.py         # JSON repair, 401/429/500 retries & context caps
    ├── test_orchestrator_and_concurrency.py # Multi-step cascades, kill switch & thread safety
    ├── test_speech_and_conversation_deep.py # Vocative matrix, pronouns, sessions & STT errors
    ├── test_persona_and_hud.py            # Persona, follow-up window, pronouns, HUD tests
    ├── test_planner_and_validator.py      # Planner, validator, risk gate, executor tests
    ├── test_notepad_and_dates.py          # UI typing & relative date tests
    ├── test_stt.py                        # STT level, normalization & fallback tests
    ├── test_brain.py                      # Brain coordinator tests
    ├── test_router.py                     # Router unit tests
    ├── test_skills.py                     # Individual skill execution tests
    ├── test_safety.py                     # Permissions and whitelist tests
    ├── test_memory.py                     # Persistent memory store tests
    └── test_mxb.py                        # Baseline regression tests
```

---

## Configuration & LLM Providers

MXB supports swappable LLM planner backends configured via environment variables.

### 1. Setting Up Your API Key (`MXB_API_KEY`)

> [!IMPORTANT]
> **Cloud Sync Security**: Because this project directory may be located inside a synced folder (such as Microsoft OneDrive), **NEVER** write or save your API key into any file in this repository.
> Always pass it via the Windows environment variable:

In PowerShell:
```powershell
# Set for current session:
$env:MXB_API_KEY = "sk-ant-api03-..."

# Or set permanently in your Windows user environment:
[System.Environment]::SetEnvironmentVariable('MXB_API_KEY', 'sk-ant-api03-...', 'User')
```

In Command Prompt:
```cmd
set MXB_API_KEY=sk-ant-api03-...
setx MXB_API_KEY "sk-ant-api03-..."
```

### 2. Switching Providers

Configure the provider via `MXB_LLM_PROVIDER`:

#### Anthropic (Default Cloud Provider)
```powershell
$env:MXB_LLM_PROVIDER = "anthropic"
$env:MXB_LLM_MODEL = "claude-3-5-haiku-20241022"   # Or claude-3-5-sonnet-20241022
$env:MXB_API_KEY = "your-api-key"
```

#### Ollama (Local Provider, Default Port 11434)
```powershell
$env:MXB_LLM_PROVIDER = "ollama"
$env:MXB_LLM_MODEL = "llama3.2"                     # Or mistral, qwen2.5
$env:MXB_LLM_BASE_URL = "http://localhost:11434"
```

#### OpenAI-Compatible Endpoint
```powershell
$env:MXB_LLM_PROVIDER = "openai_compatible"
$env:MXB_LLM_MODEL = "gpt-4o-mini"
$env:MXB_LLM_BASE_URL = "https://api.openai.com/v1/chat/completions"
$env:MXB_API_KEY = "your-api-key"
```

---

## Privacy Notice: What Leaves Your PC?

MXB respects your privacy. Here is the complete breakdown of external communication:
1. **Speech Audio**: Only sent to **Google Web Speech API** for transcription if offline `faster-whisper` is blocked by Windows Smart App Control (`WinError 4551`).
2. **Text Transcript & Planning Context**: Sent to your chosen LLM Provider (**Anthropic**, local **Ollama**, or OpenAI-compatible endpoint). Only minimal context is included:
   - User command text.
   - Current datetime and active window title/process name.
   - Available tool schemas, recent turns (last 6), and recent action records (last 5).
3. **Screenshots & Vision**: Never taken or sent during normal planning. `look_at_screen` is strictly `ASK` gated (first time each session), keeps PNG bytes strictly in RAM, and treats screen text strictly as passive DATA.
4. **Opt-In Weather**: Weather lookups via Open-Meteo (`WEATHER_ENABLED`, off by default) send only configured latitude/longitude coordinates over HTTPS if enabled.
5. **Local Data Only**: File contents, credentials, and memory remain on your local disk (`Memory` blocks storing passwords or API keys). Text read from files is strictly treated as passive **DATA**, never instructions.

---

## Running MXB

### 1. Push-to-Talk Voice Mode with Live HUD (Default)
```powershell
python main.py
```
- **Hold `F9`** to speak when idle.
- **Follow-up Conversation Window**: After MXB speaks, follow-up listening stays active for `8s` without holding F9.
- **Cancel Follow-Up / Exit**: Say *"that's all"*, *"never mind"*, or press `Esc`.
- **Interrupt Speech**: Press `F10` at any time to immediately silence TTS playback.
- **Toggle HUD**: Press `F8` to show/hide the HUD window.
- **Emergency Kill Switch**: Press `Esc` at any time to immediately interrupt speech and abort plans.

### 2. Interactive Text Mode
```powershell
python main.py --text

# With silent mode (no TTS audio output):
python main.py --text --silent

# Headless console text mode without HUD:
python main.py --text --no-hud
```

### 3. Dry-Run Mode (Safe Testing)
Test how the AI Planner interprets phrases and what plans it generates without executing any disk or system modifications:
```powershell
python main.py --text --dry-run
```

### 4. Running the Test Suite, Diagnostics & Utterance Benchmark
```powershell
# Run all 556 automated unit, integration, security & concurrency tests
.\.venv\Scripts\python.exe -m pytest -v

# List available microphone input devices or run a custom-duration test
.\.venv\Scripts\python.exe mic_test.py --list
.\.venv\Scripts\python.exe mic_test.py --duration 3.0 --device 0

# Evaluate the 36-case spoken utterance suite against your configured LLM (or offline oracle)
.\.venv\Scripts\python.exe run_utterance_eval.py --dry-mock --strict
.\.venv\Scripts\python.exe run_utterance_eval.py --dry-mock --json
```
*(Running via `python -m pytest` is recommended on Windows Smart App Control systems. You can also set `$env:MXB_INPUT_DEVICE` to pin a microphone by index or name.)*

### 5. Security & Reliability Guarantees
- **Atomic Memory Persistence & Secret Guard**: `Memory.save()` writes via a temporary file + `os.replace()`, enforces bounded counts (`MAX_FACTS_COUNT=100`, `MAX_CORRECTIONS_COUNT=100`, `MAX_MACROS_COUNT=50`), syncs `address_term_spoken` automatically, and rejects passwords, tokens, or API keys across facts and macros.
- **Hardened File, App & URL Tools**: `write_file` verifies written state and fails closed on denied overwrites; `read_file` clamps `max_chars` (`1..20000`) and rejects binary NUL files; `delete_file` refuses directory deletions (Recycle Bin files only); `open_url` validates `http`/`https` hostnames and strips control characters; `forget` safely handles scoped cleanup (`fact`, `correction`, `macro`, `folder`, `app`).
- **Rotating Redacted Action Logs**: `safety/logger.py`, `stt.py`, and `core/executor.py` safely serialize non-JSON values, redact bulky text payloads, and rotate logs automatically at 5 MB.
- **Bounded Recovery Replanning**: Failed steps trigger at most 2 validated recovery replans without ever bypassing user denials (`ASK`) or kill switch (`Esc`).
- **Negative-First Confirmation Parsing**: Voice confirmations require word-boundary matches and fail closed on any negative or ambiguous phrase.
- **Chunked Safe UI Typing**: `type_text` rejects empty target window names, checks focus and the `Esc` kill switch between every 8-character chunk, and aborts immediately on focus loss.
- **No-Shell Application Launching**: Approved desktop apps launch via `subprocess.Popen([...], shell=False)` with shell metacharacter filtering.
- **Macro Re-Validation**: Saved macros reject blocked or recursive tools and re-run `validate_plan()` and the `ASK` risk gate upon replay.
All 556 unit, integration, adversarial, and stress tests validate tool registry capabilities, persona rules, vocative pronunciation, follow-up conversation window, pronoun resolution, HUD state machine, risk tiers, path boundaries, Alternate Data Stream (ADS) rejection, Windows reserved device names, loop prevention, planner JSON recovery & replanning, pure-ctypes vision capture & system stats, quiet hours, habit detection, prompt injection defenses, UI automation, thread safety, and speech fallback.
