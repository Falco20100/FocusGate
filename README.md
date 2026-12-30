# FocusGate

An open-source, AI-powered dynamic app blocker for Windows 10/11, built for self-management.

FocusGate watches your screen at random intervals (5–20 seconds by default), asks an AI
model whether you are on-task or distracted, closes the distracting window (in a browser,
only the active tab) and nudges you back to work. Verified on-task time fills your study goal. When the goal is done
(or you submit proof of finished work), distracting apps are unblocked for a break.

All AI calls go through [tinyllm](https://github.com/zozoheir/tinyllm), so any provider
LiteLLM supports (local Ollama, llama.cpp, LM Studio, OpenAI, Anthropic, Gemini,
OpenRouter, Groq, custom OpenAI-compatible servers) can be used from the settings page.

- **Dashboard**: live status (Monitoring / Studying / Unlocked / Paused), study progress,
  break timer, recent nudge log.
- **AI Provider**: provider preset, base URL, API key (encrypted with Windows DPAPI),
  model name, input mode (Auto / Vision / OCR / window title), Test Connection.
- **Rules & Intervals**: random interval min/max, allowed apps, blocked apps and title
  words, action (Close by default, Minimize optional), Strict mode, study goal, break
  length, custom nudges, task description, warning before closing, AI verdict cache,
  daily budgets (app=minutes per day), study hours (only check between HH:MM and HH:MM).
- **Context & Habits**: a study context form (current focus, subjects, on-task apps and
  sites, temptations, notes, nudge tone), a feedback form that teaches per-app rules
  ("Discord is on-task for me"), a table of habits learned from recent checks, and
  study presets (task + allowed apps + goal) that switch from the dashboard or tray.
- **Review**: focus time today and this week, a 7-day bar chart, on-task share, top
  distractions, best focus hours, an AI trust score (on-task overrides vs distraction
  verdicts, per app) and CSV export of all checks.
- **Sites and privacy**: blocked and allowed sites (domains or URL parts), private apps
  and private sites that are never screenshotted and never sent to the AI, a friction
  ladder (1st distraction: nudge only, 2nd: close, 3rd+: cooling-off block), a trust
  guard (apps you often marked on-task need AI confidence 0.90 to close), adaptive check
  timing, weekly study days and blocks, exam mode, nudge language, weekly goal.
- **Second opinion**: optional fallback provider/model asked once when the first model
  answers `sure: false`; its verdict is used only if the second model is sure.
- **Dashboard extras**: one-click Start studying (applies the preset, closes known
  distraction apps, checks at once), goal streak and weekly goal progress.
- **Privacy & System**: local-first data in `%APPDATA%\FocusGate`, screenshots never
  saved to disk, browser extension bridge, commitment lock with a bypass log, start
  with Windows, export/import all data (settings, context, feedback, presets, habits),
- **Tray**: status, pause with a typed reason (15/30/60 min), resume, lock now, quit.
  With the commitment lock on, quit during a session asks for the passphrase, a wrong
  or cancelled quit is logged, and a small watchdog restarts FocusGate in the tray if
  it is stopped (Task Manager, crash). A quit with the passphrase stops it cleanly.
  FocusGate checks GitHub once at start and shows a small notice at the top of the
  window when a newer version exists. The notice has **Update now**: FocusGate
  downloads the installer from GitHub, checks it, closes, installs it silently and
  starts again. With the commitment lock on, **Update now** asks for the passphrase.
  In-app update works only in the installed app. A manual **Check for updates**
  button is on **Privacy & System**. Only one FocusGate runs per Windows user
  session: a second launch shows the running window and exits. This also stops
  a second tray icon.

## Install (end user)

Run `FocusGate-Setup-1.3.7.exe` (about 110 MB). It installs for the current user
(no admin rights), adds Start Menu shortcuts and an uninstaller. Python is not
required. The installed app takes about 370 MB on disk (PySide6, LiteLLM, tinyllm
and the Windows OCR runtime).

First run: open **AI Provider**, choose your provider and model, press
**Test Connection**, then **Save settings**. Then check **Rules & Intervals** and press
Start on the dashboard.

For a local setup with [Ollama](https://ollama.com):

```
ollama pull qwen2.5vl:3b     # vision model, reads the screenshot
ollama pull llama3.2:1b      # text-only model, uses OCR or window titles
```

Provider preset **Ollama (local)** with base URL `http://127.0.0.1:11434` needs no key.
For cloud providers paste the API key in the settings page; it is stored encrypted
for your Windows account.

## How it works

1. The monitor thread waits a random delay between the minimum and maximum interval.
2. It reads the active window and takes one downscaled screenshot into memory.
3. Fast rules run first: allowed apps are on-task, blocked apps/title words are
   distractions, and apps you gave feedback about use the learned verdict. A blocked
   title word also matches the active tab address when the browser extension sends it.
   A daily budget turns an on-task app into a distraction when its minutes are used up.
   Outside your study hours FocusGate takes no checks. Everything else goes to the AI
   (reusing the last AI answer for the same app and title for a few minutes).
4. Input mode **Auto** uses vision for multimodal model names, OCR (Windows built-in
   OCR) for text-only models, and falls back to the window title. A model that rejects
   images is downgraded automatically.
5. Your context goes into the AI prompt with every check: the notes from the
   **Context & Habits** form, your feedback rules, and a short summary of observed
   habits (for example "steam.exe was on-task in 0 of 2 checks"). Each check is also
   added to the local habit counts. The nudge prompt uses your chosen tone.
6. On a distraction a banner can wait a few seconds first (warning before closing,
   10 s by default): **Close now**, or **That was on-task** to cancel and teach the app.
   Then the window is closed (`WM_CLOSE`, optional Strict mode) or minimized. In a
   browser, FocusGate closes only the active tab (Ctrl+W): the browser window and
   your other tabs stay open. The warning then says **Close this tab?**. And a
   Windows toast (with a **That was on-task** button) plus an optional on-screen banner
   with the same button show the nudge. System windows (`explorer.exe`, FocusGate
   itself, and others) are never touched. With the friction ladder on, the first
   distraction is only a nudge and a third one starts a cooling-off block (the app is
   closed again at once; a blocked site is shown as a block page in its tab). On a
   browser the close step also sends Ctrl+W to the active tab, never `WM_CLOSE`.
   With the trust guard on, an app you marked on-task 2+ times needs AI confidence 0.90
   before FocusGate closes it. Blocked and allowed sites are checked before the AI;
   private apps and sites are never screenshotted or sent to the AI.
7. On-task, confident checks add the elapsed time to the goal. When the goal is met,
   checks stop until you press **I finished my task** (a note plus an optional local
   proof file). That starts the break timer. The same button unlocks a break early
   with proof.
8. If the provider fails, the title keyword fallback keeps blocking working and the
   dashboard shows the error.
9. The AI answers in JSON and checks itself: `observed` (what it sees) and `sure`
   (true or false). When `sure` is false, FocusGate closes nothing and gives no study
   credit; the verdict is saved as unknown.

## Build from source

Requirements: Windows 10/11 x64, Python 3.12 (64-bit), Inno Setup 6, git.

```
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install -e . --no-deps
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
```

`build.ps1` runs the tests, builds the PyInstaller bundle (`dist\FocusGate\`) and
compiles the installer to `dist\installer\FocusGate-Setup-1.3.7.exe`.

Run from source:

```
.venv\Scripts\python.exe -m focusgate            # window + tray
.venv\Scripts\python.exe -m focusgate --tray     # start hidden in the tray
.venv\Scripts\python.exe -m focusgate --diagnose # environment check
.venv\Scripts\python.exe -m focusgate --selftest # one real classification with the saved settings
```

`FocusGate.exe` accepts the same flags. In the windowed exe, `--diagnose` and
`--selftest` also write `logs\diagnose.txt` / `logs\selftest.json` in the data folder.

Tests: `.venv\Scripts\python.exe -m pytest` (no network, fake provider).

## Browser extension (optional)

The `browser-extension` folder holds **FocusGate Bridge**, a small Chrome/Edge
(Manifest V3) extension. It sends the address and title of the active tab to
FocusGate on `http://127.0.0.1:8765`, so blocked words can match the real site and
the AI prompt gets a line `Active browser page: ...`.

1. Start FocusGate. The bridge is on by default (check **Privacy & System**).
   The extension also receives a verdict for each reported tab: a blocked site or a
   cooling-off block shows a local FocusGate block page in that tab only, so your other
   study tabs stay open. The bridge answers on 127.0.0.1 and keeps nothing on disk.
2. Open `chrome://extensions` or `edge://extensions` and turn on **Developer mode**.
3. Press **Load unpacked** and select the `browser-extension` folder.
4. Pin the extension and open its popup to see the connection status.

Steps and notes are also in `browser-extension/README.md`.

Firefox does not run the Chrome service-worker background. Download the Firefox
package from the latest release as `FocusGate-Bridge-1.1.2-firefox.zip` (not the
`.xpi` link: Firefox blocks a direct click on an unsigned `.xpi`), unzip it, then
open `about:debugging#/runtime/this-firefox`, press **Load Temporary Add-on...** and
choose `manifest.json` in the unzipped folder. To build it yourself, run
`.venv\Scripts\python.exe scripts\build_extension.py`; it writes
`dist\extensions\browser-extension-firefox/` and the `.xpi` / `.zip`. Tested live in
Firefox 162: blocked sites and cooling-off blocks show the block page in that tab
only, and **Close this tab** closes only the blocked tab.

## Notes on tinyllm

The PyPI release `tinyllm 0.1.1` does not run: it imports a `smartpy` package that is
not on PyPI and old `langchain` adapters. FocusGate pins tinyllm's GitHub `main`
branch (commit `82d1973`) and adds:

- `src/smartpy/`: a tiny compatibility shim for the one helper tinyllm's tracing
  imports (the real project is `zozoheir/smartpy` and pulls heavy dependencies).
- `langfuse==2.60.10`: the 2.x API line tinyllm was written for. Tracing stays
  disabled (empty keys), so nothing is sent to Langfuse.
- `src/focusgate/ai/`: the only place that imports tinyllm. `runtime.py` maps provider
  settings to a LiteLLM model string and environment variables; `functions.py` holds
  the two tinyllm calls (`classify_state` and `generate_nudge`).

## Project layout

```
src/focusgate/
  core/    config, secrets (DPAPI), state machine, rules, history, db (context SQLite),
           lock (commitment passphrase), browser_bridge (extension localhost server), monitor engine
  ai/      tinyllm runtime config, prompts + tinyllm calls, mode selection
  win/     capture, active window, enforcer, OCR, toast, startup
  ui/      theme, widgets, dialogs, overlay, pages (dashboard/provider/rules/context/review/privacy)
browser-extension/  FocusGate Bridge (Chrome/Edge MV3 extension: active tab address + title)
  app.py   controller, tray, Qt application
packaging/ entry.py, focusgate.spec (PyInstaller), focusgate.iss (Inno Setup), assets,
           tiktoken_cache/ (bundled BPE files so token counting works offline)
scripts/   build.ps1, make_icon.py, live_check.py (real desktop smoke test), spike_tinyllm.py
tests/     pytest suite (no network)
docs/PLAN.md  approved design plan and decisions
```

## Privacy

- Everything is stored in `%APPDATA%\FocusGate`. No telemetry, no account.
- Screenshots exist only in memory during an AI call and are never written to disk.
- API keys are encrypted with Windows DPAPI (per Windows user account).
- History stores metadata only: time, app, verdict, action, nudge text, proof notes.
- `focusgate.db` (SQLite) stores the context form, feedback lines, study presets, and
  per-app check counts with on-task seconds (app, verdict, confidence, source). Window
  titles, tab addresses and OCR text are not stored in the database. You can delete a
  single app, all habits, or all feedback on the Context page.
- The browser extension talks only to `http://127.0.0.1:8765` on this PC. FocusGate
  keeps only the newest tab report in memory; it does not store the address.
- The commitment lock stores a salted PBKDF2 hash of your passphrase, not the
  passphrase itself. Passphrase use, quitting while locked, and unclean exits are
  listed in the bypass log on the Privacy page.

## Limits

- FocusGate supports self-management. Anyone with admin rights can stop it.
- The installer is not code-signed, so SmartScreen may warn on first run.
- Use `Minimize` or `Close` per your preference; Strict mode force-ends an app that
  ignores the close request (off by default).

## License

MIT. See `LICENSE`.
