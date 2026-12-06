"""题目一：智能图书馆管理系统 —— Flask 入口。

启动：uv run python app.py     （浏览器访问 http://localhost:5000）
首次启动会自动建表并灌入测试数据（空库时）。

权限模型（服务端强制，非仅前端）：
- admin（管理员）：管理图书、读者与全部借阅业务；
- reader（普通读者）：查询公开图书、智能找书、借/还/续借自己的书、查看自己的借阅记录。
"""

import os
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

load_dotenv()

import library  # noqa: E402
import search_service  # noqa: E402
from db import backend_name, get_db  # noqa: E402
from db.base import BusinessError  # noqa: E402

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-key-change-me")


# ==================== 认证与权限 ====================

def current_user() -> dict | None:
    if "user_id" not in session:
        return None
    return get_db().query_one("SELECT * FROM user WHERE user_id = %s", (session["user_id"],))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("请先登录", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("请先登录", "warning")
            return redirect(url_for("login", next=request.path))
        if user["role"] != "admin":
            flash("无权限：该操作仅限管理员", "danger")
            return redirect(url_for("books"))
        return view(*args, **kwargs)
    return wrapped


def run_action(fn, success_msg: str, redirect_to: str | None = None):
    """统一执行写操作：业务异常友好提示，系统异常兜底提示。

    重定向目标优先级：表单 _next（原页面）> 显式 redirect_to > 图书列表。
    """
    try:
        fn()
        if success_msg:
            flash(success_msg, "success")
    except BusinessError as exc:
        flash(str(exc), "danger")
    except Exception as exc:  # noqa: BLE001 —— 兜底提示，避免 500
        flash(f"系统错误：{exc}", "danger")
    target = request.form.get("_next") or redirect_to or url_for("books")
    if not target.startswith("/"):
        target = url_for("books")
    return redirect(target)


# ==================== 登录 ====================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().query_one("SELECT * FROM user WHERE username = %s", (username,))
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["user_id"]
            flash(f"欢迎，{user['role'] == 'admin' and '管理员' or '读者'} {username}！", "success")
            nxt = request.args.get("next") or url_for("books")
            return redirect(nxt if nxt.startswith("/") else url_for("books"))
        flash("用户名或密码错误", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录", "success")
    return redirect(url_for("books"))


# ==================== 图书 ====================

@app.route("/")
def index():
    return redirect(url_for("books"))


@app.route("/books")
def books():
    q = request.args.get("q", "").strip() or None
    category_id = request.args.get("category_id", type=int)
    only_available = request.args.get("only_available") == "1"
    return render_template(
        "books.html",
        books=library.list_books(q=q, category_id=category_id, only_available=only_available),
        categories=library.list_categories(),
        q=q,
        category_id=category_id,
        only_available=only_available,
    )


@app.route("/books/new", methods=["GET", "POST"])
@admin_required
def book_new():
    if request.method == "POST":
        def _create():
            library.create_book(request.form)
        return run_action(_create, "图书新增成功", url_for("books"))
    return render_template("book_edit.html", book=None, categories=library.list_categories())


@app.route("/books/<int:book_id>")
def book_detail(book_id: int):
    book = library.get_book(book_id)
    if not book:
        flash("图书不存在", "danger")
        return redirect(url_for("books"))
    return render_template(
        "book_detail.html",
        book=book,
        similar=search_service.similar_books(book_id),
    )


@app.route("/books/<int:book_id>/edit", methods=["GET", "POST"])
@admin_required
def book_edit(book_id: int):
    book = library.get_book(book_id)
    if not book:
        flash("图书不存在", "danger")
        return redirect(url_for("books"))
    if request.method == "POST":
        def _update():
            library.update_book(book_id, request.form)
        return run_action(_update, "图书修改成功", url_for("books"))
    return render_template("book_edit.html", book=book, categories=library.list_categories())


@app.route("/books/<int:book_id>/delete", methods=["POST"])
@admin_required
def book_delete(book_id: int):
    return run_action(lambda: library.delete_book(book_id), "图书删除成功", url_for("books"))


# ==================== 智能找书 ====================

@app.route("/smart")
def smart():
    q = request.args.get("q", "").strip() or None
    category = request.args.get("category") or None
    only_available = request.args.get("only_available") == "1"
    results, mode = ([], None)
    if q:
        results, mode = search_service.search_books(
            q, top_k=10, category=category, only_available=only_available
        )
    return render_template(
        "smart.html",
        q=q or "",
        category=category,
        only_available=only_available,
        results=results,
        mode=mode,
        categories=library.list_categories(),
        vector_ok=search_service.vector_available(),
        vector_error=search_service.vector_error_message(),
    )


@app.route("/smart/rebuild", methods=["POST"])
@admin_required
def smart_rebuild():
    def _rebuild():
        n = search_service.rebuild_index()
        if n == 0:
            raise BusinessError("向量索引重建失败或暂无图书数据")
        flash(f"向量索引重建完成：共索引 {n} 本图书", "success")
    return run_action(_rebuild, "", url_for("smart"))


# ==================== 借还书 ====================

def _current_reader_id() -> int | None:
    user = current_user()
    if not user:
        return None
    if user["role"] == "reader":
        return user["reader_id"]
    return None  # 管理员走 /borrows 代办


@app.route("/borrow/<int:book_id>", methods=["POST"])
@login_required
def borrow(book_id: int):
    reader_id = _current_reader_id()
    if reader_id is None:
        flash("读者账号才能自助借书；管理员可在「借阅管理」代办", "warning")
        return redirect(url_for("book_detail", book_id=book_id))
    return run_action(
        lambda: library.borrow_book(reader_id, book_id),
        "借书成功，借期 30 天",
        url_for("book_detail", book_id=book_id),
    )


@app.route("/return/<int:record_id>", methods=["POST"])
@login_required
def return_record(record_id: int):
    user = current_user()
    reader_id = user["reader_id"] if user["role"] == "reader" else None
    return run_action(
        lambda: library.return_book(record_id, reader_id=reader_id),
        "还书成功",
        url_for("my_borrows") if user["role"] == "reader" else url_for("borrows"),
    )


@app.route("/renew/<int:record_id>", methods=["POST"])
@login_required
def renew_record(record_id: int):
    user = current_user()
    reader_id = user["reader_id"] if user["role"] == "reader" else None
    return run_action(
        lambda: library.renew_book(record_id, reader_id=reader_id),
        "续借成功，应还日期顺延 30 天",
        url_for("my_borrows") if user["role"] == "reader" else url_for("borrows"),
    )


@app.route("/borrows")
@admin_required
def borrows():
    return render_template(
        "borrows.html",
        records=library.list_borrow_records(),
        readers=library.list_readers(),
        books=library.list_books(only_available=True),
    )


@app.route("/borrows/create", methods=["POST"])
@admin_required
def borrows_create():
    def _create():
        reader_id = request.form.get("reader_id", type=int)
        book_id = request.form.get("book_id", type=int)
        if not reader_id or not book_id:
            raise BusinessError("请选择读者与图书")
        library.borrow_book(reader_id, book_id)
    return run_action(_create, "代办借书成功", "borrows")


@app.route("/my_borrows")
@login_required
def my_borrows():
    user = current_user()
    if user["role"] == "admin":
        return redirect(url_for("borrows"))
    return render_template("my_borrows.html", records=library.list_reader_borrows(user["reader_id"]))


# ==================== 读者管理 ====================

@app.route("/readers")
@admin_required
def readers():
    return render_template("readers.html", readers=library.list_readers())


@app.route("/readers/new", methods=["GET", "POST"])
@admin_required
def reader_new():
    if request.method == "POST":
        return run_action(lambda: library.create_reader(request.form), "读者新增成功", "readers")
    return render_template("reader_edit.html", reader=None)


@app.route("/readers/<int:reader_id>/edit", methods=["GET", "POST"])
@admin_required
def reader_edit(reader_id: int):
    reader = library.get_reader(reader_id)
    if not reader:
        flash("读者不存在", "danger")
        return redirect(url_for("readers"))
    if request.method == "POST":
        return run_action(lambda: library.update_reader(reader_id, request.form), "读者修改成功", "readers")
    return render_template("reader_edit.html", reader=reader)


# ==================== 统计 ====================

@app.route("/stats")
@admin_required
def stats():
    return render_template("stats.html", stats=library.get_stats())


@app.errorhandler(404)
def not_found(_e):
    flash("页面不存在", "warning")
    return redirect(url_for("books"))


# ==================== 模板全局变量 ====================

@app.context_processor
def inject_globals():
    return {
        "user": current_user(),
        "backend": backend_name(),
        "vector_ok": search_service.vector_available(),
        "overdue_days": library.overdue_days,
    }


# ==================== 启动 ====================

if __name__ == "__main__":
    # 首次启动：建表 + 空库灌入测试数据（幂等）
    get_db().init_db()
    from seed_data import seed
    seed()
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
