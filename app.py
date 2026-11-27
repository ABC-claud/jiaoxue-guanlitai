"""教学管理工作台 - Flask 应用入口。"""
import csv
import json
import os
import shutil
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO

from flask import Flask, jsonify, request, send_from_directory, send_file
from PIL import Image, ImageDraw, ImageFont
import sqlite3

from db import init_db, DB_PATH, DATA_DIR

app = Flask(__name__)

# 启动时初始化数据库（幂等，重复启动不报错）
init_db()


def auto_backup(retention_days=14):
    """启动自动备份：复制 teaching.db 到 data/backups/YYYY-MM-DD.db，清理超过 retention_days 天的旧备份。

    - 按天命名，同一天多次启动会覆盖当天备份（避免堆积）。
    - 备份失败不阻断启动（打印告警继续），数据安全由 git 与手动备份兜底。
    """
    if not os.path.isfile(DB_PATH):
        return
    backup_dir = os.path.join(DATA_DIR, 'backups')
    os.makedirs(backup_dir, exist_ok=True)
    try:
        today_name = date.today().isoformat() + '.db'
        shutil.copy2(DB_PATH, os.path.join(backup_dir, today_name))
        # 清理超过保留期的旧备份（只清 data/backups 下 .db，不碰手动备份目录外的文件）
        cutoff = date.today() - timedelta(days=retention_days)
        for fn in os.listdir(backup_dir):
            if not fn.endswith('.db'):
                continue
            try:
                d = date.fromisoformat(fn[:-3])
            except ValueError:
                continue
            if d < cutoff:
                os.remove(os.path.join(backup_dir, fn))
    except OSError as e:
        print(f'[备份告警] 启动自动备份失败：{e}')


auto_backup()


@app.route('/api/health')
def health():
    return jsonify({'status': 'ok'})


@app.route('/')
def index():
    return send_from_directory(app.root_path, 'index.html')


@app.route('/index.js')
def index_script():
    return send_from_directory(app.root_path, 'index.js')


@app.route('/api/dashboard')
def api_dashboard():
    """工作台首页聚合：复用现有列表/统计接口的查询与口径，只读现有 7 张表。"""
    today = date.today()
    now_s = today.isoformat()
    monday = today - timedelta(days=today.weekday())
    week_start, week_end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()

    schedule = json.loads(api_schedule_list().get_data(as_text=True))
    records = json.loads(api_study_records_list().get_data(as_text=True))
    salary = json.loads(api_salary_summary().get_data(as_text=True))
    self_recruit = json.loads(api_self_recruit_students().get_data(as_text=True))

    week_schedule = [x for x in schedule
                     if week_start <= str(x.get('date') or '') <= week_end]
    today_schedule = [x for x in week_schedule if x.get('date') == now_s]
    pending_homework = [x for x in records
                        if x.get('homework_status') != '全部完成']

    return jsonify({
        'today': now_s,
        'week': [week_start, week_end],
        'today_schedule': today_schedule,
        'week_schedule': week_schedule,
        'pending_homework': pending_homework,
        'renewal_warnings': [x for x in self_recruit['items'] if x.get('need_renew')],
        'salary': {
            'period': salary['period'],
            'total_hours': salary['total_hours'],
            'total_salary': salary['total_salary'],
            'by_institution': salary['by_institution'],
        },
        'warning_threshold': self_recruit['warning_threshold'],
    })


# ==================== 排课与工资统计（新增功能，数据层 7 张表不变） ====================

def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _list(rows):
    return [dict(r) for r in rows]


@app.route('/schedule')
@app.route('/schedule.html')
def schedule_page():
    return send_from_directory(app.root_path, 'schedule.html')


@app.route('/schedule.js')
def schedule_script():
    return send_from_directory(app.root_path, 'schedule.js')


# ---------- 机构（排课配色与工资课时费来源） ----------
@app.route('/api/institutions')
def api_institutions():
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(
            'SELECT id,name,hourly_rate,default_hours FROM institutions ORDER BY id').fetchall()))
    finally:
        conn.close()


@app.route('/api/institutions', methods=['POST'])
def api_institution_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    try:
        rate = _req_number(d.get('hourly_rate', 200), 'hourly_rate', minimum=0)
        default_hours = _req_number(d.get('default_hours', 2), 'default_hours', minimum=0)
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            'INSERT INTO institutions(name,hourly_rate,default_hours) VALUES(?,?,?)',
            (name, rate, default_hours))
        conn.commit()
        row = conn.execute(
            'SELECT id,name,hourly_rate,default_hours FROM institutions WHERE id=?',
            (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/institutions/<int:iid>', methods=['PUT'])
def api_institution_update(iid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM institutions WHERE id=?', (iid,)).fetchone()
        if row is None:
            return jsonify({'error': '机构不存在'}), 404
        name = d.get('name', row['name'])
        try:
            rate = _req_number(d.get('hourly_rate', row['hourly_rate']), 'hourly_rate', minimum=0)
            hours = _req_number(d.get('default_hours', row['default_hours']), 'default_hours', minimum=0)
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        conn.execute('UPDATE institutions SET name=?,hourly_rate=?,default_hours=? WHERE id=?',
                     (name, rate, hours, iid))
        conn.commit()
        return jsonify({'id': iid, 'name': name, 'hourly_rate': rate, 'default_hours': hours})
    finally:
        conn.close()


# ---------- 学生（排课关联） ----------
@app.route('/api/students')
def api_students():
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(
            'SELECT id,name,type,institution_id,remark FROM students ORDER BY id').fetchall()))
    finally:
        conn.close()


@app.route('/api/students', methods=['POST'])
def api_student_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            'INSERT INTO students(name,type,institution_id,remark) VALUES(?,?,?,?)',
            (name, d.get('type', '代课'), d.get('institution_id'), d.get('remark', '')))
        conn.commit()
        row = conn.execute('SELECT id,name,type,institution_id,remark FROM students WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


# ---------- 排课增删改查 ----------
_SCHEDULE_SELECT = '''SELECT s.*, i.name AS institution_name, st.name AS student_name
    FROM schedule s
    LEFT JOIN institutions i ON i.id = s.institution_id
    LEFT JOIN students st ON st.id = s.student_id '''


@app.route('/api/schedule')
def api_schedule_list():
    start = request.args.get('start')
    end = request.args.get('end')
    sql = _SCHEDULE_SELECT + ' WHERE 1=1'
    params = []
    if start:
        sql += ' AND s.date >= ?'
        params.append(start)
    if end:
        sql += ' AND s.date <= ?'
        params.append(end)
    sql += ' ORDER BY s.date, s.id'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/schedule', methods=['POST'])
def api_schedule_create():
    d = request.get_json(force=True) or {}
    if not d.get('date'):
        return jsonify({'error': 'date 必填'}), 400
    status = d.get('status', '完成')
    if status not in ('完成', '请假', '取消'):
        return jsonify({'error': 'status 只能是 完成/请假/取消'}), 400
    try:
        hours = _req_number(d.get('hours', 2), 'hours', minimum=0)
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        student_id = None
        if d.get('student_id') not in (None, ''):
            try:
                student_id = _req_int(d.get('student_id'), 'student_id')
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
        inst_id, err = _resolve_institution_for_student(conn, student_id, d.get('institution_id'))
        if err:
            return jsonify({'error': err}), 400
        cur = conn.execute(
            '''INSERT INTO schedule(date,institution_id,student_id,course_name,hours,status,note)
               VALUES(?,?,?,?,?,?,?)''',
            (d['date'], inst_id, student_id, d.get('course_name', ''),
             hours, status, d.get('note', '')))
        conn.commit()
        row = conn.execute(_SCHEDULE_SELECT + ' WHERE s.id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/schedule/<int:sid>', methods=['PUT'])
def api_schedule_update(sid):
    d = request.get_json(force=True) or {}
    allowed = ('date', 'institution_id', 'student_id', 'course_name', 'hours', 'status', 'note')
    fields = {k: d[k] for k in allowed if k in d}
    if 'status' in fields and fields['status'] not in ('完成', '请假', '取消'):
        return jsonify({'error': 'status 只能是 完成/请假/取消'}), 400
    if 'hours' in fields:
        try:
            fields['hours'] = _req_number(fields['hours'], 'hours', minimum=0)
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        if 'student_id' in fields or 'institution_id' in fields:
            old = conn.execute('SELECT student_id,institution_id FROM schedule WHERE id=?',
                               (sid,)).fetchone()
            if old is None:
                return jsonify({'error': '排课不存在'}), 404
            sv = fields.get('student_id', old['student_id'])
            try:
                fields['student_id'] = _req_int(sv, 'student_id') if sv not in (None, '') else None
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
            inst_id, err = _resolve_institution_for_student(
                conn, fields['student_id'], fields.get('institution_id', old['institution_id']))
            if err:
                return jsonify({'error': err}), 400
            fields['institution_id'] = inst_id
        if fields:
            sets = ','.join(k + '=?' for k in fields)
            conn.execute('UPDATE schedule SET ' + sets + ' WHERE id=?',
                         list(fields.values()) + [sid])
            conn.commit()
        row = conn.execute(_SCHEDULE_SELECT + ' WHERE s.id=?', (sid,)).fetchone()
        if row is None:
            return jsonify({'error': '排课不存在'}), 404
        return jsonify(dict(row))
    finally:
        conn.close()


@app.route('/api/schedule/<int:sid>/status', methods=['PATCH'])
def api_schedule_status(sid):
    d = request.get_json(force=True) or {}
    status = d.get('status')
    if status not in ('完成', '请假', '取消'):
        return jsonify({'error': 'status 只能是 完成/请假/取消'}), 400
    conn = _conn()
    try:
        cur = conn.execute('UPDATE schedule SET status=? WHERE id=?', (status, sid))
        if cur.rowcount == 0:
            return jsonify({'error': '排课不存在'}), 404
        conn.commit()
        return jsonify({'id': sid, 'status': status})
    finally:
        conn.close()


@app.route('/api/schedule/<int:sid>', methods=['DELETE'])
def api_schedule_delete(sid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM schedule WHERE id=?', (sid,))
        if cur.rowcount == 0:
            return jsonify({'error': '排课不存在'}), 404
        conn.commit()
        return jsonify({'deleted': sid})
    finally:
        conn.close()


# ---------- 工资统计：仅 status='完成' 计入课时与工资 ----------
@app.route('/api/salary/summary')
def api_salary_summary():
    window = request.args.get('window', 'month')
    today = date.today()
    try:
        year = int(request.args.get('year', today.year))
    except (TypeError, ValueError):
        year = today.year
    try:
        month = int(request.args.get('month', today.month))
    except (TypeError, ValueError):
        month = today.month

    if window == 'month':
        if month < 1 or month > 12:
            return jsonify({'error': 'month 必须是 1-12'}), 400
        start = '%04d-%02d-01' % (year, month)
        ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
        end = '%04d-%02d-01' % (ny, nm)
        period = '%04d-%02d' % (year, month)
    else:
        start = '%04d-01-01' % year
        end = '%04d-01-01' % (year + 1)
        period = '%04d' % year

    conn = _conn()
    try:
        rows = conn.execute('''
            SELECT i.id AS institution_id, i.name, i.hourly_rate,
                   COALESCE(SUM(CASE WHEN s.status='完成' THEN s.hours ELSE 0 END),0) AS hours,
                   COALESCE(SUM(CASE WHEN s.status='完成' THEN 1 ELSE 0 END),0) AS completed_count
            FROM institutions i
            LEFT JOIN schedule s ON s.institution_id=i.id AND s.institution_id<>0
                 AND s.date>=? AND s.date<?
            GROUP BY i.id ORDER BY i.id''', (start, end)).fetchall()
        items = []
        total_hours = 0.0
        total_salary = 0.0
        for r in rows:
            hours = round(float(r['hours']), 2)
            rate = float(r['hourly_rate'])
            salary = round(hours * rate, 2)
            items.append({'institution_id': r['institution_id'], 'name': r['name'],
                          'hourly_rate': rate, 'hours': hours,
                          'completed_count': int(r['completed_count']), 'salary': salary})
            total_hours = round(total_hours + hours, 2)
            total_salary = round(total_salary + salary, 2)
        return jsonify({'window': window, 'period': period, 'range': [start, end],
                        'total_hours': total_hours, 'total_salary': total_salary,
                        'by_institution': items})
    finally:
        conn.close()


# ==================== 学习记录 + 周长图导出（数据层沿用已有 7 张表） ====================
# study_records 已有 date/student_id/course_name/content/homework/homework_status 字段，
# 无需改动表结构；作业状态取值在接口层限定为下列三态。
HOMEWORK_STATUSES = ('全部完成', '部分完成', '没有写')
_STUDY_SELECT = '''SELECT sr.*, st.name AS student_name
    FROM study_records sr
    LEFT JOIN students st ON st.id = sr.student_id '''


def _week_range(start=None, end=None):
    """未指定区间时取本周一~周日。"""
    if start and end:
        return start, end
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def _like_pattern(q):
    return '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


# ---------- 课程目录管理 ----------
@app.route('/api/courses')
def api_courses_list():
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(
            'SELECT id,name,content FROM courses ORDER BY name,id').fetchall()))
    finally:
        conn.close()


@app.route('/api/courses/search')
def api_courses_search():
    """课程名称搜索联想：按名称从 courses 表匹配。"""
    q = request.args.get('q', '').strip()
    conn = _conn()
    try:
        if q:
            rows = conn.execute(
                "SELECT id,name,content FROM courses WHERE name LIKE ? ESCAPE '\\' "
                'ORDER BY name,id LIMIT 20', (_like_pattern(q),)).fetchall()
        else:
            rows = conn.execute(
                'SELECT id,name,content FROM courses ORDER BY name,id LIMIT 20').fetchall()
        return jsonify(_list(rows))
    finally:
        conn.close()


@app.route('/api/courses', methods=['POST'])
def api_course_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': '课程名称必填'}), 400
    conn = _conn()
    try:
        try:
            cur = conn.execute('INSERT INTO courses(name,content) VALUES(?,?)',
                               (name, str(d.get('content') or '')))
        except sqlite3.IntegrityError:
            return jsonify({'error': '课程名称已存在'}), 400
        conn.commit()
        row = conn.execute('SELECT id,name,content FROM courses WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/courses/<int:cid>', methods=['PUT'])
def api_course_update(cid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM courses WHERE id=?', (cid,)).fetchone()
        if row is None:
            return jsonify({'error': '课程不存在'}), 404
        name = str(d.get('name', row['name'])).strip()
        if not name:
            return jsonify({'error': '课程名称必填'}), 400
        content = d.get('content', row['content'])
        try:
            conn.execute('UPDATE courses SET name=?,content=? WHERE id=?',
                         (name, content, cid))
        except sqlite3.IntegrityError:
            return jsonify({'error': '课程名称已存在'}), 400
        conn.commit()
        return jsonify({'id': cid, 'name': name, 'content': content})
    finally:
        conn.close()


@app.route('/api/courses/<int:cid>', methods=['DELETE'])
def api_course_delete(cid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM courses WHERE id=?', (cid,))
        if cur.rowcount == 0:
            return jsonify({'error': '课程不存在'}), 404
        conn.commit()
        return jsonify({'deleted': cid})
    finally:
        conn.close()


# ---------- 学习记录增删改查 ----------
def _record_payload(d, row=None):
    """构造学习记录字段；返回 (payload, error)。"""
    def pick(key, default=''):
        if key in d:
            return d[key]
        return row[key] if row is not None else default

    date_s = str(pick('date') or '').strip()
    course_name = str(pick('course_name') or '').strip()
    status = pick('homework_status', '全部完成')
    if not date_s:
        return None, '日期必填'
    if not course_name:
        return None, '课程名称必填'
    if status not in HOMEWORK_STATUSES:
        return None, '作业状态只能是 全部完成/部分完成/没有写'
    sid = pick('student_id')
    try:
        sid = int(sid) if sid not in (None, '') else None
    except (TypeError, ValueError):
        return None, '学生 id 不合法'
    schedule_id = pick('schedule_id')
    try:
        schedule_id = int(schedule_id) if schedule_id not in (None, '') else None
    except (TypeError, ValueError):
        return None, '关联排课 id 不合法'
    payload = {
        'date': date_s,
        'student_id': sid,
        'course_name': course_name,
        'content': str(pick('content') or ''),
        'homework': str(pick('homework') or ''),
        'homework_status': status,
        'schedule_id': schedule_id,
    }
    return payload, None


@app.route('/api/study-records')
def api_study_records_list():
    start = request.args.get('start')
    end = request.args.get('end')
    student_id = request.args.get('student_id')
    sql = _STUDY_SELECT + ' WHERE 1=1'
    params = []
    if start:
        sql += ' AND sr.date>=?'
        params.append(start)
    if end:
        sql += ' AND sr.date<=?'
        params.append(end)
    if student_id:
        try:
            params.append(int(student_id))
            sql += ' AND sr.student_id=?'
        except (TypeError, ValueError):
            pass
    sql += ' ORDER BY sr.date, sr.id'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/study-records', methods=['POST'])
def api_study_record_create():
    d = request.get_json(force=True) or {}
    payload, err = _record_payload(d)
    if err:
        return jsonify({'error': err}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            '''INSERT INTO study_records(schedule_id,date,student_id,course_name,
               content,homework,homework_status) VALUES(?,?,?,?,?,?,?)''',
            (payload['schedule_id'], payload['date'], payload['student_id'],
             payload['course_name'], payload['content'], payload['homework'],
             payload['homework_status']))
        conn.commit()
        row = conn.execute(_STUDY_SELECT + ' WHERE sr.id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/study-records/<int:rid>', methods=['PUT'])
def api_study_record_update(rid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM study_records WHERE id=?', (rid,)).fetchone()
        if row is None:
            return jsonify({'error': '学习记录不存在'}), 404
        payload, err = _record_payload(d, row)
        if err:
            return jsonify({'error': err}), 400
        conn.execute(
            '''UPDATE study_records SET date=?,student_id=?,course_name=?,
               content=?,homework=?,homework_status=? WHERE id=?''',
            (payload['date'], payload['student_id'], payload['course_name'],
             payload['content'], payload['homework'], payload['homework_status'], rid))
        conn.commit()
        updated = conn.execute(_STUDY_SELECT + ' WHERE sr.id=?', (rid,)).fetchone()
        return jsonify(dict(updated))
    finally:
        conn.close()


@app.route('/api/study-records/<int:rid>', methods=['DELETE'])
def api_study_record_delete(rid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM study_records WHERE id=?', (rid,))
        if cur.rowcount == 0:
            return jsonify({'error': '学习记录不存在'}), 404
        conn.commit()
        return jsonify({'deleted': rid})
    finally:
        conn.close()


# ---------- 周长图导出（后端 Pillow 方案） ----------
_FONT_CANDIDATES = [
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\msyhbd.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    r'C:\Windows\Fonts\simsun.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]


def _load_font(size):
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_width(draw, text, font):
    if hasattr(draw, 'textlength'):
        return draw.textlength(text, font=font)
    return draw.textsize(text, font=font)[0]


def _wrap_text(draw, text, font, max_width):
    lines = []
    for para in str(text or '').split('\n'):
        if not para:
            lines.append('')
            continue
        cur = ''
        for ch in para:
            trial = cur + ch
            if cur and _text_width(draw, trial, font) > max_width:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
    return lines or ['']


def _round_rect(draw, box, radius, **kwargs):
    if hasattr(draw, 'rounded_rectangle'):
        draw.rounded_rectangle(box, radius=radius, **kwargs)
    else:
        draw.rectangle(box, **kwargs)


@app.route('/api/study-records/export.png')
def api_study_export_image():
    start, end = _week_range(request.args.get('start'), request.args.get('end'))
    student_id = request.args.get('student_id')
    sql = _STUDY_SELECT + ' WHERE sr.date>=? AND sr.date<=?'
    params = [start, end]
    if student_id:
        try:
            params.append(int(student_id))
            sql += ' AND sr.student_id=?'
        except (TypeError, ValueError):
            pass
    sql += ' ORDER BY sr.date, sr.id'
    conn = _conn()
    try:
        records = _list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()

    student_name = ''
    if student_id:
        try:
            c2 = _conn()
            try:
                r = c2.execute('SELECT name FROM students WHERE id=?',
                               (int(student_id),)).fetchone()
                if r:
                    student_name = r['name']
            finally:
                c2.close()
        except (TypeError, ValueError):
            pass
    if not student_name:
        names = []
        for r in records:
            n = r.get('student_name') or ''
            if n and n not in names:
                names.append(n)
        student_name = '、'.join(names) if names else '全部学生'

    W = 820
    pad = 36
    inner = W - pad * 2
    f_title = _load_font(30)
    f_sub = _load_font(18)
    f_course = _load_font(22)
    f_label = _load_font(16)
    f_body = _load_font(17)
    f_footer = _load_font(14)

    probe = Image.new('RGB', (10, 10))
    pd = ImageDraw.Draw(probe)
    cards = []
    for r in records:
        content_lines = _wrap_text(pd, r.get('content') or '（无）', f_body, inner - 24)
        homework_lines = _wrap_text(pd, r.get('homework') or '（无）', f_body, inner - 24)
        height = (30 + 34 + 26 + 22 + len(content_lines) * 26 +
                  8 + 22 + len(homework_lines) * 26 + 8 + 34 + 18)
        cards.append((r, content_lines, homework_lines, height))

    gap = 16
    H = 170 + sum(c[3] for c in cards) + max(0, len(cards) - 1) * gap + 80
    H = max(H, 420)
    img = Image.new('RGB', (W, H), (245, 247, 251))
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, W, 148], fill=(37, 99, 235))
    draw.text((pad, 28), '学习记录周报', font=f_title, fill='white')
    draw.text((pad, 82), '日期范围：' + start + ' ~ ' + end,
              font=f_sub, fill=(235, 242, 255))
    draw.text((pad, 112), '学生：' + student_name,
              font=f_sub, fill=(235, 242, 255))

    y = 170
    status_colors = {
        '全部完成': ((220, 252, 231), (22, 101, 52)),
        '部分完成': ((254, 243, 199), (146, 64, 14)),
        '没有写': ((229, 231, 235), (75, 85, 99)),
    }
    if not cards:
        _round_rect(draw, [pad, y, W - pad, y + 120], 14,
                    fill='white', outline=(229, 231, 235))
        draw.text((pad + 20, y + 45), '本周暂无学习记录',
                  font=f_course, fill=(107, 114, 128))
    else:
        for idx, (r, clines, hlines, height) in enumerate(cards, 1):
            _round_rect(draw, [pad, y, W - pad, y + height], 14,
                        fill='white', outline=(229, 231, 235))
            x = pad + 18
            yy = y + 16
            draw.text((x, yy), '%02d  %s  %s' %
                      (idx, r.get('date') or '', r.get('course_name') or ''),
                      font=f_course, fill=(31, 41, 55))
            yy += 34
            draw.text((x, yy), '学生：' + (r.get('student_name') or '—'),
                      font=f_label, fill=(107, 114, 128))
            yy += 26
            draw.text((x, yy), '课程内容', font=f_label, fill=(37, 99, 235))
            yy += 22
            for line in clines:
                draw.text((x, yy), line, font=f_body, fill=(31, 41, 55))
                yy += 26
            yy += 8
            draw.text((x, yy), '作业内容', font=f_label, fill=(37, 99, 235))
            yy += 22
            for line in hlines:
                draw.text((x, yy), line, font=f_body, fill=(31, 41, 55))
                yy += 26
            yy += 8
            st = r.get('homework_status') or ''
            bg, fg = status_colors.get(st, ((229, 231, 235), (75, 85, 99)))
            label = '作业状态：' + st
            tw = _text_width(draw, label, f_label)
            _round_rect(draw, [x, yy, x + tw + 20, yy + 28], 14, fill=bg)
            draw.text((x + 10, yy + 2), label, font=f_label, fill=fg)
            y += height + gap

    draw.text((pad, H - 46),
              '教学管理工作台 · 生成于 ' + datetime.now().strftime('%Y-%m-%d %H:%M'),
              font=f_footer, fill=(107, 114, 128))

    buf = BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    filename = '学习记录_%s_%s.png' % (start, end)
    return send_file(buf, mimetype='image/png', as_attachment=True,
                     download_name=filename)


# ---------- 学习记录页面 ----------
@app.route('/study')
@app.route('/study.html')
def study_page():
    return send_from_directory(app.root_path, 'study.html')


@app.route('/study.js')
def study_script():
    return send_from_directory(app.root_path, 'study.js')


# ==================== 自招学生销课（独立体系，不挂机构） ====================
# 说明：students.type='自招' 且 institution_id=NULL。schedule.institution_id 非 NULL，
# 因此自招排课使用哨兵值 0（不可能对应任何真实机构，机构 id 由 AUTOINCREMENT 从 1 开始），
# 这样自招课天然不会 LEFT JOIN 到 institutions，也就不会进入机构工资统计。
# 不改动已有 7 张表结构：报课复用 enrollments，课时费复用 config。
SELF_RECRUIT_TYPE = '自招'
SELF_RECRUIT_INSTITUTION_ID = 0
SELF_RECRUIT_RATE_KEY = 'self_recruit_hourly_rate'
DEFAULT_SELF_RECRUIT_RATE = 200.0
LOW_REMAINING_THRESHOLD_KEY = 'self_recruit_warning_threshold'
LOW_REMAINING_THRESHOLD = 2


class _BadInput(ValueError):
    pass


def _req_int(value, field):
    if value is None or value == '':
        raise _BadInput(field + ' 必填')
    try:
        return int(value)
    except (TypeError, ValueError):
        raise _BadInput(field + ' 必须是整数')


def _req_number(value, field, minimum=None):
    """数值入参校验：接受数字或数字字符串，拒绝非法值与 NaN/Infinity。"""
    if value is None or value == '':
        raise _BadInput(field + ' 必填')
    if isinstance(value, bool):
        raise _BadInput(field + ' 必须是数字')
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise _BadInput(field + ' 必须是数字')
    if num != num or num in (float('inf'), float('-inf')):
        raise _BadInput(field + ' 必须是数字')
    if minimum is not None and num < minimum:
        raise _BadInput(field + ' 不能小于 ' + str(minimum))
    return num


def _resolve_institution_for_student(conn, student_id, inst_raw):
    """自招学生排课强制用哨兵 0；代课学生必须挂真实机构。返回 (机构id, 错误)。"""
    try:
        inst_id = _req_int(inst_raw, 'institution_id')
    except _BadInput as e:
        return None, str(e)
    if student_id is not None:
        stu = conn.execute('SELECT type FROM students WHERE id=?', (student_id,)).fetchone()
        if stu is None:
            return None, '学生不存在'
        if stu['type'] == SELF_RECRUIT_TYPE:
            return SELF_RECRUIT_INSTITUTION_ID, None
    if inst_id == SELF_RECRUIT_INSTITUTION_ID:
        return None, '机构 0 仅供自招学生使用，请选择自招学生'
    if conn.execute('SELECT 1 FROM institutions WHERE id=?', (inst_id,)).fetchone() is None:
        return None, '机构不存在'
    return inst_id, None


def _self_recruit_rate(conn):
    row = conn.execute('SELECT value FROM config WHERE key=?',
                       (SELF_RECRUIT_RATE_KEY,)).fetchone()
    if row is None or row['value'] is None:
        return DEFAULT_SELF_RECRUIT_RATE
    try:
        return float(row['value'])
    except (TypeError, ValueError):
        return DEFAULT_SELF_RECRUIT_RATE


def _low_remaining_threshold(conn):
    """自招预警阈值从 config 表读取；无配置或配置非法时沿用默认 2。"""
    row = conn.execute('SELECT value FROM config WHERE key=?',
                       (LOW_REMAINING_THRESHOLD_KEY,)).fetchone()
    if row is None or row['value'] is None:
        return LOW_REMAINING_THRESHOLD
    try:
        threshold = int(str(row['value']).strip())
    except (TypeError, ValueError):
        return LOW_REMAINING_THRESHOLD
    return threshold if threshold >= 0 else LOW_REMAINING_THRESHOLD


@app.route('/api/self-recruit/warning-threshold')
def api_warning_threshold_get():
    conn = _conn()
    try:
        return jsonify({'threshold': _low_remaining_threshold(conn),
                        'default': LOW_REMAINING_THRESHOLD})
    finally:
        conn.close()


@app.route('/api/self-recruit/warning-threshold', methods=['PUT'])
def api_warning_threshold_set():
    d = request.get_json(force=True) or {}
    try:
        threshold = _req_int(d.get('threshold'), 'threshold')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    if threshold < 0:
        return jsonify({'error': 'threshold 不能为负数'}), 400
    conn = _conn()
    try:
        conn.execute('INSERT OR REPLACE INTO config(key,value) VALUES(?,?)',
                     (LOW_REMAINING_THRESHOLD_KEY, str(threshold)))
        conn.commit()
        return jsonify({'threshold': threshold})
    finally:
        conn.close()


@app.route('/api/self-recruit/rate')
def api_self_recruit_rate_get():
    conn = _conn()
    try:
        return jsonify({'rate': _self_recruit_rate(conn),
                        'default': DEFAULT_SELF_RECRUIT_RATE})
    finally:
        conn.close()


@app.route('/api/self-recruit/rate', methods=['PUT'])
def api_self_recruit_rate_set():
    d = request.get_json(force=True) or {}
    try:
        rate = _req_number(d.get('rate'), 'rate', minimum=0)
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        conn.execute('INSERT OR REPLACE INTO config(key,value) VALUES(?,?)',
                     (SELF_RECRUIT_RATE_KEY, str(rate)))
        conn.commit()
        return jsonify({'rate': rate})
    finally:
        conn.close()


@app.route('/api/self-recruit/students')
@app.route('/api/self-recruit/summary')
def api_self_recruit_students():
    """自招学生总览：报课/完成/剩余/待销课费/预警，销课实时由 schedule 计算。"""
    conn = _conn()
    try:
        rate = _self_recruit_rate(conn)
        threshold = _low_remaining_threshold(conn)
        rows = conn.execute('''
            SELECT st.id, st.name, st.remark,
                   COALESCE(SUM(e.total_count),0) AS total_enrolled,
                   (SELECT COUNT(*) FROM schedule s
                     WHERE s.student_id=st.id AND s.status='完成') AS completed_count
            FROM students st
            LEFT JOIN enrollments e ON e.student_id=st.id
            WHERE st.type=?
            GROUP BY st.id ORDER BY st.id''', (SELF_RECRUIT_TYPE,)).fetchall()
        enr_rows = conn.execute(
            'SELECT id,student_id,total_count,enrolled_at FROM enrollments ORDER BY id').fetchall()
        enr_by_student = {}
        for r in enr_rows:
            enr_by_student.setdefault(r['student_id'], []).append(dict(r))
        items = []
        totals = {'students': 0, 'enrolled': 0, 'completed': 0,
                  'remaining': 0, 'pending_fee': 0.0}
        for r in rows:
            total = int(r['total_enrolled'])
            completed = int(r['completed_count'])
            remaining = total - completed
            fee = round(max(remaining, 0) * rate, 2)
            level = ('danger' if remaining <= 0 else
                     'warn' if remaining <= threshold else 'ok')
            items.append({
                'id': r['id'], 'name': r['name'], 'remark': r['remark'] or '',
                'total_enrolled': total, 'completed_count': completed,
                'remaining': remaining, 'pending_fee': fee,
                'warning_level': level, 'need_renew': level != 'ok',
                'enrollments': enr_by_student.get(r['id'], []),
            })
            totals['students'] += 1
            totals['enrolled'] += total
            totals['completed'] += completed
            totals['remaining'] += remaining
            totals['pending_fee'] = round(totals['pending_fee'] + fee, 2)
        return jsonify({'rate': rate, 'warning_threshold': threshold,
                        'totals': totals, 'items': items})
    finally:
        conn.close()


@app.route('/api/self-recruit/students', methods=['POST'])
def api_self_recruit_student_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            'INSERT INTO students(name,type,institution_id,remark) VALUES(?,?,NULL,?)',
            (name, SELF_RECRUIT_TYPE, str(d.get('remark') or '')))
        conn.commit()
        row = conn.execute('SELECT id,name,type,institution_id,remark FROM students WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/self-recruit/students/<int:sid>', methods=['PUT'])
def api_self_recruit_student_update(sid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM students WHERE id=? AND type=?',
                           (sid, SELF_RECRUIT_TYPE)).fetchone()
        if row is None:
            return jsonify({'error': '自招学生不存在'}), 404
        name = str(d.get('name', row['name'])).strip()
        if not name:
            return jsonify({'error': 'name 必填'}), 400
        remark = str(d.get('remark', row['remark'] or ''))
        conn.execute('UPDATE students SET name=?,remark=? WHERE id=?', (name, remark, sid))
        conn.commit()
        return jsonify({'id': sid, 'name': name, 'type': SELF_RECRUIT_TYPE,
                        'institution_id': None, 'remark': remark})
    finally:
        conn.close()


@app.route('/api/self-recruit/students/<int:sid>', methods=['DELETE'])
def api_self_recruit_student_delete(sid):
    conn = _conn()
    try:
        row = conn.execute('SELECT id FROM students WHERE id=? AND type=?',
                           (sid, SELF_RECRUIT_TYPE)).fetchone()
        if row is None:
            return jsonify({'error': '自招学生不存在'}), 404
        conn.execute('DELETE FROM enrollments WHERE student_id=?', (sid,))
        conn.execute('DELETE FROM schedule WHERE student_id=?', (sid,))
        conn.execute('DELETE FROM students WHERE id=?', (sid,))
        conn.commit()
        return jsonify({'deleted': sid})
    finally:
        conn.close()


@app.route('/api/self-recruit/enrollments')
def api_self_recruit_enrollments():
    sid = request.args.get('student_id')
    conn = _conn()
    try:
        if sid:
            try:
                sid = int(sid)
            except (TypeError, ValueError):
                return jsonify({'error': 'student_id 不合法'}), 400
            rows = conn.execute('SELECT * FROM enrollments WHERE student_id=? ORDER BY id',
                                (sid,)).fetchall()
        else:
            rows = conn.execute('SELECT * FROM enrollments ORDER BY id').fetchall()
        return jsonify(_list(rows))
    finally:
        conn.close()


@app.route('/api/self-recruit/enrollments', methods=['POST'])
def api_self_recruit_enrollment_create():
    d = request.get_json(force=True) or {}
    try:
        sid = _req_int(d.get('student_id'), 'student_id')
        total = _req_int(d.get('total_count'), 'total_count')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    if total <= 0:
        return jsonify({'error': 'total_count 必须大于 0'}), 400
    conn = _conn()
    try:
        stu = conn.execute('SELECT id FROM students WHERE id=? AND type=?',
                           (sid, SELF_RECRUIT_TYPE)).fetchone()
        if stu is None:
            return jsonify({'error': '自招学生不存在'}), 404
        cur = conn.execute(
            'INSERT INTO enrollments(student_id,total_count,enrolled_at) VALUES(?,?,?)',
            (sid, total, date.today().isoformat()))
        conn.commit()
        row = conn.execute('SELECT * FROM enrollments WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/self-recruit/enrollments/<int:eid>', methods=['PUT'])
def api_self_recruit_enrollment_update(eid):
    d = request.get_json(force=True) or {}
    try:
        total = _req_int(d.get('total_count'), 'total_count')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    if total <= 0:
        return jsonify({'error': 'total_count 必须大于 0'}), 400
    conn = _conn()
    try:
        row = conn.execute('''SELECT e.id FROM enrollments e
            JOIN students st ON st.id=e.student_id
            WHERE e.id=? AND st.type=?''', (eid, SELF_RECRUIT_TYPE)).fetchone()
        if row is None:
            return jsonify({'error': '自招报课记录不存在'}), 404
        conn.execute('UPDATE enrollments SET total_count=? WHERE id=?', (total, eid))
        conn.commit()
        return jsonify({'id': eid, 'total_count': total})
    finally:
        conn.close()


@app.route('/api/self-recruit/enrollments/<int:eid>', methods=['DELETE'])
def api_self_recruit_enrollment_delete(eid):
    conn = _conn()
    try:
        row = conn.execute('''SELECT e.id FROM enrollments e
            JOIN students st ON st.id=e.student_id
            WHERE e.id=? AND st.type=?''', (eid, SELF_RECRUIT_TYPE)).fetchone()
        if row is None:
            return jsonify({'error': '自招报课记录不存在'}), 404
        conn.execute('DELETE FROM enrollments WHERE id=?', (eid,))
        conn.commit()
        return jsonify({'deleted': eid})
    finally:
        conn.close()


# ---------- 自招销课页面 ----------
@app.route('/selfrecruit')
@app.route('/selfrecruit.html')
def self_recruit_page():
    return send_from_directory(app.root_path, 'selfrecruit.html')


@app.route('/selfrecruit.js')
def self_recruit_script():
    return send_from_directory(app.root_path, 'selfrecruit.js')


def _selfcheck_sentinel():
    """启动自检：哨兵值语义一致性。

    约定（见上方自招销课段注释）：
      - schedule.institution_id = SELF_RECRUIT_INSTITUTION_ID(0) 表示「无机构」，
        只允许 type='自招' 的学生使用；
      - 自招学生的课，institution_id 必须是 0，不能挂真实机构。

    这两条一旦被违反，按机构分的工资统计虽仍安全（LEFT JOIN 天然排除 0），
    但「总课时 / 总工资」这类不分机构的统计会把自招课混进来。
    因此启动时校验一次，发现问题只告警、不阻塞启动。

    返回 (orphan_ids, leaked_ids)：两类脏数据的 schedule.id 列表。
    """
    conn = _conn()
    try:
        orphan = conn.execute(
            '''SELECT s.id FROM schedule s
               LEFT JOIN students st ON st.id=s.student_id
               WHERE s.institution_id=? AND (st.type IS NULL OR st.type<>?)
               ORDER BY s.id''',
            (SELF_RECRUIT_INSTITUTION_ID, SELF_RECRUIT_TYPE)).fetchall()
        leaked = conn.execute(
            '''SELECT s.id FROM schedule s
               JOIN students st ON st.id=s.student_id
               WHERE st.type=? AND s.institution_id<>?
               ORDER BY s.id''',
            (SELF_RECRUIT_TYPE, SELF_RECRUIT_INSTITUTION_ID)).fetchall()
    finally:
        conn.close()

    orphan_ids = [r['id'] for r in orphan]
    leaked_ids = [r['id'] for r in leaked]
    if orphan_ids:
        print(f'[自检告警] 哨兵0 被非自招学生占用：schedule.id={orphan_ids}')
    if leaked_ids:
        print(f'[自检告警] 自招课挂到了真实机构：schedule.id={leaked_ids}')
    if not orphan_ids and not leaked_ids:
        print('[自检] 哨兵0 语义一致，自招课与机构工资已隔离')
    return orphan_ids, leaked_ids


# ==================== 数据安全：备份与结构化导出 ====================
@app.route('/api/backup', methods=['POST'])
def api_backup():
    """一键备份 teaching.db：在 data/ 下生成带时间戳副本，不覆盖原库。"""
    if not os.path.isfile(DB_PATH):
        return jsonify({'error': '数据库文件不存在'}), 404
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_path = os.path.join(DATA_DIR, 'teaching_%s.db' % stamp)
    n = 1
    while os.path.exists(backup_path):
        backup_path = os.path.join(DATA_DIR, 'teaching_%s_%d.db' % (stamp, n))
        n += 1
    shutil.copy2(DB_PATH, backup_path)
    return jsonify({'backup': os.path.basename(backup_path),
                    'path': backup_path,
                    'size': os.path.getsize(backup_path)}), 201


def _study_rows_for_range(start, end, student_id):
    sql = _STUDY_SELECT + ' WHERE sr.date>=? AND sr.date<=?'
    params = [start, end]
    if student_id:
        try:
            params.append(int(student_id))
            sql += ' AND sr.student_id=?'
        except (TypeError, ValueError):
            pass
    sql += ' ORDER BY sr.date, sr.id'
    conn = _conn()
    try:
        return _list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


@app.route('/api/study-records/export.csv')
def api_study_export_csv():
    start, end = _week_range(request.args.get('start'), request.args.get('end'))
    rows = _study_rows_for_range(start, end, request.args.get('student_id'))
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(['id', 'date', 'student', 'course_name', 'content',
                     'homework', 'homework_status', 'schedule_id'])
    for r in rows:
        writer.writerow([r.get('id'), r.get('date'), r.get('student_name') or '',
                         r.get('course_name') or '', r.get('content') or '',
                         r.get('homework') or '', r.get('homework_status') or '',
                         r.get('schedule_id') if r.get('schedule_id') is not None else ''])
    data = ('\ufeff' + buf.getvalue()).encode('utf-8')
    return send_file(BytesIO(data), mimetype='text/csv; charset=utf-8', as_attachment=True,
                     download_name='学习记录_%s_%s.csv' % (start, end))


@app.route('/api/study-records/export.json')
def api_study_export_json():
    start, end = _week_range(request.args.get('start'), request.args.get('end'))
    rows = _study_rows_for_range(start, end, request.args.get('student_id'))
    payload = {'start': start, 'end': end, 'count': len(rows), 'records': rows}
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')
    return send_file(BytesIO(data), mimetype='application/json; charset=utf-8',
                     as_attachment=True,
                     download_name='学习记录_%s_%s.json' % (start, end))


if __name__ == '__main__':
    _selfcheck_sentinel()
    app.run(host='127.0.0.1', port=5010, debug=False)
