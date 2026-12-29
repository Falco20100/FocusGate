"""Local SQLite store: study profile, check history, and user feedback.

The database lives in %APPDATA%\\FocusGate\\focusgate.db. It gives the AI a
picture of the user's habits and lets the user correct verdicts, which then
teaches FocusGate how to treat an app.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime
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
                source TEXT,
                secs REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                app TEXT NOT NULL,
                verdict TEXT NOT NULL CHECK (verdict IN ('on_task', 'distraction')),
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                task TEXT NOT NULL DEFAULT '',
                allowed_apps TEXT NOT NULL DEFAULT '',
                goal_minutes INTEGER NOT NULL DEFAULT 45,
                created_ts REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_checks_app ON checks(app);
            CREATE INDEX IF NOT EXISTS idx_corrections_app ON corrections(app);
            """
        )
        # v1.1 databases have no secs column yet (on-task time per check).
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(checks)")}
        if "secs" not in columns:
            self._conn.execute("ALTER TABLE checks ADD COLUMN secs REAL NOT NULL DEFAULT 0")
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
        secs: float = 0.0,
    ) -> None:
        app = (app or "unknown").strip().lower()[:80] or "unknown"
        with self._lock:
            self._conn.execute(
                "INSERT INTO checks(ts, app, category, on_task, confidence, source, secs) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (float(ts), app, str(category)[:30], 1 if on_task else 0, float(confidence), str(source)[:20], max(0.0, float(secs or 0.0))),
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

    def reset_all(self) -> None:
        """Reset to defaults: context form, feedback, check history and study presets."""
        with self._lock:
            self._conn.execute("DELETE FROM profile")
            self._conn.execute("DELETE FROM corrections")
            self._conn.execute("DELETE FROM checks")
            self._conn.execute("DELETE FROM presets")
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

    # ------------------------------------------------------------------ budgets
    def app_seconds_since(self, app: str, since_ts: float) -> float:
        """On-task seconds recorded for an app since a timestamp (e.g. local midnight)."""
        name = (app or "").strip().lower()[:80]
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(secs), 0) AS total FROM checks WHERE app = ? AND ts >= ?",
                (name, float(since_ts)),
            ).fetchone()
        return float(row["total"] or 0.0)

    # ------------------------------------------------------------------ review
    def review(self, days: int = 7, now: float | None = None) -> dict:
        """Daily focus time, on-task share, best hours and top distractions."""
        from datetime import date, datetime, timedelta

        days = max(1, min(31, int(days)))
        now = float(time.time() if now is None else now)
        today = date.fromtimestamp(now)
        first = today - timedelta(days=days - 1)
        start_ts = datetime(first.year, first.month, first.day).timestamp()
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, app, on_task, secs FROM checks WHERE ts >= ? ORDER BY ts ASC",
                (start_ts,),
            ).fetchall()
        buckets = {
            (first + timedelta(days=i)).isoformat(): {
                "date": (first + timedelta(days=i)).isoformat(),
                "weekday": (first + timedelta(days=i)).strftime("%a"),
                "checks": 0, "on_task": 0, "distracted": 0, "focus_seconds": 0.0,
            }
            for i in range(days)
        }
        hours = [{"hour": h, "on_task": 0, "distracted": 0} for h in range(24)]
        distract_apps: dict[str, int] = {}
        total_on_task = 0
        total_distracted = 0
        for row in rows:
            when = datetime.fromtimestamp(float(row["ts"]))
            bucket = buckets.get(when.date().isoformat())
            on_task = bool(row["on_task"])
            if bucket is not None:
                bucket["checks"] += 1
                if on_task:
                    bucket["on_task"] += 1
                    bucket["focus_seconds"] += float(row["secs"] or 0.0)
                else:
                    bucket["distracted"] += 1
            slot = hours[when.hour]
            if on_task:
                slot["on_task"] += 1
                total_on_task += 1
            else:
                slot["distracted"] += 1
                total_distracted += 1
                app = row["app"]
                distract_apps[app] = distract_apps.get(app, 0) + 1

        day_list = list(buckets.values())
        for bucket in day_list:
            decided = bucket["on_task"] + bucket["distracted"]
            bucket["score"] = round(100.0 * bucket["on_task"] / decided) if decided else None
        decided_total = total_on_task + total_distracted
        best_hour = None
        candidates = [h for h in hours if h["on_task"] > 0]
        if candidates:
            best_hour = max(candidates, key=lambda h: (h["on_task"], -h["distracted"]))["hour"]
        return {
            "days": day_list,
            "hours": hours,
            "top_distractions": [
                {"app": app, "count": count}
                for app, count in sorted(distract_apps.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
            ],
            "today_focus_seconds": day_list[-1]["focus_seconds"],
            "week_focus_seconds": sum(d["focus_seconds"] for d in day_list),
            "week_checks": sum(d["checks"] for d in day_list),
            "on_task_share": round(100.0 * total_on_task / decided_total) if decided_total else None,
            "best_hour": best_hour,
        }

    # ------------------------------------------------------------------ trust, streaks, export
    def app_override_stats(self, app: str, days: int = 30, now: float | None = None) -> dict:
        """How often the AI was wrong for an app: distraction checks vs on-task overrides."""
        name = (app or "").strip().lower()[:80]
        since = (time.time() if now is None else float(now)) - days * 86400.0
        with self._lock:
            checks = self._conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN on_task = 0 THEN 1 ELSE 0 END) AS distracted "
                "FROM checks WHERE app = ? AND ts >= ?",
                (name, since),
            ).fetchone()
            corr = self._conn.execute(
                "SELECT SUM(CASE WHEN verdict = 'on_task' THEN 1 ELSE 0 END) AS on_task "
                "FROM corrections WHERE app = ? AND ts >= ?",
                (name, since),
            ).fetchone()
        distracted = int(checks["distracted"] or 0)
        overrides = int(corr["on_task"] or 0)
        return {
            "app": name, "checks": int(checks["total"] or 0), "distracted": distracted,
            "overrides": overrides,
            "override_rate": (100.0 * overrides / (overrides + distracted)) if (overrides + distracted) else 0.0,
        }

    def trust_stats(self, days: int = 30, now: float | None = None) -> dict:
        """Overall AI trust: user overrides ('That was on-task') compared to distraction verdicts."""
        since = (time.time() if now is None else float(now)) - days * 86400.0
        with self._lock:
            checks = self._conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN on_task = 0 THEN 1 ELSE 0 END) AS distracted "
                "FROM checks WHERE ts >= ?", (since,)
            ).fetchone()
            corr = self._conn.execute(
                "SELECT SUM(CASE WHEN verdict = 'on_task' THEN 1 ELSE 0 END) AS on_task, "
                "SUM(CASE WHEN verdict = 'distraction' THEN 1 ELSE 0 END) AS distraction "
                "FROM corrections WHERE ts >= ?", (since,)
            ).fetchone()
            rows = self._conn.execute(
                """
                SELECT c.app AS app,
                       COALESCE(d.distracted, 0) AS distracted,
                       COALESCE(o.overrides, 0) AS overrides
                FROM (SELECT app FROM checks WHERE ts >= ?
                      UNION SELECT app FROM corrections WHERE ts >= ? AND verdict = 'on_task') c
                LEFT JOIN (SELECT app, SUM(CASE WHEN on_task = 0 THEN 1 ELSE 0 END) AS distracted
                           FROM checks WHERE ts >= ? GROUP BY app) d ON d.app = c.app
                LEFT JOIN (SELECT app, COUNT(*) AS overrides FROM corrections
                           WHERE ts >= ? AND verdict = 'on_task' GROUP BY app) o ON o.app = c.app
                WHERE COALESCE(o.overrides, 0) > 0
                ORDER BY o.overrides DESC, d.distracted DESC
                LIMIT 8
                """,
                (since, since, since, since),
            ).fetchall()
        distracted = int(checks["distracted"] or 0)
        overrides = int(corr["on_task"] or 0)
        apps = []
        for row in rows:
            d_count, o_count = int(row["distracted"] or 0), int(row["overrides"] or 0)
            apps.append({
                "app": row["app"], "distracted": d_count, "overrides": o_count,
                "rate": round(100.0 * o_count / (o_count + d_count)) if (o_count + d_count) else 0,
            })
        return {
            "days": int(days), "checks": int(checks["total"] or 0), "distracted": distracted,
            "overrides": overrides,
            "distraction_feedback": int(corr["distraction"] or 0),
            "override_rate": round(100.0 * overrides / (overrides + distracted)) if (overrides + distracted) else None,
            "apps": apps,
        }

    def streaks(self, goal_minutes: int, weekly_goal_minutes: int = 0, days: int = 90, now: float | None = None) -> dict:
        """Goal streaks and this week's focus time from credited on-task seconds."""
        from datetime import datetime, timedelta

        now_ts = time.time() if now is None else float(now)
        today = datetime.fromtimestamp(now_ts).date()
        first = today - timedelta(days=max(1, days) - 1)
        since = datetime(first.year, first.month, first.day).timestamp()
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, on_task, secs FROM checks WHERE ts >= ?", (since,)
            ).fetchall()
        per_day: dict[str, float] = {}
        for row in rows:
            if not row["on_task"]:
                continue
            key = datetime.fromtimestamp(float(row["ts"])).date().isoformat()
            per_day[key] = per_day.get(key, 0.0) + float(row["secs"] or 0.0)
        goal_s = max(1, int(goal_minutes)) * 60.0
        met = {key for key, secs in per_day.items() if secs + 1e-6 >= goal_s}
        current = 0
        cursor = today
        # Today counts when already met; if not met yet, the streak can still continue from yesterday.
        if cursor.isoformat() not in met:
            cursor = today - timedelta(days=1)
        while cursor.isoformat() in met:
            current += 1
            cursor -= timedelta(days=1)
        best = run = 0
        for i in range(days):
            day = (first + timedelta(days=i)).isoformat()
            run = run + 1 if day in met else 0
            best = max(best, run)
        week_start = today - timedelta(days=6)
        week_focus = sum(
            secs for key, secs in per_day.items() if key >= week_start.isoformat()
        )
        week_goal_s = max(0, int(weekly_goal_minutes)) * 60.0
        return {
            "current_streak": current, "best_streak": best, "goal_minutes": int(goal_minutes),
            "week_focus_seconds": week_focus, "weekly_goal_seconds": week_goal_s,
            "weekly_progress": min(1.0, week_focus / week_goal_s) if week_goal_s else 0.0,
            "today_met": today.isoformat() in met,
        }

    def export_checks_csv(self, path: str | Path) -> int:
        """Write all local checks to a CSV file. Returns the number of rows written."""
        import csv

        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, app, category, on_task, confidence, source, secs FROM checks ORDER BY id"
            ).fetchall()
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(["time", "app", "category", "on_task", "confidence", "source", "focus_seconds"])
            for row in rows:
                when = datetime.fromtimestamp(float(row["ts"])).isoformat(timespec="seconds")
                writer.writerow([
                    when, row["app"], row["category"] or "", 1 if row["on_task"] else 0,
                    round(float(row["confidence"] or 0.0), 3), row["source"] or "",
                    round(float(row["secs"] or 0.0), 1),
                ])
        return len(rows)

    # ------------------------------------------------------------------ study presets
    def list_presets(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, task, allowed_apps, goal_minutes, created_ts FROM presets ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [
            {
                "id": int(r["id"]), "name": r["name"], "task": r["task"],
                "allowed_apps": [a for a in (r["allowed_apps"] or "").split("\n") if a],
                "goal_minutes": int(r["goal_minutes"] or 45), "created_ts": float(r["created_ts"] or 0),
            }
            for r in rows
        ]

    def save_preset(self, name: str, task: str, allowed_apps: list[str], goal_minutes: int) -> None:
        clean = " ".join((name or "").split()).strip()[:60]
        if not clean:
            raise ValueError("Give the preset a name.")
        apps = [a.strip() for a in allowed_apps if a and a.strip()]
        with self._lock:
            self._conn.execute(
                "INSERT INTO presets(name, task, allowed_apps, goal_minutes, created_ts) VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET task = excluded.task, allowed_apps = excluded.allowed_apps, "
                "goal_minutes = excluded.goal_minutes, created_ts = excluded.created_ts",
                (clean, (task or "").strip()[:300], "\n".join(apps), int(goal_minutes), time.time()),
            )
            self._conn.commit()

    def delete_preset(self, preset_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM presets WHERE id = ?", (int(preset_id),))
            self._conn.commit()

    # ------------------------------------------------------------------ backup
    def export_context(self) -> dict:
        """Everything learned and written locally: profile, feedback, presets, habits."""
        with self._lock:
            corrections = [
                {"ts": float(r["ts"]), "app": r["app"], "verdict": r["verdict"], "note": r["note"]}
                for r in self._conn.execute("SELECT ts, app, verdict, note FROM corrections ORDER BY id")
            ]
            checks = [
                {
                    "ts": float(r["ts"]), "app": r["app"], "category": r["category"],
                    "on_task": bool(r["on_task"]), "confidence": float(r["confidence"] or 0.0),
                    "source": r["source"] or "", "secs": float(r["secs"] or 0.0),
                }
                for r in self._conn.execute("SELECT ts, app, category, on_task, confidence, source, secs FROM checks ORDER BY id")
            ]
        return {
            "profile": self.get_profile(),
            "corrections": corrections,
            "checks": checks,
            "presets": [
                {"name": p["name"], "task": p["task"], "allowed_apps": p["allowed_apps"], "goal_minutes": p["goal_minutes"]}
                for p in self.list_presets()
            ],
        }

    def import_context(self, data: dict) -> None:
        """Replace profile, feedback, habits and presets with an exported backup."""
        if not isinstance(data, dict):
            raise ValueError("Backup context is not a valid object.")
        profile = data.get("profile") or {}
        corrections = data.get("corrections") or []
        checks = data.get("checks") or []
        presets = data.get("presets") or []
        if not all(isinstance(x, dict) for x in list(corrections) + list(checks) + list(presets)):
            raise ValueError("Backup context has a bad entry.")
        clean_profile = {
            k: str(profile.get(k, DEFAULT_PROFILE[k])).strip()[:2000] if k in profile else DEFAULT_PROFILE[k]
            for k in PROFILE_KEYS
        }
        with self._lock:
            try:
                self._conn.execute("DELETE FROM profile")
                for key, value in clean_profile.items():
                    self._conn.execute("INSERT INTO profile(key, value) VALUES(?, ?)", (key, value))
                self._conn.execute("DELETE FROM corrections")
                for item in corrections:
                    app = str(item.get("app", "")).strip().lower()[:80]
                    verdict = item.get("verdict")
                    if not app or verdict not in ("on_task", "distraction"):
                        raise ValueError("Backup has a feedback line with a bad app or verdict.")
                    self._conn.execute(
                        "INSERT INTO corrections(ts, app, verdict, note) VALUES(?, ?, ?, ?)",
                        (float(item.get("ts", 0.0)), app, verdict, str(item.get("note", ""))[:200]),
                    )
                self._conn.execute("DELETE FROM checks")
                for item in checks[-MAX_CHECKS:]:
                    self._conn.execute(
                        "INSERT INTO checks(ts, app, category, on_task, confidence, source, secs) VALUES(?, ?, ?, ?, ?, ?, ?)",
                        (
                            float(item.get("ts", 0.0)), str(item.get("app", "unknown")).strip().lower()[:80] or "unknown",
                            str(item.get("category", "unknown"))[:30], 1 if item.get("on_task") else 0,
                            float(item.get("confidence", 0.0) or 0.0), str(item.get("source", ""))[:20],
                            max(0.0, float(item.get("secs", 0.0) or 0.0)),
                        ),
                    )
                self._conn.execute("DELETE FROM presets")
                for item in presets:
                    name = " ".join(str(item.get("name", "")).split())[:60]
                    if not name:
                        continue
                    apps = "\n".join(str(a).strip() for a in (item.get("allowed_apps") or []) if str(a).strip())
                    self._conn.execute(
                        "INSERT OR REPLACE INTO presets(name, task, allowed_apps, goal_minutes, created_ts) VALUES(?, ?, ?, ?, ?)",
                        (name, str(item.get("task", ""))[:300], apps, int(item.get("goal_minutes", 45) or 45), time.time()),
                    )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise


if __name__ == "__main__":  # tiny manual check: python -m focusgate.core.db
    db = ContextDB()
    db.save_profile({"focus": "Calculus exam", "nudge_tone": "Short and direct"})
    db.add_check(time.time(), "chrome.exe", "distraction", False, 0.9, "vision")
    db.add_correction(time.time(), "chrome.exe", "on_task", "Watching our course lecture")
    print(db.context_text())
