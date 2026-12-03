"""班课费率快照验证：排课落快照 → 补录请假重算 → 改费率历史不变 → 清理。

运行：python verify_fee_snapshot.py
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
CREATED = {'inst': [], 'stu': [], 'group': [], 'fee': [], 'sess': []}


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
    for sid in CREATED['sess']:
        conn.execute('DELETE FROM session_students WHERE session_id=?', (sid,))
        conn.execute('DELETE FROM class_sessions WHERE id=?', (sid,))
    for gid in CREATED['group']:
        conn.execute('DELETE FROM class_rosters WHERE class_id=?', (gid,))
        conn.execute('DELETE FROM class_groups WHERE id=?', (gid,))
    for fid in CREATED['fee']:
        conn.execute('DELETE FROM fee_rules WHERE id=?', (fid,))
    for stid in CREATED['stu']:
        conn.execute('DELETE FROM students WHERE id=?', (stid,))
    for iid in CREATED['inst']:
        conn.execute('DELETE FROM fee_rules WHERE scope=? AND scope_id=?', ('institution', iid))
        conn.execute('DELETE FROM institutions WHERE id=?', (iid,))
    conn.commit()
    conn.close()


def main():
    start_server()
    try:
        # 0) 自建机构（隔离，不碰真实数据）
        s, d = req('POST', '/api/institutions', {'name': '快照验证机构', 'hourly_rate': 200})
        check('建机构 201', s == 201, 'code=%s' % s)
        iid = d.get('id')
        CREATED['inst'].append(iid)

        # 建 3 名学生
        sids = []
        for nm in ['快照学生甲', '快照学生乙', '快照学生丙']:
            s, d = req('POST', '/api/students', {'name': nm, 'type': '代课',
                                                 'institution_id': iid})
            check('建学生 201', s == 201, 'code=%s name=%s' % (s, nm))
            sids.append(d.get('id'))
        CREATED['stu'] += sids

        # 建班级 + 加 3 人
        s, d = req('POST', '/api/class-groups', {'name': '快照班级', 'institution_id': iid})
        gid = d.get('id')
        CREATED['group'].append(gid)
        for sid in sids:
            req('POST', '/api/class-groups/%d/students' % gid, {'student_id': sid})

        # 班课费率 per_class 400 + 100/人
        s, d = req('POST', '/api/fee-rules', {
            'scope': 'institution', 'scope_id': iid, 'fee_mode': 'per_class',
            'base_fee': 400, 'per_head_fee': 100})
        fid = d.get('id')
        CREATED['fee'].append(fid)

        # 1) 排班课：3 人到场 → 快照 = 400 + (3-1)*100 = 600
        s, d = req('POST', '/api/class-sessions', {
            'date': '2026-11-15', 'institution_id': iid, 'class_id': gid,
            'course_name': '快照班课', 'hours': 2, 'status': '完成'})
        check('排班课 201', s == 201, 'code=%s' % s)
        sess_id = d.get('id')
        CREATED['sess'].append(sess_id)
        check('3 人到场 head_count=3', d.get('head_count') == 3, 'head=%s' % d.get('head_count'))

        # 直接查库看快照值
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute('SELECT fee_amount, fee_breakdown FROM class_sessions WHERE id=?',
                           (sess_id,)).fetchone()
        conn.close()
        check('快照金额 600', row['fee_amount'] == 600, 'amount=%s' % row['fee_amount'])
        check('快照公式非空', bool(row['fee_breakdown']), 'breakdown=%s' % row['fee_breakdown'])

        # 2) 补录 1 人请假 → 到场 2 人 → 快照重算 = 400 + (2-1)*100 = 500
        req('PATCH', '/api/class-sessions/%d/students/%d' % (sess_id, sids[0]),
            {'status': '请假'})
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute('SELECT fee_amount FROM class_sessions WHERE id=?',
                           (sess_id,)).fetchone()
        conn.close()
        check('请假后快照重算 500', row['fee_amount'] == 500, 'amount=%s' % row['fee_amount'])

        # 3) 改费率 400→800，历史快照应仍 500（冻结）
        req('PUT', '/api/fee-rules/%d' % fid, {
            'scope': 'institution', 'scope_id': iid, 'fee_mode': 'per_class',
            'base_fee': 800, 'per_head_fee': 100})
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute('SELECT fee_amount FROM class_sessions WHERE id=?',
                           (sess_id,)).fetchone()
        conn.close()
        check('改费率后快照仍 500', row['fee_amount'] == 500, 'amount=%s' % row['fee_amount'])

        # 4) 工资统计读快照：11 月机构该班课应 = 500
        s, d = req('GET', '/api/salary/summary?window=month&year=2026&month=11')
        inst = [x for x in d['by_institution'] if x['institution_id'] == iid][0]
        check('工资统计读快照 = 500', inst['salary'] == 500, 'salary=%s' % inst['salary'])

        # 5) 月视图读快照
        s, d = req('GET', '/api/month-overview?start=2026-11-01&end=2026-11-30')
        item = [x for x in d['items'] if x['kind'] == 'class' and x['id'] == sess_id][0]
        check('月视图班课金额 500', item['fee']['amount'] == 500,
              'amount=%s' % item['fee']['amount'])
        check('月视图班课有公式', bool(item['fee'].get('formula')),
              'formula=%s' % item['fee'].get('formula'))

        # 6) 删课次清理
        s, d = req('DELETE', '/api/class-sessions/%d' % sess_id)
        check('删班课 200', s == 200, 'code=%s' % s)
    finally:
        cleanup()


main()
print('\n=== 结果：%d/%d 通过 ===' % (sum(1 for _, ok, _ in results if ok), len(results)))
