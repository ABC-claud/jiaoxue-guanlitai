"""计费重构验证：直接调 app 内函数 + 数据库核对，不起 HTTP 服务（避免端口冲突）。

运行：python verify_fee_refactor.py
自清理：本轮创建的测试数据结束时精确删除，重复运行不累积。
"""
import sqlite3
from db import DB_PATH

results = []
CREATED_IDS = {'fee_rules': [], 'class_groups': [], 'class_rosters': [],
               'class_sessions': [], 'session_students': []}


def check(name, cond, detail=''):
    results.append((name, bool(cond), detail))
    print(('PASS' if cond else 'FAIL') + '  ' + name + (('  ' + detail) if detail else ''))


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def cleanup(c):
    for tid in CREATED_IDS['session_students']:
        c.execute('DELETE FROM session_students WHERE id=?', (tid,))
    for sid in CREATED_IDS['class_sessions']:
        c.execute('DELETE FROM session_students WHERE session_id=?', (sid,))
        c.execute('DELETE FROM class_sessions WHERE id=?', (sid,))
    for rid in CREATED_IDS['class_rosters']:
        c.execute('DELETE FROM class_rosters WHERE id=?', (rid,))
    for gid in CREATED_IDS['class_groups']:
        c.execute('DELETE FROM class_groups WHERE id=?', (gid,))
    for fid in CREATED_IDS['fee_rules']:
        c.execute('DELETE FROM fee_rules WHERE id=?', (fid,))
    c.commit()


# 导入 app 的纯函数（不启动服务）
import importlib.util
spec = importlib.util.spec_from_file_location('appmod', 'app.py')
appmod = importlib.util.module_from_spec(spec)
# app.py 顶部 import 了 flask 等，这里只复用纯函数，避免触发 app 初始化副作用
spec.loader.exec_module(appmod)

c = conn()

# 1) 三级命中：先造一个测试机构（用现有机构 43 即可），给它加学生级/年级级费率
INST = 43  # 平江某机构（已存在）
check('机构 43 有默认费率', c.execute(
    "SELECT 1 FROM fee_rules WHERE scope='institution' AND scope_id=? AND grade IS NULL AND student_id IS NULL",
    (INST,)).fetchone() is not None)

# 加一条年级费率（高二 250/时）
cur = c.execute(
    "INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,hourly_rate) VALUES('institution',?,NULL,'高二','hourly',250)",
    (INST,))
CREATED_IDS['fee_rules'].append(cur.lastrowid)
c.commit()

# 加一条学生专属费率（某学生 300/时）
stu = c.execute('SELECT id, grade FROM students LIMIT 1').fetchone()
if stu is None:
    print('SKIP: 无学生数据，跳过学生级命中测试')
else:
    cur = c.execute(
        "INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,hourly_rate) VALUES('institution',?,?,'高三','hourly',300)",
        (INST, stu['id']))
    CREATED_IDS['fee_rules'].append(cur.lastrowid)
    c.commit()

    # 命中优先级：学生专属 > 年级 > 默认
    r_stu = appmod._resolve_fee_rule(c, 'institution', INST, student_id=stu['id'], grade='高三')
    check('学生级命中优先（300）', r_stu is not None and r_stu['hourly_rate'] == 300,
          'rate=%s' % (r_stu['hourly_rate'] if r_stu else None))

    r_grade = appmod._resolve_fee_rule(c, 'institution', INST, student_id=999999, grade='高二')
    check('年级级命中（250）', r_grade is not None and r_grade['hourly_rate'] == 250,
          'rate=%s' % (r_grade['hourly_rate'] if r_grade else None))

# 默认命中
r_def = appmod._resolve_fee_rule(c, 'institution', INST, student_id=999999, grade='无此年级')
check('机构默认命中（200）', r_def is not None and r_def['hourly_rate'] == 200,
      'rate=%s' % (r_def['hourly_rate'] if r_def else None))

# 2) _calc_fee 三种模式
hourly = {'fee_mode': 'hourly', 'hourly_rate': 200, 'base_fee': None, 'per_head_fee': None, 'unit_fee': None}
amt, _ = appmod._calc_fee(hourly, 2, 1)
check('hourly 2h×200=400', amt == 400, 'amt=%s' % amt)

per_class = {'fee_mode': 'per_class', 'hourly_rate': None, 'base_fee': 400, 'per_head_fee': 100, 'unit_fee': None}
amt, _ = appmod._calc_fee(per_class, 2, 3)
check('per_class 3人=400+2×100=600', amt == 600, 'amt=%s' % amt)

per_head = {'fee_mode': 'per_head', 'hourly_rate': None, 'base_fee': None, 'per_head_fee': None, 'unit_fee': 150}
amt, _ = appmod._calc_fee(per_head, 2, 4)
check('per_head 4人×150=600', amt == 600, 'amt=%s' % amt)

# 3) 班课创建 → 补录请假 → 到场人数
cur = c.execute(
    "INSERT INTO class_sessions(date,institution_id,class_id,course_name,fee_rule_id,hours,start_time,end_time,status,note) "
    "VALUES('2026-11-30',?,NULL,'班课测试',NULL,2,'10:00','12:00','完成','')", (INST,))
sid = cur.lastrowid
CREATED_IDS['class_sessions'].append(sid)

# 加学生（现有代课学生）
students = [r['id'] for r in c.execute(
    "SELECT id FROM students WHERE type='代课' ORDER BY id").fetchall()]
if len(students) < 2:
    print('SKIP: 代课学生不足 2 人，跳过班课成员测试')
else:
    for std in students:
        cur = c.execute(
            "INSERT INTO session_students(session_id,student_id,status) VALUES(?,?, '完成')",
            (sid, std))
        CREATED_IDS['session_students'].append(cur.lastrowid)
    c.commit()

    head = c.execute(
        "SELECT COUNT(*) FROM session_students WHERE session_id=? AND status NOT IN ('请假','取消')",
        (sid,)).fetchone()[0]
    check('班课到场 %d 人' % len(students), head == len(students), 'head=%s' % head)

    # 补录：第 1 人请假
    c.execute("UPDATE session_students SET status='请假' WHERE session_id=? AND student_id=?",
              (sid, students[0]))
    c.commit()
    head2 = c.execute(
        "SELECT COUNT(*) FROM session_students WHERE session_id=? AND status NOT IN ('请假','取消')",
        (sid,)).fetchone()[0]
    check('补录请假后到场 %d 人' % (len(students) - 1), head2 == len(students) - 1,
          'head=%s' % head2)

    # 班课工资（用 per_class 规则 400+100，2 人班课 = 400+100=500）
    cur = c.execute(
        "INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,base_fee,per_head_fee) VALUES('institution',?,NULL,NULL,'per_class',400,100)",
        (INST,))
    fid = cur.lastrowid
    CREATED_IDS['fee_rules'].append(fid)
    c.commit()
    rule = c.execute('SELECT * FROM fee_rules WHERE id=?', (fid,)).fetchone()
    amt, formula = appmod._calc_fee(rule, 2, head2)
    expect = 400 + (head2 - 1) * 100 if head2 >= 1 else 400
    check('班课工资 %d人=%s' % (head2, expect), amt == expect,
          'amt=%s formula=%s' % (amt, formula))

cleanup(c)
c.close()
print('\n=== 结果：%d/%d 通过 ===' % (sum(1 for _, ok, _ in results if ok), len(results)))
