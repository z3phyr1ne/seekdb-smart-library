"""数据层公共定义：业务异常与后端接口。

两种后端实现同一接口（见 db/seekdb_backend.py 与 db/sqlite_backend.py）：
- SeekDB 后端：通过嵌入式 seekdb 实例暴露的 MySQL 端点执行 SQL（课程推荐方式）；
- SQLite 后端：Windows 开发调试与应急兜底。

上层业务代码只依赖本模块定义的接口，不关心具体后端。
"""

from contextlib import AbstractContextManager
from typing import Protocol, Any


class BusinessError(Exception):
    """业务异常：消息面向最终用户展示（库存不足、重复借阅等）。"""


class BusinessDB(Protocol):
    """业务数据库访问接口。"""

    def execute(self, sql: str, params: tuple = ()) -> int:
        """执行写 SQL，返回影响行数。"""
        ...

    def insert(self, sql: str, params: tuple = ()) -> int:
        """执行 INSERT，返回自增主键（lastrowid）。"""
        ...

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        """执行查询 SQL，返回字典行列表。"""
        ...

    def query_one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        """查询单行。"""
        ...

    def transaction(self) -> AbstractContextManager:
        """事务上下文管理器：正常退出提交，异常退出回滚。"""
        ...

    def init_db(self) -> None:
        """首次运行时创建数据库与表结构。"""
        ...
