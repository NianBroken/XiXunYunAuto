# 报告补写：扫描「只签到、没写日报/周报/月报」的日期，并支持一键补写。
#
# 判定口径（与习讯云客户端一致）：
#   1. 日报候选 = 实习期内（首次签到日 ~ 今天）的每个自然日；
#      周末是否计入由 report.skip_weekend / weekend_report 决定，不要求当天必须有签到记录；
#   2. 已提交报告用 Reports/StudentSearch 拉列表，再用 Reports/Detail 取真实起止日期
#      （列表接口不返回日期，必须走详情）；详情缓存 6 小时后自动重取，报告被编辑或删除会同步修正；
#   3. 日报：候选日没有对应日报；
#      周报：包含候选日、且已结束的自然周（周一~周日）没有对应周报；
#      月报：包含候选日、且已结束的自然月没有对应月报。
#
# 详情结果会缓存在配置目录 report_index.json，后续扫描只补查新增报告，避免每次都打满接口。
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from report_api import (
    BUSINESS_TYPES,
    ReportApi,
    build_sections,
    build_submit_payload,
    epoch_to_date,
    month_range,
    week_range,
)

INDEX_FILE_NAME = "report_index.json"
# 默认向前扫描的月份数量（含当月）。
DEFAULT_SCAN_MONTHS = 6
# 详情接口的最小调用间隔，避免触发限流。
DETAIL_INTERVAL_SECONDS = 0.45
# 每次提交之间的间隔。
SUBMIT_INTERVAL_SECONDS = 1.2
# 报告详情缓存有效期：超过后重新读取（报告可能被编辑，起止日期会变）。
INDEX_TTL_SECONDS = 6 * 3600
# 本地乐观条目（刚提交、列表尚未返回）的有效期。
LOCAL_ENTRY_TTL_SECONDS = 2 * 3600


@dataclass(slots=True)
class MissingItem:
    # 一条待补写的报告周期。
    business_type: str
    start: date
    end: date

    @property
    def label(self) -> str:
        if self.business_type == "day":
            return self.start.strftime("%Y-%m-%d")
        if self.business_type == "week":
            return f"{self.start.strftime('%Y-%m-%d')} ~ {self.end.strftime('%Y-%m-%d')}"
        return self.start.strftime("%Y-%m")

    def to_dict(self) -> dict[str, str]:
        return {
            "type": self.business_type,
            "type_label": BUSINESS_TYPES.get(self.business_type, "报告"),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "label": self.label,
        }


def index_path(config_path: str) -> Path:
    return Path(config_path).resolve().parent / INDEX_FILE_NAME


def load_index(config_path: str) -> dict[str, Any]:
    path = index_path(config_path)
    if not path.exists():
        return {"reports": {}}
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"reports": {}}
    if not isinstance(parsed, dict):
        return {"reports": {}}
    parsed.setdefault("reports", {})
    return parsed


def save_index(config_path: str, index: dict[str, Any]) -> None:
    path = index_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def resolve_internship_start(value: str, today: date) -> date | None:
    # 实习开始时间：支持 YYYY-MM-DD / YYYY/MM/DD / MM-DD。
    # MM-DD 取最近一次（今天在 9 月前则取上一年），避免跨年后起始日跑到未来。
    text = (value or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    for fmt in ("%m-%d", "%m/%d"):
        try:
            month_day = datetime.strptime(text, fmt)
        except ValueError:
            continue
        try:
            candidate = date(today.year, month_day.month, month_day.day)
            if candidate > today:
                candidate = date(today.year - 1, month_day.month, month_day.day)
        except ValueError:
            return None
        return candidate
    return None


def _month_keys(count: int, today: date) -> list[str]:
    keys: list[str] = []
    cursor = today.replace(day=1)
    for _ in range(max(1, count)):
        keys.append(cursor.strftime("%Y-%m"))
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    return list(reversed(keys))


def _detail_entry(item) -> dict[str, Any]:
    return {
        "type": item.business_type,
        "start": item.start_date.isoformat() if item.start_date else "",
        "end": item.end_date.isoformat() if item.end_date else "",
        "fetched_at": time.time(),
    }


def refresh_index(
    api: ReportApi,
    config_path: str,
    progress: Callable[[str, int, int], None] | None = None,
    refresh: bool = False,
) -> tuple[dict[str, Any], dict[str, int]]:
    # 拉取三种报告的列表与详情，返回索引和每种报告的已提交数量。
    # 索引会与服务端列表对账：报告被删除时移除条目，条目过期时重新读取详情
    # （报告被编辑后起止日期会变，只缓存 id 不刷新会误判缺失）。
    index = load_index(config_path)
    reports: dict[str, Any] = index.setdefault("reports", {})
    if refresh:
        reports.clear()
    now_ts = time.time()
    totals: dict[str, int] = {}
    current_ids: set[str] = set()
    pending: list[tuple[str, str]] = []
    for business_type in ("day", "week", "month"):
        items = api.all_reports(business_type)
        totals[business_type] = len(items)
        for item in items:
            current_ids.add(item.report_id)
            entry = reports.get(item.report_id)
            if not isinstance(entry, dict):
                pending.append((business_type, item.report_id))
                continue
            try:
                fetched_at = float(entry.get("fetched_at") or 0)
            except (TypeError, ValueError):
                fetched_at = 0
            if now_ts - fetched_at > INDEX_TTL_SECONDS:
                pending.append((business_type, item.report_id))
        time.sleep(0.5)

    # 对账：服务端已删除的报告要从索引里移除，否则会一直算作「已提交」。
    for report_id in list(reports):
        entry = reports[report_id]
        if report_id.startswith("local-"):
            try:
                fetched_at = float((entry or {}).get("fetched_at") or 0)
            except (TypeError, ValueError):
                fetched_at = 0
            if now_ts - fetched_at > LOCAL_ENTRY_TTL_SECONDS:
                reports.pop(report_id, None)
            continue
        if report_id not in current_ids:
            reports.pop(report_id, None)

    total_pending = len(pending)
    for position, (business_type, report_id) in enumerate(pending, start=1):
        if progress:
            progress(
                f"读取报告详情 {position}/{total_pending}（{BUSINESS_TYPES[business_type]}）",
                position,
                total_pending,
            )
        try:
            detail = api.detail(report_id)
        except Exception:
            # 单条详情失败不影响整体扫描，下一轮会重试。
            time.sleep(DETAIL_INTERVAL_SECONDS)
            continue
        if not detail.business_type:
            detail.business_type = business_type
        reports[report_id] = _detail_entry(detail)
        time.sleep(DETAIL_INTERVAL_SECONDS)

    index["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_index(config_path, index)
    return index, totals


def _covered_sets(index: dict[str, Any]) -> tuple[set[date], set[date], set[tuple[int, int]]]:
    covered_days: set[date] = set()
    covered_weeks: set[date] = set()
    covered_months: set[tuple[int, int]] = set()
    for entry in (index.get("reports") or {}).values():
        if not isinstance(entry, dict):
            continue
        start = epoch_to_date(entry.get("start"))
        end = epoch_to_date(entry.get("end")) or start
        if start is None:
            continue
        report_type = str(entry.get("type") or "").strip()
        if report_type == "day":
            # 日报覆盖单日；极端情况下起止跨天时按区间展开。
            cursor = start
            while cursor <= (end or start):
                covered_days.add(cursor)
                cursor += timedelta(days=1)
        elif report_type == "week":
            covered_weeks.add(week_range(start)[0])
        elif report_type == "month":
            covered_months.add((start.year, start.month))
    return covered_days, covered_weeks, covered_months


def build_period_tasks(
    business_type: str, start: date, end: date
) -> list[dict[str, str]]:
    # 手动指定周期：按类型展开成待生成条目（不检查是否已有报告）。
    tasks: list[dict[str, str]] = []
    if end < start:
        return tasks
    if business_type == "day":
        cursor = start
        while cursor <= end:
            tasks.append(
                {
                    "type": "day",
                    "start": cursor.isoformat(),
                    "end": cursor.isoformat(),
                    "label": cursor.isoformat(),
                }
            )
            cursor += timedelta(days=1)
    elif business_type == "week":
        cursor = week_range(start)[0]
        while cursor <= end:
            week_start, week_end = week_range(cursor)
            tasks.append(
                {
                    "type": "week",
                    "start": week_start.isoformat(),
                    "end": week_end.isoformat(),
                    "label": f"{week_start.isoformat()} ~ {week_end.isoformat()}",
                }
            )
            cursor = week_end + timedelta(days=1)
    else:
        cursor = start.replace(day=1)
        while cursor <= end:
            month_start, month_end = month_range(cursor)
            tasks.append(
                {
                    "type": "month",
                    "start": month_start.isoformat(),
                    "end": month_end.isoformat(),
                    "label": month_start.strftime("%Y-%m"),
                }
            )
            cursor = month_end + timedelta(days=1)
    return tasks


def collect_missing(
    candidate_days: list[date],
    index: dict[str, Any],
    today: date,
    skip_weekend: bool = False,
    weekend_report: bool = False,
) -> dict[str, list[MissingItem]]:
    covered_days, covered_weeks, covered_months = _covered_sets(index)
    missing: dict[str, list[MissingItem]] = {"day": [], "week": [], "month": []}
    seen_weeks: set[date] = set()
    seen_months: set[tuple[int, int]] = set()

    for day in sorted(set(candidate_days)):
        if day > today:
            continue
        # 「周末不上班」：周末不计入应写日报的日期；开启「周末生成日报」后恢复正常统计。
        if skip_weekend and not weekend_report and day.weekday() >= 5:
            continue
        if day not in covered_days:
            missing["day"].append(MissingItem("day", day, day))

        week_start, week_end = week_range(day)
        if week_end < today and week_start not in covered_weeks and week_start not in seen_weeks:
            seen_weeks.add(week_start)
            missing["week"].append(MissingItem("week", week_start, week_end))

        month_start, month_end = month_range(day)
        key = (month_start.year, month_start.month)
        if month_end < today and key not in covered_months and key not in seen_months:
            seen_months.add(key)
            missing["month"].append(MissingItem("month", month_start, month_end))

    return missing


def scan_missing(
    config,
    months: int = DEFAULT_SCAN_MONTHS,
    refresh: bool = False,
    progress: Callable[[str, int, int], None] | None = None,
) -> dict[str, Any]:
    # 扫描缺失报告：登录 -> 拉报告索引 -> 拉签到日 -> 计算缺失。
    api = ReportApi(config)
    try:
        return _scan_with_api(api, config, months, refresh, progress)
    finally:
        api.close()


def _scan_with_api(
    api: ReportApi,
    config,
    months: int,
    refresh: bool,
    progress: Callable[[str, int, int], None] | None,
) -> dict[str, Any]:
    if progress:
        progress("正在登录并读取报告列表……", 0, 0)
    index, totals = refresh_index(api, config.config_path, progress, refresh)

    today = date.today()
    month_keys = _month_keys(months, today)
    sign_days: set[date] = set()
    for position, month in enumerate(month_keys, start=1):
        if progress:
            progress(
                f"读取签到记录 {position}/{len(month_keys)}（{month}）",
                position,
                len(month_keys),
            )
        try:
            sign_days.update(api.sign_days(month))
        except Exception:
            # 某个月没有记录或接口异常时跳过，不影响其他月份。
            pass
        time.sleep(0.4)

    # 日报候选：实习期内（首次签到日与「实习开始时间」较晚者 ~ 今天）的每个自然日。
    # 周末是否计入由 report.skip_weekend / weekend_report 决定，不再要求当天必须有签到记录。
    start_limit = resolve_internship_start(
        str(getattr(config.report, "internship_start", "") or ""), today
    )
    candidate_days: set[date] = set()
    if sign_days:
        cursor = min(sign_days)
        if start_limit is not None and cursor < start_limit:
            cursor = start_limit
        while cursor <= today:
            candidate_days.add(cursor)
            cursor += timedelta(days=1)

    missing = collect_missing(
        sorted(candidate_days),
        index,
        today,
        skip_weekend=bool(getattr(config.report, "skip_weekend", False)),
        weekend_report=bool(getattr(config.report, "weekend_report", False)),
    )
    covered_days, covered_weeks, covered_months = _covered_sets(index)
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "months": month_keys,
        "internship_start": start_limit.isoformat() if start_limit else "",
        "sign_day_count": len(sign_days),
        "submitted": totals,
        "counts": {key: len(value) for key, value in missing.items()},
        "items": {
            key: [item.to_dict() for item in value] for key, value in missing.items()
        },
        # 已提交周期：方便核对某个周/月为什么没出现在缺失列表里。
        "covered": {
            "week": [d.isoformat() for d in sorted(covered_weeks)],
            "month": [f"{year}-{month:02d}" for year, month in sorted(covered_months)],
        },
    }


# ----------------------------------------------------------------------
# 内容生成
# ----------------------------------------------------------------------

DEFAULT_SECTION_TITLES = [
    "实习工作具体情况及实习任务完成情况",
    "主要收获及工作成绩",
    "工作中的问题及需要老师的指导帮助",
]


def _template_contents(
    business_type: str, start: date, end: date, role: str, theme: str
) -> list[str]:
    # 没有配置 AI 接口时的兜底正文：按周期生成三段通用但完整的描述。
    role_text = role.strip() or "实习生"
    theme_text = theme.strip()
    topic = f"，主要负责{theme_text}相关工作" if theme_text else ""
    if business_type == "day":
        period = f"{start.strftime('%Y年%m月%d日')}"
        scope = "当天"
    elif business_type == "week":
        period = f"{start.strftime('%Y年%m月%d日')}至{end.strftime('%Y年%m月%d日')}"
        scope = "本周"
    else:
        period = f"{start.strftime('%Y年%m月')}"
        scope = "本月"
    return [
        (
            f"{period}，我作为{role_text}{topic}，{scope}按时到岗，"
            "按照带教老师安排完成日常工作任务，熟悉并遵守单位各项规章制度，"
            "主动配合团队完成阶段性工作，遇到不确定的环节及时沟通确认，"
            "保证工作进度与质量。"
        ),
        (
            f"{scope}在岗位实践中进一步熟悉了业务流程和操作规范，"
            "能够独立完成基础性工作，处理问题的效率有所提升；"
            "在沟通协作、时间安排和细节把控方面积累了经验，"
            "对实习岗位的职责要求有了更清晰的认识。"
        ),
        (
            f"{scope}工作中仍存在对部分流程细节掌握不够熟练、"
            "处理复杂情况经验不足的问题，后续会加强学习并及时复盘；"
            "希望带教老师在业务要点和注意事项上继续给予指导，"
            "帮助我进一步提升工作能力。"
        ),
    ]


def _ai_contents(
    config,
    business_type: str,
    start: date,
    end: date,
    role: str,
    theme: str,
    section_titles: list[str],
) -> list[str] | None:
    # 调用 AI 生成正文；未配置 key 或调用失败时返回 None，由调用方回退到模板。
    import ai_report

    api_key = config.report.api_key.strip()
    if not api_key:
        return None
    try:
        raw = ai_report.generate_content_ai(
            config.report.base_url,
            api_key,
            config.report.model,
            role,
            theme,
            start.month,
            business_type,
            config.runtime.request_timeout_seconds,
            "",
            config.report.identity.strip(),
            f"{start.year}年{start.month}月" if business_type == "month" else "",
        )
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            return None
        by_title = {
            str(item.get("title", "")).strip(): str(item.get("content", "")).strip()
            for item in parsed
            if isinstance(item, dict)
        }
        if not by_title:
            return None
        return [by_title.get(title, "") for title in section_titles]
    except Exception:
        return None


# ----------------------------------------------------------------------
# 一键补写
# ----------------------------------------------------------------------


def build_drafts(
    config,
    tasks: list[dict[str, str]],
    progress: Callable[[str, int, int], None] | None = None,
    stop_event: threading.Event | None = None,
) -> list[dict[str, Any]]:
    # 只生成内容，不提交。返回的草稿会交给前端预览/编辑，用户确认后才提交。
    api = ReportApi(config)
    drafts: list[dict[str, Any]] = []
    total = len(tasks)
    setting_cache: dict[str, list[dict]] = {}
    role = config.report.role
    theme_by_type = {
        "day": config.report.theme_day,
        "week": config.report.theme_week,
        "month": config.report.theme_month,
    }
    try:
        for position, task in enumerate(tasks, start=1):
            if stop_event is not None and stop_event.is_set():
                break
            business_type = task["type"]
            start = date.fromisoformat(task["start"])
            end = date.fromisoformat(task["end"])
            label = task["label"]
            if progress:
                progress(
                    f"生成{BUSINESS_TYPES[business_type]} {label}（{position}/{total}）",
                    position - 1,
                    total,
                )

            if business_type not in setting_cache:
                try:
                    setting_cache[business_type] = api.setting(business_type)
                except Exception:  # noqa: BLE001
                    setting_cache[business_type] = []
            setting = setting_cache[business_type]
            titles = [
                str(item.get("title") or "").strip() for item in setting
            ] or list(DEFAULT_SECTION_TITLES)
            theme = theme_by_type.get(business_type, "").strip()
            # 周末日报：开启「周末不上班 + 周末生成日报」后使用周末主题。
            if (
                business_type == "day"
                and start.weekday() >= 5
                and getattr(config.report, "skip_weekend", False)
                and getattr(config.report, "weekend_report", False)
            ):
                theme = config.report.weekend_theme.strip() or theme

            contents = _ai_contents(
                config, business_type, start, end, role, theme, titles
            )
            source = "ai"
            if contents is None:
                contents = _template_contents(business_type, start, end, role, theme)
                contents = (contents + [""] * len(titles))[: len(titles)]
                source = "template"

            sections = build_sections(setting, contents)
            if not sections:
                sections = [
                    {
                        "title": title,
                        "content": contents[index] if index < len(contents) else "",
                        "require": "0",
                        "sort": str(index + 1),
                        "word_count": "0",
                    }
                    for index, title in enumerate(titles)
                ]

            drafts.append(
                {
                    "type": business_type,
                    "type_label": BUSINESS_TYPES[business_type],
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "label": label,
                    "source": source,
                    "sections": sections,
                }
            )
            if progress:
                progress(f"已生成 {position}/{total}", position, total)
        return drafts
    finally:
        api.close()


def submit_drafts(
    config,
    drafts: list[dict[str, Any]],
    progress: Callable[[str, int, int], None] | None = None,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    # 提交用户确认过的草稿（正文可能已被用户手动修改）。
    api = ReportApi(config)
    summary: dict[str, Any] = {
        "total": len(drafts),
        "success": 0,
        "failed": 0,
        "skipped": 0,
        "details": [],
    }
    index = load_index(config.config_path)
    try:
        for position, draft in enumerate(drafts, start=1):
            if stop_event is not None and stop_event.is_set():
                summary["skipped"] += len(drafts) - position + 1
                break
            business_type = str(draft.get("type") or "")
            if business_type not in BUSINESS_TYPES:
                summary["failed"] += 1
                summary["details"].append(
                    {"label": draft.get("label", ""), "type": business_type, "ok": False,
                     "message": "报告类型不合法"}
                )
                continue
            start = date.fromisoformat(str(draft["start"]))
            end = date.fromisoformat(str(draft["end"]))
            label = str(draft.get("label") or start.isoformat())
            sections = draft.get("sections") or []
            if progress:
                progress(
                    f"提交{BUSINESS_TYPES[business_type]} {label}（{position}/{len(drafts)}）",
                    position - 1,
                    len(drafts),
                )
            try:
                payload = build_submit_payload(
                    business_type,
                    start,
                    end,
                    sections,
                    address=config.account.address,
                )
                result = api.submit(payload)
                if result.code == 20000:
                    summary["success"] += 1
                    summary["details"].append(
                        {"label": label, "type": business_type, "ok": True, "message": "提交成功"}
                    )
                    index.setdefault("reports", {})[
                        f"local-{uuid.uuid4().hex[:12]}"
                    ] = {
                        "type": business_type,
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                        "fetched_at": time.time(),
                    }
                    save_index(config.config_path, index)
                else:
                    summary["failed"] += 1
                    summary["details"].append(
                        {
                            "label": label,
                            "type": business_type,
                            "ok": False,
                            "message": str(result.message or result.raw_text or result.code),
                        }
                    )
            except Exception as exc:  # noqa: BLE001
                summary["failed"] += 1
                summary["details"].append(
                    {"label": label, "type": business_type, "ok": False, "message": str(exc)}
                )
            if progress:
                progress(f"已提交 {position}/{len(drafts)}", position, len(drafts))
            time.sleep(SUBMIT_INTERVAL_SECONDS)
        # 批量补写完成后发一条汇总推送（不逐篇刷屏）。
        try:
            from messaging.report_notifier import notify_report_batch

            notify_report_batch(config, summary)
        except Exception:  # noqa: BLE001
            pass
        return summary
    finally:
        api.close()


def run_backfill(
    config,
    types: list[str],
    scan_result: dict[str, Any] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    stop_event: threading.Event | None = None,
    dry_run: bool = False,
    limit: int = 0,
) -> dict[str, Any]:
    # 命令行入口：扫描 -> 生成 -> 提交（dry_run 只生成不提交）。
    selected = [item for item in types if item in BUSINESS_TYPES] or ["day"]
    if scan_result is None:
        scan_result = scan_missing(config, progress=progress)
    tasks: list[dict[str, str]] = []
    for business_type in selected:
        tasks.extend(scan_result.get("items", {}).get(business_type) or [])
    if limit and limit > 0:
        tasks = tasks[:limit]

    drafts = build_drafts(config, tasks, progress=progress, stop_event=stop_event)
    if dry_run:
        return {
            "total": len(drafts),
            "success": 0,
            "failed": 0,
            "skipped": len(drafts),
            "dry_run": True,
            "details": [
                {"label": d["label"], "type": d["type"], "ok": True, "message": "dry-run：未提交",
                 "payload": build_submit_payload(
                     d["type"], date.fromisoformat(d["start"]), date.fromisoformat(d["end"]),
                     d["sections"], address=config.account.address,
                 )}
                for d in drafts
            ],
        }
    return submit_drafts(config, drafts, progress=progress, stop_event=stop_event)


# ----------------------------------------------------------------------
# 命令行入口
# ----------------------------------------------------------------------


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="习讯云报告补写：扫描并补写缺失的日报/周报/月报",
    )
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent / "config" / "config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="只扫描缺失报告，不提交")
    scan_parser.add_argument("--months", type=int, default=DEFAULT_SCAN_MONTHS)
    scan_parser.add_argument("--refresh", action="store_true", help="忽略缓存重新读取全部报告详情")
    scan_parser.add_argument("--json", action="store_true", help="输出 JSON")

    run_parser = subparsers.add_parser("run", help="扫描并补写缺失报告")
    run_parser.add_argument("--types", default="day,week,month", help="要补写的类型，逗号分隔")
    run_parser.add_argument("--months", type=int, default=DEFAULT_SCAN_MONTHS)
    run_parser.add_argument("--limit", type=int, default=0, help="最多补写多少篇（0=全部）")
    run_parser.add_argument("--dry-run", action="store_true", help="只生成内容不提交")

    args = parser.parse_args()

    from config.loader import load_config

    config = load_config(args.config, False)

    def progress(message: str, done: int, total: int) -> None:
        if total:
            print(f"[{done}/{total}] {message}", flush=True)
        else:
            print(message, flush=True)

    if args.command == "scan":
        result = scan_missing(
            config, months=args.months, refresh=args.refresh, progress=progress
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print("-" * 60)
            print(
                f"签到天数 {result['sign_day_count']} 天 | "
                f"已提交：日报 {result['submitted'].get('day', 0)} / "
                f"周报 {result['submitted'].get('week', 0)} / "
                f"月报 {result['submitted'].get('month', 0)}"
            )
            for business_type in ("day", "week", "month"):
                items = result["items"].get(business_type) or []
                print(f"{BUSINESS_TYPES[business_type]}缺失 {len(items)} 篇")
                for item in items:
                    print(f"    {item['label']}")
        return 0

    types = [part.strip() for part in args.types.split(",") if part.strip()]
    result = run_backfill(
        config,
        types,
        progress=progress,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    print("-" * 60)
    print(
        f"总数 {result['total']} | 成功 {result['success']} | "
        f"失败 {result['failed']} | 跳过 {result['skipped']}"
    )
    for detail in result["details"]:
        flag = "OK" if detail.get("ok") else "FAIL"
        print(f"  [{flag}] {detail.get('label')} {detail.get('message', '')}")
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
