"""系统自测脚本：用 Flask test client 走查全部核心流程（SQLite 开发模式）。

用法：uv run python selftest.py
覆盖：初始化、登录、权限控制、借书/还书/续借事务与异常、
图书/读者管理、统计、智能找书（SQLite 下自动降级为关键词检索）。
"""

import os
import sys

# 强制 SQLite 后端，保证 Windows / 无 seekdb 环境下可运行
os.environ["BUSINESS_DB"] = "sqlite"
os.environ["SQLITE_FILE"] = "./data/selftest.db"

from app import app  # noqa: E402
from db import get_db  # noqa: E402

PASSED = 0
FAILED = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  ✅ {name}")
    else:
        FAILED += 1
        print(f"  ❌ {name}  {detail}")


def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password},
                       follow_redirects=True)


def main():
    # 初始化数据库 + 种子数据
    get_db().init_db()
    from seed_data import seed
    seed(force=True)

    client = app.test_client()

    print("== 1. 登录与权限 ==")
    r = login(client, "zhangsan", "123456")
    check("读者登录成功", "欢迎" in r.get_data(as_text=True))
    r = login(client, "admin", "admin123")
    check("管理员登录成功", "欢迎" in r.get_data(as_text=True))

    # 管理员访问管理页
    for path in ("/readers", "/borrows", "/stats"):
        r = client.get(path)
        check(f"管理员可访问 {path}", r.status_code == 200)

    # 管理员增改删图书
    r = client.post("/books/new", data={
        "title": "自测图书", "author": "测试作者", "category_id": 1,
        "intro": "一本用于系统自测的数据库图书。", "price": "10", "total": "2",
    }, follow_redirects=True)
    check("管理员新增图书", "自测图书" in r.get_data(as_text=True))
    new_book_id = get_db().query_one("SELECT book_id FROM book WHERE title='自测图书'")["book_id"]
    r = client.post(f"/books/{new_book_id}/edit", data={
        "title": "自测图书改", "author": "测试作者", "category_id": 1,
        "intro": "修改后的简介。", "price": "12", "total": "2",
    }, follow_redirects=True)
    check("管理员修改图书", "自测图书改" in r.get_data(as_text=True))

    # 切换读者：借书
    login(client, "zhangsan", "123456")
    r = client.get(f"/books/{new_book_id}")
    check("读者查看图书详情", r.status_code == 200)

    r = client.post(f"/borrow/{new_book_id}", follow_redirects=True)
    check("读者借书成功", "借书成功" in r.get_data(as_text=True))

    r = client.post(f"/borrow/{new_book_id}", follow_redirects=True)
    check("重复借阅被拒绝", "重复借阅" in r.get_data(as_text=True))

    # 借阅超限：zhangsan max_borrow=3，已有 1 本在借 + 自测图书 = 2 本，再借 2 本 → 第 4 本超限
    from db import get_db as _db
    db = _db()
    avail = db.query("SELECT book_id FROM book WHERE available > 0 AND title <> '自测图书改' LIMIT 10")
    borrow_ok = 0
    for row in avail:
        r = client.post(f"/borrow/{row['book_id']}", follow_redirects=True)
        if "借书成功" in r.get_data(as_text=True):
            borrow_ok += 1
        if "借阅数量超限" in r.get_data(as_text=True):
            break
    check("借阅数量超限被拒绝", "借阅数量超限" in r.get_data(as_text=True),
          f"(实际成功 {borrow_ok} 本后触发)")

    # 还书 + 重复归还
    rec = db.query_one("SELECT record_id FROM borrow_record WHERE book_id=%s AND return_date IS NULL", (new_book_id,))
    r = client.post(f"/return/{rec['record_id']}", follow_redirects=True)
    check("读者还书成功", "还书成功" in r.get_data(as_text=True))
    r = client.post(f"/return/{rec['record_id']}", follow_redirects=True)
    check("重复归还被拒绝", "重复归还" in r.get_data(as_text=True))

    # 续借与逾期（按用户名查实际 reader_id，避免依赖自增起始值）
    zhangsan_id = db.query_one("SELECT reader_id FROM user WHERE username='zhangsan'")["reader_id"]
    lisi_id = db.query_one("SELECT reader_id FROM user WHERE username='lisi'")["reader_id"]
    wangwu_id = db.query_one("SELECT reader_id FROM user WHERE username='wangwu'")["reader_id"]

    rec2 = db.query_one(
        "SELECT record_id FROM borrow_record WHERE reader_id=%s AND return_date IS NULL LIMIT 1",
        (zhangsan_id,))
    r = client.post(f"/renew/{rec2['record_id']}", follow_redirects=True)
    check("正常续借成功", "续借成功" in r.get_data(as_text=True))
    r = client.post(f"/renew/{rec2['record_id']}", follow_redirects=True)
    check("续借次数超限被拒绝", "续借次数超限" in r.get_data(as_text=True))

    login(client, "lisi", "123456")
    overdue = db.query_one(
        "SELECT record_id FROM borrow_record WHERE reader_id=%s AND return_date IS NULL "
        "AND due_date < DATE('now') LIMIT 1",
        (lisi_id,))
    r = client.post(f"/renew/{overdue['record_id']}", follow_redirects=True)
    check("逾期图书续借被拒绝", "已逾期" in r.get_data(as_text=True))

    # 读者权限隔离（拦截后重定向到图书列表并提示无权限）
    r = client.get("/readers", follow_redirects=True)
    check("读者访问读者管理被拦截", "无权限" in r.get_data(as_text=True))
    r = client.post("/books/new", data={}, follow_redirects=True)
    check("读者新增图书被拦截", "无权限" in r.get_data(as_text=True))

    # 读者借书按钮在库存不足时禁用（借完的书）
    zero = db.query_one("SELECT book_id FROM book WHERE available=0 LIMIT 1")
    if zero:
        r = client.get("/books")
        check("图书列表正常渲染", r.status_code == 200)

    print("== 2. 管理员代办与统计 ==")
    login(client, "admin", "admin123")
    r = client.post("/borrows/create", data={"reader_id": wangwu_id, "book_id": new_book_id},
                    follow_redirects=True)
    check("管理员代办借书", "代办借书成功" in r.get_data(as_text=True))

    r = client.get("/stats")
    body = r.get_data(as_text=True)
    check("统计页渲染", r.status_code == 200 and "热门图书" in body and "逾期" in body)

    print("== 3. 智能找书（SQLite 降级为关键词检索） ==")
    r = client.get("/smart?q=人工智能")
    body = r.get_data(as_text=True)
    check("智能找书关键词检索", r.status_code == 200 and "检索结果" in body)

    r = client.get("/smart?q=不存在的内容xyz")
    check("无结果提示", "没有找到相关图书" in r.get_data(as_text=True))

    print("== 4. 删除保护 ==")
    login(client, "admin", "admin123")
    r = client.post(f"/books/{new_book_id}/delete", follow_redirects=True)
    check("有未还记录时删除被拒绝", "不能删除" in r.get_data(as_text=True))

    print(f"\n结果：通过 {PASSED}，失败 {FAILED}")
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
