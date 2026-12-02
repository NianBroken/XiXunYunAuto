#!/usr/bin/env python3
# 习讯云每日任务调度器（本地运行版）。
# 按 config/config.json 中的 schedule 区块执行每日任务：
#   - 签到任务（action=sign）：到点按指定签到类型（如 上班 / 下班）发起签到；
#   - 报告任务（action=report）：到点生成并提交 AI 实习报告（日报 / 周报 / 月报）。
#
# 三种运行方式（Linux 上推荐前两种，由你自己的 cron / systemd 触发）：
#   python scheduler.py daemon                  # 常驻模式：进程内自行到点触发（systemd/nohup 常驻）
#   python scheduler.py once                    # 单次检查：由 cron 每分钟触发，到期任务自动执行
#   python scheduler.py run --task "上班签到"    # 手动立即执行指定任务（补跑）
#
# 其他：
#   python scheduler.py list                    # 查看当前时间表
#
# 去重逻辑：每个任务每天只自动执行一次（记录在 config/scheduler_state.json）。
# 补跑逻辑：错过计划时间后在 schedule.catch_up_minutes 窗口内仍会补跑（需进程/定时器在窗口内触发）。
from __future__ import annotations

import argparse
import calendar
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from support.retention import write_json_atomic  # noqa: E402

# 调度状态文件与配置文件同目录，记录每个任务最近一次成功执行日期。
STATE_FILE_NAME = "scheduler_state.json"

# 任务执行失败后的重试策略（默认值，可在 schedule 区块用
# failed_retry_interval_minutes / failed_retry_max_attempts 覆盖）：
#   - 失败不会写入 done，因此当天仍会在补跑窗口内重新触发；
#   - 两次尝试之间默认间隔 10 分钟，给服务端限流留出冷却时间；
#   - 每个任务每天最多自动重试 8 次，或直到签到时间窗口结束。
FAILED_RETRY_INTERVAL_MINUTES = 10
FAILED_RETRY_MAX_ATTEMPTS = 8

WEEKDAY_LABELS = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="习讯云每日任务调度器：按 schedule 时间表执行签到与报告任务",
    )
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list", help="查看当前时间表")

    once_parser = subparsers.add_parser("once", help="单次检查并执行到期任务（适合 cron 每分钟触发）")
    once_parser.add_argument("--dry-run", action="store_true", help="只显示将执行的任务，不真正执行")

    daemon_parser = subparsers.add_parser("daemon", help="常驻运行，进程内自行到点触发")
    daemon_parser.add_argument("--interval", type=int, default=20, help="轮询间隔秒数，默认 20")

    run_parser = subparsers.add_parser("run", help="手动立即执行指定任务（忽略时间与去重）")
    run_parser.add_argument("--task", required=True, help="任务名称（与 schedule.tasks[].name 一致）")
    run_parser.add_argument("--dry-run", action="store_true", help="只显示将执行的任务，不真正执行")
    return parser.parse_args()


def now_in_timezone(timezone_name: str) -> datetime:
    # 调度时间全部基于配置时区计算。
    from support.time_utils import now_in_timezone as _now

    return _now(timezone_name)


def log(message: str) -> None:
    # 统一带时间戳输出，方便重定向到日志文件后排查。
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def load_config(config_path: str):  # type: ignore[no-untyped-def]
    from config.loader import load_config as _load

    # 调度器始终按本地运行语义加载配置（字段级环境变量同样生效）。
    return _load(config_path, False)


def state_path_for(config_path: str) -> Path:
    return Path(config_path).resolve().parent / STATE_FILE_NAME


def load_state(state_path: Path) -> dict:
    if not state_path.exists():
        return {"done": {}, "last": {}, "planned": {}}
    try:
        parsed = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"done": {}, "last": {}, "planned": {}}
    if not isinstance(parsed, dict):
        return {"done": {}, "last": {}, "planned": {}}
    parsed.setdefault("done", {})
    parsed.setdefault("last", {})
    parsed.setdefault("planned", {})
    return parsed


def save_state(state_path: Path, state: dict) -> None:
    # 原子写入：先写临时文件再替换，避免进程被容器强杀时留下半截 JSON，
    # 半截状态文件会导致当天去重信息丢失，进而可能重复签到。
    try:
        write_json_atomic(state_path, state)
    except OSError as exc:
        log(f"警告: 调度状态保存失败 {exc}")


def prune_state(state: dict, now: datetime, keep_days: int = 30) -> bool:
    """裁剪状态文件，避免 planned / warned / last / failed 无限累积。

    只保留最近 keep_days 天内的记录；跨天后旧日期条目对去重没有任何作用，
    长期运行（尤其是容器里）会让状态文件缓慢膨胀。
    返回 True 表示发生了裁剪。
    """
    today = now.date()
    cutoff = today - timedelta(days=keep_days)
    changed = False

    for section_name in ("planned", "warned", "last", "failed"):
        section = state.get(section_name)
        if not isinstance(section, dict):
            continue
        for name in list(section):
            entry_date = _entry_date(section[name])
            if entry_date is None or entry_date < cutoff:
                section.pop(name, None)
                changed = True

    return changed


def _entry_date(entry: object):  # type: ignore[no-untyped-def]
    # 状态条目可能是 {"date": "YYYY-MM-DD", ...}，也可能只是日期字符串。
    from datetime import date as _date

    if isinstance(entry, dict):
        text = str(entry.get("date", "")).strip()
    else:
        text = str(entry or "").strip()
    if not text:
        return None
    try:
        return _date.fromisoformat(text[:10])
    except ValueError:
        return None


def scheduled_datetime(now: datetime, time_text: str) -> datetime:
    hour_text, minute_text = time_text.split(":")
    return now.replace(hour=int(hour_text), minute=int(minute_text), second=0, microsecond=0)


def _hhmm_to_minutes(value: str) -> int:
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def matches_day(task, now: datetime, holiday_calendar=None) -> bool:  # type: ignore[no-untyped-def]
    # 任务今天是否在可执行范围内：启用 + 星期匹配 + 每月日期匹配 + 周末节假日开关。
    if not task.enabled:
        return False
    if task.weekday and now.isoweekday() not in task.weekday:
        return False
    if task.month_day != 0:
        days_in_month = calendar.monthrange(now.year, now.month)[1]
        if task.month_day == -1:
            target_day = days_in_month
        else:
            target_day = min(task.month_day, days_in_month)
        if now.day != target_day:
            return False
    if task.skip_holidays and getattr(task, "action", "sign") == "sign":
        # 周末与法定节假日跳过；调休上班日（周末但需上班）照常执行。
        # 报告任务不受此开关影响（日报/周报按星期选择，月报按每月几号）。
        from support.china_holidays import load_calendar

        today_calendar = (
            holiday_calendar if holiday_calendar is not None else load_calendar()
        )
        if today_calendar.is_non_working_day(now.date()):
            return False
    return True


def planned_time_for(task, now: datetime, state: dict, state_path: Path) -> str:  # type: ignore[no-untyped-def]
    # 随机时间窗：当天第一次评估时在窗口内随机挑一个时间并写入状态文件，
    # 之后当天固定复用（避免每分钟检查时反复随机、也保证只执行一次）。
    if not task.window_start or not task.window_end:
        return task.time_text
    today = now.strftime("%Y-%m-%d")
    planned = state.setdefault("planned", {})
    entry = planned.get(task.name)
    if isinstance(entry, dict) and entry.get("date") == today and entry.get("time"):
        return str(entry["time"])
    start_minutes = _hhmm_to_minutes(task.window_start)
    end_minutes = _hhmm_to_minutes(task.window_end)
    chosen = random.randint(start_minutes, max(start_minutes, end_minutes))
    time_text = f"{chosen // 60:02d}:{chosen % 60:02d}"
    planned[task.name] = {"date": today, "time": time_text}
    save_state(state_path, state)
    log(
        f"任务「{task.name}」今天随机签到时间：{time_text}"
        f"（窗口 {task.window_start}-{task.window_end}）"
    )
    return time_text


def warn_if_window_missed(
    task,  # type: ignore[no-untyped-def]
    now: datetime,
    planned_time: str,
    catch_up_minutes: int,
    state: dict,
    state_path: Path,
) -> None:
    # 到点却没执行时，把「窗口已过」写进日志，方便排查「部署了但没自动签到」。
    # 每个任务每天最多提示一次，避免常驻模式每轮轮询刷屏。
    today = now.strftime("%Y-%m-%d")
    if state.get("done", {}).get(task.name) == today:
        return
    warned = state.setdefault("warned", {})
    if warned.get(task.name) == today:
        return
    deadline = effective_deadline(task, now, planned_time, catch_up_minutes)
    if now <= deadline:
        return
    warned[task.name] = today
    save_state(state_path, state)
    log(
        f"警告: 任务「{task.name}」今天的时间（{planned_time}）已超过补跑截止时间"
        f"（{deadline.strftime('%H:%M')}），今天不会自动执行；"
        f'如需补签请执行: scheduler.py run --task "{task.name}"'
    )


def effective_deadline(  # type: ignore[no-untyped-def]
    task,
    now: datetime,
    planned_time: str,
    catch_up_minutes: int,
) -> datetime:
    # 补跑截止时间取「计划时间 + catch_up_minutes」与「签到时间窗口结束」中较晚的一个：
    # 签到窗口本身是有效签到时段，窗口内失败后仍应允许重试。
    scheduled = scheduled_datetime(now, planned_time)
    deadline = scheduled + timedelta(minutes=catch_up_minutes)
    window_end_text = str(getattr(task, "window_end", "") or "").strip()
    if window_end_text:
        window_end_at = scheduled_datetime(now, window_end_text)
        if window_end_at > scheduled:
            deadline = max(deadline, window_end_at)
    return deadline


def is_due(  # type: ignore[no-untyped-def]
    task,
    now: datetime,
    catch_up_minutes: int,
    state: dict,
    planned_time: str,
    holiday_calendar=None,
    retry_interval_minutes: int = FAILED_RETRY_INTERVAL_MINUTES,
    retry_max_attempts: int = FAILED_RETRY_MAX_ATTEMPTS,
) -> bool:
    # 到点判定：日期范围匹配（含周末节假日开关）+ 已过计划时间 + 仍在补跑窗口内 + 今天尚未成功执行。
    if not matches_day(task, now, holiday_calendar):
        return False
    scheduled = scheduled_datetime(now, planned_time)
    if now < scheduled:
        return False
    # 补跑截止时间与 warn_if_window_missed 共用同一套计算，避免提示与实际判定不一致。
    if now > effective_deadline(task, now, planned_time, catch_up_minutes):
        return False
    today = now.strftime("%Y-%m-%d")
    if state.get("done", {}).get(task.name) == today:
        return False
    return failure_retry_ready(
        task,
        now,
        state,
        retry_interval_minutes,
        retry_max_attempts,
    )


def failure_retry_ready(  # type: ignore[no-untyped-def]
    task,
    now: datetime,
    state: dict,
    retry_interval_minutes: int = FAILED_RETRY_INTERVAL_MINUTES,
    retry_max_attempts: int = FAILED_RETRY_MAX_ATTEMPTS,
) -> bool:
    # 当天失败过的任务：次数用完或距上次失败不足最小间隔时，本轮不再触发。
    entry = (state.get("failed") or {}).get(task.name)
    if not isinstance(entry, dict) or entry.get("date") != now.strftime("%Y-%m-%d"):
        return True
    if int(entry.get("count", 0)) >= retry_max_attempts:
        return False
    last_text = str(entry.get("time", "")).strip()
    if not last_text:
        return True
    try:
        hour, minute, second = (int(part) for part in last_text.split(":"))
        last_at = now.replace(
            hour=hour, minute=minute, second=second, microsecond=0
        )
    except (TypeError, ValueError):
        return True
    return (now - last_at).total_seconds() >= retry_interval_minutes * 60


def record_failure(state: dict, task, result_code: int, now: datetime) -> int:  # type: ignore[no-untyped-def]
    # 失败只记入 failed，不写 done：否则一次限流失败会让当天任务彻底不再补跑。
    today = now.strftime("%Y-%m-%d")
    failed = state.setdefault("failed", {})
    entry = failed.get(task.name)
    if not isinstance(entry, dict) or entry.get("date") != today:
        entry = {"date": today, "count": 0}
    entry["count"] = int(entry.get("count", 0)) + 1
    entry["time"] = now.strftime("%H:%M:%S")
    entry["result_code"] = int(result_code)
    failed[task.name] = entry
    return int(entry["count"])


def mark_done(state: dict, task, result_code: int, now: datetime) -> None:  # type: ignore[no-untyped-def]
    # 记录今天已执行及最近一次结果，防止同一任务被反复触发。
    # 只有执行成功（result_code == 0）才会调用这里。
    today = now.strftime("%Y-%m-%d")
    state.setdefault("done", {})[task.name] = today
    state.setdefault("last", {})[task.name] = {
        "date": today,
        "time": now.strftime("%H:%M:%S"),
        "result_code": int(result_code),
    }
    # 成功后清掉失败记录，避免失败计数影响下一天的判断。
    failed = state.get("failed")
    if isinstance(failed, dict):
        failed.pop(task.name, None)


def describe_task(task) -> str:  # type: ignore[no-untyped-def]
    # 输出适合展示的单行任务描述。
    schedule_bits: list[str] = []
    if task.weekday:
        schedule_bits.append(
            "/".join(WEEKDAY_LABELS.get(day, str(day)) for day in task.weekday)
        )
    else:
        schedule_bits.append("每天")
    if task.month_day == -1:
        schedule_bits.append("每月最后一天")
    elif task.month_day > 0:
        schedule_bits.append(f"每月{task.month_day}号")
    if task.skip_holidays:
        schedule_bits.append("跳过周末/节假日")
    schedule_text = " ".join(schedule_bits)

    if task.action == "sign":
        detail = f"签到 {task.sign_type or '默认类型'}"
        if task.remark:
            detail += f" [remark={task.remark}]"
    else:
        from ai_report import REPORT_NAME

        detail = f"{REPORT_NAME.get(task.business_type, task.business_type)}"
        if task.role:
            detail += f" 岗位={task.role}"
        if task.theme:
            detail += f" 主题={task.theme}"
        if task.reference_history:
            detail += " [参考历史]"
        if task.dry_run:
            detail += " [dry-run]"
    status_text = "启用" if task.enabled else "停用"
    if task.window_start and task.window_end:
        time_display = f"{task.window_start}-{task.window_end}随机"
    else:
        time_display = task.time_text
    return (
        f"{time_display:<16} {schedule_text:<18} {task.action:<7} {detail}"
        f"  （{task.name}，{status_text}）"
    )


def build_sign_overrides(task) -> dict[str, str]:  # type: ignore[no-untyped-def]
    # 任务级签到类型覆盖：优先直接指定 remark，其次按签到类型文本动态匹配。
    overrides: dict[str, str] = {}
    if task.remark.strip():
        overrides["sign.remark"] = task.remark.strip()
    elif task.sign_type.strip():
        overrides["sign.target_type"] = task.sign_type.strip()
    return overrides


def execute_task(task, config_path: str, dry_run: bool) -> int:  # type: ignore[no-untyped-def]
    # 执行单个任务，返回业务退出码（0 表示流程成功完成）。
    if task.action == "sign":
        overrides = build_sign_overrides(task)
        if dry_run:
            log(f"[dry-run] 将执行签到任务「{task.name}」覆盖参数={overrides or '默认配置'}")
            return 0
        log(f"执行签到任务「{task.name}」 参数={overrides or '默认配置'}")
        import main as app

        return app.main(overrides)
    # action == report
    from ai_report import ReportOptions, run_report_pipeline

    images = [item.strip() for item in task.image.replace(";", ",").split(",") if item.strip()]
    options = ReportOptions(
        role=task.role,
        theme=task.theme,
        month=task.month,
        business_type=task.business_type,
        images=images,
        content_file=task.content_file,
        dry_run=task.dry_run or dry_run,
        reference_history=task.reference_history,
    )
    if dry_run:
        log(f"[dry-run] 将执行报告任务「{task.name}」 类型={task.business_type} 主题={task.theme or '默认'}")
        return 0
    log(f"执行报告任务「{task.name}」 类型={task.business_type} 主题={task.theme or '默认'}")
    return run_report_pipeline(options, config_path)


def warn_if_holiday_data_missing(  # type: ignore[no-untyped-def]
    schedule,
    now: datetime,
    state: dict,
    state_path: Path,
    holiday_calendar,
) -> None:
    # 新一年放假安排通常在 11 月公布；没有数据时只能按周末跳过，这里每天提示一次。
    if not any(task.enabled and task.skip_holidays for task in schedule.tasks):
        return
    year = now.year
    if holiday_calendar.has_data_for(year):
        return
    today = now.strftime("%Y-%m-%d")
    warned = state.setdefault("warned", {})
    key = f"holidays-{year}"
    if warned.get(key) == today:
        return
    warned[key] = today
    save_state(state_path, state)
    log(
        f"提示: 暂未收录 {year} 年的法定节假日数据，"
        "在国务院公布前只按周末跳过（工作日的法定假日可能仍会执行）"
    )


def _skip_weekend_daily_report(task, config, now: datetime) -> bool:  # type: ignore[no-untyped-def]
    # 「周末不上班」且未开启「周末生成日报」时，周末不自动生成日报。
    if getattr(task, "action", "") != "report" or getattr(task, "business_type", "") != "day":
        return False
    report = getattr(config, "report", None)
    if report is None or not getattr(report, "skip_weekend", False):
        return False
    if getattr(report, "weekend_report", False):
        return False
    return now.weekday() >= 5


def _before_internship_start(config, now: datetime) -> bool:  # type: ignore[no-untyped-def]
    # 早于「实习开始时间」的日期不生成报告。
    try:
        from report_backfill import resolve_internship_start
    except Exception:  # noqa: BLE001
        return False
    start = resolve_internship_start(
        str(getattr(config.report, "internship_start", "") or ""), now.date()
    )
    return start is not None and now.date() < start


def run_due_tasks(config_path: str, dry_run: bool = False) -> int:
    # 单次扫描：找出并顺序执行所有到期任务，返回执行数量。
    from support.china_holidays import load_calendar

    config = load_config(config_path)
    schedule = config.schedule
    if not schedule.enabled:
        log("时间表总开关为关闭状态（schedule.enabled=false），跳过所有任务")
        return 0

    moment = now_in_timezone(config.runtime.timezone_name)
    state_path = state_path_for(config_path)
    state = load_state(state_path)
    # 每轮扫描顺手裁剪过期状态，避免状态文件随运行时间无限增长。
    if prune_state(state, moment):
        save_state(state_path, state)
    holiday_calendar = load_calendar(Path(config_path).resolve().parent)
    warn_if_holiday_data_missing(schedule, moment, state, state_path, holiday_calendar)
    executed = 0
    for task in schedule.tasks:
        if not matches_day(task, moment, holiday_calendar):
            continue
        if _skip_weekend_daily_report(task, config, moment):
            continue
        if getattr(task, "action", "") == "report" and _before_internship_start(
            config, moment
        ):
            continue
        planned_time = planned_time_for(task, moment, state, state_path)
        if not is_due(
            task,
            moment,
            schedule.catch_up_minutes,
            state,
            planned_time,
            holiday_calendar,
            schedule.failed_retry_interval_minutes,
            schedule.failed_retry_max_attempts,
        ):
            warn_if_window_missed(
                task, moment, planned_time, schedule.catch_up_minutes, state, state_path
            )
            continue
        result_code = execute_task(task, config_path, dry_run)
        if not dry_run:
            if result_code == 0:
                mark_done(state, task, result_code, moment)
            else:
                attempt_count = record_failure(state, task, result_code, moment)
                if attempt_count >= schedule.failed_retry_max_attempts:
                    log(
                        f"任务「{task.name}」今日已失败 {attempt_count} 次，"
                        "达到自动重试上限，不再自动补跑；"
                        f"可执行 python scheduler.py run --task \"{task.name}\" 手动补跑"
                    )
                else:
                    log(
                        f"任务「{task.name}」执行失败（第 {attempt_count} 次），"
                        f"未标记为今日完成，将在 {schedule.failed_retry_interval_minutes} "
                        "分钟后自动重试（直到签到窗口结束或达到重试上限）"
                    )
            save_state(state_path, state)
        executed += 1
    return executed


def command_list(config_path: str) -> int:
    config = load_config(config_path)
    schedule = config.schedule
    moment = now_in_timezone(config.runtime.timezone_name)
    print("=" * 78)
    print("习讯云每日任务时间表")
    print("=" * 78)
    print(f"当前时间: {moment.strftime('%Y-%m-%d %H:%M:%S %Z')}  时区: {config.runtime.timezone_name}")
    print(f"总开关: {'启用' if schedule.enabled else '停用'}   补跑窗口: {schedule.catch_up_minutes} 分钟")
    print(
        f"失败重试: 每 {schedule.failed_retry_interval_minutes} 分钟一次，"
        f"最多 {schedule.failed_retry_max_attempts} 次（或到签到窗口结束）"
    )
    print("-" * 78)
    if not schedule.tasks:
        print("（时间表为空，请在配置 schedule.tasks 中或 Web 界面里添加任务）")
        return 0
    state = load_state(state_path_for(config_path))
    today = moment.strftime("%Y-%m-%d")
    planned = state.get("planned", {})
    failed = state.get("failed", {})
    for task in schedule.tasks:
        marks: list[str] = []
        if state.get("done", {}).get(task.name) == today:
            marks.append("今日已执行")
        entry = planned.get(task.name)
        if isinstance(entry, dict) and entry.get("date") == today:
            marks.append(f"今日随机 {entry.get('time')}")
        fail_entry = failed.get(task.name)
        if isinstance(fail_entry, dict) and fail_entry.get("date") == today:
            marks.append(f"今日失败 {fail_entry.get('count', 0)} 次待补跑")
        suffix = f"（{'，'.join(marks)}）" if marks else ""
        print("  " + describe_task(task) + suffix)
    return 0


def command_once(config_path: str, dry_run: bool) -> int:
    executed = run_due_tasks(config_path, dry_run=dry_run)
    if executed == 0:
        log("当前没有到期任务")
    else:
        log(f"本次共执行 {executed} 个任务")
    return 0


def command_daemon(config_path: str, interval: int) -> int:
    log(f"调度器常驻启动，配置: {config_path}，轮询间隔 {interval} 秒（Ctrl+C 退出）")
    while True:
        try:
            run_due_tasks(config_path)
        except KeyboardInterrupt:
            log("收到退出信号，调度器停止")
            return 0
        except Exception as exc:  # noqa: BLE001
            # 单次扫描失败（例如配置改到一半）不影响后续轮询。
            log(f"本轮扫描异常: {exc}")
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            log("收到退出信号，调度器停止")
            return 0


def command_run(config_path: str, task_name: str, dry_run: bool) -> int:
    config = load_config(config_path)
    matched = None
    for task in config.schedule.tasks:
        if task.name == task_name:
            matched = task
            break
    if matched is None:
        names = "、".join(task.name for task in config.schedule.tasks) or "（无）"
        log(f"未找到任务「{task_name}」，当前可用任务: {names}")
        return 1
    result_code = execute_task(matched, config_path, dry_run)
    if not dry_run:
        moment = now_in_timezone(config.runtime.timezone_name)
        state_path = state_path_for(config_path)
        state = load_state(state_path)
        if result_code == 0:
            mark_done(state, matched, result_code, moment)
        else:
            # 手动补跑失败同样不算完成，便于下次继续补跑。
            record_failure(state, matched, result_code, moment)
        save_state(state_path, state)
    return result_code


def main() -> int:
    # Windows 控制台默认 GBK 编码时，保证中文输出不会因为编码问题中断。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    # 先固定配置文件路径，确保后续被导入的主程序读取同一份配置。
    os.environ.setdefault("XIXUNYUN_CONFIG_PATH", args.config)

    if args.command == "list":
        return command_list(args.config)
    if args.command == "once":
        return command_once(args.config, args.dry_run)
    if args.command == "daemon":
        return command_daemon(args.config, args.interval)
    if args.command == "run":
        return command_run(args.config, args.task, args.dry_run)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
