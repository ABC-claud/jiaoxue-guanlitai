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
    remark TEXT,
    grade TEXT,
    school TEXT,
    gender TEXT,
    score REAL,
    enroll_year TEXT,
    class_type TEXT,
    homeroom TEXT,
    friend_status TEXT,
    self_recruit_rate REAL,
    source TEXT
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    content TEXT,
    topic_id INTEGER,
    grp TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    institution_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    course_name TEXT,
    hours REAL NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT '完成',
    note TEXT,
    start_time TEXT,
    end_time TEXT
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

CREATE TABLE IF NOT EXISTS study_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER NOT NULL,
    path TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS course_phrases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 0
);

-- 学生拓科排课与利润：独立三表，不并入 schedule/enrollments，不进机构工资统计。
CREATE TABLE IF NOT EXISTS sub_teachers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL,
    name TEXT NOT NULL,
    education TEXT,
    age INTEGER,
    phone TEXT,
    wechat TEXT,
    intro TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS tuoke_enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES students(id),
    subject TEXT NOT NULL,
    teacher_id INTEGER REFERENCES sub_teachers(id),
    student_rate REAL NOT NULL DEFAULT 0,
    teacher_rate REAL NOT NULL DEFAULT 0,
    total_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS tuoke_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    enrollment_id INTEGER NOT NULL REFERENCES tuoke_enrollments(id),
    date TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    hours REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT '完成',
    note TEXT,
    created_at TEXT
);
"""


def init_db():
    """建库建表，重复调用安全。返回数据库文件路径。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA)
        # 旧库兼容：现有 7 表结构比早期 SCHEMA 多了这些列，app.py 会用到。
        # 按实际列做幂等补列，避免新库缺列导致接口 500。
        extra_columns = {
            'students': {
                'grade': 'TEXT', 'school': 'TEXT', 'gender': 'TEXT',
                'score': 'REAL', 'enroll_year': 'TEXT', 'class_type': 'TEXT',
                'homeroom': 'TEXT', 'friend_status': 'TEXT',
                'self_recruit_rate': 'REAL', 'source': 'TEXT',
                # 归属字段：1 = 本机主老师（当前唯一使用者），历史数据迁移时自动落 1。
                # 本轮不做登录、不建账号表、不暴露到 UI、不按它筛选；唯一目的是让
                # 每条记录从第一天起带归属，将来上云不用反猜某条数据是谁的。
                'owner_id': 'INTEGER NOT NULL DEFAULT 1',
                # 续费跟进：只对 type='自招' 的学生有意义（代课学生不展示、不接受写入）。
                # last_contact_at 上次联系日期，next_remind_at 下次提醒日期，格式均 YYYY-MM-DD。
                # 历史行默认 NULL，语义同 source/self_recruit_rate：与「自招专属」口径一致。
                'last_contact_at': 'TEXT',
                'next_remind_at': 'TEXT',
            },
            'courses': {
                'topic_id': 'INTEGER', 'grp': 'TEXT',
                'sort_order': 'INTEGER NOT NULL DEFAULT 0',
                # 标准内容反向沉淀：学习记录里改顺的内容可回写为课程标准。
                #   content_prev        ：被覆盖前的上一版标准内容，只留一版，够撤销一次；
                #                         撤销后置 NULL，表示回到原始状态。
                #   content_updated_at  ：该标准内容最近一次被学习记录采纳的时间，
                #                         格式 YYYY-MM-DD HH:MM:SS；NULL 表示从未被记录覆盖过。
                'content_prev': 'TEXT',
                'content_updated_at': 'TEXT',
            },
            'schedule': {'start_time': 'TEXT', 'end_time': 'TEXT'},
            # 学习记录的机构快照：记录自己记住这节课属于哪个机构，不再靠
            # student_id 反查学生当前归属——学生换机构后历史记录不会跟着漂移。
            #   institution_id  ：归属机构 id；自招课用哨兵 0（与 schedule 表同一约定）；
            #                     无法确定留 NULL。
            #   institution_name：保存当时的机构名快照；机构改名/删除都不影响已存记录；
            #                     自招课存「自招（不挂机构）」。
            # 历史数据不回填：早期记录没有可靠的机构线索，按 NULL 展示为「—」。
            'study_records': {'institution_id': 'INTEGER', 'institution_name': 'TEXT'},
        }
        for table, wanted in extra_columns.items():
            have = {row[1] for row in conn.execute('PRAGMA table_info(%s)' % table)}
            for name, decl in wanted.items():
                if name not in have:
                    conn.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, name, decl))
        conn.commit()
    finally:
        conn.close()
    return DB_PATH


if __name__ == '__main__':
    print(init_db())
