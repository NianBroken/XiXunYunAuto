# 报告任务的推送：日报/周报/月报提交成功或失败时，复用签到同一套 Bark 模板发消息。
from __future__ import annotations

from typing import Any

from messaging.notifier import send_notification
from support.time_utils import format_datetime, now_in_timezone

REPORT_NAMES = {"day": "日报", "week": "周报", "month": "月报"}


def _current_time(config) -> str:  # type: ignore[no-untyped-def]
    return format_datetime(
        now_in_timezone(config.runtime.timezone_name),
        config.runtime.time_format,
    )


def _send(config, title: str, body: str) -> None:  # type: ignore[no-untyped-def]
    # 推送失败不影响报告流程，异常在这里吞掉。
    try:
        send_notification(
            config.notification.request_template,
            {
                "title": title,
                "current_time": _current_time(config),
                "body": body,
            },
            config.runtime.request_timeout_seconds,
        )
    except Exception:  # noqa: BLE001
        pass


def notify_report(
    config,  # type: ignore[no-untyped-def]
    business_type: str,
    period_label: str,
    ok: bool,
    detail: str = "",
) -> None:
    # 单篇报告的结果推送（定时任务 / 命令行单次生成）。
    if not config.notification.enabled:
        return
    name = REPORT_NAMES.get(business_type, "报告")
    title = f"{name}{'已提交' if ok else '提交失败'}"
    lines = [f"{name}：{period_label}", f"结果：{'提交成功' if ok else '提交失败'}"]
    if detail:
        lines.append(f"说明：{str(detail)[:300]}")
    _send(config, title, "\n".join(lines))


def notify_report_batch(config, summary: dict[str, Any]) -> None:  # type: ignore[no-untyped-def]
    # 批量补写完成后的汇总推送，避免一篇一条刷屏。
    if not config.notification.enabled:
        return
    total = int(summary.get("total") or 0)
    success = int(summary.get("success") or 0)
    failed = int(summary.get("failed") or 0)
    skipped = int(summary.get("skipped") or 0)
    if total <= 0:
        return
    title = "报告补写完成" if failed == 0 else "报告补写完成（有失败）"
    lines = [f"共 {total} 篇：成功 {success}，失败 {failed}，跳过 {skipped}"]
    for item in (summary.get("details") or [])[:8]:
        if not item.get("ok"):
            lines.append(
                f"失败：{item.get('label', '')} {str(item.get('message', ''))[:80]}"
            )
    _send(config, title, "\n".join(lines))
