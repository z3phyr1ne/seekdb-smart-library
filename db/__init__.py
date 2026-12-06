"""数据层入口：根据 .env 的 BUSINESS_DB 选择后端并缓存。

- BUSINESS_DB=seekdb：业务表存 seekdb（MySQL 协议 SQL），与向量检索同引擎（验收默认）；
- BUSINESS_DB=sqlite ：业务表存 SQLite（Windows 开发调试 / 应急兜底）。
- 未显式配置 sqlite 时，若环境缺少 pylibseekdb（如 Windows），自动回退 SQLite。
"""

import os
from pathlib import Path

from dotenv import load_dotenv

from .base import BusinessDB, BusinessError  # noqa: F401  供上层统一导入

load_dotenv()

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_db: BusinessDB | None = None


def _sqlite_backend() -> "SqliteBackend":
    from .sqlite_backend import SqliteBackend

    db_file = os.getenv("SQLITE_FILE") or "./data/library.db"
    if not Path(db_file).is_absolute():
        db_file = str(_PROJECT_ROOT / db_file)
    return SqliteBackend(db_file)


def _seekdb_backend() -> "SeekdbBackend":
    from .seekdb_backend import SeekdbBackend

    db_dir = os.getenv("SEEKDB_DIR") or "./data/seekdb"
    if not Path(db_dir).is_absolute():
        db_dir = str(_PROJECT_ROOT / db_dir)
    return SeekdbBackend(db_dir, os.getenv("SEEKDB_DB") or "library")


def get_db() -> BusinessDB:
    """返回全局唯一的业务数据库后端实例（seekdb 或 sqlite）。"""
    global _db
    if _db is None:
        backend = (os.getenv("BUSINESS_DB") or "seekdb").strip().lower()
        if backend == "sqlite":
            _db = _sqlite_backend()
        else:
            try:
                import pylibseekdb  # noqa: F401  嵌入式引擎仅 Linux/macOS 可用
            except ModuleNotFoundError:
                print("⚠️  当前环境无 pylibseekdb（嵌入式 seekdb 仅支持 Linux/macOS）。")
                print("    自动回退到 SQLite 开发模式；验收请在 Linux 虚拟机中运行。")
                _db = _sqlite_backend()
            else:
                _db = _seekdb_backend()
    return _db


def backend_name() -> str:
    return get_db().__class__.__name__
