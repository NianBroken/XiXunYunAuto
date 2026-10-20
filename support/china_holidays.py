# 中国法定节假日 / 调休上班日数据，供「周末及节假日不打卡」开关使用。
#
# 数据来源：国务院办公厅历年《关于部分节假日安排的通知》（gov.cn）。
# 已收录 2024、2025、2026 年；新一年的通知通常在 11 月前后发布，
# 公布后在下面按年份追加即可（也可以在同目录放 holidays.json 做增量覆盖，见 load_calendar）。
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

# 每年放假的日期区间（含首尾）。周末本身不用列，这里按通知原文整段记录，便于核对。
HOLIDAY_RANGES: dict[int, list[tuple[str, str]]] = {
    2024: [
        ("2024-01-01", "2024-01-01"),  # 元旦（与周末连休）
        ("2024-02-10", "2024-02-17"),  # 春节
        ("2024-04-04", "2024-04-06"),  # 清明节
        ("2024-05-01", "2024-05-05"),  # 劳动节
        ("2024-06-10", "2024-06-10"),  # 端午节（与周末连休）
        ("2024-09-15", "2024-09-17"),  # 中秋节
        ("2024-10-01", "2024-10-07"),  # 国庆节
    ],
    2025: [
        ("2025-01-01", "2025-01-01"),  # 元旦
        ("2025-01-28", "2025-02-04"),  # 春节
        ("2025-04-04", "2025-04-06"),  # 清明节
        ("2025-05-01", "2025-05-05"),  # 劳动节
        ("2025-05-31", "2025-06-02"),  # 端午节
        ("2025-10-01", "2025-10-08"),  # 国庆节 + 中秋节
    ],
    2026: [
        ("2026-01-01", "2026-01-03"),  # 元旦
        ("2026-02-15", "2026-02-23"),  # 春节
        ("2026-04-04", "2026-04-06"),  # 清明节
        ("2026-05-01", "2026-05-05"),  # 劳动节
        ("2026-06-19", "2026-06-21"),  # 端午节
        ("2026-09-25", "2026-09-27"),  # 中秋节
        ("2026-10-01", "2026-10-07"),  # 国庆节
    ],
}

# 调休上班日：本身是周末，但按通知需要上班（这些日期不会被「跳过周末」拦掉）。
MAKEUP_WORKDAYS: dict[int, list[str]] = {
    2024: [
        "2024-02-04",  # 春节
        "2024-02-18",  # 春节
        "2024-04-07",  # 清明
        "2024-04-28",  # 劳动节
        "2024-05-11",  # 劳动节
        "2024-09-14",  # 中秋
        "2024-09-29",  # 国庆
        "2024-10-12",  # 国庆
    ],
    2025: [
        "2025-01-26",  # 春节
        "2025-02-08",  # 春节
        "2025-04-27",  # 劳动节
        "2025-09-28",  # 国庆
        "2025-10-11",  # 国庆
    ],
    2026: [
        "2026-01-04",  # 元旦
        "2026-02-14",  # 春节
        "2026-02-28",  # 春节
        "2026-05-09",  # 劳动节
        "2026-09-20",  # 国庆
        "2026-10-10",  # 国庆
    ],
}

# 配置文件同目录下的可选覆盖文件：{"holidays": ["2027-01-01"], "workdays": ["2027-01-09"]}
OVERRIDE_FILE_NAME = "holidays.json"


class HolidayCalendar:
    """节假日日历：判断某天是不是「不用打卡」的非工作日。"""

    def __init__(
        self,
        holidays: frozenset[date],
        workdays: frozenset[date],
        years: frozenset[int],
    ) -> None:
        self.holidays = holidays
        self.workdays = workdays
        self.years = years

    def has_data_for(self, year: int) -> bool:
        # 该年份是否有官方数据（没有时只能按周末跳过）。
        return year in self.years

    def is_makeup_workday(self, day: date) -> bool:
        return day in self.workdays

    def is_weekend(self, day: date) -> bool:
        return day.isoweekday() >= 6

    def is_non_working_day(self, day: date) -> bool:
        # 调休上班日优先：即使是周六周日也按工作日处理。
        if day in self.workdays:
            return False
        return day in self.holidays or self.is_weekend(day)

    def describe_day(self, day: date) -> str:
        # 给日志/诊断用的简短说明。
        if day in self.workdays:
            return "调休上班日"
        if day in self.holidays:
            return "法定节假日"
        if self.is_weekend(day):
            return "周末"
        return "工作日"


def _expand_ranges(years_ranges: dict[int, list[tuple[str, str]]]) -> tuple[frozenset[date], frozenset[int]]:
    days: set[date] = set()
    years: set[int] = set()
    for year, ranges in years_ranges.items():
        years.add(year)
        for start_text, end_text in ranges:
            start = date.fromisoformat(start_text)
            end = date.fromisoformat(end_text)
            current = start
            while current <= end:
                days.add(current)
                current = date.fromordinal(current.toordinal() + 1)
    return frozenset(days), frozenset(years)


def _expand_workdays(years_workdays: dict[int, list[str]]) -> frozenset[date]:
    return frozenset(
        date.fromisoformat(text)
        for items in years_workdays.values()
        for text in items
    )


_BUILTIN_HOLIDAYS, _BUILTIN_YEARS = _expand_ranges(HOLIDAY_RANGES)
_BUILTIN_WORKDAYS = _expand_workdays(MAKEUP_WORKDAYS)

DEFAULT_CALENDAR = HolidayCalendar(
    holidays=_BUILTIN_HOLIDAYS,
    workdays=_BUILTIN_WORKDAYS,
    years=_BUILTIN_YEARS,
)

# 覆盖文件的解析结果按 (路径, mtime) 缓存，避免常驻调度器每轮都读盘。
_CACHE: dict[str, tuple[float, HolidayCalendar]] = {}


def _parse_date_list(raw: object) -> set[date]:
    # 覆盖文件里的日期允许写得随意些：非法条目直接忽略，不影响主流程。
    parsed: set[date] = set()
    if not isinstance(raw, list):
        return parsed
    for item in raw:
        try:
            parsed.add(date.fromisoformat(str(item).strip()))
        except (TypeError, ValueError):
            continue
    return parsed


def load_calendar(config_dir: str | Path | None = None) -> HolidayCalendar:
    """加载节假日日历（内置数据 + 同目录 holidays.json 覆盖）。

    holidays.json 示例：
        {"holidays": ["2027-01-01"], "workdays": ["2027-01-09"]}
    holidays 用于补充「工作日的法定假日」，workdays 用于补充「周末调休上班日」。
    """
    if not config_dir:
        return DEFAULT_CALENDAR
    path = Path(config_dir) / OVERRIDE_FILE_NAME
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return DEFAULT_CALENDAR

    cache_key = str(path.resolve())
    cached = _CACHE.get(cache_key)
    if cached and cached[0] == mtime:
        return cached[1]

    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_CALENDAR
    if not isinstance(payload, dict):
        return DEFAULT_CALENDAR

    extra_holidays = _parse_date_list(payload.get("holidays"))
    extra_workdays = _parse_date_list(payload.get("workdays"))
    extra_years = {day.year for day in extra_holidays} | {day.year for day in extra_workdays}

    calendar = HolidayCalendar(
        holidays=_BUILTIN_HOLIDAYS | frozenset(extra_holidays),
        workdays=_BUILTIN_WORKDAYS | frozenset(extra_workdays),
        years=_BUILTIN_YEARS | frozenset(extra_years),
    )
    _CACHE[cache_key] = (mtime, calendar)
    return calendar
