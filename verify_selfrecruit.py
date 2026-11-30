"""自招销课：真实启动服务并验证（造数据 -> 核对数字 -> 清理临时数据）。"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

BASE = 'http://127.0.0.1:5010'
ROOT = os.path.dirname(os.path.abspath(__file__))
TEST_NAME = '验证-自招学生'
WARN_NAME = '验证-自招预警学生'


def req(path, method='GET', data=None):
    body = json.dumps(data, ensure_ascii=False).encode('utf-8') if data is not None else None
    headers = {'Content-Type': 'application/json'} if body else {}
    r = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def jreq(path, method='GET', data=None):
    st, raw = req(path, method, data)
    return st, json.loads(raw.decode('utf-8'))


def salary_now():
    today = date.today()
    st, d = jreq('/api/salary/summary?window=month&year=%d&month=%d' %
                 (today.year, today.month))
    assert st == 200, ('工资统计接口失败', st, d)
    return d


def find_student(items, sid):
    for x in items:
        if x['id'] == sid:
            return x
    return None


# 启动前确认端口空闲；若已被占用则报错退出，不杀任何已有进程
_probe = socket.socket()
_in_use = _probe.connect_ex(('127.0.0.1', 5010)) == 0
_probe.close()
if _in_use:
    print('RUN_FAIL: 端口 5010 已被占用，为避免影响已有服务不启动，也不终止它。')
    sys.exit(2)

proc = subprocess.Popen([sys.executable, 'app.py'], cwd=ROOT,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
created = []
orig_rate = None   # 用户真实自招费率，测试期间临时改，结束时必须原样恢复
try:
    ready = False
    for _ in range(60):
        try:
            with urllib.request.urlopen(BASE + '/api/health', timeout=1) as r:
                if r.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.25)
    if not ready:
        out = proc.stdout.read().decode('utf-8', 'replace') if proc.poll() is not None else '(进程仍在运行)'
        raise RuntimeError('服务未能启动：' + out)
    print('[1] 服务启动 /api/health ->', jreq('/api/health')[0])

    # 幂等：清理历史失败轮次遗留的同名临时学生（仅本脚本造的数据）
    st, prev = jreq('/api/self-recruit/summary')
    assert st == 200, ('汇总接口失败', st, prev)
    for x in prev['items']:
        if x['name'] in (TEST_NAME, WARN_NAME):
            jreq('/api/self-recruit/students/%d' % x['id'], 'DELETE')

    baseline = salary_now()
    print('[2] 工资统计基线: 完成课时=%s h, 工资总额=¥%s, 机构数=%d' %
          (baseline['total_hours'], baseline['total_salary'], len(baseline['by_institution'])))

    # 费率是用户真实配置，不能假定为 200；先记下现值，测试期间临时设 200，结束时恢复
    st, cfg = jreq('/api/self-recruit/rate')
    assert st == 200, ('费率接口失败', st, cfg)
    orig_rate = cfg['rate']
    print('[3] 课时费接口: 当前=¥%s/次（测试期间临时设为 200，结束后恢复）' % orig_rate)
    st, rate = jreq('/api/self-recruit/rate', 'PUT', {'rate': 200})
    assert st == 200 and rate['rate'] == 200, ('临时设置费率失败', st, rate)

    # 造 1 个自招学生 + 报 10 次课
    st, stu = jreq('/api/self-recruit/students', 'POST',
                   {'name': TEST_NAME, 'remark': '自动化验证临时数据'})
    assert st == 201, ('建学生失败', st, stu)
    sid = stu['id']
    created.append(sid)
    assert stu['institution_id'] is None and stu['type'] == '自招', '自招学生不应挂机构'
    print('[4] 自招学生:', st, stu)

    st, enr = jreq('/api/self-recruit/enrollments', 'POST',
                   {'student_id': sid, 'total_count': 10})
    assert st == 201 and enr['total_count'] == 10, ('报课失败', st, enr)
    print('[5] 报课:', st, enr)

    # 排 3 节完成课（自招用 institution_id=0 哨兵）
    # 日期必须落在当月：工资口径是 [月初, 下月初) 的纯日期区间（不含"≤今天"限制），
    # 旧写法用 today+i，月末跑时后两天落进下月，8h 断言必挂（2026-11-30 连挂三次）。
    today = date.today()
    month_first = today.replace(day=1)
    class_ids = []
    for i in range(3):
        st, cl = jreq('/api/schedule', 'POST', {
            'date': (month_first + timedelta(days=i)).isoformat(),
            'institution_id': 0,
            'student_id': sid,
            'course_name': '验证销课',
            'hours': 2,
            'status': '完成',
            'note': '自动化验证',
        })
        assert st == 201, ('排课失败', st, cl)
        assert cl['institution_name'] is None, '自招课不应关联真实机构'
        class_ids.append(cl['id'])
    print('[6] 3 节完成课:', st, 'ids=', class_ids)

    # 核心数字
    st, summary = jreq('/api/self-recruit/summary')
    assert st == 200
    item = find_student(summary['items'], sid)
    assert item is not None, '汇总里找不到自招学生'
    key = {k: item[k] for k in ('total_enrolled', 'completed_count', 'remaining',
                                'pending_fee', 'warning_level', 'need_renew')}
    print('[7] 关键接口数字 /api/self-recruit/summary ->', json.dumps(key, ensure_ascii=False))
    assert item['total_enrolled'] == 10, '报课次数应为 10'
    assert item['completed_count'] == 3, '已完成应为 3'
    assert item['remaining'] == 7, '剩余课时应为 7'
    assert item['pending_fee'] == 1400.0, '待销课费应为 1400'
    assert item['warning_level'] == 'ok', '剩余 7 不应预警'
    print('    实测示例：报课 10，已完成 3，剩余 10-3=7，待销课费 7×200=1400 元')

    # 预警：剩余 1 -> warn；改报课为 1 后剩余 0 -> danger
    st, wstu = jreq('/api/self-recruit/students', 'POST', {'name': WARN_NAME})
    assert st == 201
    wid = wstu['id']
    created.append(wid)
    jreq('/api/self-recruit/enrollments', 'POST', {'student_id': wid, 'total_count': 2})
    jreq('/api/schedule', 'POST', {
        'date': today.isoformat(), 'institution_id': 0, 'student_id': wid,
        'course_name': '验证预警', 'hours': 2, 'status': '完成'})
    st, s2 = jreq('/api/self-recruit/summary')
    w = find_student(s2['items'], wid)
    print('[8] 预警(剩余1):', w['remaining'], w['warning_level'])
    assert w['remaining'] == 1 and w['warning_level'] == 'warn'
    wenr = w['enrollments'][0]
    st, _ = jreq('/api/self-recruit/enrollments/%d' % wenr['id'], 'PUT', {'total_count': 1})
    st, s3 = jreq('/api/self-recruit/summary')
    w = find_student(s3['items'], wid)
    print('[9] 预警(剩余0):', w['remaining'], w['warning_level'], 'fee=', w['pending_fee'])
    assert w['remaining'] == 0 and w['warning_level'] == 'danger' and w['pending_fee'] == 0

    # 互不干扰：代课学生不能用机构 0；自招学生挂真实机构会被强制改成 0。
    # 不硬编码 id：从库里取真实机构与真实代课学生，取不到就明确跳过，不做假通过的断言。
    st, insts = jreq('/api/institutions')
    real_inst = insts[0]['id'] if (st == 200 and insts) else None
    st, all_stu = jreq('/api/students')
    proxy = next((x for x in all_stu if (x.get('type') or '') != '自招'), None) if st == 200 else None

    if proxy and real_inst:
        st, bad = jreq('/api/schedule', 'POST', {
            'date': today.isoformat(), 'institution_id': 0, 'student_id': proxy['id'],
            'course_name': '违规验证', 'hours': 2, 'status': '完成'})
        print('[10] 代课学生挂机构0 ->', st, bad.get('error'))
        assert st == 400 and '机构' in (bad.get('error') or ''), \
            ('代课学生不该能用机构 0', st, bad)
    else:
        print('[10] 跳过：库内无真实机构或代课学生，无法验证该互斥')

    if real_inst:
        st, bad2 = jreq('/api/schedule', 'POST', {
            'date': today.isoformat(), 'institution_id': real_inst, 'student_id': sid,
            'course_name': '违规验证', 'hours': 2, 'status': '完成'})
        print('[11] 自招学生挂真实机构 ->', st, 'institution_id=', bad2.get('institution_id'))
        assert st == 201 and bad2['institution_id'] == 0, ('自招排课应强制机构 0', st, bad2)
        jreq('/api/schedule/%d' % bad2['id'], 'DELETE')
        class_ids.append(bad2['id'])
    else:
        print('[11] 跳过：库内无真实机构，无法验证该互斥')

    # 工资统计：机构行不受自招课影响；自招课单独成行计入总额（口径：自招收入不再漏账）
    def org_rows(s):
        return [x for x in s['by_institution'] if x['institution_id'] != 0]

    def sr_row(s):
        rows = [x for x in s['by_institution'] if x['institution_id'] == 0]
        return rows[0] if rows else None

    after = salary_now()
    print('[12] 工资统计（造完自招课后）: 完成课时=%s h, 工资总额=¥%s, 行数=%d' %
          (after['total_hours'], after['total_salary'], len(after['by_institution'])))
    assert org_rows(after) == org_rows(baseline), '机构工资明细发生变化'

    b_sr, a_sr = sr_row(baseline), sr_row(after)
    b_hours = b_sr['hours'] if b_sr else 0.0
    a_hours = a_sr['hours'] if a_sr else 0.0
    print('    自招行课时 基线=%s -> 现在=%s（本脚本造 3×2h + 预警 2h = 8h）' %
          (b_hours, a_hours))
    assert round(a_hours - b_hours, 2) == 8.0, '自招课时未按 8h 计入工资行'
    assert round(after['total_hours'] - baseline['total_hours'], 2) == 8.0, '总额未包含自招课时'
    assert round(after['total_salary'] - baseline['total_salary'], 2) == 8.0 * 200, \
        '自招工资未按自招费率计入总额'
    assert all(TEST_NAME not in (x.get('name') or '') and WARN_NAME not in (x.get('name') or '')
               for x in after['by_institution']), '自招学生被当成机构行统计'

    # 清理仅本脚本创建的临时数据（删除学生会级联其报课与排课）
    for x in created:
        st, res = jreq('/api/self-recruit/students/%d' % x, 'DELETE')
        assert st == 200, ('清理失败', st, res)
    created_ok = list(created)   # 先留存，供下面的残留检查使用
    st, final = jreq('/api/self-recruit/summary')
    assert not any(i['id'] in created_ok for i in final['items']), '临时学生未清理干净'
    created.clear()              # 已删干净，finally 兜底不必再删
    cleaned_salary = salary_now()
    assert cleaned_salary == baseline, '清理后工资统计未恢复基线'
    print('[13] 临时数据已清理；工资统计恢复基线')

    print('ALL_VERIFY_OK')
finally:
    # 先把用户原本的费率写回去，再停服务；恢复失败不能让异常盖掉原始错误
    if orig_rate is not None:
        try:
            jreq('/api/self-recruit/rate', 'PUT', {'rate': orig_rate})
            print('[恢复] 自招费率已还原为 ¥%s/次' % orig_rate)
        except Exception as e:
            print('[警告] 自招费率未能自动还原（原值 %s）：%s' % (orig_rate, e))
    # 断言中途失败时正文的清理段不会执行，临时学生与排课会留在库里，
    # 而当日备份一旦拍在这批残留上，之后每次启动都会报「行数骤降」。所以这里兜底再删一遍。
    for x in created:
        try:
            st, res = jreq('/api/self-recruit/students/%d' % x, 'DELETE')
            if st != 200:
                print('[警告] 断言失败后清理临时学生 %d 未成功：%s %s' % (x, st, res))
            else:
                print('[兜底清理] 已删除临时学生 %d' % x)
        except Exception as e:
            print('[警告] 断言失败后清理临时学生 %d 异常：%s' % (x, e))
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
