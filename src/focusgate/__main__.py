"""Entry point: FocusGate.exe [--tray] [--diagnose] [--version]."""

from __future__ import annotations

import logging
import logging.handlers
import sys


def setup_logging() -> None:
    from . import paths

    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        handler = logging.handlers.RotatingFileHandler(
            paths.logs_dir() / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    except OSError:
        pass
    if not getattr(sys, "frozen", False):
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        logger.addHandler(stream)
    for noisy in ("LiteLLM", "litellm", "httpx", "httpcore", "openai", "langfuse", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def diagnose() -> int:
    """Check the environment. In the frozen windowed exe the report is also saved to logs\\diagnose.txt."""
    import platform
    import time

    from . import APP_NAME, __version__, paths
    from .ai.runtime import cleanup_runtime_config, looks_multimodal, resolve_model, write_tinyllm_config
    from .core.models import PRESETS, ProviderConfig
    from .core.secrets import SecretStore
    from .core.state import StudyState

    lines: list[str] = []
    lines.append(f"{APP_NAME} {__version__}")
    lines.append(
        f"Python {sys.version.split()[0]} on {platform.platform()} (frozen={getattr(sys, 'frozen', False)})"
    )
    lines.append(f"Data folder: {paths.app_data_dir()}")
    lines.append(f"Config exists: {paths.config_path().exists()}")
    try:
        lines.append(f"State: {StudyState().state(time.time()).value}")
    except Exception as exc:
        lines.append(f"State: error {exc}")
    try:
        lines.append(f"Saved API key: {SecretStore().has_api_key()}")
    except Exception as exc:
        lines.append(f"Saved API key: error {exc}")
    lines.append(f"Providers: {', '.join(PRESETS.keys())}")
    lines.append(
        f"Example model mapping: ollama + llama3.2 -> {resolve_model(ProviderConfig(model='llama3.2'))}, "
        f"vision hint: {looks_multimodal('qwen2.5vl:3b')}"
    )

    write_tinyllm_config()
    try:
        import tinyllm  # noqa: F401

        lines.append("tinyllm: ok")
    except Exception as exc:
        lines.append(f"tinyllm: error {type(exc).__name__}: {exc}")
    checks = (
        ("active window", lambda: __import__("focusgate.win.window", fromlist=["get_active_window"]).get_active_window() is not None),
        ("screen capture", lambda: __import__("focusgate.win.capture", fromlist=["capture_screen"]).capture_screen() is not None),
        ("OCR", lambda: __import__("focusgate.win.ocr", fromlist=["ocr_available"]).ocr_available()),
        ("toast module", lambda: __import__("windows_toasts") is not None),
        ("DPAPI", lambda: __import__("win32crypt") is not None),
        ("PySide6", lambda: __import__("PySide6.QtWidgets", fromlist=["QApplication"]) is not None),
    )
    for name, fn in checks:
        try:
            lines.append(f"{name}: {'ok' if fn() else 'not available'}")
        except Exception as exc:
            lines.append(f"{name}: error {type(exc).__name__}: {exc}")
    cleanup_runtime_config()

    report = "\n".join(lines)
    if getattr(sys, "frozen", False):
        try:
            out = paths.logs_dir() / "diagnose.txt"
            out.write_text(report + "\n", encoding="utf-8")
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
            report += f"\nReport saved to {out}"
        except Exception:
            pass
    print(report)
    return 0


def selftest() -> int:
    """One real classification with the saved settings (frozen-bundle smoke test)."""
    import asyncio
    import json
    import time

    from .ai.adapter import AIEngine
    from .ai.runtime import cleanup_runtime_config, write_tinyllm_config
    from .core.config import load_config
    from .core.secrets import SecretStore
    from .win.capture import capture_screen
    from .win.window import get_active_window

    write_tinyllm_config()
    cfg = load_config()
    win = get_active_window()
    shot = capture_screen(win)
    started = time.time()
    try:
        result = asyncio.run(AIEngine().classify(
            cfg.provider, SecretStore().get_api_key(),
            jpeg=shot.jpeg if shot else None,
            exe=win.exe, title=win.title, task=cfg.task_description,
            allowed=cfg.rules.allowed_apps, blocked=cfg.rules.blocked,
        ))
        out = {"ok": True, "seconds": round(time.time() - started, 1), "window": win.exe,
               "screenshot": bool(shot), "result": result.model_dump()}
        code = 0
    except Exception as exc:
        out = {"ok": False, "seconds": round(time.time() - started, 1), "error": str(exc)}
        code = 1
    finally:
        cleanup_runtime_config()
    text = json.dumps(out, ensure_ascii=False)
    if getattr(sys, "frozen", False):
        try:
            from . import paths

            (paths.logs_dir() / "selftest.json").write_text(text, encoding="utf-8")
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        except Exception:
            pass
    print(text)
    return code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in args:
        return selftest()
    if "--version" in args:
        from . import __version__

        print(__version__)
        return 0
    if "--diagnose" in args:
        return diagnose()
    if "--watchdog" in args:
        idx = args.index("--watchdog")
        try:
            parent_pid = int(args[idx + 1]) if idx + 1 < len(args) else 0
        except ValueError:
            parent_pid = 0
        if parent_pid <= 0:
            return 2
        setup_logging()
        from .core.watchdog import watchdog_main

        return watchdog_main(parent_pid)

    from . import paths

    setup_logging()
    start_hidden = "--tray" in args
    log = logging.getLogger("focusgate")
    log.info("Starting FocusGate (hidden=%s, data=%s)", start_hidden, paths.app_data_dir())
    try:
        from .app import run

        code = run([sys.argv[0]], start_hidden=start_hidden)
    finally:
        try:
            from .ai.runtime import cleanup_runtime_config

            cleanup_runtime_config()
        except Exception:
            pass
        log.info("FocusGate stopped")
    return code


if __name__ == "__main__":
    sys.exit(main())
