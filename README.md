# 题目一：基于 SeekDB 的智能图书馆管理系统

数据库系统阶段三综合应用。传统图书借阅业务（SQL + 事务 + 权限）之上，
扩展 SeekDB 向量检索实现「智能找书」（自然语言语义检索 + 结构化过滤 + 相似图书推荐）。

## 运行环境

- **Linux（glibc ≥ 2.28）或 macOS**：嵌入式 seekdb 支持这两种系统；
  Windows 下自动回退到 SQLite 开发模式（页面顶部有提示徽标），完整验收请在 Linux 虚拟机运行。
- Python 3.11+（uv 自动管理）。

## 快速开始（Linux 虚拟机）

```bash
# 1. 配置（默认 BUSINESS_DB=seekdb，无需修改即可验收）
cp .env.example .env

# 2. 安装依赖
uv sync

# 3. 启动（首次自动建库建表 + 灌入测试数据）
uv run python app.py

# 4. 浏览器访问 http://localhost:5000
```

演示账号：管理员 `admin / admin123`；读者 `zhangsan / 123456`、`lisi / 123456`、`wangwu / 123456`。

首次「智能找书」会下载中文 embedding 模型（约 400MB，缓存于 `~/.cache/pyseekdb/`，之后离线可用）。

## 系统功能

| 模块 | 功能 | 角色 |
|------|------|------|
| 登录与权限 | 会话登录；管理员与读者两类角色，服务端强制校验（非仅前端隐藏按钮） | 全部 |
| 图书管理 | 录入/修改/删除/条件查询（书名、作者、类别、可借状态） | 管理员 |
| 读者管理 | 读者档案维护、借阅资格（最大借阅数）、注册登录账号 | 管理员 |
| 借阅业务 | 借书 / 还书 / 续借；管理员可代办借书、管理全部记录 | 读者自助 + 管理员 |
| 综合查询统计 | 热门图书 Top5、各类别借阅量、逾期统计、在借数量 | 管理员 |
| 智能找书 | 自然语言语义检索（SeekDB 向量）+ 类别/可借过滤 + 相似图书推荐 | 全部 |
| 异常管理 | 库存不足、重复借阅、借阅超限、逾期续借拦截、重复归还、删除保护等，事务保证一致性 | 全部 |

## 架构

```
Flask 应用（templates + library.py 业务层）
   ├── 业务数据：seekdb SQL（嵌入式实例的 MySQL 端点，pymysql 执行）
   │     表：category / book / reader / borrow_record / user（schema.sql）
   └── 智能检索：pyseekdb Collection API（自动 embedding + 向量索引）
         集合 book_embeddings 与业务表 book 通过 book_id 一一关联
         图书增删改时同步 upsert/delete 向量记录（search_service.py）
```

- **数据关联**：向量集合每条记录 `id = "book_{book_id}"`，metadata 存 `book_id`、`category`；
  检索命中后按 `book_id` 回查业务表取权威数据（馆藏/可借/价格）。
- **数据同步**：`library.create_book / update_book / delete_book` 内调用
  `search_service.sync_book / delete_book`；管理员可在「智能找书」页一键全量重建索引。
- **兜底**：无 seekdb 引擎时智能找书自动降级为 SQL 关键词检索，业务功能不受影响。

## 目录结构

```
题目一-智能图书馆/
├── app.py               # Flask 路由、登录会话、服务端权限校验
├── library.py           # 业务逻辑：借还书事务、异常管理、统计
├── search_service.py    # 智能找书：语义检索 + 过滤 + 推荐 + 索引同步
├── engine.py            # seekdb 引擎单例（业务 SQL 与向量检索共享实例）
├── embedding_function_factory.py  # embedding 工厂（zh/default/api/local）
├── db/                  # 数据层：base（接口）+ seekdb_backend + sqlite_backend
├── schema.sql           # 建表 SQL（约束 + 索引）
├── queries.sql          # 关键业务查询（JOIN / 聚合 / 逾期 / 事务示例）
├── seed_data.py         # 测试数据（16 本书、3 读者、借阅记录）
├── selftest.py          # 全流程自测脚本（23 项断言）
├── templates/ + static/ # 页面与样式
└── 数据库设计文档.md      # 需求分析 / ER 图 / 关系模式 / 索引 / 事务
```

## 自测

```bash
uv run python selftest.py     # SQLite 模式下 23 项断言全通过
```

数据库设计细节见《数据库设计文档.md》。
