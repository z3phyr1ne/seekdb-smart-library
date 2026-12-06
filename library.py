"""业务逻辑层：图书/读者管理、借还书事务、统计。

所有借还书操作都在数据库事务中完成（见 db/base.py 的 transaction()）：
任一步失败（库存不足、超限、重复借阅、重复归还等）抛出 BusinessError，
事务回滚，数据库状态保持一致。

注意：所有 SQL 使用 %s 占位符（MySQL/pymysql 风格），SQLite 后端负责转换。
"""

from datetime import date, timedelta

from db import get_db
from db.base import BusinessError

BORROW_DAYS = 30     # 借期 30 天
MAX_RENEW = 1        # 最多续借 1 次


def _today() -> str:
    return date.today().isoformat()


def _as_date(value) -> date:
    """统一日期类型：SQLite 返回字符串，pymysql(MySQL) 返回 date 对象。"""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


# ==================== 类别 ====================

def list_categories() -> list[dict]:
    return get_db().query("SELECT * FROM category ORDER BY category_id")


# ==================== 图书 ====================

def list_books(q: str | None = None, category_id: int | None = None,
               only_available: bool = False) -> list[dict]:
    """条件查询图书：按书名/作者模糊、类别、可借状态。"""
    db = get_db()
    sql = "SELECT b.*, c.name AS category_name FROM book b JOIN category c ON b.category_id = c.category_id WHERE 1=1"
    params: list = []
    if q:
        sql += " AND (b.title LIKE %s OR b.author LIKE %s)"
        params += [f"%{q}%", f"%{q}%"]
    if category_id:
        sql += " AND b.category_id = %s"
        params.append(category_id)
    if only_available:
        sql += " AND b.available > 0"
    sql += " ORDER BY b.book_id DESC"
    return db.query(sql, tuple(params))


def get_book(book_id: int) -> dict | None:
    return get_db().query_one(
        "SELECT b.*, c.name AS category_name FROM book b "
        "JOIN category c ON b.category_id = c.category_id WHERE b.book_id = %s",
        (book_id,),
    )


def create_book(form: dict) -> int:
    """新增图书：写业务表后同步向量索引（保证检索数据一致）。"""
    db = get_db()
    book_id = db.insert(
        "INSERT INTO book (title, author, category_id, intro, price, total, available) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            form["title"].strip(),
            form["author"].strip(),
            int(form["category_id"]),
            form["intro"].strip(),
            float(form["price"] or 0),
            int(form["total"]),
            int(form["total"]),  # 新书可借数量 = 馆藏总量
        ),
    )
    # 同步向量索引（seekdb 环境生效；SQLite 开发模式下自动跳过）
    import search_service
    search_service.sync_book(book_id)
    return book_id


def update_book(book_id: int, form: dict) -> None:
    db = get_db()
    old = db.query_one("SELECT total, available FROM book WHERE book_id = %s", (book_id,))
    if not old:
        raise BusinessError("图书不存在")
    new_total = int(form["total"])
    # 馆藏总量变化时同步调整可借数量，保证 available 恒在 [0, total] 内
    new_available = old["available"] + (new_total - old["total"])
    if new_available < 0:
        raise BusinessError(f"新馆藏总量 {new_total} 小于当前借出数量，无法减少")
    db.execute(
        "UPDATE book SET title=%s, author=%s, category_id=%s, intro=%s, price=%s, "
        "total=%s, available=%s WHERE book_id=%s",
        (
            form["title"].strip(),
            form["author"].strip(),
            int(form["category_id"]),
            form["intro"].strip(),
            float(form["price"] or 0),
            new_total,
            new_available,
            book_id,
        ),
    )
    import search_service
    search_service.sync_book(book_id)


def delete_book(book_id: int) -> None:
    """删除图书：存在未归还借阅记录时禁止删除（外键约束 + 显式校验）。"""
    db = get_db()
    active = db.query_one(
        "SELECT COUNT(*) AS cnt FROM borrow_record WHERE book_id=%s AND return_date IS NULL",
        (book_id,),
    )
    if active and active["cnt"] > 0:
        raise BusinessError("该书存在未归还的借阅记录，不能删除")
    db.execute("DELETE FROM book WHERE book_id = %s", (book_id,))
    import search_service
    search_service.delete_book(book_id)


# ==================== 读者 ====================

def list_readers() -> list[dict]:
    return get_db().query(
        "SELECT r.*, u.username, u.user_id, "
        "(SELECT COUNT(*) FROM borrow_record br "
        "  WHERE br.reader_id = r.reader_id AND br.return_date IS NULL) AS active_borrows "
        "FROM reader r LEFT JOIN user u ON u.reader_id = r.reader_id ORDER BY r.reader_id"
    )


def get_reader(reader_id: int) -> dict | None:
    return get_db().query_one("SELECT * FROM reader WHERE reader_id = %s", (reader_id,))


def create_reader(form: dict) -> None:
    """新增读者并创建登录账号（读者角色）。"""
    from werkzeug.security import generate_password_hash

    db = get_db()
    username = form["username"].strip()
    if db.query_one("SELECT 1 FROM user WHERE username = %s", (username,)):
        raise BusinessError(f"用户名 {username} 已存在")
    reader_id = db.insert(
        "INSERT INTO reader (name, phone, email, max_borrow, join_date) VALUES (%s, %s, %s, %s, %s)",
        (
            form["name"].strip(),
            form["phone"].strip(),
            form["email"].strip(),
            int(form["max_borrow"] or 3),
            _today(),
        ),
    )
    db.execute(
        "INSERT INTO user (username, password_hash, role, reader_id) VALUES (%s, %s, 'reader', %s)",
        (username, generate_password_hash(form["password"] or "123456"), reader_id),
    )


def update_reader(reader_id: int, form: dict) -> None:
    get_db().execute(
        "UPDATE reader SET name=%s, phone=%s, email=%s, max_borrow=%s WHERE reader_id=%s",
        (
            form["name"].strip(),
            form["phone"].strip(),
            form["email"].strip(),
            int(form["max_borrow"] or 3),
            reader_id,
        ),
    )


# ==================== 借书 / 还书 / 续借（事务核心） ====================

def borrow_book(reader_id: int, book_id: int) -> None:
    """借书：校验库存/超限/重复 → 扣库存 → 写记录，同一事务内完成。"""
    db = get_db()
    with db.transaction() as tx:
        book = tx.query_one("SELECT * FROM book WHERE book_id = %s", (book_id,))
        if not book:
            raise BusinessError("图书不存在")

        reader = tx.query_one("SELECT * FROM reader WHERE reader_id = %s", (reader_id,))
        if not reader:
            raise BusinessError("读者不存在")

        if book["available"] <= 0:
            raise BusinessError(f"库存不足：《{book['title']}》已全部借出")

        active = tx.query_one(
            "SELECT COUNT(*) AS cnt FROM borrow_record WHERE reader_id=%s AND return_date IS NULL",
            (reader_id,),
        )
        if active["cnt"] >= reader["max_borrow"]:
            raise BusinessError(f"借阅数量超限：您最多同时借 {reader['max_borrow']} 本，当前已有 {active['cnt']} 本未还")

        dup = tx.query_one(
            "SELECT COUNT(*) AS cnt FROM borrow_record "
            "WHERE reader_id=%s AND book_id=%s AND return_date IS NULL",
            (reader_id, book_id),
        )
        if dup["cnt"] > 0:
            raise BusinessError("重复借阅：您已借阅这本书且尚未归还")

        # WHERE available > 0：并发/异常情况下防止库存变负（CHECK 约束兜底）
        affected = tx.execute(
            "UPDATE book SET available = available - 1 WHERE book_id = %s AND available > 0",
            (book_id,),
        )
        if affected != 1:
            raise BusinessError("库存不足")

        due = (date.today() + timedelta(days=BORROW_DAYS)).isoformat()
        tx.execute(
            "INSERT INTO borrow_record (book_id, reader_id, borrow_date, due_date) "
            "VALUES (%s, %s, %s, %s)",
            (book_id, reader_id, _today(), due),
        )


def return_book(record_id: int, reader_id: int | None = None) -> None:
    """还书：写归还日期 + 恢复库存，同一事务。重复归还/记录不存在报错。"""
    db = get_db()
    with db.transaction() as tx:
        rec = tx.query_one("SELECT * FROM borrow_record WHERE record_id = %s", (record_id,))
        if not rec:
            raise BusinessError("借阅记录不存在")
        if reader_id is not None and rec["reader_id"] != reader_id:
            raise BusinessError("无权操作他人的借阅记录")
        if rec["return_date"]:
            raise BusinessError("重复归还：该记录已归还，请勿重复操作")

        tx.execute(
            "UPDATE borrow_record SET return_date = %s WHERE record_id = %s",
            (_today(), record_id),
        )
        tx.execute(
            "UPDATE book SET available = available + 1 "
            "WHERE book_id = %s AND available < total",
            (rec["book_id"],),
        )


def renew_book(record_id: int, reader_id: int | None = None) -> None:
    """续借：未归还且未逾期且次数未超限时，应还日期顺延 30 天。"""
    db = get_db()
    with db.transaction() as tx:
        rec = tx.query_one("SELECT * FROM borrow_record WHERE record_id = %s", (record_id,))
        if not rec:
            raise BusinessError("借阅记录不存在")
        if reader_id is not None and rec["reader_id"] != reader_id:
            raise BusinessError("无权操作他人的借阅记录")
        if rec["return_date"]:
            raise BusinessError("该书已归还，不能续借")
        if _as_date(rec["due_date"]) < date.today():
            raise BusinessError("该书已逾期，请先归还后再借")
        if rec["renew_count"] >= MAX_RENEW:
            raise BusinessError(f"续借次数超限：每本书最多续借 {MAX_RENEW} 次")

        new_due = (_as_date(rec["due_date"]) + timedelta(days=BORROW_DAYS)).isoformat()
        tx.execute(
            "UPDATE borrow_record SET due_date = %s, renew_count = renew_count + 1 "
            "WHERE record_id = %s",
            (new_due, record_id),
        )


# ==================== 借阅记录查询 ====================

def list_borrow_records() -> list[dict]:
    """管理员视图：全部借阅记录（多表 JOIN）。"""
    return get_db().query(
        "SELECT br.*, b.title AS book_title, r.name AS reader_name "
        "FROM borrow_record br "
        "JOIN book b   ON br.book_id   = b.book_id "
        "JOIN reader r ON br.reader_id = r.reader_id "
        "ORDER BY br.return_date IS NULL DESC, br.record_id DESC"
    )


def list_reader_borrows(reader_id: int) -> list[dict]:
    """读者视图：自己的借阅记录。"""
    return get_db().query(
        "SELECT br.*, b.title AS book_title "
        "FROM borrow_record br JOIN book b ON br.book_id = b.book_id "
        "WHERE br.reader_id = %s ORDER BY br.record_id DESC",
        (reader_id,),
    )


def overdue_days(rec: dict) -> int | None:
    """计算逾期天数：未归还且已过应还日期。"""
    if rec.get("return_date"):
        return None
    days = (date.today() - _as_date(rec["due_date"])).days
    return days if days > 0 else 0


# ==================== 统计 ====================

def get_stats() -> dict:
    db = get_db()
    counts = db.query_one(
        "SELECT (SELECT COUNT(*) FROM book) AS books, "
        "(SELECT COUNT(*) FROM reader) AS readers, "
        "(SELECT COUNT(*) FROM borrow_record WHERE return_date IS NULL) AS active_borrows"
    )
    hot_books = db.query(
        "SELECT b.title, b.author, c.name AS category_name, COUNT(br.record_id) AS borrow_times "
        "FROM borrow_record br JOIN book b ON br.book_id = b.book_id "
        "JOIN category c ON b.category_id = c.category_id "
        "GROUP BY b.book_id, b.title, b.author, c.name "
        "ORDER BY borrow_times DESC LIMIT 5"
    )
    category_stats = db.query(
        "SELECT c.name AS category, COUNT(br.record_id) AS borrow_times "
        "FROM borrow_record br JOIN book b ON br.book_id = b.book_id "
        "JOIN category c ON b.category_id = c.category_id "
        "GROUP BY c.category_id, c.name ORDER BY borrow_times DESC"
    )
    overdue_rows = db.query(
        "SELECT br.*, b.title AS book_title, r.name AS reader_name "
        "FROM borrow_record br JOIN book b ON br.book_id = b.book_id "
        "JOIN reader r ON br.reader_id = r.reader_id "
        "WHERE br.return_date IS NULL AND br.due_date < %s "
        "ORDER BY br.due_date",
        (_today(),),
    )
    for row in overdue_rows:
        row["overdue_days"] = overdue_days(row)
    return {
        "counts": counts,
        "hot_books": hot_books,
        "category_stats": category_stats,
        "overdue": overdue_rows,
    }
