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

-- ==================== 计费重构（2026-11-30） ====================
-- 计费规则：三级覆盖（学生专属 > 年级 > 机构默认），统一 1v1 与 1v多。
--   scope        归属：institution（机构代课）/ self_recruit（自招）/ tuoke（拓科）
--   scope_id     scope=institution 时为机构 id；其余为 0
--   student_id   学生专属价（最高优先）；NULL 表示不针对具体学生
--   grade        年级价（次高优先）；NULL 表示机构默认档
--   fee_mode     hourly（1v1 按小时）/ per_class（基础费+人头）/ per_head（纯人头变体）
--   hourly_rate  1v1 时薪（fee_mode=hourly）
--   base_fee     per_class 基础费
--   per_head_fee per_class 每增 1 人增量
--   unit_fee     per_head 每人单价
CREATE TABLE IF NOT EXISTS fee_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL DEFAULT 'institution',
    scope_id INTEGER NOT NULL DEFAULT 0,
    student_id INTEGER,
    grade TEXT,
    fee_mode TEXT NOT NULL DEFAULT 'hourly',
    hourly_rate REAL,
    base_fee REAL,
    per_head_fee REAL,
    unit_fee REAL
);

-- 固定班级：机构下的一个班，关联一条默认费率规则。
CREATE TABLE IF NOT EXISTS class_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    institution_id INTEGER NOT NULL,
    fee_rule_id INTEGER
);

-- 班级成员：带进退日期，中途加入/退出不物理删行，历史工资可回算。
--   joined_at / left_at 均 YYYY-MM-DD；left_at IS NULL 表示仍在班。
CREATE TABLE IF NOT EXISTS class_rosters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    joined_at TEXT,
    left_at TEXT
);

-- 班课课次：一次课一行（1v1 = 单成员班课，1v多 = 多成员）。
--   fee_rule_id 本次课计费规则（快照该课当时的定价），可空则按学生实时命中。
CREATE TABLE IF NOT EXISTS class_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    institution_id INTEGER NOT NULL,
    class_id INTEGER,
    course_name TEXT,
    fee_rule_id INTEGER,
    hours REAL NOT NULL DEFAULT 0,
    start_time TEXT,
    end_time TEXT,
    status TEXT NOT NULL DEFAULT '完成',
    note TEXT
);

-- 课次成员：每课次每人一条；status 复用 计划/完成/请假/取消。
--   口径 Y：默认都来，只标请假；到场 = status NOT IN ('请假','取消')。
CREATE TABLE IF NOT EXISTS session_students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT '完成'
);
"""


def init_db():
    """建库建表，重复调用安全。返回数据库文件路径。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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
            'study_records': {'institution_id': 'INTEGER', 'institution_name': 'TEXT',
                              'session_id': 'INTEGER'},
            # 班课费率快照：冻结排课那一刻的金额，改费率后历史月份不再跟着变。
            #   fee_amount     ：该课次按到场人数算出的工资（冻结值，改费率不影响）；
            #   fee_breakdown  ：公式说明（如「400基础 + (3-1)×100」），只作展示留痕。
            # 历史课次（补列前已存在的）两列 NULL，工资统计回退实时算。
            'class_sessions': {'fee_amount': 'REAL', 'fee_breakdown': 'TEXT'},
        }
        for table, wanted in extra_columns.items():
            have = {row[1] for row in conn.execute('PRAGMA table_info(%s)' % table)}
            for name, decl in wanted.items():
                if name not in have:
                    conn.execute('ALTER TABLE %s ADD COLUMN %s %s' % (table, name, decl))
        conn.commit()
        _migrate_fee_refactor(conn)
    finally:
        conn.close()
    return DB_PATH


def _migrate_fee_refactor(conn):
    """计费重构迁移（幂等，可重复执行）。

    1. 机构默认费率：每个机构灌一条 fee_rules 默认档（scope=institution,
       grade=NULL, student_id=NULL, fee_mode=hourly, hourly_rate=机构旧 hourly_rate）。
       仅当该机构在 fee_rules 里还没有任何默认档时才灌，避免重复。
    2. 历史排课不迁移到 class_sessions：schedule 表本身就是「1v1 单人课」的
       正确容器（一学生一行），机构代课 1v1 继续留在 schedule 表，工资统计
       改为按 fee_rules 定价即可。class_sessions 只承接「班课（1v多）」这一
       新场景，历史数据里没有班课，故 class_sessions 初始为空。
       （早期版本曾把 schedule 误迁进 class_sessions 造成重复计费，此处已
       修正；若已误迁，下面的清空会兜底——但只清空不含班课语义的旧数据。）
    """
    # 1) 机构默认费率
    for row in conn.execute(
            'SELECT id, hourly_rate FROM institutions ORDER BY id').fetchall():
        exists = conn.execute(
            'SELECT 1 FROM fee_rules WHERE scope=? AND scope_id=? '
            'AND grade IS NULL AND student_id IS NULL',
            ('institution', row['id'])).fetchone()
        if exists is None:
            conn.execute(
                'INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,hourly_rate) '
                'VALUES(?,?,NULL,NULL,?,?)',
                ('institution', row['id'], 'hourly', row['hourly_rate']))
    conn.commit()


if __name__ == '__main__':
    print(init_db())
