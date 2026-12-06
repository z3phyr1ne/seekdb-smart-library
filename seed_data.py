"""初始化测试数据：类别、图书（中文简介）、读者、用户与借阅记录。

用法：uv run python seed_data.py            # 空库时自动灌入
     uv run python seed_data.py --force    # 清空业务表后重新灌入
灌入后建议重建向量索引：在系统「智能找书」页点击管理员按钮，或调用
search_service.rebuild_index()。
"""

import sys
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from db import get_db
from db.base import BusinessError

# (标题, 作者, 类别, 简介, 价格, 馆藏总量)
BOOKS = [
    ("数据库系统概论", "王珊", "数据库",
     "关系数据库经典教材，系统讲解关系模型、SQL、关系规范化理论与数据库设计方法。", 39.5, 5),
    ("高性能MySQL", "巴伦·施瓦茨", "数据库",
     "讲解 MySQL 架构原理、索引优化、查询性能分析与复制、运维实践。", 99.0, 3),
    ("Redis设计与实现", "黄健宏", "数据库",
     "深入剖析 Redis 内部数据结构、持久化机制与实现原理。", 79.0, 4),
    ("人工智能：现代方法", "Stuart Russell", "人工智能",
     "人工智能领域经典教材，涵盖智能体、搜索、知识表示、推理与机器学习。", 128.0, 3),
    ("深度学习", "Ian Goodfellow", "人工智能",
     "深度学习权威著作，系统讲解神经网络、卷积网络、序列模型与生成模型。", 168.0, 2),
    ("智能时代", "吴军", "人工智能",
     "讨论大数据与人工智能如何重塑未来社会形态与产业格局。", 45.0, 5),
    ("我，机器人", "阿西莫夫", "科幻",
     "科幻短篇集，围绕机器人三定律探讨人工智能时代人与机器的关系。", 32.0, 4),
    ("银河帝国：基地", "阿西莫夫", "科幻",
     "银河帝国衰亡之际，心理史学家谢顿建立基地、保存文明火种的史诗巨著。", 58.0, 6),
    ("三体", "刘慈欣", "科幻",
     "人类与三体文明接触的故事，展开宇宙社会学与文明存亡的宏大博弈。", 45.0, 8),
    ("时间简史", "霍金", "科普",
     "从大爆炸到黑洞，介绍宇宙起源与时间本性的科普经典。", 45.0, 3),
    ("上帝掷骰子吗", "曹天元", "科普",
     "量子物理史话，讲述量子力学发展历程与科学家们的思想交锋。", 45.0, 4),
    ("算法导论", "Cormen 等", "计算机",
     "算法领域标准教材，涵盖排序、图算法、动态规划与 NP 完全性理论。", 128.0, 2),
    ("深入理解计算机系统", "Randal Bryant", "计算机",
     "CSAPP 经典教材，从程序员视角剖析计算机系统与程序运行机制。", 139.0, 2),
    ("Python编程：从入门到实践", "Eric Matthes", "编程",
     "Python 入门经典，以项目方式学习基础语法、数据分析与 Web 应用开发。", 89.0, 6),
    ("百年孤独", "加西亚·马尔克斯", "文学",
     "魔幻现实主义代表作，讲述布恩迪亚家族七代人的传奇故事。", 55.0, 3),
    ("平凡的世界", "路遥", "文学",
     "以孙少安、孙少平兄弟为中心，描写普通人在大时代中的奋斗历程。", 108.0, 4),
]

CATEGORIES = ["数据库", "人工智能", "编程", "计算机", "文学", "科幻", "科普"]

# (姓名, 手机, 邮箱, 最大借阅数, 用户名, 密码)
READERS = [
    ("张三", "13800000001", "zhangsan@example.com", 3, "zhangsan", "123456"),
    ("李四", "13800000002", "lisi@example.com", 5, "lisi", "123456"),
    ("王五", "13800000003", "wangwu@example.com", 3, "wangwu", "123456"),
]


def _d(delta: int) -> str:
    return (date.today() + timedelta(days=delta)).isoformat()


def seed(force: bool = False) -> None:
    db = get_db()
    db.init_db()

    if force:
        for table in ("borrow_record", "user", "book", "reader", "category"):
            try:
                db.execute(f"DELETE FROM {table}")
            except Exception:
                pass

    exists = db.query_one("SELECT COUNT(*) AS cnt FROM book")
    if exists and exists["cnt"] > 0:
        print(f"数据已存在（图书 {exists['cnt']} 本），跳过。如需重置请加 --force")
        return

    for i, name in enumerate(CATEGORIES, 1):
        db.execute("INSERT INTO category (category_id, name) VALUES (%s, %s)", (i, name))

    book_ids = []
    for title, author, cat, intro, price, total in BOOKS:
        cat_id = CATEGORIES.index(cat) + 1
        book_ids.append(
            db.insert(
                "INSERT INTO book (title, author, category_id, intro, price, total, available) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (title, author, cat_id, intro, price, total, total),
            )
        )

    # 读者与登录账号
    reader_ids = []
    for name, phone, email, max_borrow, username, password in READERS:
        reader_id = db.insert(
            "INSERT INTO reader (name, phone, email, max_borrow, join_date) VALUES (%s, %s, %s, %s, %s)",
            (name, phone, email, max_borrow, _d(0)),
        )
        reader_ids.append(reader_id)
        db.execute(
            "INSERT INTO user (username, password_hash, role, reader_id) VALUES (%s, %s, 'reader', %s)",
            (username, generate_password_hash(password), reader_id),
        )
    db.execute(
        "INSERT INTO user (username, password_hash, role, reader_id) VALUES (%s, %s, 'admin', NULL)",
        ("admin", generate_password_hash("admin123")),
    )

    # 借阅记录：制造统计效果（热门书、逾期、在借）。
    # 使用实际插入的 id（避免依赖自增起始值），保证 --force 重置后可重复执行。
    active_borrowed_books: set[int] = set()

    def borrow(book_idx, reader_idx, days_ago, due_after, returned=True, renew=0):
        book_id = book_ids[book_idx - 1]
        reader_id = reader_ids[reader_idx - 1]
        borrow_date = _d(-days_ago)
        due_date = _d(-days_ago + due_after)
        return_date = _d(-days_ago + due_after - 5) if returned else None
        db.execute(
            "INSERT INTO borrow_record (book_id, reader_id, borrow_date, due_date, return_date, renew_count) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (book_id, reader_id, borrow_date, due_date, return_date, renew),
        )
        if not returned:
            active_borrowed_books.add(book_id)

    # 热门书《三体》(第 9 本)：三次历史借阅
    borrow(9, 1, 90, 30)
    borrow(9, 2, 75, 30)
    borrow(9, 3, 60, 30)
    # 其他历史记录
    borrow(1, 1, 80, 30)
    borrow(4, 2, 70, 30)
    borrow(6, 3, 65, 30)
    borrow(8, 1, 50, 30)
    # 在借（未归还）
    borrow(2, 1, 20, 30, returned=False)          # 张三在借
    borrow(11, 2, 5, 30, returned=False)          # 李四在借
    borrow(10, 2, 45, 30, returned=False)         # 李四逾期 15 天
    borrow(16, 3, 8, 30, returned=False)          # 王五在借

    # 扣减相应可借数量（与在借记录保持一致）
    for book_id in active_borrowed_books:
        db.execute(
            "UPDATE book SET available = available - 1 WHERE book_id = %s",
            (book_id,),
        )

    print("✅ 测试数据初始化完成：")
    print(f"   类别 {len(CATEGORIES)}，图书 {len(BOOKS)} 本，读者 {len(READERS)} 人")
    print("   登录账号：admin/admin123（管理员）；zhangsan/123456、lisi/123456（读者）")


if __name__ == "__main__":
    seed(force="--force" in sys.argv)
