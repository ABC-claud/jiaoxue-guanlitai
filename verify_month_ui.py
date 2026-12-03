"""按月视图 UI 探针：渲染 KPIs、按天分组、机构/学生筛选、班课费率警示。

自起 5013、自造数据、自清理（脚本末尾按 id 精确删，不碰真实数据）。
"""
import asyncio
import json
import threading
import time
import urllib.error
import urllib.request

from playwright.async_api import async_playwright

import app as appmod

PORT = 5013
B = 'http://127.0.0.1:%d' % PORT
CHROME = r'C:\Users\huawei\AppData\Local\ms-playwright\chromium-1243\chrome-win64\chrome.exe'
OK, BAD = [], []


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


async def ui():
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME, headless=True)
        page = await browser.new_page(viewport={'width': 1280, 'height': 1000})
        errs = []
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.on('console', lambda m: errs.append('C:' + m.text) if m.type == 'error' else None)
        page.on('response', lambda r: errs.append('R404:' + r.url) if r.status >= 400 else None)
        await page.goto('%s/study.html' % B, wait_until='networkidle')
        await page.wait_for_timeout(500)

        # 切到按月
        await page.click('.view-tab[data-view=month]')
        await page.wait_for_timeout(700)

        check('月视图 KPI 卡 6 个', await page.locator('.mo-kpi').count() == 6,
              str(await page.locator('.mo-kpi').count()))
        label = await page.locator('#week-label').inner_text()
        check('月标签为整月区间', label.startswith('2026-12-01') and label.endswith('12-31'), label)
        check('导航按钮改语义', (await page.locator('#prev-week').inner_text()) == '上一月',
              await page.locator('#prev-week').inner_text())

        cards = await page.locator('.mo-card').count()
        check('课次卡片 ≥2', cards >= 2, str(cards))
        kinds = await page.locator('.mo-kind').all_inner_texts()
        check('含班课与 1v1 两种', '班课' in kinds and '1v1' in kinds, str(kinds))
        days = await page.locator('.mo-day-head').count()
        check('按天分组存在', days >= 1, str(days))

        txt = await page.locator('#record-list').inner_text()
        check('出现「需要你看一眼」警示区', '需要你看一眼' in txt, txt[:80])
        check('警示含未写记录', '没写学习记录' in txt or '没写学习记录' in txt, '')
        check('班课费率警示出现', '按小时' in txt or '人头没进计算' in txt, '')
        check('工资列已渲染', '¥' in txt, '')
        check('请假学生标红显示', '请假' in txt, '')

        # 计划课不该先记钱：is-plan 卡片里不能出现 ¥
        plan_cards = page.locator('.mo-card.is-plan')
        if await plan_cards.count():
            plan_txt = await plan_cards.first.inner_text()
            check('计划课不显示工资金额', '¥' not in plan_txt, plan_txt[:90])
            check('计划课标注不计工资', '不计工资' in plan_txt, plan_txt[:90])
        else:
            check('存在计划课卡片（基线 12-06）', False, '未找到 is-plan 卡片')

        # 待跟进作业：只算完成课（今日布置1 + 未写3 = 4），计划课不参与
        kpi6 = await page.locator('.mo-kpi').nth(5).locator('.v').inner_text()
        check('待跟进作业=4（不含计划课）', kpi6 == '4', kpi6)

        # 机构筛选：只有按月可用
        check('月视图下机构下拉可用', await page.locator('#filter-institution').is_enabled())
        await page.select_option('#filter-institution', '45')
        await page.wait_for_timeout(600)
        t45 = await page.locator('#record-list').inner_text()
        check('筛机构 45 后不含探针班课', '月度UI班课' not in t45, t45[:100])
        await page.select_option('#filter-institution', '43')
        await page.wait_for_timeout(600)
        t43 = await page.locator('#record-list').inner_text()
        check('筛机构 43 后含探针班课', '月度UI班课' in t43, t43[:100])
        await page.select_option('#filter-institution', '')
        await page.wait_for_timeout(500)

        # 切回按日期：机构下拉应禁用
        await page.click('.view-tab[data-view=date]')
        await page.wait_for_timeout(600)
        check('非月视图机构下拉禁用', not await page.locator('#filter-institution').is_enabled())
        check('导出长图恢复可用', 'disabled' not in (await page.locator('#export-link').get_attribute('class') or ''),
              await page.locator('#export-link').get_attribute('class') or '')
        await page.click('.view-tab[data-view=month]')
        await page.wait_for_timeout(600)
        check('月视图禁用长图', 'disabled' in (await page.locator('#export-link').get_attribute('class') or ''),
              await page.locator('#export-link').get_attribute('class') or '')

        # 翻月
        await page.click('#prev-week')
        await page.wait_for_timeout(600)
        check('上一月到 11 月', (await page.locator('#week-label').inner_text()).startswith('2026-11-01'),
              await page.locator('#week-label').inner_text())
        await page.click('#this-week')
        await page.wait_for_timeout(600)
        check('本月回到 12 月', (await page.locator('#week-label').inner_text()).startswith('2026-12-01'),
              await page.locator('#week-label').inner_text())

        await page.screenshot(path='data/month_view_verify.png', full_page=True)
        # 全站唯一 404 是 /favicon.ico（本项目没放图标，非本次改动引入，已在服务日志核实）
        real = [e for e in errs
                if 'favicon' not in e and not e.startswith('C:Failed to load resource')]
        check('无 JS 错误（favicon 404 除外）', real == [], str(real[:3]))
        await browser.close()


def main():
    t = threading.Thread(target=lambda: appmod.app.run(host='127.0.0.1', port=PORT,
                                                       debug=False, use_reloader=False), daemon=True)
    t.start()
    time.sleep(2)

    ids = {'group': None, 'session': None, 'sched': None}
    s, g = req('POST', '/api/class-groups', {'name': '月度UI班', 'institution_id': 43})
    ids['group'] = g['id']
    for stu in (62, 79):
        req('POST', '/api/class-groups/%d/students' % g['id'], {'student_id': stu})
    s, ses = req('POST', '/api/class-sessions', {
        'date': '2026-12-08', 'institution_id': 43, 'class_id': g['id'],
        'course_name': '月度UI班课', 'hours': 2, 'status': '完成'})
    ids['session'] = ses['id']
    req('PATCH', '/api/class-sessions/%d/students/62' % ses['id'], {'status': '请假'})
    # 第二节课两人都到场：用来验证「班课命中按小时费率、人头没进计算」的警示（需 >1 人）
    s, ses2 = req('POST', '/api/class-sessions', {
        'date': '2026-12-09', 'institution_id': 43, 'class_id': g['id'],
        'course_name': '月度UI班课2', 'hours': 2, 'status': '完成'})
    ids['session2'] = ses2['id']
    s, sch = req('POST', '/api/schedule', {
        'date': '2026-12-08', 'institution_id': 43, 'student_id': 79,
        'course_name': '月度UI1v1', 'hours': 2, 'status': '完成'})
    ids['sched'] = sch.get('id')
    s, bulk = req('POST', '/api/class-sessions/%d/study-records' % ses['id'],
                  {'content': '月度UI内容'})
    ids['records'] = [x['record_id'] for x in (bulk or {}).get('created', [])] if s == 201 else []
    try:
        asyncio.run(ui())
    finally:
        if ids['session']:
            req('DELETE', '/api/class-sessions/%d' % ids['session'])
        if ids.get('session2'):
            req('DELETE', '/api/class-sessions/%d' % ids['session2'])
        if ids['group']:
            for stu in (62, 79):
                req('DELETE', '/api/class-groups/%d/students/%d' % (ids['group'], stu))
            st, body = req('DELETE', '/api/class-groups/%d' % ids['group'])
            check('清理：班级已删除', st == 200, 'status=%s body=%s' % (st, str(body)[:80]))
        if ids['sched']:
            req('DELETE', '/api/schedule/%d' % ids['sched'])
        for rid in ids.get('records', []):
            req('DELETE', '/api/study-records/%d' % rid)

    s, d = req('GET', '/api/month-overview?start=2026-12-01&end=2026-12-31')
    left = [i['course_name'] for i in d['items'] if '月度UI' in (i['course_name'] or '')]
    check('清理无残留', left == [], str(left))

    print('\n=== 结果：%d/%d 通过 ===' % (len(OK), len(OK) + len(BAD)))
    if BAD:
        print('失败项：', BAD)


if __name__ == '__main__':
    main()
