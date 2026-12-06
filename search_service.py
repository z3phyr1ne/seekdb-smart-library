"""智能找书服务：语义检索 + 结构化过滤 + 相似图书推荐 + 向量索引维护。

数据关联设计（业务表 ↔ 向量集合）：
- 向量集合 book_embeddings 中的每条记录与业务表主键一一对应：
      id       = "book_{book_id}"
      document = “《书名》 作者：… 类别：… 简介：…”   ← 语义检索的文本
      metadata = {book_id, category}                    ← 结构化过滤与回查
- 检索命中后按 book_id 回查业务表（SQL）获取权威数据（馆藏、可借数、价格），
  保证“检索结果关联实际业务数据”，展示的永远是最新状态；
- 图书新增/修改/删除时由 library.py 调用 sync_book / delete_book 同步维护索引，
  满足“业务数据变更后合理维护检索数据”的要求；
- seekdb 引擎不可用（如 Windows 开发）时自动降级为 SQL 关键词检索（LIKE）。
"""

import os
from pathlib import Path

_collection = None
_collection_ready = False

_BOOK_DOC_SQL = (
    "SELECT b.*, c.name AS category_name FROM book b "
    "JOIN category c ON b.category_id = c.category_id WHERE b.book_id = %s"
)


def _collection_name() -> str:
    return os.getenv("BOOK_COLLECTION") or "book_embeddings"


def get_collection():
    """懒加载向量集合（seekdb 引擎成功启动时可用）。"""
    global _collection, _collection_ready
    if _collection_ready:
        return _collection

    import engine
    from embedding_function_factory import create_embedding_function

    if not engine.ensure_engine():
        _collection_ready = True
        return None

    client = engine.get_collection_client()
    _collection = client.get_or_create_collection(
        name=_collection_name(),
        embedding_function=create_embedding_function(),
    )
    _collection_ready = True
    return _collection


def vector_available() -> bool:
    return get_collection() is not None


def vector_error_message() -> str | None:
    import engine
    err = engine.engine_error()
    return str(err) if err else None


def _book_document(book: dict) -> str:
    """拼接语义检索文本：书名 + 作者 + 类别 + 简介。"""
    return (
        f"《{book['title']}》 作者：{book['author']}。"
        f"类别：{book['category_name']}。简介：{book.get('intro') or ''}"
    )


# ==================== 向量索引维护（与业务数据同步） ====================

def rebuild_index() -> int:
    """全量重建：删除旧集合 → 重新向量化全部图书 → 刷新索引。"""
    collection = get_collection()
    if collection is None:
        return 0

    import engine
    client = engine.get_collection_client()
    if client.has_collection(_collection_name()):
        client.delete_collection(_collection_name())
    global _collection, _collection_ready
    _collection, _collection_ready = None, False
    collection = get_collection()

    from db import get_db
    books = get_db().query(
        "SELECT b.*, c.name AS category_name FROM book b "
        "JOIN category c ON b.category_id = c.category_id"
    )
    if not books:
        return 0

    ids = [f"book_{b['book_id']}" for b in books]
    documents = [_book_document(b) for b in books]
    metadatas = [{"book_id": b["book_id"], "category": b["category_name"]} for b in books]
    collection.add(ids=ids, documents=documents, metadatas=metadatas)
    collection.refresh_index()
    return len(books)


def sync_book(book_id: int) -> None:
    """图书新增/修改后，同步（插入或更新）其向量记录。"""
    collection = get_collection()
    if collection is None:
        return
    from db import get_db
    book = get_db().query_one(_BOOK_DOC_SQL, (book_id,))
    if not book:
        return
    collection.upsert(
        ids=f"book_{book_id}",
        documents=_book_document(book),
        metadatas={"book_id": book["book_id"], "category": book["category_name"]},
    )


def delete_book(book_id: int) -> None:
    """图书删除后，同步删除其向量记录。"""
    collection = get_collection()
    if collection is None:
        return
    try:
        collection.delete(ids=[f"book_{book_id}"])
    except Exception:
        pass  # 记录本就不存在等情况，忽略


# ==================== 语义检索 ====================

def search_books(
    q: str,
    top_k: int = 5,
    category: str | None = None,
    only_available: bool = False,
) -> tuple[list[dict], str]:
    """智能找书：语义检索 + 类别过滤（向量侧）+ 可借过滤与权威展示（业务表侧）。

    返回 (结果列表, 检索方式说明)。结果项含 book 字段 + similarity + distance。
    """
    collection = get_collection()
    if collection is None:
        # 降级：SQL 关键词检索
        from library import list_books
        books = list_books(q=q)
        if category:
            books = [b for b in books if b["category_name"] == category]
        if only_available:
            books = [b for b in books if b["available"] > 0]
        for b in books:
            b["similarity"] = None
            b["distance"] = None
        return books[:top_k], "关键词检索（seekdb 引擎不可用，已降级）"

    # 1. 向量检索：类别过滤用 metadata 条件（字符串，安全）
    where = {"category": {"$eq": category}} if category else None
    results = collection.query(
        query_texts=[q],
        n_results=max(top_k * 2, 8),
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    ids = (results.get("ids") or [[]])[0]
    metadatas = (results.get("metadatas") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]
    if not ids:
        return [], "语义检索"

    book_ids = [m.get("book_id") for m in metadatas if m]

    # 2. 按 book_id 回查业务表，取权威数据（馆藏/价格/状态）
    from db import get_db
    db = get_db()
    placeholders = ",".join(["%s"] * len(book_ids))
    rows = db.query(
        f"SELECT b.*, c.name AS category_name FROM book b "
        f"JOIN category c ON b.category_id = c.category_id "
        f"WHERE b.book_id IN ({placeholders})",
        tuple(book_ids),
    )
    by_id = {r["book_id"]: r for r in rows}

    results_out = []
    for i, book_id in enumerate(book_ids):
        book = by_id.get(book_id)
        if not book:
            continue
        if only_available and book["available"] <= 0:
            continue  # 以业务表为准过滤可借状态（权威数据）
        results_out.append(
            {
                **book,
                "distance": float(distances[i]),
                "similarity": 1.0 / (1.0 + float(distances[i])),
            }
        )
    return results_out[:top_k], "语义检索（向量 + 结构化过滤）"


def similar_books(book_id: int, top_k: int = 4) -> list[dict]:
    """相似图书推荐：以本书的标题+简介作为查询向量，排除自身。"""
    collection = get_collection()
    if collection is None:
        return []

    from library import get_book
    book = get_book(book_id)
    if not book:
        return []
    query_text = _book_document(book)

    results = collection.query(
        query_texts=[query_text],
        n_results=top_k + 1,
        include=["metadatas", "distances"],
    )
    metadatas = (results.get("metadatas") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]

    from db import get_db
    db = get_db()
    out = []
    for i, m in enumerate(metadatas):
        if not m or m.get("book_id") == book_id:
            continue
        row = db.query_one(
            "SELECT b.*, c.name AS category_name FROM book b "
            "JOIN category c ON b.category_id = c.category_id WHERE b.book_id = %s",
            (m["book_id"],),
        )
        if row:
            out.append({**row, "distance": float(distances[i])})
        if len(out) >= top_k:
            break
    return out
