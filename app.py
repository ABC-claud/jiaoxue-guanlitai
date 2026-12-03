"""教学管理工作台 - Flask 应用入口。"""
import csv
import html as html_lib
import json
import os
import re
import shutil
import time
import urllib.parse
import uuid
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO

from flask import Flask, jsonify, request, send_from_directory, send_file
from PIL import Image, ImageDraw, ImageFont
import sqlite3

from db import init_db, DB_PATH, DATA_DIR

app = Flask(__name__)

# 启动时初始化数据库（幂等，重复启动不报错）
init_db()

# 讲义照片与周报 HTML 都落在 data/ 下，数据库只存相对路径
UPLOAD_DIR = os.path.join(DATA_DIR, 'uploads')
EXPORT_DIR = os.path.join(DATA_DIR, 'exports')


# 启动自动备份的「坏数据保护」口径：下面几张是业务主数据，行数骤降说明数据可能被误清
AUTO_BACKUP_TABLES = ('institutions', 'students', 'schedule', 'study_records', 'enrollments')
AUTO_BACKUP_SHRINK_RATIO = 0.5   # 新库行数不足今日备份的一半，视为骤降
AUTO_BACKUP_SHRINK_MIN_ROWS = 5  # 今日备份该表至少这么多行才参与判定，避免小基数误伤
_AUTO_BACKUP_NAME = re.compile(r'^(\d{4}-\d{2}-\d{2})(?:_\d{6})?$')  # 自动备份文件名格式


def _table_counts(db_path):
    """读核心业务表行数；库损坏或缺表时抛 sqlite3.Error。"""
    conn = sqlite3.connect(db_path)
    try:
        return {t: conn.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0]
                for t in AUTO_BACKUP_TABLES}
    finally:
        conn.close()


def _backup_shrink_reason(new_counts, old_counts):
    """当前库比今日已有备份明显更少时返回原因，否则返回 None。"""
    if sum(old_counts.values()) == 0:
        return None                       # 今日备份本来就是空的，覆盖没有损失
    if sum(new_counts.values()) == 0:
        return '当前库为空，而今日备份有数据'
    shrunk = ['%s %d→%d' % (t, old_counts.get(t, 0), new_counts.get(t, 0))
              for t in AUTO_BACKUP_TABLES
              if old_counts.get(t, 0) >= AUTO_BACKUP_SHRINK_MIN_ROWS
              and new_counts.get(t, 0) < old_counts[t] * AUTO_BACKUP_SHRINK_RATIO]
    return ('行数骤降 ' + '、'.join(shrunk)) if shrunk else None


def _prune_old_backups(backup_dir, retention_days):
    """删除超过保留期的自动备份。

    只认两种文件名：``YYYY-MM-DD.db``（按天备份）和 ``YYYY-MM-DD_HHMMSS.db``（比对失败时的另存）。
    其余如 ``2026-11-28-pre-residue-cleanup.db`` 是手工命名的快照，一律不碰。
    """
    cutoff = date.today() - timedelta(days=retention_days)
    for fn in os.listdir(backup_dir):
        if not fn.endswith('.db'):
            continue
        m = _AUTO_BACKUP_NAME.match(fn[:-3])
        if not m:
            continue
        if date.fromisoformat(m.group(1)) < cutoff:
            try:
                os.remove(os.path.join(backup_dir, fn))
            except OSError as e:
                print('[备份告警] 删除过期备份 %s 失败：%s' % (fn, e))


def auto_backup(retention_days=14):
    """启动自动备份：复制 teaching.db 到 data/backups/YYYY-MM-DD.db，并清理超期备份。

    - 按天命名，同一天多次启动只保留一份。
    - 覆盖前做坏数据保护：今天已有备份、而当前库变空或核心表行数骤降时，拒绝覆盖并告警。
      防的是「用坏数据盖掉好备份」，不是备份写失败。
    - 比对不了（备份文件读不出来）时另存时间戳副本，同样不覆盖。
    - 任何异常都不阻断启动。
    """
    if not os.path.isfile(DB_PATH):
        return
    backup_dir = os.path.join(DATA_DIR, 'backups')
    os.makedirs(backup_dir, exist_ok=True)
    today_path = os.path.join(backup_dir, date.today().isoformat() + '.db')

    try:
        reason = None
        if os.path.isfile(today_path):
            try:
                reason = _backup_shrink_reason(_table_counts(DB_PATH), _table_counts(today_path))
            except sqlite3.Error as e:
                stamp = datetime.now().strftime('%H%M%S')
                side = os.path.join(backup_dir, '%s_%s.db' % (date.today().isoformat(), stamp))
                print('[备份告警] 今日备份无法比对（%s），当前数据另存为 %s，不覆盖原备份'
                      % (e, os.path.basename(side)))
                shutil.copy2(DB_PATH, side)
                _prune_old_backups(backup_dir, retention_days)
                return
        if reason:
            print('[备份告警] 拒绝用当前数据覆盖今日备份 %s：%s。'
                  % (os.path.basename(today_path), reason))
            print('           原备份已完整保留；若确认要覆盖，请手动删除该文件后重启。')
        else:
            shutil.copy2(DB_PATH, today_path)
        _prune_old_backups(backup_dir, retention_days)
    except OSError as e:
        print('[备份告警] 启动自动备份失败：%s' % e)


auto_backup()


@app.errorhandler(404)
def api_not_found(error):
    # 排课/工资页的 api() 直接 res.json()；/api/* 若回 HTML 404，前端会抛
    # 「操作失败：返回不是合法 JSON（HTTP 404）」。缺失接口一律回 JSON。
    if request.path.startswith('/api/'):
        return jsonify({'error': '接口不存在：' + request.path}), 404
    return error


@app.route('/')

def index():
    return send_from_directory(app.root_path, 'index.html')


@app.route('/index.js')
def index_script():
    return send_from_directory(app.root_path, 'index.js')


@app.route('/common.css')
def common_style():
    """五页共用的基础样式（变量/骨架/按钮/徽标/行/指标卡）。"""
    return send_from_directory(app.root_path, 'common.css')


@app.route('/student.html')
def student_page():
    return send_from_directory(app.root_path, 'student.html')


@app.route('/student.js')
def student_script():
    return send_from_directory(app.root_path, 'student.js')


@app.route('/catalog.html')
def catalog_page():
    return send_from_directory(app.root_path, 'catalog.html')


@app.route('/catalog.js')
def catalog_script():
    return send_from_directory(app.root_path, 'catalog.js')


@app.route('/changelog.html')
def changelog_page():
    return send_from_directory(app.root_path, 'changelog.html')


@app.route('/changelog.js')
def changelog_script():
    return send_from_directory(app.root_path, 'changelog.js')


@app.route('/api/changelog')
def api_changelog():
    """返回 CHANGELOG.md 原文与修改时间，供「更新日志」页渲染。

    只读仓库根目录下的固定文件，不接受任何路径参数，避免目录穿越。
    """
    path = os.path.join(app.root_path, 'CHANGELOG.md')
    if not os.path.isfile(path):
        return jsonify({'error': 'CHANGELOG.md 不存在'}), 404
    with open(path, encoding='utf-8') as f:
        text = f.read()
    return jsonify({'text': text,
                    'updated_at': datetime.fromtimestamp(os.path.getmtime(path))
                                          .strftime('%Y-%m-%d %H:%M'),
                    'size': os.path.getsize(path)})


# 进程「跑的是不是磁盘上这份代码」自证用。
# 2026-11-29 两次真实故障（作业状态少「今日布置」、/api/self-recruit/renewals 404）
# 都不是代码错，而是 5010 端口上那个进程还在跑改造前的 app.py。
# 光靠人记「改完要重启」一定复发，所以把「代码比进程新」做成接口能查、启动能拦。
APP_VERSION = '0.3.1'
_PROCESS_STARTED_AT = time.time()


def _code_mtime():
    """需要重启才生效的源码的最新修改时间。

    只算 .py：js/html/css 由 send_from_directory 每次从磁盘读，改完刷新页面就生效，
    算进来会把「改了样式」误判成「跑的是旧代码」，天天误报。
    """
    latest = 0.0
    try:
        for fn in os.listdir(app.root_path):
            if fn.endswith('.py'):
                latest = max(latest, os.path.getmtime(os.path.join(app.root_path, fn)))
    except OSError:
        return 0.0
    return latest


@app.route('/api/health')
def api_health():
    """服务自检：版本、进程启动时间、代码更新时间，以及两者是否倒挂。"""
    code_mtime = _code_mtime()
    stale = code_mtime > _PROCESS_STARTED_AT + 1  # 1s 容差，避开同秒写入的抖动
    return jsonify({
        'status': 'ok',
        'version': APP_VERSION,
        'started_at': datetime.fromtimestamp(_PROCESS_STARTED_AT).strftime('%Y-%m-%d %H:%M:%S'),
        'code_updated_at': (datetime.fromtimestamp(code_mtime).strftime('%Y-%m-%d %H:%M:%S')
                            if code_mtime else None),
        'stale': stale,
        'hint': ('磁盘上的代码比当前进程新，页面可能仍是旧行为，请关闭窗口重跑 run.cmd'
                 if stale else '进程与磁盘代码一致'),
    })


@app.route('/api/dashboard')
def api_dashboard():
    """工作台首页聚合：直连 SQL 聚合，不再内部自调用 4 个路由再 json.loads。

    原先假调 4 个接口会重复建连接、重复序列化，数据量上来会放大；
    口径与各接口保持一致（只读现有 7 张表），写操作仍走各自接口。
    """
    today = date.today()
    now_s = today.isoformat()
    monday = today - timedelta(days=today.weekday())
    week_start, week_end = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    chart_start = (monday - timedelta(days=21)).isoformat()   # 近 4 周（含本周）

    conn = _conn()
    try:
        lessons = _list(conn.execute(
            _SCHEDULE_SELECT + ' WHERE s.date>=? AND s.date<=? ORDER BY s.date, s.id',
            (chart_start, week_end)).fetchall())
        # 今日布置是「刚布置、还没到检查的时候」，不属于未完成：待补作业与
        # 三态分布都排除它，分母也排除；记录列表仍照常显示该状态。
        pending_rows = _list(conn.execute(
            _STUDY_SELECT + " WHERE sr.homework_status NOT IN ('全部完成','今日布置') "
                            'ORDER BY sr.date, sr.id').fetchall())
        hw_rows = conn.execute(
            "SELECT homework_status, COUNT(*) AS n FROM study_records "
            "WHERE homework_status<>'今日布置' GROUP BY homework_status").fetchall()
        salary = _salary_summary_data(conn, 'month', today.year, today.month)
        overview = _self_recruit_overview(conn)
    finally:
        conn.close()

    week_schedule = [x for x in lessons
                     if week_start <= str(x.get('date') or '') <= week_end]
    today_schedule = [x for x in week_schedule if x.get('date') == now_s]
    # 今日指标只算真实占用时段的课；请假/取消单独计数，
    # 否则「今天 10 节全部取消」会在首页显示成「今日排课 10 节」
    today_active = [x for x in today_schedule if x.get('status') in CONFLICT_STATUSES]

    pending_homework = []
    for r in pending_rows:
        try:
            r['overdue_days'] = (today - date.fromisoformat(str(r.get('date')))).days
        except (TypeError, ValueError):
            r['overdue_days'] = None
        pending_homework.append(r)
    # 逾期越久越靠前；日期非法的排最后，不再按 id 顺序糊在一起
    pending_homework.sort(key=lambda r: (r['overdue_days'] is None,
                                         -(r['overdue_days'] or 0),
                                         str(r.get('date') or '')))
    # 首页跟进集合 = 「课时不足」∪「到了回访日」。
    # 以前只取 need_renew，课时充足但该回访的学生根本不会出现在首页，
    # 到期回访等于不可见；这里扩成并集，need_renew 本身语义不动（自招页等仍在用）。
    renewal_warnings = []
    for x in overview['items']:
        overdue_days = None          # 正数=逾期，0=今天到期，None=没设日期/日期非法
        raw_remind = x.get('next_remind_at')
        if raw_remind:
            try:
                gap = (today - date.fromisoformat(str(raw_remind))).days
            except (TypeError, ValueError):
                gap = None
            if gap is not None and gap >= 0:
                overdue_days = gap
        need_renew = bool(x.get('need_renew'))
        is_due = overdue_days is not None
        if not (need_renew or is_due):
            continue
        item = dict(x)
        item['follow'] = ('both' if (need_renew and is_due)
                          else 'renew' if need_renew else 'due')
        item['remind_overdue_days'] = overdue_days
        renewal_warnings.append(item)
    # 先按到期日（越早越靠前，没日期排后），再按剩余课时升序，最后按姓名。
    renewal_warnings.sort(key=lambda r: (
        r['remind_overdue_days'] is None,
        str(r.get('next_remind_at') or '9999-99-99'),
        int(r.get('remaining') or 0),
        str(r.get('name') or '')))

    week_hours = round(sum(float(x.get('hours') or 0) for x in week_schedule
                           if x.get('status') == '完成'), 2)
    labels = ('3 周前', '2 周前', '上周', '本周')
    weekly_hours = []
    for idx, k in enumerate((3, 2, 1, 0)):
        ws = (monday - timedelta(days=7 * k)).isoformat()
        we = (monday - timedelta(days=7 * k - 6)).isoformat()
        hours = round(sum(float(x.get('hours') or 0) for x in lessons
                          if ws <= str(x.get('date') or '') <= we
                          and x.get('status') == '完成'), 2)
        weekly_hours.append({'week': ws, 'range': [ws, we],
                             'label': labels[idx], 'hours': hours})

    hw_counts = {status: 0 for status in HOMEWORK_STATUSES}
    for r in hw_rows:
        if r['homework_status'] in hw_counts:
            hw_counts[r['homework_status']] = int(r['n'])
    hw_total = sum(hw_counts.values())

    return jsonify({
        'today': now_s,
        'week': [week_start, week_end],
        'today_schedule': today_schedule,
        'week_schedule': week_schedule,
        'pending_homework': pending_homework,
        'renewal_warnings': renewal_warnings,
        'salary': {
            'period': salary['period'],
            'total_hours': salary['total_hours'],
            'total_salary': salary['total_salary'],
            'by_institution': salary['by_institution'],
        },
        'warning_threshold': overview['warning_threshold'],
        # 首页续费区块空态需要区分「没有自招学生」与「课时都充足」。
        'self_recruit_total': overview['totals']['students'],
        'metrics': {
            'today_lessons': len(today_active),
            'today_cancelled': len(today_schedule) - len(today_active),
            'week_hours': week_hours,
            'pending_homework': len(pending_homework),
            'renewal_warnings': len(renewal_warnings),
        },
        'charts': {
            'weekly_hours': weekly_hours,
            'homework_counts': hw_counts,
            'homework_completion_rate': (
                round(hw_counts['全部完成'] * 100.0 / hw_total, 1) if hw_total else 0.0),
        },
    })


@app.route('/api/students/<int:sid>/profile')
def api_student_profile(sid):
    """学员档案：按学生聚合基本信息、排课、学习记录/作业三态、自招剩余课时。

    lessons/records 支持 lesson_limit+lesson_offset / record_limit+record_offset 分页
    （默认每块 20 条），total 与 has_more 由全量统计得出，保证「统计数字」与
    「能翻到的明细」一致，不再出现统计全量、明细只显示 10 条的对不上。
    """
    lesson_limit, lesson_offset = _page_args(request.args, 'lesson', 20)
    record_limit, record_offset = _page_args(request.args, 'record', 20)
    conn = _conn()
    try:
        st = conn.execute('''
            SELECT st.id, st.name, st.type, st.remark, st.grade, st.school,
                   st.gender, st.score, st.enroll_year, st.class_type, st.homeroom,
                   st.friend_status, st.source, st.self_recruit_rate, st.owner_id,
                   st.last_contact_at, st.next_remind_at,
                   i.name AS institution_name
            FROM students st LEFT JOIN institutions i ON i.id = st.institution_id
            WHERE st.id=?''', (sid,)).fetchone()
        if st is None:
            return jsonify({'error': '学生不存在'}), 404
        lessons = _list(conn.execute(
            _SCHEDULE_SELECT + ' WHERE s.student_id=? ORDER BY s.date DESC, s.id DESC',
            (sid,)).fetchall())
        records = _list(conn.execute(
            _STUDY_SELECT + ''' WHERE (sr.student_id=? OR
                (sr.student_id IS NULL AND sr.schedule_id IN
                 (SELECT id FROM schedule WHERE student_id=?)))
                ORDER BY sr.date DESC, sr.id DESC''', (sid, sid)).fetchall())
        for r in records:
            r['linked_via_schedule'] = (
                r.get('student_id') is None and r.get('schedule_id') is not None)
        completed = [x for x in lessons if x.get('status') == '完成']
        hw_counts = {status: 0 for status in HOMEWORK_STATUSES}
        for r in records:
            status = r.get('homework_status')
            if status in hw_counts:
                hw_counts[status] += 1
        lesson_page = lessons[lesson_offset:lesson_offset + lesson_limit]
        record_page = records[record_offset:record_offset + record_limit]
        sr_item = None
        if st['type'] == SELF_RECRUIT_TYPE:
            sr_item = next((x for x in _self_recruit_overview(conn)['items']
                            if x['id'] == sid), None)
        return jsonify({
            'student': dict(st),
            'stats': {
                'lessons': len(lessons),
                'completed_lessons': len(completed),
                'completed_hours': round(sum(float(x['hours'] or 0) for x in completed), 2),
                'homework_counts': hw_counts,
            },
            'lessons': lesson_page,
            'lesson_total': len(lessons),
            'lesson_has_more': lesson_offset + len(lesson_page) < len(lessons),
            'records': record_page,
            'record_total': len(records),
            'record_has_more': record_offset + len(record_page) < len(records),
            'self_recruit': sr_item,
        })
    finally:
        conn.close()


# ==================== 排课与工资统计（新增功能，数据层 7 张表不变） ====================

def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _list(rows):
    return [dict(r) for r in rows]


def _page_args(args, name, default_limit):
    """解析 ``<name>_limit`` / ``<name>_offset``；非法值与负数一律回落默认，不报错。"""
    try:
        limit = int(args.get(name + '_limit', default_limit))
    except (TypeError, ValueError):
        limit = default_limit
    try:
        offset = int(args.get(name + '_offset', 0))
    except (TypeError, ValueError):
        offset = 0
    return max(limit, 0), max(offset, 0)


@app.route('/schedule')
@app.route('/schedule.html')
def schedule_page():
    return send_from_directory(app.root_path, 'schedule.html')


@app.route('/schedule.js')
def schedule_script():
    return send_from_directory(app.root_path, 'schedule.js')


@app.route('/classes')
@app.route('/classes.html')
def classes_page():
    return send_from_directory(app.root_path, 'classes.html')


@app.route('/classes.js')
def classes_script():
    return send_from_directory(app.root_path, 'classes.js')


# ---------- 机构（排课配色与工资课时费来源） ----------
def _sync_inst_default_fee(conn, inst_id, hourly_rate):
    """机构 hourly_rate 改动时，同步 fee_rules 的机构默认档（hourly 模式）。

    机构页改「课时费」仍走 institutions.hourly_rate，这里把它镜像到 fee_rules
    默认档，保证工资统计（已改读 fee_rules）能即时反映机构费率变化。
    仅同步「默认档」（grade IS NULL AND student_id IS NULL）；年级/学生专属档
    是用户显式配置的，不在这里覆盖。
    """
    row = conn.execute(
        'SELECT id FROM fee_rules WHERE scope=? AND scope_id=? '
        'AND grade IS NULL AND student_id IS NULL',
        ('institution', inst_id)).fetchone()
    if row is None:
        conn.execute(
            'INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,hourly_rate) '
            'VALUES(?,?,NULL,NULL,?,?)', ('institution', inst_id, 'hourly', hourly_rate))
    else:
        conn.execute(
            'UPDATE fee_rules SET hourly_rate=? WHERE id=?', (hourly_rate, row['id']))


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
        _sync_inst_default_fee(conn, cur.lastrowid, rate)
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
        _sync_inst_default_fee(conn, iid, rate)
        conn.commit()
        return jsonify({'id': iid, 'name': name, 'hourly_rate': rate, 'default_hours': hours})
    finally:
        conn.close()


@app.route('/api/institutions/<int:iid>', methods=['DELETE'])
def api_institution_delete(iid):
    """删机构。有排课或学生挂靠时拒绝，不级联删。

    机构一旦被删，其历史排课的 institution_id 变成悬空 id：工资统计按机构
    LEFT JOIN 会整行消失，课时费也会落到「机构#id」这种无名行上。
    """
    conn = _conn()
    try:
        row = conn.execute('SELECT id,name FROM institutions WHERE id=?', (iid,)).fetchone()
        if row is None:
            return jsonify({'error': '机构不存在'}), 404
        refs = {
            'schedule': conn.execute('SELECT COUNT(*) FROM schedule WHERE institution_id=?',
                                     (iid,)).fetchone()[0],
            'students': conn.execute('SELECT COUNT(*) FROM students WHERE institution_id=?',
                                     (iid,)).fetchone()[0],
        }
        labels = {'schedule': '排课', 'students': '学生'}
        parts = ['%s %d 条' % (labels[k], refs[k]) for k in labels if refs[k]]
        if parts:
            return jsonify({'error': '机构「%s」还有 %s，删除会让这些记录失去归属；'
                                     '请先删除或改挂' % (row['name'], '、'.join(parts)),
                            'references': refs}), 409
        conn.execute('DELETE FROM institutions WHERE id=?', (iid,))
        # 同步清掉该机构的费率规则：机构没了，这些规则再也命中不到，
        # 留在 fee_rules 里只会变成「机构#96」这种幽灵行污染费率列表。
        conn.execute("DELETE FROM fee_rules WHERE scope='institution' AND scope_id=?", (iid,))
        conn.commit()
        return jsonify({'deleted': iid})
    finally:
        conn.close()


# ---------- 学生（排课关联） ----------
_STUDENT_SELECT = ('SELECT id,name,type,institution_id,remark,grade,school,gender,score,'
                   'enroll_year,class_type,homeroom,friend_status,owner_id,'
                   'last_contact_at,next_remind_at '
                   'FROM students ')
_GENDERS = ('男', '女', '未填写')
_CLASS_TYPES = ('1V1', '1V2', '1V3', '1V多')
_FRIEND_STATUSES = ('是', '否')
# 班主任候选复用 config 表存 JSON 数组，不新建表、不动 7 张表的字段定义
HOMEROOM_CANDIDATES_KEY = 'homeroom_candidates'


def _student_profile_fields(d, base=None):
    """解析学生画像字段：年级 grade / 学校 school / 性别 gender / 分数 score。

    分数允许留空（=None）；性别只收 男/女/未填写，其余一律 400，避免出现
    「男」「男生」「M」三种写法混在库里。
    """
    base = dict(base) if base is not None else {}
    grade = str(d.get('grade', base.get('grade') or '')).strip()
    school = str(d.get('school', base.get('school') or '')).strip()
    gender = str(d.get('gender', base.get('gender') or '')).strip() or '未填写'
    if gender not in _GENDERS:
        raise _BadInput('gender 只能是 ' + '/'.join(_GENDERS))
    raw = d.get('score', base.get('score'))
    if raw is None or str(raw).strip() == '':
        score = None
    else:
        try:
            score = float(raw)
        except (TypeError, ValueError):
            raise _BadInput('score 必须是数字')
        if score != score or score in (float('inf'), float('-inf')):
            raise _BadInput('score 必须是数字')
    return grade, school, gender, score


def _student_extra_fields(d, base=None):
    """解析添加学生表单新增的四个字段：届/班型/班主任/好友状态。

    班型、好友状态是单选，只收约定取值；届与班主任是自由文本（班主任会自动
    进候选名单），全部允许留空。既有行做部分更新时从 base 取原值。
    """
    base = dict(base) if base is not None else {}

    def pick(k):
        return d[k] if k in d else base.get(k)

    enroll_year = str(pick('enroll_year') or '').strip()
    class_type = str(pick('class_type') or '').strip()
    homeroom = str(pick('homeroom') or '').strip()
    friend_status = str(pick('friend_status') or '').strip()
    if class_type and class_type not in _CLASS_TYPES:
        raise _BadInput('班型只能是 ' + '/'.join(_CLASS_TYPES))
    if friend_status and friend_status not in _FRIEND_STATUSES:
        raise _BadInput('好友状态只能是 是/否')
    return enroll_year, class_type, homeroom, friend_status


def _homeroom_candidates(conn):
    row = conn.execute('SELECT value FROM config WHERE key=?',
                       (HOMEROOM_CANDIDATES_KEY,)).fetchone()
    if row is None or not row['value']:
        return []
    try:
        data = json.loads(row['value'])
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [str(x).strip() for x in data if str(x).strip()]


def _save_homeroom_candidates(conn, names):
    conn.execute('INSERT OR REPLACE INTO config(key,value) VALUES(?,?)',
                 (HOMEROOM_CANDIDATES_KEY, json.dumps(names, ensure_ascii=False)))


def _add_homeroom_candidate(conn, name):
    """录入学生时把班主任名字记进候选；空值/重复不写，返回是否新增。"""
    name = str(name or '').strip()
    if not name:
        return False
    names = _homeroom_candidates(conn)
    if name in names:
        return False
    names.append(name)
    _save_homeroom_candidates(conn, names)
    return True


@app.route('/api/students')
def api_students():
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(_STUDENT_SELECT + 'ORDER BY id').fetchall()))
    finally:
        conn.close()


@app.route('/api/students', methods=['POST'])
def api_student_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    try:
        grade, school, gender, score = _student_profile_fields(d)
        enroll_year, class_type, homeroom, friend_status = _student_extra_fields(d)
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            '''INSERT INTO students(name,type,institution_id,remark,grade,school,gender,score,
               enroll_year,class_type,homeroom,friend_status)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
            (name, d.get('type', '代课'), d.get('institution_id'), d.get('remark', ''),
             grade, school, gender, score, enroll_year, class_type, homeroom, friend_status))
        _add_homeroom_candidate(conn, homeroom)
        conn.commit()
        row = conn.execute(_STUDENT_SELECT + 'WHERE id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/students/<int:sid>', methods=['PUT'])
def api_student_update(sid):
    """改学生姓名/所属机构/备注。类型改动在已有排课时拒绝。

    类型决定排课挂哪个机构：自招学生强制 institution_id=0，代课学生必须挂真实机构。
    已有排课时改类型，历史课的机构归属和工资口径会跟着错位，所以要求先处理排课。
    """
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM students WHERE id=?', (sid,)).fetchone()
        if row is None:
            return jsonify({'error': '学生不存在'}), 404
        name = str(d.get('name', row['name'])).strip()
        if not name:
            return jsonify({'error': 'name 必填'}), 400
        stype = d.get('type', row['type'])
        if stype not in (SELF_RECRUIT_TYPE, '代课'):
            return jsonify({'error': 'type 只能是 代课/自招'}), 400
        if stype != row['type']:
            used = conn.execute('SELECT COUNT(*) FROM schedule WHERE student_id=?',
                                (sid,)).fetchone()[0]
            if used:
                return jsonify({'error': '该学生已有 %d 节排课，改类型会让这些课的机构归属错位；'
                                         '请先删除或改挂这些排课' % used}), 409
        inst = d.get('institution_id', row['institution_id'])
        try:
            inst = int(inst) if inst not in (None, '') else None
        except (TypeError, ValueError):
            return jsonify({'error': 'institution_id 不合法'}), 400
        if stype == SELF_RECRUIT_TYPE:
            inst = None
        elif inst is not None and conn.execute(
                'SELECT 1 FROM institutions WHERE id=?', (inst,)).fetchone() is None:
            return jsonify({'error': '机构不存在'}), 400
        remark = d.get('remark', row['remark'])
        try:
            grade, school, gender, score = _student_profile_fields(d, row)
            enroll_year, class_type, homeroom, friend_status = _student_extra_fields(d, row)
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        # 来源与自招课时费是自招专属：代课学生一律清空来源（看板来源统计只算自招），
        # 未传该键时沿用原值，传空则回落 NULL（课时费由全局兜底）。
        source = row['source']
        sr_rate = row['self_recruit_rate']
        if stype == SELF_RECRUIT_TYPE:
            if 'source' in d:
                source = str(d.get('source') or '').strip() or None
                if source and source not in SELF_RECRUIT_SOURCES:
                    return jsonify({'error': 'source 不合法'}), 400
            if 'self_recruit_rate' in d:
                raw = d.get('self_recruit_rate')
                if raw in (None, ''):
                    sr_rate = None
                else:
                    try:
                        sr_rate = float(raw)
                    except (TypeError, ValueError):
                        return jsonify({'error': 'self_recruit_rate 必须是数字'}), 400
                    if sr_rate != sr_rate or sr_rate < 0:
                        return jsonify({'error': 'self_recruit_rate 必须是非负数字'}), 400
        else:
            source = None
        # 续费跟进两列只对自招学生有意义：非自招学生收到也忽略并清空，
        # 与上面 source 的处理方式一致（代课学生永远不显示、不落这两列）。
        last_contact = row['last_contact_at']
        next_remind = row['next_remind_at']
        if stype == SELF_RECRUIT_TYPE:
            try:
                if 'last_contact_at' in d:
                    last_contact = _opt_contact_date(d.get('last_contact_at'),
                                                     'last_contact_at')
                if 'next_remind_at' in d:
                    next_remind = _opt_contact_date(d.get('next_remind_at'),
                                                    'next_remind_at')
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
            # 首页/自招页一键联系：只改这两列，不动其它字段（下次提醒顺延 14 天）。
            if d.get('contact_today'):
                last_contact, next_remind = _contact_today_values()
        else:
            last_contact = None
            next_remind = None
        conn.execute('''UPDATE students SET name=?,type=?,institution_id=?,remark=?,
                        grade=?,school=?,gender=?,score=?,enroll_year=?,class_type=?,
                        homeroom=?,friend_status=?,source=?,self_recruit_rate=?,
                        last_contact_at=?,next_remind_at=? WHERE id=?''',
                     (name, stype, inst, remark, grade, school, gender, score,
                      enroll_year, class_type, homeroom, friend_status, source, sr_rate,
                      last_contact, next_remind, sid))
        _add_homeroom_candidate(conn, homeroom)
        conn.commit()
        out = conn.execute(_STUDENT_SELECT + 'WHERE id=?', (sid,)).fetchone()
        return jsonify(dict(out))
    finally:
        conn.close()


@app.route('/api/students/<int:sid>', methods=['DELETE'])
def api_student_delete(sid):
    """删学生。有排课/学习记录/报课时拒绝，不级联删。

    级联删会让「删错一个学生」直接带走他的全部课时与工资依据；孤儿记录更难查。
    自招学生的级联删在自招销课页走单独入口，那里语义明确。
    """
    conn = _conn()
    try:
        row = conn.execute('SELECT id,name,type FROM students WHERE id=?', (sid,)).fetchone()
        if row is None:
            return jsonify({'error': '学生不存在'}), 404
        if row['type'] == SELF_RECRUIT_TYPE:
            return jsonify({'error': '自招学生请到「自招销课」页删除（那里会一并清理报课记录）'}), 409
        refs = {
            'schedule': conn.execute('SELECT COUNT(*) FROM schedule WHERE student_id=?',
                                     (sid,)).fetchone()[0],
            'study_records': conn.execute('SELECT COUNT(*) FROM study_records WHERE student_id=?',
                                          (sid,)).fetchone()[0],
            'enrollments': conn.execute('SELECT COUNT(*) FROM enrollments WHERE student_id=?',
                                        (sid,)).fetchone()[0],
        }
        labels = {'schedule': '排课', 'study_records': '学习记录', 'enrollments': '报课'}
        parts = ['%s %d 条' % (labels[k], refs[k]) for k in labels if refs[k]]
        if parts:
            return jsonify({'error': '该学生还有 %s，删除后这些记录会变成孤儿；'
                                     '请先删除对应记录或改挂学生' % '、'.join(parts),
                            'references': refs}), 409
        conn.execute('DELETE FROM students WHERE id=?', (sid,))
        conn.commit()
        return jsonify({'deleted': sid})
    finally:
        conn.close()


# ---------- 班主任候选（随学生录入自动积累，可删） ----------
@app.route('/api/homeroom-candidates')
def api_homeroom_candidates_get():
    conn = _conn()
    try:
        return jsonify({'candidates': _homeroom_candidates(conn)})
    finally:
        conn.close()


@app.route('/api/homeroom-candidates', methods=['POST'])
def api_homeroom_candidates_add():
    d = request.get_json(force=True) or {}
    name = str(d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    conn = _conn()
    try:
        added = _add_homeroom_candidate(conn, name)
        return jsonify({'candidates': _homeroom_candidates(conn), 'added': added}), \
            (201 if added else 200)
    finally:
        conn.close()


@app.route('/api/homeroom-candidates', methods=['DELETE'])
def api_homeroom_candidates_delete():
    name = str(request.args.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    conn = _conn()
    try:
        names = [x for x in _homeroom_candidates(conn) if x != name]
        _save_homeroom_candidates(conn, names)
        return jsonify({'candidates': names, 'deleted': name})
    finally:
        conn.close()


# ---------- 排课增删改查 ----------
# record_id：该节课已生成的学习记录 id（同一排课理论上只应有一条）。
# 用 LEFT JOIN 子查询取 MAX(id)，排课卡据此显示「已记过 · 查看」；
# 无记录时为 NULL。所有返回排课行的接口共用这一处 SELECT。
_SCHEDULE_SELECT = '''SELECT s.*, i.name AS institution_name, st.name AS student_name,
           rec.record_id AS record_id
    FROM schedule s
    LEFT JOIN institutions i ON i.id = s.institution_id
    LEFT JOIN students st ON st.id = s.student_id
    LEFT JOIN (SELECT schedule_id, MAX(id) AS record_id FROM study_records
               WHERE schedule_id IS NOT NULL GROUP BY schedule_id) rec
           ON rec.schedule_id = s.id '''

# 排课状态：计划=预排待上（默认，不计工资）；完成=已上（计工资）；请假/取消=不占用时段
SCHEDULE_STATUSES = ('计划', '完成', '请假', '取消')
# 参与撞课检测的状态：计划与完成都要真实占用该时段
CONFLICT_STATUSES = ('计划', '完成')
_STATUS_HINT = 'status 只能是 计划/完成/请假/取消'


# ---------- 排课时段与撞课校验 ----------
def _req_date(value, field='date'):
    """日期入参校验：必须是 YYYY-MM-DD 且真实存在。

    只判空会让 ``2026-13-45`` 直接入库；周视图与工资统计都按字符串比较日期，
    脏数据不会报错，只会静默错位（2026-13-45 排在本年所有日期之后）。
    """
    text = str(value or '').strip()
    if not text:
        raise _BadInput(field + ' 必填')
    try:
        if datetime.strptime(text, '%Y-%m-%d').strftime('%Y-%m-%d') != text:
            raise ValueError
    except ValueError:
        raise _BadInput(field + ' 须为 YYYY-MM-DD 格式的真实日期')
    return text


def _opt_contact_date(value, field):
    """续费跟进日期入参：空值表示清空（回落 NULL），非空必须是真实 YYYY-MM-DD。

    复用 _req_date 的格式/真实性校验，避免再写一套日期判断；与 source 一样，
    这两个字段只对自招学生有意义，代课学生收到也忽略（见 api_student_update）。
    """
    text = str(value or '').strip()
    if not text:
        return None
    return _req_date(text, field)


# 一键「今天联系」：上次联系记为今天，下次提醒顺延 14 天。
# 14 天先写死（暂不抽 config），将来要可配置再抽；CHANGELOG 已注明这个决定。
CONTACT_REMIND_DAYS = 14
# 新建自招学生的「首次回访」：确认第一节课上没上、家长是否满意，
# 与 14 天的常规回访不是一个语义（首次要的是开课确认，越早越好），
# 故单独一个常量，不合并进 CONTACT_REMIND_DAYS。
FIRST_CONTACT_DAYS = 3


def _contact_today_values():
    """返回 (last_contact_at, next_remind_at) 的一键联系日期值，均为 YYYY-MM-DD。"""
    today = date.today()
    return (today.isoformat(),
            (today + timedelta(days=CONTACT_REMIND_DAYS)).isoformat())


def _req_time_range(d):
    """解析起止时段；两者都空表示不设时段（兼容历史数据），只填一个视为非法。"""
    start = str(d.get('start_time') or '').strip()
    end = str(d.get('end_time') or '').strip()
    if not start and not end:
        return None, None
    if not start or not end:
        raise _BadInput('开始时间与结束时间必须同时填写')
    for value in (start, end):
        try:
            if datetime.strptime(value, '%H:%M').strftime('%H:%M') != value:
                raise ValueError
        except ValueError:
            raise _BadInput('时间格式须为 HH:MM（24 小时制，如 09:30）')
    if start >= end:
        raise _BadInput('结束时间必须晚于开始时间')
    return start, end


def _hours_from_range(start, end, fallback):
    """填了起止时段时以时段为准推导课时；无时段时沿用传入课时。

    工资按课时发放、撞课按时段判断，两者必须同源，否则会出现 3 小时时段只记 2h。
    """
    if not start or not end:
        return fallback
    h1, m1 = (int(x) for x in start.split(':'))
    h2, m2 = (int(x) for x in end.split(':'))
    minutes = (h2 * 60 + m2) - (h1 * 60 + m1)
    if minutes <= 0:
        return fallback
    return round(minutes / 60.0, 2)


def _conflicting_lessons(conn, lesson_date, start, end, exclude_id=None):
    """同日时段重叠检测：计划与完成都参与；请假/取消与无时段的课不参与。"""
    if not start or not end:
        return []
    marks = ','.join('?' * len(CONFLICT_STATUSES))
    rows = conn.execute('''
        SELECT s.id, s.course_name, s.start_time, s.end_time, st.name AS student_name
        FROM schedule s
        LEFT JOIN students st ON st.id = s.student_id
        WHERE s.date=? AND s.status IN (%s)
          AND s.start_time IS NOT NULL AND s.start_time<>''
          AND s.end_time IS NOT NULL AND s.end_time<>''
          AND s.start_time < ? AND s.end_time > ?''' % marks,
        (lesson_date,) + CONFLICT_STATUSES + (end, start)).fetchall()
    return [r for r in rows if exclude_id is None or r['id'] != exclude_id]


def _conflict_error(conflicts):
    if not conflicts:
        return None
    first = conflicts[0]
    who = first['student_name'] or '未指定学生'
    desc = '%s %s-%s（%s）' % (who, first['start_time'], first['end_time'],
                              first['course_name'] or '未命名课程')
    more = '，另有 %d 节' % (len(conflicts) - 1) if len(conflicts) > 1 else ''
    return '撞课：与同日 %s的时段重叠%s' % (desc, more)


def _conflict_payload(conflicts):
    """撞课时返回给前端的完整信息：文案 + 全部冲突课明细。

    只给一句「与同日某课重叠，另有 2 节」时，用户还得自己去周表里翻。
    带上 id/时段/学生/课程，前端才能就地列出并直接打开要改的那一节。
    """
    err = _conflict_error(conflicts)
    if not err:
        return None
    return {
        'error': err,
        'conflicts': [{
            'id': c['id'],
            'student_name': c['student_name'] or '',
            'start_time': c['start_time'],
            'end_time': c['end_time'],
            'course_name': c['course_name'] or '',
        } for c in conflicts],
    }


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


@app.route('/api/schedule/copy-week', methods=['POST'])
def api_schedule_copy_week():
    """一键把上一周的课复制到目标周。

    只搬课表结构：日期 +7 天，机构/学生/课程/时段/课时/备注照抄；状态一律落
    「计划」，避免把上周的完成课直接算进本周工资。目标周已有同日时段重叠的课
    会跳过并计数，不静默覆盖用户已经排好的课。
    """
    d = request.get_json(force=True) or {}
    try:
        target_start = _req_date(d.get('target_start'), 'target_start')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    target = date.fromisoformat(target_start)
    source_start = (target - timedelta(days=7)).isoformat()
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT * FROM schedule WHERE date>=? AND date<? ORDER BY date,id',
            (source_start, target_start)).fetchall()
        copied = 0
        skipped = 0
        for row in rows:
            new_date = (date.fromisoformat(row['date']) + timedelta(days=7)).isoformat()
            start_time, end_time = row['start_time'], row['end_time']
            if _conflicting_lessons(conn, new_date, start_time, end_time):
                skipped += 1
                continue
            hours = _hours_from_range(start_time, end_time, row['hours'])
            conn.execute(
                '''INSERT INTO schedule(date,institution_id,student_id,course_name,hours,
                                        status,note,start_time,end_time)
                   VALUES(?,?,?,?,?,?,?,?,?)''',
                (new_date, row['institution_id'], row['student_id'], row['course_name'],
                 hours, '计划', row['note'] or '', start_time, end_time))
            copied += 1
        conn.commit()
        return jsonify({'copied': copied, 'skipped': skipped,
                        'source_start': source_start,
                        'source_end': (target - timedelta(days=1)).isoformat(),
                        'target_start': target_start,
                        'target_end': (target + timedelta(days=6)).isoformat()}), 201
    finally:
        conn.close()


@app.route('/api/schedule', methods=['POST'])
def api_schedule_create():
    d = request.get_json(force=True) or {}
    status = d.get('status', '完成')
    if status not in SCHEDULE_STATUSES:
        return jsonify({'error': _STATUS_HINT}), 400
    try:
        lesson_date = _req_date(d.get('date'))
        hours = _req_number(d.get('hours', 2), 'hours', minimum=0)
        start_time, end_time = _req_time_range(d)
        hours = _hours_from_range(start_time, end_time, hours)
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        try:
            student_id = _req_int(d.get('student_id'), 'student_id')
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        inst_id, err = _resolve_institution_for_student(conn, student_id, d.get('institution_id'))
        if err:
            return jsonify({'error': err}), 400
        if status in CONFLICT_STATUSES:
            payload = _conflict_payload(
                _conflicting_lessons(conn, lesson_date, start_time, end_time))
            if payload:
                return jsonify(payload), 400
        cur = conn.execute(
            '''INSERT INTO schedule(date,institution_id,student_id,course_name,hours,status,note,start_time,end_time)
               VALUES(?,?,?,?,?,?,?,?,?)''',
            (lesson_date, inst_id, student_id, d.get('course_name', ''),
             hours, status, d.get('note', ''), start_time, end_time))
        conn.commit()
        row = conn.execute(_SCHEDULE_SELECT + ' WHERE s.id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/schedule/<int:sid>', methods=['PUT'])
def api_schedule_update(sid):
    d = request.get_json(force=True) or {}
    allowed = ('date', 'institution_id', 'student_id', 'course_name', 'hours',
               'status', 'note', 'start_time', 'end_time')
    fields = {k: d[k] for k in allowed if k in d}
    if 'status' in fields and fields['status'] not in SCHEDULE_STATUSES:
        return jsonify({'error': _STATUS_HINT}), 400
    if 'date' in fields:
        try:
            fields['date'] = _req_date(fields['date'])
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
    if 'hours' in fields:
        try:
            fields['hours'] = _req_number(fields['hours'], 'hours', minimum=0)
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
    need_time_check = any(k in fields for k in ('date', 'start_time', 'end_time'))
    # 改状态也可能制造撞课（如请假→完成），必须走同一套校验
    need_conflict_check = need_time_check or 'status' in fields
    conn = _conn()
    try:
        old = None
        if need_conflict_check or any(k in fields for k in ('student_id', 'institution_id', 'hours')):
            old = conn.execute('SELECT * FROM schedule WHERE id=?', (sid,)).fetchone()
            if old is None:
                return jsonify({'error': '排课不存在'}), 404
        if need_time_check:
            try:
                start_time, end_time = _req_time_range({
                    'start_time': fields.get('start_time', old['start_time']),
                    'end_time': fields.get('end_time', old['end_time'])})
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
            fields['start_time'] = start_time or ''
            fields['end_time'] = end_time or ''
            fields['hours'] = _hours_from_range(start_time, end_time,
                                               fields.get('hours', old['hours']))
        elif 'hours' in fields:
            # 时段未变时，课时仍以已有时间为准，避免手改课时与时段脱节
            fields['hours'] = _hours_from_range(old['start_time'], old['end_time'],
                                               fields['hours'])
        if need_conflict_check:
            if fields.get('status', old['status']) in CONFLICT_STATUSES:
                payload = _conflict_payload(_conflicting_lessons(
                    conn, fields.get('date', old['date']),
                    fields.get('start_time', old['start_time']),
                    fields.get('end_time', old['end_time']), sid))
                if payload:
                    return jsonify(payload), 400
        if 'student_id' in fields or 'institution_id' in fields:
            sv = fields.get('student_id', old['student_id'])
            try:
                fields['student_id'] = _req_int(sv, 'student_id')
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
    if status not in SCHEDULE_STATUSES:
        return jsonify({'error': _STATUS_HINT}), 400
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM schedule WHERE id=?', (sid,)).fetchone()
        if row is None:
            return jsonify({'error': '排课不存在'}), 404
        if status in CONFLICT_STATUSES:
            payload = _conflict_payload(_conflicting_lessons(
                conn, row['date'], row['start_time'], row['end_time'], sid))
            if payload:
                return jsonify(payload), 400
        conn.execute('UPDATE schedule SET status=? WHERE id=?', (status, sid))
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


# ==================== 计费规则 CRUD ====================
@app.route('/api/fee-rules')
def api_fee_rules_list():
    conn = _conn()
    try:
        scope = request.args.get('scope', '').strip()
        sql = 'SELECT * FROM fee_rules WHERE 1=1'
        params = []
        if scope:
            sql += ' AND scope=?'
            params.append(scope)
        if request.args.get('scope_id', '').strip():
            try:
                params.append(int(request.args['scope_id']))
                sql += ' AND scope_id=?'
            except (TypeError, ValueError):
                pass
        sql += ' ORDER BY scope, scope_id, id'
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/fee-rules', methods=['POST'])
def api_fee_rule_create():
    d = request.get_json(force=True) or {}
    payload, err = _fee_rule_payload(d)
    if err:
        return jsonify({'error': err}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            '''INSERT INTO fee_rules(scope,scope_id,student_id,grade,fee_mode,
               hourly_rate,base_fee,per_head_fee,unit_fee) VALUES(?,?,?,?,?,?,?,?,?)''',
            (payload['scope'], payload['scope_id'], payload['student_id'],
             payload['grade'], payload['fee_mode'], payload['hourly_rate'],
             payload['base_fee'], payload['per_head_fee'], payload['unit_fee']))
        conn.commit()
        row = conn.execute('SELECT * FROM fee_rules WHERE id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/fee-rules/<int:fid>', methods=['PUT'])
def api_fee_rule_update(fid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        old = conn.execute('SELECT * FROM fee_rules WHERE id=?', (fid,)).fetchone()
        if old is None:
            return jsonify({'error': '费率规则不存在'}), 404
        payload, err = _fee_rule_payload(d, old)
        if err:
            return jsonify({'error': err}), 400
        conn.execute(
            '''UPDATE fee_rules SET scope=?,scope_id=?,student_id=?,grade=?,fee_mode=?,
               hourly_rate=?,base_fee=?,per_head_fee=?,unit_fee=? WHERE id=?''',
            (payload['scope'], payload['scope_id'], payload['student_id'],
             payload['grade'], payload['fee_mode'], payload['hourly_rate'],
             payload['base_fee'], payload['per_head_fee'], payload['unit_fee'], fid))
        conn.commit()
        row = conn.execute('SELECT * FROM fee_rules WHERE id=?', (fid,)).fetchone()
        return jsonify(dict(row))
    finally:
        conn.close()


@app.route('/api/fee-rules/<int:fid>', methods=['DELETE'])
def api_fee_rule_delete(fid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM fee_rules WHERE id=?', (fid,))
        if cur.rowcount == 0:
            return jsonify({'error': '费率规则不存在'}), 404
        conn.commit()
        return jsonify({'deleted': fid})
    finally:
        conn.close()


# ==================== 固定班级（class_groups / class_rosters） ====================
@app.route('/api/class-groups')
def api_class_groups_list():
    conn = _conn()
    try:
        rows = conn.execute('''
            SELECT g.*, i.name AS institution_name,
                   (SELECT COUNT(*) FROM class_rosters r
                    WHERE r.class_id=g.id AND r.left_at IS NULL) AS member_count
            FROM class_groups g
            LEFT JOIN institutions i ON i.id=g.institution_id
            ORDER BY g.id''').fetchall()
        return jsonify(_list(rows))
    finally:
        conn.close()


@app.route('/api/class-groups', methods=['POST'])
def api_class_group_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name') or '').strip()
    if not name:
        return jsonify({'error': '班级名称必填'}), 400
    try:
        inst_id = _req_int(d.get('institution_id'), 'institution_id')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM institutions WHERE id=?', (inst_id,)).fetchone() is None:
            return jsonify({'error': '机构不存在'}), 400
        cur = conn.execute(
            'INSERT INTO class_groups(name,institution_id,fee_rule_id) VALUES(?,?,NULL)',
            (name, inst_id))
        conn.commit()
        row = conn.execute('SELECT * FROM class_groups WHERE id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/class-groups/<int:gid>', methods=['PUT'])
def api_class_group_update(gid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        old = conn.execute('SELECT * FROM class_groups WHERE id=?', (gid,)).fetchone()
        if old is None:
            return jsonify({'error': '班级不存在'}), 404
        name = str(d.get('name', old['name']) or '').strip()
        if not name:
            return jsonify({'error': '班级名称必填'}), 400
        inst_id = old['institution_id']
        if 'institution_id' in d:
            try:
                inst_id = _req_int(d.get('institution_id'), 'institution_id')
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
        fee_rule_id = old['fee_rule_id']
        if 'fee_rule_id' in d:
            raw = d.get('fee_rule_id')
            fee_rule_id = int(raw) if raw not in (None, '') else None
        conn.execute('UPDATE class_groups SET name=?,institution_id=?,fee_rule_id=? WHERE id=?',
                     (name, inst_id, fee_rule_id, gid))
        conn.commit()
        row = conn.execute('SELECT * FROM class_groups WHERE id=?', (gid,)).fetchone()
        return jsonify(dict(row))
    finally:
        conn.close()


@app.route('/api/class-groups/<int:gid>', methods=['DELETE'])
def api_class_group_delete(gid):
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM class_groups WHERE id=?', (gid,)).fetchone() is None:
            return jsonify({'error': '班级不存在'}), 404
        # 只拦「在班」成员：已退出（left_at 非空）的行是历史留痕，不该挡住删班级
        n = conn.execute(
            'SELECT COUNT(*) FROM class_rosters WHERE class_id=? AND left_at IS NULL',
            (gid,)).fetchone()[0]
        if n:
            return jsonify({'error': '班级还有 %d 名在班成员，请先移除' % n}), 409
        conn.execute('DELETE FROM class_rosters WHERE class_id=?', (gid,))
        conn.execute('DELETE FROM class_groups WHERE id=?', (gid,))
        conn.commit()
        return jsonify({'deleted': gid})
    finally:
        conn.close()


@app.route('/api/class-groups/<int:gid>/students')
def api_class_group_students(gid):
    conn = _conn()
    try:
        rows = conn.execute('''
            SELECT r.id AS roster_id, r.student_id, r.joined_at, r.left_at, st.name
            FROM class_rosters r
            LEFT JOIN students st ON st.id=r.student_id
            WHERE r.class_id=? ORDER BY r.joined_at, r.id''', (gid,)).fetchall()
        return jsonify(_list(rows))
    finally:
        conn.close()


@app.route('/api/class-groups/<int:gid>/students', methods=['POST'])
def api_class_group_add_student(gid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM class_groups WHERE id=?', (gid,)).fetchone() is None:
            return jsonify({'error': '班级不存在'}), 404
        try:
            sid = _req_int(d.get('student_id'), 'student_id')
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        if conn.execute('SELECT 1 FROM students WHERE id=?', (sid,)).fetchone() is None:
            return jsonify({'error': '学生不存在'}), 400
        # 已在班且未退出的，不重复加入
        dup = conn.execute(
            'SELECT id FROM class_rosters WHERE class_id=? AND student_id=? AND left_at IS NULL',
            (gid, sid)).fetchone()
        if dup:
            return jsonify({'error': '该学生已在班'}), 409
        joined = d.get('joined_at') or date.today().isoformat()
        cur = conn.execute(
            'INSERT INTO class_rosters(class_id,student_id,joined_at,left_at) VALUES(?,?,?,NULL)',
            (gid, sid, joined))
        conn.commit()
        row = conn.execute('SELECT * FROM class_rosters WHERE id=?', (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/class-groups/<int:gid>/students/<int:sid>', methods=['DELETE'])
def api_class_group_remove_student(gid, sid):
    """学生退出：写 left_at，不物理删行，历史工资可回算。"""
    conn = _conn()
    try:
        row = conn.execute(
            'SELECT id FROM class_rosters WHERE class_id=? AND student_id=? AND left_at IS NULL',
            (gid, sid)).fetchone()
        if row is None:
            return jsonify({'error': '该学生不在班（或已退出）'}), 404
        conn.execute('UPDATE class_rosters SET left_at=? WHERE id=?',
                     (date.today().isoformat(), row['id']))
        conn.commit()
        return jsonify({'roster_id': row['id'], 'left_at': date.today().isoformat()})
    finally:
        conn.close()


# ==================== 班课课次（class_sessions / session_students） ====================
_SESSION_SELECT = '''
    SELECT cs.*, i.name AS institution_name, g.name AS class_name,
           (SELECT COUNT(*) FROM session_students ss
            WHERE ss.session_id=cs.id AND ss.status NOT IN ('请假','取消')) AS head_count
    FROM class_sessions cs
    LEFT JOIN institutions i ON i.id=cs.institution_id
    LEFT JOIN class_groups g ON g.id=cs.class_id '''


def _session_students(conn, session_id):
    """课次成员 + 该生本节课的学习记录（若有）。

    record_id / homework / homework_status 来自 study_records，按 (session_id, student_id)
    取最新一条——同一课次同一学生只允许一条记录（由批量写接口的幂等保证），取 MAX(id)
    是为防御手工改过 session_id 的历史脏数据，不至于一个学生挂两条而重复渲染。
    """
    return _list(conn.execute('''
        SELECT ss.*, st.name AS student_name,
               sr.id AS record_id, sr.homework AS homework,
               sr.homework_status AS homework_status
        FROM session_students ss
        LEFT JOIN students st ON st.id=ss.student_id
        LEFT JOIN study_records sr ON sr.id = (
            SELECT MAX(x.id) FROM study_records x
            WHERE x.session_id=ss.session_id AND x.student_id=ss.student_id)
        WHERE ss.session_id=? ORDER BY ss.id''', (session_id,)).fetchall())


@app.route('/api/class-sessions')
def api_class_sessions_list():
    conn = _conn()
    try:
        start = request.args.get('start')
        end = request.args.get('end')
        sql = _SESSION_SELECT + ' WHERE 1=1'
        params = []
        if start:
            sql += ' AND cs.date>=?'
            params.append(start)
        if end:
            sql += ' AND cs.date<=?'
            params.append(end)
        sql += ' ORDER BY cs.date, cs.id'
        rows = _list(conn.execute(sql, params).fetchall())
        for r in rows:
            r['students'] = _session_students(conn, r['id'])
        return jsonify(rows)
    finally:
        conn.close()


@app.route('/api/month-overview')
def api_month_overview():
    """月度总览：把 1v1（schedule）与班课（class_sessions）合并成一份「月度课表」。

    为什么必须合并：1v1 走 schedule 表、班课走 class_sessions 表，只查其中一张
    得到的都只是「半个月」的收入。这里两张表取并集，逐课次给出：课时、到场/请假、
    记录覆盖、作业分布、按当前费率回算的工资。

    口径说明（不藏）：
      - 工资一律「按当前 fee_rules 回算」，class_sessions 没存费率快照，
        改费率后历史月份的金额会跟着变——量的是账本现值，不是当时冻结值。
      - 只有 status='完成' 的课次计入工资与到场人次；'计划' 只进课表与「待确认」。
      - 1v1 的学习记录按 schedule_id 关联；无 schedule_id 的手工记录按
        (date, student_id) 兜底匹配，避免「明明写过却显示未写」。
    """
    today = date.today()
    first = today.replace(day=1)
    nxt = date(first.year + (1 if first.month == 12 else 0),
               1 if first.month == 12 else first.month + 1, 1)
    try:
        start = _req_date(request.args.get('start') or first.isoformat())
        end = _req_date(request.args.get('end') or (nxt - timedelta(days=1)).isoformat())
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    if start > end:
        return jsonify({'error': 'start 不能晚于 end'}), 400

    def opt_int(name):
        raw = request.args.get(name)
        if raw in (None, ''):
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    inst_filter = opt_int('institution_id')
    stu_filter = opt_int('student_id')

    conn = _conn()
    try:
        inst_names = {r['id']: r['name'] for r in
                      conn.execute('SELECT id, name FROM institutions').fetchall()}

        # 学习记录一次性取出：1v1（session_id IS NULL）既要按 schedule_id 又要按
        # (date, student_id) 兜底，所以整段取出后在内存里建两张索引。
        rec_rows = conn.execute(
            '''SELECT id, schedule_id, session_id, date, student_id, homework_status
               FROM study_records WHERE date>=? AND date<=?''',
            (start, end)).fetchall()
        rec_by_sched = {}
        rec_by_ds = {}
        rec_by_session_stu = {}
        for r in rec_rows:
            if r['session_id'] is not None:
                rec_by_session_stu[(r['session_id'], r['student_id'])] = r
            elif r['schedule_id'] is not None:
                rec_by_sched[r['schedule_id']] = r
            else:
                rec_by_ds[(r['student_id'], r['date'])] = r

        items = []
        hw_bucket = {'全部完成': 0, '部分完成': 0, '没有写': 0, '今日布置': 0, '未写': 0}

        def fee_of(inst_id, student_id, hours, head_count, kind='one'):
            if inst_id == SELF_RECRUIT_INSTITUTION_ID:
                rate = float(_self_recruit_rate(conn))
                return {'amount': round(float(hours or 0) * rate, 2),
                        'formula': '自招 %.1f小时 × %.0f元/时' % (float(hours or 0), rate),
                        'configured': True}
            rule = _resolve_fee_rule(conn, 'institution', inst_id, student_id=student_id)
            amount, formula = _calc_fee(rule, hours or 0, head_count)
            out = {'amount': amount, 'formula': formula, 'configured': amount is not None}
            # 班课落到 hourly 档 = 人头没进计算，钱会少。这里显式标出，不静默算错。
            if (kind == 'class' and rule is not None and rule['fee_mode'] == 'hourly'
                    and (head_count or 0) > 1):
                out['warning'] = '班课命中了按小时费率，%d 个人头没进计算' % head_count
            return out

        def _class_fee_of(sess_row, attended, fee_of):
            """班课金额：优先用落库的费率快照（fee_amount），历史课次回退实时算。

            快照存在时金额已冻结，改费率不影响历史；只有补列前的老课次
            （fee_amount 为 NULL）才走 fee_of 实时命中。
            """
            amount = sess_row['fee_amount']
            if amount is not None:
                return {'amount': round(float(amount), 2),
                        'formula': sess_row['fee_breakdown'] or '（费率快照）',
                        'configured': True}
            return fee_of(sess_row['institution_id'],
                          None, sess_row['hours'], attended, kind='class')

        # ---------- 1v1（schedule） ----------
        sql = ('''SELECT s.id, s.date, s.institution_id, s.student_id, s.course_name,
                         s.hours, s.status, s.start_time, s.end_time, s.note,
                         i.name AS institution_name, st.name AS student_name
                  FROM schedule s
                  LEFT JOIN institutions i ON i.id=s.institution_id
                  LEFT JOIN students st ON st.id=s.student_id
                  WHERE s.date>=? AND s.date<=?''')
        params = [start, end]
        if inst_filter is not None:
            sql += ' AND s.institution_id=?'
            params.append(inst_filter)
        if stu_filter is not None:
            sql += ' AND s.student_id=?'
            params.append(stu_filter)
        sql += ' ORDER BY s.date, s.id'
        for r in conn.execute(sql, params).fetchall():
            rec = rec_by_sched.get(r['id']) or rec_by_ds.get((r['student_id'], r['date']))
            hw = (rec['homework_status'] if rec else '未写')
            # 只有上完的课才进作业漏斗：计划/请假/取消的课不该算「待跟进作业」
            if r['status'] == '完成':
                hw_bucket[hw if hw in hw_bucket else '未写'] += 1
            inst_name = (SELF_RECRUIT_INST_NAME if r['institution_id'] == SELF_RECRUIT_INSTITUTION_ID
                         else (r['institution_name'] or '机构#%s' % r['institution_id']))
            items.append({
                'kind': 'one', 'id': r['id'], 'date': r['date'],
                'course_name': r['course_name'] or '', 'hours': r['hours'] or 0,
                'status': r['status'], 'start_time': r['start_time'], 'end_time': r['end_time'],
                'institution_id': r['institution_id'], 'institution_name': inst_name,
                'class_name': '', 'head_count': 1 if r['status'] == '完成' else 0,
                'absent_count': 1 if r['status'] in ('请假', '取消') else 0,
                'members': [{
                    'student_id': r['student_id'], 'student_name': r['student_name'] or '（未知学生）',
                    'status': '到场' if r['status'] == '完成' else r['status'],
                    'record_id': rec['id'] if rec else None,
                    'homework_status': hw,
                }],
                'record_written': 1 if (rec and r['status'] == '完成') else 0,
                'record_total': 1 if r['status'] == '完成' else 0,
                'fee': fee_of(r['institution_id'], r['student_id'], r['hours'], 1),
            })

        # ---------- 班课（class_sessions + session_students） ----------
        csql = _SESSION_SELECT + ' WHERE cs.date>=? AND cs.date<=?'
        cparams = [start, end]
        if inst_filter is not None:
            csql += ' AND cs.institution_id=?'
            cparams.append(inst_filter)
        csql += ' ORDER BY cs.date, cs.id'
        for r in conn.execute(csql, cparams).fetchall():
            members = _session_students(conn, r['id'])
            if stu_filter is not None:
                members = [m for m in members if m['student_id'] == stu_filter]
                if not members:
                    continue
            for m in members:
                if m['status'] in ('请假', '取消'):
                    continue
                rec = rec_by_session_stu.get((r['id'], m['student_id']))
                # _session_students 已按 MAX(id) 带出 record；这里以索引为准做交叉校验
                hw = (rec['homework_status'] if rec else (m.get('homework_status') or '未写'))
                m['homework_status'] = hw
                if r['status'] == '完成':
                    hw_bucket[hw if hw in hw_bucket else '未写'] += 1
            attended = [m for m in members if m['status'] not in ('请假', '取消')]
            absent = [m for m in members if m['status'] in ('请假', '取消')]
            written = (len([m for m in members if m.get('record_id') or
                            rec_by_session_stu.get((r['id'], m['student_id']))])
                       if r['status'] == '完成' else 0)
            items.append({
                'kind': 'class', 'id': r['id'], 'date': r['date'],
                'course_name': r['course_name'] or '', 'hours': r['hours'] or 0,
                'status': r['status'], 'start_time': r['start_time'], 'end_time': r['end_time'],
                'institution_id': r['institution_id'],
                'institution_name': (SELF_RECRUIT_INST_NAME
                                     if r['institution_id'] == SELF_RECRUIT_INSTITUTION_ID
                                     else (r['institution_name'] or '机构#%s' % r['institution_id'])),
                'class_name': r['class_name'] or '',
                'head_count': len(attended) if r['status'] == '完成' else 0,
                'absent_count': len(absent),
                'members': members,
                'record_written': written,
                'record_total': len(attended) if r['status'] == '完成' else 0,
                'fee': _class_fee_of(r, len(attended), fee_of),
            })

        items.sort(key=lambda x: (x['date'], x['kind'], x['id']))

        done = [i for i in items if i['status'] == '完成']
        summary = {
            'sessions': len(items),
            'class_count': len([i for i in items if i['kind'] == 'class']),
            'one_count': len([i for i in items if i['kind'] == 'one']),
            'hours_all': round(sum(i['hours'] for i in items), 2),
            'hours_done': round(sum(i['hours'] for i in done), 2),
            'attended_person_times': sum(i['head_count'] for i in done),
            'absent_person_times': sum(i['absent_count'] for i in done),
            'record_written': sum(i['record_written'] for i in done),
            'record_expected': sum(i['record_total'] for i in done),
            'salary_done': round(sum((i['fee']['amount'] or 0) for i in done
                                     if i['fee']['configured']), 2),
            'fee_missing': len([i for i in done if not i['fee']['configured']]),
            'fee_mode_warning': len([i for i in done if i['fee'].get('warning')]),
            'hw': hw_bucket,
            'missing_records': [{'kind': i['kind'], 'id': i['id'], 'date': i['date'],
                                 'course_name': i['course_name']}
                                for i in done if i['record_written'] == 0],
            'pending_past': [{'kind': i['kind'], 'id': i['id'], 'date': i['date'],
                              'course_name': i['course_name']}
                             for i in items if i['status'] == '计划' and i['date'] < today.isoformat()],
        }
        return jsonify({'range': [start, end], 'summary': summary,
                        'institutions': [{'id': k, 'name': v} for k, v in inst_names.items()],
                        'items': items})
    finally:
        conn.close()


@app.route('/api/class-sessions', methods=['POST'])
def api_class_session_create():
    d = request.get_json(force=True) or {}
    try:
        sdate = _req_date(d.get('date'))
        hours = _req_number(d.get('hours', 2), 'hours', minimum=0)
        start_time, end_time = _req_time_range(d)
        hours = _hours_from_range(start_time, end_time, hours)
        inst_id = _req_int(d.get('institution_id'), 'institution_id')
    except _BadInput as e:
        return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM institutions WHERE id=?', (inst_id,)).fetchone() is None:
            return jsonify({'error': '机构不存在'}), 400
        class_id = d.get('class_id')
        if class_id not in (None, ''):
            try:
                class_id = int(class_id)
            except (TypeError, ValueError):
                return jsonify({'error': 'class_id 必须是整数'}), 400
            if conn.execute('SELECT 1 FROM class_groups WHERE id=?', (class_id,)).fetchone() is None:
                return jsonify({'error': '班级不存在'}), 400
        else:
            class_id = None
        # 学生名单：来自请求显式 student_ids，或班级活跃成员自动带出
        raw_ids = d.get('student_ids')
        if raw_ids is not None:
            student_ids = []
            for v in raw_ids:
                try:
                    student_ids.append(int(v))
                except (TypeError, ValueError):
                    return jsonify({'error': 'student_ids 含非法整数'}), 400
        elif class_id is not None:
            rows = conn.execute(
                'SELECT student_id FROM class_rosters WHERE class_id=? AND left_at IS NULL '
                'ORDER BY joined_at, id', (class_id,)).fetchall()
            student_ids = [r['student_id'] for r in rows]
        else:
            student_ids = []
        if not student_ids:
            return jsonify({'error': '课次至少需要 1 名学生（选班级或传 student_ids）'}), 400
        fee_rule_id = d.get('fee_rule_id')
        if fee_rule_id in (None, ''):
            fee_rule_id = None
        else:
            try:
                fee_rule_id = int(fee_rule_id)
            except (TypeError, ValueError):
                return jsonify({'error': 'fee_rule_id 必须是整数'}), 400
        status = d.get('status', '完成')
        if status not in SCHEDULE_STATUSES:
            return jsonify({'error': _STATUS_HINT}), 400
        # 费率快照：此刻的 head_count = 全部学生（新建时都默认「完成」= 到场）。
        # 费率解析顺序：显式 fee_rule_id → 班级 fee_rule_id → 实时命中（班课排除 hourly 档）。
        # 先解析规则再算金额，一并落进 class_sessions，改费率后历史不漂移。
        rule = None
        if fee_rule_id is not None:
            rule = conn.execute('SELECT * FROM fee_rules WHERE id=?',
                                (fee_rule_id,)).fetchone()
        if rule is None and class_id is not None:
            grp = conn.execute('SELECT fee_rule_id FROM class_groups WHERE id=?',
                               (class_id,)).fetchone()
            if grp and grp['fee_rule_id'] is not None:
                rule = conn.execute('SELECT * FROM fee_rules WHERE id=?',
                                    (grp['fee_rule_id'],)).fetchone()
        if rule is None:
            rule = _resolve_fee_rule(conn, 'institution', inst_id,
                                     exclude_modes=('hourly',))
        amount, breakdown = _calc_fee(rule, hours, len(student_ids))
        cur = conn.execute(
            '''INSERT INTO class_sessions(date,institution_id,class_id,course_name,
               fee_rule_id,hours,start_time,end_time,status,note,fee_amount,fee_breakdown)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
            (sdate, inst_id, class_id, d.get('course_name', ''), fee_rule_id, hours,
             start_time, end_time, status, d.get('note', ''), amount, breakdown))
        for sid in student_ids:
            conn.execute(
                'INSERT INTO session_students(session_id,student_id,status) VALUES(?,?,?)',
                (cur.lastrowid, sid, '完成'))
        conn.commit()
        row = conn.execute(_SESSION_SELECT + ' WHERE cs.id=?', (cur.lastrowid,)).fetchone()
        out = dict(row)
        out['students'] = _session_students(conn, cur.lastrowid)
        return jsonify(out), 201
    finally:
        conn.close()


@app.route('/api/class-sessions/<int:cid>/students/<int:std_id>', methods=['PATCH'])
def api_class_session_student_status(cid, std_id):
    """课后补录：标记单个学生本课次的状态（默认都来，只标请假/取消）。"""
    d = request.get_json(force=True) or {}
    status = d.get('status')
    if status not in SCHEDULE_STATUSES:
        return jsonify({'error': _STATUS_HINT}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            'UPDATE session_students SET status=? WHERE session_id=? AND student_id=?',
            (status, cid, std_id))
        if cur.rowcount == 0:
            return jsonify({'error': '该课次下无此学生'}), 404
        # 补录改变到场人数 → per_class/per_head 的钱跟着变，必须重算费率快照，
        # 否则「请假不计人头」的口径在快照落地后失效。重算口径与创建时一致：
        # 优先显式 fee_rule_id，否则实时命中机构费率。
        sess = conn.execute(
            'SELECT institution_id, hours, fee_rule_id, fee_amount FROM class_sessions '
            'WHERE id=?', (cid,)).fetchone()
        if sess['fee_amount'] is not None:
            head_count = conn.execute(
                "SELECT COUNT(*) FROM session_students WHERE session_id=? "
                "AND status NOT IN ('请假','取消')", (cid,)).fetchone()[0]
            rule = None
            if sess['fee_rule_id'] is not None:
                rule = conn.execute('SELECT * FROM fee_rules WHERE id=?',
                                    (sess['fee_rule_id'],)).fetchone()
            if rule is None:
                rule = _resolve_fee_rule(conn, 'institution', sess['institution_id'],
                                         exclude_modes=('hourly',))
            amount, breakdown = _calc_fee(rule, sess['hours'] or 0, head_count)
            conn.execute(
                'UPDATE class_sessions SET fee_amount=?, fee_breakdown=? WHERE id=?',
                (amount, breakdown, cid))
        conn.commit()
        return jsonify({'session_id': cid, 'student_id': std_id, 'status': status})
    finally:
        conn.close()


@app.route('/api/class-sessions/<int:cid>', methods=['DELETE'])
def api_class_session_delete(cid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM class_sessions WHERE id=?', (cid,))
        if cur.rowcount == 0:
            return jsonify({'error': '课次不存在'}), 404
        conn.execute('DELETE FROM session_students WHERE session_id=?', (cid,))
        # 学习记录是真实教学数据，不随课次删除；但必须断开指向已删课次的关联，
        # 否则留下 session_id 悬空的行（记录覆盖率/统计再也对不上）。
        detached = conn.execute(
            'UPDATE study_records SET session_id=NULL WHERE session_id=?', (cid,)).rowcount
        conn.commit()
        return jsonify({'deleted': cid, 'detached_records': detached})
    finally:
        conn.close()


@app.route('/api/class-sessions/<int:cid>/study-records', methods=['POST'])
def api_class_session_study_records(cid):
    """班课写学习记录：内容写一次，按到场学生拆成 N 条。

    需求 2（内容一致、作业不同）的落点：学习内容（content）对班课全员一致，
    写一次；作业（homework / homework_status）各人各填，走既有 PUT /api/study-records/<id>。
    到场 = session_students 里 status NOT IN ('请假','取消')；已为该课次写过记录的学生跳过（幂等）。
    """
    d = request.get_json(force=True) or {}
    content = str(d.get('content') or '').strip()
    homework = str(d.get('homework') or '')
    conn = _conn()
    try:
        sess = conn.execute(
            'SELECT cs.*, i.name AS institution_name FROM class_sessions cs '
            'LEFT JOIN institutions i ON i.id=cs.institution_id WHERE cs.id=?', (cid,)).fetchone()
        if sess is None:
            return jsonify({'error': '课次不存在'}), 404
        members = conn.execute(
            'SELECT ss.student_id, st.name AS student_name, st.type AS stype '
            'FROM session_students ss LEFT JOIN students st ON st.id=ss.student_id '
            'WHERE ss.session_id=? AND ss.status NOT IN (\'请假\',\'取消\') '
            'ORDER BY ss.id', (cid,)).fetchall()
        created = []
        skipped = []
        for m in members:
            # 幂等：该学生已为这个课次写过记录则跳过，不重复拆条。
            dup = conn.execute(
                'SELECT id FROM study_records WHERE session_id=? AND student_id=?',
                (cid, m['student_id'])).fetchone()
            if dup is not None:
                skipped.append({'student_id': m['student_id'],
                                'student_name': m['student_name'],
                                'existing_id': dup['id']})
                continue
            cur = conn.execute(
                '''INSERT INTO study_records(schedule_id,date,student_id,course_name,
                   content,homework,homework_status,institution_id,institution_name,session_id)
                   VALUES(NULL,?,?,?,?,?,?,?,?,?)''',
                (sess['date'], m['student_id'], sess['course_name'],
                 content, homework, '今日布置',
                 sess['institution_id'], sess['institution_name'], cid))
            created.append({'record_id': cur.lastrowid,
                            'student_id': m['student_id'],
                            'student_name': m['student_name']})
        conn.commit()
        return jsonify({'session_id': cid,
                        'course_name': sess['course_name'],
                        'created': created, 'skipped': skipped,
                        'created_count': len(created)}), 201
    finally:
        conn.close()


# ---------- 工资统计：仅 status='完成' 计入课时与工资 ----------
def _salary_summary_data(conn, window, year, month):
    """工资汇总口径（路由与首页共用）。

    仅「完成」的课计入课时与工资。计费统一走 fee_rules 三级命中（学生专属 >
    年级 > 机构默认）：
      - 机构 1v1（schedule 表，单人）按 hourly 定价；
      - 机构班课（class_sessions 表，多人）按到场人数套 per_class/per_head；
      - 自招课（institution_id=0）按自招统一费率单独成行。
    """
    if window == 'month':
        start = '%04d-%02d-01' % (year, month)
        ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
        end = '%04d-%02d-01' % (ny, nm)
        period = '%04d-%02d' % (year, month)
    else:
        start = '%04d-01-01' % year
        end = '%04d-01-01' % (year + 1)
        period = '%04d' % year

    # 按机构累加：先建桶
    inst_rows = conn.execute(
        'SELECT id, name FROM institutions ORDER BY id').fetchall()
    by_inst = {r['id']: {'institution_id': r['id'], 'name': r['name'],
                         'hours': 0.0, 'completed_count': 0, 'salary': 0.0,
                         'hourly_rate': 0.0}
               for r in inst_rows}
    # hourly_rate 展示用：取该机构默认档时薪（1v1 主口径），班课混入不影响工资本身
    for r in conn.execute(
            'SELECT scope_id, hourly_rate FROM fee_rules WHERE scope=? '
            'AND grade IS NULL AND student_id IS NULL',
            ('institution',)).fetchall():
        if r['scope_id'] in by_inst and r['hourly_rate'] is not None:
            by_inst[r['scope_id']]['hourly_rate'] = round(float(r['hourly_rate']), 2)

    # 1) 机构 1v1（schedule 表）：每小时按学生→年级→机构命中费率
    sched = conn.execute('''
        SELECT s.id, s.institution_id, s.student_id, s.hours, s.status
        FROM schedule s
        WHERE s.institution_id<>0 AND s.institution_id IS NOT NULL
          AND s.status='完成' AND s.date>=? AND s.date<?''', (start, end)).fetchall()
    for s in sched:
        rule = _resolve_fee_rule(conn, 'institution', s['institution_id'],
                                 student_id=s['student_id'])
        amount, _ = _calc_fee(rule, s['hours'] or 0, 1)
        if amount is None:
            amount = 0.0
        if s['institution_id'] in by_inst:
            b = by_inst[s['institution_id']]
            b['hours'] = round(b['hours'] + (s['hours'] or 0), 2)
            b['completed_count'] += 1
            b['salary'] = round(b['salary'] + amount, 2)

    # 2) 机构班课（class_sessions 表）：按到场人数套 per_class/per_head
    csess = conn.execute('''
        SELECT cs.id, cs.institution_id, cs.hours, cs.fee_rule_id, cs.status,
               cs.fee_amount
        FROM class_sessions cs
        WHERE cs.institution_id<>0 AND cs.institution_id IS NOT NULL
          AND cs.status='完成' AND cs.date>=? AND cs.date<?''', (start, end)).fetchall()
    for c in csess:
        head_count = conn.execute(
            "SELECT COUNT(*) FROM session_students WHERE session_id=? "
            "AND status NOT IN ('请假','取消')", (c['id'],)).fetchone()[0]
        # 优先用落库的费率快照；历史课次（fee_amount 为 NULL）才回退实时算。
        amount = c['fee_amount']
        if amount is None:
            rule = None
            if c['fee_rule_id'] is not None:
                rule = conn.execute('SELECT * FROM fee_rules WHERE id=?',
                                    (c['fee_rule_id'],)).fetchone()
            if rule is None:
                rule = _resolve_fee_rule(conn, 'institution', c['institution_id'])
            amount, _ = _calc_fee(rule, c['hours'] or 0, head_count)
        if amount is None:
            amount = 0.0
        if c['institution_id'] in by_inst:
            b = by_inst[c['institution_id']]
            b['hours'] = round(b['hours'] + (c['hours'] or 0), 2)
            b['completed_count'] += 1
            b['salary'] = round(b['salary'] + amount, 2)

    items = [by_inst[i] for i in sorted(by_inst)]
    total_hours = round(sum(it['hours'] for it in items), 2)
    total_salary = round(sum(it['salary'] for it in items), 2)

    # 自招课：仍按 schedule 表（自招 1v1 按学生级费率，保持原口径）。
    sr = conn.execute('''
        SELECT COALESCE(SUM(s.hours),0) AS hours,
               COUNT(*) AS completed_count
        FROM schedule s
        WHERE s.institution_id=? AND s.status='完成'
          AND s.date>=? AND s.date<?''',
        (SELF_RECRUIT_INSTITUTION_ID, start, end)).fetchone()
    sr_hours = round(float(sr['hours']), 2)
    sr_count = int(sr['completed_count'])
    self_recruit = None
    if sr_count:
        sr_rate = round(float(_self_recruit_rate(conn)), 2)
        sr_salary = round(sr_hours * sr_rate, 2)
        self_recruit = {'institution_id': SELF_RECRUIT_INSTITUTION_ID,
                        'name': '自招（不挂机构）',
                        'hourly_rate': sr_rate, 'hours': sr_hours,
                        'completed_count': sr_count, 'salary': sr_salary}
        items.append(self_recruit)
        total_hours = round(total_hours + sr_hours, 2)
        total_salary = round(total_salary + sr_salary, 2)
    return {'window': window, 'period': period, 'range': [start, end],
            'total_hours': total_hours, 'total_salary': total_salary,
            'by_institution': items, 'self_recruit': self_recruit}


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
    if window == 'month' and (month < 1 or month > 12):
        return jsonify({'error': 'month 必须是 1-12'}), 400

    conn = _conn()
    try:
        return jsonify(_salary_summary_data(conn, window, year, month))
    finally:
        conn.close()


# ==================== 学习记录 + 周长图导出 ====================
# study_records 原有 date/student_id/course_name/content/homework/homework_status 字段不变；
# 作业状态扩为四态，但工作台/学员档案里的「三态分布」仍只统计前三态。
HOMEWORK_STATUSES = ('全部完成', '部分完成', '没有写')
ALL_HOMEWORK_STATUSES = HOMEWORK_STATUSES + ('今日布置',)
PHRASE_KINDS = ('content', 'homework')
_STUDY_SELECT = '''SELECT sr.*, COALESCE(st.name, st2.name) AS student_name
    FROM study_records sr
    LEFT JOIN students st ON st.id = sr.student_id
    LEFT JOIN schedule s ON s.id = sr.schedule_id
    LEFT JOIN students st2 ON st2.id = s.student_id '''

# 学习记录自带的机构快照：机构 id=0 是自招课哨兵（与 schedule 表同一约定），
# 名称在保存当时抄一份进记录，机构之后改名/删除都不改历史记录。
SELF_RECRUIT_INST_NAME = '自招（不挂机构）'


def _week_range(start=None, end=None):
    """未指定区间时取本周一~周日。"""
    if start and end:
        return start, end
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    return monday.isoformat(), (monday + timedelta(days=6)).isoformat()


def _like_pattern(q):
    return '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


# ---------- 课程目录管理：专题 → 二级分组 → 条目 ----------
# 层级只有两层半：专题（course_topics）是实体，二级分组是 courses.grp 上的文本，
# 条目是 courses 行。分组不单独建表——它没有自己的属性（没有课时、没有说明），
# 改名就是批量 UPDATE courses.grp，多一张表只会多一份要同步的状态。
COURSE_ITEM_SELECT = '''
    SELECT c.id, c.name, c.content, c.topic_id, c.grp, c.sort_order,
           c.content_prev, c.content_updated_at,
           t.name AS topic_name
    FROM courses c LEFT JOIN course_topics t ON t.id = c.topic_id'''


def _course_item(row):
    return {'id': row['id'], 'name': row['name'], 'content': row['content'] or '',
            'topic_id': row['topic_id'], 'topic_name': row['topic_name'],
            'grp': row['grp'] or '', 'sort_order': int(row['sort_order'] or 0),
            # 反向沉淀状态：content_prev 非空 = 可撤销一次；content_updated_at 非空 = 曾被记录覆盖。
            'content_prev': row['content_prev'], 'content_updated_at': row['content_updated_at']}


def _course_content_view(row):
    """adopt / revert 的返回体：只回标准内容本身与可撤销状态。"""
    return {'id': row['id'], 'name': row['name'], 'content': row['content'] or '',
            'content_prev': row['content_prev'], 'content_updated_at': row['content_updated_at']}


def _topic_node(tid, name, bucket):
    """把一个专题下的条目切成「二级分组 + 无分组条目」两块。"""
    groups, order = {}, []
    for it in bucket:
        g = it['grp']
        if not g:
            groups.setdefault('', []).append(it)
            continue
        if g not in order:
            order.append(g)
            groups[g] = []
        groups[g].append(it)
    return {
        'id': tid,
        'name': name,
        'count': len(bucket),
        'groups': [{'name': g, 'count': len(groups[g]), 'items': groups[g]} for g in order],
        'loose': groups.get('', []),
    }


def _topic_exists(conn, tid):
    if tid is None:
        return True
    return conn.execute('SELECT 1 FROM course_topics WHERE id=?', (tid,)).fetchone() is not None


def _course_fields(d, row=None):
    """解析条目字段；返回 (payload, error)。"""
    def pick(key, default=None):
        if key in d:
            return d[key]
        if row is not None:
            return row[key]
        return default

    name = str(pick('name') or '').strip()
    if not name:
        return None, '课程名称必填'
    content = str(pick('content') or '')
    raw_topic = pick('topic_id')
    if raw_topic in ('', None):
        topic_id = None
    else:
        try:
            topic_id = int(raw_topic)
        except (TypeError, ValueError):
            return None, 'topic_id 必须是整数'
        if topic_id <= 0:
            topic_id = None
    grp = str(pick('grp') or '').strip() or None
    return {'name': name, 'content': content, 'topic_id': topic_id, 'grp': grp}, None


@app.route('/api/course-catalog')
def api_course_catalog():
    """课程目录树：按专题分组，专题内再按二级分组。一次全量返回（当前量级几百条）。"""
    conn = _conn()
    try:
        topics = _list(conn.execute(
            'SELECT id,name,sort_order FROM course_topics ORDER BY sort_order,id').fetchall())
        rows = conn.execute(COURSE_ITEM_SELECT + ' ORDER BY c.sort_order, c.id').fetchall()
        by_topic = {}
        for r in rows:
            by_topic.setdefault(r['topic_id'], []).append(_course_item(r))
        out = []
        for t in topics:
            out.append(_topic_node(t['id'], t['name'], by_topic.pop(t['id'], [])))
        # topic_id 为空、或指向已被删掉的专题 → 统一收进「未分类」，不让条目消失
        orphan = by_topic.pop(None, [])
        for tid, bucket in by_topic.items():
            orphan.extend(bucket)
        if orphan:
            out.append(_topic_node(0, '未分类', orphan))
        return jsonify({'topics': out, 'total': len(rows)})
    finally:
        conn.close()


@app.route('/api/course-topics', methods=['POST'])
def api_course_topic_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name') or '').strip()
    if not name:
        return jsonify({'error': '专题名称必填'}), 400
    conn = _conn()
    try:
        nxt = conn.execute(
            'SELECT COALESCE(MAX(sort_order),0)+1 FROM course_topics').fetchone()[0]
        try:
            cur = conn.execute('INSERT INTO course_topics(name,sort_order) VALUES(?,?)',
                               (name, nxt))
        except sqlite3.IntegrityError:
            return jsonify({'error': '专题「%s」已存在' % name}), 400
        conn.commit()
        return jsonify({'id': cur.lastrowid, 'name': name, 'sort_order': nxt}), 201
    finally:
        conn.close()


@app.route('/api/course-topics/<int:tid>', methods=['PUT'])
def api_course_topic_update(tid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute('SELECT id,name,sort_order FROM course_topics WHERE id=?',
                           (tid,)).fetchone()
        if row is None:
            return jsonify({'error': '专题不存在'}), 404
        name = str(d.get('name', row['name']) or '').strip()
        if not name:
            return jsonify({'error': '专题名称必填'}), 400
        try:
            conn.execute('UPDATE course_topics SET name=? WHERE id=?', (name, tid))
        except sqlite3.IntegrityError:
            return jsonify({'error': '专题「%s」已存在' % name}), 400
        conn.commit()
        return jsonify({'id': tid, 'name': name, 'sort_order': row['sort_order']})
    finally:
        conn.close()


@app.route('/api/course-topics/<int:tid>', methods=['DELETE'])
def api_course_topic_delete(tid):
    """专题下还有条目就拒删——硬删会让这些课程掉进「未分类」，用户并不想这样。"""
    conn = _conn()
    try:
        row = conn.execute('SELECT name FROM course_topics WHERE id=?', (tid,)).fetchone()
        if row is None:
            return jsonify({'error': '专题不存在'}), 404
        n = conn.execute('SELECT COUNT(*) FROM courses WHERE topic_id=?', (tid,)).fetchone()[0]
        if n:
            return jsonify({'error': '专题「%s」下还有 %d 条课程，先删条目或改归属再删专题'
                                     % (row['name'], n), 'courses': n}), 409
        conn.execute('DELETE FROM course_topics WHERE id=?', (tid,))
        conn.commit()
        return jsonify({'deleted': tid})
    finally:
        conn.close()


@app.route('/api/course-groups', methods=['PUT'])
def api_course_group_rename():
    """二级分组改名：to 传空等于取消分组（条目还在，只是回到专题平铺层）。"""
    d = request.get_json(force=True) or {}
    raw_topic = d.get('topic_id')
    old = str(d.get('from') or '').strip()
    new = str(d.get('to') or '').strip()
    if raw_topic in ('', None) or not old:
        return jsonify({'error': 'topic_id 与 from 必填'}), 400
    try:
        tid = int(raw_topic)
    except (TypeError, ValueError):
        return jsonify({'error': 'topic_id 必须是整数'}), 400
    if old == new:
        return jsonify({'updated': 0})
    conn = _conn()
    try:
        if not _topic_exists(conn, tid):
            return jsonify({'error': '专题不存在'}), 404
        cur = conn.execute('UPDATE courses SET grp=? WHERE topic_id=? AND grp=?',
                           (new or None, tid, old))
        conn.commit()
        if cur.rowcount == 0:
            return jsonify({'error': '专题「%s」下没有「%s」这个分组' % (tid, old)}), 404
        return jsonify({'updated': cur.rowcount, 'from': old, 'to': new})
    finally:
        conn.close()


@app.route('/api/courses')
def api_courses_list():
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(
            COURSE_ITEM_SELECT + ' ORDER BY t.sort_order, c.sort_order, c.id').fetchall()))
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
    payload, err = _course_fields(d)
    if err:
        return jsonify({'error': err}), 400
    conn = _conn()
    try:
        if not _topic_exists(conn, payload['topic_id']):
            return jsonify({'error': '专题不存在'}), 400
        nxt = conn.execute(
            'SELECT COALESCE(MAX(sort_order),0)+10 FROM courses WHERE topic_id IS ?',
            (payload['topic_id'],)).fetchone()[0] if payload['topic_id'] is not None else \
            conn.execute('SELECT COALESCE(MAX(sort_order),0)+10 FROM courses '
                         'WHERE topic_id IS NULL').fetchone()[0]
        try:
            cur = conn.execute(
                'INSERT INTO courses(name,content,topic_id,grp,sort_order) VALUES(?,?,?,?,?)',
                (payload['name'], payload['content'], payload['topic_id'],
                 payload['grp'], nxt))
        except sqlite3.IntegrityError:
            return jsonify({'error': '课程「%s」已存在' % payload['name']}), 400
        conn.commit()
        row = conn.execute(COURSE_ITEM_SELECT + ' WHERE c.id=?', (cur.lastrowid,)).fetchone()
        return jsonify(_course_item(row)), 201
    finally:
        conn.close()


@app.route('/api/courses/<int:cid>', methods=['PUT'])
def api_course_update(cid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        row = conn.execute(COURSE_ITEM_SELECT + ' WHERE c.id=?', (cid,)).fetchone()
        if row is None:
            return jsonify({'error': '课程不存在'}), 404
        payload, err = _course_fields(d, row)
        if err:
            return jsonify({'error': err}), 400
        if not _topic_exists(conn, payload['topic_id']):
            return jsonify({'error': '专题不存在'}), 400
        # 手动改了标准内容，上一版快照就失效：不清空的话，「撤销」会把手改的内容
        # 覆盖回采纳前的版本，用户看不出为什么。改了内容即失去撤销资格。
        sql = 'UPDATE courses SET name=?,content=?,topic_id=?,grp=?'
        params = [payload['name'], payload['content'], payload['topic_id'], payload['grp']]
        if (payload['content'] or '') != (row['content'] or ''):
            sql += ',content_prev=NULL,content_updated_at=NULL'
        sql += ' WHERE id=?'
        try:
            conn.execute(sql, params + [cid])
        except sqlite3.IntegrityError:
            return jsonify({'error': '课程「%s」已存在' % payload['name']}), 400
        conn.commit()
        out = conn.execute(COURSE_ITEM_SELECT + ' WHERE c.id=?', (cid,)).fetchone()
        return jsonify(_course_item(out))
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


# ---------- 标准内容反向沉淀：记录 → 课程目录（覆盖前留一版，可撤销一次） ----------
COURSE_CONTENT_MAX_LEN = 5000


@app.route('/api/courses/<int:cid>/adopt', methods=['POST'])
def api_course_content_adopt(cid):
    """把一条学习记录的内容采纳为课程标准内容。绝不自动调用，必须由用户确认后请求。"""
    d = request.get_json(force=True) or {}
    content = str(d.get('content') or '')
    if not content.strip():
        return jsonify({'error': '课程内容不能为空'}), 400
    if len(content) > COURSE_CONTENT_MAX_LEN:
        return jsonify({'error': '课程内容超过 %d 字符' % COURSE_CONTENT_MAX_LEN}), 400
    conn = _conn()
    try:
        row = conn.execute('SELECT id, content FROM courses WHERE id=?', (cid,)).fetchone()
        if row is None:
            return jsonify({'error': '课程不存在'}), 404
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        # 只留上一版：第二次覆盖时，旧的一版直接被新的上一版顶掉。
        conn.execute(
            'UPDATE courses SET content_prev=?, content=?, content_updated_at=? WHERE id=?',
            (row['content'], content, now, cid))
        conn.commit()
        out = conn.execute(COURSE_ITEM_SELECT + ' WHERE c.id=?', (cid,)).fetchone()
        return jsonify(_course_content_view(out))
    finally:
        conn.close()


@app.route('/api/courses/<int:cid>/revert', methods=['POST'])
def api_course_content_revert(cid):
    """撤销一次标准内容覆盖：回到上一版，撤销记录一并清空（视为原始状态）。"""
    conn = _conn()
    try:
        row = conn.execute(
            'SELECT id, content_prev FROM courses WHERE id=?', (cid,)).fetchone()
        if row is None:
            return jsonify({'error': '课程不存在'}), 404
        if row['content_prev'] is None:
            return jsonify({'error': '没有可撤销的上一版标准内容'}), 409
        conn.execute(
            'UPDATE courses SET content=?, content_prev=NULL, content_updated_at=NULL WHERE id=?',
            (row['content_prev'], cid))
        conn.commit()
        out = conn.execute(COURSE_ITEM_SELECT + ' WHERE c.id=?', (cid,)).fetchone()
        return jsonify(_course_content_view(out))
    finally:
        conn.close()


# ---------- 讲义照片：文件落盘 data/uploads/，库里只存相对路径 ----------
_ALLOWED_PHOTO_EXT = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp')
_MAX_PHOTO_BYTES = 10 * 1024 * 1024


def _photo_view(row):
    return {
        'id': row['id'],
        'record_id': row['record_id'],
        'path': row['path'],
        'url': '/uploads/' + os.path.basename(row['path']),
        'created_at': row['created_at'],
    }


def _remove_uploaded_file(path):
    """只删 data/uploads/ 内的文件，库里被塞进外部路径时不动。

    Windows 上刚预览过的文件可能短暂被占用，重试几次再放弃。
    """
    if not path:
        return
    target = os.path.abspath(os.path.join(app.root_path, path))
    root = os.path.abspath(UPLOAD_DIR)
    try:
        if os.path.commonpath([target, root]) != root or not os.path.isfile(target):
            return
    except (ValueError, OSError):
        return
    for attempt in range(4):
        try:
            os.remove(target)
            return
        except OSError:
            if attempt < 3:
                time.sleep(0.05)


def _attach_photos(conn, records):
    """一次查询把照片挂到记录上，避免逐条查库。"""
    ids = [r['id'] for r in records if r.get('id') is not None]
    buckets = {}
    if ids:
        marks = ','.join('?' * len(ids))
        rows = conn.execute(
            'SELECT * FROM study_photos WHERE record_id IN (%s) '
            'ORDER BY record_id, sort_order, id' % marks, ids).fetchall()
        for p in rows:
            buckets.setdefault(p['record_id'], []).append(_photo_view(p))
    for r in records:
        r['photos'] = buckets.get(r.get('id'), [])
    return records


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
    try:
        date_s = _req_date(date_s)
    except _BadInput as e:
        return None, str(e)
    if not course_name:
        return None, '课程名称必填'
    if status not in ALL_HOMEWORK_STATUSES:
        return None, '作业状态只能是 全部完成/部分完成/没有写/今日布置'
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
        rows = _list(conn.execute(sql, params).fetchall())
        return jsonify(_attach_photos(conn, rows))
    finally:
        conn.close()


def _complete_linked_lesson(conn, schedule_id):
    """写了学习记录即视为这节课已上：把关联排课从「计划」推到「完成」。

    请假/取消是用户的显式表态，不覆盖；无 schedule_id 的记录不牵连任何排课。
    """
    if not schedule_id:
        return None
    row = conn.execute('SELECT id,status FROM schedule WHERE id=?',
                       (schedule_id,)).fetchone()
    if row is None or row['status'] != '计划':
        return None
    conn.execute("UPDATE schedule SET status='完成' WHERE id=?", (schedule_id,))
    return schedule_id


def _resolve_record_institution(conn, schedule_id, student_id):
    """算出这条学习记录该落哪个机构，返回 (institution_id, institution_name)。

    优先级：
    1. 带 schedule_id → 以那节课的机构为准（自招课 institution_id=0）。
    2. 否则按学生推断：自招学生 → 0；代课学生 → 学生当前归属机构。
    3. 都没有可靠线索 → (None, None)，不按「同日同学生」猜。

    institution_name 是保存当时的快照：机构之后改名或删除，已存记录不跟着变。
    """
    if schedule_id:
        row = conn.execute(
            'SELECT s.institution_id AS iid, i.name AS iname FROM schedule s '
            'LEFT JOIN institutions i ON i.id = s.institution_id WHERE s.id=?',
            (schedule_id,)).fetchone()
        if row is not None and row['iid'] is not None:
            if row['iid'] == SELF_RECRUIT_INSTITUTION_ID:
                return SELF_RECRUIT_INSTITUTION_ID, SELF_RECRUIT_INST_NAME
            return row['iid'], row['iname']
    if student_id:
        row = conn.execute(
            'SELECT st.type AS stype, st.institution_id AS iid, i.name AS iname '
            'FROM students st LEFT JOIN institutions i ON i.id = st.institution_id '
            'WHERE st.id=?', (student_id,)).fetchone()
        if row is not None:
            if row['stype'] == SELF_RECRUIT_TYPE:
                return SELF_RECRUIT_INSTITUTION_ID, SELF_RECRUIT_INST_NAME
            if row['iid'] is not None:
                return row['iid'], row['iname']
    return None, None


@app.route('/api/study-records', methods=['POST'])
def api_study_record_create():
    d = request.get_json(force=True) or {}
    payload, err = _record_payload(d)
    if err:
        return jsonify({'error': err}), 400
    conn = _conn()
    try:
        # 同一节课只允许一条学习记录：否则课时与记录条数会重复统计，
        # 排课卡上也看不出已经记过。编辑同一条走 PUT，不受这里影响。
        if payload['schedule_id'] is not None:
            dup = conn.execute(
                'SELECT MAX(id) AS rid FROM study_records WHERE schedule_id=?',
                (payload['schedule_id'],)).fetchone()
            if dup is not None and dup['rid'] is not None:
                return jsonify({'error': '这节课已有学习记录',
                                'existing_id': dup['rid']}), 409
        institution_id, institution_name = _resolve_record_institution(
            conn, payload['schedule_id'], payload['student_id'])
        cur = conn.execute(
            '''INSERT INTO study_records(schedule_id,date,student_id,course_name,
               content,homework,homework_status,institution_id,institution_name)
               VALUES(?,?,?,?,?,?,?,?,?)''',
            (payload['schedule_id'], payload['date'], payload['student_id'],
             payload['course_name'], payload['content'], payload['homework'],
             payload['homework_status'], institution_id, institution_name))
        completed_lesson = _complete_linked_lesson(conn, payload['schedule_id'])
        conn.commit()
        row = conn.execute(_STUDY_SELECT + ' WHERE sr.id=?',
                           (cur.lastrowid,)).fetchone()
        result = dict(row)
        result['linked_lesson_completed'] = completed_lesson
        result = _attach_photos(conn, [result])[0]
        return jsonify(result), 201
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
        # 换了排课、换了学生都要重算机构快照；请求里没带 schedule_id 时沿用原值。
        institution_id, institution_name = _resolve_record_institution(
            conn, payload['schedule_id'], payload['student_id'])
        conn.execute(
            '''UPDATE study_records SET schedule_id=?,date=?,student_id=?,course_name=?,
               content=?,homework=?,homework_status=?,institution_id=?,institution_name=?
               WHERE id=?''',
            (payload['schedule_id'], payload['date'], payload['student_id'],
             payload['course_name'], payload['content'], payload['homework'],
             payload['homework_status'], institution_id, institution_name, rid))
        completed_lesson = _complete_linked_lesson(conn, payload['schedule_id'])
        conn.commit()
        updated = conn.execute(_STUDY_SELECT + ' WHERE sr.id=?', (rid,)).fetchone()
        result = dict(updated)
        result['linked_lesson_completed'] = completed_lesson
        result = _attach_photos(conn, [result])[0]
        return jsonify(result)
    finally:
        conn.close()


@app.route('/api/study-records/<int:rid>', methods=['DELETE'])
def api_study_record_delete(rid):
    conn = _conn()
    try:
        photos = conn.execute('SELECT path FROM study_photos WHERE record_id=?',
                              (rid,)).fetchall()
        cur = conn.execute('DELETE FROM study_records WHERE id=?', (rid,))
        if cur.rowcount == 0:
            return jsonify({'error': '学习记录不存在'}), 404
        conn.execute('DELETE FROM study_photos WHERE record_id=?', (rid,))
        conn.commit()
    finally:
        conn.close()
    for p in photos:
        _remove_uploaded_file(p['path'])
    return jsonify({'deleted': rid})


# ---------- 讲义照片上传 / 预览 / 删除 ----------
@app.route('/uploads/<filename>')
def uploaded_photo(filename):
    return send_from_directory(UPLOAD_DIR, filename)


@app.route('/api/study-records/<int:rid>/photos', methods=['POST'])
def api_study_photo_upload(rid):
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM study_records WHERE id=?',
                        (rid,)).fetchone() is None:
            return jsonify({'error': '学习记录不存在'}), 404
    finally:
        conn.close()
    f = request.files.get('photo')
    if f is None or not f.filename:
        return jsonify({'error': '请选择图片文件'}), 400
    if os.path.splitext(f.filename)[1].lower() not in _ALLOWED_PHOTO_EXT:
        return jsonify({'error': '只支持 png/jpg/jpeg/gif/webp/bmp 图片'}), 400
    data = f.read(_MAX_PHOTO_BYTES + 1)
    if len(data) > _MAX_PHOTO_BYTES:
        return jsonify({'error': '单张图片不能超过 10MB'}), 400
    if not data:
        return jsonify({'error': '图片内容为空'}), 400
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = datetime.now().strftime('%Y%m%d%H%M%S') + '_' + uuid.uuid4().hex[:12] + \
        os.path.splitext(f.filename)[1].lower()
    dest = os.path.join(UPLOAD_DIR, name)
    with open(dest, 'wb') as out:
        out.write(data)
    rel = 'data/uploads/' + name
    conn = _conn()
    try:
        nxt = conn.execute(
            'SELECT COALESCE(MAX(sort_order),0)+1 AS n FROM study_photos '
            'WHERE record_id=?', (rid,)).fetchone()['n']
        cur = conn.execute(
            'INSERT INTO study_photos(record_id,path,sort_order,created_at) '
            'VALUES(?,?,?,?)',
            (rid, rel, nxt, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        conn.commit()
        row = conn.execute('SELECT * FROM study_photos WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(_photo_view(row)), 201
    except Exception:
        _remove_uploaded_file(rel)
        raise
    finally:
        conn.close()


@app.route('/api/study-photos/<int:pid>', methods=['DELETE'])
def api_study_photo_delete(pid):
    conn = _conn()
    try:
        row = conn.execute('SELECT path FROM study_photos WHERE id=?',
                           (pid,)).fetchone()
        if row is None:
            return jsonify({'error': '照片不存在'}), 404
        conn.execute('DELETE FROM study_photos WHERE id=?', (pid,))
        conn.commit()
    finally:
        conn.close()
    _remove_uploaded_file(row['path'])
    return jsonify({'deleted': pid})


# ---------- 常用语：与课程名 + 类型绑定 ----------
@app.route('/api/course-phrases')
def api_course_phrases_list():
    course = request.args.get('course_name', '').strip()
    kind = request.args.get('kind', '')
    if not course or kind not in PHRASE_KINDS:
        return jsonify([])
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT id,course_name,kind,text,use_count FROM course_phrases '
            'WHERE course_name=? AND kind=? ORDER BY use_count DESC, id ASC',
            (course, kind)).fetchall()
        return jsonify(_list(rows))
    finally:
        conn.close()


@app.route('/api/course-phrases', methods=['POST'])
def api_course_phrase_create():
    d = request.get_json(force=True) or {}
    course = str(d.get('course_name') or '').strip()
    kind = str(d.get('kind') or '')
    text = str(d.get('text') or '').strip()
    if not course or kind not in PHRASE_KINDS or not text:
        return jsonify({'error': '课程名、类型和常用语文本均必填'}), 400
    conn = _conn()
    try:
        row = conn.execute(
            'SELECT id FROM course_phrases WHERE course_name=? AND kind=? AND text=?',
            (course, kind, text)).fetchone()
        if row:
            conn.execute('UPDATE course_phrases SET use_count=use_count+1 WHERE id=?',
                         (row['id'],))
            pid, created = row['id'], False
        else:
            cur = conn.execute(
                'INSERT INTO course_phrases(course_name,kind,text,use_count) '
                'VALUES(?,?,?,0)', (course, kind, text))
            pid, created = cur.lastrowid, True
        conn.commit()
        out = conn.execute(
            'SELECT id,course_name,kind,text,use_count FROM course_phrases WHERE id=?',
            (pid,)).fetchone()
        return jsonify(dict(out)), 201 if created else 200
    finally:
        conn.close()


@app.route('/api/course-phrases/<int:pid>', methods=['DELETE'])
def api_course_phrase_delete(pid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM course_phrases WHERE id=?', (pid,))
        if cur.rowcount == 0:
            return jsonify({'error': '常用语不存在'}), 404
        conn.commit()
    finally:
        conn.close()
    return jsonify({'deleted': pid})


@app.route('/api/course-phrases/<int:pid>/use', methods=['POST'])
def api_course_phrase_use(pid):
    conn = _conn()
    try:
        cur = conn.execute(
            'UPDATE course_phrases SET use_count=use_count+1 WHERE id=?', (pid,))
        if cur.rowcount == 0:
            return jsonify({'error': '常用语不存在'}), 404
        conn.commit()
        row = conn.execute(
            'SELECT id,course_name,kind,text,use_count FROM course_phrases WHERE id=?',
            (pid,)).fetchone()
        return jsonify(dict(row))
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


# 周报长图里的讲义照片缩略图：宽固定 240，一行最多 2 张，最多 4 张
_PHOTO_THUMB_W = 240
_PHOTO_COLS = 2
_PHOTO_MAX_SHOWN = 4
_PHOTO_GAP = 12


def _photo_abs_path(path):
    """库里存的是 data/uploads/xxx 相对路径，转成本机绝对路径。"""
    if not path:
        return None
    if os.path.isabs(path):
        return path
    return os.path.join(app.root_path, path)


def _study_photo_thumbs(photos):
    """探测可显示的照片尺寸：宽固定 240，高按原图比例。

    文件缺失或 PIL 打不开的静默丢弃，不让导出 500；只读文件头取尺寸，
    不把整张原图留到内存里（真正绘制时再 thumbnail 缩小）。
    """
    thumbs = []
    for p in photos or []:
        full = _photo_abs_path(p.get('path'))
        if not full or not os.path.isfile(full):
            continue
        try:
            with Image.open(full) as im:
                w0, h0 = im.size
        except (OSError, ValueError):
            continue
        if not w0 or not h0:
            continue
        th = int(round(_PHOTO_THUMB_W * h0 / float(w0)))
        th = max(1, min(th, 1000))   # 极端长图给个上限，避免长图失控
        thumbs.append({'path': full, 'w': _PHOTO_THUMB_W, 'h': th})
    return thumbs


def _photo_grid(thumbs):
    """把缩略图切成行，返回 (按行分组, 每行高度, 超出张数)。"""
    shown = thumbs[:_PHOTO_MAX_SHOWN]
    rows = [shown[i:i + _PHOTO_COLS] for i in range(0, len(shown), _PHOTO_COLS)]
    row_heights = [max(t['h'] for t in row) for row in rows]
    overflow = max(0, len(thumbs) - len(shown))
    return rows, row_heights, overflow


def _paste_photo_thumb(canvas, draw, thumb, x, y):
    """把一张缩略图贴到画布指定位置，加 1px 浅灰边框。

    PIL 是惰性加载，这里 with 打开用完即关，避免泄漏文件句柄；
    大图先 thumbnail() 缩到目标宽度再贴，不把原图全尺寸铺到画布上。
    """
    full = thumb['path']
    w, h = thumb['w'], thumb['h']
    if not os.path.isfile(full):
        return
    patch = None
    try:
        with Image.open(full) as src:
            src.thumbnail((w, h))
            size = src.size
            patch = Image.new('RGB', size, (255, 255, 255))
            if src.mode in ('RGBA', 'LA') or (
                    src.mode == 'P' and 'transparency' in src.info):
                rgba = src.convert('RGBA')
                try:
                    patch.paste(rgba, (0, 0), rgba)
                finally:
                    rgba.close()
            else:
                rgb = src.convert('RGB')
                try:
                    patch.paste(rgb, (0, 0))
                finally:
                    rgb.close()
    except (OSError, ValueError):
        if patch is not None:
            patch.close()
        return
    try:
        canvas.paste(patch, (x, y))
    finally:
        patch.close()
    draw.rectangle([x, y, x + size[0] - 1, y + size[1] - 1],
                   outline=(226, 232, 240))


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
        # 照片按 sort_order, id 挂到记录上，导出时拼进卡片
        _attach_photos(conn, records)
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
        height = (30 + 34 + 26 + 26 + 22 + len(content_lines) * 26 +
                  8 + 22 + len(homework_lines) * 26 + 8 + 34 + 18)
        # 照片区：必须先算进卡片高度，否则会画到卡片/画布外
        rows, row_heights, overflow = _photo_grid(
            _study_photo_thumbs(r.get('photos') or []))
        photo_block = 0
        if rows:
            # 上留白 + 各行高度 + 行间距 + 下留白
            photo_block = 14 + sum(row_heights) + _PHOTO_GAP * (len(rows) - 1) + 14
            if overflow:
                photo_block += 22
        height += photo_block
        cards.append((r, content_lines, homework_lines, rows, row_heights,
                      overflow, height))

    gap = 16
    H = 170 + sum(c[6] for c in cards) + max(0, len(cards) - 1) * gap + 80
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
        '没有写': ((254, 226, 226), (185, 28, 28)),
        '今日布置': ((219, 234, 254), (30, 64, 175)),
    }
    if not cards:
        _round_rect(draw, [pad, y, W - pad, y + 120], 14,
                    fill='white', outline=(229, 231, 235))
        draw.text((pad + 20, y + 45), '本周暂无学习记录',
                  font=f_course, fill=(107, 114, 128))
    else:
        for idx, (r, clines, hlines, prows, prow_h, pover, height) in \
                enumerate(cards, 1):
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
            draw.text((x, yy), '机构：' + (r.get('institution_name') or '—'),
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
            # 作业区之后的讲义照片缩略图（缺失/损坏的已在算高时剔除）
            if prows:
                py = yy + 28 + 14
                for row, rh in zip(prows, prow_h):
                    for col, thumb in enumerate(row):
                        bx = x + col * (_PHOTO_THUMB_W + _PHOTO_GAP)
                        _paste_photo_thumb(img, draw, thumb, bx, py)
                    py += rh + _PHOTO_GAP
                if pover:
                    draw.text((x, py - _PHOTO_GAP + 2), '+%d 张' % pover,
                              font=f_footer, fill=(107, 114, 128))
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
LOW_REMAINING_THRESHOLD = 3
SELF_RECRUIT_SOURCES = ('转介绍', '小红书', '抖音', '公众号', '广告')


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


# ==================== 计费规则：三级命中（学生专属 > 年级 > 机构默认） ====================
FEE_SCOPES = ('institution', 'self_recruit', 'tuoke')
FEE_MODES = ('hourly', 'per_class', 'per_head')
_FEE_MODE_HINT = 'fee_mode 只能是 hourly/per_class/per_head'


def _fee_rule_payload(d, row=None):
    """解析费率规则字段；返回 (payload, error)。"""
    def pick(key, default=None):
        if key in d:
            return d[key]
        if row is not None:
            return row[key]
        return default

    scope = str(pick('scope', 'institution') or '').strip()
    if scope not in FEE_SCOPES:
        return None, 'scope 只能是 institution/self_recruit/tuoke'
    try:
        scope_id = int(pick('scope_id', 0) or 0)
    except (TypeError, ValueError):
        return None, 'scope_id 必须是整数'
    if scope_id < 0:
        return None, 'scope_id 不能为负'
    # 学生与年级至少留一个空即可（允许两者都空=机构默认档，但两者都填也合法：
    # 学生专属价优先，grade 仅作冗余说明，不参与命中）。
    raw_sid = pick('student_id')
    try:
        student_id = int(raw_sid) if raw_sid not in (None, '') else None
    except (TypeError, ValueError):
        return None, 'student_id 必须是整数'
    grade = str(pick('grade') or '').strip() or None
    fee_mode = str(pick('fee_mode', 'hourly') or '').strip()
    if fee_mode not in FEE_MODES:
        return None, _FEE_MODE_HINT

    fields = {}
    for key in ('hourly_rate', 'base_fee', 'per_head_fee', 'unit_fee'):
        raw = pick(key)
        if raw in (None, ''):
            fields[key] = None
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, key + ' 必须是数字'
        if v != v or v in (float('inf'), float('-inf')):
            return None, key + ' 必须是数字'
        if v < 0:
            return None, key + ' 不能为负'
        fields[key] = v

    return {'scope': scope, 'scope_id': scope_id, 'student_id': student_id,
            'grade': grade, 'fee_mode': fee_mode, **fields}, None


def _resolve_fee_rule(conn, scope, scope_id, student_id=None, grade=None,
                      exclude_modes=None):
    """三级命中费率规则：学生专属 > 年级 > 机构默认。

    返回 sqlite3.Row 或 None（未命中则返回 None，调用方自行兜底）。

    exclude_modes：命中的规则若 fee_mode 在此集合内则跳过继续找，用于班课
    （1v多）排除 hourly 档——hourly 是单人时薪，班课多人套它会静默少算钱。
    """
    exclude = tuple(exclude_modes or ())

    def _ok(row):
        return row is not None and (not exclude or row['fee_mode'] not in exclude)

    if student_id is not None:
        row = conn.execute(
            'SELECT * FROM fee_rules WHERE scope=? AND scope_id=? '
            'AND student_id=? ORDER BY id LIMIT 1',
            (scope, scope_id, student_id)).fetchone()
        if _ok(row):
            return row
    if grade:
        row = conn.execute(
            'SELECT * FROM fee_rules WHERE scope=? AND scope_id=? '
            'AND student_id IS NULL AND grade=? ORDER BY id LIMIT 1',
            (scope, scope_id, grade)).fetchone()
        if _ok(row):
            return row
    # 机构默认层：可能同时存在 hourly 默认档与 per_class/per_head 班课档，
    # 排除 exclude 后按 id 取第一条；若全部被排除则返回 None。
    if exclude:
        rows = conn.execute(
            'SELECT * FROM fee_rules WHERE scope=? AND scope_id=? '
            'AND student_id IS NULL AND grade IS NULL ORDER BY id',
            (scope, scope_id)).fetchall()
        for row in rows:
            if row['fee_mode'] not in exclude:
                return row
        return None
    row = conn.execute(
        'SELECT * FROM fee_rules WHERE scope=? AND scope_id=? '
        'AND student_id IS NULL AND grade IS NULL ORDER BY id LIMIT 1',
        (scope, scope_id)).fetchone()
    return row


def _calc_fee(rule, hours, head_count):
    """按费率规则算工资。返回 (金额, 公式说明) 或 (None, 原因)。

    rule 可为 None（未命中费率）；hours=课时；head_count=到场人数。
    """
    if rule is None:
        return None, '未配置费率'
    mode = rule['fee_mode']
    if mode == 'hourly':
        rate = rule['hourly_rate'] or 0
        return round(hours * rate, 2), '%.1f小时 × %.0f元/时' % (hours, rate)
    if mode == 'per_class':
        base = rule['base_fee'] or 0
        inc = rule['per_head_fee'] or 0
        n = max(int(head_count or 0), 1)
        return round(base + (n - 1) * inc, 2), '%.0f基础 + (%d-1)×%.0f' % (base, n, inc)
    if mode == 'per_head':
        unit = rule['unit_fee'] or 0
        n = max(int(head_count or 0), 0)
        return round(unit * n, 2), '%.0f × %d人' % (unit, n)
    return None, '未知费率模式'


def _self_recruit_rate(conn):
    row = conn.execute('SELECT value FROM config WHERE key=?',
                       (SELF_RECRUIT_RATE_KEY,)).fetchone()
    if row is None or row['value'] is None:
        return DEFAULT_SELF_RECRUIT_RATE
    try:
        return float(row['value'])
    except (TypeError, ValueError):
        return DEFAULT_SELF_RECRUIT_RATE


def _effective_self_recruit_rate(conn, student_rate):
    """学生级课时费优先；老数据没有学生级费率时回落到全局 config，不报错。"""
    if student_rate is not None and str(student_rate).strip() != '':
        try:
            rate = float(student_rate)
            if rate == rate and rate not in (float('inf'), float('-inf')) and rate >= 0:
                return rate
        except (TypeError, ValueError):
            pass
    return _self_recruit_rate(conn)


def _low_remaining_threshold(conn):
    """自招预警阈值从 config 表读取；无配置或配置非法时回落默认 3。

    不动用户已经存过的配置值：只有取不到（或非法）时才用默认值，
    避免把用户主动改过的阈值暴力覆盖掉。
    """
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


# 全局费率接口保留作「老数据兜底 / 工资统计」用，页面已不再把它当主入口；
# 新学生的课时费按学生级 self_recruit_rate 存储，每个学生可以不同。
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


def _self_recruit_overview(conn):
    """自招学生总览数据（路由与首页共用）：销课实时由 schedule 计算。

    待销课费按每个学生自己的课时费算；老数据无学生级费率时回落全局值。
    返回的 rate 仅作兜底费率展示，不再是每个学生共用的费率。
    """
    rate = _self_recruit_rate(conn)
    threshold = _low_remaining_threshold(conn)
    rows = conn.execute('''
        SELECT st.id, st.name, st.remark, st.self_recruit_rate,
               st.gender, st.school, st.enroll_year, st.grade,
               st.class_type, st.friend_status, st.source,
               st.last_contact_at, st.next_remind_at,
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
        stu_rate = _effective_self_recruit_rate(conn, r['self_recruit_rate'])
        fee = round(max(remaining, 0) * stu_rate, 2)
        level = ('danger' if remaining <= 0 else
                 'warn' if remaining <= threshold else 'ok')
        items.append({
            'id': r['id'], 'name': r['name'], 'remark': r['remark'] or '',
            'self_recruit_rate': stu_rate,
            'rate_from_student': r['self_recruit_rate'] is not None
                                 and str(r['self_recruit_rate']).strip() != '',
            'gender': r['gender'] or '', 'school': r['school'] or '',
            'enroll_year': r['enroll_year'] or '', 'grade': r['grade'] or '',
            'class_type': r['class_type'] or '', 'friend_status': r['friend_status'] or '',
            'source': r['source'] or '',
            # 续费跟进：只对自招学生存在（代课学生恒为 None，不返回给首页展示）。
            'last_contact_at': r['last_contact_at'],
            'next_remind_at': r['next_remind_at'],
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
    return {'rate': rate, 'warning_threshold': threshold,
            'totals': totals, 'items': items}


@app.route('/api/self-recruit/students')
@app.route('/api/self-recruit/summary')
def api_self_recruit_students():
    """自招学生总览：报课/完成/剩余/待销课费/预警，销课实时由 schedule 计算。"""
    conn = _conn()
    try:
        return jsonify(_self_recruit_overview(conn))
    finally:
        conn.close()


@app.route('/api/self-recruit/students', methods=['POST'])
def api_self_recruit_student_create():
    d = request.get_json(force=True) or {}
    name = str(d.get('name', '')).strip()
    if not name:
        return jsonify({'error': 'name 必填'}), 400
    # 表单里课时费与初始报课次数都是必填；接口对老调用方容错：
    # 课时费缺省时按全局兜底值落库，仍存成学生级字段；不传报课次数则不建初始报课记录。
    total = None
    if d.get('total_count') not in (None, ''):
        try:
            total = _req_int(d.get('total_count'), 'total_count')
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        if total <= 0:
            return jsonify({'error': 'total_count 必须大于 0'}), 400
    gender = str(d.get('gender') or '').strip()
    if gender and gender not in ('男', '女'):
        return jsonify({'error': 'gender 只能是男或女'}), 400
    source = str(d.get('source') or '').strip()
    if source and source not in SELF_RECRUIT_SOURCES:
        return jsonify({'error': 'source 不合法'}), 400
    # 新学生默认 3 天后做首次回访；调用方显式带合法日期则以请求为准。
    # 不回溯历史学生：老数据这两列保持原样（多为 NULL），改期仍走 PUT。
    remind_at = (date.today() + timedelta(days=FIRST_CONTACT_DAYS)).isoformat()
    if 'next_remind_at' in d:
        try:
            remind_at = _opt_contact_date(d.get('next_remind_at'), 'next_remind_at')
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
    conn = _conn()
    try:
        rate = _effective_self_recruit_rate(conn, d.get('self_recruit_rate'))
        homeroom = str(d.get('homeroom') or '').strip()
        cur = conn.execute(
            '''INSERT INTO students(name,type,institution_id,remark,gender,
               self_recruit_rate,school,enroll_year,grade,class_type,friend_status,source,
               homeroom,next_remind_at)
               VALUES(?,?,NULL,?,?,?,?,?,?,?,?,?,?,?)''',
            (name, SELF_RECRUIT_TYPE, str(d.get('remark') or ''), gender, rate,
             str(d.get('school') or '').strip(), str(d.get('enroll_year') or '').strip(),
             str(d.get('grade') or '').strip(), str(d.get('class_type') or '').strip(),
             str(d.get('friend_status') or '').strip(), source, homeroom, remind_at))
        sid = cur.lastrowid
        _add_homeroom_candidate(conn, homeroom)
        if total is not None:
            conn.execute(
                'INSERT INTO enrollments(student_id,total_count,enrolled_at) VALUES(?,?,?)',
                (sid, total, date.today().isoformat()))
        conn.commit()
        row = conn.execute('SELECT * FROM students WHERE id=?', (sid,)).fetchone()
        result = dict(row)
        result['total_count'] = total
        return jsonify(result), 201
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
        fields = {}
        if 'name' in d:
            name = str(d.get('name') or '').strip()
            if not name:
                return jsonify({'error': 'name 必填'}), 400
            fields['name'] = name
        if 'remark' in d:
            fields['remark'] = str(d.get('remark') or '')
        if 'gender' in d:
            gender = str(d.get('gender') or '').strip()
            if gender and gender not in ('男', '女'):
                return jsonify({'error': 'gender 只能是男或女'}), 400
            fields['gender'] = gender
        if 'source' in d:
            source = str(d.get('source') or '').strip()
            if source and source not in SELF_RECRUIT_SOURCES:
                return jsonify({'error': 'source 不合法'}), 400
            fields['source'] = source
        if 'self_recruit_rate' in d:
            try:
                fields['self_recruit_rate'] = _req_number(
                    d.get('self_recruit_rate'), 'self_recruit_rate', minimum=0)
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
        for key in ('school', 'enroll_year', 'grade', 'class_type', 'friend_status', 'homeroom'):
            if key in d:
                fields[key] = str(d.get(key) or '').strip()
        # 续费跟进日期：空值 = 清空，非空必须是真实 YYYY-MM-DD；复用 _req_date 校验。
        try:
            for key in ('last_contact_at', 'next_remind_at'):
                if key in d:
                    fields[key] = _opt_contact_date(d.get(key), key)
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        # 自招页卡片一键「联系了」：与首页同一约定，下次提醒顺延 14 天。
        if d.get('contact_today'):
            fields['last_contact_at'], fields['next_remind_at'] = _contact_today_values()
        if fields:
            # 键全部来自上面的固定白名单，不接收前端拼进来的列名
            sql = 'UPDATE students SET ' + ','.join(k + '=?' for k in fields) + ' WHERE id=?'
            conn.execute(sql, list(fields.values()) + [sid])
            if 'homeroom' in fields:
                _add_homeroom_candidate(conn, fields['homeroom'])
        conn.commit()
        updated = conn.execute('SELECT * FROM students WHERE id=?', (sid,)).fetchone()
        return jsonify(dict(updated))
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
        stu = conn.execute('SELECT id,self_recruit_rate FROM students WHERE id=? AND type=?',
                           (sid, SELF_RECRUIT_TYPE)).fetchone()
        if stu is None:
            return jsonify({'error': '自招学生不存在'}), 404
        cur = conn.execute(
            'INSERT INTO enrollments(student_id,total_count,enrolled_at) VALUES(?,?,?)',
            (sid, total, date.today().isoformat()))
        conn.commit()
        row = conn.execute('SELECT * FROM enrollments WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        result = dict(row)
        result['amount'] = round(
            total * _effective_self_recruit_rate(conn, stu['self_recruit_rate']), 2)
        return jsonify(result), 201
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


@app.route('/api/self-recruit/renewals')
def api_self_recruit_renewals():
    """续报汇总：按学生累加 enrollments 的报课次数与金额（金额=课次×该生课时费）。

    历史多次报课会累加课次与金额；老数据没有学生级课时费时按全局值兜底。
    追加报课仍复用 POST /api/self-recruit/enrollments，不另建写入接口。
    """
    conn = _conn()
    try:
        rows = conn.execute('''
            SELECT st.id, st.name, st.self_recruit_rate,
                   st.last_contact_at, st.next_remind_at,
                   COALESCE(SUM(e.total_count),0) AS total_count,
                   COUNT(e.id) AS enrollment_count
            FROM students st
            LEFT JOIN enrollments e ON e.student_id=st.id
            WHERE st.type=?
            GROUP BY st.id ORDER BY st.id''', (SELF_RECRUIT_TYPE,)).fetchall()
        details = conn.execute('''
            SELECT e.id, e.student_id, e.total_count, e.enrolled_at
            FROM enrollments e JOIN students st ON st.id=e.student_id
            WHERE st.type=? ORDER BY e.id''', (SELF_RECRUIT_TYPE,)).fetchall()
        items = []
        by_id = {}
        totals = {'students': 0, 'total_count': 0, 'total_amount': 0.0}
        for r in rows:
            rate = _effective_self_recruit_rate(conn, r['self_recruit_rate'])
            count = int(r['total_count'])
            item = {
                'id': r['id'], 'name': r['name'], 'self_recruit_rate': rate,
                'total_count': count,
                'total_amount': round(count * rate, 2),
                'enrollment_count': int(r['enrollment_count']),
                'last_contact_at': r['last_contact_at'],
                'next_remind_at': r['next_remind_at'],
                'enrollments': [],
            }
            items.append(item)
            by_id[r['id']] = item
            totals['students'] += 1
            totals['total_count'] += count
            totals['total_amount'] = round(totals['total_amount'] + item['total_amount'], 2)
        for r in details:
            item = by_id.get(r['student_id'])
            if item is None:
                continue
            item['enrollments'].append({
                'id': r['id'], 'total_count': r['total_count'],
                'enrolled_at': r['enrolled_at'],
                'amount': round(r['total_count'] * item['self_recruit_rate'], 2),
            })
        return jsonify({'items': items, 'totals': totals})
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
_BACKUP_FILE_RE = re.compile(r'^[^\\/:*?"<>|]+\.db$')   # 纯文件名，不含路径分隔符
_RESTORE_SNAPSHOT_KEEP = 5                              # 「恢复前快照」最多留几份


def _backup_kind(filename):
    """按文件名标注备份来源，前端列表里一眼能分清自动/手工/恢复前快照。"""
    if _AUTO_BACKUP_NAME.match(filename[:-3]):
        return '自动备份'
    if filename.startswith('pre-restore-'):
        return '恢复前快照'
    if filename.startswith('teaching_'):
        return '手动备份'
    return '手工快照'


def _backup_info(path):
    try:
        rows = sum(_table_counts(path).values())
        ok = True
    except sqlite3.Error:
        rows, ok = None, False
    return {'name': os.path.basename(path),
            'kind': _backup_kind(os.path.basename(path)),
            'size': os.path.getsize(path),
            'mtime': datetime.fromtimestamp(os.path.getmtime(path))
                              .strftime('%Y-%m-%d %H:%M:%S'),
            'rows': rows, 'ok': ok}


def _backup_entries():
    """列出 data/backups/ 下全部 .db 与 data/ 下的 teaching_*.db，按时间倒序。"""
    items = []
    auto_dir = os.path.join(DATA_DIR, 'backups')
    if os.path.isdir(auto_dir):
        for fn in os.listdir(auto_dir):
            path = os.path.join(auto_dir, fn)
            if fn.endswith('.db') and os.path.isfile(path):
                items.append(_backup_info(path))
    for fn in os.listdir(DATA_DIR):
        path = os.path.join(DATA_DIR, fn)
        if fn.startswith('teaching_') and fn.endswith('.db') and os.path.isfile(path):
            items.append(_backup_info(path))
    items.sort(key=lambda x: x['mtime'], reverse=True)
    return items


def _prune_restore_snapshots(keep=_RESTORE_SNAPSHOT_KEEP):
    """只保留最近 N 份「恢复前快照」，其余删除；不影响其它备份。"""
    folder = os.path.join(DATA_DIR, 'backups')
    if not os.path.isdir(folder):
        return
    names = sorted((fn for fn in os.listdir(folder)
                    if fn.startswith('pre-restore-') and fn.endswith('.db')),
                   reverse=True)
    for fn in names[keep:]:
        try:
            os.remove(os.path.join(folder, fn))
        except OSError:
            pass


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


@app.route('/api/backups')
def api_backups_list():
    """备份列表：能看见、才能选着恢复；每项带核心表行数，空库一眼认出来。"""
    return jsonify({'backups': _backup_entries(),
                    'dir': os.path.join(DATA_DIR, 'backups'),
                    'retention_days': 14})


@app.route('/api/backups/<name>/restore', methods=['POST'])
def api_backup_restore(name):
    """用某份备份覆盖当前库。

    两道保险：恢复前先把当前库另存为 pre-restore-<时间>.db；覆盖走
    「先写 .tmp 再 os.replace」的原子替换，替换失败时原库保持完好。
    备份本身先试读一次核心表，读不出来（损坏/不是 sqlite）直接拒绝。
    """
    if not _BACKUP_FILE_RE.match(name) or '..' in name:
        return jsonify({'error': '备份文件名不合法'}), 400
    target = None
    for folder in (os.path.join(DATA_DIR, 'backups'), DATA_DIR):
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            target = candidate
            break
    if target is None:
        return jsonify({'error': '备份不存在：' + name}), 404
    try:
        rows = sum(_table_counts(target).values())
    except sqlite3.Error as e:
        return jsonify({'error': '备份文件无法读取，已拒绝恢复：%s' % e}), 400

    stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    safety = os.path.join(DATA_DIR, 'backups', 'pre-restore-%s.db' % stamp)
    tmp = DB_PATH + '.restore.tmp'
    try:
        if os.path.isfile(DB_PATH):
            shutil.copy2(DB_PATH, safety)
        shutil.copy2(target, tmp)
        os.replace(tmp, DB_PATH)
    except OSError as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return jsonify({'error': '恢复失败（原库未改动）：%s' % e}), 500
    _prune_restore_snapshots()
    return jsonify({'restored': name, 'rows': rows,
                    'safety_copy': os.path.basename(safety) if os.path.isfile(safety) else None})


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


_CSV_INJECTION_PREFIXES = ('=', '+', '-', '@', '\t', '\r')


def _csv_safe(value):
    """CSV 公式注入防护：Excel 会把 = + - @ 开头的单元格当公式执行。

    课程名/作业内容都是自由文本，录入 ``=HYPERLINK("http://x")`` 后导出的 CSV
    用 Excel 打开就会执行。前置一个单引号即可让 Excel 当纯文本，Readme 里
    不需要额外说明。数字与空值原样输出。
    """
    if value is None:
        return ''
    text = str(value)
    if text.startswith(_CSV_INJECTION_PREFIXES):
        return "'" + text
    return text


@app.route('/api/study-records/export.csv')
def api_study_export_csv():
    start, end = _week_range(request.args.get('start'), request.args.get('end'))
    rows = _study_rows_for_range(start, end, request.args.get('student_id'))
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(['id', 'date', 'student', 'institution', 'course_name', 'content',
                     'homework', 'homework_status', 'schedule_id'])
    for r in rows:
        writer.writerow([r.get('id'), r.get('date'), _csv_safe(r.get('student_name')),
                         _csv_safe(r.get('institution_name')),
                         _csv_safe(r.get('course_name')), _csv_safe(r.get('content')),
                         _csv_safe(r.get('homework')), _csv_safe(r.get('homework_status')),
                         r.get('schedule_id') if r.get('schedule_id') is not None else ''])
    data = ('\ufeff' + buf.getvalue()).encode('utf-8')
    return send_file(BytesIO(data), mimetype='text/csv; charset=utf-8', as_attachment=True,
                     download_name='学习记录_%s_%s.csv' % (start, end))


# ---------- 周报 HTML：写给家长看的独立文件，中文 utf-8 不依赖任何外部资源 ----------
_WEEK_HTML_CSS = """
:root { --bg:#f5f7fb; --ink:#1f2937; --muted:#6b7280; --line:#e5e7eb; --accent:#2563eb; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,
  "Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; font-size:14px; line-height:1.6; }
header { background:linear-gradient(100deg,#ffffff,#eef3ff); border-bottom:1px solid var(--line);
  padding:26px 28px 20px; }
header h1 { margin:0 0 8px; font-size:24px; }
header .range { margin:2px 0; color:var(--muted); font-size:14px; }
main { max-width:860px; margin:0 auto; padding:22px 18px 40px; }
.card { background:#fff; border:1px solid var(--line); border-radius:14px;
  box-shadow:0 6px 18px rgba(31,41,55,.08); padding:18px 20px; margin-bottom:14px; }
.card .head { display:flex; flex-wrap:wrap; align-items:center; gap:10px; }
.card .seq { color:var(--muted); font-size:13px; font-weight:600; }
.card h3 { margin:0; font-size:17px; flex:1 1 auto; }
.card .meta { margin:6px 0 14px; color:var(--muted); font-size:13px; }
.badge { font-size:12px; padding:3px 10px; border-radius:999px; font-weight:600; white-space:nowrap; }
.done { background:#dcfce7; color:#166534; }
.partial { background:#fef3c7; color:#92400e; }
.none { background:#fee2e2; color:#b91c1c; }
.today { background:#dbeafe; color:#1e40af; }
.block { margin-top:12px; }
.block .label { display:block; color:var(--accent); font-weight:600; font-size:13px; margin-bottom:4px; }
.block .text { white-space:normal; word-break:break-word; }
.empty { color:var(--muted); text-align:center; padding:40px 0; }
footer { text-align:center; color:var(--muted); font-size:12px; padding:0 18px 30px; }
"""


def _render_week_html(start, end, student_name, rows):
    e = html_lib.escape
    cards = []
    for idx, r in enumerate(rows, 1):
        status = r.get('homework_status') or ''
        cls = {'全部完成': 'done', '部分完成': 'partial',
               '没有写': 'none', '今日布置': 'today'}.get(status, 'none')
        content = e(r.get('content') or '（无）').replace('\n', '<br>')
        homework = e(r.get('homework') or '（无）').replace('\n', '<br>')
        cards.append(
            '<article class="card"><div class="head">'
            '<span class="seq">%02d</span><h3>%s</h3>'
            '<span class="badge %s">%s</span></div>'
            '<p class="meta">%s · 学生：%s</p>'
            '<div class="block"><span class="label">课程内容</span>'
            '<div class="text">%s</div></div>'
            '<div class="block"><span class="label">作业内容</span>'
            '<div class="text">%s</div></div></article>'
            % (idx, e(r.get('course_name') or '（未命名课程）'), cls, e(status),
               e(r.get('date') or ''), e(r.get('student_name') or '—'),
               content, homework))
    body = ''.join(cards) or '<div class="empty">本周暂无学习记录。</div>'
    return ('<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<title>学习记录 ' + e(start) + ' ~ ' + e(end) + '</title>\n'
            '<style>' + _WEEK_HTML_CSS + '</style>\n</head>\n<body>\n'
            '<header><h1>学习记录周报</h1>'
            '<p class="range">日期范围：' + e(start) + ' ~ ' + e(end) + '</p>'
            '<p class="range">学生：' + e(student_name) + '</p></header>\n'
            '<main>' + body + '</main>\n'
            '<footer>教学管理工作台 · 生成于 '
            + datetime.now().strftime('%Y-%m-%d %H:%M') + '</footer>\n'
            '</body>\n</html>\n')


@app.route('/api/study-records/export.html')
def api_study_export_html():
    start, end = _week_range(request.args.get('start'), request.args.get('end'))
    rows = _study_rows_for_range(start, end, request.args.get('student_id'))
    student_name = ''
    if request.args.get('student_id'):
        try:
            c2 = _conn()
            try:
                r = c2.execute('SELECT name FROM students WHERE id=?',
                               (int(request.args['student_id']),)).fetchone()
                if r:
                    student_name = r['name']
            finally:
                c2.close()
        except (TypeError, ValueError):
            pass
    if not student_name:
        names = []
        for r in rows:
            n = r.get('student_name') or ''
            if n and n not in names:
                names.append(n)
        student_name = '、'.join(names) if names else '全部学生'

    suffix = ''
    if student_name and student_name != '全部学生':
        suffix = '_' + re.sub(r'[\\/:*?"<>|\s]+', '_', student_name)[:40]
    fname = '学习记录_%s_%s%s.html' % (start, end, suffix)
    os.makedirs(EXPORT_DIR, exist_ok=True)
    with open(os.path.join(EXPORT_DIR, fname), 'w', encoding='utf-8',
              newline='\n') as f:
        f.write(_render_week_html(start, end, student_name, rows))
    return jsonify({'ok': True, 'filename': fname, 'count': len(rows),
                    'start': start, 'end': end,
                    'url': '/exports/' + urllib.parse.quote(fname)})


@app.route('/exports/<filename>')
def exported_html(filename):
    return send_from_directory(EXPORT_DIR, filename)


# ==================== 学生拓科排课与利润（独立体系） ====================
# 三张新表：sub_teachers / tuoke_enrollments / tuoke_schedule。
# 学生一律复用整库共享的 students 表，画像字段全部联表读，拓科表不重复存一份。
# 利润 = 学生课时费 − 代课时费，由两列现算、不落冗余列；只有 status='完成' 的课次计入。
# 拓科排课完全独立：不写 schedule 表，不进 /api/salary/summary，不占机构课时。

TUOKE_STATUSES = ('完成', '请假', '取消')
_TUOKE_STATUS_HINT = 'status 只能是 完成/请假/取消'

_TUOKE_TEACHER_SELECT = (
    'SELECT id,subject,name,education,age,phone,wechat,intro,created_at FROM sub_teachers')

_TUOKE_ENROLLMENT_SELECT = '''
    SELECT e.id, e.student_id, e.subject, e.teacher_id,
           e.student_rate, e.teacher_rate, e.total_count, e.created_at,
           COALESCE(st.name,'') AS student_name,
           COALESCE(NULLIF(st.gender,''),'未填写') AS gender,
           COALESCE(st.school,'') AS school,
           COALESCE(st.enroll_year,'') AS enroll_year,
           COALESCE(st.grade,'') AS grade,
           COALESCE(st.class_type,'') AS class_type,
           COALESCE(st.friend_status,'') AS friend_status,
           COALESCE(NULLIF(st.source,''),'未填写') AS source,
           COALESCE(t.name,'') AS teacher_name,
           (COALESCE(e.student_rate,0) - COALESCE(e.teacher_rate,0)) AS profit_per_lesson,
           (SELECT COUNT(*) FROM tuoke_schedule sc
             WHERE sc.enrollment_id=e.id AND sc.status='完成') AS completed_count
    FROM tuoke_enrollments e
    LEFT JOIN students st ON st.id=e.student_id
    LEFT JOIN sub_teachers t ON t.id=e.teacher_id
'''

_TUOKE_SCHEDULE_SELECT = '''
    SELECT sc.id, sc.enrollment_id, sc.date, sc.start_time, sc.end_time, sc.hours,
           sc.status, sc.note, sc.created_at,
           e.student_id, e.subject, e.student_rate, e.teacher_rate, e.teacher_id,
           e.total_count, COALESCE(st.name,'') AS student_name,
           COALESCE(t.name,'') AS teacher_name,
           (COALESCE(e.student_rate,0) - COALESCE(e.teacher_rate,0)) AS profit_per_lesson
    FROM tuoke_schedule sc
    JOIN tuoke_enrollments e ON e.id=sc.enrollment_id
    LEFT JOIN students st ON st.id=e.student_id
    LEFT JOIN sub_teachers t ON t.id=e.teacher_id
'''


def _tuoke_now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


@app.route('/tuoke')
@app.route('/tuoke.html')
def tuoke_page():
    return send_from_directory(app.root_path, 'tuoke.html')


@app.route('/tuoke.js')
def tuoke_script():
    return send_from_directory(app.root_path, 'tuoke.js')


# ---------- 代课老师 ----------
def _tuoke_teacher_payload(d, base=None):
    """解析代课老师字段；年龄/微信可空，学科与名字必填。返回 (payload, error)。"""
    def pick(k, default=''):
        if k in d:
            return d[k]
        return base[k] if base is not None else default

    subject = str(pick('subject') or '').strip()
    name = str(pick('name') or '').strip()
    if not subject or not name:
        return None, '学科与名字必填'
    age_raw = pick('age')
    if age_raw is None or str(age_raw).strip() == '':
        age = None
    else:
        try:
            age = int(age_raw)
        except (TypeError, ValueError):
            return None, 'age 必须是整数'
        if age < 0 or age > 120:
            return None, 'age 需在 0-120 之间'
    wechat = str(pick('wechat', '无') or '').strip() or '无'
    if wechat not in ('有', '无'):
        return None, 'wechat 只能是 有/无'
    return {
        'subject': subject, 'name': name, 'age': age, 'wechat': wechat,
        'education': str(pick('education') or '').strip(),
        'phone': str(pick('phone') or '').strip(),
        'intro': str(pick('intro') or '').strip(),
    }, None


@app.route('/api/tuoke/sub-teachers')
def api_tuoke_sub_teachers():
    subject = request.args.get('subject', '').strip()
    sql, params = _TUOKE_TEACHER_SELECT, []
    if subject:
        sql += ' WHERE subject=?'
        params.append(subject)
    sql += ' ORDER BY subject, id'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/tuoke/sub-teachers', methods=['POST'])
def api_tuoke_sub_teacher_create():
    payload, err = _tuoke_teacher_payload(request.get_json(force=True) or {})
    if err:
        return jsonify({'error': err}), 400
    conn = _conn()
    try:
        cur = conn.execute(
            '''INSERT INTO sub_teachers(subject,name,education,age,phone,wechat,intro,created_at)
               VALUES(?,?,?,?,?,?,?,?)''',
            (payload['subject'], payload['name'], payload['education'], payload['age'],
             payload['phone'], payload['wechat'], payload['intro'], _tuoke_now()))
        conn.commit()
        row = conn.execute(_TUOKE_TEACHER_SELECT + ' WHERE id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/tuoke/sub-teachers/<int:tid>', methods=['PUT'])
def api_tuoke_sub_teacher_update(tid):
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM sub_teachers WHERE id=?', (tid,)).fetchone()
        if row is None:
            return jsonify({'error': '代课老师不存在'}), 404
        payload, err = _tuoke_teacher_payload(request.get_json(force=True) or {}, row)
        if err:
            return jsonify({'error': err}), 400
        conn.execute('''UPDATE sub_teachers SET subject=?,name=?,education=?,age=?,
                        phone=?,wechat=?,intro=? WHERE id=?''',
                     (payload['subject'], payload['name'], payload['education'],
                      payload['age'], payload['phone'], payload['wechat'],
                      payload['intro'], tid))
        conn.commit()
        out = conn.execute(_TUOKE_TEACHER_SELECT + ' WHERE id=?', (tid,)).fetchone()
        return jsonify(dict(out))
    finally:
        conn.close()


@app.route('/api/tuoke/sub-teachers/<int:tid>', methods=['DELETE'])
def api_tuoke_sub_teacher_delete(tid):
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM sub_teachers WHERE id=?', (tid,)).fetchone() is None:
            return jsonify({'error': '代课老师不存在'}), 404
        used = conn.execute('SELECT COUNT(*) FROM tuoke_enrollments WHERE teacher_id=?',
                            (tid,)).fetchone()[0]
        if used:
            return jsonify({'error': '该代课老师已被 %d 条拓科报课绑定，请先改挂或删除这些记录' % used,
                            'references': used}), 409
        conn.execute('DELETE FROM sub_teachers WHERE id=?', (tid,))
        conn.commit()
        return jsonify({'deleted': tid})
    finally:
        conn.close()


# ---------- 学生拓科报课 ----------
def _tuoke_enrollment_payload(conn, d, base=None):
    """解析拓科报课字段；学生/学科必填，费率非负，课次为正整数。返回 (payload, error)。"""
    def pick(k):
        if k in d:
            return d[k]
        return base[k] if base is not None else None

    try:
        sid = _req_int(pick('student_id'), 'student_id')
    except _BadInput as e:
        return None, str(e)
    if conn.execute('SELECT 1 FROM students WHERE id=?', (sid,)).fetchone() is None:
        return None, '学生不存在'
    subject = str(pick('subject') or '').strip()
    if not subject:
        return None, 'subject 必填'

    tid_raw = pick('teacher_id')
    if tid_raw in (None, ''):
        tid = None
    else:
        try:
            tid = _req_int(tid_raw, 'teacher_id')
        except _BadInput as e:
            return None, str(e)
        if conn.execute('SELECT 1 FROM sub_teachers WHERE id=?', (tid,)).fetchone() is None:
            return None, '代课老师不存在'

    rates = {}
    for key in ('student_rate', 'teacher_rate'):
        raw = pick(key)
        if raw is None or str(raw).strip() == '':
            rates[key] = 0.0
        else:
            try:
                rates[key] = _req_number(raw, key, minimum=0)
            except _BadInput as e:
                return None, str(e)

    tc_raw = pick('total_count')
    if tc_raw is None or str(tc_raw).strip() == '':
        total = 0
    else:
        try:
            total = _req_int(tc_raw, 'total_count')
        except _BadInput as e:
            return None, str(e)
    if total < 0:
        return None, 'total_count 不能为负数'
    if base is None and total <= 0:
        return None, 'total_count 必须大于 0'

    return {'student_id': sid, 'subject': subject, 'teacher_id': tid,
            'student_rate': rates['student_rate'], 'teacher_rate': rates['teacher_rate'],
            'total_count': total}, None


def _tuoke_duplicate_enrollment(conn, sid, subject, exclude_id=None):
    """一个学生一个学科只保留一条拓科记录。"""
    sql = 'SELECT id FROM tuoke_enrollments WHERE student_id=? AND subject=?'
    params = [sid, subject]
    if exclude_id is not None:
        sql += ' AND id<>?'
        params.append(exclude_id)
    return conn.execute(sql, params).fetchone() is not None


@app.route('/api/tuoke/students/search')
def api_tuoke_students_search():
    """学生候选搜索：从整库 students 表按姓名关键字即时过滤，不新建学生表。"""
    q = request.args.get('q', '').strip()
    sql = ('SELECT id,name,gender,school,enroll_year,grade,class_type,friend_status,'
           'COALESCE(NULLIF(source,\'\'),\'未填写\') AS source FROM students ')
    params = []
    if q:
        sql += "WHERE name LIKE ? ESCAPE '\\' "
        params.append(_like_pattern(q))
    sql += 'ORDER BY id LIMIT 20'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/tuoke/enrollments')
def api_tuoke_enrollments():
    q = request.args.get('q', '').strip()
    sql, params = _TUOKE_ENROLLMENT_SELECT, []
    if q:
        sql += "WHERE st.name LIKE ? ESCAPE '\\' "
        params.append(_like_pattern(q))
    sql += ' ORDER BY e.id'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/tuoke/enrollments', methods=['POST'])
def api_tuoke_enrollment_create():
    conn = _conn()
    try:
        payload, err = _tuoke_enrollment_payload(conn, request.get_json(force=True) or {})
        if err:
            return jsonify({'error': err}), 400
        if _tuoke_duplicate_enrollment(conn, payload['student_id'], payload['subject']):
            return jsonify({'error': '该学生已有此学科的拓科记录，请直接编辑原记录（一个学科一条）'}), 409
        cur = conn.execute(
            '''INSERT INTO tuoke_enrollments(student_id,subject,teacher_id,student_rate,
               teacher_rate,total_count,created_at) VALUES(?,?,?,?,?,?,?)''',
            (payload['student_id'], payload['subject'], payload['teacher_id'],
             payload['student_rate'], payload['teacher_rate'], payload['total_count'],
             _tuoke_now()))
        conn.commit()
        row = conn.execute(_TUOKE_ENROLLMENT_SELECT + ' WHERE e.id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/tuoke/enrollments/<int:eid>', methods=['PUT'])
def api_tuoke_enrollment_update(eid):
    conn = _conn()
    try:
        row = conn.execute('SELECT * FROM tuoke_enrollments WHERE id=?', (eid,)).fetchone()
        if row is None:
            return jsonify({'error': '拓科报课记录不存在'}), 404
        payload, err = _tuoke_enrollment_payload(
            conn, request.get_json(force=True) or {}, row)
        if err:
            return jsonify({'error': err}), 400
        if _tuoke_duplicate_enrollment(conn, payload['student_id'], payload['subject'], eid):
            return jsonify({'error': '该学生已有此学科的拓科记录（一个学科一条）'}), 409
        conn.execute('''UPDATE tuoke_enrollments SET student_id=?,subject=?,teacher_id=?,
                        student_rate=?,teacher_rate=?,total_count=? WHERE id=?''',
                     (payload['student_id'], payload['subject'], payload['teacher_id'],
                      payload['student_rate'], payload['teacher_rate'],
                      payload['total_count'], eid))
        conn.commit()
        out = conn.execute(_TUOKE_ENROLLMENT_SELECT + ' WHERE e.id=?', (eid,)).fetchone()
        return jsonify(dict(out))
    finally:
        conn.close()


@app.route('/api/tuoke/enrollments/<int:eid>', methods=['DELETE'])
def api_tuoke_enrollment_delete(eid):
    conn = _conn()
    try:
        if conn.execute('SELECT 1 FROM tuoke_enrollments WHERE id=?', (eid,)).fetchone() is None:
            return jsonify({'error': '拓科报课记录不存在'}), 404
        # 只清理本体系的排课，绝不碰 schedule 表
        conn.execute('DELETE FROM tuoke_schedule WHERE enrollment_id=?', (eid,))
        conn.execute('DELETE FROM tuoke_enrollments WHERE id=?', (eid,))
        conn.commit()
        return jsonify({'deleted': eid})
    finally:
        conn.close()


# ---------- 拓科排课 ----------
def _tuoke_schedule_payload(d, base=None):
    """解析拓科排课字段；起止时段齐全时课时以时段为准。返回 (payload, error)。"""
    def raw(k):
        if k in d:
            return d[k]
        return base[k] if base is not None else None

    try:
        lesson_date = _req_date(raw('date'))
    except _BadInput as e:
        return None, str(e)
    try:
        start_time, end_time = _req_time_range(
            {'start_time': raw('start_time'), 'end_time': raw('end_time')})
    except _BadInput as e:
        return None, str(e)
    hours_raw = raw('hours')
    if hours_raw is None or str(hours_raw).strip() == '':
        hours = 0.0
    else:
        try:
            hours = _req_number(hours_raw, 'hours', minimum=0)
        except _BadInput as e:
            return None, str(e)
    status = str(raw('status') or ('完成' if base is None else base['status']))
    if status not in TUOKE_STATUSES:
        return None, _TUOKE_STATUS_HINT
    return {
        'date': lesson_date, 'start_time': start_time, 'end_time': end_time,
        'hours': _hours_from_range(start_time, end_time, hours),
        'status': status, 'note': str(raw('note') or ''),
    }, None


def _tuoke_validate_teacher(conn, tid_raw):
    if tid_raw in (None, ''):
        return None, None
    try:
        tid = _req_int(tid_raw, 'teacher_id')
    except _BadInput as e:
        return None, str(e)
    if conn.execute('SELECT 1 FROM sub_teachers WHERE id=?', (tid,)).fetchone() is None:
        return None, '代课老师不存在'
    return tid, None


@app.route('/api/tuoke/schedule')
def api_tuoke_schedule_list():
    sql, params = _TUOKE_SCHEDULE_SELECT, []
    eid = request.args.get('enrollment_id', '').strip()
    if eid:
        try:
            params.append(int(eid))
            sql += ' WHERE sc.enrollment_id=?'
        except (TypeError, ValueError):
            pass
    sql += ' ORDER BY sc.date, sc.id'
    conn = _conn()
    try:
        return jsonify(_list(conn.execute(sql, params).fetchall()))
    finally:
        conn.close()


@app.route('/api/tuoke/schedule', methods=['POST'])
def api_tuoke_schedule_create():
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        try:
            eid = _req_int(d.get('enrollment_id'), 'enrollment_id')
        except _BadInput as e:
            return jsonify({'error': str(e)}), 400
        enr = conn.execute('SELECT teacher_id FROM tuoke_enrollments WHERE id=?',
                           (eid,)).fetchone()
        if enr is None:
            return jsonify({'error': '拓科报课记录不存在'}), 404
        payload, err = _tuoke_schedule_payload(d)
        if err:
            return jsonify({'error': err}), 400
        tid_raw = d.get('teacher_id') if 'teacher_id' in d else enr['teacher_id']
        tid, err = _tuoke_validate_teacher(conn, tid_raw)
        if err:
            return jsonify({'error': err}), 400
        if tid is None:
            return jsonify({'error': 'teacher_id 必填（可先给该拓科记录绑定代课老师）'}), 400
        cur = conn.execute(
            '''INSERT INTO tuoke_schedule(enrollment_id,date,start_time,end_time,
               hours,status,note,created_at) VALUES(?,?,?,?,?,?,?,?)''',
            (eid, payload['date'], payload['start_time'], payload['end_time'],
             payload['hours'], payload['status'], payload['note'], _tuoke_now()))
        # 排课时选的老师回写为这条拓科记录的默认老师，下次排课自动带出
        conn.execute('UPDATE tuoke_enrollments SET teacher_id=? WHERE id=?', (tid, eid))
        conn.commit()
        row = conn.execute(_TUOKE_SCHEDULE_SELECT + ' WHERE sc.id=?',
                           (cur.lastrowid,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()


@app.route('/api/tuoke/schedule/<int:sid>', methods=['PUT'])
def api_tuoke_schedule_update(sid):
    d = request.get_json(force=True) or {}
    conn = _conn()
    try:
        old = conn.execute('SELECT * FROM tuoke_schedule WHERE id=?', (sid,)).fetchone()
        if old is None:
            return jsonify({'error': '拓科排课不存在'}), 404
        payload, err = _tuoke_schedule_payload(d, old)
        if err:
            return jsonify({'error': err}), 400
        eid = old['enrollment_id']
        if 'enrollment_id' in d:
            try:
                eid = _req_int(d.get('enrollment_id'), 'enrollment_id')
            except _BadInput as e:
                return jsonify({'error': str(e)}), 400
            if conn.execute('SELECT 1 FROM tuoke_enrollments WHERE id=?',
                            (eid,)).fetchone() is None:
                return jsonify({'error': '拓科报课记录不存在'}), 400
        if 'teacher_id' in d:
            tid, err = _tuoke_validate_teacher(conn, d.get('teacher_id'))
            if err:
                return jsonify({'error': err}), 400
            if tid is None:
                return jsonify({'error': 'teacher_id 不能为空'}), 400
            conn.execute('UPDATE tuoke_enrollments SET teacher_id=? WHERE id=?', (tid, eid))
        conn.execute('''UPDATE tuoke_schedule SET enrollment_id=?,date=?,start_time=?,
                        end_time=?,hours=?,status=?,note=? WHERE id=?''',
                     (eid, payload['date'], payload['start_time'], payload['end_time'],
                      payload['hours'], payload['status'], payload['note'], sid))
        conn.commit()
        out = conn.execute(_TUOKE_SCHEDULE_SELECT + ' WHERE sc.id=?', (sid,)).fetchone()
        return jsonify(dict(out))
    finally:
        conn.close()


@app.route('/api/tuoke/schedule/<int:sid>/status', methods=['PATCH'])
def api_tuoke_schedule_status(sid):
    status = str((request.get_json(force=True) or {}).get('status') or '')
    if status not in TUOKE_STATUSES:
        return jsonify({'error': _TUOKE_STATUS_HINT}), 400
    conn = _conn()
    try:
        cur = conn.execute('UPDATE tuoke_schedule SET status=? WHERE id=?', (status, sid))
        if cur.rowcount == 0:
            return jsonify({'error': '拓科排课不存在'}), 404
        conn.commit()
        return jsonify({'id': sid, 'status': status})
    finally:
        conn.close()


@app.route('/api/tuoke/schedule/<int:sid>', methods=['DELETE'])
def api_tuoke_schedule_delete(sid):
    conn = _conn()
    try:
        cur = conn.execute('DELETE FROM tuoke_schedule WHERE id=?', (sid,))
        if cur.rowcount == 0:
            return jsonify({'error': '拓科排课不存在'}), 404
        conn.commit()
        return jsonify({'deleted': sid})
    finally:
        conn.close()


# ---------- 统计：只有 status='完成' 的课次计入利润 ----------
@app.route('/api/tuoke/summary')
def api_tuoke_summary():
    conn = _conn()
    try:
        rows = conn.execute('''
            SELECT e.id, e.student_id, COALESCE(st.name,'') AS student_name, e.subject,
                   e.total_count, e.student_rate, e.teacher_rate,
                   COALESCE(SUM(CASE WHEN sc.status='完成' THEN 1 ELSE 0 END),0) AS completed_count,
                   COUNT(sc.id) AS scheduled_count
            FROM tuoke_enrollments e
            LEFT JOIN students st ON st.id=e.student_id
            LEFT JOIN tuoke_schedule sc ON sc.enrollment_id=e.id
            GROUP BY e.id ORDER BY e.id''').fetchall()
        by_student, by_subject = {}, {}
        items = []
        totals = {'enrollments': 0, 'total_count': 0, 'scheduled_count': 0,
                  'completed_count': 0, 'profit': 0.0}
        for r in rows:
            per = round(float(r['student_rate'] or 0) - float(r['teacher_rate'] or 0), 2)
            completed = int(r['completed_count'])
            profit = round(per * completed, 2)
            item = {
                'id': r['id'], 'student_id': r['student_id'],
                'student_name': r['student_name'], 'subject': r['subject'],
                'total_count': int(r['total_count']),
                'scheduled_count': int(r['scheduled_count']),
                'completed_count': completed,
                'student_rate': round(float(r['student_rate'] or 0), 2),
                'teacher_rate': round(float(r['teacher_rate'] or 0), 2),
                'profit_per_lesson': per, 'profit': profit,
            }
            items.append(item)

            s = by_student.setdefault(r['student_id'], {
                'student_id': r['student_id'], 'student_name': r['student_name'],
                'total_count': 0, 'scheduled_count': 0, 'completed_count': 0,
                'profit': 0.0})
            s['total_count'] += item['total_count']
            s['scheduled_count'] += item['scheduled_count']
            s['completed_count'] += completed
            s['profit'] = round(s['profit'] + profit, 2)

            sub = by_subject.setdefault(r['subject'], {
                'subject': r['subject'], 'total_count': 0, 'scheduled_count': 0,
                'completed_count': 0, 'profit': 0.0})
            sub['total_count'] += item['total_count']
            sub['scheduled_count'] += item['scheduled_count']
            sub['completed_count'] += completed
            sub['profit'] = round(sub['profit'] + profit, 2)

            totals['enrollments'] += 1
            totals['total_count'] += item['total_count']
            totals['scheduled_count'] += item['scheduled_count']
            totals['completed_count'] += completed
            totals['profit'] = round(totals['profit'] + profit, 2)

        return jsonify({
            'by_student': [by_student[k] for k in sorted(by_student)],
            'by_subject': [by_subject[k] for k in sorted(by_subject)],
            'items': items, 'totals': totals,
            'rule': "利润 = 已完成课次 × (学生课时费 − 代课时费)；请假/取消不计",
        })
    finally:
        conn.close()


# ==================== 数据看板：只读聚合统计 ====================
# 与工作台首页 /api/dashboard 完全独立。口径固定：
#   收入 = 机构代课工资 + 自招课费（拓科利润单列，绝不并入）；
#   课时 = 机构完成课时 + 自招完成课时（不含拓科）；
#   综合平均时薪 = 收入 ÷ 课时；同比 = 去年同期 / 去年，环比 = 上期。
def _analytics_bounds(window, year, month):
    """统计区间左闭右开，与工资统计的月份切分一致。"""
    if window == 'month':
        start = '%04d-%02d-01' % (year, month)
        ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
        end = '%04d-%02d-01' % (ny, nm)
        label = '%04d-%02d' % (year, month)
    else:
        start = '%04d-01-01' % year
        end = '%04d-01-01' % (year + 1)
        label = '%04d' % year
    return start, end, label


def _previous_month(year, month):
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _analytics_metric(current, compare):
    """比较值为 0 时不做除法；两边都是 0 视为持平，None 表示「上期为 0」。"""
    if compare:
        rate = round((current - compare) * 100.0 / compare, 2)
    elif current == 0:
        rate = 0.0
    else:
        rate = None
    return {'current': current, 'compare': compare, 'change_rate': rate}


def _analytics_totals(conn, start, end):
    """机构 + 自招的完成课聚合；拓科表完全不参与。

    机构工资按 fee_rules 三级命中定价（1v1 按 hourly，班课按到场人数），
    不再硬读 institutions.hourly_rate。
    """
    inst_rows = conn.execute(
        'SELECT id, name FROM institutions ORDER BY id').fetchall()
    institutions = []
    inst_hours, inst_salary, inst_count = 0.0, 0.0, 0
    for i in inst_rows:
        iid = i['id']
        # 1v1（schedule 表）
        sched = conn.execute('''
            SELECT student_id, hours, status FROM schedule
            WHERE institution_id=? AND status='完成' AND date>=? AND date<?''',
            (iid, start, end)).fetchall()
        hours = 0.0
        salary = 0.0
        count = 0
        for s in sched:
            rule = _resolve_fee_rule(conn, 'institution', iid,
                                     student_id=s['student_id'])
            amount, _ = _calc_fee(rule, s['hours'] or 0, 1)
            hours = round(hours + (s['hours'] or 0), 2)
            salary = round(salary + (amount or 0.0), 2)
            count += 1
        # 班课（class_sessions 表）
        csess = conn.execute('''
            SELECT id, hours, fee_rule_id, fee_amount FROM class_sessions
            WHERE institution_id=? AND status='完成' AND date>=? AND date<?''',
            (iid, start, end)).fetchall()
        for c in csess:
            head_count = conn.execute(
                "SELECT COUNT(*) FROM session_students WHERE session_id=? "
                "AND status NOT IN ('请假','取消')", (c['id'],)).fetchone()[0]
            amount = c['fee_amount']
            if amount is None:
                rule = None
                if c['fee_rule_id'] is not None:
                    rule = conn.execute('SELECT * FROM fee_rules WHERE id=?',
                                        (c['fee_rule_id'],)).fetchone()
                if rule is None:
                    rule = _resolve_fee_rule(conn, 'institution', iid)
                amount, _ = _calc_fee(rule, c['hours'] or 0, head_count)
            hours = round(hours + (c['hours'] or 0), 2)
            salary = round(salary + (amount or 0.0), 2)
            count += 1
        institutions.append({
            'institution_id': iid, 'name': i['name'],
            'hours': hours, 'completed_count': count, 'salary': salary,
        })
        inst_hours = round(inst_hours + hours, 2)
        inst_salary = round(inst_salary + salary, 2)
        inst_count += count

    sr_rows = conn.execute('''
        SELECT s.hours, st.self_recruit_rate
        FROM schedule s
        LEFT JOIN students st ON st.id=s.student_id
        WHERE s.institution_id=? AND s.status='完成'
          AND s.date>=? AND s.date<?''',
        (SELF_RECRUIT_INSTITUTION_ID, start, end)).fetchall()
    sr_hours, sr_fee, sr_count = 0.0, 0.0, 0
    for r in sr_rows:
        hours = round(float(r['hours'] or 0), 2)
        # 学生级课时费优先，空值回落 config 的 self_recruit_hourly_rate
        rate = _effective_self_recruit_rate(conn, r['self_recruit_rate'])
        sr_hours = round(sr_hours + hours, 2)
        sr_fee = round(sr_fee + round(hours * rate, 2), 2)
        sr_count += 1

    income = round(inst_salary + sr_fee, 2)
    hours = round(inst_hours + sr_hours, 2)
    return {
        'income': income, 'hours': hours,
        'hourly': round(income / hours, 2) if hours else 0.0,
        'institution_salary': inst_salary, 'institution_hours': inst_hours,
        'institution_count': inst_count, 'institutions': institutions,
        'self_recruit_fee': sr_fee, 'self_recruit_hours': sr_hours,
        'self_recruit_count': sr_count,
    }


def _analytics_tuoke(conn, start, end):
    """拓科利润单列：已完成课次 ×（学生课时费 − 代课时费）。"""
    row = conn.execute('''
        SELECT COALESCE(SUM(CASE WHEN sc.status='完成' THEN 1 ELSE 0 END),0) AS completed_count,
               COALESCE(SUM(CASE WHEN sc.status='完成'
                           THEN (e.student_rate - e.teacher_rate) ELSE 0 END),0) AS profit
        FROM tuoke_schedule sc
        JOIN tuoke_enrollments e ON e.id=sc.enrollment_id
        WHERE sc.date>=? AND sc.date<?''', (start, end)).fetchone()
    return {'completed_count': int(row['completed_count']),
            'profit': round(float(row['profit'] or 0), 2)}


def _analytics_distribution(conn, column, where=''):
    """students 表某列的分布；空值（含纯空格）归「未填写」。

    where 只接受本模块内部的固定条件字符串（如 type='自招'），不接受请求参数。
    """
    # 别名不能叫 name：否则 GROUP BY 会优先绑定 students.name（学生姓名），
    # 变成按学生逐行分组，来源/年级分布被拆成一人一组。
    sql = ("SELECT COALESCE(NULLIF(TRIM(%s),''),'未填写') AS dist_name, COUNT(*) AS n "
           'FROM students') % column
    if where:
        sql += ' WHERE ' + where
    sql += ' GROUP BY dist_name ORDER BY n DESC, dist_name'
    rows = conn.execute(sql).fetchall()
    total = sum(int(r['n']) for r in rows)
    return {'total': total, 'items': [
        {'name': r['dist_name'], 'count': int(r['n']),
         'percent': round(int(r['n']) * 100.0 / total, 1) if total else 0.0}
        for r in rows]}


@app.route('/api/analytics')
def api_analytics():
    """数据看板只读统计：window=month&year=&month= 或 window=year&year=。"""
    window = request.args.get('window', 'month')
    if window not in ('month', 'year'):
        return jsonify({'error': 'window 只能是 month 或 year'}), 400
    today = date.today()
    try:
        year = int(request.args.get('year', today.year))
    except (TypeError, ValueError):
        year = today.year
    try:
        month = int(request.args.get('month', today.month))
    except (TypeError, ValueError):
        month = today.month
    if window == 'month' and (month < 1 or month > 12):
        return jsonify({'error': 'month 必须是 1-12'}), 400
    if year < 1 or year > 9998:
        return jsonify({'error': 'year 超出范围'}), 400

    start, end, period = _analytics_bounds(window, year, month)
    if window == 'month':
        y_start, y_end, y_label = _analytics_bounds('month', year - 1, month)
        pm_year, pm_month = _previous_month(year, month)
        m_start, m_end, m_label = _analytics_bounds('month', pm_year, pm_month)
    else:
        y_start, y_end, y_label = _analytics_bounds('year', year - 1, 0)
        m_start = m_end = m_label = None

    conn = _conn()
    try:
        cur = _analytics_totals(conn, start, end)
        yoy = _analytics_totals(conn, y_start, y_end)
        mom = _analytics_totals(conn, m_start, m_end) if window == 'month' else None
        tuoke = _analytics_tuoke(conn, start, end)
        # 来源只对自招学生成立：机构代课的学生不填来源，若并入统计会整页 100%「未填写」。
        sources = _analytics_distribution(conn, 'source', "type='自招'")
        grades = _analytics_distribution(conn, 'grade')
        # 近 12 个月趋势：月窗口以所选月为末月，年窗口以所选年 12 月为末月
        ty, tm = (year, month) if window == 'month' else (year, 12)
        trend = []
        for _ in range(12):
            ts, te, tlabel = _analytics_bounds('month', ty, tm)
            t = _analytics_totals(conn, ts, te)
            trend.append({'period': tlabel, 'income': t['income'], 'hours': t['hours']})
            ty, tm = _previous_month(ty, tm)
        trend.reverse()
    finally:
        conn.close()

    metrics = {}
    for key, label in (('income', '收入'), ('hours', '课时数量'),
                       ('hourly', '综合平均时薪')):
        metrics[key] = {
            'label': label, 'current': cur[key],
            'yoy': _analytics_metric(cur[key], yoy[key]),
            'mom': (_analytics_metric(cur[key], mom[key])
                    if mom is not None else None),
        }
    inst_items = cur['institutions']
    total_salary = cur['institution_salary']
    for it in inst_items:
        it['share'] = (round(it['salary'] * 100.0 / total_salary, 2)
                       if total_salary else 0.0)
    inst_items.sort(key=lambda x: (-x['salary'], x['institution_id']))

    return jsonify({
        'window': window, 'year': year,
        'month': month if window == 'month' else None,
        'period': period, 'range': [start, end],
        'compare_periods': {'yoy': y_label, 'mom': m_label},
        'metrics': metrics,
        'breakdown': {
            'institution_salary': cur['institution_salary'],
            'institution_hours': cur['institution_hours'],
            'institution_count': cur['institution_count'],
            'self_recruit_fee': cur['self_recruit_fee'],
            'self_recruit_hours': cur['self_recruit_hours'],
            'self_recruit_count': cur['self_recruit_count'],
        },
        'tuoke': tuoke, 'sources': sources, 'grades': grades,
        'institutions': {'items': inst_items, 'total_salary': total_salary,
                         'total_hours': cur['institution_hours'],
                         'total_completed_count': cur['institution_count']},
        'trend': trend,
        'rules': {
            'income': '机构代课工资 + 自招课费；拓科利润单列，不计入收入',
            'hours': '机构完成课时 + 自招完成课时；不含拓科课时',
            'hourly': '(机构工资+自招课费) ÷ (机构课时+自招课时)',
            'tuoke': '已完成拓科课次 ×（学生课时费 − 代课时费），仅单列',
        },
    })


@app.route('/dashboard.html')
def dashboard_page():
    return send_from_directory(app.root_path, 'dashboard.html')


@app.route('/dashboard.js')
def dashboard_script():
    return send_from_directory(app.root_path, 'dashboard.js')


if __name__ == '__main__':
    _selfcheck_sentinel()
    app.run(host='127.0.0.1', port=5010, debug=False)
