# -*- coding: utf-8 -*-
"""把「地理课程.xlsx」的课程内容表导入教学台课程目录。

源表结构（Sheet1）：
    第 1 行  A1:J1 合并的大标题「课程内容」，跳过
    第 2 行  专题列头（A2 为空），每个非空单元格就是一个专题
    第 3 行起 数据，每列独立成一串条目

二级分组识别：某列里如果同时存在「带数字序号」的条目（1 / 10 / 1台风的...）
和「不带序号的短标题」，则把不带序号的当成二级分组标题，序号条目挂在它下面。
C 列（自然地理一轮）整列都没有序号，所以不分组，全部平铺——不靠语义猜。

重复运行安全：专题按名称 upsert，课程按名称 upsert（同名只更新归属与内容，
不重复插入）。加 --dry-run 只统计不落库。

用法：
    py -3 import_courses.py --dry-run
    py -3 import_courses.py
    py -3 import_courses.py --xlsx "D:/某处/地理课程.xlsx" --dry-run
"""
import argparse
import os
import re
import sqlite3
import sys

DEFAULT_XLSX = os.path.join(os.path.expanduser('~'), 'Desktop', '地理课程.xlsx')
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'teaching.db')
SHEET = 'Sheet1'

# 「1 水汽凝结」/「10  陆港」/「1台风的生成」都算序号条目；
# 「2025年浙江…」这种年份开头不算（\d{1,2} 后面紧跟数字会回溯失败）
SEQ_RE = re.compile(r'^\d{1,2}(?=[\s\u4e00-\u9fff])')


def norm(text):
    """归一化单元格文本：全角空格转半角、连续空白压一个、去首尾。"""
    if text is None:
        return ''
    s = str(text).replace('\u3000', ' ')
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


def read_sheet(path):
    try:
        import openpyxl
    except ImportError:
        sys.exit('缺少 openpyxl：py -3 -m pip install openpyxl')
    if not os.path.isfile(path):
        sys.exit('找不到文件：%s' % path)
    wb = openpyxl.load_workbook(path, data_only=True)
    if SHEET in wb.sheetnames:
        ws = wb[SHEET]
    else:
        ws = wb.worksheets[0]
    return [[norm(c) for c in row] for row in ws.iter_rows(values_only=True)]


def build_catalog(rows):
    """把二维表切成 [{'topic':..., 'groups':[(组名,[条目...])], 'loose':[条目...]}]。"""
    if len(rows) < 3:
        sys.exit('表里不足 3 行，结构不对')
    header = rows[1]
    width = max(len(r) for r in rows)
    catalog = []
    for col in range(width):
        name = header[col] if col < len(header) else ''
        cells = []
        for r in rows[2:]:
            v = r[col] if col < len(r) else ''
            if v:
                cells.append(v)
        if not cells:
            continue
        seq_cells = [c for c in cells if SEQ_RE.match(c)]
        # 只有「既有序号条目、又有无序号行」时才启用二级分组，否则整列平铺
        use_groups = bool(seq_cells) and len(seq_cells) < len(cells)
        groups, loose = [], []
        cur = None
        for c in cells:
            if use_groups and not SEQ_RE.match(c):
                cur = [c, []]
                groups.append(cur)
            elif cur is not None:
                cur[1].append(c)
            else:
                loose.append(c)
        # 表头为空的列（源表 A 列的「课前测试卷」），用该列首条内容当专题名
        topic = name or (cells[0] if cells else '')
        catalog.append({'topic': topic, 'groups': groups, 'loose': loose,
                        'header_missing': not bool(name)})
    return catalog


def summarize(catalog):
    total = 0
    names = {}
    for t in catalog:
        items = list(t['loose'])
        for gname, children in t['groups']:
            items.extend(children)
        total += len(items)
        for it in items:
            names.setdefault(it, []).append(t['topic'])
        flag = '（源表表头为空，按首条命名）' if t['header_missing'] else ''
        print('专题 %-22s 条目 %3d  分组 %d%s'
              % (t['topic'], len(items), len(t['groups']), flag))
        for gname, children in t['groups']:
            print('    └ %-18s %3d 条' % (gname, len(children)))
    print('-' * 60)
    print('专题 %d 个，条目 %d 条' % (len(catalog), total))
    dup = {k: v for k, v in names.items() if len(v) > 1}
    if dup:
        print('重名条目 %d 个（同名只能存在于一个专题，需人工决定归属）：' % len(dup))
        for k, v in dup.items():
            print('    %s  ← %s' % (k, ' / '.join(v)))
    else:
        print('无重名条目')
    return total, dup


def apply(catalog):
    # 新表 course_topics 与 courses 的新列都由 db.init_db() 建，这里先确保 schema 就位
    import db as dbmod
    dbmod.init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        inserted_topics = updated_topics = 0
        inserted = updated = 0
        for ti, t in enumerate(catalog, start=1):
            row = conn.execute('SELECT id, sort_order FROM course_topics WHERE name=?',
                               (t['topic'],)).fetchone()
            if row:
                tid = row[0]
                conn.execute('UPDATE course_topics SET sort_order=? WHERE id=?', (ti, tid))
                updated_topics += 1
            else:
                cur = conn.execute(
                    'INSERT INTO course_topics(name,sort_order) VALUES(?,?)',
                    (t['topic'], ti))
                tid = cur.lastrowid
                inserted_topics += 1
            seq = 0
            ordered = [(None, c) for c in t['loose']]
            for gname, children in t['groups']:
                ordered.extend([(gname, c) for c in children])
            for gname, name in ordered:
                seq += 10
                hit = conn.execute('SELECT id FROM courses WHERE name=?', (name,)).fetchone()
                if hit:
                    conn.execute(
                        'UPDATE courses SET topic_id=?, grp=?, sort_order=? WHERE id=?',
                        (tid, gname, seq, hit[0]))
                    updated += 1
                else:
                    conn.execute(
                        'INSERT INTO courses(name,content,topic_id,grp,sort_order) '
                        'VALUES(?,?,?,?,?)',
                        (name, '', tid, gname, seq))
                    inserted += 1
        conn.commit()
        print('专题：新增 %d，更新 %d' % (inserted_topics, updated_topics))
        print('课程：新增 %d，更新归属 %d' % (inserted, updated))
        print('库内现有：专题 %d，课程 %d'
              % (conn.execute('SELECT COUNT(*) FROM course_topics').fetchone()[0],
                 conn.execute('SELECT COUNT(*) FROM courses').fetchone()[0]))
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--xlsx', default=DEFAULT_XLSX)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--keep-duplicates', action='store_true',
                    help='重名条目照常导入（后出现的覆盖归属），默认先停下让人确认')
    args = ap.parse_args()

    catalog = build_catalog(read_sheet(args.xlsx))
    total, dup = summarize(catalog)
    if dup and not args.keep_duplicates:
        print('\n发现重名，已停止。确认后用 --keep-duplicates 再跑（按出现顺序后者覆盖归属）。')
        return 1
    if args.dry_run:
        print('\n--dry-run：未写库')
        return 0
    apply(catalog)
    return 0


if __name__ == '__main__':
    sys.exit(main())
