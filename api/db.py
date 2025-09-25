import sqlite3
from pathlib import Path
from typing import Any, Iterable

from .config import settings


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pages (
	id TEXT PRIMARY KEY,
	slug TEXT UNIQUE,
	url TEXT,
	title TEXT,
	excerpt TEXT,
	storage_key TEXT,
	llm_model TEXT,
	prompt TEXT,
	parsed_links TEXT,
	status TEXT,
	created_at TEXT DEFAULT (datetime('now')),
	updated_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pages_slug ON pages(slug);
CREATE INDEX IF NOT EXISTS idx_pages_created ON pages(created_at);
"""


def get_conn() -> sqlite3.Connection:
	Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
	conn = sqlite3.connect(settings.db_path, check_same_thread=False)
	conn.row_factory = sqlite3.Row
	return conn


def init_db() -> None:
	conn = get_conn()
	with conn:
		conn.executescript(SCHEMA_SQL)
	conn.close()


def fetchone(query: str, params: Iterable[Any] = ()) -> dict | None:
	conn = get_conn()
	cur = conn.execute(query, params)
	row = cur.fetchone()
	conn.close()
	return dict(row) if row else None


def fetchall(query: str, params: Iterable[Any] = ()) -> list[dict]:
	conn = get_conn()
	cur = conn.execute(query, params)
	rows = [dict(r) for r in cur.fetchall()]
	conn.close()
	return rows


def execute(query: str, params: Iterable[Any] = ()) -> None:
	conn = get_conn()
	with conn:
		conn.execute(query, params)
	conn.close()