# FocusGate (working name) — Design and Build Plan

An open-source, AI-powered dynamic app blocker for Windows 10/11 for self-management.
Working title: **FocusGate**. The name is easy to change before the first build.

Status: **APPROVED — decisions from the user are in §13.**

---

## 1. Goal

Keep the user on task (study, homework, deep work) without a parent or admin.

1. Watch the screen at random intervals.
2. Ask an AI model: "is this on-task or distracted?"
3. If distracted: close or minimize the distracting app and show a nudge.
4. Credit verified on-task time toward a study goal.
5. When the goal is met, unlock distractions for a reward period.

All AI calls go through **tinyllm** (`zozoheir/tinyllm`), so the user can switch
between local models (Ollama, llama.cpp) and cloud APIs (OpenAI, Anthropic, Gemini,
OpenRouter, Groq, etc.) from the UI. No provider logic lives in the app core.

### Non-goals (v1)

- Not a security product. A user with admin rights can always stop it. No kernel driver.
- No cloud account, no sync, no parent dashboard, no multi-user management.
- No macOS/Linux build. Windows 10 (1903+) and Windows 11 only.
- Not a content filter or a keylogger. Only the active window and a downscaled
  screenshot are used, and both stay in memory by default.

---

## 2. What we learned about tinyllm (facts checked 2026-12-29)

| Item | Finding | Effect on the plan |
|---|---|---|
| License | MIT | Compatible with an open-source app |
| Maintained? | Last push 2024-11-29, v0.1.1 on PyPI (Dec 2023), ~98 stars | Dormant. We pin a version and wrap it in one adapter module |
| Providers | Uses **LiteLLM** -> 100+ providers with one model string (`ollama/llama3`, `gpt-4o-mini`, `anthropic/claude-...`) | One model field + optional base URL + optional key covers all providers |
| Core API | `Function` / `tiny_function` decorator with Pydantic `output_model`, and an `Agent` class | Classification and nudge generation become two tinyllm functions with typed outputs |
| Config | `tinyllm.yaml` found via `TINYLLM_CONFIG_PATH`; holds provider API keys and Langfuse keys | App writes this file at runtime in `%APPDATA%`. Keys are decrypted only in memory, written to a user-only temp file, deleted after start |
| Dependencies | Heavy: `litellm`, `openai`, `langfuse`, `sqlalchemy`, `psycopg2-binary`, `asyncpg`, `pgvector`, `tiktoken`, `pydantic>=2`, ... | Installer grows by roughly 100+ MB. We keep them all for compatibility, and exclude unused DB drivers only if tests allow |
| Vision | Not confirmed in the source yet (LiteLLM messages support image content, tinyllm's own wrapper must be checked) | **Spike task M1**: confirm image input works through tinyllm; if not, add a small subclass of tinyllm's LiteLLM function that passes image content blocks |

Risk: tinyllm is dormant and installs many packages. Mitigation: pin versions,
one adapter file (`ai/tinyllm_adapter.py`), tests with a fake provider, and a
smoke test against Ollama. If tinyllm breaks on a new Python, we stay on the
build Python (3.12, see §9).

---

## 3. Tech stack (proposed)

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12 (64-bit) | tinyllm needs Pydantic v2 and an ecosystem that is safest on 3.12. The dev machine has 3.14, so we install 3.12 for the build venv |
| AI layer | `tinyllm` (pinned) + `litellm` (via tinyllm) | Required by the brief |
| GUI + tray | **PySide6** (Qt 6, LGPLv3) | Modern native look, Qt stylesheets, built-in tray icon, toast/overlay windows, good PyInstaller support |
| Screen capture | `mss` + `Pillow` (downscale to ~768 px wide, JPEG) | Fast, low CPU, no cursor, works on multi-monitor |
| Windows APIs | `pywin32`, `psutil`, `ctypes` | Active window info, minimize/close, process names |
| OCR fallback | Windows built-in OCR (`winrt-Windows.Media.Ocr` via `winsdk`) | No extra download, offline, no admin. Tesseract optional if `winsdk` is hard to package |
| Toast | `windows-toasts` (WinRT AppNotification) with a custom Qt overlay as fallback | Real Windows toast; needs an AppUserModelID that the installer registers |
| Key storage | Windows DPAPI (`CryptProtectData` via `win32crypt`) | Tied to the Windows user account, no extra service, no plaintext key on disk |
| Tests | `pytest` | Core logic only |
| Packaging | PyInstaller (onedir) -> Inno Setup 6 -> single `FocusGate-Setup-x.y.z.exe` | Standard, one-file installer for end users |
| License | MIT (proposed) | Simple and matches tinyllm |

---

## 4. Architecture

One app, one process tree, two roles in the same executable:

```
FocusGate.exe
├── UI process (PySide6, main thread)
│     ├── Main window: Dashboard | AI Provider | Rules & Intervals | Privacy
│     ├── Tray icon (QSystemTrayIcon): status, Pause 15/30/60 min, Open, Quit
│     └── Overlay window (fullscreen-top nudge, optional)
│
├── Monitor worker (QThread, always running while app is alive)
│     ├── Scheduler        random timer, uniform in [min, max] seconds
│     ├── Capture          active window info (title, exe, pid) + screenshot
│     ├── Classifier  ──►  tinyllm Function: classify_state
│     ├── Policy / State machine (Monitoring → Studying → Unlocked)
│     ├── Enforcer         minimize / close / block the distracting app
│     └── Notifier         toast or overlay with the nudge message
│
└── Local storage  %APPDATA%\FocusGate\
      config.json       settings (no secrets in plaintext)
      secrets.dat       API keys, DPAPI-encrypted per user
      tinyllm.yaml      generated at startup, deleted on exit
      state.json        goal progress, unlock-until, daily stats, nudge log (metadata only)
      logs\app.log      rotating log, never contains screenshot pixels or keys
```

- Single executable with two entry modes: no args = UI + worker; `--tray` = start
  hidden in tray (used by autostart); `--diagnose` = print environment check and exit.
- The worker uses a **single-flight loop**: never start a new check while the
  previous AI call is still pending. If a call takes longer than the max interval,
  skip the next tick. Provider calls have a timeout (default 20 s).

---

## 5. AI layer with tinyllm

Two tinyllm functions with typed output (Pydantic):

```
classify_state(image_or_text, task_description, allowed_apps, blocked_apps)
  -> { on_task: bool, confidence: 0.0-1.0, category: "study"|"neutral"|"distraction"|"unknown",
       evidence: str (one short sentence, no OCR dump), source: "vision"|"title"|"ocr" }

generate_nudge(on_task=false, activity, task_description, tone, custom_messages[])
  -> { message: str }
```

Design points:

1. **Provider-agnostic.** `ai/tinyllm_adapter.py` is the only file that imports
   tinyllm. It sets `TINYLLM_CONFIG_PATH`, builds the model string
   (`<provider>/<model>`, base URL for local servers, key from DPAPI), and calls
   the two functions. The rest of the app only sees the two typed results.
2. **Capability modes** (user setting, with an "Auto" default):
   - `vision` — screenshot + window title + task description (multimodal models).
   - `title` — window title + app name + task description only (any text model).
   - `ocr` — screenshot -> Windows OCR text -> text model (for text-only providers
     when titles are not enough; OCR text is trimmed to a small character budget).
   - Auto: vision if the model is known multimodal, else ocr, else title.
     A failed vision call (provider rejects image content) drops to the next mode
     and remembers the choice for that model.
3. **Tinyllm inside a fallback chain.** When the AI fails (no network, bad key,
   timeout, bad JSON), the policy engine uses the deterministic rule fallback
   (window-title keyword lists, allowed/blocked app lists) and logs it. Blocking
   never depends on the AI being reachable.
4. **Test Connection** button runs a one-shot `classify_state` with a small
   placeholder input and shows: provider, model, mode, latency, and the parsed
   result (or the exact error).
5. **Prompts live in `ai/prompts.py`** and are easy to edit. Output validation is
   done by tinyllm/Pydantic. The nudge function uses custom nudge messages from
   the rules if the user provided them; the AI only personalizes.

Spike (first thing in M1): run tinyllm `Function` on Python 3.12 against Ollama
(`ollama/llama3.2` text, `ollama/llava` or `qwen2.5vl` vision) and confirm
image blocks pass through. If not, the adapter adds a thin subclass that sends
LiteLLM-format messages with `image_url` content.

---

## 6. Monitoring, state, and rules

### Scheduler
- Interval is drawn uniformly at random from `[min, max]` seconds for each check
  (default 5–20 s, user-editable, bounds enforced: min ≥ 2 s, max ≤ 300 s, max ≥ min).
- After a distraction is found, the next check is immediate (one follow-up check
  to confirm the app actually closed), then the random schedule resumes.

### State machine

```
            goal not met, on-task check
 MONITORING ───────────────────────────► STUDYING  (accrue verified time)
     ▲                                      │ distracted check
     │                                      ▼
     │  unlock timer expires          ENFORCE: close/minimize + nudge
     │  or user re-locks                 │
 UNLOCKED ◄───────────────────────────────┘
 (reward timer running, no checks)   goal met or proof accepted
```

| State | What the user sees | Monitoring |
|---|---|---|
| Monitoring | Idle / not started or paused | Paused, or AI unavailable and waiting |
| Studying | Progress bar toward goal | Active, on-task time accumulates |
| Distracted | Nudge + app action | Active (follow-up check) |
| Unlocked | Reward countdown | Paused |
| Paused | Paused countdown | Paused (user action only) |

### Verified study time
- Only time on-task counts. A check adds the elapsed seconds since the previous
  check to the goal counter when the result is on-task with confidence ≥ threshold
  (default 0.6) **and** the time gap is within the max interval × 2 factor.
- Time while paused, while the model is failing, or with the screen locked does
  not count.
- When the screen is locked or the display is off, skip the check and do not count.
- Goal met -> checks stop and the dashboard asks for the "I finished my task"
  confirmation. With the confirmation, the reward unlock starts for
  `reward_duration` minutes (default 20, range 5–120) with a toast "Goal
  reached. Break unlocked for N minutes."
- Reaching the goal needs one more thing: the "I finished my task" confirmation
  (see next point). Verified time alone stops the checks; the reward starts when
  the goal is met and the user confirms, or submits proof.
- **Proof-based unblocking** (self-management): the "I finished my task" button
  lets the user add a short note and optionally attach a file (saved to
  `%APPDATA%\FocusGate\proofs\`, never uploaded). This unlocks the reward timer
  early. It is logged as "proof" in the history. There is no external parent to
  verify it; the log is the accountability record.
- The goal resets when the unlock ends, unless the user re-locks earlier.
- Daily stats and the last 50 nudges are stored as metadata only.

### Rules
- **Blocked apps**: process names (e.g. `steam.exe`, `Discord.exe`) and/or
  window-title keywords. Matched apps count as distracted even before the AI
  call (fast path). The AI is still asked to confirm for the nudge text.
- **Allowed apps**: process names that are always on-task (`code.exe`,
  `onenote.exe`, a PDF reader). Fast path: no AI call needed; still counts.
- **Anything else** goes to the AI classifier.
- **Enforcement action** per rule set: `close` (default, graceful `WM_CLOSE`,
  then a re-check; force-kill only with an explicit "strict mode" toggle that is
  off by default) or `minimize` (`SW_MINIMIZE`, as a user setting).
- **Never touch**: `explorer.exe`, system processes, the FocusGate process, and
  protected Windows UI. Self-protection: if the active window is FocusGate itself
  (settings/dashboard), it is treated as neutral.
- **Nudge cooldown**: at most one nudge per distracting app per N seconds
  (default 20 s), so the user is not spammed.
- **Custom nudge messages**: a list in settings; picked at random or cycled.
  Empty list = AI-generated nudge with a built-in fallback text.
- **Pause with friction**: tray menu pause for 15/30/60 min requires the user
  to type a short reason sentence (at least 10 characters, logged in history).
  There is no unlimited pause: the longest single pause is 60 min, and paused
  time never counts as study time.

### Enforcer details (Windows)
- Get the foreground window: `GetForegroundWindow`, `GetWindowTextW`,
  `GetWindowThreadProcessId`, then `psutil.Process(pid).name()`.
- Minimize: `ShowWindow(hwnd, SW_MINIMIZE)`.
- Close: `PostMessage(hwnd, WM_CLOSE, 0, 0)`. Re-check after 2 s; if still there
  and strict mode is on, `psutil.Process(pid).terminate()` (never for explorer).
- Blocked-app watcher: a second, cheap 1–2 s timer during Studying. If a blocked
  exe is the foreground window, close/minimize immediately (no screenshot, no AI).
  This covers the gap between random checks.

---

## 7. UI (PySide6, light modern theme, 4 pages + tray)

**Sidebar**: app name, nav items, status pill at the bottom (Monitoring / Studying /
Unlocked / Paused) and the master Start/Pause button.

1. **Dashboard**
   - Big status card: state, "next check in ~12 s" (or "not counting"), current
     active app.
   - Study progress bar: `Xm / goal`, percent, today's total.
   - Reward timer card (visible when unlocked): countdown + "Lock now" button.
   - "I finished my task" button (opens proof dialog: note + optional file).
   - Recent AI nudge log: time, app, category, short reason, action taken
     (max 50 rows, from local metadata).
2. **AI Provider**
   - Provider preset dropdown: Ollama, llama.cpp server, LM Studio, OpenAI,
     Anthropic, Gemini, OpenRouter, Groq, Custom (OpenAI-compatible).
   - Fields: Base URL, API key (masked password field with show toggle),
     Model name, Input mode (Auto / Vision / OCR / Title), timeouts.
   - **Test Connection** button -> result panel (latency, mode, sample result).
   - Note: "Keys are encrypted with Windows DPAPI for this user account and
     never leave this PC except in calls to the provider you chose."
3. **Rules & Intervals**
   - Min/max check interval (default 5–20 s), slider+spinbox, with validation.
   - Allowed app list, Blocked app list (add by picking a running app or typing
     `name.exe` / title keyword; chips UI).
   - Action on distraction: **Close (default)** / Minimize; Strict mode toggle (off).
   - Study goal duration (default 45 min), reward duration (default 20 min).
   - Task description box ("What are you working on?") — goes into the AI prompt.
   - Custom nudge messages (list editor) + Nudge cooldown.
4. **Privacy & System**
   - Toggle: "Never save raw screenshots" -> **ON and locked in v1**; the app
     only keeps the image in memory for the duration of the AI call.
   - Toggle: "Keep screenshots locally for my own review" -> hidden/off in v1
     (not implemented, stated clearly).
   - Start with Windows (per-user `HKCU\...\Run`, `--tray`).
   - Data folder path with "Open folder" and "Clear history" buttons.
   - Export/import settings (without keys).

**Tray**: icon color = state; tooltip "FocusGate — Studying, 12/45 min"; menu:
Open Dashboard, Pause 15/30/60 min, Resume, Status, Quit. Closing the window
hides to tray (with a one-time note); Quit really quits.

**Nudge**: Windows toast "Back to work — YouTube is not on your study list.
Finish 20 more minutes to unlock." plus optional top-most centered overlay
banner that fades after ~8 s (toggle in rules). Clicking the toast opens the app.

---

## 8. Privacy and security

- All data is local: `%APPDATA%\FocusGate\`. No telemetry, no analytics, no account.
- Screenshots exist only as an in-memory downscaled JPEG; they are sent only to
  the provider the user configured. If the provider is local (Ollama/llama.cpp),
  nothing leaves the PC.
- Logs never include image data, OCR text, or keys. The nudge log stores time,
  app name, category, and the model's one-line reason.
- API keys: DPAPI-encrypted (`secrets.dat`), decrypted only while building the
  tinyllm config. `tinyllm.yaml` is written to a per-user temp folder with
  restricted access and deleted on exit. Langfuse and Postgres sections stay empty.
- The installer is unsigned unless the user has a code-signing certificate;
  SmartScreen may warn on first run (documented in README).
- License: MIT. Third-party licenses are listed on a "About / Licenses" panel.

---

## 9. Packaging: single Windows installer

Environment note: the dev machine has Python 3.14 and no Inno Setup yet.
Plan:

1. Create a build venv on **Python 3.12 (64-bit)** (install via `py -3.12` or
   `uv`), install pinned requirements. Use a newer Python only if tinyllm and
   PySide6 pass the smoke tests on it.
2. PyInstaller **onedir** bundle `dist/FocusGate/` with `FocusGate.exe`:
   - hidden imports for tinyllm (`collect_submodules('tinyllm')`), litellm
     (its provider index needs `collect_data_files('litellm')`), PySide6 plugins,
     `winrt`/`winsdk`; excludes: tkinter, matplotlib, tests, unused DB drivers if safe.
   - App icon (.ico) and version resource.
3. Inno Setup 6 script `installer/focusgate.iss`:
   - Installs to `{autopf}\FocusGate` (or per-user `{localappdata}` if no admin;
     prefer `PrivilegesRequired=lowest` so a student can install without admin).
   - Start Menu shortcut + optional Desktop shortcut + optional "Start with
     Windows" task.
   - Registers AppUserModelID `FocusGate.App` so toasts show the app name and icon.
   - Uninstaller removes the program and shortcuts; asks whether to keep
     `%APPDATA%\FocusGate` user data.
   - Output: single `FocusGate-Setup-<version>.exe`.
4. CI-friendly `build.ps1` script: create venv, run tests, PyInstaller, ISCC.
5. Manual acceptance on clean Windows 10 and 11 (no Python installed): install,
   first-run wizard, tray, blocking, uninstall.

Installer size estimate: 180–300 MB (PySide6 + litellm + tinyllm heavy deps).

---

## 10. Repo layout

```
focusgate/
├── pyproject.toml              pinned deps, tool config
├── requirements.txt / requirements-dev.txt
├── README.md  LICENSE (MIT)  CONTRIBUTING.md
├── docs/PLAN.md                this file
├── src/focusgate/
│   ├── __main__.py             entry: UI / --tray / --diagnose
│   ├── app.py                  Qt app, tray, wiring
│   ├── core/
│   │   ├── config.py           load/save config.json, validation (pydantic)
│   │   ├── secrets.py          DPAPI encrypt/decrypt
│   │   ├── models.py           typed settings and results
│   │   ├── scheduler.py        random interval, screen-lock detection
│   │   ├── state.py            state machine, study credit, reward/proof unlock
│   │   ├── rules.py            allowed/blocked matching, fallback keywords
│   │   ├── history.py          nudge log + daily stats (JSONL)
│   │   └── monitor.py          worker loop, single-flight
│   ├── win/
│   │   ├── capture.py          mss screenshot + active window info
│   │   ├── enforcer.py         minimize/close/kill + safety list
│   │   ├── ocr.py              Windows OCR fallback
│   │   ├── toast.py            windows-toasts + overlay fallback
│   │   └── startup.py          HKCU Run key
│   ├── ai/
│   │   ├── tinyllm_adapter.py  ONLY file importing tinyllm
│   │   ├── functions.py        classify_state, generate_nudge (tinyllm funcs)
│   │   ├── prompts.py
│   │   └── modes.py            vision / ocr / title selection + downgrade
│   └── ui/
│       ├── main_window.py  sidebar.py
│       ├── pages/ dashboard.py provider.py rules.py privacy.py
│       ├── widgets/  nudge_overlay.py  proof_dialog.py  chips.py
│       └── theme.qss
├── tests/                      unit tests (no network, fake provider)
├── packaging/
│   ├── focusgate.spec          PyInstaller
│   ├── focusgate.iss           Inno Setup
│   └── assets/ icon.ico logo.svg
└── scripts/build.ps1  scripts/run_dev.ps1
```

---

## 11. Milestones

| # | Deliverable | Done when |
|---|---|---|
| M0 | Decisions + skeleton | Answers to §13, repo initialized, deps pinned, empty app runs |
| M1 | Core + tinyllm spike | Python 3.12 venv; tinyllm `classify_state` works against a local Ollama model; vision image block confirmed or adapter subclass in place; fake-server tests; unit tests for config, state machine, rules pass |
| M2 | Monitor + Windows layer | Random capture, active window, minimize/close, OCR fallback, toast + overlay; runs headless with `--tray` and logs the decisions |
| M3 | Study/reward lifecycle | Verified time accrues only on-task; goal -> unlock; proof dialog; pause; state survives restart |
| M4 | Full UI | 4 pages + tray + Test Connection + nudge log + validation; manual walkthrough on Windows 11 |
| M5 | Installer | `FocusGate-Setup-x.y.z.exe` installs on a clean Windows 10/11 VM, starts with Windows, toasts carry the app name, uninstall is clean |
| M6 | Open-source release | README with screenshots/setup guide, MIT license, third-party notices, known limitations |

Detailed estimates are given after the questions in §13 are answered.

---

## 12. Testing and checks

- Unit tests (pytest, no network): scheduler distribution and bounds, state
  machine transitions, study credit rules, unlock/proof logic, rule matching,
  DPAPI round-trip, config validation, AI-mode downgrade, tinyllm adapter with a
  fake LiteLLM response.
- One real-provider smoke test per mode against Ollama (text + vision) and one
  cloud provider, run manually, keys never committed.
- Manual acceptance checklist for M4/M5 (below) run on real Windows hardware, as
  I can only build and run the app here, not judge the look of every screen.
- Not in scope: broad E2E UI automation.

Acceptance checklist:
1. Install from `setup.exe` on a machine without Python; app opens on first run.
2. Dashboard shows Monitoring, then Studying once checks pass.
3. Open a blocked app -> it minimizes/closes within one interval and a toast appears.
4. Let verified study time reach the goal -> reward unlock with countdown.
5. "I finished my task" -> proof dialog -> reward unlock is logged.
6. Switch provider from Ollama to a cloud API in the UI, Test Connection passes,
   classification uses the new model.
7. Text-only model selected -> OCR/title fallback still classifies.
8. No screenshot file appears in `%APPDATA%`; keys are not readable in config/logs.
9. Tray pause/resume works; Start with Windows works; uninstall is clean.

---

## 13. Decisions (answered by the user)

1. **Name and license**: "FocusGate" + MIT. Confirmed.
2. **Install**: per-user, no admin needed. Confirmed.
3. **"Proof of work"**: self-declared note + optional local file. Confirmed.
4. **Enforcement**: **Close** is the default action. Minimize is available as a
   setting. Strict mode (force-kill after close fails) stays off by default.
5. **Pause**: add friction. A pause for 15/30/60 min needs a typed reason of at
   least 10 characters. No unlimited pause. Paused time does not count.
6. **Build tools**: Python 3.12 venv and Inno Setup 6 are approved.
7. **First test provider**: the user has a provider. Ollama is not installed on
   this machine yet, so M1 uses a small local Ollama model, plus a built-in
   fake OpenAI-compatible server for automated tests.
8. **Repo**: local git repo, then a **private** GitHub repo under Falco20100.

Remaining default choices: report unsigned installer (SmartScreen may warn),
light theme only, English only.

---

## 14. Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| tinyllm is dormant and pins old deps | Install or runtime break on new Python | Python 3.12 build venv, pinned versions, smoke test in M1, one adapter file to patch |
| Vision not supported via tinyllm's LiteLLM wrapper | No screenshots for multimodal models | M1 spike; thin subclass passing `image_url` content; OCR/title modes always available |
| Installer size 180–300 MB | Slow download | One-file setup.exe, documented size; can trim unused deps only if tests pass |
| Unsigned installer | SmartScreen warning | Documented; user can sign with their own certificate |
| Windows toast needs AppUserModelID | No toast, or "Python" shown as source | Installer registers ID; overlay fallback if toasts fail |
| Capturing protected/DRM content gives a black frame | Wrong classification | Detect near-black frame + no title change -> treat as "unknown", do not block |
| AI false positive closes real work | Bad UX | Confidence threshold, allowed list, Close default (setting), nudge log to review, "that was on-task" feedback button that adds the app to Allowed |
| User can kill the app / Task Manager | Limits of self-management | Stated in README; not a security boundary |

---

## 15. Outcome (built and verified)

- tinyllm PyPI 0.1.1 does not run (missing `smartpy`, old `langchain` imports). The app
  pins tinyllm GitHub `main` at commit `82d1973`, adds `src/smartpy` as a tiny
  compatibility shim, and pins `langfuse==2.60.10` (2.x API, tracing disabled).
- tinyllm vision input works through `LiteLLM` + `Message`/`Image`; verified against
  Ollama `qwen2.5vl:3b` (real screenshot -> correct distraction verdict) and text via
  `llama3.2:1b` (title mode and real Windows OCR).
- Unit tests: 36 pass (no network). Live desktop check (`scripts/live_check.py`): real
  capture, real OCR, toast shown, minimize/close on a real window, protected process
  skipped, engine loop classifies and stubs enforcement.
- Bundle: PyInstaller onedir, 368 MB (LiteLLM proxy, Sphinx docs, Qt WebEngine/QML and
  optional cloud SDKs are trimmed). Installer: `FocusGate-Setup-1.0.0.exe`, 110 MB.
- Installer check: silent per-user install, Start Menu shortcuts, installed exe
  `--diagnose` and `--selftest` pass, silent uninstall removes program and shortcuts.
- The "that was on-task" feedback button from the risk table is not in v1; the
  Allowed list and the nudge log cover the same need for now.

---

## 16. v1.1.0: context and habits

- New SQLite database `%APPDATA%\FocusGate\focusgate.db` (`core/db.py`, `ContextDB`):
  - `profile` table: study context form keys `focus`, `subjects`, `resources`,
    `distractions`, `notes`, `nudge_tone`.
  - `checks` table: one row per verdict (ts, app, category, on_task, confidence,
    source). Keeps the last 5000 rows. App name and verdict only, no titles or OCR text.
  - `corrections` table: feedback lines (ts, app, verdict `on_task`/`distraction`, note).
- Learned rules: simple majority of feedback per app (one feedback line is enough;
  a tie cancels the rule). `classify_by_rules(..., learned=...)` applies them after the
  explicit blocked/allowed lists and before the AI, with `source="learned"`. System
  windows are still never touched.
- Context text (`ContextDB.context_text`, max 1500 chars) is added to the classify
  system prompt; tone and a shorter context go to the nudge prompt. Implemented in
  `ai/functions.py` and forwarded by `AIEngine.classify` / `AIEngine.nudge`.
- `MonitorEngine(knowledge=...)` reads learned rules and context for each check, passes
  context to the AI, passes tone/context to nudge generation (also in the AI-failure
  fallback), and records every verdict in `checks`.
- New UI page **Context & Habits** (`ui/pages/context.py`): study context form with
  Save, feedback form with app/verdict/note and list with delete, habits table
  (App, Checks, On-task, Distracted, Last seen) with "Forget selected app" and
  "Forget all habits and feedback". Privacy page lists `focusgate.db`.
- Tested: unit tests for the DB, learned rules, prompts, and engine integration; live
  check with Ollama `llama3.2:1b`: context reached the prompt, verdict and nudge came
  back; UI screenshot of the new page checked.
- Version 1.1.0. Existing 1.0.0 users keep their config; the database is created on
  first start.

---

## 17. v1.2.0: follow-up features and browser extension

All ten follow-up ideas from the review are built:

1. Nudge feedback buttons: overlay banner and Windows toast (InteractableWindowsToaster
   with ToastButton actions) offer 'That was on-task' / 'OK' / 'Close now'. Feedback is
   saved through the existing corrections table and teaches a learned rule.
2. Close warning: RulesConfig.close_warning_s (default 10, 0 = off). A distraction starts
   a timer (threading.Timer) and an actionable banner with a countdown. Buttons: Close
   now (confirm_close_now) or That was on-task (cancel_pending_on_task, adds feedback).
3. Browser extension: browser-extension/ (MV3 Chrome/Edge) posts active tab url/title to
   BrowserBridge (127.0.0.1:8765, GET /ping, POST /tab, CORS, memory only, newest report
   only). MonitorEngine reads tab_report_fn for browser exes and passes site to rules and
   the AI prompt; dashboard shows the current site.
4. Review page: ContextDB.review(days) computes daily focus time (checks.secs, new column
   with migration), on-task share, best hour, top distractions; ui/pages/review.py paints
   bars in Qt.
5. Budgets and study hours: RulesConfig.budgets ('app=minutes per day', parse_budgets)
   and schedule_enabled/start/end with within_schedule(). Budget overrun flips an on-task
   verdict to a distraction (source 'budget'); outside study hours no checks run.
6. Quick task switch and presets: presets table in focusgate.db; dashboard 'Now studying'
   field and preset combo; tray 'Study preset' submenu; save/use/delete on Context page.
7. Commitment lock: core/lock.py PBKDF2 hash; Controller.pause/confirm_finished require
   the passphrase when on; turning the lock off requires it; bypass log in history.jsonl
   (passphrase use, lock_off, quit while locked, unclean exit via clean_shutdown marker).
   UI on Privacy page; prompts in dashboard, sidebar pause and tray pause.
8. Faster checks: per (exe, title) AI verdict cache with ai_cache_minutes (source
   'cache'), plus timeout already configurable; provider page shows reply time.
9. Provider setup: Qwen / Alibaba DashScope preset; first-run SetupWizard dialog with
   preset, URL, key, model, Test Connection and input-mode hint.
10. Full backup: export/import JSON now wraps app settings plus context (profile,
    feedback, checks with secs, presets); old settings-only files still import.

Screenshots stay in memory only; no temp files are written or deleted, which is safer
than write-then-delete.

Tests: tests/test_features.py covers lock, budgets, schedule, warning flow (close now,
feedback cancel, timer), cache, site awareness, bridge HTTP, review, presets, backup
round trip and old DB migration. Version 1.2.0.

---

## 18. v1.2.1: AI self-check in the JSON answer

The classify prompt already required JSON. It now asks for two more keys:

- `observed`: what is actually visible on screen, at most 15 words.
- `sure`: true or false. The prompt tells the model to set it to false when the
  screen is unclear, only an ambiguous window title is known, or the activity could
  be both study and distraction.

`parse_classification` reads both fields (both default safely when a model omits
 them) and normalises an unsure answer to on_task true, category unknown,
 confidence 0.0, evidence 'AI not sure: ...'. Such a verdict closes nothing and earns
 no study credit. `observed` and `sure` are stored in the last result.

Why not a full self-grade? Small local models are poorly calibrated at rating their
own correctness, and longer JSON raises parse failures and latency. A single boolean
safety gate uses the self-check where it helps: fewer wrong closes.

Checked: unit tests for parsing, defaults, unsure and sure flows; live Ollama
llama3.2:1b title mode returned observed+sure for two titles (Steam sale: sure false
-> unknown, no close; calculus lecture on YouTube: study, sure true).

---

## 19. v1.3.0: second wave of follow-up ideas

All 12 ranked ideas of the second brainstorm, plus a harder quit.

1. **Tab-level blocking**: the extension now reads the bridge answer. `POST /tab`
   returns `{"action": "block", "reason", "site", "until_s"}` for blocked sites and
   cooling-off blocks. `background.js` then shows `block.html` in that tab only, so
   study tabs stay open. Site rules: `blocked_sites`, `allowed_sites` (bare domain or
   a URL part with `/` or `?`). `rules.match_site`.
2. **Private windows guard**: `private_apps`, `private_sites`. The monitor resolves
   them before the AI, takes no screenshot, sends nothing, gives no credit
   (source `private`). List editors are on Privacy & System and Rules & Intervals.
3. **Trust score**: `ContextDB.trust_stats`, `app_override_stats`. Review page shows
   override rate and a per-app table. Trust guard: 2+ on-task overrides and 25%+
   override share make the AI need `sure` and confidence 0.90 for that app; otherwise
   the check becomes unknown (source `trust`).
4. **Second opinion**: `ProviderConfig.fallback_*`, stored key `fallback_api_key`
   (DPAPI). `AIEngine.classify` asks the fallback model once when the first says
   `sure: false`; its verdict is used only if it is sure. Provider page has the card.
5. **Friction ladder** (opt-in, `friction_enabled`): strike 1 = nudge only, 2 = close,
   `friction_strikes` = cooling-off `friction_cooldown_min` (closed at once on every
   open; for a browser site the tab block page is used and the browser is never
   closed). Strikes live in memory, window `friction_window_min`.
6. **Adaptive timing** (`adaptive_timing`): +60% delay after 5+ on-task checks (capped
   at 3x max); quick follow-up after a nudge; exam mode cuts delays by 40%.
7. **Weekly schedule and exam mode**: `schedule_days` (mon-fri, mon,tue), `schedule_blocks`
   (16:00-19:00, 20:30-22:00), `exam_mode_until` (YYYY-MM-DD; strict close + faster
   checks).
8. **Nudge language** (`nudge_language`): added to the nudge prompt; Italian fallback
   nudges exist. Interface labels stay English.
9. **Streaks, weekly goal, CSV**: `ContextDB.streaks`, `weekly_goal_minutes`, dashboard
   streak + weekly progress, Review "Export checks as CSV".
10. **Harder quit**: with the lock on, quit in a monitoring/studying state asks for
    the passphrase (`quit_protection`); wrong/cancel is logged as `quit_attempt`, a
    correct one as `quit`. `watchdog_enabled`: a detached `--watchdog <pid>` process
    restarts FocusGate in the tray if it stops with `clean_shutdown` false while the
    lock is on; a normal quit marks clean and the watchdog exits. Tray label shows it.
11. **One-click Start studying** on the dashboard: applies the chosen preset, terminates
    blocked apps, starts checks at once.
12. **Signed releases, CI, update check**: `.github/workflows/ci.yml` (tests + installer
    artifact), "Check for updates" on Privacy & System via GitHub releases API.
    Signing needs a certificate and is documented, not automated here.

Tests: `tests/test_v130.py`. UI smoke on real Windows Qt: all six pages build, private
lists save and reload, tab verdict blocks reddit.com, quit needs passphrase in a
locked monitoring state and a wrong passphrase is refused.

---

## 20. Extension 1.1.2: Firefox support and live test

Firefox (tested 162.0.2) refuses `background.service_worker` in MV3: the add-on
only loads with `background.scripts`. `scripts/build_extension.py` now writes
`dist/extensions/browser-extension-firefox/` and a `.xpi` with a Firefox manifest
(gecko id `focusgate-bridge@focusgate.local`, `background.scripts`). The Chromium
copy stays the same. Extension scripts use `globalThis.browser || globalThis.chrome`
so the same code runs in both browsers. The block page "Close this tab" button now
closes its tab through `tabs.getCurrent()` + `tabs.remove()`: Firefox ignores
`window.close()` for tabs that a script did not open.

Live test (real FocusGate 1.3.0 exe, real Firefox 162, extension loaded temporarily
via Selenium; local test site on 127.0.0.1/127.0.0.2/localhost and an instant mock
OpenAI-compatible endpoint on 127.0.0.1:8897):

- study tab on 127.0.0.2 stays open and is not blocked;
- blocked site (`blocked_sites: [localhost]`) -> tab becomes
  `moz-extension://.../block.html?reason=localhost+is+on+your+blocked+sites&site=localhost`;
- cooling-off: real monitor logs two strikes for `Cooling Test` on Firefox, writes a
  `friction` event (`site:127.0.0.1`, 5 min), bridge answers `block` with `until_s`,
  tab becomes the block page with "about 5 minutes left"; the study tab stays open;
- the block page "Close this tab" button closes only that tab (3 tabs -> 2);
- observed only: LiteLLM's LoggingWorker logs `Task was destroyed but it is pending!`
  (asyncio ERROR) when FocusGate closes its per-check event loop. Old noise, not
  from the extension.

---

## 21. v1.3.1: Firefox extension release

App version 1.3.1. No app logic change from 1.3.0; the release ships the extension
1.1.2 (Firefox package, browser/chrome API alias, block page Close this tab via the
tabs API) with a rebuilt installer. Release assets: installer, Firefox `.xpi`,
Chromium `.zip`. `scripts/build_extension.py` now also writes the Chromium zip.

---

## 22. v1.3.2: AI Provider page scroll fix

On a small window (or high Windows display scaling), the AI Provider page was taller
than the window and had no scroll area. Qt then squashed the cards: labels and input
fields overlapped and buttons were cut off. The page now sits in a scroll area like
Rules and Context. Checked with real-platform grabs at 1180x780 and 1020x700: all six
pages render correctly, and the Provider page scrolls to the second-opinion card.
Only the Provider page had the fault.

---

## 23. v1.3.3: wheel guard and reset app to defaults

- **Wheel guard** (`WheelGuard` in `ui/widgets.py`, installed on the QApplication in
  `FocusGateApplication`): a mouse wheel over a spin box, drop-down, slider or dial
  never changes its value. The event scrolls the nearest `QScrollArea` instead.
  This stops accidental setting changes while scrolling a page. Dialogs outside a
  scroll area also ignore the wheel on these fields. Arrow keys, typing and clicks
  still change values.
- **Reset app to defaults** (Privacy & System -> Reset to defaults): deletes config
  (back to `AppConfig()` defaults), both API keys, context form, feedback, checks,
  study presets, history, study progress/timers, in-memory cooling-off blocks and
  caches, and removes the Start with Windows entry. If the commitment lock is on, the
  passphrase is required. The setup wizard is not shown again (`onboarding_done` is
  kept true).
- Tests: `tests/test_reset.py` covers DB reset, state reset, controller reset,
  passphrase gate and the wheel guard. All 89 tests pass. Real-page check: wheel on
  Provider combo and Rules min-interval spin box scrolled the page (0 -> 20 px) and
  kept the values (index 0, timeout 30, interval 5 s); reset restored llama3.2 and
  empty block lists.

---

## 28. v1.3.7: only one FocusGate per session

Starting FocusGate again while it runs no longer adds a second tray icon or a
second monitor. The new process exits. If the first copy is in the tray, the
second launch brings its window to the front.

- `win/single_instance.py`: `SingleInstance(name)` creates a per-session Windows
  named mutex (`CreateMutexW`, `ERROR_ALREADY_EXISTS` = 183). `acquired` is True
  only for the first copy. Names: `FocusGate-SingleInstance-Mutex` and the local
  socket `FocusGate-SingleInstance-Show`.
- `app.py` `run()`: a second copy (mutex busy) creates the Qt app only to send
  `show` on the local socket, then returns 0. The first copy never starts the engine,
  bridge or tray twice. The watchdog (`--watchdog`) and `--tray` also go through
  `run()`, so the watchdog cannot add a second copy either. `--version`,
  `--diagnose` and `--selftest` do not touch the mutex.
- `FocusGateApplication`: `QLocalServer` on the socket name; on a connection the
  window calls `show_and_raise()` (window created before the server listens).
- Tests: `test_single_instance_mutex` (first acquired, second refused, released
  name acquired again). All 99 tests pass. Live check with two frozen
  `dist/FocusGate/FocusGate.exe` processes and a temp data folder: the second
  exited in a few seconds while the first kept running; window log line check.

---

## 27. v1.3.6: in-app update

The update banner and the Privacy & System result now have an **Update now** button.
It downloads the `FocusGate-Setup-*.exe` asset of the newest GitHub release into a
temp folder, checks it (MZ header, minimum size, SHA-256 when GitHub reports an
asset digest), then starts a hidden PowerShell helper. The helper waits for
FocusGate to exit, runs the installer with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
(same AppId, installs over the old version, keeps `%APPDATA%\FocusGate`), deletes the
temp installer and starts `FocusGate.exe` again. FocusGate shuts down cleanly
(`mark_clean`), so the watchdog does not restart it during the install.

- Commitment lock: if an update would quit a locked session, **Update now** asks for
  the passphrase (`approve_update`, bypass log actions `update` / `update_attempt`).
- Works only in the installed app (`sys.frozen`); from source the button shows a hint.
- `core/updates.py`: `fetch_latest_release` returns `ReleaseInfo(newer, message,
  page_url, installer_url, installer_name, installer_size, installer_sha256)`;
  new `download_installer(url, dest_dir, name, sha256, progress, ...)` streams in
  1 MB chunks and removes a bad file.
- `win/updater.py`: `build_helper_script` and `launch_installer_and_restart`
  (detached PowerShell with `-EncodedCommand`; paths are single-quote escaped).
- `app.py`: signals `update_available(message, page_url, installer_url)`,
  `update_progress(text)`, `update_failed(text)`, `update_downloaded(path)`;
  `start_update(passphrase)` runs the download in a thread; `_on_update_downloaded`
  launches the helper and quits.
- `ui/main_window.py`: banner has **Update now**, **Open release page**, **Dismiss**;
  progress and error text update in place. `ui/pages/privacy.py`: **Update now**
  appears next to **Check for updates** when the newest release has an installer.
- Tests: `test_fetch_latest_release`, `test_download_installer`,
  `test_startup_update_check_signals`, `test_start_update_downloads_and_refuses`,
  `test_update_notice_banner`, `test_updater_helper_script_quotes_paths`.

---

## 26. v1.3.5: a silent update check at start with a small notice

FocusGate now checks GitHub for a newer release once at start. If a newer
version exists, it shows a small banner at the top of the window: message
"FocusGate X.Y.Z is available. You have A.B.C.", a button **Open release page**
(opens the release in the default browser) and **Dismiss**. It does not download
or install anything. If the window starts hidden in the tray, the same message
comes as a tray notice. Offline or API errors stay silent at start; the manual
check on Privacy & System still shows errors and the newest-version message.

- `core/updates.py`: new `fetch_latest_release(current_version)` returns
  `(update_available, message, release_url)`; `compare_versions` message now shows
  the tag without a leading `v` ("FocusGate 1.3.5 is available...").
- `app.py`: `Controller.check_updates_async(startup=False)`; the work moved to
  `_run_update_check(startup)`; new signal `update_available(message, url)` emitted
  only on a newer version in startup mode. `FocusGateApplication` starts the silent
  check 2.5 s after launch (skipped while onboarding is not done).
- `ui/main_window.py`: `update_banner` frame above the pages,
  `show_update_notice(message, url)`, `_open_update_url` via QDesktopServices.
- `ui/theme.py`: styles for `QFrame#updateBanner` and `QLabel#updateText`.
- Tests: `test_fetch_latest_release`, `test_startup_update_check_signals`,
  `test_update_notice_banner` (offscreen Qt). All tests pass.

---

## 25. v1.3.4: a browser distraction closes only the tab

On a distraction inside a browser, FocusGate now closes the active tab only. It
never sends `WM_CLOSE` or kills the browser process. The browser window and the
other tabs stay open.

- `win/enforcer.py`: new `target_action(exe, action)` maps `close` to `close_tab`
  for every exe in `BROWSER_EXES` (Chrome, Edge, Firefox, Brave, Opera, Vivaldi,
  Arc, Waterfox). `enforce(..., "close_tab")` brings the browser window to the
  foreground (`_focus_window`, with `AttachThreadInput` so it works while the
  FocusGate banner has focus), verifies it is in the foreground, then sends
  Ctrl+W (`_send_ctrl_w`). It returns `tab_closed`. The safety mapping is also
  inside `enforce`, so a direct `close` call on a browser keeps the window.
- `core/monitor.py` `_complete_close`: a browser with rule action `close` passes
  `close_tab` to the enforcer. `minimize` still minimizes the window. The close
  warning says **Close this tab?** and "This tab closes in N seconds." for
  browsers. The nudge history shows action `tab_closed`; the dashboard label is
  "Tab closed".
- Limits: if the distracting tab is the last tab of the window, the browser
  itself closes the window (normal Ctrl+W behaviour). A tab block from the
  browser extension (blocked sites, cooling-off) is unchanged: the extension
  shows the local block page in that tab.
- Tests: `test_browser_distraction_closes_only_the_tab`,
  `test_browser_close_warning_says_tab`, `test_browser_minimize_action_keeps_browser`;
  browser expectations updated to `close_tab`/`tab_closed`. All 92 tests pass.
  Live check: Edge with two tabs (FG-FIRST, FG-SECOND), another window in front;
  `enforce(hwnd, pid, "msedge.exe", "close")` returned `tab_closed`, the window
  stayed open and its title changed from "FG-FIRST and 1 more page" to
  "FG-SECOND", so only the active tab was closed.

---

## 24. Firefox download: ship a .zip

Firefox blocks a direct click on an unsigned `.xpi` with "Firefox has prevented
this site from installing an unverified add-on". `scripts/build_extension.py` now
also writes `FocusGate-Bridge-<version>-firefox.zip` (same content as the `.xpi`)
and the release attaches it. Install steps: unzip -> `about:debugging` -> Load
Temporary Add-on -> `manifest.json`. A right-click "Save Link As..." on the `.xpi`
also works.
