"""周排课表 + 工资统计验证：实际启动 Flask 服务并通过 HTTP 造数据核对口径。

运行：python verify_schedule_salary.py
只写 data/teaching.db（与 app.py 同一数据库），不修改表结构。
自清理：本轮创建的机构/学生及其排课在结束时删除，重复运行不会累积脏数据。
"""
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

from app import app
from db import DB_PATH

BASE = 'http://127.0.0.1:5010'
results = []

# 本轮创建的测试数据 id，供 cleanup_test_data() 精确删除
CREATED_INSTITUTIONS = []
CREATED_STUDENTS = []


def cleanup_test_data():
    """删除本脚本创建的机构/学生及其排课、记录、报课。

    只按 id 精确删除，不按名字匹配，避免误伤真实数据。服务仍在跑也无妨：
    启动服务用的是独立连接，SQLite 允许跨连接写入。
    """
    if not CREATED_INSTITUTIONS and not CREATED_STUDENTS:
        return 0
    conn = sqlite3.connect(DB_PATH)
    removed = 0
    try:
        if CREATED_STUDENTS:
            marks = ','.join('?' * len(CREATED_STUDENTS))
            for sql in ('DELETE FROM schedule WHERE student_id IN (%s)',
                        'DELETE FROM study_records WHERE student_id IN (%s)',
                        'DELETE FROM enrollments WHERE student_id IN (%s)',
                        'DELETE FROM students WHERE id IN (%s)'):
                removed += conn.execute(sql % marks, CREATED_STUDENTS).rowcount
        if CREATED_INSTITUTIONS:
            marks = ','.join('?' * len(CREATED_INSTITUTIONS))
            for sql in ('DELETE FROM schedule WHERE institution_id IN (%s)',
                        'DELETE FROM students WHERE institution_id IN (%s)',
                        # 机构删除要连带清费率规则，否则 fee_rules 留下指向空机构的幽灵行
                        "DELETE FROM fee_rules WHERE scope='institution' AND scope_id IN (%s)",
                        'DELETE FROM institutions WHERE id IN (%s)'):
                removed += conn.execute(sql % marks, CREATED_INSTITUTIONS).rowcount
        conn.commit()
    finally:
        conn.close()
    return removed


def call(method, path, body=None):
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raw = e.read().decode('utf-8')
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {'raw': raw}


def check(label, actual, expected):
    ok = actual == expected
    results.append(ok)
    print(('  [PASS] ' if ok else '  [FAIL] ') + label +
          ' | 实际=' + repr(actual) + ' | 期望=' + repr(expected))


def scoped_totals(summary, inst_ids):
    """按本轮新建机构 id 求课时/工资合计，隔离库内其它机构对总额的影响。

    接口顶层 total_hours/total_salary 是库内全部机构的汇总，不能直接与本轮期望的
    绝对值比较，故用本轮机构 id 做作用域隔离。本脚本虽已自清理，但库里可能存在
    真实教学数据（或强杀进程留下的残留），隔离仍然必要。接口顶层汇总字段另由
    check_interface_totals 校验其与明细一致。
    """
    rows = [x for x in summary['by_institution'] if x['institution_id'] in inst_ids]
    return (round(sum(x['hours'] for x in rows), 2),
            round(sum(x['salary'] for x in rows), 2))


def check_interface_totals(summary, label):
    """校验接口顶层 total_hours/total_salary 与 by_institution 明细合计一致，保留对接口汇总字段的校验。"""
    detail_hours = round(sum(x['hours'] for x in summary['by_institution']), 2)
    detail_salary = round(sum(x['salary'] for x in summary['by_institution']), 2)
    check(label + ' 接口total_hours=明细合计', summary['total_hours'], detail_hours)
    check(label + ' 接口total_salary=明细合计', summary['total_salary'], detail_salary)


def main():
    print('=== 1. 启动 Flask 服务 ===')
    t = threading.Thread(target=lambda: app.run(
        host='127.0.0.1', port=5010, debug=False, use_reloader=False), daemon=True)
    t.start()
    ready = False
    for _ in range(50):
        try:
            s, d = call('GET', '/api/health')
            if s == 200 and d.get('status') == 'ok':
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.1)
    if not ready:
        print('  [FAIL] 服务未就绪')
        return False
    print('  [PASS] GET /api/health -> 200 {"status":"ok"}')

    today = date.today()
    y, m = today.year, today.month
    d = lambda day: '%04d-%02d-%02d' % (y, m, day)
    prev = today.replace(day=1) - timedelta(days=1)
    prev_date = '%04d-%02d-15' % (prev.year, prev.month)
    monday = today - timedelta(days=today.weekday())
    week_start, week_end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()

    print('\n=== 2. 造 2 家机构（默认 200 / 自定义 260）===')
    s, i1 = call('POST', '/api/institutions',
                 {'name': '启明教育', 'hourly_rate': 200, 'default_hours': 2})
    check('创建机构1 HTTP', s, 201)
    s, i2 = call('POST', '/api/institutions',
                 {'name': '星辰培训', 'hourly_rate': 260, 'default_hours': 2})
    check('创建机构2 HTTP', s, 201)
    a, b = i1['id'], i2['id']
    CREATED_INSTITUTIONS.extend([a, b])
    print('  机构1 id=%s 名=%s 课时费=%s' % (a, i1['name'], i1['hourly_rate']))
    print('  机构2 id=%s 名=%s 课时费=%s' % (b, i2['name'], i2['hourly_rate']))

    print('\n=== 3. 造排课（完成/请假/取消 + 跨月）===')
    # 排课的 student_id 为 NOT NULL，需先造一名代课学生供造课使用
    s, stu = call('POST', '/api/students',
                  {'name': '验证学生', 'type': '代课', 'institution_id': a, 'remark': ''})
    check('创建排课用学生 HTTP', s, 201)
    sid = stu['id']
    CREATED_STUDENTS.append(sid)
    print('  学生 id=%s 名=%s' % (sid, stu['name']))
    entries = [
        (d(2), a, 2, '完成', '数学'),
        (d(4), a, 2, '完成', '英语'),
        (d(6), a, 3, '请假', '物理'),
        (d(8), a, 2, '取消', '化学'),
        (d(3), b, 2, '完成', '语文'),
        (d(5), b, 2, '请假', '历史'),
        (prev_date, a, 2, '完成', '上月数学'),       # 仅年窗口命中
        (d(today.day), b, 2, '取消', '本周展示'),     # 仅用于周视图展示
    ]
    created = []
    for dt, inst, hours, status, course in entries:
        s, row = call('POST', '/api/schedule', {
            'date': dt, 'institution_id': inst, 'student_id': sid, 'hours': hours,
            'status': status, 'course_name': course})
        check('创建%s课 %s %s' % (status, dt, course), s, 201)
        created.append(row)
    leave_id = created[2]['id']  # 3h 请假，稍后切到完成

    print('\n=== 4. 月窗口统计（%04d-%02d）===' % (y, m))
    s, mo = call('GET', '/api/salary/summary?window=month&year=%d&month=%d' % (y, m))
    check('月统计 HTTP', s, 200)
    print('  返回原文：' + json.dumps(mo, ensure_ascii=False))
    by = {x['institution_id']: x for x in mo['by_institution']}
    check('机构1 完成课时', by[a]['hours'], 4.0)
    check('机构1 完成节数', by[a]['completed_count'], 2)
    check('机构1 工资 4h*200', by[a]['salary'], 800.0)
    check('机构2 完成课时', by[b]['hours'], 2.0)
    check('机构2 工资 2h*260', by[b]['salary'], 520.0)
    check_interface_totals(mo, '月窗口')
    mo_hours, mo_salary = scoped_totals(mo, (a, b))
    check('月总课时（请假/取消不计）', mo_hours, 6.0)
    check('月工资总额', mo_salary, 1320.0)
    check('月区间', mo['period'], '%04d-%02d' % (y, m))

    print('\n=== 5. 年窗口统计（%d）===' % y)
    s, yr = call('GET', '/api/salary/summary?window=year&year=%d' % y)
    check('年统计 HTTP', s, 200)
    print('  返回原文：' + json.dumps(yr, ensure_ascii=False))
    byy = {x['institution_id']: x for x in yr['by_institution']}
    check('年机构1 完成课时（含上月2h）', byy[a]['hours'], 6.0)
    check('年机构1 工资 6h*200', byy[a]['salary'], 1200.0)
    check_interface_totals(yr, '年窗口')
    yr_hours, yr_salary = scoped_totals(yr, (a, b))
    check('年总课时', yr_hours, 8.0)
    check('年工资总额', yr_salary, 1720.0)

    print('\n=== 6. 状态切换：3h 请假 -> 完成，工资随之变化 ===')
    s, _ = call('PATCH', '/api/schedule/%d/status' % leave_id, {'status': '完成'})
    check('切换状态 HTTP', s, 200)
    s, mo2 = call('GET', '/api/salary/summary?window=month&year=%d&month=%d' % (y, m))
    check_interface_totals(mo2, '切完成后月窗口')
    mo2_hours, mo2_salary = scoped_totals(mo2, (a, b))
    check('切完成后月总课时 6+3', mo2_hours, 9.0)
    check('切完成后月工资 1320+600', mo2_salary, 1920.0)
    s, _ = call('PATCH', '/api/schedule/%d/status' % leave_id, {'status': '请假'})
    check('切回请假 HTTP', s, 200)
    s, mo3 = call('GET', '/api/salary/summary?window=month&year=%d&month=%d' % (y, m))
    check_interface_totals(mo3, '切回后月窗口')
    mo3_hours, mo3_salary = scoped_totals(mo3, (a, b))
    check('切回后恢复 6h', mo3_hours, 6.0)
    check('切回后恢复 1320', mo3_salary, 1320.0)

    print('\n=== 7. 机构单独改课时费即时生效（260 -> 280 -> 260）===')
    s, _ = call('PUT', '/api/institutions/%d' % b, {'hourly_rate': 280})
    check('改课时费 HTTP', s, 200)
    s, mo4 = call('GET', '/api/salary/summary?window=month&year=%d&month=%d' % (y, m))
    check('改费后机构2 工资 2h*280', {x['institution_id']: x for x in mo4['by_institution']}[b]['salary'], 560.0)
    s, _ = call('PUT', '/api/institutions/%d' % b, {'hourly_rate': 260})
    check('还原课时费 HTTP', s, 200)

    print('\n=== 8. 排课 CRUD + 周视图数据 ===')
    s, tmp = call('POST', '/api/schedule', {
        'date': d(today.day), 'institution_id': a, 'student_id': sid, 'hours': 1,
        'status': '取消', 'course_name': '临时'})
    check('临时课创建', s, 201)
    tid = tmp['id']
    s, row = call('PUT', '/api/schedule/%d' % tid,
                  {'course_name': '临时改', 'note': 'CRUD测试'})
    check('临时课修改', s, 200)
    check('修改生效', row['course_name'], '临时改')
    s, lst = call('GET', '/api/schedule?start=%s&end=%s' % (week_start, week_end))
    check('周视图列表 HTTP', s, 200)
    check('周视图含本周课', any(x['id'] == tid for x in lst), True)
    s, _ = call('DELETE', '/api/schedule/%d' % tid)
    check('临时课删除', s, 200)
    s, lst2 = call('GET', '/api/schedule?start=%s&end=%s' % (week_start, week_end))
    check('删除后不再返回', any(x['id'] == tid for x in lst2), False)

    print('\n=== 汇总 ===')
    passed = sum(results)
    total = len(results)
    print('通过 %d/%d 项' % (passed, total))
    print('实测数字示例：机构「启明教育」本月 %s 完成课时 × %s 元/h = ￥%s' %
          (by[a]['hours'], by[a]['hourly_rate'], by[a]['salary']))
    return passed == total


if __name__ == '__main__':
    try:
        ok = main()
    finally:
        removed = cleanup_test_data()
        print('\n[清理] 本轮测试数据已删除 %d 行（机构 %d 个、学生 %d 名及其排课）' %
              (removed, len(CREATED_INSTITUTIONS), len(CREATED_STUDENTS)))
    print('VERIFY_RESULT=' + ('PASS' if ok else 'FAIL'))
