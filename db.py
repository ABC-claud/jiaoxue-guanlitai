"""教学管理工作台 - SQLite 数据库初始化（幂等）。"""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
DB_PATH = os.path.join(DATA_DIR, 'teaching.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS institutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    hourly_rate REAL NOT NULL DEFAULT 200,
    default_hours REAL NOT NULL DEFAULT 2
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    institution_id INTEGER,
    remark TEXT
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    content TEXT
);

CREATE TABLE IF NOT EXISTS schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    institution_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    course_name TEXT,
    hours REAL NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT '完成',
    note TEXT
);

CREATE TABLE IF NOT EXISTS study_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    schedule_id INTEGER,
    date TEXT NOT NULL,
    student_id INTEGER,
    course_name TEXT,
    content TEXT,
    homework TEXT,
    homework_status TEXT NOT NULL DEFAULT '未写'
);

CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    total_count INTEGER NOT NULL,
    enrolled_at TEXT
);

CREATE TABLE IF NOT EXISTS config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    value TEXT
);
"""


def init_db():
    """建库建表，重复调用安全。返回数据库文件路径。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return DB_PATH


if __name__ == '__main__':
    print(init_db())
