-- ============================================================
-- 题目一：智能图书馆管理系统  数据库结构（seekdb，MySQL 协议）
-- 说明：SQLite 开发后端使用 db/sqlite_backend.py 中的等价结构
-- ============================================================

CREATE DATABASE IF NOT EXISTS `library` DEFAULT CHARACTER SET utf8mb4;

USE `library`;

-- ---------- 类别表 ----------
CREATE TABLE IF NOT EXISTS category (
    category_id INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(50)  NOT NULL UNIQUE,      -- 类别名唯一
    description VARCHAR(200)
);

-- ---------- 图书表 ----------
CREATE TABLE IF NOT EXISTS book (
    book_id     INT AUTO_INCREMENT PRIMARY KEY,
    title       VARCHAR(200) NOT NULL,
    author      VARCHAR(100) NOT NULL,
    category_id INT          NOT NULL,
    intro       TEXT,                              -- 简介：语义检索的文本来源
    price       DECIMAL(8,2) NOT NULL DEFAULT 0,
    total       INT          NOT NULL DEFAULT 0,   -- 馆藏总量
    available   INT          NOT NULL DEFAULT 0,   -- 可借数量
    CONSTRAINT fk_book_category FOREIGN KEY (category_id) REFERENCES category(category_id),
    CONSTRAINT chk_book_count CHECK (available >= 0 AND available <= total),
    INDEX idx_book_category (category_id),         -- 按类别查询、JOIN 加速
    INDEX idx_book_title    (title)                -- 按书名查询加速
);

-- ---------- 读者表 ----------
CREATE TABLE IF NOT EXISTS reader (
    reader_id  INT AUTO_INCREMENT PRIMARY KEY,
    name       VARCHAR(50)  NOT NULL,
    phone      VARCHAR(20),
    email      VARCHAR(100),
    max_borrow INT          NOT NULL DEFAULT 3,    -- 最大同时借阅数（业务约束）
    join_date  DATE         NOT NULL
);

-- ---------- 借阅记录表 ----------
CREATE TABLE IF NOT EXISTS borrow_record (
    record_id   INT AUTO_INCREMENT PRIMARY KEY,
    book_id     INT  NOT NULL,
    reader_id   INT  NOT NULL,
    borrow_date DATE NOT NULL,
    due_date    DATE NOT NULL,
    return_date DATE,                              -- NULL 表示未归还
    renew_count INT  NOT NULL DEFAULT 0,           -- 续借次数（最多 1 次）
    CONSTRAINT fk_br_book   FOREIGN KEY (book_id)   REFERENCES book(book_id),
    CONSTRAINT fk_br_reader FOREIGN KEY (reader_id) REFERENCES reader(reader_id),
    INDEX idx_br_book   (book_id),                 -- 按图书查借阅历史
    INDEX idx_br_reader (reader_id)                -- 按读者查在借记录（借书校验高频查询）
);

-- ---------- 登录用户表（角色：管理员 / 普通读者） ----------
CREATE TABLE IF NOT EXISTS user (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(200) NOT NULL,
    role          ENUM('admin','reader') NOT NULL DEFAULT 'reader',
    reader_id     INT NULL,                        -- 读者角色关联的读者档案；管理员为 NULL
    CONSTRAINT fk_user_reader FOREIGN KEY (reader_id) REFERENCES reader(reader_id)
);

-- ---------- 索引设计说明 ----------
-- 图书按类别 / 书名查询频繁，外键列参与 JOIN，均建索引加速。
-- 四个二级索引（idx_book_category / idx_book_title / idx_br_book / idx_br_reader）
-- 已内联在各 CREATE TABLE 语句中，保证脚本可重复执行（幂等）。
