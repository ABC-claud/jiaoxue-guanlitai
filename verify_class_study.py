# -*- coding: utf-8 -*-
"""班课学习记录批量拆条探针：起服务 + 测试 + 清理一体。"""
import sqlite3, threading, time, json, urllib.request, urllib.error
import app as appmod

DB = appmod.DB_PATH if hasattr(appmod, 'DB_PATH') else 'data/teaching.db'
PORT = 5011
results = []
CREATED = {'group': [], 'session': [], 'records': []}


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))
    print(('PASS' if ok else 'FAIL') + ' | ' + name + (' | ' + detail if detail else ''))


def req(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method,
                               headers={'Content-Type': 'application/json'} if body is not None else {})
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def cleanup():
    c = conn()
    for rid in CREATED['records']:
        c.execute('DELETE FROM study_records WHERE id=?', (rid,))
    for sid in CREATED['session']:
        c.execute('DELETE FROM session_students WHERE session_id=?', (sid,))
        c.execute('DELETE FROM class_sessions WHERE id=?', (sid,))
    for gid in CREATED['group']:
        c.execute('DELETE FROM class_rosters WHERE class_id=?', (gid,))
        c.execute('DELETE FROM class_groups WHERE id=?', (gid,))
    c.commit()
    c.close()


def start_server():
    appmod.app.run(host='127.0.0.1', port=PORT, debug=False, use_reloader=False)


t = threading.Thread(target=start_server, daemon=True)
t.start()
time.sleep(2)

BASE = 'http://127.0.0.1:%d' % PORT

try:
    # 拿两个代课学生
    c = conn()
    students = [r['id'] for r in c.execute(
        "SELECT id FROM students WHERE type='代课' ORDER BY id").fetchall()]
    inst = c.execute("SELECT id FROM institutions WHERE id<>0 ORDER BY id").fetchone()['id']
    c.close()
    check('至少有 2 个代课学生', len(students) >= 2, 'students=%s' % students)

    # 建一个临时班课（不挂班级，直接传 student_ids）
    s, d = req('POST', BASE + '/api/class-sessions', {
        'date': '2026-11-30', 'institution_id': inst, 'course_name': '探针班课',
        'hours': 2, 'student_ids': students, 'status': '完成'})
    check('建班课 201', s == 201, 'code=%s' % s)
    sid = d['id']
    CREATED['session'].append(sid)

    # 标记第一个学生请假（应从拆条中剔除）
    s, d = req('PATCH', BASE + '/api/class-sessions/%d/students/%d' % (sid, students[0]),
               {'status': '请假'})
    check('补录请假 200', s == 200, 'code=%s' % s)

    # 批量写学习记录（内容写一次）
    s, d = req('POST', BASE + '/api/class-sessions/%d/study-records' % sid,
               {'content': '探针统一内容'})
    check('批量写记录 201', s == 201, 'code=%s' % s)
    check('拆条数 = 到场人数（n-1）', d['created_count'] == len(students) - 1,
          'created=%s students=%s' % (d['created_count'], len(students)))
    check('请假学生被剔除', all(r['student_id'] != students[0] for r in d['created']),
          'created=%s' % d['created'])
    for r in d['created']:
        CREATED['records'].append(r['record_id'])

    # 校验 content 一致、session_id 已落
    c = conn()
    rows = c.execute('SELECT * FROM study_records WHERE session_id=?', (sid,)).fetchall()
    check('落库条数正确', len(rows) == len(students) - 1, 'rows=%s' % len(rows))
    check('content 全员一致', all(r['content'] == '探针统一内容' for r in rows),
          'contents=%s' % set(r['content'] for r in rows))
    check('homework_status=今日布置', all(r['homework_status'] == '今日布置' for r in rows),
          'statuses=%s' % set(r['homework_status'] for r in rows))
    c.close()

    # 幂等：再写一次，应全部跳过
    s, d = req('POST', BASE + '/api/class-sessions/%d/study-records' % sid,
               {'content': '探针统一内容2'})
    check('二次写入幂等（created=0）', d['created_count'] == 0,
          'created=%s skipped=%s' % (d['created_count'], len(d['skipped'])))
    check('跳过名单 = 全员', len(d['skipped']) == len(students) - 1,
          'skipped=%s' % len(d['skipped']))

    # 作业各填各的：PUT 第一条记录改作业
    first_rid = CREATED['records'][0]
    s, d = req('PUT', BASE + '/api/study-records/%d' % first_rid, {
        'homework': '各自作业A', 'homework_status': '部分完成'})
    check('单条作业补录 200', s == 200, 'code=%s' % s)
    c = conn()
    r = c.execute('SELECT homework,homework_status FROM study_records WHERE id=?',
                  (first_rid,)).fetchone()
    check('作业已按人更新', r['homework'] == '各自作业A' and r['homework_status'] == '部分完成',
          'r=%s' % dict(r))
    c.close()

finally:
    cleanup()
    # 服务是 daemon 线程，随脚本退出而停

print('\n=== 结果：%d/%d 通过 ===' % (sum(1 for _, ok, _ in results if ok), len(results)))
