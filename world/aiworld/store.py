"""Состояние мира в одном файле SQLite."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chars(id TEXT PRIMARY KEY, place TEXT NOT NULL, last_say TEXT, last_say_tick INTEGER);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, tick INTEGER, at TEXT, actor TEXT, kind TEXT, text TEXT,
  place TEXT, idea_id INTEGER, project_id INTEGER);
CREATE TABLE IF NOT EXISTS memory(
  id INTEGER PRIMARY KEY, char TEXT, tick INTEGER, project_id INTEGER, text TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(text, content='memory', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memory BEGIN
  INSERT INTO memory_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TABLE IF NOT EXISTS inbox(
  id INTEGER PRIMARY KEY, char TEXT, sender TEXT, tick INTEGER, text TEXT, seen INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS letters(id INTEGER PRIMARY KEY, target TEXT, text TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS replies(letter_id INTEGER, char TEXT, text TEXT, tick INTEGER, PRIMARY KEY(letter_id, char));
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY, url TEXT UNIQUE, title TEXT, summary TEXT, feed TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS ideas(
  id INTEGER PRIMARY KEY, author TEXT, title TEXT, customer TEXT, pain TEXT, solution TEXT, test TEXT,
  sources TEXT DEFAULT '[]', status TEXT DEFAULT 'new', coordinator TEXT, reason TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS analyses(
  id INTEGER PRIMARY KEY, idea_id INTEGER, author TEXT, verdict TEXT, summary TEXT, risk TEXT, basis TEXT,
  inputs TEXT, result TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS motions(
  id INTEGER PRIMARY KEY, kind TEXT, idea_id INTEGER, project_id INTEGER, author TEXT, title TEXT, reason TEXT,
  round INTEGER DEFAULT 1, status TEXT DEFAULT 'open', outcome TEXT, opened INTEGER);
CREATE TABLE IF NOT EXISTS ballots(
  motion_id INTEGER, round INTEGER, char TEXT, choice TEXT, reason TEXT, PRIMARY KEY(motion_id, round, char));
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, idea_id INTEGER, name TEXT, coordinator TEXT, stage TEXT,
  status TEXT DEFAULT 'active', tick INTEGER);
CREATE TABLE IF NOT EXISTS members(
  project_id INTEGER, char TEXT, role TEXT, status TEXT, PRIMARY KEY(project_id, char));
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, project_id INTEGER, stage TEXT, title TEXT, criteria TEXT, assignee TEXT,
  status TEXT DEFAULT 'todo', result TEXT, reviewer TEXT, review TEXT, attempts INTEGER DEFAULT 0,
  call_id INTEGER, tick INTEGER);
CREATE TABLE IF NOT EXISTS meetings(
  id INTEGER PRIMARY KEY, project_id INTEGER, motion_id INTEGER, topic TEXT, transcript TEXT, summary TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY, project_id INTEGER, char TEXT, kind TEXT, what TEXT, why TEXT, cost TEXT, without TEXT,
  status TEXT DEFAULT 'open', answer TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS facts(
  id INTEGER PRIMARY KEY, project_id INTEGER, metric TEXT, value REAL, note TEXT, tick INTEGER, at TEXT);
CREATE TABLE IF NOT EXISTS lessons(
  id INTEGER PRIMARY KEY, title TEXT, situation TEXT, action TEXT, result TEXT, evidence TEXT,
  status TEXT DEFAULT 'active', tick INTEGER);
CREATE TABLE IF NOT EXISTS calls(
  id INTEGER PRIMARY KEY, tick INTEGER, char TEXT, model TEXT, messages TEXT, output TEXT,
  ok INTEGER, error TEXT, seconds REAL, tokens_in INTEGER, tokens_out INTEGER, day TEXT);
CREATE TABLE IF NOT EXISTS research(
  id INTEGER PRIMARY KEY, idea_id INTEGER, char TEXT, kind TEXT, query TEXT, result TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS verifications(
  id INTEGER PRIMARY KEY, idea_id INTEGER, model TEXT, verdict TEXT, score INTEGER, body TEXT, sources TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS improvements(
  id INTEGER PRIMARY KEY, project_id INTEGER, author TEXT, kind TEXT, title TEXT, what TEXT, why TEXT,
  sources TEXT DEFAULT '[]', status TEXT DEFAULT 'new', reason TEXT, tick INTEGER);
CREATE TABLE IF NOT EXISTS spend(
  id INTEGER PRIMARY KEY, expert TEXT, purpose TEXT, usd REAL, tick INTEGER, day TEXT, at TEXT);
CREATE INDEX IF NOT EXISTS calls_day ON calls(day);
CREATE TABLE IF NOT EXISTS dataset(
  id INTEGER PRIMARY KEY, char TEXT, source TEXT, messages TEXT, status TEXT DEFAULT 'candidate', tick INTEGER);
"""

# Столбцы, появившиеся после первого запуска: мир на ноутбуке уже живёт, его база обновляется на месте.
ADDED = {"inbox": {"letter_id": "INTEGER"}, "analyses": {"rivals": "TEXT", "market": "TEXT", "edge": "TEXT", "vs_llm": "TEXT"},
         "requests": {"taken": "INTEGER"}, "tasks": {"for_human": "INTEGER"},
         "ideas": {"form": "TEXT", "edge": "TEXT"}, "projects": {"checked": "INTEGER", "stale": "INTEGER"}}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """Соединение своё у каждого потока: мир и пульт работают одновременно."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._local = threading.local()
        self.db.executescript(SCHEMA)
        for table, columns in ADDED.items():
            have = {r["name"] for r in self.all(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name not in have:
                    self.run(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    @property
    def db(self) -> sqlite3.Connection:
        db = getattr(self._local, "db", None)
        if db is None:
            db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            self._local.db = db
        return db

    @contextmanager
    def tx(self):
        """Проверка и запись одним куском. Вложенные вызовы входят во внешнюю транзакцию."""
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def all(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def value(self, sql: str, *args):
        row = self.db.execute(sql, args).fetchone()
        return row[0] if row else None

    def run(self, sql: str, *args) -> int:
        return self.db.execute(sql, args).rowcount

    def add(self, table: str, **values) -> int:
        values = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in values.items()}
        marks = ",".join("?" * len(values))
        return self.db.execute(
            f"INSERT INTO {table}({','.join(values)}) VALUES({marks})", tuple(values.values())
        ).lastrowid

    def get(self, key: str, default=None):
        raw = self.value("SELECT value FROM meta WHERE key=?", key)
        return default if raw is None else json.loads(raw)

    def set(self, key: str, value) -> None:
        self.run("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 key, json.dumps(value, ensure_ascii=False))

    @property
    def tick(self) -> int:
        return self.get("tick", 0)

    def event(self, actor: str, kind: str, text: str, place=None, idea_id=None, project_id=None) -> int:
        return self.add("events", tick=self.tick, at=now(), actor=actor, kind=kind, text=text,
                        place=place, idea_id=idea_id, project_id=project_id)

    def send(self, char: str, sender: str, text: str, letter_id: int | None = None) -> None:
        self.add("inbox", char=char, sender=sender, tick=self.tick, text=text, letter_id=letter_id)

    def remember(self, char: str, text: str, project_id: int | None = None) -> None:
        self.add("memory", char=char, tick=self.tick, project_id=project_id, text=text)

    def recall(self, char: str, query: str, limit: int = 6) -> list[dict]:
        """Поиск по памяти. Слова режутся до основы, чтобы находились русские падежи.

        Память о проекте видна, только пока персонаж в этом проекте: чужие секреты не гуляют по городу.
        """
        words = {w.lower() for w in re.findall(r"\w{3,}", query)}
        if not words:
            return []
        match = " OR ".join(f'"{w[:5] if len(w) > 5 else w}"*' for w in sorted(words)[:40])
        return self.all(
            """SELECT m.* FROM memory_fts f JOIN memory m ON m.id=f.rowid
               WHERE memory_fts MATCH ? AND m.char=? AND (m.project_id IS NULL OR m.project_id IN
                 (SELECT project_id FROM members WHERE char=? AND status='in'))
               ORDER BY bm25(memory_fts) LIMIT ?""", match, char, char, limit)
