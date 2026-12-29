"""Local SQLite store: study profile, check history, and user feedback.

The database lives in %APPDATA%\\FocusGate\\focusgate.db. It gives the AI a
picture of the user's habits and lets the user correct verdicts, which then
teaches FocusGate how to treat an app.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .. import paths

PROFILE_KEYS = ("focus", "subjects", "resources", "distractions", "notes", "nudge_tone")
DEFAULT_PROFILE = {
    "focus": "",
    "subjects": "",
    "resources": "",
    "distractions": "",
    "notes": "",
    "nudge_tone": "Firm but kind",
}
TONES = ("Firm but kind", "Friendly", "Short and direct", "Motivating")
MAX_CHECKS = 5000
MAX_FIELD_CHARS = 300


class ContextDB:
    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path else paths.db_path()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False, timeout=10)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._init_schema()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profile (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                app TEXT NOT NULL,
                category TEXT,
                on_task INTEGER NOT NULL,
                confidence REAL,
                source TEXT
            );
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                app TEXT NOT NULL,
                verdict TEXT NOT NULL CHECK (verdict IN ('on_task', 'distraction')),
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_checks_app ON checks(app);
            CREATE INDEX IF NOT EXISTS idx_corrections_app ON corrections(app);
            """
        )
        self._conn.commit()

    # ------------------------------------------------------------------ profile
    def get_profile(self) -> dict[str, str]:
        profile = dict(DEFAULT_PROFILE)
        with self._lock:
            for row in self._conn.execute("SELECT key, value FROM profile"):
                if row["key"] in PROFILE_KEYS:
                    profile[row["key"]] = row["value"] or ""
        return profile

    def save_profile(self, profile: dict[str, str]) -> None:
        clean = {k: str(profile.get(k, DEFAULT_PROFILE[k])).strip()[:2000] for k in PROFILE_KEYS}
        with self._lock:
            for key, value in clean.items():
                self._conn.execute(
                    "INSERT INTO profile(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )
            self._conn.commit()

    # ------------------------------------------------------------------ checks
    def add_check(
        self,
        ts: float,
        app: str,
        category: str,
        on_task: bool,
        confidence: float,
        source: str,
    ) -> None:
        app = (app or "unknown").strip().lower()[:80] or "unknown"
        with self._lock:
            self._conn.execute(
                "INSERT INTO checks(ts, app, category, on_task, confidence, source) VALUES(?, ?, ?, ?, ?, ?)",
                (float(ts), app, str(category)[:30], 1 if on_task else 0, float(confidence), str(source)[:20]),
            )
            self._conn.execute(
                "DELETE FROM checks WHERE id NOT IN (SELECT id FROM checks ORDER BY id DESC LIMIT ?)",
                (MAX_CHECKS,),
            )
            self._conn.commit()

    def habits(self, limit: int = 12) -> list[dict]:
        """Per-app check statistics, newest activity first among equally seen apps."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT app,
                       COUNT(*) AS checks,
                       SUM(on_task) AS on_task,
                       SUM(CASE WHEN on_task = 0 THEN 1 ELSE 0 END) AS distracted,
                       MAX(ts) AS last_ts
                FROM checks
                GROUP BY app
                ORDER BY checks DESC, last_ts DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        return [
            {
                "app": row["app"],
                "checks": int(row["checks"]),
                "on_task": int(row["on_task"] or 0),
                "distracted": int(row["distracted"] or 0),
                "last_ts": float(row["last_ts"] or 0.0),
            }
            for row in rows
        ]

    def delete_app_history(self, app: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM checks WHERE app = ?", ((app or "").strip().lower(),))
            self._conn.execute("DELETE FROM corrections WHERE app = ?", ((app or "").strip().lower(),))
            self._conn.commit()

    def clear_learning(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM checks")
            self._conn.execute("DELETE FROM corrections")
            self._conn.commit()

    # ------------------------------------------------------------------ feedback
    def add_correction(self, ts: float, app: str, verdict: str, note: str = "") -> None:
        app = (app or "").strip().lower()[:80]
        if not app:
            raise ValueError("App name is empty.")
        if verdict not in ("on_task", "distraction"):
            raise ValueError("Verdict must be 'on_task' or 'distraction'.")
        with self._lock:
            self._conn.execute(
                "INSERT INTO corrections(ts, app, verdict, note) VALUES(?, ?, ?, ?)",
                (float(ts), app, verdict, (note or "").strip()[:200]),
            )
            self._conn.commit()

    def list_corrections(self, limit: int = 30) -> list[dict]:
        """Newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, app, verdict, note FROM corrections ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {"id": int(r["id"]), "ts": float(r["ts"]), "app": r["app"], "verdict": r["verdict"], "note": r["note"]}
            for r in rows
        ]

    def delete_correction(self, correction_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM corrections WHERE id = ?", (int(correction_id),))
            self._conn.commit()

    def learned_rules(self) -> dict[str, str]:
        """App -> 'on_task' / 'distraction' from feedback majorities.

        A single piece of feedback already teaches the app. Conflicting feedback
        cancels out (a tie gives no rule). Delete feedback to undo it.
        """
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT app,
                       SUM(CASE WHEN verdict = 'on_task' THEN 1 ELSE 0 END) AS on_task,
                       SUM(CASE WHEN verdict = 'distraction' THEN 1 ELSE 0 END) AS distraction
                FROM corrections
                GROUP BY app
                """
            ).fetchall()
        rules: dict[str, str] = {}
        for row in rows:
            diff = int(row["on_task"] or 0) - int(row["distraction"] or 0)
            if diff > 0:
                rules[row["app"]] = "on_task"
            elif diff < 0:
                rules[row["app"]] = "distraction"
        return rules

    # ------------------------------------------------------------------ AI context
    def context_text(self, max_chars: int = 1500) -> str:
        """Short plain-text context block for the tinyllm prompts."""
        profile = self.get_profile()
        parts: list[str] = []

        def add(label: str, key: str) -> None:
            value = " ".join(str(profile.get(key, "")).split())
            if value:
                parts.append(f"{label}: {value[:MAX_FIELD_CHARS]}")

        add("Current focus", "focus")
        add("Subjects and courses", "subjects")
        add("On-task sites and apps for me", "resources")
        add("Known distractions for me", "distractions")
        add("My rules and notes", "notes")

        learned = self.learned_rules()
        if learned:
            bits = [
                f"{app} is {'on-task' if verdict == 'on_task' else 'a distraction'} (my feedback)"
                for app, verdict in list(learned.items())[:12]
            ]
            parts.append("My past verdicts: " + "; ".join(bits) + ".")

        habits = [h for h in self.habits(limit=10) if h["checks"] >= 2]
        if habits:
            bits = [f"{h['app']} was on-task in {h['on_task']} of {h['checks']} checks" for h in habits[:8]]
            parts.append("Observed pattern: " + "; ".join(bits) + ".")

        if not parts:
            return ""
        return ("User context (self-reported and observed on this PC):\n" + "\n".join(parts))[:max_chars]

    def tone(self) -> str:
        return self.get_profile().get("nudge_tone") or DEFAULT_PROFILE["nudge_tone"]


if __name__ == "__main__":  # tiny manual check: python -m focusgate.core.db
    db = ContextDB()
    db.save_profile({"focus": "Calculus exam", "nudge_tone": "Short and direct"})
    db.add_check(time.time(), "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_correction(time.time(), "chrome.exe", "on_task", "Watching our course lecture")
    print(db.context_text())
