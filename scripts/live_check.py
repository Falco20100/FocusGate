"""Live integration check: real capture + real window + AI, with enforcement stubbed out.

Usage: python scripts/live_check.py <temp-data-dir>
Nothing on the desktop is closed or minimized by this script.
"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="fg-live-"))
os.environ["FOCUSGATE_DATA_DIR"] = str(data_dir)

from focusgate.core.config import save_config  # noqa: E402
from focusgate.core.history import History  # noqa: E402
from focusgate.core.models import AppConfig, ProviderConfig, RulesConfig  # noqa: E402
from focusgate.core.monitor import MonitorEngine  # noqa: E402
from focusgate.core.secrets import SecretStore  # noqa: E402
from focusgate.core.state import PersistedState, StudyState  # noqa: E402
from focusgate.win.capture import capture_screen  # noqa: E402
from focusgate.win.window import get_active_window  # noqa: E402
from focusgate.win.toast import show_toast  # noqa: E402
from focusgate.win.ocr import ocr_jpeg  # noqa: E402

# 1) real screenshot + real OCR
win = get_active_window()
shot = capture_screen(win)
print("active window:", win.exe, "|", win.title[:60])
print("screenshot:", (len(shot.jpeg), shot.width, shot.height, shot.is_black) if shot else None)
text = ocr_jpeg(shot.jpeg) if shot else ""
print("ocr text (first 100 chars):", text[:100].replace("\n", " "))
assert shot and len(shot.jpeg) > 1000

# 2) toast
print("toast shown:", show_toast("FocusGate test", "If you see this, Windows toasts work."))

# 3) open a small Tk window as the "distracting app" and act on it for real
tk_code = (
    "import tkinter as tk\n"
    "r = tk.Tk(); r.title('FocusGate Enforcer Test'); r.geometry('360x160+80+80')\n"
    "tk.Label(r, text='FocusGate enforcer test window').pack(padx=20, pady=20)\n"
    "r.mainloop()\n"
)
proc = subprocess.Popen([sys.executable, "-c", tk_code])
time.sleep(2.5)
from focusgate.win.enforcer import enforce  # noqa: E402
from focusgate.win.window import process_exe  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402

hwnd = win32gui.FindWindow(None, "FocusGate Enforcer Test")
print("test window hwnd:", hwnd, "| pid alive:", proc.poll() is None)
if hwnd:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    exe = process_exe(pid)
    print("exe:", exe, "| pid:", pid)
    print("minimize ->", enforce(hwnd, pid, exe, "minimize", False))
    time.sleep(0.3)
    print("iconic after minimize:", bool(win32gui.IsIconic(hwnd)))
    win32gui.ShowWindow(hwnd, 9)  # restore
    time.sleep(0.5)
    print("close ->", enforce(hwnd, pid, exe, "close", False))
    time.sleep(0.5)
    print("window gone:", not win32gui.IsWindow(hwnd), "| process exited:", proc.poll() is not None)
    if proc.poll() is None:
        proc.kill()
    print("protected explorer.exe ->", enforce(win32gui.GetForegroundWindow(), 4, "explorer.exe", "close", True))

# 4) engine loop: title mode with a text model, then vision mode with a vision model
cfg = AppConfig(
    provider=ProviderConfig(preset="ollama", base_url="http://127.0.0.1:11434", model="llama3.2:1b", input_mode="title", timeout_s=90),
    rules=RulesConfig(interval_min_s=2, interval_max_s=2, custom_nudges=["Back to work."], goal_minutes=5),
    task_description="Studying calculus",
)
save_config(cfg)
state = StudyState(rules=lambda: cfg.rules, data=PersistedState())
history = History()
engine = MonitorEngine(
    config_getter=lambda: cfg, state=state, history=history, secrets=SecretStore(),
    capture_fn=capture_screen, window_fn=get_active_window,
    enforce_fn=lambda hwnd, pid, exe, action, strict: (print(f"  [stub enforce] {exe} {action}"), "closed")[1],
    notify_fn=lambda t, b, o: print(f"  [stub notify] {t}: {b}"),
)
print("--- engine step 1 (llama3.2:1b, title mode)")
t0 = time.time()
engine._step()
snap = engine.snapshot()
print("took %.1fs" % (time.time() - t0), "| last_result:", snap["last_result"], "| error:", snap["last_error"])

cfg.provider = ProviderConfig(preset="ollama", base_url="http://127.0.0.1:11434", model="qwen2.5vl:3b", input_mode="auto", timeout_s=120)
state.data.last_check_ts = None
print("--- engine step 2 (qwen2.5vl:3b, auto -> vision)")
t0 = time.time()
engine._step()
snap = engine.snapshot()
print("took %.1fs" % (time.time() - t0), "| last_result:", snap["last_result"], "| error:", snap["last_error"])
print("--- engine step 3 (credits elapsed time)")
time.sleep(2.0)
engine._step()
snap = engine.snapshot()
print("state:", snap["state"], "| goal seconds:", round(snap["goal_seconds"], 1), "| error:", snap["last_error"])
print("history kinds:", [e["type"] for e in history.recent(10)])
print("data dir files:", sorted(p.name for p in data_dir.iterdir()))
