"""班课与计费端到端验证：起服务 → 造数据 → 核对 → 清理。

运行：python verify_classes.py
"""
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request

from app import app
from db import DB_PATH

BASE = 'http://127.0.0.1:5010'
results = []
CREATED = {'groups': [], 'sessions': [], 'fees': []}


def check(name, cond, detail=''):
    results.append((name, bool(cond), detail))
    print(('PASS' if cond else 'FAIL') + '  ' + name + (('  ' + detail) if detail else ''))


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={'Content-Type': 'application/json'} if data else {})
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def start_server():
    t = threading.Thread(target=lambda: app.run(host='127.0.0.1', port=5010,
                                                debug=False, use_reloader=False), daemon=True)
    t.start()
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + '/api/institutions', timeout=1)
            return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError('服务启动超时')


def cleanup():
    conn = sqlite3.connect(DB_PATH)
    for sid in CREATED['sessions']:
        conn.execute('DELETE FROM session_students WHERE session_id=?', (sid,))
        conn.execute('DELETE FROM class_sessions WHERE id=?', (sid,))
    for gid in CREATED['groups']:
        conn.execute('DELETE FROM class_rosters WHERE class_id=?', (gid,))
        conn.execute('DELETE FROM class_groups WHERE id=?', (gid,))
    for fid in CREATED['fees']:
        conn.execute('DELETE FROM fee_rules WHERE id=?', (fid,))
    conn.commit()
    conn.close()


def main():
    start_server()
    try:
        # 1) 建班级
        s, d = req('POST', '/api/class-groups', {'name': '测试班级X', 'institution_id': 43})
        check('建班级 201', s == 201, 'code=%s' % s)
        gid = d.get('id')
        CREATED['groups'].append(gid)

        # 2) 加成员（许鲁豫 79 属机构 43）
        s, d = req('POST', '/api/class-groups/%d/students' % gid, {'student_id': 79})
        check('加成员 201', s == 201, 'code=%s' % s)

        # 3) 排班课（自动带出班级名单）
        s, d = req('POST', '/api/class-sessions', {
            'date': '2026-11-30', 'institution_id': 43, 'class_id': gid,
            'course_name': '班课测试', 'hours': 2, 'status': '完成'})
        check('排班课 201', s == 201, 'code=%s' % s)
        sid = d.get('id')
        CREATED['sessions'].append(sid)
        check('班课自动带出 1 名学生', d.get('head_count') == 1, 'head=%s' % d.get('head_count'))

        # 4) 补录请假
        s, d = req('PATCH', '/api/class-sessions/%d/students/79' % sid, {'status': '请假'})
        check('补录请假 200', s == 200, 'code=%s' % s)

        # 5) 核对到场 = 0
        s, d = req('GET', '/api/class-sessions')
        sess = [x for x in d if x['id'] == sid][0]
        check('请假后到场 0 人', sess['head_count'] == 0, 'head=%s' % sess['head_count'])

        # 6) 费率规则：机构 43 加一条班课费率（per_class 400+100）
        s, d = req('POST', '/api/fee-rules', {
            'scope': 'institution', 'scope_id': 43, 'fee_mode': 'per_class',
            'base_fee': 400, 'per_head_fee': 100})
        check('建班课费率 201', s == 201, 'code=%s' % s)
        fid = d.get('id')
        CREATED['fees'].append(fid)

        # 7) 恢复到场（改回完成），工资 = 400 + (1-1)*100 = 400
        req('PATCH', '/api/class-sessions/%d/students/79' % sid, {'status': '完成'})
        s, d = req('GET', '/api/salary/summary?window=month&year=2026&month=11')
        inst43 = [x for x in d['by_institution'] if x['institution_id'] == 43][0]
        # 机构 43 原有许鲁豫 11-11 的 2h×200=400，加上班课 400 = 800
        check('机构 43 工资含班课（800）', inst43['salary'] == 800,
              'salary=%s' % inst43['salary'])

        # 8) 删班课
        s, d = req('DELETE', '/api/class-sessions/%d' % sid)
        check('删班课 200', s == 200, 'code=%s' % s)
    finally:
        cleanup()


main()
print('\n=== 结果：%d/%d 通过 ===' % (sum(1 for _, ok, _ in results if ok), len(results)))
