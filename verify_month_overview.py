"""月度总览探针：1v1 + 班课合并、机构/学生筛选、到场与记录覆盖、工资回算。

自起服务（5013）、自造数据、自清理。断言一律用「基线差值」，不假设某月是空月
——真实库里 12-06 本来就有一条计划课（schedule 464）。
"""
import json
import threading
import time
import urllib.error
import urllib.request

import app as appmod

PORT = 5013
B = 'http://127.0.0.1:%d' % PORT
MONTH = 'start=2026-12-01&end=2026-12-31'
OK = []
BAD = []


def check(name, cond, extra=''):
    (OK if cond else BAD).append(name)
    print(('  PASS ' if cond else '  FAIL ') + name + ((' | ' + extra) if extra else ''))


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(B + path, data=data, method=method,
                               headers={'Content-Type': 'application/json'} if body is not None else {})
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read().decode() or 'null')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or 'null')


def overview(qs=''):
    s, d = req('GET', '/api/month-overview?' + MONTH + qs)
    assert s == 200, (s, d)
    return d


def keyset(d):
    return set((i['kind'], i['id']) for i in d['items'])


def main():
    t = threading.Thread(target=lambda: appmod.app.run(host='127.0.0.1', port=PORT,
                                                       debug=False, use_reloader=False),
                         daemon=True)
    t.start()
    time.sleep(2)

    # ---------- 基线 ----------
    base = overview()
    base_k = keyset(base)
    base79 = overview('&student_id=79')
    base62 = overview('&student_id=62')
    base43 = overview('&institution_id=43')
    base45 = overview('&institution_id=45')
    print('基线：12月课次 %d 条；79→%d 62→%d 43→%d 45→%d' % (
        base['summary']['sessions'], base79['summary']['sessions'],
        base62['summary']['sessions'], base43['summary']['sessions'],
        base45['summary']['sessions']))

    created = {'group': None, 'session': None, 'sched': None}

    # ---------- 造数据 ----------
    s, g = req('POST', '/api/class-groups', {'name': '月度探针班', 'institution_id': 43})
    created['group'] = g['id']
    for stu in (62, 79):
        req('POST', '/api/class-groups/%d/students' % g['id'], {'student_id': stu})
    s, ses = req('POST', '/api/class-sessions', {
        'date': '2026-12-05', 'institution_id': 43, 'class_id': g['id'],
        'course_name': '月度探针班课', 'hours': 2, 'status': '完成'})
    created['session'] = ses['id']
    check('班课创建成功', s == 201, 'status=%s' % s)

    s, _ = req('PATCH', '/api/class-sessions/%d/students/62' % ses['id'], {'status': '请假'})
    check('补录请假 200', s == 200, 'status=%s' % s)

    s, sch = req('POST', '/api/schedule', {
        'date': '2026-12-06', 'institution_id': 43, 'student_id': 79,
        'course_name': '月度探针1v1', 'hours': 2, 'status': '完成'})
    created['sched'] = sch.get('id') if isinstance(sch, dict) else None
    check('1v1 创建成功', s in (200, 201), 'status=%s body=%s' % (s, str(sch)[:100]))

    s, bulk = req('POST', '/api/class-sessions/%d/study-records' % ses['id'],
                  {'content': '月度探针内容'})
    check('班课写记录 201', s == 201, 'status=%s body=%s' % (s, str(bulk)[:100]))
    made_record_ids = [x['record_id'] for x in (bulk or {}).get('created', [])] if s == 201 else []

    # ---------- 合并视图：只多出探针造的 2 条 ----------
    d = overview()
    new_k = keyset(d) - base_k
    check('新增课次恰为 2 条', len(new_k) == 2, str(sorted(new_k)))
    check('新增含 1 条班课', len([k for k in new_k if k[0] == 'class']) == 1, str(sorted(new_k)))
    check('新增含 1 条 1v1', len([k for k in new_k if k[0] == 'one']) == 1, str(sorted(new_k)))

    bs, ds = base['summary'], d['summary']
    check('课时增量=4', abs((ds['hours_done'] - bs['hours_done']) - 4) < 0.01,
          '%s→%s' % (bs['hours_done'], ds['hours_done']))
    check('到场人次增量=2', ds['attended_person_times'] - bs['attended_person_times'] == 2,
          '%s→%s' % (bs['attended_person_times'], ds['attended_person_times']))
    check('请假人次增量=1', ds['absent_person_times'] - bs['absent_person_times'] == 1,
          '%s→%s' % (bs['absent_person_times'], ds['absent_person_times']))
    check('工资增量>0', ds['salary_done'] - bs['salary_done'] > 0,
          '%s→%s' % (bs['salary_done'], ds['salary_done']))
    check('无缺费率课次', ds['fee_missing'] == 0, str(ds['fee_missing']))

    cls = [i for i in d['items'] if i['kind'] == 'class' and i['id'] == created['session']][0]
    one = [i for i in d['items'] if i['kind'] == 'one' and i['id'] == created['sched']][0]
    check('班课到场 1 人（请假剔除）', cls['head_count'] == 1, str(cls['head_count']))
    check('班课请假 1 人', cls['absent_count'] == 1, str(cls['absent_count']))
    check('班课记录覆盖 1/1', cls['record_written'] == 1 and cls['record_total'] == 1,
          '%s/%s' % (cls['record_written'], cls['record_total']))
    check('班课工资已算出', cls['fee']['configured'] and cls['fee']['amount'] > 0,
          '%s / %s' % (cls['fee']['amount'], cls['fee']['formula']))
    check('请假学生无记录（未拆条）',
          len([m for m in cls['members'] if m['student_id'] == 62 and not m['record_id']]) == 1,
          str([(m['student_id'], m.get('record_id')) for m in cls['members']]))
    check('1v1 成员 1 人', len(one['members']) == 1, str(len(one['members'])))
    check('1v1 未写记录进 missing',
          any(x['id'] == created['sched'] and x['kind'] == 'one' for x in ds['missing_records']),
          str(ds['missing_records']))

    # ---------- 筛选（均按基线差值） ----------
    d79 = overview('&student_id=79')
    check('学生 79 增量 2 条', len(keyset(d79) - keyset(base79)) == 2,
          str(sorted(keyset(d79) - keyset(base79))))
    d62 = overview('&student_id=62')
    new62 = keyset(d62) - keyset(base62)
    check('学生 62 增量 1 条（班课）', len(new62) == 1 and list(new62)[0][0] == 'class',
          str(sorted(new62)))
    check('学生 62 在该班课记录未写',
          any(x['id'] == created['session'] for x in d62['summary']['missing_records']),
          str(d62['summary']['missing_records']))
    d43 = overview('&institution_id=43')
    check('机构 43 增量 2 条', len(keyset(d43) - keyset(base43)) == 2,
          str(sorted(keyset(d43) - keyset(base43))))
    d45 = overview('&institution_id=45')
    check('机构 45 无探针新增', len(keyset(d45) - keyset(base45)) == 0,
          str(sorted(keyset(d45) - keyset(base45))))

    # ---------- 区间隔离 ----------
    s, dout = req('GET', '/api/month-overview?start=2026-11-01&end=2026-11-30')
    names = [i['course_name'] for i in dout['items']]
    check('11 月不含 12 月探针课', not any('月度探针' in (n or '') for n in names), str(names))

    # ---------- 清理 ----------
    if created['session']:
        st, db = req('DELETE', '/api/class-sessions/%d' % created['session'])
        check('删课次时学习记录被断开关联（不硬删）', st == 200 and db.get('detached_records', 0) >= 1,
              'status=%s body=%s' % (st, str(db)[:80]))
    if created['group']:
        for stu in (62, 79):
            req('DELETE', '/api/class-groups/%d/students/%d' % (created['group'], stu))
        st, body = req('DELETE', '/api/class-groups/%d' % created['group'])
        check('移除成员后班级可删（不再 409）', st == 200, 'status=%s body=%s' % (st, str(body)[:80]))
    if created['sched']:
        req('DELETE', '/api/schedule/%d' % created['sched'])

    after = overview()
    left = [i['course_name'] for i in after['items'] if '月度探针' in (i['course_name'] or '')]
    check('清理后无残留', left == [], str(left))
    check('课次回到基线', len(keyset(after)) == len(base_k),
          '%d→%d' % (len(base_k), len(keyset(after))))

    # 断开关联的学习记录是「留数据不留悬空」，探针自己造的那几条要按 id 删掉
    for rid in made_record_ids:
        req('DELETE', '/api/study-records/%d' % rid)
    s, d2 = req('GET', '/api/study-records?start=2026-12-01&end=2026-12-31')
    check('探针学习记录已删净',
          not any('月度探针' in (r.get('course_name') or '') for r in d2), str(len(d2)))

    print('\n=== 结果：%d/%d 通过 ===' % (len(OK), len(OK) + len(BAD)))
    if BAD:
        print('失败项：', BAD)


if __name__ == '__main__':
    main()
