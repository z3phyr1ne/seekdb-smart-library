"""SQLite 后端：Windows 开发调试与应急兜底。

与 seekdb 后端接口一致（见 db/base.py）。业务表结构与 schema.sql 一一对应，
仅方言差异（AUTOINCREMENT / 无 ENUM / 外键需 PRAGMA 开启）。
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .base import BusinessDB

# 与 schema.sql 等价的 SQLite 建表语句（方言差异：INTEGER PRIMARY KEY AUTOINCREMENT、
# CHECK 用文本校验、外键由 PRAGMA foreign_keys 启用）
_SCHEMA_SQLITE = [
    """
    CREATE TABLE IF NOT EXISTS category (
        category_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL UNIQUE,
        description TEXT
    )""",
    """
    CREATE TABLE IF NOT EXISTS book (
        book_id     INTEGER PRIMARY KEY AUTOINCREMENT,
        title       TEXT NOT NULL,
        author      TEXT NOT NULL,
        category_id INTEGER NOT NULL REFERENCES category(category_id),
        intro       TEXT,
        price       REAL NOT NULL DEFAULT 0,
        total       INTEGER NOT NULL DEFAULT 0,
        available   INTEGER NOT NULL DEFAULT 0,
        CHECK (available >= 0 AND available <= total)
    )""",
    """
    CREATE TABLE IF NOT EXISTS reader (
        reader_id  INTEGER PRIMARY KEY AUTOINCREMENT,
        name       TEXT NOT NULL,
        phone      TEXT,
        email      TEXT,
        max_borrow INTEGER NOT NULL DEFAULT 3,
        join_date  TEXT NOT NULL
    )""",
    """
    CREATE TABLE IF NOT EXISTS borrow_record (
        record_id   INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id     INTEGER NOT NULL REFERENCES book(book_id),
        reader_id   INTEGER NOT NULL REFERENCES reader(reader_id),
        borrow_date TEXT NOT NULL,
        due_date    TEXT NOT NULL,
        return_date TEXT,
        renew_count INTEGER NOT NULL DEFAULT 0
    )""",
    """
    CREATE TABLE IF NOT EXISTS user (
        user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
        username      TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL DEFAULT 'reader' CHECK (role IN ('admin','reader')),
        reader_id     INTEGER REFERENCES reader(reader_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_book_category ON book(category_id)",
    "CREATE INDEX IF NOT EXISTS idx_book_title ON book(title)",
    "CREATE INDEX IF NOT EXISTS idx_br_book ON borrow_record(book_id)",
    "CREATE INDEX IF NOT EXISTS idx_br_reader ON borrow_record(reader_id)",
]


class SqliteBackend(BusinessDB):
    """每个操作独立连接：线程安全、事务语义清晰，适合课程项目。

    上层 SQL 统一使用 %s 占位符（MySQL/pymysql 风格），本后端自动转换为
    SQLite 的 ? 占位符（业务 SQL 中的 LIKE 条件写作 `LIKE %s` 裸占位，无引号包裹）。
    """

    def __init__(self, db_file: str):
        self.db_file = Path(db_file)
        self.db_file.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _conv(sql: str) -> str:
        return sql.replace("%s", "?")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_file, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def execute(self, sql: str, params: tuple = ()) -> int:
        with self._connect() as conn:
            cur = conn.execute(self._conv(sql), params)
            return cur.rowcount

    def insert(self, sql: str, params: tuple = ()) -> int:
        with self._connect() as conn:
            cur = conn.execute(self._conv(sql), params)
            return int(cur.lastrowid)

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(self._conv(sql), params).fetchall()
            return [dict(r) for r in rows]

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    @contextmanager
    def transaction(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            yield _SqliteTx(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            for stmt in _SCHEMA_SQLITE:
                conn.execute(stmt)


class _SqliteTx:
    """事务内游标封装：与 BusinessDB 的 execute/query 同形。"""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def execute(self, sql: str, params: tuple = ()) -> int:
        cur = self._conn.execute(SqliteBackend._conv(sql), params)
        return cur.rowcount

    def insert(self, sql: str, params: tuple = ()) -> int:
        cur = self._conn.execute(SqliteBackend._conv(sql), params)
        return int(cur.lastrowid)

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        rows = self._conn.execute(SqliteBackend._conv(sql), params).fetchall()
        return [dict(r) for r in rows]

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None
