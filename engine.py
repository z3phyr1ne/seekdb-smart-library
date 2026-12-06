"""seekdb 引擎单例：业务 SQL 与向量检索共享同一个嵌入式实例。

设计要点：
- pyseekdb Client 是唯一负责打开嵌入式实例的组件（重复 open 会导致初始化冲突）；
- 业务 SQL 通过实例暴露的 MySQL 端点（connection_options()）用 pymysql 独立连接执行，
  与 Collection API 共用同一引擎、同一数据目录（SEEKDB_DIR）；
- 集合操作全部走 pyseekdb Collection API（自动 embedding、向量索引、混合检索）。

Windows 上没有 pylibseekdb（嵌入式引擎仅支持 Linux/macOS），ensure_engine()
会记录错误并返回 False，上层智能检索自动降级为关键词检索。
"""

import os
from pathlib import Path

_client = None          # pyseekdb Client 代理（集合操作）
_mysql_options = None   # 实例 MySQL 端点参数
_engine_error = None    # 初始化失败原因（如 Windows 无 pylibseekdb）

_ALLOWED_OPTION_KEYS = ("host", "port", "user", "password", "unix_socket")


def _resolve_path(raw: str) -> str:
    p = Path(raw)
    if not p.is_absolute():
        p = Path(__file__).resolve().parent / p
    return str(p)


def ensure_engine() -> bool:
    """启动嵌入式 seekdb 实例并准备业务数据库（幂等）。"""
    global _client, _mysql_options, _engine_error
    if _client is not None:
        return True
    if _engine_error is not None:
        return False

    try:
        from pyseekdb import Client

        db_dir = _resolve_path(os.getenv("SEEKDB_DIR") or "./data/seekdb")
        collection_db = os.getenv("SEEKDB_COLLECTION_DB") or "library"

        # 1. 用默认数据库 test 创建客户端（该库在嵌入式实例中默认存在）
        client = Client(path=db_dir, database="test")

        # 2. 触发底层连接，使实例启动（client._server 为 SeekdbEmbeddedClient，pyseekdb 1.4 内部结构）
        raw_conn = client._server.get_raw_connection()

        instance = client._server._instance
        if not hasattr(instance, "connection_options"):
            raise RuntimeError("当前 pylibseekdb 版本未提供 MySQL 端点，请使用 BUSINESS_DB=sqlite")
        _mysql_options = {
            k: v for k, v in instance.connection_options().items()
            if k in _ALLOWED_OPTION_KEYS
        }

        # 3. 通过独立连接创建业务数据库（MySQL 协议）
        import pymysql
        admin_conn = pymysql.connect(**_mysql_options, database=None, autocommit=True)
        try:
            with admin_conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{collection_db}` DEFAULT CHARACTER SET utf8mb4"
                )
        finally:
            admin_conn.close()

        # 4. 把集合操作的会话数据库切换到业务库（集合与业务表同库）
        raw_conn.select_db(collection_db)

        _client = client
        return True
    except Exception as exc:  # noqa: BLE001 —— 记录原因，让上层优雅降级
        _engine_error = exc
        return False


def engine_error() -> Exception | None:
    ensure_engine()
    return _engine_error


def mysql_options() -> dict:
    """业务 SQL 连接参数（必须先 ensure_engine() 成功）。"""
    if not ensure_engine():
        raise RuntimeError(f"seekdb 引擎不可用：{_engine_error}")
    return dict(_mysql_options)


def get_collection_client():
    """返回 pyseekdb Client（集合操作入口）。"""
    if not ensure_engine():
        raise RuntimeError(f"seekdb 引擎不可用：{_engine_error}")
    return _client
