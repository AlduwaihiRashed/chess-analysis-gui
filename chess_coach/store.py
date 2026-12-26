"""SQLite storage for training puzzles made from the player's own mistakes."""

import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

# Days until a puzzle returns, by how many times in a row it was solved.
INTERVALS = [0, 1, 3, 7, 21, 60]


class Store:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "coach.db"
        with self._db() as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS puzzles (
                    id INTEGER PRIMARY KEY,
                    fen TEXT NOT NULL, played TEXT NOT NULL,
                    best_san TEXT NOT NULL, loss REAL NOT NULL,
                    tags TEXT NOT NULL, box INTEGER NOT NULL DEFAULT 0,
                    due REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (fen, played))"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS course_progress (
                    course TEXT NOT NULL, line TEXT NOT NULL,
                    learn_at REAL, test_at REAL, memorize_at REAL,
                    PRIMARY KEY (course, line))"""
            )

    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return closing(db)

    def add(self, fen: str, played: str, best_san: str, loss: float, tags: list[str]) -> bool:
        with self._db() as db, db:
            cur = db.execute(
                "INSERT OR IGNORE INTO puzzles (fen, played, best_san, loss, tags, due) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (fen, played, best_san, loss, json.dumps(tags), time.time()),
            )
            return cur.rowcount > 0

    def get(self, puzzle_id: int) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
        return dict(row) if row else None

    def next_due(self) -> dict | None:
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM puzzles WHERE due <= ? ORDER BY due, loss DESC LIMIT 1",
                (time.time(),),
            ).fetchone()
        return dict(row) if row else None

    def record(self, puzzle_id: int, solved: bool) -> int:
        """Update the schedule and return the number of days until the next review."""
        puzzle = self.get(puzzle_id)
        box = min(puzzle["box"] + 1, len(INTERVALS) - 1) if solved else 0
        delay = INTERVALS[box] * 86400 if solved else 600
        with self._db() as db, db:
            db.execute(
                "UPDATE puzzles SET box = ?, due = ?, attempts = attempts + 1 WHERE id = ?",
                (box, time.time() + delay, puzzle_id),
            )
        return INTERVALS[box]

    def stats(self) -> dict:
        with self._db() as db:
            rows = db.execute("SELECT tags, due, box FROM puzzles").fetchall()
        now = time.time()
        weaknesses = Counter(tag for row in rows for tag in json.loads(row["tags"]))
        return {
            "total": len(rows),
            "due": sum(row["due"] <= now for row in rows),
            "learned": sum(row["box"] >= 3 for row in rows),
            "weaknesses": weaknesses.most_common(6),
        }

    def course_rows(self, course: str) -> dict[str, dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM course_progress WHERE course = ?", (course,)).fetchall()
        return {row["line"]: dict(row) for row in rows}

    def course_mark(self, course: str, line: str, stage: str, when: float) -> None:
        if stage not in ("learn", "test", "memorize"):
            raise ValueError(f"Unknown stage: {stage}")
        with self._db() as db, db:
            db.execute("INSERT OR IGNORE INTO course_progress (course, line) VALUES (?, ?)", (course, line))
            # Keep the first time a stage was passed: the memorize delay counts from it.
            db.execute(f"UPDATE course_progress SET {stage}_at = COALESCE({stage}_at, ?) "
                       "WHERE course = ? AND line = ?", (when, course, line))
