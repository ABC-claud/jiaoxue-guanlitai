# 教学管理工作台（数据层地基）

独立教师单机使用，技术栈：Python Flask + SQLite + 单页 HTML。数据全部落本地 SQLite 文件，不使用浏览器 localStorage。

## 启动方式

1. 安装依赖：`pip install -r requirements.txt`
2. 双击 `run.cmd`（或命令行执行 `python app.py`）。
3. 服务监听 `http://127.0.0.1:5010`，健康检查：`http://127.0.0.1:5010/api/health`。

## 数据库位置

`D:\teaching-workbench\data\teaching.db`（首次启动自动创建，重复启动幂等，不报错）。

## 表结构速览（7 张）

| 表 | 用途 | 主要字段 |
| --- | --- | --- |
| institutions | 机构 | id, name, hourly_rate(默认200), default_hours(默认2) |
| students | 学生 | id, name, type(代课/自招), institution_id, remark |
| courses | 标准课程仓库 | id, name(唯一), content |
| schedule | 周排课核心 | id, date, institution_id, student_id, course_name, hours(默认2), status(完成/请假/取消，默认完成), note |
| study_records | 学习记录 | id, schedule_id(关联排课，可空), date, student_id, course_name, content, homework, homework_status(作业三态：全部完成/部分完成/没有写) |
| enrollments | 自招销课账 | id, student_id, total_count, enrolled_at |
| config | 全局配置 | id, key(唯一), value |

## 统计口径

- 课时与工资：只有 `schedule.status = '完成'` 的课才计入课时数与工资，请假/取消不计入；自招排课用机构哨兵 0 隔离，不进机构工资统计。
- 作业状态：统一为三态「全部完成 / 部分完成 / 没有写」。新增或编辑学习记录时由接口层默认取「全部完成」；建表语句里的数据库默认值仅作兜底，正常写入以接口三态为准。
- 自招预警：剩余课时 = 累计报课次数 − 已完成课次数；剩余 ≤ 预警阈值触发预警（默认 2 次，可在「自招销课」页调整，配置存 config 表），剩余 ≤ 0 视为已用尽/透支。

## 数据安全

工作台首页提供「一键备份」，在 `data/` 下生成带时间戳的 `teaching_*.db` 副本，不覆盖原库；学习记录页可导出本周 CSV / JSON 与长图 PNG。
