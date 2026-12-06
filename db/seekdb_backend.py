"""seekdb 后端：通过嵌入式 seekdb 实例的 MySQL 端点执行 SQL（课程推荐方式）。

引擎实例由 engine.py 单例统一管理（避免重复初始化）；本后端只负责：
- 通过实例的 MySQL 端点（connection_options）建立 pymysql 连接执行业务 SQL；
- 事务（BEGIN/COMMIT/ROLLBACK）与建库建表。

业务表（SQL）与向量集合（pyseekdb Collection API）由同一个嵌入式引擎管理、
同落在 SEEKDB_DIR 数据目录中——满足课程「优先采用 SeekDB 的 SQL 能力」的要求。
"""

from contextlib import contextmanager
from pathlib import Path

import pymysql
from pymysql.cursors import DictCursor

from .base import BusinessDB

_SCHEMA_FILE = Path(__file__).resolve().parent.parent / "schema.sql"


class SeekdbBackend(BusinessDB):
    """每个操作独立连接（线程安全）；事务通过显式 BEGIN/COMMIT 控制。"""

    def __init__(self, db_dir: str, db_name: str):
        self.db_dir = db_dir
        self.db_name = db_name

    def _connect(self, database: str | None = None, autocommit: bool = True) -> pymysql.Connection:
        import engine  # 延迟导入避免循环依赖

        return pymysql.connect(
            **engine.mysql_options(),
            database=database,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=autocommit,
        )

    # ---------- BusinessDB 接口 ----------
    def execute(self, sql: str, params: tuple = ()) -> int:
        conn = self._connect(database=self.db_name)
        try:
            with conn.cursor() as cur:
                return cur.execute(sql, params)
        finally:
            conn.close()

    def insert(self, sql: str, params: tuple = ()) -> int:
        conn = self._connect(database=self.db_name)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return int(cur.lastrowid)
        finally:
            conn.close()

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        conn = self._connect(database=self.db_name)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return list(cur.fetchall())
        finally:
            conn.close()

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    @contextmanager
    def transaction(self):
        """显式事务：正常退出提交，异常退出回滚（MySQL 事务语义）。"""
        conn = self._connect(database=self.db_name, autocommit=False)
        try:
            conn.begin()
            yield _MysqlTx(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """首次运行：启动引擎 → 创建数据库 → 执行 schema.sql 建表。"""
        import engine

        if not engine.ensure_engine():
            raise RuntimeError(f"seekdb 引擎启动失败：{engine.engine_error()}")

        conn = self._connect(database=None)
        try:
            with conn.cursor() as cur:
                for stmt in _load_schema_statements():
                    cur.execute(stmt)
        finally:
            conn.close()


class _MysqlTx:
    """事务内游标封装：与 BusinessDB 的 execute/query 同形。"""

    def __init__(self, conn: pymysql.Connection):
        self._conn = conn

    def execute(self, sql: str, params: tuple = ()) -> int:
        with self._conn.cursor() as cur:
            return cur.execute(sql, params)

    def insert(self, sql: str, params: tuple = ()) -> int:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return int(cur.lastrowid)

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None


def _load_schema_statements() -> list[str]:
    """读取 schema.sql，按分号拆分（去掉注释行）。"""
    text = _SCHEMA_FILE.read_text(encoding="utf-8")
    statements = []
    for raw in text.split(";"):
        lines = [ln for ln in raw.splitlines() if not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            statements.append(stmt)
    return statements
