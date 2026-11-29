"""学习记录 + 周长图导出：真实启动服务并验证。

自清理：验证用课程与学习记录（命名前缀「验证-」「验证课程-」）在结束时删除，
重复运行不会因同名课程冲突而 400，也不在库里留残留。
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

BASE = 'http://127.0.0.1:5010'
ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(ROOT, 'data', 'teaching.db')

# 本脚本专用的数据命名前缀：清理只认这个前缀，不碰真实课程
VERIFY_PREFIXES = ('验证-%', '验证课程-%')


def purge_verify_data():
    """删除本脚本造的数据：按命名前缀匹配课程与学习记录，返回删除行数。

    只在验证数据上生效（前缀「验证-」「验证课程-」是本脚本的命名约定），
    真实课程名不带该前缀。
    """
    conn = sqlite3.connect(DB_PATH)
    removed = 0
    try:
        where = ' OR '.join(['course_name LIKE ?'] * len(VERIFY_PREFIXES))
        removed += conn.execute('DELETE FROM study_records WHERE ' + where,
                                VERIFY_PREFIXES).rowcount
        where_c = ' OR '.join(['name LIKE ?'] * len(VERIFY_PREFIXES))
        removed += conn.execute('DELETE FROM courses WHERE ' + where_c,
                                VERIFY_PREFIXES).rowcount
        conn.commit()
    finally:
        conn.close()
    return removed


def req(path, method='GET', data=None):
    body = json.dumps(data, ensure_ascii=False).encode('utf-8') if data is not None else None
    headers = {'Content-Type': 'application/json'} if body else {}
    r = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=15) as resp:
        return resp.status, resp.headers.get('Content-Type', ''), resp.read()


# 启动前先清历史残留：同名课程已存在会让 POST /api/courses 直接 400
print('[0] 启动前清理历史验证数据:', purge_verify_data(), '行')

proc = subprocess.Popen([sys.executable, 'app.py'], cwd=ROOT,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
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
    print('[1] 服务启动 /api/health ->', req('/api/health')[0])

    st, _, raw = req('/api/courses', 'POST', {
        'name': '验证-钢琴基础',
        'content': '标准内容：拜厄练习曲第1-10条；哈农指法练习。'
    })
    course = json.loads(raw)
    print('[2] 课程目录项:', st, course)

    st, _, raw = req('/api/courses/search?q=' + urllib.request.quote('钢琴'))
    hits = json.loads(raw)
    print('[3] 名称搜索匹配:', st, hits)
    assert any(x['id'] == course['id'] for x in hits), '搜索未命中新建课程'

    today = date.today().isoformat()
    payload = {
        'date': today,
        'student_id': None,
        'course_name': hits[0]['name'],
        'content': '标准内容（已修改）：拜厄第1-5条，重点练连奏。',
        'homework': '完成拜厄1-5条并录音',
        'homework_status': '全部完成'
    }
    st, _, raw = req('/api/study-records', 'POST', payload)
    rec = json.loads(raw)
    print('[4] 学习记录:', st, rec)
    assert rec['content'] == payload['content'], '课程内容未保存修改版'
    assert rec['homework_status'] == '全部完成'

    for s in ('部分完成', '没有写', '全部完成'):
        st, _, raw = req('/api/study-records/' + str(rec['id']), 'PUT',
                         {'homework_status': s})
        up = json.loads(raw)
        print('[5] 作业三态保存:', s, '->', up['homework_status'])
        assert up['homework_status'] == s

    monday = date.today() - timedelta(days=date.today().weekday())
    start, end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    st, _, raw = req('/api/study-records?start=' + start + '&end=' + end)
    rows = json.loads(raw)
    print('[6] 周筛选列表:', st, rows)
    assert any(x['id'] == rec['id'] for x in rows)

    st, ct, raw = req('/api/study-records/export.png?start=' + start + '&end=' + end)
    out = Path(ROOT) / 'data' / 'export_verify.png'
    out.write_bytes(raw)
    print('[7] 长图导出:', st, ct, '大小=', len(raw), '字节',
          '路径=', out, 'PNG头正确=', raw[:8] == b'\x89PNG\r\n\x1a\n')
    assert st == 200 and 'image/png' in ct
    assert raw[:8] == b'\x89PNG\r\n\x1a\n'
    print('ALL_VERIFY_OK')
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()
    try:
        print('[清理] 验证课程与学习记录已删除', purge_verify_data(), '行')
    except Exception as e:  # 清理失败不掩盖上面的验证结论
        print('[清理] 失败：', e)
