-- ============================================================
-- 题目一：智能图书馆管理系统  关键业务查询（验收演示用）
-- ============================================================

-- ---------- 1. 多表 JOIN 查询：借阅记录 + 书名 + 读者名 ----------
SELECT br.record_id,
       b.title       AS book_title,
       r.name        AS reader_name,
       br.borrow_date,
       br.due_date,
       br.return_date
FROM borrow_record br
JOIN book   b ON br.book_id   = b.book_id
JOIN reader r ON br.reader_id = r.reader_id
ORDER BY br.record_id DESC;

-- ---------- 2. 聚合统计：热门图书 Top 5（按借阅次数） ----------
SELECT b.title, COUNT(br.record_id) AS borrow_times
FROM borrow_record br
JOIN book b ON br.book_id = b.book_id
GROUP BY b.book_id, b.title
ORDER BY borrow_times DESC
LIMIT 5;

-- ---------- 3. 聚合统计：各类别借阅量 ----------
SELECT c.name AS category, COUNT(br.record_id) AS borrow_times
FROM borrow_record br
JOIN book b     ON br.book_id    = b.book_id
JOIN category c ON b.category_id = c.category_id
GROUP BY c.category_id, c.name
ORDER BY borrow_times DESC;

-- ---------- 4. 逾期统计：未归还且已超过应还日期的记录 ----------
SELECT r.name, b.title, br.borrow_date, br.due_date,
       DATEDIFF(CURRENT_DATE, br.due_date) AS overdue_days
FROM borrow_record br
JOIN reader r ON br.reader_id = r.reader_id
JOIN book   b ON br.book_id   = b.book_id
WHERE br.return_date IS NULL
  AND br.due_date < CURRENT_DATE
ORDER BY overdue_days DESC;

-- ---------- 5. 借书事务示例（关键业务操作保证一致性） ----------
-- 借书 = 校验库存 → 扣减可借数量 → 写入借阅记录，三步必须同事务：
START TRANSACTION;

-- 扣减库存（WHERE available > 0 防止并发/异常时出现负数，CHECK 约束兜底）
UPDATE book
SET available = available - 1
WHERE book_id = 3 AND available > 0;

-- 若影响行数为 0 说明库存不足，应回滚（应用层检查后 RAISE -> ROLLBACK）
INSERT INTO borrow_record (book_id, reader_id, borrow_date, due_date)
VALUES (3, 1, CURRENT_DATE, DATE_ADD(CURRENT_DATE, INTERVAL 30 DAY));

COMMIT;   -- 任一步失败则执行 ROLLBACK;
