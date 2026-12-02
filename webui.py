#!/usr/bin/env python3
# 习讯云本地 Web 管理界面（本地运行版）。
# 默认监听 127.0.0.1:8787，用于可视化管理：
#   - 账号与签到（学校、账号、密码、地址、经纬度、默认签到类型）
#   - 推送配置与 AI 报告默认参数（日/周/月报主题分别设置）
#   - 每日任务时间表（几点签到上班/下班、几点发日报/周报/月报、AI 主题等）
#   - 快捷操作：保存配置、测试推送、状态查询、查看调度器执行记录
#
# 启动方式：
#   python webui.py                                  # 默认 http://127.0.0.1:8787
#   python webui.py --port 9000                      # 换端口
#   python webui.py --password 你的密码               # 指定访问密码
#   XIXUNYUN_WEBUI_PASSWORD=你的密码 python webui.py  # 用环境变量指定
#
# 访问密码优先级：--password > XIXUNYUN_WEBUI_PASSWORD > 配置 webui.password > 默认 admin。
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from security.webui_auth import (  # noqa: E402
    COOKIE_NAME,
    DEFAULT_SESSION_HOURS,
    WebUiAuth,
    build_clear_cookie,
    build_session_cookie,
    parse_cookie_header,
    resolve_password,
    resolve_session_hours,
)
from support.retention import remove_stale_temp_files  # noqa: E402

# 状态查询与测试推送都会重定向标准输出，这里用锁保证同一时间只有一个操作在跑。
OPERATION_LOCK = threading.Lock()
# 配置保存同样需要串行化：并发写同一个 JSON 文件会互相覆盖。
CONFIG_SAVE_LOCK = threading.Lock()

# 请求体上限：配置内容只有几十 KB，超过 2MB 一律拒绝，避免恶意请求占满内存。
MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024

# 学校列表与签到类型列表的进程内缓存（数据变化极少，重启进程即刷新）。
_SCHOOL_LIST_CACHE: dict = {"data": None}
_MARK_LIST_CACHE: dict = {"data": None}


# ---------------------------------------------------------------------------
# 报告补写任务（后台线程执行，前端轮询 /api/backfill/status 获取进度）
# ---------------------------------------------------------------------------
BACKFILL_LOCK = threading.Lock()
BACKFILL_JOB: dict = {
    "phase": "idle",          # idle / scanning / previewing / submitting / done / error
    "message": "尚未扫描",
    "done": 0,
    "total": 0,
    "started_at": "",
    "finished_at": "",
    "scan": None,             # 最近一次扫描结果
    "summary": None,          # 最近一次补写结果
    "drafts": None,           # 预览草稿（等待用户确认）
    "error": "",
    "stop": None,             # threading.Event，仅内部使用
}


def _now_text() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def backfill_status() -> dict:
    # 返回可 JSON 序列化的任务状态（草稿体积较大，单独走 /api/backfill/drafts）。
    with BACKFILL_LOCK:
        return {
            "phase": BACKFILL_JOB["phase"],
            "message": BACKFILL_JOB["message"],
            "done": BACKFILL_JOB["done"],
            "total": BACKFILL_JOB["total"],
            "started_at": BACKFILL_JOB["started_at"],
            "finished_at": BACKFILL_JOB["finished_at"],
            "scan": BACKFILL_JOB["scan"],
            "summary": BACKFILL_JOB["summary"],
            "draft_count": len(BACKFILL_JOB["drafts"] or []),
            "error": BACKFILL_JOB["error"],
        }


def backfill_drafts() -> list:
    with BACKFILL_LOCK:
        return list(BACKFILL_JOB["drafts"] or [])


def _backfill_progress(message: str, done: int, total: int) -> None:
    with BACKFILL_LOCK:
        BACKFILL_JOB["message"] = message
        BACKFILL_JOB["done"] = int(done or 0)
        BACKFILL_JOB["total"] = int(total or 0)


def _backfill_worker(config_path: str, mode: str, payload: dict) -> None:
    # 后台执行扫描、生成预览或提交；任何异常都落到 error 状态，前端可看到原因。
    try:
        from config.loader import load_config
        import report_backfill

        config = load_config(config_path, False)
        if mode == "scan":
            result = report_backfill.scan_missing(
                config, progress=_backfill_progress
            )
            with BACKFILL_LOCK:
                BACKFILL_JOB["scan"] = result
                BACKFILL_JOB["phase"] = "done"
                BACKFILL_JOB["message"] = "扫描完成"
            return

        if mode == "preview":
            tasks = _normalize_backfill_tasks(payload.get("items") or [])
            if not tasks:
                raise ValueError("没有选择要补写的日期")
            drafts = report_backfill.build_drafts(
                config, tasks, progress=_backfill_progress
            )
            with BACKFILL_LOCK:
                BACKFILL_JOB["drafts"] = drafts
                BACKFILL_JOB["phase"] = "done"
                BACKFILL_JOB["message"] = (
                    f"已生成 {len(drafts)} 篇报告，请核对内容后确认提交"
                )
            return

        if mode == "submit":
            drafts = payload.get("drafts") or []
            if not drafts:
                raise ValueError("没有待提交的报告草稿")
            with BACKFILL_LOCK:
                stop_event = BACKFILL_JOB.get("stop")
            summary = report_backfill.submit_drafts(
                config,
                drafts,
                progress=_backfill_progress,
                stop_event=stop_event,
            )
            _finish_backfill_run(config, summary)
            return

        # 兼容旧接口：扫描后直接提交（Web 界面已改为「预览 -> 确认」两步）。
        types = payload.get("types") or ["day", "week", "month"]
        if isinstance(types, str):
            types = [part.strip() for part in types.split(",") if part.strip()]
        limit = int(payload.get("limit") or 0)
        dry_run = bool(payload.get("dry_run"))
        with BACKFILL_LOCK:
            stop_event = BACKFILL_JOB.get("stop")
        summary = report_backfill.run_backfill(
            config,
            types,
            progress=_backfill_progress,
            stop_event=stop_event,
            dry_run=dry_run,
            limit=limit,
        )
        _finish_backfill_run(config, summary)
    except Exception as exc:  # noqa: BLE001
        with BACKFILL_LOCK:
            BACKFILL_JOB["phase"] = "error"
            BACKFILL_JOB["error"] = str(exc)
            BACKFILL_JOB["message"] = f"执行失败: {exc}"
    finally:
        with BACKFILL_LOCK:
            BACKFILL_JOB["finished_at"] = _now_text()
            BACKFILL_JOB["stop"] = None


def _normalize_backfill_tasks(items: list) -> list[dict[str, str]]:
    # 校验前端传来的待补写条目，只接受 day/week/month + 合法日期。
    from datetime import date as _date

    tasks: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        business_type = str(item.get("type") or "").strip()
        if business_type not in {"day", "week", "month"}:
            continue
        try:
            start = _date.fromisoformat(str(item.get("start") or ""))
            end = _date.fromisoformat(str(item.get("end") or ""))
        except ValueError:
            continue
        if end < start:
            continue
        tasks.append(
            {
                "type": business_type,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "label": str(item.get("label") or start.isoformat()),
            }
        )
    return tasks


def _finish_backfill_run(config, summary: dict) -> None:
    # 提交结束后写回结果，并重新扫描刷新缺失计数。
    done_message = (
        f"补写结束：成功 {summary.get('success', 0)}，"
        f"失败 {summary.get('failed', 0)}，"
        f"跳过 {summary.get('skipped', 0)}"
    )
    with BACKFILL_LOCK:
        BACKFILL_JOB["summary"] = summary
        BACKFILL_JOB["phase"] = "done"
        BACKFILL_JOB["message"] = done_message
        BACKFILL_JOB["drafts"] = None
    try:
        import time as _time

        import report_backfill

        # 给服务端一点时间让新报告进入列表，再刷新缺失计数。
        _time.sleep(2)
        scan = report_backfill.scan_missing(config)
        with BACKFILL_LOCK:
            BACKFILL_JOB["scan"] = scan
            BACKFILL_JOB["message"] = done_message
            BACKFILL_JOB["done"] = 0
            BACKFILL_JOB["total"] = 0
    except Exception:  # noqa: BLE001
        with BACKFILL_LOCK:
            BACKFILL_JOB["message"] = done_message + "（缺失计数刷新失败，请手动重新扫描）"


def start_backfill_job(config_path: str, mode: str, payload: dict) -> tuple[bool, str]:
    busy = ("scanning", "previewing", "submitting", "running")
    with BACKFILL_LOCK:
        if BACKFILL_JOB["phase"] in busy:
            return False, "已有报告补写任务正在执行，请等待完成"
        phase, message = {
            "scan": ("scanning", "正在扫描缺失报告……"),
            "preview": ("previewing", "正在生成报告内容……"),
            "submit": ("submitting", "正在提交报告……"),
        }.get(mode, ("running", "正在补写报告……"))
        BACKFILL_JOB.update(
            {
                "phase": phase,
                "message": message,
                "done": 0,
                "total": 0,
                "started_at": _now_text(),
                "finished_at": "",
                "error": "",
                "summary": None,
                "drafts": None,
                "stop": threading.Event(),
            }
        )
    threading.Thread(
        target=_backfill_worker,
        args=(config_path, mode, payload),
        daemon=True,
    ).start()
    return True, "已开始"


def fetch_school_list(refresh: bool = False) -> list[dict]:
    # 拉取习讯云学校列表并展开为扁平结构：[{"id","name","province"}]。
    if _SCHOOL_LIST_CACHE["data"] and not refresh:
        return _SCHOOL_LIST_CACHE["data"]
    from curl_cffi import requests as curl_requests

    from api.endpoints import (
        DEFAULT_APP_VERSION,
        DEFAULT_SYSTEM_VERSION,
        SCHOOL_MAP_ENDPOINT,
        build_app_headers,
    )

    response = curl_requests.get(
        SCHOOL_MAP_ENDPOINT.url,
        headers=build_app_headers(DEFAULT_APP_VERSION, DEFAULT_SYSTEM_VERSION),
        timeout=30,
        impersonate="safari_ios",
    )
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 20000:
        raise RuntimeError(f"学校接口返回异常: {str(payload)[:200]}")
    schools: list[dict] = []
    for province in payload.get("data") or []:
        if not isinstance(province, dict):
            continue
        province_name = str(province.get("name", "")).strip()
        for school in province.get("list") or []:
            if not isinstance(school, dict):
                continue
            school_id = str(school.get("school_id", "")).strip()
            school_name = str(school.get("school_name", "")).strip()
            if school_id and school_name:
                schools.append(
                    {"id": school_id, "name": school_name, "province": province_name}
                )
    if not schools:
        raise RuntimeError("学校接口未返回任何学校")
    _SCHOOL_LIST_CACHE["data"] = schools
    return schools


def fetch_mark_list_cached(
    config_path: str, refresh: bool = False, allow_login: bool = False
) -> list[dict]:
    # 登录账号获取签到类型列表（mark_list），带进程内缓存。
    if _MARK_LIST_CACHE["data"] and not refresh:
        return _MARK_LIST_CACHE["data"]
    import query_status

    marks = query_status.fetch_mark_list(config_path, allow_login=allow_login)
    _MARK_LIST_CACHE["data"] = marks
    return marks


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="习讯云本地 Web 管理界面")
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1（仅本机）")
    parser.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787")
    parser.add_argument(
        "--password",
        default=None,
        help="管理台访问密码，默认取环境变量 XIXUNYUN_WEBUI_PASSWORD、配置 webui.password，最后回退 admin",
    )
    parser.add_argument(
        "--session-hours",
        type=float,
        default=None,
        help=f"登录有效期（小时），默认 {DEFAULT_SESSION_HOURS}",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------

def _spec_value(field: object) -> str:
    # 兼容 {value, env_name} 结构或纯字符串两种写法。
    if isinstance(field, dict):
        return str(field.get("value", ""))
    if field is None:
        return ""
    return str(field)


def _spec_bool(field: object, default: bool = False) -> bool:
    if isinstance(field, bool):
        return field
    if isinstance(field, str):
        text = field.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    return default


def _set_spec_value(section: dict, key: str, value: object) -> None:
    # 原地更新字段值；原结构是 {value, env_name} 时只改 value，保留 env_name 绑定。
    current = section.get(key)
    if isinstance(current, dict):
        current["value"] = value
    else:
        section[key] = value


def read_editable_config(config_path: str) -> dict:
    raw = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    account = raw.get("account", {}) if isinstance(raw.get("account"), dict) else {}
    sign = raw.get("sign", {}) if isinstance(raw.get("sign"), dict) else {}
    api = raw.get("api", {}) if isinstance(raw.get("api"), dict) else {}
    notification = raw.get("notification", {}) if isinstance(raw.get("notification"), dict) else {}
    request = notification.get("request", {}) if isinstance(notification.get("request"), dict) else {}
    body_fields = request.get("body_fields", {}) if isinstance(request.get("body_fields"), dict) else {}
    report = raw.get("report", {}) if isinstance(raw.get("report"), dict) else {}
    schedule = raw.get("schedule", {}) if isinstance(raw.get("schedule"), dict) else {}
    runtime = raw.get("runtime", {}) if isinstance(raw.get("runtime"), dict) else {}

    return {
        "path": str(Path(config_path).resolve()),
        "runtime": {
            "proxy": _spec_value(runtime.get("proxy")),
        },
        "account": {
            key: _spec_value(account.get(key))
            for key in (
                "school_name",
                "school_id",
                "account",
                "password",
                "address",
                "address_name",
                "longitude",
                "latitude",
            )
        }
        | {
            "coordinate_jitter": _spec_bool(
                _spec_value(account.get("coordinate_jitter"))
            )
        },
        "sign": {
            "target_type": _spec_value(sign.get("target_type")),
            "remark": _spec_value(sign.get("remark")),
        },
        "api": {
            key: _spec_value(api.get(key))
            for key in (
                "app_version",
                "platform",
                "from_source",
                "system_version",
                "device_model",
                "uuid",
                "registration_id",
                "user_agent",
                "tls_impersonate",
            )
        },
        "notification": {
            "enabled": _spec_bool(notification.get("enabled")),
            "force_push": _spec_bool(notification.get("force_push")),
            "push_url": _spec_value(request.get("url")),
            "device_key": _spec_value(body_fields.get("device_key")),
            "group": _spec_value(body_fields.get("group")),
        },
        "report": {
            key: _spec_value(report.get(key))
            for key in (
                "base_url",
                "api_key",
                "model",
                "role",
                "identity",
                "theme",
                "theme_day",
                "theme_week",
                "theme_month",
                "internship_start",
            )
        }
        | {
            "skip_weekend": _spec_bool(_spec_value(report.get("skip_weekend"))),
            "weekend_report": _spec_bool(_spec_value(report.get("weekend_report"))),
            "weekend_theme": _spec_value(report.get("weekend_theme")),
        },
        "schedule": {
            "enabled": _spec_bool(schedule.get("enabled"), True),
            "catch_up_minutes": int(schedule.get("catch_up_minutes", 30) or 30),
            "tasks": schedule.get("tasks", []) if isinstance(schedule.get("tasks"), list) else [],
        },
    }


def save_editable_config(config_path: str, payload: dict) -> None:
    # 合并保存：在原始文件结构上原地更新字段，保留注释与 env_name 绑定。
    config_file = Path(config_path)
    raw = json.loads(config_file.read_text(encoding="utf-8-sig"))

    account = raw.setdefault("account", {})
    for key in (
        "school_name",
        "school_id",
        "account",
        "password",
        "address",
        "address_name",
        "longitude",
        "latitude",
    ):
        if key in payload.get("account", {}):
            _set_spec_value(account, key, str(payload["account"].get(key, "")).strip())
    if "coordinate_jitter" in payload.get("account", {}):
        # 开关类字段写成真正的布尔值，保持 JSON 结构清晰。
        _set_spec_value(
            account, "coordinate_jitter", bool(payload["account"]["coordinate_jitter"])
        )

    sign = raw.setdefault("sign", {})
    for key in ("target_type", "remark"):
        if key in payload.get("sign", {}):
            _set_spec_value(sign, key, str(payload["sign"].get(key, "")).strip())

    api = raw.setdefault("api", {})
    for key in (
        "app_version",
        "platform",
        "from_source",
        "system_version",
        "device_model",
        "uuid",
        "registration_id",
        "user_agent",
        "tls_impersonate",
    ):
        if key in payload.get("api", {}):
            _set_spec_value(api, key, str(payload["api"].get(key, "")).strip())

    notification_payload = payload.get("notification", {})
    if notification_payload:
        notification = raw.setdefault("notification", {})
        if "enabled" in notification_payload:
            notification["enabled"] = bool(notification_payload["enabled"])
        if "force_push" in notification_payload:
            notification["force_push"] = bool(notification_payload["force_push"])
        request = notification.setdefault("request", {})
        if "push_url" in notification_payload:
            url_field = request.get("url")
            if isinstance(url_field, dict):
                url_field["value"] = str(notification_payload["push_url"]).strip()
            else:
                request["url"] = str(notification_payload["push_url"]).strip()
        body_fields = request.setdefault("body_fields", {})
        if "device_key" in notification_payload:
            key_field = body_fields.get("device_key")
            if isinstance(key_field, dict):
                key_field["value"] = str(notification_payload["device_key"]).strip()
            else:
                body_fields["device_key"] = str(notification_payload["device_key"]).strip()
        if "group" in notification_payload:
            group_field = body_fields.get("group")
            if isinstance(group_field, dict):
                group_field["value"] = str(notification_payload["group"]).strip()
            elif str(notification_payload["group"]).strip():
                body_fields["group"] = str(notification_payload["group"]).strip()

    report_payload = payload.get("report", {})
    if report_payload:
        report = raw.setdefault("report", {})
        for key in (
            "base_url",
            "api_key",
            "model",
            "role",
            "identity",
            "theme",
            "theme_day",
            "theme_week",
            "theme_month",
            "internship_start",
        ):
            if key in report_payload:
                _set_spec_value(report, key, str(report_payload.get(key, "")).strip())
        for key in ("skip_weekend", "weekend_report"):
            if key in report_payload:
                report[key] = bool(report_payload[key])
        if "weekend_theme" in report_payload:
            report["weekend_theme"] = str(report_payload.get("weekend_theme", "")).strip()

    schedule_payload = payload.get("schedule", {})
    if schedule_payload:
        schedule = raw.setdefault("schedule", {})
        if "enabled" in schedule_payload:
            schedule["enabled"] = bool(schedule_payload["enabled"])
        if "catch_up_minutes" in schedule_payload:
            schedule["catch_up_minutes"] = int(schedule_payload["catch_up_minutes"] or 0)
        if "tasks" in schedule_payload:
            schedule["tasks"] = schedule_payload["tasks"]

    runtime_payload = payload.get("runtime", {})
    if runtime_payload:
        runtime = raw.setdefault("runtime", {})
        if "proxy" in runtime_payload:
            # 代理留空即直连；填写后所有习讯云接口请求都会从该出口发出。
            runtime["proxy"] = str(runtime_payload.get("proxy", "")).strip()

    # 并发保存会互相覆盖，这里串行化整个「校验 → 备份 → 替换」过程。
    with CONFIG_SAVE_LOCK:
        # 先清掉上次异常退出可能残留的临时文件，避免目录里堆积 .saving。
        remove_stale_temp_files(config_file.parent, (".saving",))

        # 先写临时文件并通过配置加载器校验，校验失败时保持原文件不变。
        temp_file = config_file.with_suffix(config_file.suffix + ".saving")
        try:
            temp_file.write_text(
                json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            try:
                from config.loader import load_config

                load_config(str(temp_file), False)
            except Exception:
                temp_file.unlink(missing_ok=True)
                raise
            # 写入前保留一份上一版备份（config.json.bak），误操作时可随时找回。
            try:
                config_file.with_suffix(config_file.suffix + ".bak").write_bytes(
                    config_file.read_bytes()
                )
            except OSError:
                pass
            os.replace(temp_file, config_file)
        finally:
            temp_file.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------

class WebUiHandler(BaseHTTPRequestHandler):
    server_version = "XiXunYunWebUI/1.2"

    def log_message(self, format: str, *args: object) -> None:
        # 只记录失败请求：正常请求不写日志，避免容器日志文件无限增长。
        status = getattr(self, "_last_status", 200)
        if status < 400:
            return
        print(f"[webui] {self.address_string()} {format % args}", flush=True)

    # ------------------------------------------------------------------
    # 基础工具
    # ------------------------------------------------------------------
    def _config_path(self) -> str:
        return str(getattr(self.server, "config_path"))

    def _auth(self) -> WebUiAuth:
        return getattr(self.server, "auth")

    def _client_ip(self) -> str:
        return str(self.client_address[0]) if self.client_address else "unknown"

    def _is_authenticated(self) -> bool:
        cookies = parse_cookie_header(self.headers.get("Cookie"))
        return self._auth().verify_token(cookies.get(COOKIE_NAME))

    def _security_headers(self) -> None:
        # 管理台只服务本程序页面：禁止被嵌套、禁止 MIME 嗅探、不泄漏来源。
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        )

    def _send_json(self, payload: object, status: int = 200) -> None:
        self._last_status = status
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str, status: int = 200) -> None:
        self._last_status = status
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_redirect(self, location: str) -> None:
        self._last_status = 302
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        self.end_headers()

    def _unauthorized(self, is_api: bool) -> None:
        # 接口请求返回 401 供前端跳转；页面请求直接 302 到登录页。
        if is_api:
            self._send_json(
                {"ok": False, "error": "未登录或登录已过期，请重新登录"}, status=401
            )
        else:
            self._send_redirect("/login")

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > MAX_REQUEST_BODY_BYTES:
            raise ValueError("请求体过大")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        return payload if isinstance(payload, dict) else {}

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        is_api = path.startswith("/api/")

        if path == "/login":
            # 已登录用户访问登录页时直接回到首页，避免重复登录。
            if self._is_authenticated():
                self._send_redirect("/")
                return
            self._send_html(LOGIN_HTML)
            return

        if not self._is_authenticated():
            self._unauthorized(is_api)
            return

        if path == "/":
            self._send_html(INDEX_HTML)
            return
        if path == "/api/config":
            try:
                self._send_json({"ok": True, "config": read_editable_config(self._config_path())})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/scheduler-state":
            try:
                state_file = Path(self._config_path()).resolve().parent / "scheduler_state.json"
                state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
                self._send_json({"ok": True, "state": state})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/backfill/status":
            self._send_json({"ok": True, "job": backfill_status()})
            return
        if path == "/api/backfill/drafts":
            self._send_json({"ok": True, "drafts": backfill_drafts()})
            return
        if path == "/api/schools":
            try:
                refresh = "refresh=1" in self.path
                schools = fetch_school_list(refresh=refresh)
                self._send_json({"ok": True, "count": len(schools), "schools": schools})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/mark-list":
            with OPERATION_LOCK:
                buffer = io.StringIO()
                try:
                    refresh = "refresh=1" in self.path
                    with contextlib.redirect_stdout(buffer):
                        marks = fetch_mark_list_cached(
                            self._config_path(),
                            refresh=refresh,
                            # 只有用户主动点「同步账号类型」才允许登录。
                            allow_login=refresh,
                        )
                    self._send_json({"ok": True, "marks": marks})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]

        if path == "/api/login":
            self._handle_login()
            return
        if path == "/api/logout":
            # 退出登录：清除会话 Cookie，前端收到后跳转登录页。
            self._send_json_with_cookie(
                {"ok": True, "message": "已退出登录"}, build_clear_cookie()
            )
            return

        if not self._is_authenticated():
            self._unauthorized(True)
            return

        try:
            payload = self._read_json_body()
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"请求体不是合法 JSON: {exc}"}, status=400)
            return

        if path == "/api/config":
            try:
                save_editable_config(self._config_path(), payload)
                self._send_json({"ok": True, "message": "配置已保存并通过校验"})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": f"保存失败: {exc}"}, status=400)
            return
        if path == "/api/report/identity":
            self._handle_identity_generate(payload)
            return
        if path == "/api/test-push":
            with OPERATION_LOCK:
                buffer = io.StringIO()
                try:
                    import query_status

                    with contextlib.redirect_stdout(buffer):
                        code = query_status.send_test_push(self._config_path())
                    self._send_json({"ok": code == 0, "output": buffer.getvalue()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/status":
            with OPERATION_LOCK:
                buffer = io.StringIO()
                try:
                    import query_status

                    with contextlib.redirect_stdout(buffer):
                        code = query_status.run_status_query(self._config_path())
                    self._send_json({"ok": code == 0, "output": buffer.getvalue()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/backfill/scan":
            ok, message = start_backfill_job(self._config_path(), "scan", {})
            self._send_json({"ok": ok, "message": message, "job": backfill_status()})
            return
        if path == "/api/backfill/preview":
            ok, message = start_backfill_job(self._config_path(), "preview", payload)
            self._send_json({"ok": ok, "message": message, "job": backfill_status()})
            return
        if path == "/api/backfill/submit":
            ok, message = start_backfill_job(self._config_path(), "submit", payload)
            self._send_json({"ok": ok, "message": message, "job": backfill_status()})
            return
        if path == "/api/backfill/run":
            ok, message = start_backfill_job(self._config_path(), "run", payload)
            self._send_json({"ok": ok, "message": message, "job": backfill_status()})
            return
        if path == "/api/backfill/stop":
            with BACKFILL_LOCK:
                event = BACKFILL_JOB.get("stop")
                if event is not None:
                    event.set()
                    self._send_json({"ok": True, "message": "已请求停止，当前这篇完成后停止"})
                else:
                    self._send_json({"ok": False, "message": "当前没有正在执行的补写任务"})
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    def _handle_identity_generate(self, payload: dict) -> None:
        # 调用 AI 生成「自我身份提示词」，前端拿到结果后放进预览弹窗让用户确认。
        try:
            import ai_report
            from config.loader import load_config

            config = load_config(self._config_path(), False)
            role = str(payload.get("role") or "").strip() or config.report.role
            theme = str(payload.get("theme") or "").strip() or config.report.theme
            api_key = (
                config.report.api_key.strip()
                or os.getenv("OPENAI_API_KEY", "").strip()
            )
            if not api_key:
                self._send_json(
                    {
                        "ok": False,
                        "error": "未配置 AI 接口 Key：请先填写「AI 接口 Key」并保存，再点「按角色重新生成」",
                    },
                    status=400,
                )
                return
            identity = ai_report.generate_identity_prompt(
                config.report.base_url,
                api_key,
                config.report.model,
                role,
                theme,
                config.runtime.request_timeout_seconds,
            )
            self._send_json({"ok": True, "identity": identity})
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"AI 生成失败: {exc}"}, status=500)

    def _handle_login(self) -> None:
        auth = self._auth()
        source = self._client_ip()

        # 先检查限流状态，被锁定时不再比对密码，避免暴力猜测。
        remaining = auth.lock_remaining(source)
        if remaining > 0:
            self._send_json(
                {"ok": False, "error": f"尝试次数过多，请 {remaining} 秒后再试"},
                status=429,
            )
            return

        try:
            payload = self._read_json_body()
        except Exception:  # noqa: BLE001
            self._send_json({"ok": False, "error": "请求体不是合法 JSON"}, status=400)
            return

        password = str(payload.get("password", ""))
        if not auth.verify_password(password):
            auth.record_failure(source)
            self._send_json({"ok": False, "error": "密码错误"}, status=401)
            return

        auth.reset_failures(source)
        token = auth.issue_token()
        self._send_json_with_cookie(
            {"ok": True, "message": "登录成功"},
            build_session_cookie(token, auth.session_seconds),
        )

    def _send_json_with_cookie(self, payload: object, cookie: str, status: int = 200) -> None:
        # 带 Set-Cookie 的 JSON 响应：登录与退出都需要写会话 Cookie。
        self._last_status = status
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", cookie)
        self._security_headers()
        self.end_headers()
        self.wfile.write(body)


class WebUiServer(ThreadingHTTPServer):
    # 后台线程设为守护线程，退出时不会被挂起的请求阻塞；
    # 端口复用让重启（容器重启、Ctrl+C 后立刻再起）不会报 Address already in use。
    daemon_threads = True
    allow_reuse_address = True


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------

from webui_html import INDEX_HTML, LOGIN_HTML  # noqa: E402  页面模板拆分在 webui_html.py


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    config_path = Path(args.config).resolve()
    if not config_path.exists():
        print(f"配置文件不存在: {config_path}")
        return 1

    # 密码来源：命令行 > 环境变量 > 配置文件 > 默认 admin。
    password = resolve_password(
        args.password, str(config_path), os.getenv("XIXUNYUN_WEBUI_PASSWORD")
    )
    session_hours = resolve_session_hours(args.session_hours, str(config_path))
    auth = WebUiAuth(password, session_hours=session_hours)

    server = WebUiServer((args.host, args.port), WebUiHandler)
    server.config_path = str(config_path)  # type: ignore[attr-defined]
    server.auth = auth  # type: ignore[attr-defined]
    url = f"http://{args.host}:{args.port}/"
    print("=" * 56)
    print("习讯云管理台已启动")
    print(f"  访问地址: {url}")
    print(f"  配置文件: {config_path}")
    print(f"  登录密码: {'默认密码 admin' if auth.is_default_password() else '已自定义'}"
          f"（有效期 {auth.session_seconds // 3600} 小时）")
    if auth.is_default_password():
        print("  提醒: 仍在使用默认密码 admin，建议用 --password 或配置 webui.password 修改")
    if args.host not in {"127.0.0.1", "localhost"}:
        print("  警告: 当前监听地址不是本机回环地址，请确保已修改默认密码并限制访问来源！")
    print("  按 Ctrl+C 停止")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n管理台已停止")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
