#!/usr/bin/env python3
# 习讯云本地 Web 管理界面（本地运行版）。
# 只监听本机（默认 127.0.0.1:8787），用于可视化管理：
#   - 账号与签到（学校、账号、密码、地址、经纬度、默认签到类型）
#   - 推送配置与 AI 报告默认参数（日/周/月报主题分别设置）
#   - 每日任务时间表（几点签到上班/下班、几点发日报/周报/月报、AI 主题等）
#   - 快捷操作：保存配置、测试推送、状态查询、查看调度器执行记录
#
# 启动方式：
#   python webui.py                 # 默认 http://127.0.0.1:8787
#   python webui.py --port 9000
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

# 状态查询与测试推送都会重定向标准输出，这里用锁保证同一时间只有一个操作在跑。
OPERATION_LOCK = threading.Lock()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="习讯云本地 Web 管理界面")
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1（仅本机）")
    parser.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787")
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

    return {
        "path": str(Path(config_path).resolve()),
        "account": {
            key: _spec_value(account.get(key))
            for key in (
                "school_id",
                "account",
                "password",
                "address",
                "address_name",
                "longitude",
                "latitude",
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
                "api_key",
                "model",
                "role",
                "theme",
                "theme_day",
                "theme_week",
                "theme_month",
                "generator",
            )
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
            "api_key",
            "model",
            "role",
            "theme",
            "theme_day",
            "theme_week",
            "theme_month",
            "generator",
        ):
            if key in report_payload:
                _set_spec_value(report, key, str(report_payload.get(key, "")).strip())

    schedule_payload = payload.get("schedule", {})
    if schedule_payload:
        schedule = raw.setdefault("schedule", {})
        if "enabled" in schedule_payload:
            schedule["enabled"] = bool(schedule_payload["enabled"])
        if "catch_up_minutes" in schedule_payload:
            schedule["catch_up_minutes"] = int(schedule_payload["catch_up_minutes"] or 0)
        if "tasks" in schedule_payload:
            schedule["tasks"] = schedule_payload["tasks"]

    # 先写临时文件并通过配置加载器校验，校验失败时保持原文件不变。
    temp_file = config_file.with_suffix(config_file.suffix + ".saving")
    temp_file.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    try:
        from config.loader import load_config

        load_config(str(temp_file), False)
    except Exception:
        temp_file.unlink(missing_ok=True)
        raise
    os.replace(temp_file, config_file)


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------

class WebUiHandler(BaseHTTPRequestHandler):
    server_version = "XiXunYunWebUI/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # 控制台只保留精简日志，避免每个请求刷屏。
        print(f"[webui] {self.address_string()} {format % args}", flush=True)

    def _config_path(self) -> str:
        return str(getattr(self.server, "config_path"))

    def _send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str) -> None:
        body = html_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        return payload if isinstance(payload, dict) else {}

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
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
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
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
        self._send_json({"ok": False, "error": "未知路径"}, status=404)


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------

from webui_html import INDEX_HTML  # 页面模板已拆分到 webui_html.py，便于独立维护与视觉调整


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    config_path = Path(args.config).resolve()
    if not config_path.exists():
        print(f"配置文件不存在: {config_path}")
        return 1

    server = ThreadingHTTPServer((args.host, args.port), WebUiHandler)
    server.config_path = str(config_path)  # type: ignore[attr-defined]
    url = f"http://{args.host}:{args.port}/"
    print("=" * 56)
    print("习讯云管理台已启动")
    print(f"  访问地址: {url}")
    print(f"  配置文件: {config_path}")
    if args.host not in {"127.0.0.1", "localhost"}:
        print("  警告: 当前监听地址不是本机回环地址，配置中包含账号密码，请勿暴露到公网！")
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
